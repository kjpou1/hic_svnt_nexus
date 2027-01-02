"""Reading stored requests back: files that change, damaged lines, limits and totals."""

import asyncio
import json
import threading
from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fixtures.records import ASKING_CALL, CALL, NOW, ROUTING_CALL, RUN, SEARCH, TOOL_RUN

from hic_svnt_nexus.harness.context import ClientId, ConversationId, RunId
from hic_svnt_nexus.harness.inference import InferenceFinished, TokenUsage
from hic_svnt_nexus.harness.prompts import PromptIdentity
from hic_svnt_nexus.harness.records import (
    RefusedRequest,
    RequestRecord,
    RunRecord,
    StepRecord,
    ToolCallRecord,
    ToolPreparationRecord,
)
from hic_svnt_nexus.harness.router import OfferedSkill, RouteAttempt
from hic_svnt_nexus.observability import activity
from hic_svnt_nexus.observability.activity import (
    Activity,
    ActivityLog,
    Reading,
    StoredRefusal,
    StoredRun,
    read_records,
    summarize,
)
from hic_svnt_nexus.observability.jsonl import BoundedFile, to_json

NAMES = {"local", "small", "other", "phrases"}
CONVERSATION = "b" * 32


def run(number: int, start: float = 0, seconds: float | None = None, **changes: Any) -> RunRecord:
    """A run that began ``start`` seconds after ``NOW``."""
    return replace(
        RUN,
        run_id=RunId(f"{number:032x}"),
        conversation_id=ConversationId(CONVERSATION),
        started_at=NOW + timedelta(seconds=start),
        seconds=RUN.seconds if seconds is None else seconds,
        **changes,
    )


def refusal(start: float) -> RefusedRequest:
    return RefusedRequest(ClientId("test"), NOW + timedelta(seconds=start), "conversation_busy")


def with_usage(usage: TokenUsage, *, verified: bool = True) -> Any:
    return replace(CALL, reported=InferenceFinished("stop", usage), report_verified=verified)


def line(record: RequestRecord) -> bytes:
    if isinstance(record, RunRecord):
        end = record.started_at + timedelta(seconds=record.seconds)
    else:
        end = record.refused_at
    return json.dumps(to_json(record, NAMES, end)).encode() + b"\n"


def write(path: Path, records: Iterable[RequestRecord]) -> None:
    path.write_bytes(b"".join(map(line, records)))


def numbers(reading: Reading) -> list[int]:
    return [int(record.run_id, 16) for record in reading.records if isinstance(record, StoredRun)]


def evaluate(path: Path, *records: RequestRecord, **filters: Any) -> Activity:
    write(path, records)
    options = {"period": "all", "model": None, "outcome": None, "now": NOW} | filters
    return summarize(read_records(path, 4), **options)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "requests.jsonl"


# Reading


def test_current_and_replaced_files_are_read_newest_first(path: Path) -> None:
    file = BoundedFile(path, 3000, 3)
    for number in range(6):
        file.append(line(run(number, number)))
    assert path.with_name("requests.jsonl.2").exists()
    reading = read_records(path, 3)
    assert numbers(reading) == [5, 4, 3, 2, 1, 0]
    assert reading == replace(reading, limited=False, skipped_lines=0, unreadable_files=0)


def test_missing_files_are_no_error(path: Path) -> None:
    assert read_records(path / "missing", 4) == Reading([])
    # As in the middle of a rotation.
    write(path.with_name("requests.jsonl.1"), [run(1)])
    assert numbers(read_records(path, 4)) == [1]


@pytest.mark.parametrize("moment", [0, 1, 2])
def test_rotation_while_opening_neither_repeats_nor_loses_records(
    path: Path, monkeypatch: pytest.MonkeyPatch, moment: int
) -> None:
    write(path.with_name("requests.jsonl.1"), [run(1, 1)])
    write(path, [run(2, 2)])
    original = Path.open
    opened = 0

    def rotate_first(self: Path, *args: Any, **kwargs: Any) -> Any:
        nonlocal opened
        if opened == moment:
            opened += 1
            path.with_name("requests.jsonl.1").replace(path.with_name("requests.jsonl.2"))
            path.replace(path.with_name("requests.jsonl.1"))
        opened += 1
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", rotate_first)
    assert numbers(read_records(path, 4)) == [2, 1]


def test_damaged_lines_are_skipped_and_counted(path: Path) -> None:
    stored: dict[str, Any] = json.loads(line(run(3)))
    wrong = [
        b"{",
        b"\xff\xfe",
        b"null",
        b"[" * 100_000,
        json.dumps(stored | {"schema_version": 2}).encode(),
        json.dumps(stored | {"kind": "other"}).encode(),
        json.dumps(stored | {"started_at": "yesterday"}).encode(),
        json.dumps(stored | {"started_at": "2026-12-28T00:00:00"}).encode(),
        json.dumps(stored | {"measured_by_nexus": {"seconds": -1}}).encode(),
        json.dumps(stored | {"outcome": "Private words"}).encode(),
    ]
    path.write_bytes(line(run(1, 1)) + b"\n".join(wrong) + b"\n\n" + line(run(2, 2)))
    reading = read_records(path, 4)
    assert numbers(reading) == [2, 1]
    assert reading.skipped_lines == len(wrong)


def changed(stored: dict[str, Any], keys: str, value: object) -> bytes:
    """Return the line of ``stored`` with another value at ``keys``, separated by dots."""
    copy = json.loads(json.dumps(stored))
    *parents, last = keys.split(".")
    target = copy
    for key in parents:
        target = target[key]
    target[last] = value
    return json.dumps(copy).encode() + b"\n"


SECONDS = "measured_by_nexus.seconds"
INPUT = "model_call.reported_by_service.verified_usage.input_tokens"
CACHED = "model_call.reported_by_service.verified_usage.cached_input_tokens"


@pytest.mark.parametrize("keys", [SECONDS, INPUT, "model_call.measured_by_nexus.history_turns"])
def test_numbers_have_the_bounds_of_the_writer(path: Path, keys: str) -> None:
    stored = to_json(run(1), NAMES, NOW)
    path.write_bytes(changed(stored, keys, 2**53) + changed(stored, keys, 2**53 + 2))
    reading = read_records(path, 4)
    assert (len(reading.records), reading.skipped_lines) == (1, 1)
    # The largest duration ends after the last date that Python knows.
    assert summarize(reading, "all", None, None, NOW).matching == 1


