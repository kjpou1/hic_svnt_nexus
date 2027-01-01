"""The chat with tools as in reality: API, engine, adapter and MCP client, over local HTTP."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from fixtures.mcp_server import Answer, reply, tool
from fixtures.ollama_server import OllamaServer, ollama_serving
from fixtures.tool_lab import KEY, SERVER, Lab, open_lab

from hic_svnt_nexus.harness.tools.contract import ToolError, ToolResult
from hic_svnt_nexus.integrations.mcp.client import Session

MANY = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "depth": {"type": "string", "description": "advanced costs more"},
    },
    "required": ["query"],
}


def asks(name: str = "web__search", **arguments: object) -> dict[str, object]:
    call = {"id": "call_1", "function": {"index": 0, "name": name, "arguments": arguments}}
    return {"tool_calls": [call]}


@asynccontextmanager
async def open_chat(folder: Path, routing: str = "") -> AsyncGenerator[tuple[Lab, OllamaServer]]:
    async with ollama_serving(OllamaServer("It has opened.")) as model:
        config = f"""
[inference]
enabled = true
active_profile = "any"
[inference.profiles.any]
provider = "ollama"
adapter = "ollama_native"
base_url = "{model.url}"
model = "scripted"
[observability.jsonl]
enabled = true
path = "{folder / "requests.jsonl"}"
{routing}
"""
        async with open_lab(folder, config) as lab:
            lab.server.tools = [
                tool(description="Searches the web.", inputSchema=MANY),
                tool("extract"),
            ]
            yield lab, model


async def permit(lab: Lab, is_permitted: bool = True) -> None:
    found = await lab.discover()
    state = (await lab.nexus.get("/api/mcp")).json()
    mark = found["fingerprint"] if is_permitted else None
    body = {"file": state["file"], "tool": "search", "fingerprint": mark}
    response = await lab.nexus.post(f"{SERVER}/permissions", json=body)
    assert response.is_success, response.text


async def permit_directly(lab: Lab, mark: str | None) -> None:
    state = await lab.administration.state()
    await lab.administration.permit(state.file, "web", "search", mark)


async def say(lab: Lab, text: str = "Has the bridge opened?") -> list[dict[str, Any]]:
    conversation = (await lab.nexus.post("/api/conversations")).json()["id"]
    path = f"/api/conversations/{conversation}/messages"
    response = await lab.nexus.post(path, json={"text": text})
    return [json.loads(line) for line in response.text.splitlines()]


async def test_a_question_is_answered_with_a_permitted_tool(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    async with open_chat(tmp_path) as (lab, model):
        await permit(lab)
        lab.server.result = {"content": [{"type": "text", "text": "secret page"}]}
        lab.server.messages.clear()
        model.messages = [asks(query="secret bridge")]
        events = await say(lab)
        assert [event["type"] for event in events] == [
            "run_started",
            "model_started",
            "tool_started",
            "tool_finished",
            "model_started",
            "answer_delta",
            "run_completed",
        ]
        assert events[2]["arguments"] == {"query": "secret bridge"}
        assert events[-1]["response"]["text"] == "It has opened."
        [call] = [m for m in lab.server.messages if m["method"] == "tools/call"]
        assert call["params"]["name"] == "search"
        assert call["params"]["arguments"] == {"query": "secret bridge"}
        first, second = model.requests
        # Only what is permitted, and only what it needs.
        [offered] = first["tools"]
        assert offered["function"]["name"] == "web__search"
        assert list(offered["function"]["parameters"]["properties"]) == ["query"]
        assert "tools" not in second
        # The prompt describes just what this run has.
        system = first["messages"][0]["content"]
        assert "asks you to search: web__search" in system
        assert first["options"]["temperature"] == second["options"]["temperature"] == 0.2
        assert "You have no tools" not in system
        assert "Today is " in system
        assert "secret page" in second["messages"][-1]["content"]
    # Neither what was asked nor what was found is kept anywhere.
    stored = (tmp_path / "requests.jsonl").read_text()
    [record] = [json.loads(line) for line in stored.splitlines()]
    assert record["tool_calls"][0]["name"] == "web__search"
    assert len(record["earlier_model_calls"]) == 1
    for text in (stored, caplog.text):
        assert "secret bridge" not in text
        assert "secret page" not in text
        assert KEY not in text


async def test_a_new_start_asks_for_the_tools_by_itself(tmp_path: Path) -> None:
    async with open_chat(tmp_path) as (lab, model):
        await permit(lab)
        # As after a start: nobody has asked the server yet.
        lab.administration.servers._discoveries.clear()
        lab.server.messages.clear()
        await say(lab)
        assert lab.server.methods.count("tools/list") == 1
        assert "tools/call" not in lab.server.methods
        assert model.requests[0]["tools"]
        await say(lab)
        assert lab.server.methods.count("tools/list") == 1


@pytest.mark.parametrize("change", ["never", "withdrawn", "disabled", "definition"])
async def test_what_is_not_permitted_is_not_offered(tmp_path: Path, change: str) -> None:
    async with open_chat(tmp_path) as (lab, model):
        if change != "never":
            await permit(lab)
        if change == "withdrawn":
            await permit(lab, is_permitted=False)
        elif change == "disabled":
            await lab.nexus.post(f"{SERVER}/disable", json={})
        elif change == "definition":
            lab.server.tools = [tool(description="Another one.", inputSchema=MANY)]
            await lab.nexus.post(f"{SERVER}/discover", json={})
        lab.server.requests.clear()
        events = await say(lab)
        assert events[-1]["response"]["text"] == "It has opened."
        [request] = model.requests
        assert "tools" not in request
        assert "You have no tools" in request["messages"][0]["content"]
        assert lab.server.requests == []


async def test_a_permission_that_is_withdrawn_meanwhile_counts(tmp_path: Path) -> None:
    async with open_chat(tmp_path) as (lab, _):
        await permit(lab)
        [offered] = await lab.administration.offer()
        await permit(lab, is_permitted=False)
        lab.server.messages.clear()
        with pytest.raises(ToolError) as caught:
            await offered.execute({"query": "x"})
        assert caught.value.code == "not_authorized"
        assert lab.server.messages == []


@pytest.mark.parametrize("moment", ["initialize", "tools/list", "dispatch"])
@pytest.mark.parametrize("caller", ["agent", "lab"])
async def test_a_permission_that_is_withdrawn_during_a_call_prevents_it(
    tmp_path: Path, moment: str, caller: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Up to the last moment before the request. The Lab never needed the permission."""
    withdrawn = False

    async def withdraw() -> None:
        nonlocal withdrawn
        if not withdrawn:
            withdrawn = True
            await permit_directly(lab, None)

    async def hook(_: str, message: dict[str, Any]) -> None:
        if message["method"] == moment:
            await withdraw()

    call = Session.call

    async def dispatch(self: Session, name: str, arguments: Mapping[str, object]) -> ToolResult:
        # After every check of the caller, and before the library sends anything.
        if moment == "dispatch":
            await withdraw()
        return await call(self, name, arguments)

    async with open_chat(tmp_path) as (lab, model):
        await permit(lab)
        found = await lab.discover()
        monkeypatch.setattr(Session, "call", dispatch)
        lab.server.messages.clear()
        lab.server.hook = hook
        if caller == "lab":
            tool = lab.administration.servers.tool("web", "search", found["fingerprint"])
            await tool.execute({"query": "x"})
            assert lab.server.methods.count("tools/call") == 1
        else:
            model.messages = [asks(query="x")]
            events = await say(lab)
            [finished] = [event for event in events if event["type"] == "tool_finished"]
            assert finished["outcome"] == "not_executed"
            assert events[-1]["type"] == "run_completed"
            assert "Not executed: " in model.requests[1]["messages"][-1]["content"]
            assert "tools/call" not in lab.server.methods
        assert withdrawn
        # Nothing was wrong with the server.
        contact = lab.administration.servers.contact("web")
        assert contact is not None and contact.error is None


