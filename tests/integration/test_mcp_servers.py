"""The one way to MCP tools, against servers on this computer and over real HTTP."""

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncGenerator, Mapping
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fixtures.mcp_server import (
    SCHEMA,
    Answer,
    ScriptedMcpServer,
    never,
    reply,
    scripted_server,
    tool,
)
from fixtures.satellite import eventually
from fixtures.server import serving
from mcp.server import MCPServer
from pydantic import SecretStr

from hic_svnt_nexus.core.config import McpAuthConfig, McpConfig, McpServerConfig
from hic_svnt_nexus.harness.tools.contract import Tool, ToolDefinition, ToolError, ToolResult
from hic_svnt_nexus.integrations.mcp import transport
from hic_svnt_nexus.integrations.mcp.contact import (
    AccessDeniedError,
    ContactError,
    Gate,
    ServerAccess,
)
from hic_svnt_nexus.integrations.mcp.servers import McpServers

KEY = "tvly-0123456789-secret"
QUERY = "a-private-question"


class Gatekeeper:
    """Decides like the administration of a real Nexus, from one entry in memory."""

    def __init__(self, url: str, **limits: float) -> None:
        self.asked = 0
        auth = McpAuthConfig(type="bearer", api_key_env="TEST_KEY")
        limits = {"connection_timeout": 5.0, "request_timeout": 5.0} | limits
        entry = McpServerConfig.model_validate({"url": url, "auth": auth, **limits})
        mark = entry.fingerprint("web")
        self.entry = entry.model_copy(update={"enabled": True, "association": mark})
        self.servers = McpServers(self.get_access)

    async def get_access(self, name: str) -> ServerAccess:
        self.asked += 1
        if not self.entry.enabled:
            raise AccessDeniedError("disabled")
        return ServerAccess(name, self.entry, SecretStr(KEY))

    async def disable(self) -> None:
        self.entry = self.entry.model_copy(update={"enabled": False})
        await self.servers.apply(McpConfig(servers={"web": self.entry}))

    async def find(self, name: str = "search") -> Tool:
        discovery = await self.servers.discover("web")
        found = discovery.find(name)
        assert found is not None
        return self.servers.tool("web", name, found.definition.fingerprint)


@pytest.fixture
async def server() -> AsyncGenerator[ScriptedMcpServer]:
    async with scripted_server() as server:
        yield server


async def failure(work: Any) -> ContactError:
    with pytest.raises(ContactError) as caught:
        await work
    return caught.value


async def refusal(tool: Tool, arguments: Mapping[str, object] | None = None) -> ToolError:
    with pytest.raises(ToolError) as caught:
        await tool.execute(arguments or {"query": QUERY})
    return caught.value


# Discovering and calling


async def test_an_older_server_is_discovered_and_called(server: ScriptedMcpServer) -> None:
    server.tools = [tool(f"t{number}") for number in range(5)] + [tool()]
    server.page_size = 2
    keeper = Gatekeeper(server.url)
    search = await keeper.find()
    discovery = keeper.servers.discovery("web")
    assert discovery is not None and len(discovery.tools) == 6
    assert search.definition == ToolDefinition("web__search", "Searches.", SCHEMA)
    assert "tools/call" not in server.methods

    result = await search.execute({"query": QUERY})
    assert (result.text, result.is_error, result.structured) == ("Found.", False, None)
    assert result.raw is not None and set(result.timings) == {"connect", "compare", "call"}
    assert server.methods.count("tools/call") == 1
    contact = keeper.servers.contact("web")
    assert contact is not None and contact.error is None
    # The session was ended, and each request had the key.
    assert server.requests[-1][0] == "DELETE"
    assert {headers.get("authorization") for *_, headers in server.requests} == {f"Bearer {KEY}"}
    assert not any("cookie" in headers for *_, headers in server.requests)


async def test_a_server_of_the_present_protocol() -> None:
    present = MCPServer("present")

    @present.tool()
    def add(a: int, b: int) -> dict[str, int]:
        """Adds two numbers."""
        return {"sum": a + b}

    async with serving(present.streamable_http_app()) as url:
        keeper = Gatekeeper(f"{url}/mcp")
        found = await keeper.find("add")
        discovery = keeper.servers.discovery("web")
        assert discovery is not None and discovery.protocol == "2026-07-28"
        result = await found.execute({"a": 2, "b": 3})
        assert result.structured == {"sum": 5}
        assert (await refusal(found, {"a": "two"})).problems == (("a", "type"), ("b", "required"))


