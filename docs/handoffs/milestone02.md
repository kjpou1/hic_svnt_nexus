# Handoff: Milestone 02, agent harness and browser chat

Written 2026-12-26 for whoever starts the next milestone, person or coding agent. Read `AGENTS.md` first, then the [specification](../specifications/milestone-02-agent-harness.md), which holds the exact contracts. This document covers how the parts fit together and what the code does not make obvious.

## Where things stand

Milestone 02 is accepted. `uv run nexus serve` connects to `donkey-01` and serves a chat beside the device dashboard at <http://127.0.0.1:8000>. The chat answers the time, date and weekday through a real agent harness, without an LLM. Anything else gets an honest "can't help with that yet".

The voice terminal and the harness are **not connected**. Wake-triggered audio is still measured and discarded, as in Milestone 01. There is no speech processing, model inference, persistent memory, authentication or CI.

## How it fits together

```text
frontend/js/chat.js             page
  js/conversation.js            one message to one outcome
    js/events.js                validates run events
    js/api.js                   HTTP and NDJSON
backend/routes/conversations.py HTTP to harness types, nothing else
harness/engine.py               run lifecycle, limits, errors
  harness/router.py             text to skill call; phrase rules
  skills/registry.py            name to skill
    skills/datetime/            the skill, and its phrases separately
  memory/conversations.py       bounded, in-memory history
core/runtime.py                 builds and connects all of this
```

`devices/` was not changed in this milestone. `harness/loop.py`, `harness/policies.py`, `harness/tools/` and `inference/` are still empty.

## Properties to keep

- `harness/` imports only itself and the standard library. A test enforces this.
- A skill does not know how it was chosen. Its arguments are plain data, copied for every run.
- `open_run()` claims the conversation on entry and always releases it on exit. This is why a busy conversation gets a 409 before the response starts.
- The engine creates no tasks. The task that reads the events owns the run, and cancelling it cancels the run.
- Nothing may await between committing a turn and emitting `run_completed`.
- Cancellation of the consuming task propagates. Cancellation inside a step becomes `run_failed`.
- Run events never go through `EventBus`, which may drop events.
- The browser never resends a message by itself. A missing or invalid result is shown as unknown.

## Decisions

| Decision | Reason |
|---|---|
| HTTP streaming with NDJSON ([ADR 0001](../adr/0001-http-streaming-for-conversations.md)) | Simplest transport that supports progress and cancellation; WebSocket when audio or server-initiated messages need it |
| Second message in a busy conversation is refused | Queuing would hide ordering problems |
| Phrases must match the whole request | Avoids answering a different question, such as the time in Tokyo |
| No session IDs and no `clients/` package | Nothing uses them yet |
| History in memory only | The completion boundary relies on a synchronous commit |
| Playwright in its own dependency group | Browser tests stay out of production and the standard suite |

## Validation

- 132 standard tests, and 126 browser tests in Chromium, Firefox and WebKit. All use a simulated device. Commands are in the README.
- 13 checks on the physical `donkey-01`, all passed: [validation record](../specifications/milestone-02-validation.md). They ran at commit `9c419eb`; later commits changed only documentation.
- The raw logs of the hardware session were temporary. The record holds what was kept.

## Limitations and open items

| Item | Status |
|---|---|
| **Explicit run cancellation** | Future requirement, needed before remote access. A port forwarder can hide a disconnect, so a stopped run continues and keeps its conversation busy. |
| **Security** | No authentication, no `Host` check, no rate limits, and other websites can trigger conversation creation. Resolve before external exposure or skills that control devices; see the [specification](../specifications/milestone-02-agent-harness.md#security-concerns). |
| **Delay after the device's readiness chimes** | [Issue #3](https://github.com/kjpou1/hic_svnt_nexus/issues/3), open. Nexus's reconnect delay of up to 30 s is a likely but unconfirmed cause. A test with `max_delay = 5` was prepared but not carried out. The project default is unchanged. |
| **121-second reconnection from Milestone 01** | Cause still not established |
| **Completed does not mean delivered** | A reply lost in a disconnect cannot be fetched again. There is no endpoint for history. |
| **Persistent storage** | Requires a new design of the completion boundary |
| **Playwright is pinned to 1.64.1** | From 1.65.0 to at least 1.66.1, WebKit on macOS 26 misplaces clicks. Recheck before upgrading. |
| **Architecture documentation** | [Issue #1](https://github.com/kjpou1/hic_svnt_nexus/issues/1), open. The top-level documents in `docs/` are empty. |
| **Not tested** | Raspberry Pi, more than one physical device, phones, the Safari application, screen readers |

## For the next milestone

Its scope is not decided. Whichever direction it takes:

- **Voice pipeline:** the harness needs a transcript as text and returns text, so the engine should not have to change. Requests need a link between device and conversation, which is where a session identity may become necessary. A new wake word during a run must either cancel it or be refused.
- **Model inference:** a model can implement `Router`, or be a skill. A second step within a run needs a loop in the engine; the event contract already allows several skills per run. Streaming text needs a new event type, which the browser shows by name until it is taught more.
- **Skills with effects:** cancellation does not undo them. Settle this and the security items first.
