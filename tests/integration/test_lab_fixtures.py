"""Keeping a call as a file: what is in it, and that nothing is written without being read."""

import json
import stat
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fixtures.mcp_server import SCHEMA, Answer
from fixtures.tool_lab import KEY, RUN, SERVER, Lab, open_lab

from hic_svnt_nexus.harness.tools.contract import ToolDefinition, ToolError, ToolResult
from hic_svnt_nexus.lab import fixtures
from hic_svnt_nexus.lab.fixtures import Call, FixtureError, LastCall, prepare, save
from hic_svnt_nexus.observability.secrets import REMOVED, SecretFilter

DEFINITION = ToolDefinition("web__search", "Searches.", SCHEMA)
AT = datetime(2026, 12, 31, 16, tzinfo=UTC)
OTHER_KEY = "sk-0123456789abcdefghij"
PREVIEW = "/api/lab/fixtures/preview"


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path / "data" / fixtures.FOLDER


def saved_in(folder: Path) -> list[str]:
    return sorted(file.name for file in folder.iterdir()) if folder.exists() else []


def make_call(outcome: ToolResult | ToolError, **arguments: object) -> Call:
    return Call(AT, DEFINITION, arguments or {"query": "donkeys"}, outcome, 0.5)


def clean(text: str) -> tuple[str, int]:
    return SecretFilter([KEY]).clean(text)


def test_the_file_has_all_that_a_replay_needs(folder: Path) -> None:
    result = ToolResult("Found.", structured={"n": 1}, omitted=("image",), timings={"call": 0.25})
    fixture = prepare(make_call(result), "web-search", clean, folder)
    assert not folder.exists()
    save(fixture)
    [file] = folder.iterdir()
    assert (file.name, file.read_text()) == ("web-search-v1.json", fixture.content)
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    record = json.loads(fixture.content)
    stored = ToolDefinition(*(record["tool"][n] for n in ("name", "description", "input_schema")))
    assert stored.fingerprint == record["tool"]["fingerprint"] == DEFINITION.fingerprint
    assert record["arguments"] == {"query": "donkeys"}
    assert record["result"] == {
        "text": "Found.",
        "is_error": False,
        "structured": {"n": 1},
        "omitted": ["image"],
        "truncated": False,
    }
    assert (record["error"], record["seconds"]) == (None, {"call": 0.25, "total": 0.5})
    assert (record["format"], record["id"]) == (1, "web-search-v1")


def test_an_error_is_worth_keeping_too(folder: Path) -> None:
    error = ToolError("invalid_arguments", (("query", "required"),))
    record = json.loads(prepare(make_call(error), "refused", clean, folder).content)
    assert record["result"] is None
    assert record["error"] == {"code": "invalid_arguments", "problems": [["query", "required"]]}


def test_keys_are_removed_and_counted(folder: Path) -> None:
    call = make_call(ToolResult(f"a {KEY} b", structured={"x": [OTHER_KEY]}), query=f"is {KEY}")
    fixture = prepare(call, "x", clean, folder)
    assert KEY not in fixture.content and OTHER_KEY not in fixture.content
    record = json.loads(fixture.content)
    assert record["result"]["text"] == f"a {REMOVED} b"
    assert record["secrets_removed"] == fixture.secrets_removed == 3
    tainted = Call(AT, ToolDefinition("x", OTHER_KEY, SCHEMA), {}, ToolResult(""), 0)
    with pytest.raises(FixtureError, match="secret_in_definition"):
        prepare(tainted, "x", clean, folder)


def test_nothing_in_the_file_is_hidden_from_the_reader(folder: Path) -> None:
    text = "a\u202eb\u200bc\ud800 perché 🫏"
    content = prepare(make_call(ToolResult(text)), "x", clean, folder).content
    assert "a\\u202eb\\u200bc\\ud800 perché 🫏" in content
    assert json.loads(content)["result"]["text"] == text


def test_versions_grow_and_no_file_is_replaced(folder: Path) -> None:
    call = make_call(ToolResult("x"))
    first, same = prepare(call, "x", clean, folder), prepare(call, "x", clean, folder)
    save(first)
    with pytest.raises(FixtureError, match="fixture_changed"):
        save(same)
    (folder / "x-v9.json").write_text("mine")
    (folder / "x-y-v20.json").write_text("other")
    assert prepare(call, "x", clean, folder).path.name == "x-v10.json"
    assert {file.name for file in folder.iterdir()} == {"x-v1.json", "x-v9.json", "x-y-v20.json"}


@pytest.mark.parametrize("name", ["", "../x", "a/b", "A", "a--b", "-a", ".x", "x.json", "a" * 61])
def test_a_name_cannot_lead_elsewhere(name: str, folder: Path) -> None:
    with pytest.raises(FixtureError, match="name_form"):
        prepare(make_call(ToolResult("x")), name, clean, folder)


