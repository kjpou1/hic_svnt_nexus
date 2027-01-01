import { ApiError, getSpeechExperiments, runExperiment, runToolCall } from "../shared/api.js";
import { describe, setStatus, setText } from "../shared/dom.js";
import { describeProbabilities } from "../shared/languages.js";
import { stateOf } from "../overview/devices.js";
import { renderAnswer } from "./answer.js";
import { validated } from "./events.js";
import { renderFixture } from "./fixture.js";
import {
  EXPERIMENTS,
  GROUPS,
  MESSAGES,
  NOT_HERE,
  checkLabel,
  describeAction,
  describeError,
  describeRefusal,
  describeRule,
  measurementEntry,
} from "./experiments.js";
import {
  refreshTools,
  renderTool,
  setToolPanel,
  startTools,
  toolButton,
  toolDefinition,
  toolRequest,
  toolSubject,
  whyToolIsUnavailable,
} from "./tool.js";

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
// Neither service can be told to stop at once.
const STILL_COMPUTING =
  "The service may finish its computation anyway, and the next request then has to wait for it.";
const ALREADY_COUNTED = "If the call was already sent, the service may have done it, and counted it.";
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
const speechOptions = element("lab-speech-options");
const speechChoice = element("lab-choice");

/** The last run of each experiment with each device or choice, until the page is reloaded. */
const runs = new Map();
let running = null;
/** As last reported by the backend; `null` while that is unknown. */
let devices = null;
/** Whether that report is older than the end of the last run. */
let outdated = false;
/** What the backend offers for speech; `null` while unknown, or the error of asking. */
let speech = null;
let asking = false;
/** The last choice for each experiment with speech. */
const speechChoices = {};

const chosen = () => form.elements.experiment.value;
const isSpeech = () => Boolean(EXPERIMENTS[chosen()].speech);
const isTool = () => Boolean(EXPERIMENTS[chosen()].tool);
const chosenDevice = () => devices?.find(({ id }) => id === deviceChoice.value);
/** The device, the sample or sentence, or the tool, with which an experiment is run. */
function chosenSubject() {
  if (isTool()) return toolSubject();
  return isSpeech() ? speechChoice.value : deviceChoice.value;
}
const keyOf = (subject, experiment) => `${subject} ${experiment}`;
const chosenKey = () => keyOf(chosenSubject(), chosen());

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
  // It can change only when Nexus is started again, so it is asked for after an outage.
  if (!devices) speech = null;
  else if (!speech) loadSpeech();
  if (devices) lookForTools();
  renderAvailability();
}

/** Only while somebody looks at them. This asks Nexus, and no server. */
function lookForTools() {
  if (isTool() && !document.hidden && !element("view-lab").hidden) refreshTools();
}

async function loadSpeech() {
  if (asking) return;
  asking = true;
  try {
    speech = await getSpeechExperiments();
  } catch (error) {
    // A refusal is an answer. Anything else is tried again with the next poll.
    speech = error instanceof ApiError ? error : null;
  } finally {
    asking = false;
  }
  renderSpeechChoices();
  renderAvailability();
}

const offered = () => (speech instanceof ApiError ? null : speech?.[chosen()]);

function renderSpeechChoices() {
  if (!isSpeech()) return;
  const names = Object.keys(offered()?.choices ?? {});
  speechChoice.replaceChildren(...names.map((name) => new Option(name.replace("-", ", "), name)));
  const previous = speechChoices[chosen()];
  if (names.includes(previous)) speechChoice.value = previous;
  renderSpokenText();
  renderRun();
}

function renderSpokenText() {
  const text = offered()?.choices[speechChoice.value];
  setText(element("lab-spoken"), text === null ? "Without words." : (text ?? ""));
}

