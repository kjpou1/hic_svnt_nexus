
# Routing Architecture

## 1. Overview

Routing in Hic Svnt Nexus is responsible for determining how a request should be handled, without executing the request itself.

The architecture separates three responsibilities:

- **Composition:** which routing strategies are available and in which order they are consulted.
- **Decision:** whether a request matches an available skill, including its arguments.
- **Execution:** acting on the final routing decision.

The AgentEngine interacts with routing through a single interface:

```python
decision = await router.route(context)
```

The engine does not know which routing strategies are installed, how many are consulted, or whether a model is involved.

The current implementation uses composable, sequential routing:

1. PhraseRouter — deterministic phrase matching.
2. LLMRouter — model-assisted routing, when enabled.

LLMRouter is not the routing architecture itself. It is one implementation within the routing architecture.

### High-level architecture

```mermaid
flowchart TD
    Voice["Voice pipeline"]
    Chat["Browser chat"]
    Engine["AgentEngine"]
    Router["Router protocol"]
    Composite["CompositeRouter"]
    Phrase["PhraseRouter"]
    LLM["LLMRouter"]
    Decision["RouteDecision"]
    Execute["Execution"]

    Voice --> Engine
    Chat --> Engine
    Engine -->|"await router.route(context)"| Router
    Router --> Composite

    Composite --> Phrase
    Composite --> LLM

    Phrase -->|"RouteDecision"| Composite
    LLM -->|"RouteDecision"| Composite

    Composite --> Decision
    Decision --> Engine
    Engine --> Execute
```

Both the voice and browser pipelines use the same routing architecture.

The routing strategy does not depend on the input channel.

---

## 2. What Happens When `router.route()` Is Called?

The AgentEngine receives a request and creates a RunContext.

It then calls the Router interface.

Behind that interface is a CompositeRouter, which consults its configured routing strategies in order.

Each router is consulted at most once.

### Routing decision flow

The following diagram assumes that model-assisted routing is enabled.

```mermaid
flowchart TD
    Start["AgentEngine"]
    Call["await router.route(context)"]
    Composite["CompositeRouter"]

    Phrase["1. PhraseRouter"]
    Match{"Phrase matched?"}

    LLM["2. LLMRouter"]
    Model["ModelCall"]
    Validate["Validate model response"]

    Selected["SkillCall"]
    Outcome["Unrouted outcome"]

    Final["RouteDecision<br/>Result and routing attempts"]

    Engine["AgentEngine"]

    Skill["Execute skill"]
    Conversation["General conversation"]
    Unsupported["Fixed unsupported response"]
    Failed["routing_failed"]

    Start --> Call
    Call --> Composite
    Composite --> Phrase
    Phrase --> Match

    Match -->|"Yes"| Selected
    Match -->|"No"| LLM

    LLM --> Model
    Model --> Validate

    Validate -->|"Accepted skill"| Selected
    Validate -->|"No skill selected"| Outcome

    Selected --> Final
    Outcome --> Final

    Final --> Engine

    Engine -->|"selected"| Skill
    Engine -->|"no_match, uncertain, ambiguous"| Conversation
    Engine -->|"unsupported"| Unsupported
    Engine -->|"failed"| Failed
```

If LLMRouter is disabled, an unmatched phrase reaches the end of the routing chain and returns `no_match`.

If no inference provider is available for general conversation, the engine returns its fixed response instead.

### Important architectural boundary

Routing decides what should happen.

The AgentEngine decides what to do with that decision.

A router must never execute a skill.

---

## 3. Where the Routing Chain Is Defined

The runtime is responsible for assembling the routing chain.

Relevant source:

[core/runtime.py](../../src/hic_svnt_nexus/core/runtime.py)

The following is a simplified representation of the current composition:

```python
routes = [
    RouteStep(
        "phrases",
        PhraseRouter(PHRASES)
    )
]

if settings.routing.llm.enabled:
    routes.append(
        RouteStep(
            "llm",
            _create_llm_router(
                settings,
                provider,
                self.skills
            )
        )
    )

router = CompositeRouter(routes)
```

