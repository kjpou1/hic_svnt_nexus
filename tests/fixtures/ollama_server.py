"""A scripted stand-in for Ollama on a loopback socket."""

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fixtures.inference import Pause
from fixtures.ollama import end, text
from fixtures.satellite import eventually

from hic_svnt_nexus.core.config import InferenceConfig, InferenceProfile

HEAD = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"


class OllamaServer:
    """Answers every request with ``pieces`` of text, ``repeat`` times over.

    A ``Pause`` among the pieces holds the answer there; one as ``headers`` holds it
    before anything is sent. Attributes may be changed between requests.
    """

    def __init__(self, *pieces: str | Pause, repeat: int = 1, headers: Pause | None = None) -> None:
        self.pieces = pieces
        self.repeat = repeat
        self.headers = headers
        self.reason = "stop"
        # Messages of the assistant that answer the next requests, before ``pieces`` do.
        self.messages: list[dict[str, object]] = []
        self.url = ""
        self.requests: list[dict[str, Any]] = []
        # The same, exactly as they arrived.
        self.bodies: list[bytes] = []
        self.open_connections = 0
        self._handlers: dict[asyncio.Task[None], asyncio.StreamWriter] = {}

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._handlers[task] = writer
        self.open_connections += 1
        try:
            while True:
                head = (await reader.readuntil(b"\r\n\r\n")).lower()
                length = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
                self.bodies.append(await reader.readexactly(length))
                self.requests.append(json.loads(self.bodies[-1]))
                # Notices a client that leaves, also during a pause.
                async with asyncio.TaskGroup() as group:
                    answer = group.create_task(self._answer(writer))
                    watch = group.create_task(_until_closed(reader))
                    await asyncio.wait([answer, watch], return_when=asyncio.FIRST_COMPLETED)
                    if watch.done():
                        answer.cancel()
                        return
                    watch.cancel()
        except* (asyncio.IncompleteReadError, ConnectionError):
            pass  # The client has closed the connection.
        finally:
            self.open_connections -= 1
            writer.close()

    async def _answer(self, writer: asyncio.StreamWriter) -> None:
        if self.headers is not None:
            await _hold(self.headers)
        writer.write(HEAD)
        special = self.messages.pop(0) if self.messages else None
        if special is not None:
            _write(
                writer, {"message": {"role": "assistant", "content": ""} | special, "done": False}
            )
        for _ in range(0 if special else self.repeat):
            for piece in self.pieces:
                if isinstance(piece, Pause):
                    await _hold(piece)
                else:
                    _write(writer, text(piece))
                    await writer.drain()
        _write(writer, end(done_reason=self.reason, prompt_eval_count=12, eval_count=5))
        writer.write(b"0\r\n\r\n")
        await writer.drain()

    async def stop(self) -> None:
        for writer in self._handlers.values():
            writer.close()
        if self._handlers:
            _, pending = await asyncio.wait(self._handlers, timeout=5)
            assert not pending

    def settings(self, **limits: object) -> InferenceConfig:
        """Return enabled inference with this server."""
        profile = InferenceProfile.model_validate(
            {
                "provider": "ollama",
                "adapter": "ollama_native",
                "base_url": self.url,
                "model": "scripted",
            }
            | limits
        )
        return InferenceConfig(enabled=True, active_profile="any", profiles={"any": profile})


async def _hold(pause: Pause) -> None:
    pause.entered.set()
    await pause.open.wait()


async def _until_closed(reader: asyncio.StreamReader) -> None:
    # Clients send nothing during an answer, so this returns only at the end.
    await reader.read(1)


def _write(writer: asyncio.StreamWriter, record: dict[str, object]) -> None:
    data = json.dumps(record, ensure_ascii=False).encode() + b"\n"
    writer.write(b"%x\r\n%s\r\n" % (len(data), data))


@asynccontextmanager
async def ollama_serving(server: OllamaServer) -> AsyncGenerator[OllamaServer]:
    """Listen on a free port. The clients must be closed before leaving."""
    listener = await asyncio.start_server(server.handle, "127.0.0.1", 0)
    server.url = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
    try:
        yield server
        await eventually(lambda: server.open_connections == 0)
    finally:
        listener.close()
        await server.stop()
