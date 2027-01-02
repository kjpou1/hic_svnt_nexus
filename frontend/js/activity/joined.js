// What Execution, Performance and Usage & Cost have in common: each shows a request together with its voice
// turn, from whichever of the two somebody has opened, and can be copied as it is shown.

import { createRequestLookup, createTurnLookup } from "./turn-lookup.js";
import { createViewExport } from "./view-export.js";

function create(className, ...content) {
  const element = document.createElement("div");
  element.className = className;
  element.append(...content);
  return element;
}

/** Nobody can open anything in an image. */
function unfold(elements) {
  for (const details of elements.flatMap((each) => [...each.querySelectorAll("details")])) details.open = true;
  return elements;
}

/**
 * `name` is "execution", "performance" or "usage". `known` has the `request` or the `turn`, and the other
 * one is looked for. `draw` returns the elements for both, and with `isImage`, without buttons.
 */
export function createJoinedView(name, known, draw) {
  // `missing` says why the other record is not there, if it should be.
  let shown = { request: null, turn: null, missing: "", ...known };
  const chart = create(name, ...draw(shown, false));
  const copies = createViewExport(name, () => shown, () => unfold(draw(shown, true)));
  const other = shown.request ? "turn" : "request";

  function onChange(result) {
    // A copy must not lack what only was not there yet.
    copies.setWaiting(!result);
    if (!result) return;
    shown = { ...shown, missing: result.missing };
    if (!result.found) return;
    shown[other] = result.found;
    chart.replaceChildren(...draw(shown, false));
  }

  const lookup = shown.request ? createTurnLookup(shown.request, onChange) : createRequestLookup(shown.turn, onChange);
  return create(name, copies.root, ...(lookup ? [lookup] : []), chart);
}
