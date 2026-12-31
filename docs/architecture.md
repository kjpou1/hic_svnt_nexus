# Architecture

How a request travels through Nexus, and which part owns what. It describes what is built; proposals are marked as such. Details are in the [specifications](specifications/) and [decision records](adr/). For a walkthrough of the source code, step by step, see [Nexus execution flow](learning/nexus-execution-flow.md). For the side of the Donkey, and the messages between both, see [Wyoming and the voice execution flow](learning/donkey-wyoming-voice-flow.md). Why voice was integrated this way is in [ADR 0009](adr/0009-voice-integration.md).

## Two pipelines, one harness

Nexus has two input and output pipelines. Both feed one agent harness, and the harness does all the work of answering. The voice pipeline is a class, `VoicePipeline`; the text pipeline is a small route module, because the browser keeps its state. [Why they differ](learning/nexus-execution-flow.md#6-are-both-pipelines-identifiable).

```text
 TEXT PIPELINE                        VOICE PIPELINE
 backend/routes/conversations.py      devices/wyoming/, voice/pipeline.py

 Browser                              Donkey (Wyoming)
   │ HTTP request                       │ wake word, audio
   │ check its form                     │ listening: when speech starts and ends
   │                                    │ speech recognition (Whisper)
   │                                    │ is it a request, in a known language?
   └──────────────┐      ┌──────────────┘
                  ▼      ▼
                 RunRequest                 text, conversation, client, language
 ┌──────────────────────────────────────┐
 │ AGENT HARNESS                        │
 │   AgentEngine.open_run()             │
 │   claim the conversation             │
 │   route: does a skill match?         │
 │     yes → run the skill              │
 │     no  → ask the model, or say no   │
 │   store the completed turn           │
 └──────────────────────────────────────┘
                  RunEvent                  started, text, completed or failed
                  ▲      ▲
   ┌──────────────┘      └──────────────┐
   │ stream as NDJSON                   │ wait for the complete answer
   ▼                                    │ speech synthesis (Qwen3-TTS)
 Browser                                ▼
                                      Donkey speaks
```

**The harness does not know how a request arrived or how its answer is delivered.** It gets text and returns text. That a message may have a language is the only thing it learned for voice, and that applies to any channel.

## Who owns what

| Responsibility | Owner | Code |
| --- | --- | --- |
| HTTP, streaming to the browser | Text pipeline | `backend/` |
| Wyoming, microphone, speaker | Voice pipeline | `devices/`, `voice/` |
| Listening, speech recognition, acceptance of what was recognized, speech synthesis | Voice pipeline | `voice/`, adapters in `inference/stt`, `inference/tts` |
| Execution of a run, its limits and cancellation | Harness | `harness/engine.py` |
| Routing: choosing a skill, or saying why there is none | Harness, with the chain of routers from the runtime | `harness/router.py` |
| The language in which a skill answers | Harness, with the policy from the runtime | `harness/policies.py` |
| The voice that speaks an answer | Voice pipeline, with the policy from the runtime | `voice/policies.py` |
| Skills | Harness contract | `harness/skill.py`, implemented in `skills/` |
| Model calls | Harness contract | `harness/inference.py`, implemented in `inference/llm/` |
| Access of a skill to the model, once for each run | Harness | `harness/prompts.py`, `harness/generation.py` |
| The texts of prompts | One package, which decides nothing | `prompts/` |
| Which texts belong together, their order and values | Runtime for chat, voice and routing; each skill for its own | `core/prompts.py`, `skills/*/prompt.py` |
| Conversation history | Harness contract | `harness/context.py`, implemented in `memory/` |
| Creating, connecting and stopping all of these | Runtime | `core/runtime.py` |

"Harness contract" means that the harness defines the interface and calls it. The implementation is outside, so that the harness remains a package that imports only itself and the standard library.

## One harness, two engine objects

`NexusRuntime` creates two `AgentEngine` objects, one for each pipeline; without `voice.enabled`, only the one for text. **This is one harness with two sets of instructions, and not two harnesses.**

| | Text | Voice |
| --- | --- | --- |
| Code | `AgentEngine` | The same |
| Router, skills, model provider, conversation store | One object each | The same objects |
| `GenerationPolicy` | Longer answers, `inference.system_prompt` | One or two short spoken sentences, at most 80 tokens, an instruction for each language |

An engine keeps no state between requests. The policy applies only when the model answers a conversation. A skill that needs the model asks it with [a prompt of its own](adr/0011-prompts-and-model-access-for-skills.md). Skills give both pipelines the same answer, in the language that the [policy of the skill](specifications/milestone-05-multilingual-conversation.md#8-step-6-how-each-skill-answers) decides for both. The alternatives are compared in [section 5 of Milestone 04](specifications/milestone-04-voice.md#5-decision-a-second-agentengine).

**The model is shared too.** If both pipelines need it and the configured limit of generations is reached, the later request fails at once as busy, and does not wait. Skills are not affected. This is a [known limitation](roadmap/deferred-work.md#d15-shared-access-to-the-model).

Each conversation has its own ID, so the Donkey and a browser chat do not see each other's history, although one store holds both.

## What follows from this

- **A capability is added once.** A weather skill is registered in the runtime, and both pipelines have it. There is never one skill for voice and another for text.
- **A problem is fixed where it belongs.** A request that speech recognition got wrong, or that was rejected, never reached the harness. The fix belongs in the voice pipeline.
- **A new channel is a new pipeline, not a new agent.** It creates a `RunRequest`, consumes the `RunEvent`s and delivers the answer. Telegram, a mobile app, e-mail and scheduled tasks are possible channels; none is built.

The [Experiment Lab](../src/hic_svnt_nexus/lab/README.md) is not a third pipeline. It tests single parts, such as listening or speech synthesis, and never uses the harness.

## How a skill is found

The engine asks one `Router`. It gets a skill call, or a reason why there is none: `no_match`, `unsupported`, `uncertain`, `ambiguous` or `failed`. The runtime provides a `CompositeRouter`, which asks several routers in order and is a `Router` itself. **Phrases come first.** If `routing.llm` is turned on, which it is not by default, a model is asked next. It chooses among the skills that declare their arguments, and code checks its answer. The rules are in [ADR 0010](adr/0010-composable-routing.md) and [ADR 0012](adr/0012-model-assisted-routing.md).

*The three diagrams below were checked against the source at `893c2a7` on 2026-12-31. They show `routing.llm` turned on. That commit registered `TranslationSkill`, and changed neither `LLMRouter` nor `AgentEngine`: [how that was possible](specifications/milestone-06-llm-router-design.md#11-how-translationskill-was-added).*

### Inside LLMRouter

**The prompt and the schema are built once, when Nexus starts.** A request adds only the user's words and the room for the answer. Routing ends with a `RouteDecision`; the engine executes.

```mermaid
flowchart TB
    subgraph startup["Startup, once: core/runtime.py"]
        policy["ROUTING: RoutingPolicy<br/>core/prompts.py<br/>instruction, languages, labels without a skill"]
        datetime["DateTimeSkill<br/>name, description, arguments"]
        translation["TranslationSkill<br/>name, description, arguments"]
        registry["SkillRegistry<br/>skills/registry.py"]
        create["_create_llm_router()<br/>keeps each DescribedSkill,<br/>sets the configured timeout"]
        build["RoutingPrompt.build()<br/>harness/routing_prompt.py<br/>checks names, labels and choices"]
        prompt["RoutingPrompt<br/>system, schema, identity, skills"]
        datetime --> registry
        translation --> registry
        registry --> create
        policy --> create
        create -->|"skills and policy, through LLMRouter()"| build
        build --> prompt
    end

    subgraph request["Routing, for each request: LLMRouter.route()"]
        context["RunContext<br/>text, language, run_id"]
        render["_build_request()"]
        inference["InferenceRequest<br/>messages, options, answer_schema"]
        modelcall["ModelCall<br/>harness/generation.py<br/>call_id, stream checks, record"]
        adapter["OllamaProvider.stream()<br/>inference/llm/ollama.py<br/>adds model, num_ctx, think"]
        service[("Ollama<br/>POST /api/chat")]
        read["_read()<br/>JSON, fields, label, language,<br/>argument values, copied text"]
        decision["RouteDecision<br/>SkillCall, or a reason for none"]
        context -->|"text"| render
        render --> inference --> modelcall
        modelcall -->|"InferenceProvider"| adapter
        adapter <--> service
        adapter -->|"InferenceEvents"| modelcall
        modelcall -->|"complete raw answer"| read
        modelcall -->|"RunFailure or timeout: failed"| decision
        read --> decision
        context -->|"text, to check copies"| read
    end

    subgraph execution["Execution, not routing: harness/engine.py"]
        engine["AgentEngine<br/>acts on the decision"]
        execute["Skill.execute(arguments, context)"]
        engine -->|"SkillCall: looked up by name in SkillRegistry"| execute
    end

    prompt -->|"system, schema"| render
    prompt -->|"skills: what was offered"| read
    decision -->|"through CompositeRouter"| engine
```

- **`LLMRouter` knows no skill by name.** It gets `DescribedSkill`s, and checks an answer against `RoutingPrompt.skills`, which is exactly what the model was offered. `RoutingPolicy` gives the check the other labels and the languages.
- **The adapter is created at startup too,** and shared with the conversation. Only its `stream()` runs for each request.
- **The words of the prompt,** the schema and all checks are in the [design of LLMRouter](specifications/milestone-06-llm-router-design.md#3-the-request).

### One request, from routing to execution

```mermaid
sequenceDiagram
    autonumber
    participant E as AgentEngine
    participant C as CompositeRouter
    participant P as PhraseRouter
    participant L as LLMRouter
    participant M as ModelCall
    participant O as OllamaProvider
    participant S as Skill

    Note over E: open_run() has claimed the conversation and made the run_id
    Note over E,O: ROUTING decides and executes nothing
    E->>C: route(RunContext), within step_timeout
    C->>P: route(RunContext)
    alt a phrase matches the whole request
        P-->>C: RouteDecision(SkillCall)
        Note over C: stopped_selected, no model is asked
    else no phrase matches
        P-->>C: RouteDecision(no_match)
        Note over C: continued_no_match
        C->>L: route(RunContext)
        L->>L: _build_request(text)
        L->>M: ModelCall(...), which makes the call_id
        L->>M: events(), within routing.llm.timeout
        M->>O: stream(InferenceRequest)
        alt a complete answer arrives in time
            O-->>M: InferenceStarted
            Note over O: POST /api/chat
            loop each piece of the answer
                O-->>M: TextDelta
            end
            O-->>M: InferenceFinished
            M-->>L: raw answer
            L->>L: _read(): validates it
        else at any point: error, time limit, empty or truncated answer
            M-->>L: RunFailure, or cancelled by the limit
            Note over L: failed, with a RouteReason
        end
        L-->>C: RouteDecision
    end
    C-->>E: RouteDecision with a RouteAttempt for each router asked

    Note over E,S: EXECUTION acts on the decision
    alt SkillCall
        E->>E: language policy, then SkillRegistry.get(name)
        E->>S: execute(arguments, RunContext)
        opt the skill needs a model, such as TranslationSkill
            S->>M: context.model.generate(SkillPrompt), at most once
            M->>O: stream(InferenceRequest)
            O-->>M: InferenceEvents
            M-->>S: complete answer
        end
        S-->>E: SkillResult
    else no_match, uncertain or ambiguous
        E->>M: a new ModelCall for the conversation
        M->>O: stream(InferenceRequest)
        O-->>M: InferenceEvents
        M-->>E: answer
    else unsupported
        Note over E: fixed sentence, no model
    else failed
        Note over E: RunFailed(routing_failed), nothing is stored in the conversation
    end
```

- **`DateTimeSkill` asks no model. `TranslationSkill` makes one `ModelCall` of its own,** through `context.model`, and none for a language that it does not support. The language policy cannot change its target: only `automatic` is accepted for it, and its result names the language of the answer.
- **Doubt stops the chain.** `uncertain`, `ambiguous` and `failed` of `LLMRouter` are `stopped_by_policy`, because its `RouteStep` passes nothing on. Its `no_match` is `chain_ended`.
- **Without `routing.llm`,** the chain has only the phrases, and a `no_match` goes to the conversation at once. Without inference, it gets the fixed sentence.
- **Two failures are not in the diagram.** A cancelled run leaves no decision. A defect in a router ends the run as `internal_error`, and not as `routing_failed`.

### What the records say about it

Two levels, joined by two identifiers. **`run_id` names the request, and `call_id` one question to a model.** The left side never holds what was said; the right side does, and is [off by default](adr/0013-inference-observability-and-diagnostics.md#two-levels).

```mermaid
flowchart LR
    subgraph records["Observability: made for each run, no conversation text"]
        run["RunRecord<br/>run_id<br/>route_outcome"]
        attempt["RouteAttempt<br/>router, outcome, then,<br/>offered, reason"]
        routing["ModelCallRecord<br/>call_id, purpose routing<br/>prompt, answer_schema"]
        answer["ModelCallRecord<br/>call_id, purpose conversation or skill"]
        run -->|"route_attempts: one for each router asked"| attempt
        attempt -->|"model_call: 0 or 1, none for phrases"| routing
        run -->|"interrupted_route_calls: only if routing never returned"| routing
        run -->|"model_call: 0 or 1"| answer
    end

    subgraph content["Diagnostics: only if inference_diagnostics is on, local only"]
        inspected["InspectedCall<br/>run_id, record with call_id"]
        submitted["submitted<br/>request body as sent"]
        raw["answer<br/>raw response, before validation"]
        validated["InspectedDecision<br/>run_id, call_id<br/>outcome, reason, SkillCall, declared"]
        inspected --> submitted
        inspected --> raw
        inspected ---|"same call_id, only for routing that returned"| validated
    end

    routing ---|"call_id"| inspected
    answer ---|"call_id"| inspected
    run ---|"run_id"| inspected
```

| | Made by | When |
|---|---|---|
| `run_id` | `AgentEngine.open_run()` | The request was accepted |
| `call_id` | `ModelCall()` | Before the service is contacted, so a failed call has one too |
| `RouteAttempt` | `CompositeRouter` | A router returned. **It has no identifier:** its place in `route_attempts` is the order |
| `InspectedCall` | `ModelCall` | The call ended, however it ended |
| `InspectedDecision` | `LLMRouter` | The answer was validated, or the call failed |

- **An attempt has the outcome, and neither the chosen skill nor its arguments.** The executed skill is in `RunRecord.skill`. The arguments are only in `InspectedDecision`, and only if the answer was accepted.
- **After a timeout of the router,** the attempt and the decision say `timeout`, and the inspected call says `cancelled`, because that is all the call noticed.
- **To read both together:** `GET /api/inference/runs/{run_id}` returns the stored calls and decisions of a run, and the Activity page finds the right ones by `call_id`. It can also [copy the listed requests](adr/0013-inference-observability-and-diagnostics.md#copying-the-listed-requests), with or without that content.

## How a prompt reaches a model

| Stage | Where |
| --- | --- |
| **Definition:** texts without a request | The files in [prompts/](../src/hic_svnt_nexus/prompts/README.md), put together by [core/prompts.py](../src/hic_svnt_nexus/core/prompts.py) and the `prompt.py` of each skill |
| **Rendered prompt:** messages, options and schema for one request | `build_request()` for a conversation, [routing_prompt.py](../src/hic_svnt_nexus/harness/routing_prompt.py) with `LLMRouter` for routing, the skill for a skill |
| **Provider request:** what is really sent | The adapter in `inference/llm/` |

Every call goes through `ModelCall`, whoever asks, and so has the same record. If somebody has turned on inference diagnostics, it also hands over the submitted body and the raw answer, which stay on this computer: see [ADR 0013](adr/0013-inference-observability-and-diagnostics.md). The [design](specifications/milestone-06-prompt-design.md#15-definition-rendered-prompt-provider-request) has the rules for a new prompt.

## How this is enforced

`tests/unit/test_boundaries.py` fails if

- the harness imports anything but itself and the standard library;
- a pipeline imports a skill, a model provider, or the parts of the harness that route and call them;
- the engine knows any particular router, or anything but the runtime chooses the routers;
- anything but the runtime and the voice pipeline imports the engine. The runtime creates it; the voice pipeline is given one.
