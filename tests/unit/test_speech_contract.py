"""The contracts for speech, and collecting a reply, without any service."""

import asyncio
from collections.abc import AsyncGenerator

import pytest

from hic_svnt_nexus.core.audio import AudioFormat
from hic_svnt_nexus.voice.speech import (
    MAX_REPLY_CHARACTERS,
    MAX_TRANSCRIPT_CHARACTERS,
    Speech,
    SpeechError,
    Transcript,
    check_recording,
    check_reply,
    collect_speech,
)

SECRET = "s3cret mark"
SECOND = b"\x01\x02" * 24_000


class ScriptedTts:
    """Yields its pieces, and records when it is finished or closed."""

    def __init__(self, *pieces: bytes | Exception) -> None:
        self._pieces = pieces
        self.yielded = 0
        self.taken = False

    @property
    def audio_format(self) -> AudioFormat:
        return AudioFormat(24_000, 2, 1)

    async def prepare(self) -> None: ...

    def voice_for(self, language: str, voice: str | None = None) -> str:
        return "test"

    def gain_for(self, language: str, voice: str | None = None) -> float:
        return 0

    async def synthesize(
        self, text: str, language: str, voice: str | None = None
    ) -> AsyncGenerator[bytes]:
        self.taken = True
        try:
            for piece in self._pieces:
                if isinstance(piece, Exception):
                    raise piece
                self.yielded += 1
                yield piece
        finally:
            await asyncio.sleep(0)  # Closing takes a moment, as for a connection.
            self.taken = False


def test_unknown_error_code_is_not_repeated() -> None:
    with pytest.raises(ValueError) as caught:
        SpeechError(SECRET)  # pyright: ignore[reportArgumentType]
    assert SECRET not in str(caught.value)


def test_representations_have_no_content() -> None:
    speech = Speech(SECRET.encode(), AudioFormat(24_000, 2, 1))
    assert "s3cret" not in f"{Transcript(SECRET, 'en')!r}{speech!r}"


@pytest.mark.parametrize("text", ["", "a" * MAX_TRANSCRIPT_CHARACTERS])
@pytest.mark.parametrize("language", ["en", "haw"])
def test_valid_transcripts(text: str, language: str) -> None:
    assert Transcript(text, language).text == text


@pytest.mark.parametrize(
    ("text", "language"),
    [
        (SECRET + "a" * MAX_TRANSCRIPT_CHARACTERS, "en"),
        (SECRET + "\ud800", "en"),
        *((SECRET, language) for language in ("", "EN", "e", "engl", "en\n", "e1")),
    ],
)
def test_invalid_transcripts(text: str, language: str) -> None:
    with pytest.raises(ValueError) as caught:
        Transcript(text, language)
    assert SECRET not in str(caught.value)


@pytest.mark.parametrize(
    "probabilities", [{}, {"EN": 0.5}, {"en": 1.5}, {"en": float("nan")}, {"en": 0.8, "it": 0.8}]
)
def test_invalid_language_probabilities(probabilities: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        Transcript("words", "en", None, probabilities)


def test_summary_of_languages() -> None:
    assert Transcript("words", "en", 0.9).summarize_languages({"en"}) is None
    probabilities = {
        "nl": 0.01,
        "en": 0.4,
        "de": 0.3,
        "fr": 0.15,
        "pt": 0.1,
        "la": 0.02,
        "it": 0.01,
    }
    summary = Transcript("words", "en", 0.4, probabilities).summarize_languages({"it", "en", "es"})
    assert summary is not None
    assert list(summary.top) == ["en", "de", "fr", "pt", "la"]
    # Also those that are improbable, or that the service does not know.
    assert summary.configured == {"en": 0.4, "es": None, "it": 0.01}


@pytest.mark.parametrize("size", [2, 960_000])
def test_valid_recordings(size: int) -> None:
    check_recording(bytes(size))


@pytest.mark.parametrize("size", [0, 1, 3, 960_002])
def test_invalid_recordings(size: int) -> None:
    with pytest.raises(ValueError):
        check_recording(bytes(size))


@pytest.mark.parametrize("text", ["a", "è" * MAX_REPLY_CHARACTERS])
def test_valid_replies(text: str) -> None:
    check_reply(text, "it")


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("", "en"),
        (" \n", "en"),
        (SECRET + "a" * MAX_REPLY_CHARACTERS, "en"),
        (SECRET + "\udfff", "en"),
        (SECRET, "English"),
        (SECRET, ""),
    ],
)
def test_invalid_replies(text: str, language: str) -> None:
    with pytest.raises(ValueError) as caught:
        check_reply(text, language)
    assert SECRET not in str(caught.value)


# Collecting a reply


@pytest.mark.parametrize(
    "pieces",
    [[SECOND[:4800]], [b"", SECOND, SECOND[:2]], [SECOND] * 60],
    ids=["shortest", "pieces", "longest"],
)
async def test_complete_reply(pieces: list[bytes]) -> None:
    tts = ScriptedTts(*pieces)
    assert await collect_speech(tts, "Hi", "en") == Speech(b"".join(pieces), tts.audio_format)
    assert not tts.taken


@pytest.mark.parametrize(
    "pieces",
    [[], [SECOND[:4798]], [bytes(48_000)], [*[SECOND] * 60, SECOND[:2]]],
    ids=["empty", "too short", "silent", "too long"],
)
async def test_reply_that_must_not_be_played(pieces: list[bytes]) -> None:
    tts = ScriptedTts(*pieces)
    with pytest.raises(SpeechError) as caught:
        await collect_speech(tts, "Hi", "en")
    assert caught.value.code == "invalid_response"
    assert not tts.taken


async def test_endless_reply_is_closed_at_its_limit() -> None:
    tts = ScriptedTts(*[SECOND] * 1000)
    with pytest.raises(SpeechError):
        await collect_speech(tts, "Hi", "en")
    assert tts.yielded == 61
    assert not tts.taken


@pytest.mark.parametrize("error", [SpeechError("unavailable"), RuntimeError("a defect")])
async def test_failure_goes_on(error: Exception) -> None:
    tts = ScriptedTts(SECOND, error)
    with pytest.raises(type(error)) as caught:
        await collect_speech(tts, "Hi", "en")
    assert caught.value is error
    assert not tts.taken