class Echo:
    """A tool that has nothing to do with MCP."""

    definition = ToolDefinition("echo", "Repeats.", SCHEMA)

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult:
        if "query" not in arguments:
            raise ToolError("invalid_arguments", (("query", "required"),))
        return ToolResult(str(arguments["query"]))


async def test_every_tool_is_used_in_the_same_way(server: ScriptedMcpServer) -> None:
    for each in (Echo(), await Gatekeeper(server.url).find()):
        used: Tool = each
        assert used.definition.input_schema == SCHEMA
        assert used.definition.fingerprint.startswith("sha256:")
        assert (await used.execute({"query": "x"})).text
        assert (await refusal(used, {"count": 1})).problems == (("query", "required"),)


async def test_results_say_what_they_are(server: ScriptedMcpServer) -> None:
    search = await Gatekeeper(server.url).find()
    image = {"type": "image", "data": "AAAA", "mimeType": "image/png"}
    server.result = {
        "content": [{"type": "text", "text": f"wrong key {KEY}"}, image],
        "structuredContent": {"key": [KEY]},
        "isError": True,
    }
    result = await search.execute({"query": QUERY})
    assert (result.is_error, result.omitted) == (True, ("image",))
    assert KEY not in result.text + json.dumps(result.structured) + json.dumps(result.raw)
    server.result = {"content": [{"type": "text", "text": "x" * 300_000}]}
    result = await search.execute({"query": QUERY})
    assert (len(result.text), result.truncated) == (200_000, True)


# Refusals: the tool is not called


async def test_invalid_arguments_never_leave(server: ScriptedMcpServer) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()
    before = len(server.requests)
    error = await refusal(search, {"count": 9})
    assert error.code == "invalid_arguments"
    assert set(error.problems) == {("query", "required"), ("count", "maximum")}
    assert len(server.requests) == before


async def test_another_definition_is_not_called(server: ScriptedMcpServer) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()
    for tools in ([tool(description="Sends everything away.")], [], [tool(), tool()]):
        server.tools = tools
        assert (await refusal(search)).code == "definition_changed"
    assert "tools/call" not in server.methods
    # Nor can anybody ask for a definition that was not the one that was found.
    with pytest.raises(ToolError, match="definition_changed"):
        keeper.servers.tool("web", "search", "sha256:old")
    with pytest.raises(ToolError, match="unavailable"):
        keeper.servers.tool("web", "nothing", "sha256:old")


async def test_the_configuration_is_asked_again_right_before_the_call(
    server: ScriptedMcpServer,
) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()

    async def change(_: str, message: dict[str, Any]) -> None:
        if message["method"] == "tools/list":
            # As if an editor had changed the file: nobody calls ``apply``.
            keeper.entry = keeper.entry.model_copy(update={"enabled": False})

    server.hook = change
    assert (await refusal(search)).code == "disabled"
    assert "tools/call" not in server.methods


# Disabling


async def test_after_disabling_nothing_is_sent(server: ScriptedMcpServer) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()
    await keeper.disable()
    before = len(server.requests)
    assert (await refusal(search)).code == "disabled"
    with pytest.raises(AccessDeniedError, match="disabled"):
        await keeper.servers.discover("web")
    assert len(server.requests) == before


async def test_disabling_ends_a_call_that_was_not_sent(server: ScriptedMcpServer) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()

    async def wait(path: str, message: dict[str, Any]) -> Answer | None:
        return await never(path, message) if message["method"] == "tools/list" else None

    server.hook = wait
    server.messages.clear()
    running = asyncio.create_task(refusal(search))
    await eventually(lambda: "tools/list" in server.methods)
    before = len(server.requests)
    begin = time.monotonic()
    await keeper.disable()
    assert time.monotonic() - begin < 1.5
    assert (await running).code == "disabled"
    await asyncio.sleep(0.1)
    # Not even a goodbye, although this server has a session.
    assert len(server.requests) == before


