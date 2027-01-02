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
from hic_svnt_nexus.core.workspace import OwnedWorkspace
from hic_svnt_nexus.harness.context import ClientId, RunId
from hic_svnt_nexus.harness.inference import InferenceFinished, InferenceTimings, TokenUsage
from hic_svnt_nexus.harness.prompts import PromptIdentity
from hic_svnt_nexus.harness.records import (
    ModelCallRecord,
    RefusedRequest,
    RequestRecord,
    RunRecord,
    StepRecord,
    ToolCallRecord,
    ToolPreparationRecord,
)
from hic_svnt_nexus.harness.router import OfferedSkill, RouteAttempt
from hic_svnt_nexus.observability.diagnostics import DiagnosticsPolicy
from hic_svnt_nexus.observability.jsonl import to_json
from hic_svnt_nexus.voice.content import TurnProgress
from hic_svnt_nexus.voice.models import StageRecord, VoiceTurnRecord

pytestmark = pytest.mark.asyncio(loop_scope="session")

MODEL = "qwen3.5:9b"
NAMES = {
    "ollama",
    MODEL,
    "phrases",
    "llm",
    "datetime",
    "translation",
    "query",
    "text",
    "web__search",
}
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
    return RouteAttempt("llm", outcome, 1.10996, then, asked, OFFERED, reason)


