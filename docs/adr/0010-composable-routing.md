# ADR 0010: composable routing

Status: decisions accepted by Kenneth Pouncey, 2026-12-30. Implemented in Milestone 06, and accepted by Kenneth on the same day after a test with the Donkey. It extends [ADR 0002](0002-harness-execution-architecture.md), whose `Router` returned a skill call or `None`. **Seen in the [evaluation](../../evals/benchmarks/translation/README.md) of 2026-12-31:** a request that the router declined may still be translated by the conversation. That is accepted for now ([D27](../roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation)).

## Context

Nexus finds skills with exact phrases. Better ways to recognize requests are examined in a separate project, `decision-routing-lab`, and nobody knows yet which will win. Several may work together: phrases first, a model for the rest.

`None` was not enough for that. It could mean *I have no opinion* and *nobody can do this*, and only after the first should another router be asked. The records did not say who had decided.

The [design](../specifications/milestone-06-routing-design.md) has the exact rules. The code is [router.py](../../src/hic_svnt_nexus/harness/router.py).

## Decisions

### 1. A decision is a skill call or a named reason

`RouteDecision.result` is a `SkillCall`, `no_match`, `unsupported`, `uncertain`, `ambiguous` or `failed`.

- **Why:** what follows depends on the reason. A decision with both a call and a reason cannot be written.
- **An expected failure is a result, and a defect is an exception.** So the chain needs to catch nothing, and hides neither a defect nor a cancellation.
- *Alternatives:* exceptions for expected failures would be a second way of reporting and lose the earlier attempts. A number for confidence does not mean the same in two models.

### 2. A chain is a router too

`CompositeRouter` asks its routers in order, each at most once. The engine knows the protocol only, and the runtime alone puts the chain together. Tests of the imports enforce both.

- *Alternative:* a list of routers in the engine. Every rule for falling back would then change the engine.

### 3. Careful by default

`no_match` always leads to the next router, and `unsupported` never. After `uncertain`, `ambiguous` and `failed` the chain stops, unless that step names the outcome in `passes_on`.

- **Why:** otherwise, a weaker router could overrule a definite no, and a service could be down for weeks without anybody noticing.
- **At the end,** the last outcome that was passed on is the result. `no_match` would claim that no router had an idea.

### 4. Uncertain requests may be talked about, and never acted upon

Until Nexus can ask what was meant, `uncertain` and `ambiguous` are answered by general conversation, like `no_match`. `unsupported` gets the fixed sentence without a model.

- **The conversation must not become a second way to an action.** Today it cannot: a model call has no tools and only the router chooses skills.
- **Obligation for Milestone 07:** when a model can call tools, a request with one of these two outcomes must not reach it with tools. This needs a decision and a test there.
- **The outcome stays what it was.** The record says `uncertain`, also when the model answered well.

### 5. Every attempt is recorded

For each router asked: name, outcome, duration, and why the chain stopped or went on. No text of the request, no arguments and no confidence.

- **Why:** from the final result alone, nobody can see that the first router fails each time, or that the second one is never needed.

## Consequences

- A new way of routing is a class with one method, and one line in the runtime.
- Every router has to know the difference between *no opinion* and *surely not*. A router that says `unsupported` too easily takes requests away from all others and from the model.
- The file, the export to LangSmith and the Activity API have more fields. `schema_version` stays 1. The details of a request on the Activity page show them, and say so if a record is older.
- One line more for each run in the log.

## Limitations

- **One decision has one call.** Several intents in one request need the loop of Milestone 07.
- If routing exceeds its time limit, is cancelled or has a defect, there is no decision, and the attempts before it are lost. The record then has the time only.
- Of a chain inside a chain, only the outer attempts are recorded.
- Skills do not describe their arguments yet. That waits for the first router that needs it.
- **Only phrases exist.** All other outcomes were tested with invented routers.

## Reconsider when

- Nexus can ask back. `uncertain` and `ambiguous` then need their candidates.
- A service for routing is added. `failed` may then deserve a reason of its own for the user, instead of `internal_error`.
- Two routers should be asked at the same time.
