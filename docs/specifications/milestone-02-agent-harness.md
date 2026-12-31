# Milestone 02: agent harness and conversational interface

Status: **accepted** by Kenneth Pouncey on 2026-12-26, after independent review. All four steps are complete; see the [validation record](milestone-02-validation.md).

## Goal

A text request such as "What time is it?" travels from the browser through a transport-independent harness to a deterministic skill and back, without an LLM.

Out of scope: model inference, persistent memory, voice, multi-agent execution, authentication, remote access, session IDs and a `clients/` package.

## Steps

1. **Harness:** engine, router, skill registry, date/time skill, in-memory conversations.
2. **API:** conversation endpoints, runtime wiring, timezone and limits in the configuration.
3. **Browser chat:** input, conversation, progress, stop and errors, beside the device dashboard.
4. **Validation:** disconnects over real sockets, and `donkey-01` unaffected during chat.

## Harness contract

### Boundaries

- `harness/` imports only itself and the standard library. It defines the protocols `Router`, `Skill`, `SkillLookup`, `ConversationStore` and `ConversationLease`.
- `skills/` and `memory/` implement them. A skill receives arguments and a context, and does not know how it was chosen.
- The engine gives each run its own deep copy of the skill arguments, so that a skill cannot change those of another run. Arguments must be plain data.
- A run makes a single pass: route, execute at most one skill, respond.

### Identity

- The store issues conversation IDs and the engine issues run IDs.
- The transport adapter supplies the client ID.
- The user is always `local`. Clients must not be able to choose a user before authentication exists.

### Ownership

- One run owns a conversation at a time. A second request is refused, not queued. Different conversations run concurrently.
- `AgentEngine.open_run()` is an async context manager. Entering it validates the request and claims the conversation, before any event is produced. Leaving it releases the claim, whether or not events were consumed.
- The engine creates no tasks. The run executes in the task that consumes its events, and cancelling that task cancels the run. Only that task may leave the context.

### Cancellation

| What happened | Result |
|---|---|
| The task consuming the run was cancelled | `CancelledError` propagates; no terminal event |
| An operation inside the router or skill was cancelled | `run_failed` with `internal_error` or `skill_failed` |
| The engine's time limit for a step expired | `run_failed` with `timeout` |

In every case the conversation is released and its history is unchanged.

A `CancelledError` does not say who caused it. The engine asks the consuming task whether it has a cancellation request (`Task.cancelling()`). If it has, cancellation propagates, even if something inside the step was cancelled too. A consumer that catches its own cancellation and goes on to use the engine must therefore call `Task.uncancel()`.

### Events

| Event | Fields besides `run_id` and `type` |
|---|---|
| `run_started` | `conversation_id` |
| `skill_started` | `skill` |
| `skill_finished` | `skill`, `seconds` |
| `run_completed` | `response`: `text`, `outcome`, `skill`; since checkpoint 04.3 also `language`, if the skill reports one |
| `run_failed` | `code`, `message` |

```text
answered:     run_started, skill_started, skill_finished, run_completed
unsupported:  run_started, run_completed
failed:       run_started, [skill_started], run_failed
cancelled:    any prefix, without a terminal event (consuming task only)
```

- A consumer that reads a run to its end receives exactly one terminal event, last. More skill events per run may occur in future.
- `outcome` is `answered` or `unsupported`. An unsupported request is a completed run, not a failure.
- `code` is `skill_failed`, `timeout` or `internal_error`. Since Milestone 06 also `routing_failed`, if a router could not decide. Messages are safe to display; details are only logged.
- Run events are results. They go directly to the consumer, in order, and are never dropped. The runtime's `EventBus` is for telemetry and may drop events, so it must not carry them.

### Completion boundary

A run completes when its turn is committed to the conversation. The engine then, without awaiting:

1. commits the turn (user message and reply together);
2. releases the conversation;
3. emits `run_completed`.

Therefore:

- Cancellation before the commit saves nothing.
- Disconnection after the commit keeps the turn, even if the client never received `run_completed`. Completion does not mean delivery.
- `run_completed` is never emitted for a turn that was not committed. If the commit fails, the run ends with `run_failed`.
- A client may send its next message as soon as it receives a terminal event.
- A skill's external effects are not undone by cancellation. This matters once skills change something.

