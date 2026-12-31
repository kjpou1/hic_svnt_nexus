// One voice turn, as the live trace and the history show it. Nothing is kept here.

import { describe, setStatus } from "../shared/dom.js";
import { describeProbabilities, languageName } from "../shared/languages.js";
import { clockTime, duration, percent, shortId } from "./format.js";

export const OUTCOMES = {
  answered: ["Answered", "good"],
  failure_spoken: ["No answer, and said so", "bad"],
  no_speech: ["No speech", "pending"],
  not_understood: ["Not accepted", "pending"],
  failed: ["Failed", "bad"],
  blocked: ["Refused", "bad"],
  superseded: ["Interrupted", "pending"],
  disconnected: ["Connection ended", "bad"],
  stopped: ["Nexus stopped", "pending"],
};

/** Answered turns, by what the device said. Only the first is known to have worked. */
const ANSWERS = {
  played: ["Answered", "good"],
  cut: ["Answer interrupted", "pending"],
  unconfirmed: ["Answer not confirmed", "bad"],
};

export const STAGES = {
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
  gain_unsupported: "the service does not support the volume of this voice; update it, or set the volume to 0",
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
  playback_cut: "somebody interrupted the answer",
  internal_error: "an error inside Nexus; see its log",
  unsupported: "no skill can do this, or no model is configured to answer",
  routing_failed: "Nexus could not decide how to handle the request",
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

/** What the values of a configuration are called. */
const NAMES = {
  end_silence: "End of request after",
  lead_in: "Wake sound ends before",
  lead_in_pause: "Pause after the wake sound",
  min_language_probability: "Language confidence",
  languages: "Languages",
  webrtc_mode: "Speech detector mode",
  detector: "Speech detector",
  stt_timeout: "Recognition: time limit",
  tts_timeout: "Synthesis: time limit",
  tts_seed: "Seed",
  reference_voice: "Voice",
  model: "Model",
  version: "Version of Nexus",
};

export const settingName = (setting) => NAMES[setting] ?? setting.replaceAll("_", " ");
export const settingValue = (value) => (Array.isArray(value) ? value.join(", ") : String(value ?? "—"));

/** The outcome in words, and its tone. */
export const describeOutcome = (record) =>
  (record.outcome === "answered" && ANSWERS[record.playback]) ||
  (OUTCOMES[record.outcome] ?? [record.outcome, "pending"]);

/** Why a turn was not answered, in words. */
export function describeReason(record) {
  if (record.failure === "language_uncertain") {
    const wake = record.only_lead_in ? "; only the lead-in was heard, so probably the wake sound" : "";
    return `only ${percent(record.language_probability)} sure of the language, and ${percent(record.min_language_probability)} are needed${wake}`;
  }
  return REASONS[record.failure] ?? record.failure;
}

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
      record.speech_share === null ? "" : `${percent(record.speech_share)} of the audio was taken for speech`,
    ];
  }
  if (name === "stt") {
    const probabilities = describeProbabilities(record.language_probabilities).map(
      ([label, text]) => `${label}: ${text}`,
    );
    if (texts.transcript === undefined) return probabilities;
    const sure =
      record.language_probability === null
        ? "confidence not reported"
        : `${percent(record.language_probability)} sure, ${percent(record.min_language_probability)} needed`;
    return [`Understood: ${quoted(texts.transcript)}`, `${languageName(texts.detected_language)}, ${sure}`, ...probabilities];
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
      record.language_policy ? `Response language: ${record.language_policy}` : "",
      record.run_id ? describeRun(record) : "",
      // Otherwise, it is shown where it was synthesized.
      texts.reply === undefined || record.stages.some((s) => s.name === "tts")
        ? ""
        : `Reply, not synthesized: ${quoted(texts.reply)}`,
    ];
  }
  if (name === "tts") {
    return [
      texts.reply === undefined ? "" : `Reply: ${quoted(texts.reply)}`,
      record.reply_language ? `In ${languageName(record.reply_language)}` : "",
      describeVoice(record),
      record.reply_seconds === null ? "" : `${duration(record.reply_seconds)} of audio`,
    ];
  }
  return [PLAYBACK[name === "tone" ? record.failure_tone : record.playback]];
}

