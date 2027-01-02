// What calls cost, in words. The backend stores it with each model call, and nothing is estimated
// here. Nothing here touches the page.

import { isNeverSent } from "./calls.js";
import { plural } from "./format.js";

/** Small amounts keep three digits that count, and larger ones two decimals. */
const money = ({ amount, currency }) => {
  const digits = amount >= 1 ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : { maximumSignificantDigits: 3 };
  return `${amount.toLocaleString(undefined, digits)} ${currency}`;
};

/** In the form of `CostTotal` of the API. `isLacking`: there may have been more calls. */
export function sumCosts(calls, tools, isLacking) {
  const sent = calls.filter((call) => !isNeverSent(call)).map(({ cost }) => cost ?? null);
  const count = (basis) => sent.filter((cost) => cost?.basis === basis).length;
  const totals = new Map();
  for (const cost of sent) {
    if (cost?.basis !== "estimated") continue;
    const total = totals.get(cost.currency) ?? { currency: cost.currency, amount: 0, model_calls: 0 };
    totals.set(cost.currency, { ...total, amount: total.amount + cost.amount, model_calls: total.model_calls + 1 });
  }
  const zero = count("zero_metered");
  const missing = sent.filter((cost) => !cost).length;
  const known = zero + count("estimated");
  const unknownTools = tools.filter(({ outcome }) => outcome !== "not_executed").length;
  return {
    estimated: [...totals.values()].sort((a, b) => a.currency.localeCompare(b.currency)),
    zero_metered_model_calls: zero,
    unknown_model_calls: sent.length - known - missing,
    not_recorded_model_calls: missing,
    unknown_tool_calls: unknownTools,
    complete: known === sent.length && !unknownTools && !isLacking,
  };
}

/** Each basis for itself, so that no part looks like the whole. */
export function describeCost(cost) {
  const parts = [
    ...cost.estimated.map((each) => `${cost.complete ? "" : "≥ "}${money(each)} estimated, from ${plural(each.model_calls, "model call")}`),
    cost.zero_metered_model_calls ? `${plural(cost.zero_metered_model_calls, "model call")} zero metered` : "",
    cost.unknown_model_calls ? `${plural(cost.unknown_model_calls, "model call")} not known` : "",
    cost.not_recorded_model_calls ? `${plural(cost.not_recorded_model_calls, "model call")} not recorded then` : "",
    cost.unknown_tool_calls ? `${plural(cost.unknown_tool_calls, "tool call")} not known` : "",
  ].filter(Boolean);
  if (parts.length) return parts.join(" · ");
  return cost.complete ? "None: no model and no tool was asked" : "Not known";
}

/** Of one model call. Nothing if it was never sent. */
export function describeCallCost(call) {
  if (isNeverSent(call)) return "";
  const { cost } = call;
  if (!cost) return "cost not recorded then";
  if (cost.basis === "estimated") return `${money(cost)} estimated, with prices of ${cost.prices_of}`;
  return cost.basis === "zero_metered" ? "zero metered" : "cost not known";
}

/** What has to be known to read the costs. */
export const explainCost = (cost) => [
  ...(cost.estimated.length ? ["An estimated cost is the reported tokens times the prices in the configuration, and no bill."] : []),
  ...(cost.zero_metered_model_calls ? ["Zero metered means that nobody counts it. Electricity and hardware are not included."] : []),
  ...(cost.unknown_model_calls ? ["A cost is not known without prices for the model in the configuration, or without reported tokens."] : []),
];
