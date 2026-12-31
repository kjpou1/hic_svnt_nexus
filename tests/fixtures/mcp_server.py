"""An MCP server that does what a test wants, over real HTTP on this computer.

It speaks the older protocol, with a handshake and a session. The library's own server, which
speaks the present one, is used beside it.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from fixtures.server import serving

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"query": {"type": "string"}, "count": {"type": "integer", "maximum": 5}},
    "required": ["query"],
}


def tool(name: str = "search", **changes: Any) -> dict[str, Any]:
    return {"name": name, "description": "Searches.", "inputSchema": SCHEMA} | changes


@dataclass
class Answer:
    status: int = 200
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict[str, str])


type Hook = Callable[[str, dict[str, Any]], Awaitable[Answer | None]]


@dataclass
class ScriptedMcpServer:
    tools: list[dict[str, Any]] = field(default_factory=lambda: [tool()])
    result: dict[str, Any] = field(
        default_factory=lambda: {"content": [{"type": "text", "text": "Found."}]}
    )
    page_size: int = 100
    # Replaces the answer to a message, by its method.
    hook: Hook | None = None
    url: str = ""
    # Every request, also those that are no messages.
    requests: list[tuple[str, str, dict[str, str]]] = field(default_factory=list[Any])
    messages: list[dict[str, Any]] = field(default_factory=list[Any])
    # Connections that the client closed before it had its answer.
    abandoned: int = 0

    @property
    def methods(self) -> list[str]:
        return [message["method"] for message in self.messages]

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        self.requests.append((scope["method"], scope["path"], headers))
        body = b""
        while True:
            event = await receive()
            body += event.get("body", b"")
            if not event.get("more_body"):
                break
        answer = Answer(405)
        if scope["method"] == "POST":
            message = json.loads(body)
            self.messages.append(message)
            answer = await self._ask_hook(scope["path"], message, receive) or self._answer(message)
        elif scope["method"] == "DELETE":
            answer = Answer(204)
        head = [(b"content-type", b"application/json")]
        head += [(k.encode(), v.encode()) for k, v in answer.headers.items()]
        await send({"type": "http.response.start", "status": answer.status, "headers": head})
        await send({"type": "http.response.body", "body": answer.body})

    async def _ask_hook(self, path: str, message: dict[str, Any], receive: Any) -> Answer | None:
        if self.hook is None:
            return None
        answering = asyncio.ensure_future(self.hook(path, message))
        leaving = asyncio.ensure_future(receive())
        try:
            await asyncio.wait((answering, leaving), return_when=asyncio.FIRST_COMPLETED)
            if answering.done():
                return answering.result()
            self.abandoned += 1
            return Answer(500)
        finally:
            answering.cancel()
            leaving.cancel()

    def _answer(self, message: dict[str, Any]) -> Answer:
        if "id" not in message:
            return Answer(202)
        method, params = message["method"], message.get("params") or {}
        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": params["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "scripted", "version": "1"},
            }
            return Answer(200, reply(message, result), {"mcp-session-id": "s1"})
        if method == "tools/list":
            begin = int(params.get("cursor") or 0)
            end = begin + self.page_size
            result = {"tools": self.tools[begin:end]}
            if end < len(self.tools):
                result["nextCursor"] = str(end)
            return Answer(200, reply(message, result))
        if method == "tools/call":
            return Answer(200, reply(message, self.result))
        error = {"code": -32601, "message": "Method not found"}
        content = json.dumps({"jsonrpc": "2.0", "id": message["id"], "error": error}).encode()
        return Answer(200, content)


def reply(message: dict[str, Any], result: dict[str, Any]) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode()


@asynccontextmanager
async def scripted_server(**options: Any) -> AsyncGenerator[ScriptedMcpServer]:
    server = ScriptedMcpServer(**options)
    async with serving(server) as url:
        server.url = f"{url}/mcp"
        yield server


async def never(_: str, __: dict[str, Any]) -> Answer:
    await asyncio.Event().wait()
    raise AssertionError
