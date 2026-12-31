// The voice turn of a request, for the views that show it. It is asked for without what was said.

import { getDiagnostics, getStoredTurns } from "../shared/api.js";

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
async function explainMissing({ client_id: client }) {
  const { enabled } = await getDiagnostics();
  const why = enabled
    ? "It may still be running, or it has expired, was cleared, or was never stored."
    : "Storing voice turns is off in Settings.";
  return `No voice turn is stored for this request from ${client}, so its voice stages are not shown. ${why}`;
}

/**
 * A line that says whether the turn was found, and `show` is called with its record if so.
 * A request that was not spoken has no turn, so nothing is asked for. If its record does not say
 * whether it was, a turn that is found is shown, and nothing is said about one that is not.
 */
export function createTurnLookup(record, show) {
  const status = document.createElement("div");
  status.className = "flow-status";
  status.role = "status";
  const spoken = isSpoken(record);
  if (spoken === false || !record.run_id) return status;

  async function find() {
    status.replaceChildren(...(spoken ? [note("Looking for the voice turn…")] : []));
    let text;
    try {
      const { turns } = await getStoredTurns({ run: record.run_id });
      if (turns.length) {
        show(turns[0].record);
        status.replaceChildren();
        return;
      }
      if (!spoken) return;
      text = await explainMissing(record);
    } catch (error) {
      console.warn("The voice turn is not available:", error);
      if (!spoken) return;
      text = "The voice turn could not be looked up, so voice stages are not shown.";
    }
    const again = document.createElement("button");
    again.className = "quiet-button";
    again.type = "button";
    again.textContent = "Look again";
    again.addEventListener("click", find);
    status.replaceChildren(note(text), again);
  }

  find();
  return status;
}