The runtime supplies the resulting router to the AgentEngine.

### Startup composition

```mermaid
flowchart TD
    Settings["Nexus settings"]
    Runtime["core/runtime.py"]

    Phrases["Registered phrase rules"]
    Registry["SkillRegistry"]
    Provider["Inference provider"]
    Policy["RoutingPolicy"]

    PhraseRouter["PhraseRouter"]
    Enabled{"LLMRouter enabled?"}

    LLMRouter["LLMRouter"]
    Steps["Ordered RouteSteps"]
    Composite["CompositeRouter"]
    Engine["AgentEngine"]

    Settings --> Runtime

    Runtime --> PhraseRouter
    Phrases --> PhraseRouter

    Runtime --> Enabled

    Enabled -->|"Yes"| LLMRouter
    Registry --> LLMRouter
    Provider --> LLMRouter
    Policy --> LLMRouter

    PhraseRouter -->|"First step"| Steps
    LLMRouter -->|"Second step"| Steps

    Steps --> Composite
    Composite --> Engine
```

### Responsibilities

| Component       | Responsibility                            |
| --------------- | ----------------------------------------- |
| Runtime         | Selects and constructs routing strategies |
| CompositeRouter | Controls ordering and continuation        |
| PhraseRouter    | Recognizes deterministic phrases          |
| LLMRouter       | Performs model-assisted classification    |
| SkillRegistry   | Holds registered skills                   |
| AgentEngine     | Executes the final decision               |

Only the runtime needs to know which concrete routing strategies are installed.

The engine remains independent of those implementations.

---

## 4. The Router Contract and CompositeRouter

Relevant source:

[harness/router.py](../../src/hic_svnt_nexus/harness/router.py)

### 4.1 Router protocol

Every routing strategy implements the same protocol:

```python
class Router(Protocol):

    async def route(
        self,
        context: RunContext
    ) -> RouteDecision:
        ...
```

The router receives a RunContext and returns a RouteDecision.

It must not execute a skill.

An expected failure should be represented by a routing outcome. Unexpected exceptions remain defects and are not silently converted into routing decisions.

Cancellation must propagate.

### 4.2 Routing decision

A routing decision contains either a SkillCall or a named reason why no skill was selected.

The following is a simplified representation of the contract:

```python
type Unrouted = Literal[
    "no_match",
    "unsupported",
    "uncertain",
    "ambiguous",
    "failed"
]


@dataclass(frozen=True, slots=True)
class RouteDecision:
    result: SkillCall | Unrouted
    attempts: tuple[RouteAttempt, ...] = ()
```

The implementation also supports model-call records, offered skills and validation reason codes.

A successful skill selection may contain:

```python
SkillCall(
    "datetime",
    {"query": "time"},
    "en"
)
```

An unsuccessful selection may contain:

```python
RouteDecision("no_match")
```

Or:

```python
RouteDecision("unsupported")
```

These are deliberately different outcomes.

An inability to recognize a request does not necessarily mean that the request is unsupported.

### 4.3 Composite design pattern

CompositeRouter is itself a Router.

It contains other routers that implement the same contract.

```mermaid
classDiagram
    class Router {
        <<Protocol>>
        +route(context) RouteDecision
    }

    class CompositeRouter {
        -steps
        +route(context) RouteDecision
    }

    class PhraseRouter {
        -rules
        +route(context) RouteDecision
    }

    class LLMRouter {
        -provider
        -policy
        -prompt
        +route(context) RouteDecision
    }

    class RouteStep {
        +name
        +router
        +passes_on
    }

    class AgentEngine {
        -router
    }

    Router <|.. CompositeRouter
    Router <|.. PhraseRouter
    Router <|.. LLMRouter

    CompositeRouter *-- RouteStep
    RouteStep --> Router
    AgentEngine --> Router
```

The engine does not need to distinguish between:

- A standalone router.
- A composite router.
- A deterministic router.
- A model-assisted router.
- A future routing strategy.

