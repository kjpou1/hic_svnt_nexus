// Where the time of one request went, as a tree: whatever is within a stage is a part of its
// time and is never added to it. No time is adjusted, and what is not known is null, not zero.
// Nothing here touches the page.

import { PREPARATION, answerCalls, describeStep, groupAttempts, hasNotBegun, hasSeveralCalls, listSteps } from "./calls.js";
import { ROUTERS, SKILLS, VOICE_STAGES } from "./trace.js";

/** By how many seconds times may disagree, because they come from different clocks. */
const TOLERANCE = 0.05;
/** Less than any clock here can tell: only what adding floating-point numbers leaves over. */
const ROUNDING = 1e-6;

const isKnown = (value) => value !== null && value !== undefined;
const sum = (values) => values.reduce((total, value) => total + value, 0);

/**
 * A node: `kind` decides its colour and its part of the distribution. `start` counts from the
 * start of the root, and is null if nobody recorded it. `basis` says how it is known: measured,
 * calculated from the durations of earlier steps, or approximate.
 */
const node = (kind, label, start, seconds, more = {}) => ({
  kind,
  label,
  start: start ?? null,
  seconds: seconds ?? null,
  basis: "measured",
  children: [],
  held: 0,
  ...more,
});

const after = (start, offset) => (isKnown(start) && isKnown(offset) ? start + offset : null);

const describeModel = (call) => `Model call${call.model ? ` · ${call.model}` : ""}`;

function describeAttempts({ offset_seconds: offset, attempts }) {
  let start = offset;
  return attempts.map(({ router, seconds, model_call: call }) => {
    const label = ROUTERS[router] ?? router ?? "Router";
    const measured = call?.measured_by_nexus;
    const children = call
      ? [node("model", describeModel(call), after(start, measured.offset_seconds), measured.seconds, { basis: "calculated" })]
      : [];
    const attempt = node("route", label, start, seconds, { basis: "calculated", children });
    start = after(start, seconds);
    return attempt;
  });
}

/** Only for a browser is the consumer a client. Elsewhere, it is Nexus itself. */
const heldBy = (record, { delivery_seconds: seconds }) => (record.client_id === "http" ? (seconds ?? 0) : 0);

const describeBusy = ({ attempts }) => `Model busy · ${attempts.length} attempts`;

/** Every call that took time, side by side. What is between them stays with the request. */
function describeCalls(record) {
  const describeNode = (item, more = {}) => {
    const { kind, call } = item;
    const measured = kind === "model" ? call.measured_by_nexus : call;
    const held = kind === "model" ? heldBy(record, measured) : 0;
    return node(kind, describeStep(item), measured.offset_seconds, measured.seconds, { held, ...more, call });
  };
  return groupAttempts(listSteps(record)).flatMap((item) => {
    if (item.kind === "busy") return item.attempts.map((each) => describeNode(each, { group: describeBusy(item) }));
    return item.kind === "tool" && hasNotBegun(item.call) ? [] : [describeNode(item)];
  });
}

/** The stages of a request within the harness, from its start. */
function describeStages(record) {
  const { route, skill, tool_preparation: preparation } = record.measured_by_nexus;
  const call = record.model_call;
  const measured = call?.measured_by_nexus;
  const stages = [];
  if (route) {
    const interrupted = (route.interrupted_model_calls ?? []).map((each) =>
      // It began at some time within routing. Nobody recorded after which attempts.
      node("model", describeModel(each), null, each.measured_by_nexus.seconds),
    );
    const children = [...describeAttempts({ ...route, attempts: route.attempts ?? [] }), ...interrupted];
    stages.push(node("route", "Routing", route.offset_seconds, route.seconds, { children }));
  }
  if (preparation) stages.push(node("preparation", PREPARATION, preparation.offset_seconds, preparation.seconds));
  if (skill) {
    const children = call ? [node("model", describeModel(call), measured.offset_seconds, measured.seconds)] : [];
    stages.push(node("skill", SKILLS[skill.name] ?? `Skill ${skill.name ?? "not recorded"}`, skill.offset_seconds, skill.seconds, { children }));
  } else if (hasSeveralCalls(record)) {
    stages.push(...describeCalls(record));
  } else if (call) {
    const held = heldBy(record, measured);
    stages.push(node("model", "Conversation inference", measured.offset_seconds, measured.seconds, { held, call }));
  }
  // The answer began within the last call. It is a moment, and no stage.
  const first = record.first_answer_text_seconds;
  return stages.map((stage) => (isKnown(first) && call && stage.call === call ? { ...stage, mark: first } : stage));
}

const describeRequest = (record) =>
  node("other", "Request in the harness", 0, record.measured_by_nexus.seconds, { children: describeStages(record) });

const move = (item, by) => ({
  ...item,
  start: after(item.start, by),
  ...(isKnown(item.mark) ? { mark: after(item.mark, by) } : {}),
  basis: "approximate",
  children: item.children.map((child) => move(child, by)),
});

