"""The flowchart of a request or voice turn, drawn from what the real backend has stored."""

import json
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from conftest import FRONTEND
from fixtures.records import CALL, RUN
from fixtures.server import serving
from playwright.async_api import Browser, Locator, Page, expect

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import BackendConfig, JsonlConfig, ObservabilityConfig, Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.context import ClientId, RunId
from hic_svnt_nexus.harness.inference import InferenceFinished, InferenceTimings, TokenUsage
from hic_svnt_nexus.harness.prompts import PromptIdentity
from hic_svnt_nexus.harness.records import (
    ModelCallRecord,
    RefusedRequest,
    RequestRecord,
    RunRecord,
    StepRecord,
)
from hic_svnt_nexus.harness.router import OfferedSkill, RouteAttempt
from hic_svnt_nexus.observability.diagnostics import DiagnosticsPolicy
from hic_svnt_nexus.observability.jsonl import to_json
from hic_svnt_nexus.voice.content import TurnProgress
from hic_svnt_nexus.voice.models import StageRecord, VoiceTurnRecord

pytestmark = pytest.mark.asyncio(loop_scope="session")

MODEL = "qwen3.5:9b"
NAMES = {"ollama", MODEL, "phrases", "llm", "datetime", "translation", "query", "text"}
WORDS = "Tell me a s3cret"
REPORT = InferenceFinished(
    "stop", TokenUsage(338, 48, 316), InferenceTimings(1.05, 0.001, 0.1, 0.9)
)


def call(letter: str, purpose: Any, offset: float, seconds: float, **changes: Any) -> Any:
    known: dict[str, Any] = {
        "provider": "ollama",
        "model": MODEL,
        "reported": REPORT,
        "call_id": letter * 32,
        "purpose": purpose,
        "prompt": PromptIdentity(purpose, "0123456789ab"),
        "first_text_seconds": seconds / 2,
        "delivery_seconds": 0.0,
    }
    return replace(CALL, offset_seconds=offset, seconds=seconds, **(known | changes))


STOPPED: dict[str, Any] = {"reported": None, "report_verified": False}
NO_PHRASE = RouteAttempt("phrases", "no_match", 0.00004, "continued_no_match")
OFFERED = (OfferedSkill("datetime", ("query",)), OfferedSkill("translation", ("text",)))
ASKED: ModelCallRecord = call("1", "routing", 0.0, 1.1)


def llm(outcome: Any, then: Any, asked: ModelCallRecord = ASKED, reason: Any = None) -> Any:
    return RouteAttempt("llm", outcome, 1.11, then, asked, OFFERED, reason)


def run(letter: str, seconds: float, **changes: Any) -> RunRecord:
    """A request without any step, from the browser, a minute ago."""
    known: dict[str, Any] = {
        "started_at": datetime.now(UTC) - timedelta(minutes=1),
        "client_id": ClientId("http"),
        "route": StepRecord("route", 0.0, 1.11),
        "model_call": None,
    }
    if changes.get("outcome", "completed") != "completed":
        known["response"] = None
    return replace(RUN, run_id=RunId(letter * 32), seconds=seconds, **(known | changes))


def deterministic(letter: str = "a", **changes: Any) -> RunRecord:
    attempt = RouteAttempt("phrases", "selected", 0.00005, "stopped_selected")
    known: dict[str, Any] = {
        "route": StepRecord("route", 0.0, 0.0001),
        "route_outcome": "selected",
        "route_attempts": (attempt,),
        "skill": StepRecord("datetime", 0.0001, 0.0003),
    }
    return run(letter, 0.0006, **(known | changes))


def translation(letter: str = "b", **changes: Any) -> RunRecord:
    known: dict[str, Any] = {
        "route_outcome": "selected",
        "route_attempts": (NO_PHRASE, llm("selected", "stopped_selected")),
        "skill": StepRecord("translation", 1.11, 0.26),
        "model_call": call("2", "skill", 1.112, 0.25),
    }
    return run(letter, 1.38, **(known | changes))


