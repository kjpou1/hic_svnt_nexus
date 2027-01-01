# How we test prompts, tools and context

- **Date:** 2027-01-01
- **Describes:** [EXP-023](experiments/EXP-023-Prompts-for-Tool-Calls.md) and [EXP-024](experiments/EXP-024-Faster-and-Better-Search-Answers.md), with the later tests for the voice. Written from the saved scripts and answers, and the figures of EXP-023 were counted again
- **For:** repeating these experiments, and testing the next prompt, model or tool in the same way
- **Not new:** no experiment was run and no framework was built for this document

**In one sentence:** change one thing, ask the real model the same questions several times, let a script judge, read every mistake, and keep only what helps without breaking something else.

**It is more than prompt wording.** We also changed tool descriptions, what a tool does, sampling, how results are written, how much of them the model sees, and where an instruction stands. That is closer to *context engineering*.

```mermaid
flowchart TD
    A["Question dataset"] --> B["Prompt variant"]
    B --> C["Real local Ollama model"]
    C --> D["Requested tool call"]
    D --> E["Simulated or recorded tool result"]
    E --> F["Real local Ollama model"]
    F --> G["Final answer"]
    G --> H["Evaluate accuracy and latency"]
    H --> I["Inspect failures"]
    I --> J["Refine prompt"]
    J --> B
```

## 1. Comparing prompts

66 questions, three runs each, four simulated tools, no router. **Only the first decision counts here,** so this stops at *Requested tool call* in the drawing.

![Right first decisions of qwen3.5:9b, of 198: short prompt and strict tool descriptions 195, short prompt alone 190, choice from a fixed list 186, Kenneth's prompt with date and strict descriptions 163, long rules with strict descriptions 158, Kenneth's prompt with more sections 150, original long rules 150](images/milestone-08-prompt-comparison.png)

*"Your prompt" in the picture is the one that Kenneth wrote.*

| Also tried | Right | Kept? |
|---|---:|---|
| The long rules with nine examples | 155 of 198 | No |
| Kenneth's prompt with today's date, without strict descriptions | 140 of 198 | No |
| Thinking, one run each | 60 of 66 | No |
| Qwen's own instruction for tools kept, removed or replaced, with two prompts | 137 to 154 of 198 | No. The idea was wrong, and our provider stayed as it was |

For the last row, Ollama wrote the real prompt, one line of it was changed, and the result was sent as raw text.

## 2. Five rounds on the whole path

Now three tools, a simulated result, and an answer that has to use it. **Each round came from reading the mistakes of the one before.**

| Round | Change | Development, of 177 | Held out, of 150 | Special, of 40 | What we saw |
|---|---|---:|---:|---:|---|
| 1 | Short checklist, strict descriptions | 164 | 130 | – | Right tool in 176, but wrong sums with dates and times |
| 2 | The clock calculates | 166 | – | – | All 9 sums with days right |
| **3** | Temperature 0.2, no presence penalty, plain sentences from the clock | **173** | **144** | 25 | The best so far, but without sources |
| 4 | Rules for failures, privacy and foreign text | 170 | – | 30 | Better with failed searches. Sources still missing |
| 5 | Reminders next to the question and the result | 158 | 129 | 39 | Sources work. **Translations break** |
| **Final** | Round 3, the rules of 4, and only the reminder after the result of 5 | **173** | **144** | **40** | Chosen |

**How the final one was chosen:** it is as good as round 3 on both sets of ordinary questions, and right in all special cases, where round 3 had 25 of 40. Parts that broke something were left out, even if they helped elsewhere.

## 3. Questions and results

![The final version: 357 of 367 complete runs right, which is 97.3 %. Development questions 173 of 177, previously unseen questions 144 of 150, failure, privacy, injection and sources 40 of 40](images/milestone-08-final-results.png)

Nine of the ten failures are short follow-ups: *And now?*, *What about now?* and *And in English?*

| Set of EXP-023 | Questions | Runs each | Used for |
|---|---:|---:|---|
| First decision | 66: 42 from EXP-019 and the first test, and 24 new | 3 | Comparing prompts |
| Development | 59, many from the set above | 3 | Finding and fixing mistakes |
| Held out | 50 | 3 | Checking on questions that were not used for a change |
| Special cases | 8: failed search, hidden instruction, private details, source | 5 | Behaviour that must not go wrong |

All are in English, Italian and Spanish, and most in one of them only. Claude wrote nearly all.

