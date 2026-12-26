"""Current time, date and weekday."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, tzinfo

from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.skill import SkillResult

NAME = "datetime"


def _utc_now() -> datetime:
    return datetime.now(UTC)


class DateTimeSkill:
    """Answers from the system clock in one configured timezone.

    The ``query`` argument is ``time``, ``date`` or ``weekday``.
    """

    name = NAME
    description = "Tells the current local time, date or day of the week."

    def __init__(self, timezone: tzinfo, now: Callable[[], datetime] = _utc_now) -> None:
        self._timezone = timezone
        self._now = now

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        now = self._now().astimezone(self._timezone)
        match arguments.get("query"):
            case "time":
                return SkillResult(f"It is {now:%H:%M}.")
            case "date":
                return SkillResult(f"Today is {now:%A}, {now.day} {now:%B %Y}.")
            case "weekday":
                return SkillResult(f"Today is {now:%A}.")
            case query:
                raise ValueError(f"unknown query: {query!r}")
