"""Showing, saving and reloading settings, with a real file and a runtime that is not started."""

import asyncio
import json
import logging
import os
import stat
import tempfile
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

from hic_svnt_nexus.core import administration as module
from hic_svnt_nexus.core.administration import (
    EDITABLE,
    RELOADABLE,
    Json,
    Setting,
    SettingsAdministration,
    SettingsConflictError,
    SettingsRefusedError,
    SettingsState,
)
from hic_svnt_nexus.core.config import ConfigurationError, Settings, SettingsSource, VoiceConfig
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.core.speech import VoiceActivationError

EXAMPLE = Path(__file__).parents[2] / "config" / "nexus.example.toml"
SECRET = "synthetic-secret"
END = "voice.listening.end_silence"
CONFIG = """\
# A comment at the top.
[backend]
port = 8100  # mine

[[devices]]
id = "donkey"
name = "Donkey"
host = "donkey.local"
port = 16700

[voice]
enabled = true                # permits speech
languages = ["en", "it"]

[voice.listening]             # in seconds
end_silence = 0.8             # how long

[voice.vad]
detector = "webrtc"
[voice.vad.webrtc]
mode = 2

[voice.stt]
base_url = "http://127.0.0.1:5001"
[voice.tts]
base_url = "http://127.0.0.1:7500"
reference_audio = "assets/one.wav"
reference_text = "assets/one.txt"

[inference.profiles.cloud]
provider = "cloud"
adapter = "openai_compatible"
base_url = "https://example.com/v1"
api_key_env = "CLOUD_KEY"
"""

INFERENCE = """\
[inference]
enabled = true
active_profile = "home"
[inference.profiles.home]
provider = "ollama"
adapter = "ollama_native"
base_url = "http://127.0.0.1:11434"
model = "small"
"""


class Files:
    def __init__(self, folder: Path) -> None:
        self.config = folder / "nexus.toml"
        self.env = folder / ".env"
        self.config.write_text(CONFIG)
        (folder / "assets").mkdir()
        for name in ("one", "two"):
            (folder / f"assets/{name}.wav").write_bytes(b"recording")
            (folder / f"assets/{name}.txt").write_text(f"{SECRET} words")
        (folder / "assets/alone.wav").write_bytes(b"recording")

    def start(self, **options: str | int) -> SettingsAdministration:
        source = SettingsSource(self.config, self.env, **options)  # type: ignore[arg-type]
        return SettingsAdministration(source, NexusRuntime(source.load(), self.env))

    def replace(self, old: str, new: str) -> None:
        text = self.config.read_text()
        assert old in text
        self.config.write_text(text.replace(old, new))


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Files:
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.upper().startswith("NEXUS_"):
            monkeypatch.delenv(name)
    return Files(tmp_path)


def find(state: SettingsState, path: str) -> Setting:
    [setting] = [setting for setting in state.settings if setting.path == path]
    return setting


def differing(state: SettingsState) -> set[str]:
    return {setting.path for setting in state.settings if setting.differs}


async def identity(administration: SettingsAdministration) -> str:
    file = (await administration.state()).file
    assert file is not None
    return file


# Showing


async def test_every_setting_has_one_group_and_nothing_differs_at_the_start(files: Files) -> None:
    state = await files.start().state()
    paths = [setting.path for setting in state.settings]
    assert len(set(paths)) == len(paths)
    assert (state.problem, state.revision, differing(state)) == (None, 1, set())
    assert not state.voice_still_active
    assert {setting.group for setting in state.settings} == {
        "general", "devices", "voice", "skills", "diagnostics", "speech", "inference", "observability", "advanced",
    }  # fmt: skip
    assert find(state, "voice.tts.timeout").group == "speech"
    voices = {
        "voice.tts.reference_voice",
        # Also without a voice, so that one can be chosen.
        *(
            f"voice.tts.language_voices.{code}.{name}"
            for code in ("en", "it", "es")
            for name in ("reference_voice", "volume_db")
        ),
    }
    policies = {
        f"skills.{skill}.{name}"
        for skill in ("datetime", "date_calculation", "time_difference", "translation")
        for name in ("language_mode", "languages", "voice_mode", "voices")
    }
    assert [skill.name for skill in state.skills] == [
        "datetime",
        "date_calculation",
        "time_difference",
        "translation",
    ]
    reloadable = {s.path for s in state.settings if s.applies == "reload"}
    assert reloadable == {*RELOADABLE, *voices, *policies}
    assert {s.path for s in state.settings if s.editable} == {*EDITABLE, *voices, *policies}
    assert set(module.LANGUAGES) == set(VoiceConfig.model_fields["languages"].default)


