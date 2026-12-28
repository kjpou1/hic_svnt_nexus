"""Keeps records of requests in a file, one JSON object per line.

Everything that reaches the file is checked here, because types are not enforced at
runtime: a defective provider could put any text where a name or a reason belongs.
"""

import asyncio
import contextlib
import errno
import json
import logging
import os
import queue
import re
import threading
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, get_args

from hic_svnt_nexus.harness.context import Outcome
from hic_svnt_nexus.harness.events import FailureCode
from hic_svnt_nexus.harness.inference import (
    CompletionReason,
    InferenceErrorCode,
    InferenceFinished,
    InferenceTimings,
    TokenUsage,
)
from hic_svnt_nexus.harness.records import (
    ModelCallRecord,
    RefusalReason,
    RefusedRequest,
    RequestRecord,
    RunOutcome,
    RunRecord,
    StepRecord,
)

_LOGGER = logging.getLogger(__name__)

SCHEMA_VERSION = 1
UNRECOGNIZED = "unrecognized"
"""Stands for a value that was present but is not one that Nexus knows."""

_MODEL_OUTCOMES = (
    *get_args(InferenceErrorCode),
    "completed",
    "cancelled",
    "internal_cancellation",
    "defect",
)
_GENERATED_ID = re.compile(r"[0-9a-f]{32}")
_CLIENT_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
# Larger integers are no counts, and not every reader of JSON can represent them.
_MAX_NUMBER = 2**53
_QUEUE_SIZE = 1000
_STOP_TIMEOUT = 2.0


def to_json(record: RequestRecord, names: Collection[str], now: datetime) -> dict[str, object]:
    """Describe ``record`` with known words, numbers and generated identifiers only.

    ``names`` are the configured names of providers, models and skills.
    """
    common: dict[str, object] = {"schema_version": SCHEMA_VERSION, "recorded_at": now.isoformat()}
    if isinstance(record, RefusedRequest):
        return common | {
            "kind": "refused_request",
            "refused_at": record.refused_at.isoformat(),
            "client_id": _matching(record.client_id, _CLIENT_ID),
            "reason": _known(record.reason, get_args(RefusalReason)),
        }
    return common | {
        "kind": "run",
        "started_at": record.started_at.isoformat(),
        "run_id": _matching(record.run_id, _GENERATED_ID),
        "conversation_id": _matching(record.conversation_id, _GENERATED_ID),
        "client_id": _matching(record.client_id, _CLIENT_ID),
        "outcome": _known(record.outcome, get_args(RunOutcome)),
        "failure": _known(record.failure, get_args(FailureCode)),
        "response": _known(record.response, get_args(Outcome)),
        "measured_by_nexus": _run_measurements(record, names),
        "model_call": record.model_call and _model_call(record.model_call, names),
    }


def _run_measurements(run: RunRecord, names: Collection[str]) -> dict[str, object]:
    return {
        "seconds": _number(run.seconds),
        "conversation_held_seconds": _number(run.conversation_held_seconds),
        "terminal_event_consumed": run.terminal_event_consumed is True,
        "route": run.route and _step(run.route),
        "skill": run.skill and {"name": _known(run.skill.name, names)} | _step(run.skill),
    }


def _step(step: StepRecord) -> dict[str, object]:
    return {"offset_seconds": _number(step.offset_seconds), "seconds": _number(step.seconds)}


def _model_call(call: ModelCallRecord, names: Collection[str]) -> dict[str, object]:
    return {
        "outcome": _known(call.outcome, _MODEL_OUTCOMES),
        "provider": _known(call.provider, names),
        "model": _known(call.model, names),
        "measured_by_nexus": {
            "offset_seconds": _number(call.offset_seconds),
            "seconds": _number(call.seconds),
            "first_text_seconds": _number(call.first_text_seconds),
            "delivery_seconds": _number(call.delivery_seconds),
            "delivery_before_first_text_seconds": _number(call.delivery_before_first_text_seconds),
            "text_deltas": _number(call.text_deltas),
            "history_turns": _number(call.history_turns),
            "history_turns_sent": _number(call.history_turns_sent),
            "history_characters_sent": _number(call.history_characters_sent),
        },
        "reported_by_service": call.reported and _report(call.reported, call.report_verified),
    }


def _report(reported: InferenceFinished, verified: bool) -> dict[str, object]:
    usage: object = reported.usage
    timings: object = reported.timings
    counts = isinstance(usage, TokenUsage) and {
        "input_tokens": _number(usage.input_tokens),
        "cached_input_tokens": _number(usage.cached_input_tokens),
        "output_tokens": _number(usage.output_tokens),
    }
    durations = isinstance(timings, InferenceTimings) and {
        "total_seconds": _number(timings.total_seconds),
        "load_seconds": _number(timings.load_seconds),
        "prompt_seconds": _number(timings.prompt_seconds),
        "generation_seconds": _number(timings.generation_seconds),
    }
    verified = verified is True
    return {
        "verified": verified,
        "reason": _known(reported.reason, get_args(CompletionReason)),
        # Two names, so that nobody adds up unverified usage without noticing.
        "verified_usage": (counts or None) if verified else None,
        "unverified_usage": None if verified else (counts or None),
        "timings": durations or None,
    }


def _known(value: object, words: Collection[str]) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) and value in words else UNRECOGNIZED


def _matching(value: object, pattern: re.Pattern[str]) -> str:
    return value if isinstance(value, str) and pattern.fullmatch(value) else UNRECOGNIZED