def run(letter: str, seconds: float, **changes: Any) -> RunRecord:
    """A request without any step, from the browser, a minute ago."""
    known: dict[str, Any] = {
        "started_at": datetime.now(UTC) - timedelta(minutes=1),
        "client_id": ClientId("http"),
        "conversation_held_seconds": seconds,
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
    failed: dict[str, Any] = {"outcome": "failed", "failure": "model_unavailable"}
    record = conversation(letter, model_call=broken, **failed)
    return replace(record, seconds=6.12, conversation_held_seconds=6.12)


def failed_routing(letter: str = "f") -> RunRecord:
    asked = call("5", "routing", 0.0, 9.99, outcome="cancelled", **STOPPED)
    slow = replace(llm("failed", "stopped_by_policy", asked, "timeout"), seconds=9.99996)
    attempts = (NO_PHRASE, slow)
    failure: dict[str, Any] = {"outcome": "failed", "failure": "routing_failed"}
    failure["route"] = StepRecord("route", 0.0, 10.0)
    return run(
        letter,
        10.0,
        route_outcome="failed",
        route_attempts=attempts,
        **failure,
    )


def cancelled_conversation(letter: str = "1") -> RunRecord:
    stopped = call("6", "conversation", 1.11, 0.4, outcome="cancelled", **STOPPED)
    record = conversation(letter, outcome="cancelled", model_call=stopped)
    return replace(record, seconds=1.52, conversation_held_seconds=1.52)


def cancelled_routing(letter: str = "2") -> RunRecord:
    stopped = call("7", "routing", 0.0, 0.5, outcome="cancelled", **STOPPED)
    route = StepRecord("route", 0.0, 0.505)
    return run(letter, 0.51, outcome="cancelled", route=route, interrupted_route_calls=(stopped,))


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
    return VoiceTurnRecord(letter * 32, "donkey", started, 18.45, **(known | changes))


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


def as_recorded(record: RequestRecord) -> RequestRecord:
    """The voice pipeline always says that the language came from speech recognition."""
    if isinstance(record, RunRecord) and record.client_id == "donkey":
        return replace(record, request_language="en", request_language_source="speech_recognition")
    return record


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
        self.write(*(to_json(as_recorded(record), NAMES, datetime.now(UTC)) for record in records))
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
    workspace: OwnedWorkspace,
    browser: Browser,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: Any,
) -> AsyncGenerator[ExecutionPage]:
    monkeypatch.chdir(tmp_path)
    file = workspace.storage / "requests.jsonl"
    app = create_app(
        Settings(
            backend=BackendConfig(frontend_dir=FRONTEND),
            observability=ObservabilityConfig(jsonl=JsonlConfig(enabled=True)),
        ),
        workspace=workspace,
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
    # The state of the request itself, and the reason that the harness gave for it.
    reasons = {"d": "no skill can do this", "e": "the model cannot be reached"}
    for letter, harness, end in (("d", "unsupported", "unsupported"), ("e", "failed", "failed")):
        await view.open(letter)
        await expect(view.flow).to_contain_text("Playback")
        path = await view.path()
        assert dict(path)["Harness"] == harness
        assert path[-1] == ["No answer, and said so", end]
        box = view.steps.filter(has=view.page.get_by_text("Harness", exact=True))
        await expect(box).to_contain_text(reasons[letter])
        await expect(box).not_to_contain_text("Voice pipeline")


def ended_at_harness(outcome: Any = "failed") -> tuple[StageRecord, ...]:
    """As the voice pipeline records it: no synthesis, and the tone instead of an answer."""
    began = STAGES[2]
    return (*STAGES[:2], replace(began, outcome=outcome), StageRecord("tone", 9.0, 0.4))


DEADLINE = "the answer was not ready within 25 seconds"
TOO_LONG = "the answer was too long to be spoken"


@pytest.mark.parametrize(
    ("request_record", "failure", "harness", "result", "reason"),
    [
        (cancelled_conversation, "deadline", "cancelled", "Request cancelled", DEADLINE),
        (cancelled_routing, "deadline", "cancelled", "Request cancelled", DEADLINE),
        (conversation, "reply_too_long", "done", "Request completed", TOO_LONG),
    ],
    ids=["deadline", "deadline-while-routing", "too-long"],
)
async def test_voice_pipeline_that_ends_a_request_says_why(
    view: ExecutionPage,
    request_record: Any,
    failure: str,
    harness: str,
    result: str,
    reason: str,
) -> None:
    ended: dict[str, Any] = {
        "outcome": "failed",
        "failed_stage": "run",
        "failure": failure,
        "playback": "none",
        "failure_tone": "played",
        "response_seconds": None,
        "stages": ended_at_harness(),
    }
    await view.store(
        replace(request_record("7"), client_id=ClientId("donkey")), turns=[turn("7", **ended)]
    )
    await view.open("7")
    await expect(view.flow).to_contain_text("Failure tone")
    box = view.steps.filter(has=view.page.get_by_text("Harness", exact=True))
    # What became of the request, and what the voice pipeline made of it, are two things.
    await expect(box).to_contain_text(result)
    await expect(box).to_contain_text(f"Voice pipeline: Failed, {reason}")
    path = await view.path()
    assert dict(path)["Harness"] == harness
    assert path[-1] == ["Failed", "failed"]
    await expect(view.steps.last).to_contain_text("The voice turn ended at Harness")
    assert "Speech synthesis" not in dict(path)


@pytest.mark.parametrize("outcome", ["disconnected", "superseded", "stopped"])
async def test_harness_failure_is_not_blamed_on_the_voice_pipeline(
    view: ExecutionPage, outcome: str
) -> None:
    """The message about it was being played when the turn ended, so its outcome is another."""
    donkey: dict[str, Any] = {"client_id": ClientId("donkey")}
    ended: dict[str, Any] = {"outcome": outcome, "failed_stage": "run", "playback": "unconfirmed"}

    def stages(run_outcome: Any) -> tuple[StageRecord, ...]:
        played = replace(STAGES[4], outcome="interrupted")
        return (*STAGES[:2], replace(STAGES[2], outcome=run_outcome), STAGES[3], played)

    await view.store(
        replace(failed_conversation("e"), **donkey),
        unsupported("d", **donkey),
        turns=[
            turn("e", failure="model_unavailable", stages=stages("failed"), **ended),
            turn("d", failure="unsupported", stages=stages("rejected"), **ended),
        ],
    )
    for letter, result in (
        ("e", "Request failed · the model cannot be reached"),
        (
            "d",
            "Request completed without an answer · no skill can do this, "
            + "or no model is configured to answer",
        ),
    ):
        await view.open(letter)
        await expect(view.flow).to_contain_text("Playback")
        box = view.steps.filter(has=view.page.get_by_text("Harness", exact=True))
        await expect(box.locator(".flow-result")).to_have_text(result)
        # It went on after the harness, so it did not end there.
        await expect(view.steps.last).not_to_contain_text("Harness")
        # How the turn ended is another fact than that there was no answer.
        path = await view.path()
        assert dict(path)["Harness"] == ("failed" if letter == "e" else "unsupported")
        assert path[-1][1] == "cancelled"


@pytest.mark.parametrize(
    ("stage", "recorded", "name"),
    [("stt", 1, "Speech recognition"), ("run", 2, "Harness"), ("tts", 3, "Speech synthesis")],
)
async def test_turn_that_got_stuck_says_where(
    view: ExecutionPage, stage: Any, recorded: int, name: str
) -> None:
    """A stage that never ended is not among the recorded ones."""
    stuck: dict[str, Any] = {
        "outcome": "stopped",
        "failed_stage": stage,
        "failure": "nexus_stopped",
        "cleanup_unknown": True,
        "playback": "none",
        "response_seconds": None,
        "stages": STAGES[:recorded],
    }
    request = replace(conversation("7"), client_id=ClientId("donkey"))
    await view.store(request, turns=[turn("7", **stuck)])
    await view.open("7")
    await expect(view.flow).to_contain_text("Listening")
    await expect(view.steps.last).to_contain_text(f"The voice turn ended at {name}")
    await expect(view.steps.last).to_contain_text("Whether its work has ended is not known")


async def test_spoken_reason_is_the_one_of_the_harness_in_older_records(
    view: ExecutionPage,
) -> None:
    """Only the voice turn says that there was no answer, because the request does not."""
    said: dict[str, Any] = {
        "outcome": "failure_spoken",
        "failed_stage": "run",
        "failure": "unsupported",
        "stages": tuple(replace(s, outcome="rejected") if s.name == "run" else s for s in STAGES),
    }
    request = replace(unsupported("d"), client_id=ClientId("donkey"), response=None)
    await view.store(request, turns=[turn("d", **said)])
    await view.open("d")
    await expect(view.flow).to_contain_text("Playback")
    box = view.steps.filter(has=view.page.get_by_text("Harness", exact=True))
    await expect(box.locator(".flow-result")).to_have_text(
        "Request completed · no skill can do this, or no model is configured to answer"
    )


async def test_missing_reason_of_the_voice_pipeline_is_not_invented(view: ExecutionPage) -> None:
    donkey: dict[str, Any] = {"client_id": ClientId("donkey")}
    ended: dict[str, Any] = {"outcome": "failed", "playback": "none", "response_seconds": None}
    superseded = ended | {"outcome": "superseded", "failed_stage": "run"}
    await view.store(
        conversation("7", **donkey),
        replace(cancelled_conversation("8"), **donkey),
        conversation("9", outcome=None, **donkey),
        replace(failed_conversation("e"), **donkey),
        turns=[
            turn("7", stages=ended_at_harness(), **ended),
            turn("8", stages=ended_at_harness("interrupted")[:-1], **superseded),
            turn("9", stages=ended_at_harness(), **ended),
            # The speech was late too, so the only reason that is stored belongs to that.
            turn(
                "e",
                stages=(*ended_at_harness()[:-1], replace(STAGES[3], outcome="failed")),
                failed_stage="tts",
                failure="deadline",
                **ended,
            ),
        ],
    )
    box = view.steps.filter(has=view.page.get_by_text("Harness", exact=True))
    for letter, text in (
        ("7", "Request completed · Voice pipeline: Failed, reason not recorded"),
        ("8", "Request cancelled · Voice pipeline: Interrupted"),
        ("9", "Request outcome not recorded · Voice pipeline: Failed, reason not recorded"),
        ("e", "Request failed"),
    ):
        await view.open(letter)
        await expect(view.flow).to_contain_text("Listening")
        await expect(box.locator(".flow-result")).to_have_text(text)
        assert DEADLINE not in await box.inner_text()
        if letter == "8":
            assert "Failed" not in await view.flow.inner_text()
    synthesis = view.steps.filter(has=view.page.get_by_text("Speech synthesis", exact=True))
    await expect(synthesis).to_contain_text(DEADLINE)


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


PROGRAM: dict[str, Any] = {"client_id": ClientId("my-program")}


@pytest.mark.parametrize("name", ["Execution", "Performance"])
@pytest.mark.parametrize(
    "language",
    [{}, {"request_language": "en", "request_language_source": "client"}],
    ids=["no-language", "with-language"],
)
async def test_request_of_a_program_has_no_voice_turn(
    view: ExecutionPage, name: str, language: dict[str, Any]
) -> None:
    await view.store(conversation("c", **PROGRAM, **language))
    await view.open("c")
    await view.show(name)
    await expect(view.detail).to_contain_text("LLMRouter")
    await view.page.wait_for_timeout(300)
    await expect(view.detail.locator(".flow-status:visible")).to_have_count(0)
    text = (await view.detail.inner_text()).lower()
    assert "voice" not in text
    assert not [url for url in view.asked if "/api/voice/turns?run=" in url]


async def test_older_request_of_unknown_origin_is_neither_explained_nor_lost(
    view: ExecutionPage,
) -> None:
    """Before the source of the language was recorded, nothing said how a request came in."""
    old: list[Any] = [
        to_json(conversation(letter, client_id=ClientId(client)), NAMES, datetime.now(UTC))
        for letter, client in (("c", "donkey"), ("a", "my-program"))
    ]
    for record in old:
        del record["language"]
    view.write(*old)
    await view.store(turns=[turn("c")])
    await view.open("c")
    await expect(view.flow).to_contain_text("Playback")
    async with view.page.expect_response("**/api/voice/turns?run=*"):
        await view.open("a")
    await view.page.wait_for_timeout(300)
    await expect(view.detail.locator(".flow-status:visible")).to_have_count(0)
    assert "voice" not in (await view.detail.inner_text()).lower()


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
        await stored.get_by_role("tab", name="Execution").click()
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
    await expect(tabs).to_have_text(["Diagnostics", "Execution", "Performance", "Usage & Cost"])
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
    await expect(panel).to_contain_text("Distribution of measured time")
    await view.page.keyboard.press("ArrowRight")
    await expect(panel).to_contain_text("Input tokens")
    await view.page.keyboard.press("ArrowRight")
    await expect(diagnostics).to_be_focused()
    # A view that was left is still there, and not made or asked for again.
    await view.show("Execution")
    await expect(view.flow).to_have_count(1)
    # Once for each view that shows it.
    assert len([url for url in view.asked if "run=" in url]) == 3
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


# Performance

MEASURE = """async (run) => {
  const { measure } = await import("/js/activity/timing.js");
  const { requests } = await (await fetch("/api/activity")).json();
  const { turns } = await (await fetch(`/api/voice/turns?run=${run}`)).json();
  const { record } = requests.find(({ record }) => record.run_id === run);
  return measure(record, turns[0]?.record ?? null);
}"""


async def measured(view: ExecutionPage, letter: str) -> Any:
    return await view.page.evaluate(MEASURE, letter * 32)


async def open_performance(view: ExecutionPage, letter: str) -> Locator:
    await view.page.locator(f'#activity-rows tr[data-key^="{letter * 8}"]').click()
    await view.show("Performance")
    return view.detail.get_by_role("tabpanel", name="Performance")


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (deterministic("a"), {"route": 0.0001, "skill": 0.0003, "other": 0.0002}),
        (translation("a"), {"route": 0.01, "skill": 0.01, "model": 1.35, "other": 0.01}),
        (conversation("a"), {"route": 0.01, "model": 1.797, "other": 0.013}),
        (unsupported("a"), {"route": 0.01, "model": 1.1, "other": 0.01}),
        (failed_conversation("a"), {"route": 0.01, "model": 6.1, "other": 0.01}),
        (failed_routing("a"), {"route": 0.01, "model": 9.99}),
        (cancelled_conversation("a"), {"route": 0.01, "model": 1.5, "other": 0.01}),
        (cancelled_routing("a"), {"route": 0.005, "model": 0.5, "other": 0.005}),
    ],
    ids=[
        "deterministic",
        "translation",
        "conversation",
        "unsupported",
        "failed conversation",
        "failed routing",
        "cancelled conversation",
        "cancelled routing",
    ],
)
async def test_distribution_is_the_whole_and_counts_nothing_twice(
    view: ExecutionPage, record: RunRecord, expected: dict[str, float]
) -> None:
    await view.store(record)
    timing = await measured(view, "a")
    parts = {part["kind"]: part["seconds"] for part in timing["distribution"]["parts"]}
    significant = {kind: value for kind, value in parts.items() if value > 0.00006}
    assert significant == pytest.approx(expected, abs=0.00006)
    assert sum(parts.values()) == pytest.approx(record.seconds)
    panel = await open_performance(view, "a")
    # The bar is filled, also if the request took less than a millisecond.
    widths = await panel.locator(".distribution").evaluate(
        "e => [e.clientWidth, [...e.children].reduce((sum, x) => sum + x.offsetWidth + 2, -2)]"
    )
    assert widths[1] == pytest.approx(widths[0], abs=len(parts) + 1)
    await expect(panel).not_to_contain_text("Listening")
    await expect(panel).not_to_contain_text("Whole turn")


