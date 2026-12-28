"""Experiments of the Lab, streamed as newline-delimited JSON.

The routes decide who may run one, claim the device or find the service, and pass on the
events. The steps are those of ``lab/``.
"""

import json
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from hic_svnt_nexus.backend.dependencies import RuntimeDependency, require_this_computer
from hic_svnt_nexus.backend.streaming import LimitedStreamingResponse
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.devices.base import (
    BorrowedDevice,
    DeviceBusyError,
    DeviceUnavailableError,
)
from hic_svnt_nexus.lab import device as lab
from hic_svnt_nexus.lab import speech
from hic_svnt_nexus.lab.events import ExperimentEvent

_NDJSON = "application/x-ndjson"
_MAX_SETTINGS_BYTES = 1000

type Experiment = Callable[[BorrowedDevice], AsyncGenerator[ExperimentEvent]]

# Those that need nothing but the device. ``read_experiment`` adds the others.
_EXPERIMENTS: dict[str, Experiment] = {
    "connection": lab.connection,
    "capture": lab.capture,
    "interruption": lab.interruption,
    "recovery": lab.recovery,
}


def require_lab_access(
    request: Request, _local: Annotated[None, Depends(require_this_computer)]
) -> None:
    """Decide who may use the Lab, and nobody else does.

    Authorization of other computers would replace this; see the specification. Browsers
    add these headers themselves, so a website cannot avoid them. Without them, the
    request does not come from a website.
    """
    origin = request.headers.get("origin")
    here = f"{request.url.scheme}://{request.headers.get('host', '')}"
    foreign = origin is not None and origin.lower() != here.lower()
    if foreign or request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        raise HTTPException(403, "The Lab cannot be used by other websites")


router = APIRouter(prefix="/lab", tags=["lab"], dependencies=[Depends(require_lab_access)])


class _NoSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _PlaybackSettings(_NoSettings):
    seconds: float = Field(
        3.0, ge=lab.MIN_SOUND_SECONDS, le=lab.MAX_SOUND_SECONDS, allow_inf_nan=False
    )
    sound: lab.Sound = "tone"


class _RecognitionSettings(_NoSettings):
    sample: speech.Sample


class _SynthesisSettings(_NoSettings):
    sentence: speech.Sentence


async def _read_settings[S: BaseModel](request: Request, model: type[S]) -> S:
    """Check the content type and the settings.

    The type is checked here and not left to FastAPI: a website may send some others
    without asking for permission.
    """
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(415, "The settings must be sent as application/json")
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > _MAX_SETTINGS_BYTES:
            raise HTTPException(413, "The settings are too long")
    try:
        return model.model_validate_json(bytes(body))
    except ValidationError as err:
        raise RequestValidationError(err.errors(include_url=False, include_input=False)) from err


async def read_experiment(
    experiment: str, request: Request, runtime: RuntimeDependency
) -> Experiment:
    """Check the request before any device is involved."""
    if experiment in ("listening", "live-recognition"):
        await _read_settings(request, _NoSettings)
        return _find_listening(experiment, runtime)
    if experiment == "playback":
        settings = await _read_settings(request, _PlaybackSettings)
        return lambda device: lab.playback(device, settings.seconds, settings.sound)
    if experiment not in _EXPERIMENTS:
        raise HTTPException(404, f"unknown experiment: {experiment}")
    await _read_settings(request, _NoSettings)
    return _EXPERIMENTS[experiment]


def _find_listening(experiment: str, runtime: NexusRuntime) -> Experiment:
    create, limits = runtime.create_detector, runtime.listening_limits
    if experiment == "listening":
        if create is None:
            raise HTTPException(409, "detector_not_configured")
        return lambda device: lab.listening(device, create(), limits)
    # The privacy gate: without this setting, no speech of a person leaves Nexus.
    stt = runtime.speech_to_text
    if not runtime.settings.voice.enabled or create is None or stt is None:
        raise HTTPException(409, "voice_not_enabled")
    return lambda device: lab.live_recognition(device, create(), limits, stt)


async def open_experiment(
    device_id: str,
    experiment: Annotated[Experiment, Depends(read_experiment)],
    runtime: RuntimeDependency,
) -> AsyncGenerator[AsyncGenerator[ExperimentEvent]]:
    """Hold the device from before the response starts until it has ended."""
    if runtime.devices.status(device_id) is None:
        raise HTTPException(404, f"unknown device: {device_id}")
    try:
        with runtime.devices.borrow(device_id, lab.MAX_LOAN_SECONDS) as device:
            async with aclosing(experiment(device)) as events:
                yield events
    except DeviceBusyError as err:
        raise HTTPException(409, "device_busy") from err
    except DeviceUnavailableError as err:
        raise HTTPException(409, "device_unavailable") from err


