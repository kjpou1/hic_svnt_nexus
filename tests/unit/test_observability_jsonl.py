"""Storage of request records: their form, their limits and failing disks."""

import asyncio
import json
import logging
import os
import queue
import stat
import threading
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, cast

import pytest
from fixtures.inference import ScriptedProvider
from fixtures.records import CALL, NOW, RUN
from fixtures.satellite import eventually

from hic_svnt_nexus.harness.context import ClientId, ConversationId, RunId, RunRequest
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.inference import (
    CompletionReason,
    InferenceEvent,
    InferenceFinished,
    InferenceStarted,
    InferenceTimings,
    TextDelta,
    TokenUsage,
)
from hic_svnt_nexus.harness.prompts import PromptIdentity
from hic_svnt_nexus.harness.records import (
    RefusedRequest,
    StepRecord,
    ToolCallRecord,
    ToolPreparationRecord,
)
from hic_svnt_nexus.harness.router import OfferedSkill, PhraseRouter, RouteAttempt
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.observability.jsonl import BoundedFile, JsonlWriter, to_json
from hic_svnt_nexus.skills.registry import SkillRegistry

SECRET = "private words"
NAMES = {"local", "small", "datetime", "phrases", "query"}
STORED = replace(
    RUN,
    run_id=RunId("a" * 32),
    conversation_id=ConversationId("b" * 32),
    route_outcome="no_match",
    route_attempts=(RouteAttempt("phrases", "no_match", 0.1, "chain_ended"),),
)


def bounded(path: Path, max_bytes: int = 100_000, max_files: int = 3) -> BoundedFile:
    return BoundedFile(path, max_bytes, max_files)


@asynccontextmanager
async def writing(file: BoundedFile, **limits: Any) -> AsyncGenerator[JsonlWriter]:
    writer = JsonlWriter(file, NAMES, **limits)
    writer.start()
    try:
        yield writer
    finally:
        await writer.stop()


def read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# Form


async def test_stored_run(tmp_path: Path) -> None:
    path = tmp_path / "new" / "requests.jsonl"
    async with writing(bounded(path)) as writer:
        writer(STORED)
    [stored] = read(path)
    assert datetime.fromisoformat(stored.pop("recorded_at")).tzinfo is not None
    assert stored == {
        "schema_version": 1,
        "origin": "production",
        "kind": "run",
        "started_at": "2026-12-28T00:00:00+00:00",
        "run_id": "a" * 32,
        "conversation_id": "b" * 32,
        "client_id": "test",
        "outcome": "completed",
        "failure": None,
        "response": "answered",
        "language": dict.fromkeys(
            ("request", "request_source", "policy", "policy_source", "response", "response_source")
        ),
        "measured_by_nexus": {
            "seconds": 2.5,
            "conversation_held_seconds": 2.4,
            "terminal_event_consumed": True,
            "route": {
                "offset_seconds": 0.0,
                "seconds": 0.1,
                "outcome": "no_match",
                "attempts": [
                    {
                        "router": "phrases",
                        "outcome": "no_match",
                        "seconds": 0.1,
                        "then": "chain_ended",
                        "model_call": None,
                        "offered": [],
                        "reason": None,
                    }
                ],
                "interrupted_model_calls": [],
            },
            "skill": None,
            "tool_preparation": None,
        },
        "model_call": {
            "call_id": None,
            "purpose": None,
            "outcome": "completed",
            "provider": "local",
            "model": "small",
            "prompt": None,
            "answer_schema": None,
            "measured_by_nexus": {
                "offset_seconds": 0.1,
                "seconds": 2.0,
                "first_text_seconds": 0.5,
                "delivery_seconds": 0.25,
                "delivery_before_first_text_seconds": 0.0,
                "text_deltas": 2,
                "history_turns": 0,
                "history_turns_sent": 0,
                "history_characters_sent": 0,
            },
            "reported_by_service": {
                "verified": True,
                "reason": "stop",
                "verified_usage": {
                    "input_tokens": 30,
                    "cached_input_tokens": None,
                    "output_tokens": 9,
                },
                "unverified_usage": None,
                "timings": {
                    "total_seconds": 1.5,
                    "load_seconds": None,
                    "prompt_seconds": None,
                    "generation_seconds": None,
                },
            },
        },
        "earlier_model_calls": [],
        "tool_calls": [],
    }
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_model_call_of_a_router_is_stored_with_its_attempt() -> None:
    call = replace(CALL, prompt=PromptIdentity.of("routing", "private words"))
    attempt = RouteAttempt(
        "phrases",
        "uncertain",
        0.1,
        "chain_ended",
        call,
        (OfferedSkill("datetime", ("query",)),),
        "missing_argument",
    )
    stored: Any = to_json(replace(STORED, route_attempts=(attempt,), model_call=None), NAMES, NOW)
    assert stored["model_call"] is None
    [kept] = stored["measured_by_nexus"]["route"]["attempts"]
    assert kept["model_call"]["reported_by_service"]["verified_usage"]["input_tokens"] == 30
    assert kept["offered"] == [{"name": "datetime", "arguments": ["query"]}]
    assert kept["reason"] == "missing_argument"
    prompt = kept["model_call"]["prompt"]
    assert prompt["name"] == "routing"
    assert len(prompt["fingerprint"]) == 12
    assert "private" not in json.dumps(stored)

    odd = replace(CALL, prompt=PromptIdentity("Private words", "private words"))
    stored = to_json(replace(STORED, model_call=odd), NAMES, NOW)
    assert set(stored["model_call"]["prompt"].values()) == {"unrecognized"}


