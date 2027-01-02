# Experiment Lab

A permanent place to try single parts of Nexus, and to see what really happens. It is for engineering and learning. It answers no requests, and works without the inference harness.

| State | What |
|---|---|
| **Implemented and accepted** (checkpoint 04.1) | Five experiments with a device, their page in the frontend with its HTTP route, and their script for the terminal |
| **Implemented, awaiting review** (checkpoint 04.2b) | Two experiments with speech services, `recognition` and `synthesis`, by the same ways; see the [design](../../../docs/specifications/milestone-04-speech-services.md#7-experiments-in-the-lab). **With synthetic speech only** |
| **Implemented, awaiting review** (checkpoint 04.3, step 1) | `listening` and `live-recognition`, with a device; see the [design](../../../docs/specifications/milestone-04-conversation.md#6-lab-experiments). **`live-recognition` may not be used before the privacy gate is confirmed** |
| **Implemented and accepted** (checkpoint 08.5, a and b) | `tool-call`: one call of a tool of an MCP server, on the page only; see the [design](../../../docs/specifications/milestone-08-agentic-execution.md#c7-the-experiment-in-the-lab). **Its measurements with a server on the internet, EXP-022, are open** |
| **Implemented and accepted** (checkpoint 08.5a) | Keeping a call as a fixture. **Nothing replays it yet** |
| **Planned** (04.3) | `speaking`: a synthesized sentence on the device |
| **Deferred** | Comparison of speech detectors ([D10](../../../docs/roadmap/deferred-work.md#d10-second-speech-detector-and-comparison)); **access from other computers**, which is [mandatory before use on a deployed Raspberry Pi](../../../docs/specifications/experiment-lab.md#remote-access-from-workstations) |

The [specification](../../../docs/specifications/experiment-lab.md) is authoritative. This file explains how to use and extend what exists.

## Architecture

```text
 Browser: Lab page ──> backend/routes/lab.py ──┐
                                               ├──> lab/device.py ──> DeviceManager.borrow()
 Terminal: scripts/device_lab.py ──────────────┘    experiments             │
                                                                            v
                                                     WyomingSession ──> Donkey
                                                     (also used by production)

 Browser: Lab page ──> backend/routes/lab.py ──┐
                                               ├──> lab/speech.py ──> SpeechToText ──> Whisper
 Terminal: scripts/speech_lab.py ──────────────┘    experiments  └──> TextToSpeech ──> Qwen3-TTS
```

```text
 Browser: Lab page ──> backend/routes/lab.py ──> lab/tools.py ──> Tool.execute()
                            │                                        ^
                            └──> McpServers.tool(what was read) ─────┘   (also used by production)
```

- **One implementation of each experiment.** Neither the script nor the route contains steps of its own. Both only choose an experiment and pass on its events, and the page only shows them.
- **The real code.** Experiments use the same session, playback, recovery and speech adapters that conversations will use, so they test that code and not a copy.

| File | Content |
|---|---|
| `device.py` | The experiments with a device, as async generators |
| `speech.py` | Those with a speech service, and the fixed lists of what is spoken |
| `fixtures.py` | Keeping the last call of a tool as a private file, after a person has read exactly this file |
| `tools.py` | The experiment with a tool. **It knows no MCP,** only [`harness/tools/contract.py`](../harness/tools/contract.py) |
| `report.py` | What all share: the beginning, the end, and how they give up |
| `events.py` | What they report |
| [`backend/routes/lab.py`](../backend/routes/lab.py) | Who may use the Lab, the settings, and the loan or the service for the lifetime of a request |
| [`frontend/js/lab/`](../../../frontend/js/lab/) | The page. All its texts about experiments are in `experiments.js` |

## Dependency boundaries

- The Lab **never imports `harness/`**.
- Production code **never imports the Lab**. Only the script and the route do.
- The Lab imports nothing from Nexus but contracts, which are `devices/base.py`, `voice/speech.py`, `voice/vad.py` and `core/audio.py`, and `voice/listening.py`, which conversations will use too. It knows neither Wyoming, nor HTTP, nor which speech services there are.

[`tests/unit/test_boundaries.py`](../../../tests/unit/test_boundaries.py) enforces all three.

## Lifecycle and ownership

### Of a device

The caller borrows the device, passes it to the experiment, and releases it. The experiment does neither.

```python
with devices.borrow(device_id, MAX_LOAN_SECONDS) as device:
    async with aclosing(playback(device, seconds=3)) as events:
        async for event in events:
            ...
```

| | Rule |
|---|---|
| **Lease** | One at a time. A device that is borrowed or serving a request is refused with `DeviceBusyError`; one that is offline or recovering, with `DeviceUnavailableError`. Nothing waits. Meanwhile, wake words reach only the experiment |
| **Cancellation** | The task that reads the events owns the experiment. Closing the generator ends it, and nothing continues |
| **Deadline** | Three minutes for the whole loan. The **session** holds the clock, because an experiment whose reader is slow or gone is suspended and cannot act |
| **Release** | Synchronous, on every path. If the connection is lost or contradicts the protocol, the loan ends by itself. Its voice requests end with it, and nothing that still waits to be sent is written |
| **Recovery** | Belongs to the session and does not need the experiment. **Released does not mean available:** the device is refused until the connection was renewed and [nothing old can arrive](../../../docs/specifications/milestone-04-voice.md#the-recovery-boundary) |
| **Forced end of the process** | No cleanup runs. Loans are never stored, so nothing is left in Nexus. A sound may go on playing on the device; the next loan waits for its end |

[Teachable Moment 08](../../../docs/learning/Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md) explains how this design came about. The decisions are in [ADR 0007](../../../docs/adr/0007-lending-devices-to-experiments.md), which follows the streaming pattern of [ADR 0001](../../../docs/adr/0001-http-streaming-for-conversations.md).

### Of a speech service

Nothing is borrowed. The caller passes the adapter, and the experiment uses it once, like a conversation will.

| | Rule |
|---|---|
| **Place** | Each adapter has one, shared by everybody in this process. The first step takes it, so `busy` is a **result** of the experiment. The script has adapters of its own, and may have to wait in the service instead |
| **Deadline** | That of the adapter: 10 s for recognition, 20 s for synthesis, unless configured otherwise |
| **Release** | **The exchange is over before anything about it is reported.** A slow or stalled browser therefore keeps no service taken |
| **Cancellation** | Closing the generator closes the connection. **The service may go on computing,** and the next request then waits for it |

## Using the Lab

### Devices

**While Nexus runs:** open the *Lab* page, choose an experiment and press *Start*.

- The page says what to expect from the device, and asks for wake words at the right moment. During a recovery, **a red light after a wake word is expected:** the device heard it, and is not allowed to start anything.
- *Stop*, closing and reloading the page end the experiment, **but not a sound that the device already has.** It may go on until the device has recovered. Other pages of Nexus can be used meanwhile, and the chat answers.
- Every page, also in other browser tabs, shows the device as "In use by the Lab", and then as "Recovering" until it is available again.
- *Save result* writes the events to a file on your computer. Nexus stores nothing, and the page forgets results when it is reloaded.
- It works only in a browser on the computer that runs Nexus.

The page uses `POST /api/lab/devices/{device_id}/{experiment}`, whose answer is one JSON object per line. The [specification](../../../docs/specifications/experiment-lab.md#6-http-interface) lists its refusals. Speech has `POST /api/lab/speech/{experiment}`, and `GET /api/lab/speech` for what can be chosen and which services are configured.

### Listening

Needs a speech detector: `uv sync --extra vad-webrtc`, together with all other extras that you use, and in `config/nexus.toml`:

    [voice.vad]
    detector = "webrtc"

- **`listening`** sends nothing to a service. It shows that somebody speaks, and not what is said. To find out whether a request begins with the wake word, compare the wake word alone with a request after a pause.
- **`live-recognition`** sends what a person says to the STT service. Nexus refuses it with `voice_not_enabled` unless `voice.enabled` is true, **which may be set only after the privacy gate was confirmed.** The transcript is shown on the open page only. *Save result* replaces it by the number of its words, keeps the language and the probabilities of languages, and the script does not offer the experiment, because its output is easily written to a file.

### Speech services

Add `[voice.stt]` and `[voice.tts]` to `config/nexus.toml`, as in [`nexus.example.toml`](../../../config/nexus.example.toml), start both services, and start Nexus from the root of the repository. Each works without the other. Create the samples for `recognition` once, on macOS:

    uv run python scripts/speech_samples.py

They are written to `assets/speech-samples/`, which Git ignores. Existing files are kept. For another computer, copy the folder.

Then use *Recognition* and *Synthesis* on the page, or the script, **which works also while Nexus runs:**

    uv run python scripts/speech_lab.py recognition en-short --repeat 10
    uv run python scripts/speech_lab.py synthesis it-short --output reply.wav

- `--help` of each experiment lists its samples or sentences. There is no way to enter a text or to use another recording.
- **`--output` is the way to hear the voice.** It never overwrites a file. The page plays nothing.
- With `seed` in the configuration, the same sentence always sounds the same.

### The script for devices

**While Nexus is stopped:** use the script. A device serves one client at a time. Run from the root of the repository, with the identifier of a device from `config/nexus.toml`:

    uv run python scripts/device_lab.py playback donkey-01 --seconds 3

- Options: `--repeat N` and `--config FILE` for all; `--seconds` (0.2 to 60) and `--sound tone` or `silence` for `playback`.
- The output is one JSON object per line. The log goes to the standard error stream. To keep a result, redirect the output to a file.
- The exit status is 0 only if every repetition passed.

## Available experiments

| Experiment | Objective | Measures | Wake word |
|---|---|---|---|
| `connection` | Is the device reachable and responsive? | Time to connect, identify and be ready; slowest of three heartbeats | No |
| `playback` | Does it process a sound completely? | Time to send; acknowledgement relative to the end; heartbeats of longer sounds | No |
| `capture` | Does the microphone deliver, and close when told? | Length, largest gap between arrivals at Nexus, loudness, peak, pieces after closing | Once |
| `interruption` | Does the wake word cut a reply and begin a new request? | Whether it was `cut`; time until the new request | Twice |
| `recovery` | Is the device usable after a connection lost during a sound? | Duration of the boundary, acknowledgements during it, result of the next sound | No |
| `listening` | Does Nexus notice when speech begins and ends? | Audio older than the request; begin, end and length of the speech in the audio; time until the end was decided; share taken for speech; why listening ended | Once |
| `live-recognition` | What does the STT service understand of a person? | The same, and the transcript, its language and time | Once |
| `recognition` | What does the STT service understand, and how fast? | Time, length of the recording, word errors; the transcript beside what was spoken; the detected language as a check; the five most probable languages and all configured ones, if the service gives probabilities | No device |
| `synthesis` | Does the TTS service produce a valid reply, and how fast? | Time to the first audio and to the end, length, characters for each second of computing, peak | No device |
| `tool-call` | What does a tool answer to one call, and how long does it take? | Time to connect, to compare the definition, for the call, and in total; size of the answer | No device |

**Results:** `passed`; `failed`, if a check did not pass; or `error` with a code, if the experiment could not be completed. Without `experiment_finished`, the result is unknown.

**Limitations:**

- **Acknowledged is not heard.** The device confirms that it processed the end of the audio. Only a person can say whether a sound was audible.
- A repeated or stale acknowledgement first looks like an interruption. Experiments therefore wait until the sound would have ended before they report a result.
- Pieces of audio without any content are not recorded. They would divide a pause in two, or look like an open microphone.
- Faults of the device cannot be provoked from here. The simulated device covers them in tests, and the scripts of [EXP-010](../../../docs/learning/experiments/EXP-010-Device-Audio.md) on the real one.
- **Word errors are a measurement and no verdict.** Case and punctuation do not count. A number written with digits would count as errors, so the samples contain none.
- **Words invented for silence or noise are a finding, not a failure.** Whisper does invent some.
- Synthetic voices are easy to understand. They say nothing about a person across a room.
- `synthesis` cannot judge how a voice sounds, nor whether the words are right. Listen to a file.
- **WebRTC VAD takes many noises for speech.** `speech_began` may be a noise, and with steady noise, listening ends only at its limit of 20 s, which fails its check.
- `older_than_request` is a lower limit, because pieces that arrive late hide a part of it.
- One run shows how something behaved once. It is not an evaluation.

## Adding an experiment

First extend the [specification](../../../docs/specifications/experiment-lab.md): objective, steps, measurements, limits and acceptance. An experiment needs a question that it answers.

1. **Write an async generator** in the module of its subject. It gets what it examines from the caller, already claimed. There is deliberately no base class, registry or plugin mechanism.
2. **Yield only the events of `events.py`.** `report()` in `report.py` adds the start and the single `experiment_finished`. Give up with `ExperimentError` and a fixed code.
3. **Limit every wait.** Clean up in `finally`, and leave no task behind. Do not catch cancellation.
4. **Use production components.** If an operation is missing, add it to their contract, and not a second implementation here.
5. **Take times when something happens,** and not when the event is delivered.
6. **Claim only what was observed.** A check states its observation.
7. **List it** in the script of its subject, in the route, in the table above, and with its texts in `frontend/js/lab/experiments.js`. Say what the device will do, above all if that looks like a fault.

**Tests**, with simulated devices ([`tests/integration/test_device_lab.py`](../../../tests/integration/test_device_lab.py)): it passes; each check can fail; each error has its code; closing it early leaves nothing behind; no content appears in events or logs.

The one with a tool is in [`test_lab_tools.py`](../../../tests/integration/test_lab_tools.py), and its page in [`test_tool_lab.py`](../../../tests/frontend/test_tool_lab.py).

Those with speech use scripted services, in [`test_speech_lab.py`](../../../tests/integration/test_speech_lab.py).

The route is tested over real connections in [`test_lab_api.py`](../../../tests/integration/test_lab_api.py), and the page in three browsers in [`tests/frontend/test_lab.py`](../../../tests/frontend/test_lab.py).

**Reproducible evidence:** record a result that supports a decision as `docs/learning/experiments/EXP-NNN-Title.md`, with the exact commands, the revision, the versions of Nexus and the device, the settings, the unedited output, and the limitations. State what a person observed separately from what was measured.

## Privacy and observability

- **Only measurements leave an experiment with a device:** times, sizes, counts and loudness. Audio of the microphone is measured in memory and discarded. It never appears in events, logs or files. Only `live-recognition` sends it to a service, and only its page gets the transcript.
- **`tool-call` sends what a person entered to the server of the tool,** as the button says. Arguments and answer are shown on the open page only. *Save result*, the log and `experiment_started` do not have them. **Only a [fixture](../../../docs/specifications/milestone-08-agentic-execution.md#extension-2-fixtures-from-the-experiment-lab) has them,** in `data/mcp-fixtures/`, and only after a person has read and confirmed it. **Activity has a record of each call,** with the origin *experiment*, the tool, times, outcome and reason, if `[observability.jsonl]` is on.
- **Separate from production records.** No request was answered, so experiments create no request records and appear neither in Activity nor in LangSmith. The log contains only their start and result.
- **No speech of a person can reach a speech service while `voice.enabled` is false,** which is the default. The experiments `recognition` and `synthesis` send only the fixed texts of `speech.py` and recordings made from them by synthetic voices. Their results may therefore contain transcripts. Nothing connects them to a microphone.
- The [privacy gate](../../../docs/specifications/milestone-04-voice.md#privacy) stays closed. `scripts/speech_privacy_check.py` collects evidence for it, and only Kenneth can confirm it.

## Learning objectives

The Lab supports our study of [Agent Harness Engineering](../../../docs/learning/agent-harness-engineering.md):

| Topic | What an experiment shows |
|---|---|
| Asynchronous streaming execution | The pattern of an agent's run, without an agent: a generator, one owner, cancellation by closing |
| Concurrency and isolation | A shared resource is lent for a limited time, and recovered by its owner |
| Environment and permissions | An experiment gets a few operations, and not the connection |
| Observability | Observing one part in isolation, with the times of occurrence |
| Evaluation | The difference between seeing how something behaves once and judging it repeatedly |
| Model inference | One service behind a contract, with its time, its errors and its invented words, without a conversation around it |
| Voice as a channel | Turn-taking between two state machines becomes visible |

---

Keep this file current: a change that adds or alters an experiment updates it in the same commit, and describes as available only what is implemented.
