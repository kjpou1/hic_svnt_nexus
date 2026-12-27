/** Only touch the DOM on change, so that screen readers are not interrupted. */
export function setText(element, text) {
  if (element.textContent !== text) {
    element.textContent = text;
  }
}

export function setStatus(element, label, tone) {
  setText(element, label);
  element.dataset.tone = tone;
}

/** Copy a template; `field(name)` finds its element with that `data-field`. */
export function instantiate(templateId) {
  const root = document.getElementById(templateId).content.cloneNode(true).firstElementChild;
  return { root, field: (name) => root.querySelector(`[data-field="${name}"]`) };
}

/** Append terms and descriptions to a `dl`; each pair is wrapped for layout. */
export function describe(list, entries) {
  for (const [label, value] of entries) {
    const pair = document.createElement("div");
    const term = document.createElement("dt");
    const description = document.createElement("dd");
    term.textContent = label;
    description.textContent = value;
    pair.append(term, description);
    list.append(pair);
  }
}
