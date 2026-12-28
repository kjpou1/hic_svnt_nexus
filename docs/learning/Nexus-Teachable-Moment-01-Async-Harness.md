# Nexus Engineering Study Track
## Teachable Moment 01 — The Asynchronous Harness Engine

**Date:** 26 December 2026  
**Project:** Hic Svnt Nexus  
**Baseline:** Milestone 02, main at `beee3cd42e9e3b6da4f7b51cc8b36cbf404ae3f9`  
**Status:** Study note — existing architecture plus proposed Milestone 03 application

> Shared execution machinery. Isolated execution state. Explicitly managed memory.

### Why this lesson matters

We built a working asynchronous engine in Milestone 02 before introducing model inference. During our walkthrough, we discovered why this foundation is useful: a single engine can coordinate many independent executions without dedicating a thread to every request or blocking the application while waiting for an external model.

The goal is not to recreate Claude Code. We use the Agent Harness Engineering course for fundamentals, Claude Code From Source for advanced architectural patterns, and Nexus to apply and evaluate those concepts against our own requirements.

## 1. Who constructs the harness?

When `nexus serve` starts the application, the FastAPI application factory creates `NexusRuntime` and stores it in `app.state.runtime`. The runtime constructs and owns the application components.

```text
nexus serve
    |
    v
create_app(settings)                 FastAPI application factory
    |
    v
NexusRuntime(settings)               composition root
    |
    +-- EventBus
    +-- TaskSupervisor
    +-- DeviceManager
    +-- InMemoryConversationStore
    +-- AgentEngine
          +-- PhraseRouter
          +-- SkillRegistry
          +-- ConversationStore reference
          +-- InferenceProvider       proposed for Milestone 03
```

The runtime builds concrete implementations and supplies them to the engine. This is **dependency injection**. The location where concrete implementations are selected and connected is the **composition root**.

The runtime is related to the environment component described in our course. However, the runtime's application lifecycle and an agent's execution environment (its permissions, tools, resources and possible sandbox) are not identical concepts.

## 2. Who actually calls the engine?

**Currently, only the HTTP conversation adapter invokes the engine in normal application operation. Donkey does not.**

The two paths are independent at the Milestone 02 baseline:

```text
Browser --> FastAPI conversation adapter --> AgentEngine
                                               |
                                               +--> deterministic skill

Donkey <--> Wyoming device session --> audio capture
                                          |
                                          +--> measured and discarded
```

Nexus initiates the Wyoming connection. Donkey communicates over that established connection. It does not submit its audio to the FastAPI conversation route.

Eventually a voice pipeline will transcribe audio and directly invoke the very same engine through a `RunRequest`. That is future work, not part of Milestone 03.

### Follow one request through actual Nexus code

1. `frontend/js/shared/api.js` sends a JSON message to `POST /api/conversations/{id}/messages`.
2. `backend/routes/conversations.py` uses FastAPI's `Depends(open_run)` to enter the run before streaming begins.
3. The dependency constructs a `RunRequest` and enters the engine's async context manager:

```python
async with runtime.agent.open_run(request) as events:
    yield events
```

4. In `harness/engine.py`, `open_run()` validates the request, claims the conversation and creates its immutable `RunContext`.
5. It supplies the async event generator:

```python
async with aclosing(self._execute(context, lease)) as events:
    yield events
```

6. The HTTP adapter consumes the generator and serializes each event on its own NDJSON line:

```python
async for event in events:
    yield json.dumps(asdict(event)) + "\n"
```

The context manager establishes ownership and cleanup. Consuming the generator actually drives execution. Creating an async generator alone does not run its body.

### Experiment: observe who drives a generator

Predict the output before running this:

```python
import asyncio
from collections.abc import AsyncGenerator


async def execute() -> AsyncGenerator[str]:
    print("engine: body started")
    yield "run_started"
    print("engine: resumed")
    yield "run_completed"


async def main() -> None:
    events = execute()
    print("consumer: generator created")
    async for event in events:
        print(f"consumer: received {event}")


asyncio.run(main())
```

