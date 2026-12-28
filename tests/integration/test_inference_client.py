"""The shared client: one interrupted exchange must not affect the others."""

import asyncio
import logging
from collections.abc import AsyncIterator

import httpx
import pytest
from fixtures.inference import Pause
from fixtures.ollama import REQUEST
from fixtures.ollama_server import OllamaServer, ollama_serving
from fixtures.satellite import eventually
from fixtures.tasks import running

from hic_svnt_nexus.harness.inference import InferenceError, InferenceEvent, InferenceFinished
from hic_svnt_nexus.inference import client as client_module
from hic_svnt_nexus.inference.client import IsolatedConnections, create_inference_client
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider


class Interrupting(httpx.AsyncBaseTransport):
    """HTTPX's transport with room for one connection, where closing a response fails."""

    def __init__(self, how: str) -> None:
        self._transport = httpx.AsyncHTTPTransport(
            trust_env=False, limits=httpx.Limits(max_connections=1)
        )
        self._how = how

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._transport.handle_async_request(request)
        assert isinstance(response.stream, httpx.AsyncByteStream)
        response.stream = _InterruptedBody(response.stream, self._how)
        return response

    async def aclose(self) -> None:
        await self._transport.aclose()


class _InterruptedBody(httpx.AsyncByteStream):
    def __init__(self, body: httpx.AsyncByteStream, how: str) -> None:
        self._body = body
        self._how = how

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._body:
            yield chunk

    async def aclose(self) -> None:
        if self._how == "cancellation":
            task = asyncio.current_task()
            assert task is not None
            task.cancel()
        elif self._how == "limit":
            await asyncio.Event().wait()
        await self._body.aclose()


def provider_for(client: httpx.AsyncClient, server: OllamaServer) -> OllamaProvider:
    profile = server.settings(max_concurrent_generations=4, cleanup_timeout=0.05).profiles["any"]
    return OllamaProvider(client, profile)


async def collect(provider: OllamaProvider) -> list[InferenceEvent]:
    return [event async for event in provider.stream(REQUEST)]


@pytest.mark.parametrize("how", ["cancellation", "limit"])
async def test_interrupted_cleanups_cost_only_their_own_connection(
    caplog: pytest.LogCaptureFixture, how: str
) -> None:
    kinds = [None, *[how] * 10]  # The first exchange is not interrupted.

    def create() -> httpx.AsyncBaseTransport:
        return Interrupting(kinds.pop(0) or "" if kinds else "")

    pause = Pause()
    transport = IsolatedConnections(create)
    async with (
        ollama_serving(OllamaServer("a", pause)) as server,
        httpx.AsyncClient(transport=transport, trust_env=False) as client,
    ):
        provider = provider_for(client, server)
        async with running(collect(provider), pause.entered) as active:
            server.pieces = ("b",)
            for _ in range(10):
                [result] = await asyncio.gather(
                    asyncio.create_task(collect(provider)), return_exceptions=True
                )
                if how == "cancellation":
                    assert isinstance(result, asyncio.CancelledError)
                else:
                    assert isinstance(result, InferenceError)
                    assert result.code == "timeout"
            # Nothing but the active exchange is left, and it is unharmed.
            await eventually(lambda: server.open_connections == 1)
            assert len(transport._open) == 1
            assert isinstance((await collect(provider))[-1], InferenceFinished)
            assert not client.is_closed
            assert not active.done()
            pause.open.set()
            assert isinstance((await active)[-1], InferenceFinished)
        assert not transport._open
    assert caplog.text.count("Closing a connection was interrupted") == 10


async def test_successful_exchange_closes_its_connection_without_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with (
        ollama_serving(OllamaServer("a")) as server,
        create_inference_client() as client,
    ):
        assert isinstance((await collect(provider_for(client, server)))[-1], InferenceFinished)
        await eventually(lambda: server.open_connections == 0)
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


async def test_closing_the_client_closes_what_is_still_open() -> None:
    pause = Pause()
    async with ollama_serving(OllamaServer("a", pause)) as server:
        client = create_inference_client()
        async with running(collect(provider_for(client, server)), pause.entered) as task:
            assert server.open_connections == 1
            await client.aclose()
            await eventually(lambda: server.open_connections == 0)
            await asyncio.wait([task], timeout=5)
            assert isinstance(task.exception(), InferenceError)


async def test_transport_that_does_not_close_is_given_up_in_time(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(client_module, "_DISCARD_TIMEOUT", 0.01)

    class Stuck(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        async def aclose(self) -> None:
            await asyncio.Event().wait()

    async with asyncio.timeout(2):
        async with httpx.AsyncClient(transport=IsolatedConnections(Stuck)) as client:
            with pytest.raises(httpx.ConnectError):
                await client.get("http://localhost")
    assert "Discarding a connection failed: TimeoutError" in caplog.text


def test_environment_does_not_choose_a_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example:3128")
    client = create_inference_client()
    assert not client._mounts
    assert not client.trust_env
