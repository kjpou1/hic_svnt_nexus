"""Experiments with one device.

Each gets a device that the caller has borrowed and will release. It yields events, and
its consumer owns it: nothing continues after it was closed. Audio from the microphone is
measured and discarded. Only ``live_recognition`` passes it on, to the service that it gets.
"""

import array
import asyncio
import math
import time
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from itertools import pairwise
from typing import Literal

from hic_svnt_nexus.devices.base import (
    SPEECH_FORMAT,
    AudioFormat,
    BorrowedDevice,
    DeviceBusyError,
    DeviceMessage,
    LoanEndedError,
    PlaybackResult,
    VoiceRequest,
    VoiceRequestClosedError,
)
from hic_svnt_nexus.lab.events import (
    Action,
    ActionNeeded,
    Check,
    ErrorCode,
    ExperimentEvent,
    Measurement,
    MessageSeen,
    StepEvent,
    TranscriptSeen,
)
from hic_svnt_nexus.lab.report import ExperimentError, dbfs, measured, report
from hic_svnt_nexus.voice.listening import Heard, ListeningLimits, listen
from hic_svnt_nexus.voice.speech import SpeechError, SpeechToText
from hic_svnt_nexus.voice.tuning import VoiceTuning
from hic_svnt_nexus.voice.vad import VoiceActivityDetector

type Sound = Literal["tone", "silence"]

MAX_LOAN_SECONDS = 180.0
MIN_SOUND_SECONDS, MAX_SOUND_SECONDS = 0.2, 60.0

_SOUND_FORMAT = AudioFormat(rate=24_000, width=2, channels=1)
_TONE_HERTZ = 440
_TONE_DBFS = -30
_HEARTBEATS = 3
_CAPTURE_SECONDS = 5.0
_INTERRUPTION_SECONDS = 15.0
_RECOVERY_SECONDS = 6.0
# For a person to say the wake word.
_PERSON_TIMEOUT = 30.0
# For the pieces of a request, which should arrive without a pause. Shorter than the time
# after which the session gives up a silent request, so that the reason is known.
_AUDIO_TIMEOUT = 1.5
# For the request that follows an interruption by itself.
_NEXT_REQUEST_TIMEOUT = 5.0
# How long nothing may contradict an acknowledgement after the sound should have ended.
_CONFIRMATION_SECONDS = 1.0
# Audio that was already on its way when the microphone was closed.
_IN_FLIGHT_SECONDS = 0.5


class _Steps:
    """The device of one experiment, and its log of messages."""

    def __init__(self, device: BorrowedDevice) -> None:
        self.device = device
        self.began = time.monotonic()
        self.log: list[DeviceMessage] = []

    @property
    def offset(self) -> float:
        return round(time.monotonic() - self.began, 3)

    def action(self, action: Action) -> ActionNeeded:
        return ActionNeeded(action, self.offset)

    def seen(self) -> list[MessageSeen]:
        """Report the messages since the last call, and add them to the log."""
        new = self.device.messages()
        self.log += new
        return [
            MessageSeen(
                "sent" if message.sent else "received",
                message.type,
                round(message.at - self.began, 3),
                message.count,
                message.bytes,
            )
            for message in new
        ]

    def last(self, message_type: str) -> DeviceMessage | None:
        return next((m for m in reversed(self.log) if m.type == message_type), None)

    async def next_request(self, limit: float, error: ErrorCode) -> VoiceRequest:
        try:
            async with asyncio.timeout(limit):
                return await self.device.next_request()
        except TimeoutError as err:
            raise ExperimentError(error) from err

    async def confirm_acknowledgement(self, seconds: float) -> None:
        """Wait until a sound of ``seconds`` would have ended, and a little longer.

        A stale or repeated acknowledgement looks like an interruption, until the real
        one arrives. That one ends the loan as ``out_of_step``.
        """
        started = self.last("audio-start")
        remaining = started.at + seconds - time.monotonic() if started else seconds
        await asyncio.sleep(max(remaining, 0) + _CONFIRMATION_SECONDS)
        self.check_loan()

    def check_loan(self) -> None:
        if self.device.ended is not None:
            raise LoanEndedError(self.device.ended)


