// The model and tool calls for the answer of a request, as its record has them. Calls of routers
// are not among them. Nothing here touches the page.

const isKnown = (value) => value !== null && value !== undefined;

/** All recorded model calls for the answer or of the skill, in their order. */
export const answerCalls = ({ earlier_model_calls: earlier, model_call: last }) =>
  [...(earlier ?? []), last].filter(Boolean);

/** Whether the record can say how many calls there were. Earlier ones have no lists. */
export const hasCallLists = ({ earlier_model_calls: earlier, tool_calls: tools }) =>
  Array.isArray(earlier) && Array.isArray(tools);

/**
 * Model and tool calls in the order of execution: a tool follows the call that asked for it, and
 * comes before the next one. That order needs no times, which a tool that never began has not.
 * One whose model call is not in the record comes last.
 */
export function listSteps(record) {
  const models = answerCalls(record);
  const tools = record.tool_calls ?? [];
  const asked = (call) => (call.call_id ? tools.filter((tool) => tool.requested_by === call.call_id) : []);
  const steps = models.flatMap((call) => [
    { kind: "model", call, tools: asked(call) },
    ...asked(call).map((tool) => ({ kind: "tool", call: tool })),
  ]);
  const placed = new Set(steps.map(({ call }) => call));
  steps.push(...tools.filter((tool) => !placed.has(tool)).map((call) => ({ kind: "tool", call })));
  const count = { model: 0, tool: 0 };
  return steps.map((step) => ({ ...step, number: (count[step.kind] += 1) }));
}

/** The verified tokens of all these calls: `tokens` is null if no call reported them. */
export function sumTokens(record, name) {
  const calls = answerCalls(record);
  const known = calls
    .map(({ reported_by_service: report }) => (report?.verified ? report.verified_usage?.[name] : null))
    .filter(isKnown);
  return {
    tokens: known.length ? known.reduce((total, value) => total + value, 0) : null,
    calls: known.length,
    isComplete: known.length === calls.length,
  };
}

/** When the first text of a call arrived, since the beginning of the request. */
export function firstTextOf({ measured_by_nexus: measured }) {
  if (!isKnown(measured.offset_seconds) || !isKnown(measured.first_text_seconds)) return null;
  return measured.offset_seconds + measured.first_text_seconds;
}