**"Previously unseen" needs a remark.** The held-out questions were written before round 1. But rounds 1, 3 and 5 were tried on them, with the mistakes shown, *before* the final version was put together. **So the 144 of round 3 is the clean figure,** and the same 144 of the final version is a confirmation, not a fresh test. These questions are used up now.

### EXP-024: recorded pages

| | |
|---|---|
| Recorded | 13 real searches, made once with Kenneth's permission: [EXP-022/page/](experiments/EXP-022/page/), the files from 23:21 on |
| Used here | **9 of them.** The others are the time in Tokyo, and the same beaches at three other search depths |
| Questions | 31: 14 to design the passages, and 17 more, written before the tuning. Both sets then took part in every comparison, so neither is held out |
| Voice | 29 of the 31, without French, as it is no language of the voice. To find the wording: 39 questions that need a search and 20 that do not, three runs each, for three wordings: 531 questions |

**Why recordings:** the pages stay the same while the prompt changes, and no search is paid for. **What they cannot show:** whether the model *asks* a good question, because the recorded page comes back whatever it asks.

## 4. Simulated and recorded tools

| Kind | Where | Good for | Blind for |
|---|---|---|---|
| **Nothing executed** | EXP-023, part 1 | Which tool is chosen | Everything after that |
| **Simulated, one sentence** | EXP-023, parts 2 to 4. A fixed clock: 30 December 2026, 15:42 | Arguments, and the use of the result. Invented facts show whether the model really read it | Long and messy pages |
| **Simulated, long** | EXP-023, part 5: eight pages, the answer on page 1, 4 or 8 | Showed that we cut off the answer | Real pages |
| **Recorded** | EXP-023, part 6, and EXP-024 | Real pages, dates and languages | A changed page or a failing server |

## 5. Settings of the model

| | EXP-023, parts 1 and 2 | Later |
|---|---|---|
| Model | `qwen3.5:9b`, digest `d63f830f28d5…`, Ollama 0.40.21 | The same, and `4b` and `2b` as routers |
| Way | `/api/chat` directly | Through Nexus: router, loop and provider |
| Window | `num_ctx = 4096` | The same |
| Sampling | The defaults of the model until round 2: temperature 1, `presence_penalty` 1.5. From round 3 on 0.2 and 0 | 0.2 and 0 for runs with tools |
| Longest answer | 200 tokens in part 1, 400 in part 2 | As set in Nexus. 120 for the voice |
| Thinking | Off, except for one variant | Off |

**The model got no seed.** Only the order of the questions is fixed, in EXP-023. So a repetition gives similar numbers and not the same ones. At temperature 0.2, three runs of a question are also hardly independent: 150 runs are not 150 pieces of evidence.

## 6. Scoring

A script judges, with fixed rules and without another model.

| Level | Right means |
|---|---|
| First decision | The needed tool is called, or none if none is needed. A date that stands in the prompt counts without a call |
| Whole path, EXP-023 | **All three:** the right tools and no others, the right arguments, and the expected words in the answer |
| Recorded pages, EXP-024 | An expected name, number or date is in the answer. Counted apart: searched or not, language, source, length, symbols |
| Router | The right skill, and the right number and unit |

**Limits of this scoring:**

- **It finds words, not truth.** It missed right answers that were said differently, and could accept a wrong one that holds the word.
- **Some figures of EXP-024 were corrected by hand** after reading, such as 50 to 53 of 58 for the voice. The experiment says where. Claude wrote the questions, the rules and the corrections, so nobody independent has checked them.
- The language is guessed from a few common words, and was wrong for short answers.

## 7. Reading the mistakes

**The most useful step.** Each run prints its wrong answers with the questions. In part 2 of EXP-023 the script also says whether the tool, the arguments or the answer was wrong. Looking back, the mistakes fall into these groups:

| Group | Example | Led to |
|---|---|---|
| Wrong tool, or none | The model answers *I do not know the time* | The sentence that it repeated was removed |
| Wrong arguments or sums | A wrong date in 45 days | The clock calculates |
| Right result, badly used | Changed numbers | Calmer sampling |
| The answer never reached the model | The next strike was cut off | Passages instead of beginnings |
| A rule in the wrong place | No source, or no search by the voice | The rule moved |
| **The check is wrong** | A right date in another format | The check is corrected, and **the old answers are counted again** |

## 8. Measuring time

- **Measured:** the whole run, the first word, and what Ollama reports about loading, reading and writing. Given as the median, and in EXP-024 often with the slowest.
- **Ollama reuses a prompt that it has just read,** so a repeated question looks much too fast. For the whole path in EXP-024, every run got slightly changed pages.
- Before EXP-023 measures, one question loads the model.
- **Not included:** Tavily, about 1.4 s, and speech recognition and synthesis.
- **Weak points:** one computer, which was also in use for other things. Times vary by about 15 %, and more if something else is running. Small differences mean nothing.

