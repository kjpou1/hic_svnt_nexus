"""Voice turns on the disk: limits, expiry, turning off, clearing and failing disks.

All words are synthetic.
"""

import asyncio
import json
import logging
import stat
import threading
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fixtures.satellite import eventually

from hic_svnt_nexus.core.events import DeviceControlEvent, DeviceStateChanged
from hic_svnt_nexus.devices.base import DeviceState
from hic_svnt_nexus.observability import diagnostics as module
from hic_svnt_nexus.observability.diagnostics import (
    MAX_RECORD_BYTES,
    DiagnosticsError,
    DiagnosticsPolicy,
    DiagnosticStore,
    HourlyFiles,
)
from hic_svnt_nexus.voice.content import TextName, TurnProgress
from hic_svnt_nexus.voice.models import StageRecord, VoiceTurnRecord

WORDS = "synthetic secret words"
START = datetime(2026, 12, 28, 7, 30, tzinfo=UTC)
ON = DiagnosticsPolicy(enabled=True)
OFF = DiagnosticsPolicy()
RECORD = VoiceTurnRecord(
    turn_id="a" * 32,
    device_id="donkey",
    started_at=START,
    seconds=2.0,
    outcome="not_understood",
    failed_stage="stt",
    failure="language_uncertain",
    settings_revision=3,
    settings={"end_silence": 0.8, "languages": ["en"]},
    stages=(StageRecord("listening", 0, 1.5), StageRecord("stt", 1.5, 0.5, "rejected")),
)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def pass_hours(self, hours: float) -> None:
        self.now += timedelta(hours=hours)


def unused() -> TurnProgress:
    raise AssertionError("only the live trace asks for this")


class Diagnostics:
    def __init__(self, folder: Path, policy: DiagnosticsPolicy, **options: Any) -> None:
        self.folder = folder
        self.clock = Clock()
        self.store = DiagnosticStore(
            policy, {"start_id": "s1"}, folder=folder, now=self.clock, **options
        )

    def add(self, text: str = WORDS) -> None:
        turn = self.store.begin(unused)
        if turn is not None:
            turn.note("transcript", text)
            turn.finish(RECORD)

    @property
    def lines(self) -> list[dict[str, Any]]:
        return [
            json.loads(line)
            for file in sorted(self.folder.glob("*"))
            for line in file.read_text(encoding="utf-8").splitlines()
        ]

    @property
    def turns(self) -> list[dict[str, Any]]:
        return [line for line in self.lines if line["kind"] == "turn"]

    @property
    def content(self) -> str:
        return "".join(f.read_text(encoding="utf-8") for f in self.folder.glob("*"))


@asynccontextmanager
async def running(
    tmp_path: Path, policy: DiagnosticsPolicy = ON, **options: Any
) -> AsyncGenerator[Diagnostics]:
    diagnostics = Diagnostics(tmp_path / "data" / "voice-diagnostics", policy, **options)
    diagnostics.store.start()
    try:
        yield diagnostics
    finally:
        await diagnostics.store.stop()


# Content


async def test_off_by_default_and_then_nothing_exists(tmp_path: Path) -> None:
    async with running(tmp_path, OFF) as diagnostics:
        assert diagnostics.store.begin(unused) is None
        diagnostics.store.add_event(DeviceControlEvent("donkey", "played"))
        assert await diagnostics.store.settle()
    assert not (tmp_path / "data").exists()


