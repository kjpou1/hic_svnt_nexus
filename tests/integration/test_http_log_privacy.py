"""No part of a request or an answer reaches the log, whatever an adapter receives.

HTTPX and HTTPCore log on their own, before an adapter can judge an answer. These tests
use their real transport, with every logger at DEBUG.
"""

import asyncio
import logging
import logging.config
import re
import traceback
from collections.abc import AsyncGenerator, Coroutine
from importlib.util import find_spec
from pathlib import Path

import httpx
import pytest
from fixtures.inference import Pause
from fixtures.ollama import PROFILE
from fixtures.ollama import REQUEST as QUESTION
from fixtures.speech import RECORDING, REPLY, TRANSCRIPT, TTS_HEADERS, VOICE, answer
from fixtures.speech_server import SpeechServer, chunk, head, speech_serving
from pydantic import HttpUrl

from hic_svnt_nexus.harness.inference import InferenceError
from hic_svnt_nexus.inference.client import (
    HTTP_LOGGERS,
    create_inference_client,
    discard_http_logs,
)
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider
from hic_svnt_nexus.inference.stt.whisper import WhisperTranscriber
from hic_svnt_nexus.inference.tts.qwen import QwenSynthesizer, ReferenceVoice, Voices
from hic_svnt_nexus.voice.speech import SpeechError, collect_speech

ANSWERED = "answ3red mark"
MARKERS = (ANSWERED, REPLY, TRANSCRIPT, VOICE.text, "rec-0rd1ng", "v0ice-aud1o", "djBpY2UtYXVk")
MARK = ANSWERED.encode()


@pytest.fixture
async def server() -> AsyncGenerator[SpeechServer]:
    async with speech_serving() as server:
        yield server


