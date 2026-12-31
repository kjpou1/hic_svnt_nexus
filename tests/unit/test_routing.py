"""Chains of routers, and what the engine does with their outcomes. No model is involved."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import pytest
from fixtures.inference import ScriptedProvider

from hic_svnt_nexus.harness.context import (
    LOCAL_USER,
    ClientId,
    ConversationId,
    RunContext,
    RunId,
    RunRequest,
    Turn,
)
from hic_svnt_nexus.harness.engine import UNSUPPORTED_TEXT, AgentEngine
from hic_svnt_nexus.harness.events import (
    AssistantResponse,
    RunCompleted,
    RunEvent,
    RunFailed,
    SkillStarted,
)
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.inference import InferenceFinished, InferenceStarted, TextDelta
from hic_svnt_nexus.harness.records import RequestRecord, RunRecord
from hic_svnt_nexus.harness.router import (
    ChainStep,
    CompositeRouter,
    Inconclusive,
    PhraseRouter,
    RouteDecision,
    RouteOutcome,
    RouteStep,
    Unrouted,
)
from hic_svnt_nexus.harness.skill import SkillCall, SkillResult
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.registry import SkillRegistry

CALL = SkillCall("lamp", {"on": True}, "it")
INCONCLUSIVE: tuple[Inconclusive, ...] = ("uncertain", "ambiguous", "failed")


class Scripted:
    """Always decides the same, and keeps what it was asked."""

    def __init__(self, result: SkillCall | Unrouted) -> None:
        self.result: SkillCall | Unrouted = result
        self.texts: list[str] = []

    async def route(self, context: RunContext) -> RouteDecision:
        self.texts.append(context.text)
        return RouteDecision(self.result)


class Running:
    """Runs a function before it finds nothing."""

    def __init__(self, behavior: Callable[[RunContext], Awaitable[object]]) -> None:
        self._behavior = behavior

    async def route(self, context: RunContext) -> RouteDecision:
        await self._behavior(context)
        return RouteDecision("no_match")


def context(text: str = "hello") -> RunContext:
    return RunContext(RunId("r"), ConversationId("c"), ClientId("test"), LOCAL_USER, text, ())


def summary(decision: RouteDecision) -> list[tuple[str, RouteOutcome, ChainStep]]:
    return [(attempt.router, attempt.outcome, attempt.then) for attempt in decision.attempts]


# The chain


async def test_first_call_ends_the_chain() -> None:
    last = Scripted("no_match")
    chain = CompositeRouter(
        [
            RouteStep("a", Scripted("no_match")),
            RouteStep("b", Scripted(CALL)),
            RouteStep("c", last),
        ]
    )
    decision = await chain.route(context())
    assert decision.result is CALL
    assert summary(decision) == [
        ("a", "no_match", "continued_no_match"),
        ("b", "selected", "stopped_selected"),
    ]
    assert last.texts == []


async def test_unsupported_ends_the_chain_whatever_the_step_passes_on() -> None:
    last = Scripted(CALL)
    first = RouteStep("a", Scripted("unsupported"), frozenset(INCONCLUSIVE))
    decision = await CompositeRouter([first, RouteStep("b", last)]).route(context())
    assert decision.result == "unsupported"
    assert summary(decision) == [("a", "unsupported", "stopped_unsupported")]
    assert last.texts == []


@pytest.mark.parametrize("outcome", INCONCLUSIVE)
async def test_other_outcomes_stop_unless_the_step_passes_them_on(outcome: Inconclusive) -> None:
    last = Scripted(CALL)
    others = frozenset(INCONCLUSIVE) - {outcome}
    chain = CompositeRouter([RouteStep("a", Scripted(outcome), others), RouteStep("b", last)])
    decision = await chain.route(context())
    assert decision.result == outcome
    assert summary(decision) == [("a", outcome, "stopped_by_policy")]
    assert last.texts == []

    passing = RouteStep("a", Scripted(outcome), frozenset({outcome}))
    decision = await CompositeRouter([passing, RouteStep("b", last)]).route(context())
    assert decision.result is CALL
    assert summary(decision) == [
        ("a", outcome, "continued_by_policy"),
        ("b", "selected", "stopped_selected"),
    ]


@pytest.mark.parametrize(
    ("outcomes", "result"),
    [
        (["no_match", "no_match"], "no_match"),
        (["uncertain", "no_match"], "uncertain"),
        (["no_match", "ambiguous"], "ambiguous"),
        (["uncertain", "failed", "no_match"], "failed"),
    ],
)
async def test_end_of_the_chain_keeps_the_last_outcome_that_says_more(
    outcomes: list[Unrouted], result: Unrouted
) -> None:
    everything = frozenset(INCONCLUSIVE)
    chain = CompositeRouter(
        RouteStep(str(number), Scripted(outcome), everything)
        for number, outcome in enumerate(outcomes)
    )
    decision = await chain.route(context())
    assert decision.result == result
    assert [attempt.outcome for attempt in decision.attempts] == outcomes
    assert decision.attempts[-1].then == "chain_ended"
    assert all(attempt.then.startswith("continued") for attempt in decision.attempts[:-1])


async def test_each_router_is_measured() -> None:
    chain = CompositeRouter(
        [
            RouteStep("slow", Running(lambda _: asyncio.sleep(0.03))),
            RouteStep("fast", Scripted("no_match")),
        ]
    )
    slow, fast = (await chain.route(context())).attempts
    assert slow.seconds >= 0.02 > fast.seconds >= 0


async def test_chain_can_be_used_like_any_other_router() -> None:
    inner = CompositeRouter([RouteStep("a", Scripted("uncertain"))])
    outer = CompositeRouter(
        [RouteStep("inner", inner, frozenset({"uncertain"})), RouteStep("b", Scripted(CALL))]
    )
    decision = await outer.route(context())
    assert decision.result is CALL
    assert [attempt.router for attempt in decision.attempts] == ["inner", "b"]


async def test_defect_is_not_taken_for_a_failure() -> None:
    async def defect(_: RunContext) -> None:
        raise ValueError("defect")

    last = Scripted(CALL)
    chain = CompositeRouter(
        [RouteStep("a", Running(defect), frozenset(INCONCLUSIVE)), RouteStep("b", last)]
    )
    with pytest.raises(ValueError, match="defect"):
        await chain.route(context())
    assert last.texts == []


async def test_runs_at_the_same_time_do_not_mix() -> None:
    gate = asyncio.Event()

    async def wait_if_first(context: RunContext) -> None:
        if context.text == "first":
            await gate.wait()

    last = Scripted(CALL)
    chain = CompositeRouter([RouteStep("a", Running(wait_if_first)), RouteStep("b", last)])
    first = asyncio.create_task(chain.route(context("first")))
    second = await chain.route(context("second"))
    assert last.texts == ["second"]
    gate.set()
    assert summary(await first) == summary(second)
    assert last.texts == ["second", "first"]


@pytest.mark.parametrize("names", [[], ["a", "b", "a"]])
def test_chain_needs_routers_with_different_names(names: list[str]) -> None:
    with pytest.raises(ValueError, match="at least one router"):
        CompositeRouter(RouteStep(name, Scripted("no_match")) for name in names)


@pytest.mark.parametrize("text", ["What time is it?", "Che giorno è oggi?", "Tell me a joke"])
async def test_phrases_decide_the_same_in_a_chain(text: str) -> None:
    phrases = PhraseRouter(PHRASES)
    chain = CompositeRouter([RouteStep("phrases", phrases)])
    assert (await chain.route(context(text))).result == (await phrases.route(context(text))).result


# The engine


class Lamp:
    name = "lamp"
    description = "Test skill."

    def __init__(self) -> None:
        self.arguments: list[Mapping[str, object]] = []

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        self.arguments.append(arguments)
        return SkillResult("on")


class Harness:
    def __init__(self, *steps: RouteStep, model: bool = True, step_timeout: float = 5.0) -> None:
        self.lamp = Lamp()
        self.store = InMemoryConversationStore()
        self.conversation = self.store.create()
        self.records: list[RequestRecord] = []
        self.provider = ScriptedProvider(
            InferenceStarted("local", "small"), TextDelta("Hi!"), InferenceFinished("stop")
        )
        self.engine = AgentEngine(
            CompositeRouter(steps),
            SkillRegistry([self.lamp]),
            self.store,
            step_timeout=step_timeout,
            provider=self.provider if model else None,
            generation=GenerationPolicy("Be brief."),
            observer=self.records.append,
        )

    async def ask(self) -> RunEvent:
        """Return the last event."""
        request = RunRequest(self.conversation, ClientId("test"), "hello")
        async with self.engine.open_run(request) as events:
            return [event async for event in events][-1]

    @property
    def record(self) -> RunRecord:
        [record] = self.records
        assert isinstance(record, RunRecord)
        return record

    def history(self) -> tuple[Turn, ...]:
        """Also proves that the conversation is free."""
        lease = self.store.claim(self.conversation)
        lease.release()
        return lease.history


async def test_chosen_skill_is_executed_with_its_arguments() -> None:
    harness = Harness(RouteStep("a", Scripted("no_match")), RouteStep("b", Scripted(CALL)))
    completed = await harness.ask()
    assert isinstance(completed, RunCompleted)
    assert completed.response == AssistantResponse("on", "answered", "lamp")
    assert harness.lamp.arguments == [{"on": True}]
    assert harness.provider.requests == []
    assert harness.record.route_outcome == "selected"
    assert [attempt.router for attempt in harness.record.route_attempts] == ["a", "b"]


@pytest.mark.parametrize("outcome", ["no_match", "uncertain", "ambiguous"])
async def test_conversation_answers_without_executing_and_the_outcome_is_kept(
    outcome: Unrouted,
) -> None:
    harness = Harness(RouteStep("a", Scripted(outcome)))
    completed = await harness.ask()
    assert isinstance(completed, RunCompleted)
    assert completed.response == AssistantResponse("Hi!", "answered")
    # The skill is registered, but only a router can choose it.
    assert harness.lamp.arguments == []
    assert harness.record.skill is None
    assert harness.record.model_call is not None
    assert harness.record.route_outcome == outcome
    assert [attempt.outcome for attempt in harness.record.route_attempts] == [outcome]


@pytest.mark.parametrize("outcome", ["no_match", "unsupported", "uncertain", "ambiguous"])
async def test_same_reply_without_a_model_but_different_records(outcome: Unrouted) -> None:
    harness = Harness(RouteStep("a", Scripted(outcome)), model=False)
    completed = await harness.ask()
    assert isinstance(completed, RunCompleted)
    assert completed.response == AssistantResponse(UNSUPPORTED_TEXT, "unsupported")
    assert harness.record.route_outcome == outcome


async def test_unsupported_request_is_not_given_to_the_model() -> None:
    harness = Harness(RouteStep("a", Scripted("unsupported")))
    completed = await harness.ask()
    assert isinstance(completed, RunCompleted)
    assert completed.response == AssistantResponse(UNSUPPORTED_TEXT, "unsupported")
    assert harness.provider.requests == []
    assert harness.history() == (Turn("hello", UNSUPPORTED_TEXT, "unsupported"),)


@pytest.mark.parametrize("model", [True, False])
async def test_failed_routing_fails_the_run(model: bool) -> None:
    harness = Harness(RouteStep("a", Scripted("failed")), model=model)
    failed = await harness.ask()
    assert isinstance(failed, RunFailed)
    assert failed.code == "routing_failed"
    assert harness.provider.requests == []
    assert harness.lamp.arguments == []
    assert harness.history() == ()
    assert (harness.record.outcome, harness.record.route_outcome) == ("failed", "failed")


async def test_time_limit_covers_the_whole_chain() -> None:
    def wait(_: RunContext) -> Awaitable[object]:
        return asyncio.sleep(0.03)

    steps = [RouteStep(str(number), Running(wait)) for number in range(20)]
    harness = Harness(*steps, step_timeout=0.1)
    failed = await harness.ask()
    assert isinstance(failed, RunFailed)
    assert failed.code == "timeout"
    assert harness.history() == ()
    # There was no decision, so nothing is claimed about one.
    assert harness.record.route is not None
    assert (harness.record.route_outcome, harness.record.route_attempts) == (None, ())


async def test_cancelled_run_asks_no_further_router() -> None:
    entered = asyncio.Event()

    async def wait(_: RunContext) -> None:
        entered.set()
        await asyncio.Event().wait()

    last = Scripted(CALL)
    harness = Harness(RouteStep("a", Running(wait), frozenset(INCONCLUSIVE)), RouteStep("b", last))
    run = asyncio.create_task(harness.ask())
    await entered.wait()
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    assert last.texts == []
    assert harness.lamp.arguments == []
    assert harness.history() == ()
    assert harness.record.outcome == "cancelled"


async def test_router_that_breaks_the_contract_fails_only_its_run() -> None:
    class Outdated:
        async def route(self, context: RunContext) -> RouteDecision:
            odd: Any = CALL
            return odd

    records: list[RequestRecord] = []
    store = InMemoryConversationStore()
    engine = AgentEngine(Outdated(), SkillRegistry(), store, observer=records.append)
    async with engine.open_run(RunRequest(store.create(), ClientId("test"), "hello")) as events:
        failed = [event async for event in events][-1]
    assert isinstance(failed, RunFailed)
    assert failed.code == "internal_error"
    [record] = records
    assert isinstance(record, RunRecord)
    assert record.route_outcome is None


async def test_events_do_not_reveal_how_the_skill_was_found() -> None:
    harness = Harness(RouteStep("a", Scripted("no_match")), RouteStep("b", Scripted(CALL)))
    request = RunRequest(harness.conversation, ClientId("test"), "hello")
    async with harness.engine.open_run(request) as events:
        seen = [event async for event in events]
    assert [event.type for event in seen] == [
        "run_started",
        "skill_started",
        "skill_finished",
        "run_completed",
    ]
    assert seen[1] == SkillStarted(seen[0].run_id, "lamp", language="it")
