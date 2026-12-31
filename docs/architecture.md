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
| The texts of prompts | Runtime for chat, voice and routing; each skill for its own | `core/prompts.py`, `skills/` |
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

## How a prompt reaches a model

| Stage | Where |
| --- | --- |
| **Definition:** texts without a request | [core/prompts.py](../src/hic_svnt_nexus/core/prompts.py), and each skill for itself |
| **Rendered prompt:** messages, options and schema for one request | `build_request()` for a conversation, [routing_prompt.py](../src/hic_svnt_nexus/harness/routing_prompt.py) with `LLMRouter` for routing, the skill for a skill |
| **Provider request:** what is really sent | The adapter in `inference/llm/` |

Every call goes through `ModelCall`, whoever asks, and so has the same record. If somebody has turned on inference diagnostics, it also hands over the submitted body and the raw answer, which stay on this computer: see [ADR 0013](adr/0013-inference-observability-and-diagnostics.md). The [design](specifications/milestone-06-prompt-design.md#15-definition-rendered-prompt-provider-request) has the rules for a new prompt.

## How this is enforced

`tests/unit/test_boundaries.py` fails if

- the harness imports anything but itself and the standard library;
- a pipeline imports a skill, a model provider, or the parts of the harness that route and call them;
- the engine knows any particular router, or anything but the runtime chooses the routers;
- anything but the runtime and the voice pipeline imports the engine. The runtime creates it; the voice pipeline is given one.
