"""Framing, endpointing and listening, each on its own, and with the WebRTC detector."""

import asyncio
import random
from collections.abc import AsyncGenerator, Iterable

import pytest
from fixtures.detector import LoudnessDetector, silence, speech

from hic_svnt_nexus.voice.audio import FrameCutter, Recorder
from hic_svnt_nexus.voice.detectors.webrtc import WebRtcDetector
from hic_svnt_nexus.voice.endpointing import Endpointing, EndReason
from hic_svnt_nexus.voice.listening import Heard, listen


async def deliver(pieces: Iterable[bytes], pause: float = 0) -> AsyncGenerator[bytes]:
    for piece in pieces:
        await asyncio.sleep(pause)
        yield piece


def irregular(pcm: bytes) -> list[bytes]:
    """Pieces that may even divide a sample."""
    sizes, pieces = random.Random(3), []
    while pcm:
        size = sizes.randint(1, 3000)
        pieces.append(pcm[:size])
        pcm = pcm[size:]
    return pieces


async def hear(*pieces: bytes, frame_ms: int = 20) -> Heard:
    return await listen(deliver(pieces), LoudnessDetector(frame_ms))


# Framing


@pytest.mark.parametrize("frame_ms", [20, 32])
def test_frames_do_not_depend_on_the_pieces(frame_ms: int) -> None:
    pcm = random.Random(1).randbytes(50_001)
    cutter = FrameCutter(frame_ms)
    frames = [frame for piece in irregular(pcm) for frame in cutter.cut(piece)]
    size = 32 * frame_ms
    assert {len(frame) for frame in frames} == {size}
    assert b"".join(frames) == pcm[: len(pcm) // size * size]


def test_recorder_keeps_only_a_little_from_before() -> None:
    recorder = Recorder(2)
    for frame in (b"a", b"b", b"c"):
        recorder.add(frame)
    assert recorder.recording == b""
    recorder.begin()
    recorder.add(b"d")
    assert recorder.recording == b"bcd"


# Endpointing


def judge(frame_ms: int, frames: Iterable[bool]) -> tuple[EndReason | None, Endpointing]:
    endpointing = Endpointing(frame_ms)
    for frame in frames:
        reason = endpointing.add(frame)
        if reason is not None:
            return reason, endpointing
    return None, endpointing


@pytest.mark.parametrize(
    ("frame_ms", "frames", "begins"),
    [
        (20, [1, 1, 1], True),
        (20, [1, 0, 1, 0, 1], True),
        (20, [1, 1, 0, 0, 0, 1], False),
        (32, [1, 0, 1], True),
        (32, [1, 0, 0, 1], False),
    ],
)
def test_speech_begins_with_60_ms_within_100(
    frame_ms: int, frames: list[int], begins: bool
) -> None:
    _, endpointing = judge(frame_ms, map(bool, [0, 0, *frames]))
    assert endpointing.began_ms == (2 * frame_ms if begins else None)


@pytest.mark.parametrize("frame_ms", [20, 32])
def test_reasons_to_end(frame_ms: int) -> None:
    count = 30_000 // frame_ms
    reason, nothing = judge(frame_ms, [False] * count)
    assert (reason, nothing.began_ms) == ("no_speech", None)
    assert 5000 <= nothing.listened_ms < 5000 + frame_ms

    reason, endless = judge(frame_ms, [True] * count)
    assert reason == "limit"
    assert 20_000 <= endless.listened_ms < 20_000 + frame_ms

    reason, spoken = judge(frame_ms, [True] * 100 + [False] * count)
    assert (reason, spoken.ended_ms) == ("end_of_speech", 100 * frame_ms)
    assert 800 <= spoken.listened_ms - 100 * frame_ms < 800 + frame_ms


def test_short_pause_does_not_end_listening() -> None:
    reason, endpointing = judge(20, [True] * 100 + [False] * 39 + [True] + [False] * 40)
    assert (reason, endpointing.ended_ms) == ("end_of_speech", 140 * 20)


# Listening


@pytest.mark.parametrize("frame_ms", [20, 32])
async def test_recording_has_the_speech_and_a_little_before(frame_ms: int) -> None:
    pcm = silence(1.6) + speech(0.64) + silence(1)
    heard = await listen(deliver(irregular(pcm)), LoudnessDetector(frame_ms))
    assert (heard.reason, heard.speech_began, heard.speech_ended) == (
        "end_of_speech",
        1.6,
        2.24,
    )
    before = heard.recording.index(b"\x01\x10") / 32_000
    assert 0.3 <= before <= 0.45
    assert speech(0.64) in heard.recording
    assert heard.recording in pcm


async def test_nothing_is_recorded_without_speech() -> None:
    heard = await hear(silence(6))
    assert (heard.reason, heard.recording, heard.last_speech_at) == ("no_speech", b"", None)


async def test_pause_after_the_wake_word_does_not_end_listening() -> None:
    """As observed on the Donkey: a sound of 0.78 s, a pause, and only then the request."""
    sound, request = b"\x02\x20" * 12_480, speech(1.5)
    heard = await hear(silence(0.8), sound, silence(1.2), request, silence(1))
    assert heard.reason == "end_of_speech"
    assert heard.speech_began == pytest.approx(2.78, abs=0.03)
    assert request in heard.recording
    assert b"\x02\x20" not in heard.recording


async def test_short_request_without_a_pause_is_not_lost() -> None:
    """As observed on the Donkey: a question of 0.7 s, directly after the wake word."""
    heard = await hear(silence(0.8), speech(0.7), silence(5))
    assert heard.reason == "end_of_speech"
    assert (heard.speech_began, heard.speech_ended) == (0.8, 1.5)
    assert heard.listened == pytest.approx(3.5)
    assert speech(0.7) in heard.recording
    assert heard.last_speech_at is not None


async def test_request_without_a_pause_is_complete() -> None:
    heard = await hear(silence(0.8), speech(0.78), silence(0.5), speech(1), silence(1))
    assert (heard.speech_began, heard.speech_ended) == (0.8, 3.08)


async def test_late_audio_is_no_silence() -> None:
    """The Donkey delivered pieces up to 0.66 s late, and then together."""
    pieces = [speech(1), speech(1), silence(0.9)]
    heard = await listen(deliver(pieces, pause=0.9), LoudnessDetector())
    assert (heard.reason, heard.speech_ended) == ("end_of_speech", 2.0)


async def test_longest_request_can_be_transcribed() -> None:
    heard = await hear(silence(4.9), *[speech(0.5)] * 60)
    assert heard.reason == "limit"
    assert 20 <= len(heard.recording) / 32_000 < 21


async def test_error_of_the_detector_is_no_silence() -> None:
    pieces = deliver([speech(1)])
    with pytest.raises(RuntimeError, match="the detector failed"):
        await listen(pieces, LoudnessDetector(fails=True))
    with pytest.raises(StopAsyncIteration):  # It was closed.
        await anext(pieces)


async def test_audio_that_just_ends_is_a_defect() -> None:
    with pytest.raises(RuntimeError, match="the audio ended"):
        await hear(speech(0.5))


async def test_recording_is_not_shown() -> None:
    heard = await hear(speech(2), silence(1))
    assert "recording" not in repr(heard)


# The real detector


def test_webrtc_accepts_its_own_frames_only() -> None:
    detector = WebRtcDetector(2)
    assert detector.is_speech(silence(0.02)) is False
    with pytest.raises(Exception, match="processing frame"):
        detector.is_speech(silence(0.032))


async def test_webrtc_does_not_hear_speech_in_silence() -> None:
    heard = await listen(deliver([silence(6)]), WebRtcDetector(2))
    assert heard.reason == "no_speech"
