"""Copies one real response while the adapter reads it, and stores the copy."""

import asyncio
import hashlib
import json
import platform
import re
import subprocess
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from hic_svnt_nexus.core.config import InferenceProfile
from hic_svnt_nexus.inference.protocols.ndjson import NdjsonError, parse_object

ROOT = Path(__file__).resolve().parents[1]
# Ignored by Git, like everything in data/.
CAPTURES = ROOT / "data" / "captures"
FORMAT = 1

_MAX_BODY_BYTES = 8 * 1024 * 1024
_MAX_METADATA_BYTES = 1024 * 1024
_MAX_METADATA_SECONDS = 10.0
_RESPONSE_HEADERS = ("content-type", "content-length", "content-encoding", "transfer-encoding")
_REQUEST_FIELDS = ("model", "messages", "stream", "think", "options")
_VERSION = re.compile(r"[0-9A-Za-z.+_-]{1,64}")
_DIGEST = re.compile(r"(sha256:)?[0-9a-f]{12,64}")

# "complete" means that HTTP delivered the whole body, not that the answer is complete.
# "partial": reading failed or was interrupted. "unread": nobody asked for the body,
# as for most HTTP errors. "oversized": more arrived than is kept.
BodyState = Literal["unread", "partial", "complete", "oversized"]


@dataclass
class Recording:
    """What is known about one exchange. Times count from sending the request."""

    request: dict[str, Any] | None = None
    status: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
    body: bytearray = field(default_factory=bytearray)
    pieces: list[tuple[float, int]] = field(default_factory=list)
    state: BodyState = "unread"
    started: float = 0.0

    def add(self, piece: bytes, limit: int) -> None:
        if self.state == "oversized" or len(self.body) + len(piece) > limit:
            self.state = "oversized"
            return
        self.pieces.append((round(time.perf_counter() - self.started, 6), len(piece)))
        self.body += piece


class CapturingTransport(httpx.AsyncBaseTransport):
    """Passes one exchange through ``transport`` unchanged, and keeps a copy.

    Every piece is passed on as soon as it arrives, and nothing is read that the
    client does not ask for. The bytes are those of the body after HTTP's own
    chunked encoding was removed.
    """

    def __init__(
        self, transport: httpx.AsyncBaseTransport, max_body_bytes: int = _MAX_BODY_BYTES
    ) -> None:
        self._transport = transport
        self._max_body_bytes = max_body_bytes
        self.recording = Recording()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        recording = self.recording
        if recording.request is not None:
            raise RuntimeError("a capture holds one request only")
        recording.request = _describe_request(request.content)
        recording.started = time.perf_counter()
        response = await self._transport.handle_async_request(request)
        recording.status = response.status_code
        recording.headers = {
            name: response.headers[name] for name in _RESPONSE_HEADERS if name in response.headers
        }
        assert isinstance(response.stream, httpx.AsyncByteStream)
        response.stream = _CopiedStream(response.stream, recording, self._max_body_bytes)
        return response

    async def aclose(self) -> None:
        await self._transport.aclose()


class _CopiedStream(httpx.AsyncByteStream):
    def __init__(self, stream: httpx.AsyncByteStream, recording: Recording, limit: int) -> None:
        self._stream = stream
        self._recording = recording
        self._limit = limit

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self._recording.state = "partial"
        async for piece in self._stream:
            self._recording.add(piece, self._limit)
            yield piece
        # Not reached after an error, a cancellation or an early stop.
        if self._recording.state == "partial":
            self._recording.state = "complete"

    async def aclose(self) -> None:
        await self._stream.aclose()


def _describe_request(content: bytes) -> dict[str, Any]:
    """The known fields of the body that is sent; of others, only that they exist."""
    payload = json.loads(content)
    known = {name: payload[name] for name in _REQUEST_FIELDS if name in payload}
    if len(known) < len(payload):
        known["other_fields"] = len(payload) - len(known)
    return known


@dataclass(frozen=True)
class ServiceInfo:
    version: str | None = None
    digest: str | None = None


async def read_service_info(client: httpx.AsyncClient, profile: InferenceProfile) -> ServiceInfo:
    """Ask Ollama for its version and the digest of the model; ``None`` means unknown.

    ``client`` must follow the same policies as the one for inference.
    """
    version = await _read_json(client, profile, "/api/version")
    tags = await _read_json(client, profile, "/api/tags")
    models = tags.get("models")
    digest = None
    for entry in models if isinstance(models, list) else []:
        # The service adds this tag to a model without one.
        if isinstance(entry, dict) and entry.get("name") in (
            profile.model,
            f"{profile.model}:latest",
        ):
            digest = entry.get("digest")
    return ServiceInfo(
        _accept(_VERSION, version.get("version")),
        _accept(_DIGEST, digest),
    )


async def _read_json(
    client: httpx.AsyncClient, profile: InferenceProfile, path: str
) -> dict[str, object]:
    url = f"{str(profile.base_url).rstrip('/')}{path}"
    body = bytearray()
    try:
        async with (
            asyncio.timeout(min(_MAX_METADATA_SECONDS, profile.overall_timeout)),
            client.stream(
                "GET", url, headers={"Accept-Encoding": "identity"}, follow_redirects=False
            ) as response,
        ):
            if response.status_code != 200:
                return {}
            async for piece in response.aiter_raw():
                if len(body) + len(piece) > _MAX_METADATA_BYTES:
                    return {}
                body += piece
        return parse_object(body)
    except (httpx.HTTPError, OSError, NdjsonError):  # TimeoutError is an OSError.
        return {}


def _accept(pattern: re.Pattern[str], value: object) -> str | None:
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def read_source() -> dict[str, Any]:
    """The code that runs. Call it before the event loop starts, because it blocks."""
    commit, changes = _git("rev-parse", "HEAD"), _git("status", "--porcelain")
    return {
        "commit": commit,
        "dirty": None if changes is None else changes != "",
        "python": platform.python_version(),
        "httpx": httpx.__version__,
    }


def _git(*arguments: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


def longest_record(body: bytes | bytearray) -> int:
    return max(len(line) for line in body.split(b"\n"))


def save_capture(
    recording: Recording,
    *,
    scenario: str,
    profile: InferenceProfile,
    source: dict[str, Any],
    info: ServiceInfo,
    outcome: dict[str, Any],
    directory: Path = CAPTURES,
) -> Path:
    """Store ``recording`` in a new directory, without endpoint or request headers."""
    now = datetime.now(UTC)
    body = bytes(recording.body)
    metadata = {
        "format": FORMAT,
        "captured_at": now.isoformat(timespec="seconds"),
        "scenario": scenario,
        "source": source,
        "service": {
            "provider": profile.provider,
            "adapter": profile.adapter,
            "model": profile.model,
            "version": info.version,
            "digest": info.digest,
        },
        "limits": {
            "read_timeout": profile.read_timeout,
            "overall_timeout": profile.overall_timeout,
        },
        "request": recording.request,
        "response": {"status": recording.status, "headers": recording.headers},
        "body": {
            "state": recording.state,
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "longest_record": longest_record(body),
            "pieces": recording.pieces,
        },
        "outcome": outcome,
    }
    target = directory / f"{now:%Y%m%dT%H%M%S%fZ}-{scenario}"
    target.mkdir(parents=True)
    (target / "body.ndjson").write_bytes(body)
    (target / "capture.json").write_bytes(encode_json(metadata))
    return target


def encode_json(value: object) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()
