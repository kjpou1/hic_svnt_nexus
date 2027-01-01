"""The neutral inference contract, its scripted provider and its stream check.

These tests say nothing about a real adapter or about the engine.
"""

# Makes Pyright fail if a type error that is expected below no longer occurs.
# pyright: reportUnnecessaryTypeIgnoreComment=true

import asyncio
import math
import traceback
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from dataclasses import FrozenInstanceError, fields
from typing import Any, get_args

import pytest
from fixtures.inference import Pause, ScriptedProvider, check_finished_stream

from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceError,
    InferenceErrorCode,
    InferenceEvent,
    InferenceFinished,
    InferenceProvider,
    InferenceRequest,
    InferenceStarted,
    InferenceTimings,
    Message,
    TextDelta,
    TokenUsage,
    ToolCall,
)

OPTIONS = GenerationOptions(max_output_tokens=64)
REQUEST = InferenceRequest((Message("system", "Be brief."), Message("user", "Hello")), OPTIONS)
STARTED = InferenceStarted("fake", "test-model")
TEXT = TextDelta("Hello")
STOP = InferenceFinished("stop")
LENGTH = InferenceFinished("length")

NOT_INTEGERS = [True, False, 1.0, math.nan, math.inf, "1"]
NOT_MEASUREMENTS = [True, False, -0.1, math.nan, math.inf, -math.inf, "1"]


async def collect(provider: InferenceProvider) -> list[InferenceEvent]:
    async with aclosing(provider.stream(REQUEST)) as events:
        return [event async for event in events]


# Values


@pytest.mark.parametrize("value", [*NOT_INTEGERS, None, 0, -1])
def test_output_limit_must_be_a_positive_integer(value: Any) -> None:
    with pytest.raises(ValueError, match="max_output_tokens"):
        GenerationOptions(max_output_tokens=value)


@pytest.mark.parametrize("value", NOT_MEASUREMENTS)
def test_temperature_must_be_a_finite_number(value: Any) -> None:
    with pytest.raises(ValueError, match="temperature"):
        GenerationOptions(64, temperature=value)


@pytest.mark.parametrize("value", NOT_INTEGERS)
def test_seed_must_be_an_integer(value: Any) -> None:
    with pytest.raises(ValueError, match="seed"):
        GenerationOptions(64, seed=value)


def test_valid_options_are_kept_and_others_stay_unset() -> None:
    options = GenerationOptions(1, temperature=0, seed=-1)
    assert (options.max_output_tokens, options.temperature, options.seed) == (1, 0, -1)
    assert (OPTIONS.temperature, OPTIONS.seed) == (None, None)


@pytest.mark.parametrize("field", [field.name for field in fields(TokenUsage)])
@pytest.mark.parametrize("value", [*NOT_INTEGERS, -1])
def test_token_counts_must_be_integers_and_not_negative(field: str, value: Any) -> None:
    with pytest.raises(ValueError, match="token counts"):
        TokenUsage(**{field: value})


@pytest.mark.parametrize("field", [field.name for field in fields(InferenceTimings)])
@pytest.mark.parametrize("value", NOT_MEASUREMENTS)
def test_durations_must_be_finite_and_not_negative(field: str, value: Any) -> None:
    with pytest.raises(ValueError, match="durations"):
        InferenceTimings(**{field: value})


def test_cached_tokens_are_part_of_the_input_tokens() -> None:
    TokenUsage(input_tokens=10, cached_input_tokens=10)
    TokenUsage(cached_input_tokens=10)  # The total may be unknown.
    with pytest.raises(ValueError, match="cached"):
        TokenUsage(input_tokens=10, cached_input_tokens=11)


def test_unknown_measurements_differ_from_zero() -> None:
    assert STOP.usage == TokenUsage(None, None, None)
    assert STOP.timings == InferenceTimings(None, None, None, None)
    assert TokenUsage(0, 0, 0) != TokenUsage()
    assert InferenceTimings(0, 0, 0, 0) != InferenceTimings()


@pytest.mark.parametrize(
    "roles",
    [
        [],
        ["system"],
        ["user", "assistant"],
        ["user", "system", "user"],
        ["system", "system", "user"],
    ],
)
def test_misplaced_messages_are_rejected(roles: list[Any]) -> None:
    with pytest.raises(ValueError, match="message"):
        InferenceRequest(tuple(Message(role, "text") for role in roles), OPTIONS)


@pytest.mark.parametrize("roles", [["user"], ["system", "user"], ["user", "assistant", "user"]])
def test_ordered_messages_are_accepted(roles: list[Any]) -> None:
    InferenceRequest(tuple(Message(role, "text") for role in roles), OPTIONS)


