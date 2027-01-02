"""What a model call costs, as far as somebody has said so in the configuration; see ADR 0018.

Nothing is assumed: without a configured basis, or without verified tokens, it is unknown. That is
never the same as 0.
"""

from collections.abc import Mapping

from hic_svnt_nexus.core.config import CostConfig
from hic_svnt_nexus.harness.records import ModelCallRecord

type Costs = Mapping[tuple[str, str], CostConfig]
"""By provider and model, as they are named in the records."""

UNKNOWN: dict[str, object] = {
    "basis": "unknown",
    "amount": None,
    "currency": None,
    "prices_of": None,
}


def describe_cost(call: ModelCallRecord, costs: Costs) -> dict[str, object] | None:
    """Return the cost to store with ``call``, or ``None`` if it was never sent."""
    if call.is_never_sent:
        return None
    config = costs.get((call.provider or "", call.model or ""))
    if config is None:
        return UNKNOWN
    if config.basis == "zero_metered":
        return UNKNOWN | {"basis": "zero_metered"}
    usage = call.verified_usage
    if usage is None or usage.input_tokens is None or usage.output_tokens is None:
        return UNKNOWN
    assert config.input_per_million is not None and config.output_per_million is not None
    assert config.prices_of is not None
    cached, cached_price = usage.cached_input_tokens or 0, config.cached_input_per_million
    if cached_price is None:
        cached, cached_price = 0, 0.0
    millionths = (
        (usage.input_tokens - cached) * config.input_per_million
        + cached * cached_price
        + usage.output_tokens * config.output_per_million
    )
    return {
        "basis": "estimated",
        "amount": round(millionths / 1_000_000, 12),
        "currency": config.currency,
        "prices_of": config.prices_of.isoformat(),
    }
