# ADR 0015: MCP servers: configuration, access and credentials

Status: the decisions were approved by Kenneth Pouncey on 2026-12-31, as A1 to A6 of [Milestone 08](../specifications/milestone-08-agentic-execution.md#before-the-first-implementation), A3 with a change. This record belongs to checkpoint 08.2, accepted on the same day with a clarification about [associations](#an-association-is-confirmed-also-after-a-change-by-hand). **Checkpoint 08.3 implements the file, the associations and the management, and 08.4 decision 4 and the contact with servers.**

## Context

Nexus will use tools of external MCP servers. The first one is Tavily, with a key of Kenneth. Servers are managed in the frontend, before any model may call a tool. That touches rules that exist:

- **The API has no login.** The Settings page is [a limited exception](../specifications/settings-page.md#12-decisions) for this computer, and may save no address outside it.
- **[ADR 0003](0003-inference-configuration-and-secret-management.md#reconsider-when) asks for rules** about who may change where a key is sent, as soon as a browser can do so.
- **Settings are one form with drafts, tied to the hash of `nexus.toml`.** A second writer of that file would cause conflicts, and *Reload* activates everything that is saved.
- **Two runtimes in one folder share its files:** [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14).

This record says where the boundaries are. The page is described in the [Settings specification](../specifications/settings-page.md#13-mcp-servers).

## Decision 1: this computer may manage remote servers, without a login

The page may add, edit, delete, enable and disable MCP servers, also with addresses outside this computer. **Only from this computer, and only from Nexus's own page,** with the checks that Settings and Lab have. They also refuse a website that points its own name at Nexus.

- The exception is for MCP servers only. **No address outside loopback can be saved in `nexus.toml` by the page,** as before.
- With `--lan`, MCP stays closed for other computers.
- Only remote servers over Streamable HTTP. An entry with a command is invalid.

| Alternative | Why not |
|---|---|
| A login first | Right before any access from the network, and a project of its own |
| Changes only in an editor | Safer, but misses the objective of managing servers in the frontend |

## Decision 2: a file of its own, `mcp.toml`

It lies beside the `nexus.toml` that is used, and holds servers, references to keys, time limits and permissions for tools.

| Subject | Rule |
|---|---|
| **Missing** | No servers. This is normal. The page creates the file, readable and writable only by its owner |
| **Invalid** | Nexus starts without MCP. The page and the log say so, with the position and without content |
| **Precedence** | The file, then defaults. **No `NEXUS_*` variable and no option changes it,** and `nexus.toml` has no section for MCP |
| **Conflicts and backup** | An own hash, checked before each change, and an own `mcp.toml.bak`, which is never read by Nexus. Both work as for `nexus.toml` |
| **Template** | `mcp.example.toml` is in Git. `mcp.toml`, its backup and temporary copies are not |
| **Who gets it** | Only `nexus serve` hands it to the runtime. **A script or evaluation that creates a runtime has no MCP servers** |

The code that writes a file safely is shared with the settings. **There is no general framework for configuration.**

| Alternative | Why not |
|---|---|
| A section in `nexus.toml` | Collides with drafts and *Reload*, and needs rules to hide that |
| A database | No other use yet, and cannot be read or corrected by hand |

## Decision 3: keys come from `.env` only, and belong to one server and one address

**`api_key_env` names a variable in the `.env` file that Nexus was started with. The environment of the process is not asked,** neither first nor as a replacement. This differs from [ADR 0003](0003-inference-configuration-and-secret-management.md#3-one-source-order) on purpose: there, somebody with access to the file names the variable. Here, a page does, and the environment holds keys of other programs.

The page can set and change the name. **It never shows, accepts or changes a key.**

| Rule | Checked |
|---|---|
| 1. The name has the form of a variable, and does not begin with `NEXUS_` | When saving and activating |
| 2. **It is not a name that `nexus.toml` uses** for a model or for LangSmith, active or saved, used or not | When saving and activating, and again before each use |
| 3. One variable belongs to one server, also if that is disabled | When saving and activating |
| 4. **A changed address, kind of access or variable disables the server and withdraws all permissions of its tools,** in the same save | When saving |
| 5. **Enabling needs a confirmation that names the variable and the origin.** The backend compares both with the entry, and refuses if they differ | Each time it is enabled on the page |

- The key is read from `.env` for each contact, so a new one works without a restart. Missing or empty means that nothing is sent.
- As in ADR 0003, a key has to be printable ASCII without spaces, and stays out of answers, logs and errors. **The filter of the diagnostics learns a key before its first use.**

### An association is confirmed, also after a change by hand

**The association of a server is its name, address, kind of access and variable.** It decides who gets which key.

- **The file holds a fingerprint of the association that a person has confirmed,** as `association = "sha256:..."`. Nexus writes it when a server is added, edited or activated. **It covers the name, the address, the kind of access and the name of the variable, and never the value of the key.** Another key in the same variable therefore changes nothing.
- **A missing or different fingerprint prevents the activation until a person has confirmed the association again.** Its server cannot be contacted, and its permissions do not count. This is also so after a restart, when Nexus no longer knows what was active before. Therefore the fingerprint is in the file.
- ***Activate* shows each such association, and asks.** The request repeats them, and the backend refuses if one is missing or differs. Known ones are shown with the old values, if this Nexus still has them.
- **Confirming one withdraws all permissions of its tools,** in the same write. They were given to somebody else. The server stays enabled or disabled as the file says, because the question names what will be sent where.
- **The fingerprint protects against accidental changes of the configuration. It is no security signature:** whoever changes the file on purpose can calculate it, and can read `.env` too.
- An older file whose fingerprint fits is accepted at a start, because a person has confirmed it once. While Nexus runs, it is compared with the active association and shown as well.

**Kenneth accepted the fingerprint on 2026-12-31 under three conditions:** what it covers, that it blocks the activation, and that it is not described as a signature. All three are above.

*Alternative:* compare with the active state only. A restart between the change and the activation would lose the difference, and a permission would survive.

| Alternative | Why not |
|---|---|
| Process and `.env`, as for models | The page could send any key of the shell that started Nexus |
| Any name | It could send the keys of the models or of LangSmith |
| A name derived from the server | Not the convention of Nexus, and `TAVILY_API_KEY` would be impossible |

## Decision 4: a key never leaves for another origin

**An origin is scheme, host and port.** A request with a key goes to the origin of the configured address, and nowhere else.

- **The rule is enforced at the last point before the network, in our own code.** There, the origin of each request is compared with the configured one, and only then is the key added. A request to another origin is not sent at all, with or without a key.
- **The MCP library does not get the key.** So neither a redirect nor a mistake of the library can carry it elsewhere.
- **A redirect to another origin ends the contact** as an error of its own. The page says that nothing was sent there. The new address is never adopted: somebody has to edit the entry, and decision 3 then applies.
- **A redirect within the origin may be followed,** as for a missing `/` at the end, if the method stays the same, and only a few times.
- From HTTPS to HTTP is another origin. So is another port or a subdomain.
- With a key, the address needs HTTPS, except on loopback. Certificates are always checked. Proxies from the environment are ignored, and no cookies are kept.

The SDK for Python, read at `v2.4.1`, follows redirects only within the origin too. **That is a second layer, and not the reason to feel safe:** it may change with a version, and so our own check stays.

*Alternative:* follow no redirect at all. Simpler, but a missing `/` would then look like a broken server, and the check of the origin is needed anyway.

## Decision 5: the page says only what is known

- **Five states are separate:** configured, enabled, reachable, discovered, authorized. An observation has a time, and is forgotten when Nexus ends.
- **A key is available or missing. Whether it works is another question.** The page may add *refused at* or *not refused at*. It never says *Connected*, *Signed in* or *Key valid*.
- **An answer or a list of tools is no proof of a sign-in.** A server may check the key only when a tool is called. The published server of Tavily names its tools without a key.

| Alternative | Why not |
|---|---|
| One light for each server | Wrong as soon as two states differ |
| Checks in the background | Contacts without a person, and still old after a second |

## Decision 6: changes apply at once, and nobody is contacted silently

- **A change on the page is saved and active in one step, or neither.** Disabling, deleting, and a change by rule 4 also cancel calls of that server that are running. A cancelled call may already have had its effect, and then ends with `outcome_unknown`. Once the change was answered, nothing more is sent to that server, not even the end of a session.
- **A change in an editor needs *Activate*.**
- **Disabling never waits for that.** It stops the use at once in every state of the file, and changes only `enabled` in it. If the file cannot be changed, the page says that a restart may enable the server again.
- **If *Activate* would turn on a server that is off, it shows origin and variable, and asks.**
- **Before each contact, the file is compared with the active state.** If they differ, nobody is contacted until somebody activates it. So a withdrawal in one Nexus also stops a second one before its next contact.
- **Starting, saving, enabling and activating contact no server.** Only a person who asks for a test, a list of tools or a call does.
- *Save* and *Reload* of the Settings page do not touch MCP, and the other way round.

| Alternative | Why not |
|---|---|
| Save and activate as two steps | A disabled server would not be disabled yet |
| Restart | Useless for experiments |
| Watch the file | Activates half-finished work |

## Decision 7: issue #14 does not have to be solved first

Before a server can be registered: no contact at the start, no MCP in scripts, and the filter for keys. Before the first connection: silent loggers of the library. **The ownership of `data/` follows as its own checkpoint, and in any case before a model may call a tool.** Until then, MCP stores nothing in `data/`.

*Alternative:* solve it first. Cleaner, but it delays the first objective for a defect that MCP does not touch.

## Consequences and limitations

- **Another program or user of this computer can add a server, enable it and call its tools.** Words can leave the house, and credits can be spent. The confirmation protects a person from a mistake, and not from such a program.
- **A key in `.env` that Nexus does not use itself is not recognized as foreign.** The page can name it for a server. So `.env` should hold only keys that are meant for Nexus.
- **The same variable can have two values for two purposes.** A key that is set only in the environment is reported as missing for MCP, and the page has to say *missing in `.env`*.
- The check of the origin does not stop a server from passing on what it receives, and says nothing about who runs a host.
- There are two files to copy or to back up, and no save over both at once.
- While an edited file is invalid or not activated, MCP does nothing. This is on purpose.
- Two running Nexus share servers, key and credits. A call that runs in one is not cancelled by a withdrawal in the other.

## Not decided here

A7 to A17 of the [register](../specifications/milestone-08-agentic-execution.md#before-the-first-contact-with-a-server) stay open, except that Tavily is used with a key. Among them are the library, the shared contract of a tool, one connection for each action, how a permission is tied to the definition of a tool, and whether the Lab needs a permission of its own.

## Reconsider when

- Nexus is to be managed from another computer, or has several users: a login first.
- A server needs OAuth, a key that expires, or own headers.
- A server has to be reached that starts as a local program. That also needs the [isolation](../specifications/milestone-08-agentic-execution.md#security-sandboxing) that does not exist.
- One key is really needed for two servers.
- A model may call tools: permissions, limits and costs then need their own decision.

## Related documents

- [Settings specification, MCP servers](../specifications/settings-page.md#13-mcp-servers): states, actions and acceptance.
- [Milestone 08](../specifications/milestone-08-agentic-execution.md): investigation, open decisions and checkpoints.
- [ADR 0003](0003-inference-configuration-and-secret-management.md): keys of the models.
