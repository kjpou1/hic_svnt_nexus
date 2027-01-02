"""Managing the MCP servers of ``mcp.toml`` while Nexus runs; see ADR 0015.

Independent of the settings: another file, another version, another activation. **A server is
contacted only by ``discover``, by the Lab, and for a chat with permitted tools.** This module decides whether it may be
contacted, and ``integrations/mcp`` does it.

A server belongs to an *association*: its name, its address, its kind of access and the variable
of its key. The file holds a fingerprint of the one that a person has confirmed. Without it, the
server and the permissions of its tools do not count until somebody confirms them.
"""

import asyncio
import logging
import os
import time
import tomllib
from collections.abc import Callable, Coroutine, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from typing import Any, Literal, cast

import tomlkit
from pydantic import TypeAdapter, ValidationError
from tomlkit.exceptions import TOMLKitError

from hic_svnt_nexus.core.config import (
    ConfigurationError,
    McpConfig,
    McpServerConfig,
    McpServerName,
    SettingsSource,
    create_mcp_server,
    is_usable_key,
    list_key_names,
    parse_mcp_config,
    read_mcp_keys,
)
from hic_svnt_nexus.core.config_files import (
    SettingsConflictError,
    SettingsRefusedError,
    identify,
    read_file,
    remove_section,
    set_value,
    temporary_copy,
    write_backup,
)
from hic_svnt_nexus.core.prompts import can_search_web
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.tools.contract import Tool, ToolDefinition, ToolError, ToolResult
from hic_svnt_nexus.integrations.mcp.contact import (
    AccessDeniedError,
    ContactError,
    ServerAccess,
)
from hic_svnt_nexus.integrations.mcp.servers import Contact, Discovery, McpServers

_LOGGER = logging.getLogger(__name__)

FILE_NAME = "mcp.toml"
# How long a message waits for a server that has not yet said which tools it has, and how long
# after that no other message asks it.
_AGENT_DISCOVERY_TIMEOUT = 10.0
_ASK_AGAIN_SECONDS = 60.0
_NEW_FILE = """\
# MCP servers of Hic Svnt Nexus. The Settings page writes this file; see mcp.example.toml.
# Never put keys in this file. They belong into .env, and only their names stand here.
"""
_NAME: TypeAdapter[str] = TypeAdapter(McpServerName)
# What a person enters for a server. All other settings have actions of their own.
_FIELDS = ("url", "auth.type", "auth.api_key_env", "connection_timeout", "request_timeout")

type Condition = Literal["current", "changed", "invalid", "unconfirmed"]
type PermissionState = Literal["permitted", "changed", "missing", "unconfirmed"]
type KeyState = Literal["not_needed", "available", "missing", "unusable", "unreadable"]


class NotActivatedError(Exception):
    """The file holds something that nobody has activated, so it must not be built upon."""


class NotConfirmedError(Exception):
    """The person has confirmed another address or variable than the one that would be used."""


class UnknownServerError(Exception):
    """There is no server with this name."""


@dataclass(frozen=True, slots=True)
class Association:
    """Where which key is sent. It names the variable, and never holds its value."""

    url: str
    auth: str
    api_key_env: str | None


@dataclass(frozen=True, slots=True)
class ServerEntry:
    """What a person enters for a server."""

    url: str
    auth: str
    api_key_env: str | None
    connection_timeout: float
    request_timeout: float


@dataclass(frozen=True, slots=True)
class Permission:
    """A tool that an agent may use."""

    tool: str
    # ``changed`` and ``missing``: by the last discovery. ``unconfirmed``: written by hand, or
    # given before a permission had an effect.
    # Only ``permitted`` counts.
    state: PermissionState
    # Whether the voice may use it too. Never without the permission.
    voice: bool = False


@dataclass(frozen=True, slots=True)
class Found:
    """What the last discovery has found, without the tools themselves."""

    at: datetime
    protocol: str
    tools: int
    skipped: int


@dataclass(frozen=True, slots=True)
class ServerState:
    name: str
    url: str
    origin: str
    transport: str
    auth: str
    api_key_env: str | None
    # Whether .env has a value. It says nothing about whether the server accepts it.
    key: KeyState
    connection_timeout: float
    request_timeout: float
    enabled: bool
    # Without it, neither ``enabled`` nor ``permissions`` count.
    confirmed: bool
    permissions: tuple[Permission, ...]
    # What one call of a tool uses, as configured. A tool without an entry is not 0.
    credits_per_call: Mapping[str, float]
    # Since the start of Nexus, for the association of now. ``None``: not contacted.
    contact: Contact | None
    found: Found | None


