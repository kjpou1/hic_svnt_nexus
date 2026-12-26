import { getDevices, getHealth } from "./api.js";

const POLL_INTERVAL_MS = 2000;

const STATES = {
  connected: ["Online", "good"],
  connecting: ["Connecting", "pending"],
  reconnecting: ["Offline, reconnecting", "bad"],
  error: ["Error, retrying", "bad"],
  disconnected: ["Offline", "bad"],
};

const backendStatus = document.getElementById("backend-status");
const backendDetail = document.getElementById("backend-detail");
const devicesMessage = document.getElementById("devices-message");
const deviceList = document.getElementById("devices");
const deviceTemplate = document.getElementById("device-template");

const orUnknown = (value) => value ?? "Not reported";
const yesNo = (value) => (value == null ? "Not reported" : value ? "Yes" : "No");
const time = (value) => (value ? new Date(value).toLocaleString() : "Never");

// Only touch the DOM on change, so that screen readers are not interrupted.
function setText(element, text) {
  if (element.textContent !== text) {
    element.textContent = text;
  }
}

function setStatus(element, label, tone) {
  setText(element, label);
  element.dataset.tone = tone;
}

function describeWakeWords(words) {
  if (words == null) return "Not reported";
  return words.length ? words.join(", ") : "None active";
}

function describeAudio(audio) {
  if (audio.capturing) return "Receiving";
  if (!audio.pipeline_requests) return "No requests received yet";
  const format = audio.last_format;
  if (!format) return "Requested, but no audio received";
  const layout = format.channels === 1 ? "mono" : `${format.channels} channels`;
  return `${audio.last_capture_seconds} s, ${format.rate / 1000} kHz, ${format.width * 8}-bit, ${layout}`;
}

function deviceDetails(device) {
  const details = [
    ["Identifier", device.id],
    ["Address", `${device.host}:${device.port}`],
    ["Protocol", device.protocol],
    ["Last communication", time(device.last_communication)],
  ];
  const reported = device.capabilities;
  if (reported) {
    details.push(
      ["Model", orUnknown(reported.description)],
      ["Version", orUnknown(reported.version)],
      ["Wake word (as reported)", describeWakeWords(reported.wake_words)],
      ["On-device VAD", yesNo(reported.has_vad)],
      ["Remote trigger", yesNo(reported.supports_trigger)],
    );
  }
  details.push(
    ["Pipeline requests", String(device.audio.pipeline_requests)],
    ["Last request", time(device.audio.last_pipeline_request)],
    ["Last audio", describeAudio(device.audio)],
  );
  if (device.last_error && device.state === "connected") {
    details.push(["Previous error", `${device.last_error} (${time(device.last_error_at)})`]);
  }
  return details;
}

function renderDevice(device) {
  const card = deviceTemplate.content.cloneNode(true);
  const field = (name) => card.querySelector(`[data-field="${name}"]`);
  field("name").textContent = device.name;
  setStatus(field("state"), ...(STATES[device.state] ?? [device.state, "pending"]));
  if (device.last_error && device.state !== "connected") {
    field("error").textContent = device.last_error;
    field("error").hidden = false;
  }
  for (const [label, value] of deviceDetails(device)) {
    const term = document.createElement("dt");
    const description = document.createElement("dd");
    term.textContent = label;
    description.textContent = value;
    field("details").append(term, description);
  }
  return card;
}

let renderedDevices = "";

function renderDevices(devices) {
  const serialized = JSON.stringify(devices);
  if (serialized !== renderedDevices) {
    renderedDevices = serialized;
    deviceList.replaceChildren(...devices.map(renderDevice));
  }
  delete deviceList.dataset.stale;
  setText(devicesMessage, devices.length ? "" : "No devices configured.");
}

async function refresh() {
  try {
    const [health, devices] = await Promise.all([getHealth(), getDevices()]);
    setStatus(backendStatus, "Online", "good");
    setText(backendDetail, `Version ${health.version}, started ${time(health.started_at)}`);
    renderDevices(devices);
  } catch (error) {
    setStatus(backendStatus, "Unavailable", "bad");
    setText(backendDetail, error.message);
    setText(devicesMessage, "Device status is unknown while the backend is unavailable.");
    deviceList.dataset.stale = "";
  }
}

async function poll() {
  await refresh();
  setTimeout(poll, POLL_INTERVAL_MS);
}

poll();
