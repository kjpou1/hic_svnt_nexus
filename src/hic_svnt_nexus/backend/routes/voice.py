"""The Live Voice Trace, and the state of the voice diagnostics, on this computer only.

The answers about the trace hold what somebody has said. They must not be kept: not by a
browser, and not by whoever asks. See ``voice/trace.py`` and ``observability/diagnostics.py``.
"""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Response

from hic_svnt_nexus.backend.dependencies import RuntimeDependency, require_own_page
from hic_svnt_nexus.observability.diagnostics import DiagnosticsError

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