def conversation(letter: str = "c", **changes: Any) -> RunRecord:
    known: dict[str, Any] = {
        "route_outcome": "no_match",
        "route_attempts": (NO_PHRASE, llm("no_match", "chain_ended")),
        "model_call": call("3", "conversation", 1.11, 0.697),
    }
    return run(letter, 1.82, **(known | changes))


def unsupported(letter: str = "d", **changes: Any) -> RunRecord:
    known: dict[str, Any] = {
        "response": "unsupported",
        "route_outcome": "unsupported",
        "route_attempts": (NO_PHRASE, llm("unsupported", "stopped_unsupported")),
    }
    return run(letter, 1.12, **(known | changes))


def failed_conversation(letter: str = "e") -> RunRecord:
    broken = call("4", "conversation", 1.11, 5.0, outcome="unavailable", **STOPPED)
    return conversation(letter, outcome="failed", failure="model_unavailable", model_call=broken)


def failed_routing(letter: str = "f") -> RunRecord:
    asked = call("5", "routing", 0.0, 10.0, outcome="cancelled", **STOPPED)
    slow = replace(llm("failed", "stopped_by_policy", asked, "timeout"), seconds=10.0)
    attempts = (NO_PHRASE, slow)
    failure: dict[str, Any] = {"outcome": "failed", "failure": "routing_failed"}
    return run(
        letter,
        10.0,
        route_outcome="failed",
        route_attempts=attempts,
        **failure,
    )


def cancelled_conversation(letter: str = "1") -> RunRecord:
    stopped = call("6", "conversation", 1.11, 0.4, outcome="cancelled", **STOPPED)
    return conversation(letter, outcome="cancelled", model_call=stopped)


def cancelled_routing(letter: str = "2") -> RunRecord:
    stopped = call("7", "routing", 0.0, 0.5, outcome="cancelled", **STOPPED)
    return run(letter, 0.51, outcome="cancelled", interrupted_route_calls=(stopped,))


REFUSED = RefusedRequest(ClientId("http"), datetime.now(UTC), "conversation_busy")

STAGES = (
    StageRecord("listening", 0.0, 5.84),
    StageRecord("stt", 5.84, 1.11),
    StageRecord("run", 6.95, 1.83),
    StageRecord("tts", 8.78, 2.26),
    StageRecord("playback", 11.04, 7.39),
)


def turn(letter: str, **changes: Any) -> VoiceTurnRecord:
    known: dict[str, Any] = {
        "outcome": "answered",
        "wake_word": "alexa",
        "run_id": letter * 32,
        "playback": "played",
        "stages": STAGES,
        "response_seconds": 5.99,
        "language": "en",
        "language_probability": 0.97,
        "min_language_probability": 0.85,
    }
    started = datetime.now(UTC) - timedelta(minutes=1)
    return VoiceTurnRecord(letter * 32, "donkey", started, 18.42, **(known | changes))


NOT_UNDERSTOOD: dict[str, Any] = {
    "outcome": "not_understood",
    "run_id": None,
    "failed_stage": "stt",
    "failure": "language_uncertain",
    "language_probability": 0.42,
    "playback": "none",
    "failure_tone": "played",
    "stages": (
        StageRecord("listening", 0.0, 3.2),
        StageRecord("stt", 3.2, 0.6, "rejected"),
        StageRecord("tone", 3.8, 0.4),
    ),
}


def unused() -> TurnProgress:
    raise AssertionError


@dataclass
class ExecutionPage:
    page: Page
    file: Path
    runtime: NexusRuntime
    asked: list[str]

    async def store(self, *records: RequestRecord, turns: Sequence[VoiceTurnRecord] = ()) -> None:
        for record in turns:
            stored = self.runtime.diagnostics.begin(unused)
            assert stored is not None
            stored.note("transcript", WORDS)
            stored.finish(record)
        await self.runtime.diagnostics.settle()
        self.write(*(to_json(record, NAMES, datetime.now(UTC)) for record in records))
        await self.page.locator("#activity-refresh").click()

    def write(self, *records: Any) -> None:
        with self.file.open("a", encoding="utf-8") as file:
            file.writelines(json.dumps(record) + "\n" for record in records)

    @property
    def detail(self) -> Locator:
        return self.page.get_by_role("dialog")

    @property
    def flow(self) -> Locator:
        return self.detail.get_by_role("list", name="Execution of the request")

    @property
    def steps(self) -> Locator:
        return self.flow.locator(".flow-node")

    async def open(self, letter: str) -> None:
        await self.page.locator(f'#activity-rows tr[data-key^="{letter * 8}"]').click()
        await self.show("Execution")
        await expect(self.flow).to_be_visible()

    async def path(self) -> list[tuple[str, str]]:
        """The name and the state of each box, from top to bottom."""
        return await self.steps.evaluate_all(
            """nodes => nodes.map(node =>
              [node.querySelector("strong").textContent, node.parentElement.dataset.state])"""
        )

    async def show(self, view: str) -> None:
        await self.detail.get_by_role("tab", name=view).click()


