# EXP-017 — Spoken Answers about Time and Date

- **Date:** 2026-12-29
- **Milestone:** [05](../../specifications/milestone-05-multilingual-conversation.md), step 3
- **Status:** generated and checked by a machine. **Nobody has judged these recordings.** Kenneth accepted the wording on 2026-12-30, after a [test of the implementation](../../specifications/milestone-05-spoken-datetime.md#8-physical-acceptance)
- **Evidence:** [this script](EXP-017/speak_datetime.py). The audio stays in `assets/voice-experiments/`, outside Git

## Question

Are the sentences of the `datetime` skill understandable when Qwen3-TTS speaks them? Whether they sound natural is for Kenneth and Irene.

## Method

Ten answers in each language, seed 7. Whisper then transcribed each reply, and decided the language itself. That is a hint about clarity, and no measure of quality: Whisper corrects much, and may fail with very short sentences.

## Results

| Voice | English | Italian | Spanish |
|---|---|---|---|
| Configured, `en-donkey`, English | 10 of 10 | **6 of 10** | **6 of 10** |
| Native: Alice; Fabiola; Mónica | | 9 of 10; 9 of 10 | 10 of 10 |

Counted by Claude: understood in the meaning, whatever the spelling, such as *le 2.35* or *It's la una*.

| Said by the configured voice | Understood |
|---|---|
| È l'una. | Hey Luna! |
| Oggi è venerdì primo gennaio. | Augie, event of the primo genio. |
| Son las dos y treinta y cinco. | Son las 12 y 35. |
| Son las 14:35. | Son Las Carter, 305. |
| Sono le tre meno venticinque. | Sono le 3 meno 25. |

## Findings

- **The wording is fine for the synthesis; the voice is the weak point.** The same sentences are understood with native voices. The one that is not, *È l'una*, was heard as *è luna*, which sounds almost the same.
- **Words are no worse than digits.** With native voices both are understood. With the English voice, *14:35* failed in Italian and in Spanish.
- This supports a voice for each language, step 5 of the milestone. It decides nothing about which one.

## Limits

One run and one seed, and no human judgement. Nothing was played through the Donkey.

## Second run, with a voice for each language

Nexus now [selects the voice](../../specifications/milestone-05-multilingual-conversation.md#7-step-5-a-voice-for-each-language) by the language of the answer. The same script with this configuration:

| Language | Voice | Understood |
|---|---|---|
| English | `en-donkey` | 10 of 10 |
| Italian | `it-IT-fabiola` | 9 of 10; again *È l'una* |
| Spanish | `es-ES-monica` | 10 of 10 |
