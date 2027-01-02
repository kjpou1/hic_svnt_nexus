/** What the page calls the settings. Limits and defaults come from the backend. */

import { percent } from "../activity/format.js";
import { languageName } from "../shared/languages.js";

export const GROUPS = [
  ["general", "General"],
  ["devices", "Devices"],
  ["voices", "Languages and Voices"],
  ["skills", "Skill Response Policies"],
  ["voice", "Voice"],
  ["diagnostics", "Diagnostics"],
  ["speech", "Speech Services"],
  ["inference", "Inference"],
  ["observability", "Observability"],
  ["advanced", "Advanced"],
];

/** The label, an explanation and the unit of what can be edited, and of what needs one. */
const SETTINGS = {
  "voice.enabled": [
    "Voice conversations",
    "Allows speech after a wake word to reach the speech services. For your privacy, it can be changed only in the configuration file.",
  ],
  "voice.languages": ["Languages"],
  "voice.min_language_probability": [
    "Recognition confidence",
    "The Donkey stays quiet below this, because speech recognition invents words for sounds. Lower it if real requests are ignored.",
    "%",
  ],
  "voice.listening.end_silence": [
    "End of a request",
    "A request has ended after this much silence. Shorter answers sooner, but may cut you off.",
    "s",
  ],
  "voice.listening.lead_in": [
    "Lead-in",
    "Speech that ends before this, counted from the start of the recording, may be only the wake sound, so Nexus waits for more. Recordings of the Donkey start with 0.8 s of silence, which is unrelated to “End of a request”. So 0.8 or less turns this off, and a pause after the wake word may then cut you off.",
    "s",
  ],
  "voice.listening.lead_in_pause": [
    "Pause after the lead-in",
    "How long your request may then take to follow. Together with the lead-in, at most 4.5 s, so raising one may lower the other. Works only if it is longer than “End of a request”.",
    "s",
  ],
  "voice.diagnostics.enabled": [
    "Store voice turns",
    "Stores what Whisper understood and what Nexus answered, as readable text in the workspace on this computer (data/voice-diagnostics), to explain failures later. This includes everybody in the room. Exclude that folder from backups first, because Nexus cannot delete copies; see docs/configuration.md. Never stores audio.",
  ],
  "observability.inference_diagnostics.enabled": [
    "Store model calls",
    "Stores exactly what models are sent and what they answer, as readable text in the workspace on this computer (data/voice-diagnostics), to explain their decisions later. This is private: it includes chats in the browser with their earlier messages, and what is said to the Donkey, even if “Store voice turns” is off. Exclude that folder from backups first; see docs/configuration.md. Keys that Nexus recognizes are removed. Never sent to LangSmith.",
  ],
  "voice.diagnostics.retention_hours": [
    "Keep for",
    "For voice turns and model calls. Older ones are deleted by the hour, so they may stay for about an hour longer. A shorter time deletes them as soon as it is active.",
    "hours",
  ],
  "voice.diagnostics.max_megabytes": [
    "Maximum storage",
    "For voice turns and model calls together. The oldest are deleted first. A smaller size deletes them as soon as it is active.",
    "MiB",
  ],
  "voice.vad.detector": ["Speech detector"],
  "voice.vad.webrtc.mode": [
    "Detector strictness (WebRTC mode)",
    "0 takes most sounds for speech, 3 the fewest.",
  ],
  "voice.stt.base_url": ["Speech recognition: address", "Must be on this computer."],
  "voice.stt.timeout": ["Speech recognition: time limit", "For a whole request.", "s"],
  "voice.tts.base_url": ["Speech synthesis: address", "Must be on this computer."],
  "voice.tts.timeout": ["Speech synthesis: time limit", "For a whole reply.", "s"],
  "voice.tts.reference_voice": ["Default voice"],
  "voice.tts.volume_db": ["Volume of the default voice", "", "dB"],
  "voice.tts.seed": [
    "Seed",
    "The same text then always sounds the same. Empty leaves it to chance.",
  ],
  "routing.llm.enabled": [
    "Let the model choose skills",
    "If no phrase matches, the model first decides whether a skill can help. This needs inference, and one more request to the model for each such message.",
  ],
  "routing.llm.timeout": [
    "Time limit for choosing",
    "If the model has not decided by then, the request fails. Must be shorter than the step timeout under General.",
    "s",
  ],
};

