"""Voice turns with a simulated request, simulated services and the real harness."""

import asyncio
import logging
import re
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import get_args
from zoneinfo import ZoneInfo

import pytest
from fixtures.detector import LoudnessDetector, silence, speech
from fixtures.inference import Pause, RoundsProvider, ScriptedProvider
from fixtures.satellite import eventually
from fixtures.speech_lab import ScriptedSpeech

from hic_svnt_nexus.core.prompts import VOICE_AFTER_TOOLS
from hic_svnt_nexus.core.runtime import _VOICE_GENERATION
from hic_svnt_nexus.core.supervisor import TaskSupervisor
from hic_svnt_nexus.devices.base import AudioFormat, PlaybackResult, VoiceRequestClosedError
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.events import FailureCode
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.inference import (
    InferenceError,
    InferenceFinished,
    InferenceStarted,
    TextDelta,
    ToolCall,
)
from hic_svnt_nexus.harness.loop import ToolAccess
from hic_svnt_nexus.harness.router import PhraseRouter
from hic_svnt_nexus.harness.tools.contract import (
    Tool,
    ToolDefinition,
    ToolResult,
)
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.observability.log import log_voice_turn
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.registry import SkillRegistry
from hic_svnt_nexus.voice import pipeline as module
from hic_svnt_nexus.voice.models import VoiceTurnRecord
from hic_svnt_nexus.voice.pipeline import MAX_SPOKEN_CHARACTERS, VoicePipeline
from hic_svnt_nexus.voice.speech import SpeechError
from hic_svnt_nexus.voice.texts import FIXED_REPLIES, NOTICES, TOO_LONG, FixedReply
from hic_svnt_nexus.voice.tone import FAILURE_TONE, TONE_FORMAT
from hic_svnt_nexus.voice.trace import MAX_TURNS, TurnTrace, VoiceTrace
from hic_svnt_nexus.voice.tuning import VoiceTuning

SPOKEN = silence(0.8) + speech(1.5) + silence(1)


