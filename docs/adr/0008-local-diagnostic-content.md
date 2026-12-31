# ADR 0008: local storage of what was said, for diagnosis

Status: approved in principle by Kenneth Pouncey, 2026-12-28, with ten clarifications that are included here. It is implemented. An independent source-code review found storage, settings and clearing sound and two defects, and a second one of the history in Activity two more. All four are corrected. The design is [Persistent Voice Diagnostics](../specifications/voice-diagnostics.md). In the discussion, this was called ADR 0007, a number that was already in use.

**Extended on 2026-12-31:** the same store may also hold model calls, with a switch of its own. See [ADR 0013](0013-inference-observability-and-diagnostics.md). Since the same day, known credentials are removed from stored turns too, [with its limits](0013-inference-observability-and-diagnostics.md#how-checkpoint-2-does-it).

## Context

[ADR 0006](0006-optional-export-to-langsmith.md) decided that Nexus records how a request was processed, and never what was said. For voice, this is not enough. "Not accepted" cannot be judged without the words that Whisper has understood, and a failure is often noticed hours later.

## Decision

1. **Nexus may store transcripts and replies of voice turns on this computer, if somebody has turned this on.** It is an engineering tool for explaining failures afterwards while Nexus is developed. It is off by default, separate from permitting voice itself, and visible in Settings and Activity while it is on.
2. **The rule of ADR 0006 stays unchanged for everything else:** the log, request records, saved results and LangSmith. Content has its own type, its own directory and its own API, so no exporter could reach it.
3. **It is limited by time first,** 24 hours by default, and by size second.
4. **Never audio.**
5. **Off means off at once.** Neither a running turn nor a record that waits for the disk is stored after that. The same holds for clearing, so nothing that was deleted can come back.
6. **Diagnosis may fail, a conversation may not.** A turn never waits for the store, and losses are counted.

## Consequences

- Whoever can use this account, or read its backups, can read what was said within the retention, and in backups for longer.
- Other people in the room are recorded too, as text. Whoever turns it on is responsible for telling them.
- Activity can copy a turn to the clipboard, by a click only. Such a copy does not expire, and Nexus cannot delete it. The buttons say whether it contains what was said.
- There are two places with facts about a turn. The identifier of the turn joins them.

- Time Machine copies the folder unless it is excluded, and Nexus cannot delete such copies. Nexus does not change the configuration of backups; the [instructions](../specifications/voice-diagnostics.md#backups) are for whoever turns this on.

## Alternatives

- **Adding text to the request records:** one file for everything, but then every reader and exporter would have to filter it. ADR 0006 rejected this for good reasons.
- **Only the Live Voice Trace:** nothing on the disk, but somebody has to expect the failure.
- **SQLite:** better for months of history, and not needed for one day.
- **Storing only failed turns:** less content, but a wrong answer counts as a success.
