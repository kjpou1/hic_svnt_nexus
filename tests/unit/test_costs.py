"""What a model call costs: from configured prices, zero metered, or unknown. Never assumed."""

import json
from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from fixtures.records import CALL, NOW, TOOL_RUN
from pydantic import ValidationError

from hic_svnt_nexus.core.config import CostConfig
from hic_svnt_nexus.harness.inference import InferenceFinished, TokenUsage
from hic_svnt_nexus.harness.records import ModelCallRecord
from hic_svnt_nexus.observability.costs import UNKNOWN, Costs, describe_cost
from hic_svnt_nexus.observability.jsonl import to_json

PRICES: dict[str, Any] = {
    "basis": "estimated",
    "currency": "USD",
    "input_per_million": 2,
    "output_per_million": 10,
    "prices_of": "2027-01-02",
}
LOCAL: tuple[str, str] = ("local", "small")


def used(read: int | None, written: int | None, cached: int | None = None) -> ModelCallRecord:
    return replace(CALL, reported=InferenceFinished("stop", TokenUsage(read, written, cached)))


def cost(call: ModelCallRecord, **changes: Any) -> Any:
    return describe_cost(call, {LOCAL: CostConfig.model_validate(PRICES | changes)})


@pytest.mark.parametrize(
    ("call", "cached_price", "amount"),
    [
        (used(1000, 100), None, 0.003),
        # Without a price of their own, cached tokens cost as much as all others.
        (used(1000, 100, 400), None, 0.003),
        (used(1000, 100, 400), 0.5, 0.0024),
        # Not known how many were cached, so none of them is taken for cheaper.
        (used(1000, 100), 0.5, 0.003),
        (used(0, 0), None, 0),
    ],
)
def test_estimate(call: ModelCallRecord, cached_price: float | None, amount: float) -> None:
    found = cost(call, cached_input_per_million=cached_price)
    assert found["amount"] == pytest.approx(amount)
    assert (found["basis"], found["currency"]) == ("estimated", "USD")
    assert found["prices_of"] == "2027-01-02"


@pytest.mark.parametrize(
    "call",
    [
        used(None, 100),
        used(1000, None),
        replace(CALL, reported=None, report_verified=False, outcome="failed"),
        replace(used(1000, 100), report_verified=False),
        replace(used(1000, 100), model="another"),
    ],
    ids=["no_input", "no_output", "no_report", "unverified", "no_price"],
)
def test_without_prices_or_tokens_a_cost_is_unknown(call: ModelCallRecord) -> None:
    assert cost(call) == UNKNOWN
    assert describe_cost(call, {}) == UNKNOWN


def test_zero_metered_needs_no_tokens_and_has_no_amount() -> None:
    costs: Costs = {LOCAL: CostConfig(basis="zero_metered")}
    found = describe_cost(replace(CALL, reported=None, report_verified=False), costs)
    assert found == UNKNOWN | {"basis": "zero_metered"}


def test_a_call_that_was_never_sent_has_no_cost() -> None:
    call = replace(
        CALL, outcome="busy", provider=None, model=None, reported=None, report_verified=False
    )
    assert cost(call) is None


def test_every_model_call_is_stored_with_its_cost_if_it_is_asked_for() -> None:
    config = CostConfig.model_validate(PRICES)
    assert config.prices_of == date(2027, 1, 2)
    stored: Any = to_json(TOOL_RUN, {"local", "small"}, NOW, {LOCAL: config})
    [attempt] = stored["measured_by_nexus"]["route"]["attempts"]
    calls = [attempt["model_call"], *stored["earlier_model_calls"], stored["model_call"]]
    assert [call["cost"]["basis"] for call in calls] == ["estimated"] * 3
    # LangSmith gets the lines without.
    assert "cost" not in json.dumps(to_json(TOOL_RUN, {"local", "small"}, NOW))


@pytest.mark.parametrize(
    "changes",
    [
        {"basis": "zero_metered"},
        {"basis": "free"},
        {"currency": None},
        {"currency": "usd"},
        {"output_per_million": None},
        {"prices_of": None},
        {"input_per_million": -1},
        {"input_per_million": float("nan")},
        {"per_call": 1},
    ],
)
def test_contradictions_in_the_configuration_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CostConfig.model_validate(PRICES | changes)