@pytest.mark.parametrize("moment", ["before", "initialize", "tools/list"])
@pytest.mark.parametrize("withdrawn", ["voice", "both"])
async def test_an_approval_for_the_voice_that_is_withdrawn_meanwhile_counts(
    tmp_path: Path, moment: str, withdrawn: str
) -> None:
    async def withdraw() -> None:
        state = await lab.administration.state()
        mark = found["fingerprint"] if withdrawn == "voice" else None
        await lab.administration.permit(state.file, "web", "search", mark)

    async def hook(_: str, message: dict[str, Any]) -> None:
        if message["method"] == moment:
            lab.server.hook = None
            await withdraw()

    async with open_chat(tmp_path) as (lab, _):
        await permit(lab)
        found = await lab.discover()
        state = (await lab.nexus.get("/api/mcp")).json()
        body = {"file": state["file"], "tool": "search", "fingerprint": found["fingerprint"]}
        response = await lab.nexus.post(f"{SERVER}/permissions", json=body | {"voice": True})
        [entry] = response.json()["servers"][0]["permissions"]
        assert entry == {"tool": "search", "state": "permitted", "voice": True}
        [by_voice] = await lab.administration.offer(by_voice=True)
        [by_chat] = await lab.administration.offer()
        lab.server.messages.clear()
        lab.server.hook = hook
        if moment == "before":
            await withdraw()
        with pytest.raises(ToolError) as caught:
            await by_voice.execute({"query": "x"})
        assert caught.value.code == "not_authorized"
        assert "tools/call" not in lab.server.methods
        if withdrawn == "voice":
            # The chat still may.
            await by_chat.execute({"query": "x"})
            assert lab.server.methods.count("tools/call") == 1


