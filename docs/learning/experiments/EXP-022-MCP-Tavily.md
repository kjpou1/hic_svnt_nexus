# EXP-022 — A real MCP server: Tavily

- **Date:** 2026-12-31
- **Milestone:** [08](../../specifications/milestone-08-agentic-execution.md#c8-tavily-as-the-first-server), checkpoint 08.5 (c)
- **Status:** **Preliminary.** Ten calls by hand are recorded here. **The evaluation itself was deferred** by Kenneth, and did not happen in Milestone 08: its [nine questions](#6-what-is-still-open) are answered in part only, and are now in [D32](../../roadmap/deferred-work.md#d32-open-questions-about-mcp-and-search)
- **Operator:** Kenneth, from the Lab page. Kenneth wrote the first analysis. Claude checked the figures and the origin, and made no call
- **Evidence:** ten [exports of the Lab](EXP-022/page/), unchanged, and the [figures computed from them](EXP-022/measurements.txt) by [`summarize.py`](EXP-022/summarize.py), which contacts nobody.

The exports are measurements, and **no fixtures:** without arguments and answers, nothing can be replayed. Fixtures come with [08.5a](../../specifications/milestone-08-agentic-execution.md#extension-2-fixtures-from-the-experiment-lab).

## 1. Setup

| | |
|---|---|
| Way | Lab, *MCP tool*, which calls the tool on [the way of production](../../specifications/milestone-08-agentic-execution.md#one-capability-for-tools). No model, no conversation, no `AgentEngine` |
| Server and tool | `tavily`, `tavily_search`, over Streamable HTTP. One connection for each call |
| Definition | `sha256:6c7efc82…`, the same in all ten exports and, when checked, in the running Nexus |
| Run 0 | *what is the time in tokyo*, as Kenneth noted |
| Runs 1 to 5 | **Arguments not recorded,** and not known any more |
| Runs 6 to 9 | *What are the best beaches near Tropea Calabria?*, `max_results = 5`, with *basic*, *advanced*, *fast* and *ultra-fast* in this order, **as Kenneth confirmed.** The exports leave arguments out on purpose |

### Which code was running?

The exports name only version 0.1.0. The rest was reconstructed on the same day, before anything was changed:

| Finding | Evidence |
|---|---|
| **Runs 1 to 9 were made by one process,** started at 16:15:28 UTC | It was still running, and its last contact with the server was at 16:21:15.943. Run 9 began at 16:21:14.831 and took 1.117 s |
| **Its code was that of `2c3a596`, before it was committed** at 16:23:05. The tree was `c75ae17` with these changes | No file of `src/` or `frontend/` that is executed was modified after 16:15:02. This rests on the times of the files, and not on a record |
| **For run 0, at 16:07:02, it is not known.** | An earlier process, while the page was still being changed. The backend of the Lab had its final form since 16:01:50 |

**Exports should name the revision.** That is a proposal, and not decided.

## 2. Measurements

Seconds, except for the size. Times are UTC.

| Run | Start | Depth | Connect | Compare | Call | Total | Size in bytes |
|---|---|---|---:|---:|---:|---:|---:|
| 0 | 16:07:02 | not known | 0.387 | 0.113 | 1.266 | 1.772 | 28 001 |
| 1 | 16:16:50 | not known | 0.296 | 0.169 | 0.908 | 1.383 | 26 697 |
| 2 | 16:17:10 | not known | 0.306 | 0.203 | 1.215 | 1.737 | 24 600 |
| 3 | 16:17:29 | not known | 0.323 | 0.209 | 1.126 | 1.669 | 29 937 |
| 4 | 16:17:44 | not known | 0.355 | 0.142 | 0.811 | 1.320 | 30 088 |
| 5 | 16:18:01 | not known | 0.450 | 0.112 | 0.779 | 1.358 | 24 972 |
| 6 | 16:19:46 | basic | 0.340 | 0.110 | 0.699 | 1.165 | 5 286 |
| 7 | 16:20:23 | advanced | 0.297 | 0.119 | 0.625 | 1.052 | 8 491 |
| 8 | 16:20:51 | fast | 0.339 | 0.115 | 0.627 | 1.097 | 9 890 |
| 9 | 16:21:14 | ultra-fast | 0.357 | 0.115 | 0.622 | 1.117 | 8 850 |

| Mean, with smallest and largest value | Runs 1 to 9 | Runs 6 to 9 |
|---|---|---|
| Connect | 0.340 (0.296 to 0.450) | 0.333 (0.297 to 0.357) |
| Compare | 0.144 (0.110 to 0.209) | 0.115 (0.110 to 0.119) |
| Call | 0.824 (0.622 to 1.215) | 0.643 (0.622 to 0.699) |
| **Total** | **1.322** (1.052 to 1.737) | 1.108 (1.052 to 1.165) |
| **Connect and compare, as a part of the total** | **37 %** | 40 % |
| Size in bytes | 18 757 (5 286 to 30 088) | 8 129 (5 286 to 9 890) |

With run 0, the mean total is 1.367 s, and the mean size 19 681 bytes.

- **All ten exports say `passed`,** without an error of the tool and without a cut text.
- The parts add up to 6 to 23 ms less than the total. The rest was not measured separately. It includes the check of the arguments.
- **Size** is that of the whole answer as JSON in UTF-8, as the Lab shows it. It is neither what went over the network, nor only the text, nor a number of tokens.

## 3. Observed

1. **The production way works with a real server,** without a model. This says nothing about a loop, which does not exist yet.
2. **More than a third of the time goes to connecting and comparing.** On this computer, both took [a few milliseconds](../../specifications/milestone-08-agentic-execution.md#a10-one-connection-for-each-action). One connection for each action stays: this is the number that a later decision needs, and no reason for one now.
3. **Success is not truth.** For the time in Tokyo, the tool reported success, and a text that it returned had a time of 26 December. It was 31 December. Kenneth saw this on the page, and the answer was not kept. A search returns what pages said once. A clock would have been the right tool.
4. **A question with a short answer brought 28 001 bytes.** For [the calls and results of a whole run, about 1550 tokens](../../specifications/milestone-08-agentic-execution.md#for-agentic-execution) are left, by our estimate. **The tokens were not measured,** but such an answer needs a budget before a model gets it.
5. **The real schemas differ from the published ones.** Kenneth found on the page that nearly all optional arguments were JSON fields. The cause was *a type or `null`*, which the form [has understood since](../../specifications/milestone-08-agentic-execution.md#controls-made-from-a-schema). Our own test server had not shown this.

Also seen in the running Nexus, and not in the exports: protocol `2026-07-28`, five tools, none refused by our checks.

## 4. What this does not show

- **No ranking of the depths.** One call for each, in a fixed order, 113 ms between the fastest and the slowest total. *advanced* had the shortest total, *ultra-fast* the shortest call by 3 ms, and *basic* the smallest answer. Chance could explain each of these.
- **Not why the last four answers are 70 % smaller** than the five before. The earlier arguments are not known.
- **Nothing about quality:** neither relevance nor truth of the answers was judged.
- **Nothing about costs.** The exports have no credits. Neither a price nor its absence follows from them.
- Nothing about reliability, other languages, failures, *Stop*, or other times and networks.

## 5. Private content

Each line of the ten files was checked, by eye and by `summarize.py`, which refuses any other field in the start, in the answer or in the result. They have names of the server and the tool, the fingerprint, times, sizes and outcomes. **There are no arguments, no returned text, no address and no key.** The two queries above were given by Kenneth for this document.

## 6. What is still open

| | [Question](../../specifications/milestone-08-agentic-execution.md#c8-tavily-as-the-first-server) | So far |
|---|---|---|
| 1 | Protocol, and does the fallback work? | `2026-07-28` seen. No fallback was needed |
| 2 | Cost in time | **First values above.** Discovery alone was not measured |
| 3 | Tools and schemas, and our checks | Five tools, all accepted |
| 4 | Size, and room in our model | Sizes, but no tokens |
| 5 | Failures and their codes | Only against our own server |
| 6 | Useful in English, Italian and Spanish? | Not judged |
| 7 | Missing, wrong and right key | Only the right one |
| 8 | Do the controls fit? Is there a structured result? | They fit now. The second part was not recorded |
| 9 | The first objective, with the page alone | Kenneth reached a real answer. Not recorded as a trial |

**Differs from the plan:** it has only *basic*, and a fixed list of approved queries. These calls came before it and used other depths. Whether they count towards its at most 30 calls is Kenneth's decision.

**Proposed for a comparison of the depths,** if it is wanted at all: at least five calls for each in random order, with the same query and number of results. Report median and range, relevance, truth, size, tokens for our model, and the credits that the service reports. The plan of EXP-022 would have to be extended first.

**For the later evaluation of agents, not for this one:** does the model leave the search alone when it is not needed? The question about Tokyo is such a case.

## The ten runs again

The files of the first ten runs have no arguments and no answers, because *Save result* left them out then. **On 2026-12-31 from 23:25 (UTC), the ten searches were made once more with the permission of Kenneth.** These files are complete and can be replayed. Three other searches from 23:21 are in [page/](EXP-022/page/) too.

| Run | Query | Depth |
|---:|---|---|
| 1 | What is the time in Tokyo? | Default |
| 2 | New Year’s Eve celebrations Luxembourg City December 31 2026 | Default |
| 3 | Latest European Space Agency news December 2026 | Default |
| 4 | Horaires des trains Luxembourg Paris | Default |
| 5 | Attrazioni turistiche Tropea Calabria | Default |
| 6 | Model Context Protocol Streamable HTTP specification | Default |
| 7 to 10 | What are the best beaches near Tropea Calabria? | Basic, advanced, fast, ultra-fast, each with `max_results=5` |

**Where the queries come from:** Kenneth confirmed run 1 and runs 7 to 10. Runs 2 to 6 are reconstructed from the suggested order of the tests and cannot be confirmed.
