# Development workflow

How a change comes into Nexus. The binding rules for people and coding agents are in [AGENTS.md](../AGENTS.md); this is the overview.

## Who does what

Nexus is developed by a person with AI assistants.

| | |
|---|---|
| **Kenneth Pouncey** | Decides direction, scope, architecture and priorities, reviews, and accepts or refuses each result |
| **AI assistants** | Research, propose, implement, test, review and document |

Commits that an assistant helped to write say so in their last lines.

## From an idea to `main`

1. **Requirement.** What is needed, and how will somebody see that it works? Larger work begins with a [specification](specifications/).
2. **Proposal.** Affected parts, alternatives and risks. Decisions with lasting consequences become an [ADR](adr/).
3. **Approval** by Kenneth.
4. **Implementation** on a branch of its own, in checkpoints that can be reviewed one by one.
5. **Checks.** Static checks and affected tests while working, and the complete tests before a merge. See [Testing and evaluation](testing-and-evaluation.md).
6. **Review.** The findings and their corrections are recorded, as for [Milestone 08](specifications/milestone-08-code-review.md).
7. **Acceptance and merge.** A milestone ends with a [handoff](handoffs/), which names what is missing too.

**What is postponed goes into the [register](roadmap/deferred-work.md),** so that it is neither forgotten nor mistaken for finished work.

## Parallel work

Use one worktree for each branch, with its own `.venv`, and its own copies of the private files `config/nexus.toml`, `config/mcp.toml`, `.env` and the voices in `assets/`:

```bash
git worktree add ../hic_svnt_nexus-my-topic -b feature/my-topic main
```

- Only one Nexus at a time can use the same port and the same device.
- **Each worktree gets a [workspace](configuration.md#workspaces) of its own** at its first start, and a second Nexus in the same one is refused. Do not copy `.nexus-workspace.json`. **A Nexus from before 2027-01-01 notices neither.**
- `git worktree remove` also deletes ignored files, such as `.env` and `data/`. Save what you need first. The workspace stays, and Nexus never deletes it: what it stored does not expire any more if no Nexus uses it.

## Where things are recorded

| | |
|---|---|
| What should be built, and was it accepted? | [Specifications](specifications/) |
| Why was it decided this way? | [ADRs](adr/) |
| What was measured? | [Experiments](learning/experiments/) |
| What did we learn? | [Teachable Moments](learning/), and the [study record](learning/agent-harness-engineering.md) |
| How does it work today? | [Architecture](architecture.md) |
| What comes next, and what waits? | [Roadmap](roadmap.md), [register](roadmap/deferred-work.md) |