@dataclass(frozen=True, slots=True)
class Unconfirmed:
    """An association in the file that a person has to confirm before anything uses it."""

    name: str
    association: Association
    # What this Nexus used until now, if it knows.
    previous: Association | None
    enabled: bool
    # How many permissions of tools would be withdrawn.
    permitted: int


@dataclass(frozen=True, slots=True)
class Enabling:
    """A server that is off now, and that the activation of the file would turn on."""

    name: str
    origin: str
    api_key_env: str | None


@dataclass(frozen=True, slots=True)
class McpState:
    # The version of the file, which each change has to name. ``None`` without a file.
    file: str | None
    condition: Condition
    problem: str | None
    unconfirmed: tuple[Unconfirmed, ...]
    # Only with a confirmed association; the others are in ``unconfirmed``.
    enabling: tuple[Enabling, ...]
    # Those that this Nexus knows, and not what an editor has written meanwhile.
    servers: tuple[ServerState, ...]


@dataclass(frozen=True, slots=True)
class _Active:
    """What was activated last. Replaced as a whole."""

    file: str | None = None
    config: McpConfig = field(default_factory=McpConfig)
    # Whether ``config`` is what that file says. It is not if a server was disabled, and the
    # file could not be changed.
    is_saved: bool = True
    # Why the file could not be used at the start.
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class _Change:
    """What is written. Servers by name, values by their path below the server."""

    added: Mapping[str, Mapping[str, object]] = field(default_factory=dict[str, Any])
    values: Mapping[str, Mapping[str, object]] = field(default_factory=dict[str, Any])
    deleted: tuple[str, ...] = ()
    # Servers whose tools lose their permissions.
    withdrawn: tuple[str, ...] = ()
    # The whole section ``tools`` of a server.
    tools: Mapping[str, Mapping[str, object]] = field(default_factory=dict[str, Any])

    @property
    def needs_check(self) -> bool:
        """Whether nexus.toml matters. Disabling and deleting must work in any case."""
        changed = [values for values in self.values.values() if values != {"enabled": False}]
        return bool(self.added or self.tools or changed)


