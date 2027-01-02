"""Stored voice turns on the activity page, with a real backend, store and files."""

import csv
import io
import json
from collections.abc import AsyncGenerator, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from conftest import FRONTEND
from fixtures.records import RUN
from fixtures.satellite import device_config
from fixtures.server import serving
from playwright.async_api import Browser, Locator, Page, expect
from test_voice_trace import WORDS, record

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import BackendConfig, JsonlConfig, ObservabilityConfig, Settings
from hic_svnt_nexus.core.events import DeviceControlEvent
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.core.workspace import OwnedWorkspace
from hic_svnt_nexus.harness.context import RunId
from hic_svnt_nexus.observability import diagnostics as module
from hic_svnt_nexus.observability.diagnostics import DiagnosticsPolicy
from hic_svnt_nexus.observability.jsonl import to_json
from hic_svnt_nexus.voice.content import TextName, TurnProgress
from hic_svnt_nexus.voice.models import StageRecord, VoiceTurnRecord
from hic_svnt_nexus.voice.speech import LanguageProbabilities

pytestmark = pytest.mark.asyncio(loop_scope="session")

ON = DiagnosticsPolicy(enabled=True)
SLOW = {"end_silence": 0.8, "languages": ["en"]}
FAST = {"end_silence": 0.4, "languages": ["en"]}
REJECTED: dict[str, Any] = {
    "outcome": "not_understood",
    "failed_stage": "stt",
    "failure": "language_uncertain",
    "language_probability": 0.62,
    "run_id": None,
    "stages": (StageRecord("listening", 0, 3.2), StageRecord("stt", 3.2, 0.6, "rejected")),
}


def unused() -> TurnProgress:
    raise AssertionError


@dataclass
class HistoryPage:
    page: Page
    runtime: NexusRuntime

    @property
    def turns(self) -> Locator:
        return self.page.locator("#history-turns details")

    async def add(self, *turns: VoiceTurnRecord, texts: Iterable[TextName] = ()) -> None:
        for turn in turns:
            stored = self.runtime.diagnostics.begin(unused)
            assert stored is not None
            for name in texts or ("transcript",):
                stored.note(name, "en" if name == "detected_language" else f"{WORDS} ({name})")
            stored.finish(turn)
        await self.runtime.diagnostics.settle()

    async def refresh(self) -> None:
        await self.page.locator("#activity-refresh").click()


