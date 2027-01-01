"""Calculations that start from now. A model only finds the numbers in the request.

It must not calculate itself: asked for the date in 45 days, it was wrong most of the time.
"""

from calendar import monthrange
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta, tzinfo
from typing import cast

from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.skill import Argument, SkillResult
from hic_svnt_nexus.prompts import load_prompt
from hic_svnt_nexus.skills.datetime.clock import LocalClock
from hic_svnt_nexus.skills.datetime.sentences import (
    Difference,
    Direction,
    Shift,
    Unit,
    Wanted,
    speak_difference,
    speak_shift,
    write_difference,
    write_shift,
)
from hic_svnt_nexus.skills.datetime.spoken import spoken
from hic_svnt_nexus.skills.datetime.written import WRITTEN

_SPOKEN = spoken()
_LANGUAGES = ("en", "it", "es")
_FURTHEST = 1000


class DateCalculationSkill:
    """Tells which day is some days, weeks, months or years from today."""

    name = "date_calculation"
    description = load_prompt("skills/datetime/shift-description")
    arguments = (
        # First, so that the model counts in it: before, a week ago became -7 weeks.
        Argument(
            "unit",
            load_prompt("skills/datetime/shift-unit"),
            {"day": "Days", "week": "Weeks", "month": "Months", "year": "Years"},
        ),
        Argument(
            "amount", load_prompt("skills/datetime/shift-amount"), between=(-_FURTHEST, _FURTHEST)
        ),
        # Not required, because a date answers the other questions too.
        Argument(
            "wanted",
            load_prompt("skills/datetime/shift-wanted"),
            {
                "date": load_prompt("skills/datetime/shift-wanted-date"),
                "month": load_prompt("skills/datetime/shift-wanted-month"),
                "year": load_prompt("skills/datetime/shift-wanted-year"),
            },
            required=False,
        ),
    )

    def __init__(self, timezone: tzinfo, now: Callable[[], datetime] | None = None) -> None:
        self._clock = LocalClock(timezone, now) if now else LocalClock(timezone)

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        language = _read_language(context)
        amount = _read_number(arguments, "amount", -_FURTHEST, _FURTHEST)
        unit = arguments.get("unit")
        if unit not in ("day", "week", "month", "year"):
            raise ValueError("unknown unit")
        wanted = arguments.get("wanted", "date")
        if wanted not in ("date", "month", "year"):
            raise ValueError("unknown wanted answer")
        today = self._clock.read()
        if amount == 0:
            return SkillResult(
                WRITTEN.answer("date", language, today),
                language,
                _SPOKEN.answer("date", language, today),
            )
        unit = cast(Unit, unit)
        shift = Shift(today, _move(today, amount, unit), amount, unit, cast(Wanted, wanted))
        return SkillResult(write_shift(language, shift), language, speak_shift(language, shift))


class TimeDifferenceSkill:
    """Tells how long it is until the next time that a clock shows an hour, or since the last."""

    name = "time_difference"
    description = load_prompt("skills/datetime/difference-description")
    arguments = (
        Argument(
            "direction",
            load_prompt("skills/datetime/difference-direction"),
            {
                "until": load_prompt("skills/datetime/difference-until"),
                "since": load_prompt("skills/datetime/difference-since"),
            },
        ),
        # 24 is another way to say midnight.
        Argument("hour", load_prompt("skills/datetime/difference-hour"), between=(0, 24)),
        Argument(
            "minute",
            load_prompt("skills/datetime/difference-minute"),
            required=False,
            between=(0, 59),
        ),
    )

    def __init__(self, timezone: tzinfo, now: Callable[[], datetime] | None = None) -> None:
        self._clock = LocalClock(timezone, now) if now else LocalClock(timezone)

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        language = _read_language(context)
        direction = arguments.get("direction")
        if direction not in ("until", "since"):
            raise ValueError("unknown direction")
        hour = _read_number(arguments, "hour", 0, 24) % 24
        minute = _read_number({"minute": 0, **arguments}, "minute", 0, 59)
        now = self._clock.read().replace(second=0, microsecond=0)
        if (now.hour, now.minute) == (hour, minute):
            return SkillResult(
                WRITTEN.answer("time", language, now),
                language,
                _SPOKEN.answer("time", language, now),
            )
        time = _find_nearest(now, hour, minute, cast(Direction, direction))
        # Between two local times, Python would ignore that the clocks were changed.
        seconds = abs((_as_utc(time) - _as_utc(now)).total_seconds())
        hours, minutes = divmod(int(seconds) // 60, 60)
        difference = Difference(
            time,
            cast(Direction, direction),
            hours,
            minutes,
            time.date() == now.date(),
            _find_skipped(now, hour, minute, cast(Direction, direction)),
        )
        return SkillResult(
            write_difference(language, difference),
            language,
            speak_difference(language, difference),
        )


def _find_nearest(now: datetime, hour: int, minute: int, direction: Direction) -> datetime:
    """Return when a clock shows this time next, or has shown it last.

    When the clocks go back, it shows some times twice, and when they go forward, others never.
    """
    found: list[datetime] = []
    for days in (-2, -1, 0, 1, 2):
        for fold in (0, 1):
            day = now + timedelta(days=days)
            time = day.replace(hour=hour, minute=minute, fold=fold)
            if _exists(time):
                found.append(time)
    present = _as_utc(now)
    if direction == "until":
        return min((t for t in found if _as_utc(t) > present), key=_as_utc)
    return max((t for t in found if _as_utc(t) < present), key=_as_utc)


def _find_skipped(now: datetime, hour: int, minute: int, direction: Direction) -> datetime | None:
    """Return the time that anybody would expect, today or the day beside, if it does not exist."""
    time = now.replace(hour=hour, minute=minute, fold=0)
    if direction == "until" and time < now:
        time += timedelta(days=1)
    elif direction == "since" and time > now:
        time -= timedelta(days=1)
    return None if _exists(time) else time


def _exists(time: datetime) -> bool:
    """Whether the clocks show it, and do not jump over it."""
    return _as_utc(time).astimezone(time.tzinfo).replace(tzinfo=None) == time.replace(tzinfo=None)


def _as_utc(time: datetime) -> datetime:
    return time.astimezone(UTC)


def _read_language(context: RunContext) -> str:
    language = context.response_language or "en"
    if language not in _LANGUAGES:
        raise ValueError(f"unknown language: {language!r}")
    return language


def _read_number(arguments: Mapping[str, object], name: str, lowest: int, highest: int) -> int:
    value = arguments.get(name)
    if type(value) is not int or not lowest <= value <= highest:
        raise ValueError(f"{name} must be a whole number from {lowest} to {highest}")
    return value


def _move(day: datetime, amount: int, unit: Unit) -> datetime:
    if unit in ("day", "week"):
        return day + timedelta(days=amount * (7 if unit == "week" else 1))
    months = day.year * 12 + day.month - 1 + amount * (12 if unit == "year" else 1)
    year, month = months // 12, months % 12 + 1
    # A month after 31 January is the last day of February.
    return day.replace(year=year, month=month, day=min(day.day, monthrange(year, month)[1]))
