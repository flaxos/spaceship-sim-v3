// Spaceship Sim V3 — ShipOS Canonical Pure-DOM Component Library (A10.2)
// Pure DOM creation only (zero unsafe HTML injection sinks).
// Enforces STE-300 double-encoded severities, >= 48x48 touch targets, 3 px focus rings,
// accessible disabled reasons, and native <dialog> confirmation modals.

import { formatAuthority } from "./shipos_format.js";

const SVG_NS = "http://www.w3.org/2000/svg";

const SEVERITY_PREFIX = {
  critical: "Critical",
  warning: "Warning",
  caution: "Caution",
  confirmed: "Confirmed",
  info: "Info",
};

function _el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "className") {
      node.className = String(v);
    } else if (k === "textContent") {
      node.textContent = String(v);
    } else if (k === "dataset" && typeof v === "object") {
      for (const [dk, dv] of Object.entries(v)) {
        if (dv !== undefined && dv !== null) node.dataset[dk] = String(dv);
      }
    } else if (k.startsWith("on") && typeof v === "function") {
      node.addEventListener(k.slice(2).toLowerCase(), v);
    } else if (v === true) {
      node.setAttribute(k, "");
    } else {
      node.setAttribute(k, String(v));
    }
  }
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    node.append(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return node;
}

function _svgEl(tag, attrs = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    node.setAttribute(k, String(v));
  }
  return node;
}

/**
 * Distinct geometric icon per severity (mandatory double-encoding with label + color).
 * Decorative beside visible text -> aria-hidden="true".
 */
export function createSeverityIcon(severity = "info") {
  const svg = _svgEl("svg", {
    class: "shipos-sev-icon",
    viewBox: "0 0 20 20",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "1.8",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
    focusable: "false",
  });
  if (severity === "critical") {
    // Octagon + stop cross
    svg.append(_svgEl("polygon", { points: "6,2 14,2 18,6 18,14 14,18 6,18 2,14 2,6" }));
    svg.append(_svgEl("line", { x1: "7", y1: "7", x2: "13", y2: "13" }));
    svg.append(_svgEl("line", { x1: "13", y1: "7", x2: "7", y2: "13" }));
  } else if (severity === "warning") {
    // Triangle + exclamation bar
    svg.append(_svgEl("polygon", { points: "10,2.5 18,17 2,17" }));
    svg.append(_svgEl("line", { x1: "10", y1: "8", x2: "10", y2: "12.5" }));
    svg.append(_svgEl("circle", { cx: "10", cy: "15", r: "0.8", fill: "currentColor" }));
  } else if (severity === "caution") {
    // Diamond + center dot
    svg.append(_svgEl("polygon", { points: "10,2 18,10 10,18 2,10" }));
    svg.append(_svgEl("line", { x1: "10", y1: "7", x2: "10", y2: "13" }));
  } else if (severity === "confirmed") {
    // Circle + checkmark
    svg.append(_svgEl("circle", { cx: "10", cy: "10", r: "7.5" }));
    svg.append(_svgEl("polyline", { points: "6.5,10.2 9,12.7 13.8,7.5" }));
  } else {
    // Circle + i
    svg.append(_svgEl("circle", { cx: "10", cy: "10", r: "7.5" }));
    svg.append(_svgEl("line", { x1: "10", y1: "9", x2: "10", y2: "14" }));
    svg.append(_svgEl("circle", { cx: "10", cy: "6.3", r: "0.8", fill: "currentColor" }));
  }
  return svg;
}

export function createAuthorityBadge(source = "server", ageSeconds = null) {
  const info = formatAuthority(source, ageSeconds);
  return _el("span", {
    className: "shipos-badge",
    dataset: { authority: info.authority },
    "aria-label": info.spoken,
    textContent: info.text,
  });
}

export function createActionButton({
  id = "",
  label,
  variant = "secondary",
  disabled = false,
  disabledReason = "",
  shortcutHint = "",
  onClick = null,
} = {}) {
  const reasonId = disabled && disabledReason ? `${id || "btn"}-reason-${Math.random().toString(36).slice(2, 7)}` : "";
  const btn = _el("button", {
    id: id || undefined,
    type: "button",
    className: "shipos-btn",
    dataset: { variant },
    disabled: disabled ? true : undefined,
    "aria-describedby": reasonId || undefined,
    onClick: !disabled && typeof onClick === "function" ? onClick : undefined,
  }, label);

  if (shortcutHint) {
    btn.append(_el("span", { className: "shipos-btn-hint", textContent: `[${shortcutHint}]` }));
  }

  if (disabled && disabledReason) {
    return _el(
      "div",
      { className: "shipos-btn-wrap" },
      btn,
      _el("span", { id: reasonId, className: "shipos-disabled-reason", textContent: disabledReason }),
    );
  }
  return btn;
}

