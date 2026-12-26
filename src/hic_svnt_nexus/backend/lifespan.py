"""Runtime startup and shutdown tied to the FastAPI lifespan."""

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI

from hic_svnt_nexus.core.runtime import NexusRuntime


def runtime_lifespan(
    runtime: NexusRuntime,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """Return a lifespan that runs ``runtime`` while the application serves."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        try:
            await runtime.start()
            yield
        finally:
            await runtime.stop()

    return lifespan