def connection(device: BorrowedDevice) -> AsyncGenerator[ExperimentEvent]:
    """Renew the connection, and wait for heartbeats."""
    steps = _Steps(device)
    return _report("connection", steps, {}, _connection(steps))


def playback(
    device: BorrowedDevice, seconds: float = 3.0, sound: Sound = "tone"
) -> AsyncGenerator[ExperimentEvent]:
    """Play a sound that nobody requested."""
    if not MIN_SOUND_SECONDS <= seconds <= MAX_SOUND_SECONDS:
        raise ValueError(f"a sound lasts {MIN_SOUND_SECONDS:g} to {MAX_SOUND_SECONDS:g} seconds")
    steps = _Steps(device)
    settings = {"seconds": seconds, "sound": sound}
    return _report("playback", steps, settings, _playback(steps, seconds, sound))


def capture(device: BorrowedDevice) -> AsyncGenerator[ExperimentEvent]:
    """Measure what the microphone sends after a wake word, and close it."""
    steps = _Steps(device)
    return _report("capture", steps, {}, _capture(steps))


def interruption(device: BorrowedDevice) -> AsyncGenerator[ExperimentEvent]:
    """Interrupt a reply with the wake word."""
    steps = _Steps(device)
    return _report("interruption", steps, {}, _interruption(steps))


def recovery(device: BorrowedDevice) -> AsyncGenerator[ExperimentEvent]:
    """Lose the connection during a sound, recover, and play another one."""
    steps = _Steps(device)
    return _report("recovery", steps, {}, _recovery(steps))


def listening(device: BorrowedDevice, tuning: VoiceTuning) -> AsyncGenerator[ExperimentEvent]:
    """Find speech after a wake word. This shows that somebody speaks, and not what.

    ``tuning`` needs a detector. The result names its values.
    """
    steps = _Steps(device)
    events = _listening(steps, _create_detector(tuning), tuning.limits)
    return _report("listening", steps, tuning.describe(), events)


def live_recognition(
    device: BorrowedDevice, tuning: VoiceTuning, stt: SpeechToText
) -> AsyncGenerator[ExperimentEvent]:
    """Let ``stt`` transcribe what a person says after a wake word.

    The caller has to make sure that speech of a person may be sent to the service.
    """
    steps = _Steps(device)
    events = _live_recognition(steps, _create_detector(tuning), tuning, stt)
    return _report("live-recognition", steps, tuning.describe(), events)


def _create_detector(tuning: VoiceTuning) -> VoiceActivityDetector:
    if tuning.create_detector is None:
        raise ValueError("the experiment needs a detector")
    return tuning.create_detector()


def _report(
    name: str,
    steps: _Steps,
    settings: Mapping[str, object],
    events: AsyncGenerator[StepEvent],
) -> AsyncGenerator[ExperimentEvent]:
    return report(
        name,
        settings,
        _until_the_loan_ends(steps, events),
        began=steps.began,
        device_id=steps.device.device_id,
        device_version=steps.device.software_version,
    )


async def _until_the_loan_ends(
    steps: _Steps, events: AsyncGenerator[StepEvent]
) -> AsyncGenerator[StepEvent]:
    """Add the remaining messages, and translate the ways to lose the device."""
    failure: Exception | None = None
    try:
        async with aclosing(events):
            async for event in events:
                yield event
        steps.check_loan()
    except LoanEndedError as err:
        failure = ExperimentError(err.reason)
    except DeviceBusyError:
        failure = ExperimentError("unexpected_request")
    except VoiceRequestClosedError:
        # Either with the loan, or by another request.
        failure = ExperimentError(steps.device.ended or "unexpected_request")
    except Exception as err:  # noqa: BLE001 -- raised again after the messages
        failure = err
    for message in steps.seen():
        yield message
    if failure is not None:
        raise failure


