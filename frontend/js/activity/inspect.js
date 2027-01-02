// What a model was sent and what it answered. It holds what somebody said, so it is asked for
// only by a click, and forgotten when the details close or another page is shown.

import { ApiError, getDiagnostics, getInspectedRun } from "../shared/api.js";
import { describe } from "../shared/dom.js";
import { languageName } from "../shared/languages.js";
import { answerCalls } from "./calls.js";
import { createCopyButtons } from "./export.js";
import { REASONS, ROUTES, describeRequestLanguage, words } from "./routes.js";

/** Functions that close what is open or still being asked for. */
const opened = new Set();

export function forgetInspections() {
  for (const close of opened) close();
}

function create(tag, className, ...content) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...content);
  return element;
}

const note = (text) => create("p", "note", text);
const pretty = (value) => JSON.stringify(value, null, 2);

function part(title, ...content) {
  return create("section", "", create("h4", "", title), ...content);
}

/** A text as it is, also with its line breaks. */
function verbatim(text, label) {
  const block = create("pre", "", text);
  // It scrolls, which the keyboard must be able to do too.
  block.tabIndex = 0;
  block.role = "region";
  block.setAttribute("aria-label", label);
  return block;
}

function folded(title, text) {
  return create("details", "", create("summary", "", title), verbatim(text, title));
}

function facts(entries) {
  const list = create("dl", "facts");
  describe(list, entries);
  return list;
}

// The parts of a body. Whatever an adapter sends differently is still in the complete body.

function parse(body) {
  try {
    const value = JSON.parse(body);
    return value !== null && typeof value === "object" && !Array.isArray(value) ? value : null;
  } catch {
    return null;
  }
}

const ROLES = { system: "System prompt", user: "User message", assistant: "Answer" };

function messageParts(messages) {
  return messages.map(({ role, content }, index) => {
    const name = ROLES[role] ?? String(role);
    const earlier = role !== "system" && index < messages.length - 1;
    const title = earlier ? `Earlier ${name.toLowerCase()}` : name;
    return part(title, verbatim(typeof content === "string" ? content : pretty(content), title));
  });
}

/** Everything that is neither a message nor the schema nor a tool, with the name that the service uses. */
function parameterEntries({ messages, format, tools, ...others }, prefix = "") {
  return Object.entries(others).flatMap(([name, value]) =>
    value !== null && typeof value === "object" && !Array.isArray(value)
      ? parameterEntries(value, `${prefix}${name}.`)
      : [[prefix + name, typeof value === "string" ? value : JSON.stringify(value)]],
  );
}

function submittedParts({ submitted, omitted, secrets_removed: removed }, declared) {
  if (submitted === null) {
    const size = omitted.submitted;
    return [part("Submitted request", note(size ? `Too large to be stored: ${size} bytes.` : "Not known: the provider did not hand it over."))];
  }
  const body = parse(submitted);
  const messages = Array.isArray(body?.messages) ? body.messages : [];
  const instructions = messages.filter(({ role }) => role === "system");
  const rest = messages.filter(({ role }) => role !== "system");
  return [
    ...messageParts(instructions),
    ...(declared.length ? [declarationPart(declared)] : []),
    ...(body?.format ? [part("Response schema", folded("Show the schema", pretty(body.format)))] : []),
    ...(body?.tools ? [part("Offered tools", folded("Show the tools", pretty(body.tools)))] : []),
    ...messageParts(rest),
    ...(body ? [part("Inference parameters", facts(parameterEntries(body)))] : []),
    part("Complete request body", folded(removed ? "Show it as stored, with secrets removed" : "Show it exactly as submitted", submitted)),
  ];
}

// Skills

function describeArgument({ name, description, choices, required, between }) {
  const item = create("li", "", create("code", "", name), ` ${required ? "required" : "optional"} · ${description}`);
  const values = Object.entries(choices ?? {}).map(([value, meaning]) =>
    create("li", "", create("code", "", value), ` ${meaning}`),
  );
  item.append(values.length ? create("ul", "", ...values) : create("span", "note", between ? ` A whole number from ${between[0]} to ${between[1]}.` : " Any text of the request."));
  return item;
}

function declarationPart(skills) {
  const items = skills.map(({ name, description, arguments: declared }) =>
    create(
      "li",
      "",
      create("strong", "", name),
      ` ${description}`,
      declared.length ? create("ul", "", ...declared.map(describeArgument)) : note("No arguments."),
    ),
  );
  return part(
    "Offered skills and their arguments",
    create("ul", "declared", ...items),
    note("As declared by the skills. The model is not told which arguments are required: Nexus checks that."),
  );
}

// The answer

function answerPart({ answer, omitted }, hasAskedForTools) {
  const title = "Raw response";
  if (answer === null) return part(title, note(`Too large to be stored: ${omitted.answer} bytes.`));
  return part(
    title,
    answer ? verbatim(answer, title) : note("The model gave no visible text."),
    ...(hasAskedForTools ? [note("It asked for tools. With which arguments is not stored, on purpose.")] : []),
  );
}

