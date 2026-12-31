"""Finds everything stored about one run: its model calls, decisions and voice turn.

It only looks at lines that ``diagnostics.py`` hands over in its thread. All of it may hold
what was said.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from hic_svnt_nexus.observability.turn_history import (
    DeviceMoment,
    StoredTurn,
    parse_line,
    read_turn,
)


@dataclass(frozen=True, slots=True)
class StoredCall:
    call_id: str
    purpose: str | None
    began_at: datetime
    # As in the request records.
    measurements: Mapping[str, object]
    # The body of the request, character for character. None if it was not handed over or is
    # among the omitted.
    submitted: str | None = field(repr=False)
    answer: str | None = field(repr=False)
    # What was too large to be stored, with its size in bytes.
    omitted: Mapping[str, int]
    # If any, the texts are not exactly what was sent or received.
    secrets_removed: int


@dataclass(frozen=True, slots=True)
class StoredDecision:
    call_id: str
    outcome: str
    reason: str | None
    skill: str | None
    arguments: Mapping[str, object] | None = field(repr=False)
    language: str | None
    # The skills that were offered, each with its description and arguments.
    declared: tuple[Mapping[str, object], ...]
    secrets_removed: int


@dataclass(frozen=True, slots=True)
class RunDetail:
    run_id: str
    # In the order in which they began.
    calls: tuple[StoredCall, ...]
    decisions: tuple[StoredDecision, ...]
    # Only for a device, and only if voice turns are stored too.
    turn: StoredTurn | None
    events: tuple[DeviceMoment, ...] = ()


def find_run(lines: Iterable[bytes], run_id: str, oldest: datetime) -> RunDetail | None:
    """Return what is stored about the run, or ``None`` if that is nothing."""
    expected = run_id.encode()
    calls: list[StoredCall] = []
    decisions: list[StoredDecision] = []
    turn: StoredTurn | None = None
    for line in lines:
        if expected not in line:
            continue
        try:
            if (stored := parse_line(line, "turn", oldest)) is not None:
                found = read_turn(stored)
                turn = found if found.record.run_id == run_id else turn
            elif (stored := parse_line(line, "inference_call", oldest)) is not None:
                calls += [_read_call(stored)] if stored["run_id"] == run_id else []
            elif (stored := parse_line(line, "route_decision", oldest)) is not None:
                decisions += [_read_decision(stored)] if stored["run_id"] == run_id else []
        except (ValueError, TypeError, KeyError):
            continue  # Damaged, or written by another version.
    if not calls and not decisions and turn is None:
        return None
    calls.sort(key=lambda call: call.began_at)
    return RunDetail(run_id, tuple(calls), tuple(decisions), turn)


def _read_call(stored: dict[str, Any]) -> StoredCall:
    measurements = dict(stored["measurements"])
    return StoredCall(
        str(measurements["call_id"]),
        measurements["purpose"],
        datetime.fromisoformat(stored["began_at"]),
        measurements,
        stored["submitted"],
        stored["answer"],
        dict(stored["omitted"]),
        int(stored["secrets_removed"]),
    )


def _read_decision(stored: dict[str, Any]) -> StoredDecision:
    return StoredDecision(
        str(stored["call_id"]),
        str(stored["outcome"]),
        stored["reason"],
        stored["skill"],
        stored["arguments"],
        stored["language"],
        tuple(stored.get("declared", ())),
        int(stored["secrets_removed"]),
    )
