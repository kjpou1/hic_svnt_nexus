# Settings: page, saving and reload

**Status:** approved in principle by Kenneth on 2026-12-28, with the [decisions](#12-decisions) below, and **accepted on 2026-12-29** after an independent review of `dc97f8f`. **S1 and S2 are implemented.** The recorded trials on the Donkey are deferred as [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation).
**Extended on 2026-12-31:** [section 13](#13-mcp-servers), MCP servers. Approved as boundaries in [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md). **Managing servers and discovering their tools are implemented.** Sections 1 to 12 describe `nexus.toml` and stay valid.  
**Changed from the second version:** a change is activated only by an explicit action, and no longer automatically. *Save* and *Reload* are separate.
**Builds on:** the [direction of Milestone 03](milestone-03-inference.md#frontend-settings-and-persistence-direction), [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md) and [D4](../roadmap/deferred-work.md#d4-provider-discovery-and-settings).

## 1. Goal

A permanent page to inspect, edit, save and reload the configuration, for administration and for experiments. **First use:** change a value of speech detection or endpointing, press *Save and Reload*, and run the next experiment, without a restart.

- **The active `nexus.toml` is the only persistent source,** also if it was named with `--config`. No database, no second file with overrides, no copying or downloading. MCP servers have [a file of their own](#13-mcp-servers), which overrides nothing here.
- **The existing Pydantic models are the only rules and defaults.** The page has none of its own.
- The existing precedence stays: arguments, `NEXUS_*` variables, `.env`, file.

**Not included:** automatic activation, a file watcher, entering keys, uploading voices, adding or removing devices and profiles, a list of available models, and restarting Nexus from the page.

## 2. States

| State | Meaning | Kept in |
|---|---|---|
| **Draft** | Edited on the page, not saved | The browser page only |
| **Saved** | In the file | `nexus.toml` |
| **Active** | Used by the running Nexus | The runtime |

**An override can stand between saved and active.** If a variable determines a value, neither saving nor reloading changes it. So active is compared with what the file gives *together with* `.env`, the variables, `--port` and `--lan`. Otherwise, the page would demand a reload forever. An overridden field names its source and cannot be edited.

States are compared **by value and not by file**, so a changed comment demands nothing.

| Shown | When |
|---|---|
| **Unsaved changes** | Draft differs from saved |
| **Reload available**, with the settings | A setting that can be reloaded differs |
| **Restart required**, with the settings | Another setting differs |
| **The file is invalid**, with the reason | Nexus keeps the active configuration |
| Nothing | All are equal |

## 3. Actions

| Action | Effect | Available |
|---|---|---|
| **Save** | Validates and writes. Activates nothing | With a draft |
| **Save and Reload** | The same, then *Reload* | With a draft that changes a setting that can be reloaded |
| **Reload** | Activates what is saved | If such a setting differs, whoever changed the file |
| **Discard** | Forgets the draft. Does not undo a save | With a draft |

**A reload activates every reloadable setting that differs, or none.** Settings that need a restart stay as they are and stay listed. The answer names both.

### Changes by an editor

While the page is visible, it asks for the state every two seconds. The backend then looks at the file. **There is no background task and no watcher:** if nobody looks, nothing needs to be noticed. *Reload* is offered directly, without another *Save*. A draft is kept, and the new saved value is shown beside it.

## 4. What can be reloaded

Determined from the code, and not assumed:

| Boundary | Settings | Finding | First version |
|---|---|---|---|
| **Next voice turn** | `voice.languages`, `min_language_probability`, `listening.*`, `vad.webrtc.mode` | Plain values of `VoicePipeline`. Each turn gets a new detector anyway | **Reload** |
| **Next run of the harness** | `inference.system_prompt`, `max_output_tokens`, `max_history_characters`; `assistant.step_timeout`, `max_message_length`, `timezone` | `AgentEngine` has no state of its own, so another one could serve the next run while old runs end with theirs | Restart; the easiest extension |
| **Replacing an adapter** | `voice.stt.*`, `voice.tts.*`, the active profile | **The adapter itself counts its running requests.** A new one beside a busy one would admit a second request and so bypass admission. It would have to wait until the old one is idle and refuse others meanwhile | Restart |
| **Reconnecting a device** | `devices[].*` | A session keeps its settings for life and owns the only connection. The old one must have ended completely before the new one begins. Adding or removing a device also concerns the registry and the voice workers | Restart |
| **Restart** | `backend.*`, `app_name`, `voice.enabled`, whether `vad`, `stt` and `tts` exist, `inference.enabled`, `observability.*`, `assistant.max_conversations`, `max_turns` | They decide what is created at the start: the server and its `Host` check, the pipeline, the HTTP client, the writers, and the store that holds the conversations | Restart |

**Added on 2026-12-28:** `voice.diagnostics.*` can be reloaded too. The runtime owns the store all the time, and a reload replaces only its immutable policy. See [Persistent Voice Diagnostics](voice-diagnostics.md#6-settings). **Added on 2026-12-31:** so can `observability.inference_diagnostics.enabled`, which uses the same store. The group is now called *Diagnostics*.

**Added on 2026-12-30:** the voices of speech synthesis and their volumes can be reloaded too, because a restart for every voice that one tries is a nuisance. **The adapter is not replaced:** it keeps its connection and its count of requests, and only gets other voices. A reply takes its voice when its synthesis begins, and keeps it. All recordings are read before anything is replaced, so one that cannot be used leaves the active voices as they are. This does not change the revision, which says how voice listens; the record of each turn names the voice that was used. The address, the time limit and the seed still need a restart. The [policies of the skills](milestone-05-multilingual-conversation.md#8-step-6-how-each-skill-answers), `skills.*`, are replaced together with the voices, in the same step. Kenneth confirmed on 2026-12-30 that *Save and Reload* works for the voices and volumes.

So **six settings of voice** can be reloaded at first: languages, confidence, end silence, both lead-in times and the detector's mode. None owns a connection, a task or a file, and none decides where data is sent. They are one fixed list in the code. A test demands that every setting has a boundary, so a new one cannot be forgotten.

**`voice.enabled = false` in the file does not stop voice until the restart.** Because this concerns privacy, the page never shows the saved value alone. It says "Voice is still active. Restart Nexus to turn it off", at the top and until that has happened. Every other setting that needs a restart shows its active value beside the saved one.

## 5. Mechanism

**One immutable snapshot, and no framework.**

1. `VoiceTuning` is a frozen value with the six settings, the detector factory and a **revision**: 1 at the start, one more after each reload that changes one of them. Diagnostics do not change how voice behaves, so they do not count.
2. `NexusRuntime` holds the current one. A reload replaces it with one assignment on the event loop.
3. **A turn takes the snapshot once, at its beginning.** Today, the pipeline reads the limits when listening begins and the confidence after recognition, so replacing single values would mix old and new ones within a turn. An experiment of the Lab takes the snapshot when it is requested.
4. Old snapshots disappear when the last turn that uses them ends. Nothing is interrupted, counted or closed.

**Steps of a reload,** one at a time, under the same lock as saving:

1. Read the file, and refuse with 409 if it is not the version that the page showed.
2. `load_settings`, then the activation rules, in a thread.
3. Create the new detector and try it.
4. Replace the snapshot.

A problem in 1 to 3 leaves the active configuration untouched.

**Active settings are therefore** those of the start, with the six current values. `NexusRuntime.settings` itself stays unchanged, so everything else keeps what it was built with.

### Who is responsible

| Part | Responsible for |
|---|---|
| **Application runtime** (`core/`) | Reading, precedence, validation, activation, the current snapshot, and who owns which resource |
| **Voice pipeline** | Taking one snapshot for each turn |
| **Harness** | **Nothing about configuration.** It is given immutable values when an engine is created and keeps them for each run. It does not know files, revisions or reloads, and does not change here |
| **Backend** | Access, and translating between HTTP and the runtime |
| **Page** | The draft |

## 6. Saving

1. Under the lock, read the file and compare its SHA-256 with the one that the page showed. If it differs: 409, and nothing is written.
2. Change only the affected values. **Comments, order and other settings stay.**
3. Write to a temporary file in the same folder, with the permissions of the original, and `fsync`.
4. Validate that file as the next start would: `load_settings`, then the activation rules, such as loopback addresses and readable voice files. **A file with which Nexus would not start is never saved.** These rules must be callable without creating a runtime; today, the one for inference is reached only through its constructor.
5. Compare the original once more, keep it as `nexus.toml.bak`, which Git has to ignore, and replace it with `os.replace`. A symbolic link is resolved first.

**What remains:** an editor can write in the instant between comparing and replacing, or later overwrite the file with an old version that it still has open. Files offer no protection from that. The backup and the display of the saved values limit the damage.

**Saved and activated are reported separately:**

| Case | `saved` | `activated` | The page says |
|---|---|---|---|
| Validation fails | no | no | Which setting and why. The draft stays |
| *Save* | yes | no | Reload available, or restart required |
| *Save and Reload* | yes | yes | Applies from the next turn, with the revision |
| *Save and Reload*, but activation fails | **yes** | **no** | Saved, but not active. The previous configuration runs on, and why |

**Writing TOML needed a new dependency,** because the standard library only reads it.

| Alternative | Judgement |
|---|---|
| **`tomlkit`** | **Chosen.** Keeps comments and order. Pure Python, no dependencies |
| `tomli-w` | Would delete all comments |
| Replacing text ourselves | A parser of our own, for a file that must not be damaged |

## 7. Groups and first editable settings

| Group | Sections | First version |
|---|---|---|
| General | `app_name`, `assistant` | Read |
| Devices | `devices` | Read |
| **Languages and Voices** | Since Milestone 05: `voice.languages`, and the voice and volume [for each language](milestone-05-multilingual-conversation.md#the-panel-of-languages-and-voices) | **Edit, and reload** |
| **Skill Response Policies** | Since Milestone 05: `skills.<name>`, for [each registered skill](milestone-05-multilingual-conversation.md#8-step-6-how-each-skill-answers), also without a section in the file | **Edit, and reload** |
| **Voice** | `voice.enabled` (read), confidence, `listening`, `vad` | **Edit, and reload** |
| **Speech Services** | `voice.stt`, `voice.tts`: timeouts, loopback addresses, seed | **Edit, then restart** |
| Inference | `inference` | Read |
| **Inference: Routing** | Since Milestone 06: `routing.llm`, [whether the model may choose skills](milestone-06-llm-router-design.md#9-the-setting), and its time limit | **Edit, then restart** |
| Observability | `observability` | Read |
| Advanced | `backend` | Read |

- **Recognition confidence is a slider in percent,** in steps of 1 %. The file keeps the number from 0 to 1.
- **The arrows of a field in seconds move it by 0.1 s.** Values between can still be typed and saved.
- **The lead-in and its pause share 4.5 s.** Once a field is left with a value that exceeds this, the page lowers the other one, as a draft. The backend still checks the sum.
- **A pause that is not longer than the end silence has no effect,** because both count from the same silence. The page says so, and allows it.
- **`voice.enabled` is not editable.** It belongs to the [privacy gate](milestone-04-voice.md#privacy), and stays a deliberate change of the file.
- **A reference voice is chosen as a pair, by name:** each `name.wav` in `assets/` or `assets/voice-references/` with a `name.txt` beside it. The browser neither gets nor sends a path, the recording or its words. A voice elsewhere is shown as "custom".
- Read-only groups become editable group by group, each with its own decision about protection.

## 8. API

| Route | |
|---|---|
| `GET /api/settings` | The hash of the file, the active revision, the state, and for each setting: group, saved, active, default, limits, boundary, source of an override, editable. Also the name and description of each registered skill |
| `GET /api/settings/voices` | Names of the reference voices |
| `POST /api/settings/voice-preview` | Added in [Milestone 05](milestone-05-multilingual-conversation.md#volume): `{"language": "it", "volume_db": 6}`. Returns a spoken sentence as WAV, and saves nothing |
| `PATCH /api/settings` | `{"file": "<hash>", "changes": {"voice.listening.end_silence": 0.7}, "reload": false}`. `null` removes a setting, so that the default applies |
| `POST /api/settings/reload` | `{"file": "<hash>"}` |

- Limits and defaults come from the models. The page has only labels and explanations.
- 409: the file has changed. 422: setting and reason for each problem. 403: see section 9.
- Only editable settings are accepted. Everything else is refused, and not ignored.
- `PATCH` and `reload` answer with `saved`, `activated`, `problem` and the new state.
- An invalid file does not break the page. It shows the active values and the message of `load_settings`, and allows no saving until the file is corrected.

## 9. Protection and records

| Risk | Rule |
|---|---|
| Another computer | `require_this_computer` for all routes, like the Lab, also with `--lan` |
| Another website in the browser | The checks of `Origin`, `Sec-Fetch-Site` and `application/json` that the Lab has |
| Keys | Never returned, accepted or logged. Only "available" or "missing". `api_key_env` is not shown, because a key may have been entered there by mistake |
| Voice | Neither recording, words nor paths are returned |
| Rejected values and unknown names | Never repeated in an answer or the log |
| Writing elsewhere | The only target is the file with which Nexus was started, and its backup. No path comes from the browser |
| Sending data elsewhere | No address outside loopback can be saved in `nexus.toml`. For MCP servers, [section 13](#13-mcp-servers) applies |

**Other programs and users of this computer are not kept out.** The [register](../roadmap/deferred-work.md#blockers-that-are-not-deferred) demands authentication before settings can be controlled by a browser, and [decision 1](#12-decisions) is a limited exception to that.

**Recorded in the log:** each save and reload with its result, the short hash of the file, the revision, and the names of the changed settings. Old and new values only for the settings of section 4 that can be reloaded, which are numbers, language codes and one switch. **Each `voice_turn` and each Lab experiment that uses the settings names its revision,** also in a saved result. A revision number begins again at 1 with each start, so the saved result of the Lab also contains the six values, and the log has them at the start and at each reload.

## 10. Settings, Lab and Activity

| Page | Purpose | Connection |
|---|---|---|
| **Settings** | Configure | Links to the Lab after a reload |
| **Lab** | Evaluate one capability | Uses the active snapshot. Shows its values and revision with `listening` and `live-recognition`, and a hint if a reload is available |
| **Activity** | Observe | Shows the revision of each voice turn, once its list exists (04.3, commit 4) |

The Lab does not get settings of its own. Otherwise, a value could be proven there that Nexus does not use.

The page is `#settings` in the navigation, with modules in `frontend/js/settings/` and the existing styles. Groups are sections of one page. States are distinguished by text, and not only by colour. Groups that can only be read are folded. A draft is kept while another page of Nexus is shown, and the navigation says "Unsaved". The browser asks before the page is closed or loaded again.

## 11. Order and acceptance

| Step | Contains | Needs |
|---|---|---|
| **S1** | The snapshot, `GET`, `reload`, and the page with all groups, states and the *Reload* button. Editing happens in an editor. **Live experiments are possible** | Nothing new |
| **S2** | Draft, *Save*, *Save and Reload*, *Discard* | `tomlkit`, accepted |
| **S3**, not designed | More editable groups, more boundaries, choosing a model (D4) | |

**S1:**

- [x] Automated: each of the six settings applies from the next turn. A turn that is listening during a reload keeps all its old values until its end, the confidence included.
- [x] Automated: two devices, one in a turn during the reload, use their own snapshot each. No connection, conversation or running request is affected.
- [x] Automated: a changed file is shown and **not** activated until *Reload*.
- [x] Automated: an invalid value, invalid TOML, a missing file and a detector that cannot be created leave the active configuration and revision as they are.
- [x] Automated: while `voice.enabled` is false in the file and voice still runs, the page says that voice is active.
- [x] Automated: a file with changes of both kinds activates the six and lists the others.
- [x] Automated: values from the file, a variable, `.env` and an option have the right source, and an override never demands a reload.
- [x] Automated: every setting belongs to exactly one group and one boundary.
- [x] Automated: keys in the environment, `.env`, the file and `api_key_env`, and the words and paths of the voice, appear in no answer, page or log.
- [x] Automated: other computers, foreign origins and other content types are refused.
- [ ] On the Donkey: Kenneth changes the end silence in an editor, presses *Reload*, and the next `listening` experiment and voice turn use it and name the new revision.

**S2:**

- [x] Automated: a saved change keeps every comment and every other line of the example configuration.
- [x] Automated: an old hash, an invalid value, a broken rule between two settings, a missing voice file and a setting that is not editable change nothing in the file.
- [x] Automated: an error at each step of saving leaves the old or the new file, and never a part of one.
- [x] Automated: *Save* activates nothing. *Save and Reload* with a failing activation reports saved and not activated.
- [x] Automated: a draft survives a change of the file by an editor, and *Discard* shows the saved values.
- [x] Automated: a draft that is based on an older file replaces nothing unnoticed: the first save is refused, also after a *Reload*. Found by the review of `dc97f8f`.
- [ ] On the Donkey: Kenneth does the same with *Save and Reload* only, and changes the voice with a restart. **Partly shown on 2026-12-30:** Kenneth confirmed *Save and Reload* for voices and volumes, which need no restart any more. The trial with the end silence is not recorded; see [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation).

ADR 0003 has an addition for the snapshot.

**In the code:** `voice/tuning.py` has the snapshot, `core/administration.py` the comparison, saving and reloading, `backend/routes/administration.py` the API, and `frontend/js/settings/` the page.

**What this teaches:** authority and precedence (sections 1 and 2), snapshot isolation and consistency of concurrent executions (5), ownership of resources during a change (4), atomic persistence (6), and failure and traceability (6 and 9). A Teachable Moment follows once S1 is measured on the Donkey, and not before.

## 12. Decisions

Made by Kenneth on 2026-12-28:

| # | Decision |
|---|---|
| 1 | **Access from this computer only, without a login, is accepted during initial development.** It is an explicit, limited exception to the requirement of authentication, for the editable settings of section 7. It reuses the protections of the Lab. Remote administration stays unauthorized |
| 2 | Voice and Speech Services are editable first. The other groups may start read-only |
| 3 | S1, the minimal page with an explicit *Reload*, comes before the remaining tuning and diagnostics of voice. It does not delay the three languages, which are implemented |
| 4 | `tomlkit` is accepted, for S2 |
| 5 | Results of the Lab and the records of voice turns name the active revision, so that an experiment can be repeated with known settings |
| 6 | Reload begins with the six settings of section 4, without a general framework |
| 7 | S1 and S2 are implemented one after the other. The feature is complete only when values can be edited and saved on the page |
| 8 | **Added on 2026-12-31:** MCP servers may be managed on the page, also with remote addresses, as a second limited exception with [rules of its own](../adr/0015-mcp-server-configuration-and-credential-boundaries.md) |

## 13. MCP servers

**Approved as boundaries by Kenneth on 2026-12-31. The management of servers is implemented with checkpoint 08.3, accepted on the same day. Contact with servers and the permissions of tools are implemented with 08.4, accepted on the same day.** The reasons are in [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md), and the investigation in [Milestone 08](milestone-08-agentic-execution.md#c3-the-mcp-section-in-settings). **Only *Test and discover* contacts a server.**

**A section of the same page with rules of its own.** It writes `mcp.toml`, beside the `nexus.toml` in use, and has no drafts in common with the other groups. *Save*, *Reload* and *Discard* above do not touch it, and it causes no conflict for them.

### Actions

| Action | Effect | Contacts the server |
|---|---|---|
| **Add** | Name, address, kind of access, name of the variable, time limits. **The server is saved disabled,** and without permitted tools | No |
| **Edit** | Time limits change in place. **A changed address, kind of access or variable disables the server and withdraws all permissions of its tools.** The page says so before saving | No |
| **Delete** | Asks first. Removes the entry and its permissions, and cancels running calls. **The key stays in `.env`,** and the page says so | No |
| **Enable** | With a key, asks first: *`TAVILY_API_KEY` will be sent to `https://mcp.tavily.com`*. The request repeats both, and is refused if the entry differs | No |
| **Disable** | At once, **also while a change by an editor waits for *Activate***. Cancels running calls. Permissions stay | No |
| **Activate** | After a change by an editor: checks the file, and uses it as a whole or not at all. **Shows each new or changed association of a server with address, kind of access and variable, and asks.** Confirming withdraws the permissions of its tools | No |
| **Permit for agents** | For one tool, beside its description and schema. Holds for exactly this definition. **The chat may then use it without asking.** *Until 2026-12-31 it had no effect, and such permissions have to be given again* | No |
| **Also for the voice** | Only for a permitted tool that searches the web. Off at first, and ends with the permission: see [Milestone 08](milestone-08-agentic-execution.md#an-approval-of-its-own-for-the-voice) | No |
| **Test and discover** | Only for an enabled server, whose file is active. *Disable* works meanwhile, and ends it | **Yes, only when pressed** |

- **Each change is saved and active in one step, or neither.** There is no *saved but not active* here, except after a change by an editor.
- **The name cannot be changed,** because it becomes a part of the names of its tools. Another name means deleting and adding.
- **There is no field for a key, for headers or for a command.** Beside the name of the variable stands that the key belongs into `.env`.

### What the page says

| Subject | Words | Never |
|---|---|---|
| **Server** | *Disabled*, *Enabled*. After a restart, a server without a confirmed association: *Needs confirmation*. After each start: *Not checked since Nexus started* | *Connected* |
| **Last contact** | *Answered at 14:32*, or the step that failed, with the time | A result without a time |
| **Key** | *No key needed*, *`TAVILY_API_KEY` is available in `.env`*, *`TAVILY_API_KEY` is missing in `.env`* | *Configured*, *Valid*, *Signed in* |
| **Sign-in** | *Not tried*, *Refused at 14:32*, *Not refused at 14:32*. **Only a successful call of a tool shows that a key works** | A conclusion from an available key or a list of tools |
| **Redirect elsewhere** | *The server sends requests to another address. Nothing was sent there.* The foreign origin is shown as text, without a link or a button to adopt it | |
| **File** | *Changed by an editor. Activate it first*, or *Invalid*, with the position. Until then, nobody is contacted | The content |

### API

**As implemented with 08.3 and 08.4:**

| Route | |
|---|---|
| `GET /api/mcp` | Hash and condition of the file (`current`, `changed`, `unconfirmed`, `invalid`), the associations to confirm with their old values, and each active server: entry, enabled, confirmed, state of the key, permissions, last contact, and how many tools were found |
| `POST /api/mcp/servers` | Add. Always disabled, whatever is sent |
| `PATCH /api/mcp/servers/{name}` | Edit |
| `DELETE /api/mcp/servers/{name}` | Delete |
| `POST /api/mcp/servers/{name}/enable`, `/disable` | *Enable* with variable and origin, as confirmed |
| `POST /api/mcp/servers/{name}/discover` | **Contacts the server.** Answers with the state also if the contact fails: `contact` has the code, the step and the time. 409 if nothing may be sent, such as `disabled`, `not_activated`, `key_missing` or `busy` |
| `GET /api/mcp/servers/{name}/tools` | The tools of the last discovery with description, schema, fingerprint and claims, and those that are not offered, with the reason |
| `POST /api/mcp/servers/{name}/permissions` | Permit one tool by the fingerprint that was shown, or withdraw it with `null` |
| `POST /api/mcp/activate` | Use the file as it is, with the associations that were confirmed |

- Each change sends the hash of `mcp.toml` that the page showed, or `null` without a file. 422 and 403 mean the same as in [section 8](#8-api). 409 has a code: `file_changed`, `not_activated` (the file has something that has to be activated first), `not_confirmed` (another address, access or variable than confirmed) or `no_file`. 404 means an unknown server.
- **While the file waits for *Activate*, all other actions are refused, except *Disable*.** Otherwise they would write on top of something that nobody has checked.
- ***Disable* works in every state of the file,** so it sends no hash. It stops the use at once, and writes only `enabled = false` into the file, which goes on waiting. If that is impossible, for example because the file is broken, the page says so. The server is off, but a restart with a repaired file may enable it again.
- **If *Activate* would turn on a server that is off now, the page names it, its origin and its variable, and asks.**
- **The name of the variable is shown,** unlike `api_key_env` in section 9, because the page sets it. A value that has not the form of a name is refused and not repeated.

### Protection and records

| Risk | Rule |
|---|---|
| Other computers and websites | The rules of [section 9](#9-protection-and-records), for reading too, also with `--lan` |
| **A key of another program** | **Only variables in `.env` count. The environment of the process is not asked** |
| **A key of Nexus itself** | Names that begin with `NEXUS_`, or that `nexus.toml` uses for a model or LangSmith, are refused |
| **One key for two servers** | Refused |
| **A key at another origin** | [Decision 4](../adr/0015-mcp-server-configuration-and-credential-boundaries.md#decision-4-a-key-never-leaves-for-another-origin): nothing is sent there, also after a redirect |
| Log | Action, name of the server, result, short hash. **No address, variable, key or text of a server** |

### Acceptance

**For 08.3, without any contact:**

- [x] A server can be added, edited, enabled, disabled and deleted on the page. A server that counts its requests sees none, also at the start and with *Activate*.
- [x] A new server is disabled, also if the request asks for something else.
- [x] Each change of address, kind of access and variable disables the server and withdraws its permissions, in the same file that is written.
- [x] Enabling without the confirmation, or with another variable or origin, changes nothing.
- [x] A variable that is only in the environment is missing. If it is in both, the value in `.env` counts. A change of `.env` is noticed without a restart.
- [x] `NEXUS_*`, a name used by `nexus.toml`, also by an inactive profile, and a name of another server are refused: on the page and with *Activate*.
- [x] Neither page, answer, log, error nor diagnostics contain a key, also after `.env` was changed.
- [x] Missing, invalid, foreign and simultaneously changed files, the first save, and an error at each step of writing leave a complete file or none.
- [x] Drafts of the other groups survive every action, and cause no conflict. *Save* and *Reload* there change nothing here.
- [x] **A changed address, kind of access or variable, written by hand, is shown and has to be confirmed.** Without it, or with other values, nothing changes. Permissions are withdrawn. **The same after a restart in between,** and for a server that was renamed.
- [x] A script and an evaluation that create a runtime have no servers.
- [x] Git ignores `mcp.toml`, its backup and copies, and the tests cannot open them.

**For 08.4, against servers of our own:**

- [x] A redirect to another host, port or subdomain, and from HTTPS to HTTP: **the second server receives no request at all.** The page says why.
- [x] A redirect within the origin works, and an endless one ends.
- [x] The key is not handed to the library. A test makes the library ask for another origin, and nothing leaves.
- [x] Disabling, deleting and a change of the address during a contact end it.
- [x] 401 and 403 are *refused*. A list of tools without a refusal is *not refused*, and nothing more.

**The [mockups](milestone-08-agentic-execution.md#design-reference) are a reference for the design, and bind nobody.**