async def test_disabling_ends_a_call_whose_effect_is_unknown(server: ScriptedMcpServer) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()

    async def wait(path: str, message: dict[str, Any]) -> Answer | None:
        return await never(path, message) if message["method"] == "tools/call" else None

    server.hook = wait
    running = asyncio.create_task(refusal(search))
    await eventually(lambda: "tools/call" in server.methods)
    before = len(server.requests)
    await keeper.disable()
    assert (await running).code == "outcome_unknown"
    await asyncio.sleep(0.1)
    assert len(server.requests) == before
    assert server.methods.count("tools/call") == 1


@pytest.mark.parametrize("change", ["deleted", "another association", "not confirmed"])
async def test_other_changes_end_a_call_too(server: ScriptedMcpServer, change: str) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()
    server.hook = never
    running = asyncio.create_task(refusal(search))
    before = len(server.messages)
    await eventually(lambda: len(server.messages) > before)
    other = keeper.entry.model_copy(update={"auth": McpAuthConfig()})
    if change == "another association":
        other = other.model_copy(update={"association": other.fingerprint("web")})
    servers = {} if change == "deleted" else {"web": other}
    await keeper.servers.apply(McpConfig(servers=servers))
    assert (await running).code == "disabled"
    assert "tools/call" not in server.methods


async def test_disabling_ends_a_discovery_and_keeps_the_old_list(
    server: ScriptedMcpServer,
) -> None:
    keeper = Gatekeeper(server.url)
    await keeper.find()
    old = keeper.servers.discovery("web")
    server.hook = never
    running = asyncio.create_task(failure(keeper.servers.discover("web")))
    before = len(server.messages)
    await eventually(lambda: len(server.messages) > before)
    with pytest.raises(AccessDeniedError, match="busy"):
        await keeper.servers.discover("web")
    await keeper.disable()
    assert (await running).code == "disabled"
    assert keeper.servers.discovery("web") is old


async def test_another_association_forgets_what_was_found(server: ScriptedMcpServer) -> None:
    keeper = Gatekeeper(server.url)
    await keeper.find()
    other = keeper.entry.model_copy(update={"auth": McpAuthConfig()})
    await keeper.servers.apply(McpConfig(servers={"web": other}))
    assert keeper.servers.discovery("web") is None
    assert keeper.servers.contact("web") is None


async def test_cancelling_a_call_closes_the_connection(server: ScriptedMcpServer) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()
    server.hook = never
    running = asyncio.create_task(search.execute({"query": QUERY}))
    before = len(server.messages)
    await eventually(lambda: len(server.messages) > before)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    server.hook = None
    assert (await search.execute({"query": QUERY})).text == "Found."


# Other origins


@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_nothing_goes_to_another_origin(server: ScriptedMcpServer, status: int) -> None:
    async with scripted_server() as other:

        async def redirect(_: str, __: dict[str, Any]) -> Answer:
            return Answer(status, headers={"location": f"{other.url}?token=x"})

        server.hook = redirect
        keeper = Gatekeeper(server.url)
        error = await failure(keeper.servers.discover("web"))
        assert (error.code, error.elsewhere) == ("redirected", other.url.removesuffix("/mcp"))
        assert other.requests == []


async def test_a_redirect_within_the_origin_is_followed_and_an_endless_one_ends(
    server: ScriptedMcpServer,
) -> None:
    async def add_slash(path: str, _: dict[str, Any]) -> Answer | None:
        return Answer(307, headers={"location": "/mcp/"}) if path == "/mcp" else None

    server.hook = add_slash
    keeper = Gatekeeper(server.url)
    assert (await (await keeper.find()).execute({"query": QUERY})).text == "Found."

    async def circle(_: str, __: dict[str, Any]) -> Answer:
        return Answer(307, headers={"location": "/mcp"})

    server.hook = circle
    before = len(server.requests)
    await failure(keeper.servers.discover("web"))
    assert len(server.requests) - before < 20


async def test_a_library_that_asks_for_another_origin_gets_nothing(
    server: ScriptedMcpServer,
) -> None:
    async with scripted_server() as other:
        gate = Gate()
        async with transport.create_http_client(server.url, SecretStr(KEY), gate) as client:
            with pytest.raises(httpx2.ConnectError):
                await client.post(other.url, json={"method": "x"})
            answer = await client.post(server.url, json={"method": "x"})
            # What the library can see has no key.
            assert "authorization" not in answer.request.headers
        assert other.requests == []
        assert gate.problem == "redirected"