Output:

```text
consumer: generator created
engine: body started
consumer: received run_started
engine: resumed
consumer: received run_completed
```

The body does not start until the consumer asks for the first event, and it pauses at each `yield` until the consumer asks for the next one.

This is why `open_run()` claims the conversation before it creates the generator. If the claim were inside the generator body, a busy conversation would only be discovered once streaming had begun, too late to answer with HTTP 409.

## 3. One engine, many isolated runs

There is one shared `AgentEngine` per runtime in our current single-worker deployment. Its dependencies and configuration are instance attributes, but it does not keep a mutable "current request" or "current response" on itself.

| State | Owner | Purpose |
| --- | --- | --- |
| Application state | NexusRuntime | Services and lifecycle |
| Conversation state | ConversationStore | Retained committed turns and ownership |
| Run context | RunContext | Immutable identities, request and history snapshot |
| Execution state | Each invocation of _execute() | Local variables, timing, call, result and outcome |
| Future provider state | Inference adapter | Shared client, configuration and resource limits; no shared mutable conversation state |

Different invocations of the same function have independent local variables. We can safely interleave them on an event loop if their dependencies respect concurrency and do not block it.

One conversation may have only one active run. A second request to that conversation is refused with HTTP 409 rather than racing the first. Different conversations can progress independently.

An engine with no per-run mutable instance state is not the same as a completely stateless application. Memory, ownership and other state remain explicitly managed elsewhere.

## 4. Async does not mean another thread

In a typical single-worker asyncio application, many tasks can share one event loop on a single thread.

- A **thread** is an operating-system execution thread.
- An asyncio **task** is a coroutine independently scheduled on an event loop.
- The **event loop** coordinates task execution, timers and asynchronous I/O.
- **await** allows a coroutine to suspend when the awaited operation is not ready. An awaitable that is already ready may return without suspending.
- A **process** has its own execution environment; an external inference server is a separate process, possibly on a different machine.

Asyncio uses cooperative multitasking. A task runs until it returns, raises, or suspends. It is not preempted by asyncio just because its Python function has been declared async.

### Experiment: observe cooperative multitasking

Save this as a temporary educational experiment, outside the production harness:

```python
import asyncio
import time


async def execute(name: str, delay: float) -> None:
    print(f"{name}: started")
    await asyncio.sleep(delay)
    print(f"{name}: completed")


async def main() -> None:
    started = time.monotonic()
    await asyncio.gather(
        execute("Task A", 5),
        execute("Task B", 2),
    )
    print(f"Elapsed: {time.monotonic() - started:.2f}s")


asyncio.run(main())
```

Output:

```text
Task A: started
Task B: started
Task B: completed
Task A: completed
Elapsed: 5.00s
```

Now predict what will happen if `await asyncio.sleep(delay)` is replaced by `time.sleep(delay)`.

Output of the blocking version:

```text
Task A: started
Task A: completed
Task B: started
Task B: completed
Elapsed: 7.01s
```

Task A finishes before Task B even starts. The blocking call holds the thread, so the event loop cannot run anything else during the sleep, and the delays add up.

This is why declaring a function async is not enough. Network operations, computations and supporting libraries must cooperate with the event loop.

Both versions were run on 27 December 2026 with the project's Python 3.12 environment. Elapsed times vary slightly between runs.

## 5. What happens when Ollama takes eight seconds?

Consider our intended deployment: Nexus on the Raspberry Pi 5 and Ollama on the Apple Silicon Mac. This is a proposed inference topology, not a validated Pi deployment.

```text
Time     Nexus event loop                      Ollama on Mac
0s       A sends HTTP request ----------------> receives request
         A awaits socket data                  processes prompt
1s       B asks the time                       evaluates context
         B executes deterministic skill
         B completes
3s       Device communication progresses        generates output
...      A still suspended                     continues processing
8s       A resumes <-------------------------- response available
         A finalizes response
```

When the network operation has no data available, the inference task suspends. The event loop waits for network readiness and can schedule other work in the meantime. It is not continuously busy-polling Ollama.

