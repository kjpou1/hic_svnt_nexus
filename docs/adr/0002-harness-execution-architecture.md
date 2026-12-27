# ADR 0002: execution architecture of the harness

Status: accepted by Kenneth Pouncey, 2026-12-27, after architectural review. Implemented in Milestone 02.

**This record is retrospective.** It covers two decisions implemented in Milestone 02 on 2026-12-26. Text marked *Documented* rests on evidence from before or during that milestone. Text marked *Retrospective* is analysis made afterwards; it did not inform the implementation. Acceptance confirms the decisions; it does not turn the retrospective analysis into prior evaluation.

The evidence is `AGENTS.md`, the [specification](../specifications/milestone-02-agent-harness.md), [ADR 0001](0001-http-streaming-for-conversations.md), and the milestone brief and design proposal, which are not in the repository. None of them compares the alternatives below. That means no record was found, not that nobody considered them.

## Decision 1: a run is an async generator

`AgentEngine.open_run()` provides an async generator of typed events. The engine creates no tasks: the run executes in the task that consumes its events.

### Context and requirements

*Documented:*

- `AGENTS.md` proposed async generators as the harness interface before the milestone began. The brief asked to evaluate them, and to define task ownership and event delivery.
- Runs must be independent, cancellable and unaware of transport. Results must arrive in order and must not be lost.
- The design proposal judged that generators fit, with three rules: the result is the last event, consumers close the generator explicitly, and a timeout never spans a `yield`. The approach was then approved.
- [Claude Code From Source](../references.md#claude-code-from-source), an unofficial account, describes a generator-based loop and was consulted.

### Alternatives and trade-offs

*Documented:* two neighbouring options were rejected. Run events do not use the runtime's `EventBus`, because it may drop events. ADR 0001 rejected polling, because runs would outlive requests and need storage and cleanup.

*Retrospective:*

| Option | Advantages | Costs |
|---|---|---|
| **Async generator** (current) | Order, backpressure and cancellation follow from one task; easy to test | One consumer at a time; the run advances only while something iterates it |
| **Callbacks** | Simple to call; several listeners are easy to add | Error, ordering and backpressure rules must be defined for each callback; streaming over HTTP still needs a bridge, usually a queue |
| **Background task with a queue** | The run can outlive its consumer; concurrent sources can be merged; several consumers are possible with one queue each or an event log | Needs task supervision, a policy for full queues, forwarding of errors and cancellation, and cleanup of abandoned runs |

### Why it is appropriate

*Retrospective:* each run has one consumer and one sequence of steps, and should stop when its request ends. A generator provides that without supervision code. A queue would add states to handle, such as a finished run whose events nobody reads, for abilities Nexus does not use yet.

**That a run cannot outlive its consumer is Nexus's policy, not a limit of async generators.** The engine creates no tasks, and the HTTP adapter consumes the run in the request's task, so the run ends with the request. A supervised background task could consume the same generator and let the run outlive the client. The generator itself only requires that something keeps iterating it.

### Consequences and limitations

*Documented:*

- Cancelling the consuming task cancels the run. Only that task may leave the context.
- A proxy that hides a disconnect leaves the run active. Explicit cancellation is a future requirement.
- A client that disconnects cannot resume the stream.

*Retrospective, from reading the code; not tested:*

- **A slow consumer delays the run and keeps its conversation busy.** Step timeouts do not cover time spent waiting at a `yield`, so nothing in the engine limits this.
- Streaming inference raises timing questions that the current limit, which wraps a single awaited result, does not answer. See below.
- Parallel tools or progress reports within a step would need internal tasks whose output is merged into the generator.

*Open for Milestone 03.* Streaming inference must consider three separate concerns. No solution has been selected:

| Concern | Question |
|---|---|
| Provider inactivity | How long may the provider send nothing, before the first fragment and between fragments? |
| Overall inference deadline | How long may a generation take in total, even if it keeps making progress? |
| Slow downstream consumer | What happens when the client reads more slowly than the provider generates, or stops reading? Does that waiting count towards the overall deadline? |

The effect of a client that stops reading must be reproduced over a real connection before a remedy is chosen.

### Reconsider when

- A run must survive a disconnect, be resumed, or be followed by several clients. Surviving a disconnect changes the ownership policy, not necessarily the generator.
- Work is started by a schedule or notification and has no consumer.
- A run must produce events from several concurrent sources.

Explicit cancellation alone does not require a change: a registry of active runs could cancel the consuming task. If a background task becomes necessary, it can sit behind the same event iterator, so that consumers change little. Its ownership and cancellation rules would still need a new decision.

## Decision 2: a custom, lightweight harness

The harness is about 420 lines and imports only itself and the standard library. A test enforces this.

### Context and requirements

*Documented:*

- `AGENTS.md` asks for deterministic execution before inference, a harness independent of hardware, transport, frontend and provider, and the possibility of extracting it as a package. New frameworks need justification and approval.
- The brief asked for Nexus's own harness and named references to learn from. It did not ask for a comparison with frameworks.
- The milestone needed one pass and at most one skill, without a model.
- The brief said that Kenneth was studying agent harness engineering and wanted to understand the engineering decisions, not simply generate an application.

*Stated at review, 2026-12-27:* learning agent harness engineering from first principles is an explicit goal of the project.

### Alternatives and trade-offs

*Retrospective:* no framework was evaluated, then or for this record. The table compares categories in general terms; the products are examples, and their current features were not checked.

| Option | Advantages | Costs |
|---|---|---|
| **Custom harness** (current) | Exact control of ownership, cancellation and completion; no dependencies | We build and maintain loops, tool calling, tracing and recovery ourselves |
| **Agent SDK**, such as Pydantic AI or the OpenAI Agents SDK | Existing model loop, tool schemas and provider support | Centred on model calls, which Milestone 02 did not have; its run and event types need adapting |
| **Workflow framework**, such as LangGraph | Existing support for multi-step state and persistence | More concepts and dependencies than a single pass needs; its state model may overlap with conversation leases |

### Why it is appropriate

*Retrospective:* the hard part of Milestone 02 was the run lifecycle: refusing a busy conversation before streaming, releasing it in every case, and committing a turn before reporting success. Nexus would have to define and test those guarantees with a framework too. The features a framework would save us from writing were out of scope.

This argument is strongest for the current single pass. It weakens as Nexus adds model loops and tools, so it does not justify building every future feature ourselves.

The educational goal is a reason of its own. Building the harness exposes the problems of ownership, cancellation and completion that a framework would partly hide. It justifies effort that convenience alone would not, but not weaker reliability.

### Consequences and limitations

- *Documented:* there is no inference, no loop and no persistent memory. A second step within a run needs a loop in the engine.
- *Retrospective:* correctness rests on our own tests, without a wider user community to find defects.
- *Retrospective:* provider differences, tool schemas, retries and context limits will become our work in later milestones.

### Reconsider when

- Nexus needs durable, resumable workflows, or approval steps that pause a run for a long time.
- Multi-agent execution or complex branching enters the approved scope.
- Maintaining generic loop, tool or provider code takes more effort than Nexus's own features, and no longer serves the educational goal.

Evaluate a candidate with a small prototype against the existing contract: conversation ownership, cancellation, completion boundary, local operation and behavior on the Raspberry Pi. A library can also be adopted narrowly, behind a `Router`, a `Skill` or a future provider interface, without replacing the engine.

## Related documents

- [Milestone 02 specification](../specifications/milestone-02-agent-harness.md): the authoritative contracts for events, cancellation and completion.
- [ADR 0001](0001-http-streaming-for-conversations.md): transport, which is decided separately from execution.
- [References](../references.md): external sources and what was taken from them.
- [Teachable Moment 01](../learning/Nexus-Teachable-Moment-01-Async-Harness.md): an explanation of the engine, with experiments. It also describes proposals for Milestone 03, which this record does not approve.
