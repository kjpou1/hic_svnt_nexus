import { ApiError, getSettings, getVoices, previewVoice, reloadSettings, saveSettings } from "../shared/api.js";
import { setStatus, setText } from "../shared/dom.js";
import { diagnosticsPanel, refreshDiagnostics } from "./diagnostics.js";
import {
  GROUPS,
  describeReason,
  describeValue,
  explanationOf,
  labelOf,
  languageOf,
  languageVoice,
  nameOf,
  sectionOf,
  unitOf,
} from "./labels.js";

const POLL_INTERVAL_MS = 2000;
const VOICE = "voice.tts.reference_voice";

const element = (id) => document.getElementById(id);
const form = element("settings-form");
const result = element("settings-result");
const buttons = {
  discard: element("settings-discard"),
  save: element("settings-save"),
  saveAndReload: element("settings-save-reload"),
  reload: element("settings-reload"),
};

/** As last reported by the backend; `null` while unknown. */
let state = null;
/** Why there is no state, as a text. */
let unavailable = "Loading the settings…";
let voices = [];
/** What was edited and not saved, by path. `null` means that the default applies. */
const drafts = new Map();
/**
 * The file on which the drafts are based. It is what a save sends, and not the latest one:
 * otherwise a change that somebody made meanwhile would be replaced without being noticed.
 */
let draftedOn = null;
let busy = false;
/** Counts actions, so that an older answer of the poll cannot replace a newer one. */
let actions = 0;
/** The parts of each setting that change, by path. */
let rows = new Map();
let shape = "";

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const find = (path) => state?.settings.find((setting) => setting.path === path);
const activeValue = (path) => find(path)?.active;
const fullName = (path) => nameOf(path, activeValue);

// Editing

function edit(path, value) {
  if (drafts.size === 0) draftedOn = state.file;
  if (same(value, find(path).saved)) drafts.delete(path);
  else drafts.set(path, value);
  // Of all, because a rule may concern several.
  for (const { error } of rows.values()) error.textContent = "";
  setText(result, "");
  render();
}

/** Each returns the control, and how to show a value in it. */
function numberControl(setting) {
  const input = document.createElement("input");
  input.type = "number";
  input.step = setting.limits.type === "integer" ? "1" : "any";
  input.min = setting.limits.minimum ?? setting.limits.above ?? "";
  input.max = setting.limits.maximum ?? "";
  input.required = setting.required;
  if (setting.default !== null) input.placeholder = `${setting.default}`;
  input.addEventListener("input", () => {
    // What is no number has no value, and is refused by the browser when saving.
    edit(setting.path, Number.isNaN(input.valueAsNumber) ? null : input.valueAsNumber);
  });
  return [input, (value) => (input.value = value ?? "")];
}

function textControl(setting) {
  const input = document.createElement("input");
  input.type = "url";
  input.required = setting.required;
  input.addEventListener("input", () => edit(setting.path, input.value.trim()));
  return [input, (value) => (input.value = value ?? "")];
}

function voiceControl(setting) {
  const select = document.createElement("select");
  select.addEventListener("change", () => edit(setting.path, select.value));
  return [
    select,
    (value) => {
      const names = voices.includes(value) || value === null ? voices : [value, ...voices];
      if (names.join("\n") !== [...select.options].map((option) => option.value).join("\n")) {
        select.replaceChildren(...names.map((name) => new Option(name, name)));
        // It can be kept, but its files are not known here.
        for (const option of select.options) option.disabled = !voices.includes(option.value);
      }
      select.value = value ?? "";
    },
  ];
}

function languagesControl(setting) {
  const group = document.createElement("div");
  group.className = "settings-choices";
  group.setAttribute("role", "group");
  const boxes = setting.limits.choices.map((code) => {
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = code;
    label.append(box, languageOf(code));
    group.append(label);
    return box;
  });
  group.addEventListener("change", () => {
    edit(setting.path, boxes.filter(({ checked }) => checked).map(({ value }) => value));
  });
  return [group, (value) => boxes.forEach((box) => (box.checked = value?.includes(box.value)))];
}