def test_empty_text_is_not_a_delta() -> None:
    with pytest.raises(ValueError, match="empty"):
        TextDelta("")


# Immutability


@pytest.mark.parametrize(
    "value",
    [*REQUEST.messages, OPTIONS, REQUEST, STARTED, TEXT, STOP, STOP.usage, STOP.timings],
    ids=lambda value: type(value).__name__,
)
def test_fields_cannot_be_assigned(value: Any) -> None:
    for field in fields(value):
        with pytest.raises(FrozenInstanceError):
            setattr(value, field.name, None)


def test_request_consists_of_immutable_values_only() -> None:
    # Frozen dataclasses protect only their own fields, so the contents matter too.
    assert type(REQUEST.messages) is tuple
    for part in (*REQUEST.messages, REQUEST.options):
        for field in fields(part):
            value = getattr(part, field.name)
            assert value == () or isinstance(value, str | int | float | None)


def test_equal_requests_have_equal_hashes() -> None:
    copy = InferenceRequest(tuple(Message(m.role, m.content) for m in REQUEST.messages), OPTIONS)
    assert copy == REQUEST
    assert hash(copy) == hash(REQUEST)


# Errors


@pytest.mark.parametrize("code", get_args(InferenceErrorCode))
def test_error_holds_only_its_code(code: InferenceErrorCode) -> None:
    error = InferenceError(code)
    assert error.code == code
    assert error.args == (code,)
    assert str(error) == code


@pytest.mark.parametrize("code", ["secret detail", "", None, ["secret detail"]])
def test_unknown_error_code_is_refused_without_showing_it(code: Any) -> None:
    with pytest.raises(ValueError) as caught:
        InferenceError(code)
    assert caught.value.args == ("unknown inference error code",)
    assert "secret detail" not in "".join(traceback.format_exception(caught.value))


# Streams


@pytest.mark.parametrize(
    "script",
    [
        pytest.param([STARTED, TEXT, TextDelta("!"), STOP], id="streaming service"),
        pytest.param([STARTED, TEXT, STOP], id="complete response"),
        pytest.param([STARTED, STOP], id="no text"),
        pytest.param([STARTED, TextDelta(" \n"), STOP], id="only whitespace"),
        pytest.param([STARTED, TEXT, LENGTH], id="truncated"),
    ],
)
async def test_well_formed_streams_pass_the_check(script: list[InferenceEvent]) -> None:
    # Well-formed does not mean usable: the engine will decide which answers it accepts.
    provider = ScriptedProvider(*script)
    events = await collect(provider)
    assert events == script
    check_finished_stream(events)
    assert provider.requests == [REQUEST]


@pytest.mark.parametrize(
    ("script", "problem"),
    [
        ([], "must not be empty"),
        ([TEXT, STOP], "must begin"),
        ([TEXT, STARTED, STOP], "must begin"),
        ([STARTED, STARTED, STOP], "only TextDelta"),
        ([STARTED], "must end"),
        ([STARTED, TEXT], "must end"),
        ([STARTED, STOP, TEXT], "must end"),
        ([STARTED, STOP, STOP], "only TextDelta"),
        ([STARTED, LENGTH, STOP], "only TextDelta"),
        ([STARTED, STOP, TEXT, STOP], "only TextDelta"),
    ],
)
async def test_malformed_streams_fail_the_check(script: list[InferenceEvent], problem: str) -> None:
    events = await collect(ScriptedProvider(*script))
    with pytest.raises(AssertionError, match=problem):
        check_finished_stream(events)


@pytest.mark.parametrize("intruder", [object(), None, "Hello", STOP.usage])
@pytest.mark.parametrize("position", [0, 1, 2, 3])
def test_foreign_objects_fail_the_check(intruder: object, position: int) -> None:
    events: list[object] = [STARTED, TEXT, STOP]
    events.insert(position, intruder)
    with pytest.raises(AssertionError):
        check_finished_stream(events)


@pytest.mark.parametrize("reason", ["content_filter", "", "STOP", None])
async def test_unsupported_completion_reason_fails_the_check(reason: Any) -> None:
    # The type does not check its reason at runtime, so a defective provider can do this.
    events = await collect(ScriptedProvider(STARTED, TEXT, InferenceFinished(reason)))
    with pytest.raises(AssertionError, match="completion reason"):
        check_finished_stream(events)


async def test_fragments_keep_their_exact_text() -> None:
    fragments = [" Perch\u00e9", " ", "\n", "\u2028", "l'aria", " \U0001f30d "]
    script = [STARTED, *(TextDelta(fragment) for fragment in fragments), STOP]
    events = await collect(ScriptedProvider(*script))
    assert [event.text for event in events if isinstance(event, TextDelta)] == fragments