async def _connection(steps: _Steps) -> AsyncGenerator[StepEvent]:
    await steps.device.ready()
    yield measured("ready_after", time.monotonic() - steps.began)
    for message in steps.seen():
        yield message
    asked, answered = steps.last("describe"), steps.last("info")
    if asked and answered:
        # Includes closing the connection that this one replaces.
        yield measured("connected_after", asked.at - steps.began)
        yield measured("identified_after", answered.at - asked.at)
    trips: list[float] = []
    while len(trips) < _HEARTBEATS:
        await asyncio.sleep(0.05)
        await steps.device.ready()  # Fails if the loan has ended.
        for message in steps.seen():
            yield message
        trips = _round_trips(steps.log)
    yield measured("slowest_heartbeat", max(trips))
    yield Check("heartbeats_answered", True, f"{len(trips)}")


async def _playback(steps: _Steps, seconds: float, sound: Sound) -> AsyncGenerator[StepEvent]:
    await steps.device.ready()
    if sound == "tone":
        yield steps.action("listen")
    result = await steps.device.play(_sound(seconds, sound), _SOUND_FORMAT)
    for message in steps.seen():
        yield message
    await steps.confirm_acknowledgement(seconds)
    for event in _describe_playback(steps, seconds, result, PlaybackResult.PLAYED):
        yield event
    if trips := _round_trips(steps.log):
        yield measured("slowest_heartbeat", max(trips))


async def _capture(steps: _Steps) -> AsyncGenerator[StepEvent]:
    await steps.device.ready()
    yield steps.action("say_wake_word")
    request = await steps.next_request(_PERSON_TIMEOUT, "no_wake_word")
    meter = _Meter()
    async with aclosing(request.audio()) as pieces:
        while meter.seconds < _CAPTURE_SECONDS:
            try:
                async with asyncio.timeout(_AUDIO_TIMEOUT):
                    meter.add(await anext(pieces))
            except TimeoutError as err:
                raise ExperimentError("no_audio") from err
    await request.stop_listening()
    await asyncio.sleep(2 * _IN_FLIGHT_SECONDS)
    for message in steps.seen():
        yield message
    await request.end_quietly()

    yield Measurement("sample_rate", SPEECH_FORMAT.rate, "Hz")
    yield measured("captured", meter.seconds)
    yield Measurement("loudness", meter.loudness, "dBFS")
    yield Measurement("peak", meter.peak_level, "dBFS")
    # The empty transcript separates the audio before it from the audio after it.
    closed = next(i for i, message in enumerate(steps.log) if message.type == "transcript")
    yield measured("largest_arrival_gap", _largest_arrival_gap(steps.log[:closed]))
    late = [message for message in steps.log[closed:] if message.type == "audio-chunk"]
    delay = late[-1].until - steps.log[closed].at if late else 0.0
    yield Measurement("pieces_after_closing", sum(message.count for message in late), "")
    yield measured("last_piece_after_closing", delay)
    yield Check("microphone_closed", delay <= _IN_FLIGHT_SECONDS, f"{delay:.3f} s")


async def _listening(
    steps: _Steps, detector: VoiceActivityDetector, limits: ListeningLimits
) -> AsyncGenerator[StepEvent]:
    await steps.device.ready()
    yield steps.action("say_wake_word")
    request = await steps.next_request(_PERSON_TIMEOUT, "no_wake_word")
    heard, decided_after = await _hear(request, detector, limits)
    await request.end_quietly()
    for event in _describe_listening(steps, heard, decided_after):
        yield event


