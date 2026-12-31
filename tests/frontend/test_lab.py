"""The Lab page: a real backend with a simulated device, and distorted streams."""

import asyncio
import json
import re
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from conftest import FRONTEND
from fixtures.inference import Pause
from fixtures.satellite import SimulatedSatellite, device_config, eventually, running_satellite
from fixtures.server import serving
from fixtures.speech_lab import ScriptedSpeech
from fixtures.voice import shorten_limits
from playwright.async_api import Browser, BrowserContext, Locator, Page, Route, expect

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import BackendConfig, Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.devices.base import DeviceStatus
from hic_svnt_nexus.lab import device as lab
from hic_svnt_nexus.voice.speech import SpeechErrorCode

pytestmark = pytest.mark.asyncio(loop_scope="session")

RUNS = re.compile(r".*/api/lab/(devices/.*|speech/.+)")
STARTED: dict[str, Any] = {
    "type": "experiment_started",
    "experiment": "connection",
    "device_id": "test",
    "settings": {},
    "started_at": "2026-12-28T10:00:00+00:00",
}
FINISHED: dict[str, Any] = {
    "type": "experiment_finished",
    "outcome": "passed",
    "error": None,
    "offset_seconds": 1,
}


@dataclass
class LabPage:
    page: Page
    context: BrowserContext
    runtime: NexusRuntime
    satellite: SimulatedSatellite
    speech: ScriptedSpeech

    @property
    def status(self) -> DeviceStatus:
        [status] = self.runtime.devices.statuses()
        return status

    @property
    def start(self) -> Locator:
        return self.page.get_by_role("button", name="Start")

    @property
    def stop(self) -> Locator:
        return self.page.locator("#lab-stop")

    @property
    def result(self) -> Locator:
        return self.page.locator("#lab-status")

    @property
    def action(self) -> Locator:
        return self.page.locator("#lab-action")

    @property
    def messages(self) -> Locator:
        return self.page.locator("#lab-messages tr")

    async def choose(self, name: str) -> None:
        label = re.compile(rf"^{name}")  # "Recognition" is also a part of another name.
        await self.page.locator("#lab-experiments label").filter(has_text=label).click()

    async def run(self, name: str) -> None:
        await self.choose(name)
        await self.start.click()

    async def answer(self, *events: object, status: int = 200) -> None:
        """Let the network answer the next experiments instead of Nexus."""

        async def fulfill(route: Route) -> None:
            lines = [event if isinstance(event, str) else json.dumps(event) for event in events]
            await route.fulfill(status=status, body="".join(f"{line}\n" for line in lines))

        await self.page.route(RUNS, fulfill)


