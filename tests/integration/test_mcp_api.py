"""The MCP servers over HTTP: access, and what an answer says. The rules are tested elsewhere."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import Settings, SettingsSource

URL = "/api/mcp"
KEY = "tvly-0123456789-secret"
SERVER = f"{URL}/servers/tavily"
ENTRY = {
    "url": "https://mcp.example.com/mcp/",
    "auth": "bearer",
    "api_key_env": "TAVILY_API_KEY",
    "connection_timeout": 5,
    "request_timeout": 20,
}


@pytest.fixture
def config(tmp_path: Path) -> Path:
    (tmp_path / ".env").write_text(f"TAVILY_API_KEY={KEY}\n")
    file = tmp_path / "nexus.toml"
    file.write_text("")
    return file


@asynccontextmanager
async def client(
    config: Path, address: str = "127.0.0.1", base_url: str = "http://localhost:8000"
) -> AsyncGenerator[AsyncClient]:
    # As ``nexus serve`` does.
    source = SettingsSource(config, config.with_name(".env"))
    app = create_app(source.load(), source.env_file, source)
    transport = ASGITransport(app, client=(address, 1234))
    async with AsyncClient(transport=transport, base_url=base_url) as session:
        yield session


async def test_the_life_of_a_server(config: Path) -> None:
    async with client(config) as nexus:
        response = await nexus.get(URL)
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["servers"] == []

        added = await nexus.post(f"{URL}/servers", json={"file": None, "name": "tavily", **ENTRY})
        assert added.status_code == 201
        [server] = added.json()["servers"]
        assert (server["enabled"], server["key"]) == (False, "available")
        assert KEY not in added.text

        body = {"file": added.json()["file"], "origin": "https://evil.example"}
        refused = await nexus.post(f"{SERVER}/enable", json=body | {"api_key_env": None})
        assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "not_confirmed")
        body |= {"origin": server["origin"], "api_key_env": "TAVILY_API_KEY"}
        enabled = (await nexus.post(f"{SERVER}/enable", json=body)).json()
        assert enabled["servers"][0]["enabled"]

        late = await nexus.request("DELETE", SERVER, json={"file": body["file"]})
        assert (late.status_code, late.json()["detail"]["code"]) == (409, "file_changed")
        disabled = (await nexus.post(f"{SERVER}/disable", json={})).json()
        assert not disabled["servers"][0]["enabled"]

        body = {"file": disabled["file"], **ENTRY, "url": "http://mcp.example.com/"}
        refused = await nexus.patch(SERVER, json=body)
        assert refused.status_code == 422
        assert refused.json()["detail"]["problems"] == [
            {"field": "url", "reason": "url must use https, except on this computer"}
        ]
        edited = (await nexus.patch(SERVER, json=body | {"url": "https://b.example/"})).json()
        assert edited["servers"][0]["origin"] == "https://b.example"

        file = config.with_name("mcp.toml")
        file.write_text(file.read_text().replace("b.example", "c.example"))
        changed = (await nexus.get(URL)).json()
        [entry] = changed["unconfirmed"]
        body = {"file": changed["file"], "confirmed": {}}
        refused = await nexus.post(f"{URL}/activate", json=body)
        assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "not_confirmed")
        body["confirmed"] = {entry["name"]: entry["association"]}
        activated = (await nexus.post(f"{URL}/activate", json=body)).json()
        assert activated["condition"] == "current"

        gone = await nexus.request("DELETE", SERVER, json={"file": activated["file"]})
        assert gone.json()["servers"] == []
        missing = await nexus.request("DELETE", SERVER, json={"file": gone.json()["file"]})
        assert missing.status_code == 404


async def test_nothing_contacts_a_server(config: Path) -> None:
    contacts = 0

    async def count(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal contacts
        contacts += 1
        writer.close()

    async with await asyncio.start_server(count, "127.0.0.1", 0) as listener:
        origin = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
        entry = ENTRY | {"url": f"{origin}/mcp"}
        async with client(config) as nexus:
            body = {"file": None, "name": "tavily", **entry}
            state = (await nexus.post(f"{URL}/servers", json=body)).json()
            body = {"file": state["file"], "origin": origin, "api_key_env": "TAVILY_API_KEY"}
            state = (await nexus.post(f"{SERVER}/enable", json=body)).json()
            file = config.with_name("mcp.toml")
            file.write_text(file.read_text() + "# Mine.\n")
            seen = (await nexus.get(URL)).json()["file"]
            assert (await nexus.post(f"{URL}/activate", json={"file": seen})).status_code == 200
        async with client(config) as restarted:
            assert (await restarted.get(URL)).json()["servers"][0]["enabled"]
        await asyncio.sleep(0.05)
    assert contacts == 0


async def test_a_key_is_never_accepted(config: Path) -> None:
    async with client(config) as nexus:
        for extra in ({"api_key": KEY}, {"headers": {"Authorization": KEY}}, {"enabled": True}):
            body = {"file": None, "name": "tavily", **ENTRY, **extra}
            response = await nexus.post(f"{URL}/servers", json=body)
            assert response.status_code == 422
            assert KEY not in response.text
    assert not config.with_name("mcp.toml").exists()


async def test_only_this_computer_and_this_page(config: Path) -> None:
    requests = (
        ("GET", URL),
        ("POST", f"{URL}/servers"),
        ("PATCH", SERVER),
        ("DELETE", SERVER),
        ("POST", f"{SERVER}/enable"),
        ("POST", f"{SERVER}/disable"),
        ("POST", f"{URL}/activate"),
    )

    async def statuses(session: AsyncClient, headers: dict[str, str] | None = None) -> set[int]:
        responses = await asyncio.gather(
            *(session.request(method, url, json={}, headers=headers) for method, url in requests)
        )
        return {response.status_code for response in responses}

    async with client(config, address="192.168.1.9") as other_computer:
        assert await statuses(other_computer) == {403}
    async with client(config, base_url="http://evil.example") as rebound:
        assert await statuses(rebound) == {403}
    async with client(config) as nexus:
        assert await statuses(nexus, {"Origin": "http://evil.example"}) == {403}
        assert await statuses(nexus, {"Sec-Fetch-Site": "cross-site"}) == {403}
        assert await statuses(nexus) == {200, 404, 422}  # Nobody can be disabled.
        text = {"Content-Type": "text/plain"}
        for method, url in requests[1:]:
            assert (await nexus.request(method, url, content="{}", headers=text)).status_code == 415


async def test_without_a_file_there_is_no_mcp() -> None:
    transport = ASGITransport(create_app(Settings()), client=("127.0.0.1", 1234))
    async with AsyncClient(transport=transport, base_url="http://localhost:8000") as nexus:
        response = await nexus.get(URL)
    assert (response.status_code, response.json()["detail"]) == (409, {"code": "no_file"})