/** The names of the modes in the policy of a skill, and what is chosen in each. */
export const MODES = {
  language_mode: { automatic: "Same as the question", fixed: "Always the same", random: "Random" },
  voice_mode: { default: "Default voice", fixed: "Always the same", random: "Random" },
};
const POLICY = {
  language_mode: "Response language",
  languages: "Languages to answer in",
  voice_mode: "Voice",
  voices: "Approved voices",
};

const readable = (name) => {
  const text = name.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

/** The language and the last part, for a setting of a voice for one language. */
export const languageVoice = (path) => path.match(/^voice\.tts\.language_voices\.([^.]+)\.([^.]+)$/)?.slice(1);

/** The skill and the last part, for a setting of its policy. */
export const skillPolicy = (path) => path.match(/^skills\.([^.]+)\.([^.]+)$/)?.slice(1);
export const skillName = readable;

function describe(path) {
  const policy = skillPolicy(path);
  if (policy) return [POLICY[policy[1]] ?? readable(policy[1])];
  const [language, name] = languageVoice(path) ?? [];
  if (name === "volume_db") return [`Volume for ${languageOf(language)}`, "", "dB"];
  if (name === "reference_voice") return [`Voice for ${languageOf(language)}`];
  return SETTINGS[path];
}

export const labelOf = (path) => describe(path)?.[0] ?? readable(path.split(".").at(-1));
export const explanationOf = (path) => describe(path)?.[1] ?? "";
// The configuration gives all durations in seconds.
const DURATION = /(timeout|delay|interval|capture_limit)$/;
export const unitOf = (path) => describe(path)?.[2] ?? (DURATION.test(path) ? "s" : "");
/** From 0 to 1 in the configuration, and a percentage on the page. */
export const isShare = (path) => unitOf(path) === "%";
export const languageOf = languageName;

/** The heading of a setting within its group; "" for those that need none. */
export function sectionOf(path, valueOf) {
  const parts = path.split(".");
  if (parts[0] === "devices") return valueOf(`devices.${parts[1]}.name`) ?? "Removed device";
  if (parts[0] === "voice") return "";
  if (parts[0] === "skills") return skillName(parts[1]);
  if (parts[0] === "routing") return "Routing";
  if (parts[1] === "profiles") return `Profile ${parts[2]}`;
  return parts.length > 2 ? readable(parts[1]) : "";
}

/** The full name, for a list that mixes settings of all groups. */
export function nameOf(path, valueOf) {
  const section = sectionOf(path, valueOf);
  return section ? `${section}: ${labelOf(path).toLowerCase()}` : labelOf(path);
}

export function describeValue(path, value) {
  if (value === null || value === undefined) {
    return languageVoice(path)?.[1] === "reference_voice" ? "default voice" : "Not set";
  }
  if (typeof value === "boolean") return value ? "On" : "Off";
  const policy = skillPolicy(path)?.[1];
  if (MODES[policy]) return MODES[policy][value] ?? value;
  if (path === "voice.languages" || policy === "languages") return value.map(languageOf).join(", ") || "None";
  if (Array.isArray(value)) return value.join(", ") || "None";
  if (isShare(path)) return percent(value);
  return `${value} ${unitOf(path)}`.trim();
}

/** Say why a value was refused. Reasons that are no code are complete texts already. */
export function describeReason(reason, limits) {
  const { minimum, above, maximum } = limits ?? {};
  const lowest = minimum === undefined ? `more than ${above}` : `at least ${minimum}`;
  switch (reason) {
    case "missing":
      return "a value is needed";
    case "too_short":
      return "at least one is needed";
    case "greater_than":
    case "greater_than_equal":
    case "less_than_equal":
      return `must be ${lowest} and at most ${maximum}`;
    case "wrong_type":
    case "int_type":
    case "int_from_float":
      return limits?.type === "integer" ? "must be a whole number" : "has the wrong form";
    case "url_parsing":
    case "url_scheme":
      return "must be an address that begins with http://";
    default:
      return reason.replaceAll("_", " ");
  }
}
