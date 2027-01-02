// Which model calls of a request used how many tokens. Only a model call has tokens, and each is in
// exactly one group. Nothing here touches the page.

import { describeStep, isNeverSent, listSteps, sumTokens } from "./calls.js";
import { sumCosts } from "./costs.js";
import { sumCredits } from "./credits.js";
import { plural } from "./format.js";
import { ROUTERS } from "./trace.js";

/** Cached input is a part of the input, and is never added to it. */
export const COUNTS = ["input_tokens", "cached_input_tokens", "output_tokens"];

export const GROUPS = { routing: "Routing", conversation: "Answer", skill: "Skill" };

// What is known about the tokens of one call.
export const STATES = {
  reported: "Reported by the service",
  incomplete: "The service did not report all of them",
  not_sent: "Never sent, so no tokens were used",
  not_verified: "Not verified, and in no sum",
  not_reported: "Not reported, so not known",
};

const isKnown = (value) => value !== null && value !== undefined;
const pickCounts = (usage) => Object.fromEntries(COUNTS.map((name) => [name, usage?.[name] ?? null]));

function describeCall(label, call) {
  const report = call.reported_by_service;
  const counts = pickCounts(report?.verified ? report.verified_usage : null);
  const unverified = report && !report.verified && report.unverified_usage ? pickCounts(report.unverified_usage) : null;
  const known = COUNTS.filter((name) => isKnown(counts[name])).length;
  const hasUnverified = unverified && COUNTS.some((name) => isKnown(unverified[name]));
  const state = isNeverSent(call)
    ? "not_sent"
    : known === COUNTS.length
      ? "reported"
      : known
        ? "incomplete"
        : hasUnverified
          ? "not_verified"
          : "not_reported";
  return { label, call, state, counts, unverified: hasUnverified ? unverified : null };
}

/** `missing` has a reason for each way in which calls may be lacking. Then no sum is complete. */
function sum(entries, missing) {
  const calls = entries.map(({ call }) => call);
  const counts = Object.fromEntries(
    COUNTS.map((name) => {
      const { tokens, calls: reporting, isComplete } = sumTokens(calls, name);
      const isWhole = isComplete && !missing.length;
      // Without any call, there were no tokens, unless a call may be lacking.
      const isZero = tokens === null && isWhole;
      // Only calls that were never sent: 0 is right for them, but not if others may be lacking.
      const isVoid = tokens === 0 && !reporting && !isWhole;
      return [name, { tokens: isZero ? 0 : isVoid ? null : tokens, calls: reporting, isComplete: isWhole }];
    }),
  );
  return { calls: calls.length, neverSent: calls.filter(isNeverSent).length, counts };
}

function listRouting({ measured_by_nexus: { route } }) {
  if (!route) return [[], []];
  if (!route.attempts) return [[], ["The model calls of routing were not recorded then"]];
  const asked = route.attempts.filter(({ model_call: call }) => call);
  const interrupted = route.interrupted_model_calls ?? [];
  const entries = [
    ...asked.map(({ router, model_call: call }) => describeCall(ROUTERS[router] ?? router ?? "Router", call)),
    ...interrupted.map((call) => describeCall("Interrupted routing", call)),
  ];
  // Only a router that asks a model offers it skills.
  const isLacking =
    route.attempts.some(({ model_call: call, offered }) => !call && offered?.length) ||
    (!route.outcome && !entries.length);
  return [entries, isLacking ? ["Whether routing asked a model is not recorded"] : []];
}