They all expose the same operation.

### 4.4 CompositeRouter execution algorithm

CompositeRouter:

1. Iterates through the configured RouteSteps.
2. Calls the current router.
3. Measures its execution duration.
4. Evaluates its routing decision.
5. Records the routing attempt.
6. Stops or continues according to the continuation policy.
7. Returns the final RouteDecision.

Conceptually:

```python
for step in self._steps:

    decision = await step.router.route(context)

    # Determine the continuation policy.

    # Record the attempt.

    # Return immediately if routing must stop.

# Return the final unresolved outcome.
```

A router is consulted at most once during a traversal of the chain.

There is no retry loop or parallel routing in the current implementation.

---

## 5. Routing Decision and Continuation Policy

Each router produces an outcome.

CompositeRouter interprets that outcome according to the routing policy.

### 5.1 Routing outcomes

| Outcome       | Meaning                                                              |
| ------------- | -------------------------------------------------------------------- |
| `selected`    | A skill and its arguments have been selected                         |
| `no_match`    | The router has no opinion                                            |
| `unsupported` | The router concludes that no available skill can perform the request |
| `uncertain`   | Information is missing or the decision cannot be trusted             |
| `ambiguous`   | Multiple interpretations are possible                                |
| `failed`      | A required routing operation failed                                  |

### 5.2 Continuation rules

| Outcome       | Default behaviour | Configurable? |
| ------------- | ----------------- | ------------- |
| `selected`    | Stop              | No            |
| `no_match`    | Continue          | No            |
| `unsupported` | Stop              | No            |
| `uncertain`   | Stop              | Yes           |
| `ambiguous`   | Stop              | Yes           |
| `failed`      | Stop              | Yes           |

The continuation policy belongs to the position of a router within the chain, rather than to the router implementation itself.

This allows the same router to participate in different routing chains.

### 5.3 RouteStep

```python
@dataclass(frozen=True, slots=True)
class RouteStep:

    name: str
    router: Router

    passes_on: frozenset[Inconclusive] = frozenset()
```

The `passes_on` property explicitly identifies inconclusive outcomes that allow the next router to be consulted.

The permitted values are:

- `uncertain`
- `ambiguous`
- `failed`

The default is an empty set.

Consequently, inconclusive outcomes stop the chain unless continuation has been explicitly permitted.

### 5.4 Complete continuation flow

```mermaid
flowchart TD
    Start["Start routing"]
    Next["Consult next RouteStep"]
    Route["await step.router.route(context)"]
    Result{"Routing outcome"}

    Selected["stopped_selected"]
    Unsupported["stopped_unsupported"]
    NoMatch["No opinion"]
    Inconclusive["uncertain, ambiguous or failed"]

    Policy{"Outcome in passes_on?"}
    StopPolicy["stopped_by_policy"]

    ContinuePolicy["Preserve unresolved outcome"]
    Remaining{"Another router available?"}

    Continue["Record continued_no_match<br/>or continued_by_policy"]
    End["Record chain_ended"]

    Final["Return RouteDecision<br/>with ordered attempts"]

    Start --> Next
    Next --> Route
    Route --> Result

    Result -->|"selected"| Selected
    Result -->|"unsupported"| Unsupported
    Result -->|"no_match"| NoMatch
    Result -->|"Other"| Inconclusive

    Selected --> Final
    Unsupported --> Final

    Inconclusive --> Policy
    Policy -->|"No"| StopPolicy
    StopPolicy --> Final

    Policy -->|"Yes"| ContinuePolicy
    ContinuePolicy --> Remaining
    NoMatch --> Remaining

    Remaining -->|"Yes"| Continue
    Continue --> Next

    Remaining -->|"No"| End
    End --> Final
```

If no router makes a terminal decision, CompositeRouter returns the last inconclusive outcome that was explicitly passed on, or `no_match` if there was none.

A subsequent `no_match` must not erase the fact that an earlier router expressed uncertainty or ambiguity.

