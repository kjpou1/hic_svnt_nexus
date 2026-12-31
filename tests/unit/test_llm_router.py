"""The router that asks a model. The model is scripted, so nothing here says how good it is."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import replace
from typing import Any, cast

import pytest
from fixtures.inference import Pause, ScriptedProvider
from fixtures.tasks import running

from hic_svnt_nexus.core.prompts import ROUTING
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
from hic_svnt_nexus.harness.events import RunCompleted, RunFailed, SkillStarted
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceError,
    InferenceErrorCode,
    InferenceEvent,
    InferenceFinished,
    InferenceRequest,
    InferenceStarted,
    TextDelta,
    TokenUsage,
)
from hic_svnt_nexus.harness.llm_router import LLMRouter
from hic_svnt_nexus.harness.prompts import PromptIdentity, SkillPrompt
from hic_svnt_nexus.harness.records import RequestRecord, RunRecord
from hic_svnt_nexus.harness.router import CompositeRouter, OfferedSkill, PhraseRouter, RouteStep
from hic_svnt_nexus.harness.routing_prompt import RoutingPolicy
from hic_svnt_nexus.harness.skill import Argument, DescribedSkill, SkillCall, SkillResult
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.registry import SkillRegistry
from hic_svnt_nexus.skills.translation.skill import TranslationSkill

STARTED = InferenceStarted("local", "small")
STOP = InferenceFinished("stop", TokenUsage(600, 14, 580))
DATETIME = DateTimeSkill(cast(Any, None))
LANGUAGES = {"en": "English", "it": "Italian", "es": "Spanish"}


class Translation:
    """A skill of these tests, with an optional argument. Nothing in the harness knows it."""

    name = "translation"
    description = "Translates a text into another language."
    arguments = (
        Argument("text", "Which exact text should be translated?"),
        Argument("target_language", "Into which language?", LANGUAGES),
        Argument("tone", "How formal?", {"formal": "Polite"}, required=False),
    )

    def __init__(self) -> None:
        self.calls: list[tuple[Mapping[str, object], RunContext]] = []

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        self.calls.append((arguments, context))
        return SkillResult("Buongiorno", context.response_language)


class AssistedTranslation(Translation):
    """The same with a prompt of its own, as ``TranslationSkill`` asks the model."""

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        assert context.model is not None
        system = f"Translate into {LANGUAGES[str(arguments['target_language'])]}."
        identity = PromptIdentity.of("translation", "Translate into {language}.")
        prompt = SkillPrompt(identity, system, str(arguments["text"]), GenerationOptions(50))
        text = await context.model.generate(prompt)
        return SkillResult(text, str(arguments["target_language"]))


class Plain:
    """Registered, but it describes no arguments."""

    name = "plain"
    description = "Is not for models."

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        raise NotImplementedError


def answer(intent: object, language: object = "en", **arguments: object) -> str:
    return json.dumps({"intent": intent, "language": language, "arguments": arguments})


def model(text: str, finished: InferenceFinished = STOP) -> ScriptedProvider:
    return ScriptedProvider(STARTED, *([TextDelta(text)] if text else []), finished)


def router(
    provider: Any,
    skills: Sequence[DescribedSkill] = (DATETIME,),
    policy: RoutingPolicy = ROUTING,
) -> LLMRouter:
    return LLMRouter(provider, skills, policy)


def context(text: str = "hello", language: str | None = None) -> RunContext:
    history = (Turn("earlier words", "earlier answer"),)
    return RunContext(
        RunId("r"), ConversationId("c"), ClientId("test"), LOCAL_USER, text, history, language
    )


# The request


async def test_model_gets_the_original_words_and_nothing_of_the_conversation() -> None:
    provider = model(answer("general_question"))
    text = " Ehi,  CHE ora è?\n"
    await router(provider).route(context(text))
    [request] = provider.requests
    system, user = request.messages
    assert (user.role, user.content) == ("user", text)
    assert "earlier" not in system.content
    assert request.options.temperature == request.options.presence_penalty == 0


async def test_prompt_and_schema_come_from_the_skills() -> None:
    provider = model(answer("general_question"))
    await router(provider, (DATETIME, Translation())).route(context())
    [request] = provider.requests
    prompt = request.messages[0].content
    for skill in (DATETIME, Translation()):
        assert f"- {skill.name}: {skill.description}\n" in prompt
        for argument in skill.arguments:
            assert f"  - {argument.name}: {argument.description}" in prompt
    schema = cast(dict[str, Any], request.answer_schema)
    branches = {b["properties"]["intent"]["enum"][0]: b["properties"] for b in schema["anyOf"]}
    assert list(branches) == ["datetime", "translation", *ROUTING.no_skill]
    assert branches["datetime"]["arguments"]["properties"] == {
        "query": {"enum": ["time", "date", "weekday", None]}
    }
    fields = branches["translation"]["arguments"]
    assert fields["properties"]["text"] == {"type": ["string", "null"]}
    assert fields["required"] == ["text", "target_language", "tone"]
    assert branches["ambiguous"]["arguments"]["properties"] == {}


async def test_every_request_has_the_same_beginning() -> None:
    provider = model(answer("general_question"))
    asked = router(provider)
    await asked.route(context("one"))
    await asked.route(context("two"))
    first, second = provider.requests
    assert first.messages[0] == second.messages[0]
    assert first.answer_schema == second.answer_schema


def test_skill_without_declared_arguments_is_not_described() -> None:
    assert isinstance(DATETIME, DescribedSkill)
    assert not isinstance(Plain(), DescribedSkill)


@pytest.mark.parametrize(
    "arguments",
    [
        (Argument("a", ""), Argument("a", "")),
        (Argument("a", "", {}),),
        (Argument("a", "", {"b": ""}, between=(0, 1)),),
    ],
)
def test_wrong_descriptions_are_refused_at_the_start(arguments: tuple[Argument, ...]) -> None:
    skill = Translation()
    skill.arguments = arguments  # pyright: ignore[reportAttributeAccessIssue]
    with pytest.raises(ValueError, match="translation"):
        router(model(""), (skill,))


def test_labels_must_differ_and_exist() -> None:
    skill = Translation()
    skill.name = "uncertain"
    with pytest.raises(ValueError, match="another label"):
        router(model(""), (skill,))
    with pytest.raises(ValueError, match="needs a skill"):
        router(model(""), ())


# Its answer


@pytest.mark.parametrize("query", ["time", "date", "weekday"])
async def test_skill_is_chosen_with_its_argument(query: str) -> None:
    decision = await router(model(answer("datetime", "it", query=query))).route(context())
    assert decision.result == SkillCall("datetime", {"query": query}, "it")


@pytest.mark.parametrize(
    ("label", "outcome"),
    [
        ("general_question", "no_match"),
        ("unsupported_action", "unsupported"),
        ("ambiguous", "ambiguous"),
        ("uncertain", "uncertain"),
    ],
)
async def test_reasons_for_no_skill_stay_distinct(label: str, outcome: str) -> None:
    decision = await router(model(answer(label))).route(context())
    # It is what the model has said, so there is nothing to explain.
    assert (decision.result, decision.reason) == (outcome, None)


async def test_missing_required_argument_is_uncertain() -> None:
    decision = await router(model(answer("datetime", query=None))).route(context())
    assert (decision.result, decision.reason) == ("uncertain", "missing_argument")


async def test_language_of_the_request_is_not_the_target() -> None:
    reply = answer("translation", "en", text="Good morning", target_language="it", tone=None)
    text = "Translate Good morning into Italian"
    decision = await router(model(reply), (Translation(),)).route(context(text))
    assert decision.result == SkillCall(
        "translation", {"text": "Good morning", "target_language": "it"}, "en"
    )


async def test_known_language_is_not_overruled() -> None:
    decision = await router(model(answer("datetime", "en", query="time"))).route(
        context("Che ora sono?", "it")
    )
    assert decision.result == SkillCall("datetime", {"query": "time"}, None)


@pytest.mark.parametrize("copied", ["good morning", "Buongiorno", " ", "null"])
async def test_text_that_is_not_in_the_request_is_uncertain(copied: str) -> None:
    reply = answer("translation", text=copied, target_language="it", tone=None)
    text = "Translate Good morning into Italian"
    decision = await router(model(reply), (Translation(),)).route(context(text))
    assert (decision.result, decision.reason) == ("uncertain", "not_in_request")


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ("", "empty_answer"),
        ("datetime", "invalid_json"),
        ("[]", "wrong_fields"),
        ("null", "wrong_fields"),
        ("[" * 100_000, "invalid_json"),
        ('{"intent": "datetime"', "invalid_json"),
        ('{"intent": "datetime"}', "wrong_fields"),
        (answer("other"), "unknown_label"),
        (answer(["datetime"], query="time"), "wrong_type"),
        (answer("datetime", "fr", query="time"), "unknown_language"),
        (answer("datetime", 1, query="time"), "unknown_language"),
        (answer("datetime"), "wrong_fields"),
        (answer("datetime", query="year"), "unknown_value"),
        (answer("datetime", query=["time"]), "wrong_type"),
        (answer("datetime", query="time", place="Tokyo"), "wrong_fields"),
        (answer("general_question", query="time"), "wrong_fields"),
    ],
)
async def test_unusable_answers_are_failures(
    reply: str, reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    provider = model(reply)
    with caplog.at_level(logging.INFO):
        decision = await router(provider).route(context("private words"))
    assert (decision.result, decision.reason) == ("failed", reason)
    assert len(provider.requests) == 1
    assert decision.model_call is not None
    assert "private" not in caplog.text
    assert "Tokyo" not in caplog.text


async def test_truncated_answer_is_a_failure_even_if_it_can_be_read() -> None:
    cut = InferenceFinished("length", TokenUsage(600, 200))
    decision = await router(model(answer("datetime", query="time"), cut)).route(context())
    assert (decision.result, decision.reason) == ("failed", "answer_truncated")


async def test_long_texts_have_room_only_if_a_skill_copies_them() -> None:
    limits: list[int] = []
    for skills in ((DATETIME,), (DATETIME, Translation())):
        provider = model(answer("general_question"))
        await router(provider, skills).route(context("x" * 1000))
        limits.append(provider.requests[0].options.max_output_tokens)
    assert limits == [200, 1200]


class Shift(Translation):
    name = "shift"
    arguments = (Argument("amount", "How many?", between=(-10, 10)),)


async def test_a_number_may_be_derived_from_words() -> None:
    provider = model(answer("shift", amount=-1))
    decision = await router(provider, (Shift(),)).route(context("x" * 1000))
    assert decision.result == SkillCall("shift", {"amount": -1}, "en")
    [request] = provider.requests
    schema = cast(dict[str, Any], request.answer_schema)
    fields = schema["anyOf"][0]["properties"]["arguments"]["properties"]
    assert fields == {"amount": {"type": ["integer", "null"]}}
    # Nothing is copied, so there is no room for it.
    assert request.options.max_output_tokens == 200


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (None, ("uncertain", "missing_argument")),
        (11, ("uncertain", "unknown_value")),
        ("3", ("failed", "wrong_type")),
        (1.5, ("failed", "wrong_type")),
        (True, ("failed", "wrong_type")),
    ],
)
async def test_an_unusable_number_reaches_no_skill(
    amount: object, expected: tuple[str, str]
) -> None:
    decision = await router(model(answer("shift", amount=amount)), (Shift(),)).route(context())
    assert (decision.result, decision.reason) == expected


# Failures, time and cancellation


@pytest.mark.parametrize("code", ["busy", "unavailable", "timeout", "model_not_found"])
async def test_failures_of_the_service_are_results(code: InferenceErrorCode) -> None:
    decision = await router(ScriptedProvider(InferenceError(code))).route(context())
    # Also for a service that was too slow itself.
    assert (decision.result, decision.reason) == ("failed", "model_call_failed")
    assert decision.model_call is not None
    assert decision.model_call.outcome == code


async def test_defect_of_the_provider_stays_an_exception() -> None:
    class Defective:
        async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
            yield STARTED
            raise TimeoutError("not ours")

    with pytest.raises(TimeoutError, match="not ours"):
        await router(Defective()).route(context())


async def test_own_time_limit_is_a_failure_and_releases_the_model() -> None:
    provider = ScriptedProvider(STARTED, Pause())
    decision = await router(provider, policy=replace(ROUTING, timeout=0.01)).route(context())
    assert (decision.result, decision.reason) == ("failed", "timeout")
    assert decision.model_call is not None
    assert (decision.model_call.outcome, decision.model_call.model) == ("timeout", "small")
    assert provider.active == 0


async def test_cancellation_passes_through_and_releases_the_model() -> None:
    pause = Pause()
    provider = ScriptedProvider(STARTED, pause)
    async with running(router(provider).route(context()), pause.entered) as task:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert provider.active == 0


async def test_requests_at_the_same_time_do_not_mix() -> None:
    class Echoing:
        """Answers each request with the query that it names, the first one last."""

        def __init__(self) -> None:
            self.waiting = 0
            self.all = asyncio.Event()

        async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
            yield STARTED
            self.waiting += 1
            if self.waiting == 3:
                self.all.set()
            await self.all.wait()
            yield TextDelta(answer("datetime", query=request.messages[-1].content))
            yield STOP

    asked = router(Echoing())
    queries = ["time", "date", "weekday"]
    decisions = await asyncio.gather(*(asked.route(context(query)) for query in queries))
    assert [cast(SkillCall, d.result).arguments["query"] for d in decisions] == queries


# In a chain, with the engine


class Nexus:
    def __init__(self, routing: ScriptedProvider, *skills: Any) -> None:
        self.conversation_model = model("Hi!")
        self.records: list[RequestRecord] = []
        store = InMemoryConversationStore()
        self.id = store.create()
        described = [skill for skill in skills if isinstance(skill, DescribedSkill)]
        steps = [
            RouteStep("phrases", PhraseRouter(PHRASES)),
            RouteStep("llm", router(routing, described)),
        ]
        self.engine = AgentEngine(
            CompositeRouter(steps),
            SkillRegistry(skills),
            store,
            provider=self.conversation_model,
            generation=GenerationPolicy("Be brief."),
            observer=self.records.append,
        )

    async def ask(self, text: str) -> list[Any]:
        async with self.engine.open_run(RunRequest(self.id, ClientId("test"), text)) as events:
            return [event async for event in events]

    @property
    def record(self) -> RunRecord:
        [record] = self.records
        assert isinstance(record, RunRecord)
        return record


async def test_new_skill_needs_no_change_of_engine_or_router() -> None:
    """The architectural criterion for ``TranslationSkill``."""
    skill = Translation()
    reply = answer("translation", "en", text="Good morning", target_language="it", tone=None)
    nexus = Nexus(model(reply), DATETIME, skill)
    events = await nexus.ask("Translate Good morning into Italian")
    assert isinstance(events[-1], RunCompleted)
    [started] = [event for event in events if isinstance(event, SkillStarted)]
    # To answer in the language of the user, and to translate into another one.
    assert (started.skill, started.language) == ("translation", "en")
    [(arguments, run)] = skill.calls
    assert arguments == {"text": "Good morning", "target_language": "it"}
    assert run.text == "Translate Good morning into Italian"
    assert nexus.conversation_model.requests == []


async def test_model_assisted_skill_needs_no_change_of_engine_or_router() -> None:
    reply = answer("translation", "en", text="Good morning", target_language="it", tone=None)
    nexus = Nexus(model(reply), DATETIME, AssistedTranslation())
    completed = (await nexus.ask("Translate Good morning into Italian"))[-1]
    assert isinstance(completed, RunCompleted)
    # In the language of the translation, so that the right voice speaks it.
    assert completed.response.language == nexus.record.response_language == "it"
    [request] = nexus.conversation_model.requests
    assert [message.content for message in request.messages] == [
        "Translate into Italian.",
        "Good morning",
    ]
    routed, assisted = nexus.record.route_attempts[-1].model_call, nexus.record.model_call
    assert routed is not None
    assert assisted is not None
    prompts = [call.prompt.name for call in (routed, assisted) if call.prompt]
    assert prompts == ["routing", "translation"]


@pytest.mark.parametrize("said", ["en", "it"])
async def test_named_target_decides_the_language_of_the_answer(said: str) -> None:
    """Also if the model takes the target for the language of the request, as in EXP-021."""
    reply = answer("translation", said, text="Good morning", target_language="Italian")
    nexus = Nexus(model(reply), DATETIME, TranslationSkill())
    completed = (await nexus.ask("Translate Good morning into Italian"))[-1]
    assert isinstance(completed, RunCompleted)
    assert completed.response.skill == "translation"
    assert completed.response.language == nexus.record.response_language == "it"
    [request] = nexus.conversation_model.requests
    assert request.messages[-1].content.startswith("<text>\nGood morning\n</text>")


async def test_unsupported_target_makes_no_second_model_call() -> None:
    reply = answer("translation", "it", text="ciao", target_language="tedesco")
    nexus = Nexus(model(reply), DATETIME, TranslationSkill())
    completed = (await nexus.ask("Come si dice ciao in tedesco?"))[-1]
    assert isinstance(completed, RunCompleted)
    assert completed.response.text.startswith("Posso tradurre solo")
    assert completed.response.language == "it"
    assert nexus.conversation_model.requests == []


async def test_phrases_still_need_no_model() -> None:
    routing = model(answer("general_question"))
    skill = Translation()
    skill.name = "datetime"
    nexus = Nexus(routing, skill)
    await nexus.ask("What time is it?")
    assert skill.calls[0][0] == {"query": "time"}
    assert routing.requests == []


async def test_both_model_calls_are_recorded_apart() -> None:
    nexus = Nexus(model(answer("general_question")), DATETIME)
    await nexus.ask("Tell me a joke")
    phrases, asked = nexus.record.route_attempts
    assert phrases.model_call is None
    assert asked.model_call is not None
    assert asked.model_call.verified_usage == TokenUsage(600, 14, 580)
    assert asked.model_call.prompt is not None
    assert asked.model_call.prompt.name == "routing"
    assert nexus.record.model_call is not None
    assert nexus.record.model_call is not asked.model_call
    assert nexus.record.model_call.prompt is not None
    assert nexus.record.model_call.prompt.name == "conversation"


async def test_calls_have_names_of_their_own_and_a_purpose() -> None:
    reply = answer("translation", "en", text="Good morning", target_language="it", tone=None)
    nexus = Nexus(model(reply), DATETIME, AssistedTranslation())
    await nexus.ask("Translate Good morning into Italian")
    phrases, asked = nexus.record.route_attempts
    assert (phrases.offered, asked.offered) == (
        (),
        (
            OfferedSkill("datetime", ("query",)),
            OfferedSkill("translation", ("text", "target_language", "tone")),
        ),
    )
    assert asked.reason is None
    routed, assisted = asked.model_call, nexus.record.model_call
    assert routed is not None
    assert assisted is not None
    assert (routed.purpose, assisted.purpose) == ("routing", "skill")
    assert routed.call_id != assisted.call_id
    # Only the answer of the first had to follow a schema.
    assert routed.answer_schema is not None
    assert assisted.answer_schema is None
    # Not twice.
    assert nexus.record.interrupted_route_calls == ()

    nexus = Nexus(model(answer("general_question")), DATETIME)
    await nexus.ask("Tell me a joke")
    assert nexus.record.model_call is not None
    assert nexus.record.model_call.purpose == "conversation"


async def test_cancelled_routing_call_differs_from_none() -> None:
    pause = Pause()
    nexus = Nexus(ScriptedProvider(STARTED, pause), DATETIME)
    async with running(nexus.ask("Tell me a joke"), pause.entered) as task:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    record = nexus.record
    assert (record.outcome, record.route_outcome, record.route_attempts) == ("cancelled", None, ())
    [call] = record.interrupted_route_calls
    assert (call.outcome, call.purpose, call.model) == ("cancelled", "routing", "small")
    assert call.prompt is not None

    # Cancelled before any router has asked a model.
    class Waiting:
        def __init__(self) -> None:
            self.entered = asyncio.Event()

        async def route(self, context: RunContext) -> Any:
            self.entered.set()
            await asyncio.Event().wait()

    waiting = Waiting()
    records: list[RequestRecord] = []
    store = InMemoryConversationStore()
    engine = AgentEngine(waiting, SkillRegistry([]), store, observer=records.append)

    async def ask() -> None:
        request = RunRequest(store.create(), ClientId("test"), "hello")
        async with engine.open_run(request) as events:
            async for _ in events:
                pass

    async with running(ask(), waiting.entered) as task:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    [other] = records
    assert isinstance(other, RunRecord)
    assert (other.outcome, other.interrupted_route_calls) == ("cancelled", ())


async def test_skill_cannot_note_calls() -> None:
    skill = Translation()
    reply = answer("translation", "en", text="Good morning", target_language="it", tone=None)
    await Nexus(model(reply), skill).ask("Translate Good morning into Italian")
    assert skill.calls[0][1].note_model_call is None


@pytest.mark.parametrize("label", ["ambiguous", "uncertain"])
async def test_doubt_leads_to_the_conversation_and_never_to_a_skill(label: str) -> None:
    skill = Translation()
    nexus = Nexus(model(answer(label)), skill)
    assert isinstance((await nexus.ask("Translate"))[-1], RunCompleted)
    assert len(nexus.conversation_model.requests) == 1
    assert skill.calls == []
    assert nexus.record.route_outcome == label


async def test_unsupported_and_failed_requests_do_not_reach_the_conversation() -> None:
    nexus = Nexus(model(answer("unsupported_action")), DATETIME)
    completed = (await nexus.ask("Order a pizza"))[-1]
    assert isinstance(completed, RunCompleted)
    assert completed.response.text == UNSUPPORTED_TEXT
    assert nexus.conversation_model.requests == []

    nexus = Nexus(model("nonsense"), DATETIME)
    failed = (await nexus.ask("Tell me a joke"))[-1]
    assert isinstance(failed, RunFailed)
    assert failed.code == "routing_failed"
    assert nexus.conversation_model.requests == []


async def test_fingerprint_follows_the_prompt_and_not_the_request() -> None:
    async def fingerprint(text: str, *skills: DescribedSkill) -> str:
        decision = await router(model(answer("general_question")), skills).route(context(text))
        assert decision.model_call is not None
        assert decision.model_call.prompt is not None
        return decision.model_call.prompt.fingerprint

    first = await fingerprint("one", DATETIME)
    assert first == await fingerprint("two", DATETIME)
    assert first != await fingerprint("one", DATETIME, Translation())
