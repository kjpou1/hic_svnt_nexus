"""Voice turns: from a request of a device to its spoken answer.

Each device has one supervised worker, and at most one turn. If it is uncertain whether
earlier work has ended, requests are refused with an error, and no second turn begins.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from hic_svnt_nexus.core.audio import SPEECH_FORMAT
from hic_svnt_nexus.devices.base import PlaybackResult, VoiceRequest, VoiceRequestClosedError
from hic_svnt_nexus.harness.context import (
    ClientId,
    ConversationBusyError,
    ConversationId,
    ConversationNotFoundError,
    RunRequest,
)
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.events import (
    ModelStarted,
    RunCompleted,
    RunFailed,
    RunStarted,
    SkillStarted,
    ToolStarted,
)
from hic_svnt_nexus.harness.policies import Choose, LanguageMode, choose_randomly
from hic_svnt_nexus.voice.content import ContentSink, TextName, TurnContent, TurnProgress
from hic_svnt_nexus.voice.listening import Heard, listen
from hic_svnt_nexus.voice.models import (
    Playback,
    StageName,
    StageOutcome,
    StageRecord,
    TurnOutcome,
    VoiceTurnObserver,
    VoiceTurnRecord,
)
from hic_svnt_nexus.voice.policies import (
    VoiceMode,
    VoicePolicies,
    speak_with_default_voices,
)
from hic_svnt_nexus.voice.speech import (
    LanguageProbabilities,
    SpeechError,
    SpeechToText,
    TextToSpeech,
    Transcript,
    collect_speech,
)
from hic_svnt_nexus.voice.texts import FIXED_REPLIES, NOTICES, TOO_LONG
from hic_svnt_nexus.voice.tone import FAILURE_TONE, TONE_FORMAT
from hic_svnt_nexus.voice.tuning import VoiceTuning

_LOGGER = logging.getLogger(__name__)

MAX_SPOKEN_CHARACTERS = 300
"""Instead of a longer reply, Nexus says that it is too long. It is never cut silently."""

# From the last speech until the reply. The device gives up after 30 s.
_DEADLINE = 25.0
# How long a cancelled turn may take to end.
_END_TIMEOUT = 5.0
_REFUSAL_TIMEOUT = 5.0
_CONVERSATION_IDLE_SECONDS = 300.0
# In the measurements, there were 18 to 22 characters in each second.
_MAX_CHARACTERS_PER_SECOND = 40

_PLAYBACK: dict[PlaybackResult, Playback] = {
    PlaybackResult.PLAYED: "played",
    PlaybackResult.CUT: "cut",
    PlaybackResult.UNCONFIRMED: "unconfirmed",
}
_PLAYBACK_STAGE: dict[PlaybackResult, StageOutcome] = {
    PlaybackResult.PLAYED: "completed",
    PlaybackResult.CUT: "interrupted",
    PlaybackResult.UNCONFIRMED: "failed",
}
# Why a turn ended that did not decide it itself.
_ENDED_BY: dict[TurnOutcome, str] = {
    "superseded": "newer_request",
    "disconnected": "request_closed",
    "stopped": "nexus_stopped",
    "blocked": "earlier_turn_unfinished",
    "failed": "internal_error",
}


@contextmanager
def _isolated() -> Generator[None]:
    """Observing a turn must not end it. The log gets no details, which may hold text."""
    try:
        yield
    except Exception as err:  # noqa: BLE001
        _LOGGER.error("Observing the content of a voice turn failed: %s", type(err).__name__)


class _TurnFailure(Exception):
    """An expected way for a turn to end without an answer, with a fixed code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _NothingToAnswer(_TurnFailure):
    """Nothing failed, but there is nothing to answer.

    ``audible`` if somebody has probably spoken, and should not be left waiting.
    """

    def __init__(self, code: str, outcome: TurnOutcome, *, audible: bool) -> None:
        super().__init__(code)
        self.outcome: TurnOutcome = outcome
        self.audible = audible


