"""Admission, deadlines, cancellation and cleanup of the Ollama adapter.

No network is used. Long limits pass by moving the clock of the event loop, so no
test waits for them. ``tests/integration/test_ollama_http.py`` uses real sockets.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Coroutine
from contextlib import aclosing, asynccontextmanager

import httpx
import pytest
from fixtures.inference import Pause
from fixtures.ollama import (
    PROFILE,
    REQUEST,
    SECRET,
    STARTED,
    Body,
    Service,
    Step,
    end,
    line,
    run,
    run_until_error,
    text,
)
from fixtures.tasks import running

from hic_svnt_nexus.harness.inference import (
    InferenceError,
    InferenceEvent,
    InferenceFinished,
    TextDelta,
)
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider

# The limits of PROFILE, which has the defaults.
OVERALL, CLEANUP = 120.0, 5.0


class Clock:
    """Moves the time of the running event loop forward."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        loop = asyncio.get_running_loop()
        real, self._offset = loop.time, 0.0
        monkeypatch.setattr(loop, "time", lambda: real() + self._offset)

    def advance(self, seconds: float) -> None:
        self._offset += seconds


@pytest.fixture
async def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock(monkeypatch)


class SlowClose(Body):
    """A body that takes until ``may_close`` to close."""

    def __init__(self, *steps: Step) -> None:
        super().__init__(*steps)
        self.closing = asyncio.Event()
        self.may_close = asyncio.Event()
        self.attempts = 0
        self.interrupted = False

    async def aclose(self) -> None:
        self.attempts += 1
        self.closing.set()
        try:
            await self.may_close.wait()
        except asyncio.CancelledError:
            self.interrupted = True
            raise
        finally:
            await super().aclose()


async def rounds(count: int = 20) -> None:
    """Let the event loop run everything that is due."""
    for _ in range(count):
        await asyncio.sleep(0)


async def finish(task: asyncio.Task[object]) -> None:
    """Let ``task`` end. Fails, instead of waiting forever, if it does not."""
    await rounds()
    assert task.done(), "the task is still running"


@asynccontextmanager
async def waiting[T](
    work: Coroutine[object, object, T], reached: asyncio.Event
) -> AsyncGenerator[asyncio.Task[T]]:
    """Like ``running``, but ``work`` must also stay at the point that it reached."""
    async with running(work, reached) as task:
        await rounds()
        assert not task.done()
        yield task


async def assert_admits(provider: OllamaProvider) -> None:
    async with aclosing(provider.stream(REQUEST)) as events:
        assert await anext(events) == STARTED


async def assert_busy(provider: OllamaProvider) -> None:
    with pytest.raises(InferenceError) as caught:
        await anext(provider.stream(REQUEST))
    assert caught.value.code == "busy"
    assert caught.value.__context__ is None


# The helper for tasks


@pytest.mark.parametrize("stubborn", [False, True])
async def test_no_task_survives_a_failed_test(stubborn: bool) -> None:
    reached = asyncio.Event()

    async def work() -> None:
        try:
            reached.set()
            await asyncio.Event().wait()
        finally:
            if stubborn:
                await asyncio.Event().wait()

    before = asyncio.all_tasks()
    with pytest.raises(AssertionError, match="the test failed"):
        async with waiting(work(), reached):
            raise AssertionError("the test failed")
    assert asyncio.all_tasks() == before


async def test_no_task_survives_an_expired_test_deadline() -> None:
    before = asyncio.all_tasks()
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01), waiting(asyncio.sleep(60), asyncio.Event()):
            pass
    assert asyncio.all_tasks() == before


# Admission


