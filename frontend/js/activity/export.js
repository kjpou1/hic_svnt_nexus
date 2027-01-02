// Copies for the clipboard, and those of voice turns. Nothing here sends anything: only a click
// hands data to the clipboard, which keeps it for longer than Nexus does. Only an image that could
// not be copied can become a file, and only by another click.

import { ApiError } from "../shared/api.js";
import { clockTime, dateTime, duration, plural } from "./format.js";
import { STAGES, describeEvent, describeOutcome, describeReason, listStages, settingName, settingValue } from "./turn.js";

const FEEDBACK_MS = 2000;
const SVG = "http://www.w3.org/2000/svg";

// Text for people

const offset = (seconds) => `${seconds < 0 ? "-" : "+"}${Math.abs(seconds).toFixed(2)} s`.padStart(10);
const readable = (name) => name.replaceAll("_", " ");
/** What is one value, and so fits a column or a line. */
const measurements = (record) =>
  Object.entries(record).filter(([name]) => !["stages", "settings", "language_probabilities", "type"].includes(name));

/** Says that the texts of a turn are not the original ones. */
export const describeRemoved = (turn) =>
  `Secrets removed: ${turn.secrets_removed}. So this is not exactly what was said or answered`;

/** The complete turn as plain text, WITH what was said. */
export function turnAsText({ turn, events }) {
  const { record } = turn;
  const started = Date.parse(record.started_at);
  const offsets = new Map(record.stages.map((stage) => [stage.name, stage.offset_seconds]));
  const stages = listStages({ ...turn, running: false, stage: null }).flatMap(
    ({ name, label, outcome, seconds, lines }) => {
      const at = name === "wake" ? offset(0) : offsets.has(name) ? offset(offsets.get(name)) : "".padStart(10);
      const time = seconds === null ? "" : `, ${duration(seconds)}`;
      return [`${at}  ${label}: ${outcome}${time}`, ...lines.map((line) => `${" ".repeat(14)}${line}`)];
    },
  );
  const sections = [
    [
      `Voice turn ${record.turn_id}`,
      "This text contains what was said and answered.",
      "",
      `Device: ${record.device_id}`,
      `Started: ${dateTime(record.started_at)} (${record.started_at})`,
      `Result: ${describeOutcome(record)[0]}`,
      ...(record.failure
        ? [`Reason: ${STAGES[record.failed_stage] ?? "Before listening"}: ${describeReason(record)} (${record.failure})`]
        : []),
      ...(turn.secrets_removed ? [`${describeRemoved(turn)}.`] : []),
      ...(turn.shortened.length ? [`Cut because of its length: ${turn.shortened.join(", ")}`] : []),
    ],
    ["Stages, since the turn began", ...stages],
    [
      "Device events, since the turn began",
      ...(events.length
        ? events.map((event) => {
            const at = offset((Date.parse(event.at) - started) / 1000);
            return `${at}  ${clockTime(event.at)}  ${describeEvent(event)}`;
          })
        : ["None"]),
    ],
    ["Measurements", ...measurements(record).map(([name, value]) => `${readable(name)}: ${value ?? "—"}`)],
    [
      "Configuration",
      `fingerprint: ${turn.configuration ?? "—"}`,
      `start of Nexus: ${turn.start_id}`,
      ...Object.entries(turn.values).map(([name, value]) => `${settingName(name)}: ${settingValue(value)}`),
    ],
  ];
  return `${sections.map((lines) => lines.join("\n")).join("\n\n")}\n`;
}

// JSON for programs

/** Everything that Nexus has answered about the turn, WITH what was said. */
export const turnAsJson = (detail) =>
  `${JSON.stringify({ contains_conversation_text: true, ...detail }, null, 2)}\n`;

/** One turn in each line, without what was said. */
export const turnsAsJsonLines = (turns) =>
  turns.map((turn) => `${JSON.stringify({ contains_conversation_text: false, ...turn })}\n`).join("");

// CSV for tables, never with what was said: a record of a turn has no such text.

const TOP_LANGUAGES = 5;

function flattenLanguages(probabilities) {
  const top = Object.entries(probabilities?.top ?? {});
  return [
    ...Array.from({ length: TOP_LANGUAGES }, (_, i) => [
      [`top_language_${i + 1}`, top[i]?.[0]],
      [`top_language_${i + 1}_probability`, top[i]?.[1]],
    ]).flat(),
    ...Object.entries(probabilities?.configured ?? {}).map(([code, value]) => [
      `configured_language_${code}_probability`,
      value,
    ]),
  ];
}

function flatten({ record, configuration, values }) {
  const stages = new Map(record.stages.map((stage) => [stage.name, stage]));
  return Object.fromEntries([
    ...measurements(record),
    ...flattenLanguages(record.language_probabilities),
    ...Object.keys(STAGES).flatMap((name) => {
      const stage = stages.get(name);
      return [
        [`${name}_stage_outcome`, stage?.outcome ?? "not_reached"],
        [`${name}_stage_offset_seconds`, stage?.offset_seconds],
        [`${name}_stage_seconds`, stage?.seconds],
      ];
    }),
    ["configuration", configuration],
    ...Object.entries(values ?? {}).map(([name, value]) => [
      `setting_${name}`,
      Array.isArray(value) ? value.join(" ") : value,
    ]),
  ]);
}

