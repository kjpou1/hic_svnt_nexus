"""Reads stored request records back, for a view of recent activity.

The files belong to ``jsonl.BoundedFile``, which may append to or replace them at any
moment. Nothing here changes them, and what is read is limited.
"""

import asyncio
import contextlib
import logging
import math
import os
import threading
from collections import Counter
from collections.abc import Iterable, Sequence
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, BinaryIO, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    computed_field,
    model_validator,
)

from hic_svnt_nexus.harness.records import BEFORE_ASKING
from hic_svnt_nexus.observability.jsonl import MAX_NUMBER

_LOGGER = logging.getLogger(__name__)

MAX_RECORDS = 2000
MAX_BYTES = 4_000_000
# Each is held open during a read.
MAX_FILES = 64
MAX_LISTED = 200
READ_TIMEOUT = 2.0
# Requests belong to one group until nothing has been running for this long.
GROUP_GAP = timedelta(seconds=30)

Period = Literal["1h", "24h", "7d", "all"]
PERIODS: dict[Period, timedelta | None] = {
    "1h": timedelta(hours=1),
    "24h": timedelta(days=1),
    "7d": timedelta(days=7),
    "all": None,
}
OutcomeFilter = Literal["completed", "failed", "cancelled", "refused"]
NOT_RECORDED = "not_recorded"
"""The origin of records from before requests had one."""
OriginFilter = Literal["production", "experiment", "evaluation", "not_recorded"]

Word = Annotated[str, Field(pattern=r"^[a-z0-9_-]{1,64}$")]
PromptName = Annotated[str, Field(pattern=r"^[a-z0-9_.]{1,64}$")]
Name = Annotated[str, Field(min_length=1, max_length=200)]
Purpose = Literal["routing", "conversation", "skill"]
# The bounds of the writer: whatever lies outside was not written by it.
Count = Annotated[int, Field(ge=0, le=MAX_NUMBER)]
Seconds = Annotated[float, Field(ge=0, le=MAX_NUMBER, allow_inf_nan=False)]
Credits = Seconds


# Stored records, as far as the view needs them. Fields that are not named here, such as
# the conversation's identifier, are dropped while reading and cannot be passed on.


class _Stored(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, strict=True)


class Step(_Stored):
    offset_seconds: Seconds | None
    seconds: Seconds | None


class ModelMeasurements(_Stored):
    """Measured by Nexus. ``first_text_seconds`` counts from the start of the call."""

    offset_seconds: Seconds | None
    seconds: Seconds | None
    first_text_seconds: Seconds | None
    delivery_seconds: Seconds | None = None
    """How long the consumer held events, such as for a slow client. Part of ``seconds``. Null
    if it was not recorded; zero is a measurement."""
    delivery_before_first_text_seconds: Seconds | None = None
    """The part of it before the first text. Also null if no text arrived."""
    history_turns: Count | None
    history_turns_sent: Count | None
    history_characters_sent: Count | None


class Usage(_Stored):
    input_tokens: Count | None
    cached_input_tokens: Count | None
    output_tokens: Count | None

    @model_validator(mode="after")
    def _check_cached_input(self) -> Self:
        # As in the contract of providers; otherwise a hit rate could exceed 100 %.
        cached, total = self.cached_input_tokens, self.input_tokens
        if cached is not None and total is not None and cached > total:
            raise ValueError("cached input tokens must not exceed the input tokens")
        return self


class Timings(_Stored):
    total_seconds: Seconds | None
    load_seconds: Seconds | None
    prompt_seconds: Seconds | None
    generation_seconds: Seconds | None


class ServiceReport(_Stored):
    """Claimed by the service. ``verified`` applies to ``timings`` too."""

    verified: bool
    reason: Word | None
    verified_usage: Usage | None
    unverified_usage: Usage | None
    timings: Timings | None


class Prompt(_Stored):
    """Which prompt it was. Never its text."""

    name: PromptName | None
    fingerprint: Word | None


