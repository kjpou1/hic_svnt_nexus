"""The only module that uses the MCP library. Imported at the first contact, and not before."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from importlib.metadata import version
from typing import Any

import httpx2
from mcp import Client, ConnectionClosedError, Implementation, MCPError, RequestTimeoutError
from mcp.client.streamable_http import streamable_http_client
from mcp_types import PARSE_ERROR, CallToolResult, TextContent
from pydantic import SecretStr, ValidationError

from hic_svnt_nexus.harness.tools.contract import ToolResult
from hic_svnt_nexus.integrations.mcp.contact import (
    AccessDeniedError,
    ContactError,
    ContactErrorCode,
    Gate,
    RemoteTool,
    ServerAccess,
    Step,
)
from hic_svnt_nexus.integrations.mcp.transport import MAX_ANSWER_BYTES, create_http_client

_LOGGER = logging.getLogger(__name__)

MAX_PAGES = 20
MAX_TOOLS = 200
MAX_TEXT = 200_000
_REMOVED = "[secret removed]"


class Session:
    """An open connection to one server."""

    def __init__(self, client: Client, access: ServerAccess, gate: Gate) -> None:
        self._client = client
        self._key = access.key
        self._gate = gate
        self.step: Step = "list"

    @property
    def protocol(self) -> str:
        return self._client.protocol_version

    async def list_tools(self) -> list[RemoteTool]:
        """Return all tools, or raise: an incomplete list would look like a complete one."""
        self.step = "list"
        tools: list[RemoteTool] = []
        cursor: str | None = None
        for _ in range(MAX_PAGES):
            page = await self._client.list_tools(cursor=cursor, cache_mode="bypass")
            for tool in page.tools:
                claims = tool.annotations.model_dump(exclude_none=True) if tool.annotations else {}
                tools.append(
                    RemoteTool(
                        tool.name,
                        tool.description or "",
                        tool.input_schema,
                        {name: value for name, value in claims.items() if isinstance(value, bool)},
                    )
                )
            cursor = page.next_cursor
            if len(tools) > MAX_TOOLS:
                break
            if cursor is None:
                return tools
        raise ContactError("too_large", "list")

    async def call(self, name: str, arguments: Mapping[str, object]) -> ToolResult:
        """Call a tool once. The library would repeat some calls, but not in this way."""
        self.step = "call"
        # Without ``allow_input_required``, a question of the server is an error.
        result = await self._client.session.call_tool(name, dict(arguments))
        return _convert(result, self._key)


@asynccontextmanager
async def connect(
    access: ServerAccess, gate: Gate, transport: httpx2.AsyncBaseTransport | None = None
) -> AsyncGenerator[Session]:
    """Open a connection for one action. Raises ``ContactError`` for everything that fails.

    The limits of the entry apply: one until the protocol is agreed, and one for the rest.
    """
    config = access.config
    step: Step = "connect"
    session: Session | None = None
    # The library puts what is raised within a connection into groups.
    original: BaseException | None = None
    try:
        async with AsyncExitStack() as stack:
            try:
                async with asyncio.timeout(config.connection_timeout):
                    http = await stack.enter_async_context(
                        create_http_client(str(config.url), access.key, gate, transport)
                    )
                    client = await stack.enter_async_context(
                        Client(
                            streamable_http_client(
                                str(config.url),
                                http_client=http,
                                max_sse_event_size=MAX_ANSWER_BYTES,
                                keep_open_on_network_error=True,
                            ),
                            client_info=Implementation(
                                name="hic-svnt-nexus", version=version("hic-svnt-nexus")
                            ),
                            cache=None,
                            # It would load and run more of the schemas of the server.
                            validate_tool_results=False,
                        )
                    )
                session = Session(client, access, gate)
                async with asyncio.timeout(config.request_timeout):
                    yield session
            except BaseException as err:
                original = err
                # The library would still say goodbye to the server.
                gate.close()
                raise
    except Exception as err:  # noqa: BLE001 - of a library, which raises many kinds
        cause = original if isinstance(original, Exception) else err
        if isinstance(cause, (ContactError, AccessDeniedError)):
            raise cause from None
        if gate.call_refused:
            raise AccessDeniedError("not_permitted") from None
        step = session.step if session else step
        code = _classify(cause, gate, step)
        # Its message may quote the server.
        _LOGGER.debug("Contact failed at %s: %s, %s", step, code, type(cause).__name__)
        raise ContactError(code, step, gate.elsewhere) from None


def _classify(error: Exception, gate: Gate, step: Step) -> ContactErrorCode:
    if gate.problem == "redirected":
        return "redirected"
    status = gate.call_status if step == "call" else gate.status
    if status in (401, 403):
        return "unauthenticated"
    if gate.call_sent and step == "call":
        if gate.problem is not None:
            return "too_large" if gate.problem == "too_large" else "invalid_response"
        if status in (None, 202) or status >= 500 or not _is_answer(error):
            return "outcome_unknown"
        return "rejected" if _is_refusal(error) else "invalid_response"
    if isinstance(error, TimeoutError):
        return "timeout"
    if gate.problem is not None:
        return "too_large" if gate.problem == "too_large" else "invalid_response"
    if status is None or status >= 500:
        return "unavailable"
    # 202 means that no answer will come, and the library makes an error of that.
    return "rejected" if _is_refusal(error) and status != 202 else "invalid_response"


def _is_refusal(error: Exception) -> bool:
    """Whether the server itself has answered with an error of the protocol."""
    local = isinstance(error, (RequestTimeoutError, ConnectionClosedError))
    return isinstance(error, MCPError) and not local and error.code != PARSE_ERROR


def _is_answer(error: Exception) -> bool:
    """Whether an answer came, usable or not. A question of the server is a ``RuntimeError``."""
    if isinstance(error, MCPError):
        return not isinstance(error, (RequestTimeoutError, ConnectionClosedError))
    return isinstance(error, (ValidationError, RuntimeError))


def _convert(result: CallToolResult, key: SecretStr | None) -> ToolResult:
    secret = key.get_secret_value() if key else None
    text = "\n".join(part.text for part in result.content if isinstance(part, TextContent))
    text = remove_secret(text, secret)
    structured = remove_secret(result.structured_content, secret)
    return ToolResult(
        text=text[:MAX_TEXT],
        is_error=result.is_error,
        structured=structured if isinstance(structured, dict) else None,
        omitted=tuple(p.type for p in result.content if not isinstance(p, TextContent)),
        truncated=len(text) > MAX_TEXT,
        raw=remove_secret(result.model_dump(mode="json", by_alias=True, exclude_none=True), secret),
    )


def remove_secret(value: Any, secret: str | None) -> Any:
    """Return ``value`` without the key of the server, which may repeat it in an answer."""
    if not secret:
        return value
    if isinstance(value, str):
        return value.replace(secret, _REMOVED)
    if isinstance(value, dict):
        return {remove_secret(k, secret): remove_secret(v, secret) for k, v in value.items()}
    if isinstance(value, list):
        return [remove_secret(item, secret) for item in value]
    return value
