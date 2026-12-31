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
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fixtures.satellite import eventually
from pydantic import TypeAdapter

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
from hic_svnt_nexus.observability.secrets import REMOVED, SecretFilter
from hic_svnt_nexus.observability.turn_history import MAX_LISTED, TurnFilter, read_turn
from hic_svnt_nexus.voice.content import TextName, TurnProgress
from hic_svnt_nexus.voice.models import StageRecord, VoiceTurnRecord
from hic_svnt_nexus.voice.speech import LanguageProbabilities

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

    def add(self, text: str = WORDS, **changes: Any) -> None:
        turn = self.store.begin(unused)
        if turn is not None:
            turn.note("transcript", text)
            turn.finish(replace(RECORD, **({"started_at": self.clock.now} | changes)))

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


async def test_secrets_in_a_turn_are_removed_and_counted(tmp_path: Path) -> None:
    key = "sk-0123456789abcdef0123"
    async with running(tmp_path, secrets=SecretFilter(["own-key-0123"])) as diagnostics:
        turn = diagnostics.store.begin(unused)
        assert turn is not None
        turn.note("transcript", f"my key is {key}")
        turn.note("reply", "it is own-key-0123")
        turn.finish(RECORD)
        diagnostics.add(turn_id="b" * 32)
        await diagnostics.store.settle()
        [redacted, original] = diagnostics.turns
        assert redacted["texts"] == {
            "transcript": f"my key is {REMOVED}",
            "reply": f"it is {REMOVED}",
        }
        assert redacted["secrets_removed"] == 2
        assert (original["texts"], original["secrets_removed"]) == ({"transcript": WORDS}, 0)
        assert key not in diagnostics.content
        found = await diagnostics.store.find(RECORD.turn_id)
        assert found is not None
        assert found.turn.secrets_removed == 2


async def test_no_part_of_a_key_is_left_by_cutting(tmp_path: Path) -> None:
    key = "sk-0123456789abcdef0123"
    async with running(tmp_path) as diagnostics:
        # The whole key arrives, and cutting at 1000 characters would divide it.
        turn = diagnostics.store.begin(unused)
        assert turn is not None
        turn.note("transcript", "x" * 989 + " " + key + "😀" * 2500)
        turn.note("submitted", "\x01" * 4000)
        turn.note("reply", "\x01" * 4000)
        turn.note("detected_language", "\x01" * 4000)
        turn.finish(RECORD)
        await diagnostics.store.settle()
        [stored] = diagnostics.turns
        assert len(stored["texts"]["reply"]) == 1000
        assert "sk-" not in diagnostics.content
        assert "transcript" in stored["shortened"]


def test_turns_from_before_say_that_nobody_looked() -> None:
    line = {
        "turn": json.loads(TypeAdapter(VoiceTurnRecord).dump_json(RECORD)),
        "nexus": {"start_id": "s"},
        "recorded_at": START.isoformat(),
        "texts": {},
        "shortened": [],
    }
    assert read_turn(line).secrets_removed is None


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
        assert diagnostics.store.status().deletion_problem
        await diagnostics.store.clear()
        assert list(diagnostics.folder.iterdir()) == []
        assert diagnostics.store.status().deletion_problem is None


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


async def test_expiry_that_fails_while_idle_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async with running(tmp_path, check_seconds=0.02) as diagnostics:
        diagnostics.add()
        await diagnostics.store.settle()

        def fail(*_: object, **__: object) -> None:
            raise PermissionError(13, "Permission denied", str(tmp_path))

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", fail)
            diagnostics.clock.pass_hours(26)
            # Without any record, and also while collection is off.
            await eventually(lambda: diagnostics.store.status().deletion_problem)
            diagnostics.store.configure(OFF)
            await diagnostics.store.settle()
            status = diagnostics.store.status()
            assert status.deletion_problem == "PermissionError (Permission denied)"
            assert status.problem is None  # Storing itself is not affected.
            # What should be gone is not shown either.
            assert (await diagnostics.store.search(TurnFilter())).matching == 0
        await eventually(lambda: diagnostics.store.status().deletion_problem is None)
        assert list(diagnostics.folder.iterdir()) == []
    assert caplog.text.count("Deleting voice diagnostics failed") == 1
    assert str(tmp_path) not in caplog.text