def test_language_of_a_request_is_the_one_of_the_client_if_it_knows() -> None:
    routed: dict[str, Any] = {"routed_language": "es", "response_language_source": "router"}
    known: dict[str, Any] = {"request_language": "en", "request_language_source": "client"}
    for changes, expected in ((routed, ("es", "router")), (routed | known, ("en", "client"))):
        language: Any = to_json(replace(STORED, **changes), NAMES, NOW)["language"]
        assert (language["request"], language["request_source"]) == expected
        assert language["response_source"] == "router"
    odd: Any = "private words"
    names = ("request_language", "request_language_source", "language_policy")
    names += ("language_policy_source", "response_language", "response_language_source")
    stored: Any = to_json(replace(STORED, **dict.fromkeys(names, odd)), NAMES, NOW)
    assert set(stored["language"].values()) == {"unrecognized"}


def test_unverified_usage_has_a_name_of_its_own() -> None:
    call = replace(CALL, outcome="invalid_response", report_verified=False)
    stored: Any = to_json(replace(STORED, model_call=call), NAMES, NOW)
    report = stored["model_call"]["reported_by_service"]
    assert report["verified"] is False
    assert report["verified_usage"] is None
    assert report["unverified_usage"]["output_tokens"] == 9


def test_route_without_a_decision_claims_none() -> None:
    run = replace(STORED, outcome="failed", failure="timeout", route_outcome=None)
    stored: Any = to_json(replace(run, route_attempts=()), NAMES, NOW)
    route = stored["measured_by_nexus"]["route"]
    assert route == {
        "offset_seconds": 0.0,
        "seconds": 0.1,
        "outcome": None,
        "attempts": [],
        "interrupted_model_calls": [],
    }


def test_other_requests() -> None:
    skill = replace(STORED, skill=StepRecord("datetime", 0.1, 0.2), model_call=None)
    stored: Any = to_json(skill, NAMES, NOW)
    assert stored["model_call"] is None
    assert stored["measured_by_nexus"]["skill"] == {
        "name": "datetime",
        "offset_seconds": 0.1,
        "seconds": 0.2,
    }
    unreported = replace(CALL, outcome="cancelled", reported=None, report_verified=False)
    stored = to_json(replace(STORED, model_call=unreported), NAMES, NOW)
    assert stored["model_call"]["reported_by_service"] is None

    assert to_json(RefusedRequest(ClientId("http"), NOW, "conversation_busy"), NAMES, NOW) == {
        "schema_version": 1,
        "origin": "production",
        "recorded_at": "2026-12-28T00:00:00+00:00",
        "kind": "refused_request",
        "refused_at": "2026-12-28T00:00:00+00:00",
        "client_id": "http",
        "reason": "conversation_busy",
    }


