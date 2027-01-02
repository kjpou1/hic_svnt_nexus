"""FastAPI application factory."""

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

from hic_svnt_nexus.backend.lifespan import runtime_lifespan
from hic_svnt_nexus.backend.routes import (
    activity,
    administration,
    conversations,
    devices,
    health,
    inference,
    lab,
    mcp,
    voice,
)
from hic_svnt_nexus.core.administration import SettingsAdministration
from hic_svnt_nexus.core.config import Settings, SettingsSource
from hic_svnt_nexus.core.mcp_administration import McpAdministration
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.core.workspace import OwnedWorkspace
from hic_svnt_nexus.lab.fixtures import LastCall

_LOGGER = logging.getLogger(__name__)


class _Frontend(StaticFiles):
    """The files of the page. Browsers may keep them, but must ask whether they changed.

    Without this rule, a browser may guess, and mix scripts of two versions after an update.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(
    settings: Settings,
    env_file: Path | None = None,
    source: SettingsSource | None = None,
    workspace: OwnedWorkspace | None = None,
) -> FastAPI:
    """Build the application and the runtime it exposes.

    ``env_file`` may hold the keys that ``settings`` refer to. ``source`` is where the
    settings come from; without it, they can be neither shown nor changed. ``workspace`` is handed to the
    runtime.
    """
    runtime = NexusRuntime(settings, env_file, workspace)
    app = FastAPI(
        title=settings.app_name, version=settings.app_version, lifespan=runtime_lifespan(runtime)
    )
    app.state.runtime = runtime
    app.state.administration = SettingsAdministration(source, runtime) if source else None
    # Only here. A program that creates a runtime by itself has no MCP servers.
    app.state.mcp = McpAdministration(source, runtime) if source else None
    app.state.last_tool_call = LastCall()
    if settings.inference.enabled:
        # Otherwise, a website could point its own name at this address and use the model
        # through the browser. The runtime has made sure that the address is local.
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=["localhost", "127.0.0.1", "[::1]", settings.backend.host],
        )
    app.include_router(health.router, prefix="/api")
    app.include_router(devices.router, prefix="/api")
    app.include_router(conversations.router, prefix="/api")
    app.include_router(activity.router, prefix="/api")
    app.include_router(inference.router, prefix="/api")
    app.include_router(lab.router, prefix="/api")
    app.include_router(voice.router, prefix="/api")
    app.include_router(administration.router, prefix="/api")
    app.include_router(mcp.router, prefix="/api")

    frontend = settings.backend.frontend_dir
    if frontend.is_dir():
        # Mounted last so that it cannot shadow API routes.
        app.mount("/", _Frontend(directory=frontend, html=True), name="frontend")
    else:
        _LOGGER.warning("Frontend directory %s not found; serving the API only", frontend)
    return app
