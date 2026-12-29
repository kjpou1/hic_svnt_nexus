/** What the page calls the settings. Limits and defaults come from the backend. */

export const GROUPS = [
  ["general", "General"],
  ["devices", "Devices"],
  ["voice", "Voice"],
  ["diagnostics", "Voice Diagnostics"],
  ["speech", "Speech Services"],
  ["inference", "Inference"],
  ["observability", "Observability"],
  ["advanced", "Advanced"],
];

const LANGUAGES = { en: "English", it: "Italian", es: "Spanish" };

const VOLUME =
  "0 leaves the voice as it is, and 6 is clearly louder. A voice that is loud already sounds distorted if it gets much louder. Play uses this number before it is saved. The Donkey follows after a restart.";

/** The label, an explanation and the unit of what can be edited, and of what needs one. */
const SETTINGS = {
  "voice.enabled": [
    "Voice conversations",
    "Allows speech after a wake word to reach the speech services. For your privacy, it can be changed only in the configuration file.",
  ],
  "voice.languages": ["Languages", "The Donkey stays quiet for requests in any other language."],
  "voice.min_language_probability": [
    "Recognition confidence",
    "The Donkey stays quiet below this, because speech recognition invents words for sounds. Lower it if real requests are ignored.",
  ],
  "voice.listening.end_silence": [
    "End of a request",
    "A request has ended after this much silence. Shorter answers sooner, but may cut you off.",
    "s",
  ],
  "voice.listening.lead_in": [
    "Lead-in",
    "Speech that ends before this may be only the wake sound, so Nexus waits for more. The Donkey begins with 0.8 s of silence, so 0.8 or less turns this off, and a pause after the wake word may then cut you off.",
    "s",
  ],
  "voice.listening.lead_in_pause": [
    "Pause after the lead-in",
    "How long your request may then take to follow. Together with the lead-in, at most 4.5 s.",
    "s",
  ],
  "voice.diagnostics.enabled": [
    "Store voice turns",
    "Stores what Whisper understood and what Nexus answered, as readable text in data/voice-diagnostics on this computer, to explain failures later. This includes everybody in the room. Exclude that folder from backups first, because Nexus cannot delete copies; see the README. Never stores audio.",
  ],
  "voice.diagnostics.retention_hours": [
    "Keep for",
    "Older turns are deleted by the hour, so they may stay for about an hour longer. A shorter time deletes them as soon as it is active.",
    "hours",
  ],
  "voice.diagnostics.max_megabytes": [
    "Maximum storage",
    "The oldest turns are deleted first. A smaller size deletes them as soon as it is active.",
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
  "voice.tts.reference_voice": [
    "Speaking voice",
    "Speaks all languages that have no voice of their own. Recordings in the assets folder that have a text file of the same name.",
  ],
  "voice.tts.volume_db": ["Volume for all other languages", VOLUME, "dB"],
  "voice.tts.seed": [
    "Seed",
    "The same text then always sounds the same. Empty leaves it to chance.",
  ],
};

const readable = (name) => {
  const text = name.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

/** The language and the last part, for a setting of a voice for one language. */
export const languageVoice = (path) => path.match(/^voice\.tts\.language_voices\.([^.]+)\.([^.]+)$/)?.slice(1);

function describe(path) {
  const [language, name] = languageVoice(path) ?? [];
  if (name === "volume_db") return [`Volume for ${languageOf(language)}`, VOLUME, "dB"];
  if (name === "reference_voice") {
    return [`Voice for ${languageOf(language)}`, "For now, it is changed in the configuration file."];
  }
  return SETTINGS[path];
}

export const labelOf = (path) => describe(path)?.[0] ?? readable(path.split(".").at(-1));
export const explanationOf = (path) => describe(path)?.[1] ?? "";
// The configuration gives all durations in seconds.
const DURATION = /(timeout|delay|interval|capture_limit)$/;
export const unitOf = (path) => describe(path)?.[2] ?? (DURATION.test(path) ? "s" : "");
export const languageOf = (code) => LANGUAGES[code] ?? code;

/** The heading of a setting within its group; "" for those that need none. */
export function sectionOf(path, valueOf) {
  const parts = path.split(".");
  if (parts[0] === "devices") return valueOf(`devices.${parts[1]}.name`) ?? "Removed device";
  if (parts[0] === "voice") return "";
  if (parts[1] === "profiles") return `Profile ${parts[2]}`;
  return parts.length > 2 ? readable(parts[1]) : "";
}

/** The full name, for a list that mixes settings of all groups. */
export function nameOf(path, valueOf) {
  const section = sectionOf(path, valueOf);
  return section ? `${section}: ${labelOf(path).toLowerCase()}` : labelOf(path);
}

export function describeValue(path, value) {
  if (value === null || value === undefined) return "Not set";
  if (typeof value === "boolean") return value ? "On" : "Off";
  if (path === "voice.languages") return value.map(languageOf).join(", ") || "None";
  if (Array.isArray(value)) return value.join(", ") || "None";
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
