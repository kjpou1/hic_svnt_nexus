"""Dependencies shared by API routes."""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError

from hic_svnt_nexus.core.config import is_loopback
from hic_svnt_nexus.core.runtime import NexusRuntime


def get_runtime(request: Request) -> NexusRuntime:
    """Return the runtime owned by the application."""
    return request.app.state.runtime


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
        raise HTTPException(403, "This is available only on the computer that runs Nexus")


def require_own_page(
    request: Request, _local: Annotated[None, Depends(require_this_computer)]
) -> None:
    """Refuse other computers, and other websites in a browser of this one.

    Browsers add these headers themselves, so a website cannot avoid them. Without them,
    the request does not come from a website.
    """
    origin = request.headers.get("origin")
    here = f"{request.url.scheme}://{request.headers.get('host', '')}"
    foreign = origin is not None and origin.lower() != here.lower()
    if foreign or request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        raise HTTPException(403, "This cannot be used by other websites")


async def read_json_body[S: BaseModel](
    request: Request, model: type[S], max_bytes: int = 1000
) -> S:
    """Check the content type and the content.

    The type is checked here and not left to FastAPI: a website may send some others
    without asking for permission.
    """
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(415, "The settings must be sent as application/json")
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > max_bytes:
            raise HTTPException(413, "The settings are too long")
    try:
        return model.model_validate_json(bytes(body))
    except ValidationError as err:
        raise RequestValidationError(err.errors(include_url=False, include_input=False)) from err


RuntimeDependency = Annotated[NexusRuntime, Depends(get_runtime)]
