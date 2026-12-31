"""Choosing a skill and its arguments with one constrained request to a model.

Everything that depends on a skill comes from its own description, so a new skill changes
nothing here.
"""

import asyncio
import json
import logging
from collections.abc import Iterable, Mapping
from contextlib import aclosing
from dataclasses import dataclass, replace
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
from hic_svnt_nexus.harness.prompts import PromptIdentity
from hic_svnt_nexus.harness.records import ModelCallRecord, RunClock
from hic_svnt_nexus.harness.router import RouteDecision, RouteReason, Unrouted
from hic_svnt_nexus.harness.skill import Argument, DescribedSkill, SkillCall

_LOGGER = logging.getLogger(__name__)
_PROMPT_NAME = "routing"


@dataclass(frozen=True, slots=True)
class NoSkill:
    """A label for requests that no skill handles, and what it means for the chain."""

    outcome: Unrouted
    description: str


@dataclass(frozen=True, slots=True)
class RoutingPolicy:
    """The texts of the prompt, and its limits. The skills are added to it."""

    instruction: str
    no_skill: Mapping[str, NoSkill]
    # Asks for the language of the request itself, which is no argument of a skill.
    language_question: str
    languages: Mapping[str, str]
    # For the whole call, including the time that a service needs to load a model.
    timeout: float = 10.0
    # Room for the label and short arguments; texts copied from the request come on top.
    max_output_tokens: int = 200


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
        descriptions: dict[str, str] = {}
        self._skills: dict[str, tuple[Argument, ...]] = {}
        for skill in skills:
            descriptions[skill.name] = skill.description
            self._skills[skill.name] = tuple(skill.arguments)
        _check(self._skills, policy)
        self._copies_text = any(
            argument.choices is None
            for arguments in self._skills.values()
            for argument in arguments
        )
        self._system = "\n".join(
            [
                f"{policy.instruction}\n",
                f"language: {policy.language_question} One of: {_list(policy.languages)}.\n",
                "Labels:",
                *(_describe(name, descriptions[name], self._skills[name]) for name in self._skills),
                *(_describe(name, label.description) for name, label in policy.no_skill.items()),
            ]
        )
        self._schema: dict[str, object] = {
            "anyOf": [
                *(self._branch(name, arguments) for name, arguments in self._skills.items()),
                *(self._branch(name) for name in policy.no_skill),
            ]
        }
        self._identity = PromptIdentity.of(_PROMPT_NAME, self._system, json.dumps(self._schema))

    async def route(self, context: RunContext) -> RouteDecision:
        call = ModelCall(
            self._provider,
            self._build_request(context.text),
            context.run_id,
            RunClock.start(),
            "routing",
            prompt=self._identity,
            on_end=context.note_model_call,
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
        return RouteDecision(result, model_call=record, offered=tuple(self._skills), reason=reason)

    def _build_request(self, text: str) -> InferenceRequest:
        # A copied text has at most about as many tokens as characters.
        room = len(text) if self._copies_text else 0
        return InferenceRequest(
            (Message("system", self._system), Message("user", text)),
            GenerationOptions(
                self._policy.max_output_tokens + room, temperature=0, seed=0, presence_penalty=0
            ),
            self._schema,
        )

    def _branch(self, label: str, arguments: Iterable[Argument] = ()) -> dict[str, object]:
        """Describe the answer with one label. Everything unknown is ``null``."""
        fields: dict[str, object] = {
            argument.name: {"type": ["string", "null"]}
            if argument.choices is None
            else {"enum": [*argument.choices, None]}
            for argument in arguments
        }
        return _object(
            {
                "intent": {"type": "string", "enum": [label]},
                "language": {"enum": [*self._policy.languages, None]},
                "arguments": _object(fields),
            }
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


def _check(skills: Mapping[str, tuple[Argument, ...]], policy: RoutingPolicy) -> None:
    """Raise ``ValueError`` if the descriptions cannot be told apart or answered."""
    if not skills:
        raise ValueError("a router with a model needs a skill that describes its arguments")
    if skills.keys() & policy.no_skill.keys():
        raise ValueError("a skill has the name of another label")
    for name, arguments in skills.items():
        if len({argument.name for argument in arguments}) < len(arguments):
            raise ValueError(f"the skill {name} has two arguments with the same name")
        if any(argument.choices is not None and not argument.choices for argument in arguments):
            raise ValueError(f"an argument of the skill {name} has no choices")


def _describe(label: str, description: str, arguments: Iterable[Argument] = ()) -> str:
    lines = [f"- {label}: {description}"]
    for argument in arguments:
        choices = f" One of: {_list(argument.choices)}." if argument.choices else ""
        lines.append(f"  - {argument.name}: {argument.description}{choices}")
    return "\n".join(lines)


def _list(choices: Mapping[str, str]) -> str:
    return ", ".join(f"{value} ({description})" for value, description in choices.items())


def _object(properties: Mapping[str, object]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _fields(value: object, names: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(cast(dict[str, Any], value)) != names:
        raise _Unusable("wrong_fields")
    return cast(dict[str, Any], value)


def _is_one_of(value: object, choices: Mapping[str, str]) -> bool:
    return isinstance(value, str) and value in choices
