"""Finds stored voice turns: which ones match, how configurations compare, and one in full.

It only looks at lines that ``diagnostics.py`` hands over in its thread. A list never has
what was said; only a single turn does.
"""

import hashlib
import heapq
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median
from typing import Any, get_args

from pydantic import TypeAdapter

from hic_svnt_nexus.voice.models import Playback, VoiceTurnRecord

SCHEMA_VERSION = 1
MAX_LISTED = 200
MAX_EVENTS = 100
# Events of the device this long before and after a turn belong to its story.
EVENT_MARGIN = timedelta(seconds=5)
UNANSWERED = "unanswered"
"""Selects every outcome except ``answered``."""
PLAYBACK_CUT = "playback_cut"
"""The reason if somebody interrupted an answer, which is no failure of a turn."""

_RECORD = TypeAdapter(VoiceTurnRecord)


@dataclass(frozen=True, slots=True)
class TurnFilter:
    """What to look for; ``None`` stands for everything."""

    device: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    # Also ``unanswered``; or ``played``, ``cut`` or ``unconfirmed`` for answered turns.
    outcome: str | None = None
    reason: str | None = None
    configuration: str | None = None
    # The turn that led to this run. All others are ignored, also in what does not depend on
    # the filters, so that the answer is about this turn only.
    run_id: str | None = None
    # How the identifier of the run begins, or all of it. A filter like the others above.
    run_prefix: str | None = None


@dataclass(frozen=True, slots=True)
class StoredTurn:
    record: VoiceTurnRecord
    # Of the values below. Revisions begin again at 1 with each start of Nexus.
    configuration: str | None
    values: Mapping[str, object]
    start_id: str
    # Its retention counts from here.
    recorded_at: datetime
    texts: Mapping[str, str] = field(repr=False)
    # Names of texts that were cut.
    shortened: tuple[str, ...] = ()
    # If any, the texts are not exactly what was said. None for turns that were stored before
    # Nexus looked for secrets in them.
    secrets_removed: int | None = None


@dataclass(frozen=True, slots=True)
class ListedTurn:
    record: VoiceTurnRecord
    configuration: str | None


@dataclass(frozen=True, slots=True)
class ConfigurationSummary:
    """All turns of the device and period with the same values, whatever their outcome."""

    configuration: str
    values: Mapping[str, object]
    revisions: tuple[int, ...]
    first: datetime
    turns: int
    # How far they came. A reply that only says that there is no answer counts nowhere here.
    generated: int
    synthesized: int
    # What the device said about the answers that it was sent. Only the first is a success.
    playback_confirmed: int
    playback_cut: int
    playback_unconfirmed: int
    # Why playback of an answer was not confirmed for the others, most frequent first.
    reasons: Mapping[str, int]
    # Until the answer was ready, whatever became of its playback.
    median_response_seconds: float | None


@dataclass(frozen=True, slots=True)
class TurnList:
    # Latest first.
    turns: tuple[ListedTurn, ...]
    matching: int
    # Those that can be chosen, whatever the filters.
    devices: tuple[str, ...]
    reasons: tuple[str, ...]
    configurations: tuple[ConfigurationSummary, ...]
    # Damaged, or written by another version.
    skipped_lines: int
    # When the first of the turns that were considered must not be shown any more.
    expires_at: datetime | None


@dataclass(frozen=True, slots=True)
class DeviceMoment:
    at: datetime
    type: str
    details: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class TurnDetail:
    turn: StoredTurn
    events: tuple[DeviceMoment, ...]


class _Group:
    def __init__(self, turn: StoredTurn) -> None:
        self.values = turn.values
        self.first = turn.record.started_at
        self.revisions: set[int] = set()
        self.turns = self.generated = self.synthesized = 0
        self.playback: Counter[str] = Counter()
        self.reasons: Counter[str] = Counter()
        self.responses: list[float] = []

    def add(self, record: VoiceTurnRecord) -> None:
        self.first = min(self.first, record.started_at)
        if record.settings_revision is not None:
            self.revisions.add(record.settings_revision)
        self.turns += 1
        completed = {stage.name for stage in record.stages if stage.outcome == "completed"}
        # The stage of a run without an answer is not completed, although that may be spoken.
        generated = "run" in completed
        synthesized = generated and "tts" in completed
        self.generated += generated
        self.synthesized += synthesized
        if synthesized:
            self.playback[record.playback] += 1
            if record.response_seconds is not None:
                self.responses.append(record.response_seconds)
        if not synthesized or record.playback != "played":
            cut = synthesized and record.playback == "cut"
            self.reasons[record.failure or (PLAYBACK_CUT if cut else record.outcome)] += 1

    def summarize(self, configuration: str) -> ConfigurationSummary:
        return ConfigurationSummary(
            configuration,
            self.values,
            tuple(sorted(self.revisions)),
            self.first,
            self.turns,
            self.generated,
            self.synthesized,
            self.playback["played"],
            self.playback["cut"],
            self.playback["unconfirmed"],
            dict(self.reasons.most_common()),
            median(self.responses) if self.responses else None,
        )


