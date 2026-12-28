"""Time limits and cleanup for one HTTP exchange, shared by the adapters.

Moved here from the Ollama adapter. Each adapter still owns its admission, its error
codes and the meaning of what it receives.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import asynccontextmanager

import httpx

_LOGGER = logging.getLogger(__name__)


def now() -> float:
    """The time of the event loop, which is also the one that its timeouts use."""
    return asyncio.get_running_loop().time()


@asynccontextmanager
async def limit_step(deadline: float, cleanup_timeout: float) -> AsyncGenerator[None]:
    """Limit one step of an exchange, which must not yield to the consumer."""
    # A timeout interrupts only code that waits. Without the checks before and after,
    # data could still be delivered after the deadline.
    if now() >= deadline:
        raise TimeoutError
    # The transport closes its connection when it is interrupted, still within this
    # step. The outer limit ends that too, because each limit interrupts only once.
    async with (
        asyncio.timeout_at(deadline + cleanup_timeout),
        asyncio.timeout_at(deadline),
    ):
        yield
    if now() >= deadline:
        raise TimeoutError


async def close_after_failure(response: httpx.Response, cleanup_timeout: float) -> None:
    """Close ``response`` without replacing the error or cancellation being handled.

    A new cancellation does propagate.
    """
    try:
        async with asyncio.timeout(cleanup_timeout):
            await response.aclose()
    except Exception as error:  # noqa: BLE001 -- any would replace the first one
        _LOGGER.warning("closing a response failed: %s", type(error).__name__)


def raw_body(response: httpx.Response) -> AsyncIterable[bytes]:
    """Return the undecoded body, in chunks as they arrive.

    Unlike ``aiter_raw()``, it does not close the response at its end. That would
    mark the response as closed even if closing fails, and hide it from us.
    """
    if not isinstance(response.stream, httpx.AsyncByteStream):
        raise TypeError("the response has no asynchronous body")
    return response.stream