The Mac performs the expensive inference. The orchestrator is free to handle other conversations, device sessions and network activity.

This is concurrency, not a claim that one Python thread executes two Python operations simultaneously. The external inference server can perform real parallel computation on its own hardware independently of Nexus.

During the wait, the first run still owns its conversation. Waiting does not release its lease.

## 6. Streaming adds incremental results

Asynchronous execution and streaming are related but distinct:

- Async execution lets tasks progress independently while other tasks wait.
- Streaming lets producers deliver partial results rather than waiting for the entire answer.
- Agentic execution lets a model-driven loop perform multiple decisions and actions within a single run.

Our engine supports direct, ordered event streaming today:

```text
run_started -> skill_started -> skill_finished -> run_completed
```

Milestone 03 will use the same generator and NDJSON approach for model responses. A proposed sequence is:

```text
run_started
  -> inference_started
  -> response_delta
  -> response_delta
  -> inference_finished
  -> run_completed
```

A model response delta is an arbitrary text fragment, not necessarily exactly one token or word.

The planned provider adapter consumes Ollama's native HTTP stream asynchronously, normalizes provider-specific frames, and gives neutral text deltas and an explicit completion signal to the harness. The harness emits response events; the HTTP adapter serializes them; the browser renders them.

```text
Ollama --> provider adapter --> AgentEngine --> HTTP adapter --> browser
           neutral deltas      run events       NDJSON       provisional text
```

An awaited stream read may suspend the task; after a fragment arrives, the task processes it and may await another read. Yielding an event hands control back to the generator's consumer; actual suspension depends on subsequent awaited operations. This distinction prevents us from incorrectly assuming every yield is a scheduling point for other tasks.

Multiple client runs can therefore interleave, although concurrent *model generations* depend on provider capacity and admission policy. Our initial proposal allows only one model generation at a time; deterministic requests and device sessions remain independent.

### Future voice implication

After speech integration, we may be able to buffer completed sentences or appropriate phrases and pass them to TTS while the model continues to generate. This needs its own ordering, buffering, cancellation and latency design. It is not implemented or assumed in Milestone 03.

## 7. Completion is not the same as partial output

A partial streamed answer is provisional. Receiving some text does not establish that the generation succeeded.

Nexus's existing completion boundary requires the turn to be committed synchronously, the conversation released, and `run_completed` emitted with no intervening await.

Milestone 03 must retain this property. Provider completion and cleanup must finish before the commit. If generation fails, is cancelled, or terminates incompletely, it must not commit a successful turn.

A client disconnect before that boundary cancels the consuming task if the disconnect reaches Nexus. After the commit, the turn remains in memory even if the client never receives the final event. A proxy may hide a disconnect; explicit cancellation remains an outstanding future requirement.

The proposed inference deadlines must also respect async-generator boundaries: do not leave a task-scoped timeout active across outward event yields. Test cancellation, provider cleanup and failures using deterministic fixtures.

## 8. What this means for Milestone 03

The run lifecycle, conversation ownership, completion boundary and event transport carry over. The inference path itself does not exist yet:

| Already in place | Still to build |
| --- | --- |
| The runtime injects the engine's dependencies | A provider contract and implementation; the files in `inference/` are empty, and `AgentEngine` does not accept a provider |
| The router returns no match for unknown requests | An inference branch; today no match produces an `unsupported` response |
| Events are streamed in order as NDJSON | Inference and `response_delta` events, and browser code that renders partial text |
| `_limit()` applies a time limit to one awaited result | Time limits for a stream, which must not stay active across a `yield` |
| `RunContext` carries the conversation history | Context construction: turning that history into a model request |

The proposed routing:

```text
                     AgentEngine
                          |
                  deterministic router
                    /             \
              skill match      no match
                   |               |
              skill execution    inference (if enabled)
                    \             /
                     shared completion
```

The provider implements model communication, not run ownership or conversation commits. The engine defines and maintains those guarantees.

We will build this in small pieces: isolated model request, provider contract, context construction, simulated execution path, streaming, cancellation and observability, with reviews before progression.

