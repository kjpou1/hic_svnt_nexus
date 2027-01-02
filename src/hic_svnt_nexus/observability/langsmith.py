"""Sends stored records to LangSmith as traces.

It is given the lines that a file would get, so nothing can be sent that ``to_json`` has
not checked. This module needs the optional dependency ``langsmith``.
"""

import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from langsmith import Client, agent_address
from langsmith.schemas import LangSmithInfo
from urllib3 import Retry

from hic_svnt_nexus.core.config import ConfigurationError, LangSmithConfig

# Not configurable: records may only go to the European service.
ENDPOINT = "https://eu.api.smith.langchain.com"
# Nobody has decided that the languages may leave this computer, and the names of tools show
# which services somebody uses. The model call is sent as a step of its own.
_KEPT_HERE = ("model_call", "language", "earlier_model_calls", "tool_calls", "origin")
KEY_PREFIX = "lsv2_tr_"
"""Of keys that can submit traces and read nothing."""


class LangSmithExporter:
    """Sends each record as one complete trace. It blocks, so it needs its own thread."""

    def __init__(self, config: LangSmithConfig, key: str) -> None:
        if not key.startswith(KEY_PREFIX):
            raise ConfigurationError("a tracing-only key is needed, which begins with lsv2_tr_")
        self._address = agent_address(config.agent_id, config.environment)
        self._errors: list[Exception] = []
        # The SDK also reads the environment. Whatever could change the destination, the
        # content or the time limits is therefore given here.
        self._client = Client(
            api_url=ENDPOINT,
            api_key=key,
            workspace_id="",
            # Its own queue and threads could not be bounded the way ours are.
            auto_batch_tracing=False,
            tracing_mode="langsmith",
            tracing_sampling_rate=1.0,
            # The SDK makes up to three attempts. More, below them, could last for minutes.
            retry_config=Retry(0),
            # Otherwise it describes this computer and its environment variables.
            omit_traced_runtime_info=True,
            hide_inputs=True,
            hide_outputs=True,
            hide_metadata=False,
            info=LangSmithInfo(),
            disable_prompt_cache=True,
            tracing_error_callback=self._errors.append,
        )
        # A proxy named by the environment would receive the connection instead.
        self._client.session.trust_env = False
        # A redirect would take the key and the record to another address.
        self._client.session.max_redirects = 0
        # It would repeat every failure, with parts of the key.
        logging.getLogger("langsmith").setLevel(logging.CRITICAL)

    def append(self, line: bytes) -> None:
        """Send the record in ``line`` or raise an exception."""
        self._errors.clear()
        runs = to_runs(json.loads(line))
        self._client.multipart_ingest(create=[run | {"address": self._address} for run in runs])
        # The SDK reports failures only here.
        if self._errors:
            raise self._errors[0]


def to_runs(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Describe a stored record as a trace: the request, and what happened during it."""
    details = {n: value for n, value in record.items() if n not in _KEPT_HERE}
    if record["kind"] == "refused_request":
        refused_at = datetime.fromisoformat(record["refused_at"])
        return [
            _run(uuid.uuid4(), "refused request", "chain", refused_at, 0, details, record["reason"])
        ]

    # The same identifier as in the file and the log.
    trace = uuid.UUID(record["run_id"])
    started_at = datetime.fromisoformat(record["started_at"])
    measured, call = record["measured_by_nexus"], record["model_call"]
    # LangSmith groups traces by this name, and wants it on every run.
    thread = {"thread_id": record["conversation_id"]}
    failure = None
    if record["outcome"] != "completed":
        failure = record["failure"] or record["outcome"]
    root = _run(
        trace, "request", "chain", started_at, measured["seconds"], details | thread, failure
    )
    runs = [root]

    def add(
        name: str,
        run_type: str,
        step: dict[str, Any],
        details: dict[str, Any],
        *,
        parent: dict[str, Any] = root,
        begins_after: float = 0,
        key: str | None = None,
    ) -> dict[str, Any]:
        child = _run(
            uuid.uuid5(trace, key or run_type),
            name,
            run_type,
            started_at + timedelta(seconds=begins_after + (step["offset_seconds"] or 0)),
            step["seconds"],
            details | thread,
            None,
        )
        child["trace_id"], child["parent_run_id"] = root["id"], parent["id"]
        child["dotted_order"] = f"{parent['dotted_order']}.{child['dotted_order']}"
        runs.append(child)
        return child

    def add_call(call: dict[str, Any], **place: Any) -> None:
        measured = call["measured_by_nexus"]
        child = add(call["model"] or "model", "llm", measured, _model_details(call), **place)
        if call["outcome"] != "completed":
            child["error"] = call["outcome"]
        first_text = measured["first_text_seconds"]
        if first_text is not None:
            time = datetime.fromisoformat(child["start_time"]) + timedelta(seconds=first_text)
            child["events"] = [{"name": "new_token", "time": time.isoformat()}]

    if route := measured["route"]:
        parent = add(
            "route",
            "chain",
            route,
            {name: route[name] for name in ("outcome", "attempts", "interrupted_model_calls")},
        )
        # Routers are asked one after the other.
        begins_after = route["offset_seconds"] or 0
        for number, attempt in enumerate(route["attempts"]):
            if attempt["model_call"]:
                add_call(
                    attempt["model_call"],
                    parent=parent,
                    begins_after=begins_after,
                    key=f"route-{number}",
                )
            begins_after += attempt["seconds"] or 0
        for number, interrupted in enumerate(route["interrupted_model_calls"]):
            # Its attempt is not known, so neither is when that began.
            add_call(
                interrupted,
                parent=parent,
                begins_after=route["offset_seconds"] or 0,
                key=f"route-interrupted-{number}",
            )
    # A skill asks the model itself, so its call is a part of it.
    answering = add(skill["name"], "tool", skill, {}) if (skill := measured["skill"]) else root
    if call:
        add_call(call, parent=answering)
    return runs


def _run(
    identifier: uuid.UUID,
    name: str,
    run_type: str,
    started_at: datetime,
    seconds: float | None,
    details: dict[str, Any],
    error: str | None,
) -> dict[str, Any]:
    return {
        "id": str(identifier),
        "trace_id": str(identifier),
        "dotted_order": f"{started_at:%Y%m%dT%H%M%S%fZ}{identifier}",
        "name": name,
        "run_type": run_type,
        "start_time": started_at.isoformat(),
        "end_time": (started_at + timedelta(seconds=seconds or 0)).isoformat(),
        "inputs": {},
        "outputs": {},
        "error": error,
        "extra": {"metadata": details},
    }


def _model_details(call: dict[str, Any]) -> dict[str, Any]:
    details = call | {"ls_provider": call["provider"], "ls_model_name": call["model"]}
    # LangSmith adds these up, so unverified counts stay among the other details.
    usage = (call["reported_by_service"] or {}).get("verified_usage") or {}
    read, written = usage.get("input_tokens"), usage.get("output_tokens")
    if read is not None and written is not None:
        counts = {"input_tokens": read, "output_tokens": written, "total_tokens": read + written}
        if usage["cached_input_tokens"] is not None:
            counts["input_token_details"] = {"cache_read": usage["cached_input_tokens"]}
        details["usage_metadata"] = counts
    return details
