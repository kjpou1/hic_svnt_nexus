"""Ownership of long-lived asyncio tasks."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

_LOGGER = logging.getLogger(__name__)
# Longer than any device needs to close its connection.
_STOP_TIMEOUT = 5.0


class TaskSupervisor:
    """Run named tasks in isolation, restarting any that crash or return.

    Once ``stop`` was called, nothing is started or restarted any more.
    """

    def __init__(self, restart_delay: float = 5.0) -> None:
        self._restart_delay = restart_delay
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._stopping = False

    @property
    def running(self) -> frozenset[str]:
        """Names of the tasks currently owned."""
        return frozenset(self._tasks)

    def start(self, name: str, run: Callable[[], Awaitable[None]]) -> None:
        """Start supervising ``run`` under a unique ``name``."""
        if self._stopping:
            raise RuntimeError(f"cannot start {name}: the supervisor is stopping")
        if name in self._tasks:
            raise ValueError(f"task already supervised: {name}")
        self._tasks[name] = asyncio.create_task(self._supervise(name, run), name=name)

    async def stop(self) -> bool:
        """Cancel every task, and return whether all have finished.

        One that ignores its cancellation is logged by name. It remains in ``running``
        until it ends by itself, and may be cancelled once more by another call.
        """
        self._stopping = True
        tasks = dict(self._tasks)
        if not tasks:
            return True
        for task in tasks.values():
            task.cancel()
        _, pending = await asyncio.wait(tasks.values(), timeout=_STOP_TIMEOUT)
        for name, task in tasks.items():
            if task in pending:
                _LOGGER.error("Task %s ignored its cancellation, and may still be running", name)
                task.add_done_callback(lambda _, name=name: self._tasks.pop(name, None))
            else:
                self._tasks.pop(name, None)
        return not pending

    async def _supervise(self, name: str, run: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await run()
                if not self._stopping:
                    _LOGGER.error("Task %s returned unexpectedly", name)
            except Exception:
                # Isolation boundary: a defect in one task must not affect others.
                _LOGGER.exception("Task %s crashed", name)
            # Its cancellation was used up if the task caught it, so that alone ends nothing.
            if self._stopping:
                return
            await asyncio.sleep(self._restart_delay)
