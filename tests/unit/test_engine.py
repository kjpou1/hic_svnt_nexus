import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest
from fixtures.satellite import eventually

from hic_svnt_nexus.harness.context import (
    ClientId,
    ConversationBusyError,
    ConversationId,
    ConversationNotFoundError,
    InvalidRequestError,
    RequestError,
    RunContext,
    RunRequest,
    Turn,
)
from hic_svnt_nexus.harness.engine import UNSUPPORTED_TEXT, AgentEngine
from hic_svnt_nexus.harness.events import (
    AssistantResponse,
    RunCompleted,
    RunEvent,
    RunFailed,
    RunStarted,
    SkillFinished,
    SkillStarted,
)
from hic_svnt_nexus.harness.records import RefusedRequest, RequestRecord, RunRecord
from hic_svnt_nexus.harness.router import PhraseRouter, PhraseRule, RouteDecision, Router
from hic_svnt_nexus.harness.skill import SkillCall, SkillResult
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.skills.registry import SkillRegistry

type Behavior = Callable[[RunContext], Awaitable[str]]


@dataclass
class FakeSkill:
    behavior: Behavior
    name: str = "fake"
    description: str = "Test skill."
    contexts: list[RunContext] = field(default_factory=list[RunContext])

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        self.contexts.append(context)
        return SkillResult(await self.behavior(context))


class FakeRouter:
    """Sends everything to one skill, except the text "unsupported"."""

    def __init__(self, skill: str = "fake") -> None:
        self._skill = skill

    async def route(self, context: RunContext) -> RouteDecision:
        no_skill = context.text == "unsupported"
        return RouteDecision("no_match" if no_skill else SkillCall(self._skill))


class RouterRunning:
    """Runs a behavior before choosing the fake skill."""

    def __init__(self, behavior: Behavior) -> None:
        self._behavior = behavior

    async def route(self, context: RunContext) -> RouteDecision:
        await self._behavior(context)
        return RouteDecision(SkillCall("fake"))


class BrokenRouter:
    async def route(self, context: RunContext) -> RouteDecision:
        raise RuntimeError("secret detail")


