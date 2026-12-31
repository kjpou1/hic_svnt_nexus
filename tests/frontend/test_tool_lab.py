"""The experiment with a tool on the Lab page, with a real backend and a server on this computer."""

import json
import re
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from conftest import FRONTEND
from fixtures.mcp_server import Answer, never, tool
from fixtures.satellite import eventually
from fixtures.tool_lab import KEY, SERVER, Lab, open_lab
from playwright.async_api import Browser, Locator, Page, expect

from hic_svnt_nexus.harness.tools.contract import ToolDefinition

pytestmark = pytest.mark.asyncio(loop_scope="session")

FORM: dict[str, Any] = {
    "type": "object",
    "required": ["query"],
    "minProperties": 1,
    "properties": {
        "depth": {"type": "string", "enum": ["basic", "advanced", ""], "default": "basic"},
        "query": {"type": "string", "description": "What to <b>find</b>.", "minLength": 2},
        "images": {"type": "boolean", "default": False},
        "count": {"type": "integer", "minimum": 5, "maximum": 20},
        "score": {"type": "number"},
        "domains": {"type": "array", "items": {"type": "string"}},
        "kinds": {"type": "array", "items": {"type": "string", "enum": ["news", "maps"]}},
        "extra": {"type": "object", "title": "More"},
        "mixed": {"type": ["string", "integer"]},
    },
}


def read(file: Path) -> str:
    return file.read_text()


@dataclass
class ToolPage:
    page: Page
    lab: Lab

    @property
    def execute(self) -> Locator:
        return self.page.locator("#lab-start")

    @property
    def editor(self) -> Locator:
        return self.page.get_by_label("Exactly what is sent")

    @property
    def mode(self) -> Locator:
        return self.page.locator("#lab-arguments-mode")

    @property
    def result(self) -> Locator:
        return self.page.locator("#lab-status")

    @property
    def explanation(self) -> Locator:
        return self.page.locator("#lab-explanation")

    @property
    def calls(self) -> list[dict[str, Any]]:
        messages = self.lab.server.messages
        return [m["params"]["arguments"] for m in messages if m["method"] == "tools/call"]

    async def discover(self, *tools: dict[str, Any]) -> None:
        if tools:
            self.lab.server.tools = list(tools)
        await self.page.get_by_role("button", name="Test and discover").click()
        await expect(self.page.locator("#lab-server-state")).to_contain_text(
            re.compile("tools? found at")
        )
        await expect(self.execute).to_be_enabled()

    async def fill(self, name: str, value: str) -> None:
        await self.page.get_by_label(re.compile(rf"^{name}\b")).fill(value)

    async def shows(self, arguments: dict[str, Any]) -> None:
        async def same() -> bool:
            return json.loads(await self.editor.input_value() or "null") == arguments

        for _ in range(50):
            if await same():
                return
            await self.page.wait_for_timeout(50)
        assert json.loads(await self.editor.input_value()) == arguments


@pytest_asyncio.fixture(loop_scope="session")
async def view(browser: Browser, tmp_path: Path) -> AsyncGenerator[ToolPage]:
    async with open_lab(tmp_path, f'[backend]\nfrontend_dir = "{FRONTEND}"\n') as lab:
        context = await browser.new_context(viewport={"width": 1280, "height": 900})
        page = await context.new_page()
        page.set_default_timeout(5000)
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto(f"{lab.url}/#lab")
        await page.locator("#lab-experiments label").filter(has_text="MCP tool").click()
        await expect(page.get_by_label("Server", exact=True)).to_have_value("web")
        yield ToolPage(page, lab)
        assert KEY not in await page.content()
        await context.close()
        assert not errors


