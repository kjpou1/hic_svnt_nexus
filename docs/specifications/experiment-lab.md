# Experiment Lab

**Status:** proposal, 2026-12-28, approved in principle by Kenneth, **for independent architectural review. Nothing of it is implemented.** Kenneth decided that the Lab becomes a permanent part of the frontend, beginning with checkpoint 04.1 of [Milestone 04](milestone-04-voice.md).
**Code baseline:** `c06b9c4`. Statements marked **[code]** were read there. **[measured]** refers to EXP-010, which ran on the physical Donkey on 2026-12-28 and will be recorded with checkpoint 04.1a.

## 1. Goal

A place to try parts of Nexus one at a time, and to see what really happens: first the device, later speech services and voice.

It is for engineering and learning. It is **not** part of answering a request, and nothing in production depends on it.

**This document specifies checkpoint 04.1 only.** Later checkpoints add their own section when they are designed:

| Checkpoint | Adds |
|---|---|
| **04.1** | Connection, capture, playback, interruption, acknowledgement and recovery of a device |
| 04.2 | STT and TTS on their own, with their times |
| 04.3 | Speech detection, endpointing and the voice pipeline |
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
- An experiment is an ordinary function. The route and the script list the five of them explicitly. **There is no common base class,** because the only thing they share is that they yield events.
- The task that reads the events owns the experiment, as for a run. Nothing continues after it.

## 4. Shared interface and ownership

### Borrowing a device

```python
class BorrowedDevice(Protocol):
    """One device, exclusively, while an experiment runs."""

    def messages(self) -> AsyncIterator[DeviceMessage]: ...  # type, direction, time
    async def next_request(self) -> VoiceRequest: ...  # after a wake word
    async def play(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult: ...
    async def reconnect(self) -> None: ...  # until the device is ready again


# DeviceManager
def borrow(self, device_id: str) -> AbstractAsyncContextManager[BorrowedDevice]: ...
```

`VoiceRequest` and `PlaybackResult` are those of the Milestone 04 specification. Experiments therefore test the code that conversations will use, and not a copy.

**The session keeps the connection at all times.** Borrowing changes only who receives the voice requests:

