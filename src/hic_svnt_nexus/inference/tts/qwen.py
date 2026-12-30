"""Speech synthesis with the Qwen3-TTS service, by its streaming endpoint."""

import array
import asyncio
import base64
import json
import math
import sys
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any

import httpx

from hic_svnt_nexus.core.audio import AudioFormat
from hic_svnt_nexus.inference.speech import SpeechService
from hic_svnt_nexus.voice.speech import SpeechError, SpeechErrorCode, check_reply

# The service accepts 10,000,000 characters of base64.
MAX_REFERENCE_AUDIO_BYTES = 7_000_000
MAX_REFERENCE_TEXT_CHARACTERS = 1000

_FORMAT = AudioFormat(rate=24_000, width=2, channels=1)
_HEADERS = {"X-Audio-Format": "pcm_f32le", "X-Sample-Rate": "24000", "X-Audio-Channels": "1"}
_FLOAT_BYTES = 4
# Seconds of audio in each piece. An abandoned request ends after the current one.
_STREAMING_INTERVAL = 0.5
_GAIN = "output_gain_db"
# Capabilities are fixed when the service starts, and it answers while it speaks.
_CAPABILITIES_TIMEOUT = 5.0
_MAX_CAPABILITIES_BYTES = 1_000_000


@dataclass(frozen=True, slots=True)
class ReferenceVoice:
    """A recording of the voice to speak with, and its exact words."""

    audio: bytes = field(repr=False)
    text: str = field(repr=False)
    # For diagnostics.
    name: str = "unnamed"
    # In decibels. The service applies it to what it has synthesized, not to ``audio``.
    gain_db: float = 0.0
    # As the service wants it. Encoded once, by whoever reads the recording.
    encoded: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if not 0 < len(self.audio) <= MAX_REFERENCE_AUDIO_BYTES:
            raise ValueError(f"reference_audio needs 1 to {MAX_REFERENCE_AUDIO_BYTES} bytes")
        if not self.text.strip() or len(self.text) > MAX_REFERENCE_TEXT_CHARACTERS:
            raise ValueError(
                f"reference_text needs 1 to {MAX_REFERENCE_TEXT_CHARACTERS} characters"
            )
        object.__setattr__(self, "encoded", base64.b64encode(self.audio).decode("ascii"))


@dataclass(frozen=True, slots=True)
class Voices:
    """The voice for each language, and the one for all others."""

    default: ReferenceVoice
    by_language: Mapping[str, ReferenceVoice] = field(default_factory=dict[str, ReferenceVoice])
    # Further ones that may be asked for, by language and name.
    approved: Mapping[tuple[str, str], ReferenceVoice] = field(
        default_factory=dict[tuple[str, str], ReferenceVoice]
    )

    def get(self, language: str, name: str | None = None) -> ReferenceVoice:
        if name is not None:
            return self.approved[language, name]  # Never another one instead.
        return self.by_language.get(language, self.default)

    def all(self) -> tuple[ReferenceVoice, ...]:
        return (self.default, *self.by_language.values(), *self.approved.values())


class QwenSynthesizer:
    """A ``TextToSpeech`` that knows a default voice for each language of a reply.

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
        self._client = client
        self._capabilities_url = f"{base_url.rstrip('/')}/capabilities"
        # The gains that the service supports, once that is known.
        self._gains: tuple[float, float] | None = None
        self._is_known = False
        self._settings: dict[str, object] = {"streaming_interval": _STREAMING_INTERVAL}
        if seed is not None:
            if not 1 <= seed <= 1000:  # Others are refused by the service.
                raise ValueError("seed must be 1 to 1000")
            self._settings["seed"] = seed

    @property
    def audio_format(self) -> AudioFormat:
        return _FORMAT

    def voice_for(self, language: str, voice: str | None = None) -> str:
        return self._voices.get(language, voice).name

    def gain_for(self, language: str, voice: str | None = None) -> float:
        return self._voices.get(language, voice).gain_db

    def use(self, voices: Voices) -> None:
        """Speak with ``voices`` from the next reply on. One that has begun keeps its voice.

        The adapter stays the same, so there is still only one request at a time.
        """
        self._voices = voices
        self._is_known = False  # The service may have been updated meanwhile.

    async def prepare(self) -> None:
        """Ask for the capabilities; see ``TextToSpeech``. Kept until the voices change."""
        await self._discover_once()
        for voice in self._voices.all():
            self._check_gain(voice)

    async def _discover_once(self) -> None:
        if not self._is_known:
            self._gains = await self._discover_gains()
            self._is_known = True

    def _check_gain(self, voice: ReferenceVoice) -> None:
        if voice.gain_db == 0:
            return
        if self._gains is None or not self._gains[0] <= voice.gain_db <= self._gains[1]:
            raise SpeechError("gain_unsupported")

    async def _discover_gains(self) -> tuple[float, float] | None:
        """Return the range of gains, or ``None`` if the service has no such parameter."""
        failure: SpeechErrorCode
        try:
            async with (
                asyncio.timeout(_CAPABILITIES_TIMEOUT),
                self._client.stream(
                    "GET",
                    self._capabilities_url,
                    headers={"Accept-Encoding": "identity"},
                    follow_redirects=False,
                ) as response,
            ):
                if response.status_code == 404:
                    return None
                content = bytearray()
                async for chunk in response.aiter_raw():
                    content += chunk
                    if len(content) > _MAX_CAPABILITIES_BYTES:
                        break
            if response.status_code == 200:
                return _read_gains(json.loads(content))
            failure = "service_error"
        except (TimeoutError, httpx.TimeoutException):
            failure = "timeout"
        except (OSError, httpx.TransportError):
            failure = "unavailable"
        except (ValueError, RecursionError):
            failure = "invalid_response"
        raise SpeechError(failure)

    async def synthesize(
        self, text: str, language: str, voice: str | None = None
    ) -> AsyncGenerator[bytes]:
        """Yield the reply as it arrives; see ``TextToSpeech``."""
        check_reply(text, language)
        reference = self._voices.get(language, voice)
        if reference.gain_db != 0:
            await self._discover_once()  # The service may not have answered at the start.
            self._check_gain(reference)

        def prepare() -> Mapping[str, object]:
            content: dict[str, object] = {
                "text": text,
                "language": language,
                "audio_base64": reference.encoded,
                # Its presence selects the way of cloning that was measured.
                "reference_text": reference.text,
            }
            if reference.gain_db != 0:  # Services without this parameter refuse it.
                content[_GAIN] = reference.gain_db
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


def _read_gains(capabilities: Any) -> tuple[float, float] | None:
    """Find the gain among the parameters, which the service lists for all its endpoints."""
    match capabilities:
        case {"parameters": [*parameters]}:
            for parameter in parameters:
                match parameter:
                    case {
                        "name": str(name),
                        "min": int() | float() as lowest,
                        "max": int() | float() as highest,
                    } if name == _GAIN:
                        return lowest, highest
                    case _:
                        continue
        case _:
            pass
    return None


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
