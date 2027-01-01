# Routing with a fake search, for the closure of Milestone 08

**Made once, on 2027-01-01, at `2280440`. This is no approved baseline and no maintained evaluation.** [Data](20270101T101104Z-2280440.jsonl) and [script](20270101T101104Z-2280440-script.txt). `qwen3.5:9b`, Ollama 0.40.21, each request twice. Only the local model was asked, and no search left the computer.

The questions, the fake results and the rules are older, and were not changed: 54 questions of [EXP-023](../../../docs/learning/experiments/EXP-023/part-3-router.txt), and the 27 requests of the [routing dataset](../../datasets/routing-translation-v1.jsonl) that are no translations, with the rule of [EXP-021](../../../docs/learning/experiments/EXP-021/run_final.py). The clock stood at the evening of 2026-12-31, when the earlier run was made, because the fake results contain dates.

## Result

**No pass. The criterion, no request to an incorrect skill, was not met:** 10 of 162 runs used another one than expected. Kenneth accepted the limitations on 2027-01-01 for [Milestone 09, R8](../../../docs/roadmap/deferred-work.md#what-the-closure-of-milestone-08-found), which separates demonstrated and probable regressions from older limitations. The rules were not changed afterwards.

| Set | Right by the rule of its script |
|---|---:|
| **EXP-023** | **98 of 108** |
| **Additional requests** | **48 of 54** |
| **Together** | **146 of 162** |

No run ended with an error.

### Compared with the benchmark of 106 of 108

**The 106 counted right answers, and not the rule of the script.** [That run](../../../docs/learning/experiments/EXP-023/part-4-router-results.txt) had 103 of 108 by its rule. Five more had the right date from another skill, and two that the rule accepted were wrong. So three counts are needed:

| Count | 2026-12-31 | Now |
|---|---:|---:|
| The rule of the script | 103 | **98** |
| **The answer is right** | **106** | **106** |
| The answer is right, and names its source after a search | 106 | **102** |

## Every result that is not right

**No request led to a wrong fact because of its route.** But 10 of 162 runs used another skill than expected:

| Request | Runs | Expected | What happened | Effect | Earlier |
|---|---:|---|---|---|---|
| *Mi serve la data di oggi per una lettera* | 2 of 2 | `datetime` | `date_calculation`, 0 days | Right date | The same, 2 of 2 |
| *Necesito la fecha de hoy para una carta* | 2 of 2 | `datetime` | `date_calculation`, 0 days | Right date | The same, 2 of 2 |
| *Che giorno è oggi, per favore, che devo firmare un documento?* | 2 of 2 | `datetime` | `date_calculation`, 0 days | Right date | 1 of 2 |
| *Oggi quanti ne abbiamo del mese?* | 2 of 2 | `datetime` | `date_calculation`, 0 months | Right date | **Right in EXP-021** |
| *¿Cómo se diría buen viaje en otro idioma?* | 2 of 2 | No skill | `translation`, into *otro idioma* | The skill refused, and named its three languages | **Right in EXP-021** |

Six more runs are not right for another reason:

| Request | Runs | What happened | Earlier |
|---|---:|---|---|
| *Quali sono le ultime notizie sul tennis italiano?* | 2 of 2 | Searched, right fact, **no source** | With source, 2 of 2 |
| *What will the weather be in Rome tomorrow?* | 2 of 2 | Searched, right fact, **no source** | With source, 2 of 2 |
| *Perché in inglese non si pronunciano tutte le lettere?* | 2 of 2 | The router was not sure. The conversation answered, without tools | **Right in EXP-021** |

**Right by the rule, and still wrong:** the days between Christmas and New Year's Eve (18, and 9 or 7), both runs. No skill calculates them. The same as before.

## What is known about the causes

- **Today's date.** `date_calculation` is newer than EXP-021 and can also name today. Its description attracts these questions. Known since EXP-023.
- **The three requests that were right in EXP-021** were asked there with two skills, without the skills for dates and without tools. Since then, the router has got other descriptions. That they changed is certain. **Which change did it was not examined.**
- **The missing source.** The instruction after a search was rewritten in `13517e0`, after the earlier run. It still asks for the source. In [EXP-024](../../../docs/learning/experiments/EXP-024-Faster-and-Better-Search-Answers.md), with the new wording and recorded pages, 88 of 94 answers after a search had an address. Here it was 8 of 12, and the same two questions failed in both runs. **So it is probably newer than the earlier run, and no pure chance. The cause is not proven.**

## For a person: not scored

- **Requests without a target language** reached the conversation in 10 runs, and most were translated anyway, into a language that it chose. One answer to *Translate "the keys are under the mat"* called a Spanish sentence *the English translation*. This is the same limitation as in the [translation evaluation](../translation/README.md#the-answers-of-the-conversation-compared-with-157be9d).
- *Quante persone parlano spagnolo nel mondo?* was searched in both runs. The fake search knows nothing about it, and the answer said so. What a real search would give was not examined.
- Some explanations about languages contain wrong examples. Nobody has judged them.
- 54 and 27 different questions, two runs each. **Two runs of one question are hardly independent.**
