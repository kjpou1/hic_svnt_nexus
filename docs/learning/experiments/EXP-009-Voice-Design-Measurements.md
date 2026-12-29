# EXP-009 — Measurements for the Design of Voice Conversation

- **Date:** 2026-12-28
- **Checkpoint:** Milestone 04, specification phase
- **Status:** Complete for the design. The results favour Silero, but **Kenneth decided to start with WebRTC VAD,** which already runs in the existing environment and has been used with the Donkey. These results are kept for the later [comparison](../../specifications/milestone-04-voice.md#follow-up-silero-and-the-comparison). **Nothing was measured on the Donkey,** and no human voice was used as input
- **Operator and analysis:** Claude, on Kenneth's MacBook
- **Revision:** Nexus `5cccc2bcaab59178b13d8b79451e393570f729ff`, with `src/` unchanged
- **Evidence:** [`speech_detection.py`](EXP-009/speech_detection.py), [`speech_services.py`](EXP-009/speech_services.py) and [`shared_engines.py`](EXP-009/shared_engines.py), their [terminal output](EXP-009/terminal-evidence.txt), and the [scripts of the first exploration](EXP-009/original-scripts.txt)

## 1. Research questions

The [specification of Milestone 04](../../specifications/milestone-04-voice.md) had to decide:

1. Which detector finds the start and the end of speech with fewer errors, WebRTC VAD or Silero VAD?
2. Should a reply be synthesized in one piece or as a stream, and played at once or after it is complete?
3. What does Whisper return when nobody has spoken?
4. Can a second `AgentEngine` share the provider, conversations and observer of the first?
5. Can a client notice that a stream of raw audio ended too early?

## 2. Setup

| Component | Version |
|---|---|
| Computer | Apple M2 Max, macOS 26.6.2 |
| Nexus environment | Python 3.12.1, HTTPX 0.29.0 |
| Detectors | `pysilero-vad` 3.4.1, `webrtcvad-wheels` 2.0.14.post1. **Not dependencies of Nexus:** `uv run --with` provides them for the experiment only |
| STT | `mlx-community/whisper-large-v3-turbo`, revision `a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb`, served by `mlx_whisper_fastapi.py` of `whisper-fastapi`, a file that is not tracked there; MLX 0.32.2, `mlx-whisper` 0.4.3 |
| TTS | `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit`, revision `e7dd0585652209fa0d7783659aad4e8a324de11c`, served by `server_qwen3TTS_mlx.py` of `tts-serve` at `22fb5e4`; MLX 0.32.2, `mlx-audio` 0.5.4, Uvicorn 0.53.0 |
| LLM as competing load | Ollama 0.40.21, `qwen3.5:9b` |

Both servers contained the uncommitted corrections of their logging, which do not affect computation. They ran on loopback, on ports of their own.

### Repeating it

From the root of the repository:

```bash
uv run --frozen --with pysilero-vad==3.4.1 --with webrtcvad-wheels==2.0.14.post1 \
    python docs/learning/experiments/EXP-009/speech_detection.py
uv run --frozen python docs/learning/experiments/EXP-009/speech_services.py \
    --tts http://127.0.0.1:7500 --stt http://127.0.0.1:5001 \
    --ollama http://127.0.0.1:11434 --model qwen3.5:9b
uv run --frozen python docs/learning/experiments/EXP-009/shared_engines.py
```

The first needs macOS and FFmpeg. The second needs the services and the reference voice, and occupies them for about two minutes. The third needs neither.

### Fixtures

**No audio is stored in the repository.** The scripts create it again:

- **Sentences:** eight, in English, Italian and Spanish, from the voices of macOS. The output contains their checksums, because another version of macOS may speak differently.
- **Noise:** computed, with fixed seeds.
- **System sounds:** read from macOS, and not copied, because they belong to Apple.
- **Reference voice:** outside Git. Its checksums are in the [specification](../../specifications/milestone-04-voice.md#configuration).

## 3. Speech detection

**Method.** Both detectors got the same audio and the rules of Kenneth's loopback experiment: a start after 3 voiced frames of 5 with 20 ms, an end after 800 ms without speech, 5 s to begin, 20 s at most. Silero has frames of 32 ms, so its start needed 2 of 3.

| | WebRTC 1 | WebRTC 2 | WebRTC 3 | Silero 0.3 | **Silero 0.5** | Silero 0.7 |
|---|---|---|---|---|---|---|
| False starts, of 24 clips without speech | 24 | 23 | 18 | 4 | **4** | 1 |
| Missed or cut early, of 56 | 0 | 0 | 0 | 0 | **0** | 0 |
| Never ended, of 56 | 16 | 16 | 8 | 0 | **0** | 0 |
| End found after, medians of the conditions | 0.87–0.94 s | 0.79–0.90 s | 0.78–1.56 s | 0.88–1.00 s | **0.85–0.90 s** | 0.85–0.87 s |
| CPU for a second of audio | 0.10 ms | 0.10 ms | 0.10 ms | 2.9 ms | **2.9 ms** | 2.9 ms |

- WebRTC VAD took nearly every noise for speech, even at -60 dBFS. With keyboard clicks or music behind the voice, it did not find the end.
- Silero at 0.5 was wrong for system sounds at three levels, and for the loudest music.
- The first exploration gave 17 instead of 18 for WebRTC mode 3, and 3 instead of 4 for Silero at 0.5. Its noise was random in a different way. **Differences of one clip mean nothing.**

### Platforms

Files published on PyPI for Python 3.12, read on 2026-12-28:

| | `webrtcvad-wheels` 2.0.14.post1 | `pysilero-vad` 3.4.1 |
|---|---|---|
| Mac with Apple silicon | Wheel | Wheel; used here |
| **Mac with Intel** | Wheel | **None,** only the source. Kenneth reports that building it failed |
| ARM Linux, such as Raspberry Pi 5 | Wheel, 0.09 MB | Wheel, 4.0 MB, needs glibc 2.28 |

The libraries in both ARM Linux wheels are aligned to 64 KB, so the 16 KB memory pages of some Raspberry Pi kernels are no obstacle. **Neither was run on a Raspberry Pi.**

### Check of the proposed contract

A throwaway prototype, which was not kept, divided the loop of `speech_detection.py` into a detector, frames, and endpointing in milliseconds, as section 4 of the specification describes. It got the 80 clips in pieces of irregular size. For WebRTC mode 2 and Silero at 0.5, all 80 decisions and their times were the same as before.

WebRTC VAD keeps state: after 2 s of other audio, it judged 3 of 75 frames differently than a new detector did. Creating a detector took 0.001 ms for WebRTC and 0.4 ms for Silero.

## 4. Speech synthesis

**Method.** The same three texts, with the reference voice and its text, a fixed seed and an interval of 0.5 s for streaming. Medians of three. "Gap" is the longest silence if a stream were played from its first piece on.

| Reply | Batch: complete | Stream: first audio | Stream: complete | Gap |
|---|---|---|---|---|
| 1.4 s | 1.03 s, slowest 1.63 s | 0.41 s | 0.71 s | None |
| 4.8 s | 1.99 s | 0.43 s | 1.69 s | None |
| 15.4 s | 5.28 s, slowest 6.21 s | 0.44 s | 4.76 s | None |
| 4.8 s, while Ollama generates (two repetitions) | 6.59 s | 0.91 s | 5.78 s | **0.59 s** |

| A short batch request after | Complete |
|---|---|
| An abandoned long `/synthesize` | **13.64 s** |
| An abandoned long `/stream` | 1.04 s |

- **The server finishes an abandoned batch request,** and the next one waits for it. It ends an abandoned stream within one step.
- Competition for the GPU makes synthesis about three times as slow, and would interrupt a reply that is played at once.
- The first exploration agrees: 14.81 s and 1.12 s after abandoned requests, and gaps of 0.95 s with Ollama.

## 5. Whisper without speech

| Input | Text | Probability of the language |
|---|---|---|
| 3 s of silence | "Thank you." | 0.36 |
| 3 s of faint noise | "Thank you." | 0.28 |

**The transcript of nothing is a polite sentence.** An assistant would answer it, so speech has to be detected before. In the first exploration, Whisper Small returned repeated Sinhala characters for noise. A real question had a probability of 0.79 to 0.91, but that was too little evidence for a threshold.

## 6. Two engines with shared parts

**Method.** Unmodified Nexus classes with the real `OllamaProvider`, one permitted generation, and a scripted service instead of Ollama. While the text engine was generating:

| Request to the voice engine | Result |
|---|---|
| A general question | `model_busy` |
| "What time is it?" | Answered by the skill |
| In the conversation of the text engine | Refused as busy |
| The same, after the text engine had ended | Answered, with the history of the conversation |

The service received each engine's own instructions and token limit, and one observer received all five records.

## 7. A stream that ends too early

| The server | HTTPX |
|---|---|
| Cuts the connection in the middle of a chunked response | `RemoteProtocolError` |
| Ends the response regularly, but too early | **Success, with less audio** |

Raw PCM contains neither its length nor a mark for its end. The second case cannot be detected by a client.

## 8. Logging of the speech servers

**Whisper** logged every transcript, and copied each recording to `/tmp/talkwithme-last.weba`. **TTS** logged and returned messages of exceptions, and used `logger.exception`. A separate test with Loguru 0.7.3 and its defaults showed when that reveals a text:

| Call | Reveals the text |
|---|---|
| `logger.error("…: {}", exc)` | Only if the message of the exception quotes it |
| `logger.exception("…")` | **Always,** because Loguru adds the values of variables |

Both were corrected in their own repositories, where the changes await review. Afterwards:

- The 728 tests of `tts-serve` passed, among them four new ones in which synthesis fails with an error that quotes the text. The 15 tests of the Whisper server passed too.
- During the measurements of sections 4 and 5, the log of the TTS server contained none of three phrases from its texts. The Whisper server logged only the number of characters, and did not replace the recording in `/tmp`.
- **Not tested:** a failure of the real TTS model, and temporary folders after a crash. The [privacy gate](../../specifications/milestone-04-voice.md#privacy) requires a complete check.

## 9. Limitations

- **Synthetic speech only.** No room, distance, echo, television or human voice, and not the Donkey's own processing of its microphone. The comparison of detectors is therefore not final.
- The accuracy of recognition was not measured, nor was the quality of the synthesized voice judged.
- Two or three repetitions on one computer that was in normal use. These are observations, not benchmarks.
- The rules for detection were not tuned for either detector.
- The conversion from 32-bit floats to PCM16 (28 ms for 6.88 s of audio) and the times of recognition were measured in the first exploration only.
- Statements about the device in the specification come from reading its source, and not from this experiment.
