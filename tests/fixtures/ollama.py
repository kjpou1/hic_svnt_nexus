"""Scripted HTTP responses for the Ollama adapter. No network is used."""

import json
from collections.abc import AsyncIterator
from contextlib import aclosing

import httpx
import pytest
from fixtures.inference import Pause

from hic_svnt_nexus.core.config import InferenceProfile
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceError,
    InferenceEvent,
    InferenceRequest,
    InferenceStarted,
    Message,
)
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider

SECRET = "skmarker5ecret"
PROFILE = InferenceProfile.model_validate(
    {
        "provider": "ollama",
        "adapter": "ollama_native",
        "base_url": "http://localhost:11434",
        "model": "qwen3.5:4b",
        "ollama_options": {"think": False, "num_ctx": 4096},
    }
)
REQUEST = InferenceRequest((Message("user", "Hello"),), GenerationOptions(max_output_tokens=64))
STARTED = InferenceStarted("ollama", "qwen3.5:4b")
Step = bytes | Exception | Pause


class Body(httpx.AsyncByteStream):
    """A response body that arrives step by step and records what happens to it."""

    def __init__(self, *steps: Step, close_error: Exception | None = None) -> None:
        self._steps = steps
        self._close_error = close_error
        self.sent = 0
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for step in self._steps:
            self.sent += 1
            if isinstance(step, Pause):
                step.entered.set()
                await step.open.wait()
            elif isinstance(step, Exception):
                raise step
            else:
                yield step

    async def aclose(self) -> None:
        self.closed = True
        if self._close_error is not None:
            raise self._close_error


class Service:
    """Answers every request with the same response, and records the requests."""

    def __init__(
        self,
        body: Body,
        status: int = 200,
        headers: dict[str, str] | None = None,
        profile: InferenceProfile = PROFILE,
    ) -> None:
        self.body = body
        self.requests: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(status, stream=body, headers=headers)

        # Following redirects by default, to show that the adapter does not depend on it.
        self.client = httpx.AsyncClient(
            transport=httpx.MockTransport(handle), follow_redirects=True, trust_env=False
        )
        self.provider = OllamaProvider(self.client, profile)


def line(record: dict[str, object]) -> bytes:
    return json.dumps(record).encode() + b"\n"


def text(content: str, **message: object) -> dict[str, object]:
    return {"message": {"role": "assistant", "content": content, **message}, "done": False}


def end(**fields: object) -> dict[str, object]:
    message = {"role": "assistant", "content": ""}
    return {"message": message, "done": True, "done_reason": "stop", **fields}


def without(record: dict[str, object], name: str) -> dict[str, object]:
    return {key: value for key, value in record.items() if key != name}


async def run(service: Service) -> list[InferenceEvent]:
    async with aclosing(service.provider.stream(REQUEST)) as events:
        return [event async for event in events]


async def run_until_error(service: Service) -> tuple[list[InferenceEvent], InferenceError]:
    received: list[InferenceEvent] = []
    with pytest.raises(InferenceError) as caught:
        async for event in service.provider.stream(REQUEST):
            received.append(event)
    # Whatever failed: the response is closed, the shared client is not, and the
    # original error, which may hold content, is not attached.
    assert service.body.closed
    assert not service.client.is_closed
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    return received, caught.value
