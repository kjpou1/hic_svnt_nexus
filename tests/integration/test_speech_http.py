"""The speech adapters with HTTPX's real transport and scripted services on loopback."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing, asynccontextmanager

import pytest
from fixtures.inference import Pause
from fixtures.satellite import eventually
from fixtures.speech import (
    RECORDING,
    REPLY,
    TRANSCRIPT,
    TTS_HEADERS,
    VOICE,
    VOICES,
    answer,
    floats,
)
from fixtures.speech_server import SpeechServer, chunk, head, speech_serving
from fixtures.tasks import running

from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.inference.stt.whisper import WhisperTranscriber
from hic_svnt_nexus.inference.tts.qwen import QwenSynthesizer
from hic_svnt_nexus.voice.speech import SpeechError, Transcript, collect_speech

SECOND = floats(0.5) * 24_000


END = chunk(b"")
TRANSCRIBED = [head() + chunk(answer()) + END]
SPOKEN = [head(headers=TTS_HEADERS) + chunk(SECOND), chunk(SECOND) + END]


@pytest.fixture
async def server() -> AsyncGenerator[SpeechServer]:
    async with speech_serving() as server:
        yield server


@asynccontextmanager
async def adapters(
    server: SpeechServer, seconds: float = 10
) -> AsyncGenerator[tuple[WhisperTranscriber, QwenSynthesizer]]:
    async with create_inference_client() as client:
        yield (
            WhisperTranscriber(client, server.url, seconds),
            QwenSynthesizer(client, server.url, seconds, VOICES),
        )


async def test_both_services_over_a_real_connection(server: SpeechServer) -> None:
    async with adapters(server) as (stt, tts):
        for _ in range(2):  # Each exchange has a connection of its own.
            server.answer = TRANSCRIBED
            assert await stt.transcribe(RECORDING) == Transcript(TRANSCRIPT, "en")
            server.answer = SPOKEN
            speech = await collect_speech(tts, REPLY, "en")
            assert len(speech.pcm) == 2 * speech.audio_format.bytes_per_second
    recognition, synthesis = server.requests[:2]
    assert recognition.startswith(b"POST /v1/audio/transcriptions HTTP/1.1\r\n")
    assert RECORDING in recognition
    assert synthesis.startswith(b"POST /stream HTTP/1.1\r\n")
    assert json.loads(synthesis.split(b"\r\n\r\n", 1)[1])["text"] == REPLY


async def test_connection_that_is_cut_in_the_middle(server: SpeechServer) -> None:
    async with adapters(server) as (stt, tts):
        server.answer = [head() + chunk(answer()[:10])]
        with pytest.raises(SpeechError) as caught:
            await stt.transcribe(RECORDING)
        assert caught.value.code == "invalid_response"
        # Enough audio for a valid reply, but no regular end.
        server.answer = SPOKEN[:1]
        with pytest.raises(SpeechError) as caught:
            await collect_speech(tts, REPLY, "en")
        assert caught.value.code == "invalid_response"


async def test_service_that_is_not_running(server: SpeechServer) -> None:
    unused = await asyncio.start_server(server.handle, "127.0.0.1", 0)
    server.url = f"http://127.0.0.1:{unused.sockets[0].getsockname()[1]}"
    unused.close()
    await unused.wait_closed()
    async with adapters(server) as (stt, tts):
        with pytest.raises(SpeechError) as caught:
            await stt.transcribe(RECORDING)
        assert caught.value.code == "unavailable"
        with pytest.raises(SpeechError) as caught:
            await collect_speech(tts, REPLY, "en")
        assert caught.value.code == "unavailable"


async def test_deadline_closes_the_connection(server: SpeechServer) -> None:
    server.answer = [head(headers=TTS_HEADERS) + chunk(b"abcd"), Pause()]
    async with adapters(server, 0.2) as (stt, tts):
        for number in range(2):
            with pytest.raises(SpeechError) as caught:
                if number:
                    await collect_speech(tts, REPLY, "en")
                else:
                    await stt.transcribe(RECORDING)
            assert caught.value.code == "timeout"
            await eventually(lambda: server.open_connections == 0)


@pytest.mark.parametrize("received", [False, True], ids=["before the answer", "in the middle"])
async def test_cancellation_closes_the_connection(server: SpeechServer, received: bool) -> None:
    async with adapters(server) as (stt, tts):
        for number in range(2):
            pause = Pause()
            server.answer = [head(headers=TTS_HEADERS) + chunk(b"abcd"), pause][not received :]
            work = collect_speech(tts, REPLY, "en") if number else stt.transcribe(RECORDING)
            async with running(work, pause.entered) as task:
                task.cancel()
                await asyncio.wait([task], timeout=5)
                assert task.cancelled()
            await eventually(lambda: server.open_connections == 0)
        # Both places are free again.
        server.answer = TRANSCRIBED
        await stt.transcribe(RECORDING)
        server.answer = SPOKEN
        await collect_speech(tts, REPLY, "en")


async def test_closing_the_generator_closes_the_connection(server: SpeechServer) -> None:
    server.answer = [head(headers=TTS_HEADERS) + chunk(SECOND), Pause()]
    async with adapters(server) as (_, tts):
        async with aclosing(tts.synthesize(REPLY, "en")) as pieces:
            await anext(pieces)
            assert server.open_connections == 1
        await eventually(lambda: server.open_connections == 0)


async def test_content_never_reaches_a_log(
    server: SpeechServer, caplog: pytest.LogCaptureFixture
) -> None:
    """With everything that HTTPX and HTTPCore can log, too."""
    caplog.set_level(logging.DEBUG)
    # As the real service does: a refused request returns its input.
    echo = json.dumps({"detail": [{"input": {"text": REPLY, "reference_text": VOICE.text}}]})
    answers: list[Sequence[bytes | Pause]] = [
        TRANSCRIBED,
        SPOKEN,
        [head("422 Unprocessable Entity") + chunk(echo.encode()) + END],
        [head("500 Internal Server Error") + chunk(TRANSCRIPT.encode()) + END],
        [head() + chunk(TRANSCRIPT.encode()) + END],
        [head(headers=TTS_HEADERS) + chunk(SECOND)],
        [b"mark is not HTTP\r\n\r\n"],
    ]
    shown = ""
    async with adapters(server) as (stt, tts):
        for server.answer in answers:
            for work in (stt.transcribe(RECORDING), collect_speech(tts, REPLY, "en")):
                try:
                    shown += repr(await work)
                except SpeechError as error:
                    assert error.__context__ is None
                    shown += f"{error!r}"
    logging.getLogger("any.other").debug("captured")
    assert "captured" in caplog.text
    for text in (REPLY, TRANSCRIPT, VOICE.text, "rec-0rd1ng", "v0ice-aud1o", "djBpY2UtYXVk"):
        assert text not in shown + caplog.text
