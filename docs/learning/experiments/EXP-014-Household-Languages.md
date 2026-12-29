# EXP-014 — Three Languages in the Household

- **Date:** 2026-12-29, 07:38 to 09:20
- **Checkpoint:** Milestone 04, 04.3, step 3
- **Status:** Measurements complete, and **accepted by Kenneth as baseline evidence** on 2026-12-29. Who spoke in which turn is not recorded yet
- **Speakers:** Kenneth and Irene, with the physical Donkey. **Analysis:** Claude
- **Revision:** at first `64f7ff4` or older, and `00a5651` from 09:06 on [assumption: from the restart of Nexus and the first stored probabilities]
- **Evidence:** [`turns.jsonl`](EXP-014/turns.jsonl), from the persistent diagnostics. It holds measurements only: no transcript, no reply, no audio

## Questions

1. Do requests in English, Italian and Spanish work from the wake word to the spoken answer?
2. How often is a real request refused because of its language, and why?
3. How long does somebody wait?

## Setup

WebRTC VAD in mode 2, end of speech after 0.8 s, Whisper large-v3-turbo, `qwen3.5:9b`, Qwen3-TTS with the steady voice. Both speech servers are the versions of the [privacy gate](../../specifications/milestone-04-voice.md#privacy). **Kenneth lowered `min_language_probability` from 0.85 to 0.60 after the first turn.**

## Results

| | |
|---|---|
| Requests | 20 |
| **Playback confirmed** by the Donkey | **15:** 7 in Italian, 4 in English, 4 in Spanish |
| **Answer verified as correct** | **Not recorded** for any turn |
| Refused because of the language | **5** |
| Failed services, missed deadlines, unconfirmed playback | 0 |

| # | Time | Detected | Confidence | Limit | Most probable | Result | Answered by | Waiting time |
|---|---|---|---|---|---|---|---|---|
| 1 | 07:38:01 | en | 0.67 | 0.85 | not recorded | **Refused:** unsure |  |  |
| 2 | 07:44:52 | en | 0.83 | 0.60 | not recorded | Answered | Model | 7.0 s |
| 3 | 07:45:07 | en | 0.97 | 0.60 | not recorded | Answered | Model | 2.9 s |
| 4 | 07:45:18 | it | 0.89 | 0.60 | not recorded | Answered | Model | 2.8 s |
| 5 | 07:45:33 | en | 0.56 | 0.60 | not recorded | **Refused:** unsure |  |  |
| 6 | 07:45:45 | other | 0.67 | 0.60 | not recorded | **Refused:** other language |  |  |
| 7 | 08:42:03 | en | 0.99 | 0.60 | not recorded | Answered | Skill | 2.1 s |
| 8 | 09:09:29 | other | 0.49 | 0.60 | pt 0.49, en 0.26, es 0.17 | **Refused:** unsure |  |  |
| 9 | 09:09:40 | en | 0.63 | 0.60 | en 0.63, es 0.12, ko 0.04 | Answered | Model | 11.2 s |
| 10 | 09:10:04 | es | 0.78 | 0.60 | es 0.78, en 0.20, it 0.01 | Answered | Model | 3.4 s |
| 11 | 09:14:16 | es | 0.95 | 0.60 | es 0.95, en 0.03, pt 0.01 | Answered | Model | 2.7 s |
| 12 | 09:14:29 | es | 1.00 | 0.60 | es 1.00, en 0.00, pt 0.00 | Answered | Skill | 2.2 s |
| 13 | 09:14:40 | es | 0.99 | 0.60 | es 0.99, en 0.00, pt 0.00 | Answered | Model | 3.0 s |
| 14 | 09:17:57 | it | 0.70 | 0.60 | it 0.70, es 0.14, en 0.05 | Answered | Model | 4.6 s |
| 15 | 09:18:15 | it | 0.97 | 0.60 | it 0.97, en 0.01, es 0.01 | Answered | Skill | 2.1 s |
| 16 | 09:18:25 | it | 0.97 | 0.60 | it 0.97, en 0.02, es 0.00 | Answered | Model | 2.8 s |
| 17 | 09:19:28 | it | 0.94 | 0.60 | it 0.94, es 0.02, en 0.02 | Answered | Model | 4.2 s |
| 18 | 09:19:52 | it | 0.38 | 0.60 | it 0.38, pt 0.32, es 0.11 | **Refused:** unsure |  |  |
| 19 | 09:20:02 | it | 0.99 | 0.60 | it 0.99, en 0.00, es 0.00 | Answered | Skill | 1.9 s |
| 20 | 09:20:16 | it | 1.00 | 0.60 | it 1.00, en 0.00, es 0.00 | Answered | Model | 2.9 s |

"Detected" is what Whisper found, and not necessarily what was spoken. "other" is a language that is not configured. The waiting time is from the last speech to the beginning of the reply.

### Waiting time

| | Turns | Median | Range |
|---|---|---|---|
| Skill | 4 | **2.1 s** | 1.9 to 2.2 s |
| Model | 11 | **3.0 s** | 2.7 to 11.2 s |

- 0.8 s of each is the pause that ends listening.
- The two slowest, 7.0 s and 11.2 s, spent 3.7 s and 6.8 s in the model. Ollama was probably loading it [assumption].
- Synthesis took 0.5 to 3.0 s, and longest for the longest replies.

### Failures of the language identification

| # | What happened |
|---|---|
| 1 | English at 0.67, refused with the limit of 0.85. With 0.60 it would have been accepted |
| 5 | English at 0.56 |
| 6 | Another language at 0.67. Only 0.8 s of speech, directly after the wake word, so perhaps no request at all |
| 8 | Portuguese 0.50, English 0.26, Spanish 0.17: **three languages compete, and the first is not configured** |
| 18 | Italian 0.38, Portuguese 0.32, Spanish 0.12: **the right one may lead, but far below the limit** |

- **Every refusal happened before the harness.** Router, skills and model were not involved.
- **Portuguese is the competitor** in both refused turns with stored probabilities.
- **The limit is a compromise.** With 0.85, four of the 15 answered requests would have been refused too (0.63, 0.70, 0.78 and 0.83).
- Comparing only the configured languages would give turn 18 to Italian with 72 %, but turn 8 to English with only 56 %. **Two turns decide nothing.** The rule was not changed.

### Comparison between Kenneth and Irene

Kenneth describes these as controlled comparisons in Spanish and Italian. The turns form three series with the same pattern: a question for the model, one for the skill, and another for the model.

| Series | Turns | Detected | Confidence of each request | Refused |
|---|---|---|---|---|
| **S1** | 11, 12, 13 | Spanish | 0.95, 1.00, 0.99 | 0 of 3 |
| **I1** | 14, 15, 16 | Italian | 0.70, 0.97, 0.97 | 0 of 3 |
| **I2** | 17, 18, 19, 20 | Italian | 0.94, **0.38**, 0.99, 1.00 | **1 of 4** |

Turns 8 to 10 came before S1. Turn 10 was Spanish at 0.78; turns 8 and 9 were detected as Portuguese and English. Whether they belong to the comparison is not recorded.

- **In each Italian series, one request was clearly less certain** than the others, and the rest was at 0.94 or more. So the difference within a series is larger than that between the two.
- **The questions for the skill were recognized best,** with 0.97 to 1.00. They were also the shortest, with 1.8 to 2.1 s of speech. Short speech alone is thus not the cause of a refusal.
- **No conclusion about a speaker is possible:** the series are not assigned to a person yet, and three or four requests are too few. The wording was not compared.

## What this does not show

- **Whether the answers were right.** "Answered" means that a reply was played.
- **The language that was really spoken.** An accepted request with a wrongly detected language would look like a success here.
- **The wake word alone** with the limit of 0.60. In [EXP-012](EXP-012-Listening.md#recognizing-invented-words), sounds without a request reached 0.64, and one probably 0.79. They were refused with 0.85.
- Interruptions, stopped services and noise. No turn of this day was interrupted.
- One room, two people, 20 requests. No rate can be derived.

## To be added by Kenneth

Who spoke in series S1, I1 and I2 and in turns 8 to 10; whether the answers were right; and what turn 6 was. **The stored turns expire 24 hours after they were spoken.**