function whySpeechIsUnavailable() {
  const { service } = EXPERIMENTS[chosen()];
  if (running) return `Stop ends the experiment. ${STILL_COMPUTING}`;
  if (!devices || !speech) return "Whether the service is configured is not known yet.";
  if (speech instanceof ApiError) return speech.status === 403 ? NOT_HERE : speech.message;
  if (!offered()?.configured) {
    return `Nexus has no service for ${service}. Add it to config/nexus.toml, as the example there shows, and start Nexus again.`;
  }
  return "";
}

function whyToolCallIsUnavailable() {
  if (running) return `Stop closes the connection. ${ALREADY_COUNTED}`;
  if (!devices) return "Whether the tool can be used is unknown while the backend is unavailable.";
  return whyToolIsUnavailable();
}

function whyUnavailable() {
  if (isTool()) return whyToolCallIsUnavailable();
  if (isSpeech()) return whySpeechIsUnavailable();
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

function renderAvailability() {
  const device = chosenDevice();
  if (device) setStatus(deviceState, ...stateOf(device));
  else setStatus(deviceState, "Unknown", "pending");
  const reason = whyUnavailable();
  setText(availability, reason);
  startButton.disabled = Boolean(running || reason);
  stopButton.disabled = !running;
  setText(startButton, isTool() ? toolButton() : "Start");
  for (const control of [choices, options, speechOptions, deviceChoice]) {
    control.disabled = Boolean(running);
  }
  setToolPanel(isTool(), Boolean(running));
}

// The chosen experiment and its last run

function renderExperiment() {
  const { label, question, expected, settingLabel, usesSettings } = EXPERIMENTS[chosen()];
  element("lab-settings").hidden = !usesSettings;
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
  speechOptions.hidden = !isSpeech();
  element("lab-device-choice").hidden = isSpeech() || isTool();
  lookForTools();
  if (isSpeech()) setText(element("lab-choice-label"), settingLabel);
  renderSpeechChoices();
  renderAvailability();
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
  setText(element("lab-used"), describeSettings(run.events[0]?.settings));
  renderTranscript(run.events.find(({ type }) => type === "transcript"));
  renderChecks(run.events.filter(({ type }) => type === "check"));
  renderRefused(run.events.find(({ type }) => type === "arguments_refused"));
  renderAnswer(run.events.find(({ type }) => type === "tool_answered") ?? null);
  renderFixture(run === running ? null : run);
  renderMeasurements(run.events.filter(({ type }) => type === "measurement"));
  renderTimeline(run);
  element("lab-heard").hidden = !run.events.some((event) => event.action === "listen");
  element("lab-save").disabled = run === running || run.events.length === 0;
}

/** With which settings of voice an experiment was run, so that it can be repeated. */
function describeSettings(settings) {
  if (!settings?.revision) return "";
  const { revision, ...values } = settings;
  const list = Object.entries(values).map(([name, value]) => `${name} ${[value].flat().join("/")}`);
  return `Settings revision ${revision}: ${list.join(", ")}`;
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

function renderTranscript(transcript) {
  const list = element("lab-transcript");
  list.replaceChildren();
  list.hidden = !transcript;
  if (!transcript) return;
  describe(list, [
    ["Spoken", transcript.expected ?? (transcript.live ? "Not known to Nexus" : "Nothing")],
    ["Understood", transcript.text || "Nothing"],
    ["Language", transcript.language],
    ...describeProbabilities(transcript.language_probabilities),
  ]);
}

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

function renderRefused(refused) {
  element("lab-refused").replaceChildren(
    ...(refused?.problems ?? []).map((problem) => {
      const item = document.createElement("li");
      item.textContent = describeRule(problem);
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
    const { tool, speech: isService } = EXPERIMENTS[run.experiment];
    const remains = tool ? ALREADY_COUNTED : isService ? STILL_COMPUTING : STILL_AUDIBLE;
    conclude(run, "stopped", `You ended the experiment, so it has no result. ${remains}`);
  } else if (error instanceof ApiError) {
    conclude(run, "refused", describeRefusal(error));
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

function chosenSettings() {
  const experiment = chosen();
  if (isSpeech()) return { [EXPERIMENTS[experiment].setting]: speechChoice.value };
  if (experiment !== "playback") return {};
  return { seconds: seconds.valueAsNumber, sound: form.elements.sound.value };
}

async function start() {
  if (startButton.disabled || !chosenSubject() || !form.reportValidity()) return;
  const experiment = chosen();
  const subject = chosenSubject();
  const deviceId = isSpeech() || isTool() ? null : subject;
  const settings = isTool() ? toolRequest() : chosenSettings();
  if (settings === null) return;
  const controller = new AbortController();
  const { signal } = controller;
  const run = { experiment, subject, deviceId, events: [], status: "running", explanation: "", controller };
  if (isTool()) run.asked = { tool: toolDefinition(), arguments: JSON.parse(settings).arguments };
  runs.set(keyOf(subject, experiment), run);
  setRunning(run);
  try {
    const stream = EXPERIMENTS[experiment].tool
      ? runToolCall(settings, signal)
      : runExperiment(deviceId, experiment, settings, signal);
    for await (const event of validated(stream, experiment, deviceId)) {
      run.events.push(event);
      if (event.type === "experiment_finished") {
        const { outcome, error } = event;
        const failed = outcome === "failed" ? "At least one check did not pass." : "";
        conclude(run, outcome, error ? describeError(experiment, error) : failed);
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
  const ended = running;
  running = run;
  element("lab-running").hidden = !run;
  // A disabled button loses the keyboard focus, so it is moved to what matters next.
  const focused = document.activeElement;
  // An experiment with speech has not touched any device.
  if (!run) outdated = ended.deviceId !== null;
  renderAvailability();
  renderRun();
  if (run && focused === startButton) stopButton.focus();
  if (!run && focused === stopButton) status.focus();
}

/** What a person said is replaced by the number of its words. The answer of a tool is saved completely. */
function storable(event) {
  if (event.type !== "transcript" || !event.live) return event;
  // Named one by one, so that nothing else can be saved by accident.
  const { type, language, live, language_probability, language_probabilities } = event;
  const words = event.text.split(/\s+/).filter(Boolean).length;
  return { type, language, live, language_probability, language_probabilities, words };
}

function save() {
  const run = runs.get(chosenKey());
  if (!run) return;
  // The number of a call means nothing outside of this Nexus.
  const events = run.events.filter(({ type }) => type !== "call_kept").map(storable);
  // No event has these. With them, the call can be tried again without the service.
  if (run.asked) events.splice(1, 0, { type: "tool_asked", ...run.asked });
  const lines = events.map((event) => `${JSON.stringify(event)}\n`);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(lines, { type: "application/x-ndjson" }));
  const time = String(run.events[0].started_at).slice(0, 19).replaceAll(":", "-");
  link.download = `${run.experiment}-${run.subject}-${time}.jsonl`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function experimentChoice(name) {
  const { label, wakeWords } = EXPERIMENTS[name];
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
  return row;
}

for (const [title, names] of GROUPS) {
  const group = document.createElement("div");
  const heading = document.createElement("h2");
  heading.id = `lab-group-${title.toLowerCase()}`;
  heading.textContent = title;
  group.setAttribute("role", "group");
  group.setAttribute("aria-labelledby", heading.id);
  group.append(heading, ...names.map(experimentChoice));
  choices.append(group);
}

startTools(() => {
  if (!isTool()) return;
  renderTool();
  renderAvailability();
  renderRun();
});
choices.addEventListener("change", renderExperiment);
deviceChoice.addEventListener("change", () => {
  renderAvailability();
  renderRun();
});
speechChoice.addEventListener("change", () => {
  speechChoices[chosen()] = speechChoice.value;
  renderSpokenText();
  renderRun();
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  start();
});
stopButton.addEventListener("click", () => running?.controller.abort());
element("lab-save").addEventListener("click", save);
renderExperiment();
