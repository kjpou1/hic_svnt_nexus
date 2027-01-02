// Stored voice turns. The list has nothing that was said. That is loaded only for a turn
// that somebody opens, and forgotten when it is closed or the page is left or hidden.

import { ApiError, getDiagnostics, getStoredTurn, getStoredTurns } from "../shared/api.js";
import { describe, setText } from "../shared/dom.js";
import { clockTime, duration, plural, shortDateTime, shortId } from "./format.js";
import { createTurnExecution } from "./execution.js";
import { createListExport, createTurnExport, describeRemoved } from "./export.js";
import { createTurnPerformance } from "./performance.js";
import { onRunChange, wantedRun } from "./run-search.js";
import {
  OUTCOMES,
  createStages,
  createTurn,
  describeEvent,
  describeReason,
  settingName,
  settingValue,
} from "./turn.js";
import { createTurnUsage } from "./usage-view.js";
import { createViews } from "./views.js";

const INTERVAL_MS = 5000;

const element = (id) => document.getElementById(id);
const view = element("view-activity");
const notice = element("voice-stored");
const problem = element("history-problem");
const list = element("history-turns");
const compare = element("history-compare");
const period = element("history-period");
const from = element("history-from");
const to = element("history-to");
const order = element("history-order");
const choices = Object.fromEntries(
  ["device", "outcome", "reason", "configuration"].map((name) => [name, element(`history-${name}`)]),
);

/** The reason alone, without the values of one turn. */
const reasonOf = (reason) =>
  reason === "language_uncertain"
    ? "unsure of the language"
    : reason in OUTCOMES
      ? OUTCOMES[reason][0].toLowerCase()
      : describeReason({ failure: reason });
/** Revisions begin again with each start of Nexus, so the time is needed too. */
const configurationName = ({ revisions, first }) =>
  `Revision ${revisions.join(", ")}, first used ${shortDateTime(first)}`;

// Filters

function setChoices(select, options) {
  const chosen = select.value;
  // What was chosen stays, even if nothing has it any more. Otherwise the list would change
  // its meaning by itself.
  if (chosen && !options.some(([value]) => value === chosen)) {
    options.push([chosen, select.selectedOptions[0].textContent]);
  }
  const wanted = JSON.stringify(options);
  if (select.dataset.options === wanted) return;
  select.dataset.options = wanted;
  select.replaceChildren(new Option("All", ""), ...options.map(([value, text]) => new Option(text, value)));
  select.value = chosen;
}

setChoices(choices.outcome, [
  ["played", "Answered, playback confirmed"],
  ["cut", "Answered, but interrupted"],
  ["unconfirmed", "Answered, playback not confirmed"],
  ["unanswered", "Not answered"],
  ...Object.entries(OUTCOMES)
    .filter(([outcome]) => outcome !== "answered")
    .map(([outcome, [label]]) => [outcome, `– ${label}`]),
]);

function filters() {
  if (wantedRun()) return { run_prefix: wantedRun() };
  const wanted = {};
  for (const [name, select] of Object.entries(choices)) if (select.value) wanted[name] = select.value;
  if (period.value === "custom") {
    if (from.value) wanted.from = new Date(from.value).toISOString();
    if (to.value) wanted.to = new Date(to.value).toISOString();
  } else if (period.value) {
    wanted.from = new Date(Date.now() - Number(period.value) * 3600_000).toISOString();
  }
  return wanted;
}

const isFiltered = () => Boolean(wantedRun() || period.value || Object.values(choices).some(({ value }) => value));

// Configurations

function renderConfigurations(configurations) {
  setChoices(
    choices.configuration,
    configurations.map((summary) => [summary.configuration, configurationName(summary)]),
  );
  compare.hidden = configurations.length < 2;
  const settings = [...new Set(configurations.flatMap(({ values }) => Object.keys(values)))];
  const differing = settings.filter(
    (name) => new Set(configurations.map(({ values }) => JSON.stringify(values[name]))).size > 1,
  );
  element("history-configurations").replaceChildren(
    ...configurations.map((summary) => {
      const row = document.createElement("tr");
      const cells = [
        configurationName(summary),
        differing.map((name) => `${settingName(name)}: ${settingValue(summary.values[name])}`).join("; "),
        summary.turns,
        summary.generated,
        summary.synthesized,
        `${summary.playback_confirmed} of ${summary.turns}`,
        summary.playback_cut,
        summary.playback_unconfirmed,
        Object.entries(summary.reasons)
          .map(([reason, count]) => `${count} × ${reasonOf(reason)}`)
          .join("; ") || "—",
        duration(summary.median_response_seconds),
      ];
      for (const text of cells) row.insertCell().textContent = text;
      return row;
    }),
  );
}

