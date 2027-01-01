"""The one way to the tools of MCP servers.

Everybody who wants a tool comes through here: the Settings page to discover them, the Lab to
call one by hand, and later the agent. **None of them has an own way to a server.** They differ
only in who has agreed to a definition: the person who has just read it, or the permission that
was saved. This needs no model, no conversation and no engine.

No server is contacted unless somebody asks for it, and nothing is stored.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from hic_svnt_nexus.core.config import McpConfig
from hic_svnt_nexus.harness.tools.contract import (
    ToolDefinition,
    ToolError,
    ToolResult,
)
from hic_svnt_nexus.integrations.mcp.contact import (
    AccessDeniedError,
    ContactError,
    ContactErrorCode,
    Gate,
    GetAccess,
    RemoteTool,
    ServerAccess,
    Step,
)

_LOGGER = logging.getLogger(__name__)

# How long a change waits for the actions that it has ended. Nothing leaves in this time.
_END_TIMEOUT = 2.0
_MAX_ACTIONS = 8


@dataclass(frozen=True, slots=True)
class DiscoveredTool:
    # As the server calls it.
    name: str
    definition: ToolDefinition
    # What the server says about it. Not to be trusted.
    claims: Mapping[str, bool]


@dataclass(frozen=True, slots=True)
class Discovery:
    """The tools of a server, as they were at one moment."""

    at: datetime
    protocol: str
    tools: tuple[DiscoveredTool, ...]
    # Tools that cannot be offered, with the reason. A name of a wrong form is not repeated.
    skipped: tuple[tuple[str, str], ...]

    def find(self, name: str) -> DiscoveredTool | None:
        return next((tool for tool in self.tools if tool.name == name), None)


@dataclass(frozen=True, slots=True)
class Contact:
    """How the last contact ended. Forgotten when Nexus ends."""

    at: datetime
    seconds: float
    # ``None`` if the server has answered.
    error: ContactErrorCode | None = None
    step: Step | None = None
    elsewhere: str | None = None


@dataclass(slots=True, eq=False)
class _Action:
    """Something that is using a server right now, or is about to."""

    server: str
    is_discovery: bool
    gate: Gate = field(default_factory=Gate)
    # Of the server for which the access was given; ``None`` until then.
    association: str | None = None
    # Kept as soon as it is there: closing the connection may still fail or be ended.
    result: ToolResult | None = None
    is_ended: bool = False


class McpServers:
    """Discovers and calls tools, each with a connection of its own."""

    def __init__(self, get_access: GetAccess) -> None:
        """``get_access`` decides whether a server may be contacted, and is asked each time."""
        self._get_access = get_access
        self._actions: dict[_Action, asyncio.Task[Any]] = {}
        self._discoveries: dict[str, tuple[str, Discovery]] = {}
        self._contacts: dict[str, tuple[str, Contact]] = {}

    # Showing

    def discovery(self, server: str) -> Discovery | None:
        entry = self._discoveries.get(server)
        return entry[1] if entry else None

    def contact(self, server: str) -> Contact | None:
        entry = self._contacts.get(server)
        return entry[1] if entry else None

    # Using

    async def discover(self, server: str) -> Discovery:
        """Ask a server for its tools. Raises ``AccessDeniedError`` or ``ContactError``."""
        if any(action.server == server and action.is_discovery for action in self._actions):
            raise AccessDeniedError("busy")
        return await self._run(_Action(server, is_discovery=True), self._discover)

    def tool(
        self, server: str, name: str, agreed: str, may_call: Callable[[], bool] | None = None
    ) -> "McpTool":
        """Return a tool that can be called, from the last discovery.

        ``agreed`` is the fingerprint of the definition to which somebody has agreed. If the
        server has another one when the tool is called, it is not called. ``may_call`` is asked
        right before the request leaves, for a caller whose permission can be withdrawn.
        """
        discovery = self.discovery(server)
        found = discovery.find(name) if discovery else None
        if found is None:
            raise ToolError("unavailable")
        if found.definition.fingerprint != agreed:
            raise ToolError("definition_changed")
        return McpTool(self, server, found, may_call)

    async def call(
        self,
        server: str,
        tool: DiscoveredTool,
        arguments: Mapping[str, object],
        may_call: Callable[[], bool] | None = None,
    ) -> ToolResult:
        """Check and call. Only for ``McpTool``."""
        # Here, because it takes a moment to import, and nobody needs it at the start.
        from hic_svnt_nexus.integrations.mcp.schemas import find_problems

        problems = await asyncio.to_thread(find_problems, tool.definition.input_schema, arguments)
        if problems:
            raise ToolError("invalid_arguments", problems)
        try:
            return await self._run(
                _Action(server, is_discovery=False, gate=Gate(may_call=may_call)),
                lambda action, access: self._call(action, access, tool, arguments),
            )
        except AccessDeniedError as err:
            code = "disabled" if err.code == "disabled" else "not_authorized"
            raise ToolError(code) from err
        except ContactError as err:
            raise ToolError("unavailable" if err.code == "redirected" else err.code) from err

    async def apply(self, config: McpConfig) -> None:
        """End what ``config`` no longer permits, and forget what it no longer describes.

        When this returns, nothing more is sent for these servers: see ``Gate``.
        """
        ended: list[asyncio.Task[Any]] = []
        for action, task in list(self._actions.items()):
            server = config.servers.get(action.server)
            if (
                server is not None
                and server.enabled
                and server.is_confirmed(action.server)
                # Also ends one that still waits for its access, which may be an old one.
                and server.association == action.association
            ):
                continue
            action.is_ended = True
            action.gate.close()
            task.cancel()
            ended.append(task)
        for known in (self._discoveries, self._contacts):
            for name, (association, _) in list(known.items()):
                server = config.servers.get(name)
                if server is None or server.fingerprint(name) != association:
                    del known[name]
        if ended:
            await asyncio.wait(ended, timeout=_END_TIMEOUT)

    # One action

    async def _run[T](
        self, action: _Action, work: Callable[[_Action, ServerAccess], Awaitable[T]]
    ) -> T:
        """Do ``work`` in a task of its own, so that ``apply`` can end it from outside."""
        if len(self._actions) >= _MAX_ACTIONS:
            raise AccessDeniedError("busy")
        begin = time.monotonic()

        async def perform() -> T:
            access = await self._get_access(action.server)
            action.association = access.config.association
            return await work(action, access)

        # Registered before it asks for access, so that no change can be missed.
        task = asyncio.create_task(perform())
        self._actions[action] = task
        kind = "discovery" if action.is_discovery else "call"
        try:
            # Cancelling this also cancels the task, and waits for it.
            result = await task
        except asyncio.CancelledError:
            if not action.is_ended or _is_cancelled():
                raise
            code = "outcome_unknown" if action.gate.call_sent else "disabled"
            _LOGGER.info("MCP server %s: the %s was ended: %s", action.server, kind, code)
            step: Step = "list" if action.is_discovery else "call"
            raise ContactError(code, step) from None
        except ContactError as err:
            _LOGGER.warning("MCP server %s: the %s failed: %s", action.server, kind, err)
            self._note(action, begin, err)
            raise
        finally:
            del self._actions[action]
        _LOGGER.info(
            "MCP server %s: %s done in %.2f s", action.server, kind, time.monotonic() - begin
        )
        self._note(action, begin)
        return result

    def _note(self, action: _Action, begin: float, error: ContactError | None = None) -> None:
        if action.association is None or action.is_ended:
            return
        contact = Contact(datetime.now(UTC), time.monotonic() - begin)
        if error is not None:
            contact = replace(contact, error=error.code, step=error.step, elsewhere=error.elsewhere)
        self._contacts[action.server] = (action.association, contact)

    async def _discover(self, action: _Action, access: ServerAccess) -> Discovery:
        # Here, because the library takes long to import, and most starts never need it.
        from hic_svnt_nexus.integrations.mcp.client import connect

        async with connect(access, action.gate) as session:
            found = await session.list_tools()
            protocol = session.protocol
        discovery = await asyncio.to_thread(_judge, access, protocol, found)
        if not action.is_ended and action.association is not None:
            # As a whole: an old list stays if a new one is not complete.
            self._discoveries[action.server] = (action.association, discovery)
        return discovery

    async def _call(
        self,
        action: _Action,
        access: ServerAccess,
        tool: DiscoveredTool,
        arguments: Mapping[str, object],
    ) -> ToolResult:
        from hic_svnt_nexus.integrations.mcp.client import connect

        times = [time.monotonic()]
        try:
            async with connect(access, action.gate) as session:
                times.append(time.monotonic())
                found = await session.list_tools()
                same = [remote for remote in found if remote.name == tool.name]
                if len(same) != 1 or _define(access.name, same[0]) != tool.definition:
                    raise ContactError("definition_changed", "list")
                # Again, right before the call: the file may have changed meanwhile, also by
                # another Nexus.
                again = await self._get_access(access.name)
                if again.config.association != access.config.association:
                    raise AccessDeniedError("disabled")
                times.append(time.monotonic())
                result = await session.call(tool.name, arguments)
                times.append(time.monotonic())
                steps = zip(("connect", "compare", "call"), times, times[1:], strict=False)
                timings = {name: end - start for name, start, end in steps}
                action.result = replace(result, timings=timings)
        except ContactError:
            # An answer that is there counts, even if the connection was not closed well.
            if action.result is None:
                raise
        except asyncio.CancelledError:
            # Withholding it after the server was disabled would undo nothing.
            if action.result is None or not action.is_ended:
                raise
        assert action.result is not None
        return action.result


@dataclass(frozen=True, slots=True)
class McpTool:
    """A ``Tool`` of an MCP server. Whoever has it can call it, and needs nothing else."""

    _servers: McpServers
    _server: str
    _tool: DiscoveredTool
    _may_call: Callable[[], bool] | None = None

    @property
    def definition(self) -> ToolDefinition:
        return self._tool.definition

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult:
        return await self._servers.call(self._server, self._tool, arguments, self._may_call)


def _is_cancelled() -> bool:
    """Whether the current task itself was cancelled, and not only what it waits for."""
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


def _define(server: str, tool: RemoteTool) -> ToolDefinition:
    return ToolDefinition(f"{server}__{tool.name}", tool.description, tool.input_schema)


def _judge(access: ServerAccess, protocol: str, found: list[RemoteTool]) -> Discovery:
    from hic_svnt_nexus.integrations.mcp.schemas import find_defect

    secret = access.key.get_secret_value() if access.key else None
    tools: dict[str, DiscoveredTool] = {}
    skipped: list[tuple[str, str]] = []
    for tool in found:
        reason = find_defect(tool, secret)
        if reason is None and tool.name in tools:
            reason = "duplicate"
        if reason is None:
            definition = _define(access.name, tool)
            tools[tool.name] = DiscoveredTool(tool.name, definition, tool.claims)
        else:
            skipped.append(("" if reason in ("name", "contains_key") else tool.name, reason))
    return Discovery(datetime.now(UTC), protocol, tuple(tools.values()), tuple(skipped))
