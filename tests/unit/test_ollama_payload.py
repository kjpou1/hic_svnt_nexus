"""Translation of neutral requests for Ollama. Nothing is sent."""

import json

import pytest

from hic_svnt_nexus.core.config import OllamaOptions
from hic_svnt_nexus.harness.inference import GenerationOptions, InferenceRequest, Message
from hic_svnt_nexus.inference.llm.ollama import _build_payload

HELLO = (Message("user", "Hello"),)


def test_complete_request() -> None:
    """The request of the first experiment in Teachable Moment 03."""
    request = InferenceRequest(
        (
            Message("system", "Respond in Italian. Use a single sentence."),
            Message("user", "Explain why the sky is blue in one sentence."),
        ),
        GenerationOptions(max_output_tokens=128, temperature=0, seed=42),
    )
    payload = _build_payload("qwen3.5:4b", request, OllamaOptions(think=False, num_ctx=4096))
    assert payload == {
        "model": "qwen3.5:4b",
        "messages": [
            {"role": "system", "content": "Respond in Italian. Use a single sentence."},
            {"role": "user", "content": "Explain why the sky is blue in one sentence."},
        ],
        "stream": True,
        "think": False,
        "options": {"temperature": 0, "seed": 42, "num_predict": 128, "num_ctx": 4096},
    }


def test_unspecified_options_are_left_out() -> None:
    payload = _build_payload(
        "m", InferenceRequest(HELLO, GenerationOptions(max_output_tokens=1)), OllamaOptions()
    )
    assert payload == {
        "model": "m",
        "messages": [{"role": "user", "content": "Hello"}],
        "stream": True,
        "options": {"num_predict": 1},
    }


def test_schema_and_penalty_are_sent() -> None:
    schema = {"type": "object", "properties": {"label": {"enum": ["a", None]}}}
    options = GenerationOptions(max_output_tokens=1, presence_penalty=0)
    payload = _build_payload("m", InferenceRequest(HELLO, options, schema), OllamaOptions())
    assert payload["format"] == schema
    assert payload["options"] == {"num_predict": 1, "presence_penalty": 0}


def test_zero_and_false_are_sent() -> None:
    request = InferenceRequest(HELLO, GenerationOptions(max_output_tokens=1, temperature=0, seed=0))
    payload = _build_payload("m", request, OllamaOptions(think=False))
    # Compared as JSON, because 0 == False in Python.
    assert json.dumps(payload["options"]) == '{"num_predict": 1, "temperature": 0, "seed": 0}'
    assert payload["think"] is False


@pytest.mark.parametrize("think", [True, False])
def test_think_is_not_a_model_option(think: bool) -> None:
    request = InferenceRequest(HELLO, GenerationOptions(max_output_tokens=1))
    payload = _build_payload("m", request, OllamaOptions(think=think))
    assert payload["think"] is think
    assert payload["options"] == {"num_predict": 1}


def test_history_keeps_its_order_and_exact_text() -> None:
    messages = (
        Message("user", " Hi\n"),
        Message("assistant", "a\u2028b"),
        Message("user", "Perché? "),
    )
    request = InferenceRequest(messages, GenerationOptions(max_output_tokens=1))
    assert _build_payload("m", request, OllamaOptions())["messages"] == [
        {"role": "user", "content": " Hi\n"},
        {"role": "assistant", "content": "a\u2028b"},
        {"role": "user", "content": "Perché? "},
    ]


def test_payloads_share_nothing() -> None:
    """Concurrent invocations must not be able to change each other's payload."""
    request = InferenceRequest(HELLO, GenerationOptions(max_output_tokens=1))
    first, second = (_build_payload("m", request, OllamaOptions()) for _ in range(2))
    assert first == second
    assert first["messages"] is not second["messages"]
    assert first["options"] is not second["options"]
