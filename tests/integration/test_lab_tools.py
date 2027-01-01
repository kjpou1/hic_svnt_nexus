"""The experiment with a tool: alone with a tool without MCP, and over HTTP with a real server."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Mapping
from pathlib import Path
from typing import Any

import pytest
from fixtures.mcp_server import SCHEMA, Answer, never, tool
from fixtures.satellite import eventually
from fixtures.tool_lab import KEY, RUN, SERVER, Lab, open_lab
from httpx import Response

from hic_svnt_nexus.harness.tools.contract import ToolDefinition, ToolError, ToolResult
from hic_svnt_nexus.lab.events import ExperimentFinished, ToolAnswered
from hic_svnt_nexus.lab.fixtures import LastCall
from hic_svnt_nexus.lab.tools import tool_call

QUERY = "a-private-question"


class Scripted:
    """A tool that has nothing to do with MCP."""

    definition = ToolDefinition("scripted", "", SCHEMA)

    def __init__(self, outcome: ToolResult | ToolError) -> None:
        self.outcome = outcome
        self.calls: list[Mapping[str, object]] = []

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult:
        self.calls.append(arguments)
        if isinstance(self.outcome, ToolError):
            raise self.outcome
        return self.outcome


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (ToolResult("Found."), ("passed", None)),
        (ToolResult("Sorry.", is_error=True), ("failed", None)),
        (ToolError("outcome_unknown"), ("error", "outcome_unknown")),
    ],
)
async def test_any_tool_is_called_once(
    outcome: ToolResult | ToolError, expected: tuple[str, str | None]
) -> None:
    scripted = Scripted(outcome)
    events = [
        event async for event in tool_call(scripted, {"query": QUERY}, {"tool": "x"}, LastCall())
    ]
    finished = events[-1]
    assert isinstance(finished, ExperimentFinished)
    assert (finished.outcome, finished.error) == expected
    assert scripted.calls == [{"query": QUERY}]
    # An answer that reports an error is still shown.
    answered = [event for event in events if isinstance(event, ToolAnswered)]
    assert len(answered) == isinstance(outcome, ToolResult)
    assert "Found." not in repr(events)


@pytest.fixture
async def lab(tmp_path: Path) -> AsyncGenerator[Lab]:
    async with open_lab(tmp_path) as lab:
        yield lab


def read(response: Response) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]


def only(events: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    [event] = [event for event in events if event["type"] == kind]
    return event


async def test_a_tool_is_called_on_the_way_of_production(
    lab: Lab, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    body = await lab.discover()
    lab.server.result = {
        "content": [{"type": "text", "text": f"a-private-answer {KEY}"}],
        "structuredContent": {"found": 1},
    }
    # A server may need what JavaScript cannot count.
    arguments = {"query": QUERY, "big": 12345678901234567890}
    response = await lab.run(body, arguments)
    assert response.headers["cache-control"] == "no-store"
    events = read(response)
    assert events[0]["experiment"] == "tool-call"
    assert events[0]["settings"] == body
    assert events[0]["device_id"] is None
    answered = only(events, "tool_answered")
    assert answered["text"].startswith("a-private-answer")
    assert answered["structured"] == {"found": 1}
    assert answered["raw"]["structuredContent"] == {"found": 1}
    measured = [event["name"] for event in events if event["type"] == "measurement"]
    assert measured == ["connect", "compare", "call", "total", "answer_size"]
    assert (events[-1]["outcome"], events[-1]["error"]) == ("passed", None)
    [call] = [m for m in lab.server.messages if m["method"] == "tools/call"]
    assert call["params"]["arguments"] == arguments
    # The key is nowhere, and no content is in the log or in a file.
    assert KEY not in response.text
    own = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("hic_svnt"))
    assert "tool-call: passed" in own
    files = [file.read_text() for file in lab.folder.iterdir() if file.name != ".env"]
    for private in (QUERY, "a-private-answer", KEY):
        assert private not in own
        assert not any(private in text for text in files)
    # Neither a record nor a permission.
    assert (await lab.nexus.get("/api/mcp")).json()["servers"][0]["permissions"] == []


async def test_invalid_arguments_are_named_and_not_sent(lab: Lab) -> None:
    body = await lab.discover()
    before = len(lab.server.requests)
    events = read(await lab.run(body, {"count": 9}))
    problems = only(events, "arguments_refused")["problems"]
    assert sorted(problems) == [["count", "maximum"], ["query", "required"]]
    assert events[-1]["error"] == "invalid_arguments"
    events = read(await lab.run(body, {"query": "x" * 110_000}))
    assert only(events, "arguments_refused")["problems"] == [["", "too_long"]]
    assert (await lab.run(body, {"query": "x" * 130_000})).status_code == 413
    for wrong in ([], "text", None):
        assert (await lab.run(body, wrong)).status_code == 422
    assert len(lab.server.requests) == before


async def test_only_what_was_seen_can_be_called(lab: Lab) -> None:
    body = {"server": "web", "tool": "search", "fingerprint": "sha256:x"}
    refused = await lab.run(body, {"query": QUERY})
    assert (refused.status_code, refused.json()["detail"]) == (409, "tool_not_discovered")
    body = await lab.discover()
    refused = await lab.run(body | {"fingerprint": "sha256:x"}, {"query": QUERY})
    assert (refused.status_code, refused.json()["detail"]) == (409, "tool_changed")
    lab.server.tools = [tool(description="Something else.")]
    events = read(await lab.run(body, {"query": QUERY}))
    assert events[-1]["error"] == "definition_changed"
    assert "tools/call" not in lab.server.methods


async def test_a_disabled_server_is_not_contacted(lab: Lab) -> None:
    body = await lab.discover()
    await lab.nexus.post(f"{SERVER}/disable", json={})
    before = len(lab.server.requests)
    events = read(await lab.run(body, {"query": QUERY}))
    assert events[-1]["error"] == "disabled"
    assert len(lab.server.requests) == before


async def wait_in_call(path: str, message: dict[str, Any]) -> Answer | None:
    return await never(path, message) if message["method"] == "tools/call" else None


async def test_closing_the_request_closes_the_connection_to_the_server(
    lab: Lab, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    body = await lab.discover()
    lab.server.hook = wait_in_call
    running = asyncio.create_task(lab.run(body, {"query": QUERY}))
    await eventually(lambda: "tools/call" in lab.server.methods)
    running.cancel()
    await eventually(lambda: lab.server.abandoned == 1)
    await eventually(lambda: "tool-call: cancelled" in caplog.text)
    assert lab.server.methods.count("tools/call") == 1


async def test_disabling_ends_a_call_of_the_lab(lab: Lab) -> None:
    body = await lab.discover()
    lab.server.hook = wait_in_call
    running = asyncio.create_task(lab.run(body, {"query": QUERY}))
    await eventually(lambda: "tools/call" in lab.server.methods)
    await lab.nexus.post(f"{SERVER}/disable", json={})
    assert read(await running)[-1]["error"] == "outcome_unknown"


async def test_other_websites_cannot_call_a_tool(lab: Lab) -> None:
    body = await lab.discover()
    before = len(lab.server.requests)
    for headers in ({"origin": "https://evil.example"}, {"sec-fetch-site": "cross-site"}):
        refused = await lab.nexus.post(RUN, json=body | {"arguments": {}}, headers=headers)
        assert refused.status_code == 403
    text = json.dumps(body | {"arguments": {}})
    plain = await lab.nexus.post(RUN, content=text, headers={"content-type": "text/plain"})
    assert plain.status_code == 415
    assert len(lab.server.requests) == before