async def test_choose_fill_execute_and_inspect(view: ToolPage) -> None:
    await expect(view.page.locator("#lab-availability")).to_contain_text("Press Test and discover")
    await expect(view.execute).to_be_disabled()
    assert view.lab.server.requests == []
    await view.discover()
    host = view.lab.server.url.removeprefix("http://").removesuffix("/mcp")
    await expect(view.execute).to_have_text(f"Execute tool on {host}")
    await expect(view.page.locator("#lab-destination")).to_contain_text("That is this computer.")
    await expect(view.page.locator("#lab-destination")).to_contain_text("may cost something")

    # The browser asks for what is required, and Enter never makes a call.
    await view.execute.click()
    await view.fill("query", "donkeys")
    await view.page.get_by_label(re.compile("^query")).press("Enter")
    await view.page.get_by_text("Optional arguments (1)").click()
    await view.fill("count", "3")
    await view.page.get_by_label(re.compile("^count")).press("Enter")
    await view.shows({"query": "donkeys", "count": 3})
    assert view.calls == []

    foreign = "<img src=x onerror=alert(1)> \u202e See https://a.example/x, (https://b.example/y)."
    view.lab.server.result = {
        "content": [
            {"type": "text", "text": foreign},
            {"type": "image", "data": "", "mimeType": "x/y"},
        ],
        "structuredContent": {"url": "https://a.example/x", "found": 2},
    }
    await view.execute.click()
    await expect(view.result).to_have_text("Passed")
    assert view.calls == [{"query": "donkeys", "count": 3}]
    text = view.page.locator("#lab-answer-text")
    await expect(text).to_contain_text("<img src=x onerror=alert(1)> ⟨U+202E⟩ See")
    await expect(view.page.locator("#lab-answer img")).to_have_count(0)
    await expect(view.page.locator("#lab-answer-note")).to_contain_text("image")
    await expect(view.page.locator("#lab-answer-data")).to_contain_text('"found": 2')
    links = view.page.locator("#lab-addresses a")
    await expect(links).to_have_count(2)
    assert [await link.get_attribute("href") for link in await links.all()] == [
        "https://a.example/x",
        "https://b.example/y",
    ]
    assert await links.first.get_attribute("rel") == "noopener noreferrer"
    measured = view.page.locator("#lab-measurements")
    for name in ("Connecting", "Comparing the tool", "Call", "Total", "Size of the answer"):
        await expect(measured).to_contain_text(name)

    async with view.page.expect_download() as download:
        await view.page.get_by_role("button", name="Save result").click()
    saved = read(await (await download.value).path())
    assert '"tool_answered"' in saved and '"outcome": "passed"' in saved.replace('":"', '": "')
    # A saved result can be tried again without the service.
    events = {event["type"]: event for event in map(json.loads, saved.splitlines())}
    assert events["tool_asked"]["arguments"] == {"query": "donkeys", "count": 3}
    known = events["tool_asked"]["tool"]
    asked = events["experiment_started"]["settings"]
    name = f"{asked['server']}__{known['name']}"
    again = ToolDefinition(name, known["description"], known["input_schema"])
    assert again.fingerprint == asked["fingerprint"]
    assert foreign in events["tool_answered"]["text"]
    assert events["tool_answered"]["structured"] == {"url": "https://a.example/x", "found": 2}
    assert "call_kept" not in events


async def test_each_kind_of_argument_has_its_control(view: ToolPage) -> None:
    await view.discover(tool(inputSchema=FORM))
    page = view.page
    await view.shows({})
    fields = page.locator("#lab-controls")
    # The others are folded away, because most calls need none.
    await expect(page.get_by_label("depth")).to_be_hidden()
    await fields.get_by_text("Optional arguments (8)").click()
    # Required ones first. Foreign text is text, and a default is only a hint.
    await expect(fields.locator("label").first).to_have_text("query (required)")
    await expect(fields).to_contain_text("What to <b>find</b>.")
    await expect(fields).to_contain_text("not shown here: minLength")
    await expect(fields).to_contain_text('Default of the server: "basic".')
    await expect(page.locator("#lab-arguments-note")).to_contain_text("minProperties")

    everything: dict[str, Any] = {
        "query": "one\ntwo",
        "depth": "",
        "images": False,
        "count": 7,
        "score": 0.25,
        "domains": ["a.example", "b.example"],
        "kinds": ["maps"],
        "extra": {"deep": [1, None]},
        "mixed": 4,
    }
    await view.fill("query", "one\ntwo")
    await page.get_by_label("depth").select_option("(empty)")
    await page.get_by_label("images").select_option("No")
    await view.fill("count", "7")
    await view.fill("score", "0.25")
    await view.fill("domains", "a.example\nb.example\n")
    await page.get_by_role("checkbox", name="maps").check()
    await view.fill("extra", '{"deep": [1,')
    await view.fill("mixed", "4")
    # What is not finished cannot be sent, and is not hidden either.
    await expect(view.editor).to_have_value("")
    await fields.locator("summary").click()
    await expect(page.get_by_label("mixed")).to_be_hidden()
    await view.execute.click()
    await expect(page.get_by_label("mixed")).to_be_visible()
    assert view.calls == []
    await view.fill("extra", '{"deep": [1, null]}')
    await view.shows(everything)
    # There and back, without a loss.
    await view.mode.click()
    await expect(fields).to_be_hidden()
    await view.mode.click()
    await expect(fields).to_be_visible()
    await view.shows(everything)
    await view.execute.click()
    await expect(view.result).to_have_text("Passed")
    assert view.calls == [everything]
    # What was unset is not sent any more.
    await page.get_by_label("images").select_option("Server default")
    await page.get_by_role("checkbox", name="maps").uncheck()
    await view.fill("count", "")
    await view.shows({k: v for k, v in everything.items() if k not in ("images", "kinds", "count")})


