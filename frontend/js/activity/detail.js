import {
  dateTime,
  duration,
  firstTextSeconds,
  integer,
  outcomeOf,
  percent,
  rate,
} from "./format.js";
import { createExecution } from "./execution.js";
import { createInspection, forgetInspections } from "./inspect.js";
import { createRequestExport } from "./requests-export.js";
import { FAILURES, REASONS, ROUTES, describeRequestLanguage, words } from "./routes.js";
import { describe } from "../shared/dom.js";
import { languageName } from "../shared/languages.js";

// Why no further router was asked, or why one was.
const CHAIN = {
  stopped_selected: "Stopped: a skill was selected",
  stopped_unsupported: "Stopped: no skill can do this",
  stopped_by_policy: "Stopped: this outcome is not passed on here",
  continued_no_match: "Continued: no opinion",
  continued_by_policy: "Continued: this outcome is passed on here",
  chain_ended: "Ended: no further router",
};

const PURPOSES = { routing: "Routing", conversation: "Conversation", skill: "Skill" };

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

/** Which call it was and what it was given, without any text of it. */
function callEntries({ purpose, provider, model, prompt, answer_schema: schema, call_id: id }) {
  const known = [
    ["Provider", provider ?? "Not known"],
    ["Model", model ?? "Not known"],
  ];
  if (!id) return known;
  return [
    ["Purpose", words(PURPOSES, purpose)],
    ...known,
    ["Prompt", prompt ? `${prompt.name} · ${prompt.fingerprint}` : "Not named"],
    // Nexus gives models no tools, so nothing here is a tool call.
    ["Answer format", schema ? `JSON schema · ${schema}` : "Free text"],
  ];
}

/** Where each model call of the shown request is in Diagnostics. */
const places = new Map();

/** A skill as it was offered to a model, with the arguments that the model could fill in. */
const describeSkill = ({ name, arguments: names }) =>
  `${name ?? "Not known"}${names.length ? ` (${names.map((n) => n ?? "not known").join(", ")})` : ""}`;

/** What was sent and answered, on demand. Calls from before they had names cannot be found. */
const inspection = (call, record) => (call.call_id ? [createInspection(record, call.call_id)] : []);

/** The measurements of a router's call, for whoever opens them. */
function routerCallDetails(call, offered, record) {
  const root = create("details", "call-details");
  places.set(call, root);
  const skills = offered.length ? [["Skills offered", offered.map(describeSkill).join(", ")]] : [];
  root.append(
    create("summary", "", "Model call"),
    facts([
      ...skills,
      ...callEntries(call),
      ["Duration, measured by Nexus", duration(call.measured_by_nexus.seconds)],
    ]),
    ...inspection(call, record),
    providerSection(call),
  );
  return root;
}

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

function attempts(route, record) {
  const list = create("ol", "stages");
  for (const [index, attempt] of route.attempts.entries()) {
    const { router, outcome, seconds, then, reason, offered, model_call: call } = attempt;
    const row = create("li");
    const found = create("span", "outcome", words(ROUTES, outcome));
    found.dataset.outcome = outcome;
    row.append(
      create("span", "", `${index + 1}. ${router ?? "Not known"}`),
      create("span", "value", duration(seconds)),
      found,
      create("span", "note", words(CHAIN, then)),
    );
    if (reason) row.append(create("span", "note router-call", words(REASONS, reason)));
    if (call) row.append(routerCall(call), routerCallDetails(call, offered, record));
    list.append(row);
  }
  return list;
}

/** Calls of routing that never returned, so that they do not look as if there were none. */
function interruptedCalls(calls, record) {
  const list = create("ul", "stages");
  for (const call of calls) {
    const row = create("li");
    row.append(routerCall(call), routerCallDetails(call, [], record));
    list.append(row);
  }
  return list;
}

