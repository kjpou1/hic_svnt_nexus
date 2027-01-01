# Checkpoint 04.3: the first conversation

**Status:** detailed design, 2026-12-28. **approved** after independent review of `d1afabd`. **Step 1** was tried on the Donkey in [EXP-012](../learning/experiments/EXP-012-Listening.md). **Step 2 is implemented,** and Kenneth has talked with the real Donkey in English. **Step 3 is implemented** and was used on the real Donkey in [EXP-014](../learning/experiments/EXP-014-Household-Languages.md). Kenneth accepted the functionality on 2026-12-29. The review of the code is accepted, and the remaining physical criteria are deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation). The [privacy gate](milestone-04-voice.md#privacy) was confirmed on 2026-12-28, with documented limitations.
**Code baseline:** `922b81a`, branch `feature/voice-integration`.
**Belongs to:** [Milestone 04](milestone-04-voice.md). Its sections 4 to 10 are approved and stay authoritative. This document only adds what they leave open, and [section 8](#8-differences-and-decisions) lists every difference.

## 1. Goal

Kenneth says the wake word and "What time is it?" to the Donkey, and hears the answer. After that come Italian and Spanish, and then everything else in 04.3.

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

The first is examined in two steps, because **a speech detector says that somebody speaks, and not what is said:**

| | Shows | Does not show |
|---|---|---|
| **Before the gate:** `listening`, once with the wake word alone and once with a request after a pause | Whether the audio begins with something like speech, how long it lasts, and whether listening would end before the request | That this is the wake word. It may be its end, another voice or a noise |
| **After the gate:** `live-recognition` | What Whisper understands there | |

- If listening ends too early, endpointing ignores a lead-in of the measured length. This needs no knowledge of its content.
- Only if transcripts really begin with the wake word, the pipeline removes it. The word is known from the request. This belongs to the channel, and not to the harness.
- What is not confirmed is not built.

For the second risk, the Lab gets one sentence with a time for each language, and Kenneth listens.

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

`inference/` and the protocol code in `devices/wyoming/` do not change. `harness/` gets four optional fields for the [language](#the-language-of-a-turn), and learns nothing about voice. The pipeline gets its parts as contracts: `SpeechToText`, `TextToSpeech`, `DetectorFactory`, an engine, and a function that creates a conversation.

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
- **Language:** see [below](#the-language-of-a-turn).
- **Conversation:** as approved. If the store has discarded it, `ConversationNotFoundError` leads to a new one, once.
- **Obsolete turns, endings and limits:** the tables of [section 6](milestone-04-voice.md#6-a-turn), unchanged.
- **Shutdown:** `NexusRuntime.stop()` first ends the turns, with 5 s, and then the supervisor. Today the supervisor cancels everything at once, so a turn could not send its `audio-stop` any more.

### Failing closed

If it is uncertain whether earlier work has ended, the device gets the error ring, and never a second turn.

| Situation | What a request gets |
|---|---|
| A turn fails, or has a defect | The [failure tone](#the-failure-tone) if somebody has spoken, and otherwise the error ring; for this turn only. The worker goes on |
| An earlier turn is still ending after its cancellation | As approved: it is accepted if that turn ends within 5 s, and gets the error ring otherwise |
| **The device is blocked,** because a turn did not end | The error ring, at once, until that turn has ended |
| **The worker has crashed,** and its restart is pending | The error ring, at once. **Nothing waits for the restart,** and a refused request is never taken up later |
| Nexus stops | Nothing is accepted any more |

- **The state of a device outlives its worker:** the turn that is active, and whether requests are accepted. A crash closes the device first, then refuses a waiting request and cancels the active turn. The next worker accepts requests only after that turn has really ended. So a crash cannot lead to two turns either.
- **Refusals are bounded, and not only harmless.** The handler may not send, because the reader calls it. So each device has **one refusal task at most, and one place** for the request that it has to refuse next:
  - A request that arrives meanwhile takes the place of the one waiting there. That one was already closed by the session, so nothing is owed to it.
  - The handler starts the task only if none exists. The task empties the place and ends. Each refusal has 5 s.
  - If a refusal does not end, no second task is started. Requests then get no answer until the device gives up after its 30 s.
  - For each device, there are thus never more than one worker, one turn, one waiting request, one refusal task and one waiting refusal, however many requests arrive. A shutdown ends the refusal tasks like the turns.

### The language of a turn

The language is detected by Whisper, and used in three places:

```text
Whisper "it" ─> pipeline: configured? ─> RunRequest.language ─> RunContext.language ─> GenerationPolicy: "Answer in Italian." ─> model
                     │
                     └─ words ─> PhraseRouter: Italian phrase ─> SkillCall(language="it") ─> DateTimeSkill ─> SkillResult.language
                                                                                                                       │
TTS <─ response.language, or else the detected one <─────────────────────────────── AssistantResponse.language <───────┘
```

**The contract changes, all optional.** Without them, everything behaves as today:

| Type in `harness/` | New | Used by |
|---|---|---|
| `RunRequest`, and with it `RunContext` | `language: str \| None = None`, the language of the message if the client knows it | Generation, and any skill that needs it |
| `GenerationPolicy` | `language_instructions: Mapping[str, str]`, empty by default. `build_request` adds the one for the language of the run to the system prompt | The voice engine |
| `SkillResult` | `language: str \| None = None`, the language of its text. Since [Milestone 05](milestone-05-spoken-datetime.md#one-response-two-representations) also `spoken_text` | The engine |
| `AssistantResponse` | `language: str \| None = None`, taken from the skill | The pipeline |

- **Nothing here is about voice.** A messenger or a browser with a language setting could use the same fields. The browser chat sends none; the end of its stream gets one more field, which it ignores.
- **For a skill, the phrase decides.** Who asks "Che ore sono?" gets an Italian answer, even if Whisper took it for Spanish, and in the browser too. No new routing: `PHRASES` gets Italian and Spanish rules, and each rule passes its language as an argument. The skill has its texts, names of days and months in a small table, and needs no `locale`.
- **For the model, an instruction decides.** "In the language of the user" is not enough, because after two English turns the model may stay with English. Nexus cannot check whether the model obeys. `AssistantResponse.language` therefore stays empty for its answers, and TTS gets the detected language.
- **Failures and "unsupported" are spoken in the language of the turn.** The harness already names them by code, so the pipeline has a small table of fixed sentences: seven codes and "unsupported", in three languages. The messages of the harness stay English. If a failure is caused before a language is known, there is only the [failure tone](#the-failure-tone).
- A language that is not configured is answered with the [failure tone](#the-failure-tone). Nexus starts only with languages for which these texts exist: `en`, `it` and `es`.
- The history is shared by all languages. Switching does not begin a new conversation, so a follow-up may refer to an answer in another language.
- The detected language is written to `voice_turn`. It is one of the configured codes or "other".

### The failure tone

Approved by Kenneth on 2026-12-28, because silence after a question cannot be told from a defect.

| Situation | Donkey |
|---|---|
| No speech, or Whisper found no words | Quiet |
| Whisper is unsure of the language, and only the lead-in was heard | Quiet, because it was probably the wake sound |
| Whisper is unsure, but speech went on after the lead-in | **Tone** |
| A language that is not configured | **Tone** |
| STT, the run or TTS fails without a spoken message, the reply is too long, or the deadline has passed | **Tone** |
| The run fails with a message | Spoken, as before |
| Listening itself fails, so it is unknown whether somebody spoke | The error ring, as before |
| The device is blocked, or the connection is lost | No tone is possible |
| **Somebody interrupts the turn, or Nexus stops** | **Never a tone** |

- Two falling notes, 0.44 s together. Nexus calculates them, so they need neither TTS nor a language.
- **It is played like a reply, with `VoiceRequest.play`,** once for each request and by its turn. So the same rules apply: a request that was closed plays nothing, a cancelled tone still sends `audio-stop`, and a wake word cuts it.
- It replaces the error ring, because a request has only one end.
- **Known limits:** a television may cause a tone. A very short question that ends within the lead-in, with an unsure language, still ends quietly.

### Length of a reply

| | Approved before | Now, provisionally |
|---|---|---|
| Characters of a spoken reply, **hard limit** | 1000 | **300** |
| Characters, **preferred** | None | **About 100** |
| Tokens for a voice answer | 200 | **80** |
| Instruction | One to three sentences | One short sentence of about 100 characters, two if needed; no formatting |

The contract of `TextToSpeech` keeps its 1000 characters. **The preferred length is only an instruction to the model,** which cannot count characters. Nothing is enforced or cut there, and the record contains the number of characters, so the instruction can be judged.

**An answer is spoken completely or not at all.** Nexus never shortens it:

| Case | Spoken | In the conversation |
|---|---|---|
| The model reaches 80 tokens | The fixed message of `answer_truncated`, which says that the answer was cut off | Nothing, as the harness does today |
| A complete answer has more than 300 characters | A fixed message that says so, and the code `reply_too_long` in the record. Until 2027-01-01, only the [failure tone](#the-failure-tone) | The complete, unchanged answer |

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
- **The preferred length works in both cases:** 101 characters took 1.8 s idle and at most 7.8 s under load. This is why about 100 is the aim, and 300 only the limit.

**How far this evidence goes:**

| | |
|---|---|
| Warm measurements | All ten rounds. They are the basis of everything above |
| **Not cold starts** | The two values marked `first`. Both servers had been running for a long time, and had served other requests. No cold start was measured in this run |
| **Uncertain revision of the servers** | Both processes were started before the last change of their files. The checksums in the evidence were calculated from the files, so they do **not** identify the code that was measured |

The run is kept as it is, and is not repeated for this reason.

### Details of the implementation

- **The beginning of a request:** the firmware sends 800 ms of silence first, and then a sound may follow that is as long as a short question. Speech that ends within the first 1.8 s is therefore kept for 2 s, and used only if no more speech follows. If Whisper is less than 85 % sure of the language, the words are not used, because it invents words for sounds; the [failure tone](#the-failure-tone) says when this is audible. Kenneth accepted both after trials on the Donkey; see [EXP-012](../learning/experiments/EXP-012-Listening.md#acceptance-of-the-rule).
- **The outcome `disconnected`** means that the session closed the request. That is a lost connection, or a microphone that went silent.
- **The main measure ends when the reply is handed to the connection,** directly before `audio-start` is sent. The contract of a voice request does not report the sending itself.
- **`delivered` is not recorded.** While a reply is sent or awaits its acknowledgement, its playback is `unconfirmed`.
- **The voice engine has its own instructions.** `inference.system_prompt` applies to the browser chat only.
- If a worker crashes, the request of its active turn gets no error ring. The device gives up after its 30 s.

## 5. Configuration

```toml
[voice]
enabled = false               # true only after the privacy gate is confirmed
languages = ["en", "it", "es"]  # the default

[voice.vad]
detector = "webrtc"

[voice.vad.webrtc]
mode = 2
```

- `enabled` needs `voice.stt`, `voice.tts`, `voice.vad` and a device. Anything missing prevents the start, as approved.
- **`enabled` is also the technical side of the privacy gate.** Without it, no code path sends microphone audio to a service, in the pipeline or in the Lab.
- **The detector is loaded if `[voice.vad]` exists,** also while `enabled` is false, because `listening` needs it before the gate. Without the section, nothing is imported. This makes the [approved rule](milestone-04-voice.md#selection-and-dependencies) for disabled voice more precise.
- The settings come with commit 1, before the pipeline. Until commit 2, `enabled` allows `live-recognition` and nothing else.
- **`min_language_probability` and `[voice.listening]`** (`end_silence`, `lead_in`, `lead_in_pause`) are settings, because they depend on the device, the room and the speaker. Conversations and the experiments of the Lab use the same values.
- The other limits of a turn are constants at first, and become settings when somebody has to change one.

## 6. Lab experiments

All borrow the device and use no harness.

| Experiment | Chain | Reports | Needs the gate |
|---|---|---|---|
| **`listening`** | Wake word, detector, endpointing | When something like speech began and ended in the audio, length, reason, time until the decision, share of voiced frames. **Not what was said** | **No.** Audio stays in memory |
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

**Which history?** "No text" is a rule for everything that observes: the device event history, `voice_turn`, the other records, logs, LangSmith and saved results. **It does not concern the conversation history** that the harness needs to understand a follow-up. As in the browser chat, that one contains questions and answers, in memory only, within the existing limits of turns and conversations, and it is lost when Nexus ends.

### Live Voice Trace

Approved by Kenneth on 2026-12-28, before the rest of this section, to make trials on the Donkey explainable. **It is an exception to "no text",** beside the [persistent diagnostics](voice-diagnostics.md) that came later and are independent of it: it shows what was said and answered, for as long as somebody has turned it on.

| | |
|---|---|
| **Shows** | For each turn: wake word; length and format of the audio, and why listening ended; whether Whisper got it; transcript, language, confidence; accepted or rejected, and why; the text for the harness; skill or model; the text and language for TTS; playback. Each stage has its time and outcome: `completed`, `rejected`, `failed` or `interrupted` |
| **Also shows** | Rejected transcripts, which are otherwise kept only by the persistent diagnostics, if those are on |
| **Names** | Turn, run and settings revision. The log names the same turn |
| **Off by default** | *Start trace* in Activity. A turn that began before is not part of it |
| **Limits** | 30 minutes, the latest 20 turns, 4000 characters for each text. In memory only. No audio |
| **Stop** | Deletes everything in Nexus at once, also of a turn that is still running, and in the page before Nexus has answered. The time limit and the end of Nexus do the same |
| **The page forgets too** | When another page or tab is shown, when it is closed, and when Nexus does not answer |
| **Access** | As for the settings: this computer and this page only, answers are not cached |
| **Never** | In the log, records, saved results, device events or LangSmith |

- **It cannot slow down a turn.** A turn leaves its texts in memory and never waits. Everything else is described only when the page asks.
- `voice/trace.py` holds it. `GET /api/voice/trace`, `POST /api/voice/trace/start` and `/stop`.
- **Every turn that was not answered has a stage and a reason,** also without a trace: `no_speech_detected`, `no_words`, `language_uncertain`, `language_not_configured`, `newer_request`, `request_closed`, `nexus_stopped`, `earlier_turn_unfinished`, `not_acknowledged`, `unsupported`, or the code of the failure. The log shows it as `reason`.
- The device event history is shown below the trace for now. If a wake word is missing there, the request did not reach Nexus.

**Beside it:** [Persistent Voice Diagnostics](voice-diagnostics.md), off by default, so that a failure can also be explained hours later. They change the order of the remaining steps in [section 9](#9-order-and-acceptance).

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

Decided by Kenneth on 2026-12-28:

| # | Approved before | Decision |
|---|---|---|
| 1 | 1000 characters, 200 tokens | **At most 300 characters, provisionally, and about 100 preferred; 80 tokens.** The benchmark confirms 300 on an idle computer, but [not under load](#what-the-benchmark-says-about-300-characters). Committed answers are never cut silently |
| 2 | Records in 04.4 | **Event history, turn records and their view in Activity come with 04.3.** 04.4 validates and closes |
| 3 | Results of the Lab contain everything | Live transcripts are allowed after the gate, **on the page only,** and excluded from saved results, logs and LangSmith |
| 4 | Fail closed if the pipeline crashes or does not end | **Unchanged** |
| 5 | Times and dates in English only; `harness/` does not change | **Three languages from end to end.** The harness gets four optional fields that belong to no channel |

Clarified after the architectural review:

| Asked for | Resolved in |
|---|---|
| How the language reaches harness, policy, skills and TTS | [The language of a turn](#the-language-of-a-turn) |
| Pending refusals must be bounded | [Failing closed](#failing-closed) |
| What `listening` can show about the wake word | [Section 2](#2-two-risks-to-settle-first) |
| Which history contains no transcripts | [Section 7](#7-observability) |

Not included, as decided: a new routing framework, and another complete benchmark.

## 9. Order and acceptance

| Commit | Contains | Then on the Donkey |
|---|---|---|
| **1** | Detector, framing, endpointing, `listen()`, the settings of `[voice]`; `listening` in Lab, script and page; `live-recognition` in Lab and page | `listening`, before the gate |
| **2** | Pipeline, second engine, shutdown, `voice_turn` in the log. English only, `harness/` unchanged | **"What time is it?"**, once the gate is confirmed |
| **3** | [The language of a turn](#the-language-of-a-turn): the four fields, phrases and texts in Italian and Spanish | The three languages, and switching between them |
| **4a** | Reasons and stage outcomes, failure tone, Live Voice Trace, device event history | Real conversations, explained by the trace |
| **4b** | *Voice turns* in Activity, from the [persistent diagnostics](voice-diagnostics.md#8-activity) (done). `speaking` and the record in the file are [deferred](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records) | The remaining physical criteria |

One independent review, after commit 4b. **State on 2026-12-29:** all steps were reviewed, with their corrections up to `c672e61`, and accepted. While working, only affected tests run; the full suite runs once before each push.

**First conversation (commit 2):**

- [ ] "What time is it?" is answered audibly and correctly, 5 times out of 5 in a quiet room, without a model.
- [ ] With Ollama stopped, it still works.
- [x] The log has the time of each stage, and neither transcript nor reply.

**Three languages (commit 3):**

- [ ] On the Donkey: the time, the date, a general question and a spoken failure in English, Italian and Spanish. Each answer is in the right language and pronounced as such, as judged by Kenneth.
- [ ] On the Donkey: consecutive turns in one conversation, English, Italian, Spanish and English again, with the time and with general questions. One follow-up refers to an answer in another language.
- [x] Wrongly detected languages are counted and recorded, as other errors of recognition are.
- [x] Automated: the same sequence with simulated services. Each request to the model has the instruction for its language only, and TTS gets the right language.
- [x] Automated: an Italian phrase that was detected as Spanish is answered in Italian. One o'clock, every day and every month are right in all three languages.
- [x] Automated: without a language, requests to the model and answers in the browser chat are the same as before. `test_boundaries.py` keeps its rules for `harness/`.

**Explainable turns (commit 4a):**

- [x] Automated: every rejection and failure names its stage and reason, and is audible or quiet as in the [table](#the-failure-tone).
- [x] Automated: a newer request, a lost connection and an interrupted tone play no tone.
- [x] Automated: stopping the trace, its time limit and its size remove the texts, also those of a running turn. The page forgets them at once.
- [x] Automated: no text of a turn is in the log, a record, the device events or a `repr`.
- [x] Automated: other computers and other websites get neither the trace nor the device events.
- [ ] On the Donkey: the tone is audible, and is not taken for an answer.
- [ ] On the Donkey: for ten requests, among them a wake word alone and an interruption, the trace explains what happened.

**Checkpoint:** the criteria of [04.3](milestone-04-voice.md#checkpoint-043-conversation) apply unchanged, and in addition:

- [x] Automated: a gap of 0.7 s in the arrival of audio is not silence.
- [x] Automated: with `enabled = false`, the pipeline does not exist and `live-recognition` is refused with 409.
- [x] Automated: a shutdown during a reply sends `audio-stop` before the connection closes.
- [x] Automated: every row of [failing closed](#failing-closed). In particular, a request during the restart of a crashed worker gets the error ring at once and is not taken up later, and no turn begins while an old one still runs.
- [x] Automated: 1000 requests to a blocked device, while a refusal cannot be sent, never lead to more than one refusal task and one waiting request.
- [x] Automated: an answer of 300 characters is spoken completely. One of 301 is not spoken at all, and stays complete in the conversation. All fixed texts of Nexus fit.
- [x] Automated: the page shows turns with and without a run, in three browsers. That `voice_turn` in the standard file changes no totals moved to [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records).
- [x] Automated: a saved result and the log contain no text of a live transcript.
- [x] Automated: `voice_turn` does not reach the LangSmith exporter (that it reaches the standard file moved to [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records)); a text placed in the transcript and the reply appears in no log, record, device event history or `repr`. It does appear in the conversation, where a follow-up finds it.
- [ ] Nexus with voice enabled is killed during a reply. After the next start, the next request is answered (left open by EXP-010).

## 10. Learning

| Topic | Shown by |
|---|---|
| **Harness or application?** The harness gets text and returns text. Microphone, silence, speech and deadlines of a room belong to the application around it. The test is what the harness has to learn: nothing about sound, and only that a message has a language, which is true for every channel | Section 3 |
| **A second engine is a second policy, not a second agent.** State lives in the run and the store, so two instances share everything but instructions and limits | [Section 5 of Milestone 04](milestone-04-voice.md#5-decision-a-second-agentengine) |
| **Deterministic before inference.** The first answer needs no model, so it is fast, testable, and works while Ollama is stopped. The wake word shows how a detail of the channel can silently defeat it | Section 2 |

Which chapters of *Claude Code from Source* treat these has not been checked for this design.