@pytest_asyncio.fixture(loop_scope="session")
async def view(
    workspace: OwnedWorkspace, browser: Browser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[HistoryPage]:
    monkeypatch.chdir(tmp_path)
    settings = Settings(
        backend=BackendConfig(frontend_dir=FRONTEND),
        devices=(device_config(1),),
        observability=ObservabilityConfig(jsonl=JsonlConfig(enabled=True)),
    )
    app = create_app(settings, workspace=workspace)
    runtime: NexusRuntime = app.state.runtime
    async with serving(app) as url:
        context = await browser.new_context(viewport={"width": 1280, "height": 900})
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto(f"{url}/#activity")
        await expect(page.locator("#history-hint")).to_contain_text("Nothing is stored")
        yield HistoryPage(page, runtime)
        await context.close()
        assert not errors


async def test_a_turn_explains_itself_when_it_is_opened(view: HistoryPage) -> None:
    view.runtime.diagnostics.configure(ON)
    texts: tuple[TextName, ...] = ("transcript", "detected_language", "submitted", "reply")
    await view.add(record(1, settings=SLOW, response_seconds=2.0, speech_share=0.5), texts=texts)
    # Appears by itself, and without what was said.
    await expect(view.turns).to_have_count(1, timeout=8000)
    await expect(view.page.locator("#history-count")).to_have_text("1 turn")
    assert WORDS not in await view.page.content()
    turn = view.turns.first
    await turn.locator("summary").click()
    for text in (
        f"“{WORDS} (transcript)”",
        f"Submitted: “{WORDS} (submitted)”",
        f"“{WORDS} (reply)”",
        "Skill datetime",
        "50% of the audio was taken for speech",
        "English, 97% sure, 85% needed",
        "End of request after",
        "Start of Nexus",
    ):
        await expect(turn).to_contain_text(text)
    await turn.locator("summary").click()
    await expect(turn.locator(".voice-stages")).to_have_count(0)
    assert WORDS not in await view.page.content()


@pytest.mark.parametrize("width", [1280, 390])
async def test_a_turn_has_its_details_and_its_flowchart_apart(
    view: HistoryPage, width: int
) -> None:
    await view.page.set_viewport_size({"width": width, "height": 900})
    view.runtime.diagnostics.configure(ON)
    await view.add(record(1, settings=SLOW), record(2, settings=SLOW))
    await expect(view.turns).to_have_count(2, timeout=8000)
    first, second = view.turns.nth(0), view.turns.nth(1)
    for turn in (first, second):
        await turn.locator("summary").click()
        # Its details move whatever is below.
        await expect(turn.locator(".voice-stages")).to_be_visible()
    tabs = first.get_by_role("tab")
    await expect(tabs).to_have_text(["Diagnostics", "Execution", "Performance", "Usage & Cost"])
    diagnostics, execution = tabs.nth(0), tabs.nth(1)
    stages, flow = first.locator(".voice-stages"), first.locator(".flow").first
    copies = first.get_by_role("group", name="Copy this turn")

    async def expect_diagnostics() -> None:
        await expect(diagnostics).to_have_attribute("aria-selected", "true")
        await expect(first.get_by_role("tabpanel")).to_have_count(1)
        await expect(stages).to_be_visible()
        await expect(first.get_by_text("Start of Nexus")).to_be_visible()
        await expect(first.locator(".voice-moments")).to_have_count(1)
        await expect(first.locator(".flow:visible")).to_have_count(0)
        await expect(copies).to_be_visible()

    await expect_diagnostics()
    await diagnostics.press("ArrowRight")
    await expect(execution).to_be_focused()
    await expect(first.get_by_role("tabpanel", name="Execution")).to_be_visible()
    await expect(flow).to_be_visible()
    await expect(stages).to_be_hidden()
    await expect(copies).to_be_visible()
    assert await first.evaluate("element => element.scrollWidth <= element.clientWidth")
    # Each turn has views of its own, also for assistive technology.
    await expect(second.locator(".voice-stages")).to_be_visible()
    ids = await view.page.locator("#history-turns [id]").evaluate_all("all => all.map(e => e.id)")
    assert len(ids) == len(set(ids)) == 16

    # A refresh changes nothing, and a turn that is opened again begins with Diagnostics.
    await view.refresh()
    await expect(flow).to_be_visible()
    await first.locator("summary").first.click()
    await expect(first.get_by_role("tab")).to_have_count(0)
    await first.locator("summary").first.click()
    await expect_diagnostics()


async def test_a_removed_secret_is_told_with_the_turn(view: HistoryPage) -> None:
    view.runtime.diagnostics.configure(ON)
    stored = view.runtime.diagnostics.begin(unused)
    assert stored is not None
    stored.note("transcript", "my key is sk-0123456789abcdef0123")
    stored.finish(record(1))
    await expect(view.turns).to_have_count(1, timeout=8000)
    turn = view.turns.first
    await turn.locator("summary").click()
    await expect(turn).to_contain_text("“my key is [secret removed]”")
    await expect(turn).to_contain_text("Secrets removed: 1. So this is not exactly what was said")


async def test_run_leads_to_the_details_of_its_request(view: HistoryPage, tmp_path: Path) -> None:
    page = view.page
    view.runtime.diagnostics.configure(ON)
    now = datetime.now(UTC)
    request = replace(RUN, run_id=RunId("e" * 32), started_at=now, model_call=None)
    await view.add(record(1, run_id="e" * 32), record(2, run_id="f" * 32))
    path = tmp_path / "data" / "requests.jsonl"
    path.write_text(json.dumps(to_json(request, (), now)) + "\n", encoding="utf-8")
    await view.refresh()
    await expect(page.locator("#activity-rows tr")).to_have_count(1)
    # It is found although a filter hides it.
    await page.locator("#activity-outcome").select_option("failed")
    await expect(page.locator("#activity-rows tr")).to_have_count(0)
    known = page.locator(f'#history-turns [data-turn="{record(1).turn_id}"]')
    await known.locator("summary").click()
    links = known.get_by_role("link", name="Show the request of run eeeeeeee")
    await expect(links).to_have_count(2)
    await links.first.click()
    detail = page.get_by_role("dialog")
    await expect(detail).to_contain_text("e" * 32)
    await detail.get_by_role("button", name="Close details").click()

    missing = page.locator(f'#history-turns [data-turn="{record(2).turn_id}"]')
    await missing.locator("summary").click()
    await page.locator("#activity-outcome").select_option("completed")
    await missing.get_by_role("link").last.click()
    await expect(missing).to_contain_text("not among the stored requests")
    await expect(detail).to_be_hidden()
    await expect(page.locator("#activity-outcome")).to_have_value("completed")


async def test_a_run_is_found_in_both_lists(view: HistoryPage, tmp_path: Path) -> None:
    page = view.page
    view.runtime.diagnostics.configure(ON)
    now = datetime.now(UTC)
    old = now - timedelta(days=3)  # Outside of the period that is chosen at first.
    requests = [
        replace(RUN, run_id=RunId(name * 32), started_at=at, model_call=None)
        for name, at in (("e", old), ("f", now))
    ]
    await view.add(record(1, run_id="e" * 32), record(2, run_id="f" * 32), record(3, run_id=None))
    path = tmp_path / "data" / "requests.jsonl"
    lines = [json.dumps(to_json(request, (), now)) + "\n" for request in requests]
    path.write_text("".join(lines), encoding="utf-8")
    await view.refresh()
    rows = page.locator("#activity-rows tr")
    await expect(rows).to_have_count(1)
    await page.locator("#history-outcome").select_option("failed")
    await expect(view.turns).to_have_count(0)

    search = page.get_by_role("searchbox", name="Find run")
    for text in ("e" * 8, f"Run ID: {'E' * 32}\n", f"{'e' * 8}-{'e' * 4}"):
        await search.fill(text)
        await expect(rows).to_have_count(1)
        await expect(rows).to_contain_text("eeeeeeee")
        await expect(view.turns).to_have_count(1)
        await expect(view.turns).to_have_attribute("data-turn", record(1).turn_id)
    await expect(page.locator("#activity-outcome")).to_be_disabled()
    await expect(page.locator("#history-outcome")).to_be_disabled()

    await search.fill("abc")
    await expect(page.get_by_role("heading", name="No matching requests")).to_be_visible()
    await expect(page.locator("#history-hint")).to_contain_text("belongs to this run")
    await search.fill("my keys")
    await expect(page.locator("#activity-run-hint")).to_contain_text("no run ID")
    await search.fill("")
    # As before.
    await expect(rows).to_contain_text("ffffffff")
    await expect(page.locator("#history-outcome")).to_have_value("failed")
    await expect(page.locator("#history-outcome")).to_be_enabled()
    await expect(view.turns).to_have_count(0)


async def test_failed_turns_are_found_and_not_reached_is_not_failed(view: HistoryPage) -> None:
    view.runtime.diagnostics.configure(ON)
    failed: dict[str, Any] = {
        "outcome": "failed",
        "failed_stage": "tts",
        "failure": "unavailable",
        "stages": (StageRecord("run", 1, 0.1), StageRecord("tts", 1.1, 0.2, "failed")),
    }
    await view.add(record(1), record(2, **REJECTED), record(3, **failed))
    await view.refresh()
    await expect(view.turns).to_have_count(3)
    await view.page.locator("#history-outcome").select_option("unanswered")
    await expect(view.turns).to_have_count(2)
    await view.page.locator("#history-reason").select_option("unavailable")
    await expect(view.turns).to_have_count(1)
    turn = view.turns.first
    await expect(turn).to_contain_text("Speech synthesis: the service cannot be reached")
    await turn.locator("summary").click()
    await expect(turn.locator('[data-outcome="failed"]')).to_have_count(1)
    await expect(turn.locator('[data-outcome="not reached"]')).to_have_count(3)
    await view.page.locator("#history-outcome").select_option("played")
    await expect(view.page.locator("#history-hint")).to_contain_text("No stored turn matches")


async def test_time_and_device(view: HistoryPage) -> None:
    view.runtime.diagnostics.configure(ON)
    old = record(1)
    await view.add(
        VoiceTurnRecord(
            turn_id="1" * 32,
            device_id="test",
            started_at=old.started_at - timedelta(hours=3),
            seconds=1,
            outcome="answered",
        ),
        record(2),
    )
    await view.refresh()
    await expect(view.turns).to_have_count(2)
    await view.page.locator("#history-period").select_option("1")
    await expect(view.turns).to_have_count(1)
    await view.page.locator("#history-period").select_option("custom")
    limit = old.started_at.astimezone() - timedelta(hours=1)
    await view.page.get_by_label("To", exact=True).fill(f"{limit:%Y-%m-%dT%H:%M}")
    await expect(view.turns).to_have_count(1)
    await expect(view.turns.first).to_have_attribute("data-turn", "1" * 32)
    await expect(view.page.locator("#history-device option")).to_have_text(["All", "test"])


async def test_configurations_are_compared(view: HistoryPage) -> None:
    view.runtime.diagnostics.configure(ON)
    await view.add(
        record(1, settings=SLOW, settings_revision=1, response_seconds=2.0),
        record(2, settings=SLOW, settings_revision=1, response_seconds=3.0),
    )
    await view.refresh()
    await expect(view.page.locator("#history-compare")).to_be_hidden()
    await view.add(
        record(3, settings=FAST, settings_revision=2, response_seconds=1.5),
        record(4, settings=FAST, settings_revision=2, **REJECTED),
    )
    await view.refresh()
    await view.page.get_by_text("Compare configurations").click()
    fast, slow = (view.page.locator("#history-configurations tr").nth(n) for n in (0, 1))
    await expect(fast).to_contain_text("Revision 2")
    await expect(fast.locator("td").nth(1)).to_have_text("End of request after: 0.4")
    await expect(fast.locator("td").nth(5)).to_have_text("1 of 2")
    await expect(fast).to_contain_text("1 × unsure of the language")
    await expect(slow.locator("td").nth(5)).to_have_text("2 of 2")
    await expect(slow).to_contain_text("2.50 s")
    await view.page.locator("#history-configuration").select_option(index=2)
    await expect(view.turns).to_have_count(2)


async def test_an_unconfirmed_answer_is_not_a_success(view: HistoryPage) -> None:
    view.runtime.diagnostics.configure(ON)
    unconfirmed: dict[str, Any] = {
        "playback": "unconfirmed",
        "failed_stage": "playback",
        "failure": "not_acknowledged",
    }
    await view.add(
        record(1, settings=SLOW),
        record(2, settings=FAST, settings_revision=4, playback="cut"),
        record(3, settings=FAST, settings_revision=4, **unconfirmed),
    )
    await view.refresh()
    await expect(view.turns.locator(".status")).to_have_text(
        ["Answer not confirmed", "Answer interrupted", "Answered"]
    )
    await view.page.get_by_text("Compare configurations").click()
    cells = view.page.locator("#history-configurations tr").first.locator("td")
    for column, text in enumerate(("2", "2", "2", "0 of 2", "1", "1"), start=2):
        await expect(cells.nth(column)).to_have_text(text)
    await expect(cells.nth(8)).to_contain_text("1 × somebody interrupted the answer")
    await view.page.locator("#history-outcome").select_option("unconfirmed")
    await expect(view.turns).to_have_count(1)
    await expect(view.turns.first).to_have_attribute("data-turn", "3" * 32)


async def test_an_open_turn_disappears_when_it_expires(view: HistoryPage) -> None:
    """Without a new turn, and although its file stays until its hour is over."""
    store = view.runtime.diagnostics
    store.configure(replace(ON, retention=timedelta(seconds=8)))
    await view.add(record(1))
    before = store.status()
    await view.refresh()
    await view.turns.first.locator("summary").click()
    await expect(view.turns.first).to_contain_text(WORDS)
    await expect(view.turns).to_have_count(0, timeout=20_000)
    assert WORDS not in await view.page.content()
    after = store.status()
    assert (after.changes, after.oldest) == (before.changes, before.oldest)


async def test_an_open_turn_disappears_when_the_retention_is_shortened(
    view: HistoryPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = view.runtime.diagnostics
    hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    monkeypatch.setattr(store, "_now", lambda: hour + timedelta(minutes=20))
    store.configure(ON)
    await view.add(record(1))
    monkeypatch.setattr(store, "_now", lambda: hour + timedelta(minutes=90))
    await view.refresh()
    await view.turns.first.locator("summary").click()
    await expect(view.turns.first).to_contain_text(WORDS)
    before = store.status()
    store.configure(replace(ON, retention=timedelta(hours=1)))
    await expect(view.turns).to_have_count(0, timeout=8000)
    assert WORDS not in await view.page.content()
    after = store.status()
    # The file is still there, so only the retention tells the page.
    assert (after.changes, after.oldest) == (before.changes, before.oldest)


async def test_words_do_not_outlive_the_view_or_the_history(view: HistoryPage) -> None:
    view.runtime.diagnostics.configure(ON)
    await view.add(record(1))
    await view.refresh()
    await view.turns.first.locator("summary").click()
    await expect(view.turns.first).to_contain_text(WORDS)
    await view.page.get_by_role("link", name="Overview").click()
    await expect(view.turns).to_have_count(0)
    assert WORDS not in await view.page.content()
    # Open again, because only the identifier was kept.
    await view.page.get_by_role("link", name="Activity").click()
    await expect(view.turns.first).to_contain_text(WORDS)
    # Cleared in another window.
    await view.runtime.diagnostics.clear()
    await expect(view.turns).to_have_count(0, timeout=8000)
    assert WORDS not in await view.page.content()


async def test_problems_are_shown(view: HistoryPage, monkeypatch: pytest.MonkeyPatch) -> None:
    view.runtime.diagnostics._deletion_problem = "PermissionError"
    await view.refresh()
    notice = view.page.locator("#voice-stored")
    await expect(notice).to_contain_text("could not be deleted: PermissionError")
    monkeypatch.setattr(module, "_MAX_READS", 0)
    await view.refresh()
    await expect(view.page.locator("#history-problem")).to_contain_text("cannot be read")


async def test_narrow_screen(view: HistoryPage) -> None:
    await view.page.set_viewport_size({"width": 360, "height": 740})
    view.runtime.diagnostics.configure(ON)
    await view.add(record(1, settings=SLOW), record(2, settings=FAST, settings_revision=4))
    await view.refresh()
    await view.page.get_by_text("Compare configurations").click()
    await view.turns.first.locator("summary").click()
    await expect(view.turns.first).to_contain_text(WORDS)
    assert await view.page.evaluate("document.documentElement.scrollWidth") <= 360


async def simulate_clipboard(view: HistoryPage) -> None:
    """Replace the clipboard: each browser has other permissions, and it is shared."""
    await view.page.evaluate(
        """() => {
          let copy = "";
          navigator.clipboard.writeText = async (text) => { copy = text; };
          navigator.clipboard.readText = async () => copy;
        }"""
    )


async def test_turns_are_sorted_in_both_directions(view: HistoryPage) -> None:
    await simulate_clipboard(view)
    view.runtime.diagnostics.configure(ON)
    await view.add(record(1), record(2))
    await view.refresh()

    async def expect_order(*numbers: int) -> None:
        for place, number in enumerate(numbers):
            turn = view.turns.nth(place)
            await expect(turn).to_have_attribute("data-turn", str(number) * 32, timeout=8000)

    await expect_order(2, 1)
    await view.turns.last.locator("summary").click()
    await expect(view.turns.last).to_contain_text(WORDS)
    await view.page.get_by_label("Order of voice turns").select_option("oldest")
    await expect_order(1, 2)
    # An open turn stays open, and a new one goes to its place.
    await expect(view.turns.first).to_contain_text(WORDS)
    await view.add(record(3))
    await expect_order(1, 2, 3)
    name = "Copy the listed turns as CSV, without what was said"
    table = await copied(view, name, "Copied 3 turns as CSV")
    assert [row["turn_id"][0] for row in csv.DictReader(io.StringIO(table))] == ["1", "2", "3"]


async def copied(view: HistoryPage, name: str, feedback: str) -> str:
    """Press the button with this name, and return what is in the clipboard then."""
    await view.page.get_by_role("button", name=name, exact=True).click()
    await expect(
        view.page.locator(".voice-export [role=status]").get_by_text(feedback)
    ).to_be_visible()
    return await view.page.evaluate("navigator.clipboard.readText()")


async def test_one_turn_is_copied_as_text_json_and_csv(view: HistoryPage) -> None:
    await simulate_clipboard(view)
    view.runtime.diagnostics.configure(ON)
    view.runtime.diagnostics.add_event(DeviceControlEvent("test", "played"))
    stages = (StageRecord("run", 1, 0.1), StageRecord("tts", 1.1, 0.25, "failed"))
    failure: dict[str, Any] = {"failed_stage": "tts", "failure": "timeout", "stages": stages}
    texts: tuple[TextName, ...] = ("transcript", "detected_language", "submitted", "reply")
    failure["language_probabilities"] = LanguageProbabilities(
        {"nl": 0.561, "en": 0.4, "de": 0.0004}, {"en": 0.4, "it": None}
    )
    failure["stages"] = (StageRecord("stt", 0.5, 0.5), *stages)
    turn = record(1, settings=SLOW, wake_word='=1+"a",b', **({"outcome": "failed"} | failure))
    await view.add(turn, texts=texts)
    await view.refresh()
    await view.turns.first.locator("summary").click()
    await expect(view.turns.first).to_contain_text("Text and JSON contain what was said")
    languages = (
        "Most probable: Dutch 56.1%, English 40%, German < 0.1%",
        "Configured: English 40%, Italian not reported",
    )
    for line in languages:
        await expect(view.turns.first).to_contain_text(line)

    text = await copied(view, "Copy as text, with what was said", "Copied as text")
    for part in (
        "This text contains what was said and answered.",
        f"Submitted: “{WORDS} (submitted)”",
        f"Reply: “{WORDS} (reply)”",
        "Reason: Speech synthesis: the service took too long (timeout)",
        "+1.10 s  Speech synthesis: failed, 250 ms",
        "Playback: not reached",
        "Device sent “played”",
        "End of request after: 0.8",
        "speech seconds: 1.6",
        *languages,
    ):
        assert part in text

    whole = json.loads(await copied(view, "Copy as JSON, with what was said", "Copied as JSON"))
    assert whole.pop("contains_conversation_text") is True
    url = f"/api/voice/turns/{turn.turn_id}"
    assert whole == await view.page.evaluate("async (url) => (await fetch(url)).json()", url)
    assert whole["turn"]["recorded_at"]

    name = "Copy measurements as CSV, without what was said"
    table = await copied(view, name, "Copied as CSV")
    assert WORDS not in table
    [row] = csv.DictReader(io.StringIO(table))
    assert (row["failure"], row["speech_seconds"], row["run_id"]) == ("timeout", "1.6", "b" * 32)
    assert (row["tts_stage_outcome"], row["tts_stage_seconds"]) == ("failed", "0.25")
    assert (row["playback_stage_outcome"], row["playback_stage_seconds"]) == ("not_reached", "")
    assert (row["setting_end_silence"], row["setting_languages"]) == ("0.8", "en")
    assert "[object" not in text + table
    assert (row["top_language_1"], row["top_language_1_probability"]) == ("nl", "0.561")
    assert (row["top_language_4"], row["top_language_4_probability"]) == ("", "")
    assert row["configured_language_en_probability"] == "0.4"
    assert row["configured_language_it_probability"] == ""
    # Quoted, and no formula for a spreadsheet.
    assert row["wake_word"] == '\'=1+"a",b'
    # The feedback is brief.
    await expect(view.page.get_by_text("Copied as CSV")).to_have_count(0)


async def test_filtered_turns_are_copied_without_what_was_said(view: HistoryPage) -> None:
    await simulate_clipboard(view)
    group = view.page.get_by_role("group", name="Copy the listed turns")
    await expect(group).to_have_count(0)
    view.runtime.diagnostics.configure(ON)
    other = {**FAST, "only_here": 7}
    await view.add(
        record(1, settings=SLOW), record(2, settings=other), record(3, settings=SLOW, **REJECTED)
    )
    await view.refresh()
    await expect(group).to_contain_text("without what was said")
    name = "Copy the listed turns as {}, without what was said"
    table = await copied(view, name.format("CSV"), "Copied 3 turns as CSV")
    rows = list(csv.DictReader(io.StringIO(table)))
    assert [row["turn_id"][0] for row in rows] == ["3", "2", "1"]
    assert [row["setting_only_here"] for row in rows] == ["", "7", ""]

    await view.page.locator("#history-outcome").select_option("played")
    await expect(view.turns).to_have_count(2)
    lines = await copied(view, name.format("JSONL"), "Copied 2 turns as JSONL")
    found = [json.loads(line) for line in lines.splitlines()]
    assert [turn["record"]["turn_id"][0] for turn in found] == ["2", "1"]
    assert found[0]["values"]["only_here"] == 7
    assert not any(turn["contains_conversation_text"] for turn in found)
    assert WORDS not in lines + table


async def test_a_refused_copy_is_told_and_nothing_is_copied_without_a_click(
    view: HistoryPage,
) -> None:
    await view.page.evaluate(
        """() => {
          window.copies = 0;
          navigator.clipboard.writeText = async () => { window.copies += 1; throw new Error(); };
        }"""
    )
    view.runtime.diagnostics.configure(ON)
    await view.add(record(1))
    await view.refresh()
    await view.turns.first.locator("summary").click()
    button = view.page.get_by_role("button", name="Copy as text, with what was said")
    # A key first, so that every browser takes the focus for one by keyboard, and shows the
    # tooltip. Tab alone does not reach buttons in WebKit.
    await view.page.keyboard.press("Tab")
    await button.focus()
    assert await view.page.evaluate("window.copies") == 0
    await button.press("Enter")
    await expect(view.turns.first).to_contain_text("Not copied")
    tooltip = await button.evaluate("e => getComputedStyle(e, '::after').content")
    assert "with what was said" in tooltip