def _number(value: object) -> int | float | None:
    """Return a plausible measurement; anything else is unknown."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    # Also false for NaN.
    return value if 0 <= value <= _MAX_NUMBER else None


class LineSink(Protocol):
    """Where the lines go. It is used by one thread, and may block."""

    def append(self, line: bytes) -> None:
        """Deliver ``line`` completely or raise an exception."""
        ...


@dataclass(frozen=True, slots=True)
class BoundedFile:
    """Appends lines to a file, and replaces the oldest of several when it is full.

    Every line opens the file anew. Nothing is buffered here, so a line that could not
    be written does not appear later, and a removed file is created again. Only one
    process may write to it.
    """

    path: Path
    max_bytes: int
    # Including the one being written.
    max_files: int

    def append(self, line: bytes) -> None:
        """Write ``line`` completely or raise ``OSError``."""
        # Checked first: no rotation could make room for it.
        if len(line) > self.max_bytes:
            raise OSError(errno.EFBIG, "the line is too large for a file")
        try:
            size = self.path.stat().st_size
        except FileNotFoundError:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            size = 0
        # One more byte for ending a line that a crash left incomplete.
        if size and size + len(line) + 1 > self.max_bytes:
            self._rotate()
        file = os.open(self.path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            size = os.fstat(file).st_size
            if size and os.pread(file, 1, size - 1) != b"\n":
                line = b"\n" + line
            written = 0
            try:
                written = os.write(file, line)
            finally:
                if 0 < written < len(line):
                    os.ftruncate(file, size)
            if written < len(line):
                raise OSError("the line was not written completely")
        finally:
            os.close(file)

    def _rotate(self) -> None:
        for number in range(self.max_files - 1, 0, -1):
            source = self._numbered(number - 1)
            if source.exists():
                source.replace(self._numbered(number))

    def _numbered(self, number: int) -> Path:
        return self.path.with_name(f"{self.path.name}.{number}") if number else self.path


class JsonlWriter:
    """A ``RunObserver`` that stores records without making anyone wait for the disk.

    Files offer no asynchronous access, so one thread writes. It is a daemon: a disk that
    never answers must not keep Nexus from ending. The same holds for a remote ``sink``.
    Records that do not fit into the queue, or cannot be written, are lost, counted and
    mentioned in the log.
    """

    def __init__(
        self,
        sink: LineSink,
        names: Collection[str],
        *,
        subject: str = "request records",
        queue_size: int = _QUEUE_SIZE,
        stop_timeout: float = _STOP_TIMEOUT,
    ) -> None:
        self._sink = sink
        self._subject = subject
        self._names = frozenset(names)
        self._queue_size = queue_size
        self._stop_timeout = stop_timeout
        self._queue: queue.Queue[bytes | None] | None = None
        self._thread: threading.Thread | None = None
        self._ending = threading.Event()
        self._dropped = 0

    def start(self) -> None:
        """Begin to store records. If no thread is available, they are lost."""
        lines: queue.Queue[bytes | None] = queue.Queue(self._queue_size)
        # A new one, because the thread of an earlier start may still need its own.
        self._ending = threading.Event()
        thread = threading.Thread(
            target=self._write_all, args=(lines, self._ending), name=self._subject, daemon=True
        )
        try:
            thread.start()
        except RuntimeError:
            _LOGGER.error("Storing %s is impossible: no thread is available", self._subject)
            return
        self._queue, self._thread = lines, thread

    def __call__(self, record: RequestRecord) -> None:
        """Hand over ``record`` without waiting."""
        if self._queue is None:
            self._drop("storage is not running")
            return
        line = json.dumps(to_json(record, self._names, datetime.now(UTC)), allow_nan=False)
        try:
            self._queue.put_nowait(line.encode() + b"\n")
        except queue.Full:
            self._drop("too many are waiting")

    async def stop(self) -> None:
        """Store what is waiting, but give up after a time limit."""
        lines, thread = self._queue, self._thread
        self._queue = self._thread = None
        if lines is None or thread is None:
            return
        await asyncio.to_thread(self._finish, lines, thread, self._ending)
        if thread.is_alive():
            _LOGGER.error("Storing %s did not end in time; some may be lost", self._subject)
        if self._dropped:
            _LOGGER.error("Storing %s: %d were not stored in total", self._subject, self._dropped)

    def _finish(
        self,
        lines: queue.Queue[bytes | None],
        thread: threading.Thread,
        ending: threading.Event,
    ) -> None:
        try:
            lines.put(None, timeout=self._stop_timeout / 2)
        except queue.Full:
            # The thread is stuck, and cannot be interrupted. Once it continues, it notices
            # this after the last line. If it has continued just now, it may already wait
            # for another line, but then there is room for the marker.
            ending.set()
            with contextlib.suppress(queue.Full):
                lines.put_nowait(None)
            return
        thread.join(self._stop_timeout / 2)

    def _drop(self, reason: str) -> None:
        self._dropped += 1
        # Once, because the cause may last.
        if self._dropped == 1:
            _LOGGER.error("Storing %s: some are being lost: %s", self._subject, reason)

    def _write_all(self, lines: queue.Queue[bytes | None], ending: threading.Event) -> None:
        """Run in the thread, until ``None`` arrives, or ``ending`` is set and nothing waits."""
        lost = 0
        while not (ending.is_set() and lines.empty()) and (line := lines.get()) is not None:
            try:
                self._sink.append(line)
            except Exception as error:  # noqa: BLE001 -- the thread must survive anything
                lost += 1
                if lost == 1:
                    code = error.errno if isinstance(error, OSError) else None
                    _LOGGER.error(
                        "Storing %s failed: %s%s",
                        self._subject,
                        type(error).__name__,
                        f" ({os.strerror(code)})" if code else "",
                    )
            else:
                if lost:
                    _LOGGER.warning("Storing %s works again; %d were lost", self._subject, lost)
                    lost = 0
        if lost:
            _LOGGER.error("Storing %s: %d could not be written", self._subject, lost)
