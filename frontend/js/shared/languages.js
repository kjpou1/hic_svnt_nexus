// Languages, and how sure a speech service was of them.

const NAMES = new Intl.DisplayNames(["en"], { type: "language" });

export function languageName(code) {
  try {
    return NAMES.of(code);
  } catch {
    return code; // Whatever the service has sent.
  }
}

/** Small values matter here, and must not look like zero. */
function likelihood(value) {
  if (value === null || value === undefined) return "not reported";
  if (value > 0 && value < 0.001) return "< 0.1%";
  return value.toLocaleString(undefined, { style: "percent", maximumFractionDigits: 1 });
}

const list = (probabilities) =>
  Object.entries(probabilities)
    .map(([code, value]) => `${languageName(code)} ${likelihood(value)}`)
    .join(", ");

/** Pairs of a label and a text; none if the service gives no probabilities. */
export function describeProbabilities(probabilities) {
  if (!probabilities) return [];
  const pairs = [["Most probable", list(probabilities.top)]];
  if (Object.keys(probabilities.configured).length) {
    pairs.push(["Configured", list(probabilities.configured)]);
  }
  return pairs;
}
