const isObject = (value) => typeof value === "object" && value !== null;
const isText = (value) => typeof value === "string" && value !== "";
const isNumber = Number.isFinite;

const isOptional = (value) => value === null || isNumber(value);
/** Services may give none. */
const isDistribution = (value) =>
  value === null ||
  (isObject(value) &&
    [value.top, value.configured].every(
      (part) => isObject(part) && Object.values(part).every(isOptional),
    ));

const OUTCOMES = ["passed", "failed", "error"];

// What the page relies on. Other event types are kept for the saved result.
const VALID = {
  experiment_started: (event) =>
    isText(event.experiment) && (event.device_id === null || isText(event.device_id)),
  action_needed: (event) => isText(event.action) && isNumber(event.offset_seconds),
  device_message: (event) =>
    ["sent", "received"].includes(event.direction) &&
    isText(event.message) &&
    [event.offset_seconds, event.count, event.audio_bytes].every(isNumber),
  transcript: (event) =>
    typeof event.text === "string" &&
    (event.expected === null || isText(event.expected)) &&
    isText(event.language) &&
    isDistribution(event.language_probabilities ?? null),
  tool_answered: (event) =>
    typeof event.text === "string" &&
    [event.structured, event.raw].every((part) => part === null || isObject(part)) &&
    Array.isArray(event.omitted) &&
    event.omitted.every(isText),
  call_kept: (event) => isText(event.call),
  arguments_refused: (event) =>
    Array.isArray(event.problems) &&
    event.problems.every((pair) => Array.isArray(pair) && typeof pair[0] === "string" && isText(pair[1])),
  measurement: (event) => isText(event.name) && isNumber(event.value),
  check: (event) => isText(event.name) && typeof event.passed === "boolean",
  experiment_finished: (event) =>
    OUTCOMES.includes(event.outcome) && (event.outcome === "error") === isText(event.error),
};

/**
 * Yield the events of one experiment up to `experiment_finished`, or throw at the first
 * that is malformed, out of place or belongs to another experiment. `deviceId` is `null`
 * for one without a device. A stream that just ends has no result, which the caller has
 * to notice.
 */
export async function* validated(events, experiment, deviceId) {
  let first = true;
  for await (const event of events) {
    if (!isObject(event) || !isText(event.type)) {
      throw new Error("received something that is not an event of an experiment");
    }
    if (first !== (event.type === "experiment_started")) {
      throw new Error(`unexpected position of ${event.type}`);
    }
    if (Object.hasOwn(VALID, event.type) && !VALID[event.type](event)) {
      throw new Error(`malformed ${event.type}`);
    }
    if (first && (event.experiment !== experiment || event.device_id !== deviceId)) {
      throw new Error("received another experiment");
    }
    first = false;
    yield event;
    if (event.type === "experiment_finished") return;
  }
}
