# Persistent Voice Diagnostics

**Status:** approved in principle by Kenneth on 2026-12-28, with clarifications that are included here. **Implemented: steps A, B** (storage, settings, clearing) **and C** (the history in Activity). An independent source-based review of A and B on 2026-12-28 found the architecture sound and two defects, which are [corrected](#findings-of-the-review). Step C and its corrections were reviewed too, and accepted on 2026-12-29. Turns of the real Donkey were explained with it in [EXP-014](../learning/experiments/EXP-014-Household-Languages.md). The remaining trials are deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation).
**Purpose:** an engineering tool that somebody turns on deliberately, to investigate failures afterwards while Nexus is developed. It is no part of normal operation.
**Belongs to:** checkpoint [04.3](milestone-04-conversation.md). The decision to store what was said is [ADR 0008](../adr/0008-local-diagnostic-content.md).

**Since 2026-12-31,** the same files may also hold model calls, turned on separately. They share time, size and *Clear history*, see [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md). This document is about voice turns only.

## 1. Goal

The Donkey does not answer a question in the morning. In the evening, Kenneth opens Activity and sees what Whisper understood, what Nexus decided and why, whether or not a page was open in the morning.

## 2. Three levels

| | Standard observability | Live Voice Trace | **Persistent Voice Diagnostics** |
|---|---|---|---|
| **Question** | How well does it work? | What is happening now? | What happened this morning? |
| **What was said** | Never | Yes | **Yes** |
| **Where** | `data/requests.jsonl`, log | Memory | **`data/voice-diagnostics/`**, both in the workspace |
| **Kept** | Until its size limit | 30 minutes, 20 turns | **24 hours and 10 MiB by default** |
| **Turned on by** | Configuration | A button in Activity | **A setting, off by default** |
| **LangSmith** | Runs only, if enabled | Never | **Never** |

They are independent: each works without the others, and stopping the trace deletes nothing from the disk.

## 3. One description, several destinations

The pipeline already produces both parts at the end of a turn. No second instrumentation is needed.

```text
                    ┌─ VoiceTurnRecord (no text field) ─┬─> log
VoicePipeline ──────┤                                   ├─> standard records   (deferred, D16)
 one turn           │                                   └─> device events
                    └─ ContentSink: record + texts ─────┬─> Live Voice Trace   (memory)
                                                        └─> DiagnosticStore    (disk)
```

**The separation is one of types and imports, and not of filters:**

- `VoiceTurnRecord` has no field for text. The log, the standard records and LangSmith get nothing else, so nothing has to be removed for them.
- Only `core/runtime.py` connects the store. A test of import rules lists every module that may import the store, the trace or the type for texts (`voice/content.py`). `log.py`, `jsonl.py`, `langsmith.py`, `activity.py` and `harness/` are not among them.
- The store has its own directory. No reader of standard records opens it.

## 4. What is stored

One JSON object for each line, with `schema_version` and a time. Three kinds:

| Kind | Content |
|---|---|
| **`turn`** | Everything below, written once when the turn has ended |
| **`device_event`** | The events that Activity shows today: wake word, audio began and ended, connection, messages of the device |
| **`nexus`** | Nexus or the collection was started or stopped, and how many records were lost. It explains gaps |

**A turn has:**

| Asked for | Source | State |
|---|---|---|
| Turn, device, run, times | `VoiceTurnRecord` | Exists |
| Configuration | Revision, **the values themselves**, and an identifier of this start of Nexus | Exists, see below |
| Endpointing | Length, beginning and end of speech, reason, only lead-in | Exists |
| VAD | Share of frames taken for speech | Exists |
| Sent to Whisper, transcript also if rejected, language, confidence | Record and texts | Exists |
| Decision and reason | Stage, outcome, code | Exists |
| Text for the harness, skill or model, reply | Record and texts | Exists |
| Text and language for TTS, synthesis, playback | Record and texts | Exists |
| Interruption, cancellation, failure | Outcome of each stage | Exists |
| Failure feedback | `failure_tone` | Exists |
| Recovery | `device_event` | Exists |

- **Not reached is not failed.** Each turn lists all stages. One that never began is `not_reached`, and one that began has its outcome.
- **A revision alone proves little in the evening.** It counts from 1 after each start, so "revision 3" of the morning may be another one than that of the evening. Each turn therefore has the six voice values that it used, taken from its own snapshot. What applies until a restart is stored with the identifier of the start: version, detector, time limits, seed, and the names of the voice and the model.
- **A turn that Nexus did not survive** has no `turn` line. The wake word is there as an event, and the next `nexus` line shows the restart, so the files explain it. **Activity does not say "never finished" yet**.
- **Never stored:** audio, the recording and the words of the reference voice, keys, the system prompt, the history of the conversation. The text for the harness is the transcript and nothing else. **If somebody says or gets a known form of a key, it is replaced in the stored text,** and `secrets_removed` counts it. That is [no guarantee](../adr/0013-inference-observability-and-diagnostics.md). The Live Voice Trace, which stores nothing, shows the words as they were.

## 5. Storage

### Investigated: the existing rotating files

| Part of `observability/jsonl.py` | Reuse |
|---|---|
| Appending: complete lines, repair after a crash, mode `0600` | **Yes** |
| Queue, one thread, counted losses, stop with a time limit | **Yes,** now `BackgroundWriter` in `observability/background.py`, which both use |
| **Rotation by size** | **No.** It knows no time. With little use, a file of 5 MB fills in months, so a sentence from the first day would stay for months, although 24 hours were promised |

### One file for each hour

```text
data/voice-diagnostics/2026-12-28T07.jsonl      hours in UTC
                       2026-12-28T08.jsonl
```

| Rule | |
|---|---|
| **Expiry** | A file is deleted when its hour ended more than the retention ago. What is older than the retention is never shown, and is gone from the disk at most one hour and one check later. See [below](#what-24-hours-means) |
| **Size** | If a new line would exceed the limit, the oldest files go first. If only the current one is left, it is replaced too |
| **When** | At the start, before each write and every 10 minutes, **also while collection is off** |
| **Access** | Directory `0700`, files `0600`. The path is fixed, so that no setting can write elsewhere, and only the [owner of the workspace](../adr/0017-workspaces-and-ownership-of-stored-data.md) uses it. `data/` is ignored by Git |
| **Records** | 64 KiB at most. A text over 4000 characters is cut and marked. **It is cut before keys are looked for,** so [the beginning of a key at that place may stay](../adr/0013-inference-observability-and-diagnostics.md#how-checkpoint-2-does-it). If the record is still too large, its texts are cut to 1000 |

A turn takes 2 to 3 KB [estimate], so 10 MiB hold about 4,000 turns. Within 24 hours, the size should never matter.

### What "24 hours" means

**A file is deleted as a whole, so the setting is the shortest time, and not the longest.** With a retention of 24 hours, and hours in UTC:

| Said at | Its file ends at | Deleted |
|---|---|---|
| 07:00 | 08:00 | The next day from 08:00 on: after **25 hours** |
| 07:59 | 08:00 | The next day from 08:00 on: after **24 hours** |

- **Up to 10 minutes are added** if no turn happens meanwhile, because the check runs that often.
- **While Nexus is off, nothing is deleted.** The next start does it first.
- **More if the disk fails.** Settings and Activity then name the problem, also if no turn happens and while collection is off. Deleting is tried again at the next check. What should be gone is not shown meanwhile.
- **Waiting for the disk adds nothing.** A record goes to the file of the hour in which it was *recorded*, however late it is written. If it has expired by then, it is not written at all.

One file for each minute would be more exact, but 1,440 files a day are not worth that.

### Turning off, and clearing

Both end an **epoch**, a number that each record carries from its beginning. The thread writes a record only if its epoch is still the current one.

| At that moment | What happens to it |
|---|---|
| A turn is running | It is not stored, also not if collection is turned on again before it ends |
| Records wait for the disk | They are withdrawn. They do not count as lost |
| **One record is being written** | An operation of the disk cannot be interrupted, so this one may be completed. *Reload* waits for it, for 2 s at most. *Clear* deletes it, because it comes after it |

- ***Clear* answers when the files are gone,** or names the reason. If the disk does not answer for 10 s, it says so, and the files are deleted as soon as the disk answers, before anything new is written.
- The folder itself stays, because its exclusion from backups belongs to it.

### Backups

**Time Machine copies this folder unless it is excluded.** Checked on Kenneth's Mac on 2026-12-28: `data` is included, and one destination is on the network. A copy stays there for as long as the backup exists. Nexus cannot delete it and never changes the configuration of backups. Since 2027-01-02, Nexus names the folder when it creates a workspace, and on macOS `nexus serve` [warns at the start](../configuration.md#exclude-the-folder-from-backups-first) if it is included. So do this **before turning diagnostics on**, in the project's directory. Since 2027-01-01, the folder is in the [workspace](../configuration.md#workspaces), which the first start creates:

```bash
WORKSPACE="$(uv run nexus workspace | sed -n 's/^Workspace: *//p')"
: "${WORKSPACE:?start Nexus once before}"      # never go on with an empty path
mkdir -p -m 700 "${WORKSPACE:?}/data/voice-diagnostics"
tmutil addexclusion "${WORKSPACE:?}/data/voice-diagnostics"
tmutil isexcluded "${WORKSPACE:?}/data/voice-diagnostics"      # must say [Excluded]
```

- The exclusion belongs to the folder and moves with it. **If you delete the folder, exclude the new one again.** *Clear history* keeps it.
- It concerns future backups only. If diagnostics were on before, their text may be in older ones.
- Local snapshots of the disk may contain deleted files for some time too. Other backup programs and synchronized folders need an exclusion of their own.

### It cannot delay or break a turn

| Situation | Effect on the turn | Effect on diagnostics |
|---|---|---|
| Normal | Hands over one object, without waiting. Converting and writing happen in the thread | Stored |
| Disk full, read-only or slow | **None** | Lost and counted. One message in the log, without content |
| 100 records are waiting | **None** | The new one is lost and counted |
| The thread ends | **None** | As above, and Settings says that nothing is stored |
| Nexus stops | None: the turns end first | 2 s for what is waiting; the rest is lost and counted |
| Nexus crashes | | What was waiting is lost. An incomplete line is skipped when reading |

**Losses are visible:** Settings shows how many since the start, and the next `nexus` line stores the number.

**For a Raspberry Pi:** one short write for each turn, one sleeping thread, 6.4 MB of memory in the worst case [calculated], no new dependency. Reading is limited to the hours that were asked for. **Not measured on one.** A Pi has no clock while it is off: until its time is set, new files may lie in the past. They are then deleted early, and nothing is kept too long.

## 6. Settings

```toml
[voice.diagnostics]
enabled = false          # true stores what is said to Nexus and what it answers
retention_hours = 24     # 1 to 168
max_megabytes = 10       # 1 to 50
```

A new part *Voice Diagnostics* on the Settings page, with the same draft, *Save* and *Reload*:

| Shown | |
|---|---|
| The three settings | Editable |
| Used, and since when | "1.2 MiB of 10.0 MiB used · since …", with the hour in which the oldest file begins |
| State | "Storing what is said", "Off", or "On, but not storing" with the reason; records lost; whether something that should be gone could not be deleted |
| ***Clear history*** | Asks first. No setting, so it needs no save, and works while collection is off |

**Activity shows it too:** while collection is on, a notice says that what is said is stored, for how long, or why it is not, whether or not a trace is running.

**All three are reloadable,** found in the code: the runtime owns the store from its start to its end, and only replaces the immutable `DiagnosticsPolicy` that it uses, as with `VoiceTuning`. No queue, thread or file has a second owner.

| Change | From when |
|---|---|
| **On** | The next turn. A running one is not stored in part |
| **Off** | **At once,** also for the running turn: it is stored only if collection was on from its beginning to its end. What exists stays until it expires or is cleared |
| **Shorter or smaller** | At once. **This deletes files,** and the page says so before |
| *Save* without *Reload* | Nothing |

- `administration.py` knows two kinds of reloadable settings. **The voice revision counts only if a voice value changed,** so that it keeps its meaning.
- **A reload is refused as a whole if the file is invalid** or the detector cannot be created. Then collection is not turned off either, and the page says that the active settings stay.
- ***Clear*** deletes neither the trace nor standard records.

## 7. API

All with the access rules of the settings: this computer, this page, not cached.

| | |
|---|---|
| `GET /api/voice/turns?device=&from=&to=&outcome=&reason=&configuration=&run=&run_prefix=` | The latest 200 matching turns, **without text**, how many match, a comparison of the configurations, and how many lines could not be read. `expires_at` says when the first of them must disappear. `outcome` also takes `unanswered` for everything but `answered`, and `played`, `cut` or `unconfirmed` for the playback of an answer. **`run` is the identifier of a request** and finds the turn that led to it; everything in the answer is then about this turn only. If there is none, the list is empty: written in a browser, not stored, or expired. **`run_prefix` is the identifier of a run, or how it begins,** and is a filter like the others, for *Find run* |
| `GET /api/voice/turns/{turn_id}` | One turn with its texts and the device events around it |
| `GET /api/voice/diagnostics` | State, use, losses |
| `POST /api/voice/diagnostics/clear` | Deletes the history |

Reading happens in the one thread that also writes and deletes, so nothing that was cleared can be found afterwards. At most four questions wait at a time, which leaves the queue to the records. An answer that takes longer than 10 s is given up. While a large history is read, records wait in the queue; how long that takes on a Raspberry Pi was not measured.

## 8. Activity

**The list *Voice turns*** is below the Live Voice Trace and independent of it.

| | |
|---|---|
| **List** | Time, device, outcome, and the stage and reason if there was no answer. The latest 200 that match, newest or oldest first |
| **Filters** | Time, device, outcome, reason, configuration, alone and combined. *Find run* at the top of the page looks for one run among the requests and the voice turns together. Meanwhile, all other filters are kept but do not apply |
| **One turn** | What Whisper understood; the text for the harness; skill or model; the text for TTS; each stage with its time and outcome; the values of its configuration; what the device did, from 5 s before to 5 s after |
| **Comparing configurations** | How many turns had an answer generated, and synthesized; how many playbacks were confirmed, interrupted or not confirmed; why the others were not confirmed; and the median time until the answer was ready. With the values that differ |

- **Configurations are compared by their values, and not by the revision,** because revisions begin again at 1 with each start. The same values in two revisions count together. The model, the voice and the time limits belong to them, because they matter too.
- **The comparison ignores the filter for outcomes.** Otherwise, it would compare successes with successes. It proves little with a few turns, and nothing about the cause: people say different things.
- **Only a playback that the device confirmed counts as a success.** The outcome `answered` means that an answer was sent completely, and says nothing about its playback, so the page never shows it alone. An interrupted answer is neither a success nor a failure. A spoken message about a failed run, or that Nexus cannot help with a request, is no answer, even if its playback was confirmed. And no confirmation says that anybody heard it, or that the answer was right.
- ***Not reached* is not *failed*,** and is shown differently.
- **The list has nothing that was said.** That is loaded when a turn is opened, and forgotten when it is closed, or when the page is left or hidden.
- The page asks for the state every 5 s, and reads the list again only if it may have changed: after a new turn, a deletion or a change of the retention, and when the first turn in it expires. So an expired turn disappears within about 5 s, also if it is open and its file still exists.

### Probabilities of languages

Added at Kenneth's request, to collect evidence before the rule for accepting a transcript is changed. **No rule uses them.** Whisper gives a probability for each of about 100 languages (`all_language_probs`).

- **Kept are the five most probable languages and all configured ones,** also in the Live Voice Trace, in each copy and in recognition results of the Lab. `not reported` means that the service did not name a configured language.
- **They are checked:** at most 200 pairs, each with a code of two or three letters and a number from 0 to 1, no code twice, and a sum of 1 at most (with 1 % for rounding). Invalid ones are ignored with a warning in the log, which shows no value. The transcript stays, because they only explain it.
- **A service may give none.** Then nothing is shown, and the columns for the most probable languages are empty. Turns that were stored before have none either.
- They are in the record of the turn and not among its texts, because codes and numbers cannot hold words. The log does not show them. Step D has to decide whether the standard records get them.

### Copying turns

Added at Kenneth's request, for analysis in other programs. Buttons copy to the clipboard; there is no file, no destination and nothing automatic. *Execution* and *Performance* of a turn have [copies of their own](milestone-09-calls-in-activity.md#copies-of-execution-and-performance), without what was said, and only their image can become a file.

| Where | Format | What was said |
|---|---|---|
| One turn | **Text:** result, reason, stages with offsets and times, device events, all measurements, configuration | **Yes** |
| | **JSON:** the complete answer of the API, with `contains_conversation_text` | **Yes** |
| | **CSV:** one row of measurements, stages and settings | No |
| The list | **JSONL and CSV:** one line for each listed turn, so for the filters and at most the latest 200, in the order shown | No |

- **The list stays without what was said, also when it is copied.** Otherwise, one click would take a day of conversations.
- **A copy leaves the control of Nexus:** it does not expire, and a clipboard may be kept or shared with other devices by the system. Each button says whether its copy contains what was said.
- CSV has the same columns for all turns, a point for decimals, and an empty cell for what is unknown. Text that a spreadsheet would run as a formula begins with `'`.

**Step D, deferred by Kenneth on 2026-12-29** as [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records): `voice_turn` in the standard records, so that a list without text works without diagnostics, and "never finished" for a turn that Nexus did not survive. Neither is needed to explain a failure while diagnostics are on.

## 9. Trade-offs

| # | Question | Recommendation | Price |
|---|---|---|---|
| 1 | **Rotate by size or by hour?** | By hour | About 60 lines instead of reusing `_rotate` [estimate]. Without it, "24 hours" would not be true |
| 2 | **Encrypt the files?** | No | Whoever can use this account can read them. A key beside the files would not change that |
| 3 | **Backups** | Exclude the folder from Time Machine by hand, see [Backups](#backups) | **Nexus cannot delete what a backup has copied,** so 24 hours hold for the original only. If the backup is on another computer, the text has also left this one. So this comes before turning it on. Deleting is also no secure erasing |
| 4 | **Everyone in the room** | Off by default, with a clear text beside the switch | The privacy gate was confirmed for *processing* speech, not for *storing* it. Turning it on is a new decision, also for guests, and for a television after a false wake word |
| 5 | **Expiry while Nexus is off** | At the next start | Old files stay on the disk while Nexus does not run |
| 6 | **SQLite?** | No | It is in Python and would filter faster, but 24 hours are a few files, and lines can be read by anyone. To reconsider if the history should cover months |
| 7 | **Diagnostics and standard records say the same twice** | Accept | A few hundred bytes for each turn. In return, each works alone |

## 10. Steps

| | Contains | Then |
|---|---|---|
| **A** | Done: reasons, tone, Live Voice Trace, device events | Trials on the Donkey |
| **B** | Done and reviewed: store, settings, clearing | Kenneth turns it on. From here on, nothing is lost, even without a list |
| **C** | Done and reviewed: list, filters, one turn and comparison in Activity | The question of section 1, on the Donkey |
| **D** | **Deferred** as [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records): `voice_turn` in the standard records, "never finished", `speaking` in the Lab. The remaining physical criteria of 04.3 are [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) | Not part of Milestone 04 |

**B before C,** because what was not stored cannot be shown later.

## 11. Acceptance

**B,** in `test_voice_diagnostics.py` if nothing else is named:

- [x] Automated: off by default, and then no directory and no file exist.
- [x] Automated: turns are stored without a page and without a trace, also a rejected one with its transcript (`test_voice_conversation.py`, with a simulated device). Stopping the trace changes nothing on the disk (`test_voice_trace_api.py`).
- [x] Automated: a disk that fails or never answers, and a full queue, make nobody wait, and each loss is counted. This is measured at the store. A sink that raises errors does not disturb a turn (`test_voice_pipeline.py`).
- [x] Automated: expiry with a simulated clock, also without new turns and while collection is off. The limit of size is never exceeded.
- [x] Automated: turning off or clearing stores nothing of a running turn and of waiting records, also while the disk is busy. *Clear* leaves no file, and names a failure.
- [x] Automated: synthetic sentences are found in the store, and in neither the log nor the request records (`test_voice_conversation.py`), nor in the errors and `repr` of the store. **LangSmith:** one test sends four turns through the whole runtime with the real SDK and a simulated service, answered by a model, by a skill, rejected and failed. Everything that was said is in the store, every run arrives at both destinations, and no transcript or reply is in the request records, the log or anything that was sent.
- [x] Automated: import rules of section 3 (`test_boundaries.py`).
- [x] Automated: another computer and another website do not get the state and cannot clear (`test_voice_trace_api.py`).
- [x] Automated: turning it on, seeing it in Settings and Activity, clearing and turning it off in a browser (`test_settings.py`, Chromium only).
- [x] Independent source-code review of `dc97f8f..c51fa56`, without running the tests; see [below](#findings-of-the-review).
- [ ] Kenneth: exclude the folder from backups, turn it on, and find a real turn of the Donkey in the file.

**C:**

- [x] Automated: each filter, alone and combined; damaged lines, limits, and questions to a disk that does not answer (`test_voice_diagnostics.py`).
- [x] Automated: configurations are compared by value across starts of Nexus.
- [x] Automated: the list has no text, and other computers and websites get neither the list nor a turn (`test_voice_trace_api.py`).
- [x] Automated: the page finds, opens and compares turns, tells `not reached` from `failed`, and forgets what was said (`test_voice_history.py`, Chromium only).
- [x] Automated: an open turn disappears when it expires or when the retention is shortened, although nothing new was stored and no file was deleted (`test_voice_history.py`).
- [x] Automated: the comparison tells generated, synthesized, confirmed, interrupted and unconfirmed answers apart.
- [x] Automated: turns are copied in each format, only by a click; CSV and the list have no conversation text; a refusal of the browser is told (`test_voice_history.py`).
- [x] Independent source-code review of `c51fa56..ab4c383`; see [below](#findings-of-the-review). Its corrections were reviewed with the milestone and accepted.
- [ ] On the Donkey: ten requests without an open page, among them a wake word alone, an interruption and a stopped Whisper. Hours later, and after a restart of Nexus, Activity explains each of them.

### Findings of the review

The first two are from the review of B, the next two from that of C, and the last two from the review of the milestone at `9378893`.

| Finding (P2) | Correction | Test |
|---|---|---|
| A failure to delete expired files was suppressed if no record arrived, so Settings looked healthy | The store reports it, apart from problems with storing, in Settings, Activity and the log. One file that cannot be deleted no longer keeps the others | `test_expiry_that_fails_while_idle_is_reported` |
| A record went to the file of the hour in which it was written, so a slow disk extended its retention | The time of recording decides. What has expired while waiting is not written | `test_waiting_for_the_disk_does_not_extend_the_retention` |
| An expired transcript stayed on an open page until a new turn arrived or a file was deleted | The list says when its first turn expires, and the page reads it again then, and after a change of the retention | `test_an_open_turn_disappears_when_it_expires`, `…_when_the_retention_is_shortened` |
| The comparison counted every `answered` turn as a success, also without a confirmed playback | It counts each step separately, and only confirmed playback is a success. Lists and filters tell them apart too | `test_only_confirmed_playback_counts_as_success`, `test_an_unconfirmed_answer_is_not_a_success` |
| An unsupported request, when no model is configured, counted as an answer that was generated, synthesized and played | Its outcome is `failure_spoken` with the reason `unsupported`, and its harness stage is `rejected`. What the Donkey says, and the harness, did not change. Turns stored before keep their old outcome until they expire | `test_unsupported_request_is_no_answer_however_it_was_played`, `test_unsupported_request_is_no_success_in_the_comparison` |
| A turn that waited for its predecessor when Nexus stopped left no record | It is recorded as `stopped`. The device gets no sign, as before | `test_stop_records_the_active_and_the_waiting_turn` |

## 12. What this teaches

| Topic | Where |
|---|---|
| Live and retrospective debugging | Section 2 |
| Separation of execution and observability | 3 and 5: the turn hands over and never waits |
| Bounded storage | 5: by time, size, record and queue |
| Provenance of a configuration | 4: a number that restarts proves nothing, values do |
| Correlation across boundaries | 4: turn, run, start of Nexus |
| Privacy by structure | 3: types and imports instead of filters |
| Graceful degradation | 5: diagnostics may fail, a conversation may not |

A Teachable Moment follows once a real failure was explained with it, and not before.
