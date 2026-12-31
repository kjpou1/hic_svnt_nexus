# Nexus execution flow: two pipelines, one harness

**Date:** 2026-12-29  
**Describes:** the source code at `00a5651`, with one later change: `NexusRuntime.agent` is now called `text_engine`. The line numbers are the same for both. **Not updated here:** since [Milestone 05](../specifications/milestone-05-spoken-datetime.md#one-response-two-representations), a response may also have a `spoken_text`, which voice prefers. Since [Milestone 06](../adr/0010-composable-routing.md), a router returns a `RouteDecision` instead of a `SkillCall` or `None`, and the runtime wraps `PhraseRouter` in a `CompositeRouter`. **The current routing is in the [architecture](../architecture.md#one-request-from-routing-to-execution).**  
**Kind of evidence:** reading the code. The excerpts were copied from the files by a script. What was also executed is listed in [How this was checked](#how-this-was-checked).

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
    participant R as PhraseRouter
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
    alt a phrase matches
        R-->>E: SkillCall
        E-->>JS: skill_started
        E->>X: execute(arguments, context)
        X-->>E: SkillResult
        E-->>JS: skill_finished
    else no phrase matches
        R-->>E: None
        E->>X: stream(InferenceRequest)
        X-->>E: InferenceStarted
        E-->>JS: model_started
        loop each piece of text
            X-->>E: TextDelta
            E-->>JS: answer_delta
        end
        X-->>E: InferenceFinished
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
| Runtime | `main()`, `_serve()` | shell → `create_app()` → `uvicorn.run()` | arguments → a running process |

`nexus` is defined in `pyproject.toml` as `hic_svnt_nexus.__main__:main`. The settings are loaded and checked first. An invalid configuration ends the program before a server exists.

[`__main__.py:55-69`](../../src/hic_svnt_nexus/__main__.py#L55-L69)

```python
try:
    app = create_app(settings, DEFAULT_ENV_FILE, source)
except (InferenceActivationError, VoiceActivationError) as err:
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

[`backend/app.py:49-54`](../../src/hic_svnt_nexus/backend/app.py#L49-L54), [`backend/app.py:64`](../../src/hic_svnt_nexus/backend/app.py#L64)

```python
runtime = NexusRuntime(settings, env_file)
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

[`core/runtime.py:83-94`](../../src/hic_svnt_nexus/core/runtime.py#L83-L94)

```python
profile = _check_inference(settings) if settings.inference.enabled else None
voice = check_voice(settings)
# The only settings that may change later. Replaced as a whole; see ``VoiceTuning``.
self.tuning = create_tuning(settings)
if profile is not None or settings.voice.stt or settings.voice.tts:
    # Shared by all exchanges, so it is closed only when the runtime stops.
    self._inference_client = create_inference_client()
    if profile is not None:
        provider = _create_provider(self._inference_client, profile)
    self.speech_to_text, self.text_to_speech = create_speech_services(
        self._inference_client, settings, voice
    )
```

Then the parts of the harness:

[`core/runtime.py:99-102`](../../src/hic_svnt_nexus/core/runtime.py#L99-L102)

```python
self.conversations = InMemoryConversationStore(
    max_conversations=assistant.max_conversations, max_turns=assistant.max_turns
)
skills = [DateTimeSkill(assistant.timezone)]
```

### 1.4 The two engines

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Runtime | `NexusRuntime.__init__()` | runtime → `AgentEngine()`, twice | shared parts and one policy → `AgentEngine` |

This is the most important excerpt of the document. `partial` fixes everything that both engines share, so each call can differ **only** in the policy:

[`core/runtime.py:107-118`](../../src/hic_svnt_nexus/core/runtime.py#L107-L118)

```python
# An engine has no state of its own, so all others share these parts.
create_engine = partial(
    AgentEngine,
    PhraseRouter(PHRASES),
    SkillRegistry(skills),
    self.conversations,
    step_timeout=assistant.step_timeout,
    max_text_length=assistant.max_message_length,
    provider=provider,
    observer=self._observe,
)
self.text_engine = create_engine(generation=_generation_policy(settings.inference))
```

`PhraseRouter(PHRASES)` and `SkillRegistry(skills)` are evaluated once, when `partial` is built. Both engines therefore get the same objects, and not equal copies.

The second engine is created directly in the constructor call of the voice pipeline:

[`core/runtime.py:125-139`](../../src/hic_svnt_nexus/core/runtime.py#L125-L139)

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
    )
```

**Without `voice.enabled` there is only one engine,** because the second one is created inside this `if`.

The policies:

[`core/runtime.py:359-366`](../../src/hic_svnt_nexus/core/runtime.py#L359-L366)

```python
def _generation_policy(inference: InferenceConfig) -> GenerationPolicy:
    return GenerationPolicy(
        inference.system_prompt, inference.max_output_tokens, inference.max_history_characters
    )


def _voice_policy(inference: InferenceConfig) -> GenerationPolicy:
    return replace(_VOICE_GENERATION, max_history_characters=inference.max_history_characters)
```

| Field of `GenerationPolicy` | Text | Voice |
| --- | --- | --- |
| `system_prompt` | `inference.system_prompt` from the settings | Fixed in the code: [`core/runtime.py:53-65`](../../src/hic_svnt_nexus/core/runtime.py#L53-L65) |
| `max_output_tokens` | From the settings, 1024 by default | 80 |
| `max_history_characters` | From the settings | The same setting |
| `language_instructions` | None | English, Italian, Spanish |

### 1.5 How each pipeline gets its engine

| | How | Where |
| --- | --- | --- |
| **Voice** | Injected: a constructor argument | [`voice/pipeline.py:275-294`](../../src/hic_svnt_nexus/voice/pipeline.py#L275-L294) |
| **Text** | Looked up: the route receives the whole runtime and reads `runtime.text_engine` | [`backend/routes/conversations.py:41-47`](../../src/hic_svnt_nexus/backend/routes/conversations.py#L41-L47) |

### 1.6 Devices

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Runtime, then device adapter | `DeviceManager.__init__()` | runtime → `WyomingSession()` for each device | configurations and `accept` → sessions |

[`core/runtime.py:140-145`](../../src/hic_svnt_nexus/core/runtime.py#L140-L145)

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
| Runtime | `runtime_lifespan()`, `NexusRuntime.start()`, `.stop()` | Uvicorn → lifespan → runtime | none → running tasks |

[`backend/lifespan.py:16-22`](../../src/hic_svnt_nexus/backend/lifespan.py#L16-L22)

```python
@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    try:
        await runtime.start()
        yield
    finally:
        await runtime.stop()
```

`start()` begins the background work. For voice, that is one supervised worker for each device:

[`core/runtime.py:160-170`](../../src/hic_svnt_nexus/core/runtime.py#L160-L170)

```python
for writer in self._record_writers:
    writer.start()
self.diagnostics.start()
self._supervisor.start("event-log", self._log_events)
self._supervisor.start("device-history", self._keep_events)
if self._voice is not None:
    for device in self.settings.devices:
        self._supervisor.start(f"voice:{device.id}", partial(self._voice.run, device.id))
    _LOGGER.info("Voice is enabled: speech after a wake word is sent to the services")
    _LOGGER.info("Voice settings: %s", self.tuning.describe())
self.devices.start()
```

`stop()` goes in the opposite direction, and its order is deliberate ([`core/runtime.py:173-204`](../../src/hic_svnt_nexus/core/runtime.py#L173-L204)): voice turns first, while devices are still connected; then the supervised tasks; then the HTTP client; and storage last, so that the turns that were just ended are stored too.

### 1.8 Shared or separate

| Object | How many | Created by | Ends |
| --- | --- | --- | --- |
| `NexusRuntime` | 1 | `create_app()` | With the lifespan |
| `httpx.AsyncClient` | 1, if inference or speech is configured | Runtime | `NexusRuntime.stop()` |
| `OllamaProvider` | 1, **shared by both engines** | Runtime | Has nothing to close |
| `InMemoryConversationStore` | 1, **shared** | Runtime | With the process; nothing is saved |
| `PhraseRouter`, `SkillRegistry`, `DateTimeSkill` | 1 each, **shared** | Runtime | With the process |
| `AgentEngine` | **2**, or 1 without voice | Runtime | Has nothing to close |
| `GenerationPolicy` | **2** | Runtime | Immutable |
| `WhisperTranscriber`, `QwenSynthesizer` | 1 each, shared by voice and the Experiment Lab | `create_speech_services()` | Have nothing to close |
| `VoicePipeline` | 0 or 1, for all devices | Runtime | `VoicePipeline.stop()` |
| `WyomingSession` | 1 for each device | `DeviceManager` | Its supervised task |
| Conversation | 1 for each browser chat and each device | The store, on request | Discarded when the store is full |
| Run, lease, `ModelCall` | 1 for each request | Engine | With the request |

## 2. Text pipeline

### 2.1 The browser submits

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline, browser part | `submit()` | form event → `Conversation.send()` | text → `{kind, text}` |

[`frontend/js/chat/chat.js:175-187`](../../frontend/js/chat/chat.js#L175-L187)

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

`validated()` ([`frontend/js/chat/events.js:22-44`](../../frontend/js/chat/events.js#L22-L44)) refuses events that are malformed, out of order or from another run.

### 2.3 The request over HTTP

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline, browser part | `sendMessage()` | `Conversation.send()` → `fetch` → `readJsonLines()` | ID, text → async generator of events |

[`frontend/js/shared/api.js:99-108`](../../frontend/js/shared/api.js#L99-L108)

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
        async with runtime.agent.open_run(request) as events:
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

[`backend/routes/conversations.py:75-94`](../../src/hic_svnt_nexus/backend/routes/conversations.py#L75-L94)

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
        yield json.dumps(asdict(event)) + "\n"
```

Each event becomes one line as soon as it exists. `LimitedStreamingResponse` ([`backend/streaming.py:38-56`](../../src/hic_svnt_nexus/backend/streaming.py#L38-L56)) gives up if the client does not accept a piece within `backend.send_timeout`, 10 s by default. Otherwise, a stuck browser would keep the conversation and the model busy.

### 2.8 Showing the answer

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Text pipeline, browser part | `addEvent()`, `showOutcome()` | `Conversation.send()` → DOM | event → visible text |

[`frontend/js/chat/chat.js:151-173`](../../frontend/js/chat/chat.js#L151-L173)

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

[`voice/pipeline.py:298-310`](../../src/hic_svnt_nexus/voice/pipeline.py#L298-L310)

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

[`voice/pipeline.py:367-379`](../../src/hic_svnt_nexus/voice/pipeline.py#L367-L379)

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

[`voice/pipeline.py:483-493`](../../src/hic_svnt_nexus/voice/pipeline.py#L483-L493)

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

[`voice/pipeline.py:494-501`](../../src/hic_svnt_nexus/voice/pipeline.py#L494-L501)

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

[`voice/pipeline.py:572-586`](../../src/hic_svnt_nexus/voice/pipeline.py#L572-L586)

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

[`voice/pipeline.py:534-548`](../../src/hic_svnt_nexus/voice/pipeline.py#L534-L548)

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

[`voice/pipeline.py:550-569`](../../src/hic_svnt_nexus/voice/pipeline.py#L550-L569)

```python
async def _run(
    self, turn: _Turn, conversation: ConversationId, transcript: Transcript
) -> RunCompleted | RunFailed:
    client = ClientId(turn.request.device_id)
    terminal: RunCompleted | RunFailed | None = None
    request = RunRequest(conversation, client, transcript.text, language=transcript.language)
    turn.note("submitted", request.text)
    async with self._engine.open_run(request) as events:
        async for event in events:
            if isinstance(event, RunStarted):
                turn.run_id = event.run_id
            elif isinstance(event, SkillStarted):
                turn.skill = event.skill
            elif isinstance(event, ModelStarted):
                turn.provider, turn.model = event.provider, event.model
            elif isinstance(event, RunCompleted | RunFailed):
                terminal = event
    if terminal is None:
        raise RuntimeError("the run ended without a result")
    return terminal
```

Compare this with [2.5](#25-the-heart-of-the-text-pipeline). It is the same method and the same type, with two differences: the client is the device, and **the language is given**. The pipeline ignores `AnswerDelta` and `SkillFinished`, because it speaks only complete answers.

### 3.9 The text to speak

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice pipeline | `_reply()` | `_converse()` → `FIXED_REPLIES` | result, detected language → text, language |

[`voice/pipeline.py:589-597`](../../src/hic_svnt_nexus/voice/pipeline.py#L589-L597)

```python
def _reply(result: RunCompleted | RunFailed, detected: str) -> tuple[str, str]:
    """Return what to say, and its language."""
    if isinstance(result, RunFailed):
        return FIXED_REPLIES[detected][result.code], detected
    response = result.response
    if response.outcome == "unsupported":
        return FIXED_REPLIES[detected]["unsupported"], detected
    # A skill answers in the language of the phrase, which may have been detected wrongly.
    return response.text, response.language or detected
```

Failures and "unsupported" are spoken in the language of the turn, from a fixed table ([`voice/texts.py:13-44`](../../src/hic_svnt_nexus/voice/texts.py#L13-L44)). A reply of more than 300 characters is not spoken at all, and the failure tone is played instead.

### 3.10 Speech synthesis

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Voice contract, then adapter | `collect_speech()`, `QwenSynthesizer.synthesize()` | turn task → `SpeechService.exchange()` → HTTP | text, language → `Speech` |

[`voice/speech.py:135-145`](../../src/hic_svnt_nexus/voice/speech.py#L135-L145)

```python
pcm = bytearray()
async with aclosing(tts.synthesize(text, language)) as pieces:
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

[`voice/pipeline.py:467-480`](../../src/hic_svnt_nexus/voice/pipeline.py#L467-L480)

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

[`voice/pipeline.py:424-433`](../../src/hic_svnt_nexus/voice/pipeline.py#L424-L433)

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

### 4.1 Before the paths divide

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Harness | `AgentEngine.open_run()`, `._admit()` | either pipeline → `ConversationStore.claim()` | `RunRequest` → `AsyncGenerator[RunEvent]` |

[`harness/engine.py:142-143`](../../src/hic_svnt_nexus/harness/engine.py#L142-L143), [`harness/engine.py:149-151`](../../src/hic_svnt_nexus/harness/engine.py#L149-L151), [`harness/engine.py:155-175`](../../src/hic_svnt_nexus/harness/engine.py#L155-L175)

```python
@asynccontextmanager
async def open_run(self, request: RunRequest) -> AsyncGenerator[AsyncGenerator[RunEvent]]:
    # ...
    try:
        text, lease = self._admit(request)
    except (InvalidRequestError, ConversationNotFoundError, ConversationBusyError) as err:
        # ...
        raise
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
        )
        async with aclosing(self._execute(context, lease, recording)) as events:
            yield events
    finally:
        lease.release()
        # Nothing here awaits, so a cancellation cannot prevent the report.
        if recording is not None:
            self._report(recording.finish())
```

Entering checks the message and claims the conversation. Leaving releases it, whatever happened.

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Harness | `AgentEngine._execute()` | `open_run()` → `PhraseRouter.route()` | `RunContext` → `SkillCall` or `None` |

[`harness/engine.py:200-222`](../../src/hic_svnt_nexus/harness/engine.py#L200-L222)

```python
run_id, clock = context.run_id, recording.clock
yield RunStarted(run_id, context.conversation_id)
terminal: RunCompleted | RunFailed
try:
    began = clock.elapsed()
    try:
        call = await self._route(context)
    finally:
        recording.route = clock.step("route", began)
    if call is None:
        if self._provider is None:
            response = AssistantResponse(UNSUPPORTED_TEXT, "unsupported")
        else:
            model_call = ModelCall(self._provider, context, self._generation, clock)
            try:
                async with aclosing(model_call.events()) as events:
                    async for event in events:
                        yield event
            finally:
                recording.model_call = model_call.record
            # The provider has released its resources by now.
            response = AssistantResponse(model_call.answer, "answered")
    else:
```

**Line 209 is where the two paths divide.** `call` is the decision of the router.

### 4.2 "What time is it?"

| # | What happens | Source | Belongs to |
| --- | --- | --- | --- |
| 1 | `normalize()` makes it `what time is it` | [`harness/router.py:46-49`](../../src/hic_svnt_nexus/harness/router.py#L46-L49) | Harness |
| 2 | The English rule for `time` matches the **whole** text | [`harness/router.py:38-43`](../../src/hic_svnt_nexus/harness/router.py#L38-L43), [`skills/datetime/phrases.py:53-54`](../../src/hic_svnt_nexus/skills/datetime/phrases.py#L53-L54) | Harness, with phrases of the skill |
| 3 | The result is `SkillCall("datetime", {"query": "time"}, "en")` | [`skills/datetime/phrases.py:22-24`](../../src/hic_svnt_nexus/skills/datetime/phrases.py#L22-L24) | Skill |
| 4 | `SkillStarted` | [`harness/engine.py:223`](../../src/hic_svnt_nexus/harness/engine.py#L223) | Harness |
| 5 | The registry finds the skill, which gets a copy of the arguments, and a context with the response language | [`harness/engine.py:255-261`](../../src/hic_svnt_nexus/harness/engine.py#L255-L261) | Harness |
| 6 | `DateTimeSkill.execute()` returns `SkillResult("It is 14:05.", "en")` | [`skills/datetime/skill.py:116-125`](../../src/hic_svnt_nexus/skills/datetime/skill.py#L116-L125) | Skill |
| 7 | `SkillFinished`, then the shared end | [`harness/engine.py:229-230`](../../src/hic_svnt_nexus/harness/engine.py#L229-L230) | Harness |

[`harness/engine.py:222-230`](../../src/hic_svnt_nexus/harness/engine.py#L222-L230)

```python
else:
    yield SkillStarted(run_id, call.skill)
    began = clock.elapsed()
    try:
        result = await self._execute_skill(call, context)
    finally:
        recording.skill = clock.step(call.skill, began)
    yield SkillFinished(run_id, call.skill, recording.skill.seconds)
    response = AssistantResponse(result.text, "answered", call.skill, result.language)
```

The model is not involved. So the policy, the only difference between the engines, has no effect, and both pipelines get the same answer.

Matching the whole text is deliberate: "What time is it in Tokyo?" does not match, and goes to the model.

### 4.3 "What is the capital of Portugal?"

| # | What happens | Source | Belongs to |
| --- | --- | --- | --- |
| 1 | No rule matches, so `route()` returns `None` | [`harness/router.py:43`](../../src/hic_svnt_nexus/harness/router.py#L43) | Harness |
| 2 | `ModelCall` builds the request from policy, history and message | [`harness/generation.py:60-68`](../../src/hic_svnt_nexus/harness/generation.py#L60-L68) | Harness |
| 3 | `OllamaProvider.stream()` takes a place, or raises `busy` | [`inference/llm/ollama.py:106-109`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L106-L109) | Adapter |
| 4 | `InferenceStarted` becomes `ModelStarted` | [`harness/generation.py:170-172`](../../src/hic_svnt_nexus/harness/generation.py#L170-L172) | Harness |
| 5 | `POST /api/chat`; each line of the answer becomes a `TextDelta` | [`inference/llm/ollama.py:126-149`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L126-L149) | Adapter |
| 6 | Each `TextDelta` becomes an `AnswerDelta` | [`harness/generation.py:173-178`](../../src/hic_svnt_nexus/harness/generation.py#L173-L178) | Harness |
| 7 | `InferenceFinished`, after the place was given back | [`inference/llm/ollama.py:172-174`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L172-L174) | Adapter |
| 8 | The answer must be complete and not empty | [`harness/generation.py:186-191`](../../src/hic_svnt_nexus/harness/generation.py#L186-L191) | Harness |

[`harness/generation.py:60-68`](../../src/hic_svnt_nexus/harness/generation.py#L60-L68)

```python
def build_request(context: RunContext, policy: GenerationPolicy) -> InferenceRequest:
    """Combine the system prompt, earlier turns and the current message."""
    instruction = policy.language_instructions.get(context.language or "")
    prompt = f"{policy.system_prompt} {instruction}" if instruction else policy.system_prompt
    messages = [Message("system", prompt)]
    for turn in select_history(context.history, policy.max_history_characters):
        messages += Message("user", turn.user), Message("assistant", turn.assistant)
    messages.append(Message("user", context.text))
    return InferenceRequest(tuple(messages), GenerationOptions(policy.max_output_tokens))
```

This is the only place where the two engines differ. Voice adds "The user now speaks English. …" to its system prompt and allows 80 tokens.

If inference is not configured, `provider` is `None`, and the answer is the fixed "unsupported" text.

### 4.4 Where the paths meet again

| Belongs to | Class and function | Caller → callee | Input → output |
| --- | --- | --- | --- |
| Harness | `AgentEngine._execute()` | → `ConversationLease.commit()` → consumer | `AssistantResponse` → `RunCompleted` |

[`harness/engine.py:231-250`](../../src/hic_svnt_nexus/harness/engine.py#L231-L250)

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

### 4.5 Events of both paths

| | Skill | Model |
| --- | --- | --- |
| Success | `run_started`, `skill_started`, `skill_finished`, `run_completed` | `run_started`, `model_started`, `answer_delta` × n, `run_completed` |
| Failure | …, `run_failed` | …, `run_failed` |

### 4.6 Contracts and implementations

| Contract | Defined in | Implementation | Chosen by |
| --- | --- | --- | --- |
| `Router` | [`harness/router.py:12-17`](../../src/hic_svnt_nexus/harness/router.py#L12-L17) | `PhraseRouter` | Runtime |
| `SkillLookup` | [`harness/skill.py:49-52`](../../src/hic_svnt_nexus/harness/skill.py#L49-L52) | `SkillRegistry` | Runtime |
| `Skill` | [`harness/skill.py:30-46`](../../src/hic_svnt_nexus/harness/skill.py#L30-L46) | `DateTimeSkill`, the only one | Runtime |
| `ConversationStore`, `ConversationLease` | [`harness/context.py:69-92`](../../src/hic_svnt_nexus/harness/context.py#L69-L92) | `InMemoryConversationStore`, `_Lease` | Runtime |
| `InferenceProvider` | [`harness/inference.py:159-183`](../../src/hic_svnt_nexus/harness/inference.py#L159-L183) | `OllamaProvider` | Runtime |
| `RunObserver` | [`harness/records.py:123-125`](../../src/hic_svnt_nexus/harness/records.py#L123-L125) | `NexusRuntime._observe` | Runtime |
| `VoiceRequest` | [`devices/base.py:149-192`](../../src/hic_svnt_nexus/devices/base.py#L149-L192) | `_Request` | Device adapter |
| `SpeechToText`, `TextToSpeech` | [`voice/speech.py:97-125`](../../src/hic_svnt_nexus/voice/speech.py#L97-L125) | `WhisperTranscriber`, `QwenSynthesizer` | `core/speech.py` |
| `VoiceActivityDetector` | [`voice/vad.py:7-20`](../../src/hic_svnt_nexus/voice/vad.py#L7-L20) | `WebRtcDetector` | `core/speech.py` |
| `ContentSink` | [`voice/content.py:39-46`](../../src/hic_svnt_nexus/voice/content.py#L39-L46) | `VoiceTrace`, `DiagnosticStore` | Runtime |

These are Python protocols: an implementation has the right methods and does not inherit from the contract. `AgentEngine` itself has no protocol. Both pipelines use the class.

## 5. Concurrency and asynchronous execution

### 5.1 One event loop

Everything above runs in one thread and one event loop. Tasks take turns, and one continues until it reaches an `await` that really has to wait. So code without `await` cannot be interrupted by another task. Nexus uses this instead of locks:

[`inference/llm/ollama.py:106-109`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L106-L109)

```python
# No await between the check and the change, so no other task can interfere.
if self._active >= self._max_active:
    raise InferenceError("busy")
self._active += 1
```

The exceptions are blocking work with files. It has threads of its own: `BackgroundWriter` for records and diagnostics ([`observability/background.py:65-78`](../../src/hic_svnt_nexus/observability/background.py#L65-L78)), and others for reading Activity and for settings. FastAPI also calls `get_runtime()` in a thread, because it is not a coroutine; it only returns the runtime.

Speech detection and the conversion of audio have no `await`. They run on the event loop in small pieces. This document has not measured how long they take.

### 5.2 Who creates tasks

| Task | Created in | Lives |
| --- | --- | --- |
| One for each HTTP request | Uvicorn | Until the response has ended |
| One more for sending a streamed response | Starlette | The same |
| `event-log`, `device-history` | [`core/runtime.py:163-164`](../../src/hic_svnt_nexus/core/runtime.py#L163-L164) | As long as Nexus runs |
| `voice:<device>`, the worker | [`core/runtime.py:167`](../../src/hic_svnt_nexus/core/runtime.py#L167) | As long as Nexus runs |
| `device:<device>`, the session | [`devices/manager.py:30-33`](../../src/hic_svnt_nexus/devices/manager.py#L30-L33) | As long as Nexus runs |
| `<device>:reader`, `heartbeat`, `voice`, `watch` | [`devices/wyoming/session.py:257-265`](../../src/hic_svnt_nexus/devices/wyoming/session.py#L257-L265) | One connection |
| `voice-turn:<device>` | [`voice/pipeline.py:369-371`](../../src/hic_svnt_nexus/voice/pipeline.py#L369-L371) | One voice turn |
| An unnamed one that waits for the request to be closed | [`voice/pipeline.py:372`](../../src/hic_svnt_nexus/voice/pipeline.py#L372) | One voice turn |
| `voice-refusal:<device>` | [`voice/pipeline.py:325-327`](../../src/hic_svnt_nexus/voice/pipeline.py#L325-L327) | While requests are refused |

**The harness creates no task.** A run executes in whatever task asks for its events: for voice the turn task, for text the task that sends the response.

### 5.3 Asynchronous generators

A generator does nothing until somebody asks for the next value. Then it runs to its next `yield` and stands still again. A model answer passes through a chain of them:

```text
Text:   Ollama ─▶ read_ndjson ─▶ OllamaProvider.stream ─▶ ModelCall.events ─▶ AgentEngine._execute ─▶ _encode ─▶ HTTP
Voice:  Ollama ─▶ read_ndjson ─▶ OllamaProvider.stream ─▶ ModelCall.events ─▶ AgentEngine._execute ─▶ VoicePipeline._run
```

The last one pulls. If the browser reads slowly, `_encode` is not asked for more, and the whole chain stands still up to Ollama. That is why delivery has a time limit ([2.7](#27-streaming-the-events)).

Each level closes the one below it with `aclosing`, so cleaning up does not depend on the garbage collector.

### 5.4 Browser and Donkey at the same time

| Situation | Result | Decided in |
| --- | --- | --- |
| Both ask for the time | Both run; they share nothing that can be taken | |
| One waits for the model, the other asks for the time | The time is answered at once | |
| **Both need the model** | **The second one fails with `model_busy`. It does not wait** | [`inference/llm/ollama.py:107-108`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L107-L108) |
| Two messages in the same conversation | The second is refused: 409 in the browser | [`memory/conversations.py:68-69`](../../src/hic_svnt_nexus/memory/conversations.py#L68-L69) |
| Two Donkeys need Whisper or Qwen3-TTS at once | The second turn fails with `busy`, and the tone is played | [`inference/speech.py:55-58`](../../src/hic_svnt_nexus/inference/speech.py#L55-L58) |
| A new wake word during a turn | The old turn is cancelled, and then the new one begins | [`voice/pipeline.py:365-386`](../../src/hic_svnt_nexus/voice/pipeline.py#L365-L386) |

For `model_busy`, the browser shows a failed run. The Donkey says "The language model is busy. Try again in a moment." in the language of the turn. The limit is `max_concurrent_generations`, 1 by default ([`core/config.py:192`](../../src/hic_svnt_nexus/core/config.py#L192)). It is a limit of the **shared** provider, so two engines do not mean two generations. This is a [known limitation](../roadmap/deferred-work.md#d15-shared-access-to-the-model).

**A conversation is claimed, not locked.** `claim()` never waits. It returns a lease or refuses. A lease that is released twice cannot end the claim of a newer run ([`memory/conversations.py:38-41`](../../src/hic_svnt_nexus/memory/conversations.py#L38-L41)).

The store is shared, but each conversation has its own ID. The separation of browser and Donkey rests on that ID, and not on a check of the client.

### 5.5 Cancellation

Cancelling a task raises `CancelledError` at the `await` where it stands. It then travels outwards through every `finally`:

| Level | What it does |
| --- | --- |
| `OllamaProvider.stream()` | Closes the HTTP response and gives back its place: [`inference/llm/ollama.py:152-155`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L152-L155), [`inference/llm/ollama.py:172-173`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L172-L173) |
| `ModelCall.events()` | Records the measurements |
| `AgentEngine._execute()` | Stores nothing. `except Exception` does not catch `CancelledError` |
| `AgentEngine.open_run()` | Releases the conversation and reports a run that was `cancelled`: [`harness/engine.py:171-175`](../../src/hic_svnt_nexus/harness/engine.py#L171-L175) |
| Pipeline | See below |

| Cause | How it reaches the run |
| --- | --- |
| Stop button, or the tab is closed | The connection ends → Starlette cancels the sending task → the run is cancelled |
| A new wake word, or the device is lost | The request is closed → the worker cancels the turn task → the run is cancelled |
| 25 s are over | `asyncio.timeout` cancels the current step → the run is cancelled → the pipeline plays the tone |
| Nexus stops | `VoicePipeline.stop()` cancels turns; Uvicorn gives open requests 5 s |

`_limit()` distinguishes a cancelled **run** from something that was cancelled **inside** a skill ([`harness/engine.py:263-278`](../../src/hic_svnt_nexus/harness/engine.py#L263-L278)). Only the second one is a failure of the skill.

A turn that ignores its cancellation blocks its device: new requests get an error until it has ended ([`voice/pipeline.py:380-385`](../../src/hic_svnt_nexus/voice/pipeline.py#L380-L385)). So a device never has two turns at work.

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
| **Module** | [`backend/routes/conversations.py:1-94`](../../src/hic_svnt_nexus/backend/routes/conversations.py#L1-L94) | [`voice/pipeline.py:1-597`](../../src/hic_svnt_nexus/voice/pipeline.py#L1-L597) |
| **Class** | **None.** Functions `open_run`, `send_message`, `_encode` | `VoicePipeline`, with `_Device` and `_Turn` |
| **Entry point** | `POST /api/conversations/{id}/messages` | `VoicePipeline.accept(VoiceRequest)` |
| **Begins** | HTTP request | Request after a wake word |
| **Ends** | The last event was sent, or the client has gone | Playback was acknowledged or given up, and the turn recorded |
| **Created by** | FastAPI, for each request | `NexusRuntime.__init__()`, once |
| **Lifecycle** | One HTTP request | One worker for each device, started and stopped by the runtime |
| **Gets its engine** | Reads `runtime.text_engine` | Constructor argument |
| **`RunRequest`** | [`backend/routes/conversations.py:45`](../../src/hic_svnt_nexus/backend/routes/conversations.py#L45) | [`voice/pipeline.py:555`](../../src/hic_svnt_nexus/voice/pipeline.py#L555) |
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

**7. Is logic duplicated?** Nothing significant:

| Overlap | Judgment |
| --- | --- |
| Both create a `RunRequest` and loop over events | A few lines each, with different purposes |
| Both handle "not found" and "busy" | Different reactions: an HTTP status, or a new conversation and the tone |
| English failure sentences in [`harness/engine.py:53-62`](../../src/hic_svnt_nexus/harness/engine.py#L53-L62) and [`voice/texts.py:14-23`](../../src/hic_svnt_nexus/voice/texts.py#L14-L23) | Similar texts in two places. Voice needs three languages. They can drift apart |
| All conversations in use | The browser gets a clear 503. Voice reports `internal_error`, because `_ask()` does not handle `ConversationLimitError`. It needs every conversation, 100 by default, to be busy at the same moment |

### 6.4 What tests enforce

| Rule | Test |
| --- | --- |
| The harness imports only itself and the standard library | `test_harness_depends_only_on_itself_and_the_standard_library` |
| The voice pipeline knows contracts and no adapters | `test_pipeline_knows_contracts_and_no_adapters` |
| Neither pipeline imports skills, providers, routing or generation | `test_pipelines_leave_all_answering_to_the_harness` * |
| Only the runtime and `voice/pipeline.py` import the engine | `test_only_the_runtime_provides_engines` * |
| Both engines share router, skills, store and provider, and differ in the policy | `test_both_engines_share_everything_but_their_policy` |
| The browser chat works during a voice turn | `test_browser_chat_works_during_a_voice_turn` |

The first four are in `tests/unit/test_boundaries.py`, the others in `tests/integration/test_voice_conversation.py`. Those marked * were written on 2026-12-29 and are newer than `00a5651`, like the new name of the text engine.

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

**What would change this judgment:** text gets rules of its own on the server, such as a language, limits for each user, or several steps before the harness; or a second text channel is approved.

## Not implemented

| Plan | State in the code |
| --- | --- |
| Several steps in one run, with tools chosen by the model | `harness/loop.py` is empty (`harness/policies.py` has the languages of skills since Milestone 05), `harness/tools/` has no content. A run executes one skill **or** one model call |
| Queue and priorities for models | `inference/gateway.py`, `registry.py` and `scheduler.py` are empty. A second request is refused |
| Memory that survives a restart | `memory/store.py` and `context_builder.py` are empty |
| More skills | `skills/timers/` and `skills/weather/` are empty packages |
| Telegram, a mobile app, e-mail, scheduled tasks | No code |
| Speaking before the answer is complete | Not built. Both the answer and its audio are collected first |
| A rule that uses the probabilities of all languages | They are recorded only |

## How this was checked

- **Read:** the files that are cited, and the installed FastAPI 0.168.5, Starlette 1.11.2 and Uvicorn 0.58.0 for the statements about closing dependencies, sending tasks and disconnected clients.
- **Executed:** both example requests with the real `AgentEngine`, `PhraseRouter`, `SkillRegistry`, `DateTimeSkill`, `InMemoryConversationStore` and voice policy, and a scripted model instead of Ollama. This confirmed the order of the events in 4.5, `model_busy` for the second model request, a skill during a generation, the refusal of a busy conversation, the 1024 and 80 tokens, and that a cancelled run stores nothing and gives back its place.
- **Not executed for this document:** a real browser, Donkey, Whisper, Qwen3-TTS or Ollama. Statements about them come from the code.

## See also

- [Architecture](../architecture.md)
- [Donkey: Wyoming and the voice execution flow](donkey-wyoming-voice-flow.md), for the device and its messages
- [Teachable Moment 01: the async harness](Nexus-Teachable-Moment-01-Async-Harness.md)
- [Teachable Moment 06: from model to browser](Nexus-Teachable-Moment-06-From-Model-to-Browser.md)
- [Milestone 04.3: the conversation](../specifications/milestone-04-conversation.md)
- [Why there are two engines](../specifications/milestone-04-voice.md#5-decision-a-second-agentengine)