class McpAdministration:
    """Shows and changes the MCP servers, one change at a time."""

    def __init__(self, source: SettingsSource, runtime: NexusRuntime) -> None:
        self._source = source
        self._runtime = runtime
        # Beside the nexus.toml that is used, wherever that is.
        self._path = source.config_file.with_name(FILE_NAME)
        self._lock = asyncio.Lock()
        self._active = self._start()
        # The one way to the tools, for the page, the Lab and later the agent.
        self.servers = McpServers(self._get_access)
        # When an agent may ask a server again that did not say which tools it has.
        self._ask_again: dict[tuple[str, str | None], float] = {}
        self._agent_discovery = asyncio.Lock()
        runtime.agent_tools = self

    def _start(self) -> _Active:
        """Use the file as it is. A defect turns MCP off, and never stops Nexus."""
        try:
            content = self._read()
        except ConfigurationError as err:
            _LOGGER.error("MCP is off: %s", err)
            return _Active(problem=str(err))
        file = _identify(content)
        try:
            config = self._check(content)
        except ConfigurationError as err:
            # Its message contains no configured values.
            _LOGGER.error("MCP is off: %s: %s", FILE_NAME, err)
            return _Active(file, problem=str(err))
        if config.servers:
            _LOGGER.info("%s MCP servers are configured. None was contacted", len(config.servers))
        waiting = sum(
            len(set(server.tools.include).difference(server.tools.active))
            for server in config.servers.values()
        )
        if waiting:
            _LOGGER.warning("%s permissions of tools do not count until confirmed", waiting)
        self._look_up_keys(config)
        return _Active(file, config)

    # Showing

    async def state(self) -> McpState:
        """Compare the file with what is active. Changes and contacts nothing."""
        return await asyncio.to_thread(self._describe, self._active)

    def _describe(self, active: _Active) -> McpState:
        file, condition, problem = active.file, "current", active.problem
        unconfirmed: tuple[Unconfirmed, ...] = ()
        enabling: tuple[Enabling, ...] = ()
        try:
            content = self._read()
            file = _identify(content)
            config = self._check(content)
        except ConfigurationError as err:
            condition, problem = "invalid", str(err)
        else:
            unconfirmed = _find_unconfirmed(config, active.config)
            enabling = _find_enabling(config, active.config, unconfirmed)
            if file != active.file or active.problem or not active.is_saved:
                condition, problem = "changed", None
            elif unconfirmed:
                condition = "unconfirmed"
        keys = self._look_up_keys(active.config)
        return McpState(
            file=file,
            condition=condition,
            problem=problem,
            unconfirmed=unconfirmed,
            enabling=enabling,
            servers=tuple(
                ServerState(
                    name=name,
                    url=str(server.url),
                    origin=server.origin,
                    transport=server.transport,
                    auth=server.auth.type,
                    api_key_env=server.auth.api_key_env,
                    key=keys[name],
                    connection_timeout=server.connection_timeout,
                    request_timeout=server.request_timeout,
                    enabled=server.enabled,
                    confirmed=server.is_confirmed(name),
                    permissions=_describe_permissions(server, self.servers.discovery(name)),
                    credits_per_call=dict(server.tools.credits_per_call),
                    contact=self.servers.contact(name),
                    found=_summarize(self.servers.discovery(name)),
                )
                for name, server in active.config.servers.items()
            ),
        )

    def _look_up_keys(self, config: McpConfig) -> dict[str, KeyState]:
        """Whether each server has its key. Read each time, because .env may have changed."""
        names = {server.auth.api_key_env for server in config.servers.values()}
        try:
            found = read_mcp_keys((name for name in names if name), self._source.env_file)
        except ConfigurationError:
            found = None
        # Before anything could use them.
        self._runtime.diagnostics.learn_secrets(
            key.get_secret_value() for key in (found or {}).values()
        )

        def judge(name: str | None) -> KeyState:
            if name is None:
                return "not_needed"
            if found is None:
                return "unreadable"
            if name not in found:
                return "missing"
            return "available" if is_usable_key(found[name]) else "unusable"

        return {name: judge(server.auth.api_key_env) for name, server in config.servers.items()}

    # Contacting

    async def _get_access(self, name: str) -> ServerAccess:
        """Decide whether a server may be contacted now. Raises ``AccessDeniedError``.

        The file is read each time: a change by an editor, or by another Nexus, also counts.
        """
        return await asyncio.to_thread(self._judge_access, name, self._active)

    def _judge_access(self, name: str, active: _Active) -> ServerAccess:
        server = active.config.servers.get(name)
        if server is None:
            raise AccessDeniedError("unknown_server")
        if not server.enabled:
            raise AccessDeniedError("disabled")
        try:
            is_current = _identify(self._read()) == active.file
        except ConfigurationError:
            is_current = False
        if not is_current or active.problem or not active.is_saved:
            raise AccessDeniedError("not_activated")
        if not server.is_confirmed(name):
            raise AccessDeniedError("not_confirmed")
        variable = server.auth.api_key_env
        if variable is None:
            return ServerAccess(name, server, None)
        try:
            # Again, because nexus.toml may name the variable since then.
            if variable in self._reserved_names():
                raise AccessDeniedError("variable_of_nexus")
            key = read_mcp_keys([variable], self._source.env_file).get(variable)
        except ConfigurationError:
            raise AccessDeniedError("key_unreadable") from None
        if key is None:
            raise AccessDeniedError("key_missing")
        if not is_usable_key(key):
            raise AccessDeniedError("key_unusable")
        # Before the server could repeat it.
        self._runtime.diagnostics.learn_secrets([key.get_secret_value()])
        return ServerAccess(name, server, key)

    async def discover(self, name: str) -> McpState:
        """Contact a server, and ask for its tools. How it went is in the state."""
        with suppress(ContactError):
            await self.servers.discover(name)
        return await self.state()

    # For agents

    def permitted(self, name: str, *, by_voice: bool = False) -> Mapping[str, str]:
        """The tools of a server that an agent may use now, with their agreed fingerprints.

        ``by_voice`` leaves only those that a person has also approved for the voice.
        """
        active = self._active
        server = active.config.servers.get(name)
        if active.problem or server is None or not server.enabled or not server.is_confirmed(name):
            return {}
        agreed = server.tools.fingerprints
        return {
            tool: agreed[tool]
            for tool in server.tools.include
            if agreed.get(tool)
            and tool in server.tools.active
            and (not by_voice or tool in server.tools.voice)
        }

    def _may_use(self, name: str, tool: str, fingerprint: str, by_voice: bool) -> bool:
        return self.permitted(name, by_voice=by_voice).get(tool) == fingerprint

    def credits(self, name: str, tool: str) -> float | None:
        """What one call uses, as somebody has configured it. ``None`` if nobody has."""
        server = self._active.config.servers.get(name)
        return server.tools.credits_per_call.get(tool) if server else None

    def has_tools(self, *, by_voice: bool = False) -> bool:
        servers = self._active.config.servers
        return any(self.permitted(name, by_voice=by_voice) for name in servers)

    async def offer(self, *, by_voice: bool = False) -> Sequence[Tool]:
        """Return the permitted tools, as far as their servers still describe them that way.

        A server is asked for its tools if nobody has done that since Nexus started. That says
        nothing about the conversation.
        """
        tools: list[Tool] = []
        for name in tuple(self._active.config.servers):
            if not self.permitted(name, by_voice=by_voice):
                continue
            if self.servers.discovery(name) is None:
                await self._discover_for_agents(name)
            for tool, fingerprint in self.permitted(name, by_voice=by_voice).items():
                may_call = partial(self._may_use, name, tool, fingerprint, by_voice)
                try:
                    found = self.servers.tool(name, tool, fingerprint, may_call)
                except ToolError as err:
                    _LOGGER.warning("A tool of %s is not offered to agents: %s", name, err.code)
                    continue
                tools.append(_AgentTool(found, may_call, partial(self.credits, name, tool)))
        return tools

    async def _discover_for_agents(self, name: str) -> None:
        try:
            async with asyncio.timeout(_AGENT_DISCOVERY_TIMEOUT), self._agent_discovery:
                server = self._active.config.servers.get(name)
                if server is None or self.servers.discovery(name) is not None:
                    return
                key, now = (name, server.association), time.monotonic()
                if now < self._ask_again.get(key, 0):
                    return
                # A server that does not answer must not delay each message.
                self._ask_again[key] = now + _ASK_AGAIN_SECONDS
                await self.servers.discover(name)
        except (ContactError, AccessDeniedError, TimeoutError) as err:
            _LOGGER.warning("%s did not say which tools it has: %s", name, type(err).__name__)

    # Changing

    async def add(self, file: str | None, name: str, entry: ServerEntry) -> McpState:
        """Save a new server. It is always disabled, and has no permissions."""

        def change(config: McpConfig) -> _Change:
            try:
                _NAME.validate_python(name)
            except ValidationError:
                raise SettingsRefusedError(("name", "name_form")) from None
            if name in config.servers:
                raise SettingsRefusedError(("name", "name_taken"))
            server = _create(entry)
            self._check_key_name(config, name, server)
            values: dict[str, object] = {"enabled": False, "transport": server.transport}
            values |= _list_values(server) | {"association": server.fingerprint(name)}
            return _Change(added={name: values})

        return await self._save("added", name, file, change)

    async def edit(self, file: str | None, name: str, entry: ServerEntry) -> McpState:
        """Save another entry. A changed association disables the server.

        It also withdraws the permissions of its tools, because they were given to another one.
        """

        def change(config: McpConfig) -> _Change:
            before, server = _find(config, name), _create(entry)
            values = _list_values(server)
            if server.fingerprint(name) == before.fingerprint(name):
                return _Change(values={name: values})
            self._check_key_name(config, name, server)
            values |= {"enabled": False, "association": server.fingerprint(name)}
            return _Change(values={name: values}, withdrawn=(name,))

        return await self._save("edited", name, file, change)

    async def delete(self, file: str | None, name: str) -> McpState:
        """Remove a server and the permissions of its tools. Its key stays in .env."""

        def change(config: McpConfig) -> _Change:
            _find(config, name)
            return _Change(deleted=(name,))

        return await self._save("deleted", name, file, change)

    async def enable(
        self, file: str | None, name: str, origin: str, api_key_env: str | None
    ) -> McpState:
        """Permit contact with a server. The person has confirmed ``origin`` and variable."""

        def change(config: McpConfig) -> _Change:
            server = _find(config, name)
            if (server.origin, server.auth.api_key_env) != (origin, api_key_env):
                raise NotConfirmedError
            self._check_key_name(config, name, server)
            return _Change(values={name: {"enabled": True}})

        return await self._save("enabled", name, file, change)

    async def disable(self, name: str) -> McpState:
        """Turn a server off, whatever the state of the file is.

        So this needs no version of the file. What an editor has written stays there and still
        waits for the activation. Only ``enabled`` is changed in it, if that is possible:
        otherwise the next start or activation would turn the server on again.
        """
        change = _Change(values={name: {"enabled": False}})

        def work() -> _Active:
            active = self._active
            servers = dict(active.config.servers)
            servers[name] = _find(active.config, name).model_copy(update={"enabled": False})
            stopped = replace(
                active, config=active.config.model_copy(update={"servers": servers}), is_saved=False
            )
            try:
                content = self._read()
                if name not in parse_mcp_config(content or b"").servers:
                    return stopped
                written = self._write(content, change)
            except (ConfigurationError, SettingsConflictError, SettingsRefusedError) as err:
                # Turning it off matters more than the file. The state says that they differ.
                _LOGGER.warning("%s could not be changed: %s", FILE_NAME, type(err).__name__)
                return stopped
            is_active = _identify(content) == active.file and active.is_saved
            return written if is_active and not active.problem else stopped

        return await self._alone("disabled", name, work)

    async def permit(
        self,
        file: str | None,
        name: str,
        tool: str,
        fingerprint: str | None,
        *,
        voice: bool = False,
    ) -> McpState:
        """Permit a tool for an agent, or withdraw that with ``None``, also for the voice.

        ``fingerprint`` is of the definition that the person has read. It must be the one of
        the last discovery. From then on, the chat may use the tool without asking anybody.
        ``voice`` extends a permission that exists already, and only to a web search: speech can
        be misheard, and nobody sees what a tool is asked.
        """

        def change(config: McpConfig) -> _Change:
            server = _find(config, name)
            permitted = {
                known: server.tools.fingerprints.get(known, "") for known in server.tools.include
            }
            if fingerprint is None:
                permitted.pop(tool, None)
            else:
                discovery = self.servers.discovery(name)
                found = discovery.find(tool) if discovery else None
                if found is None or found.definition.fingerprint != fingerprint:
                    raise NotConfirmedError
                if voice and self.permitted(name).get(tool) != fingerprint:
                    raise NotConfirmedError
                if voice and not can_search_web([found.definition]):
                    raise SettingsRefusedError(("voice", "no_web_search"))
                permitted[tool] = fingerprint
            # Another tool that still waits for its confirmation does not get it by this.
            confirmed = {*server.tools.active, tool}
            spoken = {*server.tools.voice, tool} if voice else {*server.tools.voice} - {tool}
            tools = {
                "include": list(permitted),
                "active": [known for known in permitted if known in confirmed],
                "voice": [known for known in permitted if known in confirmed & spoken],
                "fingerprints": {known: mark for known, mark in permitted.items() if mark},
                "credits_per_call": dict(server.tools.credits_per_call),
            }
            return _Change(tools={name: tools})

        action = "changed in its permissions"
        return await self._save(action, name, file, change)

    async def set_credits(
        self, file: str | None, name: str, tool: str, credits: float | None
    ) -> McpState:
        """Configure what one call of a tool uses, or remove that with ``None``.

        It permits nothing, and changes no permission and nothing that was recorded.
        """

        def change(config: McpConfig) -> _Change:
            server = _find(config, name)
            discovery = self.servers.discovery(name)
            known = {*server.tools.include, *server.tools.credits_per_call}
            if tool not in known and not (discovery and discovery.find(tool)):
                raise SettingsRefusedError(("tool", "unknown_tool"))
            tools = server.tools.model_dump(mode="json")
            tools["credits_per_call"].pop(tool, None)
            if credits is not None:
                # As a person would write it.
                number = int(credits) if float(credits).is_integer() else credits
                tools["credits_per_call"][tool] = number
            return _Change(tools={name: tools})

        return await self._save("changed in its credits", name, file, change)

    async def activate(self, file: str | None, confirmed: Mapping[str, Association]) -> McpState:
        """Use the file as somebody has written it, completely or not at all.

        Each association that is new or has changed must be in ``confirmed``, exactly as it is
        in the file. The permissions of its tools are withdrawn, and are to be given again.
        """

        def work() -> _Active:
            content = self._read()
            if _identify(content) != file:
                raise SettingsConflictError
            try:
                config = self._check(content)
            except ConfigurationError as err:
                raise _refuse(err) from err
            found = _find_unconfirmed(config, self._active.config)
            if {entry.name: entry.association for entry in found} != dict(confirmed):
                raise NotConfirmedError
            names = [entry.name for entry in found]
            if not names:
                return _Active(file, config)
            marks = {
                name: {"association": config.servers[name].fingerprint(name)} for name in names
            }
            return self._write(content, _Change(values=marks, withdrawn=tuple(names)))

        return await self._alone("activated", "", work)

    async def _save(
        self, action: str, name: str, file: str | None, create: Callable[[McpConfig], _Change]
    ) -> McpState:
        def work() -> _Active:
            active = self._active
            content = self._read()
            if _identify(content) != file:
                raise SettingsConflictError
            # Otherwise, this would activate what an editor has written, without a question.
            if file != active.file or active.problem or not active.is_saved:
                raise NotActivatedError
            if _find_unconfirmed(active.config, active.config):
                raise NotActivatedError
            return self._write(content, create(active.config))

        return await self._alone(action, name, work)

    async def _alone(self, action: str, name: str, work: Callable[[], _Active]) -> McpState:
        async def locked() -> None:
            async with self._lock:
                try:
                    active = await asyncio.to_thread(work)
                except Exception as err:
                    # Without the name, which may be anything as long as nothing was saved.
                    _LOGGER.warning("An MCP server was not %s: %s", action, type(err).__name__)
                    raise
                # In one step with the file: a disabled server is disabled right now.
                self._active = active
                _LOGGER.info(
                    "MCP servers: %s%s, file %s",
                    f"{name} " if name else "",
                    action,
                    (active.file or "none")[:12],
                )
            # What is running for a server that was disabled, deleted or changed ends now.
            await self.servers.apply(self._active.config)

        # Outside the lock, because it waits for what it has ended.
        # A lost request must not release the lock while a thread still writes.
        await _finish(locked())
        return await self.state()

    # The file

    def _read(self) -> bytes | None:
        # Nobody needs MCP, so a missing file is no defect. A link that leads nowhere is one.
        if not self._path.exists() and not self._path.is_symlink():
            return None
        return read_file(self._path)

    def _check(self, content: bytes | None) -> McpConfig:
        """Return the content if this Nexus could use it. Raises ``ConfigurationError``."""
        config = parse_mcp_config(content or b"")
        used = [server.auth.api_key_env for server in config.servers.values()]
        if any(used) and self._reserved_names().intersection(used):
            raise ConfigurationError("a server uses a variable that nexus.toml uses too")
        return config

    def _reserved_names(self) -> set[str]:
        """The variables whose keys belong to Nexus itself: those in use, and those saved."""
        names = list_key_names(self._runtime.settings)
        try:
            return names | list_key_names(self._source.load())
        except (ConfigurationError, FileNotFoundError):
            pass  # Raised below, without its message, which is about another file.
        raise ConfigurationError("nexus.toml cannot be read, so its variables are not known")

    def _check_key_name(self, config: McpConfig, name: str, server: McpServerConfig) -> None:
        variable = server.auth.api_key_env
        if variable is None:
            return
        try:
            reserved = self._reserved_names()
        except ConfigurationError as err:
            raise SettingsRefusedError(("api_key_env", str(err))) from err
        if variable in reserved:
            raise SettingsRefusedError(("api_key_env", "variable_of_nexus"))
        others = (other for key, other in config.servers.items() if key != name)
        if any(other.auth.api_key_env == variable for other in others):
            raise SettingsRefusedError(("api_key_env", "variable_of_another_server"))

    def _write(self, original: bytes | None, change: _Change) -> _Active:
        """Replace the file, and return what is active from now on."""
        path = self._path.resolve()
        content = _edit(original, change).encode()
        try:
            config = self._check(content) if change.needs_check else parse_mcp_config(content)
            with temporary_copy(path, content) as copy:
                if self._read() != original:
                    raise SettingsConflictError
                if original is not None:
                    write_backup(path, original)
                os.replace(copy, path)
        except ConfigurationError as err:
            raise _refuse(err) from err
        except OSError as err:
            # Its message has the path.
            reason = f"the file cannot be written: {type(err).__name__}"
            raise SettingsRefusedError(("", reason)) from None
        self._look_up_keys(config)
        return _Active(_identify(content), config)


