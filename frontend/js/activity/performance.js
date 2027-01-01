// Where the time of one request went. See timing.js for how it is calculated. Every value is
// written beside its bar, so no bar is needed to read it.

import { describe } from "../shared/dom.js";
import { PREPARATION, TOOL_OUTCOMES, TOOL_REASONS, describeStep } from "./calls.js";
import { duration, percent } from "./format.js";
import { words } from "./routes.js";
import { listCalls, measure } from "./timing.js";
import { createTurnLookup } from "./turn-lookup.js";

const PARTS = {
  listening: "Listening",
  stt: "Speech recognition",
  route: "Routing",
  skill: "Skill",
  preparation: PREPARATION,
  model: "Model calls",
  tool: "Tool calls",
  tts: "Speech synthesis",
  playback: "Playback",
  tone: "Failure tone",
  held: "Held by the client",
  other: "Other",
};
const MEANINGS = {
  "Whole turn": "From the wake word until everything has ended, with playback",
  "Response latency": "From the end of speech until the reply was handed over, not until it was heard",
  "Request in the harness": "From the claim of the conversation until everything was released",
  "First answer text": "From the start of the request until the first text of the answer arrived in Nexus, not until it was seen",
};
const BASIS = {
  measured: "Measured",
  calculated: "Calculated from the durations of the steps before it",
  approximate: "Approximate: the request begins slightly after its stage in the voice turn",
};

function create(tag, className, ...content) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...content);
  return element;
}

const note = (text) => create("p", "note", text);
const share = (part, whole) => `${Math.max(0, Math.min(100, (part / whole) * 100))}%`;
const describeShare = (part) => (part < 0.001 ? "< 0.1%" : percent(part));

function section(title, ...content) {
  return create("section", "", create("h3", "", title), ...content);
}

function createList(tag, className, ...items) {
  const list = create(tag, className, ...items);
  // Without markers, WebKit would not call it a list.
  list.role = "list";
  return list;
}

function createSummary({ summary }) {
  const list = create("dl", "timing-summary");
  for (const [name, seconds] of summary) {
    list.append(create("div", "", create("dt", "", name), create("dd", "", duration(seconds)), create("dd", "note", MEANINGS[name])));
  }
  return list;
}

function createTrack(start, seconds, whole) {
  const track = create("span", "track");
  if (start === null || seconds === null || !whole) return track;
  const bar = create("span", "bar");
  bar.style.left = share(start, whole);
  bar.style.width = share(seconds, whole);
  track.append(bar);
  return track;
}

/** Attempts at a busy model come one after another, and are folded into one row. */
function foldAttempts(items, rows) {
  const folded = [];
  let group = null;
  items.forEach(({ group: name }, index) => {
    if (!name) {
      group = null;
      folded.push(rows[index]);
      return;
    }
    if (group?.name !== name) {
      group = { name, list: createList("ol", "stages") };
      const details = create("details", "call-details", create("summary", "", name), group.list);
      folded.push(create("li", "", details));
    }
    group.list.append(rows[index]);
  });
  return folded;
}

/** On one scale, which ends with the longest. */
function createBars({ stages }) {
  const longest = Math.max(...stages.map(({ seconds }) => seconds ?? 0));
  const rows = stages.map(({ kind, label, seconds }) => {
    const row = create("li", "", create("span", "", label), create("span", "value", duration(seconds)), createTrack(0, seconds, longest));
    row.dataset.stage = kind;
    return row;
  });
  return section("Duration of each stage", stages.length ? createList("ul", "stages", ...foldAttempts(stages, rows)) : note("No stage is recorded."));
}

function createDistribution({ distribution: { parts, missing }, whole }) {
  const bar = create("div", "distribution");
  bar.setAttribute("aria-hidden", "true");
  const legend = createList("ul", "distribution-parts");
  for (const { kind, seconds } of parts) {
    const text = [duration(seconds), describeShare(seconds / whole)];
    const segment = create("span");
    segment.dataset.stage = kind;
    // Shares that are less than 1 together would not fill the bar.
    segment.style.flexGrow = (seconds / whole) * 1000;
    segment.title = [PARTS[kind], ...text].join(" · ");
    bar.append(segment);
    const row = create("li", "", create("span", "swatch"), create("span", "", PARTS[kind]), ...text.map((value) => create("span", "value", value)));
    row.dataset.stage = kind;
    legend.append(row);
  }
  const notes = [note("Each part without what is within it, so nothing is counted twice. Other is what no stage covers.")];
  if (missing.length) notes.push(note(`Not recorded, so its time is in the part around it: ${missing.join(", ")}.`));
  return section("Distribution of measured time", bar, legend, ...notes);
}

