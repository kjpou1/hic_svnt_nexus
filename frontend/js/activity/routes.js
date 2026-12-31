// Words for how a request was routed.

import { languageName } from "../shared/languages.js";
import { UNKNOWN } from "./format.js";

// What a router, or all of them together, found.
export const ROUTES = {
  selected: "Skill selected",
  no_match: "No match",
  unsupported: "Not supported",
  uncertain: "Uncertain",
  ambiguous: "Ambiguous",
  failed: "Failed",
};

// Why a router did not accept the answer of a model.
export const REASONS = {
  missing_argument: "The model left out a detail that the skill needs",
  not_in_request: "The model gave a text that is not in the request",
  model_call_failed: "The model call failed",
  timeout: "The model took longer than routing may take",
  empty_answer: "The answer was empty",
  answer_truncated: "The answer was cut off",
  invalid_json: "The answer is no valid JSON",
  wrong_fields: "The answer does not have the required fields",
  wrong_type: "The answer has a value of the wrong type",
  unknown_label: "The answer names an unknown skill",
  unknown_language: "The answer names an unknown language",
  unknown_value: "The answer has an unknown value for an argument",
};

/** Words for a value of the backend. One that is not known here is shown as it is. */
export const words = (texts, value) =>
  value === null ? UNKNOWN : (texts[value] ?? value.replaceAll("_", " "));

const LANGUAGE_SOURCES = {
  speech_recognition: "from speech recognition",
  client: "from the client",
  router: "from the router",
};

/** The language of a request and who knew it, such as "English, from speech recognition". */
export const describeRequestLanguage = ({ request, request_source: source }) =>
  `${languageName(request)}, ${words(LANGUAGE_SOURCES, source)}`;
