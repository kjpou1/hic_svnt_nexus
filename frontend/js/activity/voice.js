// The Live Voice Trace. It shows what somebody has said, so nothing here outlives the
// view: the texts are forgotten when the trace ends, when the page is left or hidden, and
// when Nexus does not answer. They come back from Nexus, if the trace is still active.

import {
  ApiError,
  getDeviceEvents,
  getDevices,
  getVoiceTrace,
  startVoiceTrace,
  stopVoiceTrace,
} from "../shared/api.js";
import { setStatus, setText } from "../shared/dom.js";
import { clockTime } from "./format.js";
import { createStages, createTurn, describeEvent } from "./turn.js";

const ACTIVE_INTERVAL_MS = 1000;
const IDLE_INTERVAL_MS = 5000;
const SHOWN_EVENTS = 50;

const element = (id) => document.getElementById(id);
const view = element("view-activity");
const status = element("voice-status");
const problem = element("voice-problem");
const list = element("voice-turns");
const events = element("voice-events");
const buttons = { start: element("voice-start"), stop: element("voice-stop") };

// All of them. Unchanged ones stay in the document, so that text can be selected.

const shown = new Map();
/** What somebody has opened or closed; otherwise only the latest turn is open. */
const chosen = new Map();

function renderTurns(turns) {
  const ids = new Set(turns.map(({ record }) => record.turn_id));
  for (const id of shown.keys()) if (!ids.has(id)) shown.delete(id);
  for (const id of chosen.keys()) if (!ids.has(id)) chosen.delete(id);
  const focused = document.activeElement?.closest?.("[data-turn]")?.dataset.turn;
  const elements = turns.map((turn, index) => {
    const id = turn.record.turn_id;
    const open = chosen.get(id) ?? index === 0;
    const content = JSON.stringify(turn);
    const known = shown.get(id);
    if (known?.content === content) {
      known.root.open = open;
      return known.root;
    }
    const root = createTurn(turn, open);
    root.append(...createStages(turn));
    root.firstChild.addEventListener("click", () => chosen.set(id, !root.open));
    shown.set(id, { content, root });
    return root;
  });
  if (elements.length !== list.children.length || elements.some((e, i) => e !== list.children[i])) {
    list.replaceChildren(...elements);
    if (focused) shown.get(focused)?.root.firstChild.focus({ preventScroll: true });
  }
}

/** Forget everything that was said. */
function clear() {
  shown.clear();
  chosen.clear();
  list.replaceChildren();
}

function render(state) {
  const { active, available, expires_at: end, turns } = state;
  setStatus(status, active ? `On until ${clockTime(end)}` : "Off", active ? "good" : "pending");
  buttons.start.hidden = active;
  buttons.start.disabled = !available;
  buttons.stop.hidden = !active;
  setText(
    element("voice-hint"),
    !available
      ? "Voice is not enabled in the configuration."
      : !active
        ? ""
        : turns.length
          ? ""
          : "Say the wake word. If nothing appears here, the request did not reach Nexus.",
  );
  if (active) renderTurns(turns);
  else clear();
}

function showProblem(text) {
  setText(problem, text);
  problem.hidden = !text;
}

function showUnknown(error) {
  clear();
  setStatus(status, "Unknown", "pending");
  buttons.start.disabled = true;
  if (error instanceof ApiError && error.status === 403) {
    showProblem("The trace is available only on the computer that runs Nexus.");
  } else {
    showProblem("Nexus does not answer. Trying again every few seconds.");
  }
}

async function refreshEvents() {
  if (!element("voice-events-section").open) return;
  const devices = await getDevices();
  const histories = await Promise.all(
    devices.map(async ({ id }) => (await getDeviceEvents(id)).map((event) => ({ ...event, id }))),
  );
  const latest = histories
    .flat()
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
    .slice(0, SHOWN_EVENTS);
  const lines = latest.map((event) => `${clockTime(event.at)} · ${event.id} · ${describeEvent(event)}`);
  if (lines.join("\n") === [...events.children].map((item) => item.textContent).join("\n")) return;
  events.replaceChildren(
    ...lines.map((line) => {
      const item = document.createElement("li");
      item.textContent = line;
      return item;
    }),
  );
}

// Asking the backend

const isShown = () => !view.hidden && !document.hidden;
/** Counts actions, so that an older answer cannot bring back what was cleared. */
let actions = 0;
let busy = false;
let timer;

async function refresh() {
  clearTimeout(timer);
  const current = (actions += 1);
  if (!isShown()) {
    clear();
    return;
  }
  let interval = IDLE_INTERVAL_MS;
  try {
    const state = await getVoiceTrace();
    if (current !== actions) return;
    if (!busy) {
      render(state);
      if (!stopFailed) showProblem("");
    }
    if (state.active) interval = ACTIVE_INTERVAL_MS;
    await refreshEvents();
  } catch (error) {
    if (current !== actions) return;
    showUnknown(error);
  }
  if (current === actions) timer = setTimeout(refresh, interval);
}

let stopFailed = false;

async function act(work, failure) {
  if (busy) return;
  busy = true;
  clearTimeout(timer);
  actions += 1;
  for (const button of Object.values(buttons)) button.disabled = true;
  stopFailed = false;
  showProblem("");
  try {
    render(await work());
  } catch (error) {
    stopFailed = work === stopVoiceTrace;
    showProblem(error instanceof ApiError ? `${failure} ${error.message}.` : failure);
  }
  busy = false;
  buttons.stop.disabled = false;
  if (!isShown()) clear();
  refresh();
}

buttons.start.addEventListener("click", () => act(startVoiceTrace, "The trace could not be started."));
buttons.stop.addEventListener("click", () => {
  if (busy) return;
  // At once, and not only after Nexus has confirmed it.
  clear();
  act(stopVoiceTrace, "It is not known whether Nexus has ended the trace. Try again. Otherwise, it ends by itself.");
});
element("voice-events-section").addEventListener("toggle", refresh);
addEventListener("hashchange", refresh);
document.addEventListener("visibilitychange", refresh);
// Otherwise, the browser may keep the page as it was, to show it again.
addEventListener("pagehide", clear);
refresh();
