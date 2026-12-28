# EXP-011 — Speed, Accuracy and Privacy of the Speech Services

- **Date:** 2026-12-28
- **Checkpoint:** Milestone 04, 04.2b
- **Status:** **Incomplete.** All experiments passed [from the page](#from-the-page). The benchmark is ready, and only one trial round was run. Kenneth starts the [full run](#2-running-the-benchmark) by hand. The [check of the servers' traces](#4-traces-of-requests) is done for the corrected versions on disk. **The privacy gate is not confirmed**
- **Operator and analysis:** Claude, on Kenneth's MacBook. Nobody has judged the voice yet
- **Evidence:** [`benchmark.py`](EXP-011/benchmark.py), its [trial round](EXP-011/trial.jsonl), the 21 results that Kenneth saved [from the page](EXP-011/page/), and the privacy check with the [corrected](EXP-011/privacy-check-corrected-servers.txt) and the [old](EXP-011/privacy-check-old-servers.txt) servers

Only fixed sentences and synthetic voices were used. No speech of a person was sent.

## 1. Questions

1. How long do recognition and synthesis take, alone and while Ollama generates?
2. Are the [approved limits](../../specifications/milestone-04-speech-services.md#time-limits) of 10 s, 20 s and 1000 characters compatible?
3. What does the next request wait for, after an abandoned one?
4. Are the words and the language of three languages recognized?
5. What does Whisper understand if nobody speaks?
6. Do the adapters block the event loop?
7. What do requests leave behind in the services?

## 2. Running the benchmark

Takes about 11 minutes. Meanwhile, nothing else should use the GPU, above all no experiments of the Lab.

1. `config/nexus.toml` needs `[voice.stt]` and `[voice.tts]`, **with `seed = 7`.** The samples must exist: `uv run python scripts/speech_samples.py`.
2. **Start both services again directly before,** on `127.0.0.1`. Their first requests are measured separately.
3. From the root of the repository:

```bash
uv run --frozen python docs/learning/experiments/EXP-011/benchmark.py \
    --config config/nexus.toml > docs/learning/experiments/EXP-011/benchmark.jsonl
uv run --frozen python docs/learning/experiments/EXP-011/benchmark.py \
    --summarize docs/learning/experiments/EXP-011/benchmark.jsonl
```

It records the revision of Nexus, the checksums of servers, samples and voice, the models, and every single value. Each round has all rows in a new order, first idle and then while Ollama generates.

**Deviation from the [protocol](../../specifications/milestone-04-speech-services.md#8-benchmarks):** the reply of 1000 characters is measured 3 times and not 10 times, because it takes up to 20 s. Everything else has 10 repetitions.

### Setup of the trial

| Component | Version |
|---|---|
| Computer | Apple M2 Max, 64 GiB, macOS 26.6.2, Python 3.12.1 |
| Nexus | `622b93b` with the uncommitted changes of 04.2b. Afterwards, the creation of the adapters moved to `core/speech.py`, without other changes |
| Whisper | `mlx_whisper_fastapi.py`, SHA-256 `3d2ec741…`; MLX 0.32.2, mlx-whisper 0.4.3; `whisper-large-v3-turbo` at `a4aaeec0` |
| Qwen3-TTS | `server_qwen3TTS_mlx.py`, SHA-256 `582a5609…`; MLX 0.32.2, mlx-audio 0.5.4; `Qwen3-TTS-12Hz-1.7B-Base-8bit` at `e7dd0585`; seed 7 |
| Ollama | 0.40.21, `qwen3.5:9b`, `num_ctx` 4096 |

Both servers were copies on loopback, started for this, and not those that Kenneth runs.

## 3. The trial round

**One value for each row. It shows that the benchmark works, and where to look, and is no result.**

| Seconds until complete | Idle | While Ollama generates |
|---|---|---|
| Recognition, 1.5 s of speech | 0.54 | 1.77 |
| Recognition, 4.8 s | 0.78 | 1.30 |
| Recognition, 18.5 s | 0.94 | 1.58 |
| Synthesis, 26 characters (first audio) | 0.74 (0.44) | 2.25 (1.05) |
| Synthesis, 101 characters | 1.71 (0.44) | 6.54 (1.22) |
| Synthesis, 337 characters | 4.92 (0.51) | **19.09** (1.08) |
| Synthesis, 1000 characters | 14.78 (0.60) | **`timeout`** after 20 s |

| Other rows, idle | |
|---|---|
| First request after the start | Recognition 1.80 s, synthesis 1.39 s |
| After an abandoned request | Recognition 0.91 s instead of 0.54 s, synthesis 0.83 s instead of 0.74 s |
| Longest delay of the event loop | 3 ms during synthesis, 1 ms during recognition and without work. Allowed are 50 ms |
| Words | 0 errors for eight of nine recordings, and 2 of 55 words for the long Italian one: "abomesticati" for *addomesticati*, "protevono" for *proteggono* |
| Language | Right for all nine |
| **Silence and faint noise** | **"Thank you."** for both, as English |

**What it suggests, and the full run has to show:**

- **The limit of 1000 characters does not fit the limit of 20 s** once Ollama works at the same time. Even 337 characters nearly reached it. The specification then requires a lower limit of characters before 04.3.
- Playing the first audio at once would hide most of that wait: it came after about 1 s, also under load.
- **04.3 must not trust a transcript of a recording without speech.** Whisper answers silence with a polite sentence that a pipeline would pass on as a request.

### From the page

Kenneth ran every sample and every sentence once in the Lab, with the services that were running, and saved the results. **All 21 passed.** Ollama's activity was not recorded.

| Seconds until complete | English | Italian | Spanish |
|---|---|---|---|
| Recognition, short | 0.54 | 0.55 | 0.56 |
| Recognition, medium | 0.57 | 0.58 | 0.58 |
| Recognition, long | 0.68 | 0.74 | 0.72 |
| Synthesis, short (first audio) | 1.50 (1.20) | 0.91 (0.43) | 0.99 (0.42) |
| Synthesis, medium | 1.69 (0.44) | 2.02 (0.44) | 1.79 (0.44) |
| Synthesis, long | 4.74 (0.45) | 5.75 (0.47) | 6.04 (0.47) |
| Synthesis, 1000 characters | 14.33 (0.53) | | |

- The English short sentence was the first synthesis of the series, which may explain its later start.
- Words, languages and the two errors in the long Italian recording were the same as in the trial, and so was "Thank you." for silence and noise.
- **These services were not the versions of the setup above:** both processes had been started before the last change of their files. The times are close to those of the trial.

## 4. Traces of requests

`scripts/speech_privacy_check.py` sent a sentence with rare words, defective requests and abandoned ones. After each, it searched the output of both services, new files in the temporary folders, `data/`, and the log of Nexus at `DEBUG`, for the words, the recording, and the reference voice with its text.

| Request | Corrected servers | Old servers |
|---|---|---|
| Successful, both services | No trace | **Transcript in the log, recording in a file** |
| Recognition: refused with 422 | No trace | No trace |
| Recognition: damaged recording | No trace | **Recording in a file** |
| Recognition: abandoned | No trace | **Transcript in the log, recording in a file** |
| Synthesis: refused, damaged voice, abandoned early and late | No trace | No trace |

- **The old Whisper is the control:** the search finds what is there. Its leftover file was redirected to a temporary folder for this.
- **The old TTS server was not caught, and that proves nothing about it.** Its fault concerns failures inside the model, which cannot be provoked from outside. Only the tests of that server cover its correction.
- **Ollama listens on all interfaces,** so the check fails as a whole. The two services that Kenneth runs did so too when this was written.

### State of the privacy gate

| # | Item | State |
|---|---|---|
| 1 | Whisper logs no transcript | Shown for the version on disk. Review and commit are open |
| 2 | TTS logs no text | Shown from outside for the version on disk. Review and commit are open |
| 3 | Recordings of the past | `/tmp/talkwithme-last.weba` still exists |
| 4, 5 | Local access only | **Open** for all three services |
| 6 | A test phrase leaves no trace | Shown for the copies. To be repeated with the services that will be used |

**Nothing here opens the gate.** Kenneth confirms each item.

## 5. Limitations

- One computer, one voice for each language, and voices that are easy to understand. **This says nothing about a person across a room.**
- Word errors compare words. They do not say whether the meaning was understood.
- The samples contain no numbers, names or dates.
- Whether the voice sounds right can only be heard.
