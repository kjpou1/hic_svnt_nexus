"""The Live Voice Trace and the stored voice turns, on this computer only.

The answers about the trace and about a single turn hold what somebody has said. They must not be kept: not by a
browser, and not by whoever asks. See ``voice/trace.py`` and ``observability/diagnostics.py``.
"""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import AwareDatetime

from hic_svnt_nexus.backend.dependencies import RuntimeDependency, require_own_page
from hic_svnt_nexus.observability.diagnostics import DiagnosticsError
from hic_svnt_nexus.observability.turn_history import TurnFilter

Choice = Annotated[str | None, Query(max_length=64)]

router = APIRouter(prefix="/voice", tags=["voice"], dependencies=[Depends(require_own_page)])


def _describe(runtime: RuntimeDependency, response: Response) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    available = runtime.settings.voice.enabled
    return {"available": available} | runtime.voice_trace.state().describe()


@router.get("/trace")
async def show_trace(runtime: RuntimeDependency, response: Response) -> dict[str, object]:
    """The turns since the trace was started. Without a trace, there are none."""
    return _describe(runtime, response)


@router.post("/trace/start", responses={409: {"description": "Voice is not enabled"}})
async def start_trace(runtime: RuntimeDependency, response: Response) -> dict[str, object]:
    """Begin a trace that ends by itself. One that is active goes on."""
    if not runtime.settings.voice.enabled:
        raise HTTPException(409, "Voice is not enabled")
    runtime.voice_trace.start()
    return _describe(runtime, response)


@router.post("/trace/stop")
async def stop_trace(runtime: RuntimeDependency, response: Response) -> dict[str, object]:
    """End the trace and forget everything in it."""
    runtime.voice_trace.stop()
    return _describe(runtime, response)


@router.get("/turns", responses={503: {"description": "The history cannot be read"}})
async def list_turns(
    runtime: RuntimeDependency,
    response: Response,
    device: Choice = None,
    since: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    until: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    outcome: Annotated[
        str | None,
        Query(
            max_length=64,
            description="An outcome, or 'unanswered'; or 'played', 'cut' or 'unconfirmed' "
            "for the playback of an answer",
        ),
    ] = None,
    reason: Choice = None,
    configuration: Choice = None,
    run: Annotated[
        str | None,
        Query(
            pattern="^[0-9a-f]{32}$",
            description="The turn that led to this request, if it is stored",
        ),
    ] = None,
    run_prefix: Annotated[
        str | None,
        Query(pattern="^[0-9a-f]{1,32}$", description="The identifier of a run, or how it begins"),
    ] = None,
) -> dict[str, object]:
    """The latest stored turns that match, without what was said."""
    response.headers["Cache-Control"] = "no-store"
    wanted = TurnFilter(
        device=device,
        since=since,
        until=until,
        outcome=outcome,
        reason=reason,
        configuration=configuration,
        run_id=run,
        run_prefix=run_prefix,
    )
    try:
        return asdict(await runtime.diagnostics.search(wanted))
    except DiagnosticsError as err:
        raise HTTPException(503, f"The history cannot be read: {err}") from err


@router.get(
    "/turns/{turn_id}",
    responses={
        404: {"description": "Not stored, or not any more"},
        503: {"description": "The history cannot be read"},
    },
)
async def show_turn(
    turn_id: Annotated[str, Path(pattern="^[0-9a-f]{32}$")],
    runtime: RuntimeDependency,
    response: Response,
) -> dict[str, object]:
    """One stored turn with what was said, and what the device did meanwhile."""
    response.headers["Cache-Control"] = "no-store"
    try:
        found = await runtime.diagnostics.find(turn_id)
    except DiagnosticsError as err:
        raise HTTPException(503, f"The history cannot be read: {err}") from err
    if found is None:
        raise HTTPException(404, "This turn has expired or was cleared")
    return asdict(found)


@router.get("/diagnostics")
async def show_diagnostics(runtime: RuntimeDependency, response: Response) -> dict[str, object]:
    """Whether voice turns are being stored, and how much there is. Nothing that was said."""
    response.headers["Cache-Control"] = "no-store"
    return asdict(runtime.diagnostics.status())


@router.post("/diagnostics/clear", responses={503: {"description": "Not everything was deleted"}})
async def clear_diagnostics(runtime: RuntimeDependency, response: Response) -> dict[str, object]:
    """Delete all stored voice turns. It changes no setting, and not the trace."""
    try:
        await runtime.diagnostics.clear()
    except DiagnosticsError as err:
        raise HTTPException(503, f"The history was not cleared: {err}") from err
    return await show_diagnostics(runtime, response)