class Cost(_Stored):
    """What a model call cost, as it was known then. Nothing is calculated afterwards."""

    basis: Word
    """``zero_metered``, ``estimated`` from configured prices, or ``unknown``."""
    amount: Annotated[float, Field(ge=0, le=MAX_NUMBER, allow_inf_nan=False)] | None
    """Only if it was estimated, like the others."""
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None
    prices_of: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None
    """The date of the prices."""


class ModelCall(_Stored):
    call_id: Word | None = None
    """This, the purpose, the prompt and the schema are null in earlier records."""
    purpose: Word | None = None
    prompt: Prompt | None = None
    answer_schema: Word | None = None
    """Null if the answer was free text, or if ``call_id`` is null."""
    outcome: Word | None
    provider: Name | None
    model: Name | None
    measured_by_nexus: ModelMeasurements
    reported_by_service: ServiceReport | None
    cost: Cost | None = None
    """Null in earlier records, and for a call that was never sent."""

    @property
    def verified_usage(self) -> Usage | None:
        report = self.reported_by_service
        return report.verified_usage if report and report.verified else None

    @property
    def is_never_sent(self) -> bool:
        """Whether the record proves that no tokens were used. As in ``calls.js``.

        Nexus names the provider just before it asks. Other outcomes may also come from a
        defective provider, and prove nothing.
        """
        is_unnamed = self.provider is None and self.model is None
        return is_unnamed and self.reported_by_service is None and self.outcome in BEFORE_ASKING


class ToolCall(_Stored):
    """A tool that a model asked for, or a person in the Lab. Arguments and results are not in the records."""

    call_id: Word
    requested_by: Word | None
    """The ``call_id`` of the model call that asked for it. Null for a person."""
    result_sent_to: Word | None
    """That of the model call that was first given its result. Null if there was none."""
    name: Name | None
    """``unrecognized`` if the model invented it."""
    outcome: Word | None
    reason: Word | None
    """Why the tool gave no answer. Null if it gave one, also if that was an error."""
    offset_seconds: Seconds | None
    """This and the duration are null, not zero, if it did not begin."""
    seconds: Seconds | None
    truncated: bool
    """Whether the model got only the beginning of the result."""
    configured_credits: Credits | None = None
    """As somebody has configured them, and not reported by the service. Null, not 0, if nobody
    had, if the tool was not executed, and in earlier records."""

    @property
    def server(self) -> str | None:
        """Of an MCP tool. Its name begins with the one of the server, which never has "__"."""
        server, mark, _ = (self.name or "").partition("__")
        return server if server and mark else None


class OfferedSkill(_Stored):
    name: Name | None
    arguments: list[Name | None]

    @model_validator(mode="before")
    @classmethod
    def _accept_name(cls, value: object) -> object:
        # For a short time, only names were stored.
        return {"name": value, "arguments": []} if isinstance(value, str) else value


class RouteAttempt(_Stored):
    """What one router found, and why the chain stopped there or went on."""

    router: Name | None
    outcome: Word | None
    seconds: Seconds | None
    then: Word | None
    model_call: ModelCall | None = None
    """Of the router, whose offset counts from the start of the attempt. Only in ``usage`` of
    the summary."""
    offered: list[OfferedSkill] = []
    """What a model could choose from. Empty in earlier records."""
    reason: Word | None = None
    """Why the answer of a model was not accepted. Null if it was."""


class RouteStep(Step):
    outcome: Word | None = None
    """Null if routing ended without a decision, or if ``attempts`` is null."""
    attempts: list[RouteAttempt] | None = None
    """In the order of execution. Null in records from before Milestone 06, which do not have
    it; empty if no attempt was recorded."""
    interrupted_model_calls: list[ModelCall] = []
    """What routers had asked if routing never returned, such as after a cancellation."""


class SkillStep(Step):
    name: Name | None


class ToolPreparation(Step):
    """Finding out which tools the run may use, before the model is asked."""

    outcome: Word | None
    """``completed`` does not say that every source of tools was reached."""
    tools_offered: Count | None
    """Null unless it completed."""


