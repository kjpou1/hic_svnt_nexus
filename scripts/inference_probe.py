"""Sends one request through a configured inference profile, and reports how it went.

Running it is the permission to contact the service: ``inference.enabled`` belongs
to the application, which this does not start.
"""

import argparse
import asyncio
import sys
import time
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_args

import httpx
from inference_capture import (
    CapturingTransport,
    Recording,
    ServiceInfo,
    longest_record,
    read_service_info,
    read_source,
    save_capture,
)
from inference_scenarios import SCENARIOS

from hic_svnt_nexus.core.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_ENV_FILE,
    ConfigurationError,
    InferenceProfile,
    load_settings,
)
from hic_svnt_nexus.harness.inference import (
    CompletionReason,
    GenerationOptions,
    InferenceError,
    InferenceErrorCode,
    InferenceFinished,
    InferenceProvider,
    InferenceRequest,
    InferenceStarted,
    Message,
    TextDelta,
)
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider

_DEFAULT_OUTPUT_TOKENS = 256
# For connecting, writing and waiting for a connection. The profile limits reading.
_NETWORK_TIMEOUT = 10.0
# Control characters, with which an answer could change the terminal.
_CONTROLS = {
    code: f"\\x{code:02x}" for code in (*range(0x20), *range(0x7F, 0xA0)) if chr(code) not in "\n\t"
}


# Shared with the experiments


def add_profile_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE, metavar="FILE")
    parser.add_argument("--profile", metavar="NAME", help="instead of the active profile")


def load_profile(config: Path, name: str | None) -> InferenceProfile:
    """Return the profile, or raise ``ConfigurationError`` without configured values."""
    try:
        inference = load_settings(config, DEFAULT_ENV_FILE).inference
    except FileNotFoundError as err:
        raise ConfigurationError(str(err)) from None
    name = name or inference.active_profile
    if name is None:
        raise ConfigurationError("choose a profile with --profile, or set active_profile")
    if name not in inference.profiles:
        raise ConfigurationError("the chosen profile is not configured")
    profile = inference.profiles[name]
    if profile.adapter != "ollama_native":
        raise ConfigurationError("the adapter of the chosen profile is not implemented")
    if profile.model is None:
        raise ConfigurationError("the chosen profile needs a model")
    if profile.api_key_env is not None:
        raise ConfigurationError("the ollama_native adapter does not support credentials")
    return profile


