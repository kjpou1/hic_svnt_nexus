"""A detector that takes everything but digital silence for speech."""

from hic_svnt_nexus.core.audio import SPEECH_FORMAT


class LoudnessDetector:
    def __init__(self, frame_ms: int = 20, fails: bool = False) -> None:
        self.frame_ms = frame_ms
        self.fails = fails
        self.frames = 0

    def is_speech(self, frame: bytes) -> bool:
        assert len(frame) == SPEECH_FORMAT.bytes_per_second * self.frame_ms // 1000
        if self.fails:
            raise RuntimeError("the detector failed")
        self.frames += 1
        return any(frame)


def silence(seconds: float) -> bytes:
    return bytes(round(seconds * SPEECH_FORMAT.rate) * SPEECH_FORMAT.width)


def speech(seconds: float) -> bytes:
    return b"\x01\x10" * round(seconds * SPEECH_FORMAT.rate)
