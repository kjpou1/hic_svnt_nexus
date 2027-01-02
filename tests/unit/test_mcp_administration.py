"""The MCP servers: what is accepted, confirmed, written, and never told."""

import logging
import os
import stat
import tomllib
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from hic_svnt_nexus.core.config import ConfigurationError, SettingsSource, parse_mcp_config
from hic_svnt_nexus.core.config_files import SettingsConflictError, SettingsRefusedError
from hic_svnt_nexus.core.mcp_administration import (
    Association,
    McpAdministration,
    McpState,
    NotActivatedError,
    NotConfirmedError,
    Permission,
    ServerEntry,
    ServerState,
    UnknownServerError,
)
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.tools.contract import CreditedTool, ToolDefinition
from hic_svnt_nexus.integrations.mcp.servers import DiscoveredTool, Discovery

KEY = "tvly-0123456789-secret"
URL = "https://mcp.example.com/mcp/"
ORIGIN = "https://mcp.example.com"
ENTRY = ServerEntry(URL, "bearer", "TAVILY_API_KEY", 5.0, 20.0)
NEXUS = """\
[inference.profiles.cloud]
provider = "cloud"
adapter = "openai_compatible"
base_url = "https://example.com/v1"
model = "m"
api_key_env = "CLOUD_KEY"
"""
BY_HAND = """\
# Mine.
[servers.tavily]
enabled = true  # on
url = "https://mcp.example.com/mcp/"

[servers.tavily.auth]
type = "bearer"
api_key_env = "TAVILY_API_KEY"

[servers.tavily.tools]
include = ["search"]

# About the other one.
[servers.other]
url = "http://127.0.0.1:9000/mcp"
"""


class Files:
    def __init__(self, folder: Path) -> None:
        self.nexus = folder / "config" / "nexus.toml"
        self.nexus.parent.mkdir()
        self.nexus.write_text(NEXUS)
        self.mcp = self.nexus.with_name("mcp.toml")
        self.backup = self.nexus.with_name("mcp.toml.bak")
        self.env = folder / ".env"
        self.env.write_text(f"TAVILY_API_KEY={KEY}\n")

    def start(self) -> McpAdministration:
        source = SettingsSource(self.nexus, self.env)
        return McpAdministration(source, NexusRuntime(source.load(), self.env))

    def replace(self, old: str, new: str) -> None:
        text = self.mcp.read_text()
        assert old in text
        self.mcp.write_text(text.replace(old, new))

    def server(self, name: str = "tavily") -> dict[str, object]:
        return tomllib.loads(self.mcp.read_text())["servers"][name]


@pytest.fixture
def files(tmp_path: Path) -> Files:
    return Files(tmp_path)


async def start_enabled(files: Files, permit: bool = True) -> McpAdministration:
    """Start with one server that a person has added, enabled, and given permissions."""
    first = files.start()
    state = await first.add(None, "tavily", ENTRY)
    await first.enable(state.file, "tavily", ORIGIN, "TAVILY_API_KEY")
    if permit:
        # No page gives permissions yet. They are no part of the association.
        with files.mcp.open("a") as file:
            file.write('\n[servers.tavily.tools]\ninclude = ["search"]\n')
    administration = files.start()
    [server] = (await administration.state()).servers
    assert server.enabled and server.confirmed and permitted(server) == ["search"] * permit
    return administration


def permitted(server: ServerState) -> list[str]:
    return [permission.tool for permission in server.permissions]


def confirm_all(state: McpState) -> dict[str, Association]:
    return {entry.name: entry.association for entry in state.unconfirmed}


