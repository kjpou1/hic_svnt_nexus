"""What a model gets to choose a skill: the instructions, and the form of its answer.

Both are assembled once from texts of the application and the declarations of the skills, and
are the same for every request. This module writes no instructions of its own. It does not ask
the model either; see ``LLMRouter``.
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Self

from hic_svnt_nexus.harness.prompts import PromptIdentity
from hic_svnt_nexus.harness.router import Unrouted
from hic_svnt_nexus.harness.skill import Argument, DescribedSkill

_NAME = "routing"


@dataclass(frozen=True, slots=True)
class NoSkill:
    """A label for requests that no skill handles, and what it means for the chain."""

    outcome: Unrouted
    description: str


@dataclass(frozen=True, slots=True)
class RoutingPolicy:
    """The texts of the prompt, and the limits of the call. The skills are added to it."""

    instruction: str
    no_skill: Mapping[str, NoSkill]
    # Asks for the language of the request itself, which is no argument of a skill.
    language_question: str
    languages: Mapping[str, str]
    # For the whole call, including the time that a service needs to load a model.
    timeout: float = 10.0
    # Room for the label and short arguments; texts copied from the request come on top.
    max_output_tokens: int = 200


@dataclass(frozen=True, slots=True)
class RoutingPrompt:
    """Everything about a request to a model that does not depend on what the user said."""

    identity: PromptIdentity
    system: str
    # The JSON schema that the answer has to follow.
    schema: Mapping[str, object]
    # What the skills declared when this was built, so that answers are checked against it.
    skills: Mapping[str, tuple[Argument, ...]]

    @classmethod
    def build(cls, skills: Iterable[DescribedSkill], policy: RoutingPolicy) -> Self:
        """Raise ``ValueError`` if the descriptions cannot be told apart or answered."""
        descriptions: dict[str, str] = {}
        declared: dict[str, tuple[Argument, ...]] = {}
        for skill in skills:
            descriptions[skill.name] = skill.description
            declared[skill.name] = tuple(skill.arguments)
        _check(declared, policy)
        system = "\n".join(
            [
                # Of the application.
                f"{policy.instruction}\n",
                f"language: {policy.language_question} One of: {_list(policy.languages)}.\n",
                "Labels:",
                # Of the skills, in the order of their registration.
                *(_describe(name, descriptions[name], declared[name]) for name in declared),
                # Of the application again. Last, because they stand for everything else.
                *(_describe(name, label.description) for name, label in policy.no_skill.items()),
            ]
        )
        schema: dict[str, object] = {
            "anyOf": [
                *(_branch(name, policy, arguments) for name, arguments in declared.items()),
                *(_branch(name, policy) for name in policy.no_skill),
            ]
        }
        identity = PromptIdentity.of(_NAME, system, json.dumps(schema))
        return cls(identity, system, schema, declared)


def _check(skills: Mapping[str, tuple[Argument, ...]], policy: RoutingPolicy) -> None:
    if not skills:
        raise ValueError("a router with a model needs a skill that describes its arguments")
    if skills.keys() & policy.no_skill.keys():
        raise ValueError("a skill has the name of another label")
    for name, arguments in skills.items():
        if len({argument.name for argument in arguments}) < len(arguments):
            raise ValueError(f"the skill {name} has two arguments with the same name")
        if any(argument.choices is not None and not argument.choices for argument in arguments):
            raise ValueError(f"an argument of the skill {name} has no choices")
        if any(argument.choices and argument.between for argument in arguments):
            raise ValueError(f"an argument of the skill {name} is a choice and a number")


def _describe(label: str, description: str, arguments: Iterable[Argument] = ()) -> str:
    lines = [f"- {label}: {description}"]
    for argument in arguments:
        choices = f" One of: {_list(argument.choices)}." if argument.choices else ""
        lines.append(f"  - {argument.name}: {argument.description}{choices}")
    return "\n".join(lines)


def _list(choices: Mapping[str, str]) -> str:
    return ", ".join(f"{value} ({description})" for value, description in choices.items())


def _branch(
    label: str, policy: RoutingPolicy, arguments: Iterable[Argument] = ()
) -> dict[str, object]:
    """Describe the answer with one label. Everything unknown is ``null``."""
    fields: dict[str, object] = {argument.name: _field(argument) for argument in arguments}
    return _object(
        {
            "intent": {"type": "string", "enum": [label]},
            "language": {"enum": [*policy.languages, None]},
            "arguments": _object(fields),
        }
    )


def _field(argument: Argument) -> dict[str, object]:
    if argument.choices is not None:
        return {"enum": [*argument.choices, None]}
    # The limits of a number are checked afterwards: not every service knows them.
    return {"type": ["integer" if argument.between else "string", "null"]}


def _object(properties: Mapping[str, object]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
