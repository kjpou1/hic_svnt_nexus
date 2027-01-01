# Milestone 05: multilingual conversation and assistant experience

**Status:** all implemented functionality **accepted by Kenneth on 2026-12-30,** see [section 9](#9-acceptance-and-closure). The final regression passed. The independent review is done and accepted. **The milestone is closed,** with the merge into `main` as `1d8c9c5`. What was postponed is in section 9 too.
**Code baseline:** `cd7f3dd`, branch `feature/multilingual-conversation`.

## 1. Goal

Nexus sounds natural in each language it speaks, and further languages and voices can be added without a redesign.

**Experiments come first.** What a language or a voice needs in the configuration is decided after listening, and not before. This is no redesign of the architecture.

## 2. Steps

| # | Step | Result | State |
|---|---|---|---|
| 1 | Reference voices from macOS | `scripts/macos_voice_reference.py` | **Accepted** |
| 2 | Experiments with reference voices for Qwen3-TTS | [EXP-015](../learning/experiments/EXP-015-Reference-Voices.md) | First impression by Kenneth: poor, but good enough for now. Scores for single voices do not exist; better voices are [D20](../roadmap/deferred-work.md#d20-better-voices) |
| 3 | Natural answers about time and date in each language | Wording of the `datetime` skill; [EXP-016](../learning/experiments/EXP-016-Spoken-Dates-and-Times.md) about libraries, with the decision for our own rules; [EXP-017](../learning/experiments/EXP-017-Spoken-Answers.md) with audio | **Accepted:** [implementation](milestone-05-spoken-datetime.md), and wording [accepted by Kenneth](milestone-05-spoken-datetime.md#8-physical-acceptance) on 2026-12-30 |
| 4 | Voices and spoken languages in the configuration | [Section 7](#7-step-5-a-voice-for-each-language) and its [panel](#the-panel-of-languages-and-voices) | **Accepted,** as built with step 5. No list of validated voices, see step 2 |
| 5 | A default voice for each language | [Section 7](#7-step-5-a-voice-for-each-language) | **Accepted,** with volumes and Play |
| 6 | Policies of language and voice for skills | [Section 8](#8-step-6-how-each-skill-answers) | **Accepted,** with the skill selector and the reset |
| 7 | Adding a spoken language | A documented procedure, tried with one more language | **Deferred** by Kenneth on 2026-12-30 as [D19](../roadmap/deferred-work.md#d19-a-fourth-language) |
| 8 | Multilingual evaluation, and the postponed physical validation | Evaluation set; trials of [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) | **Deferred.** Evaluations begin with the proposed [translation skill](../roadmap/deferred-work.md#d21-translation-skill); D18 stays open |

## 3. Questions for the experiments

- Does the accepted English reference give Italian and Spanish an accent, and does a reference in the same language avoid it?
- Is one voice for all languages good enough, or does each language need its own?
- Does a voice stay the same from answer to answer? This was the problem of [EXP-013](../learning/experiments/EXP-013-Steady-Voice.md).
- Are times better spoken from digits, such as `14:35`, or from words?

## 4. What a language needed before this milestone

Read in the code at the baseline, as a starting point for steps 4 to 7. Kept as the state before; sections 7 and 8 have the changes.

| Part | At the baseline |
|---|---|
| Languages that are accepted | `voice.languages`; only `en`, `it` and `es` have the fixed texts that Nexus needs |
| Voice | One reference for all languages, in `[voice.tts]` |
| Skill | Phrases and answers of `datetime` in three languages; the phrase decides about the language of the answer |
| Model | One instruction for each language, in the policy of the voice engine |
| Synthesis | The language of each request. Qwen3-TTS has ten: `de`, `en`, `es`, `fr`, `it`, `ja`, `ko`, `pt`, `ru`, `zh` |

## 5. Boundaries

- One harness, two pipelines, and skills that know no channel. The harness gets no responsibility for audio, so a policy for voices belongs outside it.
- A changed configuration becomes active only by an explicit action.
- No text of conversations in standard logs or LangSmith. Local diagnostics follow [ADR 0008](../adr/0008-local-diagnostic-content.md).
- **Reference voices and synthesized audio never go into Git,** because of copyright and the rights of the people who speak. So each installation has to create its voices, also for each further language.
- **One exception, decided by Kenneth on 2026-12-29:** `assets/en-donkey.wav` with its `.txt`, so that voice works from the start. It is `donkey-reference-steady-1` under another name, byte for byte: synthesized with a voice cloned from a recording of a film character ([EXP-013](../learning/experiments/EXP-013-Steady-Voice.md)). Nobody gave permission for it, so it has to be replaced before the repository is made public or shared. *Replaced on 2027-01-01:* **Decided by Kenneth on 2027-01-01:** the voice stays in the public repository, as a synthetic voice that Kenneth created for this project. It is [not under the MIT License](../../THIRD_PARTY_NOTICES.md#the-donkey-voice). What its source means for the publication was [deferred, and not examined further](../roadmap/deferred-work.md#d33-publication-considerations).
- Any other voice that becomes a permanent default needs a known source, and a licence or the consent of the speaker. The voices of EXP-015 are for private tests only; their rights were not examined.

**Out of scope:** translation of the frontend, which stays English; a datetime tool that the model can call, and a general tool loop; persistent memory; wider routing; new providers; other deferred work.

**Milestone 03 stays open and unchanged.** Context management ([D2](../roadmap/deferred-work.md#d2-advanced-context-management)), evaluation ([D3](../roadmap/deferred-work.md#d3-evaluation-harness)), its checks with physical devices, its validation record and its final handoff stay mandatory. Step 8 may contribute to D3, but does not replace it.

## 6. Step 1: reference voices from macOS

A tool for the developer. Nexus itself never uses it, and it changes nothing that runs.

**It works only on a Mac.** Nexus itself does not depend on it: it accepts any WAV file with its exact words, wherever they come from. A way to generate voices on other systems, such as the Raspberry Pi, does not exist yet and is not planned in this milestone; until then, the files are copied there.

| Decision | Reason |
|---|---|
| Voices are discovered with `NSSpeechSynthesizer`, by a short script for `osascript` | It has identifiers and the same voices as `say`. No dependency and no compiler |
| `say` writes the recording | It creates WAV files itself, so no second tool converts them |
| Mono, 24 kHz, PCM16 | The rate of the model, so the service converts nothing; the format of the accepted voice. The service refuses less than 2 s, and Nexus refuses more than 7 MB or 1000 characters |
| **A voice that sounds exactly like another one is refused** | macOS lists voices that it does not really have, and speaks with another one without an error; see [EXP-015](../learning/experiments/EXP-015-Reference-Voices.md#installed-voices) |
| Existing files are never replaced, and there is no option for it | They are evidence, and not in Git |
| A `.json` beside each pair | Voice, locale, words, format, checksums and version of macOS |
| Default sentences for the ten languages of Qwen3-TTS | They translate the words of the accepted voice. All other languages work with `--text` |

**Accepted when** Kenneth has reviewed it, has heard `preview` once, and Kenneth and Irene could assess the voices made with it.

## 7. Step 5: a voice for each language

Brought forward by Kenneth on 2026-12-29: the English voice is hard to understand in Italian and Spanish ([EXP-017](../learning/experiments/EXP-017-Spoken-Answers.md)), so times and dates could not be judged fairly with it.

```toml
[voice.tts]                      # the voice for all languages without one of their own
reference_audio = "assets/en-donkey.wav"
reference_text = "assets/en-donkey.txt"

[voice.tts.language_voices.it]   # one section for each language
reference_audio = "assets/voice-references/it-IT-fabiola.wav"
reference_text = "assets/voice-references/it-IT-fabiola.txt"
```

| | |
|---|---|
| **What selects** | The language of the **answer**. If Whisper takes a short Italian question for Spanish, and the skill answers in Italian, the Italian voice speaks |
| **Where** | `QwenSynthesizer`, which gets the language with each reply already. The harness and the skills know nothing about it, and the voice pipeline names no language |
| **Service** | One, as before. The reference is part of each request |
| **Another language** | Another section. No code |
| **Files** | Read and checked at startup. Nexus refuses to start with one that is missing, and names the setting but not the path |
| **Diagnostics** | `reply_language` and `reply_voice` in the record of the turn, in the log and on the Activity page. The name is that of the audio file. The adapter that selects the voice reports it |
| **Settings page** | Chooses the voice of each language and the default voice; see [below](#the-panel-of-languages-and-voices) |

**Measured** with the real service: changing the voice between answers costs no time. Each of the three needed 0.6 to 0.8 s for a short answer, whatever was spoken before.

### Volume

Requested by Kenneth on 2026-12-29, because the Italian voice was much quieter than the others. `volume_db` (-20 to 12, 0 if left out) becomes `output_gain_db` in the request, and the speech service applies it to the synthesized audio. Nexus processes no audio for it, and the recording stays as it is.

A first version, which made the recording louder before the synthesis, was replaced before it was released: the effect was only approximate (12 dB gave about 10), and could change how a sentence is spoken.

| | |
|---|---|
| **Where** | `[voice.tts]` and each `[voice.tts.language_voices.<language>]` |
| **Limit** | For positive gain, the service limits samples above -3 dBFS to at most -1 dBFS. That distorts what it limits, and true peaks between the samples may be higher |
| **Support** | Nexus looks for `output_gain_db` and its range among the parameters in `GET /capabilities` when it starts and when voices are reloaded, and keeps it until then. If the service did not answer, it asks again before the first use of a volume |
| **Older service** | Voices with a volume of 0 work as before. For others, Nexus logs an error at the start, and their answers fail with `gain_unsupported` before anything is synthesized |
| **Settings page** | One number for each voice, in the [panel of languages and voices](#the-panel-of-languages-and-voices); can be reloaded |
| **Play** | `POST /api/settings/voice-preview` speaks a fixed sentence with the number in the field, saved or not, and returns a WAV file. Also with a voice that is selected but not saved. Nothing is saved, stored or logged. It always asks for the capabilities again. Only this computer and Nexus' own page may use it |
| **While the Donkey answers** | Both use the same service, so one waits for the other. Only one Play at a time |

**Measured** with three sentences for each voice, as integrated loudness (LUFS, ITU-R BS.1770, with `ebur128` of FFmpeg): en-donkey -25.7, it-IT-fabiola -32.9, es-ES-monica -17.9. So +7 dB and -8 dB bring the last two close to the first one.

**Chosen by listening:** Kenneth tested the volume through the Donkey on 2026-12-29, with all three voices, and chose +5 dB for en-donkey, +12 dB for it-IT-fabiola (the highest value allowed) and +7 dB for es-ES-monica. These replace the starting values of 0, +7 and -8 dB. They are Kenneth's choice by ear, not an equal measured loudness: calculated from the measurements above, English and Italian come to about -21 LUFS, and Spanish to at most -11 LUFS, because the limiter takes away some of it. The values are in the local configuration file, which is not in Git. This settles the volume only; the wording of dates and times was [accepted separately](milestone-05-spoken-datetime.md#8-physical-acceptance).

### The panel of languages and voices

Requested by Kenneth on 2026-12-30: with one row for each voice and each volume, spread over two panels, the page was hard to use, and the voice of a language could be changed only in the file. *Languages and Voices* now has one line for each language: whether it is on, its voice, its volume, and Play. The last line is the default voice, for every language without one of its own.

| | |
|---|---|
| **Another voice** | Chosen from a list, with the recordings of that language first. Its volume starts at 0, because a volume belongs to a recording. Going back to the saved voice also brings back its volume |
| **No voice of its own** | *Default voice* removes the section of the language from the file, but no comments after it |
| **A new recording** | `name.wav` with `name.txt` in `assets/voice-references` or `assets` appears by itself. Of two with the same name, the one in `assets` is offered. The name should begin with the language, such as `it-IT-anna` |
| **Another language** | Turned on with its box. The list has those that Nexus can answer in, now English, Italian and Spanish. A further one, such as French, needs its fixed replies, its sentence for Play and its wording of dates and times in the code first; its line then appears by itself |
| **When it applies** | All of it after *Save and Reload*, from the next answer on; see [how voices are reloaded](settings-page.md#4-what-can-be-reloaded) |

**Not included:** uploading a recording on the page, a catalogue of voices, and a voice chosen by a user. Several voices for one language and random choice came with [step 6](#8-step-6-how-each-skill-answers).

## 8. Step 6: how each skill answers

Requested by Kenneth on 2026-12-30. Each skill has a policy for the language of its answers and one for the voice that speaks them. Without a section, everything is as before.

```toml
[skills.datetime]
language_mode = "random"            # "automatic" (default), "fixed" or "random"
languages = ["it", "es"]            # one for "fixed", at least one for "random"
voice_mode = "random"               # "default" (default), "fixed" or "random"
voices = ["it-IT-fabiola", "it-IT-alice", "es-ES-monica"]
```

| Language | Voice | |
|---|---|---|
| Automatic | Default, random | The question decides the language |
| Fixed | Default, fixed, random | A fixed voice needs a fixed language |
| Random | Default, random | A new choice for each answer |

| | |
|---|---|
| **Automatic** | As before: the matched **phrase** decides, and not what Whisper detected, because Whisper may take a short Italian question for Spanish |
| **Where the language is decided** | In `AgentEngine`, once, before the skill is executed. The skill finds it in `RunContext.response_language`, and gives both wordings in it. So it applies to the Donkey **and to the chat** |
| **Where the voice is decided** | In the voice pipeline, by the language of the answer. The harness and the skills know nothing about voices, and the chat is not affected |
| **Which voices fit a language** | Those whose name begins with it, such as `it-IT-anna`, and the default voice of that language, whatever its name |
| **Volume** | That of [section 7](#volume), if the recording is a default voice there. **Any other approved voice speaks at 0 dB,** because a volume belongs to a language there, and not to each recording |
| **Failures and the model** | Not affected. A fixed reply about a failure stays in the language of the question, with its default voice |
| **A phrase in a language that is turned off** | Is still answered in it, as before. No voice is approved for it, so its default voice speaks |
| **Another skill** | Appears on the Settings page as soon as it is registered in the runtime. It has to answer in `context.response_language` |
| **A tool that the model can call, later** | Uses the same skill and the same policy, if it is executed by `AgentEngine`. The model gives only the arguments of the skill, and the language is none of them. Nothing was built for it. **Open:** in the chat, no phrase was matched then and no language was detected, so *Automatic* knows none |

### Decisions about the harness

Discussed with Kenneth on 2026-12-30, before the first commit.

**Policies stay outside the `SkillRegistry`.** `AgentEngine` asks a function for the policy of a skill by its name, and gets an immutable value.

- The registry says what Nexus can do, and is filled at the start. A policy says how it should behave, and changes with a reload. So no setting ever changes the registry or a shared skill.
- The runtime replaces the policies of language and voice together. Those of voice cannot be in a registry of the harness, which knows no voices.
- Rejected: a policy as an attribute of the skill, which would be configuration in a shared object; and in the registry, which would save one parameter, but separate the two.

**The response language is part of the execution, and no argument.** In the first version, the engine wrote it into the argument `language` of the skill.

| | |
|---|---|
| **Problem** | The arguments belong to the skill. For a translation, `language` could be the language to translate to, and the policy would have replaced it. A skill without this argument might have refused it, or ignored the policy unnoticed. A model that calls the skill would have been offered a choice that it does not have |
| **Now** | `SkillCall.language` is the language of the matched phrase. The engine resolves policy, then phrase, then the language that the client knows, into `RunContext.response_language`. It neither reads nor changes the arguments |
| **Runs at the same time** | Each has its own context, which is immutable. Nothing about a run is kept in the skill |

**Deferred** as [D19](../roadmap/deferred-work.md#d19-a-fourth-language): a property of a skill with the languages that it supports. Until then, a policy can name a turned-on language that a skill does not have, and its answers would fail or have another language. `datetime` has all three. The test with a fourth language, or another skill, will show whether it is needed.

### Refused

By the page before saving, and by Nexus when it saves, reloads and starts: a language that is turned off, no language or voice where one is needed, a voice without a recording, a voice that fits no language of the skill, **a language of the skill without an approved voice**, a fixed voice without a fixed language, and a section for a skill that does not exist. So a language that a skill needs cannot be turned off first.

### Settings page

*Skill Response Policies* has a list of the registered skills, and shows the policy of the selected one. Selecting another one keeps all drafts, and the list marks each skill that has any. *Reset to defaults* removes the policy of the selected skill, and of no other, as a draft: it applies after a save and a reload, and *Discard* takes it back. The page offers only languages that are turned on and voices that fit. Another choice of languages removes voices that no longer fit, and adds the default voice of a language that would have none. Everything applies with *Save and Reload*, from the next answer on. An answer that is already being prepared may still get its language from the old policy and its voice from the new one, but never a voice that does not fit.

### Diagnostics

| | Voice turn (log, live trace, stored diagnostics) | Run (log) |
|---|---|---|
| Skill | `skill` | `skill` |
| Language of the request | `language` | `request_language`; unknown for the chat |
| Policy and result | `language_policy`, `reply_language` | `language_policy`, `response_language` |
| Voice | `voice_policy`, `reply_voice`, `reply_gain_db` | |

The gain is what Nexus asked the speech service for. The Activity page shows all of it in the stages of a voice turn. The HTTP API for conversations, the file of request records and the export to LangSmith are unchanged.

### Acceptance on the Donkey

**Kenneth tested the policies on 2026-12-30, said that they work great, and accepted them.** Results for the single rows below, and an assessment by Irene, were not recorded. The rows stay as a guide for later tests.

For Kenneth and Irene. Restart Nexus once first, because the code is new. All three languages have to be on. Set each policy under *Skill Response Policies*, press *Save and Reload*, and look at the turn under *Activity*.

| # | Language | Voice | Ask | Expected | Result |
|---|---|---|---|---|---|
| 1 | Same as the question | Default | The time in English, Italian and Spanish | As before the change | |
| 2 | Same as the question | Random, two voices for each language | Four times in Italian | Always Italian, and both voices are heard sooner or later | |
| 3 | Always Italian | Default | In English and in Spanish | Italian, with the Italian default voice | |
| 4 | Always Italian | Always one that is not the default | In English | Italian, with that voice | |
| 5 | Always Italian | Random, two voices | Four times in English | Italian, and only these two voices | |
| 6 | Random: Italian, Spanish | Default | Six times in English | Never English. Each language with its default voice | |
| 7 | Random: Italian, Spanish | Random, two voices for each | Six times in English | Never a voice of the other language | |

Also:

- [ ] Change a policy and press only *Save*: the next answer is as before. After *Reload*, it is not.
- [ ] With "always Italian", ask in the chat: the answer is Italian, and written with digits.
- [ ] In a turn on *Activity*, the policies, the voice and its volume are what was set and heard.
- [ ] Ask something that no skill answers, with "always Italian", in English: the answer is English, as before.
- [ ] Are the random voices about equally loud? Those that are no default voice speak at 0 dB.

With chance, a few answers in a row may be the same. Six in a row happen in about 3 of 100 tries with two choices.

## 9. Acceptance and closure

**Kenneth accepted all implemented functionality on 2026-12-30.** An acceptance is Kenneth's judgment after use. It does not say that each criterion was tried on its own.

| Accepted | Evidence |
|---|---|
| Times and dates in natural words, spoken and written | Kenneth's test, [recorded](milestone-05-spoken-datetime.md#8-physical-acceptance) |
| A voice for each language, chosen by the language of the answer | Kenneth's tests through the Donkey |
| A volume for each voice, applied by the speech server, and *Play* | Kenneth's [test through the Donkey](#volume) with all three voices |
| The panel *Languages and Voices*; *Save*, *Reload* and *Save and Reload* without a restart | Kenneth's confirmation |
| Policies of language and voice for each skill | Kenneth's test with the final code |
| The skill selector and *Reset to defaults* | Kenneth's acceptance; browser tests |

**Not recorded:** results for the single rows of the [checklist](#acceptance-on-the-donkey), an assessment by Irene, and scores for single voices.

### Conditions for the closure

| Condition | State |
|---|---|
| Functionality accepted by Kenneth | **Done,** 2026-12-30 |
| Final regression on `96bfe2c`: static checks, the main suite, and the browser tests in Chromium, Firefox and WebKit | **Passed,** 2026-12-30: 2198 and 480 tests, none failed; no findings of the static checks |
| Independent review | **Done, and accepted by Kenneth,** 2026-12-30 |
| Merge into `main`, approved by Kenneth | **Done,** 2026-12-30, as `1d8c9c5` |

**No condition:** publishing the changes of the speech server. Kenneth does that separately. Without them, voices work at a volume of 0 only; see [volume](#volume).

### Postponed by agreement

Confirmed by Kenneth on 2026-12-30.

| What | Where |
|---|---|
| A fourth language, and with it the property for the languages that a skill supports | [D19](../roadmap/deferred-work.md#d19-a-fourth-language) |
| Remaining physical validation, compared with the evidence of this milestone | [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) |
| Better voices | [D20](../roadmap/deferred-work.md#d20-better-voices) |
| Model evaluations, together with the proposed translation skill | [D21](../roadmap/deferred-work.md#d21-translation-skill), [D3](../roadmap/deferred-work.md#d3-evaluation-harness) |

**Milestone 03 stays open.** D2 and D3 stay mandatory for it.

The [handoff](../handoffs/milestone05.md) has the state for whoever continues.
