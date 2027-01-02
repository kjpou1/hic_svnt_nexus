// What happened during one request or voice turn, as steps in order. Only what the records
// say: a step without a record is left out, and what is not known is called unknown. Nothing
// here touches the page, and nothing here was said by anybody.

import {
  PREPARATION,
  TOOL_OUTCOMES,
  TOOL_REASONS,
  describePreparation,
  describeStep,
  groupAttempts,
  hasNotBegun,
  hasSeveralCalls,
  listSteps,
  toolName,
} from "./calls.js";
import { isExperiment } from "./format.js";
import { FAILURES, REASONS, ROUTES, words } from "./routes.js";
import { describeOutcome, describeReason } from "./turn.js";

/**
 * A step: `label`, its `state`, the `result` in words, and if known `seconds`, a `note` and the
 * model `calls` within it. Their time is a part of that of the step. `steps` are the parts of a
 * group. A step without `seconds` was not measured. `target` is the model or tool call that the
 * step is, and `attempts` are those that it stands for.
 *
 * States: done, unmatched, decision, unsupported, rejected, failed, cancelled, unknown.
 */
const step = (label, state, result, more = {}) => ({ label, state, result, calls: [], ...more });

export const ROUTERS = { phrases: "PhraseRouter", llm: "LLMRouter" };
export const SKILLS = {
  datetime: "DateTimeSkill",
  date_calculation: "DateCalculationSkill",
  time_difference: "TimeDifferenceSkill",
  translation: "TranslationSkill",
};

const DECISIONS = {
  unsupported: ["No skill can do this", "unsupported"],
  uncertain: ["No certain choice", "rejected"],
  ambiguous: ["Several skills fit", "rejected"],
};

/** Which step ended the run early: "route", "skill" or "model". Null if no record says so. */
function findEnd({ outcome, failure, measured_by_nexus: { route, skill }, model_call: call }) {
  const undecided = Boolean(route?.attempts) && route.outcome === null;
  const asked = call && call.outcome !== "completed" ? (skill ? "skill" : "model") : null;
  if (outcome === "cancelled") return call?.outcome === "cancelled" ? asked : undecided ? "route" : null;
  if (outcome !== "failed") return null;
  if (failure === "routing_failed") return "route";
  if (failure === "skill_failed") return "skill";
  // An error of Nexus itself can also happen between two steps.
  if (failure === "internal_error") return asked ?? (undecided ? "route" : null);
  return skill ? "skill" : call ? "model" : undecided ? "route" : null;
}

const ending = ({ outcome, failure }) =>
  outcome === "cancelled" ? ["cancelled", "Cancelled"] : ["failed", words(FAILURES, failure)];

function describeAttempt({ router, outcome, seconds, reason, model_call: call }) {
  const more = { seconds, calls: call ? [call] : [], note: reason ? words(REASONS, reason) : "" };
  const label = ROUTERS[router] ?? router ?? "Router";
  if (outcome === "failed") return step(label, "failed", "Failed", more);
  if (outcome === "uncertain" || outcome === "ambiguous") return step(label, "rejected", ROUTES[outcome], more);
  // A model that names no skill has decided. A list of phrases has only found nothing.
  if (outcome === "no_match" && !call) return step(label, "unmatched", "No match", more);
  if (outcome in ROUTES) return step(label, "done", call ? "Decided" : "Match", more);
  return step(label, "unknown", outcome ? words(ROUTES, outcome) : "Result not recorded", more);
}

function describeDecision({ outcome, attempts }, skill) {
  const result = "Routing decision";
  if (outcome === "selected") return [step(`Skill: ${skill?.name ?? "not recorded"}`, "decision", result)];
  if (outcome === "no_match") {
    return [step(attempts.at(-1)?.model_call ? "General question" : "No skill matched", "decision", result)];
  }
  if (!(outcome in DECISIONS)) return [];
  const [label, state] = DECISIONS[outcome];
  return [step(label, state, result)];
}

