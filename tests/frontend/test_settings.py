"""The Settings page, with a real backend and a real file."""

import asyncio
import io
import re
import wave
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path

import pytest
import pytest_asyncio
from conftest import FRONTEND
from fixtures.server import serving
from playwright.async_api import Browser, Locator, Page, Route, expect

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import SettingsSource
from hic_svnt_nexus.core.runtime import NexusRuntime

pytestmark = pytest.mark.asyncio(loop_scope="session")

CONFIG = f"""\
# Mine.
[backend]
frontend_dir = "{FRONTEND}"
[voice]
languages = ["en", "it"]
[voice.listening]
end_silence = 0.8  # how long
[voice.vad]
detector = "webrtc"
[voice.stt]
base_url = "http://127.0.0.1:5001"
[voice.tts]
base_url = "http://127.0.0.1:7500"
reference_audio = "assets/one.wav"
reference_text = "assets/one.txt"
"""
END = "End of a request"


def recording() -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as writer:
        writer.setparams((1, 2, 24_000, 0, "NONE", ""))
        writer.writeframes(bytes(4800))
    return file.getvalue()


@dataclass
class SettingsPage:
    page: Page
    config: Path
    runtime: NexusRuntime

    @property
    def status(self) -> Locator:
        return self.page.locator("#settings-status")

    @property
    def result(self) -> Locator:
        return self.page.locator("#settings-result")

    @property
    def end(self) -> Locator:
        return self.page.get_by_label(END, exact=True)

    def button(self, name: str) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    def row(self, path: str) -> Locator:
        return self.page.locator(f'[data-path="{path}"]')

    def replace(self, old: str, new: str) -> None:
        text = self.config.read_text()
        assert old in text
        self.config.write_text(text.replace(old, new))

    async def expect_enabled(self, *names: str) -> None:
        for name in ("Discard", "Reload", "Save", "Save and Reload"):
            button = expect(self.button(name))
            await (button.to_be_enabled() if name in names else button.to_be_disabled())


@pytest_asyncio.fixture(loop_scope="session")
async def view(
    browser: Browser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[SettingsPage]:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "assets").mkdir()
    for name in ("one", "two"):
        (tmp_path / f"assets/{name}.wav").write_bytes(b"recording")
        (tmp_path / f"assets/{name}.txt").write_text("words")
    config = tmp_path / "nexus.toml"
    config.write_text(CONFIG)
    source = SettingsSource(config)
    app = create_app(source.load(), source=source)
    async with serving(app) as url:
        context = await browser.new_context(viewport={"width": 1280, "height": 900})
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto(url)
        await page.get_by_role("link", name="Settings", exact=True).click()
        await expect(page.locator("#settings-status")).to_have_text("Saved and active")
        yield SettingsPage(page, config, app.state.runtime)
        await context.close()
        assert not errors


async def test_all_groups_are_shown(view: SettingsPage) -> None:
    await expect(view.page.locator("#settings-form h2")).to_have_text(
        [
            "General",
            "Devices",
            "Languages and Voices",
            "Voice",
            "Voice Diagnostics",
            "Speech Services",
            "Inference",
            "Observability",
            "Advanced",
        ]
    )
    await expect(view.end).to_have_value("0.8")
    await expect(view.end).to_have_attribute("min", "0.2")
    await expect(view.row("backend.port")).to_contain_text("8000")
    await expect(view.row("backend.port").locator("input")).to_have_count(0)
    await expect(view.row("backend.frontend_dir")).to_contain_text("custom")
    # What can only be read is folded.
    await expect(view.row("backend.port")).to_be_hidden()
    await view.page.get_by_text("Advanced").click()
    await expect(view.row("backend.port")).to_be_visible()
    await expect(view.row("voice.enabled").locator("input")).to_have_count(0)
    await view.expect_enabled()


async def test_save_then_reload(view: SettingsPage) -> None:
    await view.end.fill("0.6")
    await expect(view.status).to_have_text("1 unsaved change")
    await expect(view.row("voice.listening.end_silence")).to_contain_text("saved: 0.8 s")
    await view.expect_enabled("Discard", "Save", "Save and Reload")
    await view.button("Save").click()
    await expect(view.result).to_have_text("Saved.")
    await expect(view.status).to_have_text("Reload available")
    await expect(view.row("voice.listening.end_silence")).to_contain_text("Still active: 0.8 s")
    assert view.config.read_text() == CONFIG.replace("= 0.8 ", "= 0.6 ")
    assert view.runtime.tuning.revision == 1

    await view.expect_enabled("Reload")
    await view.button("Reload").click()
    await expect(view.result).to_contain_text("as revision 2")
    await expect(view.status).to_have_text("Saved and active")
    assert view.runtime.tuning.limits.end_silence == 600


