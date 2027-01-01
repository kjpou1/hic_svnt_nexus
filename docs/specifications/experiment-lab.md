# Experiment Lab

**Status:** specification, 2026-12-28, **approved** after independent architectural review of `a42ed2d`, with the clarifications that this version includes. Kenneth decided that the Lab becomes a permanent part of the frontend, beginning with checkpoint 04.1 of [Milestone 04](milestone-04-voice.md).
**Code baseline:** `c06b9c4`. Statements marked **[code]** were read there. **[measured]** refers to EXP-010, which ran on the physical Donkey on 2026-12-28 and is recorded in [its document](../learning/experiments/EXP-010-Device-Audio.md).

## 1. Goal

A place to try parts of Nexus one at a time, and to see what really happens: first the device, later speech services and voice.

It is for engineering and learning. It is **not** part of answering a request, and nothing in production depends on it.

**This document specifies checkpoint 04.1 only.** Later checkpoints add their own section when they are designed:

| Checkpoint | Adds |
|---|---|
| **04.1** | Connection, capture, playback, interruption, acknowledgement and recovery of a device |
| 04.2 | STT and TTS on their own, with their times. [Specified there](milestone-04-speech-services.md#7-experiments-in-the-lab); implemented in 04.2b, accepted on 2026-12-29 |
| 04.3 | Speech detection, endpointing, live recognition and spoken sentences. [Specified there](milestone-04-conversation.md#6-lab-experiments); the first three are implemented and await their review |
| [D10](../roadmap/deferred-work.md#d10-second-speech-detector-and-comparison) | WebRTC against Silero, also on the Raspberry Pi |

**Not included:** a registry or plugins for experiments, a language to describe them, stored results, schedules, comparisons between runs, several experiments on one device, and sending audio to the browser.

## 2. What exists today [code]

| Part | Relevant fact | Consequence |
|---|---|---|
| `WyomingSession` | The only owner of a device's connection. The Donkey serves one client at a time | The Lab must work **through** the session, never beside it |
| `NexusRuntime`, `DeviceManager` | One session for each device, supervised, without knowledge of HTTP | They can lend a device to the Lab |
| `POST …/messages` | A run is an async generator, streamed as JSON lines. Closing the request cancels it ([ADR 0001](../adr/0001-http-streaming-for-conversations.md)) | The same pattern fits an experiment. No WebSocket, no background jobs |
| `LimitedStreamingResponse` | Ends a response that nobody reads | Reused |
| `require_this_computer` of the Activity route | Refuses other computers and foreign host names | Reused |
| Frontend | One page, views selected by the address, modules for each view, shared helpers, styles for panels and toolbars | A fourth view, no new technique |

## 3. Design

```text
 Browser: Lab view ── POST, JSON lines ──> backend/routes/lab.py ──┐
                                                                   ├──> lab/device.py ──> DeviceManager.borrow()
 Terminal: scripts/device_lab.py ──────────────────────────────────┘     experiments           │
                                                                                          WyomingSession ──> Donkey
```

| Part | Responsibility | Must not |
|---|---|---|
| `lab/device.py` | The experiments: steps, measurements and checks, as async generators of events | Know HTTP, the terminal, Wyoming or the harness |
| `devices/` | Lends a device, and offers the few operations of section 4 | Know the Lab |
| `backend/routes/lab.py` | Access, validation, streaming | Contain steps of an experiment |
| `scripts/device_lab.py` | The same experiments from the terminal, for headless use and reproducible evidence | Contain steps of an experiment |
| `frontend/js/lab/` | Shows events, and asks the person for actions | Judge results or measure times |

- **New package `src/hic_svnt_nexus/lab/`.** It may import `devices/`, and later `voice/` and the speech adapters. It never imports `harness/`, and only the backend route and scripts import it. Tests enforce both.
- An experiment gets a device that was already borrowed. It neither claims nor releases it.
- An experiment is an ordinary function. The route and the script list the five of them explicitly. **There is no common base class,** because the only thing they share is that they yield events.
- The task that reads the events owns the experiment, as for a run. Nothing continues after it.

## 4. Shared interface and ownership

### Borrowing a device

```python
class BorrowedDevice(Protocol):
    """One device, exclusively, for a limited time."""

    async def ready(self) -> None: ...  # until the renewed connection can be used
    async def next_request(self) -> VoiceRequest: ...  # after a wake word
    async def play(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult: ...
    async def reconnect(self) -> None: ...  # drops the connection, then as ready()
    def messages(self) -> list[DeviceMessage]: ...  # those since the last call


# DeviceManager
def borrow(self, device_id: str, seconds: float) -> AbstractContextManager[BorrowedDevice]: ...
```

`VoiceRequest` and `PlaybackResult` are those of the Milestone 04 specification. Experiments therefore test the code that conversations will use, and not a copy.

**Entering and leaving are synchronous.** Entering either claims the device at once or refuses. Leaving gives it back without waiting for anything, so no cancellation can interrupt it. Everything that takes time belongs to the session.

### Who owns what

| | Owner | Ends |
|---|---|---|
| The connection | The supervised session of the device, always | When Nexus stops |
| The loan: who receives voice requests | The session. The experiment only holds a handle | By release, at the deadline, or with the connection |
| **Recovery after a loan** | **The session, independently of the experiment.** It goes on if the experiment was cancelled, its task is gone, or its client never comes back | When the device is ready |

| Situation | Rule |
|---|---|
| Nobody borrowed the device | As today: requests end after `capture_limit`. From 04.3 on, with voice enabled, the voice pipeline receives them |
| Start | The device is claimed. The session then renews its connection, with the [recovery boundary](milestone-04-voice.md#the-recovery-boundary), so an experiment always begins in a known state |
| Meanwhile | Wake words go to the experiment only. `GET /api/devices` gets a field `borrowed`, so that every page can show it |
| **After the release** | **The device is not available yet.** It is reported as reconnecting until the session has renewed the connection and passed the boundary. Until then, new experiments are refused with `device_unavailable`, and no voice turn can start, because the device was not allowed to make requests |
| A second experiment, or a request or voice turn is active | Refused with `device_busy`. Nothing waits, and nothing is interrupted |
| The device is offline or recovering | Refused with `device_unavailable` |
| The connection is lost, or breaks its protocol | The loan ends, and the experiment fails. The session recovers as always |

- With no experiment, a device sees **exactly the messages it sees today.** That is why the connection is renewed twice instead of preparing every connection for experiments. It costs about a second each time.
- `play` without a wake word exists only here. The device accepts it [measured], and most experiments then need nobody in the room. If a wake word comes at the same moment, the rules of [section 7](milestone-04-voice.md#7-playback-and-its-acknowledgement) end the connection, and the experiment fails.
- From 04.2 on, experiments with speech services use the same adapters, and so the same places. An experiment and a conversation can then refuse each other with `busy`.

### Deadlines

**The three minutes cover the whole loan,** from the claim to the release, with everything in between: renewing the connection, waiting for a person, and waiting for a client that reads slowly or not at all.

An experiment cannot enforce this itself. While a client does not accept an event, the experiment is suspended, and none of its code runs. **So the session holds the clock:** at the deadline it ends the loan and begins the recovery, whatever the experiment, its task or its client are doing. If the experiment continues later, each operation fails, and it reports `timeout`.

| | Limit | Enforced by |
|---|---|---|
| Whole loan | 3 minutes | The session |
| Waiting for a wake word | 30 s | The experiment |
| Sound | 0.2 to 60 s | The experiment |
| Acceptance of one event by the client | `send_timeout`, 10 s | The response (04.1b) |

**Recovery has its own limits,** and does not count towards those of an experiment that has ended:

| | Limit |
|---|---|
| Connecting, and identifying the device | `connect_timeout` each, 5 s |
| The boundary | 65 s |
| Between attempts | The configured delays, up to 30 s |

Each attempt is bounded, and the attempts go on, because a device may be switched off for days. Their number is not limited, but a device that has not recovered stays unavailable and shows why.

A client that reads slowly may receive the rest of its events after the deadline. It then holds a response, but no longer a device.

### Messages

The session keeps the messages of the device for the experiment, with the time at which each was sent or received.

- **The buffer is bounded:** 256 entries. Consecutive pieces of audio are one entry with their number and size, so an entry never grows with the length of a sound.
- If it is full, because the experiment is suspended, the loan ends with `too_many_messages`. Messages are never dropped unnoticed, since a measurement with gaps would be wrong.

### Release on every path

| The experiment ends by | Released |
|---|---|
| Passing, or failing a check | At once |
| **Cancellation before its first event** | At once. The claim is held by the request and not by the experiment, see [section 6](#6-http-interface) |
| *Stop*, a closed page or a lost browser connection | When the server notices; at the latest at the deadline |
| A client that stops reading | After `send_timeout`; at the latest at the deadline |
| **A client that reads slowly, but never too slowly for `send_timeout`** | At the deadline |
| Nobody saying the wake word | At once |
| Loss of the device, or a crash of its session | At once |
| A defect in the experiment | At once. The error is logged |
| Graceful shutdown | Before the device sessions end |
| **Forced termination of the process** | **Not at all: no code runs.** The operating system closes the connection. Nothing is left behind in Nexus, because loans are never stored, and the boundary of the next connection for voice handles sound that is still playing |

The end of a loan also ends its voice requests. **Nothing that is still waiting to be sent is written afterwards;** what was already written stays, and the recovery deals with it.

"Released" never means "available": that follows only after a successful recovery.

### Two programs

The terminal and a running Nexus cannot both reach the Donkey. The script creates its own `DeviceManager` with this one device, and works **only while Nexus is stopped.** Otherwise it ends with the existing message that the device may be serving another client. While Nexus runs, the Lab view is the way.

## 5. Experiments of 04.1

| Experiment | Steps | Reports | Wake word |
|---|---|---|---|
| **Connection** | Renews the connection, waits for three heartbeats | Time to connect, to identify and until ready; round trip of each heartbeat | No |
| **Playback** | Plays a tone or silence of a chosen length | Time to send; result (`played`, `cut`, `unconfirmed`); acknowledgement relative to the end; heartbeats meanwhile | No |
| **Capture** | Receives 5 s, closes the microphone, waits 1 s, ends quietly | Format, length, largest gap between the arrivals of pieces, loudness, pieces after closing | Once |
| **Interruption** | Plays 15 s, and asks for the wake word meanwhile | Whether the reply was `cut`; time from the acknowledgement to the new request | Twice |
| **Recovery** | Plays 6 s, drops the connection after 1 s, waits for the boundary, plays 1 s | Acknowledgements seen, duration of the boundary, result of the next sound | No |

- **An interrupted reply is a valid result, and a contradiction is an error.** `cut` means that the open playback was acknowledged early, as after a wake word. An acknowledgement without an open playback, a missing one, or a new request before it contradicts the protocol: the experiment ends with `out_of_step`, and never with `cut` or `played`.
- Tones are quiet (-30 dBFS). Their loudness still depends on the volume of the device.
- **A result is only reported after the sound would have ended,** and one more second. Until then, a stale or repeated acknowledgement cannot be told from an interruption.
- **Acknowledged is not heard.** `played` says that the device processed the end of the audio. Results and checks therefore speak of acknowledgement only. The page asks the person to listen, says that Nexus cannot know, and records no answer.
- **Not in the Lab:** losing the connection *before* `audio-stop`, and repeated or stale acknowledgements. Provoking them would need switches for faults in production code. The simulated device covers them in automated tests, and the script of EXP-010 on the real one. That script speaks Wyoming directly and on purpose, because it examines the device and not Nexus.

### Events

One JSON object per line. Times are seconds since the start, taken when something happened, and not when it was delivered.

| `type` | Content |
|---|---|
| `experiment_started` | Name, device, settings, start time, version of Nexus and of the device |
| `action_needed` | What the person has to do: `say_wake_word` or `listen` |
| `device_message` | Direction, type of the message, time. Pieces of audio are summed up, not listed |
| `measurement` | Name, value, unit |
| `check` | Name, and whether it passed |
| `experiment_finished` | `passed`, `failed` or `error`, and a fixed code: `no_wake_word`, `timeout`, `connection_lost`, `out_of_step`, `too_many_messages`, `unexpected_request`, `no_audio` (the microphone sent nothing for 1.5 s), `device_stopped` or `internal_error`. Always the last |

A stream without `experiment_finished` has an unknown result, and the page says so.

## 6. HTTP interface

`POST /api/lab/devices/{device_id}/{experiment}` with a JSON object for the settings, such as `{"seconds": 3, "sound": "tone"}` for playback. The answer is a stream of events (`application/x-ndjson`).

| Status | When |
|---|---|
| 200 | The device was borrowed, and the experiment has begun |
| 403 | Not requested from the computer that runs Nexus |
| 404 | Unknown device or experiment |
| 409 | `device_busy` or `device_unavailable` |
| 415 | The content type is not `application/json`, or is missing |
| 422 | Settings that are not valid JSON, unknown or out of range |


### Admission

The device is claimed **before the status 200 is sent,** with the pattern of the [conversation route](../adr/0001-http-streaming-for-conversations.md): a dependency with `yield` holds the loan for the lifetime of the request, and the response only streams.

1. Access, content type and settings are checked. No device is involved yet.
2. The dependency enters `borrow()`. A refusal is an ordinary 404 or 409.
3. The response begins, and the experiment runs. Renewing the connection is its first step, so it does not delay the status.
4. However the request ends, the dependency leaves `borrow()`. This includes a cancellation after step 2 and before the first event, when the experiment has never begun and could not clean up anything.

### Access

- **Local access only,** by the check of the Activity route: the client has a loopback address, and the `Host` header names this computer.
- **Other websites cannot start an experiment:**
  - The content type must be `application/json`. A page of another origin can send that only after asking for permission (CORS preflight), which Nexus never grants. FastAPI refuses other types today, with 422, and accepts variants such as `application/vnd.x+json`. The route checks the header itself, so that the protection neither depends on that default nor looks like an error in the settings.
  - If the browser sends an `Origin`, it must be the address of Nexus. `Sec-Fetch-Site: cross-site` is refused too. Requests without these headers, such as from `curl`, are allowed: they do not come from a website.
- This is a limit of the initial development, and not the final design; see the next section.

### Remote access from workstations

**Requirement by Kenneth: once Nexus is deployed on the Raspberry Pi, authorized browsers on our workstations must be able to use the Lab.** Loopback-only access does not fulfil this. It is acceptable only while Nexus runs on the computer of the person who uses it.

| | |
|---|---|
| **Prepared now** | All processing is in the backend, and the browser only starts, shows and stops. The page uses relative addresses. Who may use the Lab is decided in one dependency of its route, so that authorization can replace the loopback check without touching experiments, events or the page |
| **Missing** | Authentication of a person or browser, authorization for the Lab in particular, encrypted transport, and checks of host name and origin for other names than loopback |
| **Why the Lab needs its own permission** | It plays sounds, takes a device away from normal use, and opens the microphone for measurements. Being allowed to chat must not include that |
| **Mandatory** | Before the Lab is used on a deployed Raspberry Pi. It belongs to the [blockers for access from the network](../roadmap/deferred-work.md#blockers-that-are-not-deferred), and has to be designed and approved on its own. It is separate from [D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer), which concerns the way from Nexus to its services |
| **Until then** | An SSH tunnel to the Raspberry Pi works, because its requests arrive on loopback, and SSH decides who may open it. That is a workaround for engineers, not the fulfilment of the requirement |
| **Never** | Opening the Lab with `--lan` alone |

04.1 does not implement remote access.

**For a tool,** from Milestone 08: `POST /api/lab/tool-call` with `server`, `tool`, `fingerprint` and `arguments`. Its events add `tool_answered` and `arguments_refused`. 409 is `tool_not_discovered` or `tool_changed`. Everything else about the call is decided inside the tool, and so a result of the experiment. See [C7](milestone-08-agentic-execution.md#c7-the-experiment-in-the-lab).

**To keep the last call of a tool as a file,** from checkpoint 08.5a: `POST /api/lab/fixtures/preview` with the `call` of the event `call_kept` and a `name` shows path, content, checksum and the number of removed keys, and writes nothing. `POST /api/lab/fixtures` with the `checksum` too writes this file, with 201. 404 is `call_not_kept`, 422 `name_form`, and 409 `fixture_changed`, `secret_in_definition` or `not_writable`. See [the rules](milestone-08-agentic-execution.md#extension-2-fixtures-from-the-experiment-lab).

## 7. Lab view

A fourth entry in the navigation, `#lab`, with the existing styles, light and dark theme, and narrow layout.

```text
Lab                                                          Donkey ● Online
┌───────────────────────────┐ ┌─────────────────────────────────────────────┐
│ ● Connection              │ │ Playback                    [Start] [Stop]  │
│ ○ Playback                │ │ Sound (•) Tone ( ) Silence   Seconds [ 3 ]  │
│ ○ Capture      wake word  │ │─────────────────────────────────────────────│
│ ○ Interruption wake word  │ │ ▶ Listen: is the tone complete?             │
│ ○ Recovery                │ │ Result   Passed                             │
│                           │ │ Acknowledged   0.24 s after the end         │
│                           │ │ 0.011 → audio-start   0.012 → audio-stop …  │
└───────────────────────────┘ └─────────────────────────────────────────────┘
```

- *Stop* and leaving the page close the request, which ends the experiment.
- *Save result* writes the received events to a file on the computer of the user. **Nexus stores nothing.** For a tool, the file has the definition of the tool and the arguments (`tool_asked`), and the complete answer, so the call can be tried again without the service, by decision of Kenneth on 2026-12-31. Keys are not searched for in it, unlike in a fixture
- Required actions are announced to screen readers. Results are never shown by colour alone.
- **Diagnostic ownership is visible on every page:** the entry of the device in the sidebar and its card in the Overview say "In use by the Lab", in words and not by colour alone. The Lab itself adds that the device does not answer normally until the experiment ends.
- The information comes from the field `borrowed` of the backend. So it also appears in other tabs, and disappears only when the device was really released. While the backend is unreachable, it is shown as unknown.

## 8. Privacy and observability

- Audio from the microphone stays in the memory of Nexus, is measured and discarded. It is never sent to the browser, a file, a log or a speech service. Only length, gaps and loudness leave the experiment.
- The [privacy gate](milestone-04-voice.md#privacy) applies to the Lab from 04.2 on, without exception.
- The log gets the start, the end and the result of each experiment. **There are no request records,** because no request was answered. Activity, its totals and LangSmith therefore stay unaffected.

## 9. Changes to other documents

Applied together with the approval of this document:

| Document | Change |
|---|---|
| [Milestone 04](milestone-04-voice.md) | [Shutdown](milestone-04-voice.md#shutdown) with three separate cases; 04.1 in two commits, with the Lab; components |
| [Deferred work](../roadmap/deferred-work.md) | D11 is resumed; D10 uses the Lab; authorized remote access is a blocker |
| [ADR 0007](../adr/0007-lending-devices-to-experiments.md) | A device is lent by its session |
| `AGENTS.md` | `lab/` in the project structure |

`docs/architecture.md` is empty ([issue #1](https://github.com/kjpou1/hic_svnt_nexus/issues/1)) and stays so for now. The ADR holds the decision.

## 10. Acceptance

### Automated, with the simulated device

- [x] Each experiment passes, and fails with the right code.
- [x] An interrupted reply gives `cut`; a missing, repeated or stale acknowledgement gives `out_of_step`. No event claims that a sound was heard.
- [x] **After the release, the device is refused** to a second experiment until the boundary has passed. The recovery completes although the experiment was cancelled and its task has ended, also if the first attempts fail.
- [x] **The deadline ends the loan** while the experiment is suspended: with a client that stops reading, and with one that reads slowly.
- [x] A cancellation between the claim and the first event releases the device (04.1b: over a real connection).
- [x] The buffer of messages never exceeds its limit, and an overflow ends the loan.
- [x] A second experiment is refused. **Every row of the table about [release](#release-on-every-path)** except the last leaves the device free and behaving as before, also with a cancellation during the release.
- [x] Without experiments, the device receives the same messages as at the baseline.
- [x] Script and route yield the same events for the same simulated device.
- [x] `borrowed` is true exactly while a device is borrowed, and both places in the frontend show it.
- [x] After a graceful shutdown during an experiment, the log contains "Runtime stopped". If a task ignores cancellation, it contains the error that names it, and not "Runtime stopped".
- [x] 403, 404, 409, 415 and 422; a missing or other content type, a foreign `Origin`, and a cross-site request; no audio in any event or log line.
- [x] [`lab/README.md`](../../src/hic_svnt_nexus/lab/README.md) explains purpose, boundaries, ownership, use and extension of the Lab. Each later checkpoint updates it, and it calls nothing available that is not implemented.
- [x] `lab/` does not import `harness/`, and nothing but the route and scripts imports `lab/`.
- [x] Browser tests: start, action, result, stop, unknown result, both themes, narrow layout, keyboard.
- [x] The criteria of 04.1 in the Milestone 04 specification stay unchanged.

### Physical, with the Donkey

- [x] All five experiments pass from the page, and at least playback and recovery from the terminal.
- [x] A person confirms that the sounds were heard, that the interruption was immediate, and that the sound after a recovery was complete.
- [x] *Stop* during a sound, and closing the browser: the next wake word works.
- [x] The chat answers during an experiment.
- [x] While an experiment runs, a wake word reaches only the experiment, and another browser tab shows the ownership.
- [x] The process **of Nexus** is killed during a sound that the page started. (04.1a showed this for the script only.) After the next start, the device becomes ready and the next sound is played.
- [x] The results are added to EXP-010.

The Raspberry Pi is not part of 04.1.

### Two commits, reviewed separately

| | Contains | Accepted with |
|---|---|---|
| **04.1a** Device audio runtime | Voice requests, playback, acknowledgements, recovery and borrowing in `devices/`; the experiments in `lab/device.py` with the script; EXP-010 with its scripts and output | The criteria of 04.1 in the Milestone 04 specification, and those above that need neither route nor page |
| **04.1b** Experiment Lab | Route, field `borrowed`, view, browser tests | All others |

04.1b begins after the review of 04.1a. Checkpoint 04.1 is complete with both.

**State, 2026-12-28: checkpoint 04.1 is closed.** 04.1a was accepted before. The follow-up review of 04.1b, at `1631f5f`, found both corrections resolved. The physical criteria are confirmed in EXP-010: [part F](../learning/experiments/EXP-010-Device-Audio.md#8-part-f-a-complete-nexus-with-the-lab-page) without a person, and [part G](../learning/experiments/EXP-010-Device-Audio.md#9-part-g-the-page-with-a-person) with Kenneth. Killing a Nexus that has voice enabled is left for 04.3, and access from other computers for the deployment on the Raspberry Pi.

What 04.1b defined more precisely than this document:

| | |
|---|---|
| Settings of more than 1,000 bytes | Refused with 413 |
| "Leaving the page" | Closing or reloading it. Changing to another page of Nexus does not end an experiment, so the chat can be used meanwhile. Approved, as long as ownership and the running experiment stay visible |
| *Stop* | Ends the experiment, and not the sound: audio that was already delivered may go on until the device has recovered. The page says so |
| A connection that Nexus renews on purpose | Shown as "Recovering", and not as "Offline, reconnecting". The backend still reports `reconnecting`; the page sees that there was no error since the last contact |
| A connection that fails while nobody has borrowed the device | The device is unavailable from the same step in which the failure is noticed, before anything is cleaned up |
| A task that ignores its cancellation during the shutdown | Named after 5 s, for all supervised tasks. It stays owned until it ends, and nothing is restarted once the shutdown has begun. This was missing in 04.1a. An experiment itself belongs to its request, so Uvicorn cancels it and would report it, without its name |
| Empty pieces of audio | Not recorded. Before, they could divide a gap in two, and let a closed microphone fail its check |

## 11. Learning

| Topic of [Agent Harness Engineering](../learning/agent-harness-engineering.md) | What the Lab shows |
|---|---|
| 1. Asynchronous streaming execution | The pattern of a run works for something that is not an agent: a generator, one owner, cancellation by closing |
| 6. Concurrency and isolation | A shared resource is lent for a limited time, and returned in every case |
| 9. Environment and permissions | An experiment gets four operations, not the device's connection |
| 10. Observability | Observing a part in isolation. Times belong to the moment of the event, not of its delivery |
| 11. Evaluation | **The difference:** an experiment shows how something behaves once. An evaluation judges it repeatedly against expectations. The Lab is no evaluation and does not replace [D3](../roadmap/deferred-work.md#d3-evaluation-harness) |
| 13. Voice as a channel | Turn-taking between two state machines becomes visible |

Whether the course or the book treat such a laboratory is unverified. Candidate for a Teachable Moment: **"Reading the source gives a hypothesis; the device gives the answer."**

## 12. Decisions

**Decided by Kenneth, 2026-12-28:**

1. During an experiment, wake words belong to it alone. The frontend shows this, and every path to an end releases the device.
2. `lab/` is added to the project structure in `AGENTS.md`.
3. 04.1 stays one checkpoint, with the commits 04.1a and 04.1b.
4. Loopback-only access is acceptable for the initial development. Authorized access from workstations is required for the Raspberry Pi.

**Approved after the review:**

5. Renewing the connection before and after each experiment, instead of changing every connection.
6. Playing without a wake word, in the Lab only.
7. No stored results. Saving is up to the person, in the browser or terminal.
8. The three cases of shutdown, and that Nexus never ends itself by force.
