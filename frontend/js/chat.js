import { Conversation } from "./conversation.js";

const OUTCOMES = {
  answered: ["Answered", "good"],
  unsupported: ["Not supported", "pending"],
  failed: ["Failed", "bad"],
  refused: ["Not accepted", "bad"],
  stopped: ["Stopped", "pending"],
  unknown: ["Result unknown", "bad"],
};

const form = document.getElementById("chat-form");
const input = document.getElementById("chat-input");
const sendButton = document.getElementById("chat-send");
const stopButton = document.getElementById("chat-stop");
const transcript = document.getElementById("chat-transcript");
const empty = document.getElementById("chat-empty");
const exchangeTemplate = document.getElementById("exchange-template");

const conversation = new Conversation();
let running = null;

function describeEvent(event) {
  switch (event.type) {
    case "run_started":
      return `Run ${event.run_id.slice(0, 8)} started`;
    case "skill_started":
      return `Skill ${event.skill} started`;
    case "skill_finished":
      return `Skill ${event.skill} finished in ${(event.seconds * 1000).toFixed(1)} ms`;
    case "run_completed":
      return "Run completed";
    case "run_failed":
      return `Run failed (${event.code})`;
    default:
      return event.type;
  }
}

function addExchange(text) {
  const fragment = exchangeTemplate.content.cloneNode(true);
  const field = (name) => fragment.querySelector(`[data-field="${name}"]`);
  const exchange = {
    status: field("status"),
    reply: field("reply"),
    events: field("events"),
  };
  field("message").textContent = text;
  empty.hidden = true;
  transcript.append(fragment);
  scrollToEnd();
  return exchange;
}

function scrollToEnd() {
  transcript.scrollTop = transcript.scrollHeight;
}

function addEvent(exchange, event) {
  const item = document.createElement("li");
  item.textContent = describeEvent(event);
  if (event.run_id) item.title = `Run ${event.run_id}`;
  exchange.events.append(item);
  scrollToEnd();
}

function showOutcome(exchange, { kind, text }) {
  const [label, tone] = OUTCOMES[kind];
  exchange.status.textContent = label;
  exchange.status.dataset.tone = tone;
  exchange.reply.textContent = text;
  scrollToEnd();
}

function setRunning(controller) {
  // A disabled button loses keyboard focus, so move it first.
  if (!controller && document.activeElement === stopButton) input.focus();
  running = controller;
  sendButton.disabled = Boolean(controller);
  stopButton.disabled = !controller;
}

async function submit() {
  const text = input.value.trim();
  if (!text || running) return;
  const controller = new AbortController();
  setRunning(controller);
  input.value = "";
  const exchange = addExchange(text);
  try {
    const outcome = await conversation.send(text, controller.signal, (event) =>
      addEvent(exchange, event),
    );
    showOutcome(exchange, outcome);
    // Nothing was run, so offer the text again unless a new one was started.
    if (outcome.kind === "refused" && !input.value) input.value = text;
  } finally {
    setRunning(null);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  submit();
});

input.addEventListener("keydown", (event) => {
  // Enter also confirms text composed with an input method.
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    submit();
  }
});

stopButton.addEventListener("click", () => {
  running?.abort();
  // Safari does not focus a clicked button, so focus would be lost here.
  input.focus();
});
