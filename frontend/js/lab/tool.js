// The part of the Lab that chooses a tool of an MCP server and its arguments. The servers are those of the
// Settings page, and Nexus decides about each call.

import { ApiError, discoverMcpTools, getMcpServers, getMcpTools } from "../shared/api.js";
import { setText } from "../shared/dom.js";
import { DENIALS, describeClaims, describeConnection, describeFound, describeProblem } from "../shared/mcp.js";
import { createForm, whyNoForm } from "./schema-form.js";

const element = (id) => document.getElementById(id);
const panel = element("lab-tool-options");
const serverChoice = element("lab-server");
const toolChoice = element("lab-tool");
const discoverButton = element("lab-discover");
const editor = element("lab-arguments");
const modeButton = element("lab-arguments-mode");
const modeNote = element("lab-arguments-note");

/** As last reported by the backend; `null` while unknown, or the error of asking. */
let state = null;
/** The tools of each server, with the time of their discovery. */
const known = new Map();
let contacting = "";
/** How the last contact from here ended, if the state of the server does not say it. */
let remark = "";
let refreshing = false;
/** The arguments of each tool as JSON, and whether they were written as such. Until the page is reloaded. */
const drafts = new Map();
/** The tool whose controls are on the page, by its definition. */
let shown = "";
let controls = null;
let notify = () => {};

const servers = () => (state && !(state instanceof ApiError) ? state.servers : []);
const chosenServer = () => servers().find(({ name }) => name === serverChoice.value);
function chosenTools() {
  const server = chosenServer();
  const found = server?.found && known.get(server.name);
  return found && found.at === server.found.at ? found.tools : null;
}
const chosenTool = () => chosenTools()?.find(({ name }) => name === toolChoice.value);
const isHere = (hostname) => /^(localhost|127(\.\d+){3}|\[::1\])$/.test(hostname);

/** Names the chosen tool, also in the name of a file. */
export const toolSubject = () => (chosenTool() ? `${serverChoice.value}-${toolChoice.value}` : "");

/** The definition of the chosen tool as Nexus has received it. */
export const toolDefinition = () => chosenTool();

/** The name on the button: where the arguments go. */
export const toolButton = () =>
  chosenTool() ? `Execute tool on ${new URL(chosenServer().origin).host}` : "Execute tool";

/**
 * What is sent to Nexus, as text. The arguments are exactly what the page shows: reading and writing them again
 * would change numbers that JavaScript cannot count. `null` if they are no JSON object.
 */
export function toolRequest() {
  const { name: tool, fingerprint } = chosenTool();
  if (readObject(editor.value) === null) return null;
  const head = JSON.stringify({ server: serverChoice.value, tool, fingerprint });
  return `${head.slice(0, -1)},"arguments":${editor.value}}`;
}

export function whyToolIsUnavailable() {
  if (!state) return "The MCP servers are not known yet.";
  if (state instanceof ApiError) return state.message;
  const server = chosenServer();
  if (!server) return "There is no MCP server. Add one in Settings.";
  const denial = whyDenied(server);
  if (denial) return `${server.name} cannot be used: ${DENIALS[denial]}.`;
  if (contacting) return `Contacting ${contacting}…`;
  const tools = chosenTools();
  if (!tools) return "Its tools are not known. Press Test and discover.";
  return tools.length ? "" : `${server.name} has no tool that Nexus can offer.`;
}

function whyDenied({ enabled, confirmed, key }) {
  if (!enabled) return "disabled";
  if (state.condition !== "current") return "not_activated";
  if (!confirmed) return "not_confirmed";
  return key === "available" || key === "not_needed" ? "" : `key_${key}`;
}

function readObject(text) {
  try {
    const value = JSON.parse(text);
    return typeof value === "object" && value !== null && !Array.isArray(value) ? value : null;
  } catch {
    return null;
  }
}

// Showing

/** Only if something else can be chosen, so that an open list is not closed under somebody's fingers. */
function setOptions(select, entries) {
  const before = [...select.options].map(({ value, text }) => [value, text]);
  if (JSON.stringify(before) === JSON.stringify(entries)) return;
  const previous = select.value;
  select.replaceChildren(...entries.map(([value, text]) => new Option(text, value)));
  if (entries.some(([value]) => value === previous)) select.value = previous;
}

export function renderTool() {
  setOptions(
    serverChoice,
    servers().map(({ name, enabled }) => [name, enabled ? name : `${name} (disabled)`]),
  );
  const server = chosenServer();
  const tools = chosenTools();
  setOptions(toolChoice, (tools ?? []).map(({ name }) => [name, name]));
  toolChoice.disabled = !tools?.length;
  discoverButton.disabled = !server || Boolean(contacting || whyDenied(server));
  const parts = server ? [describeConnection(server), server.found && describeFound(server.found)] : [];
  setText(element("lab-server-state"), parts.filter(Boolean).map((part) => `${part}.`).join(" "));
  const problem = remark || (server ? describeProblem(server) : "");
  setText(element("lab-server-problem"), problem);
  element("lab-server-problem").hidden = !problem;
  const tool = chosenTool();
  element("lab-tool-details").hidden = !tool;
  const definition = tool ? `${toolSubject()} ${tool.fingerprint}` : "";
  if (definition !== shown) {
    shown = definition;
    if (tool) openTool(tool);
    else forgetControls();
  }
  if (tool) renderDestination(server);
}

