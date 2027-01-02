"""Export of records to LangSmith, with the real SDK and a fake service."""

import json
import logging
import sys
import threading
import time
import uuid
from collections.abc import Generator
from dataclasses import replace
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

import pytest
from fixtures.langsmith_server import KEY, LangSmithServer, langsmith_serving
from fixtures.records import CALL, NOW, RUN
from langsmith.utils import get_env_var
from pydantic import ValidationError

from hic_svnt_nexus.core.config import (
    ConfigurationError,
    LangSmithConfig,
    ObservabilityConfig,
    Settings,
)
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.context import ClientId, ConversationId, RunId
from hic_svnt_nexus.harness.inference import InferenceFinished, TokenUsage
from hic_svnt_nexus.harness.records import RefusedRequest, RequestRecord, StepRecord, ToolCallRecord
from hic_svnt_nexus.harness.router import RouteAttempt
from hic_svnt_nexus.observability import langsmith
from hic_svnt_nexus.observability.jsonl import JsonlWriter, to_json
from hic_svnt_nexus.observability.langsmith import LangSmithExporter

TRACE, THREAD = "a" * 32, "b" * 32
RECORD = replace(
    RUN,
    run_id=RunId(TRACE),
    conversation_id=ConversationId(THREAD),
    route_outcome="uncertain",
    route_attempts=(RouteAttempt("phrases", "uncertain", 0.1, "chain_ended"),),
)
NAMES = {"local", "small", "datetime", "phrases"}
# Its overloads hide that it is cached.
_READ_VARIABLE: Any = get_env_var


@pytest.fixture(autouse=True)
def fresh_variables() -> Generator[None]:
    """The SDK remembers variables that it has read, also from other tests."""
    _READ_VARIABLE.cache_clear()
    yield
    _READ_VARIABLE.cache_clear()


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Generator[LangSmithServer]:
    with langsmith_serving(monkeypatch) as service:
        yield service


def line(record: RequestRecord) -> bytes:
    return json.dumps(to_json(record, NAMES, NOW)).encode() + b"\n"


def send(record: RequestRecord) -> None:
    LangSmithExporter(LangSmithConfig(), KEY).append(line(record))


def metadata(run: dict[str, Any]) -> dict[str, Any]:
    return run["extra"]["metadata"]


# Traces


def period(run: dict[str, Any]) -> tuple[float, float]:
    start, end = (datetime.fromisoformat(run[f"{edge}_time"]) for edge in ("start", "end"))
    return (start - NOW).total_seconds(), (end - NOW).total_seconds()


def test_request_becomes_one_trace(service: LangSmithServer) -> None:
    send(RECORD)
    assert service.paths == ["/runs/multipart"]
    assert service.headers[0]["x-api-key"] == KEY
    [root], [route], [model] = (service.named(name) for name in ("request", "route", "small"))
    assert len(service.runs) == 3
    assert uuid.UUID(root["id"]).hex == TRACE
    for child in (route, model):
        assert child["trace_id"] == child["parent_run_id"] == root["id"]
        assert child["dotted_order"].startswith(root["dotted_order"] + ".")
        assert child["dotted_order"].endswith("Z" + child["id"])
    assert route["id"] != model["id"]
    assert [run["run_type"] for run in (root, route, model)] == ["chain", "chain", "llm"]
    for run in service.runs:
        assert metadata(run)["thread_id"] == THREAD
        assert "hic-svnt-nexus" in json.dumps(run["address"])
        assert not run.get("error")

    assert period(root) == (0, 2.5)
    assert period(route) == (0, 0.1)
    assert period(model) == (0.1, 2.1)
    [event] = model["events"]
    assert event["name"] == "new_token"
    assert datetime.fromisoformat(event["time"]) == NOW + timedelta(seconds=0.6)

    details = metadata(model)
    assert (details["ls_provider"], details["ls_model_name"]) == ("local", "small")
    assert details["usage_metadata"] == {
        "input_tokens": 30,
        "output_tokens": 9,
        "total_tokens": 39,
    }
    assert details["measured_by_nexus"]["seconds"] == 2.0
    assert details["reported_by_service"]["timings"]["total_seconds"] == 1.5
    assert metadata(root)["outcome"] == "completed"
    assert metadata(route)["outcome"] == "uncertain"
    assert metadata(route)["attempts"] == [
        {
            "router": "phrases",
            "outcome": "uncertain",
            "seconds": 0.1,
            "then": "chain_ended",
            "model_call": None,
            "offered": [],
            "reason": None,
        }
    ]


def test_languages_stay_on_this_computer(service: LangSmithServer) -> None:
    send(replace(RECORD, request_language="en", response_language="it"))
    [root] = service.named("request")
    assert "outcome" in root["extra"]["metadata"]
    assert "language" not in root["extra"]["metadata"]