async def test_a_permission_from_before_it_had_an_effect_needs_a_new_one(
    files: Files, caplog: pytest.LogCaptureFixture
) -> None:
    administration = await start_enabled(files, permit=False)
    association = administration._active.config.servers["tavily"].association
    assert association is not None
    tools = [
        DiscoveredTool(name, ToolDefinition(f"tavily__{name}", "Searches.", {}), {})
        for name in ("old", "older", "new")
    ]
    marks = {tool.name: tool.definition.fingerprint for tool in tools}
    with files.mcp.open("a") as file:
        # As the page has written it before.
        file.write('\n[servers.tavily.tools]\ninclude = ["old", "older"]\n')
        file.write("[servers.tavily.tools.fingerprints]\n")
        file.writelines(f'{name} = "{marks[name]}"\n' for name in ("old", "older"))
    administration = files.start()
    assert "2 permissions of tools do not count until confirmed" in caplog.text
    discovery = Discovery(datetime.now(UTC), "x", tuple(tools), ())
    administration.servers._discoveries["tavily"] = (association, discovery)
    state = await administration.state()
    # Nothing else is in the way: the file is the one in use, and the server is confirmed.
    assert state.condition == "current"
    assert {entry.state for entry in state.servers[0].permissions} == {"unconfirmed"}
    assert not administration.has_tools() and await administration.offer() == []
    # Permitting another tool does not confirm the old ones by the way.
    state = await administration.permit(state.file, "tavily", "new", marks["new"])
    assert dict(administration.permitted("tavily")) == {"new": marks["new"]}
    state = await administration.permit(state.file, "tavily", "old", marks["old"])
    expected = {name: marks[name] for name in ("old", "new")}
    assert dict(administration.permitted("tavily")) == expected
    assert dict(files.start().permitted("tavily")) == expected
    # Withdrawing leaves nothing that could count again.
    await administration.permit(state.file, "tavily", "old", None)
    assert files.server()["tools"] == {
        "include": ["older", "new"],
        "active": ["new"],
        "voice": [],
        "fingerprints": {name: marks[name] for name in ("older", "new")},
    }


async def start_discovered(files: Files, *definitions: tuple[str, str]) -> McpAdministration:
    """Start with a server whose tools, each with a name and a description, are known."""
    administration = await start_enabled(files, permit=False)
    describe(administration, *definitions)
    return administration


def describe(administration: McpAdministration, *definitions: tuple[str, str]) -> dict[str, str]:
    """Replace what the server has said, and return the fingerprints."""
    association = administration._active.config.servers["tavily"].association
    assert association is not None
    tools = tuple(
        DiscoveredTool(name, ToolDefinition(f"tavily__{name}", text, {}), {})
        for name, text in definitions
    )
    discovery = Discovery(datetime.now(UTC), "x", tools, ())
    administration.servers._discoveries["tavily"] = (association, discovery)
    return {tool.name: tool.definition.fingerprint for tool in tools}


SEARCH = ("search", "Searches the web.")


async def test_the_voice_needs_an_approval_of_its_own(files: Files) -> None:
    administration = await start_discovered(files)
    marks = describe(administration, SEARCH, ("web_search", "Searches the web too."))

    def spoken() -> list[str]:
        return list(administration.permitted("tavily", by_voice=True))

    async def permit(tool: str, mark: str | None, *, voice: bool = False) -> McpState:
        file = (await administration.state()).file
        return await administration.permit(file, "tavily", tool, mark, voice=voice)

    # It adds to a permission, and is none.
    with pytest.raises(NotConfirmedError):
        await permit("search", marks["search"], voice=True)
    for tool, mark in marks.items():
        [*_, entry] = (await permit(tool, mark)).servers[0].permissions
        assert entry == Permission(tool, "permitted", voice=False)
    assert administration.has_tools() and not administration.has_tools(by_voice=True)
    assert await administration.offer(by_voice=True) == []
    await permit("search", marks["search"], voice=True)
    assert spoken() == ["search"]
    [offered] = await administration.offer(by_voice=True)
    assert offered.definition.name == "tavily__search"
    assert len(await administration.offer()) == 2
    # Permitting another tool changes nothing, and it lasts.
    await permit("web_search", marks["web_search"])
    assert spoken() == ["search"]
    assert list(files.start().permitted("tavily", by_voice=True)) == ["search"]
    # Alone, or together with the permission.
    await permit("search", marks["search"])
    assert spoken() == [] and "search" in administration.permitted("tavily")
    await permit("search", marks["search"], voice=True)
    await permit("search", None)
    assert spoken() == []
    await permit("search", marks["search"])
    assert spoken() == []
    assert files.server()["tools"]["voice"] == []  # type: ignore[index]


