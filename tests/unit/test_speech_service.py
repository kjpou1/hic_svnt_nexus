"""What both speech adapters share: admission, deadlines, errors, cleanup, privacy.

Every test runs with each adapter. No network is used, and long limits pass by moving
the clock of the event loop.
"""

import asyncio
import logging
from contextlib import aclosing

import httpx
import pytest
from fixtures.clock import Clock, SlowClose, rounds
from fixtures.inference import Pause
from fixtures.ollama import Body, Step
from fixtures.speech import KINDS, RECORDING, REPLY, TTS, Kind, SpeechHttp, floats
from fixtures.tasks import running

from hic_svnt_nexus.voice.speech import SpeechError, collect_speech

LIMIT, CLEANUP = 10.0, 5.0
SECRET = "s3cret mark"

pytestmark = pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.name)


@pytest.fixture
async def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock(monkeypatch)


async def failure(service: SpeechHttp) -> str:
    """Return the code of a failed exchange, which must have left nothing behind."""
    with pytest.raises(SpeechError) as caught:
        await service.adapter.use()
    # The original error may hold the request.
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    await assert_free(service)
    return caught.value.code


async def assert_free(service: SpeechHttp) -> None:
    assert service.body.closed
    assert not service.client.is_closed
    service.replace()
    await service.adapter.use()


# Errors


@pytest.mark.parametrize(
    ("status", "code"),
    [
        *((status, "unavailable") for status in (408, 429, 502, 503, 504)),
        *((status, "service_error") for status in (400, 401, 404, 422, 500)),
        *((status, "invalid_response") for status in (201, 204, 302, 307)),
    ],
)
async def test_status(kind: Kind, status: int, code: str) -> None:
    body = Body(SECRET.encode())
    service = SpeechHttp(kind, body, status, {"Location": "http://localhost:1/elsewhere"})
    with pytest.raises(SpeechError) as caught:
        await service.adapter.use()
    assert caught.value.code == code
    assert len(service.requests) == 1, "a redirect was followed"
    # It may repeat the request.
    assert body.sent == 0
    assert body.closed


async def test_compressed_answer_is_refused(kind: Kind) -> None:
    service = SpeechHttp(kind, headers={"Content-Encoding": "gzip"})
    with pytest.raises(SpeechError) as caught:
        await service.adapter.use()
    assert caught.value.code == "invalid_response"
    assert service.body.sent == 0
    assert service.body.closed
    assert service.requests[0].headers["Accept-Encoding"] == "identity"


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ConnectError(SECRET), "unavailable"),
        (httpx.WriteError(SECRET), "unavailable"),
        (httpx.RemoteProtocolError(SECRET), "unavailable"),
        (OSError(SECRET), "unavailable"),
        (httpx.ConnectTimeout(SECRET), "timeout"),
        (httpx.WriteTimeout(SECRET), "timeout"),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, Exception) else value,
)
async def test_failure_before_an_answer(kind: Kind, error: Exception, code: str) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise error

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
        adapter = kind.build(client)
        for _ in range(2):  # The second one shows that the place is free.
            with pytest.raises(SpeechError) as caught:
                await adapter.use()
            assert caught.value.code == code
            assert caught.value.__context__ is None


@pytest.mark.parametrize("received", [0, 1])
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ReadError(SECRET), "invalid_response"),
        (httpx.RemoteProtocolError(SECRET), "invalid_response"),
        (httpx.ReadTimeout(SECRET), "timeout"),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, Exception) else value,
)
async def test_answer_that_breaks_off(
    kind: Kind, received: int, error: Exception, code: str
) -> None:
    assert await failure(SpeechHttp(kind, Body(*kind.good[:received], error))) == code


async def test_defect_is_not_translated(kind: Kind) -> None:
    defect = RuntimeError("a defect")
    service = SpeechHttp(kind, Body(defect))
    with pytest.raises(RuntimeError) as caught:
        await service.adapter.use()
    assert caught.value is defect
    service.replace()
    await service.adapter.use()


@pytest.mark.parametrize(
    ("error", "code"), [(OSError(SECRET), "unavailable"), (TimeoutError(SECRET), "timeout")]
)
async def test_failure_to_close_is_not_a_success(kind: Kind, error: Exception, code: str) -> None:
    assert await failure(SpeechHttp(kind, Body(*kind.good, close_error=error))) == code


# Admission


async def test_second_exchange_is_refused_without_a_connection(kind: Kind) -> None:
    pause = Pause()
    service = SpeechHttp(kind, Body(pause, *kind.good))
    async with running(service.adapter.use(), pause.entered) as task:
        with pytest.raises(SpeechError) as caught:
            await service.adapter.use()
        assert caught.value.code == "busy"
        assert len(service.requests) == 1
        pause.open.set()
        await task
    service.replace()
    await service.adapter.use()


