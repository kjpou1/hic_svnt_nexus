"""Recent requests, read from the stored records."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime

from hic_svnt_nexus.backend.dependencies import RuntimeDependency, require_this_computer
from hic_svnt_nexus.observability.activity import Activity, OriginFilter, OutcomeFilter, Period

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
    client: Annotated[
        str | None, Query(max_length=200, description="Such as http, or the name of a device")
    ] = None,
    origin: Annotated[
        OriginFilter | None, Query(description="What the requests were made for")
    ] = None,
    outcome: Annotated[
        OutcomeFilter | None, Query(description="Narrows the list, but not the summary")
    ] = None,
    run: Annotated[
        str | None,
        Query(
            pattern="^[0-9a-f]{1,32}$",
            description="The identifier of a run, or how it begins. Narrows only the list",
        ),
    ] = None,
    since: Annotated[
        AwareDatetime | None, Query(alias="from", description="Narrows the period further")
    ] = None,
    until: Annotated[AwareDatetime | None, Query(alias="to")] = None,
) -> Activity:
    """Summarize and list recent requests. Nothing they said is stored or returned."""
    response.headers["Cache-Control"] = "no-store"
    return await runtime.activity.query(
        period,
        model,
        outcome,
        datetime.now(UTC),
        client=client,
        origin=origin,
        run=run,
        since=since,
        until=until,
    )