async def test_performance_of_a_voice_turn(view: ExecutionPage) -> None:
    await view.store(conversation("c", client_id=ClientId("donkey")), turns=[turn("c")])
    timing = await measured(view, "c")
    parts = {part["kind"]: part["seconds"] for part in timing["distribution"]["parts"]}
    assert sum(parts.values()) == pytest.approx(18.45)
    assert parts["model"] == pytest.approx(1.1 + 0.697)
    # What a stage does not cover, and what the harness did beside routing and the model.
    assert parts["other"] == pytest.approx(0.02 + 0.023)

    panel = await open_performance(view, "c")
    summary = panel.locator(".timing-summary > div")
    await expect(summary).to_have_count(3)
    for place, texts in enumerate(
        (("Whole turn", "18.45 s"), ("Response latency", "5.99 s"), ("in the harness", "1.82 s"))
    ):
        for text in texts:
            await expect(summary.nth(place)).to_contain_text(text)
    await expect(summary.nth(1)).to_contain_text("not until it was heard")
    bars = panel.locator("section", has_text="Duration of each stage").get_by_role("listitem")
    names = [name.split("\n")[0] for name in await bars.all_inner_texts()]
    assert names == [
        "Listening",
        "Speech recognition",
        "Routing",
        "Conversation inference",
        "Speech synthesis",
        "Playback",
    ]
    rows = panel.locator(".waterfall > li")
    found = await rows.evaluate_all(
        "all => all.map(e => [e.querySelector('span span').textContent, e.dataset.depth, e.dataset.basis])"
    )
    assert found == [
        ["Listening", "0", "measured"],
        ["Speech recognition", "0", "measured"],
        ["Harness", "0", "measured"],
        # Nobody recorded when exactly the request began within its stage.
        ["Routing", "1", "approximate"],
        ["PhraseRouter", "2", "approximate"],
        ["LLMRouter", "2", "approximate"],
        [f"Model call · {MODEL}", "3", "approximate"],
        ["Conversation inference", "1", "approximate"],
        ["Speech synthesis", "0", "measured"],
        ["Playback", "0", "measured"],
    ]
    await expect(rows.nth(7)).to_contain_text("from 8.06 s, approximate")
    await expect(panel.locator(".waterfall-legend")).to_contain_text("Approximate")
    await expect(panel.locator(".waterfall-legend")).not_to_contain_text("Calculated")
    assert not [url for url in view.asked if "/api/inference" in url or "/turns/" in url]