function renderDestination({ origin, auth }) {
  const { hostname } = new URL(origin);
  const parts = [`These arguments are sent to ${origin}, once.`];
  parts.push(isHere(hostname) ? "That is this computer." : "This leaves your computer.");
  if (auth !== "none") parts.push("It uses your key, and may cost something.");
  setText(element("lab-destination"), parts.join(" "));
}

function forgetControls() {
  controls = null;
  element("lab-controls").replaceChildren();
  editor.value = "";
  editor.setCustomValidity("");
}

function openTool(tool) {
  setText(element("lab-tool-description"), tool.description || "No description.");
  setText(element("lab-tool-claims"), describeClaims(tool.claims));
  setText(element("lab-tool-schema"), JSON.stringify(tool.input_schema, null, 2));
  const reason = whyNoForm(tool.input_schema);
  controls = reason ? null : createForm(tool.input_schema);
  element("lab-controls").replaceChildren(...(controls?.elements ?? []));
  const draft = drafts.get(toolSubject());
  editor.value = draft?.text ?? "{}";
  if (reason) showEditor(reason);
  else if (draft?.isJson) showEditor("");
  else showForm();
}

/** Hidden controls are off too. Otherwise the browser would ask for a required one that nobody sees. */
function showControls(isShown) {
  element("lab-fields").hidden = !isShown;
  element("lab-fields").disabled = !isShown;
}

function showEditor(reason) {
  showControls(false);
  editor.readOnly = false;
  modeButton.hidden = !controls;
  setText(modeButton, "Back to the form");
  setText(modeNote, reason);
  checkEditor();
}

/** Only if the controls can show everything, so that nothing is lost. */
function showForm() {
  const values = readObject(editor.value);
  // Before writing, because the browser judges no control that is off.
  showControls(true);
  if (!values || !controls.write(values)) {
    showEditor(
      values
        ? "The form cannot show these arguments completely, so they stay as JSON."
        : "This is no JSON object, so the form cannot show it.",
    );
    return;
  }
  editor.readOnly = true;
  editor.setCustomValidity("");
  modeButton.hidden = false;
  setText(modeButton, "Edit as JSON");
  setText(modeNote, controls.note);
  readControls();
}

function readControls() {
  try {
    editor.value = JSON.stringify(controls.read(), null, 2);
  } catch {
    // The control says what is wrong, and nothing can be sent meanwhile.
    editor.value = "";
    return;
  }
  drafts.set(toolSubject(), { text: editor.value, isJson: false });
}

function checkEditor() {
  editor.setCustomValidity(readObject(editor.value) ? "" : "This is no JSON object.");
  drafts.set(toolSubject(), { text: editor.value, isJson: true });
}

// Asking

/** Called with each poll while this experiment is chosen. Contacts no server. */
export async function refreshTools() {
  if (refreshing) return;
  refreshing = true;
  try {
    const next = await getMcpServers();
    for (const { name, found } of next.servers) {
      if (found && known.get(name)?.at !== found.at) known.set(name, await getMcpTools(name));
    }
    state = next;
  } catch (error) {
    // A refusal is an answer. Anything else is tried again with the next poll.
    state = error instanceof ApiError ? error : null;
  } finally {
    refreshing = false;
  }
  notify();
}

async function discover() {
  const { name, connection_timeout, request_timeout } = chosenServer();
  contacting = name;
  remark = "";
  notify();
  try {
    await discoverMcpTools(name, connection_timeout + request_timeout);
  } catch (error) {
    const reason = DENIALS[error.detail?.code];
    remark = reason ? `Nothing was sent: ${reason}.` : "Nexus did not answer. How the contact ended is not known yet.";
  }
  contacting = "";
  await refreshTools();
}

/** `changed` is called whenever something else can be said or shown. */
export function startTools(changed) {
  notify = changed;
  serverChoice.addEventListener("change", () => {
    remark = "";
    notify();
  });
  toolChoice.addEventListener("change", notify);
  discoverButton.addEventListener("click", discover);
  modeButton.addEventListener("click", () => (editor.readOnly ? showEditor("") : showForm()));
  editor.addEventListener("input", checkEditor);
  element("lab-fields").addEventListener("input", readControls);
  // A call may cost something, so only its button makes one, and Enter does not. A new line needs Shift.
  panel.form.addEventListener("keydown", (event) => {
    const { target, key, shiftKey, isComposing } = event;
    if (panel.hidden || key !== "Enter" || shiftKey || isComposing) return;
    if (target.matches("input, textarea[rows='1']")) event.preventDefault();
  });
}

/** Hidden or running: nothing in it is checked by the browser, or can be changed. */
export function setToolPanel(isShown, isRunning) {
  panel.hidden = !isShown;
  panel.disabled = !isShown || isRunning;
}
