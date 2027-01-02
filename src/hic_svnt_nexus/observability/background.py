"""Hands work to one thread, so that nobody waits for a disk or a remote service."""

import asyncio
import contextlib
import logging
import os
import queue
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager

_LOGGER = logging.getLogger(__name__)

QUEUE_SIZE = 1000
STOP_TIMEOUT = 2.0


class BackgroundWriter[T]:
    """Calls ``write`` with each item in a thread of its own.

    Files offer no asynchronous access. The thread is a daemon: a disk that never answers
    must not keep Nexus from ending. Items that do not fit into the queue, or cannot be
    written, are lost, counted and mentioned in the log, by ``subject`` and never by
    content. If ``write`` returns ``False``, it wrote nothing, which proves neither that the
    storage works nor that it fails. ``idle`` is called in the thread if nothing has arrived for a while,
    and should handle its own failures; others are only logged. ``hold`` is entered before the
    thread starts, and left only when it has really ended, which may be after ``stop``.
    """

    def __init__(
        self,
        write: Callable[[T], object],
        subject: str,
        *,
        queue_size: int = QUEUE_SIZE,
        stop_timeout: float = STOP_TIMEOUT,
        idle: Callable[[], None] | None = None,
        idle_seconds: float | None = None,
        hold: Callable[[], AbstractContextManager[object]] = contextlib.nullcontext,
    ) -> None:
        self._write = write
        self._subject = subject
        self._queue_size = queue_size
        self._stop_timeout = stop_timeout
        self._idle = idle
        self._idle_seconds = idle_seconds
        self._hold = hold
        self._queue: queue.Queue[T | None] | None = None
        self._thread: threading.Thread | None = None
        self._ending = threading.Event()
        # Did not fit, or came while there was no thread. Counted in the event loop.
        self._dropped = 0
        # Could not be written. Counted in the thread.
        self._failed = 0
        self._problem: str | None = None

    @property
    def lost(self) -> int:
        """How many were lost since this was created."""
        return self._dropped + self._failed

    @property
    def problem(self) -> str | None:
        """Why the latest item could not be written, or ``None`` if it was."""
        if self._thread is None or not self._thread.is_alive():
            return "storage is not running"
        return self._problem

    def start(self) -> None:
        """Begin to write. If no thread is available, everything is lost."""
        items: queue.Queue[T | None] = queue.Queue(self._queue_size)
        # A new one, because the thread of an earlier start may still need its own.
        self._ending = threading.Event()
        held = contextlib.ExitStack()
        held.enter_context(self._hold())
        thread = threading.Thread(
            target=self._run, args=(items, self._ending, held), name=self._subject, daemon=True
        )
        try:
            thread.start()
        except RuntimeError:
            held.close()
            _LOGGER.error("Storing %s is impossible: no thread is available", self._subject)
            return
        self._queue, self._thread = items, thread

    def put(self, item: T) -> bool:
        """Hand over ``item`` without waiting, and return whether there was room."""
        if self.try_put(item):
            return True
        self._drop("storage is not running" if self._queue is None else "too many are waiting")
        return False

    def try_put(self, item: T) -> bool:
        """Like ``put``, but without counting a loss."""
        if self._queue is None:
            return False
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            return False
        return True

    def withdraw(self, unwanted: Callable[[T], bool]) -> None:
        """Forget waiting items that are ``unwanted``. They do not count as lost."""
        waiting: list[T] = []
        if self._queue is None:
            return
        with contextlib.suppress(queue.Empty):
            while (item := self._queue.get_nowait()) is not None:
                waiting.append(item)
        for item in waiting:
            if not unwanted(item):
                # There is room, because only the event loop adds items.
                self._queue.put_nowait(item)

    async def stop(self) -> None:
        """Write what is waiting, but give up after a time limit."""
        items, thread = self._queue, self._thread
        self._queue = self._thread = None
        if items is None or thread is None:
            return
        await asyncio.to_thread(self._finish, items, thread, self._ending)
        if thread.is_alive():
            _LOGGER.error("Storing %s did not end in time; some may be lost", self._subject)
        if self._dropped:
            _LOGGER.error("Storing %s: %d were not stored in total", self._subject, self._dropped)

    def _finish(
        self, items: queue.Queue[T | None], thread: threading.Thread, ending: threading.Event
    ) -> None:
        try:
            items.put(None, timeout=self._stop_timeout / 2)
        except queue.Full:
            # The thread is stuck, and cannot be interrupted. Once it continues, it notices
            # this after the last item. If it has continued just now, it may already wait
            # for another item, but then there is room for the marker.
            ending.set()
            with contextlib.suppress(queue.Full):
                items.put_nowait(None)
            return
        thread.join(self._stop_timeout / 2)

    def _drop(self, reason: str) -> None:
        self._dropped += 1
        # Once, because the cause may last.
        if self._dropped == 1:
            _LOGGER.error("Storing %s: some are being lost: %s", self._subject, reason)

    def _run(
        self, items: queue.Queue[T | None], ending: threading.Event, held: contextlib.ExitStack
    ) -> None:
        with held:
            self._write_all(items, ending)

    def _write_all(self, items: queue.Queue[T | None], ending: threading.Event) -> None:
        """Run in the thread, until ``None`` arrives, or ``ending`` is set and nothing waits."""
        lost = 0
        while not (ending.is_set() and items.empty()):
            try:
                item = items.get(timeout=self._idle_seconds)
            except queue.Empty:
                if self._idle is not None:
                    try:
                        self._idle()
                    except Exception as error:  # noqa: BLE001 -- the thread must survive
                        _LOGGER.error(
                            "Maintaining %s failed: %s", self._subject, describe_error(error)
                        )
                continue
            if item is None:
                break
            try:
                wrote = self._write(item)
            except Exception as error:  # noqa: BLE001 -- the thread must survive anything
                lost += 1
                self._failed += 1
                self._problem = describe_error(error)
                if lost == 1:
                    _LOGGER.error("Storing %s failed: %s", self._subject, self._problem)
            else:
                if wrote is False:
                    continue
                self._problem = None
                if lost:
                    _LOGGER.warning("Storing %s works again; %d were lost", self._subject, lost)
                    lost = 0
        if lost:
            _LOGGER.error("Storing %s: %d could not be written", self._subject, lost)


def describe_error(error: Exception) -> str:
    """Name an error without its message, which may hold a path or content."""
    code = error.errno if isinstance(error, OSError) else None
    return type(error).__name__ + (f" ({os.strerror(code)})" if code else "")
