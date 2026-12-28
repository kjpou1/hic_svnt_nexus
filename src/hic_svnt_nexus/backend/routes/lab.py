"""Experiments of the Lab, streamed as newline-delimited JSON.

The route decides who may run one, claims the device and passes on the events. The steps
are those of ``lab/``.
"""

import json
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from hic_svnt_nexus.backend.dependencies import RuntimeDependency, require_this_computer
from hic_svnt_nexus.backend.streaming import LimitedStreamingResponse
from hic_svnt_nexus.devices.base import (
    BorrowedDevice,
    DeviceBusyError,
    DeviceUnavailableError,
)
from hic_svnt_nexus.lab import device as lab
from hic_svnt_nexus.lab.events import ExperimentEvent

_NDJSON = "application/x-ndjson"
_MAX_SETTINGS_BYTES = 1000

type Experiment = Callable[[BorrowedDevice], AsyncGenerator[ExperimentEvent]]

# Those without settings. Playback, which has some, is added in ``read_experiment``.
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


async def read_experiment(experiment: str, request: Request) -> Experiment:
    """Check the content type and the settings, before any device is involved.

    The type is checked here and not left to FastAPI: a website may send some others
    without asking for permission.
    """
    if experiment != "playback" and experiment not in _EXPERIMENTS:
        raise HTTPException(404, f"unknown experiment: {experiment}")
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(415, "The settings must be sent as application/json")
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > _MAX_SETTINGS_BYTES:
            raise HTTPException(413, "The settings are too long")
    try:
        if experiment == "playback":
            settings = _PlaybackSettings.model_validate_json(bytes(body))
            return lambda device: lab.playback(device, settings.seconds, settings.sound)
        _NoSettings.model_validate_json(bytes(body))
    except ValidationError as err:
        raise RequestValidationError(err.errors(include_url=False, include_input=False)) from err
    return _EXPERIMENTS[experiment]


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
        409: {"description": "`device_busy` or `device_unavailable`"},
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
    return LimitedStreamingResponse(
        _encode(events),
        send_timeout=runtime.settings.backend.send_timeout,
        media_type=_NDJSON,
        headers={"Cache-Control": "no-store"},
    )


async def _encode(events: AsyncGenerator[ExperimentEvent]) -> AsyncGenerator[str]:
    async for event in events:
        yield json.dumps(asdict(event)) + "\n"
