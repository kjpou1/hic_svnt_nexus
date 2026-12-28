"""Reproduction for EXP-008: HTTP backpressure and stalled consumers.

Run from the repository root:

    uv run --frozen python docs/learning/experiments/EXP-008/reproduce.py --loop uvloop

Everything is local: a scripted server stands in for Ollama, and Nexus listens on a
free loopback port. The application, its route, Uvicorn, HTTPX and ``OllamaProvider``
are the real ones. ``PrototypeEngine`` is not: at this revision, ``AgentEngine`` has no
inference branch. Nothing here is a proposed implementation.
"""

import argparse
import asyncio
import json
import logging
import random
import socket
import ssl
import time
from collections import Counter
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from importlib.metadata import version

import httpx
import uvicorn
from fastapi.responses import StreamingResponse

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.backend.routes import conversations as route
from hic_svnt_nexus.core.config import InferenceProfile, Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.context import (
    ConversationBusyError,
    ConversationId,
    ConversationLease,
    RunId,
    RunRequest,
    Turn,
)
from hic_svnt_nexus.harness.events import AssistantResponse, RunCompleted, RunFailed, RunStarted
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceError,
    InferenceRequest,
    Message,
    TextDelta,
)
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider

RUN = RunId("0" * 32)
ENDLESS = 1_000_000
SEND_LIMIT = 1.0


@dataclass(frozen=True)
class AnswerDelta:
    run_id: RunId
    text: str
    type: str = "answer_delta"


class PrototypeEngine:
    """Owns the conversation as ``AgentEngine`` does, and streams from a provider."""

    def __init__(self, runtime: NexusRuntime, provider: OllamaProvider) -> None:
        self._store = runtime.conversations
        self._provider = provider
        self.sent = 0

    @asynccontextmanager
    async def open_run(self, request: RunRequest) -> AsyncGenerator[AsyncGenerator[object]]:
        lease = self._store.claim(request.conversation_id)
        try:
            async with aclosing(self._execute(request, lease)) as events:
                yield events
        finally:
            lease.release()

    async def _execute(
        self, request: RunRequest, lease: ConversationLease
    ) -> AsyncGenerator[object]:
        yield RunStarted(RUN, request.conversation_id)
        model_input = InferenceRequest((Message("user", request.text),), GenerationOptions(1000))
        text = ""
        try:
            async with aclosing(self._provider.stream(model_input)) as events:
                async for event in events:
                    if isinstance(event, TextDelta):
                        text += event.text
                        yield AnswerDelta(RUN, event.text)
                        self.sent += 1  # Reached once the route asks for the next event.
        except InferenceError as err:
            lease.release()
            yield RunFailed(RUN, "internal_error", err.code)
            return
        lease.commit(Turn(request.text, text))
        lease.release()
        yield RunCompleted(RUN, AssistantResponse(text, "answered"))


class FakeOllama:
    """Sends ``records`` pieces of text, ``pause`` seconds apart, to every request."""

    def __init__(self, records: int, pause: float = 0, headers: bool = True) -> None:
        self._records = records
        self._pause = pause
        self._headers = headers
        self.open = 0
        self._handlers: dict[asyncio.Task[None], asyncio.StreamWriter] = {}

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._handlers[task] = writer
        self.open += 1
        try:
            while True:
                head = (await reader.readuntil(b"\r\n\r\n")).lower()
                await reader.readexactly(int(head.split(b"content-length: ")[1].split(b"\r\n")[0]))
                if not self._headers:
                    await reader.read()  # Until the client closes the connection.
                    return
                await self._answer(reader, writer)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass  # The client has closed the connection.
        finally:
            self.open -= 1
            writer.close()

    async def _answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        def write(content: str, **end: object) -> None:
            record: dict[str, object] = {"message": {"role": "assistant", "content": content}}
            line = json.dumps(record | {"done": False} | end).encode() + b"\n"
            writer.write(b"%x\r\n%s\r\n" % (len(line), line))

        writer.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
        for _ in range(self._records):
            write("text")
            await writer.drain()
            if self._pause:
                try:
                    async with asyncio.timeout(self._pause):
                        await reader.read(1)
                    return
                except TimeoutError:
                    pass
        write("", done=True, done_reason="stop")
        writer.write(b"0\r\n\r\n")
        await writer.drain()

    async def stop(self) -> None:
        for writer in self._handlers.values():
            writer.close()
        if self._handlers:
            await asyncio.wait(self._handlers, timeout=5)