@pytest.mark.parametrize("limit", [1, 4])
async def test_requests_over_the_limit_are_refused_at_once(limit: int) -> None:
    profile = PROFILE.model_copy(update={"max_concurrent_generations": limit})
    service = Service(Body(), profile=profile)
    streams = [service.provider.stream(REQUEST) for _ in range(limit + 1)]

    async def begin(stream: AsyncGenerator[InferenceEvent]) -> object:
        try:
            return await anext(stream)
        except InferenceError as error:
            return error.code

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(begin(stream)) for stream in streams]
    assert [task.result() for task in tasks] == [STARTED] * limit + ["busy"]
    await assert_busy(service.provider)
    assert service.requests == []
    # One place becomes free, and only one.
    await streams[0].aclose()
    replacement = service.provider.stream(REQUEST)
    assert await anext(replacement) == STARTED
    await assert_busy(service.provider)
    for stream in (*streams, replacement):
        await stream.aclose()
    await assert_admits(service.provider)


async def test_stream_takes_no_place_before_it_is_used() -> None:
    provider = Service(Body()).provider
    unused = provider.stream(REQUEST)
    await assert_admits(provider)
    await unused.aclose()
    await assert_admits(provider)


async def test_providers_have_separate_limits() -> None:
    first, second = Service(Body()).provider, Service(Body()).provider
    async with aclosing(first.stream(REQUEST)) as events:
        await anext(events)
        await assert_busy(first)
        await assert_admits(second)


async def test_place_is_free_at_the_finish_event() -> None:
    body = Body(line(text("a")), line(end()))
    provider = Service(body).provider
    async with aclosing(provider.stream(REQUEST)) as events:
        async for event in events:
            if isinstance(event, InferenceFinished):
                assert body.closed
                await assert_admits(provider)
            else:
                await assert_busy(provider)
    # Ending the first stream does not free a second place.
    async with aclosing(provider.stream(REQUEST)) as events:
        await anext(events)
        await assert_busy(provider)


@pytest.mark.parametrize(
    ("steps", "status"),
    [
        ([b"x\n"], 200),
        ([line(text("a"))], 200),
        ([httpx.ReadError(SECRET)], 200),
        ([RuntimeError("a defect")], 200),
        ([], 500),
        ([b"{}"], 404),
    ],
    ids=range(6),
)
async def test_place_is_free_after_a_failure(steps: list[Step], status: int) -> None:
    service = Service(Body(*steps), status)
    with pytest.raises((InferenceError, RuntimeError)):
        await run(service)
    await assert_admits(service.provider)


async def test_place_is_free_after_a_failed_connection() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(SECRET)

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as client:
        provider = OllamaProvider(client, PROFILE)
        with pytest.raises(InferenceError):
            async for _ in provider.stream(REQUEST):
                pass
        await assert_admits(provider)


async def test_place_is_free_after_an_early_stop() -> None:
    service = Service(Body(line(text("a")), line(end())))
    async with aclosing(service.provider.stream(REQUEST)) as events:
        await anext(events)
        await anext(events)
    await assert_admits(service.provider)


# Overall deadline


async def test_deadline_ends_a_silent_response(clock: Clock) -> None:
    pause = Pause()
    service = Service(Body(line(text("a")), pause))
    async with waiting(run_until_error(service), pause.entered) as task:
        clock.advance(OVERALL - 1)
        await rounds()
        assert not task.done()
        clock.advance(1)
        await finish(task)
        received, error = task.result()
        assert received == [STARTED, TextDelta("a")]
        assert error.code == "timeout"
        await assert_admits(service.provider)


async def test_deadline_covers_the_wait_for_a_response(clock: Clock) -> None:
    asked = asyncio.Event()

    async def never_answer(request: httpx.Request) -> httpx.Response:
        asked.set()
        await asyncio.Event().wait()
        raise AssertionError

    async with httpx.AsyncClient(transport=httpx.MockTransport(never_answer)) as client:
        provider = OllamaProvider(client, PROFILE)

        async def consume() -> None:
            async for _ in provider.stream(REQUEST):
                pass

        async with waiting(consume(), asked) as task:
            clock.advance(OVERALL)
            await finish(task)
            error = task.exception()
            assert isinstance(error, InferenceError)
            assert error.code == "timeout"
            assert error.__context__ is None
            await assert_admits(provider)


async def test_deadline_covers_the_body_of_404(clock: Clock) -> None:
    pause = Pause()
    async with waiting(run_until_error(Service(Body(pause), 404)), pause.entered) as task:
        clock.advance(OVERALL)
        await finish(task)
        assert task.result()[1].code == "timeout"


