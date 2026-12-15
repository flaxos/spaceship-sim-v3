// Native [?] Contextual Telemetry Toggletips (Sprint 51 / ADR-055)
// Built per Modern Web Guidance: popover="hint" + interestfor + popovertargetaction="show",
// capturing toggle listener syncing aria-expanded, beforetoggle "auto" fallback, zero innerHTML.

import { el } from "./ship_client.js";

export const TELEMETRY_TIPS = {
  tactical_motion: {
    title: "HEADING AND TRAVEL",
    what: "The solid chevron is the ship's nose. The dotted arrow is its current travel direction.",
    measures: "Heading and travel bearings share the map axes. Speed includes vertical motion.",
    why: "Turning the ship can move the nose without changing the drift. The camera may also look in a different direction.",
    action: "Compare the two bearings during a turn. At very low speed, the travel arrow disappears.",
    physics: "While the ship coasts, it retains velocity as you rotate. The map view changes its reference point.",
  },
  tactical_pins: {
    title: "SHARED CIC MARKERS",
    what: "Markers the crew can see on the same plot. Each one has a label and an originating station.",
    measures: "A marker refers to one contact or position. The plot also reads the contact's current elevation.",
    why: "A pin gives the crew a common reference for instructions and confirmations.",
    action: "Select a contact to inspect it. Use Pin contact to leave a shared marker.",
    physics: "A pin records a reference. Inspect the task and event history for confirmed outcomes.",
  },
  navball: {
    title: "3D ATTITUDE NAVBALL & VECTOR SYMBOLS",
    what: "Orientation sphere showing ship nose boresight against inertial pitch/heading/roll plus live velocity vectors.",
    measures: "Heading (000°-359°), Pitch (-90°..+90°), Roll, Prograde ○ (Cyan), and Retrograde ⊗ (Coral-Red).",
    why: "In Newtonian flight your nose and direction of travel decouple. Coral ⊗ shows the exact axis required to brake.",
    action: "Align ship nose onto Coral ⊗ until the Emerald lock ring lights (< 3° error), then apply main drive to brake.",
    physics: "Retrograde = -v / |v|. Main drive only pushes along +nose; braking requires a 180° RCS flip first.",
  },
  braking_ladder: {
    title: "BRAKING-MARGIN LADDER",
    what: "Real-time stopping-distance gauge calculated from current speed, mass, and available main thrust.",
    measures: "Stop distance (meters to zero speed), flip time (180° RCS slew time), and margin (range minus stopping distance).",
    why: "Prevents overshooting beacons or colliding with stations when closing at high torch speeds.",
    action: "Flip when margin approaches flip reserve; burn when advice turns BRAKE NOW. Emerald = safe margin; Coral = overshoot risk.",
    physics: "d_stop = v² / (2·a_eff) + v·t_flip. Margin = range_to_target - d_stop.",
  },
  holomap: {
    title: "TACTICAL HOLOTABLE & 3D ELEVATION PLOT",
    what: "Interactive top-down spatial plot mirroring the 3D CIC Holotable across Ship-Rel, Target-Rel, and Inertial frames.",
    measures: "Contact range, bearing rays [BRG], vertical Z-altitude (△ above / ▽ below), CPA threats (◈), and crew pins.",
    why: "Gives Ops, Helm, and Command one shared spatial truth including above/below separation and braking points.",
    action: "Drag to pan, scroll to zoom, click a contact to select, or Shift+Click space to drop a shared CIC tactical pin.",
    physics: "CPA time t_cpa = -dot(r_rel, v_rel) / |v_rel|²; d_cpa = |r_rel + v_rel·t_cpa|.",
  },
  cpa_threat: {
    title: "CLOSEST POINT OF APPROACH (CPA) MONITOR",
    what: "Collision and intercept predictor computed from relative position and relative velocity vectors.",
    measures: "Closest approach miss distance (m) and countdown time to CPA (s) for active tracks.",
    why: "Flags converging ships, torpedoes, or stations before a high-speed flyby becomes an impact.",
    action: "Translate laterally with RCS or execute an evasive vector burn when crimson ◈ CPA < 250 m.",
    physics: "Evaluated in Python across Fog-of-War visible tracks; occluded/lost tracks are excluded.",
  },
  cic_pins: {
    title: "SHARED MULTI-CREW CIC TACTICAL PINS",
    what: "Server-authoritative markers placed by any seated crew station (Godot or Web) and synced to every console.",
    measures: "Pin kind (THREAT / WAYPOINT / BRAKE / RENDEZVOUS), 3D coordinates, originating seat, and label.",
    why: "Lets Ops or Command mark a kill-zone, flank point, or brake point that immediately appears on Helm's 3D holotable.",
    action: "Pin selected contact, Shift+Click the tactical radar, or run 'pin <kind> <target|x,y,z> [label]' in ShipOS.",
    physics: "Bounded to 6 active pins per ship, checkpoint-persisted, and bit-exact in flight_lab.replay.",
  },
  bridge_wall: {
    title: "THREE-CLASS BRIDGE, SHUTTERS & CAM WALL",
    what: "Ship-class bridge architecture controls: Direct Canopy, Flight Deck Blast Shutters, and Windowless Armored CIC.",
    measures: "Bridge class, armor shutter state, exterior optical camera health, and active panoramic wall feed.",
    why: "Capital ships operate from buried windowless CIC bunkers relying on synthetic camera walls and Aft Retro-Cam.",
    action: "Toggle Blast Armor Shutters on Flight Decks or switch Panoramic Wall feeds (Forward / Aft Retro / Dock / Wireframe).",
    physics: "If hull optics trip OFFLINE or are destroyed, the wall drops cleanly into Synthetic Wireframe Vision.",
  },
  optics_cam: {
    title: "EXTERIOR OPTICAL ARRAY",
    what: "Hull-mounted multi-spectrum external camera pods feeding shuttered flight decks and windowless Armored CIC walls.",
    measures: "Optical array health (%) and status (NOMINAL / DEGRADED / OFFLINE / DESTROYED).",
    why: "Optical damage introduces OLED noise or drops feeds into synthetic wireframe vision without disabling flight.",
    action: "Reset the OPTICS breaker or click OPTICS in the subsystem schematic for an underway field patch (75% cap).",
    physics: "Non-mission-kill subsystem mounted on Bridge deck; drydock REPAIR restores 100%.",
  },
  deck_cutaway: {
    title: "6-DECK BULKHEAD & DAMAGE CONTROL CUTAWAY",
    what: "Cross-section of pressurized ship compartments from Bridge to Drive Bay showing pressure, O2, fire, and breaches.",
    measures: "Compartment pressure (kPa), fire level, breach rate, sealed bulkhead hatches, and active DC team location.",
    why: "Venting compartments to vacuum before battle prevents kinetic spall fires; vacuum slows DC/patch repair work.",
    action: "Click any deck on the cutaway to dispatch or recall Damage Control; seal hatches to isolate fires.",
    physics: "Fire chokes below 15 kPa; pressurized hits incur +0.22 spall damage bonus.",
  },
  sparklines: {
    title: "120-SAMPLE LIVE TELEMETRY SPARKLINES",
    what: "Rolling trend strips for Drive Temperature, Reactor Output, PDC Capacitor, and Pilot G-Load.",
    measures: "Short-horizon rate of change so Engineering can catch thermal soak or capacitor drain early.",
    why: "Static numbers hide trend slopes; rising drive temperature with retracted radiators precedes thermal trip.",
    action: "Switch coolant to COOL PURGE, deploy radiators, or dial reactor cap down before hitting t_trip.",
    physics: "Retracted radiators lower IR signature by routing rejected heat into the internal heatsink.",
  },
  docking_scope: {
    title: "TERMINAL DOCKING ALIGNMENT SCOPE",
    what: "6-DOF collar alignment indicator showing lateral offset, angular error, and corridor readiness.",
    measures: "Axial range (m), lateral offset (m), nose-to-collar angle (°), and corridor_ok latch envelope.",
    why: "Exceeding docking speed or angle tolerances triggers collar impact instead of hard capture.",
    action: "Engage DOCK ALIGN or null lateral drift with RCS until green corridor lock, then press HARD LATCH.",
    physics: "Hard latch zeros propulsion, halts propellant burn, and unlocks docked berth services.",
  },
  subsystems: {
    title: "SHIP SUBSYSTEMS",
    what: "Physical status of all 8 ship subsystems including Drive A/B, Reactor, Radiators, Sensors, PDC, RCS, and Hull Optics.",
    measures: "Component integrity (%) and operational state (NOMINAL / DEGRADED / OFFLINE / DESTROYED).",
    why: "Every combat hit degrades concrete ship capability—never abstract hull hit points.",
    action: "Click any non-destroyed degraded subsystem to start a 1.5-second underway field patch (up to 75%).",
    physics: "Mission-kill occurs when Reactor is destroyed or both Drives + PDC are offline/destroyed.",
  },
  master_cut: {
    title: "GUARDED MASTER CUT SAFETY SWITCH",
    what: "Two-step hardware-style guarded cutout that immediately latches all main drive and RCS demands to zero.",
    measures: "Guard cover state (GUARD / OPEN) and armed propulsion authority.",
    why: "Prevents accidental throttle input and guarantees an immediate zero-thrust emergency stop from any station.",
    action: "Flip GUARD open, then press MASTER CUT. Re-arm requires neutral controls.",
    physics: "Zeroes thrust immediately while preserving current Newtonian inertial velocity (coasting).",
  },
  fire_control: {
    title: "FIRE-CONTROL LOCK, RIPPLE SALVOS & PDC",
    what: "Unified tactical fire-control tile tracking active weapon lock, staggered ripple launches, and incoming threats.",
    measures: "Lock solution progress (0-100%), incoming threat time-to-impact (TTI), PDC magazine rounds, and capacitor charge.",
    why: "Solid Lock upgrades guided ordnance with terminal ECCM immunity and multi-hit resilience against enemy PDCs.",
    action: "Designate a hostile contact, wait for SOLID LOCK, launch staggered salvos, or click an inbound threat to prioritize PDC fire.",
    physics: "Enemy countermeasures or jamming can break lock; manual PDC bursts draw capacitor power outside Silent Hold.",
  },
};

