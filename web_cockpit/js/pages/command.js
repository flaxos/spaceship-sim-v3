// /command — Captain's Pad, Live Combat Status, Battle Stations, Narrative Radio Hails, Watch-Officers, Shared CIC Pins & Squadron C2
import "../components.js";
import { ShipClient, el, reasonLabel } from "../ship_client.js";
import { contactLabel, deckLabel, factionLabel } from "../labels.js";
import { mountShell } from "../shell.js";
import { createTacticalWatch } from "../tactical_watch.js";
import { createToggletip } from "../tooltips.js";

const client = new ShipClient(["summary", "command", "alerts", "tactical", "weapons", "thermal", "compartments", "navigation"]);
const shell = mountShell(client, "command");
const root = document.getElementById("workspace");
root.append(createTacticalWatch(client, "command", shell));

const seatBadge = el("span", { className: "pill muted", textContent: "CMD: OPEN" });
const combatStrip = el("div", { className: "kv-grid", style: "margin-bottom:10px;" });
const combatAnnouncer = el("div", { className: "visually-hidden", role: "status", "aria-live": "polite" });
const hailBox = el("div", { style: "display:grid;gap:8px;" });
const woGrid = el("div", { style: "display:grid;gap:8px;" });
const c2List = el("div", { className: "roster-list" });
const pinBar = el("div", { className: "pin-bar" });
const repLine = el("div", { className: "mono", style: "font-size:calc(0.78rem * var(--ui-scale, 1));color:var(--accent-teal);" }, "STANDING: NEUTRAL");
const cmdSituationBanner = el("div", { className: "pilot-action-strip", style: "margin-bottom:10px;" });
const c2HistoryDetails = el("details", { className: "expanse-details", style: "margin-top:8px;" },
  el("summary", { textContent: "Squadron C2 Order Log & Doctrine Notes" }),
  el("div", { className: "details-body" },
    el("div", { className: "mono", style: "font-size:calc(0.78rem * var(--ui-scale, 1));color:var(--muted);margin-bottom:6px;" },
      "DOCTRINES: CONS holds fuel/PD reserve · AGGR closes for decisive fire · STLH minimizes IR/active radar."
    ),
    c2List
  )
);

let lastAnnouncedCombat = "";
let lastPinSig = "";
let lastAllySig = "";
let lastHailSig = "";
let lastWoSig = "";
let lastC2Sig = "";
let rafPending = false;

async function sendCmdAction(action, payload = {}, label = "") {
  const res = await client.sendAction(action, payload);
  if (!res?.ok || (res.ack && res.ack.status !== "accepted")) {
    const why = reasonLabel(res?.ack?.reason || res?.error || "denied");
    shell.showToast(`${label || action}: ${why}`, "err");
  }
  return res;
}

const pinKindSel = el("select", { className: "field", "aria-label": "Shared CIC pin type" },
  ...["THREAT", "WAYPOINT", "BRAKE", "RENDEZVOUS"].map((k) => el("option", { value: k, textContent: k }))
);
const pinTargetIn = el("input", { className: "field", "aria-label": "Pin target contact or coordinates", placeholder: "Track ID or x,y,z", style: "flex:1 1 140px;" });
const pinLabelIn = el("input", { className: "field", "aria-label": "Pin custom label", placeholder: "Label (optional)", maxlength: "24", style: "inline-size:130px;" });

const c2ShipSel = el("select", { className: "field", "aria-label": "Allied ship for C2 order" });
const c2KindSel = el("select", { className: "field", "aria-label": "Squadron C2 order type" },
  ...["WAYPOINT", "HOLD_ELLIPSE", "FLANK_ARC", "TARGET_PRIORITY", "TOT_SALVO"].map((k) => el("option", { value: k, textContent: k }))
);
const c2TargetIn = el("input", { className: "field", "aria-label": "C2 target ID or coordinates", placeholder: "Target ID or x,y,z", style: "flex:1 1 150px;" });
const c2TotIn = el("input", { className: "field", "aria-label": "Time-on-target seconds", type: "number", value: "15", min: "1", max: "300", style: "inline-size:74px;" });

const cmdAction = (action, params = {}) => sendCmdAction("command", { action, params }, `Command ${action}`);

