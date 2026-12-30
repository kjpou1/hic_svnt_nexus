"""The Live Voice Trace on the activity page, with a real backend and prepared turns."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
import pytest_asyncio
from conftest import FRONTEND
from fixtures.satellite import device_config, eventually
from fixtures.server import serving
from playwright.async_api import Browser, Locator, Page, expect

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import BackendConfig, Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.voice.content import TextName, TurnProgress
from hic_svnt_nexus.voice.models import StageRecord, VoiceTurnRecord

pytestmark = pytest.mark.asyncio(loop_scope="session")

WORDS = "Tell me a s3cret"


def record(number: int, **changes: Any) -> VoiceTurnRecord:
    facts: dict[str, Any] = {
        "outcome": "answered",
        "wake_word": "alexa",
        "run_id": "b" * 32,
        "settings_revision": 3,
        "language": "en",
        "language_probability": 0.97,
        "min_language_probability": 0.85,
        "skill": "datetime",
        "listening_ended": "end_of_speech",
        "listened_seconds": 3.2,
        "speech_began_seconds": 0.8,
        "speech_seconds": 1.6,
        "recording_seconds": 2.7,
        "reply_seconds": 1.5,
        "reply_language": "en",
        "reply_voice": "en-donkey",
        "reply_gain_db": 5.0,
        "language_policy": "automatic",
        "voice_policy": "default",
        "playback": "played",
        "response_seconds": 2.26,
        "stages": (
            StageRecord("listening", 0, 3.2),
            StageRecord("stt", 3.2, 0.63),
            StageRecord("run", 3.8, 0.01),
            StageRecord("tts", 3.9, 0.82),
            StageRecord("playback", 4.7, 1.52),
        ),
    }
    return VoiceTurnRecord(
        turn_id=str(number) * 32,
        device_id="test",
        started_at=datetime.now(UTC),
        seconds=6,
        **(facts | changes),
    )


@dataclass
class TracePage:
    page: Page
    runtime: NexusRuntime

    @property
    def turns(self) -> Locator:
        return self.page.locator("#voice-turns details")

    def button(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    async def start(self) -> None:
        await self.button("Start trace").click()
        await expect(self.page.locator("#voice-status")).to_contain_text("On until")

    def add(self, turn: VoiceTurnRecord, texts: dict[TextName, str]) -> None:
        trace = self.runtime.voice_trace.begin(lambda: TurnProgress(turn, None, True))
        assert trace is not None
        for name, text in texts.items():
            trace.note(name, text)
        trace.finish(turn)

    async def add_answered(self) -> None:
        texts: dict[TextName, str] = {
            "transcript": WORDS,
            "detected_language": "en",
            "submitted": WORDS,
            "reply": "It is <b>ten</b>.",
        }
        self.add(record(1), texts)
        await expect(self.turns).to_have_count(1)


@pytest_asyncio.fixture(loop_scope="session")
async def view(browser: Browser) -> AsyncGenerator[TracePage]:
    settings = Settings(backend=BackendConfig(frontend_dir=FRONTEND), devices=(device_config(1),))
    app = create_app(settings)
    runtime: NexusRuntime = app.state.runtime
    voice = settings.voice.model_copy(update={"enabled": True})
    runtime.settings = settings.model_copy(update={"voice": voice})
    async with serving(app) as url:
        context = await browser.new_context(viewport={"width": 1280, "height": 900})
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto(f"{url}/#activity")
        await expect(page.locator("#voice-status")).to_have_text("Off")
        yield TracePage(page, runtime)
        await context.close()
        assert not errors


async def test_answered_turn_shows_every_stage(view: TracePage) -> None:
    await view.start()
    await view.add_answered()
    turn = view.turns.first
    await expect(turn.locator("summary")).to_contain_text("Answered")
    await expect(turn.locator(".voice-stage")).to_have_text(
        ["Wake word", "Listening", "Whisper", "Harness", "Speech synthesis", "Playback"]
    )
    for text in (
        f"“{WORDS}”",
        "English, 97% sure, 85% needed",
        "Skill datetime",
        "It is <b>ten</b>.",  # As text, and not as markup.
        "ended by silence",
        "Played, as the device confirmed",
        "2.26 s",
        "1" * 32,
    ):
        await expect(turn).to_contain_text(text)


async def test_rejected_turn_names_stage_and_reason(view: TracePage) -> None:
    await view.start()
    turn = record(
        2,
        outcome="not_understood",
        failed_stage="stt",
        failure="language_uncertain",
        language_probability=0.62,
        failure_tone="played",
        run_id=None,
        stages=(
            StageRecord("listening", 0, 3.2),
            StageRecord("stt", 3.2, 0.6, "rejected"),
            StageRecord("tone", 3.8, 0.5),
        ),
    )
    view.add(turn, {"transcript": WORDS, "detected_language": "en"})
    summary = view.turns.first.locator("summary")
    await expect(summary).to_contain_text("Not accepted")
    await expect(summary).to_contain_text("Whisper: only 62% sure of the language")
    await expect(view.turns.first).to_contain_text(WORDS)
    await expect(view.turns.first.locator("[data-outcome=rejected]")).to_have_count(1)
    await expect(view.turns.first).to_contain_text("Failure tone")
    # Neither failed nor missing.
    await expect(view.turns.first.locator('[data-outcome="not reached"]')).to_have_count(3)


async def test_stop_clears_both_sides_at_once(view: TracePage) -> None:
    await view.start()
    await view.add_answered()
    # Even while Nexus has not answered yet.
    held: list[Any] = []
    await view.page.route("**/api/voice/trace/stop", lambda route: held.append(route))
    await view.button("Stop and clear").click()
    await expect(view.turns).to_have_count(0)
    assert WORDS not in await view.page.content()
    await eventually(lambda: held)
    await held[0].continue_()
    await expect(view.page.locator("#voice-status")).to_have_text("Off")
    assert not view.runtime.voice_trace.state().active
    assert not view.runtime.voice_trace._turns
    assert WORDS not in await view.page.content()


async def test_words_do_not_outlive_the_view_or_the_trace(view: TracePage) -> None:
    await view.start()
    await view.add_answered()
    await view.page.get_by_role("link", name="Overview").click()
    await expect(view.turns).to_have_count(0)
    await view.page.get_by_role("link", name="Activity").click()
    await expect(view.turns).to_have_count(1)
    # Ended by the time limit or in another window.
    view.runtime.voice_trace.stop()
    await expect(view.turns).to_have_count(0)
    await expect(view.page.locator("#voice-status")).to_have_text("Off")

    await view.start()
    await view.add_answered()
    await view.page.route("**/api/voice/trace", lambda route: route.abort())
    await expect(view.page.locator("#voice-problem")).to_contain_text("does not answer")
    assert WORDS not in await view.page.content()


async def test_device_events(view: TracePage) -> None:
    view.runtime.device_history.add_turn(record(4, outcome="no_speech", failure="no_words"))
    await view.page.get_by_text("Device events").first.click()
    await expect(view.page.locator("#voice-events")).to_contain_text("Turn 44444444: no speech")


async def test_narrow_screen(view: TracePage) -> None:
    await view.page.set_viewport_size({"width": 360, "height": 740})
    await view.start()
    await view.add_answered()
    width = await view.page.evaluate("document.documentElement.scrollWidth")
    assert width <= 360
