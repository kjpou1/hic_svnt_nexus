"""Provider for Ollama's native chat API."""

import asyncio
import json
import re
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import cast
from uuid import uuid4

import httpx
from pydantic import ValidationError

from hic_svnt_nexus.core.config import InferenceProfile, OllamaOptions
from hic_svnt_nexus.harness.inference import (
    CompletionReason,
    InferenceError,
    InferenceErrorCode,
    InferenceEvent,
    InferenceFinished,
    InferenceRequest,
    InferenceStarted,
    InferenceTimings,
    Message,
    TextDelta,
    TokenUsage,
    ToolCall,
)
from hic_svnt_nexus.harness.tools.contract import ToolDefinition
from hic_svnt_nexus.inference.client import discard_http_logs
from hic_svnt_nexus.inference.exchange import close_after_failure, limit_step, now, raw_body
from hic_svnt_nexus.inference.protocols.ndjson import NdjsonError, parse_object, read_ndjson

# Provisional: a safety limit, not based on the records that Ollama really sends.
_MAX_RECORD_BYTES = 1024 * 1024
# How much of an error body is kept. The size of the chunks that arrive is up to HTTPX.
_MAX_ERROR_BYTES = 4096
_COMPLETION_REASONS: dict[str, CompletionReason] = {"stop": "stop", "length": "length"}
_STATUS_ERRORS: dict[int, InferenceErrorCode] = {
    400: "invalid_request",
    401: "authentication_failed",
    403: "authentication_failed",
    408: "unavailable",
    413: "invalid_request",
    422: "invalid_request",
    429: "rate_limited",
    502: "unavailable",
    503: "unavailable",
    504: "unavailable",
}
# Halves of a character, which cannot be encoded as UTF-8.
_SURROGATES = re.compile(r"[\ud800-\udfff]")
# Recorded in Teachable Moment 03: {"error":"model 'name' not found"}
_MISSING_MODEL = re.compile(r"""model (['"]).+\1 not found""")


class OllamaProvider:
    """An ``InferenceProvider`` for the model of one ``ollama_native`` profile.

    ``client`` is shared and stays open; its owner closes it, and decides about
    proxies and all network timeouts except for reading, which the profile sets.
    Create it with ``trust_env=False``, because a proxy from the environment could
    carry even loopback traffic elsewhere. Allow it at least as many connections as
    the profile allows generations; otherwise, admitted requests wait for one.
    Redirects are never followed, whatever the client's default is.

    Use a provider from one event loop only.
    """

    def __init__(self, client: httpx.AsyncClient, profile: InferenceProfile) -> None:
        # Used from here on: a copy may hold values that validation converts, such as "4".
        profile, self._options = self.check(profile)
        assert profile.model is not None
        discard_http_logs()  # Also if the client was created elsewhere.
        self._client = client
        self._provider = profile.provider
        self._model = profile.model
        self._url = f"{str(profile.base_url).rstrip('/')}/api/chat"
        self._network_timeouts = httpx.Timeout(
            connect=client.timeout.connect,
            read=profile.read_timeout,
            write=client.timeout.write,
            pool=client.timeout.pool,
        )
        self._overall_timeout = profile.overall_timeout
        self._cleanup_timeout = profile.cleanup_timeout
        self._max_active = profile.max_concurrent_generations
        self._active = 0

    @staticmethod
    def check(profile: InferenceProfile) -> tuple[InferenceProfile, OllamaOptions]:
        """Return the profile and its options if they can be used, or raise ``ValueError``."""
        # Repeats rules of the configuration, because copying a profile skips them.
        if profile.adapter != "ollama_native":
            raise ValueError("the profile is not for the ollama_native adapter")
        if profile.api_key_env is not None:
            # Refused rather than ignored: requests would silently lack the key.
            raise ValueError("credentials are not supported by the ollama_native adapter")
        options = _check_options(profile.ollama_options)
        profile = _check_profile(profile)
        if profile.model is None:
            raise ValueError("the profile needs a model")
        return profile, options

    async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
        """Run one invocation; see ``InferenceProvider``.

        Nothing is limited while the consumer holds an event: the deadline goes on,
        but is noticed only at the next step. Until then, the invocation keeps its
        connection and its place in the admission limit.
        """
        # No await between the check and the change, so no other task can interfere.
        if self._active >= self._max_active:
            raise InferenceError("busy")
        self._active += 1
        try:
            deadline = now() + self._overall_timeout
            http_request = self._client.build_request(
                "POST",
                self._url,
                json=_build_payload(self._model, request, self._options),
                # Decompression could buffer text, or turn a small chunk into a huge one.
                headers={"Accept-Encoding": "identity"},
                timeout=self._network_timeouts,
            )
            # Credentials are refused by ``check``, so the body has none of ours.
            yield InferenceStarted(self._provider, self._model, http_request.content)

            finished: InferenceFinished | None = None
            failure: InferenceErrorCode | None = None
            response: httpx.Response | None = None
            try:
                try:
                    # May fail after the response has arrived, which must be closed then.
                    async with limit_step(deadline, self._cleanup_timeout):
                        response = await self._client.send(
                            http_request, stream=True, follow_redirects=False
                        )
                    if response.status_code != 200:
                        async with limit_step(deadline, self._cleanup_timeout):
                            code = await _describe_failure(response)
                        raise InferenceError(code)
                    async with aclosing(
                        read_ndjson(raw_body(response), max_record_bytes=_MAX_RECORD_BYTES)
                    ) as records:
                        while True:
                            # Left before any yield; the next step gets a new one.
                            async with limit_step(deadline, self._cleanup_timeout):
                                record = await anext(records, None)
                            if record is None:
                                break
                            if finished is not None:
                                raise InferenceError("invalid_response")
                            text, calls, finished = _interpret(record, bool(request.tools))
                            if text:
                                yield TextDelta(text)
                            for call in calls:
                                yield call
                    if finished is None:
                        raise InferenceError("invalid_response")
                except BaseException:
                    if response is not None:
                        await close_after_failure(response, self._cleanup_timeout)
                    raise
                async with asyncio.timeout(self._cleanup_timeout):
                    await response.aclose()
                # Closing may take longer than the deadline, but success may not.
                if now() >= deadline:
                    raise TimeoutError
            except NdjsonError:
                failure = "invalid_response"
            except (TimeoutError, httpx.TimeoutException):
                failure = "timeout"
            except (OSError, httpx.NetworkError, httpx.ProxyError, httpx.RemoteProtocolError):
                # HTTPX does not translate errors while closing, hence OSError.
                failure = "unavailable"
            # Raised outside the handlers, because the original errors hold the request.
            if failure is not None:
                raise InferenceError(failure)
            assert finished is not None  # Checked before the response was closed.
        finally:
            self._active -= 1
        yield finished


