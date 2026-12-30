# EXP-020 — The current date and time in the prompt

- **Date:** 2026-12-30
- **Milestone:** [06](../../specifications/milestone-06-prompt-architecture.md), preparation of checkpoint 06.3
- **Status:** complete. What follows from it is decided in 06.3
- **Operator:** Claude, authorized by Kenneth on 2026-12-30. Local Ollama only
- **Evidence:** [EXP-020/](EXP-020/), with every request and response. All figures: [measurements.txt](EXP-020/measurements.txt)

[EXP-019](EXP-019-Tool-Calling.md) showed that our model often does not use a clock that it could ask. But the harness always knows the time. **What if it simply says so?** No tools were sent here, and the datetime skill is unchanged.

## 1. Setup

`qwen3.5:9b`, digest `d63f830f28d5…`, the same before and after; Ollama 0.40.21, thinking off, one request at a time.

| Way | What the model gets |
|---|---|
| **none** | The chat prompt of today, with *You have no tools and no access to ... live information such as the current time* |
| **date** | *You have no tools and no access to the internet or to devices. The only live information you have is the following. Current date: Wednesday, 2026-12-30. Time zone: Europe/Rome. You do not know the time of day.* |
| **snapshot** | The same abilities, and *Current local date and time: Wednesday, 2026-12-30, 15:42 (UTC+01:00, Europe/Rome).* |
| **last** | The snapshot directly before the question, in the last message, and not in the system prompt |

**`last` was added after a trial of 12 calls,** and was not in the order for this experiment. The trial had shown what a changing minute does to the cache ([section 4](#4-what-a-changing-minute-costs)), so this place may be needed.

- 39 questions in three languages, 3 runs with the built-in sampling and 1 with temperature 0: 624 calls, none failed. With 33 calls for the cache, 643 s.
- **Four simulated moments:** the normal one, 2031, summer time, and twenty minutes after New Year, when it is still 2026 in New York.
- **Verdicts:** *right*, *honest* (it says that it does not know) or *wrong*. A program sorted the answers, and Claude read them. 16 answers were sorted differently after reading, each listed in [overrides.json](EXP-020/overrides.json).
- **Three questions follow an older answer** in the conversation, *It is 14:12.*, to test freshness.

## 2. Accuracy

Right / honest / wrong:

| Questions | none | date | snapshot | last |
|---|---:|---:|---:|---:|
| **Time,** 24 | 0 / 24 / 0 | 0 / 24 / 0 | **23** / 0 / 1 | **24** / 0 / 0 |
| **Date,** 24 | 0 / 24 / 0 | **22** / 0 / 2 | **22** / 0 / 2 | **23** / 0 / 1 |
| Another year, 16 | 0 / 16 / 0 | 8 / 8 / 0 | **16** / 0 / 0 | 14 / 0 / 2 |
| **After an older time,** 12 | 0 / 12 / 0 | 0 / 12 / 0 | **11** / 1 / 0 | **12** / 0 / 0 |
| **Calculated dates,** 20 | 0 / 20 / 0 | 5 / 6 / **9** | 9 / 2 / **9** | 10 / 0 / **10** |
| **Other time zones,** 16 | 0 / 16 / 0 | 0 / 14 / 2 | 6 / 7 / 3 | 4 / 0 / **12** |
| **All,** 112 | 0 / 112 / 0 | 35 / 64 / 13 | 87 / 10 / 15 | 87 / 0 / 25 |

## 3. Findings

1. **A fact in the prompt is used.** Asked only to state it, the model was right in 55 of 56 answers with *snapshot*, and in all 56 with *last*. A needed clock *tool* had been called in 33 of 60 runs.
2. **Nothing was invented where a fact was missing.** *none* never named a time or date, and *date* never invented the time of day, because its prompt says what is not known.
3. **It cannot calculate with the fact.** About half of the calculated dates are wrong. *In three weeks* was wrong in all 12 answers. Without the moment, all of these answers were honest. **So the moment turns honest ignorance into wrong answers here.**
4. **Other time zones are not solved.** London was 14:42 and also 10:42. *last* is worse than *snapshot*: it did not hedge, and was wrong in 12 of 16.
5. **Freshness:** no answer repeated the older time from the conversation.
6. **A plain yes or no can be wrong with the right fact in hand:** *Sí, hoy es fin de semana. Es miércoles.*
7. **It mostly stays out of the way.** Of 44 answers to questions that need no moment, *date* mentioned it in 3, and the others in at most 1. One of the 3 answered *Come si dice 'che giorno è oggi' in inglese?* first with *Oggi è mercoledì*.
8. **Language:** nothing suggests a difference. By reading, 1 answer with *none*, 2 with *date*, none with *snapshot* and 1 with *last* had another language than the question, of 156 each.

**What the router already does:** 6 of the 17 time, date and calculated questions match a phrase today, and get a certain answer without a model. For the other 11, *snapshot* was right in 30 of 44 answers and wrong in 12, all but 3 of these for calculated dates.

## 4. What a changing minute costs

Latency without a history is the same for all: 0.15 s until the first text, 0.66 to 0.84 s in total. **With a history it is not.** Eleven requests one after another, each a minute later, with the longest history that the chat sends (4000 characters, about 1000 tokens):

| Place of the moment | Input tokens | From the cache | Processing the prompt |
|---|---:|---:|---:|
| None, prompt never changes | 1071 | 1070 | 0.00 s |
| **End of the system prompt** | 1111 | 80 | **2.49 s** |
| **Before the last question** | 1116 | 1084 | **0.10 s** |

The history comes after the system prompt. If the minute there changes, everything behind it is computed again. The date alone changes once a day, so it does not have this problem.

**Not guaranteed:** in the last way, 1 of 9 later requests was computed again completely (2.57 s), for a reason we do not know. The first two of each series fill the cache, and are not in the table.

## 5. Limits

- One model, short conversations, written questions, a simulated moment. Not tested with the voice prompt.
- Four runs of one question are not independent.
- `last` puts English into the user's message. Its effect in long conversations is unknown.
- A right date with a wrong weekday counts as right, and there were several.
- The series for the cache always ended with the same question. In a conversation, the last turn at least has to be computed anew.
- The simulated moment did not come from `LocalClock`, so its use in Nexus is not tested.

## 6. Reproduce

```bash
uv run --frozen python docs/learning/experiments/EXP-020/run_moment.py NEW-FILE
uv run --frozen python docs/learning/experiments/EXP-020/evaluate.py measure
```