The commit is synchronous. A persistent store would need to await, which requires revisiting this boundary.

### Limits

| Limit | Default |
|---|---|
| Message length | 4,000 characters |
| Time per step (routing, skill) | 30 s |
| Turns kept per conversation | 50 |
| Conversations kept | 100 |

These are settings in the `[assistant]` section of the configuration. The least recently used idle conversation is discarded first. If all are in use, no new one can be created. Time limits rely on cancellation, so a skill that blocks the event loop or suppresses cancellation cannot be stopped.

## Date/time skill

- Answers the current time, date or weekday in a timezone given at construction; Nexus uses `assistant.timezone`, `Europe/Luxembourg` by default.
- Understands English phrases only. A phrase must match the whole request, so "What time is it in Tokyo?" is unsupported rather than answered with local time.

## API

| Request | Result |
|---|---|
| `POST /api/conversations` | 201 with `{"id": …}`; 503 if all conversations are in use |
| `POST /api/conversations/{id}/messages` with `{"text": …}` | 200 with a stream of events, one JSON object per line |

Closing the request cancels the run. On shutdown, Nexus waits up to five seconds for open requests and then cancels them, so that a slow skill cannot hold up the process. The client of a cancelled request sees its connection close without a terminal event.

The client ID is `http` for every caller, because nothing distinguishes them yet.

Refusals before streaming: 404 for an unknown conversation, 409 for a busy one, 422 for an invalid message. `detail` is a string, except when the body has the wrong structure; it is then FastAPI's list of errors. See [ADR 0001](../adr/0001-http-streaming-for-conversations.md).

## Browser chat

`js/shared/api.js` handles HTTP and NDJSON, `js/chat/events.js` validates run events, `js/chat/conversation.js` turns a run into one outcome, and `js/chat/chat.js` updates the page. Skill names are displayed as received; no code depends on which skills or phrases exist. Unknown event types are shown by name.

| Outcome | Shown when | Message text |
|---|---|---|
| Answered | `run_completed`, `answered` | |
| Not supported | `run_completed`, `unsupported` | |
| Failed | `run_failed` | |
| Stopped | The user pressed Stop before a terminal event arrived | |
| Not accepted | The conversation could not be created, or the message got a 404, 409 or 422 | Returned to the input |
| Result unknown | The message was submitted, but the stream broke, ended early or was invalid, the network failed, or Nexus or a proxy answered with any other error status | Not returned |

- An event is invalid if required fields are missing, a completed run has an unrecognized outcome, the run or conversation ID does not match, or `run_started` is not first. Nothing after an invalid event is shown.
- The browser never sends a message again by itself. After a 404 it forgets the conversation, and the next message starts a new one.
- Stopping aborts the request. This cancels the run only if the disconnect reaches Nexus. An intermediary that keeps its own connection open, as observed with VS Code's port forwarding, lets the run continue and keeps the conversation busy. If the run completed at the same moment, its turn stays in the history, and the page says that this is possible. A message sent immediately after stopping may be refused as busy, until Nexus notices the disconnect.
- `tests/frontend/` covers this behavior in Chromium, Firefox and WebKit, separately from the standard test suite; see the README.
- One message runs at a time per page. Reloading the page cancels a running message and starts a new conversation.

## Future requirements

- **Explicit run cancellation.** A client must be able to cancel a run with a request of its own, because an intermediary can hide a disconnect from Nexus. Needed before remote access. It is not part of Milestone 02 and does not block it.

## Security concerns

These are open. They must be resolved before Nexus is exposed outside the home network or gains skills that control devices.

| Concern | Current exposure |
|---|---|
| **Unauthenticated LAN access** | With `--lan`, anyone on the network can use the whole API. By default Nexus listens on loopback only. |
| **Cross-origin conversation creation** | `POST /api/conversations` has no body, so browsers let any website send it without asking first. The website cannot read the reply, but repeated requests push idle conversations out of the store. Messages are not affected: they require a JSON content type, which browsers do not send across origins without permission, and Nexus grants none. |
| **Resource exhaustion** | Neither the request rate nor the number of concurrent runs is limited. The store is bounded, but any caller can fill it. |
| **Host header and DNS rebinding** | The `Host` header is not checked. A website that points its own name at Nexus's address may be treated by the browser as the same origin and gain full access, even on loopback. This has not been tested. |