def test_implausible_numbers_do_not_reach_the_totals(path: Path) -> None:
    stored = to_json(run(1, model_call=with_usage(TokenUsage(100, 10, 60))), NAMES, NOW)
    path.write_bytes(
        line(run(2, seconds=2, model_call=with_usage(TokenUsage(50, 5, 10))))
        + changed(stored, SECONDS, 1e308) * 2
        + changed(stored, INPUT, 10**30)
        # More than the whole input, so the hit rate would exceed 100 %.
        + changed(stored, CACHED, 101)
    )
    result = summarize(read_records(path, 4), "all", None, None, NOW)
    assert result.summary is not None
    assert result.coverage is not None
    assert result.coverage.skipped_lines == 4
    assert (result.summary.total, result.summary.duration.seconds) == (1, 2)
    assert (result.summary.input.tokens, result.summary.cache_hit_rate) == (50, 0.2)


def test_only_damaged_records_are_not_an_empty_log(path: Path) -> None:
    path.write_bytes(b"{\n{\n")
    result = summarize(read_records(path, 4), "all", None, None, NOW)
    assert result.storage == "damaged"
    assert result.coverage is not None
    assert result.coverage.skipped_lines == 2
    path.write_bytes(b"")
    assert summarize(read_records(path, 4), "all", None, None, NOW).storage == "empty"


def test_line_that_is_still_being_written_is_ignored(path: Path) -> None:
    path.write_bytes(line(run(1)) + line(run(2))[:50])
    reading = read_records(path, 4)
    assert numbers(reading) == [1]
    assert reading.skipped_lines == 0


def test_file_that_cannot_be_opened_does_not_hide_others(path: Path) -> None:
    write(path, [run(1)])
    path.with_name("requests.jsonl.1").mkdir()
    reading = read_records(path, 4)
    assert numbers(reading) == [1]
    assert reading.unreadable_files == 1


def test_reading_changes_nothing(path: Path) -> None:
    path.write_bytes(line(run(1)) + b"damaged")
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    read_records(path, 4)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert list(path.parent.iterdir()) == [path]


def test_number_of_records_is_limited(path: Path) -> None:
    write(path, [run(number, number) for number in range(5)])
    reading = read_records(path, 4, max_records=3)
    assert (numbers(reading), reading.limited) == ([4, 3, 2], True)
    assert not read_records(path, 4, max_records=5).limited