async def test_deadline_ends_a_response_that_never_falls_silent(clock: Clock) -> None:
    class BlankLines(Body):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            while True:
                self.sent += 1
                clock.advance(1)
                await asyncio.sleep(0)
                yield b"\n"

    body = BlankLines()
    _, error = await run_until_error(Service(body))
    assert error.code == "timeout"
    assert body.sent <= OVERALL + 1


async def test_nothing_is_limited_while_the_consumer_holds_an_event(clock: Clock) -> None:
    """The rest has already arrived, so that reading it never waits."""
    service = Service(Body(line(text("a")) + line(text("b")) + line(end())))
    async with aclosing(service.provider.stream(REQUEST)) as events:
        await anext(events)
        assert await anext(events) == TextDelta("a")
        clock.advance(OVERALL * 10)
        await rounds()
        # Documented limitation: the connection and the place stay taken.
        assert not service.body.closed
        await assert_busy(service.provider)
        # The deadline is noticed now, and no further text is delivered.
        with pytest.raises(InferenceError) as caught:
            await anext(events)
    assert caught.value.code == "timeout"
    assert caught.value.__context__ is None
    assert service.body.closed
    await assert_admits(service.provider)


class LateBody(Body):
    """Passes the deadline before its last step, without ever waiting."""

    def __init__(self, clock: Clock, *steps: Step) -> None:
        super().__init__(*steps)
        self._clock = clock

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for data in super().__aiter__():
            if self.sent == len(self._steps):
                self._clock.advance(OVERALL)
            yield data


@pytest.mark.parametrize("last", [text("b"), end()], ids=["text", "terminal record"])
async def test_record_that_arrives_late_is_not_delivered(
    clock: Clock, last: dict[str, object]
) -> None:
    service = Service(LateBody(clock, line(text("a")), line(last)))
    received, error = await run_until_error(service)
    assert received == [STARTED, TextDelta("a")]
    assert error.code == "timeout"
    await assert_admits(service.provider)


async def test_error_body_that_arrives_late_is_not_used(clock: Clock) -> None:
    body = LateBody(clock, b'{"error":"model \'a\' not found"}')
    assert (await run_until_error(Service(body, 404)))[1].code == "timeout"


@pytest.mark.parametrize("status", [200, 500])
async def test_response_that_arrives_late_is_closed(clock: Clock, status: int) -> None:
    body = Body(line(end()))

    def answer_late(request: httpx.Request) -> httpx.Response:
        clock.advance(OVERALL)
        return httpx.Response(status, stream=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer_late)) as client:
        provider = OllamaProvider(client, PROFILE)
        with pytest.raises(InferenceError) as caught:
            async for event in provider.stream(REQUEST):
                assert event == STARTED
        assert caught.value.code == "timeout"
        assert caught.value.__context__ is None
        assert body.closed
        assert body.sent == 0
        await assert_admits(provider)


async def test_deadline_may_pass_before_the_request_is_sent(clock: Clock) -> None:
    service = Service(Body(line(end())))
    with pytest.raises(InferenceError) as caught:
        async for _ in service.provider.stream(REQUEST):
            clock.advance(OVERALL)
    assert caught.value.code == "timeout"
    assert service.requests == []


async def test_pauses_within_the_deadline_are_harmless(clock: Clock) -> None:
    received: list[InferenceEvent] = []
    async for event in Service(Body(line(text("a")), line(end()))).provider.stream(REQUEST):
        received.append(event)
        clock.advance(OVERALL / 3)
    assert received == [STARTED, TextDelta("a"), InferenceFinished("stop")]


async def test_nothing_can_expire_after_the_finish_event(clock: Clock) -> None:
    async for _ in Service(Body(line(end()))).provider.stream(REQUEST):
        clock.advance(OVERALL - 1)


