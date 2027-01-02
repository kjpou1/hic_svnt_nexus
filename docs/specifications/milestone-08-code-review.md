# Milestone 08: independent code review

**Status:** **both independent reviews are complete. The second, of `6a4b1bd..2280440`, had no new blocking findings on 2027-01-01, and the corrections and the new test are accepted.** [One clarification](#findings-of-this-review) is recorded. The review is closed. The sections from [The corrections](#the-corrections) to [Where to look](#where-to-look) were written before it by Claude, who also wrote the code, **so they are no review.**

| Review | Range | Result |
|---|---|---|
| **Independent review, by Kenneth,** 2027-01-01 | `970c744` to `6a4b1bd` | Architecture accepted in principle. Eight findings |
| **Independent review of the corrections,** 2027-01-01 | `6a4b1bd` to `2280440` | **No new blocking findings. Accepted.** One clarification |

```bash
git diff 6a4b1bd 2280440 -- src frontend tests config
```

| Commit | Content |
|---|---|
| `74df1bd` | Corrections of the eight findings |
| `9f42f76` | The approval for the voice, and the answer for times that a clock change skips |
| `2280440` | One test for the router of the voice. No application code |

## The corrections

| # | Finding | Verdict | Correction | Test |
|---|---|---|---|---|
| **1** | Withdrawing a permission during connection, discovery or comparison may not prevent the call | **Confirmed** | `may_call` is asked in [`BoundTransport`](../../src/hic_svnt_nexus/integrations/mcp/transport.py#L112), right before the request leaves. The Lab passes none | `test_a_permission_that_is_withdrawn_during_a_call_prevents_it`, at each step, for agent and Lab |
| **2** | A key repeated as the name of a tool is not noticed | **Confirmed** | [`find_defect`](../../src/hic_svnt_nexus/integrations/mcp/schemas.py#L35) looks at the name first | `test_a_key_as_the_name_of_a_tool_is_not_shown` |
| **3** | The words of a server decide what the voice may use | **Confirmed** | [An approval of its own](#the-permission-for-the-voice) | See below |
| **4** | Permissions from before they had an effect become active | **Confirmed** | [`permitted`](../../src/hic_svnt_nexus/core/mcp_administration.py#L388) demands `active`, which only a new permission writes | `test_a_permission_from_before_it_had_an_effect_needs_a_new_one` |
| **5** | Calls after a cancelled one are not recorded. `result_sent_to` names a call that never reached the model | **Both confirmed** | [`_note_not_begun`](../../src/hic_svnt_nexus/harness/loop.py#L277) and [`_note`](../../src/hic_svnt_nexus/harness/loop.py#L269) | `test_cancelling_a_run_records_the_calls_that_did_not_begin`, `test_a_result_that_no_model_got_is_not_recorded_as_sent` |
| **6** | Instructions are still in the code, and later rounds have the fingerprint of the first | **Confirmed, and corrected in part** | Nine texts moved to [`after-tools/`](../../src/hic_svnt_nexus/prompts/README.md), unchanged. Later rounds are `<name>.after_tools`. **Other short sentences stay in the code,** by decision of Kenneth | `test_each_round_says_which_prompt_it_had` |
| **7** | Wrong differences when the clocks change | **Confirmed** | [`_find_nearest`](../../src/hic_svnt_nexus/skills/datetime/calculation.py#L146) compares real moments. [`_find_skipped`](../../src/hic_svnt_nexus/skills/datetime/calculation.py#L164) names a time that does not exist | `test_times_when_the_clocks_change`, `test_a_time_that_the_clocks_jump_over` |
| **8** | Activity does not show several calls | Known | None. [R2 of Milestone 09](../roadmap.md#requirements-transferred-from-milestone-08) | |

## The permission for the voice

| Condition of Kenneth | Where it holds | Noticed by a test if it is removed |
|---|---|---|
| Off by default | `voice: bool = False` in the API and [`permit`](../../src/hic_svnt_nexus/core/mcp_administration.py#L540), an empty list in the file | Yes |
| Ends with the permission for agents | `permit` keeps only names that are still permitted. `permitted` demands both | Yes |
| Ends with a changed definition | The fingerprint. Permitting the changed one does not bring it back. [If the definition itself returns](#findings-of-this-review), the approval does too | Yes, without the return |
| Checked right before the call | `may_call` carries `by_voice` to the transport | Yes |
| Web search only | When approving, in `permit`, and again in [`_offer_voice_tools`](../../src/hic_svnt_nexus/core/runtime.py#L291) | Yes, both |
| Chat needs only the permission for agents | `offer()` without `by_voice` | Yes |

**How this was checked:** 21 protections were removed or reversed one at a time in a copy, and 280 tests ran each time. **20 changes made a test fail, and one did not:** see the first point below.

## Where to look

**Found while preparing:**

1. **A missing test, no known defect.** If the router of the voice were told that tools exist because the *chat* has some, no test would fail ([`has_tools`](../../src/hic_svnt_nexus/core/runtime.py#L205)). The code was right, and was not changed. A mistake there would change how a request is routed, and would permit nothing. **Corrected on 2027-01-01, as asked by Kenneth:** `test_the_router_of_the_voice_ignores_tools_that_only_the_chat_has` fails if that mistake is made.

**Questions worth an own judgment:**

2. **A person who edits `mcp.toml` can write `active`, `voice` and a fingerprint by hand.** The file is trusted, as it is for addresses. Is that intended?
3. **Whether a tool counts as web search still depends on the words of its server** (`can_search_web`). It limits what can be approved, and permits nothing. A tool that calls itself a search can be approved for the voice by a person who believes it.
4. **The last check sits in the transport,** and recognizes a call by the content of the request. Is there another way for a call to leave?
5. **A refusal looks like a failed connection inside the library,** and is translated back by `call_refused`. Is that clear enough?
6. **After the update, web search is off** until a person permits it again. That is the intended effect of finding 4.

## Findings of this review

**Reported by Kenneth on 2027-01-01. The review was static,** and read the code that was pushed to GitHub. No tests were run for it.

- **No new blocking findings.**
- **Accepted:** the corrections, and `test_the_router_of_the_voice_ignores_tools_that_only_the_chat_has`.
- **The transfers to Milestone 09 stay as they are.**
- **The remote branch was verified at `a3fc083`.** Everything after `2280440` is documentation and evaluation results.

### Clarification: a definition that returns

**A permission belongs to one definition of a tool, by its fingerprint. It is no permission for the name of the tool.** Not blocking, and **accepted as it is. No task follows from it.**

| What happens | Effect on the permissions |
|---|---|
| The definition changes | The tool is not offered and not called. The saved permission stays in `mcp.toml`, with the old fingerprint |
| **The approved definition returns, and nobody has changed the permission meanwhile** | **The original permission may be effective again, without asking anybody.** So may the approval for the voice |
| A person permits the changed definition | Its fingerprint replaces the old one, and the approval for the voice ends. The return of the old definition then brings nothing back |
| A person withdraws the permission | It is gone, whatever the definition does |

*The rows were read in [`permitted`](../../src/hic_svnt_nexus/core/mcp_administration.py#L388) and [`permit`](../../src/hic_svnt_nexus/core/mcp_administration.py#L540). No test covers the return of a definition.*
