import {
  UNKNOWN,
  dateTime,
  duration,
  firstTextSeconds,
  integer,
  outcomeOf,
  percent,
  rate,
} from "./format.js";
import { describe } from "../shared/dom.js";

const FAILURES = {
  routing_failed: "Routing failed",
  skill_failed: "The skill failed",
  timeout: "A step took too long",
  internal_error: "Internal error",
  model_busy: "The model was busy",
  model_unavailable: "The model was unavailable",
  model_failed: "The model gave no usable answer",
  answer_truncated: "The answer reached the token limit",
  invalid_request: "The message was not acceptable",
  conversation_not_found: "The conversation was unknown",
  conversation_busy: "The conversation was busy",
};

// What a router, or all of them together, found.
const ROUTES = {
  selected: "Skill selected",
  no_match: "No match",
  unsupported: "Not supported",
  uncertain: "Uncertain",
  ambiguous: "Ambiguous",
  failed: "Failed",
};

// Why no further router was asked, or why one was.
const CHAIN = {
  stopped_selected: "Stopped: a skill was selected",
  stopped_unsupported: "Stopped: no skill can do this",
  stopped_by_policy: "Stopped: this outcome is not passed on here",
  continued_no_match: "Continued: no opinion",
  continued_by_policy: "Continued: this outcome is passed on here",
  chain_ended: "Ended: no further router",
};

// The stages of a request, in order. Each has an offset and a duration measured by Nexus.
const STAGES = [
  { id: "route", label: () => "Routing", of: (record) => record.measured_by_nexus.route },
  {
    id: "skill",
    label: (step) => `Skill ${step.name ?? ""}`,
    of: (record) => record.measured_by_nexus.skill,
  },
  {
    id: "model",
    label: (_, record) => (record.measured_by_nexus.skill ? "Model call, within the skill" : "Model call"),
    of: (record) => record.model_call?.measured_by_nexus,
  },
];

function create(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function section(title, ...content) {
  const root = create("section");
  root.append(create("h3", "", title), ...content);
  return root;
}

function facts(entries) {
  const list = create("dl", "facts");
  describe(list, entries);
  return list;
}

function identifier(id) {
  const line = create("p", "identifier");
  const text = create("code", "", id);
  const button = create("button", "quiet-button", "Copy");
  button.type = "button";
  button.setAttribute("aria-label", "Copy run ID");
  const status = create("span", "visually-hidden");
  status.role = "status";
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(id);
      button.textContent = "Copied";
    } catch {
      // Not permitted; the user can still copy the marked text.
      getSelection().selectAllChildren(text);
      button.textContent = "Marked";
    }
    status.textContent = `Run ID ${button.textContent.toLowerCase()}`;
    setTimeout(() => {
      button.textContent = "Copy";
      status.textContent = "";
    }, 2000);
  });
  line.append(text, button, status);
  return line;
}

function stages(record) {
  const total = record.measured_by_nexus.seconds;
  const list = create("ul", "stages");
  for (const { id, label, of } of STAGES) {
    const step = of(record);
    if (!step) continue;
    const row = create("li");
    const track = create("span", "track");
    row.dataset.stage = id;
    row.append(create("span", "", label(step, record)), create("span", "value", duration(step.seconds)), track);
    if (total && step.offset_seconds !== null && step.seconds !== null) {
      const share = (seconds) => `${Math.min(100, (seconds / total) * 100)}%`;
      const bar = create("span", "bar");
      bar.style.left = share(step.offset_seconds);
      bar.style.width = share(step.seconds);
      track.append(bar);
      const first = id === "model" ? firstTextSeconds(record) : null;
      if (first !== null) {
        const marker = create("span", "marker");
        marker.style.left = share(first);
        marker.title = `First visible text after ${duration(first)}`;
        track.append(marker);
      }
    }
    list.append(row);
  }
  return list;
}

/** Words for a value of the backend. One that is not known here is shown as it is. */
const words = (texts, value) => (value === null ? UNKNOWN : (texts[value] ?? value.replaceAll("_", " ")));

/** The model call of a router, which is in no total of the page. */
function routerCall(call) {
  const report = call.reported_by_service;
  const usage = report?.verified ? report.verified_usage : null;
  const tokens = usage
    ? `${integer(usage.input_tokens)} input and ${integer(usage.output_tokens)} output tokens`
    : "tokens not known";
  const failure = call.outcome === "completed" ? "" : ` · ${words({}, call.outcome)}`;
  return create("span", "note router-call", `Asked ${call.model ?? "a model"} · ${tokens}${failure}`);
}