class Gate:
    """A skill behavior that signals when it starts and waits to be released."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.open = asyncio.Event()
        self.cancelled = False

    async def __call__(self, context: RunContext) -> str:
        self.entered.set()
        try:
            await self.open.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return f"reply to {context.text}"


async def echo(context: RunContext) -> str:
    return f"reply to {context.text}"


class Harness:
    def __init__(
        self, behavior: Behavior = echo, router: Router | None = None, **limits: float
    ) -> None:
        self.skill = FakeSkill(behavior)
        self.store = InMemoryConversationStore()
        self.records: list[RequestRecord] = []
        self.engine = AgentEngine(
            router or FakeRouter(),
            SkillRegistry([self.skill]),
            self.store,
            step_timeout=limits.get("step_timeout", 5.0),
            max_text_length=int(limits.get("max_text_length", 100)),
            observer=self.records.append,
        )

    def history(self, conversation: ConversationId) -> tuple[Turn, ...]:
        """Read the history; also proves that the conversation is free."""
        lease = self.store.claim(conversation)
        lease.release()
        return lease.history

    async def run(self, conversation: ConversationId, text: str) -> list[RunEvent]:
        return await collect(self.engine, conversation, text)


def request(conversation: ConversationId, text: str = "hello") -> RunRequest:
    return RunRequest(conversation, ClientId("test"), text)


async def collect(engine: AgentEngine, conversation: ConversationId, text: str) -> list[RunEvent]:
    async with engine.open_run(request(conversation, text)) as events:
        return [event async for event in events]


async def test_supported_request_emits_ordered_events_and_saves_the_turn() -> None:
    harness = Harness()
    conversation = harness.store.create()
    events = await harness.run(conversation, "  hello ")

    started, skill_started, skill_finished, completed = events
    assert isinstance(started, RunStarted)
    assert started.conversation_id == conversation
    assert skill_started == SkillStarted(started.run_id, "fake")
    assert isinstance(skill_finished, SkillFinished)
    assert skill_finished.seconds >= 0
    assert completed == RunCompleted(
        started.run_id, AssistantResponse("reply to hello", "answered", "fake")
    )
    assert {event.run_id for event in events} == {started.run_id}
    assert harness.history(conversation) == (Turn("hello", "reply to hello"),)


async def test_unsupported_request_completes_with_an_honest_reply() -> None:
    harness = Harness()
    conversation = harness.store.create()
    started, completed = await harness.run(conversation, "unsupported")
    assert completed == RunCompleted(
        started.run_id, AssistantResponse(UNSUPPORTED_TEXT, "unsupported")
    )
    assert not harness.skill.contexts
    assert harness.history(conversation) == (Turn("unsupported", UNSUPPORTED_TEXT, "unsupported"),)


async def test_later_run_sees_earlier_turns_of_its_own_conversation_only() -> None:
    harness = Harness()
    first, second = harness.store.create(), harness.store.create()
    await harness.run(first, "one")
    await harness.run(second, "other")
    await harness.run(first, "two")
    assert [context.history for context in harness.skill.contexts] == [
        (),
        (),
        (Turn("one", "reply to one"),),
    ]


@pytest.mark.parametrize("text", ["", " \n", "x" * 101])
async def test_invalid_message_is_refused_without_claiming(text: str) -> None:
    harness = Harness()
    conversation = harness.store.create()
    with pytest.raises(InvalidRequestError):
        await harness.run(conversation, text)
    assert harness.history(conversation) == ()


async def test_unknown_conversation_is_refused() -> None:
    with pytest.raises(ConversationNotFoundError):
        await Harness().run(ConversationId("absent"), "hello")


async def test_busy_conversation_is_refused_before_any_event_is_consumed() -> None:
    harness = Harness()
    conversation = harness.store.create()
    async with harness.engine.open_run(request(conversation)) as events:
        with pytest.raises(ConversationBusyError):
            async with harness.engine.open_run(request(conversation)):
                pytest.fail("a second run started")
        # The refused request must not have released the first run's claim.
        with pytest.raises(ConversationBusyError):
            harness.store.claim(conversation)
        assert isinstance([event async for event in events][-1], RunCompleted)


async def test_conversations_run_concurrently_without_mixing() -> None:
    gate = Gate()
    harness = Harness(gate)
    conversations = {f"message {n}": harness.store.create() for n in range(5)}
    async with asyncio.TaskGroup() as group:
        tasks = {
            text: group.create_task(harness.run(conversation, text))
            for text, conversation in conversations.items()
        }
        await eventually(lambda: len(harness.skill.contexts) == len(conversations))
        gate.open.set()

    run_ids: set[str] = set()
    for text, task in tasks.items():
        events = task.result()
        run_ids.update(event.run_id for event in events)
        completed = events[-1]
        assert isinstance(completed, RunCompleted)
        assert completed.response.text == f"reply to {text}"
        assert harness.history(conversations[text]) == (Turn(text, f"reply to {text}"),)
    assert len(run_ids) == len(conversations)


async def test_claim_is_released_when_events_are_never_consumed() -> None:
    harness = Harness()
    conversation = harness.store.create()
    async with harness.engine.open_run(request(conversation)):
        pass
    assert harness.history(conversation) == ()
    assert not harness.skill.contexts


async def test_claim_is_released_when_the_consumer_fails() -> None:
    harness = Harness()
    conversation = harness.store.create()
    with pytest.raises(OSError, match="connection lost"):
        async with harness.engine.open_run(request(conversation)) as events:
            await anext(events)
            raise OSError("connection lost")
    assert harness.history(conversation) == ()


async def test_cancellation_during_a_skill_saves_nothing_and_releases() -> None:
    gate = Gate()
    harness = Harness(gate)
    conversation = harness.store.create()
    task = asyncio.create_task(harness.run(conversation, "hello"))
    await gate.entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gate.cancelled
    assert harness.history(conversation) == ()

    gate.open.set()
    assert isinstance((await harness.run(conversation, "again"))[-1], RunCompleted)


def harness_with(step: str, behavior: Behavior, step_timeout: float = 5.0) -> Harness:
    """Run ``behavior`` either while routing or as the skill."""
    if step == "router":
        return Harness(router=RouterRunning(behavior), step_timeout=step_timeout)
    return Harness(behavior, step_timeout=step_timeout)


async def cancel_internally(context: RunContext) -> str:
    """Await an operation that something other than the run's consumer cancels."""
    operation = asyncio.create_task(asyncio.Event().wait())
    asyncio.get_running_loop().call_soon(operation.cancel)
    await operation
    return "unreachable"


