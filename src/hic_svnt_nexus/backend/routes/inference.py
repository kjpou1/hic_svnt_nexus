"""What models were sent and what they answered, on this computer only.

The answers may hold what somebody has said or written. They must not be kept by a browser.
See ``observability/diagnostics.py``.
"""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response

from hic_svnt_nexus.backend.dependencies import RuntimeDependency, require_own_page
from hic_svnt_nexus.observability.diagnostics import DiagnosticsError

router = APIRouter(
    prefix="/inference", tags=["inference"], dependencies=[Depends(require_own_page)]
)


@router.get(
    "/runs/{run_id}",
    responses={
        404: {"description": "Not stored, or not any more"},
        503: {"description": "The history cannot be read"},
    },
)
async def show_run(
    run_id: Annotated[str, Path(pattern="^[0-9a-f]{32}$")],
    runtime: RuntimeDependency,
    response: Response,
) -> dict[str, object]:
    """The model calls of one request with their content, and its voice turn if there is one."""
    response.headers["Cache-Control"] = "no-store"
    try:
        found = await runtime.diagnostics.find_run(run_id)
    except DiagnosticsError as err:
        raise HTTPException(503, f"The history cannot be read: {err}") from err
    if found is None:
        raise HTTPException(404, "Nothing is stored about the content of this request")
    return {"contains_conversation_text": True, **asdict(found)}