class _Turn:
    """What is known about one turn so far."""

    def __init__(self, request: VoiceRequest, sinks: Sequence[ContentSink]) -> None:
        self.request = request
        self.outcome: TurnOutcome | None = None
        self.failed_stage: StageName | None = None
        self.failure: str | None = None
        self.run_id: str | None = None
        self.tuning: VoiceTuning | None = None
        self.language: str | None = None
        self.language_probability: float | None = None
        self.language_probabilities: LanguageProbabilities | None = None
        self.heard: Heard | None = None
        self.reply_seconds: float | None = None
        self.reply_characters: int | None = None
        self.reply_language: str | None = None
        self.reply_voice: str | None = None
        self.reply_gain_db: float | None = None
        self.voice_policy: VoiceMode | None = None
        self.skill: str | None = None
        self.language_policy: LanguageMode | None = None
        self.provider: str | None = None
        self.model: str | None = None
        self.playback: Playback = "none"
        self.notice: Playback = "none"
        # While it runs, nothing else may be played.
        self.notice_task: asyncio.Task[None] | None = None
        self.failure_tone: Playback = "none"
        self.response_seconds: float | None = None
        self._id = uuid4().hex
        self._started_at = datetime.now(UTC)
        self._began = time.monotonic()
        self._stage: StageName | None = None
        self._stages: list[StageRecord] = []
        self.contents: list[TurnContent] = []
        for sink in sinks:
            with _isolated():
                if (content := sink.begin(self._describe)) is not None:
                    self.contents.append(content)

    @contextmanager
    def stage(self, name: StageName) -> Generator[None]:
        self._stage = name
        began = time.monotonic()
        # Whoever knows better than this corrects it with ``mark``.
        outcome: StageOutcome = "interrupted"
        try:
            yield
            outcome = "completed"
        finally:
            seconds = time.monotonic() - began
            self._stages.append(StageRecord(name, began - self._began, seconds, outcome))

    def mark(self, outcome: StageOutcome) -> None:
        """Correct the outcome of the latest stage, which has ended."""
        self._stages[-1] = replace(self._stages[-1], outcome=outcome)

    def fail(self, code: str, outcome: TurnOutcome = "failed") -> None:
        self.outcome, self.failed_stage, self.failure = outcome, self._stage, code
        if self._stages:
            self.mark("failed" if outcome == "failed" else "rejected")

    async def wait_for_notice(self) -> None:
        """Unlike awaiting the task, this does not cancel it if the time is over."""
        if self.notice_task is not None:
            await asyncio.wait([self.notice_task])

    def note(self, name: TextName, text: str) -> None:
        """Leave text for the sinks that take part. It is kept nowhere else."""
        for content in self.contents:
            with _isolated():
                content.note(name, text)

    def finish(self, record: VoiceTurnRecord) -> None:
        for content in self.contents:
            with _isolated():
                content.finish(record)

    @property
    def only_lead_in(self) -> bool:
        """Whether nothing followed what may have been only the wake sound."""
        heard, tuning = self.heard, self.tuning
        if heard is None or heard.speech_ended is None or tuning is None:
            return False
        return round(heard.speech_ended * 1000) <= tuning.limits.lead_in

    def _describe(self) -> TurnProgress:
        return TurnProgress(self.record("stopped"), self._stage, self.outcome is not None)

    def record(self, otherwise: TurnOutcome, cleanup_unknown: bool = False) -> VoiceTurnRecord:
        """Describe the turn, which ended as ``otherwise`` if it does not know itself."""
        heard = self.heard
        speech: float | None = None
        if heard and heard.speech_began is not None and heard.speech_ended is not None:
            speech = heard.speech_ended - heard.speech_began
        characters, seconds = self.reply_characters, self.reply_seconds
        failed_stage, failure = self.failed_stage, self.failure
        if self.outcome is None and failure is None:
            failed_stage, failure = self._stage, _ENDED_BY.get(otherwise)
        return VoiceTurnRecord(
            turn_id=self._id,
            device_id=self.request.device_id,
            started_at=self._started_at,
            seconds=time.monotonic() - self._began,
            outcome=self.outcome or otherwise,
            wake_word=self.request.wake_word,
            failed_stage=failed_stage,
            failure=failure,
            run_id=self.run_id,
            settings_revision=self.tuning.revision if self.tuning else None,
            settings=self.tuning.values if self.tuning else None,
            language=self.language,
            language_probability=self.language_probability,
            language_probabilities=self.language_probabilities,
            min_language_probability=(
                self.tuning.min_language_probability if self.tuning else None
            ),
            skill=self.skill,
            language_policy=self.language_policy,
            provider=self.provider,
            model=self.model,
            stages=tuple(self._stages),
            listening_ended=heard.reason if heard else None,
            listened_seconds=heard.listened if heard else None,
            speech_began_seconds=heard.speech_began if heard else None,
            speech_seconds=speech,
            only_lead_in=self.only_lead_in,
            recording_seconds=(
                len(heard.recording) / SPEECH_FORMAT.bytes_per_second if heard else None
            ),
            speech_share=heard.speech_share if heard else None,
            reply_language=self.reply_language,
            reply_voice=self.reply_voice,
            reply_gain_db=self.reply_gain_db,
            voice_policy=self.voice_policy,
            reply_seconds=seconds,
            reply_characters=characters,
            playback=self.playback,
            notice=self.notice,
            failure_tone=self.failure_tone,
            suspiciously_short=bool(
                characters and seconds and characters / seconds > _MAX_CHARACTERS_PER_SECOND
            ),
            response_seconds=self.response_seconds,
            cleanup_unknown=cleanup_unknown,
        )


