"""The experiments with speech services, alone, over HTTP and from the terminal."""

import array
import asyncio
import json
import logging
import socket
import sys
import wave
from collections.abc import AsyncGenerator, Iterable
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from typing import Any, get_args

import pytest
import speech_lab
import speech_samples
from fixtures.inference import Pause
from fixtures.satellite import eventually
from fixtures.server import serving
from fixtures.speech import TTS_HEADERS, VOICES, answer, floats
from fixtures.speech_lab import TONE, ScriptedSpeech, write_sample
from fixtures.speech_server import SpeechServer, chunk, head, speech_serving
from httpx import AsyncClient

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.backend.routes import lab as route
from hic_svnt_nexus.core.config import BackendConfig, Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.inference.stt.whisper import WhisperTranscriber
from hic_svnt_nexus.inference.tts.qwen import QwenSynthesizer
from hic_svnt_nexus.lab import speech as lab
from hic_svnt_nexus.lab.events import (
    Check,
    ExperimentEvent,
    ExperimentFinished,
    ExperimentStarted,
    Measurement,
    TranscriptSeen,
)
from hic_svnt_nexus.lab.report import ExperimentError
from hic_svnt_nexus.voice.speech import (
    MAX_REPLY_CHARACTERS,
    LanguageProbabilities,
    Speech,
    SpeechErrorCode,
    check_reply,
)

RECOGNITION = "/api/lab/speech/recognition"
SYNTHESIS = "/api/lab/speech/synthesis"
SENTENCE = {"sentence": "en-short"}


async def collect(experiment: AsyncGenerator[ExperimentEvent]) -> list[ExperimentEvent]:
    async with asyncio.timeout(5), aclosing(experiment) as events:
        received = [event async for event in events]
    assert isinstance(received[0], ExperimentStarted)
    assert received[0].device_id is None
    assert sum(isinstance(event, ExperimentFinished) for event in received) == 1
    return received


def result(events: list[ExperimentEvent]) -> tuple[str, str | None]:
    finished = events[-1]
    assert isinstance(finished, ExperimentFinished)
    return finished.outcome, finished.error


def measured(events: list[ExperimentEvent]) -> dict[str, float]:
    return {event.name: event.value for event in events if isinstance(event, Measurement)}


# What is spoken


def test_every_choice_has_its_text() -> None:
    assert set(lab.SENTENCES) == set(get_args(lab.Sentence))
    assert set(lab.SAMPLES) == set(get_args(lab.Sample))
    for name, text in lab.SENTENCES.items():
        check_reply(text, lab.language_of(name))
        assert "  " not in text
    assert len(lab.SENTENCES["en-maximum"]) == MAX_REPLY_CHARACTERS
    for text in filter(None, lab.SAMPLES.values()):
        assert not any(character.isdigit() for character in text)


def test_computed_samples_are_always_the_same() -> None:
    assert lab.read_sample("silence") == bytes(96_000)
    noise = array.array("h", lab.read_sample("noise"))
    assert noise.tobytes() == lab.read_sample("noise")
    assert len(noise) == 48_000
    assert 50 < max(noise) <= 60


def test_sample_files() -> None:
    pcm = bytes(range(200)) * 10
    write_sample("it-short", pcm)
    assert lab.read_sample("it-short") == pcm


@pytest.mark.parametrize("problem", ["missing", "folder", "damaged", "rate", "empty", "long"])
def test_unusable_sample_files(problem: str) -> None:
    path = lab.SAMPLE_FOLDER / "it-short.wav"
    match problem:
        case "folder":
            path.mkdir(parents=True)
        case "damaged":
            write_sample("it-short").write_bytes(b"RIFF")
        case "rate":
            write_sample("it-short", rate=24_000)
        case "empty":
            write_sample("it-short", b"")
        case "long":
            write_sample("it-short", bytes(960_002))
    with pytest.raises(ExperimentError) as caught:
        lab.read_sample("it-short")
    assert caught.value.code == "sample_missing"


# Word errors


