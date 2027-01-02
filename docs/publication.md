# Publication

**Status: published.** The repository has been public since 2027-01-01, 14:51 CET, with `main` at `30b849f`, by decision of Kenneth. The documentation was prepared with [pull request 16](https://github.com/kjpou1/hic_svnt_nexus/pull/16). This was independent of [Milestone 09](roadmap.md#milestone-09).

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

**Done on 2027-01-01:** Milestone 09 has taken in `main` with `1c41a54`. Before that, its branch was compared at `f94f5a3`, with these notes:

- **`README.md` conflicts,** with or without this work, because the README was rewritten on `main` after the branch began. **Take the README of `main`.**
- **The text about tests that Milestone 09 wrote into the old README belongs into [Testing and evaluation](testing-and-evaluation.md#software-tests):** the full regression with `scripts/regression.py`, its exit codes and the targeted tests. That document does not mention the script yet, because `main` does not have it.
- From then on, instructions for use go into the documents under `docs/`, and not into the README.
- **`EXP-025/raw.tar.xz` was [reviewed](#review-of-the-archive-of-exp-025), and stays as it is.** It is on the pushed branch of Milestone 09 already, and all branches become public together, whether they are merged or not.
- When its checkpoints are accepted, the [study record](learning/agent-harness-engineering.md) needs sections 10 and 11 again.

## Review of the archive of EXP-025

**Completed on 2027-01-01. Nothing was found that prevents the publication.** An automated inspection of every file in `raw.tar.xz`, on the branch of Milestone 09 at `1c41a54` (Git blob `58bd8baa`):

| Checked | Result |
|---|---|
| Files | 624: the 307 of the experiment, among them those in `signal/`, and 317 hidden ones that macOS added. Each hidden one holds only the attribute `com.apple.provenance`, with the same value in all |
| The 80 findings of gitleaks | **All are one invented key from `tests/unit/test_secrets.py`,** in the names of its tests. They are in the four files `runs/*/python.jsonl` |
| Other patterns for keys, tokens, passwords and mail addresses | Only invented values, in the names of tests |
| The real keys of `.env` | Do not occur |
| Network addresses and host names | Local ones, public examples and invented ones, all from tests |
| Personal data | The local user name, in paths and as the owner of the files; ordinary paths; the load of the computer |

**Decided by Kenneth on the same day:** the archive is kept as evidence, and the user name, paths and measurements are acceptable. Neither the archive nor the history was changed.

**A second inspection on the same day,** from the branch of Milestone 09 and also automated, came to the same result. It adds:

- Each of the 80 findings is the name of a test, exactly as pytest generates it from the tests in this repository.
- Long random-looking text is in the repository or in the name of a test, except for ten pieces, which have the shape of ordinary names in code.
- There are no recorded conversations, environment variables, HTTP headers or names of real devices.

**Limit:** patterns find what looks like a secret. Nobody read every line.

## Settings on GitHub

**Applied on 2027-01-01,** with the approval of Kenneth. The last two rows were possible only after the publication.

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

**Changed afterwards:** on 2027-01-02, Kenneth replaced the term *vibe engineering* with *agentic engineering*. The description and topics above are kept as they were applied for the publication. **Applied on GitHub on the same day:** in the description only the term itself was replaced, and the topic `vibe-engineering` became `agentic-engineering`.

| Setting | State |
|---|---|
| Description and topics | Applied |
| `main` | Protected against forced pushes and deletion, for everybody, by the ruleset *Protect main*. Ordinary pushes and merges work as before |
| Wiki | Turned off. It was empty |
| Private vulnerability reporting | Turned on. [SECURITY.md](../SECURITY.md) depends on it |
| Secret scanning, with push protection | Turned on |

## Final review

On 2027-01-01, of a fresh copy of everything that is on GitHub: 3 branches, 7 pull requests and 236 commits. `main` was at `029c9a9`, and Milestone 09 at `1c41a54`.

| Checked | Result |
|---|---|
| The 10 commits since the audit | No credentials, and no new personal data |
| The whole history, with gitleaks | The same 12 invented test values as in the audit, and nothing else |
| The real keys of `.env`, in every stored object | Do not occur |
| Private runtime files, ever committed | None. Of `assets/`, only the Donkey voice |
| Issues, pull requests and their comments | No credentials, private paths, addresses or attachments |
| Tags, releases, GitHub Actions, artifacts, caches, secrets, webhooks, deploy keys | None exist |

Commits that were pushed later were checked [directly before the publication](#checklist).

## Checklist

**Before:**

1. ~~Kenneth reviews and merges the preparation.~~ Done.
2. ~~Description, topics and settings are applied.~~ Done.
3. ~~`EXP-025/raw.tar.xz` is reviewed.~~ [Done](#review-of-the-archive-of-exp-025).
4. ~~Branches, issues and pull requests are looked at once more.~~ [Done](#final-review). **All of them become public, with the whole history.**
5. ~~Commits pushed since the final review are checked for credentials.~~ Done directly before the change, with the whole history: nothing new.
6. ~~Kenneth approves, and the visibility changes.~~ Done.

**Directly afterwards, on the same day:**

| Checked | Result |
|---|---|
| Private vulnerability reporting | On. The link in [SECURITY.md](../SECURITY.md) leads to the sign-in of GitHub, as intended. **No report was sent as a trial** |
| Secret scanning, with push protection | On. No alerts shortly afterwards. **GitHub may still report the 12 invented test values later** |
| Protection of `main` | Still active |
| Access without signing in | Repository, files, issues, pull requests and branches can be read |
| First run from a public copy | Cloned without any credentials, and installed with an empty package cache, on macOS with Apple Silicon. Nexus started, and answered *What time is it?* |
| The page on GitHub | Artwork, diagram, tables, description and all 14 topics are shown |
