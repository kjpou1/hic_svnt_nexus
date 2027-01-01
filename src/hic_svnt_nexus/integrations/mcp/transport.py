"""The last point before the network for MCP; see decision 4 of ADR 0015.

Here the key is added, and only for the origin that was configured. The MCP library works above
this, and never has the key.
"""

import json
import logging
from collections.abc import AsyncIterator
from functools import lru_cache
from http.cookiejar import CookieJar, DefaultCookiePolicy
from ssl import SSLContext

import httpx2
from pydantic import SecretStr

from hic_svnt_nexus.integrations.mcp.contact import Gate

# Enough for the results of a search, and too little to fill the memory.
MAX_ANSWER_BYTES = 2 * 1024 * 1024
_NOT_CONNECTED = (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout)
# Each one is named, because the filters of a logger do not apply to its children. A test
# compares this with the installed versions.
LOGGERS = (
    "client",
    "httpx2",
    "httpcore2",
    "httpcore2.connection",
    "httpcore2.http11",
    "httpcore2.http2",
    "httpcore2.proxy",
    "httpcore2.socks",
    "mcp.client.auth.oauth2",
    "mcp.client.caching",
    "mcp.client.client",
    "mcp.client.oauth",
    "mcp.client.session_group",
    "mcp.client.sse",
    "mcp.client.stdio",
    "mcp.client.streamable_http",
    "mcp.shared._middleware",
    "mcp.shared.direct_dispatcher",
    "mcp.shared.dispatcher",
    "mcp.shared.jsonrpc_dispatcher",
    "mcp.shared.tool_name_validation",
)


def discard_logs() -> None:
    """Keep the logs of the libraries out of ours, for the whole process.

    They write complete messages at DEBUG, with arguments and results, and addresses at other
    levels. Like ``discard_http_logs`` for inference, this is permanent and may be repeated.
    """
    for name in LOGGERS:
        logging.getLogger(name).addFilter(_discard)


def _discard(record: logging.LogRecord) -> bool:
    return False


def create_http_client(
    url: str, key: SecretStr | None, gate: Gate, inner: httpx2.AsyncBaseTransport | None = None
) -> httpx2.AsyncClient:
    """Return a client for one contact with ``url``. Whoever calls this must close it."""
    discard_logs()
    transport = inner or httpx2.AsyncHTTPTransport(verify=_create_context(), trust_env=False)
    return httpx2.AsyncClient(
        transport=BoundTransport(transport, httpx2.URL(url), key, gate),
        # No proxies from the environment, and no cookies.
        trust_env=False,
        cookies=CookieJar(DefaultCookiePolicy(allowed_domains=[])),
        # The contact as a whole has a deadline.
        timeout=None,
        max_redirects=3,
    )


@lru_cache(maxsize=1)
def _create_context() -> SSLContext:
    return httpx2.create_ssl_context(trust_env=False)


def describe_origin(url: httpx2.URL) -> str:
    """Scheme, host and port in ASCII, so that no foreign letter looks like a known one."""
    port = "" if url.port is None else f":{url.port}"
    return f"{url.scheme}://{url.raw_host.decode('ascii', 'replace')}{port}"[:300]


class BoundTransport(httpx2.AsyncBaseTransport):
    """Sends requests to one origin only, adds the key, and limits the answers."""

    def __init__(
        self, inner: httpx2.AsyncBaseTransport, url: httpx2.URL, key: SecretStr | None, gate: Gate
    ) -> None:
        self._inner = inner
        self._origin = describe_origin(url)
        self._key = key
        self._gate = gate

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        gate = self._gate
        if gate.is_closed:
            raise httpx2.ConnectError("the contact has ended", request=request)
        if describe_origin(request.url) != self._origin:
            self._note_elsewhere(request.url)
            raise httpx2.ConnectError("another origin", request=request)
        is_message = request.method == "POST"
        is_call = is_message and _is_call(request)
        if is_call:
            if gate.may_call is not None and not gate.may_call():
                gate.call_refused = True
                raise httpx2.ConnectError("no longer permitted", request=request)
            gate.call_sent = True
        try:
            # Nothing is awaited between the checks above and the hand-over to the network.
            response = await self._inner.handle_async_request(self._sign(request))
        except _NOT_CONNECTED:
            if is_call:
                gate.call_sent = False
            raise
        if is_message:
            gate.status = response.status_code
        if is_call:
            gate.call_status = response.status_code
        location = response.headers.get("location")
        if location is not None and 300 <= response.status_code < 400:
            try:
                target = request.url.join(location)
            except httpx2.InvalidURL:
                target = None
            if target is not None and describe_origin(target) != self._origin:
                self._note_elsewhere(target)
        if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
            # A small compressed answer can be endless.
            gate.problem = "encoded"
            await response.aclose()
            raise httpx2.ReadError("a compressed answer", request=request)
        return httpx2.Response(
            response.status_code,
            headers=response.headers,
            stream=_LimitedStream(response, request, gate),
            extensions=response.extensions,
        )

    def _sign(self, request: httpx2.Request) -> httpx2.Request:
        """Return a copy with the key. The library keeps the original, which has none."""
        headers = httpx2.Headers(request.headers)
        for name in ("authorization", "cookie"):
            if name in headers:
                del headers[name]
        headers["accept-encoding"] = "identity"
        if self._key is not None:
            headers["authorization"] = f"Bearer {self._key.get_secret_value()}"
        return httpx2.Request(
            request.method,
            request.url,
            headers=headers,
            stream=request.stream,
            extensions=request.extensions,
        )

    def _note_elsewhere(self, url: httpx2.URL) -> None:
        self._gate.problem = "redirected"
        self._gate.elsewhere = describe_origin(url)

    async def aclose(self) -> None:
        await self._inner.aclose()


class _LimitedStream(httpx2.AsyncByteStream):
    def __init__(self, response: httpx2.Response, request: httpx2.Request, gate: Gate) -> None:
        self._response = response
        self._request = request
        self._gate = gate

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for piece in self._response.aiter_raw():
            size += len(piece)
            if size > MAX_ANSWER_BYTES:
                self._gate.problem = "too_large"
                raise httpx2.ReadError("too large", request=self._request)
            yield piece

    async def aclose(self) -> None:
        await self._response.aclose()


def _is_call(request: httpx2.Request) -> bool:
    try:
        message = json.loads(request.content)
    except (ValueError, httpx2.RequestNotRead):
        return True  # What cannot be judged is treated as the case with consequences.
    return isinstance(message, dict) and message.get("method") == "tools/call"
