# ADR 0009: voice integration

Status: records decisions that Kenneth Pouncey accepted one by one on 2026-12-28 and 2026-12-29, with the approved specifications of Milestone 04. They are implemented. Written on 2026-12-29; this text itself has not been reviewed yet.

## Context

A person speaks to a Donkey and hears an answer. Nexus already had a harness that answers text ([ADR 0002](0002-harness-execution-architecture.md)) and a connection to the device. Between them were missing: noticing speech, understanding it, speaking, and knowing what the device has played.

- Speech recognition, synthesis and the language model run as separate services **on one computer with one GPU.**
- The device gives up 30 s after a request, acknowledges sounds without naming them, and serves one client.
- What is said in a household is private.

The rules are in the [voice](../specifications/milestone-04-voice.md), [speech service](../specifications/milestone-04-speech-services.md) and [conversation](../specifications/milestone-04-conversation.md) specifications. The [architecture](../architecture.md) shows the result, and the [execution flow](../learning/nexus-execution-flow.md) the code. This record explains the choices.

### Before or after the evidence

| Basis | Decisions |
|---|---|
| **Design and existing rules,** before any voice experiment | Harness independence (1); service contracts (3) |
| **[EXP-009](../learning/experiments/EXP-009-Voice-Design-Measurements.md),** made for the design | Second engine (2); collected synthesis and the time limits (4); WebRTC first (5) |
| **Source code of the firmware,** confirmed later by [EXP-010](../learning/experiments/EXP-010-Device-Audio.md) | Acknowledgement and recovery (6) |
| **Changed by [EXP-011](../learning/experiments/EXP-011-Speech-Services.md)** | 300 instead of 1000 characters, 80 instead of 200 tokens (4) |
| **Changed by trials on the Donkey,** [EXP-012](../learning/experiments/EXP-012-Listening.md) | Pause after the wake word, confidence limit (5, 7); reasons, tone and diagnostics (8) |
| **Added because of [EXP-014](../learning/experiments/EXP-014-Household-Languages.md)** | Probabilities of competing languages (7) |

The path from each finding to its solution is in the [engineering findings](../learning/milestone-04-engineering-findings.md).

## Decisions

### 1. Voice is a channel outside the harness

The `VoicePipeline` turns audio into a `RunRequest`, consumes the events of the run, and turns the answer into audio. The harness knows neither Wyoming, audio, Whisper, synthesis nor FastAPI.

