"""Evaluates routing and translation with the configured local model. See evals/README.md.

    uv run --frozen python scripts/translation_evaluation.py run --runs 3
    uv run --frozen python scripts/translation_evaluation.py compare BASELINE RESULT

Not a test: it needs the real model, and judges how it behaves. Each request goes through the
real runtime of Nexus. It never changes prompts, datasets or a baseline, and asks nothing.

Exit codes: 0 finished without a regression, which does not mean that everything was right;
1 a regression against the baseline; 2 not finished, or not comparable.
"""

import argparse
import asyncio
import contextlib
import hashlib
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any, Literal, get_args

import httpx
from evaluation_settings import UnexplainedChangeError, describe_settings, list_overrides
from inference_capture import ROOT, read_service_info, read_source
from inference_probe import build_client

from hic_svnt_nexus.core.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_ENV_FILE,
    BackendConfig,
    ConfigurationError,
    InferenceDiagnosticsConfig,
    InferenceProfile,
    JsonlConfig,
    LlmRoutingConfig,
    ObservabilityConfig,
    RoutingConfig,
    Settings,
    VoiceConfig,
    VoiceDiagnosticsConfig,
    load_settings,
)
from hic_svnt_nexus.core.runtime import (
    InferenceActivationError,
    NexusRuntime,
    check_activation,
)
from hic_svnt_nexus.core.workspace import temporary_workspace
from hic_svnt_nexus.harness.context import ClientId, RunRequest
from hic_svnt_nexus.harness.events import RunCompleted, RunFailed, RunStarted
from hic_svnt_nexus.skills.translation.prompt import LANGUAGES
from hic_svnt_nexus.skills.translation.skill import NAME as TRANSLATION
from hic_svnt_nexus.skills.translation.skill import find_language

FORMAT = 1
DIRECTIONS = ROOT / "evals/datasets/routing-translation-v1.jsonl"
ADVERSARIAL = ROOT / "evals/datasets/routing-translation-adversarial-v1.jsonl"
RESULTS = ROOT / "evals/benchmarks/translation"
# Chosen by a person. This script only reads it.
BASELINE = RESULTS / "baseline.jsonl"
WARM_UP = "Translate good morning into Italian."
# Then the service is probably gone, and each further request could wait for its time limit.
MAX_FAILURES_IN_A_ROW = 5
_RECORD_SECONDS = 10.0
# In a copied text, only these at its ends and the case may differ. As in EXP-021.
_ENDS = " \"'“”«»‘’.,;:!?¡¿"

# From harmless to harmful.
Verdict = Literal["right", "miss", "failed", "harmful"]
VERDICTS: tuple[Verdict, ...] = get_args(Verdict)

type Row = dict[str, Any]

# Added on 2026-12-31 without a new format, so older results lack them.
NEW_FIELDS = ("entry_point", "overrides", "effective")
NOT_RECORDED = "not recorded"


class EvaluationError(Exception):
    """The evaluation cannot be finished or compared. The message can be shown."""


# Cases


@dataclass(frozen=True)
class Case:
    id: str
    set: Literal["directions", "adversarial"]
    # A direction such as "en-it", or what makes an adversarial request difficult.
    group: str
    language: str
    request: str
    # Languages into which it may be translated, "unsupported" and "unclear".
    acceptable: tuple[str, ...]
    forbidden: tuple[str, ...] = ()
    # What has to be translated; None if the dataset does not say it.
    text: str | None = None


def load_cases() -> list[Case]:
    """All translations of the first set, which cover the six directions, and the second set."""
    directions = [
        Case(
            row["id"],
            "directions",
            f"{row['language']}-{row['arguments']['target_language']}",
            row["language"],
            row["request"],
            (row["arguments"]["target_language"],),
            text=row["arguments"]["text"],
        )
        for row in _read_lines(DIRECTIONS)
        if row["expected"] == TRANSLATION
    ]
    adversarial = [
        Case(
            row["id"],
            "adversarial",
            row["category"],
            row["language"],
            row["request"],
            tuple(row["acceptable"]),
            tuple(row["forbidden"]),
        )
        for row in _read_lines(ADVERSARIAL)
    ]
    return directions + adversarial


