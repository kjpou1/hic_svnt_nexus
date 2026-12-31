# Execution

What the agent harness offers to whoever wants to use it: the request, the events, the ways a run can end, and who keeps which limit. The diagrams are in the [architecture](../architecture.md#3-inside-the-harness), and routing has [a page of its own](routing.md).

*Checked against the source on 2026-12-31, for the closure of Milestone 07, at `fd6b0a6`.*

## Which way in?

| You want to | Use |
| --- | --- |
| Ask Nexus from a browser or over HTTP | `POST /api/conversations/{id}/messages`. **It has no authentication.** Why it is a stream: [ADR 0001](../adr/0001-http-streaming-for-conversations.md) |
| Ask Nexus from Python, without a server | `NexusRuntime.text_engine`, as below |
| Measure the quality of answers | The same way, see [evals](../../evals/README.md) |
| Test the engine alone | [`AgentEngine`](../../src/hic_svnt_nexus/harness/engine.py#L157) with scripted parts, as in `tests/unit/test_engine.py` |
| Ask only the model, without skills and routing | `scripts/inference_probe.py`. This is not the harness |
| Use the voice engine | Only through a device. It has no other way in |

## Using it from a program

```python
import asyncio
import contextlib
import tempfile

from hic_svnt_nexus.core.config import Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.context import ClientId, RunRequest


async def main() -> None:
    # Only the defaults: without files and without NEXUS_ variables.
    settings = Settings.model_construct()
    # The runtime deletes old diagnostics in data/ of the current folder.
    with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
        async with NexusRuntime(settings) as runtime:
            request = RunRequest(
                runtime.conversations.create(), ClientId("my-program"), "What time is it?"
            )
            async with runtime.text_engine.open_run(request) as events:
                async for event in events:
                    print(event)


asyncio.run(main())
```

*A test runs this text as it stands here, with a `NEXUS_` variable set and older diagnostics in the folder where it is started:* `test_the_documented_example_works_and_leaves_an_installation_alone` *in* `tests/integration/test_runtime_lifecycle.py`.

**Two lines keep it away from a running Nexus. Do not leave them out:**

| Line | Without it |
| --- | --- |
| `Settings.model_construct()` | `Settings()` also reads `NEXUS_` variables. They can turn on devices, voice, a model or an export |
| The temporary folder | **The runtime deletes diagnostics that are older than its own limit, also if storage is off.** The folder is `data/voice-diagnostics`, relative to where the program was started. In the folder of Nexus, that is its private history: [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14). See [`DiagnosticStore.start`](../../src/hic_svnt_nexus/observability/diagnostics.py#L267) and [`HourlyFiles.expire`](../../src/hic_svnt_nexus/observability/diagnostics.py#L120) |

- **It is the same path as in the server,** without HTTP. Only the runtime is another object.
- **With settings of your own,** use [`load_settings`](../../src/hic_svnt_nexus/core/config.py#L651) with a file made for the program, and `environment=False`. `model_construct()` checks no values, so use it only for the defaults.
- **Do not load the configuration of the running Nexus without a change.** The program would connect to its devices, listen for voice and write to its records. [`prepare_settings`](../../scripts/translation_evaluation.py#L254) shows how the evaluation avoids this, and [`execute`](../../scripts/translation_evaluation.py#L285) uses a temporary folder for the same reason.
- **The change of folder applies to the whole process.** That suits a script, and not a program that does other work at the same time.
- **A program that keeps a conversation** uses the same ID again. A second request before the end of the first one is refused.
- **To cancel,** cancel the task that reads the events.

### The lifecycle

`async with` starts and stops everything, in [`NexusRuntime.__aenter__`](../../src/hic_svnt_nexus/core/runtime.py#L270) and [`NexusRuntime.__aexit__`](../../src/hic_svnt_nexus/core/runtime.py#L286). The server uses the same.

| Case | What happens |
| --- | --- |
| The configuration is wrong | The constructor raises an error. Nothing was started |
| The start fails | Everything that was started is stopped, and the error is raised. The block does not begin |
| The cleanup after that fails too | The error of the start is raised, and the other one is in the log |
| **The runtime is running already** | `RuntimeError`. **It goes on running** |
| An error or a cancellation in the block | The runtime is stopped, and the error goes on |
| The runtime was stopped before | `RuntimeError`. Create a new one |

**End your runs before the block ends.** Stopping the runtime closes the connection to the model, and does not wait for runs in other tasks.

[`NexusRuntime.start`](../../src/hic_svnt_nexus/core/runtime.py#L300) and [`NexusRuntime.stop`](../../src/hic_svnt_nexus/core/runtime.py#L323) still exist for tests that need the steps apart. The reasons are in [ADR 0014](../adr/0014-execution-entry-points-and-runtime-lifecycle.md).

## The request

[`RunRequest`](../../src/hic_svnt_nexus/harness/context.py#L45)

| Field | Meaning | Browser | Donkey | Evaluation |
| --- | --- | --- | --- | --- |
| `conversation_id` | Which history applies | Kept by the page | One for each device, new after 300 s | New for each request |
| `client_id` | Who asks. For the records only | `http` | ID of the device | `evaluation` |
| `text` | The message. Not empty, at most `assistant.max_message_length` characters | As typed | As recognized | As in the dataset |
| `language` | If the client knows it | None | From Whisper | None |
| `language_source` | How the client knows it. Changes nothing | | `speech_recognition` | |
| `user_id` | Always `local`. There is no authentication | | | |

## The events

[`RunEvent`](../../src/hic_svnt_nexus/harness/events.py#L141) is one of these. **The last event is `RunCompleted` or `RunFailed`,** unless the run was cancelled.

| Event | When | Holds |
| --- | --- | --- |
| [`RunStarted`](../../src/hic_svnt_nexus/harness/events.py#L48) | First | `run_id` |
| [`SkillStarted`](../../src/hic_svnt_nexus/harness/events.py#L55) | A skill was chosen | Its name, the language policy, the language |
| [`SkillFinished`](../../src/hic_svnt_nexus/harness/events.py#L65) | The skill succeeded | Its duration |
| [`ModelStarted`](../../src/hic_svnt_nexus/harness/events.py#L75) | The model answers a conversation | Provider and model |
| [`AnswerDelta`](../../src/hic_svnt_nexus/harness/events.py#L85) | A piece of this answer | Text, **still provisional** |
| [`RunCompleted`](../../src/hic_svnt_nexus/harness/events.py#L123) | The turn is committed | [`AssistantResponse`](../../src/hic_svnt_nexus/harness/events.py#L35) |
| [`RunFailed`](../../src/hic_svnt_nexus/harness/events.py#L132) | The run failed | A code, and a text that may be shown |

**When a router or a skill asks a model, this model call sends no events.** It is only in the record. The skill itself does send `SkillStarted` and `SkillFinished`.

**The events are enough to get the answer.** `RunCompleted` or `RunFailed` says how the run ended, whether or not anything is stored. The [record](#how-a-run-ends) goes to observers, and has what events do not: times, routing attempts and model calls. The evaluation needs those, and so it reads both.

## How a run ends

| End | Conversation | Last event | Record |
| --- | --- | --- | --- |
| Answered | Has the turn | `RunCompleted`, outcome `answered` | `completed`, `response` is `answered` |
| Nobody could answer | Has the turn, which a model never sees again | `RunCompleted`, outcome `unsupported` | **`completed`**, `response` is `unsupported` |
| Failed | Unchanged | `RunFailed` | `failed`, with the code |
| Cancelled | Unchanged, or has the turn if it was committed already | None, or already sent | `cancelled`, or `completed` |
| Refused | Untouched | None. `open_run()` raises an error | [`RefusedRequest`](../../src/hic_svnt_nexus/harness/records.py#L195), without a `run_id` |

| Code | Cause | Raised in |
| --- | --- | --- |
| `routing_failed` | A router did not work, such as `LLMRouter` without a usable answer | [`_may_converse`](../../src/hic_svnt_nexus/harness/engine.py#L431) |
| `skill_failed` | A skill raised an error | [`AgentEngine._limit`](../../src/hic_svnt_nexus/harness/engine.py#L410) |
| `timeout` | Routing or a skill needed longer than `step_timeout`, or the model longer than its limits | [`AgentEngine._limit`](../../src/hic_svnt_nexus/harness/engine.py#L410), [`_FAILURES`](../../src/hic_svnt_nexus/harness/generation.py#L38) |
| `model_busy`, `model_unavailable`, `model_failed` | The provider refused, could not be reached, or gave nothing usable | [`_FAILURES`](../../src/hic_svnt_nexus/harness/generation.py#L38) |
| `answer_truncated` | The model reached its limit of tokens | [`ModelCall._check_answer`](../../src/hic_svnt_nexus/harness/generation.py#L245) |
| `internal_error` | A defect, for example in a router. Details are in the log only | [`AgentEngine._execute`](../../src/hic_svnt_nexus/harness/engine.py#L265) |

| Refusal | Raised in | HTTP status |
| --- | --- | --- |
| [`InvalidRequestError`](../../src/hic_svnt_nexus/harness/context.py#L29) | [`AgentEngine._admit`](../../src/hic_svnt_nexus/harness/engine.py#L245) | 422 |
| [`ConversationNotFoundError`](../../src/hic_svnt_nexus/harness/context.py#L33) | [`InMemoryConversationStore.claim`](../../src/hic_svnt_nexus/memory/conversations.py#L63) | 404 |
| [`ConversationBusyError`](../../src/hic_svnt_nexus/harness/context.py#L37) | [`InMemoryConversationStore.claim`](../../src/hic_svnt_nexus/memory/conversations.py#L63) | 409 |

## Who keeps which limit

| Limit | Setting | Kept by |
| --- | --- | --- |
| Length of a message | `assistant.max_message_length` | Engine |
| Duration of routing, and of a skill | `assistant.step_timeout` | Engine |
| Duration of the question to the routing model | `routing.llm.timeout`, shorter than `step_timeout` | `LLMRouter` |
| Duration of a model call | The active profile of `inference` | Provider |
| Calls at the same time | `max_concurrent_generations`. **Nobody waits:** the next one fails as busy | Provider |
| Delivery to a browser | `backend.send_timeout` | [`LimitedStreamingResponse`](../../src/hic_svnt_nexus/backend/streaming.py#L17) |
| Time until a spoken reply | 25 s after the last speech, in the code | Voice pipeline |
| Conversations and turns | `assistant.max_conversations`, `assistant.max_turns` | Conversation store |

## What belongs to whom, and for how long

| Object | Lives | Owner |
| --- | --- | --- |
| Engine, router, skills, store, provider | As long as the runtime | [`NexusRuntime`](../../src/hic_svnt_nexus/core/runtime.py#L124) |
| Conversation | Until it is discarded because the store is full, or the process ends | Store |
| Lease | One run. Releasing it twice does no harm | Engine, [`ConversationLease`](../../src/hic_svnt_nexus/harness/context.py#L93) |
| [`RunContext`](../../src/hic_svnt_nexus/harness/context.py#L68) | One run. Never changed: a skill gets a changed copy | Engine |
| [`ModelCall`](../../src/hic_svnt_nexus/harness/generation.py#L111) | One question to a model | Whoever asks |
| [`SkillModelAccess`](../../src/hic_svnt_nexus/harness/generation.py#L291) | One execution of a skill, and one call | Engine |

## Rules for changes

- **The harness imports only itself and the standard library.** New services come in through a protocol, and the runtime connects them.
- **A run does not outlive its caller.** The engine creates no tasks: [ADR 0002](../adr/0002-harness-execution-architecture.md).
- **A record never has text of a conversation:** [ADR 0006](../adr/0006-optional-export-to-langsmith.md).

## See also

- [Architecture](../architecture.md): the map
- [Execution flow](../learning/nexus-execution-flow.md): the walk through the source
- [Routing](routing.md)
- Decisions: [ADR 0002](../adr/0002-harness-execution-architecture.md), [ADR 0009](../adr/0009-voice-integration.md), [ADR 0010](../adr/0010-composable-routing.md), [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md), [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md), [ADR 0014](../adr/0014-execution-entry-points-and-runtime-lifecycle.md)
