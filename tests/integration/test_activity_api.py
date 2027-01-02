"""The activity API: who may use it, and records written by the running application."""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fixtures.records import TOOL_RUN
from fixtures.satellite import eventually
from fixtures.workspace import owning
from httpx import ASGITransport, AsyncClient

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import (
    BackendConfig,
    JsonlConfig,
    ObservabilityConfig,
    Settings,
)
from hic_svnt_nexus.observability.jsonl import to_json

URL = "/api/activity"


@asynccontextmanager
async def running(
    path: Path | None, *, client: str = "127.0.0.1", listen: str = "127.0.0.1"
) -> AsyncGenerator[AsyncClient]:
    jsonl = JsonlConfig(enabled=path is not None)
    settings = Settings(
        backend=BackendConfig(host=listen, frontend_dir=Path("none")),
        observability=ObservabilityConfig(jsonl=jsonl),
    )
    with owning(path.parent if path else Path("data")) as workspace:
        app = create_app(settings, workspace=workspace)
        transport = ASGITransport(app, client=(client, 1234))
        async with (
            app.router.lifespan_context(app),
            AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as http,
        ):
            yield http


async def test_requests_appear_without_their_content(tmp_path: Path) -> None:
    path = tmp_path / "private-directory" / "requests.jsonl"
    async with running(path) as client:
        assert (await client.get(URL)).json()["storage"] == "empty"
        conversation = (await client.post("/api/conversations")).json()["id"]
        messages = f"/api/conversations/{conversation}/messages"
        await client.post(messages, json={"text": "What time is it?"})
        await client.post("/api/conversations/private-words/messages", json={"text": "secret"})
        # The application stores them in a thread of its own.
        await eventually(lambda: path.exists() and path.read_bytes().count(b"\n") == 2)
        response = await client.get(URL)
    assert response.headers["cache-control"] == "no-store"
    answer = response.json()
    refused, skill = [item["record"] for item in answer["requests"]]
    assert (refused["kind"], refused["reason"]) == ("refused_request", "conversation_not_found")
    assert skill["measured_by_nexus"]["skill"]["name"] == "datetime"
    assert skill["model_call"] is None
    route = skill["measured_by_nexus"]["route"]
    [attempt] = route["attempts"]
    assert route["outcome"] == attempt["outcome"] == "selected"
    assert (attempt["router"], attempt["then"]) == ("phrases", "stopped_selected")
    assert answer["summary"]["completion_rate"] == 0.5
    for private in ("What time", "secret", "private-words", "private-directory", conversation):
        assert private not in response.text


async def test_every_call_of_a_run_with_tools_is_returned(tmp_path: Path) -> None:
    path = tmp_path / "requests.jsonl"
    stored = json.dumps(to_json(TOOL_RUN, {"local", "small"}, datetime.now(UTC))) + "\n"
    path.write_text(stored, encoding="utf-8")
    async with running(path) as client:
        answer = (await client.get(URL, params={"period": "all", "run": "5555"})).json()
    [record] = [item["record"] for item in answer["requests"]]
    [asking], [search] = record["earlier_model_calls"], record["tool_calls"]
    assert search["requested_by"] == asking["call_id"]
    assert search["result_sent_to"] == record["model_call"]["call_id"]
    summary = answer["summary"]
    assert (summary["input"]["tokens"], summary["output"]["tokens"]) == (1872, 63)
    assert summary["model_calls"] == 2
    assert path.read_text(encoding="utf-8") == stored


async def test_nothing_is_stored_by_default() -> None:
    async with running(None) as client:
        answer = (await client.get(URL)).json()
    assert (answer["storage"], answer["summary"], answer["requests"]) == ("disabled", None, [])


@pytest.mark.parametrize("client", ["192.168.1.20", "10.0.0.1", "2001:db8::1"])
async def test_other_computers_are_refused(tmp_path: Path, client: str) -> None:
    async with running(tmp_path / "x.jsonl", client=client, listen="0.0.0.0") as http:
        response = await http.get(URL)
        assert response.status_code == 403
        assert set(response.json()) == {"detail"}
        # Only activity is restricted; the rest of --lan is unchanged.
        assert (await http.get("/api/health")).status_code == 200


@pytest.mark.parametrize(
    "host", ["evil.example", "evil.example:8000", "127.0.0.1.evil.example", "192.168.1.5", "", "["]
)
async def test_foreign_names_are_refused(tmp_path: Path, host: str) -> None:
    async with running(tmp_path / "x.jsonl") as http:
        assert (await http.get(URL, headers={"Host": host})).status_code == 403


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1", "[::1]:8000", "LOCALHOST"])
async def test_this_computer_may_use_it_even_with_lan(tmp_path: Path, host: str) -> None:
    async with running(tmp_path / "x.jsonl", listen="0.0.0.0") as http:
        assert (await http.get(URL, headers={"Host": host})).status_code == 200


@pytest.mark.parametrize(
    "query",
    [
        "period=1y",
        "outcome=unknown",
        "model=" + "x" * 201,
        "client=" + "x" * 201,
        "run=words",
        "run=" + "a" * 33,
        "from=2026-12-31T10:00",
    ],
    ids=lambda query: query[:12],
)
async def test_unknown_filters_are_refused(tmp_path: Path, query: str) -> None:
    async with running(tmp_path / "x.jsonl") as http:
        assert (await http.get(f"{URL}?{query}")).status_code == 422


async def test_path_cannot_be_chosen(tmp_path: Path) -> None:
    other = tmp_path / "other.jsonl"
    other.write_text("private\n", encoding="utf-8")
    async with running(tmp_path / "x.jsonl") as http:
        answer = (await http.get(URL, params={"path": str(other)})).json()
    assert (answer["storage"], answer["coverage"]["skipped_lines"]) == ("empty", 0)


async def test_api_only_reads(tmp_path: Path) -> None:
    async with running(tmp_path / "x.jsonl") as http:
        for method in ("POST", "PUT", "DELETE"):
            assert (await http.request(method, URL)).status_code == 405
