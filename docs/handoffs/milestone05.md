# Handoff: Milestone 05, multilingual conversation

Written 2026-12-30 for whoever continues, person or coding agent. Read `AGENTS.md` first, then the [architecture](../architecture.md) and the [handoff of Milestone 04](milestone04.md), which still describes the voice path and its operation.

| | State on 2026-12-30 |
|---|---|
| **Functionality** | Complete, and **accepted by Kenneth** |
| **Final regression** | **Passed** on `96bfe2c`; see [section 4](#4-tests-and-review) |
| **Independent review** | **Done, and accepted by Kenneth** on 2026-12-30 |
| **Closure** | **Closed on 2026-12-30:** merged into `main` as `1d8c9c5`, with Kenneth's approval |
| **Milestone 03** | Stays open. D2 and D3 are mandatory for it |
| **Next** | The [translation skill](../roadmap/deferred-work.md#d21-translation-skill) is proposed, with model evaluations. It needs a specification first |

## 1. Outcome

Nexus says the time and the date in natural English, Italian and Spanish, with a voice for each language. Each skill can answer in the language of the question, in a fixed one or in a random one, and with the default voice, a fixed one or a random one. All of it is set on the Settings page and applies without a restart.

| Accepted by Kenneth | Where it is specified |
|---|---|
| Natural words for dates and times; one response with a written and a spoken wording | [Spoken dates and times](../specifications/milestone-05-spoken-datetime.md) |
| A voice and a volume for each language, *Play*, the panel *Languages and Voices* | [Section 7](../specifications/milestone-05-multilingual-conversation.md#7-step-5-a-voice-for-each-language) |
| Policies of language and voice for each skill, the skill selector, *Reset to defaults* | [Section 8](../specifications/milestone-05-multilingual-conversation.md#8-step-6-how-each-skill-answers) |
| *Save*, *Reload* and *Save and Reload* for all of these | [Settings](../specifications/settings-page.md#4-what-can-be-reloaded) |
| A tool that makes reference voices on a Mac | [Section 6](../specifications/milestone-05-multilingual-conversation.md#6-step-1-reference-voices-from-macos) |

**Not recorded:** results for the single rows of the [checklist](../specifications/milestone-05-multilingual-conversation.md#acceptance-on-the-donkey), an assessment by Irene, and scores for single voices. See the [acceptance](../specifications/milestone-05-multilingual-conversation.md#9-acceptance-and-closure).

## 2. How an answer gets its language and voice

```text
nexus.toml ─> runtime ─┬─ LanguagePolicy ─> AgentEngine ─> RunContext.response_language ─> skill
                       │                                                                    │
                       │                                    SkillResult: text, spoken_text, language
                       │                                                                    │
                       └─ VoicePolicy ────> VoicePipeline ─> voice for that language ─> speech server
```

**Keep these properties,** in addition to those of [Milestone 04](milestone04.md#2-architecture):

- **A skill exists once,** in one `SkillRegistry` that both engines share, and does not know who asked.
- **The harness knows no voices.** It decides the language, and the voice pipeline the voice.
- **The arguments of a skill belong to the skill.** The harness neither reads nor changes them. The response language is part of the `RunContext`.
- **Nothing about a run or a setting is kept in a skill or in the registry.** Policies are immutable and are replaced by a reload, together with the voices. [Why they stay outside the registry](../specifications/milestone-05-multilingual-conversation.md#decisions-about-the-harness).
- **A voice that does not fit the language is never chosen.** Configurations that would need one are refused.
- Only `core/speech.py` knows the adapters of the speech services.

| Code | |
|---|---|
| `harness/policies.py`, `voice/policies.py` | The two policies |
| `harness/engine.py` | Resolves the language once, before the skill is executed |
| `core/speech.py` | Finds recordings, checks which voices fit, reads them |
| `core/runtime.py`, `prepare_answers()` | Replaces voices and policies in one step |
| `skills/datetime/spoken/` | The words, one module for each locale |
| `frontend/js/settings/settings.js` | Both panels. Names of skills come from the API |

## 3. Running it

As in [Milestone 04](milestone04.md#3-running-it), with these differences:

- **`assets/en-donkey` is in Git,** so voice works from the start. All other recordings are not, and each installation makes its own; see [Installation](../installation.md#voice).
- **Volumes need a speech server with `output_gain_db`.** The change exists only in the local repository of the server on Kenneth's computer. **Kenneth publishes it separately, and it is no condition for this milestone.** With an older server, answers with a volume other than 0 fail with `gain_unsupported`, and all others work.
- The local `config/nexus.toml` holds Kenneth's voices, volumes and policies. It is not in Git, and must not be replaced.

## 4. Tests and review

| Run | Commit | Result |
|---|---|---|
| Complete, with Chromium, Firefox and WebKit | `7b27dcd`, before the policies of skills | Main suite: 2162 passed. Browsers: 474 passed. Ruff, format and Pyright without findings |
| Main suite, during development | Content of `96bfe2c`, except for a small later change of one test | 2198 passed. The changed file was run again: 35 passed |
| Browser tests, Chromium and WebKit | Content of `96bfe2c` | 320 passed |
| **Final: complete, with Chromium, Firefox and WebKit** | `96bfe2c`, 2026-12-30 | **Main suite: 2198 passed. Browsers: 480 passed. None failed.** Ruff, format and Pyright without findings. Only documents were changed while it ran |
| **Independent review** | Reviewed commit and findings were not recorded here | **Done, and accepted by Kenneth** on 2026-12-30 |

## 5. Known limitations

- **Volume:** in a random choice, a voice that is nowhere a default voice speaks at 0 dB ([D20](../roadmap/deferred-work.md#d20-better-voices)).
- **Languages of a skill:** a policy can name a language that a future skill does not have ([D19](../roadmap/deferred-work.md#d19-a-fourth-language)).
- **Chat with the model:** the language of a chat message is not detected. That matters once a model calls skills.
- **A reload during an answer** may combine the old language with the new voice policy, but never a voice that does not fit.
- Recognition and its choice of language are as in Milestone 04 ([D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language)).

## 6. Deferred work

The [register](../roadmap/deferred-work.md) is the authority.

| Topic | Entry |
|---|---|
| Remaining physical validation. *Save and Reload* is partly shown, everything else is open | [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) |
| A fourth language, and the languages that a skill supports | [D19](../roadmap/deferred-work.md#d19-a-fourth-language) |
| Better voices. `en-donkey` had to be replaced before the repository is shared, which was [decided differently](../roadmap/deferred-work.md#d33-publication-considerations) on 2027-01-01 | [D20](../roadmap/deferred-work.md#d20-better-voices) |
| Translation skill, with model evaluations | [D21](../roadmap/deferred-work.md#d21-translation-skill) |
| Evaluation set for Milestone 03 | [D3](../roadmap/deferred-work.md#d3-evaluation-harness) |

## 7. Closure

All [conditions](../specifications/milestone-05-multilingual-conversation.md#conditions-for-the-closure) are met. The next work needs a new branch from `main`, and a specification.
