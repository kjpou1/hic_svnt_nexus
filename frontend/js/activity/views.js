// Tabs for the views of one request or voice turn. Only one view is shown at a time.

const VIEWS = { diagnostics: "Diagnostics", execution: "Execution", performance: "Performance", usage: "Usage & Cost" };

function create(tag, className, text = "") {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  return element;
}

/**
 * `contents` has a function for each view, which is called when the view is first shown. The
 * first one is shown at once. `id` must be unique in the page. `onShow` gets the name of a view
 * before it appears.
 */
export function createViews(id, label, contents, onShow = () => {}) {
  const tabs = create("div", "detail-tabs");
  tabs.role = "tablist";
  tabs.setAttribute("aria-label", label);
  const names = Object.keys(contents);
  const buttons = {};
  const panels = {};
  let chosen;

  function show(name) {
    onShow(name);
    chosen = name;
    if (!panels[name].hasChildNodes()) panels[name].append(...contents[name]());
    for (const each of names) {
      const isShown = each === name;
      buttons[each].setAttribute("aria-selected", String(isShown));
      buttons[each].tabIndex = isShown ? 0 : -1;
      panels[each].hidden = !isShown;
    }
  }

  for (const name of names) {
    const button = (buttons[name] = create("button", "", VIEWS[name]));
    button.type = "button";
    button.role = "tab";
    button.id = `${id}-tab-${name}`;
    button.setAttribute("aria-controls", `${id}-panel-${name}`);
    button.addEventListener("click", () => show(name));
    const panel = (panels[name] = create("div", "detail-view"));
    panel.role = "tabpanel";
    panel.id = `${id}-panel-${name}`;
    panel.setAttribute("aria-labelledby", button.id);
    tabs.append(button);
  }
  tabs.addEventListener("keydown", (event) => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!move) return;
    event.preventDefault();
    const next = names[(names.indexOf(chosen) + move + names.length) % names.length];
    show(next);
    buttons[next].focus();
  });
  show(names[0]);
  return { elements: [tabs, ...names.map((name) => panels[name])], show };
}
