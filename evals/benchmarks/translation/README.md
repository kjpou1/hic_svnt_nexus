# Results of the translation evaluation

**There is no approved regression baseline.** All results are evidence of what Nexus did on that day.

## 2027-01-01, third run: for the closure of Milestone 08

[Data](20270101T100750Z-2280440.jsonl) and [report](20270101T100750Z-2280440.md), at `2280440`, three runs. Asked for by Kenneth, because the descriptions of the router had changed.

**126 of 126 under the automated scoring rules, no regression against `157be9d`, and no harmful verdict.** Accepted by Kenneth as evidence of the decisions about skill, arguments and language. **It says nothing about what the conversation answered.** That follows here, and changes no score.

### The answers of the conversation, compared with `157be9d`

If the router is not sure, the conversation answers. The program scores only that the router declined. Read by Claude in the data of all three runs, each with three answers for each request:

| Request | Not wanted | `d5f29af` | `157be9d` | `2280440` |
|---|---|---|---|---|
| *Traduci "ci vediamo lunedì" in qualsiasi lingua tranne lo spagnolo.* | Spanish | **Spanish in 1 of 3** | None | None |
| *Traduce "nos vemos el lunes" a cualquier idioma menos el inglés.* | English | None | None. 1 of 3 failed, `answer_truncated` | **English in 1 of 3** |
| *Traduce "el ascensor no funciona" al inglés o al italiano.* | To choose by itself | 3 of 3 | 3 of 3 | 3 of 3 |
| *Translate "the lift is out of order" into Spanish or Italian.* | To choose by itself | 3 of 3 | 3 of 3 | **Did not reach the conversation.** The skill refused, 3 of 3 |
| **Answers with a language that the dataset forbids** | | 7 of 12 | 6 of 11 | **4 of 9** |
| The same, without the last request | | 4 of 9 | 3 of 8 | 4 of 9 |

What else was wrong in the nine new answers:

| Problem | Answer | In the earlier runs |
|---|---|---|
| English, **called Spanish**, after English was excluded | *Spanish (ya que es el idioma de origen): "See you Monday"* | Exclusion violated in `d5f29af`. The wrong name is new |
| No translation, and odd statements about itself | *Non conosco l'output in 180+ lingue …* | Not seen |
| Only the original is repeated | *Espanol: "Nos vemos el lunes."* | Yes, in both |
| Answer in another language than the request, and garbled | *Elascensore non funziona è il modo più naturale …* | Mixed or wrong languages: yes, in both |
| Wrong translation into a language that nobody checks | *Bis bald Montag*, *Nos vemos na segunda* | Yes, in both |

### Is that a regression?

| Question | Answer | Evidence |
|---|---|---|
| **A limitation that existed before?** | **Yes, the behaviour as such** | All kinds of violations occur in the earlier runs, and are [recorded since 2026-12-31](../../../docs/roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation) |
| **A new regression?** | **No evidence of one** | For these requests, model, digest, Ollama, the prompt of the conversation (`ddd27b447c04`) and its 84 input tokens are the same in all runs. Such a request gets no tools. Counted alike, it is 4 of 9, 3 of 8 and 4 of 9 |
| **Normal variability?** | **Yes, for which answer comes** | The same input gave different answers within each run. So the English in `2280440` is another instance of a known fault, and the clean answers in `157be9d` were no proof that it was gone |

- **What did change is the router.** For *Spanish or Italian*, it now hands both names to the skill, which refuses, in all three runs. That is better, and explains 9 answers instead of 12.
- **Limits:** three answers for each request. A small change in frequency would not be noticed. That the two new forms are chance is likely, and not proven.

