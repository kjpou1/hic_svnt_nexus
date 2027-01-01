// The flowchart of one request or voice turn. See trace.js for what it shows. It never asks for
// anything that was said: the voice turn comes from the list, which has no texts.

import { describeStep } from "./calls.js";
import { duration } from "./format.js";
import { traceRequest, traceTurn } from "./trace.js";
import { createTurnLookup } from "./turn-lookup.js";

const SVG = "http://www.w3.org/2000/svg";
const ICONS = {
  done: "check",
  unmatched: "minus",
  decision: "decision",
  unsupported: "ban",
  rejected: "ban",
  failed: "close",
  cancelled: "stop",
  unknown: "unknown",
  start: "activity",
};

function create(tag, className, ...content) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...content);
  return element;
}

function createIcon(state) {
  const icon = document.createElementNS(SVG, "svg");
  const use = document.createElementNS(SVG, "use");
  icon.setAttribute("aria-hidden", "true");
  use.setAttribute("href", `#icon-${ICONS[state]}`);
  icon.append(use);
  return icon;
}

function createCallButton(call, text, owner, showCall) {
  const button = create("button", "flow-call", create("span", "", text), create("span", "flow-open", "Details"));
  button.type = "button";
  button.setAttribute("aria-label", `${text}. Show the model call of ${owner} in Diagnostics`);
  button.addEventListener("click", () => showCall(call));
  return button;
}

/** Leads to the model or tool call that a step is. */
function createPlaceButton(item, text, showCall) {
  const button = createCallButton(item.call, text, "", showCall);
  button.dataset.stage = item.kind;
  button.setAttribute("aria-label", `${text}. Show ${describeStep(item)} in Diagnostics`);
  return button;
}

/** Attempts at a busy model. How long Nexus waited between them is not recorded. */
function createAttempts(attempts, showCall) {
  const content = attempts.map((item) => {
    const text = `${describeStep(item)} · ${duration(item.call.measured_by_nexus.seconds)}`;
    return showCall ? createPlaceButton(item, text, showCall) : create("p", "", text);
  });
  return create("details", "flow-attempts", create("summary", "", "Show the attempts"), ...content);
}

/** A call within a step, whose time is a part of that of the step. */
function describeCall({ model, outcome, measured_by_nexus: { seconds } }) {
  const parts = [`Asked ${model ?? "a model"}`, seconds === null ? "" : `${duration(seconds)} of it`];
  if (outcome !== "completed") parts.push(outcome ? outcome.replaceAll("_", " ") : "result not recorded");
  return parts.filter(Boolean).join(" · ");
}

function createStep(step, showCall) {
  const { label, state, result, seconds, note, calls, call, target, attempts, steps, isEnd } = step;
  const item = create("li", steps ? "flow-group" : "flow-step");
  item.dataset.state = state;
  const isTerminal = isEnd || state === "start";
  if (isTerminal) item.dataset.terminal = "";
  const node = create("div", "flow-node", createIcon(state), create("strong", "", label));
  if (seconds !== null && seconds !== undefined) node.append(create("span", "flow-time", duration(seconds)));
  const text = [result, note].filter(Boolean).join(" · ");
  if (text) node.append(create("span", "flow-result", text));
  if (showCall) {
    for (const each of calls) node.append(createCallButton(each, describeCall(each), label, showCall));
    if (call) node.append(createCallButton(call, "Model call", label, showCall));
    if (target) node.append(createPlaceButton(target, "Measurements", showCall));
  }
  if (attempts) node.append(createAttempts(attempts, showCall));
  item.append(node);
  if (steps) item.append(createFlow(steps, `Within ${label}`, showCall));
  return item;
}

/** `showCall` leads to a model call; without it, there are no such buttons. */
function createFlow(steps, label, showCall) {
  const list = create("ol", "flow", ...steps.map((step) => createStep(step, showCall)));
  // Without markers, WebKit would not call it a list.
  list.role = "list";
  list.setAttribute("aria-label", label);
  return list;
}

export const createTurnFlow = (record) => createFlow(traceTurn(record), "Execution of the voice turn");

const note = (text) => create("p", "note", text);

/** The flowchart of a request. If it did not come over HTTP, its voice turn is looked for. */
export function createExecution(record, showCall) {
  const label = "Execution of the request";
  const chart = create("div", "", createFlow(traceRequest(record), label, showCall));
  if (record.kind === "refused_request") return create("div", "execution", chart);
  const lookup = createTurnLookup(record, (turn) =>
    chart.replaceChildren(createFlow(traceTurn(turn, record), label, showCall)),
  );
  const hint = note("Only recorded steps are shown. The time of a model call is a part of the time of its step.");
  return create("div", "execution", lookup, chart, hint);
}