@pytest.mark.parametrize(
    ("expected", "heard", "errors"),
    [
        ("One two three.", "one, TWO three", 0),
        ("one two three", "one three", 1),
        ("one two three", "one two and three", 1),
        ("one two three", "one too three", 1),
        ("one two three", "two three four", 2),
        ("one two three", "", 3),
        ("one", "a b c", 3),
        ("C’è più acqua", "c'è piu\u0300 acqua", 0),
        ("l'asino", "l asino", 2),
        ("¿Qué tiempo?", "Que tiempo", 1),
    ],
)
def test_word_errors(expected: str, heard: str, errors: int) -> None:
    assert lab.word_errors(expected, heard) == errors


# The experiments


async def test_recognition_compares_with_what_was_spoken() -> None:
    write_sample("it-short", bytes(48_000))
    service = ScriptedSpeech()
    service.understood, service.language = "Che tempo fa oggi in campagna?", "it"
    events = await collect(lab.recognition(service, "it-short"))
    assert service.recordings == [bytes(48_000)]
    assert result(events) == ("passed", None)  # Word errors are no verdict.
    [seen] = [event for event in events if isinstance(event, TranscriptSeen)]
    assert (seen.text, seen.expected) == (service.understood, "Che tempo fa oggi in montagna?")
    assert "campagna" not in repr(events)
    values = measured(events)
    assert (values["audio"], values["words"], values["word_errors"]) == (1.5, 6, 1)
    assert 0 <= values["completed_after"] < 1


async def test_recognition_reports_how_probable_languages_are() -> None:
    write_sample("it-short")
    service = ScriptedSpeech()
    service.language, service.language_probability = "it", 0.7
    service.language_probabilities = {"it": 0.7, "es": 0.2}
    events = await collect(lab.recognition(service, "it-short", ("en", "it")))
    [seen] = [event for event in events if isinstance(event, TranscriptSeen)]
    assert seen.language_probability == 0.7
    assert seen.language_probabilities == LanguageProbabilities(
        {"it": 0.7, "es": 0.2}, {"en": None, "it": 0.7}
    )


async def test_recognition_fails_with_the_wrong_language() -> None:
    write_sample("es-short")
    service = ScriptedSpeech()
    service.language = "pt"
    events = await collect(lab.recognition(service, "es-short"))
    assert result(events) == ("failed", None)
    assert Check("language_detected", False, "pt") in events


@pytest.mark.parametrize("sample", ["silence", "noise"])
async def test_invented_words_are_no_failure(sample: lab.Sample) -> None:
    service = ScriptedSpeech()
    service.understood = "Thank you."
    events = await collect(lab.recognition(service, sample))
    assert result(events) == ("passed", None)
    assert TranscriptSeen("Thank you.", None, "en") in events
    assert "word_errors" not in measured(events)


async def test_missing_sample_reaches_no_service() -> None:
    service = ScriptedSpeech()
    events = await collect(lab.recognition(service, "en-short"))
    assert result(events) == ("error", "sample_missing")
    assert service.recordings == []


async def test_synthesis() -> None:
    service = ScriptedSpeech()
    kept: list[Speech] = []
    events = await collect(lab.synthesis(service, "es-medium", kept.append))
    assert service.requested == [(lab.SENTENCES["es-medium"], "es")]
    assert result(events) == ("passed", None)
    values = measured(events)
    assert values["audio"] == 1
    assert values["characters"] == len(lab.SENTENCES["es-medium"])
    assert values["peak"] == -12
    assert 0 <= values["first_audio_after"] <= values["completed_after"]
    assert [speech.pcm for speech in kept] == [TONE * 2]


async def test_reply_that_may_not_be_played_is_an_error() -> None:
    service = ScriptedSpeech()
    service.pieces = [bytes(48_000)]  # Digital silence.
    kept: list[Speech] = []
    events = await collect(lab.synthesis(service, "en-short", kept.append))
    assert result(events) == ("error", "invalid_response")
    assert not kept


