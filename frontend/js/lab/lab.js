import { ApiError, runExperiment } from "../shared/api.js";
import { describe, setStatus, setText } from "../shared/dom.js";
import { stateOf } from "../overview/devices.js";
import { validated } from "./events.js";
import {
  BUSY,
  ERRORS,
  EXPERIMENTS,
  MESSAGES,
  REFUSALS,
  checkLabel,
  describeAction,
  measurementEntry,
} from "./experiments.js";

// What the page says about a run. Only `passed`, `failed` and `error` are results.
const STATUS = {
  running: ["Running", "pending"],
  passed: ["Passed", "good"],
  failed: ["Failed", "bad"],
  error: ["Not completed", "bad"],
  refused: ["Not started", "bad"],
  stopped: ["Stopped", "pending"],
  unknown: ["Result unknown", "bad"],
};
// The device already has the audio, and no message can take it back.
const STILL_AUDIBLE =
  "Audio that the device had already received may go on playing. The device is available again after it has recovered.";
const AFTER_STOP =
  "Stop ends the experiment, but audio that was already delivered may go on until the device has recovered.";
const DIRECTIONS = { sent: "Nexus → device", received: "Device → Nexus" };

const element = (id) => document.getElementById(id);
const form = element("lab-form");
const choices = element("lab-experiments");
const options = element("lab-options");
const deviceChoice = element("lab-device");
const deviceState = element("lab-device-state");
const startButton = element("lab-start");
const stopButton = element("lab-stop");
const availability = element("lab-availability");
const status = element("lab-status");
const action = element("lab-action");
const seconds = element("lab-seconds");

/** The last run of each experiment with each device, until the page is reloaded. */
const runs = new Map();
let running = null;
/** As last reported by the backend; `null` while that is unknown. */
let devices = null;
/** Whether that report is older than the end of the last run. */
let outdated = false;

const chosen = () => form.elements.experiment.value;
const keyOf = (deviceId, experiment) => `${deviceId} ${experiment}`;
const chosenKey = () => keyOf(deviceChoice.value, chosen());
const chosenDevice = () => devices?.find(({ id }) => id === deviceChoice.value);

// Devices

/** Called with each answer of the backend, and with `null` while it cannot be reached. */
export function showLabDevices(current) {
  devices = current;
  outdated = false;
  if (devices) {
    const known = [...deviceChoice.options].map(({ value }) => value).join();
    if (devices.map(({ id }) => id).join() !== known) {
      const previous = deviceChoice.value;
      deviceChoice.replaceChildren(...devices.map(({ id, name }) => new Option(name, id)));
      if (devices.some(({ id }) => id === previous)) deviceChoice.value = previous;
      renderRun();
    }
  }
  renderDevice();
}

function whyUnavailable() {
  if (!devices) return "Whether a device can be used is unknown while the backend is unavailable.";
  const device = chosenDevice();
  if (!device) return "No devices configured.";
  if (running) return `${device.name} does not answer normally until the experiment ends. ${AFTER_STOP}`;
  if (outdated) return `Checking whether ${device.name} is available again…`;
  if (device.borrowed) {
    return `${device.name} is in use by the Lab, and does not answer normally until that experiment ends.`;
  }
  if (device.state !== "connected") {
    return `${device.name} is not available until it is online. After an experiment, it first has to recover.`;
  }
  return "";
}

function renderDevice() {
  const device = chosenDevice();
  if (device) setStatus(deviceState, ...stateOf(device));
  else setStatus(deviceState, "Unknown", "pending");
  const reason = whyUnavailable();
  setText(availability, reason);
  startButton.disabled = Boolean(running || reason);
  stopButton.disabled = !running;
  for (const control of [choices, options, deviceChoice]) control.disabled = Boolean(running);
}

// The chosen experiment and its last run

function renderExperiment() {
  const { label, question, expected } = EXPERIMENTS[chosen()];
  setText(element("lab-title"), label);
  setText(element("lab-question"), question);
  element("lab-expected").replaceChildren(
    ...expected.map((text) => {
      const item = document.createElement("li");
      item.textContent = text;
      return item;
    }),
  );
  options.hidden = chosen() !== "playback";
  renderRun();
}

function renderRun() {
  const run = runs.get(chosenKey());
  element("lab-run").hidden = !run;
  setText(action, run ? currentAction(run) : "");
  action.hidden = !action.textContent;
  if (!run) return;
  setStatus(status, ...STATUS[run.status]);
  setText(element("lab-explanation"), run.explanation);
  renderChecks(run.events.filter(({ type }) => type === "check"));
  renderMeasurements(run.events.filter(({ type }) => type === "measurement"));
  renderTimeline(run);
  element("lab-heard").hidden = !run.events.some((event) => event.action === "listen");
  element("lab-save").disabled = run === running || run.events.length === 0;
}

/** The request to the person that still applies: later results show that it was done. */
function currentAction(run) {
  if (run.status !== "running") return "";
  const last = run.events.findLastIndex(({ type }) => type === "action_needed");
  const answered = run.events.slice(last + 1).some(({ type }) => type === "check");
  if (last < 0 || answered) return "";
  const position = actionsIn(run.events.slice(0, last));
  return describeAction(run.experiment, position, run.events[last].action);
}

const isRequest = ({ type }) => type === "action_needed";
const actionsIn = (events) => events.filter(isRequest).length;

function renderChecks(checks) {
  element("lab-checks").replaceChildren(
    ...checks.map(({ name, passed, observed }) => {
      const item = document.createElement("li");
      const verdict = document.createElement("span");
      const detail = document.createElement("small");
      verdict.className = "status";
      setStatus(verdict, passed ? "Passed" : "Failed", passed ? "good" : "bad");
      detail.textContent = `Observed: ${observed}`;
      item.append(verdict, checkLabel(name), detail);
      return item;
    }),
  );
}