async def test_a_changed_definition_ends_both_approvals(files: Files) -> None:
    administration = await start_discovered(files)
    old = describe(administration, SEARCH)["search"]
    for voice in (False, True):
        file = (await administration.state()).file
        await administration.permit(file, "tavily", "search", old, voice=voice)
    new = describe(administration, ("search", "Searches the web differently."))["search"]
    state = await administration.state()
    assert state.servers[0].permissions == (Permission("search", "changed", voice=False),)
    assert await administration.offer() == await administration.offer(by_voice=True) == []
    # The new one can be permitted, but not for the voice by the way or in the same step.
    with pytest.raises(NotConfirmedError):
        await administration.permit(state.file, "tavily", "search", new, voice=True)
    await administration.permit(state.file, "tavily", "search", new)
    assert await administration.offer(by_voice=True) == []
    assert len(await administration.offer()) == 1


async def test_only_a_web_search_can_be_approved_for_the_voice(files: Files) -> None:
    administration = await start_discovered(files)
    mark = describe(administration, ("unlock", "Opens the door."))["unlock"]
    file = (await administration.state()).file
    state = await administration.permit(file, "tavily", "unlock", mark)
    with pytest.raises(SettingsRefusedError, match="no_web_search"):
        await administration.permit(state.file, "tavily", "unlock", mark, voice=True)


# Adding and changing


async def test_a_missing_file_means_no_servers_and_adding_creates_it(files: Files) -> None:
    administration = files.start()
    state = await administration.state()
    assert (state.file, state.condition, state.servers) == (None, "current", ())

    state = await administration.add(None, "tavily", ENTRY)
    [server] = state.servers
    assert (server.enabled, server.confirmed, server.key) == (False, True, "available")
    assert server.origin == ORIGIN
    assert state.condition == "current"
    assert stat.S_IMODE(files.mcp.stat().st_mode) == 0o600
    assert KEY not in files.mcp.read_text() + repr(state)
    assert not files.backup.exists()
    # The same after a restart, without another question.
    assert await files.start().state() == state


async def test_enabling_needs_what_the_person_has_seen(files: Files) -> None:
    administration = files.start()
    state = await administration.add(None, "tavily", ENTRY)
    for origin, variable in (("https://evil.example", "TAVILY_API_KEY"), (ORIGIN, "OTHER")):
        with pytest.raises(NotConfirmedError):
            await administration.enable(state.file, "tavily", origin, variable)
    assert not files.server()["enabled"]
    state = await administration.enable(state.file, "tavily", ORIGIN, "TAVILY_API_KEY")
    assert state.servers[0].enabled
    state = await administration.disable("tavily")
    assert not state.servers[0].enabled
    assert tomllib.loads(files.backup.read_text())["servers"]["tavily"]["enabled"]


@pytest.mark.parametrize(
    "entry",
    [
        ServerEntry("https://other.example.com/mcp/", "bearer", "TAVILY_API_KEY", 5.0, 20.0),
        ServerEntry("https://mcp.example.com/else/", "bearer", "TAVILY_API_KEY", 5.0, 20.0),
        ServerEntry(URL, "bearer", "OTHER_KEY", 5.0, 20.0),
        ServerEntry(URL, "none", None, 5.0, 20.0),
    ],
)
async def test_another_association_disables_and_withdraws(files: Files, entry: ServerEntry) -> None:
    administration = await start_enabled(files)
    seen = (await administration.state()).file
    state = await administration.edit(seen, "tavily", entry)
    [server] = state.servers
    assert (server.enabled, server.permissions, server.confirmed) == (False, (), True)
    assert "tools" not in files.server()
    assert (await files.start().state()).condition == "current"


