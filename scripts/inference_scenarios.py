"""Reviewed requests for captures and experiments.

Only these requests can be captured, so captures never hold private conversations.
They name no model, endpoint or service option: those belong to the configuration.
"""

from hic_svnt_nexus.harness.inference import GenerationOptions, InferenceRequest, Message

_SKY = Message("user", "Explain why the sky is blue in one sentence.")
_SUM = Message("user", "What is 17 + 25? Answer with the number only.")


def _options(max_output_tokens: int) -> GenerationOptions:
    return GenerationOptions(max_output_tokens, temperature=0, seed=42)


SCENARIOS: dict[str, InferenceRequest] = {
    # The request of EXP-004.
    "answer": InferenceRequest(
        (Message("system", "Respond in Italian. Use a single sentence."), _SKY), _options(128)
    ),
    "truncated": InferenceRequest((_SKY,), _options(8)),
    # These two need a profile with thinking enabled.
    "thinking": InferenceRequest((_SUM,), _options(2048)),
    "thinking-truncated": InferenceRequest((_SUM,), _options(32)),
}

SHORT = InferenceRequest((_SKY,), _options(64))


def long_request(label: str, max_output_tokens: int) -> InferenceRequest:
    """A request that uses up its limit; a different ``label`` avoids a cached prompt."""
    text = (
        f"Exercise {label}. Write a numbered list of 100 distinct interesting facts "
        "about the natural world. Use a short sentence for every fact."
    )
    return InferenceRequest((Message("user", text),), _options(max_output_tokens))
