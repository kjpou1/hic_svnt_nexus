// Copies of Execution, Performance and Usage & Cost: text, JSON and an image. They are made from the same steps
// and times as the page, and only when somebody presses a button. Each field is named here, so
// that nothing gets into a copy only because a record has it. None of them was said by anybody.

import { TOOL_OUTCOMES, describeStep, explainNotStarted, hasNotBegun } from "./calls.js";
import { describeCallCost, describeCost, explainCost } from "./costs.js";
import { describeCallCredits, describeServers, explainCredits } from "./credits.js";
import { createCopyButtons } from "./export.js";
import { dateTime, describeOrigin, duration, integer, outcomeOf, shortId, tokenSum } from "./format.js";
import { FAILURES, words } from "./routes.js";
import { BASIS, PARTS, REFUSED, describeMark, describeShare, explainMissingCharts, listCalls, measure } from "./timing.js";
import { traceBoth } from "./trace.js";
import { describeOutcome, describeReason } from "./turn.js";
import {
  COUNTS,
  STATES,
  compareServices,
  countTools,
  describeCoverage,
  describeNoCost,
  describeTool,
  describeTools,
  explainCounts,
  explainNoUsage,
  measureUsage,
} from "./usage.js";
import { createImage } from "./view-image.js";

const FORMAT_VERSION = 1;
const TITLES = { execution: "Execution", performance: "Performance", usage: "Usage & Cost" };
const NOT_RECORDED = "not recorded";

/** Unknown is null, and never left out. */
const orNull = (value) => value ?? null;
const pick = (record, names) => Object.fromEntries(names.map((name) => [name, orNull(record?.[name])]));

// What it is a copy of

const describeRequestResult = (request) => {
  const reason = request.failure ?? request.reason;
  const result = request.response === "unsupported" ? "completed, not answered" : outcomeOf(request);
  return reason ? `${result}: ${words(FAILURES, reason)}` : result;
};

const describeTurnResult = (turn) =>
  turn.failure ? `${describeOutcome(turn)[0]}: ${describeReason(turn)}` : describeOutcome(turn)[0];

/** The lines above the text and the image. */
function describeSubject({ request, turn, missing }) {
  return [
    ["Started", dateTime((turn ?? request).started_at)],
    ...(turn ? [["Device", turn.device_id], ["Voice turn", turn.turn_id], ["Result of the voice turn", describeTurnResult(turn)]] : []),
    ...(request ? [...(turn ? [] : [["Client", request.client_id]]), ["Origin", describeOrigin(request)], ["Result of the request", describeRequestResult(request)]] : []),
    ...(request?.run_id || turn?.run_id ? [["Run", request?.run_id ?? turn.run_id]] : []),
    ...(missing ? [["Not complete", missing]] : []),
  ];
}

const describeTitle = (name, { turn }) => `${TITLES[name]} of a ${turn ? "voice turn" : "request"}`;

// JSON

/** Why a duration is null, or that it is not. Zero is a measurement. */
function describeTiming(step) {
  if (step.seconds !== undefined) return step.seconds === null ? "not_recorded" : "measured";
  // The waiting between the attempts was not measured.
  if (step.attempts) return "not_recorded";
  return step.target && hasNotBegun(step.target.call) ? "not_started" : "not_applicable";
}

const CALL_FIELDS = {
  model: ["call_id", "purpose", "provider", "model", "outcome"],
  tool: ["name", "outcome", "reason", "truncated", "requested_by", "result_sent_to", "offset_seconds", "seconds"],
  preparation: ["outcome", "tools_offered", "offset_seconds", "seconds"],
};

const callAsData = (kind, call) => ({
  kind,
  ...pick(call, CALL_FIELDS[kind]),
  ...(kind === "model" ? pick(call.measured_by_nexus, ["offset_seconds", "seconds", "first_text_seconds"]) : {}),
});

function stepAsData(step) {
  const { label, state, result, note, seconds, calls, call, target, attempts, steps } = step;
  const own = [...calls, ...(call ? [call] : [])].map((each) => callAsData("model", each));
  if (target) own.push(callAsData(target.kind, target.call));
  return {
    label,
    state,
    result: result || null,
    note: note || null,
    seconds: orNull(seconds),
    timing: describeTiming(step),
    calls: [...own, ...(attempts ?? []).map((each) => callAsData("model", each.call))],
    steps: (steps ?? []).map(stepAsData),
  };
}

const rowAsData = ({ kind, label, start, seconds, basis, depth, mark, group }) => ({
  kind,
  label,
  depth,
  start_seconds: start,
  start_basis: start === null ? null : basis,
  seconds,
  first_answer_text_seconds: orNull(mark),
  group: orNull(group),
});