def test_model_call_of_a_router_is_a_part_of_routing(service: LangSmithServer) -> None:
    asked = replace(CALL, offset_seconds=0.0, seconds=0.4, model="small", first_text_seconds=0.3)
    attempts = (
        RouteAttempt("phrases", "no_match", 0.1, "continued_no_match"),
        RouteAttempt("small", "no_match", 0.4, "chain_ended", asked),
    )
    send(replace(RECORD, route=StepRecord("route", 0.2, 0.5), route_attempts=attempts))
    [route] = service.named("route")
    [root] = service.named("request")
    [routing] = [run for run in service.named("small") if run["parent_run_id"] == route["id"]]
    [answer] = [run for run in service.named("small") if run["parent_run_id"] == root["id"]]
    assert routing["id"] != answer["id"]
    assert routing["dotted_order"].startswith(route["dotted_order"] + ".")
    # After the phrases, which came first.
    start, end = period(routing)
    assert (round(start, 3), round(end, 3)) == (0.3, 0.7)


def test_cancelled_model_call_of_a_router_is_exported(service: LangSmithServer) -> None:
    cancelled = replace(CALL, outcome="cancelled", reported=None, report_verified=False)
    send(
        replace(
            RECORD,
            outcome="cancelled",
            route_outcome=None,
            route_attempts=(),
            interrupted_route_calls=(cancelled,),
            model_call=None,
        )
    )
    [route], [call] = service.named("route"), service.named("small")
    assert (call["parent_run_id"], call["error"]) == (route["id"], "cancelled")


def test_names_of_tools_stay_on_this_computer(service: LangSmithServer) -> None:
    call = ToolCallRecord("c" * 32, "d" * 32, "private__search", "completed")
    send(replace(RECORD, tool_calls=(call,), earlier_model_calls=(CALL,)))
    sent = json.dumps(service.named("request"))
    assert "private__search" not in sent
    assert "tool_calls" not in sent


def test_model_call_of_a_skill_is_a_part_of_the_skill(service: LangSmithServer) -> None:
    send(replace(RECORD, skill=StepRecord("datetime", 0.1, 2.2)))
    [skill] = service.named("datetime")
    [model] = service.named("small")
    assert model["parent_run_id"] == skill["id"]
    assert model["dotted_order"].startswith(skill["dotted_order"] + ".")


def test_unverified_usage_is_not_counted(service: LangSmithServer) -> None:
    call = replace(CALL, outcome="invalid_response", report_verified=False)
    send(replace(RECORD, outcome="failed", failure="model_failed", model_call=call))
    [model] = service.named("small")
    assert "usage_metadata" not in metadata(model)
    assert metadata(model)["reported_by_service"]["unverified_usage"]["output_tokens"] == 9
    assert model["error"] == "invalid_response"
    assert service.named("request")[0]["error"] == "model_failed"


def test_unknown_usage_is_not_zero(service: LangSmithServer) -> None:
    reported = InferenceFinished("stop", TokenUsage(output_tokens=9))
    send(replace(RECORD, model_call=replace(CALL, reported=reported, first_text_seconds=None)))
    send(replace(RECORD, model_call=replace(CALL, reported=None)))
    for model in service.named("small"):
        assert "usage_metadata" not in metadata(model)
    assert not service.named("small")[0].get("events")


def test_skill_cancellation_and_refusal(service: LangSmithServer) -> None:
    skill = StepRecord("datetime", 0.1, 0.2)
    send(replace(RECORD, outcome="cancelled", response=None, skill=skill, model_call=None))
    assert service.named("datetime")[0]["run_type"] == "tool"
    assert service.named("request")[0]["error"] == "cancelled"
    send(RefusedRequest(ClientId("test"), NOW, "conversation_busy"))
    [refused] = service.named("refused request")
    assert refused["error"] == "conversation_busy"
    assert refused["trace_id"] == refused["id"]


# Privacy


