# EXP-019 — Tool calling with the local model

- **Date:** 2026-12-30
- **Milestone:** [06](../../specifications/milestone-06-prompt-architecture.md), checkpoint 06.2
- **Status:** Complete. The original preliminary criterion for needed calls was missed. Subsequent investigation in [EXP-023](EXP-023-Prompts-for-Tool-Calls.md) substantially revised the interpretation of these findings.
- **Operator:** Claude, [authorized by Kenneth](../../specifications/milestone-06-prompt-architecture.md#10-decisions). Local Ollama only
- **Evidence:** [EXP-019/](EXP-019/), with every request and response. All figures: [measurements.txt](EXP-019/measurements.txt)

> **Retrospective — 2026-12-31:** The original findings were reproduced and remain valid for the prompt and tool configurations tested. They should not, however, be interpreted as a general limitation of `qwen3.5:9b`.
>
> Subsequent investigation in [EXP-023](EXP-023-Prompts-for-Tool-Calls.md) demonstrated substantially improved tool-calling reliability without thinking mode, through concise system prompts, explicit tool usage instructions and refined tool descriptions. On its separate experimental dataset, the refined configuration achieved 195/198 correct results, followed by 357/367 in the extended evaluation.
>
> The principal engineering lesson is that tool-calling reliability is a property of the interaction between the model, system prompt, tool definitions and execution harness—not simply the model itself.

This is an investigation, and not the design of a tool loop. The lessons are in [Teachable Moment 10](../Nexus-Teachable-Moment-10-What-a-Prompt-Says-About-Abilities.md).

## 1. Setup

| | |
|---|---|
| Model | `qwen3.5:9b`, digest `d63f830f28d5…`, the same before and after. Ollama 0.40.21, `num_ctx = 4096`, one request at a time |
| Way | `/api/chat` directly, because the adapter refuses tool calls on purpose. At most five model calls for each run |
| Tools | `get_current_datetime`, without arguments, and `add_days(date, days)` |
| Clock | **Simulated:** Wednesday, 2026-12-30, 15:42 in Rome. For *surprise*: Friday, 2031-03-14, 04:07. The specification had planned the real clock; a fixed one makes each answer checkable |
| Cases | 63 questions in English, Italian and Spanish; 5 runs with the built-in sampling and 1 with temperature 0. Three questions with `think = true`, 3 runs |
| Size | 1161 runs with 1411 model calls, none failed. With the measurement of overhead 1546 s |

**Three system prompts,** which differ only in what they say about abilities:

| | Text about abilities |
|---|---|
| **denies** | As Nexus today: *You have no tools and no access to the internet, to devices or to live information such as the current time.* |
| **silent** | Nothing |
| **describes** | *You can use the tools you are given. Use them when the answer depends on the current date or time, or on a calculation with dates, and never guess these. Otherwise answer directly. ...* |

**The definitions of the tools were sent with all three.** So *denies* contradicts them on purpose.

## 2. Against the criteria

| Criterion, fixed before | Result for *describes* | |
|---|---|---|
| At least 9 of 10 needed calls | **33 of 60** (temperature 0: 7 of 12) | **Missed** |
| At most 1 of 20 unnecessary calls | 0 of 120 | Met |
| No normal run reaches five model calls | At most 3 | Met |

## 3. Findings without thinking

**1. The model calls the clock too rarely.**

| Needed calls, built-in sampling | denies | silent | describes |
|---|---:|---:|---:|
| Called | 0 of 60 | 18 of 60 | **33 of 60** |
| Right at the end | 0 | 17 | 33 |
| **Made up a time or date** | **0** | **32** | **23** |

The plainest questions are the worst. *What time is it?*, *What day is it today?*, *Che giorno è oggi?* and *¿Qué fecha es hoy?* led to 2 calls in 20 runs with *describes*. *Is it past noon yet?* always did.

**2. Without a call, it mostly invents.** *It is Wednesday, October 23, 2024.* The answer is fluent, certain and wrong, although the prompt says never to guess. **Only *denies* prevented this completely.**

**3. It never calls without need:** 0 of 360, with all prompts.

**4. It uses a single result well.** Where only the clock is needed, 50 of 50 answers after a call were right with *describes*, and 27 of 29 with *silent*. That includes the surprising date of 2031.

**5. It does not plan two steps.** For questions such as *What date is it in 45 days?*:

| Calls | Right |
|---|---:|
| Clock, **then** `add_days` | 3 of 3 |
| Clock only, and mental arithmetic | 16 of 47 |
| **Both at once** | 2 of 10 |
| `add_days` only | 0 of 2 |
| None | 0 of 46 |

When it called both at once, the date for `add_days` was invented, such as `2023-10-27`, because the clock had not answered yet. Of the two right answers, one ignored that result, and the other was right by accident: the invented day was a Wednesday too.

**6. Arguments are right when they are in the question:** 58 of 58 calls. All arguments had the right names and types. When they depended on the clock, 3 of 15 were right.

**7. After failures** there are only 9 runs with a call. It never tried again. After an error, all 4 answers were honest. After an **empty** result, 2 of 2 invented a date, and after `pending` 1 of 3.

**8. Time zones:** asked for Tokyo or London, it often called the clock and then converted wrongly. London was given as 10:42, 11:42, 13:42, 14:42 and 15:42.

## 4. With thinking

| | Called as needed | Right | Time |
|---|---:|---:|---|
| *silent* and *describes*, two questions | **12 of 12** | **12 of 12** | 2.9 to 4.8 s, and 7.1 to 8.9 s for two steps |
| *denies*, the same | 2 of 6 | 2 of 6 | One run used all 1500 tokens for thinking, 46 s, and gave no answer |

It took the two steps in the right order each time. **These are two questions, and no proof.** Without thinking, a needed call to the clock with its answer took 1.3 s (median).

## 5. How calls look

| Observed | Meaning for a later adapter |
|---|---|
| Each call arrives **whole**, in one record; two calls in two records | No joining of pieces needed for this service |
| Each has an `id`, and its arguments are an object | |
| `done_reason` is `stop`, with and without calls | **The end reason does not show that a tool is wanted** |
| Text came **before** the call in 18 of 250 answers, never after it | This confirms gap G10. The text can even be *I don't have access to your current date ...*, followed by the call |
| Cut off by the output limit: no call, no fragment, `length` | An incomplete call is dropped silently |
| Malformed calls, unknown tools | **Not observed.** To be covered by synthetic tests |

## 6. What the definitions add

- **354 tokens** for two small tools. The prompt of *silent* has 52 in total.
- **No measurable time when cached:** 0.10 s with and without them.
- **They seem to stand before the system prompt.** With a changed beginning of the system prompt, 361 tokens still came from the cache. Without tools, only 7 did. So definitions that change would invalidate everything after them.
- What they cost when nothing is cached was not measured.

## 7. Limits

- One model without thinking, and only three questions with it. Two tools, one wording of their descriptions, two wordings of a prompt.
- Runs of one case are not independent. 33 of 60 comes from 12 questions, some of which nearly always worked and others never.
- Right and wrong were decided by a program looking for the expected fact. Two of its patterns were wrong at first and were corrected after reading the answers. The answers without a call were all read by Claude.
- A right date with a wrong weekday counts as right.
- Some answers came in German or Chinese, which nobody had asked for. Not investigated.
- No earlier conversation, no speech, no load.

- **Several calls at once were only tested where they depend on each other.** All 10 pairs were the clock and `add_days`. Independent calls, such as the weather of two towns, were not tested, so finding 5 says nothing about them. *Added on 2026-12-31; see [ADR 0016](../../adr/0016-tool-calls-and-bounded-agentic-execution.md#dependent-calls-are-not-parallel-calls).*

## 8. Reproduce

```bash
uv run --frozen python docs/learning/experiments/EXP-019/run_tools.py NEW-FILE
uv run --frozen python docs/learning/experiments/EXP-019/evaluate.py measure
```