class Request:
    """A ``VoiceRequest`` that writes down what reaches the device."""

    def __init__(self, *pieces: bytes) -> None:
        self.device_id = "donkey"
        self.wake_word = "alexa"
        self.sent: list[str] = []
        self.played: list[bytes] = []
        self.playing: Pause | None = None
        self.failing: Pause | None = None
        self.result = PlaybackResult.PLAYED
        self.noticing: Pause | None = None
        self.notice_result = PlaybackResult.PLAYED
        self._pieces = pieces or (SPOKEN,)
        self._closed = asyncio.Event()

    def close(self) -> None:
        self._closed.set()

    def _check(self) -> None:
        if self._closed.is_set():
            raise VoiceRequestClosedError("closed")

    async def audio(self) -> AsyncGenerator[bytes]:
        for piece in self._pieces:
            self._check()
            yield piece
        await self._closed.wait()
        self._check()

    async def stop_listening(self) -> None:
        self._check()
        self.sent.append("listening ended")

    async def _end(self, message: str) -> None:
        self._check()
        self.sent.append(message)
        self.close()

    async def play_notice(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        self._check()
        self.sent.append("notice")
        if self.noticing is not None:
            self.noticing.entered.set()
            await self.noticing.open.wait()
        if self.notice_result is not PlaybackResult.PLAYED:
            self.close()
        self.sent.append("notice ended")
        return self.notice_result

    async def play(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        self._check()
        try:
            if self.playing is not None:
                self.playing.entered.set()
                await self.playing.open.wait()
            self.played.append(pcm)
            await self._end("reply")
            return self.result
        except asyncio.CancelledError:
            self.sent.append("audio-stop")
            raise

    async def end_quietly(self) -> None:
        await self._end("quiet")

    async def fail(self) -> None:
        self._check()
        if self.failing is not None:
            self.failing.entered.set()
            await self.failing.open.wait()
        await self._end("error")

    async def wait_closed(self) -> None:
        await self._closed.wait()


class Search:
    """A tool that waits if it is told to."""

    definition = ToolDefinition("web__search", "Searches the web.", {"type": "object"})

    def __init__(self) -> None:
        self.pause: Pause | None = None

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult:
        if self.pause is not None:
            self.pause.entered.set()
            await self.pause.open.wait()
        return ToolResult("It opened on Monday.")

    async def _offer(self) -> list[Tool]:
        return [self]

    @property
    def access(self) -> ToolAccess:
        return ToolAccess(
            self._offer, lambda _: GenerationPolicy("Use the tool."), VOICE_AFTER_TOOLS
        )


class Voice:
    """The pipeline with its worker, and everything it uses."""

    def __init__(
        self,
        provider: ScriptedProvider | None = None,
        max_conversations: int = 9,
        tool: "Search | None" = None,
    ):
        self.stt, self.tts = ScriptedSpeech(), ScriptedSpeech()
        self.stt.understood = "What time is it?"
        self.records: list[VoiceTurnRecord] = []
        self.conversations = InMemoryConversationStore(max_conversations=max_conversations)
        engine = AgentEngine(
            PhraseRouter(PHRASES),
            SkillRegistry([DateTimeSkill(ZoneInfo("Europe/Luxembourg"))]),
            self.conversations,
            provider=provider,
            generation=GenerationPolicy("Be brief."),
            tool_access=tool and tool.access,
        )
        self.trace = VoiceTrace()
        self.create_detector: Callable[[], LoudnessDetector] = LoudnessDetector
        self.tuning = VoiceTuning(
            lambda: self.create_detector(),
            frozenset({"en", "it", "es"}),
            min_language_probability=0.85,
        )
        self.pipeline = VoicePipeline(
            ["donkey", "mule"],
            lambda: self.tuning,
            self.stt,
            self.tts,
            engine,
            self.conversations.create,
            self._observe,
            [self.trace],
        )
        self.device = self.pipeline._devices["donkey"]

    def _observe(self, record: VoiceTurnRecord) -> None:
        self.records.append(record)
        log_voice_turn(record)

    async def ask(self, *pieces: bytes) -> Request:
        """Make a request, and wait until its turn was recorded."""
        request = Request(*pieces)
        count = len(self.records)
        self.pipeline.accept(request)
        await eventually(lambda: len(self.records) > count)
        return request

    @property
    def last(self) -> VoiceTurnRecord:
        return self.records[-1]


@asynccontextmanager
async def serving(voice: Voice) -> AsyncGenerator[Voice]:
    supervisor = TaskSupervisor(restart_delay=0.2)
    supervisor.start("voice", lambda: voice.pipeline.run("donkey"))
    await eventually(lambda: voice.device.accepting)
    try:
        yield voice
    finally:
        await voice.pipeline.stop()
        assert await supervisor.stop()


def model(*pieces: str, reason: str = "stop") -> ScriptedProvider:
    return ScriptedProvider(
        InferenceStarted("test", "model"),
        *(TextDelta(piece) for piece in pieces),
        InferenceFinished(reason),  # type: ignore[arg-type]
    )


# A turn


async def test_time_is_spoken_without_a_model(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    async with serving(Voice()) as voice:
        request = await voice.ask()
    assert request.sent == ["listening ended", "reply"]
    [(text, language)] = voice.tts.requested
    assert text.startswith("It's ")
    assert language == "en"
    assert request.played == [b"".join(voice.tts.pieces)]
    record = voice.last
    assert (record.outcome, record.playback, record.language) == ("answered", "played", "en")
    assert [stage.name for stage in record.stages] == [
        "listening",
        "stt",
        "run",
        "tts",
        "playback",
    ]
    assert record.run_id
    assert record.speech_seconds == pytest.approx(1.5)
    assert record.response_seconds is not None
    log = caplog.text
    assert "stt_s=" in log
    assert "What time" not in log
    assert text not in log
    assert text not in repr(record)


# A tool


def searching(*answer: str) -> RoundsProvider:
    started, finished = InferenceStarted("test", "model"), InferenceFinished("stop")
    call = ToolCall("call_1", "web__search", {"query": "bridge"})
    return RoundsProvider(
        [started, call, finished],
        [started, *(TextDelta(piece) for piece in answer), finished],
    )


@pytest.mark.parametrize("language", ["en", "it", "es"])
async def test_a_tool_is_announced_before_the_answer(language: str) -> None:
    async with serving(Voice(searching("On Monday."), tool=Search())) as voice:
        voice.stt.understood, voice.stt.language = "Has the bridge opened?", language
        request = await voice.ask()
    assert request.sent == ["listening ended", "notice", "notice ended", "reply"]
    assert voice.tts.requested == [(NOTICES[language], language), ("On Monday.", language)]
    assert (voice.last.outcome, voice.last.notice) == ("answered", "played")


async def test_the_answer_waits_for_the_end_of_the_notice() -> None:
    async with serving(Voice(searching("On Monday."), tool=Search())) as voice:
        voice.stt.understood = "Has the bridge opened?"
        request = Request()
        request.noticing = Pause()
        voice.pipeline.accept(request)
        await request.noticing.entered.wait()
        await asyncio.sleep(0.05)
        assert request.sent == ["listening ended", "notice"]
        request.noticing.open.set()
        await eventually(lambda: voice.records)
    assert request.sent[2:] == ["notice ended", "reply"]


@pytest.mark.parametrize("result", [PlaybackResult.CUT, PlaybackResult.UNCONFIRMED])
async def test_interrupting_the_notice_ends_the_search(result: PlaybackResult) -> None:
    tool = Search()
    tool.pause = Pause()
    provider = searching("On Monday.")
    async with serving(Voice(provider, tool=tool)) as voice:
        voice.stt.understood = "Has the bridge opened?"
        request = Request()
        request.notice_result = result
        voice.pipeline.accept(request)
        await eventually(lambda: voice.records)
        assert request.played == []
        assert len(provider.requests) == 1
        assert (voice.last.outcome, voice.last.notice) == ("disconnected", result.value)
        voice.stt.understood = "What time is it?"
        assert (await voice.ask()).sent[-1] == "reply"


async def test_a_newer_request_ends_the_notice_and_the_search() -> None:
    tool = Search()
    tool.pause = Pause()
    async with serving(Voice(searching("On Monday."), tool=tool)) as voice:
        voice.stt.understood = "Has the bridge opened?"
        request = Request()
        request.noticing = Pause()
        voice.pipeline.accept(request)
        await request.noticing.entered.wait()
        voice.stt.understood = "What time is it?"
        request.close()
        assert (await voice.ask()).sent[-1] == "reply"
    assert [record.outcome for record in voice.records] == ["superseded", "answered"]
    assert request.sent == ["listening ended", "notice"]


class SilentNotice(ScriptedSpeech):
    async def synthesize(
        self, text: str, language: str, voice: str | None = None
    ) -> AsyncGenerator[bytes]:
        if text == NOTICES[language]:
            raise SpeechError("unavailable")
        async for piece in super().synthesize(text, language, voice):
            yield piece


async def test_the_answer_comes_without_the_notice_if_that_fails() -> None:
    voice = Voice(searching("On Monday."), tool=Search())
    voice.tts = voice.pipeline._tts = SilentNotice()
    async with serving(voice):
        voice.stt.understood = "Has the bridge opened?"
        request = await voice.ask()
    assert request.sent == ["listening ended", "reply"]
    assert (voice.last.outcome, voice.last.notice) == ("answered", "none")


async def test_a_tool_that_takes_too_long_ends_with_the_tone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(module, "_DEADLINE", 0.3)
    tool = Search()
    tool.pause = Pause()
    async with serving(Voice(searching("On Monday."), tool=tool)) as voice:
        voice.stt.understood = "Has the bridge opened?"
        request = Request()
        request.noticing = Pause()
        voice.pipeline.accept(request)
        await asyncio.sleep(0.5)
        # The tone must not meet the notice.
        assert request.played == []
        request.noticing.open.set()
        await eventually(lambda: voice.records)
    assert request.played == [FAILURE_TONE]
    assert voice.last.failure == "deadline"


async def test_only_the_speech_is_transcribed() -> None:
    async with serving(Voice()) as voice:
        await voice.ask()
    [recording] = voice.stt.recordings
    assert speech(1.5) in recording
    assert len(recording) < len(SPOKEN)


async def test_nothing_said_reaches_no_service() -> None:
    async with serving(Voice()) as voice:
        request = await voice.ask(silence(6))
        assert (request.sent, voice.last.outcome) == (["quiet"], "no_speech")
        assert (voice.last.failed_stage, voice.last.failure) == ("listening", "no_speech_detected")
    assert voice.stt.recordings == []


@pytest.mark.parametrize(
    ("text", "language", "reason"),
    [("", "en", "no_words"), ("Quelle heure est-il ?", "fr", "language_not_configured")],
)
async def test_not_understood(text: str, language: str, reason: str) -> None:
    async with serving(Voice()) as voice:
        voice.stt.understood, voice.stt.language = text, language
        request = await voice.ask()
    assert request.sent == ["listening ended", "reply" if text else "quiet"]
    assert request.played == ([FAILURE_TONE] if text else [])
    assert voice.last.failure_tone == ("played" if text else "none")
    assert (voice.last.outcome, voice.last.failed_stage) == ("not_understood", "stt")
    assert voice.last.failure == reason
    assert voice.last.stages[1].outcome == "rejected"
    assert voice.last.language == ("en" if language == "en" else "other")
    assert voice.tts.requested == []


@pytest.mark.parametrize(("probability", "answered"), [(0.79, False), (0.94, True)])
async def test_invented_words_are_not_answered(probability: float, answered: bool) -> None:
    """After a wake word alone, Whisper invents a sentence, but is unsure of its language."""
    provider = model("You are welcome.")
    async with serving(Voice(provider)) as voice:
        voice.stt.understood = "Thank you."
        voice.stt.language_probability = probability
        request = await voice.ask(silence(0.8) + speech(0.78) + silence(5))
    assert request.sent == ["listening ended", "reply" if answered else "quiet"]
    assert voice.last.outcome == ("answered" if answered else "not_understood")
    assert voice.last.language_probability == probability
    assert len(provider.requests) == answered


async def test_language_probabilities_are_recorded_and_decide_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Also of a rejected turn, which needs the evidence most."""
    async with serving(Voice()) as voice:
        voice.stt.language_probabilities = {"nl": 0.5, "en": 0.45, "it": 0.05}
        for probability, outcome in (
            (0.84, "not_understood"),
            (0.85, "answered"),
            (None, "answered"),
        ):
            voice.stt.language_probability = probability
            await voice.ask()
            found = voice.last.language_probabilities
            assert voice.last.outcome == outcome
            assert found is not None
            assert found.top == {"nl": 0.5, "en": 0.45, "it": 0.05}
            assert found.configured == {"en": 0.45, "es": None, "it": 0.05}
        voice.stt.language_probabilities = None
        await voice.ask()
        assert (voice.last.outcome, voice.last.language_probabilities) == ("answered", None)


async def test_uncertain_language_is_audible_if_speech_went_on() -> None:
    """After the lead-in, it was hardly the wake sound, so somebody waits for an answer."""
    async with serving(Voice()) as voice:
        voice.stt.language_probability = 0.6
        request = await voice.ask()
        assert request.played == [FAILURE_TONE]
        assert not voice.last.only_lead_in
        request = await voice.ask(silence(0.8) + speech(0.78) + silence(5))
        assert request.sent == ["listening ended", "quiet"]
        assert voice.last.only_lead_in
    assert voice.last.failure == "language_uncertain"
    assert voice.last.min_language_probability == 0.85


async def test_failure_of_the_run_is_spoken() -> None:
    provider = ScriptedProvider(InferenceError("unavailable"))
    async with serving(Voice(provider)) as voice:
        voice.stt.understood = "Tell me a story"
        request = await voice.ask()
    assert request.sent[-1] == "reply"
    assert voice.tts.requested == [("The language model is not available.", "en")]
    assert (voice.last.outcome, voice.last.failure) == ("failure_spoken", "model_unavailable")


@pytest.mark.parametrize("result", PlaybackResult)
async def test_unsupported_request_is_no_answer_however_it_was_played(
    result: PlaybackResult,
) -> None:
    async with serving(Voice()) as voice:
        voice.stt.understood = "Tell me a story"
        request = Request()
        request.result = result
        voice.pipeline.accept(request)
        await eventually(lambda: len(voice.records) == 1)
    assert request.sent == ["listening ended", "reply"]
    assert voice.tts.requested == [(FIXED_REPLIES["en"]["unsupported"], "en")]
    record = voice.last
    assert (record.outcome, record.playback) == ("failure_spoken", result.value)
    assert (record.failed_stage, record.failure) == ("run", "unsupported")
    assert [stage.outcome for stage in record.stages if stage.name == "run"] == ["rejected"]


async def test_failing_services_and_detector() -> None:
    async with serving(Voice()) as voice:
        voice.stt.error = "unavailable"
        assert (await voice.ask()).played == [FAILURE_TONE]
        assert voice.last.outcome == "failed"
        assert [(s.name, s.outcome) for s in voice.last.stages[1:]] == [
            ("stt", "failed"),
            ("tone", "completed"),
        ]
        assert (voice.last.failed_stage, voice.last.failure) == ("stt", "unavailable")
        voice.stt.error, voice.tts.error = None, "busy"
        assert (await voice.ask()).played == [FAILURE_TONE]
        assert (voice.last.failed_stage, voice.last.failure) == ("tts", "busy")
        voice.tts.error = None
        voice.create_detector = lambda: LoudnessDetector(fails=True)
        assert (await voice.ask()).sent == ["error"]
        assert (voice.last.failed_stage, voice.last.failure) == ("listening", "internal_error")
        voice.create_detector = LoudnessDetector
        assert (await voice.ask()).sent[-1] == "reply"  # Each failure ended one turn only.


async def test_deadline_spans_everything_before_the_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(module, "_DEADLINE", 0.1)
    async with serving(Voice()) as voice:
        voice.tts.pause = Pause()
        request = await voice.ask()
    assert request.played == [FAILURE_TONE]
    assert (voice.last.failed_stage, voice.last.failure) == ("tts", "deadline")
    assert voice.last.stages[-2].outcome == "failed"
    assert voice.tts.active == 0


@pytest.mark.parametrize("length", [MAX_SPOKEN_CHARACTERS, MAX_SPOKEN_CHARACTERS + 1])
async def test_reply_is_never_cut(length: int) -> None:
    answer = "a" * length
    async with serving(Voice(model(answer))) as voice:
        voice.stt.understood = "Tell me a story"
        request = await voice.ask()
        assert voice.device.conversation is not None
        lease = voice.conversations.claim(voice.device.conversation)
        assert [turn.assistant for turn in lease.history] == [answer]
        lease.release()
    if length <= MAX_SPOKEN_CHARACTERS:
        assert voice.tts.requested == [(answer, "en")]
        assert request.sent[-1] == "reply"
    else:
        assert voice.tts.requested == [(TOO_LONG["en"], "en")]
        assert (voice.last.outcome, voice.last.failure) == ("failure_spoken", "reply_too_long")


def test_fixed_replies_exist_and_fit() -> None:
    assert set(FIXED_REPLIES) == {"en", "it", "es"}
    for replies in FIXED_REPLIES.values():
        assert set(replies) == {*get_args(FailureCode), "unsupported"}
        assert all(0 < len(text) <= MAX_SPOKEN_CHARACTERS for text in replies.values())


# Languages


async def test_switching_languages_in_one_conversation() -> None:
    provider = model("Yes.")
    async with serving(Voice(provider)) as voice:
        voice.pipeline._engine._generation = _VOICE_GENERATION
        turns = [
            ("en", "What time is it?", "Tell me a story", "It is ", "English"),
            ("it", "Che ore sono?", "Raccontami una storia", "Sono le ", "Italian"),
            ("es", "¿Qué hora es?", "Cuéntame una historia", "Son las ", "Spanish"),
            ("en", "What time is it?", "And then?", "It is ", "English"),
        ]
        names = {turn[4] for turn in turns}
        for language, time_question, question, _, name in turns:
            voice.stt.language, voice.stt.understood = language, time_question
            await voice.ask()
            voice.stt.understood = question
            await voice.ask()
            assert [said for _, said in voice.tts.requested[-2:]] == [language] * 2
            prompt = provider.requests[-1].messages[0].content
            assert f"Answer in {name}" in prompt
            assert not any(other in prompt for other in names - {name})
        history = [message.content for message in provider.requests[-1].messages]
        assert "Raccontami una storia" in history
        assert len(provider.requests) == 4  # The time needs no model.


async def test_the_spoken_wording_is_heard_and_the_written_one_remembered() -> None:
    async with serving(Voice(model("Yes."))) as voice:
        voice.trace.start()
        voice.stt.understood, voice.stt.language = "Che ore sono?", "it"
        await voice.ask()
        # The model has only one wording, which is spoken as it is.
        voice.stt.understood = "Raccontami una storia"
        await voice.ask()
        conversation = voice.device.conversation
        assert conversation is not None
        lease = voice.conversations.claim(conversation)
        lease.release()
        turns = voice.trace.state().turns
    (time, language), model_answer = voice.tts.requested
    assert language == "it"
    assert not any(character.isdigit() for character in time)
    assert model_answer == ("Yes.", "it")
    written = [turn.assistant for turn in lease.history]
    assert re.fullmatch(r"Sono le \d\d:\d\d\.|È l'una( e \d+)?\.", written[0])
    assert written[1] == "Yes."
    # Diagnostics show what was sent to the synthesis.
    assert [turn.texts["reply"] for turn in turns] == ["Yes.", time]


async def test_phrase_decides_the_language_of_a_skill() -> None:
    """Whisper may take a short Italian question for Spanish."""
    async with serving(Voice()) as voice:
        voice.stt.understood, voice.stt.language = "Che giorno è oggi?", "es"
        await voice.ask()
    [(text, language)] = voice.tts.requested
    assert text.startswith("Oggi è ")
    assert language == "it"
    assert voice.last.language == "es"
    # The voice follows the answer, and not what was detected.
    assert (voice.last.reply_language, voice.last.reply_voice) == ("it", "voice-it")


@pytest.mark.parametrize("language", ["en", "it", "es"])
async def test_fixed_replies_use_the_language_of_the_turn(language: str) -> None:
    cases: list[tuple[ScriptedProvider | None, FixedReply]] = [
        (None, "unsupported"),
        (ScriptedProvider(InferenceError("busy")), "model_busy"),
    ]
    for provider, reply in cases:
        async with serving(Voice(provider)) as voice:
            voice.stt.understood, voice.stt.language = "Bla bla", language
            await voice.ask()
        assert voice.tts.requested == [(FIXED_REPLIES[language][reply], language)]


# The live trace


async def test_trace_shows_each_stage_with_its_text() -> None:
    async with serving(Voice(model("Once upon a time."))) as voice:
        await voice.ask()  # Before the trace, so it is not part of it.
        voice.trace.start()
        voice.stt.understood = "Tell me a story"
        await voice.ask()
        state = voice.trace.state()
    [turn] = state.turns
    assert not turn.running
    assert turn.record == voice.last
    assert (turn.record.provider, turn.record.model, turn.record.skill) == ("test", "model", None)
    assert turn.record.wake_word == "alexa"
    assert turn.texts == {
        "transcript": "Tell me a story",
        "detected_language": "en",
        "submitted": "Tell me a story",
        "reply": "Once upon a time.",
    }
    assert "story" not in repr(state) + repr(voice.records)


async def test_trace_shows_what_was_rejected_and_only_there(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    async with serving(Voice()) as voice:
        voice.trace.start()
        voice.stt.understood, voice.stt.language = "Quelle heure est-il ?", "fr"
        await voice.ask()
        [turn] = voice.trace.state().turns
    assert turn.texts == {"transcript": "Quelle heure est-il ?", "detected_language": "fr"}
    assert "reason=language_not_configured" in caplog.text
    assert f"turn={turn.record.turn_id}" in caplog.text
    assert "Quelle" not in caplog.text


async def test_stopped_trace_takes_nothing_from_a_running_turn() -> None:
    async with serving(Voice()) as voice:
        voice.trace.start()
        voice.tts.pause = pause = Pause()
        request = Request()
        voice.pipeline.accept(request)
        await asyncio.wait_for(pause.entered.wait(), 3)
        [turn] = voice.trace.state().turns
        assert (turn.running, turn.stage, turn.decided) == (True, "tts", False)
        assert turn.texts["submitted"] == "What time is it?"
        assert voice.device.turn is not None
        [kept] = voice.device.turn.contents
        voice.trace.stop()
        assert voice.trace.state().turns == ()
        voice.trace.start()  # A new one, which the old turn is no part of.
        pause.open.set()
        await eventually(lambda: voice.records)
        assert voice.trace.state().turns == ()
        assert isinstance(kept, TurnTrace) and kept._texts == {}
    assert voice.last.outcome == "answered"


async def test_trace_is_bounded_and_ends_by_itself() -> None:
    trace = VoiceTrace(seconds=0.05)
    voice = Voice()
    voice.pipeline._sinks = [trace]
    trace.start()
    voice.device.accepting = True
    for _ in range(MAX_TURNS + 5):
        voice.pipeline.accept(Request())
    assert len(trace.state().turns) == MAX_TURNS
    assert trace.state().turns[1].record.failure == "newer_request"
    await eventually(lambda: not trace.state().active)
    assert trace.state().turns == ()
    assert not trace._turns


async def test_failing_sink_disturbs_no_turn(caplog: pytest.LogCaptureFixture) -> None:
    class Failing:
        def __init__(self, step: str) -> None:
            self.step = step

        def begin(self, _: object) -> "Failing":
            return self._fail_at("begin")

        def note(self, _: object, text: str) -> None:
            self._fail_at("note", text)

        def finish(self, _: object) -> None:
            self._fail_at("finish")

        def _fail_at(self, step: str, text: str = "") -> "Failing":
            if step == self.step:
                raise RuntimeError(f"defect {text}")
            return self

    voice = Voice()
    voice.pipeline._sinks = [Failing("begin"), Failing("note"), Failing("finish"), voice.trace]
    async with serving(voice):
        voice.trace.start()
        assert (await voice.ask()).sent[-1] == "reply"
        [turn] = voice.trace.state().turns
        assert turn.texts["transcript"] == "What time is it?"
    assert voice.last.outcome == "answered"
    assert "content of a voice turn failed: RuntimeError" in caplog.text
    assert "What time" not in caplog.text


def test_failure_tone_is_short_and_begins_and_ends_silently() -> None:
    seconds = len(FAILURE_TONE) / TONE_FORMAT.bytes_per_second
    assert 0.3 < seconds < 0.6
    assert FAILURE_TONE[:2] == FAILURE_TONE[-2:] == bytes(2)


# Conversations


async def test_follow_up_and_new_conversations(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = model("Yes.")
    async with serving(Voice(provider, max_conversations=1)) as voice:
        voice.stt.understood = "Tell me a story"
        await voice.ask()
        first = voice.device.conversation
        await voice.ask()
        assert voice.device.conversation == first
        assert len(provider.requests[1].messages) == len(provider.requests[0].messages) + 2

        voice.conversations.create()  # Discards the one of the device.
        assert (await voice.ask()).sent[-1] == "reply"
        second = voice.device.conversation
        assert second != first

        monkeypatch.setattr(module, "_CONVERSATION_IDLE_SECONDS", 0.0)
        await voice.ask()
        assert voice.device.conversation != second


async def test_busy_conversation_is_not_replaced() -> None:
    async with serving(Voice()) as voice:
        await voice.ask()
        conversation = voice.device.conversation
        assert conversation is not None
        lease = voice.conversations.claim(conversation)
        assert (await voice.ask()).played == [FAILURE_TONE]
        assert voice.last.failure == "conversation_busy"
        assert voice.device.conversation == conversation
        lease.release()


# Obsolete turns


@pytest.mark.parametrize("stage", ["stt", "tts"])
async def test_newer_request_replaces_a_turn(stage: str) -> None:
    async with serving(Voice()) as voice:
        service = voice.stt if stage == "stt" else voice.tts
        service.pause = pause = Pause()
        first, second = Request(), Request()
        voice.pipeline.accept(first)
        await asyncio.wait_for(pause.entered.wait(), 3)
        first.close()  # As the session does before it hands over the next one.
        voice.pipeline.accept(second)
        service.pause = None
        await eventually(lambda: len(voice.records) == 2)
        assert [record.outcome for record in voice.records] == ["superseded", "answered"]
        assert first.sent == ["listening ended"]  # And no tone.
        ended = voice.records[0]
        assert (ended.failed_stage, ended.failure) == (stage, "newer_request")
        assert ended.stages[-1].outcome == "interrupted"
        assert second.sent[-1] == "reply"


async def test_interrupted_reply_counts_as_answered() -> None:
    async with serving(Voice()) as voice:
        request, following = Request(), Request()
        request.playing, request.result = Pause(), PlaybackResult.CUT
        voice.pipeline.accept(request)
        await asyncio.wait_for(request.playing.entered.wait(), 3)
        request.playing.open.set()
        voice.pipeline.accept(following)
        await eventually(lambda: len(voice.records) == 2)
        assert [(r.outcome, r.playback) for r in voice.records] == [
            ("answered", "cut"),
            ("answered", "played"),
        ]
        assert request.played != [FAILURE_TONE]
        assert voice.records[0].stages[-1].outcome == "interrupted"


async def test_interrupted_failure_tone_ends_the_turn() -> None:
    async with serving(Voice()) as voice:
        voice.stt.error = "unavailable"
        request, following = Request(), Request()
        request.playing = Pause()
        voice.pipeline.accept(request)
        await asyncio.wait_for(request.playing.entered.wait(), 3)
        voice.stt.error = None
        request.close()
        voice.pipeline.accept(following)
        await eventually(lambda: len(voice.records) == 2)
    assert request.sent == ["listening ended", "audio-stop"]
    first = voice.records[0]
    assert (first.outcome, first.failure, first.failure_tone) == (
        "failed",
        "unavailable",
        "unconfirmed",
    )
    assert following.sent[-1] == "reply"


async def test_lost_connection_ends_the_turn() -> None:
    async with serving(Voice()) as voice:
        voice.stt.pause = Pause()
        request = Request()
        voice.pipeline.accept(request)
        await asyncio.wait_for(voice.stt.pause.entered.wait(), 3)
        request.close()
        await eventually(lambda: voice.records)
        assert voice.last.outcome == "disconnected"
        assert (voice.last.failed_stage, voice.last.failure) == ("stt", "request_closed")
        assert request.played == []
        assert voice.stt.active == 0


# Failing closed


class Stubborn(ScriptedSpeech):
    """Ignores its cancellation until it is released."""

    def __init__(self) -> None:
        super().__init__()
        self.understood = "What time is it?"
        self.entered, self.release = asyncio.Event(), asyncio.Event()

    async def _work(self) -> None:
        self.entered.set()
        while not self.release.is_set():
            try:
                await self.release.wait()
            except asyncio.CancelledError:
                pass


async def block(voice: Voice) -> Stubborn:
    """Let a turn ignore its cancellation."""
    stubborn = Stubborn()
    voice.pipeline._stt = stubborn
    request = Request()
    voice.pipeline.accept(request)
    await asyncio.wait_for(stubborn.entered.wait(), 3)
    request.close()
    return stubborn


async def test_device_is_blocked_until_the_old_turn_has_ended(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(module, "_END_TIMEOUT", 0.1)
    async with serving(Voice()) as voice:
        stubborn = await block(voice)
        waiting = Request()
        voice.pipeline.accept(waiting)
        await eventually(lambda: waiting.sent == ["error"])  # After the limit.
        assert not voice.device.accepting
        refused = Request()
        voice.pipeline.accept(refused)
        await eventually(lambda: refused.sent == ["error"])
        assert "blocked" in caplog.text
        assert stubborn.active == 1  # Only the old one.
        assert {record.outcome for record in voice.records} == {"blocked"}
        stubborn.release.set()
        await eventually(lambda: voice.device.accepting)
        assert (await voice.ask()).sent[-1] == "reply"


async def test_request_waits_for_a_turn_that_ends_in_time() -> None:
    async with serving(Voice()) as voice:
        stubborn = await block(voice)
        waiting = Request()
        voice.pipeline.accept(waiting)
        await asyncio.sleep(0.05)
        assert waiting.sent == []
        stubborn.release.set()
        await eventually(lambda: waiting.sent[-1:] == ["reply"])


async def test_crashed_worker_refuses_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    async with serving(Voice()) as voice:
        serve = voice.pipeline._serve

        async def crash(*_: object) -> None:
            raise RuntimeError("defect")

        monkeypatch.setattr(voice.pipeline, "_serve", crash)
        voice.pipeline.accept(Request())
        await eventually(lambda: not voice.device.accepting)
        monkeypatch.setattr(voice.pipeline, "_serve", serve)
        refused = Request()
        voice.pipeline.accept(refused)
        await eventually(lambda: refused.sent == ["error"])
        assert not voice.device.accepting  # The restart is still pending.
        await eventually(lambda: voice.device.accepting)
        assert voice.stt.recordings == []  # It was not taken up later.
        assert (await voice.ask()).sent[-1] == "reply"


async def test_worker_waits_for_the_turn_of_a_crashed_one() -> None:
    voice = Voice()
    stubborn = Stubborn()
    voice.pipeline._stt = stubborn
    worker = asyncio.create_task(voice.pipeline.run("donkey"))
    await eventually(lambda: voice.device.accepting)
    voice.pipeline.accept(Request())
    await asyncio.wait_for(stubborn.entered.wait(), 3)
    worker.cancel()  # Leaves its turn, like a crash.
    await asyncio.wait([worker])
    async with asyncio.timeout(3):
        successor = asyncio.create_task(voice.pipeline.run("donkey"))
        await asyncio.sleep(0.05)
        assert not voice.device.accepting
        stubborn.release.set()
        await eventually(lambda: voice.device.accepting)
    assert voice.last.outcome == "answered"  # Its own request was still open.
    assert len(voice.records) == 1
    successor.cancel()
    await asyncio.wait([successor])


async def test_refusals_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_END_TIMEOUT", 0.05)
    async with serving(Voice()) as voice:
        stubborn = await block(voice)
        await eventually(lambda: not voice.device.accepting)
        stuck = Request()
        stuck.failing = Pause()
        voice.pipeline.accept(stuck)
        await asyncio.wait_for(stuck.failing.entered.wait(), 3)
        before = len(asyncio.all_tasks())
        requests = [Request() for _ in range(1000)]
        for request in requests:
            voice.pipeline.accept(request)
        await asyncio.sleep(0)
        assert len(asyncio.all_tasks()) == before
        stuck.failing.open.set()
        await eventually(lambda: voice.device.refusal is None)
        assert [request.sent for request in requests[:-1]] == [[]] * 999
        assert requests[-1].sent == ["error"]
        stubborn.release.set()


# Shutdown


async def test_stop_ends_a_reply_and_accepts_no_more() -> None:
    async with serving(Voice()) as voice:
        request = Request()
        request.playing = Pause()
        voice.pipeline.accept(request)
        await asyncio.wait_for(request.playing.entered.wait(), 3)
        assert await voice.pipeline.stop()
        assert request.sent[-1] == "audio-stop"
        assert (voice.last.outcome, voice.last.playback) == ("stopped", "unconfirmed")
        late = Request()
        voice.pipeline.accept(late)
        await asyncio.sleep(0.02)
        assert late.sent == []
        assert len(voice.records) == 1


async def test_stop_records_the_active_and_the_waiting_turn() -> None:
    async with serving(Voice()) as voice:
        voice.stt.pause = pause = Pause()
        active, waiting = Request(), Request()
        voice.pipeline.accept(active)
        await asyncio.wait_for(pause.entered.wait(), 3)
        voice.pipeline.accept(waiting)
        waiting_id = voice.device.waiting._id if voice.device.waiting else None
        assert await voice.pipeline.stop()
        assert await voice.pipeline.stop()  # Records nothing twice.
        assert [record.outcome for record in voice.records] == ["stopped", "stopped"]
        assert {record.failure for record in voice.records} == {"nexus_stopped"}
        [never_began] = [record for record in voice.records if not record.stages]
        assert (never_began.turn_id, never_began.failed_stage) == (waiting_id, None)
        assert active.sent == ["listening ended"]
        assert waiting.sent == []  # Neither a refusal nor a tone.


async def test_stop_names_a_turn_that_does_not_end(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(module, "_END_TIMEOUT", 0.05)
    voice = Voice()
    worker = asyncio.create_task(voice.pipeline.run("donkey"))
    await eventually(lambda: voice.device.accepting)
    stubborn = await block(voice)
    assert not await voice.pipeline.stop()
    assert "voice-turn:donkey ignored" in caplog.text
    assert (voice.last.outcome, voice.last.cleanup_unknown) == ("stopped", True)
    stubborn.release.set()
    assert await voice.pipeline.stop()
    assert len(voice.records) == 1
    worker.cancel()
    await asyncio.wait([worker])


# Settings


class _PausingRequest(Request):
    """Somebody who stops in the middle of a word until told to go on."""

    def __init__(self) -> None:
        super().__init__()
        self.goes_on = asyncio.Event()

    async def audio(self) -> AsyncGenerator[bytes]:
        yield silence(0.8) + speech(1.5)
        await self.goes_on.wait()
        yield silence(1)


async def test_a_turn_keeps_its_settings_during_a_reload() -> None:
    """Every value is taken once, also those that are used only after listening."""
    async with serving(Voice()) as voice:
        old = voice.tuning
        voice.stt.language_probability = 0.9
        request = _PausingRequest()
        voice.pipeline.accept(request)
        await eventually(lambda: voice.device.turn is not None and voice.device.turn.tuning is old)
        # Would refuse the language, the confidence, and never hear anything.
        voice.tuning = VoiceTuning(
            lambda: LoudnessDetector(fails=True),
            frozenset({"es"}),
            min_language_probability=0.99,
            revision=2,
        )
        request.goes_on.set()
        await eventually(lambda: len(voice.records) == 1)
        assert (voice.last.outcome, voice.last.settings_revision) == ("answered", 1)

        voice.tuning = replace(old, min_language_probability=0.99, revision=3)
        await voice.ask()
        assert (voice.last.outcome, voice.last.settings_revision) == ("not_understood", 3)


async def test_devices_keep_their_own_settings_during_a_reload() -> None:
    async with serving(Voice()) as voice:
        other = asyncio.create_task(voice.pipeline.run("mule"))
        try:
            busy = _PausingRequest()
            voice.pipeline.accept(busy)
            await eventually(lambda: voice.device.turn is not None and voice.device.turn.tuning)
            voice.tuning = replace(voice.tuning, revision=2)
            following = Request()
            following.device_id = "mule"
            voice.pipeline.accept(following)
            await eventually(lambda: len(voice.records) == 1)
            busy.goes_on.set()
            await eventually(lambda: len(voice.records) == 2)
        finally:
            other.cancel()
            await asyncio.wait([other])
    assert [(r.device_id, r.outcome, r.settings_revision) for r in voice.records] == [
        ("mule", "answered", 2),
        ("donkey", "answered", 1),
    ]
