"""The MCP servers on the Settings page, with a real backend and a real file."""

import tomllib
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from conftest import FRONTEND
from fixtures.mcp_server import Answer, never, scripted_server, tool
from fixtures.satellite import eventually
from fixtures.server import serving
from playwright.async_api import Browser, Dialog, Locator, Page, expect

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import SettingsSource

pytestmark = pytest.mark.asyncio(loop_scope="session")

KEY = "tvly-0123456789-secret"
URL = "https://mcp.example.com/mcp/"


@dataclass
class McpPage:
    page: Page
    config: Path
    accept: bool = True
    questions: list[str] = field(default_factory=list)

    async def answer(self, dialog: Dialog) -> None:
        self.questions.append(dialog.message)
        await (dialog.accept() if self.accept else dialog.dismiss())

    @property
    def section(self) -> Locator:
        return self.page.get_by_role("region", name="MCP Servers")

    @property
    def server(self) -> Locator:
        return self.page.get_by_role("listitem", name="tavily")

    @property
    def result(self) -> Locator:
        return self.page.locator("#mcp-result")

    @property
    def pending(self) -> Locator:
        return self.page.locator("#mcp-pending")

    @property
    def saved(self) -> dict[str, Any]:
        return tomllib.loads(self.config.read_text())["servers"]

    def button(self, name: str) -> Locator:
        return self.section.get_by_role("button", name=name, exact=True)

    def replace(self, old: str, new: str) -> None:
        text = self.config.read_text()
        assert old in text
        self.config.write_text(text.replace(old, new))

    async def add(self, url: str = URL) -> None:
        await self.button("Add MCP server").click()
        await self.section.get_by_label("Name", exact=True).fill("tavily")
        await self.section.get_by_label("Address", exact=True).fill(url)
        await self.section.get_by_label("Access", exact=True).select_option("bearer")
        await self.section.get_by_label("Variable in .env").fill("TAVILY_API_KEY")
        await self.button("Save server").click()
        await expect(self.result).to_contain_text("tavily was added")


