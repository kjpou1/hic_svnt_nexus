"""Which language and which voice a skill answers with, from the settings to the synthesis."""

import asyncio
import json
import logging
import tomllib
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from itertools import cycle
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fixtures.inference import ScriptedProvider
from fixtures.satellite import eventually
from test_voice_pipeline import Voice, serving

from hic_svnt_nexus.core.administration import (
    Json,
    SettingsAdministration,
    SettingsRefusedError,
)
from hic_svnt_nexus.core.config import ConfigurationError, Settings, SettingsSource, SkillConfig
from hic_svnt_nexus.core.runtime import NexusRuntime, _create_language_policies
from hic_svnt_nexus.core.speech import VoiceActivationError
from hic_svnt_nexus.harness.context import ClientId, RunContext, RunRequest
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.events import RunCompleted
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.inference import (
    InferenceFinished,
    InferenceStarted,
    TextDelta,
    TokenUsage,
)
from hic_svnt_nexus.harness.policies import LanguagePolicy
from hic_svnt_nexus.harness.records import RequestRecord, RunRecord
from hic_svnt_nexus.harness.router import PhraseRouter, RouteDecision
from hic_svnt_nexus.harness.skill import SkillCall, SkillResult
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.observability.jsonl import to_json
from hic_svnt_nexus.observability.log import log_record
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.registry import SkillRegistry
from hic_svnt_nexus.skills.translation.skill import TranslationSkill
from hic_svnt_nexus.voice.policies import VoicePolicy

QUESTIONS = {"en": "What time is it?", "it": "Che ore sono?", "es": "¿Qué hora es?"}
MOMENT = datetime(2026, 12, 30, 14, 35, tzinfo=ZoneInfo("Europe/Luxembourg"))
WRITTEN = {"en": "It is 14:35.", "it": "Sono le 14:35.", "es": "Son las 14:35."}
SPOKEN = {
    "en": "It's twenty-five to three.",
    "it": "Sono le tre meno venticinque.",
    "es": "Son las tres menos veinticinco.",
}
VOICES = {
    "en": ("en-one", "en-two"),
    "it": ("it-IT-anna", "it-IT-bea"),
    "es": ("es-ES-carla", "es-ES-dora"),
}


class InTurn:
    """Takes each choice in turn, and remembers what there was to choose from."""

    def __init__(self) -> None:
        self.offered: list[tuple[str, ...]] = []
        self._numbers = cycle(range(12))

    def __call__(self, options: Sequence[str]) -> str:
        self.offered.append(tuple(options))
        return options[next(self._numbers) % len(options)]


def build(language: LanguagePolicy, voice: VoicePolicy) -> tuple[Voice, InTurn, InTurn]:
    """The voice pipeline of the other tests, with policies and a clock that stands still."""
    result, languages, voices = Voice(), InTurn(), InTurn()
    engine = result.pipeline._engine
    engine._skills = SkillRegistry([DateTimeSkill(ZoneInfo("Europe/Luxembourg"), lambda: MOMENT)])
    engine._language_policies, engine._choose = lambda _: language, languages
    result.pipeline._voice_policies, result.pipeline._choose = lambda _: voice, voices
    return result, languages, voices


AUTOMATIC = LanguagePolicy()
ITALIAN = LanguagePolicy("fixed", ("it",))
SOME = LanguagePolicy("random", ("it", "es"))


