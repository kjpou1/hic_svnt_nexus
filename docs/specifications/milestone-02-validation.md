# Milestone 02: hardware validation record

Date: 2026-12-26, 14:52 to 15:09 CET. Commit `9c419eb`, on macOS, against `donkey-01`: Echo Dot Gen 2, Echo Dot Assist `2026.12.19.174208`, Wyoming over TCP port 16700, with the local `config/nexus.toml` (10 s heartbeat, 5 s reply timeout, 5 s capture limit, 30 s maximum reconnect delay).

**All steps passed,** and Kenneth Pouncey accepted the milestone on the same day, after independent review. Two findings need follow-up outside this milestone: [Stop through a port forwarder](#1-stop-did-not-reach-nexus-through-a-port-forwarder) and [slow recovery after a power cycle](#2-recovery-after-the-power-cycle).

Everything in this record was observed on the physical device, except where [Simulated results](#simulated-results) says otherwise. All times are local, from the clock of the Mac.

## Method

- A temporary script polled `GET /api/devices` four times per second and recorded every change. These requests read runtime state and do not reach the device.
- Temporary scripts used the chat in headless Chromium, connected directly to Nexus. Kenneth also used it in a browser through VS Code's port forwarding.
- During the power cycle, another script pinged the device and resolved its hostname about once per second. It never opened port 16700, because the device serves one client.
- Kenneth spoke the wake word and handled the power. All activations below are the times at which Nexus received the request, not the times of speech.

### Session A

`nexus serve` with the normal configuration and unmodified code.

### Session B: how the `slow` skill was injected

The only real skill finishes in microseconds, so cancellation needs a longer run. A launcher outside the repository built the normal application and replaced one attribute of its runtime before serving it:

```python
class Slow:
    name = "slow"
    description = "Waits until cancelled."

    async def execute(self, arguments, context):
        await asyncio.Event().wait()


class Router:
    inner = PhraseRouter(PHRASES)

    async def route(self, context):
        return SkillCall("slow") if context.text == "slow" else await self.inner.route(context)


app = create_app(load_settings(Path("config/nexus.toml")))
runtime = app.state.runtime
runtime.agent = AgentEngine(
    Router(),
    SkillRegistry([Slow(), DateTimeSkill(runtime.settings.assistant.timezone)]),
    runtime.conversations,
    step_timeout=120,
)
```

Differences from Session A: this skill and its route, and a step limit of 120 s instead of 30 s. Uvicorn ran with the same options as `nexus serve`. No production file was changed.

## Results

| # | Check | Observed | Result |
|---|---|---|---|
| A1 | Connect | Connected 114 ms after starting, at 14:52:35.334 | Passed |
| A2 | Idle for 2 minutes | Connected throughout; replies 10.0 to 10.1 s apart | Passed |
| A3 | Wake word | Complete captures at 14:56:05 and 14:56:24; see [anomalies](#anomalies) | Passed |
| A4 | 30 chat questions in 1 minute | 30 answered in 10 to 55 ms, median 38 ms; device online for each | Passed |
| A5 | Wake word during chat | Two complete captures during A4, at 14:54:41 and 14:55:10 | Passed |
| A6 | Interrupt while connected | Sent 14:56:50.598, process gone after 0.18 s, exit code 0, no errors | Passed |
| A7 | Start again | Connected after 264 ms, at 14:56:54.959, without touching the device | Passed |
| A8 | Wake word | One complete capture at 14:58:13 | Passed |
| B1 | Capture during a held run, then Stop | Stop at 15:03:35.838, run logged as cancelled 38 ms later | Passed |
| B2 | Stop during a capture | Stop at 15:03:54.488, run cancelled 29 ms later; the capture still completed | Passed |
| B3 | Power loss and return during a held run | Loss detected, 56 of 56 questions answered while offline, reconnected without restarting Nexus | Passed |
| B4 | Wake word after the reconnection | One complete capture at 15:07:27 | Passed |
| B5 | Interrupt during a held run | Sent 15:08:22.158, run cancelled at 15:08:27.323, process gone after 5.35 s, exit code 0. The page showed "Result unknown". | Passed |

Apart from the power cycle, the longest time between two messages from the device was 10.1 s.

### Audio captures

All ten were 16 kHz, 16-bit, mono, and ended because the limit was reached.

| Request received | Capture ended | Seconds | Bytes | During |
|---|---|---|---|---|
| 14:54:41.348 | 14:54:45.521 | 5.002 | 160,064 | Chat questions (A5) |
| 14:55:10.942 | 14:55:15.137 | 5.002 | 160,064 | Chat questions (A5) |
| 14:56:05.992 | 14:56:10.091 | 5.002 | 160,064 | A3 |
| 14:56:24.720 | 14:56:28.900 | 5.008 | 160,256 | A3 |
| 14:58:13.142 | 14:58:17.318 | 5.014 | 160,448 | A8 |
| 14:59:33.000 | 14:59:37.284 | 5.014 | 160,448 | Held run |
| 15:00:13.503 | 15:00:17.682 | 5.002 | 160,064 | Held run |
| 15:03:26.576 | 15:03:30.791 | 5.006 | 160,192 | Held run (B1) |
| 15:03:52.465 | 15:03:56.642 | 5.002 | 160,064 | Held run, then Stop (B2) |
| 15:07:27.392 | 15:07:31.563 | 5.010 | 160,320 | Held run, after the reconnection (B4) |

### Power cycle timeline

The exact times of unplugging and plugging in were not recorded.

| Time | Event |
|---|---|
| 15:05:06.312 | Last message from the device |
| 15:05:12.784 | First failed network ping |
| 15:05:21.316 | Nexus reports the loss: no reply to its heartbeat within 5 s |
| 15:05:27.320 | Attempt 1 failed: timed out |
| 15:05:34.320 | Attempt 2 failed: timed out |
| 15:05:43.324 | Attempt 3 failed: timed out |
| 15:05:56.328 | Attempt 4 failed: timed out |
| 15:06:17.334 | Attempt 5 failed: timed out |
| 15:06:47.343 | Attempt 6 failed: host is down. Nexus waits 30 s, its maximum. |
| 15:06:55.402 | First successful network ping |
| 15:07:17.371 | Attempt 7: connected, 116.1 s after the loss was reported |

The hostname resolved to the same address throughout.

### Audio persistence

No audio was stored:

- The only regular data file the process had open was its log.
- No file appeared in the repository or `data/`, and no audio file in the evidence or temporary folders.
- The source contains no code that writes files.

Logs contain only the metadata shown above, and no message text.

## Findings

### 1. Stop did not reach Nexus through a port forwarder

Kenneth used the chat through VS Code's port forwarding and pressed Stop. The page showed "Stopped", but Nexus logged no cancellation. The run continued to its 120 s limit (14:59:30.9 to 15:01:30.9), and the next message was refused as busy.

Through a direct connection, all three repetitions were logged as cancelled within about 12 ms of the page showing "Stopped". The forwarder probably kept its own connection to Nexus open; its behavior was not examined further.

Cancellation relies on the disconnect reaching Nexus, so any intermediary can defeat it. Cloudflare Tunnel has not been tested. An explicit cancel request would not depend on this and is recorded as a [future requirement](milestone-02-agent-harness.md#future-requirements).

### 2. Recovery after the power cycle

Kenneth reported that the device signals that it is ready, but recognizes the wake word only 5 to 10 seconds later. The time of that signal was not recorded.

This fits the timeline: the network was back at 15:06:55, but Nexus was waiting out its 30 s delay and connected 22 s later. According to the firmware source, the device sends wake events only after a server has connected. This explanation is **likely but not confirmed**; the firmware may need some of that time itself. Repeating the power cycle with a smaller `max_delay` would show the difference. This is tracked in [issue #3](https://github.com/kjpou1/hic_svnt_nexus/issues/3) and has not been done.

### 3. The 121-second reconnection of Milestone 01

New evidence, from one power cycle with a similar interval of 116 s:

- For about the first 94 s after the loss was reported, the device did not answer pings, so Nexus could not have connected. How much of this was missing power and how much was startup is unknown.
- Up to 22 s was Nexus's own delay. It may be less, because when port 16700 became available is unknown.
- Hostname resolution did not contribute this time.

This shows what such an interval can consist of. **It does not establish the cause of the one in Milestone 01,** for which no comparable log exists.

## Anomalies

- **A3:** one activation was requested, but Nexus received two. Kenneth does not remember whether they said the wake word once or twice, so a false activation cannot be excluded.
- **B5:** Uvicorn logs "Exception in ASGI application" with a traceback when shutdown cancels a run. This is the cancelled request, not a defect in Nexus.

## Simulated results

These use a simulated device or simulated faults and are not evidence about the hardware: the 132 standard tests, the 126 browser tests, and a rehearsal of this procedure.

## Not covered

Raspberry Pi deployment, more than one physical device, audio content and quality, phones, and the Safari application.
