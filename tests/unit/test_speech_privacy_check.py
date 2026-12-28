"""The search of the privacy check must be able to find what it looks for."""

import array
import math
import os
import random
from itertools import pairwise
from pathlib import Path

import pytest
import speech_privacy_check as privacy

from hic_svnt_nexus.core.audio import AudioFormat
from hic_svnt_nexus.voice.speech import Speech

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
