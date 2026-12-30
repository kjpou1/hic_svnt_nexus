# Milestone 04: voice conversation with a Donkey

**Status:** revised after independent review, 2026-12-28; **approved** after independent review of `c06b9c4`. The [Experiment Lab](experiment-lab.md) was added afterwards. Kenneth had approved the architecture, the choice of technologies and the four checkpoints. The review asked for [five clarifications](#independent-review), which are included. Afterwards, Kenneth decided to start with [WebRTC VAD behind a neutral contract](#4-decision-speech-detection), and to add Silero later. **Checkpoint 04.1 is closed.** The [detailed design of 04.2](milestone-04-speech-services.md) is approved. **The milestone was formally accepted by Kenneth and closed on 2026-12-29,** with the merge into `main` as `6830101`. What is shown and what is deferred is in the [closure assessment](milestone-04-validation.md).
**Code baseline:** `5cccc2bcaab59178b13d8b79451e393570f729ff`, branch `feature/voice-integration`.

## 1. Goal

Somebody says the wake word and a request to a physical Donkey. Nexus transcribes it, runs it through the existing harness, and speaks the answer on the same device.

```text
WyomingSession ──bounded queue──> VoicePipeline, one turn at a time per device
                                    speech detection > STT > AgentEngine > TTS
WyomingSession <────playback──────────┘
```

**Out of scope:** advanced memory, semantic routing, tool calling, cloud fallback, cost projections, optimization for several devices, speaking while the model still writes, follow-up without a wake word, voice in the browser, export of voice records, and firmware changes.

**Milestone 03 is unchanged.** Enhanced context management ([D2](../roadmap/deferred-work.md#d2-advanced-context-management)), evaluation ([D3](../roadmap/deferred-work.md#d3-evaluation-harness)), and its validation record and final handoff stay mandatory. Evidence collected here may support its physical-device check, but does not complete it.

## 2. Evidence

| Mark | Meaning |
|---|---|
| **[code]** | Read in the Nexus code at the baseline |
| **[source]** | Read in the firmware source at `c1e88a44`, whose commit time matches the installed version `2026.12.19.174208`. **Not yet confirmed on the device** |
| **[measured]** | Measured for this specification on an M2 Max, with synthetic speech and few repetitions. No benchmark. Scripts, method, results and limitations are in [EXP-009](../learning/experiments/EXP-009-Voice-Design-Measurements.md) |
| **[Kenneth]** | Reported by Kenneth |

### Nexus today [code]

- `WyomingSession` connects, reconnects, sends heartbeats, and measures and discards audio. It ends every request after `capture_limit`.
- It has no public way to send to a device. `played` is only published as a generic control event.
- Its single reader also receives the answers to heartbeats, so it must never wait for processing.
- `AgentEngine.open_run()` accepts a request from any client. The consuming task owns the run.

### The device [source]

The source files behind this, and all messages, are in [Wyoming and the voice execution flow](../learning/donkey-wyoming-voice-flow.md).

| Behaviour | Consequence |
|---|---|
| A request is `run-pipeline` and then `audio-chunk`s, without an end | Nexus decides when speech has ended |
| `transcript` closes the microphone and shows "thinking" | It can be sent as soon as speech ends |
| Listening and thinking each end silently after 30 s | Nexus needs a shorter deadline of its own |
| `error` with `stt-no-text-recognized` ends quietly; other codes show the error ring | Two ways to end without an answer |
| `error` is ignored during playback | Every path after `audio-start` must send `audio-stop` |
| A wake word during playback discards the audio, but **tells Nexus nothing**. Only when `audio-stop` is reached does the device send `played` and a new `run-pipeline` | Send audio at once, not at the speed of playback. This corrects the advice in the [Milestone 01 handoff](../handoffs/milestone01.md#device-behavior) |
| A wake word while thinking is ignored | A request cannot be interrupted before its reply |
| `played` carries no identifier, and is also sent when the reply was cut | It cannot be matched by content; see [section 7](#7-playback-and-its-acknowledgement) |
| Audio that is queued keeps playing after a disconnect | A late `played` may arrive on the next connection |
| Only `audio-stop` ends the discarding of audio | If the connection is lost during an interrupted reply, **the next reply would be silent**; see [section 8](#8-connections-and-recovery) |

### Services

Both run outside this repository, in `whisper-fastapi` and `tts-serve`.

| Measurement | Result |
|---|---|
| Whisper Large-v3-turbo [Kenneth] | 2.127 s for the first request, 0.605 s warm |
| Qwen3-TTS 1.7B Base 8-bit, batch [Kenneth] | 1.282 s and 1.062 s for 1.520 s of speech; 24 kHz, mono, PCM16 |
| Whisper given faint noise [measured] | Turbo returned "Thank you." for noise and for silence. Small returned repeated characters for noise |

## 3. Decision: speech synthesis

Measured with the approved reference voice. Medians of three, or of two with Ollama busy.

| Reply | Batch: complete | Stream: first audio | Stream: complete |
|---|---|---|---|
| 1.4 s of speech | 1.03 s | 0.41 s | 0.71 s |
| 4.8 s of speech | 1.99 s | 0.43 s | 1.69 s |
| 15.4 s of speech | 5.28 s | 0.44 s | 4.76 s |
| 4.8 s, while Ollama generates | 6.59 s | 0.91 s, then a **gap of 0.59 s** | 5.78 s |
| A short request after an abandoned long one | **13.64 s** | | 1.04 s |

**Decision: use `/stream`, but collect the whole reply before playing it.** The result is that of batch synthesis, without its main weakness.

| | Batch `/synthesize` | **Stream, collected** | Stream, played at once |
|---|---|---|---|
| Wait for a short reply | About 1 s | About 0.7 s | About 0.4 s |
| Wait for a long reply | Grows with its length | Grows with its length | Constant |
| Failure of synthesis | Before any sound | Before any sound | Possibly in the middle of a sentence |
| Gaps when the GPU is busy | No | No | Yes |
| Interruption by the wake word | At once | At once | Only after generation has ended |
| Abandoned request | **Blocks the service until it is finished** | Ends within one generation step | Ends within one generation step |

The measured batch speed is good enough for short answers, so immediate playback is not worth its risks now. What decides against `/synthesize` is cancellation: an interrupted or late turn would delay the next one.

- The TTS contract yields pieces of audio, so playing them at once later changes only the pipeline.
- **Reconsider** when the records show that replies commonly need more than 3 s of synthesis.
- `/stream` returns 32-bit floats. The standard library converts them to PCM16, in about 4 ms for each second of audio [measured]. No numerical library is needed.
- The reference text is sent, which selects the same voice cloning mode as `/synthesize`.

## 4. Decision: speech detection

Kenneth's earlier experiment used WebRTC VAD on the physical Donkey: mode 2, 20 ms frames, a start after 3 voiced frames of 5, an end after 800 ms of silence, 300 ms of audio kept from before the start, 5 s to begin and 20 s at most.

It was compared [measured] with Silero VAD, under the same rules. Silero has 32 ms frames, so its start needed 2 of 3.

- **Without speech:** 24 clips of 6 s. White and pink noise, mains hum, keyboard clicks, simple music and system sounds, each at four levels from -60 to -30 dBFS.
- **With speech:** 8 sentences in English, Italian and Spanish from the voices of macOS, in 7 conditions, each followed by 6 s without speech.

| | **WebRTC mode 2** | WebRTC mode 3 | Silero, threshold 0.5 |
|---|---|---|---|
| False starts, of 24 | **23** | 18 | 4: system sounds, and loud music |
| Sentences missed or cut early, of 56 | 0 | 0 | 0 |
| Never ended, of 56 | **16**: all with keyboard or music | 8: all with keyboard | 0 |
| Time from the end of speech to the decision | 0.79 to 0.90 s | 0.78 to 1.56 s | 0.85 to 0.90 s |
| CPU for each second of audio | 0.1 ms | 0.1 ms | 2.9 ms |
| Size of the wheel | 0.2 MB | 0.2 MB | up to 5.5 MB |
| Tried on the Donkey | **Yes** | No | **No** |

**Decision by Kenneth, 2026-12-28: WebRTC VAD first, in mode 2 and with the rules above, behind a contract that names no provider. Silero follows as the second adapter,** once the conversation works; see the [follow-up](#follow-up-silero-and-the-comparison).

| For WebRTC first | |
|---|---|
| It runs where Nexus is developed | `pysilero-vad` 3.4.1 has no wheel for Intel Macs, and building it there failed [Kenneth]. `webrtcvad-wheels` 2.0.14.post1 has wheels for Python 3.12 on Intel and ARM Macs and on ARM Linux |
| It has been used with the physical Donkey | Silero has not |

**The price is known.** In the measurements, WebRTC VAD took nearly every noise for speech, and did not find the end of speech over keyboard clicks or music. For the first version this means:

- After an accidental wake word, noise may be transcribed. Whisper then invents a sentence, and **Nexus may answer something that nobody said.**
- With steady noise, listening lasts until the limit of 20 s.
- The limits of section 6 bound both. No extra filter is added to hide them, because they are what the comparison has to show.

**WebRTC VAD is the initial detector, not the final choice.** If tests on the Donkey show unacceptable recognition or endpointing under normal household conditions, bringing Silero forward is reconsidered; see [04.3](#checkpoint-043-conversation).

The measurements are synthetic: no real room, distance, television or human voice, and not the device's own processing of the microphone. They justify the comparison, but do not decide it.

### Four responsibilities

| Part | Knows | Does not know |
|---|---|---|
| **Detector**, `voice/vad.py` and its adapters | Whether one frame contains speech | Time, silence, turns, devices |
| **Buffering**, `voice/audio.py` | Bytes: cuts pieces of any size into frames, keeps the 300 ms before the start, and the recording | What speech is |
| **Endpointing**, `voice/endpointing.py` | Durations, and a yes or no for each frame: when speech began, and why listening ended | Audio, detectors, devices |
| **Lifecycle**, `voice/pipeline.py` | The turn: starts and cancels listening, and passes the recording on | Frame sizes, thresholds, modes |

### The contract

It follows the [inference provider](../adr/0004-inference-provider-contract.md): the consumer owns the contract, adapters translate, and only the runtime knows which one is used.

```python
class VoiceActivityDetector(Protocol):
    """Judges the audio of one turn, in order. Do not reuse it for another turn."""

    @property
    def frame_ms(self) -> int: ...

    def is_speech(self, frame: bytes) -> bool:
        """Judge exactly one frame of 16 kHz, mono, PCM16."""


type DetectorFactory = Callable[[], VoiceActivityDetector]
```

| Difference | WebRTC | Silero | Resolved by |
|---|---|---|---|
| Frame | 10, 20 or 30 ms; 20 is used | 32 ms only | The detector states its frame, and buffering obeys. WebRTC refuses any other size with an error [measured] |
| Result | Yes or no | Probability | **Yes or no.** The threshold is a setting of the Silero adapter. A probability in the contract would be invented for WebRTC |
| State | Yes: earlier audio changed 3 of 75 later judgements [measured]. It has no reset | Yes, with a reset | **A new detector for each turn,** so no reset is needed. Creating one took 0.001 ms and 0.4 ms on the M2 Max [measured] |
| Settings | Mode 0 to 3 | Threshold 0 to 1 | Separate sections of the configuration |

- **Endpointing counts milliseconds, not frames:** speech begins with 60 ms of speech within 100 ms, and ends after 800 ms without. For 20 ms that is 3 frames of 5, which is Kenneth's rule; for 32 ms it is 2 of 3, as measured.
- The call is synchronous, because a frame takes far less than a millisecond. If a detector is slower on the target computer, that is reconsidered before it is used there.
- An error of the detector fails the turn with the error ring. It never counts as silence.
- **Checked** [measured] with a throwaway prototype and both real libraries: for all 80 clips, with pieces of irregular size, decision and time were the same as in EXP-009.

**Not included:** a registry, plugins, discovery, a common base class, switching while Nexus runs, and an automatic fallback. The runtime has one plain selection with one case for each adapter.

### Selection and dependencies

```toml
[voice.vad]
detector = "webrtc"  # required if voice is enabled

[voice.vad.webrtc]
mode = 2
```

The Silero adapter will add `detector = "silero"` and `[voice.vad.silero]` with its threshold. Both sections may then stay in the file, so that an experiment changes one line. Only the selected one is used. Limits of endpointing are settings of `[voice]`, because they apply to every detector.

Each detector is an optional dependency with a pinned version, as for LangSmith: `vad-webrtc`, and later `vad-silero`. The adapter alone imports the library, and only when it is selected. The development environment contains `webrtcvad-wheels` for the tests.

If voice is enabled, the detector is created once and judges one silent frame when Nexus starts. **Any problem prevents the start** with a `VoiceActivationError`:

| Problem | The message names |
|---|---|
| The library is not installed | The extra to install |
| It is installed, but cannot be loaded or used on this computer | The detector, the operating system and the processor, and that another can be selected |
| No detector is configured, or an unknown one, or an invalid setting | The setting |

- **Nexus never selects another detector by itself.** The two behave so differently that a silent change would look like a defect of the conversation, and would spoil every comparison.
- With voice disabled, nothing is imported or checked.
- `uv sync` removes extras that are not named. All that are needed must be given together, such as `uv sync --extra langsmith --extra vad-webrtc`. The message and the README will say so.

## 5. Decision: a second AgentEngine

Text and voice need different instructions and limits: a spoken answer is short and has no Markdown. `GenerationPolicy` holds both, and an engine has exactly one.

**Decision: the runtime builds a second `AgentEngine` for voice, from the same parts.**

| Alternative | Why not |
|---|---|
| One engine, one policy | Voice would get up to 1024 tokens, several minutes of speech, with Markdown |
| A policy in each `RunRequest` | Changes the accepted harness contract for the sake of one client. Worth it once several kinds of clients need it |
| Shortening or cleaning the text afterwards | Speaks something else than the conversation contains |

It duplicates no state, because an engine has none of its own [code]: it holds only what it is given, and the state of a run lives in `open_run`.

| Shared object | What it guarantees for both engines |
|---|---|
| `OllamaProvider` | One count of active generations, so `max_concurrent_generations` applies to text and voice together |
| `InMemoryConversationStore` | One owner for each conversation, and one limit for their number |
| Router and `SkillRegistry` | The same skills, and the same behaviour without a model |
| Observer of the runtime | Every run is recorded once, in the same way. `client_id` tells them apart |

**Demonstrated** [measured] with the unmodified classes, the real `OllamaProvider`, a scripted service and a limit of one generation. While the text engine was generating:

1. The voice engine was refused with `model_busy`.
2. It still answered the time.
3. A request for the text engine's conversation was refused as busy.
4. After the text run had ended, the voice engine could generate, and saw the history of that conversation.
5. The service received each engine's own instructions and token limit.
6. The single observer received all five records.

Checkpoint 04.3 turns this into a test. The voice policy allows **200 tokens** and asks for one to three spoken sentences without formatting.

## 6. A turn

### Ownership

| What | Owner |
|---|---|
| Socket, reader, heartbeat, every message to the device | `WyomingSession` |
| The current turn of a device, and its conversation | `VoicePipeline`, in one supervised task per device |
| A run | The task of the turn, which consumes its events |
| HTTP client for speech services, second engine, pipeline | `NexusRuntime` |

The session and the pipeline meet in one object, the **voice request**. It belongs to one connection and one `run-pipeline`, and offers the audio, and ways to stop listening, play, end quietly, or signal an error. Once the request is superseded or its connection has ended, it is **obsolete**: each of them raises an error and sends nothing. The types are defined in `devices/base.py`, without Wyoming.

### Steps and limits

All are initial policies, not measured optima.

| Step | Limit | Then |
|---|---|---|
| Waiting for speech | 5 s | End quietly |
| Speech | 20 s | Continue with what was recorded |
| End of speech: send `transcript` with **empty text** | | The microphone closes, and the words are not sent to the device |
| STT | 10 s; see [admission](#admission-and-time-limits) | Error ring |
| Run | Those of the harness | Speak the message of `RunFailed`, which is safe to show |
| Reply | 1000 characters, 60 s of audio; see [checks](#checks-of-synthesized-audio) | Error ring |
| TTS | 20 s | Error ring |
| **From the end of speech until `audio-start`** | **25 s**, below the device's 30 s | Error ring. A run that is still active is cancelled |
| Sending the audio, in pieces of 100 ms | 15 s, and the existing limit for each message | The connection counts as lost |
| Waiting for `played` | Length of the audio and 5 s | The turn ends as unconfirmed, and the connection is [renewed](#8-connections-and-recovery) |

- The audio queue holds the 20 s of a request and no more, in 4,000 pieces at most, since pieces may be tiny. Empty pieces are ignored, and are no activity either. The reader never waits for it: if it is full, the request fails.
- An empty transcript ends quietly. **Changed on 2026-12-28:** other rejected transcripts, and the failures of this table after somebody has spoken, are answered with a [failure tone](milestone-04-conversation.md#the-failure-tone) instead of silence or the error ring.
- A request that never delivers audio, for example because the device is muted, ends as it does today.
- **The first answer after a pause may miss the deadline,** because Ollama may have to load the model. About 6 s were seen once.

### Conversations

Each device has one conversation, in the shared store. After 5 minutes without a turn, or if the store has discarded it, the next turn starts a new one. That happens only when no earlier turn of the device is still ending. `client_id` is the identifier of the device.

### Cancellation

A turn is cancelled by a new request of the same device, by a lost connection, or when Nexus stops.

| Cancelled during | What happens |
|---|---|
| Listening | The audio is dropped |
| STT | Nexus closes the connection. **Whisper finishes the request anyway,** and serves the next one afterwards |
| Run | `CancelledError` reaches the engine: the run is recorded as cancelled, and nothing is committed |
| After the run has completed | The turn stays in the conversation, although it was not spoken |
| TTS | Closing the response stops generation within one step |
| Sending audio | `audio-stop` is still sent, if the connection exists |
| Waiting for `played` | The playback becomes `unconfirmed`; see [section 7](#matching-played) |

**A device never has two turns at work.** The next turn may not use STT, the engine, TTS or the speaker until the task of the previous one has really ended. Cancelling asks a task to end; it does not prove that it did.

| After the cancellation | What happens |
|---|---|
| The old task ends within 5 s | The new turn proceeds. Its audio was queued meanwhile, so nothing that was said is lost |
| It has not ended after 5 s | **Fail closed.** The new request gets the error ring, and its audio is dropped. The device is blocked: every further request gets the error ring at once |
| It ends later | Its result is discarded, and the device is unblocked. No restart is needed |
| Nexus stops meanwhile | See [failed cooperative cancellation](#shutdown) |

- **The block is never avoided with a new conversation or a second task.** If the conversation is unexpectedly busy, the turn fails with the error ring.
- The pipeline keeps the old task, and waits for it while the device is blocked. The task is never forgotten or left to the garbage collector. The beginning and the end of a block are logged.
- Only the latest request waits. A newer one replaces it, so there is never more than one queue of audio besides the active turn.

**An obsolete turn cannot affect a later one:**

| It might still | Why that has no effect |
|---|---|
| Send to the device | Its voice request is obsolete, so sending raises an error |
| Deliver a transcript, answer or audio | Results exist only in its own task. There is no shared "current" result |
| Commit to the conversation | It holds the lease, or the commit is refused [code]. No later turn has started, so the order stays correct |
| Occupy a place in a service | Only the task that took a place returns it, exactly once |
| End or describe another turn | A turn, its playback and its record are one object, and are never looked up by device |

A cancellation is never swallowed. A failure inside a turn ends that turn only, and not the device's connection or other devices.

### Shutdown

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
| Sound still playing, or an acknowledgement on its way | The [recovery boundary](#the-recovery-boundary) of the first connection for voice |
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

## 7. Playback and its acknowledgement

### Four different facts

| Fact | Known when | What it does **not** say |
|---|---|---|
| **Completed** by the harness | `RunCompleted` | That anything was spoken |
| **Delivered** | All audio and `audio-stop` were written to the connection | That the device received it |
| **Acknowledged** by the device | A matching `played` arrived | That it was played to the end: a cut reply is acknowledged too |
| **Audible** | **Never.** Only a person can confirm it | |

No log line, record or page may present one as another. A run stays `completed` if its delivery fails. The conversation then holds an answer that nobody heard; this is accepted, because the completion boundary of the harness must not depend on a speaker.

### Matching `played`

`played` has no identifier. A list of expected acknowledgements would not be safe: after a single missing, repeated or stale one, **every later one would be matched wrongly.** A wrong match would not only spoil a record. It would end a turn while the device still speaks, and leave the real acknowledgement for the next turn.

Therefore the state is a single place, and any contradiction ends the connection.

1. **At most one playback is open on a connection,** from its `audio-start` until its acknowledgement. Nothing is counted or listed, so the state cannot grow.
2. A new connection begins without old acknowledgements; [section 8](#8-connections-and-recovery) ensures it.
3. Within a connection, the device acknowledges each `audio-stop` once, and before it sends a new request [source].

| Event | Meaning |
|---|---|
| `played` after `audio-stop`, not before the length of the audio has passed | `played`. The turn ends |
| `played` after `audio-stop`, but earlier | `cut`: by a wake word, a button or "stop". The turn ends. A new request may follow |
| `played` while nothing is open, or before `audio-stop` was sent | **Contradiction:** repeated or stale |
| A new request while a playback is open | **Contradiction:** its acknowledgement is missing |
| No `played` within the length of the audio and 5 s | **Contradiction:** missing |

**After a contradiction, the session cannot know which playback an acknowledgement belongs to.** The open playback becomes `unconfirmed`, the turn ends, a request that has just arrived is not started, and the connection is renewed as described in section 8.

- A repeated acknowledgement may arrive during the next playback, and looks like `cut`. The real one then arrives while nothing is open, which is a contradiction. So the error affects one playback at most, and cannot move on to later ones.
- Meanwhile, no other turn can speak too early: a turn needs a new request, and the device sends one only after its playback has ended [source].
- "Not before" allows a tolerance of 0.5 s. In [EXP-010](../learning/experiments/EXP-010-Device-Audio.md), no complete sound was acknowledged before its end; the acknowledgements came 0.15 to 0.60 s after it.
- An acknowledgement ends a turn. It never starts one, never repeats audio and never changes the conversation.

## 8. Connections and recovery

1. One connection for each device, owned by its session. No other component gets the client or reconnects.
2. Everything a turn sends goes through its voice request, and so only to the connection on which it began. **A reply is never sent on a later connection,** and never repeated. Whether a request is still current is examined **when an event is written,** and not only when the operation begins. What waits for its turn after the request was replaced or revoked is refused; what was written stays.
3. A lost connection cancels the turn first. The session then reconnects as today, with the same delays. The conversation is kept.
4. A crash of the pipeline does not end the connection. The supervisor restarts it, and requests meanwhile get the error ring.
5. Unreachable speech services do not prevent the start of Nexus, and are not probed. The turn that needs them fails.

### The recovery boundary

A new TCP connection alone is no boundary: audio of the last one may still play, and be acknowledged on the new one. The device may also still discard audio. The session therefore creates a boundary **before `run-satellite`, while the device cannot start a request:**

1. Connect and identify the device, as today.
2. Send one `audio-stop`. The device's queue is ordered, so it is processed after everything that is left from before. It also ends the discarding of audio.
3. Wait for `played`, and then until none has arrived for 1 s. An older acknowledgement comes directly before the one for this `audio-stop`, so all of them fall into this time. They are dropped.
4. Send `run-satellite`. From here on, nothing old can arrive.

| | |
|---|---|
| Needed | After every contradiction, after a connection that ended with an open playback, after an experiment of the Lab, and with voice enabled also on the first connection after Nexus has started, when nothing is known |
| Skipped | If the last connection ended without an open playback |
| Takes | About 1 s, or until old audio has ended |
| Limit | 65 s: the longest reply and 5 s. Without any `played` until then, the device is reported in the state `error`, and the session tries again with the usual delays |
| Meanwhile | The device shows its error ring for a wake word. Nexus reports it as not connected, and the log says why |

A device that contradicts the protocol again and again is therefore reconnected repeatedly, with a logged reason, instead of being used with an uncertain state.

**Confirmed on the device** in [EXP-010](../learning/experiments/EXP-010-Device-Audio.md), also after the process of the Lab script was killed, and after a connection was lost while an interrupted sound was discarded. In a controlled test, a wake word during the boundary showed the red error ring and started no request. If the device behaves differently, this section is revised and reviewed again before 04.3. With voice disabled, none of this applies.

**[Issue #3](https://github.com/kjpou1/hic_svnt_nexus/issues/3) does not block this milestone.** Before `run-satellite`, a wake word starts nothing and shows the error ring [source]. Nexus's delay of up to 30 s between attempts probably explains the gap after a power cycle, but this is unconfirmed. It affects only the time until the connection exists. A smaller `max_delay` in the local configuration shortens it. The issue stays open.

## 9. Speech services

### Contracts

Defined in `voice/`, implemented in `inference/stt/` and `inference/tts/`. Both report failures as `busy`, `timeout`, `unavailable`, `invalid_response` or `service_error`, without text from the service.

| | STT | TTS |
|---|---|---|
| Request | WAV, 16 kHz, mono, PCM16 | Text and language |
| Result | Text and detected language | Format, and pieces of PCM16 |
| Endpoint | `POST /v1/audio/transcriptions` | `POST /stream` |
| Initial model | Whisper Large-v3-turbo | Qwen3-TTS 1.7B Base 8-bit |

- Both use a client like that of inference: a separate connection for each exchange, no proxies from the environment, no redirects.
- A transcript is JSON of at most 64 KiB, with a text and a language. Anything else is `invalid_response`.
- The language found by STT is passed to TTS. Configured at first: English, Italian and Spanish. Time and date phrases still exist in English only, so in other languages the model answers.

### Admission and time limits

Both servers compute one request at a time, and let others wait without telling them [source of the servers].

| | Rule |
|---|---|
| Places | **One for STT and one for TTS,** in the adapter, and so shared by all devices |
| If it is taken | **Refused at once** with `busy`, which leads to the error ring. Nothing is queued in Nexus, as for [inference](milestone-03-inference.md). A queue would use up the deadline unnoticed |
| Released | When Nexus has closed the exchange, whatever its result. Cleanup has 5 s of its own |
| Time limit | 10 s for STT and 20 s for TTS, for the whole exchange from admission to the last byte, but never beyond the deadline of the turn. Connecting may take 5 s of it |
| Repetition | None |

One Donkey never competes with itself, because its turns do not overlap. A second one may be refused; a queue is reconsidered when there is one.

**What a place does not say:**

- **`timeout` means that Nexus stopped waiting,** not that the service stopped, failed or was idle.
- After a cancelled or late request, Whisper still computes it to the end. Nexus's place is free, but the next request waits inside the server, and that time counts towards its limit. TTS ends within one generation step.
- Such requests cannot pile up quickly. The device ignores the wake word while it thinks, so each needs a new connection, a lost one, or the end of the device's 30 s.
- **Other programs are invisible.** While Language Study Hub or a script uses a service, a request of Nexus waits or ends in `timeout`. Nexus cannot tell this from a slow service, and does not claim to.
- The places do not cover the GPU, which Ollama uses too. Synthesis then takes about three times as long.

### Checks of synthesized audio

The reply is collected and checked completely before `audio-start`. If any check fails, nothing of it is played.

| Check | Rule | Otherwise |
|---|---|---|
| Response | Status 200, no content encoding, and headers that name `pcm_f32le`, 24000 Hz and one channel | `invalid_response`; for other statuses `unavailable` or `service_error` |
| Framing | Pieces may end anywhere, also within a sample: up to 3 bytes are kept for the next piece. At the end, none may be left | `invalid_response` |
| Size | At most 60 s, which is 5,760,000 bytes. Checked for each piece before it is kept | `invalid_response`, and the exchange is closed |
| Values | Every sample is finite. Finite values outside -1 to 1 are limited to that range | A single NaN or infinity: `invalid_response` |
| Content | At least 0.1 s, and not only zeros | `invalid_response` |
| End | HTTP reports a regular end of the body, within the time limit | `invalid_response`, or `timeout` |

**A regular end does not prove a complete reply.** Raw PCM has neither a length nor a mark for its end.

- If the server fails in the middle, it cuts the connection. HTTPX reports that as an error [measured], and nothing is played.
- If the response ends regularly but too early, it looks like a success [measured]. The model may also stop before the end of the text, or leave out words. **Nexus cannot detect either.**
- As a hint only, the record marks a reply as `suspiciously_short` if it has more than 40 characters for each second. In the measurements there were 18 to 22. Such a reply is still played.
- Proof would need a change of the server, such as a number of samples after the last piece. That is out of scope.

### Configuration

`[voice]` is off by default, and then nothing changes. It holds the limits of section 6, the languages, and `[voice.stt]` and `[voice.tts]` with their addresses and time limits. As for inference, activation requires loopback addresses for both services. Voice works without inference; Nexus then answers only what a skill recognizes.

**The reference voice stays outside Git,** as Kenneth decided. `/assets/` is ignored; the logos of the frontend are elsewhere and not affected. Each worktree and each installation needs its own copy. **Changed on 2026-12-29:** the later voice `donkey-reference-steady-1` is in the repository as `assets/en-donkey`; see [Milestone 05](milestone-05-multilingual-conversation.md#5-boundaries). The files below stay outside:

| File | Content | SHA-256, first 16 digits |
|---|---|---|
| `assets/donkey-reference-v5.wav` | 14.06 s, 48 kHz, stereo, PCM16, 2.7 MB | `a6cf29ab0df14f8b` |
| `assets/donkey-reference-v5.txt` | The exact words of the recording, in UTF-8 | `5976d45d33634aa4` |

`shasum -a 256 assets/*` shows whether a copy is the one that was measured. The settings are planned for 04.2 as follows. **Do not add them to `config/nexus.toml` before that:** unknown settings prevent the start.

```toml
[voice.tts]
base_url = "http://127.0.0.1:7500"
reference_audio = "assets/donkey-reference-v5.wav"  # relative to where Nexus is started
reference_text = "assets/donkey-reference-v5.txt"
```

Both files are read once, when Nexus starts. If voice is enabled and one is missing or unreadable, Nexus refuses to start with a message that names the setting.

### Privacy

- Nexus writes no audio, transcript or spoken text to a file, log or record. Bodies of failed responses are neither logged nor passed on.
- Audio crosses the local network between the Donkey and Nexus unencrypted and without authentication, as it does today.

**Privacy gate. No real household speech may reach a speech service before Kenneth has confirmed every item.** Until then, only synthetic speech is used. Checkpoint 04.1 is not affected: its audio stays in Nexus's memory. The result is recorded with 04.2.

| # | Prerequisite | How it is confirmed | On 2026-12-28, 13:10 |
|---|---|---|---|
| 1 | **Whisper logs no transcript and keeps no recording** | Review of its repository, and a restart from the reviewed version | The corrected version runs. It is uncommitted, and its review is not confirmed |
| 2 | **TTS logs and returns no text when it fails** | The same | The corrected version runs. It has tests, is uncommitted, and its review is not confirmed |
| 3 | **Recordings of the past are removed** | `/tmp/talkwithme-last.weba` does not exist, also not after a request | It does not exist |
| 4 | **STT and TTS can be reached from this computer only** | Started with `--host 127.0.0.1` and `QWEN3TTS_MLX_HOST=127.0.0.1`; checked with `lsof`, and from another computer | Both listen on 127.0.0.1, and refused connections to the network address of the computer. Not checked from another computer |
| 5 | **The same for Ollama,** which receives the transcripts | As above | **Exception decided by Kenneth:** Ollama stays reachable from the network on purpose |
| 6 | **A test phrase leaves no trace** | A synthetic sentence passes through both services, once with success and once with a failure. Then the logs and temporary folders are searched for it | `speech_privacy_check.py` found no trace in any of its 8 cases. **It still fails formally:** 48 protected `TemporaryItems` folders of macOS cannot be searched, and it does not know the exception for Ollama |

**Confirmed by Kenneth on 2026-12-28,** who accepted the limitations below and authorized the processing of their speech by the local speech services. The confirmation applies to these versions, identified by the SHA-256 of their files, first 16 digits:

| Service | File | SHA-256 |
|---|---|---|
| Whisper | `mlx_whisper_fastapi.py` | `3d2ec741cb17363d` |
| Qwen3-TTS | `server_qwen3TTS_mlx.py` | `582a560981a61ad8` |

Accepted limitations:

- `speech_privacy_check.py` ended with FAILED, for the two reasons in the table. **No trace was found, but 48 folders were not searched.**
- The check does not cover failures inside the models, memory, swap, backups, or files of the services in other folders.
- Reachability was tested from this computer only, with its network address.
- The corrections of both servers are uncommitted, and no separate review of them is recorded.
- Ollama receives transcripts of questions that no skill answers, and can be reached from the network, as decided.
- One real recording was sent before the confirmation, to an older version of the Whisper server; see [EXP-012](../learning/experiments/EXP-012-Listening.md#limitations).

- **Intended exposure:** loopback for Nexus and both speech services. Nexus requires loopback *addresses*, which says nothing about who else can reach a service. This is why items 4 and 5 are checked by hand.
- Language Study Hub calls the TTS server from the browser, also from another origin. If it needs access from the network, that is an exception which Kenneth decides and records.
- **Retention:** while Whisper works on a request, its audio is in a temporary file. The server deletes it afterwards, but a crash may leave it behind.
- A remaining path in the TTS server: errors outside synthesis are still logged by Uvicorn with their message. They concern the reference voice rather than the text, as far as the code shows. A rejected request (422) returns its input to the caller, but does not log it.
- The gate applies again after either server is changed or started differently.

## 10. Observability

One new kind of record, `voice_turn`, for each request of a device. It names its run by `run_id` and repeats nothing from it.

| Field | Content |
|---|---|
| Outcome | `answered`, `failure_spoken`, `no_speech`, `not_understood`, `failed`, `blocked`, `superseded`, `disconnected` or `stopped` |
| Failure | The stage and its fixed code |
| Stages | Offset and duration of listening, STT, run, TTS and sending |
| Audio | Seconds of recorded speech and of the reply, and why listening ended |
| Playback | `none`, `delivered`, `played`, `cut` or `unconfirmed`, and whether the reply was `suspiciously_short` |
| **Main measure** | From the end of speech to `audio-start`. The end is when the last voiced frame arrived, so the 800 ms of waiting are included |

- The type belongs to `voice/`; the harness and its records do not change.
- `to_json` checks the record like the others. It goes to the log. **The local file is deferred** by decision of Kenneth on 2026-12-29; see [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records).
- **It must not reach the LangSmith exporter,** which treats every record that is not a refusal as a run [code]. [ADR 0006](../adr/0006-optional-export-to-langsmith.md) covers request records only. Runs from voice are still exported if that is enabled, with the identifier of the device as `client_id`.
- The Activity reader counts unknown kinds as damaged [code], so it learns the new kind in the same checkpoint.

## 11. Checkpoints

Each needs its own authorization, review and acceptance. Automated tests use simulated devices and services. Physical checks are recorded separately.

### Checkpoint 04.1: device audio

Voice requests, bounded queue, playback, acknowledgements and recovery, and the [Experiment Lab](experiment-lab.md) for a device. No speech services, and no new dependency.

Two commits, reviewed separately: **04.1a**, the device audio runtime with the experiments and their script, and **04.1b**, the route and the page of the Lab. The criteria below belong to 04.1a; those of the Lab are in [its specification](experiment-lab.md#10-acceptance).

**Closed on 2026-12-28,** with the code at `1631f5f`, after independent reviews of both parts and the physical checks in [EXP-010](../learning/experiments/EXP-010-Device-Audio.md).

- [x] On the Donkey, a wake word is answered with a test sound, through an experiment of the Lab.
- [x] A wake word during a long sound cuts it and starts a new request. The time of each message is recorded.
- [x] An empty `transcript` closes the microphone.
- [x] Connection lost during playback, and during an interrupted reply; and Nexus restarted during playback (the Lab script was killed in 04.1a, and a complete Nexus in 04.1b). Each step of the [recovery boundary](#the-recovery-boundary) is confirmed, also with a wake word during it, and the next sound is audible.
- [x] Heartbeats continue while 60 s of audio are sent.
- [x] Automated: every row of the table in section 7, among them a stale acknowledgement from the last connection, and one repeated during the next playback; no error reaches a second playback; the state stays a single place.
- [x] Automated: full queue, by size and by number of pieces; an obsolete request sends nothing, also if it was waiting to send; `audio-stop` after every `audio-start`, or the connection ends and the next one sends it.
- [x] With voice disabled, the device behaves as before.

### Checkpoint 04.2: speech services

**Accepted by Kenneth on 2026-12-29.** Open criteria on the Donkey are not passed; they are deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation). The automated criteria were matched with their tests on 2026-12-29. Two trials with the real services are not recorded, and deferred too; see the [closure assessment](milestone-04-validation.md#10-criteria-at-the-closure).

The [detailed design](milestone-04-speech-services.md) makes this section and section 9 precise, and names where it differs from them.

Contracts, both adapters, configuration, activation rules, and experiments in the Lab for each service, with their times. The script can print a transcript and write a reply on request.

- [x] Automated: every row of the tables in section 9: admission, time limits, and the checks of audio, with samples split across pieces, leftover bytes, NaN and infinity, too much, empty and silent audio, and a cut connection.
- [x] Automated: unreachable services, malformed transcripts, cancellation, and no text in errors or logs.
- [ ] The script works with both real services and the approved voice. **Not recorded for the script,** deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation). The page of the Lab ran all samples with both services ([EXP-011](../learning/experiments/EXP-011-Speech-Services.md#from-the-page)), and conversations use the approved voice.
- [x] **The [privacy gate](#privacy) is passed** before real speech reaches a service, and its results are recorded.

### Checkpoint 04.3: conversation

**The functionality and the final code review are accepted by Kenneth on 2026-12-29.** Open criteria on the Donkey are not passed; they are deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation).

Detector contract with the WebRTC adapter, buffering, endpointing, pipeline, second engine, deadlines and cancellation. The Lab gets speech detection, endpointing and the pipeline. **Device event history and observability of the voice pipeline** are planned here too, and need their design together with this checkpoint. Adds `webrtcvad-wheels` as an optional dependency. **Silero is not part of this checkpoint and cannot delay it.**

- [ ] On the Donkey: the time without a model; a general question; a follow-up that needs the previous turn; one request in each configured language.
- [ ] In a quiet room, a wake word without a request ends quietly.
- [ ] At least 20 spoken requests, and 10 activations without speech, some of them with noise. Missed, cut, endless and invented requests are **counted and recorded** as the baseline for the comparison. There is no limit for errors caused by noise, because they are expected. Kenneth judges whether recognition and endpointing are acceptable **under normal household conditions.** If they are not, bringing the Silero adapter forward is reconsidered before this checkpoint is accepted.
- [x] Automated: each part of section 4 on its own; frames of 20 and 32 ms with a scripted detector; pieces of irregular size; no state of a detector reaches the next turn; an error of a detector is not silence.
- [x] Automated: every activation error, a missing library among them; nothing is imported while voice is disabled; the pipeline imports no adapter.
- [ ] Interrupting a reply starts a new turn.
- [ ] Each stopped service leads to the specified ending, and Nexus stays connected.
- [x] The browser chat works during a voice turn.
- [x] Automated: every row of the tables in section 6, among them a task that ignores its cancellation: the device is blocked, no conversation is created, and it recovers when the task ends.
- [x] Automated: the shared limits of section 5.

### Checkpoint 04.4: records and closure

- [x] Each stage and the main measure are visible in the log, and in Activity while persistent diagnostics are on. **Changed by Kenneth on 2026-12-29:** the standard file was required too; see [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records).
- [ ] A search of the files and logs after a live session finds no transcript, reply or audio, except transcripts and replies in the [diagnostic store](voice-diagnostics.md) that Kenneth turned on.
- [x] LangSmith receives no voice record (automated).
- [x] Validation record, [handoff](../handoffs/milestone04.md), and the study record are updated.
- [x] The standard and browser tests pass, the browser tests after a [correction of four tests](milestone-04-validation.md#3-automated-criteria).

### Follow-up: Silero and the comparison

Begins after 04.3 is accepted, or earlier if Kenneth brings it forward because of the results on the Donkey. It needs its own authorization. **Neither 04.3 nor 04.4, nor the closure of this milestone, waits for it.** It is recorded as [D10](../roadmap/deferred-work.md#d10-second-speech-detector-and-comparison), so that it is not lost.

1. **The Silero adapter,** `pysilero-vad` with a threshold of 0.5 to begin with. Contract, buffering, endpointing and pipeline should not change. If they must, the contract was wrong, and that is a result worth recording.
2. **Platforms.** Whether Intel Macs are supported is decided then: by a build that works, another package, or the clear activation error.
3. **Comparison,** in the [Experiment Lab](experiment-lab.md), which gets its own section for it then: the clips of [EXP-009](../learning/experiments/EXP-009-Voice-Design-Measurements.md), and then both detectors on the Donkey under equal conditions. Both adapters are kept afterwards.
4. **Raspberry Pi 5,** the intended computer for Nexus. For each detector: installation from the locked versions; the same decisions as on the Mac for the same clips; median and slowest time for a frame, time to create a detector, and memory; and heartbeats while Nexus listens.

| Raspberry Pi 5 | Known on 2026-12-28 |
|---|---|
| Kenneth's computer | Model B, 8 GB, Debian 12 with glibc 2.36, 4 KB memory pages. Its Python is 3.11, so `uv` has to provide 3.12 |
| Wheels | Both detectors have one that fits this system. Their libraries are aligned to 64 KB, so they also suit the kernel with 16 KB pages |
| **Not known** | **Whether either runs there, and how fast.** Nothing was installed or executed |

This concerns the detectors only. Nexus on the Raspberry Pi with Whisper, TTS and Ollama on another computer is refused today, because every service must have a loopback address. The heavyweight services stay on the MacBook, so **[D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer) is a mandatory prerequisite for deploying Nexus on the Raspberry Pi,** and has to include the speech services. It does not block the checkpoints of this milestone, which run on one computer.

**No target for the total waiting time is set.** From the parts measured, a short reply by a skill could start about 2.5 s after the end of speech, and one by the model a few seconds later. 04.4 replaces this estimate with measurements.

## 12. Components

| Component | Change |
|---|---|
| `devices/base.py`, `devices/manager.py`, `devices/wyoming/` | Voice requests, playback, acknowledgements, recovery |
| `voice/` | Pipeline, detector contract and its adapter in `voice/detectors/`, endpointing, buffering and conversion of audio, contracts, record |
| `inference/stt/`, `inference/tts/` | Adapters |
| `core/config.py`, `core/runtime.py` | Settings, activation, selection of the detector, ownership |
| `pyproject.toml`, `uv.lock` | The optional dependency `vad-webrtc` |
| `observability/`, Activity API and page | The new record |
| `lab/`, its route, script and page | The [Experiment Lab](experiment-lab.md) |
| `tests/fixtures/` | Simulated playback and services |
| **`harness/`** | **None.** `tests/unit/test_boundaries.py` keeps its rules, and `voice/` may import the harness, never the reverse |

The decisions of sections 3, 4, 5 and 7, and those that followed, are recorded in [ADR 0009](../adr/0009-voice-integration.md).

## 13. Known limitations

- WebRTC VAD takes noise for speech. Nexus may answer something that nobody said, or listen until the limit.
- One request at a time for each service. A second Donkey is refused, and other programs may cause a `timeout`.
- A complete reply cannot be told from one that ended regularly but too early.
- After a connection was lost during a reply, the device may be unavailable for up to 65 s.
- The browser chat and the Donkey share the model. If its limit of generations is reached, the later request is refused as busy and does not wait; see [D15](../roadmap/deferred-work.md#d15-shared-access-to-the-model).
- While Ollama generates for somebody else, synthesis takes about three times as long, and a turn may miss its deadline.
- An answer that was completed but not heard stays in the conversation.
- The microphone is closed until the reply plays, so a request cannot be corrected or stopped meanwhile.
- Accuracy of recognition at a distance has not been measured.
- **Real requests are refused because of their language:** 5 of 20 in [EXP-014](../learning/experiments/EXP-014-Household-Languages.md). One more was accepted in the wrong language, and answered in it. Accepted by Kenneth on 2026-12-29; see [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language).
- **The confidence limit is not settled.** The default is 0.85, and Kenneth uses 0.60 locally. Too few trials exist to change the default.

## 14. Learning

The [study progress document](../learning/agent-harness-engineering.md) changes when a checkpoint is accepted, by its own rules. Candidates for Teachable Moments:

1. **Turn-taking is a protocol between two state machines.** The device's silence about an interruption decides how audio must be sent (04.1).
2. **Input has to be checked before inference.** A model turns noise into a confident sentence (04.3).
3. **An abstraction is proved by its second implementation.** Two detectors differ in frames, state and results, and the contract hides all three (04.3 and the follow-up).
4. **More overlap can mean less speed.** One GPU serves the model and the voice (04.3).
5. **Completed, delivered, acknowledged and heard are four facts** (04.4).

No chapter or lesson about voice is known in the book or the course.

## Independent review

Kenneth passed on the result on 2026-12-28. Architecture, technologies, learning objectives and the four checkpoints were approved. No redesign was requested.

| Finding | Resolved in |
|---|---|
| P2: ambiguous acknowledgements, their bounds and a recovery boundary | Sections [7](#matching-played) and [8](#the-recovery-boundary): a single place instead of a list, and a boundary before `run-satellite` |
| P2: a stuck turn must not be bypassed | [Section 6](#cancellation): the device is blocked until the old task has ended |
| P2: admission to the speech services | [Section 9](#admission-and-time-limits): one place each, refusal, and what a timeout does not say |
| P3: completion of the audio stream | [Section 9](#checks-of-synthesized-audio) |
| P3: privacy as a prerequisite | [Section 9](#privacy): a gate with six items |

Also decided by Kenneth on that day: `/stream` with bounded buffering, the second engine, the reference voice outside Git, and corrections of both speech servers in their own repositories.

**Changed afterwards by Kenneth:** `pysilero-vad` had been approved provisionally as the first detector. After its build failed on an Intel Mac, WebRTC VAD comes first and Silero second, both behind one contract; see [section 4](#4-decision-speech-detection).

Kenneth accepted this direction, with two clarifications: WebRTC VAD is not the final choice, and D8 is mandatory before Nexus is deployed on the Raspberry Pi.

**Requested now:** final independent review of this document.
