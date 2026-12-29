# Milestone 04: closure assessment

**Status:** assessment **accepted by Kenneth on 2026-12-29,** with the [decisions](#9-decisions) below. **The remaining physical session is deferred** as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) and no longer a condition. 04.2, Settings and ADR 0009 are accepted. The final review is accepted, and the final test run passed. **Kenneth formally accepted the milestone on 2026-12-29. It is closed,** with the merge into `main` as `6830101`.
**Code:** `c672e61`, in `main` since the merge `6830101`. EXP-014 was recorded with `00a5651` and earlier. Since then, a name in the code changed, and the two findings of the final review were corrected.
**Criteria:** [Milestone 04](milestone-04-voice.md#11-checkpoints), [04.2](milestone-04-speech-services.md#10-tests-and-acceptance), [04.3](milestone-04-conversation.md#9-order-and-acceptance), [diagnostics](voice-diagnostics.md#11-acceptance), [settings](settings-page.md).

## 1. Result

**The goal is reached:** somebody says the wake word and a request to the physical Donkey, and hears the answer, in three languages.

No defect is known that prevents the closure. [Section 10](#10-criteria-at-the-closure) sums up the criteria. Rows that are open in section 2 were **not shown,** and are deferred.

## 2. Criteria on the physical Donkey

**Open** and **Partly** now mean: deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation), and not passed. What was shown is the accepted baseline.

| Criterion | Evidence | State |
|---|---|---|
| The time, without a model | [EXP-014](../learning/experiments/EXP-014-Household-Languages.md), 4 of 4 | **Shown**, in three languages |
| A general question; one request in each language | EXP-014 | **Shown** |
| Main measure: waiting time | EXP-014: median 2.1 s for a skill, 3.0 s for the model | **Shown** |
| The voice is accepted | [EXP-013](../learning/experiments/EXP-013-Steady-Voice.md) | **Shown** for English. Italian and Spanish: Kenneth's word is missing |
| The privacy gate | [Confirmed](milestone-04-voice.md#privacy). Both servers are still the same versions, on loopback only | **Shown** |
| A follow-up that needs the previous turn, also across languages | Not recorded | **Open** |
| The wake word alone ends quietly | [EXP-012](../learning/experiments/EXP-012-Listening.md#acceptance-of-the-rule), **with the limit 0.85. Kenneth now uses 0.60** | **Open again** |
| Interrupting a reply starts a new turn | Shown for the device in [EXP-010](../learning/experiments/EXP-010-Device-Audio.md), and with simulations. Not recorded for a conversation | **Open** |
| Each stopped service leads to the specified ending | Simulations only | **Open** |
| Nexus is killed during a reply, and the next request is answered | Not tried with voice | **Open** |
| No words or audio in files and logs after a live session | [Automated](milestone-04-conversation.md#9-order-and-acceptance) with synthetic sentences. Not searched after real use | **Open** |
| Settings changed with *Reload* and *Save and Reload*, and a voice with a restart | Kenneth used the page and changed the limit. The exact trials are not recorded | **Partly** |
| Diagnostics explain failures afterwards, without an open page, also after a restart | EXP-014 was reconstructed from them. An interruption and a stopped Whisper are missing | **Partly** |
| 20 requests and 10 activations without speech, counted | EXP-014: 20 requests, 15 with confirmed playback, 5 refused. One of the 15 was Spanish, detected as English and answered in English. **Accepted as the baseline.** It does not verify that the answers were correct. The activations are missing | **Partly** |
| Kenneth judges recognition and endpointing | Kenneth considers the primary objectives achieved, and asked to record recognition quality, language selection and endpointing as limitations | **Accepted with limitations,** [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language) |

## 3. Automated criteria

**All are met.** On 2026-12-29, each open one was matched with its tests, and is ticked in its specification.

| Run | Commit | Result |
|---|---|---|
| Complete standard run | `2dc040b`, clean working tree | **2033 passed, none failed or skipped** |
| `ruff check`, `ruff format --check`, Pyright for the application and for the browser tests | `2dc040b` | No findings |
| Complete browser run, 468 tests | `a5c360a` | Chromium: 156 passed. Firefox: 152 passed, 4 failed. WebKit: 153 passed, 3 failed |
| The four tests with these 7 failures, corrected | `cde5234` | 12 of 12 passed, in all three browsers |
| Browser tests of the pages for voice turns, after the last correction | `c672e61` | 20 passed, Chromium only |

- `2dc040b` has the same code as `c672e61`. Later commits of this closure change documents only.
- All 7 failures were [faults of the tests](../handoffs/milestone04.md#tests). **The complete browser run was not repeated.** After it, only two labels changed on the page, and Firefox and WebKit have not run with these.

## 4. Blocking or later

**Blocking for closure:**

| # | What | Why |
|---|---|---|
| B1 | ~~A short session with the Donkey for the open rows of section 2~~ | **Deferred by Kenneth** as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation). They are mostly criteria about safety, privacy and recovery |
| B2 | ~~A decision about `min_language_probability`~~ | **Decided:** 0.60 locally, the default stays 0.85 |
| B3 | ~~Independent review~~ | **Done and accepted by Kenneth on 2026-12-29.** Two findings (P2), corrected in `c672e61`; the corrections were reviewed too. See the [handoff](../handoffs/milestone04.md#reviews) |
| B4 | ~~The complete test run in three browsers, and the standard run~~ | **Done** on 2026-12-29, see [section 3](#3-automated-criteria) |
| B5 | ~~Documents: [section 7](#7-documents)~~ | **Done** |

**Known behavior that D18 has to judge.** If only the lead-in was heard and Whisper reports a language that is not configured, the Donkey plays the tone. That is as [specified](milestone-04-conversation.md#the-failure-tone), but it contradicts "a wake word without a request ends quietly". Turn 6 of EXP-014 was such a case: with the limit of 0.60, the wake word alone led to a tone. With 0.85, it would have ended quietly. If the session shows that it matters, a correction needs Kenneth's decision.

**Later improvements, not blocking:**

| Improvement | Register |
|---|---|
| Streaming speech to the Donkey while it is synthesized | [D12](../roadmap/deferred-work.md#d12-faster-voice-replies), high priority |
| Quality of recognition; choosing among configured languages only; a language for each device or speaker | [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language) |
| Refinement of endpointing; Silero | D12 and [D10](../roadmap/deferred-work.md#d10-second-speech-detector-and-comparison) |
| Keeping the model loaded, to avoid 7 to 11 s | D12 |
| Browser and Donkey share the model; the later request is refused as busy | [D15](../roadmap/deferred-work.md#d15-shared-access-to-the-model) |
| Nexus on the Raspberry Pi with services on another computer | [D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer) |

## 5. Step D of the diagnostics

| Part | Essential? | If it is deferred |
|---|---|---|
| `voice_turn` in the standard file and in Activity | **No** | Without persistent diagnostics, a turn is visible in the log and briefly in the device events only |
| "Never finished" for a turn that Nexus did not survive | **No** | Activity does not say it. The stored events show it |
| Language probabilities in standard records | **No** | They exist while diagnostics are on |
| `speaking` in the Lab | **No** | Conversations test the same path |
| The remaining physical criteria of 04.3 | First judged essential, then deferred | [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) |

**Decided by Kenneth:** the first four are deferred as [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records). The criteria of [04.3](milestone-04-conversation.md#9-order-and-acceptance) and [04.4](milestone-04-voice.md#checkpoint-044-records-and-closure) name the change.

## 6. The session with the Donkey

**Deferred** as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation). The plan stays valid. The wake word is "Hey Jarvis".

About 25 minutes [estimate]. A quiet room, persistent diagnostics on, confidence limit 0.60, **no page of Nexus open** until step 9. Nexus stores times, languages, outcomes and playback itself. **Kenneth writes down only what is in the last column.**

**Before:** stop Nexus and start it again with its log in a file:

```bash
uv run --extra langsmith nexus serve 2>&1 | tee -i /private/tmp/nexus-session.log
```

| # | Do | Expected | Kenneth notes |
|---|---|---|---|
| **1** | Say only the wake word, 10 times, and wait for the end each time. The last three with a television or music | Quiet | How often: quiet, tone, invented answer |
| **2** | One conversation without long pauses: "What time is it?"; "Qual è la capitale della Francia?"; "¿Cuántos habitantes tiene esa ciudad?"; "What language do they speak there?" | Each answer in its language. "Esa ciudad" is understood as Paris, "there" as Paris or France | Correct or not, for each. Is the voice acceptable in Italian and in Spanish? |
| **3** | "Tell me a story about a purple penguin." **During the answer,** which may last only a few seconds, say the wake word and "What time is it?" | The story stops, and the time follows | Did it stop? Was the time right? |
| **4** | Set the end silence from 0.8 to 1.0 in an editor, press *Reload* in Settings, and close the page. Ask the time. Then set it back to 0.8 with *Save and Reload* | An answer, slightly later | Done |
| **5** | **Quit Ollama.** In each language, a general question, the time and the date: "Why is the sky blue?", "What time is it?", "What date is it?"; "Perché il cielo è blu?", "Che ore sono?", "Che data è?"; "¿Por qué el cielo es azul?", "¿Qué hora es?", "¿Qué fecha es hoy?". Start Ollama again | General: a spoken message that the model is not available. Time and date: normal answers | Language, content and pronunciation right? |
| **6** | **Stop Whisper** ([commands](#stopping-and-starting-the-speech-services)), ask the time. Start it, ask again | Two falling notes; then the time | Was the tone audible, and clearly no answer? |
| **7** | **Stop Qwen3-TTS,** ask the time. Start it, ask again | The same | The same |
| **8** | "Tell me a story about a green elephant." **During the answer,** in another terminal: `kill -9 $(lsof -nP -iTCP:8000 -sTCP:LISTEN -t)`. Start Nexus again, with `tee -a -i` in the command above. Wait until the Donkey is connected, and ask the time | The time. After the start, the device may need up to about a minute | Answered? After how long? |
| **9** | Open Activity and look at the turns of steps 1, 3, 6 and 7 | Each is explained: its stage and its reason | Is any explanation missing or wrong? |

**Afterwards, Claude**

- exports the measurements of all turns, without text, and records them;
- searches the log, `data/requests.jsonl`, the other files in `data/` and new temporary files for "penguin" and "elephant". They may be found in `data/voice-diagnostics/` only;
- checks that both speech services run the same files, on loopback only.

**What needs a correction at once:** an invented answer to a wake word alone, a device that does not recover, words outside the diagnostic store, a missing tone, or an answer in the wrong language after a correct detection. A refused real request does not, and is counted. A tone after a wake word alone is counted and discussed.

### Stopping and starting the speech services

They have to run as before, or the [privacy gate](milestone-04-voice.md#privacy) applies again.

```bash
# Whisper
kill $(lsof -nP -iTCP:5001 -sTCP:LISTEN -t)
(cd ~/Public/projects/python/Languages/whisper-fastapi && nohup .venv-mlx/bin/python -u mlx_whisper_fastapi.py \
  --host 127.0.0.1 --port 5001 --model mlx-community/whisper-large-v3-turbo >> /private/tmp/nexus-whisper.log 2>&1 &)

# Qwen3-TTS
kill $(lsof -nP -iTCP:7500 -sTCP:LISTEN -t)
(cd ~/Public/projects/python/ai/tts-serve && QWEN3TTS_MLX_HOST=127.0.0.1 nohup .venv/bin/python -u \
  impl/server_qwen3TTS_mlx.py >> /private/tmp/nexus-tts.log 2>&1 &)
```

The first request after a start may be slow or fail with the tone, because the model is loaded. Then ask once more, and note it.

### What is not repeated

| Criterion | Existing evidence |
|---|---|
| 20 counted requests; one request in each language | EXP-014 |
| Requests directly after the wake word, and after a pause | [EXP-012](../learning/experiments/EXP-012-Listening.md#acceptance-of-the-rule) |
| Playback, acknowledgement, and recovery of the connection | [EXP-010](../learning/experiments/EXP-010-Device-Audio.md) |
| Speed of the services, also under load | [EXP-011](../learning/experiments/EXP-011-Speech-Services.md) |
| The voice in English | [EXP-013](../learning/experiments/EXP-013-Steady-Voice.md) |
| Changed settings apply to the next turn, with a new revision | EXP-014, turns 1 and 2: the limit of 0.85, then 0.60. Step 4 adds the way through an editor |
| Another voice after a restart | EXP-013: the voice was changed that way. Saving it in Settings is covered by automated tests only |
| Turns are explained later, after a restart, without an open page | EXP-014: turns from 07:38 were read after the restart at 09:06 |
| Browser chat during a voice turn; shutdown during a reply | Automated: `test_browser_chat_works_during_a_voice_turn`, `test_shutdown_during_a_reply_tells_the_device` |

## 7. Documents

| Document | State |
|---|---|
| [Execution flow](../learning/nexus-execution-flow.md) and [architecture](../architecture.md) | **Accepted by Kenneth on 2026-12-29** |
| [EXP-014](../learning/experiments/EXP-014-Household-Languages.md) | **Complete,** with the confirmed speakers |
| [From experiments to engineering decisions](../learning/milestone-04-engineering-findings.md) | Written: seven findings with evidence, decision, code, validation and limits |
| [ADR 0009](../adr/0009-voice-integration.md), voice integration | **Accepted by Kenneth on 2026-12-29** |
| README | Corrected |
| Corrections: example configuration and the same comment in `core/config.py`; the diagram in the diagnostics specification | Done. The diagram names the standard records as deferred |
| [Study record](../learning/agent-harness-engineering.md) of agent harness engineering, which replaces the study progress document | Initial version written, and compared with the merged code; still to be expanded |
| Register of deferred work | Updated |
| [Handoff](../handoffs/milestone04.md) | Written |
| This record, with ticked criteria | Done |

## 8. Order of the closure

1. ~~Kenneth decides section 9.~~
2. ~~The session with the Donkey (B1).~~ Deferred.
3. ~~Independent review of the code; corrections.~~
4. ~~The corrections of comments named in section 7.~~
5. ~~The complete test run: Ruff, format, Pyright, the standard tests, and the browser tests.~~
6. ~~Pull request to `main`. Kenneth accepts the milestone and authorizes the merge.~~ Merged on 2026-12-29 as `6830101`.

**Milestone 03 stays open.** Its context management ([D2](../roadmap/deferred-work.md#d2-advanced-context-management)), small evaluation ([D3](../roadmap/deferred-work.md#d3-evaluation-harness)), validation record and handoff are still mandatory. D2 is also the natural next step towards memory.

## 9. Decisions

By Kenneth on 2026-12-29.

| # | Question | Decision |
|---|---|---|
| 1 | Step D | Deferred, and the acceptance criteria are changed |
| 2 | Recognition and endpointing | Accepted with their documented limitations |
| 3 | Confidence limit | 0.60 stays in the local configuration for the physical tests. **Ten silent wake words are not enough evidence for a general default,** so it stays 0.85 |
| 4 | Baseline | The 20 requests of EXP-014 count. Confirmed playback is kept apart from verified correctness |
| 5 | Scope | No new voice functionality, and no further architectural changes |
| 6 | Physical session | Deferred to the next development phase; no condition for the closure |
| 7 | Acceptance | ADR 0009, checkpoint 04.2 and Settings are accepted |
| 8 | Final review | Accepted, with both ranges and the corrections up to `c672e61` |
| 9 | Milestone 04 | **Formally accepted;** the merge of pull request 8 into `main` is authorized |
| 10 | Two trials of 04.2 with the real services, see section 10 | Deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation), not passed |

## 10. Criteria at the closure

| | State |
|---|---|
| Automated criteria of 04.1 to 04.4, Lab, diagnostics and Settings | **Met,** see [section 3](#3-automated-criteria) |
| Physical criteria of 04.1 and the Lab | **Met,** [EXP-010](../learning/experiments/EXP-010-Device-Audio.md) |
| Conversation in three languages, waiting time, 20 counted requests, privacy gate | **Shown,** see [section 2](#2-criteria-on-the-physical-donkey) |
| Recognition, choice of language and endpointing | **Accepted with limitations,** [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language) |
| Voice turns in the standard records, "never finished", `speaking` in the Lab | **Deferred by Kenneth,** [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records) |
| Open and partly shown rows of section 2 | **Deferred by Kenneth,** [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation). Not passed |

**Two trials of 04.2 with the real services were never recorded.** They came up when the criteria were matched. **Kenneth deferred both as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) on 2026-12-29. They are not passed:**

| Criterion | What exists |
|---|---|
| Both Lab experiments pass from the terminal, in all three languages | From the page, all 21 passed ([EXP-011](../learning/experiments/EXP-011-Speech-Services.md#from-the-page)). From the terminal, automated tests with simulated services |
| With a stopped service, its Lab experiment ends with `unavailable`, and the other one still passes | Automated tests with simulated services |

Neither is a known defect.