@pytest_asyncio.fixture(loop_scope="session")
async def view(browser: Browser, monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[LabPage]:
    shorten_limits(monkeypatch)
    monkeypatch.setattr(lab, "_CONFIRMATION_SECONDS", 0.1)
    monkeypatch.setattr(lab, "_CAPTURE_SECONDS", 1.0)
    monkeypatch.setattr(lab, "_INTERRUPTION_SECONDS", 2.5)
    monkeypatch.setattr(lab, "_RECOVERY_SECONDS", 1.4)
    async with running_satellite() as satellite:
        satellite.plays = True
        app = create_app(
            Settings(
                backend=BackendConfig(frontend_dir=FRONTEND),
                devices=(device_config(satellite.port),),
            )
        )
        speech = ScriptedSpeech()
        app.state.runtime.speech_to_text = app.state.runtime.text_to_speech = speech
        async with serving(app) as url:
            context = await browser.new_context(viewport={"width": 1280, "height": 900})
            page = await context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(f"{url}/#lab")
            yield LabPage(page, context, app.state.runtime, satellite, speech)
            await context.close()
            assert not errors


async def test_playback_shows_what_happened(view: LabPage) -> None:
    await view.choose("Playback")
    await view.page.get_by_label("Seconds", exact=True).fill("0.8")
    await view.start.click()
    await expect(view.result).to_have_text("Running")
    await expect(view.action).to_have_text("Listen: is the tone complete, without gaps?")
    await expect(view.result).to_have_text("Passed")
    await expect(view.action).to_be_hidden()
    await expect(view.page.locator("#lab-checks li")).to_contain_text(
        ["Sound was acknowledged as complete"]
    )
    measurements = view.page.locator("#lab-measurements")
    await expect(measurements).to_contain_text("its natural end")
    # Acknowledged is not heard.
    await expect(view.page.locator("#lab-heard")).to_contain_text("cannot know")
    rows = await view.messages.all_inner_texts()
    assert "describe" in rows[0]
    assert any("Nexus → you" in row for row in rows)
    assert any("8 pieces, 38,400 bytes" in row.replace(".", ",") for row in rows)
    offsets = [float(row.split()[0]) for row in rows]
    assert offsets == sorted(offsets)


async def test_settings_out_of_range_are_not_sent(view: LabPage) -> None:
    await view.choose("Playback")
    await view.page.get_by_label("Seconds", exact=True).fill("61")
    await view.start.click()
    await expect(view.page.locator("#lab-run")).to_be_hidden()
    assert not view.status.borrowed
    await view.choose("Capture")
    await expect(view.page.get_by_label("Seconds", exact=True)).to_be_hidden()


async def test_interruption_asks_for_the_wake_word_twice(view: LabPage) -> None:
    await view.run("Interruption")
    await expect(view.action).to_have_text("Say the wake word now.")
    await view.satellite.wake()
    await expect(view.action).to_contain_text("again while the tone plays")
    await eventually(lambda: view.satellite.speaking)
    await view.satellite.wake()
    await expect(view.page.locator("#lab-checks")).to_contain_text("New request arrived")
    await expect(view.action).to_be_hidden()
    await expect(view.result).to_have_text("Passed")
    await expect(view.page.locator("#lab-measurements")).to_contain_text("before its natural end")


async def test_recovery_announces_the_red_light(view: LabPage) -> None:
    await view.choose("Recovery")
    expected = view.page.locator("#lab-expected")
    await expect(expected).to_contain_text("its light turns red. That is expected, and not a fault")
    await view.start.click()
    await expect(expected).to_be_visible()  # Also while it happens.
    await expect(view.result).to_have_text("Passed")
    await expect(view.page.locator("#lab-checks")).to_contain_text("not counted as played")


async def test_nobody_says_the_wake_word(view: LabPage, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab, "_PERSON_TIMEOUT", 0.3)
    await view.run("Capture")
    await expect(view.result).to_have_text("Not completed")
    await expect(view.page.locator("#lab-explanation")).to_have_text(
        "The device reported no wake word in time."
    )


async def test_stop_releases_the_device(view: LabPage) -> None:
    await view.run("Capture")
    await expect(view.action).to_be_visible()
    await expect(view.start).to_be_disabled()
    assert view.status.borrowed
    hint = view.page.locator("#lab-availability")
    await expect(hint).to_contain_text("audio that was already delivered may go on")
    await view.stop.click()
    await expect(view.result).to_have_text("Stopped")
    await expect(view.page.locator("#lab-explanation")).to_contain_text("may go on playing")
    await expect(view.page.locator("#lab-explanation")).to_contain_text("no result")
    await eventually(lambda: not view.status.borrowed)
    await expect(view.start).to_be_enabled()
    await view.run("Connection")
    await expect(view.result).to_have_text("Passed")


@pytest.mark.parametrize("way", ["close", "reload"])
async def test_leaving_the_page_releases_the_device(view: LabPage, way: str) -> None:
    await view.run("Capture")
    await expect(view.action).to_be_visible()
    if way == "close":
        await view.page.close()
    else:
        await view.page.reload()
    await eventually(lambda: not view.status.borrowed)


async def test_ownership_is_visible_on_every_page_and_in_other_tabs(view: LabPage) -> None:
    other = await view.context.new_page()
    await other.goto(view.page.url)
    await view.run("Capture")
    await expect(view.action).to_be_visible()

    sidebar = "#device-links .status"
    for page in (view.page, other):
        await expect(page.locator(sidebar)).to_have_text("In use by the Lab")
        await expect(page.locator("#lab-device-state")).to_have_text("In use by the Lab")
        await expect(page.locator("#lab-availability")).to_contain_text("does not answer normally")
        await expect(page.locator("#offline-count")).to_be_hidden()
        await page.get_by_role("link", name="Overview").click()
        card = page.locator("#devices article .status")
        await expect(card).to_have_text("In use by the Lab")
    await expect(other.locator("#lab-start")).to_be_disabled()

    # The experiment goes on while other pages of Nexus are used, and the chat answers.
    await view.page.get_by_role("link", name="Chat", exact=True).click()
    await view.page.get_by_role("button", name="What time is it?").click()
    await expect(view.page.locator(".exchange .status")).to_have_text("Answered")
    await expect(view.page.locator(sidebar)).to_be_visible()
    await expect(view.page.locator("#lab-running")).to_be_visible()
    assert view.status.borrowed

    await view.page.locator('[data-view-link="lab"]').click()
    await view.stop.click()
    for page in (view.page, other):
        await expect(page.locator(sidebar)).to_have_text("Online")
    await expect(view.page.locator("#lab-running")).to_be_hidden()


async def test_ownership_is_unknown_during_an_outage(view: LabPage) -> None:
    await expect(view.start).to_be_enabled()
    await view.page.route("**/api/devices", lambda route: route.abort())
    await expect(view.page.locator("#lab-device-state")).to_have_text("Unknown")
    await expect(view.page.locator("#lab-availability")).to_contain_text("unknown")
    await expect(view.start).to_be_disabled()


async def test_refusal_is_explained(view: LabPage) -> None:
    await expect(view.start).to_be_enabled()
    with view.runtime.devices.borrow("test", 10):
        # The page may not know yet, and asks Nexus.
        await view.page.evaluate("document.getElementById('lab-start').disabled = false")
        await view.start.click()
        await expect(view.result).to_have_text("Not started")
        await expect(view.page.locator("#lab-explanation")).to_contain_text("already in use")


@pytest.mark.parametrize(
    "events",
    [
        [],
        [STARTED],
        [STARTED, '{"type": "experi'],
        [STARTED, "null"],
        [STARTED, STARTED],
        [FINISHED],
        [STARTED | {"device_id": "other"}, FINISHED],
        [STARTED, FINISHED | {"outcome": "excellent"}],
        [STARTED, FINISHED | {"outcome": "error"}],
        [STARTED, {"type": "check", "name": "x", "passed": "yes"}, FINISHED],
    ],
)
async def test_incomplete_or_invalid_streams_have_no_result(
    view: LabPage, events: list[object]
) -> None:
    await expect(view.start).to_be_enabled()
    await view.answer(*events)
    await view.start.click()
    await expect(view.result).to_have_text("Result unknown")
    await expect(view.page.locator("#lab-explanation")).to_contain_text("may or may not")


async def test_unknown_names_stay_visible(view: LabPage) -> None:
    await expect(view.start).to_be_enabled()
    await view.answer(
        STARTED,
        {"type": "future_event"},
        {"type": "measurement", "name": "new_value", "value": 3, "unit": "km"},
        {"type": "check", "name": "new_check", "passed": False, "observed": "<b>x</b>"},
        FINISHED | {"outcome": "failed"},
    )
    await view.start.click()
    await expect(view.result).to_have_text("Failed")
    await expect(view.page.locator("#lab-measurements")).to_contain_text("new value3 km")
    await expect(view.page.locator("#lab-checks")).to_contain_text("new checkObserved: <b>x</b>")


async def test_results_are_kept_for_each_experiment(view: LabPage) -> None:
    await view.run("Connection")
    await expect(view.result).to_have_text("Passed")
    await view.choose("Playback")
    await expect(view.page.locator("#lab-run")).to_be_hidden()
    await view.choose("Connection")
    await expect(view.result).to_have_text("Passed")


async def test_saved_result_has_all_events(view: LabPage, tmp_path: Path) -> None:
    await expect(view.start).to_be_enabled()
    events = [STARTED, {"type": "future_event", "value": 0.5}, FINISHED]
    await view.answer(*events)
    await view.start.click()
    await expect(view.result).to_have_text("Passed")
    async with view.page.expect_download() as download:
        await view.page.get_by_role("button", name="Save result").click()
    saved = await download.value
    assert saved.suggested_filename == "connection-test-2026-12-28T10-00-00.jsonl"
    await saved.save_as(tmp_path / "result")
    lines = (tmp_path / "result").read_text().splitlines()
    assert [json.loads(line) for line in lines] == events


async def test_live_transcript_is_shown_but_not_saved(view: LabPage, tmp_path: Path) -> None:
    await view.choose("Live recognition")
    await expect(view.start).to_be_enabled()
    began = STARTED | {"experiment": "live-recognition"}
    said = {"type": "transcript", "text": "secret words", "expected": None, "language": "en"}
    probabilities = {"top": {"en": 0.61, "nl": 0.0002}, "configured": {"en": 0.61, "it": None}}
    known = {"live": True, "language_probability": 0.61, "language_probabilities": probabilities}
    await view.answer(began, said | known | {"words_of_a_person": "secret"}, FINISHED)
    await view.start.click()
    await expect(view.result).to_have_text("Passed")
    await expect(view.page.locator("#lab-transcript")).to_contain_text("secret words")
    await expect(view.page.locator("#lab-transcript")).to_contain_text("Not known to Nexus")
    await expect(view.page.locator("#lab-transcript")).to_contain_text("English 61%, Dutch < 0.1%")
    await expect(view.page.locator("#lab-transcript")).to_contain_text("Italian not reported")
    async with view.page.expect_download() as download:
        await view.page.get_by_role("button", name="Save result").click()
    await (await download.value).save_as(tmp_path / "result")
    lines = (tmp_path / "result").read_text().splitlines()
    saved = {"type": "transcript", "language": "en", "words": 2} | known
    assert [json.loads(line) for line in lines] == [began, saved, FINISHED]


async def test_live_recognition_explains_the_privacy_gate(view: LabPage) -> None:
    await view.choose("Live recognition")
    await expect(view.start).to_be_enabled()
    await view.start.click()
    await expect(view.page.locator("#lab-explanation")).to_contain_text("privacy gate")


async def test_keyboard(view: LabPage) -> None:
    await expect(view.start).to_be_enabled()
    await view.page.get_by_role("radio", name="Connection").focus()
    await view.page.keyboard.press("ArrowDown")
    await view.page.keyboard.press("ArrowDown")
    await expect(view.page.locator("#lab-title")).to_have_text("Capture")
    await view.start.focus()
    await view.page.keyboard.press("Enter")
    await expect(view.stop).to_be_focused()
    await expect(view.action).to_be_visible()
    await view.page.keyboard.press("Enter")
    await expect(view.result).to_have_text("Stopped")
    await expect(view.result).to_be_focused()


async def test_required_actions_are_announced(view: LabPage) -> None:
    # The region exists before its content, or screen readers would not notice it.
    region = view.page.locator("[aria-live=assertive]")
    await expect(region).to_have_count(1)
    await expect(view.action).to_be_hidden()
    await view.run("Capture")
    await expect(region).to_contain_text("Say the wake word now")
    await view.stop.click()


@pytest.mark.parametrize("theme", ["Light", "Dark"])
async def test_narrow_layout_in_both_themes(view: LabPage, theme: str) -> None:
    await view.page.get_by_text(theme, exact=True).click()
    await view.page.set_viewport_size({"width": 375, "height": 700})
    await view.run("Connection")
    await expect(view.result).to_have_text("Passed")
    assert await view.page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    colors: Callable[[str], str] = lambda name: (
        f"getComputedStyle(document.querySelector('{name}')).color"
    )
    assert await view.page.evaluate(colors("#lab-title")) != await view.page.evaluate(
        "getComputedStyle(document.querySelector('#lab-run')).backgroundColor"
    )


# Speech services


async def test_recognition_shows_what_was_spoken_and_understood(view: LabPage) -> None:
    await view.choose("Recognition")
    # No device is involved, so none can be chosen.
    await expect(view.page.locator("#lab-device")).to_be_hidden()
    await view.page.get_by_label("Sample").select_option("silence")
    await expect(view.page.locator("#lab-spoken")).to_have_text("Without words.")
    view.speech.understood = "<b>Thank you.</b>"
    await view.start.click()
    await expect(view.result).to_have_text("Passed")
    transcript = view.page.locator("#lab-transcript")
    await expect(transcript).to_contain_text("SpokenNothing")
    await expect(transcript).to_contain_text("Understood<b>Thank you.</b>")
    await expect(view.page.locator("#lab-measurements")).to_contain_text("Length of the audio3 s")
    await expect(view.page.locator("#lab-timeline")).to_be_hidden()
    await expect(view.page.locator("#lab-heard")).to_be_hidden()
    assert not view.status.borrowed


async def test_synthesis_sends_the_chosen_sentence(view: LabPage) -> None:
    await view.choose("Synthesis")
    await view.page.get_by_label("Sentence").select_option("it-short")
    await expect(view.page.locator("#lab-spoken")).to_have_text("Che tempo fa oggi in montagna?")
    await view.start.click()
    await expect(view.result).to_have_text("Passed")
    assert view.speech.requested == [("Che tempo fa oggi in montagna?", "it")]
    await expect(view.page.locator("#lab-measurements")).to_contain_text("First audio after")
    # Each sentence has its own result, and the choice is kept for the experiment.
    await view.page.get_by_label("Sentence").select_option("en-short")
    await expect(view.page.locator("#lab-run")).to_be_hidden()
    await view.page.get_by_label("Sentence").select_option("it-short")
    await view.choose("Connection")
    await expect(view.page.locator("#lab-device")).to_be_visible()
    await view.choose("Synthesis")
    await expect(view.page.get_by_label("Sentence")).to_have_value("it-short")
    await expect(view.result).to_have_text("Passed")


async def test_missing_samples_are_explained(view: LabPage) -> None:
    await view.run("Recognition")
    await expect(view.result).to_have_text("Not completed")
    await expect(view.page.locator("#lab-explanation")).to_contain_text("speech_samples.py")


@pytest.mark.parametrize(
    ("code", "text"),
    [("busy", "already using"), ("timeout", "did not finish"), ("unavailable", "Is it running?")],
)
async def test_errors_of_a_service_are_explained(
    view: LabPage, code: SpeechErrorCode, text: str
) -> None:
    view.speech.error = code
    await view.run("Synthesis")
    await expect(view.result).to_have_text("Not completed")
    await expect(view.page.locator("#lab-explanation")).to_contain_text(text)
    # The device was not involved, and is not checked again.
    await view.choose("Connection")
    await expect(view.start).to_be_enabled()


async def test_stop_ends_the_exchange_with_a_service(view: LabPage) -> None:
    view.speech.pause = Pause()
    await view.run("Synthesis")
    await asyncio.wait_for(view.speech.pause.entered.wait(), 5)
    await expect(view.page.locator("#lab-availability")).to_contain_text("may finish")
    await view.stop.click()
    await expect(view.result).to_have_text("Stopped")
    await expect(view.page.locator("#lab-explanation")).to_contain_text("next request")
    await eventually(lambda: view.speech.active == 0)


async def test_service_that_is_not_configured_cannot_be_started(view: LabPage) -> None:
    view.runtime.speech_to_text = None
    await view.page.reload()
    await view.choose("Recognition")
    hint = view.page.locator("#lab-availability")
    await expect(hint).to_contain_text("no service for speech recognition")
    await expect(view.start).to_be_disabled()
    # Each service is independent of the other.
    await view.choose("Synthesis")
    await expect(view.start).to_be_enabled()


async def test_speech_needs_no_device(view: LabPage) -> None:
    with view.runtime.devices.borrow("test", 10):
        await view.run("Synthesis")
        await expect(view.result).to_have_text("Passed")


async def test_speech_in_a_narrow_layout(view: LabPage) -> None:
    await view.page.set_viewport_size({"width": 375, "height": 700})
    await view.choose("Synthesis")
    await view.page.get_by_label("Sentence").select_option("en-maximum")
    await view.start.click()
    await expect(view.result).to_have_text("Passed")
    assert await view.page.evaluate("document.documentElement.scrollWidth <= innerWidth")
