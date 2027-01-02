"""The activity page, with records from a temporary file."""

import csv
import io
import json
import re
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from conftest import FRONTEND
from fixtures.ollama_server import OllamaServer, ollama_serving
from fixtures.records import ANSWERING_CALL, ASKING_CALL, CALL, NOW, RUN, SEARCH, TOOL_RUN
from fixtures.server import serving
from playwright.async_api import Browser, Locator, Page, Route, expect

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import (
    BackendConfig,
    InferenceConfig,
    InferenceDiagnosticsConfig,
    JsonlConfig,
    LlmRoutingConfig,
    ObservabilityConfig,
    RoutingConfig,
    Settings,
)
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.core.workspace import OwnedWorkspace
from hic_svnt_nexus.harness.context import ClientId, ConversationId, RunId, RunRequest
from hic_svnt_nexus.harness.inference import InferenceFinished, InferenceTimings, TokenUsage
from hic_svnt_nexus.harness.inspection import InspectedCall
from hic_svnt_nexus.harness.prompts import PromptIdentity
from hic_svnt_nexus.harness.records import (
    RefusedRequest,
    RequestRecord,
    StepRecord,
    ToolCallRecord,
    ToolPreparationRecord,
)
from hic_svnt_nexus.harness.router import OfferedSkill, RouteAttempt
from hic_svnt_nexus.observability.diagnostics import DiagnosticsPolicy
from hic_svnt_nexus.observability.jsonl import to_json

pytestmark = pytest.mark.asyncio(loop_scope="session")

NAMES = {"local", "small", "large", "datetime", "phrases", "query"}
REPORT = InferenceFinished("stop", TokenUsage(1200, 40, 900), InferenceTimings(2.2, 0.25, 0.1, 1.6))


def run(name: str, start: datetime, seconds: float, **changes: Any) -> RequestRecord:
    """A run whose identifier begins with ``name``, which is hexadecimal."""
    call = replace(CALL, seconds=seconds - 0.1, reported=REPORT)
    return replace(
        RUN,
        run_id=RunId(name.ljust(32, "0")),
        conversation_id=ConversationId("f" * 32),
        started_at=start,
        seconds=seconds,
        **({"model_call": call} | changes),
    )


def examples() -> list[RequestRecord]:
    """One request with a skill, and ten minutes later six others, four of them at once."""
    now = datetime.now(UTC) - timedelta(minutes=5)
    unverified = replace(CALL, model="large", outcome="invalid_response", reported=REPORT)
    skill = StepRecord("datetime", 0.1, 0.02)
    failure: dict[str, Any] = {"outcome": "failed", "failure": "model_failed"}
    return [
        run("aaaa0000", now - timedelta(minutes=10), 0.15, skill=skill, model_call=None),
        *(run(f"bbbb000{n}", now + timedelta(milliseconds=5 * n), 4 + n / 10) for n in range(4)),
        run(
            "cccc0000",
            now + timedelta(seconds=6),
            2.5,
            model_call=replace(unverified, report_verified=False),
            **failure,
        ),
        RefusedRequest(ClientId("test"), now + timedelta(seconds=7), "conversation_busy"),
    ]


@dataclass
class ActivityPage:
    page: Page
    file: Path
    runtime: NexusRuntime

    def store(self, *records: RequestRecord) -> None:
        with self.file.open("a", encoding="utf-8") as file:
            for record in records:
                file.write(json.dumps(to_json(record, NAMES, datetime.now(UTC))) + "\n")

    @property
    def rows(self) -> Locator:
        return self.page.locator("#activity-rows tr")

    @property
    def bars(self) -> Locator:
        return self.page.locator("#timeline-lanes button")

    @property
    def detail(self) -> Locator:
        return self.page.get_by_role("dialog")

    @property
    def summary(self) -> Locator:
        return self.page.locator("#activity-summary > div")

    def row(self, name: str) -> Locator:
        return self.rows.filter(has_text=name)

    async def refresh(self) -> None:
        await self.page.get_by_role("button", name="Refresh").click()

    async def column(self, name: str) -> list[str]:
        headers = await self.page.locator("#activity-columns th").all_inner_texts()
        position = [header.strip() for header in headers].index(name) + 1
        return await self.rows.locator(f"td:nth-child({position})").all_inner_texts()


Opener = Callable[..., Any]


@pytest_asyncio.fixture(loop_scope="session")
async def open_activity(
    browser: Browser, tmp_path: Path, workspace: OwnedWorkspace
) -> AsyncGenerator[Opener]:
    """Return a function that serves records and opens the page, which must not raise errors."""
    closing: list[Any] = []
    errors: list[str] = []

    async def open_page(
        records: Sequence[RequestRecord] = (),
        *,
        enabled: bool = True,
        width: int = 1600,
        ollama: OllamaServer | None = None,
    ) -> ActivityPage:
        file = workspace.storage / "requests.jsonl"
        file.parent.mkdir(exist_ok=True)
        app = create_app(
            Settings(
                backend=BackendConfig(frontend_dir=FRONTEND),
                inference=ollama.settings() if ollama else InferenceConfig(),
                routing=RoutingConfig(llm=LlmRoutingConfig(enabled=ollama is not None)),
                observability=ObservabilityConfig(
                    jsonl=JsonlConfig(enabled=enabled),
                    inference_diagnostics=InferenceDiagnosticsConfig(enabled=ollama is not None),
                ),
            ),
            workspace=workspace,
        )
        server = serving(app)
        url = await server.__aenter__()
        closing.append(server)
        context = await browser.new_context(viewport={"width": width, "height": 1000})
        closing.append(context)
        page = await context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        activity = ActivityPage(page, file, app.state.runtime)
        activity.store(*records)
        await page.goto(f"{url}/#activity")
        return activity

    yield open_page
    for resource in reversed(closing):
        if hasattr(resource, "close"):
            await resource.close()
        else:
            await resource.__aexit__(None, None, None)
    assert not errors