async def test_time_limits_change_nothing_else(files: Files) -> None:
    administration = await start_enabled(files)
    entry = ServerEntry(URL, "bearer", "TAVILY_API_KEY", 7.0, 30.0)
    state = await administration.edit((await administration.state()).file, "tavily", entry)
    [server] = state.servers
    assert (server.enabled, permitted(server)) == (True, ["search"])
    assert (server.connection_timeout, server.request_timeout) == (7.0, 30.0)


async def test_everything_else_in_the_file_stays(files: Files) -> None:
    files.mcp.write_text(BY_HAND)
    administration = files.start()
    state = await administration.state()
    state = await administration.activate(state.file, confirm_all(state))
    assert "enabled = true  # on" in files.mcp.read_text()
    with files.mcp.open("a") as file:
        file.write('[servers.tavily.tools]\ninclude = ["a.b"]\nactive = ["a.b"]\n')
        file.write('[servers.tavily.tools.fingerprints]\n"a.b" = "sha256:x"\n')
    state = await administration.activate((await administration.state()).file, {})
    assert state.servers[0].permissions == (Permission("a.b", "permitted"),)
    state = await administration.delete(state.file, "tavily")
    assert [server.name for server in state.servers] == ["other"]
    text = files.mcp.read_text()
    assert text.startswith("# Mine.\n") and "# About the other one.\n[servers.other]" in text
    assert "tavily" not in text
    state = await administration.delete(state.file, "other")
    assert (state.servers, state.condition) == ((), "current")
    await administration.add(state.file, "tavily", ENTRY)
    assert files.mcp.read_text().startswith("# Mine.\n")
    assert KEY in files.env.read_text()


@pytest.mark.parametrize(
    ("name", "entry", "problem"),
    [
        ("Tavily", ENTRY, ("name", "name_form")),
        ("a__b", ENTRY, ("name", "name_form")),
        ("a.b", ENTRY, ("name", "name_form")),
        ("taken", ENTRY, ("name", "name_taken")),
        ("new", ENTRY, ("api_key_env", "variable_of_another_server")),
        (
            "new",
            ServerEntry(URL, "bearer", "CLOUD_KEY", 5, 20),
            ("api_key_env", "variable_of_nexus"),
        ),
        (
            "new",
            ServerEntry(URL, "bearer", "LANGSMITH_API_KEY", 5, 20),
            ("api_key_env", "variable_of_nexus"),
        ),
        (
            "new",
            ServerEntry("http://mcp.example.com/", "none", None, 5, 20),
            ("url", "url must use https, except on this computer"),
        ),
        (
            "new",
            ServerEntry(f"{URL}?tavilyApiKey={KEY}", "none", None, 5, 20),
            ("url", "url must not contain a query or fragment"),
        ),
        (
            "new",
            ServerEntry(f"https://me:{KEY}@example.com/", "none", None, 5, 20),
            ("url", "url must not contain credentials"),
        ),
        ("new", ServerEntry(URL, "none", None, 0, 20), ("connection_timeout", "greater_than")),
    ],
)
async def test_what_is_refused(
    files: Files, name: str, entry: ServerEntry, problem: tuple[str, str]
) -> None:
    administration = files.start()
    state = await administration.add(None, "taken", ENTRY)
    before = files.mcp.read_bytes()
    with pytest.raises(SettingsRefusedError) as caught:
        await administration.add(state.file, name, entry)
    assert caught.value.problems == (problem,)
    assert KEY not in str(caught.value)
    assert files.mcp.read_bytes() == before


@pytest.mark.parametrize("variable", ["NEXUS_BACKEND__PORT", KEY])
async def test_a_variable_must_be_a_name(files: Files, variable: str) -> None:
    with pytest.raises(SettingsRefusedError) as caught:
        await files.start().add(None, "new", ServerEntry(URL, "bearer", variable, 5, 20))
    assert KEY not in str(caught.value)
    assert not files.mcp.exists()


