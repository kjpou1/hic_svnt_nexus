import { describe, instantiate, setStatus, setText } from "../shared/dom.js";

const STATES = {
  connected: ["Online", "good"],
  connecting: ["Connecting", "pending"],
  reconnecting: ["Offline, reconnecting", "bad"],
  error: ["Error, retrying", "bad"],
  disconnected: ["Offline", "bad"],
};

const message = document.getElementById("devices-message");
const cards = document.getElementById("devices");
const sidebarSection = document.getElementById("sidebar-devices");
const links = document.getElementById("device-links");
const offlineCount = document.getElementById("offline-count");

/** Nexus renews a connection on purpose too. A lost one has an error since the last contact. */
function isRecovering({ state, last_communication: contact, last_error_at: failed }) {
  if (state !== "reconnecting" || !contact) return false;
  return !failed || Date.parse(failed) < Date.parse(contact);
}

/** The label and tone of a device. */
export function stateOf(device) {
  if (device.borrowed) return ["In use by the Lab", "pending"];
  if (isRecovering(device)) return ["Recovering", "pending"];
  return STATES[device.state] ?? [device.state, "pending"];
}
const orUnknown = (value) => value ?? "Not reported";
const yesNo = (value) => (value == null ? "Not reported" : value ? "Yes" : "No");
const time = (value) => (value ? new Date(value).toLocaleString() : "Never");

/** Like `time`, but without the date if that is today. */
function shortTime(value) {
  if (!value) return "Never";
  const date = new Date(value);
  const isToday = date.toDateString() === new Date().toDateString();
  return isToday ? date.toLocaleTimeString() : date.toLocaleString();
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
  const details = [];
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
    ["Voice requests", String(device.audio.pipeline_requests)],
    ["Last request", time(device.audio.last_pipeline_request)],
    ["Last audio", describeAudio(device.audio)],
    ["Last communication", time(device.last_communication)],
    ["Identifier", device.id],
    ["Address", `${device.host}:${device.port}`],
    ["Protocol", device.protocol],
  );
  if (device.last_error && device.state === "connected") {
    details.push(["Previous error", `${device.last_error} (${time(device.last_error_at)})`]);
  }
  return details;
}

function renderCard(device) {
  const { root, field } = instantiate("device-template");
  root.id = `device-${device.id}`;
  field("name").textContent = device.name;
  setStatus(field("state"), ...stateOf(device));
  if (device.last_error && stateOf(device)[1] === "bad") {
    field("error").textContent = device.last_error;
    field("error").hidden = false;
  }
  describe(field("details"), deviceDetails(device));
  return root;
}

// The elements of each device in the sidebar that change, by device ID.
const sidebarFields = new Map();

function renderSidebar(devices) {
  // Rebuilt only for other devices, so that a focused link stays focused.
  if (devices.length !== sidebarFields.size || devices.some(({ id }) => !sidebarFields.has(id))) {
    sidebarFields.clear();
    links.replaceChildren(
      ...devices.map((device) => {
        const { root, field } = instantiate("device-link-template");
        root.querySelector("a").href = `#device-${device.id}`;
        field("name").textContent = device.name;
        sidebarFields.set(device.id, {
          state: field("state"),
          audio: field("audio"),
          request: field("request"),
          contact: field("contact"),
        });
        return root;
      }),
    );
  }
  for (const device of devices) {
    const { state, audio, request, contact } = sidebarFields.get(device.id);
    setStatus(state, ...stateOf(device));
    setText(audio, describeAudio(device.audio));
    audio.toggleAttribute("data-receiving", device.audio.capturing);
    setText(request, shortTime(device.audio.last_pipeline_request));
    setText(contact, shortTime(device.last_communication));
  }
  delete links.dataset.stale;
  sidebarSection.hidden = devices.length === 0;
}

let rendered = "";

export function renderDevices(devices) {
  const serialized = JSON.stringify(devices);
  if (serialized !== rendered) {
    rendered = serialized;
    cards.replaceChildren(...devices.map(renderCard));
  }
  renderSidebar(devices);
  const offline = devices.filter((device) => stateOf(device)[1] === "bad").length;
  setText(offlineCount, offline ? `${offline} offline` : "");
  offlineCount.hidden = offline === 0;
  delete cards.dataset.stale;
  setText(message, devices.length ? "" : "No devices configured.");
}

/** Keep the last known details, but stop presenting them as current. */
export function markDevicesUnknown() {
  setText(message, "Device status is unknown while the backend is unavailable.");
  cards.dataset.stale = "";
  offlineCount.hidden = true;
  links.dataset.stale = "";
  for (const { state, audio } of sidebarFields.values()) {
    setStatus(state, "Unknown", "pending");
    if (audio.hasAttribute("data-receiving")) {
      audio.removeAttribute("data-receiving");
      setText(audio, "Unknown");
    }
  }
}