@pytest_asyncio.fixture(loop_scope="session", params=[1600])
async def view(
    browser: Browser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: Any
) -> AsyncGenerator[ExecutionPage]:
    monkeypatch.chdir(tmp_path)
    file = tmp_path / "requests.jsonl"
    app = create_app(
        Settings(
            backend=BackendConfig(frontend_dir=FRONTEND),
            observability=ObservabilityConfig(jsonl=JsonlConfig(enabled=True, path=file)),
        )
    )
    runtime: NexusRuntime = app.state.runtime
    async with serving(app) as url:
        runtime.diagnostics.configure(DiagnosticsPolicy(enabled=True))
        context = await browser.new_context(viewport={"width": request.param, "height": 1000})
        page = await context.new_page()
        errors: list[str] = []
        asked: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda sent: asked.append(sent.url))
        await page.goto(f"{url}/#activity")
        yield ExecutionPage(page, file, runtime, asked)
        await context.close()
        assert not errors


# The path of a request


@pytest.mark.parametrize(
    ("record", "expected", "texts"),
    [
        (
            deterministic(),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "done"),
                ("Skill: datetime", "decision"),
                ("DateTimeSkill", "done"),
                ("Answered", "done"),
            ],
            ["Match", "Completed"],
        ),
        (
            translation(),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "unmatched"),
                ("LLMRouter", "done"),
                ("Skill: translation", "decision"),
                ("TranslationSkill", "done"),
                ("Answered", "done"),
            ],
            ["No match", "Decided", "1.10 s of it", "260 ms", "250 ms of it"],
        ),
        (
            conversation(),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "unmatched"),
                ("LLMRouter", "done"),
                ("General question", "decision"),
                ("Conversation model", "done"),
                ("Answered", "done"),
            ],
            ["1.11 s", "697 ms", MODEL],
        ),
        (
            unsupported(),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "unmatched"),
                ("LLMRouter", "done"),
                ("No skill can do this", "unsupported"),
                ("Not answered", "unsupported"),
            ],
            ["Nexus said that it cannot do this"],
        ),
        (
            unsupported(route_outcome="no_match", route_attempts=(NO_PHRASE,)),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "unmatched"),
                ("No skill matched", "decision"),
                ("Not answered", "unsupported"),
            ],
            ["No model was available to answer"],
        ),
        (
            conversation(
                route_outcome="uncertain",
                route_attempts=(
                    NO_PHRASE,
                    llm("uncertain", "chain_ended", reason="not_in_request"),
                ),
            ),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "unmatched"),
                ("LLMRouter", "rejected"),
                ("No certain choice", "rejected"),
                ("Conversation model", "done"),
                ("Answered", "done"),
            ],
            ["Uncertain", "The model gave a text that is not in the request"],
        ),
        (
            failed_conversation(),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "unmatched"),
                ("LLMRouter", "done"),
                ("General question", "decision"),
                ("Conversation model", "failed"),
                ("Failed", "failed"),
            ],
            ["The model was unavailable", "Ended at Conversation model"],
        ),
        (
            failed_routing(),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "unmatched"),
                ("LLMRouter", "failed"),
                ("Failed", "failed"),
            ],
            ["The model took longer than routing may take", "Ended at LLMRouter"],
        ),
        (
            deterministic(outcome="failed", failure="skill_failed"),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "done"),
                ("Skill: datetime", "decision"),
                ("DateTimeSkill", "failed"),
                ("Failed", "failed"),
            ],
            ["The skill failed", "Ended at DateTimeSkill"],
        ),
        (
            cancelled_conversation(),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "unmatched"),
                ("LLMRouter", "done"),
                ("General question", "decision"),
                ("Conversation model", "cancelled"),
                ("Cancelled", "cancelled"),
            ],
            ["Ended at Conversation model"],
        ),
        (
            cancelled_routing(),
            [("Browser request", "start"), ("Routing", "cancelled"), ("Cancelled", "cancelled")],
            ["500 ms of it · cancelled", "Ended at Routing"],
        ),
        (
            # Between two steps, or while an event was held. Nobody recorded where.
            deterministic(outcome="cancelled"),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "done"),
                ("Skill: datetime", "decision"),
                ("DateTimeSkill", "unknown"),
                ("Cancelled", "cancelled"),
            ],
            ["Whether it completed is not recorded", "Where it ended is not recorded"],
        ),
        (
            deterministic(outcome="failed", failure="internal_error"),
            [
                ("Browser request", "start"),
                ("PhraseRouter", "done"),
                ("Skill: datetime", "decision"),
                ("DateTimeSkill", "unknown"),
                ("Failed", "failed"),
            ],
            ["Internal error. Where it ended is not recorded"],
        ),
        (
            run("a", 0.001, outcome="cancelled", route=None),
            [("Browser request", "start"), ("Cancelled", "cancelled")],
            ["No step is recorded"],
        ),
    ],
    ids=[
        "deterministic",
        "translation",
        "conversation",
        "unsupported",
        "without a model",
        "uncertain",
        "failed conversation",
        "failed routing",
        "failed skill",
        "cancelled conversation",
        "cancelled routing",
        "cancelled somewhere",
        "internal error",
        "cancelled at once",
    ],
)
async def test_only_recorded_steps_are_drawn_with_their_result(
    view: ExecutionPage, record: RunRecord, expected: list[tuple[str, str]], texts: list[str]
) -> None:
    await view.store(record)
    await view.open(record.run_id[0])
    assert [tuple(step) for step in await view.path()] == expected
    for text in texts:
        await expect(view.flow).to_contain_text(text)
    # Never the only sign: each box has an icon, and the end has a word.
    assert await view.steps.count() == await view.steps.locator("> svg").count()
    await expect(view.flow).not_to_contain_text("Listening")
    # A browser has no voice turn, so nobody asks for one.
    assert not [url for url in view.asked if "run=" in url]


