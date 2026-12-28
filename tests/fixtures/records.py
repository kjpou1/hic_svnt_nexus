"""A complete record of a successful run, to be varied with ``dataclasses.replace``."""

from datetime import UTC, datetime

from hic_svnt_nexus.harness.context import ClientId, ConversationId, RunId
from hic_svnt_nexus.harness.inference import InferenceFinished, InferenceTimings, TokenUsage
from hic_svnt_nexus.harness.records import ModelCallRecord, RunRecord, StepRecord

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
