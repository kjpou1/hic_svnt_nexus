// What the page says about experiments. The steps and the judgement belong to the backend.

const RENEWAL =
  "Before and after the experiment, the device renews its connection. If you say the wake word during that second, its light turns red and nothing starts. That is expected.";

export const EXPERIMENTS = {
  connection: {
    label: "Connection",
    question: "Is the device reachable and responsive?",
    expected: ["You hear nothing. It takes as long as three heartbeats, about half a minute.", RENEWAL],
    actions: [],
  },
  playback: {
    label: "Playback",
    question: "Does the device process a sound completely?",
    expected: ["A quiet tone of the chosen length, or nothing with silence.", RENEWAL],
    actions: ["Listen: is the tone complete, without gaps?"],
  },
  capture: {
    label: "Capture",
    wakeWords: "Wake word",
    question: "Does the microphone deliver audio, and close when told?",
    expected: [
      "After the wake word, the light shows that the device listens. After about five seconds it goes out, without an error.",
      "Nexus measures the audio and discards it.",
      RENEWAL,
    ],
    actions: ["Say the wake word now, then keep talking for about five seconds."],
  },
  interruption: {
    label: "Interruption",
    wakeWords: "Wake word twice",
    question: "Does the wake word cut a reply and begin a new request?",
    expected: [
      "After the wake word, a tone of 15 seconds begins. Saying the wake word again stops it at once.",
      "The result comes only when the whole tone would have ended. Until then, an outdated answer of the device could be mistaken for the interruption.",
      RENEWAL,
    ],
    actions: [
      "Say the wake word now.",
      "Say the wake word again while the tone plays. Then stay quiet until the result appears.",
    ],
  },
  recovery: {
    label: "Recovery",
    question: "Is the device usable after its connection was lost during a sound?",
    expected: [
      "Nexus drops the connection on purpose, one second into a tone of 6 seconds. The tone goes on to its end. After a pause, a tone of 1 second follows.",
      "Until the second tone, the device starts nothing. If you say the wake word then, its light turns red. That is expected, and not a fault.",
      RENEWAL,
    ],
    actions: ["Listen: a short tone follows. Is it complete?"],
  },
  listening: {
    label: "Listening",
    usesSettings: true,
    wakeWords: "Wake word",
    question: "Does Nexus notice when speech begins and ends?",
    expected: [
      "Listening ends by itself after a short silence, or after five seconds without speech. The light then goes out, without an error.",
      "Nexus judges and discards the audio. It learns that somebody speaks, but not what is said, so it cannot tell whether the wake word itself was heard.",
      "To examine that, compare two runs: one with the wake word alone, and one with a pause before the request.",
      RENEWAL,
    ],
    actions: ["Say the wake word now, and then a request."],
  },
  "live-recognition": {
    label: "Live recognition",
    usesSettings: true,
    wakeWords: "Wake word",
    service: "speech recognition",
    question: "What does the service understand of what you say?",
    expected: [
      "Nexus sends what you say to the speech recognition service. It is allowed only while voice is enabled.",
      "The transcript is shown on this page only, until the page is reloaded. Save result leaves its words out.",
      "The device only listens, and then becomes quiet. Nobody answers.",
      RENEWAL,
    ],
    actions: ["Say the wake word now, and then a request."],
  },
  recognition: {
    label: "Recognition",
    speech: true,
    setting: "sample",
    settingLabel: "Sample",
    service: "speech recognition",
    question: "What does the service understand, and how fast?",
    expected: [
      "Nexus sends a fixed recording to the service, and compares the answer with what was spoken. Nothing is played, and no microphone is used.",
      "The first request after the service was started takes longer, because it loads its model.",
      "Silence and noise contain no words. If the service invents some, that is a finding and not a failure.",
    ],
    actions: [],
  },
  synthesis: {
    label: "Synthesis",
    speech: true,
    setting: "sentence",
    settingLabel: "Sentence",
    service: "speech synthesis",
    question: "Does the service produce a valid reply, and how fast?",
    expected: [
      "You hear nothing: Nexus receives the audio, checks and measures it, and discards it.",
      "To hear the voice, let scripts/speech_lab.py write it to a file.",
    ],
    actions: [],
  },
  "tool-call": {
    label: "MCP tool",
    tool: true,
    question: "What does a tool answer to one call, and how long does it take?",
    expected: [
      "Nexus checks the arguments, connects, compares the tool with what you see here, and calls it once. An agent will use the same way.",
      "No model takes part. No permission for agents is needed or changed.",
      "The answer is shown on this page only, until it is reloaded. Save result writes the arguments and the complete answer to a file on your computer, so read it before you share it.",
    ],
    actions: [],
  },
};

