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
const LANGUAGES = "voice.languages";
/** The settings of a voice: that of a language, or without one the default voice. */
const voicePaths = (language) => {
  const section = language ? `voice.tts.language_voices.${language}` : "voice.tts";
  return { voice: `${section}.reference_voice`, volume: `${section}.volume_db` };
};
const DEFAULT = voicePaths(null);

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
/** What depends on several settings in the panel of voices, as functions. */
let voiceUpdates = [];
let shape = "";

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const find = (path) => state?.settings.find((setting) => setting.path === path);
const activeValue = (path) => find(path)?.active;
/** What is on the page: the draft, or else what is saved. */
const current = (path) => (drafts.has(path) ? drafts.get(path) : (find(path)?.saved ?? null));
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

/** Volumes belong to recordings, so another voice starts with its own loudness. */
function chooseVoice({ voice, volume }, name) {
  const saved = find(volume).saved;
  const isSaved = same(name, find(voice).saved);
  // Without a voice, there is nothing left to be louder.
  edit(volume, isSaved || name === null || saved === null ? saved : 0);
  rows.get(volume).show(current(volume));
  edit(voice, name);
  // The first edit has shown the saved one again.
  rows.get(voice).show(name);
}

function voiceControl(setting, language) {
  const select = document.createElement("select");
  const paths = voicePaths(language);
  select.addEventListener("change", () => chooseVoice(paths, select.value || null));
  let offered = "";
  const show = (value) => {
    const wanted = JSON.stringify([voices, voices.includes(value) ? null : value]);
    if (wanted !== offered) {
      offered = wanted;
      const options = [];
      if (language) options.push(new Option("Default voice", ""));
      if (value !== null && !voices.includes(value)) {
        // It can be kept, but its files are not known here.
        const other = new Option(value, value);
        other.disabled = true;
        options.push(other);
      }
      // Names of recordings begin with their language, such as "it-IT-alice".
      const fits = (name) => language && name.toLowerCase().split("-")[0] === language;
      const group = (title, names) => {
        if (!names.length) return;
        const part = document.createElement("optgroup");
        part.label = title;
        part.append(...names.map((name) => new Option(name, name)));
        options.push(part);
      };
      if (language) {
        group(`${languageOf(language)} voices`, voices.filter(fits));
        group("Other voices", voices.filter((name) => !fits(name)));
      } else options.push(...voices.map((name) => new Option(name, name)));
      select.replaceChildren(...options);
    }
    select.value = value ?? "";
  };
  return [select, show];
}

function switchControl(setting) {
  const box = document.createElement("input");
  box.type = "checkbox";
  box.addEventListener("change", () => edit(setting.path, box.checked));
  return [box, (value) => (box.checked = Boolean(value))];
}

function createControl(setting) {
  if (setting.limits.type === "boolean") return switchControl(setting);
  return setting.limits.type === "string" ? textControl(setting) : numberControl(setting);
}

// Hearing a voice

/** Created by the first click, because browsers allow sound only then. */
let speaker = null;
let playing = null;

async function play(language, error) {
  const own = language !== null && current(voicePaths(language).voice) !== null;
  const { voice, volume } = own ? voicePaths(language) : DEFAULT;
  const field = rows.get(volume).root.querySelector("input");
  if (field && !field.reportValidity()) return;
  speaker ??= new AudioContext();
  speaker.resume();
  playing?.stop();
  playing = null;
  const wanted = { language, volume_db: current(volume) ?? 0 };
  if (!own) wanted.use_default = true;
  if (drafts.has(voice)) wanted.reference_voice = drafts.get(voice);
  setText(error, "");
  try {
    const audio = await speaker.decodeAudioData(await previewVoice(wanted));
    playing?.stop();
    playing = speaker.createBufferSource();
    playing.buffer = audio;
    playing.connect(speaker.destination);
    playing.start();
  } catch (failure) {
    setText(error, failure instanceof ApiError ? failure.message : "The voice could not be played.");
  }
}

function createPlayButton(language, error) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "quiet-button";
  button.textContent = "Play";
  button.setAttribute("aria-label", `Play: ${language ? languageOf(language) : "default voice"}`);
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = "Wait…";
    await play(language, error);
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
  const label = document.createElement(setting.editable ? "label" : "span");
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
    label.htmlFor = id;
    control.setAttribute("aria-describedby", notes.id);
    value.append(control, unitOf(path));
  }
  root.append(label, value, notes);
  rows.set(path, { root, show, states, error });
  return root;
}

const make = (tag, className, text = "") => {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
};

