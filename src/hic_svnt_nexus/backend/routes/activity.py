"""Recent requests, read from the stored records."""

from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from hic_svnt_nexus.backend.dependencies import RuntimeDependency
from hic_svnt_nexus.core.config import is_loopback
from hic_svnt_nexus.observability.activity import Activity, OutcomeFilter, Period


def require_this_computer(request: Request) -> None:
    """Refuse other computers, because the API has no authentication.

    The name that the browser used is checked too. Otherwise, a website could point its
    own name at this address and read the answer.
    """
    try:
        name = urlsplit(f"//{request.headers.get('host', '')}").hostname
    except ValueError:
        name = None
    client = request.client
    if client is None or not is_loopback(client.host) or not is_loopback(name or ""):
        raise HTTPException(403, "Activity is available only on the computer that runs Nexus")


router = APIRouter(
    prefix="/activity", tags=["activity"], dependencies=[Depends(require_this_computer)]
)


@router.get("", responses={403: {"description": "Not requested from this computer"}})
async def get_activity(
    runtime: RuntimeDependency,
    response: Response,
    period: Period = "24h",
    model: Annotated[
        str | None, Query(max_length=200, description="Empty for requests without a model")
    ] = None,
    outcome: Annotated[
        OutcomeFilter | None, Query(description="Narrows the list, but not the summary")
    ] = None,
) -> Activity:
    """Summarize and list recent requests. Nothing they said is stored or returned."""
    response.headers["Cache-Control"] = "no-store"
    return await runtime.activity.query(period, model, outcome, datetime.now(UTC))
