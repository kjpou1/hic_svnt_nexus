"""Cutting audio into frames, and keeping the part that was spoken."""

from collections import deque
from collections.abc import Iterator

from hic_svnt_nexus.core.audio import SPEECH_FORMAT


class FrameCutter:
    """Turns pieces of any size into frames of ``frame_ms``."""

    def __init__(self, frame_ms: int) -> None:
        self._size = SPEECH_FORMAT.bytes_per_second * frame_ms // 1000
        self._rest = b""

    def cut(self, piece: bytes) -> Iterator[bytes]:
        """Yield the frames that are complete, and keep the rest for the next piece."""
        data = self._rest + piece
        whole = len(data) - len(data) % self._size
        self._rest = data[whole:]
        for offset in range(0, whole, self._size):
            yield data[offset : offset + self._size]


class Recorder:
    """Keeps the latest frames until speech begins, and then everything."""

    def __init__(self, frames_before: int) -> None:
        self._before: deque[bytes] = deque(maxlen=frames_before)
        self._recording: bytearray | None = None

    def add(self, frame: bytes) -> None:
        if self._recording is None:
            self._before.append(frame)
        else:
            self._recording += frame

    def begin(self) -> None:
        """Keep what is there, and what follows."""
        self._recording = bytearray(b"".join(self._before))
        self._before.clear()

    def discard(self) -> None:
        """Forget the recording, and wait for speech again."""
        self._recording = None

    @property
    def recording(self) -> bytes:
        """Empty if speech never began."""
        return bytes(self._recording or b"")