export const GROUPS = [
  ["Device", Object.keys(EXPERIMENTS).filter((name) => !EXPERIMENTS[name].speech && !EXPERIMENTS[name].tool)],
  ["Speech", Object.keys(EXPERIMENTS).filter((name) => EXPERIMENTS[name].speech)],
  ["Tools", Object.keys(EXPERIMENTS).filter((name) => EXPERIMENTS[name].tool)],
];

const ACTIONS = { say_wake_word: "Say the wake word now.", listen: "Listen to the device." };

/** What to ask for, by the position of the request in its experiment. */
export const describeAction = (experiment, position, action) =>
  EXPERIMENTS[experiment].actions[position] ?? ACTIONS[action] ?? action;

const ERRORS = {
  no_wake_word: "The device reported no wake word in time.",
  no_audio: "The microphone sent no audio.",
  unexpected_request: "A wake word came at a moment that this experiment does not allow.",
  timeout: "The time for the experiment was over, and Nexus took the device back.",
  connection_lost: "The connection to the device was lost.",
  out_of_step: "What the device acknowledged contradicts what was played.",
  too_many_messages: "More messages arrived than could be recorded without gaps.",
  device_stopped: "Nexus was stopped.",
  internal_error: "The experiment has a defect. The log of Nexus has the details.",
};
// The same codes can mean something else for a speech service.
const SPEECH_ERRORS = {
  busy: "Nexus is already using this service. Try again when it is free.",
  timeout: "The service did not finish in time. It may be busy with a request of another program.",
  unavailable: "The service cannot be reached. Is it running?",
  invalid_response: "The service sent something that Nexus cannot use.",
  service_error: "The service reported an error.",
  gain_unsupported: "The service does not support the volume of this voice. Update it, or set the volume to 0.",
  sample_missing: "This sample does not exist or cannot be used. Create it with scripts/speech_samples.py.",
};

/** The first ones say that the tool was not called, the last ones that it may have been. */
const TOOL_ERRORS = {
  invalid_arguments: "The arguments do not fit the schema. Nothing was sent.",
  disabled: "The server was disabled. The tool was not called.",
  not_authorized: "Nexus may not contact this server now. The Settings page says why. The tool was not called.",
  definition_changed:
    "The server has changed this tool since you read it, so it was not called. Press Test and discover, and read it again.",
  unavailable: "The server cannot be reached, has an error of its own, or sends requests to another address. The tool was not called.",
  timeout: "The server did not answer in time, before the tool was called.",
  unauthenticated: "The server refused the access. Is the key right?",
  rejected: "The server refused the call.",
  too_large: "The answer is larger than Nexus accepts. The server may have counted the call.",
  invalid_response: "The server sent something that Nexus cannot use. It may have counted the call.",
  outcome_unknown:
    "The call was sent, and no answer came. The tool may have done its work, and the server may have counted it. Nexus does not repeat it.",
};

export function describeError(experiment, code) {
  const { service, tool } = EXPERIMENTS[experiment];
  return (tool && TOOL_ERRORS[code]) || (service && SPEECH_ERRORS[code]) || (ERRORS[code] ?? code);
}

const RULES = {
  required: "is required",
  type: "has the wrong type",
  enum: "is none of the choices",
  minimum: "is too small",
  maximum: "is too large",
  minLength: "is too short",
  maxLength: "is too long",
  minItems: "has too few entries",
  maxItems: "has too many entries",
  additionalProperties: "has a name that the schema does not permit",
  too_long: "are too long",
  too_deep: "are nested too deeply",
  schema_too_complex: "cannot be checked, because the schema demands too much work",
  schema_not_usable: "cannot be checked, because the schema is not usable",
};

