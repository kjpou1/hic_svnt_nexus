# Nexus execution flow: two pipelines, one harness

**Date:** 2026-12-31, first version 2026-12-29  
**Describes:** the source code after checkpoint 07.2 of Milestone 07. Its references were checked again at the closure, at `fd6b0a6`. **It is not updated for Milestone 08:** links to lines and [Not implemented](#not-implemented) describe the code of that time. Tools and the loop are in the [architecture](../architecture.md#3-inside-the-harness) and in [ADR 0016](../adr/0016-tool-calls-and-bounded-agentic-execution.md).  
**Kind of evidence:** reading the code. The excerpts were copied from the files by a script, and only their indentation was adapted. What was also executed is listed in [How this was checked](#how-this-was-checked).

**Use the [architecture](../architecture.md) as a map, and this document as the walk.** The map has the diagrams, and names the code behind each box. Here, two requests are followed step by step.

This is a walkthrough of what is built. Plans appear only in [Not implemented](#not-implemented).

> **The short answer.** There is one harness implementation, and `NexusRuntime` creates two configured engine objects from it. The voice pipeline is a class, `VoicePipeline`. The text pipeline is real and easy to find, but it is a small FastAPI route module and not a class. That difference is justified today; [section 6](#6-are-both-pipelines-identifiable) explains why, and what would change it.

**Contents:** [Overview](#overview) · [1. Initialization](#1-runtime-initialization) · [2. Text pipeline](#2-text-pipeline) · [3. Voice pipeline](#3-voice-pipeline) · [4. Inside the harness](#4-shared-harness-execution) · [5. Concurrency](#5-concurrency-and-asynchronous-execution) · [6. Are both pipelines identifiable?](#6-are-both-pipelines-identifiable) · [Not implemented](#not-implemented)

**Words used for ownership:**

| Word | Meaning |
| --- | --- |
| **Runtime** | Creates, connects and stops everything: `core/runtime.py` |
| **Pipeline** | Brings a request in and delivers the answer |
| **Harness** | Decides and executes: `harness/` |
| **Adapter** | Implements a contract for one service, device or library |

## Overview

### Text

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant JS as Browser (chat.js, conversation.js)
    participant API as Text pipeline (routes/conversations.py)
    participant E as AgentEngine for text
    participant S as InMemoryConversationStore
    participant R as CompositeRouter
    participant X as Skill or OllamaProvider

    User->>JS: submits a message
    opt first message of a chat
        JS->>API: POST /api/conversations
        API->>S: create()
        S-->>JS: conversation ID
    end
    JS->>API: POST /api/conversations/{id}/messages
    API->>E: open_run(RunRequest)
    E->>S: claim(conversation ID)
    S-->>E: lease with the history
    E-->>JS: run_started
    E->>R: route(RunContext)
    Note over R: phrases first, then LLMRouter if it is enabled
    alt a skill was chosen
        R-->>E: RouteDecision(SkillCall)
        E-->>JS: skill_started
        E->>X: execute(arguments, context)
        opt a skill such as translation
            Note over X: asks the model once
        end
        X-->>E: SkillResult
        E-->>JS: skill_finished
    else no_match, uncertain or ambiguous
        R-->>E: RouteDecision with this reason
        E->>X: stream(InferenceRequest)
        X-->>E: InferenceStarted
        E-->>JS: model_started
        loop each piece of text
            X-->>E: TextDelta
            E-->>JS: answer_delta
        end
        X-->>E: InferenceFinished
    else unsupported
        R-->>E: RouteDecision(unsupported)
        Note over E: fixed sentence, no model
    end
    E->>S: lease.commit(Turn), then lease.release()
    E-->>JS: run_completed
    JS->>User: shows the final answer
```

Every event on its way to the browser passes through the route, which writes it as one line of JSON.

### Voice

```mermaid
sequenceDiagram
    autonumber
    participant D as Donkey
    participant W as WyomingSession and VoiceLink
    participant V as VoicePipeline
    participant L as listen() with WebRtcDetector
    participant T as WhisperTranscriber
    participant E as AgentEngine for voice
    participant Q as QwenSynthesizer

    D->>W: run-pipeline (wake word)
    W->>V: accept(VoiceRequest)
    Note over V: the worker of this device starts one task for the turn
    loop until speech has ended
        D->>W: audio-chunk
        W->>L: request.audio()
    end
    L-->>V: Heard (recording, times)
    V->>W: stop_listening()
    W->>D: transcript (always empty)
    V->>T: transcribe(recording)
    T-->>V: Transcript (text, language, probabilities)
    alt no words, uncertain language or language not configured
        V->>W: play(failure tone) or end_quietly()
        W->>D: tone or a quiet end
        Note over V,E: the harness is never called
    else accepted
        V->>E: open_run(RunRequest with language)
        E-->>V: RunStarted, other events, RunCompleted or RunFailed
        V->>Q: synthesize(text, language)
        Q-->>V: the whole reply as audio
        V->>W: play(audio)
        W->>D: audio-start, audio-chunks, audio-stop
        D-->>W: played
        W-->>V: PLAYED, CUT or UNCONFIRMED
    end
    V->>V: report the VoiceTurnRecord
```

## 1. Runtime initialization

### 1.1 Command line

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Runtime | [`main`](../../src/hic_svnt_nexus/__main__.py#L40), [`_serve`](../../src/hic_svnt_nexus/__main__.py#L86) | shell → `create_app()` → `uvicorn.run()` | arguments → a running process |

`nexus` is defined in `pyproject.toml` as `hic_svnt_nexus.__main__:main`. The settings are loaded and checked first. An invalid configuration ends the program before a server exists.

[`__main__.py:118-131`](../../src/hic_svnt_nexus/__main__.py#L118-L131)

```python
    app = create_app(settings, DEFAULT_ENV_FILE, source, workspace)
except (ConfigurationError, InferenceActivationError, VoiceActivationError) as err:
    parser.error(str(err))
# One process owns the runtime, so that each device has a single connection.
# Access logs are off because the frontend polls continuously.
uvicorn.run(
    app,
    host=settings.backend.host,
    port=settings.backend.port,
    workers=1,
    access_log=False,
    # Do not let an unfinished conversation request delay shutdown for long.
    timeout_graceful_shutdown=5,
)
```

`workers=1` matters: one process owns the runtime, so each device has one connection and there is one conversation store.

### 1.2 The FastAPI application

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Runtime, then backend | `create_app()` | `_serve()` → `NexusRuntime()` | `Settings` → `FastAPI` |

[`backend/app.py:58-63`](../../src/hic_svnt_nexus/backend/app.py#L58-L63), [`backend/app.py:76`](../../src/hic_svnt_nexus/backend/app.py#L76)

```python
runtime = NexusRuntime(settings, env_file, workspace)
app = FastAPI(
    title=settings.app_name, version=settings.app_version, lifespan=runtime_lifespan(runtime)
)
app.state.runtime = runtime
app.state.administration = SettingsAdministration(source, runtime) if source else None
# ...
app.include_router(conversations.router, prefix="/api")
```

The runtime is **created before** the application and stored in `app.state.runtime`. Routes find it there with `get_runtime()` ([`backend/dependencies.py:14-16`](../../src/hic_svnt_nexus/backend/dependencies.py#L14-L16)).

### 1.3 Shared parts

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Runtime | `NexusRuntime.__init__()` | `create_app()` → constructors | `Settings` → connected objects, nothing started |

One HTTP client is created for all inference and speech services, then the adapters:

[`core/runtime.py:140-142`](../../src/hic_svnt_nexus/core/runtime.py#L161-L163), [`core/runtime.py:147-154`](../../src/hic_svnt_nexus/core/runtime.py#L168-L175)

```python
profile = _check_inference(settings) if settings.inference.enabled else None
_check_routing(settings)
voices = check_voice(settings)
# ...
if profile is not None or settings.voice.stt or settings.voice.tts:
    # Shared by all exchanges, so it is closed only when the runtime stops.
    self._inference_client = create_inference_client()
    if profile is not None:
        provider = _create_provider(self._inference_client, profile)
    self.speech_to_text, self.text_to_speech = create_speech_services(
        self._inference_client, settings, voices
    )
```

Then the parts of the harness:

[`core/runtime.py:138`](../../src/hic_svnt_nexus/core/runtime.py#L152), [`core/runtime.py:158-160`](../../src/hic_svnt_nexus/core/runtime.py#L179-L181)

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
```

Then the chain of routers. **The order of this list is the order in which they are asked:**

[`core/runtime.py:118-123`](../../src/hic_svnt_nexus/core/runtime.py#L121-L126)

```python
# In this order. A new way of routing is added here, and nowhere in the harness.
routes = [RouteStep("phrases", PhraseRouter(PHRASES))]
if settings.routing.llm.enabled:
    assert provider is not None  # Checked above.
    # The provider of the conversation, so that both share its limit.
    routes.append(RouteStep("llm", _create_llm_router(settings, provider, self.skills)))
```

`_create_llm_router()` gives the second router the **same provider** as the conversation, and every registered skill that describes its arguments: [`_create_llm_router`](../../src/hic_svnt_nexus/core/runtime.py#L574). It is off by default.

### 1.4 The two engines

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Runtime | `NexusRuntime.__init__()` | runtime → `AgentEngine()`, twice | shared parts and one policy → `AgentEngine` |

This is the most important excerpt of the document. `partial` fixes everything that both engines share, so each call can differ **only** in the policy:

[`core/runtime.py:136-149`](../../src/hic_svnt_nexus/core/runtime.py#L150-L170)

```python
# An engine has no state of its own, so all others share these parts.
create_engine = partial(
    AgentEngine,
    CompositeRouter(routes),
    self.skills,
    self.conversations,
    step_timeout=assistant.step_timeout,
    max_text_length=assistant.max_message_length,
    provider=provider,
    observer=self._observe,
    inspection=self.diagnostics.begin_run,
    language_policies=lambda skill: self._language_policies.get(skill, LanguagePolicy()),
)
self.text_engine = create_engine(generation=_generation_policy(settings.inference))
```

`CompositeRouter(routes)` is evaluated once, when `partial` is built, and the other parts exist already. Both engines therefore get the same objects, and not equal copies.

The second engine is created directly in the constructor call of the voice pipeline:

[`core/runtime.py:211-228`](../../src/hic_svnt_nexus/core/runtime.py#L243-L260)

```python
self._voice: VoicePipeline | None = None
if settings.voice.enabled:
    # Checked above.
    assert self.tuning.create_detector and self.speech_to_text and self.text_to_speech
    self._voice = VoicePipeline(
        [device.id for device in settings.devices],
        lambda: self.tuning,
        self.speech_to_text,
        self.text_to_speech,
        create_engine(generation=_voice_policy(settings.inference)),
        self.conversations.create,
        self._observe_voice_turn,
        # The only places that get what was said.
        (self.voice_trace, self.diagnostics),
        lambda skill: self._voice_policies.get(skill, VoicePolicy()),
    )
```

**Without `voice.enabled` there is only one engine,** because the second one is created inside this `if`.

The policies:

[`core/runtime.py:585-616`](../../src/hic_svnt_nexus/core/runtime.py#L640-L674)

```python
def _generation_policy(inference: InferenceConfig) -> GenerationPolicy:
    prompt = inference.system_prompt
    return GenerationPolicy(
        prompt,
        inference.max_output_tokens,
        inference.max_history_characters,
        prompt_name="conversation.chat" if prompt == CHAT else "conversation.custom",
    )


def _voice_policy(inference: InferenceConfig) -> GenerationPolicy:
    return replace(_VOICE_GENERATION, max_history_characters=inference.max_history_characters)
```

| Field of `GenerationPolicy` | Text | Voice |
| --- | --- | --- |
| `system_prompt` | `inference.system_prompt` from the settings, by default [`CHAT`](../../src/hic_svnt_nexus/core/prompts.py#L21) | Fixed: [`_VOICE_GENERATION`](../../src/hic_svnt_nexus/core/runtime.py#L92), with the text from [`VOICE`](../../src/hic_svnt_nexus/core/prompts.py#L31) |
| `max_output_tokens` | From the settings, 1024 by default | 80 |
| `max_history_characters` | From the settings | The same setting |
| `language_instructions` | None | English, Italian, Spanish: [`VOICE_LANGUAGES`](../../src/hic_svnt_nexus/core/prompts.py#L34) |
| `prompt_name`, for the records | `conversation.chat`, or `conversation.custom` | `conversation.voice` |

**Everything else about both engines is the same,** also the policies for the language of a skill, the observer and the inspection.

### 1.5 How each pipeline gets its engine

| | How | Where |
| --- | --- | --- |
| **Voice** | Injected: a constructor argument | [`VoicePipeline.__init__`](../../src/hic_svnt_nexus/voice/pipeline.py#L289) |
| **Text** | Looked up: the route receives the whole runtime and reads `runtime.text_engine` | [`open_run`](../../src/hic_svnt_nexus/backend/routes/conversations.py#L41) |

### 1.6 Devices

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Runtime, then device adapter | `DeviceManager.__init__()` | runtime → `WyomingSession()` for each device | configurations and `accept` → sessions |

[`core/runtime.py:229-234`](../../src/hic_svnt_nexus/core/runtime.py#L261-L266)

```python
self.devices = DeviceManager(
    settings.devices,
    self.events,
    self._supervisor,
    self._voice.accept if self._voice else None,
)
```

The method `VoicePipeline.accept` is passed as a plain function. The device code therefore does not know the voice pipeline; it knows only the type `VoiceRequestHandler` ([`devices/base.py:195-196`](../../src/hic_svnt_nexus/devices/base.py#L195-L196)).

### 1.7 Start and stop

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Runtime | `runtime_lifespan()`, `NexusRuntime.__aenter__()`, `.start()`, `.stop()` | Uvicorn → lifespan → runtime | none → running tasks |

[`backend/lifespan.py:16-19`](../../src/hic_svnt_nexus/backend/lifespan.py#L16-L19)

```python
@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    async with runtime:
        yield
```

The runtime does the rest itself, for the server as for a program:

[`core/runtime.py:272-284`](../../src/hic_svnt_nexus/core/runtime.py#L306-L318)

```python
# Outside the cleanup, which would otherwise stop a runtime that is already in use.
self._check_can_start()
try:
    await self.start()
except BaseException:
    # Python does not call ``__aexit__`` in this case.
    try:
        await self.stop()
    except Exception:
        # The error of the start says more, so it is the one that is raised.
        _LOGGER.exception("The cleanup after a failed start failed")
    raise
return self
```

At the end of the block, `__aexit__()` calls `stop()`. Why the check stands before the `try`: [ADR 0014](../adr/0014-execution-entry-points-and-runtime-lifecycle.md#decision-2-the-runtime-is-an-async-context-manager).

`start()` begins the background work. For voice, that is one supervised worker for each device:

[`core/runtime.py:308-320`](../../src/hic_svnt_nexus/core/runtime.py#L342-L354)

```python
for writer in self._record_writers:
    writer.start()
self.diagnostics.start()
self._supervisor.start("event-log", self._log_events)
self._supervisor.start("device-history", self._keep_events)
if self.text_to_speech is not None:
    self._supervisor.start("speech-capabilities", self._prepare_synthesis)
if self._voice is not None:
    for device in self.settings.devices:
        self._supervisor.start(f"voice:{device.id}", partial(self._voice.run, device.id))
    _LOGGER.info("Voice is enabled: speech after a wake word is sent to the services")
    _LOGGER.info("Voice settings: %s", self.tuning.describe())
self.devices.start()
```

`stop()` goes in the opposite direction, and its order is deliberate ([`core/runtime.py:323-354`](../../src/hic_svnt_nexus/core/runtime.py#L357-L392)): voice turns first, while devices are still connected; then the supervised tasks; then the HTTP client; and storage last, so that the turns that were just ended are stored too.

### 1.8 Shared or separate

| Object | How many | Created by | Ends |
| --- | --- | --- | --- |
| `NexusRuntime` | 1 | `create_app()` | With the lifespan |
| `httpx.AsyncClient` | 1, if inference or speech is configured | Runtime | `NexusRuntime.stop()` |
| `OllamaProvider` | 1, **shared by both engines** | Runtime | Has nothing to close |
| `InMemoryConversationStore` | 1, **shared** | Runtime | With the process; nothing is saved |
| `CompositeRouter` with `PhraseRouter` and, if enabled, `LLMRouter` | 1 each, **shared** | Runtime | With the process |
| `SkillRegistry`, `DateTimeSkill`, `TranslationSkill` | 1 each, **shared** | Runtime | With the process |
| `AgentEngine` | **2**, or 1 without voice | Runtime | Has nothing to close |
| `GenerationPolicy` | **2** | Runtime | Immutable |
| `WhisperTranscriber`, `QwenSynthesizer` | 1 each, shared by voice and the Experiment Lab | `create_speech_services()` | Have nothing to close |
| `VoicePipeline` | 0 or 1, for all devices | Runtime | `VoicePipeline.stop()` |
| `WyomingSession` | 1 for each device | `DeviceManager` | Its supervised task |
| Conversation | 1 for each browser chat and each device | The store, on request | Discarded when the store is full |
| Run, lease | 1 for each request | Engine | With the request |
| `ModelCall` | 0 to 2 for each request: one for routing, and one for the conversation or a skill | Engine, `LLMRouter`, `SkillModelAccess` | With the request |

## 2. Text pipeline

### 2.1 The browser submits

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline, browser part | `submit()` | form event → `Conversation.send()` | text → `{kind, text}` |

[`frontend/js/chat/chat.js:190-202`](../../frontend/js/chat/chat.js#L190-L202)

```javascript
async function submit(text) {
  const chat = current;
  if (!text || chat.running) return;
  const controller = new AbortController();
  setInput("");
  if (!chat.item) listChat(chat, text);
  setRunning(chat, controller);
  const exchange = addExchange(chat, text);
  try {
    const outcome = await chat.conversation.send(text, controller.signal, (event) =>
      update(chat, () => addEvent(exchange, event)),
    );
    update(chat, () => showOutcome(exchange, outcome));
```

The `AbortController` is the Stop button. Aborting closes the HTTP request, which cancels the run ([5.5](#55-cancellation)).

### 2.2 The browser owns the conversation ID

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline, browser part | `Conversation.send()` | `submit()` → `createConversation()`, `sendMessage()` | text → events to `onEvent`, then an outcome |

[`frontend/js/chat/conversation.js:46-58`](../../frontend/js/chat/conversation.js#L46-L58)

```javascript
this.#id ??= await createConversation(signal);
submitted = true;
const events = sendMessage(this.#id, text, signal);
for await (const event of validated(events, this.#id)) {
  onEvent(event);
  if (event.type === "run_completed") {
    const { outcome, text: reply } = event.response;
    return { kind: outcome, text: reply };
  }
  if (event.type === "run_failed") {
    return { kind: "failed", text: event.message };
  }
}
```

**The browser decides which conversation a message belongs to.** The backend remembers no "current chat". For voice, the pipeline does this ([3.7](#37-choosing-the-conversation)).

`validated()` ([`frontend/js/chat/events.js:24-46`](../../frontend/js/chat/events.js#L24-L46)) refuses events that are malformed, out of order or from another run.

### 2.3 The request over HTTP

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline, browser part | `sendMessage()` | `Conversation.send()` → `fetch` → `readJsonLines()` | ID, text → async generator of events |

[`frontend/js/shared/api.js:155-164`](../../frontend/js/shared/api.js#L155-L164)

```javascript
export async function* sendMessage(conversationId, text, signal) {
  const path = `/api/conversations/${encodeURIComponent(conversationId)}/messages`;
  const response = await request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
    signal,
  });
  yield* readJsonLines(response.body);
}
```

### 2.4 Creating a conversation

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline | `create_conversation()` | FastAPI → `InMemoryConversationStore.create()` | none → `ConversationResponse` |

[`backend/routes/conversations.py:57-63`](../../src/hic_svnt_nexus/backend/routes/conversations.py#L57-L63)

```python
@router.post("", status_code=201, responses={503: {"description": "All conversations in use"}})
async def create_conversation(runtime: RuntimeDependency) -> ConversationResponse:
    """Start an empty conversation."""
    try:
        return ConversationResponse(id=runtime.conversations.create())
    except ConversationLimitError as err:
        raise HTTPException(503, str(err)) from err
```

### 2.5 The heart of the text pipeline

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline | `open_run()`, a FastAPI dependency | FastAPI → `AgentEngine.open_run()` | ID, `MessageRequest` → `AsyncGenerator[RunEvent]` |

[`backend/routes/conversations.py:41-54`](../../src/hic_svnt_nexus/backend/routes/conversations.py#L41-L54)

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

Three things happen here, and hardly anything else in the text pipeline makes a decision:

1. It **builds the `RunRequest`**. The client is always `"http"`, and no language is given.
2. It **opens the run before the response begins**. So a refusal can still become an HTTP status: 404, 409 or 422.
3. It **keeps the run open until the response has ended**. FastAPI closes such a dependency only after the response was sent.

FastAPI checks the form of the message (`MessageRequest`, a JSON object with only `text`). Whether the text is empty or too long is checked by the harness.

### 2.6 Inside the harness

`runtime.text_engine.open_run()` claims the conversation, routes, executes and stores the turn. This is the same for both pipelines, see [section 4](#4-shared-harness-execution).

### 2.7 Streaming the events

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline | `send_message()`, `_encode()` | FastAPI → `LimitedStreamingResponse` | `AsyncGenerator[RunEvent]` → lines of JSON |

[`backend/routes/conversations.py:75-101`](../../src/hic_svnt_nexus/backend/routes/conversations.py#L75-L101)

```python
async def send_message(
    events: Annotated[AsyncGenerator[RunEvent], Depends(open_run)],
    runtime: RuntimeDependency,
) -> StreamingResponse:
    """Run a message and stream its events.

    Closing the request cancels the run, and so does not reading the response. A run
    that has already completed stays completed, even if its last event is not delivered.
    """
    return LimitedStreamingResponse(
        _encode(events),
        send_timeout=runtime.settings.backend.send_timeout,
        media_type=_NDJSON,
        headers={"Cache-Control": "no-store"},
    )


async def _encode(events: AsyncGenerator[RunEvent]) -> AsyncGenerator[str]:
    async for event in events:
        content = asdict(event)
        if isinstance(event, RunCompleted):
            # Nothing here speaks, so the wording for listening is no part of this API.
            del content["response"]["spoken_text"]
        elif isinstance(event, SkillStarted):
            # For diagnostics. The response names its language itself.
            del content["language_policy"], content["language"]
        yield json.dumps(content) + "\n"
```

Each event becomes one line as soon as it exists. Two events lose fields that the browser does not need: the wording for listening, and the language policy of a skill. `LimitedStreamingResponse` ([`backend/streaming.py:38-56`](../../src/hic_svnt_nexus/backend/streaming.py#L38-L56)) gives up if the client does not accept a piece within `backend.send_timeout`, 10 s by default. Otherwise, a stuck browser would keep the conversation and the model busy.

### 2.8 Showing the answer

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline, browser part | `addEvent()`, `showOutcome()` | `Conversation.send()` → DOM | event → visible text |

[`frontend/js/chat/chat.js:164-188`](../../frontend/js/chat/chat.js#L164-L188)

```javascript
function addEvent(exchange, event) {
  // Text in progress, which may still turn out to be incomplete.
  if (event.type === "answer_delta") {
    exchange.draft.append(event.text);
    return;
  }
  const item = document.createElement("li");
  item.textContent = describeEvent(event);
  if (event.run_id) item.title = `Run ${event.run_id}`;
  exchange.events.append(item);
  exchange.summary.textContent = item.textContent;
  exchange.details.hidden = false;
}

function showOutcome(exchange, { kind, text }) {
  setStatus(exchange.status, ...OUTCOMES[kind]);
  // Only the final answer counts. Without one, what arrived stays visible as a draft.
  if (kind === "answered") exchange.draft.textContent = "";
  exchange.reply.textContent = text;
  const count = exchange.events.childElementCount;
  const elapsed = Math.round(performance.now() - exchange.started);
  exchange.summary.textContent = `${count} ${count === 1 ? "event" : "events"} in ${elapsed} ms`;
}
```

Text that arrives as `answer_delta` is only a **draft**. The final text comes from `run_completed` and replaces it.

## 3. Voice pipeline

### 3.1 The connection

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Device adapter | `WyomingSession.run()`, `._run_connection()`, `._serve()` | `TaskSupervisor` → `WyomingClient` | `DeviceConfig` → a connection that is kept alive |

[`devices/wyoming/session.py:257-265`](../../src/hic_svnt_nexus/devices/wyoming/session.py#L257-L265)

```python
tasks = [
    asyncio.create_task(self._refuse_after(work), name=f"{self.device_id}:{name}")
    for name, work in (
        ("reader", self._read_events(client)),
        ("heartbeat", self._heartbeat(client)),
        ("voice", voice.run(connected)),
        ("watch", voice.watch()),
    )
]
```

Four tasks serve each connection: one reads, one sends heartbeats, one opens the device for requests, and one watches for failures. If any ends, all end, and the session connects again.

### 3.2 The wake word arrives

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Device adapter | `WyomingSession._handle()`, `VoiceLink.begin()` | reader task → `VoicePipeline.accept()` | `run-pipeline` event → `VoiceRequest` |

The Donkey detects the wake word itself, and then sends `run-pipeline`:

[`devices/wyoming/session.py:327-331`](../../src/hic_svnt_nexus/devices/wyoming/session.py#L327-L331)

```python
elif RunPipeline.is_type(event.type):
    request = adapter.parse_pipeline_request(event)
    if self._voice is not None and self._voice.wants_requests:
        self._voice.begin(request.wake_word_name)
    self._begin_capture(request)
```

[`devices/wyoming/voice.py:189-192`](../../src/hic_svnt_nexus/devices/wyoming/voice.py#L189-L192)

```python
assert self._on_request is not None
self.close_request()
self._request = _Request(self, self._device_id, wake_word)
self._on_request(self._request)
```

`self._on_request` is `VoicePipeline.accept`. **Here the request passes from the device adapter to the voice pipeline.** If the Experiment Lab has borrowed the device, the borrower gets the request instead ([`devices/wyoming/session.py:206-213`](../../src/hic_svnt_nexus/devices/wyoming/session.py#L206-L213)).

### 3.3 Accepting and serving

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline | `VoicePipeline.accept()`, `.run()`, `._serve()` | reader task → worker → turn task | `VoiceRequest` → `_Turn` |

`accept()` runs in the task that reads the network, so it must not wait. It leaves the turn for the worker:

[`voice/pipeline.py:316-328`](../../src/hic_svnt_nexus/voice/pipeline.py#L316-L328)

```python
def accept(self, request: VoiceRequest) -> None:
    """Take or refuse a request, without waiting; a ``VoiceRequestHandler``."""
    if self._stopping:
        return
    device = self._devices[request.device_id]
    turn = _Turn(request, self._sinks)
    if not device.accepting:
        self._refuse(device, turn)
        return
    if device.waiting is not None:
        self._report(device.waiting, "superseded")
    device.waiting = turn
    device.arrived.set()
```

The worker of this device takes it and gives it a task of its own:

[`voice/pipeline.py:392-404`](../../src/hic_svnt_nexus/voice/pipeline.py#L392-L404)

```python
device.turn = turn
request = turn.request
device.task = task = asyncio.create_task(
    self._take_turn(device, turn), name=f"voice-turn:{request.device_id}"
)
closed = asyncio.create_task(request.wait_closed())
try:
    await asyncio.wait([task, closed], return_when=asyncio.FIRST_COMPLETED)
finally:
    closed.cancel()
if not task.done():
    task.cancel()
    await asyncio.wait([task], timeout=_END_TIMEOUT)
```

It waits for whichever comes first: the turn is finished, or the request was closed, for example by a new wake word. In the second case, the turn is cancelled.

### 3.4 Listening

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline | `_converse()`, `listen()`, `Endpointing.add()` | turn task → `VoiceActivityDetector` | pieces of audio → `Heard` |

[`voice/pipeline.py:508-518`](../../src/hic_svnt_nexus/voice/pipeline.py#L508-L518)

```python
request = turn.request
# Taken once: a reload during this turn applies to the next one.
turn.tuning = tuning = self._current_tuning()
assert tuning.create_detector is not None  # The runtime has checked it.
with turn.stage("listening"):
    turn.heard = heard = await listen(request.audio(), tuning.create_detector(), tuning.limits)
    if heard.last_speech_at is None:
        raise _NothingToAnswer("no_speech_detected", "no_speech", audible=False)
    await request.stop_listening()
```

Audio arrives in the reader task and waits in a bounded queue ([`devices/wyoming/voice.py:400-411`](../../src/hic_svnt_nexus/devices/wyoming/voice.py#L400-L411)). `request.audio()` takes it out in the turn task. `listen()` cuts it into frames of 20 ms and asks two questions about each:

[`voice/listening.py:52-66`](../../src/hic_svnt_nexus/voice/listening.py#L52-L66)

```python
async with aclosing(pieces):
    async for piece in pieces:
        read_at = time.monotonic()
        for frame in cutter.cut(piece):
            speech = detector.is_speech(frame)
            frames += 1
            frames_with_speech += speech
            recorder.add(frame)
            waiting = endpointing.began_ms is None
            reason = endpointing.add(speech)
            if endpointing.began_ms is not None:
                if waiting and reason is None:
                    recorder.begin()
                if speech:
                    last_speech_at = read_at
```

| Question | Who answers | Class |
| --- | --- | --- |
| Is this frame speech? | VAD | `WebRtcDetector`, an adapter for the protocol `VoiceActivityDetector` |
| Has the request ended? | Endpointing | `Endpointing`, plain logic about lengths of audio |

`stop_listening()` then closes the microphone. The message for this is a `transcript`, and Nexus always leaves it empty ([`devices/wyoming/adapter.py:73-79`](../../src/hic_svnt_nexus/devices/wyoming/adapter.py#L73-L79)).

### 3.5 Speech recognition

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Adapter | `WhisperTranscriber.transcribe()`, `SpeechService.exchange()` | turn task → HTTP | `bytes` (PCM) → `Transcript` |

[`voice/pipeline.py:519-526`](../../src/hic_svnt_nexus/voice/pipeline.py#L519-L526)

```python
limit = asyncio.timeout(heard.last_speech_at + _DEADLINE - time.monotonic())
try:
    async with limit:
        with turn.stage("stt"):
            transcript = await self._stt.transcribe(heard.recording)
            turn.note("transcript", transcript.text)
            turn.note("detected_language", transcript.language)
            _check_transcript(turn, transcript, tuning)
```

[`inference/stt/whisper.py:42-56`](../../src/hic_svnt_nexus/inference/stt/whisper.py#L42-L56)

```python
def prepare() -> Mapping[str, object]:
    # The service writes the name of the file to its log.
    file = ("speech.wav", _to_wav(pcm), "audio/wav")
    return {"files": {"file": file}, "data": {"response_format": "json"}}


answer = bytearray()
async with aclosing(self._service.exchange(prepare)) as chunks:
    async for chunk in chunks:
        if len(answer) + len(chunk) > _MAX_ANSWER_BYTES:
            raise SpeechError("invalid_response")
        answer += chunk
transcript = _read(answer)
if transcript is None:
    raise SpeechError("invalid_response")
return transcript
```

From here to the end of synthesis, one deadline applies: 25 s after the last speech.

### 3.6 Language and acceptance

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline | `_check_transcript()` | `_converse()` → raises `_NothingToAnswer` or returns | `Transcript`, `VoiceTuning` → accepted or not |

[`voice/pipeline.py:621-635`](../../src/hic_svnt_nexus/voice/pipeline.py#L621-L635)

```python
def _check_transcript(turn: _Turn, transcript: Transcript, tuning: VoiceTuning) -> None:
    """Record what was recognized, and raise ``_NothingToAnswer`` unless it is a request."""
    known = transcript.language in tuning.languages
    turn.language = transcript.language if known else "other"
    turn.language_probability = probability = transcript.language_probability
    turn.language_probabilities = transcript.summarize_languages(tuning.languages)
    if not transcript.text:
        raise _NothingToAnswer("no_words", "not_understood", audible=False)
    # Whisper invents words for sounds without speech, but unsure of their language. The
    # wake sound is such a sound, and nobody waits for an answer to it.
    if probability is not None and probability < tuning.min_language_probability:
        audible = not turn.only_lead_in
        raise _NothingToAnswer("language_uncertain", "not_understood", audible=audible)
    if not known:
        raise _NothingToAnswer("language_not_configured", "not_understood", audible=True)
```

**This is the last gate before the harness.** There are three reasons for refusing, checked in this order: no words, an uncertain language, a language that is not configured. The language probabilities are recorded before the checks, but no rule uses them. A refused request creates no `RunRequest` and no run.

### 3.7 Choosing the conversation

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline | `VoicePipeline._ask()` | `_converse()` → `InMemoryConversationStore.create()`, `._run()` | `Transcript` → `RunCompleted` or `RunFailed` |

[`voice/pipeline.py:577-591`](../../src/hic_svnt_nexus/voice/pipeline.py#L577-L591)

```python
"""Run the message in the conversation of the device."""

idle = time.monotonic() - device.conversation_used
if device.conversation is None or idle > _CONVERSATION_IDLE_SECONDS:
    device.conversation = self._create_conversation()
try:
    try:
        return await self._run(turn, device.conversation, transcript)
    except ConversationNotFoundError:
        # The store has discarded it.
        device.conversation = self._create_conversation()
        return await self._run(turn, device.conversation, transcript)
except ConversationBusyError as err:
    raise _TurnFailure("conversation_busy") from err
finally:
    device.conversation_used = time.monotonic()
```

Each device has a conversation. After 300 s without use, a new one begins. If the store has discarded it, the message is tried once more with a new one.

### 3.8 The `RunRequest` and the events

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline → harness | `VoicePipeline._run()` | `_ask()` → `AgentEngine.open_run()` | `Transcript` → `RunCompleted` or `RunFailed` |

[`voice/pipeline.py:593-618`](../../src/hic_svnt_nexus/voice/pipeline.py#L593-L618)

```python
async def _run(
    self, turn: _Turn, conversation: ConversationId, transcript: Transcript
) -> RunCompleted | RunFailed:
    client = ClientId(turn.request.device_id)
    terminal: RunCompleted | RunFailed | None = None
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
            elif isinstance(event, ModelStarted):
                turn.provider, turn.model = event.provider, event.model
            elif isinstance(event, RunCompleted | RunFailed):
                terminal = event
    if terminal is None:
        raise RuntimeError("the run ended without a result")
    return terminal
```

Compare this with [2.5](#25-the-heart-of-the-text-pipeline). It is the same method and the same type, with two differences: the client is the device, and **the language is given**, together with who knew it. The pipeline ignores `AnswerDelta` and `SkillFinished`, because it speaks only complete answers.

### 3.9 The text to speak

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline | `_reply()` | `_converse()` → `FIXED_REPLIES` | result, detected language → text, language |

[`voice/pipeline.py:645-653`](../../src/hic_svnt_nexus/voice/pipeline.py#L645-L653)

```python
def _reply(result: RunCompleted | RunFailed, detected: str) -> tuple[str, str]:
    """Return what to say, and its language."""
    if isinstance(result, RunFailed):
        return FIXED_REPLIES[detected][result.code], detected
    response = result.response
    if response.outcome == "unsupported":
        return FIXED_REPLIES[detected]["unsupported"], detected
    # A skill answers in the language of the phrase, which may have been detected wrongly.
    return response.spoken_text or response.text, response.language or detected
```

**A skill can have two wordings of one answer,** one to read and one to listen to, such as *14:05* and *five past two*. Voice takes the second one. The conversation remembers the first.

If no skill named a language, the detected one is used. For an answer of the conversation that can be wrong: [issue #13](https://github.com/kjpou1/hic_svnt_nexus/issues/13).

Failures and "unsupported" are spoken in the language of the turn, from a fixed table ([`FIXED_REPLIES`](../../src/hic_svnt_nexus/voice/texts.py#L13)). A reply of more than 300 characters is not spoken at all, and the failure tone is played instead.

### 3.10 Speech synthesis

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline | [`_select_voice()`](../../src/hic_svnt_nexus/voice/pipeline.py#L561) | `_converse()` → `VoicePolicy.select()` | result, language → name of a voice, or none for the default |
| Voice contract, then adapter | `collect_speech()`, `QwenSynthesizer.synthesize()` | turn task → `SpeechService.exchange()` → HTTP | text, language → `Speech` |

[`voice/speech.py:160-170`](../../src/hic_svnt_nexus/voice/speech.py#L160-L170)

```python
pcm = bytearray()
async with aclosing(tts.synthesize(text, language, voice)) as pieces:
    async for piece in pieces:
        if len(pcm) + len(piece) > max_bytes:
            raise SpeechError("invalid_response")
        pcm += piece
if len(pcm) < MIN_REPLY_SECONDS * audio_format.bytes_per_second:
    raise SpeechError("invalid_response")
if pcm.count(0) == len(pcm):  # Digital silence.
    raise SpeechError("invalid_response")
return Speech(bytes(pcm), audio_format)
```

The service streams, but Nexus **collects the whole reply before it plays anything**. So a synthesis that fails halfway is never heard as half a sentence.

### 3.11 Playback and acknowledgement

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Device adapter | `_Request.play()`, `VoiceLink.play()`, `.acknowledge()` | turn task → `WyomingClient.send()`; reader task → `acknowledge()` | PCM → `PlaybackResult` |

[`devices/wyoming/voice.py:261-278`](../../src/hic_svnt_nexus/devices/wyoming/voice.py#L261-L278)

```python
async def play(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
    self._playback = playback = _Playback()
    try:
        try:
            await self._send_audio(playback, pcm, audio_format)
        except asyncio.CancelledError:
            if playback.started:
                await self._send_stop(playback)
            raise
        await self._send_stop(playback)
    finally:
        if not playback.started:
            if self._playback is playback:
                self._playback = None
        elif not playback.stopped:
            # The device would wait for more audio, and never acknowledge this one.
            self._fail(DeviceConnectionError("the end of a reply could not be sent"))
    return await playback.result
```

The turn task waits for `playback.result`, a future. The reader task completes it when `played` arrives:

[`devices/wyoming/voice.py:212-218`](../../src/hic_svnt_nexus/devices/wyoming/voice.py#L212-L218)

```python
playback = self._playback
if playback is None or not playback.stopped:
    raise self._contradiction("an acknowledgement without a reply")
early = playback.remaining > _EARLY
self._playback = None
self.settled = True
playback.close(PlaybackResult.CUT if early else PlaybackResult.PLAYED)
```

| Result | Meaning |
| --- | --- |
| `PLAYED` | Acknowledged, not before the length of the audio had passed |
| `CUT` | Acknowledged more than 0.5 s early: somebody interrupted it |
| `UNCONFIRMED` | The connection ended first. A missing acknowledgement ends the connection too |

### 3.12 If there is no answer

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline | `VoicePipeline._take_turn()` | `_converse()` raised → `VoiceRequest` | exception → tone, error signal or silence |

[`voice/pipeline.py:492-505`](../../src/hic_svnt_nexus/voice/pipeline.py#L492-L505)

```python
has_spoken = turn.heard is not None and turn.heard.last_speech_at is not None
try:
    if turn.outcome != "failed" and not audible:
        await turn.request.end_quietly()
    elif not has_spoken:
        await turn.request.fail()
    else:
        with turn.stage("tone"):
            turn.failure_tone = "unconfirmed"
            played = await turn.request.play(FAILURE_TONE, TONE_FORMAT)
        turn.failure_tone = _PLAYBACK[played]
        turn.mark(_PLAYBACK_STAGE[played])
except VoiceRequestClosedError:
    pass
```

### 3.13 Recording the turn

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline → observability | `VoicePipeline._report()` | worker → sinks and observer | `_Turn` → `VoiceTurnRecord` |

[`voice/pipeline.py:449-458`](../../src/hic_svnt_nexus/voice/pipeline.py#L449-L458)

```python
def _report(self, turn: _Turn, otherwise: TurnOutcome, *, cleanup_unknown: bool = False) -> None:
    record = turn.record(otherwise, cleanup_unknown)
    turn.finish(record)
    try:
        self._observer(record)
    except Exception:
        # Isolation boundary: observing a turn must not end the worker.
        _LOGGER.exception("Observing a voice turn failed")
```

A voice turn that reaches the harness leaves two records with different purposes:

| Record | Written by | Goes to | Text of the conversation |
| --- | --- | --- | --- |
| `RunRecord` | The engine, for text and voice alike | Log, the request file and LangSmith if they are on. Activity reads the file | Never |
| `VoiceTurnRecord` | The voice pipeline | Log, and a short entry in the device history | Never |
| The same `VoiceTurnRecord` with texts | `TurnContent` of each sink | `VoiceTrace` (memory) and `DiagnosticStore` (disk), only while they are on | **Yes** |

A turn that was refused before the harness has no `RunRecord`. `VoiceTurnRecord.run_id` connects the two where both exist.

## 4. Shared harness execution

The same steps as a diagram, with an identifier for each: [inside the harness](../architecture.md#3-inside-the-harness).

### 4.1 Before the paths divide

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Harness | `AgentEngine.open_run()`, `._admit()` | either pipeline, or a program → `ConversationStore.claim()` | `RunRequest` → `AsyncGenerator[RunEvent]` |

[`harness/engine.py:209`](../../src/hic_svnt_nexus/harness/engine.py#L209), [`harness/engine.py:215-221`](../../src/hic_svnt_nexus/harness/engine.py#L215-L221), [`harness/engine.py:222-243`](../../src/hic_svnt_nexus/harness/engine.py#L222-L243)

```python
async def open_run(self, request: RunRequest) -> AsyncGenerator[AsyncGenerator[RunEvent]]:
# ...
try:
    text, lease = self._admit(request)
except (InvalidRequestError, ConversationNotFoundError, ConversationBusyError) as err:
    self._report(
        RefusedRequest(request.client_id, datetime.now(UTC), _describe_refusal(err))
    )
    raise
# ...
recording: _Recording | None = None
try:
    # Within the boundary, so that a failure here releases the conversation too.
    recording = _Recording(RunId(uuid4().hex), request)
    context = RunContext(
        run_id=recording.run_id,
        conversation_id=request.conversation_id,
        client_id=request.client_id,
        user_id=request.user_id,
        text=text,
        history=lease.history,
        language=request.language,
        note_model_call=recording.route_calls.append,
        inspector=self._begin_inspection(),
    )
    async with aclosing(self._execute(context, lease, recording)) as events:
        yield events
finally:
    lease.release()
    # Nothing here awaits, so a cancellation cannot prevent the report.
    if recording is not None:
        self._report(recording.finish())
```

Entering checks the message and claims the conversation. Leaving releases it, whatever happened. **The record is written last,** after everything that the run used was released.

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Harness | `AgentEngine._execute()`, `._route()` | `open_run()` → `CompositeRouter.route()` | `RunContext` → `RouteDecision` |

[`harness/engine.py:268-282`](../../src/hic_svnt_nexus/harness/engine.py#L268-L282)

```python
run_id, clock = context.run_id, recording.clock
yield RunStarted(run_id, context.conversation_id)
terminal: RunCompleted | RunFailed
try:
    began = clock.elapsed()
    try:
        decision = await self._route(context)
    finally:
        recording.route = clock.step("route", began)
    recording.route_outcome = decision.outcome
    recording.route_attempts = decision.attempts
    call = decision.result
    if not isinstance(call, SkillCall):
        if not _may_converse(call) or self._provider is None:
            response = AssistantResponse(UNSUPPORTED_TEXT, "unsupported")
```

`call` is the decision of the router: a `SkillCall`, or the name of a reason why there is none. **The `if` divides the paths.** [`_may_converse()`](../../src/hic_svnt_nexus/harness/engine.py#L431) then decides what a reason means:

[`harness/engine.py:433-442`](../../src/hic_svnt_nexus/harness/engine.py#L433-L442)

```python
match reason:
    case "no_match" | "uncertain" | "ambiguous":
        # For the last two until Nexus can ask what was meant.
        return True
    case "unsupported":
        return False
    case "failed":
        raise RunFailure("routing_failed")
    case _:
        assert_never(reason)
```

### 4.2 "What time is it?"

| # | What happens | Source | Belongs to |
| --- | --- | --- | --- |
| 1 | The chain asks its first router, `phrases` | [`CompositeRouter.route`](../../src/hic_svnt_nexus/harness/router.py#L168) | Harness |
| 2 | `normalize()` makes the text `what time is it` | [`normalize`](../../src/hic_svnt_nexus/harness/router.py#L204) | Harness |
| 3 | The English rule for `time` matches the **whole** text | [`PhraseRouter.route`](../../src/hic_svnt_nexus/harness/router.py#L133), [`PHRASES`](../../src/hic_svnt_nexus/skills/datetime/phrases.py#L54) | Harness, with phrases of the skill |
| 4 | The result is `SkillCall("datetime", {"query": "time"}, "en")`. The chain stops: `stopped_selected` | [`_Language.rule`](../../src/hic_svnt_nexus/skills/datetime/phrases.py#L23) | Skill |
| 5 | The language policy of the skill is asked. `automatic` leaves it to the phrase, so it is English | [`LanguagePolicy.resolve`](../../src/hic_svnt_nexus/harness/policies.py#L29) | Harness, with the policy from the runtime |
| 6 | `SkillStarted` | [`harness/engine.py:328`](../../src/hic_svnt_nexus/harness/engine.py#L328) | Harness |
| 7 | The registry finds the skill, which gets a copy of the arguments, and a context with the response language | [`AgentEngine._execute_skill`](../../src/hic_svnt_nexus/harness/engine.py#L402) | Harness |
| 8 | `DateTimeSkill.execute()` returns a text to read, its language, and a text to listen to | [`DateTimeSkill.execute`](../../src/hic_svnt_nexus/skills/datetime/skill.py#L44) | Skill |
| 9 | `SkillFinished`, then the shared end | [`harness/engine.py:341`](../../src/hic_svnt_nexus/harness/engine.py#L341) | Harness |

[`harness/engine.py:328-344`](../../src/hic_svnt_nexus/harness/engine.py#L328-L344)

```python
yield SkillStarted(run_id, call.skill, policy.mode, language)
began = clock.elapsed()
try:
    result = await self._execute_skill(call, context)
finally:
    recording.skill = clock.step(call.skill, began)
    if model is not None:
        model.close()
        recording.model_call = model.record
# A skill may have a reason for another one, such as a translation.
if result.language and (result.chose_language or result.language != language):
    recording.response_language = result.language
    recording.response_language_source = "skill"
yield SkillFinished(run_id, call.skill, recording.skill.seconds)
response = AssistantResponse(
    result.text, "answered", call.skill, result.language, result.spoken_text
)
```

The model is not involved. So the policy for generation, the only difference between the engines, has no effect, and both pipelines get the same answer.

Matching the whole text is deliberate: "What time is it in Tokyo?" does not match.

### 4.3 "What is the capital of Portugal?"

| # | What happens | Source | Belongs to |
| --- | --- | --- | --- |
| 1 | No phrase matches: `no_match`. **If `routing.llm` is on, a model is asked next,** and is expected to say `general_question`, which is `no_match` too | [`CompositeRouter.route`](../../src/hic_svnt_nexus/harness/router.py#L168), [`LLMRouter.route`](../../src/hic_svnt_nexus/harness/llm_router.py#L71) | Harness |
| 2 | `build_request()` makes the request from policy, history and message | [`build_request`](../../src/hic_svnt_nexus/harness/generation.py#L81) | Harness |
| 3 | `OllamaProvider.stream()` takes a place, or raises `busy` | [`inference/llm/ollama.py:113-115`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L113-L115) | Adapter |
| 4 | `InferenceStarted` becomes `ModelStarted` | [`harness/generation.py:224`](../../src/hic_svnt_nexus/harness/generation.py#L232) | Harness |
| 5 | `POST /api/chat`; each line of the answer becomes a `TextDelta` | [`inference/llm/ollama.py:136-156`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L136-L156) | Adapter |
| 6 | Each `TextDelta` becomes an `AnswerDelta` | [`harness/generation.py:227`](../../src/hic_svnt_nexus/harness/generation.py#L235) | Harness |
| 7 | `InferenceFinished`, after the place was given back | [`inference/llm/ollama.py:183`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L183) | Adapter |
| 8 | The answer must be complete and not empty | [`ModelCall._check_answer`](../../src/hic_svnt_nexus/harness/generation.py#L253) | Harness |

[`harness/generation.py:78-89`](../../src/hic_svnt_nexus/harness/generation.py#L78-L89)

```python
def build_request(context: RunContext, policy: GenerationPolicy) -> InferenceRequest:
    """Combine the system prompt, earlier turns and the current message."""
    instruction = policy.language_instructions.get(context.language or "")
    prompt = f"{policy.system_prompt} {instruction}" if instruction else policy.system_prompt
    messages = [Message("system", prompt)]
    for turn in select_history(context.history, policy.max_history_characters):
        messages += Message("user", turn.user), Message("assistant", turn.assistant)
    messages.append(Message("user", context.text))
    return InferenceRequest(tuple(messages), options)
```

This is the only place where the two engines differ. Voice adds "The user now speaks English. …" to its system prompt and allows 80 tokens.

If inference is not configured, `provider` is `None`, and the answer is the fixed "unsupported" text.

### 4.4 "Say good night in Italian"

This needs `routing.llm`, because no phrase matches. Two calls of a model belong to one run:

| # | What happens | Source | Belongs to |
| --- | --- | --- | --- |
| 1 | `LLMRouter` asks the model for one JSON object with a skill and its arguments | [`LLMRouter._build_request`](../../src/hic_svnt_nexus/harness/llm_router.py#L118) | Harness |
| 2 | Code checks the answer. A missing argument or a text that is not in the request is refused | [`LLMRouter._read`](../../src/hic_svnt_nexus/harness/llm_router.py#L129) | Harness |
| 3 | The engine gives the skill its access to the model, `context.model` | [`SkillModelAccess`](../../src/hic_svnt_nexus/harness/generation.py#L299) | Harness |
| 4 | The skill understands the name of the language, and asks the model once | [`TranslationSkill.execute`](../../src/hic_svnt_nexus/skills/translation/skill.py#L114) | Skill |
| 5 | The answer names its language and says that the skill chose it, so voice speaks Italian | [`harness/engine.py:338`](../../src/hic_svnt_nexus/harness/engine.py#L338) | Harness |

The [architecture](../architecture.md#one-request-from-routing-to-execution) has this as a sequence diagram.

### 4.5 Where the paths meet again

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Harness | `AgentEngine._execute()` | → `ConversationLease.commit()` → consumer | `AssistantResponse` → `RunCompleted` |

[`harness/engine.py:345-364`](../../src/hic_svnt_nexus/harness/engine.py#L345-L364)

```python
    # Completion boundary. Nothing may await between here and the
    # terminal event, so cancellation falls either before the
    # commit or after the run has completed.
    lease.commit(Turn(context.text, response.text, response.outcome))
    terminal = RunCompleted(run_id, response)
except RunFailure as err:
    # An inference error says no more than its code, which is recorded already.
    cause = None if isinstance(err.__cause__, InferenceError) else err.__cause__
    _LOGGER.error("Run %s failed: %s", run_id, err.code, exc_info=cause)
    terminal = RunFailed(run_id, err.code, _FAILURE_MESSAGES[err.code])
except Exception:
    _LOGGER.exception("Run %s failed: internal_error", run_id)
    terminal = RunFailed(run_id, "internal_error", _FAILURE_MESSAGES["internal_error"])
# Released first, so that a client may reply to the terminal event
# immediately without finding the conversation busy.
lease.release()
recording.conversation_released()
recording.terminal = terminal
yield terminal
recording.terminal_event_consumed = True
```

Nothing waits between storing the turn and the final event, so a cancellation comes either before both or after both. **"Completed" means that the turn is part of the conversation. It does not mean that anybody read or heard it.**

### 4.6 Events of all paths

| | Skill | Conversation | No model, or `unsupported` |
| --- | --- | --- | --- |
| Success | `run_started`, `skill_started`, `skill_finished`, `run_completed` | `run_started`, `model_started`, `answer_delta` × n, `run_completed` | `run_started`, `run_completed` |
| Failure | …, `run_failed` | …, `run_failed` | `run_started`, `run_failed` if routing failed |

**When a router or a skill asks a model, this model call sends no events.** It is in the record only. The skill itself does send `SkillStarted` and `SkillFinished`.

### 4.7 The record of the run

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Harness → observability | `_Recording.finish()`, `AgentEngine._report()`, `NexusRuntime._observe()` | `open_run()` → observer | what was noted during the run → `RunRecord` |

[`core/runtime.py:356-361`](../../src/hic_svnt_nexus/core/runtime.py#L394-L399)

```python
def _observe(self, record: RequestRecord) -> None:
    try:
        for writer in self._record_writers:
            writer(record)
    finally:
        log_record(record)
```

A failure in a writer cannot change the result of the request: [`_report()`](../../src/hic_svnt_nexus/harness/engine.py#L256) catches and logs it.


### 4.8 Contracts and implementations

| Contract | Defined in | Implementation | Chosen by |
| --- | --- | --- | --- |
| `Router` | [`Router`](../../src/hic_svnt_nexus/harness/router.py#L102) | `CompositeRouter`, and within it `PhraseRouter` and `LLMRouter` | Runtime |
| `SkillLookup` | [`SkillLookup`](../../src/hic_svnt_nexus/harness/skill.py#L108) | `SkillRegistry` | Runtime |
| `Skill` | [`Skill`](../../src/hic_svnt_nexus/harness/skill.py#L40) | `DateTimeSkill`, `TranslationSkill` | Runtime |
| `ConversationStore`, `ConversationLease` | [`ConversationStore`](../../src/hic_svnt_nexus/harness/context.py#L108), [`ConversationLease`](../../src/hic_svnt_nexus/harness/context.py#L93) | `InMemoryConversationStore`, `_Lease` | Runtime |
| `InferenceProvider` | [`InferenceProvider`](../../src/hic_svnt_nexus/harness/inference.py#L208) | `OllamaProvider` | Runtime |
| `RunObserver` | [`RunObserver`](../../src/hic_svnt_nexus/harness/records.py#L207) | `NexusRuntime._observe` | Runtime |
| `RunInspector` | [`RunInspector`](../../src/hic_svnt_nexus/harness/inspection.py#L59) | `_StoredRun` of the `DiagnosticStore` | Runtime |
| `SkillModel` | [`SkillModel`](../../src/hic_svnt_nexus/harness/prompts.py#L40) | `SkillModelAccess` | Engine |
| `VoiceRequest` | [`VoiceRequest`](../../src/hic_svnt_nexus/devices/base.py#L149) | `_Request` | Device adapter |
| `SpeechToText`, `TextToSpeech` | [`SpeechToText`](../../src/hic_svnt_nexus/voice/speech.py#L99), [`TextToSpeech`](../../src/hic_svnt_nexus/voice/speech.py#L111) | `WhisperTranscriber`, `QwenSynthesizer` | `core/speech.py` |
| `VoiceActivityDetector` | [`VoiceActivityDetector`](../../src/hic_svnt_nexus/voice/vad.py#L7) | `WebRtcDetector` | `core/speech.py` |
| `ContentSink` | [`ContentSink`](../../src/hic_svnt_nexus/voice/content.py#L39) | `VoiceTrace`, `DiagnosticStore` | Runtime |

These are Python protocols: an implementation has the right methods and does not inherit from the contract. `AgentEngine` itself has no protocol. Both pipelines use the class.

## 5. Concurrency and asynchronous execution

### 5.1 One event loop

Everything above runs in one thread and one event loop. Tasks take turns, and one continues until it reaches an `await` that really has to wait. So code without `await` cannot be interrupted by another task. Nexus uses this instead of locks:

[`inference/llm/ollama.py:112-115`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L112-L115)

```python
# No await between the check and the change, so no other task can interfere.
if self._active >= self._max_active:
    raise InferenceError("busy")
self._active += 1
```

The exceptions are blocking work with files. It has threads of its own: `BackgroundWriter` for records and diagnostics ([`observability/background.py:69-85`](../../src/hic_svnt_nexus/observability/background.py#L69-L85)), and others for reading Activity and for settings. FastAPI also calls `get_runtime()` in a thread, because it is not a coroutine; it only returns the runtime.

Speech detection and the conversion of audio have no `await`. They run on the event loop in small pieces. This document has not measured how long they take.

### 5.2 Who creates tasks

| Task | Created in | Lives |
| --- | --- | --- |
| One for each HTTP request | Uvicorn | Until the response has ended |
| One more for sending a streamed response | Starlette | The same |
| `event-log`, `device-history` | [`core/runtime.py:311-312`](../../src/hic_svnt_nexus/core/runtime.py#L345-L346) | As long as Nexus runs |
| `speech-capabilities`, if synthesis is configured | [`core/runtime.py:314`](../../src/hic_svnt_nexus/core/runtime.py#L348) | As long as Nexus runs |
| `voice:<device>`, the worker | [`core/runtime.py:317`](../../src/hic_svnt_nexus/core/runtime.py#L351) | As long as Nexus runs |
| `device:<device>`, the session | [`devices/manager.py:30-33`](../../src/hic_svnt_nexus/devices/manager.py#L30-L33) | As long as Nexus runs |
| `<device>:reader`, `heartbeat`, `voice`, `watch` | [`devices/wyoming/session.py:257-265`](../../src/hic_svnt_nexus/devices/wyoming/session.py#L257-L265) | One connection |
| `voice-turn:<device>` | [`voice/pipeline.py:394-396`](../../src/hic_svnt_nexus/voice/pipeline.py#L394-L396) | One voice turn |
| An unnamed one that waits for the request to be closed | [`voice/pipeline.py:397`](../../src/hic_svnt_nexus/voice/pipeline.py#L397) | One voice turn |
| `voice-refusal:<device>` | [`voice/pipeline.py:350-352`](../../src/hic_svnt_nexus/voice/pipeline.py#L350-L352) | While requests are refused |

**The harness creates no task.** A run executes in whatever task asks for its events: for voice the turn task, for text the task that sends the response.

### 5.3 Asynchronous generators

A generator does nothing until somebody asks for the next value. Then it runs to its next `yield` and stands still again. A model answer passes through a chain of them:

```text
Text:   Ollama ─▶ read_ndjson ─▶ OllamaProvider.stream ─▶ ModelCall.events ─▶ AgentEngine._execute ─▶ _encode ─▶ HTTP
Voice:  Ollama ─▶ read_ndjson ─▶ OllamaProvider.stream ─▶ ModelCall.events ─▶ AgentEngine._execute ─▶ VoicePipeline._run
```

These are the chains of a conversation. When a router or a skill asks the model, `LLMRouter.route` or `SkillModelAccess.generate` pulls instead, and collects the whole answer.

The last one pulls. If the browser reads slowly, `_encode` is not asked for more, and the whole chain stands still up to Ollama. That is why delivery has a time limit ([2.7](#27-streaming-the-events)).

Each level closes the one below it with `aclosing`, so cleaning up does not depend on the garbage collector.

### 5.4 Browser and Donkey at the same time

| Situation | Result | Decided in |
| --- | --- | --- |
| Both ask for the time | Both run; they share nothing that can be taken | |
| Routing asks a model too, because `routing.llm` is on | It needs a place like any other call. Without one, the run fails with `routing_failed` | [`LLMRouter.route`](../../src/hic_svnt_nexus/harness/llm_router.py#L71) |
| One waits for the model, the other asks for the time | The time is answered at once | |
| **Both need the model** | **The second one fails with `model_busy`. It does not wait** | [`inference/llm/ollama.py:113-114`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L113-L114) |
| Two messages in the same conversation | The second is refused: 409 in the browser | [`memory/conversations.py:68-69`](../../src/hic_svnt_nexus/memory/conversations.py#L68-L69) |
| Two Donkeys need Whisper or Qwen3-TTS at once | The second turn fails with `busy`, and the tone is played | [`inference/speech.py:55-58`](../../src/hic_svnt_nexus/inference/speech.py#L55-L58) |
| A new wake word during a turn | The old turn is cancelled, and then the new one begins | [`voice/pipeline.py:390-411`](../../src/hic_svnt_nexus/voice/pipeline.py#L390-L411) |

For `model_busy`, the browser shows a failed run. The Donkey says "The language model is busy. Try again in a moment." in the language of the turn. The limit is `max_concurrent_generations`, 1 by default ([`core/config.py:220`](../../src/hic_svnt_nexus/core/config.py#L220)). It is a limit of the **shared** provider, so two engines do not mean two generations. This is a [known limitation](../roadmap/deferred-work.md#d15-shared-access-to-the-model).

**A conversation is claimed, not locked.** `claim()` never waits. It returns a lease or refuses. A lease that is released twice cannot end the claim of a newer run ([`memory/conversations.py:38-41`](../../src/hic_svnt_nexus/memory/conversations.py#L38-L41)).

The store is shared, but each conversation has its own ID. The separation of browser and Donkey rests on that ID, and not on a check of the client.

### 5.5 Cancellation

Cancelling a task raises `CancelledError` at the `await` where it stands. It then travels outwards through every `finally`:

| Level | What it does |
| --- | --- |
| `OllamaProvider.stream()` | Closes the HTTP response and gives back its place: [`inference/llm/ollama.py:161-164`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L161-L164), [`inference/llm/ollama.py:181-182`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L181-L182) |
| `ModelCall.events()` | Records the measurements. For a router, it also tells the engine, because the decision will never arrive |
| `AgentEngine._execute()` | Stores nothing. `except Exception` does not catch `CancelledError` |
| `AgentEngine.open_run()` | Releases the conversation and reports a run that was `cancelled`: [`harness/engine.py:239-243`](../../src/hic_svnt_nexus/harness/engine.py#L239-L243) |
| Pipeline | See below |

| Cause | How it reaches the run |
| --- | --- |
| Stop button, or the tab is closed | The connection ends → Starlette cancels the sending task → the run is cancelled |
| A new wake word, or the device is lost | The request is closed → the worker cancels the turn task → the run is cancelled |
| 25 s are over | `asyncio.timeout` cancels the current step → the run is cancelled → the pipeline plays the tone |
| Nexus stops | `VoicePipeline.stop()` cancels turns; Uvicorn gives open requests 5 s |

`_limit()` distinguishes a cancelled **run** from something that was cancelled **inside** a skill ([`AgentEngine._limit`](../../src/hic_svnt_nexus/harness/engine.py#L410)). Only the second one is a failure of the skill.

A turn that ignores its cancellation blocks its device: new requests get an error until it has ended ([`voice/pipeline.py:405-410`](../../src/hic_svnt_nexus/voice/pipeline.py#L405-L410)). So a device never has two turns at work.

## 6. Are both pipelines identifiable?

### 6.1 Result

| Question | Answer |
| --- | --- |
| Two identifiable pipelines? | **Yes, in different forms.** Voice is a class. Text is one route module |
| Two suitably configured engines? | **Yes**, if voice is enabled. They differ only in `GenerationPolicy` |
| One harness implementation? | **Yes.** One `AgentEngine` class, and shared parts underneath |

### 6.2 Side by side

| | Text | Voice |
| --- | --- | --- |
| **Package** | `backend/` | `voice/`, with `devices/wyoming/` as transport |
| **Module** | [`backend/routes/conversations.py`](../../src/hic_svnt_nexus/backend/routes/conversations.py) | [`voice/pipeline.py`](../../src/hic_svnt_nexus/voice/pipeline.py) |
| **Class** | **None.** Functions `open_run`, `send_message`, `_encode` | `VoicePipeline`, with `_Device` and `_Turn` |
| **Entry point** | `POST /api/conversations/{id}/messages` | `VoicePipeline.accept(VoiceRequest)` |
| **Begins** | HTTP request | Request after a wake word |
| **Ends** | The last event was sent, or the client has gone | Playback was acknowledged or given up, and the turn recorded |
| **Created by** | FastAPI, for each request | `NexusRuntime.__init__()`, once |
| **Lifecycle** | One HTTP request | One worker for each device, started and stopped by the runtime |
| **Gets its engine** | Reads `runtime.text_engine` | Constructor argument |
| **`RunRequest`** | [`backend/routes/conversations.py:45`](../../src/hic_svnt_nexus/backend/routes/conversations.py#L45) | [`voice/pipeline.py:598`](../../src/hic_svnt_nexus/voice/pipeline.py#L598) |
| **Consumes events in** | `_encode()`: passes all on | `_run()`: keeps the last one and some names |
| **Conversation ID** | Kept by the browser | Kept in `_Device`, with an idle limit |
| **Does itself** | Form of the message, HTTP statuses, JSON lines | Turns, listening, acceptance, deadline, language of the reply, tone, turn record |
| **Delegates** | Sockets to Uvicorn; delivery limit to `LimitedStreamingResponse` | Protocol to `WyomingSession`; STT, TTS and VAD to adapters |
| **Delegates to the harness** | Conversation, routing, skills, model | The same |

### 6.3 The seven questions

**1. Is there a `TextPipeline` class?** No.

**2. Is the text pipeline spread over other modules?** Only a little. Everything on the server that concerns a message is in `routes/conversations.py`. `backend/dependencies.py` and `backend/streaming.py` are general helpers that the Lab uses too. The part that is easy to overlook is in the **browser**: `conversation.js` owns the conversation ID, and decides what to do if a conversation no longer exists.

**3. Does the backend contain orchestration that belongs elsewhere?** Hardly any. `open_run()` builds a `RunRequest`, calls the engine and translates three errors into HTTP statuses. The first is one line. The last is specific to HTTP.

**4. Could Telegram or a command line reuse it without FastAPI?** The **harness, yes**: `open_run()` needs a `RunRequest` and nothing else, and tests already call it without HTTP. The **route, no**: its function raises `HTTPException`. But it holds almost nothing worth reusing. What such a channel would need, and what exists on the server only inside `VoicePipeline._ask()`, is *keeping a conversation for a chat*: create it, begin a new one after a pause, and replace one that was discarded.

**5. Are both independent of the harness implementation?** Yes in the direction that matters most: the harness imports only itself and the standard library. The pipelines use its public parts: requests, events and `open_run()`. They do not import the router, skills or providers. They do depend on the class `AgentEngine` and not on a protocol. With one implementation, a protocol would add nothing.

**6. Are the engines injected by the runtime?** Voice: yes, explicitly. Text: the runtime **creates** the engine, but the route **looks it up** through `app.state.runtime`. That is common in FastAPI, but weaker: the route can reach everything in the runtime.

**The evaluation is the proof that the text engine needs no HTTP.** It calls `runtime.text_engine.open_run()` itself, as shown in the [architecture](../architecture.md#2-execution-entry-points).

**7. Is logic duplicated?** Nothing significant:

| Overlap | Judgment |
| --- | --- |
| Both create a `RunRequest` and loop over events | A few lines each, with different purposes |
| Both handle "not found" and "busy" | Different reactions: an HTTP status, or a new conversation and the tone |
| English failure sentences in [`_FAILURE_MESSAGES`](../../src/hic_svnt_nexus/harness/engine.py#L77) and [`FIXED_REPLIES`](../../src/hic_svnt_nexus/voice/texts.py#L13) | Similar texts in two places. Voice needs three languages. They can drift apart |
| All conversations in use | The browser gets a clear 503. Voice reports `internal_error`, because `_ask()` does not handle `ConversationLimitError`. It needs every conversation, 100 by default, to be busy at the same moment |

### 6.4 What tests enforce

| Rule | Test |
| --- | --- |
| The harness imports only itself and the standard library | `test_harness_depends_only_on_itself_and_the_standard_library` |
| The voice pipeline knows contracts and no adapters | `test_pipeline_knows_contracts_and_no_adapters` |
| Neither pipeline imports skills, providers, routing or generation | `test_pipelines_leave_all_answering_to_the_harness` |
| Only the runtime and `voice/pipeline.py` import the engine | `test_only_the_runtime_provides_engines` |
| Both engines share router, skills, store and provider, and differ in the policy | `test_both_engines_share_everything_but_their_policy` |
| The browser chat works during a voice turn | `test_browser_chat_works_during_a_voice_turn` |

The first four are in `tests/unit/test_boundaries.py`, the others in `tests/integration/test_voice_conversation.py`.

**Limits of these tests:** they examine direct imports only. `backend/` imports the runtime, which imports everything, so no test prevents a route from using `runtime.conversations` or other parts for work that belongs to the harness.

### 6.5 Is the asymmetry a weakness?

**Mostly it is justified.** The pipelines differ because their work differs:

| What voice has to manage | Text |
| --- | --- |
| State between requests: a worker and a conversation for each device | The browser keeps it |
| Five stages that can each fail | One call |
| A deadline, because somebody stands in the room and waits | The user sees progress and can stop |
| Interruption by a new wake word | The connection ends, and the server cancels |
| Proof that the answer was played | Not claimed |

`VoicePipeline` is a class because it has state and a lifecycle. The text route has neither. A `TextPipeline` class today would be a constructor and one method that passes a call on, which is abstraction for symmetry only.

**Two small weaknesses were found:**

1. **The text engine is looked up, and its name was vague.** It was called `runtime.agent`, so a reader could not see that there are two engines. It is now `runtime.text_engine`.
2. **"A conversation for a channel" exists only inside the voice pipeline.** This costs nothing as long as the browser is the only text channel. A second one on the server would copy it.

### 6.6 Decisions

Decided by Kenneth on 2026-12-29, who accepted these findings.

| | Change | Decision | Effect |
| --- | --- | --- | --- |
| **A** | Rename `NexusRuntime.agent` to `text_engine` | **Done** | The two engines are visible in the code. No change in behavior |
| **B** | Move the conversation handling of `VoicePipeline._ask()` into a small class that voice and the new channel share | **Deferred** until another channel needs it, such as Telegram; see [D14](../roadmap/deferred-work.md#d14-conversations-for-further-channels) | No copy of the idle limit and the retry. Two real users show what it needs |
| **C** | A `TextPipeline` class | **Rejected** as long as symmetry is the only reason | More code, and nothing that it would make easier today |

**Confirmed on 2026-12-31:** after the audit of [Milestone 07](../specifications/milestone-07-execution-architecture.md), Kenneth decided again that no formal pipeline abstraction is needed.

**What would change this judgment:** text gets rules of its own on the server, such as a language, limits for each user, or several steps before the harness; or a second text channel is approved.

## Not implemented

| Plan | State in the code |
| --- | --- |
| Several steps in one run, with tools chosen by the model | `harness/loop.py` is empty, and `harness/tools/` has no content. A run executes one skill, **or** asks the model once for a conversation |
| Queue and priorities for models | `inference/gateway.py`, `registry.py` and `scheduler.py` are empty. A second request is refused |
| Memory that survives a restart | `memory/store.py` and `context_builder.py` are empty |
| More skills | `skills/timers/` and `skills/weather/` are empty packages |
| Telegram, a mobile app, e-mail, scheduled tasks | No code |
| Speaking before the answer is complete | Not built. Both the answer and its audio are collected first |
| A rule that uses the probabilities of all languages | They are recorded only |

## How this was checked

**Update of 2026-12-31, for `8fcd62f`:**

- **References and excerpts** were taken from the source by a script, and compared with it by a second one. Statements about code that has changed since `00a5651` were read again, and section 4 was written anew.
- **Executed:** *What time is it?*, with the real `NexusRuntime` and without HTTP, device or model. The events came in the order of 4.6.

**First version of 2026-12-29, for `00a5651`:**

- **Read:** the files that are cited, and the installed FastAPI 0.168.5, Starlette 1.11.2 and Uvicorn 0.58.0 for the statements about closing dependencies, sending tasks and disconnected clients.
- **Executed:** both example requests with the real `AgentEngine`, `PhraseRouter`, `SkillRegistry`, `DateTimeSkill`, `InMemoryConversationStore` and voice policy, and a scripted model instead of Ollama. This confirmed the order of the events, `model_busy` for the second model request, a skill during a generation, the refusal of a busy conversation, the 1024 and 80 tokens, and that a cancelled run stores nothing and gives back its place.
- **Not executed for this document:** a real browser, Donkey, Whisper, Qwen3-TTS or Ollama. Statements about them come from the code.

## See also

- [Architecture](../architecture.md)
- [Donkey: Wyoming and the voice execution flow](donkey-wyoming-voice-flow.md), for the device and its messages
- [Teachable Moment 01: the async harness](Nexus-Teachable-Moment-01-Async-Harness.md)
- [Teachable Moment 06: from model to browser](Nexus-Teachable-Moment-06-From-Model-to-Browser.md)
- [Milestone 04.3: the conversation](../specifications/milestone-04-conversation.md)
- [Why there are two engines](../specifications/milestone-04-voice.md#5-decision-a-second-agentengine)
