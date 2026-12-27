"""Provider for Ollama's native chat API.

Not connected to the application yet: it has no admission limit and no overall
deadline.
"""

import logging
import re
from collections.abc import AsyncGenerator
from contextlib import aclosing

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
    TextDelta,
    TokenUsage,
)
from hic_svnt_nexus.inference.protocols.ndjson import NdjsonError, parse_object, read_ndjson

_LOGGER = logging.getLogger(__name__)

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
    proxies and network timeouts. Create it with ``trust_env=False``, because a
    proxy from the environment could carry even loopback traffic elsewhere.
    Redirects are never followed, whatever the client's default is.
    """

    def __init__(self, client: httpx.AsyncClient, profile: InferenceProfile) -> None:
        # Repeats rules of the configuration, because copying a profile skips them.
        if profile.adapter != "ollama_native":
            raise ValueError("the profile is not for the ollama_native adapter")
        if profile.model is None:
            raise ValueError("the profile needs a model")
        if profile.api_key_env is not None:
            # Refused rather than ignored: requests would silently lack the key.
            raise ValueError("credentials are not supported by the ollama_native adapter")
        self._client = client
        self._provider = profile.provider
        self._model = profile.model
        self._options = _check_options(profile.ollama_options)
        self._url = f"{str(profile.base_url).rstrip('/')}/api/chat"

    async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
        """Run one invocation; see ``InferenceProvider``."""
        http_request = self._client.build_request(
            "POST",
            self._url,
            json=_build_payload(self._model, request, self._options),
            # Decompression could buffer text, or turn a small chunk into a huge one.
            headers={"Accept-Encoding": "identity"},
        )
        yield InferenceStarted(self._provider, self._model)

        finished: InferenceFinished | None = None
        failure: InferenceErrorCode | None = None
        try:
            response = await self._client.send(http_request, stream=True, follow_redirects=False)
            try:
                if response.status_code != 200:
                    raise InferenceError(await _describe_failure(response))
                # Without a chunk size, because HTTPX would hold text back to fill chunks.
                chunks = response.aiter_raw()
                async with aclosing(
                    read_ndjson(chunks, max_record_bytes=_MAX_RECORD_BYTES)
                ) as records:
                    async for record in records:
                        if finished is not None:
                            raise InferenceError("invalid_response")
                        text, finished = _interpret(record)
                        if text:
                            yield TextDelta(text)
            except BaseException:
                await _close_after_failure(response)
                raise
            await response.aclose()
        except NdjsonError:
            failure = "invalid_response"
        except httpx.TimeoutException:
            failure = "timeout"
        except (httpx.NetworkError, httpx.ProxyError, httpx.RemoteProtocolError):
            failure = "unavailable"
        # Raised outside the handlers, because the original errors hold the request.
        if failure is not None:
            raise InferenceError(failure)
        if finished is None:
            raise InferenceError("invalid_response")
        yield finished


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


async def _close_after_failure(response: httpx.Response) -> None:
    """Close ``response`` without replacing the error or cancellation being handled."""
    try:
        await response.aclose()
    except Exception as error:  # noqa: BLE001 -- any would replace the first one
        _LOGGER.warning("closing a response failed: %s", type(error).__name__)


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
        async for chunk in response.aiter_raw():
            if len(body) + len(chunk) > _MAX_ERROR_BYTES:
                return False
            body += chunk
        # As strict as for records: a repeated key would leave open what was reported.
        error = parse_object(body).get("error")
    except (httpx.TransportError, NdjsonError):
        return False
    return isinstance(error, str) and _MISSING_MODEL.match(error) is not None


def _interpret(record: dict[str, object]) -> tuple[str, InferenceFinished | None]:
    """Return the visible text of ``record``, and the outcome if it is the terminal one.

    Unknown fields are ignored. Raises ``InferenceError`` if the record breaks the
    protocol.
    """
    if "error" in record:
        raise InferenceError("provider_error")
    text = _read_text(record.get("message"))
    done, reason = record.get("done"), record.get("done_reason")
    if done is True and isinstance(reason, str) and reason:
        if reason not in _COMPLETION_REASONS:
            raise InferenceError("unsupported_response")
        return text, _read_outcome(record, _COMPLETION_REASONS[reason])
    if done is False and reason in (None, ""):
        return text, None
    # Neither clearly the end nor clearly not.
    raise InferenceError("invalid_response")


def _read_text(message: object) -> str:
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise InferenceError("invalid_response")
    # Both are optional, and null means absent.
    thinking, tool_calls = message.get("thinking"), message.get("tool_calls")
    if thinking is not None and not isinstance(thinking, str):
        raise InferenceError("invalid_response")
    if tool_calls is not None and not _is_list_of_objects(tool_calls):
        raise InferenceError("invalid_response")
    if tool_calls:
        # Never requested. Ignoring them could make a request for a tool look like an answer.
        raise InferenceError("unsupported_response")
    # Thinking is dropped here, so a record with thinking may have no visible text.
    text = message.get("content", None if thinking is None else "")
    if not isinstance(text, str) or _SURROGATES.search(text):
        raise InferenceError("invalid_response")
    return text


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
        "num_ctx": options.num_ctx,
    }
    payload: dict[str, object] = {
        "model": model,
        "messages": [
            {"role": message.role, "content": message.content} for message in request.messages
        ],
        "stream": True,
        "options": {name: value for name, value in model_options.items() if value is not None},
    }
    # Not one of the model options: Ollama expects it at the top level.
    if options.think is not None:
        payload["think"] = options.think
    return payload
