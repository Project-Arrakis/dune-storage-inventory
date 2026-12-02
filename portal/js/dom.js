// Safe element building. Feed data reaches the page only as text nodes: there is no HTML string anywhere,
// and no attribute that can run code or carry a style is accepted (tests/hygiene.test.mjs checks both).

const ALLOWED = new Set(["id", "class", "role", "type", "tabindex", "hidden", "href", "title", "for", "name", "open", "accept", "disabled", "colspan", "scope", "value", "max"]);

function allowed(name) {
  return ALLOWED.has(name) || name.startsWith("aria-") || name.startsWith("data-");
}

function safeHref(value) {
  const v = String(value);
  return v.startsWith("#") ? v : "#"; // the viewer links only inside itself
}

// h("div", { class: "card" }, "text", childNode, ...)  ->  Element
export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (value === false || value == null) continue;
    if (!allowed(name)) throw new Error(`attribute not allowed: ${name}`);
    node.setAttribute(name, name === "href" ? safeHref(value) : value === true ? "" : String(value));
  }
  append(node, children);
  return node;
}

export function append(node, children) {
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function replace(node, ...children) {
  node.replaceChildren();
  return append(node, children);
}