def _check_profile(profile: InferenceProfile) -> InferenceProfile:
    """Return a valid profile. Copying one skips validation."""
    try:
        return InferenceProfile.model_validate(dict(profile))
    except ValidationError:
        pass  # Raised below, without the original error, which holds the values.
    raise ValueError("the profile must be a valid InferenceProfile")


def _check_options(options: object) -> OllamaOptions:
    """Return valid options. Copying a profile or its options skips validation."""
    if options is None:
        return OllamaOptions()
    if isinstance(options, OllamaOptions):
        try:
            return OllamaOptions.model_validate(dict(options))
        except ValidationError:
            pass  # Raised below, without the original error, which holds the values.
    raise ValueError("ollama_options must be valid OllamaOptions")


async def _describe_failure(response: httpx.Response) -> InferenceErrorCode:
    status = response.status_code
    if status == 404 and await _reports_missing_model(response):
        # Without this report, a wrong path in base_url is just as likely.
        return "model_not_found"
    if status < 400:
        # Such as a redirect, or a success without the promised stream.
        return "unsupported_response"
    return _STATUS_ERRORS.get(status, "provider_error")


async def _reports_missing_model(response: httpx.Response) -> bool:
    """Whether the body is Ollama's report of a missing model. Its text goes no further."""
    body = bytearray()
    try:
        async for chunk in raw_body(response):
            if len(body) + len(chunk) > _MAX_ERROR_BYTES:
                return False
            body += chunk
        # As strict as for records: a repeated key would leave open what was reported.
        error = parse_object(body).get("error")
    except httpx.TimeoutException:
        raise  # Like the deadline, a silent service is a timeout whatever the status is.
    except (httpx.TransportError, NdjsonError):
        return False
    return isinstance(error, str) and _MISSING_MODEL.match(error) is not None


def _interpret(
    record: dict[str, object], has_tools: bool
) -> tuple[str, list[ToolCall], InferenceFinished | None]:
    """Return the visible text and the calls of ``record``, and the outcome if it is the last.

    ``has_tools`` says whether the request offered any. Unknown fields are ignored. Raises ``InferenceError`` if the record breaks the
    protocol.
    """
    if "error" in record:
        raise InferenceError("provider_error")
    text, calls = _read_message(record.get("message"), has_tools)
    done, reason = record.get("done"), record.get("done_reason")
    if done is True and isinstance(reason, str) and reason:
        if reason not in _COMPLETION_REASONS:
            raise InferenceError("unsupported_response")
        return text, calls, _read_outcome(record, _COMPLETION_REASONS[reason])
    if done is False and reason in (None, ""):
        return text, calls, None
    # Neither clearly the end nor clearly not.
    raise InferenceError("invalid_response")


