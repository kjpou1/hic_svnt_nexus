import { ApiError, createConversation, sendMessage } from "../shared/api.js";
import { validated } from "./events.js";

const REFUSALS = {
  404: "This conversation no longer exists; Nexus may have restarted. Send the message again to start a new one.",
  409: "This conversation is still busy with another message. Try again in a moment.",
  503: "All conversations are in use. Try again later.",
};

// The statuses with which Nexus refuses a message. Anything else, such as a
// proxy error, does not prove that the message was not handled.
const MESSAGE_REFUSED = [404, 409, 422];

const UNKNOWN = {
  kind: "unknown",
  text: "No valid result arrived. Nexus may or may not have handled this message, and it was not sent again.",
};

const STOPPED = {
  kind: "stopped",
  text: "You stopped waiting for this message. If Nexus had already finished it, it remains in the conversation history.",
};

/**
 * A conversation with Nexus, created when the first message is sent.
 *
 * Nothing is ever sent twice: once a message has been submitted, a missing
 * answer does not reveal whether Nexus handled it.
 */
export class Conversation {
  #id = null;

  /**
   * Send a message and report each run event to `onEvent`.
   *
   * Resolves to `{ kind, text }`, where `kind` is one of:
   * - `answered`, `unsupported`, `failed`: how Nexus ended the run
   * - `refused`: Nexus did not start a run
   * - `stopped`: `signal` was aborted before the run was seen to end; it may
   *   still have completed
   * - `unknown`: the message was submitted, but no valid result arrived
   */
  async send(text, signal, onEvent) {
    let submitted = false;
    try {
      this.#id ??= await createConversation(signal);
      submitted = true;
      const events = sendMessage(this.#id, text, signal);
      for await (const event of validated(events, this.#id)) {
        onEvent(event);
        if (event.type === "run_completed") {
          const { outcome, text: reply } = event.response;
          return { kind: outcome, text: reply };
        }
        if (event.type === "run_failed") {
          return { kind: "failed", text: event.message };
        }
      }
      return UNKNOWN;
    } catch (error) {
      if (signal.aborted) {
        return submitted ? STOPPED : { kind: "stopped", text: "Stopped before sending." };
      }
      const status = error instanceof ApiError ? error.status : null;
      if (!submitted || MESSAGE_REFUSED.includes(status)) {
        if (submitted && status === 404) this.#id = null;
        const reason = REFUSALS[status] ?? (status ? error.message : "Nexus cannot be reached.");
        return { kind: "refused", text: reason };
      }
      console.error("No result for the submitted message:", error);
      return UNKNOWN;
    }
  }
}
