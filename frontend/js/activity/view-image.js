// Draws elements of the page into an image, with the style sheets and the theme of the page. The
// browser does it: an SVG image can contain HTML, and a canvas turns it into a PNG. Nothing is
// loaded for it, because such an image may not load anything.

import { PreparationError } from "./export.js";

const WIDTH = 560;
/** Pixels for each pixel of the style sheets, so that text stays sharp. */
const SCALE = 2;
/** The longest side that the canvas of every supported browser has. Beyond it, some draw nothing. */
const MAX_SIDE = 16_384;
const XHTML = "http://www.w3.org/1999/xhtml";

/** Not allowed in XML, not even escaped. A name of a device might contain them. */
const FORBIDDEN = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff]|[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g;

function getTheme() {
  const chosen = document.documentElement.style.colorScheme;
  return chosen || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
}

/**
 * The style sheets as they were written. What `cssText` returns is not the same: it leaves out a
 * border with a variable if a later line changes one side of it.
 */
async function collectStyles(theme) {
  const sheets = [...document.styleSheets].map(async ({ href }) => {
    // The browser has them already, so this also works while Nexus does not answer.
    const response = await fetch(href, { cache: "force-cache" });
    if (!response.ok) throw new Error(`${href} returned HTTP ${response.status}`);
    return response.text();
  });
  return [
    ...(await Promise.all(sheets)),
    `:root { color-scheme: ${theme}; font-size: 16px; }`,
    "body { display: block; height: auto; }",
  ].join("\n");
}

/** The symbols of the page are not in the image, so each icon gets its own shapes. */
function inlineIcons(root) {
  for (const use of root.querySelectorAll("use")) {
    const symbol = document.querySelector(use.getAttribute("href"));
    const icon = use.parentNode;
    icon.setAttribute("viewBox", symbol.getAttribute("viewBox"));
    icon.replaceChildren(...[...symbol.childNodes].map((each) => each.cloneNode(true)));
  }
}

function createElement(tag, className, ...content) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...content);
  return element;
}

function createPage(title, lines, content, styles) {
  const facts = createElement("dl", "facts");
  for (const [label, value] of lines) {
    facts.append(createElement("div", "", createElement("dt", "", label), createElement("dd", "", value)));
  }
  const header = createElement("header", "", createElement("h2", "", title), facts);
  const style = createElement("style", "", styles);
  const root = createElement("div", "view-image console", style, header, ...content);
  root.style.width = `${WIDTH}px`;
  inlineIcons(root);
  return root;
}

/**
 * How high it is, in a document of its own that is as wide as the image. So rules for the width of
 * a window are the same in both, whatever the window of the page is.
 */
async function measureHeight(markup) {
  const frame = document.createElement("iframe");
  frame.setAttribute("aria-hidden", "true");
  frame.tabIndex = -1;
  // Scripts would be off, but the page can still look into it.
  frame.sandbox = "allow-same-origin";
  frame.style.cssText = `position: fixed; top: 0; left: -${WIDTH * 2}px; width: ${WIDTH}px; height: 10px; border: 0;`;
  const loaded = new Promise((resolve) => frame.addEventListener("load", resolve, { once: true }));
  frame.srcdoc = "<!doctype html>";
  document.body.append(frame);
  try {
    await loaded;
    const parsed = new DOMParser().parseFromString(markup, "application/xhtml+xml");
    const root = frame.contentDocument.importNode(parsed.documentElement, true);
    frame.contentDocument.body.append(root);
    return Math.ceil(root.getBoundingClientRect().height);
  } finally {
    frame.remove();
  }
}

/**
 * A PNG with all of `content` below a title and `lines`, which are pairs of texts. If it is too
 * long for a canvas, `scale` is less than 1, and the whole is smaller. Nothing is ever cut off.
 */
export async function createImage(title, lines, content) {
  try {
    const page = createPage(title, lines, content, await collectStyles(getTheme()));
    const markup = new XMLSerializer().serializeToString(page).replace(FORBIDDEN, "\ufffd");
    const height = await measureHeight(markup);
    // The height was rounded up, so the background must reach further than the page.
    const size = `width="${WIDTH}" height="${height}"`;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" ${size}><foreignObject ${size}><div xmlns="${XHTML}" style="height: ${height}px; background: var(--surface)">${markup}</div></foreignObject></svg>`;
    const image = new Image();
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    await image.decode();

    const scale = Math.min(1, MAX_SIDE / (height * SCALE));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(WIDTH * SCALE * scale);
    canvas.height = Math.floor(height * SCALE * scale);
    canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
    if (!blob) throw new Error("The canvas returned no image");
    return { blob, scale };
  } catch (error) {
    console.warn("The image could not be drawn:", error);
    throw new PreparationError("the image could not be drawn.");
  }
}