async def _finish(work: Coroutine[Any, Any, None]) -> None:
    await asyncio.shield(asyncio.create_task(work))


def _identify(content: bytes | None) -> str | None:
    return None if content is None else identify(content)


def _refuse(error: ConfigurationError) -> SettingsRefusedError:
    return SettingsRefusedError(*(error.problems or (("", str(error)),)))


def _find(config: McpConfig, name: str) -> McpServerConfig:
    if name not in config.servers:
        raise UnknownServerError
    return config.servers[name]


def _associate(server: McpServerConfig) -> Association:
    return Association(str(server.url), server.auth.type, server.auth.api_key_env)


def _find_unconfirmed(config: McpConfig, active: McpConfig) -> tuple[Unconfirmed, ...]:
    """Return the servers of the file whose association needs a person.

    The fingerprint is missing or does not fit; or it fits, but this Nexus knows the server
    with another association, for example because somebody has restored an old file.
    """
    result: list[Unconfirmed] = []
    for name, server in config.servers.items():
        known = active.servers.get(name)
        previous = _associate(known) if known is not None and known.is_confirmed(name) else None
        association = _associate(server)
        if server.is_confirmed(name) and previous in (None, association):
            continue
        result.append(
            Unconfirmed(name, association, previous, server.enabled, len(server.tools.include))
        )
    return tuple(result)


