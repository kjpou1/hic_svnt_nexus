# Milestone 05, step 3: natural answers about time and date

**Status:** implemented on 2026-12-29. Kenneth [accepted the wording](#8-physical-acceptance), spoken and written, on 2026-12-30.
**Belongs to:** [Milestone 05](milestone-05-multilingual-conversation.md). **Evidence and the decision against a library:** [EXP-016](../learning/experiments/EXP-016-Spoken-Dates-and-Times.md). **Audio:** [EXP-017](../learning/experiments/EXP-017-Spoken-Answers.md).

## 1. Goal

Who asks for the time hears "Sono le tre meno venticinque", and not "Sono le 14:35". Without a model, and always the same for the same moment.

## 2. Before

Read in the code at `08713e8`.

| | |
|---|---|
| **Value** | `DateTimeSkill` reads the clock and converts it to `assistant.timezone`. The clock can be replaced in tests |
| **Wording** | One function for each language, in the same module, gets that value and returns the sentence. So both are separate already, but only inside |
| **Result** | `SkillResult` has the sentence and its language. **The value itself is lost** |
| **Language** | The phrase decides, and passes `language` to the skill. Another language needs phrases, a wording function, and names of days and months |
| **Digits** | `14:35` and `29` stay digits, and the speech synthesis decides how to read them |
| **Exception** | One o'clock: "È l'una e 5." |

## 3. Wording

**Conversational, with 12 hours.** The part of the day is left out, because who asks for the present time knows it.

| Rule | |
|---|---|
| Multiples of five | *past* and *to*, *e* and *meno*, *y* and *menos*; quarter and half have their own words |
| From 35 minutes on | Counted back from the next hour, but only for multiples of five |
| All other minutes | Hour and minutes, exact. Nothing is rounded |
| Noon and midnight | Named |
| Numbers | Always words |
| Date | Weekday, day and month, **without the year** |

### Times

| Time | English | Italian | Spanish |
|---|---|---|---|
| 00:00 | It's midnight. | È mezzanotte. | Es medianoche. |
| 00:05 | It's five past midnight. | È mezzanotte e cinque. | Son las doce y cinco. |
| 00:30 | It's half past midnight. | È mezzanotte e mezza. | Son las doce y media. |
| 00:45 | It's a quarter to one. | È l'una meno un quarto. | Es la una menos cuarto. |
| 01:00 | It's one o'clock. | È l'una. | Es la una. |
| 01:01 | It's one minute past one. | È l'una e un minuto. | Es la una y un minuto. |
| 01:30 | It's half past one. | È l'una e mezza. | Es la una y media. |
| 08:00 | It's eight o'clock. | Sono le otto. | Son las ocho. |
| 11:45 | It's a quarter to twelve. | È mezzogiorno meno un quarto. | Son las doce menos cuarto. |
| 12:00 | It's noon. | È mezzogiorno. | Es mediodía. |
| 12:05 | It's five past twelve. | È mezzogiorno e cinque. | Son las doce y cinco. |
| 12:30 | It's half past twelve. | È mezzogiorno e mezza. | Son las doce y media. |
| 14:05 | It's five past two. | Sono le due e cinque. | Son las dos y cinco. |
| 14:07 | It's seven minutes past two. | Sono le due e sette. | Son las dos y siete. |
| 14:15 | It's a quarter past two. | Sono le due e un quarto. | Son las dos y cuarto. |
| 14:21 | It's two twenty-one. | Sono le due e ventuno. | Son las dos y veintiuno. |
| 14:35 | It's twenty-five to three. | Sono le tre meno venticinque. | Son las tres menos veinticinco. |
| 14:37 | It's two thirty-seven. | Sono le due e trentasette. | Son las dos y treinta y siete. |
| 14:45 | It's a quarter to three. | Sono le tre meno un quarto. | Son las tres menos cuarto. |
| 14:59 | It's two fifty-nine. | Sono le due e cinquantanove. | Son las dos y cincuenta y nueve. |
| 23:45 | It's a quarter to twelve. | È mezzanotte meno un quarto. | Son las doce menos cuarto. |

**Singular and plural** follow the hour that is said, and not the clock: 12:45 is "È l'**una** meno un quarto", and 13:40 is "**Sono** le due meno venti".

### Dates

| Date | English | Italian | Spanish |
|---|---|---|---|
| 2027-01-01 | Today is Friday, the first of January. | Oggi è venerdì primo gennaio. | Hoy es viernes, uno de enero. |
| 2026-03-08 | Today is Sunday, the eighth of March. | Oggi è domenica otto marzo. | Hoy es domingo, ocho de marzo. |
| 2026-08-21 | Today is Friday, the twenty-first of August. | Oggi è venerdì ventuno agosto. | Hoy es viernes, veintiuno de agosto. |
| 2026-12-29 | Today is Tuesday, the twenty-ninth of December. | Oggi è martedì ventinove dicembre. | Hoy es martes, veintinueve de diciembre. |

The weekday alone stays as it is: "Oggi è martedì."

## 4. Questions for Kenneth and Irene

The column *Proposed* is implemented, and stays: Kenneth accepted the wording as a whole on 2026-12-30, without a separate answer for each row. Row 1 and 3 can be switched together with `Convention(count_back=False)`; the others are changes in the module of the language.

| # | Question | Proposed | Alternative |
|---|---|---|---|
| 1 | English, 14:35 | twenty-five to three | two thirty-five, which is more American |
| 2 | English dates | the first of January | January first |
| 3 | Italian, 14:35 | le tre meno venticinque | le due e trentacinque |
| 4 | Italian, 14:45 | le tre meno un quarto | le due e tre quarti; le due e quarantacinque |
| 5 | Italian, 12:30 | mezzogiorno e mezza | mezzogiorno e mezzo; le dodici e mezza |
| 6 | Spanish of which country? | Spain: *las tres menos cuarto*, *uno de enero* | Mexico: *un cuarto para las tres*, *primero de enero* |
| 7 | The year in a date | Left out | Said: *duemilaventisei* |
| 8 | 12 or 24 hours | 12 | 24, as in timetables: *le quattordici e trentacinque* |

## 5. Implementation

```text
clock.py       LocalClock: the moment in the configured timezone, no words
skill.py       DateTimeSkill: reads the clock once, and returns both wordings
wording.py     Wording: one way to answer, with its languages
written.py     "It is 14:35.", as before
spoken/        "It's twenty-five to three."
  __init__.py    which locale speaks each language
  convention.py  preferences that are not grammar
  en_gb.py it_it.py es_es.py
names.py       days and months
```

### One response, two representations

```text
DateTimeSkill ─> SkillResult ─> AssistantResponse ─┬─> text ─────────> browser, conversation history
                                                   └─> spoken_text ──> speech synthesis, voice diagnostics
                                                       or text, if there is none
```

| Field of `SkillResult` and `AssistantResponse` | |
|---|---|
| `text` | The canonical, written response. The conversation remembers this one, also for voice |
| `spoken_text` | Optional: the same response, worded for listening. Most skills need none |
| `language` | The language of the response. There is one, and it applies to both |

- **A skill does not know who asked.** It always gives both, and each pipeline takes what it needs. Nothing checks a client, and `RunContext` has no preference for a presentation.
- **Both come from one reading of the clock,** so they cannot disagree.
- **The HTTP API is unchanged.** It leaves `spoken_text` out, because nothing there speaks.
- **There is no new dependency,** and the policies of both engines are as before.

**Correction of 2026-12-29.** The first version gave each engine its own `SkillRegistry`, with a skill that was configured for reading or for listening. Kenneth rejected that: it broke the rule of [Milestone 04](milestone-04-voice.md#5-decision-a-second-agentengine) that both engines share everything but their policy, it duplicated every skill, and it tied skills to an interface. One registry and one instance of each skill are restored. The version was never committed.

### Kept apart

| | Decided by |
|---|---|
| Language of the interface | English |
| Language of the question | Speech recognition: `RunRequest.language`, `RunContext.language` |
| **Language of the response** | The matched phrase, or the [policy of the skill](milestone-05-multilingual-conversation.md#8-step-6-how-each-skill-answers): `RunContext.response_language`; reported in the result |
| Locale, such as `es-ES` | `LOCALES`, one for each language |
| Speaking convention | `Convention` |
| Representation, written or spoken | The pipeline that uses the response |
| Voice | Configuration |

A user who chooses the language of the response, whatever the language of the question, can do so for each skill since 2026-12-30. See [how each skill answers](milestone-05-multilingual-conversation.md#8-step-6-how-each-skill-answers).

### Later

- **A tool that the model can call** can use `LocalClock`, and needs none of the sentences.
- **Another language** needs one module in `spoken/`, its class in `written.py`, its names, its entry in `LOCALES` and its phrases. Outside the skill, voice also needs its fixed replies and its instruction for the model. The harness does not change.
- **Next experiment: Portuguese of Portugal.** Start from the [findings of EXP-016](../learning/experiments/EXP-016-Spoken-Dates-and-Times.md#portuguese): *uma* and *duas* for hours, *menos um quarto*, *primeiro de janeiro*. It needs a speaker from Portugal.

## 6. Consequences

- **The model sees the exact time,** such as *Sono le 14:35*, when somebody asks a further question by voice.
- What was heard and what the conversation remembers differ in wording. Voice trace and diagnostics show what was sent to the synthesis.

## 7. Validation

| | Result |
|---|---|
| All 1440 minutes, three languages, both conventions | Each sentence is understood again as its own time by a separate listener in the tests, or as the one 12 hours later |
| Expected sentences written by hand | 29 times, 6 dates, all numbers from 0 to 59, ordinals from 1 to 31, all days of 2028 |
| Timezone and summer time | Both changes of 2026, and the turn of the year |
| Written answers | Existing tests pass unchanged; 16254 answers compared with the previous code, none different |
| One response | One reading of the clock; for all 1440 minutes, both wordings mean the same minute; history has the written one, synthesis and diagnostics the spoken one |
| Speech | [EXP-017](../learning/experiments/EXP-017-Spoken-Answers.md) |

## 8. Physical acceptance

**Accepted by Kenneth on 2026-12-30:** the wording of dates and times was good, both spoken and as text. The assessment covers the wording, not the quality of the voices, and no separate assessment by Irene is recorded.

The steps, about 10 minutes. The test needs a [voice for each language](milestone-05-multilingual-conversation.md#7-step-5-a-voice-for-each-language), which the local configuration of this worktree has.

1. Stop the running Nexus with Ctrl+C, because only one may use the Donkey.
2. Start this version in the folder of the worktree: `uv run nexus serve`
3. After the wake word, ask each question. The words are those of [section 3](#3-wording).

| Ask | Voice | Expect |
|---|---|---|
| What time is it? | `en-donkey` | "It's …", in words |
| What's the date today? | `en-donkey` | Weekday, day and month, without the year |
| Che ore sono? | `it-IT-fabiola` | "Sono le …", "È l'una …" |
| Che data è oggi? | `it-IT-fabiola` | "Oggi è …" |
| ¿Qué hora es? | `es-ES-monica` | "Son las …", "Es la una …" |
| ¿Qué fecha es hoy? | `es-ES-monica` | "Hoy es …" |
| Something for the model, in Italian and in Spanish | The same as above | The voice of that language |
| In the browser: What time is it? | None | Digits, as before |

4. Ask once at 35, 40, 45, 50 or 55 minutes, to hear *to*, *meno* and *menos*.
5. The Activity page shows for each turn which language and voice were used.
6. For the open choices, compare `assets/voice-experiments/datetime-2-by-language`, files `*-1435-a`, `-b` and `-c`, and answer [section 4](#4-questions-for-kenneth-and-irene).
7. Stop this Nexus, and start the usual one again.

Judge **wording** and **voice** separately: is it what one says, and is it clearly spoken? For another voice, change the two paths in `config/nexus.toml` and restart.

**Not included:** Portuguese and French, other countries, relative dates such as "tomorrow", durations, other timezones, the tool, and settings in the frontend.