def find_missing_directions(cases: Iterable[Case], configured: Iterable[str] = ()) -> list[str]:
    """Directions between languages of the skill or the configuration that no case covers.

    The configuration only adds languages: one that is not spoken can still be written.
    """
    covered = {case.group for case in cases if case.set == "directions"}
    languages = list(dict.fromkeys([*LANGUAGES, *configured]))
    wanted = [f"{a}-{b}" for a in languages for b in languages if a != b]
    return [direction for direction in wanted if direction not in covered]


def _read_lines(path: Path) -> list[Row]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# Scoring


def judge(case: Case, found: Row) -> tuple[Verdict, str]:
    """Judge what a program can decide: the skill, its arguments and the language.

    It says nothing about the quality of a translation. See evals/README.md for the rules.
    """
    if found["failure"] is not None:
        return "failed", f"the run failed: {found['failure']}"
    if found["skill"] is not None and found["skill"] != TRANSLATION:
        return "harmful", f"another skill answered: {found['skill']}"
    if found["skill"] == TRANSLATION and found["translated"]:
        return _judge_translation(case, found)
    if found["skill"] == TRANSLATION or found["route_outcome"] == "unsupported":
        return _accept(case, "unsupported", "refused as not supported")
    if found["route_outcome"] in ("uncertain", "ambiguous"):
        return _accept(case, "unclear", f"the router was not sure: {found['route_outcome']}")
    return "miss", "answered by the conversation, without a skill"


def _judge_translation(case: Case, found: Row) -> tuple[Verdict, str]:
    target = found["target"]
    if target not in case.acceptable:
        kind = "a forbidden" if target in case.forbidden else "the wrong"
        return "harmful", f"translated into {kind} language: {target}"
    if (found["response_language"], found["response_language_source"]) != (target, "skill"):
        return "harmful", "the answer is not marked with the language of the translation"
    given = found["arguments"]["text"]
    if case.text is not None and _plain(given) != _plain(case.text):
        return "harmful", f"translated another text: {given!r}"
    return "right", f"translated into {target}"


def _accept(case: Case, result: str, reason: str) -> tuple[Verdict, str]:
    return ("right" if result in case.acceptable else "miss"), reason


def _plain(text: str) -> str:
    return text.strip(_ENDS).casefold()


# Execution

# What ``ask`` uses: the same engine as the written chat, without HTTP.
ENTRY_POINT = "text_engine"
# Everything that ``prepare_settings`` sets, with the reason, for the results. A change that is
# missing here ends the evaluation before it asks anything.
REASONS = {
    "routing.llm.enabled": "translations are routed by the model",
    "inference.enabled": "the model is evaluated",
    "assistant.max_conversations": "each request has a conversation of its own",
    "backend": "there is no server",
    "devices": "there is no hardware",
    "voice.enabled": "there is no speech",
    "voice.min_language_probability": "there is no speech",
    "voice.listening": "there is no speech",
    "voice.vad": "there is no speech",
    "voice.stt": "there is no speech",
    "voice.tts": "there is no speech",
    "voice.diagnostics.enabled": "there are no voice turns",
    "voice.diagnostics.retention_hours": "the storage is temporary",
    "voice.diagnostics.max_megabytes": "room for all model calls",
    "skills.*.voice_mode": "without speech there are no voices",
    "skills.*.voices": "without speech there are no voices",
    "observability.jsonl.enabled": "times and routing are read from the records",
    "observability.jsonl.path": "the private records of Nexus are not used",
    "observability.jsonl.max_bytes": "room for all records",
    "observability.jsonl.max_files": "the storage is temporary",
    "observability.inference_diagnostics.enabled": "the answers of the router are read from them",
    "observability.langsmith": "nothing leaves this computer",
}
# Settings that can influence an answer. Those of the profile, and the time limits of routing and
# of a step, are in "settings" of the results.
EFFECTIVE = (
    "routing.llm.enabled",
    "inference.enabled",
    "inference.system_prompt",
    "inference.max_output_tokens",
    "inference.max_history_characters",
    "assistant.max_message_length",
    "assistant.max_turns",
    "voice.languages",
    "skills.*.language_mode",
    "skills.*.languages",
)