@pytest.mark.parametrize(
    ("language", "voice"),
    [
        (AUTOMATIC, VoicePolicy()),
        (AUTOMATIC, VoicePolicy("random", VOICES)),
        (ITALIAN, VoicePolicy()),
        (ITALIAN, VoicePolicy("fixed", {"it": ("it-IT-bea",)})),
        (ITALIAN, VoicePolicy("random", {"it": VOICES["it"]})),
        (SOME, VoicePolicy()),
        (SOME, VoicePolicy("random", {code: VOICES[code] for code in ("it", "es")})),
    ],
    ids=lambda policy: policy.mode,
)
async def test_every_combination(
    language: LanguagePolicy, voice: VoicePolicy, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    nexus, languages, voices = build(language, voice)
    used: set[str | None] = set()
    async with serving(nexus):
        for asked in ("en", "it", "es", "en"):
            nexus.stt.understood, nexus.stt.language = QUESTIONS[asked], asked
            await nexus.ask()
            record = nexus.last
            answered = record.reply_language
            assert answered is not None
            assert answered in (language.languages or (asked,))
            assert nexus.tts.requested[-1] == (SPOKEN[answered], answered)
            chosen = nexus.tts.voices[-1]
            used.add(chosen)
            assert chosen is None if voice.mode == "default" else chosen in voice.voices[answered]
            assert (record.outcome, record.skill, record.language) == (
                "answered",
                "datetime",
                asked,
            )
            assert (record.language_policy, record.voice_policy) == (language.mode, voice.mode)
            assert record.reply_voice == (chosen or f"voice-{answered}")
            assert record.reply_gain_db == (0 if chosen is None else 3)
            assert record.model is None
    assert f"language_policy={language.mode}" in caplog.text
    assert f"voice_policy={voice.mode}" in caplog.text
    # Chance decides only where it was asked for, and only among what is approved.
    assert set(languages.offered) == ({("it", "es")} if language.mode == "random" else set())
    assert set(voices.offered) <= set(voice.voices.values())
    assert bool(voices.offered) == (voice.mode == "random")
    if voice.mode == "random":
        assert len(used) > 1


def test_chance_stays_among_the_eligible() -> None:
    languages = {SOME.resolve() for _ in range(200)}
    assert languages == {"it", "es"}
    voice = VoicePolicy("random", VOICES)
    assert {voice.select("it") for _ in range(200)} == set(VOICES["it"])
    # Nothing is approved for it, so its default voice speaks, and no other.
    assert voice.select("fr") is None


async def test_failures_and_the_model_have_no_policy_of_a_skill() -> None:
    nexus, _, _ = build(ITALIAN, VoicePolicy("random", VOICES))
    async with serving(nexus):
        nexus.stt.understood = "Tell me a story"
        await nexus.ask()
        assert (nexus.last.failure, nexus.last.voice_policy) == ("unsupported", None)

        async def fail(*_: object) -> SkillResult:
            raise RuntimeError

        nexus.pipeline._engine._skills.get("datetime").execute = fail  # type: ignore[union-attr,method-assign]
        nexus.stt.understood = QUESTIONS["es"]
        nexus.stt.language = "es"
        await nexus.ask()
    # Said in the language of the question, by its default voice.
    assert (nexus.last.failure, nexus.last.reply_language) == ("skill_failed", "es")
    assert (nexus.last.language_policy, nexus.last.voice_policy) == ("fixed", None)
    assert nexus.tts.voices == [None, None]


class _Recorder:
    """Keeps what it was given. Waits if there is a gate."""

    name = "recorder"
    description = "Keeps its arguments."

    def __init__(self) -> None:
        self.calls: list[tuple[Mapping[str, object], RunContext]] = []
        self.gate: asyncio.Event | None = None

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        self.calls.append((arguments, context))
        if self.gate is not None:
            await self.gate.wait()
        return SkillResult("done", context.response_language)


class _Router:
    """Always the same call, as from a rule. ``language`` is an argument of the skill's own."""

    def __init__(self, language: str | None = None) -> None:
        self.call = SkillCall("recorder", {"language": "la", "query": "x"}, language)

    async def route(self, context: RunContext) -> RouteDecision:
        return RouteDecision(self.call)


async def test_text_uses_the_same_policy_and_keeps_both_wordings_together(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    store, records = InMemoryConversationStore(), list[RequestRecord]()
    policy = [LanguagePolicy()]
    engine = AgentEngine(
        PhraseRouter(PHRASES),
        SkillRegistry([DateTimeSkill(ZoneInfo("Europe/Luxembourg"), lambda: MOMENT)]),
        store,
        observer=records.append,
        language_policies=lambda _: policy[0],
    )

    async def ask() -> RunCompleted:
        request = RunRequest(store.create(), ClientId("http"), QUESTIONS["en"])
        async with engine.open_run(request) as events:
            last = [event async for event in events][-1]
        assert isinstance(last, RunCompleted)
        return last

    for policy[0], code in ((AUTOMATIC, "en"), (ITALIAN, "it"), (AUTOMATIC, "en")):
        response = (await ask()).response
        assert (response.text, response.spoken_text) == (WRITTEN[code], SPOKEN[code])
        assert response.language == code
    second = records[1]
    assert isinstance(second, RunRecord)
    assert (second.request_language, second.language_policy) == (None, "fixed")
    assert second.response_language == "it"
    log_record(second)
    assert "skill=datetime request_language=unknown language_policy=fixed" in caplog.text
    assert WRITTEN["it"] not in caplog.text


# Settings

CONFIG = """\
[voice]
languages = ["en", "it"]
[voice.tts]
base_url = "http://127.0.0.1:7500"
reference_audio = "assets/donkey.wav"
reference_text = "assets/donkey.txt"
volume_db = 5
[voice.tts.language_voices.it]
reference_audio = "assets/voice-references/it-IT-anna.wav"
reference_text = "assets/voice-references/it-IT-anna.txt"
volume_db = 12
"""
type Start = Callable[..., SettingsAdministration]


@pytest.fixture
def start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Start:
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "assets/voice-references"
    folder.mkdir(parents=True)
    for name in ("it-IT-anna", "it-IT-bea", "es-ES-carla", "../donkey", "../other"):
        (folder / f"{name}.wav").write_bytes(name.encode())
        (folder / f"{name}.txt").write_text("words")

    def begin(more: str = "") -> SettingsAdministration:
        file = tmp_path / "nexus.toml"
        file.write_text(CONFIG + more)
        source = SettingsSource(file)
        return SettingsAdministration(source, NexusRuntime(source.load()))

    return begin


def read_file() -> str:
    return Path("nexus.toml").read_text()


def add_section(text: str) -> None:
    Path("nexus.toml").write_text(read_file() + text)


async def change(
    administration: SettingsAdministration, reload: bool, **changes: Json
) -> dict[str, object]:
    file = (await administration.state()).file
    assert file is not None
    named = {f"skills.datetime.{name}": value for name, value in changes.items()}
    result = await administration.change(file, named, reload)
    assert (result.saved, result.activated, result.problem) == (True, reload, None)
    return tomllib.loads(read_file())["skills"]["datetime"]


async def ask(runtime: NexusRuntime) -> str | None:
    conversation = runtime.conversations.create()
    request = RunRequest(conversation, ClientId("http"), QUESTIONS["en"])
    async with runtime.text_engine.open_run(request) as events:
        last = [event async for event in events][-1]
    assert isinstance(last, RunCompleted)
    return last.response.language


async def test_saved_policies_wait_for_a_reload(start: Start) -> None:
    administration = start()
    runtime = administration._runtime
    fixed = {"language_mode": "fixed", "languages": ["it"]}
    voices = {"voice_mode": "random", "voices": ["it-IT-anna", "it-IT-bea"]}
    assert await change(administration, False, **fixed, **voices) == fixed | voices  # type: ignore[arg-type]
    assert await ask(runtime) == "en"
    state = await administration.state()
    assert {s.path for s in state.settings if s.differs} == {
        f"skills.datetime.{name}" for name in fixed | voices
    }
    assert state.file is not None
    assert (await administration.reload(state.file)).activated
    assert await ask(runtime) == "it"
    assert runtime._voice_policies["datetime"].voices == {"it": ("it-IT-anna", "it-IT-bea")}
    tts = runtime.text_to_speech
    assert tts is not None
    # The volume of a default voice belongs to it here too. Any other one is left as it is.
    assert [tts.gain_for("it", name) for name in voices["voices"]] == [12, 0]
    with pytest.raises(LookupError):
        tts.voice_for("en", "it-IT-bea")
    assert runtime.tuning.revision == 1

    defaults: dict[str, Json] = dict.fromkeys([*fixed, *voices])
    assert await change(administration, True, **defaults) == {}
    assert await ask(runtime) == "en"
    assert not any(s.differs for s in (await administration.state()).settings)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"language_mode": "fixed"}, "exactly one"),
        ({"language_mode": "fixed", "languages": ["it", "en"]}, "exactly one"),
        ({"language_mode": "random"}, "at least one"),
        ({"language_mode": "random", "languages": ["it", "it"]}, "repeat"),
        ({"language_mode": "random", "languages": ["it", "es"]}, "turned off"),
        ({"language_mode": "sometimes"}, "literal_error"),
        ({"languages": ["it"]}, "must be empty"),
        ({"voice_mode": "random"}, "at least one"),
        ({"voice_mode": "fixed", "voices": ["it-IT-bea"]}, "needs a fixed language"),
        ({"voice_mode": "random", "voices": ["it-IT-bea"]}, "no voice for: en"),
        ({"voice_mode": "random", "voices": ["donkey", "it-IT-bea", "other"]}, "does not answer"),
        ({"voice_mode": "random", "voices": ["donkey", "it-IT-nobody"]}, "without a recording"),
        (
            {
                "language_mode": "fixed",
                "languages": ["it"],
                "voice_mode": "fixed",
                "voices": ["es-ES-carla"],
            },
            "no voice for: it",
        ),
    ],
)
async def test_invalid_combinations_are_refused(
    start: Start, changes: dict[str, Json], reason: str
) -> None:
    administration = start()
    with pytest.raises(SettingsRefusedError, match=reason):
        await change(administration, True, **changes)
    assert read_file() == CONFIG
    assert await ask(administration._runtime) == "en"


