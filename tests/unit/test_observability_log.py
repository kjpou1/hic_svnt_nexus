"""The text of the operational log about requests."""

import logging
from collections.abc import Callable
from dataclasses import replace

import pytest
from fixtures.records import CALL, NOW, RUN

from hic_svnt_nexus.harness.context import ClientId
from hic_svnt_nexus.harness.records import RefusedRequest, RequestRecord
from hic_svnt_nexus.harness.router import RouteAttempt
from hic_svnt_nexus.observability.log import log_record

Log = Callable[[RequestRecord], list[str]]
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


def test_route_with_every_router_that_was_asked(lines: Log) -> None:
    attempts = (
        RouteAttempt("phrases", "no_match", 0.001, "continued_no_match"),
        RouteAttempt("small", "uncertain", 0.25, "chain_ended"),
    )
    phrases = "phrases=no_match,continued_no_match,0.001s"
    run = replace(RUN, route_outcome="uncertain", route_attempts=attempts, model_call=None)
    assert lines(run) == [
        f"Route of run r1: outcome=uncertain {phrases} small=uncertain,chain_ended,0.250s",
        "Run r1: run_completed after 2.500s",
    ]


def test_refused_request(lines: Log) -> None:
    record = RefusedRequest(ClientId("test"), NOW, "conversation_busy")
    assert lines(record) == ["Request refused: conversation_busy"]
