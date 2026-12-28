# Nexus Teachable Moment 08 — Ownership, borrowing and leasing

**Date:** 2026-12-28  
**Milestone:** 04 — Voice conversation  
**Checkpoint:** 04.1a — Device audio runtime; evidence over HTTP from 04.1b  
**Status:** Describes the implementation of 04.1a, accepted after two independent source-code reviews. What 04.1b added to sections 9 and 10 was accepted with its follow-up review, at `1631f5f`. [ADR 0007](../adr/0007-lending-devices-to-experiments.md) holds the decisions, and the [Experiment Lab specification](../specifications/experiment-lab.md#4-shared-interface-and-ownership) the rules. Both are authoritative; this note explains the reasons.

**Kind of evidence:** automated tests with a simulated device, a small program without Nexus, and runs on the physical Donkey, some with a listener, among them a controlled test of a wake word during the recovery; see [EXP-010](experiments/EXP-010-Device-Audio.md).

The [Experiment Lab](../../src/hic_svnt_nexus/lab/README.md) needs a device for itself for a few minutes. That sounds like a lock. It became a time-limited loan, held by the device's session, with a recovery that nobody waits for.

> **The main lesson: whoever may be suspended, cancelled or gone cannot guard a shared resource. Its permanent owner must be able to end the access, down to the last write that is still waiting, and must decide when the resource is usable again.**

## 1. The problem

A Donkey serves one client at a time. Its session holds that connection as long as Nexus runs. An experiment wants to play sounds and receive wake words, and nobody else may do so meanwhile.

Three properties make this harder than "one at a time":

1. **The user of the device may stand still.** An experiment is an async generator. Its events go to a client over HTTP, and it runs only when the client accepts them.
2. **The device remembers.** A sound goes on after the connection has ended, and its acknowledgement arrives on the next one, without saying to which sound it belongs.
3. **People and networks take part.** Somebody has to say a wake word, a browser disappears, or Wi-Fi fails.

## 2. The words

| Word | Meaning here | In Nexus |
|---|---|---|
| **Ownership** | Permanent responsibility: creates, repairs and ends the resource | `WyomingSession` owns the connection |
| **Temporary access** | Permission to use it. No responsibility for its condition | An experiment |
| **Exclusive borrowing** | One borrower at a time, who returns the resource | `DeviceBusyError` for everyone else |
| **Lease** | Borrowing with an end that does **not depend on the borrower** | The session's deadline of three minutes |
| **Revocation** | The owner ends the access, for any reason | `Loan.end(reason)` |

Borrowing relies on the borrower's cooperation. A lease does not. In the code, the class is called `Loan`; since it has a deadline that the owner enforces, it is a lease.

```text
        permanent                                   temporary
┌──────────────────────────┐   borrow(180 s)   ┌──────────────────┐
│ WyomingSession           │ ────────────────> │ Loan             │ <── experiment
│  connection   (owns)     │                   │  ready           │
│  deadline     (holds)    │ <──────────────── │  next_request    │
│  recovery     (performs) │      release      │  play, reconnect │
└───────────┬──────────────┘                   │  messages        │
            │              ── end(reason) ──>  └──────────────────┘
            v                    revoke
         Donkey
```

## 3. How the design evolved

The order matters, because each step answered a weakness of the one before.

### Step 1: exclusive device borrowing

The first proposal (`a42ed2d`) had a `BorrowedDevice` from an **asynchronous context manager in the task of the experiment.** Its end returned the device, "however it is reached". It did have a limit of three minutes, but as a limit **of the experiment.**

### Step 2: the independent review finds the suspended consumer

The review asked that the three minutes cover the whole ownership, **including the time in which HTTP does not accept data,** and that slow clients be tested as well as those that stop reading.

Following that requirement through showed the mistake. While a client accepts nothing, the experiment is suspended at its `yield`. A limit inside it cannot act. `send_timeout` does not help either: a client that accepts one event every nine seconds never exceeds ten.

**We could have known.** [EXP-008](experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md) had shown the same for inference: `overall_timeout` did not end a stalled run, because the provider was suspended too. We had learned it for one resource, and did not recognize it in the next.

### Step 3: leases that belong to the session

The deadline moved to the session. Claiming and releasing became synchronous, so that no cancellation can come between.

### Step 4: release is not availability

The review also asked that a released device must not become available before it has recovered, and that the recovery must not depend on the cancelled experiment. The first proposal had put the renewal of the connection into the release. Now release only ends the access, and the session does the rest.

Steps 3 and 4 were written down together in `8f699de`, before any code of the loan existed. **Testing then found one more gap of the same kind:** after a lost connection, the loan had ended, but the session still reported `connected` for a moment. A new borrower could have been accepted on a dying connection. The state now changes together with the end of the loan (`_require_recovery`).

**The review of 04.1b found the same gap once more, without a loan.** If a connection failed that nobody had borrowed, the device stayed `connected` until its tasks had ended and its socket was closed. We had tied the state to the end of the loan, and not to its real cause, the failure. It now changes in the same step in which a task of the connection fails (`_refuse_after`). **A state that others decide by must change before the first `await` of the cleanup.**

### Step 5: fencing at the write

The review of the source code (`515d474`) found that ending a loan did not stop an operation that had already passed its check and was waiting to send. Authority is now examined when an event is committed; see [section 7](#fencing-a-check-is-valid-only-at-the-moment-of-the-write).

## 4. Why not simply `asyncio.Lock`?

```python
async with lock:  # Not our code
    async for event in experiment(device):
        await send(event)  # May take as long as the client likes
```

| We need | `asyncio.Lock` |
|---|---|
| Mutual exclusion | Yes |
| Refuse at once with a reason, instead of queuing | It waits. One can ask `locked()` first, but it knows no reason |
| **End the access from outside** | No. Another task can call `release()`, because the lock does not record who holds it. But the holder is not told, goes on, and would later release the lock of somebody else |
| A deadline for *holding* | No. `asyncio.timeout` around `acquire()` limits the waiting |
| Refuse an old handle | There is no handle. Whoever has the device can use it |
| "Free, but not usable yet" | It knows two states. We need three |

The lock is not wrong, but it solves only the first line. In fact Nexus needs no lock for that: everything runs in one event loop, and code without `await` cannot be interrupted by another task. Testing and setting `self._loan` is therefore already exclusive.

```python
# devices/wyoming/session.py
def borrow(self, seconds: float) -> Loan:
    if self._loan is not None:
        raise DeviceBusyError("the device is already borrowed")
    if self._state is not DeviceState.CONNECTED:
        raise DeviceUnavailableError(f"the device is {self._state}")
    if self._capture is not None or (self._voice is not None and self._voice.busy):
        raise DeviceBusyError("the device is serving a voice request")
    ...
    # Here and not in the borrower, which may be suspended or gone by then.
    self._loan_deadline = asyncio.get_running_loop().call_later(
        seconds, self._finish_loan, loan, "timeout"
    )
    self._renew()
    return loan
```

**This holds only within one event loop.** With threads or several processes, the test and the setting would need protection of their own.

### The context manager

It guarantees the return, and only that:

```python
# devices/manager.py
@contextmanager
def borrow(self, device_id: str, seconds: float) -> Iterator[BorrowedDevice]:
    ...
    device = session.borrow(seconds)
    try:
        yield device
    finally:
        device.release()
```

It is deliberately not asynchronous. An `await` in `__aexit__` can itself be cancelled, and then the release would be incomplete. **Context manager and deadline complement each other:** the first returns the device as soon as the borrower ends, and the second when it does not.

### An interface of capabilities

An experiment gets no session, client or socket, but an object with five operations: `ready`, `next_request`, `play`, `reconnect` and `messages`. What the interface lacks, an experiment does not do by accident. And since every use goes through this object, the owner can end all of them at one point.

It is a boundary for honest code in the same process, and **not a security boundary.** Python cannot prevent access to private attributes.

## 5. Why the session stays the owner

If the connection were handed over with the loan, the borrower would have to know how to repair it and return it in good order, even if cancelled. Instead:

- **Recovery needs somebody who is still there.** The session is supervised and lives as long as Nexus.
- **Only the owner knows what is left behind,** such as a sound that still plays.
- **There is one way to reconnect,** with the same delays, for every cause.
- Conversations and experiments use the same connection code, so experiments test the real thing.

## 6. Why the deadline must not belong to the borrower

Backpressure passes through the whole chain. If the client does not read, `send()` waits, so nobody asks the generator for its next event, and none of its code runs:

```text
 client does not read
        │
        v
 HTTP send() waits ──> nobody calls anext() ──> experiment suspended at `yield`
                                                       │
                                                       ├─ its own limit: not examined
                                                       ├─ its `finally`: not reached
                                                       └─ device: still borrowed
 event loop runs on ──> session's timer fires ──> loan ends, recovery begins
```

[`suspended_deadline.py`](experiments/EXP-010/suspended_deadline.py) compares three places for a limit of 0.2 s, with a reader that is busy for 0.6 s:

| The limit is | Resource released | Reader |
|---|---|---|
| Checked by the generator | After 0.6 s, when it ran again | Undisturbed |
| `asyncio.timeout` around the `yield` | **Not yet, when the reader ended** | **`CancelledError` in its own code after 0.2 s** |
| Held by the owner | **After 0.2 s** | Undisturbed |

**The second line surprised us.** The timer does fire, because it belongs to the event loop. But `asyncio.timeout` cancels the *task* that entered it, and that is the reader's task. It strikes in foreign code, looks like a real cancellation, and leaves the generator suspended with its resource. A limit must not span a `yield`. Limits *between* two yields are fine, and experiments use them, for example while waiting for a wake word.

We considered a background task that runs the experiment and fills a queue. It would not be suspended by the client. But it would give up "one task owns the run" ([ADR 0002](../adr/0002-harness-execution-architecture.md)), and need rules for a full queue and for its own end. The timer of the session needs neither.

**The limits of a timer:** it needs a running event loop. Code that blocks the loop delays every deadline.

## 7. Cancellation, revocation and old handles

| Event | Who acts | Effect |
|---|---|---|
| The experiment ends or is **cancelled** | Borrower, through the context manager | `released` |
| The time is over | Session | `timeout` |
| The connection is lost, or contradicts the protocol | Session | `connection_lost`, `out_of_step` |
| The buffer of messages is full | Session | `too_many_messages` |
| The session ends | Session | `device_stopped` |

All of them lead to the same place, and only the reason differs. A revoked borrower is **not cancelled.** It learns of the end at its next operation, as an ordinary error:

```python
# devices/wyoming/loan.py
def _check(self) -> None:
    if self._ended is not None:
        raise LoanEndedError(self._ended)
```

**Old handles** are the danger after a revocation: a suspended experiment wakes up and still holds its object, while the device already belongs to somebody else. Two rules prevent harm:

1. An ended loan refuses every operation, for good.
2. A late `release()` ends only its own loan:

```python
# devices/wyoming/session.py
def _finish_loan(self, loan: Loan, reason: LoanEnd) -> None:
    if self._loan is loan:
        self._end_loan(reason)
        self._renew()
```

This is not new in Nexus: the lease of a conversation makes the same comparison in [conversations.py](../../src/hic_svnt_nexus/memory/conversations.py) since Milestone 02. Despite its name, that one has no deadline of its own.

### Fencing: a check is valid only at the moment of the write

The first version stopped here, and even said that a request "may still send" for a few steps of the event loop after a revocation. We took that for harmless. **The independent review did not, and it was right.** The two rules above check a handle when an operation *begins*. Between that check and the write, the operation may wait:

```text
 old request                        session                       connection
 check: valid
 waits for the send lock  . . . .
                                    new wake word, or loan ends:
                                    the old request is obsolete
 gets the lock
 writes `transcript` ─────────────────────────────────────────> closes the microphone
                                                                 of the NEW request
```

This is the general error of *checking and acting at different times.* It was not limited to loans: any request replaced by a newer one could do it on a healthy connection. A small program reproduced it for three operations before anything was changed.

The check therefore moved to the place where everything becomes serial, directly before the write:

```python
# devices/wyoming/client.py, shortened
async with asyncio.timeout(self._timeout), self._send_lock:
    if commit is not None:
        commit()  # Raises if the sender has lost its right.
    await self._client.write_event(event)  # Hands over the whole event before it waits.
```

Between `commit()` and the hand-over there is no point at which another task could run. So there are only two kinds of writes:

| | When authority is lost | Why |
|---|---|---|
| **Pending:** waiting for its turn | Refused. Nothing is sent | The device must not get anything from somebody who no longer has the right |
| **Committed:** handed to the connection | Stays. Cancelling the sender does not take it back | Bytes cannot be recalled, and half an event would destroy the protocol |

What follows from it:

- **A revocation may leave half a sound behind:** `audio-start` and some pieces are committed, and the rest with its `audio-stop` is refused. The revoked borrower does not clean up. The session does, with the `audio-stop` of the recovery boundary. Fencing is safe only because the owner recovers anyway.
- **A cancelled reply is a different case.** It still has its right, so it still sends its `audio-stop`, but only if its `audio-start` was committed. If it was not, the device knows nothing of it, and nothing has to be ended.
- **A wake word may overtake a reply that has not begun.** That used to be a contradiction that cost the connection. Now the reply is given up, and the new request is served.

`asyncio.Lock` is not at fault. It guarantees that writes do not mix, and says nothing about whether a write is still wanted. **Mutual exclusion orders the writes; fencing decides which of them may still happen.**

## 8. Released does not mean available

```text
                     borrow
   ┌──────────────┐ ───────> ┌──────────────┐
   │  AVAILABLE   │          │   BORROWED   │
   └──────────────┘          └──────┬───────┘
          ^                         │ release, timeout, loss ...
          │ boundary passed         v
          │                  ┌──────────────┐
          └───────────────── │  RECOVERING  │ ──┐ attempt failed:
                             └──────────────┘ <─┘ again, after a delay
                              refuses everyone
```

*A simplification. In the code, the states are `connected` with or without a loan, and `reconnecting` or `error`. While borrowed, the connection is renewed as well.*

Release is a decision, and takes no time. Availability is a fact about the outside world, and must be established. The session renews the connection, sends one `audio-stop`, and waits until nothing old arrives any more ([the recovery boundary](../specifications/milestone-04-voice.md#the-recovery-boundary)).

**Measured on the Donkey:** without this boundary, the acknowledgement of a lost sound arrived 2.62 s into the next sound of 3 s. With it, the next sounds were acknowledged correctly. If a sound of 6 s was playing, the recovery took about 6 s ([EXP-010](experiments/EXP-010-Device-Audio.md)).

## 9. Graceful cleanup and forced termination

| | Loan | Device |
|---|---|---|
| **Graceful:** the experiment ends, or Nexus stops | Released by `finally`, or ended by the session | Recovered by the session, if Nexus goes on |
| **Forced:** `SIGKILL`, a crash, power failure | **No code runs.** The loan disappears with the memory | Goes on playing, and knows nothing of it |

No cleanup can be promised for the second case. The design therefore does not need it: a loan is never stored, so it cannot be left behind, and **the next loan assumes nothing about the state of the device.** On the Donkey, **the script of the Lab** was killed during a tone of 10 s and started again. It waited for the end of the old tone, and the next one was acknowledged normally.

**The same with a complete Nexus** (04.1b): its process was killed during a tone of 15 s that the Lab page had started. After the next start, two old acknowledgements arrived, 12.2 s after the question of the boundary, and the next sound was acknowledged normally. These are two separate experiments with two different programs ([EXP-010, parts D and F](experiments/EXP-010-Device-Audio.md)).

The end of a process also proves nothing: after `SIGTERM`, the exit status was the same whether a task had cleaned up or not.

## 10. The tests

In [`test_device_loan.py`](../../tests/integration/test_device_loan.py), unless noted. They use real sockets and a simulated device.

| Claim | Test |
|---|---|
| Exclusive, and refused at once | `test_borrower_gets_a_renewed_connection_and_all_requests`, `test_device_that_is_serving_a_request_is_not_lent` |
| **The deadline holds although the borrower does nothing,** and an old handle has no power over a later loan | `test_deadline_ends_the_loan_while_its_borrower_does_nothing` |
| **The same for an experiment whose reader stops, or is slow** | `test_deadline_holds_for_a_consumer_that` in [`test_device_lab.py`](../../tests/integration/test_device_lab.py) |
| Revocation during a sound; the recovery waits for its end | `test_deadline_interrupts_a_sound_and_the_recovery_waits_for_its_end` |
| **Recovery without the borrower,** also after failed attempts | `test_recovery_goes_on_after_failed_attempts_without_the_borrower` |
| **A request that is superseded while it waits to send, sends nothing** | `test_request_superseded_while_waiting_to_send_sends_nothing` in [`test_device_voice.py`](../../tests/integration/test_device_voice.py) |
| **The same after a revocation** | `test_revocation_stops_what_waits_to_be_sent`, `test_revocation_stops_a_sound_that_waits_to_be_sent` |
| Committed audio stays, and the boundary ends it | `test_committed_audio_stays_and_the_boundary_ends_it` |
| Loss and contradiction end the loan | `test_lost_connection_ends_the_loan`, `test_contradiction_ends_the_loan_as_out_of_step` |
| Released on errors and cancellation | `test_manager_releases_whatever_happens` |
| Nothing changes for a device that is not lent | `test_without_voice_the_device_gets_the_same_messages_as_before` |

The tests of fencing hold the send lock on purpose, so the order of events is fixed and does not depend on timing. Removing each check made at least one of them fail.

In these tests, the slow reader is simulated by not asking for events. **With real HTTP connections** (04.1b), in [`test_lab_api.py`](../../tests/integration/test_lab_api.py):

| Claim | Test |
|---|---|
| **The deadline holds for a client that reads slowly,** and never exceeds `send_timeout` | `test_deadline_holds_for_a_client_that_reads_slowly` |
| A client that stops reading loses the device | `test_client_that_stops_reading_loses_the_device` |
| Released, although the experiment never began and could not clean up | `test_cancellation_between_the_claim_and_the_first_event` |
| Refused before the status is sent, also while recovering | `test_busy_and_recovering_devices_are_refused` |
| Refused while a failed connection is still being cleaned up | `test_device_is_refused_while_a_failed_connection_is_cleaned_up` |

## 11. Where these ideas come from

**Established patterns.** None of this was invented here:

| Pattern | Origin or known form | Verified for this note |
|---|---|---|
| Mutual exclusion, context manager | Python's `asyncio.Lock`, `contextlib` | Yes: the documentation string and `release()` of the installed `asyncio.Lock` |
| Lease: access with a time limit, so that a failed holder does not block others | [Gray and Cheriton, 1989](https://dblp1.uni-trier.de/rec/conf/sosp/GrayC89.html), for distributed file caches | Existence and basic definition, from search results. **The paper was not read** |
| Refusing the holder of an expired lease who wakes up later (*fencing*) | [Kleppmann, 2016](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html) | From search excerpts. **The article was not read** |
| Access through an object that offers only what is allowed (*capability*) | Known from operating systems and object-oriented security | No; general knowledge |

Kleppmann's paused client is our suspended generator. His remedy is a growing number that the resource checks **with each write.** Within one process, no number is needed: the object itself is compared. But we first overlooked the second half of the remedy, that the check belongs to the write.

**Decisions of Nexus** ([ADR 0007](../adr/0007-lending-devices-to-experiments.md)): the session as the lender, refusal instead of a queue, synchronous claim and release, no extension of a lease, three minutes, the end of the loan after a lost connection, and the recovery boundary, which exists because of this device.

**Course and book:** no lesson or chapter about leases or shared devices is known to us, and none was found in what was read. The chapter on state and the one on concurrent tools of *Claude Code From Source* were read for Milestone 02; the latter is about tools within one run. **A connection is unverified,** and nothing here is attributed to either source.

## 12. Other shared resources in an agent harness

**These are ideas and not plans.** Nothing of this is specified, and each case would need its own design:

| Resource | What would carry over | What would differ |
|---|---|---|
| A sandbox or browser used by a tool | Lease with a deadline, and cleaning before the next user | "Recovery" may mean creating a new one |
| A place at an inference service | Refusal instead of a hidden queue; exists today as admission | A model needs no recovery that we know of; whether an abandoned answer is still being computed is the service's matter |
| A microphone or camera | Exclusive, visible, revocable | Permission of a person, and not only a free device |
| A workspace edited by several agents | Old handles must not write | Several processes would need a real fencing number |

**We build no general framework for leases.** There is one device type and one kind of borrower. The conversation lease looks similar but needs neither a deadline nor a recovery, so a common abstraction would hide the differences that matter. The questions carry over, and not the class.

## 13. Questions for the next shared resource

1. Who owns it **permanently**, and is still there when everybody else has gone?
2. Can its user be suspended? By whom, and for how long?
3. Who holds the clock, and does it run then?
4. What can somebody do with an old handle, and with an operation that **had already begun?** Where is the last point at which it can be refused?
5. What does the resource remember about its last user?
6. How do we **know** that it is usable again?
7. What if no cleanup runs at all?