async def test_starts_of_routers_are_calculated(view: ExecutionPage) -> None:
    await view.store(translation("b"))
    rows = (await measured(view, "b"))["rows"]
    found = [(row["label"], row["basis"], round(row["start"], 3)) for row in rows]
    assert found == [
        ("Routing", "measured", 0),
        ("PhraseRouter", "calculated", 0),
        ("LLMRouter", "calculated", 0),
        (f"Model call · {MODEL}", "calculated", 0),
        ("TranslationSkill", "measured", 1.11),
        (f"Model call · {MODEL}", "measured", 1.112),
    ]


async def test_a_router_begins_when_the_last_one_has_ended(view: ExecutionPage) -> None:
    first = replace(NO_PHRASE, seconds=0.3)
    second = replace(
        llm("no_match", "chain_ended"), seconds=0.8, model_call=replace(ASKED, seconds=0.7)
    )
    await view.store(conversation("c", route_attempts=(first, second)))
    rows = (await measured(view, "c"))["rows"]
    assert [round(row["start"], 3) for row in rows] == [0, 0, 0.3, 0.3, 1.11]


async def test_a_slow_client_does_not_look_like_a_slow_model(view: ExecutionPage) -> None:
    slow = call("3", "conversation", 1.11, 2.7, delivery_seconds=2.0)
    record = replace(conversation("c", model_call=slow), seconds=3.9)
    await view.store(record, replace(record, run_id=RunId("d" * 32), client_id=ClientId("donkey")))
    parts = {p["kind"]: p["seconds"] for p in (await measured(view, "c"))["distribution"]["parts"]}
    assert (parts["held"], parts["model"]) == pytest.approx((2.0, 1.8))
    panel = await open_performance(view, "c")
    await expect(panel).to_contain_text("Answer held by the client")
    # For a device, the consumer is Nexus itself.
    parts = {p["kind"] for p in (await measured(view, "d"))["distribution"]["parts"]}
    assert "held" not in parts