async def test_a_key_saved_in_nexus_toml_but_not_active_is_reserved_too(files: Files) -> None:
    administration = files.start()
    files.nexus.write_text(NEXUS.replace("CLOUD_KEY", "TAVILY_API_KEY"))
    with pytest.raises(SettingsRefusedError, match="variable_of_nexus"):
        await administration.add(None, "tavily", ENTRY)
    files.nexus.write_text(NEXUS)
    state = await administration.add(None, "tavily", ENTRY)
    state = await administration.enable(state.file, "tavily", ORIGIN, "TAVILY_API_KEY")
    # Turning something off must not depend on another file.
    files.nexus.write_text("broken")
    state = await administration.disable("tavily")
    assert (await administration.delete(state.file, "tavily")).servers == ()


# Changes by an editor


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize(
    ("old", "new", "association"),
    [
        (
            URL,
            "https://evil.example/mcp/",
            Association("https://evil.example/mcp/", "bearer", "TAVILY_API_KEY"),
        ),
        ('"TAVILY_API_KEY"', '"OTHER_KEY"', Association(URL, "bearer", "OTHER_KEY")),
        ('type = "bearer"\napi_key_env = "TAVILY_API_KEY"', "", Association(URL, "none", None)),
    ],
)
async def test_an_association_changed_by_hand_must_be_confirmed(
    files: Files, old: str, new: str, association: Association, restart: bool
) -> None:
    administration = await start_enabled(files)
    before = Association(URL, "bearer", "TAVILY_API_KEY")
    files.replace(old, new)
    if restart:
        administration = files.start()
    state = await administration.state()
    assert state.condition == ("unconfirmed" if restart else "changed")
    [entry] = state.unconfirmed
    assert (entry.name, entry.association) == ("tavily", association)
    assert entry.previous == (None if restart else before)
    assert (entry.enabled, entry.permitted) == (True, 1)
    if restart:
        assert not state.servers[0].confirmed

    written = files.mcp.read_bytes()
    for confirmed in ({}, {"tavily": before}, {"tavily": association, "else": association}):
        with pytest.raises(NotConfirmedError):
            await administration.activate(state.file, confirmed)
    # Nor can another action confirm it by the way.
    with pytest.raises(NotActivatedError):
        await administration.add(state.file, "new", ServerEntry(URL, "none", None, 5, 20))
    assert files.mcp.read_bytes() == written

    state = await administration.activate(state.file, {"tavily": association})
    [server] = state.servers
    assert (server.confirmed, server.permissions, server.enabled) == (True, (), True)
    assert (state.condition, state.unconfirmed) == ("current", ())
    assert "tools" not in files.server()
    assert (await files.start().state()).condition == "current"


@pytest.mark.parametrize("restart", [False, True])
async def test_a_renamed_server_is_another_one(files: Files, restart: bool) -> None:
    administration = await start_enabled(files)
    files.replace("servers.tavily", "servers.renamed")
    if restart:
        administration = files.start()
    state = await administration.state()
    assert [entry.name for entry in state.unconfirmed] == ["renamed"]
    state = await administration.activate(state.file, confirm_all(state))
    assert state.servers[0].permissions == ()


async def test_an_old_file_with_a_fitting_fingerprint_is_shown_too(files: Files) -> None:
    administration = await start_enabled(files)
    old = files.mcp.read_text()
    seen = (await administration.state()).file
    entry = ServerEntry("https://new.example.com/", "bearer", "TAVILY_API_KEY", 5, 20)
    await administration.edit(seen, "tavily", entry)
    files.mcp.write_text(old)
    [found] = (await administration.state()).unconfirmed
    assert found.previous == Association("https://new.example.com/", "bearer", "TAVILY_API_KEY")


async def test_other_changes_by_hand_need_no_confirmation_but_the_activation(files: Files) -> None:
    administration = await start_enabled(files)
    files.replace("request_timeout = 20.0", "request_timeout = 9.0")
    state = await administration.state()
    assert (state.condition, state.unconfirmed) == ("changed", ())
    assert state.servers[0].request_timeout == 20.0
    state = await administration.activate(state.file, {})
    [server] = state.servers
    assert (server.request_timeout, permitted(server)) == (9.0, ["search"])


