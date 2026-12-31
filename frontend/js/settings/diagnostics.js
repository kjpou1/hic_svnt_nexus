// The state of the diagnostics of voice turns and model calls, and clearing them. Neither is a setting, so neither
// has a draft: they show and change what is on the disk right now.

import { ApiError, clearDiagnostics, getDiagnostics } from "../shared/api.js";
import { setStatus, setText } from "../shared/dom.js";

export const diagnosticsPanel = document.createElement("div");
diagnosticsPanel.className = "diagnostics-state";
diagnosticsPanel.id = "diagnostics-state";

const status = document.createElement("span");
status.className = "status";
const usage = document.createElement("p");
const button = document.createElement("button");
button.type = "button";
button.className = "quiet-button";
button.textContent = "Clear history";
const result = document.createElement("p");
result.setAttribute("role", "status");
const scope = document.createElement("p");
scope.className = "note";
scope.textContent = "Clear history deletes both voice turns and model calls, whichever is on.";
diagnosticsPanel.append(status, usage, button, scope, result);

const MEBIBYTE = 1024 * 1024;
const size = (bytes) =>
  bytes < MEBIBYTE ? `${Math.ceil(bytes / 1024)} KiB` : `${(bytes / MEBIBYTE).toFixed(1)} MiB`;

let busy = false;
/** Counts actions, so that an older answer cannot replace a newer one. */
let actions = 0;

function describeContent(voice, inference) {
  if (voice && inference) return "Storing what is said, and model calls";
  return voice ? "Storing what is said" : "Storing model calls";
}

function render({ enabled: voice, inference_enabled: inference, used_bytes: used, max_bytes: max, oldest, lost, problem, deletion_problem: undeleted }) {
  const enabled = voice || inference;
  if (enabled && !problem) setStatus(status, describeContent(voice, inference), "good");
  else if (enabled) setStatus(status, "On, but not storing", "bad");
  else setStatus(status, "Off", "pending");
  const parts = [used ? `${size(used)} of ${size(max)} used` : "No history"];
  if (oldest) parts.push(`since ${new Date(oldest).toLocaleString()}`);
  if (lost) parts.push(`${lost} ${lost === 1 ? "record" : "records"} lost since Nexus was started`);
  if (problem) parts.push(`problem: ${problem}`);
  if (undeleted) parts.push(`problem: records that should be gone could not be deleted: ${undeleted}`);
  usage.className = problem || undeleted ? "error" : "";
  setText(usage, parts.join(" · "));
  button.disabled = busy;
}

export async function refreshDiagnostics() {
  if (busy) return;
  const current = (actions += 1);
  try {
    const state = await getDiagnostics();
    if (current === actions) render(state);
  } catch {
    if (current !== actions) return;
    setStatus(status, "Unknown", "pending");
    setText(usage, "");
    button.disabled = true;
  }
}

button.addEventListener("click", async () => {
  if (!confirm("Delete all stored voice turns and all stored model calls? This cannot be undone. Request records in Activity and the settings stay as they are.")) return;
  busy = true;
  actions += 1;
  button.disabled = true;
  result.className = "";
  setText(result, "Deleting…");
  try {
    const state = await clearDiagnostics();
    busy = false;
    render(state);
    setText(result, "The history was deleted.");
  } catch (error) {
    busy = false;
    result.className = "error";
    setText(
      result,
      error instanceof ApiError ? error.message : "Nexus did not answer. Whether the history was deleted is not known.",
    );
    refreshDiagnostics();
  }
});