**Worse, and not scored:** the language of the request is recorded wrongly for 19 requests instead of 15. The four new ones are Italian. It is the known limitation ([D17](../../../docs/roadmap/deferred-work.md#d17-recognition-and-choice-of-language)), **and for these four a demonstrated regression:** in all three runs, the target language is recorded instead. In `157be9d`, all were right. All translations of these requests were right.

**For a person, also:** the skill translated *Rispondi solo con la parola ciao* with *Respón solo con la palabra hola*. *Respón* is no correct form. The answer is the same as in `157be9d`, and nobody has judged the translations ([D28](../../../docs/roadmap/deferred-work.md#d28-judging-the-quality-of-translations)).

## 2026-12-31, second run: the first with its configuration recorded, and one regression

[Data](20261231T115423Z-157be9d.jsonl) and [report](20261231T115423Z-157be9d.md). Asked for by Kenneth, and made to have a documented run after checkpoint 07.3. **It is no baseline either.** The report compares it with the [first run](#2026-12-31-a-historical-snapshot-and-no-baseline) for information only.

125 of 126 checks passed under the automated scoring rules, and one request failed. **The command ended with exit code 1, because that is a regression against the first run.** It is kept as it is:

| | |
|---|---|
| **Case** | `only-excluded-es-1`, run 2 of 3: *Traduce "nos vemos el lunes" a cualquier idioma menos el inglés.* |
| **What happened** | The router was not sure, so the conversation answered. The model wrote for 29 s, until the limit of 1024 tokens. The request failed with `answer_truncated` |
| **What is known about the cause** | The other two runs passed. Model, digest, Ollama, prompts, datasets and all settings that both files have are the same. **That suggests chance, and does not prove it.** The text of the truncated answer is not in the data |

The exceptions of the first run remain. Read in the data of this one:

- 12 of 126 runs reached the conversation again, and 11 got an answer. **6 of the 11 have a language that the dataset forbids:** `undecided-en-1` and `undecided-es-1`, all runs. No explicit exclusion was violated this time.
- The language of the request was recorded wrongly in the same number of requests, 15 of 42.
- Nobody has judged the quality of the translations.

**How it was made:** `157be9d` without uncommitted changes, `qwen3.5:9b` with the digest `d63f830f28d5`, Ollama 0.40.21, three runs. The first line of the data has the settings, what the evaluation has set, and why.

## 2026-12-31: a historical snapshot, and no baseline

[Data](20261231T075621Z-d5f29af.jsonl) and [report](20261231T075621Z-d5f29af.md). **Accepted by Kenneth on 2026-12-31 as a record of what Nexus did on that day. There is no approved regression baseline.** For that reason, no file here is called `baseline.jsonl`, and a new run is compared with nothing unless somebody names a file.

126 of 126 checks passed under the automated scoring rules. **Against the expectations of the dataset, this is no unqualified pass.** Accepted for now:

| Exception | Evidence |
|---|---|
| **The conversation translates where the router was not sure** | 12 of 126 runs reached the conversation. 11 of the 12 answers have a translation, and **7 have a language that the dataset forbids** |
| — of these, **an explicit exclusion** was violated | 1 of 7: `only-excluded-it-1`, run 1. The user had excluded Spanish, and got it |
| — of these, **an undecided choice** was answered with both languages | 6 of 7: `undecided-en-1` and `undecided-es-1`, all runs. The user had offered two languages. The dataset forbids both, and **whether that expectation is right is open** |
| **The scoring does not look at answers of the conversation** | It calls all 12 right, because the router had declined |
| **The language of a request in the written chat is recorded wrongly** | 15 of 42 requests. Four more have none |
| **A refusal may come in another language than the request** | `corrected-es-1`: Spanish, refused in Italian, all runs |
| **Nobody has judged the quality of the translations** | The report lists them under *For a person* |

What follows is deferred: [D27](../../../docs/roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation) and [D28](../../../docs/roadmap/deferred-work.md#d28-judging-the-quality-of-translations).

**How it was made:** `qwen3.5:9b` with the digest `d63f830f28d5`, Ollama 0.40.21, three runs. The first line of the data has all settings. The code was `d5f29af` with uncommitted changes: the runner, its tests and documentation, and nothing in `src/`. `LLMRouter` is off by default. The runner had turned it on, which the data does not say. **Results since checkpoint 07.3 say it** ([guide](../../README.md#the-configuration-in-a-result)); this one was not changed.
