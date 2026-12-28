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
};

const ACTIONS = { say_wake_word: "Say the wake word now.", listen: "Listen to the device." };

/** What to ask for, by the position of the request in its experiment. */
export const describeAction = (experiment, position, action) =>
  EXPERIMENTS[experiment].actions[position] ?? ACTIONS[action] ?? action;

export const ERRORS = {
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

export const REFUSALS = {
  403: "Nexus allows the Lab only on the computer where it runs.",
  404: "Nexus does not know this device or experiment.",
  409: "The device is offline or recovering. Try again when it is online.",
  422: "Nexus does not accept these settings.",
};
export const BUSY = "The device is already in use. Try again when it is free.";

const MEASUREMENTS = {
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
};

const CHECKS = {
  heartbeats_answered: "Heartbeats were answered",
  acknowledged_as_played: "Sound was acknowledged as complete",
  acknowledged_as_cut: "Sound was acknowledged as interrupted",
  microphone_closed: "Microphone closed when told",
  new_request: "New request arrived",
  first_sound_unconfirmed: "Lost sound was not counted as played",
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
