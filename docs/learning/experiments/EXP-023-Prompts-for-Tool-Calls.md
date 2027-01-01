# EXP-023 — Prompts for tool calls

- **Date:** 2026-12-31
- **Milestone:** [08](../../specifications/milestone-08-agentic-execution.md)
- **Status:** complete. The result is in the chat, and the router stays
- **Operator:** Claude, asked by Kenneth. Local Ollama only. All tools were fake, and Tavily was not contacted
- **Evidence:** [EXP-023/](EXP-023/), with every answer and the scripts. [How to repeat it](../prompt-experiment-method.md#10-repeating-the-experiments)

[EXP-019](EXP-019-Tool-Calling.md) found that the model calls a needed tool too rarely. **Is that the model, or the prompt?**

## 1. Answer

**Mostly the prompt.** With a short list, clear descriptions, a clock that calculates and calm sampling, `qwen3.5:9b` was right in 357 of 367 runs without the router. **Short follow-ups such as *And now?* still fail,** so the router stays.

## 2. Setup

`qwen3.5:9b`, digest `d63f830f28d5…`, Ollama 0.40.21, `num_ctx = 4096`, thinking off unless named, `/api/chat` directly. English, Italian and Spanish questions, **written by Claude**, who also wrote most of the prompts.

## 3. Part 1: which tool is called first?

The prompt of EXP-019 gave nearly the same result again: 32 of 60 needed calls, and 33 of 60 before.

66 questions, three runs each. The tools: clock, date calculation, translation, web search.

| Prompt | Right |
|---|---:|
| **Short list + strict descriptions of the tools** | **195 of 198** |
| Short list | 190 of 198 |
| A choice in a fixed format | 186 of 198 |
| Kenneth's prompt with sections for time and translation, the date, strict descriptions | 163 of 198 |
| The rules that the chat had, strict descriptions | 158 of 198 |
| The rules that the chat had, with examples | 155 of 198 |
| Kenneth's prompt with sections for time and translation | 150 of 198 |
| The rules that the chat had, corrected | 150 of 198 |
| Kenneth's prompt with the two sections and the date | 140 of 198 |
| Thinking, with the corrected rules, one run | 60 of 66 |

- **One sentence did much harm.** *You do not know the time of day* made the model repeat it instead of calling the clock.
- **A line in Qwen's own instructions is not the cause.** *If there is no function call available, answer … with your current knowledge* was removed and replaced, with two prompts: 137 to 154 of 198 in all six variants.
- A date that stands in the prompt counts as right without a call.

## 4. Part 2: the whole way, in five rounds

Three tools: clock, translation, web search. *Right* needs the right tool, the right arguments and an answer that uses the fake result.

| Round | Change | Development questions |
|---|---|---:|
| 1 | Short list and strict descriptions | 164 of 177 |
| 2 | The clock calculates | 166 of 177 |
| **3** | **Temperature 0.2, no presence penalty, plain sentences from the clock** | **173 of 177** |
| 4 | Rules for results in the system prompt | 170 of 177 |
| 5 | Reminders next to the question and to the result | 158 of 177 |
| **Final** | Round 3, the rules of 4, and the reminder of 5 after the result only | **173 of 177** |

| Final version | Right |
|---|---:|
| New questions, not used for any change | 144 of 150 |
| Failed searches, hidden instructions, private details, sources | 40 of 40 |

- **The model must not calculate.** In round 1 it was right in 5 of 9 questions about other days, and from round 2 on in 9 of 9.
- **The defaults of the model work against copying a result:** temperature 1 and a penalty for repeated words.
- **Where a rule stands matters.** *Name the source* was ignored in the system prompt (0 of 10) and followed after the result (10 of 10).
- **A reminder next to the question that names one tool makes the model forget the others:** 14 of 30 translations called the tool.

The new questions were asked with rounds 1, 3 and 5, and with the final version.

## 5. Part 3: in Nexus, with the router

| Change | Where |
|---|---|
| `DateCalculationSkill` and `TimeDifferenceSkill`. The model finds the numbers, and Nexus calculates | [calculation.py](../../../src/hic_svnt_nexus/skills/datetime/calculation.py) |
| A skill can ask for a whole number | [skill.py](../../../src/hic_svnt_nexus/harness/skill.py) |
| A short list instead of rules, for runs with tools | [tools.md](../../../src/hic_svnt_nexus/prompts/conversation/tools.md) |
| Temperature 0.2 and no presence penalty, for runs with tools | [runtime.py](../../../src/hic_svnt_nexus/core/runtime.py) |
| The reminder to name the source, after the result | [loop.py](../../../src/hic_svnt_nexus/harness/loop.py) |
| The label for general questions names writing, ideas and opening hours. Before, a poem and the closing time of a pharmacy were refused | [general_question_with_tools.md](../../../src/hic_svnt_nexus/prompts/routing/labels/general_question_with_tools.md) |

The descriptions of foreign tools are **not** changed, because a person has confirmed them.

54 questions through the real router and chat, two runs each, with the description of Tavily's search and fake results: **106 of 108 runs had a right answer or were rightly refused.** The two others are the days between Christmas and New Year's Eve, which no skill calculates. In 4 runs, today's date came from the new skill instead of `DateTimeSkill`. In 2 of them the question had not been recognized before the descriptions were changed. These questions were also used to improve the descriptions.

### Part 4: questions of Kenneth

Questions such as *What day was yesterday?*, *What is the next month* and *When was trump born* found faults, which are corrected:

| Fault | Now |
|---|---|
| *What day is tomorrow?* was answered with today | Fixed phrases for yesterday, tomorrow, and the last and next month and year, in three languages. **No model is asked** |
| *What is the next month* was answered with a whole date | `date_calculation` can name only the month or the year |
| *When is Christmas?* was taken for a question about yesterday. **The new skills caused this** | The router has a label `when_question`, which leads to the conversation. It is no skill and no tool |
| A poem was refused again after a change of the label for general questions | The label names the writing itself. 19 of 19 in a comparison of four wordings, with new questions |

**Last run, two runs for each question** ([EXP-023/](EXP-023/), files `part-4-*`): of the 54 questions of part 3, only the days between Christmas and New Year's Eve were wrong again (18 and 2, which the check did not notice), 36 of 36 for *last week*, *last year* and the like, and no wrong date for the questions of Kenneth. The files mark some right answers as `BAD`: today's date from the other skill, and a search whose answer the check did not know. The count for `refuse` is wrong too: all 6 were refused.

### Part 5: results as long as real ones

**Nexus gives the model only the first 5,000 characters of all results of a run** (`LoopLimits.result_characters` in [loop.py](../../../src/hic_svnt_nexus/harness/loop.py)). The ten real answers of Tavily in [EXP-022](EXP-022-MCP-Tavily.md) had 5,286 to 30,088 bytes. So six questions got made-up results of eight pages and about 28,000 characters, two runs each:

| The page with the answer | Right |
|---|---:|
| 1 of 8 | 10 of 12 |
| 4 of 8 | 0 of 12 |
| 8 of 8 | 0 of 12 |

The model said each time that it found nothing, and invented nothing. Part 6 has the correction.

### Part 6: real results of Tavily

On 2026-12-31 (UTC), 13 real searches were made with the permission of Kenneth and saved completely: three new ones and [the ten of EXP-022](EXP-022-MCP-Tavily.md#the-ten-runs-again). They are replayed without Tavily. All 13 answers had more than 5,000 characters.

**Now the beginning of every page is shown instead of the first few pages,** with whole addresses and in the same 5,000 characters ([shorten.py](../../../src/hic_svnt_nexus/harness/tools/shorten.py)).

| Question | First pages only (old) | Beginning of every page (new) |
|---|---|---|
| Last win of Canelo Alvarez, on page 3 of 10 | Right, 9 of 9 | Right, 9 of 9 |
| Next train strike in Italy. **Corrected on 2027-01-01:** one page named 10 January 2027, but neither version showed it ([EXP-024](EXP-024-Faster-and-Better-Search-Answers.md)) | Did not see the last one, 16 December | Sees it. **Still mostly calls a past date the next one** |
| News of ESA | One event | Several events |
| Trains from Luxembourg to Paris | **Six departures** | Three departures. **Less detail is the price** |
| Tropea, beaches, New Year's Eve, MCP | Usable | Usable |

The answers were read by Claude and not scored by a rule, and the wording of some questions differs a little from the search.

**Past dates:** repeating today's date after the results helped in Italian and English (6 of 6 said that the dates had passed) and not in Spanish (0 of 3). It is **not** in Nexus. [EXP-024](EXP-024-Faster-and-Better-Search-Answers.md) has a better way.

## 6. Limits

- The questions are few and mostly clear, and repeated runs at a low temperature are hardly independent.
- **Not measured again:** the [evaluation of routing and translation](../../../evals/README.md) with the new skills, and the voice, which uses them too.
- **Days between two dates** are still calculated by the model. The answers for *between Christmas and New Year's Eve* were 10 and 25.
