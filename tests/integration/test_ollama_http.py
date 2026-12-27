"""The Ollama adapter with HTTPX's real transport and a scripted server on loopback."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
from fixtures.ollama import PROFILE, REQUEST, STARTED, end, line, text
from fixtures.satellite import eventually
from fixtures.tasks import running
from pydantic import HttpUrl

from hic_svnt_nexus.harness.inference import (
    InferenceError,
    InferenceEvent,
    InferenceFinished,
    TextDelta,
)
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider

HEAD = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
FINISHED = [STARTED, TextDelta("a"), InferenceFinished("stop")]


def chunk(data: bytes) -> bytes:
    return b"%x\r\n%s\r\n" % (len(data), data)


ANSWER = HEAD + chunk(line(text("a"))) + chunk(line(end())) + b"0\r\n\r\n"


class Server:
    """Gives the same answer to every request, and keeps its connections open."""

    def __init__(self, answer: bytes) -> None:
        self._answer = answer
        self.url = ""
        self.connections = 0
        self.open_connections = 0
        self.answered = asyncio.Event()
        self._handlers: dict[asyncio.Task[None], asyncio.StreamWriter] = {}

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._handlers[task] = writer
        self.connections += 1
        self.open_connections += 1
        try:
            while True:
                head = (await reader.readuntil(b"\r\n\r\n")).lower()
                length = head.split(b"content-length: ")[1].split(b"\r\n")[0]
                await reader.readexactly(int(length))
                writer.write(self._answer)
                await writer.drain()
                self.answered.set()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass  # The client has closed the connection.
        finally:
            self.open_connections -= 1
            writer.close()

    async def stop(self) -> None:
        """Close all connections, which ends their tasks, and wait for that."""
        for writer in self._handlers.values():
            writer.close()
        if self._handlers:
            _, pending = await asyncio.wait(self._handlers, timeout=5)
            assert not pending


@asynccontextmanager
async def serving(answer: bytes) -> AsyncGenerator[Server]:
    server = Server(answer)
    listener = await asyncio.start_server(server.handle, "127.0.0.1", 0)
    server.url = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
    try:
        yield server
        # Every test closes its client first, which ends the connections.
        await eventually(lambda: server.open_connections == 0)
    finally:
        listener.close()
        await server.stop()


def connect(client: httpx.AsyncClient, server: Server, **changes: object) -> OllamaProvider:
    profile = PROFILE.model_copy(update={"base_url": HttpUrl(server.url), **changes})
    return OllamaProvider(client, profile)


async def collect(provider: OllamaProvider) -> list[InferenceEvent]:
    return [event async for event in provider.stream(REQUEST)]


@pytest.mark.parametrize(
    "answer",
    [b"", HEAD, HEAD + chunk(line(text("a")))],
    ids=["before the headers", "before the body", "within the body"],
)
async def test_silence_ends_an_invocation(answer: bytes) -> None:
    async with serving(answer) as server, httpx.AsyncClient(trust_env=False) as client:
        with pytest.raises(InferenceError) as caught:
            # Shorter than the client's own read timeout, which must not be the one that ends it.
            async with asyncio.timeout(2):
                await collect(connect(client, server, read_timeout=0.05))
        assert caught.value.code == "timeout"
        assert caught.value.__context__ is None
        # The connection is closed, although the client stays open.
        await eventually(lambda: server.open_connections == 0)
        assert not client.is_closed


async def test_connection_is_reused_after_success() -> None:
    async with serving(ANSWER) as server, httpx.AsyncClient(trust_env=False) as client:
        provider = connect(client, server)
        for _ in range(3):
            assert await collect(provider) == FINISHED
        assert server.connections == 1


@pytest.mark.parametrize("deadline_rounds", [0, 1, 2, 3])
async def test_cancellation_wins_over_the_read_timeout(
    monkeypatch: pytest.MonkeyPatch, deadline_rounds: int
) -> None:
    """Whichever comes first: the transport's own timeout must not hide the request."""
    async with (
        serving(HEAD) as server,
        httpx.AsyncClient(trust_env=False) as client,
        running(collect(connect(client, server)), server.answered) as task,
    ):
        # Until the client has the headers and waits for the body.
        await asyncio.sleep(0.05)
        loop = asyncio.get_running_loop()
        real = loop.time
        monkeypatch.setattr(loop, "time", lambda: real() + PROFILE.read_timeout + 1)
        for _ in range(deadline_rounds):
            await asyncio.sleep(0)
        assert not task.done()
        task.cancel()
        await asyncio.wait([task], timeout=5)
        assert task.cancelled()