async def test_other_settings_cannot_break_a_policy(start: Start) -> None:
    administration = start(
        '[skills.datetime]\nlanguage_mode = "fixed"\nlanguages = ["it"]\n'
        'voice_mode = "random"\nvoices = ["it-IT-bea"]\n'
    )
    file = (await administration.state()).file
    assert file is not None
    with pytest.raises(SettingsRefusedError, match="turned off"):
        await administration.change(file, {"voice.languages": ["en"]}, True)
    # The default voice speaks its language, whatever it is called.
    await change(
        administration, True, language_mode=None, languages=None, voices=["donkey", "it-IT-bea"]
    )
    assert administration._runtime._voice_policies["datetime"].voices == {
        "en": ("donkey",),
        "it": ("it-IT-bea",),
    }


def test_a_start_is_refused_too(start: Start) -> None:
    with pytest.raises(ConfigurationError, match="does not exist") as caught:
        start("[skills.weather]\n")
    assert "weather" not in str(caught.value)
    with pytest.raises(VoiceActivationError, match="no voice for: en"):
        start('[skills.datetime]\nvoice_mode = "random"\nvoices = ["it-IT-bea"]\n')


@pytest.mark.parametrize("mode", ["fixed", "random"])
async def test_translation_has_only_the_automatic_language(start: Start, mode: str) -> None:
    section = f'[skills.translation]\nlanguage_mode = "{mode}"\nlanguages = ["it"]\n'
    with pytest.raises(ConfigurationError, match="must be automatic"):
        start(section)

    administration = start()
    state = await administration.state()
    [setting] = [s for s in state.settings if s.path == "skills.translation.language_mode"]
    assert setting.limits is not None
    assert setting.limits["choices"] == ["automatic"]
    assert state.file is not None
    changes: dict[str, Json] = {
        "skills.translation.language_mode": mode,
        "skills.translation.languages": ["it"],
    }
    with pytest.raises(SettingsRefusedError, match="must be automatic"):
        await administration.change(state.file, changes, True)
    assert read_file() == CONFIG

    add_section(section)
    state = await administration.state()
    assert "must be automatic" in (state.problem or "")
    assert state.file is not None
    with pytest.raises(SettingsRefusedError, match="must be automatic"):
        await administration.reload(state.file)


