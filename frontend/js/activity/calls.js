// The model and tool calls for the answer of a request, as its record has them. Calls of routers
// are not among them. Nothing here touches the page.

import { plural } from "./format.js";
import { words } from "./routes.js";

const isKnown = (value) => value !== null && value !== undefined;

/** All recorded model calls for the answer or of the skill, in their order. */
export const answerCalls = ({ earlier_model_calls: earlier, model_call: last }) =>
  [...(earlier ?? []), last].filter(Boolean);

/** Whether the record can say how many calls there were. Earlier ones have no lists. */
export const hasCallLists = ({ earlier_model_calls: earlier, tool_calls: tools }) =>
  Array.isArray(earlier) && Array.isArray(tools);

/**
 * Model and tool calls in the order of execution: a tool follows the call that asked for it, and
 * comes before the next one. That order needs no times, which a tool that never began has not.
 * One whose model call is not in the record comes last.
 */
export function listSteps(record) {
  const models = answerCalls(record);
  const tools = record.tool_calls ?? [];
  const asked = (call) => (call.call_id ? tools.filter((tool) => tool.requested_by === call.call_id) : []);
  const steps = models.flatMap((call) => [
    { kind: "model", call, tools: asked(call) },
    ...asked(call).map((tool) => ({ kind: "tool", call: tool })),
  ]);
  const placed = new Set(steps.map(({ call }) => call));
  steps.push(...tools.filter((tool) => !placed.has(tool)).map((call) => ({ kind: "tool", call })));
  const count = { model: 0, tool: 0 };
  return steps.map((step) => ({ ...step, number: (count[step.kind] += 1) }));
}

// How a call can have ended although the service was never asked. Nexus names the provider just
// before it asks. Other outcomes may also come from a defective provider, and prove nothing.
const BEFORE_CONTACT = ["busy", "invalid_request", "cancelled", "timeout"];

/** Whether the record proves that the service was not asked, so that no tokens were used. */
export const isNeverSent = ({ provider, model, outcome, reported_by_service: report }) =>
  !provider && !model && !report && BEFORE_CONTACT.includes(outcome);

/**
 * The verified tokens of `calls`. `calls` in the result says how many reported them. `tokens` is
 * null if they are not known, and 0 only if that was reported or nothing was sent.
 */
export function sumTokens(calls, name) {
  const known = calls
    .map(({ reported_by_service: report }) => (report?.verified ? report.verified_usage?.[name] : null))
    .filter(isKnown);
  const neverSent = calls.filter(isNeverSent).length;
  const isComplete = known.length + neverSent === calls.length;
  return {
    tokens: known.length || (calls.length && isComplete) ? known.reduce((total, value) => total + value, 0) : null,
    calls: known.length,
    neverSent,
    isComplete,
  };
}

/** When the first text of a call arrived, since the beginning of the request. */
export function firstTextOf({ measured_by_nexus: measured }) {
  if (!isKnown(measured.offset_seconds) || !isKnown(measured.first_text_seconds)) return null;
  return measured.offset_seconds + measured.first_text_seconds;
}

// Names and words, the same in every view

export const TOOL_OUTCOMES = {
  completed: "Completed",
  reported_error: "The tool answered with an error",
  not_executed: "Not executed",
  failed: "Failed, without a usable answer",
  unknown: "Not known whether it was executed",
};

// Why a tool gave no answer.
export const TOOL_REASONS = {
  invalid_arguments: "The arguments were wrong",
  disabled: "The tool was disabled",
  not_authorized: "The tool was not permitted",
  definition_changed: "The tool had changed since it was permitted",
  unavailable: "The tool could not be reached",
  unauthenticated: "The credentials were not accepted",
  rejected: "The server refused the call",
  timeout: "It took too long",
  too_large: "The answer was too large",
  invalid_response: "The answer was not usable",
  outcome_unknown: "The connection ended before an answer",
  unknown_tool: "The model named a tool that does not exist",
  limit_reached: "No further call was allowed for this request",
  repeated: "The same call was made before",
  cancelled: "The request was cancelled",
  defect: "Internal error",
};

/** Whether the calls need a list of their own. One model call alone is shown without it. */
export const hasSeveralCalls = (record) => answerCalls(record).length > 1 || Boolean(record.tool_calls?.length);

export const toolName = ({ name }) => (!name || name === "unrecognized" ? null : name);

export const PREPARATION = "Tool preparation";

const PREPARATION_OUTCOMES = {
  timeout: "It took too long, so the request went on without tools",
  failed: "Failed, so the request went on without tools",
  cancelled: "Cancelled",
};

/** What came of finding out which tools a request may use. */
export function describePreparation({ outcome, tools_offered: offered }) {
  if (outcome !== "completed") return words(PREPARATION_OUTCOMES, outcome);
  if (!isKnown(offered)) return "Completed";
  return offered ? `${plural(offered, "tool")} offered` : "No tools offered";
}

export const describeStep = ({ kind, number, call }) =>
  kind === "preparation" ? PREPARATION : kind === "model" ? `Model call ${number}` : [`Tool call ${number}`, toolName(call)].filter(Boolean).join(" · ");

/** Why a tool call never began. */
export const explainNotStarted = ({ outcome, reason }) => words(reason ? TOOL_REASONS : TOOL_OUTCOMES, reason ?? outcome);

export const hasNotBegun = ({ outcome, offset_seconds: offset }) => outcome === "not_executed" && offset === null;

/**
 * The same steps, but two or more attempts in a row at a busy model become one of the kind
 * "busy", which has them as `attempts`. Only the loop repeats a call, and only for that reason.
 */
export function groupAttempts(steps) {
  const groups = [];
  for (const step of steps) {
    const isBusy = step.kind === "model" && step.call.outcome === "busy";
    const last = groups.at(-1);
    if (isBusy && last?.kind === "busy") last.attempts.push(step);
    else groups.push(isBusy ? { kind: "busy", attempts: [step] } : step);
  }
  return groups.map((group) => (group.attempts?.length === 1 ? group.attempts[0] : group));
}