/** One line: a language and whether it is on, its voice, the volume, and Play. */
function createVoiceRow(language, languages) {
  const paths = voicePaths(language);
  const row = make("div", "voice-row");
  const notes = make("div", "setting-notes");
  let box = null;
  if (language) {
    const label = make("label", "setting-label voice-language");
    box = document.createElement("input");
    box.type = "checkbox";
    box.disabled = !languages.editable || !languages.limits.choices.includes(language);
    box.addEventListener("change", () => {
      const chosen = new Set(current(LANGUAGES));
      if (box.checked) chosen.add(language);
      else chosen.delete(language);
      // Always in the same order, so that turning one off and on again is no change.
      const order = [...new Set([...(languages.saved ?? []), ...languages.limits.choices])];
      edit(LANGUAGES, order.filter((code) => chosen.has(code)));
    });
    label.append(box, languageOf(language));
    row.append(label);
  } else row.append(make("span", "setting-label voice-language", "Default voice"));

  const parts = [paths.voice, paths.volume].map((path) => {
    const setting = find(path);
    const root = make("div", "setting-value");
    root.dataset.path = path;
    if (!setting) return root; // Speech synthesis is not configured.
    let show = (value) => setText(root, describeValue(path, value));
    if (setting.editable) {
      let control;
      [control, show] = path === paths.voice ? voiceControl(setting, language) : numberControl(setting);
      control.setAttribute("aria-label", labelOf(path));
      root.append(control, unitOf(path));
    }
    const states = make("p", "setting-state");
    const error = make("p", "error");
    error.setAttribute("role", "alert");
    notes.append(states, error);
    rows.set(path, { root, show, states, error, title: path === paths.voice ? "Voice" : "Volume" });
    return root;
  });
  row.append(...parts);
  if (find(paths.voice)) {
    const error = make("p", "error");
    error.setAttribute("role", "alert");
    notes.append(error);
    row.append(createPlayButton(language, error));
  }
  row.append(notes);
  voiceUpdates.push(() => {
    if (!language) return;
    box.checked = Boolean(current(LANGUAGES)?.includes(language));
    row.toggleAttribute("data-off", !box.checked);
    const shared = current(paths.voice) === null;
    parts[1].toggleAttribute("data-unused", shared);
    const fallback = parts[0].querySelector('option[value=""]');
    if (fallback) setText(fallback, `Default voice (${current(DEFAULT.voice)})`);
  });
  return row;
}

function createVoices() {
  const languages = find(LANGUAGES);
  const root = make("div", "voices");
  root.dataset.path = LANGUAGES;
  root.setAttribute("role", "group");
  root.setAttribute("aria-label", "Languages and voices");
  const configured = state.settings.flatMap(({ path }) => languageVoice(path)?.[0] ?? []);
  const states = make("p", "setting-state");
  const error = make("p", "error");
  error.setAttribute("role", "alert");
  const notes = make("div", "setting-notes");
  notes.append(states, error);
  // The languages have no control of their own: their boxes are in the rows.
  rows.set(LANGUAGES, { root, show: () => {}, states, error, title: "Languages" });
  root.append(
    make("p", "note", "Turn on the languages you speak with the Donkey, and choose who answers in each. It stays quiet for all others. Play lets you hear a voice before you save it."),
    ...[...new Set([...languages.limits.choices, ...configured])].map((code) => createVoiceRow(code, languages)),
  );
  if (find(DEFAULT.voice)) root.append(createVoiceRow(null, languages));
  root.append(
    notes,
    make("p", "note", "Volume: 0 leaves a voice as it is, and 6 is clearly louder. A voice that is loud already gets distorted. Another voice starts at 0. Save and Reload uses it from the next answer on."),
    make("p", "note", "To add a voice, put a recording and its exact words into assets/voice-references, such as it-IT-anna.wav and it-IT-anna.txt. It then appears here."),
  );
  return root;
}

const isInVoices = (path) =>
  path === LANGUAGES || Object.values(DEFAULT).includes(path) || Boolean(languageVoice(path));

function build() {
  rows = new Map();
  voiceUpdates = [];
  form.replaceChildren(
    ...GROUPS.map(([group, title]) => {
      const settings = state.settings.filter((setting) =>
        isInVoices(setting.path) ? group === "voices" : setting.group === group,
      );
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
      if (group === "voices") {
        content.append(createVoices());
        return section;
      }
      let part = "";
      for (const setting of settings) {
        const name = sectionOf(setting.path, activeValue);
        if (name !== part && name) content.append(make("h3", "", name));
        part = name;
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
  const next = state.settings
    .map(({ path, editable }) => `${path}${editable ? "*" : ""}${sectionOf(path, activeValue)}`)
    .join("\n");
  const rebuilt = next !== shape;
  if (rebuilt) {
    shape = next;
    build();
  }
  for (const setting of state.settings) {
    const row = rows.get(setting.path);
    // A draft is already in its control, unless that is new.
    if (!drafts.has(setting.path)) row.show(setting.editable ? setting.saved : setting.active);
    else if (rebuilt) row.show(drafts.get(setting.path));
    const text = describeState(setting);
    setText(row.states, text && row.title ? `${row.title}: ${text}` : text);
    row.root.toggleAttribute("data-draft", drafts.has(setting.path));
    row.root.toggleAttribute("data-differs", setting.differs);
  }
  for (const update of voiceUpdates) update();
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
