import { getActivity } from "../shared/api.js";
import { describe, setText } from "../shared/dom.js";
import { answerCalls, sumTokens } from "./calls.js";
import { renderDetail } from "./detail.js";
import {
  UNKNOWN,
  clockTime,
  dateTime,
  duration,
  integer,
  keyOf,
  outcomeOf,
  percent,
  plural,
  shortDateTime,
  shortId,
  tokenSum,
} from "./format.js";
import { forgetInspections } from "./inspect.js";
import { createRequestsExport } from "./requests-export.js";
import { onRunChange, setRun, wantedRun } from "./run-search.js";
import { createTimeline } from "./timeline.js";
import { renderUsageTotals } from "./usage-totals.js";

const POLL_INTERVAL_MS = 5000;
const PERIODS = { "1h": "last hour", "24h": "last 24 hours", "7d": "last 7 days", all: "everything" };
// The value of the model filter; a model cannot have an empty name.
const ALL_MODELS = "*";

const element = (id) => document.getElementById(id);
const view = element("view-activity");
const content = element("activity-content");
const state = element("activity-state");
const problem = element("activity-problem");
const updated = element("activity-updated");
const period = element("activity-period");
const custom = element("activity-custom");
const from = element("activity-from");
const to = element("activity-to");
const model = element("activity-model");
const client = element("activity-client");
const origin = element("activity-origin");
const outcome = element("activity-outcome");
const rows = element("activity-rows");
const detail = element("activity-detail");
// Also in activity.css.
const besideTable = matchMedia("(min-width: 80rem)");

/** What the page shows: the last answer, and the choices of the user. */
let activity = null;
let updatedAt = null;
// The selected record itself, so that it stays even if it leaves the list.
let selected = null;
let sorting = { column: "time", descending: true };

const timeline = createTimeline((key) => select(key));

// Table. `value` is used for sorting, and unknown ones always come last. `minor` columns
// are left out if there is little room, beginning with 1.

const COLUMNS = [
  { id: "time", label: "Time", value: (r) => Date.parse(r.started_at), text: (r) => clockTime(r.started_at) },
  { id: "run", label: "Run", value: (r) => r.run_id ?? null, text: (r) => (r.run_id ? shortId(r.run_id) : UNKNOWN), minor: 2 },
  { id: "client", label: "Client", value: (r) => r.client_id, text: (r) => r.client_id, minor: 1 },
  {
    id: "model",
    label: "Model",
    value: (r) => r.model_call?.model ?? r.measured_by_nexus?.skill?.name ?? null,
    text: (r) => r.model_call?.model ?? UNKNOWN,
  },
  { id: "outcome", label: "Outcome", value: outcomeOf, text: outcomeOf },
  { id: "duration", label: "Duration", numeric: true, value: (r) => r.measured_by_nexus?.seconds ?? null, text: (r) => duration(r.measured_by_nexus?.seconds) },
  { id: "first", label: "First answer text", numeric: true, minor: 3, value: (r) => r.first_answer_text_seconds ?? null, text: (r) => duration(r.first_answer_text_seconds) },
  { id: "input", label: "Tokens in", numeric: true, minor: 4, value: (r) => sumTokens(answerCalls(r), "input_tokens").tokens, text: (r) => tokenSum(sumTokens(answerCalls(r), "input_tokens")) },
  { id: "output", label: "Tokens out", numeric: true, minor: 4, value: (r) => sumTokens(answerCalls(r), "output_tokens").tokens, text: (r) => tokenSum(sumTokens(answerCalls(r), "output_tokens")) },
];

function markCell(cell, column) {
  cell.classList.toggle("numeric", Boolean(column.numeric));
  if (column.minor) cell.dataset.minor = column.minor;
}

function createHeaders() {
  for (const column of COLUMNS) {
    const header = document.createElement("th");
    const button = document.createElement("button");
    header.scope = "col";
    header.dataset.column = column.id;
    markCell(header, column);
    button.type = "button";
    button.textContent = column.label;
    button.addEventListener("click", () => {
      const again = sorting.column === column.id;
      // The largest values are of interest first, but names from A to Z.
      const first = Boolean(column.numeric) || column.id === "time";
      sorting = { column: column.id, descending: again ? !sorting.descending : first };
      renderTable();
    });
    header.append(button);
    element("activity-columns").append(header);
  }
}