async def test_a_completed_request_is_not_called_answered(view: ExecutionPage) -> None:
    await view.store(unsupported(), conversation())
    row = view.page.locator('#activity-rows tr[data-key^="dddddddd"]')
    await expect(row).to_contain_text("not answered")
    await expect(view.page.locator("#activity-rows small", has_text="not answered")).to_have_count(
        1
    )
    await view.open("d")
    await expect(view.detail.locator(".detail-outcome")).to_contain_text("Not answered")
    await expect(view.steps.last).to_contain_text("Not answered")


async def test_refused_request_has_no_steps(view: ExecutionPage) -> None:
    await view.store(REFUSED)
    await view.page.locator("#activity-rows tr").click()
    await view.show("Execution")
    assert await view.path() == [["Browser request", "start"], ["Refused", "rejected"]]
    await expect(view.flow).to_contain_text("The conversation was busy. Nothing was executed")


async def test_older_and_incomplete_records_say_what_is_not_known(view: ExecutionPage) -> None:
    now = datetime.now(UTC)
    old: Any = to_json(conversation("a"), NAMES, now)
    route = old["measured_by_nexus"]["route"]
    del route["outcome"], route["attempts"], route["interrupted_model_calls"]
    del old["response"]
    del old["model_call"]["call_id"]
    unknown: Any = to_json(deterministic("b"), NAMES, now)
    unknown["measured_by_nexus"]["skill"] |= {"name": None, "seconds": None}
    unknown["outcome"] = None
    view.write(old, unknown)
    await view.store()
    await view.open("a")
    assert await view.path() == [
        ["Browser request", "start"],
        ["Routing", "done"],
        ["Conversation model", "done"],
        ["Completed", "unknown"],
    ]
    await expect(view.flow).to_contain_text("How it was routed is not recorded")
    await expect(view.steps.last).to_contain_text("Whether this was an answer is not recorded")
    # A call without a name still has its measurements.
    await view.flow.get_by_role("button").click()
    await expect(view.detail.get_by_role("tabpanel")).to_contain_text("Reported by the provider")

    await view.open("b")
    skill = view.steps.filter(has_text="Skill not recorded")
    await expect(skill).to_have_count(1)
    # Missing, and not zero.
    await expect(skill.locator(".flow-time")).to_have_count(0)
    await expect(view.steps.last).to_contain_text("Outcome not recorded")


