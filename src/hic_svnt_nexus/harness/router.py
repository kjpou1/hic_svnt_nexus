"""Choosing a skill for a request, without executing it."""

import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.skill import SkillCall

if TYPE_CHECKING:
    # Records are made of attempts, so they import this module.
    from hic_svnt_nexus.harness.records import ModelCallRecord

Inconclusive = Literal["uncertain", "ambiguous", "failed"]
"""``uncertain``: something may fit, but the router does not trust its choice, or the request
lacks something that is needed.
``ambiguous``: several skills fit about equally.
``failed``: something that the router needs does not work, such as a service."""

Unrouted = Literal["no_match", "unsupported", Inconclusive]
"""Why there is no skill call.

``no_match``: the router has no opinion, so another one may be asked.
``unsupported``: the router is sure that no skill can do this, which is a decision."""

RouteOutcome = Literal["selected", Unrouted]

RouteReason = Literal[
    "missing_argument",
    "not_in_request",
    "model_call_failed",
    "timeout",
    "empty_answer",
    "answer_truncated",
    "invalid_json",
    "wrong_fields",
    "wrong_type",
    "unknown_label",
    "unknown_language",
    "unknown_value",
]
"""Why a router did not accept what a model had answered, or got no answer.

The first two make a decision ``uncertain``: the model left out something that is needed, or
gave as a copy what the request does not contain. The others make it ``failed``."""

ChainStep = Literal[
    "stopped_selected",
    "stopped_unsupported",
    "stopped_by_policy",
    "continued_no_match",
    "continued_by_policy",
    "chain_ended",
]
"""Why a chain stopped at a router, or asked the next. ``chain_ended``: it would have asked
another one, but there was none."""


@dataclass(frozen=True, slots=True)
class OfferedSkill:
    """A skill that a model could choose, with the names of its arguments."""

    name: str
    arguments: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RouteAttempt:
    """What one router of a chain found. Holds nothing of the request."""

    router: str
    outcome: RouteOutcome
    seconds: float
    then: ChainStep
    # Of the router, and never of the answer. Its offset counts from the start of the attempt.
    model_call: "ModelCallRecord | None" = None
    # What a model could choose from.
    offered: tuple[OfferedSkill, ...] = ()
    # None if the outcome is what the router or its model has decided.
    reason: RouteReason | None = None


@dataclass(frozen=True, slots=True)
class RouteDecision:
    """The skill to execute with its arguments, or the reason why there is none."""

    result: SkillCall | Unrouted
    # Of a chain: the routers that were asked, in order.
    attempts: tuple[RouteAttempt, ...] = ()
    # Of a single router that asked a model.
    model_call: "ModelCallRecord | None" = None
    offered: tuple[OfferedSkill, ...] = ()
    reason: RouteReason | None = None

    @property
    def outcome(self) -> RouteOutcome:
        return "selected" if isinstance(self.result, SkillCall) else self.result


class Router(Protocol):
    """Decides how to handle a request."""

    async def route(self, context: RunContext) -> RouteDecision:
        """Decide, but execute nothing.

        A failure that can be expected is the outcome ``failed``, and the router logs its
        cause. Any exception is a defect and fails the run. A router that waits for a
        service needs a time limit of its own. Cancellation must propagate.
        """
        ...


@dataclass(frozen=True, slots=True)
class PhraseRule:
    """Maps phrases to a skill call. The pattern must match normalized text."""

    pattern: re.Pattern[str]
    call: SkillCall


class PhraseRouter:
    """Deterministic router: the first rule matching the whole request wins.

    Matching keywords instead would answer a question that was not asked, such
    as giving the local time for "what time is it in Tokyo".
    """

    def __init__(self, rules: Iterable[PhraseRule]) -> None:
        self._rules = tuple(rules)

    async def route(self, context: RunContext) -> RouteDecision:
        text = normalize(context.text)
        for rule in self._rules:
            if rule.pattern.fullmatch(text):
                return RouteDecision(rule.call)
        return RouteDecision("no_match")


@dataclass(frozen=True, slots=True)
class RouteStep:
    """The place of one router in a chain."""

    # For the records.
    name: str
    router: Router
    # After which outcomes the next router is asked. After the others, the chain stops.
    passes_on: frozenset[Inconclusive] = frozenset()


class CompositeRouter:
    """Asks several routers in order, each at most once, until one decides.

    ``no_match`` always leads to the next router, and ``unsupported`` never does. For the
    other outcomes, the step says so. If nobody decides, the result is the last outcome that
    was passed on, because ``no_match`` would claim that no router had an idea.

    Nothing is caught here, so no defect or cancellation can look like an outcome.
    """

    def __init__(self, steps: Iterable[RouteStep]) -> None:
        self._steps = tuple(steps)
        names = {step.name for step in self._steps}
        if not names or len(names) != len(self._steps):
            raise ValueError("a chain needs at least one router, and a name for each of them")

    async def route(self, context: RunContext) -> RouteDecision:
        attempts: list[RouteAttempt] = []
        undecided: Unrouted = "no_match"
        for position, step in enumerate(self._steps, start=1):
            began = time.monotonic()
            decision = await step.router.route(context)
            seconds = time.monotonic() - began
            result, is_last = decision.result, position == len(self._steps)
            then: ChainStep
            if isinstance(result, SkillCall):
                then = "stopped_selected"
            elif result == "unsupported":
                then = "stopped_unsupported"
            elif result == "no_match":
                then = "chain_ended" if is_last else "continued_no_match"
            elif result in step.passes_on:
                then = "chain_ended" if is_last else "continued_by_policy"
                undecided = result
            else:
                then = "stopped_by_policy"
            attempts.append(
                RouteAttempt(
                    step.name,
                    decision.outcome,
                    seconds,
                    then,
                    decision.model_call,
                    decision.offered,
                    decision.reason,
                )
            )
            if then in ("stopped_selected", "stopped_unsupported", "stopped_by_policy"):
                return RouteDecision(result, tuple(attempts))
        return RouteDecision(undecided, tuple(attempts))


def normalize(text: str) -> str:
    """Lowercase, and reduce punctuation and whitespace to single spaces."""
    text = text.casefold().replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    return " ".join(re.sub(r"[^\w\s']", " ", text).split())
