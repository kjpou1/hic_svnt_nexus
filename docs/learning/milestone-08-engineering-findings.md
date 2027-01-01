# Milestone 08: what we learned about the agentic harness

- **Belongs to:** [Milestone 08](../specifications/milestone-08-agentic-execution.md), which is [being closed](../handoffs/milestone08.md)
- **Purpose:** the highlights, for whoever asks later. Details and limits stay in the experiments

## 1. The model was much better than its first test

**The biggest discovery: `qwen3.5:9b` chooses tools reliably. Our instructions were the problem, more than the model.**

![Bars of tool selection without the router: 55.0 % and 53.3 % with the prompt of EXP-019, 75.8 % with a longer prompt, 96.0 % with a short one, 98.5 % with a short one and strict tool descriptions](images/milestone-08-tool-selection.png)

| Prompt, without the router | Right | |
|---|---:|---:|
| [EXP-019](experiments/EXP-019-Tool-Calling.md), original | 33 of 60 | 55.0 % |
| EXP-019, reproduced | 32 of 60 | 53.3 % |
| Our longer prompt with sections | 150 of 198 | 75.8 % |
| A short list | 190 of 198 | 96.0 % |
| **A short list and strict tool descriptions** | **195 of 198** | **98.5 %** |

**The first two rows use other questions than the last three,** so they are not strictly comparable. All figures are from [EXP-023](experiments/EXP-023-Prompts-for-Tool-Calls.md).

### What made the difference

| Change | What it improved |
|---|---|
| A short checklist that names each tool and says when it must be used | The choice of the tool: 150 to 190 of 198 |
| Precise tool descriptions | The choice of the tool: 190 to 195 of 198 |
| A clock that calculates, so that the model does not have to | Questions about other days: 5 of 9 to 9 of 9 |
| Temperature 0.2, and no penalty for repeated words (`presence_penalty`) | The whole answer: 166 to 173 of 177 |
| The reminder to name the source, placed after the search result | Sources: 0 of 10 to 10 of 10 |

With all of them, the whole way was right in **357 of 367 runs**: 173 of 177 development questions, 144 of 150 new questions, and 40 of 40 special cases such as failed searches.

**What did not help:** changing Qwen's own built-in instructions for tool calls. All six variants stayed between 137 and 154 of 198.

### The lesson

**Reliable tool calls come from the model, the prompt, the tool definitions and the harness together.** So a bad result is first a question about the instructions, and only then about the model.

The voice showed it again a day later. With the same model and questions, it searched in 22 of 58 runs when the instruction to be brief came first, and in 57 of 58 when it came last ([EXP-024](experiments/EXP-024-Faster-and-Better-Search-Answers.md#7-the-voice)).

How all this was tested, and how to do it again: [the method](prompt-experiment-method.md).

### What it does not show

- **The router stays.** Short follow-ups such as *And now?* still fail without it.
- The tools were fake, and Claude wrote the questions. The model still sometimes answers from memory instead of searching.
- In Nexus, the descriptions of foreign tools are not rewritten, because a person has confirmed them.
