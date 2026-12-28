"""What all experiments share: their beginning, their end, and how they give up."""

import logging
import math
import time
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from datetime import UTC, datetime
from importlib.metadata import version
from typing import Literal

from hic_svnt_nexus.lab.events import (
    Check,
    ErrorCode,
    ExperimentEvent,
    ExperimentFinished,
    ExperimentStarted,
    Measurement,
    Outcome,
    StepEvent,
)

_LOGGER = logging.getLogger(__name__)


class ExperimentError(Exception):
    """The experiment cannot continue."""

    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code)
        self.code: ErrorCode = code


async def report(
    name: str,
    settings: Mapping[str, object],
    events: AsyncGenerator[StepEvent],
    *,
    began: float,
    device_id: str | None = None,
    device_version: str | None = None,
) -> AsyncGenerator[ExperimentEvent]:
    """Add the beginning and the end to ``events``, the steps of an experiment.

    They give up with ``ExperimentError``. Anything else that they raise is a defect.
    ``began`` is the ``time.monotonic()`` to which all their times refer.
    """
    subject = f"{name} with {device_id}" if device_id else name
    _LOGGER.info("Experiment %s started", subject)
    outcome: Outcome | Literal["cancelled"] = "cancelled"
    error: ErrorCode | None = None
    try:
        yield ExperimentStarted(
            name,
            device_id,
            device_version,
            version("hic-svnt-nexus"),
            settings,
            datetime.now(UTC).isoformat(),
        )
        passed = True
        try:
            async with aclosing(events):
                async for event in events:
                    if isinstance(event, Check):
                        passed = passed and event.passed
                    yield event
        except ExperimentError as err:
            error = err.code
        except Exception:
            _LOGGER.exception("Experiment %s has a defect", name)
            error = "internal_error"
        outcome = "error" if error else "passed" if passed else "failed"
        yield ExperimentFinished(outcome, error, round(time.monotonic() - began, 3))
    finally:
        await events.aclose()
        result = f"{outcome} ({error})" if error else outcome
        _LOGGER.info("Experiment %s: %s", subject, result)


def measured(name: str, seconds: float) -> Measurement:
    return Measurement(name, round(seconds, 3), "s")


def dbfs(level: float) -> float:
    """Convert the level of 16-bit samples to decibels, where 0 is the loudest."""
    return round(20 * math.log10(max(level, 1) / 32768), 1)
