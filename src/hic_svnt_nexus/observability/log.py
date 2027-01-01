"""Writes a summary of each request and voice turn to the operational log."""

import logging

from hic_svnt_nexus.harness.records import (
    ModelCallRecord,
    RefusedRequest,
    RequestRecord,
    RunOutcome,
    RunRecord,
)
from hic_svnt_nexus.voice.models import VoiceTurnRecord

_LOGGER = logging.getLogger(__name__)

_OUTCOMES: dict[RunOutcome, str] = {
    "completed": "run_completed",
    "failed": "run_failed",
    "cancelled": "cancelled",
}


def log_record(record: RequestRecord) -> None:
    """Log ``record``; a ``RunObserver``."""
    if isinstance(record, RefusedRequest):
        _LOGGER.info("Request refused: %s", record.reason)
        return
    if record.route_outcome is not None:
        _LOGGER.info(
            "Route of run %s: outcome=%s%s",
            record.run_id,
            record.route_outcome,
            "".join(
                f" {attempt.router}={attempt.outcome}"
                f"{f'({attempt.reason})' if attempt.reason else ''}"
                f",{attempt.then},{attempt.seconds:.3f}s"
                for attempt in record.route_attempts
            ),
        )
    for attempt in record.route_attempts:
        if attempt.model_call is not None:
            _log_call(f"Model call of router {attempt.router} in run", record, attempt.model_call)
    for call in record.interrupted_route_calls:
        _log_call("Model call of an interrupted routing in run", record, call)
    if record.skill is not None and record.language_policy is not None:
        _LOGGER.info(
            "Skill of run %s: skill=%s request_language=%s language_policy=%s response_language=%s",
            record.run_id,
            record.skill.name,
            _describe(record.request_language),
            record.language_policy,
            _describe(record.response_language),
        )
    for call in (*record.earlier_model_calls, record.model_call):
        if call is not None:
            _log_call("Model call of run", record, call)
    for tool in record.tool_calls:
        _LOGGER.info(
            "Tool call of run %s: tool=%s outcome=%s reason=%s elapsed_s=%s",
            record.run_id,
            _describe(tool.name),
            tool.outcome,
            tool.reason,
            _describe(tool.seconds),
        )
    _LOGGER.info("Run %s: %s after %.3fs", record.run_id, _OUTCOMES[record.outcome], record.seconds)


def _log_call(subject: str, record: RunRecord, call: ModelCallRecord) -> None:
    measurements = _measurements(call)
    _LOGGER.info(
        "%s %s: %s",
        subject,
        record.run_id,
        " ".join(f"{name}={_describe(value)}" for name, value in measurements.items()),
    )


def log_voice_turn(record: VoiceTurnRecord) -> None:
    """Log ``record``; a ``VoiceTurnObserver``."""
    details: dict[str, object | None] = {
        "turn": record.turn_id,
        "stage": record.failed_stage,
        "reason": record.failure,
        "run": record.run_id,
        "settings_revision": record.settings_revision,
        "language": record.language,
        "language_probability": record.language_probability,
        "min_language_probability": record.min_language_probability,
        "skill": record.skill,
        "language_policy": record.language_policy,
        "model": record.model,
        "listening_ended": record.listening_ended,
        "only_lead_in": record.only_lead_in or None,
        "speech_s": record.speech_seconds,
        **{f"{stage.name}_s": stage.seconds for stage in record.stages},
        "reply_language": record.reply_language,
        "voice_policy": record.voice_policy,
        "reply_voice": record.reply_voice,
        "reply_gain_db": record.reply_gain_db,
        "reply_characters": record.reply_characters,
        "reply_s": record.reply_seconds,
        "response_s": record.response_seconds,
        "playback": record.playback,
        "notice": None if record.notice == "none" else record.notice,
        "failure_tone": None if record.failure_tone == "none" else record.failure_tone,
        "suspiciously_short": record.suspiciously_short or None,
        "cleanup": "unknown" if record.cleanup_unknown else None,
    }
    _LOGGER.info(
        "Voice turn on %s: %s %s",
        record.device_id,
        record.outcome,
        " ".join(f"{k}={_describe(v)}" for k, v in details.items() if v is not None),
    )


def _measurements(call: ModelCallRecord) -> dict[str, object]:
    reported = call.reported
    result = call.outcome
    if reported is not None and call.outcome == "completed":
        result = reported.reason
    measured: dict[str, object] = {
        "provider": call.provider,
        "model": call.model,
        "result": result,
        "first_text_s": call.first_text_seconds,
        "elapsed_s": call.seconds,
        "delivery_s": call.delivery_seconds,
        "text_deltas": call.text_deltas,
    }
    if reported is None:
        return measured
    usage, timings = reported.usage, reported.timings
    claimed: dict[str, object] = {
        "input_tokens": usage.input_tokens,
        "cached_input_tokens": usage.cached_input_tokens,
        "output_tokens": usage.output_tokens,
        "service_total_s": timings.total_seconds,
        "service_load_s": timings.load_seconds,
        "service_prompt_s": timings.prompt_seconds,
        "service_generation_s": timings.generation_seconds,
    }
    # Under other names, so that nobody adds them up with valid ones.
    prefix = "" if call.report_verified else "unverified_"
    return measured | {f"{prefix}{name}": value for name, value in claimed.items()}


def _describe(value: object) -> str:
    if value is None:
        return "unknown"
    return f"{value:.3f}" if isinstance(value, float) else str(value)
