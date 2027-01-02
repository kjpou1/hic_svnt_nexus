# Milestone 09: several calls in Activity (R2a)

**State: 09.2a to 09.2e are accepted by Kenneth.** 09.2a to 09.2c on 2027-01-01, with the two tabs of a voice turn. The [full regression](#validation-of-092c) passed. **Unresolved:** a [failure in WebKit](#validation-of-092b), whose cause is unknown. 09.2d, [tool preparation](#tool-preparation), on 2027-01-02, after [three requests with the Donkey](#validation-of-092d). 09.2e, the [export of *Execution* and *Performance*](#copies-of-execution-and-performance), on 2027-01-02. Its [full regression](milestone-09-workspaces.md#full-regression-r15) passed. **Outstanding for 09.2e:** the [clipboard of the real Safari](#validation-of-092e).

## What Diagnostics shows

| Record | Shown |
|---|---|
| One model call and no tool | As before, and *no tool calls* |
| Several model calls, or a tool | **Calls for the answer:** each call in its order, with its own details. Routing stays apart |
| From before Nexus kept tools and several calls | As before, and *Others, and tools, were not recorded then* |

- **The order comes from the relations and not from the times:** a tool stands between the model call that asked for it (`requested_by`) and the next one. A tool that never began has no time, and keeps its place all the same. The loop runs one call after another, so this is the order in time too.
- **A tool** has its name, duration, outcome, reason, both relations, and whether the model got only the beginning of its result. *Not started* is not the same as a time that is missing (—).
- **Tokens** are sums of verified usage, and say from how many calls. In the table, *≥* means that a call did not report any.

## Why content is missing

| The page says | How it knows |
|---|---|
| **Not stored, on purpose** | Each tool, and each model call for the answer after the first: [the loop](../../src/hic_svnt_nexus/harness/loop.py) never hands them over. R2b may change that, and then `createInspection` too |
| **Too large to be stored**, or not handed over by the provider | Stored with the call |
| **Older than the retention** | The time of the record, and the present setting |
| **Storing is off now** | The present setting |
| **Storing is on now:** it was off then, or the content was deleted or lost | What remains |
| **Other calls of this request are stored**, and this one is not | The stored run |
| **From before calls had identifiers** | The record |

**Not recorded, and so said like that:** whether storing was on at the time, and whether content was deleted by hand, by the limit of size, or lost.

## Copies

- **JSON and JSONL** have every model and tool call with all its metadata, as the API gives it.
- **CSV** keeps one row for each request. `model_call_*` is still the last model call. New, without calls of routers, and with a call of a skill as in the totals of the page:

| Column | Meaning |
|---|---|
| `conversation_model_call_count` | Model calls for the answer |
| `conversation_input_tokens`, `conversation_output_tokens` | Sums of verified tokens. Empty if no call reported any |
| `conversation_input_tokens_call_count`, `conversation_output_tokens_call_count` | From how many calls. Fewer than all means that the sum is too low |
| `tool_call_count`, `tool_call_completed_count` | Requested, and completed |
| `first_answer_text_seconds` | [See below](#first-text) |

**The counts and sums are empty if the record cannot say how many calls there were,** and for a refused request. Zero means none.

## First text

**Decided by Kenneth on 2027-01-01.** Two measurements with two names, the same in the API, on the page and in the copies:

| Name | From | To | API and CSV |
|---|---|---|---|
| **First text of the call** | The start of this model call | Its first text in Nexus, whatever became of it | `measured_by_nexus.first_text_seconds` of each call. CSV: `model_call_first_text_seconds`, of the last one |
| **First answer text** | The start of the run in the harness | The first text of the final answer in Nexus | `first_answer_text_seconds` of a run. Average: `summary.first_answer_text`, with the number of runs |

- **First answer text** is the offset of the last model call and its first text. **Only for a run that was `answered`,** because only then is the text of that call the answer.
- **Text that an earlier call wrote before it asked for a tool does not count.** The chat removes it when the tool starts.
- **Null and never zero** if it is not available: the run failed or was cancelled, no model answered, a time is missing, or the record is too old to have `response`. Such a run is not in the average.
- **Not for a skill.** Its text appears at the end.
- **It is not playback.** For voice, *Response latency* ends when the reply is ready for the device, and the stage *Playback* begins later. None of them is called first text.
- **Calculated when it is read,** in [`StoredRun`](../../src/hic_svnt_nexus/observability/activity.py), and nowhere else. Nothing new is stored.

**Changed by this:** `summary.first_text` of the API is now `first_answer_text`. Before, it also had failed and cancelled runs whose last call had written text.

## Execution

Each model call and each tool call is a step of its own, in the order of *Diagnostics* and with the same name, and leads to its place there. There is no box around them. In a voice turn, they are within *Harness*, as before. A request with one model call and no tool looks as it did.

| Step | Shows |
|---|---|
| Model call | Which tools it asked for, or that it wrote the answer, and its duration |
| Tool call | Its outcome and reason, its duration, and whether the model got only the beginning of its result |
| Tool that never began | *Not started*, with the reason and without a time |
| Tool during which the request was cancelled | *Cancelled*, and that nobody knows whether it was executed. The request ended there |

**Attempts at a busy model:** two or more in a row are one step, *Model busy*, which opens to show each. No time is given for it, because the waiting is not measured. The records, the copies and *Diagnostics* keep each attempt.

> **Limit: Nexus does not record the attempts in between.** If the model is busy after a tool, the loop waits and asks again, but records a busy model only when it gives up ([`loop.py`](../../src/hic_svnt_nexus/harness/loop.py), and the test `test_a_later_round_waits_for_its_place_at_the_model`). So at most one such attempt is in a record, and this step does not appear for a real run today. It is tested with an invented record.
>
> - The waiting may appear as time that no step accounts for: a gap in the waterfall, and a part of *Other*.
> - **A record without busy attempts does not show that there were none.**
> - Recording them is [deferred](../roadmap/deferred-work.md#d34-recording-the-attempts-at-a-busy-model) by Kenneth, until a need is shown.

## Performance

- **Each call that began has its own bar,** also if it failed or was cancelled. *Distribution* has the new part *Tool calls*.
- **Tools that never began have no bar.** They are listed below with their reason.
- **The first answer text** is a line within the bar of the last model call, if the [rule](#first-text) gives a time.
- **What the service reported** is there for every model call that reached it.
- **Time between calls is *Other*.** In the real run with a search, that is 1.02 s between routing and the first model call. Its record does not say what it was. Since 09.2d, [tool preparation](#tool-preparation) is measured there.
- Tools have the colour of skills. A request with a skill has no tools, so the two never meet, and its neighbours were checked already.

## Tool preparation

After routing matched nothing, and before the first model call, the engine finds out which tools the run may use. Since 09.2d, `measured_by_nexus.tool_preparation` records that:

| Field | Meaning |
|---|---|
| `offset_seconds`, `seconds` | When it began, since the run began, and how long it took |
| `outcome` | `completed`, `timeout` at the limit of the engine, `failed`, or `cancelled` with the run |
| `tools_offered` | How many tools the run got. Null unless completed |

- **Null** if it did not happen, such as for a skill or an uncertain request, and in earlier records. Those are not changed, and nothing is estimated for them: their time stays in *Other*.
- **Completed does not say that every source of tools was reached.** One that was not may only have led to fewer tools.
- **The record does not say why it took long,** and nobody may conclude that from the time alone.
- No names of tools or servers and no texts of errors are stored.
- **The behaviour is as before:** tools, permissions, limits, and that a run goes on without tools if this fails.

It is a step in *Diagnostics* and *Execution*, a bar and a part of its own in *Performance*, also if it took almost no time or found no tools. It has the colour of tools, hatched. The CSV copy has `tool_preparation_seconds` and `tool_preparation_outcome`, and JSON has all of it.

## Copies of Execution and Performance

09.2e, [required](../roadmap.md#requirements-of-092e), approved and [accepted](#validation-of-092e) by Kenneth on 2027-01-02.

### Two ways to the same view

| Opened from | Begins with | Looks for |
|---|---|---|
| **Requests** | The record of the request | Its voice turn, if it was spoken. Since Milestone 07 |
| **Voice turns** | The stored voice turn | Its request, by the run ID. **New:** until 09.2e, *Harness* was one step there, and there was no *Performance* |

Both use the same components, and show the same when both records are there. The records have different lifetimes, so one can be gone: **the page and every copy say so.** Then *Harness* is a part of its own in *Performance*, and is not counted as *Other*. A turn that never reached the harness lacks nothing. While the other record is looked for, nothing can be copied.

### Formats

The buttons are below the tabs, in each of the two views. Those above the tabs are unchanged.

| Format | Contents |
|---|---|
| **Text** | Every step with its state, time and reason, or every section of *Performance* |
| **JSON** | The same as data, with `view`, `format_version` and `contains_conversation_text: false`. Times are seconds and are not rounded |
| **Image (PNG)** | The whole view in the theme of the page, 560 wide at double resolution, with a header. Without buttons, and with everything opened that is folded |

- **Unknown is never zero.** In JSON, it is `null`, and `timing` of a step says why: `measured`, `not_recorded`, `not_started` or `not_applicable`. `reported_by_service` is null without the record of the request, and empty if there was no call.
- **`not_complete_because`** has the reason if the other record is missing.
- **Nothing that was said.** The copies name each field that they take, so that a new field of a record does not get into them by itself. They have names of devices, models and tools, the wake word, and identifiers.
- **An image is never cut.** A canvas can be 16,384 pixels high in every supported browser. A longer view gets a lower resolution, and the page says so.
- **The image becomes a file only if the browser does not copy it, and only by a click on *Download image*.** This is the first file that Activity hands out. Nexus cannot delete it.

No dependency was added: the browser draws the elements of the page through SVG and a canvas.

## Validation of 09.2b

**The browser tests are complete in Chromium only.** Kenneth stopped the run of four files (`test_activity`, `test_execution`, `test_voice_history`, `test_voice_trace`) on 2027-01-01. Of 177 tests for each browser:

| Browser | Passed | Failed | Not finished |
|---|---:|---:|---:|
| Chromium | 153 | 1 | 23 |
| WebKit | 132 | **1, not explained** | 44 |
| Firefox | 115 | 0 | 62 |

- **Chromium:** `test_a_turn_has_its_details_and_its_flowchart_apart[chromium-1280]`, a new test. It opened a second turn while the first was still loading, so the page moved below the click. That is the probable cause, and the message of the failure was lost with the run. The test waits now, and passed 24 of 24 times under load, in all three browsers.
- **WebKit:** `test_distribution_is_the_whole_and_counts_nothing_twice[webkit-1600-cancelled conversation]`, an old test of *Performance*. **Its cause is unknown,** and its message was lost too. It passed in three later repetitions, which does not explain the failure.
- **Afterwards, with the first answer text:** `test_activity`, `test_execution` and `test_voice_history` ran to the end in Chromium, and all 171 passed. WebKit and Firefox were not run again.
- **The full regression is deferred** to the next agreed checkpoint, before the push. Both tests have to be looked at there. Done with [09.2c](#validation-of-092c): both passed.

## Validation of 09.2c

On 2027-01-01. Static checks pass. The tests of *Activity*, *Execution* and the voice history pass in Chromium (183). The new tests, with the older ones that their selection includes, pass in Chromium, WebKit and Firefox (45). The real run with a search was looked at by hand, from a temporary copy of its record, in light and dark. Nothing in Python was changed.

**Accepted** by Kenneth on the same day, after a look by hand.

- **Unresolved: the failure in WebKit [above](#validation-of-092b).** The test passed in the full regression, in all three browsers. Its cause is still unknown, so it can come back. If it does, its message has to be kept and the cause found.

**The full regression passed** on 2027-01-01, with `c068d9f`, which contains `main` at `d0bbc32`. Every test ran exactly once, none failed and none was skipped:

| Job | Tests | Time |
|---|---|---|
| Python | 3060 | 181 s |
| Chromium | 339 | 337 s |
| WebKit | 339 | 382 s |
| Firefox | 339 | 417 s |
| **All, at the same time** | **4077** | **419 s** |

## Validation of 09.2d

On 2027-01-01. The engine is tested with simulated sources of tools: slow, without tools, failing, at the limit, and cancelled.

**Three requests by voice, with the Donkey,** one after another and without a restart between them, done by Kenneth:

| Request | Tool preparation | Tools offered | Tool calls |
|---|---:|---:|---:|
| News about Luxembourg | **822.917 ms** | 1 | 1 |
| News about Italy | 0.232 ms | 1 | 0 |
| Developments in AI | 0.119 ms | 1 | 0 |

- **Which code:** the first request came 81 s after the start of Nexus. That one ran `cbfdbf1` with changes of R1 that were not committed yet. They do not touch the engine, which measures this.
- **The time that was *Other* is now named.** About 823 ms moved from *Other* to *Tool preparation*, and the total is unchanged.
- **One long preparation and two short ones are consistent with caching.** The cause was not measured, so this is no proof. It is one series of three.
- **Diagnostics, *Execution* and *Performance*** were looked at by hand, after the page was reloaded.
- **Only the first request led to a search,** although all three had the tool. That does not concern this measurement. It is evidence for [R8](../roadmap/deferred-work.md#searches-that-were-not-made-by-voice), and no prompt was changed.

**The full regression passed** on 2027-01-01, with `cbfdbf1`. Every test ran exactly once, none failed and none was skipped:

| Job | Tests | Time |
|---|---|---|
| Python | 3074 | 181 s |
| Chromium | 348 | 343 s |
| WebKit | 348 | 387 s |
| Firefox | 348 | 424 s |
| **All, at the same time** | **4118** | **425 s** |

**Accepted** by Kenneth on 2027-01-02. **09.2d is closed.**

## Validation of 09.2e

On 2027-01-02. **Automated,** affected tests only: 696 passed in Chromium, WebKit and Firefox, and the static checks had no findings. Their clipboard is simulated, and their WebKit is the one of Playwright.

**By hand, by Kenneth:**

| Subject | Result |
|---|---|
| Copies of *Execution*, for requests from the browser and from the Donkey | Passed |
| *Requests* and *Voice turns* show the same | Passed |
| JSON | Passed |
| Images are complete, in the light and the dark theme | Passed |
| The frame around *Harness* in the image, which was missing during the development | Confirmed |
| **Copying in the real Safari** | Skipped at first. **[Passed later on the same day](#the-real-safari)** |

**The full regression passed** on 2027-01-02, with `d21fa9f`, [together with R1](milestone-09-workspaces.md#full-regression-r15). The test that had [failed once in WebKit](#validation-of-092b) passed again. **The cause of that failure is still unknown.**

**Accepted** by Kenneth on 2027-01-02.

### The real Safari

**Passed by hand, by Kenneth, on 2027-01-02:** copying the PNG to the clipboard, for voice turns of the Donkey and for requests of the MCP Lab. The images have *Usage & Cost* with the sums of the tokens, where the numbers come from, and the configured credits of MCP.

**Not part of this check:** the copies as text and JSON in Safari, and *Download image*, which appears only if a browser refuses the image.