async def _live_recognition(
    steps: _Steps, detector: VoiceActivityDetector, tuning: VoiceTuning, stt: SpeechToText
) -> AsyncGenerator[StepEvent]:
    await steps.device.ready()
    yield steps.action("say_wake_word")
    request = await steps.next_request(_PERSON_TIMEOUT, "no_wake_word")
    heard, decided_after = await _hear(request, detector, tuning.limits)
    if heard.reason == "no_speech":
        # As in a conversation: the service would invent some words.
        await request.end_quietly()
        for event in _describe_listening(steps, heard, decided_after):
            yield event
        return
    began = time.monotonic()
    try:
        transcript = await stt.transcribe(heard.recording)
    except SpeechError as err:
        await request.fail()
        raise ExperimentError(err.code) from err
    elapsed = time.monotonic() - began
    await request.end_quietly()
    for event in _describe_listening(steps, heard, decided_after):
        yield event
    yield measured("completed_after", elapsed)
    yield TranscriptSeen(
        transcript.text,
        None,
        transcript.language,
        True,
        transcript.language_probability,
        transcript.summarize_languages(tuning.languages),
    )


async def _hear(
    request: VoiceRequest, detector: VoiceActivityDetector, limits: ListeningLimits
) -> tuple[Heard, float]:
    """Listen as a conversation does, and close the microphone.

    Also returns how long after the last speech the end was decided.
    """
    heard = await listen(_prompt_audio(request), detector, limits)
    decided = time.monotonic()
    await request.stop_listening()
    return heard, decided - (heard.last_speech_at or decided)


async def _prompt_audio(request: VoiceRequest) -> AsyncGenerator[bytes]:
    """Pass on the audio, and give up if the microphone sends none."""
    async with aclosing(request.audio()) as pieces:
        while True:
            try:
                async with asyncio.timeout(_AUDIO_TIMEOUT):
                    piece = await anext(pieces)
            except TimeoutError as err:
                raise ExperimentError("no_audio") from err
            yield piece


def _describe_listening(steps: _Steps, heard: Heard, decided_after: float) -> list[StepEvent]:
    events: list[StepEvent] = [*steps.seen()]
    asked = steps.last("run-pipeline")
    closed = next(i for i, message in enumerate(steps.log) if message.type == "transcript")
    audio = [message for message in steps.log[:closed] if message.type == "audio-chunk"]
    if asked and audio:
        received = sum(message.bytes for message in audio) / SPEECH_FORMAT.bytes_per_second
        # Audio cannot arrive before it was recorded, so any excess is older than the request.
        # Late pieces hide a part of it.
        events.append(measured("older_than_request", received - (audio[-1].until - asked.at)))
    events.append(measured("listened", heard.listened))
    if heard.speech_began is not None and heard.speech_ended is not None:
        events.append(measured("speech_began", heard.speech_began))
        events.append(measured("speech_ended", heard.speech_ended))
        events.append(measured("speech_length", heard.speech_ended - heard.speech_began))
        events.append(measured("decided_after", decided_after))
    events.append(Measurement("speech_share", round(100 * heard.speech_share), "%"))
    events.append(Check("listening_ended", heard.reason != "limit", heard.reason))
    return events


async def _interruption(steps: _Steps) -> AsyncGenerator[StepEvent]:
    await steps.device.ready()
    yield steps.action("say_wake_word")
    request = await steps.next_request(_PERSON_TIMEOUT, "no_wake_word")
    yield steps.action("say_wake_word")
    result = await request.play(_sound(_INTERRUPTION_SECONDS, "tone"), _SOUND_FORMAT)
    for message in steps.seen():
        yield message
    if result is PlaybackResult.CUT:
        following = await steps.next_request(_NEXT_REQUEST_TIMEOUT, "no_wake_word")
        await following.end_quietly()
        for message in steps.seen():
            yield message
        cut, asked = steps.last("played"), steps.last("run-pipeline")
        if cut and asked:
            yield measured("new_request_after_acknowledgement", asked.at - cut.at)
        yield Check("new_request", True, "received")
    await steps.confirm_acknowledgement(_INTERRUPTION_SECONDS)
    for event in _describe_playback(steps, _INTERRUPTION_SECONDS, result, PlaybackResult.CUT):
        yield event