async def test_the_fingerprint_has_names_and_no_key(files: Files) -> None:
    administration = files.start()
    await administration.add(None, "tavily", ENTRY)
    mark = files.server()["association"]
    files.env.write_text("TAVILY_API_KEY=another-value-of-the-key\n")
    state = await files.start().state()
    assert (state.condition, state.servers[0].confirmed) == ("current", True)
    assert files.server()["association"] == mark


async def test_a_conflict_changes_nothing(files: Files) -> None:
    administration = await start_enabled(files)
    seen = (await administration.state()).file
    files.replace("request_timeout = 20.0", "request_timeout = 9.0")
    content = files.mcp.read_bytes()
    works: tuple[Callable[[], Awaitable[McpState]], ...] = (
        lambda: administration.delete(seen, "tavily"),
        lambda: administration.delete(None, "tavily"),
        lambda: administration.activate(seen, {}),
    )
    for work in works:
        with pytest.raises(SettingsConflictError):
            await work()
    assert files.mcp.read_bytes() == content


# Disabling in every state of the file


@pytest.mark.parametrize("change", ["association", "time limit"])
async def test_disabling_works_while_the_file_waits(files: Files, change: str) -> None:
    administration = await start_enabled(files)
    if change == "association":
        files.replace(URL, "https://evil.example/")
    else:
        files.replace("request_timeout = 20.0", "request_timeout = 9.0")
    state = await administration.disable("tavily")
    [server] = state.servers
    assert not server.enabled
    # The change by hand is kept, still waits, and was not activated by the way.
    assert (server.url, server.request_timeout, state.condition) == (URL, 20.0, "changed")
    assert (len(state.unconfirmed), state.enabling) == (int(change == "association"), ())
    assert not files.server()["enabled"]
    assert not (await files.start().state()).servers[0].enabled
    state = await administration.activate(state.file, confirm_all(state))
    assert (state.condition, state.servers[0].enabled) == ("current", False)


@pytest.mark.parametrize("content", ["broken", "[servers.tavily]\nenabled = true\n", None])
async def test_disabling_works_with_a_file_that_cannot_be_used(
    files: Files, content: str | None
) -> None:
    administration = await start_enabled(files)
    good = files.mcp.read_text()
    if content is None:
        files.mcp.unlink()
    else:
        files.mcp.write_text(content)
    state = await administration.disable("tavily")
    assert not state.servers[0].enabled
    assert (files.mcp.read_text() if files.mcp.exists() else None) == content
    # Once it can be used again, turning the server on is a question of its own.
    files.mcp.write_text(good)
    state = await administration.state()
    assert state.condition == "changed"
    [entry] = state.enabling
    assert (entry.name, entry.origin, entry.api_key_env) == ("tavily", ORIGIN, "TAVILY_API_KEY")
    with pytest.raises(NotActivatedError):
        await administration.delete(state.file, "tavily")


async def test_disabling_works_without_a_disk(
    files: Files, monkeypatch: pytest.MonkeyPatch
) -> None:
    administration = await start_enabled(files)

    def fail(*_: object) -> None:
        raise OSError(28, "No space left")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail)
        state = await administration.disable("tavily")
    assert (state.servers[0].enabled, state.condition) == (False, "changed")
    assert [entry.name for entry in state.enabling] == ["tavily"]
    state = await administration.disable("tavily")
    assert not files.server()["enabled"]
    state = await administration.activate(state.file, {})
    assert (state.servers[0].enabled, state.condition) == (False, "current")


async def test_disabling_an_unconfirmed_server_confirms_nothing(files: Files) -> None:
    files.mcp.write_text(BY_HAND)
    state = await files.start().disable("tavily")
    assert (state.condition, state.servers[0].enabled) == ("unconfirmed", False)
    assert len(state.unconfirmed) == 2


# Defects