async def test_one_type_or_null_is_shown_as_this_type(view: ToolPage) -> None:
    def nullable(**schema: Any) -> dict[str, Any]:
        return {"anyOf": [schema, {"type": "null"}], "default": None, "description": "Foreign."}

    texts = {"type": "string"}
    properties: dict[str, Any] = {
        "query": texts,
        "count": nullable(type="integer", minimum=2, maximum=9),
        "depth": nullable(type="string", enum=["basic", "advanced"]),
        "images": nullable(type="boolean"),
        "domains": nullable(type="array", items=texts),
        "country": {"oneOf": [{"type": "null"}, texts]},
        "topic": {"type": ["string", "null"], "enum": ["news", None]},
        # These say more than one control can show.
        "either": {"anyOf": [texts, {"type": "integer"}]},
        "both": {"anyOf": [texts, {"type": "null"}], "enum": ["a", None]},
        "files": nullable(type="array", items={"type": "object"}),
    }
    await view.discover(
        tool(inputSchema={"type": "object", "required": ["query"], "properties": properties})
    )
    page = view.page
    await page.get_by_text("Optional arguments (9)").click()
    assert await page.locator("#lab-controls [placeholder=JSON]").count() == 3
    await expect(page.locator("#lab-controls")).not_to_contain_text("null")
    await view.fill("query", "x")
    await view.fill("count", "3")
    await expect(page.get_by_label("count", exact=True)).to_have_attribute("max", "9")
    for name in ("depth", "images", "topic"):
        await expect(page.get_by_label(name)).to_have_value("")
        await expect(page.get_by_label(name).locator("option").first).to_have_text("Server default")
    await page.get_by_label("depth").select_option("advanced")
    await page.get_by_label("images").select_option("Yes")
    await page.get_by_label("topic").select_option("news")
    await view.fill("domains", "a.example")
    await view.fill("country", "japan")
    arguments = {"query": "x", "count": 3, "depth": "advanced", "images": True, "topic": "news"}
    arguments |= {"domains": ["a.example"], "country": "japan"}
    await view.shows(arguments)
    await expect(page.get_by_text("Optional arguments (9, 6 set)")).to_be_visible()
    await view.execute.click()
    await expect(view.result).to_have_text("Passed")
    assert view.calls == [arguments]
    # An explicit null is something else than nothing, and is not lost.
    await view.mode.click()
    await view.editor.fill('{"query": "x", "count": null}')
    await view.mode.click()
    await expect(page.locator("#lab-arguments-note")).to_contain_text("cannot show these")
    await expect(view.editor).to_have_value('{"query": "x", "count": null}')


async def test_the_json_editor_loses_nothing(view: ToolPage) -> None:
    await view.discover()
    await view.mode.click()
    note = view.page.locator("#lab-arguments-note")
    for text in ('{"query": ""}', '{"query": "x", "other": 1}', '{"count": 12345678901234567890}'):
        await view.editor.fill(text)
        await view.mode.click()
        await expect(note).to_contain_text("cannot show these arguments completely")
        await expect(view.editor).to_have_value(text)
        await expect(view.editor).to_be_editable()
    await view.editor.fill('["no object"]')
    await view.execute.click()
    assert view.calls == []
    # JavaScript cannot count so far, so the text itself has to arrive.
    await view.editor.fill('{"query": "x", "count": 5, "other": 12345678901234567890}')
    await view.execute.click()
    await expect(view.result).to_have_text("Passed")
    assert view.calls == [{"query": "x", "count": 5, "other": 12345678901234567890}]


async def test_a_schema_without_a_form_has_the_editor(view: ToolPage) -> None:
    whole = {
        "type": "object",
        "properties": {"a": {"type": "string"}},
        "anyOf": [{"required": ["a"]}],
    }
    await view.discover(
        tool("whole", inputSchema=whole), tool("silent", inputSchema={"type": "object"})
    )
    note = view.page.locator("#lab-arguments-note")
    await expect(note).to_contain_text("anyOf")
    await expect(view.mode).to_be_hidden()
    await view.editor.fill('{"a": "x"}')
    await view.page.get_by_label("Tool", exact=True).select_option("silent")
    await expect(note).to_contain_text("does not say which arguments")
    await expect(view.editor).to_have_value("{}")
    # Each tool keeps its own arguments.
    await view.page.get_by_label("Tool", exact=True).select_option("whole")
    await expect(view.editor).to_have_value('{"a": "x"}')
    await view.execute.click()
    await expect(view.result).to_have_text("Passed")
    assert view.calls == [{"a": "x"}]