async def test_nothing_else_is_sent(
    service: LangSmithServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither text of a defective provider, nor what the SDK would add by itself."""
    for name, value in {
        "ENDPOINT": "https://private.invalid",
        "API_KEY": "lsv2_pt_private",
        "PROJECT": "private",
        "WORKSPACE_ID": "private",
        "TRACING_SAMPLING_RATE": "0",
        "TRACING_MODE": "otel",
        "HIDE_METADATA": "true",
        "AGENT_ID": "private",
        "AGENT_ENVIRONMENT": "production",
        "PRIVATE": "private",
    }.items():
        monkeypatch.setenv(f"LANGSMITH_{name}", value)
    _READ_VARIABLE.cache_clear()
    private: Any = "private words"
    call = replace(CALL, provider=private, model=private, outcome=private)
    record = replace(RECORD, failure=private, model_call=call)
    writer = JsonlWriter(LangSmithExporter(LangSmithConfig(), KEY), NAMES)
    writer.start()
    writer(record)
    await writer.stop()
    [body] = service.bodies
    assert b"unrecognized" in body
    assert b"private" not in body
    assert "private" not in str(service.headers[0])
    for run in service.runs:
        assert set(run["extra"]) == {"metadata"}
        assert metadata(run)["thread_id"] == THREAD
        assert not run.get("inputs") and not run.get("outputs")


@pytest.mark.parametrize("key", ["", "lsv2_pt_personal", "lsv2_sk_service"])
def test_only_tracing_keys_are_accepted(key: str) -> None:
    with pytest.raises(ConfigurationError, match="tracing-only"):
        LangSmithExporter(LangSmithConfig(), key)


def test_destination_is_the_european_service() -> None:
    assert langsmith.ENDPOINT == "https://eu.api.smith.langchain.com"
    assert LangSmithExporter(LangSmithConfig(), KEY)._client.api_url == langsmith.ENDPOINT
    for unknown in ({"endpoint": "https://api.smith.langchain.com"}, {"agent_id": "Not valid"}):
        with pytest.raises(ValidationError):
            LangSmithConfig.model_validate(unknown)


@pytest.fixture
def proxy(monkeypatch: pytest.MonkeyPatch) -> Generator[list[str]]:
    """A proxy on this computer, named by the environment. It forwards nothing."""
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            requests.append(self.requestline)
            self.send_error(502)

        do_CONNECT = do_GET = do_POST

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    for name in ("http_proxy", "https_proxy", "all_proxy"):
        for variable in (name, name.upper()):
            monkeypatch.setenv(variable, f"http://127.0.0.1:{server.server_port}")
    try:
        yield requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def test_proxy_of_the_environment_gets_nothing(service: LangSmithServer, proxy: list[str]) -> None:
    send(RECORD)
    assert proxy == []
    assert len(service.named("request")) == 1


def test_proxy_does_not_undermine_the_isolation_of_tests(
    proxy: list[str], network_attempts: list[object]
) -> None:
    with pytest.raises(Exception):  # noqa: B017 -- the SDK has many kinds
        send(RECORD)
    assert proxy == []
    assert set(network_attempts) == {"eu.api.smith.langchain.com"}
    network_attempts.clear()


# Failures


@pytest.mark.parametrize("status", [307, 401, 403, 404, 429, 500, 503])
def test_refusals_are_reported(service: LangSmithServer, status: int) -> None:
    service.status = status
    # A redirect would take the key along.
    service.location = f"{service.url}/elsewhere" if status == 307 else None
    exporter = LangSmithExporter(LangSmithConfig(), KEY)
    with pytest.raises(Exception):  # noqa: B017 -- the SDK has many kinds
        exporter.append(line(RECORD))
    assert len(service.paths) <= 6
    assert "/elsewhere" not in service.paths
    service.status, service.location = 202, None
    exporter.append(line(RECORD))
    assert service.runs or status == 404


async def test_silent_service_delays_nobody(
    service: LangSmithServer, caplog: pytest.LogCaptureFixture
) -> None:
    service.hold = threading.Event()
    exporter = LangSmithExporter(LangSmithConfig(), KEY)
    writer = JsonlWriter(exporter, NAMES, queue_size=2, stop_timeout=0.2)
    writer.start()
    began = time.monotonic()
    for _ in range(20):
        writer(RECORD)
    assert time.monotonic() - began < 0.5
    await writer.stop()
    assert time.monotonic() - began < 1.5
    assert "some are being lost" in caplog.text


# Activation


def runtime_with(**config: object) -> NexusRuntime:
    langsmith_config = LangSmithConfig.model_validate({"enabled": True} | config)
    return NexusRuntime(Settings(observability=ObservabilityConfig(langsmith=langsmith_config)))


def test_export_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    assert NexusRuntime(Settings())._record_writers == []


@pytest.mark.parametrize("problem", ["no key", "wrong key", "no package"])
async def test_nexus_runs_without_a_possible_export(
    problem: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    if problem != "no key":
        monkeypatch.setenv("LANGSMITH_API_KEY", "secret" if problem == "wrong key" else KEY)
    if problem == "no package":
        monkeypatch.delitem(sys.modules, "hic_svnt_nexus.observability.langsmith")
        monkeypatch.setitem(sys.modules, "langsmith", cast(Any, None))
    runtime = runtime_with()
    await runtime.start()
    await runtime.stop()
    assert runtime._record_writers == []
    assert "Nothing is sent to LangSmith: " in caplog.text
    assert "secret" not in caplog.text


# Isolation of all tests


async def test_tests_cannot_reach_langsmith(
    monkeypatch: pytest.MonkeyPatch,
    network_attempts: list[object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR)
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    runtime = runtime_with()
    await runtime.start()
    runtime._observe(RECORD)
    await runtime.stop()
    assert set(network_attempts) == {"eu.api.smith.langchain.com"}
    assert "Storing request records in LangSmith failed" in caplog.text
    network_attempts.clear()


def test_plugin_of_the_sdk_is_not_loaded(request: pytest.FixtureRequest) -> None:
    assert not request.config.pluginmanager.has_plugin("langsmith_plugin")


def test_the_origin_stays_on_this_computer(service: LangSmithServer) -> None:
    send(replace(RECORD, origin="evaluation"))
    send(RefusedRequest(ClientId("test"), NOW, "conversation_busy", "evaluation"))
    for run in (*service.named("request"), *service.named("refused request")):
        assert "origin" not in metadata(run)
        assert "evaluation" not in json.dumps(run, default=str)
