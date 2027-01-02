"""The MCP servers over HTTP: access, and what an answer says. The rules are tested elsewhere."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fixtures.mcp_server import scripted_server, tool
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
        ("POST", f"{SERVER}/discover"),
        ("GET", f"{SERVER}/tools"),
        ("POST", f"{SERVER}/permissions"),
        ("POST", f"{SERVER}/credits"),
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
        assert await statuses(nexus) == {200, 404, 409, 422}  # Nobody can be disabled.
        text = {"Content-Type": "text/plain"}
        for method, url in requests:
            if method == "GET":
                continue
            assert (await nexus.request(method, url, content="{}", headers=text)).status_code == 415


async def test_without_a_file_there_is_no_mcp() -> None:
    transport = ASGITransport(create_app(Settings()), client=("127.0.0.1", 1234))
    async with AsyncClient(transport=transport, base_url="http://localhost:8000") as nexus:
        response = await nexus.get(URL)
    assert (response.status_code, response.json()["detail"]) == (409, {"code": "no_file"})


async def test_tools_are_found_read_and_permitted(config: Path) -> None:
    async with scripted_server(tools=[tool(), tool("a.b")]) as server, client(config) as nexus:
        body = {"file": None, "name": "tavily", **ENTRY, "url": server.url}
        state = (await nexus.post(f"{URL}/servers", json=body)).json()
        refused = await nexus.post(f"{SERVER}/discover", json={})
        assert (refused.status_code, refused.json()["detail"]) == (409, {"code": "disabled"})
        assert (await nexus.get(f"{SERVER}/tools")).status_code == 404
        origin = state["servers"][0]["origin"]
        body = {"file": state["file"], "origin": origin, "api_key_env": "TAVILY_API_KEY"}
        await nexus.post(f"{SERVER}/enable", json=body)
        assert server.requests == []

        state = (await nexus.post(f"{SERVER}/discover", json={})).json()
        [entry] = state["servers"]
        assert (entry["contact"]["error"], entry["found"]["tools"]) == (None, 2)
        shown = await nexus.get(f"{SERVER}/tools")
        assert shown.headers["cache-control"] == "no-store"
        assert KEY not in shown.text
        for found in shown.json()["tools"]:
            body = {"file": state["file"], "tool": found["name"]}
            wrong = await nexus.post(f"{SERVER}/permissions", json=body | {"fingerprint": "x"})
            assert wrong.json()["detail"] == {"code": "not_confirmed"}
            body |= {"fingerprint": found["fingerprint"]}
            state = (await nexus.post(f"{SERVER}/permissions", json=body)).json()
        permissions = [
            {"tool": "search", "state": "permitted", "voice": False},
            {"tool": "a.b", "state": "permitted", "voice": False},
        ]
        assert state["servers"][0]["permissions"] == permissions
        async with client(config) as restarted:
            [again] = (await restarted.get(URL)).json()["servers"]
            assert (again["permissions"], again["contact"], again["found"]) == (
                permissions,
                None,
                None,
            )

        # Another definition, and a tool that is gone.
        server.tools = [tool(description="Now something else.")]
        state = (await nexus.post(f"{SERVER}/discover", json={})).json()
        assert [p["state"] for p in state["servers"][0]["permissions"]] == ["changed", "missing"]
        for name in ("search", "a.b"):
            body = {"file": state["file"], "tool": name, "fingerprint": None}
            state = (await nexus.post(f"{SERVER}/permissions", json=body)).json()
        assert state["servers"][0]["permissions"] == []
        assert server.methods.count("tools/call") == 0


async def test_a_failed_contact_is_told_with_its_step(config: Path) -> None:
    async with scripted_server() as server, client(config) as nexus:
        body = {"file": None, "name": "tavily", **ENTRY, "url": server.url}
        state = (await nexus.post(f"{URL}/servers", json=body)).json()
        body = {
            "file": state["file"],
            "origin": state["servers"][0]["origin"],
            "api_key_env": "TAVILY_API_KEY",
        }
        await nexus.post(f"{SERVER}/enable", json=body)
        config.with_name(".env").write_text("")
        missing = await nexus.post(f"{SERVER}/discover", json={})
        assert missing.json()["detail"] == {"code": "key_missing"}
        assert server.requests == []
        # The value of now is used, without a restart.
        config.with_name(".env").write_text("TAVILY_API_KEY=another-key-0123\n")
        await nexus.post(f"{SERVER}/discover", json={})
        assert server.requests[0][2]["authorization"] == "Bearer another-key-0123"
        # A change by hand stops all contacts until it is activated.
        file = config.with_name("mcp.toml")
        file.write_text(file.read_text() + "# Mine.\n")
        before = len(server.requests)
        waiting = await nexus.post(f"{SERVER}/discover", json={})
        assert waiting.json()["detail"] == {"code": "not_activated"}
        assert len(server.requests) == before
