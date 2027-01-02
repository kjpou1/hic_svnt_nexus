"""Persistent diagnostics: voice turns and model calls with their content, on the local disk.

Each of the two is off by default, and apart from everything else that observes. Only here is
text of a conversation written to a file, see ADR 0008 and 0013. It must reach no log, no request record and
no other service, so nothing else reads or imports this.

Files are used by one thread only. What it waits for never concerns a voice turn.
"""

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, get_args

from hic_svnt_nexus.core.events import DeviceEvent
from hic_svnt_nexus.harness.inspection import InspectedCall, InspectedDecision
from hic_svnt_nexus.observability.background import BackgroundWriter, describe_error
from hic_svnt_nexus.observability.inference_history import RunDetail, find_run
from hic_svnt_nexus.observability.jsonl import append_line
from hic_svnt_nexus.observability.secrets import SecretFilter
from hic_svnt_nexus.observability.turn_history import (
    EVENT_MARGIN,
    SCHEMA_VERSION,
    StoredTurn,
    TurnDetail,
    TurnFilter,
    TurnList,
    find_events,
    find_turn,
    search,
)
from hic_svnt_nexus.voice.content import MAX_TEXT_CHARACTERS, TextName, TurnProgress
from hic_svnt_nexus.voice.models import StageName, VoiceTurnRecord

_LOGGER = logging.getLogger(__name__)

# In the storage of the runtime. Fixed, so that no setting can write elsewhere.
FOLDER = "voice-diagnostics"
MAX_RECORD_BYTES = 64 * 1024
MAX_WAITING = 100
CHECK_SECONDS = 600.0
_CLEAR_TIMEOUT = 10.0
_READ_TIMEOUT = 10.0
# Each takes a place in the queue that a record could need.
_MAX_READS = 4
_SETTLE_TIMEOUT = 2.0
# For a record that is too large with the complete ones.
_SHORT_TEXT_CHARACTERS = 1000
_HOUR = timedelta(hours=1)
Collection = Literal["voice", "inference"]
"""What can be turned on and off by itself. Both share the files, their time and their size."""
_NAME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}\.jsonl")
_NAME_FORMAT = "%Y-%m-%dT%H.jsonl"


class DiagnosticsError(Exception):
    """The history could not be read or cleared. The message is safe to show."""


@dataclass(frozen=True, slots=True)
class DiagnosticsPolicy:
    """The settings. Replaced as a whole, and never changed."""

    # Voice turns.
    enabled: bool = False
    retention: timedelta = timedelta(hours=24)
    max_bytes: int = 10 * 1024 * 1024
    # Model calls, also those for a voice turn.
    inference: bool = False

    def collects(self, collection: Collection) -> bool:
        return self.enabled if collection == "voice" else self.inference


@dataclass(frozen=True, slots=True)
class DiagnosticsStatus:
    enabled: bool
    inference_enabled: bool
    retention_hours: int
    max_bytes: int
    used_bytes: int
    # The hour in which the oldest file begins.
    oldest: datetime | None
    # Since Nexus was started, not counting what was withdrawn on purpose.
    lost: int
    # Why nothing is stored, although it should be.
    problem: str | None
    # Why something is still there that should have been deleted.
    deletion_problem: str | None
    # Grows whenever the list of turns may have changed.
    changes: int