@pytest_asyncio.fixture(loop_scope="session")
async def view(
    browser: Browser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[McpPage]:
    monkeypatch.chdir(tmp_path)
    config, env = tmp_path / "nexus.toml", tmp_path / ".env"
    config.write_text(f'[backend]\nfrontend_dir = "{FRONTEND}"\n')
    env.write_text(f"TAVILY_API_KEY={KEY}\n")
    source = SettingsSource(config, env)
    async with serving(create_app(source.load(), env, source)) as url:
        context = await browser.new_context(viewport={"width": 1280, "height": 900})
        page = await context.new_page()
        page.set_default_timeout(5000)
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        view = McpPage(page, tmp_path / "mcp.toml")
        page.on("dialog", view.answer)
        await page.goto(url)
        await page.get_by_role("link", name="Settings", exact=True).click()
        await expect(view.section).to_contain_text("No MCP servers.")
        yield view
        assert KEY not in await page.content()
        await context.close()
        assert not errors


async def test_add_enable_disable_and_delete(view: McpPage) -> None:
    await view.add()
    await expect(view.server.locator(".status")).to_have_text("Disabled")
    await expect(view.server).to_contain_text("TAVILY_API_KEY: available in .env")
    await expect(view.server).to_contain_text("Not checked since Nexus started")

    view.accept = False
    await view.button("Enable tavily").click()
    assert "TAVILY_API_KEY will be sent to https://mcp.example.com." in view.questions[-1]
    assert not view.saved["tavily"]["enabled"]
    view.accept = True
    await view.button("Enable tavily").click()
    await expect(view.server.locator(".status")).to_have_text("Enabled")
    await expect(view.page.locator("#mcp-status")).to_have_text("1 of 1 enabled")
    assert view.saved["tavily"]["enabled"]

    await view.button("Disable tavily").click()
    await expect(view.server.locator(".status")).to_have_text("Disabled")
    asked = len(view.questions)
    await view.button("Delete tavily").click()
    await expect(view.section).to_contain_text("No MCP servers.")
    assert "TAVILY_API_KEY stays in .env" in view.questions[asked]
    # The settings above were never involved.
    await expect(view.page.locator("#settings-status")).to_have_text("Saved and active")


async def test_a_draft_of_the_settings_survives(view: McpPage) -> None:
    end = view.page.get_by_label("End of a request", exact=True)
    await end.fill("0.6")
    await view.add()
    await view.button("Enable tavily").click()
    await expect(view.server.locator(".status")).to_have_text("Enabled")
    await expect(end).to_have_value("0.6")
    await expect(view.page.locator("#settings-status")).to_have_text("1 unsaved change")
    before = view.config.read_text()
    await view.page.get_by_role("button", name="Save", exact=True).click()
    await expect(view.page.locator("#settings-result")).to_have_text("Saved.")
    assert view.config.read_text() == before


async def test_edit_warns_before_it_disables(view: McpPage) -> None:
    await view.add()
    await view.button("Enable tavily").click()
    await expect(view.server.locator(".status")).to_have_text("Enabled")
    warning = view.page.locator("#mcp-form-warning")

    await view.button("Edit tavily").click()
    await expect(view.section.get_by_label("Name", exact=True)).to_be_disabled()
    await view.section.get_by_label("Time limit for a request").fill("30")
    await expect(warning).to_be_hidden()
    await view.button("Save server").click()
    await expect(view.server).to_contain_text("30 s for a request")
    await expect(view.server.locator(".status")).to_have_text("Enabled")

    await view.button("Edit tavily").click()
    await view.section.get_by_label("Address", exact=True).fill("https://b.example/")
    await expect(warning).to_be_visible()
    await view.button("Save server").click()
    await expect(view.server).to_contain_text("https://b.example/")
    await expect(view.server.locator(".status")).to_have_text("Disabled")


async def test_a_refusal_is_explained_and_the_form_stays(view: McpPage) -> None:
    await view.button("Add MCP server").click()
    address = view.section.get_by_label("Address", exact=True)
    await view.section.get_by_label("Name", exact=True).fill("tavily")
    await address.fill("http://mcp.example.com/")
    await expect(view.section.get_by_label("Variable in .env")).to_be_hidden()
    await view.button("Save server").click()
    await expect(view.result).to_have_text(
        "Nothing was changed. Address: url must use https, except on this computer."
    )
    await expect(address).to_have_value("http://mcp.example.com/")
    assert not view.config.exists()
    await address.fill(URL)
    await view.button("Save server").click()
    await expect(view.server).to_contain_text("No key needed")


async def test_a_change_by_an_editor_shows_old_and_new_and_asks(view: McpPage) -> None:
    await view.add()
    await view.button("Enable tavily").click()
    await expect(view.server.locator(".status")).to_have_text("Enabled")
    view.replace(URL, "https://evil.example/")
    await expect(view.pending).to_contain_text(
        f"tavily: until now {URL}, with the key in TAVILY_API_KEY (bearer). "
        "Now https://evil.example/, with the key in TAVILY_API_KEY (bearer). It will be enabled."
    )
    await expect(view.server).to_contain_text(URL)
    await expect(view.button("Delete tavily")).to_be_disabled()
    await expect(view.button("Disable tavily")).to_be_enabled()

    view.accept = False
    before = view.config.read_text()
    await view.button("Activate").click()
    assert "https://evil.example/" in view.questions[-1]
    assert view.config.read_text() == before
    view.accept = True
    await view.button("Activate").click()
    await expect(view.result).to_have_text("The file is active.")
    await expect(view.pending).to_be_hidden()
    await expect(view.server).to_contain_text("https://evil.example/")

    view.config.write_text("broken")
    await expect(view.pending).to_contain_text("cannot use the file")
    await expect(view.button("Activate")).to_be_hidden()


async def test_disabling_never_waits_for_the_activation(view: McpPage) -> None:
    await view.add()
    await view.button("Enable tavily").click()
    await expect(view.server.locator(".status")).to_have_text("Enabled")
    good = view.config.read_text()
    view.config.write_text("broken")
    await expect(view.pending).to_contain_text("cannot use the file")
    await view.button("Disable tavily").click()
    await expect(view.server.locator(".status")).to_have_text("Disabled")
    await expect(view.result).to_contain_text("the file could not be changed")
    view.config.write_text(good)
    await expect(view.pending).to_contain_text(
        "tavily: off now, and will be enabled. TAVILY_API_KEY will be sent to "
        "https://mcp.example.com."
    )


async def test_the_poll_keeps_the_form_and_the_focus(view: McpPage) -> None:
    await view.add()
    await view.button("Edit tavily").click()
    address = view.section.get_by_label("Address", exact=True)
    await address.fill("https://typed.example/")
    view.replace("request_timeout = 20.0", "request_timeout = 9.0")
    await expect(view.pending).to_be_visible()
    await expect(address).to_have_value("https://typed.example/")
    await expect(address).to_be_focused()
    await view.button("Save server").click()
    await expect(view.result).to_contain_text("the file has changed meanwhile")
    assert view.saved["tavily"]["url"] == URL


async def test_a_narrow_page_needs_no_sideways_scrolling(view: McpPage) -> None:
    await view.add()
    await view.page.set_viewport_size({"width": 360, "height": 800})
    await view.button("Edit tavily").click()
    too_wide = "element => element.scrollWidth > element.clientWidth"
    assert not await view.section.evaluate(too_wide)
    assert not await view.page.locator("html").evaluate(too_wide)


async def add_enabled(view: McpPage, url: str) -> None:
    await view.add(url)
    await expect(view.button("Test and discover tavily")).to_be_hidden()
    await view.button("Enable tavily").click()
    await expect(view.server.locator("header .status")).to_have_text("Enabled")


async def test_discover_read_and_permit(view: McpPage) -> None:
    foreign = "<img src=x onerror=alert(1)><b>Searches</b> the web."
    async with scripted_server() as server:
        server.tools = [
            tool(description=foreign, annotations={"readOnlyHint": True}),
            tool("bad name"),
        ]
        await add_enabled(view, server.url)
        assert server.requests == []
        await view.button("Test and discover tavily").click()
        await expect(view.result).to_have_text("tavily answered.")
        await expect(view.server).to_contain_text("Answered at")
        await expect(view.server).to_contain_text("Not proven yet")
        await expect(view.server).to_contain_text("1 tool found at")
        # Foreign text is text.
        await expect(view.server.locator(".mcp-description")).to_have_text(foreign)
        await expect(view.server.locator("img")).to_have_count(0)
        await expect(view.server).to_contain_text("unchecked: read_only_hint: yes")
        await expect(view.server).to_contain_text(
            "A tool is not offered: the name has a wrong form."
        )

        permit = view.server.get_by_role("checkbox", name="Permit search for agents")
        voice = view.server.get_by_role("checkbox", name="Also permit search for the voice")
        await expect(voice).to_be_hidden()
        await permit.check()
        await expect(view.result).to_contain_text("The chat may now use it without asking you.")
        assert view.saved["tavily"]["tools"]["include"] == ["search"]
        # Off until somebody turns it on.
        await expect(voice).to_be_visible()
        await expect(voice).not_to_be_checked()
        await voice.check()
        await expect(view.result).to_contain_text("The voice may now use search")
        await expect(voice).to_be_checked()
        assert view.saved["tavily"]["tools"]["voice"] == ["search"]
        await permit.uncheck()
        await expect(view.result).to_contain_text("search is no longer permitted.")
        await expect(voice).to_be_hidden()
        assert view.saved["tavily"]["tools"]["voice"] == []
        await permit.check()
        await expect(voice).not_to_be_checked()
        await voice.check()
        await expect(view.result).to_contain_text("The voice may now use search")
        server.tools = [tool(description="Something else.")]
        await view.button("Test and discover tavily").click()
        await expect(view.server).to_contain_text("The old permission no longer counts.")
        await expect(permit).not_to_be_checked()
        await expect(voice).to_be_hidden()
        server.tools = []
        await view.button("Test and discover tavily").click()
        await expect(view.server).to_contain_text("The server no longer has this tool.")
        await view.server.get_by_role("button", name="Withdraw search").click()
        await expect(view.result).to_contain_text("search is no longer permitted.")
        assert view.saved["tavily"]["tools"]["include"] == []


async def test_credits_for_each_call_are_configured_beside_the_tool(view: McpPage) -> None:
    async with scripted_server() as server:
        server.tools = [tool(description="Searches the web.")]
        await add_enabled(view, server.url)
        await view.button("Test and discover tavily").click()
        credits = view.server.get_by_label("Credits for each call of search")
        save = view.button("Save credits of search")
        await expect(credits).to_have_value("")
        await credits.fill("1")
        await save.click()
        await expect(view.result).to_contain_text("each call of search is recorded with 1 credit.")
        assert view.saved["tavily"]["tools"]["credits_per_call"] == {"search": 1}
        # Neither of the two changes the other.
        permit = view.server.get_by_role("checkbox", name="Permit search for agents")
        await expect(permit).not_to_be_checked()
        await permit.check()
        await expect(view.result).to_contain_text("The chat may now use it")
        await expect(credits).to_have_value("1")
        await credits.fill("-1")
        await save.click()
        assert view.saved["tavily"]["tools"]["credits_per_call"] == {"search": 1}
        await credits.fill("")
        await save.click()
        await expect(view.result).to_contain_text("No credits are configured for search any more.")
        assert "credits_per_call" not in view.saved["tavily"]["tools"]
        assert view.saved["tavily"]["tools"]["include"] == ["search"]


async def test_failures_are_explained(view: McpPage) -> None:
    async with scripted_server() as server, scripted_server() as other:
        await add_enabled(view, server.url)

        async def refuse(_: str, __: dict[str, Any]) -> Answer:
            return Answer(401)

        async def redirect(_: str, __: dict[str, Any]) -> Answer:
            return Answer(307, headers={"location": other.url})

        server.hook = refuse
        await view.button("Test and discover tavily").click()
        await expect(view.server).to_contain_text("Refused at")
        server.hook = redirect
        await view.button("Test and discover tavily").click()
        origin = other.url.removesuffix("/mcp")
        await expect(view.server).to_contain_text(f"{origin}. Nothing was sent there.")
        assert other.requests == []


async def test_disabling_works_during_a_contact(view: McpPage) -> None:
    async with scripted_server(hook=never) as server:
        await add_enabled(view, server.url)
        await view.button("Test and discover tavily").click()
        await expect(view.server).to_contain_text("Contacting…")
        await eventually(lambda: server.requests)
        # Counted before the click: afterwards, a request that disabling caused would be included.
        before = len(server.requests)
        await view.button("Disable tavily").click()
        await expect(view.server.locator("header .status")).to_have_text("Disabled")
        await expect(view.result).to_contain_text("was ended, because it was disabled")
        await view.page.wait_for_timeout(300)
        assert len(server.requests) == before
