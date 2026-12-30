// Spaceship Sim V3 — Story, Radio Hail & Campaign Graph Editor (/creator Tab 03, CS-03 · ADR-098)
// Zero-build ES module for SVG hail/campaign DAG authoring, interactive IFF bluff walkthrough simulation & overlay persistence.
import { setSafeMarkup } from "../safe_dom.js";

const $ = (id) => document.getElementById(id);
const SVG_NS = "http://www.w3.org/2000/svg";

let storyDoc = null;
let baseScenarioId = "encounter_01";
let selectedHailIdx = 0;
let selectedBoxIdx = 0;

let campaignDoc = null;
let selectedCampNodeIdx = 0;

let activeSTab = "hails";
let graphMode = "hails"; // "hails" | "campaign"
let simSteps = [];
let storyDagEdges = [];
let campDagEdges = [];
let validateTimer = null;
let initializedOnce = false;
let encounterCatalogue = null;
let encounterPath = [];
let encounterRequest = 0;

function bridge() {
  return window.__ssv3CreatorBridge;
}

function setStoryToast(msg, isError = false) {
  const el = $("storyStatusToast");
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", Boolean(isError));
}

function svgEl(tag, attrs = {}, text = null) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    node.setAttribute(k, String(v));
  }
  if (text !== null) node.textContent = String(text);
  return node;
}

function ensureStoryDoc(doc) {
  const d = doc && typeof doc === "object" ? JSON.parse(JSON.stringify(doc)) : {};
  if (!d.mission_id) d.mission_id = "custom_story_mission_01";
  if (typeof d.briefing !== "string") d.briefing = "";
  if (!Array.isArray(d.hails)) d.hails = [];
  if (!Array.isArray(d.black_boxes)) d.black_boxes = [];
  if (!d.initial_reputation || typeof d.initial_reputation !== "object") {
    d.initial_reputation = { tycho_union: 0, ceres_combine: 0, pallas_syndicate: 0, coalition_navy: 0 };
  }
  if (!d.initial_flags || typeof d.initial_flags !== "object") {
    d.initial_flags = {};
  }
  return d;
}

function ensureCampaignDoc(doc) {
  const d = doc && typeof doc === "object" ? JSON.parse(JSON.stringify(doc)) : {};
  delete d.is_stock;
  delete d.campaign_metrics;
  if (!d.campaign_id) d.campaign_id = "custom_belt_arc_01";
  if (!d.title) d.title = "Custom Belt Campaign";
  if (typeof d.subtitle !== "string") d.subtitle = "";
  if (typeof d.starting_credits !== "number") d.starting_credits = 600;
  if (!Array.isArray(d.missions)) d.missions = [];
  if (!Array.isArray(d.endings)) d.endings = [];
  if (!d.entry_node_id && d.missions[0]) d.entry_node_id = d.missions[0].node_id;
  return d;
}

