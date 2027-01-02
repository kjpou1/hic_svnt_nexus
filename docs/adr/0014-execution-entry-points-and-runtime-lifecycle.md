# ADR 0014: execution entry points and the lifecycle of the runtime

Status: the decisions were approved by Kenneth Pouncey on 2026-12-31, as D1 to D4 of [Milestone 07](../specifications/milestone-07-execution-architecture.md#d-decisions). **All four are implemented.** This record was accepted with checkpoint 07.2 on the same day. Decision 4 followed with checkpoint 07.3, also accepted on that day. **Confirmed at the closure of the milestone,** on the same day: nothing that was built later needed another entry point, a pipeline or a result object.

## Context

The translation evaluation of Milestone 06 asked Nexus directly from Python, without HTTP. That raised a question which had come up before: does Nexus need a formal pipeline, so that browser, Donkey, evaluations and programs enter it in the same way?

An audit of the code found:

- **All callers enter through `AgentEngine.open_run()` already.** No caller has its own engine, routing, skills or prompts, and tests enforce it.
- **The way in for programs existed, but was not documented.**
- **Starting and stopping the runtime was written twice, and differently.** The server cleaned up after a failed start. The evaluation did not.
- **The evaluation changes settings, and its results do not say so.**

## Decision 1: no pipeline abstraction

There is no pipeline class, registry or factory, and no other layer of orchestration. **The contract for every caller is `RunRequest`, `AgentEngine.open_run()` and `RunEvent`.** HTTP and voice are two ways to it, and a program needs neither.

| Alternative | Why not |
|---|---|
| A common class for text, voice and evaluation | It would remove no duplication, because none was found. It would hide real differences: voice has state, stages and a deadline, and text has none of them |
| Every program uses HTTP | HTTP answers nothing. It would add a server to each evaluation, and test the transport instead of the harness |

## Decision 2: the runtime is an async context manager

`async with NexusRuntime(settings) as runtime:` starts all components, and stops them at the end. The server and the evaluation use it, and a test makes sure that neither starts or stops the runtime itself.

- **All or nothing.** Python does not call `__aexit__` if `__aenter__` raises an error, so `__aenter__` stops what was started before it raises the error.
- **The error of the start is the one that is raised.** If the cleanup fails too, that is written to the log.
- **A runtime that is already running is refused, and goes on running.** This is checked before the part that cleans up. Otherwise a second entry would stop the runtime of somebody else.
- **`start()` and `stop()` stay as they were,** also for tests that need the steps apart. Whoever calls `start()` still has to call `stop()`, even if it failed.
- **A runtime is used once.** After it has stopped, it cannot be entered again. That was so before.

| Alternative | Why not |
|---|---|
| `start()` cleans up after itself | It would change what `start()` means for those who call `stop()` anyway |
| A function that creates and runs a runtime | A second way to construct one. The server needs the object before it starts it, because the routes are given it |
| Only correct the evaluation | The next program would have to get it right again |

## Decision 3: the outcome comes from the events, the details from the records

`RunCompleted` or `RunFailed` tells a program how its run ended, whether or not anything is stored. Times, routing attempts and model calls are in the [records](0013-inference-observability-and-diagnostics.md), which go to observers. The evaluation reads both.

- *Alternatives:* a result object that joins them, or an `observer` argument of the runtime. Both would be a new public interface for one user, and the evaluation works without.

## Decision 4: an evaluation records what it changed

The head of a result has three more fields: the entry point, every setting that the evaluation sets with its reason, and the effective settings that can influence an answer. The [guide](../../evals/README.md#the-configuration-in-a-result) describes them.

- **Calculated, and not written by hand.** The settings before and after are compared. Only the reasons are written, next to the code that makes the changes. A change without one ends the evaluation before the first request.
- **A setting that already agreed is listed too,** as unchanged. Otherwise nobody could see that the evaluation insists on it.
- **Withheld unless permitted.** Results are committed to Git, so a value needs an entry in a list, and a new setting is private until somebody decides otherwise. A test makes sure that no permitted setting can hold a free text.
- **The format stays 1.** The fields are only added. Older results stay valid and unchanged, and a comparison says *not recorded* instead of guessing.

| Alternative | Why not |
|---|---|
| Format 2 | Clearer, but it needs a second reader for the one snapshot that exists |
| Store the whole configuration | It has addresses, names of devices and paths |
| A list written by hand | It would be wrong after the next change of the runner, and nobody would notice |

## Consequences

- A program needs no knowledge of the lifecycle, and cannot forget the cleanup.
- **If `start()` gets a new component, `stop()` must cope with it being absent or half started.** That was true for the server before, and now matters for every caller.
- **Changed by [ADR 0017](0017-workspaces-and-ownership-of-stored-data.md) on 2027-01-01:** a runtime used files relative to the current folder, and deleted old diagnostics there, also if it stored none ([issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14)). Now it has no storage unless the caller gives it a workspace that it owns.

- **The views *Execution* and *Performance* confirm decision 3.** They are drawn from the records that exist, without a new measurement. Only fields that were stored already are passed on.

## Reconsider when

- two callers contain the same code between `RunRequest` and the harness;
- a second program needs the record of its run, and reading it from a file is a burden;
- an agentic loop, as planned for Milestone 08, needs a caller to do more than to read events.