async def test_page_is_reached_by_navigation(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    heading = activity.page.get_by_role("heading", name="Activity", exact=True)
    await expect(heading).to_be_visible()
    await activity.page.get_by_role("link", name="Overview").click()
    await expect(heading).to_be_hidden()
    link = activity.page.get_by_role("link", name="Activity")
    await link.click()
    await expect(heading).to_be_visible()
    await expect(link).to_have_attribute("aria-current", "page")
    await expect(activity.page).to_have_title(re.compile("^Activity"))


async def test_summary_shows_verified_values_and_their_basis(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    requests, completion, duration, tokens, cache = [activity.summary.nth(n) for n in range(5)]
    await expect(requests).to_contain_text("7")
    await expect(requests).to_contain_text("5 completed")
    await expect(requests).to_contain_text("1 failed")
    await expect(requests).to_contain_text("1 refused")
    await expect(completion).to_contain_text("71.4%")
    await expect(duration).to_contain_text("3.21 s")
    # The failed call reported 1,200 and 40 more, but in an invalid stream.
    await expect(tokens).to_contain_text("4,800 in")
    await expect(tokens).to_contain_text("160 out")
    await expect(tokens).to_contain_text("Each from 4 of 5 model calls")
    await expect(cache).to_contain_text("75%")


async def test_token_coverage_is_shown_for_each_count(open_activity: Opener) -> None:
    now = datetime.now(UTC) - timedelta(minutes=5)
    usages = [TokenUsage(100, None), TokenUsage(100, None), TokenUsage(None, 7)]
    activity = await open_activity(
        [
            run(f"aaaa000{n}", now, 3, model_call=replace(CALL, reported=replace(REPORT, usage=u)))
            for n, u in enumerate(usages)
        ]
    )
    # No call reported both.
    tokens = activity.summary.nth(3)
    await expect(tokens).to_contain_text("Input from 2, output from 1 of 3 model calls")


async def test_largest_duration_can_be_shown(open_activity: Opener) -> None:
    now = datetime.now(UTC) - timedelta(minutes=5)
    activity = await open_activity([run("aaaa0000", now, 2.0**53)])
    await expect(activity.bars).to_have_count(1)
    await activity.rows.click()
    await expect(activity.detail).to_contain_text("Measured by Nexus")


async def test_unknown_values_are_not_shown_as_zero(open_activity: Opener) -> None:
    activity = await open_activity(examples()[-1:])
    await expect(activity.rows).to_have_count(1)
    assert await activity.column("Duration") == ["—"]
    assert await activity.column("Tokens in") == ["—"]
    await expect(activity.summary.nth(2)).to_contain_text("—")
    await expect(activity.summary.nth(3)).to_contain_text("— in")


async def test_filters(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await expect(activity.rows).to_have_count(7)
    outcome = activity.page.get_by_label("Outcome", exact=True)
    model = activity.page.get_by_label("Model", exact=True)
    await outcome.select_option("Failed")
    await expect(activity.rows).to_have_count(1)
    await expect(activity.bars).to_have_count(1)
    # The rate of completion among failures would mean nothing.
    await expect(activity.summary.nth(1)).to_contain_text("71.4%")

    await model.select_option("small")
    none = activity.page.get_by_role("heading", name="No matching requests")
    await expect(none).to_be_visible()
    await expect(activity.page.get_by_role("table")).to_be_hidden()
    await outcome.select_option("All")
    await expect(activity.rows).to_have_count(4)
    await expect(activity.summary.nth(1)).to_contain_text("100%")
    await model.select_option("Without a model")
    await expect(activity.rows).to_have_count(2)

    await activity.page.get_by_text("1 hour", exact=True).click()
    await outcome.select_option("Cancelled")
    await expect(none).to_be_visible()
    await activity.page.get_by_role("button", name="Show all requests").click()
    await expect(activity.rows).to_have_count(7)


async def test_origin_filter(open_activity: Opener) -> None:
    now = datetime.now(UTC) - timedelta(minutes=5)
    activity = await open_activity(
        [
            run("aaaa0000", now, 2),
            run("bbbb0000", now, 2, origin="evaluation"),
            run("cccc0000", now, 2, origin="experiment"),
        ]
    )
    # An earlier version of Nexus did not say.
    lines = activity.file.read_text(encoding="utf-8").splitlines()
    early = json.loads(lines[0].replace("aaaa", "dddd"))
    del early["origin"]
    with activity.file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(early) + "\n")
    await activity.refresh()
    await expect(activity.rows).to_have_count(4)
    requests = activity.summary.first
    await expect(requests).to_contain_text("With 1 experiment and 1 evaluation request")

    origin = activity.page.get_by_label("Origin", exact=True)
    for choice, name in (
        ("Production", "aaaa"),
        ("Experiment", "cccc"),
        ("Evaluation", "bbbb"),
        ("Not recorded", "dddd"),
    ):
        await origin.select_option(choice)
        await expect(activity.rows).to_have_count(1)
        await expect(activity.row(name)).to_have_count(1)
    await expect(requests).not_to_contain_text("With")
    await activity.rows.click()
    await expect(activity.detail).to_contain_text("Not recorded")
    await origin.select_option("Experiment")
    await expect(requests).to_contain_text("Only 1 experiment")


async def test_client_filter(open_activity: Opener) -> None:
    now = datetime.now(UTC) - timedelta(minutes=5)
    voice = {"client_id": ClientId("donkey")}
    records = [run("aaaa0000", now, 1), run("bbbb0000", now, 1, **voice)]
    activity = await open_activity([*records, run("cccc0000", now, 1, **voice)])
    await expect(activity.rows).to_have_count(3)
    client = activity.page.get_by_label("Client", exact=True)
    await expect(client.locator("option")).to_have_text(["All", "donkey", "test"])
    await client.select_option("donkey")
    await expect(activity.rows).to_have_count(2)
    await expect(activity.bars).to_have_count(2)
    # As with the model, the summary describes the same requests.
    await expect(activity.summary.nth(0)).to_contain_text("2 completed")
    # The choice stays with every refresh, also for the copies, which take the listed ones.
    await activity.refresh()
    await expect(client).to_have_value("donkey")
    await activity.page.get_by_label("Outcome", exact=True).select_option("Failed")
    await activity.page.get_by_role("button", name="Show all requests").click()
    await expect(activity.rows).to_have_count(3)
    await expect(client).to_have_value("")


async def test_custom_range_of_time(open_activity: Opener) -> None:
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    ages = (1, 48, 72)
    activity = await open_activity(
        [run(f"{age:02}", now - timedelta(hours=age), 1) for age in ages]
    )
    page = activity.page
    await expect(activity.rows).to_have_count(1)
    start, end = page.locator("#activity-from"), page.locator("#activity-to")
    await expect(start).to_be_hidden()
    await page.get_by_text("Custom", exact=True).click()
    await expect(activity.rows).to_have_count(3)  # Without limits yet.

    def local(hours: int) -> str:
        return (now - timedelta(hours=hours)).astimezone().strftime("%Y-%m-%dT%H:%M")

    await start.fill(local(50))
    await expect(activity.rows).to_have_count(2)
    await end.fill(local(47))
    await expect(activity.rows).to_have_count(1)
    await expect(activity.rows).to_contain_text("48000000")
    await expect(activity.summary.first).to_contain_text("1")
    await expect(page.locator("#activity-coverage")).to_contain_text("Selected: from ")
    await page.get_by_text("7 days", exact=True).click()
    await expect(start).to_be_hidden()
    await expect(activity.rows).to_have_count(3)


async def test_client_range_and_run_work_together(open_activity: Opener) -> None:
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    voice = {"client_id": ClientId("donkey")}
    activity = await open_activity(
        [
            run("aaaa0000", now - timedelta(hours=1), 1),
            run("bbbb0000", now - timedelta(hours=1), 1, **voice),
            run("cccc0000", now - timedelta(hours=48), 1, **voice),
        ]
    )
    page = activity.page
    client = page.get_by_label("Client", exact=True)
    await client.select_option("donkey")
    await page.get_by_text("Custom", exact=True).click()
    await expect(activity.rows).to_have_count(2)
    start = (now - timedelta(hours=2)).astimezone().strftime("%Y-%m-%dT%H:%M")
    await page.locator("#activity-from").fill(start)
    await expect(activity.rows).to_have_count(1)
    await expect(activity.rows).to_contain_text("bbbb0000")
    # A run is found whatever the filters, which do not apply meanwhile and come back.
    await page.locator("#activity-run").fill("aaaa")
    await expect(activity.rows).to_contain_text("aaaa0000")
    await expect(client).to_be_disabled()
    await page.locator("#activity-run").fill("")
    await expect(activity.rows).to_contain_text("bbbb0000")
    await expect(client).to_be_enabled()
    await expect(client).to_have_value("donkey")


@pytest.mark.parametrize("width", [1600, 1100, 390, 320])
async def test_all_filters_fit(open_activity: Opener, width: int) -> None:
    activity = await open_activity(examples(), width=width)
    await activity.page.get_by_text("Custom", exact=True).click()
    await expect(activity.page.locator("#activity-to")).to_be_visible()
    assert await activity.page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    outside = await activity.page.locator(".toolbar").evaluate(
        "e => [...e.querySelectorAll('input:not([type=radio]), select')].filter(x => "
        "x.getBoundingClientRect().right > e.getBoundingClientRect().right + 1).map(x => x.id)"
    )
    assert outside == []


async def test_sorting_keeps_unknown_values_last(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await expect(activity.rows).to_have_count(7)
    header = activity.page.get_by_role("columnheader", name="Duration")
    await header.get_by_role("button").click()
    await expect(header).to_have_attribute("aria-sort", "descending")
    longest = ["4.30 s", "4.20 s", "4.10 s", "4.00 s", "2.50 s", "150 ms", "—"]
    assert await activity.column("Duration") == longest
    await header.get_by_role("button").click()
    await expect(header).to_have_attribute("aria-sort", "ascending")
    assert await activity.column("Duration") == [*reversed(longest[:-1]), "—"]


async def test_details_keep_the_sources_apart(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await activity.row("bbbb0002").click()
    await expect(activity.detail).to_contain_text("bbbb0002".ljust(32, "0"))
    # The list stays in use beside it.
    await expect(activity.rows.first).to_be_visible()
    nexus = activity.detail.locator("section", has_text="Measured by Nexus")
    provider = activity.detail.locator("section", has_text="Reported by the provider")
    history = activity.detail.locator("section", has_text="Conversation history")
    await expect(nexus).to_contain_text("Routing")
    await expect(nexus).to_contain_text(re.compile(r"Model call\s*4\.10 s"))
    await expect(nexus).to_contain_text(
        re.compile(r"First answer text, since the request began\s*600 ms")
    )
    await expect(nexus).not_to_contain_text("Skill")
    await expect(provider).to_contain_text(re.compile("^Reported by the provider\\s*Verified"))
    await expect(provider).to_contain_text(re.compile(r"Model loading\s*250 ms"))
    await expect(provider).to_contain_text(re.compile(r"Generation speed\s*25\.0 tokens/s"))
    await expect(provider).to_contain_text(re.compile(r"Cached input\s*900 \(75%\)"))
    await expect(history).to_contain_text("Turns sent")


async def test_unverified_usage_is_marked(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await activity.row("cccc0000").click()
    await expect(activity.detail).to_contain_text("The model gave no usable answer")
    await expect(activity.detail).to_contain_text("Not verified")
    await expect(activity.detail).to_contain_text(re.compile(r"Input tokens\s*1,200"))
    # Not calculated from unverified values.
    await expect(activity.detail).to_contain_text(re.compile(r"Generation speed\s*—"))


async def test_details_of_a_skill_and_of_a_refused_request(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await activity.row("aaaa0000").click()
    await expect(activity.detail).to_contain_text(re.compile(r"Skill datetime\s*20 ms"))
    await expect(activity.detail).to_contain_text("No model was called")
    await activity.row("Refused").click()
    await expect(activity.detail).to_contain_text("The conversation was busy")
    await expect(activity.detail).to_contain_text("nothing was measured")


def routed(route: Any, *attempts: RouteAttempt, **changes: Any) -> RequestRecord:
    start = datetime.now(UTC) - timedelta(minutes=1)
    return run("dddd0000", start, 2, route_outcome=route, route_attempts=attempts, **changes)


async def routing_of(activity: ActivityPage) -> Locator:
    await activity.row("dddd0000").click()
    heading = activity.page.get_by_role("heading", name="Routing", exact=True)
    return activity.detail.locator("section").filter(has=heading)


async def test_details_of_one_router(open_activity: Opener) -> None:
    attempt = RouteAttempt("phrases", "selected", 0.0004, "stopped_selected")
    skill = StepRecord("datetime", 0.1, 0.02)
    activity = await open_activity([routed("selected", attempt, skill=skill, model_call=None)])
    routing = await routing_of(activity)
    await expect(routing).to_contain_text(re.compile(r"Outcome\s*Skill selected"))
    await expect(routing).to_contain_text(re.compile(r"Skill\s*datetime"))
    await expect(routing.get_by_role("listitem")).to_have_count(1)
    await expect(routing.get_by_role("listitem")).to_contain_text(
        re.compile(r"1\. phrases\s*< 1 ms\s*Skill selected\s*Stopped: a skill was selected")
    )


async def test_details_of_several_routers_in_their_order(open_activity: Opener) -> None:
    attempts = (
        RouteAttempt("phrases", "no_match", 0.001, "continued_no_match"),
        RouteAttempt("small", "failed", 0.25, "continued_by_policy"),
        RouteAttempt("large", "uncertain", 1.5, "chain_ended"),
    )
    routing = await routing_of(await open_activity([routed("uncertain", *attempts)], width=390))
    await expect(routing).to_contain_text(re.compile(r"Outcome\s*Uncertain"))
    await expect(routing.get_by_text("Skill", exact=True)).to_have_count(0)
    await expect(routing.get_by_role("listitem")).to_contain_text(
        [
            re.compile(r"1\. phrases\s*1 ms\s*No match\s*Continued: no opinion"),
            re.compile(r"2\. small\s*250 ms\s*Failed\s*Continued: this outcome is passed on"),
            re.compile(r"3\. large\s*1\.50 s\s*Uncertain\s*Ended: no further router"),
        ]
    )
    assert await routing.evaluate("element => element.scrollWidth <= element.clientWidth")


@pytest.mark.parametrize(
    ("outcome", "then", "expected"),
    [
        ("failed", "stopped_by_policy", r"Failed\s*Stopped: this outcome is not passed on"),
        ("ambiguous", "stopped_by_policy", r"Ambiguous\s*Stopped: this outcome is not passed"),
        ("unsupported", "stopped_unsupported", r"Not supported\s*Stopped: no skill can do this"),
    ],
)
async def test_details_of_routing_without_a_skill(
    open_activity: Opener, outcome: Any, then: Any, expected: str
) -> None:
    failure: dict[str, Any] = {"outcome": "failed", "failure": "internal_error"}
    changes = failure if outcome == "failed" else {}
    attempt = RouteAttempt("small", outcome, 0.2, then)
    routing = await routing_of(
        await open_activity([routed(outcome, attempt, model_call=None, **changes)])
    )
    await expect(routing.get_by_role("listitem")).to_contain_text(re.compile(expected))


async def test_model_call_of_a_router_is_shown_apart(open_activity: Opener) -> None:
    usage = InferenceFinished("stop", TokenUsage(600, 14, 580))
    asked = replace(CALL, seconds=0.4, model="large", reported=usage)
    attempts = (
        RouteAttempt("phrases", "no_match", 0.001, "continued_no_match"),
        RouteAttempt("small", "selected", 0.4, "stopped_selected", asked),
    )
    skill = StepRecord("datetime", 0.5, 0.02)
    activity = await open_activity([routed("selected", *attempts, skill=skill, model_call=None)])
    phrases, model = await (await routing_of(activity)).get_by_role("listitem").all()
    await expect(phrases).not_to_contain_text("Asked")
    await expect(model).to_contain_text("Asked large · 600 input and 14 output tokens")
    # Stored before calls had names.
    await model.get_by_text("Model call", exact=True).click()
    await expect(model).not_to_contain_text("Purpose")
    await expect(activity.detail).to_contain_text("No model was called for the answer.")


async def test_model_call_of_a_skill_is_shown_within_it(open_activity: Opener) -> None:
    attempt = RouteAttempt("small", "selected", 0.4, "stopped_selected")
    skill = StepRecord("datetime", 0.4, 2.05)
    call = replace(CALL, offset_seconds=0.41)
    activity = await open_activity([routed("selected", attempt, skill=skill, model_call=call)])
    await routing_of(activity)
    await expect(activity.detail).to_contain_text("Model call, within the skill")
    await expect(activity.detail).to_contain_text("Input tokens")
    await expect(activity.detail).not_to_contain_text("First answer text")


async def test_failed_model_call_of_a_router(open_activity: Opener) -> None:
    asked = replace(CALL, outcome="timeout", reported=None, report_verified=False)
    attempt = RouteAttempt("small", "failed", 10.0, "stopped_by_policy", asked)
    failure: dict[str, Any] = {"outcome": "failed", "failure": "routing_failed"}
    record = routed("failed", attempt, model_call=None)
    activity = await open_activity([replace(record, **failure)])
    routing = await routing_of(activity)
    await expect(routing).to_contain_text("Asked small · tokens not known · timeout")
    await expect(activity.detail).to_contain_text("Routing failed")


async def test_router_call_can_be_opened(open_activity: Opener) -> None:
    asked = replace(
        CALL,
        seconds=0.7,
        reported=REPORT,
        call_id="c" * 32,
        purpose="routing",
        prompt=PromptIdentity("routing", "0123456789ab"),
        answer_schema="ba9876543210",
    )
    attempt = RouteAttempt(
        "small",
        "uncertain",
        0.7,
        "chain_ended",
        asked,
        (OfferedSkill("datetime", ("query",)),),
        "missing_argument",
    )
    answer = replace(asked, purpose="conversation", answer_schema=None)
    activity = await open_activity([routed("uncertain", attempt, model_call=answer)], width=390)
    routing = await routing_of(activity)
    await expect(routing).to_contain_text("left out a detail that the skill needs")
    details = routing.locator("details")
    await expect(details.get_by_text("Skills offered")).to_be_hidden()
    await details.locator("summary").click()
    for text in (
        r"Skills offered\s*datetime \(query\)",
        r"Purpose\s*Routing",
        r"Prompt\s*routing · 0123456789ab",
        r"Answer format\s*JSON schema · ba9876543210",
        r"Duration, measured by Nexus\s*700 ms",
        r"Model loading\s*250 ms",
        r"Prompt processing\s*100 ms",
        r"Generation\s*1\.60 s",
        r"Cached input\s*900",
    ):
        await expect(details).to_contain_text(re.compile(text))
    assert await routing.evaluate("element => element.scrollWidth <= element.clientWidth")
    # The call of the answer.
    await expect(activity.detail).to_contain_text(re.compile(r"Answer format\s*Free text"))


def with_tools(**changes: Any) -> RequestRecord:
    return replace(TOOL_RUN, started_at=datetime.now(UTC) - timedelta(minutes=5), **changes)


def calls_of(activity: ActivityPage) -> Locator:
    return activity.detail.get_by_role("region", name="Calls for the answer")


@pytest.mark.parametrize("width", [1600, 390])
async def test_every_call_of_a_run_is_shown_in_its_order(open_activity: Opener, width: int) -> None:
    activity = await open_activity([with_tools()], width=width)
    await activity.rows.click()
    await expect(activity.detail).to_contain_text("2 model calls, 1 tool call")
    calls = calls_of(activity)
    await expect(calls).to_contain_text(
        re.compile(r"Input tokens\s*1,872, from 2 of 2 model calls")
    )
    await expect(calls).to_contain_text(re.compile(r"Output tokens\s*63, from 2 of 2 model calls"))
    asking, search, answering = [calls.locator("ol > li").nth(n) for n in range(3)]
    await expect(calls.locator("ol > li")).to_have_count(3)
    await expect(asking).to_contain_text(re.compile(r"Model call 1\s*1\.00 s"))
    await expect(asking).to_contain_text("small · 700 input and 40 output tokens")
    await expect(asking).to_contain_text("Asked for web__search")
    for text in (
        r"Tool call 1 · web__search\s*900 ms\s*Completed",
        r"Asked for by\s*Model call 1",
        r"Result sent to\s*Model call 2",
        r"Began, since the request began\s*After 1\.50 s",
        r"Length of the result\s*Complete",
        r"Arguments and result\s*Not stored, on purpose",
    ):
        await expect(search).to_contain_text(re.compile(text))
    await expect(answering).to_contain_text("1,172 input and 23 output tokens")

    await asking.locator("summary").click()
    await expect(asking).to_contain_text(
        re.compile(r"First text of the call, since it began\s*No text arrived")
    )
    await expect(asking.get_by_role("button", name="Inspect")).to_be_visible()
    await answering.locator("summary").click()
    await expect(answering).to_contain_text(
        re.compile(r"First text of the call, since it began\s*600 ms")
    )
    await expect(answering).to_contain_text("Content not stored, on purpose")
    await expect(answering.get_by_role("button", name="Inspect")).to_have_count(0)

    # The same calls beside routing, each at its time.
    nexus = activity.detail.locator("section", has_text="Measured by Nexus").first
    rows = nexus.locator(".stages > li > span:first-child")
    await expect(rows).to_have_text(
        ["Routing", "Model call 1", "Tool call 1 · web__search", "Model call 2"]
    )
    await expect(nexus).to_contain_text(
        re.compile(r"First answer text, since the request began\s*3\.00 s")
    )
    assert await calls.evaluate("element => element.scrollWidth <= element.clientWidth")


@pytest.mark.parametrize(
    ("changes", "texts"),
    [
        (
            {"outcome": "not_executed", "reason": "limit_reached", "seconds": None},
            (r"Not started\s*Not executed", r"Reason\s*No further call was allowed"),
        ),
        (
            {"outcome": "not_executed", "reason": "unknown_tool", "seconds": None, "name": None},
            (r"Tool call 1\s*Not started", r"named a tool that does not exist"),
        ),
        (
            {"outcome": "failed", "reason": "timeout"},
            (r"900 ms\s*Failed, without a usable answer", r"Reason\s*It took too long"),
        ),
        (
            {"outcome": "reported_error", "truncated": True},
            (r"answered with an error", r"Cut: the model got only its beginning"),
        ),
        (
            {"outcome": "unknown", "reason": "cancelled", "result_sent_to": None},
            (r"Not known whether it was executed", r"Result sent to\s*No model call"),
        ),
        # A time that is missing although it was executed.
        (
            {"seconds": None, "offset_seconds": None},
            (r"web__search\s*—\s*Completed", r"the request began\s*Not recorded"),
        ),
        (
            {"requested_by": "9" * 32, "result_sent_to": "8" * 32},
            (r"Asked for by\s*Not known", r"Result sent to\s*Not known"),
        ),
    ],
    ids=["refused", "invented", "failed", "error", "cancelled", "no times", "no relation"],
)
async def test_what_became_of_a_tool_is_shown(
    open_activity: Opener, changes: dict[str, Any], texts: tuple[str, ...]
) -> None:
    if changes.get("outcome") == "not_executed":
        changes = changes | {"offset_seconds": None}
    activity = await open_activity([with_tools(tool_calls=(replace(SEARCH, **changes),))])
    await activity.rows.click()
    item = calls_of(activity).locator("ol > li", has_text="Tool call 1")
    for text in texts:
        await expect(item).to_contain_text(re.compile(text))


async def test_flowchart_leads_to_the_details_of_the_last_call(open_activity: Opener) -> None:
    activity = await open_activity([with_tools()])
    await activity.rows.click()
    await activity.detail.get_by_role("tab", name="Execution").click()
    await activity.detail.locator(".flow").get_by_role("button").last.click()
    summary = calls_of(activity).locator("summary", has_text="Details of model call 2")
    await expect(summary).to_be_focused()
    await expect(calls_of(activity).locator("details[open]")).to_have_count(1)


async def test_tools_that_never_began_keep_their_place(open_activity: Opener) -> None:
    def refused(call_id: str, asked_by: str) -> ToolCallRecord:
        return ToolCallRecord(
            call_id * 32, asked_by * 32, "web__search", "not_executed", "repeated"
        )

    last = replace(ANSWERING_CALL, call_id="8" * 32, offset_seconds=3.4, seconds=0.1)
    record = with_tools(
        earlier_model_calls=(ASKING_CALL, ANSWERING_CALL),
        tool_calls=(SEARCH, refused("6", "2"), refused("7", "4")),
        model_call=last,
    )
    activity = await open_activity([record])
    await activity.rows.click()
    await expect(calls_of(activity).locator("ol > li > span:first-child")).to_have_text(
        [
            "Model call 1",
            "Tool call 1 · web__search",
            "Tool call 2 · web__search",
            "Model call 2",
            "Tool call 3 · web__search",
            "Model call 3",
        ]
    )


async def test_no_further_calls_and_calls_that_were_not_recorded(open_activity: Opener) -> None:
    now = datetime.now(UTC) - timedelta(minutes=5)
    activity = await open_activity([run("aaaa", now, 2)])
    await activity.rows.click()
    await expect(activity.detail).to_contain_text("1 model call, no tool calls")
    await expect(calls_of(activity)).to_have_count(0)
    await expect(activity.detail).to_contain_text("from before calls had identifiers")
    stored: Any = to_json(run("bbbb", now, 2), NAMES, datetime.now(UTC))
    del stored["earlier_model_calls"], stored["tool_calls"]
    activity.file.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    await activity.refresh()
    await activity.row("bbbb").click()
    await expect(activity.detail).to_contain_text("Others, and tools, were not recorded then")


async def test_reasons_for_missing_content_are_kept_apart(open_activity: Opener) -> None:
    body = {
        "messages": [{"role": "user", "content": "private question"}],
        "tools": [{"type": "function", "function": {"name": "web__search"}}],
    }
    async with ollama_serving(OllamaServer(DECISION)) as ollama:
        activity = await open_activity(ollama=ollama)
        store = activity.runtime.diagnostics
        inspector = store.begin_run()
        assert inspector is not None
        record = with_tools()
        inspector.add_call(
            InspectedCall(TOOL_RUN.run_id, NOW, ASKING_CALL, json.dumps(body).encode(), "")
        )
        await store.settle()
        activity.store(record)
        await activity.refresh()
        await activity.rows.click()
        first = calls_of(activity).locator("ol > li").first
        await first.locator("summary").first.click()
        inspect = first.get_by_role("button", name="Inspect")
        content = first.locator(".inspection-content")
        await inspect.click()
        await expect(content).to_contain_text("private question")
        await content.get_by_text("Show the tools").click()
        await expect(content.get_by_role("region", name="Show the tools")).to_contain_text(
            "web__search"
        )
        await expect(content).to_contain_text("It asked for tools. With which arguments is not")

        # Other content of the request is there, and that of its router is not.
        routing = activity.detail.get_by_role("region", name="Routing").locator("details")
        await routing.locator("summary").first.click()
        await routing.get_by_role("button", name="Inspect").click()
        await expect(routing).to_contain_text("Other calls of this request are stored")

        async def ask_again(text: str) -> None:
            await first.get_by_role("button", name="Hide content").click()
            await inspect.click()
            await expect(content).to_contain_text(text)

        await store.clear()
        await ask_again("is on now. It was off at the time, or the content was deleted or lost")
        store.configure(DiagnosticsPolicy())
        await ask_again("in Settings is off. Whether it was on at the time is not recorded")
        old: Any = to_json(record, NAMES, datetime.now(UTC) - timedelta(hours=25))
        activity.file.write_text(json.dumps(old) + "\n", encoding="utf-8")
        await activity.page.reload()
        await activity.rows.click()
        await first.locator("summary").first.click()
        await inspect.click()
        await expect(content).to_contain_text("older than 24 h, and content is deleted after that")


QUESTION = "Che ora  è <b>adesso</b>?"
DECISION = ' {"intent":"datetime","language":"it",\n"arguments":{"query":"time"}}'


async def ask(activity: ActivityPage, text: str) -> None:
    """Send a message to the running Nexus, and wait until its request is listed."""
    count = await activity.rows.count()
    client = activity.page.request
    base = activity.page.url.split("#")[0]
    created = await client.post(f"{base}api/conversations")
    path = f"{base}api/conversations/{(await created.json())['id']}/messages"
    await client.post(path, data={"text": text})
    await activity.runtime.diagnostics.settle()
    for _ in range(20):
        await activity.refresh()
        if await activity.rows.count() > count:
            return
        await activity.page.wait_for_timeout(100)
    raise AssertionError("the request is not listed")


async def test_a_removed_secret_is_never_shown_as_the_original(open_activity: Opener) -> None:
    key = "sk-0123456789abcdef0123"
    async with ollama_serving(OllamaServer(DECISION)) as ollama:
        activity = await open_activity(ollama=ollama)
        await ask(activity, f"Che ora è? {key}")
        # What the model gets is not changed.
        assert ollama.requests[0]["messages"][-1]["content"] == f"Che ora è? {key}"
        await activity.rows.click()
        details = activity.detail.locator(".call-details")
        await details.locator("summary").first.click()
        await details.get_by_role("button", name="Inspect").click()
        await expect(details).to_contain_text("Secrets removed: 1. So this is not exactly")
        await expect(details).to_contain_text("Show it as stored, with secrets removed")
        await expect(details).not_to_contain_text("exactly as submitted")
        assert key not in await activity.page.content()


@pytest.mark.parametrize("width", [1600, 390])
async def test_routing_call_is_inspected_exactly(open_activity: Opener, width: int) -> None:
    async with ollama_serving(OllamaServer(DECISION)) as ollama:
        activity = await open_activity(ollama=ollama, width=width)
        await ask(activity, QUESTION)
        await activity.rows.click()
        details = activity.detail.locator(".call-details")
        await details.locator("summary").first.click()
        inspect = details.get_by_role("button", name="Inspect")
        await expect(details).not_to_contain_text("che ora", ignore_case=True)
        await inspect.click()

        [sent], [body] = ollama.requests, ollama.bodies
        system, user = sent["messages"]

        async def text_of(name: str) -> str | None:
            return await details.get_by_role("region", name=name, exact=True).text_content()

        await expect(details.get_by_role("region", name="System prompt")).to_be_visible()
        assert await text_of("System prompt") == system["content"]
        assert await text_of("User message") == user["content"] == QUESTION
        assert await text_of("Raw response") == DECISION
        await details.get_by_text("Show the schema").click()
        assert json.loads(await text_of("Show the schema") or "") == sent["format"]
        await details.get_by_text("Show it exactly as submitted").click()
        assert (await text_of("Show it exactly as submitted") or "").encode() == body

        skills = details.locator(".declared")
        await expect(skills).to_contain_text(re.compile(r"datetime .*query required · "))
        await expect(skills).to_contain_text("A whole number from -1000 to 1000.")
        await expect(skills).to_contain_text("time ")  # A choice.
        parameters = details.locator("section").filter(has_text="Inference parameters")
        for name, value in sent["options"].items():
            expected = re.compile(rf"options\.{name}\s*{re.escape(json.dumps(value))}")
            await expect(parameters.first).to_contain_text(expected)
        await expect(parameters.first).to_contain_text(re.compile(r"stream\s*true"))
        for text in (
            r"Validated decision\s*Outcome\s*Skill selected",
            r"Skill\s*datetime",
            r"Argument query\s*time",
            r"Language\s*Italian",
            "not native tool calling",
        ):
            await expect(details).to_contain_text(re.compile(text))
        assert await activity.detail.evaluate("e => e.scrollWidth <= e.clientWidth")


SPOKEN: dict[str, Any] = {
    "request_language": "en",
    "request_language_source": "speech_recognition",
    "language_policy": "fixed",
    "language_policy_source": "settings",
    "response_language": "it",
    "response_language_source": "policy",
}
FIXED = "whatever the language of the request is"


@pytest.mark.parametrize(
    ("changes", "expected", "reason"),
    [
        (
            {},
            [
                r"Request language\s*English, from speech recognition",
                r"Language policy\s*Fixed",
                r"Policy source\s*Setting of the skill datetime",
                r"Response language\s*Italian",
            ],
            "The request was in English and the answer in Italian, because the setting of the "
            "skill datetime fixes it, " + FIXED,
        ),
        ({"language_policy": "random"}, [r"Random: one of several"], "at random"),
        (
            {"language_policy": "automatic", "response_language_source": "router"},
            ["Automatic: like the request"],
            "the router understood the request as Italian",
        ),
        ({"response_language_source": "skill"}, [], "the skill datetime chose it itself"),
        ({"response_language": "en"}, [r"Response language\s*English"], None),
        (
            {"response_language": "en", "response_language_source": "skill"},
            [r"Response language\s*English"],
            "both in English. The skill datetime chose the language of the answer itself",
        ),
        (
            {
                "request_language": None,
                "request_language_source": None,
                "routed_language": "it",
                "language_policy_source": "default",
            },
            [r"Italian, from the router", "Default, without a setting"],
            None,
        ),
    ],
)
async def test_language_of_an_answer_is_explained(
    open_activity: Opener, changes: dict[str, Any], expected: list[str], reason: str | None
) -> None:
    now = datetime.now(UTC) - timedelta(minutes=1)
    skill = StepRecord("datetime", 0.1, 0.02)
    record = run("dddd0000", now, 1, skill=skill, model_call=None, **(SPOKEN | changes))
    activity = await open_activity([record])
    await activity.rows.click()
    heading = activity.page.get_by_role("heading", name="Language", exact=True)
    section = activity.detail.locator("section").filter(has=heading)
    for text in expected:
        await expect(section).to_contain_text(re.compile(text))
    if reason:
        await expect(section.locator(".language-reason")).to_contain_text(reason)
    else:
        await expect(section.locator(".language-reason")).to_have_count(0)


async def test_language_that_was_not_recorded(open_activity: Opener) -> None:
    now = datetime.now(UTC) - timedelta(minutes=1)
    skill = StepRecord("datetime", 0.1, 0.02)
    activity = await open_activity()
    old = to_json(run("aaaa0000", now, 1, skill=skill, model_call=None), NAMES, now)
    del old["language"]
    activity.file.write_text(json.dumps(old) + "\n", encoding="utf-8")
    activity.store(run("bbbb0000", now, 1, request_language="en", request_language_source="client"))
    await activity.refresh()
    await activity.row("aaaa0000").click()
    await expect(activity.detail).to_contain_text("before Nexus kept how the language was decided")
    await activity.row("bbbb0000").click()
    await expect(activity.detail).to_contain_text(re.compile(r"English, from the client"))
    await expect(activity.detail).to_contain_text("only skills have one")


async def test_known_language_explains_the_decision(open_activity: Opener) -> None:
    async with ollama_serving(OllamaServer(DECISION)) as ollama:
        activity = await open_activity(ollama=ollama)
        runtime = activity.runtime
        request = RunRequest(
            runtime.conversations.create(),
            ClientId("donkey"),
            QUESTION,
            language="en",
            language_source="speech_recognition",
        )
        async with runtime.text_engine.open_run(request) as events:
            assert [event async for event in events]
        await runtime.diagnostics.settle()
        await expect(activity.rows).to_have_count(1, timeout=8000)
        await activity.rows.click()
        await activity.detail.locator(".call-details summary").first.click()
        await activity.detail.get_by_role("button", name="Inspect").click()
        await expect(activity.detail).to_contain_text(
            "Already known: English, from speech recognition, which takes precedence over the model"
        )


async def test_inspected_content_is_forgotten(open_activity: Opener) -> None:
    async with ollama_serving(OllamaServer(DECISION)) as ollama:
        activity = await open_activity(ollama=ollama)
        await ask(activity, QUESTION)
        content = activity.page.locator(".inspection-content")

        async def inspect() -> None:
            await activity.detail.locator(".call-details summary").first.click()
            await activity.detail.get_by_role("button", name="Inspect").click()
            await expect(content).to_contain_text(QUESTION)

        await activity.rows.click()
        await inspect()
        await activity.detail.get_by_role("button", name="Hide content").click()
        await expect(content).to_be_empty()
        await activity.detail.get_by_role("button", name="Inspect").click()
        await expect(content).to_contain_text(QUESTION)
        await activity.page.get_by_role("link", name="Overview").click()
        await expect(content).to_be_empty()
        await activity.page.get_by_role("link", name="Activity").click()
        await activity.detail.get_by_role("button", name="Inspect").click()
        await expect(content).to_contain_text(QUESTION)
        await activity.detail.get_by_role("button", name="Close details").click()
        await expect(content).to_be_empty()

        # Deleted meanwhile.
        await activity.runtime.diagnostics.clear()
        await activity.rows.click()
        await activity.detail.locator(".call-details summary").first.click()
        await activity.detail.get_by_role("button", name="Inspect").click()
        await expect(content).to_contain_text("Nothing is stored about the content of this call")


async def test_calls_of_one_request_are_inspected_apart(open_activity: Opener) -> None:
    answer = '{"intent":"general_question","language":null,"arguments":{}}'
    async with ollama_serving(OllamaServer(answer)) as ollama:
        activity = await open_activity(ollama=ollama)
        await activity.page.evaluate("""() => {
            navigator.clipboard.writeText = async (text) => { window.copied = text; };
        }""")
        await ask(activity, QUESTION)
        await activity.rows.click()
        buttons = activity.detail.get_by_role("button", name="Inspect")
        await buttons.last.click()  # The call for the answer.
        content = activity.detail.locator(".inspection-content").last
        await expect(content.get_by_role("region", name="System prompt")).to_have_text(
            ollama.requests[1]["messages"][0]["content"]
        )
        await expect(content).not_to_contain_text("Validated decision")
        await expect(content).not_to_contain_text("tool calling")

        await content.get_by_role("button", name="Copy as JSON").click()
        await expect(content).to_contain_text("Copied as JSON")
        copied = json.loads(await activity.page.evaluate("copied"))
        assert copied["contains_conversation_text"] is True
        calls = copied["inspected"]["calls"]
        assert [call["submitted"].encode() for call in calls] == ollama.bodies
        assert copied["request"]["run_id"] == copied["inspected"]["run_id"]


async def simulate_clipboard(page: Page) -> None:
    """Replace the clipboard: each browser has other permissions, and it is shared."""
    await page.evaluate(
        """() => {
          window.copy = "";
          navigator.clipboard.writeText = async (text) => { window.copy = text; };
          window.ClipboardItem = class { constructor(items) { this.items = items; } };
          navigator.clipboard.write = async ([{ items }]) => {
            window.copy = await (await items["text/plain"]).text();
          };
        }"""
    )


JSONL_NAME = "Copy the listed requests as JSONL, without what was said"
CSV_NAME = "Copy the listed requests as CSV, without what was said"
CONTENT_NAME = "Copy the listed requests as JSONL with stored model calls, with what was said"


async def copied(activity: ActivityPage, name: str, feedback: str) -> str:
    await activity.page.get_by_role("button", name=name, exact=True).click()
    status = activity.page.locator("#activity-requests .voice-export [role=status]")
    await expect(status).to_have_text(feedback)
    return await activity.page.evaluate("window.copy")


async def test_listed_requests_are_copied_without_what_was_said(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await simulate_clipboard(activity.page)
    asked: list[str] = []
    activity.page.on("request", lambda request: asked.append(request.url))
    shown = await activity.rows.count()
    lines = await copied(activity, JSONL_NAME, f"Copied {shown} requests as JSONL")
    found = [json.loads(line) for line in lines.splitlines()]
    assert len(found) == shown
    assert not any(line["contains_conversation_text"] for line in found)
    answer = await activity.page.evaluate("async () => (await fetch('/api/activity')).json()")
    assert [line["request"] for line in found] == [each["record"] for each in answer["requests"]]

    # As filtered, and also the ones that never ran.
    await activity.page.locator("#activity-outcome").select_option("refused")
    await expect(activity.rows).to_have_count(1)
    [line] = (await copied(activity, JSONL_NAME, "Copied 1 request as JSONL")).splitlines()
    assert json.loads(line)["request"]["kind"] == "refused_request"
    table = await copied(activity, CSV_NAME, "Copied 1 request as CSV")
    [row] = csv.DictReader(io.StringIO(table))
    assert (row["kind"], row["contains_conversation_text"]) == ("refused_request", "false")
    assert not [url for url in asked if "/api/inference" in url]


async def test_routing_and_language_are_columns_of_the_table(open_activity: Opener) -> None:
    offered = (OfferedSkill("datetime", ("query",)),)
    call = replace(CALL, reported=REPORT)
    attempts = (
        RouteAttempt("phrases", "no_match", 0.01, "continued_no_match"),
        RouteAttempt("local", "selected", 0.4, "stopped_selected", call, offered),
    )
    record = routed("selected", *attempts, **SPOKEN)
    activity = await open_activity([record])
    await simulate_clipboard(activity.page)
    table = await copied(activity, CSV_NAME, "Copied 1 request as CSV")
    [row] = csv.DictReader(io.StringIO(table))
    assert row["router_phrases_outcome"] == "no_match"
    assert (row["router_local_outcome"], row["router_local_offered"]) == ("selected", "datetime")
    assert row["router_local_call_input_tokens"] == "1200"
    assert (row["language_request"], row["language_response"]) == ("en", "it")
    assert row["language_response_source"] == "policy"
    assert "[object" not in table


CREDITS = ("sum", "credited_call_count", "call_count")
AGGREGATES = (
    "model_call_count",
    "input_tokens",
    "input_tokens_call_count",
    "output_tokens",
    "output_tokens_call_count",
)


async def test_numbers_about_all_calls_tell_zero_from_unknown(open_activity: Opener) -> None:
    now = datetime.now(UTC) - timedelta(minutes=5)
    silent = replace(ASKING_CALL, reported=None, report_verified=False)
    records = [
        replace(TOOL_RUN, run_id=RunId("a" * 32), started_at=now, earlier_model_calls=(silent,)),
        run("bbbb", now + timedelta(seconds=1), 1, model_call=None),
        RefusedRequest(ClientId("test"), now + timedelta(seconds=2), "conversation_busy"),
    ]
    activity = await open_activity(records)
    old: Any = to_json(run("cccc", now + timedelta(seconds=3), 1), NAMES, datetime.now(UTC))
    del old["earlier_model_calls"], old["tool_calls"]
    with activity.file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(old) + "\n")
    await activity.refresh()
    await expect(activity.rows).to_have_count(4)
    # Newest first. One call did not report, so there were at least these.
    assert await activity.column("Tokens in") == ["1,200", "—", "—", "≥ 1,172"]

    await simulate_clipboard(activity.page)
    table = await copied(activity, CSV_NAME, "Copied 4 requests as CSV")
    rows = list(csv.DictReader(io.StringIO(table)))
    names = [f"conversation_{name}" for name in AGGREGATES] + ["tool_call_count"]
    assert [[row[name] for name in names] for row in rows] == [
        # Not recorded, never a run, never any, and one of two known.
        [""] * 6,
        [""] * 6,
        ["0", "", "0", "", "0", "0"],
        ["2", "1172", "1", "23", "1", "1"],
    ]


async def test_tool_preparation_is_in_the_copies(open_activity: Opener) -> None:
    now = datetime.now(UTC) - timedelta(minutes=5)
    found = ToolPreparationRecord(0.5, 0.25, "completed", 0)
    records = [
        replace(TOOL_RUN, run_id=RunId("a" * 32), started_at=now, tool_preparation=found),
        run("bbbb", now + timedelta(seconds=1), 1),
    ]
    activity = await open_activity(records)
    await simulate_clipboard(activity.page)
    table = await copied(activity, CSV_NAME, "Copied 2 requests as CSV")
    rows = list(csv.DictReader(io.StringIO(table)))
    names = ("tool_preparation_seconds", "tool_preparation_outcome")
    assert [[row[name] for name in names] for row in rows] == [["", ""], ["0.25", "completed"]]


async def test_calls_of_a_run_with_tools_are_in_jsonl_and_no_broken_columns(
    open_activity: Opener,
) -> None:
    activity = await open_activity([replace(TOOL_RUN, started_at=datetime.now(UTC))])
    await expect(activity.summary.filter(has_text="Verified tokens")).to_contain_text(
        "Each from 2 of 2 model calls"
    )
    await simulate_clipboard(activity.page)
    table = await copied(activity, CSV_NAME, "Copied 1 request as CSV")
    [row] = csv.DictReader(io.StringIO(table))
    assert row["model_call_input_tokens"] == "1172"
    counts = {name: row[f"conversation_{name}"] for name in AGGREGATES}
    assert counts == dict(zip(AGGREGATES, ("2", "1872", "2", "63", "2"), strict=True))
    assert (row["tool_call_count"], row["tool_call_completed_count"]) == ("1", "1")
    # Nobody had configured credits, which is not 0.
    credits = [row[f"configured_credits_web_{name}"] for name in CREDITS]
    assert credits == ["", "0", "1"]
    # Since the request began, and since the last call began.
    assert float(row["first_answer_text_seconds"]) == pytest.approx(3.0)
    assert row["model_call_first_text_seconds"] == "0.6"
    assert not {"earlier_model_calls", "tool_calls"} & row.keys()
    assert "[object" not in table
    found = json.loads(await copied(activity, JSONL_NAME, "Copied 1 request as JSONL"))
    assert found["request"]["first_answer_text_seconds"] == pytest.approx(3.0)
    assert [len(found["request"][name]) for name in ("earlier_model_calls", "tool_calls")] == [1, 1]


async def test_copies_have_the_response_and_tell_zero_from_unknown(open_activity: Opener) -> None:
    now = datetime.now(UTC) - timedelta(minutes=5)
    slow = replace(CALL, delivery_seconds=0.8, delivery_before_first_text_seconds=0.0)
    unknown = replace(CALL, delivery_seconds=None, delivery_before_first_text_seconds=None)
    activity = await open_activity(
        [
            run("aaaa0000", now, 2.5, model_call=slow, conversation_held_seconds=2.4),
            run(
                "bbbb0000",
                now + timedelta(seconds=1),
                0.0,
                model_call=None,
                conversation_held_seconds=0.0,
                response="unsupported",
            ),
            # As in a record that does not have them.
            run(
                "cccc0000",
                now + timedelta(seconds=2),
                2.5,
                model_call=unknown,
                conversation_held_seconds=None,
                response=None,
            ),
        ]
    )
    await simulate_clipboard(activity.page)
    table = await copied(activity, CSV_NAME, "Copied 3 requests as CSV")
    names = (
        "response",
        "conversation_held_seconds",
        "model_call_delivery_seconds",
        "model_call_delivery_before_first_text_seconds",
    )
    rows = {row["run_id"][0]: row for row in csv.DictReader(io.StringIO(table))}
    assert [rows["a"][name] for name in names] == ["answered", "2.4", "0.8", "0"]
    assert [rows["b"][name] for name in names] == ["unsupported", "0", "", ""]
    assert [rows["c"][name] for name in names] == ["", "", "", ""]

    lines = await copied(activity, JSONL_NAME, "Copied 3 requests as JSONL")
    requests = [json.loads(line)["request"] for line in lines.splitlines()]
    held = [each["measured_by_nexus"]["conversation_held_seconds"] for each in requests]
    assert held == [None, 0, 2.4]


async def test_copies_name_a_skill_that_chose_the_language_of_the_request(
    open_activity: Opener,
) -> None:
    changes = {"response_language": "en", "response_language_source": "skill"}
    activity = await open_activity([routed("selected", **(SPOKEN | changes))])
    await simulate_clipboard(activity.page)
    [row] = csv.DictReader(io.StringIO(await copied(activity, CSV_NAME, "Copied 1 request as CSV")))
    line = json.loads(await copied(activity, JSONL_NAME, "Copied 1 request as JSONL"))
    for language in (
        {name: row[f"language_{name}"] for name in ("request", "response", "response_source")},
        line["request"]["language"],
    ):
        assert (language["request"], language["response"]) == ("en", "en")
        assert language["response_source"] == "skill"


async def test_stored_calls_are_copied_only_when_asked_for(open_activity: Opener) -> None:
    async with ollama_serving(OllamaServer(DECISION)) as ollama:
        activity = await open_activity(ollama=ollama)
        await simulate_clipboard(activity.page)
        await ask(activity, QUESTION)
        # Without a model, so there is nothing to ask for.
        await ask(activity, "What time is it?")
        for name, form in ((JSONL_NAME, "JSONL"), (CSV_NAME, "CSV")):
            text = await copied(activity, name, f"Copied 2 requests as {form}")
            assert "adesso" not in text

        feedback = "Copied 2 requests as JSONL, 1 of them with what was said"
        lines = await copied(activity, CONTENT_NAME, feedback)
        phrase, asked = [json.loads(line) for line in lines.splitlines()]
        assert (phrase["contains_conversation_text"], phrase["inspected"]) == (False, None)
        assert asked["contains_conversation_text"] is True
        # Request, call and decision are joined by their identifiers.
        [call], [decision] = asked["inspected"]["calls"], asked["inspected"]["decisions"]
        attempt = asked["request"]["measured_by_nexus"]["route"]["attempts"][-1]
        assert asked["request"]["run_id"] == asked["inspected"]["run_id"]
        assert attempt["model_call"]["call_id"] == call["call_id"] == decision["call_id"]
        assert (call["submitted"].encode(), call["answer"]) == (ollama.bodies[0], DECISION)
        assert (decision["skill"], decision["arguments"]) == ("datetime", {"query": "time"})

        # A history that cannot be read is no request without content.
        await activity.page.route(
            "**/api/inference/runs/*",
            lambda route: route.fulfill(status=503, json={"detail": "The history cannot be read"}),
        )
        await copied(activity, CONTENT_NAME, "Not copied: The history cannot be read")
        await activity.page.unroute("**/api/inference/runs/*")

        # After it was deleted, the records are still copied.
        await activity.runtime.diagnostics.clear()
        feedback = "Copied 2 requests as JSONL, 0 of them with what was said"
        lines = await copied(activity, CONTENT_NAME, feedback)
        assert "adesso" not in lines
        assert not any(
            json.loads(line)["contains_conversation_text"] for line in lines.splitlines()
        )


async def test_one_request_is_copied_from_its_details(open_activity: Opener) -> None:
    async with ollama_serving(OllamaServer(DECISION)) as ollama:
        activity = await open_activity(ollama=ollama)
        page = activity.page
        await simulate_clipboard(page)
        await ask(activity, QUESTION)
        asked: list[str] = []
        page.on("request", lambda request: asked.append(request.url))
        await activity.rows.first.get_by_role("button").click()
        group = activity.detail.get_by_role("group", name="Copy this request")
        as_json = group.get_by_role("button", name="Copy as JSON")
        status = group.get_by_role("status")

        await group.get_by_role("button", name="as CSV").click()
        await expect(status).to_have_text("Copied as CSV")
        table = await page.evaluate("window.copy")
        [row] = csv.DictReader(io.StringIO(table))
        assert row["contains_conversation_text"] == "false"
        assert "adesso" not in table
        # Only a click on the other button asks for what was said.
        assert not [url for url in asked if "/api/inference" in url]

        await as_json.click()
        await expect(status).to_have_text("Copied as JSON, with what was said")
        found = json.loads(await page.evaluate("window.copy"))
        assert found["contains_conversation_text"] is True
        assert found["request"]["run_id"] == found["inspected"]["run_id"] == row["run_id"]
        assert found["inspected"]["calls"][0]["answer"] == DECISION
        assert "adesso" not in await activity.detail.inner_text()

        await activity.runtime.diagnostics.clear()
        await as_json.click()
        await expect(status).to_have_text("Copied as JSON, but nothing that was said is stored")
        found = json.loads(await page.evaluate("window.copy"))
        assert (found["contains_conversation_text"], found["inspected"]) == (False, None)


async def test_a_refused_request_is_copied_from_its_details(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await simulate_clipboard(activity.page)
    await activity.page.locator("#activity-outcome").select_option("refused")
    await expect(activity.rows).to_have_count(1)
    await activity.rows.first.get_by_role("button").click()
    group = activity.detail.get_by_role("group", name="Copy this request")
    await group.get_by_role("button", name="Copy as JSON").click()
    await expect(group.get_by_role("status")).to_contain_text("nothing that was said is stored")
    found = json.loads(await activity.page.evaluate("window.copy"))
    assert found["request"]["kind"] == "refused_request"


@pytest.mark.parametrize("width", [1600, 390, 320])
async def test_copies_of_one_request_are_there_in_every_view(
    open_activity: Opener, width: int
) -> None:
    activity = await open_activity(examples(), width=width)
    await simulate_clipboard(activity.page)
    await activity.row("bbbb0001").click()
    group = activity.detail.get_by_role("group", name="Copy this request")
    as_json = group.get_by_role("button", name="Copy as JSON with stored model calls")
    as_csv = group.get_by_role("button", name="Copy measurements as CSV")
    for name in ("Diagnostics", "Execution", "Performance", "Diagnostics"):
        await activity.detail.get_by_role("tab", name=name).click()
        # One pair for all views, and not a copy in each.
        await expect(group).to_have_count(1)
        assert await group.evaluate("e => !e.closest('[role=tabpanel]')")
        for button, form in ((as_json, "as JSON"), (as_csv, "as CSV")):
            await expect(button).to_be_in_viewport(ratio=1)
            await activity.page.evaluate("window.copy = ''")
            await button.click()
            await expect(group.get_by_role("status")).to_contain_text(f"Copied {form}")
            assert "bbbb0001" in await activity.page.evaluate("window.copy")
    # The names of the buttons are readable in front of the tabs.
    await as_csv.hover()
    tip = await as_csv.evaluate(
        "e => { const s = getComputedStyle(e, '::after'); return [s.content, s.zIndex]; }"
    )
    tabs = await activity.detail.get_by_role("tablist").evaluate("e => getComputedStyle(e).zIndex")
    assert tip[0] == '"Copy measurements as CSV, without what was said"'
    assert int(tip[1]) > int(tabs)
    assert await activity.detail.evaluate("e => e.scrollWidth <= e.clientWidth")


async def test_requests_keep_their_room_below_many_voice_turns(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await expect(activity.rows).to_have_count(7)
    await activity.page.locator("#voice-history").evaluate("e => (e.style.minHeight = '60rem')")
    box = await activity.page.locator("#activity-requests").bounding_box()
    assert box is not None
    assert box["height"] >= 200
    await activity.row("bbbb0001").click()
    await expect(activity.detail).to_be_visible()
    detail = await activity.detail.bounding_box()
    assert detail is not None
    assert detail["height"] >= 400


async def test_cancelled_routing_call_is_not_hidden(open_activity: Opener) -> None:
    cancelled = replace(CALL, outcome="cancelled", reported=None, report_verified=False)
    changes: dict[str, Any] = {
        "outcome": "cancelled",
        "model_call": None,
        "interrupted_route_calls": (cancelled,),
    }
    activity = await open_activity([routed(None, **changes)])
    routing = await routing_of(activity)
    await expect(routing).to_contain_text("had asked a model, and ended without a decision")
    await expect(routing).to_contain_text("Asked small · tokens not known · cancelled")
    await expect(activity.detail).to_contain_text("No model was called for the answer.")


async def test_routing_that_is_not_known(open_activity: Opener) -> None:
    timeout: dict[str, Any] = {"outcome": "failed", "failure": "timeout", "model_call": None}
    activity = await open_activity([routed(None, **timeout)])
    await expect(await routing_of(activity)).to_contain_text("ended without a decision")

    # As it was stored before routing had outcomes.
    stored: Any = to_json(routed("no_match"), NAMES, datetime.now(UTC))
    route = stored["measured_by_nexus"]["route"]
    del route["outcome"], route["attempts"], route["interrupted_model_calls"]
    activity.file.write_text(json.dumps(stored) + "\n", encoding="utf-8")
    await activity.refresh()
    routing = await routing_of(activity)
    await expect(routing).to_contain_text("before Nexus kept how a request was routed")
    await expect(routing.get_by_role("listitem")).to_have_count(0)
    await expect(activity.detail).to_contain_text(re.compile(r"Model call\s*1\.90 s"))


async def test_timeline_shows_overlap_and_follows_the_selection(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    group = activity.page.locator("#timeline-group")
    await expect(group).to_contain_text("6 requests · up to 4 overlapping")
    boxes = [await activity.bars.filter(has_text=f"bbbb000{n}").bounding_box() for n in range(4)]
    # Each has a lane of its own, and all share a part of the time.
    assert len({box["y"] for box in boxes if box}) == 4
    assert max(box["x"] for box in boxes if box) < min(
        box["x"] + box["width"] for box in boxes if box
    )

    await activity.row("aaaa0000").click()
    await expect(group).to_contain_text("1 request · no overlap")
    await activity.page.get_by_role("button", name="Later group").click()
    await expect(activity.page.get_by_role("button", name="Later group")).to_be_disabled()
    await activity.bars.filter(has_text="bbbb0001").click()
    await expect(activity.row("bbbb0001")).to_have_attribute("data-selected", "")
    await expect(activity.detail).to_contain_text("bbbb0001")


async def test_selection_survives_a_refresh(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    # With the keyboard, because WebKit does not focus a button that is clicked.
    await activity.row("bbbb0001").get_by_role("button").press("Enter")
    await expect(activity.detail).to_be_visible()
    activity.store(run("dddd0000", datetime.now(UTC) - timedelta(seconds=3), 2))
    # Without a click: the page asks again by itself.
    await expect(activity.rows).to_have_count(8, timeout=8000)
    await expect(activity.row("bbbb0001")).to_have_attribute("data-selected", "")
    await expect(activity.detail).to_contain_text("bbbb0001")
    focused = await activity.page.evaluate("document.activeElement.closest('tr')?.dataset.key")
    assert focused == "bbbb0001".ljust(32, "0")

    await activity.page.get_by_label("Outcome", exact=True).select_option("Failed")
    await expect(activity.rows).to_have_count(1)
    await expect(activity.detail).to_contain_text("bbbb0001")
    await activity.page.keyboard.press("Escape")
    await expect(activity.detail).to_be_hidden()


async def test_details_cover_a_small_screen(open_activity: Opener) -> None:
    activity = await open_activity(examples(), width=390)
    await expect(activity.rows).to_have_count(7)
    assert await activity.page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await activity.rows.nth(2).click()
    await expect(activity.detail).to_be_visible()
    box = await activity.detail.bounding_box()
    assert box is not None
    assert (box["x"], box["width"]) == (0, 390)
    await activity.page.keyboard.press("Escape")
    await expect(activity.detail).to_be_hidden()
    await expect(activity.rows.nth(2).get_by_role("button")).to_be_focused()


async def test_selected_period_and_covered_data_are_distinguished(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    coverage = activity.page.locator("#activity-coverage")
    await expect(coverage).to_contain_text("Selected: last 24 hours. Read: 7 records, ")
    await expect(coverage).not_to_contain_text("Incomplete")

    async def limited(route: Route) -> None:
        response = await route.fetch()
        answer = await response.json()
        answer["coverage"] |= {
            "limited": True,
            "covers_period": False,
            "complete_from": "2026-12-01T12:00:00Z",
            "skipped_lines": 2,
        }
        await route.fulfill(json=answer)

    await activity.page.route("**/api/activity*", limited)
    await activity.refresh()
    await expect(coverage).to_contain_text(re.compile("Incomplete: a read limit .* Dec 1.*miss"))
    await expect(coverage).to_contain_text("2 damaged lines skipped")


async def test_states_without_data(open_activity: Opener) -> None:
    activity = await open_activity()
    state = activity.page.locator("#activity-state")
    await expect(state).to_contain_text("No requests recorded yet")
    activity.store(*examples())
    await activity.refresh()
    await expect(activity.rows).to_have_count(7)
    await expect(state).to_be_hidden()


async def test_only_damaged_records_are_reported(open_activity: Opener) -> None:
    activity = await open_activity()
    activity.file.write_text("{\n", encoding="utf-8")
    await activity.refresh()
    state = activity.page.locator("#activity-state")
    await expect(state).to_contain_text("Only damaged records were found")


async def test_disabled_storage_is_explained(open_activity: Opener) -> None:
    activity = await open_activity(examples(), enabled=False)
    state = activity.page.locator("#activity-state")
    await expect(state).to_contain_text("Request records are not stored")
    await expect(state).to_contain_text("[observability.jsonl]")
    await expect(activity.page.get_by_role("table")).to_be_hidden()


async def test_failed_refresh_keeps_data_but_marks_it(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await expect(activity.rows).to_have_count(7)
    problem = activity.page.locator("#activity-problem")
    await activity.page.route("**/api/activity*", lambda route: route.abort())
    await activity.refresh()
    await expect(problem).to_contain_text("Showing the data of")
    await expect(activity.rows).to_have_count(7)
    await activity.page.unroute("**/api/activity*")
    await activity.page.route(
        "**/api/activity*", lambda route: route.fulfill(status=403, json={"detail": "x"})
    )
    await activity.refresh()
    await expect(activity.page.locator("#activity-state")).to_contain_text("Nexus computer")
    await expect(activity.rows.first).to_be_hidden()
    await activity.page.unroute("**/api/activity*")
    await activity.refresh()
    await expect(activity.rows.first).to_be_visible()
    await expect(problem).to_be_hidden()


async def test_hidden_page_does_not_ask(open_activity: Opener) -> None:
    activity = await open_activity(examples())
    await expect(activity.rows).to_have_count(7)
    await activity.page.get_by_role("link", name="Overview").click()
    asked: list[str] = []
    activity.page.on(
        "request", lambda request: asked.append(request.url) if "activity?" in request.url else None
    )
    await activity.page.wait_for_timeout(5500)
    assert not asked