class InterruptedClose(httpx.AsyncBaseTransport):
    """HTTPX's transport, where closing the first responses is interrupted."""

    def __init__(self, how: str, limits: httpx.Limits, times: int = 1) -> None:
        self._transport = httpx.AsyncHTTPTransport(trust_env=False, limits=limits)
        self._how = how
        self._times = times

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._transport.handle_async_request(request)
        assert isinstance(response.stream, httpx.AsyncByteStream)
        response.stream = _InterruptedStream(
            response.stream, self._how if self._times > 0 else None
        )
        self._times -= 1
        return response

    async def aclose(self) -> None:
        await self._transport.aclose()


class _InterruptedStream(httpx.AsyncByteStream):
    def __init__(self, stream: httpx.AsyncByteStream, how: str | None) -> None:
        self._stream = stream
        self._how = how

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for data in self._stream:
            yield data

    async def aclose(self) -> None:
        if self._how == "cancellation":
            # Takes effect where the transport first waits while closing.
            task = asyncio.current_task()
            assert task is not None
            task.cancel()
        elif self._how == "limit":
            await asyncio.Event().wait()
        await self._stream.aclose()


async def interrupt(provider: OllamaProvider, how: str) -> None:
    """Run the invocation whose cleanup is interrupted."""
    started = asyncio.Event()
    started.set()
    async with running(collect(provider), started) as task:
        await asyncio.wait([task], timeout=5)
        assert task.done(), "the cleanup is not limited"
    if how == "cancellation":
        assert task.cancelled()
    else:
        error = task.exception()
        assert isinstance(error, InferenceError)
        assert error.code == "timeout"


@pytest.mark.parametrize("how", ["cancellation", "limit"])
async def test_requests_work_after_an_interrupted_cleanup(how: str) -> None:
    transport = InterruptedClose(how, httpx.Limits(max_connections=2))
    async with serving(ANSWER) as server, httpx.AsyncClient(transport=transport) as client:
        provider = connect(client, server, cleanup_timeout=0.05)
        await interrupt(provider, how)
        for _ in range(3):
            assert await collect(provider) == FINISHED
        assert not client.is_closed
        # The first connection was lost, and the second one is reused.
        assert server.connections == 2
        assert server.open_connections == 2


@pytest.mark.parametrize("connections", [1, 3])
@pytest.mark.parametrize("how", ["cancellation", "limit"])
async def test_interrupted_cleanups_can_use_up_the_client(how: str, connections: int) -> None:
    """Documented limitation: HTTPX frees it only when the client is closed."""
    transport = InterruptedClose(how, httpx.Limits(max_connections=connections), times=connections)
    timeout = httpx.Timeout(5, pool=0.05)
    async with (
        serving(ANSWER) as server,
        httpx.AsyncClient(transport=transport, timeout=timeout) as client,
    ):
        provider = connect(client, server, cleanup_timeout=0.05)
        for _ in range(connections):
            await interrupt(provider, how)
        # Admitted, but no connection is left. This is refused in time, and as a failure.
        for _ in range(2):
            with pytest.raises(InferenceError) as caught:
                await collect(provider)
            assert caught.value.code == "timeout"
        assert not client.is_closed
