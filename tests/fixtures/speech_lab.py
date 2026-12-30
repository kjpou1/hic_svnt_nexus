"""Speech services for the Lab that follow a script, and samples without speech."""

import wave
from collections.abc import AsyncGenerator
from pathlib import Path

from fixtures.inference import Pause

from hic_svnt_nexus.core.audio import AudioFormat
from hic_svnt_nexus.lab import speech as lab
from hic_svnt_nexus.voice.speech import SpeechError, SpeechErrorCode, Transcript

TONE = b"\x00\x20" * 12_000  # Half a second, at a quarter of the loudest level.


class ScriptedSpeech:
    """Both contracts at once. Whether an exchange was closed shows in ``active``."""

    def __init__(self) -> None:
        self.understood = "nothing"
        self.language = "en"
        self.language_probability: float | None = None
        self.language_probabilities: dict[str, float] | None = None
        self.pieces = [TONE, TONE]
        self.error: SpeechErrorCode | None = None
        self.pause: Pause | None = None
        self.recordings: list[bytes] = []
        self.requested: list[tuple[str, str]] = []
        self.voices: list[str | None] = []
        self.active = 0

    async def _work(self) -> None:
        if self.pause is not None:
            self.pause.entered.set()
            await self.pause.open.wait()
        if self.error is not None:
            raise SpeechError(self.error)

    async def transcribe(self, pcm: bytes) -> Transcript:
        self.recordings.append(pcm)
        self.active += 1
        try:
            await self._work()
        finally:
            self.active -= 1
        return Transcript(
            self.understood,
            self.language,
            self.language_probability,
            self.language_probabilities,
        )

    @property
    def audio_format(self) -> AudioFormat:
        return AudioFormat(rate=24_000, width=2, channels=1)

    def voice_for(self, language: str, voice: str | None = None) -> str:
        return voice or f"voice-{language}"

    def gain_for(self, language: str, voice: str | None = None) -> float:
        return 0 if voice is None else 3

    async def prepare(self) -> None:
        """There is nothing to find out."""

    async def synthesize(
        self, text: str, language: str, voice: str | None = None
    ) -> AsyncGenerator[bytes]:
        self.requested.append((text, language))
        self.voices.append(voice)
        self.active += 1
        try:
            for piece in self.pieces:
                yield piece
            await self._work()
        finally:
            self.active -= 1


def write_sample(name: lab.Sample, pcm: bytes = bytes(32_000), rate: int = 16_000) -> Path:
    """Write a sample where the Lab looks for it, below the current folder."""
    lab.SAMPLE_FOLDER.mkdir(parents=True, exist_ok=True)
    path = lab.SAMPLE_FOLDER / f"{name}.wav"
    with wave.open(str(path), "wb") as writer:
        writer.setparams((1, 2, rate, 0, "NONE", ""))
        writer.writeframes(pcm)
    return path