function attempts(route) {
  const list = create("ol", "stages");
  for (const [index, { router, outcome, seconds, then, model_call: call }] of route.attempts.entries()) {
    const row = create("li");
    const found = create("span", "outcome", words(ROUTES, outcome));
    found.dataset.outcome = outcome;
    row.append(
      create("span", "", `${index + 1}. ${router ?? "Not known"}`),
      create("span", "value", duration(seconds)),
      found,
      create("span", "note", words(CHAIN, then)),
    );
    if (call) row.append(routerCall(call));
    list.append(row);
  }
  return list;
}

function routingSection({ measured_by_nexus: { route, skill } }) {
  if (!route) return [];
  const note = (text) => [section("Routing", create("p", "note", text))];
  if (!route.attempts) return note("This record is from before Nexus kept how a request was routed.");
  if (route.outcome === null) return note("Routing ended without a decision.");
  const entries = [["Outcome", words(ROUTES, route.outcome)]];
  if (route.outcome === "selected") entries.push(["Skill", skill?.name ?? "Not known"]);
  return [section("Routing", facts(entries), ...(route.attempts.length ? [attempts(route)] : []))];
}

function usageEntries(usage) {
  const { input_tokens: input, cached_input_tokens: cached, output_tokens: output } = usage;
  const share = cached !== null && input ? ` (${percent(cached / input)})` : "";
  return [
    ["Input tokens", integer(input)],
    ["Cached input", integer(cached) + share],
    ["Output tokens", integer(output)],
  ];
}

function providerSection(call) {
  const report = call.reported_by_service;
  const title = "Reported by the provider";
  if (!report) {
    return section(title, create("p", "note", "The provider reported no measurements."));
  }
  const timings = report.timings;
  const usage = report.verified ? report.verified_usage : report.unverified_usage;
  const output = report.verified ? report.verified_usage?.output_tokens : null;
  const generation = timings?.generation_seconds;
  const throughput = output != null && generation ? output / generation : null;
  const badge = create("p", "verification", report.verified ? "Verified" : "Not verified");
  badge.dataset.verified = report.verified;
  badge.append(
    create(
      "span",
      "note",
      report.verified
        ? "The report arrived in a complete stream."
        : "The stream was invalid or interrupted. These values are in no total.",
    ),
  );
  return section(
    title,
    badge,
    facts([
      ["Model loading", duration(timings?.load_seconds)],
      ["Prompt processing", duration(timings?.prompt_seconds)],
      ["Generation", duration(generation)],
      ["Generation speed", rate(throughput, "tokens/s")],
      ...(usage ? usageEntries(usage) : [["Tokens", "Not reported"]]),
    ]),
  );
}

function historySection({ measured_by_nexus: measured }) {
  return section(
    "Conversation history",
    facts([
      ["Earlier turns", integer(measured.history_turns)],
      ["Turns sent", integer(measured.history_turns_sent)],
      ["Characters sent", integer(measured.history_characters_sent)],
    ]),
  );
}

export function renderDetail(body, record) {
  const outcome = outcomeOf(record);
  const status = create("p", "detail-outcome");
  const label = create("span", "outcome", outcome);
  label.dataset.outcome = outcome;
  status.append(label);
  const reason = record.failure ?? record.reason;
  if (reason) status.append(create("span", "", FAILURES[reason] ?? reason.replaceAll("_", " ")));

  if (record.kind === "refused_request") {
    const note = "It was refused before it became a run, so there is no run ID and nothing was measured.";
    body.replaceChildren(
      status,
      facts([["Refused", dateTime(record.started_at)], ["Client", record.client_id]]),
      create("p", "note", note),
    );
    return;
  }
  const call = record.model_call;
  const routed = record.measured_by_nexus.route?.attempts?.some((attempt) => attempt.model_call);
  const measured = [
    ["Total duration", duration(record.measured_by_nexus.seconds)],
    ...(call && !record.measured_by_nexus.skill ? [["First visible text", duration(firstTextSeconds(record))]] : []),
  ];
  body.replaceChildren(
    status,
    identifier(record.run_id),
    facts([
      ["Started", dateTime(record.started_at)],
      ["Client", record.client_id],
      ...(call ? [["Provider", call.provider ?? "Not known"], ["Model", call.model ?? "Not known"]] : []),
    ]),
    section("Measured by Nexus", stages(record), facts(measured)),
    ...routingSection(record),
    ...(call
      ? [providerSection(call), historySection(call)]
      : [create("p", "note", routed ? "No model was called for the answer." : "No model was called.")]),
  );
}