function describeRoute(record, end) {
  const { route, skill } = record.measured_by_nexus;
  if (!route) return [];
  const { seconds } = route;
  if (route.attempts?.length) return [...route.attempts.map(describeAttempt), ...describeDecision(route, skill)];
  const calls = route.interrupted_model_calls ?? [];
  if (end === "route") {
    const note = calls.length ? "" : "Which router was asked is not recorded";
    return [step("Routing", ...ending(record), { seconds, calls, note })];
  }
  const isPassed = skill || record.model_call || record.outcome === "completed";
  const routing = step("Routing", isPassed ? "done" : "unknown", isPassed ? "Completed" : "Result not recorded", {
    seconds,
    calls,
    note: "How it was routed is not recorded",
  });
  return route.attempts ? [routing, ...describeDecision(route, skill)] : [routing];
}

const TOOL_STATES = { completed: "done", reported_error: "failed", failed: "failed", not_executed: "unmatched" };
const CALL_STATES = { completed: "done", cancelled: "cancelled", busy: "rejected" };
const CALL_RESULTS = { busy: "The model was busy", cancelled: "Cancelled" };

/** The tool during which a request was cancelled. Nobody knows what became of it. */
const isStoppedIn = (record, { kind, call }) =>
  record.outcome === "cancelled" && kind === "tool" && call.outcome === "unknown" && call.reason === "cancelled";

function describeToolCall(record, item) {
  const { call } = item;
  const { outcome, reason, seconds, truncated } = call;
  const isStopped = isStoppedIn(record, item);
  const notes = [
    reason && !isStopped ? words(TOOL_REASONS, reason) : "",
    isStopped ? words(TOOL_OUTCOMES, outcome) : "",
    truncated ? "The model got only the beginning of the result" : "",
  ];
  const state = isStopped ? "cancelled" : (TOOL_STATES[outcome] ?? "unknown");
  const result = isStopped ? "Cancelled" : hasNotBegun(call) ? "Not started" : words(TOOL_OUTCOMES, outcome);
  const more = { note: notes.filter(Boolean).join(" · "), target: item };
  return step(describeStep(item), state, result, hasNotBegun(call) ? more : { ...more, seconds });
}

function describeModelCall(record, item) {
  const { call, tools } = item;
  const names = tools.map((tool) => toolName(tool) ?? "an unknown tool").join(", ");
  // Only the last call can have written the answer.
  const isAnswer = call === record.model_call && record.outcome === "completed" && record.response === "answered";
  const own = call.outcome === "completed" ? "Completed" : words(CALL_RESULTS, call.outcome);
  const result = names ? `Asked for ${names}` : isAnswer ? "Wrote the answer" : own;
  return step(describeStep(item), call.outcome === null ? "unknown" : (CALL_STATES[call.outcome] ?? "failed"), result, {
    seconds: call.measured_by_nexus.seconds,
    note: call.model ?? "",
    target: item,
  });
}

/** Every model and tool call in its order, and which of them ended the request early, if known. */
function describeCalls(record, end) {
  let ended = null;
  const steps = groupAttempts(listSteps(record)).map((item) => {
    const isLast = (item.attempts?.at(-1) ?? item).call === record.model_call;
    const isGroup = item.kind === "busy";
    let found = isGroup
      ? step("Model busy", "rejected", `${item.attempts.length} attempts`, { attempts: item.attempts })
      : item.kind === "tool"
        ? describeToolCall(record, item)
        : describeModelCall(record, item);
    if (end === "model" && isLast) {
      const [state, result] = ending(record);
      found = { ...found, state, result: isGroup ? `${result} · ${found.result}` : result };
      ended = found;
    } else if (isStoppedIn(record, item)) ended = found;
    return found;
  });
  return { steps, ended };
}

const PREPARATION_STATES = { completed: "done", timeout: "failed", failed: "failed", cancelled: "cancelled" };

/** Finding out which tools the request may use. Only a cancellation ends the request here. */
function describePreparationStep(call) {
  const state = PREPARATION_STATES[call.outcome] ?? "unknown";
  return step(PREPARATION, state, describePreparation(call), { seconds: call.seconds, target: { kind: "preparation", call } });
}

