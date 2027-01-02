"""Which configurations may use speech services, in every way of building the application."""

import platform
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fixtures.satellite import device_config
from pydantic import HttpUrl, ValidationError

from hic_svnt_nexus import __main__ as cli
from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import (
    BackendConfig,
    ConfigurationError,
    Settings,
    SpeechToTextConfig,
    TextToSpeechConfig,
    VoiceConfig,
    load_settings,
)
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.core.speech import VoiceActivationError, read_voice
from hic_svnt_nexus.inference.stt.whisper import WhisperTranscriber
from hic_svnt_nexus.inference.tts.qwen import QwenSynthesizer
from hic_svnt_nexus.voice.detectors.webrtc import WebRtcDetector
from hic_svnt_nexus.voice.endpointing import LISTENING_LIMITS

MARKER = "marker"
type Build = Callable[[Settings], object]


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    folder = tmp_path / MARKER
    folder.mkdir()
    audio, text = folder / "voice.wav", folder / "voice.txt"
    audio.write_bytes(b"marker audio")
    text.write_text("marker words\n", encoding="utf-8")
    return audio, text


def stt(url: str = "http://127.0.0.1:5001", **changes: object) -> SpeechToTextConfig:
    return SpeechToTextConfig.model_validate({"base_url": url} | changes)


def tts(
    files: tuple[Path, Path], url: str = "http://127.0.0.1:7500", **changes: object
) -> TextToSpeechConfig:
    return TextToSpeechConfig.model_validate(
        {"base_url": url, "reference_audio": files[0], "reference_text": files[1]} | changes
    )


def settings(host: str = "127.0.0.1", **services: object) -> Settings:
    return Settings(backend=BackendConfig(host=host), voice=VoiceConfig.model_validate(services))


def refusal(build: Build, configured: Settings) -> str:
    with pytest.raises(VoiceActivationError) as caught:
        build(configured)
    message = str(caught.value)
    assert MARKER not in message
    return message


both_ways = pytest.mark.parametrize("build", [NexusRuntime, create_app])


# Configuration


@pytest.mark.parametrize(
    "changes",
    [
        {"base_url": "ftp://127.0.0.1"},
        {"base_url": f"http://{MARKER}:a@127.0.0.1"},
        {"base_url": f"http://127.0.0.1?{MARKER}=1"},
        {"base_url": f"http://127.0.0.1#{MARKER}"},
        {"timeout": 0},
        {"timeout": 60.1},
        {"timeout": float("nan")},
        {"timeout": float("inf")},
        {"model": MARKER},
    ],
)
def test_invalid_settings(files: tuple[Path, Path], changes: dict[str, Any]) -> None:
    for build in (lambda: stt(**changes), lambda: tts(files, **changes)):
        with pytest.raises(ValidationError):
            build()


@pytest.mark.parametrize("seed", [0, 1001, 1.5])
def test_invalid_seed(files: tuple[Path, Path], seed: float) -> None:
    with pytest.raises(ValidationError, match="seed"):
        tts(files, seed=seed)


@pytest.mark.parametrize("missing", ["base_url", "reference_audio", "reference_text"])
def test_synthesis_needs_an_address_and_a_voice(files: tuple[Path, Path], missing: str) -> None:
    fields = tts(files).model_dump()
    del fields[missing]
    with pytest.raises(ValidationError, match=missing):
        TextToSpeechConfig.model_validate(fields)


def test_errors_in_the_file_do_not_show_values(tmp_path: Path) -> None:
    file = tmp_path / "nexus.toml"
    file.write_text(f'[voice.stt]\nbase_url = "http://u:{MARKER}@127.0.0.1"\n', encoding="utf-8")
    with pytest.raises(ConfigurationError) as caught:
        load_settings(file)
    assert str(caught.value) == "voice.stt.base_url: base_url must not contain credentials"


