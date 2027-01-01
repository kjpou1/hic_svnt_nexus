"""Judging foreign schemas, and arguments by them.

A schema is input from somebody else that our code executes. So nothing here loads anything,
evaluates patterns, or runs without a limit.
"""

import json
import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from jsonschema import Draft202012Validator, SchemaError
from jsonschema.exceptions import ValidationError
from jsonschema.validators import extend, validator_for
from referencing import Registry

from hic_svnt_nexus.integrations.mcp.contact import RemoteTool

MAX_SCHEMA = 64 * 1024
MAX_DESCRIPTION = 20_000
MAX_DEPTH = 20
MAX_ARGUMENTS = 100_000
_MAX_CHECKS = 50_000
_MAX_PROBLEMS = 20
_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
# Control characters, and those that change the direction of a text and so what it seems to say.
_HIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
_REFERENCES = ("$ref", "$dynamicRef", "$recursiveRef")
# They need patterns, whose evaluation can take forever. Only the server checks them.
_NOT_CHECKED = ("pattern", "patternProperties", "unevaluatedProperties", "unevaluatedItems")


def find_defect(tool: RemoteTool, secret: str | None) -> str | None:
    """Return why ``tool`` cannot be offered, as a fixed word."""
    if secret and secret in tool.name:
        # First, because the name is shown together with most other defects.
        return "contains_key"
    if not _NAME.fullmatch(tool.name):
        return "name"
    if len(tool.description) > MAX_DESCRIPTION:
        return "description_too_long"
    if _measure_depth(tool.input_schema) > MAX_DEPTH:
        return "schema_too_deep"
    text = json.dumps(tool.input_schema, ensure_ascii=False)
    if len(text) > MAX_SCHEMA:
        return "schema_too_long"
    strings = [tool.description, *_list_strings(tool.input_schema)]
    if any(_HIDDEN.search(string) for string in strings):
        return "hidden_characters"
    if secret and any(secret in string for string in strings):
        return "contains_key"
    if _has_foreign_reference(tool.input_schema):
        return "foreign_reference"
    if tool.input_schema.get("type") != "object":
        return "schema_invalid"
    try:
        _find_base(tool.input_schema).check_schema(tool.input_schema)
    except (SchemaError, RecursionError):
        return "schema_invalid"
    return None


def find_problems(
    schema: Mapping[str, object], arguments: Mapping[str, object]
) -> tuple[tuple[str, str], ...]:
    """Return each argument that breaks a rule, with the name of the rule. Never the value."""
    if _measure_depth(arguments) > MAX_DEPTH:
        return (("", "too_deep"),)
    try:
        if len(json.dumps(arguments, allow_nan=False)) > MAX_ARGUMENTS:
            return (("", "too_long"),)
    except (TypeError, ValueError):
        return (("", "no_json"),)
    checks = 0

    def limit(rule: Callable[..., Any]) -> Callable[..., Iterator[ValidationError]]:
        def limited(*args: Any) -> Iterator[ValidationError]:
            nonlocal checks
            checks += 1
            if checks > _MAX_CHECKS:
                raise _TooMuchWorkError
            yield from rule(*args) or ()

        return limited

    base = _find_base(schema)
    rules = {name: limit(rule) for name, rule in base.VALIDATORS.items()}
    rules |= dict.fromkeys(_NOT_CHECKED, _accept)
    additional = rules.get("additionalProperties", _accept)

    def check_additional(validator: Any, value: Any, instance: Any, parent: Any) -> Any:
        # It would evaluate the patterns beside it.
        return (
            () if "patternProperties" in parent else additional(validator, value, instance, parent)
        )

    rules["additionalProperties"] = check_additional
    # With a registry of our own. By default, references are loaded from the network.
    validator = extend(base, rules)(dict(schema), registry=Registry())
    found: list[tuple[str, str]] = []
    try:
        for error in validator.iter_errors(dict(arguments)):
            found.append(_describe(error))
            if len(found) == _MAX_PROBLEMS:
                break
    except _TooMuchWorkError:
        return (("", "schema_too_complex"),)
    except Exception:  # noqa: BLE001 - the schema is foreign, and may cause any
        # Such as a reference without a target, or one that never ends.
        return (("", "schema_not_usable"),)
    return tuple(found)


class _TooMuchWorkError(Exception):
    """A small schema can demand endless work."""


def _accept(*_: Any) -> Iterator[ValidationError]:
    return iter(())


def _describe(error: ValidationError) -> tuple[str, str]:
    path = ".".join(str(part) for part in error.absolute_path)
    rule = str(error.validator)
    if rule == "required" and isinstance(error.instance, dict):
        required: Any = error.validator_value
        missing = [name for name in required if name not in error.instance]
        # One error for each missing argument, and its message has the name.
        name = next((n for n in missing if error.message.startswith(repr(n))), "")
        path = ".".join(part for part in (path, name) if part)
    return path[:200], rule


def _find_base(schema: Mapping[str, object]) -> Any:
    return validator_for(schema, default=Draft202012Validator)


def _measure_depth(value: object) -> int:
    """Without recursion, because the depth is what is in question. Stops above the limit."""
    depth, level = 0, [value]
    while level and depth <= MAX_DEPTH:
        depth += 1
        level = [child for item in level for child in _list_children(item)]
    return depth


def _list_children(value: object) -> list[object]:
    if isinstance(value, Mapping):
        return list(value.values())
    return list(value) if isinstance(value, list | tuple) else []


def _list_strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    if isinstance(value, Mapping):
        yield from (key for key in value if isinstance(key, str))
    for child in _list_children(value):
        yield from _list_strings(child)


def _has_foreign_reference(value: object) -> bool:
    if isinstance(value, Mapping):
        for name in _REFERENCES:
            target = value.get(name)
            if isinstance(target, str) and not target.startswith("#"):
                return True
    return any(_has_foreign_reference(child) for child in _list_children(value))