function switchControl(setting) {
  const box = document.createElement("input");
  box.type = "checkbox";
  box.addEventListener("change", () => edit(setting.path, box.checked));
  return [box, (value) => (box.checked = Boolean(value))];
}

function createControl(setting) {
  if (setting.path === VOICE) return voiceControl(setting);
  if (setting.limits.type === "array") return languagesControl(setting);
  if (setting.limits.type === "boolean") return switchControl(setting);
  return setting.limits.type === "string" ? textControl(setting) : numberControl(setting);
}

// Hearing a voice

/** Created by the first click, because browsers allow sound only then. */
let speaker = null;
let playing = null;

async function play(path, control, error) {
  if (!control.reportValidity()) return;
  speaker ??= new AudioContext();
  speaker.resume();
  playing?.stop();
  playing = null;
  const [language = null] = languageVoice(path) ?? [];
  const voice = { language, volume_db: control.value === "" ? 0 : control.valueAsNumber };
  if (language === null && drafts.has(VOICE)) voice.reference_voice = drafts.get(VOICE);
  setText(error, "");
  try {
    const audio = await speaker.decodeAudioData(await previewVoice(voice));
    playing?.stop();
    playing = speaker.createBufferSource();
    playing.buffer = audio;
    playing.connect(speaker.destination);
    playing.start();
  } catch (failure) {
    setText(error, failure instanceof ApiError ? failure.message : "The voice could not be played.");
  }
}

function createPlayButton(path, control, error) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "quiet-button";
  button.textContent = "Play";
  button.setAttribute("aria-label", `Play: ${labelOf(path)}`);
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = "Wait…";
    await play(path, control, error);
    button.disabled = false;
    button.textContent = "Play";
  });
  return button;
}

// Showing

function createRow(setting) {
  const { path } = setting;
  const root = document.createElement("div");
  root.className = "setting";
  root.dataset.path = path;
  const id = `setting-${path.replaceAll(".", "-")}`;
  const label = document.createElement(setting.editable && path !== "voice.languages" ? "label" : "span");
  label.className = "setting-label";
  label.id = `${id}-label`;
  label.textContent = labelOf(path);
  const value = document.createElement("div");
  value.className = "setting-value";
  const notes = document.createElement("div");
  notes.className = "setting-notes";
  notes.id = `${id}-notes`;
  const explanation = document.createElement("p");
  explanation.className = "note";
  explanation.textContent = explanationOf(path);
  const states = document.createElement("p");
  states.className = "setting-state";
  const error = document.createElement("p");
  error.className = "error";
  error.setAttribute("role", "alert");
  notes.append(states, explanation, error);

  let show = (shown) => setText(value, describeValue(path, shown));
  if (setting.editable) {
    let control;
    [control, show] = createControl(setting);
    control.id = id;
    if (label.tagName === "LABEL") label.htmlFor = id;
    else control.setAttribute("aria-labelledby", label.id);
    control.setAttribute("aria-describedby", notes.id);
    value.append(control, unitOf(path));
    if (path.endsWith(".volume_db")) value.append(createPlayButton(path, control, error));
  }
  root.append(label, value, notes);
  rows.set(path, { root, show, states, error });
  return root;
}