def build_client(
    profile: InferenceProfile, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """The policies for every request to the service: no proxies, no redirects, limits."""
    return httpx.AsyncClient(
        transport=transport or build_transport(),
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(_NETWORK_TIMEOUT, read=profile.read_timeout),
    )


def build_transport() -> httpx.AsyncBaseTransport:
    # A client ignores its own trust_env once it is given a transport.
    return httpx.AsyncHTTPTransport(trust_env=False)


@dataclass(frozen=True)
class Result:
    """One invocation as its consumer saw it. Times are from ``time.perf_counter()``."""

    started: float
    ended: float
    first_text: float | None
    last_text: float | None
    pieces: tuple[str, ...]
    finished: InferenceFinished | None
    error: InferenceErrorCode | None

    @property
    def elapsed(self) -> float:
        return self.ended - self.started

    @property
    def ttft(self) -> float | None:
        return None if self.first_text is None else self.first_text - self.started

    @property
    def rate(self) -> float | None:
        """Generated tokens per second, as reported by the service."""
        if self.finished is None:
            return None
        tokens = self.finished.usage.output_tokens
        seconds = self.finished.timings.generation_seconds
        return tokens / seconds if tokens is not None and seconds else None

    @property
    def outcome(self) -> dict[str, Any]:
        if self.finished is None:
            return {"error": self.error, "answer_complete": False}
        return {
            "reason": self.finished.reason,
            "fragments": len(self.pieces),
            "answer_complete": is_complete_answer(self.finished.reason, self.pieces),
        }


def is_complete_answer(reason: str, pieces: tuple[str, ...] | list[str]) -> bool:
    """Whether a finished stream could be an answer in a conversation."""
    return reason == "stop" and bool("".join(pieces).strip())


async def measure(
    provider: InferenceProvider,
    request: InferenceRequest,
    on_text: Callable[[str], None] = lambda text: None,
) -> Result:
    """Consume one invocation. Failures of inference are results; others propagate."""
    pieces: list[str] = []
    first_text = last_text = None
    began = False
    finished: InferenceFinished | None = None
    error: InferenceErrorCode | None = None
    started = time.perf_counter()
    try:
        async with aclosing(provider.stream(request)) as events:
            async for event in events:
                if finished is not None or isinstance(event, InferenceStarted) == began:
                    raise RuntimeError("the provider broke the order of events")
                began = True
                if isinstance(event, TextDelta):
                    last_text = time.perf_counter()
                    first_text = first_text or last_text
                    pieces.append(event.text)
                    on_text(event.text)
                elif isinstance(event, InferenceFinished):
                    finished = event
        if finished is None or finished.reason not in get_args(CompletionReason):
            raise RuntimeError("the provider did not finish as the contract requires")
    except InferenceError as err:
        finished, error = None, err.code
    ended = time.perf_counter()
    return Result(started, ended, first_text, last_text, tuple(pieces), finished, error)


def show(text: str) -> str:
    """Return ``text`` with its control characters made visible."""
    return text.translate(_CONTROLS)


def seconds(value: float | None) -> str:
    return "unknown" if value is None else f"{value:.3f} s"


# The command


def describe(result: Result) -> str:
    finished = result.finished
    if finished is None:
        completion = f"FAILED: {result.error}; any text above is not an answer"
    elif finished.reason == "length":
        completion = "length: INCOMPLETE ANSWER, cut off by a token limit"
    elif not is_complete_answer(finished.reason, result.pieces):
        completion = f"{finished.reason}: NO VISIBLE ANSWER"
    else:
        completion = finished.reason
    lines = [
        f"completion  {completion}",
        f"client      ttft {seconds(result.ttft)}, elapsed {seconds(result.elapsed)}",
        f"fragments   {len(result.pieces)}",
    ]
    if finished is None:
        return "\n".join([*lines, "service     usage and timings unknown"])
    usage, timings = finished.usage, finished.timings
    counts = [
        "unknown" if count is None else str(count)
        for count in (usage.input_tokens, usage.cached_input_tokens, usage.output_tokens)
    ]
    rate = "unknown" if result.rate is None else f"{result.rate:.1f} tokens/s"
    return "\n".join(
        [
            *lines,
            f"tokens      input {counts[0]} (cached {counts[1]}), output {counts[2]}, {rate}",
            f"service     total {seconds(timings.total_seconds)}, load {seconds(timings.load_seconds)}",
            f"            prompt {seconds(timings.prompt_seconds)}, "
            + f"generation {seconds(timings.generation_seconds)}",
        ]
    )


def _describe_recording(recording: Recording, target: Path) -> str:
    first_bytes = recording.pieces[0][0] if recording.pieces else None
    think = (recording.request or {}).get("think", "not set")
    return (
        f"capture     {recording.state} body, HTTP {recording.status}, "
        f"{len(recording.body)} bytes, longest record {longest_record(recording.body)}, "
        f"first bytes {seconds(first_bytes)}, think {think}\n"
        f"saved       {target}"
    )


def _print_text(text: str) -> None:
    print(show(text), end="", flush=True)


async def run(profile: InferenceProfile, request: InferenceRequest) -> Result:
    async with build_client(profile) as client:
        return await measure(OllamaProvider(client, profile), request, _print_text)


async def run_capture(
    profile: InferenceProfile, scenario: str, source: dict[str, Any]
) -> tuple[Result, Recording, Path]:
    """Run ``scenario`` and store the response, whatever the outcome is."""
    transport = CapturingTransport(build_transport())
    outcome: dict[str, Any] = {"interrupted": True, "answer_complete": False}
    info = ServiceInfo()
    try:
        async with build_client(profile, transport) as client:
            result = await measure(
                OllamaProvider(client, profile), SCENARIOS[scenario], _print_text
            )
        outcome = result.outcome
        # Afterwards and with another client, so that it cannot influence the measurement.
        async with build_client(profile) as client:
            info = await read_service_info(client, profile)
    finally:
        target = save_capture(
            transport.recording,
            scenario=scenario,
            profile=profile,
            source=source,
            info=info,
            outcome=outcome,
        )
    return result, transport.recording, target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="inference_probe.py", description=__doc__)
    add_profile_arguments(parser)
    content = parser.add_mutually_exclusive_group(required=True)
    content.add_argument("--user", metavar="TEXT", help="the user message")
    content.add_argument("--scenario", choices=SCENARIOS, help="a reviewed request")
    parser.add_argument("--system", metavar="TEXT", help="the system message")
    parser.add_argument("--max-output-tokens", type=int, metavar="N")
    parser.add_argument("--temperature", type=float, metavar="X")
    parser.add_argument("--seed", type=int, metavar="N")
    parser.add_argument("--capture", action="store_true", help="store the response of a scenario")
    args = parser.parse_args(argv)
    scenario: str | None = args.scenario

    custom = (args.system, args.max_output_tokens, args.temperature, args.seed)
    if scenario is not None and any(value is not None for value in custom):
        parser.error("a scenario is a whole request, and cannot be changed")
    if args.capture and scenario is None:
        parser.error("--capture needs --scenario, so that no private text is stored")
    try:
        request = SCENARIOS[scenario] if scenario else _build_request(args)
        profile = load_profile(args.config, args.profile)
    except ValueError as err:  # Includes ConfigurationError.
        parser.error(str(err))

    try:
        if args.capture and scenario is not None:
            result, recording, target = asyncio.run(run_capture(profile, scenario, read_source()))
            report = f"{describe(result)}\n{_describe_recording(recording, target)}"
        else:
            result = asyncio.run(run(profile, request))
            report = describe(result)
    except KeyboardInterrupt:
        print("\ninterrupted: any text above is not an answer", file=sys.stderr)
        return 130
    print(flush=True)
    print(report, file=sys.stderr)
    return 1 if result.finished is None else 0


def _build_request(args: argparse.Namespace) -> InferenceRequest:
    limit = _DEFAULT_OUTPUT_TOKENS if args.max_output_tokens is None else args.max_output_tokens
    system = () if args.system is None else (Message("system", args.system),)
    return InferenceRequest(
        (*system, Message("user", args.user)),
        GenerationOptions(limit, args.temperature, args.seed),
    )


if __name__ == "__main__":
    sys.exit(main())