class RunMeasurements(_Stored):
    """Measured by Nexus."""

    seconds: Seconds | None
    conversation_held_seconds: Seconds | None = None
    """From the start until the conversation was free for the next request. Null if it was not
    recorded."""
    route: RouteStep | None
    skill: SkillStep | None
    tool_preparation: ToolPreparation | None = None
    """Null if it did not happen, such as for a skill, and in earlier records."""


class LanguageResolution(_Stored):
    """How the language of an answer was decided, as it was recorded then."""

    request: Word | None
    request_source: Word | None
    policy: Word | None
    """This, its source and the response are null without a skill."""
    policy_source: Word | None
    response: Word | None
    response_source: Word | None


class StoredRun(_Stored):
    schema_version: Literal[1]
    kind: Literal["run"]
    recorded_at: AwareDatetime
    started_at: AwareDatetime
    run_id: Word
    client_id: Word
    origin: Word | None = None
    """``production``, ``experiment`` or ``evaluation``. Null in earlier records."""
    outcome: Word | None
    failure: Word | None
    response: Word | None = None
    """``unsupported`` if Nexus could only say that it has no answer, although ``outcome`` is
    ``completed``. Null for any other outcome. For a completed run, null means not recorded."""
    language: LanguageResolution | None = None
    """Null in earlier records."""
    measured_by_nexus: RunMeasurements
    earlier_model_calls: list[ModelCall] | None = None
    """Those before ``model_call``, in the order in which they began. Empty if there were none.
    Null in records from before runs could use tools, which do not have it."""
    model_call: ModelCall | None
    """The last one. Null if no model was asked for the answer. Calls of routers are in
    ``measured_by_nexus.route``."""
    tool_calls: list[ToolCall] | None = None
    """In the order in which the models asked for them. Empty and null as above."""

    @property
    def conversation_calls(self) -> list[ModelCall]:
        """All recorded model calls for the answer or of the skill, without those of routers."""
        last = [self.model_call] if self.model_call else []
        return [*(self.earlier_model_calls or []), *last]

    @property
    def routing_calls(self) -> list[ModelCall]:
        """All recorded model calls of routers, also if routing was interrupted."""
        route = self.measured_by_nexus.route
        if route is None:
            return []
        asked = [attempt.model_call for attempt in route.attempts or [] if attempt.model_call]
        return [*asked, *route.interrupted_model_calls]

    @property
    def may_lack_routing_calls(self) -> bool:
        """Whether routers may have asked a model without a record of it. As in ``usage.js``."""
        route = self.measured_by_nexus.route
        if route is None:
            return False
        if route.attempts is None:
            return True
        # Only a router that asks a model offers it skills.
        is_lacking = any(each.offered and not each.model_call for each in route.attempts)
        return is_lacking or (route.outcome is None and not self.routing_calls)

    @property
    def may_lack_conversation_calls(self) -> bool:
        # Without a last call, there was no earlier one either.
        return self.model_call is not None and self.earlier_model_calls is None

    @property
    def model(self) -> str | None:
        """The latest one that is known: a call that was refused at once does not name any."""
        calls = reversed(self.conversation_calls)
        return next((call.model for call in calls if call.model), None)

    @computed_field
    @property
    def first_answer_text_seconds(self) -> float | None:
        """From the start of the run until the first text of the final answer arrived in Nexus,
        and not until it was seen or heard. Calculated from the last model call, so text that an
        earlier one wrote before it asked for a tool does not count.

        Null unless the run was answered and the time is known. Null for a skill, whose text
        appears only at its end.
        """
        is_answered = self.outcome == "completed" and self.response == "answered"
        if not is_answered or self.measured_by_nexus.skill or self.model_call is None:
            return None
        measured = self.model_call.measured_by_nexus
        if measured.offset_seconds is None or measured.first_text_seconds is None:
            return None
        return measured.offset_seconds + measured.first_text_seconds

    @property
    def ended_at(self) -> datetime:
        try:
            return self.started_at + timedelta(seconds=self.measured_by_nexus.seconds or 0)
        except OverflowError:  # Allowed by the bounds, but after the last possible date.
            return self.started_at