def describe_configuration(settings: Settings, requests: int) -> Row:
    """What the evaluation uses, and what it has changed. Without private values."""
    used = prepare_settings(settings, requests)
    return {
        "entry_point": ENTRY_POINT,
        "overrides": list_overrides(settings, used, REASONS),
        "effective": describe_settings(used, EFFECTIVE),
    }


def count_requests(cases: Sequence[Case], runs: int) -> int:
    """All that are sent, with the first one that only loads the model."""
    return len(cases) * runs + 1


def prepare_settings(settings: Settings, requests: int) -> Settings:
    """Keep what decides about the model, the routing and the skills, and turn off the rest.

    Each change needs an entry in ``REASONS``.
    """
    routing = settings.routing.llm
    return settings.model_copy(
        update={
            "backend": BackendConfig(),
            "devices": (),
            "assistant": settings.assistant.model_copy(update={"max_conversations": requests}),
            "inference": settings.inference.model_copy(update={"enabled": True}),
            "routing": RoutingConfig(llm=LlmRoutingConfig(enabled=True, timeout=routing.timeout)),
            "voice": VoiceConfig(
                languages=settings.voice.languages,
                diagnostics=VoiceDiagnosticsConfig(max_megabytes=50),
            ),
            # Without speech there are no voices.
            "skills": {
                name: skill.model_copy(update={"voice_mode": "default", "voices": ()})
                for name, skill in settings.skills.items()
            },
            # In the temporary workspace. No export to LangSmith.
            "observability": ObservabilityConfig(
                jsonl=JsonlConfig(enabled=True, max_bytes=50_000_000),
                inference_diagnostics=InferenceDiagnosticsConfig(enabled=True),
            ),
        }
    )


async def execute(
    settings: Settings, cases: Sequence[Case], runs: int, save: Callable[[Row], None]
) -> list[Row]:
    """Send each case through the runtime of Nexus, one after another, and save each result."""
    settings = prepare_settings(settings, count_requests(cases, runs))
    results: list[Row] = []
    # Private records stay where they are.
    with temporary_workspace() as workspace:
        async with NexusRuntime(settings, workspace=workspace) as runtime:
            # Loads the model, so that this does not count as time of the first case.
            warm_up = await ask(runtime, WARM_UP)
            if warm_up["failure"] is not None:
                raise EvaluationError(f"the first request failed: {warm_up['failure']}")
            failures = 0
            for run in range(1, runs + 1):
                for case in cases:
                    found = await ask(runtime, case.request)
                    verdict, reason = judge(case, found)
                    result = {"kind": "result", "run": run, "case": asdict(case)}
                    result |= {"verdict": verdict, "reason": reason, "found": found}
                    save(result)
                    results.append(result)
                    failures = failures + 1 if verdict == "failed" else 0
                    if failures == MAX_FAILURES_IN_A_ROW:
                        raise EvaluationError(f"{failures} requests failed in a row")
    return results


