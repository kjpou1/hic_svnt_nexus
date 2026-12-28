# Checkpoint 04.3: the first conversation

**Status:** detailed design, 2026-12-28. Kenneth accepted its direction in principle, with [four decisions](#8-differences-and-decisions) that this version includes. **It awaits its independent review, and nothing is implemented.**
**Code baseline:** `922b81a`, branch `feature/voice-integration`.
**Belongs to:** [Milestone 04](milestone-04-voice.md). Its sections 4 to 10 are approved and stay authoritative. This document only adds what they leave open, and [section 8](#8-differences-and-decisions) lists every difference.

## 1. Goal

Kenneth says the wake word and "What time is it?" to the Donkey, and hears the answer. Everything else in 04.3 comes after that.

```text
Donkey ─> WyomingSession ─> VoicePipeline ─> listen() ─> STT ─> AgentEngine (voice) ─> TTS ─> play() ─> Donkey
          exists            new              new         exists   exists, 2nd instance   exists  exists
```

The time is answered by a skill, without a model. From the warm medians of EXP-011, on an idle computer: 0.8 s of silence, 0.9 s STT and 0.8 s TTS, so **about 2.5 s** from the end of speech to the first sound [estimate].

## 2. Two risks to settle first

Both come from existing evidence, and either would break "What time is it?".

| Risk | Why | Consequence if true |
|---|---|---|
| **The wake word is part of the audio** | In [EXP-010](../learning/experiments/EXP-010-Device-Audio.md#5-part-c-with-a-person), 5 s of audio arrived within 4.2 s, so the first part is older than the request | A pause after the wake word ends listening before the question. Or the transcript is "Donkey, what time is it?", which the phrase router does not match as a whole. The model then answers that it does not know the time |
| **"14:05" is spoken badly** | The skill answers `It is 14:05.`, and no such text has been synthesized yet | The answer is correct but hard to understand |

The first is **measured before the pipeline is written**, with the experiment `listening`. If it is confirmed, the pipeline handles it, not the harness: endpointing ignores a measured lead-in, and a leading wake word, known from the request, is removed from the transcript. If it is not confirmed, neither is built. For the second, the Lab gets one sentence with a time, and Kenneth listens.

## 3. Components

| Module | Contains |
|---|---|
| `voice/vad.py` | `VoiceActivityDetector` and `DetectorFactory`, as approved |
| `voice/detectors/webrtc.py` | The only module that imports `webrtcvad`, from the optional dependency `vad-webrtc` |
| `voice/audio.py` | Cuts pieces into frames; keeps the 300 ms before speech, and the recording |
| `voice/endpointing.py` | Durations and decisions. Counts **audio time, not arrival time**, because pieces arrive up to 0.66 s late |
| `voice/listening.py` | `listen(request, detector, limits) -> Heard`: combines the three. **Used by the pipeline and by the Lab**, so experiments test what conversations use |
| `voice/pipeline.py` | The turn, its limits, cancellation and record |
| `core/runtime.py`, `core/speech.py`, `core/config.py` | Activation, the second engine, ownership |
| `devices/manager.py` | Passes the existing `on_voice_request` to its sessions |

`harness/`, `inference/`, and the protocol code in `devices/wyoming/` do not change. The pipeline gets its parts as contracts: `SpeechToText`, `TextToSpeech`, `DetectorFactory`, an engine, and a function that creates a conversation.

`Heard` contains why listening ended (`end_of_speech`, `limit` or `no_speech`), when the last voiced frame arrived, the seconds before and of speech, and the recording, which `repr` does not show.

## 4. The pipeline

One supervised worker for each device, and at most one turn.

```text
on_voice_request(request)          called by the reader; stores the latest request, or refuses it
worker:  wait for a request
         └─ turn task:  listen ─> stop_listening ─> STT ─> run ─> TTS ─> play
            the turn ends            ─> write the record, wait for the next
            the request is closed    ─> cancel the turn; if it does not end, block the device
```

- **Nothing awaits after a request was answered.** `play`, `end_quietly` and `fail` close the request as their last act. A turn that then finishes without suspending cannot be cancelled by the worker that notices the closing.
- **One deadline,** 25 s after the last voiced frame, spans STT, run and TTS. It is an `asyncio.timeout_at` in the turn, which consumes the run, and never spans a `yield` of the pipeline.
- **Language:** the reply uses the detected language. Fixed texts of Nexus, which are answers of skills, failures and "unsupported", are English and are spoken as English.
- **Conversation:** as approved. If the store has discarded it, `ConversationNotFoundError` leads to a new one, once.
- **Obsolete turns, endings and limits:** the tables of [section 6](milestone-04-voice.md#6-a-turn), unchanged.
- **Shutdown:** `NexusRuntime.stop()` first ends the turns, with 5 s, and then the supervisor. Today the supervisor cancels everything at once, so a turn could not send its `audio-stop` any more.

### Failing closed

If it is uncertain whether earlier work has ended, the device gets the error ring, and never a second turn.

| Situation | What a request gets |
|---|---|
| A turn fails, or has a defect | The error ring, for this turn only. The worker goes on |
| An earlier turn is still ending after its cancellation | As approved: it is accepted if that turn ends within 5 s, and gets the error ring otherwise |
| **The device is blocked,** because a turn did not end | The error ring, at once, until that turn has ended |
| **The worker has crashed,** and its restart is pending | The error ring, at once. **Nothing waits for the restart,** and a refused request is never taken up later |
| Nexus stops | Nothing is accepted any more |

- **The state of a device outlives its worker:** the turn that is active, and whether requests are accepted. A crash closes the device first, then refuses a waiting request and cancels the active turn. The next worker accepts requests only after that turn has really ended. So a crash cannot lead to two turns either.
- The handler may not send, because the reader calls it. It therefore gives the refusal to a small task that the pipeline owns, with the existing time limit for a message. A newer request closes the older one, so at most one refusal per device has something to send. A shutdown ends these tasks like the turns.

### Length of a reply

| | Approved before | Now, provisionally |
|---|---|---|
| Characters of a spoken reply | 1000 | **300** |
| Tokens for a voice answer | 200 | **80** |
| Instruction | One to three sentences | One or two short sentences, no formatting |

The contract of `TextToSpeech` keeps its 1000 characters.

**An answer is spoken completely or not at all.** Nexus never shortens it:

| Case | Spoken | In the conversation |
|---|---|---|
| The model reaches 80 tokens | The fixed message of `answer_truncated`, which says that the answer was cut off | Nothing, as the harness does today |
| A complete answer has more than 300 characters | Nothing. The error ring, and the code `reply_too_long` in the record | The complete, unchanged answer |

The second case is rare with 80 tokens, but possible. If the records show it regularly, the numbers are corrected, and the text is not cut.

#### What the benchmark says about 300 characters

The complete run of EXP-011 has ten rounds. Seconds until the whole reply was synthesized, with a limit of 20 s:

| Characters | Idle: median, slowest | While Ollama generates without a pause |
|---|---|---|
| 101 | 1.8, 1.9 | 7.4, 7.8 |
| 337 | 4.9, 5.2 | **`timeout` in 7 of 10;** the others 18.2 to 20.0 |
| 1000 | 15.4, 15.9 | `timeout` in 10 of 10 |

- **Idle, 300 characters are confirmed:** about 4.3 s [estimate], far below both limits. This is the normal case, because the model has finished its answer before its synthesis begins.
- **Under load, they are not confirmed.** Between the two measured lengths, 300 characters come to about 18 s or more [estimate], so some replies would end in `timeout` and the error ring. This needs somebody else's generation at the same time, such as a long answer in the browser chat.
- About 200 characters would leave a margin under load too: at the slowest rate measured for 101 characters, they take 15 s [estimate]. **The review may prefer that.** This document keeps 300, as decided.

**How far this evidence goes:**

| | |
|---|---|
| Warm measurements | All ten rounds. They are the basis of everything above |
| **Not cold starts** | The two values marked `first`. Both servers had been running for a long time, and had served other requests. No cold start was measured in this run |
| **Uncertain revision of the servers** | Both processes were started before the last change of their files. The checksums in the evidence were calculated from the files, so they do **not** identify the code that was measured |

The run is kept as it is, and is not repeated for this reason.

## 5. Configuration

```toml
[voice]
enabled = false               # true only after the privacy gate is confirmed
languages = ["en", "it", "es"]

[voice.vad]
detector = "webrtc"

[voice.vad.webrtc]
mode = 2
```

- `enabled` needs `voice.stt`, `voice.tts`, `voice.vad` and a device. Anything missing prevents the start, as approved.
- **`enabled` is also the technical side of the privacy gate.** Without it, no code path sends microphone audio to a service, in the pipeline or in the Lab.
- The settings come with commit 1, before the pipeline. Until commit 2, `enabled` allows `live-recognition` and nothing else.
- The limits of a turn are constants at first, and become settings when somebody has to change one.

## 6. Lab experiments

All borrow the device and use no harness.

| Experiment | Chain | Reports | Needs the gate |
|---|---|---|---|
| **`listening`** | Wake word, detector, endpointing | When speech began and ended in the audio, length, reason, time until the decision, share of voiced frames | **No.** Audio stays in memory |
| **`live-recognition`** | The same, then STT | In addition: transcript, language, time | **Yes:** `voice.enabled` |
| **`speaking`** | One fixed sentence, TTS, playback | Time to synthesize, result of the playback | No |

**The transcript of a person exists on the open page only.**

- Its event is marked as live. It goes to no log and no record, and LangSmith gets nothing from the Lab at all.
- *Save result* removes its text, and keeps language, times and the number of words.
- **`live-recognition` is not offered by the script,** because the output of a terminal is easily redirected to a file. Our own evidence is made that way. `listening` and `speaking` are.

## 7. Observability

| | Content | Kept |
|---|---|---|
| **Voice turn** | The record `voice_turn` of [section 10](milestone-04-voice.md#10-observability) | Log and local file. **Never LangSmith:** the runtime gives it to the file writer only |
| **Device event history** | The existing events of the `EventBus`, and the end of each turn with its outcome. No audio, no text | The latest 200 for each device, in memory. `GET /api/devices/{id}/events` |

The history answers "what did the Donkey just do?", and the record answers "how long did each stage take?". The history has one subscriber, like the event log.

### In the frontend

| Page | Shows |
|---|---|
| **Activity** | A section *Voice turns*: time, device, outcome, playback, and the time from the end of speech to the first sound. The details show each stage, and link to the run |
| **Overview** | The event history, on the card of the device |

- **A turn is not another request.** It contains a run, which has its own record. The answer of the Activity API therefore gets a separate list, `voice_turns`, for the chosen period. Requests, their groups, token totals and success rate stay as they are, and nothing is counted twice.
- Turns without a run, such as `no_speech` or `blocked`, are visible only here. This is why they need a list of their own.
- The filters for model and outcome belong to requests and do not affect the list. The page says so.
- *Delivered*, *played* and *cut* keep their meaning from [section 7](milestone-04-voice.md#7-playback-and-its-acknowledgement). Nothing says "heard".

## 8. Differences and decisions

Decided by Kenneth on 2026-12-28, after the first version of this document:

| # | Approved before | Decision |
|---|---|---|
| 1 | 1000 characters, 200 tokens | **300 and 80, provisionally.** The complete benchmark confirms 300 on an idle computer, but [not under load](#what-the-benchmark-says-about-300-characters). Committed answers are never cut silently |
| 2 | Records in 04.4 | **Event history, turn records and their view in Activity come with 04.3.** 04.4 validates and closes |
| 3 | Results of the Lab contain everything | Live transcripts are allowed after the gate, and excluded from saved results, logs and LangSmith |
| 4 | Fail closed if the pipeline crashes or does not end | **Unchanged.** The first version proposed that requests wait for a restart. That was rejected |

Added by this version and not discussed yet: `live-recognition` is missing from the script (section 6), and `reply_too_long` leads to the error ring (section 4).

## 9. Order and acceptance

| Commit | Contains | Then on the Donkey |
|---|---|---|
| **1** | Detector, framing, endpointing, `listen()`, the settings of `[voice]`; `listening` in Lab, script and page; `live-recognition` in Lab and page | `listening`, before the gate: is the wake word in the audio? |
| **2** | Pipeline, second engine, shutdown, `voice_turn` in the log | **"What time is it?"**, once the gate is confirmed |
| **3** | `speaking`, device event history, record in the file, *Voice turns* in Activity | The remaining physical criteria |

One independent review, after commit 3. While working, only affected tests run; the full suite runs once before each push.

**First conversation (commit 2):**

- [ ] "What time is it?" is answered audibly and correctly, 5 times out of 5 in a quiet room, without a model.
- [ ] With Ollama stopped, it still works.
- [ ] The log has the time of each stage, and neither transcript nor reply.

**Checkpoint:** the criteria of [04.3](milestone-04-voice.md#checkpoint-043-conversation) apply unchanged, and in addition:

- [ ] Automated: a gap of 0.7 s in the arrival of audio is not silence.
- [ ] Automated: with `enabled = false`, the pipeline does not exist and `live-recognition` is refused with 409.
- [ ] Automated: a shutdown during a reply sends `audio-stop` before the connection closes.
- [ ] Automated: every row of [failing closed](#failing-closed). In particular, a request during the restart of a crashed worker gets the error ring at once and is not taken up later, and no turn begins while an old one still runs.
- [ ] Automated: an answer of 300 characters is spoken completely. One of 301 is not spoken at all, and stays complete in the conversation. All fixed texts of Nexus fit.
- [ ] Automated: `voice_turn` changes neither the number of requests nor the token totals in Activity. The page shows turns with and without a run, in three browsers.
- [ ] Automated: a saved result and the log contain no text of a live transcript.
- [ ] Automated: `voice_turn` reaches the file and not the LangSmith exporter; a text placed in the transcript and the reply appears in no log, record, history or `repr`.
- [ ] Nexus with voice enabled is killed during a reply. After the next start, the next request is answered (left open by EXP-010).

## 10. Learning

| Topic | Shown by |
|---|---|
| **Harness or application?** The harness gets text and returns text. Microphone, silence, speech and deadlines of a room belong to the application around it. The test is that `harness/` does not change | Section 3 |
| **A second engine is a second policy, not a second agent.** State lives in the run and the store, so two instances share everything but instructions and limits | [Section 5 of Milestone 04](milestone-04-voice.md#5-decision-a-second-agentengine) |
| **Deterministic before inference.** The first answer needs no model, so it is fast, testable, and works while Ollama is stopped. The wake word shows how a detail of the channel can silently defeat it | Section 2 |

Which chapters of *Claude Code from Source* treat these has not been checked for this design.
