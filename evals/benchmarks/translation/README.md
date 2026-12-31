# Results of the translation evaluation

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