### 5.5 What the engine does afterwards

Routing has finished by the time the engine sees the final result.

| Final routing outcome | Engine behaviour                                |
| --------------------- | ----------------------------------------------- |
| `selected`            | Execute the selected skill                      |
| `no_match`            | General conversation                            |
| `uncertain`           | General conversation, without executing a skill |
| `ambiguous`           | General conversation, without executing a skill |
| `unsupported`         | Fixed unsupported response                      |
| `failed`              | End the run with `routing_failed`               |

General conversation requires an available inference provider. Otherwise, a fixed response is returned.

General conversation is currently incapable of calling tools.

This is an important architectural constraint. When native tool calling is introduced, uncertain or ambiguous routing decisions must not accidentally become another path to executing an action.

---

## 6. Current Routing Implementations

### 6.1 PhraseRouter

PhraseRouter is a deterministic implementation.

It normalizes the request and compares it against registered phrase rules using full regular-expression matching.

```mermaid
flowchart TD
    Request["RunContext.text"]
    Normalize["Normalize text"]
    Rules["Evaluate PhraseRules in order"]
    Match{"Full match?"}
    Skill["RouteDecision with SkillCall"]
    NoMatch["RouteDecision: no_match"]

    Request --> Normalize
    Normalize --> Rules
    Rules --> Match

    Match -->|"Yes"| Skill
    Match -->|"No rule matches"| NoMatch
```

Normalization includes:

- Case folding.
- Whitespace normalization.
- Punctuation normalization.
- Normalization of typographic apostrophes.

Phrase rules are evaluated in order. The first matching rule wins.

Example:

```text
What time is it?
```

Result:

```python
SkillCall(
    "datetime",
    {"query": "time"},
    "en"
)
```

No language model is required.

The whole request is matched rather than searching for isolated keywords.

This prevents a question such as:

```text
What time is it in Tokyo?
```

from incorrectly executing a skill that only supports local time.

### 6.2 LLMRouter

LLMRouter is a model-assisted routing implementation.

It receives the capabilities of registered skills that implement the DescribedSkill contract.

These declarations are used to construct:

1. A system prompt describing the available capabilities.
2. A constrained JSON response schema.
3. The information needed to validate the model response.

LLMRouter does not maintain a second capability registry.

### LLMRouter architecture

```mermaid
flowchart TD
    subgraph Startup["Startup"]
        Resources["prompts/routing/"]
        Policy["RoutingPolicy"]
        Skills["SkillRegistry"]
        Declarations["DescribedSkill declarations"]
        Builder["RoutingPrompt.build()"]
        Definition["RoutingPrompt<br/>System, schema, identity, skills"]

        Resources --> Policy
        Skills --> Declarations
        Policy --> Builder
        Declarations --> Builder
        Builder --> Definition
    end

    subgraph Routing["Each routing request"]
        Context["RunContext"]
        Router["LLMRouter"]
        Request["InferenceRequest"]
        Call["ModelCall"]
        Adapter["OllamaProvider"]
        Model["Language model"]
        Response["Raw JSON response"]
        Validate["Response validation"]
        Decision["RouteDecision"]

        Context --> Router
        Router --> Request
        Request --> Call
        Call --> Adapter
        Adapter --> Model
        Model --> Response
        Response --> Validate
        Validate --> Decision
    end

    Definition --> Router
    Definition --> Validate
    Context --> Validate
```

The prompt and response schema are built at startup.

Each request contributes the user's text and request-dependent inference parameters.

LLMRouter uses no conversation history when deciding how to route a request.

### Response validation

The model response is not trusted simply because it conforms to a response schema.

The router independently checks:

- Valid JSON.
- Expected fields.
- Recognized intent.
- Recognized request language.
- Declared arguments.
- Required arguments.
- Enumerated values.
- Whether copied text arguments actually occur in the request.

A required argument that is missing or invented text produces an `uncertain` outcome.

Invalid JSON, unknown labels and other invalid response structures produce a `failed` outcome.

