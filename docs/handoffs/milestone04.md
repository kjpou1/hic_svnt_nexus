# Handoff: Milestone 04, voice conversation with a Donkey

Written 2026-12-29 for whoever continues, person or coding agent. Read `AGENTS.md` first, then the [architecture](../architecture.md). Nothing here needs the conversation in which it was written.

| | State on 2026-12-29 |
|---|---|
| **Functionality** | Complete, and accepted by Kenneth with its limitations |
| **Evidence from the Donkey** | What exists is accepted as the baseline; the rest is deferred |
| **Closure** | **Not closed.** The reviews are accepted and the final tests passed. Kenneth formally accepted the milestone on 2026-12-29. The authorized merge is [pending](#until-the-merge) |
| **Milestone 03** | Stays open |
| **Next milestone** | Not decided |

A new session begins with [section 8](#8-starting-a-new-session).

## 1. Outcome

Somebody says "Hey Jarvis" and a request to the physical Donkey, and hears the answer in English, Italian or Spanish. Time and date are answered without a model, everything else by a local one. Browser chat works as before.

| Accepted by Kenneth | Where it is specified |
|---|---|
| Device audio, playback, recovery and the Experiment Lab (04.1) | [Milestone 04](../specifications/milestone-04-voice.md), [Lab](../specifications/experiment-lab.md) |
| Whisper and Qwen3-TTS behind contracts (04.2) | [Speech services](../specifications/milestone-04-speech-services.md) |
| Conversation, three languages, reasons and failure tone (04.3) | [Conversation](../specifications/milestone-04-conversation.md) |
| Live trace, stored voice turns and their view in Activity | [Diagnostics](../specifications/voice-diagnostics.md) |
| Settings page with saving and reload | [Settings](../specifications/settings-page.md) |
| Decisions of voice integration | [ADR 0009](../adr/0009-voice-integration.md) |

### Evidence that is accepted

**On the real Donkey:** [EXP-014](../learning/experiments/EXP-014-Household-Languages.md): 20 requests, 15 with confirmed playback, 5 refused. The reply was ready after a median of 2.1 s with a skill and 3.0 s with the model. *Confirmed playback* does not say that the answer was right: one of the 15 was in the wrong language.

### What was not shown

**The remaining physical session of nine steps is deferred** by Kenneth to the next development phase, as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation). It is no condition for closing. Until then, these were **not shown on the real device in a conversation:** interrupting an answer, stopped services, killing Nexus during an answer, ten wake words without a request at the limit of 0.60, a follow-up across languages, and a search for spoken words outside the diagnostic store. Simulations cover most of them. **None of these counts as passed.**

**Two trials with the real speech services** were not recorded either, and are deferred with D18: the Lab experiments for speech from the terminal in three languages, and with each service stopped.

**Accepted limitations** are under *Unresolved* in [section 4](#4-engineering-findings).

## 2. Architecture

```text
Browser ─> backend/routes/conversations.py ─> text_engine  ─┐
                                                            ├─ one implementation: AgentEngine
Donkey ─> devices/ ─> VoicePipeline ───────> voice engine ──┘
             ▲            │
             └─ audio ─── TTS        STT before the engine, TTS after it
```

| Shared by both engines | Separate |
|---|---|
| Router, skills, model provider with its limit, conversation store | `GenerationPolicy`: long answers for text, at most 80 tokens for voice |
| Observer of request records | Conversations: one for each device, others for the browser |

`NexusRuntime` creates, owns and closes all of it. A run belongs to the task that consumes it, and a voice turn to one supervised task for each device.

- **Read next:** [who owns what](../architecture.md#who-owns-what), the [execution flow](../learning/nexus-execution-flow.md) through the code, and the [ADRs](../adr/) 0002, 0004, 0005, 0008 and 0009.

**Keep these properties,** in addition to those of [Milestone 02](milestone02.md#properties-to-keep) and [03.4A](milestone03-text-integration.md#properties-to-keep):

- `harness/` knows nothing about audio, devices, HTTP or speech services. `tests/unit/test_boundaries.py` checks it. **Problems of recognition are not solved in the harness.**
- A device has one turn at a time, and a turn that does not end blocks its device.
- At most one playback is open. After a contradiction, the connection is renewed.
- A turn keeps the settings it began with.
- What was said is only in the conversation in memory, in the live trace, and in the diagnostics that somebody turned on. **Never in logs, request records or LangSmith.**
- Audio is never stored.

## 3. Running it

Everything runs on one Mac, and all services listen on this computer only.

| Service | Address | Start |
|---|---|---|
| Ollama, with the model of the active profile | `localhost:11434` | `open -a Ollama` |
| Whisper large-v3-turbo (MLX) | `127.0.0.1:5001` | [Commands](../specifications/milestone-04-validation.md#stopping-and-starting-the-speech-services) |
| Qwen3-TTS (MLX) | `127.0.0.1:7500` | The same place |
| Nexus | <http://127.0.0.1:8000> | Below |

```bash
uv sync --extra langsmith --extra vad-webrtc    # name every extra; others are removed
uv run --extra langsmith nexus serve            # from the root of the worktree
```

Without the export to LangSmith, leave that extra out in both lines.

**Not in Git, so each worktree needs its own copy:**

| | |
|---|---|
| `config/nexus.toml` | Begin with `config/nexus.example.toml`: the device, `[inference]`, and `[voice]` with `vad`, `stt` and `tts` |
| `.env` | Keys only, such as the one for LangSmith |
| `assets/` | The reference voice and its exact words; see below |
| `.venv`, `data/` | Created locally |

**The accepted voice** is `assets/donkey-reference-steady-1.wav` with its `.txt`, and seed 7 ([EXP-013](../learning/experiments/EXP-013-Steady-Voice.md)). Their SHA-256 begin with `586e4e3d88763b05` and `59230b299e5c6ba9`. The older `donkey-reference-v5` changes its voice from answer to answer.

**Defaults of the repository:** voice, inference, request records, LangSmith and persistent diagnostics are all off.

**Local values of this household,** on Kenneth's computer on 2026-12-29: voice on, `min_language_probability` 0.60 instead of 0.85, request records and LangSmith on. **Persistent diagnostics are on too,** so what is said near the Donkey is stored as text for about 24 hours.

**The Donkey:**

- **The wake word is "Hey Jarvis".** The device reports it as `alexa`, because the firmware hardcodes that name.
- It accepts one client at a time. Disconnect Home Assistant or a second Nexus first.
- After a lost connection during a reply, it may need up to 65 s.
- **Two falling notes** mean that it heard somebody but has no answer. Activity tells why.

**Pages:**

| Page | Use |
|---|---|
| Activity | Requests; the live trace; stored voice turns with stages, reasons and comparison |
| Settings | Edits voice and speech services. *Reload* applies six settings of voice and those of diagnostics; the page names what needs a restart |
| Lab | Borrows the Donkey for one experiment at a time; [guide](../../src/hic_svnt_nexus/lab/README.md) |

**If a speech server is changed or replaced,** the [privacy gate](../specifications/milestone-04-voice.md#privacy) applies again. The versions in use hold uncommitted corrections in their own repositories: a fresh checkout there would log what is said.

## 4. Engineering findings

[From experiments to engineering decisions](../learning/milestone-04-engineering-findings.md) has seven findings, with evidence, code and limits. The experiments of this milestone are EXP-009 to EXP-014, in [this folder](../learning/experiments/).

| State | What |
|---|---|
| **Shown on the real Donkey** | The complete voice path in three languages; matching of acknowledgements and recovery ([EXP-010](../learning/experiments/EXP-010-Device-Audio.md)); listening after the wake word ([EXP-012](../learning/experiments/EXP-012-Listening.md)); one steady voice ([EXP-013](../learning/experiments/EXP-013-Steady-Voice.md)); failures explained from stored turns |
| **Mitigated, not solved** | Whisper invents words: confidence limit and rules about duration. One GPU for everything: one step after the other, and short answers. Late first sound: short answers |
| **Unresolved** | Real requests are refused, or taken for another language. WebRTC takes noise for speech. 300 characters are not confirmed while Ollama is busy. A second request for the model is refused and does not wait |

## 5. Deferred work

The [register](../roadmap/deferred-work.md) is the authority. **None of this blocks the next phase.**

| Topic | Entry |
|---|---|
| Remaining physical validation | [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) |
| Recognition and choice of language | [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language) |
| Streaming speech, faster replies, endpointing | [D12](../roadmap/deferred-work.md#d12-faster-voice-replies) |
| Second speech detector | [D10](../roadmap/deferred-work.md#d10-second-speech-detector-and-comparison) |
| Competition for the model and the GPU | [D15](../roadmap/deferred-work.md#d15-shared-access-to-the-model) |
| Voice turns in the standard records, and turns that Nexus did not survive | [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records) |
| Conversations for further channels | [D14](../roadmap/deferred-work.md#d14-conversations-for-further-channels) |
| Services on another computer | [D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer), required before the Raspberry Pi |

## 6. Agent harness engineering

The [study record](../learning/agent-harness-engineering.md) is our living document. It is an initial version, to be expanded for Milestones 01 to 04 after the merge.

- **Two sources:** the course *Agent Harness Engineering* and the book *Claude Code From Source*. They give ideas and are no specification; no code is copied. See the [references](../references.md).
- **How we study:** read the chapter or lesson, compare it with our code, note whether we followed, adapted or departed, and decide in a specification or ADR. Only what was read is called read.
- **Built so far:** streaming execution, a router with exact phrases, a skill contract with one skill, a neutral model contract with one adapter, isolated runs, simple selection of history, and request records.
- **The largest gap: there is no general tool loop.** The model cannot choose an action, see its result and go on.

**Still mandatory for Milestone 03:** the basic part of [context management (D2)](../roadmap/deferred-work.md#d2-advanced-context-management), a small [evaluation (D3)](../roadmap/deferred-work.md#d3-evaluation-harness), checks with physical devices, the validation record and the final handoff. See its [acceptance criteria](../specifications/milestone-03-inference.md#8-milestone-wide-acceptance-criteria).

**To investigate:**

| Topic | Today |
|---|---|
| [Context management](../learning/agent-harness-engineering.md#7-context-management) | The latest turns within 4000 characters |
| [Evaluation](../learning/agent-harness-engineering.md#11-evaluation) | Not started |
| [Tool contracts](../learning/agent-harness-engineering.md#4-skills-and-tools) and the [tool loop](../learning/agent-harness-engineering.md#2-agentic-tool-loop) | One skill that no model can call; no loop |
| [Routing and decisions](../learning/agent-harness-engineering.md#3-intent-routing) | Exact phrases, otherwise the model |
| [Memory and retrieval](../learning/agent-harness-engineering.md#8-persistent-memory) | Not started. Conversations end with the process |

**Direction set by Kenneth:** the next phase moves towards useful capabilities of the assistant and the harness, and does not expand voice. The order and the next milestone are **not decided.**

## 7. Repository and validation baseline

| | |
|---|---|
| Repository | `kjpou1/hic_svnt_nexus`, private |
| Branch | `feature/voice-integration`, in its own worktree `hic_svnt_nexus-voice-integration` |
| Last change of the application | `c672e61` |
| `main` | `5cccc2b`, the commit from which the branch started, so the merge has no conflicts as long as `main` stays there |

### Reviews

Independent reviews were made by reading the source; the reviewer ran no tests. **Kenneth accepted the final review on 2026-12-29.** It covered both ranges, `5a52511..9d02a2a` and `ab4c383..9378893`, and afterwards the corrections up to `c672e61`. No finding is open.

| Code | State |
|---|---|
| 04.1, up to `1631f5f` | Reviewed and accepted |
| 04.2a, up to `622b93b` | Reviewed and accepted |
| 04.2b, up to `805019c` | Accepted by Kenneth on 2026-12-29. No separate review is recorded |
| 04.3, steps 1 to 3: `5a52511..9d02a2a` | Reviewed at `9378893` and accepted. Two findings (P2), both corrected in `c672e61` |
| Settings, `9d02a2a..dc97f8f` | Reviewed at `dc97f8f`; the correction is in the next row. Accepted on 2026-12-29 |
| Trace, tone and diagnostics, `dc97f8f..ab4c383` | Reviewed in two parts; the corrections of the second are in the next row |
| `ab4c383..9378893` | The same review, accepted |
| `9378893..c672e61` | Reviewed and accepted: the corrections of both findings, and of the browser tests and comments in `cde5234` |

The two findings: an unsupported request counted as a successful answer in the diagnostics, and a turn that waited while Nexus stopped left no record. See [findings of the review](../specifications/voice-diagnostics.md#findings-of-the-review).

### Tests

| Run | Result |
|---|---|
| Earlier complete standard run, 2026-12-28, before Settings was reviewed | 1951 passed |
| Chromium and WebKit at the same time | 266 passed |
| Between the two complete standard runs | Affected tests only, all passed |
| **Complete browser run on `a5c360a`, 468 tests** | Chromium: 156 passed. Firefox: 152 passed, 4 failed. WebKit: 153 passed, 3 failed. All 7 failures are corrected; see below |
| For `c672e61`, affected tests only | 100 standard and 20 Chromium tests passed; Ruff, format and Pyright without findings. Firefox and WebKit were not run again: for the page, only two labels changed |
| **Final complete standard run,** 2026-12-29, on `2dc040b` with a clean working tree | **2033 passed, none failed or skipped.** Ruff, format, and Pyright for the application and for the browser tests: no findings |

`2dc040b` has the same code as `c672e61`; it changed documents only, as did everything after it. The standard run does not include the browser tests, which run separately.

**The 7 failures were faults of four tests, and are corrected in `cde5234`.** All were in `test_voice_history.py`, about sorting and copying stored voice turns, which had only run in Chromium before. Afterwards, **these four tests passed in all three browsers,** 12 of 12. The complete run was not repeated, because nothing else changed for the browser.

| Failures | Cause | Correction |
|---|---|---|
| 6: three tests, in Firefox and WebKit | They granted clipboard permissions by names that only Chromium knows | A simulated clipboard. The real one was tried separately: the copy button reported success in Firefox and WebKit |
| 1: a refused copy, in Firefox | Focus set by a script after a click does not count as focus by keyboard there, so the tooltip stayed hidden | The test presses a key first |

### Until the merge

Done: the independent review with its corrections, the browser run with its corrections, and the final standard run.

1. The pull request from `feature/voice-integration` to `main`.
2. ~~Kenneth accepts the milestone and authorizes the merge.~~ Both on 2026-12-29. The [closure assessment](../specifications/milestone-04-validation.md#10-criteria-at-the-closure) names what is shown and what is deferred.

A further change of the application needs its affected tests again.

### After the merge

This handoff describes the branch **before** the merge. Afterwards, and only with what was really observed:

1. In section 7, replace branch and commits with the merge commit on `main`. The results of reviews and tests stay, with the commits on which they were obtained.
2. Change *Closure* at the top to closed, with the date of Kenneth's acceptance. Do the same in the [closure assessment](../specifications/milestone-04-validation.md) and in the [specification](../specifications/milestone-04-voice.md).
3. **Leave sections 1 and D18 as they are:** a merge does not show anything on the Donkey.
4. Ask Kenneth before the branch or its worktree is removed. The worktree holds the only used copies of `config/nexus.toml`, `assets/`, `.env` and `data/`, which are not in Git. Copy what is needed first.
5. Start new work from `main` in a branch of its own, after `uv sync` with the extras of section 3.

## 8. Starting a new session

**Read first, in this order:**

1. `AGENTS.md`: rules for the work.
2. This handoff.
3. [Architecture](../architecture.md), then the [execution flow](../learning/nexus-execution-flow.md) as needed.
4. [Study record](../learning/agent-harness-engineering.md): concepts, gaps and what to read next.
5. [Deferred work](../roadmap/deferred-work.md), especially D2, D3 and D18.
6. [Milestone 03](../specifications/milestone-03-inference.md#8-milestone-wide-acceptance-criteria): what is still required.

**Agreed ways of working:**

- While working, run the affected tests only. The full standard run with Chromium and WebKit comes once before a push of code, and Firefox before a merge to `main`. Kenneth starts long benchmarks.
- Commit and push only when Kenneth asks for it.
- Nobody opens stored voice turns with their words unless Kenneth asks for it.

**First, if it is still open:** finish the closure in [section 7](#until-the-merge).

**Recommended start of the next design discussion,** as a proposal: context management together with a small evaluation.

- Both are mandatory for Milestone 03, and memory and a tool loop build on them.
- Facts were already lost in a long conversation. An evaluation of a few such conversations would show whether a change helps.
- **Questions to begin with:** those in [D2](../roadmap/deferred-work.md#d2-advanced-context-management). Which facts must survive, how is the size of a prompt measured without counting tokens, and what does the person learn when something is left out?
- **To read before:** what the study record names for [context management](../learning/agent-harness-engineering.md#7-context-management) and [evaluation](../learning/agent-harness-engineering.md#11-evaluation).
