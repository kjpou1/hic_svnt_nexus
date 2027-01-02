// The tokens of all requests that are selected, by purpose and by model. The backend adds them up,
// by the same rules as usage.js does for one request.

import { describe } from "../shared/dom.js";
import { describeCost, explainCost } from "./costs.js";
import { describeCredits, describeServers, explainCredits, nameServer } from "./credits.js";
import { integer, plural, tokenSum } from "./format.js";
import { createHead, createTable } from "./usage-view.js";
import { GROUPS } from "./usage.js";

// In the order of the columns of `createTable`.
const COUNTS = ["input", "cached_input", "output"];

const section = document.getElementById("activity-usage");
const line = section.querySelector("[data-field=line]");
const content = section.querySelector("[data-field=content]");

const write = ({ tokens, complete }) => tokenSum({ tokens, isComplete: complete });

function describeCalls({ model_calls: calls, never_sent: unsent, requests_lacking_calls: lacking }) {
  return [
    plural(calls, "model call"),
    unsent ? `${integer(unsent)} never sent` : "",
    lacking ? `${plural(lacking, "request")} may have had more` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

function createRow(label, usage, ...notes) {
  const row = document.createElement("tr");
  const cells = COUNTS.map((name) => {
    const cell = document.createElement("td");
    cell.textContent = write(usage[name]);
    return cell;
  });
  row.append(createHead("row", label, ...notes, describeCalls(usage), `Cost: ${describeCost(usage.cost)}`), ...cells);
  return row;
}

function createBody(...rows) {
  const body = document.createElement("tbody");
  body.append(...rows);
  return body;
}

function createNote(text) {
  const note = document.createElement("p");
  note.className = "note";
  note.textContent = text;
  return note;
}

// The filters of the page have the names of the columns already.
function createNamedTable(name, label, ...rows) {
  const table = createTable(label, createBody(...rows));
  table.setAttribute("aria-label", name);
  return table;
}

/** They are no tokens, so they get no row among them. */
function createCredits(servers) {
  const heading = document.createElement("h3");
  heading.textContent = "Configured credits by MCP server";
  const list = document.createElement("dl");
  list.className = "facts";
  describe(
    list,
    servers.map((each) => [nameServer(each), describeCredits(each)]),
  );
  return [heading, list];
}

export function renderUsageTotals({ usage }) {
  const servers = usage.credits_by_server;
  // A tool may have been called by hand, without any model.
  section.hidden = !usage.model_calls && !usage.requests_lacking_calls && !servers.length;
  if (section.hidden) return;
  line.textContent = `${write(usage.input)} in · ${write(usage.output)} out, with routing · Cost: ${describeCost(usage.cost)}${servers.length ? ` · ${describeServers(servers)}` : ""}`;
  const total = createRow("All", usage);
  total.className = "usage-sum";
  const purposes = usage.by_purpose.map((each) => createRow(GROUPS[each.purpose], each));
  const services = usage.by_service.map((each) =>
    each.provider || each.model
      ? createRow(each.model ?? "Model not known", each, each.provider ?? "Provider not known")
      : createRow("No model named", each),
  );
  const tables = document.createElement("div");
  tables.className = "usage-tables";
  tables.append(createNamedTable("Tokens by purpose", "Purpose", ...purposes, total));
  if (services.length) tables.append(createNamedTable("Tokens by model", "Model", ...services));
  const isComplete = COUNTS.every((name) => usage[name].complete);
  content.replaceChildren(
    tables,
    createNote(
      "All model calls of the selected requests. The model filter selects requests by the model that answered, and routing may have used another one. " +
        "Cached input is a part of the input." +
        (isComplete ? "" : " ≥ means that some tokens are not known, so there were at least these."),
    ),
    ...explainCost(usage.cost).map(createNote),
    ...(servers.length ? createCredits(servers) : []),
    ...explainCredits(servers).map(createNote),
  );
}