@pytest.mark.parametrize(
    "voice",
    [
        {"languages": []},
        {"languages": ["fr"]},  # There are no texts for it.
        {"vad": {}},
        {"min_language_probability": 1.1},
        {"listening": {"end_silence": 0}},
        {"listening": {"lead_in": 2.5, "lead_in_pause": 2.5}},
        {"vad": {"detector": "silero"}},
        {"vad": {"detector": "webrtc", "webrtc": {"mode": 4}}},
    ],
)
def test_invalid_voice(voice: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        VoiceConfig.model_validate(voice)


# Activation


@both_ways
def test_without_services_nothing_is_created(build: Build) -> None:
    build(settings(host="0.0.0.0"))
    runtime = NexusRuntime(settings(host="0.0.0.0"))
    assert runtime.speech_to_text is None
    assert runtime.text_to_speech is None
    assert runtime._inference_client is None


@pytest.mark.parametrize("url", ["http://localhost:1", "http://127.0.0.1:1", "http://[::1]:1"])
def test_each_service_can_be_used_alone(files: tuple[Path, Path], url: str) -> None:
    runtime = NexusRuntime(settings(stt=stt(url)))
    assert isinstance(runtime.speech_to_text, WhisperTranscriber)
    assert runtime.text_to_speech is None
    runtime = NexusRuntime(settings(tts=tts(files, url)))
    assert runtime.speech_to_text is None
    assert isinstance(runtime.text_to_speech, QwenSynthesizer)


@both_ways
@pytest.mark.parametrize("url", [f"http://{MARKER}.local:1", "https://192.168.1.2:1"])
def test_services_must_be_on_this_computer(
    build: Build, files: tuple[Path, Path], url: str
) -> None:
    assert "voice.stt.base_url needs a loopback host" in refusal(build, settings(stt=stt(url)))
    message = refusal(build, settings(stt=stt(), tts=tts(files, url)))
    assert "voice.tts.base_url needs a loopback host" in message


@both_ways
@pytest.mark.parametrize("host", ["0.0.0.0", f"{MARKER}.local"])
def test_nexus_must_not_be_reachable_from_the_network(
    build: Build, files: tuple[Path, Path], host: str
) -> None:
    assert "remove [voice.stt]" in refusal(build, settings(host, stt=stt()))
    assert "remove [voice.tts]" in refusal(build, settings(host, tts=tts(files)))


@both_ways
@pytest.mark.parametrize(
    ("index", "content", "reason"),
    [
        (0, None, "reference_audio cannot be used: FileNotFoundError"),
        (0, b"", "reference_audio needs"),
        (0, bytes(7_000_001), "reference_audio cannot be used: more than 7000000 bytes"),
        (1, None, "reference_text cannot be used: FileNotFoundError"),
        (1, b" \n", "reference_text needs"),
        (1, b"marker \xff", "reference_text must be UTF-8 text"),
        (1, b"a" * 1001, "reference_text needs"),
        (1, b"a" * 4001, "reference_text cannot be used: more than 4000 bytes"),
    ],
    ids=range(8),
)
def test_unusable_voice(
    build: Build, files: tuple[Path, Path], index: int, content: bytes | None, reason: str
) -> None:
    if content is None:
        files[index].unlink()
    else:
        files[index].write_bytes(content)
    assert f"voice.tts.{reason}" in refusal(build, settings(tts=tts(files)))


def test_voice_with_the_largest_files(files: tuple[Path, Path]) -> None:
    files[0].write_bytes(bytes(7_000_000))
    files[1].write_text("😀" * 1000, encoding="utf-8")
    assert NexusRuntime(settings(tts=tts(files))).text_to_speech is not None


def test_voice_that_is_not_a_regular_file(files: tuple[Path, Path]) -> None:
    files[0].unlink()
    files[0].mkdir()
    assert "FileNotFoundError" in refusal(NexusRuntime, settings(tts=tts(files)))


@pytest.mark.parametrize("limit", [0.0, 61.0, float("nan")])
def test_copied_settings_are_checked_again(files: tuple[Path, Path], limit: float) -> None:
    for service in (stt(), tts(files)):
        changed = service.model_copy(update={"timeout": limit})
        name = "stt" if isinstance(service, SpeechToTextConfig) else "tts"
        voice = VoiceConfig().model_copy(update={name: changed})
        assert "timeout" in refusal(NexusRuntime, settings().model_copy(update={"voice": voice}))
    remote = stt().model_copy(update={"base_url": HttpUrl("http://192.168.1.2")})
    voice = VoiceConfig().model_copy(update={"stt": remote})
    refusal(NexusRuntime, settings().model_copy(update={"voice": voice}))


async def test_stopping_closes_the_client() -> None:
    runtime = NexusRuntime(settings(stt=stt()))
    client = runtime._inference_client
    assert client is not None
    await runtime.start()
    assert not client.is_closed
    await runtime.stop()
    assert client.is_closed
    with pytest.raises(RuntimeError, match="cannot be started again"):
        await runtime.start()


def test_command_line_reports_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "nexus.toml"
    file.write_text('[voice.stt]\nbase_url = "http://127.0.0.1:5001"\n', encoding="utf-8")
    monkeypatch.setenv("NEXUS_WORKSPACE__ROOT", str(tmp_path / "workspaces"))
    monkeypatch.setattr(cli.uvicorn, "run", lambda *_, **__: pytest.fail("Nexus has started"))
    with pytest.raises(SystemExit) as caught:
        cli.main(["serve", "--config", str(file), "--lan"])
    assert caught.value.code == 2
    assert "speech is refused" in capsys.readouterr().err


# Speech detection

VAD = {"detector": "webrtc"}


def test_detector_is_new_for_each_request() -> None:
    create = NexusRuntime(settings(vad=VAD)).tuning.create_detector
    assert create is not None
    assert create() is not create()


def test_listening_settings_are_used() -> None:
    assert NexusRuntime(Settings()).tuning.limits == LISTENING_LIMITS
    configured = settings(listening={"end_silence": 0.5, "lead_in": 0, "lead_in_pause": 1.5})
    limits = NexusRuntime(configured).tuning.limits
    assert (limits.end_silence, limits.lead_in, limits.lead_in_pause) == (500, 0, 1500)


def test_without_a_detector_nothing_is_imported() -> None:
    script = (
        "import sys; from hic_svnt_nexus.core.config import Settings;"
        "from hic_svnt_nexus.core.runtime import NexusRuntime;"
        "assert NexusRuntime(Settings()).tuning.create_detector is None;"
        "assert 'webrtcvad' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", script], check=True, timeout=30)