def _find_enabling(
    config: McpConfig, active: McpConfig, unconfirmed: tuple[Unconfirmed, ...]
) -> tuple[Enabling, ...]:
    asked = {entry.name for entry in unconfirmed}
    return tuple(
        Enabling(name, server.origin, server.auth.api_key_env)
        for name, server in config.servers.items()
        if server.enabled
        and name not in asked
        and not (name in active.servers and active.servers[name].enabled)
    )


def _describe_permissions(
    server: McpServerConfig, discovery: Discovery | None
) -> tuple[Permission, ...]:
    def judge(tool: str) -> PermissionState:
        mark = server.tools.fingerprints.get(tool)
        if mark is None or tool not in server.tools.active:
            return "unconfirmed"
        if discovery is None:
            return "permitted"
        found = discovery.find(tool)
        if found is None:
            return "missing"
        return "permitted" if found.definition.fingerprint == mark else "changed"

    def describe(tool: str) -> Permission:
        state = judge(tool)
        return Permission(tool, state, state == "permitted" and tool in server.tools.voice)

    return tuple(describe(tool) for tool in server.tools.include)


def _summarize(discovery: Discovery | None) -> Found | None:
    if discovery is None:
        return None
    return Found(discovery.at, discovery.protocol, len(discovery.tools), len(discovery.skipped))


