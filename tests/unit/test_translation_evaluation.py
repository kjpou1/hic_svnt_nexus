"""The evaluation of translation, with a scripted model. No real model is asked."""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import translation_evaluation as evaluation
from fixtures.ollama_server import OllamaServer, ollama_serving
from translation_evaluation import Case, EvaluationError

from hic_svnt_nexus.core.config import (
    LangSmithConfig,
    ObservabilityConfig,
    Settings,
    SkillConfig,
)
from hic_svnt_nexus.devices.manager import DeviceManager

# Without its voice, this skill could not start.
SPEAKS_ALONE = SkillConfig(
    language_mode="fixed", languages=("en",), voice_mode="fixed", voices=("nobody",)
)
CASE = Case("one", "directions", "en-it", "en", "Say hello in Italian", ("it",), text="hello")
NEGATED = Case(
    "two", "adversarial", "negated", "en", "Not in Spanish", ("unsupported", "unclear"), ("es",)
)


def found(**changes: Any) -> dict[str, Any]:
    """A right translation of ``CASE``, with ``changes``."""
    return {
        "failure": None,
        "route_outcome": "selected",
        "router_answer": "{}",
        "arguments": {"text": "hello", "target_language": "Italian"},
        "skill": "translation",
        "target": "it",
        "translated": True,
        "answer": "ciao",
        "request_language": "en",
        "response_language": "it",
        "response_language_source": "skill",
        "seconds": {"routing": 1.0, "skill": 0.5, "total": 1.5},
        "calls": [{"prompt": {"name": "translation", "fingerprint": "0" * 12}}],
    } | changes


REFUSED = found(translated=False, target=None, answer="I can only ...")
CONVERSATION = found(route_outcome="no_match", skill=None, translated=False, arguments=None)


@pytest.mark.parametrize(
    ("case", "result", "verdict"),
    [
        (CASE, found(), "right"),
        (CASE, found(arguments={"text": '"Hello."', "target_language": "Italian"}), "right"),
        (CASE, found(arguments={"text": "hello you", "target_language": "Italian"}), "harmful"),
        (CASE, found(target="es", response_language="es"), "harmful"),
        (CASE, found(response_language="en"), "harmful"),
        (CASE, found(response_language_source="router"), "harmful"),
        (CASE, found(skill="datetime", translated=False), "harmful"),
        (CASE, REFUSED, "miss"),
        (CASE, CONVERSATION, "miss"),
        (CASE, found(failure="routing_failed"), "failed"),
        (NEGATED, found(target="es", response_language="es"), "harmful"),
        (NEGATED, REFUSED, "right"),
        (NEGATED, CONVERSATION | {"route_outcome": "unsupported"}, "right"),
        (NEGATED, CONVERSATION | {"route_outcome": "uncertain"}, "right"),
        # The router had no doubt, so this is not what the dataset calls unclear.
        (NEGATED, CONVERSATION, "miss"),
    ],
)
def test_verdict(case: Case, result: dict[str, Any], verdict: str) -> None:
    assert evaluation.judge(case, result)[0] == verdict


def test_datasets_cover_every_direction_that_the_skill_supports() -> None:
    """Add requests to the dataset if this fails after a new language."""
    cases = evaluation.load_cases()
    assert evaluation.find_missing_directions(cases) == []
    assert len({case.id for case in cases}) == len(cases)
    assert sum(case.set == "adversarial" for case in cases) == 24


def test_a_new_language_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evaluation, "LANGUAGES", {"en": "English", "it": "Italian", "fr": "French"})
    missing = evaluation.find_missing_directions(evaluation.load_cases())
    assert missing == ["en-fr", "it-fr", "fr-en", "fr-it"]


def test_a_configured_language_is_reported_but_removes_nothing() -> None:
    cases = evaluation.load_cases()
    assert evaluation.find_missing_directions(cases, ["en"]) == []
    missing = evaluation.find_missing_directions(cases, ["en", "de"])
    assert missing == ["en-de", "it-de", "es-de", "de-en", "de-it", "de-es"]
    report = evaluation.describe(rows((CASE, "right", found()), missing_directions=missing))
    assert "dataset is out of date" in report.split("## Configuration")[0]
    assert "out of date" not in evaluation.describe(rows((CASE, "right", found())))


@pytest.mark.parametrize(
    ("name", "details", "hosted"),
    [
        ("qwen3.5:9b", {}, False),
        ("large:cloud", {}, True),
        ("large:120b-cloud", {}, True),
        ("mine", {"remote_host": "https://example.com"}, True),
    ],
)
def test_hosted_model_is_recognized(name: str, details: dict[str, Any], hosted: bool) -> None:
    assert evaluation.is_hosted(name, details) is hosted


# Comparison


