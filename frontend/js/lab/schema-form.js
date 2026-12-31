// Controls for the arguments of any tool, made from its JSON Schema. Nothing here knows a tool or a service, and
// nothing decides whether arguments are valid: that is up to Nexus and the server.

/** They describe the arguments as a whole, in a way that single controls cannot show. */
const WHOLE = ["$ref", "$dynamicRef", "allOf", "anyOf", "oneOf", "not", "if", "const", "enum"];
const PLAIN = ["type", "title", "description", "default", "examples", "$schema", "$id", "$comment", "$defs", "definitions"];
/** What each kind of control shows. Everything else is named beside it. */
const SHOWN = {
  text: [],
  choice: ["enum"],
  truth: [],
  number: ["minimum", "maximum"],
  lines: ["items"],
  choices: ["items"],
  json: null,
};

const isObject = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
const isTexts = (value) => Array.isArray(value) && value.every((item) => typeof item === "string");
const has = (schema, names) => names.some((name) => Object.hasOwn(schema, name));

const isNull = (schema) => isObject(schema) && schema.type === "null" && Object.keys(schema).every((n) => PLAIN.includes(n));

/**
 * "This, or null" as only this: many libraries describe each optional argument so. Not sending it says the same,
 * and an explicit null is left to the JSON editor. Anything else is returned as it is.
 */
function withoutNull(schema) {
  if (!isObject(schema)) return schema;
  if (Array.isArray(schema.type) && schema.type.length === 2 && schema.type.includes("null")) {
    const plain = { ...schema, type: schema.type.find((type) => type !== "null") };
    if (Array.isArray(plain.enum)) plain.enum = plain.enum.filter((value) => value !== null);
    return plain;
  }
  const word = ["anyOf", "oneOf"].find((name) => Array.isArray(schema[name]) && schema[name].length === 2);
  if (!word) return schema;
  const { [word]: parts, ...outer } = schema;
  const others = parts.filter((part) => !isNull(part));
  if (others.length !== 1 || !isObject(others[0])) return schema;
  // Two rules of the same name would both apply, and one control cannot show that.
  const isClear = Object.keys(outer).every((name) => PLAIN.includes(name) && name !== "type");
  return isClear ? { ...others[0], ...outer } : schema;
}

function kindOf(schema) {
  if (!isObject(schema) || has(schema, WHOLE.filter((name) => name !== "enum"))) return "json";
  const { type, items } = schema;
  if (Object.hasOwn(schema, "enum")) return type === "string" && isTexts(schema.enum) ? "choice" : "json";
  if (type === "string") return "text";
  if (type === "boolean") return "truth";
  if (type === "integer" || type === "number") return "number";
  if (type !== "array" || !isObject(items) || items.type !== "string") return "json";
  if (has(items, WHOLE.filter((name) => name !== "enum"))) return "json";
  if (!Object.hasOwn(items, "enum")) return "lines";
  return isTexts(items.enum) ? "choices" : "json";
}

function create(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children);
  return node;
}

function createText() {
  // Grows with its text, and keeps the lines of what is pasted.
  const control = create("textarea", { rows: 1 });
  return {
    control,
    read: () => control.value || undefined,
    write: (value) => (control.value = value ?? ""),
  };
}

/** `values` are what can be chosen. An empty text is one too, and not the same as nothing. */
function createChoice(values, labelOf, unset) {
  const options = values.map((value, index) => new Option(labelOf(value), String(index)));
  const control = create("select", {}, new Option(unset, ""), ...options);
  return {
    control,
    read: () => (control.value === "" ? undefined : values[Number(control.value)]),
    write: (value) => (control.value = values.includes(value) ? String(values.indexOf(value)) : ""),
  };
}

