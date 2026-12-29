"""Stored voice turns on the activity page, with a real backend, store and files."""

from collections.abc import AsyncGenerator, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from conftest import FRONTEND
from fixtures.satellite import device_config
from fixtures.server import serving
from playwright.async_api import Browser, Locator, Page, expect
from test_voice_trace import WORDS, record

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import BackendConfig, Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.observability import diagnostics as module
from hic_svnt_nexus.observability.diagnostics import DiagnosticsPolicy
from hic_svnt_nexus.voice.content import TextName, TurnProgress
from hic_svnt_nexus.voice.models import StageRecord, VoiceTurnRecord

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
    browser: Browser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[HistoryPage]:
    monkeypatch.chdir(tmp_path)
    settings = Settings(backend=BackendConfig(frontend_dir=FRONTEND), devices=(device_config(1),))
    app = create_app(settings)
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