@pytest.mark.parametrize("before", [[], [STARTED, TEXT]], ids=["before start", "after text"])
async def test_scripted_error_ends_the_stream(before: list[InferenceEvent]) -> None:
    provider = ScriptedProvider(*before, InferenceError("unavailable"), STOP)
    received: list[InferenceEvent] = []
    with pytest.raises(InferenceError) as caught:
        async with aclosing(provider.stream(REQUEST)) as events:
            async for event in events:
                received.append(event)
    assert received == before
    assert caught.value.code == "unavailable"
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert provider.active == 0


async def test_nothing_happens_before_iteration() -> None:
    provider = ScriptedProvider(STARTED, STOP)
    async with aclosing(provider.stream(REQUEST)):
        pass
    assert not provider.requests


async def test_leaving_early_closes_the_stream() -> None:
    provider = ScriptedProvider(STARTED, TEXT, STOP)
    async with aclosing(provider.stream(REQUEST)) as events:
        await anext(events)
        assert provider.active == 1
    assert provider.active == 0


async def test_cancelling_one_consumer_leaves_the_other_running() -> None:
    first_pause, second_pause = Pause(), Pause()
    provider = ScriptedProvider(STARTED, first_pause, TEXT, second_pause, STOP)
    # The group ends both consumers even if this test fails or runs out of time.
    async with asyncio.timeout(5), asyncio.TaskGroup() as consumers:
        ahead = consumers.create_task(collect(provider))
        await first_pause.entered.wait()
        first_pause.open.set()
        await second_pause.entered.wait()

        # The second stream starts from the beginning, although the first is halfway.
        first_pause.entered.clear()
        first_pause.open.clear()
        behind = consumers.create_task(collect(provider))
        await first_pause.entered.wait()
        assert provider.active == 2

        ahead.cancel()
        # Unlike awaiting the task, this cannot confuse its cancellation with ours.
        await asyncio.wait([ahead])
        assert ahead.cancelled()
        assert provider.active == 1

        first_pause.open.set()
        second_pause.open.set()
        assert await behind == [STARTED, TEXT, STOP]
    assert provider.active == 0


async def test_supervised_consumer_ends_when_the_deadline_expires() -> None:
    pause = Pause()
    provider = ScriptedProvider(STARTED, pause, STOP)
    consumer: asyncio.Task[list[InferenceEvent]] | None = None
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(5) as deadline, asyncio.TaskGroup() as consumers:
            consumer = consumers.create_task(collect(provider))
            await pause.entered.wait()
            assert provider.active == 1
            deadline.reschedule(asyncio.get_running_loop().time())
            await asyncio.Event().wait()  # Never set, like a signal that a defect prevents.
    assert consumer is not None
    assert consumer.cancelled()
    assert provider.active == 0


async def test_supervised_consumer_ends_when_an_assertion_fails() -> None:
    pause = Pause()
    provider = ScriptedProvider(STARTED, pause, STOP)
    consumer: asyncio.Task[list[InferenceEvent]] | None = None
    with pytest.RaisesGroup(pytest.RaisesExc(AssertionError, match="deliberate")):
        async with asyncio.timeout(5), asyncio.TaskGroup() as consumers:
            consumer = consumers.create_task(collect(provider))
            await pause.entered.wait()
            assert provider.active == 1
            raise AssertionError("deliberate")
    assert consumer is not None
    assert consumer.cancelled()
    assert provider.active == 0


# Typing. Pyright checks these; the expected errors are part of the contract.


class ReturnsCoroutine:
    async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
        return ScriptedProvider().stream(request)


class ReturnsIterator:
    async def stream(self, request: InferenceRequest) -> AsyncIterator[InferenceEvent]:
        yield STARTED


def check_types() -> None:
    """Never called."""
    accepted: InferenceProvider = ScriptedProvider()
    # The generator would have to be awaited first.
    coroutine: InferenceProvider = ReturnsCoroutine()  # pyright: ignore[reportAssignmentType]
    # An iterator need not have aclose().
    iterator: InferenceProvider = ReturnsIterator()  # pyright: ignore[reportAssignmentType]
    print(accepted, coroutine, iterator)

    InferenceFinished("content_filter")  # pyright: ignore[reportArgumentType]
    InferenceError("secret detail")  # pyright: ignore[reportArgumentType]
    Message("function", "text")  # pyright: ignore[reportArgumentType]
    InferenceRequest([Message("user", "text")], OPTIONS)  # pyright: ignore[reportArgumentType]


def describe(event: InferenceEvent) -> str:
    """Never called; Pyright reports a missing return if an event type is not handled."""
    match event:
        case InferenceStarted():
            return event.model
        case TextDelta():
            return event.text
        case ToolCall():
            return event.name
        case InferenceFinished():
            return event.reason