@pytest.mark.parametrize("step", ["router", "skill"])
async def test_cancelling_the_consuming_task_propagates(step: str) -> None:
    gate = Gate()
    harness = harness_with(step, gate)
    conversation = harness.store.create()
    received: list[RunEvent] = []

    async def consume() -> None:
        async with harness.engine.open_run(request(conversation)) as events:
            async for event in events:
                received.append(event)

    task = asyncio.create_task(consume())
    await gate.entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()
    assert gate.cancelled
    assert not any(isinstance(event, RunCompleted | RunFailed) for event in received)
    assert harness.history(conversation) == ()


@pytest.mark.parametrize(
    ("step", "code", "types"),
    [
        ("router", "internal_error", ["run_started", "run_failed"]),
        ("skill", "skill_failed", ["run_started", "skill_started", "run_failed"]),
    ],
)
async def test_operation_cancelled_inside_a_step_fails_the_run(
    step: str, code: str, types: list[str]
) -> None:
    harness = harness_with(step, cancel_internally)
    conversation = harness.store.create()
    events = await harness.run(conversation, "hello")
    assert [event.type for event in events] == types
    failed = events[-1]
    assert isinstance(failed, RunFailed)
    assert failed.code == code
    assert harness.history(conversation) == ()


async def test_cancelling_the_consumer_wins_over_an_internal_cancellation() -> None:
    entered = asyncio.Event()
    operation = asyncio.ensure_future(asyncio.Event().wait())

    async def wait_for_operation(context: RunContext) -> str:
        entered.set()
        await operation
        return "unreachable"

    harness = Harness(wait_for_operation)
    conversation = harness.store.create()
    task = asyncio.create_task(harness.run(conversation, "hello"))
    await entered.wait()
    operation.cancel()
    await asyncio.sleep(0)  # The operation has ended, but the run has not resumed yet.
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert harness.history(conversation) == ()


async def test_cancellation_racing_with_the_skill_result_saves_nothing() -> None:
    gate = Gate()
    harness = Harness(gate)
    conversation = harness.store.create()
    task = asyncio.create_task(harness.run(conversation, "hello"))
    await gate.entered.wait()
    gate.open.set()  # The result is available, but the run has not resumed yet.
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert harness.history(conversation) == ()


async def test_leaving_after_the_skill_but_before_completion_saves_nothing() -> None:
    harness = Harness()
    conversation = harness.store.create()
    async with harness.engine.open_run(request(conversation)) as events:
        async for event in events:
            if isinstance(event, SkillFinished):
                break
    assert harness.history(conversation) == ()


async def test_completion_cannot_be_interrupted_between_commit_and_terminal_event() -> None:
    harness = Harness()
    conversation = harness.store.create()
    received: list[RunEvent] = []

    async def consume() -> None:
        async with harness.engine.open_run(request(conversation)) as events:
            while not isinstance(await anext(events), SkillFinished):
                pass
            task = asyncio.current_task()
            assert task is not None
            task.cancel()  # Takes effect at the next await that suspends.
            received.append(await anext(events))
            await asyncio.sleep(0)
            pytest.fail("the cancellation was lost")

    with pytest.raises(asyncio.CancelledError):
        await asyncio.create_task(consume())
    assert [event.type for event in received] == ["run_completed"]
    assert harness.history(conversation) == (Turn("hello", "reply to hello"),)