@both_ways
def test_missing_library_names_the_extra(build: Build, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(sys.modules, "hic_svnt_nexus.voice.detectors.webrtc", raising=False)
    monkeypatch.setattr(sys, "meta_path", [_Missing(), *sys.meta_path])
    monkeypatch.delitem(sys.modules, "webrtcvad", raising=False)
    assert "uv sync --extra vad-webrtc" in refusal(build, settings(vad=VAD))


class _Missing:
    def find_spec(self, name: str, *_: object) -> None:
        if name == "webrtcvad":
            raise ModuleNotFoundError(name=name)


def test_library_that_does_not_work(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> bool:
        raise OSError("wrong architecture")

    monkeypatch.setattr(WebRtcDetector, "is_speech", fail)
    message = refusal(NexusRuntime, settings(vad=VAD))
    assert "webrtc" in message
    assert platform.machine() in message


@both_ways
def test_enabled_voice_names_what_is_missing(build: Build, files: tuple[Path, Path]) -> None:
    message = refusal(build, settings(enabled=True, stt=stt()))
    assert message == "voice.enabled also needs: voice.vad, voice.tts, devices"
    complete = settings(enabled=True, vad=VAD, stt=stt(), tts=tts(files))
    assert refusal(build, complete) == "voice.enabled also needs: devices"
    build(complete.model_copy(update={"devices": (device_config(1),)}))


# Voices by language


def test_voices_by_language_are_read_at_startup(files: tuple[Path, Path], tmp_path: Path) -> None:
    audio, text = tmp_path / "it-voice.wav", tmp_path / "it-voice.txt"
    audio.write_bytes(b"italian audio")
    text.write_text("Parole.\n", encoding="utf-8")
    voices = {"it": {"reference_audio": audio, "reference_text": text}}
    runtime = NexusRuntime(settings(tts=tts(files, language_voices=voices)))
    assert runtime.text_to_speech is not None
    assert runtime.text_to_speech.voice_for("it") == "it-voice"
    assert runtime.text_to_speech.voice_for("en") == "voice"


@both_ways
def test_unusable_voice_of_a_language(build: Build, files: tuple[Path, Path]) -> None:
    missing = {"es": {"reference_audio": files[0].with_name("no.wav"), "reference_text": files[1]}}
    message = refusal(build, settings(tts=tts(files, language_voices=missing)))
    assert (
        "voice.tts.language_voices.es.reference_audio cannot be used: FileNotFoundError" in message
    )


@pytest.mark.parametrize("language", ["Italian", "IT", "it-IT", ""])
def test_invalid_language_of_a_voice(files: tuple[Path, Path], language: str) -> None:
    voice = {"reference_audio": files[0], "reference_text": files[1]}
    with pytest.raises(ValidationError):
        tts(files, language_voices={language: voice})


# Volume


def test_volume_is_left_to_the_service(files: tuple[Path, Path]) -> None:
    voice = read_voice(tts(files, volume_db=-8), "voice.tts")
    assert (voice.audio, voice.gain_db) == (b"marker audio", -8)


@pytest.mark.parametrize("volume", [-20.1, 12.1, float("nan")])
def test_invalid_volume(files: tuple[Path, Path], volume: float) -> None:
    with pytest.raises(ValidationError):
        tts(files, volume_db=volume)