/** Null has two meanings, which only the record of the request tells apart. */
function describeDecidedLanguage(language, resolution) {
  if (language) return languageName(language);
  if (!resolution) return "None: the language that the client knew went first, or the model named none";
  return ["speech_recognition", "client"].includes(resolution.request_source)
    ? `Already known: ${describeRequestLanguage(resolution)}, which takes precedence over the model`
    : "None: the model named no language";
}

function decisionPart(decision, resolution) {
  const title = "Validated decision";
  if (!decision) return part(title, note("None: the call ended before the router could decide."));
  const { outcome, reason, skill, arguments: given, language } = decision;
  return part(
    title,
    facts([
      ["Outcome", words(ROUTES, outcome)],
      ...(reason ? [["Reason", words(REASONS, reason)]] : []),
      ...(skill ? [["Skill", skill]] : []),
      ...Object.entries(given ?? {}).map(([name, value]) => [
        `Argument ${name}`,
        typeof value === "string" ? value : JSON.stringify(value),
      ]),
      ...(skill ? [["Language", describeDecidedLanguage(language, resolution)]] : []),
    ]),
  );
}

function render(record, found, call) {
  const decision = found.decisions.find(({ call_id: id }) => id === call.call_id);
  const removed = call.secrets_removed + (decision?.secrets_removed ?? 0);
  const isForm = Boolean(parse(call.submitted)?.format);
  return [
    create("p", "note", "Private: this contains what was said or written."),
    ...(isForm
      ? [note("The model had to fill in one JSON form. This is constrained output and not native tool calling: it was given no tools.")]
      : []),
    ...(removed ? [create("p", "error", `Secrets removed: ${removed}. So this is not exactly what was sent or answered.`)] : []),
    createCopyButtons("Copy this request", "Copies the record and all model calls of this request, with what was said.", [
      {
        icon: "json",
        name: "Copy as JSON, with what was said",
        create: () => [`${pretty({ contains_conversation_text: true, request: record, inspected: found })}\n`, "as JSON"],
      },
    ]),
    ...submittedParts(call, decision?.declared ?? []),
    answerPart(call, Boolean(record.tool_calls?.some((tool) => tool.requested_by === call.call_id))),
    ...(call.purpose === "routing" ? [decisionPart(decision, record.language)] : []),
  ];
}

const MISSING = "Nothing is stored about the content of this call.";

/** Why, as far as anybody can know it. Whether storing was on at the time is not recorded. */
async function explainMissing(record, found) {
  if (found?.calls.length) return `${MISSING} Other calls of this request are stored. Why this one is not is not recorded.`;
  let status;
  try {
    status = await getDiagnostics();
  } catch {
    return `${MISSING} “Store model calls” in Settings was off, or the content has expired or was deleted.`;
  }
  const hours = status.retention_hours;
  if (Date.now() - Date.parse(record.recorded_at) > hours * 3_600_000) {
    return `${MISSING} The request is older than ${hours} h, and content is deleted after that time. Whether there was any is not recorded.`;
  }
  return status.inference_enabled
    ? `${MISSING} “Store model calls” in Settings is on now. It was off at the time, or the content was deleted or lost. Which of these is not recorded.`
    : `${MISSING} “Store model calls” in Settings is off. Whether it was on at the time is not recorded.`;
}

async function load(record, callId) {
  let found = null;
  try {
    found = await getInspectedRun(record.run_id);
  } catch (error) {
    if (!(error instanceof ApiError)) return [note("Nexus did not answer.")];
    if (error.status !== 404) return [note(error.message)];
  }
  const call = found?.calls.find(({ call_id: id }) => id === callId);
  return call ? render(record, found, call) : [note(await explainMissing(record, found))];
}

/**
 * A button that shows the content of `call` of `record`, and hides it again. Or why there is
 * none, if that is certain without asking.
 */
export function createInspection(record, call) {
  const callId = call.call_id;
  if (!callId) return note("Its content cannot be looked for: the record is from before calls had identifiers.");
  // The agent loop hands over only the first call. See harness/loop.py.
  if (answerCalls(record).indexOf(call) > 0) {
    return note("Content not stored, on purpose: this call may have been sent arguments and results of tools, which Nexus does not keep.");
  }
  const button = create("button", "quiet-button", "Inspect");
  button.type = "button";
  const output = create("div", "inspection-content");
  const root = create("div", "inspection", button, output);

  function close() {
    opened.delete(close);
    output.replaceChildren();
    button.textContent = "Inspect";
    button.setAttribute("aria-expanded", "false");
  }

  close();
  button.addEventListener("click", async () => {
    if (opened.has(close)) {
      close();
      return;
    }
    opened.add(close);
    button.textContent = "Hide content";
    button.setAttribute("aria-expanded", "true");
    const loading = note("Loading…");
    loading.role = "status";
    output.replaceChildren(loading);
    const content = await load(record, callId);
    // Closed meanwhile, or closed and opened again.
    if (loading.isConnected) output.replaceChildren(...content);
  });
  return root;
}
