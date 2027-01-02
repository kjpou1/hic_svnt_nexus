"""The full regression: Python, Chromium, WebKit and Firefox at the same time.

    uv run --frozen --group browser python scripts/regression.py

Exit codes: 0 every test ran exactly once and none failed, 1 a test failed, 2 not complete.
Nothing is retried. Why it is built like this:
docs/learning/experiments/EXP-025-Parallel-Regression.md.

pytest also loads this file as a plugin, which writes down what each job collects and runs.
"""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
JOBS: Mapping[str, tuple[str, ...]] = {
    "python": (),
    "chromium": ("tests/frontend", "-k", "chromium"),
    "webkit": ("tests/frontend", "-k", "webkit"),
    "firefox": ("tests/frontend", "-k", "firefox"),
}
# What the jobs must run together: the `testpaths` of pyproject.toml, and the browser tests.
SUITES: Sequence[tuple[str, ...]] = ((), ("tests/frontend",))
# Some tests hang after they have failed. The longest one takes 11 s.
IDLE_LIMIT = 120.0
PROGRESS_SECONDS = 60.0
_REPORT = "NEXUS_REGRESSION_REPORT"


# The plugin

# Read once, because tests may change the environment.
_report_path = os.environ.get(_REPORT)


def _write(**event: object) -> None:
    if _report_path:
        with open(_report_path, "a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")


def pytest_collection_finish(session: Any) -> None:
    _write(collected=[item.nodeid for item in session.items])


def pytest_runtest_logstart(nodeid: str) -> None:
    _write(started=nodeid)


def pytest_runtest_logreport(report: Any) -> None:
    if report.outcome == "failed":
        _write(failed=report.nodeid)
    # An expected failure is reported as skipped too, but it did run.
    if report.outcome == "skipped" and not hasattr(report, "wasxfail"):
        _write(skipped=report.nodeid)
    if report.when == "teardown":
        _write(ended=report.nodeid)


# The jobs


@dataclass
class Job:
    name: str
    folder: Path
    process: subprocess.Popen[bytes]
    began: float = field(default_factory=time.monotonic)
    seconds: float | None = None
    is_stuck: bool = False
    _size: int = 0
    _latest: float = field(default_factory=time.monotonic)

    @property
    def log(self) -> Path:
        return self.folder / f"{self.name}.txt"

    @property
    def report(self) -> Path:
        return self.folder / f"{self.name}.jsonl"

    def events(self, kind: str) -> list[Any]:
        if not self.report.exists():
            return []
        # Without the last part, which is empty, or a line that is not complete.
        lines = self.report.read_text("utf-8").split("\n")[:-1]
        return [event[kind] for event in map(json.loads, lines) if kind in event]

    def failed(self) -> list[str]:
        # A test can fail twice: itself, and in its teardown.
        return list(dict.fromkeys(self.events("failed")))

    def check(self, idle_limit: float) -> None:
        """Notice an end, or that no test has begun or ended for too long."""
        if self.seconds is not None:
            return
        if self.process.poll() is None:
            now = time.monotonic()
            size = self.report.stat().st_size if self.report.exists() else 0
            if size != self._size:
                self._size, self._latest = size, now
            if now - self._latest < idle_limit:
                return
            self.is_stuck = True
        self.end()

    def end(self) -> None:
        """End the job with everything in its process group, which is its own.

        Not with SIGINT or SIGTERM: they stop the server inside the running test, and not pytest.
        The browsers have groups of their own, and end as soon as pytest is gone.
        """
        if self.seconds is not None:
            return
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            # Nothing is left. macOS reports a group of ended processes as not permitted.
            pass
        self.process.wait()
        self.seconds = time.monotonic() - self.began


def _start(name: str, arguments: Sequence[str], root: Path, folder: Path) -> Job:
    paths = [str(Path(__file__).parent), os.environ.get("PYTHONPATH", "")]
    environment = os.environ | {
        "PYTHONPATH": os.pathsep.join(filter(None, paths)),
        _REPORT: str(folder / f"{name}.jsonl"),
    }
    # It could leave out tests, or repeat them, without anyone noticing.
    environment.pop("PYTEST_ADDOPTS", None)
    command = [sys.executable, "-m", "pytest", "-q", "-p", Path(__file__).stem]
    # The cache is the only thing that the jobs would share.
    command += ["-p", "no:cacheprovider", "--basetemp", str(folder / f"tmp-{name}"), *arguments]
    with (folder / f"{name}.txt").open("wb") as log:
        process = subprocess.Popen(
            command,
            cwd=root,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            # A group of its own: Ctrl+C reaches only this script, which then ends all jobs.
            start_new_session=True,
        )
    return Job(name, folder, process)


