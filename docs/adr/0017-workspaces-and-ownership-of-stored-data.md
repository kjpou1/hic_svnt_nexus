# ADR 0017: workspaces, and who owns stored data

Status: the direction was approved by Kenneth Pouncey on 2027-01-01, as R1 of [Milestone 09](../roadmap.md#milestone-09). **Decisions 1 to 4 were accepted with checkpoint R1.2. Decisions 5 and 6 were accepted with R1.3 on 2027-01-02,** after [real data was migrated](../specifications/milestone-09-workspaces.md#acceptance-of-r13).

## Context

The folder in which Nexus was started decided about its data, and nobody checked who else used it. So a second runtime deleted stored diagnostics by its own limits: [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14). The [audit](../specifications/milestone-09-workspaces.md#audit) found one more case: a second server **that fails because its port is taken** has already deleted files, because the runtime starts before the port is opened.

## Decision 1: a workspace for each checkout, with an identity that is stored

A *workspace* is a folder below `[workspace] root`, by default `~/.nexus/workspaces`. It is called `<checkout>-<uuid>`, and **only the UUID counts.** It is created at the first start and stays, whatever happens to the branch or the checkout.

**Two files have to agree:** `.nexus-workspace.json` in the checkout names the workspace, and `workspace.json` in the workspace names the checkout.

| Case | What happens |
|---|---|
| Restart, another branch, a renamed workspace folder | The same workspace |
| New worktree, also in the place of a removed one | A new workspace |
| `nexus.toml` or `.env` copied from another checkout | No effect: they do not name a workspace |
| The marker was copied too, such as with the whole folder | Refused, with both ways out |
| The checkout was moved | Refused, until `nexus workspace --attach ID` |
| The marker was lost, such as by `git clean -x` | A new workspace. The log names the old one, and how to attach it |
| The workspace is missing, damaged, or there twice | Refused. **Never replaced by an empty one** |

| Alternative | Why not |
|---|---|
| The UUID in `nexus.toml` | [Our own workflow](../development-workflow.md#parallel-work) says to copy this file to each worktree |
| Only the path of the checkout, as [Claude Code does it](../learning/agent-harness-engineering.md#14-workspaces-and-isolation) | No file in the checkout. But a moved checkout loses its data, and a new worktree in an old place gets those of its predecessor |
| A file in the private Git folder of the worktree | It would survive `git clean`. But it needs Git, and a second way for an installation without it |

## Decision 2: one owner, by a lock of the operating system

`claim_workspace` takes `flock` on **the folder of the workspace itself.** A second Nexus is refused with the process and the time of the first one.

- **The system releases it however the process ends,** also with SIGKILL or a power failure. Nothing has to be cleaned up.
- **The folder, and no lock file:** somebody could delete a file while it is in use, and the next Nexus would lock a new one.
- **`runtime.json` has the process and its `start_id`, for messages only.** It may be left behind, and proves nothing.
- **After the lock is taken, both files of decision 1 are compared again.** Meanwhile, the workspace may have got another checkout, or the checkout another workspace. *The second case was added after the independent review of Milestone 09.*
- **Reading needs no lock.** `nexus workspace` shows the state, and changes nothing.

**The old data of a checkout has a lock too.** *Added after the independent review of Milestone 09.* Until it is migrated, `data/` in the checkout belongs to whichever workspace the marker names. If the marker is deleted while Nexus runs, such as by `git clean -x`, the next Nexus creates a second workspace, and both would use this folder.

- **The same `flock`, on that folder itself.** It is held while a runtime uses the old data, until its last writer has ended, and while the data is migrated or the originals are deleted.
- **Always after the lock of the workspace,** and nobody waits for longer than half a second. So two processes cannot block each other.
- **After the lock is taken, it is checked again** whether this folder still counts.
- **Who has migrated, or never had old data, does not need it.** Different checkouts have different folders, and run at the same time as before.

| Alternative | Why not |
|---|---|
| A stored process number | The number may be used again, and a crash leaves it behind |
| `fcntl` record locks | They are lost when any part of the process closes the file, and do not stop a second runtime in the same process |
| The port | Too late, and another port goes around it |

## Decision 3: without an owned workspace, a runtime has no storage

`NexusRuntime` takes an `OwnedWorkspace`. **Without one, it reads, writes and deletes nothing that is stored, wherever it was started,** and refuses settings that turn storage on. Every entry point needs a runtime, so none can forget this.

- `nexus serve` owns the workspace of its checkout **before** it creates the runtime, and until the server has ended.
- A program that stores something uses `temporary_workspace()`, like the translation evaluation.
- **The owner still deletes what is too old, also while storage is off.** The promise of [ADR 0008](0008-local-diagnostic-content.md) holds.
- **The stores get their folder from the owned workspace** and look for none by themselves. A link that leads out of it is refused.

*Alternative:* a runtime without a workspace gets a temporary one. It would need no change in programs, but lose records without a word.

## Decision 4: the start keeps its identity

The `start_id` of the diagnostics stays the only identifier of a start. It is now created when the workspace is claimed, so `runtime.json` and the stored records have the same one.

## Decision 5: the workspace is held until the last writer has ended

The runtime waits two seconds for a thread that writes. A disk that hangs can take longer. So **each thread that writes or deletes holds the workspace by itself,** from before it starts until it has really ended, and so does the runtime. The lock is released when the block of `claim_workspace` has ended **and** nobody holds it any more.

- Whoever comes later is refused, and not overwritten. The log says why the lock stays.
- **One runtime at a time uses an owned workspace.** The lock alone would not stop a second one in the same process. **The next one is refused until every thread of the earlier one has ended,** and can be started again then. *Added after the independent review of Milestone 09.*

*Alternative:* wait without a limit at the end. Then a broken disk would keep Nexus from ending.

## Decision 6: one file decides which folder counts, and the old data is copied

`storage.json` in `data/` of the workspace says `copying` or `ready`. Without `ready`, existing data in the checkout still counts. So there is **one history at any time, and a migration that was interrupted has changed nothing.**

| Alternative | Why not |
|---|---|
| Copy by itself at the first start | It contains what was said, and the new folder has to be excluded from backups before |
| Move the files | Fast, but an older Nexus or a failure in the middle leaves two halves |
| Use the workspace at once, and show the old data as well | Two stores with limits of their own, for a transition of one day |

**`[observability.jsonl] path` only chooses a name** in `data/`. An absolute path was allowed before, and could lead two checkouts to one file. *Alternative:* a lock for each such file. It would be a second kind of ownership, for a setting that no configuration of ours uses. `[workspace] root` moves everything to another disk.

## Consequences

- **A configuration with a path to another folder is refused** since R1.3. This is the only setting that became stricter.
- Who goes back to an older Nexus after the migration sees the old files, and not what was stored since.

- A start can be refused for new reasons. Each message says what to do.
- Tests have to ask for storage, and a test that reaches `~/.nexus` fails.
- **This prevents accidents, and is no sandbox** ([D31](../roadmap/deferred-work.md#d31-execution-sandboxing)). An older Nexus knows no lock either.
- `AGENTS.md` in a workspace is created and **not read**. Using it needs a decision of its own.

## Reconsider when

- two runtimes need the same data at the same time;
- Nexus has to run on a system without `flock`, or with its workspaces on a network disk.
