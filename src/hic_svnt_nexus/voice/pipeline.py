"""Voice turns: from a request of a device to its spoken answer.

Each device has one supervised worker, and at most one turn. If it is uncertain whether
earlier work has ended, requests are refused with an error, and no second turn begins.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from hic_svnt_nexus.devices.base import PlaybackResult, VoiceRequest, VoiceRequestClosedError
from hic_svnt_nexus.harness.context import (
    ClientId,
    ConversationBusyError,
    ConversationId,
    ConversationNotFoundError,
    RunRequest,
)
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.events import RunCompleted, RunFailed, RunStarted
from hic_svnt_nexus.voice.endpointing import LISTENING_LIMITS, ListeningLimits
from hic_svnt_nexus.voice.listening import Heard, listen
from hic_svnt_nexus.voice.models import (
    Playback,
    StageName,
    StageRecord,
    TurnOutcome,
    VoiceTurnObserver,
    VoiceTurnRecord,
)
from hic_svnt_nexus.voice.speech import (
    SpeechError,
    SpeechToText,
    TextToSpeech,
    Transcript,
    collect_speech,
)
from hic_svnt_nexus.voice.texts import FIXED_REPLIES
from hic_svnt_nexus.voice.vad import DetectorFactory

_LOGGER = logging.getLogger(__name__)

MAX_SPOKEN_CHARACTERS = 300
"""A longer reply is not spoken at all, because it is never cut silently."""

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


class _TurnFailure(Exception):
    """An expected way for a turn to fail, with a fixed code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Turn:
    """What is known about one turn so far."""

    def __init__(self, request: VoiceRequest) -> None:
        self.request = request
        self.outcome: TurnOutcome | None = None
        self.failed_stage: StageName | None = None
        self.failure: str | None = None
        self.run_id: str | None = None
        self.language: str | None = None
        self.language_probability: float | None = None
        self.heard: Heard | None = None
        self.reply_seconds: float | None = None
        self.reply_characters: int | None = None
        self.playback: Playback = "none"
        self.response_seconds: float | None = None
        self._id = uuid4().hex
        self._started_at = datetime.now(UTC)
        self._began = time.monotonic()
        self._stage: StageName | None = None
        self._stages: list[StageRecord] = []

    @contextmanager
    def stage(self, name: StageName) -> Generator[None]:
        self._stage = name
        began = time.monotonic()
        try:
            yield
        finally:
            self._stages.append(StageRecord(name, began - self._began, time.monotonic() - began))

    def fail(self, code: str) -> None:
        self.outcome, self.failed_stage, self.failure = "failed", self._stage, code

    def record(self, otherwise: TurnOutcome, cleanup_unknown: bool = False) -> VoiceTurnRecord:
        """Describe the turn, which ended as ``otherwise`` if it does not know itself."""
        heard = self.heard
        speech: float | None = None
        if heard and heard.speech_began is not None and heard.speech_ended is not None:
            speech = heard.speech_ended - heard.speech_began
        characters, seconds = self.reply_characters, self.reply_seconds
        return VoiceTurnRecord(
            turn_id=self._id,
            device_id=self.request.device_id,
            started_at=self._started_at,
            seconds=time.monotonic() - self._began,
            outcome=self.outcome or otherwise,
            failed_stage=self.failed_stage,
            failure=self.failure,
            run_id=self.run_id,
            language=self.language,
            language_probability=self.language_probability,
            stages=tuple(self._stages),
            listening_ended=heard.reason if heard else None,
            speech_seconds=speech,
            reply_seconds=seconds,
            reply_characters=characters,
            playback=self.playback,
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
        self.waiting: VoiceRequest | None = None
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
        create_detector: DetectorFactory,
        stt: SpeechToText,
        tts: TextToSpeech,
        engine: AgentEngine,
        create_conversation: Callable[[], ConversationId],
        languages: Iterable[str],
        observer: VoiceTurnObserver,
        *,
        limits: ListeningLimits = LISTENING_LIMITS,
        min_language_probability: float = 0.0,
    ) -> None:
        self._devices = {device_id: _Device() for device_id in device_ids}
        self._create_detector = create_detector
        self._stt = stt
        self._tts = tts
        self._engine = engine
        self._create_conversation = create_conversation
        self._languages = frozenset(languages)
        self._observer = observer
        self._limits = limits
        self._min_language_probability = min_language_probability
        self._stopping = False

    # Requests

    def accept(self, request: VoiceRequest) -> None:
        """Take or refuse a request, without waiting; a ``VoiceRequestHandler``."""
        if self._stopping:
            return
        device = self._devices[request.device_id]
        if not device.accepting:
            self._refuse(device, request)
            return
        if device.waiting is not None:
            self._report(_Turn(device.waiting).record("superseded"))
        device.waiting = request
        device.arrived.set()

    def _close(self, device: _Device) -> None:
        """Refuse everything from now on, beginning with the request that waits."""
        device.accepting = False
        waiting, device.waiting = device.waiting, None
        if waiting is not None and not self._stopping:
            self._refuse(device, waiting)

    def _refuse(self, device: _Device, request: VoiceRequest) -> None:
        self._report(_Turn(request).record("blocked"))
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
                request, device.waiting = device.waiting, None
                if request is not None and not self._stopping:
                    await self._serve(device, request)
        finally:
            self._close(device)
            if device.task is not None:
                device.task.cancel()

    async def _serve(self, device: _Device, request: VoiceRequest) -> None:
        """Run one turn, and return once it has really ended."""
        device.turn = turn = _Turn(request)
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
            self._report(turn.record(otherwise, cleanup_unknown=not ended))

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

    def _report(self, record: VoiceTurnRecord) -> None:
        try:
            self._observer(record)
        except Exception:
            # Isolation boundary: observing a turn must not end the worker.
            _LOGGER.exception("Observing a voice turn failed")

    # The turn

    async def _take_turn(self, device: _Device, turn: _Turn) -> None:
        """Answer the request, or let the device signal an error.

        Nothing may await after the request was answered. Its end is noticed by the
        worker, which would cancel a turn that is still running.
        """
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
        except (_TurnFailure, SpeechError) as err:
            turn.fail(err.code)
        except Exception:
            _LOGGER.exception("%s: a voice turn failed", turn.request.device_id)
            turn.fail("internal_error")
        try:
            await turn.request.fail()
        except VoiceRequestClosedError:
            pass

    async def _converse(self, device: _Device, turn: _Turn) -> None:
        request = turn.request
        with turn.stage("listening"):
            turn.heard = heard = await listen(
                request.audio(), self._create_detector(), self._limits
            )
            if heard.last_speech_at is None:
                await request.end_quietly()
                turn.outcome = "no_speech"
                return
            await request.stop_listening()
        limit = asyncio.timeout(heard.last_speech_at + _DEADLINE - time.monotonic())
        try:
            async with limit:
                with turn.stage("stt"):
                    transcript = await self._stt.transcribe(heard.recording)
                known = transcript.language in self._languages
                turn.language = transcript.language if known else "other"
                turn.language_probability = probability = transcript.language_probability
                # Whisper invents words for sounds without speech, but unsure of their language.
                unsure = probability is not None and probability < self._min_language_probability
                if unsure or not known or not transcript.text:
                    await request.end_quietly()
                    turn.outcome = "not_understood"
                    return
                with turn.stage("run"):
                    result = await self._ask(device, turn, transcript)
                    failed = isinstance(result, RunFailed)
                    text, language = _reply(result, transcript.language)
                    turn.reply_characters = len(text)
                    if len(text) > MAX_SPOKEN_CHARACTERS:
                        raise _TurnFailure("reply_too_long")
                with turn.stage("tts"):
                    speech = await collect_speech(self._tts, text, language)
        except TimeoutError as err:
            if limit.expired():
                raise _TurnFailure("deadline") from err
            raise
        turn.reply_seconds = len(speech.pcm) / speech.audio_format.bytes_per_second
        turn.response_seconds = time.monotonic() - heard.last_speech_at
        if failed:
            turn.failure, turn.failed_stage = result.code, "run"
        with turn.stage("playback"):
            turn.playback = "unconfirmed"  # Until something else is known.
            played = await request.play(speech.pcm, speech.audio_format)
            turn.playback = _PLAYBACK[played]
        turn.outcome = "failure_spoken" if failed else "answered"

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

    async def _run(
        self, turn: _Turn, conversation: ConversationId, transcript: Transcript
    ) -> RunCompleted | RunFailed:
        client = ClientId(turn.request.device_id)
        terminal: RunCompleted | RunFailed | None = None
        request = RunRequest(conversation, client, transcript.text, language=transcript.language)
        async with self._engine.open_run(request) as events:
            async for event in events:
                if isinstance(event, RunStarted):
                    turn.run_id = event.run_id
                elif isinstance(event, RunCompleted | RunFailed):
                    terminal = event
        if terminal is None:
            raise RuntimeError("the run ended without a result")
        return terminal


def _reply(result: RunCompleted | RunFailed, detected: str) -> tuple[str, str]:
    """Return what to say, and its language."""
    if isinstance(result, RunFailed):
        return FIXED_REPLIES[detected][result.code], detected
    response = result.response
    if response.outcome == "unsupported":
        return FIXED_REPLIES[detected]["unsupported"], detected
    # A skill answers in the language of the phrase, which may have been detected wrongly.
    return response.text, response.language or detected