# Voice


async def test_voice_request_is_drawn_with_its_turn(view: ExecutionPage) -> None:
    request = conversation("c", client_id=ClientId("donkey"))
    await view.store(request, turns=[turn("c"), turn("9")])
    await view.open("c")
    await expect(view.flow).to_contain_text("Listening")
    assert await view.path() == [
        ["Wake word “alexa”", "start"],
        ["Listening", "done"],
        ["Speech recognition", "done"],
        ["Harness", "done"],
        ["PhraseRouter", "unmatched"],
        ["LLMRouter", "done"],
        ["General question", "decision"],
        ["Conversation model", "done"],
        ["Speech synthesis", "done"],
        ["Playback", "done"],
        ["Answered", "done"],
    ]
    for text in ("5.84 s", "1.83 s", "697 ms", "2.26 s", "7.39 s", "as the device confirmed"):
        await expect(view.flow).to_contain_text(text)
    within = view.flow.get_by_role("list", name="Within Harness")
    await expect(within.locator(".flow-node")).to_have_count(4)
    # What was said is neither asked for nor shown.
    assert not [url for url in view.asked if "/api/inference" in url or "/turns/" in url]
    assert WORDS not in await view.page.content()


@pytest.mark.parametrize(
    ("changes", "state", "text", "end"),
    [
        ({"playback": "cut"}, "cancelled", "Interrupted by somebody", "Answer interrupted"),
        (
            {"playback": "unconfirmed", "failure": "not_acknowledged", "failed_stage": "playback"},
            "failed",
            "Not confirmed by the device",
            "Answer not confirmed",
        ),
    ],
)
async def test_playback_that_did_not_work(
    view: ExecutionPage, changes: dict[str, Any], state: str, text: str, end: str
) -> None:
    outcome: Any = {"cut": "interrupted", "unconfirmed": "failed"}[changes["playback"]]
    stages = (*STAGES[:-1], replace(STAGES[-1], outcome=outcome))
    request = conversation("c", client_id=ClientId("donkey"))
    await view.store(request, turns=[turn("c", stages=stages, **changes)])
    await view.open("c")
    playback = view.steps.filter(has_text="Playback")
    await expect(playback).to_contain_text(text)
    path = dict(await view.path())
    assert path["Playback"] == state
    assert path[end] == ("cancelled" if state == "cancelled" else "unknown")
    await expect(view.steps.last).to_contain_text(end)


async def test_spoken_message_about_a_failure_is_no_answer(view: ExecutionPage) -> None:
    client: dict[str, Any] = {"client_id": ClientId("donkey")}
    said: dict[str, Any] = {"outcome": "failure_spoken", "failed_stage": "run"}

    def stages(outcome: Any) -> tuple[StageRecord, ...]:
        return tuple(replace(s, outcome=outcome) if s.name == "run" else s for s in STAGES)

    await view.store(
        unsupported("d", **client),
        replace(failed_conversation("e"), **client),
        turns=[
            turn("d", failure="unsupported", stages=stages("rejected"), **said),
            turn("e", failure="model_unavailable", stages=stages("failed"), **said),
        ],
    )
    for letter, harness, end in (("d", "rejected", "unsupported"), ("e", "failed", "failed")):
        await view.open(letter)
        await expect(view.flow).to_contain_text("Playback")
        path = await view.path()
        assert dict(path)["Harness"] == harness
        assert path[-1] == ["No answer, and said so", end]


