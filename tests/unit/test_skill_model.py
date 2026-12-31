"""How a skill asks the model, with a skill made for these tests."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace

import pytest
from fixtures.inference import Pause, ScriptedProvider
from fixtures.tasks import running

from hic_svnt_nexus.harness.context import ClientId, RunContext, RunRequest, Turn
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.events import (
    FailureCode,
    RunCompleted,
    RunEvent,
    RunFailed,
    RunFailure,
    RunStarted,
    SkillFinished,
    SkillStarted,
)
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceError,
    InferenceErrorCode,
    InferenceFinished,
    InferenceStarted,
    Message,
    TextDelta,
    TokenUsage,
)
from hic_svnt_nexus.harness.inspection import InspectedCall, InspectedDecision, RunInspector
from hic_svnt_nexus.harness.policies import LanguagePolicy
from hic_svnt_nexus.harness.prompts import PromptIdentity, SkillPrompt
from hic_svnt_nexus.harness.records import RequestRecord, RunRecord
from hic_svnt_nexus.harness.router import RouteDecision
from hic_svnt_nexus.harness.skill import SkillCall, SkillResult
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.skills.registry import SkillRegistry

STARTED, STOP = InferenceStarted("local", "small"), InferenceFinished("stop", TokenUsage(30, 9))
ANSWER = (STARTED, TextDelta("Buon"), TextDelta("giorno"), STOP)
IDENTITY = PromptIdentity.of("translation", "Translate.")
OPTIONS = GenerationOptions(50, temperature=0, seed=42)
PROMPT = SkillPrompt(IDENTITY, "Translate.", "<text>Good morning</text>", OPTIONS)

type Execute = Callable[[RunContext], Awaitable[str]]


async def ask(context: RunContext) -> str:
    if context.model is None:
        raise RunFailure("model_unavailable")
    return await context.model.generate(PROMPT)


class Assisted:
    name = "assisted"
    description = "Asks the model."

    def __init__(self, work: Execute) -> None:
        self._work = work

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        return SkillResult(await self._work(context), "it")


class AlwaysAssisted:
    def __init__(self) -> None:
        self.contexts: list[RunContext] = []

    async def route(self, context: RunContext) -> RouteDecision:
        self.contexts.append(context)
        return RouteDecision(SkillCall("assisted", language="en"))


class Nexus:
    def __init__(
        self,
        provider: ScriptedProvider | None,
        work: Execute = ask,
        step_timeout: float = 5,
        inspector: RunInspector | None = None,
    ) -> None:
        self.records: list[RequestRecord] = []
        self.router = AlwaysAssisted()
        self.store = InMemoryConversationStore()
        self.engine = AgentEngine(
            self.router,
            SkillRegistry([Assisted(work)]),
            self.store,
            step_timeout=step_timeout,
            provider=provider,
            generation=GenerationPolicy("You are Nexus."),
            observer=self.records.append,
            inspection=lambda: inspector,
            language_policies=lambda _: LanguagePolicy(),
        )
        self.id = self.store.create()

    async def ask(self) -> list[RunEvent]:
        async with self.engine.open_run(RunRequest(self.id, ClientId("test"), "Hello")) as events:
            return [event async for event in events]

    async def failure(self) -> FailureCode:
        terminal = (await self.ask())[-1]
        assert isinstance(terminal, RunFailed)
        assert self.history == ()
        return terminal.code

    @property
    def record(self) -> RunRecord:
        record = self.records[-1]
        assert isinstance(record, RunRecord)
        return record

    @property
    def history(self) -> tuple[Turn, ...]:
        lease = self.store.claim(self.id)
        lease.release()
        return lease.history


async def test_model_gets_what_the_skill_gives_and_nothing_else() -> None:
    provider = ScriptedProvider(*ANSWER)
    nexus = Nexus(provider)
    await nexus.ask()
    events = await nexus.ask()  # Now with a history.
    assert len(nexus.history) == 2
    request = provider.requests[-1]
    assert request.messages == (
        Message("system", "Translate."),
        Message("user", "<text>Good morning</text>"),
    )
    assert (request.options, request.answer_schema) == (OPTIONS, None)
    # Clients see a skill, and no pieces of text.
    assert [type(event) for event in events] == [
        RunStarted,
        SkillStarted,
        SkillFinished,
        RunCompleted,
    ]
    assert nexus.history[-1] == Turn("Hello", "Buongiorno")
    assert provider.active == 0


async def test_call_is_recorded_within_the_skill() -> None:
    nexus = Nexus(ScriptedProvider(*ANSWER))
    await nexus.ask()
    record = nexus.record
    assert record.skill is not None
    assert record.model_call is not None
    call, skill = record.model_call, record.skill
    assert (call.outcome, call.prompt, call.history_turns) == ("completed", IDENTITY, 0)
    assert call.verified_usage == TokenUsage(30, 9)
    assert skill.offset_seconds <= call.offset_seconds
    assert call.offset_seconds + call.seconds <= skill.offset_seconds + skill.seconds
    # The skill answered in another language than it was asked to.
    assert record.response_language == "it"


class Inspector:
    def __init__(self, *, broken: bool = False) -> None:
        self.calls: list[InspectedCall] = []
        self.broken = broken

    def add_call(self, call: InspectedCall) -> None:
        self.calls.append(call)
        if self.broken:
            raise RuntimeError

    def add_decision(self, decision: InspectedDecision) -> None:
        raise AssertionError("this router asks no model")


async def test_call_of_a_skill_is_inspected_like_any_other() -> None:
    inspector, seen = Inspector(), []

    async def work(context: RunContext) -> str:
        seen.append(context.inspector)
        return await ask(context)

    started = replace(STARTED, submitted=b"{the body}")
    nexus = Nexus(ScriptedProvider(started, *ANSWER[1:]), work, inspector=inspector)
    await nexus.ask()
    [call] = inspector.calls
    assert (call.submitted, call.answer) == (b"{the body}", "Buongiorno")
    assert call.record == nexus.record.model_call
    assert call.record.purpose == "skill"
    assert seen == [None]  # A skill cannot see that somebody looks.


async def test_failing_inspector_changes_nothing() -> None:
    nexus = Nexus(ScriptedProvider(*ANSWER), inspector=Inspector(broken=True))
    assert isinstance((await nexus.ask())[-1], RunCompleted)
    assert len(nexus.history) == 1


async def test_router_never_gets_the_model() -> None:
    nexus = Nexus(ScriptedProvider(*ANSWER))
    await nexus.ask()
    assert [context.model for context in nexus.router.contexts] == [None]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        ("busy", "model_busy"),
        ("unavailable", "model_unavailable"),
        ("timeout", "timeout"),
        ("provider_error", "model_failed"),
    ],
)
async def test_reason_of_a_failure_is_kept(error: InferenceErrorCode, code: FailureCode) -> None:
    nexus = Nexus(ScriptedProvider(STARTED, InferenceError(error)))
    assert await nexus.failure() == code
    assert nexus.record.model_call is not None
    assert nexus.record.model_call.outcome == error


@pytest.mark.parametrize(
    ("script", "code"),
    [
        ((STARTED, TextDelta("Buon"), InferenceFinished("length")), "answer_truncated"),
        ((STARTED, TextDelta(" "), STOP), "model_failed"),
        ((STARTED, TextDelta("Buon")), "model_failed"),
    ],
)
async def test_unusable_answers_never_reach_the_skill(
    script: tuple[InferenceStarted | TextDelta | InferenceFinished, ...], code: FailureCode
) -> None:
    answers: list[str] = []

    async def work(context: RunContext) -> str:
        answers.append(await ask(context))
        return answers[0]

    assert await Nexus(ScriptedProvider(*script), work).failure() == code
    assert answers == []


async def test_without_inference_there_is_no_model() -> None:
    nexus = Nexus(None)
    assert await nexus.failure() == "model_unavailable"
    assert nexus.record.model_call is None


async def test_skill_that_does_not_ask_makes_no_call() -> None:
    async def work(context: RunContext) -> str:
        return "Ciao"

    provider = ScriptedProvider(*ANSWER)
    nexus = Nexus(provider, work)
    await nexus.ask()
    assert (provider.requests, nexus.record.model_call) == ([], None)


async def test_second_call_is_a_defect_of_the_skill() -> None:
    async def work(context: RunContext) -> str:
        return await ask(context) + await ask(context)

    provider = ScriptedProvider(*ANSWER)
    nexus = Nexus(provider, work)
    assert await nexus.failure() == "skill_failed"
    assert len(provider.requests) == 1
    # The first one stays in the record.
    assert nexus.record.model_call is not None
    assert nexus.record.model_call.outcome == "completed"


async def test_other_tasks_cannot_ask() -> None:
    """Such a call could go on after the conversation was released."""

    async def work(context: RunContext) -> str:
        return await asyncio.create_task(ask(context))  # type: ignore[arg-type]

    provider = ScriptedProvider(*ANSWER)
    assert await Nexus(provider, work).failure() == "skill_failed"
    assert provider.requests == []


async def test_access_ends_with_the_skill() -> None:
    kept: list[RunContext] = []

    async def work(context: RunContext) -> str:
        kept.append(context)
        return "Ciao"

    provider = ScriptedProvider(*ANSWER)
    await Nexus(provider, work).ask()
    with pytest.raises(RuntimeError, match="until it returns"):
        await ask(replace(kept[0]))
    assert provider.requests == []


async def test_time_limit_of_a_step_includes_the_model() -> None:
    provider = ScriptedProvider(STARTED, Pause())
    nexus = Nexus(provider, step_timeout=0.01)
    assert await nexus.failure() == "timeout"
    assert provider.active == 0
    assert nexus.record.model_call is not None
    assert nexus.record.model_call.outcome == "cancelled"


async def test_cancelled_run_releases_the_model_and_commits_nothing() -> None:
    pause = Pause()
    provider = ScriptedProvider(STARTED, TextDelta("Buon"), pause)
    nexus = Nexus(provider)
    async with running(nexus.ask(), pause.entered) as task:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert (provider.active, nexus.history) == (0, ())
    assert nexus.record.outcome == "cancelled"
    assert nexus.record.model_call is not None


async def test_runs_do_not_share_an_access() -> None:
    provider = ScriptedProvider(*ANSWER)
    nexus, other = Nexus(provider), Nexus(provider)
    await asyncio.gather(nexus.ask(), other.ask())
    assert nexus.record.outcome == other.record.outcome == "completed"
    assert len(provider.requests) == 2
