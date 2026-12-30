"""Current time, date and weekday."""

from collections.abc import Callable, Mapping
from datetime import datetime, tzinfo

from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.skill import Argument, SkillResult
from hic_svnt_nexus.skills.datetime.clock import LocalClock
from hic_svnt_nexus.skills.datetime.spoken import spoken
from hic_svnt_nexus.skills.datetime.written import WRITTEN

NAME = "datetime"
_SPOKEN = spoken()


class DateTimeSkill:
    """Answers from the system clock in one configured timezone.

    The ``query`` argument is ``time``, ``date`` or ``weekday``. The response language is
    ``en``, ``it`` or ``es``, and English if nothing decides it.

    Every answer has a wording for reading and one for listening, both of the same moment.
    """

    name = NAME
    description = (
        "Tells the current local time, today's date or today's day of the week. Not for other "
        "places, other days, opening hours or calculations with dates."
    )
    arguments = (
        Argument(
            "query",
            "What is asked for?",
            {
                "time": "The current time of day",
                "date": "Today's date",
                "weekday": "Today's day of the week",
            },
        ),
    )

    def __init__(self, timezone: tzinfo, now: Callable[[], datetime] | None = None) -> None:
        self._clock = LocalClock(timezone, now) if now else LocalClock(timezone)

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        query, language = arguments.get("query"), context.response_language or "en"
        # Read once, so that both wordings are about the same moment.
        moment = self._clock.read()
        return SkillResult(
            WRITTEN.answer(query, language, moment),
            language,
            _SPOKEN.answer(query, language, moment),
        )