function reportAsData([owner, { reported_by_service: report }]) {
  return {
    call: owner,
    reported: Boolean(report),
    verified: report ? report.verified : null,
    ...pick(report?.timings, ["load_seconds", "prompt_seconds", "generation_seconds"]),
  };
}

function measurementsAsData({ request, turn }) {
  if (request?.kind === "refused_request") return { measurements: null, not_measured: REFUSED };
  const timing = measure(request, turn);
  const { distribution, whole } = timing;
  return {
    measurements: {
      summary: {
        whole_turn_seconds: orNull(turn?.seconds),
        response_latency_seconds: orNull(turn?.response_seconds),
        request_in_harness_seconds: orNull(request?.measured_by_nexus.seconds),
        first_answer_text_seconds: orNull(request?.first_answer_text_seconds),
        held_by_client_seconds: timing.held,
        conversation_held_seconds: timing.busy,
      },
      stages: timing.stages.map(({ kind, label, seconds, group }) => ({ kind, label, seconds, group: orNull(group) })),
      distribution: distribution && {
        whole_seconds: whole,
        parts: distribution.parts.map(({ kind, seconds }) => ({ kind, label: PARTS[kind], seconds, share: seconds / whole })),
        not_recorded: distribution.missing,
      },
      waterfall: timing.rows && timing.rows.map(rowAsData),
      charts_missing_because: explainMissingCharts(timing),
      tool_calls_not_started: timing.notStarted.map((step) => ({ label: describeStep(step), ...pick(step.call, ["name", "outcome", "reason"]) })),
      // Null without the record of the request: then nobody knows whether there were calls.
      reported_by_service: request && listCalls(request).map(reportAsData),
    },
    not_measured: null,
  };
}

const sumAsData = ({ calls, neverSent, counts }) => ({
  model_calls: calls,
  model_calls_never_sent: neverSent,
  // Each count has its own coverage. Null is not known, and 0 is none.
  ...Object.fromEntries(
    COUNTS.map((name) => [name, { tokens: counts[name].tokens, reported_by_calls: counts[name].calls, complete: counts[name].isComplete }]),
  ),
});

const usageCallAsData = ({ label, call, state, counts, unverified }) => ({
  label,
  ...pick(call, CALL_FIELDS.model),
  usage: state,
  ...(state === "not_sent" ? Object.fromEntries(COUNTS.map((name) => [name, 0])) : counts),
  // In no sum.
  unverified,
  cost: orNull(call.cost),
});

function usageAsData(shown) {
  const why = explainNoUsage(shown);
  if (why) return { usage: null, no_usage_because: why, cost: null, duration_seconds: null };
  const { groups, missing, total, services, tools, cost, credits, seconds } = measureUsage(shown.request);
  return {
    usage: {
      total: sumAsData(total),
      calls_may_be_missing_because: missing,
      by_purpose: groups.map((group) => ({
        purpose: group.purpose,
        label: group.label,
        ...sumAsData(group.total),
        calls_may_be_missing_because: group.missing,
        calls: group.entries.map(usageCallAsData),
      })),
      by_provider_and_model: services.map(({ provider, model, total: own }) => ({ provider, model, ...sumAsData(own) })),
      // Tools have no tokens of their own.
      tool_calls: tools && {
        count: tools.length,
        by_outcome: countTools(tools),
        calls: tools.map(({ label, call }) => ({ label, ...pick(call, ["call_id", "name", "outcome", "reason", "requested_by", "result_sent_to", "configured_credits"]) })),
        // As configured, and not reported by the services. Never added across servers.
        configured_credits_by_server: credits,
      },
    },
    no_usage_because: null,
    cost,
    duration_seconds: seconds,
  };
}

const AS_DATA = {
  execution: ({ request, turn }) => ({ steps: traceBoth(request, turn).map(stepAsData) }),
  performance: measurementsAsData,
  usage: usageAsData,
};

function viewAsJson(name, shown) {
  const { request, turn, missing } = shown;
  const data = {
    view: name,
    format_version: FORMAT_VERSION,
    contains_conversation_text: false,
    started_at: (turn ?? request).started_at,
    run_id: orNull(request?.run_id ?? turn?.run_id),
    not_complete_because: missing || null,
    request: request && {
      client_id: request.client_id,
      origin: orNull(request.origin),
      outcome: outcomeOf(request),
      response: orNull(request.response),
      failure: orNull(request.failure ?? request.reason),
    },
    voice_turn: turn && pick(turn, ["turn_id", "device_id", "outcome", "playback", "failed_stage", "failure"]),
    ...AS_DATA[name](shown),
  };
  return `${JSON.stringify(data, null, 2)}\n`;
}

