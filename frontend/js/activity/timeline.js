import { clockTime, duration, keyOf, outcomeOf, plural, shortId } from "./format.js";

const element = (id) => document.getElementById(id);
const plot = element("activity-timeline");
const axis = element("timeline-axis");
const lanes = element("timeline-lanes");
const tip = element("timeline-tip");
const older = element("timeline-older");
const newer = element("timeline-newer");

const startOf = (record) => Date.parse(record.started_at) / 1000;
const secondsOf = (record) => record.measured_by_nexus?.seconds ?? 0;

/** Put overlapping requests into different lanes, and others into the first free one. */
function arrange(records) {
  const ends = [];
  return [...records]
    .sort((a, b) => startOf(a) - startOf(b))
    .map((record) => {
      const start = startOf(record);
      let lane = ends.findIndex((end) => end <= start);
      if (lane < 0) lane = ends.length;
      ends[lane] = start + secondsOf(record);
      return { record, lane };
    });
}

/** Return the step for at most about six labels, in seconds. */
function tickStep(seconds) {
  const steps = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200];
  return steps.find((step) => seconds / step <= 6) ?? Math.ceil(seconds / 6 / 3600) * 3600;
}

function tickLabel(seconds, step) {
  if (step >= 60) return `${Math.round(seconds / 60)} min`;
  return `${seconds.toFixed(step < 1 ? 1 : 0)} s`;
}

/** The timeline of one group at a time; `onSelect` receives the key of a request. */
export function createTimeline(onSelect) {
  // From the oldest to the newest; each holds the records of one group.
  let groups = [];
  // A request in the shown group, or null to follow the newest group.
  let anchor = null;
  let marked = null;

  function position() {
    const found = groups.findIndex((records) => records.some((r) => keyOf(r) === anchor));
    return found < 0 ? groups.length - 1 : found;
  }

  function move(step) {
    const target = position() + step;
    anchor = target === groups.length - 1 ? null : keyOf(groups[target][0]);
    draw();
  }

  function createBar({ record, lane }, start, length) {
    const bar = document.createElement("button");
    const label = document.createElement("span");
    const outcome = outcomeOf(record);
    bar.type = "button";
    bar.dataset.key = keyOf(record);
    bar.dataset.outcome = outcome;
    bar.style.left = `${((startOf(record) - start) / length) * 100}%`;
    bar.style.width = `${(secondsOf(record) / length) * 100}%`;
    bar.style.setProperty("--lane", lane);
    label.textContent = record.run_id ? shortId(record.run_id) : "";
    const facts = [
      outcome,
      record.run_id ? duration(record.measured_by_nexus.seconds) : null,
      `started ${clockTime(record.started_at)}`,
      record.model_call?.model ?? record.measured_by_nexus?.skill?.name,
      record.run_id ? `run ${shortId(record.run_id)}` : null,
    ].filter(Boolean);
    bar.setAttribute("aria-label", facts.join(", "));
    bar.append(label);
    bar.addEventListener("click", () => onSelect(keyOf(record)));
    bar.addEventListener("pointerenter", () => showTip(bar, facts));
    bar.addEventListener("focus", () => showTip(bar, facts));
    bar.addEventListener("pointerleave", hideTip);
    bar.addEventListener("blur", hideTip);
    return bar;
  }

  function showTip(bar, [outcome, ...facts]) {
    const title = document.createElement("strong");
    title.className = "outcome";
    title.dataset.outcome = outcome;
    title.textContent = outcome;
    tip.replaceChildren(title, facts.join(" · "));
    tip.hidden = false;
    const [frame, box] = [plot.getBoundingClientRect(), bar.getBoundingClientRect()];
    const left = Math.min(box.left - frame.left, frame.width - tip.offsetWidth - 8);
    tip.style.left = `${Math.max(8, left)}px`;
    tip.style.top = `${box.bottom - frame.top + 6}px`;
  }

  function hideTip() {
    tip.hidden = true;
  }

  function draw() {
    const index = position();
    const records = groups[index];
    hideTip();
    if (!records) return;
    const focused = lanes.contains(document.activeElement)
      ? document.activeElement.dataset.key
      : null;
    const arranged = arrange(records);
    const start = startOf(arranged[0].record);
    const end = Math.max(...records.map((record) => startOf(record) + secondsOf(record)));
    // A group of refused requests may have no length at all.
    const length = Math.max(end - start, 0.1);
    const lanesOf = (items) => Math.max(0, ...items.map(({ lane }) => lane + 1));
    // Refused requests have a place, but never ran.
    const overlap = lanesOf(arrange(records.filter((record) => record.run_id)));

    const range = [start, end].map((time) => clockTime(time * 1000));
    element("timeline-group").textContent = [
      range[0] === range[1] ? range[0] : range.join(" – "),
      plural(records.length, "request"),
      overlap > 1 ? `up to ${overlap} overlapping` : "no overlap",
    ].join(" · ");
    older.disabled = index === 0;
    newer.disabled = index === groups.length - 1;

    const step = tickStep(length);
    const ticks = [];
    for (let number = 0; number * step <= length * 1.0001; number += 1) {
      const tick = document.createElement("span");
      tick.textContent = tickLabel(number * step, step);
      tick.style.left = `${((number * step) / length) * 100}%`;
      ticks.push(tick);
    }
    axis.replaceChildren(...ticks);
    lanes.style.setProperty("--lanes", lanesOf(arranged));
    lanes.replaceChildren(...arranged.map((item) => createBar(item, start, length)));
    mark(marked);
    if (focused) {
      [...lanes.children].find((bar) => bar.dataset.key === focused)?.focus({ preventScroll: true });
    }
  }

  function mark(key) {
    marked = key;
    for (const bar of lanes.children) {
      bar.setAttribute("aria-pressed", String(bar.dataset.key === key));
    }
  }

  older.addEventListener("click", () => move(-1));
  newer.addEventListener("click", () => move(1));

  return {
    /** Accept the requests of an answer, newest first. */
    render(requests) {
      const byGroup = new Map();
      for (const { group, record } of requests.toReversed()) {
        if (!byGroup.has(group)) byGroup.set(group, []);
        byGroup.get(group).push(record);
      }
      groups = [...byGroup.values()];
      draw();
    },
    /** Show the group of a request. */
    show(key) {
      const before = position();
      anchor = key;
      if (position() !== before) draw();
    },
    mark,
  };
}