function sorted(records) {
  const { value } = COLUMNS.find(({ id }) => id === sorting.column);
  const direction = sorting.descending ? -1 : 1;
  return records
    .map((record) => [value(record), record])
    .sort(([a], [b]) => {
      if (a === null || b === null) return (a === null) - (b === null);
      return direction * (typeof a === "string" ? a.localeCompare(b) : a - b);
    })
    .map(([, record]) => record);
}

function modelCell(cell, record) {
  const call = record.model_call;
  const skill = record.measured_by_nexus?.skill?.name;
  const secondary = document.createElement("small");
  if (call?.model) {
    cell.textContent = call.model;
    secondary.textContent = call.provider ?? "";
  } else if (skill) {
    cell.textContent = UNKNOWN;
    secondary.textContent = `skill ${skill}`;
  } else {
    cell.textContent = UNKNOWN;
  }
  if (secondary.textContent) cell.append(" ", secondary);
}

function createSmall(text) {
  const small = document.createElement("small");
  small.textContent = text;
  return small;
}

function createRow(record) {
  const row = document.createElement("tr");
  row.dataset.key = keyOf(record);
  for (const column of COLUMNS) {
    const cell = document.createElement("td");
    markCell(cell, column);
    if (column.id === "time") {
      // Makes the row available to the keyboard and to screen readers.
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = column.text(record);
      button.title = dateTime(record.started_at);
      cell.append(button);
    } else if (column.id === "outcome") {
      const label = document.createElement("span");
      label.className = "outcome";
      label.dataset.outcome = outcomeOf(record);
      label.textContent = outcomeOf(record);
      cell.append(label);
      if (record.response === "unsupported") cell.append(" ", createSmall("not answered"));
    } else if (column.id === "model") {
      modelCell(cell, record);
    } else {
      cell.textContent = column.text(record);
    }
    row.append(cell);
  }
  return row;
}

function renderTable() {
  for (const header of element("activity-columns").children) {
    if (header.dataset.column !== sorting.column) header.removeAttribute("aria-sort");
    else header.setAttribute("aria-sort", sorting.descending ? "descending" : "ascending");
  }
  const focused = rows.contains(document.activeElement)
    ? document.activeElement.closest("tr").dataset.key
    : null;
  rows.replaceChildren(...sorted(activity.requests.map(({ record }) => record)).map(createRow));
  markSelection();
  if (focused) rowOf(focused)?.querySelector("button").focus({ preventScroll: true });
}

const rowOf = (key) => [...rows.children].find((row) => row.dataset.key === key);

function markSelection() {
  const key = selected && keyOf(selected);
  for (const row of rows.children) {
    row.toggleAttribute("data-selected", row.dataset.key === key);
    const button = row.querySelector("button");
    if (row.dataset.key === key) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  }
  timeline.mark(key);
}

rows.addEventListener("click", ({ target }) => {
  const row = target.closest("tr");
  // Not after marking text, such as an identifier.
  if (row && getSelection().isCollapsed) select(row.dataset.key);
});

// Selection and details

function select(key) {
  const record = activity.requests.map((request) => request.record).find((r) => keyOf(r) === key);
  if (!record) return;
  selected = record;
  timeline.show(key);
  markSelection();
  rowOf(key)?.scrollIntoView({ block: "nearest" });
  renderDetail(element("detail-body"), selected);
  element("detail-body").scrollTop = 0;
  openDetail();
}

const findRun = (id) => activity?.requests.map(({ record }) => record).find((r) => r.run_id === id);

/** From a voice turn. A filter may hide the request, so without it, all are listed. */
async function showRun({ id, onMissing }) {
  if (!findRun(id)) {
    const before = [period.querySelector(":checked"), model.value, client.value, origin.value, outcome.value, wantedRun()];
    clearFilters();
    await refresh();
    if (!findRun(id)) {
      before[0].checked = true;
      [, model.value, client.value, origin.value, outcome.value] = before;
      setRun(before[4]);
      onMissing();
      refresh();
      return;
    }
  }
  select(keyOf(findRun(id)));
}