// Text

const time = (seconds) => (seconds === null ? NOT_RECORDED : duration(seconds));
const indent = (depth) => "  ".repeat(depth);

/** What a step was doing within its time. Its own call is already the step. */
const describeCallWithin = ({ model, outcome, measured_by_nexus: { seconds } }) =>
  `Asked ${model ?? "a model"}: ${words({}, outcome)}, ${time(seconds)} of it`;

function stepAsLines(step, number, depth) {
  const { label, state, result, note, calls, attempts = [], steps = [] } = step;
  const timing = describeTiming(step);
  const parts = [
    `${number} ${label}`,
    ...(state === "start" ? [] : [`[${state}]`]),
    ...(timing === "measured" || timing === "not_recorded" ? [time(step.seconds)] : []),
    ...[result, note].filter(Boolean),
  ];
  return [
    `${indent(depth)}${parts.join(" · ")}`,
    ...calls.map((call) => `${indent(depth + 1)}- ${describeCallWithin(call)}`),
    ...attempts.map((each) => `${indent(depth + 1)}- ${describeStep(each)}: ${time(each.call.measured_by_nexus.seconds)}`),
    ...steps.flatMap((each, index) => stepAsLines(each, `${number}${index + 1}.`, depth + 1)),
  ];
}

const describeStart = ({ start, basis }) =>
  start === null ? `start ${NOT_RECORDED}` : `from ${start ? duration(start) : "0 s"}${basis === "measured" ? "" : ` (${basis})`}`;

function measurementsAsSections({ request, turn }) {
  if (request?.kind === "refused_request") return [[REFUSED]];
  const timing = measure(request, turn);
  const { distribution, whole, rows, held, busy } = timing;
  const sections = [
    [
      "Summary",
      ...timing.summary.map(([name, seconds]) => `${name}: ${time(seconds)}`),
      ...(held === null ? [] : [`Answer held by the client: ${time(held)}`]),
      ...(busy === null ? [] : [`Conversation free again after: ${time(busy)}`]),
    ],
    [
      "Duration of each stage",
      ...(timing.stages.length ? timing.stages.map(({ label, seconds }) => `${label}: ${time(seconds)}`) : ["No stage is recorded."]),
    ],
  ];
  if (rows && distribution) {
    sections.push([
      "Distribution of measured time",
      ...distribution.parts.map(({ kind, seconds }) => `${PARTS[kind]}: ${duration(seconds)}, ${describeShare(seconds / whole)}`),
      ...(distribution.missing.length ? [`Not recorded, so its time is in the part around it: ${distribution.missing.join(", ")}`] : []),
    ]);
  }
  const why = explainMissingCharts(timing);
  if (why) sections.push([why]);
  if (rows) {
    const marked = rows.find(({ mark, start }) => orNull(mark) !== null && start !== null);
    const used = new Set(rows.filter(({ start }) => start !== null).map(({ basis }) => basis));
    sections.push([
      `Waterfall, 0 to ${duration(whole)}`,
      ...rows.map((row) => `${indent(row.depth)}${row.label}: ${describeStart(row)}, for ${time(row.seconds)}`),
      ...(marked ? [describeMark(marked)] : []),
      ...Object.keys(BASIS).filter((basis) => basis !== "measured" && used.has(basis)).map((basis) => `(${basis}) ${BASIS[basis]}`),
    ]);
  }
  if (timing.notStarted.length) {
    sections.push(["Tool calls that did not start", ...timing.notStarted.map((step) => `${describeStep(step)}: ${explainNotStarted(step.call)}`)]);
  }
  const reports = request ? listCalls(request).map(reportAsData) : [];
  if (reports.length) {
    sections.push([
      "Reported by the service, within the model calls above and not measured by Nexus",
      ...reports.map(({ call, reported, verified, load_seconds: load, prompt_seconds: prompt, generation_seconds: generation }) =>
        reported
          ? `${call}: ${verified ? "verified" : "not verified"}, model loading ${time(load)}, prompt processing ${time(prompt)}, generation ${time(generation)}`
          : `${call}: the service reported no times`,
      ),
    ]);
  }
  return sections;
}

const describeCounts = (write) =>
  `input ${write("input_tokens")} (cached ${write("cached_input_tokens")}), output ${write("output_tokens")}`;
