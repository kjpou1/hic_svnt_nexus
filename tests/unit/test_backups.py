"""The look at Time Machine at the start. No test asks the real one."""

import logging
import plistlib
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from hic_svnt_nexus.observability import backups
from hic_svnt_nexus.observability.backups import start_backup_check


class TimeMachine:
    """Answers like ``tmutil isexcluded -X``, also for what does not exist."""

    def __init__(self) -> None:
        self.excluded: set[Path] = set()
        self.commands: list[list[str]] = []
        self.failure: Exception | None = None
        self.output: bytes | None = None

    def run(self, command: list[str], **options: Any) -> subprocess.CompletedProcess[bytes]:
        self.commands.append(command)
        assert options["timeout"] <= 5
        if self.failure is not None:
            raise self.failure
        path = Path(command[-1])
        is_excluded = any(one in self.excluded for one in (path, *path.parents))
        answer = [{"Path": str(path), "IsExcluded": int(is_excluded)}]
        output = plistlib.dumps(answer) if self.output is None else self.output
        return subprocess.CompletedProcess(command, 0, output, b"")


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> TimeMachine:
    caplog.set_level(logging.DEBUG, logger=backups.__name__)
    machine = TimeMachine()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", machine.run)
    return machine


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "data" / "voice-diagnostics"
    path.mkdir(parents=True)
    return path


def check(folder: Path, *, is_storing: bool = False) -> None:
    thread = start_backup_check(folder, is_storing=is_storing)
    assert thread is not None and thread.daemon
    thread.join(5)
    assert not thread.is_alive()


def levels(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.levelname for record in caplog.records]


def test_an_included_folder_is_a_warning(
    machine: TimeMachine, folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    check(folder)
    assert levels(caplog) == ["WARNING"]
    assert str(folder) in caplog.text and "docs/configuration.md" in caplog.text
    # It only asks, and as the user who runs Nexus.
    assert machine.commands == [["/usr/bin/tmutil", "isexcluded", "-X", str(folder)]]


def test_an_excluded_folder_is_no_news(
    machine: TimeMachine, folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    machine.excluded.add(folder)
    check(folder)
    assert levels(caplog) == ["DEBUG"]


@pytest.mark.parametrize(
    ("parent_excluded", "is_storing", "level"),
    [(True, True, "DEBUG"), (False, True, "WARNING"), (False, False, "INFO")],
)
def test_a_missing_folder_is_judged_by_the_one_above(
    machine: TimeMachine,
    folder: Path,
    caplog: pytest.LogCaptureFixture,
    parent_excluded: bool,
    is_storing: bool,
    level: str,
) -> None:
    folder.rmdir()
    if parent_excluded:
        machine.excluded.add(folder.parent)
    check(folder, is_storing=is_storing)
    assert levels(caplog) == [level]
    assert machine.commands[0][-1] == str(folder.parent)
    assert not folder.exists()


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError("no tmutil"),
        PermissionError("not permitted"),
        subprocess.TimeoutExpired("tmutil", 5),
        subprocess.CalledProcessError(1, "tmutil"),
    ],
)
def test_an_unknown_state_is_a_reminder(
    machine: TimeMachine, folder: Path, caplog: pytest.LogCaptureFixture, failure: Exception
) -> None:
    machine.failure = failure
    check(folder)
    assert levels(caplog) == ["INFO"]
    assert "not known" in caplog.text and type(failure).__name__ in caplog.text


@pytest.mark.parametrize(
    "output",
    [b"", b"[Excluded]", plistlib.dumps([]), plistlib.dumps([{"IsExcluded": 7}])],
)
def test_an_answer_that_is_not_understood_is_a_reminder(
    machine: TimeMachine, folder: Path, caplog: pytest.LogCaptureFixture, output: bytes
) -> None:
    machine.output = output
    check(folder)
    assert levels(caplog) == ["INFO"]


def test_nobody_waits_for_a_slow_answer(
    machine: TimeMachine, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = threading.Event()

    def block(command: list[str], **_: object) -> None:
        answer.wait(5)
        raise subprocess.TimeoutExpired(command, 5)

    monkeypatch.setattr(subprocess, "run", block)
    begin = time.monotonic()
    thread = start_backup_check(folder, is_storing=True)
    assert time.monotonic() - begin < 1
    assert thread is not None and thread.is_alive()
    answer.set()
    thread.join(5)


def test_a_thread_that_cannot_start_is_a_reminder(
    machine: TimeMachine,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def fail(_: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail)
        assert start_backup_check(folder, is_storing=True) is None
    assert levels(caplog) == ["INFO"]


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_other_systems_are_not_asked(
    machine: TimeMachine,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    platform: str,
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    assert start_backup_check(folder, is_storing=True) is None
    assert machine.commands == [] and caplog.records == []