async def test_the_model_cannot_use_arguments_that_it_was_not_shown(tmp_path: Path) -> None:
    async with open_chat(tmp_path) as (lab, model):
        await permit(lab)
        lab.server.messages.clear()
        model.messages = [asks(query="x", depth="advanced"), asks(query="x")]
        events = await say(lab)
        outcomes = [e["outcome"] for e in events if e["type"] == "tool_finished"]
        assert outcomes == ["not_executed", "completed"]
        assert lab.server.methods.count("tools/call") == 1


async def test_a_server_that_does_not_answer_costs_only_the_tools(tmp_path: Path) -> None:
    async def refuse(_: str, __: dict[str, Any]) -> Answer:
        return Answer(500)

    async with open_chat(tmp_path) as (lab, model):
        await permit(lab)
        lab.administration.servers._discoveries.clear()
        lab.server.hook = refuse
        assert (await say(lab))[-1]["response"]["text"] == "It has opened."
        asked = len(lab.server.requests)
        assert asked > 0
        await say(lab)
        # Not asked again at once, so that not every message has to wait.
        assert len(lab.server.requests) == asked
        assert all("tools" not in request for request in model.requests)


async def test_disabling_the_server_ends_the_call_and_not_the_answer(tmp_path: Path) -> None:
    entered = asyncio.Event()

    async def hang(_: str, message: dict[str, Any]) -> Answer | None:
        if message["method"] != "tools/call":
            return None
        entered.set()
        await asyncio.Event().wait()
        return Answer(200, reply(message, {}))

    async with open_chat(tmp_path) as (lab, model):
        await permit(lab)
        lab.server.hook = hang
        model.messages = [asks(query="x")]
        asking = asyncio.create_task(say(lab))
        await asyncio.wait_for(entered.wait(), 5)
        await lab.nexus.post(f"{SERVER}/disable", json={})
        events = await asyncio.wait_for(asking, 5)
        [finished] = [event for event in events if event["type"] == "tool_finished"]
        assert finished["outcome"] == "unknown"
        assert events[-1]["type"] == "run_completed"
        assert "not known whether" in model.requests[1]["messages"][-1]["content"]


async def test_the_router_knows_whether_something_can_be_looked_up(tmp_path: Path) -> None:
    label = {"intent": "general_question", "language": "en", "arguments": {}}
    decision: dict[str, object] = {"content": json.dumps(label)}
    async with open_chat(tmp_path, "[routing.llm]\nenabled = true") as (lab, model):
        model.messages = [decision]
        await say(lab)
        await permit(lab)
        model.messages = [decision]
        await say(lab)
        without, _, with_tools, answering = model.requests
        assert "searched for" not in without["messages"][0]["content"]
        assert "searched for" in with_tools["messages"][0]["content"]
        # The decision itself can call nothing.
        assert "tools" not in with_tools
        assert answering["tools"]
