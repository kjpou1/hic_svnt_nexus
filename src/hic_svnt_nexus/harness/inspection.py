"""What a model was sent and what it answered, for whoever may see it.

Unlike a record, this holds text of a conversation. So it has types of its own, and reaches
nobody but a ``RunInspector``, which exists only while somebody has asked for it.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from hic_svnt_nexus.harness.context import RunId
from hic_svnt_nexus.harness.records import ModelCallRecord
from hic_svnt_nexus.harness.router import RouteOutcome, RouteReason
from hic_svnt_nexus.harness.skill import Argument, SkillCall

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class InspectedCall:
    """One call of a model, whoever asked and however it ended."""

    run_id: RunId
    began_at: datetime
    record: ModelCallRecord
    # As the provider handed it over; None if it did not, or refused before.
    submitted: bytes | None = field(repr=False)
    # The visible text as it arrived, before anybody has read it. May be incomplete.
    answer: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class DeclaredSkill:
    """What a skill had declared about itself when it was offered to a model."""

    name: str
    description: str
    arguments: tuple[Argument, ...]


@dataclass(frozen=True, slots=True)
class InspectedDecision:
    """What a router made of an answer."""

    run_id: RunId
    # Of the answer.
    call_id: str
    outcome: RouteOutcome
    reason: RouteReason | None
    # Accepted, with its arguments. None if the answer was not, or chose no skill.
    call: SkillCall | None = field(repr=False)
    # All that the model could choose from. Also says what the model is not told, such as
    # which arguments are required.
    declared: tuple[DeclaredSkill, ...] = ()


class RunInspector(Protocol):
    """Takes what belongs to one run. Neither method may wait."""

    def add_call(self, call: InspectedCall) -> None: ...

    def add_decision(self, decision: InspectedDecision) -> None: ...


BeginInspection = Callable[[], RunInspector | None]
"""Called at the start of each run. ``None`` if nobody wants to see it."""


def inspect[T](take: Callable[[T], None], item: T) -> None:
    """Hand over ``item``. Looking at a run must not change its result."""
    try:
        take(item)
    except Exception:
        _LOGGER.exception("Inspecting a run failed")
