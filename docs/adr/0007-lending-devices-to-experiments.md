# ADR 0007: lending devices to experiments

Status: accepted by Kenneth Pouncey, 2026-12-28, after independent architectural review. Implemented with Milestone 04, checkpoint 04.1.

## Context

The [Experiment Lab](../specifications/experiment-lab.md) examines single parts of Nexus, beginning with a device. A Donkey serves one client at a time, and its session owns that connection. The device acknowledges sounds without saying which one it means, so whoever used it may leave something behind ([Milestone 04, section 7](../specifications/milestone-04-voice.md#7-playback-and-its-acknowledgement)).

An experiment is an async generator whose events are streamed to a client. While the client does not read, the experiment is suspended.

## Decisions

### 1. The session lends its device, and never gives up the connection

A loan decides who receives voice requests, for a limited time. One loan at a time; others are refused, not queued.

*Alternatives:* a second connection is impossible. A second receiver beside the normal one could make both answer the same wake word.

### 2. The session ends the loan and recovers on its own

It holds the deadline, because a suspended experiment cannot enforce one. After every loan it renews the connection and waits for the recovery boundary. Until that succeeds, the device is unavailable for experiments and conversations.

Claiming and releasing are synchronous, so no cancellation can interrupt them.

*Alternative:* cleanup in the experiment. It would depend on a task that may be cancelled, suspended or gone.

### 3. Experiments are streams owned by their request

As for conversations ([ADR 0001](0001-http-streaming-for-conversations.md)): JSON lines, cancelled by closing the request. The device is claimed by the request before the status is sent, so a refusal is a status code.

*Alternatives:* background jobs need storage, identifiers and cleanup. A WebSocket needs its own format for refusals and cancellation. Neither is needed for one person watching one experiment.

### 4. Experiments use the normal device code, and nothing depends on them

They get the same voice requests and playback as conversations. `lab/` never imports `harness/`, and only the route and the script import `lab/`.

**One exception, approved by Kenneth on 2026-12-31 for Milestone 08:** `lab/` may import `harness/tools/contract.py`, and nothing else of the harness. That module says what a tool, its result and its errors are. It uses only the standard library, and knows no engine, router, model or protocol. **Reason:** the Lab has to call the tools that agents will use, and a type of its own would be a second way. A test permits exactly this module.

## Consequences

- An experiment interrupts normal use of its device, which is visible.
- The connection is renewed before and after each experiment, about a second each time. In return, normal connections stay as they were.
- A script and a running Nexus cannot share a device.

## Reconsider when

- Several people use the Lab at once.
- An experiment has to survive its browser.
