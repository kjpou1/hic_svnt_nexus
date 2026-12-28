"""The contract for detecting speech, independent of who implements it."""

from collections.abc import Callable
from typing import Protocol


class VoiceActivityDetector(Protocol):
    """Judges the audio of one request, in order. Do not reuse it for another one.

    It says that somebody speaks, and nothing about what is said or by whom.
    """

    @property
    def frame_ms(self) -> int:
        """The length of the frames that it accepts."""
        ...

    def is_speech(self, frame: bytes) -> bool:
        """Judge exactly one frame in ``SPEECH_FORMAT``."""
        ...


type DetectorFactory = Callable[[], VoiceActivityDetector]
