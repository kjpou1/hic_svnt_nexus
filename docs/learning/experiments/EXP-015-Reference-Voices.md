# EXP-015 — Reference Voices for English, Italian and Spanish

- **Date:** 2026-12-29
- **Milestone:** [05](../../specifications/milestone-05-multilingual-conversation.md), step 2
- **Status:** First impression by Kenneth on 2026-12-29: **the voices are poor, but good enough for tests for now;** better ones are needed. There are no scores for single voices yet
- **Script:** [`compare_voices.py`](EXP-015/compare_voices.py). The audio and the raw results are in `assets/voice-experiments/`, outside Git

## Questions

1. Does the accepted English reference sound foreign in Italian and Spanish?
2. Does a reference in the same language help, and does it matter whether a person or macOS speaks it?
3. Does a voice stay the same in different sentences?
4. Is a time better spoken from digits or from words?

## Installed voices

macOS 26.6.2 listed 186 voices. **Only 70 of them have a sound of their own.**

- All 112 voices of the Eloquence family, such as Eddy, Grandma and Reed, produced exactly the same samples as another voice of their locale. "Eddy (Italian (Italy))" is Alice.
- The four entries of Aman and Tara (`en-IN`) are the same among themselves.
- `say` reports no error for this, nor for a voice that does not exist. `AVSpeechSynthesizer`, tried with two of the Eloquence voices, gave the same length as Alice for both.
- Not known: whether these voices would work after a download, or in other programs.
- The list changes: it grew from 184 to 186 entries within minutes, and names may occur twice.

So for this experiment, macOS has **one Italian voice, two Spanish ones** (Spain and Mexico), and six natural English ones, besides older and novelty voices.

## Method

| | |
|---|---|
| **Control** | `donkey-reference-steady-1`, English, in all three languages |
| **From macOS** | English: Samantha (US), Daniel (GB), Karen (AU), Moira (IE). Italian: Alice. Spanish: Mónica (ES), Paulina (MX). All say the words of the control, translated |
| **From Kenneth** | Italian narrators from the Language Study Hub: Angelica, Fabiola, Marzia, Mayah, Nicoross, Pier, and Renzo with two recordings. 15 to 31 s of an audiobook |
| **Sentences** | Four for each language, the same for all voices: `digits` (what the skill answers today), `words` (time and date in words), `medium` and `long` (from the Lab) |
| **Synthesis** | Qwen3-TTS 1.7B Base 8-bit, through the adapter of Nexus: seed 7, pieces of 0.5 s, the language of the sentence. The same for all |
| **Time** | Until the reply is complete. The first sentence with each voice is not counted |

- One run is enough for listening: with the same seed, a repeated run gave the same audio, byte for byte [measured, two voices].
- From the transcripts of Fabiola and Mayah, a page number of the book was removed, because nobody says it. Compared with Whisper, all transcripts fit their recordings. **Angelica's recording may begin within its first word.**

## Measurements

Time of synthesis and length of the speech, in seconds. All 72 measured replies succeeded.

| Language | Reference | Its length | digits | words | medium | long |
|---|---|---|---|---|---|---|
| Italian | Control | 4.4 | 0.71 / 2.16 | 1.58 / 5.20 | 1.84 / 6.08 | 6.11 / 20.88 |
| | Alice | 5.9 | 0.68 / 2.00 | 1.28 / 4.08 | 1.74 / 5.68 | 6.00 / 20.32 |
| | Angelica | 15 | 0.79 / 2.08 | 1.60 / 4.88 | 1.98 / 6.16 | 7.22 / 24.24 |
| | Fabiola | 16 | 0.95 / 2.64 | 1.53 / 4.56 | 1.93 / 5.84 | 7.03 / 22.72 |
| | Marzia | 15 | 0.91 / 2.40 | 1.52 / 4.48 | 2.05 / 6.32 | 6.97 / 22.72 |
| | Mayah | 31 | 1.44 / 3.60 | 2.39 / 6.96 | 2.81 / 8.08 | 8.50 / 26.80 |
| | Nicoross | 15 | 0.78 / 1.84 | 1.70 / 4.96 | 1.98 / 5.84 | 7.05 / 22.40 |
| | Pier | 24 | 1.17 / 2.72 | 1.96 / 5.28 | 2.88 / 8.08 | 8.64 / 26.16 |
| | Renzo, candidate | 19 | 1.06 / 2.40 | 1.92 / 5.12 | 2.44 / 6.80 | 7.85 / 23.92 |
| | Renzo, current | 15 | 1.08 / 2.56 | 1.89 / 5.12 | 2.31 / 6.56 | 7.63 / 23.52 |
| Spanish | Control | 4.4 | 0.70 / 2.16 | 1.42 / 4.64 | 1.72 / 5.68 | 5.89 / 20.16 |
| | Mónica | 5.0 | 0.58 / 1.68 | 1.22 / 3.92 | 1.51 / 4.88 | 5.08 / 17.28 |
| | Paulina | 6.4 | 0.72 / 2.16 | 1.44 / 4.64 | 1.86 / 6.08 | 6.34 / 21.52 |
| English | Control | 4.4 | 0.61 / 1.84 | 1.26 / 4.08 | 1.61 / 5.28 | 5.17 / 17.68 |
| | Samantha | 5.1 | 0.58 / 1.68 | 1.46 / 4.72 | 1.62 / 5.28 | 5.41 / 18.48 |
| | Daniel | 5.6 | 0.63 / 1.84 | 1.59 / 5.20 | 1.82 / 5.84 | *9.82* / 19.20 |
| | Karen | 5.3 | *1.15* / 1.76 | *2.95* / 4.96 | *3.65* / 5.76 | *10.78* / 18.00 |
| | Moira | 5.4 | *1.10* / 1.84 | *3.09* / 5.04 | *3.82* / 6.08 | *11.42* / 18.80 |

- **The times in italics are not comparable.** From Daniel's long sentence on, everything took about twice as long. The computer was in normal use, so other work is the probable reason [assumption], and not the voices.
- Replies with long references took somewhat longer in this run. Part of it is that they also speak more slowly.

## Assessment

Kenneth's first impression is above. It does not name single voices, and Irene's assessment is open. For scores, each listener fills in one line for each voice in `listening.csv`, from 1 (poor) to 5 (good):

| Column | Question |
|---|---|
| `pronunciation` | Are all words right? |
| `accent` | Does it sound like a native speaker? |
| `consistency` | Is it the same voice in all four sentences? |
| `naturalness` | Would you like to hear this from the Donkey every day? |

Which of `digits` and `words` sounds better belongs in `notes`.

## Limitations

- Heard on a computer, and not on the speaker of the Donkey.
- One seed and four sentences. EXP-013 showed that the voice may change with other text.
- The references differ in length and words: the narrators read a novel, with emotion and old spelling, and the voices of macOS a calm sentence. A narrator that sounds worse may only have an unsuitable recording.
- The names of the files tell which voice it is, so the listeners are not blind.
- `words` was written by Claude and not checked by a native speaker, and so were the default sentences of the utility.
