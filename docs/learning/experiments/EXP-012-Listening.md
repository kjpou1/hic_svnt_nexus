# EXP-012 — Listening to a Person through the Donkey

- **Date:** 2026-12-28
- **Checkpoint:** Milestone 04, 04.3, step 1
- **Status:** First runs. **The rule for the beginning of a request was accepted by Kenneth on 2026-12-28;** see [its acceptance](#acceptance-of-the-rule). The baseline of 04.3, with counted requests, is still open
- **Operator:** Kenneth, from the Lab page. **Analysis:** Claude
- **Revision:** the code of step 1, before it was committed
- **Evidence:** [`listening`](EXP-012/listening.jsonl) and [`live-recognition`](EXP-012/live-recognition.jsonl), as saved from the page. They contain no words of the person, only their number

## Question

Does Nexus notice when a person begins and ends to speak, and is the wake word part of the audio?

## Results

Donkey with firmware `2026.12.19.174208`, WebRTC VAD in mode 2, default limits. One run each.

| | `listening` | `live-recognition` |
|---|---|---|
| Audio older than the request | 0.827 s | 0.847 s |
| Speech began in the audio at | 0.80 s | 0.80 s |
| Length of the speech | 2.06 s | 2.78 s |
| End decided after the last speech | 0.802 s | 0.797 s |
| Why listening ended | `end_of_speech` | `end_of_speech` |
| Recognition | | 0.629 s, English, 9 words |

- **Listening ended by itself,** after the intended 0.8 s without speech.
- The detector found no speech in the first 0.8 s. **The first conclusion from this was wrong;** see [below](#correction-after-the-first-conversation).

## Correction after the first conversation

At first, this document concluded that the wake word is not heard, because the first 0.8 s are quiet. **They are quiet because the firmware puts 800 ms of digital silence before each request** (`LEAD_IN_MS` in `src/hassmic/main.c`, at the installed commit `c1e88a44`). What the microphone heard begins only afterwards, with the end of the wake word.

Five requests of Kenneth on the same day, with the voice pipeline of `5aa73b7`:

| Turn | Speech | Result | From the last speech to the reply |
|---|---|---|---|
| 1 | 1.54 s | Answered | 2.24 s |
| 2 | 1.50 s | Answered | 2.14 s |
| 3, with a pause after the wake word | **0.78 s** | **Not understood; listening ended before the request** | |
| 4 | 2.44 s | Answered | 2.17 s |
| 5 | 1.84 s | Answered | 2.16 s |

- In all of them, speech began about 0.8 s into the audio, directly after the silence of the firmware.
- In turn 3, a sound of 0.78 s was taken for the whole request. It is probably the wake sound of the device or the end of the wake word [assumption]. The firmware's own comments describe that its sound was taken for speech in this way.
- In the four answered turns, the skill recognized the question, so the transcripts did not begin with the wake word.
- **First attempt:** speech that ended within the first 1.8 s of the audio was ignored. Of six requests with this rule, five were answered, and pauses no longer ended listening. **The sixth, spoken directly after the wake word, was lost** [Kenneth]. The recordings contained questions of only about 0.7 s [estimate], as long as the sound in turn 3. So the length cannot tell them apart.
- **Rule now:** such speech is kept, and listening goes on for up to 2 s after it. If more speech follows, only that is the request. If not, the first speech was the request.
- **What this costs:** a short question without a pause is answered about 1.2 s later. A pause of more than 2 s after the sound ends listening too early again. After a wake word alone, the sound itself is sent to the speech recognition, which may invent words for it. The last point needs a trial.
- Kenneth also found that the voice sounds different in each answer; see [EXP-013](EXP-013-Steady-Voice.md).

### Acceptance of the rule

Kenneth accepts the rule only when all three cases are established on the Donkey.

| Case | Required | First trial with `2ceaba7` |
|---|---|---|
| Request directly after the wake word | It is answered | Not separately recorded |
| Request after a pause | It is answered, and not cut off | Not separately recorded |
| **Wake word alone** | **The Donkey stays quiet** | **Failed:** the Donkey answered words that nobody had said [Kenneth] |

The third is the main risk. The rule sends the first sound to Whisper if nothing follows, and Whisper invented "Thank you." for silence and noise in 20 of 20 cases of [EXP-011](EXP-011-Speech-Services.md).

### Recognizing invented words

The server already reported how sure it is of the language, and Nexus ignored it. Measured on 2026-12-28 with the running server:

| Audio | Confidence |
|---|---|
| Requests of Kenneth on the Donkey, from the log of the server | 0.94 and more |
| Synthetic speech, short and medium, in English, Italian and Spanish | 0.998 and more |
| Probably the wake word alone (two trials) | 0.44 and 0.56 |
| The sound of turn 3 | 0.79 [assumption: matched by its language, "cs"] |
| Silence, white noise, and a tone (11 samples) | 0.20 to 0.53, **each with an invented text of 10 characters** |

**Rule:** below 0.85, a request ends quietly, whatever its text says. Nothing depends on particular words. The value is written to the log as `language_probability`. The three cases have to be tried again with it.

**Second trial:** Kenneth set the wake sound of the device from "On" to "Automatic", with which the firmware sends silence instead of its sound, and used the rule above. After the wake word alone, the Donkey now stayed quiet [Kenneth]. The log of the speech recognition has four requests from this time, with a confidence of 0.33, 0.47, 0.49 and 0.64. So a sound still reached it, and **the rule for the confidence kept the Donkey quiet.** Whether the wake sound was already "Automatic" for all four was not recorded.

**Accepted:** Kenneth then confirmed that requests directly after the wake word and after a pause are both answered. All three cases are established, with the wake sound on "Automatic". The number of trials was not recorded, so this is no measured rate. The counted baseline of 04.3 stays open.

The risk is a real request that is ended quietly, for example a very short one or one in a mix of languages.

## Limitations

- Two runs, one person, one room. What was said, and whether there was a pause after the wake word, was not recorded. The table above answers whether a pause ends listening too early.
- **`live-recognition` ran before the privacy gate was confirmed,** because `voice.enabled` was already set. The recording went over loopback to the Whisper server, whose process was started before the last correction of its file. That version may have written the transcript to its terminal. No new recording was found in the temporary folders, but this was no complete check. Kenneth decided that no further real speech is sent before the gate is confirmed.
