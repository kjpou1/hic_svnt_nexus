# Configuration

Where Nexus gets its settings, and what to know before you turn something on. To install it, see [Installation](installation.md). **[`config/nexus.example.toml`](../config/nexus.example.toml) has all settings,** with their defaults, limits and permitted values. A test compares it with the schema in [`core/config.py`](../src/hic_svnt_nexus/core/config.py). Nexus refuses a name that it does not know, so an obsolete entry is noticed at the start. An entry that is missing in your file means its default.

| Private file, ignored by Git | Content |
|---|---|
| `config/nexus.toml` | All settings but those of MCP servers |
| `config/mcp.toml` | MCP servers and the permissions of their tools |
| `.env` | Keys. Not encrypted, so run `chmod 600 .env` |
| `data/` | Request records and diagnostics from before there were [workspaces](#workspaces), until they are migrated. Also captures of experiments |
| `.nexus-workspace.json` | Names the [workspace](#workspaces) of this checkout. **Do not copy it to another one** |
| `assets/` | Voices of your own |

## Sources and their priority

Nexus combines these sources; the first one that sets a value wins, field by field:

| Priority | Source | Settings | Provider keys |
| --- | --- | --- | --- |
| 1 | Explicit arguments, such as `--port` | Yes | No |
| 2 | Process environment | `NEXUS_*` | Variable named by `api_key_env` |
| 3 | `.env` in the working directory (optional) | `NEXUS_*` | Variable named by `api_key_env` |
| 4 | `config/nexus.toml` | Yes | Never |
| 5 | Defaults | Yes | No |

Nested settings use `__`, as in `NEXUS_BACKEND__PORT=9000`. Values in `.env` are literal: `${NAME}` is not expanded, and nothing is copied into the process environment. A key that is set but empty in the process environment counts as missing, even if `.env` has one.

## Paths

| Setting | Relative to | |
|---|---|---|
| `[workspace] root` | Never relative | Absolute, or beginning with `~/` |
| `[observability.jsonl] path` | **The workspace** | Only `data/NAME.jsonl`. Anything else is refused |
| Diagnostics, kept calls | **The workspace** | `data/voice-diagnostics/` and `data/mcp-fixtures/`. No setting changes them |
| `[backend] frontend_dir`, `reference_audio`, `reference_text` | The folder in which Nexus is started | An absolute path is accepted too |

**While older data has not been migrated,** "the workspace" still means the checkout for these files. `nexus workspace` shows the folder that counts, as *Data*.

## Workspaces

The first `nexus serve` in a checkout creates its workspace, `~/.nexus/workspaces/<checkout>-<id>/`, with an identity that stays. **Only one Nexus at a time can use it,** and a second one in the same checkout is refused. Each worktree gets its own.

    uv run nexus workspace                # which one, and whether it is in use. Changes nothing
    uv run nexus workspace --attach ID    # use an existing one here, such as after moving the folder

- **Request records, diagnostics and calls kept in the Lab are in `data/` of the workspace.** `[observability.jsonl] path` chooses only the name there. A path to another folder is refused, because two Nexus could write to it.
- **Data from before 2027 stays in use in `data/` of the checkout until you [migrate it](#migrate-older-data).** Nexus says so at each start.
- `AGENTS.md` in the workspace is a place for instructions to Nexus itself. **It is not read yet.**
- `[workspace] root` in `nexus.toml` sets another folder. It must be on a local disk. **A change moves nothing:** move the workspace there yourself while Nexus is stopped, or the next start is refused, because it does not find it. Then [check the exclusion from backups](#exclude-the-folder-from-backups-first).
- Nexus never deletes a workspace, also not if its checkout is gone.

What happens to copied and moved checkouts is in [ADR 0017](adr/0017-workspaces-and-ownership-of-stored-data.md).

### Migrate older data

**This copies, and never moves.** Until the last step has succeeded, Nexus goes on with the originals. After an interruption, repeat it. In the folder of the checkout:

1. **Stop every Nexus of this checkout.** One from before 2027 knows no lock. The command looks at the configured port, and notices files that change while it copies, but not a Nexus on another port that is just idle.
2. **Start the new Nexus once, and stop it.** This creates the workspace. It still uses the old data, with the usual limits.
3. [Exclude the new folder from backups](#exclude-the-folder-from-backups-first). The exclusion of the old one does not count for it.
4. Copy and compare: `uv run nexus workspace --migrate`. **Before the next start,** you can compare by yourself: `diff -r data "${WORKSPACE:?}/data"`, with the variable from step 3, names only `storage.json`, `.gitignore` and files that are no stored data.
5. Start Nexus, and look at the Activity page.
6. **Delete the originals:** `uv run nexus workspace --delete-originals`. **Nothing else deletes them, and they may contain what was said.** Files that were changed since the copy are kept and counted. Other files, such as `data/captures/`, are not touched.

To go back **before step 6**, stop Nexus, rename `data/` of the workspace, and create an empty `data/` there. The originals count again, without what was stored since.

## MCP servers

**MCP servers** have a file of their own, `config/mcp.toml`, beside `nexus.toml`. Manage them on the Settings page, under *MCP Servers*: it creates the file and saves each change at once. ***Test and discover* asks an enabled server for its tools.** The Experiment Lab calls one of them by hand, with a form made from its schema, and without a model.

**The browser chat can use these tools by itself,** such as a web search. To allow it, enable the server and tick *Permit for agents* at the tool. **From then on, the model decides when to call it, without asking you, and each call may cost money at the service.** To stop that, withdraw the permission or disable the server; both apply at once.

- The chat shows which tool is called and with which arguments. The search text leaves your computer.
- `inference.system_prompt` replaces the text of the chat. In a run with tools, what they can do is still added to it.
- One message leads to at most three calls. After the first result, the model has to answer.
- Skills such as date, time and translation come first, and need no tool. A voice device can use only web search, and only if *Also for the voice* is ticked at the tool.
- **Nothing limits the searches of a day, or their cost.**

**Keys and changes:**

- Put the key into `.env`, and only the name of its variable into the page. The page never asks for a key or shows it. Only `.env` counts here, and not the process environment.
- `available in .env` means that there is a value, and not that the server accepts it.
- After you change the file in an editor, press *Activate* there. If an address, the access or a variable is new or different, the page shows it and asks, and the permissions of the server's tools are withdrawn.

**Credits for each call** of a tool are optional: beside the tool on the Settings page, or in `[servers.NAME.tools.credits_per_call]`, as `tavily_search = 1`. A change on the page needs no restart. They are recorded with each call from then on and shown in Activity, and permit or limit nothing. They are what you have configured, and not what the service reports. Without an entry, a tool is *not configured*, which is not 0. Another address, access or variable of the server removes them, like the permissions. **An older Nexus refuses a file with this section.**

[`config/mcp.example.toml`](../config/mcp.example.toml) shows all settings; no `NEXUS_*` variable changes them. The rules are in [ADR 0015](adr/0015-mcp-server-configuration-and-credential-boundaries.md).

## Diagnostics

**They can contain private conversations of everybody in the room. All of them are off by default.**

**The Live Voice Trace** on the Activity page shows each voice turn while you test: what was heard, understood and answered, how long each stage took, and why a request got no answer. It is off until you start it, stays in memory, and is deleted when you stop it, after 30 minutes at the latest. If you spoke but get no answer, the device plays two falling notes.

**Persistent Voice Diagnostics** explain a failure hours later, without an open page. They are an engineering tool and off by default. When on, they store each voice turn **with what was said and answered, by everybody in the room**, as readable text in `data/voice-diagnostics` of the [workspace](#workspaces): for 24 hours (up to about an hour longer, because files are deleted by the hour) and at most 10 MiB. They never store audio, and never reach the log, the request records or LangSmith. Settings turns them on and off and has *Clear history*; Settings and Activity show while they are on. *Voice turns* on the Activity page finds stored turns by time, device, outcome, reason and configuration, shows each one stage by stage, compares configurations, and copies turns to the clipboard as text, JSON, JSONL or CSV; each button says whether that includes what was said.

**Inference diagnostics** store what a model was really sent and what it answered, before Nexus read it. They have their own switch, *Store model calls*, off by default. **The content of some model calls is never stored:**

| Model call | Metadata, in the request records | Content, in the inference diagnostics |
|---|---|---|
| Choosing a skill, or made by a skill such as translation | Yes | Yes |
| A conversation, first call | Yes | Yes. If the model asks for a tool, only the visible text of its answer, and not the arguments |
| **A conversation, each later call, after a tool was asked for** | Yes | **No,** because it contains arguments and results of tools. So the final answer of such a run is missing here too |

*Metadata* are times, sizes, token counts, outcomes and fingerprints of prompts, without text. They are a store of their own, `[observability.jsonl]`, and also off by default. They name each tool call, also those of the Lab, without its arguments and results. The Activity page does not show all model calls of a run with tools yet, which is a subject of [Milestone 09](roadmap.md#milestone-09).

**Inference diagnostics are private: they include chats in the browser with their earlier messages, and what is said to a device even if voice turns are not stored.** They use the same folder, time and size limit as voice diagnostics, and *Clear history* deletes both. Known keys are removed from what is stored, also from voice turns, but this is no guarantee: Nexus cannot recognize a password that somebody types. They never reach the log, the request records or LangSmith. *Inspect* in the Request details on the Activity page shows them for a call whose content is stored, and copies them as JSON. The buttons at the top of these details copy the whole request: as JSON with all its stored model calls, or as CSV without what was said. The buttons above the list of requests copy all that match the filters, at most the newest 200, as JSONL or CSV: without what was said, or with the stored model calls. Each button says which. A copy does not expire. `GET /api/inference/runs/<run_id>` returns the same, only on this computer.

### Exclude the folder from backups first

**Do this before you turn on voice diagnostics or inference diagnostics,** because Nexus can't delete what a backup has copied. Start Nexus once before, which creates the workspace. For Time Machine on a Mac:

```bash
WORKSPACE="$(uv run nexus workspace | sed -n 's/^Workspace: *//p')"
: "${WORKSPACE:?start Nexus once before}"      # never go on with an empty path
mkdir -p -m 700 "${WORKSPACE:?}/data/voice-diagnostics"
tmutil addexclusion "${WORKSPACE:?}/data/voice-diagnostics"
tmutil isexcluded "${WORKSPACE:?}/data/voice-diagnostics"      # must say [Excluded]
```

**Exclude only `voice-diagnostics/`,** and neither the workspace nor the folder of all workspaces. The rest is worth a backup: `workspace.json`, without which Nexus refuses to start, the request records, and your `AGENTS.md`.

**This exclusion is *sticky*:** macOS marks the folder itself, and not its path. Nexus never sets or repairs it. Tested on macOS on 2027-01-02:

| What happens to the folder | Still excluded? |
|---|---|
| It is moved or renamed, also with its workspace | Yes |
| It is copied with `cp -R`, `ditto` or `tar` | Yes, the copy too |
| **It is copied with `rsync -a`** | **No,** the copy is not |
| **It is deleted and created again** | **No.** *Clear history* keeps the folder |
| **Another workspace is created,** such as for a new worktree | **No.** Each one has a folder of its own |
| **`nexus workspace --migrate`** | It copies files, and not the folder. Exclude the new one before |

- **When Nexus creates a workspace, it names the folder once in the log,** on every system, and asks you to exclude it from your backups. It does not know whether you have any. Restarting, moving or attaching a workspace does not repeat this, and temporary workspaces of tests and evaluations do not have it.
- **`nexus serve` also looks at each start,** on macOS only, at the folder that is really used: in the workspace, also below a root of your own, or in the checkout while older data has not been migrated. It only asks, in the background, and never keeps Nexus from starting.

  | In the log | Meaning |
  |---|---|
  | Warning: *Time Machine copies …* | The folder is included, or will be as soon as Nexus creates it. Exclude it |
  | Info: *It is not known whether …* | The folder does not exist yet and nothing is stored, or macOS gave no answer. Check it yourself |
  | Nothing | It is excluded |

  It does not look again while Nexus runs, such as when you turn diagnostics on in Settings. It knows no other backup programs, no synchronized folders, and no older backups.
- **Check it with `tmutil isexcluded`** after you create a workspace, and after you move one, change `[workspace] root` or restore a backup. If it says `[Included]`, run the commands above again, before Nexus stores anything there.
- **Do not use `tmutil addexclusion -p`.** It excludes a path, and does not follow a folder that is moved.
- It concerns future backups only. What an earlier one has copied stays there.

**On other systems, and for other backup programs,** exclude the same folder there. Nexus cannot check it. **Without that, the configured time and size hold only for the original:** a backup keeps what was said for as long as it exists. See the [specification](specifications/voice-diagnostics.md).

## The Settings page

**The Settings page** shows all settings, and edits those of voice and the speech services. *Save* writes them to `config/nexus.toml` and keeps its comments; the previous version stays beside it as `nexus.toml.bak`. *Reload* activates changed settings of voice and its diagnostics without a restart, also if you edited the file yourself. The page says which other changes need a restart. It works only on the computer that runs Nexus. See the [specification](specifications/settings-page.md).

## Inference profiles, keys and addresses

Inference profiles are described under `[inference]`. Only the `ollama_native` adapter is implemented; other profiles are checked and otherwise unused. `config/nexus.example.toml` and `.env.example` show the format.

- **Keys** belong in the environment or in `.env`, which Git ignores but which is not encrypted. The configuration holds only the variable's name. Nexus parses the whole `.env` file, but resolves only the key of the profile being activated.
- **Costs** are optional, in `[inference.profiles.NAME.cost]`: `basis = "zero_metered"` if nobody counts the tokens, or `"estimated"` with `currency`, `input_per_million`, `output_per_million`, `prices_of` and, if it differs, `cached_input_per_million`. They are recorded with each call and shown in Activity, and limit nothing. Without them, the cost is *not known*. A change needs a restart and changes no earlier request. See [ADR 0018](adr/0018-cost-of-model-calls.md).
- **Names** starting with `NEXUS_` are reserved for settings, so `api_key_env` can't refer to one.
- **HTTPS** is required for any host that does not look local, whatever the profile's `provider` is called. Plain HTTP is accepted for loopback, private addresses, single-label names, `.local` and `.home.arpa`. That check reads the URL only and doesn't make the network trustworthy: with HTTP, anyone on the path can read conversations, so using it is your decision. A profile with a key may use HTTP only on loopback.
- **Configuration errors** give the location and the kind of error, but not the rejected value, and show names that Nexus doesn't define as `<name>`. This can't protect a secret put in a field meant to be displayed, such as a device name. Nexus refuses to load its configuration while `PYDANTIC_SETTINGS_DEBUG` has any value, because Pydantic would log raw settings.

## LangSmith

The same request records can be sent to LangSmith, a cloud service, without text of conversations. It is off by default, and needs `uv sync --extra langsmith` and a key that can only write traces. See `[observability.langsmith]` in the example configuration, and [ADR 0006](adr/0006-optional-export-to-langsmith.md).

## Access from the network

Nexus listens on this computer only. `uv run nexus serve --lan` accepts connections from the network. **It has no authentication and no encryption,** so use it only in a network that you trust, and never forward its port to the internet.

| With `--lan`, another computer | |
|---|---|
| **Can use** | The chat, the list of devices with their addresses, the health check, and the description of the API at `/docs` |
| **Is refused** | Settings, Activity, Lab, MCP servers, diagnostics, and the events of a device |

**Nexus refuses to start with `--lan` if inference or a speech service is configured.** See [Security](../SECURITY.md).
