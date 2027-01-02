# ADR 0018: the cost of model calls

Status: accepted. The rules were approved by Kenneth Pouncey on 2026-12-31, as [extension 1 of Milestone 08](../specifications/milestone-08-agentic-execution.md#extension-1-resource-usage-and-costs). Kenneth asked on 2027-01-02 for the simplest implementation, which is [R6 of Milestone 09](../specifications/milestone-09-usage-and-cost.md#r6-what-a-request-cost).

## Context

Records have the tokens of each model call. Nothing says what they cost, and the page must not look as if they were free. Today, only the adapter for Ollama exists, and no service reports an amount.

## Decision

1. **A profile says what its calls cost,** in `[inference.profiles.NAME.cost]`: `zero_metered`, or `estimated` with prices, a currency and the date of the prices. Without it, the cost is *unknown*. An address proves nothing, so a local one is not taken for zero metered.
2. **The cost is calculated when the request is stored,** and kept with each model call, with the date of the prices. Nothing is calculated afterwards, so new prices change no earlier request.
3. **Unknown is never 0,** and amounts are added only within one currency. A call that was never sent costs nothing.
4. **Only the lowest step has a cost.** Requests and periods add up.
5. **The harness knows nothing about it.** The writer of the records adds it. LangSmith does not get it.

## Alternatives

| | Why not |
|---|---|
| A file of prices by model, or prices from the network | More than one active profile needs. Loading prices was ruled out |
| Calculating while reading | New prices would change the past |
| Zero for every address on this computer | A program there may forward to a paid service |

## Consequences

- **An estimate is no bill.** It lacks discounts, minimum amounts and taxes, and depends on the prices that somebody entered.
- A call that failed has no reported tokens, so its estimated cost is unknown, although the service may charge it.
- **An older Nexus refuses a `nexus.toml` with this section.**
- The basis *measured* of extension 1 is not built, because no service reports an amount. It can be added as another basis.