// Turns. A stored one never changes, so its element can stay.

const shown = new Map();
/** Identifiers only, so that the same turns are open when somebody comes back. */
const opened = new Set();

function createDetail(detail) {
  const { turn, events } = detail;
  const [stages, facts] = createStages({ ...turn, running: false, stage: null });
  const values = document.createElement("dl");
  values.className = "voice-facts";
  describe(values, [
    ...Object.entries(turn.values).map(([name, value]) => [settingName(name), settingValue(value)]),
    ["Start of Nexus", shortId(turn.start_id)],
  ]);
  const moments = document.createElement("ul");
  moments.className = "voice-moments";
  moments.setAttribute("aria-label", "What the device did");
  moments.append(
    ...events.map((event) => {
      const item = document.createElement("li");
      item.textContent = `${clockTime(event.at)} · ${describeEvent(event)}`;
      return item;
    }),
  );
  const diagnostics = [stages, facts, values, moments];
  if (turn.shortened.length) {
    const cut = document.createElement("p");
    cut.textContent = `Cut because of its length: ${turn.shortened.join(", ")}`;
    diagnostics.unshift(cut);
  }
  const views = createViews(`turn-${turn.record.turn_id}`, "Views of the voice turn", {
    diagnostics: () => diagnostics,
    execution: () => [createTurnExecution(turn.record)],
    performance: () => [createTurnPerformance(turn.record)],
    usage: () => [createTurnUsage(turn.record)],
  });
  // The copies are above the views, and so is what has to be known about them.
  const parts = [createTurnExport(detail), ...views.elements];
  if (turn.secrets_removed) {
    const removed = document.createElement("p");
    removed.className = "error";
    removed.textContent = `${describeRemoved(turn)}.`;
    parts.splice(1, 0, removed);
  }
  return parts;
}

function forgetDetail(root) {
  root.replaceChildren(root.firstChild);
}

async function loadDetail(root) {
  const id = root.dataset.turn;
  forgetDetail(root);
  const waiting = document.createElement("p");
  waiting.textContent = "Loading…";
  root.append(waiting);
  let parts;
  try {
    parts = createDetail(await getStoredTurn(id));
  } catch (error) {
    waiting.className = "error";
    waiting.textContent = error instanceof ApiError ? error.message : "Nexus does not answer.";
    parts = [waiting];
  }
  // Unless it was closed, loaded again or forgotten meanwhile.
  if (root.open && waiting.isConnected && isShown()) root.replaceChildren(root.firstChild, ...parts);
}

function createItem({ record }) {
  const root = createTurn({ record, stage: null, decided: true }, false);
  root.addEventListener("toggle", () => {
    if (root.open) {
      opened.add(record.turn_id);
      loadDetail(root);
    } else {
      // Not if it was only removed from the page.
      if (root.isConnected) opened.delete(record.turn_id);
      forgetDetail(root);
    }
  });
  return root;
}

function renderTurns(turns) {
  const ids = new Set(turns.map(({ record }) => record.turn_id));
  for (const [id, root] of shown) {
    if (ids.has(id)) continue;
    forgetDetail(root);
    shown.delete(id);
  }
  const roots = turns.map((turn) => {
    const id = turn.record.turn_id;
    if (!shown.has(id)) {
      const root = createItem(turn);
      shown.set(id, root);
      root.open = opened.has(id);
    }
    return shown.get(id);
  });
  if (roots.length === list.children.length && roots.every((root, i) => root === list.children[i])) return;
  const focused = document.activeElement?.closest?.("#history-turns [data-turn]")?.dataset.turn;
  list.replaceChildren(...roots);
  if (focused) shown.get(focused)?.firstChild.focus({ preventScroll: true });
}

/** The turns on the page, as they can be copied, and how many match. */
let listed = { turns: [], matching: 0 };
const listExport = createListExport(() => listed);
listExport.hidden = true;
element("history-hint").before(listExport);

function setListed(turns, matching, configurations) {
  const values = new Map(configurations.map((summary) => [summary.configuration, summary.values]));
  listed = {
    turns: turns.map((turn) => ({ ...turn, values: values.get(turn.configuration) ?? null })),
    matching,
  };
  listExport.hidden = !turns.length;
}

/** Forget everything that was said, and the list. */
function clear() {
  setListed([], 0, []);
  for (const root of shown.values()) forgetDetail(root);
  shown.clear();
  list.replaceChildren();
}

