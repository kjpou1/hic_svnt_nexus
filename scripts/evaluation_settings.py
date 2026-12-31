"""Describes the settings of an evaluation for its results, which are committed to Git.

So a value is written only if its setting is in ``PERMITTED``. Of any other one, only the name
is, and whether it had a value. That also holds for settings which are added later.
"""

from collections.abc import Iterable, Mapping
from fnmatch import fnmatchcase
from typing import Any

from pydantic import BaseModel

from hic_svnt_nexus.core.config import Settings
from hic_svnt_nexus.harness.prompts import fingerprint

# Numbers, switches and fixed words only. Never an address, a path, a text, a time zone, or a
# name that somebody has chosen. "*" stands for the name of a skill.
PERMITTED = (
    "assistant.max_conversations",
    "assistant.max_message_length",
    "assistant.max_turns",
    "inference.enabled",
    "inference.max_history_characters",
    "inference.max_output_tokens",
    "observability.inference_diagnostics.enabled",
    "observability.jsonl.enabled",
    "observability.jsonl.max_bytes",
    "observability.jsonl.max_files",
    "routing.llm.enabled",
    "skills.*.language_mode",
    "skills.*.languages",
    "skills.*.voice_mode",
    "voice.diagnostics.enabled",
    "voice.diagnostics.max_megabytes",
    "voice.diagnostics.retention_hours",
    "voice.enabled",
    "voice.languages",
    "voice.min_language_probability",
)
# Written as the fingerprint that the records of model calls have too.
PROMPTS = ("inference.system_prompt",)
WITHHELD = "withheld"
_ABSENT = object()


class UnexplainedChangeError(ValueError):
    """Settings were changed without a reason. The message has their names, and no values."""


def flatten(value: object, name: str = "") -> dict[str, object]:
    """Return all single settings by their complete name, such as ``routing.llm.enabled``."""
    if isinstance(value, BaseModel):
        parts = {field: getattr(value, field) for field in type(value).model_fields}
    elif name == "skills" and isinstance(value, Mapping):
        parts = dict(value)
    else:
        return {name: value}
    return {
        inner: found
        for part, content in parts.items()
        for inner, found in flatten(content, f"{name}.{part}" if name else part).items()
    }


def list_overrides(
    configured: Settings, used: Settings, reasons: Mapping[str, str]
) -> list[dict[str, Any]]:
    """Compare both, and describe each setting in ``reasons``, also one that was the same.

    A name in ``reasons`` may be a whole section, and contain ``*`` for each skill. Raises
    ``UnexplainedChangeError`` if anything else differs.
    """
    before, after = flatten(configured), flatten(used)
    changed = {
        name
        for name in before.keys() | after.keys()
        if before.get(name, _ABSENT) != after.get(name, _ABSENT)
    }
    names = {
        name: reason
        for pattern, reason in reasons.items()
        for name in _expand(pattern, configured.skills.keys() | used.skills.keys())
    }
    unexplained = sorted(c for c in changed if not any(_is_within(c, name) for name in names))
    if unexplained:
        raise UnexplainedChangeError(
            f"the evaluation changes settings without a reason: {', '.join(unexplained)}"
        )
    return [
        {
            "setting": name,
            "configured": show(name, _find(configured, name)),
            "used": show(name, _find(used, name)),
            "changed": any(_is_within(c, name) for c in changed),
            "reason": reason,
        }
        for name, reason in names.items()
    ]


def describe_settings(used: Settings, patterns: tuple[str, ...]) -> dict[str, Any]:
    """Return the settings with these names, as far as their values are permitted."""
    return {
        name: show(name, _find(used, name))
        for pattern in patterns
        for name in _expand(pattern, used.skills.keys())
    }


def show(name: str, value: Any) -> Any:
    """Return what may be written of ``value``."""
    if value is None or value in ((), {}):
        return "none"
    if name in PROMPTS:
        return f"prompt {fingerprint(value)}"
    if any(fnmatchcase(name, pattern) for pattern in PERMITTED):
        return list(value) if isinstance(value, tuple) else value
    if isinstance(value, BaseModel) and _is_default(value):
        return "defaults"
    return WITHHELD


def _is_default(value: BaseModel) -> bool:
    fields = type(value).model_fields.values()
    return not any(field.is_required() for field in fields) and value == type(value)()


def _expand(pattern: str, skills: Iterable[str]) -> list[str]:
    return (
        [pattern.replace("*", skill) for skill in sorted(skills)] if "*" in pattern else [pattern]
    )


def _is_within(name: str, section: str) -> bool:
    return name == section or name.startswith(f"{section}.")


def _find(settings: Settings, name: str) -> Any:
    value: Any = settings
    for part in name.split("."):
        value = value.get(part) if isinstance(value, Mapping) else getattr(value, part, None)
    return value
