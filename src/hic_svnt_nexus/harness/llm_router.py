"""Choosing a skill and its arguments with one constrained request to a model.

What the model is told is in ``routing_prompt``. Here it is asked, within a time limit, and its
answer is checked and becomes a decision. A new skill changes nothing in either.
"""

import asyncio
import json
import logging
from collections.abc import Iterable, Mapping
from contextlib import aclosing
from dataclasses import replace
from typing import Any, cast

from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.events import RunFailure
from hic_svnt_nexus.harness.generation import ModelCall
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceProvider,
    InferenceRequest,
    Message,
)
from hic_svnt_nexus.harness.inspection import DeclaredSkill, InspectedDecision, inspect
from hic_svnt_nexus.harness.records import ModelCallRecord, RunClock
from hic_svnt_nexus.harness.router import OfferedSkill, RouteDecision, RouteReason, Unrouted
from hic_svnt_nexus.harness.routing_prompt import RoutingPolicy, RoutingPrompt
from hic_svnt_nexus.harness.skill import DescribedSkill, SkillCall

_LOGGER = logging.getLogger(__name__)


class _Unusable(ValueError):
    """An answer that cannot be used. Holds nothing of the answer."""

    def __init__(self, reason: RouteReason, outcome: Unrouted = "failed") -> None:
        super().__init__(reason)
        self.reason: RouteReason = reason
        self.outcome: Unrouted = outcome


class LLMRouter:
    """Asks a model for one label with its arguments, and checks everything it returns.

    It keeps nothing about a request, so runs may use it at the same time. The model sees
    the request as it is, without earlier turns.
    """

    def __init__(
        self,
        provider: InferenceProvider,
        skills: Iterable[DescribedSkill],
        policy: RoutingPolicy,
    ) -> None:
        self._provider = provider
        self._policy = policy
        skills = tuple(skills)
        self._prompt = RoutingPrompt.build(skills, policy)
        self._declared = tuple(
            DeclaredSkill(skill.name, skill.description, tuple(skill.arguments)) for skill in skills
        )
        self._skills = self._prompt.skills
        self._offered = tuple(
            OfferedSkill(name, tuple(argument.name for argument in arguments))
            for name, arguments in self._skills.items()
        )
        self._copies_text = any(
            argument.is_copied for arguments in self._skills.values() for argument in arguments
        )

    async def route(self, context: RunContext) -> RouteDecision:
        call = ModelCall(
            self._provider,
            self._build_request(context.text),
            context.run_id,
            RunClock.start(),
            "routing",
            prompt=self._prompt.identity,
            on_end=context.note_model_call,
            inspector=context.inspector,
        )
        limit = asyncio.timeout(self._policy.timeout)
        result: SkillCall | Unrouted = "failed"
        reason: RouteReason | None = None
        try:
            async with limit, aclosing(call.events()) as events:
                async for _ in events:
                    pass
        except RunFailure as failure:
            reason = _describe_failure(failure, call.record)
        except TimeoutError:
            # Any other one is a defect of the provider.
            if not limit.expired():
                raise
            reason = "timeout"
        else:
            try:
                result = self._read(call.answer, context)
            except _Unusable as unusable:
                result, reason = unusable.outcome, unusable.reason
        if result == "failed":
            _LOGGER.warning("Routing of run %s failed: %s", context.run_id, reason)
        record = call.record
        if reason == "timeout" and record is not None:
            # The call itself only noticed that it was cancelled.
            record = replace(record, outcome="timeout")
        decision = RouteDecision(result, model_call=record, offered=self._offered, reason=reason)
        if context.inspector is not None:
            chosen = result if isinstance(result, SkillCall) else None
            inspect(
                context.inspector.add_decision,
                InspectedDecision(
                    context.run_id, call.call_id, decision.outcome, reason, chosen, self._declared
                ),
            )
        return decision

    def _build_request(self, text: str) -> InferenceRequest:
        # A copied text has at most about as many tokens as characters.
        room = len(text) if self._copies_text else 0
        return InferenceRequest(
            (Message("system", self._prompt.system), Message("user", text)),
            GenerationOptions(
                self._policy.max_output_tokens + room, temperature=0, seed=0, presence_penalty=0
            ),
            self._prompt.schema,
        )

    def _read(self, answer: str, context: RunContext) -> SkillCall | Unrouted:
        """Return the decision in ``answer``, or raise ``_Unusable``."""
        try:
            content: object = json.loads(answer)
        except (ValueError, RecursionError):
            raise _Unusable("invalid_json") from None
        decision = _fields(content, {"intent", "language", "arguments"})
        label, language = decision["intent"], decision["language"]
        if not isinstance(label, str):
            raise _Unusable("wrong_type")
        if language is not None and not _is_one_of(language, self._policy.languages):
            raise _Unusable("unknown_language")
        if label in self._policy.no_skill:
            _fields(decision["arguments"], set())
            return self._policy.no_skill[label].outcome
        if label not in self._skills:
            raise _Unusable("unknown_label")
        declared = self._skills[label]
        given = _fields(decision["arguments"], {argument.name for argument in declared})
        arguments: dict[str, object] = {}
        for argument in declared:
            value = given[argument.name]
            if value is None:
                if argument.required:
                    raise _Unusable("missing_argument", "uncertain")
                continue
            if argument.between is not None:
                # JSON has no other type for true, but Python counts it as a number.
                if type(value) is not int:
                    raise _Unusable("wrong_type")
                if not argument.between[0] <= value <= argument.between[1]:
                    raise _Unusable("unknown_value", "uncertain")
                arguments[argument.name] = value
                continue
            if not isinstance(value, str):
                raise _Unusable("wrong_type")
            if argument.choices is None:
                # Models invent missing details, or change what they copy.
                if not value.strip() or value not in context.text:
                    raise _Unusable("not_in_request", "uncertain")
            elif value not in argument.choices:
                raise _Unusable("unknown_value")
            arguments[argument.name] = value
        # A client that knows the language, such as speech recognition, is not overruled.
        return SkillCall(
            label, arguments, cast(str | None, language) if context.language is None else None
        )


def _describe_failure(failure: RunFailure, record: ModelCallRecord | None) -> RouteReason:
    """Tell a call that failed from one that ended well without a usable text."""
    if record is None or record.outcome != "completed":
        return "model_call_failed"
    return "answer_truncated" if failure.code == "answer_truncated" else "empty_answer"


def _fields(value: object, names: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(cast(dict[str, Any], value)) != names:
        raise _Unusable("wrong_fields")
    return cast(dict[str, Any], value)


def _is_one_of(value: object, choices: Mapping[str, str]) -> bool:
    return isinstance(value, str) and value in choices
