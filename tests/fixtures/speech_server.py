"""A scripted speech service on a loopback socket."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

from fixtures.inference import Pause


def head(status: str = "200 OK", headers: dict[str, str] | None = None) -> bytes:
    lines = [f"HTTP/1.1 {status}", "Transfer-Encoding: chunked"]
    lines += [f"{name}: {value}" for name, value in (headers or {}).items()]
    return "\r\n".join([*lines, "", ""]).encode()


def chunk(data: bytes) -> bytes:
    return b"%x\r\n%s\r\n" % (len(data), data)


class SpeechServer:
    """Reads a whole request, writes its answer, and closes the connection."""

    def __init__(self) -> None:
        self.answer: Sequence[bytes | Pause] = ()
        # Holds the request before it is read, so that sending a large one waits.
        self.before_reading: Pause | None = None
        self.url = ""
        self.requests: list[bytes] = []
        self.open_connections = 0
        self._handlers: dict[asyncio.Task[None], asyncio.StreamWriter] = {}

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._handlers[task] = writer
        self.open_connections += 1
        try:
            if self.before_reading is not None:
                self.before_reading.entered.set()
                await self.before_reading.open.wait()
            top = await reader.readuntil(b"\r\n\r\n")
            length = int(top.lower().split(b"content-length: ")[1].split(b"\r\n")[0])
            self.requests.append(top + await reader.readexactly(length))
            left = asyncio.create_task(reader.read(1))
            sent = asyncio.create_task(self._send(writer))
            _, pending = await asyncio.wait([left, sent], return_when=asyncio.FIRST_COMPLETED)
            for other in pending:
                other.cancel()
            await asyncio.wait([left, sent])
        except (asyncio.IncompleteReadError, ConnectionError):
            pass  # The client has closed the connection.
        finally:
            self.open_connections -= 1
            writer.close()

    async def _send(self, writer: asyncio.StreamWriter) -> None:
        for step in self.answer:
            if isinstance(step, Pause):
                step.entered.set()
                await step.open.wait()
            else:
                writer.write(step)
                await writer.drain()

    async def stop(self) -> None:
        for writer in self._handlers.values():
            writer.close()
        if self._handlers:
            _, pending = await asyncio.wait(self._handlers, timeout=5)
            assert not pending


@asynccontextmanager
async def speech_serving() -> AsyncGenerator[SpeechServer]:
    """Listen on a free port. The clients must be closed before leaving."""
    server = SpeechServer()
    listener = await asyncio.start_server(server.handle, "127.0.0.1", 0, limit=2**16)
    server.url = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
    try:
        yield server
    finally:
        listener.close()
        await server.stop()
