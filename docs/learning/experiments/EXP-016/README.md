# EXP-016: comparative corpus

What libraries say for the same times and dates, unedited. Kept for whoever adds a language to the `datetime` skill: to see which forms exist, and which cases are difficult.

**This is no source of truth.** The output contains [known mistakes](../EXP-016-Spoken-Dates-and-Times.md#mistakes-and-conventions), and a difference is often only another convention. Tests must not read these files or copy expected results from them. The judgement belongs to somebody who speaks the language.

| Output | Script | Contains |
|---|---|---|
| [ovos-0.29.0.md](ovos-0.29.0.md), [ovos-22.0.6a1.md](ovos-22.0.6a1.md) | [ovos_output.py](ovos_output.py) | English, Italian, Spanish, French |
| [num2words-0.5.14-babel-2.19.0.md](num2words-0.5.14-babel-2.19.0.md) | [numbers_and_babel_output.py](numbers_and_babel_output.py) | The same |
| [combination.md](combination.md) | [combination_output.py](combination_output.py) | The same and Portuguese of Portugal and Brazil, with experimental sentences of our own, compared with chronologia |
| [chronologia-0.92.3a1.md](chronologia-0.92.3a1.md) | [chronologia_output.py](chronologia_output.py) | The same with regions, German and Luxembourgish |
| [other-languages.md](other-languages.md) | [other_languages_output.py](other_languages_output.py) | German, Portuguese, Russian, Japanese, Korean, Chinese |
| [environments.md](environments.md) | | Exact versions of all packages, and their sizes |

Each script says how to run it. They need `uv` and the internet, and install nothing into Nexus. The sentences that Nexus really uses are in `src/hic_svnt_nexus/skills/datetime/spoken/`, and may differ from those in `combination_output.py`.