async def _recovery(steps: _Steps) -> AsyncGenerator[StepEvent]:
    await steps.device.ready()
    playing = asyncio.create_task(
        steps.device.play(_sound(_RECOVERY_SECONDS, "tone"), _SOUND_FORMAT)
    )
    try:
        await asyncio.sleep(1)
        for message in steps.seen():
            yield message
        await steps.device.reconnect()
    finally:
        playing.cancel()  # Has no effect if it has ended with its connection.
        [lost] = await asyncio.gather(playing, return_exceptions=True)
    yield Check("first_sound_unconfirmed", lost is PlaybackResult.UNCONFIRMED, str(lost))

    dropped = len(steps.log)
    for message in steps.seen():
        yield message
    boundary = steps.log[dropped:]
    stop = next((m for m in boundary if m.sent and m.type == "audio-stop"), None)
    allowed = next((m for m in boundary if m.sent and m.type == "run-satellite"), None)
    if stop and allowed:
        yield measured("boundary", allowed.at - stop.at)
    earlier = sum(m.type == "played" for m in boundary)
    yield Measurement("acknowledgements_during_boundary", earlier, "")

    yield steps.action("listen")
    result = await steps.device.play(_sound(1, "tone"), _SOUND_FORMAT)
    for message in steps.seen():
        yield message
    await steps.confirm_acknowledgement(1)
    for event in _describe_playback(steps, 1, result, PlaybackResult.PLAYED):
        yield event


def _describe_playback(
    steps: _Steps, seconds: float, result: PlaybackResult, expected: PlaybackResult
) -> list[StepEvent]:
    """Report a sound that was sent completely. Nothing here says that it was heard."""
    events: list[StepEvent] = [*steps.seen()]
    start, stop = steps.last("audio-start"), steps.last("audio-stop")
    played = steps.last("played")
    if start and stop:
        events.append(measured("sent_within", stop.at - start.at))
        if played and played.at > start.at:
            late = played.at - start.at - seconds
            events.append(measured("acknowledged_after_end", late))
    events.append(Check(f"acknowledged_as_{expected}", result is expected, result))
    return events


def _round_trips(log: Sequence[DeviceMessage]) -> list[float]:
    """Match each heartbeat with its answer; the next one is sent only after it."""
    trips: list[float] = []
    asked: float | None = None
    for message in log:
        if message.sent and message.type == "ping":
            asked = message.at
        elif not message.sent and message.type == "pong" and asked is not None:
            trips.append(message.at - asked)
            asked = None
    return trips


def _largest_arrival_gap(log: Sequence[DeviceMessage]) -> float:
    """The longest time between pieces of audio, when Nexus read them from the connection.

    Not when an experiment got them from the queue, which hides pauses of the device and
    adds those of the experiment. Other messages may come between two pieces.
    """
    audio = [message for message in log if message.type == "audio-chunk"]
    between = [later.at - earlier.until for earlier, later in pairwise(audio)]
    return max([*between, *(message.largest_gap for message in audio)], default=0.0)


def _sound(seconds: float, sound: Sound) -> bytes:
    size = round(_SOUND_FORMAT.rate * seconds) * _SOUND_FORMAT.width
    if sound == "silence":
        return bytes(size)
    # One second holds whole periods, so it can be repeated.
    level = 32767 * 10 ** (_TONE_DBFS / 20)
    second = array.array(
        "h",
        (
            round(level * math.sin(math.tau * _TONE_HERTZ * i / _SOUND_FORMAT.rate))
            for i in range(_SOUND_FORMAT.rate)
        ),
    ).tobytes()
    return (second * math.ceil(seconds))[:size]


class _Meter:
    """Measures audio without keeping it."""

    def __init__(self) -> None:
        self._samples = 0
        self._energy = 0.0
        self._peak = 0

    def add(self, piece: bytes) -> None:
        samples = array.array("h", piece)
        self._samples += len(samples)
        self._energy += sum(sample * sample for sample in samples)
        self._peak = max(self._peak, *map(abs, samples)) if samples else self._peak

    @property
    def seconds(self) -> float:
        return self._samples / SPEECH_FORMAT.rate

    @property
    def loudness(self) -> float:
        return dbfs(math.sqrt(self._energy / self._samples) if self._samples else 0)

    @property
    def peak_level(self) -> float:
        return dbfs(self._peak)