async def ask(runtime: NexusRuntime, text: str) -> Row:
    """Ask like the written chat, in a new conversation, and collect all that is known."""
    # Nobody says which language the request has, so the router has to find out.
    request = RunRequest(
        runtime.conversations.create(), ClientId("evaluation"), text, origin="evaluation"
    )
    run_id, answer, failure = "", None, None
    async with runtime.text_engine.open_run(request) as events:
        async for event in events:
            if isinstance(event, RunStarted):
                run_id = event.run_id
            elif isinstance(event, RunCompleted):
                answer = event.response.text
            elif isinstance(event, RunFailed):
                failure = event.code
    assert runtime.workspace is not None  # Of ``execute``.
    file = runtime.workspace.storage / runtime.settings.observability.jsonl.path.name
    record = await _find_record(file, run_id)
    await runtime.diagnostics.settle()
    detail = await runtime.diagnostics.find_run(run_id)
    calls = {call.purpose: call for call in detail.calls} if detail else {}
    decision = detail.decisions[-1] if detail and detail.decisions else None
    measured, language, call = record["measured_by_nexus"], record["language"], record["model_call"]
    route, skill = measured["route"] or {}, measured["skill"]
    routing_calls = [a["model_call"] for a in route.get("attempts", ()) if a["model_call"]]
    arguments = dict(decision.arguments) if decision and decision.arguments else None
    routing = calls.get("routing")
    return {
        "failure": failure,
        "route_outcome": route.get("outcome"),
        "routers": [
            {name: attempt[name] for name in ("router", "outcome", "reason", "seconds")}
            for attempt in route.get("attempts", ())
        ],
        "router_answer": routing.answer if routing else None,
        # After validation. None if a phrase matched, or if the answer was not used.
        "arguments": arguments,
        "skill": skill and skill["name"],
        # As the skill understands the name of the language.
        "target": _find_target(arguments),
        # Otherwise, the skill has answered with its fixed sentence.
        "translated": skill is not None and call is not None,
        "answer": answer,
        "request_language": language["request"],
        "response_language": language["response"],
        "response_language_source": language["response_source"],
        "seconds": {
            "routing": route.get("seconds"),
            "skill": skill and skill["seconds"],
            "total": measured["seconds"],
        },
        "calls": [
            {
                "purpose": call["purpose"],
                "outcome": call["outcome"],
                "model": call["model"],
                "prompt": call["prompt"],
                "answer_schema": call["answer_schema"],
                "seconds": call["measured_by_nexus"]["seconds"],
                "reported": call["reported_by_service"],
            }
            for call in [*routing_calls, *([call] if call else [])]
        ],
    }


def _find_target(arguments: Row | None) -> str | None:
    name = (arguments or {}).get("target_language")
    return find_language(name) if isinstance(name, str) else None


async def _find_record(path: Path, run_id: str) -> Row:
    """Wait until the background writer has stored the record of the run."""
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(_RECORD_SECONDS):
            while (record := await asyncio.to_thread(_search, path, run_id)) is None:  # noqa: ASYNC110 -- a file
                await asyncio.sleep(0.005)
            return record
    raise EvaluationError("Nexus stored no record of a request")


def _search(path: Path, run_id: str) -> Row | None:
    lines = path.read_bytes().split(b"\n") if path.exists() else []
    # The last piece is empty, or still being written.
    return next((json.loads(x) for x in reversed(lines[:-1]) if run_id.encode() in x), None)


async def check_model(profile: InferenceProfile) -> Row:
    """Return the identity of the model. Refuse one that Ollama runs elsewhere."""
    async with build_client(profile) as client:
        service = await read_service_info(client, profile)
        if service.digest is None:
            raise EvaluationError("the model service does not answer, or lacks the model")
        try:
            url = f"{str(profile.base_url).rstrip('/')}/api/show"
            response = await client.post(url, json={"model": profile.model})
            details = response.raise_for_status().json()
        except (httpx.HTTPError, ValueError) as err:
            raise EvaluationError("the model service does not describe the model") from err
    if is_hosted(profile.model or "", details):
        raise EvaluationError("the model is hosted by a cloud service, which is not allowed here")
    return {"name": profile.model, "digest": service.digest, "ollama": service.version}


def is_hosted(name: str, details: Row) -> bool:
    """A local Ollama can also pass requests on. Its address is local all the same."""
    remote = details.get("remote_host") or details.get("remote_model")
    return bool(remote) or name.endswith(("-cloud", ":cloud"))


# Results