@pytest.mark.parametrize("case", ["request", "children", "stage"])
async def test_times_that_do_not_fit_are_not_combined(view: ExecutionPage, case: str) -> None:
    request = conversation("c", client_id=ClientId("donkey"))
    voice = turn("c")
    if case == "request":
        request = replace(request, seconds=2.5)
    elif case == "children":
        request = replace(request, route=StepRecord("route", 0.0, 0.5))
    else:
        voice = replace(voice, stages=tuple(s for s in STAGES if s.name != "run"))
    await view.store(request, turns=[voice])
    panel = await open_performance(view, "c")
    await expect(panel).to_contain_text("do not fit together, so neither")
    await expect(panel.locator(".distribution, .waterfall")).to_have_count(0)
    # The durations by themselves are still right.
    await expect(panel).to_contain_text("Conversation inference")
    await expect(panel).to_contain_text("7.39 s")


async def test_small_differences_of_clocks_are_accepted(view: ExecutionPage) -> None:
    request = replace(conversation("c", client_id=ClientId("donkey")), seconds=1.87)
    await view.store(request, turns=[turn("c")])
    timing = await measured(view, "c")
    assert timing["isConsistent"] is True
    # The parts come from the turn and its stages, so they are the whole all the same.
    parts = timing["distribution"]["parts"]
    assert sum(part["seconds"] for part in parts) == pytest.approx(18.45)


def short(route: float, skill: float, whole: float) -> RunRecord:
    attempt = RouteAttempt("phrases", "selected", route, "stopped_selected")
    steps: dict[str, Any] = {
        "route": StepRecord("route", 0.0, route),
        "route_attempts": (attempt,),
        "skill": StepRecord("datetime", route, skill),
    }
    return replace(deterministic("a", **steps), seconds=whole)


async def test_parts_that_are_longer_than_the_whole_are_not_distributed(
    view: ExecutionPage,
) -> None:
    """The difference is within the tolerance of the clocks, but more than the request took."""
    await view.store(short(0.01, 0.025, 0.02))
    timing = await measured(view, "a")
    assert timing["isConsistent"] is True
    assert timing["distribution"] is None
    # Nothing is adjusted, and the other parts of the view stay.
    assert [row["seconds"] for row in timing["rows"]] == [0.01, 0.01, 0.025]
    panel = await open_performance(view, "a")
    await expect(panel.locator(".distribution")).to_have_count(0)
    await expect(panel).to_contain_text("longer than the whole, so no distribution is drawn")
    await expect(panel.locator(".waterfall")).to_have_count(1)
    for text in ("20 ms", "10 ms", "25 ms"):
        await expect(panel).to_contain_text(text)


@pytest.mark.parametrize("scale", [0.0001, 0.001, 0.01])
async def test_short_requests_that_fit_are_distributed(view: ExecutionPage, scale: float) -> None:
    # Floating point: 0.1 + 0.2 is more than 0.3.
    await view.store(short(0.1 * scale, 0.2 * scale, 0.3 * scale))
    timing = await measured(view, "a")
    parts = timing["distribution"]["parts"]
    assert sum(part["seconds"] for part in parts) == pytest.approx(0.3 * scale)
    panel = await open_performance(view, "a")
    await expect(panel.locator(".distribution")).to_have_count(1)


async def test_missing_times_are_not_zero(view: ExecutionPage) -> None:
    now = datetime.now(UTC)
    whole: Any = to_json(conversation("a"), NAMES, now)
    whole["measured_by_nexus"]["seconds"] = None
    part: Any = to_json(deterministic("b"), NAMES, now)
    part["measured_by_nexus"]["skill"]["seconds"] = None
    old: Any = to_json(conversation("c"), NAMES, now)
    for name in ("outcome", "attempts", "interrupted_model_calls"):
        del old["measured_by_nexus"]["route"][name]
    view.write(whole, part, old)
    await view.store()
    panel = await open_performance(view, "a")
    await expect(panel).to_contain_text("The whole duration is not recorded, so neither")
    await expect(panel.locator(".timing-summary")).to_contain_text("—")
    panel = await open_performance(view, "b")
    await expect(panel).to_contain_text("Not recorded, so its time is in the part around it: Date")
    # Nothing is known about routers, and nothing is made up.
    rows = (await measured(view, "c"))["rows"]
    assert [row["label"] for row in rows] == ["Routing", "Conversation inference"]


