"""The search of the privacy check must be able to find what it looks for."""

import array
import math
import os
import random
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import httpx
import pytest
import speech_privacy_check as privacy

from hic_svnt_nexus.core.audio import AudioFormat
from hic_svnt_nexus.voice.speech import Speech, SpeechError

RECORDING = random.Random(5).randbytes(5000)
TRACES = privacy.Traces({"the phrase": "Walrus"}, {"the recording": privacy.samples_of(RECORDING)})


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    folder = tmp_path / "temporary"
    folder.mkdir()
    return folder


@pytest.fixture
def output(tmp_path: Path) -> Path:
    output = tmp_path / "service.log"
    output.write_text("an earlier walrus\n")
    return output


def test_only_new_output_is_searched_and_each_case_once(output: Path, folder: Path) -> None:
    places = privacy.Places([output], [folder])
    assert places.search(TRACES) == []
    with output.open("a") as file:
        file.write("a WALRUS\n")
    assert places.search(TRACES) == [f"the phrase in {output}"]
    assert places.search(TRACES) == []
    with output.open("a") as file:
        file.write("another walrus\n")
    assert places.search(TRACES) == [f"the phrase in {output}"]


def test_words_divided_between_two_searches_are_found(output: Path, folder: Path) -> None:
    places = privacy.Places([output], [folder])
    for part, found in (("wal", False), ("rus\n", True)):
        with output.open("a") as file:
            file.write(part)
        assert bool(places.search(TRACES)) is found


def test_new_files_are_searched_also_in_subfolders(output: Path, folder: Path) -> None:
    (folder / "old").write_bytes(RECORDING)
    os.utime(folder / "old", (1, 1))
    places = privacy.Places([output], [folder])
    (folder / "deep").mkdir()
    for part in (RECORDING, RECORDING[2000:]):  # Also if only a part was kept.
        (folder / "deep" / "rest.wav").write_bytes(b"header" + part)
        os.utime(folder / "deep" / "rest.wav")
        [finding] = places.search(TRACES)
        assert finding.startswith("the recording in ")
        assert finding.endswith("deep/rest.wav")


def test_silence_is_no_evidence() -> None:
    with pytest.raises(ValueError, match="distinctive"):
        privacy.samples_of(bytes(5000))
    assert all(any(sample) for sample in privacy.samples_of(bytes(2000) + RECORDING))


def test_addresses_of_listeners() -> None:
    output = "p12\nf4\nn127.0.0.1:5001\nf5\nn[::1]:5001\np13\nf4\nn*:5001\n"
    assert privacy.parse_listeners(output) == {12: ("127.0.0.1", "::1"), 13: ("*",)}


