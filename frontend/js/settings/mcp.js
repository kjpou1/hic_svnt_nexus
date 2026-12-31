// The MCP servers. They are no settings: they have a file, a version and an activation of their own, and each
// change is saved at once. Keys are never asked for or shown, only the names of their variables.

import {
  ApiError,
  activateMcpFile,
  addMcpServer,
  deleteMcpServer,
  disableMcpServer,
  editMcpServer,
  enableMcpServer,
  getMcpServers,
} from "../shared/api.js";
import { describe, instantiate, setStatus, setText } from "../shared/dom.js";

const POLL_INTERVAL_MS = 2000;
const NEW_SERVER = { url: "", auth: "none", api_key_env: null, connection_timeout: 5, request_timeout: 20 };

const element = (id) => document.getElementById(id);
const form = element("mcp-form");
const fields = form.elements;
const list = element("mcp-servers");
const result = element("mcp-result");
const addButton = element("mcp-add");
const activateButton = element("mcp-activate");

/** As last reported by the backend; `null` while unknown. */
let state = null;
let busy = false;
/** Counts actions, so that an older answer of the poll cannot replace a newer one. */
let actions = 0;
/** What the form is about: the server as it was, or `null` for a new one, and the version of the file. */
let editing = null;
/** What is on the page, so that nothing is replaced under somebody's fingers without need. */
let shown = "";

const KEYS = {
  not_needed: () => "No key needed",
  available: (name) => `${name}: available in .env`,
  missing: (name) => `${name}: missing in .env`,
  unusable: (name) => `${name}: the value in .env has characters that no key can have`,
  unreadable: (name) => `${name}: .env cannot be read`,
};

const REASONS = {
  name_form: "use small letters, digits and single underscores, beginning with a letter",
  name_taken: "there is already a server with this name",
  variable_of_nexus: "this variable belongs to Nexus itself. Use another one for this server",
  variable_of_another_server: "another server uses this variable. Each server needs its own",
  url_parsing: "this is no address",
  url_scheme: "the address must begin with https://",
  greater_than: "must be more than 0",
  less_than_equal: "is too long",
  string_pattern_mismatch: "has the wrong form",
  literal_error: "is not supported",
};

const LABELS = {
  name: "Name",
  url: "Address",
  auth: "Access",
  type: "Access",
  api_key_env: "Variable",
  connection_timeout: "Time limit to connect",
  request_timeout: "Time limit for a request",
};

const describeAssociation = ({ url, auth, api_key_env: variable }) =>
  auth === "none" ? `${url}, without a key` : `${url}, with the key in ${variable} (${auth})`;

/** One line for each association that needs a person: what it was, and what it becomes. */
function describeUnconfirmed({ name, association, previous, enabled, permitted }) {
  const parts = [
    previous
      ? `${name}: until now ${describeAssociation(previous)}. Now ${describeAssociation(association)}.`
      : `${name}: ${describeAssociation(association)}.`,
    enabled ? "It will be enabled." : "It stays disabled.",
  ];
  if (permitted) parts.push("The permissions of its tools are withdrawn.");
  return parts.join(" ");
}

const describeEnabling = ({ name, origin, api_key_env: variable }) =>
  `${name}: off now, and will be enabled. ${variable ? `${variable} will be sent to ${origin}.` : `No key is sent to ${origin}.`}`;

/** Everything that the activation needs a person for. */
const listQuestions = ({ unconfirmed, enabling }) => [
  ...unconfirmed.map(describeUnconfirmed),
  ...enabling.map(describeEnabling),
];

function describeFailure(error) {
  if (!(error instanceof ApiError)) {
    return "Nexus did not answer. Whether anything was changed is not known; the page shows it as soon as Nexus answers.";
  }
  switch (error.detail?.code) {
    case "file_changed":
      return "Nothing was changed, because the file has changed meanwhile. Check what is shown now, and try again.";
    case "not_activated":
      return "Nothing was changed. First check and activate what was changed in the file.";
    case "not_confirmed":
      return "Nothing was changed, because the address, access or variable is not the one that you have confirmed. Check it, and try again.";
    case "unknown_server":
      return "Nothing was changed, because this server no longer exists.";
    case "refused": {
      const problems = error.detail.problems.map(({ field, reason }) => {
        const text = REASONS[reason] ?? reason.replaceAll("_", " ");
        return LABELS[field] ? `${LABELS[field]}: ${text}` : field ? `${field}: ${text}` : text;
      });
      return `Nothing was changed. ${problems.join(". ")}.`;
    }
    default:
      return `Nothing was changed. ${error.message}`;
  }
}

