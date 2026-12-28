"""Model input, and the engine's use of a provider."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing

import pytest
from fixtures.inference import Pause, ScriptedProvider
from fixtures.tasks import running

from hic_svnt_nexus.harness.context import (
    LOCAL_USER,
    ClientId,
    ConversationBusyError,
    ConversationId,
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
from hic_svnt_nexus.harness.router import PhraseRouter
from hic_svnt_nexus.harness.skill import SkillCall
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.registry import SkillRegistry

STARTED = InferenceStarted("local", "small")
STOP = InferenceFinished("stop")
POLICY = GenerationPolicy("Be brief.", max_output_tokens=7, max_history_characters=20)
SECRET = "private words"


class Chat:
    """An engine with one conversation."""

    def __init__(
        self, provider: InferenceProvider, policy: GenerationPolicy = POLICY, max_turns: int = 50
    ) -> None:
        self.store = InMemoryConversationStore(max_turns=max_turns)
        self.engine = AgentEngine(
            PhraseRouter(PHRASES),
            SkillRegistry(),
            self.store,
            provider=provider,
            generation=policy,
        )
        self.id = self.store.create()

    async def ask(self, text: str = "Hello", id: ConversationId | None = None) -> list[RunEvent]:
        request = RunRequest(id or self.id, ClientId("test"), text)
        async with self.engine.open_run(request) as events:
            return [event async for event in events]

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
        async def route(self, context: RunContext) -> SkillCall | None:
            raise ValueError("defect")

    provider = ScriptedProvider(STARTED, TextDelta("no"), STOP)
    chat = Chat(provider)
    chat.engine = AgentEngine(BrokenRouter(), SkillRegistry(), chat.store, provider=provider)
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
        other = asyncio.create_task(chat.ask(id=chat.store.create()))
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


# Measurements


def model_calls(caplog: pytest.LogCaptureFixture) -> list[dict[str, str]]:
    lines = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("Model call")
    ]
    return [dict(item.split("=") for item in line.split(": ")[1].split()) for line in lines]


async def test_measurements_separate_deltas_from_tokens_and_hold_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    finished = InferenceFinished(
        "stop", TokenUsage(input_tokens=30, output_tokens=9), InferenceTimings(total_seconds=1.5)
    )
    chat = Chat(ScriptedProvider(STARTED, TextDelta(SECRET), TextDelta("!"), finished))
    await chat.ask(SECRET)
    [call] = model_calls(caplog)
    assert float(call.pop("first_text_s")) <= float(call.pop("elapsed_s"))
    assert float(call.pop("delivery_s")) >= 0
    assert call == {
        "provider": "local",
        "model": "small",
        "result": "stop",
        "text_deltas": "2",
        "output_tokens": "9",
        "input_tokens": "30",
        "cached_input_tokens": "unknown",
        "service_total_s": "1.500",
        "service_load_s": "unknown",
        "service_prompt_s": "unknown",
        "service_generation_s": "unknown",
    }
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    ("script", "result"),
    [
        ([InferenceError("busy")], "busy"),
        ([STARTED, TextDelta("a"), InferenceFinished("length")], "length"),
        ([STARTED, TextDelta("a")], "invalid_response"),
        ([STARTED, STOP], "stop"),
    ],
)
async def test_failed_calls_are_measured_too(
    caplog: pytest.LogCaptureFixture, script: list[InferenceEvent], result: str
) -> None:
    caplog.set_level(logging.INFO)
    await Chat(ScriptedProvider(*script)).ask()
    [call] = model_calls(caplog)
    assert call["result"] == result


async def test_cancelled_call_is_measured_with_the_time_of_a_slow_client(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    chat = Chat(ScriptedProvider(STARTED, TextDelta("a"), STOP))
    request = RunRequest(chat.id, ClientId("test"), "Hello")
    async with chat.engine.open_run(request) as events, aclosing(events):
        while not isinstance(await anext(events), AnswerDelta):
            pass
        await asyncio.sleep(0.02)
    [call] = model_calls(caplog)
    assert call["result"] == "cancelled"
    assert float(call["delivery_s"]) >= 0.015