# Content


def repr_short(value: object) -> str:
    return repr(value)[:8]


ODD_REASON = InferenceFinished(cast(CompletionReason, SECRET), TokenUsage(output_tokens=5))
ODD_USAGE = InferenceFinished("stop", cast(TokenUsage, SECRET), cast(InferenceTimings, SECRET))


@pytest.mark.parametrize(
    "script",
    [
        [InferenceStarted(SECRET, SECRET), TextDelta(SECRET), InferenceFinished("stop")],
        [InferenceStarted("local", "small"), TextDelta(SECRET), ODD_REASON],
        [InferenceStarted("local", "small"), TextDelta(SECRET), ODD_USAGE],
        [InferenceStarted("local", "small"), cast(InferenceEvent, SECRET)],
    ],
)
async def test_values_of_a_defective_provider_are_not_stored(
    tmp_path: Path, script: list[InferenceEvent]
) -> None:
    path = tmp_path / "requests.jsonl"
    store = InMemoryConversationStore()
    async with writing(bounded(path)) as writer:
        engine = AgentEngine(
            PhraseRouter([]),
            SkillRegistry(),
            store,
            provider=ScriptedProvider(*script),
            generation=GenerationPolicy("Be brief."),
            observer=writer,
        )
        async with engine.open_run(RunRequest(store.create(), ClientId("http"), SECRET)) as events:
            assert [event async for event in events]
    [stored] = read(path)
    assert stored["kind"] == "run"
    assert "private" not in path.read_text(encoding="utf-8")


def test_every_other_text_is_checked_too() -> None:
    odd: Any = SECRET
    call = replace(
        CALL,
        outcome=odd,
        provider=odd,
        model=odd,
        text_deltas=odd,
        seconds=odd,
        reported=None,
        call_id=odd,
        purpose=odd,
        answer_schema=odd,
    )
    run = replace(
        RUN,
        run_id=odd,
        conversation_id=odd,
        client_id=odd,
        outcome=odd,
        failure=odd,
        response=odd,
        seconds=odd,
        terminal_event_consumed=odd,
        skill=StepRecord(odd, odd, odd),
        model_call=call,
        route_outcome=odd,
        route_attempts=(RouteAttempt(odd, odd, odd, odd, call, (OfferedSkill(odd, (odd,)),), odd),),
        interrupted_route_calls=(call,),
    )
    for record in (run, RefusedRequest(odd, NOW, odd)):
        stored = to_json(record, NAMES, NOW)
        assert "private" not in json.dumps(stored)
        assert "unrecognized" in json.dumps(stored)


@pytest.mark.parametrize(
    "value", [float("nan"), float("inf"), -1, True, 2**64, 10**400], ids=repr_short
)
def test_implausible_numbers_are_unknown(value: Any) -> None:
    stored: Any = to_json(replace(STORED, seconds=value), NAMES, NOW)
    assert stored["measured_by_nexus"]["seconds"] is None


# Limits


def test_storage_is_bounded_and_keeps_the_latest_lines(tmp_path: Path) -> None:
    path = tmp_path / "requests.jsonl"
    file = bounded(path, max_bytes=100, max_files=3)
    for number in range(200):
        file.append(b'{"number": %3d}\n' % number)
    files = sorted(tmp_path.iterdir())
    assert [entry.name for entry in files] == [
        "requests.jsonl",
        "requests.jsonl.1",
        "requests.jsonl.2",
    ]
    assert all(entry.stat().st_size <= 100 for entry in files)
    numbers = [line["number"] for entry in reversed(files) for line in read(entry)]
    assert numbers == list(range(numbers[0], 200))
    assert len(numbers) > 12


def test_incomplete_line_of_a_crash_spoils_no_other(tmp_path: Path) -> None:
    path = tmp_path / "requests.jsonl"
    path.write_bytes(b'{"number": 1}\n{"num')
    bounded(path).append(b'{"number": 2}\n')
    assert path.read_bytes() == b'{"number": 1}\n{"num\n{"number": 2}\n'