@asynccontextmanager
async def listening(ollama: FakeOllama) -> AsyncGenerator[str]:
    listener = await asyncio.start_server(ollama.handle, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
    finally:
        listener.close()
        await ollama.stop()


def profile(url: str, **limits: object) -> InferenceProfile:
    return InferenceProfile.model_validate(
        {"provider": "ollama", "adapter": "ollama_native", "base_url": url, "model": "any"} | limits
    )


class Nexus:
    """The running application, and what can be observed of its resources."""

    def __init__(self, ollama: FakeOllama, client: httpx.AsyncClient, url: str, **limits: object):
        self.ollama = ollama
        self.client = client
        self.provider = OllamaProvider(client, profile(url, **limits))
        self.app = create_app(Settings())
        self.runtime: NexusRuntime = self.app.state.runtime
        self.engine = PrototypeEngine(self.runtime, self.provider)
        self.app.state.runtime.agent = self.engine
        self.server = uvicorn.Server(
            uvicorn.Config(self.app, port=0, log_config=None, timeout_graceful_shutdown=1)
        )

    @property
    def port(self) -> int:
        return self.server.servers[0].sockets[0].getsockname()[1]

    def is_busy(self, conversation: str) -> bool:
        try:
            self.runtime.conversations.claim(ConversationId(conversation)).release()
        except ConversationBusyError:
            return True
        return False

    async def until_busy(self, conversation: str) -> bool:
        return await wait_until(lambda: self.is_busy(conversation), 1)

    async def until_free(self, conversation: str, limit: float) -> bool:
        return await wait_until(lambda: not self.is_busy(conversation), limit)

    async def until_sent(self, deltas: int, limit: float) -> bool:
        return await wait_until(lambda: self.engine.sent == deltas, limit)

    def state(self, conversation: str) -> str:
        return (
            f"conversation {'HELD' if self.is_busy(conversation) else 'free'}, "
            f"places taken {self.provider._active}, "
            f"connections to Ollama {self.ollama.open}, "
            f"server tasks {len(self.server.server_state.tasks)}, "
            f"client connections {len(self.server.server_state.connections)}, "
            f"deltas sent {self.engine.sent}"
        )

    async def create(self) -> str:
        async with httpx.AsyncClient(trust_env=False) as client:
            response = await client.post(f"http://127.0.0.1:{self.port}/api/conversations")
            return response.json()["id"]

    async def send(self, conversation: str) -> str:
        url = f"http://127.0.0.1:{self.port}/api/conversations/{conversation}/messages"
        async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
            response = await client.post(url, json={"text": "hello"})
        last = json.loads(response.text.splitlines()[-1])
        return (
            f"HTTP {response.status_code}, {last.get('type', 'refused')} {last.get('message', '')}"
        )

    def connect(self, conversation: str) -> socket.socket:
        """Send a message over a plain socket, which reads only when told to."""
        body = b'{"text":"hello"}'
        connection = socket.create_connection(("127.0.0.1", self.port))
        connection.sendall(
            b"POST /api/conversations/%s/messages HTTP/1.1\r\nHost: localhost\r\n"
            b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n%s"
            % (conversation.encode(), len(body), body)
        )
        connection.setblocking(False)
        return connection


@asynccontextmanager
async def running(
    ollama: FakeOllama, connections: int = 100, **limits: object
) -> AsyncGenerator[Nexus]:
    async with (
        listening(ollama) as url,
        httpx.AsyncClient(
            trust_env=False, timeout=5, limits=httpx.Limits(max_connections=connections)
        ) as client,
    ):
        nexus = Nexus(ollama, client, url, **limits)
        serving = asyncio.create_task(nexus.server.serve())
        await wait_until(lambda: nexus.server.started, 5)
        try:
            yield nexus
        finally:
            nexus.server.should_exit = True
            await serving


async def read(connection: socket.socket, size: int, pause: float) -> tuple[bytes, float]:
    """Read to the end of the run; return the last bytes and the duration."""
    loop = asyncio.get_running_loop()
    started = time.monotonic()
    tail = b""
    while b'"run_completed"' not in tail and b'"run_failed"' not in tail:
        try:
            async with asyncio.timeout(5):
                data = await loop.sock_recv(connection, size)
        except (TimeoutError, ConnectionError):
            break
        if not data:
            break
        tail = (tail + data)[-1_000_000:]
        await asyncio.sleep(pause)
    return tail, time.monotonic() - started


def ending(tail: bytes) -> str:
    for kind in (b"run_completed", b"run_failed"):
        if b'"%s"' % kind in tail:
            detail = " (timeout)" if b'"message": "timeout"' in tail else ""
            return kind.decode() + detail
    return "no terminal event"


async def wait_until(condition: Callable[[], bool], limit: float) -> bool:
    end = time.monotonic() + limit
    while not condition():
        if time.monotonic() > end:
            return False
        await asyncio.sleep(0.005)
    return True


# Experiments


async def stall() -> None:
    print("\n== 1. A client that stops reading; overall_timeout 3 s, one place")
    async with running(FakeOllama(ENDLESS), overall_timeout=3, cleanup_timeout=1) as nexus:
        conversation = await nexus.create()
        connection = nexus.connect(conversation)
        started = time.monotonic()
        for moment in (1, 2, 4, 8):
            await asyncio.sleep(started + moment - time.monotonic())
            print(f"{time.monotonic() - started:4.1f} s: {nexus.state(conversation)}")
        print("same conversation: ", await nexus.send(conversation))
        print("other conversation:", await nexus.send(await nexus.create()))
        tail, seconds = await read(connection, 1_000_000, 0)
        print(f"the client reads again: {ending(tail)} after {seconds:.2f} s")
        print(f"      then: {nexus.state(conversation)}")
        connection.close()

    async with running(FakeOllama(ENDLESS), overall_timeout=3, cleanup_timeout=1) as nexus:
        conversation = await nexus.create()
        connection = nexus.connect(conversation)
        await asyncio.sleep(4)
        connection.close()
        await asyncio.sleep(0.3)
        print(f"another client closes instead: {nexus.state(conversation)}")


async def buffers() -> None:
    print("\n== 2. How much is buffered before a run stalls")
    size = len(json.dumps({"run_id": RUN, "text": "text", "type": "answer_delta"})) + 1
    for records in (1000, 2000, 4000, 6000, 8000, 16000):
        async with running(FakeOllama(records)) as nexus:
            conversation = await nexus.create()
            connection = nexus.connect(conversation)
            finished = await nexus.until_sent(records, 3)
            await asyncio.sleep(0.1)
            free = not nexus.is_busy(conversation)
            print(
                f"{records:6} unread deltas, about {records * size / 1000:5.0f} KB of events: "
                f"{'completed' if finished and free else 'STALLED'} "
                f"({nexus.engine.sent} sent)"
            )
            connection.close()


def limited_response(on_limit: str, limit: float = SEND_LIMIT) -> type[StreamingResponse]:
    class LimitedResponse(StreamingResponse):
        async def stream_response(self, send: Callable[..., object]) -> None:
            async def limited(message: object) -> None:
                async with asyncio.timeout(limit):
                    await send(message)

            try:
                await super().stream_response(limited)
            except TimeoutError:
                if on_limit == "raise":
                    raise

    return LimitedResponse


async def send_limit() -> None:
    original = route.StreamingResponse
    try:
        for on_limit in ("raise", "return"):
            print(f"\n== 3. A limit of {SEND_LIMIT} s for each send; at the limit: {on_limit}")
            route.StreamingResponse = limited_response(on_limit)
            async with running(FakeOllama(ENDLESS), overall_timeout=60) as nexus:
                conversation = await nexus.create()
                started = time.monotonic()
                connection = nexus.connect(conversation)
                await nexus.until_busy(conversation)
                freed = await nexus.until_free(conversation, 10)
                print(f"freed: {freed}, {time.monotonic() - started:.2f} s after the request")
                await asyncio.sleep(1)
                print(f"1 s later: {nexus.state(conversation)}")
                lease = nexus.runtime.conversations.claim(ConversationId(conversation))
                print("committed turns:", len(lease.history))
                lease.release()
                stopping = time.monotonic()
                nexus.server.should_exit = True
                await wait_until(lambda: not nexus.runtime.started_at, 10)
                print(
                    f"shutdown with the client still connected: {time.monotonic() - stopping:.2f} s"
                )
                connection.close()

        print("\n== 4. Clients that read slowly")
        for name, limit, records, size, overall in (
            ("600 KB/s", 1, 20_000, 60_000, 60),
            ("200 KB/s", 1, ENDLESS, 20_000, 3),
            ("200 KB/s", 10, ENDLESS, 20_000, 3),
            ("200 KB/s", 10, 20_000, 20_000, 60),
            ("20 KB/s", 1, ENDLESS, 2_000, 3),
            ("20 KB/s", 10, ENDLESS, 2_000, 3),
            ("20 KB/s", 1, 1024, 2_000, 60),
        ):
            route.StreamingResponse = limited_response("return", limit)
            async with running(FakeOllama(records), overall_timeout=overall) as nexus:
                conversation = await nexus.create()
                started = time.monotonic()
                connection = nexus.connect(conversation)
                reader = asyncio.create_task(read(connection, size, 0.1))
                await nexus.until_busy(conversation)
                await nexus.until_free(conversation, 60)
                freed_after = time.monotonic() - started
                tail, seconds = await reader
                print(
                    f"{name:>8}, send limit {limit:2} s, overall_timeout {overall:2} s, "
                    f"{'endless' if records == ENDLESS else records} deltas: freed after "
                    f"{freed_after:5.2f} s; client saw {ending(tail)} after {seconds:.2f} s"
                )
                connection.close()
    finally:
        route.StreamingResponse = original


async def disconnects() -> None:
    print("\n== 5. 150 ordinary disconnects; at most 4 connections to Ollama")
    for name, ollama in (
        ("while text arrives", FakeOllama(ENDLESS, pause=0.002)),
        ("while Ollama is silent", FakeOllama(ENDLESS, pause=60)),
        ("before Ollama's headers", FakeOllama(0, headers=False)),
    ):
        async with running(ollama, connections=4) as nexus:
            conversation = await nexus.create()
            for _ in range(150):
                connection = nexus.connect(conversation)
                await nexus.until_busy(conversation)
                await asyncio.sleep(random.uniform(0, 0.02))
                connection.close()
                if not await nexus.until_free(conversation, 5):
                    print("the conversation was not freed")
                    break
            await asyncio.sleep(0.2)
            pool = nexus.client._transport._pool  # Only to observe it.
            print(
                f"{name}: pool entries left {len(pool._requests)}, "
                f"pool connections left {len(pool.connections)}, {nexus.state(conversation)}"
            )


class InterruptedBody(httpx.AsyncByteStream):
    """Cancels the task that closes it, so that HTTPX's cleanup is interrupted."""

    def __init__(self, stream: httpx.AsyncByteStream) -> None:
        self._stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for data in self._stream:
            yield data

    async def aclose(self) -> None:
        task = asyncio.current_task()
        assert task is not None
        task.cancel()
        await self._stream.aclose()


class InterruptingTransport(httpx.AsyncBaseTransport):
    def __init__(self, transport: httpx.AsyncBaseTransport) -> None:
        self._transport = transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._transport.handle_async_request(request)
        assert isinstance(response.stream, httpx.AsyncByteStream)
        response.stream = InterruptedBody(response.stream)
        return response

    async def aclose(self) -> None:
        await self._transport.aclose()


class OwnedBody(httpx.AsyncByteStream):
    """Closes the transport of its exchange after itself, even if that is interrupted."""

    def __init__(self, stream: httpx.AsyncByteStream, transport: httpx.AsyncBaseTransport) -> None:
        self._stream = stream
        self._transport = transport

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for data in self._stream:
            yield data

    async def aclose(self) -> None:
        try:
            await self._stream.aclose()
        finally:
            await self._transport.aclose()


class SeparatePools(httpx.AsyncBaseTransport):
    """Gives each exchange its own transport, and so its own connection pool."""

    def __init__(self, create: Callable[[], httpx.AsyncBaseTransport]) -> None:
        self._create = create

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        transport = self._create()
        try:
            response = await transport.handle_async_request(request)
        except BaseException:
            await transport.aclose()
            raise
        assert isinstance(response.stream, httpx.AsyncByteStream)
        response.stream = OwnedBody(response.stream, transport)
        return response


async def pools() -> None:
    print("\n== 6. 50 interrupted cleanups of answers that were received completely")
    context = ssl.create_default_context()
    request = InferenceRequest((Message("user", "hello"),), GenerationOptions(10))

    def shared(connections: int = 100) -> httpx.AsyncBaseTransport:
        return httpx.AsyncHTTPTransport(
            trust_env=False, verify=context, limits=httpx.Limits(max_connections=connections)
        )

    async def ask(provider: OllamaProvider) -> None:
        async for _ in provider.stream(request):
            pass

    ollama = FakeOllama(3)
    async with listening(ollama) as url:
        for name, transport in (
            ("one pool of 4", InterruptingTransport(shared(4))),
            ("separate pools", SeparatePools(lambda: InterruptingTransport(shared()))),
        ):
            timeout = httpx.Timeout(5, pool=0.1)
            async with httpx.AsyncClient(
                transport=transport, trust_env=False, timeout=timeout
            ) as client:
                provider = OllamaProvider(client, profile(url))
                results: Counter[str] = Counter()
                for _ in range(50):
                    task = asyncio.create_task(ask(provider))
                    await asyncio.wait([task])
                    results["interrupted" if task.cancelled() else repr(task.exception())] += 1
                await asyncio.sleep(0.1)
                print(f"{name}: {dict(results)}; connections still open: {ollama.open}")

        print("\n== 7. Cost of 200 sequential exchanges without interruption")
        for name, transport in (
            ("one pool", shared()),
            ("separate pools, one TLS context", SeparatePools(shared)),
            (
                "separate pools, a TLS context each",
                SeparatePools(lambda: httpx.AsyncHTTPTransport(trust_env=False)),
            ),
        ):
            async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
                provider = OllamaProvider(client, profile(url))
                await ask(provider)
                started = time.perf_counter()
                for _ in range(200):
                    await ask(provider)
                print(f"{name}: {(time.perf_counter() - started) / 200 * 1000:.2f} ms each")


async def main() -> None:
    loop = type(asyncio.get_running_loop())
    names = ("uvicorn", "starlette", "fastapi", "httpx", "httpcore", "anyio", "uvloop")
    print(f"event loop {loop.__module__}.{loop.__qualname__}")
    print(", ".join(f"{name} {version(name)}" for name in names))
    for experiment in (stall, buffers, send_limit, disconnects, pools):
        await experiment()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Reproduce EXP-008.")
    parser.add_argument("--loop", choices=["asyncio", "uvloop"], required=True)
    arguments = parser.parse_args()
    logging.disable(logging.CRITICAL)  # The experiments print what matters.
    if arguments.loop == "uvloop":
        import uvloop

        uvloop.run(main())
    else:
        asyncio.run(main())