class StoredRefusal(_Stored):
    schema_version: Literal[1]
    kind: Literal["refused_request"]
    recorded_at: AwareDatetime
    # Has no duration, so one name for the time of both kinds is enough here.
    started_at: AwareDatetime = Field(validation_alias="refused_at")
    client_id: Word
    origin: Word | None = None
    reason: Word | None

    @property
    def outcome(self) -> str:
        return "refused"

    @property
    def model(self) -> None:
        return None

    @property
    def ended_at(self) -> datetime:
        return self.started_at


StoredRecord = Annotated[StoredRun | StoredRefusal, Field(discriminator="kind")]
_RECORD: TypeAdapter[StoredRun | StoredRefusal] = TypeAdapter(StoredRecord)


# The answer to the view


class TokenTotal(BaseModel):
    """``tokens`` is null, not zero, if no call reported them verifiably."""

    tokens: int | None
    calls: int

    @classmethod
    def of(cls, values: Iterable[int | None]) -> Self:
        known = [value for value in values if value is not None]
        return cls(tokens=sum(known) if known else None, calls=len(known))


class TokenSum(TokenTotal):
    """``tokens`` is 0 only if that was reported, or if it is known that nothing was sent."""

    complete: bool
    """Otherwise there were at least these."""


class EstimatedCost(BaseModel):
    currency: str
    amount: float
    model_calls: int


class CostTotal(BaseModel):
    """What some calls cost. Each call is in exactly one of these, except those never sent."""

    estimated: list[EstimatedCost]
    """One for each currency. They are never added to each other."""
    zero_metered_model_calls: int
    unknown_model_calls: int
    not_recorded_model_calls: int
    """Of requests from before costs were recorded."""
    unknown_tool_calls: int
    """Those that may have been executed. Nothing says what they cost."""
    complete: bool
    """Whether the cost of everything is known."""


class ServerCredits(BaseModel):
    """The configured credits of the tools of one MCP server, for calls that may have run.

    Those of several servers are never added, because each service has credits of its own.
    """

    server: str | None
    """Null for tools that belong to none."""
    credits: float | None
    """Null, not 0, if no call has any recorded."""
    credited_calls: int
    tool_calls: int
    complete: bool
    """Whether each call has its credits. Otherwise there were at least these."""


class CallUsage(BaseModel):
    """What some model calls used. Cached input is a part of the input."""

    model_calls: int
    never_sent: int
    """Those of them that never reached a service. They used nothing."""
    input: TokenSum
    cached_input: TokenSum
    output: TokenSum
    cost: CostTotal


class PurposeUsage(CallUsage):
    purpose: Purpose
    requests_lacking_calls: int
    """Requests that may have had more calls than were recorded."""


class ServiceUsage(CallUsage):
    """Calls that may be lacking belong to no service, and so are not considered."""

    provider: str | None
    model: str | None
    """Both are null for calls that name no service, such as those that were never sent."""


class UsageTotals(CallUsage):
    """Every model call of the requests, each once, also those of routers."""

    requests_lacking_calls: int
    by_purpose: list[PurposeUsage]
    by_service: list[ServiceUsage]
    """The one with the most tokens comes first."""
    credits_by_server: list[ServerCredits]


class Average(BaseModel):
    seconds: float | None
    requests: int

    @classmethod
    def of(cls, values: Iterable[float | None]) -> Self:
        known = [value for value in values if value is not None]
        return cls(seconds=sum(known) / len(known) if known else None, requests=len(known))


