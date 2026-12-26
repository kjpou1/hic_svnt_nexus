"""Ownership of long-lived asyncio tasks."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

_LOGGER = logging.getLogger(__name__)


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

    async def stop(self) -> None:
        """Cancel every task and wait until all have finished."""
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        try:
            results = await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            self._tasks.clear()
        for task, result in zip(tasks, results, strict=True):
            if isinstance(result, Exception):
                _LOGGER.error("Task %s failed while stopping", task.get_name(), exc_info=result)

    async def _supervise(self, name: str, run: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await run()
                _LOGGER.error("Task %s returned unexpectedly", name)
            except Exception:
                # Isolation boundary: a defect in one task must not affect others.
                _LOGGER.exception("Task %s crashed", name)
            await asyncio.sleep(self._restart_delay)
