# EXP-014 — Three Languages in the Household

- **Date:** 2026-12-29, 07:38 to 09:20
- **Checkpoint:** Milestone 04, 04.3, step 3
- **Status:** Measurements complete, and **accepted by Kenneth as baseline evidence** on 2026-12-29. Speakers and languages of turns 8 to 20 were confirmed by Kenneth
- **Speakers:** Kenneth and Irene, with the physical Donkey. **Analysis:** Claude
- **Revision:** at first `64f7ff4` or older, and `00a5651` from 09:06 on [assumption: from the restart of Nexus and the first stored probabilities]
- **Evidence:** [`turns.jsonl`](EXP-014/turns.jsonl), from the persistent diagnostics. It holds measurements only: no transcript, no reply, no audio. This document quotes [one transcript](#comparison-between-kenneth-and-irene) at Kenneth's request

What followed from this experiment is in [findings 3, 5 and 7](../milestone-04-engineering-findings.md#5-the-language-is-sometimes-wrong).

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
| **Playback confirmed** by the Donkey | **15.** Detected: 7 Italian, 4 English, 4 Spanish. **One of the 4 English ones was Spanish** (turn 9) |
| **Answer verified as correct** | **Not recorded** for any turn. Turn 9 was answered in the wrong language |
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
| 6 | Another language at 0.67. Only 0.8 s of speech, directly after the wake word. **It was the wake word alone, and Whisper invented a text in Czech** [Kenneth]. It passed the limit of 0.60, and was refused because Czech is not configured |
| 8 | Portuguese 0.49, English 0.26, Spanish 0.17. **It was Spanish** |
| 9 | English 0.63, Spanish 0.12. **It was Spanish, and was answered in English** |
| 18 | Italian 0.38, Portuguese 0.32, Spanish 0.12: **the right one leads, but far below the limit** |

- **Every refusal happened before the harness.** Router, skills and model were not involved.
- **Portuguese competes** in both refused turns with stored probabilities. It is not a configured language.
- **The limit is a compromise.** With 0.85, four of the 15 answered requests would have been refused too (0.63, 0.70, 0.78 and 0.83).

### Comparison between Kenneth and Irene

Controlled comparisons in Spanish and Italian. Kenneth confirmed who spoke, and in which language, on 2026-12-29. Irene is a native speaker of Spanish [Kenneth].

| Speaker, language | Turns | Whisper detected | Probability of the language that was spoken | Right language | Answered |
|---|---|---|---|---|---|
| **Kenneth, Spanish** | 8, 9, 10 | Portuguese, English, Spanish | 0.17, 0.12, 0.78 | **1 of 3** | 2 of 3, **one of them in English** |
| **Irene, Spanish** | 11, 12, 13 | Spanish, three times | 0.95, 1.00, 0.99 | 3 of 3 | 3 of 3 |
| **Kenneth, Italian** | 14, 15, 16 | Italian, three times | 0.70, 0.97, 0.97 | 3 of 3 | 3 of 3 |
| **Irene, Italian** | 17, 18, 19, 20 | Italian, four times | 0.94, **0.38**, 0.99, 1.00 | 4 of 4 | 3 of 4 |

- **The language was found in 11 of 13 requests.** Both errors were in Kenneth's Spanish.
- **Irene's Spanish was recognized better than Kenneth's** in each of these samples. That confirms the earlier observation, but three requests each are **not enough to say anything general about accents.** The wording was not compared either.
- In Italian, no such difference is visible.

**There are two different kinds of error:**

| | Turn 18: refused too strictly | Turn 9: accepted wrongly |
|---|---|---|
| Spoken | Italian, by Irene | Spanish, by Kenneth |
| Whisper | Italian, 0.377 | English, 0.625 |
| Nexus, with the limit 0.60 | Refused, with the tone | **Accepted, and answered in English** |
| Seen as | A failure | **A success, with confirmed playback** |

**Turn 18** (`f6223fcbc3014a629c7be05a2b70f8fe`): Whisper understood "Che ora sono?". This is **a meaningful transcription that the language acceptance policy rejected,** and no invented text. The sentence is quoted at Kenneth's request; all other words stay out of this document. Accepting it would not have been enough for the right time: this wording mixes "Che ora è?" and "Che ore sono?", and the phrases of the skill know only these two. The request would have gone to the model, which has no clock. Checked with the router; nothing was changed.

### What this means for the acceptance policy

| Idea | Turn 18, Italian | Turn 8, Spanish | Turn 9, Spanish |
|---|---|---|---|
| Lower the limit | Helps below 0.38 | Does not help: Portuguese leads | Does not help: English leads |
| Compare the configured languages only | Helps: Italian, 72 % | **Wrong: English,** 56 % | **Wrong: English,** 82 % |
| Raise the limit | Does not help | Does not help | Refuses the wrong answer from 0.63 on, but turn 10 is at 0.78 |

**No single limit corrects all three.** Knowing the speaker or the language of the conversation might, and that is a question for [D17](../../roadmap/deferred-work.md#d17-recognition-and-choice-of-language). The policy was not changed.

## What this does not show

- **Whether the answers were right.** "Answered" means that a reply was played.
- **The language that was really spoken in turns 1 to 7.** Turn 9 shows that a wrongly detected language can look like a success.
- **The wake word alone** with the limit of 0.60. In [EXP-012](EXP-012-Listening.md#recognizing-invented-words), sounds without a request reached 0.64, and one probably 0.79. They were refused with 0.85.
- Interruptions, stopped services and noise. No turn of this day was interrupted.
- One room, two people, 20 requests. No rate can be derived.
- Who spoke in turns 1 to 7.

Kenneth decided that these experiments need no repetition.
