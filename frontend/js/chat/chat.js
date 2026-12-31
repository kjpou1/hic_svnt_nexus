import { Conversation } from "./conversation.js";
import { instantiate, setStatus } from "../shared/dom.js";

const OUTCOMES = {
  answered: ["Answered", "good"],
  unsupported: ["Not supported", "pending"],
  failed: ["Failed", "bad"],
  refused: ["Not accepted", "bad"],
  stopped: ["Stopped", "pending"],
  unknown: ["Result unknown", "bad"],
};

const TOOL_OUTCOMES = {
  completed: "answered",
  reported_error: "reported an error",
  not_executed: "was not executed",
  failed: "gave no usable answer",
  unknown: "gave no answer, and may have been executed",
};

// How close to the end, in pixels, still counts as reading the newest text.
const NEAR_END = 80;

const view = document.getElementById("view-chat");
const form = document.getElementById("chat-form");
const input = document.getElementById("chat-input");
const sendButton = document.getElementById("chat-send");
const stopButton = document.getElementById("chat-stop");
const scrollArea = document.getElementById("chat-scroll");
const suggestions = document.getElementById("chat-suggestions");
const chatsSection = document.getElementById("chats");
const chatList = document.getElementById("chat-list");

function describeEvent(event) {
  switch (event.type) {
    case "run_started":
      return `Run ${event.run_id.slice(0, 8)} started`;
    case "skill_started":
      return `Skill ${event.skill} started`;
    case "skill_finished":
      return `Skill ${event.skill} finished in ${(event.seconds * 1000).toFixed(1)} ms`;
    case "model_started":
      return `Model ${event.model} started`;
    case "tool_started":
      // What leaves Nexus now, so that nobody has to guess it.
      return `Calling ${event.tool} with ${JSON.stringify(event.arguments)}`;
    case "tool_finished":
      return `${event.tool ?? "Unknown tool"}: ${TOOL_OUTCOMES[event.outcome] ?? event.outcome} (${event.seconds.toFixed(1)} s)`;
    case "run_completed":
      return "Run completed";
    case "run_failed":
      return `Run failed (${event.code})`;
    default:
      return event.type;
  }
}

// Chats. Each has its own conversation, so one can work while another is shown.

function createChat() {
  const log = document.createElement("div");
  log.className = "transcript";
  log.setAttribute("role", "log");
  log.hidden = true;
  scrollArea.append(log);
  return { conversation: new Conversation(), log, draft: "", running: null, item: null };
}

// The chat without messages; there is only one, so that its draft is kept.
let blank = createChat();
let current = blank;

function showChat(chat) {
  current.draft = input.value;
  current.log.hidden = true;
  current.item?.button.removeAttribute("aria-current");
  current = chat;
  chat.log.hidden = false;
  if (chat.item) {
    chat.item.button.setAttribute("aria-current", "true");
    if (!chat.running) chat.item.state.textContent = "";
  }
  view.toggleAttribute("data-empty", !chat.item);
  setInput(chat.draft);
  updateButtons();
  scrollToEnd();
}

function openChat(chat) {
  location.hash = "chat";
  if (chat !== current) showChat(chat);
  input.focus();
}

/** List a chat under its first message. */
function listChat(chat, title) {
  const { root, field } = instantiate("chat-item-template");
  const button = root.querySelector("button");
  field("title").textContent = title;
  button.title = title;
  button.addEventListener("click", () => openChat(chat));
  chat.item = { button, state: field("state") };
  chatList.prepend(root);
  chatsSection.hidden = false;
  blank = createChat();
  showChat(chat);
}

function setRunning(chat, controller) {
  chat.running = controller;
  const finished = chat === current ? "" : "Finished";
  chat.item.state.textContent = controller ? "Working" : finished;
  if (chat === current) updateButtons();
}

function updateButtons() {
  const running = Boolean(current.running);
  // A disabled button loses keyboard focus, so move it first.
  if (!running && document.activeElement === stopButton) input.focus();
  sendButton.disabled = running;
  stopButton.disabled = !running;
}

function setInput(text) {
  input.value = text;
  fitInput();
}

function fitInput() {
  input.style.height = "auto";
  input.style.height = `${input.scrollHeight}px`;
}

function scrollToEnd() {
  scrollArea.scrollTop = scrollArea.scrollHeight;
}

/** Apply a change to a chat; follow its end unless the user has scrolled away. */
function update(chat, change) {
  const { scrollHeight, scrollTop, clientHeight } = scrollArea;
  const following = scrollHeight - scrollTop - clientHeight < NEAR_END;
  change();
  if (chat === current && following) scrollToEnd();
}

// Exchanges

function addExchange(chat, text) {
  const { root, field } = instantiate("exchange-template");
  field("message").textContent = text;
  chat.log.append(root);
  scrollToEnd();
  return {
    status: field("status"),
    draft: field("draft"),
    reply: field("reply"),
    details: field("details"),
    summary: field("summary"),
    events: field("events"),
    started: performance.now(),
  };
}

function addEvent(exchange, event) {
  // Text in progress, which may still turn out to be incomplete.
  if (event.type === "answer_delta") {
    exchange.draft.append(event.text);
    return;
  }
  // The model said this before it used a tool, so it was not the answer.
  if (event.type === "tool_started" || event.type === "tool_finished") exchange.draft.textContent = "";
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
    // Nothing was run, so offer the text again unless a new one was started.
    if (outcome.kind === "refused") {
      if (chat !== current) chat.draft ||= text;
      else if (!input.value) setInput(text);
    }
  } finally {
    setRunning(chat, null);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  submit(input.value.trim());
});

input.addEventListener("input", fitInput);

input.addEventListener("keydown", (event) => {
  // Enter also confirms text composed with an input method.
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    submit(input.value.trim());
  }
});

stopButton.addEventListener("click", () => {
  current.running?.abort();
  // Safari does not focus a clicked button, so focus would be lost here.
  input.focus();
});

suggestions.addEventListener("click", ({ target }) => {
  const suggestion = target.closest("button");
  if (!suggestion) return;
  // The suggestions disappear, and a draft would be lost with a focused button.
  input.focus();
  submit(suggestion.textContent);
});

document.getElementById("chat-new").addEventListener("click", () => {
  openChat(blank);
});

current.log.hidden = false;