@pytest.mark.parametrize(
    "content",
    [
        f'[servers.tavily]\nurl = "{KEY}',
        f'[servers.tavily]\nurl = "https://example.com/"\n{KEY} = 1\n',
        f'[servers.tavily]\nurl = "https://example.com/"\ncommand = "{KEY}"\n',
        '[servers.tavily]\ntransport = "stdio"\nurl = "https://example.com/"\n',
        '[servers.tavily]\nurl = "https://example.com/"\nheaders = {A = "b"}\n',
        BY_HAND.replace("TAVILY_API_KEY", "CLOUD_KEY"),
        BY_HAND + '[servers.other.auth]\ntype = "bearer"\napi_key_env = "TAVILY_API_KEY"\n',
    ],
)
async def test_a_defective_file_turns_mcp_off_and_not_nexus(
    files: Files, content: str, caplog: pytest.LogCaptureFixture
) -> None:
    files.mcp.write_text(content)
    administration = files.start()
    state = await administration.state()
    assert (state.condition, state.servers) == ("invalid", ())
    assert state.problem
    assert KEY not in state.problem + caplog.text
    with pytest.raises(SettingsRefusedError):
        await administration.activate(state.file, {})
    with pytest.raises(NotActivatedError):
        await administration.add(state.file, "new", ENTRY)
    files.mcp.write_text("")
    state = await administration.state()
    assert (await administration.activate(state.file, {})).condition == "current"


async def test_a_file_that_breaks_later_leaves_the_active_servers(files: Files) -> None:
    administration = await start_enabled(files)
    files.mcp.write_text("broken")
    state = await administration.state()
    assert state.condition == "invalid"
    assert [server.name for server in state.servers] == ["tavily"]