// Showing

function createServer(server) {
  const { root, field } = instantiate("mcp-server-template");
  const name = field("name");
  name.textContent = server.name;
  name.id = `mcp-server-${server.name}`;
  root.setAttribute("aria-labelledby", name.id);
  if (!server.confirmed) setStatus(field("state"), "Needs confirmation", "pending");
  else if (server.enabled) setStatus(field("state"), "Enabled", "good");
  else setStatus(field("state"), "Disabled", "pending");
  describe(field("facts"), [
    ["Address", server.url],
    ["Transport", "Streamable HTTP"],
    ["Key", KEYS[server.key](server.api_key_env)],
    ["Time limits", `${server.connection_timeout} s to connect, ${server.request_timeout} s for a request`],
    ["Connection", "Not contacted"],
  ]);
  const toggle = field("toggle");
  toggle.textContent = server.enabled ? "Disable" : "Enable";
  // Turning off has to work in every state of the file.
  if (server.enabled) toggle.dataset.always = "";
  toggle.addEventListener("click", () => (server.enabled ? disable(server) : enable(server)));
  field("edit").addEventListener("click", () => openForm(server));
  field("delete").addEventListener("click", () => remove(server));
  for (const button of root.querySelectorAll("button")) {
    button.setAttribute("aria-label", `${button.textContent} ${server.name}`);
  }
  return root;
}

function renderStatus() {
  const status = element("mcp-status");
  if (!state) return setStatus(status, "Unknown", "pending");
  if (state.condition === "invalid") return setStatus(status, "File not usable", "bad");
  if (state.condition !== "current") return setStatus(status, "Activation needed", "pending");
  if (!state.servers.length) return setStatus(status, "No servers", "pending");
  const enabled = state.servers.filter((server) => server.enabled).length;
  return setStatus(status, `${enabled} of ${state.servers.length} enabled`, enabled ? "good" : "pending");
}

function renderPending() {
  const waits = state && state.condition !== "current";
  element("mcp-pending").hidden = !waits;
  if (!waits) return;
  const text = {
    invalid: `Nexus cannot use the file of the MCP servers: ${state.problem}. What is shown below stays active. Correct the file.`,
    changed: "The file of the MCP servers differs from what Nexus uses. It has no effect until you activate it.",
    unconfirmed: "The file has servers that nobody has confirmed. They cannot be used until you activate them.",
  }[state.condition];
  const questions = listQuestions(state);
  setText(element("mcp-pending-text"), questions.length ? `${text} Check where each key would be sent:` : text);
  element("mcp-unconfirmed").replaceChildren(
    ...questions.map((question) => {
      const item = document.createElement("li");
      item.textContent = question;
      return item;
    }),
  );
  activateButton.hidden = state.condition === "invalid";
}

function render() {
  const next = JSON.stringify(state);
  if (next !== shown) {
    shown = next;
    const focused = document.activeElement?.getAttribute("aria-label");
    list.replaceChildren(...(state?.servers ?? []).map(createServer));
    if (focused) list.querySelector(`[aria-label="${CSS.escape(focused)}"]`)?.focus();
    element("mcp-empty").hidden = !state || state.servers.length > 0;
    renderPending();
    renderStatus();
  }
  // Until the file is activated, a change would be refused.
  const ready = state?.condition === "current" && !busy;
  for (const button of list.querySelectorAll("button")) {
    button.disabled = "always" in button.dataset ? busy : !ready;
  }
  addButton.disabled = !ready || !form.hidden;
  activateButton.disabled = busy;
  form.querySelector("[type=submit]").disabled = busy;
}

// Asking the backend

async function refresh() {
  const before = actions;
  let next = null;
  let problem = "";
  try {
    next = await getMcpServers();
  } catch (error) {
    problem =
      error instanceof ApiError
        ? error.status === 409
          ? "This Nexus was started without a configuration file, so it has no MCP servers."
          : error.message
        : "The Nexus backend cannot be reached. Trying again every few seconds.";
  }
  if (busy || before !== actions) return;
  // A message about an action stays, but not one about a backend that answers again.
  if (problem || !state) {
    result.classList.remove("error");
    setText(result, problem);
  }
  state = next;
  render();
}

async function poll() {
  if (!document.hidden && !element("view-settings").hidden && !busy) await refresh();
  setTimeout(poll, POLL_INTERVAL_MS);
}