class Summary(BaseModel):
    """Everything in the period and of the model, whatever its outcome."""

    total: int
    completed: int
    failed: int
    cancelled: int
    refused: int
    unrecognized: int
    by_origin: dict[str, int]
    """How many of them have which origin, with ``not_recorded``. Only those that occur."""
    completion_rate: float | None
    """Completed requests among all, including cancelled and refused ones."""
    duration: Average
    first_answer_text: Average
    """Of the runs that have ``first_answer_text_seconds``, and ``requests`` says how many."""
    model_calls: int
    """All for answers and of skills, including those whose usage is unknown or not verified.
    Calls of routers are only in ``usage``. So are they in none of the totals here."""
    model_calls_never_sent: int
    """Those of them that used nothing. A total from fewer than the others is incomplete."""
    input: TokenTotal
    output: TokenTotal
    cached_input: TokenTotal
    cache_hit_rate: float | None
    """Among the calls that reported both input and cached input."""
    usage: UsageTotals


class Coverage(BaseModel):
    """What the answer is based on, as opposed to what was asked for."""

    period_start: datetime | None
    """Null for all retained records."""
    records_read: int
    oldest: datetime | None
    newest: datetime | None
    limited: bool
    """Older records are retained, but were not read because of a limit."""
    complete_from: datetime | None
    """With ``limited``: everything that began later was read."""
    covers_period: bool
    """Whether all retained records of the period were read."""
    skipped_lines: int
    unreadable_files: int


class ActivityRequest(BaseModel):
    group: datetime
    """Start of the group: requests without a longer pause between them."""
    record: StoredRecord


class Activity(BaseModel):
    storage: Literal["ok", "empty", "damaged", "disabled", "unavailable"]
    """``damaged``: there are lines, but none of them is a readable record."""
    summary: Summary | None = None
    coverage: Coverage | None = None
    models: list[str] = []
    """All that occur in the records that were read, whatever the filters."""
    clients: list[str] = []
    """The same for clients: ``http`` for a browser, otherwise the name of a device."""
    matching: int = 0
    """How many match all filters; ``requests`` holds the newest of them."""
    requests: list[ActivityRequest] = []


# Reading


@dataclass(frozen=True, slots=True)
class Reading:
    """What was found; ``records`` are in the order in which they began, latest first."""

    records: Sequence[StoredRun | StoredRefusal] = ()
    limited: bool = False
    skipped_lines: int = 0
    unreadable_files: int = 0


def read_records(
    path: Path, max_files: int, *, max_records: int = MAX_RECORDS, max_bytes: int = MAX_BYTES
) -> Reading:
    """Read the newest records of ``path`` and of the files that it replaced. Blocks."""
    with contextlib.ExitStack() as stack:
        files, unreadable, limited = _open_all(path, max_files, stack)
        records: list[StoredRun | StoredRefusal] = []
        skipped = 0
        for file in files:
            if max_bytes <= 0 or len(records) >= max_records:
                limited = True
                break
            try:
                size = os.fstat(file.fileno()).st_size
                file.seek(max(0, size - max_bytes))
                data = file.read(min(size, max_bytes))
            except OSError:
                unreadable += 1
                continue
            lines = data.split(b"\n")
            # Still being written, or left behind by a crash.
            lines.pop()
            if size > max_bytes:
                limited = True
                # Its beginning was not read.
                del lines[:1]
            max_bytes -= len(data)
            for position in range(len(lines) - 1, -1, -1):
                if not lines[position].strip():
                    continue
                if len(records) >= max_records:
                    limited = True
                    break
                try:
                    records.append(_RECORD.validate_json(lines[position]))
                except ValidationError:
                    skipped += 1
    records.sort(key=lambda record: record.started_at, reverse=True)
    return Reading(records, limited, skipped, unreadable)


def _open_all(
    path: Path, max_files: int, stack: contextlib.ExitStack
) -> tuple[list[BinaryIO], int, bool]:
    """Open all files, newest first, before any is read.

    A rotation meanwhile only moves files towards the end, where they are found again
    and recognized. While a file is open, no other can get its identity.
    """
    files: list[BinaryIO] = []
    seen: set[tuple[int, int]] = set()
    unreadable = 0
    for number in range(min(max_files, MAX_FILES)):
        numbered = path.with_name(f"{path.name}.{number}") if number else path
        try:
            file = stack.enter_context(numbered.open("rb"))
            status = os.fstat(file.fileno())
        except FileNotFoundError:
            continue
        except OSError:
            unreadable += 1
            continue
        if (status.st_dev, status.st_ino) not in seen:
            seen.add((status.st_dev, status.st_ino))
            files.append(file)
    more = max_files > MAX_FILES and path.with_name(f"{path.name}.{MAX_FILES}").exists()
    return files, unreadable, more