function renderMeasurements(measurements) {
  const list = element("lab-measurements");
  list.replaceChildren();
  list.hidden = measurements.length === 0;
  describe(list, measurements.map(measurementEntry));
}

function timelineRow(event, previous, run) {
  const row = document.createElement("tr");
  const since = previous === null ? "" : `+${(event.offset_seconds - previous).toFixed(3)}`;
  const cells = [event.offset_seconds.toFixed(3), since];
  if (event.type === "action_needed") {
    const position = actionsIn(run.events.slice(0, run.events.indexOf(event)));
    cells.push("Nexus → you", describeAction(run.experiment, position, event.action), "");
    row.dataset.direction = "person";
  } else {
    const pieces = `${event.count} ${event.count === 1 ? "piece" : "pieces"}`;
    const audio = event.audio_bytes ? `${pieces}, ${event.audio_bytes.toLocaleString()} bytes` : "";
    cells.push(DIRECTIONS[event.direction], event.message, audio);
    row.dataset.direction = event.direction;
  }
  row.append(
    ...cells.map((text, column) => {
      const cell = document.createElement("td");
      cell.textContent = text;
      if (column < 2) cell.className = "numeric";
      return cell;
    }),
  );
  const purpose = event.type === "device_message" && MESSAGES[event.message];
  if (purpose) {
    const note = document.createElement("small");
    note.textContent = purpose;
    row.cells[3].append(" ", note);
  }
  return row;
}

function renderTimeline(run) {
  // Messages are reported after they were seen, so requests to the person come between.
  const events = run.events
    .filter(({ type }) => type === "device_message" || type === "action_needed")
    .sort((a, b) => a.offset_seconds - b.offset_seconds || isRequest(a) - isRequest(b));
  element("lab-timeline").hidden = events.length === 0;
  element("lab-messages").replaceChildren(
    ...events.map((event, i) => timelineRow(event, events[i - 1]?.offset_seconds ?? null, run)),
  );
}

// Running

function conclude(run, outcome, explanation) {
  run.status = outcome;
  run.explanation = explanation;
}

function concludeWithout(run, signal, error) {
  if (signal.aborted) {
    conclude(run, "stopped", `You ended the experiment, so it has no result. ${STILL_AUDIBLE}`);
  } else if (error instanceof ApiError) {
    const known = error.message === "device_busy" ? BUSY : REFUSALS[error.status];
    conclude(run, "refused", known ?? error.message);
  } else {
    if (error) console.error("The experiment has no result:", error);
    const began = run.events.length > 0;
    const text = began
      ? "The events ended without a result. The experiment may or may not have been completed."
      : "Nexus did not answer. The experiment may or may not have begun.";
    conclude(run, "unknown", text);
  }
}

const update = (run) => {
  if (run === runs.get(chosenKey())) renderRun();
};

async function start() {
  const device = chosenDevice();
  if (startButton.disabled || !device || !form.reportValidity()) return;
  const experiment = chosen();
  const settings =
    experiment === "playback"
      ? { seconds: seconds.valueAsNumber, sound: form.elements.sound.value }
      : {};
  const controller = new AbortController();
  const { signal } = controller;
  const run = { experiment, deviceId: device.id, events: [], status: "running", explanation: "", controller };
  runs.set(keyOf(device.id, experiment), run);
  setRunning(run);
  try {
    const stream = runExperiment(device.id, experiment, settings, signal);
    for await (const event of validated(stream, experiment, device.id)) {
      run.events.push(event);
      if (event.type === "experiment_finished") {
        const { outcome, error } = event;
        const failed = outcome === "failed" ? "At least one check did not pass." : "";
        conclude(run, outcome, error ? (ERRORS[error] ?? error) : failed);
      }
      update(run);
    }
    if (run.status === "running") concludeWithout(run, signal, null);
  } catch (error) {
    concludeWithout(run, signal, error);
  } finally {
    setRunning(null);
    update(run);
  }
}

function setRunning(run) {
  running = run;
  element("lab-running").hidden = !run;
  // A disabled button loses the keyboard focus, so it is moved to what matters next.
  const focused = document.activeElement;
  if (!run) outdated = true;
  renderDevice();
  renderRun();
  if (run && focused === startButton) stopButton.focus();
  if (!run && focused === stopButton) status.focus();
}

function save() {
  const run = runs.get(chosenKey());
  if (!run) return;
  const lines = run.events.map((event) => `${JSON.stringify(event)}\n`);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(lines, { type: "application/x-ndjson" }));
  const time = String(run.events[0].started_at).slice(0, 19).replaceAll(":", "-");
  link.download = `${run.experiment}-${run.deviceId}-${time}.jsonl`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

for (const [name, { label, wakeWords }] of Object.entries(EXPERIMENTS)) {
  const row = document.createElement("label");
  const input = document.createElement("input");
  input.type = "radio";
  input.name = "experiment";
  input.value = name;
  input.checked = name === "connection";
  row.append(input, label);
  if (wakeWords) {
    const note = document.createElement("small");
    note.textContent = wakeWords;
    row.append(note);
  }
  choices.append(row);
}

choices.addEventListener("change", renderExperiment);
deviceChoice.addEventListener("change", () => {
  renderDevice();
  renderRun();
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  start();
});
stopButton.addEventListener("click", () => running?.controller.abort());
element("lab-save").addEventListener("click", save);
renderExperiment();
renderDevice();
