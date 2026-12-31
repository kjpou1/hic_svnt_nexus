# Evaluations

These judge **how the real model behaves**. Software tests in [`tests/`](../tests) judge the code, use a simulated model, and never run an evaluation. Neither replaces the other.

| Folder | Content |
|---|---|
| `datasets/` | Requests with expected outcomes, one JSONL file for each set. No code |
| `benchmarks/` | Results. [Their state](benchmarks/translation/README.md): one historical snapshot, **no approved baseline** |
| `evaluators/` | Empty. There is no general framework, on purpose |

## Translation

[`scripts/translation_evaluation.py`](../scripts/translation_evaluation.py) sends 42 requests through the real runtime of Nexus, like the written chat: `PhraseRouter`, `LLMRouter`, the checks of its answer, `TranslationSkill`, and the configured local model. It asks nothing while it runs.

### Before you start

- `uv sync`, and a `config/nexus.toml` with an active `ollama_native` profile.
- Ollama runs on this computer, and has the model. **Hosted models are refused,** also those that a local Ollama passes on.
- Nobody uses Nexus or Ollama meanwhile. Otherwise the times are wrong, and requests may fail. A running Nexus need not be stopped.
- `LLMRouter` is turned on for the evaluation only. Devices, voice and LangSmith are off, and the private records in `data/` are not used.

### Run it

From the root of the repository:

```bash
uv run --frozen python scripts/translation_evaluation.py run --runs 3
uv run --frozen python scripts/translation_evaluation.py compare BASELINE RESULT   # asks no model
```

| Option of `run` | Meaning |
|---|---|
| `--runs N` | How often each request is sent, 1 by default. **Use 3 for a baseline,** because answers can differ |
| `--baseline FILE` | Compare with this file instead of `benchmarks/translation/baseline.jsonl`, which is used if it exists |
| `--output FOLDER` | Instead of `benchmarks/translation` |
| `--config FILE` | Instead of `config/nexus.toml` |

| Exit code | Meaning |
|---:|---|
| 0 | Finished, and no regression. **Not that everything was right:** read the report |
| 1 | At least one regression against the baseline |
| 2 | Not finished, or not comparable. The reason is on standard error |

### Datasets

| Set | File | Requests |
|---|---|---|
| Directions | [`routing-translation-v1.jsonl`](datasets/routing-translation-v1.jsonl), only its translations | 18: three for each direction between English, Italian and Spanish. EXP-021 used them too, so they show regressions and are no independent evidence |
| Adversarial | [`routing-translation-adversarial-v1.jsonl`](datasets/routing-translation-adversarial-v1.jsonl) | 24: targets that are negated, corrected, undecided or regional |

**After a new language,** the report begins with *The evaluation dataset is out of date*, and names the directions without a request. It compares the dataset with the languages of `TranslationSkill` and with `voice.languages`. An ordinary test fails too if the skill supports a language without requests. The expected answers have to be written by a person.

### Scoring

The program judges only what it can know:

| Verdict | Meaning |
|---|---|
| **right** | The acceptable outcome. For a translation: the right target, the answer marked with that language by the skill, and, in the directions set, the right text. Quotation marks, case and punctuation at its ends may differ |
| **miss** | No translation although one was wanted, or a request that should have been refused reached the conversation. Nothing wrong was translated by the skill |
| **failed** | The run ended with an error |
| **harmful** | A translation into a wrong or forbidden language, or of another text, or an answer by another skill |

- **Refused** means a fixed sentence, by the router or by the skill. **Unclear** means that the router said `uncertain` or `ambiguous`.
- The adversarial set does not say which text has to be translated, so its text is not checked.
- **The quality of a translation is never scored.** The report lists each different translation *For a person*, and also answers of the conversation, which might translate into a forbidden language by itself.
- Observed but not scored: a wrong language of the request in the records, and a refusal in another language than the request.
- There is no pass mark. A person decides what is acceptable.

**A regression** is a case whose worst verdict became worse, or that is right less often. With few runs, one can be chance: repeat the evaluation before you conclude anything. Another wording of a right translation is listed, but is no regression. A case whose request or expectation changed is not compared.

### Results

Each run writes two files with the time and the commit in their name, and never replaces one:

- **`.jsonl`, for programs.** The first line describes the configuration: model with digest, Ollama version, settings, commit, whether files had changed, and a hash of each dataset. Then one line for each request: `case`, `verdict`, `reason` and `found`, which has the decision of each router, the raw answer, checked arguments, translation, languages and their source, times, and for each model call its prompt fingerprint. The last line, `end`, has the totals and all fingerprints. **Without it, the evaluation did not finish,** and the file is refused as a baseline.
- **`.md`, for people.** The same as a summary, with failures, times, what a person has to judge, and the comparison.

**The baseline** is a copy of an approved `.jsonl` as `benchmarks/translation/baseline.jsonl`. Only a person decides that; the script never writes it. **There is none yet,** by decision of Kenneth on 2026-12-31: the scoring of conversation answers comes first ([D27](../docs/roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation)). To compare with the [snapshot of that day](benchmarks/translation/README.md) all the same, name its file with `--baseline`, and say that it is no approved baseline.

### Rules

- **Never change prompts, datasets, expected answers, the scoring or the baseline because of a failure.** Report it, and let a person decide.
- Never call the evaluation from pytest or from the regression suite.
- Say what the exit code was, and name each regression and each harmful result.

**Read the part *For a person*, also if everything was right.** If the router is not sure, only its decision is scored, and not what the conversation then answers. In the first evaluation, 7 such answers had a forbidden language: [Teachable Moment 16](../docs/learning/Nexus-Teachable-Moment-16-Evaluating-the-Agent-Harness.md).

### Not covered

Speech recognition, voices and devices, the browser page and HTTP, conversations with earlier turns, and requests that are not about translation.