async def test_read_timeout_belongs_to_the_profile_and_the_others_to_the_client() -> None:
    service = Service(Body(line(end())))
    service.client.timeout = httpx.Timeout(connect=1, read=2, write=3, pool=4)
    provider = OllamaProvider(service.client, PROFILE.model_copy(update={"read_timeout": 7.0}))
    assert [event async for event in provider.stream(REQUEST)][-1] == InferenceFinished("stop")
    timeouts = service.requests[0].extensions["timeout"]
    assert timeouts == {"connect": 1, "read": 7, "write": 3, "pool": 4}


# Closing at the normal end of a response


@pytest.mark.parametrize(
    ("close_error", "code"),
    [
        (OSError(SECRET), "unavailable"),
        (httpx.ReadError(SECRET), "unavailable"),
        (httpx.CloseError(SECRET), "unavailable"),
        (httpx.ReadTimeout(SECRET), "timeout"),
        (TimeoutError(SECRET), "timeout"),
    ],
    ids=["OSError", "ReadError", "CloseError", "ReadTimeout", "TimeoutError"],
)
async def test_failure_to_close_is_not_a_success(
    close_error: Exception, code: str, caplog: pytest.LogCaptureFixture
) -> None:
    service = Service(Body(line(end()), close_error=close_error))
    received, error = await run_until_error(service)
    assert received == [STARTED]
    assert error.code == code
    assert SECRET not in f"{error!r}{caplog.text}"
    await assert_admits(service.provider)


async def test_defect_while_closing_is_not_translated() -> None:
    defect = RuntimeError("a defect")
    service = Service(Body(line(end()), close_error=defect))
    with pytest.raises(RuntimeError) as caught:
        await run(service)
    assert caught.value is defect
    await assert_admits(service.provider)


async def test_an_invalid_stream_matters_more_than_a_failure_to_close() -> None:
    service = Service(Body(line(text("a")), close_error=OSError(SECRET)))
    assert (await run_until_error(service))[1].code == "invalid_response"


async def test_closing_is_limited(clock: Clock) -> None:
    body = SlowClose(line(end()))
    service = Service(body)
    async with waiting(run_until_error(service), body.closing) as task:
        clock.advance(CLEANUP - 1)
        await rounds()
        assert not task.done()
        clock.advance(1)
        await finish(task)
        received, error = task.result()
        assert received == [STARTED]
        assert error.code == "timeout"
        assert body.interrupted
        assert body.attempts == 1
        await assert_admits(service.provider)


@pytest.mark.parametrize("in_time", [True, False])
async def test_success_requires_closing_before_the_deadline(clock: Clock, in_time: bool) -> None:
    """After the deadline, closing may still end properly, but not as a success."""
    body = SlowClose(line(text("a")), line(end()))
    service = Service(body)

    async def consume() -> list[InferenceEvent]:
        received: list[InferenceEvent] = []
        async for event in service.provider.stream(REQUEST):
            received.append(event)
            if isinstance(event, TextDelta):
                clock.advance(OVERALL - 2)
        return received

    async with waiting(consume(), body.closing) as task:
        clock.advance(1 if in_time else 3)
        await rounds()
        assert not task.done(), "closing must not be interrupted by the deadline"
        body.may_close.set()
        await finish(task)
        assert body.closed
        assert not body.interrupted
        if in_time:
            assert task.result()[-1] == InferenceFinished("stop")
        else:
            error = task.exception()
            assert isinstance(error, InferenceError)
            assert error.code == "timeout"
            assert error.__context__ is None
        await assert_admits(service.provider)


# Closing after a failure