export const describeRule = ([path, rule]) =>
  `${path || "The arguments"}: ${RULES[rule] ?? `breaks the rule ${rule}`}`;

export const NOT_HERE = "Nexus allows the Lab only on the computer where it runs.";
const REFUSALS = {
  403: NOT_HERE,
  404: "Nexus does not know this device or experiment.",
  409: "The device is offline or recovering. Try again when it is online.",
  422: "Nexus does not accept these settings.",
};
const REFUSAL_CODES = {
  tool_not_discovered: "Nexus does not know this tool any more. Press Test and discover.",
  tool_changed: "The tool is no longer the one that you see. Read it again.",
  device_busy: "The device is already in use. Try again when it is free.",
  service_not_configured: "This service is not configured.",
  detector_not_configured:
    "Nexus has no speech detector. Add [voice.vad] to config/nexus.toml, as the example there shows, and start Nexus again.",
  voice_not_enabled:
    "Speech of a person may not reach a speech service yet. It needs voice.enabled in config/nexus.toml, which may be set only after the privacy gate was confirmed.",
};

export const describeRefusal = ({ status, message }) =>
  REFUSAL_CODES[message] ?? REFUSALS[status] ?? message;

const MEASUREMENTS = {
  connect: "Connecting",
  compare: "Comparing the tool",
  call: "Call",
  total: "Total",
  answer_size: "Size of the answer",
  ready_after: "Ready after",
  connected_after: "Connected after",
  identified_after: "Identified after another",
  slowest_heartbeat: "Slowest heartbeat",
  sent_within: "Sent within",
  acknowledged_after_end: "Acknowledged",
  sample_rate: "Sample rate",
  captured: "Audio received",
  loudness: "Loudness",
  peak: "Peak",
  largest_arrival_gap: "Largest gap between arrivals",
  pieces_after_closing: "Pieces after closing",
  last_piece_after_closing: "Last piece after closing",
  new_request_after_acknowledgement: "New request after acknowledgement",
  boundary: "Waited for earlier audio",
  acknowledgements_during_boundary: "Acknowledgements meanwhile",
  audio: "Length of the audio",
  older_than_request: "Audio older than the request",
  listened: "Audio listened to",
  speech_began: "Speech began in the audio at",
  speech_ended: "Speech ended in the audio at",
  speech_length: "Length of the speech",
  decided_after: "End decided after another",
  speech_share: "Taken for speech",
  completed_after: "Completed after",
  first_audio_after: "First audio after",
  characters: "Characters",
  characters_per_second: "Characters for each second of computing",
  words: "Words spoken",
  word_errors: "Word errors",
};

const CHECKS = {
  tool_succeeded: "The tool reported success",
  heartbeats_answered: "Heartbeats were answered",
  acknowledged_as_played: "Sound was acknowledged as complete",
  acknowledged_as_cut: "Sound was acknowledged as interrupted",
  listening_ended: "Listening ended by itself",
  microphone_closed: "Microphone closed when told",
  new_request: "New request arrived",
  first_sound_unconfirmed: "Lost sound was not counted as played",
  language_detected: "Language was recognized",
};

// Unknown names stay readable, so that a new experiment is never hidden.
const readable = (name) => name.replaceAll("_", " ");

export const checkLabel = (name) => CHECKS[name] ?? readable(name);

export function measurementEntry({ name, value, unit }) {
  const label = MEASUREMENTS[name] ?? readable(name);
  if (name === "acknowledged_after_end") {
    return [label, `${Math.abs(value)} s ${value < 0 ? "before" : "after"} its natural end`];
  }
  return [label, `${value} ${unit}`.trim()];
}

/** The purpose of messages, as far as they appear in experiments. */
export const MESSAGES = {
  describe: "asks what the device is",
  info: "describes itself",
  "run-satellite": "allows voice requests",
  "run-pipeline": "wake word, new request",
  "audio-start": "begins a sound",
  "audio-chunk": "audio",
  "audio-stop": "ends a sound",
  played: "acknowledges the end of a sound",
  transcript: "closes the microphone",
  error: "ends the request",
  ping: "heartbeat",
  pong: "answers the heartbeat",
};
