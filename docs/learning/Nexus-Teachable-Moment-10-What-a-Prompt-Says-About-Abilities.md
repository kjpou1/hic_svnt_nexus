# Nexus Teachable Moment 10 — What a prompt says about abilities

**Date:** 2026-12-30  
**Milestone:** 06 — Prompt Architecture and Model-Assisted Skills  
**Checkpoint:** 06.2 — EXP-019, accepted by Kenneth as an experimental result on 2026-12-30, and EXP-020. Completed with 06.4 and 06.6  
**Status:** Living learning document. The problem, the evidence and the [accepted design](#8-the-accepted-design) are written. The [specification](../specifications/milestone-06-prompt-architecture.md) is authoritative.

**Kind of evidence:** 1161 runs with the local `qwen3.5:9b` in [EXP-019](experiments/EXP-019-Tool-Calling.md), 624 calls in [EXP-020](experiments/EXP-020-Date-and-Time-in-the-Prompt.md), and reading of our code. What is not marked as a hypothesis was measured or read. Decisions are only in section 8.

We gave the model a clock. Asked for the date, it did not look, and told us one.

> **The main lesson: having an ability, being told about it and using it are three different things. The harness controls the first two. The third has to be measured.**

## 1. The problem

Both prompts of Nexus contain this:

```text
You have no tools and no access to the internet, to devices or to live information such as
the current time.
```

It was written as a plain statement of fact. As soon as Nexus has a tool, it is false. So who writes this sentence, and from what does that part know the truth?

Behind it is a wider question: **a model knows its situation only from what the harness tells it.** It cannot look around. It does not know whether a clock exists, which day it is, or whether its answer will be spoken.

## 2. Three layers

| Layer | Who decides | Kind |
|---|---|---|
| **What is possible:** which tools are sent, which calls are executed | The harness, in code | Hard |
| **What is said:** the definitions of the tools, and sentences in the prompt | The harness, in text | Soft |
| **What is done:** call, answer, or invent | The model | Observed only |

Mistakes arise where the layers disagree:

| | The prompt says "you can" | The prompt says "you cannot" |
|---|---|---|
| **It can** | Consistent | The ability is wasted |
| **It cannot** | It promises, or pretends | Consistent. **Nexus today** |

## 3. Why it matters in an agent harness

- **Abilities change for each run.** Chat and voice may differ, a service may be down, a skill may have no tools at all. A fixed sentence is right only by accident.
- **An invented answer looks like a real one.** *It is Wednesday, October 23, 2024* has no mark of doubt. No technical check finds it, and no error is recorded.
- **In voice there is nothing to look up.** The answer is heard once and believed.

## 4. What our sources say

| Source | Idea | Bearing on this |
|---|---|---|
| **Course,** lesson 2.4 | *Capabilities* are one of the four jobs of a prompt | Names the part that we need |
| **Course,** `system.txt` | Long rules for each tool: when to use it, and when not | The usual way. The text is written by hand, so somebody has to keep it true |
| **Book,** chapter 8 | "The model cannot misuse what it cannot see": removing a field is better than forbidding its use | Change the abilities first, and the words second |
| **Book,** chapters 8 and 9 | Definitions of tools are part of the cached beginning. One that changes makes the rest expensive | Our measurement agrees for Ollama: the definitions seem to come even before the system prompt |

Neither source, as far as we read it, measures how often a model really uses a tool. Both were written for much larger models. The passages we read are in the [references](../references.md#agent-harness-design).

## 5. How Nexus handles it today

*Since 2026-12-31, this is true only for runs without tools. In a run of the chat that has some, [`describe_abilities`](../../src/hic_svnt_nexus/core/prompts.py) writes this part from the tools that the run really has.*

The sentence stands once, in [abilities.md](../../src/hic_svnt_nexus/prompts/conversation/abilities.md), and chat and voice both end with it. *Until 06.4 it stood twice, and nothing would have noticed if one had been lost. Now a test does.* It is true, because three other places make it so: the request type has no tools, the adapter refuses tool calls, and the engine makes one model call. **Nothing connects the sentence with these facts.** Whoever changes one of them has to remember it.

Date and time still work, in another way: the router recognizes the phrase, and a skill answers without a model. A question it does not recognize, such as *Is it past noon yet?*, goes to the model, which says that it cannot know.

## 6. What we measured

The same questions, the same two tools, and three sentences about abilities. Of 60 runs that needed the clock:

| | "You have no tools" | Nothing said | Tools described |
|---|---:|---:|---:|
| Used the clock | 0 | 18 | 33 |
| Answered rightly | 0 | 17 | 33 |
| Said that it did not know, or asked | 60 | 10 | 4 |
| **Invented an answer** | **0** | **32** | **23** |

**Observed:**

1. **The sentence is powerful.** With identical tools, one sentence moved the calls from 0 to more than half.
2. **"You have no tools" is not empty politeness.** It was the only prompt without a single invented date. To delete it because it "says nothing" would have made Nexus worse, without any test failing.
3. **A true description is not enough.** *Never guess these* stood in the prompt, and in 23 of 60 runs the model guessed.
4. **The more ordinary the question, the worse.** *What day is it today?* rarely led to a call. *Is it past noon yet?* always did.
5. **When it looks, it reads rightly:** 50 of 50 with the described tools, even when the clock said 2031.
6. **It does not notice that one call depends on another.** It asked for the clock and for "45 days after 2023-10-27" at the same moment, before the clock had answered.
7. **With thinking, the picture changes:** 12 of 12 right with a true or no description, two steps in order. For two questions only, and in 3 to 9 seconds instead of about 1 to 2.

### Two kinds of right

"Right at the end" alone would mislead. Of the questions with two steps, 16 of 47 were right after looking at the clock and adding the days *in the head*. The answer was right, and the way was not reliable. This is why calls, arguments, use of the result and final success were counted separately.

It is also why the program that counts must be mistrusted. Ours first gave the denying prompt 8 right answers: *No puedo responder ...* begins with *No*, and so does the right answer to *Is it a weekend?*

### Why might this be?

*Hypotheses, not tested:*

- *Plain questions such as "What day is it?" are frequent in training texts, together with a date as the answer. An unusual question has no such ready answer.*
- *Thinking helps because the model writes "I need the current date" before it has to decide between a call and an answer.*
- *A larger model, or other words in the description, would call more often.*

## 7. Alternatives

How can Nexus answer questions about the present moment that no phrase recognizes?

| Approach | For | Against |
|---|---|---|
| **A. As today:** say that it cannot | Honest, in all our runs | Useless for the person |
| **B. More phrases** for the router | Fast, certain, no model | Never complete, for each language |
| **C. A tool, without thinking** | General | **Missed in almost half of the runs, and then mostly invents.** Worse than A |
| **D. A tool, with thinking** | Right in all 12 runs | Slower. Hardly tested. For voice, 3 to 9 seconds are long |
| **E. Put the date and time into the prompt** | No call to forget, one model call, no loop. **States them rightly** | Calculates wrongly. Its place decides about the cache: see [Teachable Moment 11](Nexus-Teachable-Moment-11-A-Prompt-Is-Built.md) |
| **F. Force a call,** or check the answer in code | Hard | Somebody has to recognize the question first, which is routing again |
| **G. Another model** | May simply be better | Memory, speed, a new evaluation |

### A known fact is not a tool

E was tested in [EXP-020](experiments/EXP-020-Date-and-Time-in-the-Prompt.md), without any tool. The two ways look alike from outside, and differ in who acts:

| | **Context:** the harness tells | **Tool:** the model asks |
|---|---|---|
| Who decides that it is needed | The harness, before the call | The model, during it |
| Can be forgotten | No | **Yes,** in 27 of 60 runs |
| Cost | A few tokens **each time,** needed or not | A second model call, only when used |
| Fresh | At the start of the run | At the moment of asking |
| Fits | Few, short facts that are known in advance | What depends on the question, is large, or costs something |
| Calculates | No. The model tries, and is often wrong | Code can |

**Observed,** with date, time and zone in the system prompt:

- **Stating the fact:** right in 55 of 56 answers. The model uses what it is told.
- **Calculating with it:** 9 of 20 right, 9 wrong. Without the fact, all 20 were honest. **More knowledge made these answers worse.**
- **Other time zones:** 6 of 16 right. It has the offset, and still says that London is 10:42.

So the fact helps where it *is* the answer, and does harm where it is only the beginning of one. Calculating is work for code, in a skill or behind a tool.

### Three questions about each fact in a prompt

**Is it fresh?** The moment is read when the run starts. Seconds later it is spoken, which is good enough for minutes. An older *It is 14:12.* stands in the conversation, and is true history but no longer the time. The model preferred the new value in each case. A tool would read later, and has the same problem as soon as its result is part of the history.

**Is it right?** *Now* has no date without a zone. Twenty minutes after New Year in Rome, it is 23:20 on 31 December in UTC, in another year. Nexus already has one place that knows this: `LocalClock` in [clock.py](../../src/hic_svnt_nexus/skills/datetime/clock.py), with the zone from the settings. **If the moment goes into a prompt, it must come from there.** With two clocks, the skill and the model could contradict each other in one conversation.

**Does it belong to this invocation?** For a general conversation, perhaps. For a translation, no: there it is noise that costs tokens, and our data already shows an answer to *Come si dice 'che giorno è oggi' in inglese?* that began with *Oggi è mercoledì*. This is the reason why a skill has a prompt of its own, and does not inherit all that the assistant knows.

**And say what is missing.** With the date only, and *You do not know the time of day*, the model never invented a time, in 56 answers to questions that needed one. The honest sentence of today can be kept, as long as it becomes exact.

## 8. The accepted design

Built in 06.4, see [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md). The questions that this section asked before, and their answers:

| Question | Answer |
|---|---|
| Who composes the statement about abilities? | **Nobody yet: it is one fixed sentence,** in [abilities.md](../../src/hic_svnt_nexus/prompts/conversation/abilities.md), shared by chat and voice. It is true, because no run has a tool. Deriving it from what a run really has is worth it when there is something to derive, in Milestone 08. **Built there on 2026-12-31** |
| What does it say without tools? | The same as before, word for word. It moved, and was not reworded |
| Which request needs the present moment? | **None gets it.** Date and time stay deterministic. The place for such a fact is agreed and [empty](Nexus-Teachable-Moment-11-A-Prompt-Is-Built.md#8-the-accepted-design), because the moment turned honest answers into wrong calculations. *Since 2026-12-31, a run that can search the web gets the date, and is told that it does not know the time* |
| Permanent tools, thinking, other models? | Deferred to [Milestone 08](../roadmap/deferred-work.md#d22-agentic-tool-execution) by Kenneth on 2026-12-30 |

**A limit that stays:** `inference.system_prompt` replaces the whole text of the chat, and this sentence with it.

**What the evaluation added.** The sentence says that the model has no *tools*. It does not say what the model should leave alone, and a translation needs no tool. So the conversation translated where the router had declined: [Teachable Moment 16](Nexus-Teachable-Moment-16-Evaluating-the-Agent-Harness.md#4-why-126-of-126-does-not-mean-that-the-system-is-correct).

## 9. Rules that follow

**Never state an ability by hand that the code decides.**

**Before deleting a sentence from a prompt, find out what it prevents.** Its effect may be something that does *not* happen.

**A tool that is not used is worse than no tool,** if the prompt has stopped saying "I cannot know that".

**Count the way and the result separately.**

## 10. Where these ideas come from

| Part | Relation |
|---|---|
| "Capabilities" as a part of the prompt | **From the course,** as a term. Our sentences were older |
| Comparing denial, silence and description | **Independent.** The question came from our own prompt |
| Counting call, arguments, use and success separately | **Decided by Kenneth** before the experiment |
| Telling the moment instead of offering a clock | **Independent.** The idea came from the result of EXP-019. Chapter 4 of the book lists "environment info" in the dynamic part, which fits it |
| Deriving the statement from the abilities of the run | **Built in Milestone 08.** Chapter 8 of the book supports it. The rules when to search, and when not, follow the `system.txt` of the course |

## 11. Knowledge check

1. Why would no test of Nexus fail if "You have no tools" were deleted?
2. Why is *silent* worse than *denies*, although it calls the clock more often?
3. The model calls the clock and `add_days` in the same answer. What is wrong, even if both calls are valid?
4. Why does `done_reason: "stop"` not mean that the answer is complete?
5. When is a fact better in the prompt than behind a tool?
6. Why did knowing the date make some answers worse?

<details>
<summary>Answers</summary>

1. The tests check what the software does with an answer, and not whether the answer is true. That needs an evaluation with the real model.
2. In 32 of 60 runs it states an invented time or date. An honest "I don't know" does less harm.
3. The second call needs the result of the first. Its date can only be invented.
4. The same reason is given when the model wants a tool. Only the calls in the message show that.
5. If the harness knows it anyway, it is short, and it is useful often enough. A tool is for what depends on the question.
6. Without it, the model said that it did not know. With it, it calculated, and was wrong in about half of the cases.

</details>
