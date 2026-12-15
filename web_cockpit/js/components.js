// Reusable Expanse Glass Web Components (ADR-048 / ADR-049)
// Open Shadow DOM, inherited CSS custom properties, semantic native controls, zero innerHTML sinks.
import { contactLabel } from "./labels.js";

const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs = {}, text = null) {
  const n = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    n.setAttribute(k, String(v));
  }
  if (text !== null) n.textContent = String(text);
  return n;
}

/** 1. Two-Step Guarded Safety Flip Switch (<expanse-guarded-switch>) */
class ExpanseGuardedSwitch extends HTMLElement {
  static observedAttributes = ["label", "variant", "disabled"];

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._armed = false;
    this._timer = null;

    const style = document.createElement("style");
    style.textContent = `
      :host {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        font-family: var(--font-mono, monospace);
      }
      button {
        font: inherit;
        color: var(--ink, #f2ecdf);
        background: var(--bg-button, #0e192d);
        border: 1px solid var(--border-muted, #293854);
        padding: 5px 10px;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        cursor: pointer;
        min-block-size: 32px;
        clip-path: polygon(5px 0, 100% 0, 100% calc(100% - 5px), calc(100% - 5px) 100%, 0 100%, 0 5px);
      }
      button:disabled { opacity: 0.45; cursor: not-allowed; }
      .guard { color: var(--accent-amber, #ffb275); border-color: rgba(255, 178, 117, 0.55); }
      .guard.open { background: rgba(255, 59, 48, 0.22); border-color: var(--alert-red, #ff3b30); color: var(--danger, #fd826b); }
      .fire.armed { background: rgba(255, 59, 48, 0.34); border-color: var(--alert-red, #ff3b30); color: #ffffff; box-shadow: 0 0 12px rgba(255, 59, 48, 0.4); }
      .fire.teal.armed { background: rgba(95, 212, 232, 0.28); border-color: var(--accent-cyan, #5fd4e8); color: var(--accent-teal, #7ce8ff); }
    `;
    this._guardBtn = document.createElement("button");
    this._guardBtn.type = "button";
    this._guardBtn.className = "guard";
    this._guardBtn.textContent = "GUARD";
    this._guardBtn.setAttribute("aria-pressed", "false");

    this._actBtn = document.createElement("button");
    this._actBtn.type = "button";
    this._actBtn.className = "fire";
    this._actBtn.disabled = true;

    this._guardBtn.addEventListener("click", () => this.toggleGuard());
    this._actBtn.addEventListener("click", () => {
      if (!this._armed) return;
      this.disarm();
      this.dispatchEvent(new CustomEvent("trigger", { bubbles: true, composed: true }));
    });

    this.shadowRoot.append(style, this._guardBtn, this._actBtn);
    this._sync();
  }

  attributeChangedCallback() {
    this._sync();
  }

  toggleGuard() {
    if (this.hasAttribute("disabled")) return;
    if (this._armed) this.disarm();
    else {
      this._armed = true;
      clearTimeout(this._timer);
      this._timer = setTimeout(() => this.disarm(), 4500);
      this._sync();
    }
  }

  disarm() {
    this._armed = false;
    clearTimeout(this._timer);
    this._sync();
  }

  _sync() {
    const lbl = this.getAttribute("label") || "EXECUTE";
    const variant = this.getAttribute("variant") || "danger";
    const dis = this.hasAttribute("disabled");
    this._guardBtn.disabled = dis;
    this._guardBtn.textContent = this._armed ? "OPEN" : "GUARD";
    this._guardBtn.classList.toggle("open", this._armed);
    this._guardBtn.setAttribute("aria-pressed", this._armed ? "true" : "false");
    this._actBtn.textContent = lbl;
    this._actBtn.disabled = dis || !this._armed;
    this._actBtn.className = `fire ${variant} ${this._armed ? "armed" : ""}`;
  }
}

/** 2. 120-Sample Live Telemetry Sparkline Strip (<expanse-sparkline>) */
class ExpanseSparkline extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._channels = {
      temp: { label: "TEMP", unit: "K", color: "var(--accent-amber, #ffb275)", data: [], min: 280, max: 720 },
      reac: { label: "REAC", unit: "MW", color: "var(--accent-teal, #7ce8ff)", data: [], min: 0, max: 25 },
      pdc: { label: "PDC", unit: "MJ", color: "var(--accent-green, #62f5a8)", data: [], min: 0, max: 10 },
      gload: { label: "G-LD", unit: "G", color: "var(--accent-lavender, #b3a1de)", data: [], min: 0, max: 5 },
    };

    const style = document.createElement("style");
    style.textContent = `
      :host { display: block; container-type: inline-size; }
      .grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
      @container (max-width: 480px) { .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
      .card { background: rgba(4, 9, 18, 0.86); border: 1px solid var(--border-muted, #293854); padding: 6px 8px; }
      .head { display: flex; justify-content: space-between; font-family: var(--font-mono, monospace); font-size: 10px; color: var(--muted, #9aa8c0); margin-bottom: 4px; }
      .val { color: var(--ink, #f2ecdf); font-weight: 700; }
      svg { display: block; inline-size: 100%; block-size: 42px; }
    `;
    this._grid = document.createElement("div");
    this._grid.className = "grid";
    this._els = {};
    for (const [key, ch] of Object.entries(this._channels)) {
      const card = document.createElement("div");
      card.className = "card";
      const head = document.createElement("div");
      head.className = "head";
      const l = document.createElement("span");
      l.textContent = ch.label;
      const v = document.createElement("span");
      v.className = "val";
      v.textContent = "—";
      head.append(l, v);
      const svg = svgEl("svg", { viewBox: "0 0 120 40", preserveAspectRatio: "none" });
      const poly = svgEl("polyline", { fill: "none", stroke: ch.color, "stroke-width": "1.8", points: "" });
      svg.appendChild(poly);
      card.append(head, svg);
      this._grid.appendChild(card);
      this._els[key] = { v, poly };
    }
    this.shadowRoot.append(style, this._grid);
  }

  pushSnapshot(snap) {
    if (!snap) return;
    const shipId = snap.ship_id || "";
    if (this._lastShipId && shipId && shipId !== this._lastShipId) {
      for (const ch of Object.values(this._channels)) ch.data.length = 0;
      this._lastSig = "";
    }
    if (shipId) this._lastShipId = shipId;
    const sig = `${shipId}:${snap.tick ?? ""}:${snap.revision ?? ""}`;
    if (snap.tick != null && sig === this._lastSig) return;
    this._lastSig = sig;
    const vals = {
      temp: Number(snap.drive_temp_k ?? 300),
      reac: Number(snap.reactor_mw ?? 0),
      pdc: Number(snap.pd_capacitor_mj ?? 0),
      gload: Number(snap.accel_g ?? 0),
    };
    for (const [k, ch] of Object.entries(this._channels)) {
      const val = Number.isFinite(vals[k]) ? vals[k] : 0;
      ch.data.push(val);
      if (ch.data.length > 120) ch.data.shift();
      const lo = Math.min(ch.min, ...ch.data);
      const hi = Math.max(ch.max, ...ch.data, lo + 1e-3);
      const n = ch.data.length;
      const pts = ch.data.map((d, i) => {
        const x = n > 1 ? (i / (n - 1)) * 120 : 120;
        const y = 38 - ((d - lo) / (hi - lo)) * 34;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      }).join(" ");
      this._els[k].poly.setAttribute("points", pts);
      this._els[k].v.textContent = k === "temp" ? `${Math.round(val)}K` : `${val.toFixed(1)}${ch.unit}`;
    }
  }
}