class HourlyFiles:
    """One file of lines for each hour, so that expired ones can be deleted as a whole.

    It handles only files with its own kind of name. Every method blocks. Without a folder,
    there is nothing to read or to delete, and nothing can be written.
    """

    def __init__(self, folder: Path | None) -> None:
        self._folder = folder

    def append(self, line: bytes, at: datetime, max_bytes: int) -> None:
        """Write ``line`` to the file of the hour ``at``, which decides when it expires.

        The oldest files are deleted first if there is no room.
        """
        if self._folder is None:
            raise OSError("there is no storage")
        # One more byte for ending an incomplete line.
        self.shrink(max_bytes - len(line) - 1)
        self._folder.parent.mkdir(parents=True, exist_ok=True)
        self._folder.mkdir(mode=0o700, exist_ok=True)
        append_line(self._folder / at.strftime(_NAME_FORMAT), line)

    def expire(self, before: datetime) -> None:
        """Delete files whose whole hour lies ``before``. See ``_delete`` about failures."""
        old = [file for file in self._list() if _hour_of(file) + _HOUR <= before]
        _delete(old, f"they are from before {before:%Y-%m-%d %H:%M} UTC")

    def shrink(self, max_bytes: int) -> None:
        """Delete the oldest files until the others take ``max_bytes`` at most."""
        sizes = {file: file.stat().st_size for file in self._list()}
        total = sum(sizes.values())
        deleted = 0
        try:
            for file, size in sizes.items():
                if total <= max_bytes:
                    break
                file.unlink(missing_ok=True)
                deleted += 1
                total -= size
        finally:
            _log_deleted(deleted, f"all together may take {max_bytes} bytes now")

    def clear(self) -> None:
        """Delete all files. The folder stays, because it may be excluded from backups."""
        _delete(self._list(), "the history was cleared")

    def read(self, since: datetime, until: datetime | None = None) -> Generator[bytes]:
        """Yield the lines of all hours that touch this time, latest hour first."""
        for file in reversed(self._list()):
            hour = _hour_of(file)
            if hour + _HOUR <= since or (until is not None and hour > until):
                continue
            with file.open("rb") as lines:
                yield from lines

    def usage(self) -> tuple[int, datetime | None]:
        files = self._list()
        return sum(file.stat().st_size for file in files), _hour_of(files[0]) if files else None

    def _list(self) -> list[Path]:
        """Return the files, oldest first."""
        if self._folder is None:
            return []
        try:
            return sorted(file for file in self._folder.iterdir() if _NAME.fullmatch(file.name))
        except FileNotFoundError:
            return []


def _delete(files: Iterable[Path], reason: str) -> None:
    """Delete ``files``, also if one of them fails; then raise its ``OSError``."""
    failure: OSError | None = None
    deleted = 0
    for file in files:
        try:
            file.unlink(missing_ok=True)
            deleted += 1
        except OSError as error:
            failure = error
    _log_deleted(deleted, reason)
    if failure is not None:
        raise failure


def _log_deleted(count: int, reason: str) -> None:
    """So that nobody has to guess why a history became shorter. Never with its content."""
    if count:
        _LOGGER.info("Deleted %d file(s) of stored diagnostics: %s", count, reason)


def _hour_of(file: Path) -> datetime:
    return datetime.strptime(file.name, _NAME_FORMAT).replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class _Write:
    collection: Collection
    # Written only if this is still the current one of its collection.
    epoch: int
    # When it was recorded, however long it waits for the disk.
    at: datetime
    describe: Callable[[], bytes] = field(repr=False)
    is_turn: bool = False


@dataclass(frozen=True, slots=True)
class _Command:
    """Work that is no record, so it is neither withdrawn nor counted as lost."""

    run: Callable[[], None]
    # Called with the reason of a failure, or ``None``.
    done: Callable[[str | None], None] = lambda _: None


class _StoredTurn:
    """The part of one turn. It is stored completely, or not at all."""

    def __init__(self, store: "DiagnosticStore", epoch: int) -> None:
        self._store = store
        self._epoch = epoch
        self._texts: dict[TextName, str] = {}

    def note(self, name: TextName, text: str) -> None:
        # One more, to notice later that it was cut.
        self._texts[name] = text[: MAX_TEXT_CHARACTERS + 1]

    def finish(self, record: VoiceTurnRecord) -> None:
        texts, self._texts = self._texts, {}
        self._store.add_turn(self._epoch, record, texts)