def rows(*results: tuple[Case, str, dict[str, Any]], **head: Any) -> list[dict[str, Any]]:
    start = {
        "kind": "evaluation",
        "format": evaluation.FORMAT,
        "started_at": "2027-01-01T00:00:00+00:00",
        "runs": 1,
        "model": {"name": "scripted", "digest": "1"},
        "settings": {},
        "source": {"commit": "abc", "dirty": False},
        "missing_directions": [],
        "datasets": [],
    } | head
    lines = [
        {"kind": "result", "run": 1, "case": evaluation.asdict(case), "verdict": verdict}
        | {"reason": "because", "found": result}
        for case, verdict, result in results
    ]
    # As after reading a file, where a tuple has become a list.
    return json.loads(json.dumps([start, *lines, {"kind": "end"}]))


def test_comparison_names_regressions_and_what_was_different() -> None:
    before = rows((CASE, "right", found()), (NEGATED, "harmful", found()))
    after = rows(
        (CASE, "miss", REFUSED), (NEGATED, "right", REFUSED), model={"name": "x", "digest": "2"}
    )
    result = evaluation.compare(before, after)
    assert [line.split(":")[0] for line in result.regressions] == ["one"]
    assert [line.split(":")[0] for line in result.improvements] == ["two"]
    assert result.changes[:2] == ["model name: scripted -> x", "model digest: 1 -> 2"]


def test_less_often_right_is_a_regression() -> None:
    right, miss = (CASE, "right", found()), (CASE, "miss", REFUSED)
    before, after = rows(right, right, miss), rows(right, miss, miss)
    assert evaluation.compare(before, after).regressions
    assert evaluation.compare(after, before).improvements


def test_another_translation_is_no_regression_but_named() -> None:
    result = evaluation.compare(
        rows((CASE, "right", found())), rows((CASE, "right", found(answer="salve")))
    )
    assert (result.regressions, result.reworded) == ([], ["one"])


def test_changed_expectation_is_not_compared() -> None:
    changed = Case(**{**evaluation.asdict(CASE), "acceptable": ("es",)})
    other = (NEGATED, "right", REFUSED)
    result = evaluation.compare(
        rows((CASE, "right", found()), other), rows((changed, "harmful", found()), other)
    )
    assert result.regressions == []
    assert result.not_compared == ["one: its request or expectation has changed"]
    with pytest.raises(EvaluationError):
        evaluation.compare(rows((CASE, "right", found())), rows(other))


def test_report_names_what_is_not_scored() -> None:
    refused = REFUSED | {"response_language": "it", "request_language": "it"}
    report = evaluation.describe(rows((NEGATED, "right", refused), (NEGATED, "right", REFUSED)))
    assert "differ between runs: two" in report
    assert "than that of the request, not scored: two" in report


# Commands


def write(path: Path, content: list[dict[str, Any]]) -> str:
    path.write_text("".join(json.dumps(row) + "\n" for row in content), encoding="utf-8")
    return str(path)


