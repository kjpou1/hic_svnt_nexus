// The Live Voice Trace. It shows what somebody has said, so nothing here outlives the
// view: the texts are forgotten when the trace ends, when the page is left or hidden, and
// when Nexus does not answer. They come back from Nexus, if the trace is still active.

import {
  ApiError,
  getDeviceEvents,
  getDevices,
  getDiagnostics,
  getVoiceTrace,
  startVoiceTrace,
  stopVoiceTrace,
} from "../shared/api.js";
import { describe, setStatus, setText } from "../shared/dom.js";
import { clockTime, duration, percent, shortId } from "./format.js";

const ACTIVE_INTERVAL_MS = 1000;
const IDLE_INTERVAL_MS = 5000;
const SHOWN_EVENTS = 50;

const element = (id) => document.getElementById(id);
const view = element("view-activity");
const status = element("voice-status");
const problem = element("voice-problem");
const list = element("voice-turns");
const events = element("voice-events");
const buttons = { start: element("voice-start"), stop: element("voice-stop") };

const LANGUAGES = new Intl.DisplayNames(["en"], { type: "language" });

function languageName(code) {
  try {
    return LANGUAGES.of(code);
  } catch {
    return code; // Whatever the service has sent.
  }
}

const OUTCOMES = {
  answered: ["Answered", "good"],
  failure_spoken: ["Failed, and said so", "bad"],
  no_speech: ["No speech", "pending"],
  not_understood: ["Not accepted", "pending"],
  failed: ["Failed", "bad"],
  blocked: ["Refused", "bad"],
  superseded: ["Interrupted", "pending"],
  disconnected: ["Connection ended", "bad"],
  stopped: ["Nexus stopped", "pending"],
};

const STAGES = {
  listening: "Listening",
  stt: "Whisper",
  run: "Harness",
  tts: "Speech synthesis",
  playback: "Playback",
  tone: "Failure tone",
};

const SERVICE_FAILURES = {
  busy: "the service was busy",
  timeout: "the service took too long",
  unavailable: "the service cannot be reached",
  invalid_response: "the service sent an unusable answer",
  service_error: "the service reported an error",
};

const REASONS = {
  no_speech_detected: "nothing was taken for speech",
  no_words: "Whisper found no words",
  language_not_configured: "the language is not one of the configured ones",
  reply_too_long: "the answer was too long to be spoken",
  deadline: "the answer was not ready within 25 seconds",
  conversation_busy: "the conversation was in use",
  newer_request: "a newer request replaced it",
  request_closed: "the connection was lost, or the microphone went silent",
  nexus_stopped: "Nexus was stopped",
  earlier_turn_unfinished: "an earlier turn had not ended",
  not_acknowledged: "the device did not confirm that it played the answer",
  internal_error: "an error inside Nexus; see its log",
  skill_failed: "the skill failed",
  model_busy: "the model was busy",
  model_unavailable: "the model cannot be reached",
  model_failed: "the model failed",
  answer_truncated: "the answer of the model was cut off",
  ...SERVICE_FAILURES,
};

const ENDINGS = {
  end_of_speech: "ended by silence",
  limit: "ended by the time limit",
  no_speech: "gave up without speech",
};

const PLAYBACK = {
  none: "Nothing was played",
  played: "Played, as the device confirmed",
  cut: "Interrupted by somebody",
  unconfirmed: "Not confirmed by the device",
};

function describeReason(record) {
  if (record.failure === "language_uncertain") {
    const wake = record.only_lead_in ? "; only the lead-in was heard, so probably the wake sound" : "";
    return `only ${percent(record.language_probability)} sure of the language, and ${percent(record.min_language_probability)} are needed${wake}`;
  }
  return REASONS[record.failure] ?? record.failure;
}

// One turn

const quoted = (text) => (text ? `“${text}”` : "No words");

/** Lines for each stage. What did not happen is said too. */
function describeStage(name, { record, texts }) {
  if (name === "listening") {
    if (record.listened_seconds === null) return [];
    const spoken =
      record.speech_seconds === null
        ? "No speech detected"
        : `Speech from ${duration(record.speech_began_seconds)} for ${duration(record.speech_seconds)}`;
    return [
      `${duration(record.listened_seconds)} of audio (16 kHz, 16-bit, mono), ${ENDINGS[record.listening_ended]}`,
      record.only_lead_in ? `${spoken}, only in the lead-in` : spoken,
      record.speech_seconds === null
        ? "Not sent to Whisper"
        : `${duration(record.recording_seconds)} kept for Whisper`,
    ];
  }
  if (name === "stt") {
    if (texts.transcript === undefined) return [];
    const sure =
      record.language_probability === null
        ? "confidence not reported"
        : `${percent(record.language_probability)} sure, ${percent(record.min_language_probability)} needed`;
    return [quoted(texts.transcript), `${languageName(texts.detected_language)}, ${sure}`];
  }
  if (name === "run") {
    const route = record.skill
      ? `Skill ${record.skill}`
      : record.model
        ? `No skill matched, so model ${record.model} (${record.provider}) was asked`
        : "No skill or model was reached";
    return [
      texts.submitted === undefined ? "" : `Submitted: ${quoted(texts.submitted)}`,
      route,
      record.run_id ? `Run ${shortId(record.run_id)}` : "",
    ];
  }
  if (name === "tts") {
    return [
      texts.reply === undefined ? "" : quoted(texts.reply),
      record.reply_language ? `In ${languageName(record.reply_language)}` : "",
      record.reply_seconds === null ? "" : `${duration(record.reply_seconds)} of audio`,
    ];
  }
  return [PLAYBACK[name === "tone" ? record.failure_tone : record.playback]];
}