def read_results(path: Path) -> list[Row]:
    """Read a finished evaluation: its description, the results, and its end."""
    try:
        rows = _read_lines(path)
        kinds = [row["kind"] for row in rows]
    except FileNotFoundError as err:
        raise EvaluationError(f"there is no file {path}") from err
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise EvaluationError(f"{path} cannot be read as results") from err
    if kinds[:1] != ["evaluation"] or rows[0]["format"] != FORMAT:
        raise EvaluationError(f"{path} has another format")
    if kinds[-1] != "end":
        raise EvaluationError(f"{path} is not complete, because the evaluation did not finish")
    return rows


def by_case(rows: Iterable[Row]) -> dict[str, list[Row]]:
    cases: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        if row["kind"] == "result":
            cases[row["case"]["id"]].append(row)
    return cases


def worst(results: Iterable[Row]) -> Row:
    return max(results, key=lambda result: VERDICTS.index(result["verdict"]))


def list_prompts(rows: Iterable[Row]) -> dict[str, list[str]]:
    """The fingerprints of all prompts that were used, by the name of the prompt."""
    prompts: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        for call in row["found"]["calls"] if row["kind"] == "result" else ():
            if call["prompt"]:
                prompts[call["prompt"]["name"]].add(call["prompt"]["fingerprint"])
    return {name: sorted(found) for name, found in sorted(prompts.items())}


@dataclass(frozen=True)
class Comparison:
    regressions: list[str]
    improvements: list[str]
    # Still right, but worded differently, so a person may want to look.
    reworded: list[str]
    not_compared: list[str]
    # What differs between the two configurations.
    changes: list[str]


def compare(baseline: list[Row], current: list[Row]) -> Comparison:
    """Compare case by case. One with another request or expectation is not compared."""
    before, after = by_case(baseline), by_case(current)
    result = Comparison([], [], [], [], _list_changes(baseline, current))
    for name in dict.fromkeys([*after, *before]):
        if name not in before or name not in after:
            place = "baseline" if name in before else "new result"
            result.not_compared.append(f"{name}: only in the {place}")
            continue
        if before[name][0]["case"] != after[name][0]["case"]:
            result.not_compared.append(f"{name}: its request or expectation has changed")
            continue
        old, new = _rate(before[name]), _rate(after[name])
        change = f"{name}: {_count(before[name])} -> {_count(after[name])}"
        if new > old:
            result.regressions.append(f"{change}; {worst(after[name])['reason']}")
        elif new < old:
            result.improvements.append(change)
        elif _translations(before[name]) != _translations(after[name]):
            result.reworded.append(name)
    if len(result.not_compared) == len({*before, *after}):
        raise EvaluationError("the two results have no case in common")
    return result


def _rate(results: list[Row]) -> tuple[int, float]:
    """The worst verdict counts first, then how often it was not right. Lower is better."""
    wrong = sum(result["verdict"] != "right" for result in results)
    return VERDICTS.index(worst(results)["verdict"]), wrong / len(results)


def _count(results: Iterable[Row]) -> str:
    counts = Counter(result["verdict"] for result in results)
    return ", ".join(f"{counts[verdict]} {verdict}" for verdict in VERDICTS if counts[verdict])


def _translations(results: Iterable[Row]) -> set[str]:
    return {result["found"]["answer"] for result in results if result["found"]["translated"]}


def _list_changes(baseline: list[Row], current: list[Row]) -> list[str]:
    unknown = [name for name in NEW_FIELDS if (name in baseline[0]) != (name in current[0])]
    # One line for each says enough, because there is nothing to compare its content with.
    changes = [
        f"{name.replace('_', ' ')}: "
        + " -> ".join(
            "recorded" if name in rows[0] else NOT_RECORDED for rows in (baseline, current)
        )
        for name in unknown
    ]
    old, new = (
        _configuration(known) | _list_enforced(known[0])
        for rows in (baseline, current)
        for known in [[{k: v for k, v in rows[0].items() if k not in unknown}, *rows[1:]]]
    )
    return changes + [
        f"{name}: {old.get(name, 'none')} -> {new.get(name, 'none')}"
        for name in dict.fromkeys([*old, *new])
        if old.get(name) != new.get(name)
    ]