const describeSum = ({ counts }) => describeCounts((name) => (counts[name].tokens === null ? "not known" : tokenSum(counts[name])));
const describeOwn = (counts) => describeCounts((name) => (counts[name] === null ? "not known" : integer(counts[name])));

function usageCallAsLine({ label, call, state, counts, unverified }) {
  const { provider, model, outcome } = call;
  const parts = [
    label,
    ...[provider, model].filter(Boolean),
    state === "reported" || state === "incomplete" ? describeOwn(counts) : STATES[state],
    ...(unverified ? [describeOwn(unverified)] : []),
    ...(outcome === "completed" ? [] : [words({}, outcome)]),
    ...[describeCallCost(call)].filter(Boolean),
  ];
  return `${indent(1)}${parts.join(" · ")}`;
}

function usageAsSections(shown) {
  const why = explainNoUsage(shown);
  if (why) return [[why], [`Cost: ${describeNoCost(shown)}`]];
  const usage = measureUsage(shown.request);
  const { groups, total, tools, cost, credits, seconds } = usage;
  const compared = compareServices(usage);
  return [
    [
      "Tokens of the request",
      `Input: ${describeCoverage(total, total.counts.input_tokens).toLowerCase()}`,
      `Cached input: ${describeCoverage(total, total.counts.cached_input_tokens).toLowerCase()}`,
      `Output: ${describeCoverage(total, total.counts.output_tokens).toLowerCase()}`,
      `Total: ${describeSum(total)}`,
    ],
    ...groups.map(({ label, rows, missing, total: own }) => [
      `${label}: ${describeSum(own)}`,
      ...missing.map((text) => `${indent(1)}${text}`),
      ...rows.map(({ entry, tool }) => (entry ? usageCallAsLine(entry) : `${indent(2)}${tool.label} · ${words(TOOL_OUTCOMES, tool.call.outcome)} · ${describeCallCredits(tool.call)}. ${describeTool(tool)}`)),
    ]),
    ...(groups.length ? [] : [["No model was called."]]),
    ...(compared.length ? [["By provider and model", ...compared.map(({ provider, model, total: own }) => `${provider ?? "Provider not known"} · ${model ?? "model not known"}: ${describeSum(own)}`)]] : []),
    [`Cost: ${describeCost(cost)}`, `Duration of the request: ${time(seconds)}`, `Tool calls: ${describeTools(tools)}`, ...(credits.length ? [`Credits by MCP server: ${describeServers(credits)}`] : [])],
    [...explainCounts(usage, shown.turn), ...explainCost(cost), ...explainCredits(credits)],
  ];
}

const AS_SECTIONS = {
  execution: ({ request, turn }) => [["Steps, in their order", ...traceBoth(request, turn).flatMap((step, index) => stepAsLines(step, `${index + 1}.`, 0))]],
  performance: measurementsAsSections,
  usage: usageAsSections,
};

function viewAsText(name, shown) {
  const sections = [
    [describeTitle(name, shown), "This text contains nothing that was said.", "", ...describeSubject(shown).map(([label, value]) => `${label}: ${value}`)],
    ...AS_SECTIONS[name](shown),
  ];
  return `${sections.map((lines) => lines.join("\n")).join("\n\n")}\n`;
}

// Buttons

/**
 * `getShown` returns the `request`, the `turn` and what is `missing`, as they are on the page, and
 * `draw` the elements for the image. While the other record is looked for, nothing can be copied.
 */
export function createViewExport(name, getShown, draw) {
  const title = TITLES[name];
  const createPng = async () => {
    const shown = getShown();
    const { blob, scale } = await createImage(describeTitle(name, shown), describeSubject(shown), draw());
    return [blob, scale < 1 ? "as image, complete but with a lower resolution because of its length" : "as image"];
  };
  const getFileName = () => {
    const { request, turn } = getShown();
    const id = request?.run_id ?? turn?.run_id ?? turn?.turn_id;
    return `nexus-${name}-${id ? shortId(id) : "refused"}.png`;
  };
  const root = createCopyButtons(`Copy ${title}`, "Copies this view, without what was said.", [
    { icon: "text", name: `Copy ${title} as text, without what was said`, create: () => [viewAsText(name, getShown()), "as text"] },
    { icon: "json", name: `Copy ${title} as JSON, without what was said`, create: () => [viewAsJson(name, getShown()), "as JSON"] },
    { icon: "image", name: `Copy ${title} as image, without what was said`, type: "image/png", create: createPng, getFileName },
  ]);
  const buttons = [...root.querySelectorAll(".icon-button")];
  return {
    root,
    setWaiting(isWaiting) {
      for (const button of buttons) button.disabled = isWaiting;
    },
  };
}
