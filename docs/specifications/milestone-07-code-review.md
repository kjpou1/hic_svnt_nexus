# Milestone 07: independent code review

**Status:** **the independent review by Kenneth is complete. The architecture is accepted,** and no refactoring was asked for. Its [three findings](#findings-of-the-independent-review) were confirmed and corrected. **Kenneth accepted the corrections on 2026-12-31, with the limitations that are documented here.** The review is closed.

| Review | Range | Result |
|---|---|---|
| **Independent review, by Kenneth,** 2026-12-31 | `8fcd62f` to `461b3ba` | Findings 6 to 8 |
| Before it, three reviews by Claude, 2026-12-31 | See [below](#reviews-by-claude) | Findings 1 to 5 |

## Findings of the independent review

| # | Finding | Severity | Verdict | Correction |
|---|---|---|---|---|
| [6](#6-the-distribution-can-be-more-than-the-whole) | The distribution in *Performance* can be more than 100% | P2 | **Confirmed** | `timing.js`, `performance.js` |
| [7](#7-a-program-is-taken-for-a-voice-terminal) | A request of a program is taken for a possible voice request | P2 | **Confirmed** | `turn-lookup.js` |
| [8](#8-an-interrupted-turn-ends-as-not-supported) | A voice turn that was interrupted ends with the state *not supported* | P3 | **Confirmed** | `trace.js` |

For each, a test failed before the correction and passes since. No API, no record and no setting was changed.

### 6. The distribution can be more than the whole

- **Evidence:** a request of 20 ms with 10 ms of routing and 25 ms of a skill. This is within the tolerance of 50 ms, so the times counted as fitting. The remainder of -15 ms was left out, and the parts were 35 ms, or 175%.
- **Correction:** if anything is longer than what it is within, there is no distribution, and the page says why. **No time is adjusted.** Only a millionth of a second is allowed, for what adding floating-point numbers leaves over. The records do not round durations.
- **Unchanged:** the tolerance of 50 ms, the durations and the waterfall. If a request is up to 50 ms longer than its stage in a voice turn, the distribution stays, because it is made from the turn and its stages, and still adds up.
- **Not changed, because it was not part of the finding:** in such a case, a bar of the waterfall can reach beyond the end of the axis. Its duration is written beside it.

### 7. A program is taken for a voice terminal

- **Evidence:** every client except `http` was taken for a possible voice terminal. For `ClientId("my-program")`, the page looked for a voice turn and explained why none was stored.
- **What the records prove:** the voice pipeline, and nothing else in Nexus, gives a request a language **from speech recognition,** and it always does. The record has this as `language.request_source`. The name of a client proves nothing, because a program chooses its own.

| Origin, by the record | The page |
|---|---|
| Client `http` | Asks for nothing, as before |
| Language from speech recognition | Looks for the turn. If there is none, it says why, as before |
| Any other source of the language, or none | **Asks for nothing, and does not mention voice** |
| **An older record, which has no `language`** | Cannot be known. A turn that is found is shown. **If none is found, nothing is said** |

- **Limitation:** a program that itself says that its language came from speech recognition is treated as a voice terminal. And if an older request really came from the Donkey and its turn has expired, the page does not say so any more.
- **The invented records of the tests were wrong too:** those of the Donkey had no language. They are now as the pipeline writes them.

### 8. An interrupted turn ends as not supported

- **Evidence:** Nexus says that it cannot do something, and meanwhile the device disconnects, somebody makes a new request, or Nexus stops. The last box had the state *not supported* instead of *cancelled*, because the reason was read before the outcome of the turn.
- **Correction:** the reason decides only if the turn is recorded as having spoken it. Otherwise its own outcome does. **The box *Harness* keeps the reason.**
- **Test:** the existing one for these cases did not look at the state of the last box. Now it does. The tests of findings 1 and 3 to 5 pass as before.

## Reviews by Claude

*Run before the independent review. They do not replace it.*

**What these reviews were:** Claude wrote the code. Each review was done by a separate instance of Claude, which began with the difference between the commits and without the conversation in which the code was written. Claude also read the complete changes of the backend, the evaluation and the calculations again. That was a self-review, and found nothing more.

| Review by Claude | Range | Result |
|---|---|---|
| Complete milestone, with the merge | `main` (`8fcd62f`) to `63c3f04` | Findings 1 and 2 |
| First correction | `63c3f04` to `1e0f176` | Finding 3 |
| Second correction | `1e0f176` to `7231388` | Findings 4 and 5 |
| Third correction, `fd6b0a6` | | Not reviewed by Claude. Part of the independent review |

### Their findings

| # | Finding | Verdict | Correction |
|---|---|---|---|
| [1](#1-no-reason-if-the-voice-pipeline-ended-a-request) | *Execution* does not say why the voice pipeline ended a request | **Confirmed** | `1e0f176` |
| [2](#2-disabled-filters-in-firefox) | Filters may stay disabled in Firefox after a reload | **Not reproduced** | None, on purpose |
| [3](#3-the-voice-pipeline-is-blamed-for-the-harness) | A failure of the harness is attributed to the voice pipeline | **Confirmed,** in the correction of finding 1 | `7231388` |
| [4](#4-and-5-what-the-second-correction-lost) | A turn that got stuck does not say where it ended | **Confirmed,** in the correction of finding 3 | `fd6b0a6` |
| [5](#4-and-5-what-the-second-correction-lost) | With an older record of a request, the voice pipeline is blamed again | **Confirmed,** in the correction of finding 3 | `fd6b0a6` |

`733ef00` changes only how a text in a test is written, because Ruff had a finding in `7231388`.

### 1. No reason if the voice pipeline ended a request

**The defect came with checkpoint 07.5.** Two cases, as the pipeline really records them:

| Case | Request | Voice turn | *Execution* showed |
|---|---|---|---|
| No answer within 25 s after the last speech | `cancelled` | `failed`, at stage `run`, `deadline` | *Harness · Failed*, without a reason |
| An answer that is too long to be spoken | `completed` | `failed`, at stage `run`, `reply_too_long` | The same, although every step within the harness was completed |

**Two different things were shown as one:** what became of the request, and what the voice pipeline made of it. Now the box *Harness* has both:

- **The state and the first words are those of the request,** from its own record: *Request completed*, *Request cancelled*, and so on.
- **Beside it, what the pipeline did,** with the recorded reason: *Voice pipeline: Failed, the answer was too long to be spoken*.
- **A reason that is not recorded is called that,** and not guessed. Without an outcome, the page says *Request outcome not recorded*.

**Tests:** four cases failed before the correction with exactly this defect, and pass since.

### 2. Disabled filters in Firefox

**The suspicion:** *Find run* disables the other filters meanwhile. Firefox can restore the state of form controls after a reload. So the filters might stay disabled although the search field is empty. The review had not tried it.

**Tried with Playwright, in its Firefox, Chromium and WebKit:** a run ID was typed, the filters were disabled, and the page was reloaded with `location.reload()`. **In all three, they were enabled afterwards, and the field was empty.**

**With a control in Firefox:** an outcome, a period and a disabled filter were set directly. After `location.reload()` and after a reload by Playwright, the outcome and the period were restored, **and the filter was enabled.** So this Firefox does restore values, but not the disabled state.

**Decision:** no change, because a correction for a defect that nobody has seen could not be tested. *Not tried:* an ordinary installation of Firefox, and restoring a closed session. If it ever happens, typing a run ID and deleting it enables the filters again.

### 3. The voice pipeline is blamed for the harness

**Introduced by the correction of finding 1, and never pushed.** If a request fails, Nexus speaks a message about it. The turn has its reason before that message is played, and its outcome only afterwards. If the device disconnects in between, or somebody makes a new request, the turn is stored as `disconnected` or `superseded`. The page then said *Voice pipeline: Failed, the model cannot be reached*, although the harness had said so.

- **Corrected:** the reason of the turn is compared with the one in the record of the request. If it is the same, it is not attributed to the pipeline.
- **Also corrected:** such a turn was said to have ended at *Harness*, although it had gone on to the playback.
- **Tests:** three cases, which failed before.

### 4 and 5. What the second correction lost

- **A stage that never ended is not among the recorded ones.** If Nexus stops while speech synthesis hangs, the turn names the stage only as the failed one. The correction took that for a turn that had gone on, and left the place out. Now the place is left out only if a later stage is really recorded.
- **Older records of requests do not say whether there was an answer.** Then only the outcome of the turn, `failure_spoken`, proves that the harness gave the reason. Now either record is enough.
- **Tests:** four cases, which failed before.

### What was looked at without a finding

Start and stop of the runtime, the recorded configuration of an evaluation and what it withholds, compatibility of the API and of older records, the calculation of nested times, and how the conflicts of the merge were resolved.