async def test_waiting_for_the_disk_does_not_extend_the_retention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    disk = SlowDisk(monkeypatch)
    async with running(tmp_path) as diagnostics:
        await eventually(disk.entered.is_set)
        diagnostics.add("early words")
        diagnostics.clock.pass_hours(5)
        diagnostics.add("later words")
        diagnostics.clock.pass_hours(20)  # 25 h after the first, 20 h after the second.
        disk.released.set()
        await diagnostics.store.settle()
        assert "early words" not in diagnostics.content
        assert "later words" in diagnostics.content
        # In the hour in which it was recorded, and not in the one in which it was written.
        assert [file.name for file in diagnostics.folder.iterdir()] == ["2026-12-28T12.jsonl"]
        assert diagnostics.store.status().lost == 0


# Reading


async def test_a_turn_is_found_by_its_run(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.add(turn_id="1" * 32, run_id="ab" * 16)
        diagnostics.add(turn_id="2" * 32, run_id="cd" * 16)
        diagnostics.add(turn_id="3" * 32, run_id=None)
        for run, expected in (("ab" * 16, ["1" * 32]), ("cdc", ["2" * 32]), ("ba", [])):
            result = await diagnostics.store.search(TurnFilter(run_prefix=run))
            assert [turn.record.turn_id for turn in result.turns] == expected


async def test_a_search_by_run_keeps_the_other_choices(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.add(turn_id="1" * 32, run_id="ab" * 16)
        diagnostics.add(turn_id="2" * 32, run_id="cd" * 16, device_id="hall")
        # With a complete identifier too. Only ``run_id`` is about one turn alone.
        for wanted, devices in (
            (TurnFilter(run_prefix="ab" * 16), ("donkey", "hall")),
            (TurnFilter(run_id="ab" * 16), ("donkey",)),
        ):
            found = await diagnostics.store.search(wanted)
            assert (found.matching, found.devices) == (1, devices)


async def test_filters_alone_and_combined(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.add(turn_id="1" * 32)
        diagnostics.clock.pass_hours(2)
        good: dict[str, Any] = {"outcome": "answered", "failure": None, "failed_stage": None}
        good["stages"] = (StageRecord("run", 1, 0.1), StageRecord("tts", 1.1, 0.2))
        diagnostics.add(turn_id="2" * 32, response_seconds=2.0, playback="played", **good)
        diagnostics.add(turn_id="3" * 32, device_id="other", settings={"end_silence": 0.5})
        diagnostics.add(turn_id="4" * 32, outcome="failed", failure="timeout", settings=None)

        async def found(**wanted: Any) -> str:
            result = await diagnostics.store.search(TurnFilter(**wanted))
            assert result.matching == len(result.turns)
            return "".join(sorted(turn.record.turn_id[0] for turn in result.turns))

        assert await found() == "1234"
        assert await found(device="other") == "3"
        assert await found(outcome="answered") == "2"
        assert await found(outcome="unanswered") == "134"
        assert await found(outcome="failed") == "4"
        assert await found(reason="language_uncertain") == "13"
        assert await found(reason="language_uncertain", device="donkey") == "1"
        assert await found(since=START + timedelta(hours=1)) == "234"
        assert await found(until=START + timedelta(hours=1)) == "1"
        everything = await diagnostics.store.search(TurnFilter(outcome="answered"))
        assert everything.devices == ("donkey", "other")
        assert everything.reasons == ("language_uncertain", "timeout")
        assert WORDS not in repr(everything)

        # Not narrowed by the outcome, or a comparison would show successes only.
        by_value = {s.values["end_silence"]: s for s in everything.configurations}
        assert set(by_value) == {0.8, 0.5}
        same = by_value[0.8]
        assert (same.turns, same.playback_confirmed) == (2, 1)
        assert same.median_response_seconds == 2.0
        assert (dict(same.reasons), same.revisions) == ({"language_uncertain": 1}, (3,))
        assert await found(configuration=same.configuration) == "12"


async def test_configurations_are_compared_by_value_across_starts(tmp_path: Path) -> None:
    """Revision 1 of two starts may differ, and two revisions may be the same."""
    folder = tmp_path / "x"
    for start, revision, silence in (("a", 1, 0.8), ("b", 1, 0.5), ("b", 2, 0.8)):
        diagnostics = Diagnostics(folder, ON)
        diagnostics.store._context["start_id"] = start
        diagnostics.store.start()
        diagnostics.add(settings_revision=revision, settings={"end_silence": silence})
        result = await diagnostics.store.search(TurnFilter())
        await diagnostics.store.stop()
    found = {s.values["end_silence"]: (s.turns, s.revisions) for s in result.configurations}
    assert found == {0.8: (2, (1, 2)), 0.5: (1, (1,))}


async def test_only_confirmed_playback_counts_as_success(tmp_path: Path) -> None:
    run, tts = StageRecord("run", 1, 0.1), StageRecord("tts", 1.1, 0.2)
    failed_run = replace(run, outcome="failed")
    no_failure: dict[str, Any] = {"failure": None, "failed_stage": None}
    answered: dict[str, Any] = {"outcome": "answered", "stages": (run, tts)} | no_failure
    turns: list[dict[str, Any]] = [
        answered | {"playback": "played", "response_seconds": 1.0},
        answered | {"playback": "cut", "response_seconds": 2.0},
        answered
        | {"playback": "unconfirmed", "failure": "not_acknowledged", "response_seconds": 3.0},
        # The connection was lost during playback.
        answered | {"outcome": "disconnected", "playback": "unconfirmed", "failure": "closed"},
        # Generated, but never synthesized.
        {
            "outcome": "failed",
            "failure": "timeout",
            "stages": (run, replace(tts, outcome="failed")),
        },
        # The device confirmed that it played a message about a failure, which is no answer.
        {
            "outcome": "failure_spoken",
            "failure": "model_busy",
            "playback": "played",
            "stages": (failed_run, tts),
            "response_seconds": 9.0,
        },
    ]
    async with running(tmp_path) as diagnostics:
        for number, turn in enumerate(turns):
            diagnostics.add(turn_id=str(number) * 32, **turn)
        everything = await diagnostics.store.search(TurnFilter())
        [summary] = everything.configurations
        assert (summary.turns, summary.generated, summary.synthesized) == (6, 5, 4)
        assert summary.playback_confirmed == 1
        assert (summary.playback_cut, summary.playback_unconfirmed) == (1, 2)
        assert summary.reasons == dict.fromkeys(
            ("playback_cut", "not_acknowledged", "closed", "timeout", "model_busy"), 1
        )
        assert summary.median_response_seconds == 2.0
        for outcome, expected in {"played": "0", "cut": "1", "unconfirmed": "2"}.items():
            found = await diagnostics.store.search(TurnFilter(outcome=outcome))
            assert [turn.record.turn_id[0] for turn in found.turns] == [expected]


async def test_a_list_says_when_its_first_turn_expires(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        assert (await diagnostics.store.search(TurnFilter())).expires_at is None
        diagnostics.add()
        diagnostics.clock.pass_hours(1)
        diagnostics.add()
        # Also if the filters hide it, because it is part of the comparison.
        found = await diagnostics.store.search(TurnFilter(outcome="answered"))
        assert (found.matching, found.expires_at) == (0, START + timedelta(hours=24))
        diagnostics.store.configure(replace(ON, retention=timedelta(hours=2)))
        found = await diagnostics.store.search(TurnFilter())
        assert found.expires_at == START + timedelta(hours=2)


async def test_the_turn_of_a_run_is_found_and_nothing_about_others(tmp_path: Path) -> None:
    run, other = "a" * 32, "b" * 32
    async with running(tmp_path) as diagnostics:
        diagnostics.add(turn_id="1" * 32, run_id=other, device_id="bedroom")
        # Rejected before anybody was asked.
        diagnostics.add(turn_id="2" * 32, run_id=None, device_id="hall", failure="timeout")
        diagnostics.clock.pass_hours(1)
        diagnostics.add(turn_id="3" * 32, run_id=run)
        found = await diagnostics.store.search(TurnFilter(run_id=run))
        assert [turn.record.turn_id for turn in found.turns] == ["3" * 32]
        assert found.matching == 1
        assert found.devices == ("donkey",)
        assert [summary.turns for summary in found.configurations] == [1]
        assert found.expires_at == START + timedelta(hours=25)
        assert WORDS not in repr(found)

        missing = await diagnostics.store.search(TurnFilter(run_id="c" * 32))
        assert (missing.turns, missing.matching, missing.devices) == ((), 0, ())
        assert (missing.configurations, missing.expires_at) == ((), None)

        # Turned off, what was stored can still be read until it expires.
        diagnostics.store.configure(replace(ON, enabled=False))
        assert (await diagnostics.store.search(TurnFilter(run_id=run))).matching == 1
        diagnostics.clock.pass_hours(24)
        diagnostics.clock.pass_hours(1)
        expired = await diagnostics.store.search(TurnFilter(run_id=run))
        assert (expired.matching, expired.expires_at) == (0, None)


async def test_one_turn_with_its_events(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.store.add_event(DeviceControlEvent("donkey", "too-early"))
        diagnostics.clock.now += timedelta(seconds=20)
        diagnostics.store.add_event(DeviceControlEvent("donkey", "played"))
        diagnostics.store.add_event(DeviceControlEvent("other", "played"))
        diagnostics.add()
        found = await diagnostics.store.find(RECORD.turn_id)
        assert found is not None
        assert found.turn.record.stages == RECORD.stages
        assert (found.turn.texts, found.turn.start_id) == ({"transcript": WORDS}, "s1")
        assert [event.details for event in found.events] == [{"type": "played"}]
        assert WORDS not in repr(found)
        assert await diagnostics.store.find("f" * 32) is None
        await diagnostics.store.clear()
        assert await diagnostics.store.find(RECORD.turn_id) is None
        assert (await diagnostics.store.search(TurnFilter())).turns == ()


async def test_language_probabilities_are_stored(tmp_path: Path) -> None:
    probabilities = LanguageProbabilities({"nl": 0.5, "en": 0.4}, {"en": 0.4, "it": None})
    async with running(tmp_path) as diagnostics:
        diagnostics.add(turn_id="1" * 32)
        diagnostics.add(language_probabilities=probabilities)
        found = await diagnostics.store.find(RECORD.turn_id)
        assert found is not None
        assert found.turn.record.language_probabilities == probabilities
        # Older records do not have the field at all.
        await diagnostics.store.settle()
        [file] = diagnostics.folder.iterdir()
        file.write_text(file.read_text().replace('"language_probabilities": null, ', ""))
        older = await diagnostics.store.find("1" * 32)
        assert older is not None
        assert older.turn.record.language_probabilities is None


async def test_expired_turns_are_not_shown_although_their_file_remains(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.add()
        await diagnostics.store.settle()
        diagnostics.clock.now = START + timedelta(hours=24, minutes=1)
        assert WORDS in diagnostics.content
        assert (await diagnostics.store.search(TurnFilter())).matching == 0
        assert await diagnostics.store.find(RECORD.turn_id) is None


async def test_reading_is_limited_and_survives_damage(tmp_path: Path) -> None:
    async with running(tmp_path) as diagnostics:
        diagnostics.add(turn_id="0" * 32)
        await diagnostics.store.settle()
        [file] = diagnostics.folder.iterdir()
        [line] = [text for text in file.read_text().splitlines() if '"turn"' in text]
        numbered = (line.replace("0" * 32, f"{n:032x}") for n in range(1, MAX_LISTED + 50))
        damage = [line[:80], "[]", "null", "\x00", line.replace("2.0", "NaN"), '{"kind": 1}']
        file.write_text("\n".join([*damage, line, *numbered]) + "\n")
        result = await diagnostics.store.search(TurnFilter())
        assert (len(result.turns), result.matching) == (MAX_LISTED, MAX_LISTED + 50)
        assert result.skipped_lines == len(damage)
        assert result.turns[0].record.turn_id == f"{MAX_LISTED + 49:032x}"


async def test_questions_to_a_stuck_disk_leave_room_for_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "_READ_TIMEOUT", 0.05)
    disk = SlowDisk(monkeypatch)
    async with running(tmp_path) as diagnostics:
        await eventually(disk.entered.is_set)
        for _ in range(module._MAX_READS):
            with pytest.raises(DiagnosticsError, match="does not answer"):
                await diagnostics.store.search(TurnFilter())
        with pytest.raises(DiagnosticsError, match="busy"):
            await diagnostics.store.search(TurnFilter())
        disk.released.set()
        await diagnostics.store.settle()
        monkeypatch.setattr(module, "_READ_TIMEOUT", 5)
        assert (await diagnostics.store.search(TurnFilter())).matching == 0


def test_nothing_shows_text_by_accident() -> None:
    write = module._Write("voice", 0, START, lambda: WORDS.encode())
    assert WORDS not in repr(write)
    with pytest.raises(TypeError) as caught:
        module._encode_value(Path(WORDS))
    assert WORDS not in str(caught.value)
