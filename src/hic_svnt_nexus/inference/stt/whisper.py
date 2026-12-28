"""Speech recognition with the Whisper service, by OpenAI's transcription endpoint."""

import io
import wave
from collections.abc import Mapping
from contextlib import aclosing
from typing import cast

import httpx

from hic_svnt_nexus.core.audio import SPEECH_FORMAT
from hic_svnt_nexus.inference.protocols.ndjson import NdjsonError, parse_object
from hic_svnt_nexus.inference.speech import SpeechService
from hic_svnt_nexus.voice.speech import SpeechError, Transcript, check_recording

_MAX_ANSWER_BYTES = 64 * 1024


class WhisperTranscriber:
    """A ``SpeechToText``. The service, and not Nexus, chooses its model.

    See ``SpeechService`` about ``client`` and ``timeout``.
    """

    def __init__(self, client: httpx.AsyncClient, base_url: str, timeout: float) -> None:
        url = f"{base_url.rstrip('/')}/v1/audio/transcriptions"
        self._service = SpeechService(client, url, timeout)

    async def transcribe(self, pcm: bytes) -> Transcript:
        """Transcribe one recording; see ``SpeechToText``."""
        check_recording(pcm)

        def prepare() -> Mapping[str, object]:
            # The service writes the name of the file to its log.
            file = ("speech.wav", _to_wav(pcm), "audio/wav")
            return {"files": {"file": file}, "data": {"response_format": "json"}}

        answer = bytearray()
        async with aclosing(self._service.exchange(prepare)) as chunks:
            async for chunk in chunks:
                if len(answer) + len(chunk) > _MAX_ANSWER_BYTES:
                    raise SpeechError("invalid_response")
                answer += chunk
        transcript = _read(answer)
        if transcript is None:
            raise SpeechError("invalid_response")
        return transcript


def _to_wav(pcm: bytes) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as writer:
        writer.setframerate(SPEECH_FORMAT.rate)
        writer.setsampwidth(SPEECH_FORMAT.width)
        writer.setnchannels(SPEECH_FORMAT.channels)
        writer.writeframes(pcm)
    return file.getvalue()


def _read(answer: bytearray) -> Transcript | None:
    """Return the transcript, or ``None`` if the answer is invalid.

    It raises nothing, because the original errors may hold the text.
    """
    try:
        fields = parse_object(answer)
        text, language = fields.get("text"), fields.get("language")
        # Not every service of this kind reports it.
        probability = fields.get("language_probability")
        known = probability is None or type(probability) in (int, float)
        if isinstance(text, str) and isinstance(language, str) and known:
            return Transcript(text.strip(), language, cast("float | None", probability))
    except (NdjsonError, ValueError):
        pass
    return None