function build() {
  rows = new Map();
  form.replaceChildren(
    ...GROUPS.map(([group, title]) => {
      const settings = state.settings.filter((setting) => setting.group === group);
      // What cannot be edited is folded, so that the rest is found at once.
      const isEditable = settings.some(({ editable }) => editable);
      const section = document.createElement("section");
      section.className = "panel settings-group";
      const content = document.createElement(isEditable ? "div" : "details");
      const heading = document.createElement("h2");
      heading.id = `settings-group-${group}`;
      heading.textContent = title;
      section.setAttribute("aria-labelledby", heading.id);
      const caption = isEditable ? heading : document.createElement("summary");
      if (!isEditable) caption.append(heading);
      content.append(caption);
      section.append(content);
      if (settings.length === 0) {
        const note = document.createElement("p");
        note.className = "note";
        note.textContent = "Not configured.";
        content.append(note);
      } else if (!isEditable) {
        const note = document.createElement("p");
        note.className = "note";
        note.textContent = "Shown only. For now, these are changed in the configuration file.";
        content.append(note);
      }
      let current = "";
      for (const setting of settings) {
        const name = sectionOf(setting.path, activeValue);
        if (name !== current && name) {
          const part = document.createElement("h3");
          part.textContent = name;
          content.append(part);
        }
        current = name;
        content.append(createRow(setting));
      }
      // Its state is no setting, and is the same element after every rebuild.
      if (group === "diagnostics") content.append(diagnosticsPanel);
      return section;
    }),
  );
}

function describeState(setting) {
  const { path, active, saved, override, differs, applies } = setting;
  const texts = [];
  if (drafts.has(path)) {
    const draft = drafts.get(path);
    texts.push("Not saved");
    if (draft === null && setting.default !== null) {
      texts.push(`the default ${describeValue(path, setting.default)} would apply`);
    }
    texts.push(`saved: ${describeValue(path, saved)}`);
  }
  if (override) {
    texts.push(`Set by ${override.name} (${override.source === "option" ? "start option" : override.source}), which wins over the file`);
    if (!same(saved, active)) texts.push(`in the file: ${describeValue(path, saved)}`);
  } else if (differs) {
    // The control shows the saved value, or the draft.
    if (!setting.editable) texts.push(`Saved: ${describeValue(path, saved)}`);
    texts.push(`Still active: ${describeValue(path, active)}`);
    texts.push(applies === "reload" ? "applies after Reload" : "needs a restart");
  }
  return texts.join(" · ");
}

function renderRows() {
  // Rows are kept as long as possible, so that nobody loses the focus while typing.
  const current = state.settings
    .map(({ path, editable }) => `${path}${editable ? "*" : ""}${sectionOf(path, activeValue)}`)
    .join("\n");
  const rebuilt = current !== shape;
  if (rebuilt) {
    shape = current;
    build();
  }
  for (const setting of state.settings) {
    const row = rows.get(setting.path);
    // A draft is already in its control, unless that is new.
    if (!drafts.has(setting.path)) row.show(setting.editable ? setting.saved : setting.active);
    else if (rebuilt) row.show(drafts.get(setting.path));
    setText(row.states, describeState(setting));
    row.root.toggleAttribute("data-draft", drafts.has(setting.path));
    row.root.toggleAttribute("data-differs", setting.differs);
  }
}

function listDifferences(id, applies, text) {
  const differing = state?.settings.filter((s) => s.differs && s.applies === applies) ?? [];
  const notice = element(id);
  notice.hidden = differing.length === 0;
  setText(notice, differing.length ? `${text} ${differing.map((s) => fullName(s.path)).join(", ")}.` : "");
  return differing.length > 0;
}