def test_number_of_bytes_is_limited_across_files(path: Path) -> None:
    write(path.with_name("requests.jsonl.1"), [run(number, number) for number in range(3)])
    write(path, [run(number, number) for number in range(3, 5)])
    length = path.stat().st_size // 2
    reading = read_records(path, 4, max_bytes=length * 3 + length // 2)
    # The line that was cut by the limit is not damaged.
    assert (numbers(reading), reading.limited, reading.skipped_lines) == ([4, 3, 2], True, 0)


def test_number_of_open_files_is_limited(path: Path) -> None:
    write(path, [run(1)])
    write(path.with_name(f"requests.jsonl.{activity.MAX_FILES}"), [run(2)])
    reading = read_records(path, 1000)
    assert (numbers(reading), reading.limited) == ([1], True)


# Totals


def test_unknown_and_unverified_usage_is_not_counted(path: Path) -> None:
    result = evaluate(
        path,
        run(1, model_call=with_usage(TokenUsage(100, 10, 60))),
        run(2, model_call=with_usage(TokenUsage(50, 5))),
        run(3, model_call=with_usage(TokenUsage(None, 7))),
        run(4, model_call=with_usage(TokenUsage(9000, 9000, 9000), verified=False)),
        run(5, model_call=with_usage(TokenUsage(None, None))),
        run(6, model_call=replace(CALL, reported=None, report_verified=False)),
        run(7, model_call=None),
    ).summary
    assert result is not None
    assert (result.input.tokens, result.input.calls) == (150, 2)
    assert (result.output.tokens, result.output.calls) == (22, 3)
    assert (result.cached_input.tokens, result.cached_input.calls) == (60, 1)
    # The second call did not say how much was cached.
    assert result.cache_hit_rate == 0.6
    assert result.model_calls == 6


def test_totals_without_measurements_are_unknown_and_not_zero(path: Path) -> None:
    result = evaluate(path, refusal(0)).summary
    assert result is not None
    assert result.input.tokens is result.output.tokens is result.cached_input.tokens is None
    assert (
        result.duration.seconds is result.first_answer_text.seconds is result.cache_hit_rate is None
    )
    assert (result.total, result.refused, result.completion_rate) == (1, 1, 0)


def test_completion_rate_counts_all_requests(path: Path) -> None:
    result = evaluate(
        path,
        run(1, seconds=1),
        run(2, seconds=3),
        run(3, seconds=8, outcome="failed", failure="timeout"),
        run(4, seconds=0, outcome="cancelled"),
        refusal(0),
    ).summary
    assert result is not None
    assert (result.completed, result.failed, result.cancelled, result.refused) == (2, 1, 1, 1)
    assert result.completion_rate == 0.4
    assert (result.duration.seconds, result.duration.requests) == (3, 4)
    # From the start of the request, not of the model call.
    assert result.first_answer_text.seconds == pytest.approx(0.6)
    # The failed and the cancelled one have a text too, but no answer.
    assert result.first_answer_text.requests == 2


def test_outcome_narrows_the_list_but_not_the_summary(path: Path) -> None:
    records = [run(1), run(2, 1, outcome="failed", failure="timeout"), refusal(2)]
    result = evaluate(path, *records, outcome="failed")
    assert result.summary is not None
    assert (result.summary.total, result.matching, len(result.requests)) == (3, 1, 1)
    [refused] = evaluate(path, *records, outcome="refused").requests
    assert isinstance(refused.record, StoredRefusal)
    assert refused.record.reason == "conversation_busy"


def test_client_applies_to_everything(path: Path) -> None:
    records = [run(1, -60), replace(run(2, -30), client_id=ClientId("donkey"))]
    refused = replace(refusal(-10), client_id=ClientId("donkey"))
    result = evaluate(path, *records, refused, client="donkey")
    assert result.summary is not None
    assert (result.summary.total, result.matching) == (2, 2)
    assert {item.record.client_id for item in result.requests} == {"donkey"}
    # Whatever the filters, all are offered.
    assert result.clients == sorted({"donkey", records[0].client_id})
    assert evaluate(path, *records, client="unknown").matching == 0


def test_client_run_and_range_are_not_confused(path: Path) -> None:
    records = [replace(run(n, -60 * n), client_id=ClientId("donkey")) for n in (1, 2, 3)]
    since = NOW - timedelta(seconds=150)
    result = evaluate(path, *records, run(4, -30), client="donkey", since=since)
    assert result.matching == 2
    wanted = records[0].run_id
    assert evaluate(path, *records, client="donkey", run=wanted).matching == 1
    assert evaluate(path, *records, client="http", run=wanted).matching == 0


def test_model_and_period_apply_to_everything(path: Path) -> None:
    other = replace(CALL, model="other")
    records = [run(1, -7200), run(2, -60, model_call=other), run(3, -30, model_call=None)]
    result = evaluate(path, *records, period="1h")
    assert result.summary is not None
    assert (result.summary.total, result.matching) == (2, 2)
    assert result.models == ["other", "small"]
    assert evaluate(path, *records, model="other").matching == 1
    assert evaluate(path, *records, model="").matching == 1


def test_list_is_limited_but_totals_are_not(path: Path) -> None:
    result = evaluate(path, *(run(number, number) for number in range(activity.MAX_LISTED + 5)))
    assert result.summary is not None
    assert result.summary.total == result.matching == activity.MAX_LISTED + 5
    assert len(result.requests) == activity.MAX_LISTED
    assert result.requests[0].record.started_at > result.requests[-1].record.started_at


def test_conversation_is_not_passed_on(path: Path) -> None:
    text = evaluate(path, run(1)).model_dump_json()
    assert CONVERSATION not in text
    assert "conversation_id" not in text


# Routing


@pytest.mark.parametrize(
    ("outcome", "response"),
    [
        ("completed", "answered"),
        ("completed", "unsupported"),
        ("failed", None),
        ("cancelled", None),
    ],
)
def test_response_tells_an_answer_from_the_sentence_that_there_is_none(
    path: Path, outcome: Any, response: Any
) -> None:
    failure = "timeout" if outcome == "failed" else None
    result = evaluate(path, run(1, outcome=outcome, response=response, failure=failure))
    [found] = result.model_dump(mode="json")["requests"]
    assert (found["record"]["outcome"], found["record"]["response"]) == (outcome, response)
    # The totals count as before.
    assert result.summary is not None
    assert result.summary.completed == (outcome == "completed")


def measured(result: Activity) -> tuple[object, object, object]:
    [found] = result.model_dump(mode="json")["requests"]
    call = found["record"]["model_call"]["measured_by_nexus"]
    held = found["record"]["measured_by_nexus"]["conversation_held_seconds"]
    return held, call["delivery_seconds"], call["delivery_before_first_text_seconds"]


def test_times_of_delivery_are_passed_on_and_zero_is_a_measurement(path: Path) -> None:
    assert measured(evaluate(path, run(1))) == (2.4, 0.25, 0.0)
    # Cancelled before any text arrived, and nobody was slow.
    call = replace(
        CALL,
        outcome="cancelled",
        first_text_seconds=None,
        delivery_seconds=0.0,
        delivery_before_first_text_seconds=None,
        reported=None,
    )
    stopped = run(1, outcome="cancelled", response=None, model_call=call)
    assert measured(evaluate(path, replace(stopped, conversation_held_seconds=0.0))) == (
        0.0,
        0.0,
        None,
    )


def test_records_without_these_fields_are_read_and_say_unknown(path: Path) -> None:
    stored = json.loads(line(run(1)))
    del stored["response"]
    del stored["measured_by_nexus"]["conversation_held_seconds"]
    for name in ("delivery_seconds", "delivery_before_first_text_seconds"):
        del stored["model_call"]["measured_by_nexus"][name]
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    reading = read_records(path, 4)
    assert reading.skipped_lines == 0
    result = summarize(reading, period="all", model=None, outcome=None, now=NOW)
    assert measured(result) == (None, None, None)
    [found] = result.model_dump(mode="json")["requests"]
    # Present and null, so that a client can say that it is not recorded.
    assert found["record"]["response"] is None
    assert "response" in found["record"]


def route_of(result: Activity) -> dict[str, Any]:
    [request] = result.requests
    return request.model_dump(mode="json")["record"]["measured_by_nexus"]["route"]


@pytest.mark.parametrize(
    ("outcome", "attempts"),
    [
        ("selected", [("phrases", "selected", 0.001, "stopped_selected")]),
        (
            "selected",
            [
                ("phrases", "no_match", 0.001, "continued_no_match"),
                ("small", "uncertain", 0.2, "continued_by_policy"),
                ("other", "selected", 0.5, "stopped_selected"),
            ],
        ),
        ("uncertain", [("small", "uncertain", 0.2, "chain_ended")]),
        ("ambiguous", [("small", "ambiguous", 0.2, "stopped_by_policy")]),
        ("unsupported", [("small", "unsupported", 0.2, "stopped_unsupported")]),
        ("failed", [("small", "failed", 0.2, "stopped_by_policy")]),
        # A router without a chain, and routing that exceeded its time limit.
        ("no_match", []),
        (None, []),
    ],
)
def test_route_is_passed_on_in_order(path: Path, outcome: Any, attempts: list[Any]) -> None:
    tried = tuple(RouteAttempt(*attempt) for attempt in attempts)
    route = route_of(evaluate(path, run(1, route_outcome=outcome, route_attempts=tried)))
    assert route == {
        "offset_seconds": 0.0,
        "seconds": 0.1,
        "outcome": outcome,
        "attempts": [
            dict(zip(("router", "outcome", "seconds", "then"), attempt, strict=True))
            | {"model_call": None, "offered": [], "reason": None}
            for attempt in attempts
        ],
        "interrupted_model_calls": [],
    }


def test_older_records_say_nothing_about_attempts(path: Path) -> None:
    stored: Any = to_json(run(1), NAMES, NOW)
    route = stored["measured_by_nexus"]["route"]
    del route["outcome"], route["attempts"], route["interrupted_model_calls"]
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    reading = read_records(path, 4)
    assert reading.skipped_lines == 0
    route = route_of(summarize(reading, "all", None, None, NOW))
    # Not an empty list, which would mean that nobody was asked.
    assert route == {
        "offset_seconds": 0.0,
        "seconds": 0.1,
        "outcome": None,
        "attempts": None,
        "interrupted_model_calls": [],
    }


def test_model_call_of_a_router_is_shown_and_in_no_total(path: Path) -> None:
    usage = InferenceFinished("stop", TokenUsage(600, 14, 580))
    attempt = RouteAttempt(
        "small", "no_match", 0.4, "chain_ended", replace(CALL, reported=usage, seconds=0.4)
    )
    result = evaluate(path, run(1, route_outcome="no_match", route_attempts=(attempt,)))
    [kept] = route_of(result)["attempts"]
    report = kept["model_call"]["reported_by_service"]
    assert report["verified_usage"]["input_tokens"] == 600
    assert result.summary is not None
    assert result.summary.input.tokens == 30


def test_identity_of_a_call_is_passed_on(path: Path) -> None:
    call = replace(
        CALL,
        call_id="c" * 32,
        purpose="routing",
        prompt=PromptIdentity.of("conversation.chat", "Be brief."),
        answer_schema="0123456789ab",
    )
    attempt = RouteAttempt(
        "small",
        "uncertain",
        0.4,
        "chain_ended",
        call,
        (OfferedSkill("other", ("small",)),),
        "missing_argument",
    )
    result = evaluate(path, run(1, route_outcome="uncertain", route_attempts=(attempt,)))
    [kept] = route_of(result)["attempts"]
    assert kept["offered"] == [{"name": "other", "arguments": ["small"]}]
    assert kept["reason"] == "missing_argument"
    asked = kept["model_call"]
    assert (asked["call_id"], asked["purpose"]) == ("c" * 32, "routing")
    assert asked["prompt"]["name"] == "conversation.chat"
    assert asked["answer_schema"] == "0123456789ab"


def test_names_of_offered_skills_alone_are_read(path: Path) -> None:
    attempt = RouteAttempt("small", "no_match", 0.4, "chain_ended", CALL)
    stored: Any = to_json(run(1, route_outcome="no_match", route_attempts=(attempt,)), NAMES, NOW)
    stored["measured_by_nexus"]["route"]["attempts"][0]["offered"] = ["other"]
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    [kept] = route_of(summarize(read_records(path, 4), "all", None, None, NOW))["attempts"]
    assert kept["offered"] == [{"name": "other", "arguments": []}]


def test_records_from_before_calls_had_names_are_read(path: Path) -> None:
    attempt = RouteAttempt("small", "no_match", 0.4, "chain_ended", CALL)
    stored: Any = to_json(run(1, route_outcome="no_match", route_attempts=(attempt,)), NAMES, NOW)
    route = stored["measured_by_nexus"]["route"]
    del route["interrupted_model_calls"]
    [kept] = route["attempts"]
    del kept["offered"], kept["reason"]
    for call in (stored["model_call"], kept["model_call"]):
        for name in ("call_id", "purpose", "prompt", "answer_schema"):
            del call[name]
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    reading = read_records(path, 4)
    assert reading.skipped_lines == 0
    [kept] = route_of(summarize(reading, "all", None, None, NOW))["attempts"]
    assert (kept["offered"], kept["model_call"]["call_id"]) == ([], None)


def test_text_of_a_skill_is_not_visible_before_its_end(path: Path) -> None:
    result = evaluate(path, run(1, skill=StepRecord("datetime", 0.1, 2.1)))
    assert result.summary is not None
    assert (result.summary.model_calls, result.summary.input.tokens) == (1, 30)
    assert result.summary.first_answer_text.requests == 0


def test_attempts_from_before_routers_asked_models_are_read(path: Path) -> None:
    attempt = RouteAttempt("phrases", "no_match", 0.1, "chain_ended")
    stored: Any = to_json(run(1, route_outcome="no_match", route_attempts=(attempt,)), NAMES, NOW)
    del stored["measured_by_nexus"]["route"]["attempts"][0]["model_call"]
    del stored["model_call"]["prompt"]
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    reading = read_records(path, 4)
    assert reading.skipped_lines == 0
    [kept] = route_of(summarize(reading, "all", None, None, NOW))["attempts"]
    assert (kept["router"], kept["model_call"]) == ("phrases", None)


def test_nothing_else_in_an_attempt_is_passed_on(path: Path) -> None:
    tried = (RouteAttempt("phrases", "selected", 0.1, "stopped_selected"),)
    stored: Any = to_json(run(1, route_outcome="selected", route_attempts=tried), NAMES, NOW)
    route = stored["measured_by_nexus"]["route"]
    route["text"] = route["attempts"][0]["arguments"] = "private words"
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    result = summarize(read_records(path, 4), "all", None, None, NOW)
    assert route_of(result)["attempts"][0]["router"] == "phrases"
    assert "private" not in result.model_dump_json()


# Several model calls, and tools


def only_record(result: Activity) -> dict[str, Any]:
    [request] = result.model_dump(mode="json")["requests"]
    return request["record"]


def test_every_call_of_a_run_is_passed_on_as_it_was_stored(path: Path) -> None:
    stored = json.loads(line(TOOL_RUN))
    record = only_record(evaluate(path, TOOL_RUN))
    assert record["tool_calls"] == stored["tool_calls"]
    [asking], answering = record["earlier_model_calls"], record["model_call"]
    for found, written in (
        (asking, stored["earlier_model_calls"][0]),
        (answering, stored["model_call"]),
    ):
        # The only thing that the view does without.
        del written["measured_by_nexus"]["text_deltas"]
        # Was not recorded in the made-up line, as in earlier ones.
        assert found.pop("cost") is None
        assert found == written
    [search] = record["tool_calls"]
    assert search["requested_by"] == asking["call_id"]
    assert search["result_sent_to"] == answering["call_id"]
    begins = [
        asking["measured_by_nexus"]["offset_seconds"],
        search["offset_seconds"],
        answering["measured_by_nexus"]["offset_seconds"],
    ]
    assert begins == sorted(begins)
    [attempt] = record["measured_by_nexus"]["route"]["attempts"]
    assert attempt["model_call"]["purpose"] == "routing"


def test_totals_have_every_call_of_the_conversation_and_none_of_routers(path: Path) -> None:
    result = evaluate(path, TOOL_RUN)
    assert result.summary is not None
    assert (result.summary.input.tokens, result.summary.input.calls) == (1872, 2)
    assert (result.summary.output.tokens, result.summary.output.calls) == (63, 2)
    assert result.summary.model_calls == 2
    assert result.summary.cache_hit_rate == 586 / 1872
    # One request, however many calls it needed.
    assert (result.summary.total, result.summary.duration.requests) == (1, 1)
    [attempt] = route_of(result)["attempts"]
    usage = attempt["model_call"]["reported_by_service"]["verified_usage"]
    assert (usage["input_tokens"], usage["output_tokens"]) == (740, 29)


@pytest.mark.parametrize(
    ("asking", "tokens", "calls"),
    [
        (with_usage(TokenUsage(None, 40)), (1172, 63), (1, 2)),
        (with_usage(TokenUsage(700, 40), verified=False), (1172, 23), (1, 1)),
        (replace(CALL, reported=None, report_verified=False), (1172, 23), (1, 1)),
        # Zero is a measurement.
        (with_usage(TokenUsage(0, 0)), (1172, 23), (2, 2)),
    ],
    ids=["partial", "unverified", "missing", "zero"],
)
def test_totals_say_from_how_many_calls_they_are(
    path: Path, asking: Any, tokens: tuple[int, int], calls: tuple[int, int]
) -> None:
    result = evaluate(path, replace(TOOL_RUN, earlier_model_calls=(asking,))).summary
    assert result is not None
    assert (result.input.tokens, result.output.tokens) == tokens
    assert (result.input.calls, result.output.calls) == calls
    assert result.model_calls == 2


def test_calls_that_were_not_recorded_are_not_an_empty_list(path: Path) -> None:
    stored = json.loads(line(run(1)))
    del stored["earlier_model_calls"], stored["tool_calls"]
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    reading = read_records(path, 4)
    assert reading.skipped_lines == 0
    result = summarize(reading, "all", None, None, NOW)
    record = only_record(result)
    # Present and null, so that a client can say that it is not recorded.
    assert (record["earlier_model_calls"], record["tool_calls"]) == (None, None)
    assert result.summary is not None
    assert (result.summary.model_calls, result.summary.input.tokens) == (1, 30)

    record = only_record(evaluate(path, run(1)))
    assert (record["earlier_model_calls"], record["tool_calls"]) == ([], [])


@pytest.mark.parametrize(
    ("outcome", "reason", "began", "sent"),
    [
        ("reported_error", None, True, True),
        ("failed", "timeout", True, True),
        ("not_executed", "limit_reached", False, True),
        ("not_executed", "not_authorized", True, True),
        ("not_executed", "cancelled", False, False),
        ("unknown", "cancelled", True, False),
    ],
)
def test_tools_without_a_result_say_why(
    path: Path, outcome: Any, reason: Any, began: bool, sent: bool
) -> None:
    call = ToolCallRecord(
        "a" * 32,
        "2" * 32,
        "web__search",
        outcome,
        reason,
        1.5 if began else None,
        0.2 if began else None,
        result_sent_to="4" * 32 if sent else None,
    )
    changes: dict[str, Any] = {} if sent else {"outcome": "cancelled", "response": None}
    record = only_record(evaluate(path, replace(TOOL_RUN, tool_calls=(SEARCH, call), **changes)))
    # In the order in which they were asked for.
    first, second = record["tool_calls"]
    assert first["call_id"] == SEARCH.call_id
    assert (second["outcome"], second["reason"]) == (outcome, reason)
    assert second["result_sent_to"] == ("4" * 32 if sent else None)
    # Never begun is not the same as done in no time.
    assert (second["offset_seconds"], second["seconds"]) == ((1.5, 0.2) if began else (None, None))


def test_run_that_ended_in_its_tool_has_the_tokens_of_the_call_before(path: Path) -> None:
    search = replace(SEARCH, outcome="unknown", reason="cancelled", result_sent_to=None)
    stopped = replace(
        TOOL_RUN,
        outcome="cancelled",
        response=None,
        earlier_model_calls=(),
        model_call=ASKING_CALL,
        tool_calls=(search,),
    )
    result = evaluate(path, stopped)
    [kept] = only_record(result)["tool_calls"]
    assert (kept["requested_by"], kept["result_sent_to"]) == (ASKING_CALL.call_id, None)
    assert result.summary is not None
    assert (result.summary.input.tokens, result.summary.model_calls) == (700, 1)


def test_filters_find_a_run_whose_last_call_was_refused_at_once(path: Path) -> None:
    busy = replace(
        CALL, outcome="busy", provider=None, model=None, reported=None, report_verified=False
    )
    failed = replace(TOOL_RUN, outcome="failed", failure="model_busy", model_call=busy)
    records = [failed, run(1, model_call=None), run(2, model_call=busy)]
    result = evaluate(path, *records, model="small")
    assert result.summary is not None
    assert (result.matching, result.summary.input.tokens) == (1, 700)
    assert (result.models, only_record(result)["model_call"]["outcome"]) == (["small"], "busy")
    # Only those that name no model at all.
    assert evaluate(path, *records, model="").matching == 2
    assert evaluate(path, *records, outcome="failed").matching == 1


def test_a_run_with_tools_is_found_by_its_identifier_and_not_by_that_of_a_call(path: Path) -> None:
    assert evaluate(path, TOOL_RUN, run(1), run="5555").matching == 1
    assert evaluate(path, TOOL_RUN, run(1), run=SEARCH.call_id).matching == 0


def test_nothing_else_in_a_call_is_passed_on(path: Path) -> None:
    invented = replace(SEARCH, name="private words", outcome="not_executed", reason="unknown_tool")
    stored: Any = to_json(replace(TOOL_RUN, tool_calls=(invented,)), NAMES, NOW)
    for call in (*stored["tool_calls"], *stored["earlier_model_calls"]):
        call["arguments"] = call["result"] = call["text"] = "private words"
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    result = summarize(read_records(path, 4), "all", None, None, NOW)
    assert only_record(result)["tool_calls"][0]["name"] == "unrecognized"
    assert "private" not in result.model_dump_json()


def test_first_answer_text_is_that_of_the_last_call_of_an_answered_run(path: Path) -> None:
    # What the first call wrote before it asked for a tool was discarded.
    talking = replace(ASKING_CALL, first_text_seconds=0.2)
    spoken = replace(TOOL_RUN, earlier_model_calls=(talking,))
    result = evaluate(path, spoken)
    record = only_record(result)
    assert record["first_answer_text_seconds"] == pytest.approx(2.4 + 0.6)
    assert result.summary is not None
    assert result.summary.first_answer_text.seconds == pytest.approx(3.0)
    # Of each call, whatever became of it.
    [asking], answering = record["earlier_model_calls"], record["model_call"]
    firsts = [call["measured_by_nexus"]["first_text_seconds"] for call in (asking, answering)]
    assert firsts == [0.2, 0.6]


@pytest.mark.parametrize(
    "changes",
    [
        {"outcome": "failed", "failure": "answer_truncated", "response": None},
        {"outcome": "cancelled", "response": None},
        {"response": "unsupported"},
        # As in a record that does not say whether it was an answer.
        {"response": None},
        {"skill": StepRecord("datetime", 0.1, 2.1)},
        {"model_call": None},
        {"model_call": replace(CALL, first_text_seconds=None)},
        {"model_call": replace(CALL, offset_seconds=-1.0)},
    ],
    ids=["failed", "cancelled", "unsupported", "old", "skill", "no call", "no text", "no offset"],
)
def test_first_answer_text_that_is_not_available_is_not_zero(
    path: Path, changes: dict[str, Any]
) -> None:
    result = evaluate(path, run(1, **changes), run(2))
    records = [item.record for item in result.requests]
    values = [each.first_answer_text_seconds for each in records if isinstance(each, StoredRun)]
    assert sorted(values, key=str) == [pytest.approx(0.6), None]
    assert result.summary is not None
    assert result.summary.first_answer_text.seconds == pytest.approx(0.6)
    assert result.summary.first_answer_text.requests == 1


def test_damaged_call_makes_its_record_unreadable(path: Path) -> None:
    stored: Any = to_json(TOOL_RUN, NAMES, NOW)
    tool, model = json.loads(json.dumps(stored)), json.loads(json.dumps(stored))
    tool["tool_calls"][0]["outcome"] = "Private words"
    model["earlier_model_calls"][0]["measured_by_nexus"]["seconds"] = -1
    path.write_text(f"{json.dumps(tool)}\n{json.dumps(model)}\n", encoding="utf-8")
    reading = read_records(path, 4)
    # As with the last call: counted as unreadable, and never with totals that lack something.
    assert (len(reading.records), reading.skipped_lines) == (0, 2)


# Coverage: what was asked for, and what the answer is based on


@pytest.mark.parametrize(
    ("period", "max_records", "limited", "covered"),
    [
        ("all", 10, False, True),
        ("all", 2, True, False),
        # Everything of the last hour was read, although older records exist.
        ("1h", 2, True, True),
        ("24h", 2, True, False),
    ],
)
def test_coverage(
    path: Path, period: activity.Period, max_records: int, limited: bool, covered: bool
) -> None:
    write(path, [run(1, -9000), run(2, -8000), run(3, -60)])
    reading = read_records(path, 4, max_records=max_records)
    coverage = summarize(reading, period, None, None, NOW).coverage
    assert coverage is not None
    assert (coverage.limited, coverage.covers_period) == (limited, covered)
    assert (coverage.complete_from is not None) == limited
    assert coverage.newest == NOW - timedelta(seconds=60)
    assert (coverage.period_start is None) == (period == "all")


def test_coverage_is_incomplete_if_a_file_is_unreadable(path: Path) -> None:
    write(path, [run(1)])
    path.with_name("requests.jsonl.1").mkdir()
    coverage = summarize(read_records(path, 4), "all", None, None, NOW).coverage
    assert coverage is not None
    assert not coverage.covers_period


# Groups


def groups(result: Activity) -> list[float]:
    return [(item.group - NOW).total_seconds() for item in reversed(result.requests)]


def test_group_ends_with_inactivity_and_not_with_distant_starts(path: Path) -> None:
    # The second starts 50 s after the first, but only 10 s after its end.
    result = evaluate(path, run(1, 0, 40), run(2, 50, 1), run(3, 81, 1))
    assert groups(result) == [0, 0, 81]


def test_long_request_keeps_its_group_open_after_shorter_ones(path: Path) -> None:
    result = evaluate(path, run(2, 5, 1), run(1, 0, 100), run(3, 120, 1))
    assert groups(result) == [0, 0, 0]


def test_refused_requests_do_not_extend_a_group(path: Path) -> None:
    # Nothing ran between 1 and 40 s, although a request was refused in between.
    result = evaluate(path, run(1, 0, 1), refusal(20), run(2, 40, 1))
    assert groups(result) == [0, 0, 40]


def test_refused_requests_after_inactivity_are_a_group_of_their_own(path: Path) -> None:
    result = evaluate(path, run(1, 0, 1), refusal(31), refusal(50), run(2, 55, 1), refusal(56))
    assert groups(result) == [0, 31, 31, 55, 55]
    assert groups(evaluate(path, refusal(0), refusal(29), refusal(59))) == [0, 0, 59]


def test_a_range_of_time_narrows_the_period(path: Path) -> None:
    records = [run(n, n * 60) for n in range(5)]
    since, until = records[1].started_at, records[3].started_at
    result = evaluate(path, *records, since=since, until=until)
    assert result.matching == 3  # With both ends.
    assert result.summary is not None
    assert result.summary.total == 3
    assert result.coverage is not None
    assert result.coverage.period_start == since
    now = records[4].started_at + timedelta(minutes=58)
    # The later beginning counts.
    assert evaluate(path, *records, period="1h", since=since, now=now).matching == 3
    assert evaluate(path, *records, until=since).matching == 2


def test_a_run_is_found_by_how_it_begins(path: Path) -> None:
    requests = [replace(run(n, n), run_id=RunId(name * 16)) for n, name in ((1, "ab"), (2, "cd"))]
    for wanted in ("ab" * 16, "aba"):
        result = evaluate(path, *requests, refusal(3), run=wanted)
        assert [item.record.started_at for item in result.requests] == [requests[0].started_at]
        # As with an outcome, the summary stays.
        assert result.summary is not None
        assert (result.matching, result.summary.total) == (1, 3)
    assert evaluate(path, *requests, run="ba").matching == 0


def test_filters_do_not_divide_groups(path: Path) -> None:
    failed: dict[str, Any] = {"outcome": "failed", "failure": "timeout"}
    result = evaluate(
        path, run(1, 0, 1, **failed), run(2, 2, 50), run(3, 60, 1, **failed), outcome="failed"
    )
    assert groups(result) == [0, 0]


# Blocking and failing disks


async def query(log: ActivityLog) -> Activity:
    return await log.query("all", None, None, datetime.now(UTC))


async def test_blocked_disk_never_occupies_more_than_one_thread(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(path, [run(1)])
    release = threading.Event()
    calls: list[threading.Thread] = []

    def blocked(*args: Any) -> Reading:
        calls.append(threading.current_thread())
        release.wait(10)
        return read_records(*args)

    monkeypatch.setattr(activity, "read_records", blocked)
    log = ActivityLog(path, timeout=0.05)
    try:
        for _ in range(3):
            answers = await asyncio.gather(*(query(log) for _ in range(5)))
            assert {answer.storage for answer in answers} == {"unavailable"}
        assert len(calls) == 1
        # It must not keep Nexus from ending.
        assert calls[0].daemon
    finally:
        release.set()
    await asyncio.to_thread(calls[0].join, 5)
    # Afterwards, records are read again, and not only those of the blocked read.
    write(path, [run(1), run(2, 1)])
    assert (await query(log)).matching == 2
    assert len(calls) == 2


async def test_cancelled_request_does_not_disturb_others(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(path, [run(1)])
    release = threading.Event()

    def slow(*args: Any) -> Reading:
        release.wait(10)
        return read_records(*args)

    monkeypatch.setattr(activity, "read_records", slow)
    log = ActivityLog(path, timeout=5)
    async with asyncio.TaskGroup() as group:
        leaving, staying = group.create_task(query(log)), group.create_task(query(log))
        await asyncio.sleep(0.01)
        leaving.cancel()
        await asyncio.sleep(0.01)
        release.set()
    assert staying.result().matching == 1


async def test_states_of_the_storage(path: Path) -> None:
    write(path, [run(1)])
    assert await query(ActivityLog(None)) == Activity(storage="disabled")
    missing = path.with_name("missing")
    assert (await query(ActivityLog(missing))).storage == "empty"
    unusable = path / "below-a-file"
    assert (await query(ActivityLog(unusable))).storage == "unavailable"


async def test_failing_thread_is_reported(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    log = ActivityLog(path)
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail)
        assert (await query(log)).storage == "unavailable"
    assert (await query(log)).storage == "empty"


def test_tool_preparation_is_unknown_in_earlier_records(path: Path) -> None:
    found = ToolPreparationRecord(0.1, 0.02, "completed", 0)
    record = only_record(evaluate(path, run(1, tool_preparation=found)))
    assert record["measured_by_nexus"]["tool_preparation"] == {
        "offset_seconds": 0.1,
        "seconds": 0.02,
        "outcome": "completed",
        "tools_offered": 0,
    }
    stored = json.loads(line(run(1)))
    del stored["measured_by_nexus"]["tool_preparation"]
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    reading = read_records(path, 4)
    assert reading.skipped_lines == 0
    record = only_record(summarize(reading, "all", None, None, NOW))
    assert record["measured_by_nexus"]["tool_preparation"] is None


# Usage of all calls, with those of routers


NEVER_SENT: dict[str, Any] = {
    "outcome": "busy",
    "provider": None,
    "model": None,
    "reported": None,
    "report_verified": False,
}


def routed(number: int, **changes: Any) -> RunRecord:
    """Routing that says how it ended. Otherwise, a router may have asked a model."""
    return run(number, route_outcome="no_match", **changes)


def usage_of(path: Path, *records: RequestRecord, **filters: Any) -> Any:
    summary = evaluate(path, *records, **filters).summary
    assert summary is not None
    return summary.usage


def tokens_of(usage: Any) -> tuple[int | None, int | None, int | None]:
    return usage.input.tokens, usage.cached_input.tokens, usage.output.tokens


def test_usage_has_every_call_once_by_purpose_and_by_service(path: Path) -> None:
    router = replace(ROUTING_CALL, provider="other", model="other")
    [attempt] = TOOL_RUN.route_attempts
    records = [
        replace(TOOL_RUN, route_attempts=(replace(attempt, model_call=router),)),
        routed(1, skill=StepRecord("other", 0.1, 2.0), model_call=with_usage(TokenUsage(50, 5, 0))),
        refusal(0),
    ]
    usage = usage_of(path, *records)
    assert tokens_of(usage) == (740 + 700 + 1172 + 50, 586, 29 + 40 + 23 + 5)
    assert (usage.model_calls, usage.never_sent, usage.requests_lacking_calls) == (4, 0, 0)
    assert usage.input.complete and usage.cached_input.complete and usage.output.complete
    assert {each.purpose: tokens_of(each) for each in usage.by_purpose} == {
        "routing": (740, 0, 29),
        "conversation": (1872, 586, 63),
        "skill": (50, 0, 5),
    }
    assert [(each.provider, each.model, tokens_of(each)) for each in usage.by_service] == [
        ("local", "small", (1922, 586, 68)),
        ("other", "other", (740, 0, 29)),
    ]


def test_the_model_filter_keeps_the_calls_of_routers_with_another_model(path: Path) -> None:
    router = replace(ROUTING_CALL, model="other")
    [attempt] = TOOL_RUN.route_attempts
    record = replace(TOOL_RUN, route_attempts=(replace(attempt, model_call=router),))
    assert usage_of(path, record, model="small").input.tokens == 740 + 1872
    assert usage_of(path, record, model="other").model_calls == 0


def test_a_call_that_was_never_sent_used_nothing(path: Path) -> None:
    busy = replace(CALL, **NEVER_SENT)
    result = evaluate(
        path, routed(1, model_call=with_usage(TokenUsage(30, 9, 0))), routed(2, model_call=busy)
    )
    assert result.summary is not None
    assert (result.summary.model_calls, result.summary.model_calls_never_sent) == (2, 1)
    usage = result.summary.usage
    assert (usage.input.tokens, usage.input.calls, usage.input.complete) == (30, 1, True)
    assert [(each.model, each.input.tokens) for each in usage.by_service] == [
        ("small", 30),
        (None, 0),
    ]


@pytest.mark.parametrize(
    "call",
    [
        replace(CALL, reported=None, report_verified=False, outcome="failed"),
        with_usage(TokenUsage(9000, 9000, 9000), verified=False),
        # Names no service, but this outcome does not prove that none was asked.
        replace(CALL, **(NEVER_SENT | {"outcome": "failed"})),
    ],
    ids=["missing", "unverified", "unproven"],
)
def test_unknown_usage_is_neither_zero_nor_complete(path: Path, call: Any) -> None:
    alone = usage_of(path, routed(1, model_call=call))
    assert tokens_of(alone) == (None, None, None)
    usage = usage_of(
        path, routed(1, model_call=call), routed(2, model_call=with_usage(TokenUsage(30, 9)))
    )
    assert (usage.input.tokens, usage.input.calls, usage.input.complete) == (30, 1, False)
    # No call said how much was cached.
    assert (usage.cached_input.tokens, usage.cached_input.complete) == (None, False)


def test_requests_that_may_lack_calls_make_the_usage_incomplete(path: Path) -> None:
    early = json.loads(line(run(1)))
    del early["earlier_model_calls"], early["tool_calls"]
    del early["measured_by_nexus"]["route"]["attempts"]
    path.write_bytes(json.dumps(early).encode() + b"\n" + line(TOOL_RUN))
    summary = summarize(read_records(path, 4), "all", None, None, NOW).summary
    assert summary is not None
    usage = summary.usage
    assert usage.requests_lacking_calls == 1
    assert (usage.input.tokens, usage.input.complete) == (30 + 740 + 1872, False)
    lacking = {each.purpose: each.requests_lacking_calls for each in usage.by_purpose}
    assert lacking == {"routing": 1, "conversation": 1}
    # What is not recorded belongs to no model.
    assert [each.input.complete for each in usage.by_service] == [True]


def test_requests_without_a_model_used_no_tokens(path: Path) -> None:
    usage = usage_of(path, refusal(0))
    assert (tokens_of(usage), usage.input.complete) == ((0, 0, 0), True)
    assert usage.by_purpose == usage.by_service == []


# What a request was made for


def without_origin(record: RequestRecord) -> bytes:
    stored = json.loads(line(record))
    del stored["origin"]
    return json.dumps(stored).encode() + b"\n"


def test_requests_are_told_apart_by_their_origin(path: Path) -> None:
    tried = replace(refusal(4), origin="experiment")
    path.write_bytes(
        line(run(1, model_call=with_usage(TokenUsage(30, 9))))
        + line(run(2, origin="evaluation", model_call=with_usage(TokenUsage(500, 50))))
        + line(tried)
        + without_origin(run(3, model_call=with_usage(TokenUsage(7, 1))))
        + without_origin(refusal(5))
    )
    reading = read_records(path, 4)
    assert reading.skipped_lines == 0

    def select(origin: Any) -> Activity:
        return summarize(reading, "all", None, None, NOW, origin=origin)

    everything = select(None).summary
    assert everything is not None
    assert everything.by_origin == {
        "production": 1,
        "evaluation": 1,
        "experiment": 1,
        "not_recorded": 2,
    }
    found = {
        origin: (result.matching, result.summary and result.summary.usage.input.tokens)
        for origin in ("production", "evaluation", "experiment", "not_recorded")
        if (result := select(origin))
    }
    # Earlier requests are not taken for any of the others.
    assert found == {
        "production": (1, 30),
        "evaluation": (1, 500),
        "experiment": (1, 0),
        "not_recorded": (2, 7),
    }


def test_an_earlier_request_says_that_its_origin_is_not_known(path: Path) -> None:
    path.write_bytes(without_origin(run(1)))
    assert only_record(summarize(read_records(path, 4), "all", None, None, NOW))["origin"] is None


# What calls cost


def stored_cost(basis: str, amount: float | None = None, currency: str | None = None) -> Any:
    prices_of = "2027-01-02" if amount is not None else None
    return {"basis": basis, "amount": amount, "currency": currency, "prices_of": prices_of}


def with_cost(number: int, cost: Any, record: RunRecord | None = None) -> bytes:
    stored = json.loads(line(record or routed(number)))
    stored["model_call"]["cost"] = cost
    return json.dumps(stored).encode() + b"\n"


def test_costs_are_added_by_basis_and_currency(path: Path) -> None:
    costs = [
        stored_cost("estimated", 0.25, "USD"),
        stored_cost("estimated", 0.5, "USD"),
        stored_cost("estimated", 2, "EUR"),
        stored_cost("zero_metered"),
        stored_cost("unknown"),
        # An earlier request.
        None,
    ]
    lines = [with_cost(number, cost) for number, cost in enumerate(costs, 1)]
    lines.append(line(routed(9, model_call=replace(CALL, **NEVER_SENT))))
    path.write_bytes(b"".join(lines))
    result = summarize(read_records(path, 4), "all", None, None, NOW).summary
    assert result is not None
    cost = result.usage.cost
    assert [(each.currency, each.amount, each.model_calls) for each in cost.estimated] == [
        ("EUR", 2, 1),
        ("USD", 0.75, 2),
    ]
    assert (cost.zero_metered_model_calls, cost.unknown_model_calls) == (1, 1)
    # The one that was never sent cost nothing, and is not missing.
    assert cost.not_recorded_model_calls == 1
    assert not cost.complete


def test_a_cost_is_complete_only_if_everything_is_known(path: Path) -> None:
    def read_cost(*lines: bytes) -> Any:
        path.write_bytes(b"".join(lines))
        summary = summarize(read_records(path, 4), "all", None, None, NOW).summary
        assert summary is not None
        return summary.usage.cost

    local = with_cost(1, stored_cost("zero_metered"))
    assert read_cost(local).complete
    called = replace(SEARCH, requested_by=None)
    refused = replace(called, outcome="not_executed", reason="invalid_arguments")
    nothing = routed(2, model_call=None, tool_calls=(refused,))
    assert read_cost(local, line(nothing)).complete
    searched = read_cost(local, line(replace(nothing, tool_calls=(called,))))
    assert (searched.unknown_tool_calls, searched.complete) == (1, False)


def test_a_damaged_cost_spoils_only_its_line(path: Path) -> None:
    path.write_bytes(with_cost(1, stored_cost("estimated", -1, "USD")) + line(routed(2)))
    reading = read_records(path, 4)
    assert (numbers(reading), reading.skipped_lines) == ([2], 1)


def called(name: str, credits: float | None, outcome: Any = "completed") -> ToolCallRecord:
    return replace(SEARCH, name=name, outcome=outcome, configured_credits=credits)


def test_credits_are_added_for_each_server_and_never_across_them(path: Path) -> None:
    calls = (
        called("web__search", 1),
        called("web__search", 0.5, "failed"),
        called("web__search", None, "not_executed"),
        called("maps__find__place", 3, "unknown"),
        called("maps__find__place", None),
        called("free__look", 0),
        called("none__look", None),
    )
    more = replace(TOOL_RUN, run_id=RunId("7" * 32), tool_calls=(called("web__search", 2),))
    usage = usage_of(path, replace(TOOL_RUN, tool_calls=calls), more)
    assert [tuple(each.model_dump().values()) for each in usage.credits_by_server] == [
        ("free", 0, 1, 1, True),
        ("maps", 3, 1, 2, False),
        ("none", None, 0, 1, False),
        ("web", 3.5, 3, 3, True),
    ]
    # Credits are no money.
    assert usage.cost.unknown_tool_calls == 7


def test_calls_from_before_credits_are_read_and_are_not_0(path: Path) -> None:
    stored: Any = to_json(TOOL_RUN, NAMES, NOW)
    del stored["tool_calls"][0]["configured_credits"]
    path.write_text(json.dumps(stored) + "\n")
    summary = summarize(read_records(path, 4), "all", None, None, NOW).summary
    assert summary is not None
    [web] = summary.usage.credits_by_server
    assert (web.server, web.credits, web.tool_calls) == ("web", None, 1)
