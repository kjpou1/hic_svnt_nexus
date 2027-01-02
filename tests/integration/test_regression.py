"""The runner of the full regression, with small invented suites in processes of their own."""

import os
import signal
import subprocess
import sys
import time
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest
import regression

GOOD = "def test_a(): pass\ndef test_b(): pass\n"
JOBS = {"one": ("one",), "two": ("two",)}


@dataclass
class Result:
    code: int
    output: str

    @property
    def last(self) -> str:
        return self.output.splitlines()[-1]


@pytest.fixture
def suite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Two folders of tests. The first one always passes."""
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "logs"))
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "one/test_one.py").write_text("def test_x(): pass\n")
    return tmp_path


def run(
    suite: Path,
    capsys: pytest.CaptureFixture[str],
    code: str,
    jobs: Mapping[str, Sequence[str]] = JOBS,
    idle_limit: float = 60,
    progress_seconds: float = 60,
) -> Result:
    (suite / "two/test_two.py").write_text(code)
    exit_code = regression.regression(
        jobs, (("one",), ("two",)), suite, idle_limit, progress_seconds
    )
    return Result(exit_code, capsys.readouterr().out)


def test_passes_if_every_test_ran_once(suite: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = run(suite, capsys, GOOD)
    assert result.code == 0
    assert "3 tests in 2 jobs" in result.output
    assert result.last.startswith("PASSED")


def test_jobs_run_at_the_same_time(suite: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Each test waits for the other one, so that one job after the other could not pass.
    meeting = (
        "import time\nfrom pathlib import Path\n"
        "def test_{0}():\n"
        "    Path('{0}').touch()\n"
        "    end = time.monotonic() + 20\n"
        "    while not Path('{1}').exists():\n"
        "        assert time.monotonic() < end\n"
        "        time.sleep(0.01)\n"
    )
    (suite / "one/test_one.py").write_text(meeting.format("x", "y"))
    assert run(suite, capsys, meeting.format("y", "x")).code == 0


@pytest.mark.parametrize(
    "code",
    [
        "def test_a(): assert False\ndef test_b(): pass\n",
        "import pytest\n@pytest.fixture\ndef f(): raise OSError\ndef test_a(f): pass\n",
        "import pytest\n@pytest.fixture\ndef f(): yield; raise OSError\ndef test_a(f): pass\n",
    ],
    ids=["test", "setup", "teardown"],
)
def test_a_failure_is_named_and_not_retried(
    suite: Path, capsys: pytest.CaptureFixture[str], code: str
) -> None:
    count = "from pathlib import Path\nPath('runs').open('a').write('x')\n"
    result = run(suite, capsys, count + code)
    assert result.code == 1
    assert "FAILED two/test_two.py::test_a" in result.output
    assert result.last.startswith("FAILED")
    # Imported to collect it, and to run it.
    assert (suite / "runs").read_text() == "xx"


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("import os\ndef test_a(): os._exit(0)\n", "1 tests did not run"),
        ("import os\ndef test_a(): os.abort()\n", "two ended with the exit code -6"),
        ("import pytest\ndef test_a(): pytest.exit('no', 0)\n", "1 tests did not run"),
        ("import pytest\ndef test_a(): pytest.skip()\n", "skipped: two/test_two.py::test_a"),
        ("import nothing_like_this\n", "the tests cannot be collected"),
        ("", "the tests cannot be collected"),
    ],
    ids=["ended", "crashed", "pytest-ended", "skipped", "not-collected", "no-tests"],
)
def test_an_incomplete_run_is_no_success(
    suite: Path, capsys: pytest.CaptureFixture[str], code: str, reason: str
) -> None:
    result = run(suite, capsys, code)
    assert result.code == 2
    assert reason in result.output
    assert result.last.startswith("NOT COMPLETE")


def test_a_test_in_no_job_or_in_two_is_noticed(
    suite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = run(suite, capsys, GOOD, {"one": ("one",), "two": ("two", "-k", "test_a")})
    assert result.code == 2
    assert "1 tests did not run, such as two/test_two.py::test_b" in result.output
    result = run(suite, capsys, GOOD, {**JOBS, "three": ("two", "-k", "test_a")})
    assert result.code == 2
    assert "1 tests ran too often, such as two/test_two.py::test_a" in result.output


def test_options_of_the_environment_leave_no_test_out(
    suite: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k test_a")
    result = run(suite, capsys, GOOD)
    assert result.code == 0
    assert "3 tests in 2 jobs" in result.output


def test_a_job_without_progress_is_ended_although_it_prints(
    suite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = (
        "import time\n"
        "def test_a(): assert False\n"
        "def test_b(capfd):\n"
        "    with capfd.disabled():\n"
        "        for _ in range(200):\n"
        "            print('busy', flush=True)\n"
        "            time.sleep(0.05)\n"
    )
    result = run(suite, capsys, code, idle_limit=3)
    assert result.code == 2
    assert "FAILED two/test_two.py::test_a" in result.output
    assert "no test began or ended for 3 s. Last one: two/test_two.py::test_b" in result.output
    # The output did reach the log, so that a watchdog of the log would not have noticed.
    (log,) = suite.glob("logs/*/two.txt")
    assert log.read_text().count("busy") > 20


def test_a_job_with_progress_may_take_longer_than_the_limit(
    suite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = (
        "import pytest, time\n"
        "@pytest.mark.parametrize('n', range(8))\n"
        "def test_a(n): time.sleep(0.5)\n"
    )
    assert run(suite, capsys, code, idle_limit=3).code == 0


def test_progress_is_reported(suite: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = "import time\ndef test_a(): assert False\ndef test_b(): time.sleep(3)\n"
    result = run(suite, capsys, code, progress_seconds=0.5)
    assert "min | one 1 (ended) | two 1, 1 FAILED\n" in result.output


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_an_interruption_is_no_success_and_leaves_no_process(
    suite: Path, number: signal.Signals
) -> None:
    child = "import os, subprocess, time\nfrom pathlib import Path\n"
    child += "def test_a():\n    p = subprocess.Popen(['sleep', '60'])\n"
    child += (
        "    Path('new').write_text(f'{os.getpid()} {p.pid}')\n    Path('new').rename('pids')\n"
    )
    child += "    time.sleep(60)\n"
    (suite / "two/test_two.py").write_text(child)
    command = (
        "import sys, pathlib, regression\n"
        f"sys.exit(regression.regression({JOBS!r}, (('one',), ('two',)), pathlib.Path('.')))"
    )
    scripts = str(Path(regression.__file__).parent)
    environment = os.environ | {"PYTHONPATH": scripts, "TMPDIR": str(suite / "logs")}
    bystander = subprocess.Popen(["sleep", "60"])
    runner = subprocess.Popen(
        [sys.executable, "-c", command],
        cwd=suite,
        env=environment,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        end = time.monotonic() + 30
        while not (suite / "pids").exists():
            assert time.monotonic() < end
            time.sleep(0.02)
        runner.send_signal(number)
        output, _ = runner.communicate(timeout=20)
        assert runner.returncode == 2
        assert f"NOT COMPLETE: stopped by {number.name}" in output
        for pid in map(int, (suite / "pids").read_text().split()):
            assert not _is_running(pid)
        assert bystander.poll() is None
    finally:
        runner.kill()
        runner.wait()
        bystander.kill()
        bystander.wait()


def _is_running(pid: int) -> bool:
    """Whether a process still works. An ended one may wait a moment to be collected."""
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
    )
    return bool(state.stdout.strip()) and not state.stdout.startswith("Z")


def test_the_suites_cover_every_test_file() -> None:
    root = regression.ROOT
    settings = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    paths = [*settings["tool"]["pytest"]["ini_options"]["testpaths"]]
    paths += [path for suite in regression.SUITES for path in suite]
    covered = {file for path in paths for file in (root / path).rglob("test_*.py")}
    assert covered == set((root / "tests").rglob("test_*.py"))