def test_new_settings_need_a_group() -> None:
    assert {name.split(".")[0] for name in module._GROUPS} == set(Settings.model_fields)


async def test_limits_and_defaults_come_from_the_models(files: Files) -> None:
    state = await files.start().state()
    end = find(state, END)
    assert (end.default, end.limits) == (0.8, {"type": "number", "minimum": 0.2, "maximum": 3})
    seed = find(state, "voice.tts.seed")
    assert (seed.default, seed.required) == (None, False)
    assert seed.limits == {"type": "integer", "minimum": 1, "maximum": 1000}
    languages = find(state, "voice.languages")
    assert languages.limits == {"type": "array", "choices": ["en", "it", "es"]}
    assert languages.default == ["en", "it", "es"]
    assert find(state, "voice.stt.timeout").limits == {
        "type": "number",
        "above": 0,
        "maximum": 60,
    }
    assert find(state, "voice.stt.base_url").required


async def test_neither_keys_nor_the_voice_are_shown(
    files: Files, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    administration = files.start()
    state = await administration.state()
    assert find(state, "inference.profiles.cloud.api_key_env").active == "missing"
    monkeypatch.setenv("CLOUD_KEY", SECRET)
    state = await administration.state()
    assert find(state, "inference.profiles.cloud.api_key_env").active == "available"
    assert find(state, "voice.tts.reference_voice").active == "one"
    await administration.reload(state.file or "")
    shown = repr(state) + caplog.text
    assert "CLOUD_KEY" not in shown
    assert SECRET not in shown
    assert "assets" not in shown
    assert str(files.config.parent) not in shown

    # A key in the wrong place.
    files.replace('"CLOUD_KEY"', f'"{SECRET}"')
    assert SECRET not in repr(await administration.state())
    files.replace("port = 8100", f'{SECRET} = "{SECRET}"')
    state = await administration.state()
    assert state.problem is not None
    assert SECRET not in repr(state)


async def test_overrides_name_their_source_and_never_ask_for_a_reload(
    files: Files, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NEXUS_VOICE__LISTENING__END_SILENCE", "0.5")
    monkeypatch.setenv("nexus_voice__vad", '{"webrtc": {"mode": 3}}')
    files.env.write_text("NEXUS_ASSISTANT__MAX_TURNS=7\nNEXUS_VOICE__LISTENING__END_SILENCE=0.6")
    administration = files.start(port=9000)
    state = await administration.state()
    assert differing(state) == set()
    end = find(state, END)
    assert (end.saved, end.active, end.editable) == (0.8, 0.5, False)
    names = {s.path: (s.override.source, s.override.name) for s in state.settings if s.override}
    assert names == {
        END: ("environment", "NEXUS_VOICE__LISTENING__END_SILENCE"),
        "voice.vad.webrtc.mode": ("environment", "NEXUS_VOICE__VAD"),
        "assistant.max_turns": (".env", "NEXUS_ASSISTANT__MAX_TURNS"),
        "backend.port": ("option", "--port"),
    }
    port = find(state, "backend.port")
    assert (port.saved, port.active) == (8100, 9000)
    with pytest.raises(SettingsRefusedError):
        await administration.change(await identity(administration), {END: 0.7}, False)


# Reloading


async def test_a_changed_file_is_shown_and_activated_only_on_request(files: Files) -> None:
    administration = files.start()
    runtime = administration._runtime
    before = runtime.tuning
    files.replace("end_silence = 0.8", "end_silence = 0.5")
    files.replace("mode = 2", "mode = 3")
    files.replace("port = 8100", "port = 8200")
    files.replace("enabled = true ", "enabled = false ")

    state = await administration.state()
    assert differing(state) == {END, "voice.vad.webrtc.mode", "backend.port", "voice.enabled"}
    assert state.voice_still_active
    assert runtime.tuning is before

    result = await administration.reload(state.file or "")
    assert (result.saved, result.activated, result.problem) == (False, True, None)
    state = await administration.state()
    assert differing(state) == {"backend.port", "voice.enabled"}
    assert state.voice_still_active
    assert state.revision == 2
    assert runtime.tuning.limits.end_silence == 500
    assert runtime.tuning.values["webrtc_mode"] == 3
    # Everything else is what it was built with, and an old snapshot never changes.
    assert runtime.settings.backend.port == 8100
    assert (before.revision, before.limits.end_silence) == (1, 800)


async def test_a_comment_changes_nothing(files: Files) -> None:
    administration = files.start()
    files.replace("# mine", "# yours")
    state = await administration.state()
    assert differing(state) == set()
    assert not (await administration.reload(state.file or "")).activated
    assert administration._runtime.tuning.revision == 1


def _fail(*_: object) -> None:
    raise VoiceActivationError("the detector cannot be used")


@pytest.mark.parametrize(
    "damage",
    [
        lambda file: file.write_text(CONFIG.replace("0.8 ", "99 ")),
        lambda file: file.write_text(CONFIG[:200] + "["),
        lambda file: file.write_text(CONFIG.replace("assets/one.wav", "assets/none.wav")),
        lambda file: file.write_text(CONFIG.replace("127.0.0.1:5001", "192.168.1.5:5001")),
    ],
)
async def test_an_unusable_file_leaves_everything_as_it_is(
    files: Files, damage: Callable[[Path], object], caplog: pytest.LogCaptureFixture
) -> None:
    administration = files.start()
    before = administration._runtime.tuning
    damage(files.config)
    state = await administration.state()
    assert state.problem
    assert find(state, END).active == 0.8
    with pytest.raises(SettingsRefusedError):
        await administration.reload(state.file or "")
    assert administration._runtime.tuning is before
    assert "the active ones stay" in caplog.text

    files.config.write_text(CONFIG.replace("0.8 ", "0.6 "))
    assert (await administration.reload(await identity(administration))).activated


async def test_a_missing_file(files: Files) -> None:
    administration = files.start()
    files.config.unlink()
    state = await administration.state()
    assert (state.file, state.problem) == (None, "the configuration file is missing")
    with pytest.raises((SettingsConflictError, SettingsRefusedError)):
        await administration.reload("x")


async def test_a_failing_detector_keeps_the_old_one(
    files: Files, monkeypatch: pytest.MonkeyPatch
) -> None:
    administration = files.start()
    before = administration._runtime.tuning
    monkeypatch.setattr(module, "create_tuning", _fail)
    result = await administration.change(await identity(administration), {END: 0.5}, True)
    assert (result.saved, result.activated) == (True, False)
    assert result.problem == "the detector cannot be used"
    assert administration._runtime.tuning is before
    assert differing(await administration.state()) == {END}


async def test_reload_of_another_version_is_refused(files: Files) -> None:
    administration = files.start()
    seen = await identity(administration)
    files.replace("end_silence = 0.8", "end_silence = 0.5")
    with pytest.raises(SettingsConflictError):
        await administration.reload(seen)
    assert administration._runtime.tuning.revision == 1


async def test_diagnostics_are_activated_without_a_new_revision(
    files: Files, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    administration = files.start()
    runtime = administration._runtime
    assert not runtime.diagnostics.status().enabled
    names = {"enabled": True, "retention_hours": 48, "max_megabytes": 2}
    changes = {f"voice.diagnostics.{name}": value for name, value in names.items()}
    await administration.change(await identity(administration), changes, False)
    assert not runtime.diagnostics.status().enabled  # Saved, but not active.
    assert (await administration.reload(await identity(administration))).activated
    status = runtime.diagnostics.status()
    assert (status.enabled, status.retention_hours, status.max_bytes) == (True, 48, 2 * 1024**2)
    assert runtime.tuning.revision == 1  # Voice behaves as before.
    assert "store what is said" in caplog.text

    off = {"voice.diagnostics.enabled": False, END: 0.6}
    await administration.change(await identity(administration), off, True)
    assert not runtime.diagnostics.status().enabled
    assert runtime.tuning.revision == 2


async def test_inference_diagnostics_have_a_switch_of_their_own(
    files: Files, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    administration = files.start()
    diagnostics = administration._runtime.diagnostics
    name = "observability.inference_diagnostics.enabled"
    [setting] = [s for s in (await administration.state()).settings if s.path == name]
    assert (setting.group, setting.applies, setting.editable) == ("diagnostics", "reload", True)
    assert (setting.active, setting.default) == (False, False)
    assert diagnostics.begin_run() is None
    await administration.change(await identity(administration), {name: True}, True)
    assert diagnostics.begin_run() is not None
    assert not diagnostics.status().enabled  # Voice turns stay as they were.
    assert "store what models are sent and answer" in caplog.text
    await administration.change(await identity(administration), {name: False}, True)
    assert diagnostics.begin_run() is None
    assert administration._runtime.tuning.revision == 1


# Saving


async def test_saving_keeps_every_other_line(files: Files) -> None:
    files.config.chmod(0o640)
    administration = files.start()
    result = await administration.change(
        await identity(administration), {END: 0.7, "voice.vad.webrtc.mode": 3}, False
    )
    assert (result.saved, result.activated) == (True, False)
    assert files.config.read_text() == CONFIG.replace("= 0.8 ", "= 0.7 ").replace(
        "mode = 2", "mode = 3"
    )
    assert stat.S_IMODE(files.config.stat().st_mode) == 0o640
    assert files.config.with_name("nexus.toml.bak").read_text() == CONFIG
    assert administration._runtime.tuning.revision == 1
    assert differing(await administration.state()) == {END, "voice.vad.webrtc.mode"}
    assert sorted(p.name for p in files.config.parent.iterdir()) == [
        "assets", "nexus.toml", "nexus.toml.bak",
    ]  # fmt: skip


async def test_the_example_keeps_its_comments(files: Files) -> None:
    """With its voice section in use, as somebody would who copies it."""
    text = EXAMPLE.read_text()
    start, end = text.index("# [voice]"), text.index("\n\n", text.index("# seed = 7"))
    voice = "\n".join(line.removeprefix("# ") for line in text[start:end].splitlines())
    voice = voice.replace("assets/en-donkey", "assets/one")
    text = text[:start] + voice + text[end:]
    files.config.write_text(text)
    administration = files.start()
    changes = {END: 0.7, "voice.tts.seed": 9, "voice.tts.reference_voice": "two"}
    await administration.change(await identity(administration), changes, False)
    before, after = text.splitlines(), files.config.read_text().splitlines()
    assert len(before) == len(after)
    changed = [new for old, new in zip(before, after, strict=True) if old != new]
    assert len(changed) == 4
    assert all("#" in line for line in changed if "seed" in line or "end_silence" in line)


async def test_save_and_reload(files: Files, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    administration = files.start()
    result = await administration.change(
        await identity(administration), {END: 0.6, "voice.languages": ["es"]}, True
    )
    assert (result.saved, result.activated, result.problem) == (True, True, None)
    tuning = administration._runtime.tuning
    assert (tuning.revision, tuning.limits.end_silence, tuning.languages) == (2, 600, {"es"})
    assert "end_silence (was 0.8)" in caplog.text


async def test_new_sections_and_removed_settings(files: Files) -> None:
    administration = files.start()
    timeout = "voice.stt.timeout"
    files.replace("[voice.listening]             # in seconds\nend_silence = 0.8", "# ")
    await administration.change(await identity(administration), {END: 0.6, timeout: 5}, False)
    saved = tomllib.loads(files.config.read_text())["voice"]
    assert (saved["listening"], saved["stt"]["timeout"]) == ({"end_silence": 0.6}, 5)
    await administration.change(await identity(administration), {END: None}, False)
    assert find(await administration.state(), END).saved == 0.8


async def test_routing_by_a_model_waits_for_a_restart(files: Files) -> None:
    # Without a section in the file.
    files.replace("[inference.profiles.cloud]", INFERENCE + "[inference.profiles.cloud]")
    administration = files.start()
    changes: dict[str, Json] = {"routing.llm.enabled": True, "routing.llm.timeout": 8}
    result = await administration.change(await identity(administration), changes, True)
    assert result.saved
    saved = tomllib.loads(files.config.read_text())["routing"]
    assert saved == {"llm": {"enabled": True, "timeout": 8}}
    enabled = find(await administration.state(), "routing.llm.enabled")
    assert (enabled.group, enabled.applies) == ("inference", "restart")
    assert (enabled.saved, enabled.active, enabled.differs) == (True, False, True)


async def test_routing_by_a_model_needs_inference_and_time(files: Files) -> None:
    administration = files.start()
    before = files.config.read_text()
    with pytest.raises(SettingsRefusedError, match="inference"):
        changes: dict[str, Json] = {"routing.llm.enabled": True}
        await administration.change(await identity(administration), changes, False)
    assert files.config.read_text() == before
    files.replace("[inference.profiles.cloud]", INFERENCE + "[inference.profiles.cloud]")
    before = files.config.read_text()
    with pytest.raises(SettingsRefusedError, match="step_timeout"):
        changes = {"routing.llm.enabled": True, "routing.llm.timeout": 60}
        await administration.change(await identity(administration), changes, False)
    assert files.config.read_text() == before


async def test_a_voice_is_chosen_by_name(files: Files) -> None:
    administration = files.start()
    assert module.list_voices() == ["one", "two"]
    voice = "voice.tts.reference_voice"
    await administration.change(await identity(administration), {voice: "two"}, True)
    saved = tomllib.loads(files.config.read_text())["voice"]["tts"]
    assert (saved["reference_audio"], saved["reference_text"]) == (
        "assets/two.wav",
        "assets/two.txt",
    )
    setting = find(await administration.state(), voice)
    assert (setting.saved, setting.active, setting.applies) == ("two", "two", "reload")
    for name in ("alone", "../nexus", "/etc/passwd", ""):
        with pytest.raises(SettingsRefusedError):
            await administration.change(await identity(administration), {voice: name}, False)
    files.replace("assets/two.txt", "assets/one.txt")
    assert find(await administration.state(), voice).saved == "custom"


@pytest.mark.parametrize(
    ("changes", "place"),
    [
        ({END: 99}, END),
        ({END: "0.7"}, END),
        ({END: True}, END),
        ({END: float("nan")}, ""),
        ({"voice.listening.lead_in": 3, "voice.listening.lead_in_pause": 3}, "voice.listening"),
        ({"voice.languages": []}, "voice.languages"),
        ({"voice.languages": ["fr"]}, "voice.languages.0"),
        ({"voice.vad.webrtc.mode": 1.0}, "voice.vad.webrtc.mode"),
        ({"voice.diagnostics.enabled": 1}, "voice.diagnostics.enabled"),
        ({"voice.diagnostics.max_megabytes": 51}, "voice.diagnostics.max_megabytes"),
        ({"voice.stt.base_url": None}, "voice.stt.base_url"),
        ({"voice.stt.base_url": "http://192.168.1.5:5001"}, ""),
        ({"voice.stt.base_url": f"http://me:{SECRET}@127.0.0.1"}, "voice.stt.base_url"),
        ({"voice.enabled": False}, "voice.enabled"),
        ({"voice.tts.reference_audio": "/etc/passwd"}, ""),
        ({"backend.host": "0.0.0.0"}, "backend.host"),
        ({SECRET: 1}, ""),
        ({END: 0.7, "backend.port": 1}, "backend.port"),
    ],
)
async def test_refused_changes_write_nothing(
    files: Files, changes: dict[str, object], place: str, caplog: pytest.LogCaptureFixture
) -> None:
    administration = files.start()
    with pytest.raises(SettingsRefusedError) as caught:
        await administration.change(
            await identity(administration),
            changes,  # type: ignore[arg-type]
            True,
        )
    assert caught.value.problems[0][0] == place
    assert SECRET not in str(caught.value) + caplog.text
    assert str(caught.value) in caplog.text  # So that the log says why.
    assert files.config.read_text() == CONFIG
    assert not files.config.with_name("nexus.toml.bak").exists()
    assert administration._runtime.tuning.revision == 1


async def test_a_change_by_an_editor_is_never_overwritten(
    files: Files, monkeypatch: pytest.MonkeyPatch
) -> None:
    administration = files.start()
    seen = await identity(administration)
    edited = CONFIG.replace("# mine", "# yours")
    files.config.write_text(edited)
    with pytest.raises(SettingsConflictError):
        await administration.change(seen, {END: 0.7}, True)
    assert files.config.read_text() == edited

    # Also while the new file is being checked.
    def interfere(_: object) -> None:
        files.config.write_text(CONFIG)

    seen = await identity(administration)
    monkeypatch.setattr(module, "check_activation", interfere)
    with pytest.raises(SettingsConflictError):
        await administration.change(seen, {END: 0.7}, True)
    assert files.config.read_text() == CONFIG


@pytest.mark.parametrize("step", ["mkstemp", "fsync", "replace", "second replace"])
async def test_a_failure_while_writing_leaves_the_old_file(
    files: Files, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    administration = files.start()
    seen = await identity(administration)
    replace, calls = os.replace, 0

    def fail(*arguments: object, **_: object) -> None:
        nonlocal calls
        calls += 1
        if step == "second replace" and calls == 1:
            replace(*arguments)  # type: ignore[arg-type]
            return
        raise OSError(28, "No space left", str(files.config))

    name = step.split()[-1]
    monkeypatch.setattr(tempfile if name == "mkstemp" else os, name, fail)
    with pytest.raises(SettingsRefusedError, match="cannot be written") as caught:
        await administration.change(seen, {END: 0.7}, True)
    assert str(files.config) not in str(caught.value)
    assert files.config.read_text() == CONFIG
    assert not list(files.config.parent.glob(".nexus-*"))


async def test_a_link_stays_a_link(files: Files, tmp_path: Path) -> None:
    target = tmp_path / "assets" / "real.toml"
    files.config.rename(target)
    files.config.symlink_to(target)
    administration = files.start()
    await administration.change(await identity(administration), {END: 0.7}, False)
    assert files.config.is_symlink()
    assert "end_silence = 0.7" in target.read_text()


async def test_only_one_of_two_simultaneous_changes_wins(files: Files) -> None:
    administration = files.start()
    seen = await identity(administration)
    results = await asyncio.gather(
        administration.change(seen, {END: 0.6}, True),
        administration.change(seen, {END: 0.7}, True),
        return_exceptions=True,
    )
    assert [isinstance(result, SettingsConflictError) for result in results] == [False, True]
    assert administration._runtime.tuning.limits.end_silence == 600


async def test_an_abandoned_request_does_not_release_the_lock(files: Files) -> None:
    administration = files.start()
    seen = await identity(administration)
    first = asyncio.create_task(administration.change(seen, {END: 0.6}, True))
    await asyncio.sleep(0)
    first.cancel()
    with pytest.raises(SettingsConflictError):
        await administration.change(seen, {END: 0.7}, True)
    assert administration._runtime.tuning.limits.end_silence == 600


def test_problems_name_settings_and_no_values(files: Files) -> None:
    files.replace("= 0.8 ", f'= "{SECRET}" ')
    with pytest.raises(ConfigurationError) as caught:
        SettingsSource(files.config).load()
    assert caught.value.problems == ((END, "float_parsing"),)
    assert SECRET not in json.dumps(caught.value.problems)


async def test_voices_by_language_are_shown_without_their_folder_and_kept(files: Files) -> None:
    section = (
        "\n[voice.tts.language_voices.it]\n"
        'reference_audio = "assets/one.wav"\nreference_text = "assets/one.txt"\n'
    )
    files.config.write_text(files.config.read_text() + section)
    administration = files.start()
    state = await administration.state()
    shown = find(state, "voice.tts.language_voices.it.reference_voice")
    assert (shown.active, shown.editable) == ("one", True)
    volume = "voice.tts.language_voices.it.volume_db"
    assert (find(state, volume).active, find(state, volume).editable) == (0, True)
    await administration.change(state.file or "", {"voice.tts.seed": 9}, reload=False)
    assert section in files.config.read_text()
    with pytest.raises(SettingsRefusedError):
        await administration.change(await identity(administration), {volume: 21}, reload=False)


async def test_a_language_gets_changes_and_loses_its_voice(files: Files) -> None:
    folder = files.config.parent / "assets/voice-references"
    folder.mkdir()
    for name in ("it-IT-anna.wav", "it-IT-anna.txt", "one.wav", "one.txt"):
        (folder / name).write_text("words")
    # Of two with the same name, only the first can be chosen.
    assert module.list_voices() == ["it-IT-anna", "one", "two"]
    administration = files.start()
    voice, volume = (f"voice.tts.language_voices.it.{n}" for n in ("reference_voice", "volume_db"))

    async def change(changes: dict[str, module.Json]) -> dict[str, object]:
        await administration.change(await identity(administration), changes, reload=False)
        return tomllib.loads(files.config.read_text())["voice"]["tts"].get("language_voices", {})

    anna = "assets/voice-references/it-IT-anna"
    assert await change({voice: "it-IT-anna", volume: 4}) == {
        "it": {"reference_audio": f"{anna}.wav", "reference_text": f"{anna}.txt", "volume_db": 4}
    }
    setting = find(await administration.state(), voice)
    assert (setting.saved, setting.active, setting.applies) == ("it-IT-anna", None, "reload")
    with pytest.raises(SettingsRefusedError):
        await change({voice: "../nexus"})
    # A volume needs a voice.
    with pytest.raises(SettingsRefusedError):
        await change({"voice.tts.language_voices.es.volume_db": 3})

    files.replace("[voice.tts.language_voices.it]", "[voice.tts.language_voices.it]  # mine")
    files.replace("[inference.profiles.cloud]", "# About the models.\n[inference.profiles.cloud]")
    assert await change({voice: None}) == {}
    assert find(await administration.state(), voice).saved is None
    text = files.config.read_text()
    assert "# About the models." in text
    assert "language_voices" not in text


async def test_voices_are_replaced_without_a_restart(files: Files) -> None:
    administration = files.start()
    runtime = administration._runtime
    tts = runtime.text_to_speech
    assert tts is not None
    voice, volume = (f"voice.tts.language_voices.it.{n}" for n in ("reference_voice", "volume_db"))
    seed = "voice.tts.seed"
    result = await administration.change(
        await identity(administration), {voice: "two", volume: 3, seed: 9}, reload=True
    )
    assert (result.saved, result.activated, result.problem) == (True, True, None)
    # The same adapter, which counts its requests, and no other setting of it.
    assert runtime.text_to_speech is tts
    assert (tts.voice_for("it"), tts.voice_for("en")) == ("two", "one")
    state = await administration.state()
    assert (differing(state), state.revision) == ({seed}, 1)

    # A recording that cannot be used keeps the active voices.
    (files.config.parent / "assets/one.txt").write_text("")
    with pytest.raises(SettingsRefusedError):
        await administration.change(await identity(administration), {voice: "one"}, reload=True)
    assert tts.voice_for("it") == "two"
    (files.config.parent / "assets/one.txt").write_text("words")
    await administration.change(await identity(administration), {voice: None}, reload=True)
    assert tts.voice_for("it") == "one"