async def test_services_have_separate_places(kind: Kind) -> None:
    pause = Pause()
    service = SpeechHttp(kind, Body(pause))
    other = SpeechHttp(kind)
    async with running(service.adapter.use(), pause.entered):
        await other.adapter.use()


async def test_what_is_out_of_bounds_takes_no_place(kind: Kind) -> None:
    pause = Pause()
    service = SpeechHttp(kind, Body(pause))
    async with running(service.adapter.use(), pause.entered):
        # Otherwise, these would be "busy".
        with pytest.raises(ValueError):
            await service.adapter.stt.transcribe(bytes(960_002))
        with pytest.raises(ValueError):
            await collect_speech(service.adapter.tts, "a" * 1001, "en")
    assert len(service.requests) == 1


# Time limits


@pytest.mark.parametrize("limit", [0.0, -1.0, 60.1, float("nan"), float("inf")])
def test_invalid_time_limit(kind: Kind, limit: float) -> None:
    with pytest.raises(ValueError, match="timeout"):
        kind.build(httpx.AsyncClient(), limit)


@pytest.mark.parametrize("before", [0, 1], ids=["first piece", "later piece"])
async def test_deadline_ends_a_silent_answer(kind: Kind, clock: Clock, before: int) -> None:
    pause = Pause()
    service = SpeechHttp(kind, Body(*kind.good[:before], pause))
    async with running(service.adapter.use(), pause.entered) as task:
        clock.advance(LIMIT - 1)
        await rounds()
        assert not task.done()
        clock.advance(1)
        await rounds()
        error = task.exception()
    assert isinstance(error, SpeechError)
    assert error.code == "timeout"
    assert error.__context__ is None
    await assert_free(service)


async def test_deadline_covers_the_wait_for_an_answer(kind: Kind, clock: Clock) -> None:
    asked = asyncio.Event()

    async def never(request: httpx.Request) -> httpx.Response:
        asked.set()
        await asyncio.Event().wait()
        raise AssertionError

    client = httpx.AsyncClient(transport=httpx.MockTransport(never))
    async with client, running(kind.build(client).use(), asked) as task:
        clock.advance(LIMIT)
        await rounds()
        error = task.exception()
    assert isinstance(error, SpeechError)
    assert error.code == "timeout"


async def test_steady_answer_ends_at_the_deadline(kind: Kind, clock: Clock) -> None:
    class Steady(Body):
        async def __aiter__(self):
            while True:
                self.sent += 1
                clock.advance(1)
                await asyncio.sleep(0)
                yield b""

    body = Steady()
    service = SpeechHttp(kind, body)
    with pytest.raises(SpeechError) as caught:
        await service.adapter.use()
    assert caught.value.code == "timeout"
    assert body.sent <= LIMIT + 1


async def test_complete_but_late_answer_is_a_timeout(kind: Kind, clock: Clock) -> None:
    pause = Pause()
    body = SlowClose(*kind.good, pause)
    service = SpeechHttp(kind, body)
    async with running(service.adapter.use(), pause.entered) as task:
        clock.advance(LIMIT - 2)
        pause.open.set()
        await body.closing.wait()
        # Closing takes 3 s: within its own limit, but after the deadline.
        clock.advance(3)
        await rounds()
        assert not task.done()
        body.may_close.set()
        await rounds()
        error = task.exception()
    assert isinstance(error, SpeechError)
    assert error.code == "timeout"


async def test_only_the_deadline_limits_reading(kind: Kind) -> None:
    service = SpeechHttp(kind)
    await service.adapter.use()
    timeouts = service.requests[0].extensions["timeout"]
    assert timeouts == {"connect": 5.0, "read": LIMIT, "write": 5.0, "pool": 5.0}


async def test_caller_may_have_a_shorter_limit(kind: Kind, clock: Clock) -> None:
    pause = Pause()
    service = SpeechHttp(kind, Body(pause))

    async def turn() -> None:
        async with asyncio.timeout(2):
            await service.adapter.use()

    async with running(turn(), pause.entered) as task:
        clock.advance(2)
        await rounds()
        # The caller's own limit, and not an error of the service.
        assert isinstance(task.exception(), TimeoutError)
    await assert_free(service)


# Cancellation