function switchSTab(tab) {
  activeSTab = tab;
  const map = {
    hails: ["storySubBtnHails", "storyPaneHails"],
    boxes: ["storySubBtnBoxes", "storyPaneBoxes"],
    sim: ["storySubBtnSim", "storyPaneSim"],
    campaign: ["storySubBtnCampaign", "storyPaneCampaign"],
    encounters: ["storySubBtnEncounters", "storyPaneEncounters"],
  };
  for (const [key, [btnId, paneId]] of Object.entries(map)) {
    const active = key === tab;
    const btn = $(btnId);
    const pane = $(paneId);
    if (btn) {
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
      if (active && typeof btn.scrollIntoView === "function") {
        btn.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    }
    if (pane) pane.classList.toggle("hidden", !active);
  }
  $("storyGraphSvg").parentElement.classList.toggle("hidden", tab === "encounters");
  if (tab === "encounters") {
    loadEncounterCatalogue();
  } else if (tab === "campaign") {
    setGraphMode("campaign");
  } else if (tab === "hails" || tab === "boxes") {
    setGraphMode("hails");
  } else if (tab === "sim") {
    runDialogueWalkthrough();
  }
}

function setGraphMode(mode) {
  graphMode = mode === "campaign" ? "campaign" : "hails";
  $("storyGraphModeHailsBtn")?.classList.toggle("teal", graphMode === "hails");
  $("storyGraphModeCampBtn")?.classList.toggle("teal", graphMode === "campaign");
  drawStoryGraphSvg();
}

function populateStoryCatalogueDropdowns(cat) {
  if (!cat) return;

  // 1. Scenarios selector (for loading story from scenario & picking scenario per campaign node)
  const scMap = cat.scenarios || {};
  const scKeys = Object.keys(scMap).sort((a, b) => {
    const na = Boolean(scMap[a]?.has_narrative);
    const nb = Boolean(scMap[b]?.has_narrative);
    if (na !== nb) return na ? -1 : 1;
    const sa = Boolean(scMap[a]?.is_stock);
    const sb = Boolean(scMap[b]?.is_stock);
    if (sa !== sb) return sa ? 1 : -1;
    return a.localeCompare(b);
  });

  const sSel = $("storyScenarioSelect");
  if (sSel) {
    const prev = sSel.value;
    sSel.replaceChildren();
    for (const sid of scKeys) {
      const m = scMap[sid];
      const opt = document.createElement("option");
      opt.value = sid;
      const tag = m.has_narrative ? (m.is_stock ? "STORY·STOCK" : "STORY·CUSTOM") : (m.is_stock ? "STOCK" : "CUSTOM");
      opt.textContent = `[${tag}] ${m.title} (${sid})`;
      sSel.appendChild(opt);
    }
    if (prev && scKeys.includes(prev)) sSel.value = prev;
    else if (scKeys.includes("campaign_m04")) sSel.value = "campaign_m04";
  }

  const cScenSel = $("campNodeScenario");
  if (cScenSel) {
    const prev = cScenSel.value;
    cScenSel.replaceChildren();
    const allKeys = Object.keys(scMap).sort((a, b) => {
      const sa = Boolean(scMap[a]?.is_stock);
      const sb = Boolean(scMap[b]?.is_stock);
      if (sa !== sb) return sa ? 1 : -1;
      return a.localeCompare(b);
    });
    for (const sid of allKeys) {
      const m = scMap[sid];
      const opt = document.createElement("option");
      opt.value = sid;
      opt.textContent = `[${m.is_stock ? "STOCK" : "CUSTOM"}] ${m.title} (${sid})`;
      cScenSel.appendChild(opt);
    }
    if (prev && allKeys.includes(prev)) cScenSel.value = prev;
  }

  // 2. Hulls selector for campaign node default_hull (includes CS-01 custom hulls!)
  const hullMap = cat.hulls || {};
  const hullKeys = Object.keys(hullMap).sort((a, b) => {
    const sa = Boolean(hullMap[a]?.is_stock);
    const sb = Boolean(hullMap[b]?.is_stock);
    if (sa !== sb) return sa ? 1 : -1;
    return a.localeCompare(b);
  });
  const cHullSel = $("campNodeHull");
  if (cHullSel) {
    const prev = cHullSel.value;
    cHullSel.replaceChildren();
    for (const hid of hullKeys) {
      const h = hullMap[hid];
      const opt = document.createElement("option");
      opt.value = hid;
      opt.textContent = `[${h.is_stock ? "STOCK" : "CUSTOM"}] ${h.title || hid} (${hid})`;
      cHullSel.appendChild(opt);
    }
    if (prev && hullKeys.includes(prev)) cHullSel.value = prev;
  }

  // 3. Campaigns template selector & custom campaigns overlay list
  const campMap = cat.campaigns || {};
  const campKeys = Object.keys(campMap).sort((a, b) => {
    const sa = Boolean(campMap[a]?.is_stock);
    const sb = Boolean(campMap[b]?.is_stock);
    if (sa !== sb) return sa ? 1 : -1;
    return a.localeCompare(b);
  });
  const ctSel = $("campTemplateSelect");
  if (ctSel) {
    const prev = ctSel.value;
    ctSel.replaceChildren();
    for (const cid of campKeys) {
      const c = campMap[cid];
      const opt = document.createElement("option");
      opt.value = cid;
      opt.textContent = `[${c.is_stock ? "STOCK" : "CUSTOM"}] ${c.title} (${c.mission_count} missions · ${cid})`;
      ctSel.appendChild(opt);
    }
    if (prev && campKeys.includes(prev)) ctSel.value = prev;
    else if (campKeys.includes("iron_in_the_dust")) ctSel.value = "iron_in_the_dust";
  }

  const invBox = $("customCampaignInventoryList");
  if (invBox) {
    invBox.replaceChildren();
    const customs = campKeys.filter((k) => !campMap[k]?.is_stock);
    if (customs.length === 0) {
      const empty = document.createElement("div");
      empty.className = "inv-item";
      empty.style.color = "var(--muted)";
      empty.textContent = "No custom campaigns saved yet — author an Act graph & click SAVE CAMPAIGN TO OVERLAY.";
      invBox.appendChild(empty);
    } else {
      for (const cid of customs) {
        const meta = campMap[cid];
        const row = document.createElement("div");
        row.className = "inv-item";
        const span = document.createElement("span");
        span.textContent = `${meta.title} (${meta.mission_count} missions · ${cid})`;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn teal";
        btn.style.padding = "3px 8px";
        btn.style.fontSize = "10px";
        btn.textContent = "EDIT";
        btn.addEventListener("click", () => loadCampaignById(cid, false));
        row.appendChild(span);
        row.appendChild(btn);
        invBox.appendChild(row);
      }
    }
  }

  if (campaignDoc) loadSelectedCampNodeFields();
}

// --- Pure-SVG Node-and-Wire Graph Visualizer ---
function drawStoryGraphSvg() {
  const svg = $("storyGraphSvg");
  if (!svg) return;
  svg.replaceChildren();

  if (graphMode === "campaign") {
    drawCampaignDagSvg(svg);
  } else {
    drawHailsDagSvg(svg);
  }
}

function summarizeTriggerLabel(trig) {
  if (!trig || typeof trig !== "object") return "immediate";
  const parts = [];
  if (trig.tick_gte !== undefined) parts.push(`T>=${trig.tick_gte}`);
  if (trig.sensor_ping) parts.push("PING");
  if (trig.breach_detected) parts.push("BREACH");
  if (trig.range_lte) parts.push(`R<=${trig.range_lte.m}m`);
  if (trig.target_subsystem_disabled) parts.push(`SUB:${trig.target_subsystem_disabled.target_id}`);
  if (trig.hard_latched) parts.push(`DOCK:${trig.hard_latched}`);
  if (trig.iff_mode) parts.push(`IFF:${trig.iff_mode}`);
  if (trig.tether_attached) parts.push(`TOW:${trig.tether_attached}`);
  if (trig.black_box_recovered) parts.push(`BOX:${trig.black_box_recovered}`);
  if (trig.flag_set) {
    const fk = typeof trig.flag_set === "string" ? trig.flag_set : Object.keys(trig.flag_set)[0];
    if (fk) parts.push(`FLAG:${fk}`);
  }
  if (trig.after_hail) {
    const ah = typeof trig.after_hail === "string" ? trig.after_hail : trig.after_hail.hail_id;
    parts.push(`AFTER:${ah}`);
  }
  return parts.join(" · ") || "immediate";
}

function drawHailsDagSvg(svg) {
  const hails = storyDoc?.hails || [];
  const boxes = storyDoc?.black_boxes || [];

  // Compute column depth per hail from storyDagEdges
  const colById = {};
  hails.forEach((h) => { colById[h.id] = 0; });
  for (let pass = 0; pass < hails.length + 1; pass++) {
    for (const e of storyDagEdges) {
      if (colById[e.from] !== undefined && colById[e.to] !== undefined) {
        colById[e.to] = Math.max(colById[e.to], colById[e.from] + 1);
      }
    }
  }
  const cols = {};
  hails.forEach((h, idx) => {
    const c = colById[h.id] || 0;
    if (!cols[c]) cols[c] = [];
    cols[c].push({ hail: h, idx });
  });
  const colIndices = Object.keys(cols).map(Number).sort((a, b) => a - b);
  const maxRows = Math.max(1, ...colIndices.map((c) => cols[c].length));
  const boxRowExtra = boxes.length > 0 ? 58 : 0;
  const W = Math.max(760, (colIndices.length || 1) * 235 + 60);
  const H = Math.max(240, maxRows * 92 + 48 + boxRowExtra);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  // Background grid header
  svg.appendChild(svgEl("rect", { x: 0, y: 0, width: W, height: H, fill: "#030711" }));
  svg.appendChild(svgEl("text", {
    x: 14, y: 20, fill: "#5fd4e8", "font-family": "monospace", "font-size": 11, "font-weight": "700",
  }, `RADIO HAIL & TELEMETRY DIALOGUE DAG · ${hails.length} HAILS · ${boxes.length} BLACK BOXES (CLICK NODE TO EDIT)`));

  if (hails.length === 0) {
    svg.appendChild(svgEl("text", {
      x: 24, y: 110, fill: "#8b9bb4", "font-family": "monospace", "font-size": 12,
    }, "No radio hails in current story — click + ADD HAIL or pick a preset above."));
    return;
  }

  const posById = {};
  const NODE_W = 195;
  const NODE_H = 68;
  for (const c of colIndices) {
    const items = cols[c];
    items.forEach(({ hail, idx }, rIdx) => {
      const x = 24 + c * 230;
      const y = 38 + rIdx * 86;
      posById[hail.id] = { x, y, idx };
    });
  }

  // Draw directed wires first so nodes sit cleanly on top
  for (const e of storyDagEdges) {
    const src = posById[e.from];
    const dst = posById[e.to];
    if (!src || !dst) continue;
    const x1 = src.x + NODE_W;
    const y1 = src.y + NODE_H * 0.5;
    const x2 = dst.x;
    const y2 = dst.y + NODE_H * 0.5;
    const dx = Math.max(40, Math.abs(x2 - x1) * 0.5);
    const dPath = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
    const color = e.kind === "after_hail" ? "#5fd4e8" : "#ffb275";
    svg.appendChild(svgEl("path", {
      d: dPath,
      fill: "none",
      stroke: color,
      "stroke-width": 2,
      "stroke-dasharray": e.kind === "flag_set" ? "5,3" : "none",
    }));
    svg.appendChild(svgEl("circle", { cx: x2, cy: y2, r: 3.5, fill: color }));
    const midX = (x1 + x2) * 0.5;
    const midY = (y1 + y2) * 0.5 - 6;
    svg.appendChild(svgEl("text", {
      x: midX, y: midY, fill: color, "font-family": "monospace", "font-size": 9, "text-anchor": "middle",
    }, (e.label || "").slice(0, 22)));
  }

  // Draw Hail nodes
  hails.forEach((h, idx) => {
    const p = posById[h.id];
    if (!p) return;
    const isSel = idx === selectedHailIdx;
    const hasBluff = (h.choices || []).some((ch) => ch.effects && ch.effects.require_iff);
    const g = svgEl("g", { style: "cursor:pointer;" });
    g.addEventListener("click", () => {
      selectedHailIdx = idx;
      refreshHailSelector();
      loadSelectedHailFields();
      switchSTab("hails");
      drawStoryGraphSvg();
    });
    g.appendChild(svgEl("rect", {
      x: p.x,
      y: p.y,
      width: NODE_W,
      height: NODE_H,
      rx: 3,
      fill: isSel ? "#0f2238" : "#091322",
      stroke: isSel ? "#62f5a8" : (hasBluff ? "#ffb275" : "#2f4b6e"),
      "stroke-width": isSel ? 2 : 1.2,
    }));
    const headerTxt = `${h.sender || "UNKNOWN"}`.slice(0, 23);
    g.appendChild(svgEl("text", {
      x: p.x + 8, y: p.y + 16, fill: isSel ? "#62f5a8" : "#e8f0fa", "font-family": "monospace", "font-size": 10.5, "font-weight": "700",
    }, headerTxt));
    g.appendChild(svgEl("text", {
      x: p.x + 8, y: p.y + 31, fill: "#8fb3d9", "font-family": "monospace", "font-size": 9.5,
    }, `#${h.id}`.slice(0, 26)));
    g.appendChild(svgEl("text", {
      x: p.x + 8, y: p.y + 46, fill: "#5fd4e8", "font-family": "monospace", "font-size": 9,
    }, summarizeTriggerLabel(h.trigger).slice(0, 28)));
    const choiceSummary = `${(h.choices || []).length} choices${hasBluff ? " · IFF BLUFF" : ""}`;
    g.appendChild(svgEl("text", {
      x: p.x + 8, y: p.y + 60, fill: hasBluff ? "#ffb275" : "#9aa8c0", "font-family": "monospace", "font-size": 9,
    }, choiceSummary));
    svg.appendChild(g);
  });

  // Draw Black Boxes lane along bottom
  if (boxes.length > 0) {
    const by = H - 44;
    boxes.forEach((b, bIdx) => {
      const bx = 24 + bIdx * 210;
      const bg = svgEl("g", { style: "cursor:pointer;" });
      bg.addEventListener("click", () => {
        selectedBoxIdx = bIdx;
        refreshBoxSelector();
        loadSelectedBoxFields();
        switchSTab("boxes");
      });
      bg.appendChild(svgEl("rect", {
        x: bx, y: by, width: 195, height: 32, rx: 3, fill: "#161224", stroke: "#b794f4", "stroke-width": 1.2,
      }));
      bg.appendChild(svgEl("text", {
        x: bx + 8, y: by + 14, fill: "#e9d8fd", "font-family": "monospace", "font-size": 9.5, "font-weight": "700",
      }, `[BOX] ${(b.title || b.id).slice(0, 21)}`));
      bg.appendChild(svgEl("text", {
        x: bx + 8, y: by + 26, fill: "#b794f4", "font-family": "monospace", "font-size": 8.5,
      }, `${b.source_id ? "src:" + b.source_id : (b.berth_id ? "berth:" + b.berth_id : "comms unlock")}`.slice(0, 26)));
      svg.appendChild(bg);
    });
  }
}

function drawCampaignDagSvg(svg) {
  const missions = campaignDoc?.missions || [];
  const endings = campaignDoc?.endings || [];
  const actsMap = {};
  missions.forEach((m, idx) => {
    const a = Number(m.act || 1);
    if (!actsMap[a]) actsMap[a] = [];
    actsMap[a].push({ m, idx });
  });
  const actNums = Object.keys(actsMap).map(Number).sort((a, b) => a - b);
  const maxRows = Math.max(1, endings.length, ...actNums.map((a) => actsMap[a].length));
  const W = Math.max(760, (actNums.length + 1) * 215 + 40);
  const H = Math.max(245, maxRows * 78 + 56);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  svg.appendChild(svgEl("rect", { x: 0, y: 0, width: W, height: H, fill: "#030711" }));
  svg.appendChild(svgEl("text", {
    x: 14, y: 20, fill: "#ffb275", "font-family": "monospace", "font-size": 11, "font-weight": "700",
  }, `CAMPAIGN ACT & BRANCHING MISSION DAG · ${campaignDoc?.title || ""} (${missions.length} NODES · ${endings.length} ENDINGS)`));

  const NODE_W = 175;
  const NODE_H = 58;
  const posByNode = {};

  actNums.forEach((actNum, cIdx) => {
    const x = 20 + cIdx * 205;
    svg.appendChild(svgEl("text", {
      x, y: 38, fill: "#5fd4e8", "font-family": "monospace", "font-size": 9.5, "font-weight": "700",
    }, `ACT ${actNum}`));
    actsMap[actNum].forEach(({ m, idx }, rIdx) => {
      const y = 48 + rIdx * 72;
      posByNode[m.node_id] = { x, y, idx };
    });
  });

  const endX = 20 + actNums.length * 205;
  svg.appendChild(svgEl("text", {
    x: endX, y: 38, fill: "#62f5a8", "font-family": "monospace", "font-size": 9.5, "font-weight": "700",
  }, "ENDINGS"));

  // Draw edges between mission nodes
  for (const e of campDagEdges) {
    const src = posByNode[e.from];
    const dst = posByNode[e.to];
    if (!src) continue;
    const x1 = src.x + NODE_W;
    const y1 = src.y + NODE_H * 0.5;
    const x2 = dst ? dst.x : endX;
    const y2 = dst ? dst.y + NODE_H * 0.5 : 74;
    const dx = Math.max(32, Math.abs(x2 - x1) * 0.45);
    const isCond = e.kind === "conditional";
    const color = isCond ? "#ffb275" : "#5fd4e8";
    svg.appendChild(svgEl("path", {
      d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`,
      fill: "none",
      stroke: color,
      "stroke-width": isCond ? 2.1 : 1.5,
      "stroke-dasharray": isCond ? "none" : "4,3",
    }));
    svg.appendChild(svgEl("circle", { cx: x2, cy: y2, r: 3, fill: color }));
  }

  // Draw Mission nodes
  missions.forEach((m, idx) => {
    const p = posByNode[m.node_id];
    if (!p) return;
    const isSel = idx === selectedCampNodeIdx;
    const isEntry = campaignDoc?.entry_node_id === m.node_id;
    const g = svgEl("g", { style: "cursor:pointer;" });
    g.addEventListener("click", () => {
      selectedCampNodeIdx = idx;
      refreshCampaignNodeSelectors();
      loadSelectedCampNodeFields();
      switchSTab("campaign");
      drawStoryGraphSvg();
    });
    g.appendChild(svgEl("rect", {
      x: p.x,
      y: p.y,
      width: NODE_W,
      height: NODE_H,
      rx: 3,
      fill: isSel ? "#12263c" : "#091322",
      stroke: isSel ? "#62f5a8" : (isEntry ? "#5fd4e8" : "#314d6e"),
      "stroke-width": isSel ? 2 : 1.2,
    }));
    g.appendChild(svgEl("text", {
      x: p.x + 7, y: p.y + 15, fill: isSel ? "#62f5a8" : "#e8f0fa", "font-family": "monospace", "font-size": 10, "font-weight": "700",
    }, `${m.title || m.node_id}`.slice(0, 22)));
    g.appendChild(svgEl("text", {
      x: p.x + 7, y: p.y + 29, fill: "#8fb3d9", "font-family": "monospace", "font-size": 9,
    }, `${m.scenario_id}`.slice(0, 23)));
    const bCount = (m.next_mission_rules || []).length;
    g.appendChild(svgEl("text", {
      x: p.x + 7, y: p.y + 44, fill: bCount > 0 ? "#ffb275" : "#9aa8c0", "font-family": "monospace", "font-size": 8.5,
    }, `${m.default_hull}${bCount > 0 ? ` · ${bCount} branch` : ""}`.slice(0, 24)));
    svg.appendChild(g);
  });

  // Draw Ending badges
  endings.forEach((en, eIdx) => {
    const ey = 48 + eIdx * 52;
    svg.appendChild(svgEl("rect", {
      x: endX, y: ey, width: 170, height: 42, rx: 3, fill: "#0c1f1a", stroke: "#62f5a8", "stroke-width": 1.1,
    }));
    svg.appendChild(svgEl("text", {
      x: endX + 7, y: ey + 16, fill: "#62f5a8", "font-family": "monospace", "font-size": 9.5, "font-weight": "700",
    }, `${en.ending_id}`.slice(0, 21)));
    svg.appendChild(svgEl("text", {
      x: endX + 7, y: ey + 30, fill: "#cdeee0", "font-family": "monospace", "font-size": 8.5,
    }, `${en.title || ""}`.slice(0, 22)));
  });
}

// --- Story / Hail Forms Synchronization ---
function refreshHailSelector() {
  const sel = $("storyHailSelect");
  const afterSel = $("storyTrigAfterHail");
  if (!sel || !storyDoc) return;
  const hails = storyDoc.hails || [];
  if (selectedHailIdx >= hails.length) selectedHailIdx = Math.max(0, hails.length - 1);

  sel.replaceChildren();
  hails.forEach((h, idx) => {
    const opt = document.createElement("option");
    opt.value = String(idx);
    opt.textContent = `${idx + 1}. [${h.sender || "HAIL"}] ${h.id}`;
    sel.appendChild(opt);
  });
  sel.value = String(selectedHailIdx);

  if (afterSel) {
    const curHail = hails[selectedHailIdx];
    afterSel.replaceChildren();
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = "(None — Independent Root Hail)";
    afterSel.appendChild(noneOpt);
    hails.forEach((h) => {
      if (curHail && h.id === curHail.id) return;
      const opt = document.createElement("option");
      opt.value = h.id;
      opt.textContent = `${h.id} (${h.sender})`;
      afterSel.appendChild(opt);
    });
  }
}

function parseTriggerToForm(trig) {
  const t = trig || {};
  let kind = "tick_gte";
  let p1 = "";
  let p2 = "";
  if (t.sensor_ping) {
    kind = "sensor_ping";
  } else if (t.breach_detected) {
    kind = "breach_detected";
  } else if (t.range_lte) {
    kind = "range_lte";
    p1 = t.range_lte.target_id || "";
    p2 = String(t.range_lte.m ?? 1500);
  } else if (t.target_subsystem_disabled) {
    kind = "target_subsystem_disabled";
    p1 = typeof t.target_subsystem_disabled === "string" ? t.target_subsystem_disabled : (t.target_subsystem_disabled.target_id || "");
    p2 = typeof t.target_subsystem_disabled === "object" ? (t.target_subsystem_disabled.subsystem || "") : "";
  } else if (t.hard_latched !== undefined) {
    kind = "hard_latched";
    p1 = typeof t.hard_latched === "string" ? t.hard_latched : "";
  } else if (t.iff_mode) {
    kind = "iff_mode";
    p1 = t.iff_mode;
  } else if (t.tether_attached) {
    kind = "tether_attached";
    p1 = t.tether_attached;
  } else if (t.black_box_recovered) {
    kind = "black_box_recovered";
    p1 = t.black_box_recovered;
  } else if (t.flag_set) {
    kind = "flag_set";
    p1 = typeof t.flag_set === "string" ? t.flag_set : (Object.keys(t.flag_set)[0] || "");
  } else if (t.tick_gte !== undefined) {
    kind = "tick_gte";
    p1 = String(t.tick_gte);
  } else if (t.after_hail) {
    kind = "tick_gte";
    p1 = "0";
  }
  $("storyTrigKind").value = kind;
  $("storyTrigParam1").value = p1;
  $("storyTrigParam2").value = p2;

  let ahId = "";
  let ahChoice = "";
  if (t.after_hail) {
    if (typeof t.after_hail === "string") ahId = t.after_hail;
    else {
      ahId = t.after_hail.hail_id || "";
      ahChoice = t.after_hail.choice_id || "";
    }
  }
  $("storyTrigAfterHail").value = ahId;
  $("storyTrigAfterChoice").value = ahChoice;
}

function collectTriggerFromForm() {
  const kind = $("storyTrigKind").value;
  const p1 = $("storyTrigParam1").value.trim();
  const p2 = $("storyTrigParam2").value.trim();
  const ahId = $("storyTrigAfterHail").value.trim();
  const ahChoice = $("storyTrigAfterChoice").value.trim();
  const trig = {};

  if (kind === "tick_gte") {
    const tv = Number(p1 || 0);
    if (tv > 0 || !ahId) trig.tick_gte = Math.max(0, Math.round(tv));
  } else if (kind === "sensor_ping") {
    trig.sensor_ping = true;
  } else if (kind === "breach_detected") {
    trig.breach_detected = true;
  } else if (kind === "range_lte") {
    trig.range_lte = { target_id: p1 || "contact_01", m: Math.max(10, Number(p2 || 1500)) };
  } else if (kind === "target_subsystem_disabled") {
    trig.target_subsystem_disabled = p2 ? { target_id: p1 || "hostile_01", subsystem: p2 } : { target_id: p1 || "hostile_01" };
  } else if (kind === "hard_latched") {
    trig.hard_latched = p1 ? p1 : true;
  } else if (kind === "iff_mode") {
    trig.iff_mode = (p1 || "MERCHANT").toUpperCase();
  } else if (kind === "tether_attached") {
    trig.tether_attached = p1 || "salvage_01";
  } else if (kind === "black_box_recovered") {
    trig.black_box_recovered = p1 || (storyDoc?.black_boxes?.[0]?.id || "bb_01");
  } else if (kind === "flag_set") {
    if (p1) trig.flag_set = { [p1]: true };
  }

  if (ahId) {
    trig.after_hail = ahChoice ? { hail_id: ahId, choice_id: ahChoice } : ahId;
  }
  return trig;
}

function renderHailChoicesEditor(hail) {
  const box = $("storyChoicesList");
  const tcSel = $("storyHailTimeoutChoice");
  if (!box || !hail) return;
  box.replaceChildren();
  const choices = Array.isArray(hail.choices) ? hail.choices : [];

  if (tcSel) {
    tcSel.replaceChildren();
    for (const ch of choices) {
      const opt = document.createElement("option");
      opt.value = ch.id;
      opt.textContent = ch.id;
      tcSel.appendChild(opt);
    }
    if (hail.timeout_choice && choices.some((c) => c.id === hail.timeout_choice)) {
      tcSel.value = hail.timeout_choice;
    } else if (choices[0]) {
      tcSel.value = choices[0].id;
    }
  }

  choices.forEach((ch, cIdx) => {
    const eff = ch.effects || {};
    const repEntries = Object.entries(eff.reputation || {});
    const repFac = repEntries[0]?.[0] || "tycho_union";
    const repVal = repEntries[0]?.[1] ?? 0;
    const flagKey = Object.keys(eff.set_flag || {})[0] || "";
    const reqIff = eff.require_iff || "";
    const failFlagKey = Object.keys(eff.fail_effects?.set_flag || {})[0] || "";
    const unlockBox = (eff.unlock_black_box || [])[0] || "";

    const card = document.createElement("div");
    card.className = "story-choice-card";
    setSafeMarkup(card, `
      <div class="msn-vc-row" style="margin-bottom:4px;border:none;padding:0;">
        <strong style="font-family:var(--font-mono);font-size:11px;color:var(--accent-teal);">[${cIdx + 1}]</strong>
        <input type="text" data-ch-field="id" value="${ch.id || ""}" aria-label="Choice ID" style="inline-size:135px;" placeholder="choice_id">
        <input type="text" data-ch-field="label" value="${(ch.label || "").replace(/"/g, "&quot;")}" aria-label="Choice label" style="flex:1;min-inline-size:170px;" placeholder="Player dialogue option">
        <button type="button" data-ch-del="${cIdx}" class="btn danger" style="padding:3px 7px;font-size:10px;">DEL</button>
      </div>
      <div class="msn-vc-row" style="margin-bottom:0;border:none;padding:0;">
        <label style="font-size:10px;font-family:var(--font-mono);">IFF BLUFF:
          <select data-ch-field="require_iff">
            <option value="" ${reqIff === "" ? "selected" : ""}>(None)</option>
            <option value="MERCHANT" ${reqIff === "MERCHANT" ? "selected" : ""}>MERCHANT</option>
            <option value="COALITION" ${reqIff === "COALITION" ? "selected" : ""}>COALITION</option>
            <option value="DARK" ${reqIff === "DARK" ? "selected" : ""}>DARK</option>
            <option value="CUSTOM" ${reqIff === "CUSTOM" ? "selected" : ""}>CUSTOM</option>
          </select>
        </label>
        <label style="font-size:10px;font-family:var(--font-mono);">SET FLAG:
          <input type="text" data-ch-field="flag_key" value="${flagKey}" style="inline-size:115px;" placeholder="flag_name">
        </label>
        <label style="font-size:10px;font-family:var(--font-mono);">REP:
          <select data-ch-field="rep_fac">
            <option value="tycho_union" ${repFac === "tycho_union" ? "selected" : ""}>tycho_union</option>
            <option value="ceres_combine" ${repFac === "ceres_combine" ? "selected" : ""}>ceres_combine</option>
            <option value="pallas_syndicate" ${repFac === "pallas_syndicate" ? "selected" : ""}>pallas_syndicate</option>
            <option value="coalition_navy" ${repFac === "coalition_navy" ? "selected" : ""}>coalition_navy</option>
          </select>
          <input type="number" data-ch-field="rep_val" value="${repVal}" min="-100" max="100" style="inline-size:56px;">
        </label>
        <label style="font-size:10px;font-family:var(--font-mono);">CR Δ:
          <input type="number" data-ch-field="credits" value="${eff.grant_credits || 0}" step="25" style="inline-size:66px;">
        </label>
        <label style="font-size:10px;font-family:var(--font-mono);">BOX:
          <input type="text" data-ch-field="unlock_box" value="${unlockBox}" style="inline-size:105px;" placeholder="black_box_id">
        </label>
        <label style="font-size:10px;font-family:var(--font-mono);">FAIL FLAG:
          <input type="text" data-ch-field="fail_flag" value="${failFlagKey}" style="inline-size:105px;" placeholder="bluff_caught">
        </label>
      </div>
    `);

    const syncCard = () => {
      const idIn = card.querySelector('[data-ch-field="id"]').value.trim().toLowerCase();
      const lblIn = card.querySelector('[data-ch-field="label"]').value.trim();
      const rIff = card.querySelector('[data-ch-field="require_iff"]').value;
      const fKey = card.querySelector('[data-ch-field="flag_key"]').value.trim().toLowerCase();
      const rFac = card.querySelector('[data-ch-field="rep_fac"]').value;
      const rVal = Number(card.querySelector('[data-ch-field="rep_val"]').value || 0);
      const crVal = Number(card.querySelector('[data-ch-field="credits"]').value || 0);
      const uBox = card.querySelector('[data-ch-field="unlock_box"]').value.trim().toLowerCase();
      const failF = card.querySelector('[data-ch-field="fail_flag"]').value.trim().toLowerCase();

      ch.id = idIn || `choice_${cIdx + 1}`;
      ch.label = lblIn || ch.id;
      const nextEff = { ...(ch.effects || {}) };
      if (rIff) nextEff.require_iff = rIff;
      else delete nextEff.require_iff;

      if (fKey) nextEff.set_flag = { ...(nextEff.set_flag || {}), [fKey]: true };
      else delete nextEff.set_flag;

      if (rVal !== 0) nextEff.reputation = { ...(nextEff.reputation || {}), [rFac]: rVal };
      else if (nextEff.reputation) {
        delete nextEff.reputation[rFac];
        if (Object.keys(nextEff.reputation).length === 0) delete nextEff.reputation;
      }

      if (crVal !== 0) nextEff.grant_credits = crVal;
      else delete nextEff.grant_credits;

      if (uBox) nextEff.unlock_black_box = [uBox];
      else delete nextEff.unlock_black_box;

      if (rIff && failF) {
        nextEff.fail_effects = {
          ...(nextEff.fail_effects || {}),
          set_flag: { [failF]: true },
          reputation: nextEff.fail_effects?.reputation || { [rFac]: -12 },
        };
      } else if (!rIff) {
        delete nextEff.fail_effects;
      }
      ch.effects = nextEff;
      scheduleStoryValidation();
    };

    card.querySelectorAll("input, select").forEach((inp) => {
      inp.addEventListener("input", syncCard);
      inp.addEventListener("change", syncCard);
    });
    card.querySelector("[data-ch-del]")?.addEventListener("click", () => {
      hail.choices.splice(cIdx, 1);
      renderHailChoicesEditor(hail);
      scheduleStoryValidation();
    });
    box.appendChild(card);
  });
}

function loadSelectedHailFields() {
  if (!storyDoc) return;
  $("storyMissionId").value = storyDoc.mission_id || "custom_story_01";
  $("storyBriefing").value = storyDoc.briefing || "";

  const h = (storyDoc.hails || [])[selectedHailIdx];
  if (!h) {
    $("storyChoicesList").replaceChildren();
    return;
  }
  $("storyHailId").value = h.id || "";
  $("storyHailSender").value = h.sender || "";
  $("storyHailFaction").value = h.faction || "";
  $("storyHailTimeout").value = h.timeout_ticks ?? 2700;
  $("storyHailText").value = h.text || "";
  refreshHailSelector();
  parseTriggerToForm(h.trigger);
  renderHailChoicesEditor(h);
}

function syncHailFromForm() {
  if (!storyDoc) return;
  storyDoc.mission_id = $("storyMissionId").value.trim().toLowerCase() || "custom_story_01";
  storyDoc.briefing = $("storyBriefing").value.trim();

  const h = (storyDoc.hails || [])[selectedHailIdx];
  if (!h) return;
  const oldId = h.id;
  const newId = $("storyHailId").value.trim().toLowerCase() || oldId;
  h.id = newId;
  if (oldId && oldId !== newId) {
    for (const other of storyDoc.hails) {
      if (other.trigger?.after_hail === oldId) other.trigger.after_hail = newId;
      else if (other.trigger?.after_hail?.hail_id === oldId) other.trigger.after_hail.hail_id = newId;
    }
  }
  h.sender = $("storyHailSender").value.trim() || "UNKNOWN";
  const fac = $("storyHailFaction").value;
  if (fac) h.faction = fac;
  else delete h.faction;
  const tmo = Number($("storyHailTimeout").value || 0);
  if (tmo > 0) h.timeout_ticks = Math.round(tmo);
  else delete h.timeout_ticks;
  const tc = $("storyHailTimeoutChoice").value;
  if (tc) h.timeout_choice = tc;
  h.text = $("storyHailText").value.trim();
  h.trigger = collectTriggerFromForm();
}

// --- Black Boxes & Initial Reputation Forms ---
function refreshBoxSelector() {
  const sel = $("storyBoxSelect");
  if (!sel || !storyDoc) return;
  const boxes = storyDoc.black_boxes || [];
  if (selectedBoxIdx >= boxes.length) selectedBoxIdx = Math.max(0, boxes.length - 1);
  sel.replaceChildren();
  boxes.forEach((b, idx) => {
    const opt = document.createElement("option");
    opt.value = String(idx);
    opt.textContent = `${idx + 1}. ${b.title || b.id} (${b.id})`;
    sel.appendChild(opt);
  });
  sel.value = String(selectedBoxIdx);
}

function loadSelectedBoxFields() {
  if (!storyDoc) return;
  const rep = storyDoc.initial_reputation || {};
  $("storyInitRepTycho").value = rep.tycho_union ?? 0;
  $("storyInitRepCeres").value = rep.ceres_combine ?? 0;
  $("storyInitRepPallas").value = rep.pallas_syndicate ?? 0;
  $("storyInitRepCoalition").value = rep.coalition_navy ?? 0;

  const b = (storyDoc.black_boxes || [])[selectedBoxIdx];
  if (!b) {
    $("storyBoxId").value = "";
    $("storyBoxTitle").value = "";
    $("storyBoxSource").value = "";
    $("storyBoxBerth").value = "";
    $("storyBoxSummary").value = "";
    return;
  }
  $("storyBoxId").value = b.id || "";
  $("storyBoxTitle").value = b.title || "";
  $("storyBoxSource").value = b.source_id || "";
  $("storyBoxBerth").value = b.berth_id || "";
  $("storyBoxProx").value = b.proximity_m ?? 150;
  $("storyBoxSummary").value = b.summary || "";
}

function syncBoxAndRepFromForm() {
  if (!storyDoc) return;
  storyDoc.initial_reputation = {
    tycho_union: Number($("storyInitRepTycho").value || 0),
    ceres_combine: Number($("storyInitRepCeres").value || 0),
    pallas_syndicate: Number($("storyInitRepPallas").value || 0),
    coalition_navy: Number($("storyInitRepCoalition").value || 0),
  };
  const b = (storyDoc.black_boxes || [])[selectedBoxIdx];
  if (!b) return;
  b.id = $("storyBoxId").value.trim().toLowerCase() || b.id;
  b.title = $("storyBoxTitle").value.trim() || b.id;
  const src = $("storyBoxSource").value.trim().toLowerCase();
  if (src) b.source_id = src;
  else delete b.source_id;
  const berth = $("storyBoxBerth").value.trim().toLowerCase();
  if (berth) b.berth_id = berth;
  else delete b.berth_id;
  b.proximity_m = Math.max(10, Number($("storyBoxProx").value || 150));
  b.summary = $("storyBoxSummary").value.trim();
}

// --- Interactive Dialogue Walkthrough Simulator ---
async function runDialogueWalkthrough() {
  if (!storyDoc || !bridge()) return;
  const res = await bridge().apiCall("POST", "/api/v2/creator/story/simulate", {
    narrative: storyDoc,
    initial_iff: $("storySimIffMode").value || "COALITION",
    iff_compromised: Boolean($("storySimIffCompromised").checked),
    steps: simSteps,
  });
  if (!res.ok) {
    $("storySimActiveBox").textContent = `Walkthrough blocked by lint error: ${res.data?.error || res.status}`;
    return;
  }
  const d = res.data;

  // 1. Reputation strip
  const repBox = $("storySimRepStrip");
  repBox.replaceChildren();
  for (const [fac, val] of Object.entries(d.reputation || {})) {
    const cell = document.createElement("div");
    cell.className = "metric-box";
    const cls = val > 0 ? "ok" : val < 0 ? "danger" : "";
    setSafeMarkup(cell, `<div class="metric-lbl">${fac.replace(/_/g, " ").toUpperCase()}</div><div class="metric-val ${cls}">${val >= 0 ? "+" : ""}${val}</div>`);
    repBox.appendChild(cell);
  }

  // 2. Flags, credits & black boxes
  const flagEntries = Object.entries(d.flags || {}).map(([k, v]) => `${k}=${v}`);
  const boxNames = (d.recovered_black_boxes || []).map((b) => b.id);
  $("storySimFlagsStrip").textContent =
    `Tick T+${d.tick} · IFF ${d.iff_mode}${d.iff_compromised ? " (COMPROMISED)" : ""} · ` +
    `Flags: ${flagEntries.length ? flagEntries.join(", ") : "(none)"} · ` +
    `Black Boxes: ${boxNames.length ? boxNames.join(", ") : "(none)"} · ` +
    `Credits Δ: ${d.credits_delta >= 0 ? "+" : ""}${d.credits_delta} cr`;

  // 3. Active / Eligible hails
  const actBox = $("storySimActiveBox");
  actBox.replaceChildren();
  const elig = d.eligible_hails || [];
  if (elig.length === 0) {
    actBox.textContent = "No active incoming radio hails at current state — trigger a telemetry event above or reset walkthrough.";
  } else {
    for (const h of elig) {
      const wrap = document.createElement("div");
      wrap.style.marginBottom = "10px";
      const head = document.createElement("div");
      head.style.fontFamily = "var(--font-mono)";
      head.style.color = "var(--accent-amber)";
      head.style.fontWeight = "700";
      head.textContent = `[${h.sender}] (${h.id}) — "${h.text}"`;
      wrap.appendChild(head);

      const btnRow = document.createElement("div");
      btnRow.className = "btn-row";
      btnRow.style.marginTop = "6px";
      for (const ch of h.choices || []) {
        const cb = document.createElement("button");
        cb.type = "button";
        cb.className = "btn teal";
        cb.dataset.simHail = h.id;
        cb.dataset.simChoice = ch.id;
        const reqTag = ch.effects?.require_iff ? ` [REQ IFF: ${ch.effects.require_iff}]` : "";
        cb.textContent = `${ch.label}${reqTag}`;
        cb.addEventListener("click", () => {
          simSteps.push({ action: "choose", hail_id: h.id, choice_id: ch.id });
          runDialogueWalkthrough();
        });
        btnRow.appendChild(cb);
      }
      if ((h.choices || []).length > 0 && h.timeout_ticks) {
        const tb = document.createElement("button");
        tb.type = "button";
        tb.className = "btn amber";
        tb.textContent = `SIMULATE TIMEOUT (${Math.round(h.timeout_ticks / 60)}s)`;
        tb.addEventListener("click", () => {
          simSteps.push({ action: "timeout", hail_id: h.id });
          runDialogueWalkthrough();
        });
        btnRow.appendChild(tb);
      }
      wrap.appendChild(btnRow);
      actBox.appendChild(wrap);
    }
  }

  // 4. Blocked hails
  const blk = d.blocked_hails || [];
  $("storySimBlockedBox").textContent = blk.length === 0
    ? "All authored hails either eligible or resolved."
    : blk.map((b) => `• ${b.hail_id} [${b.sender}] waiting on: ${b.unmet.join(" + ")}`).join("\n");
  $("storySimBlockedBox").style.whiteSpace = "pre-line";

  // 5. Transcript
  const tr = (d.transcript || []).filter((t) => t.kind === "hail_resolved" || t.kind === "alert");
  if (tr.length === 0) {
    $("storySimTranscript").textContent = "No transmissions resolved yet.";
  } else {
    $("storySimTranscript").textContent = tr.map((t) => {
      if (t.kind === "alert") return `[ALERT · ${t.severity}] ${t.text}`;
      return `[${t.sender}] -> "${t.choice_label}" (${t.verdict}${t.timed_out ? " · TIMEOUT" : ""})`;
    }).join("\n");
    $("storySimTranscript").style.whiteSpace = "pre-line";
  }
}

// --- Campaign Arc Forms Synchronization ---
function refreshCampaignNodeSelectors() {
  if (!campaignDoc) return;
  const missions = campaignDoc.missions || [];
  if (selectedCampNodeIdx >= missions.length) selectedCampNodeIdx = Math.max(0, missions.length - 1);

  const nSel = $("campNodeSelect");
  const entrySel = $("campEntryNode");
  const defNextSel = $("campNodeDefaultNext");
  if (nSel) {
    nSel.replaceChildren();
    missions.forEach((m, idx) => {
      const opt = document.createElement("option");
      opt.value = String(idx);
      opt.textContent = `Act ${m.act} · ${m.title} (${m.node_id})`;
      nSel.appendChild(opt);
    });
    nSel.value = String(selectedCampNodeIdx);
  }
  if (entrySel) {
    entrySel.replaceChildren();
    missions.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m.node_id;
      opt.textContent = `${m.node_id} (${m.title})`;
      entrySel.appendChild(opt);
    });
    if (campaignDoc.entry_node_id) entrySel.value = campaignDoc.entry_node_id;
  }
  if (defNextSel) {
    const cur = missions[selectedCampNodeIdx];
    defNextSel.replaceChildren();
    const endOpt = document.createElement("option");
    endOpt.value = "";
    endOpt.textContent = "(END OF CAMPAIGN / FINALE)";
    defNextSel.appendChild(endOpt);
    missions.forEach((m) => {
      if (cur && m.node_id === cur.node_id) return;
      const opt = document.createElement("option");
      opt.value = m.node_id;
      opt.textContent = `Act ${m.act} · ${m.node_id} (${m.title})`;
      defNextSel.appendChild(opt);
    });
    defNextSel.value = cur?.default_next_node_id || "";
  }
}

function renderCampaignBranchRules(node) {
  const box = $("campBranchRulesList");
  if (!box || !node || !campaignDoc) return;
  box.replaceChildren();
  const rules = Array.isArray(node.next_mission_rules) ? node.next_mission_rules : [];
  const nodeIds = (campaignDoc.missions || []).map((m) => m.node_id).filter((id) => id !== node.node_id);

  rules.forEach((rule, rIdx) => {
    const when = rule.when || {};
    let condKind = "flag_set";
    let condKey = "";
    let condVal = "true";
    if (when.reputation_gte) {
      condKind = "reputation_gte";
      condKey = Object.keys(when.reputation_gte)[0] || "tycho_union";
      condVal = String(when.reputation_gte[condKey] ?? 10);
    } else if (when.black_box_recovered) {
      condKind = "black_box_recovered";
      condKey = when.black_box_recovered;
    } else if (when.flag_set) {
      condKind = "flag_set";
      condKey = Object.keys(when.flag_set)[0] || "";
    }

    const row = document.createElement("div");
    row.className = "msn-vc-row";
    const nextOpts = [...nodeIds, "END"].map(
      (nid) => `<option value="${nid}" ${rule.next_node_id === nid ? "selected" : ""}>-> ${nid}</option>`
    ).join("");
    setSafeMarkup(row, `
      <input type="text" data-br="label" value="${(rule.label || "").replace(/"/g, "&quot;")}" placeholder="Branch label" style="inline-size:140px;">
      <select data-br="kind">
        <option value="flag_set" ${condKind === "flag_set" ? "selected" : ""}>IF FLAG SET</option>
        <option value="reputation_gte" ${condKind === "reputation_gte" ? "selected" : ""}>IF REP &gt;=</option>
        <option value="black_box_recovered" ${condKind === "black_box_recovered" ? "selected" : ""}>IF BLACK BOX</option>
      </select>
      <input type="text" data-br="key" value="${condKey}" placeholder="flag_id / faction / box_id" style="inline-size:135px;">
      <input type="number" data-br="val" value="${Number(condVal) || 10}" style="inline-size:62px;" title="Reputation threshold">
      <select data-br="next">${nextOpts}</select>
      <button type="button" data-br-del="${rIdx}" class="btn danger" style="padding:3px 7px;font-size:10px;">DEL</button>
    `);

    const syncRule = () => {
      rule.label = row.querySelector('[data-br="label"]').value.trim() || `Branch ${rIdx + 1}`;
      const k = row.querySelector('[data-br="kind"]').value;
      const keyTxt = row.querySelector('[data-br="key"]').value.trim().toLowerCase();
      const numVal = Number(row.querySelector('[data-br="val"]').value || 10);
      rule.next_node_id = row.querySelector('[data-br="next"]').value;
      if (k === "flag_set") {
        rule.when = keyTxt ? { flag_set: { [keyTxt]: true } } : {};
      } else if (k === "reputation_gte") {
        rule.when = { reputation_gte: { [keyTxt || "tycho_union"]: numVal } };
      } else if (k === "black_box_recovered") {
        rule.when = keyTxt ? { black_box_recovered: keyTxt } : {};
      }
      scheduleStoryValidation();
    };
    row.querySelectorAll("input, select").forEach((el) => {
      el.addEventListener("input", syncRule);
      el.addEventListener("change", syncRule);
    });
    row.querySelector("[data-br-del]")?.addEventListener("click", () => {
      node.next_mission_rules.splice(rIdx, 1);
      renderCampaignBranchRules(node);
      scheduleStoryValidation();
    });
    box.appendChild(row);
  });
}

function renderCampaignEndings() {
  const box = $("campEndingsList");
  if (!box || !campaignDoc) return;
  box.replaceChildren();
  const endings = campaignDoc.endings || [];
  endings.forEach((en, eIdx) => {
    const flagKey = en.when?.flag_set ? (Object.keys(en.when.flag_set)[0] || "") : "";
    const row = document.createElement("div");
    row.className = "msn-vc-row";
    setSafeMarkup(row, `
      <input type="text" data-en="id" value="${en.ending_id || ""}" placeholder="ENDING_ID" style="inline-size:135px;">
      <input type="text" data-en="title" value="${(en.title || "").replace(/"/g, "&quot;")}" placeholder="Ending Title" style="inline-size:145px;">
      <input type="text" data-en="flag" value="${flagKey}" placeholder="Required flag (blank=fallback)" style="inline-size:160px;">
      <input type="text" data-en="summary" value="${(en.summary || "").replace(/"/g, "&quot;")}" placeholder="Epilogue summary" style="flex:1;min-inline-size:160px;">
      <button type="button" data-en-del="${eIdx}" class="btn danger" style="padding:3px 7px;font-size:10px;">DEL</button>
    `);
    const syncEnd = () => {
      en.ending_id = row.querySelector('[data-en="id"]').value.trim().toUpperCase() || `ENDING_${eIdx + 1}`;
      en.title = row.querySelector('[data-en="title"]').value.trim() || en.ending_id;
      const fk = row.querySelector('[data-en="flag"]').value.trim().toLowerCase();
      en.when = fk ? { flag_set: { [fk]: true } } : {};
      en.summary = row.querySelector('[data-en="summary"]').value.trim();
      scheduleStoryValidation();
    };
    row.querySelectorAll("input").forEach((el) => {
      el.addEventListener("input", syncEnd);
      el.addEventListener("change", syncEnd);
    });
    row.querySelector("[data-en-del]")?.addEventListener("click", () => {
      campaignDoc.endings.splice(eIdx, 1);
      renderCampaignEndings();
      scheduleStoryValidation();
    });
    box.appendChild(row);
  });
}

function loadSelectedCampNodeFields() {
  if (!campaignDoc) return;
  $("campId").value = campaignDoc.campaign_id || "custom_belt_arc_01";
  $("campTitle").value = campaignDoc.title || "";
  $("campSubtitle").value = campaignDoc.subtitle || "";
  $("campCredits").value = campaignDoc.starting_credits ?? 600;
  refreshCampaignNodeSelectors();
  renderCampaignEndings();

  const m = (campaignDoc.missions || [])[selectedCampNodeIdx];
  if (!m) return;
  $("campNodeId").value = m.node_id || "";
  $("campNodeAct").value = m.act ?? 1;
  $("campNodeActTitle").value = m.act_title || "";
  if ($("campNodeScenario") && Array.from($("campNodeScenario").options).some((o) => o.value === m.scenario_id)) {
    $("campNodeScenario").value = m.scenario_id;
  }
  if ($("campNodeHull") && Array.from($("campNodeHull").options).some((o) => o.value === m.default_hull)) {
    $("campNodeHull").value = m.default_hull;
  }
  $("campNodeTitle").value = m.title || "";
  $("campNodeDefaultNext").value = m.default_next_node_id || "";
  $("campNodeCoop").checked = Boolean(m.coop);
  $("campNodeBrief").value = m.brief || "";
  renderCampaignBranchRules(m);
}

function syncCampaignFromForm() {
  if (!campaignDoc) return;
  campaignDoc.campaign_id = $("campId").value.trim().toLowerCase() || "custom_belt_arc_01";
  campaignDoc.title = $("campTitle").value.trim() || campaignDoc.campaign_id;
  campaignDoc.subtitle = $("campSubtitle").value.trim();
  campaignDoc.starting_credits = Math.max(0, Number($("campCredits").value || 600));
  if ($("campEntryNode").value) campaignDoc.entry_node_id = $("campEntryNode").value;

  const m = (campaignDoc.missions || [])[selectedCampNodeIdx];
  if (!m) return;
  const oldNid = m.node_id;
  const newNid = $("campNodeId").value.trim().toLowerCase() || oldNid;
  m.node_id = newNid;
  if (oldNid && oldNid !== newNid) {
    if (campaignDoc.entry_node_id === oldNid) campaignDoc.entry_node_id = newNid;
    for (const other of campaignDoc.missions) {
      if (other.default_next_node_id === oldNid) other.default_next_node_id = newNid;
      for (const r of other.next_mission_rules || []) {
        if (r.next_node_id === oldNid) r.next_node_id = newNid;
      }
    }
  }
  m.act = Math.max(1, Number($("campNodeAct").value || 1));
  m.act_title = $("campNodeActTitle").value.trim() || `Act ${m.act}`;
  if ($("campNodeScenario").value) m.scenario_id = $("campNodeScenario").value;
  if ($("campNodeHull").value) m.default_hull = $("campNodeHull").value;
  m.title = $("campNodeTitle").value.trim() || m.node_id;
  m.default_next_node_id = $("campNodeDefaultNext").value || null;
  m.coop = Boolean($("campNodeCoop").checked);
  m.brief = $("campNodeBrief").value.trim();
}

// --- Live Linter Audit (Story DAG + Campaign DAG) ---
async function runStoryAndCampaignValidation() {
  if (!bridge()) return;
  const banner = $("storyCertBanner");
  const wList = $("storyCertWarnings");
  const warnings = [];
  let allValid = true;
  const errors = [];

  if (storyDoc) {
    const sRes = await bridge().apiCall("POST", "/api/v2/creator/story/validate", {
      narrative: storyDoc,
    });
    if (sRes.ok) {
      if (!sRes.data.valid) {
        allValid = false;
        errors.push(`Story: ${sRes.data.error}`);
      } else {
        const sm = sRes.data.metrics || {};
        storyDagEdges = sm.dag_edges || [];
        $("storyMetricHails").textContent = `${sm.hail_count}H / ${sm.choice_count}C`;
        $("storyMetricBoxes").textContent = `${sm.black_box_count} BOX · ${sm.iff_bluff_count} BLUFF`;
        const flagCount = Object.keys(sm.producible_flags || {}).length;
        $("storyMetricFlags").textContent = `${flagCount} flags (depth ${sm.max_chain_depth})`;
        for (const w of sRes.data.warnings || []) warnings.push(w);
      }
    }
  }

  if (campaignDoc) {
    const cRes = await bridge().apiCall("POST", "/api/v2/creator/campaigns/validate", {
      campaign: campaignDoc,
    });
    if (cRes.ok) {
      if (!cRes.data.valid) {
        allValid = false;
        errors.push(`Campaign: ${cRes.data.error}`);
      } else {
        const cm = cRes.data.metrics || {};
        campDagEdges = cm.dag_edges || [];
        $("storyMetricCampNodes").textContent = `${cm.mission_count}N · ${cm.act_count} ACTS`;
        $("storyMetricBranches").textContent = `${cm.branch_rule_count} BR · ${cm.ending_count} END`;
        for (const w of cRes.data.warnings || []) warnings.push(w);
      }
    }
  }

  if (!allValid) {
    banner.textContent = `DAG LINTER REJECTED · ${errors.join(" | ")}`;
    banner.classList.add("invalid");
    $("storyMetricDag").textContent = "INVALID";
    $("storyMetricDag").className = "metric-val danger";
  } else {
    banner.textContent = "CERTIFIED · HAIL & CAMPAIGN DAG LINTER OK";
    banner.classList.remove("invalid");
    $("storyMetricDag").textContent = "ACYCLIC · OK";
    $("storyMetricDag").className = "metric-val ok";
  }

  wList.replaceChildren();
  if (warnings.length > 0) {
    for (const w of warnings) {
      const li = document.createElement("li");
      li.textContent = w;
      wList.appendChild(li);
    }
    wList.classList.remove("hidden");
  } else {
    wList.classList.add("hidden");
  }

  drawStoryGraphSvg();
  if (activeSTab === "sim") runDialogueWalkthrough();
}

function scheduleStoryValidation() {
  drawStoryGraphSvg();
  if (validateTimer) clearTimeout(validateTimer);
  validateTimer = setTimeout(() => runStoryAndCampaignValidation(), 140);
}

// --- Loaders & Persistence ---
async function loadStoryPreset(kind) {
  if (!bridge()) return;
  const res = await bridge().apiCall("GET", `/api/v2/creator/story/preset/${encodeURIComponent(kind)}`);
  if (!res.ok || !res.data?.narrative) {
    setStoryToast(`Failed to load story preset '${kind}'`, true);
    return;
  }
  storyDoc = ensureStoryDoc(res.data.narrative);
  selectedHailIdx = 0;
  selectedBoxIdx = 0;
  simSteps = [];
  $("storyTargetScenarioId").value = `custom_${kind}_01`;
  refreshHailSelector();
  loadSelectedHailFields();
  refreshBoxSelector();
  loadSelectedBoxFields();
  setGraphMode("hails");
  await runStoryAndCampaignValidation();
  setStoryToast(`Loaded '${kind}' branching radio hail graph.`);
}

async function loadStoryFromScenario(scenId) {
  if (!bridge() || !scenId) return;
  const res = await bridge().apiCall("GET", `/api/v2/creator/missions/${encodeURIComponent(scenId)}`);
  if (!res.ok || !res.data?.scenario) {
    setStoryToast(`Failed to load scenario '${scenId}'`, true);
    return;
  }
  const scen = res.data.scenario;
  baseScenarioId = scenId;
  const isStock = Boolean(scen.is_stock);
  const targetSid = isStock ? `custom_${scenId}_story` : scenId;
  $("storyTargetScenarioId").value = targetSid;

  if (scen.narrative && typeof scen.narrative === "object") {
    storyDoc = ensureStoryDoc(scen.narrative);
    storyDoc.mission_id = targetSid;
  } else {
    storyDoc = ensureStoryDoc({
      mission_id: targetSid,
      briefing: scen.briefing || scen.title || targetSid,
      hails: [],
      black_boxes: [],
    });
  }
  selectedHailIdx = 0;
  selectedBoxIdx = 0;
  simSteps = [];
  refreshHailSelector();
  loadSelectedHailFields();
  refreshBoxSelector();
  loadSelectedBoxFields();
  setGraphMode("hails");
  await runStoryAndCampaignValidation();
  setStoryToast(`Loaded narrative from '${scenId}' (target overlay scenario: '${targetSid}').`);
}

async function loadCampaignPreset(kind) {
  if (!bridge()) return;
  const res = await bridge().apiCall("GET", `/api/v2/creator/campaigns/preset/${encodeURIComponent(kind)}`);
  if (!res.ok || !res.data?.campaign) {
    setStoryToast(`Failed to load campaign preset '${kind}'`, true);
    return;
  }
  campaignDoc = ensureCampaignDoc(res.data.campaign);
  selectedCampNodeIdx = 0;
  loadSelectedCampNodeFields();
  switchSTab("campaign");
  await runStoryAndCampaignValidation();
  setStoryToast(`Loaded '${kind}' branching multi-act campaign graph.`);
}

async function loadCampaignById(campId, cloneIfStock = true) {
  if (!bridge() || !campId) return;
  const res = await bridge().apiCall("GET", `/api/v2/creator/campaigns/${encodeURIComponent(campId)}`);
  if (!res.ok || !res.data?.campaign) {
    setStoryToast(`Failed to load campaign '${campId}'`, true);
    return;
  }
  const isStock = Boolean(res.data.campaign.is_stock) || campId === "iron_in_the_dust";
  campaignDoc = ensureCampaignDoc(res.data.campaign);
  if (isStock && cloneIfStock) {
    campaignDoc.campaign_id = `custom_${campId}_remix`;
    campaignDoc.title = `${campaignDoc.title} (Custom Remix)`;
  }
  selectedCampNodeIdx = 0;
  loadSelectedCampNodeFields();
  switchSTab("campaign");
  await runStoryAndCampaignValidation();
  setStoryToast(`Loaded campaign '${campaignDoc.campaign_id}'.`);
}

async function saveStoryToCustomMission() {
  if (!storyDoc || !bridge()) return;
  syncHailFromForm();
  syncBoxAndRepFromForm();
  const targetSid = $("storyTargetScenarioId").value.trim().toLowerCase();
  if (!targetSid) {
    setStoryToast("Enter a Target Custom Scenario ID first.", true);
    return null;
  }
  const res = await bridge().apiCall("POST", "/api/v2/creator/story/attach-scenario", {
    target_scenario_id: targetSid,
    base_scenario_id: baseScenarioId,
    narrative: storyDoc,
  });
  if (!res.ok) {
    setStoryToast(`Story mission save rejected (${res.status}): ${res.data?.error || "unknown_error"}`, true);
    $("storyCertBanner").textContent = `SAVE REJECTED · ${res.data?.error || res.status}`;
    $("storyCertBanner").classList.add("invalid");
    return null;
  }
  await bridge().reloadCatalogue();
  setStoryToast(`Saved story mission '${res.data.item_id}' (10-tick certified · ${res.data.metrics?.raw_snapshot_bytes || 0} B).`);
  return res.data;
}

async function playtestStoryMission() {
  if (!bridge()) return;
  const saved = await saveStoryToCustomMission();
  if (!saved) return;
  const res = await bridge().apiCall("POST", "/api/v2/creator/missions/playtest", {
    scenario_id: saved.item_id,
  });
  if (!res.ok) {
    setStoryToast(`Playtest launch failed: ${res.data?.error || res.status}`, true);
    return;
  }
  setStoryToast(`Launched Godot 3D story playtest (PID ${res.data.launched_pid}) for '${saved.item_id}'!`);
}

async function saveCampaign() {
  if (!campaignDoc || !bridge()) return;
  syncCampaignFromForm();
  const res = await bridge().apiCall("POST", "/api/v2/creator/campaigns/save", {
    campaign: campaignDoc,
  });
  if (!res.ok) {
    setStoryToast(`Campaign save rejected (${res.status}): ${res.data?.error || "unknown_error"}`, true);
    $("storyCertBanner").textContent = `SAVE REJECTED · ${res.data?.error || res.status}`;
    $("storyCertBanner").classList.add("invalid");
    return null;
  }
  await bridge().reloadCatalogue();
  if ($("campTemplateSelect")) $("campTemplateSelect").value = res.data.item_id;
  setStoryToast(`Saved custom campaign '${res.data.item_id}' to overlay (${res.data.content_hash}).`);
  await runStoryAndCampaignValidation();
  return res.data;
}

async function deleteCampaign() {
  if (!bridge()) return;
  const cid = $("campId").value.trim().toLowerCase();
  if (!cid) return;
  const res = await bridge().apiCall("DELETE", `/api/v2/creator/campaigns/${encodeURIComponent(cid)}`);
  if (!res.ok) {
    setStoryToast(`Campaign delete failed (${res.status}): ${res.data?.error || "unknown_error"}`, true);
    return;
  }
  await bridge().reloadCatalogue();
  setStoryToast(`Deleted custom campaign '${cid}' from overlay.`);
}

async function loadEncounterCatalogue() {
  if (encounterCatalogue) return;
  const res = await bridge().apiCall("GET", "/api/v2/creator/encounters/catalogue");
  if (!res.ok) {
    $("encounterResult").textContent = res.status === 403 ? "Administrator access is required on this server."
      : (res.data?.error || "Could not load the encounter catalogue.");
    return;
  }
  encounterCatalogue = res.data.document;
  const templates = new Map(encounterCatalogue.templates.map((row) => [row.id, row.title]));
  $("encounterTemplate").replaceChildren(new Option("Seeded regional selection", ""),
    ...Array.from(templates, ([id, title]) => new Option(title, id)));
  $("encounterRegion").replaceChildren(...res.data.regions.map((region) => new Option(region, region)));
  $("encounterRegion").value = "belt";
}

async function rehearseEncounter(choice) {
  const request = ++encounterRequest;
  const choices = choice === undefined ? [] : [...encounterPath, choice];
  const output = $("encounterResult");
  const actions = $("encounterChoices");
  actions.replaceChildren();
  output.textContent = "Preparing rehearsal…";
  let documentDraft = null;
  const draft = $("encounterDraft").value.trim();
  if (draft) {
    try {
      documentDraft = JSON.parse(draft);
    } catch (error) {
      output.textContent = error.message;
      return;
    }
  }
  const res = await bridge().apiCall("POST", "/api/v2/creator/encounters/rehearse", {
    document: documentDraft, seed: Number($("encounterSeed").value), region: $("encounterRegion").value,
    template_id: $("encounterTemplate").value, choices,
  });
  if (request !== encounterRequest) return;
  if (!res.ok) {
    output.textContent = res.data?.error || "Rehearsal failed.";
    return;
  }
  encounterPath = choices;
  const { title, version, sender, beats } = res.data.preview;
  const heading = document.createElement("h3");
  heading.textContent = `${title} · v${version} · ${sender}`;
  output.replaceChildren(heading);
  const append = (value) => {
    const copy = document.createElement("p");
    copy.textContent = value;
    output.append(copy);
  };
  for (const beat of beats) {
    append(`${beat.mode} · ${beat.evidence}${beat.station ? ` · ${beat.station}` : ""} · ${beat.window_s} s`);
    append(beat.reason);
    append(beat.text);
    if (beat.outcome) append(beat.outcome);
    if (beat.follow_up_s) append(`Follow-up window · ${beat.follow_up_s} s`);
  }
  const current = beats.at(-1);
  if (current.state) return;
  for (const option of [...current.choices, { id: "@expire", label: "Let the offer expire" }]) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn";
    button.textContent = option.label;
    button.addEventListener("click", () => rehearseEncounter(option.id));
    actions.append(button);
  }
}

function wireStoryEditorEvents() {
  // Sub-tabs
  document.querySelectorAll("#storyMain .sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchSTab(btn.dataset.stab));
  });

  $("encounterRun").addEventListener("click", () => rehearseEncounter());
  $("encounterLoadStock").addEventListener("click", () => {
    if (encounterCatalogue) $("encounterDraft").value = JSON.stringify(encounterCatalogue, null, 2);
  });

  // Graph mode & presets
  $("storyGraphModeHailsBtn")?.addEventListener("click", () => setGraphMode("hails"));
  $("storyGraphModeCampBtn")?.addEventListener("click", () => setGraphMode("campaign"));
  $("storyPresetSmugglerBtn")?.addEventListener("click", () => loadStoryPreset("smuggler_inspection"));
  $("storyPresetSosBtn")?.addEventListener("click", () => loadStoryPreset("distress_blackbox"));
  $("storyPresetParleyBtn")?.addEventListener("click", () => loadStoryPreset("multi_stage_parley"));
  $("campPresetBranchBtn")?.addEventListener("click", () => loadCampaignPreset("three_act_branching"));
  $("campPresetCoopBtn")?.addEventListener("click", () => loadCampaignPreset("coop_squadron_arc"));

  $("storyLoadScenarioBtn")?.addEventListener("click", () => {
    loadStoryFromScenario($("storyScenarioSelect").value);
  });
  $("campLoadBtn")?.addEventListener("click", () => {
    loadCampaignById($("campTemplateSelect").value, true);
  });

  // Hail roster actions
  $("storyHailSelect")?.addEventListener("change", () => {
    selectedHailIdx = Number($("storyHailSelect").value || 0);
    loadSelectedHailFields();
    drawStoryGraphSvg();
  });
  $("storyAddHailBtn")?.addEventListener("click", () => {
    if (!storyDoc) return;
    const n = (storyDoc.hails?.length || 0) + 1;
    const prevHail = storyDoc.hails?.[storyDoc.hails.length - 1];
    storyDoc.hails.push({
      id: `hail_step_${n}`,
      sender: "BELT DISPATCH",
      faction: "tycho_union",
      text: "Copy telemetry update — confirm mission posture.",
      trigger: prevHail ? { after_hail: prevHail.id } : { tick_gte: 30 },
      timeout_ticks: 2400,
      timeout_choice: "confirm_posture",
      choices: [
        {
          id: "confirm_posture",
          label: "Confirm Belt posture",
          effects: { set_flag: { [`step_${n}_confirmed`]: true }, reputation: { tycho_union: 4 } },
        },
      ],
    });
    selectedHailIdx = storyDoc.hails.length - 1;
    refreshHailSelector();
    loadSelectedHailFields();
    scheduleStoryValidation();
  });
  $("storyRemoveHailBtn")?.addEventListener("click", () => {
    if (!storyDoc || !storyDoc.hails?.length) return;
    storyDoc.hails.splice(selectedHailIdx, 1);
    selectedHailIdx = Math.max(0, selectedHailIdx - 1);
    refreshHailSelector();
    loadSelectedHailFields();
    scheduleStoryValidation();
  });
  $("storyAddChoiceBtn")?.addEventListener("click", () => {
    const h = storyDoc?.hails?.[selectedHailIdx];
    if (!h) return;
    if (!Array.isArray(h.choices)) h.choices = [];
    const n = h.choices.length + 1;
    h.choices.push({
      id: `option_${n}`,
      label: `Option ${n} response`,
      effects: { set_flag: { [`${h.id}_opt_${n}`]: true } },
    });
    renderHailChoicesEditor(h);
    scheduleStoryValidation();
  });

  document.querySelectorAll("#storyPaneHails input, #storyPaneHails select, #storyPaneHails textarea").forEach((el) => {
    if (el.id === "storyScenarioSelect" || el.id === "storyHailSelect") return;
    const handler = () => {
      syncHailFromForm();
      refreshHailSelector();
      scheduleStoryValidation();
    };
    el.addEventListener("input", handler);
    el.addEventListener("change", handler);
  });

  // Black boxes & initial reputation actions
  $("storyBoxSelect")?.addEventListener("change", () => {
    selectedBoxIdx = Number($("storyBoxSelect").value || 0);
    loadSelectedBoxFields();
  });
  $("storyAddBoxBtn")?.addEventListener("click", () => {
    if (!storyDoc) return;
    const n = (storyDoc.black_boxes?.length || 0) + 1;
    storyDoc.black_boxes.push({
      id: `bb_recorder_${n}`,
      title: `Flight Recorder #${n}`,
      summary: "Recovered telemetry vault core.",
      proximity_m: 150,
    });
    selectedBoxIdx = storyDoc.black_boxes.length - 1;
    refreshBoxSelector();
    loadSelectedBoxFields();
    scheduleStoryValidation();
  });
  $("storyRemoveBoxBtn")?.addEventListener("click", () => {
    if (!storyDoc || !storyDoc.black_boxes?.length) return;
    storyDoc.black_boxes.splice(selectedBoxIdx, 1);
    selectedBoxIdx = Math.max(0, selectedBoxIdx - 1);
    refreshBoxSelector();
    loadSelectedBoxFields();
    scheduleStoryValidation();
  });
  document.querySelectorAll("#storyPaneBoxes input, #storyPaneBoxes textarea").forEach((el) => {
    const handler = () => {
      syncBoxAndRepFromForm();
      refreshBoxSelector();
      scheduleStoryValidation();
    };
    el.addEventListener("input", handler);
    el.addEventListener("change", handler);
  });

  // Interactive Dialogue Simulator buttons
  $("storySimIffMode")?.addEventListener("change", () => runDialogueWalkthrough());
  $("storySimIffCompromised")?.addEventListener("change", () => runDialogueWalkthrough());
  $("storySimPingBtn")?.addEventListener("click", () => {
    simSteps.push({ action: "event", kind: "sensor_ping" });
    runDialogueWalkthrough();
  });
  $("storySimBreachBtn")?.addEventListener("click", () => {
    simSteps.push({ action: "event", kind: "breach_detected" });
    runDialogueWalkthrough();
  });
  $("storySimLatchBtn")?.addEventListener("click", () => {
    simSteps.push({ action: "event", kind: "hard_latched" });
    runDialogueWalkthrough();
  });
  $("storySimTickBtn")?.addEventListener("click", () => {
    simSteps.push({ action: "event", kind: "tick", delta_ticks: 600 });
    runDialogueWalkthrough();
  });
  $("storySimResetBtn")?.addEventListener("click", () => {
    simSteps = [];
    runDialogueWalkthrough();
  });

  // Campaign Arc actions
  $("campNodeSelect")?.addEventListener("change", () => {
    selectedCampNodeIdx = Number($("campNodeSelect").value || 0);
    loadSelectedCampNodeFields();
    drawStoryGraphSvg();
  });
  $("campAddNodeBtn")?.addEventListener("click", () => {
    if (!campaignDoc) return;
    const n = (campaignDoc.missions?.length || 0) + 1;
    const prev = campaignDoc.missions?.[campaignDoc.missions.length - 1];
    const newId = `act${Math.min(5, n)}_sortie_${n}`;
    if (prev && !prev.default_next_node_id) prev.default_next_node_id = newId;
    campaignDoc.missions.push({
      node_id: newId,
      mission_num: n,
      act: Math.min(5, n),
      act_title: `Act ${Math.min(5, n)}`,
      scenario_id: "encounter_01",
      title: `Sortie ${n}`,
      default_hull: "corvette_escort",
      coop: false,
      brief: "Execute assigned Belt patrol sortie.",
      next_mission_rules: [],
      default_next_node_id: null,
    });
    selectedCampNodeIdx = campaignDoc.missions.length - 1;
    loadSelectedCampNodeFields();
    scheduleStoryValidation();
  });
  $("campRemoveNodeBtn")?.addEventListener("click", () => {
    if (!campaignDoc || (campaignDoc.missions?.length || 0) <= 1) return;
    const removedId = campaignDoc.missions[selectedCampNodeIdx]?.node_id;
    campaignDoc.missions.splice(selectedCampNodeIdx, 1);
    selectedCampNodeIdx = Math.max(0, selectedCampNodeIdx - 1);
    if (campaignDoc.entry_node_id === removedId) {
      campaignDoc.entry_node_id = campaignDoc.missions[0].node_id;
    }
    for (const m of campaignDoc.missions) {
      if (m.default_next_node_id === removedId) m.default_next_node_id = null;
      m.next_mission_rules = (m.next_mission_rules || []).filter((r) => r.next_node_id !== removedId);
    }
    loadSelectedCampNodeFields();
    scheduleStoryValidation();
  });
  $("campAddBranchBtn")?.addEventListener("click", () => {
    const m = campaignDoc?.missions?.[selectedCampNodeIdx];
    if (!m) return;
    if (!Array.isArray(m.next_mission_rules)) m.next_mission_rules = [];
    const target = campaignDoc.missions.find((x) => x.node_id !== m.node_id)?.node_id || "END";
    m.next_mission_rules.push({
      label: "Conditional Route",
      when: { reputation_gte: { tycho_union: 10 } },
      next_node_id: target,
    });
    renderCampaignBranchRules(m);
    scheduleStoryValidation();
  });
  $("campAddEndingBtn")?.addEventListener("click", () => {
    if (!campaignDoc) return;
    if (!Array.isArray(campaignDoc.endings)) campaignDoc.endings = [];
    const n = campaignDoc.endings.length + 1;
    campaignDoc.endings.push({
      ending_id: `CUSTOM_ENDING_${n}`,
      title: `Custom Ending ${n}`,
      summary: "Authored campaign epilogue.",
      when: {},
    });
    renderCampaignEndings();
    scheduleStoryValidation();
  });

  document.querySelectorAll("#storyPaneCampaign input, #storyPaneCampaign select, #storyPaneCampaign textarea").forEach((el) => {
    if (el.id === "campTemplateSelect" || el.id === "campNodeSelect") return;
    const handler = () => {
      syncCampaignFromForm();
      refreshCampaignNodeSelectors();
      scheduleStoryValidation();
    };
    el.addEventListener("input", handler);
    el.addEventListener("change", handler);
  });

  // Persistence, Playtest & Export buttons
  $("saveStoryMissionBtn")?.addEventListener("click", saveStoryToCustomMission);
  $("playtestStoryMissionBtn")?.addEventListener("click", playtestStoryMission);
  $("saveCampaignBtn")?.addEventListener("click", saveCampaign);
  $("deleteCampaignBtn")?.addEventListener("click", deleteCampaign);
  $("exportStoryJsonBtn")?.addEventListener("click", () => {
    if (activeSTab === "campaign" && campaignDoc) {
      syncCampaignFromForm();
      bridge()?.openJsonModal(campaignDoc);
    } else if (storyDoc) {
      syncHailFromForm();
      syncBoxAndRepFromForm();
      bridge()?.openJsonModal(storyDoc);
    }
  });
}

window.__ssv3StoryEditor = {
  onCatalogueUpdated(cat) {
    populateStoryCatalogueDropdowns(cat);
  },
  async onActivated() {
    const cat = bridge()?.getCatalogue();
    if (cat) populateStoryCatalogueDropdowns(cat);
    if (!initializedOnce) {
      initializedOnce = true;
      await loadStoryPreset("smuggler_inspection");
      const campRes = await bridge()?.apiCall("GET", "/api/v2/creator/campaigns/preset/three_act_branching");
      if (campRes?.ok && campRes.data?.campaign) {
        campaignDoc = ensureCampaignDoc(campRes.data.campaign);
        selectedCampNodeIdx = 0;
        loadSelectedCampNodeFields();
      }
      await runStoryAndCampaignValidation();
    } else {
      drawStoryGraphSvg();
      scheduleStoryValidation();
    }
  },
};

wireStoryEditorEvents();
const initHash = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
const initQuery = new URLSearchParams(window.location.search);
if ((initHash.get("suite") || initQuery.get("suite")) === "cs03") {
  setTimeout(() => $("suiteTabCs03")?.click(), 80);
}
