# Milestone 04: from experiments to engineering decisions

- **Date:** 2026-12-29. **Belongs to:** the [closure of Milestone 04](../specifications/milestone-04-validation.md)
- **Code:** `666fff0`
- **Purpose:** for each significant finding of [EXP-010](experiments/EXP-010-Device-Audio.md), [EXP-011](experiments/EXP-011-Speech-Services.md) and [EXP-014](experiments/EXP-014-Household-Languages.md): what was observed, what was decided, where the solution is, what shows that it works, and what it does not solve
- **The experiments stay as they were written.** This document adds what came afterwards. [EXP-009](experiments/EXP-009-Voice-Design-Measurements.md), [EXP-012](experiments/EXP-012-Listening.md) and [EXP-013](experiments/EXP-013-Steady-Voice.md) are included where a decision really came from them

| Status | Meaning |
|---|---|
| **Solved** | Within the stated scope, with evidence from the device |
| **Mitigation** | Reduces the problem or limits its damage. The problem still exists |

| # | Finding | Status |
|---|---|---|
| [1](#1-an-old-acknowledgement-looks-like-a-new-one) | An old acknowledgement looks like a new one | **Solved** for the tested device |
| [2](#2-audio-arrives-late-and-then-together) | Audio arrives late, and then together | **Solved** for endpointing |
| [3](#3-whisper-invents-words) | Whisper invents words for sounds without speech | **Mitigation,** with known gaps |
| [4](#4-language-model-and-speech-synthesis-share-one-gpu) | Language model and speech synthesis share one GPU | **Mitigation** |
| [5](#5-the-language-is-sometimes-wrong) | The language is sometimes wrong or uncertain | **Mitigation** of the damage, and evidence. Not of the cause |
| [6](#6-the-voice-changed-from-answer-to-answer) | The voice changed from answer to answer | **Mitigation,** accepted by ear in English |
| [7](#7-a-failed-conversation-could-not-be-explained) | A failed conversation could not be explained | **Solved** while diagnostics are on |

## What came first

A decision that is older than an experiment is no response to it. The times are those of the commits on 2026-12-28, unless another day is named.

| Time | Commit | Step |
|---|---|---|
| 07:46 | `ad87c4b` | Specification and EXP-009: "Thank you." for silence, competition for the GPU, the second engine with 200 tokens, all time limits, the recovery boundary |
| 08:03 | `c06b9c4` | Decision: WebRTC VAD first, behind a neutral contract |
| 09:05 | `515d474` | EXP-010 begins; device audio is implemented |
| 11:38 | `5d5525f` | EXP-011 begins, with one trial round |
| 12:15 | `80f76d2` | Design of the conversation: 300 characters and 80 tokens, because of EXP-011. The complete run is committed at 12:48 |
| 13:05 | `b1ade77` | Listening is implemented, and EXP-012 begins |
| 14:33 | `2ceaba7` | The pause after the wake word; EXP-013 |
| 14:53 | `6ac5564` | The confidence limit, because of EXP-012 |
| 15:53 | `6a6157f` | Reasons, failure tone, Live Voice Trace |
| 16:02 | `c51fa56` | Persistent diagnostics |
| 29 December, 08:25 | `00a5651` | Probabilities of competing languages, after the first refusals of EXP-014 and before its comparison between speakers |

**So three things are often told in the wrong order:** speech detection and the second engine were not consequences of EXP-011. EXP-009 had led to them. EXP-011 confirmed the problems with more repetitions, and changed the *limits*.

## 1. An old acknowledgement looks like a new one

**1. Observation.** The Donkey sends `played` after each sound. After a lost connection, **a stale `played` arrived 2.62 s after the start of a new sound of 3 s,** and the right one at 5.84 s ([EXP-010](experiments/EXP-010-Device-Audio.md#3-part-a-the-protocol-of-the-device)). With a boundary, the next sound was acknowledged normally.

**2. Problem.** Nexus would take the end of an old sound for that of the new one. An answer that is still playing would count as finished or interrupted.

**3. Decision.** Before a device may make requests, Nexus sends an empty `audio-stop` and waits until every old acknowledgement has arrived. Any contradiction renews the connection. The [boundary](../specifications/milestone-04-voice.md#the-recovery-boundary) was specified from the source code of the firmware. **EXP-010 did not lead to it, but showed that it is necessary.**

**4. Code.** `VoiceLink._settle` in [`devices/wyoming/voice.py`](../../src/hic_svnt_nexus/devices/wyoming/voice.py), `_contradiction` and `_miss_acknowledgement` there. Related: [ADR 0007](../adr/0007-lending-devices-to-experiments.md).

**5. Validation.** On the device: recovery passed in every run of EXP-010, also after a complete Nexus was killed during a sound. In [EXP-014](experiments/EXP-014-Household-Languages.md), all 15 replies were confirmed as played. Automated: `test_repeated_acknowledgement_affects_one_later_reply_at_most`, `test_lost_connection_during_a_reply_recovers` in [`integration/test_device_voice.py`](../../tests/integration/test_device_voice.py).

**6. Limitations.** One device and one firmware version. Recovery may take up to 65 s. **Played is not heard.** Nexus killed during a *spoken answer* is still to be tried, in [step 8 of the session](../specifications/milestone-04-validation.md#6-the-session-with-the-donkey).

**7. Later.** Nothing is planned. Another device or firmware needs the same experiment.

## 2. Audio arrives late, and then together

**1. Observation.** The largest gap between two pieces was 0.658 s in one run and 0.619 s in another, although all 5.008 s of audio were complete ([EXP-010](experiments/EXP-010-Device-Audio.md#9-part-g-the-page-with-a-person)). An earlier figure in EXP-010 had been measured in the wrong place, and is corrected there.

**2. Problem.** A request ends after 0.8 s without speech. Measured by the clock, a slightly longer gap would look like silence and cut somebody off.

**3. Decision.** Endpointing counts **the length of the audio, and never the time of its arrival.**

**4. Code.** `Endpointing.add` in [`voice/endpointing.py`](../../src/hic_svnt_nexus/voice/endpointing.py) and `FrameCutter` in [`voice/audio.py`](../../src/hic_svnt_nexus/voice/audio.py).

**5. Validation.** Automated: `test_late_audio_is_no_silence`, `test_frames_do_not_depend_on_the_pieces` in [`unit/test_listening.py`](../../tests/unit/test_listening.py). On the device: listening ended 0.802 s and 0.797 s after the last speech ([EXP-012](experiments/EXP-012-Listening.md#results)).

**6. Limitations.** Whether device or network causes the gaps is unknown. If audio stops completely, another rule ends the request.

**7. Later.** Nothing is planned.

## 3. Whisper invents words

**1. Observation.**

| Source | Input | Result |
|---|---|---|
| [EXP-009](experiments/EXP-009-Voice-Design-Measurements.md#5-whisper-without-speech) | Silence, faint noise | "Thank you.", with a probability of the language of 0.36 and 0.28 |
| [EXP-011](experiments/EXP-011-Speech-Services.md#3-results) | The same, ten times each | **"Thank you." in 20 of 20,** as English |
| [EXP-012](experiments/EXP-012-Listening.md#recognizing-invented-words) | Silence, noise and a tone, 11 samples | An invented text each time, 0.20 to 0.53 |
| EXP-012 | Requests of Kenneth | 0.94 and more |
| EXP-012 | Probably the wake word alone | 0.33 to 0.64, and one sound at 0.79 |
| [EXP-014](experiments/EXP-014-Household-Languages.md#failures-of-the-language-identification), turn 6 | The wake word alone | An invented text in Czech, at **0.667** [Kenneth; the record says only "other"] |

**2. Problem.** Whisper has no answer for "nobody spoke". Without a check, an assistant answers a question that nobody asked. That happened in the first trials on the device.

**3. Decisions.** Several filters in the voice pipeline, all before the harness:

| Filter | Stops | Does not stop |
|---|---|---|
| Speech detection (WebRTC) | Silence | **Noise.** It took 23 of 24 clips without speech for speech ([EXP-009](experiments/EXP-009-Voice-Design-Measurements.md#3-speech-detection)) |
| Endpointing: 60 ms of speech within 100 ms to begin, 0.8 s without speech to end | Very short sounds | Longer ones |
| Lead-in: what ends within the first 1.8 s is kept, and Nexus waits up to 2 s for more | A wake sound that is taken for the request, **if a request follows** | A wake word alone. The sound itself then goes to Whisper |
| Minimum probability of the language | Most invented texts | Invented texts above the limit |
| Configured languages only | Invented texts in other languages, such as turn 6 | Invented texts in English, Italian or Spanish |
| Reason, and a failure tone | Nothing. It makes a refusal explainable and audible | |

- The decision for speech detection followed EXP-009. **That WebRTC is weak against noise was known and accepted;** see [the decision](../specifications/milestone-04-voice.md#4-decision-speech-detection).
- The lead-in and the confidence limit followed trials on the device in EXP-012.
- **The confidence limit uses the probability of the *language* as a sign for speech.** Whisper gives nothing better, but these are different questions.

**4. Code.** `is_speech` in [`voice/detectors/webrtc.py`](../../src/hic_svnt_nexus/voice/detectors/webrtc.py); `ListeningLimits` in [`voice/endpointing.py`](../../src/hic_svnt_nexus/voice/endpointing.py); `listen` in [`voice/listening.py`](../../src/hic_svnt_nexus/voice/listening.py); `_check_transcript` in [`voice/pipeline.py`](../../src/hic_svnt_nexus/voice/pipeline.py), with `only_lead_in` there; `FAILURE_TONE` in [`voice/tone.py`](../../src/hic_svnt_nexus/voice/tone.py). Settings: `ListeningConfig` in [`core/config.py`](../../src/hic_svnt_nexus/core/config.py) and `min_language_probability`.

**5. Validation.**

- On the device: requests directly after the wake word and after a pause are answered, and the wake word alone stayed quiet, **with the limit 0.85** ([EXP-012](experiments/EXP-012-Listening.md#acceptance-of-the-rule)). The number of trials was not recorded.
- Turn 6 of EXP-014 did not reach the harness. **It was refused because of its language, and not because of the limit of 0.60, which it passed.** The Donkey played a tone.
- Automated: `test_nothing_said_reaches_no_service`, `test_invented_words_are_not_answered`, `test_uncertain_language_is_audible_if_speech_went_on` in [`unit/test_voice_pipeline.py`](../../tests/unit/test_voice_pipeline.py); `test_pause_after_the_wake_word_does_not_end_listening`, `test_short_request_without_a_pause_is_not_lost` in [`unit/test_listening.py`](../../tests/unit/test_listening.py).

**6. Limitations.**

- **Invented texts and real requests overlap.** Turn 6 had 0.667 for words that nobody said. "Che ora sono?" had 0.377 and was a real question. No limit separates these two.
- An invented text in a configured language, above the limit, **would be answered.** With 0.60 instead of 0.85, this is more likely.
- With 0.85, turn 6 would have ended quietly, as uncertain and only a lead-in. With 0.60, a wake word alone can cause a tone.
- With steady noise, listening lasts up to 20 s.
- Speech from a television is speech for all of these filters.

**7. Later.** [D10](../roadmap/deferred-work.md#d10-second-speech-detector-and-comparison): Silero took 4 of the same 24 clips for speech instead of 23. [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language): **ask three questions separately:** was it speech, is the transcription good, and which language is it?

## 4. Language model and speech synthesis share one GPU

**1. Observation.** Medians of ten rounds, with a limit of 20 s ([EXP-011](experiments/EXP-011-Speech-Services.md#the-complete-run)):

| Reply | Idle | While Ollama generates | Factor |
|---|---|---|---|
| 26 characters | 0.783 s | 2.635 s | 3.4 |
| 101 characters | 1.783 s | 7.362 s | 4.1 |
| 337 characters | 4.864 s | 18.243 s, from 3 successes. **7 of 10 timed out** | At least 3.7 |
| 1000 characters | 15.378 s | **10 of 10 timed out** | |

Recognition took about twice as long under load. These services were warm, and the exact revision of the servers is uncertain; see [what the run does not show](experiments/EXP-011-Speech-Services.md#what-this-run-does-not-show).

**2. Problem.** A long answer during somebody else's generation cannot be spoken in time. The Donkey itself gives up after 30 s.

**3. Decisions.**

| Decision | Because of | Effect |
|---|---|---|
| A second `AgentEngine` with its own `GenerationPolicy` | **Not EXP-011.** Spoken answers need other instructions and limits; see [the decision](../specifications/milestone-04-voice.md#5-decision-a-second-agentengine) | It is the place where the following limits could be set for voice only |
| 80 tokens instead of 200, and an instruction for about 100 characters | **EXP-011** | Short synthesis. The length is a request to the model, not a rule |
| At most 300 characters are spoken, instead of 1000. A longer answer is not cut, but not spoken | **EXP-011**; see [the reasoning](../specifications/milestone-04-conversation.md#length-of-a-reply) | A hard limit |
| First the complete answer, then its synthesis, then playback | EXP-009: a stream had a gap of 0.59 s under load | **One turn never competes with itself** |
| 10 s for recognition, 20 s for synthesis, 25 s for the whole turn | The [specification](../specifications/milestone-04-voice.md#admission-and-time-limits), before EXP-011 | A slow service ends in a tone, and not in endless silence |
| One request at a time for each speech service; one common limit for generations | EXP-009 and [ADR 0004](../adr/0004-inference-provider-contract.md#7-admission-belongs-to-the-provider) | Refused at once instead of waiting |

**4. Code.** `_VOICE_GENERATION` in [`core/runtime.py`](../../src/hic_svnt_nexus/core/runtime.py) and `create_engine` there; `MAX_SPOKEN_CHARACTERS` in [`voice/pipeline.py`](../../src/hic_svnt_nexus/voice/pipeline.py), with `_DEADLINE` and the order in `_converse`; `collect_speech` in [`voice/speech.py`](../../src/hic_svnt_nexus/voice/speech.py); `SpeechService.exchange` in [`inference/speech.py`](../../src/hic_svnt_nexus/inference/speech.py).

**5. Validation.**

- In [EXP-014](experiments/EXP-014-Household-Languages.md#waiting-time), the 11 answers of the model had 31 to 134 characters, with a median of 49. **None came near 300.** Three were longer than the preferred 100. Their synthesis took 0.7 to 3.0 s.
- No turn missed a deadline. The median from the last speech until the reply was ready was 2.1 s for a skill and 3.0 s for the model. The slowest took 11.2 s, of which 6.8 s were spent in the model.
- Automated: `test_reply_is_spoken_completely_or_not_at_all`, `test_deadline_spans_everything_before_the_reply` in [`unit/test_voice_pipeline.py`](../../tests/unit/test_voice_pipeline.py); `test_both_engines_share_everything_but_their_policy`, `test_browser_chat_works_during_a_voice_turn` in [`integration/test_voice_conversation.py`](../../tests/integration/test_voice_conversation.py).
- **Not validated:** these limits with real services under load. EXP-014 did not record what else used the GPU, and the benchmark was not repeated.

**6. Limitations.** These decisions limit the work of a turn. **They do not solve the competition:** a long answer in the browser, or another program with Ollama, still slows down the Donkey. An allowed answer of 300 characters would then take about 18 s or more [estimate] and might fail. If the model is already in use, the Donkey says that it is busy. Nothing is coordinated or prioritized.

**7. Later.** [D12](../roadmap/deferred-work.md#d12-faster-voice-replies): playing speech while it is synthesized; the first audio came after about 1.2 s, also under load. [D15](../roadmap/deferred-work.md#d15-shared-access-to-the-model): waiting, priority and coordination. [D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer): services on other computers.

## 5. The language is sometimes wrong

**1. Observation.** [EXP-014](experiments/EXP-014-Household-Languages.md#comparison-between-kenneth-and-irene), with a limit of 0.60. Kenneth confirmed speakers and languages:

| Speaker, language | Probability of the spoken language | Language found |
|---|---|---|
| Kenneth, Spanish | 16.7 %, 11.7 %, 77.9 % | **1 of 3** |
| Irene, Spanish | 95.4 %, 99.6 %, 99.3 % | 3 of 3 |
| Kenneth, Italian | 69.9 %, 97.5 %, 97.5 % | 3 of 3 |
| Irene, Italian | 93.6 %, **37.7 %**, 99.1 %, 99.7 % | 4 of 4 |

- A real request in Spanish was taken for English at 62.5 %, **accepted, and answered in English.**
- A real request in Italian was understood ("Che ora sono?") and **refused** at 37.7 %.
- In [EXP-011](experiments/EXP-011-Speech-Services.md#3-results), the language was right every time. Those were clean, synthetic voices. **The laboratory did not predict the household.**

**2. Problem.** One number decides whether a request is answered and in which language. It can fail in both directions, and the wrong answer looks like a success.

**3. Decisions.**

| Decision | Status |
|---|---|
| The detected language goes with the request through harness, instructions and synthesis | Implemented **before** EXP-014, for [three languages](../specifications/milestone-04-conversation.md#the-language-of-a-turn) |
| A skill answers in the language of the phrase that it recognized, even if Whisper named another one | Before EXP-014. Mitigates wrong detection for time and date only |
| The limit is a setting. Kenneth lowered it locally to 0.60 | Setting: because of EXP-012. The value: during EXP-014 |
| The probabilities of all competing languages are kept | **Response to the first refusals of EXP-014** |
| The rule itself is not changed | Decided by Kenneth: too little evidence |

**4. Code.** `_check_transcript` in [`voice/pipeline.py`](../../src/hic_svnt_nexus/voice/pipeline.py) and `_reply` there; `RunRequest` in [`harness/context.py`](../../src/hic_svnt_nexus/harness/context.py); `language_instructions` in `_VOICE_GENERATION` in [`core/runtime.py`](../../src/hic_svnt_nexus/core/runtime.py); `Transcript.summarize_languages` in [`voice/speech.py`](../../src/hic_svnt_nexus/voice/speech.py); `WhisperTranscriber` in [`inference/stt/whisper.py`](../../src/hic_svnt_nexus/inference/stt/whisper.py); `QwenSynthesizer.synthesize` in [`inference/tts/qwen.py`](../../src/hic_svnt_nexus/inference/tts/qwen.py).

**5. Validation.**

- On the device: answers in all three languages were played. **Whether they were correct was not recorded.** The probabilities explained both errors above.
- Automated: `test_switching_languages_in_one_conversation`, `test_phrase_decides_the_language_of_a_skill`, `test_language_probabilities_are_recorded_and_decide_nothing` in [`unit/test_voice_pipeline.py`](../../tests/unit/test_voice_pipeline.py); `test_unusable_language_probabilities_do_not_cost_the_transcript` in [`unit/test_speech_adapters.py`](../../tests/unit/test_speech_adapters.py).
- **No improvement of recognition was made, and so none is claimed.**

**6. Limitations.** [No single limit corrects the known errors](experiments/EXP-014-Household-Languages.md#what-this-means-for-the-acceptance-policy), nor does comparing the configured languages only. Irene's Spanish was recognized better than Kenneth's in each sample, but three requests each do not support a statement about accents. 0.60 is a local value, and the default stays 0.85.

**7. Later.** [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language): a language for each device or speaker, and the language of the conversation. Collect more real turns first.

## 6. The voice changed from answer to answer

**1. Observation.** In the first conversation, pitch and inflection differed between similar answers [Kenneth]. [EXP-013](experiments/EXP-013-Steady-Voice.md#findings) measured seven short sentences in English:

| | Spread of the median pitch |
|---|---|
| Reference of that time, temperature 0.9 | 37 Hz |
| The same, temperature 0.6, 0.4 and 0.2 | 41, 68 and 46 Hz |
| Steadier references: candidates 1, 8 and 12 | **12,** 23 and 26 Hz |

**2. Problem.** A fixed seed makes only the *same* text sound the same. Less randomness did not help. The old reference was itself uneven, and the model seems to choose another part of its range each time [assumption].

**3. Decision.** Another reference voice, without a change of the server or of Nexus. Two results have to be kept apart:

- **Measured:** candidate 1 had the smallest spread of the four references.
- **Judged by ear:** Kenneth listened to it on the Donkey and chose it, as "voice B". A small spread alone does not say that a voice is good.

**4. Code.** The solution is a file and not code: `donkey-reference-steady-1`, named by `reference_audio` and `reference_text` in the local configuration. It is not part of the repository. `TextToSpeechConfig` in [`core/config.py`](../../src/hic_svnt_nexus/core/config.py) and `ReferenceVoice` in [`inference/tts/qwen.py`](../../src/hic_svnt_nexus/inference/tts/qwen.py) load it. The example configuration still names an older file.

**5. Validation.** The measurement above, once for each reference, and Kenneth's acceptance. All 15 spoken replies of [EXP-014](experiments/EXP-014-Household-Languages.md) used this voice, but no judgment was recorded there.

**6. Limitations.** Seven sentences, one run, English only, and a simple estimate of the pitch. **This does not guarantee a steady voice for every sentence or language.** Italian and Spanish are judged in [step 2 of the session](../specifications/milestone-04-validation.md#6-the-session-with-the-donkey). The new reference is a copy made from the old voice, and may have lost something of the original.

**7. Later.** No further experiments with the voice are planned. A sentence for each language could be measured the same way if a difference is heard.

## 7. A failed conversation could not be explained

**1. Observation.** In the first trials, the Donkey sometimes stayed silent, and nobody could say why [Kenneth]. In [EXP-012](experiments/EXP-012-Listening.md#correction-after-the-first-conversation), a first conclusion about the wake word was wrong, and was corrected only with more evidence.

**2. Problem.** Silence had many possible causes: nothing heard, uncertain language, a failed service, a missed deadline. The standard log contains no words, by design ([ADR 0006](../adr/0006-optional-export-to-langsmith.md)), so a wrong transcript could not be recognized as such.

**3. Decisions.**

| Decision | Answers |
|---|---|
| Each turn has its stages, with time and outcome, and a fixed code for its failure | Where did it end, and why? |
| A failure tone after speech that got no answer | Did Nexus notice me? |
| Device event history | What did the device do? |
| [Live Voice Trace](../specifications/milestone-04-conversation.md#live-voice-trace), in memory | What is happening now? |
| [Persistent diagnostics](../specifications/voice-diagnostics.md), local, off by default, with text, for a limited time | What happened this morning? |
| One set of settings for each turn, stored with it | With which configuration? |
| Comparison of configurations, probabilities of languages, copies by a click | What should be changed? |
| [Save, Save and Reload, Reload and Discard](../specifications/settings-page.md#3-actions) as separate actions | Is the change active? |

**Words stay in the trace and the diagnostic store.** They never reach the log, the request records or LangSmith ([ADR 0008](../adr/0008-local-diagnostic-content.md)). An explicit copy to the clipboard is the only other way out.

**4. Code.** `VoiceTurnRecord` in [`voice/models.py`](../../src/hic_svnt_nexus/voice/models.py), `StageRecord` there; `_Turn` in [`voice/pipeline.py`](../../src/hic_svnt_nexus/voice/pipeline.py); `VoiceTrace` in [`voice/trace.py`](../../src/hic_svnt_nexus/voice/trace.py); `DiagnosticStore` in [`observability/diagnostics.py`](../../src/hic_svnt_nexus/observability/diagnostics.py); `DeviceHistory` in [`observability/devices.py`](../../src/hic_svnt_nexus/observability/devices.py); `VoiceTuning` in [`voice/tuning.py`](../../src/hic_svnt_nexus/voice/tuning.py); `SettingsAdministration` in [`core/administration.py`](../../src/hic_svnt_nexus/core/administration.py). In the browser: [`frontend/js/activity/`](../../frontend/js/activity/) and [`frontend/js/settings/`](../../frontend/js/settings/).

**5. Validation.**

- **EXP-014 is the evidence:** it was written from stored turns, some of them after a restart of Nexus. They separate refused requests, skills, waiting for the model, synthesis and confirmed playback. The wrongly accepted Spanish request became visible only through Kenneth's knowledge of what was spoken.
- Automated: `test_stored_turn_explains_itself`, `test_nothing_waiting_or_running_is_stored_afterwards`, `test_stuck_disk_delays_nobody_and_memory_is_bounded` in [`unit/test_voice_diagnostics.py`](../../tests/unit/test_voice_diagnostics.py); `test_morning_failure_can_be_explained_in_the_evening`, `test_what_is_said_reaches_neither_request_records_nor_langsmith` in [`integration/test_voice_conversation.py`](../../tests/integration/test_voice_conversation.py); `test_a_turn_keeps_its_settings_during_a_reload` in [`unit/test_voice_pipeline.py`](../../tests/unit/test_voice_pipeline.py); `test_what_was_said_reaches_two_places_only` in [`unit/test_boundaries.py`](../../tests/unit/test_boundaries.py).
- An independent review found four defects, which are [corrected](../specifications/voice-diagnostics.md#findings-of-the-review). Changes after it await their review.

**6. Limitations.**

- **Diagnostics explain what Nexus did, and not whether an answer was right.** Of the 20 requests in EXP-014, 15 have confirmed playback, and at least one of these was answered in the wrong language.
- With diagnostics off, a turn is only in the log and, for a short time, in the event history.
- A turn that Nexus did not survive has no record of its own.
- The search of logs and files after real use is still open, in [the session](../specifications/milestone-04-validation.md#6-the-session-with-the-donkey).

**7. Later.** [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records): turns in the standard records. Judging whether answers are right belongs to [evaluation, D3](../roadmap/deferred-work.md#d3-evaluation-harness).

## What we learned

- **A laboratory finds mechanisms, and a household finds frequencies.** Clean voices gave the right language every time. Real speakers did not.
- **One number for three questions is not enough.** Speech, quality of the transcription, and language need separate signs.
- **A limit is not a solution.** Short answers fit into the time, but the GPU is still shared.
- **"Played" is not "right".** A success of the machine still needs somebody who knows what was asked.
- **Collect evidence before changing a rule.** Both easy corrections of the language rule would have failed for Kenneth's Spanish. The probabilities showed that before anything was built.