@pytest.mark.parametrize("policy", [ITALIAN, SOME])
async def test_other_policies_never_reach_a_translation(policy: LanguagePolicy) -> None:
    """Even one that got past the settings, and with the voice of the translation."""
    nexus, _, _ = build(policy, VoicePolicy("random", VOICES))
    engine = nexus.pipeline._engine
    engine._skills = SkillRegistry([TranslationSkill()])
    given = {"text": "Buonanotte", "target_language": "inglese"}
    router = _Router()
    router.call = SkillCall("translation", given)
    engine._router = router
    engine._provider = ScriptedProvider(
        InferenceStarted("local", "small"),
        TextDelta("Good night"),
        InferenceFinished("stop", TokenUsage(30, 9)),
    )
    async with serving(nexus):
        nexus.stt.understood, nexus.stt.language = "Come si dice buonanotte in inglese?", "it"
        await nexus.ask()
        assert (nexus.last.skill, nexus.last.reply_language) == ("translation", "en")


@pytest.mark.parametrize(
    ("spoken", "routed", "target", "response", "source"),
    [
        ("en", None, "Italian", "it", "skill"),
        # The same language as expected, and still chosen by the skill.
        ("it", None, "italiano", "it", "skill"),
        (None, "en", "English", "en", "skill"),
        # In the written chat, the model may take the target for the language of the request.
        (None, "it", "Italian", "it", "skill"),
        # The sentence about an unsupported language follows the request.
        ("it", None, "Portuguese", "it", "request"),
        (None, "es", "Portuguese", "es", "router"),
        ("es", None, "Portuguese, not Spanish", "es", "request"),
    ],
)
async def test_record_says_who_chose_the_language_of_a_translation(
    spoken: str | None, routed: str | None, target: str, response: str, source: str
) -> None:
    records = list[RequestRecord]()
    store = InMemoryConversationStore()
    router = _Router()
    router.call = SkillCall("translation", {"text": "x", "target_language": target}, routed)
    engine = AgentEngine(
        router,
        SkillRegistry([TranslationSkill()]),
        store,
        observer=records.append,
        provider=ScriptedProvider(
            InferenceStarted("local", "small"),
            TextDelta("translated"),
            InferenceFinished("stop", TokenUsage(30, 9)),
        ),
        generation=GenerationPolicy("x"),
    )
    async with engine.open_run(
        RunRequest(store.create(), ClientId("test"), "x", language=spoken)
    ) as events:
        assert isinstance([event async for event in events][-1], RunCompleted)
    [record] = records
    stored = to_json(record, {"translation"}, MOMENT)["language"]
    assert isinstance(stored, dict)
    assert (stored["request"], stored["response"]) == (spoken or routed, response)
    assert stored["response_source"] == source