def test_a_folder_that_cannot_be_used(folder: Path) -> None:
    fixture = prepare(make_call(ToolResult("x")), "x", clean, folder)
    folder.parent.write_text("a file")
    with pytest.raises(FixtureError, match="not_writable"):
        save(fixture)


def test_only_the_last_call_is_kept_without_its_raw_answer() -> None:
    last = LastCall()
    first = last.keep(make_call(ToolResult("one", raw={"a": 1})))
    kept = last.get(first).outcome
    assert isinstance(kept, ToolResult) and kept.raw is None
    assert "donkeys" not in repr(last.get(first))
    last.keep(make_call(ToolResult("two")))
    for unknown in (first, ""):
        with pytest.raises(FixtureError, match="call_not_kept"):
            last.get(unknown)


@pytest.fixture
async def lab(tmp_path: Path) -> AsyncGenerator[Lab]:
    async with open_lab(tmp_path) as lab:
        yield lab


async def call_tool(lab: Lab) -> str:
    body = await lab.discover()
    response = await lab.run(body, {"query": "donkeys"})
    events: list[dict[str, Any]] = [json.loads(line) for line in response.text.splitlines()]
    [kept] = [event for event in events if event["type"] == "call_kept"]
    return kept["call"]


async def test_a_call_is_saved_only_as_it_was_read(lab: Lab, folder: Path) -> None:
    # The server repeats a key that .env had when nobody was looking.
    new_key = "another-key-0123"
    lab.server.result = {"content": [{"type": "text", "text": f"Found {new_key}."}]}
    choice = {"call": await call_tool(lab), "name": "search"}
    (lab.folder / ".env").write_text(f"WEB_KEY={new_key}\n")
    before = len(lab.server.requests)
    shown = await lab.nexus.post(PREVIEW, json=choice)
    assert shown.headers["cache-control"] == "no-store"
    preview = shown.json()
    assert (preview["path"], preview["secrets_removed"]) == ("data/mcp-fixtures/search-v1.json", 1)
    for private in (KEY, new_key, lab.server.url):
        assert private not in preview["content"]
    assert saved_in(folder) == []

    wrong = await lab.nexus.post("/api/lab/fixtures", json=choice | {"checksum": "0"})
    assert (wrong.status_code, wrong.json()["detail"]) == (409, {"code": "fixture_changed"})
    assert saved_in(folder) == []
    confirmed = choice | {"checksum": preview["checksum"]}
    saved = await lab.nexus.post("/api/lab/fixtures", json=confirmed)
    assert (saved.status_code, saved.json()) == (201, {"path": preview["path"]})
    assert (folder / "search-v1.json").read_text() == preview["content"]
    # Twice is another file, which nobody has read.
    again = await lab.nexus.post("/api/lab/fixtures", json=confirmed)
    assert again.status_code == 409
    assert saved_in(folder) == ["search-v1.json"]
    # None of this has contacted the server.
    assert len(lab.server.requests) == before


async def test_refusals(lab: Lab, folder: Path) -> None:
    call = await call_tool(lab)
    unknown = await lab.nexus.post(PREVIEW, json={"call": "x", "name": "a"})
    assert (unknown.status_code, unknown.json()["detail"]["code"]) == (404, "call_not_kept")
    choice = {"call": call, "name": "../a"}
    wrong = await lab.nexus.post(PREVIEW, json=choice)
    assert (wrong.status_code, wrong.json()["detail"]["code"]) == (422, "name_form")
    foreign = {"origin": "https://evil.example"}
    for path in (PREVIEW, "/api/lab/fixtures"):
        body = choice | {"name": "a", "checksum": "x"}
        assert (await lab.nexus.post(path, json=body, headers=foreign)).status_code == 403
    assert saved_in(folder) == []


async def test_calling_saves_nothing_also_if_it_fails(lab: Lab, folder: Path) -> None:
    body = await lab.discover()

    async def refuse(_: str, message: dict[str, Any]) -> Answer | None:
        return Answer(500) if message["method"] == "tools/call" else None

    lab.server.hook = refuse
    response = await lab.nexus.post(RUN, json=body | {"arguments": {"query": "x"}})
    [kept] = [json.loads(line) for line in response.text.splitlines() if "call_kept" in line]
    preview = await lab.nexus.post(PREVIEW, json={"call": kept["call"], "name": "lost"})
    assert json.loads(preview.json()["content"])["error"]["code"] == "outcome_unknown"
    await lab.nexus.post(f"{SERVER}/disable", json={})
    assert saved_in(folder) == []
