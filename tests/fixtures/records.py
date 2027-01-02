"""Complete records of successful runs, to be varied with ``dataclasses.replace``."""

from dataclasses import replace
from datetime import UTC, datetime

from hic_svnt_nexus.harness.context import ClientId, ConversationId, RunId
from hic_svnt_nexus.harness.inference import InferenceFinished, InferenceTimings, TokenUsage
from hic_svnt_nexus.harness.records import (
    ModelCallRecord,
    RunRecord,
    StepRecord,
    ToolCallRecord,
)
from hic_svnt_nexus.harness.router import RouteAttempt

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


# A run with a tool, all invented: a router asks a model, then the model asks for a search, and
# a second call answers with its result.
ROUTING_CALL = replace(
    CALL,
    offset_seconds=0.01,
    seconds=0.4,
    first_text_seconds=0.3,
    reported=InferenceFinished("stop", TokenUsage(740, 29, 0)),
    call_id="1" * 32,
    purpose="routing",
)
ASKING_CALL = replace(
    CALL,
    offset_seconds=0.5,
    seconds=1.0,
    first_text_seconds=None,
    delivery_before_first_text_seconds=None,
    text_deltas=0,
    reported=InferenceFinished("stop", TokenUsage(700, 40, 0)),
    call_id="2" * 32,
    purpose="conversation",
)
SEARCH = ToolCallRecord(
    call_id="3" * 32,
    requested_by="2" * 32,
    name="web__search",
    outcome="completed",
    offset_seconds=1.5,
    seconds=0.9,
    result_sent_to="4" * 32,
)
ANSWERING_CALL = replace(
    CALL,
    offset_seconds=2.4,
    seconds=1.1,
    first_text_seconds=0.6,
    reported=InferenceFinished("stop", TokenUsage(1172, 23, 586)),
    call_id="4" * 32,
    purpose="conversation",
)
TOOL_RUN = replace(
    RUN,
    run_id=RunId("5" * 32),
    conversation_id=ConversationId("6" * 32),
    seconds=3.5,
    conversation_held_seconds=3.5,
    route=StepRecord("route", 0.0, 0.5),
    route_outcome="no_match",
    route_attempts=(RouteAttempt("small", "no_match", 0.5, "chain_ended", ROUTING_CALL),),
    earlier_model_calls=(ASKING_CALL,),
    tool_calls=(SEARCH,),
    model_call=ANSWERING_CALL,
)
