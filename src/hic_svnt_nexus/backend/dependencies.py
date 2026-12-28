"""Dependencies shared by API routes."""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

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


RuntimeDependency = Annotated[NexusRuntime, Depends(get_runtime)]