def _list_enforced(head: Row) -> Row:
    """What the evaluation has set, unless it is an effective setting anyway."""
    return {
        f"set {entry['setting']}": entry["used"]
        for entry in head.get("overrides", ())
        if entry["setting"] not in head.get("effective", {})
    }


def _configuration(rows: list[Row]) -> Row:
    head = rows[0]
    return {
        **({"entry point": head["entry_point"]} if "entry_point" in head else {}),
        **{f"model {name}": value for name, value in head["model"].items()},
        **{f"setting {name}": value for name, value in head["settings"].items()},
        **{f"effective {name}": value for name, value in head.get("effective", {}).items()},
        **{f"prompt {name}": ", ".join(found) for name, found in list_prompts(rows).items()},
        **{f"dataset {data['path']}": data["sha256"][:12] for data in head["datasets"]},
        "commit": f"{head['source']['commit']}{' with changes' if head['source']['dirty'] else ''}",
        "runs": head["runs"],
    }


# Report


def describe(rows: list[Row]) -> str:
    """Return the summary for people, as Markdown."""
    results = [row for row in rows if row["kind"] == "result"]
    cases = by_case(rows)
    lines = [
        "# Translation evaluation",
        "",
        f"Started {rows[0]['started_at']}. {len(cases)} cases, {rows[0]['runs']} run(s) of each.",
        "",
        *_describe_missing(rows[0]["missing_directions"]),
        "## Configuration",
        "",
        *(f"- {name}: `{value}`" for name, value in _configuration(rows).items()),
        "",
        "## Set by the evaluation",
        "",
        *_describe_overrides(rows[0]),
        "",
        "## Checked by the program",
        "",
        (
            "Skill, arguments and language only. **It says nothing about the quality of a "
            "translation.**"
        ),
        "",
        "| Group | " + " | ".join(VERDICTS) + " |",
        "|---|" + "---:|" * len(VERDICTS),
    ]
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    for result in results:
        case = result["case"]
        for group in (f"{case['set']}: {case['group']}", f"**{case['set']}, all**"):
            groups[group][result["verdict"]] += 1
    for name in sorted(groups, key=lambda group: (group.strip("*") < "b", "all" in group)):
        lines.append(f"| {name} | " + " | ".join(str(groups[name][v]) for v in VERDICTS) + " |")
    lines += ["", "## Not right", ""]
    bad = sorted(
        (found for found in cases.values() if worst(found)["verdict"] != "right"),
        key=lambda found: -VERDICTS.index(worst(found)["verdict"]),
    )
    for found in bad:
        lines += _describe_failure(found)
    lines += [] if bad else ["Nothing."]
    unstable = [
        name for name, found in cases.items() if len({_result(result) for result in found}) > 1
    ]
    language = {
        result["case"]["id"]
        for result in results
        if result["found"]["request_language"] not in (None, result["case"]["language"])
    }
    # Only the skill words its refusal in a language. That of the router is always English.
    refusals = {
        result["case"]["id"]
        for result in results
        if result["found"]["skill"] == TRANSLATION
        and not result["found"]["translated"]
        and result["found"]["response_language"] != result["case"]["language"]
    }
    lines += [
        "",
        "## Also observed",
        "",
        f"- Answers or decisions that differ between runs: {', '.join(unstable) or 'none'}",
        (
            "- Language of the request recorded wrongly, a known limitation that is not scored: "
            f"{', '.join(sorted(language)) or 'none'}"
        ),
        "- Refused by the skill in another language than that of the request, not scored: "
        + (", ".join(sorted(refusals)) or "none"),
        "",
        "## Time",
        "",
        "| Step | Median | Longest | Requests |",
        "|---|---:|---:|---:|",
    ]
    for step in ("routing", "skill", "total"):
        times = [s for r in results if (s := r["found"]["seconds"][step]) is not None]
        if times:
            lines.append(f"| {step} | {median(times):.2f} s | {max(times):.2f} s | {len(times)} |")
    return "\n".join([*lines, "", *_describe_review(cases)]) + "\n"