async def test_missing_turn_is_told_and_can_be_looked_for_again(view: ExecutionPage) -> None:
    await view.store(conversation("c", client_id=ClientId("donkey")))
    await view.open("c")
    status = view.detail.locator(".flow-status")
    await expect(status).to_contain_text("No voice turn is stored for this request from donkey")
    await expect(status).to_contain_text("It may still be running")
    # The request itself is shown all the same.
    await expect(view.flow).to_contain_text("Conversation model")
    await view.store(turns=[turn("c")])
    await status.get_by_role("button", name="Look again").click()
    await expect(view.flow).to_contain_text("Playback")
    await expect(status).to_be_empty()

    view.runtime.diagnostics.configure(DiagnosticsPolicy(enabled=False))
    await view.runtime.diagnostics.clear()
    await view.page.get_by_role("button", name="Close details").click()
    await view.open("c")
    await expect(status).to_contain_text("Storing voice turns is off in Settings")


async def test_voice_history_that_cannot_be_read(view: ExecutionPage) -> None:
    await view.page.route(
        "**/api/voice/turns?run=*", lambda route: route.fulfill(status=503, json={})
    )
    await view.store(conversation("c", client_id=ClientId("donkey")))
    await view.open("c")
    await expect(view.detail).to_contain_text("The voice turn could not be looked up")
    await expect(view.flow).to_contain_text("Conversation model")


async def test_late_answer_does_not_replace_another_request(view: ExecutionPage) -> None:
    await view.store(
        conversation("c", client_id=ClientId("donkey")), deterministic("a"), turns=[turn("c")]
    )

    async def slowly(route: Any) -> None:
        await view.page.wait_for_timeout(400)
        await route.continue_()

    await view.page.route("**/api/voice/turns?run=*", slowly)
    await view.open("c")
    await view.open("a")
    await view.page.wait_for_timeout(700)
    await expect(view.flow).to_contain_text("DateTimeSkill")
    await expect(view.flow).not_to_contain_text("Playback")


async def test_turn_that_never_reached_the_harness(view: ExecutionPage) -> None:
    lost: dict[str, Any] = {
        "outcome": "disconnected",
        "run_id": None,
        "failed_stage": "listening",
        "failure": "request_closed",
        "playback": "none",
        "stages": (StageRecord("listening", 0.0, 1.5, "interrupted"),),
    }
    blocked: dict[str, Any] = {
        "outcome": "blocked",
        "run_id": None,
        "failure": "earlier_turn_unfinished",
        "playback": "none",
        "stages": (),
    }
    await view.store(turns=[turn("7", **NOT_UNDERSTOOD), turn("8", **lost), turn("9", **blocked)])
    expected = {
        "7": [
            ("Listening", "done"),
            ("Speech recognition", "rejected"),
            ("Failure tone", "done"),
            ("Not accepted", "rejected"),
        ],
        "8": [("Listening", "cancelled"), ("Connection ended", "cancelled")],
        "9": [("Refused", "rejected")],
    }
    for letter, path in expected.items():
        stored = view.page.locator(f'#history-turns [data-turn^="{letter * 8}"]')
        await stored.locator("summary").first.click()
        flow = stored.get_by_role("list", name="Execution of the voice turn")
        nodes = flow.locator(".flow-node")
        await expect(nodes).to_have_count(len(path) + 1)
        found = await nodes.evaluate_all(
            "all => all.map(n => [n.querySelector('strong').textContent, n.parentElement.dataset.state])"
        )
        assert [tuple(step) for step in found[1:]] == path
        await expect(flow).not_to_contain_text("Harness")
        assert WORDS not in (await flow.text_content() or "")
    first = view.page.locator('#history-turns [data-turn^="77777777"] .flow')
    await expect(first).to_contain_text("only 42% sure of the language")
    await expect(first).to_contain_text("Ended at Speech recognition")


# Views


