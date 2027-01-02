"""Managing MCP servers, on this computer only. Only ``discover`` contacts one.

The rules are those of ``core/mcp_administration.py`` and ADR 0015. No key is accepted or
returned: only the name of its variable, and whether .env has a value for it.
"""

from collections.abc import Awaitable
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from hic_svnt_nexus.backend.dependencies import read_json_body, require_own_page
from hic_svnt_nexus.core.config import Credits
from hic_svnt_nexus.core.config_files import SettingsConflictError, SettingsRefusedError
from hic_svnt_nexus.core.mcp_administration import (
    Association,
    McpAdministration,
    McpState,
    NotActivatedError,
    NotConfirmedError,
    ServerEntry,
    UnknownServerError,
)
from hic_svnt_nexus.core.prompts import can_search_web
from hic_svnt_nexus.integrations.mcp.contact import AccessDeniedError

_MAX_BYTES = 10_000

# A limited exception to the need for a login; see ADR 0015.
router = APIRouter(prefix="/mcp", tags=["mcp"], dependencies=[Depends(require_own_page)])

Text = Annotated[str, Field(max_length=2000)]


class _Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    # The version that the client has seen; none without a file.
    file: str | None = Field(max_length=64)


class _Nothing(BaseModel):
    """*Disable* must never fail because of the version of the file, and *discover* reads it."""

    model_config = ConfigDict(extra="forbid", strict=True)


class _Edit(_Change):
    url: Text
    auth: Text
    api_key_env: Text | None = None
    connection_timeout: float
    request_timeout: float

    def entry(self) -> ServerEntry:
        return ServerEntry(
            self.url, self.auth, self.api_key_env, self.connection_timeout, self.request_timeout
        )


class _Add(_Edit):
    name: Text


class _Enable(_Change):
    # What the person has confirmed.
    origin: Text
    api_key_env: Text | None


class _Permit(_Change):
    tool: Text
    # Of the definition that the person has read. Without one, the permission is withdrawn.
    fingerprint: Annotated[str, Field(max_length=200)] | None
    # Also for the voice. Without it, an earlier approval for the voice ends.
    voice: bool = False


class _Credits(_Change):
    tool: Text
    # What one call uses. Without a number, it is no longer configured.
    credits: Credits | None


