# Donkey — Wyoming and the voice execution flow

**Date:** 2026-12-30  
**Scope:** Alexa Lobotomy (device software) and Hic Svnt Nexus (host software).

## 1. Purpose

This reference explains how a repurposed Echo Dot, called Donkey, communicates with Nexus after hearing its wake word, **Hey Jarvis**. It records which process owns each part of the voice pipeline and identifies the source files to inspect when troubleshooting or evaluating a replacement for WebRTC VAD.

It covers the device and the messages between both sides. What Nexus does with a request inside its own code is in the [execution flow](nexus-execution-flow.md); the rules and the reasons for them are in the [Milestone 04 voice specification](../specifications/milestone-04-voice.md).

Wyoming is a communication protocol. It is not a wake-word engine, speech recognizer, VAD, or agent harness. Our deployment does not require Home Assistant.

## 2. System boundary

```mermaid
flowchart TD
  subgraph Device[Donkey — Echo Dot]
    MIC[Microphone and audio front end]
    WAKE[Local wake-word detector]
    HASS[hassmic — C satellite]
    MIC --> WAKE
    WAKE --> HASS
    MIC --> HASS
  end
  subgraph Host[Nexus runtime]
    SESSION[WyomingSession and VoiceLink]
    LISTEN[VoicePipeline / listen]
    VAD[WebRTC VAD]
    END[Endpointing]
    STT[STT adapter]
    ENGINE[AgentEngine — router and skills or LLM]
    TTS[TTS adapter and audio collection]
    SESSION --> LISTEN --> VAD --> END --> STT --> ENGINE --> TTS
  end
  HASS -->|run-pipeline, audio-chunk| SESSION
  END -->|speech has ended: transcript, empty| HASS
  END -->|nothing was said: error| HASS
  TTS -->|complete PCM reply| SESSION
  SESSION -->|audio-start, audio-chunk, audio-stop| HASS
  HASS -->|played| SESSION
```

STT and TTS adapters invoke configured speech services, which are Whisper MLX and Qwen3-TTS MLX.

| | Status |
|---|---|
| Nexus and both speech services on one computer, now the MacBook | **Implemented.** Nexus refuses to start if the address of a speech service is not a loopback address |
| Nexus on the Raspberry Pi 5, with the speech services and Ollama on the MacBook | **Planned, and not possible today.** Services on another computer have to be supported first; see [D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer) |

The Donkey is a separate device in both cases, and Nexus reaches it over the local network.

## 3. Device-side implementation

