"""The HTTP client that inference providers share."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable

import httpx

_LOGGER = logging.getLogger(__name__)

# For everything but reading, which each profile limits itself.
_NETWORK_TIMEOUT = 5.0
# For giving up a connection whose regular cleanup has already failed.
_DISCARD_TIMEOUT = 1.0


def create_inference_client() -> httpx.AsyncClient:
    """Return a client for inference services. Whoever calls this must close it.

    It ignores proxies from the environment, which could carry local traffic elsewhere.
    """
    # Shared, because creating one takes longer than a whole local connection.
    context = httpx.create_ssl_context(trust_env=False)
    return httpx.AsyncClient(
        transport=IsolatedConnections(
            lambda: httpx.AsyncHTTPTransport(verify=context, trust_env=False)
        ),
        trust_env=False,
        timeout=_NETWORK_TIMEOUT,
    )


class IsolatedConnections(httpx.AsyncBaseTransport):
    """Gives every exchange a transport, and so a connection pool, of its own.

    HTTPX's pool never recovers an entry whose cleanup was interrupted. In a shared
    pool, such entries add up until no request gets a connection. Here, only the
    exchange that was interrupted is affected. The price is that connections are not
    reused.
    """

    def __init__(self, create: Callable[[], httpx.AsyncBaseTransport]) -> None:
        self._create = create
        self._open: set[httpx.AsyncBaseTransport] = set()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        transport = self._create()
        self._open.add(transport)
        try:
            response = await transport.handle_async_request(request)
        except BaseException:
            await self._discard(transport)
            raise
        assert isinstance(response.stream, httpx.AsyncByteStream)
        response.stream = _Body(self, transport, response.stream)
        return response

    async def aclose(self) -> None:
        """Close whatever is still open."""
        for transport in tuple(self._open):
            await self._discard(transport)

    async def close_exchange(
        self, transport: httpx.AsyncBaseTransport, body: httpx.AsyncByteStream
    ) -> None:
        """Close one response and its transport, even if that is interrupted."""
        try:
            await body.aclose()
            await transport.aclose()
        except BaseException as error:
            _LOGGER.warning("Closing a connection was interrupted: %s", type(error).__name__)
            await self._discard(transport)
            raise
        self._open.discard(transport)

    async def _discard(self, transport: httpx.AsyncBaseTransport) -> None:
        """Close ``transport`` without replacing the error being handled.

        A new cancellation does propagate; ``aclose`` then closes the transport later.
        """
        try:
            async with asyncio.timeout(_DISCARD_TIMEOUT):
                await transport.aclose()
        except Exception as error:  # noqa: BLE001 -- any would replace the first one
            _LOGGER.warning("Discarding a connection failed: %s", type(error).__name__)
            return
        self._open.discard(transport)


class _Body(httpx.AsyncByteStream):
    """A response body that is closed together with its transport."""

    def __init__(
        self,
        owner: IsolatedConnections,
        transport: httpx.AsyncBaseTransport,
        body: httpx.AsyncByteStream,
    ) -> None:
        self._owner = owner
        self._transport = transport
        self._body = body

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._body:
            yield chunk

    async def aclose(self) -> None:
        await self._owner.close_exchange(self._transport, self._body)
