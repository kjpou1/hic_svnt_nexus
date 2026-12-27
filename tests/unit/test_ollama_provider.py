"""The Ollama adapter against scripted HTTP responses. No network is used."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing

import httpx
import pytest
from fixtures.inference import Pause, check_finished_stream

from hic_svnt_nexus.core.config import InferenceProfile, OllamaOptions
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceError,
    InferenceEvent,
    InferenceFinished,
    InferenceProvider,
    InferenceRequest,
    InferenceStarted,
    InferenceTimings,
    Message,
    TextDelta,
    TokenUsage,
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

    def __init__(self, body: Body, status: int = 200, headers: dict[str, str] | None = None):
        self.body = body
        self.requests: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(status, stream=body, headers=headers)

        # Following redirects by default, to show that the adapter does not depend on it.
        self.client = httpx.AsyncClient(
            transport=httpx.MockTransport(handle), follow_redirects=True, trust_env=False
        )
        self.provider = OllamaProvider(self.client, PROFILE)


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


# A successful generation


async def test_recorded_answer() -> None:
    """Selected records of the first experiment in Teachable Moment 03."""
    service = Service(
        Body(
            b'{"model":"qwen3.5:4b","created_at":"2026-12-27T08:03:07.125465Z",'
            b'"message":{"role":"assistant","content":"Il"},"done":false}\n'
            b'{"model":"qwen3.5:4b","created_at":"2026-12-27T08:03:07.136872Z",'
            b'"message":{"role":"assistant","content":" cielo"},"done":false}\n',
            b'{"model":"qwen3.5:4b","created_at":"2026-12-27T08:03:07.719343Z",'
            b'"message":{"role":"assistant","content":""},"done":true,"done_reason":"stop",'
            b'"total_duration":1436714667,"load_duration":725006917,"prompt_eval_count":37,'
            b'"prompt_eval_cached_count":0,"prompt_eval_duration":93345333,"eval_count":50,'
            b'"eval_duration":604823167}\n',
        )
    )
    events = await run(service)
    check_finished_stream(events)
    assert events == [
        STARTED,
        TextDelta("Il"),
        TextDelta(" cielo"),
        InferenceFinished(
            "stop",
            TokenUsage(input_tokens=37, output_tokens=50, cached_input_tokens=0),
            InferenceTimings(
                total_seconds=1.436714667,
                load_seconds=0.725006917,
                prompt_seconds=0.093345333,
                generation_seconds=0.604823167,
            ),
        ),
    ]


async def test_request_is_sent_after_the_start_event() -> None:
    service = Service(Body(line(end())))
    provider: InferenceProvider = service.provider
    async with aclosing(provider.stream(REQUEST)) as events:
        assert service.requests == []
        assert await anext(events) == STARTED
        assert service.requests == []
        await anext(events)
    (request,) = service.requests
    assert request.method == "POST"
    assert str(request.url) == "http://localhost:11434/api/chat"
    assert request.headers["Accept-Encoding"] == "identity"
    assert json.loads(request.content) == {
        "model": "qwen3.5:4b",
        "messages": [{"role": "user", "content": "Hello"}],
        "stream": True,
        "think": False,
        "options": {"num_predict": 64, "num_ctx": 4096},
    }


@pytest.mark.parametrize("base_url", ["http://localhost:1/ollama", "http://localhost:1/ollama/"])
def test_base_url_may_have_a_path(base_url: str) -> None:
    profile = InferenceProfile.model_validate(PROFILE.model_dump() | {"base_url": base_url})
    provider = OllamaProvider(httpx.AsyncClient(trust_env=False), profile)
    assert provider._url == "http://localhost:1/ollama/api/chat"


async def test_text_is_exact() -> None:
    pieces = [" ", "\n", "Caffè ", "😀", "a\u2028b", " "]
    service = Service(Body(*(line(text(piece)) for piece in pieces), line(end())))
    events = await run(service)
    assert [event.text for event in events if isinstance(event, TextDelta)] == pieces


async def test_text_is_delivered_without_waiting_for_more() -> None:
    pause = Pause()
    service = Service(Body(line(text("a")), pause, line(end())))
    async with asyncio.timeout(5), aclosing(service.provider.stream(REQUEST)) as events:
        assert await anext(events) == STARTED
        # The rest of the response does not arrive before the pause is released.
        assert await anext(events) == TextDelta("a")
        pause.open.set()
        assert isinstance(await anext(events), InferenceFinished)


async def test_terminal_record_may_have_text() -> None:
    record = end(message={"role": "assistant", "content": "All at once."})
    assert await run(Service(Body(line(record)))) == [
        STARTED,
        TextDelta("All at once."),
        InferenceFinished("stop"),
    ]


async def test_truncation_is_reported() -> None:
    events = await run(Service(Body(line(text("cut")), line(end(done_reason="length")))))
    assert events[-1] == InferenceFinished("length")


async def test_thinking_is_dropped(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    service = Service(
        Body(
            line(text("", thinking=SECRET)),
            line({"message": {"role": "assistant", "thinking": SECRET}, "done": False}),
            line(text("Hi", thinking=SECRET)),
            line(end()),
        )
    )
    events = await run(service)
    assert events == [STARTED, TextDelta("Hi"), InferenceFinished("stop")]
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"thinking": ""},
        {"thinking": "hm"},
        {"thinking": None},
        {"tool_calls": []},
        {"tool_calls": None},
        {"thinking": "hm", "tool_calls": []},
    ],
)
async def test_harmless_optional_message_fields(fields: dict[str, object]) -> None:
    events = await run(Service(Body(line(text("a", **fields)), line(end()))))
    assert events == [STARTED, TextDelta("a"), InferenceFinished("stop")]


async def test_thinking_may_use_up_the_output_limit() -> None:
    """The stream is valid and has no text. Refusing such an answer is up to the engine."""
    service = Service(Body(line(text("", thinking="hm")), line(end(done_reason="length"))))
    assert await run(service) == [STARTED, InferenceFinished("length")]


# Measurements


async def test_missing_measurements_are_unknown() -> None:
    assert (await run(Service(Body(line(end())))))[-1] == InferenceFinished("stop")


@pytest.mark.parametrize("value", [None, -1, 1.5, True, "1", []])
@pytest.mark.parametrize(
    "name", ["total_duration", "prompt_eval_count", "prompt_eval_cached_count"]
)
async def test_invalid_measurement_is_unknown_and_harmless(name: str, value: object) -> None:
    events = await run(Service(Body(line(end(eval_count=3) | {name: value}))))
    assert events[-1] == InferenceFinished("stop", TokenUsage(output_tokens=3))


async def test_duration_too_large_for_a_float_is_unknown() -> None:
    events = await run(Service(Body(line(end(total_duration=10**400)))))
    assert events[-1] == InferenceFinished("stop")


async def test_contradictory_cached_count_is_unknown() -> None:
    record = end(prompt_eval_count=5, prompt_eval_cached_count=6)
    events = await run(Service(Body(line(record))))
    assert events[-1] == InferenceFinished("stop", TokenUsage(input_tokens=5))


# Invalid responses


@pytest.mark.parametrize(
    ("body", "code"),
    [
        # The stream has no valid end.
        pytest.param(b"", "invalid_response", id="empty"),
        pytest.param(line(text("a")), "invalid_response", id="no terminal record"),
        pytest.param(line(text("a")) + b'{"done":', "invalid_response", id="cut off"),
        # The stream goes on after its end.
        pytest.param(line(end()) * 2, "invalid_response", id="two terminal records"),
        pytest.param(line(end()) + line(text("a")), "invalid_response", id="text after the end"),
        pytest.param(line(end()) + b"{}", "invalid_response", id="object after the end"),
        pytest.param(line(end()) + b'{"error":"x"}', "invalid_response", id="error after the end"),
        pytest.param(line(end()) + b"x", "invalid_response", id="rubbish after the end"),
        # The completion signal is missing or contradictory.
        pytest.param(line(without(end(), "done")), "invalid_response", id="no done"),
        pytest.param(line(end(done=1)), "invalid_response", id="done is a number"),
        pytest.param(line(end(done="true")), "invalid_response", id="done is text"),
        pytest.param(
            line(end(done=False)) + line(end()), "invalid_response", id="reason but not done"
        ),
        pytest.param(line(without(end(), "done_reason")), "invalid_response", id="no reason"),
        pytest.param(line(end(done_reason="")), "invalid_response", id="empty reason"),
        pytest.param(line(end(done_reason=1)), "invalid_response", id="reason is a number"),
        pytest.param(line(end(done_reason="load")), "unsupported_response", id="unknown reason"),
        # The message is malformed.
        pytest.param(line(without(end(), "message")), "invalid_response", id="no message"),
        pytest.param(line(end(message="a")), "invalid_response", id="message is text"),
        pytest.param(line(end(message={"content": "a"})), "invalid_response", id="no role"),
        pytest.param(line(text("a", role="user")), "invalid_response", id="wrong role"),
        pytest.param(
            line(end(message={"role": "assistant", "content": None})),
            "invalid_response",
            id="content is null",
        ),
        pytest.param(line(end(message={"role": "assistant"})), "invalid_response", id="no content"),
        pytest.param(line(text("", tool_calls=[{}])), "unsupported_response", id="tool call"),
        *[
            pytest.param(
                line(text("a", tool_calls=value)) + line(end()),
                "invalid_response",
                id=f"tool_calls={value}",
            )
            for value in (False, True, 0, "", "x", {}, {"a": 1}, [1], [{}, None])
        ],
        *[
            pytest.param(
                line(text("a", thinking=value)) + line(end()),
                "invalid_response",
                id=f"thinking={value}",
            )
            for value in (False, 0, 42, [], {})
        ],
        pytest.param(
            line({"message": {"role": "assistant", "thinking": None}, "done": False}) + line(end()),
            "invalid_response",
            id="neither content nor thinking",
        ),
        # Reported by the service.
        pytest.param(b'{"error":"x"}\n', "provider_error", id="error record"),
        pytest.param(line(text("a")) + b'{"error":"x"}\n', "provider_error", id="error later"),
        # Refused by the parser.
        pytest.param(b"<html></html>", "invalid_response", id="not JSON"),
        pytest.param(b'{"done":false,"done":true}', "invalid_response", id="repeated key"),
    ],
)
async def test_invalid_response(body: bytes, code: str) -> None:
    received, error = await run_until_error(Service(Body(body)))
    assert error.code == code
    assert received[0] == STARTED
    assert not any(isinstance(event, InferenceFinished) for event in received)


@pytest.mark.parametrize("escape", [b"\\ud83d", b"\\ude00", b"\\ude00\\ud83d"])
async def test_text_with_half_a_character_is_not_delivered(escape: bytes) -> None:
    record = b'{"message":{"role":"assistant","content":"a%s"},"done":false}\n' % escape
    received, error = await run_until_error(Service(Body(record, line(end()))))
    assert error.code == "invalid_response"
    assert received == [STARTED]


async def test_escaped_character_is_text() -> None:
    record = b'{"message":{"role":"assistant","content":"\\ud83d\\ude00"},"done":false}\n'
    assert (await run(Service(Body(record, line(end())))))[1] == TextDelta("😀")


async def test_record_size_is_limited() -> None:
    fits = line(text("x" * 1_000_000))
    assert len(await run(Service(Body(fits, line(end()))))) == 3
    received, error = await run_until_error(Service(Body(line(text("x" * 1_100_000)))))
    assert error.code == "invalid_response"
    assert received == [STARTED]


# HTTP and network failures


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (204, "unsupported_response"),
        (307, "unsupported_response"),
        (400, "invalid_request"),
        (401, "authentication_failed"),
        (403, "authentication_failed"),
        (405, "provider_error"),
        (408, "unavailable"),
        (413, "invalid_request"),
        (422, "invalid_request"),
        (429, "rate_limited"),
        (500, "provider_error"),
        (502, "unavailable"),
        (503, "unavailable"),
        (504, "unavailable"),
    ],
)
async def test_http_status(status: int, code: str, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    body = Body(line({"error": SECRET}))
    service = Service(body, status, {"Location": f"https://example.com/{SECRET}"})
    received, error = await run_until_error(service)
    assert error.code == code
    assert received == [STARTED]
    assert body.sent == 0, "the body must not be read"
    # A redirect was not followed.
    assert len(service.requests) == 1
    assert SECRET not in f"{error!r}{caplog.text}"


@pytest.mark.parametrize(
    "steps",
    [
        # Recorded in Teachable Moment 03, there with another name.
        [b'{"error":"model \'qwen3.5:4b\' not found"}'],
        [b'{"error":"model \'qwen', b"3.5:4b' not found\"}\n"],
        # Not recorded: other quotes, and more text after the statement.
        [b'{"error":"model \\"qwen3.5:4b\\" not found, and more"}'],
    ],
)
async def test_missing_model(steps: list[bytes], caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    received, error = await run_until_error(Service(Body(*steps), 404))
    assert error.code == "model_not_found"
    assert received == [STARTED]
    assert "not found" not in f"{error!r}{caplog.text}".lower().replace("404 not found", "")


@pytest.mark.parametrize(
    "steps",
    [
        [],
        [b"404 page not found"],
        [b"<html>model 'a' not found</html>"],
        [b'{"error":"' + SECRET.encode() + b'"}'],
        [b'{"error":"path \'/api/chat\' not found"}'],
        [b'{"error":"no model \'a\' not found"}'],
        # The compatible API's form, which the native API does not use.
        [b'{"error":{"message":"model \'a\' not found"}}'],
        [b'{"message":"model \'a\' not found"}'],
        # Ambiguous: Python alone would keep the last value.
        [b'{"error":"x","error":"model \'a\' not found"}'],
        [b'{"error":"model \'a\' not found","error":"model \'a\' not found"}'],
        [b'{"error":"model \'a\' not found","more":{"b":1,"b":2}}'],
        [b'{"error":"x","\\u0065rror":"model \'a\' not found"}'],
        [b'{"error":"model \'a\' not found"} {}'],
        [b"[1]"],
        [b"\xff"],
        [b"[" * 4000],
        [b'{"error":"model \'a\' not found"', httpx.ReadError(SECRET)],
        [b'{"error":"model \'a\' not found"}', httpx.ReadTimeout(SECRET)],
    ],
    ids=range(18),
)
async def test_other_404(steps: list[Step], caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    received, error = await run_until_error(Service(Body(*steps), 404))
    assert error.code == "provider_error"
    assert received == [STARTED]
    assert SECRET not in f"{error!r}{caplog.text}"


@pytest.mark.parametrize("chunk", [b"\n", b" " * 1000, b"x" * 100_000])
async def test_body_of_404_is_read_up_to_a_limit(chunk: bytes) -> None:
    """The limit is for what is kept: the chunk that exceeds it has already arrived."""
    body = Body(*[chunk] * 10_000)
    _, error = await run_until_error(Service(body, 404))
    assert error.code == "provider_error"
    assert (body.sent - 1) * len(chunk) <= 4096


NETWORK_FAILURES = [
    (httpx.ConnectTimeout(SECRET), "timeout"),
    (httpx.ReadTimeout(SECRET), "timeout"),
    (httpx.PoolTimeout(SECRET), "timeout"),
    (httpx.ConnectError(SECRET), "unavailable"),
    (httpx.ReadError(SECRET), "unavailable"),
    (httpx.ProxyError(SECRET), "unavailable"),
    (httpx.RemoteProtocolError(SECRET), "unavailable"),
]


@pytest.mark.parametrize(("failure", "code"), NETWORK_FAILURES)
async def test_failure_while_connecting(failure: Exception, code: str) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise failure

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as client:
        with pytest.raises(InferenceError) as caught:
            async for _ in OllamaProvider(client, PROFILE).stream(REQUEST):
                pass
    assert caught.value.code == code
    assert caught.value.__context__ is None


@pytest.mark.parametrize(("failure", "code"), NETWORK_FAILURES)
@pytest.mark.parametrize("before", [text("a"), end()])
async def test_failure_while_streaming(
    before: dict[str, object], failure: Exception, code: str
) -> None:
    """Even after the terminal record, because the response has not ended yet."""
    received, error = await run_until_error(Service(Body(line(before), failure)))
    assert error.code == code
    assert not any(isinstance(event, InferenceFinished) for event in received)


async def test_unexpected_errors_are_not_translated() -> None:
    failure = RuntimeError("a defect")
    service = Service(Body(line(text("a")), failure))
    with pytest.raises(RuntimeError) as caught:
        await run(service)
    assert caught.value is failure
    assert service.body.closed


# Resources


async def test_response_is_closed_before_the_finish_event() -> None:
    service = Service(Body(line(end())))
    async with aclosing(service.provider.stream(REQUEST)) as events:
        async for event in events:
            if isinstance(event, InferenceFinished):
                assert service.body.closed
    assert not service.client.is_closed


async def test_consumer_may_stop_early() -> None:
    service = Service(Body(line(text("a")), line(text("b")), line(end())))
    async with aclosing(service.provider.stream(REQUEST)) as events:
        await anext(events)
        assert await anext(events) == TextDelta("a")
    assert service.body.closed
    assert service.body.sent == 1
    assert not service.client.is_closed


@pytest.mark.parametrize("close_error", [None, OSError(SECRET)])
async def test_cancellation_closes_the_response_and_propagates(
    close_error: Exception | None, caplog: pytest.LogCaptureFixture
) -> None:
    pause = Pause()
    service = Service(Body(line(text("a")), pause, close_error=close_error))
    async with asyncio.timeout(5):
        async with asyncio.TaskGroup() as group:
            task = group.create_task(run(service))
            await pause.entered.wait()
            task.cancel()
    assert task.cancelled()
    assert service.body.closed
    assert not service.client.is_closed
    assert ("closing a response failed: OSError" in caplog.text) is (close_error is not None)
    assert SECRET not in caplog.text


async def test_failed_cleanup_does_not_replace_an_error() -> None:
    _, error = await run_until_error(Service(Body(b"x\n", close_error=OSError(SECRET))))
    assert error.code == "invalid_response"


async def test_invocations_are_independent() -> None:
    """Two at the same time: one is cancelled, the other one finishes."""
    pauses = [Pause(), Pause()]
    bodies = [Body(line(text(str(i))), pause, line(end())) for i, pause in enumerate(pauses)]
    remaining = iter(bodies)
    transport = httpx.MockTransport(lambda _: httpx.Response(200, stream=next(remaining)))
    async with httpx.AsyncClient(transport=transport) as client:
        provider = OllamaProvider(client, PROFILE)

        async def collect() -> list[InferenceEvent]:
            async with aclosing(provider.stream(REQUEST)) as events:
                return [event async for event in events]

        async with asyncio.timeout(5):
            async with asyncio.TaskGroup() as group:
                first = group.create_task(collect())
                await pauses[0].entered.wait()
                second = group.create_task(collect())
                await pauses[1].entered.wait()
                first.cancel()
                await asyncio.wait([first])
                assert bodies[0].closed
                assert not bodies[1].closed
                pauses[1].open.set()
    assert first.cancelled()
    assert second.result() == [STARTED, TextDelta("1"), InferenceFinished("stop")]


# Construction


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"adapter": "openai_compatible"}, "ollama_native"),
        ({"adapter": "openai_compatible", "ollama_options": None}, "ollama_native"),
        ({"model": None}, "needs a model"),
        ({"api_key_env": SECRET.upper()}, "credentials are not supported"),
    ],
)
def test_unusable_profile_is_refused(changes: dict[str, object], message: str) -> None:
    # Copying a profile skips the checks of the configuration.
    profile = PROFILE.model_copy(update=changes)
    with pytest.raises(ValueError, match=message) as caught:
        OllamaProvider(httpx.AsyncClient(trust_env=False), profile)
    assert SECRET not in str(caught.value).lower()


@pytest.mark.parametrize(
    "options",
    [
        # Without an explicit check for None, the empty ones would pass as defaults.
        {},
        False,
        0,
        "",
        {"think": False},
        SECRET,
        InferenceProfile,
        OllamaOptions().model_copy(update={"num_ctx": -1}),
        OllamaOptions().model_copy(update={"think": 1}),
        OllamaOptions().model_copy(update={"think": SECRET}),
        OllamaOptions().model_copy(update={SECRET: 1}),
    ],
    ids=range(11),
)
def test_incompatible_options_are_refused(options: object) -> None:
    profile = PROFILE.model_copy(update={"ollama_options": options})
    with pytest.raises(ValueError, match="must be valid OllamaOptions") as caught:
        OllamaProvider(httpx.AsyncClient(trust_env=False), profile)
    assert SECRET not in repr(caught.value)
    assert caught.value.__context__ is None


async def test_options_are_optional() -> None:
    service = Service(Body(line(end())))
    profile = PROFILE.model_copy(update={"ollama_options": None})
    provider = OllamaProvider(service.client, profile)
    assert [event async for event in provider.stream(REQUEST)][-1] == InferenceFinished("stop")
    payload = json.loads(service.requests[0].content)
    assert "think" not in payload
    assert payload["options"] == {"num_predict": 64}
    assert PROFILE.ollama_options == OllamaOptions(think=False, num_ctx=4096)
