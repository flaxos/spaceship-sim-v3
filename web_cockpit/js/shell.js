// Shared Expanse Glass CIC Topbar, Toasts, and Native <dialog> QR/PIN Pairing Console
import { el, getPalette, getTextScale, setPalette, setTextScale } from "./ship_client.js";
import { bridgeClassLabel, contactLabel, formatMissionClock, outcomeLabel } from "./labels.js";
import { initTooltips } from "./tooltips.js";

const STATIONS = [
  { href: "/index.html", id: "hub", label: "Hub", icon: "drydock_hull" },
  { href: "/universe", id: "universe", label: "Universe", icon: "helm_nav" },
  { href: "/term", id: "term", label: "Terminal", icon: "bus_power" },
  { href: "/engineering", id: "engineering", label: "Engineering", icon: "reactor" },
  { href: "/ops", id: "ops", label: "Ops", icon: "target_lock" },
  { href: "/tactical", id: "tactical", label: "Tactical", icon: "pdc_arc" },
  { href: "/helm", id: "helm", label: "Helm", icon: "helm_nav" },
  { href: "/command", id: "command", label: "Command", icon: "command_c2" },
  { href: "/studio", id: "studio", label: "Studio", icon: "boresight" },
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
  const brand = el("a", { href: "/index.html", className: "brand-plaque", textContent: "CIC · BRIDGE" });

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
    el("option", { value: "DEFAULT", textContent: "Default" }),
    el("option", { value: "HIGH_CONTRAST", textContent: "High contrast" }),
    el("option", { value: "TRITANOPIA", textContent: "Tritanopia" })
  );
  palSel.value = getPalette();
  palSel.addEventListener("change", () => setPalette(palSel.value));
  window.addEventListener("ssv3-palette", (ev) => {
    if (ev.detail) palSel.value = ev.detail;
  });

  const scaleSel = el("select", { className: "field", "aria-label": "Text size" },
    el("option", { value: "0.95", textContent: "Text 95%" }),
    el("option", { value: "1", textContent: "Text 100%" }),
    el("option", { value: "1.15", textContent: "Text 115%" }),
    el("option", { value: "1.3", textContent: "Text 130%" }),
    el("option", { value: "1.45", textContent: "Text 145%" }),
    el("option", { value: "2", textContent: "Text 200%" })
  );
  const initScale = getTextScale();
  if (!Array.from(scaleSel.options).some((o) => o.value === initScale)) {
    scaleSel.appendChild(el("option", { value: initScale, textContent: `Text ${Math.round(Number(initScale) * 100)}%` }));
  }
  scaleSel.value = initScale;
  scaleSel.addEventListener("change", () => setTextScale(scaleSel.value));
  window.addEventListener("ssv3-text-scale", (ev) => {
    if (ev.detail) scaleSel.value = ev.detail;
  });

  const bridgePill = el("span", { className: "pill muted", textContent: "Bridge: —" });
  const condPill = el("span", { className: "pill ok", textContent: "Condition Green" });
  const linkPill = el("span", { className: "pill warn", textContent: "Connecting" });
  const crewBtn = el("button", { type: "button", className: "btn", textContent: "Crew / Handoff" });
  const pairBtn = el("button", { type: "button", className: "btn teal", textContent: "Connection & pairing" });

  const controls = el("div", { className: "topbar-controls" }, shipSel, palSel, scaleSel, bridgePill, condPill, linkPill, crewBtn, pairBtn);
  header.replaceChildren(brand, nav, controls);

  // Persistent sim-offline stale warning banner (hidden when sim link is healthy)
  const offlineStrip = el("div", { className: "topbar-offline", role: "alert", hidden: true });
  const offlineMsgEl = el("span", { textContent: "Simulation bridge offline — Telemetry paused; waiting for automatic reconnect." });
  const offlineResyncBtn = el("button", {
    type: "button",
    className: "btn amber",
    textContent: "Resync now",
    onClick: () => client.resyncNow(),
  });
  offlineStrip.append(offlineMsgEl, offlineResyncBtn);

  // Persistent incoming seat handoff alert banner (hidden unless a handoff targets this console)
  const handoffStrip = el("div", { className: "topbar-handoff", role: "alert", hidden: true });
  const handoffMsgEl = el("span", { textContent: "" });
  const handoffActionsEl = el("div", { className: "btn-row" });
  handoffStrip.append(handoffMsgEl, handoffActionsEl);

  // Persistent newest unread alert banner right beneath the topbar
  const alertStrip = el("div", { className: "topbar-alert", role: "status", "aria-live": "polite", hidden: true });
  const alertMsgEl = el("span", { textContent: "" });
  const alertAckBtn = el("button", {
    type: "button",
    className: "btn amber",
    textContent: "Acknowledge alerts",
    onClick: () => client.sendShipOS("ack all"),
  });
  alertStrip.append(alertMsgEl, alertAckBtn);

  // Sprint 78 — Compact, non-blocking Post-Sortie Mission Debrief banner (hidden until finished === true)
  const debriefStrip = el("div", {
    id: "mission-debrief-banner",
    className: "topbar-debrief",
    role: "status",
    "aria-live": "polite",
    hidden: true,
  });
  const debriefBadgeEl = el("span", { className: "pill ok", textContent: "Sortie complete" });
  const debriefMetricsEl = el("span", { className: "debrief-metrics", textContent: "" });
  const debriefSummaryEl = el("div", { className: "debrief-summary" }, debriefBadgeEl, debriefMetricsEl);
  let dismissedDebriefKey = "";
  let activeDebriefKey = "";
  const debriefDismissBtn = el("button", {
    id: "debrief-dismiss-btn",
    type: "button",
    className: "btn",
    textContent: "Dismiss",
    onClick: () => {
      dismissedDebriefKey = activeDebriefKey;
      debriefStrip.hidden = true;
    },
  });
  debriefStrip.append(debriefSummaryEl, debriefDismissBtn);

  header.insertAdjacentElement("afterend", debriefStrip);
  header.insertAdjacentElement("afterend", alertStrip);
  header.insertAdjacentElement("afterend", handoffStrip);
  header.insertAdjacentElement("afterend", offlineStrip);

  // Native <dialog> Pairing & Auth Modal (Modern Web Guidance compliant: no manual role/aria-modal)
  const dlg = el("dialog", { id: "pair-dialog", "aria-labelledby": "pair-dlg-title" });
  const dlgTitle = el("h1", { id: "pair-dlg-title", className: "panel-title", style: "font-size:15px;margin-bottom:10px;", textContent: "Connection & station pairing" });
  const pinInput = el("input", { className: "field", placeholder: "6-digit pairing PIN", maxLength: "6", style: "inline-size:160px;" });
  const claimBtn = el("button", { type: "button", className: "btn green", textContent: "Claim PIN" });
  const tokInput = el("input", { className: "field", placeholder: "Or paste crew access key", type: "password", style: "flex:1 1 200px;" });
  const tokBtn = el("button", { type: "button", className: "btn teal", textContent: "Connect key" });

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
  const genBtn = el("button", { type: "button", className: "btn amber", textContent: "Generate QR + PIN" });
  const qrOut = el("div", { style: "margin-top:10px;display:flex;gap:14px;align-items:center;flex-wrap:wrap;" });
  adminBox.append(
    el("div", { className: "kv-label", style: "margin-bottom:6px;", textContent: "Issue device pairing code (Admin)" }),
    el("div", { className: "btn-row" }, genStation, genScope, genBtn),
    qrOut
  );

  const closeForm = el("form", { method: "dialog", style: "margin-top:14px;display:flex;justify-content:flex-end;" },
    el("button", { className: "btn", value: "close", textContent: "Close" })
  );

  dlg.append(
    dlgTitle,
    el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "Join with 6-digit pairing PIN" }),
    el("div", { className: "btn-row", style: "margin-bottom:12px;" }, pinInput, claimBtn),
    el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "Direct crew access key" }),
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

  // Native <dialog> Crew & Atomic Seat Handoff Console
  const crewDlg = el("dialog", { id: "crew-handoff-dialog", className: "crew-dialog", "aria-labelledby": "crew-dlg-title" });
  const crewTitle = el("h1", { id: "crew-dlg-title", className: "panel-title", style: "font-size:15px;margin:0;", textContent: "BRIDGE CREW & ATOMIC SEAT HANDOFF" });
  const crewMetaEl = el("div", { className: "kv-label mono", style: "margin-block:6px 10px;", textContent: "Loading crew roster..." });
  const crewSeatsBox = el("div", { className: "crew-seats-list" });
  const crewRosterBox = el("div", { className: "crew-roster-list" });
  const crewRefreshBtn = el("button", { type: "button", className: "btn teal", textContent: "REFRESH" });
  const crewResyncBtn = el("button", { type: "button", className: "btn amber", textContent: "RESYNC NOW" });
  const crewHeadRow = el(
    "div",
    { className: "panel-head", style: "margin-block-end:8px;" },
    crewTitle,
    el("div", { className: "btn-row" }, crewRefreshBtn, crewResyncBtn)
  );
  const crewCloseForm = el("form", { method: "dialog", style: "margin-top:14px;display:flex;justify-content:flex-end;" },
    el("button", { className: "btn", value: "close", textContent: "CLOSE" })
  );
  crewDlg.append(
    crewHeadRow,
    crewMetaEl,
    el("div", { className: "kv-label", style: "margin-bottom:6px;", textContent: "BRIDGE STATIONS (1-TICK ATOMIC HANDOFF)" }),
    crewSeatsBox,
    el("div", { className: "kv-label", style: "margin-block:12px 6px;", textContent: "CONNECTED CREW CONSOLES" }),
    crewRosterBox,
    crewCloseForm
  );
  document.body.appendChild(crewDlg);

  let lastCrewData = null;
  let lastCrewSig = "";
  const handoffFromLabels = {};

  const canUseSeat = (seat) => {
    const scopes = Array.isArray(client.principal?.scopes) ? client.principal.scopes : [];
    return scopes.includes("admin") || scopes.includes(`seat:${seat}`);
  };

  const sessionLabelFor = (sessId, crewList) => {
    if (!sessId) return "OPEN";
    if (sessId === client.mySessionId()) return `YOU (${client.principal?.label || sessId})`;
    const found = (crewList || []).find((c) => c.session === sessId);
    if (found) return found.label;
    return `CREW (${sessId})`;
  };

  const renderCrewDialog = (data) => {
    lastCrewData = data;
    if (!data) {
      crewMetaEl.textContent = "Unable to load crew roster — verify authentication.";
      crewSeatsBox.replaceChildren();
      crewRosterBox.replaceChildren();
      return;
    }
    const modeLabel = data.solo_mode ? "SOLO" : "CREW";
    const linkTxt = data.sim_online ? "SIM ONLINE" : "SIM OFFLINE (STALE)";
    const epShort = data.epoch ? String(data.epoch).slice(0, 10) : "—";
    const rawSess = data.my_session || client.mySessionId() || "";
    const mySess = rawSess ? String(rawSess).slice(0, 10) : "unlinked";
    crewMetaEl.textContent = `SHIP: ${String(data.ship_id || "").toUpperCase()} · MODE: ${modeLabel} · ${linkTxt} · EPOCH: ${epShort} · SESSION: ${mySess}`;

    const seats = Array.isArray(data.enabled_seats) ? data.enabled_seats : ["helm"];
    const owners = data.seat_owners || {};
    const offers = data.handoff_offers || {};
    const crewList = Array.isArray(data.crew) ? data.crew : [];

    crewSeatsBox.replaceChildren();
    for (const seat of seats) {
      const owner = owners[seat] || null;
      const offer = offers[seat] || null;
      const mine = Boolean(owner && data.my_session && owner === data.my_session);
      const incoming = Boolean(offer && data.my_session && offer.to === data.my_session);
      const outgoing = Boolean(offer && data.my_session && offer.from === data.my_session);

      let badgeCls = "pill muted";
      let badgeTxt = "OPEN";
      if (mine) {
        badgeCls = outgoing ? "pill warn" : "pill ok";
        badgeTxt = outgoing ? `YOURS · OFFERED → ${sessionLabelFor(offer.to, crewList)}` : "YOUR STATION";
      } else if (incoming) {
        badgeCls = "pill ok";
        badgeTxt = `INCOMING FROM ${sessionLabelFor(offer.from, crewList)}`;
      } else if (owner) {
        badgeCls = offer ? "pill warn" : "pill";
        badgeTxt = offer
          ? `${sessionLabelFor(owner, crewList)} → HANDOFF`
          : sessionLabelFor(owner, crewList);
      }

      const actions = el("div", { className: "btn-row crew-seat-actions" });
      if (incoming) {
        actions.appendChild(el("button", {
          type: "button",
          className: "btn green",
          dataset: { handoffAcceptSeat: seat },
          textContent: `ACCEPT ${seat.toUpperCase()}`,
          onClick: async () => {
            await client.acceptHandoff(seat);
            await refreshCrewDialog();
          },
        }));
      } else if (mine) {
        const candidates = crewList.filter((c) => {
          if (c.is_self) return false;
          if (c.source === "gateway") {
            return Array.isArray(c.eligible_seats) && c.eligible_seats.includes(seat);
          }
          return Boolean(c.session);
        });
        if (candidates.length > 0) {
          const sel = el("select", {
            className: "field crew-target-select",
            "aria-label": `Select relief crew for ${seat}`,
            dataset: { handoffTargetSeat: seat },
          });
          for (const c of candidates) {
            const val = c.principal_id ? `pid:${c.principal_id}` : `sess:${c.session}`;
            const tag = c.source === "native"
              ? "NATIVE"
              : (c.grace_remaining_s != null ? `GRACE ${c.grace_remaining_s}s` : (c.online ? "ONLINE" : "IDLE"));
            const heldTxt = Array.isArray(c.seats) && c.seats.length ? ` · ${c.seats.join(",").toUpperCase()}` : "";
            sel.appendChild(el("option", { value: val, textContent: `${c.label} [${tag}${heldTxt}]` }));
          }
          const offerBtn = el("button", {
            type: "button",
            className: "btn amber",
            dataset: { handoffOfferSeat: seat },
            textContent: outgoing ? "RE-OFFER" : "OFFER HANDOFF",
            onClick: async () => {
              const raw = sel.value || "";
              const opts = raw.startsWith("pid:")
                ? { toPrincipalId: raw.slice(4) }
                : { toSession: raw.slice(5) };
              await client.offerHandoff(seat, opts);
              await refreshCrewDialog();
            },
          });
          actions.append(sel, offerBtn);
        } else {
          actions.appendChild(el("span", { className: "kv-label", textContent: "No eligible relief connected" }));
        }
        actions.appendChild(el("button", {
          type: "button",
          className: "btn",
          textContent: "RELEASE",
          onClick: async () => {
            await client.claimSeat(seat, false);
            await refreshCrewDialog();
          },
        }));
      } else if (!owner && canUseSeat(seat)) {
        actions.appendChild(el("button", {
          type: "button",
          className: "btn teal",
          textContent: "CLAIM",
          onClick: async () => {
            await client.claimSeat(seat, true);
            await refreshCrewDialog();
          },
        }));
      }

      const row = el(
        "div",
        { className: `crew-seat-row${incoming ? " incoming" : (mine ? " mine" : "")}`, dataset: { seatRow: seat } },
        el("div", { className: "crew-seat-info" },
          el("span", { className: "mono", style: "font-weight:700;", textContent: seat.toUpperCase() }),
          el("span", { className: badgeCls, textContent: badgeTxt })
        ),
        actions
      );
      crewSeatsBox.appendChild(row);
    }

    crewRosterBox.replaceChildren();
    if (!crewList.length) {
      crewRosterBox.appendChild(el("div", { className: "kv-label", textContent: "No crew consoles connected." }));
    } else {
      for (const c of crewList) {
        const stCls = c.source === "native" ? "pill" : (c.grace_remaining_s != null ? "pill warn" : (c.online ? "pill ok" : "pill muted"));
        const stTxt = c.source === "native"
          ? "NATIVE"
          : (c.grace_remaining_s != null ? `GRACE ${c.grace_remaining_s}s` : (c.online ? "ONLINE" : "IDLE"));
        const held = Array.isArray(c.seats) && c.seats.length ? c.seats.map((x) => x.toUpperCase()).join(", ") : "UNSEATED";
        crewRosterBox.appendChild(el(
          "div",
          { className: "crew-roster-row" },
          el("span", { className: "mono", textContent: `${c.label}${c.is_self ? " (YOU)" : ""}` }),
          el("div", { className: "btn-row" },
            el("span", { className: "pill muted", textContent: held }),
            el("span", { className: stCls, textContent: stTxt })
          )
        ));
      }
    }
  };

  const refreshCrewDialog = async () => {
    const res = await client.fetchCrew();
    if (res.ok && res.data) renderCrewDialog(res.data);
    else renderCrewDialog(null);
  };

  crewBtn.addEventListener("click", async () => {
    crewDlg.showModal();
    await refreshCrewDialog();
  });
  crewRefreshBtn.addEventListener("click", () => refreshCrewDialog());
  crewResyncBtn.addEventListener("click", async () => {
    await client.resyncNow();
    await refreshCrewDialog();
    showToast("Full keyframe resync requested", "ok");
  });

  const updateLinkUI = () => {
    if (!client.token || !client.principal) {
      linkPill.className = "pill danger";
      linkPill.textContent = "Auth required";
      offlineStrip.hidden = true;
      return;
    }
    if (!client.connected) {
      linkPill.className = "pill warn";
      linkPill.textContent = "Reconnecting";
      offlineStrip.hidden = true;
      return;
    }
    if (!client.simOnline) {
      linkPill.className = "pill danger";
      linkPill.textContent = "Sim offline · Stale";
      offlineStrip.hidden = false;
      return;
    }
    linkPill.className = "pill ok";
    linkPill.textContent = `Live · ${client.principal?.label || "WS"}`;
    offlineStrip.hidden = true;
  };

  const updateHandoffBanner = (s) => {
    const incoming = client.incomingHandoffs(s);
    const outgoing = client.outgoingHandoffs(s);
    if (incoming.length > 0) {
      crewBtn.className = "btn green";
      crewBtn.textContent = `HANDOFF (${incoming.length})`;
      handoffStrip.hidden = false;
      const first = incoming[0];
      const fromLabel = handoffFromLabels[first.seat] || (lastCrewData ? sessionLabelFor(first.from, lastCrewData.crew) : first.from);
      handoffMsgEl.textContent = `⇄ INCOMING STATION HANDOFF: ${first.seat.toUpperCase()} offered by ${fromLabel} — click to accept zero-gap transfer`;
      handoffActionsEl.replaceChildren();
      for (const item of incoming) {
        handoffActionsEl.appendChild(el("button", {
          type: "button",
          className: "btn green",
          dataset: { bannerAcceptSeat: item.seat },
          textContent: `ACCEPT ${item.seat.toUpperCase()} HANDOFF`,
          onClick: async () => {
            await client.acceptHandoff(item.seat);
            if (crewDlg.open) await refreshCrewDialog();
          },
        }));
      }
      handoffActionsEl.appendChild(el("button", {
        type: "button",
        className: "btn",
        textContent: "CREW CONSOLE",
        onClick: async () => {
          crewDlg.showModal();
          await refreshCrewDialog();
        },
      }));
    } else {
      handoffStrip.hidden = true;
      if (outgoing.length > 0) {
        crewBtn.className = "btn amber";
        crewBtn.textContent = `Handoff out (${outgoing.length})`;
      } else {
        crewBtn.className = "btn";
        crewBtn.textContent = "Crew / Handoff";
      }
    }
  };

  client.addEventListener("auth-needed", () => {
    updateLinkUI();
    if (!dlg.open) dlg.showModal();
  });

  client.addEventListener("principal", (ev) => {
    const p = ev.detail;
    const isAdmin = Array.isArray(p?.scopes) && p.scopes.includes("admin");
    adminBox.style.display = isAdmin ? "block" : "none";
    updateLinkUI();
  });

  client.addEventListener("ships", (ev) => {
    shipSel.replaceChildren();
    for (const s of ev.detail || []) {
      shipSel.appendChild(el("option", {
        value: s.ship_id,
        textContent: `${contactLabel(s.ship_id)} (${s.faction || "IND"})`,
      }));
    }
    if (client.activeShipId) shipSel.value = client.activeShipId;
  });

  client.addEventListener("connection", () => updateLinkUI());
  client.addEventListener("sim-link", () => {
    updateLinkUI();
    if (crewDlg.open) refreshCrewDialog();
  });
  client.addEventListener("handoff-notice", (ev) => {
    const d = ev.detail || {};
    if (d.seat && d.from_label) handoffFromLabels[d.seat] = d.from_label;
    updateHandoffBanner(client.state || {});
    if (crewDlg.open) refreshCrewDialog();
  });

  client.addEventListener("state", (ev) => {
    const s = ev.detail || {};
    updateLinkUI();
    updateHandoffBanner(s);
    if (crewDlg.open) {
      const sig = JSON.stringify([s.seat_owners || {}, s.handoff_offers || {}, client.simOnline]);
      if (sig !== lastCrewSig) {
        lastCrewSig = sig;
        refreshCrewDialog();
      }
    }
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

    // Sprint 78 — Shared Post-Sortie Mission Debrief Banner
    if (s.finished === true) {
      const outCode = String(s.outcome || (s.debrief && s.debrief.outcome) || "COMPLETE").toUpperCase();
      activeDebriefKey = `${s.epoch ?? 0}:${outCode}`;
      if (dismissedDebriefKey !== activeDebriefKey) {
        const isFail = ["DEFEAT", "FAILED", "FAILED_DEADLINE", "VICTORY_BETA"].includes(outCode);
        const isWarn = ["ABORTED_SAFE", "WITHDRAWN", "PARTIAL", "DRAW"].includes(outCode);
        const tone = isFail ? "danger" : (isWarn ? "warn" : "ok");
        debriefStrip.className = `topbar-debrief ${tone}`;
        debriefBadgeEl.className = `pill ${tone}`;
        debriefBadgeEl.textContent = outcomeLabel(outCode);
        const d = (s.debrief && typeof s.debrief === "object") ? s.debrief : {};
        const finTick = d.finish_tick ?? (d.sim_time_s != null ? Math.round(Number(d.sim_time_s) * 60) : s.tick);
        const fuelKg = d.main_fuel_remaining_kg ?? s.main_fuel_kg;
        const tempK = d.drive_temp_k ?? s.drive_temp_k;
        const parts = [`TIME ${formatMissionClock(finTick)}`];
        if (fuelKg != null) parts.push(`FUEL ${Number(fuelKg).toFixed(1)} kg`);
        if (tempK != null) parts.push(`DRIVE ${Math.round(Number(tempK))} K`);
        const shots = Number(s.policy_shots || 0);
        const intercepts = Number(s.policy_intercepts || 0);
        if (shots > 0 || intercepts > 0) parts.push(`PDC ${intercepts}/${shots}`);
        const rcpt = s.salvage_receipt;
        if (rcpt && typeof rcpt === "object" && rcpt.payout_credits != null) {
          parts.push(`PAYOUT +${Math.round(Number(rcpt.payout_credits))} cr`);
        } else if (s.credits != null) {
          parts.push(`CREDITS ${Math.round(Number(s.credits))} cr`);
        }
        debriefMetricsEl.textContent = parts.join(" · ");
        debriefStrip.hidden = false;
      }
    } else {
      activeDebriefKey = "";
      dismissedDebriefKey = "";
      debriefStrip.hidden = true;
    }
  });

  return {
    showToast,
    openPairDialog: () => dlg.showModal(),
    openCrewDialog: async () => {
      crewDlg.showModal();
      await refreshCrewDialog();
    },
  };
}
