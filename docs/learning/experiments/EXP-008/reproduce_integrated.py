"""EXP-008 repeated with the integrated application, after the implementation of 03.4A.

Run from the repository root, without any NEXUS_* variable set:

    PYTHONPATH=tests uv run --frozen python \
        docs/learning/experiments/EXP-008/reproduce_integrated.py --loop uvloop

Unlike ``reproduce.py``, this has no prototype: the engine, the runtime, the shared client
and the limited response are the application's own. Only Ollama is scripted.
"""

import argparse
import asyncio
import json
import logging
import socket
import time
from collections import Counter
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fixtures.ollama_server import OllamaServer, ollama_serving
from fixtures.server import serving

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import BackendConfig, Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.context import ConversationBusyError, ConversationId
from hic_svnt_nexus.inference.client import IsolatedConnections

ENDLESS = 10_000_000
NO_LIMIT = 3600.0
PATH = "/api/conversations"


class Log(logging.Handler):
    """Shows what Nexus itself records about runs and clients."""

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if message.startswith(("Model call", "A client", "Closing", "Discarding")):
            print(f"      log: {message}")


class Nexus:
    def __init__(self, url: str, runtime: NexusRuntime, ollama: OllamaServer) -> None:
        self.url = url
        self.runtime = runtime
        self.ollama = ollama

    @property
    def transport(self) -> IsolatedConnections:
        client = self.runtime._inference_client
        assert client is not None and isinstance(client._transport, IsolatedConnections)
        return client._transport

    def turns(self, conversation: str) -> int | None:
        try:
            lease = self.runtime.conversations.claim(ConversationId(conversation))
        except ConversationBusyError:
            return None
        lease.release()
        return len(lease.history)

    def state(self, conversation: str) -> str:
        turns = self.turns(conversation)
        provider = self.runtime.text_engine._provider
        return (
            f"conversation {'HELD' if turns is None else f'free, {turns} turn(s) committed'}, "
            f"places taken {getattr(provider, '_active', '?')}, "
            f"connection pools {len(self.transport._open)}, "
            f"connections to Ollama {self.ollama.open_connections}"
        )

    async def create(self) -> str:
        async with httpx.AsyncClient(trust_env=False) as client:
            return (await client.post(self.url + PATH)).json()["id"]

    async def send(self, conversation: str, text: str = "hello") -> str:
        async with httpx.AsyncClient(trust_env=False, timeout=30) as client:
            url = f"{self.url}{PATH}/{conversation}/messages"
            response = await client.post(url, json={"text": text})
        last = json.loads(response.text.splitlines()[-1])
        return f"HTTP {response.status_code} {last.get('type', '')} {last.get('code', '')}".strip()

    def connect(self, conversation: str) -> socket.socket:
        host, port = self.url.removeprefix("http://").split(":")
        body = b'{"text":"hello"}'
        connection = socket.create_connection((host, int(port)))
        connection.sendall(
            b"POST %s/%s/messages HTTP/1.1\r\nHost: localhost\r\n"
            b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n%s"
            % (PATH.encode(), conversation.encode(), len(body), body)
        )
        connection.setblocking(False)
        return connection

    async def until_busy(self, conversation: str) -> None:
        for _ in range(1000):
            if self.turns(conversation) is None:
                return
            await asyncio.sleep(0.001)

    async def until_free(self, conversation: str) -> float:
        started = time.monotonic()
        while self.turns(conversation) is None and time.monotonic() - started < 60:  # noqa: ASYNC110
            await asyncio.sleep(0.005)
        return time.monotonic() - started


@asynccontextmanager
async def running(
    ollama: OllamaServer, send_timeout: float = 10, **limits: object
) -> AsyncGenerator[Nexus]:
    async with ollama_serving(ollama):
        app = create_app(
            Settings(
                backend=BackendConfig(send_timeout=send_timeout),
                inference=ollama.settings(**limits),
            )
        )
        async with serving(app) as url:
            logging.getLogger().setLevel(logging.INFO)
            yield Nexus(url, app.state.runtime, ollama)


async def stall(send_timeout: float, moments: tuple[int, ...]) -> None:
    limit = "practically none" if send_timeout == NO_LIMIT else f"{send_timeout:g} s"
    print(f"\n== A client that stops reading; overall_timeout 3 s, send_timeout {limit}")
    ollama = OllamaServer("text", repeat=ENDLESS)
    async with running(ollama, send_timeout, overall_timeout=3) as nexus:
        conversation, other = await nexus.create(), await nexus.create()
        connection = nexus.connect(conversation)
        await nexus.until_busy(conversation)
        started = time.monotonic()
        for moment in moments:
            await asyncio.sleep(started + moment - time.monotonic())
            print(f"{moment:3} s: {nexus.state(conversation)}")
        print("same conversation:         ", await nexus.send(conversation))
        print("other conversation, model: ", await nexus.send(other))
        print("other conversation, skill: ", await nexus.send(other, "What time is it?"))
        if send_timeout != NO_LIMIT:
            await nexus.until_free(conversation)
            print(f"free after {time.monotonic() - started:.2f} s: {nexus.state(conversation)}")
            ollama.repeat = 1
            print("same conversation:         ", await nexus.send(conversation))
        stopping = time.monotonic()
    print(f"shutdown with the client still connected: {time.monotonic() - stopping:.2f} s")
    connection.close()


