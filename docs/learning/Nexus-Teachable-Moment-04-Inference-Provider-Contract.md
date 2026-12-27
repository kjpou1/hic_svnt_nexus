# Nexus Teachable Moment 04 — Designing the inference provider contract

**Date:** 2026-12-27  
**Milestone:** 03 — Inference & General Conversation  
**Checkpoint:** 03.2A — Provider abstraction  
**Status:** Learning record. Checkpoint 03.2A was accepted on 2026-12-27; the [specification](../specifications/milestone-03-inference.md#closure-record-for-032a) has its closure record. Sections 1 to 17 record the architectural discussion before implementation and are kept as written, so they describe decisions as open that have since been made. [Section 18](#18-reconciliation-with-the-implementation) lists what changed, section 19 records experiments with the implemented contract, and section 20 a lesson from the review.

## 1. Why this learning moment matters

The previous three learning notes established how Nexus works and what model services actually do.

- [Teachable Moment 01](Nexus-Teachable-Moment-01-Async-Harness.md): request ownership, async execution, generators and the completion boundary.
- [Teachable Moment 02](Nexus-Teachable-Moment-02-Raw-Inference.md): system prompts, conversation context, raw requests, latency and cooperative concurrency.
- [Teachable Moment 03](Nexus-Teachable-Moment-03-Streaming-Inference.md): NDJSON, SSE, incremental text, explicit termination, truncation and errors.

Now we are designing an inference abstraction ourselves rather than inspecting a finished implementation. The objective is to understand why each type, interface and lifecycle rule exists.

At the beginning of this discussion, the published `feature/inference` specification identified 03.1A, 03.1B and 03.1C as accepted and 03.2A as planned. Native Ollama remains the approved initial adapter. The engine is still the accepted single-pass deterministic harness, and runtime activation of inference is refused until an adapter is implemented.

The [Milestone 03 specification](../specifications/milestone-03-inference.md) and accepted ADRs are authoritative. This learning record contains examples and a design discussion, not permission to implement them. Claude will inspect the current repository and reconcile the detailed contract before implementation.

## 2. Start from the harness we already have

Our existing Router and Skill contracts were inspected on the published inference branch during the discussion. Reduced excerpts illustrate their essential responsibilities:

```python
class Router(Protocol):
    async def route(self, context: RunContext) -> SkillCall | None: ...
```

```python
class Skill(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    async def execute(
        self,
        arguments: Mapping[str, object],
        context: RunContext,
    ) -> SkillResult: ...
```

The Router chooses a skill. The Skill performs a capability. The AgentEngine owns the sequence of actions, timeout policy, run lifecycle and conversation completion.

Inference will be another capability used by the engine, not a replacement for it.

| Contract | Input | Output | Responsibility |
|---|---|---|---|
| Router | RunContext | SkillCall or None | Determine whether a skill should execute |
| Skill | Arguments and RunContext | SkillResult | Execute a specific capability |
| InferenceProvider | InferenceRequest | Async stream of InferenceEvent | Execute a model invocation |
| ConversationStore | Conversation identity and turns | Conversation lease and history | Maintain conversation state and ownership |

### Structural typing and dependency inversion

A Python Protocol describes a required structure. An object need not explicitly inherit from that Protocol to satisfy it. Static type checkers such as Pyright can check its compatibility.

For a developer familiar with .NET, this resembles an interface but does not require the same explicit declaration of implementation.

NexusRuntime is our composition root: it constructs and connects concrete dependencies. The engine uses abstractions instead of constructing clients itself.

```text
                         NexusRuntime
                        constructs and
                       wires dependencies
                               │
                               ▼
                           AgentEngine
                    ┌──────────┼───────────┐
                    ▼          ▼           ▼
                  Router   SkillLookup   ConversationStore
                               │
                    Future optional inference dependency
                               │
                               ▼
                       InferenceProvider
                       (harness contract)
                               ▲
                               │ implements
                        Ollama adapter
                         (inference/)
                               │
                               ▼
                        Inference service
```

The core contract belongs inside the harness, which must continue importing only the standard library and itself. A concrete adapter belongs outside it. A possible name for the contract module is `harness/inference.py`; Claude should confirm the exact location against the existing layout.

The configured runtime-owned provider will eventually be injected into AgentEngine. This is a future 03.4 integration step, not a change to make in 03.2A.

## 3. One streaming interface, two ways to obtain a response

Kenneth proposed that we support both streaming and complete responses. The important refinement was to expose only one execution contract to the harness.

First, distinguish blocking from non-streaming:

| Concept | Meaning |
|---|---|
| Synchronous, blocking call | The executing thread waits for the response |
| Asynchronous, non-streaming call | The coroutine awaits a complete response; other runnable tasks can progress |
| Asynchronous, streaming call | The coroutine consumes incremental responses as they arrive |

A non-streaming inference service does not require a blocking HTTP request.

Our approved single-stream requirement is already recorded in section 7 of the milestone specification.

```text
 Native streaming service           Non-streaming service
 "Il"                               "Il cielo appare blu."
 " cielo"                                  │
 " appare"                                 │
 " blu."                                   │
      │                                    │
      ▼                                    ▼
 Adapter: multiple text deltas     Adapter: one text delta
      │                                    │
      └────────────────┬───────────────────┘
                       ▼
              One asynchronous stream
            start → text → terminal outcome
                       │
                       ▼
                   AgentEngine
```

We do not artificially split a completed response into simulated tokens. A complete answer is simply one text fragment.

If a future caller needs the full answer rather than progressive display, it can collect and validate that same stream. A collector is not a second provider execution contract. It must not regard arbitrary EOF or a truncated answer as a successful response.

Examples of future complete-response consumers include intent classification, structured extraction, summarization and evaluations. Browser conversation and future voice output benefit from incremental delivery.

### The proposed Python signature

```python
from collections.abc import AsyncGenerator
from typing import Protocol


class InferenceProvider(Protocol):
    def stream(
        self,
        request: InferenceRequest,
    ) -> AsyncGenerator[InferenceEvent, None]: ...
```

This is a conceptual excerpt using types defined later in this note.

Why `def` in the Protocol when its implementation is asynchronous? Calling an async generator function returns an asynchronous generator object immediately. Iterating it performs asynchronous work. A declaration using `async def` with an ellipsis and no yield would instead describe a coroutine returning the annotated value.

We want:

```python
async for event in provider.stream(request):
    ...
```

not an extra await to obtain the generator.

Why `AsyncGenerator` rather than simply `AsyncIterator`? The generator contract explicitly provides `aclose()` so our consumers can deterministically close the stream. An arbitrary asynchronous iterator does not necessarily expose that operation.

### Alternatives considered

| Option | Benefit | Cost |
|---|---|---|
| Awaitable complete result | Very simple | Loses progressive delivery |
| Separate complete and streaming methods | Explicit access to each service mode | Two execution contracts to maintain and test |
| One async generator | One consumption path; normalizes both modes | Explicit closure and stream validation required |
| Context-managed stream | Explicit entry and exit, similar to open_run | Another context-manager layer; useful if separate admission or setup needs it |

The architectural discussion favored an asynchronous generator with explicit closure using `contextlib.aclosing`. The current engine already uses this mechanism for its internal execution generator. We do not yet need a separate context manager at the provider boundary.

This is a design direction, not a prohibition on context managers inside adapters. An HTTP adapter should still use the HTTP client's own resource context manager.

## 4. Teaching experiment — lazy execution and explicit closure

This standalone experiment requires only the Python standard library. It is not application code.

```python
import asyncio
from contextlib import aclosing


async def inference_stream():
    print("Provider: starting inference")
    try:
        for fragment in ("Hello", ", ", "Kenneth", "!"):
            await asyncio.sleep(0.05)
            yield fragment
    finally:
        print("Provider: releasing resources")


async def main():
    print("Creating generator")
    stream = inference_stream()
    print("Generator created")
    async with aclosing(stream) as events:
        async for fragment in events:
            print(f"Consumer: {fragment}")


asyncio.run(main())
```

Expected ordering:

```text
Creating generator
Generator created
Provider: starting inference
Consumer: Hello
Consumer: ,
Consumer: Kenneth
Consumer: !
Provider: releasing resources
```

Change the consumer to:

```python
async with aclosing(stream) as events:
    async for fragment in events:
        print(f"Consumer: {fragment}")
        break
```

Expected ordering:

```text
Creating generator
Generator created
Provider: starting inference
Consumer: Hello
Provider: releasing resources
```

Creating the generator did not execute its body. The second version deliberately stops consumption early, and the context manager ensures that the generator is closed.

A subtle consequence: if the consumer never starts iterating, the generator body and its finally block do not execute. Therefore, resources that depend on the generator's own cleanup should not be acquired eagerly outside that body without an appropriate owner.

The short sleep here exists only to illustrate suspension. It is not a reliable synchronization mechanism for cancellation tests; we return to that distinction in section 13.

## 5. Separate model selection from model execution

Kenneth approved binding the model identifier to the configured provider instance rather than putting it in each InferenceRequest.

That decision follows our existing provider-profile configuration from 03.1A.

```python
# Conceptual future runtime setup.
general_provider = OllamaProvider(
    base_url=ollama_url,
    model="qwen3.5:4b",
)
language_provider = OllamaProvider(
    base_url=ollama_url,
    model="qwen3:latest",
)
```

These model assignments illustrate the design only. They are not a recommendation that those particular models are best for general or multilingual conversation.

The runtime configures a provider instance once with its endpoint, model and any required credentials. Its execution configuration must not be changed underneath active invocations.

A dangerous alternative would be:

```python
provider.model = requested_model
response = await provider.generate(request)
```

If multiple requests share that mutable object, they can interleave at suspension points and use an unintended configuration. This can happen even on a single asyncio event-loop thread.

A model field passed immutably with each request would not inherently have this race. We chose the bound-instance approach because it avoids a second source of model selection, matches the accepted profile configuration and simplifies this milestone.

### Future model routing

Kenneth raised two relevant examples:

- Different Donkey voice terminals may favor different inference profiles.
- A conversation may select a language-oriented model or another specialist model for subsequent turns.

This does not require a separate AgentEngine per device, or mutation of a shared provider's model field.

```text
Request → deterministic skill router
               │
               ├── match → skill → answer (no inference)
               │
               └── no match
                       │
                       ▼
                 Future selection policy
                    /       |       \
              general    language    reasoning
              provider   provider    provider
```

A future policy may choose a provider based on device, user, conversation or task. It may preserve a conversation preference for consistency. Switching languages alone does not necessarily require switching models: evaluate language performance before creating specializations.

Model residency may also affect this policy. Our local experiments demonstrated large cold-versus-warm differences; they did not measure the performance of a particular multi-model routing strategy.

**Scope:** Milestone 03 uses one explicitly selected profile. Model routing, multiple active model profiles, profile changes during conversations and automatic fallback are deferred.

## 6. Provider discovery is not inference execution

Kenneth also asked whether the backend could enumerate providers and descriptions for frontend settings.

This is important product direction, but not a reason to require an active model client to obtain descriptive metadata.

| Concept | Example |
|---|---|
| Provider identity | Ollama, OpenRouter |
| Adapter type | ollama_native, openai_compatible |
| Configured profile | ollama_macbook, ollama_server |
| Model identifier | qwen3.5:4b |

A future management plane can enumerate static provider information without contacting services or resolving credentials. It can separately enumerate configured profiles, perform explicit connection tests and discover available models.

The execution plane consumes model requests and provides inference events.

Nexus does not need to activate an OpenRouter client in order to display an OpenRouter configuration option. A service's model listing is a different operation and may require a network request.

The architectural discussion favored separating discoverable metadata from active execution instances.

Do not implement a provider registry, model catalog, settings API, dynamic profile editor or frontend configuration workflow during 03.2A. These remain deferred under the accepted milestone specification and ADR 0003.

## 7. Designing InferenceRequest

The existing AgentEngine creates a RunContext containing run, conversation, client and user identities, current text and conversation history. The model service does not need that whole application state.

```text
RunContext (application state)
             │
             ▼
Future context construction (03.3)
 Select history and instructions
 Preserve whole turns, apply budgets
             │
             ▼
InferenceRequest (neutral model input)
             │
             ▼
Adapter (maps to service-specific request)
```

Context engineering is the explicit construction of this model input. The donkey-01 experiment illustrated the difference: the model could answer once the relevant prior turn was supplied. It did not need access to the conversation store or device manager.

### Provisional request types

```python
from dataclasses import dataclass
from typing import Literal


MessageRole = Literal["system", "user", "assistant"]


@dataclass(frozen=True, slots=True)
class Message:
    role: MessageRole
    content: str


@dataclass(frozen=True, slots=True)
class GenerationOptions:
    max_output_tokens: int
    temperature: float | None = None
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class InferenceRequest:
    messages: tuple[Message, ...]
    options: GenerationOptions
```

These are the initial candidate types discussed, not a complete validated implementation.

We use immutable dataclasses and a tuple of messages so the prepared request can be passed as stable data. The provider knows its model through its configuration. The request has no credentials, endpoint, transport object, run lease or model selection field.

We limit the roles to text conversation for now; tool calls, tool results, multimodal content and hidden reasoning are outside the current execution contract.

### Generation options are neutral intentions

| Concept | Native Ollama in our experiments | Compatible Ollama in our experiments |
|---|---|---|
| Temperature | options.temperature | temperature |
| Seed | options.seed | seed |
| Output limit | options.num_predict | max_tokens |
| Thinking control | think | reasoning_effort |
| Context limit | options.num_ctx | Not supplied |

The contract specifies bounded generation and allows optional temperature and seed. The adapter maps those fields. It must not silently pretend to honor an option it does not support.

The exact validation rules are still for the detailed design: positive finite output budgets, accepted temperature range and finite values, seed constraints, whether and where empty messages are permitted, and how unsupported options are reported. Do not assume identical parameter limits across services. Python type annotations and frozen dataclasses do not perform runtime validation by themselves.

Thinking controls, native context settings, system prompt content and actual context/output budgets require further design. Context construction belongs in 03.3.

## 8. Designing InferenceEvent

Inference is one invocation within the more general run lifecycle.

| Application lifecycle | Skill lifecycle | Proposed inference lifecycle |
|---|---|---|
| RunStarted | SkillStarted | InferenceStarted |
| Activity | Skill execution | TextDelta (zero or more) |
| RunCompleted / RunFailed | SkillFinished on success | InferenceFinished on validated protocol termination |

The inference adapter does not own the conversation or declare RunCompleted.

We discussed five candidate inference events: started, text, usage, completed and failed. Kenneth wanted an explicit start event to support future observability and invocation boundaries. We agreed on three normal-path event types, with usage alongside the terminal outcome and operational errors represented by exceptions.

### Start event

```python
@dataclass(frozen=True, slots=True)
class InferenceStarted:
    provider: str
    model: str
```

The intended meaning is that an invocation is beginning locally, after applicable local admission checks and before requesting model generation. It is not confirmation from the remote service.

It does **not** mean that:

- the model is loaded;
- the server accepted the request;
- authentication succeeded;
- the model has begun producing text.

An immediate refusal during admission may occur before the start event. Exact timing boundaries for setup and admission need to be recorded in the detailed design. A start event introduces an invocation scope, not a promise that a terminal inference event will arrive despite failure or cancellation.

The identifiers are configured provider/model identity, not proof of the actual upstream provider or model that served a cloud request. Where a future adapter can verify actual service identity, that requires separate semantics rather than mislabeling the configured identity as observed.

### Text delta

```python
@dataclass(frozen=True, slots=True)
class TextDelta:
    text: str
```

A text delta is an exact fragment of the visible assistant text. Preserve leading spaces, punctuation and Unicode. It may contain a subword, a word, several words or a whole answer.

Do not infer token usage from fragment counts.

The provider stream belongs to one invocation. Run and conversation identity need not be duplicated in every text fragment. The future engine can attach its application lifecycle context when translating inference activity into run events.

### Finished event

We chose the name InferenceFinished instead of InferenceCompleted to avoid implying that every generation termination is a successful completed conversational answer.

```python
CompletionReason = Literal["stop", "length"]
```

```python
@dataclass(frozen=True, slots=True)
class InferenceFinished:
    reason: CompletionReason
    usage: TokenUsage | None = None
    timings: InferenceTimings | None = None
```

The usage and timing types are defined in the next section.

| Reason | Meaning | Eligible for a completed conversation turn? |
|---|---|---|
| stop | Normal generation termination | Potentially, after validation and cleanup |
| length | Output limit termination | No, under the accepted specification |

A normal protocol end is not a successful harness run. A provider returning a length-limited response has reached a valid terminal outcome, but its incomplete answer must not be committed.

An unknown or unsupported provider outcome must never be silently mapped to stop. How to distinguish an invalid protocol response from a valid but unsupported outcome is part of the detailed contract.

## 9. Normalized usage and performance metadata

Our guiding principle is to define the information Nexus wants, then map provider-specific representations into our semantics. We do not adopt Ollama JSON or OpenAI Chat Completions JSON as the internal contract.

### Candidate data types

```python
@dataclass(frozen=True, slots=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class InferenceTimings:
    total_duration: float | None = None
    load_duration: float | None = None
    prompt_duration: float | None = None
    generation_duration: float | None = None
```

We agreed to preserve optional token usage and service-reported timings. Adding cached input counts was discussed because our real Ollama experiments supplied them. Exact field validation and normalization rules require design review, not just type annotations.

| Field | Intended Nexus semantics |
|---|---|
| input_tokens | Total reported input tokens, including cached input where applicable |
| output_tokens | Total reported output tokens, not necessarily visible text tokens |
| cached_input_tokens | Input tokens retrieved from a prompt cache, a subset of total input tokens where supported |
| total_duration | Service-reported invocation duration in seconds |
| load_duration | Service-reported model loading duration in seconds |
| prompt_duration | Service-reported prompt processing duration in seconds |
| generation_duration | Service-reported generation duration in seconds |
| None | Not available or not reported |

Zero is a reported zero, not a replacement for missing information. Negative counts, non-finite durations and other invalid values should not become misleading observability data. The detailed design should specify handling of invalid or partial metadata without letting it disguise an otherwise invalid protocol exchange.

Normalized units do not guarantee identical measurement boundaries across services. Tokenizers and billing categories also differ. A total token count is useful, but not a universal measure of equivalent model work.

### Provider comparison

The native Ollama observations come from Teachable Moments 02 and 03. The cloud-service information below comes from documentation consulted in this discussion, not live API experiments.

| Service | Usage information | Timing and cost information | Important adapter behavior |
|---|---|---|---|
| Ollama native | Prompt, output and observed cached prompt counts | Native duration fields include loading, prompt evaluation and generation | Convert nanoseconds to seconds; preserve absence as unknown |
| OpenRouter | Native token counts and available cache/reasoning details | Reported cost; optional generation-statistics lookup | Do not make a follow-up request just to obtain routine metrics |
| OpenAI Chat Completions | Prompt and completion usage; optional final usage chunk during streaming | No equivalent detailed Ollama timing breakdown required by our contract | Consume the usage chunk before the end marker; usage may be missing on interruption |
| Anthropic Messages | Input/output usage and cache categories | No equivalent detailed Ollama timing breakdown required by our contract | Track cumulative usage and normalize total input-token accounting |

For example, Anthropic documents separate uncached input, cache creation and cache-read counts. If a response reports 50 uncached tokens, zero cache-creation tokens and 1,000 cache-read tokens, the neutral total is 1,050 input tokens, with 1,000 read from cache. These numbers illustrate the documented semantics; they are not a recorded inference result.

This is an anti-corruption layer in the architectural sense: the adapter translates an external model into the application's own domain concepts, keeping external schema details out of the core.

Usage can arrive in different protocol records. The Ollama native response contains it in the final record. The compatible endpoint observed in 03.1C sent a separate usage event after the finish reason. An adapter must consume and validate its required protocol sequence before publishing our neutral terminal event.

The discussion favored attaching usage and timings to InferenceFinished instead of introducing a usage event for this milestone.

If a stream fails after usage is reported but before valid termination, the invocation may still have consumed resources. Failed invocations and unavailable or partial accounting must be represented honestly by later observability work. We have not designed a separate failure-usage event or reconciliation API.

Detailed monetary cost accounting is deferred until a paid provider is justified. In particular, actual reported cost and estimates derived from token prices must remain distinguishable.

## 10. Observability: value without unnecessary overhead

Kenneth emphasized that performance measurement should have a high return on investment and must not bog down the Raspberry Pi orchestration host.

We already use a monotonic clock in AgentEngine to measure run duration and skill execution duration. Inference adds finer-grained measurements.

There are two distinct sources of performance information:

| Source | Examples |
|---|---|
| Locally measured by Nexus | Admission wait/refusal, elapsed invocation time, time to first nonempty visible text, cleanup and run outcome |
| Reported by inference service | Model loading, prompt processing, generation duration and available token counts |

A monotonic clock measures intervals independently of ordinary wall-clock corrections. A wall-clock timestamp serves a different purpose: recording when an event occurred.

In our native Qwen3.5 streaming experiment (Teachable Moment 03), the service reported:

| Service metric | Observed value |
|---|---:|
| Total duration | 1436.715 ms |
| Model loading | 725.007 ms |
| Prompt evaluation | 93.345 ms |
| Generation | 604.823 ms |
| Input tokens | 37 |
| Output tokens | 50 |
| Generation rate (derived) | 82.67 tokens/s |

This is one measurement, not a typical latency or a general benchmark. It shows why identifying cold model loading matters. The separately recorded Python first-text time of 0.851 s has uncertain original timer boundaries, as the accepted 03.1C review documented.

### Prefer low-cost collection

- Measure time to first nonempty visible text once.
- Collect a small summary per invocation, not a log entry or database write per fragment.
- Parse the metadata the service already returns; do not make extra network requests solely for routine metrics.
- Do not log prompts or raw provider errors by default.
- Keep service-reported generation timings separate from locally observed elapsed time.
- Do not add a tracing platform or database merely to implement these types.

A downstream consumer may delay advancement of the async generator. Therefore client-observed duration, provider-side generation time and consumer delay need distinct interpretations. The already documented slow-consumer concern remains unverified over a real connection and must be reproduced before selecting a solution.

The overhead of these small dataclasses and extracting existing terminal fields is expected to be minor compared with inference, but no benchmark was conducted for this proposed implementation.

An instrumented provider wrapper (the decorator design pattern) is one possible future design: it implements the same protocol, forwards the inner provider's events and gathers local metrics. It is not yet a requirement. Compare it with simpler instrumentation when starting 03.2C.

The relationship to future routing is important:

- Observability describes what happened.
- Evaluation measures how well it worked.
- Routing uses suitable evidence to select an execution strategy.

Do not conflate these activities.

## 11. Operational errors and completion outcomes

We agreed to preserve enough failure specificity for useful telemetry and eventual routing decisions, without implementing automatic retries, recovery or fallback.

```python
InferenceErrorCode = Literal[
    "unavailable",
    "authentication_failed",
    "rate_limited",
    "busy",
    "timeout",
    "invalid_request",
    "model_not_found",
    "invalid_response",
    "unsupported_response",
    "provider_error",
]


class InferenceError(Exception):
    def __init__(self, code: InferenceErrorCode) -> None:
        super().__init__(code)
        self.code = code
```

| Category | Intended meaning |
|---|---|
| unavailable | Inference service cannot be reached or is unavailable |
| authentication_failed | Credentials or authentication rejected |
| rate_limited | Service request limit reached |
| busy | Local generation admission limit reached |
| timeout | Applicable operation deadline expired |
| invalid_request | Request or parameter rejected |
| model_not_found | Requested configured model is not available |
| invalid_response | Invalid framing, malformed response or missing required protocol evidence |
| unsupported_response | Valid provider behavior not supported by this application contract |
| provider_error | Other controlled service failure |

These categories are proposed as our initial vocabulary; adapter-specific mapping requires evidence. An HTTP status alone does not always determine the right category: not every 404 implies a missing model.

A native Ollama missing-model response may map to model_not_found. A rejected cloud API key may map to authentication_failed. An explicit provider saturation response or rate limit must be distinguished from local admission refusal where supported.

Failure classification is not recovery. A category may someday inform model selection, diagnostics or backoff, but Milestone 03 does not automatically retry, switch profiles or spend cloud credits.

### Why use exceptions?

Operational failures interrupt the stream. They do not form successful normal-path completion events.

AgentEngine already translates internal errors into RunFailed events. We preserve that pattern: the provider raises a neutral InferenceError, and the engine owns application-level failure reporting.

The exception message above contains only a known code. This is not sufficient by itself to guarantee safe diagnostics. Raw provider response bodies, headers, rejected values and attached exception causes may contain secrets. Adapter and integration tests must exercise supported logging and error paths with synthetic secrets, consistent with ADR 0003.

Do not automatically log vendor exception tracebacks or attach unsafe causes to a neutral error. The engine's existing cause logging deserves particular attention during integration. Unexpected programming errors must not be silently treated as known provider failures.

Local task cancellation is not a provider error and must propagate. The existing engine distinguishes cancellation of the consuming task from cancellation originating inside a step. Exact treatment of internal cancellation across the new adapter boundary must be specified and tested.

## 12. Stream guarantees and resource ownership

The proposed normal event union is:

```python
type InferenceEvent = InferenceStarted | TextDelta | InferenceFinished
```

The annotations alone cannot enforce the order of events.

### Proposed behavioral contract for detailed review

On a normally terminated, admitted invocation:

```text
InferenceStarted
zero or more TextDelta events
InferenceFinished (valid normalized reason)
end of stream
```

- The start event is first and occurs once.
- The terminal event is explicit and occurs once, last.
- An empty or missing stream is not proof of success.
- A normal termination without visible text must be handled explicitly; it must not automatically become a successful empty conversational answer.
- An invalid, duplicate, contradictory or unsupported terminal sequence is not a successful result.
- Operational errors may terminate the stream via InferenceError, including before start when admission is refused.
- A cancelled consuming task propagates cancellation and may not receive a terminal event.
- Only a fully validated, appropriate normal outcome can be considered for conversation commit.
- Length-limited or otherwise incomplete output remains provisional.

The exact producer guarantees and consumer-side defensive validation must be explicitly assigned. The adapter validates its service's wire format and produces a well-formed neutral stream. The engine consumes and accepts a result according to Nexus policy. Neither should commit text merely because it has been displayed.

A valid terminal event must not hide an error later in a malformed stream. The future consumer must validate the terminal position and finish cleanup before the commit boundary; merely encountering a terminal event and immediately breaking is not sufficient to establish that guarantee for an untrusted or defective stream.

### Responsibilities

| Owner | Resource or guarantee |
|---|---|
| Runtime | Shared configured provider and long-lived HTTP client lifecycle |
| Adapter invocation | Individual service stream, request resources and any local admission ownership |
| Engine consuming task | Inference generator closure, run lifecycle, cancellation and acceptance |
| Conversation lease | Exclusive conversation ownership and committed turns |

A conceptual adapter shape:

```python
async def stream(self, request):
    # Local admission and request validation belong at the appropriate boundary.
    yield InferenceStarted(self.provider, self.model)

    async with self._client.stream("POST", self._endpoint, json=payload) as response:
        # Check status and decode/validate all required protocol records.
        ...
        # Publish provisional TextDelta events while consuming the stream.

    # Invocation response resources have been released.
    yield finished_event
```

This is pseudocode, not a complete implementation. Admission, request validation, terminal validation, sanitized errors and client policy are intentionally omitted.

The caller then closes the generator explicitly. Closing the individual response must not close a runtime-owned shared client needed by other invocations.

Closing a local stream does not prove that the remote service stopped computing or billing. That is a separate behavior requiring validation.

### Deadlines and concurrency

The current _limit helper wraps an awaitable. It cannot safely be applied across arbitrary outward yields from a generator. The accepted 03.1C review reproduced a timeout context cancelling consumer code while the generator was suspended.

Provider inactivity, an overall deadline and slow consumer behavior are distinct problems. Do not conflate them into one timeout without defining its boundary.

The accepted specification starts with at most one concurrent inference generation and controlled busy behavior rather than an unbounded queue. Admission ownership and how it relates to invocation cleanup must be specified with the adapter/integration design. Other deterministic runs and device tasks must remain independent.

Adapter stream cleanup belongs to 03.2B. Run ownership, integration deadlines, conversation commits and lifecycle translation belong to 03.4. No new background task or queue is required by the 03.2A contract itself.

## 13. Deterministic fake providers

Kenneth approved a fake provider as the first implementation exercise. It demonstrates that the contract is useful without any real inference service.

A scripted fake can simply yield a tuple of events:

```python
class FakeProvider:
    def __init__(self, events: tuple[InferenceEvent, ...]) -> None:
        self._events = events

    async def stream(
        self,
        request: InferenceRequest,
    ) -> AsyncGenerator[InferenceEvent, None]:
        for event in self._events:
            yield event
```

The fake can model success or deliberately violate the proposed contract to test a consumer's robustness. A deliberately broken fixture is not a conforming provider.

A fixed fake might return the same answer every time. A configurable fake allows separate fixtures for normal completion, truncation and malformed streams. Keep fixtures in tests unless a genuine production use is approved; no fake adapter should be selectable by real runtime configuration simply because it exists for tests.

### Example invocation

```python
from contextlib import aclosing

provider = FakeProvider(
    events=(
        InferenceStarted("fake", "test-model"),
        TextDelta("The sky"),
        TextDelta(" is blue."),
        InferenceFinished(
            reason="stop",
            usage=TokenUsage(input_tokens=20, output_tokens=5),
        ),
    )
)

# Within an async function, with a prepared InferenceRequest:
async with aclosing(provider.stream(request)) as events:
    async for event in events:
        print(event)
```

This example illustrates the interface only. Printing events is not validating a complete result.

### Test fixtures and responsibilities

| Fixture | Learning purpose | Checkpoint |
|---|---|---|
| Valid scripted stream and exact text reconstruction | Establish the neutral contract and fake | 03.2A |
| Neutral usage, identity, completion and error examples | Verify agreed data semantics and typing | 03.2A |
| Fake signals entry and waits for cancellation | Demonstrate deterministic suspension and release | 03.2A fixture; actual engine behavior later |
| Native NDJSON split across byte chunks | Verify actual adapter framing | 03.2B |
| U+0085, U+2028 and U+2029 inside JSON text | Preserve the accepted newline-framing regression requirement | 03.2B |
| Missing native terminal, malformed response, in-band error | Verify adapter errors and cleanup | 03.2B |
| Truncation or missing neutral terminal | Verify no incomplete conversation commit | 03.4 |
| Deterministic time requests invoke fake zero times | Preserve deterministic-first routing | 03.4 |
| General requests invoke fake once | Verify optional fallback integration | 03.4 |
| Cancelled or disconnected consumer | Verify resource, task and lease ownership | 03.4/03.5 as appropriate |

A fake inference provider and a simulated HTTP service are different test doubles. The former tests a harness consumer independently of HTTP. The latter tests the actual adapter's wire behavior. Neither substitutes for the other.

The precise contract tests in 03.2A do not establish that the real adapter or AgentEngine has been integrated. Those behaviors can only be claimed after their own checkpoints.

### Deterministic cancellation example

We should not rely on arbitrary sleep durations to decide when to cancel an operation in a unit test. The event loop or machine can be slower than expected.

Instead, a test fixture can expose an asyncio.Event that is set when it reaches the intended suspension point.

```python
# A separate miniature exercise, not the full fake provider.
import asyncio
from contextlib import aclosing


async def blocked_stream(entered: asyncio.Event, closed: asyncio.Event):
    try:
        yield "first fragment"
        entered.set()
        await asyncio.Event().wait()  # Wait until cancelled.
    finally:
        closed.set()


async def consume(entered: asyncio.Event, closed: asyncio.Event):
    async with aclosing(blocked_stream(entered, closed)) as stream:
        async for _ in stream:
            pass


async def main():
    entered = asyncio.Event()
    closed = asyncio.Event()
    task = asyncio.create_task(consume(entered, closed))
    await entered.wait()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    assert closed.is_set()
    print("Cancelled consumer; generator cleanup confirmed")


asyncio.run(main())
```

The test creates a task so it can observe and cancel the consuming task. That is a test arrangement, not a decision for AgentEngine to spawn tasks. An actual regression test should use a bounded test deadline to avoid hanging if a fixture fails to signal.

## 14. Decision ledger and next review

This table distinguishes agreed discussion directions from implementation details that require formal review against the current specification.

| Topic | Discussion decision |
|---|---|
| Harness independent of vendor and transport | Existing accepted requirement |
| Native Ollama initial adapter | Existing accepted requirement |
| One asynchronous streaming contract | Existing approved requirement, section 7 |
| Python Protocol / AsyncGenerator with explicit closure | Favored during design; formal signature review needed |
| Model bound to configured provider instance | Agreed by Kenneth |
| Stable provider configuration during runs | Agreed |
| Model routing and device/conversation preferences | Future direction; deferred |
| Static provider discovery separate from activation | Future direction; dynamic settings deferred |
| Neutral messages and generation options | Provisional type design |
| Started / TextDelta / Finished events | Agreed direction |
| Optional normalized token usage and service timings | Agreed |
| Specific failure categories; no automatic recovery | Agreed |
| Operational errors as neutral exceptions; propagate task cancellation | Proposed consistency with existing engine; detailed review needed |
| Deterministic fake provider | Agreed |
| Consumer validation, exact error mappings, validation rules | Detailed design review needed |

Open details include:

1. Exact module layout, public type and field names, complete type annotations and validation rules.
2. Safe bounds and supported generation options; unsupported capability behavior.
3. Terminal reason coverage and empty-response policy.
4. Start-event timing and pre-start refusal, admission ownership, and configured versus verified identity.
5. Validation of partial/cached token accounting and duration units, including missing or invalid values.
6. Sanitized exceptions, chaining, cancellation handling and ownership when a generator is stopped early.
7. Division between producer guarantees, reusable full-response collection if needed, and future engine validation.
8. Test fixture location and scope; no production fake activation by default.

The next step is a reconciliation/design pass by Claude, using the current repository, milestone specification and accepted ADRs. Present the exact proposed change set and behavioural contract, then await architectural authorization.

Once approved, 03.2A should change only the neutral contract, deterministic fixtures, relevant documentation and tests. No real adapter, runtime activation, engine integration, model calls, frontend changes, new dependency or automatic model selection belongs to this task.

The accepted specification requires separate authorization for 03.2A. This record does not grant it.

## 15. Knowledge check

1. Why can a non-streaming inference request still be asynchronous?
2. Why expose one streaming provider contract rather than two execution methods?
3. Why is the protocol method declared with def while an implementation uses async def and yield?
4. Why does the proposed AsyncGenerator contract use aclosing?
5. How does model binding differ from model routing?
6. Why should a provider not receive the whole RunContext?
7. Does InferenceStarted mean the remote server has accepted the request?
8. Why is TextDelta not called TokenDelta?
9. Can length termination be a well-formed inference outcome but an unsuccessful run?
10. Why is cached-token normalization more than a field-name mapping?
11. Which latency measurements are independent of provider-specific timing data?
12. Why should errors be represented separately from recovery policy?
13. What is the difference between a fake inference provider and a simulated HTTP server?
14. Why use an asyncio.Event instead of a fixed sleep to coordinate a cancellation test?

### Answer key

1. Async describes the way the caller waits, not whether the service sends text in multiple parts.
2. Both service modes can be represented as the same event sequence. A collector can reconstruct a complete result without another mandatory provider execution method.
3. Calling an async generator function immediately returns a generator object. The Protocol describes that returned object, rather than a coroutine that must be awaited to obtain it.
4. It makes closure deterministic even if the caller stops consuming early. Relying on garbage collection is not an ownership policy.
5. Binding configures a stable model for one provider instance. Routing selects an appropriate configured instance for a run or conversation. The latter is deferred.
6. The model needs prepared messages and generation options, not internal conversation ownership, client or device state.
7. No. It marks a local invocation beginning. Authentication, remote admission and loading can still fail.
8. A wire fragment can include partial words, several words or an entire answer. It is not a reliable token-count measurement.
9. Yes. A stream may terminate correctly with a length reason while its answer remains incomplete. Nexus must not commit that turn.
10. Providers may count cached input separately. Nexus must define total input and cache subsets correctly instead of copying a similarly named field.
11. Client-measured elapsed time, first-visible-text latency and explicitly measured admission/cleanup time.
12. The adapter classifies the problem. The engine or future policy decides what should happen next. Automatic recovery is not part of this milestone.
13. A fake tests neutral event handling without HTTP. A simulated HTTP service tests the actual adapter and its wire-format handling.
14. An event proves that execution reached a specific suspension point. A sleep only guesses how long that will take.

## 16. Provenance and limitations

This document records the architectural discussion between Kenneth and ChatGPT on 2026-12-27. It is not copied from another harness or a course implementation.

The Router and Skill excerpts and the checkpoint status were inspected on the published feature branch during the design conversation. Other current-engine descriptions rely on the accepted milestone documentation and prior learning records.

The original Ollama experimental results are recorded in Teachable Moments 02 and 03. This note does not add new real model measurements or establish cloud-service conformance.

Official documentation consulted during the cloud metadata discussion:

- [OpenRouter API overview](https://openrouter.ai/docs/api_reference/overview)
- [OpenRouter usage accounting](https://openrouter.ai/docs/cookbook/administration/usage-accounting)
- [OpenAI Chat Completions reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
- [Anthropic streaming Messages](https://platform.claude.com/docs/en/build-with-claude/streaming)
- [Anthropic prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)

Relevant passages were consulted; this does not imply the complete documentation was read or that all versions, models and options were tested. No paid inference calls were made. Licenses were not checked for these documentation references.

Nexus references:

- [Milestone 03 specification](../specifications/milestone-03-inference.md)
- [ADR 0001 — HTTP streaming](../adr/0001-http-streaming-for-conversations.md)
- [ADR 0002 — Harness execution architecture](../adr/0002-harness-execution-architecture.md)
- [ADR 0003 — Inference configuration and secret management](../adr/0003-inference-configuration-and-secret-management.md)
- [References](../references.md)

No Nexus code was changed. The types and excerpts in this record are teaching proposals, not a coherent production module. Standalone experiments are distinguished from pseudocode. Any local validation of the standalone examples is reported at delivery, not as application test results.

## 17. Closing lesson

The provider abstraction is not just a wrapper around a model's HTTP API. It is the boundary at which external service behavior becomes meaningful to our harness.

We have designed a single execution contract, stable model configuration, neutral prepared input, explicit invocation events, normalized optional measurements and operational failure categories.

We have also deliberately left model routing, dynamic configuration, pricing reconciliation, tracing frameworks, context compaction and multi-step execution out of scope.

The fake provider is the first opportunity to prove that these choices make sense without relying on a particular model or service.

That is how we learn harness engineering: design the boundary, state its guarantees, test those guarantees independently, and only then connect a real model.

## 18. Reconciliation with the implementation

Added on 2026-12-27, after the design review. Sections 1 to 17 remain as the record of the discussion, apart from the formatting of code blocks. Where they differ from the implemented contract, the contract applies: `src/hic_svnt_nexus/harness/inference.py`, [section 6.3 of the specification](../specifications/milestone-03-inference.md#63-checkpoint-032a--inference-provider-contract) and [ADR 0004](../adr/0004-inference-provider-contract.md).

### What changed

| Discussed here | Implemented | Reason |
|---|---|---|
| `total_duration` and similar names | `total_seconds` and similar | Ollama reports nanoseconds, so the unit belongs in the name |
| `usage` and `timings` may be `None` | Always present; their fields may be `None` | One way to say "unknown" instead of two |
| `type InferenceEvent = ...` | `InferenceEvent = ...` | Works with `isinstance`, like the existing `RunEvent` |
| Any text in `TextDelta` | Empty text is refused; whitespace is kept | The first delta is always the first text |
| Validation left open | Numbers are checked at runtime; booleans are not integers | Annotations are not enforced |
| Any string as an error code | Only known codes; others are refused without being shown | A service's text must not enter an error |
| Collector or validator left open | Only a check in the test fixtures | The engine's own check depends on deadlines, which belong to 03.4 |

### Experiments made during the review

These ran as temporary scripts with Python 3.12.1, outside the repository, and the scripts were not kept. The timeout experiments called the engine's existing `_limit()` helper with small test generators. **They explain the design; they do not validate Nexus, an adapter or the engine.**

| Question | Result |
|---|---|
| Does `raise ... from None` remove the original error? | It hides it from the traceback, but `__context__` still refers to it. Raising after the `except` block leaves nothing attached |
| What if cleanup fails while the consumer is being cancelled? | The cleanup error replaced the cancellation, and the task did not end as cancelled |
| What if a timeout is held across a `yield`? | It cancelled the consumer's code |
| Can the engine's `_limit()` time a stream? | Around each `anext()`, yes: silence became a timeout and closed the generator, and a slow consumer did not trigger it |
| What does `_limit()` do at the end of a stream? | It reported a failure, because `StopAsyncIteration` is an ordinary exception. `anext(events, None)` avoided that |
| What if a generator yields while it is being closed? | `RuntimeError: async generator ignored GeneratorExit` |
| Which provider shapes does Pyright accept? | An `async def` with `yield`. It rejected a coroutine that returns a generator, and a method typed as `AsyncIterator` |

The third result repeats one from the 03.1C review. The second and fifth are the ones to remember for 03.2B and 03.4.

### Immutable, hashable, or both?

The review first claimed that a hashable request must be immutable all the way down. That is wrong: hashing calls `__hash__`, which any mutable class can define. A frozen dataclass prevents only assignment to its own fields. A request is immutable because its messages are a tuple of frozen objects that hold only strings and numbers. The tests check the two properties separately.

Python does not check that `messages` really is a tuple; Pyright does.

### Shared provider, separate invocations

Section 5 warns against changing a shared provider's model. That does not mean that nothing may be shared. Concurrent invocations are expected to share the HTTP client and the limit on concurrent generations, which the runtime or the provider owns. What each invocation needs for itself is its progress, its response and its text.

### Still open

Where the thinking setting and the native context window belong is not decided. Both are listed as [open questions for 03.2B](../specifications/milestone-03-inference.md#open-questions-for-032b).

## 19. Exercising the implemented inference contract

**Date:** 2026-12-27.  
**Checkpoint:** 03.2A, implementation review.  
**Baseline:** The inference contract and scripted provider were published in review commit `d34aaeb7621f128114aac144ae51ccf6cc8f9dfd`. The precise working-tree revision at the time of the interactive experiments was not separately recorded.

This section records the next step in our learning process. Sections 1–17 described our proposed architecture before implementation; section 18 reconciled that discussion with the implemented contract. Here we exercise the actual Python types and test fixture from our Nexus repository.

Kenneth ran the following experiments from the inference worktree and supplied the terminal output in our architectural discussion. No real model, HTTP service, device, FastAPI route or AgentEngine was involved.

### 19.1 A first invocation through our own contract

We construct an immutable, vendor-neutral `InferenceRequest`, configure a deterministic `ScriptedProvider`, and consume its events using `aclosing` and `async for`.

Run from the root of the Nexus inference worktree. The temporary `PYTHONPATH` setting makes the repository's test fixtures importable for this teaching exercise; it does not install or activate a production provider.

```bash
PYTHONPATH=tests uv run python - <<'PY'
import asyncio
from contextlib import aclosing

from hic_svnt_nexus.harness.inference import (
    Message,
    GenerationOptions,
    InferenceRequest,
    InferenceStarted,
    TextDelta,
    InferenceFinished,
    TokenUsage,
    InferenceTimings,
)
from fixtures.inference import ScriptedProvider


async def main():
    request = InferenceRequest(
        messages=(
            Message("system", "You are Nexus."),
            Message("user", "What is your name?"),
        ),
        options=GenerationOptions(
            max_output_tokens=128,
            temperature=0,
        ),
    )
    provider = ScriptedProvider(
        InferenceStarted("fake", "test-model"),
        TextDelta("My"),
        TextDelta(" name"),
        TextDelta(" is"),
        TextDelta(" Nexus."),
        InferenceFinished(
            reason="stop",
            usage=TokenUsage(
                input_tokens=12,
                output_tokens=5,
            ),
            timings=InferenceTimings(
                total_seconds=0.1,
            ),
        ),
    )

    print("REQUEST:")
    print(request)
    print("\nINFERENCE EVENTS:")

    fragments = []
    async with aclosing(provider.stream(request)) as events:
        async for event in events:
            print(event)
            if isinstance(event, TextDelta):
                fragments.append(event.text)

    print("\nRECONSTRUCTED ANSWER:")
    print("".join(fragments))


asyncio.run(main())
PY
```

Actual supplied terminal output (beginning at the printed request):

```text
InferenceRequest(messages=(Message(role='system', content='You are Nexus.'), Message(role='user', content='What is your name?')), options=GenerationOptions(max_output_tokens=128, temperature=0, seed=None))

INFERENCE EVENTS:
InferenceStarted(provider='fake', model='test-model')
TextDelta(text='My')
TextDelta(text=' name')
TextDelta(text=' is')
TextDelta(text=' Nexus.')
InferenceFinished(reason='stop', usage=TokenUsage(input_tokens=12, output_tokens=5, cached_input_tokens=None), timings=InferenceTimings(total_seconds=0.1, load_seconds=None, prompt_seconds=None, generation_seconds=None))

RECONSTRUCTED ANSWER:
My name is Nexus.
```

This is the lifecycle we designed:

- The request has no provider endpoint, model name or credentials.
- `InferenceStarted` names the configured provider and model.
- Four exact text fragments concatenate into the scripted answer.
- An explicit terminal event carries the normalized outcome and optional metadata.
- Unknown values are represented by `None`.

The answer, counts and timing are synthetic fixture values. The reported five output tokens and four fragments demonstrate that the two concepts need not be equated in the contract; they do not measure actual tokenization or performance. The scripted answer is not evidence that a language model understood the prompt.

The first script only collects and prints the events. It does not validate the terminal position or decide whether the text is acceptable. The next exercise adds that checking logic.

### 19.2 Deliberately break the inference

Our streaming experiments in 03.1C showed why receiving text or reaching the end of a transport stream is insufficient to establish a successful inference outcome.

Using the scripted provider, we can isolate four conditions:

1. A correctly terminated but truncated answer.
2. An invalid stream missing its terminal event.
3. An operational failure halfway through generation.
4. A normally terminated successful control.

The first three intentionally yield the same partial text. The consumer must distinguish their outcomes using the neutral contract, not the content of the sentence.

The following is the complete teaching script. It uses the actual test-only sequence checker, whose implementation was still under independent review at the time of the experiment. The script's check and acceptance logic are illustrative and are **not a production stream validator**.

```bash
PYTHONPATH=tests uv run python - <<'PY'
import asyncio
from contextlib import aclosing

from hic_svnt_nexus.harness.inference import (
    Message,
    GenerationOptions,
    InferenceRequest,
    InferenceStarted,
    TextDelta,
    InferenceFinished,
    InferenceError,
)
from fixtures.inference import (
    ScriptedProvider,
    check_finished_stream,
)


request = InferenceRequest(
    messages=(
        Message("system", "You are Nexus."),
        Message("user", "What is your name?"),
    ),
    options=GenerationOptions(
        max_output_tokens=128,
        temperature=0,
    ),
)


async def run_experiment(name, provider):
    print("\n" + "=" * 60)
    print(name)
    print("=" * 60)

    fragments = []
    received = []

    try:
        async with aclosing(provider.stream(request)) as events:
            async for event in events:
                print("EVENT:", event)
                received.append(event)
                if isinstance(event, TextDelta):
                    fragments.append(event.text)

        # Test-only validation helper.
        check_finished_stream(received)

        terminal = received[-1]
        if terminal.reason != "stop":
            print("\nOUTCOME: REJECTED")
            print("REASON:", terminal.reason)
        elif not "".join(fragments).strip():
            print("\nOUTCOME: REJECTED")
            print("REASON: No acceptable answer")
        else:
            print("\nOUTCOME: SUCCESS")

    except InferenceError as error:
        print("\nOUTCOME: PROVIDER FAILURE")
        print("ERROR CODE:", error.code)

    except AssertionError as error:
        print("\nOUTCOME: INVALID STREAM")
        print("ERROR:", error)

    finally:
        print("RECEIVED TEXT:", repr("".join(fragments)))
        print("ACTIVE STREAMS:", provider.active)


async def main():
    await run_experiment(
        "EXPERIMENT 1: Truncated generation",
        ScriptedProvider(
            InferenceStarted("fake", "test-model"),
            TextDelta("My"),
            TextDelta(" name"),
            InferenceFinished(reason="length"),
        ),
    )

    await run_experiment(
        "EXPERIMENT 2: Missing terminal event",
        ScriptedProvider(
            InferenceStarted("fake", "test-model"),
            TextDelta("My"),
            TextDelta(" name"),
        ),
    )

    await run_experiment(
        "EXPERIMENT 3: Provider fails during generation",
        ScriptedProvider(
            InferenceStarted("fake", "test-model"),
            TextDelta("My"),
            TextDelta(" name"),
            InferenceError("unavailable"),
        ),
    )

    await run_experiment(
        "EXPERIMENT 4: Successful generation (control)",
        ScriptedProvider(
            InferenceStarted("fake", "test-model"),
            TextDelta("My"),
            TextDelta(" name"),
            TextDelta(" is Nexus."),
            InferenceFinished(reason="stop"),
        ),
    )


asyncio.run(main())
PY
```

### 19.3 Actual experimental output

```text
============================================================
EXPERIMENT 1: Truncated generation
============================================================
EVENT: InferenceStarted(provider='fake', model='test-model')
EVENT: TextDelta(text='My')
EVENT: TextDelta(text=' name')
EVENT: InferenceFinished(reason='length', usage=TokenUsage(input_tokens=None, output_tokens=None, cached_input_tokens=None), timings=InferenceTimings(total_seconds=None, load_seconds=None, prompt_seconds=None, generation_seconds=None))

OUTCOME: REJECTED
REASON: length
RECEIVED TEXT: 'My name'
ACTIVE STREAMS: 0

============================================================
EXPERIMENT 2: Missing terminal event
============================================================
EVENT: InferenceStarted(provider='fake', model='test-model')
EVENT: TextDelta(text='My')
EVENT: TextDelta(text=' name')

OUTCOME: INVALID STREAM
ERROR: the stream must end with InferenceFinished
RECEIVED TEXT: 'My name'
ACTIVE STREAMS: 0

============================================================
EXPERIMENT 3: Provider fails during generation
============================================================
EVENT: InferenceStarted(provider='fake', model='test-model')
EVENT: TextDelta(text='My')
EVENT: TextDelta(text=' name')

OUTCOME: PROVIDER FAILURE
ERROR CODE: unavailable
RECEIVED TEXT: 'My name'
ACTIVE STREAMS: 0

============================================================
EXPERIMENT 4: Successful generation (control)
============================================================
EVENT: InferenceStarted(provider='fake', model='test-model')
EVENT: TextDelta(text='My')
EVENT: TextDelta(text=' name')
EVENT: TextDelta(text=' is Nexus.')
EVENT: InferenceFinished(reason='stop', usage=TokenUsage(input_tokens=None, output_tokens=None, cached_input_tokens=None), timings=InferenceTimings(total_seconds=None, load_seconds=None, prompt_seconds=None, generation_seconds=None))

OUTCOME: SUCCESS
RECEIVED TEXT: 'My name is Nexus.'
ACTIVE STREAMS: 0
```

All four observed outcomes matched the demonstration's expected results.

| Experiment | Received text | Terminal evidence | Demonstration outcome | Active streams afterward |
|---|---|---|---|---:|
| Truncation | My name | InferenceFinished(length) | Rejected | 0 |
| Missing terminal | My name | EOF without InferenceFinished | Invalid stream | 0 |
| Provider failure | My name | InferenceError(unavailable) | Provider failure | 0 |
| Successful control | My name is Nexus. | InferenceFinished(stop), then EOF | Success | 0 |

### 19.4 What we actually learned

#### Identical partial text is not an identical outcome

The first three experiments produced exactly the same visible text: `My name`.

Their meaning is different:

- Length termination is a well-formed generation outcome, but the application must not accept the incomplete answer as a completed conversation turn.
- EOF before the terminal event is a malformed neutral stream.
- A neutral operational exception reports a failure that interrupted the invocation.

A consumer that merely accumulates fragments and accepts whatever text it received would not distinguish these conditions. That is why the neutral terminal and error semantics exist.

The successful control yielded another fragment, produced a normal stop outcome, and then ended. All successful application-level checks and resource cleanup will still be required before the actual engine commits a turn.

#### Resource ownership is visible

Every experiment reported `ACTIVE STREAMS: 0`.

This counter tracks the scripted provider's live generators. It demonstrates that these specific scripted invocations did not leave an active generator when consumption ended or raised an exception. It is not evidence of HTTP response closure or an admission-slot release before a real adapter's terminal event.

The `aclosing` context makes generator closure an explicit responsibility of the consumer. It also covers early termination, which the separate exercise in section 4 illustrates. In these four runs, normal exhaustion and the propagated provider exception can themselves trigger generator finalization; the observed zero counter does not isolate `aclosing` as the sole cause of cleanup.

No cancellation was injected in these four experiments. Cancellation remains a separate path tested by the scripted fixture's unit tests and the isolated teaching exercise in section 13. Real HTTP cancellation and cleanup belong to 03.2B, and conversation ownership under failure or cancellation belongs to 03.4.

#### We can replace the implementation without replacing the consumer contract

```text
Current teaching experiment:
    InferenceRequest → ScriptedProvider → InferenceEvent stream

Future real-provider exercise:
    InferenceRequest → Ollama adapter → InferenceEvent stream
```

The concrete provider changes; the caller's neutral input and event consumption pattern remain the same. This is the practical purpose of dependency inversion, rather than a requirement to use an external agent framework.

A future model adapter must still satisfy the documented protocol and error contract. A fake successfully producing an event stream does not certify that the real adapter behaves correctly.

### 19.5 How this will relate to AgentEngine

In 03.4, the engine must translate inference activity into its own application lifecycle.

```text
RunStarted
  │
  ▼
Deterministic router
  │ no match, inference enabled
  ▼
Consume and validate neutral inference events
  │
  ├─ valid normal stop + acceptable text + cleanup
  │      └─ complete turn, release lease, RunCompleted
  │
  ├─ truncation, invalid stream or operational failure
  │      └─ no incomplete turn commit, controlled run failure
  │
  └─ external cancellation
         └─ propagate cancellation, clean up, no incomplete commit
```

This diagram illustrates future integration, not the current implementation. The actual engine still uses its deterministic execution path at this review checkpoint.

The demonstration's outcome checks occur after exiting the generator context, and its success label is a teaching decision. The real engine must define and enforce complete sequence validation, answer acceptance, deadlines and the established synchronous completion boundary. Browser delivery of provisional text is a separate concern.

### 19.6 Evidence and limitations

- The recorded outputs were provided by Kenneth from the interactive terminal session. When this section was added, Claude reran both scripts against commit `d34aaeb` and against the pending review corrections, which include a stricter checker. The output matched the recorded text exactly in both cases.
- The scripts use the implemented contract and repository test fixtures, not a real inference adapter.
- The teaching script catches errors and assigns the reported outcomes; those outcomes are not existing RunEvent transitions.
- We did not exercise conversation history, leases, FastAPI, the frontend, device sessions, actual model invocation or HTTP cancellation.
- The test-only checker was under source-code review; the four cases show its behavior on these inputs, not completeness of validation for every possible malformed sequence.
- The script does not add a reusable production validator, activate the fake provider through configuration or implement a second provider interface.
- These results supplement the 03.2A unit and static-analysis validation. They do not constitute checkpoint acceptance.

### 19.7 Knowledge check

1. Why did the same partial text result in three different failure outcomes?
2. Why is a length-limited terminal event not necessarily a protocol error?
3. What did ACTIVE STREAMS: 0 demonstrate, and what did it not demonstrate?
4. Which part of the future system is responsible for committing conversation history?
5. What must change when the scripted provider is replaced by the real Ollama adapter?

**Answers:** (1) The outcome is determined by termination evidence and operational errors, not the text alone. (2) A generation may reach its defined output limit and terminate correctly while remaining incomplete. (3) The scripted generator was no longer active at the end of the exercise; this does not prove real network-resource release or engine cancellation semantics. (4) AgentEngine owns the application completion boundary and conversation commit. (5) The adapter implementation and configuration change; the neutral request and event-consumption contract remains the same.

The important result is that we have now designed, implemented and experimentally exercised an inference abstraction without running a language model. Connecting a real inference service is the next engineering step, after formal acceptance of 03.2A.

## 20. A lesson from the review: a test owns the tasks it starts

The independent review of `d34aaeb` found a defect in one of our own tests. The test started two consumers with `asyncio.create_task`, then waited for an `asyncio.Event` under a deadline. If the deadline expired or an assertion failed, the test ended, but its consumers did not.

A deadline cancels the task that is waiting. It does not know about other tasks which that task has started. Creating a task therefore creates a responsibility: something must end it on every path, not only the successful one.

The corrected test uses structured concurrency. This is its shape, not the complete test:

```python
async with asyncio.timeout(5), asyncio.TaskGroup() as consumers:
    ahead = consumers.create_task(collect(provider))
    await pause.entered.wait()
    ahead.cancel()
    await asyncio.wait([ahead])
    assert ahead.cancelled()
```

- **The group cannot be left while its tasks run.** If its body fails or is cancelled, it cancels the remaining tasks and waits for them.
- **The order matters.** The group is inside the deadline, so an expired deadline cancels the body and the group then cleans up.
- **Cancelling one consumer on purpose does not stop the others.** Any other exception in a task would.
- **`asyncio.wait` reports the consumer's cancellation without raising it.** Catching `CancelledError` instead could also hide the deadline cancelling the test itself.
- **A failure inside the group arrives as an `ExceptionGroup`**, not as the bare error.

We forced the same faults in the old and the corrected test, using temporary scripts that were not kept:

| Forced fault | Tasks left running before | After |
|---|---:|---:|
| The deadline expires while waiting for a signal | 1 | 0 |
| An assertion fails while both consumers are open | 2 | 0 |

Two permanent tests cover the pattern on a smaller example. The miniature exercise in section 13 starts its task without supervision, which is acceptable for a demonstration but not for a regression test.

This is a rule for code that starts tasks. `AgentEngine` still starts none: a run executes in the task that consumes it.
