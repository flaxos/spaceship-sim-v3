// Shared Expanse Glass CIC Topbar, Toasts, and Native <dialog> QR/PIN Pairing Console
import { el, getPalette, getTextScale, setPalette, setTextScale } from "./ship_client.js";
import { bridgeClassLabel, formatMissionClock } from "./labels.js";
import { initTooltips } from "./tooltips.js";

const STATIONS = [
  { href: "/", id: "hub", label: "HUB", icon: "drydock_hull" },
  { href: "/term", id: "term", label: "TERM", icon: "bus_power" },
  { href: "/engineering", id: "engineering", label: "ENG", icon: "reactor" },
  { href: "/ops", id: "ops", label: "OPS", icon: "target_lock" },
  { href: "/tactical", id: "tactical", label: "TACTICAL", icon: "pdc_arc" },
  { href: "/helm", id: "helm", label: "HELM", icon: "helm_nav" },
  { href: "/command", id: "command", label: "CMD", icon: "command_c2" },
  { href: "/studio", id: "studio", label: "STUDIO", icon: "boresight" },
];

export function mountShell(client, activeStationId) {
  initTooltips();
  const header = document.getElementById("topbar");
  const toastBox = el("div", { className: "toast-region", "aria-live": "polite" });
  document.body.appendChild(toastBox);

  const showToast = (text, kind = "") => {
    const t = el("div", { className: `toast ${kind}`, textContent: text });
    toastBox.appendChild(t);
    setTimeout(() => t.remove(), 3400);
  };
  client.addEventListener("toast", (ev) => showToast(ev.detail.text, ev.detail.kind));

  // Brand Plaque
  const brand = el("a", { href: "/", className: "brand-plaque", textContent: "CIC · BRIDGE" });

  // Station Links
  const nav = el("nav", { className: "station-nav", "aria-label": "Ship stations" });
  for (const st of STATIONS) {
    const a = el(
      "a",
      { href: st.href, "aria-current": st.id === activeStationId ? "page" : null },
      el("img", { src: `/icons/${st.icon}.svg`, alt: "", className: "nav-icon" }),
      st.label
    );
    nav.appendChild(a);
  }

  // Right-side controls: Ship Selector, Palette, Alert/Link Pills, Pair/Auth Button
  const shipSel = el("select", { className: "field", "aria-label": "Active ship" });
  shipSel.addEventListener("change", () => client.selectShip(shipSel.value));

  const palSel = el("select", { className: "field", "aria-label": "Color palette" },
    el("option", { value: "DEFAULT", textContent: "DEFAULT" }),
    el("option", { value: "HIGH_CONTRAST", textContent: "HI-CONTRAST" }),
    el("option", { value: "TRITANOPIA", textContent: "TRITANOPIA" })
  );
  palSel.value = getPalette();
  palSel.addEventListener("change", () => setPalette(palSel.value));
  window.addEventListener("ssv3-palette", (ev) => {
    if (ev.detail) palSel.value = ev.detail;
  });

  const scaleSel = el("select", { className: "field", "aria-label": "Text size" },
    el("option", { value: "1", textContent: "TEXT 100%" }),
    el("option", { value: "1.2", textContent: "TEXT 120%" }),
    el("option", { value: "1.35", textContent: "TEXT 135%" })
  );
  scaleSel.value = getTextScale();
  scaleSel.addEventListener("change", () => setTextScale(scaleSel.value));
  window.addEventListener("ssv3-text-scale", (ev) => {
    if (ev.detail) scaleSel.value = ev.detail;
  });

  const bridgePill = el("span", { className: "pill muted", textContent: "BRIDGE: —" });
  const condPill = el("span", { className: "pill ok", textContent: "COND GREEN" });
  const linkPill = el("span", { className: "pill warn", textContent: "LINKING..." });
  const pairBtn = el("button", { type: "button", className: "btn teal", textContent: "CREW PAIRING" });

  const controls = el("div", { className: "topbar-controls" }, shipSel, palSel, scaleSel, bridgePill, condPill, linkPill, pairBtn);
  header.replaceChildren(brand, nav, controls);

  // Persistent newest unread alert banner right beneath the topbar
  const alertStrip = el("div", { className: "topbar-alert", role: "status", "aria-live": "polite", hidden: true });
  const alertMsgEl = el("span", { textContent: "" });
  const alertAckBtn = el("button", {
    type: "button",
    className: "btn amber",
    textContent: "ACK ALERTS",
    onClick: () => client.sendShipOS("ack all"),
  });
  alertStrip.append(alertMsgEl, alertAckBtn);
  header.insertAdjacentElement("afterend", alertStrip);

  // Native <dialog> Pairing & Auth Modal (Modern Web Guidance compliant: no manual role/aria-modal)
  const dlg = el("dialog", { id: "pair-dialog", "aria-labelledby": "pair-dlg-title" });
  const dlgTitle = el("h1", { id: "pair-dlg-title", className: "panel-title", style: "font-size:15px;margin-bottom:10px;", textContent: "BRIDGE STATION PAIRING" });
  const pinInput = el("input", { className: "field", placeholder: "6-digit Pairing PIN", maxLength: "6", style: "inline-size:160px;" });
  const claimBtn = el("button", { type: "button", className: "btn green", textContent: "CLAIM PIN" });
  const tokInput = el("input", { className: "field", placeholder: "Or paste crew access key", type: "password", style: "flex:1 1 200px;" });
  const tokBtn = el("button", { type: "button", className: "btn teal", textContent: "CONNECT KEY" });

  // Admin QR generator block (visible when principal has admin scope)
  const adminBox = el("div", { style: "margin-top:14px;padding-top:12px;border-top:1px solid var(--border-muted);display:none;" });
  const genStation = el("select", { className: "field", "aria-label": "Pairing destination" },
    ...["engineering", "ops", "tactical", "helm", "term", "command", "studio"].map((s) => el("option", { value: s, textContent: `/${s}` }))
  );
  const genScope = el("select", { className: "field", "aria-label": "Pairing permissions" },
    el("option", { value: "observer", textContent: "OBSERVER (READ-ONLY)" }),
    el("option", { value: "seat:engineering,shipos:exec", textContent: "ENGINEERING + SHIPOS" }),
    el("option", { value: "seat:ops,shipos:exec", textContent: "OPS / CIC + SHIPOS" }),
    el("option", { value: "seat:tactical,shipos:exec", textContent: "TACTICAL + SHIPOS" }),
    el("option", { value: "seat:helm,seat:cut,shipos:exec", textContent: "HELM + CUT + SHIPOS" }),
    el("option", { value: "seat:command,shipos:exec", textContent: "COMMAND + SHIPOS" }),
    el("option", { value: "admin", textContent: "COMMANDER (ALL STATIONS)" })
  );
  if (activeStationId === "tactical") {
    genStation.value = "tactical";
    genScope.value = "seat:tactical,shipos:exec";
  }
  genStation.addEventListener("change", () => {
    if (genStation.value === "tactical") genScope.value = "seat:tactical,shipos:exec";
  });
  const genBtn = el("button", { type: "button", className: "btn amber", textContent: "GENERATE QR + PIN" });
  const qrOut = el("div", { style: "margin-top:10px;display:flex;gap:14px;align-items:center;flex-wrap:wrap;" });
  adminBox.append(
    el("div", { className: "kv-label", style: "margin-bottom:6px;", textContent: "ISSUE NEW DEVICE PAIRING CODE (ADMIN)" }),
    el("div", { className: "btn-row" }, genStation, genScope, genBtn),
    qrOut
  );

  const closeForm = el("form", { method: "dialog", style: "margin-top:14px;display:flex;justify-content:flex-end;" },
    el("button", { className: "btn", value: "close", textContent: "CLOSE" })
  );

  dlg.append(
    dlgTitle,
    el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "JOIN WITH 6-DIGIT PAIRING PIN" }),
    el("div", { className: "btn-row", style: "margin-bottom:12px;" }, pinInput, claimBtn),
    el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "DIRECT CREW ACCESS KEY" }),
    el("div", { className: "btn-row" }, tokInput, tokBtn),
    adminBox,
    closeForm
  );
  document.body.appendChild(dlg);

  pairBtn.addEventListener("click", () => dlg.showModal());
  claimBtn.addEventListener("click", async () => {
    const ok = await client.claimPin(pinInput.value);
    if (ok) {
      pinInput.value = "";
      await client.bootstrapAuth();
      dlg.close();
    }
  });
  tokBtn.addEventListener("click", async () => {
    client.setToken(tokInput.value);
    tokInput.value = "";
    const ok = await client.bootstrapAuth();
    if (ok) dlg.close();
    else showToast("Invalid or expired crew access key", "err");
  });
  genBtn.addEventListener("click", async () => {
    const scopes = genScope.value.split(",");
    const ships = client.activeShipId ? [client.activeShipId] : ["*"];
    const res = await client.createPin({
      label: `tablet-${genStation.value}`,
      ships,
      scopes,
      station: genStation.value,
      rate_limit_hz: 15,
    });
    if (!res.ok) {
      showToast(`Pair create failed: ${res.data?.error || res.status}`, "err");
      return;
    }
    qrOut.replaceChildren();
    const frame = el("div", { className: "qr-frame" });
    // Parse server-generated SVG safely via DOMParser (no innerHTML)
    const parsedSvg = new DOMParser().parseFromString(res.data.qr_svg, "image/svg+xml").documentElement;
    if (parsedSvg && parsedSvg.tagName.toLowerCase() === "svg") {
      frame.appendChild(document.importNode(parsedSvg, true));
    }
    const meta = el("div", { className: "mono", style: "font-size:12px;display:grid;gap:4px;" },
      el("div", { textContent: `PIN: ${res.data.pin}`, style: "font-size:20px;color:var(--accent-amber);font-weight:700;letter-spacing:0.16em;" }),
      el("div", { textContent: `SHIPS: ${res.data.ships.join(", ")}` }),
      el("div", { textContent: `SCOPES: ${res.data.scopes.join(", ")}` }),
      el("div", { textContent: `URL: ${res.data.pair_url}`, style: "color:var(--muted);word-break:break-all;" })
    );
    qrOut.append(frame, meta);
  });

  client.addEventListener("auth-needed", () => {
    linkPill.className = "pill danger";
    linkPill.textContent = "AUTH NEEDED";
    if (!dlg.open) dlg.showModal();
  });

  client.addEventListener("principal", (ev) => {
    const p = ev.detail;
    const isAdmin = Array.isArray(p?.scopes) && p.scopes.includes("admin");
    adminBox.style.display = isAdmin ? "block" : "none";
  });

  client.addEventListener("ships", (ev) => {
    shipSel.replaceChildren();
    for (const s of ev.detail || []) {
      shipSel.appendChild(el("option", {
        value: s.ship_id,
        textContent: `${s.ship_id.toUpperCase()} (${s.faction || "IND"})`,
      }));
    }
    if (client.activeShipId) shipSel.value = client.activeShipId;
  });

  client.addEventListener("connection", (ev) => {
    const up = Boolean(ev.detail);
    linkPill.className = up ? "pill ok" : "pill warn";
    linkPill.textContent = up ? `LIVE · ${client.principal?.label || "WS"}` : "RECONNECTING";
  });

  client.addEventListener("state", (ev) => {
    const s = ev.detail || {};
    const bcls = String(s.bridge_class || "").toUpperCase();
    const optSt = String(s.optics_status || "NOMINAL").toUpperCase();
    if (bcls) {
      const baseCls = bridgeClassLabel(bcls);
      const shortCls = (bcls === "MEDIUM_DECK" && s.bridge_shutter_closed) ? `${baseCls} [Shutter]` : baseCls;
      bridgePill.textContent = optSt !== "NOMINAL" ? `${shortCls} · Optics ${optSt}` : shortCls;
      bridgePill.className = (optSt === "OFFLINE" || optSt === "DESTROYED") ? "pill danger" : (optSt === "DEGRADED" || s.bridge_shutter_closed ? "pill warn" : "pill");
    }
    const cond = String(s.alert_condition || "GREEN").toUpperCase();
    condPill.textContent = `COND ${cond} · ${formatMissionClock(s.tick)}`;
    condPill.className = cond === "RED" ? "pill danger" : cond === "YELLOW" ? "pill warn" : "pill ok";

    const alerts = Array.isArray(s.alerts) ? s.alerts : [];
    const unread = alerts.filter((a) => !a.acked);
    if (unread.length) {
      const latest = unread[unread.length - 1];
      const sev = String(latest.severity || "WARNING").toUpperCase();
      alertStrip.hidden = false;
      alertStrip.className = sev === "CRITICAL" ? "topbar-alert" : "topbar-alert warn";
      alertMsgEl.textContent = `⚠ LATEST ALERT (${unread.length} unread · ${formatMissionClock(latest.tick ?? s.tick)}): ${latest.message || latest.text || latest.code || "Alert"}`;
    } else {
      alertStrip.hidden = true;
    }
  });

  return { showToast, openPairDialog: () => dlg.showModal() };
}
