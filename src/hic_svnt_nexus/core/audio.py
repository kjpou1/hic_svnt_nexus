"""Audio formats that devices and speech services share."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AudioFormat:
    """PCM audio format."""

    rate: int
    width: int
    channels: int

    @property
    def bytes_per_second(self) -> int:
        return self.rate * self.width * self.channels


SPEECH_FORMAT = AudioFormat(rate=16_000, width=2, channels=1)
"""The format of recorded speech: in every voice request, and for every transcription."""

MAX_REPLY_SECONDS = 60.0
