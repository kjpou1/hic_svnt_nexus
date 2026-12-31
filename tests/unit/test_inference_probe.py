"""The probe and the experiments, with scripted services. No network is used."""

import argparse
import ast
import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import inference_experiments
import inference_probe
import pytest
from fixtures.inference import ScriptedProvider
from fixtures.ollama import PROFILE, REQUEST, STARTED, end, line, text
from inference_scenarios import SCENARIOS

from hic_svnt_nexus.core.config import ConfigurationError
from hic_svnt_nexus.harness.inference import (
    InferenceError,
    InferenceEvent,
    InferenceFinished,
    InferenceTimings,
    TextDelta,
    TokenUsage,
)

SCRIPTS = Path(inference_probe.__file__).parent
CONFIG = """
[inference]
active_profile = "first"
[inference.profiles.first]
provider = "ollama"
adapter = "ollama_native"
base_url = "http://localhost:11434"
model = "first-model"
[inference.profiles.second]
provider = "ollama"
adapter = "ollama_native"
base_url = "http://localhost:11434"
model = "second-model"
[inference.profiles.no_model]
provider = "ollama"
adapter = "ollama_native"
base_url = "http://localhost:11434"
[inference.profiles.cloud]
provider = "openrouter"
adapter = "openai_compatible"
base_url = "https://openrouter.ai/api/v1"
model = "any"
"""
FINISHED = InferenceFinished(
    "stop", TokenUsage(3, 50, 0), InferenceTimings(1.0, 0.25, 0.1, generation_seconds=0.5)
)


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    file = tmp_path / "nexus.toml"
    file.write_text(CONFIG)
    return file


def answer_with(
    monkeypatch: pytest.MonkeyPatch, body: bytes, status: int = 200
) -> list[httpx.Request]:
    """Replace the network, but not the rest of the client."""
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, stream=httpx.ByteStream(body))

    monkeypatch.setattr(inference_probe, "build_transport", lambda: httpx.MockTransport(handle))
    return requests


# Selecting a profile


