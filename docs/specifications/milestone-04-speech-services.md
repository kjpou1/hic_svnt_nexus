# Checkpoint 04.2: speech service integration

**Status:** detailed design, 2026-12-28, **approved** after independent architectural review of `3f56357`, with four [clarifications](#clarifications-of-the-review) that this version includes. **04.2a was accepted** after its independent review at `622b93b`. **04.2 with 04.2b was accepted by Kenneth on 2026-12-29;** no separate review of the code of 04.2b is recorded. The privacy gate was [confirmed](milestone-04-voice.md#privacy) on 2026-12-28. The automated criteria of section 10 were matched with their tests on 2026-12-29. What stays open there was not recorded; see the [closure assessment](milestone-04-validation.md#10-criteria-at-the-closure).
**Code baseline:** `1631f5f`, branch `feature/voice-integration`.
**Belongs to:** [Milestone 04](milestone-04-voice.md), whose [section 9](milestone-04-voice.md#9-speech-services) is approved and stays authoritative. This document makes it precise. Where it differs, [section 11](#11-differences-and-decisions) says so.

| Mark | Meaning |
|---|---|
| **[code]** | Read in Nexus at the baseline |
| **[server]** | Read in the source of the speech servers as they are on disk today |
| **[measured]** | From [EXP-009](../learning/experiments/EXP-009-Voice-Design-Measurements.md), or measured for this design on the same M2 Max, as stated |
| **[estimate]** | Calculated from measurements, and not observed |

## 1. Goal and scope

Nexus can turn a recording into text and a text into speech, with the two services that already run on this computer. Each can be tried alone in the Experiment Lab, and its speed is known.

| In 04.2 | Not in 04.2 |
|---|---|
| Contracts for STT and TTS, without a provider in them | The voice pipeline, speech detection, endpointing, the second engine (04.3) |
| One adapter for each of the existing services | Further providers, a registry, automatic fallback, switching while Nexus runs |
| Conversion of audio at the edges | Resampling. None is needed |
| Admission, time limits, cancellation, translation of errors | Queues, repetition, scheduling of the GPU |
| Experiments, benchmarks, and the privacy gate | **Transcribing the microphone.** See below |
| | Device event history and observability of the voice pipeline, which stay planned for 04.3 |
| | Services on other computers ([D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer)), and changes of the servers |

**No code of 04.2 connects the microphone of a device to a speech service.** Household speech therefore cannot reach one by mistake, whatever the state of the privacy gate is. That connection comes with 04.3. No new dependency is needed.

## 2. What exists

### In Nexus [code]

| Existing | Use |
|---|---|
| `create_inference_client()` in `inference/client.py`: a connection for each exchange, no proxies | Reused as it is, one client shared by both adapters |
| `OllamaProvider`: admission, one deadline, limited cleanup, errors raised without their cause | The same rules. The parts that all adapters need are [moved to one place](#shared-exchange) |
| `parse_object()` in `inference/protocols/ndjson.py`: strict JSON object | Reads the transcript |
| `is_loopback()` and the activation checks of inference | The same restriction |
| `AudioFormat`, `SPEECH_FORMAT` in `devices/base.py` | Shared by devices and speech; see [boundaries](#boundaries) |
| `LimitedStreamingResponse`, `require_lab_access`, the events of the Lab | Reused by the new experiments |
| Empty modules in `voice/`, `inference/stt/`, `inference/tts/` | Filled, as far as 04.2 needs them |

### The services [server]

| | STT: `mlx_whisper_fastapi.py` | TTS: `server_qwen3TTS_mlx.py` |
|---|---|---|
| Endpoint | `POST /v1/audio/transcriptions`, multipart, port 5001 | `POST /stream`, JSON, port 7500 |
| Request | `file`, `response_format=json`, optional `language` | `text`, `audio_base64`, `reference_text`, `language`, `seed`, `streaming_interval`. Unknown fields are refused |
| Answer | JSON: `text`, `language`, and probabilities of languages | Raw `pcm_f32le`, 24 kHz, mono. Three headers name format, rate and channels |
| Model | Large-v3-turbo, chosen on the command line. **No endpoint says which one runs** | Qwen3-TTS 1.7B Base 8-bit, named by `/health` |
| Loading | **With the first request** | At start |
| Status 200 is sent | After the transcription | After the **first piece of audio,** so failures before it are ordinary 500s |
| Several requests | A lock. Others wait without being told | The same |
| Client leaves | Computes to the end | Ends after the current piece. **While it waits for the lock, or before the first piece, only once that piece is computed** |
| Languages | Detected | 10, among them `en`, `it` and `es`, which are also the codes that Whisper returns |
| **422** | Lists the invalid fields | **Returns the rejected input,** which contains the text or the reference voice |

Consequences for the adapters:

- The bodies of failed responses are **never read,** neither for a message nor for a log.
- The file name in the request is logged by the STT server. It is the constant `speech.wav`.
- Nexus has no setting for the STT model. It could not be sent, and would claim something that nobody verified.

## 3. Contracts

In `voice/speech.py`. The consumer owns them, as for [inference](../adr/0004-inference-provider-contract.md): adapters translate, and only the runtime knows which one is used.

```python
type SpeechErrorCode = Literal[
    "busy",
    "timeout",
    "unavailable",
    "invalid_response",
    "service_error",
    "gain_unsupported",  # Added in Milestone 05
]


class SpeechError(Exception):
    """A speech service failed. Holds only a known code, never text or audio."""

    code: SpeechErrorCode


@dataclass(frozen=True, slots=True)
class Transcript:
    text: str = field(repr=False)  # without surrounding blanks; may be empty
    language: str  # as reported by the service, such as "en"


class SpeechToText(Protocol):
    async def transcribe(self, pcm: bytes) -> Transcript:
        """Transcribe one recording in SPEECH_FORMAT: 16 kHz, mono, PCM16."""


class TextToSpeech(Protocol):
    @property
    def audio_format(self) -> AudioFormat: ...

    def synthesize(self, text: str, language: str) -> AsyncGenerator[bytes]:
        """Yield PCM16 in audio_format, in pieces of any size but whole samples."""
```

| Rule | Reason |
|---|---|
| Both are independent. Either may be absent | Each is tried alone, and fails alone |
| The contract speaks **PCM16 only.** WAV, base64 and 32-bit floats belong to one service each | Another service may want something else |
| `synthesize` yields pieces, although the first consumer collects them | Playing them at once later changes only the consumer ([decision of section 3](milestone-04-voice.md#3-decision-speech-synthesis)) |
| Whoever uses `synthesize` closes it, with `aclosing` | Closing it ends the exchange, as for a provider |
| **No deadline in the arguments.** The caller limits a call with `asyncio.timeout_at`, which cancels it; see [streaming](#streaming-and-ownership) | One mechanism. The adapter has its own limit in addition |
| Wrong arguments raise `ValueError`, before a place is taken: whatever breaks the [bounds](#bounds), half a sample, a blank text, halves of characters | They are defects of the caller, and not answers of a service |
| An **empty transcript is a result,** as is a language that Nexus does not support | Only the pipeline knows what they mean |
| `repr` never shows content: not the text of a `Transcript`, not the PCM of a `Speech`, not the reference voice or its text | So that it cannot get into a log by accident |

### Collecting a reply

One function decides whether a reply may be played. The Lab uses it now, and the pipeline in 04.3:

```python
@dataclass(frozen=True, slots=True)
class Speech:
    pcm: bytes = field(repr=False)
    audio_format: AudioFormat


async def collect_speech(tts: TextToSpeech, text: str, language: str) -> Speech: ...
```

It refuses a reply longer than 60 s before keeping the piece that exceeds it, one shorter than 0.1 s, and one of zeros only, always with `invalid_response`. It closes the exchange on every path. These three rules hold for every service. Those about headers, framing and values belong to the [adapter](#text-to-speech).

### Streaming and ownership

The rules of `OllamaProvider` apply unchanged to `synthesize`:

1. **No time limit spans a `yield`.** Each step, such as waiting for the next piece, has its own limit up to the common deadline, and leaves it before a piece is handed out. A limit that stayed active would interrupt the consumer's code instead of the exchange.
2. **While the consumer holds a piece, nothing is limited.** The deadline goes on, but is noticed only at the next step, which then raises `timeout` and delivers nothing more. Until then, the connection and the place stay taken.
3. **Therefore the consumer owns three things:** a deadline of its own, if it needs a shorter one; asking for the next piece without waiting for anybody else; and closing the generator, with `aclosing`. A generator that is dropped without being closed is a defect.
4. A consumer's own `asyncio.timeout` must not span a `yield` of the consumer either. Around `await collect_speech(…)` it is safe, because that is not a generator.

**A browser never holds a place.** `collect_speech` asks for the pieces without a break, and returns only after the exchange was closed and the place given back. Whoever reports to a browser, such as an experiment, **collects first and yields afterwards.** A slow or stalled browser then holds its own response, which `send_timeout` ends, and no speech service. Handing pieces of `synthesize` on to a client directly is not allowed.

### Bounds

All are checked before a place is taken and before a connection exists, except those of an answer.

| What | Limit | Checked by | Otherwise |
|---|---|---|---|
| Recording for STT | More than 0 and at most 30 s, which is 960,000 bytes. Requests of a device end after 20 s; Whisper works in windows of 30 s | Contract | `ValueError` |
| Text for TTS | 1 to 1000 characters | Contract | `ValueError` |
| Language | Two or three lower-case letters | Contract | `ValueError`; `invalid_response` if a service reports it |
| Reference recording | More than 0 and at most 7,000,000 bytes. Base64 keeps it below the 10,000,000 characters that the server accepts | Start of Nexus | `VoiceActivationError` |
| Reference text | 1 to 1000 characters, in at most 4,000 bytes of UTF-8 | Start of Nexus | `VoiceActivationError` |
| Time limits | More than 0 and at most 60 s, finite | Configuration, and again by the adapter, because copying settings skips validation | Nexus does not start |
| Answer of STT | 64 KiB, counted while reading; its text at most 4000 characters | Adapter | `invalid_response` |
| Seed for TTS | 1 to 1000, as the server requires | Configuration, and again by the adapter | Nexus does not start |
| Reply of TTS | 0.1 to 60 s | `collect_speech` | `invalid_response` |

Files are read only up to one byte more than their limit, so a wrong path cannot fill the memory.

### Boundaries

```text
 lab/speech.py ──> voice/speech.py <── inference/stt/whisper.py ──┐
 (04.3: voice/pipeline.py)    ^                                   ├──> inference/exchange.py, client.py
                              └─────── inference/tts/qwen.py  ────┘
 core/speech.py checks the configuration and creates the adapters, as contracts, for
 core/runtime.py and for the scripts
```

| Module | May import from Nexus |
|---|---|
| `voice/speech.py` | `core/audio.py` |
| `inference/stt/`, `inference/tts/` | `voice/speech.py`, `core/config.py`, `core/audio.py`, `inference/` helpers |
| `lab/speech.py` | `voice/speech.py`, `lab/`. **No adapter** |
| `harness/` | Unchanged: nothing of voice |

- **`AudioFormat` and `SPEECH_FORMAT` move from `devices/base.py` to a new `core/audio.py`.** Otherwise a speech adapter would import the contracts of devices. `devices/base.py` imports them, so existing imports keep working.
- `tests/unit/test_boundaries.py` gets these rules, and its rule for the Lab is widened by exactly `voice/speech.py` and `core/audio.py`.

## 4. Audio formats and conversion

```text
 Donkey ──PCM16, 16 kHz──> Nexus ──WAV, 16 kHz──> Whisper
 Donkey <──PCM16, 24 kHz── Nexus <──float32, 24 kHz── Qwen3-TTS
```

| Boundary | Conversion | Where | Cost on the M2 Max |
|---|---|---|---|
| To STT | A WAV header in front of the unchanged samples, with `wave` | STT adapter | Below 0.1 ms for 20 s [measured now] |
| Reference voice | Base64, once when Nexus starts | TTS adapter | 2.8 ms, once [measured now] |
| Request to TTS | JSON of 3.6 MB, nearly all of it the reference voice | TTS adapter | 7.5 ms for each reply [measured now] |
| From TTS | float32 to PCM16, for each piece | TTS adapter | 2.5 ms for 0.5 s of audio [measured now] |
| To the device | None. The Donkey has played 24 kHz since [EXP-010](../learning/experiments/EXP-010-Device-Audio.md) | | |

- **Nothing is resampled,** so no numerical library is needed.
- The rule for a sample `x`: not finite is an error; otherwise it is limited to -1 to 1, multiplied by 32767 and rounded. The byte order is little-endian, whatever the computer uses.
- The conversions run in the event loop, because each takes a few milliseconds and other work runs between the pieces. HTTPX delivers at most 64 KiB at once, which is 0.7 s of audio. **On a slower computer this has to be measured again** before Nexus is deployed there.

## 5. One exchange with a service

### Admission

| | STT | TTS |
|---|---|---|
| Places | 1, in the adapter | 1, in the adapter |
| Taken | At the start of `transcribe` | With the first step of `synthesize`, and not when it is called |
| If none is free | `busy` at once. No connection is opened | The same |
| Given back | After the connection was closed, on every path | The same |

There is one adapter of each kind for the whole process. The Lab, and from 04.3 on all devices, share its place. There is no setting for the number, because both servers compute one request at a time. **A free place does not say that the server is idle;** see the [approved explanation](milestone-04-voice.md#admission-and-time-limits).

### Time limits

| Limit | STT | TTS |
|---|---|---|
| Whole exchange, from admission to the last byte | 10 s | 20 s |
| Connecting, within it | 5 s | 5 s |
| Silence of the service | Not limited separately: Whisper is silent until it has finished | The same, so that waiting for the lock does not have two different limits |
| Cleanup, in addition | 5 s | 5 s |

- Both whole limits are settings. The caller can only shorten them.
- A result that is complete after its deadline is a `timeout`, also if the bytes had arrived.
- The time for a consumer of `synthesize` counts too. It must not hold pieces back; `collect_speech` does not.

**The limits may not fit the longest replies.** The approved limits allow 1000 characters, 20 s of synthesis, and 25 s from the end of speech to the first sound. In EXP-009, 337 characters took 4.76 s, and synthesis was 3.4 times as slow while Ollama generated:

| Reply | Audio | Synthesis alone | While Ollama generates |
|---|---|---|---|
| 337 characters | 15.4 s [measured] | 4.76 s [measured] | 16 s [estimate] |
| 1000 characters | 46 s [estimate] | 14 s [estimate] | **48 s [estimate], a `timeout`** |

With STT and the model before it, 14 s are already close to the 25 s. The [benchmarks](#8-benchmarks) measure this. If the estimate holds, the limit of characters is lowered **before 04.3**, because that is honest to the listener and a longer wait is not.

### Cancellation

The task that calls an adapter owns the exchange. There are no tasks in the background.

| Cancelled | What happens |
|---|---|
| Before admission | Nothing was taken |
| While connecting, sending or waiting | The connection is closed within the cleanup limit, the place is given back, and `CancelledError` goes on unchanged |
| Between two pieces of TTS | The same, by closing the generator |
| During the cleanup | The transport is discarded as in `IsolatedConnections`, and the place is given back |

**Afterwards, the service may still work.** Whisper computes to the end; TTS until the current or first piece is complete. The next request then waits in the server, within its own time limit.

### Translation of errors

| Cause | Code |
|---|---|
| The place is taken | `busy` |
| A deadline, or a timeout of HTTPX | `timeout` |
| Cannot connect, the connection breaks, a protocol error of HTTP | `unavailable` |
| **The body of a reply breaks off after status 200** | `invalid_response` for TTS, as [approved](milestone-04-voice.md#checks-of-synthesized-audio), and for STT |
| Status 408, 429, 502, 503, 504 | `unavailable` |
| Status below 400 other than 200, such as a redirect | `invalid_response`. Redirects are never followed |
| Every other status, 422 among them | `service_error` |
| An answer that breaks the rules below | `invalid_response` |
| `CancelledError` | **Not translated** |
| Anything else | A defect. It goes on as it is, to whoever logs defects |

- A `SpeechError` is raised **outside the handler** of the original error. HTTPX errors hold their request, and that contains the audio or the text.
- An adapter logs nothing about an exchange. The caller logs the code.
- Defects need care: a traceback names lines of code, but the message of an exception could quote a value. The adapters therefore never pass values of the content to exceptions, and a test searches the log for them.

### Logs of the HTTP libraries

HTTPX and HTTPCore write to the log on their own, before an adapter can judge an answer. Reproduced with every adapter, Ollama's too:

| Written by | Level | Contains |
|---|---|---|
| HTTPX, "HTTP Request: …" | **INFO, which Nexus uses** | The status text of an answer |
| HTTPCore | DEBUG | All headers, and whatever is malformed in the status line, the headers or the framing of the body |

**Rule: nothing that these libraries log is passed on, at any level.** `discard_http_logs()` adds a filter to each of their loggers.

- It is **permanent and applies to the whole process.** Nothing is changed for a single request, because other tasks run meanwhile.
- A filter was chosen because it survives a later configuration. `disabled` does not: Uvicorn configures logging at its start, and enables every existing logger again. A level can be overridden by whoever wants to see more.
- Every adapter installs it, so it does not matter who created the client. A test compares the list of loggers with the installed versions, so an update cannot add one unnoticed.
- **The price:** the line "HTTP Request … 200 OK" disappears from the log, also for Ollama. The records of Nexus contain the outcome as a code. Whoever has to examine the protocol uses a tool of their own, with synthetic data.
- The filter does not cover other libraries, such as those used by the export to LangSmith, which never gets content.

Answers may also set cookies. The shared client would have sent them to every other service on this computer, because cookies do not depend on the port. **It keeps none.**

### Speech to text

`WhisperTranscriber` in `inference/stt/whisper.py`. An answer is valid if all of this holds:

- Status 200, no content encoding, at most 64 KiB, counted while reading.
- One JSON object by the rules of `parse_object`, with a `text` and a non-empty `language`, both strings without halves of characters. Other fields are ignored.

### Text to speech

`QwenSynthesizer` in `inference/tts/qwen.py`. It sends the reference text, which selects the same way of cloning as `/synthesize`, and an interval of 0.5 s, as measured. Before it yields anything, it checks the status, the encoding and the three headers. For every piece it checks and keeps back up to 3 bytes of an incomplete sample. At the end, none may be left.

### Shared exchange

`OllamaProvider` contains what both adapters need too: a deadline for each step, a limited cleanup, and the undecoded body [code]. A third and fourth copy of this difficult code would be wrong.

**Approved:** these helpers move to `inference/exchange.py`, unchanged in behaviour, in a **commit of their own** before the adapters. The tests of the Ollama adapter must pass without being edited. The only visible difference is the name of the logger that reports a failed cleanup. There is no common base class.

The two speech adapters share more than that, because their admission and their codes are the same. `inference/speech.py` holds one exchange with a speech service: the place, the deadline, the translation of errors and the cleanup. The adapters add only what differs, which is the request and the meaning of the answer.

## 6. Configuration and activation

```toml
[voice.stt]
base_url = "http://127.0.0.1:5001"
timeout = 10.0

[voice.tts]
base_url = "http://127.0.0.1:7500"
timeout = 20.0
reference_audio = "assets/donkey-reference-v5.wav"  # relative to where Nexus is started
reference_text = "assets/donkey-reference-v5.txt"
# seed = 7  # 1 to 1000; the same text then gives the same audio; without it, each reply varies
```

- **A service exists if its section does.** Without both, nothing is created, and Nexus behaves as today.
- **`voice.enabled` comes with 04.3.** Before, it would switch on something that does not exist. As unknown settings prevent the start, nobody can believe that voice is on.

`VoiceActivationError` prevents the start, and names the setting without quoting its value:

| Checked | Otherwise |
|---|---|
| The address is on loopback, `http` or `https`, without credentials, query or fragment | Refused. Loopback says where Nexus sends, and **not who else can reach the service;** that is the [privacy gate](#9-privacy-validation) |
| Nexus itself listens on loopback | Refused with `--lan`, as for inference |
| The voice files are regular files | Refused. Reading a pipe could block the start |
| Both files of the voice are readable and within their [bounds](#bounds); the text is UTF-8 and not blank | Refused |

The services are **not contacted** at the start. An unreachable one is reported by whoever needs it. The runtime owns the HTTP client, and closes it after the requests have ended, as for inference.

## 7. Experiments in the Lab

This is the section of 04.2 for the [Lab specification](experiment-lab.md). Its rules apply: one implementation for page and terminal, events only, nothing stored by Nexus.

| Experiment | Question | Settings | Reports |
|---|---|---|---|
| **`recognition`** | What does the STT service understand, and how fast? | One sample | The transcript next to the original text, the language, time, seconds of audio, word errors |
| **`synthesis`** | Does the TTS service produce a valid reply, and how fast? | One sentence | Time to the first audio and to the end, seconds of audio, characters for each second, peak |

- **They are independent.** `recognition` needs no TTS, and `synthesis` no STT. Neither needs a device, so a Donkey stays available meanwhile.
- Checks: `recognition` checks that the language is the expected one, and for silence and noise it has no check. **An invented sentence is there a finding, and not a failure.** Word errors are a measurement without a verdict. `synthesis` checks nothing beyond `collect_speech`, whose refusal is an error.
- An experiment lasts at most as long as its exchange, because nothing else in it waits.

### Samples and sentences

Both are fixed lists in `lab/speech.py`. **There is no field for free text or an upload.** Results may therefore contain texts, since all of them are in the repository or were computed from it.

| | Source |
|---|---|
| Sentences for `synthesis` | English, Italian and Spanish; short, medium and long as in EXP-009; one of 1000 characters |
| Speech for `recognition` | The same kind of sentences, spoken by voices of macOS. **Without numbers:** a service may write them as digits, which would count as errors although nothing was misunderstood. `scripts/speech_samples.py` creates them in `assets/speech-samples/`, which Git ignores. Without them, the experiment reports `sample_missing` |
| Silence and faint noise | Computed, with a fixed seed |

The script for the samples needs macOS. On another computer, the files are copied there. It refuses a voice that is not installed: `say` silently takes another one instead, and an English voice reading Spanish then looks like a fault of the STT service. This happened during the first try with the real services.

### Interface

`POST /api/lab/speech/{experiment}` with settings such as `{"sample": "en-short"}`. Access, content type, limits and streaming are those of the [existing route](experiment-lab.md#6-http-interface).

| Status | When |
|---|---|
| 200 | The experiment has begun. `busy` and all other codes of section 3 are reported in `experiment_finished`, because the place is taken by the first step |
| 409 | `service_not_configured` |
| 403, 404, 413, 415, 422 | As for a device |

`GET /api/lab/speech` returns, for each experiment, whether its service is `configured`, and its `choices`: each name with the text that is spoken, or `null` for a sample without words. **Added during the implementation:** the page has to know this before it can explain a missing service, and the texts stay in one place. It has the same access rules, and contacts no service.

| Change of the events | |
|---|---|
| `experiment_started` | `device_id` may be `null` |
| `transcript` | New: `text`, `expected`, `language`. Used by `recognition` only |
| `experiment_finished` | The codes of `SpeechErrorCode`, and `sample_missing` |

The helper that adds the beginning and the end moves from `lab/device.py` to a module of its own, `lab/report.py`, so that both subjects share it. The page groups the experiments under *Device* and *Speech*, and explains that a service is not configured instead of offering *Start*.

**In the terminal,** `scripts/speech_lab.py recognition en-short --repeat 10` works also while Nexus runs. It has adapters of its own then, so it **does not share the place** with Nexus and may wait in the server. `synthesis … --output FILE` writes a WAV file, which is the way to hear and judge the voice in 04.2. It never overwrites a file.

## 8. Benchmarks

Recorded as EXP-011, with a script that uses the adapters, so that it measures what conversations will use.

| | Protocol |
|---|---|
| Versions | Revision of Nexus; commit or SHA-256 of each server; models and their revisions; MLX, Ollama and macOS. The STT model is read from the command line of the process |
| Fixtures | Checksums of samples and reference voice. TTS with seed 7 |
| Repetitions | 10 warm ones for each row. The first request after a start of the server is reported **separately** |
| Reported | Median, slowest, and every single value in the evidence. No percentiles, because ten values do not support them |
| Order | Rows are interleaved, so that a busy moment does not hit only one |
| Load | A value counts as measured while Ollama generates only if Ollama did so before, during and after it. Otherwise it is marked as invalid and measured again |

| # | Measured | Conditions |
|---|---|---|
| 1 | STT for about 1.5 s, 5 s and 20 s of speech | Idle, and while Ollama generates |
| 2 | TTS for short, medium, long and 1000 characters | The same |
| 3 | The next request after an abandoned one, STT and TTS | Abandoned after 0.3 s |
| 4 | Word errors and detected language, for each of three languages | Idle |
| 5 | Text for silence and noise | Idle |
| 6 | Longest delay of the event loop during a synthesis | Idle |

**What counts as passed** [provisional; these are the approved limits and not wishes]:

- Idle, every exchange of rows 1 and 2 is complete within its time limit. For the 1000 characters, a failure does not fail the checkpoint, but lowers the limit of characters as described in [section 5](#time-limits).
- The event loop is never blocked for more than 50 ms by an adapter.
- Every clean sentence is assigned the right language.
- Everything else is recorded without a verdict: times with Ollama, abandoned requests, word errors and invented text. They are the baseline for 04.3.

Synthetic voices are easy to understand. **These numbers say nothing about a person speaking across a room.**

## 9. Privacy validation

The [privacy gate](milestone-04-voice.md#privacy) stays as approved. State on 2026-12-28, checked again for this design:

| # | Item | Found |
|---|---|---|
| 1 | Whisper logs no transcript | Corrected on disk, not reviewed, and the file is **not tracked** by its repository. The process was started before the correction, so **the old version runs** |
| 2 | TTS logs no text | Corrected on disk, uncommitted, not reviewed. **The old version runs** |
| 3 | Recordings of the past | `/tmp/talkwithme-last.weba` exists |
| 4, 5 | Local access only | **All three services listen on all interfaces** |
| 6 | A test phrase leaves no trace | Open |

### Order of the work

1. The corrections are reviewed and committed in their own repositories, by Kenneth's decision. The gate then names a revision, and not a file that may change.
2. Kenneth restarts the services on loopback, with their output in files, and removes the old recording.
3. `scripts/speech_privacy_check.py` collects the evidence. It **only reads and sends synthetic requests;** it neither stops services nor deletes anything.
4. From another computer, connecting to the three ports is refused.
5. Kenneth confirms each item. The result is recorded in EXP-011, with date and revisions.

### What the script checks

| Check | Method |
|---|---|
| Who listens | `lsof` for the ports of the three services: every address is loopback |
| What runs | The start of each process is later than the last change of its file |
| Success leaves nothing | A sentence with a rare phrase goes through TTS and STT. Then the phrase, and a sequence of the recording's bytes, are searched in the logs, and in the files in the temporary folders that are newer than the check |
| **Refused requests (422) leave nothing** | A request without its recording for STT, and one with the phrase and an unknown field for TTS. The TTS answer contains the phrase, which is known; the logs must not |
| **Internal errors leave nothing** | A damaged recording for STT, and a damaged reference voice for TTS, each with the phrase where the request has a text |
| **Cancellation leaves nothing** | Requests abandoned before the first byte of the answer, and in the middle of it |
| **The reference voice leaves nothing** | Its text, and sequences of its bytes and of their base64, are searched after each of the cases above |
| **Recordings are not kept** | After each case, and after the time a request takes to end in the server, no new file with the recording exists in the temporary folders |
| Nexus itself | The same search in its log and in `data/` |

It prints which places it searched, and fails if a log is missing, because a search that found no file proves nothing. The logs are found by asking the system where each process writes its output. A case fails if the service did not answer as intended, because it then proves nothing either.

**Incomplete evidence fails too:**

- **Search:** everything that could not be searched is named and fails the check. That includes output that was replaced or shortened, goes to something other than a file, or passes through a buffer. The services therefore need `PYTHONUNBUFFERED=1`.
- **End of a request:** a case is searched only after the services used no processor time for 3 s, and fails if that does not happen within 60 s. For an abandoned request, they must have worked on it, and must complete another request afterwards. This is observed from outside, and no proof.

**The search can find something:** used against the old Whisper, it found the transcript in the log and the recording in the file that was left behind, and named the requests that caused it. EXP-011 has both outputs.

**What it cannot show:**

- A failure **inside** the TTS model cannot be provoked from outside. The tests of that server cover it.
- **A killed Whisper left the recording behind** in its temporary file. **Kenneth decided on 2026-12-28 to correct the server** instead of accepting this: a WAV file with 16 kHz, mono and 16 bits, which is what Nexus sends, is decoded in memory.
  - Tried with the real model and synthetic speech: after `SIGKILL` during a request, the previous version left the recording in the temporary folder, and the corrected one left nothing. For three recordings, the samples were identical to those from FFmpeg.
  - **Before the server decodes anything, the multipart parser of Starlette holds the upload.** Up to 1 MiB, it stays in memory. The longest recording of Nexus, 30 s, has 960,044 bytes, so **nothing of it is written to a disk.** A larger upload goes to a temporary file without a name: after `SIGKILL`, no file was left, but its audio had been on the disk.
  - A request may have 25 MiB; more is refused with 413 while it arrives. Only one recording is decoded at a time.
  - Other formats still use a named temporary file, and so do not have this protection. Nexus never sends them. How long such audio is after decoding is not limited.
  - WebM recordings, as browsers make them, got identical answers from the previous and the corrected version, with and without a given language. The only such client that was found is TalkWithMe; Language Study Hub has no code for speech recognition.
  - The correction is in the working tree of `whisper-fastapi`, uncommitted, and **awaits its own review.** `mlx_whisper_fastapi.py` has the SHA-256 `3d2ec741cb17363d…`. The server that runs is still the old one.
- Memory, swap and backups are not examined.

**The gate applies again** after a server is changed or started differently. 04.3 may not send speech of a person before every item is confirmed.

## 10. Tests and acceptance

Simulated services on real loopback sockets, like the existing one for Ollama. They record what they receive, and can hold, cut, divide and distort their answers. No test needs a model.

### Automated

- [x] STT: the exact request; every rule for an answer; an answer of 64 KiB and one byte more.
- [x] TTS: the exact request; every row of the [checks](milestone-04-voice.md#checks-of-synthesized-audio); samples divided at every possible position; left-over bytes; NaN and both infinities; values outside the range; a cut connection; more than 60 s; empty, too short and silent audio.
- [x] Every row of the [translation of errors](#translation-of-errors).
- [x] Streaming: a consumer that holds a piece beyond the deadline gets `timeout` with its next step, and nothing more; closing it instead gives the place back; code of the consumer is never interrupted. While a client does not accept events, the place of a collected reply is free.
- [x] Every row of the [bounds](#bounds), at the limit and beyond. What breaks them takes no place and opens no connection.
- [x] Admission: a second call gets `busy` and opens no connection. The place is free again after success, every error, a cancellation at each step of the [table](#cancellation), and a cancellation of the cleanup.
- [x] Time limits: before the headers, between pieces, and with a service that sends slowly but steadily. A caller's shorter limit works.
- [x] No text, transcript, recording or reference voice in errors, their causes and contexts, `repr`, or logs, for all of the above, among them a 422 that returns its input, an internal error and a cancellation, also with the log level `DEBUG` for Nexus, HTTPX and HTTPCore.
- [x] The same with malformed answers of every kind, which the HTTP libraries would log, and after a cancellation at each stage: unread, waiting, after the headers, within the body, and during the cleanup.
- [x] Every row of the [activation](#6-configuration-and-activation). Without the sections, no client is created, and the device behaves as before.
- [x] A browser that stops reading an experiment does not keep a service `busy`, tested over a real connection.
- [x] The experiments: success, each code, closing early, both services absent. The page in three browsers.
- [x] The boundaries of section 3. `harness/` is unchanged by 04.2, and the tests of the Ollama adapter are not edited.

### With the real services, synthetic speech only

- [ ] Both experiments pass from the page and from the terminal, for all three languages. **From the page: yes** ([EXP-011](../learning/experiments/EXP-011-Speech-Services.md#from-the-page)). From the terminal: not recorded, deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation).
- [ ] Kenneth listens to a file for each language and accepts the voice. **English: accepted** ([EXP-013](../learning/experiments/EXP-013-Steady-Voice.md)). Italian and Spanish: [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation).
- [ ] Each service stopped: the experiment ends with `unavailable`, and the other one still passes. **Not recorded,** deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation).
- [x] The benchmarks are recorded in EXP-011, and the limit of characters is confirmed or lowered.
- [x] **The privacy gate is confirmed item by item,** and recorded.

### Order of implementation

| Commit | Contains |
|---|---|
| 1 | `inference/exchange.py`: moved code only, with the tests of the Ollama adapter unedited |
| 2 | `core/audio.py`, moved code; contracts, `collect_speech`, both adapters, their simulated services |
| 3 | Configuration, activation, ownership by the runtime |
| 4 | Experiments, route, scripts, page, and the README of the Lab |
| 5 | EXP-011 with benchmarks and the result of the gate; the documents |

**Review after commit 3 (04.2a) and after commit 5 (04.2b),** as with 04.1.

## 11. Differences and decisions

### From the approved specification

| Section 9 of Milestone 04 | Here | Reason |
|---|---|---|
| STT gets WAV | The contract gets PCM16, and the adapter makes the WAV | WAV is a need of this service. What is sent is the same |
| `[voice]` is off by default | `enabled` is added in 04.3; until then, the sections alone decide | It would switch on nothing |
| "The script can print a transcript and write a reply" | The same, for the fixed samples only | No way for household speech before the gate |

### Decided by the review

| # | Question | Decision, as recommended |
|---|---|---|
| 1 | Move the shared code out of the accepted Ollama adapter, or write it a second time? | **Move it,** in a separate commit with unchanged tests |
| 2 | Transcribe the microphone in the Lab already in 04.2? | **No.** 04.3 adds it after the gate |
| 3 | Play a synthesized reply on the Donkey in 04.2? | **No,** the file is enough to judge the voice, and 04.3 needs it anyway. It would combine two existing parts, so it is cheap if wanted |
| 4 | Two reviews, 04.2a and 04.2b? | **Yes** |

### Clarifications of the review

| Asked for | Resolved in |
|---|---|
| Time limits must not span the yields of a generator; ownership of deadlines and closing; suspended consumers; slow browsers | [Streaming and ownership](#streaming-and-ownership) |
| Privacy for 422, internal errors, cancellation, reference voice, transcripts and temporary recordings; no PCM in `repr`; an explicit decision about a killed Whisper | [Contracts](#3-contracts), [what the script checks](#what-the-script-checks) |
| Bounds for recordings, texts, reference voice, transcripts and time limits, before admission | [Bounds](#bounds) |
| The shared exchange as a refactoring of its own | [Shared exchange](#shared-exchange) |

Synthetic experiments, the complete privacy gate and EXP-011 stay as they were. Device event history and the observability of the voice pipeline stay in 04.3.

## 12. Known limitations

- Nexus cannot tell a slow service from one that serves somebody else, nor a complete reply from one that ended regularly but too early.
- The STT service does not say which model it runs. Only the person who started it knows.
- One GPU serves all three models. 04.2 measures the effect, and does not solve it.
- Reference voice and samples have to be copied to every installation.

## 13. Learning

| Candidate for a Teachable Moment | Shown by |
|---|---|
| **An abstraction ends where the wire begins.** Two services disagree in containers, number formats and errors, and the contract knows none of it | Section 3 and 4 |
| **A limit is a promise about the worst case.** Three limits that look sensible alone contradict each other together | Section 5 |
| **A search that finds nothing is evidence only if it could have found something** | Section 9 |

The [study progress document](../learning/agent-harness-engineering.md) changes when the checkpoint is accepted.
