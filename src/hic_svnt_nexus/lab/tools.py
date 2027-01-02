"""The experiment with a tool: one call by hand, with what came back and how long it took.

It gets a ``Tool`` from its caller and knows no protocol or server. Everything that decides about
the call happens inside the tool, on the same way that an agent will use.
"""

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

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


@dataclass(frozen=True, slots=True)
class EndedCall:
    """How a call ended, for whoever records it. The Lab itself knows no records."""

    tool: str
    at: datetime
    seconds: float
    result: ToolResult | ToolError | Literal["cancelled", "defect"]


def tool_call(
    tool: Tool,
    arguments: Mapping[str, object],
    settings: Mapping[str, object],
    last: LastCall,
    observe: Callable[[EndedCall], None],
) -> AsyncGenerator[ExperimentEvent]:
    """Call ``tool`` once. ``settings`` say which one it is, and never what it is asked.

    ``last`` holds the call afterwards, so that a person can still decide to save it. ``observe``
    is told how it ended, also if it failed or was cancelled.
    """
    began = time.monotonic()
    events = _call(tool, arguments, last, began, observe)
    return report("tool-call", settings, events, began=began)


async def _call(
    tool: Tool,
    arguments: Mapping[str, object],
    last: LastCall,
    began: float,
    observe: Callable[[EndedCall], None],
) -> AsyncGenerator[StepEvent]:
    at = datetime.now(UTC)

    def note(result: ToolResult | ToolError | Literal["cancelled", "defect"]) -> None:
        observe(EndedCall(tool.definition.name, at, time.monotonic() - began, result))

    def keep(outcome: ToolResult | ToolError) -> CallKept:
        seconds = time.monotonic() - began
        return CallKept(last.keep(Call(at, tool.definition, arguments, outcome, seconds)))

    try:
        result = await tool.execute(arguments)
    except ToolError as err:
        note(err)
        yield keep(err)
        yield measured("total", time.monotonic() - began)
        if err.problems:
            yield ArgumentsRefused(err.problems)
        raise ExperimentError(err.code) from err
    except asyncio.CancelledError:
        note("cancelled")
        raise
    except Exception:
        note("defect")
        raise
    note(result)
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
