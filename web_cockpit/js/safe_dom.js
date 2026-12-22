// Spaceship Sim V3 — Inert DOMParser Fragment Sanitizer (zero unsafe DOM sinks)
// Parses markup into an inert Document via DOMParser, strips executable elements,
// inline event handlers, and script-scheme URLs, then mounts via replaceChildren().

const BLOCKED_TAGS = new Set([
  "script",
  "iframe",
  "object",
  "embed",
  "applet",
  "base",
  "meta",
  "link",
  "foreignobject",
  "frame",
  "frameset",
  "noscript",
]);

const URL_ATTRS = new Set(["href", "xlink:href", "src", "action"]);

function scrubInertTree(root) {
  if (!root) return;
  for (const el of [...root.querySelectorAll("*")]) {
    const tag = (el.tagName || "").toLowerCase();
    if (BLOCKED_TAGS.has(tag)) {
      el.remove();
      continue;
    }
    for (const attr of [...el.attributes]) {
      const name = attr.name.toLowerCase();
      if (name.startsWith("on") || name === "srcdoc" || name === "formaction") {
        el.removeAttribute(attr.name);
        continue;
      }
      if (URL_ATTRS.has(name)) {
        const val = String(attr.value || "").replace(/[\u0000-\u0020]+/g, "").toLowerCase();
        if (val.startsWith("javascript:") || val.startsWith("vbscript:") || val.startsWith("data:text/html")) {
          el.removeAttribute(attr.name);
        }
      }
    }
  }
}

export function setSafeMarkup(container, markup) {
  if (!container) return;
  const html = markup == null ? "" : String(markup);
  if (!html) {
    container.replaceChildren();
    return;
  }
  const tag = (container.tagName || "").toLowerCase();
  let wrapped;
  let selector;
  if (tag === "svg") {
    wrapped = `<svg>${html}</svg>`;
    selector = "svg";
  } else if (tag === "thead" || tag === "tbody" || tag === "tfoot") {
    wrapped = `<table><${tag}>${html}</${tag}></table>`;
    selector = tag;
  } else if (tag === "tr") {
    wrapped = `<table><tbody><tr>${html}</tr></tbody></table>`;
    selector = "tr";
  } else if (tag === "select") {
    wrapped = `<select>${html}</select>`;
    selector = "select";
  } else {
    wrapped = `<div>${html}</div>`;
    selector = "div";
  }
  const doc = new DOMParser().parseFromString(wrapped, "text/html");
  const parsedRoot = doc.body ? doc.body.querySelector(selector) : null;
  if (!parsedRoot) {
    container.replaceChildren();
    return;
  }
  scrubInertTree(parsedRoot);
  container.replaceChildren(...[...parsedRoot.childNodes].map((n) => document.importNode(n, true)));
}
