"""Wyoming TCP transport."""

import asyncio
import logging
from collections.abc import Callable

from wyoming.client import AsyncTcpClient
from wyoming.event import Event

from hic_svnt_nexus.devices.base import DeviceConnectionError, DeviceProtocolError

_LOGGER = logging.getLogger(__name__)
_CLOSE_TIMEOUT = 2.0


class WyomingClient:
    """One TCP connection, reporting failures as device errors.

    ``read`` must only be called from a single task. ``send`` may be called
    from any task.
    """

    def __init__(
        self,
        host: str,
        port: int,
        timeout: float,
        observe: Callable[[bool, Event], None] | None = None,
    ) -> None:
        """``observe`` is told of each event, and whether it was sent."""
        self._address = f"{host}:{port}"
        self._timeout = timeout
        self._client = AsyncTcpClient(host, port, connect_timeout=timeout)
        self._send_lock = asyncio.Lock()
        self._observe = observe
        self._closed = False

    async def connect(self) -> None:
        try:
            await self._client.connect()
        except TimeoutError as err:
            raise DeviceConnectionError(
                f"timed out connecting to {self._address} after {self._timeout:g}s"
            ) from err
        except OSError as err:
            raise DeviceConnectionError(f"cannot connect to {self._address}: {err}") from err

    async def read(self) -> Event:
        """Return the next event, waiting indefinitely."""
        try:
            event = await self._client.read_event()
        except (OSError, EOFError) as err:
            raise DeviceConnectionError(f"connection lost: {err}") from err
        except (KeyError, TypeError, AttributeError) as err:
            raise DeviceProtocolError(f"malformed Wyoming event: {err!r}") from err
        if event is None:
            # The library reports end of stream and undecodable headers alike.
            raise DeviceConnectionError("connection closed by device or stream unreadable")
        if self._observe is not None:
            self._observe(False, event)
        return event

    async def send(self, event: Event, commit: Callable[[], None] | None = None) -> None:
        """Send one event; concurrent calls are serialized.

        ``commit`` is called when it is this event's turn, and may refuse it by raising.
        Nothing can come between it and the write. Once it has returned, the whole event
        goes to the connection, even if the caller is cancelled while that drains.
        """
        try:
            async with asyncio.timeout(self._timeout), self._send_lock:
                if self._closed:
                    raise DeviceConnectionError("the connection was closed")
                if commit is not None:
                    commit()
                if self._observe is not None:
                    # Before the answer can arrive.
                    self._observe(True, event)
                await self._client.write_event(event)
        except TimeoutError as err:
            raise DeviceConnectionError(f"timed out sending {event.type}") from err
        except OSError as err:
            raise DeviceConnectionError(f"connection lost while sending: {err}") from err

    async def close(self) -> None:
        """Close the connection; safe to call in any state."""
        self._closed = True
        try:
            async with asyncio.timeout(_CLOSE_TIMEOUT):
                await self._client.disconnect()
        except OSError as err:  # includes TimeoutError
            _LOGGER.debug("Closing %s: %r", self._address, err)