@contextmanager
def _signals() -> Generator[list[signal.Signals]]:
    """Collect requests to stop, so that they cannot come between a start and its cleanup."""
    received: list[signal.Signals] = []
    numbers = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    before = {
        number: signal.signal(number, lambda got, _: received.append(signal.Signals(got)))
        for number in numbers
    }
    try:
        yield received
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def _run(
    arguments: Mapping[str, Sequence[str]],
    root: Path,
    folder: Path,
    idle_limit: float,
    stop: list[signal.Signals],
    progress_seconds: float | None = None,
) -> list[Job]:
    """Run jobs at the same time until all have ended, or a signal asks to stop."""
    jobs: list[Job] = []
    began = time.monotonic()
    due = progress_seconds
    try:
        for name, job_arguments in arguments.items():
            jobs.append(_start(name, job_arguments, root, folder))
        while not stop and any(job.seconds is None for job in jobs):
            time.sleep(0.1)
            for job in jobs:
                job.check(idle_limit)
            if due and progress_seconds and time.monotonic() - began >= due:
                print(f"{due / 60:.0f} min | {' | '.join(map(_state, jobs))}", flush=True)
                due += progress_seconds
    finally:
        for job in jobs:
            job.end()
    return jobs


def _state(job: Job) -> str:
    failed = len(job.failed())
    return (
        f"{job.name} {len(job.events('ended'))}"
        + (f", {failed} FAILED" if failed else "")
        + (" (ended)" if job.seconds is not None else "")
    )


def _conclude(jobs: list[Job], expected: Counter[str], idle_limit: float) -> tuple[bool, list[str]]:
    """Print what each job did. Return whether a test failed, and why the run is not complete."""
    ran: Counter[str] = Counter()
    problems: list[str] = []
    has_failed = False
    for job in jobs:
        ended, failed, skipped = job.events("ended"), job.failed(), job.events("skipped")
        ran.update(ended)
        print(
            f"{job.name:9} {job.seconds or 0:4.0f} s  {len(ended):5} ended  "
            f"{len(failed)} failed  {len(skipped)} skipped"
        )
        for test in failed:
            has_failed = True
            print(f"FAILED {test}")
        for test in skipped:
            problems.append(f"skipped: {test}")
        if job.is_stuck:
            last = next(reversed(job.events("started")), "none")
            problems.append(
                f"{job.name}: no test began or ended for {idle_limit:.0f} s. Last one: {last}"
            )
        elif job.process.returncode != (1 if failed else 0):
            problems.append(f"{job.name} ended with the exit code {job.process.returncode}")
    if missing := expected - ran:
        problems.append(f"{missing.total()} tests did not run, such as {next(iter(missing))}")
    if extra := ran - expected:
        problems.append(f"{extra.total()} tests ran too often, such as {next(iter(extra))}")
    return has_failed, problems


def regression(
    jobs: Mapping[str, Sequence[str]] = JOBS,
    suites: Sequence[Sequence[str]] = SUITES,
    root: Path = ROOT,
    idle_limit: float = IDLE_LIMIT,
    progress_seconds: float = PROGRESS_SECONDS,
) -> int:
    """Run all jobs, check that they ran every test of the suites, and return the exit code."""
    folder = Path(tempfile.mkdtemp(prefix="nexus-regression-"))
    began = time.monotonic()
    has_failed, problems = False, list[str]()
    with _signals() as stop:
        # The tests that exist. Nothing else says how many there must be.
        collecting = {f"collect-{n}": ("--collect-only", *suite) for n, suite in enumerate(suites)}
        collected = _run(collecting, root, folder, idle_limit, stop)
        expected = Counter(
            test for job in collected for tests in job.events("collected") for test in tests
        )
        broken = [job for job in collected if job.process.returncode != 0]
        if not stop and broken:
            problems += [f"the tests cannot be collected, see {job.log}" for job in broken]
        elif not stop:
            print(f"{expected.total()} tests in {len(jobs)} jobs. Logs: {folder}", flush=True)
            ran = _run(jobs, root, folder, idle_limit, stop, progress_seconds)
            has_failed, problems = _conclude(ran, expected, idle_limit)
        if stop:
            problems.insert(0, f"stopped by {stop[0].name}")
    for problem in problems:
        print(f"NOT COMPLETE: {problem}")
    code = 2 if problems else 1 if has_failed else 0
    result = ("PASSED", "FAILED", "NOT COMPLETE")[code]
    print(f"{result} after {time.monotonic() - began:.0f} s. Logs: {folder}", flush=True)
    return code


def main() -> int:
    if importlib.util.find_spec("playwright") is None:
        print("Playwright is missing. Use: uv run --frozen --group browser")
        return 2
    return regression()


if __name__ == "__main__":
    sys.exit(main())