def search(
    lines: Iterable[bytes], wanted: TurnFilter, now: datetime, retention: timedelta
) -> TurnList:
    """List the turns that match. What was recorded longer ago than ``retention`` is ignored."""
    oldest = now - retention
    earliest: datetime | None = None
    latest: list[tuple[datetime, int, ListedTurn]] = []
    matching = skipped = 0
    devices: set[str] = set()
    reasons: set[str] = set()
    groups: dict[str, _Group] = {}
    for number, line in enumerate(lines):
        try:
            stored = parse_line(line, "turn", oldest)
            if stored is None:
                continue
            turn = read_turn(stored)
        except (ValueError, TypeError, KeyError):
            skipped += 1
            continue
        record = turn.record
        if wanted.run_id not in (None, record.run_id):
            continue
        earliest = min(earliest or turn.recorded_at, turn.recorded_at)
        devices.add(record.device_id)
        if record.failure:
            reasons.add(record.failure)
        if (
            wanted.device not in (None, record.device_id)
            or (wanted.since is not None and record.started_at < wanted.since)
            or (wanted.until is not None and record.started_at > wanted.until)
        ):
            continue
        if turn.configuration is not None:
            groups.setdefault(turn.configuration, _Group(turn)).add(record)
        if (
            not _has_outcome(record, wanted.outcome)
            or wanted.reason not in (None, record.failure)
            or wanted.configuration not in (None, turn.configuration)
            or (
                wanted.run_prefix is not None
                and not (record.run_id or "").startswith(wanted.run_prefix)
            )
        ):
            continue
        matching += 1
        # The number decides between equal times, because turns cannot be compared.
        item = (record.started_at, number, ListedTurn(record, turn.configuration))
        if len(latest) < MAX_LISTED:
            heapq.heappush(latest, item)
        else:
            heapq.heappushpop(latest, item)
    summaries = [group.summarize(configuration) for configuration, group in groups.items()]
    return TurnList(
        tuple(turn for *_, turn in sorted(latest, key=lambda item: item[:2], reverse=True)),
        matching,
        tuple(sorted(devices)),
        tuple(sorted(reasons)),
        tuple(sorted(summaries, key=lambda summary: summary.first, reverse=True)),
        skipped,
        None if earliest is None else earliest + retention,
    )


def find_turn(lines: Iterable[bytes], turn_id: str, oldest: datetime) -> StoredTurn | None:
    expected = turn_id.encode()
    for line in lines:
        if expected not in line:
            continue
        try:
            stored = parse_line(line, "turn", oldest)
            turn = read_turn(stored) if stored else None
        except (ValueError, TypeError, KeyError):
            continue
        if turn is not None and turn.record.turn_id == turn_id:
            return turn
    return None


def find_events(
    lines: Iterable[bytes], device: str, since: datetime, until: datetime
) -> tuple[DeviceMoment, ...]:
    """Return what the device did in this time, in order."""
    moments: list[DeviceMoment] = []
    for line in lines:
        try:
            stored = parse_line(line, "device_event", since)
            if stored is None or stored["device_id"] != device:
                continue
            at = datetime.fromisoformat(stored["recorded_at"])
            if at <= until:
                moments.append(DeviceMoment(at, str(stored["type"]), dict(stored["details"])))
        except (ValueError, TypeError, KeyError):
            continue
    return tuple(sorted(moments, key=lambda moment: moment.at)[:MAX_EVENTS])


def _has_outcome(record: VoiceTurnRecord, outcome: str | None) -> bool:
    if outcome == UNANSWERED:
        return record.outcome != "answered"
    if outcome in get_args(Playback):
        return record.outcome == "answered" and record.playback == outcome
    return outcome in (None, record.outcome)


def parse_line(line: bytes, kind: str, oldest: datetime) -> dict[str, Any] | None:
    """Return the record in ``line`` unless it is of another kind or too old."""
    stored = json.loads(line, parse_constant=_refuse_constant)
    if stored["schema_version"] != SCHEMA_VERSION:
        raise ValueError("another version")
    if stored["kind"] != kind or datetime.fromisoformat(stored["recorded_at"]) < oldest:
        return None
    return stored


def _refuse_constant(name: str) -> None:
    raise ValueError(f"{name} is no number of JSON")


def read_turn(stored: dict[str, Any]) -> StoredTurn:
    described = dict(stored["turn"])
    described.pop("type", None)
    # In the file, all stages are named. In a record, only those that began.
    described["stages"] = [s for s in described["stages"] if s["outcome"] != "not_reached"]
    record = _RECORD.validate_python(described)
    start = dict(stored["nexus"])
    start_id = str(start.pop("start_id", ""))
    values = {**start, **(record.settings or {})}
    configuration = None
    if record.settings is not None:
        text = json.dumps(values, sort_keys=True)
        configuration = hashlib.sha256(text.encode()).hexdigest()[:12]
    texts = {str(name): str(text) for name, text in stored["texts"].items()}
    return StoredTurn(
        record,
        configuration,
        values,
        start_id,
        datetime.fromisoformat(stored["recorded_at"]),
        texts,
        tuple(map(str, stored["shortened"])),
        stored.get("secrets_removed"),
    )
