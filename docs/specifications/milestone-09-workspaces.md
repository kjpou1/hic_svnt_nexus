# Milestone 09: workspaces and ownership of data (R1)

**State: R1 is accepted and closed by Kenneth on 2027-01-02,** with R1.1 to R1.5, after the functional validation and the [full regression](#full-regression-r15). [What stays open](#what-stays-open-after-r1). The data of the development worktree was [migrated on 2027-01-02](#acceptance-of-r13), and that of `main` [after the merge](#the-migration-of-main) on the same day. The reasons are in [ADR 0017](../adr/0017-workspaces-and-ownership-of-stored-data.md).

| Checkpoint | |
|---|---|
| **R1.1** Audit | Done, [below](#audit) |
| **R1.2** Identity and ownership | Accepted on 2027-01-01. **Extended by Kenneth on 2027-01-01 to all entry points** |
| **R1.3** Storage in the workspace, and migration | **Accepted by Kenneth on 2027-01-02,** after the [migration of real data](#acceptance-of-r13). [Below](#storage-in-the-workspace-r13) |
| **R1.4** Issue #14 and isolated tests | Accepted by Kenneth on 2027-01-02, [below](#issue-14-r14) |
| **R1.5** Full regression, documentation | **Functional validation: completed on 2027-01-02,** as reported by Kenneth. **Full regression: [passed](#full-regression-r15) on 2027-01-02.** Accepted and closed by Kenneth on the same day |

## Audit

### What is stored

| Data | Place | Deleted by | Belongs to |
|---|---|---|---|
| Request records | `data/requests.jsonl` by default. Any path until R1.3 | Rotation by size | Runtime |
| Voice turns and inference diagnostics | `data/voice-diagnostics/`, one file for each hour | Age and size, at the start, before each write and every 10 minutes, **also while storage is off** | Runtime |
| Calls kept in the Lab | `data/mcp-fixtures/` | Nobody | Runtime: private, written by the page |
| Conversations, live trace, device history | Memory | End of the process | Runtime, nothing to move |
| `nexus.toml`, `mcp.toml`, `.env`, `assets/` | Checkout | Nobody | **Configuration, stays in the checkout** |
| Captures of `scripts/inference_capture.py` | `data/captures/` | Nobody | **Development evidence, stays** |
| `evals/benchmarks/`, `docs/learning/experiments/`, `tests/fixtures/` | Git | Nobody | **Repository, stays** |

### Entry points

| Entry | Way to storage | Before | Now |
|---|---|---|---|
| **Browser** | `nexus serve` → `create_app` → `NexusRuntime` | `data/` of the current folder, no owner | Owned before the runtime is created |
| **Wyoming** | The same runtime. Devices connect to no other | The same | The same |
| **Lab, keeping a call** | Route of the same server | A fixed path | The storage of the runtime. Without one: `not_writable` |
| **Program with `NexusRuntime`** | Direct | **Deleted old files of the current folder** | No storage, or a workspace that it owns |
| **Translation evaluation** | Direct | A temporary folder, by changing into it | `temporary_workspace()`. **Requests, scoring, results and their format are unchanged** |
| **`EXP-008/*.py`** | `create_app(Settings())`, **from the root of the repository** | **Would have deleted old diagnostics there** | Unchanged programs, and no storage |
| **`EXP-010/nexus_with_page.py`** | Starts a server **in the checkout**, with default limits | **The same danger** | A folder and a workspace of its own. Three lines changed |
| `device_lab.py`, `speech_lab.py`, probes, other experiments | No runtime | No runtime storage | Unchanged |
| **Tests** | Temporary folder, and a guard for `data/` | Could not reach real data | Also a workspace for each test that stores, and a guard for `~/.nexus` |

### Start, before and now

```text
before   settings → create runtime → start stores, DELETE what is too old → devices → open the port
now      settings → find or create workspace → LOCK → create runtime → start stores → … → port
                                                 └ refused here, before anything was touched
end      server stops → devices → stores write the rest → unlock, when the last thread has ended
```

## Evidence

Invented files in temporary folders, real `nexus serve` processes, on macOS, 2027-01-01. Files of 1, 30 and 100 hours; the owner keeps 168 hours, the second one 24.

| | Before | Now |
|---|---|---|
| Program with default settings, in that folder | 3 → **1** files | 3 → 3 |
| Second server, free port | 4 → **2** | Refused, 4 → 4 |
| **Second server, same port** (it fails) | 4 → **2** | Refused, 4 → 4 |
| Owner ended by SIGINT, SIGTERM, SIGKILL | | Free at once, and the next start works |
| A server in another checkout | | Runs at the same time, with its own workspace |

The fourth file is the one that the owner writes itself. **Validation of R1.2, before R1.3:** static checks without findings; 3,134 Python tests passed; the affected browser tests in Chromium only. **The full regression was not run,** nor the evaluation with the real model, nor a real device.

Tests: `tests/unit/test_workspace.py`, and the part *Issue #14* in `tests/integration/test_runtime_lifecycle.py`, for age and size.

## Corrections after the independent review

On 2027-01-02, for the range `d0bbc32..93e556c`. All three are corrected in `7557969`. [ADR 0017](../adr/0017-workspaces-and-ownership-of-stored-data.md) has the decisions.

| | Defect | Correction |
|---|---|---|
| **1** | A stale reference to a workspace could be claimed after its checkout had got another one. Both used the old data of the checkout | Under the lock, the marker of the checkout is compared again |
| **2** | In one process, a second runtime could start while a thread of the first one was still storing | It is refused until everything of the first one has ended. `nexus serve` was not affected, because it starts only one |
| **3** | The marker was deleted or replaced **while Nexus was running.** The next Nexus then used the same old data, with a workspace of its own. Found while checking the first one | `data/` of the checkout is locked too, while it is used, migrated or deleted |

**1 and 3 concern only a checkout whose data is not migrated yet,** as `main` was between the merge and its migration.

**Validation at `7557969`, with a clean tree:** 871 backend tests in 29 files passed, and the static checks have no findings. These are all files that use a workspace, a runtime or a writer, and those for records, evaluation and boundaries. Each correction has tests that failed without it. **Not run again:** the full regression and the page tests, by decision of Kenneth.

Tests: the parts *Ownership*, *The old data of a checkout* and *Until everything that stores has ended* in `tests/unit/test_workspace.py`, and `test_the_next_runtime_waits_for_a_disk_that_answers_late` in `tests/integration/test_runtime_lifecycle.py`.

## Known limits

- **A Nexus from before R1.2 knows no lock.** It can write to `data/` of its checkout at any time. The migration looks at the configured port, and notices files that change. **One that is idle on another port is not noticed.**
- **A thread that has not ended keeps the workspace locked** until the process ends. That is intended.
- **Links are refused when the storage is chosen,** and not before each write. Somebody who replaces a folder by a link while Nexus runs is not stopped.
- **Old data of a checkout that was removed** is gone with it, as before.
- **The checkout is the folder in which Nexus is started,** as for the configuration. In a subfolder, with `--config`, it gets a workspace of its own.
- Not tested: Linux and the Raspberry Pi. Network disks may refuse the lock, and then the start is refused.

## Storage in the workspace (R1.3)

| | |
|---|---|
| **Place** | `data/` of the workspace: `requests.jsonl` with its rotated files, `voice-diagnostics/`, `mcp-fixtures/`. Names and formats are unchanged |
| **Existing data** | In use in the checkout until it is migrated, with a warning at each start. **Never two histories** |
| **Which folder counts** | `storage.json` in `data/` of the workspace: nothing or `copying` → the old one, if it has data; `ready` → the workspace. Data in both without `ready` is refused |
| **Retention** | The same rules in both places |
| **Backups** | Since 2027-01-02, Nexus names the folder of the diagnostics once, when it creates a workspace. On macOS, `nexus serve` also asks Time Machine at each start, and only reads. [Details](../configuration.md#exclude-the-folder-from-backups-first) |

### Loopholes that are closed

| Was possible | Now |
|---|---|
| A thread that hangs writes or deletes after the workspace was released | It holds the workspace until it has ended. So does keeping a call in the Lab after its request was cancelled |
| A second runtime in the same process, with the same workspace | Refused |
| `[observability.jsonl] path` leads to the file of another checkout | Refused. Only a name in `data/` |
| A link leads to the data of another checkout | Refused |
| A caller names any folder as storage of its workspace (`storage=` of R1.2) | Removed |

### Migration

[The steps for a person](../configuration.md#migrate-older-data) are in the guide. `nexus workspace --migrate` does this:

1. **Refuse** if something answers at the configured port, or if the workspace cannot be locked.
2. Write `copying`, and delete copies of an earlier attempt **in the workspace**.
3. Copy each file to the disk, **with its time**. Names and times decide about expiry and order, so nothing gets younger or older. No store runs, so nothing expires meanwhile.
4. Read the copies again, and compare SHA-256. Compare names, size, time and identity of all originals with those from before. **Any difference is refused.**
5. Write `ready`, with the checksums. Only now the workspace counts.

`nexus workspace --delete-originals` deletes each original **that still has the checksum of its copy**, and nothing else. `data/captures/` and unknown files are never copied or deleted.

### Evidence of R1.3

Invented data, own home folder, real processes, on macOS, 2027-01-01. **The version from before R1 (`cbfdbf1`) wrote the records:** 30 requests in 4 files, rotated, and diagnostics. Three files of 400 MB each made the copy long enough to interrupt it.

| Step | Result |
|---|---|
| `--migrate` while the old version runs, and while the new one runs | Refused, nothing changed |
| New version before the migration | Activity answers the same as the old version |
| **SIGKILL in the middle of the copy** | Still the originals, unchanged. Nexus works, and Activity is the same |
| `--migrate` again | 11 files, 1.2 GB, 1.6 s. The same bytes and times |
| New version after the migration | **Activity is the same**, and a new request is added. The originals are unchanged |
| `--migrate` once more | Refused |
| `--delete-originals` | Only `captures/run.json` is left in the checkout |

Tests: `tests/unit/test_storage.py` (interruption at each step, full disk, changes by a writer without a lock, links, damage), the part *Until everything that stores has ended* in `tests/unit/test_workspace.py`, and the end of `tests/integration/test_runtime_lifecycle.py`.

**Validation of R1.3:** static checks without findings; 3,175 Python tests passed; the 237 affected browser tests passed in Chromium, 69 of them only after the setup of these tests was corrected. The evidence of R1.2 was repeated with the same results. **Not run:** the full regression, WebKit, Firefox, the evaluation with the real model, a real device, Linux.

### Acceptance of R1.3

**Accepted by Kenneth on 2027-01-02.** The real data of the development worktree, on macOS:

| Step | Result |
|---|---|
| **Before** | Nexus stopped. The new `voice-diagnostics` folder was excluded from Time Machine before anything was copied |
| **Migration** | 7 files, 325,483 bytes. A separate program found the same bytes, SHA-256 and times to the nanosecond, and unchanged originals |
| **Validation by Kenneth** | Browser, Donkey, a program, the earlier records in Activity, and all of it after a restart |
| **Before the deletion** | Nexus stopped. The originals were still those from before the migration. Each migrated file was intact, with new records only after the old ones. Every line was complete, and none of the 21 runs was there twice |
| **`--delete-originals`** | 7 deleted, none kept because of a change. Only `.gitignore` and an empty folder are left in the checkout. The data in the workspace was not touched |
| **Verified again,** after Kenneth reported a successful run of the same command, and after the next start of Nexus | No original is left. All records from before the deletion are intact in the workspace, byte for byte. Nexus has only added new ones after them, and nothing to the checkout. `voice-diagnostics` is still excluded from Time Machine |

**A program beside the running Nexus,** with the real model (`qwen3.5:9b`), started in the same checkout, once each:

| Case | Result |
|---|---|
| No storage and no workspace | Answered, and no file written. Settings that store are refused |
| `temporary_workspace()` with storage | Answered. One record and its diagnostics, in a workspace of its own outside of the checkout and of `~/.nexus`, which is deleted at the end |
| Owning the workspace of the running Nexus | Refused, and its owner stayed the same |

The files of the running Nexus were the same after each case, and had neither run. Devices, voice, external tools and the export were off.

**Not covered:** Linux. The data of `main` [followed](#the-migration-of-main) after the merge. The full regression [followed](#full-regression-r15).

### Before the migration of `main`

- **The backup.** On 2027-01-02, `tmutil` said that `data/voice-diagnostics` was **included** in Time Machine, in both checkouts. Older backups may have its text, also that of the deleted originals. Nexus cannot delete that.
- **`main` only after the merge,** because its code does not know workspaces.

### The migration of `main`

**Done on 2027-01-02, after the merge `7d1baeb`,** on macOS:

| Step | Result |
|---|---|
| **Before** | No Nexus was running, and the configured port was free. `nexus.toml` and `mcp.toml` of the checkout are accepted by the new code |
| **Workspace** | Created without starting Nexus, so that nothing expired and no device was connected. Its `voice-diagnostics` was excluded from Time Machine before anything was copied |
| **Migration** | 4 files, 585,693 bytes. A separate program found the same SHA-256, sizes and times to the nanosecond, and unchanged originals. Every line was complete, and Activity read all 76 requests |
| **`--delete-originals`** | 4 deleted, none kept because of a change. Only `.gitignore` and an empty folder are left in the checkout. The data in the workspace was not touched |

**Not done:** a start of Nexus in `main` with the migrated data. Older backups may still have the text of the originals.

### Questions

| | Question | State |
|---|---|---|
| **Q1** | When are the originals deleted? They contain what was said, and nobody expires them | `--delete-originals` exists, and only a person calls it. **Recommended: within 24 hours,** as promised for the diagnostics. Each start reminds of it. **Done for the development worktree on 2027-01-02** |
| **Q2** | What does `[observability.jsonl] path` mean? | **Accepted on 2027-01-02, simpler than recommended in R1.2:** only a name in the workspace, and no absolute path with a lock of its own. See [ADR 0017](../adr/0017-workspaces-and-ownership-of-stored-data.md#decision-6-one-file-decides-which-folder-counts-and-the-old-data-is-copied) |
| **Q3** | The same checkout, started later with smaller limits, still deletes by them, without a word | **They still do, and since R1.4 the log says so** |

## Issue #14 (R1.4)

Its [criteria](https://github.com/kjpou1/hic_svnt_nexus/issues/14), all tested with invented files in `tests/integration/test_runtime_lifecycle.py`:

| Criterion | Met by |
|---|---|
| A runtime that does not own a history cannot shorten its retention unnoticed | It has no storage at all, and a second owner is refused |
| A history still expires after its owner has turned storage off | Unchanged |
| Tests for both, for age and size | Yes |

| Its question | Answer |
|---|---|
| Should a runtime with storage off delete anything, and with whose limits? | Only the owner, with its own |
| Should the limits be kept with the history? | **No.** There is one owner, so no other limits can apply. Keeping them would only help if the owner loses its own, and then two places would say how long private text is kept |
| One runtime for each folder? | Yes, by the lock |
| Should a deletion be logged? | **Yes, since R1.4:** how many files, and whether for their age, the size, or *Clear history*. No content and no names. **What is deleted is unchanged** |

**The issue was closed on 2027-01-02,** after the merge into `main`.

### Isolated tests

- **Already before:** a folder of its own for each test, no network, and a guard that fails a test which touches `data/`, the configuration, the marker or `~/.nexus`.
- **Gap that was found:** the guard sees only the process of the tests. **A program that a test starts would have used the real `~/.nexus`.** Now each test has a home folder of its own, which such programs inherit.
- The guard also refuses links to these files, and changes of their times and permissions.

**Validation of R1.4:** static checks without findings; 3,181 Python tests passed; Settings and voice history in Chromium, WebKit and Firefox: 132 passed. **Not run:** the full regression, which Kenneth has put off until R1 has caught up; the evaluation with the real model; Linux.

## Full regression (R1.5)

**Passed on 2027-01-02, with `d21fa9f`.** One run for all of R1 and for [09.2e](milestone-09-calls-in-activity.md#validation-of-092e), without a repetition. Each of the collected tests ran exactly once. None failed and none was skipped:

| Job | Tests | Time |
|---|---:|---:|
| Python | 3210 | 192 s |
| Chromium | 382 | 373 s |
| WebKit | 382 | 423 s |
| Firefox | 382 | 463 s |
| **All, at the same time** | **4356** | **465 s** |

**`d21fa9f` is the validated baseline of the implementation,** accepted by Kenneth. Before, it was `cbfdbf1` with 4118 tests. [Evidence](../learning/experiments/EXP-025/regression-2027-01-02-d21fa9f.txt), with the records of every test.

**What it does not show:**

- **Linux,** because it ran on one Mac.
- The evaluation with the real model, which is no part of it.
- **The cause of the earlier [failure in WebKit](milestone-09-calls-in-activity.md#validation-of-092b).** The test passed again, and the failure stays unexplained.
- ~~The clipboard of the real Safari.~~ [Checked by hand](milestone-09-calls-in-activity.md#the-real-safari) later on the same day.

### What stays open after R1

| Subject | State |
|---|---|
| **Linux** | The deployment there is not validated |
| **The workspace of `main`** | **Done:** [migrated](#the-migration-of-main) on 2027-01-02 |
| **[Issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14)** | **Done:** closed on 2027-01-02, after the merge |
| **Clipboard of the real Safari** | **Done:** [passed by hand](milestone-09-calls-in-activity.md#the-real-safari) on 2027-01-02 |
| **An earlier [failure in WebKit](milestone-09-calls-in-activity.md#validation-of-092b)** | Its cause is unknown. If it comes back, its message has to be kept |
