# ADR 0013: what is recorded about a model call, and what can be inspected

Status: design accepted by Kenneth Pouncey, 2026-12-31, in three checkpoints. **Checkpoint 1 is implemented and accepted on the same day.** Checkpoints 2 and 3 are decided here and not built. It extends the records of [Milestone 03](../specifications/milestone-03-inference.md#66-checkpoint-032b5a--request-records) and the diagnostics of [ADR 0008](0008-local-diagnostic-content.md).

## Context

A request may now ask models twice: once to choose a skill, and once to answer or to carry out the skill. Activity showed that a router had asked a model, and little more. Five things were missing:

| Missing | Why |
|---|---|
| Which prompt it was | Stored since [ADR 0011](0011-prompts-and-model-access-for-skills.md), but not passed on by the Activity API |
| Why an answer was not accepted | In the log for `failed`, and **nowhere for `uncertain`** |
| Which skills were offered, and which schema applied | Not recorded |
| What exactly was sent and answered | Discarded when the call ended |
| A call during routing that was cancelled | **Looked as if it had never happened.** The record of a call left the router only with a decision, and a cancelled router returns none |

## Two levels

| | **Observability** | **Diagnostics** |
|---|---|---|
| Question | What happened, how long, at what price? | What did the model see, and what did it say? |
| Text of a conversation | Never | Yes |
| On | Always, if records are stored | Only if somebody turns it on |
| Where | Request records, log, LangSmith if enabled | The local store of ADR 0008, and nowhere else |
| Checkpoint | 1 | 2 and 3 |

## Decisions for observability (checkpoint 1)

### 1. `ModelCall` is the one place that records

Routing, conversation and skills all call a model through it, so nothing is recorded twice and nothing is forgotten. Each call gets a random `call_id`, a purpose (`routing`, `conversation` or `skill`), and the fingerprint of the schema that its answer had to follow. The harness makes the identifier itself, so that a call has one even if the service never answered.

### 2. A router says what it offered, and why it did not accept an answer

The reason is one of twelve fixed codes, such as `missing_argument`. **A code holds nothing of the answer,** so it may go wherever records go. If the model itself said *uncertain*, there is no reason: that was its answer.

### 3. A cancelled call stays visible

The engine gives routers a function, `RunContext.note_model_call`, and `ModelCall` calls it at its end. If routing returns, the attempts have their calls and nothing else is kept. If it does not, the run has them as `interrupted_route_calls`.

- **It is no new form of the run record.** One field was added.
- **Limits, for Milestone 07:** the attempts of an interrupted chain are not known, so neither is which router asked. A router has to pass the function on to `ModelCall`, and one that does not would lose its cancelled calls. If Nexus itself ends abruptly, nothing is recorded, as for every run. An agentic loop will need a list of calls for each run instead of one place for each kind.
- **A skill does not get the function.** Its only call is recorded by its own access to the model.

### 4. Old records stay readable

All fields are new, so `schema_version` stays 1. The page distinguishes *not recorded then* from *none*.

**LangSmith gets the new fields too,** if its export is on: names of skills and prompts, codes, fingerprints and identifiers. It got names and fingerprints before.

## Decisions for diagnostics (checkpoints 2 and 3)

1. **A switch of its own,** `observability.inference_diagnostics`, off by default, in the example, the local configuration and on the Settings page. Turning on voice diagnostics must not start to store chats. **The reverse has to be said clearly:** this switch stores what is said to the Donkey even if voice diagnostics are off, because the model receives it.
2. **The existing `DiagnosticStore`,** with its folder, retention and size limit. *Clear* deletes both kinds, and says so.
3. **What was really sent.** Only the adapter knows it, because it adds settings of its own. So it hands over the body as submitted, and nothing is put together afterwards.
4. **What the model really answered:** the visible text, unmodified, before anything reads it. Neither the records of the stream nor hidden thinking.
5. **Secrets.** URL and headers are not handed over. **That alone proves nothing about the body,** so checkpoint 2 has to check the body too. A user may still type a password into a chat, which no check can recognize reliably.
6. **Never to LangSmith.** Content has types of its own, which no exporter gets.

## Alternatives

- **Text in the request records,** removed again for LangSmith: rejected in ADR 0008 already. One forgotten filter would be enough.
- **Recording in the adapter:** each adapter would do it again, and none knows the purpose or the run.
- **Recording in the router:** each router would do it again, and conversation and skills need it too.
- **A context variable for the current run:** a run may begin in one task and be closed by another. The engine passes on explicitly, as it did before.
- **A framework for tracing** such as OpenTelemetry: a new dependency for one process, whose records exist already.
