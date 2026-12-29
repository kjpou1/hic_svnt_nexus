# EXP-010 — Playback, Acknowledgement and Recovery of the Donkey

- **Date:** 2026-12-28
- **Checkpoint:** Milestone 04, 04.1a; parts F and G belong to 04.1b
- **Status:** Complete within its [limitations](#10-limitations). **Confirmed in a controlled test:** a wake word during the recovery boundary is recognized, shown with a red light, and starts nothing. See [part C](#5-part-c-with-a-person)
- **Operator and analysis:** Claude, on Kenneth's MacBook. Kenneth ran parts C and G and listened; nobody listened to the others
- **Revision:** Parts A, B and E used no code of Nexus. Parts C and D used `515d474`. After the corrections of the independent review, part D, and capture and interruption of part C, were repeated with `6c3bc88`. Part F used the code of 04.1b that is committed together with it (`cc50127`). Part G ran after `1631f5f` was committed; see its [note](#9-part-g-the-page-with-a-person)
- **Evidence:** [`device_protocol.py`](EXP-010/device_protocol.py) with its [output](EXP-010/device_protocol-output.txt), [`shutdown_signals.py`](EXP-010/shutdown_signals.py) with its [output](EXP-010/shutdown_signals-output.txt), [`with_person.py`](EXP-010/with_person.py) with its [output](EXP-010/with_person-output.txt), [`suspended_deadline.py`](EXP-010/suspended_deadline.py) with its [output](EXP-010/suspended_deadline-output.txt), the [output of the Lab](EXP-010/device_lab-unattended.txt), and that of its repetitions [without](EXP-010/device_lab-after-review.txt) and [with a person](EXP-010/device_lab-after-review-with-person.txt); [`nexus_with_page.py`](EXP-010/nexus_with_page.py) with its [output](EXP-010/nexus_with_page-output.txt); the five results that Kenneth saved [from the page](EXP-010/page-with-person/)

> **Added on 2026-12-29:** what followed from this experiment is in [findings 1 and 2](../milestone-04-engineering-findings.md#1-an-old-acknowledgement-looks-like-a-new-one). The text below is unchanged.

## 1. Research questions

The [specification of Milestone 04](../../specifications/milestone-04-voice.md#7-playback-and-its-acknowledgement) relied on the source code of the firmware for how a Donkey acknowledges sounds. Is that how the device behaves?

1. When is `played` sent, and is it sent once for each `audio-stop`?
2. What arrives on a new connection, if the last one was lost during a sound?
3. Does the recovery boundary keep it apart from the next sound?
4. Do heartbeats continue while a minute of audio is sent at once?
5. What does the end of a server process say about its cleanup?
6. Who notices a deadline while an async generator is suspended?

The output of part C is unedited, except that the path of the working directory was removed from two command lines.

## 2. Setup

| Component | Version |
|---|---|
| Device | Echo Dot 2 with Echo Dot Assist `2026.12.19.174208`, over Wi-Fi |
| Nexus | 0.1.0, Python 3.12.1, `wyoming` 1.10.2 |
| Computer | MacBook, macOS |

Sounds were quiet tones or silence, in 24 kHz PCM16. The microphone was open only in part C. Its audio was measured and discarded.

### Repeating it

Stop Nexus first. From the root of the repository:

```bash
uv run --frozen python docs/learning/experiments/EXP-010/device_protocol.py HOST        # A
uv run --frozen python docs/learning/experiments/EXP-010/shutdown_signals.py            # B
uv run --frozen python docs/learning/experiments/EXP-010/with_person.py CONFIG_FILE     # C
uv run python scripts/device_lab.py recovery DEVICE --repeat 3                          # D
uv run --frozen python docs/learning/experiments/EXP-010/suspended_deadline.py          # E
uv run --group browser python docs/learning/experiments/EXP-010/nexus_with_page.py HOST  # F
```

## 3. Part A: the protocol of the device

| Question | Observed |
|---|---|
| `audio-stop` alone, before `run-satellite` | Acknowledged after 0.006 s |
| Four complete sounds of 0.2 to 3 s | Four acknowledgements, 0.157 to 0.308 s **after** the end of the audio |
| One sound with two `audio-stop` | Two acknowledgements, 8 ms apart |
| Connection lost after `audio-stop` | The sound continued. On the next connection, its acknowledgement and that of the boundary arrived together after 5.05 s. The next sound was acknowledged normally |
| Connection lost before `audio-stop` | One acknowledgement, after 5.18 s |
| **The same without the boundary** | **A stale `played` arrived 2.62 s after the start of a sound of 3 s,** and the right one at 5.84 s |
| 60 s of audio at once | Sent within 0.27 s. 20 heartbeats, median 8 ms, slowest 155 ms |

**The boundary is necessary.** Without it, the acknowledgement of the lost sound would have been taken for that of the next one.

## 4. Part B: signals

| Background task | Signal | End of the process | Status |
|---|---|---|---|
| Ends when cancelled | `SIGTERM` | After 0.2 s | -15 |
| Ends when cancelled | `SIGINT` | After 0.2 s | 0 |
| Ignores cancellation | `SIGTERM` | After 1.2 s | -15 |
| Ignores cancellation | `SIGINT` | Still alive after 6 s | None |

With `SIGTERM`, the status does not distinguish a clean end from a task that never cleaned up. Only the messages of the program do. (An earlier run, quoted in the specification, differed by 0.1 s.)

## 5. Part C: with a person

Kenneth was near the Donkey, said the wake words and answered the questions. The answers are in the [output](EXP-010/with_person-output.txt).

| Step | Measured | Kenneth's answer |
|---|---|---|
| Playback of 3 s | Passed; acknowledged 0.167 s after the end | One tone, without gaps |
| Capture | Passed. After the empty `transcript`, two more pieces within 1 ms, then none for the second that was observed | The light went out, without an error |
| Interruption, first | Passed. `cut` 12.9 s before the end; the new request in the same millisecond | The tone stopped at once, both times |
| Interruption, second | Passed. `cut` 6.0 s before the end; the new request 7 ms later | See above |
| Recovery | Passed; the next sound acknowledged 0.24 s after its end | The second tone was audible (confirmed afterwards; no answer was entered during the session) |
| Connection lost while an interrupted sound is discarded | The boundary was acknowledged after 9 ms, about 6 s before the 12 s of audio would have ended. So the device had dropped the rest. No request followed, and the next sound was acknowledged 0.316 s after its end | The long tone stopped, and the next one was audible |
| Wake word during the boundary | Two acknowledgements after 11.0 s, when the old tone had ended. **No request.** The next sound was acknowledged 0.180 s after its end | The next tone was audible. **The light was red after the wake word** (reported afterwards) |

**A wake word during the boundary is a controlled test.** The script lost the connection during a tone of 12 s, connected again without `run-satellite`, and asked for the wake word at that moment. According to the firmware, it must then start nothing and show the error ring (`src/hassmic/main.c` at `c1e88a44`). Both were observed: no request arrived, and Kenneth saw a red light when saying the word. So the device had recognized it. **The red light is the expected behaviour, and not a fault.**

Two reservations: Kenneth reported the light on their own after the session, because the script had not asked. And the script asked whether the long tone had stopped, as if the wake word should cut it. It did not, and should not: the tone went on to its natural end. The script now announces the red light and asks about it.

Two more observations, for the speech detection of 04.3:

- **5 s of audio arrived within 4.2 s.** The first part is older than the request.
- **Correction:** the output shows a `largest_gap` of 0.629 s. An earlier version of this document concluded that pieces do not arrive evenly. **The measurement does not show that.** It was taken when the experiment read the pieces from the queue, and not when they arrived. The experiment now measures `largest_arrival_gap`, when Nexus reads a piece from the connection. **Measured that way after the review, it was 0.658 s** in one run. So pieces do arrive unevenly at Nexus. Whether the device or the network causes the pause is unknown.

## 6. Part D: the implementation

All with `scripts/device_lab.py`:

| Experiment | Runs | Result |
|---|---|---|
| Connection | 1 | Passed. Ready after 1.46 s; slowest of three heartbeats 8 ms |
| Tone of 3 s | 3 | Passed. Acknowledged 0.164 to 0.181 s after the end |
| 60 s of silence | 1 | Passed. Sent within 0.19 s; acknowledged after 0.146 s; slowest heartbeat 52 ms |
| Recovery | 3 | Passed. Boundary 6.11 to 6.23 s, with two acknowledgements each; the next sound acknowledged 0.23 to 0.60 s after its end |
| **Process of the Lab script killed** (`SIGKILL`) during a tone of 10 s, and started again | 1 | Passed. The boundary waited for the end of the old tone, and the next sound was acknowledged 0.229 s after its end |

**Repeated after the review,** with corrected sending: all passed again. Tones of 3 s were acknowledged 0.182 to 0.185 s after their end, 60 s of silence after 0.154 s, and the slowest heartbeat meanwhile took 97 ms. The boundary took 6.13 to 6.23 s, and the sound after it was acknowledged after 0.24 to 0.58 s. After the script was killed, it was 0.31 s.

**Capture and interruption, repeated by Kenneth after the review:**

| Run | Result |
|---|---|
| Both, first attempt | `error`, `no_wake_word` after 30 s: nobody had said it in time. This is the intended result, and no test of the corrections |
| Capture | Passed. 5.008 s of audio arrived within 4.2 s. No piece arrived in the second after closing |
| Interruption | Passed. `cut` 4.6 s after the start of the tone, 10.4 s before its end; the new request 6 ms later |

Kenneth confirmed afterwards that the tone stopped at once, as in the first session. The other steps of part C were not repeated.

## 7. Part E: a deadline during suspension

The limit was 0.2 s, and the reader of the generator was busy for 0.6 s.

| The limit is | Resource released | Reader |
|---|---|---|
| Checked by the generator | After 0.6 s | Undisturbed |
| `asyncio.timeout` around the `yield` | Not yet, when the reader ended | `CancelledError` in its own code after 0.2 s |
| Held by the owner of the resource | After 0.2 s | Undisturbed |

One run of a demonstration, whose outcome follows from how `asyncio` works.

## 8. Part F: a complete Nexus with the Lab page

`nexus serve` ran as a process of its own, and a browser without a window operated the real page. **Nobody listened.**

| Step | Observed |
|---|---|
| Connection, playback of 3 s, and recovery, from the page | All passed. Slowest heartbeat 8 ms; acknowledged 0.161 s after the end; boundary 6.15 s |
| Another page during an experiment | Showed "In use by the Lab". A second experiment got 409, `device_busy`. The chat answered, and the device stayed borrowed |
| *Stop*, 2 s into a tone of 10 s | Released after 0.01 s, and recovered after another 8.92 s, because the old tone went on to its end. The next sound was acknowledged normally |
| The page closed at the same moment | Released after 0.02 s, and recovered after another 8.92 s. The next sound was acknowledged normally |
| **The process of Nexus killed** (`SIGKILL`), 2 s into a tone of 15 s | Exit status -9, and no "Runtime stopped" in the log. The page showed "Result unknown" |
| Nexus started again | Connected after 0.33 s. The first experiment asked for the boundary at 0.068 s, and **two old acknowledgements arrived at 12.317 s,** when the old tone had ended. One more second later, the next sound began, and was acknowledged 0.272 s after its end |

**Two different processes were killed in this document.** Part D killed the script of the Lab, which contains only a device session. Part F killed a complete Nexus with its HTTP server, during a sound that its page had started. The outcome was the same, because the recovery happens at the next start and does not depend on the process that ended.

Connected after 0.33 s does not mean that the device was silent: Nexus without voice prepares a connection only for an experiment. That is why the boundary belongs to the experiment here. From 04.3 on, it belongs to the start of Nexus.

## 9. Part G: the page with a person

Kenneth ran all five experiments from the Lab page and saved each result with *Save result*. The files are [unedited](EXP-010/page-with-person/), only renamed. **All five passed.**

| Experiment | Started (UTC) | Measured by Nexus | Observed by Kenneth |
|---|---|---|---|
| [Connection](EXP-010/page-with-person/connection.jsonl) | 09:31:01 | Ready after 1.053 s; three heartbeats, slowest 7 ms | |
| [Playback](EXP-010/page-with-person/playback.jsonl), 3 s | 09:32:13 | `played`, acknowledged 0.192 s after the end | The tone was complete |
| [Capture](EXP-010/page-with-person/capture.jsonl) | 09:32:47 | 5.008 s at 16 kHz, -17.7 dBFS, peak -1.1 dBFS; no piece after closing; **largest gap between arrivals 0.619 s** | |
| [Interruption](EXP-010/page-with-person/interruption.jsonl) | 09:33:40 | `cut`: acknowledged 3.5 s after a tone of 15 s was sent; the new request came 0.020 s after the acknowledgement | **The tone stopped at once** |
| [Recovery](EXP-010/page-with-person/recovery.jsonl) | 09:34:19 | Boundary 6.153 s with two acknowledgements; the next sound `played`, acknowledged 0.223 s after its end | Both tones were complete, the short second one too |

Without a saved file, reported by Kenneth:

| Step | Observed by Kenneth |
|---|---|
| *Stop* during a sound, then the wake word once the device was online | "Last request" showed the new request |
| The page closed during a sound, then the wake word once the device had recovered | "Last request" showed the new request, after the page was opened again |

- **The gap of 0.619 s does not mean that audio was lost:** 160,256 bytes are the full 5.008 s. Pieces arrived late and then together. Endpointing in 04.3 must therefore count the duration of the audio, and not the time of its arrival, or such a gap could look like silence.
- **The files do not name the revision that ran,** only version 0.1.0. They began two minutes after the commit of `1631f5f`. Whether Nexus had been restarted in between was not recorded.

## 10. Limitations

- **Acknowledged is not heard.** Only parts C and G have a listener.
- One device, one firmware version, one network, few repetitions. The times are observations and not limits.
- Nexus was killed once, and with a device that is not used for voice. Its start with voice enabled is **open** until 04.3.
- Part F used Chromium only, and the browser of part G was not recorded. The automated tests of the page use three browsers, with a simulated device.
- Part B used a small server and not Nexus.

## 11. What we learned

- **Teachable Moment candidate: "Reading the source gives a hypothesis; the device gives the answer."** Everything measured agreed with the source. Only the measurement without the boundary showed that the problem really occurs, and when.
- **An early acknowledgement proves nothing by itself.** A stale one looks exactly like an interruption until the real one arrives. A test of the Lab found this: the first version reported `cut`. Experiments now wait until the sound would have ended.
- **Whoever may be suspended cannot guard a deadline.** An async generator stands still while its reader is slow. The owner of the resource has to hold the clock. See [Teachable Moment 08](../Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md).
- **Released is not available.** A test found a short moment in which a device with a dying connection could have been borrowed again. The state now changes together with the end of the loan.
- **A question can contain its own answer.** "Did the tone stop?" was asked where it should not have stopped, and the answer was yes. A person needs a neutral question, and the measurement next to it.
