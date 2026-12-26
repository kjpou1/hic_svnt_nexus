# Milestone 02: hardware validation record

Status: **prepared, not yet run.** Results are filled in only from actual observations.

Device: `donkey-01`, Echo Dot Gen 2, Wyoming over TCP port 16700, with the local `config/nexus.toml` (10 s heartbeat, 5 s reply timeout, 5 s capture limit).

The browser and API tests use a simulated device and are not evidence for anything below.

## Method

- Nexus runs on the development Mac. No other Wyoming client may be connected to the device.
- A temporary script polls `GET /api/devices` four times per second and records every change with a timestamp. These requests read runtime state and do not reach the device.
- Another drives the chat in Chromium.
- The Nexus log is kept for every session. Audio is measured and discarded, as before.
- Session B needs a run that lasts. The only real skill finishes in microseconds, so a temporary launcher outside the repository adds a test skill, `slow`, to the otherwise unchanged application.

## Session A: `uv run nexus serve`

| # | Step | By | Expected | Observed |
|---|---|---|---|---|
| A1 | Start Nexus | Claude Code | Connected; model and version reported | |
| A2 | Leave idle for 2 minutes | Claude Code | Connected throughout; communication at least every 15 s | |
| A3 | Say the wake word and speak for 5 s | Kenneth | One request; one capture of about 5 s, 16 kHz, 16-bit, mono | |
| A4 | Ask 30 questions in the chat over 1 minute | Claude Code | All answered; connection and heartbeat as in A2 | |
| A5 | Use the wake word twice during another 30 questions | Kenneth | Two more captures as in A3; all questions answered | |
| A6 | Stop with Ctrl+C while connected | Claude Code | Exit code 0 within 5 s; no errors | |
| A7 | Start again | Claude Code | Connected without touching the device | |
| A8 | Use the wake word | Kenneth | One capture as in A3 | |

## Session B: with the `slow` test skill

| # | Step | By | Expected | Observed |
|---|---|---|---|---|
| B1 | Hold a run for 20 s; use the wake word meanwhile; then press Stop | Both | Capture completes during the run; run logged as cancelled; device stays connected | |
| B2 | Press Stop while audio is being received | Both | Run cancelled; capture still completes | |
| B3 | Unplug the device during a held run, wait 30 s, plug it in | Both | Loss detected within 15 s; the run is unaffected; chat still answers; device reconnects by itself | |
| B4 | Use the wake word after the reconnection | Kenneth | One capture as in A3 | |
| B5 | Stop with Ctrl+C during a held run | Claude Code | Run cancelled after about 5 s; exit code 0 | |

For B3, record when power was removed and returned. The observation script also records each failed connection attempt, which was missing from the 121-second reconnection in the [Milestone 01 record](milestone-01-validation.md).

## Anomalies

None recorded yet.

## Not covered

Raspberry Pi deployment, more than one physical device, audio content and quality, phones, and the Safari application.