const describeMark = ({ label, mark, basis }) =>
  `The line in ${label} is the first answer text, ${duration(mark)} from the left${basis === "approximate" ? ", approximately" : ""}. It is when the text arrived in Nexus, not when it was seen or heard.`;

function createWaterfall({ rows, whole }) {
  const axis = create("div", "waterfall-axis", ...[0, whole / 2, whole].map((time) => create("span", "", time ? duration(time) : "0")));
  axis.setAttribute("aria-hidden", "true");
  const used = new Set();
  let marked = null;
  const items = rows.map(({ kind, label, start, seconds, basis, depth, mark }) => {
    let from = "position not recorded";
    if (start !== null) {
      used.add(basis);
      from = `from ${start ? duration(start) : "0 s"}${basis === "measured" ? "" : `, ${basis}`}`;
    }
    const name = create("span", "waterfall-name", create("span", "", label), create("small", "", from));
    const track = createTrack(start, seconds, whole);
    if (mark !== undefined && mark !== null && start !== null) {
      marked = { label, mark, basis };
      const marker = create("span", "marker");
      marker.style.left = share(mark, whole);
      track.append(marker);
    }
    const row = create("li", "", name, create("span", "value", duration(seconds)), track);
    Object.assign(row.dataset, { stage: kind, basis, depth });
    row.style.setProperty("--depth", depth);
    return row;
  });
  const legend = createList(
    "ul",
    "waterfall-legend",
    ...Object.keys(BASIS)
      .filter((basis) => used.has(basis))
      .map((basis) => {
        const item = create("li", "", create("span", "edge"), BASIS[basis]);
        item.dataset.basis = basis;
        return item;
      }),
  );
  return section(
    "Waterfall",
    axis,
    createList("ol", "stages waterfall", ...foldAttempts(rows, items)),
    ...(marked ? [note(describeMark(marked))] : []),
    note("How the start of each bar is known. All durations are measured."),
    legend,
  );
}

function facts(entries) {
  const list = create("dl", "facts");
  describe(list, entries);
  return list;
}

/** Apart from what Nexus has measured. They have no start, so they are no bars. */
function createReports(record) {
  const calls = listCalls(record);
  if (!calls.length) return [];
  const content = calls.flatMap(([owner, { reported_by_service: report }]) => {
    const title = create("h4", "", owner);
    if (!report) return [title, note("The service reported no times.")];
    const { timings } = report;
    return [
      title,
      facts([
        ["Report", report.verified ? "Verified" : "Not verified"],
        ["Model loading", duration(timings?.load_seconds)],
        ["Prompt processing", duration(timings?.prompt_seconds)],
        ["Generation", duration(timings?.generation_seconds)],
      ]),
    ];
  });
  const root = section("Reported by the service", note("Within the model calls above, and not measured by Nexus. When each began is not reported."), ...content);
  root.classList.add("reports");
  return [root];
}

function createClientTimes({ busy, held }) {
  const entries = [
    ...(held === null ? [] : [["Answer held by the client", duration(held)]]),
    ...(busy === null ? [] : [["Conversation free again after", duration(busy)]]),
  ];
  return entries.length ? [facts(entries)] : [];
}

/** They took no time that was measured, so they have no bar. */
function createNotStarted({ notStarted }) {
  if (!notStarted.length) return [];
  const entries = notStarted.map((step) => {
    const { outcome, reason } = step.call;
    return [describeStep(step), words(reason ? TOOL_REASONS : TOOL_OUTCOMES, reason ?? outcome)];
  });
  return [section("Tool calls that did not start", facts(entries))];
}

function draw(record, turn) {
  const timing = measure(record, turn);
  const content = [createSummary(timing), ...createClientTimes(timing), createBars(timing)];
  if (timing.rows) {
    const why = "The recorded parts are longer than the whole, so no distribution is drawn.";
    content.push(timing.distribution ? createDistribution(timing) : note(why), createWaterfall(timing));
  } else {
    const why = !timing.isConsistent
      ? "The recorded times do not fit together"
      : timing.whole === null
        ? "The whole duration is not recorded"
        : "Nothing took any measurable time";
    content.push(note(`${why}, so neither a distribution nor a waterfall is drawn.`));
  }
  return [...content, ...createNotStarted(timing), ...createReports(record)];
}

export function createPerformance(record) {
  if (record.kind === "refused_request") return note("This request was refused before it ran, so nothing was measured.");
  const chart = create("div", "performance", ...draw(record, null));
  const lookup = createTurnLookup(record, (turn) => chart.replaceChildren(...draw(record, turn)));
  return create("div", "performance", lookup, chart);
}
