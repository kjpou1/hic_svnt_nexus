"""A Nexus with one MCP server on this computer, enabled as a person would do it."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fixtures.mcp_server import ScriptedMcpServer, scripted_server
from fixtures.server import serving
from fixtures.workspace import owning
from httpx import AsyncClient, Response

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import SettingsSource
from hic_svnt_nexus.core.mcp_administration import McpAdministration

KEY = "tvly-0123456789-secret"
RUN = "/api/lab/tool-call"
SERVER = "/api/mcp/servers/web"


@dataclass
class Lab:
    nexus: AsyncClient
    server: ScriptedMcpServer
    folder: Path
    url: str
    administration: McpAdministration

    async def discover(self, name: str = "search") -> dict[str, Any]:
        await self.nexus.post(f"{SERVER}/discover", json={})
        tools = (await self.nexus.get(f"{SERVER}/tools")).json()["tools"]
        fingerprint = next(tool["fingerprint"] for tool in tools if tool["name"] == name)
        return {"server": "web", "tool": name, "fingerprint": fingerprint}

    async def run(self, body: dict[str, Any], arguments: Any) -> Response:
        return await self.nexus.post(RUN, json=body | {"arguments": arguments})


@asynccontextmanager
async def open_lab(folder: Path, config_text: str = "") -> AsyncGenerator[Lab]:
    # Without inference, voice and devices.
    config, env = folder / "nexus.toml", folder / ".env"
    config.write_text(config_text)
    env.write_text(f"WEB_KEY={KEY}\n")
    source = SettingsSource(config, env)
    with owning() as workspace:
        app = create_app(source.load(), env, source, workspace)
        async with _serve_lab(app, folder) as lab:
            yield lab


@asynccontextmanager
async def _serve_lab(app: FastAPI, folder: Path) -> AsyncGenerator[Lab]:
    async with (
        scripted_server() as server,
        serving(app) as url,
        AsyncClient(base_url=url) as nexus,
    ):
        entry = {"url": server.url, "auth": "bearer", "api_key_env": "WEB_KEY"}
        entry |= {"connection_timeout": 5, "request_timeout": 5}
        body = {"file": None, "name": "web", **entry}
        state = (await nexus.post("/api/mcp/servers", json=body)).json()
        origin = state["servers"][0]["origin"]
        body = {"file": state["file"], "origin": origin, "api_key_env": "WEB_KEY"}
        assert (await nexus.post(f"{SERVER}/enable", json=body)).is_success
        yield Lab(nexus, server, folder, url, app.state.mcp)
