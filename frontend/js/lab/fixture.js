// Keeping a call of a tool as a file. Nexus makes the file from what it received, and writes it only after the
// person has seen exactly this content.

import { previewFixture, saveFixture } from "../shared/api.js";
import { setText } from "../shared/dom.js";

const element = (id) => document.getElementById(id);
const nameField = element("lab-fixture-name");
const showButton = element("lab-fixture-show");
const saveButton = element("lab-fixture-save");
const result = element("lab-fixture-result");

const REFUSALS = {
  call_not_kept: "Nexus keeps only the last call, and none after a restart. Make the call again to save it.",
  name_form: "Use small letters and digits, with single hyphens between them.",
  fixture_changed: "The file would now be another one. Press Show the file, and read it again.",
  secret_in_definition: "The description of the tool contains something like a key, so this call cannot be kept.",
  not_writable: "The file could not be written. Nothing was saved.",
};

/** The run that is on the page, and what was shown of it: `{ name, checksum }`. */
let shown = null;
let seen = null;
let busy = false;

const callOf = (run) => run?.events.find(({ type }) => type === "call_kept")?.call;

export function renderFixture(run) {
  const call = callOf(run);
  element("lab-fixture").hidden = !call;
  if (run === shown) return;
  shown = run;
  setText(result, "");
  forget();
  if (call) nameField.value = suggestName(run.events[0].settings.tool);
}

const suggestName = (tool) =>
  tool
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 50)
    .replace(/-$/, "");

function forget() {
  seen = null;
  element("lab-fixture-file").hidden = true;
  setText(element("lab-fixture-content"), "");
}

/** Do `work` for the call on the page. Its answer counts only if this call is still there. */
async function attempt(work, done) {
  if (busy) return;
  busy = true;
  showButton.disabled = saveButton.disabled = true;
  const run = shown;
  const name = nameField.value;
  setText(result, "");
  try {
    const answer = await work(callOf(run), name);
    if (run === shown && name === nameField.value) done(answer, name);
  } catch (error) {
    if (run === shown) {
      forget();
      setText(result, REFUSALS[error.detail?.code] ?? "Nexus did not answer. Look into the folder before you save again.");
    }
  }
  busy = false;
  showButton.disabled = saveButton.disabled = false;
}

nameField.addEventListener("input", forget);
showButton.addEventListener("click", () =>
  attempt(previewFixture, ({ path, content, checksum, secrets_removed: removed }, name) => {
    seen = { name, checksum };
    const secrets = removed === 1 ? "1 key was removed" : `${removed || "No"} keys were removed`;
    setText(element("lab-fixture-about"), `${path}, ${content.length.toLocaleString()} characters. ${secrets}.`);
    setText(element("lab-fixture-content"), content);
    element("lab-fixture-file").hidden = false;
  }),
);
saveButton.addEventListener("click", () => {
  if (!seen) return;
  const { checksum } = seen;
  attempt(
    (call, name) => saveFixture(call, name, checksum),
    ({ path }) => {
      forget();
      setText(result, `Saved as ${path}.`);
    },
  );
});