async def undelivered() -> None:
    print("\n== The client does not accept the last event; send_timeout 1 s")
    # Six bytes for each character on the way to the client.
    async with running(OllamaServer("\u00e9" * 400_000), 1) as nexus:
        conversation = await nexus.create()
        connection = nexus.connect(conversation)
        await nexus.until_busy(conversation)
        await nexus.until_free(conversation)
        print(f"while the last event waits:    {nexus.state(conversation)}")
        await asyncio.sleep(1.5)
        print(f"after its delivery was given up: {nexus.state(conversation)}")
        connection.close()


async def slow_readers() -> None:
    print("\n== Clients that read slowly; default send_timeout of 10 s")
    for name, deltas, size, overall in (
        ("200 KB/s", 20_000, 20_000, 60),
        ("200 KB/s", ENDLESS, 20_000, 3),
        ("20 KB/s", ENDLESS, 2_000, 3),
        ("20 KB/s", 1024, 2_000, 60),
    ):
        async with running(OllamaServer("text", repeat=deltas), overall_timeout=overall) as nexus:
            conversation = await nexus.create()
            connection = nexus.connect(conversation)
            await nexus.until_busy(conversation)
            started = time.monotonic()
            reader = asyncio.create_task(read(connection, size))
            await nexus.until_free(conversation)
            freed = time.monotonic() - started
            ending = await reader
            print(
                f"{name}, {'endless' if deltas == ENDLESS else deltas} deltas, overall_timeout "
                f"{overall} s: free after {freed:.2f} s; client saw {ending} after "
                f"{time.monotonic() - started:.2f} s; {nexus.turns(conversation)} turn(s)"
            )
            connection.close()


async def read(connection: socket.socket, size: int) -> str:
    loop = asyncio.get_running_loop()
    tail = b""
    while True:
        try:
            async with asyncio.timeout(5):
                data = await loop.sock_recv(connection, size)
        except (TimeoutError, ConnectionError):
            data = b""
        tail = (tail + data)[-1_000_000:]
        for kind in (b"run_completed", b"run_failed"):
            if b'"%s"' % kind in tail:
                return kind.decode()
        if not data:
            return "no terminal event"
        await asyncio.sleep(0.1)


async def disconnects() -> None:
    print("\n== 150 disconnects while text arrives")
    async with running(OllamaServer("text", repeat=ENDLESS)) as nexus:
        logging.getLogger().setLevel(logging.WARNING)
        conversation = await nexus.create()
        for _ in range(150):
            connection = nexus.connect(conversation)
            await nexus.until_busy(conversation)
            await asyncio.sleep(0.005)
            connection.close()
            await nexus.until_free(conversation)
        await asyncio.sleep(0.2)
        print(nexus.state(conversation))


class InterruptedBody(httpx.AsyncByteStream):
    """Cancels the task that closes it, as an unlucky cancellation would."""

    def __init__(self, body: httpx.AsyncByteStream) -> None:
        self._body = body

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._body:
            yield chunk

    async def aclose(self) -> None:
        task = asyncio.current_task()
        assert task is not None
        task.cancel()
        await self._body.aclose()


class Interrupting(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self._transport = httpx.AsyncHTTPTransport(
            trust_env=False, limits=httpx.Limits(max_connections=1)
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._transport.handle_async_request(request)
        assert isinstance(response.stream, httpx.AsyncByteStream)
        response.stream = InterruptedBody(response.stream)
        return response

    async def aclose(self) -> None:
        await self._transport.aclose()


async def interrupted_cleanups() -> None:
    print("\n== 50 interrupted cleanups; each pool has room for one connection")
    async with running(OllamaServer("text")) as nexus:
        logging.getLogger().setLevel(logging.ERROR)
        regular = nexus.transport._create
        nexus.transport._create = Interrupting
        conversation = await nexus.create()
        results: Counter[str] = Counter()
        for _ in range(50):
            try:
                results[await nexus.send(conversation)] += 1
            except httpx.RemoteProtocolError:
                results["request ended by the cancellation"] += 1
        await asyncio.sleep(0.1)
        print(dict(results))
        print(nexus.state(conversation))
        nexus.transport._create = regular
        print("next request:", await nexus.send(conversation))


async def main() -> None:
    loop = type(asyncio.get_running_loop())
    print(f"event loop {loop.__module__}.{loop.__qualname__}")
    await stall(NO_LIMIT, (1, 4, 8))
    await stall(10, (1, 4, 8))
    await undelivered()
    await slow_readers()
    await disconnects()
    await interrupted_cleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Repeat EXP-008 with the integrated engine.")
    parser.add_argument("--loop", choices=["asyncio", "uvloop"], required=True)
    arguments = parser.parse_args()
    logging.lastResort = None
    logging.getLogger("uvicorn").disabled = True
    logging.getLogger().addHandler(Log())
    if arguments.loop == "uvloop":
        import uvloop

        uvloop.run(main())
    else:
        asyncio.run(main())
