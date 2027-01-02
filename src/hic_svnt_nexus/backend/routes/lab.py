"""Experiments of the Lab, streamed as newline-delimited JSON.

The routes decide who may run one, claim the device or find the service, and pass on the
events. The steps are those of ``lab/``.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from hic_svnt_nexus.backend.dependencies import (
    RuntimeDependency,
    read_json_body,
    require_own_page,
)
from hic_svnt_nexus.backend.streaming import LimitedStreamingResponse
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.core.workspace import OwnedWorkspace, WorkspaceError
from hic_svnt_nexus.devices.base import (
    BorrowedDevice,
    DeviceBusyError,
    DeviceUnavailableError,
)
from hic_svnt_nexus.harness.records import RunRecord, describe_experiment, describe_tool_error
from hic_svnt_nexus.harness.tools.contract import ToolError
from hic_svnt_nexus.lab import device as lab
from hic_svnt_nexus.lab import fixtures, speech, tools
from hic_svnt_nexus.lab.events import ExperimentEvent

_NDJSON = "application/x-ndjson"
# A little more than the tools accept, so that they refuse and say why.
_MAX_TOOL_BYTES = 120_000

type Experiment = Callable[[BorrowedDevice], AsyncGenerator[ExperimentEvent]]

# Those that need nothing but the device. ``read_experiment`` adds the others.
_EXPERIMENTS: dict[str, Experiment] = {
    "connection": lab.connection,
    "capture": lab.capture,
    "interruption": lab.interruption,
    "recovery": lab.recovery,
}


# Authorization of other computers would replace this; see the specification.
router = APIRouter(prefix="/lab", tags=["lab"], dependencies=[Depends(require_own_page)])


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


class _ToolCall(_NoSettings):
    server: str = Field(max_length=200)
    tool: str = Field(max_length=200)
    # Of the definition that the person has seen.
    fingerprint: str = Field(max_length=200)
    arguments: dict[str, JsonValue]


async def read_experiment(
    experiment: str, request: Request, runtime: RuntimeDependency
) -> Experiment:
    """Check the request before any device is involved."""
    if experiment in ("listening", "live-recognition"):
        await read_json_body(request, _NoSettings)
        return _find_listening(experiment, runtime)
    if experiment == "playback":
        settings = await read_json_body(request, _PlaybackSettings)
        return lambda device: lab.playback(device, settings.seconds, settings.sound)
    if experiment not in _EXPERIMENTS:
        raise HTTPException(404, f"unknown experiment: {experiment}")
    await read_json_body(request, _NoSettings)
    return _EXPERIMENTS[experiment]


def _find_listening(experiment: str, runtime: NexusRuntime) -> Experiment:
    # Taken once, so that a reload meanwhile does not change this experiment.
    tuning = runtime.tuning
    if experiment == "listening":
        if tuning.create_detector is None:
            raise HTTPException(409, "detector_not_configured")
        return lambda device: lab.listening(device, tuning)
    # The privacy gate: without this setting, no speech of a person leaves Nexus.
    stt = runtime.speech_to_text
    if not runtime.settings.voice.enabled or tuning.create_detector is None or stt is None:
        raise HTTPException(409, "voice_not_enabled")
    return lambda device: lab.live_recognition(device, tuning, stt)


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
        sample = (await read_json_body(request, _RecognitionSettings)).sample
        if runtime.speech_to_text is not None:
            events = speech.recognition(runtime.speech_to_text, sample, runtime.tuning.languages)
    elif experiment == "synthesis":
        sentence = (await read_json_body(request, _SynthesisSettings)).sentence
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


def _describe_call(ended: tools.EndedCall, credits: float | None) -> RunRecord:
    result = ended.result
    if isinstance(result, ToolError):
        outcome, reason = describe_tool_error(result.code), result.code
    elif isinstance(result, str):
        outcome, reason = "unknown", result
    else:
        outcome, reason = ("reported_error" if result.is_error else "completed"), None
    return describe_experiment(ended.tool, ended.at, ended.seconds, outcome, reason, credits)


async def open_tool_call(request: Request) -> AsyncGenerator[AsyncGenerator[ExperimentEvent]]:
    """Find the tool that the person has seen. Whether it may be called, it decides itself."""
    call = await read_json_body(request, _ToolCall, _MAX_TOOL_BYTES)
    administration = request.app.state.mcp
    if administration is None:
        raise HTTPException(409, "tool_not_discovered")
    try:
        tool = administration.servers.tool(call.server, call.tool, call.fingerprint)
    except ToolError as err:
        changed = err.code == "definition_changed"
        raise HTTPException(409, "tool_changed" if changed else "tool_not_discovered") from err
    settings = {"server": call.server, "tool": call.tool, "fingerprint": call.fingerprint}
    runtime: NexusRuntime = request.app.state.runtime
    # Of the moment when it began, like those of an agent.
    credits = administration.credits(call.server, call.tool)
    events = tools.tool_call(
        tool,
        call.arguments,
        settings,
        request.app.state.last_tool_call,
        lambda ended: runtime.observe_experiment(_describe_call(ended, credits)),
    )
    async with aclosing(events):
        yield events


@router.post(
    "/tool-call",
    response_class=StreamingResponse,
    responses={
        200: {"description": "Events, one JSON object per line", "content": {_NDJSON: {}}},
        403: {"description": "Not requested from this computer, or by another website"},
        409: {"description": "`tool_not_discovered` or `tool_changed`"},
        413: {"description": "The arguments are too long"},
        415: {"description": "The content type is not `application/json`"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "A tool of the last discovery, and its arguments",
            "content": {
                "application/json": {
                    "schema": {"type": "object"},
                    "example": {
                        "server": "example",
                        "tool": "search",
                        "fingerprint": "sha256:...",
                        "arguments": {"query": "..."},
                    },
                }
            },
        }
    },
)
async def run_tool_call(
    events: Annotated[AsyncGenerator[ExperimentEvent], Depends(open_tool_call)],
    runtime: RuntimeDependency,
) -> StreamingResponse:
    """**Call a tool of a server**, once, and stream what happened.

    Closing the request ends it. The server may have done its work, and counted it, anyway.
    """
    return _stream(events, runtime)


class _FixtureChoice(_NoSettings):
    # Of the event ``call_kept``.
    call: str = Field(max_length=64)
    name: str = Field(max_length=200)


class _FixtureConfirmation(_FixtureChoice):
    # Of the content that the person has read.
    checksum: str = Field(max_length=64)


async def _prepare_fixture(request: Request, choice: _FixtureChoice) -> fixtures.Fixture:
    call = request.app.state.last_tool_call.get(choice.call)
    workspace = request.app.state.runtime.workspace
    if workspace is None:
        raise fixtures.FixtureError("not_writable")
    if request.app.state.mcp is not None:
        # Reads .env again, so that a key that was changed meanwhile is known too.
        await request.app.state.mcp.state()
    clean = request.app.state.runtime.secrets.clean
    try:
        folder = workspace.locate(fixtures.FOLDER)
    except WorkspaceError:
        raise fixtures.FixtureError("not_writable") from None
    return await asyncio.to_thread(fixtures.prepare, call, choice.name, clean, folder)


def _refuse_fixture(err: fixtures.FixtureError) -> HTTPException:
    status = {"call_not_kept": 404, "name_form": 422}.get(err.code, 409)
    return HTTPException(status, {"code": err.code})


@router.post("/fixtures/preview")
async def preview_fixture(request: Request, response: Response) -> dict[str, Any]:
    """Show the file that would be written for the last call of a tool. Writes nothing."""
    choice = await read_json_body(request, _FixtureChoice)
    try:
        fixture = await _prepare_fixture(request, choice)
    except fixtures.FixtureError as err:
        raise _refuse_fixture(err) from err
    response.headers["Cache-Control"] = "no-store"
    return {
        "path": _name_fixture(fixture),
        "content": fixture.content,
        "checksum": fixture.checksum,
        "secrets_removed": fixture.secrets_removed,
    }


@router.post("/fixtures", status_code=201)
async def save_fixture(request: Request) -> dict[str, Any]:
    """Write the file that the person has read, and only if it is still the same one."""
    choice = await read_json_body(request, _FixtureConfirmation)
    try:
        fixture = await _prepare_fixture(request, choice)
        if fixture.checksum != choice.checksum:
            raise fixtures.FixtureError("fixture_changed")
        await asyncio.to_thread(_save_fixture, request.app.state.runtime.workspace, fixture)
    except fixtures.FixtureError as err:
        raise _refuse_fixture(err) from err
    return {"path": _name_fixture(fixture)}


def _save_fixture(workspace: OwnedWorkspace, fixture: fixtures.Fixture) -> None:
    # In the thread, which goes on if the request is cancelled.
    try:
        with workspace.hold():
            fixtures.save(fixture)
    except WorkspaceError:
        raise fixtures.FixtureError("not_writable") from None


def _name_fixture(fixture: fixtures.Fixture) -> str:
    """Name the file as it is called in the workspace, without where that is."""
    return f"data/{fixtures.FOLDER}/{fixture.path.name}"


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
