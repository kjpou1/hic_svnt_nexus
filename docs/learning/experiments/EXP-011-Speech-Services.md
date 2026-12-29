# EXP-011 — Speed, Accuracy and Privacy of the Speech Services

- **Date:** 2026-12-28
- **Checkpoint:** Milestone 04, 04.2b
- **Status:** **The benchmark is complete** and valid as a measurement of warm services, with [two qualifications](#what-this-run-does-not-show). All experiments passed [from the page](#from-the-page). **Still open:** nobody has judged the voice, and the [check of the servers' traces](#4-traces-of-requests) has to be repeated with the services that will be used. **The privacy gate is not confirmed**
- **Operator and analysis:** Claude, on Kenneth's MacBook. Kenneth ran the complete benchmark. Nobody has judged the voice yet
- **Evidence:** [`benchmark.py`](EXP-011/benchmark.py), its [complete run](EXP-011/benchmark.jsonl) and its [trial round](EXP-011/trial.jsonl), the 21 results that Kenneth saved [from the page](EXP-011/page/), and the privacy check with the [corrected](EXP-011/privacy-check-corrected-servers.txt) and the [old](EXP-011/privacy-check-old-servers.txt) servers

Only fixed sentences and synthetic voices were used. No speech of a person was sent.

> **Added on 2026-12-29:** what followed from this experiment is in [findings 3 and 4](../milestone-04-engineering-findings.md#3-whisper-invents-words). The privacy gate was confirmed later; see the [specification](../../specifications/milestone-04-voice.md#privacy). The text below is unchanged.

## 1. Questions

1. How long do recognition and synthesis take, alone and while Ollama generates?
2. Are the [approved limits](../../specifications/milestone-04-speech-services.md#time-limits) of 10 s, 20 s and 1000 characters compatible?
3. What does the next request wait for, after an abandoned one?
4. Are the words and the language of three languages recognized?
5. What does Whisper understand if nobody speaks?
6. Do the adapters block the event loop?
7. What do requests leave behind in the services?

## 2. Running the benchmark

Takes about 16 minutes. Meanwhile, nothing else should use the GPU, above all no experiments of the Lab. The complete run was started without step 2; see [its limits](#what-this-run-does-not-show).

1. `config/nexus.toml` needs `[voice.stt]` and `[voice.tts]`, **with `seed = 7`.** The samples must exist: `uv run python scripts/speech_samples.py`.
2. **Start both services again directly before,** on `127.0.0.1`, with `PYTHONUNBUFFERED=1` and their output in files. The benchmark does not need the last two, but the [privacy check](#4-traces-of-requests) does. Their first requests are measured separately.
3. From the root of the repository:

```bash
uv run --frozen python docs/learning/experiments/EXP-011/benchmark.py \
    --config config/nexus.toml > docs/learning/experiments/EXP-011/benchmark.jsonl
uv run --frozen python docs/learning/experiments/EXP-011/benchmark.py \
    --summarize docs/learning/experiments/EXP-011/benchmark.jsonl
```

It records the revision of Nexus, the checksums of servers, samples and voice, the models, and every single value. Each round has all rows in a new order, first idle and then while Ollama generates.

Every row has 10 repetitions, as the [protocol](../../specifications/milestone-04-speech-services.md#8-benchmarks) requires, also the reply of 1000 characters.

**What counts as measured under load:** Ollama must generate before the request, during it, and still after it, without a pause of more than 2 s. Otherwise the value is written as `invalid` with its reason, is left out of the summary, and is measured again, at most three times. In a short try with the real services, the longest pause was 0.18 s. If Ollama does not generate at all, the benchmark ends, and the summary says `INCOMPLETE`.

**What counts as a delay of the event loop:** also blocking before the first suspension of the work, and directly before its end. The version of the benchmark at `df50820` missed both, so **its values for the event loop, also those of the trial below, are lower limits.**

### Setup of the trial

| Component | Version |
|---|---|
| Computer | Apple M2 Max, 64 GiB, macOS 26.6.2, Python 3.12.1 |
| Nexus | `622b93b` with the uncommitted changes of 04.2b. Afterwards, the creation of the adapters moved to `core/speech.py`, without other changes |
| Whisper | `mlx_whisper_fastapi.py`, SHA-256 `3d2ec741…`; MLX 0.32.2, mlx-whisper 0.4.3; `whisper-large-v3-turbo` at `a4aaeec0` |
| Qwen3-TTS | `server_qwen3TTS_mlx.py`, SHA-256 `582a5609…`; MLX 0.32.2, mlx-audio 0.5.4; `Qwen3-TTS-12Hz-1.7B-Base-8bit` at `e7dd0585`; seed 7 |
| Ollama | 0.40.21, `qwen3.5:9b`, `num_ctx` 4096 |

Both servers were copies on loopback, started for this, and not those that Kenneth runs.

## 3. Results

### The complete run

Ten rounds, run by Kenneth on 2026-12-28 with Nexus at `922b81a`, on the computer and with the models of the [setup below](#setup-of-the-trial). 272 values, none of them invalid. The longest pause of Ollama under load was 0.32 s.

| Seconds until complete: median (slowest) | Idle | While Ollama generates |
|---|---|---|
| Recognition, 1.5 s of speech | 0.86 (1.05) | 1.57 (1.99) |
| Recognition, 4.8 s | 0.81 (1.11) | 1.56 (1.91) |
| Recognition, 18.5 s | 0.86 (1.25) | 2.02 (2.33) |
| Synthesis, 26 characters | 0.78 (0.94) | 2.63 (2.84) |
| Synthesis, 101 characters | 1.78 (1.91) | 7.36 (7.77) |
| Synthesis, 337 characters | 4.86 (5.16) | **`timeout` in 7 of 10;** the others 18.19, 18.24 and 19.98 |
| Synthesis, 1000 characters | 15.38 (15.89) | **`timeout` in 10 of 10** |

| Seconds until the first audio: median (slowest) | Idle | While Ollama generates |
|---|---|---|
| 26 characters | 0.46 (0.57) | 1.23 (1.38) |
| 101 characters | 0.47 (0.54) | 1.23 (1.49) |
| 337 characters | 0.49 (0.60) | 1.05 (1.18), from the three that were complete |
| 1000 characters | 0.61 (0.77) | Not known |

| Other rows, idle | |
|---|---|
| Italian, recognition | 0.71 (0.89) short, 0.67 (0.94) medium, 0.85 (1.46) long |
| Spanish, recognition | 0.78 (1.33) short, 0.74 (1.28) medium, 0.95 (1.09) long |
| After an abandoned request | Recognition 1.29 (1.53) instead of 0.86, synthesis 0.80 (0.94) instead of 0.78 |
| Longest delay of the event loop | 16 ms during synthesis, 1 ms during recognition, 5 ms without work |
| Words | 0 errors in every recording but the long Italian one, which had 2 of 55 in all ten rounds |
| Language | Right every time |
| **Silence and faint noise** | **"Thank you." in all 20,** as English |

**Judged by the [criteria of the protocol](../../specifications/milestone-04-speech-services.md#8-benchmarks):**

| Criterion | Result |
|---|---|
| Idle, recognition and synthesis are complete within their limits | Passed |
| The event loop is never blocked for more than 50 ms | Passed |
| Every clean sentence gets the right language | Passed |

**What follows:**

- **The limit of 1000 characters does not fit 20 s of synthesis** when something else generates at the same time. For voice, 04.3 proposes 300, with about 100 preferred. 300 are only confirmed for an idle computer, and 100 for both.
- The time of recognition hardly depends on the length of the speech.
- A transcript of a recording without speech must not be trusted.

### What this run does not show

| | |
|---|---|
| **No cold start** | Both servers had been running for a long time (53 minutes and almost 5 hours) and had served other requests, although the [instructions](#2-running-the-benchmark) ask for a restart. The two values marked `first` in the evidence, 1.09 s and 1.47 s, are therefore **not** first requests after a start. All values are warm. Only the trial measured services that had just been started |
| **Uncertain revision of the servers** | Both processes were started before the last change of their files. The evidence contains checksums of the **files**, so they do not identify the code that ran. The benchmark cannot see this |
| Not on loopback | The servers listened on all interfaces. Only synthetic speech was sent |

Kenneth decided to keep the run as qualified evidence for times, and not to repeat it. It says nothing about the privacy of the corrected servers.

### The trial round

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
| Longest delay of the event loop | At least 3 ms during synthesis, and 1 ms during recognition and without work. Allowed are 50 ms. To be measured again |
| Words | 0 errors for eight of nine recordings, and 2 of 55 words for the long Italian one: "abomesticati" for *addomesticati*, "protevono" for *proteggono* |
| Language | Right for all nine |
| **Silence and faint noise** | **"Thank you."** for both, as English |

**What it suggested, before the complete run:**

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

**The corrected servers were checked again with the present version of the check, as copies on loopback. The old servers were only checked with the first version,** which waited a fixed time and only named what it could not search. The present version fails in these cases:

- Something could not be searched: a folder or file that cannot be read, a file above 200 MB, output that was shortened or replaced, output that also goes elsewhere or through a buffer, or an unknown temporary folder.
- A request may be unfinished: the services must have used no processor time for 3 s. For an abandoned request, they must also have worked on it before, and then complete another request.

**Processor time is evidence from outside and no proof.** The check has to be repeated with the services that will be used.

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
| 2 | TTS logs no text | Shown only from outside, for the version on disk. Review and commit are open |
| 3 | Recordings of the past | `/tmp/talkwithme-last.weba` still exists |
| 4, 5 | Local access only | **Open** for all three services |
| 6 | A test phrase leaves no trace | **Open.** Shown for the copies. To be repeated with the services that will be used |

**Nothing here opens the gate.** Kenneth confirms each item.

## 5. Limitations

- One computer, one voice for each language, and voices that are easy to understand. **This says nothing about a person across a room.**
- Word errors compare words. They do not say whether the meaning was understood.
- The samples contain no numbers, names or dates.
- Whether the voice sounds right can only be heard.