The selected skill is still responsible for validating the semantic meaning of its arguments.

For example, the router checks that a translation target was copied from the user's request. TranslationSkill determines whether that target is a supported language.

### Native tool calling

LLMRouter currently performs constrained classification, not native tool calling.

The model receives skill descriptions through the system prompt and a JSON response schema.

The response contains the selected intent and arguments.

Nexus validates that response and decides whether to execute the skill.

Native tool calling, tool results and iterative model execution belong to a separate architectural concern.

For implementation details, see:

[LLMRouter technical design](../specifications/milestone-06-llm-router-design.md)

---

## 7. End-to-End Routing Examples

### 7.1 Deterministic date and time request

Request:

```text
What time is it?
```

```mermaid
sequenceDiagram
    participant E as AgentEngine
    participant C as CompositeRouter
    participant P as PhraseRouter
    participant S as DateTimeSkill

    E->>C: route(context)
    C->>P: route(context)

    P-->>C: SkillCall(datetime, query=time)

    Note over C: stopped_selected

    C-->>E: RouteDecision

    E->>S: execute(arguments, context)
    S-->>E: SkillResult
```

Result:

- One routing attempt.
- No model call.
- DateTimeSkill executes directly.

### 7.2 Model-assisted date and time request

Illustrative request that does not match an existing phrase:

```text
Hey, could you check what the time is?
```

```mermaid
sequenceDiagram
    participant E as AgentEngine
    participant C as CompositeRouter
    participant P as PhraseRouter
    participant L as LLMRouter
    participant M as ModelCall
    participant O as Ollama
    participant S as DateTimeSkill

    E->>C: route(context)

    C->>P: route(context)
    P-->>C: no_match

    Note over C: continued_no_match

    C->>L: route(context)
    L->>M: InferenceRequest
    M->>O: System prompt, schema, user message
    O-->>M: Structured JSON response
    M-->>L: Raw response

    L->>L: Validate response

    L-->>C: SkillCall(datetime, query=time)

    Note over C: stopped_selected

    C-->>E: RouteDecision
    E->>S: execute(arguments, context)
    S-->>E: SkillResult
```

Result, assuming the model selects the expected skill:

- Two routing attempts.
- One routing model call.
- No model call for the answer itself.

### 7.3 Translation request

Request:

```text
Translate "Good morning" into Italian.
```

```mermaid
sequenceDiagram
    participant E as AgentEngine
    participant C as CompositeRouter
    participant P as PhraseRouter
    participant L as LLMRouter
    participant M as ModelCall
    participant O as Ollama
    participant S as TranslationSkill
    participant A as SkillModelAccess

    E->>C: route(context)

    C->>P: route(context)
    P-->>C: no_match

    C->>L: route(context)

    L->>M: Routing inference request
    M->>O: Routing prompt and schema

    O-->>M: Intent and arguments
    M-->>L: Raw response

    L->>L: Validate response
    L-->>C: SkillCall(translation, arguments)

    C-->>E: RouteDecision

    E->>S: execute(arguments, context)

    S->>S: Resolve target language
    S->>S: Construct translation prompt

    S->>A: generate(SkillPrompt)
    A->>M: Translation inference request
    M->>O: Translation prompt and text

    O-->>M: Buongiorno
    M-->>A: Complete answer
    A-->>S: Translation

    S-->>E: SkillResult
```

Result, assuming successful routing and translation:

- Two routing attempts.
- One model call for routing.
- One model call for translation.
- Two distinct model-call records.

The first model call decides what should happen.

The second performs the selected task.

These model calls have different prompts, purposes and measurements.

### 7.4 General conversation

Request:

```text
What is the capital of Portugal?
```

```mermaid
sequenceDiagram
    participant E as AgentEngine
    participant C as CompositeRouter
    participant P as PhraseRouter
    participant L as LLMRouter
    participant M as ModelCall

    E->>C: route(context)

    C->>P: route(context)
    P-->>C: no_match

    C->>L: route(context)
    L->>M: Routing inference request
    M-->>L: general_question

    L-->>C: no_match
    C-->>E: RouteDecision(no_match)

    E->>M: Conversation inference request
    M-->>E: Lisbon
```

