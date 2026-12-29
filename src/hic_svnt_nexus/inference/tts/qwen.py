"""Speech synthesis with the Qwen3-TTS service, by its streaming endpoint."""

import array
import base64
import math
import sys
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from dataclasses import dataclass, field

import httpx

from hic_svnt_nexus.core.audio import AudioFormat
from hic_svnt_nexus.inference.speech import SpeechService
from hic_svnt_nexus.voice.speech import SpeechError, check_reply

# The service accepts 10,000,000 characters of base64.
MAX_REFERENCE_AUDIO_BYTES = 7_000_000
MAX_REFERENCE_TEXT_CHARACTERS = 1000

_FORMAT = AudioFormat(rate=24_000, width=2, channels=1)
_HEADERS = {"X-Audio-Format": "pcm_f32le", "X-Sample-Rate": "24000", "X-Audio-Channels": "1"}
_FLOAT_BYTES = 4
# Seconds of audio in each piece. An abandoned request ends after the current one.
_STREAMING_INTERVAL = 0.5


@dataclass(frozen=True, slots=True)
class ReferenceVoice:
    """A recording of the voice to speak with, and its exact words."""

    audio: bytes = field(repr=False)
    text: str = field(repr=False)
    # For diagnostics.
    name: str = "unnamed"

    def __post_init__(self) -> None:
        if not 0 < len(self.audio) <= MAX_REFERENCE_AUDIO_BYTES:
            raise ValueError(f"reference_audio needs 1 to {MAX_REFERENCE_AUDIO_BYTES} bytes")
        if not self.text.strip() or len(self.text) > MAX_REFERENCE_TEXT_CHARACTERS:
            raise ValueError(
                f"reference_text needs 1 to {MAX_REFERENCE_TEXT_CHARACTERS} characters"
            )


@dataclass(frozen=True, slots=True)
class Voices:
    """The voice for each language, and the one for all others."""

    default: ReferenceVoice
    by_language: Mapping[str, ReferenceVoice] = field(default_factory=dict[str, ReferenceVoice])

    def get(self, language: str) -> ReferenceVoice:
        return self.by_language.get(language, self.default)


class QwenSynthesizer:
    """A ``TextToSpeech`` that chooses its voice by the language of the reply.

    With ``seed``, the same text gives the same audio. See ``SpeechService`` about
    ``client`` and ``timeout``.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        timeout: float,
        voices: Voices,
        seed: int | None = None,
    ) -> None:
        self._service = SpeechService(client, f"{base_url.rstrip('/')}/stream", timeout)
        self._voices = voices
        # Encoded once, by the identity of a voice.
        self._references = {
            id(voice): base64.b64encode(voice.audio).decode("ascii")
            for voice in (voices.default, *voices.by_language.values())
        }
        self._settings: dict[str, object] = {"streaming_interval": _STREAMING_INTERVAL}
        if seed is not None:
            if not 1 <= seed <= 1000:  # Others are refused by the service.
                raise ValueError("seed must be 1 to 1000")
            self._settings["seed"] = seed

    @property
    def audio_format(self) -> AudioFormat:
        return _FORMAT

    def voice_for(self, language: str) -> str:
        return self._voices.get(language).name

    async def synthesize(self, text: str, language: str) -> AsyncGenerator[bytes]:
        """Yield the reply as it arrives; see ``TextToSpeech``."""
        check_reply(text, language)
        voice = self._voices.get(language)

        def prepare() -> Mapping[str, object]:
            content: dict[str, object] = {
                "text": text,
                "language": language,
                "audio_base64": self._references[id(voice)],
                # Its presence selects the way of cloning that was measured.
                "reference_text": voice.text,
            }
            return {"json": self._settings | content}

        rest = b""
        async with aclosing(self._service.exchange(prepare, _HEADERS)) as chunks:
            async for chunk in chunks:
                data = rest + chunk
                whole = len(data) - len(data) % _FLOAT_BYTES
                rest = data[whole:]
                if whole:
                    yield _to_pcm16(data[:whole])
        if rest:
            raise SpeechError("invalid_response")


def _to_pcm16(data: bytes) -> bytes:
    """Convert little-endian 32-bit floats, limiting them to the range of a sample."""
    values = array.array("f", data)
    if sys.byteorder == "big":
        values.byteswap()
    if not all(map(math.isfinite, values)):
        raise SpeechError("invalid_response")
    samples = array.array("h", (round(max(-1.0, min(1.0, value)) * 32767) for value in values))
    if sys.byteorder == "big":
        samples.byteswap()
    return samples.tobytes()
