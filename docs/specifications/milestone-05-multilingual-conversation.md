# Milestone 05: multilingual conversation and assistant experience

**Status:** initial plan, 2026-12-29, **proposed** for Kenneth's review. The direction and step 1 are approved by Kenneth; everything else needs its own approval before it is built.
**Code baseline:** `cd7f3dd`, branch `feature/multilingual-conversation`.

## 1. Goal

Nexus sounds natural in each language it speaks, and further languages and voices can be added without a redesign.

**Experiments come first.** What a language or a voice needs in the configuration is decided after listening, and not before. This is no redesign of the architecture.

## 2. Steps

| # | Step | Result | State |
|---|---|---|---|
| 1 | Reference voices from macOS | `scripts/macos_voice_reference.py` | Implemented, awaits review |
| 2 | Experiments with reference voices for Qwen3-TTS | [EXP-015](../learning/experiments/EXP-015-Reference-Voices.md): assessments by Kenneth and Irene | Audio generated; the listening is open |
| 3 | Natural answers about time and date in each language | Wording of the `datetime` skill; [EXP-016](../learning/experiments/EXP-016-Spoken-Dates-and-Times.md) about libraries, with the decision for our own rules; [EXP-017](../learning/experiments/EXP-017-Spoken-Answers.md) with audio | [Implemented](milestone-05-spoken-datetime.md); wording [accepted by Kenneth](milestone-05-spoken-datetime.md#8-physical-acceptance) on 2026-12-30 |
| 4 | Validated voices and spoken languages in the configuration | Specification, then code | Planned; needs 2 |
| 5 | A default voice for each language | [Section 7](#7-step-5-a-voice-for-each-language) | Smallest version implemented, for the physical acceptance of step 3; which voices are good is open |
| 6 | Policies of language and voice for skills | Specification | Planned; needs 4 and 5 |
| 7 | Adding a spoken language | A documented procedure, tried with one more language | Planned; needs 4 |
| 8 | Multilingual evaluation, and the postponed physical validation | Evaluation set; trials of [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) | Planned |

## 3. Questions for the experiments

- Does the accepted English reference give Italian and Spanish an accent, and does a reference in the same language avoid it?
- Is one voice for all languages good enough, or does each language need its own?
- Does a voice stay the same from answer to answer? This was the problem of [EXP-013](../learning/experiments/EXP-013-Steady-Voice.md).
- Are times better spoken from digits, such as `14:35`, or from words?

## 4. What a language needs today

Read in the code at the baseline, as a starting point for steps 4 to 7. No change is proposed yet.

| Part | Today |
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
- **One exception, decided by Kenneth on 2026-12-29:** `assets/en-donkey.wav` with its `.txt`, so that voice works from the start. It is `donkey-reference-steady-1` under another name, byte for byte: synthesized with a voice cloned from a recording of a film character ([EXP-013](../learning/experiments/EXP-013-Steady-Voice.md)). Nobody gave permission for it, so it has to be replaced before the repository is made public or shared.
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

**Not included:** uploading a recording on the page, several voices for one language, random choice, a catalogue of voices, and a voice chosen by a skill or a user.