class ActivityLog:
    """Reads the configured files without making the event loop wait.

    There is at most one read at a time, shared by everyone who asks meanwhile. If the
    disk does not answer, they give up, but the read stays the only one until it ends.
    Its thread is a daemon, so that it cannot keep Nexus from ending.
    """

    def __init__(
        self, path: Path | None, max_files: int = MAX_FILES, *, timeout: float = READ_TIMEOUT
    ) -> None:
        """``path`` is the newest file, or ``None`` if no records are stored."""
        self._path = path
        self._max_files = max_files
        self._timeout = timeout
        self._reading: Future[Reading] | None = None

    async def query(
        self,
        period: Period,
        model: str | None,
        outcome: OutcomeFilter | None,
        now: datetime,
        *,
        client: str | None = None,
        origin: OriginFilter | None = None,
        run: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> Activity:
        """Describe recent requests; an empty ``model`` selects those without one.

        ``run`` is the identifier of a run, or how it begins. ``since`` and ``until`` narrow
        the period further.
        """
        if self._path is None:
            return Activity(storage="disabled")
        try:
            reading = await self._read(self._path)
        except (OSError, RuntimeError, TimeoutError) as error:
            _LOGGER.warning("Request records cannot be read: %s", type(error).__name__)
            return Activity(storage="unavailable")
        if not reading.records and reading.unreadable_files:
            return Activity(storage="unavailable")
        return summarize(
            reading,
            period,
            model,
            outcome,
            now,
            client=client,
            origin=origin,
            run=run,
            since=since,
            until=until,
        )

    async def _read(self, path: Path) -> Reading:
        reading = self._reading
        if reading is None or reading.done():
            reading = self._reading = self._start(path)
        try:
            # Neither a time limit nor a client that leaves can cancel a running future.
            return await asyncio.wait_for(asyncio.wrap_future(reading), self._timeout)
        finally:
            if reading.done() and self._reading is reading:
                self._reading = None  # Do not keep the records in memory.

    def _start(self, path: Path) -> Future[Reading]:
        future: Future[Reading] = Future()
        future.set_running_or_notify_cancel()

        def work() -> None:
            try:
                future.set_result(read_records(path, self._max_files))
            except BaseException as error:  # noqa: BLE001 -- handed to those who wait
                future.set_exception(error)

        threading.Thread(target=work, name="read request records", daemon=True).start()
        return future


# Evaluation


def summarize(
    reading: Reading,
    period: Period,
    model: str | None,
    outcome: OutcomeFilter | None,
    now: datetime,
    *,
    client: str | None = None,
    origin: OriginFilter | None = None,
    run: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Activity:
    """Select records and calculate totals from them, without counting unknown as zero."""
    records = reading.records
    length = PERIODS[period]
    starts = [now - length] if length else []
    start = max([*starts, since] if since else starts, default=None)
    selected = [
        (group, record)
        for group, record in zip(_groups(records), records, strict=True)
        if (start is None or record.started_at >= start)
        and (until is None or record.started_at <= until)
        and (model is None or (record.model or "") == model)
        and (client is None or record.client_id == client)
        and (origin is None or (record.origin or NOT_RECORDED) == origin)
    ]
    listed = [
        (group, record)
        for group, record in selected
        if (outcome is None or record.outcome == outcome)
        # A refused request has no run.
        and (run is None or (isinstance(record, StoredRun) and record.run_id.startswith(run)))
    ]
    # Records are stored when requests end, so this is where the part that was read begins.
    complete_from = min((record.recorded_at for record in records), default=None)
    return Activity(
        storage="ok" if records else "damaged" if reading.skipped_lines else "empty",
        summary=_summary([record for _, record in selected]),
        coverage=Coverage(
            period_start=start,
            records_read=len(records),
            oldest=records[-1].started_at if records else None,
            newest=records[0].started_at if records else None,
            limited=reading.limited,
            complete_from=complete_from if reading.limited else None,
            covers_period=not reading.unreadable_files
            and (
                not reading.limited
                or (start is not None and complete_from is not None and start >= complete_from)
            ),
            skipped_lines=reading.skipped_lines,
            unreadable_files=reading.unreadable_files,
        ),
        models=sorted({record.model for record in records if record.model}),
        clients=sorted({record.client_id for record in records}),
        matching=len(listed),
        requests=[
            ActivityRequest(group=group, record=record) for group, record in listed[:MAX_LISTED]
        ],
    )


def _groups(records: Sequence[StoredRun | StoredRefusal]) -> list[datetime]:
    """Return for each record when its group began.

    A group ends when nothing has been running for ``GROUP_GAP``. Filters must not matter
    here: the time between two failures is no pause if something else was running.

    Refused requests never ran, so they join a group but do not keep it open. During
    inactivity, they form groups of their own, which no run joins.
    """
    groups: list[datetime] = []
    active_until: datetime | None = None
    # The latest refused request, while the current group holds nothing else.
    refused_at: datetime | None = None
    for record in reversed(records):
        is_run = isinstance(record, StoredRun)
        previous = active_until if is_run or refused_at is None else refused_at
        begins = previous is None or record.started_at - previous >= GROUP_GAP
        groups.append(record.started_at if begins else groups[-1])
        if is_run:
            active_until = max(active_until or record.ended_at, record.ended_at)
            refused_at = None
        elif begins or refused_at is not None:
            refused_at = record.started_at
    groups.reverse()
    return groups


def _summary(records: Sequence[StoredRun | StoredRefusal]) -> Summary:
    runs = [record for record in records if isinstance(record, StoredRun)]
    calls = [call for run in runs for call in run.conversation_calls]
    usages = [call.verified_usage for call in calls if call.verified_usage]
    outcomes = [record.outcome for record in records]
    counts = {
        name: outcomes.count(name) for name in ("completed", "failed", "cancelled", "refused")
    }
    cached = [
        (usage.cached_input_tokens, usage.input_tokens)
        for usage in usages
        if usage.cached_input_tokens is not None and usage.input_tokens is not None
    ]
    cacheable = sum(tokens for _, tokens in cached)
    return Summary(
        total=len(records),
        **counts,
        unrecognized=len(records) - sum(counts.values()),
        by_origin=dict(Counter(record.origin or NOT_RECORDED for record in records)),
        completion_rate=counts["completed"] / len(records) if records else None,
        duration=Average.of(run.measured_by_nexus.seconds for run in runs),
        first_answer_text=Average.of(run.first_answer_text_seconds for run in runs),
        model_calls=len(calls),
        model_calls_never_sent=sum(call.is_never_sent for call in calls),
        input=TokenTotal.of(usage.input_tokens for usage in usages),
        output=TokenTotal.of(usage.output_tokens for usage in usages),
        cached_input=TokenTotal.of(usage.cached_input_tokens for usage in usages),
        cache_hit_rate=sum(hit for hit, _ in cached) / cacheable if cacheable else None,
        usage=_usage(runs),
    )


def _usage(runs: Sequence[StoredRun]) -> UsageTotals:
    calls: dict[Purpose, list[ModelCall]] = {"routing": [], "conversation": [], "skill": []}
    lacking: dict[Purpose, int] = dict.fromkeys(calls, 0)
    services: dict[tuple[str | None, str | None], list[ModelCall]] = {}
    for run in runs:
        answering: Purpose = "skill" if run.measured_by_nexus.skill else "conversation"
        calls["routing"] += run.routing_calls
        calls[answering] += run.conversation_calls
        lacking["routing"] += run.may_lack_routing_calls
        lacking[answering] += run.may_lack_conversation_calls
        for call in (*run.routing_calls, *run.conversation_calls):
            services.setdefault((call.provider, call.model), []).append(call)
    lacking_any = sum(run.may_lack_routing_calls or run.may_lack_conversation_calls for run in runs)
    by_service = [
        ServiceUsage(provider=provider, model=model, **_add_up(own, is_lacking=False))
        for (provider, model), own in services.items()
    ]
    by_service.sort(
        key=lambda each: (
            -((each.input.tokens or 0) + (each.output.tokens or 0)),
            each.provider or "",
            each.model or "",
        )
    )
    return UsageTotals(
        **_add_up(
            [call for own in calls.values() for call in own],
            is_lacking=lacking_any > 0,
            tool_calls=sum(
                tool.outcome != "not_executed" for run in runs for tool in run.tool_calls or []
            ),
        ),
        requests_lacking_calls=lacking_any,
        by_purpose=[
            PurposeUsage(
                purpose=purpose,
                requests_lacking_calls=lacking[purpose],
                **_add_up(own, is_lacking=lacking[purpose] > 0),
            )
            for purpose, own in calls.items()
            if own or lacking[purpose]
        ],
        by_service=by_service,
        credits_by_server=_add_credits(runs),
    )


def _add_credits(runs: Sequence[StoredRun]) -> list[ServerCredits]:
    servers: dict[str | None, list[float | None]] = {}
    for run in runs:
        for call in run.tool_calls or []:
            if call.outcome != "not_executed":
                servers.setdefault(call.server, []).append(call.configured_credits)
    result: list[ServerCredits] = []
    for server, credits in sorted(servers.items(), key=lambda each: each[0] or ""):
        known = [value for value in credits if value is not None]
        result.append(
            ServerCredits(
                server=server,
                credits=math.fsum(known) if known else None,
                credited_calls=len(known),
                tool_calls=len(credits),
                complete=len(known) == len(credits),
            )
        )
    return result


def _add_costs(calls: Sequence[ModelCall], *, is_lacking: bool, tool_calls: int) -> CostTotal:
    sent = [call.cost for call in calls if not call.is_never_sent]
    estimates: dict[str, list[float]] = {}
    for cost in sent:
        if cost and cost.basis == "estimated" and cost.currency and cost.amount is not None:
            estimates.setdefault(cost.currency, []).append(cost.amount)
    zero_metered = sum(cost is not None and cost.basis == "zero_metered" for cost in sent)
    known = zero_metered + sum(map(len, estimates.values()))
    not_recorded = sent.count(None)
    return CostTotal(
        estimated=[
            EstimatedCost(currency=currency, amount=math.fsum(own), model_calls=len(own))
            for currency, own in sorted(estimates.items())
        ],
        zero_metered_model_calls=zero_metered,
        unknown_model_calls=len(sent) - known - not_recorded,
        not_recorded_model_calls=not_recorded,
        unknown_tool_calls=tool_calls,
        complete=known == len(sent) and not tool_calls and not is_lacking,
    )


def _add_up(calls: Sequence[ModelCall], *, is_lacking: bool, tool_calls: int = 0) -> dict[str, Any]:
    """Return the fields of ``CallUsage``. ``is_lacking``: there may have been more calls.

    ``tool_calls`` have no tokens, and only matter for the cost.
    """
    usages = [call.verified_usage for call in calls if call.verified_usage]
    never_sent = sum(call.is_never_sent for call in calls)

    def add(values: Iterable[int | None]) -> TokenSum:
        known = [value for value in values if value is not None]
        complete = not is_lacking and len(known) + never_sent == len(calls)
        tokens = sum(known) if known or complete else None
        return TokenSum(tokens=tokens, calls=len(known), complete=complete)

    return {
        "model_calls": len(calls),
        "never_sent": never_sent,
        "input": add(usage.input_tokens for usage in usages),
        "cached_input": add(usage.cached_input_tokens for usage in usages),
        "output": add(usage.output_tokens for usage in usages),
        "cost": _add_costs(calls, is_lacking=is_lacking, tool_calls=tool_calls),
    }
