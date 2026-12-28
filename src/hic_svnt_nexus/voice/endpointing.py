"""Deciding when speech has begun and when listening ends.

It counts the length of the audio and never the time of its arrival. Pieces may arrive
late and then together, and such a gap is no silence.
"""

from collections import deque
from dataclasses import dataclass
from typing import Literal

type EndReason = Literal["end_of_speech", "limit", "no_speech"]


@dataclass(frozen=True, slots=True)
class ListeningLimits:
    """Lengths of audio in milliseconds."""

    # Speech begins with this much of it within the window.
    start_speech: int = 60
    start_window: int = 100
    # It ends after this much without any.
    end_silence: int = 800
    # How long somebody may take to begin.
    wait: int = 5_000
    # The longest request, from the beginning of its speech.
    speech: int = 20_000
    # Kept from before the window in which speech began.
    before: int = 300


LISTENING_LIMITS = ListeningLimits()


class Endpointing:
    """Judges one request from a yes or no for each of its frames."""

    def __init__(self, frame_ms: int, limits: ListeningLimits = LISTENING_LIMITS) -> None:
        self._frame_ms = frame_ms
        self._limits = limits
        window = max(1, limits.start_window // frame_ms)
        self._window: deque[bool] = deque(maxlen=window)
        self._needed = -(-limits.start_speech // frame_ms)  # Rounded up.
        self.frames_before = window + -(-limits.before // frame_ms)
        """How many frames to keep until speech begins."""
        self.listened_ms = 0
        self.began_ms: int | None = None
        """When speech began, since the beginning of the audio."""
        self.ended_ms: int | None = None
        """The end of the last frame with speech, once it has begun."""

    def add(self, speech: bool) -> EndReason | None:
        """Count one frame, and return the reason once listening has to end."""
        self.listened_ms += self._frame_ms
        if self.began_ms is None:
            self._window.append(speech)
            if sum(self._window) >= self._needed:
                frames = len(self._window) - self._window.index(True)
                self.began_ms = self.listened_ms - frames * self._frame_ms
                self.ended_ms = self.listened_ms
            elif self.listened_ms >= self._limits.wait:
                return "no_speech"
            return None
        assert self.ended_ms is not None
        if speech:
            self.ended_ms = self.listened_ms
        if self.listened_ms - self.ended_ms >= self._limits.end_silence:
            return "end_of_speech"
        if self.listened_ms - self.began_ms >= self._limits.speech:
            return "limit"
        return None
