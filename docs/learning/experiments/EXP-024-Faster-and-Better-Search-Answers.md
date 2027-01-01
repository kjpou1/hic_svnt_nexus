# EXP-024 — Faster and better search answers

- **Date:** 2027-01-01
- **Milestone:** [08](../../specifications/milestone-08-agentic-execution.md)
- **Status:** complete, and built in for the chat and [the voice](#7-the-voice). **Not tried live, and not on the Donkey**
- **Operator:** Claude, asked by Kenneth. Local Ollama and [the saved searches of EXP-022](EXP-022-MCP-Tavily.md#the-ten-runs-again). Tavily was not contacted
- **Evidence:** [EXP-024/](EXP-024/), with every answer and the scripts. [How to repeat it](../prompt-experiment-method.md#10-repeating-the-experiments)

Where does the time of a search answer go, and how does the answer get right, short and fit for the voice?

## 1. Answer

**Give the model less, but the right parts.** The whole way through Nexus, with 31 questions about the saved searches. Without the time of Tavily:

| | Before (1 run each) | Now (2 runs each) |
|---|---:|---:|
| Right, if it searched | 19 of 26 | **48 of 54** |
| First word, median | 5.7 s | **4.1 s** |
| Whole answer, median | 7.2 s | **5.5 s** |
| Next train strike, in three languages | 0 of 3 | **6 of 6** |

Right means that an expected name, number or date is in the answer. Claude wrote the questions and the checks. Of the 6 others, 2 are wrong facts, 2 say honestly that the date is missing (the first version knew it), and 2 name other trains than expected.

## 2. Part 1: where the time goes

`qwen3.5:9b`, Ollama 0.40.21, `num_ctx = 4096`.

| Step | Time |
|---|---|
| Loading the model, after about 5 minutes without a question | 2 s, and 1.2 s for reading the prompt of the router again |
| Router | About 1 s, nearly all for **writing** its small answer. Its prompt is reused |
| Asking for the search | About 0.6 s |
| **Reading 5,000 characters of results** | **About 4 s** |
| Writing the answer | 1 s for 56 tokens, 6 s for 270 |

- A repeated question is much faster, because Ollama reuses the prompt. So every run of part 4 had slightly different results.
- Keeping the tools in the last round, so that more of the prompt is reused, saved nothing. They stay out, as is safer.

## 3. Part 2: what the model gets to read

**The next strike, on 10 January 2027, was in the saved search all the time.** It was late on a page, so the beginning of every page did not show it. [EXP-023](EXP-023-Prompts-for-Tool-Calls.md#part-6-real-results-of-tavily) says wrongly that all dates had passed.

Now every page is cut into passages of about 240 characters. Those that share rare words with the question or the search stay, and also the ones with the next and the last date. No model is asked, and it takes 2 ms.

| Shortening | Answer still in the text | Right (62 runs, last model call only) | First word |
|---|---:|---:|---:|
| Beginning of every page, 5,000 characters | 22 of 31 | 46 | 4.3 s |
| **Passages, 2,000 characters** | **29 of 31** | 55 | **1.7 s** |
| Passages, 3,000 characters | 30 of 31 | 57 | 2.4 s |
| Passages, 1,500 characters | 29 of 31 | 56 | 1.4 s |

The passages were tested together with the marks for dates below. "Right" is corrected by hand for answers that the check did not know. The English answers about the strike with the right date, but in Italian, count as wrong. 14 of the 31 questions were used to design the passages. At 1,500 characters, the model still called a past strike the next one, so Nexus uses 2,000.

## 4. Part 3: dates, language and length

Telling the model today's date was not enough. What works in English, Italian and Spanish:

1. **Nexus compares the dates,** and writes `[past]` or `[still to come]` after each.
2. After the results, it lists the dates that are still to come.
3. It repeats the message of the user there. Without that, some answers had the language of the pages.

Then the wording for the answer: the answer itself first, at most two more sentences, a list only for several things, and the address of the source.

**For the voice,** another wording was tested with the last model call only: *one short sentence of at most 20 words*. 31 runs: 28 right, 2 that say they do not know, and 1 that misses the train times it was shown. A median of 81 characters, no address and no symbol, **2.2 s until the text is complete**. [Part 6](#7-the-voice) tries the whole way.

## 5. Part 5: a smaller router

| Router | Right | Time, median |
|---|---:|---:|
| **`qwen3.5:9b`** | **208 of 212** | 0.95 s |
| `qwen3.5:4b` | 168 of 212 | 1.05 s |
| `qwen3.5:2b` | 156 of 212 | 0.79 s |

Corrected by hand, because the script counts *When was Trump born?* without a skill, and today as *in 0 days*, as wrong. The prompts were written for the 9B model. **It stays.**

## 6. Limits

- **Dates without a year are dangerous.** An old page says *Last fight: Sept. 30*, and 4 of 94 answers took the wrong opponent from it, 3 of them with the year 2026. A sentence against that did not help.
- **Without a search, the model can be confidently wrong:** Tropea is known for its onion, and it said lemons or olive oil. It should have searched. Not changed here.
- All results come from 13 searches on two days, and the questions were written with the pages at hand.
- Times come from one computer and vary by about 15 %. Nothing else used the model.
- Passages are found by words. A question in another language than the pages finds less, except for names, and for the words that the model itself searched for.
- Not measured: a live search with the new version, the voice on the Donkey, and the [evaluation of routing and translation](../../../evals/README.md). Their prompts are unchanged.

## 7. The voice

Part 6, added later on the same day: router, request for the search, saved page and spoken answer, as built in. Without Tavily, speech recognition and synthesis. 29 questions in English, Italian and Spanish, 2 runs each.

| | First wording | Final wording |
|---|---:|---:|
| **Searched** | 22 of 58 | **57 of 58** |
| Right by the script | 25 of 58 | 50 of 58 |
| Right, corrected by hand | Not done | **53 of 58** |
| Until the search is asked for, median | 1.6 s | 1.6 s |
| Until the text is complete, median | 3.6 s | 3.7 s |
| Characters, median and longest | 80.5, 137 | 72, 149 |

- **The instruction to be brief must not come first.** The first wording began with *Answer in one short sentence*. The model then answered at once, and even said *I searched* without having done so. Now that instruction comes after the list of tools, and only for answers without a tool.
- **It does not search needlessly:** in 0 of 60 runs with 20 other requests, such as a joke or the capital of Peru.
- **By hand,** three more answers are right: the beaches are on the page (1), and so is that no next fight has been announced (2).
- **Still wrong, 5 of 58:** Canelo's last win in Italian, from an old page without a year (2), his second win against Golovkin (2), and the Origin header, answered from memory (1).
- **Recipes and stories can be too long.** 4 of 60 direct answers had more than 300 characters. Nexus then says that the answer is too long.