def _create(entry: ServerEntry) -> McpServerConfig:
    auth: dict[str, object] = {"type": entry.auth}
    if entry.api_key_env is not None:
        auth["api_key_env"] = entry.api_key_env
    values = {
        "url": entry.url,
        "auth": auth,
        "connection_timeout": entry.connection_timeout,
        "request_timeout": entry.request_timeout,
    }
    try:
        return create_mcp_server(values)
    except ConfigurationError as err:
        raise SettingsRefusedError(
            *((path.removeprefix("auth."), reason) for path, reason in err.problems)
        ) from err


def _list_values(server: McpServerConfig) -> dict[str, object]:
    # The address as it was understood, so that the page shows what is really used.
    values = (
        str(server.url),
        server.auth.type,
        server.auth.api_key_env,
        server.connection_timeout,
        server.request_timeout,
    )
    return dict(zip(_FIELDS, values, strict=True))


_TOOL_SECTIONS = ("fingerprints", "credits_per_call")
_SECTIONS = ("auth", "tools", *(f"tools.{name}" for name in _TOOL_SECTIONS))


def _edit(original: bytes | None, change: _Change) -> str:
    """Return the file with ``change``, and everything else as it was."""
    try:
        text = _NEW_FILE if original is None else original.decode()
        expected = tomllib.loads(text)
        for name in change.deleted:
            text = _remove(text, f"servers.{name}", _SECTIONS)
            set_value(expected, f"servers.{name}", None, dict)
        for name in change.withdrawn:
            text = _remove(text, f"servers.{name}.tools", _TOOL_SECTIONS)
            set_value(expected, f"servers.{name}.tools", None, dict)
        document = tomlkit.parse(text)
        for path in _list_removed(change):
            set_value(document, path, None, tomlkit.table)  # Unless it had its own section.
        for name, values in change.values.items():
            for path, value in values.items():
                set_value(expected, f"servers.{name}.{path}", value, dict)
                set_value(document, f"servers.{name}.{path}", value, tomlkit.table)
        for name, tools in change.tools.items():
            # Not by paths, because the name of a tool may have dots.
            expected["servers"][name]["tools"] = {
                key: value for key, value in tools.items() if value or key != "credits_per_call"
            }
            _set_tools(document["servers"][name], tools)  # type: ignore[index]
        text = tomlkit.dumps(document)
        for name, values in change.added.items():
            text = _append(text, name, values)
            for path, value in values.items():
                if value is not None:
                    set_value(expected, f"servers.{name}.{path}", value, dict)
        # The library is trusted with the comments, but not with the values.
        if _without_empty(tomllib.loads(text)) == _without_empty(expected):
            return text
    except (ValueError, TOMLKitError, KeyError, TypeError, AttributeError):
        pass  # Their messages may quote the file.
    raise SettingsRefusedError(("", "the file cannot be changed safely; edit it by hand"))