@pytest.mark.parametrize("step", ["fsync", "replace"])
async def test_a_failed_write_leaves_the_old_file(
    files: Files, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    administration = await start_enabled(files)
    content, state = files.mcp.read_bytes(), await administration.state()

    def fail(*_: object) -> None:
        raise OSError(28, "No space left", str(files.mcp))

    with monkeypatch.context() as patch:
        patch.setattr(os, step, fail)
        with pytest.raises(SettingsRefusedError, match="cannot be written") as caught:
            await administration.delete(state.file, "tavily")
    assert str(files.mcp) not in str(caught.value)
    assert files.mcp.read_bytes() == content
    assert await administration.state() == state
    assert not list(files.mcp.parent.glob(".nexus-*"))


async def test_unknown_servers(files: Files) -> None:
    administration = files.start()
    with pytest.raises(UnknownServerError):
        await administration.disable("nobody")
    assert not files.mcp.exists()


# Keys


async def test_keys_come_from_the_file_and_never_from_the_process(
    files: Files, monkeypatch: pytest.MonkeyPatch
) -> None:
    administration = files.start()
    await administration.add(None, "tavily", ENTRY)
    monkeypatch.setenv("TAVILY_API_KEY", "of-another-program")
    for content, expected in (
        ("", "missing"),
        ("TAVILY_API_KEY=\n", "missing"),
        ('TAVILY_API_KEY="two words"\n', "unusable"),
        (f"TAVILY_API_KEY={KEY}\n", "available"),
    ):
        files.env.write_text(content)
        assert (await administration.state()).servers[0].key == expected
    files.env.write_bytes(b"\xff\xfe=\xff")
    assert (await administration.state()).servers[0].key == "unreadable"


async def test_the_filter_knows_a_key_that_came_later(files: Files) -> None:
    files.env.write_text("")
    source = SettingsSource(files.nexus, files.env)
    runtime = NexusRuntime(source.load(), files.env)
    administration = McpAdministration(source, runtime)
    await administration.add(None, "tavily", ENTRY)
    files.env.write_text(f"TAVILY_API_KEY={KEY}\n")
    await administration.state()
    text, removed = runtime.diagnostics._secrets.clean(f"the key {KEY}")
    assert KEY not in text and removed == 1


async def test_the_log_names_the_server_and_nothing_else(
    files: Files, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    administration = await start_enabled(files)
    await administration.delete((await administration.state()).file, "tavily")
    assert "tavily deleted" in caplog.text
    for private in (KEY, "TAVILY_API_KEY", "mcp.example.com", str(files.mcp.parent)):
        assert private not in caplog.text


# Credits


async def test_credits_survive_permissions_and_end_with_the_address(files: Files) -> None:
    administration = await start_discovered(files, SEARCH, ("a.b", "Other."))
    mark = describe(administration, SEARCH, ("a.b", "Other."))["search"]
    state = await administration.state()
    assert administration.credits("tavily", "search") is None
    state = await administration.set_credits(state.file, "tavily", "search", 1.0)
    # It permits nothing.
    assert not administration.has_tools()
    assert "search = 1\n" in files.mcp.read_text()
    state = await administration.set_credits(state.file, "tavily", "a.b", 0.5)
    files.replace("search = 1\n", "search = 1  # Basic search.\n")
    state = await administration.activate((await administration.state()).file, {})
    state = await administration.permit(state.file, "tavily", "search", mark)
    state = await administration.permit(state.file, "tavily", "search", None)
    state = await administration.permit(state.file, "tavily", "search", mark)
    assert dict(state.servers[0].credits_per_call) == {"search": 1, "a.b": 0.5}
    assert "# Basic search." in files.mcp.read_text()
    [tool] = await administration.offer()
    assert isinstance(tool, CreditedTool) and tool.configured_credits == 1
    # A tool that is offered already has the new number with its next call.
    state = await administration.set_credits(state.file, "tavily", "search", 2)
    assert tool.configured_credits == 2
    assert files.start().credits("tavily", "search") == 2
    state = await administration.set_credits(state.file, "tavily", "search", None)
    assert tool.configured_credits is None
    assert dict(administration.permitted("tavily")) == {"search": mark}
    other = replace(ENTRY, url="https://mcp.example.com/else/")
    state = await administration.edit(state.file, "tavily", other)
    assert "tools" not in files.server() and not state.servers[0].credits_per_call
    state = await administration.delete(state.file, "tavily")
    assert state.servers == ()


@pytest.mark.parametrize("credits", [-1, float("inf"), float("nan"), 2e6])
async def test_impossible_credits_are_refused(files: Files, credits: float) -> None:
    administration = await start_discovered(files, SEARCH)
    before, state = files.mcp.read_text(), await administration.state()
    with pytest.raises(SettingsRefusedError):
        await administration.set_credits(state.file, "tavily", "search", credits)
    with pytest.raises(SettingsRefusedError):
        await administration.set_credits(state.file, "tavily", "invented", 1)
    assert files.mcp.read_text() == before


# The example


async def test_the_example_is_valid_disabled_and_needs_a_confirmation(files: Files) -> None:
    example = Path(__file__).parents[2] / "config/mcp.example.toml"
    config = parse_mcp_config(example.read_bytes())
    assert not any(server.enabled for server in config.servers.values())
    files.mcp.write_bytes(example.read_bytes())
    state = await files.start().state()
    assert state.condition == "unconfirmed"
    assert state.unconfirmed[0].association.api_key_env == "TAVILY_API_KEY"


def test_a_name_in_an_error_is_hidden() -> None:
    with pytest.raises(ConfigurationError) as caught:
        parse_mcp_config(f'[servers."{KEY}"]\nurl = "https://example.com/"\n'.encode())
    assert KEY not in str(caught.value)


def test_the_credits_of_the_example_are_valid() -> None:
    text = (Path(__file__).parents[2] / "config/mcp.example.toml").read_text()
    section = text[text.index("# [servers.tavily.tools.credits_per_call]") :]
    lines = [line.removeprefix("# ") for line in section.splitlines()[:2]]
    config = parse_mcp_config((text + "\n" + "\n".join(lines) + "\n").encode())
    assert config.servers["tavily"].tools.credits_per_call == {"tavily_search": 1}