@pytest.mark.parametrize("existing", [None, b"first\n", b'first\n{"incompl'])
def test_line_that_exceeds_a_file_is_refused(tmp_path: Path, existing: bytes | None) -> None:
    path = tmp_path / "data" / "requests.jsonl"
    if existing is not None:
        path.parent.mkdir()
        path.write_bytes(existing)
    file = bounded(path, max_bytes=20)
    with pytest.raises(OSError, match="too large"):
        file.append(b"x" * 20 + b"\n")
    # Neither rotated nor changed, and nothing was created.
    assert (path.read_bytes() if path.exists() else None) == existing
    assert not (tmp_path / "data" / "requests.jsonl.1").exists()

    largest = b"x" * 19 + b"\n"
    file.append(largest)
    assert path.read_bytes() == largest


async def test_record_that_exceeds_a_file_is_counted(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    path = tmp_path / "requests.jsonl"
    path.write_bytes(b"first\n")
    async with writing(bounded(path, max_bytes=100)) as writer:
        writer(STORED)
        writer(STORED)
    assert path.read_bytes() == b"first\n"
    assert "Storing request records failed: OSError (File too large)" in caplog.text
    assert "2 could not be written" in caplog.text


def test_partly_written_line_is_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "requests.jsonl"
    file = bounded(path)
    file.append(b"first\n")
    write = os.write
    with monkeypatch.context() as patch:
        patch.setattr(os, "write", lambda target, data: write(target, data[:3]))
        with pytest.raises(OSError, match="not written completely"):
            file.append(b"second\n")
    file.append(b"third\n")
    assert path.read_bytes() == b"first\nthird\n"


# Failures


class CountingFile(BoundedFile):
    attempts: ClassVar[list[bytes]] = []

    def append(self, line: bytes) -> None:
        try:
            super().append(line)
        finally:
            self.attempts.append(line)


async def test_storage_recovers_from_errors(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    path = tmp_path / "blocked" / "requests.jsonl"
    path.parent.write_text("a file where the directory belongs")
    CountingFile.attempts.clear()
    async with writing(CountingFile(path, 100_000, 3)) as writer:
        for _ in range(5):
            writer(STORED)
        await eventually(lambda: len(CountingFile.attempts) == 5)
        path.parent.unlink()
        writer(STORED)
    assert len(read(path)) == 1
    assert caplog.text.count("Storing request records failed") == 1
    assert "works again; 5 were lost" in caplog.text


class StuckFile(BoundedFile):
    """A disk that does not answer until it is released."""

    released = threading.Event()

    def append(self, line: bytes) -> None:
        self.released.wait(10)


async def test_disk_that_does_not_answer_delays_nobody(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    StuckFile.released.clear()
    writer = JsonlWriter(
        StuckFile(tmp_path / "x", 10_000, 2), NAMES, queue_size=3, stop_timeout=0.2
    )
    writer.start()
    thread = writer._thread
    assert thread is not None
    assert thread.daemon
    loop = asyncio.get_running_loop()
    try:
        began = loop.time()
        for _ in range(100):
            writer(STORED)
        assert loop.time() - began < 0.5
        ticks = 0
        stopping = asyncio.create_task(writer.stop())
        while not stopping.done():
            await asyncio.sleep(0.01)
            ticks += 1
        await stopping
        assert ticks > 3, "the event loop must keep running while the writer stops"
        assert loop.time() - began < 2
    finally:
        StuckFile.released.set()
    assert caplog.text.count("some are being lost") == 1
    assert "did not end in time" in caplog.text
    assert "were not stored in total" in caplog.text


async def test_writer_ends_after_a_blocked_sink_returns() -> None:
    """Even if the queue was full until the time limit, so that no end could be queued."""
    entered, released = threading.Event(), threading.Event()
    delivered: list[bytes] = []

    class BlockedSink:
        def append(self, line: bytes) -> None:
            entered.set()
            released.wait(10)
            delivered.append(line)

    writer = JsonlWriter(BlockedSink(), NAMES, queue_size=2, stop_timeout=0.1)
    writer.start()
    thread, lines = writer._thread, writer._queue
    assert thread is not None
    assert lines is not None
    try:
        writer(STORED)
        await eventually(entered.is_set)
        writer(STORED)
        writer(STORED)
        assert lines.full()
        await writer.stop()
        assert thread.is_alive()
        assert lines.full()
        released.set()
        await asyncio.to_thread(thread.join, 2)
        assert not thread.is_alive()
        assert len(delivered) == 3
    finally:
        released.set()
        if thread.is_alive():
            lines.put(None, timeout=2)
            await asyncio.to_thread(thread.join, 2)


async def test_writer_ends_if_the_sink_returns_just_after_the_time_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The queue was full until the limit, but the thread already waits for more."""
    writer = JsonlWriter(bounded(tmp_path / "x"), NAMES)
    writer.start()
    thread, lines = writer._thread, writer._queue
    assert thread is not None
    assert lines is not None
    put = lines.put

    def put_too_late(item: bytes | None, block: bool = True, timeout: float | None = None) -> None:
        if timeout is not None:
            raise queue.Full
        put(item, block)

    monkeypatch.setattr(lines, "put", put_too_late)
    try:
        await writer.stop()
        await asyncio.to_thread(thread.join, 2)
        assert not thread.is_alive()
    finally:
        if thread.is_alive():
            put(None)
            await asyncio.to_thread(thread.join, 2)


async def test_records_outside_the_life_of_the_writer_are_lost(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "requests.jsonl"
    writer = JsonlWriter(bounded(path), NAMES)
    writer(STORED)
    await writer.stop()
    assert not path.exists()
    assert "storage is not running" in caplog.text
    for _ in range(2):
        writer.start()
        writer(STORED)
        await writer.stop()
    assert len(read(path)) == 2


async def test_missing_thread_does_not_prevent_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    writer = JsonlWriter(bounded(tmp_path / "x"), NAMES)
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail)
        writer.start()
    writer(STORED)
    await writer.stop()
    assert "no thread is available" in caplog.text


async def test_tool_calls_are_stored_without_anything_that_a_model_wrote(tmp_path: Path) -> None:
    call = ToolCallRecord("c" * 32, "d" * 32, "web__search", "completed", None, 0.5, 1.5, True)
    invented = ToolCallRecord("e" * 32, "d" * 32, "private words", "not_executed", "unknown_tool")
    path = tmp_path / "requests.jsonl"
    async with writing(bounded(path)) as writer:
        writer(replace(STORED, tool_calls=(call, invented)))
    first, second = read(path)[0]["tool_calls"]
    assert first == {
        "call_id": "c" * 32,
        "requested_by": "d" * 32,
        "result_sent_to": None,
        "name": "web__search",
        "outcome": "completed",
        "reason": None,
        "offset_seconds": 0.5,
        "seconds": 1.5,
        "truncated": True,
        "configured_credits": None,
    }
    assert (second["name"], second["reason"]) == ("unrecognized", "unknown_tool")


@pytest.mark.parametrize(
    ("outcome", "offered"), [("completed", 2), ("completed", 0), ("timeout", None)]
)
def test_tool_preparation_is_stored(outcome: Any, offered: int | None) -> None:
    found = ToolPreparationRecord(0.1, 1.25, outcome, offered)
    stored = cast(Any, to_json(replace(STORED, tool_preparation=found), NAMES, NOW))
    assert stored["measured_by_nexus"]["tool_preparation"] == {
        "offset_seconds": 0.1,
        "seconds": 1.25,
        "outcome": outcome,
        "tools_offered": offered,
    }


def test_tool_preparation_holds_no_text() -> None:
    found = ToolPreparationRecord(0.1, 1.25, cast(Any, SECRET), cast(Any, SECRET))
    stored = to_json(replace(STORED, tool_preparation=found), NAMES, NOW)
    assert SECRET not in json.dumps(stored)


def test_an_unknown_origin_is_not_stored() -> None:
    record = replace(RUN, origin=cast(Any, "a-private-word"))
    assert to_json(record, set(), NOW)["origin"] == "unrecognized"
    assert to_json(RUN, set(), NOW)["origin"] == "production"