def _set_tools(server: Any, tools: Mapping[str, Any]) -> None:
    """Keep the comments beside ``tools`` where the library can."""
    if "tools" not in server:
        server["tools"] = tomlkit.table()
    table = server["tools"]
    for name in ("include", "active", "voice"):
        table[name] = tools[name]
    if "fingerprints" in table:
        del table["fingerprints"]
    marks = tomlkit.table()
    for tool, mark in tools["fingerprints"].items():
        marks[tool] = mark
    table["fingerprints"] = marks
    # Only what differs, because somebody may have written why a number is what it is.
    credits = tools["credits_per_call"]
    if not credits:
        if "credits_per_call" in table:
            del table["credits_per_call"]
        return
    if "credits_per_call" not in table:
        table["credits_per_call"] = tomlkit.table()
    own = table["credits_per_call"]
    for tool in [known for known in own if known not in credits]:
        del own[tool]
    for tool, number in credits.items():
        if own.get(tool) != number:
            own[tool] = number


def _list_removed(change: _Change) -> Iterable[str]:
    yield from (f"servers.{name}" for name in change.deleted)
    yield from (f"servers.{name}.tools" for name in change.withdrawn)


def _remove(text: str, section: str, parts: tuple[str, ...]) -> str:
    for name in (section, *(f"{section}.{part}" for part in parts)):
        text = remove_section(text, name)
    return text


