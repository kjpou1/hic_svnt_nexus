"""Listening to one request: from the microphone's audio to a recording of speech."""

import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field

from hic_svnt_nexus.voice.audio import FrameCutter, Recorder
from hic_svnt_nexus.voice.endpointing import (
    LISTENING_LIMITS,
    Endpointing,
    EndReason,
    ListeningLimits,
)
from hic_svnt_nexus.voice.vad import VoiceActivityDetector


@dataclass(frozen=True, slots=True)
class Heard:
    """The result of listening. Times without a clock are seconds of audio."""

    reason: EndReason
    # Since the beginning of the audio. None if nothing was taken for speech.
    speech_began: float | None
    speech_ended: float | None
    listened: float
    # The share of all frames that the detector took for speech.
    speech_share: float
    # When the last frame with speech was read, on the clock of ``time.monotonic``.
    last_speech_at: float | None
    # In SPEECH_FORMAT, with a little from before the speech. Empty without speech.
    recording: bytes = field(repr=False)


async def listen(
    pieces: AsyncGenerator[bytes],
    detector: VoiceActivityDetector,
    limits: ListeningLimits = LISTENING_LIMITS,
) -> Heard:
    """Read ``pieces``, such as of ``VoiceRequest.audio``, until speech has ended.

    Closes ``pieces``, but not the microphone. An error of the detector goes on to the
    caller, because it is no silence.
    """
    cutter = FrameCutter(detector.frame_ms)
    endpointing = Endpointing(detector.frame_ms, limits)
    recorder = Recorder(endpointing.frames_before)
    frames = frames_with_speech = 0
    last_speech_at: float | None = None
    # What was heard first, until it is clear whether more follows.
    lead_in: tuple[bytes, float | None] = (b"", None)
    async with aclosing(pieces):
        async for piece in pieces:
            read_at = time.monotonic()
            for frame in cutter.cut(piece):
                speech = detector.is_speech(frame)
                frames += 1
                frames_with_speech += speech
                recorder.add(frame)
                waiting = endpointing.began_ms is None
                reason = endpointing.add(speech)
                if endpointing.began_ms is not None:
                    if waiting and reason is None:
                        recorder.begin()
                    if speech:
                        last_speech_at = read_at
                elif not waiting:
                    lead_in = (recorder.recording, last_speech_at)
                    recorder.discard()
                    last_speech_at = None
                if reason is not None:
                    recording = recorder.recording
                    if waiting and endpointing.began_ms is not None:
                        recording, last_speech_at = lead_in  # Nothing followed.
                    return Heard(
                        reason,
                        _seconds(endpointing.began_ms),
                        _seconds(endpointing.ended_ms),
                        endpointing.listened_ms / 1000,
                        frames_with_speech / frames,
                        last_speech_at,
                        recording,
                    )
    raise RuntimeError("the audio ended before listening did")


def _seconds(milliseconds: int | None) -> float | None:
    return None if milliseconds is None else milliseconds / 1000
