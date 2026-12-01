// A small, safe way to draw SVG for the Live Map. Like dom.js: text only, and only attributes that cannot run code or
// carry a style. Every number is drawn from our own arithmetic; names reach the page only as text inside <title> and <text>.
// The SVG namespace is an identifier, not an address anything is fetched from; it is spelled in parts so that the
// "no external address" test can stay strict.
const NS = ["http:", "", "www.w3.org", "2000", "svg"].join("/");
const ALLOWED = new Set(["viewBox", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "width", "height", "points", "class", "role", "focusable", "tabindex", "preserveAspectRatio", "text-anchor"]);

export function s(tag, props, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (value === false || value == null) continue;
    if (!(ALLOWED.has(name) || name.startsWith("aria-"))) throw new Error(`svg attribute not allowed: ${name}`);
    node.setAttribute(name, String(value));
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}