- **Problem:** voice needs much that no other channel needs, and the harness must stay usable for all of them.
- **Alternatives:** audio steps inside the harness would tie it to one channel. A separate voice agent would duplicate routing, skills and history.
- **Why:** a capability is added once, and works in every channel.
- **Consequences:** errors of recognition are solved before the harness and not in it. The pipeline has to keep its own conversations, limits and cancellation.
- **Evidence:** import rules in `tests/unit/test_boundaries.py`. For voice, the harness gained only optional fields for a language (7).
- **Limitation:** conversation handling on the server exists only in the voice pipeline. It is shared when another channel needs it ([D14](../roadmap/deferred-work.md#d14-conversations-for-further-channels)).

### 2. Two pipelines, one harness, two engine objects

The runtime creates one `AgentEngine` for text and one for voice, from the same router, skills, provider and conversation store. Only their `GenerationPolicy` differs. Each device has a conversation of its own, separate from those of the browser.

- **Problem:** a spoken answer has to be short and without formatting. An engine has exactly one policy.
- **Alternatives:** *one policy for both* would give voice up to 1024 tokens with Markdown. *A policy in each request* would change the accepted contract for one client. *Shortening the text afterwards* would speak something else than the conversation contains. *A `TextPipeline` class* was rejected on 2026-12-29, because symmetry alone is no reason.
- **Why:** an engine has no state between runs, so a second one duplicates nothing.
- **Consequences:** both share one limit for generations. A later request is refused as busy and does not wait.
- **Evidence:** [EXP-009, section 6](../learning/experiments/EXP-009-Voice-Design-Measurements.md#6-two-engines-with-shared-parts), with unmodified classes; now `test_both_engines_share_everything_but_their_policy`.
- **Limitation:** nothing coordinates or prioritizes the clients ([D15](../roadmap/deferred-work.md#d15-shared-access-to-the-model)).

### 3. Speech services behind contracts of the consumer

`voice/` defines `SpeechToText` and `TextToSpeech`. Adapters for local servers with Whisper (MLX) and Qwen3-TTS (MLX) implement them, and only the activation knows them. This follows [ADR 0004](0004-inference-provider-contract.md).

| | Rule |
|---|---|
| Ownership | The runtime owns the HTTP client and one adapter of each kind. The calling task owns the exchange |
| Admission | One place for each service. If it is taken: `busy`, without a queue |
| Time | 10 s for recognition, 20 s for synthesis, 25 s for everything after the last speech |
| Cancellation | Closes the connection and returns the place. `CancelledError` is never translated |
| Errors | A fixed code, never text of the service |
| Address | This computer only |

- **Alternatives:** *models inside Nexus* would bring heavy dependencies and block it. *A queue* would use up the deadline unnoticed. *Repeating* a failed request would do the same.
- **Why:** services can be exchanged, and fail without taking Nexus down.
- **Consequences:** a second Donkey that speaks at the same moment may be refused.
- **Evidence:** EXP-011: within the limits on an idle computer, and the event loop was never blocked for more than 16 ms. Tests over real connections with simulated services.
- **Limitations:** **a timeout means that Nexus stopped waiting, and not that the service stopped.** Whisper finishes an abandoned request. Only one adapter of each kind exists, so the contracts are not proven to be neutral. Services on another computer are deferred ([D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer)), which blocks the Raspberry Pi.

### 4. One step after the other, with short answers

The recording is transcribed completely, the harness answers completely, and the reply is synthesized completely. Only then does the Donkey play it. Synthesis uses the streaming endpoint, but Nexus collects the stream.

- **Problem:** the first sound should come early, but language model and synthesis compete for the GPU, and half a sentence is worse than a tone.
- **Alternatives:** *playing at once* saves most of the wait for long replies, but had a gap of 0.59 s under load, and may fail in the middle of a sentence. *The batch endpoint* cannot be cancelled: a short request after an abandoned long one took 13.64 s, instead of 1.04 s.
- **Length:** an instruction asks for about 100 characters, the model gets 80 tokens, and **more than 300 characters are not spoken.** An answer is never cut silently. The first design had 200 tokens and 1000 characters; EXP-011 showed that 1000 characters timed out in 10 of 10 cases under load, and 337 in 7 of 10.
- **Consequences:** a turn never competes with itself, and a failure is known before the first sound. The wait grows with the length of the reply.
- **Evidence:** in EXP-014, the reply was ready after a median of 2.1 s with a skill and 3.0 s with the model. The longest had 134 characters, and synthesis took at most 3.0 s.
- **Limitations:** this limits the work, and **does not solve the competition.** Another client can still slow a turn down, and 300 characters are not confirmed under load. Streaming to the Donkey is the first follow-up ([D12](../roadmap/deferred-work.md#d12-faster-voice-replies)). The contract already yields pieces, so the adapter would not change.

### 5. Speech detection behind a neutral contract, WebRTC first

A detector says yes or no for each frame. Buffering, endpointing and the turn are separate parts. Endpointing counts the length of the audio, never the time of its arrival.

- **Problem:** Whisper invents words for silence and noise, so speech has to be found first.
- **Alternatives:** *Silero* was clearly better in EXP-009: 4 false starts in 24 clips without speech, instead of 23. Kenneth reported that it could not be built on an Intel Mac, and it had not been used with the Donkey. *An automatic fallback* between both would hide which one was used.
- **Why:** WebRTC was proven with the device, and the contract keeps the choice open.
- **Consequences, accepted knowingly:** WebRTC removes silence, but takes noise for speech. Further checks are needed after recognition (7).
- **Evidence:** EXP-012: listening ended 0.8 s after the last speech, as intended. A sound directly after the wake word made it necessary to wait up to 2 s for the real request.
- **Limitation:** with steady noise, listening lasts up to 20 s. Silero and a comparison are deferred ([D10](../roadmap/deferred-work.md#d10-second-speech-detector-and-comparison)).

### 6. One open playback, and no trust after a contradiction

At most one playback is open on a connection. If an acknowledgement does not fit, the connection is renewed, and nothing is accepted before all old sounds have ended.

- **Problem:** `played` has no identifier, so an old one looks like a new one.
- **Alternative:** a list of expected acknowledgements. After a single wrong one, every later match would be wrong.
- **Consequences:** completed, delivered, acknowledged and heard stay four different facts. **Nexus never claims that somebody heard an answer.** A device has one turn at a time, and is blocked if an old one does not end.
- **Evidence:** EXP-010: without the boundary, a stale acknowledgement arrived during the next sound.
- **Limitation:** recovery may take up to 65 s. One device and one firmware version were tested.

### 7. The language is judged in the pipeline and passed on as a neutral field

Whisper names the language and its probability. The pipeline accepts a request only in a configured language and above a limit. The language then goes with the request: the model gets an instruction, a skill answers in the language of its phrase, and synthesis speaks accordingly.

- **Problem:** three languages in one household, within one conversation; and invented words that must not be answered.
- **Alternatives:** *a language fixed for each device* would prevent switching. *Letting the model choose* is not reliable after turns in another language, and synthesis needs the language anyway. *A rule about particular invented sentences* would fail with the next one.
- **Why:** acceptance belongs to voice, because only there can a request be invented. The language itself belongs to any channel, so the harness has optional fields for it.
- **Consequences:** the limit is a setting. Its default is 0.85; 0.60 is a local value of Kenneth for the physical tests.
- **Evidence:** EXP-014: the language was found in 11 of 13 requests whose language is known.
- **Limitations: the probability of a language is no measure for speech or for a good transcription.** An invented text had 66.7 %, and a real question 37.7 %. One request in Spanish was accepted as English and answered in English. No single limit corrects this. The policy stays until there is more evidence ([D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language)).

### 8. Every turn explains itself, with one set of settings

A turn records its stages, their outcomes and a fixed reason. It takes an immutable snapshot of the settings at its beginning, and keeps it until its end. If somebody has spoken and gets no answer, the Donkey plays a tone.

- **Problem:** silence had many possible causes, and settings may change while a turn runs.
- **Alternatives:** *reading settings when needed* could mix old and new values in one turn. *A general framework for reloading* was not needed for a few plain values. *Text in the standard records* was rejected in [ADR 0006](0006-optional-export-to-langsmith.md).
- **Consequences:** the record of a turn has no field for words. What was said exists only in a live trace in memory and in local diagnostics that somebody turns on, by [ADR 0008](0008-local-diagnostic-content.md). Settings that own a connection need a restart. Secrets stay out, by [ADR 0003](0003-inference-configuration-and-secret-management.md).
- **Evidence:** EXP-014 was reconstructed from these records, also after a restart.
- **Limitations:** they explain what Nexus did, and not whether an answer was right. A wrongly accepted language looks like a success. Without diagnostics, a turn is only in the log and briefly in the event history ([D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records)).

## Consequences as a whole

- Voice can be turned off completely, and then nothing of it exists.
- One turn is simple to follow and to cancel. The price is waiting time.
- The harness can still be extracted as a package.
- The physical validation of interruptions, stopped services and a killed Nexus is recorded in the [closure of Milestone 04](../specifications/milestone-04-validation.md), and was not complete when this was written.

## Reconsider when

- Replies commonly need more than 3 s of synthesis (4).
- A second device or a background task makes refusals common (2, 3).
- Normal household use shows unacceptable recognition or endpointing (5, 7).
- The services move to another computer (3).
- Another channel needs conversations on the server (1).
- A voice has to confirm an action with consequences, so that it matters who spoke (7).

## Related documents

- [Settings page](../specifications/settings-page.md) and [persistent voice diagnostics](../specifications/voice-diagnostics.md): the rules behind decision 8.
- [ADR 0005](0005-delivery-deadlines-and-connection-isolation.md): separate connections, and services on this computer only.
- [ADR 0007](0007-lending-devices-to-experiments.md): how the Lab borrows a device.