def _append(text: str, name: str, values: Mapping[str, object]) -> str:
    """Add a server at the end, where it changes nothing before it."""
    sections: dict[str, list[str]] = {f"servers.{name}": [], f"servers.{name}.auth": []}
    for path, value in values.items():
        if value is None:
            continue
        *parts, key = path.split(".")
        section = ".".join(("servers", name, *parts))
        sections[section].append(f"{key} = {tomlkit.item(value).as_string()}")
    blocks = [f"\n[{section}]\n" + "\n".join(lines) + "\n" for section, lines in sections.items()]
    return (text if not text or text.endswith("\n") else f"{text}\n") + "".join(blocks)


def _without_empty(document: dict[str, Any]) -> dict[str, Any]:
    """An empty table of servers and none mean the same, and removing may leave either."""
    if document.get("servers"):
        return document
    return {name: value for name, value in document.items() if name != "servers"}


@dataclass(frozen=True, slots=True)
class _AgentTool:
    """A permitted tool as a model gets it. It is called in the same way as in the Lab.

    The model sees only the arguments that the tool requires. The others are often many, and
    may cost more or bring more than a small model can read. The server uses its defaults.
    """

    _tool: Tool
    _may_call: Callable[[], bool]
    _get_credits: Callable[[], float | None]

    @property
    def configured_credits(self) -> float | None:
        return self._get_credits()

    @property
    def definition(self) -> ToolDefinition:
        whole = self._tool.definition
        properties, required = _read_arguments(whole.input_schema)
        if not required:
            return whole
        needed = {name: properties[name] for name in required if name in properties}
        return replace(whole, input_schema={**whole.input_schema, "properties": needed})

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult:
        # Somebody may have withdrawn the permission since the run began. It is asked again right
        # before the call leaves, but without it there is no reason for any contact.
        if not self._may_call():
            raise ToolError("not_authorized")
        _, required = _read_arguments(self._tool.definition.input_schema)
        extra = [name for name in arguments if name not in required] if required else []
        if extra:
            # Without the names, which are of the model.
            raise ToolError("invalid_arguments", (("an argument", "is not known"),))
        return await self._tool.execute(arguments)


def _read_arguments(schema: Mapping[str, object]) -> tuple[Mapping[str, object], list[str]]:
    properties, required = schema.get("properties"), schema.get("required")
    return (
        cast(dict[str, object], properties) if isinstance(properties, dict) else {},
        cast(list[str], required) if isinstance(required, list) else [],
    )
