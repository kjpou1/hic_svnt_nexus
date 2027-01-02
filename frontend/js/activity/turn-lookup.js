// A request and its voice turn are stored apart. Each of these finds the other one, for the views
// that show both. It is asked for without what was said.

import { getActivity, getDiagnostics, getStoredTurns } from "../shared/api.js";

const note = (text) => {
  const line = document.createElement("p");
  line.className = "note";
  line.textContent = text;
  return line;
};

/**
 * Whether the request came from a voice terminal: null if its record does not say. Only the voice
 * pipeline has the language from speech recognition, and it always has it. The name of a client
 * proves nothing, because a program chooses its own.
 */
function isSpoken({ client_id: client, language }) {
  if (client === "http") return false;
  return language ? language.request_source === "speech_recognition" : null;
}

/** Why there are no voice stages, as far as that can be known. */
async function explainMissingTurn({ client_id: client }) {
  const { enabled } = await getDiagnostics();
  const why = enabled
    ? "It may still be running, or it has expired, was cleared, or was never stored."
    : "Storing voice turns is off in Settings.";
  return `No voice turn is stored for this request from ${client}, so its voice stages are not shown. ${why}`;
}

/** Why the steps of a request are not known, as far as that can be known. */
function explainMissingRequest({ storage, coverage }) {
  const lost = "so what happened within the harness is not shown.";
  if (storage === "disabled") return `Storing requests is off in the configuration, ${lost}`;
  if (storage === "unavailable") return `The stored requests cannot be read, ${lost}`;
  const why =
    coverage?.limited || coverage?.unreadable_files
      ? "Not all stored requests were read."
      : "Its record has expired, or was never stored.";
  return `The request of this voice turn is not among the stored ones, ${lost} ${why}`;
}

/**
 * A line that says whether the other record was found. `find` returns `found`, its record, or the
 * text `missing`. `onChange` gets both when that is known, and `null` while it is looked for.
 */
function createLookup(waiting, find, onChange) {
  const status = document.createElement("div");
  status.className = "flow-status";
  status.role = "status";

  async function look() {
    onChange(null);
    status.replaceChildren(...(waiting ? [note(waiting)] : []));
    const { found = null, missing = "" } = await find();
    status.replaceChildren();
    if (missing) {
      const again = document.createElement("button");
      again.className = "quiet-button";
      again.type = "button";
      again.textContent = "Look again";
      again.addEventListener("click", look);
      status.append(note(missing), again);
    }
    onChange({ found, missing });
  }

  look();
  return status;
}

/**
 * Look for the voice turn of a request. One that was not spoken has none, so nothing is asked
 * for. If its record does not say whether it was, a turn that is found is shown, and nothing is
 * said about one that is not.
 */
export function createTurnLookup(record, onChange) {
  const spoken = isSpoken(record);
  if (spoken === false || !record.run_id) return null;

  async function find() {
    try {
      const { turns } = await getStoredTurns({ run: record.run_id });
      if (turns.length) return { found: turns[0].record };
      return spoken ? { missing: await explainMissingTurn(record) } : {};
    } catch (error) {
      console.warn("The voice turn is not available:", error);
      return spoken ? { missing: "The voice turn could not be looked up, so voice stages are not shown." } : {};
    }
  }

  return createLookup(spoken ? "Looking for the voice turn…" : "", find, onChange);
}

/** Look for the request of a voice turn. A turn that never reached the harness has none. */
export function createRequestLookup(turn, onChange) {
  if (!turn.run_id) return null;

  async function find() {
    try {
      const answer = await getActivity({ period: "all", run: turn.run_id });
      const known = answer.requests.find(({ record }) => record.run_id === turn.run_id);
      return known ? { found: known.record } : { missing: explainMissingRequest(answer) };
    } catch (error) {
      console.warn("The request is not available:", error);
      return { missing: "The request could not be looked up, so what happened within the harness is not shown." };
    }
  }

  return createLookup("Looking for the request…", find, onChange);
}