/** The steps of a request within the harness, and which of them ended it early, if known. */
function describeRun(record) {
  const { skill, tool_preparation: preparation } = record.measured_by_nexus;
  const call = record.model_call;
  const end = findEnd(record);
  const steps = describeRoute(record, end);
  const lastRouting = steps.at(-1);
  const state = (id) =>
    end === id
      ? ending(record)
      : record.outcome === "completed"
        ? ["done", "Completed"]
        : ["unknown", "Whether it completed is not recorded"];
  let ended = end === "route" && lastRouting?.state !== "decision" ? lastRouting : null;
  if (preparation) {
    steps.push(describePreparationStep(preparation));
    if (record.outcome === "cancelled" && preparation.outcome === "cancelled") ended = steps.at(-1);
  }
  if (!skill && hasSeveralCalls(record)) {
    const calls = describeCalls(record, end);
    // Nothing but this one call can have failed in the Lab.
    if (isExperiment(record) && record.outcome === "failed") ended = calls.steps.at(-1) ?? null;
    return { steps: [...steps, ...calls.steps], ended: calls.ended ?? ended };
  }
  if (skill) {
    const label = SKILLS[skill.name] ?? `Skill ${skill.name ?? "not recorded"}`;
    steps.push(step(label, ...state("skill"), { seconds: skill.seconds, calls: call ? [call] : [] }));
  } else if (call) {
    const more = { seconds: call.measured_by_nexus.seconds, note: call.model ?? "", call };
    steps.push(step("Conversation model", ...state("model"), more));
  }
  if (end === "skill" || end === "model") ended = steps.at(-1);
  return { steps, ended };
}

/** How a run ended. Completed is not the same as answered. */
function describeEnd(record, { steps, ended }) {
  const { outcome, response, failure } = record;
  if (outcome === "completed") {
    if (response === "answered") return step("Answered", "done", "");
    if (isExperiment(record)) return step("Completed", "done", "", { note: "An experiment answers nobody" });
    if (response !== "unsupported") {
      return step("Completed", "unknown", "", { note: "Whether this was an answer is not recorded" });
    }
    const isRefused = record.measured_by_nexus.route?.outcome === "unsupported";
    const note = isRefused ? "Nexus said that it cannot do this" : "No model was available to answer";
    return step("Not answered", "unsupported", "", { note });
  }
  const place = ended
    ? `Ended at ${ended.label}`
    : steps.length
      ? "Where it ended is not recorded"
      : "No step is recorded";
  if (outcome === "cancelled") return step("Cancelled", "cancelled", "", { note: place });
  if (outcome !== "failed") return step("Outcome not recorded", "unknown", "");
  const why = ended || !failure ? "" : `${words(FAILURES, failure)}. `;
  return step("Failed", "failed", "", { note: `${why}${place}` });
}

const describeStart = ({ client_id: client, origin }) =>
  isExperiment({ origin }) ? step("Experiment", "start", `from ${client}`) : client === "http" ? step("Browser request", "start", "over HTTP") : step("Request", "start", `from ${client}`);

/** One request without its voice turn. */
export function traceRequest(record) {
  if (record.kind === "refused_request") {
    const note = `${words(FAILURES, record.reason)}. Nothing was executed`;
    return [describeStart(record), step("Refused", "rejected", "", { note, isEnd: true })];
  }
  const run = describeRun(record);
  return [describeStart(record), ...run.steps, { ...describeEnd(record, run), isEnd: true }];
}

export const VOICE_STAGES = {
  listening: "Listening",
  stt: "Speech recognition",
  run: "Harness",
  tts: "Speech synthesis",
  playback: "Playback",
  tone: "Failure tone",
};
const PLAYED = {
  played: "Played, as the device confirmed",
  cut: "Interrupted by somebody",
  unconfirmed: "Not confirmed by the device",
};
const STAGE_STATES = {
  completed: ["done", "Completed"],
  rejected: ["rejected", "Not accepted"],
  failed: ["failed", "Failed"],
  interrupted: ["cancelled", "Interrupted"],
};

function describeStage(record, { name, outcome, seconds }) {
  const [state, result] = STAGE_STATES[outcome] ?? ["unknown", words({}, outcome)];
  const played = { playback: PLAYED[record.playback], tone: PLAYED[record.failure_tone] }[name];
  const reason = record.failed_stage === name && record.failure && !played ? describeReason(record) : "";
  return step(VOICE_STAGES[name] ?? name, state, played ?? result, { seconds, note: reason });
}

const REQUEST_STATES = {
  completed: ["done", "Request completed"],
  failed: ["failed", "Request failed"],
  cancelled: ["cancelled", "Request cancelled"],
};

