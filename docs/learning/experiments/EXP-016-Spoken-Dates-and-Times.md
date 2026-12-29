# EXP-016 — Libraries that Speak Dates and Times

- **Date:** 2026-12-29
- **Milestone:** [05](../../specifications/milestone-05-multilingual-conversation.md), step 3
- **Status:** closed. **Decided on 2026-12-29:** Nexus words times and dates itself, without a library; see [Decision](#decision)
- **Corpus:** [scripts, unedited output and exact versions](EXP-016/README.md), for comparison and not as a source of truth
- **Evidence:** complete output of ovos-date-parser [0.29.0](EXP-016/ovos-0.29.0.md) and [22.0.6a1](EXP-016/ovos-22.0.6a1.md), by [this script](EXP-016/ovos_output.py), and of [num2words and Babel](EXP-016/num2words-0.5.14-babel-2.19.0.md), by [this one](EXP-016/numbers_and_babel_output.py). The [combination](EXP-016/combination.md) of the two, by [this script](EXP-016/combination_output.py); [chronologia 0.92.3a1](EXP-016/chronologia-0.92.3a1.md), by [this one](EXP-016/chronologia_output.py); [six more languages](EXP-016/other-languages.md), by [this one](EXP-016/other_languages_output.py)

## Question

Can a library turn a time or a date into words that sound natural in English, Italian, Spanish and French, without a model?

## Overview

| | ovos-date-parser 0.29.0 | num2words 0.5.14 | Babel 2.19.0 |
|---|---|---|---|
| Gives | Times and dates in words, without the beginning of the sentence | Numbers in words | Times and dates in digits; names of days, months and parts of the day |
| *Meno un quarto*, *half past* | In part | No | No |
| Packages, size | 34, 26 MB | 2, 0.8 MB | 1, 35 MB |
| Python | 3.10 or later | Not declared; ran on 3.12 | 3.9 or later |
| Licence | Apache-2.0 | LGPL-2.1 | BSD-3-Clause |
| Last stable release | 2026-07 | 2024-12 | 2026-11 |
| Activity | Very high; deprecation proposed | None since 2025-05; 283 open issues and pull requests | High |
| Raspberry Pi | Should work [not tried] | Pure Python, so it should work [not tried] | The same |

**None of them says a time as we want it in all languages.**

## ovos-date-parser

Two versions were run, each in an environment of its own, outside Nexus. `pip` installs **0.29.0**, the latest stable one, from 2026-07-21. **22.0.6a1** is the latest prerelease, from 2026-12-28.

### What it says

With the part of the day (`use_ampm`):

| | English | Italian | Spanish | French |
|---|---|---|---|---|
| 14:40, 0.29.0 | two forty p.m. | due e quaranta del pomeriggio | las tres menos veinte de la tarde | trois heures moins vingt de l'après-midi |
| 08:30, 0.29.0 | half past eight a.m. | otto e trenta della mattina | las ocho y media de la mañana | huit heures et demi du matin |
| 12:30, 0.29.0 | half past twelve p.m. | dodici e trenta della mattina | las doce y media de la mañana | midi et demi |
| 12:30, 22.0.6a1 | half past twelve p.m. | mezzogiorno e trenta | las doce y media de la mañana | midi et demi |
| 20:00, 0.29.0 | eight p.m. | otto della sera | las ocho de la tarde | huit heures du soir |
| 20:00, 22.0.6a1 | eight p.m. | otto di sera | las ocho de la noche | huit heures du soir |
| 01:00, 0.29.0 | one a.m. | una | la una de la madrugada | une heure du matin |

The date with its time, 2026-12-29 at 14:35:

| | Italian | Spanish |
|---|---|---|
| 0.29.0 | martedì, ventinove dicembre, duemila ventisei alle due e trentacinque del pomeriggio | hoy a **las las** tres menos veinticinco de la tarde |
| 22.0.6a1 | martedì, ventinove dicembre duemilaventisei alle due e trentacinque del pomeriggio | hoy a las tres menos veinticinco de la tarde |

All 1440 minutes of a day were spoken in each language and style, without an error, a digit or an ambiguous answer.

### Assessment

By Claude, and **not yet confirmed by Kenneth and Irene:**

- **Spanish is the best,** with *y cuarto*, *y media* and *menos*. The prerelease also has the Mexican *veinte para las tres*.
- **Italian does not reach what we want.** It has *un quarto* and *tre quarti*, but never *e mezza* or *meno*: 14:35 is *due e trentacinque*. Its source says so in a comment.
- **English** has *half past* and *quarter to*, but no *twenty-five to*. British English is the same as American.
- **French** is idiomatic, with *moins le quart*.
- **It gives a part of a sentence.** "Sono le", "È l'", "Son las" and "It is" would remain ours, and so would their singular and plural.

What is wrong, as opposed to unusual, is sorted [below](#mistakes-and-conventions).

| Finding | 0.29.0 | 22.0.6a1 |
|---|---|---|
| Spanish: *hoy a las las tres* | Yes | Corrected |
| Spanish: *las veintiuno*, instead of *veintiuna* | Yes | Corrected |
| Italian: *della mattina* at 12:30 | Yes | Corrected |
| Italian: nothing says that it is night, from 01:00 to 03:59 | Yes | Corrected |
| Italian: *alle mezzanotte* | Yes | Yes; known to the project |
| French: *huit heures et demi*, instead of *demie* | Yes | Corrected |

### Package

| | 0.29.0 | 22.0.6a1 |
|---|---|---|
| Python | 3.10 or later | 3.11 or later |
| Packages installed, with itself | 34 | 38 |
| Size | 26 MB | 90 MB |
| Memory of a process with it, on the Mac; 17 MB without | 50 MB | 67 MB |
| Import, when files are cached | 0.15 s | 0.21 s |
| One answer | 0.02 ms | 0.04 ms |

- **Licence:** Apache-2.0. Among the dependencies of 0.29.0, only `certifi` declares a copyleft licence, MPL-2.0.
- **Dependencies:** most are for reading dates and for the configuration of OpenVoiceOS, such as `requests`, `watchdog` and `rich`. Speaking a time needs almost none of it.
- **Raspberry Pi 5, 64 bit:** should work [not tried]. The compiled packages have builds for it. `combo-lock` exists as source only, but is pure Python.
- **It wrote no files** in the home folder.

### Maintenance

- **Very active, and unstable:** 273 releases, with major versions from 0 to 22, nearly all prereleases. The corrections above are in no stable release.
- **It may end soon.** On 2026-12-28, a bot of the project proposed to [mark the package as deprecated](https://github.com/OpenVoiceOS/ovos-date-parser/pull/851): "This package gets no new languages and no fixes". It is a draft, and the maintainer has not decided.
- The proposed successor is [`chronologia`](https://github.com/TigreGotico/chronologia). Its latest stable version is 0.2.9, from August, and it has 716 releases. It is examined [below](#chronologia).

### Conclusion

**Not recommended as a dependency,** which is a proposal and not a decision:

1. The stable version makes mistakes that people would hear, and the corrected one is a prerelease with 38 packages.
2. The project may be given up soon.
3. Italian would need our own rules anyway.

**Useful as a reference:** its rules and test cases show which forms and edge cases to think of, above all in Spanish and French.

## num2words

- **All numbers from 0 to 59 are right** in the four languages, with accents and hyphens [read by Claude]. So are the years 2026 and 2030: *twenty twenty-six*, *duemilaventisei*.
- **It knows no gender:** *uno* and *veintiuno*, but never *una* or *veintiuna*. A request for it is an error. With 12 hours, only *una* is missing; *veintiuna* is needed only with 24.
- It knows nothing about times. *Half*, *quarter*, *to* and *meno* would be ours, and so would *primo* and *premier* only on the first of a month.
- Import 0.01 s, and 23 MB for the process.

It would replace a list of 60 words for each language, and nothing else.

## Babel

- **Every time and date has digits:** `2:40 di pomeriggio`, `martedì 29 dicembre 2026`. It has no function for numbers in words.
- **It has the parts of the day** from the Unicode CLDR, and from when they are used. That is useful as a source:

| | Night | Morning | Afternoon | Evening |
|---|---|---|---|---|
| Italian | 00:01 *di notte* | 06:00 *di mattina* | 12:01 *di pomeriggio* | 18:00 *di sera* |
| Spanish | 00:00 *de la madrugada* | 06:00 *de la mañana* | 12:01 *de la tarde* | 20:00 *de la noche* |
| English | 21:00 *at night* | 00:01 *in the morning* | 12:01 *in the afternoon* | 18:00 *in the evening* |

- The French parts, such as *2:40 après-midi*, do not fit into a sentence.
- It has Luxembourgish names of days and months, unlike ovos-date-parser.
- Import 0.01 s, and 27 MB for the process.

It would be the right choice for **displayed** dates in many languages. Nexus does not need that now.

## num2words and Babel together

**Yes, they can provide the building blocks,** and the rest is small. For the experiment, sentences for times and dates in four languages took **56 lines** of our own, and 72 with Portuguese from Portugal and Brazil. They are an experiment, not a design.

| | English | Italian | Spanish | French |
|---|---|---|---|---|
| 01:00 | It's one o'clock. | È l'una. | Es la una. | Il est une heure. |
| 12:30 | It's half past twelve. | È mezzogiorno e mezza. | Son las doce y media. | Il est midi et demi. |
| 14:35 | It's twenty-five to three. | Sono le tre meno venticinque. | Son las tres menos veinticinco. | Il est trois heures moins vingt-cinq. |
| 14:37 | It's two thirty-seven. | Sono le due e trentasette. | Son las dos y treinta y siete. | Il est deux heures trente-sept. |
| 2027-01-01 | Today is Friday, the first of January. | Oggi è venerdì primo gennaio. | Hoy es viernes, uno de enero. | Nous sommes le vendredi premier janvier. |

| Comes from | What |
|---|---|
| num2words | Numbers from 0 to 59; English ordinals |
| Babel | Names of days and months |
| Ours | *It's*, *Sono le* and *È l'*; *una*; noon and midnight; quarter, half, *to* and *meno*; from which minute the next hour is named; *vingt et une*; *primo* and *premier*; the order of the words |

- **The libraries supply the easy part.** They replace lists of about 60 numbers and 19 names for each language. Every decision about natural speech stays ours, with or without them.
- **Checked against chronologia,** all 1440 minutes: French is the same in all of them. The others differ only by convention: 962 in English (*two thirty-seven* or *twenty-three minutes to three*), 120 in Italian (mostly *meno*), 48 in Spanish (*mediodía*, *un minuto*). Two programs that agree are a good sign, not a proof.
- **Portuguese,** compared in the same way: 48 minutes differ for Portugal and 193 for Brazil. All but the one below are conventions.
- **Cost:** 3 packages, 37 MB, nearly all of it Babel. Import with the first answer 0.03 s, 30 MB for the process, 0.017 ms for a time and 0.007 ms for a date.

### Portuguese

Added at Kenneth's request, because one language with two countries tests the approach.

| | Portugal | Brazil |
|---|---|---|
| 01:00 | É uma hora. | É uma hora. |
| 12:30 | É meio-dia e meia. | É meio-dia e meia. |
| 14:37 | São duas e trinta e sete. | São duas e trinta e sete. |
| 14:45 | São três menos um quarto. | São quinze para as três. |
| 2027-01-01 | Hoje é sexta-feira, primeiro de janeiro. | Hoje é sexta-feira, primeiro de janeiro. |

- **num2words knows the difference in numbers:** *dezasseis*, *dezassete* and *dezanove* in Portugal, *dezesseis*, *dezessete* and *dezenove* in Brazil.
- **It gives only *um* and *dois*,** but hours need *uma* and *duas*. Those are ours.
- **The country changes the sentence, not only words:** *menos* or *para as*. A language alone, `pt`, is therefore not enough to choose the wording. The same holds for Spanish.
- For Brazil, chronologia says *duas e quarenta e cinco* for 14:45, which is another convention.
- **Nobody in the project is known to have checked the Portuguese.** It needs a speaker from each country before use.

### Languages

num2words has 45 languages and Babel 331. For the ten of Qwen3-TTS, and Luxembourgish:

| | num2words | Babel | chronologia, conversational times |
|---|---|---|---|
| English, Italian, Spanish, French, German, Portuguese, Russian | Yes | Yes | Yes |
| Japanese, Korean | Yes, but see below | Yes | No |
| Chinese | **No** | Yes | No |
| Luxembourgish | **No** | Yes | In part; it refuses 288 of 1440 minutes, and the parts of the day |

- **A number in the list is not yet a number for a clock.** Korean says hours with other numbers (*두 시*) than the *이* that num2words gives by default [from Claude's knowledge, not tested].
- Russian and German change the endings of words. A new language needs its own rules and somebody who speaks it, whichever library is used.

## chronologia

A brief look at the proposed successor. It is mostly a library that *reads* dates.

| | 0.2.9, stable | 0.92.3a1, prerelease of 2026-12-29 |
|---|---|---|
| Says times and dates | **No** | Yes, for 42 languages |
| Python | 3.10 or later | 3.11 or later |
| Packages, size | 6, 48 MB | 4, 61 MB |
| Licence | Apache-2.0 | Apache-2.0 and Unicode-3.0 |

Import 0.05 to 0.10 s, 36 MB for the process, 0.03 ms for an answer. It has no compiled parts, so a Raspberry Pi should work [not tried].

| | English, US | English, GB | Italian | Spanish, Spain | Spanish, Mexico |
|---|---|---|---|---|---|
| 12:30 | half past twelve | half past twelve | mezzogiorno e mezza | las doce y media | las doce y media |
| 14:35 | twenty-five to three | twenty-five to three | le due e trentacinque | las tres menos veinticinco | veinticinco para las tres |
| 14:45 | quarter to three | quarter to three | le tre meno un quarto | las tres menos cuarto | un cuarto para las tres |
| 2027-01-01 | Friday, January first | Friday, first of January | venerdì, primo gennaio | viernes, uno de enero | viernes, primero de enero |

- **The best language of all those examined.** Claude found no grammatical mistake in the English, Italian, Spanish and French tables, and one in Portuguese: *meio-dia e meio* for Brazil. Nobody else has read them. The mistakes of ovos-date-parser are gone.
- **It knows regions,** and gives sources for its rules, such as the Accademia della Crusca and the RAE. It refuses what it has no source for, instead of guessing.
- **Only the beginning of the sentence is missing:** *Sono* or *È*, *Son* or *Es*, *Il est*.
- **Italian uses *meno* only for the quarter,** on purpose, for want of a source for the other minutes. English says *twenty-three minutes to three* for 14:37, and has no choice for *two thirty-seven*.
- **Far too young.** The project exists since 2026-07-21, and its part for speaking since 2026-11-26. It calls itself alpha, published 297 versions in December, and depends on prereleases. Nearly all of the work is by one person and bots. 633 issues and pull requests are open.

**Not recommended as a dependency now.** It is worth another look when a stable version can speak. Until then, it is a good reference to check our words against.

## Mistakes and conventions

Sorted by Claude, **to be confirmed by Kenneth and Irene.** The authorities marked * are cited as chronologia quotes them; the originals were not opened.

**Grammatical mistakes,** wrong for every speaker:

| Output | Right | From |
|---|---|---|
| a las las tres | a las tres | ovos 0.29.0 |
| las veintiuno | las veintiuna (RAE*) | ovos 0.29.0; num2words, if used as it is |
| huit heures et demi | huit heures et demie | ovos 0.29.0 |
| alle mezzanotte | a mezzanotte | ovos, both |
| meio-dia e meio | meio-dia e meia: *meia hora* [from Claude's knowledge; a Brazilian should confirm] | chronologia 0.92.3a1, Brazil |
| *dois* horas | *duas* | num2words, if used as it is; ours corrects it |
| *le uno*, *vingt et un* minutes | *l'una*, *vingt et une* | num2words, if used as it is; ours corrects it |

**Wrong or incomplete in meaning,** though grammatical:

- *dodici e trenta della mattina* for 12:30, half an hour after noon (ovos 0.29.0).
- *una* for 01:00, when the part of the day was asked for (ovos 0.29.0).

**Conventions,** all legitimate, so that we choose and do not correct:

| | Choices |
|---|---|
| Italian, 14:35 | *le tre meno venticinque*; *le due e trentacinque* |
| Italian, half | *e mezza*; *e mezzo*. The Crusca* gives both, also after *mezzanotte* |
| Italian, morning | *di mattina*; *della mattina* (Treccani*) |
| Spanish, 14:45 | *las tres menos cuarto*; *un cuarto para las tres* in much of America (RAE*) |
| Portuguese, 14:45 | *três menos um quarto* in Portugal; *quinze para as três* or *duas e quarenta e cinco* in Brazil |
| Spanish, the first | *uno de enero* in Spain; *primero de enero* in America (RAE*) |
| Spanish, 20:00 | *de la tarde*; *de la noche*. The RAE* follows the sun and names no hour |
| Spanish, 12:30 | *de la mañana*; *del mediodía*. For 12:00 the RAE* accepts both, and rejects *de la tarde* |
| English, 14:35 | *twenty-five to three*; *two thirty-five* |
| English, the first | *the first of January*; *January first* |
| All | 12 or 24 hours; *noon* or *twelve o'clock* |

So ovos-date-parser's Italian without *meno* is **not a mistake**, only not the style that the proposal prefers.

## Conclusion

1. **num2words with Babel is workable,** and leaves only light rules to Nexus, as hoped. But those rules are nearly the same without the libraries, which save only short lists of words.
2. **chronologia speaks best,** but only in an alpha version that changes several times a day.
3. **Recommended:** our own rules and lists for English, Italian and Spanish.

## Decision

**Kenneth, 2026-12-29: Nexus implements deterministic spoken dates and times itself, in the existing `datetime` skill, without an external linguistic library.** Implemented as specified in [step 3 of Milestone 05](../../specifications/milestone-05-spoken-datetime.md).

- **The idioms are the work,** and no stable library does them for all three languages. `num2words` and Babel would save short lists of words only.
- **The household chooses its conventions.** In our own rules a choice is one line; in a library it is somebody else's decision.
- **The one library that speaks well is not ready:** chronologia can do it only in an alpha version that changes several times a day.
- **The task is small and closed:** numbers up to 59, 7 days and 12 months, all of which can be tested.

**The price:** each language needs its rules from us, and somebody who speaks it.

**The decision should be looked at again** when chronologia has a stable version that speaks, or when Nexus needs many languages.

The libraries stay out of the runtime and of the tests. Their output is kept as a [corpus for comparison](EXP-016/README.md).