async def test_stored_turn_explains_itself(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.add()
        diagnostics.store.add_event(
            DeviceStateChanged("donkey", DeviceState.RECONNECTING, "timed out")
        )
        await diagnostics.store.settle()
        assert diagnostics.store.status().used_bytes > 0
    started, turn, event, stopped = diagnostics.lines
    assert (started["kind"], started["event"], stopped["event"]) == ("nexus", "started", "stopped")
    assert turn["nexus"] == {"start_id": "s1"}
    assert turn["texts"] == {"transcript": WORDS}
    facts = turn["turn"]
    assert facts["settings"] == {"end_silence": 0.8, "languages": ["en"]}
    assert (facts["settings_revision"], facts["failure"]) == (3, "language_uncertain")
    assert {stage["name"]: stage["outcome"] for stage in facts["stages"]} == {
        "listening": "completed",
        "stt": "rejected",
        "run": "not_reached",
        "tts": "not_reached",
        "playback": "not_reached",
        "tone": "not_reached",
    }
    assert event["details"] == {"state": "reconnecting", "error": "timed out"}
    [file] = diagnostics.folder.iterdir()
    assert file.name == "2026-12-28T07.jsonl"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert stat.S_IMODE(diagnostics.folder.stat().st_mode) == 0o700


async def test_long_and_invalid_text_is_cut_and_not_lost(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        turn = diagnostics.store.begin(unused)
        assert turn is not None
        names: tuple[TextName, ...] = ("transcript", "submitted", "reply")
        for name in names:
            turn.note(name, "😀" * 10_000)
        turn.note("detected_language", "\ud800")
        turn.finish(RECORD)
        diagnostics.add("x" * 4000)
        await diagnostics.store.settle()
        long, exact = diagnostics.turns
        assert long["shortened"] == list(names)
        assert len(long["texts"]["reply"]) >= 1000
        assert exact["shortened"] == []
        assert diagnostics.store.status().lost == 0
    assert max(len(line.encode()) for line in diagnostics.content.splitlines()) < MAX_RECORD_BYTES


# Limits


async def test_expiry_by_the_hour(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.add("first")
        await diagnostics.store.settle()
        # The hour of the first one ended at 08:00, so it may stay until 08:00 of the next day.
        diagnostics.clock.now = START + timedelta(hours=24, minutes=29)
        diagnostics.add("second")
        await diagnostics.store.settle()
        assert [turn["texts"]["transcript"] for turn in diagnostics.turns] == ["first", "second"]
        diagnostics.clock.now = START + timedelta(hours=24, minutes=30)
        diagnostics.add("third")
        await diagnostics.store.settle()
        assert [turn["texts"]["transcript"] for turn in diagnostics.turns] == ["second", "third"]


async def test_expiry_needs_no_turn_and_no_collection(tmp_path: Path) -> None:
    async with running(tmp_path, check_seconds=0.02) as diagnostics:
        diagnostics.add()
        diagnostics.store.configure(OFF)
        await diagnostics.store.settle()
        diagnostics.clock.now = START
        diagnostics.store.configure(ON)
        diagnostics.add()
        await diagnostics.store.settle()
        diagnostics.store.configure(OFF)
        await diagnostics.store.settle()
        assert WORDS in diagnostics.content  # Turning it off deletes nothing.
        diagnostics.clock.pass_hours(26)
        await eventually(lambda: not list(diagnostics.folder.iterdir()))
        assert diagnostics.store.status().oldest is None


async def test_old_files_expire_at_the_start(tmp_path: Path) -> None:
    async with running(tmp_path) as first:
        first.add()
    later = Diagnostics(first.folder, OFF)
    later.clock.pass_hours(26)
    later.store.start()
    await later.store.settle()
    assert list(first.folder.iterdir()) == []
    await later.store.stop()


def test_size_is_never_exceeded(tmp_path: Path) -> None:
    files, now = HourlyFiles(tmp_path / "x"), START
    foreign = tmp_path / "x" / "notes.txt"
    for number in range(60):
        files.append(b"%03d" % number + b"x" * 96 + b"\n", now, 1000)
        assert files.usage()[0] <= 1000
        now += timedelta(minutes=20)
    foreign.write_text("mine")
    kept = b"".join(f.read_bytes() for f in sorted(foreign.parent.glob("*.jsonl")))
    assert b"059" in kept
    files.append(b"y" * 998 + b"\n", now, 1000)  # Also the current file makes room.
    assert files.usage()[0] == 999
    files.clear()
    assert [file.name for file in foreign.parent.iterdir()] == ["notes.txt"]


async def test_shorter_time_applies_at_once(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.add()
        await diagnostics.store.settle()
        diagnostics.clock.pass_hours(5)
        diagnostics.store.configure(DiagnosticsPolicy(True, timedelta(hours=1)))
        await diagnostics.store.settle()
        assert WORDS not in diagnostics.content


# Turning off and clearing


class SlowDisk:
    """Lets the thread wait inside of a write until it is released."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.entered, self.released = threading.Event(), threading.Event()
        append = module.append_line

        def slow(path: Path, line: bytes) -> None:
            self.entered.set()
            assert self.released.wait(10)
            append(path, line)

        monkeypatch.setattr(module, "append_line", slow)


@pytest.mark.parametrize("action", ["off", "clear"])
async def test_nothing_waiting_or_running_is_stored_afterwards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    disk = SlowDisk(monkeypatch)
    async with running(tmp_path) as diagnostics:
        store = diagnostics.store
        await eventually(disk.entered.is_set)  # Writes the line about the start.
        diagnostics.add("waiting words")
        unfinished = store.begin(unused)
        assert unfinished is not None
        unfinished.note("transcript", "running words")
        if action == "off":
            store.configure(OFF)
            ending = asyncio.create_task(store.settle())
        else:
            ending = asyncio.create_task(store.clear())
        await asyncio.sleep(0.05)
        assert not ending.done()  # It does not claim more than is true.
        disk.released.set()
        await ending
        unfinished.finish(RECORD)
        assert await store.settle()
        assert "words" not in diagnostics.content
        assert store.status().lost == 0  # It was withdrawn, and not lost.
        if action == "clear":
            assert list(diagnostics.folder.iterdir()) == []
            assert store.status().used_bytes == 0
            diagnostics.add("new words")
            await store.settle()
            assert "new words" in diagnostics.content
        else:
            store.configure(ON)  # Does not bring back what began before.
            unfinished.finish(RECORD)
            await store.settle()
            assert "words" not in diagnostics.content


async def test_clear_works_while_off_and_reports_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.add()
        diagnostics.store.configure(OFF)
        diagnostics.store.configure(ON)
        diagnostics.add()
        await diagnostics.store.settle()
        diagnostics.store.configure(OFF)

        def fail(*_: object, **__: object) -> None:
            raise PermissionError(13, "Permission denied", str(diagnostics.folder))

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", fail)
            with pytest.raises(DiagnosticsError, match=r"Permission denied\)$") as caught:
                await diagnostics.store.clear()
        assert str(diagnostics.folder) not in str(caught.value)
        assert diagnostics.store.status().problem
        await diagnostics.store.clear()
        assert list(diagnostics.folder.iterdir()) == []
        assert diagnostics.store.status().problem is None


async def test_clear_that_takes_too_long_still_happens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "_CLEAR_TIMEOUT", 0.05)
    disk = SlowDisk(monkeypatch)
    async with running(tmp_path) as diagnostics:
        await eventually(disk.entered.is_set)
        with pytest.raises(DiagnosticsError, match="does not answer"):
            await diagnostics.store.clear()
        disk.released.set()
        await diagnostics.store.settle()
        assert list(diagnostics.folder.iterdir()) == []


# Failing disks


async def test_failing_disk_loses_only_records(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    folder = tmp_path / "data" / "voice-diagnostics"
    folder.parent.mkdir()
    folder.write_text("a file where the folder belongs")
    async with running(tmp_path) as diagnostics:
        diagnostics.add()
        await diagnostics.store.settle()
        status = diagnostics.store.status()
        assert status.lost == 2  # With the line about the start.
        assert status.problem
        folder.unlink()
        diagnostics.add()
        await diagnostics.store.settle()
        assert (diagnostics.store.status().problem, len(diagnostics.turns)) == (None, 1)
    assert diagnostics.lines[-1]["lost"] == 2
    assert WORDS not in caplog.text
    assert str(tmp_path) not in caplog.text


async def test_stuck_disk_delays_nobody_and_memory_is_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    disk = SlowDisk(monkeypatch)
    diagnostics = Diagnostics(tmp_path / "x", ON)
    diagnostics.store.start()
    await eventually(disk.entered.is_set)
    loop = asyncio.get_running_loop()
    began = loop.time()
    for _ in range(module.MAX_WAITING + 50):
        diagnostics.add()
    assert loop.time() - began < 0.5
    assert diagnostics.store.status().lost == 50
    await diagnostics.store.stop()
    assert loop.time() - began < 4
    disk.released.set()
    assert WORDS not in caplog.text


def test_nothing_shows_text_by_accident() -> None:
    write = module._Write(0, lambda: WORDS.encode())
    assert WORDS not in repr(write)
    with pytest.raises(TypeError) as caught:
        module._encode_value(Path(WORDS))
    assert WORDS not in str(caught.value)