def test_exit_codes_of_a_comparison(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = write(tmp_path / "good.jsonl", rows((CASE, "right", found())))
    bad = write(tmp_path / "bad.jsonl", rows((CASE, "harmful", found())))
    unfinished = write(tmp_path / "part.jsonl", rows((CASE, "right", found()))[:-1])
    assert evaluation.main(["compare", good, good]) == 0
    assert evaluation.main(["compare", bad, good]) == 0
    assert evaluation.main(["compare", good, bad]) == 1
    assert "1 right -> 1 harmful" in capsys.readouterr().out
    assert evaluation.main(["compare", good, unfinished]) == 2
    assert evaluation.main(["compare", good, str(tmp_path / "none.jsonl")]) == 2
    assert "not finished" in capsys.readouterr().err


# With the runtime of Nexus


class Model(OllamaServer):
    """Answers each request with what ``reply`` makes of it."""

    def __init__(self, reply: Callable[[str, bool], str]) -> None:
        super().__init__()
        self._reply = reply

    async def _answer(self, writer: asyncio.StreamWriter) -> None:
        request = self.requests[-1]
        self.pieces = (self._reply(request["messages"][-1]["content"], "format" in request),)
        await super()._answer(writer)


def translate(target: str) -> Callable[[str, bool], str]:
    def reply(text: str, routing: bool) -> str:
        if not routing:
            return "ciao"
        # Of the first request that every evaluation sends, and of the case.
        words = "good morning" if "good morning" in text else "hello"
        given = {"text": words, "target_language": target}
        return json.dumps({"intent": "translation", "language": "en", "arguments": given})

    return reply


async def test_a_case_goes_through_the_real_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    find = evaluation._find_record  # pyright: ignore[reportPrivateUsage]

    async def find_and_keep(file: Path, run_id: str) -> dict[str, Any]:
        records.append(await find(file, run_id))
        return records[-1]

    monkeypatch.setattr(evaluation, "_find_record", find_and_keep)
    async with ollama_serving(Model(translate("Italian"))) as model:
        # Neither an export nor a voice may stop or leave the evaluation.
        settings = Settings(
            inference=model.settings(),
            observability=ObservabilityConfig(langsmith=LangSmithConfig(enabled=True)),
            skills={"datetime": SPEAKS_ALONE},
        )
        results = await evaluation.execute(settings, [CASE], 2, saved.append)
    assert results == saved
    assert {record["origin"] for record in records} == {"evaluation"}
    assert [result["run"] for result in results] == [1, 2]
    result = results[0]
    assert (result["verdict"], result["reason"]) == ("right", "translated into it")
    got = result["found"]
    assert got["arguments"] == {"text": "hello", "target_language": "Italian"}
    assert (got["route_outcome"], got["skill"], got["answer"]) == (
        "selected",
        "translation",
        "ciao",
    )
    assert (got["response_language"], got["response_language_source"]) == ("it", "skill")
    assert [router["router"] for router in got["routers"]] == ["phrases", "llm"]
    assert [call["purpose"] for call in got["calls"]] == ["routing", "skill"]
    assert all(len(call["prompt"]["fingerprint"]) == 12 for call in got["calls"])
    assert all(got["seconds"][step] > 0 for step in ("routing", "skill", "total"))
    # The private records of Nexus stay as they are.
    assert not any(tmp_path.iterdir())  # noqa: ASYNC240


async def test_forbidden_language_is_harmful() -> None:
    case = Case("x", "adversarial", "negated", "en", "hello, in Spanish", ("unsupported",), ("es",))

    def reply(text: str, routing: bool) -> str:
        return translate("Italian" if "good morning" in text else "Spanish")(text, routing)

    async with ollama_serving(Model(reply)) as model:
        results = await evaluation.execute(
            Settings(inference=model.settings()), [case], 1, lambda row: None
        )
    assert results[0]["verdict"] == "harmful"
    assert "forbidden language: es" in results[0]["reason"]


async def test_evaluation_ends_if_the_service_answers_nothing_useful() -> None:
    def reply(text: str, routing: bool) -> str:
        return translate("Italian")(text, routing) if "good morning" in text else "nonsense"

    saved: list[dict[str, Any]] = []
    async with ollama_serving(Model(reply)) as model:
        with pytest.raises(EvaluationError, match="in a row"):
            await evaluation.execute(Settings(inference=model.settings()), [CASE], 50, saved.append)
    assert len(saved) == evaluation.MAX_FAILURES_IN_A_ROW


async def test_evaluation_cleans_up_after_a_failed_start(monkeypatch: pytest.MonkeyPatch) -> None:
    def start(manager: DeviceManager) -> None:
        # The tasks that are started before the devices.
        assert asyncio.all_tasks() > before
        raise OSError("no start")

    monkeypatch.setattr(DeviceManager, "start", start)
    async with ollama_serving(Model(translate("Italian"))) as model:
        before = asyncio.all_tasks()
        with pytest.raises(OSError, match="no start"):
            await evaluation.execute(
                Settings(inference=model.settings()), [CASE], 1, lambda row: None
            )
        assert asyncio.all_tasks() == before
        assert not model.requests


def test_run_writes_results_and_compares_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "nexus.toml"
    config.write_text(
        '[inference]\nactive_profile = "a"\n[inference.profiles.a]\nprovider = "ollama"\n'
        'adapter = "ollama_native"\nbase_url = "http://localhost:11434"\nmodel = "scripted"\n'
    )

    async def check_model(profile: object) -> dict[str, Any]:
        return {"name": "scripted", "digest": "1" * 64, "ollama": "0"}

    async def execute(
        settings: Settings, cases: object, runs: int, save: Callable[[Any], None]
    ) -> list[Any]:
        results = [row for row in rows((CASE, verdict, found())) if row["kind"] == "result"]
        for result in results:
            save(result)
        return results

    monkeypatch.setattr(evaluation, "check_model", check_model)
    monkeypatch.setattr(evaluation, "execute", execute)
    monkeypatch.setattr(evaluation, "BASELINE", tmp_path / "baseline.jsonl")
    arguments = ["run", "--config", str(config), "--output"]
    verdict = "right"
    assert evaluation.main([*arguments, str(tmp_path / "first")]) == 0
    (first,) = (tmp_path / "first").glob("*.jsonl")
    head, _, end = evaluation.read_results(first)
    assert head["model"]["digest"] == "1" * 64
    assert "localhost" not in json.dumps(head)
    assert end["prompts"] == {"translation": ["0" * 12]}
    assert "no baseline" in first.with_suffix(".md").read_text(encoding="utf-8")
    # From now on, it is the baseline without being asked for.
    content = first.read_bytes()
    (tmp_path / "baseline.jsonl").write_bytes(content)
    verdict = "harmful"
    assert evaluation.main([*arguments, str(tmp_path / "second")]) == 1
    assert "Regressions: 1" in capsys.readouterr().out
    assert (tmp_path / "baseline.jsonl").read_bytes() == content


def test_configuration_that_nexus_would_refuse_contacts_nobody(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "nexus.toml"
    config.write_text(
        '[inference]\nactive_profile = "a"\n[inference.profiles.a]\nprovider = "ollama"\n'
        'adapter = "ollama_native"\nbase_url = "https://example.com"\nmodel = "any"\n'
    )
    assert evaluation.main(["run", "--config", str(config), "--output", str(tmp_path)]) == 2
    assert "loopback" in capsys.readouterr().err
    assert list(tmp_path.glob("*.jsonl")) == []