async def test_refusals_and_failures_are_explained(view: ToolPage) -> None:
    await view.discover()
    await view.mode.click()
    await view.editor.fill('{"count": 9, "query": 1}')
    await view.execute.click()
    await expect(view.explanation).to_contain_text("Nothing was sent.")
    refused = view.page.locator("#lab-refused")
    await expect(refused).to_contain_text("count: is too large")
    await expect(refused).to_contain_text("query: has the wrong type")
    assert view.calls == []

    await view.editor.fill('{"query": "x"}')
    view.lab.server.result = {"content": [{"type": "text", "text": "No."}], "isError": True}
    await view.execute.click()
    await expect(view.result).to_have_text("Failed")
    await expect(view.page.locator("#lab-answer-text")).to_have_text("No.")
    await expect(view.page.locator("#lab-answer-no-data")).to_be_visible()
    await expect(view.page.locator("#lab-addresses-note")).to_have_text("No address was found.")

    async def refuse(_: str, message: dict[str, Any]) -> Answer | None:
        return Answer(401) if message["method"] == "tools/call" else None

    view.lab.server.hook = refuse
    await view.execute.click()
    await expect(view.explanation).to_contain_text("refused the access")
    await expect(view.page.locator("#lab-answer")).to_be_hidden()

    view.lab.server.hook = None
    view.lab.server.tools = [tool(description="Something else.")]
    before = len(view.calls)
    await view.execute.click()
    await expect(view.explanation).to_contain_text("has changed this tool")
    assert len(view.calls) == before


async def test_stop_ends_the_call(view: ToolPage) -> None:
    async def wait(path: str, message: dict[str, Any]) -> Answer | None:
        return await never(path, message) if message["method"] == "tools/call" else None

    await view.discover()
    await view.fill("query", "x")
    view.lab.server.hook = wait
    await view.execute.click()
    await eventually(lambda: len(view.calls) == 1)
    await expect(view.editor).to_be_disabled()
    await view.page.locator("#lab-stop").click()
    await expect(view.result).to_have_text("Stopped")
    await expect(view.explanation).to_contain_text("and counted it")
    await eventually(lambda: view.lab.server.abandoned == 1)
    assert len(view.calls) == 1


async def test_a_disabled_server_cannot_be_used(view: ToolPage) -> None:
    await view.discover()
    await view.fill("query", "x")
    await view.lab.nexus.post(f"{SERVER}/disable", json={})
    await expect(view.page.locator("#lab-availability")).to_contain_text("the server is disabled")
    await expect(view.execute).to_be_disabled()
    # A hidden and unfinished tool does not keep anybody from another experiment.
    await view.page.locator("#lab-experiments label").filter(has_text="Synthesis").click()
    await expect(view.page.locator("#lab-tool-options")).to_be_hidden()
    await expect(view.execute).to_have_text("Start")


async def test_a_call_is_kept_only_after_reading_the_file(
    view: ToolPage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "data/mcp-fixtures"
    await view.discover()
    await view.fill("query", "donkeys")
    view.lab.server.result = {"content": [{"type": "text", "text": "<b>Found</b> \u202ethem"}]}
    page = view.page
    await expect(page.locator("#lab-fixture")).to_be_hidden()
    await view.execute.click()
    await expect(view.result).to_have_text("Passed")
    await page.get_by_text("Keep this call as a file").click()
    name = page.get_by_label("Name", exact=True).and_(page.locator("#lab-fixture-name"))
    await expect(name).to_have_value("search")
    show = page.get_by_role("button", name="Show the file")
    save = page.get_by_role("button", name="I have read it. Save this file")
    note = page.locator("#lab-fixture-result")
    await expect(save).to_be_hidden()
    await name.fill("No Name")
    await show.click()
    await expect(note).to_contain_text("Use small letters")
    await name.fill("donkeys")
    # Enter makes no real call, and saves nothing.
    await name.press("Enter")
    await show.click()
    content = page.locator("#lab-fixture-content")
    await expect(content).to_contain_text("<b>Found</b> \\u202ethem")
    read_text = await content.text_content()
    # Another name is another file, which nobody has read.
    await name.fill("donkey")
    await expect(save).to_be_hidden()
    await name.fill("donkeys")
    await show.click()
    await save.click()
    await expect(note).to_have_text("Saved as data/mcp-fixtures/donkeys-v1.json.")
    assert read(folder / "donkeys-v1.json") == read_text
    assert len(view.calls) == 1

    # Nexus forgets, and the page says so.
    view.lab.server.result = {"content": [{"type": "text", "text": "Second."}]}
    await view.execute.click()
    await expect(page.locator("#lab-answer-text")).to_have_text("Second.")
    await expect(note).to_have_text("")
    await view.lab.run(await view.lab.discover(), {"query": "x"})
    await show.click()
    await expect(note).to_contain_text("keeps only the last call")
