"""EXP-011 may not report a blocked event loop or a missing load as a good value."""

import asyncio
import importlib.util
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path
from random import Random
from types import ModuleType
from typing import Any

import httpx
import pytest

FILE = Path(__file__).parents[2] / "docs/learning/experiments/EXP-011/benchmark.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("exp011_benchmark", FILE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


benchmark: Any = load()


# The event loop


class Time:
    """Moves only when something blocks, so the result does not depend on the computer."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def block(self) -> None:
        self.now += 0.2


async def before_the_first_suspension(time: Time) -> None:
    time.block()
    await asyncio.sleep(0.005)


async def between_suspensions(time: Time) -> None:
    await asyncio.sleep(0.005)
    time.block()
    await asyncio.sleep(0.005)


async def directly_before_the_end(time: Time) -> None:
    await asyncio.sleep(0.005)
    time.block()


async def without_any_suspension(time: Time) -> None:
    time.block()


@pytest.mark.parametrize(
    "work",
    [
        before_the_first_suspension,
        between_suspensions,
        directly_before_the_end,
        without_any_suspension,
    ],
)
async def test_blocking_is_detected(work: Callable[[Time], Awaitable[None]]) -> None:
    time = Time()
    values = await benchmark.longest_delay(lambda: work(time), time)
    # The millisecond for which the watcher wanted to sleep is no delay.
    assert values == {"longest_delay": 0.199}


async def test_work_that_does_not_block_has_no_delay() -> None:
    values = await benchmark.longest_delay(lambda: asyncio.sleep(0.005), Time())
    assert values == {"longest_delay": 0.0}


async def test_a_failure_of_the_work_is_kept_and_ends_the_watcher() -> None:
    async def fail() -> None:
        raise ValueError("work")

    before = asyncio.all_tasks()
    with pytest.raises(ValueError, match="work"):
        await benchmark.longest_delay(fail)
    assert asyncio.all_tasks() == before


# The load


def piece(content: str = "word", done: bool = False) -> bytes:
    return json.dumps({"message": {"content": content}, "done": done}).encode() + b"\n"


class Ollama(httpx.AsyncByteStream):
    """Generates until told to do something else, for one or for all answers."""

    def __init__(self) -> None:
        self.action = ""
        self.recovers = False
        self.requests = 0

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.requests > 1 and self.recovers:
            self.action = ""
        return httpx.Response(200, stream=self)

    async def __aiter__(self) -> AsyncGenerator[bytes]:
        while True:
            await asyncio.sleep(0.001)
            match self.action:
                case "disconnects":
                    raise httpx.ReadError("gone")
                case "reports an error":
                    yield b'{"error": "out of memory"}\n'
                case "ends early":
                    return
                case "sends nonsense":
                    yield b"nonsense\n"
                case "hangs":
                    await asyncio.Event().wait()
                case "sends nothing":
                    yield piece("")
                case _:
                    yield piece()


@pytest.fixture
def ollama() -> Ollama:
    return Ollama()


@pytest.fixture
async def generation(ollama: Ollama, monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[Any]:
    monkeypatch.setattr(benchmark, "LONGEST_PAUSE", 0.2)
    monkeypatch.setattr(benchmark, "LONGEST_START", 0.5)
    monkeypatch.setattr(benchmark, "REST", 0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(ollama.answer)) as client:
        generation = benchmark.Generation(client, "model")
        yield generation
        await generation.stop()


FAILURES = (
    "disconnects",
    "reports an error",
    "ends early",
    "sends nonsense",
    "hangs",
    "sends nothing",
)


def rows(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


async def test_a_value_under_load_is_counted(
    generation: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    async def case() -> dict[str, Any]:
        await asyncio.sleep(0.05)
        return {"completed_after": 0.05}

    await benchmark.run([("case", case)], "generating", 1, Random(1), generation)
    [row] = rows(capsys)
    assert row["kind"] == "value"
    assert row["condition"] == "generating"
    assert row["generated_pieces"] > 0


@pytest.mark.parametrize("failure", FAILURES)
async def test_a_failure_during_a_case_makes_it_invalid_and_repeats_it(
    failure: str, ollama: Ollama, generation: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = 0

    async def case() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        if calls == 1:
            ollama.action = failure
        await asyncio.sleep(0.02)
        ollama.recovers = True
        return {"completed_after": 0.04}

    await benchmark.run([("case", case)], "generating", 1, Random(1), generation)
    first, second = rows(capsys)
    assert first["kind"] == "invalid"
    assert first["reason"]
    assert second["kind"] == "value"


@pytest.mark.parametrize("failure", FAILURES)
async def test_without_a_working_ollama_nothing_is_a_value(
    failure: str, ollama: Ollama, generation: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    async def case() -> dict[str, Any]:
        ollama.action = failure
        await asyncio.sleep(0.02)
        return {}

    with pytest.raises(benchmark.GenerationError):
        await benchmark.run([("case", case)], "generating", 1, Random(1), generation)
    assert [row["kind"] for row in rows(capsys)] == ["invalid"]


async def test_a_load_that_always_fails_ends_the_benchmark(
    ollama: Ollama, generation: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    async def case() -> dict[str, Any]:
        generation._task.cancel()
        await asyncio.sleep(0.01)
        return {}

    with pytest.raises(benchmark.GenerationError, match="case"):
        await benchmark.run([("case", case)], "generating", 1, Random(1), generation)
    assert [row["kind"] for row in rows(capsys)] == ["invalid"] * 3


# The protocol and the summary


async def test_every_case_is_repeated_in_every_round(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    measured: list[tuple[str, str, int]] = []

    async def run(
        cases: list[Any], condition: str, number: int, order: Random, generation: Any = None
    ) -> None:
        assert (generation is not None) == (condition == "generating")
        measured.extend((name, condition, number) for name, _ in cases)

    class Services:
        async def __aenter__(self) -> tuple[object, object]:
            return object(), object()

        async def __aexit__(self, *_: object) -> None:
            return None

    async def nothing(*_: object) -> dict[str, Any]:
        return {}

    monkeypatch.setattr(benchmark, "REST", 0)
    monkeypatch.setattr(benchmark, "run", run)
    monkeypatch.setattr(benchmark, "speech_services", lambda settings: Services())
    monkeypatch.setattr(benchmark, "describe_setup", nothing)
    monkeypatch.setattr(benchmark, "conduct", nothing)
    monkeypatch.setattr(benchmark.lab, "synthesis", lambda *_: None)
    monkeypatch.setattr(benchmark.lab, "recognition", lambda *_: None)
    monkeypatch.setattr(benchmark.lab, "read_sample", lambda name: b"")
    await benchmark.measure(None, "model", 10)
    cases = {(name, condition) for name, condition, _ in measured}
    assert {("synthesis en-maximum", "idle"), ("synthesis en-maximum", "generating")} <= cases
    for case in cases:
        assert [number for *found, number in measured if tuple(found) == case] == [*range(1, 11)]
    assert rows(capsys)[-1] == {"kind": "finished", "rounds": 10}


def test_the_summary_names_what_is_missing(capsys: pytest.CaptureFixture[str]) -> None:
    where = {"case": "synthesis", "condition": "generating", "round": 1}
    lines = [
        json.dumps({"kind": "value", "completed_after": 1.0, **where}),
        json.dumps({"kind": "invalid", "completed_after": 9.0, "reason": "paused", **where}),
    ]
    benchmark.summarize(lines)
    printed = capsys.readouterr().out
    assert "INCOMPLETE" in printed
    assert "Not counted: synthesis, round 1: paused" in printed
    assert "9.000" not in printed
    benchmark.summarize([*lines, json.dumps({"kind": "finished", "rounds": 1})])
    assert "INCOMPLETE" not in capsys.readouterr().out