## 9. Connection to our learning resources

- **Agent Harness Engineering course:** Section 2's six components (loop, tools, context, environment, memory, observability); Section 3's bare conversation loop; Section 5's later ReAct loop; Section 10's observability.
- **[Claude Code From Source](https://claude-code-from-source.com/):** study advanced asynchronous harness patterns, streaming and model/tool orchestration. The specific implementation details of its async engine were not reverified for this note; use it as a comparative resource, not as evidence that Nexus implements Claude Code identically.
- **Nexus:** our actual production-oriented implementation, emphasizing deterministic-first execution, independent device services, concurrency, privacy and cost control.

We adopt a pattern when it solves a real Nexus problem, not merely because another harness uses it.

## 10. Knowledge check

Try answering these before looking at the answer key.

1. Does declaring a function async create another thread?
2. Who constructs AgentEngine? Who invokes it today?
3. What happens to a waiting task while Ollama is generating?
4. Why can another conversation still execute? Why can't a second run in the same conversation?
5. Does an async generator start executing merely because it was created?
6. Is receiving the first text fragment sufficient to commit the conversation?
7. Does streamed output imply that two model generations are running in parallel?
8. What is the distinction between an asynchronous harness engine and an agentic loop?

### Answer key

1. **No.** It creates a coroutine function. Calling it returns a coroutine, which runs on the event loop's thread when awaited or scheduled as a task.
2. **`NexusRuntime` constructs it.** Only the HTTP conversation adapter invokes it in normal operation; Donkey does not.
3. **It is suspended.** It uses no CPU while it waits, and the event loop resumes it when data arrives. It still owns its conversation.
4. **Different conversations have separate leases, contexts and local variables**, so one can run while another waits. Two runs in the same conversation could each start from a history that lacks the other's turn, so the store grants one lease at a time and the second request gets HTTP 409.
5. **No.** The body starts when a consumer asks for the first event.
6. **No.** Partial text is provisional. The turn is committed only after generation has completed successfully.
7. **No.** Streaming describes how one answer is delivered. Whether two generations run in parallel depends on the provider's capacity and our admission policy, which initially allows one at a time.
8. **The asynchronous engine manages execution:** ownership, events, timeouts, cancellation and completion. An agentic loop lets a model repeatedly choose an action, see the result and decide what to do next. Nexus has the first; today a run makes one pass and executes at most one skill.

**Recap:** The runtime composes the services; FastAPI is the current conversation adapter; run ownership is established before streaming; the consumer drives async generator execution; asyncio schedules cooperative tasks on the event loop; per-run state is isolated; model inference is external; streaming is provisional until the completion boundary; and agentic iteration remains future work.

### Source anchors for our own code

All paths below refer to the Milestone 02 baseline of [Hic Svnt Nexus](https://github.com/kjpou1/hic_svnt_nexus/tree/beee3cd42e9e3b6da4f7b51cc8b36cbf404ae3f9).

- `src/hic_svnt_nexus/backend/app.py`: application factory and runtime construction.
- `src/hic_svnt_nexus/core/runtime.py`: service composition.
- `src/hic_svnt_nexus/backend/routes/conversations.py`: run dependency, HTTP streaming and event encoding.
- `src/hic_svnt_nexus/harness/engine.py`: run ownership, generator execution, timeouts and completion.
- `src/hic_svnt_nexus/harness/context.py`: request, immutable context and lease contracts.
- `src/hic_svnt_nexus/memory/conversations.py`: bounded storage and exclusive leases.
- `frontend/js/shared/api.js`: HTTP request and NDJSON consumption.
- `docs/handoffs/milestone02.md`, `docs/specifications/milestone-02-agent-harness.md`, `docs/adr/0001-http-streaming-for-conversations.md`: established design guarantees.

---

**The breakthrough:** Nexus already has the asynchronous foundation needed to coordinate intelligence: run lifecycle, ownership and event delivery. Milestone 03 extends the engine with an inference path on that foundation, rather than replacing it.
