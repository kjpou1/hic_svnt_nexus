"""FastAPI application factory."""

import logging

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from hic_svnt_nexus.backend.lifespan import runtime_lifespan
from hic_svnt_nexus.backend.routes import conversations, devices, health
from hic_svnt_nexus.core.config import Settings
from hic_svnt_nexus.core.runtime import NexusRuntime

_LOGGER = logging.getLogger(__name__)


def create_app(settings: Settings) -> FastAPI:
    """Build the application and the runtime it exposes."""
    runtime = NexusRuntime(settings)
    app = FastAPI(
        title=settings.app_name, version=settings.app_version, lifespan=runtime_lifespan(runtime)
    )
    app.state.runtime = runtime
    app.include_router(health.router, prefix="/api")
    app.include_router(devices.router, prefix="/api")
    app.include_router(conversations.router, prefix="/api")

    frontend = settings.backend.frontend_dir
    if frontend.is_dir():
        # Mounted last so that it cannot shadow API routes.
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    else:
        _LOGGER.warning("Frontend directory %s not found; serving the API only", frontend)
    return app