async def test_save_and_reload_several(view: SettingsPage) -> None:
    await view.end.fill("0.5")
    await view.page.get_by_label("Spanish", exact=True).check()
    await view.page.get_by_label("English", exact=True).uncheck()
    await view.page.get_by_label("Detector strictness (WebRTC mode)").fill("3")
    await view.page.get_by_label("Default voice", exact=True).select_option("two")
    await expect(view.status).to_have_text("4 unsaved changes")
    await view.button("Save and Reload").click()
    await expect(view.result).to_have_text("Saved. Active from the next voice turn, as revision 2.")
    await expect(view.status).to_have_text("Saved and active")
    await view.expect_enabled()
    tuning = view.runtime.tuning
    assert (tuning.languages, tuning.values["webrtc_mode"]) == ({"it", "es"}, 3)
    assert 'reference_text = "assets/two.txt"' in view.config.read_text()


async def test_discard_and_leaving(view: SettingsPage) -> None:
    await view.end.fill("0.6")
    await view.page.get_by_role("link", name="Overview").click()
    await expect(view.page.locator("#settings-unsaved")).to_be_visible()
    await view.page.get_by_role("link", name=re.compile("^Settings")).click()
    await expect(view.end).to_have_value("0.6")
    await view.button("Discard").click()
    await expect(view.end).to_have_value("0.8")
    await expect(view.status).to_have_text("Saved and active")
    assert view.config.read_text() == CONFIG
    # Going back by hand is no change either.
    await view.end.fill("0.6")
    await view.end.fill("0.8")
    await view.expect_enabled()


async def test_editor_and_draft(view: SettingsPage) -> None:
    await view.end.fill("0.6")
    view.replace("= 0.8 ", "= 0.7 ")
    await expect(view.page.locator("#settings-elsewhere")).to_be_visible()
    await expect(view.end).to_have_value("0.6")
    await expect(view.row("voice.listening.end_silence")).to_contain_text("saved: 0.7 s")
    await view.button("Discard").click()
    await expect(view.end).to_have_value("0.7")
    # Offered without another save.
    await expect(view.page.locator("#settings-reloadable")).to_contain_text(END)
    assert view.runtime.tuning.revision == 1
    await view.expect_enabled("Reload")


async def test_stale_draft_replaces_nothing_unnoticed(view: SettingsPage) -> None:
    row = view.row("voice.listening.end_silence")
    await view.end.fill("0.6")
    view.replace("= 0.8 ", "= 0.7 ")
    # The page knows the new file, but the draft is still based on the old one.
    await expect(view.page.locator("#settings-elsewhere")).to_be_visible()
    await view.button("Reload").click()  # This must not make the draft look recent.
    await expect(view.result).to_contain_text("as revision 2")
    await view.button("Save").click()
    await expect(view.result).to_contain_text("the file has changed since you began to edit")
    assert view.config.read_text() == CONFIG.replace("= 0.8 ", "= 0.7 ")
    await expect(view.end).to_have_value("0.6")
    await expect(row).to_contain_text("saved: 0.7 s")

    await expect(view.page.locator("#settings-elsewhere")).to_be_hidden()
    await view.button("Save").click()  # Now with the other value in view.
    await expect(view.result).to_have_text("Saved.")
    assert view.config.read_text() == CONFIG.replace("= 0.8 ", "= 0.6 ")


