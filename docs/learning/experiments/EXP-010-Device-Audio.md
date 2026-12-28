# EXP-010 — Playback, Acknowledgement and Recovery of the Donkey

- **Date:** 2026-12-28
- **Checkpoint:** Milestone 04, 04.1a
- **Status:** Complete, except one confirmation: no answer was entered on whether the sound after the Lab's recovery experiment was audible. **Confirmed in a controlled test:** a wake word during the recovery boundary is recognized, shown with a red light, and starts nothing. See [part C](#5-part-c-with-a-person)
- **Operator and analysis:** Claude, on Kenneth's MacBook. Kenneth ran part C and listened; nobody listened to the others
- **Revision:** Parts A, B and E used no code of Nexus. Parts C and D used `515d474`. After the corrections of the independent review, part D, and capture and interruption of part C, were repeated with `6c3bc88`
- **Evidence:** [`device_protocol.py`](EXP-010/device_protocol.py) with its [output](EXP-010/device_protocol-output.txt), [`shutdown_signals.py`](EXP-010/shutdown_signals.py) with its [output](EXP-010/shutdown_signals-output.txt), [`with_person.py`](EXP-010/with_person.py) with its [output](EXP-010/with_person-output.txt), [`suspended_deadline.py`](EXP-010/suspended_deadline.py) with its [output](EXP-010/suspended_deadline-output.txt), the [output of the Lab](EXP-010/device_lab-unattended.txt), and that of its repetitions [without](EXP-010/device_lab-after-review.txt) and [with a person](EXP-010/device_lab-after-review-with-person.txt)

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
| Recovery | Passed; the next sound acknowledged 0.24 s after its end | **No answer was entered** |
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

No remark was made about whether the tone stopped at once. In the first session, with the code before the corrections, it did. The other steps of part C were not repeated.

## 7. Part E: a deadline during suspension

The limit was 0.2 s, and the reader of the generator was busy for 0.6 s.

| The limit is | Resource released | Reader |
|---|---|---|
| Checked by the generator | After 0.6 s | Undisturbed |
| `asyncio.timeout` around the `yield` | Not yet, when the reader ended | `CancelledError` in its own code after 0.2 s |
| Held by the owner of the resource | After 0.2 s | Undisturbed |

One run of a demonstration, whose outcome follows from how `asyncio` works.

## 8. Limitations

- **Acknowledged is not heard.** Only part C has a listener.
- One device, one firmware version, one network, few repetitions. The times are observations and not limits.
- **Only the process of the Lab script was killed, and never a complete Nexus.** Both use the same session. But Nexus cannot play a sound before 04.1b, so killing it during one is **open**, and so is its start with voice enabled (04.3).
- Part B used a small server and not Nexus.

## 9. What we learned

- **Teachable Moment candidate: "Reading the source gives a hypothesis; the device gives the answer."** Everything measured agreed with the source. Only the measurement without the boundary showed that the problem really occurs, and when.
- **An early acknowledgement proves nothing by itself.** A stale one looks exactly like an interruption until the real one arrives. A test of the Lab found this: the first version reported `cut`. Experiments now wait until the sound would have ended.
- **Whoever may be suspended cannot guard a deadline.** An async generator stands still while its reader is slow. The owner of the resource has to hold the clock. See [Teachable Moment 08](../Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md).
- **Released is not available.** A test found a short moment in which a device with a dying connection could have been borrowed again. The state now changes together with the end of the loan.
- **A question can contain its own answer.** "Did the tone stop?" was asked where it should not have stopped, and the answer was yes. A person needs a neutral question, and the measurement next to it.