/** What became of the request, by its own record. The voice pipeline may have judged otherwise. */
function describeOwnOutcome({ outcome, response }) {
  if (outcome === "completed" && response === "unsupported") return ["unsupported", "Request completed without an answer"];
  return REQUEST_STATES[outcome] ?? ["unknown", "Request outcome not recorded"];
}

/** What the voice pipeline made of the request, unless it went on with an answer. */
function describeHandling(turn, { outcome }, request) {
  if (outcome === "completed") return "";
  const reason = turn.failed_stage === "run" && turn.failure ? describeReason(turn) : "";
  // The harness gave this reason, and the pipeline only has it spoken. Either record can show
  // that: the turn has another outcome if it ends meanwhile, and older requests say less.
  const own = request.outcome === "failed" ? request.failure : request.response === "unsupported" ? "unsupported" : null;
  if (reason && (turn.outcome === "failure_spoken" || turn.failure === own)) return reason;
  // The stage only repeats how the request ended.
  if (!reason && (request.outcome === "failed" || request.response === "unsupported")) return "";
  const why = reason || (["failed", "rejected"].includes(outcome) ? "reason not recorded" : "");
  const [, result] = STAGE_STATES[outcome] ?? ["unknown", words({}, outcome)];
  return `Voice pipeline: ${[result, why].filter(Boolean).join(", ")}`;
}

const ANSWER_STATES = { played: "done", cut: "cancelled" };
const END_STATES = {
  failure_spoken: "failed",
  failed: "failed",
  no_speech: "rejected",
  not_understood: "rejected",
  blocked: "rejected",
  superseded: "cancelled",
  disconnected: "cancelled",
  stopped: "cancelled",
};

function describeTurnEnd(record, request) {
  const [label] = describeOutcome(record);
  const place = VOICE_STAGES[record.failed_stage];
  // The reason tells only how a turn ended that has spoken it. Otherwise, its own outcome does.
  const state =
    record.outcome === "answered"
      ? (ANSWER_STATES[record.playback] ?? "unknown")
      : record.outcome === "failure_spoken" && record.failure === "unsupported"
        ? "unsupported"
        : (END_STATES[record.outcome] ?? "unknown");
  // A turn that went on after the stage did not end there. The tone only tells about the failure,
  // and a stage that never ended is not recorded.
  const names = record.stages.map(({ name }) => name).filter((name) => name !== "tone");
  const wentOn = names.includes(record.failed_stage) && names.at(-1) !== record.failed_stage;
  const isOver = !["answered", "failure_spoken"].includes(record.outcome) && !wentOn;
  const notes = [
    // The step says why, unless there is none.
    isOver && place ? `${request ? "The voice turn ended" : "Ended"} at ${place}` : "",
    record.failure && !record.stages.some(({ name }) => name === record.failed_stage) ? describeReason(record) : "",
    record.cleanup_unknown ? "Whether its work has ended is not known" : "",
  ];
  return step(label, state, "", { note: notes.filter(Boolean).join(". "), isEnd: true });
}

/** A request, its voice turn, or both. One of them may be null. */
export const traceBoth = (request, turn) => (turn ? traceTurn(turn, request) : traceRequest(request));

/** A voice turn, with the steps of its request if there is a record of it. */
export function traceTurn(record, request = null) {
  const wake = record.wake_word ? `Wake word “${record.wake_word}”` : "Voice request";
  const steps = record.stages.map((stage) => {
    const found = describeStage(record, stage);
    if (stage.name !== "run") return found;
    if (request) {
      const [state, result] = describeOwnOutcome(request);
      return { ...found, state, result, note: describeHandling(record, stage, request), steps: describeRun(request).steps };
    }
    return { ...found, note: found.note || (record.run_id ? "" : "No request was started") };
  });
  // Never left out, even if the turn does not have the stage.
  if (request && !record.stages.some(({ name }) => name === "run")) {
    const place = record.stages.filter(({ name }) => ["listening", "stt"].includes(name)).length;
    const group = step("Harness", "unknown", "Not recorded in the voice turn", { seconds: null, steps: describeRun(request).steps });
    steps.splice(place, 0, group);
  }
  return [step(wake, "start", `from ${record.device_id}`), ...steps, describeTurnEnd(record, request)];
}
