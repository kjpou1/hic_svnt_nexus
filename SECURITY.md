# Security

Nexus is under active development and has no stable release. Only the newest state of `main` gets corrections.

## Report a vulnerability

**Please do not open a public issue.** Use *Security*, then *Report a vulnerability* in [this repository](https://github.com/kjpou1/hic_svnt_nexus/security/advisories/new). Only the maintainer sees it. This is a personal project, so there is no guaranteed time for an answer.

Please leave out real keys and conversations.

## What Nexus is made for

**One household, on one computer that its owner trusts.** It is not made for the internet, for several users that do not trust each other, or for untrusted people in the local network.

| Area | What to know |
|---|---|
| **Access** | **There is no authentication.** Nexus listens on this computer only. Every program and every user on it can use Nexus |
| **`--lan`** | Opens the chat, the list of devices with their addresses, the health check and the description of the API to the whole network, **without authentication or encryption.** Settings, Activity, Lab, MCP servers and diagnostics stay on this computer. Nexus refuses `--lan` if inference or a speech service is configured |
| **Voice terminal** | Audio crosses the local network unencrypted. Nexus cannot recognize who speaks, so everybody in the room can use what the voice may do |
| **Speech services and Ollama** | They are separate programs. Nexus checks that their *address* is on this computer, and **not who else can reach them.** Start them so that they listen on `127.0.0.1` |
| **External tools (MCP)** | Off until a person enables the server and permits each tool. After that, **the model decides when to call it, without asking.** It writes the search text, which leaves the computer and can contain private words. Nothing limits the number of calls in a day, or their cost |
| **Answers of tools** | A web page can try to influence the model. After the first result, no more tools are offered in that run. The answer itself can still be wrong or manipulated |
| **Diagnostics** | Off by default. They store **what was said and answered as readable text.** Known keys are removed, without a guarantee. [Exclude the folder from backups first](docs/configuration.md#exclude-the-folder-from-backups-first) |
| **Keys** | In `.env`, which Git ignores and which is **not encrypted** |
| **LangSmith** | Off by default. Gets times, sizes and outcomes, and no text of conversations |
| **Sandbox** | **There is none.** So no tool may use files or commands |

**A known defect:** a second Nexus in the same folder can delete stored diagnostics of the first ([issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14)).

More: [Configuration](docs/configuration.md), and the decisions on [keys](docs/adr/0003-inference-configuration-and-secret-management.md), [MCP servers](docs/adr/0015-mcp-server-configuration-and-credential-boundaries.md) and [diagnostics](docs/adr/0008-local-diagnostic-content.md).