export function createSeverityBanner({
  severity = "info",
  message,
  actionLabel = "",
  onAction = null,
  live = "off",
} = {}) {
  const sev = SEVERITY_PREFIX[severity] ? severity : "info";
  const prefix = `${SEVERITY_PREFIX[sev]} · `;
  const attrs = {
    className: "shipos-banner",
    dataset: { severity: sev },
  };
  if (live === "assertive") {
    attrs.role = "alert";
  } else if (live === "polite") {
    attrs.role = "status";
    attrs["aria-live"] = "polite";
  }

  const textWrap = _el(
    "div",
    {},
    _el("span", { className: "shipos-sev-label", textContent: prefix }),
    _el("span", { textContent: String(message || "") }),
  );
  const lead = _el("div", { className: "shipos-banner-lead" }, createSeverityIcon(sev), textWrap);
  const banner = _el("div", attrs, lead);
  if (actionLabel) {
    banner.append(createActionButton({ label: actionLabel, variant: "secondary", onClick: onAction }));
  }
  return banner;
}

export function createMetricTile({
  label,
  value,
  unit = "",
  authority = "server",
  ageSeconds = null,
  note = "",
} = {}) {
  const head = _el(
    "div",
    { className: "shipos-metric-head" },
    _el("span", { textContent: String(label || "") }),
    createAuthorityBadge(authority, ageSeconds),
  );
  const valueRow = _el(
    "div",
    { className: "shipos-metric-value-row" },
    _el("span", { className: "shipos-metric-value", textContent: String(value ?? "—") }),
    unit ? _el("span", { className: "shipos-metric-unit", textContent: String(unit) }) : null,
  );
  const tile = _el("div", { className: "shipos-metric-tile" }, head, valueRow);
  if (note) {
    tile.append(_el("div", { className: "shipos-location", textContent: String(note) }));
  }
  return tile;
}

export function createSituationHeader({
  shipName,
  location,
  stateLabel,
  nextActionText = "",
  simTime = "",
  freshnessSource = "server",
  freshnessAge = null,
  tier = "simple",
  onToggleTier = null,
  onOpenConnection = null,
} = {}) {
  const primary = _el(
    "div",
    { className: "shipos-situation-primary" },
    _el("span", { className: "shipos-ship-name", textContent: shipName || "Vessel" }),
    _el("span", { className: "shipos-location", textContent: location || "" }),
    _el("span", { className: "shipos-badge", textContent: stateLabel || "Standby" }),
    nextActionText ? _el("span", { className: "shipos-location", textContent: nextActionText }) : null,
  );

  const meta = _el("div", { className: "shipos-situation-meta" });
  if (simTime) {
    meta.append(_el("span", { className: "shipos-badge", textContent: simTime }));
  }
  meta.append(createAuthorityBadge(freshnessSource, freshnessAge));
  if (typeof onToggleTier === "function") {
    meta.append(
      createActionButton({
        label: tier === "advanced" ? "Advanced view" : "Simple view",
        variant: "secondary",
        onClick: onToggleTier,
      }),
    );
  }
  if (typeof onOpenConnection === "function") {
    meta.append(
      createActionButton({
        label: "Connection settings",
        variant: "secondary",
        onClick: onOpenConnection,
      }),
    );
  }

  return _el("header", { className: "shipos-situation-header" }, primary, meta);
}

/**
 * Accessible native <dialog> modal following Modern Web Guidance:
 * - No redundant role="dialog" / aria-modal (native showModal() provides them).
 * - autofocus placed on the safe Keep/Cancel button for destructive confirmations.
 * - Resets dialog.returnValue = "" in close listener to prevent stale value leaks.
 */
export function createConfirmDialog({
  id,
  title,
  body,
  safeLabel = "Keep flight plan",
  confirmLabel = "Abort flight plan",
  destructive = true,
  onConfirm = null,
  onCancel = null,
} = {}) {
  const titleId = `${id || "confirm"}-title`;
  const safeBtn = _el("button", {
    type: "submit",
    value: "cancel",
    className: "shipos-btn",
    dataset: { variant: "secondary" },
    autofocus: true,
    textContent: safeLabel,
  });
  const confirmBtn = _el("button", {
    type: "submit",
    value: "confirm",
    className: "shipos-btn",
    dataset: { variant: destructive ? "destructive" : "primary" },
    textContent: confirmLabel,
  });
  const form = _el(
    "form",
    { method: "dialog", className: "shipos-btn-row" },
    safeBtn,
    confirmBtn,
  );
  const dialog = _el(
    "dialog",
    { id: id || undefined, className: "shipos-dialog", "aria-labelledby": titleId },
    _el("h1", { id: titleId, textContent: title }),
    _el("p", { textContent: body }),
    form,
  );
  dialog.addEventListener("close", () => {
    const val = dialog.returnValue;
    dialog.returnValue = "";
    if (val === "confirm" && typeof onConfirm === "function") {
      onConfirm();
    } else if (typeof onCancel === "function") {
      onCancel();
    }
  });
  return dialog;
}
