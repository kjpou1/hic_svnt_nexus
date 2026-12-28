"""Ownership of long-lived asyncio tasks."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

_LOGGER = logging.getLogger(__name__)
# Longer than any device needs to close its connection.
_STOP_TIMEOUT = 5.0


class TaskSupervisor:
    """Run named tasks in isolation, restarting any that crash or return."""

    def __init__(self, restart_delay: float = 5.0) -> None:
        self._restart_delay = restart_delay
        self._tasks: dict[str, asyncio.Task[None]] = {}

    @property
    def running(self) -> frozenset[str]:
        """Names of the tasks currently owned."""
        return frozenset(self._tasks)

    def start(self, name: str, run: Callable[[], Awaitable[None]]) -> None:
        """Start supervising ``run`` under a unique ``name``."""
        if name in self._tasks:
            raise ValueError(f"task already supervised: {name}")
        self._tasks[name] = asyncio.create_task(self._supervise(name, run), name=name)

    async def stop(self) -> bool:
        """Cancel every task, and return whether all have finished.

        One that ignores its cancellation is logged by name, and remains in ``running``.
        """
        if not self._tasks:
            return True
        for task in self._tasks.values():
            task.cancel()
        done, pending = await asyncio.wait(self._tasks.values(), timeout=_STOP_TIMEOUT)
        self._tasks = {name: task for name, task in self._tasks.items() if task in pending}
        for task in done:
            if not task.cancelled() and (error := task.exception()) is not None:
                _LOGGER.error("Task %s failed while stopping", task.get_name(), exc_info=error)
        for name in self._tasks:
            _LOGGER.error("Task %s ignored its cancellation, and may still be running", name)
        return not pending

    async def _supervise(self, name: str, run: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await run()
                _LOGGER.error("Task %s returned unexpectedly", name)
            except Exception:
                # Isolation boundary: a defect in one task must not affect others.
                _LOGGER.exception("Task %s crashed", name)
            await asyncio.sleep(self._restart_delay)