const topPanel = el("section", { className: "panel accent-lavender" },
  el("div", { className: "panel-head" },
    el("h2", { className: "panel-title lavender", textContent: "CAPTAIN'S BRIDGE PAD — BATTLE STATIONS & DC PRIORITY" }),
    el("div", { className: "btn-row" },
      seatBadge,
      el("button", { type: "button", className: "btn green", textContent: "CLAIM CMD", onClick: () => client.claimSeat("command", true) }),
      el("button", { type: "button", className: "btn", textContent: "RELEASE", onClick: () => client.claimSeat("command", false) })
    )
  ),
  cmdSituationBanner,
  combatStrip,
  combatAnnouncer,
  el("div", { className: "btn-row", style: "margin-bottom:10px;" },
    el("button", { type: "button", className: "btn green", textContent: "COND GREEN", onClick: () => cmdAction("battle_stations", { condition: "GREEN" }) }),
    el("button", { type: "button", className: "btn amber", textContent: "COND YELLOW", onClick: () => cmdAction("battle_stations", { condition: "YELLOW" }) }),
    el("button", { type: "button", className: "btn danger", textContent: "BATTLE STATIONS RED", onClick: () => cmdAction("battle_stations", { condition: "RED" }) }),
    el("span", { className: "pill muted", textContent: "DC PRIORITY:" }),
    ...["bridge", "ops_deck", "magazine", "engineering", "drive_bay", "none"].map((dk) =>
      el("button", { type: "button", className: "btn", textContent: deckLabel(dk), onClick: () => cmdAction("dc_priority", { deck: dk === "none" ? null : dk }) })
    )
  ),
  repLine
);

const cicPinPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h3", { className: "panel-title", textContent: "SHARED MULTI-CREW CIC TACTICAL PINS (BRIDGE SYNC)" }),
      createToggletip("cic_pins")
    ),
    el("button", { type: "button", className: "btn", textContent: "CLEAR ALL PINS", onClick: () => sendCmdAction("cic_pin", { action: "clear" }, "Clear Pins") })
  ),
  el("div", { className: "btn-row", style: "margin-bottom:8px;" },
    pinKindSel, pinTargetIn, pinLabelIn,
    el("button", {
      type: "button",
      className: "btn teal",
      textContent: "DROP PIN",
      onClick: () => {
        const raw = pinTargetIn.value.trim();
        const payload = { action: "add", kind: pinKindSel.value };
        const cleanLbl = pinLabelIn.value.trim().slice(0, 24);
        if (cleanLbl) payload.label = cleanLbl;
        if (raw.includes(",")) {
          const pts = raw.split(",").map((x) => Number(x.trim()));
          if (pts.length === 3 && pts.every(Number.isFinite)) payload.position_m = pts;
        } else if (raw) {
          payload.target_id = raw;
        } else {
          payload.position_m = client.state?.position_m || [0, 0, 0];
        }
        sendCmdAction("cic_pin", payload, "Drop Pin");
      },
    })
  ),
  pinBar
);

const hailPanel = el("section", { className: "panel accent-amber" },
  el("div", { className: "panel-head" },
    el("h3", { className: "panel-title amber", textContent: "NARRATIVE RADIO HAILS & COMMS DIRECTIVES" })
  ),
  hailBox
);

const woPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("h3", { className: "panel-title", textContent: "AI WATCH-OFFICER DOCTRINES (INSTANT HUMAN CLAIM YIELD)" })
  ),
  woGrid
);

const c2Panel = el("section", { className: "panel accent-lavender" },
  el("div", { className: "panel-head" },
    el("h3", { className: "panel-title lavender", textContent: "SQUADRON C2 DATALINK & TOT SALVO BUILDER" })
  ),
  el("div", { className: "btn-row", style: "margin-bottom:8px;" },
    c2ShipSel, c2KindSel, c2TargetIn, c2TotIn,
    el("button", {
      type: "button",
      className: "btn amber",
      textContent: "TRANSMIT ORDER",
      onClick: () => {
        const raw = c2TargetIn.value.trim();
        const payload = { target_ship: c2ShipSel.value || client.activeShipId, kind: c2KindSel.value };
        if (raw.includes(",")) {
          const pts = raw.split(",").map((x) => Number(x.trim()));
          if (pts.length === 3 && pts.every(Number.isFinite)) payload.position_m = pts;
        } else if (raw) {
          payload.target_id = raw;
        }
        if (c2KindSel.value === "TOT_SALVO") payload.tot_s = Number(c2TotIn.value) || 15;
        client.sendAction("c2_order", payload);
      },
    })
  ),
  c2HistoryDetails
);