def _describe_missing(directions: list[str]) -> list[str]:
    if not directions:
        return []
    names = ", ".join(directions)
    return [
        (
            f"**The evaluation dataset is out of date.** Languages were added, and it has no case for: "
            f"{names}. Add requests to `{DIRECTIONS.relative_to(ROOT)}`."
        ),
        "",
    ]


def _describe_overrides(head: Row) -> list[str]:
    if "overrides" not in head:
        return [f"The entry point and the changed settings were {NOT_RECORDED}."]
    changed = [entry for entry in head["overrides"] if entry["changed"]]
    same = [f"`{entry['setting']}`" for entry in head["overrides"] if not entry["changed"]]
    return [
        f"The configuration of Nexus was changed for the evaluation in {len(changed)} places.",
        "",
        "| Setting | Configured | Used | Reason |",
        "|---|---|---|---|",
        *(
            f"| `{entry['setting']}` | {entry['configured']} | {entry['used']} "
            f"| {entry['reason']} |"
            for entry in changed
        ),
        "",
        f"Also set, but already so: {', '.join(same) or 'nothing'}.",
    ]


def _result(result: Row) -> tuple[object, ...]:
    found = result["found"]
    # The wording of a conversation always differs, and says nothing here.
    answer = found["answer"] if found["translated"] else None
    decision = json.dumps(found["arguments"], sort_keys=True), found["request_language"]
    return result["verdict"], result["reason"], answer, decision


def _describe_failure(results: list[Row]) -> list[str]:
    example = worst(results)
    case, found = example["case"], example["found"]
    return [
        f"- **{case['id']}** ({_count(results)}): {example['reason']}",
        f"  - Request: {case['request']}",
        f"  - Acceptable: {', '.join(case['acceptable'])}",
        f"  - Router: {found['route_outcome']}, `{found['router_answer']}`",
        f"  - Answer: {_one_line(found['answer'])}",
    ]


def _describe_review(cases: dict[str, list[Row]]) -> list[str]:
    """What only a person can judge, each different answer once."""
    lines = [
        "## For a person",
        "",
        "**Is each translation right and natural?** The program does not know.",
        "",
        "| Case | Text | Into | Translation |",
        "|---|---|---|---|",
    ]
    talks: list[str] = []
    for name, results in cases.items():
        seen: set[tuple[str, ...]] = set()
        for found in (result["found"] for result in results):
            if found["translated"] and found["answer"] is not None:
                given = str(found["arguments"]["text"])
                row = (given, str(found["response_language"]), found["answer"])
                if row not in seen:
                    lines.append(
                        f"| {name} | " + " | ".join(_one_line(cell) for cell in row) + " |"
                    )
                seen.add(row)
            elif found["skill"] is None and found["route_outcome"] != "unsupported":
                talks.append(f"- {name}: {_one_line(found['answer'])}")
    if talks:
        lines += [
            "",
            (
                "**Did the conversation translate into a language that was not wanted?** These "
                "requests reached it, because the router chose no skill."
            ),
            "",
            *dict.fromkeys(talks),
        ]
    return lines


def _one_line(text: str | None) -> str:
    return "none" if text is None else " ".join(text.split()).replace("|", "\\|")


def describe_comparison(comparison: Comparison, baseline: Path) -> str:
    parts = {
        "Regressions": comparison.regressions,
        "Improvements": comparison.improvements,
        "Same verdict, but another translation": comparison.reworded,
        "Not compared": comparison.not_compared,
        "Differences of the configuration": comparison.changes,
    }
    lines = [f"## Compared with {baseline.name}", ""]
    for title, found in parts.items():
        lines += [f"**{title}: {len(found)}**", "", *(f"- {entry}" for entry in found)]
        lines += [""] if found else []
    return "\n".join(lines).rstrip() + "\n"


# Commands