@pytest.mark.parametrize("code", get_args(SpeechErrorCode))
@pytest.mark.parametrize("experiment", ["recognition", "synthesis"])
async def test_every_error_of_a_service_is_reported(experiment: str, code: SpeechErrorCode) -> None:
    service = ScriptedSpeech()
    service.error = code
    run = (
        lab.recognition(service, "noise")
        if experiment == "recognition"
        else lab.synthesis(service, "en-short")
    )
    assert result(await collect(run)) == ("error", code)
    assert service.active == 0


async def test_defect_is_logged_and_reported(caplog: pytest.LogCaptureFixture) -> None:
    def broken(speech: Speech) -> None:
        raise RuntimeError("broken")

    events = await collect(lab.synthesis(ScriptedSpeech(), "en-short", broken))
    assert result(events) == ("error", "internal_error")
    assert "Experiment synthesis has a defect" in caplog.text


async def test_closing_early_ends_the_exchange(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    service = ScriptedSpeech()
    service.pause = Pause()
    task = asyncio.create_task(collect(lab.synthesis(service, "en-short")))
    await asyncio.wait_for(service.pause.entered.wait(), 3)
    assert service.active == 1
    task.cancel()
    await asyncio.wait([task])
    assert task.cancelled()
    assert service.active == 0
    assert "Experiment synthesis: cancelled" in caplog.text


# Over HTTP


@asynccontextmanager
async def running_nexus(
    *, send_timeout: float = 10
) -> AsyncGenerator[tuple[AsyncClient, NexusRuntime]]:
    app = create_app(
        Settings(backend=BackendConfig(send_timeout=send_timeout, frontend_dir=Path("none")))
    )
    async with (
        serving(app) as url,
        AsyncClient(base_url=url, trust_env=False, timeout=10) as client,
    ):
        yield client, app.state.runtime


def lines(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines()]


async def test_experiments_over_http() -> None:
    async with running_nexus() as (client, runtime):
        runtime.speech_to_text = runtime.text_to_speech = ScriptedSpeech()
        response = await client.post(RECOGNITION, json={"sample": "noise"})
        assert response.headers["content-type"] == "application/x-ndjson"
        assert response.headers["cache-control"] == "no-store"
        events = lines(response.text)
        assert events[0]["settings"] == {"sample": "noise"}
        assert events[0]["device_id"] is None
        assert events[-1]["outcome"] == "passed"
        events = lines((await client.post(SYNTHESIS, json=SENTENCE)).text)
        assert (events[0]["experiment"], events[-1]["outcome"]) == ("synthesis", "passed")


async def test_what_is_offered() -> None:
    async with running_nexus() as (client, runtime):
        runtime.text_to_speech = ScriptedSpeech()
        offered = (await client.get("/api/lab/speech")).json()
        assert offered["recognition"]["configured"] is False
        assert offered["synthesis"]["configured"] is True
        assert offered["recognition"]["choices"]["silence"] is None
        assert offered["synthesis"]["choices"] == lab.SENTENCES
        for headers in ({"Origin": "https://example.org"}, {"Host": "example.org"}):
            assert (await client.get("/api/lab/speech", headers=headers)).status_code == 403


async def test_each_service_may_be_absent() -> None:
    async with running_nexus() as (client, runtime):
        for path, settings in ((RECOGNITION, {"sample": "noise"}), (SYNTHESIS, SENTENCE)):
            refused = await client.post(path, json=settings)
            assert (refused.status_code, refused.json()["detail"]) == (
                409,
                "service_not_configured",
            )
        runtime.text_to_speech = ScriptedSpeech()
        assert (await client.post(SYNTHESIS, json=SENTENCE)).status_code == 200
        assert (await client.post(RECOGNITION, json={"sample": "noise"})).status_code == 409


@pytest.mark.parametrize(
    ("path", "content", "content_type", "status"),
    [
        ("/api/lab/speech/unknown", "{}", "application/json", 404),
        (SYNTHESIS, '{"sentence": "en-short"}', "text/plain", 415),
        (SYNTHESIS, "{}", "application/json", 422),
        (SYNTHESIS, '{"sentence": "Say this."}', "application/json", 422),
        (SYNTHESIS, '{"sentence": "en-short", "text": "Say this."}', "application/json", 422),
        (SYNTHESIS, '{"sample": "en-short"}', "application/json", 422),
        (RECOGNITION, '{"sample": "../en-short"}', "application/json", 422),
        (RECOGNITION, '{"sample": "en-maximum"}', "application/json", 422),
        (RECOGNITION, " " * 2000, "application/json", 413),
    ],
)
async def test_invalid_requests_reach_no_service(
    path: str, content: str, content_type: str, status: int
) -> None:
    """There is no way to send other words or recordings."""
    async with running_nexus() as (client, runtime):
        service = runtime.speech_to_text = runtime.text_to_speech = ScriptedSpeech()
        headers = {"Content-Type": content_type}
        response = await client.post(path, content=content, headers=headers)
        assert response.status_code == status
        assert "Say this" not in response.text
        assert not service.requested
        assert not service.recordings


@asynccontextmanager
async def nexus_with_services(
    server: SpeechServer, *, send_timeout: float = 10
) -> AsyncGenerator[tuple[AsyncClient, NexusRuntime]]:
    """Nexus with the real adapters and a scripted service."""
    async with (
        create_inference_client() as http,
        running_nexus(send_timeout=send_timeout) as (client, runtime),
    ):
        runtime.speech_to_text = WhisperTranscriber(http, server.url, 10)
        runtime.text_to_speech = QwenSynthesizer(http, server.url, 10, VOICES)
        yield client, runtime


async def test_second_experiment_with_the_same_service_is_busy() -> None:
    async with speech_serving() as server, nexus_with_services(server) as (client, _):
        pause = Pause()
        server.answer = [pause, head(headers=TTS_HEADERS) + chunk(floats(*[0.5] * 4800))]
        server.answer = [*server.answer, chunk(b"")]
        first = asyncio.create_task(client.post(SYNTHESIS, json=SENTENCE))
        await asyncio.wait_for(pause.entered.wait(), 3)
        events = lines((await client.post(SYNTHESIS, json=SENTENCE)).text)
        assert events[-1]["error"] == "busy"
        assert len(server.requests) == 1
        pause.open.set()
        assert lines((await first).text)[-1]["outcome"] == "passed"


async def test_browser_that_leaves_ends_the_exchange() -> None:
    async with speech_serving() as server, nexus_with_services(server) as (client, _):
        pause = Pause()
        server.answer = [pause]
        async with client.stream("POST", RECOGNITION, json={"sample": "noise"}) as response:
            await anext(response.aiter_lines())
            await asyncio.wait_for(pause.entered.wait(), 3)
        await eventually(lambda: server.open_connections == 0)
        server.answer = [head() + chunk(answer()) + chunk(b"")]
        events = lines((await client.post(RECOGNITION, json={"sample": "noise"})).text)
        assert events[-1]["outcome"] == "passed"


async def test_browser_that_stops_reading_does_not_keep_the_service_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Results are reported only after the exchange, so the place is free meanwhile."""

    async def flooded(
        stt: Any, sample: lab.Sample, languages: Iterable[str]
    ) -> AsyncGenerator[ExperimentEvent]:
        async with aclosing(recognition(stt, sample, languages)) as events:
            async for event in events:
                yield event
                if isinstance(event, TranscriptSeen):
                    while True:
                        yield Measurement("x" * 50_000, 0, "")
                        await asyncio.sleep(0)

    recognition = lab.recognition
    async with (
        speech_serving() as server,
        nexus_with_services(server, send_timeout=30) as (client, _),
    ):
        server.answer = [head() + chunk(answer()) + chunk(b"")]
        with monkeypatch.context() as patch:
            patch.setattr(route.speech, "recognition", flooded)
            stalled = socket.socket()
            stalled.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
            stalled.connect(("127.0.0.1", client.base_url.port))
            body = b'{"sample": "noise"}'
            stalled.sendall(
                b"POST %s HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
                b"Content-Length: %d\r\n\r\n%s" % (RECOGNITION.encode(), len(body), body)
            )
            await eventually(lambda: len(server.requests) == 1 and server.open_connections == 0)
            await asyncio.sleep(0.2)  # Until the buffers are full.
        assert any("RequestResponse" in str(task.get_coro()) for task in asyncio.all_tasks())
        events = lines((await client.post(RECOGNITION, json={"sample": "noise"})).text)
        assert events[-1]["outcome"] == "passed"
        stalled.close()


# From the terminal


def call(module: Any, monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    monkeypatch.setattr(sys, "argv", ["script", *arguments])
    module.main()


@pytest.fixture
def scripted(monkeypatch: pytest.MonkeyPatch) -> ScriptedSpeech:
    """Services of the script, without a configuration."""
    service = ScriptedSpeech()

    @asynccontextmanager
    async def services(
        settings: Settings,
    ) -> AsyncGenerator[tuple[ScriptedSpeech, ScriptedSpeech]]:
        yield service, service

    Path("nexus.toml").write_text("")
    monkeypatch.setattr(speech_lab, "speech_services", services)
    return service


def test_script_prints_the_events_of_the_page(
    scripted: ScriptedSpeech, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def over_http() -> str:
        async with running_nexus() as (client, runtime):
            runtime.speech_to_text = scripted
            return (await client.post(RECOGNITION, json={"sample": "noise"})).text

    def shape(text: str) -> list[object]:
        changing = {"value", "started_at", "offset_seconds"}
        return [{k: v for k, v in event.items() if k not in changing} for event in lines(text)]

    call(speech_lab, monkeypatch, "recognition", "noise", "--config", "nexus.toml")
    assert shape(capsys.readouterr().out) == shape(asyncio.run(over_http()))


def test_script_repeats_and_reports_a_failure(
    scripted: ScriptedSpeech, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted.error = "unavailable"
    with pytest.raises(SystemExit) as caught:
        call(speech_lab, monkeypatch, "synthesis", "en-short", "--repeat", "3",
             "--config", "nexus.toml")  # fmt: skip
    assert caught.value.code == 1
    assert len(scripted.requested) == 3


def test_script_writes_a_reply_but_never_over_a_file(
    scripted: ScriptedSpeech, monkeypatch: pytest.MonkeyPatch
) -> None:
    arguments = ("synthesis", "en-short", "--config", "nexus.toml", "--output", "reply.wav")
    call(speech_lab, monkeypatch, *arguments)
    with wave.open("reply.wav", "rb") as reader:
        assert (reader.getframerate(), reader.getnframes()) == (24_000, 24_000)
    before = Path("reply.wav").read_bytes()
    with pytest.raises(SystemExit) as caught:
        call(speech_lab, monkeypatch, *arguments)
    assert caught.value.code == 2
    assert Path("reply.wav").read_bytes() == before
    assert len(scripted.requested) == 1


def test_script_needs_a_configured_service(monkeypatch: pytest.MonkeyPatch) -> None:
    Path("nexus.toml").write_text("")
    with pytest.raises(SystemExit) as caught:
        call(speech_lab, monkeypatch, "synthesis", "en-short", "--config", "nexus.toml")
    assert caught.value.code == 2


def test_script_has_the_checks_of_nexus(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Path("nexus.toml").write_text('[voice.stt]\nbase_url = "http://192.168.1.20:5001"\n')
    with pytest.raises(SystemExit) as caught:
        call(speech_lab, monkeypatch, "recognition", "noise", "--config", "nexus.toml")
    assert caught.value.code == 2
    assert "loopback" in capsys.readouterr().err


def test_names_of_installed_voices() -> None:
    listing = (
        "Alice               it_IT    # Ciao! Mi chiamo Alice.\n"
        "Eddy (Spanish (Spain)) es_ES    # ¡Hola! Me llamo Eddy.\n"
        "Mónica              es_ES    # ¡Hola! Me llamo Mónica.\n"
    )
    names = speech_samples.installed_voices(listing)
    assert names == {"Alice", "Eddy (Spanish (Spain))", "Mónica"}
