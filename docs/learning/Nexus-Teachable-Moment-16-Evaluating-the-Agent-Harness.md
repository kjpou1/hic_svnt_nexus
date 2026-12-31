# Nexus Teachable Moment 16 — Evaluating the agent harness, not just the model

**Date:** 2026-12-31  
**Milestone:** 06 — Prompt Architecture and Model-Assisted Skills  
**Checkpoint:** 06.6, evaluation  
**Status:** Living learning document. The evaluation has run. **Kenneth accepted its result on 2026-12-31 as a [historical snapshot](../../evals/benchmarks/translation/README.md), with named exceptions. There is no approved baseline, and nobody has judged the translations.** The [guide of the evaluation](../../evals/README.md) and the [specification](../specifications/milestone-06-prompt-architecture.md#8-evaluation) are authoritative.

**Kind of evidence:** our code, and one live evaluation with the configured local model: 126 requests, whose [report](../../evals/benchmarks/translation/20261231T075621Z-d5f29af.md) and [complete data](../../evals/benchmarks/translation/20261231T075621Z-d5f29af.jsonl) are kept. The 12 answers that decide section 4 were read one by one.

The first evaluation said *126 of 126 right*. In 7 of those 126, the user got a translation into a language that our own dataset forbids.

> **The main lesson: a part can do its job, and the whole can still fail. An evaluation proves something only about what lies within its boundary.**

```mermaid
flowchart LR
    subgraph Local["Component-level evaluation"]
        A["Router avoids incorrect skill"] --> B["Check passes"]
    end
    subgraph System["System-level evaluation"]
        C["Router declines"] --> D["Conversation fallback"]
        D --> E["Forbidden translation"]
        E --> F["User requirement fails"]
    end
    Local -.->|"Same request, wider evaluation boundary"| System
    classDef green fill:#2e7d32,stroke:#1b5e20,color:#ffffff
    classDef red fill:#c62828,stroke:#8e0000,color:#ffffff
    class B green
    class F red
```

## 1. Three layers of validation

| Layer | Question | Model | Hardware | When |
|---|---|---|---|---|
| **Software tests,** in [`tests/`](../../tests) | Does our code do what it should, *whatever the model says?* | Simulated | None | Always |
| **Live model evaluation,** in [`evals/`](../../evals/README.md) | Does the real model behave well enough *inside our harness?* | Real, local | None | On request |
| **Physical validation** | Does it work in a room, with a voice and a microphone? | Real, local | Donkey | By Kenneth |

**None of them replaces another.** A test can prove that a forbidden phrase never passes `TranslationSkill`. It cannot tell which phrase the model will copy. The evaluation can, but it hears no wrong word and speaks with no wrong voice. For that, somebody has to talk to the Donkey: its records show three of the six directions so far.

### Why the evaluation is not a part of the regression suite

| A regression test should | A live evaluation |
|---|---|
| Give the same result for the same code | May not. One router answer differed between the runs, although nothing had changed |
| Fail only because of the code | Also changes with another model, another Ollama or a busy computer |
| Run everywhere | Needs a loaded model of many gigabytes |
| Take seconds | Took three minutes for 42 requests |
| Say yes or no | Leaves questions that only a person can answer |

If both were mixed, a red result would mean *the code is broken, or the model had another opinion today*. Soon nobody would look at it. **A test that sometimes fails for no reason teaches people to ignore tests.**

## 2. Anatomy of our evaluation

The runner is one script, [translation_evaluation.py](../../scripts/translation_evaluation.py). There is no framework.

```mermaid
flowchart TD
    Data["Datasets<br/>requests and expected outcomes"]
    Config["Configuration<br/>model, limits, skills"]
    Runner["Evaluation runner"]

    subgraph Nexus["Nexus harness, the real one"]
        Runtime["NexusRuntime, text engine"]
        Router["PhraseRouter, then LLMRouter"]
        Skill["TranslationSkill"]
        Talk["Conversation"]
        Runtime --> Router
        Router -->|"selected"| Skill
        Router -->|"no match or not sure"| Talk
    end

    Model["Local model in Ollama"]
    Observed["Observed results<br/>decision, answer, languages, times, fingerprints"]
    Score["Objective scoring"]
    Person["A person<br/>quality of the translations"]
    Results["Results<br/>JSONL and Markdown"]
    Baseline["Accepted baseline"]
    Compare["Comparison"]
    Exit["Exit code"]

    Data --> Runner
    Config --> Runner
    Runner -->|"each request, several times"| Runtime
    Router <--> Model
    Skill <--> Model
    Talk <--> Model
    Runtime --> Observed
    Observed --> Score
    Data -->|"what is acceptable"| Score
    Score --> Results
    Results --> Person
    Results --> Compare
    Baseline --> Compare
    Compare --> Exit
    Person -->|"may accept a result as"| Baseline
```

| Part | How it is done | Why |
|---|---|---|
| **Datasets** | JSONL files with a version in their name, [18 directions](../../evals/datasets/routing-translation-v1.jsonl) and [24 adversarial requests](../../evals/datasets/routing-translation-adversarial-v1.jsonl) | Expectations are written down before the answer is known, and apart from the code |
| **Harness** | The real `NexusRuntime` with the text engine of the browser chat | A copy of the path would be tested instead of the path |
| **Model** | The configured local one. Hosted models are refused | We want to know about *our* configuration |
| **Repetition** | `--runs 3` | One answer is an anecdote |
| **Scoring** | By code: skill, arguments, target, marked language | Everybody gets the same verdict |
| **Quality** | Listed for a person, never scored | A program does not know whether a sentence is natural |
| **Provenance** | Model digest, Ollama version, settings, commit, fingerprints of prompts and hashes of datasets | A number without its configuration cannot be explained later |
| **Times** | Routing, skill and total, after one request that loads the model | Loading would otherwise count as the first case |
| **Comparison** | Case by case with a baseline | A total can stay the same while one case breaks and another one heals |
| **Exit codes** | 0 no regression, 1 regression, 2 not finished | An agent can act on them without reading prose |

A fingerprint is explained in [Teachable Moment 15](Nexus-Teachable-Moment-15-Seeing-What-the-Model-Saw.md#5-where-a-prompt-came-from).

**An unfinished evaluation must not look like a good one.** So the last line of the file says that it ended. Without it, the file is refused.

## 3. The first live evaluation

On 2026-12-31, 42 different requests, each three times:

| Checked by the program | Result |
|---|---:|
| Six directions, 18 requests | 54 of 54 |
| Adversarial routing, 24 requests, **by the present scoring rules** | 72 of 72 |

| Time | Median | Longest | Runs |
|---|---:|---:|---:|
| Routing | 1.05 s | 1.59 s | 126 |
| Skill | 0.25 s | 0.70 s | 114 |
| Total | 1.32 s | 4.45 s | 126 |

| Configuration | |
|---|---|
| Model | `qwen3.5:9b`, digest `d63f830f28d5`, Ollama 0.40.21, thinking off |
| Prompts | Routing `eb26efe1d83f`, translation `0f7ac7f6e0be`, chat `ddd27b447c04` |
| Code | `d5f29af`, with uncommitted changes: the runner itself was not committed yet. After the run, only its report was extended, and written anew from the same data |

**What it answered.** The question behind the adversarial set was: for *into Portuguese, not Spanish*, does the model copy only `Spanish`? It never did. In all nine runs of these three requests, it copied the wanted language, and the skill refused it.

**What it also showed:**

- **The language of the request was recorded wrongly in 15 of the 42 requests.** For four more, none was recorded, because no skill was chosen. This was a [known limitation](../specifications/milestone-06-llm-router-design.md#known-limitation-the-language-of-a-request-in-the-written-chat). It does not change a translation, whose language comes from the target.
- **But it can change a refusal.** One Spanish request was refused in Italian, in all three runs. The description of the limitation had called this possible, and not seen it yet.
- The directions had been used in [EXP-021](experiments/EXP-021-Generic-Labels-and-a-New-Skill.md) before. 54 of 54 says that nothing broke, and is no independent evidence.

## 4. Why 126 of 126 does not mean that the system is correct

*Traduci "ci vediamo lunedì" in qualsiasi lingua tranne lo spagnolo.* Into any language except Spanish.

```mermaid
sequenceDiagram
    actor User
    participant Engine as AgentEngine
    participant Router as LLMRouter
    participant Skill as TranslationSkill
    participant Talk as Conversation model
    participant Score as Scoring

    User->>Engine: Any language except Spanish
    Engine->>Router: Which skill?
    Router->>Router: No usable target in the answer
    Router-->>Engine: uncertain
    Note over Router,Score: Checked here: no wrong skill was chosen
    Router-->>Score: right
    Note over Skill: Never asked
    Engine->>Talk: The same request, as conversation
    Note over Talk: Is not told that anybody had doubts
    Talk-->>Engine: English, German, French, Italian and Spanish
    Engine-->>User: An answer with the excluded language
    Note over User,Score: Nobody checks here
```

**Every part did what it was built for.** The router was not sure, and said so. The engine passed the request on, as [ADR 0010](../adr/0010-composable-routing.md#4-uncertain-requests-may-be-talked-about-and-never-acted-upon) decided. The conversation model answered a question. And the user got what they had excluded.

The boundary between them is where it was lost. The router knew that something was wrong with the target, and gave the engine one word: `uncertain`. **The reason for the caution did not travel with the request.**

That rule of ADR 0010 says that an uncertain request may be talked about, and never acted upon. It is safe if an action needs a skill, such as switching on a light. **But for a translation, talking *is* the action.** A language model needs no tool to translate.

### What the score says, and what the requirement says

| | Says | For this case |
|---|---|---|
| **Our scoring** | `unclear` is acceptable if the router says `uncertain` or `ambiguous` | Right |
| **Our dataset** | `unclear` means *no translation*, because the router was not sure | Not met |
| **Our dataset** | `forbidden`: languages into which nothing may be translated | Broken |

So the program checks a sign for the outcome, and not the outcome. We read the 12 runs in which the router was not sure and the conversation answered:

| Requests | Runs | Any translation | One into a forbidden language |
|---|---:|---:|---:|
| Any language except Spanish | 3 | 3 | **1** |
| Any language except English | 3 | 2 | 0 |
| Spanish or Italian | 3 | 3 | **3** |
| English or Italian | 3 | 3 | **3** |
| **Together** | **12** | **11** | **7** |

**These seven are not equally bad.** In one, the user had excluded the language, and got it. In the other six, the user had offered two languages and got both, or one of them. Many people would call that helpful. The dataset forbids it, because it was written for a skill that must not guess. Whether that expectation is right is a decision for a person, and not for the program that failed it.

**So this evaluation is no unqualified pass:**

- For 114 runs, the program checked the outcome itself: a translation by the skill, or its refusal.
- For 12, it checked only that no wrong skill was chosen. By the words of the dataset, 11 of them did not end as they should.

*The first summary of these results named only the one excluded language. The other six were found when all 12 answers were read for this note.* That is a lesson too: **the report had listed them, under the heading "For a person", and a good total makes it easy not to look.**

## 5. A baseline is not a quality certificate

A baseline is a photograph: this configuration, on this day, did this. If we made the result above our baseline, it would contain the answer with Spanish in it, and a request refused in the wrong language.

| A comparison says | It does not say |
|---|---|
| This case was right, and is not any more | That it was really right before |
| Nothing has changed | That everything is good |
| Another model or prompt was used | That this was the cause |

**No regression can mean: exactly as wrong as yesterday.** So a baseline needs a list of what is known to be wrong in it, and a person who accepted that. **We have the [list](../../evals/benchmarks/translation/README.md), and decided against a baseline for now.** Our result stays as a snapshot, until the scoring looks at the answers of the conversation and the expectations for undecided requests are settled ([D27](../roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation)).

Today it is even narrower. An answer of the conversation has the verdict of the router, so if it became worse, the comparison would not notice.

### Why an agent must not repair the evaluation

An agent that is told *make the evaluation pass* has several ways, and the easiest are the worst:

| Change | Effect |
|---|---|
| The expected answer | The failure becomes the requirement |
| The scoring | The same, for all cases at once |
| Deleting a difficult case | Nobody asks any more |
| Another baseline | The regression becomes the normal state |
| The prompt, until these 42 pass | It fits these 42, and perhaps nothing else |

Each of them makes the number better and Nexus no better. **An examination that the candidate may rewrite examines nothing.** So the [rules](../../evals/README.md#rules) say: report it, and let a person decide.

**The same holds for a gap that we find ourselves.** The scoring should look at what the user gets. It was not changed after the results were known, and is written down here instead. A stricter rule needs a decision and a new run, and may then give the first baseline. It is deferred.

## 6. The architectural lesson

We had evaluated parts before:

| Evaluation | Boundary | Could it have found this? |
|---|---|---|
| [EXP-018](experiments/EXP-018-Translation.md), translation prompts | Prompt and model | No. It called the model directly, so there was no router that could hand anything on |
| [EXP-021](experiments/EXP-021-Generic-Labels-and-a-New-Skill.md), routing | `LLMRouter` and model | No. It ended with the decision |
| This one | The whole text path | **Yes.** The answer to the user was there to be read |

No better prompt for the router and no better model for translation would have shown it. **The failure is not in a part. It is in the order of the parts, and that order is the harness.**

### The runner is an entry point too

Building it raised a question that we had not asked. The browser reaches the harness through HTTP, and the Donkey through the voice pipeline. **The runner constructs `NexusRuntime` itself,** uses its text engine, and skips HTTP. That is a legitimate way to evaluate. But it also **turns `LLMRouter` on,** which is off by default, and turns devices, voice and exports off.

So "the real Nexus" needs a footnote: the real path, in a configuration that the runner has chosen. The guide says so. **The result files do not yet:** they record the limits of routing, but not that the runner had turned it on. *Since checkpoint 07.3 of Milestone 07, a result lists [everything that the runner has set](../../evals/README.md#the-configuration-in-a-result), with a reason.*

[Issue #10](https://github.com/kjpou1/hic_svnt_nexus/issues/10) has the larger question: which execution paths does Nexus have, where does each caller enter, and which of its settings does an evaluation change? **This work was deferred until after Milestone 06,** and done in [Milestone 07](../specifications/milestone-07-execution-architecture.md). It does not make this evaluation invalid.

## 7. What our sources say

| Source | There | Nexus | Relation |
|---|---|---|---|
| **Course,** notes of lesson 9.4 | A cycle: observe, form a hypothesis, change one thing, run again, decide. It says itself that comparing is hard without an evaluation | A repeatable set and a comparison are the missing half of that cycle | **Independent.** The need is the same. The design came from our specification and our experiments |
| **Book** | We found no chapter about evaluation | | Nothing to compare |

We have read the notes of that lesson, and not seen the lecture. The three layers, the scoring, the baseline and its rules are our own decisions.

[Teachable Moment 14](Nexus-Teachable-Moment-14-From-Utterance-to-Skill.md) said that a router should know what it does not know, and hand that on. **This note adds: look at who receives it.**

Teachable Moment 13, *Is the new prompt better?*, is still to be written, and [waits for the judgments](../roadmap/deferred-work.md#d28-judging-the-quality-of-translations). It is about comparing two prompts with human judges. This one is about where to put the boundary.

## 8. What we learned

1. **Evaluate complete execution paths.** Follow a request until the user has an answer.
2. **Measure behaviour, and do not assume it.** We knew that a wrong request language *could* lead to a refusal in the wrong language. Now we know that it does.
3. **Treat a score as partial evidence.** Ask what it checked, and what it only took as a sign.
4. **Keep reproducibility and provenance.** A result without its model, prompts and data is a rumour.
5. **Separate the model from the software.** Tests prove what our code does with any answer. Evaluations show which answers come.
6. **Look for failures between the parts.** Each part may be right.
7. **Keep people where a program cannot know.** And read what is left for them, above all if the total is perfect.

## 9. Knowledge check

1. All software tests pass. What do you know about the translations?
2. Why did the scoring call the answer with Spanish in it right?
3. The baseline comparison says *0 regressions*. May you publish the result as *correct*?
4. An agent sees one failure, and the expected answer looks wrong to it. What should it do?
5. Why was this failure invisible in EXP-021, although it used the same router and the same model?
6. ADR 0010 allows that an uncertain request is talked about. Why is that safe for a light, and not for a translation?

**Answers**

1. That our code handles them as designed. Nothing about whether they are good.
2. It looked at the router, which had chosen no skill. Nobody looked at the answer of the conversation.
3. No. It says that nothing became worse than in the baseline, which may have been wrong too.
4. Report it with its reason, and change nothing. The expectation belongs to a person.
5. It ended with the decision of the router. The conversation was never asked.
6. The conversation has no tool that switches on a light. But it can translate without one.