/** 3. Interactive 6-Deck Ship Cutaway SVG (<expanse-deck-cutaway>) */
class ExpanseDeckCutaway extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._order = [
      ["bridge", "BRDG"],
      ["ops_deck", "OPS"],
      ["magazine", "MAG"],
      ["cargo_bay", "CRGO"],
      ["engineering", "ENG"],
      ["drive_bay", "DRV"],
    ];
    const style = document.createElement("style");
    style.textContent = `
      :host { display: block; }
      svg { display: block; inline-size: 100%; block-size: auto; aspect-ratio: 680 / 88; background: rgba(3, 8, 17, 0.94); border: 1px solid var(--border-muted, #293854); }
      .deck-slot { cursor: pointer; }
      .deck-slot:hover rect { stroke-width: 2.4; filter: brightness(1.15); }
      text { font-family: var(--font-mono, monospace); pointer-events: none; }
    `;
    this._svg = svgEl("svg", { viewBox: "0 0 680 88", role: "group", "aria-label": "6-deck ship cross-section cutaway" });
    this.shadowRoot.append(style, this._svg);
    this.updateCompartments({});
  }

  updateCompartments(comp) {
    const byId = {};
    for (const d of (comp?.decks || [])) {
      if (d?.id) byId[d.id] = d;
    }
    const sig = this._order.map(([did]) => {
      const ds = byId[did] || {};
      return `${Math.round(ds.pressure_kpa ?? 101.3)}:${Boolean(ds.fire) || Number(ds.fire_level ?? 0) > 0.02}:${Boolean(ds.breached) || Number(ds.breach_rate ?? 0) > 0.02}:${Boolean(ds.hatch_sealed)}:${Boolean(ds.dc_team) || Boolean(ds.dc_present)}`;
    }).join("|");
    if (sig === this._lastDeckSig) return;
    this._lastDeckSig = sig;
    this._svg.replaceChildren();
    // Outer tapered hull silhouette
    this._svg.appendChild(svgEl("polygon", {
      points: "12,48 44,14 632,14 666,24 666,72 632,78 44,78",
      fill: "rgba(12, 24, 42, 0.55)",
      stroke: "var(--accent-cyan, #5fd4e8)",
      "stroke-width": "1.5",
    }));
    const slotW = 90;
    const gap = 8;
    const startX = 50;
    this._order.forEach(([did, tag], i) => {
      const ds = byId[did] || {};
      const p = Number(ds.pressure_kpa ?? 101.3);
      const fire = Boolean(ds.fire) || Number(ds.fire_level ?? 0) > 0.02;
      const breach = Boolean(ds.breached) || Number(ds.breach_rate ?? 0) > 0.02;
      const sealed = Boolean(ds.hatch_sealed);
      const dc = Boolean(ds.dc_team) || Boolean(ds.dc_present);

      let fill = "#0f2238";
      let stroke = "var(--accent-cyan, #5fd4e8)";
      let statusTxt = `${Math.round(p)} kPa`;
      if (breach) { fill = "#4c1019"; stroke = "var(--alert-red, #ff3b30)"; statusTxt = "BREACH!"; }
      else if (fire) { fill = "#4e1d10"; stroke = "var(--accent-amber, #ffb275)"; statusTxt = "FIRE!"; }
      else if (p < 5) { fill = "#0b1326"; stroke = "var(--accent-teal, #7ce8ff)"; statusTxt = "VAC"; }
      if (sealed) stroke = "var(--accent-amber, #ffb275)";

      const g = svgEl("g", { class: "deck-slot", tabindex: "0", role: "button", "aria-label": `${tag} ${statusTxt}` });
      const x = startX + i * (slotW + gap);
      g.appendChild(svgEl("rect", { x, y: 22, width: slotW, height: 48, rx: 3, fill, stroke, "stroke-width": (fire || breach || sealed) ? 2.2 : 1.2 }));
      g.appendChild(svgEl("text", { x: x + 8, y: 40, fill: dc ? "#62f5a8" : "#f2ecdf", "font-size": 12, "font-weight": 700 }, dc ? `${tag} [DC]` : tag));
      g.appendChild(svgEl("text", { x: x + 8, y: 59, fill: stroke, "font-size": 11 }, sealed ? `${statusTxt} · S` : statusTxt));
      const emit = () => this.dispatchEvent(new CustomEvent("deck-select", { detail: { deckId: did, state: ds }, bubbles: true, composed: true }));
      g.addEventListener("click", emit);
      g.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); emit(); } });
      this._svg.appendChild(g);
    });
  }
}