function cell(value) {
  if (value === null || value === undefined) return "";
  let text = String(value);
  // A spreadsheet would run it. Names come from devices.
  if (typeof value === "string" && /^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

/** A line for each of `rows`. All have the same columns, also if only some rows have them. */
export function rowsAsCsv(rows) {
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return [columns, ...rows.map((row) => columns.map((name) => row[name]))]
    .map((row) => `${row.map(cell).join(",")}\n`)
    .join("");
}

export const turnsAsCsv = (turns) => rowsAsCsv(turns.map(flatten));

// Buttons

function createIcon(name) {
  const icon = document.createElementNS(SVG, "svg");
  icon.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG, "use");
  use.setAttribute("href", `#icon-${name}`);
  icon.append(use);
  return icon;
}

/** What was to be copied could not be put together. The browser has no part in it. */
export class PreparationError extends Error {}

async function prepare(made) {
  try {
    return await made;
  } catch (error) {
    if (error instanceof PreparationError) throw error;
    throw new PreparationError(error instanceof ApiError ? error.message : "Nexus did not answer.");
  }
}

/** Copy the text of `made`, or the text or image of its promise, and return its name. */
async function copy(made, type) {
  if (!(made instanceof Promise)) {
    await navigator.clipboard.writeText(made[0]);
    return made[1];
  }
  const prepared = prepare(made);
  const blob = prepared.then(([content]) => (content instanceof Blob ? content : new Blob([content], { type })));
  // Its error is reported below.
  blob.catch(() => {});
  try {
    // At once, with a promise: later, a browser no longer takes it for the result of the click.
    await navigator.clipboard.write([new ClipboardItem({ [type]: blob })]);
  } catch (error) {
    await prepared;
    throw error;
  }
  return (await prepared)[1];
}

/** Hand a file to the browser, which stores it or asks where. */
function download(blob, name) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  // Not at once: the browser may not have begun to read it.
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}

/**
 * Buttons that copy, and one place that says what happened. Each of `formats` has an icon,
 * a name, and `create`, which is called only by a click and returns the text and its name, or
 * a promise of them. One with a `type` other than text makes an image, and `getFileName` names the
 * file that is offered if the browser does not copy it.
 */
export function createCopyButtons(label, note, formats) {
  const root = document.createElement("div");
  root.className = "voice-export";
  root.setAttribute("role", "group");
  root.setAttribute("aria-label", label);
  const status = document.createElement("span");
  status.setAttribute("role", "status");
  let timer;
  const offer = document.createElement("button");
  offer.type = "button";
  offer.className = "quiet-button";
  offer.textContent = "Download image";
  offer.hidden = true;
  const buttons = formats.map(({ icon, name, create, type = "text/plain", getFileName }) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "icon-button";
    // Also its tooltip, see voice.css.
    button.setAttribute("aria-label", name);
    button.append(createIcon(icon));
    button.addEventListener("click", async () => {
      clearTimeout(timer);
      let failed = false;
      let made;
      offer.hidden = true;
      status.classList.remove("error");
      for (const each of buttons) each.disabled = true;
      try {
        made = create();
        if (made instanceof Promise) status.textContent = getFileName ? "Drawing…" : "Reading…";
        status.textContent = `Copied ${await copy(made, type)}`;
      } catch (error) {
        failed = true;
        const reason = error instanceof PreparationError ? error.message : "the browser did not allow it.";
        status.textContent = `Not copied: ${reason}`;
        if (getFileName && !(error instanceof PreparationError)) {
          const [blob, description] = await made;
          offer.onclick = () => {
            download(blob, getFileName());
            offer.hidden = true;
            status.classList.remove("error");
            status.textContent = `Download started ${description}`;
          };
          offer.hidden = false;
        }
      }
      for (const each of buttons) each.disabled = false;
      button.focus({ preventScroll: true });
      status.classList.toggle("error", failed);
      // With an offer, its reason stays too.
      if (!offer.hidden) return;
      timer = setTimeout(() => (status.textContent = ""), failed ? FEEDBACK_MS * 3 : FEEDBACK_MS);
    });
    return button;
  });
  const hint = document.createElement("span");
  hint.className = "note";
  hint.textContent = note;
  root.append(...buttons, status, offer, hint);
  return root;
}

export const createTurnExport = (detail) =>
  createCopyButtons("Copy this turn", "Text and JSON contain what was said. CSV does not.", [
    { icon: "text", name: "Copy as text, with what was said", create: () => [turnAsText(detail), "as text"] },
    { icon: "json", name: "Copy as JSON, with what was said", create: () => [turnAsJson(detail), "as JSON"] },
    { icon: "csv", name: "Copy measurements as CSV, without what was said", create: () => [turnsAsCsv([detail.turn]), "as CSV"] },
  ]);

/** `getList` returns the turns on the page, and how many match the filters. */
export function createListExport(getList) {
  const create = (format, name) => () => {
    const { turns, matching } = getList();
    const count = matching > turns.length ? `the latest ${turns.length} of ${matching} turns` : plural(turns.length, "turn");
    return [format(turns), `${count} as ${name}`];
  };
  return createCopyButtons("Copy the listed turns", "Copies the listed turns, without what was said.", [
    { icon: "json", name: "Copy the listed turns as JSONL, without what was said", create: create(turnsAsJsonLines, "JSONL") },
    { icon: "csv", name: "Copy the listed turns as CSV, without what was said", create: create(turnsAsCsv, "CSV") },
  ]);
}
