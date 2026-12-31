"""Foreign schemas: what they may demand, and what they may not cause."""

import time
from typing import Any

import pytest

from hic_svnt_nexus.integrations.mcp.schemas import find_problems


def test_problems_name_argument_and_rule_but_no_value() -> None:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "minLength": 3},
            "depth": {"enum": ["basic", "advanced"]},
            "domains": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["query", "depth"],
        "additionalProperties": False,
    }
    assert find_problems(schema, {"query": "abc", "depth": "basic"}) == ()
    arguments = {"query": "secret"[:2], "domains": ["a", 5], "else": 1}
    assert set(find_problems(schema, arguments)) == {
        ("query", "minLength"),
        ("domains.1", "type"),
        ("depth", "required"),
        ("", "additionalProperties"),
    }


def test_patterns_are_left_to_the_server() -> None:
    evil = r"^(a+)+$"
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {"x": {"type": "string", "pattern": evil}},
        "patternProperties": {evil: {"type": "string"}},
        "additionalProperties": False,
    }
    begin = time.monotonic()
    assert find_problems(schema, {"x": "a" * 60 + "!", "a" * 60 + "!": "y"}) == ()
    assert time.monotonic() - begin < 1


def test_a_small_schema_cannot_demand_endless_work() -> None:
    steps = {f"s{n}": {"allOf": [{"$ref": f"#/$defs/s{n + 1}"}] * 2} for n in range(40)}
    schema = {"type": "object", "$defs": steps | {"s40": {}}, "$ref": "#/$defs/s0"}
    begin = time.monotonic()
    assert find_problems(schema, {}) == (("", "schema_too_complex"),)
    assert time.monotonic() - begin < 10


@pytest.mark.parametrize("target", ["#", "#/$defs/none", "http://127.0.0.1:1/schema"])
def test_references_load_nothing_and_end(target: str, network_attempts: list[object]) -> None:
    schema = {"type": "object", "allOf": [{"$ref": target}]}
    [(_, rule)] = find_problems(schema, {})
    assert rule in ("schema_not_usable", "schema_too_complex")
    assert not network_attempts


def test_arguments_have_limits() -> None:
    deep: object = 1
    for _ in range(100_000):
        deep = [deep]
    schema = {"type": "object"}
    assert find_problems(schema, {"x": deep}) == (("", "too_deep"),)
    assert find_problems(schema, {"x": "y" * 200_000}) == (("", "too_long"),)
    assert find_problems(schema, {"x": float("nan")}) == (("", "no_json"),)
