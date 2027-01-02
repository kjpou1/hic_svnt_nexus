# ADR 0016: tool calls between harness and model, and bounded agentic execution

Status: accepted. Decisions 1 to 4 were approved by Kenneth Pouncey on 2026-12-31, as B1, B3 and B4 of [Milestone 08](../specifications/milestone-08-agentic-execution.md#can-wait-until-the-agentic-phase), with conditions for the contract. **Checkpoint 08.8 (a) implements decision 4 and was accepted on the same day. Decisions 1 to 3 followed on the same day, in a first version for the browser chat, accepted after [live tests](../specifications/milestone-08-agentic-execution.md#live-acceptance): [`harness/loop.py`](../../src/hic_svnt_nexus/harness/loop.py).** Its limits are in `LoopLimits`. There are no native tools yet, so [`McpAdministration.offer`](../../src/hic_svnt_nexus/core/mcp_administration.py) takes the place of the registry: it gives each run the tools that a person has permitted.

## Context

A model shall be able to ask for a tool during a run, get the result, and go on. Today, a run makes one pass ([ADR 0002](0002-harness-execution-architecture.md)), and the provider contract knows only text ([ADR 0004](0004-inference-provider-contract.md)).

**What was measured** in [EXP-019](../learning/experiments/EXP-019-Tool-Calling.md), with one local model:

| Observed | Effect on this record |
|---|---|
| A needed tool was called in 33 of 60 runs | About the model, and not about the contract. It decides about [enabling](#before-anything-is-enabled) |
| Each of the 260 calls arrived whole, with an id of its own | One event for each complete call |
| The reason of the end was `stop`, with and without calls | The reason cannot be the sign that a tool is wanted |
| Text came together with a call in 18 of 250 answers | Both are represented |
| Two calls in one answer occurred 10 times. **Always the clock and `add_days`, where the second one needs the result of the first** | All are represented. The errors there say nothing about calls that are [independent of each other](#dependent-calls-are-not-parallel-calls) |

## Decision 1: one engine

`AgentEngine` stays the only way into a run, for the chat, the voice and programs. Where it asks the model once today, a bounded loop will ask several times. The loop is a component of its own in `harness/loop.py`, and knows neither lease nor conversation. The engine decides who may converse, and commits.

- **Why:** lease, commit, cancellation, failures and records stay in one place.
- **Not chosen:** a second engine, which would copy all of that; a framework, which would bring its own provider and message types.

## Decision 2: only requests that matched nothing get tools

A run gets tools only for the outcome `no_match`. `uncertain` and `ambiguous` are still answered, and without any tool. This fulfils the [obligation of ADR 0010](0010-composable-routing.md#4-uncertain-requests-may-be-talked-about-and-never-acted-upon), and gets a test in 08.9. Phrases, routers and skills come first, as today.

## Decision 3: a registry for tools, apart from the skills

| | Skill | Tool |
|---|---|---|
| Chosen by | A router, before the run acts | The model, during the run |
| Gives | The final answer | Data for the model |

- **The permission of an agent is asked when the tool is offered, before it is called, and right before the request leaves.** Somebody may withdraw it meanwhile. The voice needs an [approval of its own](../specifications/milestone-08-agentic-execution.md#an-approval-of-its-own-for-the-voice) in addition.
- Registering a skill never gives a model a new ability.
- **Native tools and those of MCP are the same `Tool`,** with one `execute`. So a call of a model will take the same way to a server as one from the Lab: [one capability](../specifications/milestone-08-agentic-execution.md#one-capability-for-tools).

### A tool offers a meaningful ability

*Direction of Kenneth, 2026-12-31.* **A production tool should do something that a person would ask for, and not one low-level step of it.** Each step that the model has to connect by itself is a chance for an error, and costs a round, tokens and time. What can be calculated is calculated inside the tool.

EXP-019 had the clock and `add_days` apart, on purpose, to test two steps. That is no model for tools in use. **To be investigated in 08.9: a single deterministic tool for date and time, which also takes a time zone and an offset in days.** Whether the model uses its optional arguments rightly has to be measured.

## Decision 4: the contract for tool calls

In [`harness/inference.py`](../../src/hic_svnt_nexus/harness/inference.py). **Independent of any service.**

| Part | Meaning |
|---|---|
| `InferenceRequest.tools` | What the model may ask for, as the existing [`ToolDefinition`](../../src/hic_svnt_nexus/harness/tools/contract.py). There is no second type for it |
| `ToolCall` | One complete call: id, name and arguments. It is the event in the stream and also the part of a message |
| `Message.tool_calls` | All calls of one answer, in their order, **beside its text** |
| Role `tool` with `tool_call_id` | What the model may read of one result, and which call it answers |
| `ModelCall.tool_calls` | All calls of one invocation. The harness executes none |

### No call is lost silently

**A request is refused if a call in it has no result.** Results follow directly after their calls, one for each, in the same order. 
**This binds every later rule that does not execute a call,** such as a limit, a missing permission or one call for each round. For each call that is not executed:

| | Obligation |
|---|---|
| **To the model** | A message of the role `tool` with the id of this call. It says explicitly that the call was **not executed**, and why. It must not look like an empty or a failed result |
| **To a person** | An outcome of its own in the records, apart from a tool that ran and failed. Its form is part of B9 |

If the run itself ends, by cancellation or a failure, no next request exists, and so no message. The outcome in the records stays an obligation: also a call that had not begun is recorded, as *not executed* and *cancelled*. Whether such a rule comes at all is decided in 08.9.

### Dependent calls are not parallel calls

*Recorded at the request of Kenneth on 2026-12-31.*

| | Independent | Dependent |
|---|---|---|
| **Example** | The weather in Rome, and the weather in Paris | The date of today, and then this date plus 45 days |
| **In one answer** | Meaningful. Both have all they need | **Wrong by its nature:** the arguments of the second one are invented, because the first has not answered yet |
| **Right way** | One round | Two rounds, or one tool that does both |
| **EXP-019** | **Not tested** | All 10 cases. The final answer was right in 2 of them |

**So EXP-019 is a reason to avoid dependent calls, and no evidence against several calls in one answer.** A rule of one call for each round needs its own reason in 08.9.

### The id connects a call with its result

- It comes from the service. If the service sends none, the adapter makes one, and keeps it with the call.
- Unique within one answer. Two calls with the same id are an `invalid_response`.
- The next request has to use the same id, which the contract checks.

### Who checks what

| Case | Who | What happens |
|---|---|---|
| The call has the wrong form, such as arguments that are text | Adapter | `invalid_response`. **The whole answer fails.** Nothing of the record is passed on |
| A call, although no tools were offered | Adapter, and `ModelCall` again | The run fails, as before this record |
| The answer was cut off by the output limit | `ModelCall` | `answer_truncated`, also if a call was complete: more could have followed |
| Neither text nor call | `ModelCall` | `model_failed`, as before |
| **An unknown name, or arguments that do not fit the schema** | The loop and the tool, in 08.9 | Passed on. The model gets an answer that says so |

### Translation belongs to the adapter

Ollama wants the name of the tool with a result, and the position of a call. Neither is in the contract: the [adapter](../../src/hic_svnt_nexus/inference/llm/ollama.py) finds them. It also sends the id. The [documentation of Ollama](https://docs.ollama.com/capabilities/tool-calling) shows only the name and the order, and its [source](https://github.com/ollama/ollama/blob/main/api/types.go) has the id.

**A request without tools is sent byte for byte as before,** which a test holds.

### The provider contract imports the tool contract

`harness/inference.py` was limited to the standard library, so that a provider learns nothing about runs or conversations. It may now import `harness/tools/contract.py` too, and nothing else. That file itself imports only the standard library, and knows neither runs nor conversations. *Alternative:* a second type for definitions, which would have to be kept equal.

## Before anything is enabled

**The harness may be correct while the model is not reliable enough.** Both of these come before a model may call a tool in use:

| Condition | Checkpoint |
|---|---|
| Ownership of runtime and data, [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14) | 08.6 |
| Reliability of the model, against thresholds that were set before | 08.7 and 08.10 |

**Changed by Kenneth on 2026-12-31:** the first version in the browser chat was accepted before both. Both stay open, and are [R1 and R8 of Milestone 09](../roadmap.md#requirements-transferred-from-milestone-08). It stores no arguments and no results of tools.

**A permission that was given while it had no effect needs an explicit authorization before it is activated in production.** **Enforced since 2027-01-01:** it does not count until a person gives it again. See the [specification](../specifications/milestone-08-agentic-execution.md#permissions-given-before-they-had-an-effect).

## Not decided here

| | Question | Where |
|---|---|---|
| **B2** | Thinking for each request. **Open until the study of the reliability,** in both directions | After 08.7 |

**Decided meanwhile, in the code of the first version:** B5, B6 and B9. See the [state at the closure of Milestone 08](../specifications/milestone-08-agentic-execution.md#the-decisions-that-were-open).

## Consequences and limitations

- **Thinking is still dropped, which decides nothing about B2.** Ollama recommends to send it back together with the calls. If 08.7 shows that thinking is needed, a message gets an optional part for it.
- Records have every model call and tool call, without content. **Activity and LangSmith did not show them then. Since Milestone 09, Activity does,** and diagnostics hold only the first request of a run with tools: [Milestone 09](../roadmap.md#requirements-transferred-from-milestone-08).
- The exact place of a text between two calls is known in the stream, and not in a message.
- Text before a call is already on its way to the browser. What the page does with it belongs to 08.9.
- The contract is proven with one adapter. Services that send a call in pieces need an adapter that joins them.

## Reconsider when

- A service has results that are more than text, such as images.
- A second adapter shows that a rule here comes from Ollama.
- A round with several calls should run them at the same time.

## Related documents

- [Milestone 08](../specifications/milestone-08-agentic-execution.md#d-phase-2-agentic-execution): the specification of the loop.
- [ADR 0004](0004-inference-provider-contract.md): the provider contract, which this record extends.
- [ADR 0007](0007-lending-devices-to-experiments.md): who else may import the tool contract.
