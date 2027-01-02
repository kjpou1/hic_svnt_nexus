// How values of request records are written. Unknown is never shown as zero.

export const UNKNOWN = "—";

const isKnown = (value) => value !== null && value !== undefined;

export const integer = (value) => (isKnown(value) ? value.toLocaleString() : UNKNOWN);
export const plural = (count, noun) => `${integer(count)} ${noun}${count === 1 ? "" : "s"}`;

export const percent = (value) =>
  isKnown(value)
    ? value.toLocaleString(undefined, { style: "percent", maximumFractionDigits: 1 })
    : UNKNOWN;

const decimals = (value, digits) =>
  value.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const rate = (value, unit) => (isKnown(value) ? `${decimals(value, 1)} ${unit}` : UNKNOWN);

export function duration(seconds) {
  if (!isKnown(seconds)) return UNKNOWN;
  if (seconds > 0 && seconds < 0.001) return "< 1 ms";
  if (seconds < 0.9995) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 59.995) return `${decimals(seconds, 2)} s`;
  const whole = Math.round(seconds);
  return `${integer(Math.floor(whole / 60))} min ${String(whole % 60).padStart(2, "0")} s`;
}

const isToday = (date) => date.toDateString() === new Date().toDateString();
const TIME = { hour: "2-digit", minute: "2-digit", second: "2-digit" };

/** The time in the zone of the browser, with the date unless it is today. */
export function clockTime(value) {
  const date = new Date(value);
  if (isToday(date)) return date.toLocaleTimeString(undefined, TIME);
  return date.toLocaleString(undefined, { day: "numeric", month: "short", ...TIME });
}

/** Without seconds and year, for the limits of longer periods. */
export const shortDateTime = (value) =>
  new Date(value).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });

export const dateTime = (value) =>
  new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" });

// Records

export const shortId = (id) => id.slice(0, 8);

/** Refused requests have no identifier of their own. */
export const keyOf = (record) => record.run_id ?? `refused ${record.recorded_at}`;

export const outcomeOf = (record) =>
  record.kind === "refused_request" ? "refused" : (record.outcome ?? "unrecognized");

const ORIGINS = { production: "Production", experiment: "Experiment", evaluation: "Evaluation" };

export const isExperiment = ({ origin }) => origin === "experiment";

/** What a request was made for. Earlier records do not say. */
export const describeOrigin = ({ origin }) => ORIGINS[origin] ?? "Not recorded";

/** Tokens of several calls. If some did not report any, there were at least these. */
export const tokenSum = ({ tokens, isComplete }) =>
  `${isKnown(tokens) && !isComplete ? "≥ " : ""}${integer(tokens)}`;
