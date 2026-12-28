"""Streaming to clients that may stop reading."""

import asyncio
import logging
from collections.abc import AsyncIterable

from starlette.responses import StreamingResponse
from starlette.types import Message, Send

_LOGGER = logging.getLogger(__name__)


class _ClientStalled(Exception):
    """The client did not accept a piece of the response in time."""


class LimitedStreamingResponse(StreamingResponse):
    """A stream that ends if the client does not accept the next piece in time.

    This limits delivery only. How long the content may take to produce is up to its
    source, which cannot notice a slow client: it is suspended until asked for more.

    A client that reads very slowly may be cut off too. The connection stays open
    until the client goes away, because ASGI offers no way to abort it.
    """

    def __init__(
        self,
        content: AsyncIterable[str],
        *,
        send_timeout: float,
        media_type: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(content, media_type=media_type, headers=headers)
        self._send_timeout = send_timeout

    async def stream_response(self, send: Send) -> None:
        async def limited_send(message: Message) -> None:
            limit = asyncio.timeout(self._send_timeout)
            try:
                async with limit:
                    await send(message)
            except TimeoutError:
                if limit.expired():
                    raise _ClientStalled from None
                raise

        try:
            await super().stream_response(limited_send)
        except _ClientStalled:
            # Returning is enough: whoever owns the content closes it with the request.
            _LOGGER.warning(
                "A client accepted no data for %g s; its response was abandoned",
                self._send_timeout,
            )