root.append(topPanel, cicPinPanel, el("div", { className: "grid-2" }, hailPanel, woPanel), c2Panel);

function renderState(s) {
  const cmdOwner = s.seat_owners?.command;
  const heldByMe = client.holdsSeat("command", s);
  if (heldByMe) {
    seatBadge.textContent = "CMD: YOUR STATION";
    seatBadge.className = "pill ok";
  } else if (cmdOwner) {
    seatBadge.textContent = "CMD: HELD BY OTHER";
    seatBadge.className = "pill warn";
  } else {
    seatBadge.textContent = "CMD: OPEN";
    seatBadge.className = "pill muted";
  }

  // Live Bridge Combat Status Strip
  const fc = s.fire_control || {};
  const lstate = String(fc.state || "IDLE").toUpperCase();
  const ltgt = fc.target_id ? contactLabel(fc.target_id) : "None";
  const lpct = Math.round(Number(fc.progress || 0) * 100);
  const lockVal = lstate === "LOCKED" ? `SOLID · ${ltgt}` : (lstate === "ACQUIRING" ? `LOCKING ${lpct}% · ${ltgt}` : (lstate === "BROKEN" ? "BROKEN" : "IDLE"));
  const lockCls = lstate === "LOCKED" ? "green" : (lstate === "ACQUIRING" ? "amber" : (lstate === "BROKEN" ? "danger" : "teal"));

  const threats = Array.isArray(s.threats) ? s.threats : [];
  const minTti = threats.reduce((acc, t) => Math.min(acc, Number(t.tti_s ?? 999)), 999);
  const thVal = threats.length ? `${threats.length} INBOUND (${minTti < 900 ? `~${minTti.toFixed(1)}s [EST.]` : "LIVE"})` : "CLEAR [ACTUAL]";
  const thCls = threats.length ? "danger" : "green";

  const pdcAmmo = Number(s.pd_ammo ?? 0);
  const pdCapMj = Number(s.pd_capacitor_mj ?? 12.0);
  const pdcVal = `${String(s.pdc_mode || "INTERCEPT").toUpperCase()} · ${pdcAmmo} rds · ${pdCapMj.toFixed(1)} MJ [ACTUAL]`;
  const pdcCls = pdCapMj < 2.5 || pdcAmmo === 0 ? "danger" : (pdCapMj < 6.0 ? "amber" : "teal");

  const tempK = Math.round(Number(s.drive_temp_k || 300));
  const comp = s.compartments || {};
  const atmoStr = comp.breach_count ? `BREACH (${comp.breach_count})` : (comp.fire_count ? `FIRE (${comp.fire_count})` : "SEALED");
  const engCls = (s.thermal_trip || comp.breach_count || comp.fire_count) ? "danger" : (tempK > Number(s.t_warn_k || 650) ? "amber" : "green");

  const cond = String(s.alert_condition || "GREEN").toUpperCase();
  const urgent = threats.length > 0 || Boolean(comp.breach_count || comp.fire_count || s.thermal_trip);
  cmdSituationBanner.className = `pilot-action-strip ${urgent ? "alert" : (cond === "YELLOW" ? "warn" : "")}`.trim();
  const sitLead = urgent
    ? `ALERT · ${threats.length ? `${threats.length} inbound threat(s)` : atmoStr} · Condition ${cond}`
    : `SITUATION · Condition ${cond} · Hull ${atmoStr} [ACTUAL]`;
  const nextCmd = !heldByMe
    ? "NEXT: Claim Command seat to set Battle Stations, Damage Control priority, or reply to hails."
    : (s.active_hail?.id
      ? `NEXT: Reply to incoming radio hail from ${String(s.active_hail.sender || "contact").toUpperCase()}.`
      : (urgent && cond !== "RED"
        ? "NEXT: Set BATTLE STATIONS RED and assign DC PRIORITY to damaged deck."
        : "NEXT: Coordinate shared CIC pins, AI Watch-Officers, or Squadron C2 orders."));
  cmdSituationBanner.replaceChildren(
    el("div", { style: "font-weight:700;color:var(--ink);", textContent: sitLead }),
    el("div", { className: "mono", style: "color:var(--accent-teal);", textContent: nextCmd })
  );

  combatStrip.replaceChildren(...[
    ["FIRE-CONTROL LOCK", lockVal, lockCls],
    ["INCOMING THREATS", thVal, thCls],
    ["PDC BATTERY", pdcVal, pdcCls],
    ["DRIVE / HULL ATMO", `${tempK} K · ${atmoStr} [ACTUAL]`, engCls],
  ].map(([k, v, cls]) =>
    el("div", { className: "kv-card" },
      el("div", { className: "kv-label", textContent: k }),
      el("div", { className: `kv-val ${cls}`, style: "font-size:calc(0.86rem * var(--ui-scale, 1));", textContent: v })
    )
  ));

  const announceKey = `${lstate}:${threats.length > 0 ? "THREAT" : "CLEAR"}`;
  if (announceKey !== lastAnnouncedCombat) {
    lastAnnouncedCombat = announceKey;
    combatAnnouncer.textContent = `Fire control ${lockVal}. Incoming threats: ${thVal}.`;
  }

  const rep = s.reputation || {};
  const repPairs = Object.entries(rep).map(([k, v]) => `${factionLabel(k)}: ${v >= 0 ? "+" : ""}${v}`).join("  ·  ");
  repLine.textContent = `STANDING: ${repPairs || "Neutral"}  |  DC PRIORITY: ${deckLabel(s.dc_priority_deck || "none")}`;

  const pins = Array.isArray(s.cic_pins) ? s.cic_pins : [];
  const pinSig = JSON.stringify(pins);
  if (pinSig !== lastPinSig) {
    lastPinSig = pinSig;
    pinBar.replaceChildren(...(pins.length ? pins.map((p) => {
      const kindCls = String(p.kind || "WAYPOINT").toLowerCase();
      return el("span", { className: `pin-chip ${kindCls}` },
        el("span", { textContent: `${String(p.kind || "WPT")} · ${String(p.label || p.id).slice(0, 24).toUpperCase()} (${String(p.seat || "CIC").toUpperCase()})` }),
        el("button", {
          type: "button",
          className: "pin-chip-del",
          "aria-label": `Remove pin ${p.id}`,
          textContent: "×",
          onClick: () => sendCmdAction("cic_pin", { action: "remove", pin_id: p.id }, "Remove Pin"),
        })
      );
    }) : [el("span", { className: "term-line muted", textContent: "NO ACTIVE SHARED CIC PINS" })]));
  }

  // Populate allied C2 targets (wire value kept exact, display uses contactLabel)
  const rawAllies = Array.isArray(s.datalink_allies)
    ? s.datalink_allies
    : (s.datalink_allies && typeof s.datalink_allies === "object" ? Object.keys(s.datalink_allies) : []);
  const allies = rawAllies.length ? rawAllies : (s.fleet_ids || [s.ship_id].filter(Boolean));
  const allySig = allies.join(",");
  if (allySig !== lastAllySig) {
    lastAllySig = allySig;
    const curShipVal = c2ShipSel.value;
    c2ShipSel.replaceChildren(...allies.map((aid) => el("option", { value: aid, textContent: contactLabel(aid) })));
    if (allies.includes(curShipVal)) c2ShipSel.value = curShipVal;
  }

  // Active Narrative Hail Card (signature-diffed so clicks never race 15Hz DOM rebuilds)
  const hail = s.active_hail;
  const hist = Array.isArray(s.comms_history) ? s.comms_history : [];
  const hailSig = hail && hail.id
    ? `H:${hail.id}:${Math.round(Number(hail.remaining_s ?? (Number(hail.ticks_left || 0) / 60)) * 2)}`
    : `Q:${hist.length}:${hist.length ? hist[hist.length - 1].text || "" : ""}`;
  if (hailSig !== lastHailSig) {
    lastHailSig = hailSig;
    if (hail && hail.id) {
      const choices = Array.isArray(hail.choices) ? hail.choices : [];
      const remS = hail.remaining_s != null ? Number(hail.remaining_s) : (Number(hail.ticks_left || 0) / 60);
      hailBox.replaceChildren(
        el("div", { className: "kv-card", style: "border-color:var(--accent-amber);" },
          el("div", { className: "kv-label", style: "color:var(--accent-amber);", textContent: `INCOMING HAIL · ${String(hail.sender || "UNKNOWN").toUpperCase()} (${remS.toFixed(1)}s)` }),
          el("div", { style: "margin:6px 0 10px;font-size:13px;", textContent: hail.text || "" }),
          el("div", { className: "btn-row" }, ...choices.map((ch, idx) =>
            el("button", {
              type: "button",
              className: "btn amber",
              textContent: `[${idx + 1}] ${ch.label || ch.id || idx + 1}`,
              onClick: () => sendCmdAction("hail_reply", { hail_id: hail.id, choice: ch.id || (idx + 1) }, "Hail Reply"),
            })
          ))
        )
      );
    } else {
      hailBox.replaceChildren(
        el("div", { className: "term-line muted", textContent: hist.length ? `LAST COMMS: ${hist[hist.length - 1].sender || ""} — ${hist[hist.length - 1].text || ""}` : "COMMS CHANNEL QUIET — NO ACTIVE HAILS" })
      );
    }
  }

  // Watch-Officer matrix (signature-diffed)
  const womap = s.watch_officers || {};
  const woSig = ["helm", "engineering", "ops", "command"].map((seat) => {
    const st = womap[seat] || {};
    return `${seat}:${Boolean(st.active)}:${String(st.doctrine || "CONSERVATIVE").toUpperCase()}`;
  }).join("|");
  if (woSig !== lastWoSig) {
    lastWoSig = woSig;
    woGrid.replaceChildren(...["helm", "engineering", "ops", "command"].map((seat) => {
      const st = womap[seat] || {};
      const active = Boolean(st.active);
      const doc = String(st.doctrine || "CONSERVATIVE").toUpperCase();
      return el("div", { className: "roster-row", style: "cursor:default;" },
        el("span", { textContent: `${seat.toUpperCase()} · ${active ? `ACTIVE (${doc})` : "STANDBY"}` }),
        el("div", { className: "btn-row" },
          el("button", {
            type: "button",
            className: active ? "btn danger" : "btn green",
            textContent: active ? "DISABLE" : "ENABLE",
            onClick: () => sendCmdAction("watch_officer", { seat, enabled: !active, doctrine: doc }, `Watch Officer ${seat}`),
          }),
          ...["CONSERVATIVE", "AGGRESSIVE", "STEALTH"].map((d) =>
            el("button", {
              type: "button",
              className: `btn ${doc === d ? "active" : ""}`,
              textContent: d.slice(0, 4),
              onClick: () => sendCmdAction("watch_officer", { seat, enabled: true, doctrine: d }, `Watch Doctrine ${d}`),
            })
          )
        )
      );
    }));
  }

  // C2 Orders log (signature-diffed)
  const orders = Array.isArray(s.c2_orders) ? s.c2_orders : [];
  const c2Sig = JSON.stringify(orders.slice(-12));
  if (c2Sig !== lastC2Sig) {
    lastC2Sig = c2Sig;
    if (orders.some((o) => o && o.status === "PENDING")) {
      c2HistoryDetails.open = true;
    }
    c2List.replaceChildren(...(orders.length ? orders.slice(-12).reverse().map((o) =>
      el("div", { className: "roster-row", style: "cursor:default;" },
        el("span", { textContent: `${o.order_id || "ORD"} -> ${contactLabel(o.target_ship || "")} · ${String(o.kind || "").replaceAll("_", " ")} (${o.status || "SENT"})` }),
        o.status === "PENDING" ? el("div", { className: "btn-row" },
          el("button", { type: "button", className: "btn green", textContent: "ACCEPT", onClick: () => sendCmdAction("c2_response", { order_id: o.order_id, decision: "ACCEPT" }, "Accept C2") }),
          el("button", { type: "button", className: "btn amber", textContent: "OVERRIDE", onClick: () => sendCmdAction("c2_response", { order_id: o.order_id, decision: "OVERRIDE" }, "Override C2") })
        ) : el("span", { className: "pill muted", textContent: o.status || "OK" })
      )
    ) : [el("div", { className: "term-line muted", style: "padding:8px;", textContent: "NO SQUADRON C2 ORDERS TRANSMITTED" })]));
  }
}

let firstStateRendered = false;
client.addEventListener("state", () => {
  if (!firstStateRendered) {
    firstStateRendered = true;
    renderState(client.state || {});
    return;
  }
  if (rafPending) return;
  rafPending = true;
  requestAnimationFrame(() => {
    rafPending = false;
    renderState(client.state || {});
  });
});
client.init();