class _Device:
    """The state of one device. It outlives a crash of its worker."""

    def __init__(self) -> None:
        self.accepting = False
        self.waiting: _Turn | None = None
        self.arrived = asyncio.Event()
        # Until it was recorded.
        self.turn: _Turn | None = None
        # Until it has really ended.
        self.task: asyncio.Task[None] | None = None
        self.refusing: VoiceRequest | None = None
        self.refusal: asyncio.Task[None] | None = None
        self.conversation: ConversationId | None = None
        self.conversation_used = 0.0


class VoicePipeline:
    """Answers the voice requests of all devices.

    ``accept`` receives the requests, and ``run`` is the worker of one device, for a
    supervisor. Call ``stop`` while the devices are still connected.
    """

    def __init__(
        self,
        device_ids: Iterable[str],
        current_tuning: Callable[[], VoiceTuning],
        stt: SpeechToText,
        tts: TextToSpeech,
        engine: AgentEngine,
        create_conversation: Callable[[], ConversationId],
        observer: VoiceTurnObserver,
        sinks: Sequence[ContentSink] = (),
        voice_policies: VoicePolicies = speak_with_default_voices,
        choose: Choose = choose_randomly,
    ) -> None:
        self._devices = {device_id: _Device() for device_id in device_ids}
        self._current_tuning = current_tuning
        self._stt = stt
        self._tts = tts
        self._engine = engine
        self._create_conversation = create_conversation
        self._observer = observer
        self._sinks = sinks
        self._voice_policies = voice_policies
        self._choose = choose
        self._stopping = False

    # Requests

    def accept(self, request: VoiceRequest) -> None:
        """Take or refuse a request, without waiting; a ``VoiceRequestHandler``."""
        if self._stopping:
            return
        device = self._devices[request.device_id]
        turn = _Turn(request, self._sinks)
        if not device.accepting:
            self._refuse(device, turn)
            return
        if device.waiting is not None:
            self._report(device.waiting, "superseded")
        device.waiting = turn
        device.arrived.set()

    def _close(self, device: _Device) -> None:
        """Refuse everything from now on, beginning with the request that waits.

        While Nexus stops, that one is only recorded: its device gets no sign.
        """
        device.accepting = False
        waiting, device.waiting = device.waiting, None
        if waiting is None:
            return
        if self._stopping:
            self._report(waiting, "stopped")
        else:
            self._refuse(device, waiting)

    def _refuse(self, device: _Device, turn: _Turn) -> None:
        self._report(turn, "blocked")
        request = turn.request
        # The session has closed the one that may still be here, so it needs no answer.
        device.refusing = request
        if device.refusal is None:
            device.refusal = asyncio.create_task(
                self._send_refusals(device), name=f"voice-refusal:{request.device_id}"
            )

    async def _send_refusals(self, device: _Device) -> None:
        try:
            while (request := device.refusing) is not None:
                device.refusing = None
                try:
                    async with asyncio.timeout(_REFUSAL_TIMEOUT):
                        await request.fail()
                except (VoiceRequestClosedError, TimeoutError):
                    pass
                except Exception:
                    _LOGGER.exception("%s: a refusal failed", request.device_id)
        finally:
            device.refusal = None

    # The worker

    async def run(self, device_id: str) -> None:
        """Serve one device until cancelled."""
        device = self._devices[device_id]
        try:
            if device.task is not None:
                # Left by a worker that has crashed.
                await asyncio.wait([device.task])
                self._finish(device, "failed")
            device.accepting = not self._stopping
            while True:
                await device.arrived.wait()
                device.arrived.clear()
                turn, device.waiting = device.waiting, None
                if turn is not None and not self._stopping:
                    await self._serve(device, turn)
        finally:
            self._close(device)
            if device.task is not None:
                device.task.cancel()

    async def _serve(self, device: _Device, turn: _Turn) -> None:
        """Run one turn, and return once it has really ended."""
        device.turn = turn
        request = turn.request
        device.task = task = asyncio.create_task(
            self._take_turn(device, turn), name=f"voice-turn:{request.device_id}"
        )
        closed = asyncio.create_task(request.wait_closed())
        try:
            await asyncio.wait([task, closed], return_when=asyncio.FIRST_COMPLETED)
        finally:
            closed.cancel()
        if not task.done():
            task.cancel()
            await asyncio.wait([task], timeout=_END_TIMEOUT)
        if not task.done():
            _LOGGER.error("%s: blocked, because a turn ignores its cancellation", request.device_id)
            self._close(device)
            await asyncio.wait([task])
            _LOGGER.info("%s: no longer blocked", request.device_id)
            device.accepting = not self._stopping
        self._finish(device, "superseded" if device.waiting is not None else "disconnected")

    def _finish(self, device: _Device, otherwise: TurnOutcome) -> None:
        """Record the turn once, and forget its task if that has ended."""
        turn, device.turn = device.turn, None
        task = device.task
        ended = task is None or task.done()
        if ended:
            device.task = None
            if task is not None and not task.cancelled() and (error := task.exception()):
                _LOGGER.error("A voice turn ended unexpectedly", exc_info=error)
        if turn is not None:
            if self._stopping:
                otherwise = "stopped"
            self._report(turn, otherwise, cleanup_unknown=not ended)

    async def stop(self) -> bool:
        """End all turns and accept no more, and return whether everything has ended.

        What ignores its cancellation is logged by name, and cancelled again by another call.
        """
        self._stopping = True
        tasks: list[asyncio.Task[None]] = []
        for device in self._devices.values():
            self._close(device)
            device.refusing = None
            tasks += [task for task in (device.task, device.refusal) if task is not None]
        for task in tasks:
            task.cancel()
        pending: set[asyncio.Task[None]] = set()
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=_END_TIMEOUT)
        for device in self._devices.values():
            self._finish(device, "stopped")
        for task in pending:
            _LOGGER.error("%s ignored its cancellation, and may still be running", task.get_name())
        return not pending

    def _report(
        self, turn: _Turn, otherwise: TurnOutcome, *, cleanup_unknown: bool = False
    ) -> None:
        record = turn.record(otherwise, cleanup_unknown)
        turn.finish(record)
        try:
            self._observer(record)
        except Exception:
            # Isolation boundary: observing a turn must not end the worker.
            _LOGGER.exception("Observing a voice turn failed")

    # The turn

    async def _take_turn(self, device: _Device, turn: _Turn) -> None:
        """Answer the request, or tell the device that there is no answer.

        If somebody has spoken, that is a tone, and otherwise the sign of the device for
        an error, or nothing. A turn that was interrupted ends without any of them: its
        request is closed, or it is cancelled, and both prevent it.

        Nothing may await after the request was answered. Its end is noticed by the
        worker, which would cancel a turn that is still running.
        """
        try:
            await self._answer(device, turn)
        finally:
            task = turn.notice_task
            if task is not None and not task.done():
                task.cancel()
                await asyncio.wait([task])

    async def _answer(self, device: _Device, turn: _Turn) -> None:
        audible = True
        try:
            await self._converse(device, turn)
            return
        except VoiceRequestClosedError:
            return  # The worker knows why.
        except asyncio.CancelledError:
            # Without a request to this task, something inside was cancelled instead.
            task = asyncio.current_task()
            if task is None or task.cancelling():
                raise
            turn.fail("internal_error")
        except _NothingToAnswer as err:
            turn.fail(err.code, err.outcome)
            audible = err.audible
        except (_TurnFailure, SpeechError) as err:
            turn.fail(err.code)
        except Exception:
            _LOGGER.exception("%s: a voice turn failed", turn.request.device_id)
            turn.fail("internal_error")
        has_spoken = turn.heard is not None and turn.heard.last_speech_at is not None
        try:
            if turn.outcome != "failed" and not audible:
                await turn.request.end_quietly()
            elif not has_spoken:
                await turn.request.fail()
            else:
                await turn.wait_for_notice()
                with turn.stage("tone"):
                    turn.failure_tone = "unconfirmed"
                    played = await turn.request.play(FAILURE_TONE, TONE_FORMAT)
                turn.failure_tone = _PLAYBACK[played]
                turn.mark(_PLAYBACK_STAGE[played])
        except VoiceRequestClosedError:
            pass

    async def _converse(self, device: _Device, turn: _Turn) -> None:
        request = turn.request
        # Taken once: a reload during this turn applies to the next one.
        turn.tuning = tuning = self._current_tuning()
        assert tuning.create_detector is not None  # The runtime has checked it.
        with turn.stage("listening"):
            turn.heard = heard = await listen(
                request.audio(), tuning.create_detector(), tuning.limits
            )
            if heard.last_speech_at is None:
                raise _NothingToAnswer("no_speech_detected", "no_speech", audible=False)
            await request.stop_listening()
        limit = asyncio.timeout(heard.last_speech_at + _DEADLINE - time.monotonic())
        try:
            async with limit:
                with turn.stage("stt"):
                    transcript = await self._stt.transcribe(heard.recording)
                    turn.note("transcript", transcript.text)
                    turn.note("detected_language", transcript.language)
                    _check_transcript(turn, transcript, tuning)
                with turn.stage("run"):
                    result = await self._ask(device, turn, transcript)
                    no_answer = _why_no_answer(result)
                    text, language = _reply(result, transcript.language)
                    turn.reply_characters, turn.reply_language = len(text), language
                    turn.note("reply", text)
                    if len(text) > MAX_SPOKEN_CHARACTERS:
                        no_answer = "reply_too_long"
                        text, language = TOO_LONG[transcript.language], transcript.language
                if no_answer is not None:
                    turn.mark("failed" if isinstance(result, RunFailed) else "rejected")
                # Long over if the tool took its usual time.
                await turn.wait_for_notice()
                with turn.stage("tts"):
                    # Nothing awaits before the synthesis has taken its voice, so a reload
                    # cannot come between.
                    voice = self._select_voice(turn, result, language)
                    turn.reply_voice = self._tts.voice_for(language, voice)
                    turn.reply_gain_db = self._tts.gain_for(language, voice)
                    speech = await collect_speech(self._tts, text, language, voice)
        except TimeoutError as err:
            if limit.expired():
                raise _TurnFailure("deadline") from err
            raise
        turn.reply_seconds = len(speech.pcm) / speech.audio_format.bytes_per_second
        turn.response_seconds = time.monotonic() - heard.last_speech_at
        if no_answer is not None:
            turn.failure, turn.failed_stage = no_answer, "run"
        with turn.stage("playback"):
            turn.playback = "unconfirmed"  # Until something else is known.
            played = await request.play(speech.pcm, speech.audio_format)
        turn.playback = _PLAYBACK[played]
        turn.mark(_PLAYBACK_STAGE[played])
        if played is PlaybackResult.UNCONFIRMED and turn.failure is None:
            turn.failure, turn.failed_stage = "not_acknowledged", "playback"
        turn.outcome = "answered" if no_answer is None else "failure_spoken"

    def _select_voice(
        self, turn: _Turn, result: RunCompleted | RunFailed, language: str
    ) -> str | None:
        """Return the voice for an answer of a skill, or ``None`` for the default voice.

        A fixed reply about a failure is no answer of the skill.
        """
        if isinstance(result, RunFailed) or result.response.skill is None:
            return None
        policy = self._voice_policies(result.response.skill)
        turn.voice_policy = policy.mode
        return policy.select(language, self._choose)

    async def _ask(
        self, device: _Device, turn: _Turn, transcript: Transcript
    ) -> RunCompleted | RunFailed:
        """Run the message in the conversation of the device."""
        idle = time.monotonic() - device.conversation_used
        if device.conversation is None or idle > _CONVERSATION_IDLE_SECONDS:
            device.conversation = self._create_conversation()
        try:
            try:
                return await self._run(turn, device.conversation, transcript)
            except ConversationNotFoundError:
                # The store has discarded it.
                device.conversation = self._create_conversation()
                return await self._run(turn, device.conversation, transcript)
        except ConversationBusyError as err:
            raise _TurnFailure("conversation_busy") from err
        finally:
            device.conversation_used = time.monotonic()

    async def _give_notice(self, turn: _Turn, language: str) -> None:
        """Say that it takes a moment. Without it, the answer comes all the same."""
        try:
            speech = await collect_speech(self._tts, NOTICES[language], language, None)
            turn.notice = "unconfirmed"  # Until something else is known.
            played = await turn.request.play_notice(speech.pcm, speech.audio_format)
            turn.notice = _PLAYBACK[played]
        except VoiceRequestClosedError:
            pass  # The worker ends the turn.
        except Exception as err:  # noqa: BLE001 -- only the notice is lost
            _LOGGER.warning("A notice could not be spoken: %s", type(err).__name__)

    async def _run(
        self, turn: _Turn, conversation: ConversationId, transcript: Transcript
    ) -> RunCompleted | RunFailed:
        client = ClientId(turn.request.device_id)
        terminal: RunCompleted | RunFailed | None = None
        request = RunRequest(
            conversation,
            client,
            transcript.text,
            language=transcript.language,
            language_source="speech_recognition",
        )
        turn.note("submitted", request.text)
        async with self._engine.open_run(request) as events:
            async for event in events:
                if isinstance(event, RunStarted):
                    turn.run_id = event.run_id
                elif isinstance(event, SkillStarted):
                    turn.skill, turn.language_policy = event.skill, event.language_policy
                elif isinstance(event, ToolStarted) and turn.notice_task is None:
                    turn.notice_task = asyncio.create_task(
                        self._give_notice(turn, transcript.language),
                        name=f"voice-notice:{turn.request.device_id}",
                    )
                elif isinstance(event, ModelStarted):
                    turn.provider, turn.model = event.provider, event.model
                elif isinstance(event, RunCompleted | RunFailed):
                    terminal = event
        if terminal is None:
            raise RuntimeError("the run ended without a result")
        return terminal


