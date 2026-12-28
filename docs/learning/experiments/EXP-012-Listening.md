# EXP-012 — Listening to a Person through the Donkey

- **Date:** 2026-12-28
- **Checkpoint:** Milestone 04, 04.3, step 1
- **Status:** First two runs. The baseline of 04.3, with counted requests, is still open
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
- **The detector found no speech in the first 0.8 s,** which are older than the request. So the wake word does not seem to be part of what is transcribed. Its very end may be. The pipeline therefore gets no special treatment of the wake word.

## Limitations

- Two runs, one person, one room. What was said, and whether there was a pause after the wake word, was not recorded. **Whether a pause ends listening too early is open.**
- **`live-recognition` ran before the privacy gate was confirmed,** because `voice.enabled` was already set. The recording went over loopback to the Whisper server, whose process was started before the last correction of its file. That version may have written the transcript to its terminal. No new recording was found in the temporary folders, but this was no complete check. Kenneth decided that no further real speech is sent before the gate is confirmed.