async def test_views_are_tabs_and_begin_with_diagnostics(view: ExecutionPage) -> None:
    await view.store(
        conversation("c", client_id=ClientId("donkey")), translation(), turns=[turn("c")]
    )
    row = view.page.locator('#activity-rows tr[data-key^="cccccccc"]')
    await row.click()
    tabs = view.detail.get_by_role("tab")
    await expect(tabs).to_have_text(["Diagnostics", "Execution", "Performance"])
    diagnostics = view.detail.get_by_role("tab", name="Diagnostics")
    await expect(diagnostics).to_have_attribute("aria-selected", "true")
    panel = view.detail.get_by_role("tabpanel")
    await expect(panel).to_contain_text("Conversation history")
    # The voice turn is needed only for the flowchart.
    assert not [url for url in view.asked if "run=" in url]
    await diagnostics.press("ArrowRight")
    await expect(view.detail.get_by_role("tab", name="Execution")).to_be_focused()
    await expect(view.flow).to_contain_text("Playback")
    await view.page.keyboard.press("ArrowRight")
    await expect(panel).to_contain_text("not available yet")
    await view.page.keyboard.press("ArrowRight")
    await expect(diagnostics).to_be_focused()
    # A view that was left is still there, and not made or asked for again.
    await view.show("Execution")
    await expect(view.flow).to_have_count(1)
    assert len([url for url in view.asked if "run=" in url]) == 1
    # Each request begins with Diagnostics, whatever was open for the last one.
    await view.page.locator('#activity-rows tr[data-key^="bbbbbbbb"]').click()
    await expect(diagnostics).to_have_attribute("aria-selected", "true")
    await expect(view.detail.get_by_role("tabpanel")).to_have_count(1)


@pytest.mark.parametrize("view", [1600, 390], indirect=True)
async def test_a_model_call_leads_to_its_measurements_without_its_content(
    view: ExecutionPage,
) -> None:
    await view.store(translation())
    await view.open("b")
    for owner, target in (
        ("LLMRouter", ".call-details summary"),
        ("TranslationSkill", "h3:text-is('Reported by the provider')"),
    ):
        name = f"Show the model call of {owner} in Diagnostics"
        await view.flow.get_by_role("button", name=name).click()
        place = view.detail.get_by_role("tabpanel", name="Diagnostics").locator(target).last
        await expect(place).to_be_focused()
        await expect(place).to_be_in_viewport()
        await view.show("Execution")
    # Diagnostics has its button, and only that one asks for what was said.
    assert not [url for url in view.asked if "/api/inference" in url]


async def test_leaving_diagnostics_forgets_what_was_inspected(view: ExecutionPage) -> None:
    await view.store(conversation())
    found = {"calls": [], "decisions": []}
    await view.page.route("**/api/inference/runs/*", lambda route: route.fulfill(json=found))
    await view.open("c")
    await view.show("Diagnostics")
    await view.detail.get_by_role("button", name="Inspect").last.click()
    content = view.detail.locator(".inspection-content").last
    await expect(content).to_contain_text("Nothing is stored")
    await view.show("Execution")
    await expect(content).to_be_empty()


@pytest.mark.parametrize("view", [1600, 1100, 390, 320], indirect=True)
async def test_flowchart_fits_its_place(view: ExecutionPage) -> None:
    await view.store(
        translation("c", client_id=ClientId("donkey"), route=StepRecord("route", 0.0, 1.11)),
        turns=[turn("c")],
    )
    await view.open("c")
    await expect(view.flow).to_contain_text("Playback")
    wide = await view.detail.evaluate(
        "e => [e, ...e.querySelectorAll('*')].filter(x => !x.closest('svg, .visually-hidden') && "
        "x.scrollWidth > x.clientWidth + 1 && getComputedStyle(x).display !== 'inline')"
        ".map(x => `${x.tagName} ${x.className} ${x.scrollWidth} ${x.clientWidth}`)"
    )
    assert wide == []
    # One column, each box below the last one, with room for its arrow.
    boxes = await view.steps.evaluate_all(
        "all => all.map(n => n.getBoundingClientRect()).map(b => [b.left, b.top, b.right, b.bottom])"
    )
    width = await view.page.evaluate("innerWidth")
    for (_, _, _, bottom), (left, top, right, _) in pairwise(boxes):
        assert top - bottom >= 15
        assert left >= 0
        assert right <= width