async def test_a_new_skill_appears_by_itself(start: Start) -> None:
    administration = start()
    administration._runtime.skills.register(_Recorder())
    state = await administration.state()
    assert [skill.name for skill in state.skills] == [
        "datetime",
        "date_calculation",
        "time_difference",
        "translation",
        "recorder",
    ]
    [mode] = [s for s in state.settings if s.path == "skills.recorder.language_mode"]
    assert (mode.saved, mode.active, mode.editable) == ("automatic", "automatic", True)
    assert mode.limits is not None
    assert mode.limits["choices"] == ["automatic", "fixed", "random"]
    assert json.dumps(mode.limits)
    assert state.file is not None
    changes: dict[str, Json] = {
        "skills.recorder.language_mode": "fixed",
        "skills.recorder.languages": ["it"],
    }
    assert (await administration.change(state.file, changes, True)).activated


@pytest.mark.parametrize(
    ("policy", "phrase", "detected", "expected"),
    [
        (AUTOMATIC, "it", "es", "it"),
        (AUTOMATIC, None, "es", "es"),
        (AUTOMATIC, None, None, None),
        (ITALIAN, "en", "es", "it"),
        (ITALIAN, None, None, "it"),
    ],
)
async def test_the_language_is_part_of_the_context_and_no_argument(
    policy: LanguagePolicy, phrase: str | None, detected: str | None, expected: str | None
) -> None:
    skill, router, store = _Recorder(), _Router(phrase), InMemoryConversationStore()
    records = list[RequestRecord]()
    engine = AgentEngine(
        router,
        SkillRegistry([skill]),
        store,
        observer=records.append,
        language_policies=lambda _: policy,
    )
    request = RunRequest(store.create(), ClientId("test"), "x", language=detected)
    async with engine.open_run(request) as events:
        assert [event async for event in events]
    [(arguments, context)] = skill.calls
    # An argument that happens to have this name belongs to the skill.
    assert arguments == {"language": "la", "query": "x"} == router.call.arguments
    assert (context.language, context.response_language) == (detected, expected)
    [record] = records
    assert isinstance(record, RunRecord)
    assert (record.request_language, record.language_policy, record.response_language) == (
        detected,
        policy.mode,
        expected,
    )
    assert record.routed_language == phrase
    assert record.request_language_source == ("client" if detected else None)
    assert record.language_policy_source == "default"
    assert record.response_language_source == (
        "policy" if policy.languages else "router" if phrase else "request" if detected else None
    )


