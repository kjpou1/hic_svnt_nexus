# ADR 0004: inference provider contract

Status: accepted by Kenneth Pouncey, 2026-12-27, after independent source-code review. Implemented in Milestone 03, checkpoint 03.2A.

## Context

The harness will answer some requests with a model. Inference services differ in protocol, options, completion signals, usage accounting and errors, and some do not stream. The harness must not depend on any of that.

- The harness imports only itself and the standard library ([ADR 0002](0002-harness-execution-architecture.md)).
- A run executes in the task that consumes its events. The engine creates no tasks.
- Incomplete answers must not be committed, and provider cleanup must finish before the commit.
- Credentials and service error bodies must not reach logs, events or responses.

The [specification](../specifications/milestone-03-inference.md#63-checkpoint-032a--inference-provider-contract) has the exact rules. This record explains the choices. The contract is `src/hic_svnt_nexus/harness/inference.py`. No adapter implements it yet, and the engine does not use it.

## Decisions

### 1. One streaming method

A provider has one method, `stream()`, which returns an async generator. A service that does not stream yields its answer as one piece of text.

*Alternatives:*

- **Separate complete and streaming methods** would be two contracts to implement and test.
- **An async iterator** does not promise `aclose()`, so a consumer could not release resources deterministically.
- **A context manager** would allow a refusal before iteration, at the cost of another layer. Nothing needs it yet.

### 2. The model belongs to the provider

A provider is an adapter bound to one profile's endpoint, model and credential. A request does not name a model. Selecting a model therefore means selecting a provider, and there is no second source for that choice.

*Alternative:* a model in each request would also be safe for concurrent runs, but would duplicate the profile configuration.

### 3. Outcomes are events, failures are exceptions

`InferenceFinished` carries the completion reason, including `length` for a truncated answer. Operational failures raise `InferenceError`, which holds only a code from a fixed list. This matches how the engine already treats skills.

An outcome outside the contract, such as an unknown completion reason, is an error rather than a new reason. Its token usage is lost.

*Alternative:* a failure event would let a consumer mistake a failed stream for a finished one by ignoring an event.

### 4. Cancellation is not interpreted by providers

`CancelledError` always propagates. Only the engine can tell whether its own task was cancelled, and it already does so for skills.

### 5. Adapters check the protocol, the consumer checks the stream

An adapter validates its service's protocol and releases its resources before it reports `InferenceFinished`. The consumer still reads to the end and validates the entire neutral sequence, from the opening event to the completion reason, because a defective provider must not lead to a commit.

There is no shared validator or collector in the application. The engine's loop depends on deadlines that are not designed yet, and a wrapping generator would be one more thing to close. Tests share a small check instead.

### 6. Values are checked where a mistake is dangerous

Numbers are validated when the types are created, because annotations are not enforced at runtime. An output limit of `-1`, for example, could mean "no limit" to a service. Unknown measurements are `None`, never zero. Other type errors are left to Pyright.

*Alternative:* Pydantic validates more, but would be a dependency of the harness.

### 7. Admission belongs to the provider

A limit on concurrent generations reflects what a service can handle, so the provider enforces it, inside the generator that also releases it. Implementation belongs to checkpoint 03.2B.

## Consequences and limitations

- The generator starts on first iteration, so a refusal such as `busy` arrives after the run has started. It becomes a failed run, not an HTTP 409.
- The ordering rules are not enforced by the types. Until 03.4, only tests check them.
- Usage of failed or unsupported outcomes is lost. Resolve this before paid providers are used.
- `InferenceStarted` names the configured provider and model, which may differ from what a cloud service actually used.
- **Added on 2026-12-31:** `InferenceStarted.submitted` may hold the body of the request as sent, without address and headers. Only [inference diagnostics](0013-inference-observability-and-diagnostics.md) use it.
- Closing a stream does not prove that the service stopped computing or billing.
- Two providers that share one server would each apply their own limit unless they are given a shared one.
- Images and visible reasoning have no representation. **Tools have one since 2026-12-31:** [ADR 0016](0016-tool-calls-and-bounded-agentic-execution.md#decision-4-the-contract-for-tool-calls). The contract may import the tool contract for it, and nothing else of the harness.

## Reconsider when

- A run needs tool calls or several model steps.
- A paid provider makes the usage of failed invocations matter.
- A second consumer needs the same stream checks as the engine.
- Refusing a request before its run starts becomes important.

## Related documents

- [Milestone 03 specification](../specifications/milestone-03-inference.md): the authoritative contract.
- [ADR 0003](0003-inference-configuration-and-secret-management.md): profiles, credentials and safe errors.
- [Teachable Moment 04](../learning/Nexus-Teachable-Moment-04-Inference-Provider-Contract.md): the design discussion, and the experiments made during its review.