view.addEventListener("show-run", ({ detail: wanted }) => showRun(wanted));

function openDetail() {
  if (detail.open) return;
  if (besideTable.matches) {
    // Opening a dialog moves the focus into it, but here the list stays in use.
    const focused = document.activeElement;
    detail.show();
    focused?.focus({ preventScroll: true });
  } else {
    detail.showModal();
  }
}

function deselect() {
  if (!selected) return;
  const key = keyOf(selected);
  selected = null;
  markSelection();
  rowOf(key)?.querySelector("button").focus({ preventScroll: true });
}

function closeDetail() {
  forgetInspections();
  detail.close();
  deselect();
}

element("detail-close").addEventListener("click", closeDetail);
detail.addEventListener("cancel", (event) => {
  event.preventDefault();
  closeDetail();
});
// Not only inside the view: a filter can remove the focused row, and its focus with it.
addEventListener("keydown", ({ key }) => {
  if (key === "Escape" && !view.hidden && detail.open && besideTable.matches) closeDetail();
});
besideTable.addEventListener("change", () => {
  if (!detail.open) return;
  detail.close();
  openDetail();
});

// Summary

function metric(label, value, notes) {
  return { label, value, notes: notes.filter(Boolean) };
}

function withUnit([text, unit]) {
  const part = document.createElement("span");
  const small = document.createElement("small");
  small.textContent = unit;
  part.append(`${text} `, small);
  return part;
}

function outcomeCounts(summary) {
  return ["completed", "failed", "cancelled", "refused", "unrecognized"]
    .filter((name) => summary[name])
    .map((name) => ({ outcome: name, text: `${integer(summary[name])} ${name}` }));
}

/** Says if others than usual requests are in all of these numbers. */
function describeMixture({ total, by_origin: { experiment = 0, evaluation = 0 } }) {
  const parts = [
    experiment ? plural(experiment, "experiment") : "",
    evaluation ? plural(evaluation, "evaluation request") : "",
  ].filter(Boolean);
  if (!parts.length) return "";
  return `${experiment + evaluation === total ? "Only" : "With"} ${parts.join(" and ")}`;
}

/** Each count has its own coverage: equal numbers need not mean the same calls. */
function tokenCoverage({ input, output, model_calls: calls, model_calls_never_sent: unsent }) {
  if (!calls) return "No model calls";
  const all = `of ${plural(calls, "model call")}${unsent ? `, ${integer(unsent)} never sent` : ""}`;
  return input.calls === output.calls
    ? `Each from ${integer(input.calls)} ${all}`
    : `Input from ${integer(input.calls)}, output from ${integer(output.calls)} ${all}`;
}

function renderSummary({ summary }) {
  const { input, output, cached_input: cached } = summary;
  const metrics = [
    metric("Requests", integer(summary.total), [...outcomeCounts(summary), { text: describeMixture(summary) }]),
    metric("Completion rate", percent(summary.completion_rate), [
      { text: summary.total ? `${integer(summary.completed)} of ${plural(summary.total, "request")}` : "" },
    ]),
    metric("Average duration", duration(summary.duration.seconds), [
      { text: `First answer text after ${duration(summary.first_answer_text.seconds)}` },
    ]),
    metric("Verified tokens", [[integer(input.tokens), "in"], [integer(output.tokens), "out"]], [
      { text: tokenCoverage(summary) },
      { text: "Without routing" },
    ]),
    metric("Cache hit rate", percent(summary.cache_hit_rate), [
      { text: `${integer(cached.tokens)} tokens cached` },
    ]),
  ];
  const list = element("activity-summary");
  list.replaceChildren();
  describe(list, metrics.map(({ label, value }) => [label, Array.isArray(value) ? "" : value]));
  metrics.forEach(({ value, notes }, index) => {
    if (Array.isArray(value)) list.children[index].lastChild.append(...value.map(withUnit));
    const line = document.createElement("dd");
    line.className = "note";
    for (const { text, outcome: name } of notes) {
      const part = document.createElement("span");
      part.textContent = text;
      if (name) {
        part.className = "outcome";
        part.dataset.outcome = name;
      }
      line.append(part);
    }
    list.children[index].append(line);
  });
}

const chosenPeriod = () => period.querySelector(":checked").value;