## 9. What is kept

**Everything that is needed is in the repository since 2027-01-01.** Before, several helpers were only in a temporary folder.

| | Scripts | Questions | Results |
|---|---|---|---|
| EXP-023, part 1 | [part-1-scripts.txt](experiments/EXP-023/part-1-scripts.txt) | In the scripts | Every answer, `part-1-*.jsonl` |
| EXP-023, part 2 | [part-2-scripts.txt](experiments/EXP-023/part-2-scripts.txt) | `cases.py` in it | Every answer, [part-2-rounds.jsonl](experiments/EXP-023/part-2-rounds.jsonl) |
| EXP-023, parts 3 to 6 | `part-3-router.txt`, `part-*-script.txt`, and [helpers.txt](experiments/EXP-023/helpers.txt) | In the scripts | The printed output |
| EXP-024 | [scripts.txt](experiments/EXP-024/scripts.txt) and [helpers.txt](experiments/EXP-024/helpers.txt) | `bench.py`, `more.py` and `voicefirst.py` in them | The printed output, `part-*.txt`, and every answer of [part 2](experiments/EXP-024/part-2-answers.json) |
| Recorded pages | – | – | [EXP-022/page/](experiments/EXP-022/page/) |

| Also kept | What it is |
|---|---|
| [tools.json](experiments/EXP-023/tools.json) | The descriptions of Tavily's tools, as the Lab found them on 2026-12-31. For both experiments |
| [nexus.toml](experiments/EXP-023/nexus.toml), and for the smaller routers [4b](experiments/EXP-024/nexus-4b.toml) and [2b](experiments/EXP-024/nexus-2b.toml) | The configuration of the tests. **Written for them,** and no copy of the private one |

- The scripts are text files, because they are evidence, and not maintained code.
- All files were searched for keys, private paths, addresses and personal data. Nothing was found.
- **Not kept:** printed output of versions in between, a copy of an earlier `dates.py`, and a copy of the old code, which is commit `21b298c`.
- **Cannot be repeated exactly:** the first wording of the voice ran with code that was never committed. Its prompt is the variant `now` in `voicefirst.py`.

## 10. Repeating the experiments

### What was used