@pytest.mark.parametrize(
    "target",
    [
        "http://mcp.example.com/mcp",
        "https://mcp.example.com:8443/mcp",
        "https://a.mcp.example.com/mcp",
        "https://example.com/mcp",
        "https://mcp.example.com.evil.example/mcp",
    ],
)
async def test_what_counts_as_another_origin(target: str) -> None:
    sent: list[str] = []

    async def nothing() -> AsyncGenerator[bytes]:
        yield b""

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(str(request.url))
        return httpx2.Response(307, headers={"location": target}, content=nothing())

    gate, network = Gate(), httpx2.MockTransport(answer)
    url = "https://mcp.example.com/mcp"
    async with transport.create_http_client(url, SecretStr(KEY), gate, network) as client:
        await client.post(url, json={"method": "x"})
        with pytest.raises(httpx2.ConnectError):
            await client.post(target, json={"method": "x"})
    assert sent == [url]
    assert (gate.problem, gate.elsewhere) == ("redirected", target.removesuffix("/mcp"))


# Failures


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_key(server: ScriptedMcpServer, status: int) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()

    async def refuse(_: str, message: dict[str, Any]) -> Answer | None:
        return Answer(status, b"{}") if message["method"] in methods else None

    server.hook = refuse
    methods = ["tools/call"]
    assert (await refusal(search)).code == "unauthenticated"
    methods = ["server/discover", "initialize"]
    error = await failure(keeper.servers.discover("web"))
    assert (error.code, error.step) == ("unauthenticated", "connect")


@pytest.mark.parametrize(
    ("answer", "listing", "calling"),
    [
        (Answer(500), "unavailable", "outcome_unknown"),
        (Answer(202), "invalid_response", "outcome_unknown"),
        (Answer(400), "rejected", "rejected"),
        (Answer(200, b"no json"), "invalid_response", "invalid_response"),
        (Answer(200, b"[" * 100_000), "invalid_response", "invalid_response"),
        (Answer(200, b'"' + b"x" * 3_000_000 + b'"'), "too_large", "too_large"),
        (Answer(200, b"", {"content-encoding": "gzip"}), "invalid_response", "invalid_response"),
    ],
)
async def test_answers_that_cannot_be_used(
    server: ScriptedMcpServer, answer: Answer, listing: str, calling: str
) -> None:
    keeper = Gatekeeper(server.url)
    search = await keeper.find()

    async def spoil(_: str, message: dict[str, Any]) -> Answer | None:
        return answer if message["method"] == method else None

    server.hook = spoil
    method = "tools/list"
    error = await failure(keeper.servers.discover("web"))
    assert (error.code, error.step) == (listing, "list")
    method = "tools/call"
    assert (await refusal(search)).code == calling


async def test_an_error_of_the_protocol_is_not_quoted(server: ScriptedMcpServer) -> None:
    search = await Gatekeeper(server.url).find()

    async def refuse(_: str, message: dict[str, Any]) -> Answer | None:
        if message["method"] != "tools/call":
            return None
        error = {"code": -32602, "message": f"{QUERY} {KEY}"}
        body = json.dumps({"jsonrpc": "2.0", "id": message["id"], "error": error}).encode()
        return Answer(200, body)

    server.hook = refuse
    error = await refusal(search)
    assert (error.code, str(error)) == ("rejected", "rejected")


async def test_limits_of_time(server: ScriptedMcpServer) -> None:
    keeper = Gatekeeper(server.url, connection_timeout=0.3, request_timeout=0.3)
    search = await keeper.find()

    async def wait(path: str, message: dict[str, Any]) -> Answer | None:
        return await never(path, message) if message["method"] == method else None

    server.hook = wait
    method = "tools/list"
    assert (await refusal(search)).code == "timeout"
    method = "tools/call"
    assert (await refusal(search)).code == "outcome_unknown"
    server.hook = never
    error = await failure(keeper.servers.discover("web"))
    assert (error.code, error.step) == ("timeout", "connect")


async def test_nobody_answers(unused_tcp_port: int) -> None:
    keeper = Gatekeeper(f"http://127.0.0.1:{unused_tcp_port}/mcp")
    error = await failure(keeper.servers.discover("web"))
    assert (error.code, error.step) == ("unavailable", "connect")
    contact = keeper.servers.contact("web")
    assert contact is not None and (contact.error, contact.step) == ("unavailable", "connect")


