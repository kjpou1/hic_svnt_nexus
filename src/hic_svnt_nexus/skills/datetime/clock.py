"""The present moment where the user is. Knows nothing about words."""

from collections.abc import Callable
from datetime import UTC, datetime, tzinfo


def _utc_now() -> datetime:
    return datetime.now(UTC)


class LocalClock:
    """The system clock in one timezone. ``now`` replaces the clock in tests."""

    def __init__(self, timezone: tzinfo, now: Callable[[], datetime] = _utc_now) -> None:
        self._timezone = timezone
        self._now = now

    def read(self) -> datetime:
        """The current moment, which knows its timezone."""
        return self._now().astimezone(self._timezone)