async def test_reported_times_stay_apart(view: ExecutionPage) -> None:
    doubtful = call("3", "conversation", 1.11, 0.697, report_verified=False)
    await view.store(conversation("c", model_call=doubtful), cancelled_routing("d"), REFUSED)
    panel = await open_performance(view, "c")
    reports = panel.locator(".reports")
    await expect(reports).to_contain_text("not measured by Nexus")
    await expect(reports.locator("h4")).to_have_text(["LLMRouter", "Conversation"])
    await expect(reports.locator("dl").first).to_contain_text("ReportVerified")
    await expect(reports.locator("dl").last).to_contain_text("ReportNot verified")
    await expect(reports.locator(".bar")).to_have_count(0)
    panel = await open_performance(view, "d")
    # An interrupted call has a duration, and no position.
    interrupted = panel.locator(".waterfall > li", has_text="Model call")
    await expect(interrupted).to_contain_text("position not recorded")
    await expect(interrupted.locator(".bar")).to_have_count(0)
    await expect(panel).to_contain_text("The service reported no times")
    await view.page.locator("#activity-rows tr", has_text="Refused").click()
    await view.show("Performance")
    await expect(view.detail).to_contain_text("refused before it ran, so nothing was measured")


async def test_performance_says_if_the_turn_is_missing(view: ExecutionPage) -> None:
    await view.store(conversation("c", client_id=ClientId("donkey")))
    panel = await open_performance(view, "c")
    await expect(panel).to_contain_text("No voice turn is stored for this request from donkey")
    await expect(panel).to_contain_text("Conversation inference")
    await view.store(turns=[turn("c")])
    await panel.get_by_role("button", name="Look again").click()
    await expect(panel).to_contain_text("Whole turn")


@pytest.mark.parametrize("view", [1600, 390, 320], indirect=True)
async def test_performance_fits_its_place(view: ExecutionPage) -> None:
    await view.store(translation("c", client_id=ClientId("donkey")), turns=[turn("c")])
    panel = await open_performance(view, "c")
    await expect(panel).to_contain_text("Whole turn")
    assert await view.detail.evaluate("e => e.scrollWidth <= e.clientWidth")
    body = view.detail.locator("#detail-body")
    assert await body.evaluate("e => e.scrollWidth <= e.clientWidth")
    # No bar leaves its track, and no text covers another.
    assert await panel.evaluate(
        """e => [...e.querySelectorAll(".track .bar")].every(bar => {
          const [b, t] = [bar, bar.parentElement].map(x => x.getBoundingClientRect());
          return b.left >= t.left - 1 && b.right <= t.right + 4;
        }) && [...e.querySelectorAll(".waterfall li")].every(row => {
          const [name, value] = row.children;
          return name.getBoundingClientRect().right <= value.getBoundingClientRect().left + 1;
        })"""
    )


# Several calls, as the agent loop makes them


def tool(
    letter: str, asked_by: str, offset: float | None, seconds: float | None, **more: Any
) -> ToolCallRecord:
    known: dict[str, Any] = {"name": "web__search", "outcome": "completed"}
    return ToolCallRecord(
        call_id=letter * 32,
        requested_by=asked_by * 32,
        offset_seconds=offset,
        seconds=seconds,
        **(known | more),
    )


def searched(letter: str = "3", **changes: Any) -> RunRecord:
    """Two model calls, and between them a search and one that was not allowed any more."""
    known: dict[str, Any] = {
        "route_outcome": "no_match",
        "route_attempts": (NO_PHRASE, llm("no_match", "chain_ended")),
        "earlier_model_calls": (call("3", "conversation", 1.11, 1.0, first_text_seconds=None),),
        "tool_calls": (
            tool("8", "3", 2.2, 0.8, result_sent_to="4" * 32),
            tool("9", "3", None, None, outcome="not_executed", reason="limit_reached"),
        ),
        "model_call": call("4", "conversation", 3.1, 0.8),
    }
    return run(letter, 4.0, **(known | changes))


SEARCHED = [
    ("Browser request", "start"),
    ("PhraseRouter", "unmatched"),
    ("LLMRouter", "done"),
    ("General question", "decision"),
    ("Model call 1", "done"),
    ("Tool call 1 · web__search", "done"),
    ("Tool call 2 · web__search", "unmatched"),
    ("Model call 2", "done"),
    ("Answered", "done"),
]


async def steps_of(view: ExecutionPage) -> list[tuple[str, str]]:
    return [(name, state) for name, state in await view.path()]


async def test_calls_are_a_flat_sequence(view: ExecutionPage) -> None:
    await view.store(searched())
    await view.open("3")
    assert await steps_of(view) == SEARCHED
    await expect(view.flow.locator(".flow")).to_have_count(0)
    asking, search, refused, answering = (view.steps.nth(index) for index in range(4, 8))
    await expect(asking).to_contain_text("Asked for web__search, web__search")
    await expect(search).to_contain_text("800 ms")
    await expect(refused).to_contain_text("Not started · No further call was allowed")
    await expect(refused.locator(".flow-time")).to_have_count(0)
    await expect(answering).to_contain_text("Wrote the answer")


@pytest.mark.parametrize("name", ["Model call 1", "Tool call 1 · web__search", "Model call 2"])
async def test_each_call_leads_to_its_diagnostics(view: ExecutionPage, name: str) -> None:
    await view.store(searched())
    await view.open("3")
    await view.detail.get_by_role("button", name=f"Show {name} in Diagnostics").click()
    await expect(view.detail.get_by_role("tab", name="Diagnostics")).to_have_attribute(
        "aria-selected", "true"
    )
    focused = view.page.locator(":focus")
    await expect(focused).to_contain_text(name, ignore_case=True)


