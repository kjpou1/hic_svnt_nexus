"""Persistent Voice Diagnostics: voice turns with what was said, on the local disk.

Off by default, and apart from everything else that observes. Only here is text of a
conversation written to a file, see ADR 0008. It must reach no log, no request record and
no other service, so nothing else reads or imports this.

Files are used by one thread only. What it waits for never concerns a voice turn.
"""

import asyncio
import contextlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, get_args

from hic_svnt_nexus.core.events import DeviceEvent
from hic_svnt_nexus.observability.background import BackgroundWriter, describe_error
from hic_svnt_nexus.observability.jsonl import append_line
from hic_svnt_nexus.voice.content import MAX_TEXT_CHARACTERS, TextName, TurnProgress
from hic_svnt_nexus.voice.models import StageName, VoiceTurnRecord

# Fixed, so that no setting can write elsewhere. Relative to where Nexus is started.
FOLDER = Path("data/voice-diagnostics")
SCHEMA_VERSION = 1
MAX_RECORD_BYTES = 64 * 1024
MAX_WAITING = 100
CHECK_SECONDS = 600.0
_CLEAR_TIMEOUT = 10.0
_SETTLE_TIMEOUT = 2.0
# For a record that is too large with the complete ones.
_SHORT_TEXT_CHARACTERS = 1000
_HOUR = timedelta(hours=1)
_NAME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}\.jsonl")
_NAME_FORMAT = "%Y-%m-%dT%H.jsonl"


class DiagnosticsError(Exception):
    """The history could not be cleared. The message is safe to show."""


@dataclass(frozen=True, slots=True)
class DiagnosticsPolicy:
    """The settings. Replaced as a whole, and never changed."""

    enabled: bool = False
    retention: timedelta = timedelta(hours=24)
    max_bytes: int = 10 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class DiagnosticsStatus:
    enabled: bool
    retention_hours: int
    max_bytes: int
    used_bytes: int
    # The hour in which the oldest file begins.
    oldest: datetime | None
    # Since Nexus was started, not counting what was withdrawn on purpose.
    lost: int
    problem: str | None


class HourlyFiles:
    """One file of lines for each hour, so that expired ones can be deleted as a whole.

    It handles only files with its own kind of name. Every method blocks.
    """

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def append(self, line: bytes, now: datetime, max_bytes: int) -> None:
        """Write ``line``, after deleting the oldest files if there is no room."""
        # One more byte for ending an incomplete line.
        self.shrink(max_bytes - len(line) - 1)
        self._folder.parent.mkdir(parents=True, exist_ok=True)
        self._folder.mkdir(mode=0o700, exist_ok=True)
        append_line(self._folder / now.strftime(_NAME_FORMAT), line)

    def expire(self, before: datetime) -> None:
        """Delete files whose whole hour lies ``before``."""
        for file in self._list():
            if _hour_of(file) + _HOUR <= before:
                file.unlink(missing_ok=True)

    def shrink(self, max_bytes: int) -> None:
        """Delete the oldest files until the others take ``max_bytes`` at most."""
        sizes = {file: file.stat().st_size for file in self._list()}
        total = sum(sizes.values())
        for file, size in sizes.items():
            if total <= max_bytes:
                break
            file.unlink(missing_ok=True)
            total -= size

    def clear(self) -> None:
        """Delete all files, also if one of them fails; then raise its ``OSError``."""
        failure: OSError | None = None
        for file in self._list():
            try:
                file.unlink(missing_ok=True)
            except OSError as error:
                failure = error
        # The folder stays, because it may carry its exclusion from backups.
        if failure is not None:
            raise failure

    def usage(self) -> tuple[int, datetime | None]:
        files = self._list()
        return sum(file.stat().st_size for file in files), _hour_of(files[0]) if files else None

    def _list(self) -> list[Path]:
        """Return the files, oldest first."""
        try:
            return sorted(file for file in self._folder.iterdir() if _NAME.fullmatch(file.name))
        except FileNotFoundError:
            return []


def _hour_of(file: Path) -> datetime:
    return datetime.strptime(file.name, _NAME_FORMAT).replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class _Write:
    # Written only if this is still the current one.
    epoch: int
    describe: Callable[[], bytes] = field(repr=False)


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


