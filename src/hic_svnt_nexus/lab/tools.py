"""The experiment with a tool: one call by hand, with what came back and how long it took.

It gets a ``Tool`` from its caller and knows no protocol or server. Everything that decides about
the call happens inside the tool, on the same way that an agent will use.
"""

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Callable, Mapping
from datetime import UTC, datetime
from uuid import uuid4

from hic_svnt_nexus.harness.context import ClientId, RunId
from hic_svnt_nexus.harness.records import (
    RunClock,
    RunOutcome,
    RunRecord,
    ToolCallRecord,
    ToolOutcome,
    ToolReason,
    describe_tool_error,
)
from hic_svnt_nexus.harness.tools.contract import Tool, ToolError, ToolResult
from hic_svnt_nexus.lab.events import (
    ArgumentsRefused,
    CallKept,
    Check,
    ExperimentEvent,
    Measurement,
    StepEvent,
    ToolAnswered,
)
from hic_svnt_nexus.lab.fixtures import Call, LastCall
from hic_svnt_nexus.lab.report import ExperimentError, measured, report


def tool_call(
    tool: Tool,
    arguments: Mapping[str, object],
    settings: Mapping[str, object],
    last: LastCall,
    observe: Callable[[RunRecord], None],
) -> AsyncGenerator[ExperimentEvent]:
    """Call ``tool`` once. ``settings`` say which one it is, and never what it is asked.

    ``last`` holds the call afterwards, so that a person can still decide to save it. ``observe``
    gets a record without content, also of a call that failed or was cancelled.
    """
    began = time.monotonic()
    events = _call(tool, arguments, last, began, observe)
    return report("tool-call", settings, events, began=began)


async def _call(
    tool: Tool,
    arguments: Mapping[str, object],
    last: LastCall,
    began: float,
    observe: Callable[[RunRecord], None],
) -> AsyncGenerator[StepEvent]:
    at = datetime.now(UTC)
    clock = RunClock(at, time.monotonic())

    def note(outcome: ToolOutcome, reason: ToolReason | None = None) -> None:
        observe(_describe(tool.definition.name, clock, outcome, reason))

    def keep(outcome: ToolResult | ToolError) -> CallKept:
        seconds = time.monotonic() - began
        return CallKept(last.keep(Call(at, tool.definition, arguments, outcome, seconds)))

    try:
        result = await tool.execute(arguments)
    except ToolError as err:
        note(describe_tool_error(err.code), err.code)
        yield keep(err)
        yield measured("total", time.monotonic() - began)
        if err.problems:
            yield ArgumentsRefused(err.problems)
        raise ExperimentError(err.code) from err
    except asyncio.CancelledError:
        note("unknown", "cancelled")
        raise
    except Exception:
        note("unknown", "defect")
        raise
    note("reported_error" if result.is_error else "completed")
    yield keep(result)
    for step, seconds in result.timings.items():
        yield measured(step, seconds)
    yield measured("total", time.monotonic() - began)
    size = len(json.dumps(result.raw, ensure_ascii=False).encode()) if result.raw else None
    if size is not None:
        yield Measurement("answer_size", size, "bytes")
    yield ToolAnswered(
        text=result.text,
        structured=result.structured,
        omitted=result.omitted,
        truncated=result.truncated,
        raw=result.raw,
    )
    observed = "the tool reported an error" if result.is_error else "no error was reported"
    yield Check("tool_succeeded", not result.is_error, observed)


def _describe(
    name: str, clock: RunClock, outcome: ToolOutcome, reason: ToolReason | None
) -> RunRecord:
    """A run of nothing but this call. Nobody asked a model, and nobody was answered."""
    seconds = clock.elapsed()
    ended: RunOutcome = "failed"
    if outcome in ("completed", "reported_error"):
        ended = "completed"
    elif reason == "cancelled":
        ended = "cancelled"
    call = ToolCallRecord(uuid4().hex, None, name, outcome, reason, 0.0, seconds)
    return RunRecord(
        run_id=RunId(uuid4().hex),
        conversation_id=None,
        client_id=ClientId("lab"),
        started_at=clock.started_at,
        seconds=seconds,
        conversation_held_seconds=None,
        outcome=ended,
        failure=None,
        response=None,
        terminal_event_consumed=False,
        route=None,
        skill=None,
        model_call=None,
        tool_calls=(call,),
        origin="experiment",
    )