function render({ turns, matching, devices, reasons, configurations, skipped_lines: skipped }, status) {
  setChoices(choices.device, devices.map((name) => [name, name]));
  setChoices(choices.reason, reasons.map((reason) => [reason, reasonOf(reason)]));
  renderConfigurations(configurations);
  // Nexus sends the latest first. If there are too many, these stay the latest ones.
  const ordered = order.value === "oldest" ? [...turns].reverse() : turns;
  renderTurns(ordered);
  setListed(ordered, matching, configurations);
  element("history-filters").hidden = !devices.length && !isFiltered();
  const parts = [plural(matching, "turn")];
  if (matching > turns.length) parts.push(`the latest ${turns.length} are shown`);
  if (skipped) parts.push(`${plural(skipped, "unreadable line")} skipped`);
  setText(element("history-count"), devices.length || skipped ? parts.join(" · ") : "");
  setText(
    element("history-hint"),
    matching
      ? ""
      : devices.length || isFiltered()
        ? wantedRun()
          ? "No stored voice turn belongs to this run."
          : "No stored turn matches these filters."
        : status.enabled
          ? "Nothing is stored yet. Each voice turn appears here when it has ended."
          : "Nothing is stored. To find out later why a request got no answer, turn on “Store voice turns” in Settings.",
  );
}

/** Always visible while something is stored, and if something could not be deleted. */
function renderNotice({ enabled, inference_enabled: inference, retention_hours: hours, problem: reason, deletion_problem: undeleted }) {
  const parts = [];
  if (enabled && reason) parts.push(`Voice diagnostics are on, but nothing is stored: ${reason}.`);
  else if (enabled) {
    parts.push(
      `Voice diagnostics are on: what is said and answered is stored on this computer for ${hours} hours.`,
    );
  }
  if (inference && reason) parts.push(`Inference diagnostics are on, but nothing is stored: ${reason}.`);
  else if (inference) {
    parts.push(
      `Inference diagnostics are on: what models are sent and answer, for chats and for voice, is stored on this computer for ${hours} hours.`,
    );
  }
  if (undeleted) parts.push(`Stored records that should be gone could not be deleted: ${undeleted}.`);
  setText(notice.querySelector("span"), parts.join(" "));
  notice.classList.toggle("waiting", !reason && !undeleted);
  notice.hidden = !parts.length;
}

function showProblem(text) {
  setText(problem, text);
  problem.hidden = !text;
}

// Asking the backend. The state is cheap; the list is read only if it may have changed.

const isShown = () => !view.hidden && !document.hidden;
/** Counts questions, so that an older answer cannot replace a newer one. */
let questions = 0;
let timer;
/** What the list was made of. */
let known = null;
/** When the first turn in it expires. Nothing else changes then, because files are deleted
 * by the hour. The clock is the one of Nexus: this page works only on the same computer. */
let expiresAt = Infinity;

async function refresh() {
  clearTimeout(timer);
  const current = (questions += 1);
  if (!isShown()) {
    known = null;
    clear();
    return;
  }
  try {
    const status = await getDiagnostics();
    if (current !== questions) return;
    renderNotice(status);
    const wanted = JSON.stringify([
      status.changes,
      status.enabled,
      status.oldest,
      status.retention_hours,
      // Turns leave a period that ends now. To the minute is enough for that.
      Number(period.value) ? Math.floor(Date.now() / 60_000) : null,
    ]);
    if (known !== wanted || Date.now() >= expiresAt) {
      const found = await getStoredTurns(filters());
      if (current !== questions) return;
      render(found, status);
      expiresAt = found.expires_at ? Date.parse(found.expires_at) : Infinity;
      known = wanted;
    }
    showProblem("");
  } catch (error) {
    if (current !== questions) return;
    known = null;
    clear();
    notice.hidden = true;
    setText(element("history-count"), "");
    setText(element("history-hint"), "");
    showProblem(
      !(error instanceof ApiError)
        ? "Nexus does not answer. Trying again every few seconds."
        : error.status === 403
          ? "Stored turns are available only on the computer that runs Nexus."
          : error.message,
    );
  }
  timer = setTimeout(refresh, INTERVAL_MS);
}

function reload() {
  known = null;
  refresh();
}

for (const control of [period, from, to, order, ...Object.values(choices)]) {
  control.addEventListener("change", () => {
    element("history-custom").hidden = period.value !== "custom";
    reload();
  });
}
onRunChange(() => {
  // They do not apply meanwhile, but are kept.
  for (const control of [period, from, to, ...Object.values(choices)]) control.disabled = Boolean(wantedRun());
  reload();
});
element("activity-refresh").addEventListener("click", reload);
addEventListener("hashchange", refresh);
document.addEventListener("visibilitychange", refresh);
// Otherwise, the browser may keep the page as it was, to show it again.
addEventListener("pagehide", clear);
refresh();
