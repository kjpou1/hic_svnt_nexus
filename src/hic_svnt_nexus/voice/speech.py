"""Contracts for speech recognition and synthesis, independent of services."""

import re
from collections.abc import AsyncGenerator, Iterable, Mapping
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Literal, Protocol, get_args

from hic_svnt_nexus.core.audio import MAX_REPLY_SECONDS, SPEECH_FORMAT, AudioFormat

SpeechErrorCode = Literal[
    "busy", "timeout", "unavailable", "invalid_response", "service_error", "gain_unsupported"
]

MAX_RECORDING_SECONDS = 30.0
MAX_REPLY_CHARACTERS = 1000
MAX_TRANSCRIPT_CHARACTERS = 4000
MIN_REPLY_SECONDS = 0.1
# Whisper knows about 100.
MAX_LANGUAGES = 200
TOP_LANGUAGES = 5
# For rounding, because the probabilities of all languages together are 1.
_MAX_SUM = 1.01

_MAX_RECORDING_BYTES = int(MAX_RECORDING_SECONDS * SPEECH_FORMAT.bytes_per_second)
_LANGUAGE = re.compile(r"[a-z]{2,3}")
# Halves of a character, which cannot be encoded as UTF-8.
_SURROGATES = re.compile(r"[\ud800-\udfff]")


class SpeechError(Exception):
    """A speech service failed. Holds only a known code, never text or audio.

    Raise it after leaving the handler of the original error, which may hold both.
    """

    def __init__(self, code: SpeechErrorCode) -> None:
        if code not in get_args(SpeechErrorCode):
            # The rejected value is not shown: it may be text from a service.
            raise ValueError("unknown speech error code")
        super().__init__(code)
        self.code: SpeechErrorCode = code


@dataclass(frozen=True, slots=True)
class LanguageProbabilities:
    """The part of a distribution that is worth keeping. Evidence only: it decides nothing."""

    # The most probable ones of all languages, highest first.
    top: Mapping[str, float]
    # Each configured one, by its code. ``None`` if the service did not name it.
    configured: Mapping[str, float | None]


@dataclass(frozen=True, slots=True)
class Transcript:
    """What a service understood. ``ValueError`` if it breaks the rules for one."""

    # Without surrounding blanks. Empty if nothing was understood.
    text: str = field(repr=False)
    # As reported by the service, such as "en"; not necessarily one that Nexus supports.
    language: str
    # How sure the service is of the language, from 0 to 1. ``None`` if it does not say.
    # Low values mean that there was probably no speech, whatever the text says.
    language_probability: float | None = None
    # The same for all languages that the service has considered, or ``None``.
    language_probabilities: Mapping[str, float] | None = None

    def __post_init__(self) -> None:
        if self.language_probabilities is not None:
            check_language_probabilities(self.language_probabilities)
        if self.language_probability is not None and not 0 <= self.language_probability <= 1:
            raise ValueError("a probability is a number from 0 to 1")
        if len(self.text) > MAX_TRANSCRIPT_CHARACTERS:
            raise ValueError("the transcript is too long")
        if _SURROGATES.search(self.text):
            raise ValueError("the transcript is not valid text")
        _check_language(self.language)

    def summarize_languages(self, configured: Iterable[str]) -> LanguageProbabilities | None:
        """Return the most probable and the ``configured`` languages, if there are any."""
        known = self.language_probabilities
        if known is None:
            return None
        ranked = sorted(known.items(), key=lambda item: (-item[1], item[0]))
        return LanguageProbabilities(
            dict(ranked[:TOP_LANGUAGES]), {code: known.get(code) for code in sorted(configured)}
        )


@dataclass(frozen=True, slots=True)
class Speech:
    """A complete reply that may be played."""

    pcm: bytes = field(repr=False)
    audio_format: AudioFormat


class SpeechToText(Protocol):
    """Whoever implements it calls ``check_recording`` before anything else."""

    async def transcribe(self, pcm: bytes) -> Transcript:
        """Transcribe one recording in ``SPEECH_FORMAT``.

        Raises ``SpeechError``, and ``ValueError`` for a recording out of bounds. To
        limit the time further, cancel the call, for example with ``asyncio.timeout``.
        """
        ...