let _initialized = false;
let _tipSeq = 0;

export function initTooltips() {
  if (_initialized || typeof document === "undefined") return;
  _initialized = true;

  // Modern Web Guidance: where popover="hint" is unsupported (defaults to "manual"),
  // upgrade toggletips to popover="auto" in capturing beforetoggle so click-opened tips still light-dismiss.
  const probe = document.createElement("div");
  probe.setAttribute("popover", "hint");
  if (probe.popover !== "hint") {
    document.addEventListener("beforetoggle", (ev) => {
      const target = ev.target;
      if (!(target instanceof HTMLElement)) return;
      if (ev.newState === "open" && target.getAttribute("popover") === "hint" && target.dataset.toggletip === "1") {
        target.setAttribute("popover", "auto");
      }
    }, true);
  }

  // Capturing toggle listener keeps aria-expanded strictly in sync with true popover open state.
  document.addEventListener("toggle", (ev) => {
    const target = ev.target;
    if (!(target instanceof HTMLElement) || !target.id) return;
    const isOpen = ev.newState === "open";
    const triggers = document.querySelectorAll(`[popovertarget="${CSS.escape(target.id)}"]`);
    for (const btn of triggers) {
      btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    }
  }, true);
}

/** Create an accessible [?] toggletip button + adjacent popover="hint" telemetry card. */
export function createToggletip(tipKey, customLabel = "") {
  initTooltips();
  const spec = TELEMETRY_TIPS[tipKey];
  if (!spec) return el("span", {});
  _tipSeq += 1;
  const popId = `ssv3-tip-${tipKey}-${_tipSeq}`;

  const btn = el("button", {
    type: "button",
    className: "help-tip-btn",
    interestfor: popId,
    popovertarget: popId,
    popovertargetaction: "show",
    "aria-label": customLabel || `Inspect ${spec.title}`,
    "aria-expanded": "false",
    textContent: "?",
  });

  const rows = [
    ["WHAT", spec.what, "var(--ink)"],
    ["MEASURES", spec.measures, "var(--accent-teal)"],
    ["WHY NOW", spec.why, "var(--accent-amber)"],
    ["ACTION", spec.action, "var(--accent-green)"],
    ["PHYSICS", spec.physics, "var(--accent-lavender)"],
  ].map(([k, v, col]) =>
    el("div", { className: "tip-row" },
      el("span", { className: "tip-key", style: `color:${col};`, textContent: k }),
      el("span", { className: "tip-val", textContent: v })
    )
  );

  const pop = el("div", {
    id: popId,
    popover: "hint",
    role: "tooltip",
    className: "tip-popover",
    "data-toggletip": "1",
  },
    el("div", { className: "tip-head", textContent: spec.title }),
    ...rows
  );

  // Fallback click toggle for browsers lacking Popover API entirely
  if (!Object.hasOwn(HTMLElement.prototype, "popover")) {
    btn.addEventListener("click", () => {
      const open = pop.classList.toggle("tip-fallback-open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  return el("span", { className: "toggletip-wrap" }, btn, pop);
}