/** All model calls of a request, grouped by what they were for, and the tools between them. */
export function measureUsage(record) {
  const { skill } = record.measured_by_nexus;
  const steps = listSteps(record);
  const names = new Map(steps.filter(({ kind }) => kind === "model").map((step) => [step.call.call_id, describeStep(step)]));
  const items = steps.map((step) => {
    if (step.kind === "tool") {
      const { requested_by: asked, result_sent_to: sent } = step.call;
      return { tool: { label: describeStep(step), call: step.call, askedBy: names.get(asked) ?? null, givenTo: names.get(sent) ?? null } };
    }
    return { entry: describeCall(describeStep(step), step.call) };
  });
  const [routing, lackingRoutes] = listRouting(record);
  // Without a last call, there was no earlier one either.
  const lackingAnswers =
    record.model_call && !Array.isArray(record.earlier_model_calls) ? ["Whether there were more model calls for the answer was not recorded then"] : [];
  const create = (purpose, label, rows, missing) => {
    const entries = rows.flatMap(({ entry }) => (entry ? [entry] : []));
    return { purpose, label, rows, entries, missing, total: sum(entries, missing) };
  };
  const answer = skill ? "skill" : "conversation";
  const groups = [
    create("routing", GROUPS.routing, routing.map((entry) => ({ entry })), lackingRoutes),
    create(answer, skill?.name ? `${GROUPS.skill} ${skill.name}` : GROUPS[answer], items, lackingAnswers),
  ].filter(({ rows, missing }) => rows.length || missing.length);
  const entries = groups.flatMap((group) => group.entries);
  const missing = groups.flatMap((group) => group.missing);

  const services = new Map();
  for (const entry of entries) {
    const { provider, model } = entry.call;
    const key = JSON.stringify([provider ?? null, model ?? null]);
    if (!services.has(key)) services.set(key, { provider: provider ?? null, model: model ?? null, entries: [] });
    services.get(key).entries.push(entry);
  }
  return {
    groups,
    missing,
    total: sum(entries, missing),
    // Calls that may be lacking belong to none of them.
    services: [...services.values()].map(({ entries: own, ...service }) => ({ ...service, total: sum(own, []) })),
    cost: sumCosts(entries.map(({ call }) => call), record.tool_calls ?? [], missing.length > 0),
    credits: sumCredits(record.tool_calls ?? []),
    seconds: record.measured_by_nexus.seconds ?? null,
    // Null if the record is too old to say.
    tools: Array.isArray(record.tool_calls) ? items.flatMap(({ tool }) => (tool ? [tool] : [])) : null,
  };
}

// Words

/** Why there is nothing to add up, or nothing if there is. */
export function explainNoUsage({ request, turn }) {
  if (request?.kind === "refused_request") return "This request was refused before it ran, so no model was called.";
  if (request) return "";
  if (!turn.run_id) return "This voice turn never reached the harness, so no language model was called.";
  return "The tokens are in the record of the request. Without it, they are not known.";
}

/** The cost if `explainNoUsage` has a reason. */
export const describeNoCost = ({ request, turn }) =>
  request || !turn.run_id ? "None of a model or a tool" : "Not known without the record of the request";

/** Providers and models to show apart. Nothing for a single one, which would repeat the total. */
export function compareServices({ services }) {
  const known = services.filter(({ provider, model }) => provider || model);
  return known.length > 1 ? known : [];
}

/** How many calls a sum has its tokens from. */
export function describeCoverage({ calls, neverSent }, { calls: reporting }) {
  if (!calls) return "No model call";
  const unsent = neverSent ? `, ${neverSent} never sent` : "";
  return `From ${reporting} of ${plural(calls, "model call")}${unsent}`;
}

export function describeTool({ askedBy, givenTo, call }) {
  if (!call.requested_by) return "Called by hand in the Lab, without a model";
  const asked = askedBy ? `Asked for by ${askedBy.toLowerCase()}` : "Which model call asked for it is not known";
  if (givenTo) return `${asked}, result given to ${givenTo.toLowerCase()}`;
  return `${asked}, ${call.result_sent_to ? "which one got its result is not known" : "no model call got its result"}`;
}

const TOOL_COUNTS = {
  completed: "completed",
  reported_error: "answered with an error",
  not_executed: "not executed",
  failed: "failed",
  unknown: "with an unknown result",
};

export function countTools(tools) {
  const counts = {};
  for (const { call } of tools) {
    const outcome = call.outcome ?? "unknown";
    counts[outcome] = (counts[outcome] ?? 0) + 1;
  }
  return counts;
}

export function describeTools(tools) {
  if (!tools) return "Not recorded then";
  if (!tools.length) return "None";
  const parts = Object.entries(countTools(tools)).map(([name, count]) => `${count} ${TOOL_COUNTS[name] ?? name.replaceAll("_", " ")}`);
  return `${tools.length} (${parts.join(", ")})`;
}

/** What has to be known to read the numbers. */
export function explainCounts({ groups, total }, turn) {
  const isRepeated = groups.some(({ entries }) => entries.filter(({ state }) => state !== "not_sent").length > 1);
  return [
    "Cached input is a part of the input. Output may contain tokens that are not in the answer, such as for thinking.",
    ...(isRepeated ? ["A later model call is given the earlier text again, and its input counts that again."] : []),
    ...(COUNTS.some((name) => !total.counts[name].isComplete) ? ["≥ means that some tokens are not known, so there were at least these."] : []),
    ...(turn ? ["Speech recognition and speech synthesis are not counted in tokens."] : []),
  ];
}