| Situation | Rule |
|---|---|
| Nobody borrowed the device | As today: requests end after `capture_limit`. From 04.3 on, with voice enabled, the voice pipeline receives them |
| Start | The session renews its connection, with the [recovery boundary](milestone-04-voice.md#the-recovery-boundary). So an experiment always begins in a known state |
| Meanwhile | Wake words go to the experiment only. `GET /api/devices` gets a field `borrowed`, so that every page can show it |
| A second experiment, or a voice turn is active (from 04.3 on) | Refused with `device_busy`. Nothing waits, and nothing is interrupted |
| The device is not connected | Refused with `device_offline` and the last error |
| End, in any way | The device is released; see [below](#release-on-every-path) |
| The connection is lost | The experiment fails, unless it caused the loss. The session reconnects as always |

- With no experiment, a device sees **exactly the messages it sees today.** That is why the connection is renewed twice instead of preparing every connection for experiments. It costs about a second each time.
- `play` without a wake word exists only here. The device accepts it [measured], and most experiments then need nobody in the room. If a wake word comes at the same moment, the rules of [section 7](milestone-04-voice.md#7-playback-and-its-acknowledgement) end the connection, and the experiment fails.
- From 04.2 on, experiments with speech services use the same adapters, and so the same places. An experiment and a conversation can then refuse each other with `busy`.

### Release on every path

Borrowing is a context manager in the task of the experiment, so its end releases the device however it is reached. Release means: an open request is closed, wake words go to the previous receiver again, and the connection is renewed.

| The experiment ends by | Released |
|---|---|
| Passing, failing a check, or a refusal by the device | At once |
| *Stop*, a closed page or a lost browser connection | When the server notices; at the latest by the time limit |
| A client that stops reading | After `send_timeout` |
| Its time limit, or nobody saying the wake word | At once |
| Loss of the device, or a crash of its session | At once. The session reconnects as always |
| A defect in the experiment | At once. The error is logged |
| Cancellation while it is already releasing | The receiver is restored **first and without waiting,** so a second cancellation cannot prevent it |
| Graceful shutdown | Before the device sessions end |
| **Forced termination of the process** | **Not at all: no code runs.** The operating system closes the connection. Nothing is left behind in Nexus, because borrowing is never stored, and the boundary of the next start handles sound that is still playing |

Renewing the connection may fail, for example if the device has gone away. The device is released nevertheless, and shown as offline.

### Two programs

The terminal and a running Nexus cannot both reach the Donkey. The script creates its own `DeviceManager` with this one device, and works **only while Nexus is stopped.** Otherwise it ends with the existing message that the device may be serving another client. While Nexus runs, the Lab view is the way.

### Time limits

| | Limit |
|---|---|
| Waiting for a person | 30 s |
| Sound | 0.2 to 60 s |
| Whole experiment | 3 minutes, then it fails with `timeout` |

The last one matters because some proxies, such as the port forwarding of VS Code, hide that a browser has gone away ([ADR 0001](../adr/0001-http-streaming-for-conversations.md#consequences)). The device returns after three minutes at the latest, plus the renewal.

## 5. Experiments of 04.1

| Experiment | Steps | Reports | Wake word |
|---|---|---|---|
| **Connection** | Renews the connection, waits for three heartbeats | Time to connect, to identify and until ready; round trip of each heartbeat | No |
| **Playback** | Plays a tone or silence of a chosen length | Time to send; result (`played`, `cut`, `unconfirmed`); acknowledgement relative to the end; heartbeats meanwhile | No |
| **Capture** | Receives 5 s, closes the microphone, waits 1 s, ends quietly | Format, length, largest gap between pieces, loudness, pieces after closing | Once |
| **Interruption** | Plays 15 s, and asks for the wake word meanwhile | Whether the reply was `cut`; time from the acknowledgement to the new request | Twice |
| **Recovery** | Plays 6 s, drops the connection after 1 s, waits for the boundary, plays 1 s | Acknowledgements seen, duration of the boundary, result of the next sound | No |

- Tones are quiet (-30 dBFS). Their loudness still depends on the volume of the device.
- **Nexus cannot know whether a sound was heard.** The page says so and asks the person to listen; it records no answer.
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
| `experiment_finished` | `passed`, `failed` or `error`, and a fixed code such as `no_wake_word`, `connection_lost` or `timeout`. Always the last |

A stream without `experiment_finished` has an unknown result, and the page says so.

## 6. HTTP interface

`POST /api/lab/devices/{device_id}/{experiment}` with a JSON object for the settings, such as `{"seconds": 3, "sound": "tone"}` for playback. The answer is a stream of events (`application/x-ndjson`).

| Status | When |
|---|---|
| 200 | The device was borrowed, and the experiment has begun |
| 403 | Not requested from the computer that runs Nexus |
| 404 | Unknown device or experiment |
| 409 | `device_busy` or `device_offline` |
| 422 | Settings out of range, or not JSON |

- **Local access only,** always, by the check of the Activity route. JSON is required, so that other websites cannot start an experiment.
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
- *Save result* writes the received events to a file on the computer of the user. **Nexus stores nothing.**
- Required actions are announced to screen readers. Results are never shown by colour alone.
- **Diagnostic ownership is visible on every page:** the entry of the device in the sidebar and its card in the Overview say "In use by the Lab", in words and not by colour alone. The Lab itself adds that the device does not answer normally until the experiment ends.
- The information comes from the field `borrowed` of the backend. So it also appears in other tabs, and disappears only when the device was really released. While the backend is unreachable, it is shown as unknown.

## 8. Privacy and observability

- Audio from the microphone stays in the memory of Nexus, is measured and discarded. It is never sent to the browser, a file, a log or a speech service. Only length, gaps and loudness leave the experiment.
- The [privacy gate](milestone-04-voice.md#privacy) applies to the Lab from 04.2 on, without exception.
- The log gets the start, the end and the result of each experiment. **There are no request records,** because no request was answered. Activity, its totals and LangSmith therefore stay unaffected.

## 9. Changes to other documents

Applied after this proposal is accepted.

| Document | Change |
|---|---|
| Milestone 04, section 6 | **Clarify the shutdown,** because it contradicts itself about a turn that does not end; see below |
| Milestone 04, section 11 | 04.1 includes the Lab with this document. "Through a diagnostic script" becomes "through the Lab and its script". 04.2 and 04.3 name their part of the Lab |
| Milestone 04, section 12 | Add `lab/`, its route, script and view |
| Milestone 04, "Follow-up" and D10 | The comparison uses the Lab, which then exists |
| [D11](../roadmap/deferred-work.md#d11-experiment-lab) | From a separate proposal to "resumed, part of Milestone 04", with a link to this document. Benchmarks of inference, routing, context and agents stay deferred there |
| New ADR 0007 | A device is lent by its session; experiments are streams owned by their request; rejected alternatives |
| `docs/architecture.md` | It is empty ([issue #1](https://github.com/kjpou1/hic_svnt_nexus/issues/1)). No change: the ADR holds the decision until that is resolved |
| `AGENTS.md` | One line for `lab/` in the project structure, approved by Kenneth |
| [Deferred work](../roadmap/deferred-work.md#blockers-that-are-not-deferred), blockers | Authorized remote access to the Lab, mandatory before it is used on a deployed Raspberry Pi |

### Shutdown, to be clarified before voice orchestration

Three different things must not be confused:

| | 1. Graceful shutdown | 2. Failed cooperative cancellation | 3. Forced termination |
|---|---|---|---|
| **What happens** | Every task ends after it was asked to | A task ignores the request, or takes longer than its limit | The operating system ends the process |
| **Cleanup** | Complete, in the order below | Complete for everything else. **Unknown for this task** | **None.** No `finally`, no closing message, no last record |
| **Afterwards** | The process ends by itself | **It may never end by itself** after Ctrl-C. After `SIGTERM`, it is removed at the end of the shutdown, which then is case 3 for this task | It is gone, whatever state it was in |
| **How it is reported** | "Runtime stopped" | An error that names the task, and never "Runtime stopped" | Not by Nexus. Only the missing "Runtime stopped" shows it |
| **It proves** | That the cleanup worked | A defect in Nexus or a library | **Nothing about cleanup** |

**1. The order of a graceful shutdown**

1. HTTP requests end, and with them runs and experiments (5 s, as today). Borrowed devices are released.
2. All voice turns are cancelled and get 5 s.
3. Device sessions end, the HTTP clients are closed, and the last records are written.

A `SIGTERM` that arrives while Nexus serves normally begins exactly this order, as Ctrl-C does. The signal alone does not say which of the three happened.

**2. If a turn ignores its cancellation,** it is logged by name after step 2, and Nexus continues with step 3 without it. The pipeline writes its record as `stopped`, with a mark that its cleanup is unknown; a later one of the task is refused. After the clients are closed, it is cancelled once more and gets another 5 s. If it still runs, the shutdown has **failed**, and the log says so. Nexus does not end itself by force, because that would hide the defect.

**3. Forced termination** is then a decision of the person or of the service manager. It is safe to start again, but only because of what Nexus does at the *next* start and not because anything was cleaned up:

| Left behind | Handled by |
|---|---|
| Sound still playing, or an acknowledgement on its way | The recovery boundary of the first connection |
| Work in Whisper or Ollama | Nothing. It may continue, and Nexus cannot know |
| Conversations, borrowed devices | Nothing to do: they exist in memory only |
| The last records | Lost. An incomplete last line in the file is counted as damaged |

**Evidence** [measured, 2026-12-28], with a small Uvicorn server and not with Nexus. In all four cases, its own shutdown code ran to the end:

| Task | Signal | Process | Exit status |
|---|---|---|---|
| Ends when cancelled | `SIGINT` (Ctrl-C) | Ended after 0.2 s | 0 |
| Ends when cancelled | `SIGTERM` | Ended after 0.3 s | -15 |
| **Ignores cancellation** | `SIGINT` | **Still alive after 6 s** | None |
| **Ignores cancellation** | `SIGTERM` | Ended after 1.2 s | -15 |

- **With `SIGTERM`, the exit status is the same for a clean shutdown and for a task that never cleaned up.** Uvicorn shuts down, and then raises the signal again, which ends the process at once. The stuck task is simply removed with it.
- So neither the end of the process nor its status is evidence of cleanup. **Only the messages of Nexus are:** "Runtime stopped", or the error that names the task. Service managers and tests must look for them.

## 10. Acceptance

### Automated, with the simulated device

- [ ] Each experiment passes, and fails with the right code: no wake word, lost connection, limit reached, missing or early acknowledgement.
- [ ] A second experiment is refused. **Every row of the table about [release](#release-on-every-path)** except the last leaves the device free and behaving as before, also with a cancellation during the release.
- [ ] Without experiments, the device receives the same messages as at the baseline.
- [ ] Script and route yield the same events for the same simulated device.
- [ ] `borrowed` is true exactly while a device is borrowed, and both places in the frontend show it.
- [ ] After a graceful shutdown during an experiment, the log contains "Runtime stopped". If a task ignores cancellation, it contains the error that names it, and not "Runtime stopped".
- [ ] 403, 404, 409 and 422; a client that stops reading; no audio in any event or log line.
- [ ] `lab/` does not import `harness/`, and nothing but the route and scripts imports `lab/`.
- [ ] Browser tests: start, action, result, stop, unknown result, both themes, narrow layout, keyboard.
- [ ] The criteria of 04.1 in the Milestone 04 specification stay unchanged.

### Physical, with the Donkey

- [ ] All five experiments pass from the page, and at least playback and recovery from the terminal.
- [ ] A person confirms that the sounds were heard, that the interruption was immediate, and that the sound after a recovery was complete.
- [ ] *Stop* during a sound, and closing the browser: the next wake word works.
- [ ] The chat answers during an experiment.
- [ ] While an experiment runs, a wake word reaches only the experiment, and another browser tab shows the ownership.
- [ ] The process is killed during a sound. After the next start, the device becomes ready and the next sound is played.
- [ ] The results are added to EXP-010.

The Raspberry Pi is not part of 04.1.

### Two commits, reviewed separately

| | Contains | Accepted with |
|---|---|---|
| **04.1a** Device audio runtime | Voice requests, playback, acknowledgements, recovery and borrowing in `devices/`; the experiments in `lab/device.py` with the script; EXP-010 with its scripts and output | The criteria of 04.1 in the Milestone 04 specification, and those above that need neither route nor page |
| **04.1b** Experiment Lab | Route, field `borrowed`, view, browser tests | All others |

04.1b begins after the review of 04.1a. Checkpoint 04.1 is complete with both.

## 11. Learning

| Topic of [Agent Harness Engineering](../learning/Nexus-Agent-Harness-Engineering-Progress.md) | What the Lab shows |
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

**For the review:**

5. Renewing the connection before and after each experiment, instead of changing every connection.
6. Playing without a wake word, in the Lab only.
7. No stored results. Saving is up to the person, in the browser or terminal.
8. The three cases of shutdown, and that Nexus never ends itself by force.