class DiagnosticStore:
    """The one store of a runtime; a ``ContentSink``. Use it in the event loop.

    An *epoch* ends when collection is turned off, or when the history is cleared.
    Whatever began in an earlier one is not written any more: neither a turn that is
    still running, nor what already waits for the disk.
    """

    def __init__(
        self,
        policy: DiagnosticsPolicy,
        context: Mapping[str, object],
        *,
        folder: Path = FOLDER,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        check_seconds: float = CHECK_SECONDS,
    ) -> None:
        """``context`` describes this start of Nexus, and becomes part of every record."""
        self._policy = policy
        self._context = dict(context)
        self._now = now
        self._files = HourlyFiles(folder)
        self._epoch = 0
        self._running = False
        # Written by the thread, and replaced as a whole.
        self._usage: tuple[int, datetime | None] = (0, None)
        self._trouble: str | None = None
        self._writer = BackgroundWriter[_Write | _Command](
            self._handle,
            "voice diagnostics",
            queue_size=MAX_WAITING,
            idle=self._maintain,
            idle_seconds=check_seconds,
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

    def configure(self, policy: DiagnosticsPolicy) -> None:
        """Use ``policy`` from now on, without waiting.

        A shorter time or a smaller size deletes files. Turning it off does not, but
        nothing is handed to the disk after this.
        """
        previous, self._policy = self._policy, policy
        if previous.enabled and not policy.enabled:
            self._end_epoch()
        if self._running:
            self._writer.try_put(_Command(self._maintain))
        if policy.enabled and not previous.enabled:
            self._note_nexus("collection_started")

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
        """Delete the whole history, and return when it is gone.

        Raises ``DiagnosticsError``. After a time limit, it is still deleted as soon as
        the disk answers, before anything new is written.
        """
        self._end_epoch()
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
            round(policy.retention / _HOUR),
            policy.max_bytes,
            used,
            oldest,
            self._writer.lost,
            (self._writer.problem if policy.enabled else None) or self._trouble,
        )

    # Collecting

    def begin(self, progress: Callable[[], TurnProgress]) -> _StoredTurn | None:
        return _StoredTurn(self, self._epoch) if self._policy.enabled else None

    def add_turn(self, epoch: int, record: VoiceTurnRecord, texts: Mapping[TextName, str]) -> None:
        def describe() -> bytes:
            line = self._encode_turn(at, record, texts, MAX_TEXT_CHARACTERS)
            if len(line) > MAX_RECORD_BYTES:
                line = self._encode_turn(at, record, texts, _SHORT_TEXT_CHARACTERS)
            return line

        at = self._now()
        self._add(epoch, describe)

    def add_event(self, event: DeviceEvent) -> None:
        at = self._now()

        def describe() -> bytes:
            details = asdict(event)
            device = {"device_id": details.pop("device_id"), "type": type(event).__name__}
            return self._encode("device_event", at, device | {"details": details})

        self._add(self._epoch, describe)

    def _note_nexus(self, what: str) -> None:
        at, lost = self._now(), self._writer.lost
        self._add(self._epoch, lambda: self._encode("nexus", at, {"event": what, "lost": lost}))

    def _add(self, epoch: int, describe: Callable[[], bytes]) -> None:
        if self._running and self._policy.enabled and epoch == self._epoch:
            self._writer.put(_Write(epoch, describe))

    def _end_epoch(self) -> None:
        self._epoch += 1
        self._writer.withdraw(lambda item: isinstance(item, _Write))

    async def _command(self, run: Callable[[], None]) -> str | None:
        """Let the thread ``run`` something after all that waits; return why it failed."""
        loop = asyncio.get_running_loop()
        result: asyncio.Future[str | None] = loop.create_future()

        def finish(reason: str | None) -> None:
            if not result.done():
                result.set_result(reason)

        def done(reason: str | None) -> None:
            with contextlib.suppress(RuntimeError):  # The loop has ended meanwhile.
                loop.call_soon_threadsafe(finish, reason)

        if not self._writer.try_put(_Command(run, done)):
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
            self._trouble = reason
            item.done(reason)
            return False
        if item.epoch != self._epoch:
            return False
        line = item.describe()
        if len(line) > MAX_RECORD_BYTES:
            raise ValueError("the record is too large")
        self._delete_expired()
        # Again, because the disk may have taken long.
        if item.epoch != self._epoch:
            return False
        self._files.append(line, self._now(), self._policy.max_bytes)
        self._usage = self._files.usage()
        self._trouble = None
        return True

    def _maintain(self) -> None:
        self._delete_expired()
        self._files.shrink(self._policy.max_bytes)
        self._usage = self._files.usage()

    def _delete_expired(self) -> None:
        self._files.expire(self._now() - self._policy.retention)

    def _clear(self) -> None:
        try:
            self._files.clear()
        finally:
            self._usage = self._files.usage()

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
                "texts": {name: text[:max_characters] for name, text in texts.items()},
                "shortened": [name for name, text in texts.items() if len(text) > max_characters],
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
