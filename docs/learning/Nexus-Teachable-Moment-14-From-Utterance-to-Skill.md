# Nexus Teachable Moment 14 — From an utterance to a skill

**Date:** 2026-12-30  
**Milestone:** 06 — Prompt Architecture and Model-Assisted Skills  
**Checkpoint:** begun before 06.3. Extended with 06.5, when translation got its first slots  
**Status:** Living learning document. **[A model as a router](#a-model-that-fills-in-a-form) is built, was tried live with the Donkey, and was [evaluated](Nexus-Teachable-Moment-16-Evaluating-the-Agent-Harness.md) on 2026-12-31 for translations only.** The [specification](../specifications/milestone-06-prompt-architecture.md) is authoritative.

**Kind of evidence:** our router, run without a model on the questions of [EXP-019](experiments/EXP-019-Tool-Calling.md) and [EXP-020](experiments/EXP-020-Date-and-Time-in-the-Prompt.md), and the results of both. And the records of four live requests. **Semantic routing with embeddings was read about, and never tried in Nexus.**

> **Earlier discussions.** Kenneth discussed semantic routing in ChatGPT, with two references: [Routed](https://github.com/bshea-1/Routed) and [semantic-router](https://www.aurelio.ai/semantic-router). They are not recorded in our repository, and this note does not retell them. **The research now has its own project, `decision-routing-lab`,** see [section 6](#6-semantic-routing).

*What time is it?* is answered at once, and always rightly. *Hey, what time is it?* goes to a model that has no clock.

> **The main lesson: understanding a request is several decisions, and each has its own way to fail. A router should know what it does not know, and hand that on.**

## 1. The words

| Word | Meaning | Example |
|---|---|---|
| **Utterance** | What somebody really said or wrote | *Come si dice "il mare" in inglese?* |
| **Intent** | What is wanted, without the wording | Translate |
| **Slot** | A detail that the intent needs | Text: *il mare*. Target: English |
| **Routing** | Choosing who handles it | The skill `translation` |
| **Rejection** | Finding that nobody here fits | *Tell me a joke* → the model |

One intent has countless utterances, and similar utterances may have different intents:

| Utterance | Intent |
|---|---|
| *What time is it?* | Tell the time |
| *What time is it in Tokyo?* | Tell the time, **with a slot** that our skill does not know |
| *How do you say "what time is it" in Italian?* | Translate |
| *What time does the pharmacy close?* | Something else |

All four contain *what time*. **A search for keywords would send all of them to the clock.**

## 2. Why it matters in an agent harness

- **Two kinds of error, with different prices.** A *missed* request goes to the model: slower, and often without an answer. A *wrongly caught* one gets a confident answer to a question that nobody asked.
- **A decision before the model costs nothing.** In [EXP-014](experiments/EXP-014-Household-Languages.md#waiting-time), a skill answered in 2.1 s, and the model in 3.0 s.
- **Slots decide what may be done.** For *delete the second one*, the intent is harmless to recognize, and the slot is not.

## 3. What our sources say

In the parts of the course and the book that we read, **the model decides everything.** It sees the descriptions of the tools and chooses. Intent and slots are then one step: the name of the tool, and its arguments. We found no router before the model in either.

They are built for strong models and for work that takes minutes. Nexus has a small model and a person who waits for a voice.

## 4. How Nexus handles it today

`PhraseRouter` in [router.py](../../src/hic_svnt_nexus/harness/router.py):

```python
text = normalize(context.text)
for rule in self._rules:
    if rule.pattern.fullmatch(text):
        return rule.call
return None
```

- **`fullmatch`:** the whole request must fit, and not a part of it. This is what keeps Tokyo away from the clock.
- **`rule.call` is fixed.** The *utterance* chooses the intent, and the only detail, `{"query": "time"}`, was written by us. **There are no slots.**
- **`None` is an honest rejection.** It leads to the model.
- The rules of a language also tell the language of the request, which is a kind of slot too.

## 5. What we measured

The same router, offline:

| Questions | Caught | Rightly |
|---|---:|---|
| Need the clock, 12 | **6** | All |
| Need a calculation with today's date, 5 | 0 | Rejection is right, because the skill cannot do it |
| Traps, such as Tokyo or a translation, 7 | **0** | All |
| Nothing to do with time, 20 | **0** | All |

**Never wrong, and half blind.** Not caught are *Hey, what time is it?*, *What time is it, Nexus?* and *Che ora sono?*, which Kenneth's household [really said](milestone-04-engineering-findings.md#5-the-language-is-sometimes-wrong). These 44 questions were written by us, so the numbers say nothing about real use.

The model as a router, in [EXP-019](experiments/EXP-019-Tool-Calling.md), with the tools described and without thinking, had the same character: **0 of 120 unnecessary calls, and 33 of 60 needed ones.** But it fails in a different way. The router says *I do not know this one*. The model tells an invented time. And it was worst at the plainest questions, which the router knows best. **The two do not merely follow each other. They complete each other.**

## 6. Semantic routing

Between exact phrases and a whole model there is a third way. An **embedding** turns a text into a list of numbers, so that texts of similar meaning are near each other. For each route one writes example utterances. A request goes to the route with the nearest examples, if they are near enough.

Kenneth's two references show two forms of it. We read their descriptions and tried neither, so **the figures are claims of their authors:**

| | [semantic-router](https://www.aurelio.ai/semantic-router) | [Routed](https://github.com/bshea-1/Routed) |
|---|---|---|
| **For** | Decisions before a model or agent | Choosing among many Agent Skills in coding tools |
| **Signals** | Nearness to example utterances | Nearness, **and** shared words (BM25), **and** exact names, added up |
| **Rejection** | Below a threshold: `None` | A lower limit if words are shared, and a stricter one if only nearness speaks for a skill |
| **Claims** | A decision in milliseconds | Below 20 ms. The right skill first in 73 % of 190 own cases, and none of 60 traps caught |
| **Lesson for us** | `None` is a proper answer, and the threshold needs labelled requests, among them some that fit nowhere | **Nearness alone deserves less trust than nearness with shared words.** Wrong catches and wrong refusals are measured separately |

*Versions differ:* the website shows 0.1.16. In the repository that we read, version 1.0 is described as a new design with calibrated confidence. It removed *dynamic routes*, which let a language model fill the slots. **So intent and slots are separate there too.**

### The separate research

`decision-routing-lab` is an independent project. It compares rules, embeddings, specialized decision models and language models as classifiers: accuracy, declining, waiting time, resources, in English, Italian and Spanish. It started from our 33 of 60 in EXP-019 and shares no code with Nexus. Its first pilots with embeddings and with a small decision model were accepted as results on 2026-12-30, and not as good enough. In one of them, rules handled 58 % of the supported requests and embeddings 62 %, **and they failed on different ones.** The Italian and Spanish data still wait for review. The details belong there, and Nexus only refers to them.

**Nexus does not implement semantic routing in Milestone 06,** and translation does not wait for it.

### What to compare

| | Phrases | Embeddings | A model with tools |
|---|---|---|---|
| New wordings | No | Yes | Yes |
| Rejection | Certain | A threshold, which must be calibrated | It decides, and may invent |
| Slots | If the pattern takes them | **No.** Nearness finds an intent, and no details | Yes, as arguments |
| Several languages | A rule for each | If the embedding knows them | Yes |
| Can be explained | Fully | By the nearest example | Hardly |
| Needs | Nothing | An embedding model, examples, calibration | The model |

**The special danger is the table of section 1.** *What time is it?* and *What time is it in Tokyo?* mean nearly the same and need different answers. *Hypothesis: nearness of meaning will confuse just the requests that `fullmatch` keeps apart today.* Such pairs, and not easy examples, would tell whether a semantic router is safe for Nexus.

## 7. Slots: the next step

Translation needs two, the text and the target. `normalize()` shows why this is more than a longer pattern:

| Request | After `normalize()` |
|---|---|
| `How do you say "Let's eat, Grandma!" in Italian?` | `how do you say let's eat grandma in italian` |
| `How do you say 7:45 in Spanish?` | `how do you say 7 45 in spanish` |
| `Come si dice "how do you say hello in Spanish" in italiano?` | `come si dice how do you say hello in spanish in italiano` |

1. **What helps to recognize the intent destroys the slot.** Grandma is eaten, and the time is no time any more. So the intent may be found in the normalized text, but the slot must come from the original.
2. **Slots may contain anything,** even another request. The last line has two targets, and only the outer one counts.
3. **A slot is data.** Once taken out, it goes to the model as text, with all that [Teachable Moment 09](Nexus-Teachable-Moment-09-Instructions-and-Data.md) says about it.
4. **A slot can be missing or unknown.** *How do you say beach?* has the intent, and no target. In [EXP-018](experiments/EXP-018-Translation.md#5-without-a-supported-target), the model never asked for it.

## 8. Layers

```text
utterance
   │
   ▼
1. exact phrase ──────────► skill            certain, at once, no model
   │ None
   ▼
2. pattern with slots ────► skill            certain intent, slots checked by code      (06.5)
   │ None
   ▼
3. nearness of meaning ───► skill, or ask    probable, needs a threshold      (researched elsewhere)
   │ None
   ▼
4. model ─────────────────► answer, or tool  general, may invent       (tools: Milestone 08)
```

Each layer takes only what it is sure about, and hands on the rest. The order is from cheap and certain to dear and general. This works only **if each layer can really reject.** One that always answers makes all layers behind it unreachable.

**Not every problem needs a layer.** [EXP-020](experiments/EXP-020-Date-and-Time-in-the-Prompt.md) gave the model the current moment. *What year is it?* and *Is it past noon yet?* were then answered rightly without recognizing any intent. For a fact that the harness knows anyway, context can replace routing. For calculated dates it did not: about half were wrong.

| Alternative | For | Against |
|---|---|---|
| More phrases | Certain | Endless, for each language |
| Only the model | One mechanism | Loses what is certain today |
| Layer 3 now | Catches new wordings | A new model and calibration, without real requests to measure with |
| **Collect real requests first** | Shows which layer is missing | Needs time, and consent to keep the text |

## 9. A chain of routers

The layers of section 8 need a form in code. Four known ideas give it. *Accepted and built on 2026-12-30: [design](../specifications/milestone-06-routing-design.md), [ADR 0010](../adr/0010-composable-routing.md), [router.py](../../src/hic_svnt_nexus/harness/router.py). Phrases are the only member so far, so everything about other members was tested with invented routers. With the Donkey, Kenneth checked both ways that exist: a skill for the time, and no match, then the model, for the capital of Portugal.*

### Four ideas

| Idea | In general | Here |
|---|---|---|
| **Strategy** | Several ways to do the same job, behind one interface | `PhraseRouter` today, a decision model perhaps later. Both are a `Router` |
| **Dependency inversion** | The important part defines what it needs, and the details follow | The harness defines `Router`. The runtime chooses one and hands it over. The engine never asks *which* |
| **Chain of Responsibility** | A request goes along a line until somebody takes it | The routers in their order |
| **Composite** | A group can be used like a single one | The chain is itself a `Router`. So the engine does not notice that there are several |

Chain of Responsibility describes **how the routers work together**, and Composite **why the engine need not know.** A list of routers inside the engine would have the first without the second, and each new rule for falling back would change the engine.

**Our chain departs from the usual form in one point.** There, each member knows the next one and decides whether to hand on. Here, no router knows that it has a neighbour. It only says what it found, and the chain decides what follows. So each can be tested alone, and the same router can stand in two chains with different rules.

### Five ways to say no

`None` is enough for one router. In a chain it is not, because **the next step depends on why there is no answer:**

| Reason | Meaning | Next router? |
|---|---|---|
| `no_match` | I have no opinion | Always |
| `unsupported` | I am sure that nobody can | **Never** |
| `uncertain` | I have an idea and do not trust it | Only if the chain says so |
| `ambiguous` | Several fit | Only if the chain says so |
| `failed` | I could not even think about it | Only if the chain says so |

Suppose that a good classifier decides: *Order a pizza* is nothing that Nexus can do. If this looked like `no_match`, a weaker router behind it would be asked, find *order* near *shopping list*, and write *pizza* on it. **A chain that ignores a definite no is only as careful as its most careless member.**

`failed` has a trap of its own. If each error silently leads to the next router, a service can be down for weeks, and Nexus only seems a little less clever. So handing on has to be written down, and it stays visible in the records.

A **defect** is something else again. A programming error is no result, and the chain does not catch it.

### Talking is not acting

`uncertain` and `ambiguous` end in general conversation for now. That is harmless only because our model **cannot do anything.** Imagine Milestone 08, with tools for it: the router says *I am not sure whether the lamp is meant*, the model gets the request, and switches the lamp. The careful *no* of one part would have become an action through another door.

Kenneth therefore made it a rule: **a fallback must not become another way to an action.** Today the structure guarantees it, and Milestone 08 has to.

### What a record of a chain needs

Suppose that a chain of three always ends well, with a call from the third router. From the final result, it looks perfect. The attempts could show that the first is down since Tuesday, and that the second is unsure each time and costs 300 ms.

So each attempt has a name, an outcome, a duration, and **why the chain went on or stopped.** The last one is no repetition of the outcome: `uncertain` with `stopped_by_policy` and `uncertain` with `chain_ended` look the same to the user, but the first says that nobody else *was allowed* to be asked, and the second that nobody else *was there*. Only the second is an argument for another router.

And the record keeps what the router said, not what was done about it. When the model answers an `uncertain` request well, the record still says `uncertain`. Otherwise each good fallback would hide a weakness of the router.

**A record that nobody can see is only half of it.** The attempts were in the file from the beginning, and Kenneth did not find them on the Activity page. The API between passes on only the fields that it names, which protects privacy, and it silently dropped the new ones. All tests were green, because each looked at its own part. Follow a new field from where it arises to where a person reads it.

### What the code taught us

- **The chain needs no `try`.** Because expected failures are results, there is nothing to catch, and cancelling a run works without a line of code for it.
- **`assert_never` keeps the list of reasons honest.** Whoever adds a sixth gets an error from Pyright at the place where the engine must decide about it.
- **Types protect only code that is checked.** Our first version read the decision a second time while writing the record. A router that returned the old type then broke the record as well, after the run was over. Now it is read once, inside the limits of the run.
- **Tests of a chain are easy, and easily empty.** We put in eight defects on purpose, such as letting `unsupported` go on. All were found. Without that, green tests would only say that nothing crashed.

### What Claude Code does

It has no router before the model. We looked for the same *structure*, and found it at another place:

| *Claude Code from Source* | In Nexus | Relation |
|---|---|---|
| **Chapter 6, resolution of permissions.** Hook, rules, the tool's own check, mode, question to the user, classifier. Most tools return `passthrough`, which is no opinion. An earlier `allow` or `deny` is final | `no_match` goes on, `unsupported` and a call are final | **Directly inspired,** and **adapted:** there it decides whether an action is allowed, here which one is meant |
| The same chain: fixed rules first, a classifier last, and that one in two stages, the slower for ambiguous cases | Phrases first, models later | **Parallel.** Nexus had its order before we read this |
| **Chapter 6, careful defaults.** A tool that does not say that it may run in parallel does not | A step that does not say that it passes on `uncertain` stops | **Directly inspired** |
| **Chapter 6, one registry** is the only source of all tools. Their schema both informs the model and checks its answer. Their order is fixed, for the cache | Skills will describe their arguments once, for routers and tools | **Adopted as a rule,** not built. The lab still measures which form is needed |
| **Chapter 5, typed reasons.** The loop ends with one of ten named reasons, and each repetition says why it goes on, which tests check | A named reason instead of `None`, and `then` for each attempt | **Adapted** |
| **Chapter 5, narrow injection.** Four dependencies are handed in, so that tests can replace them | The router is handed in | **Parallel.** Exists since Milestone 02 |
| **Chapter 5, recovery.** Errors that may be solved are held back from the user. Every retry has a limit | A passed-on `failed` appears only in the records. Each router is asked once | **Adapted.** Without retries, no counter is needed |
| **Chapter 5, the loop.** The model chooses tools again and again until it is done | One decision before the run acts | **Departed,** see section 3. The loop is Milestone 08 |

`uncertain` and `ambiguous` as separate reasons, the rule for the end of the chain, and routers that do not know each other come from **neither chapter.**

### What it costs

One more type, one class, and a policy that somebody must think about. In return, a chain can be explained: *phrases had no opinion, the classifier was sure.* **The chain does not make a weak router better.** Whether several layers beat the best single one is a question of measurement, and the lab has not answered it yet.

### A model that fills in a form

*Built on 2026-12-30 and off by default: [design](../specifications/milestone-06-llm-router-design.md), [ADR 0012](../adr/0012-model-assisted-routing.md), [llm_router.py](../../src/hic_svnt_nexus/harness/llm_router.py). **Tried live by Kenneth with four requests, and not evaluated.** The numbers in the next paragraph are development data of the separate `decision-routing-lab`.*

The same model called the clock in 33 of 60 runs when it was free to do so, and chose the right tool in 48 of 54 when it had to pick one label from a list. **Those were different questions, so this is no fair race.** But the tasks differ: *Do you need help?* invites the answer *no*. *Which of these is it?* does not.

So the model gets a form, and has to fill it in. The architecture has diagrams of [the parts](../architecture.md#inside-llmrouter) and of [one request](../architecture.md#one-request-from-routing-to-execution).

```json
{"intent": "translation", "language": "en",
 "arguments": {"text": "Good morning", "target_language": "Italian"}}
```

**Who writes the form?** My first design had a list of finished calls: *time*, *date*, *weekday*. It was simple, and right for the one skill that we had. Kenneth rejected it with one question: what happens with translation? Its text is different each time, so no list can hold it. **A design for the only example that exists is a design for that example.** Now each skill declares its arguments, and the router makes the form from them. A test proved it with a translation skill that exists only there, and on 2026-12-31 [the real one](../specifications/milestone-06-llm-router-design.md#11-how-translationskill-was-added) did.

**This is no tool calling.** The model must choose exactly one label, writes its choice as text, and never learns what came of it. A tool is an offer that it may ignore, and its result comes back. [The two compared](../specifications/milestone-06-llm-router-design.md#constrained-classification-and-not-tool-calling), and [how the prompt is built](Nexus-Teachable-Moment-11-A-Prompt-Is-Built.md#a-second-prompt-built-from-other-parts).

**Four lessons:**

1. **A constrained answer is not a checked answer.** The schema shapes what the model writes. It does not make it finished or right.
2. **Doubt needs no number.** Our model gives no confidence, and a number that it writes would be one more invention. But a missing argument is visible doubt. So is a text that does not stand in the request.
3. **Check what can be checked.** Models in the lab filled gaps with inventions. For copied text, a single comparison finds this. For a value from a list nothing does, because each looks equally possible. Whoever writes the skill has to know the difference. **We learned it again in [EXP-021](experiments/EXP-021-Generic-Labels-and-a-New-Skill.md):** with a list of three languages, *into Portuguese* became Spanish. Now the target is a copied text.
   **And a copied text can still say the opposite.** *Portuguese, not Spanish* stands in the request, and our skill found *Spanish* in it. A review noticed that. Now every word must be known, and not only one of them. If the model copies just *Spanish*, nothing notices it, so [the evaluation has to ask](../specifications/milestone-06-prompt-architecture.md#8-evaluation).
4. **Two things with the same name need two places.** *Translate Good morning into Italian* is an English request about Italian. If both languages were called `language`, Nexus would sooner or later answer in the wrong one.

**What four live requests taught.** Kenneth spoke to the Donkey, and the [records](../specifications/milestone-06-llm-router-design.md#13-live-verification) show the price of each decision:

- **The fixed beginning of a prompt pays off.** The first two decisions read all of their 300 tokens. The next two reused 280 of them, and reading took 0.1 s instead of 0.55 s.
- **And it costs somebody else.** The conversation that followed reused nothing, although it had three earlier turns. The likely reason: router and conversation share one place in the memory of the model, and each pushes the other out. A measurement of the router alone would never have shown this. **Measure a new part together with its neighbours.**
- **Loading the model took 4.5 s of the first 5.8 s.** A limit for a decision that looks generous at 0.6 s has to survive this case too.

**It works** is what four requests can show. **How often it is wrong** needs many, with an expected answer for each.

**Relation to the sources:** that one declaration both informs the model and checks its answer is the rule of chapter 6, **adapted.** There, the model chooses freely among tools, in a loop. A form for one decision comes from the lab, and is **independent** of course and book. So is the check against the words of the user.

### Where the time goes

Five voice turns of one day took 6 to 9 s until the answer. The records name the time of each stage: recognition 1.5 to 2.9 s, synthesis 3.9 to 6.8 s, **routing and skill together at most 0.01 s.** So nobody has to guess whether the new chain slowed Nexus down. It did not, and the speech is [investigated on its own](../roadmap/deferred-work.md#d23-distorted-and-slower-speech). A router with a model will change this number, and then the duration of each attempt shows by how much.

## 10. The accepted design

**Accepted before, and still valid:** the router comes before the model, and the whole request must match ([ADR 0002](../adr/0002-harness-execution-architecture.md)).

**Accepted on 2026-12-30,** and built:

- The chain of section 9, with five reasons for having no answer. Defects stay exceptions.
- It stops at doubt and failure, unless a step says otherwise.
- `uncertain` and `ambiguous` may be talked about, and never acted upon. The original outcome is recorded.
- Each attempt is recorded, with the reason why the chain went on or stopped.

**Answered in 06.5:** no rule takes slots from a text. The model copies them, and code compares them with the original.

**Open:** how a tool and the router share one skill (Milestone 08); whether layer 3 is needed at all, which the separate research may inform.

## 11. Rules that follow

**Test a router with requests that it must refuse.** Those that it must catch are the easy half.

**Recognize in the simplified text, and take from the original.**

**Prefer a miss to a wrong catch,** as long as something sensible stands behind the router.

**Say why there is no answer.** Whoever comes next needs the reason.

**A fallback may do less than the way it replaces, and never more.**

## 12. Where these ideas come from

| Part | Relation |
|---|---|
| Router before the model, whole request | **Departed** from course and book, for a small model and voice |
| Intent, slot, utterance | Common terms of dialogue systems. **From neither source** |
| Layers that hand on | **Independent** for our two present ones. The README of semantic-router describes a similar chain, read afterwards. The research project plans to test layers |
| Chain with reasons | See the table in [section 9](#9-a-chain-of-routers) |
| Layer 3 | **Not decided.** semantic-router and Routed are the references |

## 13. Knowledge check

1. Why does Nexus use `fullmatch`, although it misses so much?
2. The router and the model both find about half of the requests for the clock. Why is that not the same result?
3. Why can nearness of meaning not fill a slot?
4. What happens to the layers behind a router that never rejects?
5. When is it better to put a fact into the prompt than to recognize the question?
6. Why must `unsupported` never lead to the next router, and `no_match` always?
7. Which part of the design is Composite, and which is Chain of Responsibility?
8. Why does the chain not catch exceptions?
9. Two requests ended as `uncertain`, one with `stopped_by_policy` and one with `chain_ended`. What do you learn from the difference?
10. The model answers with a valid form and a `target_language` that the user never named. Why does our check not find it, and why would it find an invented text?

<details>
<summary>Answers</summary>

1. A wrong catch answers another question with full confidence. A miss still reaches the model.
2. The router's misses are handed on. The model's misses mostly become invented answers. And they miss different questions.
3. It compares the whole text with examples and gives one number. It does not say which words are the target.
4. They are never reached.
5. If the harness knows the fact anyway, it is short, and stating it is enough. If something must be calculated from it, code should do that.
6. `unsupported` is a decision, and a weaker router could only spoil it. `no_match` is the absence of one.
7. Asking in order until one decides is the chain. That the whole is again a `Router` is the composite.
8. An expected failure is already a result. What is left are defects and cancellations, and hiding either would be wrong.
9. In the first case another router may exist and was not allowed to help. In the second there was none, so one more might help.
10. The text can be compared with the request. A value from a list is allowed in any case, and nothing shows whether the user meant it.

</details>