def test_profile_comes_from_the_configuration(
    config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert inference_probe.load_profile(config, None).model == "first-model"
    assert inference_probe.load_profile(config, "second").model == "second-model"
    monkeypatch.setenv("NEXUS_INFERENCE__PROFILES__FIRST__OLLAMA_OPTIONS__THINK", "true")
    options = inference_probe.load_profile(config, None).ollama_options
    assert options is not None and options.think is True


@pytest.mark.parametrize("name", ["missing", "no_model", "cloud"])
def test_unusable_profile_is_refused(config: Path, name: str) -> None:
    with pytest.raises(ConfigurationError):
        inference_probe.load_profile(config, name)


def test_scripts_do_not_start_the_application() -> None:
    # Except the evaluation, whose purpose is the whole path of a request through the runtime.
    files = [file for file in SCRIPTS.glob("*.py") if file.name != "translation_evaluation.py"]
    assert files
    for file in files:
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            names += [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            for name in names:
                assert not name.startswith(("hic_svnt_nexus.core.runtime", "hic_svnt_nexus.back"))
                assert name != "hic_svnt_nexus.harness.engine"


async def test_client_policies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:1")
    async with inference_probe.build_client(PROFILE) as client:
        assert not client.trust_env
        assert not client.follow_redirects
        assert client.timeout == httpx.Timeout(10.0, read=PROFILE.read_timeout)
        assert not client._mounts


# The command line


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--user", "a", "--scenario", "answer"],
        ["--scenario", "answer", "--seed", "0"],
        ["--scenario", "answer", "--system", ""],
        ["--user", "private", "--capture"],
        ["--user", "a", "--max-output-tokens", "0"],
    ],
)
def test_wrong_usage(config: Path, arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        inference_probe.main(["--config", str(config), *arguments])
    assert caught.value.code == 2


def test_text_and_report_are_separate(
    config: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    requests = answer_with(monkeypatch, line(text("Caffè\x1b[2J")) + line(end(eval_count=1)))
    arguments = ["--user", "Hi", "--system", "Be brief", "--temperature", "0", "--seed", "0"]
    assert inference_probe.main(["--config", str(config), *arguments]) == 0
    captured = capsys.readouterr()
    assert captured.out == "Caffè\\x1b[2J\n"
    assert "completion  stop\n" in captured.err
    assert "output 1" in captured.err
    assert "load unknown" in captured.err
    assert len(requests) == 1
    assert b'"options":{"num_predict":256,"temperature":0.0,"seed":0}' in requests[0].content


@pytest.mark.parametrize(
    ("body", "code", "message"),
    [
        (line(text("a")) + line(end(done_reason="length")), 0, "length: INCOMPLETE ANSWER"),
        (line(end()), 0, "stop: NO VISIBLE ANSWER"),
        (line(text("a")), 1, "FAILED: invalid_response"),
    ],
)
def test_unusable_answers_are_obvious(
    config: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    body: bytes,
    code: int,
    message: str,
) -> None:
    answer_with(monkeypatch, body)
    assert inference_probe.main(["--config", str(config), "--user", "Hi"]) == code
    assert message in capsys.readouterr().err


# Measuring


async def test_measurement() -> None:
    seen: list[str] = []
    provider = ScriptedProvider(STARTED, TextDelta("a"), TextDelta("b"), FINISHED)
    result = await inference_probe.measure(provider, REQUEST, seen.append)
    assert seen == ["a", "b"] == list(result.pieces)
    assert result.finished == FINISHED
    assert result.rate == 100
    assert result.first_text is not None and result.last_text is not None
    assert result.started <= result.first_text <= result.last_text <= result.ended
    assert result.outcome == {"reason": "stop", "fragments": 2, "answer_complete": True}


async def test_failure_is_a_result() -> None:
    provider = ScriptedProvider(STARTED, TextDelta("a"), InferenceError("timeout"))
    result = await inference_probe.measure(provider, REQUEST)
    assert result.outcome == {"error": "timeout", "answer_complete": False}
    assert result.rate is None


@pytest.mark.parametrize(
    "script",
    [
        [],
        [STARTED],
        [TextDelta("a"), FINISHED],
        [STARTED, STARTED, FINISHED],
        [STARTED, FINISHED, TextDelta("a")],
    ],
)
async def test_broken_stream_is_a_defect(script: list[InferenceEvent]) -> None:
    with pytest.raises(RuntimeError):
        await inference_probe.measure(ScriptedProvider(*script), REQUEST)


def test_scenarios_have_safe_names() -> None:
    for name in SCENARIOS:
        assert name.replace("-", "").isalnum()


# The experiments: that they run, not what they find


def test_experiment_arguments(config: Path) -> None:
    parser = argparse.ArgumentParser()
    inference_probe.add_profile_arguments(parser)
    # Needs a higher limit than the default, and is refused before any request.
    assert inference_experiments.main(["concurrency", "--config", str(config)]) == 1


async def test_concurrency_reports_the_refusal(capsys: pytest.CaptureFixture[str]) -> None:
    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield line(text("a"))
            await asyncio.sleep(0.01)
            yield line(text("b")) + line(end(eval_count=5, eval_duration=10**9))

    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=SlowBody()))
    profile = PROFILE.model_copy(update={"max_concurrent_generations": 2})
    async with inference_probe.build_client(profile, transport) as client:
        provider = inference_probe.OllamaProvider(client, profile)
        await inference_experiments.concurrency(provider, 2, rounds=1)
    assert "finished 2, busy 1" in capsys.readouterr().out


async def test_cancellation_needs_a_long_answer() -> None:
    provider = ScriptedProvider(STARTED, TextDelta("a"), FINISHED)
    with pytest.raises(ExceptionGroup) as caught:
        await inference_experiments.cancellation(provider, rounds=1, head_start=0)
    assert caught.group_contains(inference_experiments.ExperimentError, match="too early")


@pytest.mark.parametrize(
    ("cancelled", "verdict"),
    [([70, 66], "Like idle"), ([36, 38], "Like beside"), ([37, 68], "INCONCLUSIVE")],
)
def test_judgement(cancelled: list[float], verdict: str) -> None:
    assert inference_experiments.judge([68, 70], [35, 39], cancelled).startswith(verdict)
    assert inference_experiments.judge([38, 70], [35, 39], cancelled).startswith("INCONCLUSIVE")


async def test_recovery_repeats_after_timeouts(capsys: pytest.CaptureFixture[str]) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls in (1, 2, 4):
            raise httpx.ReadTimeout("silence")
        return httpx.Response(200, stream=httpx.ByteStream(line(text("a")) + line(end())))

    async with inference_probe.build_client(PROFILE, httpx.MockTransport(handle)) as client:
        assert await inference_experiments.recovery(client, PROFILE) == 3
    # The deadline experiment timed out before any text, which it must not hide.
    assert "INCONCLUSIVE: the deadline" in capsys.readouterr().out
