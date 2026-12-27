"""Replays reviewed responses of a real Ollama through the adapter. No network is used.

``expected.json`` was derived from the bytes without the adapter, and approved by a
person. The scripted tests cover what cannot be captured reliably.
"""

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from itertools import pairwise
from typing import Any

import pytest
from fixtures.inference import check_finished_stream
from fixtures.ollama import Body, Service
from promote_capture import APPROVAL_FILE, FIXTURES, approval_code

from hic_svnt_nexus.core.config import InferenceProfile
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceError,
    InferenceEvent,
    InferenceFinished,
    InferenceRequest,
    InferenceStarted,
    InferenceTimings,
    Message,
    TextDelta,
    TokenUsage,
)

ANSWERS = ["answer", "truncated", "thinking", "thinking-truncated"]
NAMES = [*ANSWERS, "missing-model"]


@dataclass(frozen=True)
class Fixture:
    body: bytes
    capture: dict[str, Any]
    expected: dict[str, Any]

    def service(self, *pieces: bytes) -> Service:
        """Answer like the captured service, for a profile with the captured options."""
        request, service = self.capture["request"], self.capture["service"]
        profile = InferenceProfile.model_validate(
            {
                "provider": service["provider"],
                "adapter": service["adapter"],
                "base_url": "http://localhost:11434",
                "model": request["model"],
                "ollama_options": {
                    "think": request.get("think"),
                    "num_ctx": request["options"].get("num_ctx"),
                },
            }
        )
        response = self.capture["response"]
        return Service(Body(*pieces), response["status"], response["headers"], profile)

    def request(self) -> InferenceRequest:
        request = self.capture["request"]
        options = request["options"]
        return InferenceRequest(
            tuple(Message(message["role"], message["content"]) for message in request["messages"]),
            GenerationOptions(
                options["num_predict"], options.get("temperature"), options.get("seed")
            ),
        )

    def thinking(self) -> list[str]:
        records = [json.loads(line) for line in self.body.split(b"\n") if line]
        messages = [record.get("message", {}) for record in records]
        return [message["thinking"] for message in messages if message.get("thinking")]


@cache
def load(name: str) -> Fixture:
    directory = FIXTURES / name
    return Fixture(
        (directory / "body.ndjson").read_bytes(),
        json.loads((directory / "capture.json").read_bytes()),
        json.loads((directory / "expected.json").read_bytes()),
    )


async def replay(fixture: Fixture, service: Service) -> tuple[list[InferenceEvent], str | None]:
    """Return the events, and the error code if the invocation failed."""
    events: list[InferenceEvent] = []
    try:
        async for event in service.provider.stream(fixture.request()):
            events.append(event)
    except InferenceError as err:
        return events, err.code
    return events, None


def split_at(body: bytes, positions: list[int]) -> list[bytes]:
    return [body[start:end] for start, end in pairwise([0, *positions, len(body)])]


def as_captured(fixture: Fixture) -> list[bytes]:
    position, positions = 0, []
    for _, length in fixture.capture["body"]["pieces"]:
        position += length
        positions.append(position)
    return split_at(fixture.body, positions[:-1])


def before_newlines(fixture: Fixture) -> list[bytes]:
    return split_at(fixture.body, [i for i, byte in enumerate(fixture.body) if byte == 0x0A])


def in_pieces_of(size: int) -> Callable[[Fixture], list[bytes]]:
    return lambda fixture: split_at(fixture.body, list(range(size, len(fixture.body), size)))


FRAGMENTATIONS: dict[str, Callable[[Fixture], list[bytes]]] = {
    "as captured": as_captured,
    "whole": lambda fixture: [fixture.body],
    "single bytes": in_pieces_of(1),
    "7 bytes": in_pieces_of(7),
    "before newlines": before_newlines,
}


def test_every_fixture_is_replayed() -> None:
    assert sorted(path.name for path in FIXTURES.iterdir() if path.is_dir()) == sorted(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_fixture_is_what_was_approved(name: str) -> None:
    directory = FIXTURES / name
    files = {path.name: path.read_bytes() for path in directory.iterdir()}
    approval = files.pop(APPROVAL_FILE).decode().strip()
    assert files.keys() == {"body.ndjson", "capture.json", "expected.json"}
    assert approval_code(files) == approval
    fixture = load(name)
    assert hashlib.sha256(fixture.body).hexdigest() == fixture.capture["body"]["sha256"]


@pytest.mark.parametrize("fragmentation", FRAGMENTATIONS)
@pytest.mark.parametrize("name", NAMES)
async def test_replay(name: str, fragmentation: str) -> None:
    fixture = load(name)
    pieces = FRAGMENTATIONS[fragmentation](fixture)
    assert b"".join(pieces) == fixture.body
    service = fixture.service(*pieces)
    events, error = await replay(fixture, service)

    expected = fixture.expected
    started = InferenceStarted("ollama", fixture.capture["request"]["model"])
    assert error == expected.get("error")
    if error is not None:
        assert events == [started]
    else:
        check_finished_stream(events)
        assert events == [
            started,
            *(TextDelta(piece) for piece in expected["pieces"]),
            InferenceFinished(
                expected["reason"],
                TokenUsage(**expected["usage"]),
                InferenceTimings(**expected["timings"]),
            ),
        ]
    assert service.body.closed
    # The adapter still sends what the real service answered.
    (request,) = service.requests
    assert json.loads(request.content) == fixture.capture["request"]


@pytest.mark.parametrize("name", ANSWERS)
async def test_answer_without_its_end_is_never_a_success(name: str) -> None:
    fixture = load(name)
    last_record = fixture.body.rstrip(b"\n").rfind(b"\n") + 1
    # Without the terminal record, and with only a part of it.
    for end in (last_record, last_record + 20, len(fixture.body) - 2):
        events, error = await replay(fixture, fixture.service(fixture.body[:end]))
        assert error == "invalid_response"
        assert not any(isinstance(event, InferenceFinished) for event in events)


@pytest.mark.parametrize("name", ["thinking", "thinking-truncated"])
async def test_thinking_is_neither_delivered_nor_logged(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fixture = load(name)
    thinking = fixture.thinking()
    assert thinking[0] == "Thinking"
    events, _ = await replay(fixture, fixture.service(fixture.body))
    text = "".join(event.text for event in events if isinstance(event, TextDelta))
    assert text == ("42" if name == "thinking" else "")
    assert "Thinking" not in caplog.text
    assert "Analyze" not in caplog.text


def test_fixtures_differ_in_completeness() -> None:
    """Truncation, with or without text, is not an answer, although each stream is valid."""
    complete = {name: load(name).expected["answer_complete"] for name in NAMES}
    assert complete == {
        "answer": True,
        "truncated": False,
        "thinking": True,
        "thinking-truncated": False,
        "missing-model": False,
    }
