"""Showing, saving and reloading the settings, on this computer only.

The rules are those of ``core/administration.py``. Nothing here returns keys, paths, or the
recording and the words of a voice.
"""

from collections.abc import Awaitable
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from hic_svnt_nexus.backend.dependencies import read_json_body, require_own_page
from hic_svnt_nexus.core.administration import (
    ChangeResult,
    SettingsAdministration,
    SettingsConflictError,
    SettingsRefusedError,
    list_voices,
)

_MAX_BYTES = 10_000

# This exception to the need for a login is limited to initial development; see the
# specification of the settings page.
router = APIRouter(prefix="/settings", tags=["settings"], dependencies=[Depends(require_own_page)])


class _Reload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    # The file that the client has seen.
    file: str = Field(max_length=64)


class _Change(_Reload):
    changes: dict[str, bool | int | float | str | list[str] | None] = Field(min_length=1)
    reload: bool = False


def _get_administration(request: Request) -> SettingsAdministration:
    administration = request.app.state.administration
    if administration is None:
        raise HTTPException(409, {"code": "no_file"})
    return administration


Administration = Annotated[SettingsAdministration, Depends(_get_administration)]


async def _attempt(
    administration: SettingsAdministration, work: Awaitable[ChangeResult]
) -> dict[str, Any]:
    try:
        result = await work
    except SettingsConflictError as err:
        raise HTTPException(409, {"code": "file_changed"}) from err
    except SettingsRefusedError as err:
        problems = [{"path": path, "reason": reason} for path, reason in err.problems]
        raise HTTPException(422, {"code": "refused", "problems": problems}) from err
    return asdict(result) | {"state": asdict(await administration.state())}


@router.get("")
async def show_settings(administration: Administration, response: Response) -> dict[str, Any]:
    """The saved and the active settings, and where they differ."""
    response.headers["Cache-Control"] = "no-store"
    return asdict(await administration.state())


@router.get("/voices")
def show_voices(_: Administration) -> list[str]:
    """The names of the voices that can be chosen."""
    return list_voices()


@router.patch("")
async def change_settings(request: Request, administration: Administration) -> dict[str, Any]:
    """Save changes, and activate them if ``reload`` is true.

    ``saved`` and ``activated`` are separate: a file may be saved without being active.
    """
    body = await read_json_body(request, _Change, _MAX_BYTES)
    return await _attempt(
        administration, administration.change(body.file, body.changes, body.reload)
    )


@router.post("/reload")
async def reload_settings(request: Request, administration: Administration) -> dict[str, Any]:
    """Activate what is saved, as far as that is possible without a restart."""
    body = await read_json_body(request, _Reload)
    return await _attempt(administration, administration.reload(body.file))
