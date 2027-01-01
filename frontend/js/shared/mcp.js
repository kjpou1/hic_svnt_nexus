// What the Settings page and the Lab say about MCP servers. Nothing here comes from a server.

/** Why a contact failed. */
const FAILURES = {
  unavailable: "the server cannot be reached, or has an error of its own",
  redirected: "the server sends requests to another address",
  unauthenticated: "the server refused the access",
  rejected: "the server refused the request",
  timeout: "the time limit was reached",
  too_large: "the answer is too large",
  invalid_response: "the answer is not usable. Is this the address of an MCP server?",
};
const STEPS = { connect: "while connecting", list: "while asking for the tools", call: "during a call" };

/** Why nothing was sent, by the code of the answer. */
export const DENIALS = {
  disabled: "the server is disabled",
  busy: "a contact is already running",
  not_activated: "the file was changed. Activate it first",
  not_confirmed: "its address, access or variable is not confirmed. Activate it first",
  key_missing: "its key is missing in .env",
  key_unusable: "the value in .env has characters that no key can have",
  key_unreadable: ".env cannot be read",
  variable_of_nexus: "its variable belongs to Nexus itself",
  unknown_server: "it no longer exists",
};

export const timeOf = (text) => new Date(text).toLocaleTimeString();

export const describeFound = ({ tools, at }) => `${tools} ${tools === 1 ? "tool" : "tools"} found at ${timeOf(at)}`;

export function describeConnection({ contact }) {
  if (!contact) return "Not checked since Nexus started";
  if (!contact.error) return `Answered at ${timeOf(contact.at)}, after ${contact.seconds.toFixed(1)} s`;
  return `Failed at ${timeOf(contact.at)}, ${STEPS[contact.step]}`;
}

export function describeProblem({ contact }) {
  if (!contact?.error) return "";
  const elsewhere = contact.elsewhere ? `: ${contact.elsewhere}. Nothing was sent there` : "";
  return `The contact failed: ${FAILURES[contact.error] ?? contact.error}${elsewhere}.`;
}

export const describeClaims = (claims) =>
  Object.keys(claims).length
    ? `The server claims, unchecked: ${Object.entries(claims)
        .map(([name, value]) => `${name}: ${value ? "yes" : "no"}`)
        .join(", ")}`
    : "";
