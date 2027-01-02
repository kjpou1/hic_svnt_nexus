"""Model input, and the engine's use of a provider."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from datetime import UTC
from typing import cast

import pytest
from fixtures.inference import Pause, ScriptedProvider
from fixtures.tasks import running

from hic_svnt_nexus.harness.context import (
    LOCAL_USER,
    ClientId,
    ConversationBusyError,
    ConversationId,
    ConversationNotFoundError,
    RunContext,
    RunId,
    RunRequest,
    Turn,
)
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.events import (
    AnswerDelta,
    AssistantResponse,
    FailureCode,
    ModelStarted,
    RunCompleted,
    RunEvent,
    RunFailed,
    RunStarted,
)
from hic_svnt_nexus.harness.generation import GenerationPolicy, build_request, select_history
from hic_svnt_nexus.harness.inference import (
    CompletionReason,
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
)
from hic_svnt_nexus.harness.records import (
    ModelCallRecord,
    RequestRecord,
    RunObserver,
    RunRecord,
)
from hic_svnt_nexus.harness.router import PhraseRouter, RouteDecision
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.observability.log import log_record
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.registry import SkillRegistry

STARTED = InferenceStarted("local", "small")
STOP = InferenceFinished("stop")
POLICY = GenerationPolicy("Be brief.", max_output_tokens=7, max_history_characters=20)
SECRET = "private words"


class Chat:
    """An engine with one conversation."""

    def __init__(
        self,
        provider: InferenceProvider,
        policy: GenerationPolicy = POLICY,
        max_turns: int = 50,
        observer: RunObserver | None = None,
    ) -> None:
        self.records: list[RequestRecord] = []
        self.store = InMemoryConversationStore(max_turns=max_turns)
        self.engine = AgentEngine(
            PhraseRouter(PHRASES),
            SkillRegistry(),
            self.store,
            provider=provider,
            generation=policy,
            observer=observer or self.records.append,
        )
        self.id = self.store.create()

    async def ask(self, text: str = "Hello", id: ConversationId | None = None) -> list[RunEvent]:
        request = RunRequest(id or self.id, ClientId("test"), text)
        async with self.engine.open_run(request) as events:
            return [event async for event in events]

    @property
    def run_record(self) -> RunRecord:
        """The latest record, which must be about a run."""
        record = self.records[-1]
        assert isinstance(record, RunRecord)
        return record

    @property
    def history(self) -> tuple[Turn, ...]:
        """The committed turns; also proves that the conversation is free."""
        lease = self.store.claim(self.id)
        lease.release()
        return lease.history


def failure(events: list[RunEvent]) -> FailureCode:
    assert isinstance(events[0], RunStarted)
    assert not any(isinstance(event, RunCompleted | RunFailed) for event in events[:-1])
    assert isinstance(events[-1], RunFailed)
    return events[-1].code


# Input


def turn(size: int, name: str = "a") -> Turn:
    return Turn(name, "x" * (size - 1))


def test_history_is_the_latest_whole_turns_in_order() -> None:
    old, middle, new = turn(5, "o"), turn(8, "m"), turn(12, "n")
    history = (old, middle, new)
    assert select_history(history, 25) == [old, middle, new]
    assert select_history(history, 24) == [middle, new]
    assert select_history(history, 20) == [middle, new]
    assert select_history(history, 19) == [new]
    assert select_history(history, 11) == []
    assert select_history(history, 0) == []


def test_history_has_no_gaps() -> None:
    # The oldest would fit, but only by leaving out the turn after it.
    assert select_history((turn(2), turn(50), turn(3)), 10) == [turn(3)]


def test_unsupported_turns_are_left_out_and_use_no_budget() -> None:
    unsupported = Turn("joke", "y" * 100, "unsupported")
    assert select_history((turn(4), unsupported, turn(5)), 9) == [turn(4), turn(5)]


def test_request_has_the_prompt_the_history_and_the_message() -> None:
    context = RunContext(
        RunId("r"), ConversationId("c"), ClientId("t"), LOCAL_USER, "x" * 500, (Turn("hi", "hey"),)
    )
    request = build_request(context, POLICY)
    assert request.messages == (
        Message("system", "Be brief."),
        Message("user", "hi"),
        Message("assistant", "hey"),
        # The current message is never shortened by the limit for the history.
        Message("user", "x" * 500),
    )
    assert request.options == GenerationOptions(max_output_tokens=7)


# Success


async def test_answer_is_streamed_and_committed() -> None:
    provider = ScriptedProvider(STARTED, TextDelta(" Hi"), TextDelta("\n"), TextDelta("you "), STOP)
    chat = Chat(provider)
    started, *middle, completed = await chat.ask()
    run = started.run_id
    assert middle == [
        ModelStarted(run, "local", "small"),
        AnswerDelta(run, " Hi"),
        AnswerDelta(run, "\n"),
        AnswerDelta(run, "you "),
    ]
    assert completed == RunCompleted(run, AssistantResponse(" Hi\nyou ", "answered"))
    assert chat.history == (Turn("Hello", " Hi\nyou "),)
    assert provider.active == 0


async def test_matched_phrase_makes_no_model_call_even_if_the_skill_fails() -> None:
    provider = ScriptedProvider(STARTED, TextDelta("no"), STOP)
    # The date/time skill is not registered here.
    assert failure(await Chat(provider).ask("What time is it?")) == "internal_error"
    assert provider.requests == []


async def test_failing_router_makes_no_model_call() -> None:
    class BrokenRouter:
        async def route(self, context: RunContext) -> RouteDecision:
            raise ValueError("defect")

    provider = ScriptedProvider(STARTED, TextDelta("no"), STOP)
    chat = Chat(provider)
    chat.engine = AgentEngine(
        BrokenRouter(), SkillRegistry(), chat.store, provider=provider, generation=POLICY
    )
    assert failure(await chat.ask()) == "internal_error"
    assert provider.requests == []


async def test_follow_up_sees_committed_turns_of_its_own_conversation_only() -> None:
    provider = ScriptedProvider(STARTED, TextDelta("ok"), STOP)
    chat = Chat(provider)
    await chat.ask("one")
    await chat.ask("other", chat.store.create())
    await chat.ask("two")
    assert [message.content for message in provider.requests[-1].messages] == [
        "Be brief.",
        "one",
        "ok",
        "two",
    ]


# Failure

CODES: list[tuple[InferenceErrorCode, FailureCode]] = [
    ("busy", "model_busy"),
    ("rate_limited", "model_busy"),
    ("timeout", "timeout"),
    ("unavailable", "model_unavailable"),
    ("authentication_failed", "model_unavailable"),
    ("model_not_found", "model_unavailable"),
    ("invalid_request", "model_failed"),
    ("invalid_response", "model_failed"),
    ("unsupported_response", "model_failed"),
    ("provider_error", "model_failed"),
]


@pytest.mark.parametrize(("code", "expected"), CODES)
async def test_provider_errors_fail_the_run(
    code: InferenceErrorCode, expected: FailureCode
) -> None:
    for script in ([InferenceError(code)], [STARTED, TextDelta("a"), InferenceError(code)]):
        chat = Chat(ScriptedProvider(*script))
        assert failure(await chat.ask()) == expected
        assert chat.history == ()


UNKNOWN_REASON = InferenceFinished("other")  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        pytest.param([STARTED, TextDelta("a"), InferenceFinished("length")], "answer_truncated"),
        pytest.param([STARTED, InferenceFinished("length")], "answer_truncated"),
        pytest.param([STARTED, STOP], "model_failed", id="no text"),
        pytest.param([STARTED, TextDelta(" \n"), STOP], "model_failed", id="only whitespace"),
        pytest.param([STARTED, TextDelta("a"), UNKNOWN_REASON], "model_failed", id="reason"),
        pytest.param([], "model_failed", id="nothing"),
        pytest.param([STARTED, TextDelta("a")], "model_failed", id="no end"),
        pytest.param([TextDelta("a"), STOP], "model_failed", id="no start"),
        pytest.param([STARTED, STARTED, TextDelta("a"), STOP], "model_failed", id="two starts"),
        pytest.param([STARTED, TextDelta("a"), STOP, STOP], "model_failed", id="two ends"),
        pytest.param([STARTED, TextDelta("a"), STOP, TextDelta("b")], "model_failed", id="late"),
        pytest.param([STARTED, TextDelta("a"), None, STOP], "model_failed", id="not an event"),
        pytest.param(
            [STARTED, TextDelta("a"), STOP, InferenceError("unavailable")],
            "model_unavailable",
            id="error after the end",
        ),
    ],
)
async def test_unusable_answers_are_not_committed(
    script: list[InferenceEvent], expected: FailureCode
) -> None:
    provider = ScriptedProvider(*script)
    chat = Chat(provider)
    assert failure(await chat.ask()) == expected
    assert chat.history == ()
    assert provider.active == 0


async def test_defect_is_an_internal_error() -> None:
    class Defective:
        async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
            yield STARTED
            raise LookupError("defect")

    chat = Chat(Defective())
    assert failure(await chat.ask()) == "internal_error"
    assert chat.history == ()


# Ownership, cleanup and cancellation


async def test_conversation_is_busy_during_an_answer_and_others_are_not() -> None:
    pause = Pause()
    chat = Chat(ScriptedProvider(STARTED, TextDelta("a"), pause, STOP))
    async with running(chat.ask(), pause.entered) as task:
        with pytest.raises(ConversationBusyError):
            await chat.ask()
        pause.entered.clear()
        async with running(chat.ask(id=chat.store.create()), pause.entered) as other:
            pause.open.set()
            assert isinstance((await task)[-1], RunCompleted)
            assert isinstance((await other)[-1], RunCompleted)


async def test_commit_waits_for_the_cleanup_of_the_provider() -> None:
    cleanup = Pause()

    class SlowCleanup:
        async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
            yield STARTED
            yield TextDelta("a")
            yield STOP
            cleanup.entered.set()
            await cleanup.open.wait()

    chat = Chat(SlowCleanup())
    async with running(chat.ask(), cleanup.entered) as task:
        with pytest.raises(ConversationBusyError):
            chat.store.claim(chat.id)
        cleanup.open.set()
        assert isinstance((await task)[-1], RunCompleted)
    assert chat.history == (Turn("Hello", "a"),)


@pytest.mark.parametrize("position", range(4))
async def test_cancellation_at_any_point_commits_nothing(position: int) -> None:
    pause = Pause()
    script: list[InferenceEvent | Pause] = [STARTED, TextDelta("a"), STOP]
    script.insert(position, pause)
    provider = ScriptedProvider(*script)
    chat = Chat(provider)
    async with running(chat.ask(), pause.entered) as task:
        task.cancel()
        await asyncio.wait([task], timeout=5)
        assert task.cancelled()
    assert chat.history == ()
    assert provider.active == 0


async def test_cancellation_inside_the_provider_fails_the_run() -> None:
    class Cancelled:
        async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
            yield STARTED
            raise asyncio.CancelledError

    chat = Chat(Cancelled())
    assert failure(await chat.ask()) == "model_failed"
    assert chat.history == ()


@pytest.mark.parametrize("last", [ModelStarted, AnswerDelta])
async def test_consumer_that_leaves_before_the_commit_closes_the_provider(last: type) -> None:
    provider = ScriptedProvider(STARTED, TextDelta("a"), STOP)
    chat = Chat(provider)
    request = RunRequest(chat.id, ClientId("test"), "Hello")
    async with chat.engine.open_run(request) as events:
        while not isinstance(await anext(events), last):
            pass
        assert provider.active == 1
    assert provider.active == 0
    assert chat.history == ()


async def test_completed_answer_stays_committed_if_its_last_event_is_not_delivered() -> None:
    chat = Chat(ScriptedProvider(STARTED, TextDelta("a"), STOP))
    request = RunRequest(chat.id, ClientId("test"), "Hello")
    with pytest.raises(OSError, match="connection lost"):
        async with chat.engine.open_run(request) as events:
            async for event in events:
                if isinstance(event, RunCompleted):
                    raise OSError("connection lost")
    assert chat.history == (Turn("Hello", "a"),)


# Records


def model_call(record: RunRecord) -> ModelCallRecord:
    assert record.model_call is not None
    return record.model_call


async def test_record_of_an_answer() -> None:
    reported = InferenceFinished(
        "stop", TokenUsage(input_tokens=30, output_tokens=9), InferenceTimings(total_seconds=1.5)
    )
    chat = Chat(ScriptedProvider(STARTED, TextDelta("a"), TextDelta("b"), reported))
    [started, *_] = await chat.ask()
    run = chat.run_record
    assert isinstance(started, RunStarted)
    assert (run.run_id, run.conversation_id, run.client_id) == (started.run_id, chat.id, "test")
    assert (run.outcome, run.failure, run.response) == ("completed", None, "answered")
    assert run.terminal_event_consumed
    assert run.started_at.tzinfo is UTC
    assert run.skill is None

    call = model_call(run)
    assert (call.provider, call.model, call.outcome) == ("local", "small", "completed")
    assert call.text_deltas == 2
    assert call.reported == reported
    assert call.verified_usage == reported.usage
    assert reported.usage.cached_input_tokens is None

    # Every part lies within the whole.
    assert run.route is not None
    assert 0 <= run.route.offset_seconds
    assert run.route.offset_seconds + run.route.seconds <= call.offset_seconds
    assert run.conversation_held_seconds is not None
    assert call.offset_seconds + call.seconds <= run.conversation_held_seconds <= run.seconds
    assert call.first_text_seconds is not None
    assert call.delivery_before_first_text_seconds is not None
    assert call.delivery_before_first_text_seconds <= call.first_text_seconds <= call.seconds
    assert call.delivery_before_first_text_seconds <= call.delivery_seconds <= call.seconds


async def test_record_counts_the_history_that_was_sent_and_left_out() -> None:
    chat = Chat(ScriptedProvider(STARTED, TextDelta("four"), STOP))
    for text in ("12345678", "12", "1234"):  # Turns of 12, 6 and 8 characters; 20 may be sent.
        await chat.ask(text)
    await chat.ask()
    call = model_call(chat.run_record)
    assert (call.history_turns, call.history_turns_sent) == (3, 2)
    assert call.history_characters_sent == 14


FINISHED = InferenceFinished("stop", TokenUsage(input_tokens=30, output_tokens=9))
TRUNCATED = InferenceFinished("length", TokenUsage(input_tokens=30, output_tokens=7))
ODD = InferenceFinished(cast(CompletionReason, "odd"), TokenUsage(output_tokens=7))


@pytest.mark.parametrize(
    ("script", "failure", "outcome", "reported", "verified"),
    [
        ([InferenceError("busy")], "model_busy", "busy", None, False),
        ([STARTED, InferenceError("timeout")], "timeout", "timeout", None, False),
        ([STARTED, TextDelta("a")], "model_failed", "invalid_response", None, False),
        # Complete streams without a usable answer: the service has done the work.
        ([STARTED, TextDelta("a"), TRUNCATED], "answer_truncated", "completed", TRUNCATED, True),
        ([STARTED, TextDelta(" "), FINISHED], "model_failed", "completed", FINISHED, True),
        # The report arrived, but what followed it proves the stream invalid.
        (
            [STARTED, FINISHED, TextDelta("a")],
            "model_failed",
            "invalid_response",
            FINISHED,
            False,
        ),
        # Not a reason that the contract knows, so the stream did not end as it requires.
        ([STARTED, TextDelta("a"), ODD], "model_failed", "invalid_response", ODD, False),
        (
            [STARTED, FINISHED, InferenceError("unavailable")],
            "model_unavailable",
            "unavailable",
            FINISHED,
            False,
        ),
    ],
)
async def test_records_of_failed_runs(
    script: list[InferenceEvent],
    failure: FailureCode,
    outcome: str,
    reported: InferenceFinished | None,
    verified: bool,
) -> None:
    chat = Chat(ScriptedProvider(*script))
    await chat.ask()
    run, call = chat.run_record, model_call(chat.run_record)
    assert (run.outcome, run.failure, run.response) == ("failed", failure, None)
    assert run.terminal_event_consumed
    assert (call.outcome, call.reported, call.report_verified) == (outcome, reported, verified)
    assert call.verified_usage == (reported.usage if reported and verified else None)
    # Refused by the provider before it began.
    assert (call.provider is None) is (script[0] is not STARTED)


async def test_defect_of_a_provider_is_recorded() -> None:
    class Defective:
        async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
            yield STARTED
            raise LookupError("defect")

    chat = Chat(Defective())
    await chat.ask()
    assert chat.run_record.failure == "internal_error"
    assert model_call(chat.run_record).outcome == "defect"


@pytest.mark.parametrize("reported", [None, FINISHED])
async def test_record_of_a_cancelled_run(reported: InferenceFinished | None) -> None:
    pause = Pause()
    # With a report, the run is cancelled while the provider still cleans up.
    script = [STARTED, TextDelta("a"), *([reported] if reported else [])]
    chat = Chat(ScriptedProvider(*script, pause))
    async with running(chat.ask(), pause.entered) as task:
        assert chat.records == []
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    run, call = chat.run_record, model_call(chat.run_record)
    assert (run.outcome, run.failure, run.response) == ("cancelled", None, None)
    assert not run.terminal_event_consumed
    assert (call.outcome, call.reported) == ("cancelled", reported)
    assert not call.report_verified
    assert call.verified_usage is None


async def test_time_of_a_slow_client_is_recorded_when_another_task_closes_the_run() -> None:
    chat = Chat(ScriptedProvider(STARTED, TextDelta("a"), STOP))
    request = RunRequest(chat.id, ClientId("test"), "Hello")

    async with chat.engine.open_run(request) as events:

        async def read_until_text() -> None:
            async for event in events:
                if isinstance(event, AnswerDelta):
                    return
                await asyncio.sleep(0.02)

        await asyncio.create_task(read_until_text())
        await asyncio.sleep(0.02)
    call = model_call(chat.run_record)
    assert call.outcome == "cancelled"
    assert call.delivery_before_first_text_seconds is not None
    assert call.delivery_before_first_text_seconds >= 0.015
    assert call.delivery_seconds >= 0.03


async def test_completed_run_whose_last_event_is_not_consumed() -> None:
    chat = Chat(ScriptedProvider(STARTED, TextDelta("a"), STOP))
    request = RunRequest(chat.id, ClientId("test"), "Hello")
    async with chat.engine.open_run(request) as events:
        while not isinstance(await anext(events), RunCompleted):
            pass
    assert chat.run_record.outcome == "completed"
    assert not chat.run_record.terminal_event_consumed
    assert model_call(chat.run_record).outcome == "completed"


async def test_run_whose_events_are_never_read_is_recorded() -> None:
    chat = Chat(ScriptedProvider())
    async with chat.engine.open_run(RunRequest(chat.id, ClientId("test"), "Hello")):
        pass
    run = chat.run_record
    assert run.outcome == "cancelled"
    assert (run.route, run.skill, run.model_call) == (None, None, None)


async def test_overlapping_runs_have_separate_records() -> None:
    pause = Pause()

    class Mixed:
        async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
            text = request.messages[-1].content
            yield STARTED
            for _ in range(len(text)):
                yield TextDelta("a")
            if text == "slow":
                pause.entered.set()
                await pause.open.wait()
            yield InferenceFinished("stop", TokenUsage(output_tokens=len(text)))

    chat = Chat(Mixed())
    async with running(chat.ask("slow"), pause.entered) as task:
        other = chat.store.create()
        await chat.ask("fast one", id=other)
        pause.open.set()
        await task
    fast, slow = chat.records
    assert isinstance(fast, RunRecord)
    assert isinstance(slow, RunRecord)
    assert (fast.conversation_id, slow.conversation_id) == (other, chat.id)
    assert fast.run_id != slow.run_id
    assert (model_call(fast).text_deltas, model_call(slow).text_deltas) == (8, 4)
    # The times show that one ran within the other.
    assert slow.started_at <= fast.started_at
    assert fast.seconds < slow.seconds


@pytest.mark.parametrize("cancelled", [False, True])
async def test_failing_observer_changes_nothing(
    cancelled: bool, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(record: RequestRecord) -> None:
        raise OSError("disk full")

    pause = Pause()
    chat = Chat(ScriptedProvider(STARTED, TextDelta("a"), pause, STOP), observer=fail)
    async with running(chat.ask(), pause.entered) as task:
        if cancelled:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            pause.open.set()
            assert isinstance((await task)[-1], RunCompleted)
    assert chat.history == (() if cancelled else (Turn("Hello", "a"),))
    with pytest.raises(ConversationNotFoundError):
        await chat.ask(id=ConversationId("unknown"))
    assert caplog.text.count("Observing a request failed") == 2


async def test_no_record_holds_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    script = [STARTED, TextDelta(SECRET), FINISHED]
    chat = Chat(ScriptedProvider(*script), GenerationPolicy(SECRET, 7, 1000))
    await chat.ask(SECRET)
    await chat.ask(SECRET)
    with pytest.raises(ConversationNotFoundError):
        await chat.ask(SECRET, id=ConversationId(SECRET))
    assert len(chat.records) == 3
    for record in chat.records:
        log_record(record)
        assert SECRET not in f"{record!r}"
    assert SECRET not in caplog.text