@pytest.fixture
def log(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    """Capture everything, also from loggers with a level of their own."""
    caplog.set_level(logging.DEBUG)
    for name in HTTP_LOGGERS:
        caplog.set_level(logging.DEBUG, logger=name)
    return caplog


def use(
    name: str, client: httpx.AsyncClient, url: str, large: bool = False
) -> Coroutine[object, object, object]:
    if name == "stt":
        return WhisperTranscriber(client, url, 10).transcribe(RECORDING * (160 if large else 1))
    if name == "tts":
        voices = Voices(ReferenceVoice(VOICE.audio * (10_000 if large else 1), VOICE.text))
        return collect_speech(QwenSynthesizer(client, url, 10, voices), REPLY, "en")
    profile = PROFILE.model_copy(update={"base_url": HttpUrl(url)})

    async def ask() -> list[object]:
        return [event async for event in OllamaProvider(client, profile).stream(QUESTION)]

    return ask()


def assert_private(log: pytest.LogCaptureFixture, *shown: str) -> None:
    logging.getLogger("any.other").debug("captured")
    assert "captured" in log.text
    for marker in MARKERS:
        assert marker not in log.text + "".join(shown)


def describe(error: BaseException) -> str:
    """Return all that could be shown of ``error``, its causes and its contexts."""
    text = "".join(traceback.format_exception(error))
    seen: BaseException | None = error
    while seen is not None:
        text += f"{seen!r} {seen.args}"
        seen = seen.__cause__ or seen.__context__
    return text


@pytest.mark.parametrize("own_client", [False, True], ids=["ours", "created elsewhere"])
@pytest.mark.parametrize("name", ["stt", "tts", "ollama"])
@pytest.mark.parametrize(
    "data",
    [
        MARK + b" is no status line\r\n\r\n",
        b"HTTP/1.1 " + MARK + b"\r\n\r\n",
        b"HTTP/1.1 500 " + MARK + b"\r\nContent-Length: 0\r\n\r\n",
        b"HTTP/1.1 422 " + MARK + b"\r\nContent-Length: 13\r\n\r\n" + MARK,
        b"HTTP/1.1 200 OK\r\nX-Any: " + MARK + b"\r\nContent-Length: 0\r\n\r\n",
        b"HTTP/1.1 200 OK\r\n" + MARK + b"\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: " + MARK + b"\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: " + MARK + b"\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + MARK + b"\r\n",
        b"HTTP/1.1 302 Found\r\nLocation: http://[" + MARK + b"\r\nContent-Length: 0\r\n\r\n",
        head(headers={**TTS_HEADERS, "X-Any": ANSWERED}) + chunk(MARK),
    ],
    ids=[
        "status line",
        "status code",
        "status text",
        "422",
        "header",
        "malformed header",
        "content length",
        "transfer encoding",
        "chunk",
        "location",
        "cut body",
    ],
)
async def test_answers(
    server: SpeechServer, log: pytest.LogCaptureFixture, name: str, data: bytes, own_client: bool
) -> None:
    server.answer = [data]
    client = httpx.AsyncClient(trust_env=False) if own_client else create_inference_client()
    async with client:
        with pytest.raises((SpeechError, InferenceError)) as caught:
            await use(name, client, server.url)
    assert server.requests
    assert caught.value.__context__ is None
    assert_private(log, describe(caught.value))


@pytest.mark.parametrize("again", [False, True], ids=["once", "during the cleanup"])
@pytest.mark.parametrize("name", ["stt", "tts"])
@pytest.mark.parametrize("stage", ["unread", "waiting", "head", "body"])
async def test_cancellation(
    server: SpeechServer, log: pytest.LogCaptureFixture, name: str, stage: str, again: bool
) -> None:
    asyncio.get_running_loop().set_debug(True)  # Logs more, such as slow steps.
    pause = Pause()
    top = head(headers={**TTS_HEADERS, "X-Any": ANSWERED})
    # What each service has sent when the request is cancelled.
    body = chunk(answer()[:30]) if name == "stt" else chunk(REPLY.encode() + MARK)
    assert name == "tts" or TRANSCRIPT.encode() in body
    server.answer = {"head": [top, pause], "body": [top + body, pause]}.get(stage, [pause])
    if stage == "unread":
        # Large enough that at least the synthesis is still being sent.
        server.before_reading = pause
    shown: list[str] = []

    async def work(client: httpx.AsyncClient) -> None:
        try:
            await use(name, client, server.url, large=stage == "unread")
        except BaseException as error:
            shown.append(describe(error))
            raise

    async with create_inference_client() as client:
        task = asyncio.create_task(work(client))
        async with asyncio.timeout(5):
            await pause.entered.wait()
            # What was sent has to reach the client before it is cancelled.
            await asyncio.sleep(0.02)
        assert not task.done()
        task.cancel()
        if again:
            await asyncio.sleep(0)
            task.cancel()
        await asyncio.wait([task], timeout=5)
        assert task.cancelled()
    pause.open.set()
    assert len(shown) == 1
    assert_private(log, *shown)


async def test_services_do_not_receive_cookies_of_each_other(server: SpeechServer) -> None:
    server.answer = [head(headers={"Set-Cookie": f"a={ANSWERED}"}) + chunk(answer()) + chunk(b"")]
    async with create_inference_client() as client:
        for name in ("stt", "stt"):
            await use(name, client, server.url)
    assert len(server.requests) == 2
    assert b"cookie" not in server.requests[1].lower()


def test_every_logger_of_the_libraries_is_covered() -> None:
    names: set[str] = set()
    for package in ("httpx", "httpcore"):
        spec = find_spec(package)
        assert spec is not None
        assert spec.origin is not None
        for file in Path(spec.origin).parent.rglob("*.py"):
            source = file.read_text(encoding="utf-8")
            found = re.findall(r'getLogger\(\s*"([^"]+)"\s*\)', source)
            assert len(found) == source.count("getLogger("), f"{file} names a logger otherwise"
            names.update(found)
    assert names
    assert names <= set(HTTP_LOGGERS)


@pytest.mark.parametrize("name", HTTP_LOGGERS)
def test_later_configuration_changes_nothing(name: str, log: pytest.LogCaptureFixture) -> None:
    discard_http_logs()
    discard_http_logs()
    logger = logging.getLogger(name)
    assert len(logger.filters) == 1
    # Uvicorn does this when it starts, and it enables every existing logger again.
    logging.config.dictConfig({"version": 1, "disable_existing_loggers": False})
    logger.setLevel(logging.DEBUG)
    logger.error("%s", ANSWERED)
    assert_private(log)