The upstream project is [Gamer92000/echo-dot-assist](https://github.com/Gamer92000/echo-dot-assist). Our checked-out copy is in the separate **Alexa Lobotomy** project, under `upstream/echo-dot-assist/`; it is not part of the Nexus repository. The paths below are relative to that checkout. Its native executable, `hassmic`, supports Wyoming and ESPHome; we select Wyoming.

| Source file | Responsibility |
|---|---|
| `src/hassmic/main.c` | Microphone capture, wake-word handling, pipeline start, state transitions and playback |
| `src/hassmic/core.h` | Protocol interface shared by the device implementations |
| `src/hassmic/proto_wyoming.c` | Wyoming satellite events, microphone data, control messages and playback handling |
| `src/hassmic/wyoming.c` | TCP message framing and serialization (`wy_read`, `wy_write`) |
| `src/hassmic/wyoming.h` | Wyoming message and reader declarations |
| `src/hassmic/proto_esphome.c` | Alternative ESPHome implementation; not the protocol used by Nexus |

In `main.c`, `pipeline_start()` invokes the selected protocol's start operation, and `mic_out()` invokes `proto->audio(pcm, len)`. The Wyoming implementation provides `start()` and `audio()` in `proto_wyoming.c`.

For a locally detected wake word, `start()` sends `run-pipeline` with `start_stage` set to `asr`, requesting speech recognition onward rather than remote wake-word detection. `audio()` sends subsequent microphone data as `audio-chunk` events.

The inspected upstream implementation hardcodes the Wyoming wake-word metadata as `alexa` in this message. That is a protocol label in this revision, not evidence that the actual configured wake word is Alexa. Our physical wake word is Hey Jarvis. The deployed binary and its metadata should be checked separately if the distinction matters to diagnostics.

### Audio and protocol details

- Transport: a persistent TCP connection, with Nexus connecting to the satellite. The inspected upstream default Wyoming port is `16700`; the actual port is configurable.
- Incoming microphone audio: 16,000 Hz, mono, 16-bit PCM (`width=2`), with timestamps.
- `wy_write()` serializes a newline-terminated JSON header, optional JSON data, and optional binary payload. `wy_read()` reads the corresponding lengths and bytes.
- The satellite advertises `has_vad: false` in its Wyoming capability information. Nexus owns the VAD used for this application. This does not imply that the device lacks audio-front-end processing or other internal detection mechanisms.

## 4. Wake word to Nexus

Nexus maintains a connection with a network reader, heartbeat, voice worker and watchdog. It does not need to establish a new TCP connection for every wake word.

After connecting, Nexus sends `describe`, and the Donkey answers with `info`, which has its name, version and capabilities. If voice is enabled, Nexus then sends `run-satellite`, which allows the Donkey to make requests. The steps below follow after that.

| Step | Owner | Event or operation |
|---|---|---|
| 1 | Donkey | Detects Hey Jarvis locally and starts a voice interaction. |
| 2 | Donkey | Sends `run-pipeline` to Nexus. |
| 3 | Nexus — Wyoming session | Parses the request, calls `VoiceLink.begin()`, and opens capture accounting. |
| 4 | Nexus — voice pipeline | `VoicePipeline.accept()` accepts a `VoiceRequest` without blocking the network reader; a worker serves the turn. |
| 5 | Donkey → Nexus | Sends `audio-chunk` events over the existing connection. |
| 6 | Nexus — device adapter | Parses PCM and audio format, checks consistency, and queues audio for the voice turn. |
| 7 | Nexus — listener | Consumes the chunks, cuts them into detector-sized frames and evaluates VAD and endpointing. |
| 8a | Nexus → Donkey | If speech was detected and has ended: sends `transcript` with empty text, which closes the microphone. |
| 8b | Nexus → Donkey | If no speech was detected: sends `error` with the code `stt-no-text-recognized`, which ends the request quietly. The turn is over. |
| 9 | Nexus — STT | After 8a, sends the completed recording to the configured recognizer. |
| 10 | Nexus — harness | Accepts or rejects the transcript, then routes accepted text through AgentEngine. |

Relevant Nexus modules (paths relative to `src/hic_svnt_nexus/`):

| Module | Key functions / roles |
|---|---|
| `devices/wyoming/client.py` | `WyomingClient`: wraps the Python `wyoming` library's `AsyncTcpClient` |
| `devices/wyoming/session.py` | `WyomingSession._handle()`, `_begin_capture()`, `_handle_audio()` |
| `devices/wyoming/adapter.py` | `parse_pipeline_request()`, `parse_audio_chunk()`, `listening_ended()`, `nothing_said()`, `request_failed()` |
| `devices/wyoming/voice.py` | `VoiceLink.begin()`, `add_audio()`, playback and acknowledgements |
| `voice/pipeline.py` | `VoicePipeline.accept()`, `_serve()`, `_take_turn()`, `_converse()` |
| `voice/listening.py` | `listen()`: frame cutting, VAD, recording and endpointing |
| `voice/endpointing.py` | `Endpointing`: rules for speech onset and termination |

The device connection is a transport boundary. The voice pipeline consumes a generic voice request and does not need to know Wyoming framing details.

## 5. VAD versus endpointing

These are different responsibilities, intentionally separated in Nexus:

| Component | Question | Current implementation |
|---|---|---|
| Wake-word detector | Did someone address the assistant? | Local to Donkey |
| VAD | Does this frame contain speech? | `WebRtcDetector` in Nexus |
| Endpointing | Has speech started, or has it ended? | Nexus deterministic `Endpointing` rules |
| STT | What words were spoken, and in which language? | Whisper MLX adapter/service |

The listener consumes audio progressively. The core of the flow is:

```python
# Simplified illustration of voice/listening.py
async for piece in pieces:
    for frame in cutter.cut(piece):
        speech = detector.is_speech(frame)
        recorder.add(frame)
        reason = endpointing.add(speech)
```

The accepted WebRTC configuration evaluates 20 ms frames. The documented baseline uses an end-silence setting of 0.8 seconds and other lead-in rules; a silence setting is not the entirety of the endpointing policy.

Listening ends in one of two ways:

- **Speech was detected and has ended.** The device adapter sends a Wyoming `transcript` event with empty text, to close microphone capture and move the satellite out of listening. This is a control use of the event, not the actual STT result: the device does not need the words, and may log them.
- **No speech was detected.** The voice pipeline ends the turn without invoking Whisper, and no `transcript` is sent. The device adapter sends an `error` event with the code `stt-no-text-recognized` instead. The Donkey treats this code as "nothing was said" and ends quietly.

## 6. Response playback

The voice pipeline transcribes the completed recording, checks transcript acceptance, and opens an AgentEngine run for accepted text. The agent harness remains independent of hardware, STT and TTS. The consuming voice pipeline selects the [spoken representation](../specifications/milestone-05-spoken-datetime.md#one-response-two-representations) of the answer when available.

The documented baseline receives streamed audio from the Qwen3-TTS service but collects the entire response before beginning device playback. `VoiceLink.play()` then sends the PCM through Wyoming and waits for the `played` acknowledgement. This is not yet true end-to-end streamed playback.

All messages between both sides, in the order of a connection and a turn:

| Direction | Wyoming event | Meaning |
|---|---|---|
| Nexus → Donkey | `describe` | Ask who is there, after connecting |
| Donkey → Nexus | `info` | Name, version and capabilities |
| Nexus → Donkey | `run-satellite` | Allow the device to make requests |
| Donkey → Nexus | `run-pipeline` | Start voice interaction |
| Donkey → Nexus | `audio-chunk` | Microphone PCM |
| Nexus → Donkey | `transcript` (empty) | Speech has ended; close the microphone |
| Nexus → Donkey | `error`, code `stt-no-text-recognized` | Nothing was said; end quietly |
| Nexus → Donkey | `error`, any other code | The request failed; the device shows it |
| Nexus → Donkey | `audio-start` | Start response audio |
| Nexus → Donkey | `audio-chunk` | Response PCM |
| Nexus → Donkey | `audio-stop` | Finish sending response audio |
| Donkey → Nexus | `played` | Playback acknowledged |
| Either direction | `ping` / `pong` | Connection health |

## 7. Another speech detector

Replacing the VAD does **not** require replacing the wake-word detector, or modifying the satellite firmware, the Wyoming protocol, STT or AgentEngine. Nexus calls it through the `VoiceActivityDetector` protocol in `voice/vad.py`, and endpointing counts milliseconds and not frames.

**WebRTC VAD is the only detector that is implemented.** Silero was compared with it in [EXP-009](experiments/EXP-009-Voice-Design-Measurements.md#3-speech-detection), with synthetic clips: 4 false starts in 24 clips without speech, against 23 for WebRTC. It has not been used with the Donkey. The adapter and a comparison on the device are deferred as [D10](../roadmap/deferred-work.md#d10-second-speech-detector-and-comparison).

## 8. Source and verification notes

- **Device source:** the `upstream/echo-dot-assist/` checkout in the Alexa Lobotomy project, revision `c1e88a44`, inspected 2026-12-30. Its commit time matches the version that the Donkey reports, `2026.12.19.174208`; see the [evidence in Milestone 04](../specifications/milestone-04-voice.md#2-evidence). The installed binary itself was not compared with it.
- **Nexus:** the published `main` source and the [execution flow](nexus-execution-flow.md), inspected 2026-12-30. The names, the messages and the two ways in which listening ends were then checked against the code of the Milestone 05 branch, which also has the spoken representation of an answer.
- **External sources:** Echo Dot Assist and Wyoming, with their licenses, are in the [references](../references.md#voice-terminal).

This document describes the inspected source and architecture. It does not claim that a new physical-device test or code change was performed.
