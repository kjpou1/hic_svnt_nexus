// The tokens of one request, and which model calls used them. See usage.js for how they are added
// up. Nothing here was said by anybody, and nothing is estimated.

import { describe } from "../shared/dom.js";
import { TOOL_OUTCOMES } from "./calls.js";
import { describeCallCost, describeCost, explainCost } from "./costs.js";
import { describeCallCredits, describeServers, explainCredits } from "./credits.js";
import { duration, integer, tokenSum } from "./format.js";
import { createJoinedView } from "./joined.js";
import { words } from "./routes.js";
import {
  COUNTS,
  STATES,
  compareServices,
  describeCoverage,
  describeNoCost,
  describeTool,
  describeTools,
  explainCounts,
  explainNoUsage,
  measureUsage,
} from "./usage.js";

const TITLES = { input_tokens: "Input tokens", cached_input_tokens: "Of these, cached", output_tokens: "Output tokens" };
const COLUMNS = { input_tokens: "Input", cached_input_tokens: "Cached", output_tokens: "Output" };

function create(tag, className, ...content) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...content);
  return element;
}

const note = (text) => create("p", "note", text);

function section(title, ...content) {
  return create("section", "", create("h3", "", title), ...content);
}

function createFacts(entries) {
  const list = create("dl", "facts");
  describe(list, entries);
  return list;
}

function createTotal({ total }) {
  const list = create("dl", "timing-summary");
  for (const name of COUNTS) {
    const count = total.counts[name];
    list.append(create("div", "", create("dt", "", TITLES[name]), create("dd", "", tokenSum(count)), create("dd", "note", describeCoverage(total, count))));
  }
  return list;
}

export function createHead(scope, label, ...notes) {
  const head = create("th", "", create("span", "", label), ...notes.filter(Boolean).map((text) => create("span", "note", text)));
  head.scope = scope;
  return head;
}

const createCounts = (write) => COUNTS.map((name) => create("td", "", write(name)));

function createCallRow({ label, call, state, counts, unverified }) {
  const { provider, model, outcome } = call;
  const service = [provider, model].filter(Boolean).join(" · ");
  const notes = [
    service,
    // How it ended explains why something is not known.
    [state === "reported" ? "" : STATES[state], outcome === "completed" ? "" : words({}, outcome)].filter(Boolean).join(" · "),
    unverified ? COUNTS.map((name) => `${COLUMNS[name].toLowerCase()} ${integer(unverified[name])}`).join(", ") : "",
    describeCallCost(call),
  ];
  const row = create("tr", "", createHead("row", label, ...notes), ...createCounts((name) => integer(state === "not_sent" ? 0 : counts[name])));
  row.dataset.state = state;
  return row;
}

function createToolRow(tool) {
  const head = createHead("row", tool.label, `${words(TOOL_OUTCOMES, tool.call.outcome)} · ${describeCallCredits(tool.call)}`, `${describeTool(tool)}.`);
  head.colSpan = 1 + COUNTS.length;
  const row = create("tr", "", head);
  row.dataset.state = "tool";
  return row;
}

export function createTable(label, ...bodies) {
  const columns = Object.values(COLUMNS).map((name) => createHead("col", name));
  const table = create("table", "usage-table", create("thead", "", create("tr", "", createHead("col", label), ...columns)), ...bodies);
  table.setAttribute("aria-label", label);
  return table;
}

function createGroup({ label, rows, missing, total }) {
  const head = create("tr", "usage-sum", createHead("rowgroup", label, ...missing), ...createCounts((name) => tokenSum(total.counts[name])));
  return create("tbody", "", head, ...rows.map(({ entry, tool }) => (entry ? createCallRow(entry) : createToolRow(tool))));
}

function createServices(usage) {
  const compared = compareServices(usage);
  if (!compared.length) return [];
  const rows = compared.map(({ provider, model, total }) =>
    create("tr", "", createHead("row", model ?? "Model not known", provider ?? "Provider not known"), ...createCounts((name) => tokenSum(total.counts[name]))),
  );
  return [section("By provider and model", createTable("Model", create("tbody", "", ...rows)))];
}

function draw(shown) {
  const why = explainNoUsage(shown);
  if (why) return [note(why), createFacts([["Cost", describeNoCost(shown)]])];
  const usage = measureUsage(shown.request);
  return [
    createTotal(usage),
    createFacts([
      ["Cost", describeCost(usage.cost)],
      ["Duration of the request", duration(usage.seconds)],
      ["Tool calls", describeTools(usage.tools)],
      ...(usage.credits.length ? [["Credits by MCP server", describeServers(usage.credits)]] : []),
    ]),
    usage.groups.length ? section("By purpose", createTable("Model call", ...usage.groups.map(createGroup))) : note("No model was called."),
    ...createServices(usage),
    ...[...explainCounts(usage, shown.turn), ...explainCost(usage.cost), ...explainCredits(usage.credits)].map(note),
  ];
}

const createView = (known) => createJoinedView("usage", known, draw);

/** Of a request. If it did not come over HTTP, its voice turn is looked for. */
export const createUsage = (record) => createView({ request: record });

/** The same from the side of the voice turn, whose request is looked for. */
export const createTurnUsage = (turn) => createView({ turn });