async def test_refused_values(view: SettingsPage) -> None:
    await view.end.fill("9")
    await view.button("Save").click()  # The browser knows the limit.
    await view.end.fill("0.6")
    await view.page.get_by_label("Lead-in", exact=True).fill("3")
    await view.page.get_by_label("Pause after the lead-in").fill("3")
    await view.button("Save and Reload").click()
    problem = "“Lead-in” and “Pause after the lead-in” must not exceed 4.5 seconds together"
    await expect(view.result).to_have_text(f"Nothing was saved. {problem}")
    await expect(view.result).to_have_class("error")
    await expect(view.row("voice.listening.lead_in").locator(".error")).to_be_in_viewport()
    for name in ("lead_in", "lead_in_pause"):
        await expect(view.row(f"voice.listening.{name}").locator(".error")).to_have_text(problem)
    await view.page.get_by_label("Lead-in", exact=True).fill("1")
    await view.page.get_by_label("Speech recognition: address").fill("http://192.168.1.5:5001")
    await view.button("Save").click()
    await expect(view.result).to_contain_text("loopback")
    await view.button("Discard").click()
    for box in ("English", "Italian"):
        await view.page.get_by_label(box, exact=True).uncheck()
    await view.button("Save").click()
    await expect(view.page.locator(".voices > .setting-notes .error")).to_have_text(
        "at least one is needed"
    )
    await expect(view.status).to_have_text("1 unsaved change")
    assert view.config.read_text() == CONFIG


async def test_unusable_file(view: SettingsPage) -> None:
    view.config.write_text("[voice")
    await expect(view.status).to_have_text("File not usable")
    await expect(view.page.locator("#settings-problem")).to_contain_text("invalid TOML")
    view.config.write_text(CONFIG)
    await expect(view.status).to_have_text("Saved and active")

    # A draft waits until the file is repaired.
    await view.end.fill("0.6")
    view.config.write_text("[voice")
    await expect(view.page.locator("#settings-problem")).to_be_visible()
    await view.expect_enabled("Discard")
    view.config.write_text(CONFIG)
    await expect(view.end).to_have_value("0.6")
    await view.button("Save").click()
    await expect(view.result).to_have_text("Saved.")


async def test_voice_that_is_still_active(view: SettingsPage) -> None:
    async def answer(route) -> None:  # type: ignore[no-untyped-def]
        response = await route.fetch()
        await route.fulfill(json=await response.json() | {"voice_still_active": True})

    await expect(view.page.locator("#settings-voice-active")).to_be_hidden()
    await view.page.route("**/api/settings", answer)
    await expect(view.page.locator("#settings-voice-active")).to_contain_text(
        "Voice is still active"
    )


async def test_outage_keeps_the_draft(view: SettingsPage) -> None:
    await view.end.fill("0.6")
    await view.page.route("**/api/settings", lambda route: route.abort())
    await expect(view.status).to_have_text("Unknown")
    await view.page.unroute("**/api/settings")
    await expect(view.status).to_have_text("1 unsaved change")
    await expect(view.end).to_have_value("0.6")


async def test_lab_names_the_settings_it_uses(view: SettingsPage) -> None:
    view.replace("= 0.8 ", "= 0.7 ")
    await view.page.get_by_role("link", name="Lab").click()
    await expect(view.page.locator("#lab-settings")).to_be_hidden()
    await view.page.get_by_label("Listening").check()
    await expect(view.page.locator("#lab-settings")).to_have_text(
        "Uses revision 1. Saved changes are waiting for a reload. Settings"
    )


async def test_diagnostics_are_turned_on_and_cleared(view: SettingsPage) -> None:
    state = view.page.locator("#diagnostics-state")
    folder = view.config.parent / "data" / "voice-diagnostics"
    await expect(state).to_contain_text("Off")
    await expect(state).to_contain_text("No history")
    switch = view.page.get_by_label("Store voice turns")
    await expect(switch).not_to_be_checked()
    await switch.check()
    await view.page.get_by_label("Keep for").fill("48")
    await view.button("Save").click()
    await expect(view.result).to_have_text("Saved.")
    await expect(state).to_contain_text("Off")  # Saved is not active.
    assert not folder.exists()
    await view.button("Reload").click()
    await expect(view.result).to_have_text("Active now.")
    await expect(state).to_contain_text("Storing what is said")
    await expect(state).to_contain_text("KiB of 10.0 MiB used")
    assert list(folder.iterdir())

    await view.page.get_by_role("link", name="Activity").click()
    await expect(view.page.locator("#voice-stored")).to_contain_text("for 48 hours")
    await view.page.get_by_role("link", name=re.compile("^Settings")).first.click()

    view.page.once("dialog", lambda dialog: asyncio.ensure_future(dialog.dismiss()))
    await view.button("Clear history").click()
    assert list(folder.iterdir())
    view.page.once("dialog", lambda dialog: asyncio.ensure_future(dialog.accept()))
    await view.button("Clear history").click()
    await expect(state).to_contain_text("The history was deleted.")
    await expect(state).to_contain_text("Storing what is said")  # Not turned off.
    assert not list(folder.iterdir())

    await switch.uncheck()
    await view.button("Save and Reload").click()
    await expect(state).to_contain_text("Off")
    await view.page.get_by_role("link", name="Activity").click()
    await expect(view.page.locator("#voice-stored")).to_be_hidden()


