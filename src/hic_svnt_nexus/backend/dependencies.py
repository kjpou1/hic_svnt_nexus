"""Dependencies shared by API routes."""

from typing import Annotated

from fastapi import Depends, Request

from hic_svnt_nexus.core.runtime import NexusRuntime


def get_runtime(request: Request) -> NexusRuntime:
    """Return the runtime owned by the application."""
    return request.app.state.runtime


RuntimeDependency = Annotated[NexusRuntime, Depends(get_runtime)]