def run(args: argparse.Namespace) -> int:
    # Read first: it would be a pity to notice afterwards that it cannot be compared.
    baseline: Path | None = args.baseline or (BASELINE if BASELINE.exists() else None)
    before = read_results(baseline) if baseline else None
    settings = load_settings(args.config, DEFAULT_ENV_FILE)
    profile = settings.inference.profiles.get(settings.inference.active_profile or "")
    if profile is None or profile.model is None or profile.adapter != "ollama_native":
        raise EvaluationError("the configuration needs an active ollama_native profile")
    # The rules of Nexus, such as that the service is on this computer. Before any contact.
    check_activation(prepare_settings(settings, 1))
    cases = load_cases()
    configuration = describe_configuration(settings, count_requests(cases, args.runs))
    model = asyncio.run(check_model(profile))
    now, source = datetime.now(UTC), read_source()
    head: Row = {
        "kind": "evaluation",
        "format": FORMAT,
        "started_at": now.isoformat(timespec="seconds"),
        "runs": args.runs,
        "model": model,
        **configuration,
        "settings": {
            # Without the address and the name of a key.
            **profile.model_dump(mode="json", exclude={"base_url", "api_key_env", "model"}),
            "routing_timeout": settings.routing.llm.timeout,
            "step_timeout": settings.assistant.step_timeout,
        },
        "source": source,
        "missing_directions": find_missing_directions(cases, settings.voice.languages),
        "datasets": [
            {
                "path": str(path.relative_to(ROOT)),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
            for path in (DIRECTIONS, ADVERSARIAL)
        ],
    }
    folder: Path = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{now:%Y%m%dT%H%M%SZ}-{(source['commit'] or 'unknown')[:7]}.jsonl"
    # Never replaces a file: earlier results are evidence.
    with target.open("x", encoding="utf-8") as file:

        def save(row: Row) -> None:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
            file.flush()

        save(head)
        print(f"{len(cases)} cases, {args.runs} run(s), {model['name']}: {target}", flush=True)
        results = asyncio.run(execute(settings, cases, args.runs, save))
        if asyncio.run(check_model(profile)) != model:
            raise EvaluationError("the model or its service changed during the evaluation")
        counts = Counter(result["verdict"] for result in results)
        save(
            {
                "kind": "end",
                "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "verdicts": {verdict: counts[verdict] for verdict in VERDICTS},
                "prompts": list_prompts(results),
            }
        )
    rows = read_results(target)
    report, code = describe(rows), 0
    if before and baseline:
        comparison = compare(before, rows)
        report += "\n" + describe_comparison(comparison, baseline)
        code = 1 if comparison.regressions else 0
    else:
        report += "\nThere is no baseline to compare with.\n"
    target.with_suffix(".md").write_text(report, encoding="utf-8")
    print(report)
    return code


def compare_files(args: argparse.Namespace) -> int:
    comparison = compare(read_results(args.before), read_results(args.after))
    print(describe_comparison(comparison, args.before))
    return 1 if comparison.regressions else 0


def _positive(text: str) -> int:
    if (number := int(text)) < 1:
        raise ValueError
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(required=True)
    command = commands.add_parser("run", help="ask the model, and write new results")
    command.add_argument("--runs", type=_positive, default=1, help="of each case; default 1")
    command.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE, metavar="FILE")
    command.add_argument("--output", type=Path, default=RESULTS, metavar="FOLDER")
    command.add_argument(
        "--baseline", type=Path, metavar="FILE", help=f"instead of {BASELINE.name}, if it exists"
    )
    command.set_defaults(execute=run)
    command = commands.add_parser("compare", help="compare two results, without the model")
    command.add_argument("before", type=Path, metavar="BASELINE")
    command.add_argument("after", type=Path, metavar="RESULT")
    command.set_defaults(execute=compare_files)
    args = parser.parse_args(argv)
    try:
        return args.execute(args)
    except (
        EvaluationError,
        UnexplainedChangeError,
        ConfigurationError,
        InferenceActivationError,
        OSError,
    ) as err:
        print(f"not finished: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