class _StoredRun:
    """The model calls of one run; a ``RunInspector``. Each is stored when it ends."""

    def __init__(self, store: "DiagnosticStore", epoch: int) -> None:
        self._store = store
        self._epoch = epoch

    def add_call(self, call: InspectedCall) -> None:
        self._store.add_call(self._epoch, call)

    def add_decision(self, decision: InspectedDecision) -> None:
        self._store.add_decision(self._epoch, decision)


class DiagnosticStore:
    """The one store of a runtime; a ``ContentSink``. Use it in the event loop.

    An *epoch* of a collection ends when that is turned off, and all end when the history is
    cleared. Whatever began in an earlier one is not written any more: neither a turn or run
    that is still going on, nor what already waits for the disk.
    """

    def __init__(
        self,
        policy: DiagnosticsPolicy,
        context: Mapping[str, object],
        *,
        folder: Path | None,
        secrets: SecretFilter | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        check_seconds: float = CHECK_SECONDS,
        hold: Callable[[], AbstractContextManager[object]] = contextlib.nullcontext,
    ) -> None:
        """``context`` describes this start of Nexus, and becomes part of every record.

        ``folder`` must belong to this runtime alone, because old files in it are deleted,
        also while nothing is collected. ``None`` if it has no storage. ``hold`` keeps it as
        long as the thread may still change something.
        """
        self._policy = policy
        self._context = dict(context)
        self._now = now
        self._files = HourlyFiles(folder)
        self._secrets = secrets or SecretFilter()
        self._epochs: dict[Collection, int] = dict.fromkeys(get_args(Collection), 0)
        self._running = False
        # Written by the thread, and replaced as a whole.
        self._usage: tuple[int, datetime | None] = (0, None)
        self._deletion_problem: str | None = None
        self._changes = 0
        self._reads = 0
        self._writer = BackgroundWriter[_Write | _Command](
            self._handle,
            "voice diagnostics",
            queue_size=MAX_WAITING,
            idle=self._maintain,
            idle_seconds=check_seconds,
            hold=hold,
        )

    # Lifecycle

    def start(self) -> None:
        """Begin to store, if that is on. Old files expire in any case."""
        self._writer.start()
        self._running = True
        self._writer.try_put(_Command(self._maintain))
        self._note_nexus("started")

    async def stop(self) -> None:
        """Write what is waiting, but give up after a time limit."""
        self._note_nexus("stopped")
        self._running = False
        await self._writer.stop()

    def learn_secrets(self, keys: Iterable[str]) -> None:
        """Keep ``keys`` out of everything that is stored from now on."""
        self._secrets.learn(keys)

    def configure(self, policy: DiagnosticsPolicy) -> None:
        """Use ``policy`` from now on, without waiting.

        A shorter time or a smaller size deletes files. Turning a collection off does not,
        but nothing of it is handed to the disk after this.
        """
        previous, self._policy = self._policy, policy
        for collection in self._epochs:
            if previous.collects(collection) and not policy.collects(collection):
                self._end_epoch(collection)
        if self._running:
            self._writer.try_put(_Command(self._maintain))
        if policy.enabled and not previous.enabled:
            self._note_nexus("collection_started")
        if policy.inference and not previous.inference:
            self._note_nexus("inference_collection_started")

    async def settle(self) -> bool:
        """Wait until the disk has done what it began before, but not for long."""
        if not self._running:
            return True
        try:
            async with asyncio.timeout(_SETTLE_TIMEOUT):
                await self._command(lambda: None)
        except (TimeoutError, DiagnosticsError):
            return False
        return True

    async def clear(self) -> None:
        """Delete the whole history of all collections, and return when it is gone.

        Raises ``DiagnosticsError``. After a time limit, it is still deleted as soon as
        the disk answers, before anything new is written.
        """
        for collection in self._epochs:
            self._end_epoch(collection)
        try:
            async with asyncio.timeout(_CLEAR_TIMEOUT):
                reason = await self._command(self._clear)
        except TimeoutError as err:
            raise DiagnosticsError(
                "the disk does not answer; the history is deleted as soon as it does"
            ) from err
        if reason is not None:
            raise DiagnosticsError(f"some files could not be deleted: {reason}")

    def status(self) -> DiagnosticsStatus:
        """Describe the state as last seen by the thread, without asking the disk."""
        policy = self._policy
        used, oldest = self._usage
        return DiagnosticsStatus(
            policy.enabled,
            policy.inference,
            round(policy.retention / _HOUR),
            policy.max_bytes,
            used,
            oldest,
            self._writer.lost,
            self._writer.problem if policy.enabled or policy.inference else None,
            self._deletion_problem,
            self._changes,
        )

    # Reading. In the same thread, so that it never meets a file that is being deleted, and
    # nothing that was cleared can be found afterwards.

    async def search(self, wanted: TurnFilter) -> TurnList:
        """List stored turns, without what was said. Raises ``DiagnosticsError``."""

        def work() -> TurnList:
            now, retention = self._now(), self._policy.retention
            since = max(now - retention, wanted.since or now - retention)
            return search(self._files.read(since), wanted, now, retention)

        return await self._read(work)

    async def find(self, turn_id: str) -> TurnDetail | None:
        """Return one turn with what was said. Raises ``DiagnosticsError``."""

        def work() -> TurnDetail | None:
            oldest = self._now() - self._policy.retention
            turn = find_turn(self._files.read(oldest), turn_id, oldest)
            return None if turn is None else self._add_events(turn, oldest)

        return await self._read(work)

    async def find_run(self, run_id: str) -> RunDetail | None:
        """Return the model calls of one run with their content, and its voice turn.

        Raises ``DiagnosticsError``.
        """

        def work() -> RunDetail | None:
            oldest = self._now() - self._policy.retention
            found = find_run(self._files.read(oldest), run_id, oldest)
            if found is None or found.turn is None:
                return found
            return replace(found, events=self._add_events(found.turn, oldest).events)

        return await self._read(work)

    def _add_events(self, turn: StoredTurn, oldest: datetime) -> TurnDetail:
        record = turn.record
        since = max(oldest, record.started_at - EVENT_MARGIN)
        until = record.started_at + timedelta(seconds=record.seconds) + EVENT_MARGIN
        lines = self._files.read(since, until)
        return TurnDetail(turn, find_events(lines, record.device_id, since, until))

    async def _read[T](self, work: Callable[[], T]) -> T:
        if self._reads >= _MAX_READS:
            raise DiagnosticsError("the disk is still busy with earlier questions")
        found: list[T] = []

        def run() -> None:
            found.append(work())

        self._reads += 1
        try:
            async with asyncio.timeout(_READ_TIMEOUT):
                reason = await self._command(run, self._end_read)
        except TimeoutError as err:
            raise DiagnosticsError("the disk does not answer") from err
        if reason is not None:
            raise DiagnosticsError(reason)
        return found[0]

    def _end_read(self) -> None:
        self._reads -= 1

    # Collecting

    def begin(self, progress: Callable[[], TurnProgress]) -> _StoredTurn | None:
        return _StoredTurn(self, self._epochs["voice"]) if self._policy.enabled else None

    def begin_run(self) -> _StoredRun | None:
        """Take part in a new run; a ``BeginInspection``."""
        return _StoredRun(self, self._epochs["inference"]) if self._policy.inference else None

    def add_call(self, epoch: int, call: InspectedCall) -> None:
        at = self._now()
        self._add("inference", epoch, at, lambda: self._encode_call(at, call))

    def add_decision(self, epoch: int, decision: InspectedDecision) -> None:
        at = self._now()
        self._add("inference", epoch, at, lambda: self._encode_decision(at, decision))

    def add_turn(self, epoch: int, record: VoiceTurnRecord, texts: Mapping[TextName, str]) -> None:
        def describe() -> bytes:
            line = self._encode_turn(at, record, texts, MAX_TEXT_CHARACTERS)
            if len(line) > MAX_RECORD_BYTES:
                line = self._encode_turn(at, record, texts, _SHORT_TEXT_CHARACTERS)
            return line

        at = self._now()
        self._add("voice", epoch, at, describe, is_turn=True)

    def add_event(self, event: DeviceEvent) -> None:
        at = self._now()

        def describe() -> bytes:
            details = asdict(event)
            device = {"device_id": details.pop("device_id"), "type": type(event).__name__}
            return self._encode("device_event", at, device | {"details": details})

        self._add("voice", self._epochs["voice"], at, describe)

    def _note_nexus(self, what: str) -> None:
        at, lost = self._now(), self._writer.lost
        # It explains gaps in both, so either is enough.
        collection: Collection = "voice" if self._policy.enabled else "inference"
        self._add(
            collection,
            self._epochs[collection],
            at,
            lambda: self._encode("nexus", at, {"event": what, "lost": lost}),
        )

    def _add(
        self,
        collection: Collection,
        epoch: int,
        at: datetime,
        describe: Callable[[], bytes],
        *,
        is_turn: bool = False,
    ) -> None:
        if (
            self._running
            and self._policy.collects(collection)
            and epoch == self._epochs[collection]
        ):
            self._writer.put(_Write(collection, epoch, at, describe, is_turn))

    def _end_epoch(self, collection: Collection) -> None:
        self._epochs[collection] += 1
        self._writer.withdraw(
            lambda item: isinstance(item, _Write) and item.collection == collection
        )

    async def _command(
        self, run: Callable[[], None], ended: Callable[[], None] = lambda: None
    ) -> str | None:
        """Let the thread ``run`` something after all that waits; return why it failed.

        ``ended`` is called in the event loop when it is over, also if nobody waits then.
        """
        loop = asyncio.get_running_loop()
        result: asyncio.Future[str | None] = loop.create_future()

        def finish(reason: str | None) -> None:
            ended()
            if not result.done():
                result.set_result(reason)

        def done(reason: str | None) -> None:
            with contextlib.suppress(RuntimeError):  # The loop has ended meanwhile.
                loop.call_soon_threadsafe(finish, reason)

        if not self._writer.try_put(_Command(run, done)):
            ended()
            raise DiagnosticsError("the storage of voice diagnostics is not running or is stuck")
        return await result

    # In the thread

    def _handle(self, item: _Write | _Command) -> bool:
        """Return whether a record was written."""
        if isinstance(item, _Command):
            reason: str | None = None
            try:
                item.run()
            except Exception as error:  # noqa: BLE001 -- told to whoever asked for it
                reason = describe_error(error)
            item.done(reason)
            return False
        if item.epoch != self._epochs[item.collection]:
            return False
        line = item.describe()
        if len(line) > MAX_RECORD_BYTES:
            raise ValueError("the record is too large")
        self._maintain()
        # Again, because the disk may have taken long. If the record has expired while it
        # waited, it was promised to be gone by now.
        if (
            item.epoch != self._epochs[item.collection]
            or item.at < self._now() - self._policy.retention
        ):
            return False
        self._files.append(line, item.at, self._policy.max_bytes)
        self._usage = self._files.usage()
        if item.is_turn:
            self._changes += 1
        return True

    def _maintain(self) -> None:
        """Delete what must go. A failure is reported, and tried again next time."""
        before = self._usage[1]
        try:
            self._files.expire(self._now() - self._policy.retention)
            self._files.shrink(self._policy.max_bytes)
            self._usage = self._files.usage()
        except Exception as error:  # noqa: BLE001 -- shown in Settings and Activity
            self._report_deletion(describe_error(error))
        else:
            self._report_deletion(None)
        if self._usage[1] != before:
            self._changes += 1

    def _clear(self) -> None:
        self._changes += 1
        try:
            self._files.clear()
        except OSError as error:
            self._report_deletion(describe_error(error))
            raise
        else:
            self._report_deletion(None)
        finally:
            self._usage = self._files.usage()

    def _report_deletion(self, problem: str | None) -> None:
        if problem is not None and self._deletion_problem is None:
            _LOGGER.error("Deleting voice diagnostics failed: %s", problem)
        elif problem is None and self._deletion_problem is not None:
            _LOGGER.warning("Deleting voice diagnostics works again")
        self._deletion_problem = problem

    # The form of a line

    def _encode_turn(
        self,
        at: datetime,
        record: VoiceTurnRecord,
        texts: Mapping[TextName, str],
        max_characters: int,
    ) -> bytes:
        turn = asdict(record)
        reached = {stage["name"]: stage for stage in turn["stages"]}
        # Before cutting, which could leave a part of a key that nobody recognizes.
        cleaned: dict[TextName, tuple[str, int]] = {
            name: self._secrets.clean(text) for name, text in texts.items()
        }
        # What was never reached must not look as if it had been forgotten or had failed.
        turn["stages"] = [
            reached.get(name, {"name": name, "outcome": "not_reached"})
            for name in get_args(StageName)
        ]
        return self._encode(
            "turn",
            at,
            {
                "turn": turn,
                "texts": {name: text[:max_characters] for name, (text, _) in cleaned.items()},
                "shortened": [
                    name
                    for name, (text, _) in cleaned.items()
                    if len(text) > max_characters or len(texts[name]) > MAX_TEXT_CHARACTERS
                ],
                "secrets_removed": sum(removed for _, removed in cleaned.values()),
            },
        )

    def _encode_call(self, at: datetime, call: InspectedCall) -> bytes:
        removed = 0
        texts: dict[str, str | None] = {"submitted": None, "answer": None}
        if call.submitted is not None:
            texts["submitted"], removed = self._secrets.clean(call.submitted.decode())
        texts["answer"], more = self._secrets.clean(call.answer)
        omitted: dict[str, int] = {}

        def encode() -> bytes:
            return self._encode(
                "inference_call",
                at,
                {
                    "run_id": call.run_id,
                    "began_at": call.began_at,
                    "measurements": asdict(call.record),
                    **texts,
                    "omitted": omitted,
                    "secrets_removed": removed + more,
                },
            )

        line = encode()
        for name, text in texts.items():
            # Left out as a whole: a part could be taken for what was really sent.
            if len(line) > MAX_RECORD_BYTES and text is not None:
                texts[name], omitted[name] = None, len(text.encode(errors="replace"))
                line = encode()
        return line

    def _encode_decision(self, at: datetime, decision: InspectedDecision) -> bytes:
        call = decision.call
        arguments, removed = self._secrets.clean(
            json.dumps(dict(call.arguments) if call else None, ensure_ascii=False)
        )
        return self._encode(
            "route_decision",
            at,
            {
                "run_id": decision.run_id,
                "call_id": decision.call_id,
                "outcome": decision.outcome,
                "reason": decision.reason,
                "skill": call and call.skill,
                "arguments": json.loads(arguments),
                "language": call and call.language,
                "declared": [
                    {
                        "name": skill.name,
                        "description": skill.description,
                        "arguments": [
                            {
                                "name": argument.name,
                                "description": argument.description,
                                "choices": argument.choices and dict(argument.choices),
                                "required": argument.required,
                                "between": argument.between,
                            }
                            for argument in skill.arguments
                        ],
                    }
                    for skill in decision.declared
                ],
                "secrets_removed": removed,
            },
        )

    def _encode(self, kind: str, at: datetime, content: Mapping[str, Any]) -> bytes:
        common = {"schema_version": SCHEMA_VERSION, "kind": kind, "recorded_at": at.isoformat()}
        line = json.dumps(
            {**common, "nexus": self._context, **content},
            allow_nan=False,
            ensure_ascii=False,
            default=_encode_value,
        )
        # A half of a character cannot be encoded, and must not cost the whole record.
        return line.encode(errors="replace") + b"\n"


def _encode_value(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    # Without the value, which may be text.
    raise TypeError(f"cannot store a {type(value).__name__}")