async def test_calls_of_a_voice_turn_stay_within_the_harness(view: ExecutionPage) -> None:
    stages = (
        StageRecord("listening", 0.0, 2.0),
        StageRecord("stt", 2.0, 1.0),
        StageRecord("run", 3.0, 4.05),
        StageRecord("tts", 7.05, 1.0),
        StageRecord("playback", 8.05, 2.0),
    )
    record = replace(searched(), client_id=ClientId("donkey"))
    await view.store(record, turns=[replace(turn("3", stages=stages), seconds=10.1)])
    await view.open("3")
    await expect(view.flow).to_contain_text("Playback")
    within = view.detail.get_by_role("list", name="Within Harness")
    names = await within.locator(".flow-node strong").all_text_contents()
    assert names == [name for name, _ in SEARCHED[1:-1]]
    found = await measured(view, "3")
    assert found["isConsistent"]
    parts = {part["kind"]: part["seconds"] for part in found["distribution"]["parts"]}
    assert parts["tool"] == pytest.approx(0.8)
    assert sum(parts.values()) == pytest.approx(10.1)


async def test_attempts_at_a_busy_model_are_one_group(view: ExecutionPage) -> None:
    def busy(letter: str, offset: float) -> ModelCallRecord:
        return call(
            letter, "conversation", offset, 0.01, outcome="busy", first_text_seconds=None, **STOPPED
        )

    asking = searched().earlier_model_calls or ()
    attempts = (busy("a", 3.01), busy("b", 3.27), busy("c", 3.53))
    answering = call("4", "conversation", 3.8, 0.2)
    await view.store(searched(earlier_model_calls=(*asking, *attempts), model_call=answering))
    await view.open("3")
    names = [name for name, _ in await steps_of(view)]
    assert names[4:] == [
        "Model call 1",
        "Tool call 1 · web__search",
        "Tool call 2 · web__search",
        "Model busy",
        "Model call 5",
        "Answered",
    ]
    group = view.steps.nth(7)
    await expect(group).to_contain_text("3 attempts")
    # How long it waited is not recorded, so no time is given for the group.
    await expect(group.locator(".flow-time")).to_have_count(0)
    await expect(group.get_by_role("button")).to_have_count(0)
    await group.locator("summary").click()
    await expect(group.get_by_role("button")).to_have_count(3)
    await expect(group).to_contain_text("Model call 3 · 10 ms")
    await view.show("Performance")
    panel = view.detail.get_by_role("tabpanel", name="Performance")
    await expect(panel.get_by_text("Model busy · 3 attempts")).to_have_count(2)
    found = await measured(view, "3")
    parts = {part["kind"]: part["seconds"] for part in found["distribution"]["parts"]}
    assert parts["model"] == pytest.approx(1.1 + 1.0 + 0.03 + 0.2)


async def test_one_busy_attempt_is_no_group(view: ExecutionPage) -> None:
    last = call("4", "conversation", 3.1, 0.01, outcome="busy", first_text_seconds=None, **STOPPED)
    await view.store(searched(model_call=last, outcome="failed", failure="model_busy"))
    await view.open("3")
    assert (await steps_of(view))[-2:] == [("Model call 2", "failed"), ("Failed", "failed")]
    await expect(view.steps.last).to_contain_text("Ended at Model call 2")


async def test_request_cancelled_during_a_tool(view: ExecutionPage) -> None:
    await view.store(
        searched(
            earlier_model_calls=(),
            model_call=call("3", "conversation", 1.11, 1.0, first_text_seconds=None),
            tool_calls=(tool("8", "3", 2.2, 0.5, outcome="unknown", reason="cancelled"),),
            outcome="cancelled",
        )
    )
    await view.open("3")
    name = "Tool call 1 · web__search"
    assert (await steps_of(view))[-2:] == [(name, "cancelled"), ("Cancelled", "cancelled")]
    await expect(view.steps.nth(-2)).to_contain_text("Not known whether it was executed")
    await expect(view.steps.last).to_contain_text(f"Ended at {name}")
    stages = {stage["label"]: stage["seconds"] for stage in (await measured(view, "3"))["stages"]}
    assert stages[name] == pytest.approx(0.5)


async def test_performance_has_a_bar_for_each_call_that_began(view: ExecutionPage) -> None:
    await view.store(searched())
    panel = await open_performance(view, "3")
    found = await measured(view, "3")
    assert [(stage["label"], stage["seconds"]) for stage in found["stages"]] == [
        ("Routing", 1.11),
        ("Model call 1", 1.0),
        ("Tool call 1 · web__search", 0.8),
        ("Model call 2", 0.8),
    ]
    parts = {part["kind"]: part["seconds"] for part in found["distribution"]["parts"]}
    assert parts["tool"] == pytest.approx(0.8)
    assert parts["model"] == pytest.approx(1.1 + 1.0 + 0.8)
    assert sum(parts.values()) == pytest.approx(4.0)
    missing = panel.locator("section", has_text="Tool calls that did not start")
    await expect(missing).to_contain_text("Tool call 2 · web__search")
    await expect(missing).to_contain_text("No further call was allowed for this request")
    # The moment of the first answer text lies within the second call.
    await expect(panel.locator(".waterfall .marker")).to_have_count(1)
    await expect(panel.locator(".waterfall li", has=view.page.locator(".marker"))).to_contain_text(
        "Model call 2"
    )
    for name in ("LLMRouter", "Model call 1", "Model call 2"):
        await expect(panel.locator(".reports h4", has_text=name)).to_have_count(1)