General conversation is not a router.

It is an execution path selected by the AgentEngine after routing has completed.

---

## 8. Routing Observability

Every completed routing attempt records:

- The router name.
- The routing outcome.
- The duration.
- Why the chain stopped or continued.
- Model-call measurements, when applicable.
- Offered skill and argument names, when applicable.
- Validation reason, when applicable.

### Chain transition codes

| Code                  | Meaning                                |
| --------------------- | -------------------------------------- |
| `stopped_selected`    | A skill was selected                   |
| `stopped_unsupported` | The request was considered unsupported |
| `stopped_by_policy`   | Continuation was not permitted         |
| `continued_no_match`  | The router had no opinion              |
| `continued_by_policy` | Continuation was explicitly permitted  |
| `chain_ended`         | No further router was available        |

### Record relationships

```mermaid
flowchart TD
    Run["RunRecord<br/>run_id"]
    Route["Final routing outcome"]
    Attempts["Ordered RouteAttempts"]
    Phrase["PhraseRouter attempt"]
    LLM["LLMRouter attempt"]
    Call["ModelCallRecord<br/>call_id"]
    Skill["Skill or conversation ModelCallRecord"]
    Details["Optional inference diagnostics"]
    Payload["Submitted request body"]
    Answer["Raw visible model response"]
    Decision["Validated routing decision"]

    Run --> Route
    Run --> Attempts
    Attempts --> Phrase
    Attempts --> LLM

    LLM --> Call
    Run --> Skill

    Call -.->|"call_id"| Details

    Details --> Payload
    Details --> Answer
    Details --> Decision
```

Routine observability does not store conversation text.

Exact model request and response inspection requires inference diagnostics to be enabled.

Diagnostic records may have content omitted or credentials redacted, according to the diagnostic storage policy.

A cancelled or interrupted routing operation may retain model-call records without producing a complete routing decision.

The Activity page displays the routing attempts and their outcomes.

Detailed inspection allows the operator to examine:

- System prompt.
- Offered skill declarations.
- Response schema.
- User message.
- Inference parameters.
- Submitted request body.
- Raw response.
- Validated decision.

See:

[ADR 0013 — Inference observability and diagnostics](../adr/0013-inference-observability-and-diagnostics.md)

---

## 9. Adding Another Routing Strategy

The routing architecture is designed to support additional strategies without modifying AgentEngine.

Possible strategies include:

- Semantic similarity routing.
- Embedding-based classification.
- Specialised decision models.
- Local small-language-model routing.
- Remote classification services.

A new router must implement the Router protocol.

For example:

```python
class DecisionModelRouter:

    async def route(
        self,
        context: RunContext
    ) -> RouteDecision:

        # Classify the request.
        # Extract and validate arguments.
        # Return a SkillCall or an unresolved outcome.

        ...
```

The runtime could then compose the following hypothetical chain:

```python
routes = [
    RouteStep(
        "phrases",
        PhraseRouter(...)
    ),

    RouteStep(
        "decision_model",
        DecisionModelRouter(...),
        passes_on=frozenset({
            "uncertain",
            "ambiguous"
        })
    ),

    RouteStep(
        "llm",
        LLMRouter(...)
    )
]
```

This is an example of a future configuration, not the current implementation.

### Example of layered routing

```mermaid
flowchart TD
    Request["Incoming request"]

    Phrase["PhraseRouter<br/>Deterministic matching"]
    Decision["DecisionModelRouter<br/>Specialised classification"]
    LLM["LLMRouter<br/>General-purpose classification"]

    Result["Final RouteDecision"]
    Engine["AgentEngine"]

    Request --> Phrase

    Phrase -->|"Skill selected"| Result
    Phrase -->|"No match"| Decision

    Decision -->|"Skill selected or terminal outcome"| Result
    Decision -->|"No match or permitted uncertainty"| LLM

    LLM --> Result

    Result --> Engine
```

