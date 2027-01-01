# Publication

**Status: the documentation is prepared, reviewed and accepted** on 2027-01-01, with [pull request 16](https://github.com/kjpou1/hic_svnt_nexus/pull/16). **The repository is still private.** Kenneth decides separately about the visibility, and [steps before it are open](#before-the-visibility-changes). This is independent of [Milestone 09](roadmap.md#milestone-09).

**Goal:** publish the complete engineering journey, with its history, experiments, failures, Teachable Moments and decisions.

## Decided by Kenneth on 2027-01-01

- Three questions of the audit are [deferred, and are no condition](roadmap/deferred-work.md#d33-publication-considerations): the source of the Donkey voice, recorded web content, and personal references.
- **The Donkey voice, the artwork, the experimental evidence, the personal references and the Git history are preserved.**
- The work on the repositories of the speech servers is separate.

## What the audit found

Read-only, on 2027-01-01, at `4e112db` and with the complete history.

| | Result |
|---|---|
| Keys and passwords in the history | None found. gitleaks reported 12 places, all of them invented values for tests. The real keys of `.env` do not occur |
| Known vulnerabilities in the dependencies | None, by pip-audit |
| First run from a fresh copy | Works on macOS with the example configuration |
| Broken links | None, but three to empty documents |

**Not checked:** Linux, the Raspberry Pi, the voice, and a live web search.

| | To do | State |
|---|---|---|
| **R1** | Write the documents that were empty | Done: [testing](testing-and-evaluation.md), [workflow](development-workflow.md), [vision](vision.md) |
| **R2** | Restore the instructions that the new README no longer has | Done: [installation](installation.md), [configuration](configuration.md) |
| **R3** | Correct the references in the example configuration | Done, in comments only |
| **R4** | Say that the voice cannot be reproduced yet | Done: [installation](installation.md#voice). **Open:** publishing the servers |
| **R5** | Separate today's limits from the intended distributed deployment | Done: [README](../README.md#technology) |
| **R6** | Say what the MIT License does not cover | Done: [third-party notices](../THIRD_PARTY_NOTICES.md) |
| **R7** | Security and contributions | Done: [SECURITY.md](../SECURITY.md), [CONTRIBUTING.md](../CONTRIBUTING.md) |
| **R8** | Coordinate with Milestone 09 | Described [below](#coordination-with-milestone-09) |

## Checks of this work

On 2027-01-01, on macOS, with the changes of this branch:

| Check | Result |
|---|---|
| Python tests, complete | 3012 passed, none skipped |
| Browser tests | 310 passed in each of Chromium, WebKit and Firefox |
| Ruff, and Pyright for the code and the browser tests | No errors |
| First run by the [installation guide](installation.md#first-run), from a fresh copy | Nexus started, and answered *What time is it?* |
| `--lan`, as another computer sees it | Simulated inside one process, and as described in [Configuration](configuration.md#access-from-the-network) |
| Links and anchors inside the repository | None broken. Links to other sites were not checked |
| Values in the example configuration | Unchanged |
| gitleaks | The same 12 places as in the audit: same files, lines and rules. All are invented test values, and none is a key of `.env` |

**Seven skipped tests, explained:** an earlier run of selected tests in the fresh copy had 341 passed and 7 skipped. All seven are cases of `test_private_files_are_ignored_by_git`, which asks Git whether private files are ignored. That copy was no Git checkout, so there was nothing to ask. In the worktree, all 348 passed.

**Not checked:** voice, a live web search, inference with a real model, Linux and the Raspberry Pi.

## Independent review

On 2027-01-01, of pull request 16:

| Commit | Result |
|---|---|
| `dc755938` | Accepted in principle, with three corrections |
| `f066bca3` | All three resolved. **Accepted,** and the merge authorized by Kenneth |

| | Finding | Corrected in |
|---|---|---|
| 1 | The archive of EXP-025 is on a pushed branch already, so its review has to come before the visibility changes, and not only before a merge | [Coordination with Milestone 09](#coordination-with-milestone-09) |
| 2 | Inference diagnostics do not store the content of every model call | [Configuration](configuration.md#diagnostics) |
| 3 | Skills chosen by a phrase were not distinguished from model-assisted routing and skills | [Installation](installation.md#local-inference) |

The corrections changed documents only, so the tests were not repeated.

## Coordination with Milestone 09

**Since the merge of `main` into its branch on 2027-01-01, the first two points are done there.** Compared with it at `f94f5a3`:

- **`README.md` conflicts,** with or without this work, because the README was rewritten on `main` after the branch began. **Take the README of `main`.**
- **The text about tests that Milestone 09 wrote into the old README belongs into [Testing and evaluation](testing-and-evaluation.md#software-tests):** the full regression with `scripts/regression.py`, its exit codes and the targeted tests. That document does not mention the script yet, because `main` does not have it.
- From then on, instructions for use go into the documents under `docs/`, and not into the README.
- **Before the visibility of the repository changes, `EXP-025/raw.tar.xz` has to be reviewed.** It is on the pushed branch of Milestone 09 already, and all branches become public together, whether they are merged or not. Its logs contain paths of the development computer and its load. In the audit, gitleaks reported about 80 further places there, which were not checked one by one. **This review is outstanding,** and no part of this documentation work.
- When its checkpoints are accepted, the [study record](learning/agent-harness-engineering.md) needs sections 10 and 11 again.

## Settings on GitHub, proposed

**Nothing of this has been applied.** Repository settings need the approval of Kenneth.

**Description,** chosen by Kenneth on 2027-01-01:

> A local-first personal intelligence platform and a real-world project for learning agent harness engineering. Built with vibe engineering, guided by evidence.

**Topics,** by the [four pillars](../README.md#the-four-pillars):

| Pillar | Topics |
|---|---|
| Real-world application | `voice-assistant`, `personal-assistant`, `local-first`, `echo-dot` |
| Agent harness engineering | `agent-harness`, `ai-agents`, `mcp`, `ollama` |
| Vibe engineering | `vibe-engineering`, `ai-assisted-development` |
| Evidence-driven engineering | `llm-evaluation` |
| Technology | `python`, `fastapi`, `wyoming` |

| Setting | Proposal |
|---|---|
| Private vulnerability reporting | **Turn on together with the publication.** [SECURITY.md](../SECURITY.md) depends on it |
| Secret scanning, with push protection | Turn on |
| `main` | Protect it against forced pushes and deletion |
| Wiki | Turn off. It is empty |

## Before the visibility changes

1. ~~Kenneth reviews and merges this branch.~~ Done on 2027-01-01.
2. Description, topics and settings are applied.
3. **`EXP-025/raw.tar.xz` on the branch of Milestone 09 is reviewed,** apart from this work. Outstanding; see [above](#coordination-with-milestone-09).
4. Branches, issues and pull requests are looked at once more. **All of them become public, with the whole history.**
5. Kenneth changes the visibility.
6. The link for reporting a vulnerability is tried, and the first run from a fresh public copy.