async def test_leaving_at_the_terminal_event_keeps_the_completed_turn() -> None:
    harness = Harness()
    conversation = harness.store.create()
    with pytest.raises(OSError, match="connection lost"):
        async with harness.engine.open_run(request(conversation)) as events:
            async for event in events:
                if isinstance(event, RunCompleted):
                    # The client disconnects while this event is being sent.
                    raise OSError("connection lost")
    assert harness.history(conversation) == (Turn("hello", "reply to hello"),)


async def test_next_message_is_accepted_as_soon_as_the_terminal_event_arrives() -> None:
    harness = Harness()
    conversation = harness.store.create()
    async with harness.engine.open_run(request(conversation, "one")) as events:
        while not isinstance(await anext(events), RunCompleted):
            pass
        # The first run is still open, and must not release this claim.
        newer = harness.store.claim(conversation)
    with pytest.raises(ConversationBusyError):
        harness.store.claim(conversation)
    newer.release()


async def test_failing_skill_ends_the_run_without_leaking_details(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def fail(context: RunContext) -> str:
        raise TimeoutError("secret detail")  # Not the engine's own time limit.

    harness = Harness(fail)
    conversation = harness.store.create()
    events = await harness.run(conversation, "hello")
    assert [event.type for event in events] == ["run_started", "skill_started", "run_failed"]
    failed = events[-1]
    assert isinstance(failed, RunFailed)
    assert failed.code == "skill_failed"
    assert "secret detail" not in failed.message
    assert "secret detail" in caplog.text
    assert harness.history(conversation) == ()


@pytest.mark.parametrize("step", ["router", "skill"])
async def test_slow_step_times_out(step: str) -> None:
    gate = Gate()
    harness = harness_with(step, gate, step_timeout=0.01)
    conversation = harness.store.create()
    failed = (await harness.run(conversation, "hello"))[-1]
    assert isinstance(failed, RunFailed)
    assert failed.code == "timeout"
    assert gate.cancelled
    assert harness.history(conversation) == ()


async def test_skill_cannot_change_the_arguments_of_other_runs() -> None:
    seen: list[dict[str, Any]] = []
    both_entered = asyncio.Event()

    class MutatingSkill:
        name = "fake"
        description = "Test skill."

        async def execute(self, arguments: Mapping[str, Any], context: RunContext) -> SkillResult:
            assert isinstance(arguments, dict)
            arguments["rooms"].append(context.text)
            arguments["by"] = context.text
            seen.append(arguments)
            if len(seen) == 2:
                both_entered.set()
            await both_entered.wait()
            return SkillResult("done")

    store = InMemoryConversationStore()
    rule = PhraseRule(re.compile(".*"), SkillCall("fake", {"rooms": ["kitchen"]}))
    engine = AgentEngine(PhraseRouter([rule]), SkillRegistry([MutatingSkill()]), store)
    async with asyncio.timeout(1):
        await asyncio.gather(*(collect(engine, store.create(), text) for text in ("one", "two")))
    await collect(engine, store.create(), "three")

    assert seen == [{"rooms": ["kitchen", text], "by": text} for text in ("one", "two", "three")]
    assert rule.call.arguments == {"rooms": ["kitchen"]}


async def test_spoken_wording_is_passed_on_but_not_remembered() -> None:
    class SpeakingSkill:
        name = "fake"
        description = "Test skill."

        async def execute(self, arguments: Mapping[str, Any], context: RunContext) -> SkillResult:
            return SkillResult("14:35", "it", "le tre meno venticinque")

    store = InMemoryConversationStore()
    engine = AgentEngine(FakeRouter(), SkillRegistry([SpeakingSkill()]), store)
    conversation = store.create()
    completed = (await collect(engine, conversation, "hello"))[-1]
    assert isinstance(completed, RunCompleted)
    assert completed.response == AssistantResponse(
        "14:35", "answered", "fake", language="it", spoken_text="le tre meno venticinque"
    )
    lease = store.claim(conversation)
    assert lease.history == (Turn("hello", "14:35"),)


async def test_router_defects_are_internal_errors() -> None:
    store = InMemoryConversationStore()
    for router in (BrokenRouter(), FakeRouter(skill="missing")):
        engine = AgentEngine(router, SkillRegistry(), store)
        failed = (await collect(engine, store.create(), "hello"))[-1]
        assert isinstance(failed, RunFailed)
        assert failed.code == "internal_error"


async def test_failed_commit_is_not_reported_as_completed() -> None:
    harness = Harness()
    conversation = harness.store.create()

    class BrokenLease:
        history: tuple[Turn, ...] = ()
        released = False

        def commit(self, turn: Turn) -> None:
            raise RuntimeError("cannot save")

        def release(self) -> None:
            self.released = True

    lease = BrokenLease()

    class BrokenStore:
        def claim(self, conversation_id: ConversationId) -> BrokenLease:
            return lease

    engine = AgentEngine(FakeRouter(), SkillRegistry([harness.skill]), BrokenStore())
    failed = (await collect(engine, conversation, "hello"))[-1]
    assert isinstance(failed, RunFailed)
    assert failed.code == "internal_error"
    assert lease.released


# Records; those about model calls are in test_generation.py


async def test_records_of_refused_requests() -> None:
    harness = Harness(max_text_length=5)
    conversation = harness.store.create()
    for id, text in ((conversation, " "), (conversation, "too long"), ("unknown", "hello")):
        with pytest.raises(RequestError):
            await harness.run(ConversationId(id), text)
    async with harness.engine.open_run(request(conversation)):
        with pytest.raises(ConversationBusyError):
            await harness.run(conversation, "hello")
        refused = list(harness.records)
    assert all(isinstance(record, RefusedRequest) for record in refused)
    assert [record.reason for record in refused if isinstance(record, RefusedRequest)] == [
        "invalid_request",
        "invalid_request",
        "conversation_not_found",
        "conversation_busy",
    ]


async def test_refusal_error_from_the_consumer_is_not_a_refusal() -> None:
    harness = Harness()
    with pytest.raises(ConversationBusyError):
        async with harness.engine.open_run(request(harness.store.create())):
            raise ConversationBusyError("another request")
    [record] = harness.records
    assert isinstance(record, RunRecord)


async def test_records_of_skills() -> None:
    async def fail(context: RunContext) -> str:
        raise RuntimeError

    harness = Harness()
    events = await harness.run(harness.store.create(), "hello")
    await harness.run(harness.store.create(), "unsupported")
    failing = Harness(fail)
    await failing.run(failing.store.create(), "hello")
    done, unsupported, failed = [*harness.records, *failing.records]
    assert isinstance(done, RunRecord)
    assert isinstance(unsupported, RunRecord)
    assert isinstance(failed, RunRecord)

    [finished] = [event for event in events if isinstance(event, SkillFinished)]
    assert done.skill is not None
    assert (done.skill.name, done.skill.seconds) == ("fake", finished.seconds)
    assert (done.outcome, done.response, done.model_call) == ("completed", "answered", None)
    assert (unsupported.outcome, unsupported.response) == ("completed", "unsupported")
    assert unsupported.skill is None
    assert (failed.outcome, failed.failure) == ("failed", "skill_failed")
    assert failed.skill is not None


@pytest.mark.parametrize("part", ["engine.uuid4", "records.datetime"])
async def test_conversation_is_released_if_recording_cannot_begin(
    part: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness()
    conversation = harness.store.create()
    with monkeypatch.context() as patch:
        patch.setattr(f"hic_svnt_nexus.harness.{part}", None)
        with pytest.raises((TypeError, AttributeError)):
            await harness.run(conversation, "hello")
    assert harness.records == []
    assert harness.history(conversation) == ()
    assert isinstance((await harness.run(conversation, "hello"))[-1], RunCompleted)
