# A Run Is a Stream with an Owner

**Status:** published on 2027-01-02\
**Describes:** Nexus at commit `d74a5b3`\
**Evidence:** code reading, decision records and the project history. The chapter reports no measurements\
**Waits for:** nothing

*Part II — The Harness Engine*

## Starting with a familiar loop

The newsletter experiment described in the introduction started with a fairly simple idea. Ask the model what to do, execute any requested tools, pass the results back and repeat until the model has an answer.

![The basic model and tool loop](assets/harness-engine/basic-agent-loop.svg)

In simplified Python, it could look something like this:

```python
def run_agent(messages):
    while True:
        response = model.chat(messages)
        messages.append(response.message)

        if not response.tool_calls:
            return response.text

        for call in response.tool_calls:
            result = execute_tool(call)
            messages.append(result)
```

This is illustrative code, not a production implementation. It leaves out validation, permissions, deadlines and limits on the number of calls.

For processing one newsletter a day, having a synchronous loop was perfectly reasonable. Nexus, however, had different requirements.

## Why asynchronous execution?

Initially, we wanted Nexus to handle two types of clients: browser conversations and Donkey voice terminals.

A request from either could involve waiting for a model, a network response or a speech service. We didn't want one waiting request to block the rest of the application.

As we defined the project and its milestones, additional requirements emerged: programmatic requests, evaluations and experimentation. We also have the option of eventually exposing Nexus capabilities to external agents by operating as an MCP server. That would be a separate interface to design, not something Nexus currently implements. Today, Nexus can consume tools offered by other MCP servers.

![Blocking and cooperative execution](assets/harness-engine/sync-vs-async.svg)

Asynchronous execution does not necessarily make a single model call faster. It allows other work to progress while an operation is waiting, provided that operation cooperates with the event loop.

The illustration assumes two independent waits of five and two seconds. It is not a benchmark of Nexus. A shared local inference provider may still serialize work or refuse requests when its capacity is exhausted.

## Why an asynchronous generator?

While studying [Chapter 5 — The Agent Loop](https://claude-code-from-source.com/ch05-agent-loop/) in *Claude Code From Source*, we found a discussion of an asynchronous generator as the interface to an agent loop.

We were already considering asynchronous generators for Nexus, and the book supported that decision. It is an independent account of Claude Code, not official Anthropic documentation.

An asynchronous function can await work without blocking the event loop. An asynchronous generator can also yield information as execution progresses.

Here is a deliberately small example:

```python
async def execute():
    yield RunStarted()
    answer = await model.chat()
    yield RunCompleted(answer)
```

The consumer drives execution by iterating over the events:

```python
async for event in execute():
    handle_event(event)
```

Creating the generator does not start its body. The body starts when the consumer asks for its first event and pauses at each yield until the consumer asks for another.

That makes it possible to stream progress or answer fragments, preserve event order and apply backpressure naturally. It also introduces a constraint: a slow or disconnected consumer can affect the run. Cancellation, explicit generator closure, resource ownership and delivery deadlines therefore matter.

## How Nexus implements it

Our implementation separates the lifecycle of a run from the repeated interaction between a model and its tools.

![Logical execution architecture](assets/harness-engine/nexus-execution.svg)

| Component | Responsibility |
|---|---|
| `AgentEngine` | Admits requests, owns their execution lifecycle, routes them, commits completed turns and releases resources. |
| `AgentLoop` | Performs bounded model/tool rounds within the run. |
| `InferenceProvider` | Provides the contract for communicating with a model. |
| Router | Determines whether a request belongs to a skill or general conversation. |
| Conversation store | Manages committed history and conversation ownership. |

The engine exposes the event stream through an async context manager. Here is the pattern used by callers, with the surrounding transport-specific code omitted:

```python
async with runtime.agent.open_run(request) as events:
    async for event in events:
        handle_event(event)
```

Entering the context claims the conversation before events are consumed. Leaving the context closes the generator and releases the claim, even when execution has been interrupted. In our current implementation, two requests cannot claim the same conversation simultaneously.

When the router selects a skill, the engine executes that skill. When general conversation is appropriate, it delegates to an `AgentLoop`. Only a clear no-match route may receive permitted tools; uncertainty alone does not grant tool access.

The engine forwards events yielded by the loop and obtains the loop's final answer after iteration has finished. Python asynchronous generators cannot return a value.

The browser and voice paths share the execution machinery, but have different delivery requirements. Programmatic and evaluation callers can also use the engine subject to their own configuration. The Experiment Lab does not use the agent engine: it exercises individual capabilities, such as a device or an MCP tool, directly.

## What this foundation enabled

We adopted the asynchronous generator interface before adding language model inference. At that stage, the engine routed requests and executed at most one skill. The full model/tool repetition came later.

| Milestone | What changed |
|---|---|
| 02 | Asynchronous harness, typed events, isolated runs and deterministic skill execution. |
| 03 | Asynchronous inference and streamed model responses. |
| 04 | Voice integration using the shared execution engine. |
| 06 | Model-assisted routing and skills. |
| 08 | Bounded model-to-tool-to-model loop. |
| 09 | Observability of multiple model calls, tools, timing and usage. |

The important lesson is not that every agent must use an asynchronous generator. For the execution and delivery requirements we had, it gave us an interface we could build on rather than replace when we introduced agentic tool execution.

The detailed treatment of tool permissions, termination, limits and model reliability belongs in Part V — Agentic Execution.

## Further reading and implementation

- [Claude Code From Source — Chapter 5: The Agent Loop](https://claude-code-from-source.com/ch05-agent-loop/)
- [Python — PEP 525: Asynchronous Generators](https://peps.python.org/pep-0525/)
- [Teachable Moment 01 — The Asynchronous Harness Engine](../learning/Nexus-Teachable-Moment-01-Async-Harness.md)
- [ADR 0001 — HTTP Streaming for Conversations](../adr/0001-http-streaming-for-conversations.md)
- [ADR 0002 — Harness Execution Architecture](../adr/0002-harness-execution-architecture.md)
- [ADR 0016 — Bounded Agentic Execution](../adr/0016-tool-calls-and-bounded-agentic-execution.md)
- [AgentEngine implementation](../../src/hic_svnt_nexus/harness/engine.py)
- [AgentLoop implementation](../../src/hic_svnt_nexus/harness/loop.py)