/** Records of earlier versions have neither a policy nor a gain. */
function describeVoice({ reply_voice: voice, voice_policy: policy, reply_gain_db: gain }) {
  if (!voice) return "";
  const details = [policy ?? "", gain === null || gain === undefined ? "" : `${gain > 0 ? "+" : ""}${gain} dB`];
  const text = details.filter(Boolean).join(", ");
  return `Voice: ${voice}${text ? ` (${text})` : ""}`;
}

const describeRun = ({ run_id: id }) => `Run ${shortId(id)}`;

/** A link to the details of the request. The page of requests listens to its event. */
function createRunLink(id, text) {
  const link = document.createElement("a");
  link.href = "#activity";
  link.textContent = text;
  link.setAttribute("aria-label", `Show the request of run ${shortId(id)}`);
  link.addEventListener("click", (event) => {
    event.preventDefault();
    const onMissing = () => {
      if (link.nextSibling) return;
      link.after(document.createElement("small"));
      link.nextSibling.role = "status";
      link.nextSibling.textContent = " is not among the stored requests that Activity lists";
    };
    link.dispatchEvent(new CustomEvent("show-run", { bubbles: true, detail: { id, onMissing } }));
  });
  return link;
}

function createStage({ label, outcome, seconds, lines }, record) {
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
  for (const line of lines) {
    const part = document.createElement("p");
    if (record.run_id && line === describeRun(record)) part.append(createRunLink(record.run_id, line));
    else part.textContent = line;
    content.append(part);
  }
  row.append(title, state, content);
  return row;
}

/** A closed or open element with one line about the turn. The caller adds what is inside. */
export function createTurn({ record, stage, decided }, open) {
  const [label, tone] = decided
    ? describeOutcome(record)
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
  root.append(summary);
  return root;
}

/** Each stage with its lines, also those that were not reached. */
export function listStages(turn) {
  const { record, running, stage } = turn;
  const item = (name, outcome, seconds = null, lines = []) => ({
    name,
    label: STAGES[name] ?? "Wake word",
    outcome,
    seconds,
    lines: lines.filter(Boolean),
  });
  const stages = [
    item("wake", "completed", null, [record.wake_word ?? "Not named by the device"]),
    ...record.stages.map((s) => item(s.name, s.outcome, s.seconds, describeStage(s.name, turn))),
  ];
  const reached = new Set(record.stages.map(({ name }) => name));
  if (running && stage && !reached.has(stage)) stages.push(item(stage, "running"));
  if (!running) {
    // Not the same as a stage that failed.
    for (const name of ["listening", "stt", "run", "tts", "playback"]) {
      if (!reached.has(name)) stages.push(item(name, "not reached"));
    }
  }
  return stages;
}

/** The stages with what was said, and the facts below them. */
export function createStages(turn) {
  const { record } = turn;
  const stages = document.createElement("ol");
  stages.className = "voice-stages";
  stages.append(...listStages(turn).map((stage) => createStage(stage, record)));
  const facts = document.createElement("dl");
  facts.className = "voice-facts";
  describe(facts, [
    ["End of speech to answer ready", duration(record.response_seconds)],
    ["Settings revision", record.settings_revision ?? "—"],
    ["Turn", record.turn_id],
    ["Run", record.run_id ?? "—"],
  ]);
  if (record.run_id) facts.lastChild.lastChild.replaceChildren(createRunLink(record.run_id, record.run_id));
  return [stages, facts];
}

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

/** What a device did, which holds nothing that was said. */
export function describeEvent({ type, details }) {
  const [text, more] = EVENTS[type]?.(details) ?? [type];
  return `${text}${more ? ` (${more})` : ""}`;
}
