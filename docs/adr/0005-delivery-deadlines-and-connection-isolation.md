# ADR 0005: delivery deadlines, connection isolation and local-only activation

Status: accepted by Kenneth Pouncey, 2026-12-27, on the evidence of [EXP-008](../learning/experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md). Implemented in Milestone 03, checkpoint 03.4A, whose source code was reviewed independently on 2026-12-28.

## Context

Three requirements had to be met before the runtime may activate inference: stalled clients, exhaustion of the connection pool, and safe cancellation. The API has no authentication.

- One task executes a run and delivers its events ([ADR 0002](0002-harness-execution-architecture.md)). While it waits for the client, no code of the engine or the provider runs.
- EXP-008 reproduced the consequence: a client that did not read held its conversation, the only admission place and the connection to the service at 8 s, although `overall_timeout` was 3 s.
- An entry of HTTPX's connection pool is lost if its cleanup is interrupted. With a pool of 4, four interruptions blocked every later request.

## Decisions

### 1. Delivery has its own deadline, in the HTTP layer

| | Inference deadlines | Delivery deadline |
|---|---|---|
| Settings | `read_timeout`, `overall_timeout` of a profile | `backend.send_timeout` |
| Limits | Producing the answer | The client's acceptance of one piece of the response |
| Enforced by | The provider, while it waits for the service | `LimitedStreamingResponse`, around each ASGI `send` |

**`overall_timeout` is not a hard end-to-end limit of a run.** It is noticed only when the provider continues. A run may last longer by up to one `send_timeout`, plus cleanup.

When a delivery deadline expires, the response is abandoned and the request ends. This closes the run as a disconnect does.

**The default of 10 s is an engineering policy, not a proven optimum.** Only 1 s and 10 s were tried. With 1 s, a client that read 200 KB/s was cut off; with 10 s, it was not. At 20 KB/s, 10 s still cut off an answer that was too large for the buffers.

*Alternatives:* a background task with a queue would release the run from the client, but give up single-task ownership and need a policy for full queues. A limit in the engine cannot work, because the engine is suspended too. EXP-008 lists others. None of them was measured.

### 2. A lost delivery does not undo a commit

| The client stops accepting data | Conversation | Reported as |
|---|---|---|
| **Before the commit** | Unchanged. The provider is closed | Model call `cancelled`, run `cancelled` |
| **After the commit**, so that `run_completed` or the end of the response is not delivered | **Keeps the turn**, and was already free | Run `run_completed`, and a warning about the client |

The browser cannot tell the two apart. It shows "Result unknown", and never sends a message again by itself.

### 3. One shared client, a separate connection pool for each exchange

The runtime owns one `httpx.AsyncClient` and closes it when it stops. Its transport, `IsolatedConnections`, creates an HTTPX transport for each exchange and closes it afterwards. An interrupted cleanup is logged and costs only its own connection.

This replaces the earlier requirement to *notice exhaustion and replace the client*. Exhaustion through interrupted cleanups can no longer happen, so nothing has to be replaced while others use it.

*Cost:* connections are not reused, which took 0.3 to 0.4 ms more for each exchange on loopback. Reconsider this for a remote service with TLS.

*Alternatives:* replacing the client needs detection and tracking of active invocations. A pool without a limit would hide lost entries.

### 4. Activation is limited to this computer, for now

**This is a temporary restriction of the first integration, not a principle of the architecture.** With inference enabled, `NexusRuntime` refuses to start unless:

- the active profile uses `ollama_native`, without `api_key_env`,
- its `base_url` has a loopback host, and
- Nexus itself listens on loopback, so `--lan` is refused.

The application also accepts only local names in the `Host` header then. Otherwise a website could point its own name at this address and use the model through the browser.

Without inference, nothing changes. A Raspberry Pi that uses Ollama on another computer needs this restriction lifted; see [D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer).

### 5. Partial text stays visible, but does not count

Text that arrives before the end is a draft. `run_completed` replaces it. After a failure, a stop or a lost result, the draft stays visible in a muted colour beside the message, and is not part of the conversation.

## Consequences and limitations

- The socket of a stalled client stays open, with its unsent data, until the client goes away. ASGI offers no way to abort it.
- Clients that read very slowly may lose large answers.
- Time limits and cancellation are cooperative. They cannot stop code that blocks the event loop or keeps ignoring cancellation.
- Closing a connection does not prove that Ollama stops computing.
- `localhost` is trusted by name. Whether it resolves to this computer is not checked.
- Whoever starts the application with another server than `nexus serve` decides which address it listens on. The `Host` check still applies.

## Reconsider when

- Measurements from real clients or networks contradict the 10 s.
- A run must survive its client, for example for voice or notifications.
- A remote service makes new connections expensive.
- Authentication, `Host` checks for other names and resource protection are designed.

## Related documents

- [Milestone 03 specification, section 6.5](../specifications/milestone-03-inference.md#65-checkpoint-034a--minimal-text-integration): the exact behaviour.
- [ADR 0001](0001-http-streaming-for-conversations.md): the transport.
- [ADR 0004](0004-inference-provider-contract.md): the provider contract.
- [Teachable Moment 06](../learning/Nexus-Teachable-Moment-06-From-Model-to-Browser.md): the lessons.