function describePeriod() {
  if (wantedRun()) return PERIODS.all;
  if (chosenPeriod() !== "custom") return PERIODS[chosenPeriod()];
  const parts = [["from", from.value], ["to", to.value]];
  return parts.map(([name, value]) => (value ? `${name} ${shortDateTime(value)}` : "")).filter(Boolean).join(" ") || PERIODS.all;
}

/** Keep what was asked for apart from what the numbers are based on. */
function renderCoverage({ coverage }) {
  const parts = [`Selected: ${describePeriod()}.`];
  if (coverage.oldest) {
    parts.push(
      `Read: ${plural(coverage.records_read, "record")}, ` +
        `${shortDateTime(coverage.oldest)} – ${shortDateTime(coverage.newest)}.`,
    );
  }
  const warnings = [];
  if (!coverage.covers_period && coverage.limited) {
    warnings.push(
      `Incomplete: a read limit was reached, so requests before ${shortDateTime(coverage.complete_from)} are missing.`,
    );
  }
  if (coverage.unreadable_files) {
    warnings.push(`Incomplete: ${plural(coverage.unreadable_files, "file")} could not be read.`);
  }
  if (coverage.skipped_lines) {
    warnings.push(`${plural(coverage.skipped_lines, "damaged line")} skipped.`);
  }
  const line = element("activity-coverage");
  const warning = document.createElement("strong");
  warning.textContent = warnings.join(" ");
  line.replaceChildren(parts.join(" "), ...(warnings.length ? [" ", warning] : []));
}

function renderModels({ models }) {
  const chosen = model.value || ALL_MODELS;
  // A chosen model stays available, even if its records have been replaced.
  const names = new Set(models);
  if (chosen !== ALL_MODELS && chosen !== "none") names.add(chosen.slice(1));
  const options = [
    [ALL_MODELS, "All"],
    // Marked, so that no name can be mistaken for the other choices.
    ...[...names].map((name) => [`=${name}`, name]),
    ["none", "Without a model"],
  ];
  const serialized = JSON.stringify(options);
  if (model.dataset.options === serialized) return;
  model.dataset.options = serialized;
  model.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
  model.value = chosen;
}

function renderClients({ clients = [] }) {
  const chosen = client.value;
  // A chosen client stays available, even if its records have been replaced.
  const names = new Set(chosen ? [...clients, chosen] : clients);
  const serialized = JSON.stringify([...names]);
  if (client.dataset.options === serialized) return;
  client.dataset.options = serialized;
  const options = [...names].map((name) => new Option(name === "http" ? "Browser (http)" : name, name));
  client.replaceChildren(new Option("All", ""), ...options);
  client.value = chosen;
}

// States without data

const STATES = {
  disabled: {
    title: "Request records are not stored",
    text: "Activity is read from a local file, which is off by default. To store times, outcomes and token counts, but never what was said, add this to config/nexus.toml and restart Nexus:",
    example: "[observability.jsonl]\nenabled = true",
  },
  empty: {
    title: "No requests recorded yet",
    text: "Requests appear here after they have ended. Ask something in the chat to see the first one.",
  },
  damaged: {
    title: "Only damaged records were found",
    text: "The files hold lines, but none of them is a readable record. New requests appear here as usual.",
  },
  unavailable: {
    title: "Activity cannot be read",
    text: "The stored records did not answer in time or cannot be opened. Nexus itself keeps working. Trying again every few seconds.",
  },
  unreachable: {
    title: "Activity is unavailable",
    text: "The Nexus backend did not answer. Trying again every few seconds.",
  },
  refused: {
    title: "Only available on the Nexus computer",
    text: "Activity shows when and how Nexus is used, and there is no sign-in yet. Open this page on the computer that runs Nexus, at localhost or 127.0.0.1.",
  },
};

function showState(name) {
  const { title, text, example } = STATES[name];
  const field = (key) => state.querySelector(`[data-field="${key}"]`);
  setText(field("title"), title);
  setText(field("text"), text);
  setText(field("example"), example ?? "");
  field("example").hidden = !example;
  state.hidden = false;
  content.hidden = true;
  problem.hidden = true;
  setText(updated, "");
  activity = null;
  rendered = "";
  forgetInspections();
  if (detail.open) detail.close();
  selected = null;
}