function createStage(label, outcome, seconds, lines) {
  const row = document.createElement("li");
  row.dataset.outcome = outcome;
  const title = document.createElement("span");
  title.className = "voice-stage";
  title.textContent = label;
  const state = document.createElement("small");
  state.textContent = [outcome === "completed" ? "" : outcome, seconds === null ? "" : duration(seconds)]
    .filter(Boolean)
    .join(" · ");
  const content = document.createElement("div");
  for (const line of lines.filter(Boolean)) {
    const part = document.createElement("p");
    part.textContent = line;
    content.append(part);
  }
  row.append(title, state, content);
  return row;
}

function createTurn(turn, open) {
  const { record, running, stage, decided } = turn;
  const [label, tone] = decided
    ? (OUTCOMES[record.outcome] ?? [record.outcome, "pending"])
    : [stage ? `Now: ${STAGES[stage]}` : "Waiting", "pending"];
  const root = document.createElement("details");
  root.dataset.turn = record.turn_id;
  root.open = open;
  const summary = document.createElement("summary");
  const time = document.createElement("span");
  time.textContent = `${clockTime(record.started_at)} · ${record.device_id}`;
  const state = document.createElement("span");
  state.className = "status";
  setStatus(state, label, tone);
  summary.append(time, state);
  if (decided && record.failure) {
    const reason = document.createElement("span");
    reason.className = "voice-reason";
    reason.textContent = `${STAGES[record.failed_stage] ?? "Before listening"}: ${describeReason(record)}`;
    summary.append(reason);
  }

  const stages = document.createElement("ol");
  stages.className = "voice-stages";
  stages.append(
    createStage("Wake word", "completed", null, [`${record.wake_word ?? "Not named by the device"}`]),
    ...record.stages.map((s) => createStage(STAGES[s.name], s.outcome, s.seconds, describeStage(s.name, turn))),
  );
  if (running && stage && !record.stages.some(({ name }) => name === stage)) {
    stages.append(createStage(STAGES[stage], "running", null, []));
  }
  if (!running) {
    // Not the same as a stage that failed.
    const reached = new Set(record.stages.map(({ name }) => name));
    for (const name of ["listening", "stt", "run", "tts", "playback"]) {
      if (!reached.has(name)) stages.append(createStage(STAGES[name], "not reached", null, []));
    }
  }
  const facts = document.createElement("dl");
  facts.className = "voice-facts";
  describe(facts, [
    ["End of speech to answer ready", duration(record.response_seconds)],
    ["Settings revision", record.settings_revision ?? "—"],
    ["Turn", record.turn_id],
    ["Run", record.run_id ?? "—"],
  ]);
  root.append(summary, stages, facts);
  return root;
}

// All of them. Unchanged ones stay in the document, so that text can be selected.

const shown = new Map();
/** What somebody has opened or closed; otherwise only the latest turn is open. */
const chosen = new Map();

function renderTurns(turns) {
  const ids = new Set(turns.map(({ record }) => record.turn_id));
  for (const id of shown.keys()) if (!ids.has(id)) shown.delete(id);
  for (const id of chosen.keys()) if (!ids.has(id)) chosen.delete(id);
  const focused = document.activeElement?.closest?.("[data-turn]")?.dataset.turn;
  const elements = turns.map((turn, index) => {
    const id = turn.record.turn_id;
    const open = chosen.get(id) ?? index === 0;
    const content = JSON.stringify(turn);
    const known = shown.get(id);
    if (known?.content === content) {
      known.root.open = open;
      return known.root;
    }
    const root = createTurn(turn, open);
    root.firstChild.addEventListener("click", () => chosen.set(id, !root.open));
    shown.set(id, { content, root });
    return root;
  });
  if (elements.length !== list.children.length || elements.some((e, i) => e !== list.children[i])) {
    list.replaceChildren(...elements);
    if (focused) shown.get(focused)?.root.firstChild.focus({ preventScroll: true });
  }
}

/** Forget everything that was said. */
function clear() {
  shown.clear();
  chosen.clear();
  list.replaceChildren();
}

