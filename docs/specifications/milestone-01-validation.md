# Milestone 01: hardware validation record

Date: 2026-12-26. Nexus 0.1.0 on macOS, against `donkey-01`: Echo Dot Gen 2, Echo Dot Assist `2026.12.19.174208`, Wyoming over TCP port 16700, with the settings in `config/nexus.example.toml`.

Automated tests use a simulated satellite and are not evidence for anything below.

## Results

| Check | Result | Performed by |
|---|---|---|
| Connection by hostname, capabilities, heartbeat | Passed | Claude Code |
| A second client gets a TCP connection but no reply while Nexus is connected | Confirmed | Claude Code |
| Link cut and restored with a local TCP forwarder | Passed | Claude Code |
| Clean shutdown | Passed | Claude Code |
| Wake word and audio capture, two consecutive runs | Passed | Kenneth Pouncey |
| Physical power cycle: loss detected, reconnected without restarting Nexus | Passed | Kenneth Pouncey |
| Audio capture after the power cycle | Passed | Kenneth Pouncey |

## Open observation: 121 seconds reconnecting

During the power cycle, the device was in the reconnecting state for 121 seconds. **The cause has not been verified.**

Possible contributors, none measured:

- How long the device was without power.
- Device boot, Wi-Fi association and Wyoming service startup.
- Hostname resolution after the restart.
- Nexus's backoff. With the configured 30-second maximum delay and 5-second connection timeout, it can add up to about 35 seconds after the device becomes reachable.

Nexus logs only the first error of a reconnecting period, so its log cannot separate these. To find the cause, log every failed attempt and, during another power cycle, record when power returns and when port 16700 first accepts connections.

Later evidence from another power cycle is in the [Milestone 02 record](milestone-02-validation.md#3-the-121-second-reconnection-of-milestone-01). It does not establish the cause of this one.

## Known limitations

- The device reports its wake word as `alexa` although "Hey Jarvis" is in use. The upstream firmware source hardcodes the name.
- According to the same source, a button press and a wake word send the same event, so Nexus cannot tell them apart.
- Captured audio is measured and discarded. Its content and quality were not assessed.
- Only one physical device has been tested. Concurrent sessions are covered by simulation only.