function render() {
  const canReload = listDifferences("settings-reloadable", "reload", "Saved, but not active yet. Press Reload to use:");
  listDifferences("settings-restart", "restart", "Saved, but active only after you restart Nexus:");
  element("settings-voice-active").hidden = !state?.voice_still_active;
  const problem = state?.problem;
  element("settings-problem").hidden = !problem;
  setText(
    element("settings-problem"),
    problem ? `Nexus cannot use the saved configuration, and keeps the active one: ${problem}.` : "",
  );
  form.hidden = !state;
  element("settings-unavailable").hidden = Boolean(state);
  setText(element("settings-unavailable"), unavailable);

  const count = drafts.size;
  const status = element("settings-status");
  if (!state) setStatus(status, "Unknown", "pending");
  else if (count) setStatus(status, count === 1 ? "1 unsaved change" : `${count} unsaved changes`, "pending");
  else if (problem) setStatus(status, "File not usable", "bad");
  else if (canReload) setStatus(status, "Reload available", "pending");
  else if (state.settings.some(({ differs }) => differs)) setStatus(status, "Restart required", "pending");
  else setStatus(status, "Saved and active", "good");
  element("settings-unsaved").hidden = count === 0;
  element("settings-elsewhere").hidden = !(count && state && state.file !== draftedOn);
  setText(element("settings-revision"), state ? `Voice settings revision ${state.revision}` : "");

  const ready = Boolean(state?.file) && !busy;
  const canSave = ready && count > 0 && [...drafts.keys()].every((path) => find(path)?.editable);
  buttons.discard.disabled = !count || busy;
  buttons.save.disabled = !canSave;
  buttons.saveAndReload.disabled =
    !canSave || ![...drafts.keys()].some((path) => find(path)?.applies === "reload");
  buttons.reload.disabled = !ready || !canReload || Boolean(problem);
  if (state) renderRows();
  // Also told in the Lab, whose experiments use the active ones.
  setText(
    element("lab-settings-state"),
    !state ? "" : canReload ? `Uses revision ${state.revision}. Saved changes are waiting for a reload.` : `Uses revision ${state.revision}.`,
  );
}

// Asking the backend

function accept(next) {
  state = next;
  for (const [path, value] of drafts) {
    const setting = find(path);
    // Saved meanwhile by somebody else, or no longer possible. While the file is broken,
    // nothing can be edited, but the draft may be needed again.
    const impossible = !setting || Boolean(setting.override);
    if (impossible || (setting.editable && same(setting.saved, value))) drafts.delete(path);
  }
  render();
}

function explainFailure(error) {
  if (!(error instanceof ApiError)) return "The Nexus backend cannot be reached. Trying again every few seconds.";
  if (error.status === 409) return "This Nexus was started without a configuration file.";
  return error.message;
}

/** Drafts are kept, for the case that Nexus is only being restarted. */
function showUnavailable(reason) {
  state = null;
  unavailable = reason;
  render();
}

/** Return whether the state is now the latest one. */
async function refresh() {
  const before = actions;
  let next, names;
  try {
    [next, names] = await Promise.all([getSettings(), getVoices()]);
  } catch (error) {
    if (busy || before !== actions) return false;
    showUnavailable(explainFailure(error));
    return false;
  }
  if (busy || before !== actions) return false;
  try {
    voices = names;
    accept(next);
  } catch (error) {
    // Nexus has answered, so this is a defect here, or a script of another version.
    console.error(error);
    showUnavailable("Nexus answered, but this page cannot show the settings. Reload the page without its cache (Shift+Reload).");
    return false;
  }
  refreshDiagnostics();
  return true;
}

const isShown = () =>
  !document.hidden && ["view-settings", "view-lab"].some((id) => !element(id).hidden);

async function poll() {
  if (isShown() && !busy) await refresh();
  setTimeout(poll, POLL_INTERVAL_MS);
}

function showProblems(error, sent) {
  if (!(error instanceof ApiError)) {
    // The connection may have been lost before or after the file was written.
    return "Nexus did not answer. Whether anything was saved or activated is not known; the page shows it as soon as Nexus answers.";
  }
  if (error.detail?.code === "file_changed") {
    return sent
      ? "Nothing was saved, because the file has changed since you began to edit. The values saved now are shown beside yours. Press Save again to replace them, or Discard to keep them."
      : "Nothing was done, because the file has changed meanwhile. Check the values, and try again.";
  }
  const general = [];
  for (const { path, reason } of error.detail?.problems ?? []) {
    // A rule between several settings belongs to all of them, under their names on the page.
    const involved = [...rows.keys()].filter(
      (known) => known.startsWith(`${path}.`) && reason.split(/\W+/).includes(known.split(".").at(-1)),
    );
    if (path && involved.length) {
      const text = involved.reduce(
        (result, known) =>
          result.replace(new RegExp(`\\b${known.split(".").at(-1)}\\b`), `“${labelOf(known)}”`),
        reason,
      );
      for (const known of involved) setText(rows.get(known).error, text);
      general.push(text);
      continue;
    }
    // The problem of one language belongs to the list of them.
    const owner = [...rows.keys()].find((known) => path === known || path.startsWith(`${known}.`));
    const text = describeReason(reason, find(owner)?.limits);
    if (owner) setText(rows.get(owner).error, text);
    general.push(owner ? `${fullName(owner)}: ${text}` : text);
  }
  const effect = sent ? "Nothing was saved." : "Not reloaded, and the active settings stay.";
  return `${effect} ${general.length ? general.join(". ") : error.message}`;
}

