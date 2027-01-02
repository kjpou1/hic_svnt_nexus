# Milestone 09: workspaces and ownership of data (R1)

**State: R1.1, R1.2 and R1.4 are accepted. R1.3 is implemented. Outstanding: the validation of its migration with real data, which Kenneth does together with Claude, and the full regression of R1.5.** No real data was migrated. The reasons are in [ADR 0017](../adr/0017-workspaces-and-ownership-of-stored-data.md).

| Checkpoint | |
|---|---|
| **R1.1** Audit | Done, [below](#audit) |
| **R1.2** Identity and ownership | Accepted on 2027-01-01. **Extended by Kenneth on 2027-01-01 to all entry points** |
| **R1.3** Storage in the workspace, and migration | Implemented, [below](#storage-in-the-workspace-r13). The rule for the name of the request records was accepted on 2027-01-02. **Outstanding: the migration of real data, and the acceptance** |
| **R1.4** Issue #14 and isolated tests | Accepted by Kenneth on 2027-01-02, [below](#issue-14-r14) |
| **R1.5** Full regression, documentation | **Outstanding.** The full regression was not run for any part of R1 |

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

### Before the real migration, for Kenneth

- **The backup.** `tmutil` says that `data/voice-diagnostics` is **included** in Time Machine, in both checkouts. Older backups may have its text. Nexus cannot delete that.
- **`main` only after the merge,** because its code does not know workspaces.

### Questions

| | Question | State |
|---|---|---|
| **Q1** | When are the originals deleted? They contain what was said, and nobody expires them | `--delete-originals` exists, and only a person calls it. **Recommended: within 24 hours,** as promised for the diagnostics. Each start reminds of it |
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

**The issue is still open on GitHub.** `main` has the defect until the merge.

### Isolated tests

- **Already before:** a folder of its own for each test, no network, and a guard that fails a test which touches `data/`, the configuration, the marker or `~/.nexus`.
- **Gap that was found:** the guard sees only the process of the tests. **A program that a test starts would have used the real `~/.nexus`.** Now each test has a home folder of its own, which such programs inherit.
- The guard also refuses links to these files, and changes of their times and permissions.

**Validation of R1.4:** static checks without findings; 3,181 Python tests passed; Settings and voice history in Chromium, WebKit and Firefox: 132 passed. **Not run:** the full regression, which Kenneth has put off until R1 has caught up; the evaluation with the real model; Linux.
