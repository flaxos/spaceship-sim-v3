// UAT-02 · Opt-In Guided UAT Checklist Runner Drawer (ADR-150)
// Pure DOM APIs (no raw HTML injection), non-modal top-layer <dialog popover="manual">.

(() => {
  if (window.__ssv3UatChecklist) return;

  const STORAGE_KEY = "ssv3_uat_checklist_v1";
  const FALLBACK_TRACKS = [
    {
      track_id: "basics",
      title: "1 · Basics",
      steps: [
        { id: "UAT-B01", title: "Check ship status", prompt: "Sign in and confirm your ship status and location appear cleanly." },
        { id: "UAT-B02", title: "Simple vs Advanced", prompt: "Toggle Simple vs Advanced Mode and verify clutter hides and expands cleanly." },
        { id: "UAT-B03", title: "Plot a local route", prompt: "Open the Orbital Map, plot a local Ceres route, and inspect flight options." },
        { id: "UAT-B04", title: "Watch Burn Timeline", prompt: "Approve a route or undock and observe the live Burn Timeline and ETA." },
        { id: "UAT-B05", title: "Compare drives", prompt: "Open Visual Shipyard & Sol Range Calculator and compare drive profiles." },
        { id: "UAT-B06", title: "Check My Fleet", prompt: "Open My Fleet Overview and inspect controllable ship cards." },
      ],
    },
    {
      track_id: "freight",
      title: "2 · Freight & Industrial",
      steps: [
        { id: "UAT-E01", title: "Pick a local job", prompt: "Pick a Local Freight Job (verify $0 provided cargo and Active Mission Card)." },
        { id: "UAT-E02", title: "Move or deliver cargo", prompt: "Load, deliver, or advance a freight run and check credit payout." },
        { id: "UAT-E03", title: "Refuel at depot", prompt: "Refuel or service your ship while docked at a depot." },
        { id: "UAT-E04", title: "Hangar / Standing jobs", prompt: "Inspect Station Hangar / Refinery or Standing Contracts." },
      ],
    },
    {
      track_id: "story_ops",
      title: "3 · Story, Combat & Pin",
      steps: [
        { id: "UAT-C01", title: "Start a Story Arc", prompt: "Open Faction Story Arcs, start an arc, pick a branch, and claim Chapter 1." },
        { id: "UAT-C02", title: "Check fire guidance", prompt: "Check Tactical / Ops sensors and fire solution contact guidance." },
        { id: "UAT-C03", title: "Check Sector Crises", prompt: "Inspect Sector Crises or Ambient Events." },
        { id: "UAT-C04", title: "Pin feedback", prompt: "Use BUG / PIN (Alt+F12) to pin any UI element and submit a note." },
      ],
    },
  ];

  const style = document.createElement("style");
  style.textContent = `
    dialog#uatChecklistDrawer {
      position: fixed;
      top: 56px;
      right: 12px;
      left: auto;
      margin: 0;
      width: min(372px, calc(100vw - 24px));
      max-height: calc(100vh - 76px);
      background: rgba(8, 16, 26, 0.96);
      color: #eef4ff;
      border: 1px solid rgba(141, 228, 221, 0.55);
      border-left: 4px solid #62f5a8;
      border-radius: 8px;
      padding: 12px;
      box-shadow: 0 12px 36px rgba(0, 0, 0, 0.65);
      font: 12px/1.4 system-ui, -apple-system, sans-serif;
      z-index: 99980;
    }
    dialog#uatChecklistDrawer[open],
    dialog#uatChecklistDrawer:popover-open {
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .uat-cl-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .uat-cl-head h2 {
      margin: 0;
      font: 700 13px/1.2 monospace;
      color: #62f5a8;
      letter-spacing: 0.04em;
    }
    .uat-cl-progress {
      font: 700 11px/1.3 monospace;
      color: #b8d7ee;
    }
    .uat-cl-tabs {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
    }
    .uat-cl-list {
      display: flex;
      flex-direction: column;
      gap: 6px;
      overflow-y: auto;
      max-height: 52vh;
      padding-right: 2px;
    }
    .uat-cl-card {
      background: #060e18;
      border: 1px solid rgba(141, 228, 221, 0.25);
      border-left: 3px solid rgba(141, 228, 221, 0.45);
      border-radius: 5px;
      padding: 7px 8px;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .uat-cl-card.is-pass { border-left-color: #62f5a8; }
    .uat-cl-card.is-flagged { border-left-color: #ff8066; }
    .uat-cl-card.is-skipped { border-left-color: #9ab6d1; opacity: 0.78; }
    .uat-cl-card-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      font: 700 11px/1.2 monospace;
      color: #eef4ff;
    }
    .uat-cl-auto {
      font: 700 10px/1.1 monospace;
      color: #62f5a8;
      border: 1px solid rgba(98, 245, 168, 0.5);
      border-radius: 3px;
      padding: 1px 4px;
    }
    .uat-cl-prompt {
      font-size: 11px;
      color: #b8d7ee;
    }
    .uat-cl-btns {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
    }
    .uat-cl-btns .btn {
      font-size: 10px;
      padding: 3px 7px;
      min-height: 26px;
    }
    .uat-cl-foot {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 6px;
      border-top: 1px solid rgba(141, 228, 221, 0.2);
      padding-top: 8px;
    }
    .uat-cl-status {
      font: 11px/1.3 monospace;
      color: #8de4dd;
      min-height: 15px;
      word-break: break-word;
    }
  `;
  document.head.appendChild(style);

  function mk(tag, props = {}, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (v === false || v === null || v === undefined) continue;
      if (k === "className") el.className = String(v);
      else if (k === "textContent") el.textContent = String(v);
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
      else el.setAttribute(k, v === true ? "" : String(v));
    }
    for (const ch of children) {
      if (ch !== null && ch !== undefined) el.appendChild(typeof ch === "string" ? document.createTextNode(ch) : ch);
    }
    return el;
  }

  let tracks = FALLBACK_TRACKS;
  let activeTrackId = "basics";
  let state = loadState();
  let seenAdvToggle = false;
  let seenPinSubmit = false;
  let pollTimer = null;

  function loadState() {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") return parsed;
      }
    } catch (_e) { /* ignore storage errors */ }
    return {};
  }

  function saveState() {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (_e) { /* ignore storage errors */ }
  }

  function ensureStep(id) {
    if (!state[id] || typeof state[id] !== "object") {
      state[id] = { status: "PENDING", auto_detected: false, note: "" };
    }
    return state[id];
  }

  function allSteps() {
    return tracks.flatMap((t) => t.steps || []);
  }

  const progEl = mk("div", { id: "uatClProgress", className: "uat-cl-progress", textContent: "0/14 PASS" });
  const tabsEl = mk("div", { id: "uatClTabs", className: "uat-cl-tabs" });
  const listEl = mk("div", { id: "uatClList", className: "uat-cl-list" });
  const statusEl = mk("div", { id: "uatClStatus", className: "uat-cl-status", textContent: "" });

  const closeBtn = mk("button", { type: "button", id: "uatClCloseBtn", className: "btn", textContent: "CLOSE" });
  const resetBtn = mk("button", { type: "button", id: "uatClResetBtn", className: "btn", textContent: "RESET" });
  const exportBtn = mk("button", { type: "button", id: "uatClExportBtn", className: "btn green", textContent: "EXPORT UAT REPORT" });

  const drawer = mk(
    "dialog",
    { id: "uatChecklistDrawer", popover: "manual", "aria-labelledby": "uatChecklistTitle" },
    mk("div", { className: "uat-cl-head" }, mk("h2", { id: "uatChecklistTitle", textContent: "GUIDED UAT CHECKLIST" }), closeBtn),
    progEl,
    tabsEl,
    listEl,
    mk("div", { className: "uat-cl-foot" }, resetBtn, exportBtn),
    statusEl
  );
  document.body.appendChild(drawer);

  const hasPopover = Object.hasOwn(HTMLElement.prototype, "popover");
  function isDrawerOpen() {
    if (hasPopover) {
      try { return drawer.matches(":popover-open"); } catch (_e) { /* fallthrough */ }
    }
    return drawer.hasAttribute("open");
  }
  function setDrawerOpen(open) {
    if (hasPopover && typeof drawer.showPopover === "function") {
      if (open && !isDrawerOpen()) drawer.showPopover();
      else if (!open && isDrawerOpen()) drawer.hidePopover();
    } else {
      if (open) drawer.setAttribute("open", "");
      else drawer.removeAttribute("open");
    }
    if (open) {
      render();
      startPolling();
      fetchChecklistIfAuth();
    } else {
      stopPolling();
    }
  }

  closeBtn.addEventListener("click", () => setDrawerOpen(false));
  resetBtn.addEventListener("click", () => {
    state = {};
    saveState();
    statusEl.textContent = "Checklist reset.";
    render();
  });

  async function fetchChecklistIfAuth() {
    const tok = window.__ssv3UatFeedback?.getToken ? window.__ssv3UatFeedback.getToken() : "";
    if (!tok) return;
    try {
      const r = await fetch("/api/v2/uat/checklist", { headers: { Authorization: `Bearer ${tok}` } });
      if (r.ok) {
        const d = await r.json();
        if (d.ok && Array.isArray(d.tracks) && d.tracks.length) {
          tracks = d.tracks;
          render();
        }
      }
    } catch (_e) { /* keep fallback */ }
  }

  function evaluateAutoDetects() {
    const ctx = window.__ssv3UatFeedback?.getContext ? (window.__ssv3UatFeedback.getContext() || {}) : {};
    const checks = {
      "UAT-B01": Boolean(ctx.signed_in || ctx.ship_id),
      "UAT-B02": seenAdvToggle || ctx.ui_mode === "advanced",
      "UAT-B03": Boolean(ctx.has_candidates),
      "UAT-B04": Boolean(ctx.has_active_plan || (ctx.signed_in && !ctx.docked_station_id)),
      "UAT-B05": Boolean(ctx.shipyard_open),
      "UAT-B06": Boolean(ctx.fleet_open || Number(ctx.fleet_count || 0) >= 2),
      "UAT-E01": Boolean(ctx.has_active_contract),
      "UAT-C01": Boolean(ctx.has_active_story),
      "UAT-C03": Boolean(ctx.crises_open),
      "UAT-C04": seenPinSubmit,
    };
    let changed = false;
    for (const [sid, hit] of Object.entries(checks)) {
      if (hit) {
        const rec = ensureStep(sid);
        if (!rec.auto_detected) {
          rec.auto_detected = true;
          changed = true;
        }
      }
    }
    if (changed) {
      saveState();
      if (isDrawerOpen()) render();
    }
  }

  function startPolling() {
    if (pollTimer) return;
    evaluateAutoDetects();
    pollTimer = setInterval(evaluateAutoDetects, 1200);
  }
  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function render() {
    const steps = allSteps();
    let passCnt = 0;
    let flagCnt = 0;
    let skipCnt = 0;
    for (const s of steps) {
      const st = ensureStep(s.id).status;
      if (st === "PASS") passCnt += 1;
      else if (st === "FLAGGED") flagCnt += 1;
      else if (st === "SKIPPED") skipCnt += 1;
    }
    progEl.textContent = `${passCnt}/${steps.length} PASS · ${flagCnt} FLAGGED · ${skipCnt} SKIPPED`;

    tabsEl.replaceChildren(...tracks.map((tr) => mk("button", {
      type: "button",
      className: `btn ${tr.track_id === activeTrackId ? "teal" : ""}`.trim(),
      "aria-pressed": tr.track_id === activeTrackId ? "true" : "false",
      textContent: tr.title,
      onClick: () => {
        activeTrackId = tr.track_id;
        render();
      },
    })));

    const curTrack = tracks.find((t) => t.track_id === activeTrackId) || tracks[0];
    listEl.replaceChildren(...(curTrack?.steps || []).map((st) => {
      const rec = ensureStep(st.id);
      const cls = rec.status === "PASS" ? "is-pass" : (rec.status === "FLAGGED" ? "is-flagged" : (rec.status === "SKIPPED" ? "is-skipped" : ""));
      const headChildren = [mk("span", { textContent: `${st.id} · ${st.title} [${rec.status}]` })];
      if (rec.auto_detected) headChildren.push(mk("span", { className: "uat-cl-auto", textContent: "AUTO-DETECTED" }));
      return mk(
        "div",
        { className: `uat-cl-card ${cls}`.trim(), "data-uat-step": st.id },
        mk("div", { className: "uat-cl-card-head" }, ...headChildren),
        mk("div", { className: "uat-cl-prompt", textContent: st.prompt }),
        mk(
          "div",
          { className: "uat-cl-btns" },
          mk("button", {
            type: "button",
            className: `btn ${rec.status === "PASS" ? "green" : ""}`.trim(),
            textContent: "PASS",
            onClick: () => {
              rec.status = "PASS";
              saveState();
              render();
            },
          }),
          mk("button", {
            type: "button",
            className: `btn ${rec.status === "FLAGGED" ? "amber" : ""}`.trim(),
            textContent: "FLAG ISSUE",
            onClick: () => {
              rec.status = "FLAGGED";
              saveState();
              render();
              if (window.__ssv3UatFeedback?.enterPickMode) {
                window.__ssv3UatFeedback.enterPickMode(st.id);
              }
            },
          }),
          mk("button", {
            type: "button",
            className: "btn",
            textContent: "SKIP",
            onClick: () => {
              rec.status = "SKIPPED";
              saveState();
              render();
            },
          })
        )
      );
    }));
  }

  exportBtn.addEventListener("click", async () => {
    const tok = window.__ssv3UatFeedback?.getToken ? window.__ssv3UatFeedback.getToken() : "";
    if (!tok) {
      statusEl.textContent = "Sign in with a player token first to export report.";
      return;
    }
    exportBtn.disabled = true;
    statusEl.textContent = "Exporting UAT session report...";
    try {
      const resp = await fetch("/api/v2/uat/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${tok}` },
        body: JSON.stringify({ surface: "web_universe", steps: state }),
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.ok && data.ok) {
        statusEl.textContent = `Exported ${data.session_id} (${data.counts?.PASS || 0} PASS, ${data.counts?.FLAGGED || 0} FLAGGED)`;
      } else {
        statusEl.textContent = `Export failed (${resp.status}): ${data.error || "error"}`;
      }
    } catch (err) {
      statusEl.textContent = `Export error: ${err?.message || err}`;
    } finally {
      exportBtn.disabled = false;
    }
  });

  document.querySelectorAll("[data-pu-ui-btn='advanced']").forEach((b) => {
    b.addEventListener("click", () => { seenAdvToggle = true; });
  });
  document.addEventListener("click", (e) => {
    if (e.target && e.target.id === "uatFbSubmitBtn") seenPinSubmit = true;
  }, true);

  document.getElementById("uatChecklistBtn")?.addEventListener("click", () => {
    setDrawerOpen(!isDrawerOpen());
  });

  // Auto-open when ?uat=1 or #uat=1
  const qs = new URLSearchParams(window.location.search || "");
  const hs = new URLSearchParams((window.location.hash || "").replace(/^#/, ""));
  if (qs.get("uat") === "1" || hs.get("uat") === "1") {
    setDrawerOpen(true);
  }

  window.__ssv3UatChecklist = {
    open: () => setDrawerOpen(true),
    close: () => setDrawerOpen(false),
    isOpen: isDrawerOpen,
    evaluateAutoDetects,
    getState: () => ({ ...state }),
  };
})();