Regardless of the routing strategies used, AgentEngine continues to make the same call:

```python
decision = await router.route(context)
```

No routing-specific logic is introduced into the engine.

### Requirements for a new router

A new routing implementation must:

1. Implement the Router protocol.
2. Return a valid RouteDecision.
3. Distinguish no opinion from a terminal refusal.
4. Validate any extracted arguments.
5. Respect cancellation.
6. Apply an appropriate timeout when using an external service.
7. Never execute a skill.
8. Participate in the existing observability infrastructure.
9. Be covered by independent tests and routing evaluation.

The existing SkillRegistry remains the single source of truth for registered capabilities.

---

## 10. Current Limitations

The current architecture has the following intentional boundaries:

- Each routing decision selects at most one skill.
- Routers are consulted sequentially.
- There is no automatic routing retry.
- There is no runtime-configurable router registry.
- Routing does not maintain a clarification dialogue.
- LLMRouter does not use conversation history.
- LLMRouter does not expose a calibrated confidence score.
- Model-assisted argument extraction can still produce semantic errors.
- Routing accuracy requires independent evaluation.
- Native tool calling is not part of the current implementation.

A router may internally require multiple inference calls in a future implementation.

This does not require the AgentEngine to know how many model calls the router makes.

The current LLMRouter uses one model call per routing attempt.

---

## 11. Architectural Principles

The routing architecture follows these principles:

1. One routing interface for the engine.
2. Multiple interchangeable routing implementations.
3. Explicit composition and continuation policies.
4. Deterministic routing before model-assisted routing.
5. Separation of routing and execution.
6. One authoritative SkillRegistry.
7. Validation before execution.
8. Observable routing attempts.
9. No unnecessary orchestration framework.
10. Extensibility without skill-specific or router-specific logic in AgentEngine.

The central principle is:

> LLMRouter is an implementation within the routing architecture. It is not the routing architecture itself.

---

## 12. Source Code Reference

All paths below are relative to the repository.

| Component                   | Source                                         |
| --------------------------- | ---------------------------------------------- |
| Runtime composition         | `src/hic_svnt_nexus/core/runtime.py`           |
| Router protocol             | `src/hic_svnt_nexus/harness/router.py`         |
| CompositeRouter             | `src/hic_svnt_nexus/harness/router.py`         |
| PhraseRouter                | `src/hic_svnt_nexus/harness/router.py`         |
| LLMRouter                   | `src/hic_svnt_nexus/harness/llm_router.py`     |
| Routing prompt construction | `src/hic_svnt_nexus/harness/routing_prompt.py` |
| Static routing prompts      | `src/hic_svnt_nexus/prompts/routing/`          |
| Skill contracts             | `src/hic_svnt_nexus/harness/skill.py`          |
| SkillRegistry               | `src/hic_svnt_nexus/skills/registry.py`        |
| AgentEngine                 | `src/hic_svnt_nexus/harness/engine.py`         |
| ModelCall                   | `src/hic_svnt_nexus/harness/generation.py`     |
| Ollama adapter              | `src/hic_svnt_nexus/inference/llm/ollama.py`   |

## 13. Related Documentation

- [System architecture](../architecture.md)
- [ADR 0010 — Composable routing](../adr/0010-composable-routing.md)
- [ADR 0011 — Prompts and model access for skills](../adr/0011-prompts-and-model-access-for-skills.md)
- [ADR 0012 — Model-assisted routing](../adr/0012-model-assisted-routing.md)
- [ADR 0013 — Inference observability and diagnostics](../adr/0013-inference-observability-and-diagnostics.md)
- [Original composable routing specification](../specifications/milestone-06-routing-design.md)
- [LLMRouter technical design](../specifications/milestone-06-llm-router-design.md)
- [Prompt design](../specifications/milestone-06-prompt-design.md)
- [Prompt resources and usage](../../src/hic_svnt_nexus/prompts/README.md)