/** Do `work`, and return whether it succeeded. `done` is a text, or makes one from the state. */
async function act(work, done) {
  if (busy) return false;
  busy = true;
  actions += 1;
  result.classList.remove("error");
  setText(result, "Saving…");
  render();
  let failure = "";
  try {
    state = await work();
  } catch (error) {
    failure = describeFailure(error);
  }
  busy = false;
  if (failure) await refresh();
  result.classList.toggle("error", Boolean(failure));
  setText(result, failure || (typeof done === "function" ? done(state) : done));
  render();
  return !failure;
}

function enable(server) {
  const { file } = state;
  const { name, origin, api_key_env: variable } = server;
  const effect = variable
    ? `${variable} will be sent to ${origin}.`
    : `Nexus may contact ${origin}. No key is sent.`;
  const missing = variable && server.key !== "available" ? `\n\n${KEYS[server.key](variable)}.` : "";
  if (!confirm(`Enable “${name}”?\n\n${effect}${missing}`)) return;
  act(() => enableMcpServer(file, name, origin, variable), `${name} is enabled.`);
}

function disable({ name }) {
  act(
    () => disableMcpServer(name),
    ({ condition, enabling }) =>
      condition === "invalid" || enabling.some((entry) => entry.name === name)
        ? `${name} is disabled now, but the file could not be changed. Set enabled = false there, or a restart may enable it again.`
        : `${name} is disabled.`,
  );
}

async function remove({ name, api_key_env: variable }) {
  const { file } = state;
  const key = variable ? ` ${variable} stays in .env.` : "";
  if (!confirm(`Delete “${name}” and the permissions of its tools?${key}`)) return;
  if (await act(() => deleteMcpServer(file, name), `${name} was deleted.`)) {
    if (editing?.server?.name === name) closeForm();
    addButton.focus();
  }
}

activateButton.addEventListener("click", () => {
  const { file, unconfirmed } = state;
  const questions = listQuestions(state);
  const question = questions.length
    ? `Confirm these servers?\n\n${questions.join("\n\n")}`
    : "Use the MCP servers as they are in the file now?";
  if (!confirm(question)) return;
  const confirmed = Object.fromEntries(unconfirmed.map(({ name, association }) => [name, association]));
  act(() => activateMcpFile(file, confirmed), "The file is active.");
});

// The form

function readForm() {
  const auth = fields.auth.value;
  return {
    url: fields.url.value.trim(),
    auth,
    api_key_env: auth === "none" ? null : fields.api_key_env.value.trim(),
    connection_timeout: Number(fields.connection_timeout.value),
    request_timeout: Number(fields.request_timeout.value),
  };
}

function updateForm() {
  const needsKey = fields.auth.value !== "none";
  element("mcp-variable").hidden = !needsKey;
  element("mcp-variable-note").hidden = !needsKey;
  fields.api_key_env.required = needsKey;
  fields.api_key_env.disabled = !needsKey;
  const before = editing?.server;
  const entry = readForm();
  element("mcp-form-warning").hidden =
    !before || ["url", "auth", "api_key_env"].every((name) => entry[name] === before[name]);
}

function openForm(server) {
  editing = { server, file: state.file };
  setText(element("mcp-form-heading"), server ? `Edit ${server.name}` : "Add MCP server");
  const values = server ?? NEW_SERVER;
  fields.name.value = server?.name ?? "";
  fields.name.disabled = Boolean(server);
  element("mcp-name-note").hidden = Boolean(server);
  for (const name of ["url", "auth", "api_key_env", "connection_timeout", "request_timeout"]) {
    fields[name].value = values[name] ?? "";
  }
  form.hidden = false;
  updateForm();
  render();
  (server ? fields.url : fields.name).focus();
}

function closeForm() {
  editing = null;
  form.hidden = true;
  form.reset();
  render();
}

form.addEventListener("input", updateForm);
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy || !editing) return;
  const { server, file } = editing;
  const name = server?.name ?? fields.name.value.trim();
  const entry = readForm();
  const saved = await act(
    () => (server ? editMcpServer(file, name, entry) : addMcpServer(file, name, entry)),
    server ? `${name} was saved.` : `${name} was added. It is disabled until you enable it.`,
  );
  if (saved) {
    closeForm();
    addButton.focus();
  } else if (editing && state) {
    // The person has now been told, and sees the current servers. The next attempt is meant.
    editing.file = state.file;
    editing.server = server && (state.servers.find((other) => other.name === name) ?? server);
    updateForm();
  }
});
element("mcp-cancel").addEventListener("click", () => {
  closeForm();
  addButton.focus();
});
addButton.addEventListener("click", () => openForm(null));

poll();