@pytest.mark.parametrize(
    ("address", "passed"), [("127.0.0.1", True), ("::1", True), ("*", False), ("0.0.0.0", False)]
)
def test_a_service_that_others_can_reach_fails(
    address: str, passed: bool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    program = tmp_path / "server.py"
    program.touch()
    monkeypatch.setattr(privacy, "listening", lambda port: {1: (address,)})
    process = privacy.Process(1, (address,), program.stat().st_mtime + 5, program, (), tmp_path)
    monkeypatch.setattr(privacy, "examine", lambda pid, addresses: process)
    report = privacy.Report()
    privacy.check_service("Any", "http://127.0.0.1:5001", report, needs_output=False)
    assert report.failed is not passed
    # Without a file to search, nothing is proven.
    report = privacy.Report()
    privacy.check_service("Any", "http://127.0.0.1:5001", report, needs_output=True)
    assert report.failed


def test_missing_or_outdated_service_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(privacy, "listening", lambda port: {})
    report = privacy.Report()
    assert privacy.check_service("Any", "http://127.0.0.1:5001", report, False) == []
    assert report.failed

    program = tmp_path / "server.py"
    program.touch()
    outdated = privacy.Process(
        1, ("127.0.0.1",), program.stat().st_mtime - 5, program, (program,), tmp_path
    )
    monkeypatch.setattr(privacy, "listening", lambda port: {1: ("127.0.0.1",)})
    monkeypatch.setattr(privacy, "examine", lambda pid, addresses: outdated)
    report = privacy.Report()
    privacy.check_service("Any", "http://127.0.0.1:5001", report, True)
    assert report.failed


def test_conversion_keeps_length_and_pitch() -> None:
    tone = array.array(
        "h", (round(9000 * math.sin(i / 24_000 * math.tau * 400)) for i in range(24_000))
    )
    converted = array.array(
        "h", privacy.to_recording(Speech(tone.tobytes(), AudioFormat(24_000, 2, 1)))
    )
    assert abs(len(converted) - 16_000) <= 1
    crossings = sum(a < 0 <= b for a, b in pairwise(converted))
    assert abs(crossings - 400) <= 1


# An incomplete search proves nothing


def verdict(places: privacy.Places, problem: str | None = None) -> bool:
    report = privacy.Report()
    privacy.judge(report, "case", problem, places.search(TRACES), places.skipped)
    return not report.failed


def test_only_a_finished_and_complete_search_passes(output: Path, folder: Path) -> None:
    places = privacy.Places([output], [folder])
    assert verdict(places)
    assert not verdict(places, "a service may still be working on it")
    (folder / "rest").write_bytes(RECORDING)
    assert not verdict(places)


@pytest.mark.parametrize("kind", ["file", "folder", "too large"])
def test_what_cannot_be_searched_fails_this_and_later_cases(
    kind: str, output: Path, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    places = privacy.Places([output], [folder])
    hidden = folder / "hidden"
    if kind == "folder":
        hidden.mkdir()
    else:
        hidden.write_bytes(RECORDING)
    if kind == "too large":
        monkeypatch.setattr(privacy, "_MAX_FILE_BYTES", 100)
    else:
        hidden.chmod(0)
    try:
        assert not verdict(places)
        assert places.skipped == {hidden.resolve()}
        assert not verdict(places)
    finally:
        hidden.chmod(0o700)


def shorten(output: Path) -> None:
    output.write_text("")


def replace(output: Path) -> None:
    output.rename(output.with_suffix(".1"))
    output.write_text("a new log that is longer than the old one\n")


@pytest.mark.parametrize("change", [shorten, replace, Path.unlink])
def test_output_that_was_exchanged_fails(
    change: Callable[[Path], None], output: Path, folder: Path
) -> None:
    places = privacy.Places([output], [folder])
    change(output)
    assert not verdict(places)


def test_a_deleted_or_missing_folder_is_no_gap(output: Path, folder: Path) -> None:
    places = privacy.Places([output], [folder, folder / "never"])
    folder.rmdir()
    assert verdict(places)


def test_the_age_of_a_copied_file_does_not_hide_it(output: Path, folder: Path) -> None:
    places = privacy.Places([output], [folder])
    (folder / "rest").write_bytes(RECORDING)
    os.utime(folder / "rest", (1, 1))
    assert not verdict(places)


@pytest.mark.parametrize(
    ("environment", "outputs", "complete"),
    [
        (" PATH=/bin PYTHONUNBUFFERED=1", ["service.log", "/dev/null"], True),
        (" PATH=/bin", ["service.log"], False),
        (" PATH=/bin PYTHONUNBUFFERED=1", ["service.log", "/dev/ttys001"], False),
        (" PATH=/bin PYTHONUNBUFFERED=1", ["service.log", "->0x1234"], False),
        ("", ["service.log"], False),
    ],
)
def test_output_that_is_not_complete_fails(
    environment: str,
    outputs: list[str],
    complete: bool,
    output: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    names = [str(output) if name == output.name else name for name in outputs]

    def run(*command: str) -> str:
        if command[0] == "lsof":
            found = [str(output.parent)] if "cwd" in command else names
            return "p1\n" + "".join(f"f1\nn{name}\n" for name in found)
        if "lstart=" in command:
            return "Mon Dec 28 11:05:13 2099"
        return "python service.log" + (environment if "-Eww" in command else "")

    monkeypatch.setattr(privacy, "run", run)
    monkeypatch.setattr(privacy, "listening", lambda port: {1: ("127.0.0.1",)})
    (output.parent / "python").touch()
    monkeypatch.chdir(output.parent)
    report = privacy.Report()
    privacy.check_service("Any", "http://127.0.0.1:5001", report, needs_output=True)
    assert report.failed is not complete


# A request that may not be finished proves nothing


class Service:
    """Uses processor time as told, in steps of the simulated clock."""

    def __init__(self, *steps: float | None) -> None:
        self.now, self.used = 0.0, 10.0
        self.steps = list(steps)
        self.ended = False

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        step = self.steps.pop(0) if self.steps else 0.0
        if step is None:
            self.ended = True
        else:
            self.used += step

    def work(self) -> privacy.Work:
        return privacy.Work(
            [1], lambda pid: None if self.ended else self.used, lambda: self.now, self.sleep
        )


async def nothing() -> None:
    return None


async def test_waits_until_the_service_is_quiet() -> None:
    # Works, pauses for less than the needed time, and works again.
    service = Service(0.1, *[0.0] * 8, 0.1)
    assert await privacy.conduct(nothing, None, service.work()) is None
    assert service.now >= 10 * 0.25 + 3


async def test_a_service_that_never_rests_proves_nothing() -> None:
    service = Service(*[0.1] * 1000)
    problem = await privacy.conduct(nothing, None, service.work())
    assert problem == "a service may still be working on it"


async def test_a_service_that_ended_proves_nothing() -> None:
    assert await privacy.conduct(nothing, None, Service(0.1, None).work()) == "a service ended"


async def test_an_abandoned_request_must_have_been_worked_on() -> None:
    problem = await privacy.conduct(nothing, nothing, Service().work())
    assert problem == "no service seems to have worked on it"


async def test_an_abandoned_request_must_not_block_the_next() -> None:
    async def blocked() -> None:
        raise SpeechError("timeout")

    problem = await privacy.conduct(nothing, blocked, Service(0.1).work())
    assert problem == "a request failed: SpeechError"
    assert await privacy.conduct(nothing, nothing, Service(0.1).work()) is None


@pytest.mark.parametrize("error", [SpeechError("unavailable"), httpx.ConnectError("refused")])
async def test_a_failed_request_proves_nothing(error: Exception) -> None:
    async def send() -> None:
        raise error

    problem = await privacy.conduct(send, None, Service().work())
    assert problem == f"a request failed: {type(error).__name__}"


@pytest.mark.parametrize(
    ("output", "seconds"),
    [("  0:01.74\n", 1.74), ("1:02:03.50\n", 3723.5), ("2-00:00:01\n", 172801), ("", None)],
)
def test_processor_time(
    output: str, seconds: float | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(privacy, "run", lambda *command: output)
    assert privacy.processor_time(1) == seconds