function createNumber({ type, minimum, maximum }) {
  const control = create("input", { type: "number", step: type === "integer" ? "1" : "any" });
  if (Number.isFinite(minimum)) control.min = minimum;
  if (Number.isFinite(maximum)) control.max = maximum;
  // Steps are counted from the smallest value, which could make each whole number invalid.
  if (type === "integer" && !Number.isInteger(minimum ?? 0)) control.min = Math.ceil(minimum);
  return {
    control,
    read() {
      // The browser gives no value for something that is no number.
      if (control.validity.badInput) throw new SyntaxError("no number");
      return control.value === "" ? undefined : control.valueAsNumber;
    },
    write: (value) => (control.value = value ?? ""),
  };
}

function createLines() {
  const control = create("textarea", { rows: 2, placeholder: "One for each line" });
  return {
    control,
    read() {
      const lines = control.value.split("\n").filter((line) => line !== "");
      return lines.length ? lines : undefined;
    },
    write: (value) => (control.value = (value ?? []).join("\n")),
  };
}

function createChoices(values) {
  const boxes = values.map((value) => create("input", { type: "checkbox", value }));
  const labels = boxes.map((box, index) => create("label", {}, box, ` ${values[index] || "(empty)"}`));
  return {
    control: create("div", { className: "lab-boxes" }, ...labels),
    isGroup: true,
    read() {
      const chosen = values.filter((_, index) => boxes[index].checked);
      return chosen.length ? chosen : undefined;
    },
    write: (value) => boxes.forEach((box, index) => (box.checked = (value ?? []).includes(values[index]))),
  };
}

function createJson() {
  const control = create("textarea", { rows: 2, placeholder: "JSON", spellcheck: false });
  return {
    control,
    read() {
      if (!control.value.trim()) return undefined;
      return JSON.parse(control.value);
    },
    write: (value) => (control.value = value === undefined ? "" : JSON.stringify(value, null, 2)),
  };
}

const CREATE = {
  text: createText,
  choice: (schema, unset) => createChoice(schema.enum, (value) => value || "(empty)", unset),
  truth: (_, unset) => createChoice([true, false], (value) => (value ? "Yes" : "No"), unset),
  number: createNumber,
  lines: createLines,
  choices: (schema) => createChoices(schema.items.enum),
  json: createJson,
};

function describeHints(schema, kind) {
  if (!isObject(schema)) return [];
  const hints = [];
  // Null only says once more that it is optional.
  if (Object.hasOwn(schema, "default") && schema.default !== null) {
    hints.push(`Default of the server: ${JSON.stringify(schema.default)}.`);
  }
  if (kind === "number") {
    if (Number.isFinite(schema.minimum)) hints.push(`At least ${schema.minimum}.`);
    if (Number.isFinite(schema.maximum)) hints.push(`At most ${schema.maximum}.`);
  }
  if (kind === "json") {
    hints.push("As JSON, because there is no control for this kind of argument.");
    return hints;
  }
  const known = [...PLAIN, ...SHOWN[kind]];
  const others = Object.keys(schema).filter((name) => !known.includes(name));
  if (isObject(schema.items)) {
    const inner = Object.keys(schema.items).filter((name) => !PLAIN.includes(name) && name !== "enum");
    others.push(...inner.map((name) => `items.${name}`));
  }
  if (others.length) hints.push(`More rules, not shown here: ${others.join(", ")}.`);
  return hints;
}

function createField(name, original, required, index) {
  const schema = withoutNull(original);
  const kind = kindOf(schema);
  const field = CREATE[kind](schema, required ? "Choose" : "Server default");
  const id = `lab-argument-${index}`;
  const title = isObject(schema) && typeof schema.title === "string" && schema.title !== name ? schema.title : "";
  const heading = [name, title && ` · ${title}`, required && " (required)"].filter(Boolean).join("");
  const label = create(field.isGroup ? "span" : "label", { id: `${id}-label`, textContent: heading });
  const texts = [isObject(schema) && typeof schema.description === "string" ? schema.description : ""];
  const note = create("p", { id: `${id}-note`, className: "note" });
  // Only as text: a stranger may have written it.
  note.textContent = [...texts, ...describeHints(schema, kind)].filter(Boolean).join("\n");
  const { control } = field;
  control.id = id;
  control.setAttribute("aria-describedby", note.id);
  if (field.isGroup) {
    control.setAttribute("role", "group");
    control.setAttribute("aria-labelledby", label.id);
  } else {
    label.htmlFor = id;
    control.required = required;
    control.autocomplete = "off";
  }
  return { ...field, name, required, root: create("div", { className: "lab-field" }, label, control, note) };
}

