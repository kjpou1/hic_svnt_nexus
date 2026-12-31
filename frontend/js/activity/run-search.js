// The search for one run, which narrows the requests and the stored voice turns alike.

import { setText } from "../shared/dom.js";

const DELAY_MS = 250;
const input = document.getElementById("activity-run");
const hint = document.getElementById("activity-run-hint");
const listeners = [];
let wanted = "";
let timer;

/** The identifier, or how it begins; "" while nobody looks for one. */
export const wantedRun = () => wanted;
export const onRunChange = (listener) => listeners.push(listener);

/** Also take it out of what was copied around it, and as other tools write it, with hyphens. */
function readRun(text) {
  const compact = text.toLowerCase().replaceAll("-", "").trim();
  return compact.match(/\b[0-9a-f]{32}\b/)?.[0] ?? compact;
}

function update() {
  clearTimeout(timer);
  const run = readRun(input.value);
  const usable = /^[0-9a-f]{0,32}$/.test(run);
  input.setAttribute("aria-invalid", String(!usable));
  setText(
    hint,
    !usable
      ? "This is no run ID. It has up to 32 characters, only 0–9 and a–f."
      : run
        ? "Looks through all stored requests and voice turns, whatever the filters below."
        : "",
  );
  const next = usable ? run : "";
  if (next === wanted) return;
  wanted = next;
  for (const listener of listeners) listener();
}

export function setRun(run) {
  input.value = run;
  update();
}

input.addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(update, DELAY_MS);
});
input.addEventListener("change", update);
