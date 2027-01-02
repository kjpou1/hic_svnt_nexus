// The configured credits of tool calls, in words and added up by MCP server. They are what somebody
// has written in the configuration, and never a report of the service. Nothing here touches the page.

import { plural } from "./format.js";

const isKnown = (value) => value !== null && value !== undefined;

const write = (value) => `${value.toLocaleString(undefined, { maximumFractionDigits: 6 })} credit${value === 1 ? "" : "s"}`;

/** The name of an MCP tool begins with the one of its server, which never has "__". */
const serverOf = ({ name }) => (name?.indexOf("__") > 0 ? name.slice(0, name.indexOf("__")) : null);

/** In the form of `ServerCredits` of the API. Calls that were not executed have used nothing. */
export function sumCredits(calls) {
  const servers = new Map();
  for (const call of calls) {
    if (call.outcome === "not_executed") continue;
    const server = serverOf(call);
    servers.set(server, [...(servers.get(server) ?? []), call.configured_credits]);
  }
  return [...servers]
    .map(([server, all]) => {
      const known = all.filter(isKnown);
      return {
        server,
        credits: known.length ? known.reduce((sum, value) => sum + value, 0) : null,
        credited_calls: known.length,
        tool_calls: all.length,
        complete: known.length === all.length,
      };
    })
    .sort((a, b) => (a.server ?? "").localeCompare(b.server ?? ""));
}

export const nameServer = ({ server }) => server ?? "Without a server";

/** Of one server. */
export function describeCredits({ credits, credited_calls: credited, tool_calls: calls, complete }) {
  if (credits === null) return `no credits recorded, ${plural(calls, "call")}`;
  return complete ? `${write(credits)}, from ${plural(calls, "call")}` : `≥ ${write(credits)}, from ${credited} of ${plural(calls, "call")}`;
}

/** Each server for itself, because a credit of one service is not one of another. */
export const describeServers = (servers) => servers.map((each) => `${nameServer(each)}: ${describeCredits(each)}`).join(" · ");

/** Of one call. */
export function describeCallCredits({ outcome, configured_credits: credits }) {
  if (outcome === "not_executed") return "no credits used";
  return isKnown(credits) ? `${write(credits)}, configured` : "no credits recorded";
}

/** What has to be known to read the credits. */
export const explainCredits = (servers) => [
  ...(servers.some(({ credits }) => credits !== null) ? ["Credits for each call were configured by you, and not reported by the service."] : []),
  ...(servers.some(({ complete }) => !complete) ? ["No credits recorded means that none were configured for the tool when it was called. That is not 0."] : []),
  ...(servers.some(({ complete, credits }) => !complete && credits !== null) ? ["≥ before credits means that some calls have none recorded, so there were at least these."] : []),
];
