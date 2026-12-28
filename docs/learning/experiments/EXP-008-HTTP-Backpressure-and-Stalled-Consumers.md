# EXP-008 — HTTP Backpressure and Stalled Consumers

- **Date:** 2026-12-27
- **Checkpoint:** Milestone 03, 03.4A (minimal text integration), design phase
- **Status:** Problem reproduced and candidates measured. Sections 1 to 10 are the record of the investigation and were written before the decision. **Kenneth approved the proposal of [section 8](#8-proposed-solution) on 2026-12-27; it is recorded in [ADR 0005](../../adr/0005-delivery-deadlines-and-connection-isolation.md).** [Section 11](#11-repetition-with-the-integrated-engine) repeats the experiment with the implementation.
- **Operator and analysis:** Claude, on Kenneth's MacBook. Ollama was not contacted.
- **Revision:** `07f13e69353441eb63088d310c6a0f8ae52db780`, with `src/` unchanged. `reproduce.py` belongs to this revision: it replaces parts of the route that have changed since
- **Evidence:** [`reproduce.py`](EXP-008/reproduce.py), its [terminal output](EXP-008/terminal-evidence.txt), and the [scripts of the first exploration](EXP-008/original-scripts.txt)

## 1. Research question

> What happens to a run, and to what it holds, when a connected client stops reading a streamed answer?

The [specification](../../specifications/milestone-03-inference.md#7-later-design-constraints--not-yet-detailed-contracts) requires reproducing this over a real connection before a solution is selected. It was known from reading the code only. Two related requirements before activation were examined too: exhaustion of the connection pool, and safe cancellation.

## 2. Setup

### What was real

| Component | In the experiment |
|---|---|
| Client | Plain TCP socket that reads only when told to; not a browser |
| Uvicorn, Starlette, FastAPI, conversation route and store, `NexusRuntime` | Real |
| Engine | **Prototype.** `AgentEngine` has no inference branch yet. The prototype claims, commits and releases conversations in the same way |
| `OllamaProvider`, HTTPX, httpcore | Real |
| Ollama | Scripted server on loopback |

### Who executes what

```text
Ollama --> HTTPX --> OllamaProvider --> engine --> route --> Uvicorn --> client
           |<---- one task pulls each piece through ---->|   buffers
```

One task executes the run. It asks the provider for a piece of text, sends it, and only then asks for the next. No component works ahead, so a client that does not read eventually stops the whole chain. This is **backpressure**. It protects memory, but whoever waits keeps what they hold.

### Repeating it

From the repository root, without any `NEXUS_*` variable set, because the script builds default `Settings`:

```sh
uv run --frozen python docs/learning/experiments/EXP-008/reproduce.py --loop asyncio
uv run --frozen python docs/learning/experiments/EXP-008/reproduce.py --loop uvloop
```

Each takes a few minutes. `nexus serve` lets Uvicorn choose the loop, which is uvloop where it is installed, as here. The first exploration used asyncio's loop only.

| Setting | Value |
|---|---|
| Versions | Python 3.12.1, Uvicorn 0.58.0, Starlette 1.11.2, FastAPI 0.168.5, HTTPX 0.29.0, httpcore 1.0.9, AnyIO 4.16.0, uvloop 0.24.0 |
| System | macOS 26.6.2, arm64; TCP send and receive space 128 KiB, growing automatically to 4 MiB at most |
| Provider | One place; `overall_timeout` 3 s and `cleanup_timeout` 1 s for the stall |
| Events | One delta for each record, about 87 bytes |

## 3. The stall

The deadline of the invocation was 3 s:

| Resource | 1 s | 2 s | 4 s | 8 s |
|---|---|---|---|---|
| Conversation | held | held | **held** | **held** |
| Admission place (1 of 1) | taken | taken | **taken** | **taken** |
| Connection to Ollama | open | open | **open** | **open** |
| Server task | 1 | 1 | 1 | 1 |
| Deltas sent (uvloop) | 6700 | 6700 | 6700 | 6700 |

- Another message to the same conversation got HTTP 409.
- Another conversation got `busy`: **one stalled client blocked inference for everyone.**
- When the client read again after 8 s, the run ended at once with `timeout`. The deadline had long passed, but nobody had looked.
- When the client closed its connection instead, everything was released.

Observation ended at 8 s. That the stall has no limit follows from the code: nothing on this path has a timer.

**It is easy to miss.** Between 6000 and 8000 unread deltas, or about 520 to 700 KB of events, had to accumulate first. An answer of 1000 deltas, about 87 KB, completed although nobody read it. The amount depends on the system and its settings.

## 4. Execution deadlines and delivery deadlines

`overall_timeout` worked as designed and still did not help, because it answers a different question.

| | Execution deadline | Delivery deadline |
|---|---|---|
| **Question** | How long may it take to *produce* the answer? | How long may the client take to *accept* the next piece? |
| **Waits for** | The model service | The client |
| **Enforced by** | The provider, while it waits for Ollama | Whoever sends to the client: the HTTP layer |
| **Exists today** | Yes: `read_timeout`, `overall_timeout` | **No** |
| **When it expires** | The service was too slow; the client can be told | The client is not reading, so it probably cannot be told |

The provider is an async generator. After it yields a piece, it is suspended until someone asks for the next one. Its clock goes on, but no code runs that could look at it. In a stall, the task waits in Uvicorn's `send()`, far outside the provider. A shorter `overall_timeout` would change nothing.

The provider could not simply keep a timer running across the `yield` either. That timer would interrupt whatever the *consumer* is doing, which is why the [contract](../../specifications/milestone-03-inference.md#what-a-provider-must-do) forbids it.

> A deadline protects only the waiting it surrounds. Each side that can be waited for needs a limit of its own, held by the code that waits there.

## 5. Solutions investigated: stalled consumers

Both variants put a time limit around each ASGI `send` in the response. They differ in what happens at the limit.

| With a limit of 1 s | Raise the `TimeoutError` | Log and return |
|---|---|---|
| Conversation, place and connection to Ollama released | Yes, about 1.2 s after the request | Yes, about 1.2 s after the request |
| Turns committed | 0 | 0 |
| Client's socket in Uvicorn | **Still open** | **Still open** |
| Server log | Full traceback, as for a defect | One line from Uvicorn |
| Shutdown with the client still connected (grace period 1 s) | About 1.15 s | About 1.15 s |

### Slow is not stalled

A limit must not punish clients that read slowly but steadily. Results for uvloop; asyncio's loop led to the same outcomes:

| Client reads | Send limit | `overall_timeout` | Answer | Conversation free after | Client saw |
|---|---:|---:|---|---:|---|
| 600 KB/s | 1 s | 60 s | 20,000 deltas | 1.7 s | Complete answer |
| 200 KB/s | 1 s | 3 s | Endless | 1.3 s | **Cut off** |
| 200 KB/s | 10 s | 3 s | Endless | 3.0 s | `timeout` |
| 200 KB/s | 10 s | 60 s | 20,000 deltas | 5.8 s | Complete answer |
| 20 KB/s | 1 s | 3 s | Endless | 1.2 s | **Cut off** |
| 20 KB/s | 10 s | 3 s | Endless | 11.6 s | **Cut off** |
| 20 KB/s | 1 s | 60 s | 1024 deltas | 0.03 s | Complete answer |

- **1 s is too short.** It cut off a client that read 200 KB every second. The first exploration had tested 600 KB/s only, and suggested that slow clients were safe in general. That was wrong.
- **10 s was enough at 200 KB/s**, and the execution deadline then ended the endless answer as it should.
- **10 s still cuts off a very slow client**, if the answer is large enough to fill the buffers.
- **An answer of ordinary size is not affected.** With 1024 deltas, everything fitted into the buffers, and the run was over long before the client had read it.

A likely reason, not verified: buffers empty in large steps, so a steady reader can look idle from the sending side for more than a second.

## 6. Solutions investigated: connection pool

### Ordinary disconnects are harmless

After 150 disconnects each, while text arrived, while Ollama was silent and before its headers, a pool limited to 4 connections had no entry left. All conversations and places were free.

### Interrupted cleanup is not

Here, closing the response was deliberately interrupted by a cancellation, 50 times:

| | Succeeded until the interruption | Failed with `timeout` | Connections left open |
|---|---:|---:|---:|
| One pool of 4 | 4 | **46** | 4 |
| A separate pool for each exchange | 50 | 0 | 0 |

The second variant is one shared `httpx.AsyncClient` with a transport of our own, which creates a new HTTPX transport for each request and closes it afterwards. An interrupted cleanup can then lose only its own pool.

| Cost, sequential exchanges on loopback | asyncio | uvloop |
|---|---:|---:|
| One pool, connection reused | 0.68 ms | 0.59 ms |
| Separate pools, one TLS context | 1.09 ms | 0.89 ms |
| Separate pools, a TLS context each | 10.66 ms | 10.27 ms |

The additional 0.3 to 0.4 ms is small beside an answer of the model, which took hundreds of milliseconds in [EXP-007](EXP-007-Cancellation-and-Timeout-Recovery.md). The TLS context must be shared.

## 7. Alternatives not investigated

**None of these was built or measured.** The remarks are reasoning, not results.

| Alternative | Remark |
|---|---|
| Run in a background task, with a queue to the client | The run no longer waits for the client, but a full queue needs a policy. Gives up the rule that one task owns a run ([ADR 0002](../../adr/0002-harness-execution-architecture.md)) |
| A watchdog task that cancels stalled runs | Adds a second owner, and must tell a slow model from a slow client |
| Limit in the engine instead of the HTTP layer | The engine is suspended while the client is slow, like the provider |
| Minimum transfer rate instead of a limit for each send | Would treat slow, steady clients more fairly; needs more state |
| Combining several deltas into one event | Fewer bytes, so stalls become rarer but not limited |
| Smaller buffers, or TCP keepalive | Smaller buffers only show the stall sooner. Keepalive finds dead machines, not programs that do not read |
| WebSocket or Server-Sent Events | The same backpressure applies |
| Noticing an exhausted pool and replacing the client | What the specification describes now. Needs detection, and tracking of active invocations |
| A pool without a limit | Hides the lost entries instead of removing them |

## 8. Proposed solution

*When this section was written, the proposal was not approved.* Proposed for the design of 03.4A:

1. **A delivery deadline in the HTTP layer:** a limit for each `send`, configurable, **10 s** by default. At the limit, the run is cancelled, nothing is committed and a warning is logged, without a traceback.
2. **A separate connection pool for each exchange** below one shared client that the runtime owns, with one TLS context.

| Reason | Evidence |
|---|---|
| Releases everything that affects others | Section 5 |
| Keeps one task as the owner of a run, and adds no queue | By design |
| Execution and delivery deadlines complement each other | Section 5: at 200 KB/s with 10 s, the execution deadline decided |
| Losing a pool entry cannot harm other requests | Section 6 |

The second point differs from the specification, which asks to notice exhaustion and replace the client. Approval would have to include that change.

## 9. Limitations

- **The client's socket stays open** in Uvicorn after the limit, with its unsent data, until the client goes away. ASGI offers no way to abort it. Many such clients could accumulate.
- **10 s is a judgement, not an optimum.** Only 1 s and 10 s were tried, at three reading rates.
- With the limit, a stalled run can last longer than `overall_timeout`: 11.6 s with a deadline of 3 s was observed at 20 KB/s.
- The engine was a prototype. The results must be repeated with the real one.
- No browser, proxy, Wi-Fi or remote client was used, and only one computer. On a Raspberry Pi with Linux, buffers will differ.
- How the buffered data was divided between Uvicorn and the system was not measured.
- The interrupted cleanups were forced. How often they happen in practice is unknown.
- Code that blocks the event loop, or keeps ignoring cancellation, remains out of reach of any time limit.

## 10. Regression tests

*Written before the implementation. The tests now exist in `tests/integration/test_inference_api.py` and `test_inference_client.py`.* If the proposal is approved, these belong to its implementation. None exists yet.

| Test, over a local socket with the real engine and a stub service | Must show |
|---|---|
| Client stops reading | Conversation, place and upstream connection are released after the send limit; nothing is committed; another conversation gets an answer |
| Client reads slowly but steadily | Complete answer, committed once |
| Client disconnects repeatedly, in each phase | Nothing is left behind |
| Cleanup is interrupted beside an active invocation | The active one finishes, and later requests succeed |
| Shutdown with a stalled client | Ends within the grace period |

- **Force the stall by volume:** send far more than the buffers hold, and never rely on a fixed number of deltas.
- **Use a short configured limit**, and wait for a state to be reached instead of sleeping.
- **Do not assert exact times.** Check that resources are released within a generous bound.
- `test_interrupted_cleanups_can_use_up_the_client` keeps documenting how a plain HTTPX client behaves.

## 11. Repetition with the integrated engine

Added on 2026-12-27, after the approval. [`reproduce_integrated.py`](EXP-008/reproduce_integrated.py) uses the application as implemented, with the real `AgentEngine`, runtime, shared client and limited response. Only Ollama is scripted. The [output](EXP-008/terminal-evidence-integrated.txt) is complete.

```sh
PYTHONPATH=tests uv run --frozen python docs/learning/experiments/EXP-008/reproduce_integrated.py --loop uvloop
```

**A client that stops reading**, with `overall_timeout` 3 s, on uvloop:

| | `send_timeout` practically unlimited | `send_timeout` 10 s |
|---|---|---|
| Conversation, place and connection at 8 s | Held | Held |
| Another conversation at 8 s: model, skill | `model_busy`, answered | `model_busy`, answered |
| Released | Only by the shutdown | After **10.23 s** |
| Of this, spent on delivery (`delivery_s`) | – | 10.06 s |
| Turns committed | 0 | 0 |
| Next message to the same conversation | – | Answered |

The first column shows that the integration has the same problem as the prototype, and that the delivery deadline is what solves it. Both columns confirm that `overall_timeout` does not end such a run.

**Before and after the commit.** When the client accepted the answer's text but not the last event, the conversation was already free and kept its turn, before and after the delivery was given up. In the stall above, nothing was committed.

**Clients that read slowly**, with 10 s, on uvloop:

| Client reads | Answer | `overall_timeout` | Conversation free after | Client saw | Turns |
|---|---|---:|---:|---|---:|
| 200 KB/s | 20,000 deltas | 60 s | 4.5 s | Complete answer | 1 |
| 200 KB/s | Endless | 3 s | 3.0 s | `run_failed` | 0 |
| 20 KB/s | Endless | 3 s | 11.6 s | **Cut off** | 0 |
| 20 KB/s | 1024 deltas | 60 s | 0.04 s | Complete answer | 1 |

**Connections.** After 150 disconnects, and after 50 interrupted cleanups with room for one connection in each pool, nothing was held, and the next request succeeded.

asyncio's loop led to the same outcomes. In two places, its output still shows a connection to Ollama directly after the release: the scripted server had not yet noticed that it was closed. The connection was gone at the next look, or before the shutdown at the latest.

"Deltas" are pieces of text, not tokens. The limitations of [section 9](#9-limitations) remain, except that the engine is no longer a prototype.
