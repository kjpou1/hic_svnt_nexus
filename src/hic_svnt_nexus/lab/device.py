"""Experiments with one device.

Each gets a device that the caller has borrowed and will release. It yields events, and
its consumer owns it: nothing continues after it was closed. Audio from the microphone is
measured and discarded.
"""

import array
import asyncio
import logging
import math
import time
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from datetime import UTC, datetime
from importlib.metadata import version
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
    ExperimentFinished,
    ExperimentStarted,
    Measurement,
    MessageSeen,
    Outcome,
    StepEvent,
)

_LOGGER = logging.getLogger(__name__)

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


class _ExperimentError(Exception):
    """The experiment cannot continue."""

    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code)
        self.code: ErrorCode = code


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
            raise _ExperimentError(error) from err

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


async def _report(
    name: str,
    steps: _Steps,
    settings: Mapping[str, object],
    events: AsyncGenerator[StepEvent],
) -> AsyncGenerator[ExperimentEvent]:
    """Add the beginning and the end to the events of an experiment."""
    device_id = steps.device.device_id
    _LOGGER.info("Experiment %s with %s started", name, device_id)
    outcome: Outcome | Literal["cancelled"] = "cancelled"
    error: ErrorCode | None = None
    try:
        yield ExperimentStarted(
            name,
            device_id,
            steps.device.software_version,
            version("hic-svnt-nexus"),
            settings,
            datetime.now(UTC).isoformat(),
        )
        passed = True
        try:
            async with aclosing(events):
                async for event in events:
                    if isinstance(event, Check):
                        passed = passed and event.passed
                    yield event
            steps.check_loan()
        except LoanEndedError as err:
            error = err.reason
        except _ExperimentError as err:
            error = err.code
        except DeviceBusyError:
            error = "unexpected_request"
        except VoiceRequestClosedError:
            # Either with the loan, or by another request.
            error = steps.device.ended or "unexpected_request"
        except Exception:
            _LOGGER.exception("Experiment %s has a defect", name)
            error = "internal_error"
        for message in steps.seen():
            yield message
        outcome = "error" if error else "passed" if passed else "failed"
        yield ExperimentFinished(outcome, error, steps.offset)
    finally:
        await events.aclose()
        result = f"{outcome} ({error})" if error else outcome
        _LOGGER.info("Experiment %s with %s: %s", name, device_id, result)


async def _connection(steps: _Steps) -> AsyncGenerator[StepEvent]:
    await steps.device.ready()
    yield _measured("ready_after", time.monotonic() - steps.began)
    for message in steps.seen():
        yield message
    asked, answered = steps.last("describe"), steps.last("info")
    if asked and answered:
        # Includes closing the connection that this one replaces.
        yield _measured("connected_after", asked.at - steps.began)
        yield _measured("identified_after", answered.at - asked.at)
    trips: list[float] = []
    while len(trips) < _HEARTBEATS:
        await asyncio.sleep(0.05)
        await steps.device.ready()  # Fails if the loan has ended.
        for message in steps.seen():
            yield message
        trips = _round_trips(steps.log)
    yield _measured("slowest_heartbeat", max(trips))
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
        yield _measured("slowest_heartbeat", max(trips))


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
                raise _ExperimentError("no_audio") from err
    await request.stop_listening()
    await asyncio.sleep(2 * _IN_FLIGHT_SECONDS)
    for message in steps.seen():
        yield message
    await request.end_quietly()

    yield Measurement("sample_rate", SPEECH_FORMAT.rate, "Hz")
    yield _measured("captured", meter.seconds)
    yield Measurement("loudness", meter.loudness, "dBFS")
    yield Measurement("peak", meter.peak_level, "dBFS")
    # The empty transcript separates the audio before it from the audio after it.
    closed = next(i for i, message in enumerate(steps.log) if message.type == "transcript")
    yield _measured("largest_arrival_gap", _largest_arrival_gap(steps.log[:closed]))
    late = [message for message in steps.log[closed:] if message.type == "audio-chunk"]
    delay = late[-1].until - steps.log[closed].at if late else 0.0
    yield Measurement("pieces_after_closing", sum(message.count for message in late), "")
    yield _measured("last_piece_after_closing", delay)
    yield Check("microphone_closed", delay <= _IN_FLIGHT_SECONDS, f"{delay:.3f} s")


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
            yield _measured("new_request_after_acknowledgement", asked.at - cut.at)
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
        yield _measured("boundary", allowed.at - stop.at)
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
        events.append(_measured("sent_within", stop.at - start.at))
        if played and played.at > start.at:
            late = played.at - start.at - seconds
            events.append(_measured("acknowledged_after_end", late))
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


def _measured(name: str, seconds: float) -> Measurement:
    return Measurement(name, round(seconds, 3), "s")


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
        return _dbfs(math.sqrt(self._energy / self._samples) if self._samples else 0)

    @property
    def peak_level(self) -> float:
        return _dbfs(self._peak)


def _dbfs(level: float) -> float:
    return round(20 * math.log10(max(level, 1) / 32768), 1)
