# Milestone 09: several calls in Activity (R2a)

**State:** 09.2a is accepted. 09.2b is implemented on 2027-01-01, with an [incomplete browser run](#validation-of-092b). *Execution* and *Performance* follow in 09.2c.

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
- **The full regression is deferred** to the next agreed checkpoint, before the push. Both tests have to be looked at there.
