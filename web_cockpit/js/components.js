// Reusable Expanse Glass Web Components (ADR-048 / ADR-049)
// Open Shadow DOM, inherited CSS custom properties, semantic native controls, zero innerHTML sinks.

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

/** 4. Live Attitude Navball (<expanse-navball>) */
class ExpanseNavball extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = `
      :host { display: block; }
      canvas { display: block; inline-size: 100%; max-inline-size: 240px; aspect-ratio: 1; margin-inline: auto; }
    `;
    this._canvas = document.createElement("canvas");
    this._canvas.width = 240;
    this._canvas.height = 240;
    this.shadowRoot.append(style, this._canvas);
    this.updateAttitude(0, 0, 0);
  }

  updateAttitude(hdgDeg = 0, pitDeg = 0, rolDeg = 0) {
    const ctx = this._canvas.getContext("2d");
    const w = this._canvas.width, h = this._canvas.height;
    const cx = w / 2, cy = h / 2, r = 98;
    ctx.clearRect(0, 0, w, h);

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
      let diff = ((hdeg - hdgDeg + 540) % 360) - 180;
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
    ctx.restore();

    // Outer bezel ring & nose crosshair
    ctx.strokeStyle = "#5fd4e8";
    ctx.lineWidth = 2;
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

    ctx.fillStyle = "#7ce8ff";
    ctx.font = "bold 11px 'Noto Sans Mono', monospace";
    ctx.textAlign = "center";
    ctx.fillText(`HDG ${String(Math.round(((hdgDeg % 360) + 360) % 360)).padStart(3, "0")}°  P${pitDeg >= 0 ? "+" : ""}${Math.round(pitDeg)}°  R${Math.round(rolDeg)}°`, cx, h - 6);
  }
}