async def test_cancellation_while_connecting(kind: Kind) -> None:
    asked = asyncio.Event()

    async def first_never(request: httpx.Request) -> httpx.Response:
        if not asked.is_set():
            asked.set()
            await asyncio.Event().wait()
        return httpx.Response(200, stream=Body(*kind.good), headers=kind.headers)

    async with httpx.AsyncClient(transport=httpx.MockTransport(first_never)) as client:
        adapter = kind.build(client)
        async with running(adapter.use(), asked) as task:
            task.cancel()
            await rounds()
            assert task.cancelled()
        await adapter.use()


@pytest.mark.parametrize("before", [0, 1])
async def test_cancellation_while_receiving(kind: Kind, before: int) -> None:
    pause = Pause()
    service = SpeechHttp(kind, Body(*kind.good[:before], pause))
    async with running(service.adapter.use(), pause.entered) as task:
        task.cancel()
        await rounds()
        assert task.cancelled()
    await assert_free(service)


@pytest.mark.parametrize("ended_by", ["limit", "second cancellation"])
@pytest.mark.parametrize("first", ["end", "cancellation"])
async def test_cleanup_is_limited(kind: Kind, clock: Clock, first: str, ended_by: str) -> None:
    pause = Pause()
    body = SlowClose(*kind.good) if first == "end" else SlowClose(pause)
    service = SpeechHttp(kind, body)
    reached = body.closing if first == "end" else pause.entered
    async with running(service.adapter.use(), reached) as task:
        if first == "cancellation":
            task.cancel()
            await rounds()
            assert body.closing.is_set()
        with pytest.raises(SpeechError) as caught:
            await service.adapter.use()
        assert caught.value.code == "busy", "the place is free only after the cleanup"
        if ended_by == "limit":
            clock.advance(CLEANUP)
        else:
            task.cancel()
        await rounds()
        assert task.done()
        assert task.cancelled() is (first == "cancellation" or ended_by != "limit")
    service.replace()
    await service.adapter.use()


# Privacy


@pytest.mark.parametrize(
    ("steps", "status"),
    [
        ([], 200),
        ([SECRET.encode()], 200),
        ([SECRET.encode()], 422),
        ([SECRET.encode()], 500),
        ([httpx.ReadError(SECRET)], 200),
    ],
    ids=["success", "invalid", "422", "500", "broken"],
)
async def test_nothing_is_logged(
    kind: Kind, steps: list[Step], status: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    service = SpeechHttp(kind, Body(*(steps or kind.good)), status)
    shown = ""
    try:
        await service.adapter.use()
    except SpeechError as error:
        shown = f"{error} {error!r} {error.args}"
    # The place, the words and the voice are also in the adapters themselves.
    shown += f"{service.adapter.stt!r} {service.adapter.tts!r} {caplog.text}"
    assert "mark" not in shown
    assert RECORDING[:8].hex() not in shown


# Suspended consumers. Only synthesis yields, so these use it whatever ``kind`` is.


async def test_consumer_that_holds_a_piece(kind: Kind, clock: Clock) -> None:
    service = SpeechHttp(TTS, Body(floats(0.5), floats(0.5)))
    tts = service.adapter.tts
    async with aclosing(tts.synthesize(REPLY, "en")) as pieces:
        await anext(pieces)
        # No time limit interrupts the code of the consumer, however long it takes.
        clock.advance(LIMIT * 10)
        await rounds()
        assert not service.body.closed
        with pytest.raises(SpeechError) as caught:
            await collect_speech(tts, REPLY, "en")
        assert caught.value.code == "busy"
        # The deadline is noticed with the next step, and nothing more is delivered.
        with pytest.raises(SpeechError) as caught:
            await anext(pieces)
    assert caught.value.code == "timeout"
    await assert_free(service)


async def test_consumer_that_stops_early(kind: Kind) -> None:
    service = SpeechHttp(TTS)
    async with aclosing(service.adapter.tts.synthesize(REPLY, "en")) as pieces:
        await anext(pieces)
    assert service.body.sent == 1
    await assert_free(service)


async def test_generator_that_was_never_started_takes_no_place(kind: Kind) -> None:
    service = SpeechHttp(TTS)
    unused = service.adapter.tts.synthesize(REPLY, "en")
    await service.adapter.use()
    await unused.aclose()


async def test_stalled_client_of_a_collected_reply_holds_no_place(kind: Kind) -> None:
    """How an experiment has to report: collect first, and yield afterwards."""
    service = SpeechHttp(TTS, Body(floats(0.5) * 2400))

    async def experiment():
        yield "started"
        speech = await collect_speech(service.adapter.tts, REPLY, "en")
        yield len(speech.pcm)

    async with aclosing(experiment()) as events:
        assert await anext(events) == "started"
        await service.adapter.use()
        assert await anext(events) == 4800
        # The client accepts nothing more, and the service can be used.
        await service.adapter.use()