function render(state) {
  const { active, available, expires_at: end, turns } = state;
  setStatus(status, active ? `On until ${clockTime(end)}` : "Off", active ? "good" : "pending");
  buttons.start.hidden = active;
  buttons.start.disabled = !available;
  buttons.stop.hidden = !active;
  setText(
    element("voice-hint"),
    !available
      ? "Voice is not enabled in the configuration."
      : !active
        ? ""
        : turns.length
          ? ""
          : "Say the wake word. If nothing appears here, the request did not reach Nexus.",
  );
  if (active) renderTurns(turns);
  else clear();
}

function showProblem(text) {
  setText(problem, text);
  problem.hidden = !text;
}

function showUnknown(error) {
  clear();
  element("voice-stored").hidden = true;
  setStatus(status, "Unknown", "pending");
  buttons.start.disabled = true;
  if (error instanceof ApiError && error.status === 403) {
    showProblem("The trace is available only on the computer that runs Nexus.");
  } else {
    showProblem("Nexus does not answer. Trying again every few seconds.");
  }
}

// Device events. They hold nothing that was said.

const EVENTS = {
  PipelineRequested: (d) => ["Wake word received", d.wake_word],
  AudioCaptureStarted: () => ["Audio arrives"],
  AudioCaptureEnded: (d) => ["Audio ended", `${duration(d.seconds)}, ${d.reason}`],
  DeviceStateChanged: (d) => [`Connection: ${d.state}`, d.error],
  DeviceControlEvent: (d) => [`Device sent “${d.type}”`],
  VoiceTurnEnded: (d) => [
    `Turn ${shortId(d.turn_id)}: ${(OUTCOMES[d.outcome]?.[0] ?? d.outcome).toLowerCase()}`,
    REASONS[d.reason] ?? d.reason?.replaceAll("_", " "),
  ],
};

/** Always visible while something is stored, whether the trace is on or not. */
async function refreshStored() {
  const { enabled, retention_hours: hours, problem: reason } = await getDiagnostics();
  const notice = element("voice-stored");
  notice.hidden = !enabled;
  setText(
    notice.querySelector("span"),
    !enabled
      ? ""
      : reason
        ? `Voice diagnostics are on, but nothing is stored: ${reason}.`
        : `Voice diagnostics are on: what is said and answered is stored on this computer for ${hours} hours.`,
  );
}

async function refreshEvents() {
  if (!element("voice-events-section").open) return;
  const devices = await getDevices();
  const histories = await Promise.all(
    devices.map(async ({ id }) => (await getDeviceEvents(id)).map((event) => ({ ...event, id }))),
  );
  const latest = histories
    .flat()
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
    .slice(0, SHOWN_EVENTS);
  const lines = latest.map(({ at, type, details, id }) => {
    const [text, more] = EVENTS[type]?.(details) ?? [type];
    return `${clockTime(at)} · ${id} · ${text}${more ? ` (${more})` : ""}`;
  });
  if (lines.join("\n") === [...events.children].map((item) => item.textContent).join("\n")) return;
  events.replaceChildren(
    ...lines.map((line) => {
      const item = document.createElement("li");
      item.textContent = line;
      return item;
    }),
  );
}

// Asking the backend

const isShown = () => !view.hidden && !document.hidden;
/** Counts actions, so that an older answer cannot bring back what was cleared. */
let actions = 0;
let busy = false;
let timer;

async function refresh() {
  clearTimeout(timer);
  const current = (actions += 1);
  if (!isShown()) {
    clear();
    return;
  }
  let interval = IDLE_INTERVAL_MS;
  try {
    const state = await getVoiceTrace();
    if (current !== actions) return;
    if (!busy) {
      render(state);
      if (!stopFailed) showProblem("");
    }
    if (state.active) interval = ACTIVE_INTERVAL_MS;
    await Promise.all([refreshEvents(), refreshStored()]);
  } catch (error) {
    if (current !== actions) return;
    showUnknown(error);
  }
  if (current === actions) timer = setTimeout(refresh, interval);
}

let stopFailed = false;

async function act(work, failure) {
  if (busy) return;
  busy = true;
  clearTimeout(timer);
  actions += 1;
  for (const button of Object.values(buttons)) button.disabled = true;
  stopFailed = false;
  showProblem("");
  try {
    render(await work());
  } catch (error) {
    stopFailed = work === stopVoiceTrace;
    showProblem(error instanceof ApiError ? `${failure} ${error.message}.` : failure);
  }
  busy = false;
  buttons.stop.disabled = false;
  if (!isShown()) clear();
  refresh();
}

buttons.start.addEventListener("click", () => act(startVoiceTrace, "The trace could not be started."));
buttons.stop.addEventListener("click", () => {
  if (busy) return;
  // At once, and not only after Nexus has confirmed it.
  clear();
  act(stopVoiceTrace, "It is not known whether Nexus has ended the trace. Try again. Otherwise, it ends by itself.");
});
element("voice-events-section").addEventListener("toggle", refresh);
addEventListener("hashchange", refresh);
document.addEventListener("visibilitychange", refresh);
// Otherwise, the browser may keep the page as it was, to show it again.
addEventListener("pagehide", clear);
refresh();
