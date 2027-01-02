// Copies of the listed requests, and of a single one. The records are on the page already and hold nothing that was
// said. What models were sent and answered is asked for only by the button that says so, from
// the same place as in the details, and is not kept here.

import { ApiError, getInspectedRun } from "../shared/api.js";
import { answerCalls, hasCallLists, sumTokens } from "./calls.js";
import { sumCredits } from "./credits.js";
import { createCopyButtons, rowsAsCsv } from "./export.js";
import { plural } from "./format.js";

const asLines = (values) => values.map((value) => `${JSON.stringify(value)}\n`).join("");

/** All model calls of a request that its record names, in any part of it. */
function callsOf(record) {
  const route = record.measured_by_nexus?.route;
  const routing = (route?.attempts ?? []).map(({ model_call: call }) => call);
  return [...routing, ...(route?.interrupted_model_calls ?? []), ...answerCalls(record)].filter(Boolean);
}

/** What is stored about the content of a request, or `null` if there is nothing (any more). */
async function inspect(record) {
  // Without a call, there is nothing to ask for. Earlier records do not name theirs.
  if (!callsOf(record).some(({ call_id: id }) => id)) return null;
  try {
    return await getInspectedRun(record.run_id);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

/** One request in each line, in the form of the copy in its details. */
async function withContent(records) {
  const lines = [];
  // One after the other: Nexus reads its files anew for each, beside its other work.
  for (const record of records) {
    const inspected = await inspect(record);
    lines.push({ contains_conversation_text: inspected !== null, request: record, inspected });
  }
  return lines;
}

const withoutContent = (records) =>
  records.map((record) => ({ contains_conversation_text: false, request: record }));

// CSV

const prefixed = (prefix, values) =>
  Object.entries(values).map(([name, value]) => [`${prefix}_${name}`, value]);

function flattenCall(prefix, call) {
  if (!call) return [];
  const { prompt, measured_by_nexus: measured, reported_by_service: report, cost, ...rest } = call;
  return prefixed(prefix, {
    ...rest,
    prompt: prompt?.name,
    prompt_fingerprint: prompt?.fingerprint,
    ...measured,
    usage_verified: report?.verified,
    // Unverified numbers would look like all others in a table.
    ...report?.verified_usage,
    ...Object.fromEntries(prefixed("service", report?.timings ?? {})),
    ...Object.fromEntries(prefixed("cost", cost ?? {})),
  });
}

function flattenAttempt({ router, model_call: call, offered, ...rest }) {
  const prefix = `router_${router ?? "unnamed"}`;
  return [
    ...prefixed(prefix, { ...rest, offered: offered.map(({ name }) => name).join(" ") }),
    ...flattenCall(`${prefix}_call`, call),
  ];
}

/**
 * Counts and sums of the calls for the answer, without those of routers. Nothing if the record
 * cannot say how many there were. Sums have verified tokens only, and say from how many calls.
 */
function aggregate(record) {
  if (!hasCallLists(record)) return [];
  const input = sumTokens(answerCalls(record), "input_tokens");
  const output = sumTokens(answerCalls(record), "output_tokens");
  return [
    ["conversation_model_call_count", answerCalls(record).length],
    ["conversation_input_tokens", input.tokens],
    ["conversation_input_tokens_call_count", input.calls],
    ["conversation_output_tokens", output.tokens],
    ["conversation_output_tokens_call_count", output.calls],
    ["tool_call_count", record.tool_calls.length],
    ["tool_call_completed_count", record.tool_calls.filter(({ outcome }) => outcome === "completed").length],
    // As configured, and not reported. Each server for itself, like the routers.
    ...sumCredits(record.tool_calls).flatMap(({ server, credits, credited_calls: credited, tool_calls: calls }) =>
      prefixed(`configured_credits_${server ?? "other"}`, { sum: credits, credited_call_count: credited, call_count: calls }),
    ),
  ];
}

function flatten(record) {
  // One row for each request, so it has the last model call and numbers about all. JSONL has each.
  const { earlier_model_calls: _earlier, tool_calls: _tools, ...single } = record;
  const { measured_by_nexus: measured, language, model_call: call, ...rest } = single;
  const { route, skill, tool_preparation: preparation } = measured ?? {};
  return Object.fromEntries([
    ["contains_conversation_text", false],
    ...Object.entries(rest),
    ["seconds", measured?.seconds],
    ["conversation_held_seconds", measured?.conversation_held_seconds],
    ["route_outcome", route?.outcome],
    ["route_seconds", route?.seconds],
    ["skill", skill?.name],
    ["skill_offset_seconds", skill?.offset_seconds],
    ["skill_seconds", skill?.seconds],
    ["tool_preparation_seconds", preparation?.seconds],
    ["tool_preparation_outcome", preparation?.outcome],
    ...prefixed("language", language ?? {}),
    ...(route?.attempts ?? []).flatMap(flattenAttempt),
    ["interrupted_call_ids", (route?.interrupted_model_calls ?? []).map(({ call_id: id }) => id).join(" ")],
    ...aggregate(record),
    ...flattenCall("model_call", call),
  ]);
}

/** For the details of one request. As with a voice turn, only the table is without what was said. */
export function createRequestExport(record) {
  const createJson = async () => {
    const [copy] = await withContent([record]);
    const content = copy.inspected ? "with what was said" : "but nothing that was said is stored";
    return [`${JSON.stringify(copy, null, 2)}\n`, `as JSON, ${content}`];
  };
  return createCopyButtons("Copy this request", "JSON contains what was said, if it is stored. CSV does not.", [
    { icon: "json", name: "Copy as JSON with stored model calls, with what was said", create: createJson },
    { icon: "csv", name: "Copy measurements as CSV, without what was said", create: () => [rowsAsCsv([flatten(record)]), "as CSV"] },
  ]);
}

/** `getList` returns the records on the page, and how many match the filters. */
export function createRequestsExport(getList) {
  const count = ({ records, matching }) =>
    matching > records.length ? `the newest ${records.length} of ${matching} requests` : plural(records.length, "request");
  const create = (name, format) => () => {
    const list = getList();
    return [format(list.records), `${count(list)} as ${name}`];
  };
  const createWithContent = async () => {
    const list = getList();
    const lines = await withContent(list.records);
    const found = lines.filter(({ inspected }) => inspected).length;
    return [asLines(lines), `${count(list)} as JSONL, ${found} of them with what was said`];
  };
  return createCopyButtons("Copy the listed requests", "Copies the listed requests. Only the last button includes what was said, if it is stored.", [
    { icon: "json", name: "Copy the listed requests as JSONL, without what was said", create: create("JSONL", (records) => asLines(withoutContent(records))) },
    { icon: "csv", name: "Copy the listed requests as CSV, without what was said", create: create("CSV", (records) => rowsAsCsv(records.map(flatten))) },
    { icon: "text", name: "Copy the listed requests as JSONL with stored model calls, with what was said", create: createWithContent },
  ]);
}