def _read_message(message: object, has_tools: bool) -> tuple[str, list[ToolCall]]:
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise InferenceError("invalid_response")
    # Both are optional, and null means absent.
    thinking, tool_calls = message.get("thinking"), message.get("tool_calls")
    if thinking is not None and not isinstance(thinking, str):
        raise InferenceError("invalid_response")
    if tool_calls is not None and not _is_list_of_objects(tool_calls):
        raise InferenceError("invalid_response")
    if tool_calls and not has_tools:
        # Never requested. Ignoring them could make a request for a tool look like an answer.
        raise InferenceError("unsupported_response")
    # Thinking is dropped here, so a record with thinking may have no visible text.
    text = message.get("content", None if thinking is None else "")
    if not isinstance(text, str) or _SURROGATES.search(text):
        raise InferenceError("invalid_response")
    return text, [_read_tool_call(call) for call in cast(list[dict[str, object]], tool_calls or [])]


def _read_tool_call(call: dict[str, object]) -> ToolCall:
    """Return one call, which Ollama sends whole. Whether it makes sense is not checked."""
    function, id = call.get("function"), call.get("id")
    if not isinstance(function, dict) or not (id is None or isinstance(id, str)):
        raise InferenceError("invalid_response")
    parts = cast(dict[str, object], function)
    name, arguments = parts.get("name"), parts.get("arguments")
    if not isinstance(name, str) or not name or not isinstance(arguments, dict):
        raise InferenceError("invalid_response")
    try:
        # It will be sent back, which half a character or an endless number would prevent.
        json.dumps([id, name, arguments], ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, RecursionError):
        is_usable = False
    else:
        is_usable = True
    # Raised outside the handler, because the original error holds the arguments.
    if not is_usable:
        raise InferenceError("invalid_response")
    # Older versions of Ollama send no id.
    return ToolCall(id or f"call_{uuid4().hex}", name, cast(dict[str, object], arguments))


def _is_list_of_objects(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, dict) for item in value)


def _read_outcome(record: dict[str, object], reason: CompletionReason) -> InferenceFinished:
    input_tokens = _read_count(record, "prompt_eval_count")
    cached = _read_count(record, "prompt_eval_cached_count")
    if input_tokens is not None and cached is not None and cached > input_tokens:
        cached = None
    return InferenceFinished(
        reason,
        TokenUsage(input_tokens, _read_count(record, "eval_count"), cached),
        InferenceTimings(
            total_seconds=_read_seconds(record, "total_duration"),
            load_seconds=_read_seconds(record, "load_duration"),
            prompt_seconds=_read_seconds(record, "prompt_eval_duration"),
            generation_seconds=_read_seconds(record, "eval_duration"),
        ),
    )


def _read_count(record: dict[str, object], name: str) -> int | None:
    """Return an optional measurement, or ``None`` if it is missing or invalid."""
    value = record.get(name)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return None
    return value


def _read_seconds(record: dict[str, object], name: str) -> float | None:
    nanoseconds = _read_count(record, name)
    try:
        return None if nanoseconds is None else nanoseconds / 1e9
    except OverflowError:
        return None


def _build_payload(
    model: str, request: InferenceRequest, options: OllamaOptions
) -> dict[str, object]:
    """Translate ``request`` into the body of a streaming ``POST /api/chat``.

    Options that are ``None`` are left out, so that the service decides. Zero and
    ``False`` are choices, and are sent.
    """
    generation = request.options
    model_options = {
        "num_predict": generation.max_output_tokens,
        "temperature": generation.temperature,
        "seed": generation.seed,
        "presence_penalty": generation.presence_penalty,
        "num_ctx": options.num_ctx,
    }
    payload: dict[str, object] = {
        "model": model,
        "messages": _build_messages(request.messages),
        "stream": True,
        "options": {name: value for name, value in model_options.items() if value is not None},
    }
    # Not one of the model options: Ollama expects it at the top level.
    if options.think is not None:
        payload["think"] = options.think
    if request.answer_schema is not None:
        payload["format"] = request.answer_schema
    if request.tools:
        payload["tools"] = [_build_tool(tool) for tool in request.tools]
    return payload


def _build_tool(tool: ToolDefinition) -> dict[str, object]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.input_schema,
        },
    }


def _build_messages(messages: tuple[Message, ...]) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    names: dict[str, str] = {}
    for message in messages:
        entry: dict[str, object] = {"role": message.role, "content": message.content}
        if message.tool_calls:
            names = {call.id: call.name for call in message.tool_calls}
            entry["tool_calls"] = [
                {
                    "id": call.id,
                    "function": {"index": index, "name": call.name, "arguments": call.arguments},
                }
                for index, call in enumerate(message.tool_calls)
            ]
        if message.tool_call_id is not None:
            # Documented is the name, together with the order. The id is in the source of Ollama.
            entry["tool_name"] = names[message.tool_call_id]
            entry["tool_call_id"] = message.tool_call_id
        result.append(entry)
    return result