| | |
|---|---|
| Model | `qwen3.5:9b`, digest `d63f830f28d515fefea546f213fca7a75e9dd5176ef51a6deabc952d1c99a911` |
| Smaller routers | `qwen3.5:4b`, `7f3251fa6878a78a606bcb3c074283306e5ad2ea411a7774a9dd98a4bc7f2d13`; `qwen3.5:2b`, `dfaf2605162e689c8cac330dc4a190c4c50ad30aa47814a8fe9b79fa5127e97e` |
| Defaults of all three | `temperature` 1, `top_k` 20, `top_p` 0.95, `min_p` 0, `presence_penalty` 1.5, `repeat_penalty` 1. What the tests set themselves is in [section 5](#5-settings-of-the-model) |
| Ollama | 0.40.21, with its MLX runner |
| Python | 3.12.1, and uv 0.7.20 |
| Packages | [uv.lock](../../uv.lock), **the same in all four commits below.** Part 2 of EXP-023 needs no package |
| Computer | Apple M2 Max, 64 GB, macOS 26.6.2. Only the times depend on it |

### Code and date for each part

| Part | Commit | Reference date |
|---|---|---|
| EXP-023, part 1 | `001ca32`. **With later ones it stops at once,** because the prompt has changed. `line.py` needs a debugging option of this Ollama version | Fixed in the prompt: 30 December 2026 |
| EXP-023, part 2 | Any. It does not use Nexus | Fixed: 30 December 2026, 15:42, Europe/Rome |
| EXP-023, parts 3 to 6 | `a302723` is closest. They ran while it was being written | The real date, 31 December 2026 and 1 January 2027. The expected days are offsets, so parts 3 to 5 do not depend on it |
| EXP-024, timings, styles, `prefix.py` and *before* | `21b298c`. With later ones the styles run, but send a wrong instruction | 1 January 2027 |
| EXP-024, *now* | `13517e0` | 1 January 2027 |
| EXP-024, comparison of routers | `21b298c` | Offsets, so any |
| EXP-024, voice | `f632107`, with `bench-voice.py` in place of `bench.py` | 1 January 2027 |

**EXP-024 and part 6 of EXP-023 have to be told the date.** The next strike is on 10 January 2027. From 11 January on, another answer is right, and the checks are wrong.

### Steps

You need Ollama with the model, and nobody else using it. No key and no Tavily are needed, and Nexus need not run.

```bash
git worktree add /tmp/nexus-exp-code 13517e0     # the commit from the table
python3 docs/learning/experiments/EXP-023/restore.txt /tmp/nexus-exp

# EXP-023, part 2: round (r1 to r5, or final), questions (dev, holdout or strict), runs
python3 /tmp/nexus-exp/five/run.py final dev 3

# The others, from the root of this repository, with the code of that commit
export PYTHONPATH=/tmp/nexus-exp-code/src:/tmp/nexus-exp/night
uv run --frozen python /tmp/nexus-exp/night/whole.py 2 new
uv run --frozen python /tmp/nexus-exp/pick/router.py 2
```

To fix the date, add this at the end of `night/base.py`, and write `TODAY = dt.date(2027, 1, 1)` in `bench.py`:

```python
import datetime as dt
import hic_svnt_nexus.core.runtime as runtime
import hic_svnt_nexus.skills.datetime.clock as clock


class FixedClock(clock.LocalClock):
    def __init__(self, timezone, now=lambda: dt.datetime(2027, 1, 1, 8, tzinfo=dt.UTC)):
        super().__init__(timezone, now)


runtime.LocalClock = clock.LocalClock = FixedClock
```

**What was checked, without a model:** the restored files are the same as those that ran; part 1 starts with `001ca32` and stops with `21b298c`; the helpers of EXP-024 load with the commits above; and the fixed date reaches Nexus. **No experiment was run again,** so the same figures are expected, but not shown.

## 11. Testing the next change

1. **Ask one question,** such as *does a shorter description keep the right choice?* Write down what would be good enough, before you run anything.
2. **Write the questions in two sets.** Look at the mistakes of the first as often as you like. **Run the second once, with the final version only.**
3. **Add what must not happen:** questions without a tool, failed tools, hidden instructions, follow-ups.
4. **Measure the present version first,** with the same questions.
5. **Change one thing.** Three runs of each question, in mixed order.
6. **Read every mistake,** and ask first whether the check is wrong.
7. **Compare each group,** not only the total. Round 5 fixed the sources and broke the translations.
8. **Combine what worked, and test the combination.** Parts of a prompt influence each other.
9. **Try it in Nexus,** with the router. The prompt for the voice looked good in the last step alone, and then hardly searched.
10. **Keep everything:** scripts as files, helpers, questions, every answer, model digest, commit and date.

| You change | Start with | Watch especially |
|---|---|---|
| **A prompt** | First decision, then the whole path | Groups that were fine before |
| **The model** | The present prompt without changes, then the whole path | The prompts were written for `qwen3.5:9b`. A smaller result may be the prompt's fault |
| **A tool, or its description** | First decision with *all* tools | Whether the other tools are still chosen |
| **A new MCP server** | Save a few real answers in the Lab once, with permission, then replay them | Long answers, and what gets cut off |

## 12. How this fits with our evaluation

| | These experiments | [Evaluation](../../evals/README.md) |
|---|---|---|
| Question | *What works better, and why?* | *Did something get worse?* |
| Prompts | Changed all the time | **Never changed because of a failure** |
| Scripts | Written for one question | One maintained runner |
| Datasets | Inside the scripts | Versioned files with a hash in every result |
| Covers | Choice of tools, search, answers, time | Routing and translation |
| Result names commit, configuration and prompts | By hand, and incompletely | Always |

- **An experiment finds the change, and the evaluation guards it.** For tools, that guard is missing: no tool, no search and no follow-up is in the evaluation.
- **After these changes the evaluation was not run.** Date skills and the descriptions of labels changed with EXP-023, so it is due.
- **What could move there later:** the 59 and 50 questions of `cases.py`, as the first dataset for tools. **Planned, and not begun:** [D30](../roadmap/deferred-work.md#d30-evaluation-of-tools-and-search). It needs new held-out questions.
- The automated tests check the code with a scripted model. They do not show how the real one behaves.

In the [study record](agent-harness-engineering.md), this belongs to [evaluation](agent-harness-engineering.md#11-evaluation) and [prompt construction](agent-harness-engineering.md#13-prompt-construction). The cycle is the one of lesson 9.4: observe, form a hypothesis, change one thing, run again, decide. **Relation: independent.** We came to it through our own failures, and noticed the likeness afterwards.

The main result is in the [findings of Milestone 08](milestone-08-engineering-findings.md).