async def test_failed_tool_keeps_its_time(view: ExecutionPage) -> None:
    failed = tool("8", "3", 2.2, 0.8, outcome="failed", reason="timeout")
    await view.store(searched(tool_calls=(failed,)))
    await view.open("3")
    assert ("Tool call 1 · web__search", "failed") in await steps_of(view)
    await expect(view.steps.nth(5)).to_contain_text("It took too long")
    found = await measured(view, "3")
    assert ("Tool call 1 · web__search", 0.8) in [
        (s["label"], s["seconds"]) for s in found["stages"]
    ]
    assert found["notStarted"] == []


@pytest.mark.parametrize("view", [390], indirect=True)
@pytest.mark.parametrize("tab", ["Execution", "Performance"])
async def test_several_calls_fit_on_a_phone(view: ExecutionPage, tab: str) -> None:
    await view.store(searched())
    await view.open("3")
    await view.show(tab)
    assert await view.page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    panel = view.detail.get_by_role("tabpanel", name=tab)
    assert await panel.evaluate("e => e.scrollWidth <= e.clientWidth + 1")


# Tool preparation


def prepared(
    letter: str = "4", outcome: Any = "completed", offered: int | None = 1, **more: Any
) -> RunRecord:
    """One model call, after 0.5 s in which Nexus found out which tools there are."""
    found = ToolPreparationRecord(1.11, 0.5, outcome, offered)
    known: dict[str, Any] = {
        "model_call": call("3", "conversation", 1.61, 0.2),
        "tool_preparation": found,
    }
    return conversation(letter, **(known | more))


@pytest.mark.parametrize(
    ("outcome", "offered", "state", "text"),
    [
        ("completed", 1, "done", "1 tool offered"),
        ("completed", 0, "done", "No tools offered"),
        ("timeout", None, "failed", "the request went on without tools"),
        ("failed", None, "failed", "the request went on without tools"),
    ],
)
async def test_tool_preparation_is_a_step(
    view: ExecutionPage, outcome: str, offered: int | None, state: str, text: str
) -> None:
    await view.store(prepared(outcome=outcome, offered=offered))
    await view.open("4")
    assert (await steps_of(view))[3:] == [
        ("General question", "decision"),
        ("Tool preparation", state),
        ("Conversation model", "done"),
        ("Answered", "done"),
    ]
    await expect(view.steps.nth(4)).to_contain_text(text)
    await expect(view.steps.nth(4)).to_contain_text("500 ms")
    await view.detail.get_by_role("button", name="Show Tool preparation in Diagnostics").click()
    section = view.detail.get_by_role("region", name="Tool preparation")
    await expect(section).to_contain_text(text)
    await expect(section).to_contain_text("may only have led to fewer tools")


async def test_tool_preparation_is_shown_however_short_it_was(view: ExecutionPage) -> None:
    found = ToolPreparationRecord(1.11, 0.00002, "completed", 0)
    await view.store(prepared(tool_preparation=found))
    await view.open("4")
    await expect(view.steps.nth(4)).to_contain_text("< 1 ms")
    await view.show("Performance")
    panel = view.detail.get_by_role("tabpanel", name="Performance")
    await expect(panel.locator(".waterfall")).to_contain_text("Tool preparation")


async def test_request_cancelled_during_tool_preparation(view: ExecutionPage) -> None:
    record = prepared(outcome="cancelled", offered=None, model_call=None)
    ended: dict[str, Any] = {"seconds": 1.61, "conversation_held_seconds": 1.61}
    await view.store(replace(record, outcome="cancelled", response=None, **ended))
    await view.open("4")
    assert (await steps_of(view))[-2:] == [
        ("Tool preparation", "cancelled"),
        ("Cancelled", "cancelled"),
    ]
    await expect(view.steps.last).to_contain_text("Ended at Tool preparation")


async def test_tool_preparation_has_its_own_part_of_the_time(view: ExecutionPage) -> None:
    await view.store(prepared())
    result = await measured(view, "4")
    assert [(stage["label"], stage["seconds"]) for stage in result["stages"]] == [
        ("Routing", 1.11),
        ("Tool preparation", 0.5),
        ("Conversation inference", 0.2),
    ]
    shares = {part["kind"]: part["seconds"] for part in result["distribution"]["parts"]}
    assert shares["preparation"] == pytest.approx(0.5)
    assert "tool" not in shares
    assert sum(shares.values()) == pytest.approx(1.82)


async def test_earlier_records_have_no_tool_preparation(view: ExecutionPage) -> None:
    stored = to_json(as_recorded(conversation()), NAMES, datetime.now(UTC))
    measurements: Any = stored["measured_by_nexus"]
    del measurements["tool_preparation"]
    view.write(stored)
    await view.page.locator("#activity-refresh").click()
    await view.open("c")
    await expect(view.detail).not_to_contain_text("Tool preparation")
    for name in ("Diagnostics", "Performance"):
        await view.show(name)
        await expect(view.detail).not_to_contain_text("Tool preparation")
