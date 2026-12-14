// /command — Captain's Pad, Battle Stations, Narrative Radio Hails, Watch-Officers, Shared CIC Pins & Squadron C2
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { deckLabel } from "../labels.js";
import { mountShell } from "../shell.js";
import { createTacticalWatch } from "../tactical_watch.js";
import { createToggletip } from "../tooltips.js";

const client = new ShipClient(["summary", "command", "alerts", "tactical"]);
const shell = mountShell(client, "command");
const root = document.getElementById("workspace");
root.append(createTacticalWatch(client, "command", shell));

const seatBadge = el("span", { className: "pill muted", textContent: "CMD: OPEN" });
const hailBox = el("div", { style: "display:grid;gap:8px;" });
const woGrid = el("div", { style: "display:grid;gap:8px;" });
const c2List = el("div", { className: "roster-list" });
const pinBar = el("div", { className: "pin-bar" });
const repLine = el("div", { className: "mono", style: "font-size:11px;color:var(--accent-teal);" }, "REPUTATION: —");

const pinKindSel = el("select", { className: "field" },
  ...["THREAT", "WAYPOINT", "BRAKE", "RENDEZVOUS"].map((k) => el("option", { value: k, textContent: k }))
);
const pinTargetIn = el("input", { className: "field", placeholder: "Track ID or x,y,z", style: "flex:1 1 140px;" });
const pinLabelIn = el("input", { className: "field", placeholder: "Label (optional)", style: "inline-size:130px;" });

const c2ShipSel = el("select", { className: "field" });
const c2KindSel = el("select", { className: "field" },
  ...["WAYPOINT", "HOLD_ELLIPSE", "FLANK_ARC", "TARGET_PRIORITY", "TOT_SALVO"].map((k) => el("option", { value: k, textContent: k }))
);
const c2TargetIn = el("input", { className: "field", placeholder: "Target ID or x,y,z", style: "flex:1 1 150px;" });
const c2TotIn = el("input", { className: "field", type: "number", value: "15", min: "1", max: "300", style: "inline-size:74px;" });

const cmdAction = (action, params = {}) => client.sendAction("command", { action, params });

const topPanel = el("section", { className: "panel accent-lavender" },
  el("div", { className: "panel-head" },
    el("h2", { className: "panel-title lavender", textContent: "CAPTAIN'S BRIDGE PAD — BATTLE STATIONS & DC PRIORITY" }),
    el("div", { className: "btn-row" },
      seatBadge,
      el("button", { type: "button", className: "btn green", textContent: "CLAIM CMD", onClick: () => client.claimSeat("command", true) }),
      el("button", { type: "button", className: "btn", textContent: "RELEASE", onClick: () => client.claimSeat("command", false) })
    )
  ),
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
    el("button", { type: "button", className: "btn", textContent: "CLEAR ALL PINS", onClick: () => client.sendAction("cic_pin", { action: "clear" }) })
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
        if (pinLabelIn.value.trim()) payload.label = pinLabelIn.value.trim();
        if (raw.includes(",")) {
          const pts = raw.split(",").map((x) => Number(x.trim()));
          if (pts.length === 3 && pts.every(Number.isFinite)) payload.position_m = pts;
        } else if (raw) {
          payload.target_id = raw;
        } else {
          payload.position_m = client.state?.position_m || [0, 0, 0];
        }
        client.sendAction("cic_pin", payload);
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
  c2List
);

root.append(topPanel, cicPinPanel, el("div", { className: "grid-2" }, hailPanel, woPanel), c2Panel);