function describeTurn(turn, request) {
  const children = turn.stages.map(({ name, offset_seconds: offset, seconds }) =>
    name === "run"
      ? node("other", "Harness", offset, seconds, { children: request.children.map((child) => move(child, offset)) })
      : node(name, VOICE_STAGES[name] ?? name, offset, seconds),
  );
  return node("other", "Whole turn", 0, turn.seconds, { children });
}

/** Whether the times of everything within `item` can be true together. */
function fits({ start, seconds, held, children }) {
  if (!children.every(fits)) return false;
  if (isKnown(seconds)) {
    if (held > seconds + TOLERANCE) return false;
    if (sum(children.map((child) => child.seconds ?? 0)) > seconds + TOLERANCE) return false;
  }
  let end = start;
  for (const child of children) {
    if (!isKnown(child.start)) continue;
    // Before its parent, or before the end of the last one.
    if (isKnown(end) && child.start < end - TOLERANCE) return false;
    end = after(child.start, child.seconds) ?? child.start;
  }
  return !isKnown(end) || !isKnown(start) || !isKnown(seconds) || end <= start + seconds + TOLERANCE;
}

const ORDER = ["listening", "stt", "route", "skill", "preparation", "model", "tool", "tts", "playback", "tone", "held", "other"];

/**
 * What each kind took by itself, without what is within it. So together, it is the whole. Null
 * if something is longer than what it is within, even within the tolerance: then it cannot be.
 */
function distribute(root) {
  const parts = new Map();
  const missing = [];
  let isWhole = true;
  const add = (kind, seconds) => {
    if (seconds > 0) parts.set(kind, (parts.get(kind) ?? 0) + seconds);
  };
  function visit({ kind, label, seconds, held, children }) {
    if (!isKnown(seconds)) {
      // Its parent keeps this time. What is within it has its own.
      missing.push(label);
      return sum(children.map(visit));
    }
    const own = seconds - held - sum(children.map(visit));
    if (own < -ROUNDING) isWhole = false;
    add(kind, own);
    add("held", held);
    return seconds;
  }
  visit(root);
  if (!isWhole) return null;
  return { missing, parts: ORDER.filter((kind) => parts.has(kind)).map((kind) => ({ kind, seconds: parts.get(kind) })) };
}

/** For the bars: every stage once, side by side, and nothing that is within another one. */
const listStages = (root) =>
  root.children.flatMap((child) => (child.label === "Harness" ? child.children : [child]));

function listRows(items, depth = 0) {
  return items.flatMap((item) => [{ ...item, depth }, ...listRows(item.children, depth + 1)]);
}

/** How long the client held the events of all calls. Null if a call does not say so. */
function sumHeld(record) {
  const calls = answerCalls(record);
  if (record.client_id !== "http" || !calls.length || record.measured_by_nexus.skill) return null;
  const held = calls.map((call) => call.measured_by_nexus.delivery_seconds);
  return held.every(isKnown) ? sum(held) : null;
}

/** Everything the view shows. `turn` is the record of the voice turn, if there is one. */
export function measure(record, turn = null) {
  const request = describeRequest(record);
  const root = turn ? describeTurn(turn, request) : request;
  const stage = turn?.stages.find(({ name }) => name === "run");
  // Without its stage, the request has no place in the turn.
  const isPlaced =
    !turn || (Boolean(stage) && (!isKnown(request.seconds) || !isKnown(stage.seconds) || request.seconds <= stage.seconds + TOLERANCE));
  const isConsistent = isPlaced && fits(root);
  const { conversation_held_seconds: busy, seconds } = record.measured_by_nexus;
  return {
    whole: root.seconds,
    summary: [
      ...(turn ? [["Whole turn", turn.seconds], ["Response latency", turn.response_seconds]] : []),
      ["Request in the harness", seconds],
      ...(turn ? [] : [["First answer text", record.first_answer_text_seconds]]),
    ].filter(([name, value], index) => index === 0 || name === "Request in the harness" || isKnown(value)),
    stages: turn && !stage ? [...root.children, ...request.children] : listStages(root),
    isConsistent,
    distribution: isConsistent && root.seconds ? distribute(root) : null,
    rows: isConsistent && root.seconds ? listRows(root.children) : null,
    busy: busy ?? null,
    held: sumHeld(record),
    notStarted: listSteps(record).filter(({ kind, call }) => kind === "tool" && hasNotBegun(call)),
  };
}

/** Every model call of the request, with the stage that it belongs to. */
export function listCalls(record) {
  const { measured_by_nexus: { route, skill }, model_call: call } = record;
  // A busy model was never asked, so it has reported nothing.
  const several = listSteps(record).filter(({ kind, call: each }) => kind === "model" && each.outcome !== "busy");
  const own = skill ? (SKILLS[skill.name] ?? "Skill") : "Conversation";
  return [
    ...(route?.attempts ?? []).filter((attempt) => attempt.model_call).map((attempt) => [ROUTERS[attempt.router] ?? attempt.router ?? "Router", attempt.model_call]),
    ...(route?.interrupted_model_calls ?? []).map((each) => ["Routing", each]),
    ...(hasSeveralCalls(record) ? several.map((step) => [describeStep(step), step.call]) : call ? [[own, call]] : []),
  ];
}