def _check_transcript(turn: _Turn, transcript: Transcript, tuning: VoiceTuning) -> None:
    """Record what was recognized, and raise ``_NothingToAnswer`` unless it is a request."""
    known = transcript.language in tuning.languages
    turn.language = transcript.language if known else "other"
    turn.language_probability = probability = transcript.language_probability
    turn.language_probabilities = transcript.summarize_languages(tuning.languages)
    if not transcript.text:
        raise _NothingToAnswer("no_words", "not_understood", audible=False)
    # Whisper invents words for sounds without speech, but unsure of their language. The
    # wake sound is such a sound, and nobody waits for an answer to it.
    if probability is not None and probability < tuning.min_language_probability:
        audible = not turn.only_lead_in
        raise _NothingToAnswer("language_uncertain", "not_understood", audible=audible)
    if not known:
        raise _NothingToAnswer("language_not_configured", "not_understood", audible=True)


def _why_no_answer(result: RunCompleted | RunFailed) -> str | None:
    """Return the reason if the reply only says that there is no answer."""
    if isinstance(result, RunFailed):
        return result.code
    return "unsupported" if result.response.outcome == "unsupported" else None


def _reply(result: RunCompleted | RunFailed, detected: str) -> tuple[str, str]:
    """Return what to say, and its language."""
    if isinstance(result, RunFailed):
        return FIXED_REPLIES[detected][result.code], detected
    response = result.response
    if response.outcome == "unsupported":
        return FIXED_REPLIES[detected]["unsupported"], detected
    # A skill answers in the language of the phrase, which may have been detected wrongly.
    return response.spoken_text or response.text, response.language or detected