/** 4. Live Attitude Navball (<expanse-navball>) — Phase 11 Prograde ○ / Coral Retrograde ⊗ / Emerald Lock Ring */
class ExpanseNavball extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = `
      :host { display: block; container-type: inline-size; }
      canvas { display: block; inline-size: 100%; max-inline-size: 248px; aspect-ratio: 1; margin-inline: auto; }
    `;
    this._canvas = document.createElement("canvas");
    this._canvas.width = 248;
    this._canvas.height = 248;
    this.shadowRoot.append(style, this._canvas);
    this.updateAttitude(0, 0, 0, null);
  }

  updateAttitude(hdgDeg = 0, pitDeg = 0, rolDeg = 0, snap = null) {
    const ctx = this._canvas.getContext("2d");
    const w = this._canvas.width, h = this._canvas.height;
    const cx = w / 2, cy = h / 2, r = 98;
    ctx.clearRect(0, 0, w, h);

    const ng = snap?.nav_guidance || (snap && typeof snap.brake_state === "string" ? snap : null);
    const vel = Array.isArray(snap?.velocity_mps) && snap.velocity_mps.length === 3 ? snap.velocity_mps : null;
    const speed = vel ? Math.hypot(Number(vel[0]) || 0, Number(vel[1]) || 0, Number(vel[2]) || 0) : 0;

    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.clip();

    // Horizon split rotated by roll and shifted by pitch
    ctx.translate(cx, cy);
    ctx.rotate((-rolDeg * Math.PI) / 180);
    const pitchPx = Math.max(-r, Math.min(r, (pitDeg / 90) * r));
    ctx.fillStyle = "#0b2438";
    ctx.fillRect(-r - 20, -r - 20, (r + 20) * 2, r + 20 + pitchPx);
    ctx.fillStyle = "#1c1317";
    ctx.fillRect(-r - 20, pitchPx, (r + 20) * 2, r + 20 - pitchPx);

    // Horizon & pitch ladder
    ctx.strokeStyle = "#7ce8ff";
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(-r, pitchPx);
    ctx.lineTo(r, pitchPx);
    ctx.stroke();

    ctx.strokeStyle = "rgba(124,232,255,0.38)";
    ctx.lineWidth = 1;
    for (let deg = -60; deg <= 60; deg += 15) {
      if (deg === 0) continue;
      const py = pitchPx - (deg / 90) * r;
      const hw = deg % 30 === 0 ? 34 : 18;
      ctx.beginPath();
      ctx.moveTo(-hw, py);
      ctx.lineTo(hw, py);
      ctx.stroke();
    }

    // Heading meridians
    for (let hdeg = 0; hdeg < 360; hdeg += 30) {
      const diff = ((hdeg - hdgDeg + 540) % 360) - 180;
      if (Math.abs(diff) > 85) continue;
      const hx = Math.sin((diff * Math.PI) / 180) * r;
      ctx.strokeStyle = "rgba(95,212,232,0.28)";
      ctx.beginPath();
      ctx.moveTo(hx, -r);
      ctx.lineTo(hx, r);
      ctx.stroke();
      ctx.fillStyle = "#f2ecdf";
      ctx.font = "bold 10px 'Noto Sans Mono', monospace";
      ctx.textAlign = "center";
      ctx.fillText(String(hdeg).padStart(3, "0"), hx, pitchPx - 4);
    }

    // Phase 11 Prograde (Cyan ○) & Retrograde (Coral-Red ⊗ + Emerald Lock Ring)
    if (vel && speed >= 0.5) {
      const px = Number(vel[0]) / speed;
      const py = Number(vel[1]) / speed;
      const pz = Math.max(-1, Math.min(1, Number(vel[2]) / speed));
      const proHdg = (((Math.atan2(-py, px) * 180) / Math.PI) % 360 + 360) % 360;
      const proPit = (Math.asin(pz) * 180) / Math.PI;
      const retHdg = (proHdg + 180) % 360;
      const retPit = -proPit;

      const projectVec = (vHdg, vPit) => {
        const dH = ((vHdg - hdgDeg + 540) % 360) - 180;
        const behind = Math.abs(dH) > 85;
        let x = Math.sin((Math.max(-85, Math.min(85, dH)) * Math.PI) / 180) * r * Math.cos((vPit * Math.PI) / 180);
        let y = pitchPx - (vPit / 90) * r;
        const mag = Math.hypot(x, y);
        const maxR = r - 11;
        if (behind || mag > maxR) {
          const ang = Math.atan2(y, behind ? (dH >= 0 ? Math.abs(x) + 12 : -Math.abs(x) - 12) : x);
          x = Math.cos(ang) * maxR;
          y = Math.sin(ang) * maxR;
        }
        return { x, y, behind };
      };

      const proPt = projectVec(proHdg, proPit);
      ctx.save();
      ctx.strokeStyle = "#7ce8ff";
      ctx.lineWidth = proPt.behind ? 1.3 : 2.0;
      ctx.globalAlpha = proPt.behind ? 0.55 : 0.95;
      ctx.beginPath();
      ctx.arc(proPt.x, proPt.y, 7, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(proPt.x - 11, proPt.y); ctx.lineTo(proPt.x - 7, proPt.y);
      ctx.moveTo(proPt.x + 7, proPt.y); ctx.lineTo(proPt.x + 11, proPt.y);
      ctx.moveTo(proPt.x, proPt.y - 7); ctx.lineTo(proPt.x, proPt.y - 11);
      ctx.stroke();
      ctx.restore();

      const retPt = projectVec(retHdg, retPit);
      const locked = Boolean(ng?.retro_locked);
      ctx.save();
      if (locked) {
        ctx.strokeStyle = "#62f5a8";
        ctx.lineWidth = 2.4;
        ctx.beginPath();
        ctx.arc(retPt.x, retPt.y, 12.5, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.strokeStyle = "#fd826b";
      ctx.lineWidth = retPt.behind ? 1.4 : 2.1;
      ctx.globalAlpha = retPt.behind ? 0.65 : 1.0;
      ctx.beginPath();
      ctx.arc(retPt.x, retPt.y, 7.5, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(retPt.x - 5, retPt.y - 5); ctx.lineTo(retPt.x + 5, retPt.y + 5);
      ctx.moveTo(retPt.x + 5, retPt.y - 5); ctx.lineTo(retPt.x - 5, retPt.y + 5);
      ctx.stroke();
      ctx.restore();
    }
    ctx.restore();

    // Outer bezel ring & nose crosshair
    const flyingAft = Boolean(ng?.flying_aft);
    const retroLocked = Boolean(ng?.retro_locked);
    ctx.strokeStyle = retroLocked ? "#62f5a8" : (flyingAft ? "#fd826b" : "#5fd4e8");
    ctx.lineWidth = retroLocked || flyingAft ? 2.6 : 2;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.stroke();

    ctx.strokeStyle = "#ffb275";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(cx - 22, cy); ctx.lineTo(cx - 8, cy);
    ctx.moveTo(cx + 8, cy); ctx.lineTo(cx + 22, cy);
    ctx.moveTo(cx, cy - 8); ctx.lineTo(cx, cy - 18);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(cx, cy, 4, 0, Math.PI * 2);
    ctx.stroke();

    // Top TAIL-FIRST / RETRO LOCK status pill
    if (retroLocked || flyingAft) {
      const badgeTxt = retroLocked ? "RETRO LOCK ⊗" : "TAIL-FIRST ⊗";
      ctx.fillStyle = retroLocked ? "rgba(10, 40, 28, 0.92)" : "rgba(62, 16, 18, 0.92)";
      ctx.strokeStyle = retroLocked ? "#62f5a8" : "#fd826b";
      ctx.lineWidth = 1.2;
      ctx.fillRect(cx - 52, 6, 104, 17);
      ctx.strokeRect(cx - 52, 6, 104, 17);
      ctx.fillStyle = retroLocked ? "#62f5a8" : "#fd826b";
      ctx.font = "bold 10px 'Noto Sans Mono', monospace";
      ctx.textAlign = "center";
      ctx.fillText(badgeTxt, cx, 18);
    }

    ctx.fillStyle = "#7ce8ff";
    ctx.font = "bold 11px 'Noto Sans Mono', monospace";
    ctx.textAlign = "center";
    ctx.fillText(`HDG ${String(Math.round(((hdgDeg % 360) + 360) % 360)).padStart(3, "0")}°  P${pitDeg >= 0 ? "+" : ""}${Math.round(pitDeg)}°  R${Math.round(rolDeg)}°`, cx, h - 5);
  }
}

/** 4b. Authoritative Python Braking-Margin Ladder (<expanse-braking-bar>) */
class ExpanseBrakingBar extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = `
      :host { display: block; container-type: inline-size; font-family: var(--font-mono, monospace); }
      .box { background: rgba(4, 9, 18, 0.9); border: 1px solid var(--border-muted, #293854); padding: 8px 10px; display: grid; gap: 6px; }
      .top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
      .lbl { font-size: 10px; letter-spacing: 0.06em; color: var(--muted, #9aa8c0); }
      .badge { font-size: 10px; font-weight: 700; padding: 2px 7px; border: 1px solid var(--border-muted, #293854); color: var(--accent-teal, #7ce8ff); }
      .badge.ok { border-color: var(--accent-green, #62f5a8); color: var(--accent-green, #62f5a8); background: rgba(98, 245, 168, 0.12); }
      .badge.warn { border-color: var(--accent-amber, #ffb275); color: var(--accent-amber, #ffb275); background: rgba(255, 178, 117, 0.14); }
      .badge.danger { border-color: var(--alert-red, #ff3b30); color: var(--danger, #fd826b); background: rgba(255, 59, 48, 0.18); }
      .track { position: relative; block-size: 12px; background: rgba(14, 24, 42, 0.95); border: 1px solid var(--border-muted, #293854); overflow: hidden; }
      .fill-burn { position: absolute; inset-block: 0; inset-inline-start: 0; background: var(--accent-green, #62f5a8); transition: inline-size 90ms linear; }
      .fill-flip { position: absolute; inset-block: 0; background: var(--accent-amber, #ffb275); transition: inline-size 90ms linear, inset-inline-start 90ms linear; }
      .grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; font-size: 11px; }
      @container (max-width: 380px) { .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
      .cell { background: rgba(8, 16, 30, 0.86); padding: 4px 6px; border: 1px solid rgba(41, 56, 84, 0.7); }
      .ck { font-size: 9px; color: var(--muted, #9aa8c0); }
      .cv { font-size: 12px; font-weight: 700; color: var(--ink, #f2ecdf); }
    `;
    this._box = document.createElement("div");
    this._box.className = "box";
    const top = document.createElement("div");
    top.className = "top";
    const lbl = document.createElement("span");
    lbl.className = "lbl";
    lbl.textContent = "BRAKING-MARGIN LADDER";
    this._badge = document.createElement("span");
    this._badge.className = "badge";
    this._badge.textContent = "STATIONARY";
    top.append(lbl, this._badge);

    const track = document.createElement("div");
    track.className = "track";
    this._fillBurn = document.createElement("div");
    this._fillBurn.className = "fill-burn";
    this._fillFlip = document.createElement("div");
    this._fillFlip.className = "fill-flip";
    track.append(this._fillBurn, this._fillFlip);

    const grid = document.createElement("div");
    grid.className = "grid";
    this._vals = {};
    for (const [k, t] of [["stop", "STOP DIST"], ["flip", "FLIP TIME"], ["mrg", "MARGIN"], ["ret", "RETRO ERR"]]) {
      const cell = document.createElement("div");
      cell.className = "cell";
      const ck = document.createElement("div");
      ck.className = "ck";
      ck.textContent = t;
      const cv = document.createElement("div");
      cv.className = "cv";
      cv.textContent = "—";
      cell.append(ck, cv);
      grid.appendChild(cell);
      this._vals[k] = cv;
    }

    this._box.append(top, track, grid);
    this.shadowRoot.append(style, this._box);
  }

  updateGuidance(ng, rangeM = 0) {
    const g = ng && typeof ng === "object" ? ng : {};
    const st = String(g.brake_state || "STATIONARY").toUpperCase();
    this._badge.textContent = g.recommended_brake_throttle ? `${st} · REC ${Math.round(g.recommended_brake_throttle * 100)}%` : st;
    let bCls = "badge";
    if (["OVERSHOOT", "NO_BRAKE"].includes(st)) bCls = "badge danger";
    else if (["FLIP_NOW", "BURN_NOW"].includes(st)) bCls = "badge warn";
    else if (["BRAKING", "CUT_READY", "COAST", "DOCKED"].includes(st)) bCls = "badge ok";
    this._badge.className = bCls;

    const dStop = g.d_stop_m != null ? Number(g.d_stop_m) : null;
    const dBurn = g.d_brake_burn_m != null ? Number(g.d_brake_burn_m) : (dStop || 0);
    const dFlip = g.d_flip_lead_m != null ? Number(g.d_flip_lead_m) : 0;
    const rng = Math.max(1, Number(rangeM) || 0, dStop || 1);
    const burnPct = dStop != null ? Math.max(0, Math.min(100, (dBurn / rng) * 100)) : 0;
    const flipPct = dStop != null ? Math.max(0, Math.min(100 - burnPct, (dFlip / rng) * 100)) : 0;

    this._fillBurn.style.inlineSize = `${burnPct.toFixed(1)}%`;
    this._fillBurn.style.background = st === "OVERSHOOT" || st === "NO_BRAKE"
      ? "var(--alert-red, #ff3b30)"
      : (st === "FLIP_NOW" || st === "BURN_NOW" ? "var(--accent-amber, #ffb275)" : "var(--accent-green, #62f5a8)");
    this._fillFlip.style.insetInlineStart = `${burnPct.toFixed(1)}%`;
    this._fillFlip.style.inlineSize = `${flipPct.toFixed(1)}%`;

    const fmtM = (v) => v == null ? "—" : (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(2)} km` : `${Math.round(v)} m`);
    this._vals.stop.textContent = fmtM(dStop);
    this._vals.flip.textContent = g.t_flip_s != null ? `${Number(g.t_flip_s).toFixed(1)} s` : "—";
    this._vals.mrg.textContent = g.brake_margin_m != null ? `${Number(g.brake_margin_m) >= 0 ? "+" : ""}${fmtM(Number(g.brake_margin_m))}` : "—";
    this._vals.mrg.style.color = g.brake_margin_m != null && Number(g.brake_margin_m) < 0
      ? "var(--danger, #fd826b)"
      : (g.brake_margin_m != null ? "var(--accent-green, #62f5a8)" : "var(--ink, #f2ecdf)");
    this._vals.ret.textContent = g.retro_err_deg != null
      ? `${Number(g.retro_err_deg).toFixed(1)}°${g.retro_locked ? " LOCK" : ""}`
      : "—";
    this._vals.ret.style.color = g.retro_locked ? "var(--accent-green, #62f5a8)" : "var(--ink, #f2ecdf)";
  }
}

/** 5. Interactive Zoom/Pan Tactical Radar Plot (<expanse-radar-plot>) — Phase 11 Frames, 3D Z-Tags, CPA & Shared CIC Pins */
class ExpanseRadarPlot extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._scaleM = 5000;
    this._autoScale = true;
    this._panX = 0;
    this._panY = 0;
    this._dragging = false;
    this._lastPt = null;
    this._snap = {};
    this._selectedId = "";
    this._hitTargets = [];
    this._frameMode = "SHIP-REL"; // SHIP-REL | TGT-REL | INERTIAL
    this._inertialOrigin = null;

    const style = document.createElement("style");
    style.textContent = `
      :host { display: block; }
      .wrap { position: relative; }
      canvas { display: block; inline-size: 100%; block-size: 328px; background: #030711; border: 1px solid var(--border-muted, #293854); cursor: crosshair; }
      .controls { position: absolute; inset-block-start: 8px; inset-inline-end: 8px; display: flex; gap: 4px; flex-wrap: wrap; }
      .frames { position: absolute; inset-block-start: 8px; inset-inline-start: 8px; display: flex; gap: 4px; }
      button { font: bold 10px var(--font-mono, monospace); background: rgba(10, 18, 34, 0.9); color: var(--accent-teal, #7ce8ff); border: 1px solid var(--border-muted, #293854); padding: 3px 7px; cursor: pointer; }
      button.active { border-color: var(--accent-amber, #ffb275); color: var(--accent-amber, #ffb275); background: rgba(255, 178, 117, 0.14); }
      :host([tactical]) canvas { block-size: clamp(230px, 35dvh, 410px); background: var(--bg-panel); touch-action: none; }
      :host([tactical]) .wrap { display: flex; flex-wrap: wrap; align-items: start; justify-content: space-between; gap: 6px; }
      :host([tactical]) .controls, :host([tactical]) .frames { position: static; flex-wrap: wrap; }
      :host([tactical]) button { min-block-size: 36px; min-inline-size: 36px; }
      :host([tactical]) button:focus-visible { outline: 2px solid var(--border-focus); outline-offset: -2px; }
      @media (pointer: coarse) {
        :host([tactical]) button { min-block-size: 44px; min-inline-size: 44px; }
      }
    `;
    const wrap = document.createElement("div");
    wrap.className = "wrap";
    this._canvas = document.createElement("canvas");
    this._canvas.setAttribute("role", "img");
    this._canvas.setAttribute("aria-label", "CIC position plot");
    this._canvas.width = 620;
    this._canvas.height = 328;

    const frames = document.createElement("div");
    frames.className = "frames";
    this._frameBtns = {};
    for (const fm of ["SHIP-REL", "TGT-REL", "INERTIAL"]) {
      const fb = document.createElement("button");
      fb.type = "button";
      fb.textContent = fm;
      fb.className = fm === this._frameMode ? "active" : "";
      fb.setAttribute("aria-pressed", String(fm === this._frameMode));
      fb.addEventListener("click", () => {
        this._frameMode = fm;
        if (fm === "INERTIAL") {
          const sp = this._snap.position_m || [0, 0, 0];
          this._inertialOrigin = [Number(sp[0]) || 0, Number(sp[1]) || 0, Number(sp[2]) || 0];
        }
        for (const [k, b] of Object.entries(this._frameBtns)) {
          b.classList.toggle("active", k === fm);
          b.setAttribute("aria-pressed", String(k === fm));
        }
        this.render();
      });
      this._frameBtns[fm] = fb;
      frames.appendChild(fb);
    }

    const ctrls = document.createElement("div");
    ctrls.className = "controls";
    const mkBtn = (txt, label, fn) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = txt;
      b.setAttribute("aria-label", label);
      b.addEventListener("click", fn);
      return b;
    };
    ctrls.append(
      mkBtn("+", "Zoom in", () => { this._autoScale = false; this._scaleM = Math.max(500, this._scaleM * 0.65); this.render(); }),
      mkBtn("−", "Zoom out", () => { this._autoScale = false; this._scaleM = Math.min(250000, this._scaleM * 1.5); this.render(); }),
      mkBtn("AUTO", "Automatic zoom", () => { this._autoScale = true; this._panX = 0; this._panY = 0; this.render(); }),
      mkBtn("CTR", "Center plot", () => { this._panX = 0; this._panY = 0; this.render(); })
    );
    wrap.append(this._canvas, frames, ctrls);
    this.shadowRoot.append(style, wrap);

    this._canvas.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      this._autoScale = false;
      this._scaleM = Math.max(400, Math.min(250000, this._scaleM * (ev.deltaY > 0 ? 1.18 : 0.84)));
      this.render();
    }, { passive: false });

    this._canvas.addEventListener("pointerdown", (ev) => {
      const rect = this._canvas.getBoundingClientRect();
      const width = this._plotWidth || this._canvas.width;
      const height = this._plotHeight || this._canvas.height;
      const sx = (ev.clientX - rect.left) * (width / rect.width);
      const sy = (ev.clientY - rect.top) * (height / rect.height);
      const hit = this._hitTargets.find((ht) => Math.hypot(sx - ht.x, sy - ht.y) <= 14);
      if (ev.shiftKey) {
        if (hit && hit.kind !== "pin") {
          this.dispatchEvent(new CustomEvent("pin-drop", {
            detail: { target_id: hit.id, kind: hit.hostile ? "THREAT" : "WAYPOINT", label: hit.id.toUpperCase() },
            bubbles: true,
            composed: true,
          }));
          return;
        }
        const orig = this._frameOrigin();
        const cx = width / 2 + this._panX;
        const cy = height / 2 + this._panY;
        const radPx = Math.min(width, height) * 0.43;
        const pxPerM = radPx / this._scaleM;
        const wx = Math.round(orig[0] + (sx - cx) / pxPerM);
        const wy = Math.round(orig[1] - (sy - cy) / pxPerM);
        const wz = Math.round(orig[2]);
        this.dispatchEvent(new CustomEvent("pin-drop", {
          detail: { position_m: [wx, wy, wz], kind: "WAYPOINT", label: `WPT ${wx},${wy}` },
          bubbles: true,
          composed: true,
        }));
        return;
      }
      if (hit) {
        this._selectedId = hit.id;
        this.dispatchEvent(new CustomEvent("target-select", { detail: { id: hit.id }, bubbles: true, composed: true }));
        this.render();
        return;
      }
      this._dragging = true;
      this._lastPt = { x: ev.clientX, y: ev.clientY };
    });
    window.addEventListener("pointermove", (ev) => {
      if (!this._dragging || !this._lastPt) return;
      this._panX += ev.clientX - this._lastPt.x;
      this._panY += ev.clientY - this._lastPt.y;
      this._lastPt = { x: ev.clientX, y: ev.clientY };
      this.render();
    });
    window.addEventListener("pointerup", () => { this._dragging = false; });
    window.addEventListener("pointercancel", () => { this._dragging = false; });
  }

  _frameOrigin() {
    const sp = this._snap.position_m || [0, 0, 0];
    if (this._frameMode === "INERTIAL") {
      if (!this._inertialOrigin) this._inertialOrigin = [Number(sp[0]) || 0, Number(sp[1]) || 0, Number(sp[2]) || 0];
      return this._inertialOrigin;
    }
    if (this._frameMode === "TGT-REL") {
      const tr = this._snap.tracks?.[this._selectedId];
      if (this.hasAttribute("tactical")) {
        if (tr && !tr.lost && !tr.occluded && !tr.bearing_only && Array.isArray(tr.position_m)) return tr.position_m.map(Number);
        return [Number(sp[0]) || 0, Number(sp[1]) || 0, Number(sp[2]) || 0];
      }
      if (tr && Array.isArray(tr.position_m)) return tr.position_m.map(Number);
      if (Array.isArray(this._snap.beacon_position_m)) return this._snap.beacon_position_m.map(Number);
    }
    return [Number(sp[0]) || 0, Number(sp[1]) || 0, Number(sp[2]) || 0];
  }

  updateSnapshot(snap, selectedId = "") {
    if (this.hasAttribute("tactical") &&
        (this._snap.ship_id !== snap?.ship_id || this._snap.epoch !== snap?.epoch)) {
      this._inertialOrigin = null;
      this._panX = 0;
      this._panY = 0;
    }
    this._snap = snap || {};
    if (selectedId || this.hasAttribute("tactical")) this._selectedId = selectedId;
    this.render();
  }

  render() {
    const rect = this._canvas.getBoundingClientRect();
    const tactical = this.hasAttribute("tactical");
    const pixelRatio = tactical ? Math.min(window.devicePixelRatio || 1, 3) : 1;
    const w = Math.max(tactical ? 1 : 320, Math.round(rect.width || 620));
    const h = Math.max(tactical ? 1 : 260, Math.round(rect.height || 328));
    const wantW = Math.round(w * pixelRatio);
    const wantH = Math.round(h * pixelRatio);
    this._plotWidth = w;
    this._plotHeight = h;
    if (this._canvas.width !== wantW || this._canvas.height !== wantH) {
      this._canvas.width = wantW;
      this._canvas.height = wantH;
    }
    const ctx = this._canvas.getContext("2d");
    ctx.setTransform(wantW / w, 0, 0, wantH / h, 0, 0);
    const cx = w / 2 + this._panX, cy = h / 2 + this._panY;
    const radPx = Math.min(w, h) * 0.43;
    this._hitTargets = [];
    const placedLabels = [];
    const placeLabelY = (x, y) => {
      let ly = y;
      for (let attempt = 0; attempt < 8; attempt++) {
        if (!placedLabels.some((p) => Math.abs(p.x - x) < 120 && Math.abs(p.y - ly) < 13)) break;
        ly += 13;
      }
      placedLabels.push({ x, y: ly });
      return ly;
    };

    const drawLabel = (value, x, y) => {
      if (!tactical) {
        ctx.fillText(value, x, placeLabelY(x, y));
        return;
      }
      const textWidth = ctx.measureText(value).width;
      const labelX = x + textWidth > w - 6 ? Math.max(6, x - textWidth - 22) : Math.max(6, x);
      const labelY = Math.max(12, Math.min(h - 25, placeLabelY(labelX, y)));
      ctx.fillText(value, labelX, labelY, w - labelX - 6);
    };

    ctx.clearRect(0, 0, w, h);

    // Concentric tactical rings
    ctx.strokeStyle = "rgba(95, 212, 232, 0.16)";
    ctx.lineWidth = 1;
    for (const frac of [0.33, 0.66, 1.0]) {
      ctx.beginPath();
      ctx.arc(cx, cy, radPx * frac, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.moveTo(cx - radPx, cy); ctx.lineTo(cx + radPx, cy);
    ctx.moveTo(cx, cy - radPx); ctx.lineTo(cx, cy + radPx);
    ctx.stroke();

    const sp = this._snap.position_m || [0, 0, 0];
    const orig = this._frameOrigin();
    if (this._autoScale) {
      let maxD = tactical ? 500 : 1200;
      const pushPos = (p) => {
        if (!Array.isArray(p) || p.length < 2) return;
        const d = Math.hypot(Number(p[0]) - Number(orig[0]), Number(p[1]) - Number(orig[1]));
        if (d > 50 && d <= 220000) maxD = Math.max(maxD, d * 1.32);
      };
      pushPos(this._snap.beacon_position_m);
      pushPos(this._snap.nav_guidance?.stop_point_m);
      for (const tr of Object.values(this._snap.tracks || {})) {
        if (!tr?.lost && !tr?.bearing_only) pushPos(tr.position_m);
      }
      for (const pin of (this._snap.cic_pins || [])) pushPos(pin?.position_m);
      this._scaleM = Math.max(tactical ? 400 : 800, Math.min(250000, maxD));
    }
    const pxPerM = radPx / this._scaleM;
    const toScreen = (pos) => ({
      x: cx + (Number(pos[0]) - Number(orig[0])) * pxPerM,
      y: cy - (Number(pos[1]) - Number(orig[1])) * pxPerM,
    });
    const ownPt = toScreen(sp);

    // Active LIDAR PING pulse ring centered on own ship
    const pingTicks = Number(this._snap.sensor_ping_ticks || 0);
    if (pingTicks > 0) {
      const frac = 1 - Math.min(1, pingTicks / 90);
      ctx.strokeStyle = `rgba(124, 232, 255, ${(1 - frac * 0.7).toFixed(2)})`;
      ctx.lineWidth = 2.2;
      ctx.beginPath();
      ctx.arc(ownPt.x, ownPt.y, Math.max(12, radPx * frac), 0, Math.PI * 2);
      ctx.stroke();
    }

    // Sprint 75: 900 m PDC Intercept Envelope Ring
    const pdcMode = String(this._snap.pdc_mode || "HOLD").toUpperCase();
    const threats = Array.isArray(this._snap.threats) ? this._snap.threats : [];
    const pdcR = 900 * pxPerM;
    if ((pdcMode !== "HOLD" || threats.length > 0) && pdcR >= 10 && pdcR <= radPx * 1.15) {
      const blind = Boolean(this._snap.pdc_blind_arc);
      ctx.save();
      if (blind) ctx.setLineDash([5, 4]);
      ctx.strokeStyle = blind ? "rgba(255, 59, 48, 0.8)" : "rgba(124, 232, 255, 0.34)";
      ctx.lineWidth = blind ? 1.6 : 1.1;
      ctx.beginPath();
      ctx.arc(ownPt.x, ownPt.y, pdcR, 0, Math.PI * 2);
      ctx.stroke();
      if (pdcR >= 26) {
        ctx.fillStyle = blind ? "#ff3b30" : "rgba(141, 228, 221, 0.65)";
        ctx.font = "9px 'Noto Sans Mono', monospace";
        ctx.fillText(blind ? "PDC 900m BLIND!" : "PDC 900m", ownPt.x + pdcR * 0.68, ownPt.y - pdcR * 0.68);
      }
      ctx.restore();
    }

    // Gravity planetoids
    for (const g of (this._snap.gravity_sources || [])) {
      const gp = toScreen(g.position_m || [0, 0, 0]);
      const gr = Math.max(6, Number(g.radius_m || 200) * pxPerM);
      ctx.fillStyle = "rgba(179, 161, 222, 0.22)";
      ctx.strokeStyle = "#b3a1de";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.arc(gp.x, gp.y, gr, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#b3a1de";
      ctx.font = "10px 'Noto Sans Mono', monospace";
      ctx.fillText(String(g.id || "BODY").toUpperCase(), gp.x + gr + 4, gp.y + 3);
    }

    // Own-ship velocity vector & authoritative STOP PT braking marker
    const ng = this._snap.nav_guidance || {};
    const vel = Array.isArray(this._snap.velocity_mps) ? this._snap.velocity_mps : [0, 0, 0];
    const spd = Math.hypot(Number(vel[0]) || 0, Number(vel[1]) || 0, Number(vel[2]) || 0);
    if (spd >= 0.5 && !tactical) {
      const tip = toScreen([
        Number(sp[0]) + Number(vel[0]) * 20,
        Number(sp[1]) + Number(vel[1]) * 20,
        Number(sp[2]) + Number(vel[2]) * 20,
      ]);
      ctx.strokeStyle = "#7ce8ff";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(ownPt.x, ownPt.y);
      ctx.lineTo(tip.x, tip.y);
      ctx.stroke();
    }
    if (Array.isArray(ng.stop_point_m) && ng.stop_point_m.length === 3) {
      const stp = toScreen(ng.stop_point_m);
      ctx.save();
      ctx.setLineDash([4, 3]);
      ctx.strokeStyle = ng.brake_state === "OVERSHOOT" ? "#ff3b30" : "#ffb275";
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.moveTo(ownPt.x, ownPt.y);
      ctx.lineTo(stp.x, stp.y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.arc(stp.x, stp.y, 5, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = ng.brake_state === "OVERSHOOT" ? "#fd826b" : "#ffb275";
      ctx.font = "bold 9px 'Noto Sans Mono', monospace";
      drawLabel("STOP PT", stp.x + 8, stp.y - 4);
      ctx.restore();
    }

    // Beacon / Berth marker
    if (Array.isArray(this._snap.beacon_position_m) && !tactical) {
      const bp = toScreen(this._snap.beacon_position_m);
      ctx.strokeStyle = "#ffb275";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(bp.x - 5, bp.y - 5, 10, 10);
      ctx.fillStyle = "#ffb275";
      ctx.font = "10px 'Noto Sans Mono', monospace";
      const bLy = placeLabelY(bp.x + 9, bp.y + 4);
      ctx.fillText(contactLabel(this._snap.beacon_id || "BEACON"), bp.x + 9, bLy);
      this._hitTargets.push({ id: String(this._snap.beacon_id || "beacon"), x: bp.x, y: bp.y, hostile: false });
    }

    // Tracks: full, coarse, occluded, BEARING_ONLY rays, 3D Z-elevation badges, and CPA double-diamonds
    const cpaById = {};
    for (const c of (ng.cpa_threats || [])) {
      if (c?.id) cpaById[c.id] = c;
    }
    const tracks = this._snap.tracks || {};
    const fcObj = this._snap.fire_control && typeof this._snap.fire_control === "object" ? this._snap.fire_control : null;
    const fcTid = fcObj ? String(fcObj.target_id || "") : "";
    const fcState = fcObj ? String(fcObj.state || "IDLE").toUpperCase() : "IDLE";
    const fcProg = fcObj ? Math.max(0, Math.min(1, Number(fcObj.progress || 0))) : 0;
    for (const [tid, tr] of Object.entries(tracks)) {
      if (tr.lost) continue;
      const hostile = Boolean(tr.hostile);
      const col = hostile ? "#fd826b" : "#62f5a8";
      const dispName = contactLabel(tid);
      if (tr.bearing_only && Array.isArray(tr.bearing_unit)) {
        const bx = Number(tr.bearing_unit[0]) || 1;
        const by = Number(tr.bearing_unit[1]) || 0;
        const ex = ownPt.x + bx * radPx * 0.92;
        const ey = ownPt.y - by * radPx * 0.92;
        ctx.save();
        ctx.setLineDash([5, 4]);
        ctx.strokeStyle = hostile ? "#ffb275" : "#7ce8ff";
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(ownPt.x, ownPt.y);
        ctx.lineTo(ex, ey);
        ctx.stroke();
        ctx.restore();
        ctx.fillStyle = "#ffb275";
        ctx.font = "10px 'Noto Sans Mono', monospace";
        ctx.fillText(`${dispName} [BRG]`, ex - 22, ey - 5);
        this._hitTargets.push({ id: tid, x: ex, y: ey, hostile });
        continue;
      }
      if (!Array.isArray(tr.position_m)) continue;
      const tp = toScreen(tr.position_m);
      const sel = tid === this._selectedId;
      const cpa = cpaById[tid];
      const isCoarse = String(tr.lock_quality || "").toUpperCase() === "COARSE";
      const dz = Math.round(Number(tr.position_m[2] || 0) - Number(sp[2] || 0));
      const zTag = Math.abs(dz) >= 15 ? (dz > 0 ? ` △+${dz}m` : ` ▽${dz}m`) : "";

      if (cpa) {
        ctx.strokeStyle = cpa.risk === "CRITICAL" ? "#ff3b30" : "#ffb275";
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.moveTo(tp.x, tp.y - 11); ctx.lineTo(tp.x + 11, tp.y);
        ctx.lineTo(tp.x, tp.y + 11); ctx.lineTo(tp.x - 11, tp.y);
        ctx.closePath();
        ctx.stroke();
      }
      if (isCoarse) {
        ctx.save();
        ctx.setLineDash([3, 3]);
        ctx.strokeStyle = "#ffb275";
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.arc(tp.x, tp.y, 13, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }
      if (sel) {
        ctx.strokeStyle = "#f2ecdf";
        ctx.lineWidth = 1.8;
        const br = 12, leg = 4.5;
        for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
          ctx.beginPath();
          ctx.moveTo(tp.x + sx * br, tp.y + sy * br);
          ctx.lineTo(tp.x + sx * (br - leg), tp.y + sy * br);
          ctx.moveTo(tp.x + sx * br, tp.y + sy * br);
          ctx.lineTo(tp.x + sx * br, tp.y + sy * (br - leg));
          ctx.stroke();
        }
      }
      if (tid === fcTid && fcState !== "IDLE") {
        ctx.save();
        if (fcState === "ACQUIRING") {
          ctx.strokeStyle = "rgba(255, 178, 117, 0.32)";
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.arc(tp.x, tp.y, 16, 0, Math.PI * 2);
          ctx.stroke();
          ctx.strokeStyle = "#ffb275";
          ctx.lineWidth = 2.4;
          ctx.beginPath();
          ctx.arc(tp.x, tp.y, 16, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * Math.max(0.06, fcProg));
          ctx.stroke();
        } else if (fcState === "LOCKED") {
          ctx.strokeStyle = "#62f5a8";
          ctx.lineWidth = 2.0;
          ctx.beginPath();
          ctx.arc(tp.x, tp.y, 15, 0, Math.PI * 2);
          ctx.stroke();
          ctx.beginPath();
          ctx.moveTo(tp.x, tp.y - 20); ctx.lineTo(tp.x + 20, tp.y);
          ctx.lineTo(tp.x, tp.y + 20); ctx.lineTo(tp.x - 20, tp.y);
          ctx.closePath();
          ctx.stroke();
        } else if (fcState === "BROKEN") {
          ctx.setLineDash([4, 3]);
          ctx.strokeStyle = "#ff3b30";
          ctx.lineWidth = 2.0;
          ctx.beginPath();
          ctx.arc(tp.x, tp.y, 17, 0, Math.PI * 2);
          ctx.stroke();
        }
        ctx.restore();
      }
      ctx.strokeStyle = sel ? "#f2ecdf" : col;
      ctx.lineWidth = sel ? 2.2 : 1.6;
      ctx.beginPath();
      ctx.moveTo(tp.x, tp.y - 7);
      ctx.lineTo(tp.x + 7, tp.y);
      ctx.lineTo(tp.x, tp.y + 7);
      ctx.lineTo(tp.x - 7, tp.y);
      ctx.closePath();
      ctx.stroke();
      const selPfx = sel ? "▶ " : "";
      const stateTag = tr.occluded ? " [OCC]" : (isCoarse ? " [COARSE]" : "");
      const baseTag = `${selPfx}${dispName} ${Math.round(Number(tr.range_m || 0))}m${stateTag}`;
      const tag = `${baseTag}${zTag}${cpa ? ` ◈CPA:${Math.round(cpa.cpa_m)}m` : ""}`;
      ctx.fillStyle = cpa?.risk === "CRITICAL" ? "#ff3b30" : (sel ? "#f2ecdf" : col);
      ctx.font = "bold 10px 'Noto Sans Mono', monospace";
      drawLabel(tag, tp.x + 15, tp.y + 3);
      this._hitTargets.push({ id: tid, x: tp.x, y: tp.y, hostile });
    }

    // Sprint 75: Incoming hostile threats (crimson chevrons + approach lines) & outbound friendly salvos (amber)
    for (let ti = 0; ti < threats.length; ti++) {
      const th = threats[ti];
      if (!Array.isArray(th?.position_m) || th.position_m.length !== 3) continue;
      const thp = toScreen(th.position_m);
      const isPrio = Boolean(th.priority);
      ctx.save();
      ctx.setLineDash([3, 3]);
      ctx.strokeStyle = isPrio ? "rgba(255, 59, 48, 0.85)" : "rgba(253, 130, 107, 0.55)";
      ctx.lineWidth = isPrio ? 1.6 : 1.1;
      ctx.beginPath();
      ctx.moveTo(thp.x, thp.y);
      ctx.lineTo(ownPt.x, ownPt.y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = isPrio ? "#ff3b30" : "#fd826b";
      ctx.strokeStyle = "#fff1b9";
      ctx.lineWidth = 1.1;
      ctx.beginPath();
      ctx.moveTo(thp.x, thp.y - 6); ctx.lineTo(thp.x + 6, thp.y);
      ctx.lineTo(thp.x, thp.y + 6); ctx.lineTo(thp.x - 6, thp.y);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      if (ti < 2) {
        const kTag = String(th.kind || "TRP").toUpperCase().slice(0, 3);
        const ttiTag = th.tti_s != null ? `T-${Number(th.tti_s).toFixed(1)}s` : `${Math.round(Number(th.range_m || 0))}m`;
        ctx.fillStyle = isPrio ? "#ff3b30" : "#fd826b";
        ctx.font = "bold 9.5px 'Noto Sans Mono', monospace";
        drawLabel(`${isPrio ? "★ " : "⚠ "}${kTag} ${ttiTag}`, thp.x + 9, thp.y - 3);
      }
      ctx.restore();
    }
    const allSalvos = Array.isArray(this._snap.salvos) ? this._snap.salvos : [];
    for (let si = threats.length; si < allSalvos.length; si++) {
      const spArr = allSalvos[si];
      if (!Array.isArray(spArr) || spArr.length !== 3) continue;
      const op = toScreen(spArr);
      ctx.fillStyle = "#ffb275";
      ctx.beginPath();
      ctx.moveTo(op.x, op.y - 4.5); ctx.lineTo(op.x + 4.5, op.y);
      ctx.lineTo(op.x, op.y + 4.5); ctx.lineTo(op.x - 4.5, op.y);
      ctx.closePath();
      ctx.fill();
    }

    // Shared Multi-Crew CIC Tactical Pins (ADR-055)
    const pinColors = { THREAT: "#fd826b", WAYPOINT: "#7ce8ff", BRAKE: "#ffb275", RENDEZVOUS: "#62f5a8" };
    for (const pin of (this._snap.cic_pins || [])) {
      if (!Array.isArray(pin?.position_m) || pin.position_m.length !== 3) continue;
      const pp = toScreen(pin.position_m);
      const pcol = pinColors[String(pin.kind || "WAYPOINT").toUpperCase()] || "#7ce8ff";
      ctx.save();
      ctx.fillStyle = pcol;
      ctx.strokeStyle = "#f2ecdf";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(pp.x, pp.y - 8);
      ctx.lineTo(pp.x + 6, pp.y - 2);
      ctx.lineTo(pp.x, pp.y + 8);
      ctx.lineTo(pp.x - 6, pp.y - 2);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.font = "bold 9.5px 'Noto Sans Mono', monospace";
      drawLabel(`[${String(pin.label || pin.id).toUpperCase()} · ${String(pin.seat || "CIC").toUpperCase()}]`, pp.x + 9, pp.y - 4);
      ctx.restore();
      this._hitTargets.push({ id: String(pin.id || ""), x: pp.x, y: pp.y, kind: "pin" });
    }

    // Own ship chevron
    const hdgRad = (Number(this._snap.heading_deg || 0) * Math.PI) / 180;
    ctx.save();
    ctx.translate(ownPt.x, ownPt.y);
    ctx.rotate(hdgRad);
    const style = tactical ? getComputedStyle(this) : null;
    const headingColor = style?.getPropertyValue("--accent-amber").trim() || "#7ce8ff";
    ctx.fillStyle = headingColor;
    ctx.beginPath();
    ctx.moveTo(9, 0);
    ctx.lineTo(-6, -5);
    ctx.lineTo(-3, 0);
    ctx.lineTo(-6, 5);
    ctx.closePath();
    ctx.fill();
    if (tactical && Number.isFinite(this._snap.heading_deg)) {
      ctx.strokeStyle = headingColor;
      ctx.lineWidth = 1.75;
      ctx.beginPath();
      ctx.moveTo(8, 0);
      ctx.lineTo(23, 0);
      ctx.stroke();
    }
    ctx.restore();

    if (tactical && spd >= 0.5 && Math.hypot(vel[0], vel[1]) >= 0.05) {
      const angle = Math.atan2(-vel[1], vel[0]);
      ctx.save();
      ctx.translate(ownPt.x, ownPt.y);
      ctx.rotate(angle);
      ctx.strokeStyle = style.getPropertyValue("--accent-teal").trim() || "#7ce8ff";
      ctx.lineWidth = 2;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(14, 0);
      ctx.lineTo(48, 0);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.moveTo(41, -4);
      ctx.lineTo(48, 0);
      ctx.lineTo(41, 4);
      ctx.stroke();
      ctx.restore();
    }

    // Scale & Frame legend
    ctx.fillStyle = "#9aa8c0";
    ctx.font = "10px 'Noto Sans Mono', monospace";
    const km = this._scaleM >= 1000 ? `${(this._scaleM / 1000).toFixed(1)} km` : `${Math.round(this._scaleM)} m`;
    const pinCount = Array.isArray(this._snap.cic_pins) ? this._snap.cic_pins.length : 0;
    const selectedTrack = this._snap.tracks?.[this._selectedId];
    const relativeFocus = selectedTrack && !selectedTrack.lost && !selectedTrack.bearing_only &&
      !selectedTrack.occluded && Array.isArray(selectedTrack.position_m);
    const frame = this._frameMode === "TGT-REL" && tactical && !relativeFocus ? "SHIP-REL (reference unavailable)" : this._frameMode;
    const legend = tactical ? `${frame} · ${km}` :
      `${frame} · RING ${km} · ${String(this._snap.sensor_mode || "PASSIVE")} · PINS ${pinCount}/6 · SHIFT+CLICK PIN`;
    ctx.fillText(legend, 10, h - 10);
  }
}

customElements.define("expanse-guarded-switch", ExpanseGuardedSwitch);
customElements.define("expanse-sparkline", ExpanseSparkline);
customElements.define("expanse-deck-cutaway", ExpanseDeckCutaway);
customElements.define("expanse-navball", ExpanseNavball);
customElements.define("expanse-braking-bar", ExpanseBrakingBar);
customElements.define("expanse-radar-plot", ExpanseRadarPlot);