/** Folded, because a tool may have many of them and most calls need none. */
function createOptional(fields, isOpen) {
  const summary = create("summary");
  const note = create("p", {
    className: "note",
    textContent: "What you do not set is not sent, and the server then uses its default.",
  });
  const root = create("details", { className: "lab-optional", open: isOpen }, summary, note, ...fields.map((f) => f.root));
  // The browser cannot point to a control that is folded away, and would only refuse to go on.
  root.addEventListener("invalid", () => (root.open = true), true);
  const count = (set) => (summary.textContent = `Optional arguments (${fields.length}${set ? `, ${set} set` : ""})`);
  count(0);
  return { root, count };
}

/** Equal as JSON. The order of the names does not matter. */
function isSame(a, b) {
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((item, i) => isSame(item, b[i]));
  }
  if (!isObject(a) || !isObject(b)) return a === b;
  const names = Object.keys(a);
  return names.length === Object.keys(b).length && names.every((n) => Object.hasOwn(b, n) && isSame(a[n], b[n]));
}

/** Whether this page can count so far. Beyond, it would change a number that is only read. */
function isExact(value) {
  if (typeof value === "number") return !Number.isInteger(value) || Number.isSafeInteger(value);
  return typeof value !== "object" || value === null || Object.values(value).every(isExact);
}

/** Why there can be no form for `schema`, or "" if there can. */
export function whyNoForm(schema) {
  const found = WHOLE.filter((name) => Object.hasOwn(schema, name));
  if (found.length) return `The schema has rules for all arguments together (${found.join(", ")}), which a form cannot show.`;
  if (!isObject(schema.properties)) return "The schema does not say which arguments there are.";
  return "";
}

/**
 * Controls for all arguments of `schema`. `read` returns those that are set, and throws if one is not finished.
 * `write` shows other arguments, and returns whether the controls can show them completely.
 */
export function createForm(schema) {
  const required = isTexts(schema.required) ? schema.required : [];
  const names = [...new Set([...Object.keys(schema.properties), ...required])];
  // The required ones first: a tool may have many.
  names.sort((a, b) => required.includes(b) - required.includes(a));
  const fields = names.map((name, index) => {
    const property = Object.hasOwn(schema.properties, name) ? schema.properties[name] : true;
    return createField(name, property, required.includes(name), index);
  });
  const optional = fields.filter((field) => !field.required);
  const folded = optional.length ? createOptional(optional, optional.length === fields.length) : null;
  const known = [...PLAIN, "properties", "required", "additionalProperties"];
  const others = Object.keys(schema).filter((name) => !known.includes(name));

  function read() {
    const entries = [];
    let unfinished = false;
    for (const { name, control, isGroup, read: readField } of fields) {
      let value;
      let problem = "";
      try {
        value = readField();
      } catch {
        problem = "This is not finished.";
        unfinished = true;
      }
      if (!isGroup) control.setCustomValidity(problem);
      if (value !== undefined) entries.push([name, value]);
    }
    folded?.count(entries.filter(([name]) => !required.includes(name)).length);
    if (unfinished) throw new SyntaxError("an argument is not finished");
    // Also right for a name such as `__proto__`.
    return Object.fromEntries(entries);
  }

  function write(values) {
    for (const field of fields) {
      try {
        field.write(Object.hasOwn(values, field.name) ? values[field.name] : undefined);
      } catch {
        return false;
      }
    }
    try {
      return isExact(values) && isSame(read(), values);
    } catch {
      return false;
    }
  }

  return {
    elements: [...fields.filter((field) => field.required), ...(folded ? [folded] : [])].map(({ root }) => root),
    note: others.length ? `The schema has more rules, not shown here: ${others.join(", ")}.` : "",
    read,
    write,
  };
}