async def test_closing_after_a_failure_is_limited(
    clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    body = SlowClose(b"x\n")
    service = Service(body)
    async with waiting(run_until_error(service), body.closing) as task:
        clock.advance(CLEANUP)
        await finish(task)
        assert task.result()[1].code == "invalid_response"
        assert "closing a response failed: TimeoutError" in caplog.text
        await assert_admits(service.provider)


async def test_closing_after_the_deadline_gets_its_own_time(clock: Clock) -> None:
    pause = Pause()
    body = SlowClose(pause)
    async with waiting(run_until_error(Service(body)), pause.entered) as task:
        clock.advance(OVERALL)
        await rounds()
        assert body.closing.is_set()
        clock.advance(CLEANUP - 1)
        await rounds()
        assert not task.done()
        body.may_close.set()
        await finish(task)
        assert task.result()[1].code == "timeout"
        assert not body.interrupted


async def test_transport_that_hangs_when_interrupted_is_limited(clock: Clock) -> None:
    """HTTPX's transport closes its connection inside the interrupted step."""

    class HangsWhenInterrupted(Body):
        def __init__(self) -> None:
            super().__init__()
            self.waiting = asyncio.Event()
            self.unwinding = asyncio.Event()

        async def __aiter__(self) -> AsyncIterator[bytes]:
            try:
                self.waiting.set()
                await asyncio.Event().wait()
            finally:
                self.unwinding.set()
                await asyncio.Event().wait()
            yield b""

    body = HangsWhenInterrupted()
    service = Service(body)
    async with waiting(run_until_error(service), body.waiting) as task:
        clock.advance(OVERALL)
        await rounds()
        assert body.unwinding.is_set()
        assert not task.done()
        clock.advance(CLEANUP)
        await finish(task)
        assert task.result()[1].code == "timeout"
        await assert_admits(service.provider)


# Cancellation


@pytest.mark.parametrize("deadline_first", [True, False])
@pytest.mark.parametrize("passed", [OVERALL, OVERALL + CLEANUP])
async def test_cancellation_wins_over_a_deadline_at_the_same_moment(
    clock: Clock, passed: float, deadline_first: bool
) -> None:
    pause = Pause()
    service = Service(Body(pause))
    async with waiting(run(service), pause.entered) as task:
        clock.advance(passed)
        if deadline_first:
            # The timers run, but the task has not had its turn yet.
            await rounds(2)
            assert task.cancelling() > 0
            assert not service.body.closed
        else:
            assert task.cancelling() == 0
        task.cancel()
        await finish(task)
        assert task.cancelled()
        assert service.body.closed
        await assert_admits(service.provider)


@pytest.mark.parametrize("limit_first", [True, False])
async def test_cancellation_wins_over_the_cleanup_limit_at_the_same_moment(
    clock: Clock, limit_first: bool
) -> None:
    body = SlowClose(line(end()))
    service = Service(body)
    async with waiting(run(service), body.closing) as task:
        clock.advance(CLEANUP)
        if limit_first:
            await rounds(2)
            assert task.cancelling() == 1
            assert not body.interrupted
        task.cancel()
        await finish(task)
        assert task.cancelled()
        await assert_admits(service.provider)


@pytest.mark.parametrize("steps", [[line(end())], [b"x\n"]], ids=["normal end", "after a failure"])
async def test_cancellation_while_closing(steps: list[Step]) -> None:
    body = SlowClose(*steps)
    service = Service(body)
    async with waiting(run(service), body.closing) as task:
        task.cancel()
        await finish(task)
        assert task.cancelled()
        assert body.interrupted
        assert body.attempts == 1
        await assert_admits(service.provider)


async def test_cancellation_while_closing_after_the_deadline(clock: Clock) -> None:
    pause = Pause()
    body = SlowClose(pause)
    service = Service(body)
    async with waiting(run(service), pause.entered) as task:
        clock.advance(OVERALL)
        await rounds()
        assert body.closing.is_set()
        task.cancel()
        await finish(task)
        assert task.cancelled()
        await assert_admits(service.provider)


@pytest.mark.parametrize("ended_by", ["limit", "second cancellation"])
async def test_closing_after_a_cancellation_is_limited(clock: Clock, ended_by: str) -> None:
    pause = Pause()
    body = SlowClose(pause)
    service = Service(body)
    async with waiting(run(service), pause.entered) as task:
        task.cancel()
        await rounds()
        assert body.closing.is_set()
        assert not task.done()
        if ended_by == "limit":
            clock.advance(CLEANUP)
        else:
            task.cancel()
        await finish(task)
        assert task.cancelled()
        assert body.interrupted
        await assert_admits(service.provider)
