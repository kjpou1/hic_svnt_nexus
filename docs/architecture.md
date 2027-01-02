# Architecture

**A map of what is built.** Open a diagram, find a box, and follow its identifier in the table below it to the code. Proposals are marked as such.

*Checked against the source on 2026-12-31, for the closure of Milestone 07, at `fd6b0a6`, and for the views again after the independent review. Each reference has the name of a class or function. If a line number is out of date, search for the name.*

| Question | Go to |
| --- | --- |
| What is created at the start, and what is shared? | [1. Runtime composition](#1-runtime-composition) |
| How do browser, Donkey, evaluation and programs get in? | [2. Execution entry points](#2-execution-entry-points) |
| What happens to a request? | [3. Inside the harness](#3-inside-the-harness) |
| In which order, for each caller? What if something fails? | [4. Supporting views](#4-supporting-views) |
| How is a skill found, and what is recorded? | [5. How a skill is found](#how-a-skill-is-found) |
| Which part owns what? | [6. Ownership and rules](#who-owns-what) |

**More detail:** [execution](components/execution.md) has the contracts of the harness, and [routing](components/routing.md) those of the routers. The [execution flow](learning/nexus-execution-flow.md) walks through the source step by step. The side of the Donkey is in [Wyoming and the voice execution flow](learning/donkey-wyoming-voice-flow.md). The reasons are in the [decision records](adr/).

---

## 1. Runtime composition

`NexusRuntime` creates every long-lived object, once, in its constructor. **Boxes in the blue frame exist once, and both engines use the same objects. One exception since Milestone 08: each engine has a chain of routers of its own (R2), made of the same routers,** because the voice may have no tools while the chat has some. The green boxes are two separate objects of the same class.

```mermaid
flowchart TD
    R1["R1 NexusRuntime"]
    R1 --> shared
    R1 --> R9["R9 text generation policy"]
    R1 --> R10["R10 voice generation policy"]

    subgraph shared["Shared parts"]
        R2["R2 routers<br/>one chain for each engine"]
        R3["R3 SkillRegistry"]
        R4["R4 conversation store"]
        R5["R5 inference provider<br/>if inference is enabled"]
        R6["R6 observer of records"]
        R7["R7 inspection and language policies"]
        R2 -. "LLMRouter asks" .-> R5
        R3 -. "LLMRouter offers its skills" .-> R2
    end

    shared --> R8["R8 create_engine<br/>holds all shared parts and limits"]
    R8 --> R11["R11 text AgentEngine"]
    R8 --> R12["R12 voice AgentEngine<br/>only if voice is enabled"]
    R9 --> R11
    R10 --> R12
    R12 --> R13["R13 VoicePipeline<br/>with speech recognition and synthesis"]

    classDef root fill:#1d4ed8,stroke:#1e3a8a,color:#ffffff
    classDef engine fill:#15803d,stroke:#14532d,color:#ffffff
    class R1 root
    class R11,R12 engine
    style shared stroke:#1d4ed8,stroke-width:2px
```

| | Component | Source | Responsibility | Created and owned by |
| --- | --- | --- | --- | --- |
| **R1** | `NexusRuntime` | [`NexusRuntime.__init__`](../src/hic_svnt_nexus/core/runtime.py#L138) | Creates, connects, starts and stops everything | The server, or a program |
| **R2** | `CompositeRouter` | Class [`CompositeRouter`](../src/hic_svnt_nexus/harness/router.py#L152), created once for each engine, for the chat at [`CompositeRouter(chat_routes)`](../src/hic_svnt_nexus/core/runtime.py#L252) | Asks `PhraseRouter`, and `LLMRouter` if enabled, in this order | Runtime. No name of its own: only the engines have it |
| **R3** | `SkillRegistry` | Class [`SkillRegistry`](../src/hic_svnt_nexus/skills/registry.py#L8), created at [`self.skills = SkillRegistry(`](../src/hic_svnt_nexus/core/runtime.py#L159) | Finds a skill by its name | Runtime, `runtime.skills` |
| **R4** | `InMemoryConversationStore` | Class [`InMemoryConversationStore`](../src/hic_svnt_nexus/memory/conversations.py#L44), created at [`self.conversations = InMemoryConversationStore`](../src/hic_svnt_nexus/core/runtime.py#L189) | Keeps the turns, and lends a conversation to one run at a time | Runtime, `runtime.conversations` |
| **R5** | `OllamaProvider` | Class [`OllamaProvider`](../src/hic_svnt_nexus/inference/llm/ollama.py#L57), created by [`_create_provider`](../src/hic_svnt_nexus/core/runtime.py#L637) | Calls the model, and limits how many calls run at once | Runtime. `None` without inference |
| **R6** | `_observe` | [`NexusRuntime._observe`](../src/hic_svnt_nexus/core/runtime.py#L440) | Gives each record to the file, LangSmith and the log | Runtime |
| **R7** | `begin_run`, `_language_policies` | [`DiagnosticStore.begin_run`](../src/hic_svnt_nexus/observability/diagnostics.py#L446), [`_create_language_policies`](../src/hic_svnt_nexus/core/runtime.py#L564) | Optional storage of what models see; the language in which a skill answers | Runtime. The only parts here that a reload can change |
| **R8** | `create_engine` | [`create_engine = partial`](../src/hic_svnt_nexus/core/runtime.py#L231) | A `partial` of `AgentEngine`. Everything but routers, policy and tools is fixed | A local variable of the constructor |
| **R9** | `GenerationPolicy` for text | [`_generation_policy`](../src/hic_svnt_nexus/core/runtime.py#L701) | Prompt and limits from the settings | The text engine |
| **R10** | `GenerationPolicy` for voice | [`_voice_policy`](../src/hic_svnt_nexus/core/runtime.py#L737), [`_VOICE_GENERATION`](../src/hic_svnt_nexus/core/runtime.py#L96) | A prompt for listening, 80 tokens, one instruction for each language | The voice engine |
| **R11** | Text engine | Class [`AgentEngine`](../src/hic_svnt_nexus/harness/engine.py#L162), created at [`self.text_engine = create_engine(generation=_generation_policy(settings.inference))`](../src/hic_svnt_nexus/core/runtime.py#L242) | Runs requests of the browser, evaluations and programs | Runtime, `runtime.text_engine` |
| **R12** | Voice engine | Same class, created at [`create_engine`, with `CompositeRouter(voice_routes)`](../src/hic_svnt_nexus/core/runtime.py#L265) | Runs requests of the devices | The voice pipeline. Not reachable from outside |
| **R13** | `VoicePipeline` | Class [`VoicePipeline`](../src/hic_svnt_nexus/voice/pipeline.py#L292), created at [`self._voice = VoicePipeline`](../src/hic_svnt_nexus/core/runtime.py#L259) | Listens, understands, asks its engine, speaks | Runtime, `None` without voice |

### The code that connects them

**First the shared parts (R3, R4, R2):**

[`core/runtime.py:159-166`](../src/hic_svnt_nexus/core/runtime.py#L159-L166), [`core/runtime.py:189-208`](../src/hic_svnt_nexus/core/runtime.py#L189-L208)

```python
self.skills = SkillRegistry(
    [
        DateTimeSkill(assistant.timezone),
        DateCalculationSkill(assistant.timezone),
        TimeDifferenceSkill(assistant.timezone),
        TranslationSkill(),
    ]
)
# ...
self.conversations = InMemoryConversationStore(
    max_conversations=assistant.max_conversations, max_turns=assistant.max_turns
)
# In this order. A new way of routing is added here, and nowhere in the harness.
routes = [RouteStep("phrases", PhraseRouter(PHRASES))]
# For the chat and for the voice, which may have no tools while the chat has some.
chat_routes, voice_routes = routes.copy(), routes.copy()
# Only ``nexus serve`` sets it, so that no script and no evaluation calls a tool.
self.agent_tools: AgentTools | None = None
if settings.routing.llm.enabled:
    assert provider is not None  # Checked above.
    # The provider of the conversation, so that both share its limit.
    router = _create_llm_router(settings, provider, self.skills, ROUTING)
    with_tools = _create_llm_router(settings, provider, self.skills, ROUTING_WITH_TOOLS)
    routes.append(RouteStep("llm", router))
    for tool_routes, by_voice in ((chat_routes, False), (voice_routes, True)):
        has_tools = partial(self._has_agent_tools, by_voice=by_voice)
        tool_routes.append(RouteStep("llm", _ToolAwareRouter(router, with_tools, has_tools)))
```

**Then the factory and the text engine (R8, R9, R11):**

[`core/runtime.py:230-251`](../src/hic_svnt_nexus/core/runtime.py#L230-L251)

```python
# An engine has no state of its own, so all others share these parts.
create_engine = partial(
    AgentEngine,
    skills=self.skills,
    conversations=self.conversations,
    step_timeout=assistant.step_timeout,
    max_text_length=assistant.max_message_length,
    provider=provider,
    observer=self._observe,
    inspection=self.diagnostics.begin_run,
    language_policies=lambda skill: self._language_policies.get(skill, LanguagePolicy()),
)
self.text_engine = create_engine(
    CompositeRouter(chat_routes),
    generation=_generation_policy(settings.inference),
    tool_access=ToolAccess(
        self._offer_agent_tools,
        partial(_tool_policy, _generation_policy(settings.inference), clock),
        AFTER_TOOLS,
        today=lambda: clock.read().date(),
    ),
)
```

**Then the voice engine, inside the constructor of the pipeline (R10, R12, R13):**

[`core/runtime.py:256-274`](../src/hic_svnt_nexus/core/runtime.py#L256-L274)

```python
if settings.voice.enabled:
    # Checked above.
    assert self.tuning.create_detector and self.speech_to_text and self.text_to_speech
    self._voice = VoicePipeline(
        [device.id for device in settings.devices],
        lambda: self.tuning,
        self.speech_to_text,
        self.text_to_speech,
        create_engine(
            CompositeRouter(voice_routes),
            generation=_voice_policy(settings.inference),
            tool_access=self._create_voice_access(clock),
        ),
        self.conversations.create,
        self._observe_voice_turn,
        # The only places that get what was said.
        (self.voice_trace, self.diagnostics),
        lambda skill: self._voice_policies.get(skill, VoicePolicy()),
    )
```

**How this is the diagram:**

- **`partial(...)` is the arrow from the frame to R8.** Its arguments are evaluated once, here, so both engines share skills, conversations, provider and observer.
- **Each call of `create_engine(...)` is one arrow from R8 to a green box.** Three arguments differ: the chain of routers, `generation`, and `tool_access`, which says which tools a run gets and within which limits.
- **The second call stands inside `if settings.voice.enabled`.** Without voice there is one engine.
- **R12 has no name in the runtime,** because it is created directly as an argument of `VoicePipeline`.
- **The dotted arrows exist only with `routing.llm.enabled`.** `LLMRouter` gets the same provider as the conversation, so both share its limit.

`test_both_engines_share_everything_but_their_policy` in `tests/integration/test_voice_conversation.py` compares skills, store and provider of both engines with `is`.

### One harness, two engine objects

**This is one harness with two sets of instructions, and not two harnesses.**

| | Text | Voice |
| --- | --- | --- |
| Class | `AgentEngine` | The same |
| Skills, provider, conversation store, observer | One object each | **The same objects** |
| Chain of routers | Of its own, from the same routers | The same |
| Tools, if a person has permitted them | All permitted ones. 3 calls, 60 s | Only web search, with an approval of its own. 2 calls, 12 s |
| `GenerationPolicy` | Longer answers, `inference.system_prompt` | One or two short spoken sentences, at most 80 tokens, an instruction for each language |

An engine keeps no state between requests. The policy applies only when the model answers a conversation. A skill that needs the model asks it with [a prompt of its own](adr/0011-prompts-and-model-access-for-skills.md). Skills give both pipelines the same answer, in the language that the [policy of the skill](specifications/milestone-05-multilingual-conversation.md#8-step-6-how-each-skill-answers) decides for both. The alternatives are compared in [section 5 of Milestone 04](specifications/milestone-04-voice.md#5-decision-a-second-agentengine).

**The model is shared too.** If both pipelines need it and the configured limit of generations is reached, the later request fails at once as busy, and does not wait. Skills that need no model are not affected. This is a [known limitation](roadmap/deferred-work.md#d15-shared-access-to-the-model).

Each conversation has its own ID, so the Donkey and a browser chat do not see each other's history, although one store holds both.

---

## 2. Execution entry points

**Everybody enters through the same door: `AgentEngine.open_run(RunRequest)`.** The callers differ in how a request reaches this door, and in what they do with the answer.

```mermaid
flowchart TB
    subgraph outside["Who asks"]
        E1["E1 Browser chat"]
        E2["E2 Donkey"]
        E3["E3 Evaluation runner"]
        E4["E4 Any Python program"]
    end

    subgraph request["Where the RunRequest is made"]
        E5["E5 open_run of the route<br/>client http, no language"]
        E6["E6 VoicePipeline._run<br/>client is the device,<br/>language from speech recognition"]
        E7["E7 ask<br/>client evaluation, no language"]
        E8["E8 the program itself"]
    end

    subgraph engines["AgentEngine.open_run"]
        E9["E9 text engine"]
        E10["E10 voice engine"]
    end

    E1 -- "HTTP" --> E5 --> E9
    E2 -- "Wyoming: audio" --> E6 --> E10
    E3 -- "function call" --> E7 --> E9
    E4 -- "function call" --> E8 --> E9

    E9 --> E11["E11 shared harness<br/>section 3"]
    E10 --> E11

    E11 -. "RunEvent" .-> E12["E12 _encode<br/>sends each event as a line of JSON"]
    E11 -. "RunEvent" .-> E13["E13 VoicePipeline._run<br/>keeps the last event, then speaks"]
    E11 -. "RunEvent" .-> E14["E14 ask<br/>keeps run_id and answer,<br/>then reads the records"]

    classDef engine fill:#15803d,stroke:#14532d,color:#ffffff
    class E9,E10 engine
```

*The diagram shows ways, and not processes. The server has one runtime with both engines. The evaluation and a program create a runtime of their own, so their E9 is another object of the same class.*

| | What | Source | Notes |
| --- | --- | --- | --- |
| **E1** | Browser chat | [`sendMessage`](../frontend/js/shared/api.js#L159), [`send`](../frontend/js/chat/conversation.js#L43) | Keeps the conversation ID |
| **E2** | Donkey | [`VoiceLink.begin`](../src/hic_svnt_nexus/devices/wyoming/voice.py#L182) → [`VoicePipeline.accept`](../src/hic_svnt_nexus/voice/pipeline.py#L326) | Connected at [`self._voice.accept if self._voice else None`](../src/hic_svnt_nexus/core/runtime.py#L279) |
| **E3** | Evaluation runner | [`execute`](../scripts/translation_evaluation.py#L285) | Constructs its own `NexusRuntime`, with changed settings |
| **E4** | A Python program | [Example](components/execution.md#using-it-from-a-program) | Constructs its own `NexusRuntime` |
| **E5** | `RunRequest` of the browser | [`open_run`](../src/hic_svnt_nexus/backend/routes/conversations.py#L41) | Conversation from [`create_conversation`](../src/hic_svnt_nexus/backend/routes/conversations.py#L58) |
| **E6** | `RunRequest` of the Donkey | [`VoicePipeline._run`](../src/hic_svnt_nexus/voice/pipeline.py#L628) | Conversation from [`VoicePipeline._ask`](../src/hic_svnt_nexus/voice/pipeline.py#L597), one for each device |
| **E7** | `RunRequest` of the evaluation | [`ask`](../scripts/translation_evaluation.py#L313) | A new conversation for each request |
| **E8** | `RunRequest` of a program | [`RunRequest`](../src/hic_svnt_nexus/harness/context.py#L47) | `runtime.conversations.create()` makes the conversation |
| **E9** | Text engine | [`self.text_engine = create_engine(generation=_generation_policy(settings.inference))`](../src/hic_svnt_nexus/core/runtime.py#L242) | R11 |
| **E10** | Voice engine | [`create_engine`, with `CompositeRouter(voice_routes)`](../src/hic_svnt_nexus/core/runtime.py#L265) | R12 |
| **E11** | Shared harness | [`AgentEngine.open_run`](../src/hic_svnt_nexus/harness/engine.py#L214) | [Section 3](#3-inside-the-harness) |
| **E12** | Events for the browser | [`_encode`](../src/hic_svnt_nexus/backend/routes/conversations.py#L92), [`LimitedStreamingResponse`](../src/hic_svnt_nexus/backend/streaming.py#L17) | Everything is passed on as it happens |
| **E13** | Events for voice | [`VoicePipeline._run`](../src/hic_svnt_nexus/voice/pipeline.py#L628), [`_reply`](../src/hic_svnt_nexus/voice/pipeline.py#L685) | Pieces of text are ignored, because only a complete answer is spoken |
| **E14** | Events for the evaluation | [`ask`](../scripts/translation_evaluation.py#L313), [`_find_record`](../scripts/translation_evaluation.py#L384) | Times and routing come from the records |

### The three calls

**Browser (E5).** The route looks the engine up in the runtime, and translates refusals into HTTP statuses:

[`backend/routes/conversations.py:41-54`](../src/hic_svnt_nexus/backend/routes/conversations.py#L41-L54)

```python
async def open_run(
    conversation_id: str, message: MessageRequest, runtime: RuntimeDependency
) -> AsyncGenerator[AsyncGenerator[RunEvent]]:
    """Own the conversation from before the response starts until it has ended."""
    request = RunRequest(ConversationId(conversation_id), _CLIENT, message.text)
    try:
        async with runtime.text_engine.open_run(request) as events:
            yield events
    except ConversationNotFoundError as err:
        raise HTTPException(404, str(err)) from err
    except ConversationBusyError as err:
        raise HTTPException(409, str(err)) from err
    except InvalidRequestError as err:
        raise HTTPException(422, str(err)) from err
```

**Donkey (E6).** The pipeline got its engine from the runtime, and knows the language:

[`voice/pipeline.py:633-655`](../src/hic_svnt_nexus/voice/pipeline.py#L633-L655)

```python
request = RunRequest(
    conversation,
    client,
    transcript.text,
    language=transcript.language,
    language_source="speech_recognition",
)
turn.note("submitted", request.text)
async with self._engine.open_run(request) as events:
    async for event in events:
        if isinstance(event, RunStarted):
            turn.run_id = event.run_id
        elif isinstance(event, SkillStarted):
            turn.skill, turn.language_policy = event.skill, event.language_policy
        elif isinstance(event, ToolStarted) and turn.notice_task is None:
            turn.notice_task = asyncio.create_task(
                self._give_notice(turn, transcript.language),
                name=f"voice-notice:{turn.request.device_id}",
            )
        elif isinstance(event, ModelStarted):
            turn.provider, turn.model = event.provider, event.model
        elif isinstance(event, RunCompleted | RunFailed):
            terminal = event
```

**Evaluation (E7).** No server and no device. It constructs a runtime:

[`scripts/translation_evaluation.py:293`](../scripts/translation_evaluation.py#L293)

```python
async with NexusRuntime(settings) as runtime:
```

and then asks the text engine as the route does:

[`scripts/translation_evaluation.py:316-325`](../scripts/translation_evaluation.py#L316-L325)

```python
request = RunRequest(runtime.conversations.create(), ClientId("evaluation"), text)
run_id, answer, failure = "", None, None
async with runtime.text_engine.open_run(request) as events:
    async for event in events:
        if isinstance(event, RunStarted):
            run_id = event.run_id
        elif isinstance(event, RunCompleted):
            answer = event.response.text
        elif isinstance(event, RunFailed):
            failure = event.code
```

**The three excerpts have the same middle:** `open_run(request)`, and a loop over events. Everything around it belongs to the channel.

### Why it is right to skip HTTP

HTTP is one way to carry a request, and no part of answering it. The Donkey does not use it either.

| | Skipped without HTTP | Never skipped |
| --- | --- | --- |
| What | Form of the JSON message, HTTP statuses, checks of host names, lines of JSON, the time limit for a slow client | Length of the message, claim of the conversation, routing, skills, model, time limits, commit, release, record |
| Where | `backend/` | `harness/`, from [`AgentEngine._admit`](../src/hic_svnt_nexus/harness/engine.py#L252) on |

- **It is enforced, and no accident.** The harness imports only itself and the standard library, so it cannot know HTTP: `test_harness_depends_only_on_itself_and_the_standard_library` in `tests/unit/test_boundaries.py`.
- **There is no shortcut inside.** Whoever calls `open_run()` gets the same checks and leaves the same record.
- **What it cannot show:** an evaluation through Python says nothing about HTTP, the page, speech or the voice engine.

### What "the same" means

| Comparison | Same code | Same objects | Same generation policy | Same settings |
| --- | --- | --- | --- | --- |
| Browser and Donkey, in one server | **Yes** | **Yes,** all shared parts | **No.** R9 and R10 | **Yes** |
| Browser and evaluation | **Yes** | **No.** Two runtimes, in two processes | **Yes,** if both read the same configuration | **No.** The runner changes some, see [configuration](#configuration-and-policies) |
| Browser and a program | **Yes** | **No** | As the program configures it | As the program configures it |

So an evaluation tests the real code in a configuration of its own. **A result applies to the running Nexus only as far as the settings agree.**

### Two pipelines, one harness

A *pipeline* here is only a word for the code that brings a request in and delivers the answer. **There is no pipeline class that all of them share,** and none is needed: [ADR 0014](adr/0014-execution-entry-points-and-runtime-lifecycle.md). The voice pipeline is a class, because it has state between requests. The text pipeline is a small route module, because the browser keeps its state. [Why they differ](learning/nexus-execution-flow.md#6-are-both-pipelines-identifiable).

**The harness does not know how a request arrived or how its answer is delivered.** It gets text and returns text. That a message may have a language is the only thing it learned for voice, and that applies to any channel.

**What follows from this:**

- **A capability is added once.** A skill is registered in the runtime, and all callers have it. There is never one skill for voice and another for text.
- **A problem is fixed where it belongs.** A request that speech recognition got wrong, or that was rejected, never reached the harness. The fix belongs in the voice pipeline.
- **A new channel is a new pipeline, not a new agent.** It creates a `RunRequest`, consumes the `RunEvent`s and delivers the answer. Telegram, a mobile app, e-mail and scheduled tasks are possible channels; none is built.

The [Experiment Lab](../src/hic_svnt_nexus/lab/README.md) is no entry point. It tests single parts, such as listening or speech synthesis, and never uses the harness. The probes in `scripts/inference_*.py` call the provider directly, below the harness.

---

## 3. Inside the harness

One run, from `open_run()` to its record. Everything happens **in the task of the caller:** the engine creates none.

```mermaid
flowchart TD
    H1["H1 open_run"] --> H2["H2 _admit<br/>checks the text"]
    H2 -- "empty or too long" --> H5
    H2 --> H3["H3 claim the conversation"]
    H3 -- "unknown or busy" --> H5["H5 RefusedRequest<br/>the caller gets an error, no run"]
    H3 -- "lease" --> H4["H4 RunContext and run_id"]
    H4 --> H6["H6 _execute<br/>RunStarted"]
    H6 --> H7["H7 _route<br/>within step_timeout"]

    subgraph routing["Routing decides, and executes nothing"]
        H8["H8 CompositeRouter.route"]
        H9["H9 PhraseRouter.route"]
        H10{"H10 LLMRouter<br/>enabled?"}
        H11["H11 LLMRouter.route<br/>asks the model"]
        H8 --> H9
        H9 -- "no_match" --> H10
        H10 -- "yes" --> H11
    end

    H7 --> H8
    H9 -- "selected" --> H12
    H10 -- "no: no_match" --> H12
    H11 -- "any outcome" --> H12{"H12 RouteDecision"}

    H12 -- "selected" --> H13["H13 language policy<br/>SkillStarted"]
    H13 --> H14["H14 Skill.execute<br/>within step_timeout"]
    H14 -. "at most once" .-> H15["H15 SkillModelAccess.generate"]
    H14 -- "SkillFinished" --> H19

    H12 -- "no_match, uncertain,<br/>ambiguous" --> H16{"H16 is there<br/>a provider?"}
    H16 -- "yes" --> H17["H17 ModelCall.events<br/>ModelStarted, AnswerDelta"]
    H16 -- "no" --> H18
    H12 -- "unsupported" --> H18["H18 fixed sentence"]
    H17 --> H19
    H18 --> H19["H19 commit the turn"]
    H19 --> H20["H20 RunCompleted"]

    H12 -- "failed" --> H21["H21 RunFailed<br/>nothing is committed"]
    H7 -. "timeout or defect" .-> H21
    H14 -. "error or timeout" .-> H21
    H17 -. "error of the model" .-> H21

    H20 --> H22["H22 release the conversation"]
    H21 --> H22
    H22 -- "then the last event is sent" --> H23["H23 RunRecord"]
    H23 --> H24["H24 observer"]
    H5 --> H24

    classDef good fill:#15803d,stroke:#14532d,color:#ffffff
    classDef bad fill:#b91c1c,stroke:#7f1d1d,color:#ffffff
    class H20 good
    class H5,H21 bad
```

**A cancelled run is not in the diagram,** because it can happen at every step: it jumps to H22, nothing is committed if it was not already, and the record says `cancelled`. See [errors and cancellation](#errors-cancellation-and-completion).

| | Step | Implemented by | Connected to the step before by |
| --- | --- | --- | --- |
| **H1** | Entry | [`AgentEngine.open_run`](../src/hic_svnt_nexus/harness/engine.py#L214) | The three calls of [section 2](#the-three-calls) |
| **H2** | Check of the text | [`AgentEngine._admit`](../src/hic_svnt_nexus/harness/engine.py#L252) | [`text, lease = self._admit(request)`](../src/hic_svnt_nexus/harness/engine.py#L252) |
| **H3** | Claim | [`InMemoryConversationStore.claim`](../src/hic_svnt_nexus/memory/conversations.py#L63) | [`text, self._conversations.claim(request.conversation_id)`](../src/hic_svnt_nexus/harness/engine.py#L254) |
| **H4** | Context | [`RunContext`](../src/hic_svnt_nexus/harness/context.py#L71) | [`context = RunContext`](../src/hic_svnt_nexus/harness/engine.py#L226) |
| **H5** | Refusal | [`RefusedRequest`](../src/hic_svnt_nexus/harness/records.py#L300), [`_describe_refusal`](../src/hic_svnt_nexus/harness/engine.py#L469) | [`except (InvalidRequestError, ConversationNotFoundError, ConversationBusyError) as err:`](../src/hic_svnt_nexus/harness/engine.py#L217) |
| **H6** | Execution | [`AgentEngine._execute`](../src/hic_svnt_nexus/harness/engine.py#L272) | [`async with aclosing(self._execute(context, lease, recording)) as events:`](../src/hic_svnt_nexus/harness/engine.py#L272) |
| **H7** | Routing with its limit | [`AgentEngine._route`](../src/hic_svnt_nexus/harness/engine.py#L423), [`AgentEngine._limit`](../src/hic_svnt_nexus/harness/engine.py#L434) | [`decision = await self._route(context)`](../src/hic_svnt_nexus/harness/engine.py#L423) |
| **H8** | Chain | [`CompositeRouter.route`](../src/hic_svnt_nexus/harness/router.py#L168) | [`await self._limit(self._router.route(context), "internal_error")`](../src/hic_svnt_nexus/harness/engine.py#L424) |
| **H9** | Phrases | [`PhraseRouter.route`](../src/hic_svnt_nexus/harness/router.py#L133), [`PHRASES`](../src/hic_svnt_nexus/skills/datetime/phrases.py#L63) | [`decision = await step.router.route(context)`](../src/hic_svnt_nexus/harness/router.py#L173) |
| **H10** | Whether there is a second router | [`if settings.routing.llm.enabled:`](../src/hic_svnt_nexus/core/runtime.py#L198) | **Decided at the start,** and not for each request. The chain only knows whether it has another step |
| **H11** | Model as a router | [`LLMRouter.route`](../src/hic_svnt_nexus/harness/llm_router.py#L71), checked by [`LLMRouter._read`](../src/hic_svnt_nexus/harness/llm_router.py#L129) | The same line as H9, in the next round of the loop |
| **H12** | Decision | [`RouteDecision`](../src/hic_svnt_nexus/harness/router.py#L86) | [`call = decision.result`](../src/hic_svnt_nexus/harness/engine.py#L286) |
| **H13** | Language of the answer | [`LanguagePolicy.resolve`](../src/hic_svnt_nexus/harness/policies.py#L29) | [`policy = self._language_policies(call.skill)`](../src/hic_svnt_nexus/harness/engine.py#L298) |
| **H14** | Skill | [`AgentEngine._execute_skill`](../src/hic_svnt_nexus/harness/engine.py#L426), for example [`DateTimeSkill.execute`](../src/hic_svnt_nexus/skills/datetime/skill.py#L44), [`TranslationSkill.execute`](../src/hic_svnt_nexus/skills/translation/skill.py#L114) | [`result = await self._execute_skill(call, context)`](../src/hic_svnt_nexus/harness/engine.py#L426) |
| **H15** | A skill asks the model | [`SkillModelAccess.generate`](../src/hic_svnt_nexus/harness/generation.py#L327) | [`translation = await context.model.generate(build_prompt(text, target))`](../src/hic_svnt_nexus/skills/translation/skill.py#L128) |
| **H16** | May the model answer? | [`_may_converse`](../src/hic_svnt_nexus/harness/engine.py#L455) | [`if not _may_converse(call) or self._provider is None:`](../src/hic_svnt_nexus/harness/engine.py#L281) |
| **H17** | Conversation | [`ModelCall.events`](../src/hic_svnt_nexus/harness/generation.py#L182), with [`build_request`](../src/hic_svnt_nexus/harness/generation.py#L81) | [`loop = self._create_loop`](../src/hic_svnt_nexus/harness/engine.py#L398). Without tools, [`AgentLoop`](../src/hic_svnt_nexus/harness/loop.py#L92) makes exactly one such call |
| **H18** | Fixed sentence | [`UNSUPPORTED_TEXT`](../src/hic_svnt_nexus/harness/engine.py#L77) | [`response = AssistantResponse(UNSUPPORTED_TEXT, "unsupported")`](../src/hic_svnt_nexus/harness/engine.py#L282) |
| **H19** | Commit | [`_Lease.commit`](../src/hic_svnt_nexus/memory/conversations.py#L33) | [`lease.commit(Turn(context.text, response.text, response.outcome))`](../src/hic_svnt_nexus/harness/engine.py#L348) |
| **H20** | Success | [`RunCompleted`](../src/hic_svnt_nexus/harness/events.py#L123) | [`terminal = RunCompleted(run_id, response)`](../src/hic_svnt_nexus/harness/engine.py#L349) |
| **H21** | Failure | [`RunFailed`](../src/hic_svnt_nexus/harness/events.py#L132) | [`harness/engine.py:350-357`](../src/hic_svnt_nexus/harness/engine.py#L350-L357) |
| **H22** | Release | [`_Lease.release`](../src/hic_svnt_nexus/memory/conversations.py#L38) | [`harness/engine.py:358-363`](../src/hic_svnt_nexus/harness/engine.py#L358-L363) |
| **H23** | Record | [`_Recording.finish`](../src/hic_svnt_nexus/harness/engine.py#L126), [`RunRecord`](../src/hic_svnt_nexus/harness/records.py#L203) | [`self._report(recording.finish())`](../src/hic_svnt_nexus/harness/engine.py#L126) |
| **H24** | Observer | [`AgentEngine._report`](../src/hic_svnt_nexus/harness/engine.py#L263), [`NexusRuntime._observe`](../src/hic_svnt_nexus/core/runtime.py#L440) | [`observer=self._observe`](../src/hic_svnt_nexus/core/runtime.py#L440) |

**What a decision leads to (H12):**

| Outcome | Next | Is a model asked for the answer? |
| --- | --- | --- |
| `selected` | The skill | Only if the skill asks |
| `no_match`, `uncertain`, `ambiguous` | General conversation. Without a provider, the fixed sentence | Yes, with a provider |
| `unsupported` | The fixed sentence. **The run is `completed`** | No |
| `failed` | `RunFailed` with `routing_failed` | No |

- **Doubt never executes anything.** `uncertain` and `ambiguous` may be talked about, and the model has no tools: [ADR 0010](adr/0010-composable-routing.md#4-uncertain-requests-may-be-talked-about-and-never-acted-upon).
- **An outcome of `LLMRouter` other than `no_match` ends the chain,** and so does its `no_match`, because it is the last router. H10 and H11 are one possible chain. `CompositeRouter` accepts others.
- **Every call of a model goes through `ModelCall`** (H11, H15, H17), so all have the same record.
- **A run can use tools, in a bounded loop:** [`harness/loop.py`](../src/hic_svnt_nexus/harness/loop.py). It gets those that a person has permitted, and only for a request that matched nothing: [ADR 0016](adr/0016-tool-calls-and-bounded-agentic-execution.md). The voice gets only web search, and only with an [approval of its own](specifications/milestone-08-agentic-execution.md#an-approval-of-its-own-for-the-voice). **Activity does not show these calls yet:** [R2](roadmap.md#requirements-transferred-from-milestone-08).

### Where to look for four things

| What | Where in the diagram | Entry in the code |
| --- | --- | --- |
| **Routing** | H8 to H12 | [`CompositeRouter.route`](../src/hic_svnt_nexus/harness/router.py#L168) |
| **Skill execution** | H13, H14 | [`AgentEngine._execute_skill`](../src/hic_svnt_nexus/harness/engine.py#L426) |
| **Inference** | H11, H15, H17 | [`ModelCall.events`](../src/hic_svnt_nexus/harness/generation.py#L182) → [`OllamaProvider.stream`](../src/hic_svnt_nexus/inference/llm/ollama.py#L105) |
| **Observability** | H5, H23, H24 | [`NexusRuntime._observe`](../src/hic_svnt_nexus/core/runtime.py#L440) |

---

## 4. Supporting views

### Construction and lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor K as nexus serve
    participant A as create_app
    participant N as NexusRuntime
    participant U as Uvicorn and lifespan
    participant S as TaskSupervisor

    K->>K: SettingsSource.load()
    K->>A: create_app(settings)
    A->>N: NexusRuntime(settings)
    Note over N: checks, then all objects of section 1. Nothing runs yet
    N-->>A: runtime, kept in app.state.runtime
    A-->>K: app
    K->>U: uvicorn.run(app)
    U->>N: async with runtime: __aenter__()
    N->>N: refuse, if it is running already
    N->>N: start(): writers and diagnostics
    N->>S: logs, speech check, one worker for each device
    N->>S: one session for each device
    opt the start fails
        N->>N: stop() what was started
        N-->>U: the error of the start
    end
    Note over U,S: requests are served
    U->>N: end of the block: __aexit__() calls stop()
    N->>N: voice turns end, while devices are connected
    N->>S: stop() cancels all tasks
    N->>N: close the HTTP client
    N->>N: store the last records
```

| Step | Source |
| --- | --- |
| Command | [`main`](../src/hic_svnt_nexus/__main__.py#L40), [`_serve`](../src/hic_svnt_nexus/__main__.py#L86) |
| Application | [`create_app`](../src/hic_svnt_nexus/backend/app.py#L46); routes find the runtime with [`get_runtime`](../src/hic_svnt_nexus/backend/dependencies.py#L14) |
| Construction | [`NexusRuntime.__init__`](../src/hic_svnt_nexus/core/runtime.py#L138) |
| Start and stop with the server | [`runtime_lifespan`](../src/hic_svnt_nexus/backend/lifespan.py#L11) |
| Beginning and end of the block | [`NexusRuntime.__aenter__`](../src/hic_svnt_nexus/core/runtime.py#L346), [`NexusRuntime.__aexit__`](../src/hic_svnt_nexus/core/runtime.py#L362) |
| May it start? | [`NexusRuntime._check_can_start`](../src/hic_svnt_nexus/core/runtime.py#L370) |
| Start | [`NexusRuntime.start`](../src/hic_svnt_nexus/core/runtime.py#L376) |
| Stop | [`NexusRuntime.stop`](../src/hic_svnt_nexus/core/runtime.py#L403) |
| Background tasks | [`TaskSupervisor`](../src/hic_svnt_nexus/core/supervisor.py#L12) |

**A program and the evaluation do the same without a server:** `async with NexusRuntime(settings) as runtime:`. The lifecycle is written once, in the runtime.

- **A wrong configuration** raises an error in the constructor, before anything runs.
- **A failed start** leaves nothing running. **A runtime that is already running is not entered twice,** and the attempt does not stop it.
- **An error or a cancellation in the block** stops the runtime, and then goes on.

The reasons are in [ADR 0014](adr/0014-execution-entry-points-and-runtime-lifecycle.md).

### A request from the browser

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant R as conversations.py
    participant E as AgentEngine (text)
    participant O as Observer

    opt first message of a chat
        B->>R: POST /api/conversations
        R-->>B: conversation ID
    end
    B->>R: POST /api/conversations/{id}/messages
    R->>E: open_run(RunRequest)
    alt refused
        E->>O: RefusedRequest
        E-->>R: error
        R-->>B: 404, 409 or 422
    else accepted
        E-->>R: events
        R-->>B: status 200
        loop each RunEvent
            E-->>R: event
            R-->>B: one line of JSON
        end
        E->>O: RunRecord, after everything was released
    end
```

| Step | Source |
| --- | --- |
| Page | [`submit`](../frontend/js/chat/chat.js#L190), [`send`](../frontend/js/chat/conversation.js#L43), [`sendMessage`](../frontend/js/shared/api.js#L159) |
| Conversation | [`create_conversation`](../src/hic_svnt_nexus/backend/routes/conversations.py#L58) |
| Message | [`send_message`](../src/hic_svnt_nexus/backend/routes/conversations.py#L75). Its dependency [`open_run`](../src/hic_svnt_nexus/backend/routes/conversations.py#L41) runs first, so a refusal can still become a status |
| Lines of JSON | [`_encode`](../src/hic_svnt_nexus/backend/routes/conversations.py#L92) |
| A client that does not read | [`LimitedStreamingResponse`](../src/hic_svnt_nexus/backend/streaming.py#L17) ends the response after `backend.send_timeout`, and so the run |

### A request from the Donkey

```mermaid
sequenceDiagram
    autonumber
    participant D as Donkey
    participant W as WyomingSession, VoiceLink
    participant V as VoicePipeline
    participant T as Whisper
    participant E as AgentEngine (voice)
    participant Q as Qwen3-TTS

    D->>W: run-pipeline, after the wake word
    W->>V: accept(VoiceRequest)
    Note over V: stage listening
    D->>W: audio, until silence
    V->>T: stage stt: transcribe
    T-->>V: text, language, probabilities
    alt no words, or language uncertain or not configured
        V->>D: tone or a quiet end. No run exists
    else accepted
        V->>E: stage run: open_run(RunRequest with the language)
        E-->>V: events, the last one has the answer
        Note over V: text and language to speak, then the voice
        V->>Q: stage tts: collect_speech
        Q-->>V: the whole reply
        V->>D: stage playback
        D-->>V: played
    end
    Note over V: VoiceTurnRecord, with the run_id if there was a run
```

| Step | Source |
| --- | --- |
| Wake word | [`WyomingSession._handle`](../src/hic_svnt_nexus/devices/wyoming/session.py#L318) → [`VoiceLink.begin`](../src/hic_svnt_nexus/devices/wyoming/voice.py#L182) |
| Hand-over | [`VoicePipeline.accept`](../src/hic_svnt_nexus/voice/pipeline.py#L326) → [`VoicePipeline.run`](../src/hic_svnt_nexus/voice/pipeline.py#L380) → [`VoicePipeline._serve`](../src/hic_svnt_nexus/voice/pipeline.py#L400) |
| **All stages in their order** | [`VoicePipeline._converse`](../src/hic_svnt_nexus/voice/pipeline.py#L527) |
| Listening | [`listen`](../src/hic_svnt_nexus/voice/listening.py#L35) |
| Recognition | [`WhisperTranscriber.transcribe`](../src/hic_svnt_nexus/inference/stt/whisper.py#L38), then [`_check_transcript`](../src/hic_svnt_nexus/voice/pipeline.py#L661) |
| Run | [`VoicePipeline._ask`](../src/hic_svnt_nexus/voice/pipeline.py#L597) → [`VoicePipeline._run`](../src/hic_svnt_nexus/voice/pipeline.py#L628) |
| Text, language and voice of the reply | [`_reply`](../src/hic_svnt_nexus/voice/pipeline.py#L685), [`VoicePipeline._select_voice`](../src/hic_svnt_nexus/voice/pipeline.py#L584) |
| Synthesis | [`collect_speech`](../src/hic_svnt_nexus/voice/speech.py#L151) → [`QwenSynthesizer.synthesize`](../src/hic_svnt_nexus/inference/tts/qwen.py#L172) |
| Playback | [`VoiceLink.play`](../src/hic_svnt_nexus/devices/wyoming/voice.py#L262) |
| Tone or silence | [`VoicePipeline._take_turn`](../src/hic_svnt_nexus/voice/pipeline.py#L472) |
| Record of the turn | [`VoicePipeline._report`](../src/hic_svnt_nexus/voice/pipeline.py#L459) → [`NexusRuntime._observe_voice_turn`](../src/hic_svnt_nexus/core/runtime.py#L458) |

**The language of a spoken answer** is the one that the skill names. An answer of the conversation names none, and is spoken in the detected language. That can be wrong: [issue #13](https://github.com/kjpou1/hic_svnt_nexus/issues/13).

### An evaluation

```mermaid
sequenceDiagram
    autonumber
    participant M as run
    participant X as execute
    participant N as NexusRuntime
    participant A as ask
    participant J as Records in a temporary folder

    M->>M: load_settings, check_activation
    M->>M: describe_configuration: what will be changed, and why
    M->>M: check_model
    M->>X: execute(settings, cases)
    X->>X: prepare_settings: changes some settings
    X->>N: async with NexusRuntime(settings)
    X->>A: one warm-up request
    loop each case, one after another
        X->>A: ask(runtime, text)
        A->>N: conversations.create()
        A->>N: text_engine.open_run(RunRequest)
        N-->>A: events: run_id, answer or failure
        N->>J: RunRecord, model calls, decision
        A->>J: read them by run_id
        J-->>A: times, routing, arguments
        A-->>X: what was found
        X->>X: judge and save the result
    end
    X->>N: end of the block
```

| Step | Source |
| --- | --- |
| Preparation and head of the result | [`run`](../scripts/translation_evaluation.py#L758) |
| Description of the configuration | [`describe_configuration`](../scripts/translation_evaluation.py#L239) |
| Changed settings | [`prepare_settings`](../scripts/translation_evaluation.py#L254) |
| Runtime, and the loop over the cases | [`execute`](../scripts/translation_evaluation.py#L285) |
| One request | [`ask`](../scripts/translation_evaluation.py#L313) |
| Its record | [`_find_record`](../scripts/translation_evaluation.py#L384), [`DiagnosticStore.find_run`](../src/hic_svnt_nexus/observability/diagnostics.py#L398) |
| Verdict | [`judge`](../scripts/translation_evaluation.py#L154) |

How to run it, and what its results mean, is in [evals](../evals/README.md).

### Configuration and policies

```mermaid
flowchart LR
    C1["C1 TOML, .env,<br/>NEXUS_ variables"] --> C2["C2 load_settings"]
    C2 --> C3["C3 Settings<br/>cannot be changed"]
    C3 -- "server" --> C5["C5 NexusRuntime"]
    C3 -- "evaluation" --> C4["C4 prepare_settings<br/>a changed copy"] --> C5
    C5 -- "at the start only" --> C6["C6 router, provider, model,<br/>generation policies, limits"]
    C5 -- "at the start and on a reload" --> C7["C7 voice tuning, voices,<br/>policies of skills, diagnostics"]
    C8["C8 reload on the Settings page"] --> C7
```

| | What | Source |
| --- | --- | --- |
| **C1** | Sources. Arguments win over variables, then `.env`, then the file, then defaults | [`Settings.settings_customise_sources`](../src/hic_svnt_nexus/core/config.py#L700) |
| **C2** | Reading and checking | [`load_settings`](../src/hic_svnt_nexus/core/config.py#L719); for the server [`SettingsSource.load`](../src/hic_svnt_nexus/core/config.py#L755), which adds `--port` and `--lan` |
| **C3** | The result | [`Settings`](../src/hic_svnt_nexus/core/config.py#L658) |
| **C4** | Changes of the evaluation | [`prepare_settings`](../scripts/translation_evaluation.py#L254) |
| **C5** | Checks and construction | [`check_activation`](../src/hic_svnt_nexus/core/runtime.py#L539), [`NexusRuntime.__init__`](../src/hic_svnt_nexus/core/runtime.py#L138) |
| **C6** | Fixed until a restart | [`_create_llm_router`](../src/hic_svnt_nexus/core/runtime.py#L627), [`_create_provider`](../src/hic_svnt_nexus/core/runtime.py#L637), [`_generation_policy`](../src/hic_svnt_nexus/core/runtime.py#L701), [`_voice_policy`](../src/hic_svnt_nexus/core/runtime.py#L737) |
| **C7** | Replaceable | [`NexusRuntime.prepare_answers`](../src/hic_svnt_nexus/core/runtime.py#L331), [`create_tuning`](../src/hic_svnt_nexus/core/speech.py#L118), [`DiagnosticStore.configure`](../src/hic_svnt_nexus/observability/diagnostics.py#L312) |
| **C8** | Reload | [`SettingsAdministration._reload`](../src/hic_svnt_nexus/core/administration.py#L316), [`_with_reloadable`](../src/hic_svnt_nexus/core/administration.py#L672) |

**MCP servers are apart from this.** [`McpAdministration`](../src/hic_svnt_nexus/core/mcp_administration.py#L225) reads and writes `mcp.toml`, with its own version and activation, and only `nexus serve` creates one. It shares nothing with `SettingsAdministration` but the safe writing of a file, in [`config_files.py`](../src/hic_svnt_nexus/core/config_files.py). It decides whether a server may be contacted. **[`McpServers`](../src/hic_svnt_nexus/integrations/mcp/servers.py) is the one way to their tools,** for the page, the Lab and the agent. It needs no model and no engine; see [Milestone 08](specifications/milestone-08-agentic-execution.md#one-capability-for-tools). The reasons are in [ADR 0015](adr/0015-mcp-server-configuration-and-credential-boundaries.md).

**Three policies with similar names:**

| Policy | Decides | Applied in |
| --- | --- | --- |
| `GenerationPolicy` | Prompt and limits when the model answers a **conversation** | [`build_request`](../src/hic_svnt_nexus/harness/generation.py#L81) |
| `LanguagePolicy` | In which **language a skill** answers | [`chosen = policy.resolve(self._choose)`](../src/hic_svnt_nexus/harness/engine.py#L300) |
| `VoicePolicy` | Which **voice** speaks the answer of a skill | [`VoicePipeline._select_voice`](../src/hic_svnt_nexus/voice/pipeline.py#L584) |

**What the evaluation changes (C4):**

- **`LLMRouter` is turned on,** although it is off by default. Inference is on too.
- Devices, voice, voices of skills and LangSmith are off.
- Its records go to a temporary folder, with room for all of them.

**Each result file says so,** with a reason for every setting: [`describe_configuration`](../scripts/translation_evaluation.py#L239) compares the settings before and after with [`list_overrides`](../scripts/evaluation_settings.py#L65). A change without a reason in [`REASONS`](../scripts/translation_evaluation.py#L199) ends the evaluation before it asks anything. Private values are withheld. See the [guide](../evals/README.md#the-configuration-in-a-result).

### Errors, cancellation and completion

```mermaid
stateDiagram-v2
    state "Conversation claimed" as claimed
    state "Turn committed" as committed

    [*] --> refused: invalid, unknown or busy
    [*] --> claimed: accepted
    claimed --> failed: RunFailure or a defect
    claimed --> cancelled: the task of the caller is cancelled
    claimed --> committed: lease.commit()
    committed --> completed: no await in between
    failed --> [*]: conversation unchanged
    cancelled --> [*]: conversation unchanged, no last event
    completed --> [*]: the turn stays, even if nobody receives it
    refused --> [*]: no run
```

| Boundary | Rule | Source |
| --- | --- | --- |
| **Admission** | Before it, there is no run, only a refusal | [`AgentEngine._admit`](../src/hic_svnt_nexus/harness/engine.py#L252) |
| **Limit of a step** | Routing and a skill each have `assistant.step_timeout`. Errors inside become codes | [`AgentEngine._limit`](../src/hic_svnt_nexus/harness/engine.py#L434) |
| **Limit of a conversation call** | Only the limits of the provider. A second one could not tell a slow model from a slow client | [`ModelCall.events`](../src/hic_svnt_nexus/harness/generation.py#L182), [`OllamaProvider.stream`](../src/hic_svnt_nexus/inference/llm/ollama.py#L105) |
| **Completion** | From the commit to the last event, nothing waits. So a run is either not committed, or completed | [`harness/engine.py:345-349`](../src/hic_svnt_nexus/harness/engine.py#L345-L349) |
| **Failure** | A known cause has a code. A defect becomes `internal_error`, and its details stay in the log | [`harness/engine.py:350-357`](../src/hic_svnt_nexus/harness/engine.py#L350-L357) |
| **Cancellation** | A cancellation of the run is never swallowed. It leaves through every `finally`, and the record is made there | [`harness/engine.py:239-243`](../src/hic_svnt_nexus/harness/engine.py#L239-L243) |

| Who cancels | How it reaches the run |
| --- | --- |
| Stop button, or a closed page | The connection ends, and the server cancels the task that sends the answer |
| A browser that does not read | [`LimitedStreamingResponse.stream_response`](../src/hic_svnt_nexus/backend/streaming.py#L38) |
| A new wake word, or a lost connection | [`VoicePipeline._serve`](../src/hic_svnt_nexus/voice/pipeline.py#L400) |
| 25 s after the last speech without a reply | [`limit = asyncio.timeout(heard.last_speech_at + _DEADLINE - time.monotonic())`](../src/hic_svnt_nexus/voice/pipeline.py#L539) |
| The end of Nexus | [`VoicePipeline.stop`](../src/hic_svnt_nexus/voice/pipeline.py#L437); Uvicorn gives open requests 5 s |

**`completed` means that the turn is part of the conversation.** It does not mean that somebody has read or heard the answer. The codes of all failures are in [execution](components/execution.md#how-a-run-ends).

---

## How a skill is found

The engine asks one `Router`. It gets a skill call, or a reason why there is none: `no_match`, `unsupported`, `uncertain`, `ambiguous` or `failed`. The runtime provides a `CompositeRouter`, which asks several routers in order and is a `Router` itself. **Phrases come first.** If `routing.llm` is turned on, which it is not by default, a model is asked next. It chooses among the skills that declare their arguments, and code checks its answer. The rules are in [ADR 0010](adr/0010-composable-routing.md) and [ADR 0012](adr/0012-model-assisted-routing.md).

This is a closer look at H8 to H12. *The three diagrams below show `routing.llm` turned on. `TranslationSkill` was added without a change of `LLMRouter` or `AgentEngine`: [how that was possible](specifications/milestone-06-llm-router-design.md#11-how-translationskill-was-added).*

### Inside LLMRouter

**The prompt and the schema are built once, when Nexus starts.** A request adds only the user's words and the room for the answer. Routing ends with a `RouteDecision`; the engine executes.

```mermaid
flowchart TB
    subgraph startup["Startup, once: core/runtime.py"]
        policy["ROUTING: RoutingPolicy<br/>core/prompts.py<br/>instruction, languages, labels without a skill"]
        datetime["DateTimeSkill<br/>name, description, arguments"]
        translation["TranslationSkill<br/>name, description, arguments"]
        registry["SkillRegistry<br/>skills/registry.py"]
        create["_create_llm_router()<br/>keeps each DescribedSkill,<br/>sets the configured timeout"]
        build["RoutingPrompt.build()<br/>harness/routing_prompt.py<br/>checks names, labels and choices"]
        prompt["RoutingPrompt<br/>system, schema, identity, skills"]
        datetime --> registry
        translation --> registry
        registry --> create
        policy --> create
        create -->|"skills and policy, through LLMRouter()"| build
        build --> prompt
    end

    subgraph request["Routing, for each request: LLMRouter.route()"]
        context["RunContext<br/>text, language, run_id"]
        render["_build_request()"]
        inference["InferenceRequest<br/>messages, options, answer_schema"]
        modelcall["ModelCall<br/>harness/generation.py<br/>call_id, stream checks, record"]
        adapter["OllamaProvider.stream()<br/>inference/llm/ollama.py<br/>adds model, num_ctx, think"]
        service[("Ollama<br/>POST /api/chat")]
        read["_read()<br/>JSON, fields, label, language,<br/>argument values, copied text"]
        decision["RouteDecision<br/>SkillCall, or a reason for none"]
        context -->|"text"| render
        render --> inference --> modelcall
        modelcall -->|"InferenceProvider"| adapter
        adapter <--> service
        adapter -->|"InferenceEvents"| modelcall
        modelcall -->|"complete raw answer"| read
        modelcall -->|"RunFailure or timeout: failed"| decision
        read --> decision
        context -->|"text, to check copies"| read
    end

    subgraph execution["Execution, not routing: harness/engine.py"]
        engine["AgentEngine<br/>acts on the decision"]
        execute["Skill.execute(arguments, context)"]
        engine -->|"SkillCall: looked up by name in SkillRegistry"| execute
    end

    prompt -->|"system, schema"| render
    prompt -->|"skills: what was offered"| read
    decision -->|"through CompositeRouter"| engine
```

| Part | Source |
| --- | --- |
| Policy and labels | [`ROUTING`](../src/hic_svnt_nexus/core/prompts.py#L53), [`RoutingPolicy`](../src/hic_svnt_nexus/harness/routing_prompt.py#L29) |
| Skills that can be offered | [`DescribedSkill`](../src/hic_svnt_nexus/harness/skill.py#L85), chosen by [`_create_llm_router`](../src/hic_svnt_nexus/core/runtime.py#L627) |
| Prompt and schema | [`RoutingPrompt.build`](../src/hic_svnt_nexus/harness/routing_prompt.py#L55) |
| Routing of one request | [`LLMRouter.route`](../src/hic_svnt_nexus/harness/llm_router.py#L71) → [`LLMRouter._build_request`](../src/hic_svnt_nexus/harness/llm_router.py#L118) → [`ModelCall.events`](../src/hic_svnt_nexus/harness/generation.py#L182) → [`LLMRouter._read`](../src/hic_svnt_nexus/harness/llm_router.py#L129) |
| Request to the service | [`OllamaProvider.stream`](../src/hic_svnt_nexus/inference/llm/ollama.py#L105) |

- **`LLMRouter` knows no skill by name.** It gets `DescribedSkill`s, and checks an answer against `RoutingPrompt.skills`, which is exactly what the model was offered. `RoutingPolicy` gives the check the other labels and the languages.
- **The adapter is created at startup too,** and shared with the conversation. Only its `stream()` runs for each request.
- **The words of the prompt,** the schema and all checks are in the [design of LLMRouter](specifications/milestone-06-llm-router-design.md#3-the-request).

### One request, from routing to execution

```mermaid
sequenceDiagram
    autonumber
    participant E as AgentEngine
    participant C as CompositeRouter
    participant P as PhraseRouter
    participant L as LLMRouter
    participant M as ModelCall
    participant O as OllamaProvider
    participant S as Skill

    Note over E: open_run() has claimed the conversation and made the run_id
    Note over E,O: ROUTING decides and executes nothing
    E->>C: route(RunContext), within step_timeout
    C->>P: route(RunContext)
    alt a phrase matches the whole request
        P-->>C: RouteDecision(SkillCall)
        Note over C: stopped_selected, no model is asked
    else no phrase matches
        P-->>C: RouteDecision(no_match)
        Note over C: continued_no_match
        C->>L: route(RunContext)
        L->>L: _build_request(text)
        L->>M: ModelCall(...), which makes the call_id
        L->>M: events(), within routing.llm.timeout
        M->>O: stream(InferenceRequest)
        alt a complete answer arrives in time
            O-->>M: InferenceStarted
            Note over O: POST /api/chat
            loop each piece of the answer
                O-->>M: TextDelta
            end
            O-->>M: InferenceFinished
            M-->>L: raw answer
            L->>L: _read(): validates it
        else at any point: error, time limit, empty or truncated answer
            M-->>L: RunFailure, or cancelled by the limit
            Note over L: failed, with a RouteReason
        end
        L-->>C: RouteDecision
    end
    C-->>E: RouteDecision with a RouteAttempt for each router asked

    Note over E,S: EXECUTION acts on the decision
    alt SkillCall
        E->>E: language policy, then SkillRegistry.get(name)
        E->>S: execute(arguments, RunContext)
        opt the skill needs a model, such as TranslationSkill
            S->>M: context.model.generate(SkillPrompt), at most once
            M->>O: stream(InferenceRequest)
            O-->>M: InferenceEvents
            M-->>S: complete answer
        end
        S-->>E: SkillResult
    else no_match, uncertain or ambiguous
        E->>M: a new ModelCall for the conversation
        M->>O: stream(InferenceRequest)
        O-->>M: InferenceEvents
        M-->>E: answer
    else unsupported
        Note over E: fixed sentence, no model
    else failed
        Note over E: RunFailed(routing_failed), nothing is stored in the conversation
    end
```

| Message | Source |
| --- | --- |
| The chain asks each router, and decides whether to go on | [`CompositeRouter.route`](../src/hic_svnt_nexus/harness/router.py#L168), [`RouteStep`](../src/hic_svnt_nexus/harness/router.py#L142) |
| Phrases | [`PhraseRouter.route`](../src/hic_svnt_nexus/harness/router.py#L133) |
| Limit of the router, `routing.llm.timeout` | [`limit = asyncio.timeout(self._policy.timeout)`](../src/hic_svnt_nexus/harness/llm_router.py#L82) |
| The engine acts on the decision | [`AgentEngine._execute`](../src/hic_svnt_nexus/harness/engine.py#L272) |
| The one call of a skill | [`SkillModelAccess.generate`](../src/hic_svnt_nexus/harness/generation.py#L327) |

- **`DateTimeSkill` asks no model. `TranslationSkill` makes one `ModelCall` of its own,** through `context.model`, and none for a language that it does not support. The language policy cannot change its target: only `automatic` is accepted for it, and its result names the language of the answer.
- **Doubt stops the chain.** `uncertain`, `ambiguous` and `failed` of `LLMRouter` are `stopped_by_policy`, because its `RouteStep` passes nothing on. Its `no_match` is `chain_ended`.
- **Without `routing.llm`,** the chain has only the phrases, and a `no_match` goes to the conversation at once. Without inference, it gets the fixed sentence.
- **Two failures are not in the diagram.** A cancelled run leaves no decision. A defect in a router ends the run as `internal_error`, and not as `routing_failed`.

### What the records say about it

Two levels, joined by two identifiers. **`run_id` names the request, and `call_id` one question to a model.** The left side never holds what was said; the right side does, and is [off by default](adr/0013-inference-observability-and-diagnostics.md#two-levels).

```mermaid
flowchart LR
    subgraph records["Observability: made for each run, no conversation text"]
        run["RunRecord<br/>run_id<br/>route_outcome"]
        attempt["RouteAttempt<br/>router, outcome, then,<br/>offered, reason"]
        routing["ModelCallRecord<br/>call_id, purpose routing<br/>prompt, answer_schema"]
        answer["ModelCallRecord<br/>call_id, purpose conversation or skill"]
        run -->|"route_attempts: one for each router asked"| attempt
        attempt -->|"model_call: 0 or 1, none for phrases"| routing
        run -->|"interrupted_route_calls: only if routing never returned"| routing
        run -->|"model_call: 0 or 1"| answer
    end

    subgraph content["Diagnostics: only if inference_diagnostics is on, local only"]
        inspected["InspectedCall<br/>run_id, record with call_id"]
        submitted["submitted<br/>request body as sent"]
        raw["answer<br/>raw response, before validation"]
        validated["InspectedDecision<br/>run_id, call_id<br/>outcome, reason, SkillCall, declared"]
        inspected --> submitted
        inspected --> raw
        inspected ---|"same call_id, only for routing that returned"| validated
    end

    routing ---|"call_id"| inspected
    answer ---|"call_id"| inspected
    run ---|"run_id"| inspected
```

| | Made by | When |
|---|---|---|
| `run_id` | [`AgentEngine.open_run`](../src/hic_svnt_nexus/harness/engine.py#L214) | The request was accepted |
| `call_id` | [`ModelCall`](../src/hic_svnt_nexus/harness/generation.py#L119) | Before the service is contacted, so a failed call has one too |
| [`RouteAttempt`](../src/hic_svnt_nexus/harness/router.py#L70) | `CompositeRouter` | A router returned. **It has no identifier:** its place in `route_attempts` is the order |
| [`InspectedCall`](../src/hic_svnt_nexus/harness/inspection.py#L22) | `ModelCall` | The call ended, however it ended |
| [`InspectedDecision`](../src/hic_svnt_nexus/harness/inspection.py#L44) | `LLMRouter` | The answer was validated, or the call failed |

- **An attempt has the outcome, and neither the chosen skill nor its arguments.** The executed skill is in `RunRecord.skill`. The arguments are only in `InspectedDecision`, and only if the answer was accepted.
- **After a timeout of the router,** the attempt and the decision say `timeout`, and the inspected call says `cancelled`, because that is all the call noticed.
- **A voice turn has a record of its own,** [`VoiceTurnRecord`](../src/hic_svnt_nexus/voice/models.py#L57). It names its run with `run_id`. The record of the run does not name the turn. **From the request to its turn:** `GET /api/voice/turns?run=<run_id>` finds it, without what was said, if voice turns are stored.
- **Where records go:** [`NexusRuntime._observe`](../src/hic_svnt_nexus/core/runtime.py#L440) gives them to the file ([`JsonlWriter`](../src/hic_svnt_nexus/observability/jsonl.py#L355)), to LangSmith ([`LangSmithExporter`](../src/hic_svnt_nexus/observability/langsmith.py#L28)) and to the log ([`log_record`](../src/hic_svnt_nexus/observability/log.py#L23)). The Activity page reads the file through [`ActivityLog`](../src/hic_svnt_nexus/observability/activity.py#L653), with every model call and tool call of a run. Lists of calls that are null are not recorded, and empty ones mean that there were none. Inspected calls and decisions go to [`DiagnosticStore`](../src/hic_svnt_nexus/observability/diagnostics.py#L247) only.
- **Cost and credits are added when the record is written,** and the harness calculates neither: the writer of the file prices each model call by its profile ([`describe_cost`](../src/hic_svnt_nexus/observability/costs.py), [ADR 0018](adr/0018-cost-of-model-calls.md)), and a tool call keeps the [credits that were configured](specifications/milestone-09-usage-and-cost.md#part-3-usage-of-external-tools-r7) when it began. LangSmith gets neither.
- **To read both together:** `GET /api/inference/runs/{run_id}` returns the stored calls and decisions of a run, and the Activity page finds the right ones by `call_id`. It can also [copy the listed requests](adr/0013-inference-observability-and-diagnostics.md#copying-the-listed-requests), with or without that content.

### How a request is shown

The page derives everything from these records. **It asks for nothing that was said,** unless somebody clicks *Inspect* or a copy that says so.

| View | Derived by | Drawn by |
|---|---|---|
| *Diagnostics* | | [`renderDetail`](../frontend/js/activity/detail.js) |
| *Execution*: what happened | [`traceRequest`, `traceTurn`](../frontend/js/activity/trace.js) | [execution.js](../frontend/js/activity/execution.js) |
| *Performance*: where the time went | [`measure`](../frontend/js/activity/timing.js) | [performance.js](../frontend/js/activity/performance.js) |

- **The voice turn of a request** is looked for by [`createTurnLookup`](../frontend/js/activity/turn-lookup.js) with `run`, only if its language came from speech recognition, or if its record is too old to say. *Find run* uses `run_prefix`, which is a filter and takes the beginning of an identifier ([run-search.js](../frontend/js/activity/run-search.js)).
- **For a voice request, two parts can judge differently.** The harness may complete an answer that the voice pipeline then refuses as too long. The view shows both.

## How a prompt reaches a model

| Stage | Where |
| --- | --- |
| **Definition:** texts without a request | The files in [prompts/](../src/hic_svnt_nexus/prompts/README.md), put together by [core/prompts.py](../src/hic_svnt_nexus/core/prompts.py) and the `prompt.py` of each skill |
| **Rendered prompt:** messages, options and schema for one request | [`build_request`](../src/hic_svnt_nexus/harness/generation.py#L81) for a conversation, [routing_prompt.py](../src/hic_svnt_nexus/harness/routing_prompt.py) with `LLMRouter` for routing, the skill for a skill |
| **Provider request:** what is really sent | The adapter in `inference/llm/` |

Every call goes through `ModelCall`, whoever asks, and so has the same record. If somebody has turned on inference diagnostics, it also hands over the submitted body and the raw answer, which stay on this computer: see [ADR 0013](adr/0013-inference-observability-and-diagnostics.md). The [design](specifications/milestone-06-prompt-design.md#15-definition-rendered-prompt-provider-request) has the rules for a new prompt.

---

## Who owns what

| Responsibility | Owner | Code |
| --- | --- | --- |
| HTTP, streaming to the browser | Text pipeline | `backend/` |
| Wyoming, microphone, speaker | Voice pipeline | `devices/`, `voice/` |
| Listening, speech recognition, acceptance of what was recognized, speech synthesis | Voice pipeline | `voice/`, adapters in `inference/stt`, `inference/tts` |
| Execution of a run, its limits and cancellation | Harness | [`harness/engine.py`](../src/hic_svnt_nexus/harness/engine.py) |
| Routing: choosing a skill, or saying why there is none | Harness, with the chain of routers from the runtime | [`harness/router.py`](../src/hic_svnt_nexus/harness/router.py) |
| The language in which a skill answers | Harness, with the policy from the runtime | [`harness/policies.py`](../src/hic_svnt_nexus/harness/policies.py) |
| The voice that speaks an answer | Voice pipeline, with the policy from the runtime | [`voice/policies.py`](../src/hic_svnt_nexus/voice/policies.py) |
| Skills | Harness contract | [`harness/skill.py`](../src/hic_svnt_nexus/harness/skill.py), implemented in `skills/` |
| Model calls | Harness contract | [`harness/inference.py`](../src/hic_svnt_nexus/harness/inference.py), implemented in `inference/llm/` |
| Access of a skill to the model, once for each run | Harness | [`harness/prompts.py`](../src/hic_svnt_nexus/harness/prompts.py), [`harness/generation.py`](../src/hic_svnt_nexus/harness/generation.py) |
| The texts of prompts | One package, which decides nothing | `prompts/` |
| Which texts belong together, their order and values | Runtime for chat, voice and routing; each skill for its own | [`core/prompts.py`](../src/hic_svnt_nexus/core/prompts.py), `skills/*/prompt.py` |
| Conversation history | Harness contract | [`harness/context.py`](../src/hic_svnt_nexus/harness/context.py), implemented in `memory/` |
| Which process may use the stored data of a checkout | Workspace, claimed by `nexus serve` before the runtime exists: [ADR 0017](adr/0017-workspaces-and-ownership-of-stored-data.md) | [`core/workspace.py`](../src/hic_svnt_nexus/core/workspace.py) |
| Creating, connecting and stopping all of these | Runtime | [`core/runtime.py`](../src/hic_svnt_nexus/core/runtime.py) |

"Harness contract" means that the harness defines the interface and calls it. The implementation is outside, so that the harness remains a package that imports only itself and the standard library.

## How this is enforced

[`tests/unit/test_boundaries.py`](../tests/unit/test_boundaries.py) fails if

- the harness imports anything but itself and the standard library;
- the provider contract imports anything of the harness but the tool contract;
- a pipeline imports a skill, a model provider, or the parts of the harness that route and call them;
- the engine knows any particular router, or anything but the runtime chooses the routers;
- anything but the runtime and the voice pipeline imports the engine. The runtime creates it; the voice pipeline is given one.
