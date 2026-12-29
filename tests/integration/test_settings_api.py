"""The settings over HTTP: access, and what an answer says. The rules are tested elsewhere."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import Settings, SettingsSource

URL = "/api/settings"
END = "voice.listening.end_silence"


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    file = tmp_path / "nexus.toml"
    file.write_text("[voice.listening]\nend_silence = 0.8\n")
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
        assert await statuses(nexus, {"Origin": "http://localhost:8000"}) == {200, 409}
        text = {"Content-Type": "text/plain"}
        for method, url in (("PATCH", URL), ("POST", f"{URL}/reload")):
            assert (await nexus.request(method, url, content="{}", headers=text)).status_code == 415
        too_long = {"file": "", "changes": {END: "x" * 20_000}}
        assert (await nexus.patch(URL, json=too_long)).status_code == 413
        assert (await nexus.patch(URL, json={"file": "", "changes": {}})).status_code == 422
        assert (await nexus.get(URL)).json() == before


async def test_without_a_file_nothing_can_be_shown() -> None:
    transport = ASGITransport(create_app(Settings()), client=("127.0.0.1", 1))
    async with AsyncClient(transport=transport, base_url="http://localhost") as nexus:
        response = await nexus.get(URL)
    assert (response.status_code, response.json()) == (409, {"detail": {"code": "no_file"}})
