# Handoff: Milestone 01, device connectivity and core runtime

Written 2026-12-26 for whoever starts the next milestone, person or coding agent. Read `AGENTS.md` first; this document covers only what the code does not make obvious.

> **Historical record.** This describes the repository at the end of Milestone 01. Milestone 02 went on to build the agent harness and browser chat instead of the voice pipeline suggested below. For the current state, see the [Milestone 02 handoff](milestone02.md). The device behavior and voice pipeline notes remain relevant.

## Where things stand

Milestone 01 is complete and merged to `main` as `140ca63` (PR #2). `uv run nexus serve` connects to `donkey-01`, keeps the connection alive, recovers from outages, and shows live status at <http://127.0.0.1:8000>.

Nexus receives wake-triggered audio but **only measures and discards it**. There is no VAD, STT, TTS, playback, WebSocket interface, conversation memory or agent harness. Modules outside `backend/`, `core/` and `devices/` are still empty placeholders, as are `core/sessions.py` and `backend/websocket/`.

Automated checks passed at the time of the commit (49 tests). Hardware results are in the [validation record](../specifications/milestone-01-validation.md).

## How it fits together

```text
backend/app.py            builds the FastAPI app and one NexusRuntime
  core/runtime.py         owns the event bus, supervisor and device manager
    core/supervisor.py    one restartable task per device, plus the event log
    devices/manager.py    creates one session per configured device
      wyoming/session.py  connection lifecycle, reader, heartbeat, capture
      wyoming/adapter.py  Wyoming messages to generic types
      wyoming/client.py   TCP transport and serialized writes
```

Keep these properties:

- One process and one Uvicorn worker, because each device accepts a single client.
- One reader task per connection. API requests read in-memory state and never touch the network.
- `CONNECTED` means the device answered `describe`. An open socket proves nothing.
- Connectivity and audio are reported separately, and an offline device does not make the backend unhealthy.

## Device behavior

"Observed" was seen on `donkey-01`. "Source" was read in [echo-dot-assist](https://github.com/Gamer92000/echo-dot-assist) at `98bcdb3`, which is newer than the installed firmware (`2026.12.19.174208`), so confirm it on the device before relying on it. The protocol is in `src/hassmic/proto_wyoming.c`; the request timeout and playback queue are in `main.c`, and the size limits in `wyoming.h`.

| Behavior | Basis |
|---|---|
| A second client gets a TCP connection but no replies | Observed |
| `pong` does not echo the ping's text | Observed |
| `alexa` is reported as the wake word while "Hey Jarvis" is in use | Observed; hardcoded in source |
| Wake events are sent only after the server sends `run-satellite` | Source |
| A request is `run-pipeline` followed by `audio-chunk`s, without `audio-start` or `audio-stop` | Source |
| A button press sends the same `run-pipeline` as the wake word | Source |
| `transcript` stops the microphone; `voice-stopped` only changes the device state to "thinking" | Source |
| `error` with code `stt-no-text-recognized` ends a request quietly; other codes show the error ring | Source |
| A request times out after about 30 s in either the listening or the thinking state | Source |
| Playback is `audio-start`, `audio-chunk`s, `audio-stop`; the device sends `played` when finished | Source |
| The playback queue has no size limit, so the sender must pace long audio | Source |
| One incoming event may carry at most 8 KiB of JSON and 1 MiB of audio | Source |

Playback at 24 kHz, mono, 16-bit was verified in the earlier experimental project, not in Nexus.

## What the next milestone will run into

These apply if the next step is the voice pipeline.

1. **Audio has no consumer.** `WyomingSession._handle_audio` counts bytes and drops them. Audio needs its own bounded path; do not use `EventBus`, which discards the oldest events when a subscriber is slow.
2. **The capture limit ends every request.** After `capture_limit` (5 s), the session sends `stt-no-text-recognized`. A pipeline must take over deciding when a request ends, while keeping an upper bound.
3. **The reader must not wait for processing.** It also receives pongs, so a slow handler causes a heartbeat timeout and drops the connection. Hand audio to a separate task.
4. **There is no public way to send to a device.** Playback needs a method on the session that uses the existing serialized `WyomingClient.send`.
5. **Requests need an identity.** Replies must be matched to the request they answer, and pending work cancelled on a new request or a disconnect. Today a new request simply ends the old capture as "superseded".
6. **Inference must stay off the event loop.** `AGENTS.md` prefers external inference services.

## Open items

- **121-second reconnect, cause unverified.** Only the first error of a reconnecting period is logged. Suggested first change: log every failed attempt, then repeat a timed power cycle.
- **No authentication.** `--lan` exposes the API to the network. Settle this before adding endpoints that control devices or carry audio.
- **Python 3.13.** Wyoming 1.10.2 imports the deprecated `audioop` and falls back to its own implementation where it is missing. Not a concern on 3.12.
- **Issue #1** still tracks the architecture documentation. `docs/architecture.md` and the other top-level documents in `docs/` are empty.

## Suggested next milestone

A proposal, not an approved scope: reproduce the validated spoken round trip inside Nexus for one device, without an LLM.

1. Log every reconnect attempt.
2. Deliver request audio to `voice/` through a bounded queue.
3. Detect the end of speech with server-side VAD.
4. Transcribe through an external STT service.
5. Answer with a deterministic skill, such as the time.
6. Synthesize through an external TTS service and play the reply.

Decisions needed from Kenneth first:

- Is this the right scope, or should it stop at transcription?
- Which VAD? It probably requires a new dependency, which needs approval.
- Where do the MLX Whisper and Qwen3-TTS services run, and what are their interfaces?
- Can code from the experimental project be reused, and where is it?

## Getting started

```bash
cp config/nexus.example.toml config/nexus.toml   # skip if it exists; ignored by Git
uv run nexus serve                               # from the repository root

uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

- Stop any other Wyoming client of the device first, including another Nexus instance.
- Use `uv run`, not `uv pip`: on the development Mac, `uv pip` picked up an active Conda environment instead of `.venv`.
- `tests/fixtures/satellite.py` simulates the device, including faults. Extend it as new device behavior is confirmed.