class TextToSpeech(Protocol):
    """Whoever implements it calls ``check_reply`` before anything else."""

    @property
    def audio_format(self) -> AudioFormat:
        """The format of all pieces, which is 16 bits wide."""
        ...

    def voice_for(self, language: str, voice: str | None = None) -> str:
        """The name of the voice that ``synthesize`` would use, for diagnostics."""
        ...

    def gain_for(self, language: str, voice: str | None = None) -> float:
        """The gain in decibels that ``synthesize`` would ask for, for diagnostics."""
        ...

    async def prepare(self) -> None:
        """Ask the service what it supports, and remember that.

        Raises ``SpeechError``: ``gain_unsupported`` if a voice cannot be used as
        configured. Optional, because ``synthesize`` does the same when it has to know.
        """
        ...

    def synthesize(
        self, text: str, language: str, voice: str | None = None
    ) -> AsyncGenerator[bytes]:
        """Yield whole samples, in pieces of any size, as they arrive.

        ``voice`` names one that is approved for ``language``. Any other one is a
        ``LookupError``. Without it, the default voice of the language speaks.

        Raises like ``transcribe``, with the first step at the earliest. The consumer
        closes the generator, with ``aclosing``. While it holds a piece, no time limit
        can act, and the service stays taken; so never wait for a client meanwhile.
        ``collect_speech`` follows these rules.
        """
        ...


async def collect_speech(
    tts: TextToSpeech, text: str, language: str, voice: str | None = None
) -> Speech:
    """Synthesize the whole reply, and return it only if it may be played.

    The service is free again when this returns, whoever waits for the result.
    """
    audio_format = tts.audio_format
    max_bytes = int(MAX_REPLY_SECONDS * audio_format.bytes_per_second)
    pcm = bytearray()
    async with aclosing(tts.synthesize(text, language, voice)) as pieces:
        async for piece in pieces:
            if len(pcm) + len(piece) > max_bytes:
                raise SpeechError("invalid_response")
            pcm += piece
    if len(pcm) < MIN_REPLY_SECONDS * audio_format.bytes_per_second:
        raise SpeechError("invalid_response")
    if pcm.count(0) == len(pcm):  # Digital silence.
        raise SpeechError("invalid_response")
    return Speech(bytes(pcm), audio_format)


def check_recording(pcm: bytes) -> None:
    """Raise ``ValueError`` unless ``pcm`` may be transcribed."""
    if not pcm or len(pcm) % SPEECH_FORMAT.width:
        raise ValueError("a recording needs whole samples, and at least one")
    if len(pcm) > _MAX_RECORDING_BYTES:
        raise ValueError(f"a recording may last {MAX_RECORDING_SECONDS:g} seconds at most")


def check_reply(text: str, language: str) -> None:
    """Raise ``ValueError`` unless ``text`` may be synthesized."""
    if not text.strip():
        raise ValueError("a reply needs text")
    if len(text) > MAX_REPLY_CHARACTERS:
        raise ValueError(f"a reply may have {MAX_REPLY_CHARACTERS} characters at most")
    if _SURROGATES.search(text):
        raise ValueError("a reply must be valid text")
    _check_language(language)


def check_language_probabilities(probabilities: Mapping[str, float]) -> None:
    """Raise ``ValueError``, without any value, unless this can be a distribution."""
    if not 0 < len(probabilities) <= MAX_LANGUAGES:
        raise ValueError(f"a distribution has 1 to {MAX_LANGUAGES} languages")
    for language, probability in probabilities.items():
        _check_language(language)
        if not 0 <= probability <= 1:  # Also refuses NaN.
            raise ValueError("a probability is a number from 0 to 1")
    if sum(probabilities.values()) > _MAX_SUM:
        raise ValueError("the probabilities of all languages together are 1 at most")


def _check_language(language: str) -> None:
    if not _LANGUAGE.fullmatch(language):
        raise ValueError("a language is a code of two or three lower-case letters")
