"""The settings over HTTP: access, and what an answer says. The rules are tested elsewhere."""

import asyncio
import io
import wave
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fixtures.speech_lab import ScriptedSpeech
from httpx import ASGITransport, AsyncClient

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core import administration
from hic_svnt_nexus.core.audio import AudioFormat
from hic_svnt_nexus.core.config import ReferenceVoiceConfig, Settings, SettingsSource
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.voice.speech import Speech

URL = "/api/settings"
END = "voice.listening.end_silence"


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    file = tmp_path / "nexus.toml"
    file.write_text("[voice.listening]\nend_silence = 0.8\n")
    return file


@pytest.fixture
def voices(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    Path("assets").mkdir()
    for name in ("one", "two", "italian"):
        Path(f"assets/{name}.wav").write_bytes(b"recording")
        Path(f"assets/{name}.txt").write_text("words")
    file = tmp_path / "nexus.toml"
    file.write_text("""\
[voice]
languages = ["it", "en"]
[voice.tts]
base_url = "http://127.0.0.1:7500"
reference_audio = "assets/one.wav"
reference_text = "assets/one.txt"
[voice.tts.language_voices.it]
reference_audio = "assets/italian.wav"
reference_text = "assets/italian.txt"
""")
    return file


@asynccontextmanager
async def client(
    config: Path, address: str = "127.0.0.1", base_url: str = "http://localhost:8000"
) -> AsyncGenerator[AsyncClient]:
    source = SettingsSource(config)
    app = create_app(source.load(), source=source)
    transport = ASGITransport(app, client=(address, 1234))
    async with AsyncClient(transport=transport, base_url=base_url) as session:
        yield session


async def test_save_reload_and_conflict(config: Path) -> None:
    async with client(config) as nexus:
        response = await nexus.get(URL)
        assert response.headers["cache-control"] == "no-store"
        seen = response.json()["file"]
        body = {"file": seen, "changes": {END: 0.7}}
        saved = (await nexus.patch(URL, json=body)).json()
        assert (saved["saved"], saved["activated"]) == (True, False)
        state = saved["state"]
        [end] = [setting for setting in state["settings"] if setting["path"] == END]
        assert (end["saved"], end["active"], end["differs"]) == (0.7, 0.8, True)

        assert (await nexus.patch(URL, json=body)).json() == {"detail": {"code": "file_changed"}}
        reloaded = (await nexus.post(f"{URL}/reload", json={"file": state["file"]})).json()
        assert (reloaded["activated"], reloaded["state"]["revision"]) == (True, 2)

        body = {"file": state["file"], "changes": {END: 9}, "reload": True}
        refused = await nexus.patch(URL, json=body)
        assert refused.status_code == 422
        assert refused.json()["detail"] == {
            "code": "refused",
            "problems": [{"path": END, "reason": "less_than_equal"}],
        }
        assert (await nexus.get(f"{URL}/voices")).json() == []


async def test_only_this_computer_and_this_page(config: Path) -> None:

    async def statuses(session: AsyncClient, headers: dict[str, str] | None = None) -> set[int]:
        responses = await asyncio.gather(
            session.get(URL, headers=headers),
            session.get(f"{URL}/voices", headers=headers),
            session.patch(URL, json={"file": "", "changes": {END: 0.7}}, headers=headers),
            session.post(f"{URL}/reload", json={"file": ""}, headers=headers),
            session.post(f"{URL}/voice-preview", json={"volume_db": 0}, headers=headers),
        )
        return {response.status_code for response in responses}

    async with client(config, address="192.168.1.9") as other_computer:
        assert await statuses(other_computer) == {403}
    async with client(config, base_url="http://evil.example") as rebound:
        assert await statuses(rebound) == {403}
    async with client(config) as nexus:
        before = (await nexus.get(URL)).json()
        assert await statuses(nexus, {"Origin": "http://evil.example"}) == {403}
        assert await statuses(nexus, {"Sec-Fetch-Site": "cross-site"}) == {403}
        assert await statuses(nexus, {"Origin": "http://localhost:8000"}) == {200, 409, 422}
        text = {"Content-Type": "text/plain"}
        for method, url in (
            ("PATCH", URL),
            ("POST", f"{URL}/reload"),
            ("POST", f"{URL}/voice-preview"),
        ):
            assert (await nexus.request(method, url, content="{}", headers=text)).status_code == 415
        too_long = {"file": "", "changes": {END: "x" * 20_000}}
        assert (await nexus.patch(URL, json=too_long)).status_code == 413
        assert (await nexus.patch(URL, json={"file": "", "changes": {}})).status_code == 422
        assert (await nexus.get(URL)).json() == before


async def test_a_voice_can_be_heard_before_its_volume_is_saved(
    voices: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    speech, used = ScriptedSpeech(), []

    def create(_: NexusRuntime, settings: Settings, voice: ReferenceVoiceConfig) -> ScriptedSpeech:
        used.append((voice.reference_audio.stem, voice.volume_db))
        return speech

    monkeypatch.setattr(NexusRuntime, "create_synthesizer", create)
    async with client(voices) as nexus:
        url = f"{URL}/voice-preview"
        before = (await nexus.get(URL)).json()
        heard = await nexus.post(url, json={"language": "it", "volume_db": 9})
        assert heard.headers["content-type"] == "audio/wav"
        assert heard.headers["cache-control"] == "no-store"
        with wave.open(io.BytesIO(heard.content)) as reader:
            assert reader.getframerate() == 24_000
            assert reader.readframes(reader.getnframes()) == b"".join(speech.pieces)
        # The voice for all others speaks a language that has none of its own.
        await nexus.post(url, json={"volume_db": -3})
        await nexus.post(url, json={"volume_db": 0, "reference_voice": "two"})
        # Drafts: another voice, and none of its own.
        await nexus.post(url, json={"language": "it", "volume_db": 1, "reference_voice": "two"})
        await nexus.post(url, json={"language": "it", "volume_db": 2, "use_default": True})
        await nexus.post(url, json={"language": "es", "volume_db": 3})
        assert used == [("italian", 9), ("one", -3), ("two", 0), ("two", 1), ("one", 2), ("one", 3)]
        assert [language for _, language in speech.requested] == [
            "it", "en", "en", "it", "it", "es",
        ]  # fmt: skip

        for body in (
            {"language": "fr", "volume_db": 0},
            {"volume_db": 0, "reference_voice": "../secret"},
            {"volume_db": 13},
        ):
            assert (await nexus.post(url, json=body)).status_code == 422
        speech.error = "gain_unsupported"
        old = await nexus.post(url, json={"volume_db": 3})
        assert old.status_code == 409
        assert "does not support this volume" in old.json()["detail"]
        speech.error = "busy"
        failed = await nexus.post(url, json={"volume_db": 0})
        assert (failed.status_code, failed.json()) == (
            503,
            {"detail": "Speech synthesis failed: busy"},
        )
        assert (await nexus.get(URL)).json() == before


async def test_only_one_voice_is_tried_at_a_time(
    voices: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Others would make the answers of a Donkey wait."""
    started, finish = asyncio.Event(), asyncio.Event()

    async def speak(*_: object) -> Speech:
        started.set()
        await finish.wait()
        return Speech(b"\0\0", AudioFormat(24_000, 2, 1))

    monkeypatch.setattr(administration, "collect_speech", speak)
    async with client(voices) as nexus:
        url, body = f"{URL}/voice-preview", {"volume_db": 0}
        first = asyncio.create_task(nexus.post(url, json=body))
        await started.wait()
        assert (await nexus.post(url, json=body)).status_code == 503
        finish.set()
        assert (await first).status_code == 200
        assert (await nexus.post(url, json=body)).status_code == 200


async def test_without_a_file_nothing_can_be_shown() -> None:
    transport = ASGITransport(create_app(Settings()), client=("127.0.0.1", 1))
    async with AsyncClient(transport=transport, base_url="http://localhost") as nexus:
        response = await nexus.get(URL)
    assert (response.status_code, response.json()) == (409, {"detail": {"code": "no_file"}})