class _Association(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    url: Text
    auth: Text
    api_key_env: Text | None


class _Activate(_Change):
    confirmed: dict[Text, _Association] = Field(default={}, max_length=100)


def _get_administration(request: Request) -> McpAdministration:
    administration = request.app.state.mcp
    if administration is None:
        raise HTTPException(409, {"code": "no_file"})
    return administration


Administration = Annotated[McpAdministration, Depends(_get_administration)]


async def _attempt(work: Awaitable[McpState]) -> dict[str, Any]:
    try:
        return asdict(await work)
    except UnknownServerError as err:
        raise HTTPException(404, {"code": "unknown_server"}) from err
    except SettingsConflictError as err:
        raise HTTPException(409, {"code": "file_changed"}) from err
    except NotActivatedError as err:
        raise HTTPException(409, {"code": "not_activated"}) from err
    except AccessDeniedError as err:
        raise HTTPException(409, {"code": err.code}) from err
    except NotConfirmedError as err:
        raise HTTPException(409, {"code": "not_confirmed"}) from err
    except SettingsRefusedError as err:
        problems = [{"field": name, "reason": reason} for name, reason in err.problems]
        raise HTTPException(422, {"code": "refused", "problems": problems}) from err


@router.get("")
async def show_servers(administration: Administration, response: Response) -> dict[str, Any]:
    """The servers that are active, and whether the file says something else."""
    response.headers["Cache-Control"] = "no-store"
    return asdict(await administration.state())


@router.post("/servers", status_code=201)
async def add_server(request: Request, administration: Administration) -> dict[str, Any]:
    """Save a new server. It is disabled, whatever is sent."""
    body = await read_json_body(request, _Add, _MAX_BYTES)
    return await _attempt(administration.add(body.file, body.name, body.entry()))


@router.patch("/servers/{name}")
async def edit_server(
    name: str, request: Request, administration: Administration
) -> dict[str, Any]:
    """Save another entry. A changed address, access or variable disables the server."""
    body = await read_json_body(request, _Edit, _MAX_BYTES)
    return await _attempt(administration.edit(body.file, name, body.entry()))


@router.delete("/servers/{name}")
async def delete_server(
    name: str, request: Request, administration: Administration
) -> dict[str, Any]:
    body = await read_json_body(request, _Change)
    return await _attempt(administration.delete(body.file, name))


@router.post("/servers/{name}/enable")
async def enable_server(
    name: str, request: Request, administration: Administration
) -> dict[str, Any]:
    """Permit contact, if origin and variable are the ones that the person has confirmed."""
    body = await read_json_body(request, _Enable, _MAX_BYTES)
    return await _attempt(administration.enable(body.file, name, body.origin, body.api_key_env))


@router.post("/servers/{name}/disable")
async def disable_server(
    name: str, request: Request, administration: Administration
) -> dict[str, Any]:
    """Turn a server off at once, also while the file has changed or is not usable."""
    await read_json_body(request, _Nothing)
    return await _attempt(administration.disable(name))


@router.post("/servers/{name}/discover")
async def discover_tools(
    name: str, request: Request, administration: Administration
) -> dict[str, Any]:
    """**Contact a server** and ask for its tools. Nothing that a person wrote is sent.

    A contact that fails is an answer too: ``contact`` in the state says how it ended.
    """
    await read_json_body(request, _Nothing)
    return await _attempt(administration.discover(name))


@router.get("/servers/{name}/tools")
async def show_tools(
    name: str, administration: Administration, response: Response
) -> dict[str, Any]:
    """The tools of the last discovery, complete and as the server describes them."""
    response.headers["Cache-Control"] = "no-store"
    discovery = administration.servers.discovery(name)
    if discovery is None:
        raise HTTPException(404, {"code": "not_discovered"})
    return {
        "at": discovery.at,
        "tools": [
            {
                "name": tool.name,
                "description": tool.definition.description,
                "input_schema": tool.definition.input_schema,
                "fingerprint": tool.definition.fingerprint,
                "claims": tool.claims,
                # Only such a tool can be approved for the voice.
                "searches_web": can_search_web([tool.definition]),
            }
            for tool in discovery.tools
        ],
        "skipped": [{"name": tool, "reason": reason} for tool, reason in discovery.skipped],
    }


@router.post("/servers/{name}/permissions")
async def change_permission(
    name: str, request: Request, administration: Administration
) -> dict[str, Any]:
    """Permit a tool for agents, or withdraw it. The chat uses it without asking anybody."""
    body = await read_json_body(request, _Permit, _MAX_BYTES)
    return await _attempt(
        administration.permit(body.file, name, body.tool, body.fingerprint, voice=body.voice)
    )


@router.post("/servers/{name}/credits")
async def change_credits(
    name: str, request: Request, administration: Administration
) -> dict[str, Any]:
    """Configure what one call of a tool uses. It is recorded with each call from now on."""
    body = await read_json_body(request, _Credits, _MAX_BYTES)
    return await _attempt(administration.set_credits(body.file, name, body.tool, body.credits))


@router.post("/activate")
async def activate_file(request: Request, administration: Administration) -> dict[str, Any]:
    """Use what an editor has written, with each association that was confirmed."""
    # Many servers may have to be confirmed at once.
    body = await read_json_body(request, _Activate, _MAX_BYTES * 10)
    confirmed = {
        name: Association(entry.url, entry.auth, entry.api_key_env)
        for name, entry in body.confirmed.items()
    }
    return await _attempt(administration.activate(body.file, confirmed))