/** Keep the last data after a failed refresh, but do not present it as current. */
function showFailure(name) {
  if (!activity || name === "refused") {
    showState(name);
    return;
  }
  setText(problem, `${STATES[name].title}. Showing the data of ${clockTime(updatedAt)}.`);
  problem.hidden = false;
  content.dataset.stale = "";
}

// Refresh

let rendered = "";

function render(answer) {
  activity = answer;
  updatedAt = new Date();
  setText(updated, `Updated ${clockTime(updatedAt)}`);
  problem.hidden = true;
  state.hidden = true;
  content.hidden = false;
  delete content.dataset.stale;
  renderCoverage(answer);
  // The start of the period moves with every answer.
  const serialized = JSON.stringify([answer.summary, answer.models, answer.clients, answer.matching, answer.requests]);
  if (serialized === rendered) return;
  rendered = serialized;

  renderSummary(answer);
  renderUsageTotals(answer.summary);
  renderModels(answer);
  renderClients(answer);
  const none = answer.requests.length === 0;
  element("activity-none").hidden = !none;
  element("activity-timeline").hidden = none;
  element("activity-requests").hidden = none;
  const shown = answer.requests.length;
  setText(
    element("activity-count"),
    shown < answer.matching
      ? `Newest ${integer(shown)} of ${integer(answer.matching)} matching`
      : `${integer(shown)} matching`,
  );
  timeline.render(answer.requests);
  renderTable();
}

function filters() {
  if (wantedRun()) return { period: "all", run: wantedRun() };
  const parameters = { period: chosenPeriod() };
  if (parameters.period === "custom") {
    parameters.period = "all";
    if (from.value) parameters.from = new Date(from.value).toISOString();
    if (to.value) parameters.to = new Date(to.value).toISOString();
  }
  if (outcome.value) parameters.outcome = outcome.value;
  if (client.value) parameters.client = client.value;
  if (origin.value) parameters.origin = origin.value;
  if (model.value === "none") parameters.model = "";
  else if (model.value.startsWith("=")) parameters.model = model.value.slice(1);
  return parameters;
}

const isShown = () => !view.hidden && !document.hidden;
let timer;
let request = new AbortController();

async function refresh() {
  custom.hidden = chosenPeriod() !== "custom";
  clearTimeout(timer);
  request.abort();
  const { signal } = (request = new AbortController());
  if (!isShown()) return;
  view.setAttribute("aria-busy", "true");
  try {
    const answer = await getActivity(filters(), signal);
    if (signal.aborted) return;
    if (answer.storage === "ok") render(answer);
    else if (answer.storage === "unavailable") showFailure("unavailable");
    else showState(answer.storage);
  } catch (error) {
    // Replaced by a later one.
    if (signal.aborted) return;
    console.warn("Activity is unavailable:", error);
    showFailure(error.status === 403 ? "refused" : "unreachable");
  }
  view.removeAttribute("aria-busy");
  timer = setTimeout(refresh, POLL_INTERVAL_MS);
}

for (const control of [period, from, to, model, client, origin, outcome]) control.addEventListener("change", refresh);
element("activity-refresh").addEventListener("click", refresh);
function clearFilters() {
  period.querySelector('[value="all"]').checked = true;
  model.value = ALL_MODELS;
  client.value = "";
  origin.value = "";
  outcome.value = "";
  setRun("");
}

onRunChange(() => {
  // They do not apply meanwhile, but are kept.
  for (const control of [period, from, to, model, client, origin, outcome]) control.disabled = Boolean(wantedRun());
  refresh();
});

element("activity-reset").addEventListener("click", () => {
  clearFilters();
  refresh();
});
addEventListener("hashchange", () => {
  if (view.hidden) forgetInspections();
  // It would cover the other pages.
  if (view.hidden && detail.open && !besideTable.matches) closeDetail();
  refresh();
});
document.addEventListener("visibilitychange", refresh);
createHeaders();
element("activity-requests")
  .querySelector(".table-scroll")
  .before(createRequestsExport(() => ({ records: activity.requests.map(({ record }) => record), matching: activity.matching })));
refresh();
