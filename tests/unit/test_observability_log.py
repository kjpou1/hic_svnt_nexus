"""The text of the operational log about requests."""

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from hic_svnt_nexus.harness.context import ClientId, ConversationId, RunId
from hic_svnt_nexus.harness.inference import InferenceFinished, InferenceTimings, TokenUsage
from hic_svnt_nexus.harness.records import (
    ModelCallRecord,
    RefusedRequest,
    RequestRecord,
    RunRecord,
    StepRecord,
)
from hic_svnt_nexus.observability.log import log_record

Log = Callable[[RequestRecord], list[str]]
NOW = datetime(2026, 12, 28, tzinfo=UTC)
CALL = ModelCallRecord(
    offset_seconds=0.1,
    seconds=2.0,
    outcome="completed",
    provider="local",
    model="small",
    first_text_seconds=0.5,
    delivery_seconds=0.25,
    delivery_before_first_text_seconds=0.0,
    text_deltas=2,
    history_turns=0,
    history_turns_sent=0,
    history_characters_sent=0,
    reported=InferenceFinished("stop", TokenUsage(30, 9), InferenceTimings(total_seconds=1.5)),
    report_verified=True,
)
RUN = RunRecord(
    run_id=RunId("r1"),
    conversation_id=ConversationId("c1"),
    client_id=ClientId("test"),
    started_at=NOW,
    seconds=2.5,
    conversation_held_seconds=2.4,
    outcome="completed",
    failure=None,
    response="answered",
    terminal_event_consumed=True,
    route=StepRecord("route", 0.0, 0.1),
    skill=None,
    model_call=CALL,
)
MEASURED = "provider=local model=small result={} first_text_s=0.500 elapsed_s=2.000 "
MEASURED += "delivery_s=0.250 text_deltas=2"


@pytest.fixture
def lines(caplog: pytest.LogCaptureFixture) -> Log:
    caplog.set_level(logging.INFO)

    def log(record: RequestRecord) -> list[str]:
        caplog.clear()
        log_record(record)
        return caplog.messages

    return log


def test_completed_run(lines: Log) -> None:
    reported = (
        "input_tokens=30 cached_input_tokens=unknown output_tokens=9 service_total_s=1.500 "
        "service_load_s=unknown service_prompt_s=unknown service_generation_s=unknown"
    )
    assert lines(RUN) == [
        f"Model call of run r1: {MEASURED.format('stop')} {reported}",
        "Run r1: run_completed after 2.500s",
    ]


def test_unverified_report_has_names_of_its_own(lines: Log) -> None:
    call = replace(CALL, outcome="invalid_response", report_verified=False)
    text = lines(replace(RUN, outcome="failed", failure="model_failed", model_call=call))[0]
    assert text.startswith(f"Model call of run r1: {MEASURED.format('invalid_response')} ")
    assert " unverified_output_tokens=9 " in text
    assert " output_tokens=" not in text
    assert " service_total_s=" not in text


def test_missing_report_is_left_out(lines: Log) -> None:
    call = replace(CALL, outcome="cancelled", reported=None, report_verified=False)
    assert lines(replace(RUN, outcome="cancelled", model_call=call)) == [
        f"Model call of run r1: {MEASURED.format('cancelled')}",
        "Run r1: cancelled after 2.500s",
    ]


def test_run_without_a_model_call(lines: Log) -> None:
    run = replace(RUN, outcome="failed", failure="skill_failed", model_call=None)
    assert lines(run) == ["Run r1: run_failed after 2.500s"]


def test_refused_request(lines: Log) -> None:
    record = RefusedRequest(ClientId("test"), NOW, "conversation_busy")
    assert lines(record) == ["Request refused: conversation_busy"]