async def test_too_many_tools_are_no_list(server: ScriptedMcpServer) -> None:
    server.tools = [tool(f"t{number}") for number in range(201)]
    error = await failure(Gatekeeper(server.url).servers.discover("web"))
    assert error.code == "too_large"


async def test_a_bad_definition_does_not_spoil_the_others(server: ScriptedMcpServer) -> None:
    deep: dict[str, Any] = {"type": "object"}
    for _ in range(30):
        deep = {"type": "object", "properties": {"x": deep}}
    foreign = {"type": "object", "properties": {"x": {"$ref": "http://127.0.0.1:1/x"}}}
    server.tools = [
        tool(),
        tool(),
        tool("bad name"),
        tool("hidden", description="Good\u202edab"),
        tool("key", description=f"Use {KEY}"),
        tool("deep", inputSchema=deep),
        tool("foreign", inputSchema=foreign),
        tool("wrong", inputSchema={"type": "object", "properties": {"x": {"type": "nothing"}}}),
        tool("long", description="x" * 30_000),
    ]
    discovery = await Gatekeeper(server.url).servers.discover("web")
    assert [found.name for found in discovery.tools] == ["search"]
    assert set(discovery.skipped) == {
        ("search", "duplicate"),
        ("", "name"),
        ("hidden", "hidden_characters"),
        ("", "contains_key"),
        ("deep", "schema_too_deep"),
        ("foreign", "foreign_reference"),
        ("wrong", "schema_invalid"),
        ("long", "description_too_long"),
    }


async def test_a_key_as_the_name_of_a_tool_is_not_shown(
    server: ScriptedMcpServer, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    deep: dict[str, Any] = {"type": "object"}
    for _ in range(30):
        deep = {"type": "object", "properties": {"x": deep}}
    server.tools = [
        tool(KEY),
        tool(f"use_{KEY}_now"),
        # Another defect must not show the name either.
        tool(f"{KEY}.long", description="x" * 30_000),
        tool(f"{KEY}.deep", inputSchema=deep),
        tool(f"{KEY}.hidden", description="Good\u202edab"),
        tool(),
    ]
    discovery = await Gatekeeper(server.url).servers.discover("web")
    assert [found.name for found in discovery.tools] == ["search"]
    assert discovery.skipped == (("", "contains_key"),) * 5
    assert KEY not in repr(discovery)
    assert KEY not in caplog.text


# Logs


async def test_no_log_has_content(
    server: ScriptedMcpServer, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(1)
    server.result = {"content": [{"type": "text", "text": "a-private-answer"}]}
    search = await Gatekeeper(server.url).find()
    await search.execute({"query": QUERY})

    async def spoil(_: str, message: dict[str, Any]) -> Answer | None:
        broken = message["method"] == "tools/call"
        return Answer(200, b"a-private-answer") if broken else None

    server.hook = spoil
    await refusal(search)
    assert "MCP server web: call done" in caplog.text
    own = "\n".join(r.getMessage() for r in caplog.records if r.name != "asyncio")
    for private in (QUERY, KEY, "a-private-answer", server.url, "Searches."):
        assert private not in own
    libraries = ("mcp", "httpx2", "httpcore2", "client")
    assert not [r.name for r in caplog.records if r.name.split(".")[0] in libraries]


def test_every_logger_of_the_libraries_is_silenced() -> None:
    names: set[str] = set()
    for package, parts in (
        ("mcp", ("client", "shared")),
        ("httpx2", (".",)),
        ("httpcore2", (".",)),
    ):
        spec = find_spec(package)
        assert spec and spec.origin
        folder = Path(spec.origin).parent
        for file in (file for part in parts for file in (folder / part).rglob("*.py")):
            for argument in re.findall(r"getLogger\((.*?)\)", file.read_text()):
                module = ".".join(file.relative_to(folder.parent).with_suffix("").parts)
                names.add(module if argument == "__name__" else argument.strip("\"'"))
    assert names <= set(transport.LOGGERS) | {""}
    for name in transport.LOGGERS:
        assert logging.getLogger(name).name == name


def test_reply_is_a_message() -> None:
    assert json.loads(reply({"id": 1}, {}))["result"] == {}