async def test_recorded_resolution_names_the_setting_and_speech_recognition() -> None:
    nexus, _, _ = build(LanguagePolicy("fixed", ("it",), configured=True), VoicePolicy())
    records = list[RequestRecord]()
    nexus.pipeline._engine._observer = records.append
    async with serving(nexus):
        nexus.stt.understood, nexus.stt.language = QUESTIONS["en"], "en"
        await nexus.ask()
    [record] = records
    assert to_json(record, {"datetime"}, MOMENT)["language"] == {
        "request": "en",
        "request_source": "speech_recognition",
        "policy": "fixed",
        "policy_source": "settings",
        "response": "it",
        "response_source": "policy",
    }


@pytest.mark.parametrize(
    ("values", "configured"),
    [
        ({"language_mode": "fixed", "languages": ["it"]}, True),
        ({"language_mode": "automatic"}, True),
        ({"voice_mode": "default"}, False),
    ],
)
def test_a_policy_knows_whether_somebody_chose_it(values: Any, configured: bool) -> None:
    settings = Settings(skills={"datetime": SkillConfig(**values)})
    assert _create_language_policies(settings)["datetime"].configured is configured


async def test_concurrent_runs_keep_their_own_language() -> None:
    """All are inside the same skill at once, and the policy changes meanwhile."""
    skill, store = _Recorder(), InMemoryConversationStore()
    skill.gate = asyncio.Event()
    current = [AUTOMATIC]
    engine = AgentEngine(
        _Router(), SkillRegistry([skill]), store, language_policies=lambda _: current[0]
    )

    async def run(detected: str) -> str | None:
        request = RunRequest(store.create(), ClientId("test"), "x", language=detected)
        async with engine.open_run(request) as events:
            last = [event async for event in events][-1]
        assert isinstance(last, RunCompleted)
        return last.response.language

    tasks: list[asyncio.Task[str | None]] = []
    for policy, detected in (
        (AUTOMATIC, "en"),
        (AUTOMATIC, "es"),
        (ITALIAN, "en"),
        (LanguagePolicy("fixed", ("es",)), "en"),
    ):
        current[0] = policy
        tasks.append(asyncio.create_task(run(detected)))
        count = len(tasks)
        await eventually(lambda count=count: len(skill.calls) == count)
    skill.gate.set()
    assert await asyncio.gather(*tasks) == ["en", "es", "it", "es"]
    assert [context.response_language for _, context in skill.calls] == ["en", "es", "it", "es"]
    assert len({id(arguments) for arguments, _ in skill.calls}) == 4


def test_both_engines_share_the_skills(start: Start) -> None:
    runtime = start()._runtime
    assert runtime.text_engine._skills is runtime.skills


async def test_an_unknown_skill_in_the_file_is_a_problem_of_the_file(start: Start) -> None:
    administration = start()
    add_section("[skills.weather]\n")
    state = await administration.state()
    assert "does not exist" in (state.problem or "")
    assert {s.path.split(".")[1] for s in state.settings if s.group == "skills"} == {
        "datetime",
        "date_calculation",
        "time_difference",
        "translation",
    }
