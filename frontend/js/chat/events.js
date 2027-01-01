const isObject = (value) => typeof value === "object" && value !== null;
const isText = (value) => typeof value === "string" && value !== "";

const OUTCOMES = ["answered", "unsupported"];

// What the page relies on. Other event types only need a consistent identity.
const VALID = {
  run_started: (event) => isText(event.conversation_id),
  skill_started: (event) => isText(event.skill),
  skill_finished: (event) => isText(event.skill) && Number.isFinite(event.seconds),
  model_started: (event) => isText(event.provider) && isText(event.model),
  answer_delta: (event) => isText(event.text),
  tool_started: (event) => isText(event.tool) && isObject(event.arguments),
  tool_finished: (event) => isText(event.outcome) && Number.isFinite(event.seconds),
  run_completed: ({ response }) =>
    isObject(response) && isText(response.text) && OUTCOMES.includes(response.outcome),
  run_failed: (event) => isText(event.code) && isText(event.message),
};

/**
 * Yield the events of one run of `conversationId`, or throw at the first that
 * is malformed, out of place or belongs to another run.
 */
export async function* validated(events, conversationId) {
  let runId = null;
  for await (const event of events) {
    if (!isObject(event) || !isText(event.type) || !isText(event.run_id)) {
      throw new Error("received something that is not a run event");
    }
    const first = runId === null;
    if (first !== (event.type === "run_started")) {
      throw new Error(`unexpected position of ${event.type}`);
    }
    if (first && event.conversation_id !== conversationId) {
      throw new Error("received a run of another conversation");
    }
    runId ??= event.run_id;
    if (event.run_id !== runId) {
      throw new Error("received an event of another run");
    }
    if (Object.hasOwn(VALID, event.type) && !VALID[event.type](event)) {
      throw new Error(`malformed ${event.type}`);
    }
    yield event;
  }
}