function renderState(s) {
  const cmdOwner = s.seat_owners?.command;
  seatBadge.textContent = cmdOwner ? "CMD: OCCUPIED" : "CMD: OPEN";
  seatBadge.className = cmdOwner ? "pill ok" : "pill muted";

  const rep = s.reputation || {};
  const repPairs = Object.entries(rep).map(([k, v]) => `${k.toUpperCase()}: ${v >= 0 ? "+" : ""}${v}`).join("  ·  ");
  repLine.textContent = `REPUTATION: ${repPairs || "NEUTRAL"}  |  DC PRIORITY: ${String(s.dc_priority_deck || "AUTO").toUpperCase()}`;

  const pins = Array.isArray(s.cic_pins) ? s.cic_pins : [];
  pinBar.replaceChildren(...(pins.length ? pins.map((p) => {
    const kindCls = String(p.kind || "WAYPOINT").toLowerCase();
    return el("span", { className: `pin-chip ${kindCls}` },
      el("span", { textContent: `${String(p.kind || "WPT")} · ${String(p.label || p.id).toUpperCase()} (${String(p.seat || "CIC").toUpperCase()})` }),
      el("button", {
        type: "button",
        className: "pin-chip-del",
        "aria-label": `Remove pin ${p.id}`,
        textContent: "×",
        onClick: () => client.sendAction("cic_pin", { action: "remove", pin_id: p.id }),
      })
    );
  }) : [el("span", { className: "term-line muted", textContent: "NO ACTIVE SHARED CIC PINS" })]));

  // Populate allied C2 targets
  const allies = Array.isArray(s.datalink_allies) && s.datalink_allies.length ? s.datalink_allies : (s.fleet_ids || [s.ship_id].filter(Boolean));
  const curShipVal = c2ShipSel.value;
  c2ShipSel.replaceChildren(...allies.map((aid) => el("option", { value: aid, textContent: String(aid).toUpperCase() })));
  if (allies.includes(curShipVal)) c2ShipSel.value = curShipVal;

  // Active Narrative Hail Card
  const hail = s.active_hail;
  if (hail && hail.id) {
    const choices = Array.isArray(hail.choices) ? hail.choices : [];
    hailBox.replaceChildren(
      el("div", { className: "kv-card", style: "border-color:var(--accent-amber);" },
        el("div", { className: "kv-label", style: "color:var(--accent-amber);", textContent: `INCOMING HAIL · ${String(hail.sender || "UNKNOWN").toUpperCase()} (${Number(hail.remaining_s || 0).toFixed(1)}s)` }),
        el("div", { style: "margin:6px 0 10px;font-size:13px;", textContent: hail.text || "" }),
        el("div", { className: "btn-row" }, ...choices.map((ch, idx) =>
          el("button", {
            type: "button",
            className: "btn amber",
            textContent: `[${idx + 1}] ${ch.label || ch.id || idx + 1}`,
            onClick: () => client.sendAction("hail_reply", { hail_id: hail.id, choice: ch.id || (idx + 1) }),
          })
        ))
      )
    );
  } else {
    const hist = Array.isArray(s.comms_history) ? s.comms_history : [];
    hailBox.replaceChildren(
      el("div", { className: "term-line muted", textContent: hist.length ? `LAST COMMS: ${hist[hist.length - 1].sender || ""} — ${hist[hist.length - 1].text || ""}` : "COMMS CHANNEL QUIET — NO ACTIVE HAILS" })
    );
  }

  // Watch-Officer matrix
  const womap = s.watch_officers || {};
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
          onClick: () => client.sendAction("watch_officer", { seat, enabled: !active, doctrine: doc }),
        }),
        ...["CONSERVATIVE", "AGGRESSIVE", "STEALTH"].map((d) =>
          el("button", {
            type: "button",
            className: `btn ${doc === d ? "active" : ""}`,
            textContent: d.slice(0, 4),
            onClick: () => client.sendAction("watch_officer", { seat, enabled: true, doctrine: d }),
          })
        )
      )
    );
  }));

  // C2 Orders log
  const orders = Array.isArray(s.c2_orders) ? s.c2_orders : [];
  c2List.replaceChildren(...(orders.length ? orders.slice(-12).reverse().map((o) =>
    el("div", { className: "roster-row", style: "cursor:default;" },
      el("span", { textContent: `${o.order_id || "ORD"} -> ${String(o.target_ship || "").toUpperCase()} · ${o.kind || ""} (${o.status || "SENT"})` }),
      o.status === "PENDING" ? el("div", { className: "btn-row" },
        el("button", { type: "button", className: "btn green", textContent: "ACCEPT", onClick: () => client.sendAction("c2_response", { order_id: o.order_id, decision: "ACCEPT" }) }),
        el("button", { type: "button", className: "btn amber", textContent: "OVERRIDE", onClick: () => client.sendAction("c2_response", { order_id: o.order_id, decision: "OVERRIDE" }) })
      ) : el("span", { className: "pill muted", textContent: o.status || "OK" })
    )
  ) : [el("div", { className: "term-line muted", style: "padding:8px;", textContent: "NO SQUADRON C2 ORDERS TRANSMITTED" })]));
}

client.addEventListener("state", (ev) => renderState(ev.detail || {}));
client.init();