@router.post(
    "/devices/{device_id}/{experiment}",
    response_class=StreamingResponse,
    responses={
        200: {"description": "Events, one JSON object per line", "content": {_NDJSON: {}}},
        403: {"description": "Not requested from this computer, or by another website"},
        404: {"description": "Unknown device or experiment"},
        409: {
            "description": "`device_busy`, `device_unavailable`, `detector_not_configured` "
            "or `voice_not_enabled`"
        },
        413: {"description": "The settings are too long"},
        415: {"description": "The content type is not `application/json`"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "Settings; only `playback` has any",
            "content": {
                "application/json": {
                    "schema": {"type": "object"},
                    "example": {"seconds": 3, "sound": "tone"},
                }
            },
        }
    },
)
async def run_experiment(
    events: Annotated[AsyncGenerator[ExperimentEvent], Depends(open_experiment)],
    runtime: RuntimeDependency,
) -> StreamingResponse:
    """Run an experiment with a device and stream its events.

    Closing the request ends it, and so does not reading the response. The session of
    the device then recovers it on its own.
    """
    return _stream(events, runtime)


async def open_speech_experiment(
    experiment: str, request: Request, runtime: RuntimeDependency
) -> AsyncGenerator[AsyncGenerator[ExperimentEvent]]:
    """Find the service, and close the experiment however the response ends.

    Nothing is claimed here. The first step takes the place of the service, so ``busy``
    is a result of the experiment and no refusal of the request.
    """
    events: AsyncGenerator[ExperimentEvent] | None = None
    if experiment == "recognition":
        sample = (await _read_settings(request, _RecognitionSettings)).sample
        if runtime.speech_to_text is not None:
            events = speech.recognition(runtime.speech_to_text, sample)
    elif experiment == "synthesis":
        sentence = (await _read_settings(request, _SynthesisSettings)).sentence
        if runtime.text_to_speech is not None:
            events = speech.synthesis(runtime.text_to_speech, sentence)
    else:
        raise HTTPException(404, f"unknown experiment: {experiment}")
    if events is None:
        raise HTTPException(409, "service_not_configured")
    async with aclosing(events):
        yield events


@router.get("/speech")
async def describe_speech_experiments(runtime: RuntimeDependency) -> dict[str, dict[str, Any]]:
    """What can be chosen, and whether the service of each experiment is configured.

    That says nothing about whether the service is running, which is not checked here.
    The texts are those that will be spoken, or ``null`` for a sample without words.
    """
    return {
        "recognition": {
            "configured": runtime.speech_to_text is not None,
            "choices": speech.SAMPLES,
        },
        "synthesis": {
            "configured": runtime.text_to_speech is not None,
            "choices": speech.SENTENCES,
        },
    }


@router.post(
    "/speech/{experiment}",
    response_class=StreamingResponse,
    responses={
        200: {"description": "Events, one JSON object per line", "content": {_NDJSON: {}}},
        403: {"description": "Not requested from this computer, or by another website"},
        404: {"description": "Unknown experiment"},
        409: {"description": "`service_not_configured`"},
        413: {"description": "The settings are too long"},
        415: {"description": "The content type is not `application/json`"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "`sample` for `recognition`, or `sentence` for `synthesis`",
            "content": {
                "application/json": {
                    "schema": {"type": "object"},
                    "example": {"sample": "en-short"},
                }
            },
        }
    },
)
async def run_speech_experiment(
    events: Annotated[AsyncGenerator[ExperimentEvent], Depends(open_speech_experiment)],
    runtime: RuntimeDependency,
) -> StreamingResponse:
    """Run an experiment with a speech service and stream its events.

    Closing the request ends it. The service itself may go on computing.
    """
    return _stream(events, runtime)


def _stream(
    events: AsyncGenerator[ExperimentEvent], runtime: RuntimeDependency
) -> StreamingResponse:
    return LimitedStreamingResponse(
        _encode(events),
        send_timeout=runtime.settings.backend.send_timeout,
        media_type=_NDJSON,
        headers={"Cache-Control": "no-store"},
    )


async def _encode(events: AsyncGenerator[ExperimentEvent]) -> AsyncGenerator[str]:
    async for event in events:
        yield json.dumps(asdict(event)) + "\n"