/** 5. Interactive Zoom/Pan Tactical Radar Plot (<expanse-radar-plot>) */
class ExpanseRadarPlot extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._scaleM = 12000;
    this._panX = 0;
    this._panY = 0;
    this._dragging = false;
    this._lastPt = null;
    this._snap = {};
    this._selectedId = "";
    this._hitTargets = [];

    const style = document.createElement("style");
    style.textContent = `
      :host { display: block; }
      .wrap { position: relative; }
      canvas { display: block; inline-size: 100%; block-size: 320px; background: #030711; border: 1px solid var(--border-muted, #293854); cursor: crosshair; }
      .controls { position: absolute; inset-block-start: 8px; inset-inline-end: 8px; display: flex; gap: 4px; }
      button { font: bold 10px var(--font-mono, monospace); background: rgba(10, 18, 34, 0.9); color: var(--accent-teal, #7ce8ff); border: 1px solid var(--border-muted, #293854); padding: 3px 7px; cursor: pointer; }
    `;
    const wrap = document.createElement("div");
    wrap.className = "wrap";
    this._canvas = document.createElement("canvas");
    this._canvas.width = 620;
    this._canvas.height = 320;
    const ctrls = document.createElement("div");
    ctrls.className = "controls";
    const mkBtn = (txt, fn) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = txt;
      b.addEventListener("click", fn);
      return b;
    };
    ctrls.append(
      mkBtn("+", () => { this._scaleM = Math.max(500, this._scaleM * 0.65); this.render(); }),
      mkBtn("−", () => { this._scaleM = Math.min(250000, this._scaleM * 1.5); this.render(); }),
      mkBtn("CTR", () => { this._panX = 0; this._panY = 0; this.render(); })
    );
    wrap.append(this._canvas, ctrls);
    this.shadowRoot.append(style, wrap);

    this._canvas.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      this._scaleM = Math.max(400, Math.min(250000, this._scaleM * (ev.deltaY > 0 ? 1.18 : 0.84)));
      this.render();
    }, { passive: false });

    this._canvas.addEventListener("pointerdown", (ev) => {
      const rect = this._canvas.getBoundingClientRect();
      const sx = (ev.clientX - rect.left) * (this._canvas.width / rect.width);
      const sy = (ev.clientY - rect.top) * (this._canvas.height / rect.height);
      for (const ht of this._hitTargets) {
        if (Math.hypot(sx - ht.x, sy - ht.y) <= 14) {
          this._selectedId = ht.id;
          this.dispatchEvent(new CustomEvent("target-select", { detail: { id: ht.id }, bubbles: true, composed: true }));
          this.render();
          return;
        }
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
  }

  updateSnapshot(snap, selectedId = "") {
    this._snap = snap || {};
    if (selectedId) this._selectedId = selectedId;
    this.render();
  }

  render() {
    const rect = this._canvas.getBoundingClientRect();
    const wantW = Math.max(320, Math.round(rect.width || 620));
    const wantH = Math.max(260, Math.round(rect.height || 320));
    if (this._canvas.width !== wantW || this._canvas.height !== wantH) {
      this._canvas.width = wantW;
      this._canvas.height = wantH;
    }
    const ctx = this._canvas.getContext("2d");
    const w = this._canvas.width, h = this._canvas.height;
    const cx = w / 2 + this._panX, cy = h / 2 + this._panY;
    const radPx = Math.min(w, h) * 0.43;
    const pxPerM = radPx / this._scaleM;
    this._hitTargets = [];
    const placedLabels = [];
    const placeLabelY = (x, y) => {
      let ly = y;
      for (let attempt = 0; attempt < 5; attempt++) {
        if (!placedLabels.some((p) => Math.abs(p.x - x) < 95 && Math.abs(p.y - ly) < 12)) break;
        ly += 12;
      }
      placedLabels.push({ x, y: ly });
      return ly;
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
    const toScreen = (pos) => ({
      x: cx + (Number(pos[0]) - Number(sp[0])) * pxPerM,
      y: cy - (Number(pos[1]) - Number(sp[1])) * pxPerM,
    });

    // Active LIDAR PING pulse ring
    const pingTicks = Number(this._snap.sensor_ping_ticks || 0);
    if (pingTicks > 0) {
      const frac = 1 - Math.min(1, pingTicks / 90);
      ctx.strokeStyle = `rgba(124, 232, 255, ${(1 - frac * 0.7).toFixed(2)})`;
      ctx.lineWidth = 2.2;
      ctx.beginPath();
      ctx.arc(cx, cy, Math.max(12, radPx * frac), 0, Math.PI * 2);
      ctx.stroke();
    }

    // Gravity planetoids & occlusion shadow wedges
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

    // Beacon / Berth marker
    if (Array.isArray(this._snap.beacon_position_m)) {
      const bp = toScreen(this._snap.beacon_position_m);
      ctx.strokeStyle = "#ffb275";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(bp.x - 5, bp.y - 5, 10, 10);
      ctx.fillStyle = "#ffb275";
      ctx.font = "10px 'Noto Sans Mono', monospace";
      ctx.fillText(String(this._snap.beacon_id || "BEACON").toUpperCase(), bp.x + 8, bp.y + 4);
      this._hitTargets.push({ id: String(this._snap.beacon_id || "beacon"), x: bp.x, y: bp.y });
    }

    // Tracks: full, coarse, occluded, and BEARING_ONLY rays
    const tracks = this._snap.tracks || {};
    for (const [tid, tr] of Object.entries(tracks)) {
      if (tr.lost) continue;
      const hostile = Boolean(tr.hostile);
      const col = hostile ? "#fd826b" : "#62f5a8";
      if (tr.bearing_only && Array.isArray(tr.bearing_unit)) {
        const bx = Number(tr.bearing_unit[0]) || 1;
        const by = Number(tr.bearing_unit[1]) || 0;
        const ex = cx + bx * radPx * 0.96;
        const ey = cy - by * radPx * 0.96;
        ctx.save();
        ctx.setLineDash([5, 4]);
        ctx.strokeStyle = hostile ? "#ffb275" : "#7ce8ff";
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.lineTo(ex, ey);
        ctx.stroke();
        ctx.restore();
        ctx.fillStyle = "#ffb275";
        ctx.font = "10px 'Noto Sans Mono', monospace";
        ctx.fillText(`${tid} [BRG]`, ex - 22, ey - 5);
        this._hitTargets.push({ id: tid, x: ex, y: ey });
        continue;
      }
      if (!Array.isArray(tr.position_m)) continue;
      const tp = toScreen(tr.position_m);
      const sel = tid === this._selectedId;
      ctx.strokeStyle = sel ? "#ffb275" : col;
      ctx.lineWidth = sel ? 2.4 : 1.6;
      ctx.beginPath();
      ctx.moveTo(tp.x, tp.y - 7);
      ctx.lineTo(tp.x + 7, tp.y);
      ctx.lineTo(tp.x, tp.y + 7);
      ctx.lineTo(tp.x - 7, tp.y);
      ctx.closePath();
      ctx.stroke();
      const tag = tr.occluded ? `${tid} [OCC]` : `${tid} ${Math.round(Number(tr.range_m || 0))}m`;
      ctx.fillStyle = sel ? "#ffb275" : col;
      ctx.font = "bold 10px 'Noto Sans Mono', monospace";
      const ly = placeLabelY(tp.x + 10, tp.y + 3);
      ctx.fillText(tag, tp.x + 10, ly);
      this._hitTargets.push({ id: tid, x: tp.x, y: tp.y });
    }

    // Own ship chevron at center
    const hdgRad = (Number(this._snap.heading_deg || 0) * Math.PI) / 180;
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(hdgRad);
    ctx.fillStyle = "#7ce8ff";
    ctx.beginPath();
    ctx.moveTo(9, 0);
    ctx.lineTo(-6, -5);
    ctx.lineTo(-3, 0);
    ctx.lineTo(-6, 5);
    ctx.closePath();
    ctx.fill();
    ctx.restore();

    // Scale legend
    ctx.fillStyle = "#9aa8c0";
    ctx.font = "10px 'Noto Sans Mono', monospace";
    const km = this._scaleM >= 1000 ? `${(this._scaleM / 1000).toFixed(1)} km` : `${Math.round(this._scaleM)} m`;
    ctx.fillText(`SCALE RING: ${km}  |  MODE: ${String(this._snap.sensor_mode || "PASSIVE")}`, 10, h - 10);
  }
}

customElements.define("expanse-guarded-switch", ExpanseGuardedSwitch);
customElements.define("expanse-sparkline", ExpanseSparkline);
customElements.define("expanse-deck-cutaway", ExpanseDeckCutaway);
customElements.define("expanse-navball", ExpanseNavball);
customElements.define("expanse-radar-plot", ExpanseRadarPlot);