/** `before` is the revision that was active until now. */
function describeResult({ saved, activated, problem, state: next }, before) {
  const waits = next.settings.some(({ differs, applies }) => differs && applies === "restart");
  const parts = [];
  if (saved) parts.push("Saved.");
  if (activated) {
    parts.push(
      next.revision === before ? "Active now." : `Active from the next voice turn, as revision ${next.revision}.`,
    );
  }
  if (problem) parts.push(`Not activated, and the previous settings stay active: ${problem}`);
  if (waits && (saved || activated)) parts.push("Some settings need a restart.");
  return parts.join(" ") || "Nothing had to be activated.";
}

/** `sent` are the drafts that are being saved. */
async function act(work, sent = null) {
  if (busy) return;
  if (sent && !form.reportValidity()) return;
  busy = true;
  actions += 1;
  for (const { error } of rows.values()) error.textContent = "";
  result.classList.remove("error");
  setText(result, sent ? "Saving…" : "Reloading…");
  render();
  let text;
  let failed = false;
  let changed = false;
  try {
    const answer = await work();
    const before = state?.revision;
    // Only what was sent: somebody may have gone on typing.
    for (const [path, value] of sent ?? []) if (same(drafts.get(path), value)) drafts.delete(path);
    // A reload says nothing about the drafts, so they stay based on what they were.
    if (sent) draftedOn = answer.state.file;
    state = answer.state;
    text = describeResult(answer, before);
    refreshDiagnostics();
    failed = Boolean(answer.problem);
  } catch (error) {
    text = showProblems(error, sent);
    failed = true;
    changed = error.detail?.code === "file_changed";
  }
  busy = false;
  actions += 1;
  render();
  setText(result, text);
  result.classList.toggle("error", failed);
  if (sent) [...rows.values()].find(({ error }) => error.textContent)?.root.scrollIntoView({ block: "center" });
  if (changed || text.startsWith("Nexus did not")) {
    // Only now are the other values on the page, so another save replaces them knowingly.
    if ((await refresh()) && changed && sent) {
      draftedOn = state.file;
      render();
    }
  }
}

function save(reload) {
  const sent = [...drafts];
  act(() => saveSettings(draftedOn, Object.fromEntries(sent), reload), sent);
}

buttons.save.addEventListener("click", () => save(false));
buttons.saveAndReload.addEventListener("click", () => save(true));
buttons.reload.addEventListener("click", () => act(() => reloadSettings(state.file)));
buttons.discard.addEventListener("click", () => {
  drafts.clear();
  for (const { error } of rows.values()) error.textContent = "";
  // Also what is no number, which looks empty to the page.
  form.reset();
  render();
  result.classList.remove("error");
  setText(result, "Unsaved changes were discarded.");
});
// Enter must not save by accident.
form.addEventListener("submit", (event) => event.preventDefault());
addEventListener("hashchange", () => isShown() && !busy && refresh());
document.addEventListener("visibilitychange", () => isShown() && !busy && refresh());
// Another page of Nexus keeps the draft, but closing or reloading would lose it.
addEventListener("beforeunload", (event) => {
  if (drafts.size) event.preventDefault();
});

render();
poll();
