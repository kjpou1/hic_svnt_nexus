# EXP-013 — Why the Voice Differs in Each Answer

- **Date:** 2026-12-28
- **Status:** Closed. **Kenneth accepted candidate 1** ("voice B") after hearing it on the Donkey. No further experiments with the voice are planned at this stage
- **Occasion:** in the first conversation, the inflection was different in each answer

## Findings

Qwen3-TTS 1.7B Base 8-bit at `e7dd0585`, mlx-audio 0.5.4, seed 7. Seven short sentences, five of them times. "Spread" is the standard deviation of their median pitch.

| | Median pitch of the sentences | Spread |
|---|---|---|
| Current reference, temperature 0.9 (the default) | 211 to 333 Hz | 37 Hz |
| Temperature 0.6 | 234 to 364 Hz | 41 Hz |
| Temperature 0.4 | 135 to 333 Hz | 68 Hz |
| Temperature 0.2 | 167 to 320 Hz | 46 Hz |
| **Steady reference (candidate 1)**, temperature 0.9 | 178 to 217 Hz | **12 Hz** |
| Steady reference (candidate 8) | 157 to 232 Hz | 23 Hz |
| Steady reference (candidate 12) | 231 to 304 Hz | 26 Hz |

- **The seed only makes the same text sound the same.** Another digit in the time leads to a different voice.
- **A lower temperature does not help.**
- **The current reference is itself uneven:** its pitch is between 173 and 304 Hz in pieces of 2 s. The model seems to pick another part of this range each time [assumption].
- A steady reference was made with the current voice: one calm sentence was synthesized with twelve seeds, and those with the least change of pitch were used as new references. This needs no change of the server or of Nexus, only other files in `[voice.tts]`.

## Limitations

- One run for each. The pitch is a simple estimate, and says nothing about rhythm, or about whether it still is the voice that Kenneth wants. **Only listening decides.**
- English only. A copy of a copy may lose something of the original voice.
- The audio is not part of the repository.