function routingSection(record) {
  const { route, skill } = record.measured_by_nexus;
  if (!route) return [];
  const note = (text) => [section("Routing", create("p", "note", text))];
  if (!route.attempts) return note("This record is from before Nexus kept how a request was routed.");
  if (route.outcome === null) {
    const calls = route.interrupted_model_calls;
    const [root] = note(
      calls.length
        ? "Routing had asked a model, and ended without a decision."
        : "Routing ended without a decision.",
    );
    if (calls.length) root.append(interruptedCalls(calls, record));
    return [root];
  }
  const entries = [["Outcome", words(ROUTES, route.outcome)]];
  if (route.outcome === "selected") entries.push(["Skill", skill?.name ?? "Not known"]);
  return [section("Routing", facts(entries), ...(route.attempts.length ? [attempts(route, record)] : []))];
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

const POLICIES = {
  automatic: "Automatic: like the request",
  fixed: "Fixed",
  random: "Random: one of several",
};

/** Why the answer has its language, or nothing if it only follows the request. */
function explainLanguage({ request, response, policy, response_source: source }, skill) {
  if (!request || !response) return [];
  if (request === response) {
    if (source !== "skill") return [];
    const chosen = `The request and the answer were both in ${languageName(response)}. The skill ${skill} chose the language of the answer itself, whatever that of the request was.`;
    return [create("p", "language-reason", chosen)];
  }
  const reasons = {
    policy:
      policy === "random"
        ? `the setting of the skill ${skill} picks one of several languages at random`
        : `the setting of the skill ${skill} fixes it, whatever the language of the request is`,
    router: `the router understood the request as ${languageName(response)}, and it goes first`,
    skill: `the skill ${skill} chose it itself`,
  };
  const why = reasons[source] ? `, because ${reasons[source]}` : "";
  const text = `The request was in ${languageName(request)} and the answer in ${languageName(response)}${why}.`;
  return [create("p", "language-reason", text)];
}

/** As it was recorded then. The settings may be others by now. */
function languageSection({ language, measured_by_nexus: { skill } }) {
  const title = "Language";
  if (!language) {
    const text = "This record is from before Nexus kept how the language was decided.";
    return skill ? [section(title, create("p", "note", text))] : [];
  }
  const { request, policy, response } = language;
  if (!request && !policy) return [];
  const name = skill?.name ?? "that was chosen";
  const entries = [["Request language", request ? describeRequestLanguage(language) : "Not known"]];
  if (policy) {
    entries.push(
      ["Language policy", words(POLICIES, policy)],
      ["Policy source", language.policy_source === "settings" ? `Setting of the skill ${name}` : "Default, without a setting"],
      ["Response language", response ? languageName(response) : "Not known"],
    );
  } else {
    entries.push(["Language policy", "None: only skills have one"]);
  }
  return [section(title, facts(entries), ...explainLanguage(language, name))];
}

// The three views. Diagnostics alone can show what was said, and only after a click there.

const VIEWS = { diagnostics: "Diagnostics", execution: "Execution", performance: "Performance" };

/** `contents` has a function for each view, which is called when the view is first shown. */

function createViews(contents) {
  const tabs = create("div", "detail-tabs");
  tabs.role = "tablist";
  tabs.setAttribute("aria-label", "Views of the request");
  const names = Object.keys(VIEWS);
  const buttons = {};
  const panels = {};
  let chosen;

  function show(name) {
    if (name !== "diagnostics") forgetInspections();
    chosen = name;
    if (!panels[name].hasChildNodes()) panels[name].append(...contents[name]());
    for (const each of names) {
      const isShown = each === name;
      buttons[each].setAttribute("aria-selected", String(isShown));
      buttons[each].tabIndex = isShown ? 0 : -1;
      panels[each].hidden = !isShown;
    }
  }

  for (const name of names) {
    const button = (buttons[name] = create("button", "", VIEWS[name]));
    button.type = "button";
    button.role = "tab";
    button.id = `detail-tab-${name}`;
    button.setAttribute("aria-controls", `detail-panel-${name}`);
    button.addEventListener("click", () => show(name));
    const panel = (panels[name] = create("div", "detail-view"));
    panel.role = "tabpanel";
    panel.id = `detail-panel-${name}`;
    panel.setAttribute("aria-labelledby", button.id);
    tabs.append(button);
  }
  tabs.addEventListener("keydown", (event) => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!move) return;
    event.preventDefault();
    const next = names[(names.indexOf(chosen) + move + names.length) % names.length];
    show(next);
    buttons[next].focus();
  });
  show("diagnostics");
  return { elements: [tabs, ...names.map((name) => panels[name])], show };
}

/** Lead from the flowchart to the measurements of a call. Its content still needs a click. */
function showPlace(place) {
  if (!place) return;
  if (place.tagName === "DETAILS") place.open = true;
  const target = place.querySelector("summary, h3");
  if (target.tagName === "H3") target.tabIndex = -1;
  place.scrollIntoView({ block: "start" });
  target.focus({ preventScroll: true });
  place.dataset.found = "";
  setTimeout(() => delete place.dataset.found, 2000);
}

const PERFORMANCE = "This view is not available yet. The measured times are in Execution and Diagnostics.";

export function renderDetail(body, record) {
  forgetInspections();
  places.clear();
  const outcome = outcomeOf(record);
  const status = create("p", "detail-outcome");
  const label = create("span", "outcome", outcome);
  label.dataset.outcome = outcome;
  status.append(label);
  const reason = record.failure ?? record.reason;
  if (reason) status.append(create("span", "", words(FAILURES, reason)));
  if (record.response === "unsupported") status.append(create("span", "", "Not answered"));

  let views;
  const showCall = (call) => {
    views.show("diagnostics");
    showPlace(places.get(call));
  };
  views = createViews({
    diagnostics: () => diagnostics(record),
    execution: () => [createExecution(record, showCall)],
    performance: () => [create("p", "note", PERFORMANCE)],
  });
  body.replaceChildren(
    status,
    ...(record.run_id ? [identifier(record.run_id)] : []),
    // Above the views, so that all of them have it.
    createRequestExport(record),
    ...views.elements,
  );
}

function diagnostics(record) {
  if (record.kind === "refused_request") {
    const note = "It was refused before it became a run, so there is no run ID and nothing was measured.";
    return [
      facts([["Refused", dateTime(record.started_at)], ["Client", record.client_id]]),
      create("p", "note", note),
    ];
  }
  const call = record.model_call;
  const route = record.measured_by_nexus.route;
  const routed =
    route?.interrupted_model_calls?.length || route?.attempts?.some((attempt) => attempt.model_call);
  const measured = [
    ["Total duration", duration(record.measured_by_nexus.seconds)],
    ...(call && !record.measured_by_nexus.skill ? [["First visible text", duration(firstTextSeconds(record))]] : []),
  ];
  const answer = call ? providerSection(call) : null;
  if (call) places.set(call, answer);
  return [
    facts([
      ["Started", dateTime(record.started_at)],
      ["Client", record.client_id],
      ...(call ? callEntries(call) : []),
    ]),
    section("Measured by Nexus", stages(record), facts(measured)),
    ...routingSection(record),
    ...languageSection(record),
    ...(call
      ? [answer, historySection(call), ...inspection(call, record)]
      : [create("p", "note", routed ? "No model was called for the answer." : "No model was called.")]),
  ];
}
