// What a tool has answered. A stranger wrote it: it is shown as text, and nothing in it is loaded or opened.

import { setText } from "../shared/dom.js";

const MAX_ADDRESSES = 100;
const ADDRESS = /https?:\/\/[^\s<>"'`\\]+/gi;
// Control characters, and those that change the direction of a text and so what it seems to say.
const HIDDEN = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]/g;

const element = (id) => document.getElementById(id);
const copyButton = element("lab-copy");
const copyResult = element("lab-copied");

const visible = (text) =>
  text.replace(HIDDEN, (sign) => `⟨U+${sign.charCodeAt(0).toString(16).toUpperCase().padStart(4, "0")}⟩`);

function* textsIn(value) {
  if (typeof value === "string") yield value;
  else if (typeof value === "object" && value !== null) for (const item of Object.values(value)) yield* textsIn(item);
}

/** Each address once. Whether they are sources, nobody here can know. */
export function findAddresses(value) {
  const found = new Map();
  for (const text of textsIn(value)) {
    for (const [match] of text.matchAll(ADDRESS)) {
      // The end of a sentence or a bracket around it is no part of an address.
      let address = match.replace(/[.,;:!?*\]}]+$/, "");
      if (address.endsWith(")") && !address.includes("(")) address = address.replace(/\)[.,;:!?)]*$/, "");
      try {
        const url = new URL(address);
        found.set(url.href, url.host);
      } catch {
        // It only looked like one.
      }
    }
  }
  return [...found];
}

function addressItem([href, host]) {
  const item = document.createElement("li");
  const link = document.createElement("a");
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.referrerPolicy = "no-referrer";
  const place = document.createElement("strong");
  // The place that would really be opened, whatever the rest looks like.
  place.textContent = host;
  link.append(place, ` ${visible(href)}`);
  item.append(link);
  return item;
}

/** The last answer that is on the page, so that a poll does not build it again. */
let shown = null;

export function renderAnswer(answer) {
  element("lab-answer").hidden = !answer;
  if (answer === shown) return;
  shown = answer;
  setText(copyResult, "");
  if (!answer) return;
  const { text, structured, omitted, truncated, raw } = answer;
  setText(element("lab-answer-text"), visible(text) || "This tool sent no text.");
  const notes = [];
  if (truncated) notes.push("The text is longer, and was cut here. The whole answer has all of it.");
  if (omitted.length) notes.push(`Not shown as text: ${[...new Set(omitted)].join(", ")}. See the whole answer.`);
  setText(element("lab-answer-note"), notes.join(" "));
  const hasData = structured !== null;
  setText(element("lab-answer-data"), hasData ? visible(JSON.stringify(structured, null, 2)) : "");
  element("lab-answer-data").hidden = !hasData;
  setText(element("lab-answer-no-data"), hasData ? "" : "This tool sent no structured data.");
  const addresses = findAddresses(raw ?? [text, structured]);
  element("lab-addresses").replaceChildren(...addresses.slice(0, MAX_ADDRESSES).map(addressItem));
  const more = addresses.length > MAX_ADDRESSES ? `The first ${MAX_ADDRESSES} of ${addresses.length}. ` : "";
  setText(
    element("lab-addresses-note"),
    addresses.length ? `${more}Nothing was loaded from them. A link opens in a new tab.` : "No address was found.",
  );
  setText(element("lab-answer-raw"), visible(JSON.stringify(raw, null, 2)));
}

copyButton.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(JSON.stringify(shown.raw, null, 2));
    setText(copyResult, "Copied.");
  } catch {
    setText(copyResult, "The browser does not allow copying.");
  }
});