async def test_volume_is_heard_before_it_is_saved(view: SettingsPage) -> None:
    """The browser asks for the number in the field. The sound itself is not checked."""
    asked: list[dict[str, object]] = []

    async def preview(route: Route) -> None:
        asked.append(route.request.post_data_json)
        if len(asked) == 3:
            await route.fulfill(status=503, json={"detail": "Speech synthesis failed: busy"})
            return
        await route.fulfill(body=recording(), content_type="audio/wav")

    await view.page.route("**/api/settings/voice-preview", preview)
    view.replace(
        'reference_text = "assets/one.txt"\n',
        'reference_text = "assets/one.txt"\n[voice.tts.language_voices.it]\n'
        'reference_audio = "assets/two.wav"\nreference_text = "assets/two.txt"\n',
    )
    await expect(view.page.get_by_label("Voice for Italian", exact=True)).to_have_value("two")
    await view.page.get_by_label("Volume for Italian", exact=True).fill("6")
    play = view.button("Play: Italian")
    failure = view.page.locator(".voice-row", has=play).locator(".error").last
    await play.click()
    await expect(play).to_have_text("Play")
    await view.button("Play: English").click()
    await expect(view.button("Play: English")).to_have_text("Play")
    assert asked == [
        {"language": "it", "volume_db": 6},
        {"language": "en", "volume_db": 0, "use_default": True},
    ]
    await expect(failure).to_be_empty()
    await play.click()
    await expect(failure).to_have_text("Speech synthesis failed: busy")
    # Nothing was saved until now.
    assert "volume_db" not in view.config.read_text()
    await expect(view.status).to_have_text("1 unsaved change")


async def test_a_voice_for_a_language(view: SettingsPage) -> None:
    voice = view.page.get_by_label("Voice for Spanish", exact=True)
    volume = view.page.get_by_label("Volume for Spanish", exact=True)
    await expect(voice.locator("option:checked")).to_have_text("Default voice (one)")
    await expect(volume).to_be_hidden()
    await view.page.get_by_label("Spanish", exact=True).check()
    await voice.select_option("two")
    await volume.fill("5")
    await expect(view.status).to_have_text("3 unsaved changes")
    await view.button("Save and Reload").click()
    await expect(view.status).to_have_text("Saved and active")
    assert 'languages = ["en", "it", "es"]' in view.config.read_text()
    assert "[voice.tts.language_voices.es]" in view.config.read_text()

    # Another voice starts at its own loudness, and the saved one gets its volume back.
    await voice.select_option("one")
    await expect(volume).to_have_value("0")
    await expect(voice).to_have_value("one")
    await voice.select_option("two")
    await expect(volume).to_have_value("5")
    await expect(view.button("Save")).to_be_disabled()
    await voice.select_option("")
    await expect(volume).to_be_hidden()
    # Also if nothing but a voice has changed.
    await view.button("Save and Reload").click()
    await expect(view.result).to_have_text("Saved. Active now.")
    assert "language_voices" not in view.config.read_text()


async def test_narrow_screen(view: SettingsPage) -> None:
    await view.page.set_viewport_size({"width": 390, "height": 800})
    width = "document.documentElement.scrollWidth <= innerWidth"
    assert await view.page.evaluate(width)
    await expect(view.end).to_be_visible()


async def test_a_script_of_another_version_is_not_taken_for_a_lost_connection(
    view: SettingsPage,
) -> None:
    labels = (FRONTEND / "js/settings/labels.js").read_text()
    assert labels.count('["diagnostics", ') == 1

    async def outdated(route: Route) -> None:
        body = labels.replace('["diagnostics", ', '["unknown", ')
        await route.fulfill(body=body, content_type="text/javascript")

    await view.page.route("**/js/settings/labels.js", outdated)
    await view.page.reload()
    unavailable = view.page.locator("#settings-unavailable")
    await expect(unavailable).to_contain_text("Reload the page without its cache")
    await expect(view.status).to_have_text("Unknown")
