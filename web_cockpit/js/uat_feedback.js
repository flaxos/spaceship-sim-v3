// UAT-01 · Click-to-Pin In-Game Feedback Overlay (ADR-149)
// Zero-dependency vanilla ES module, pure DOM APIs (no raw HTML injection), native <dialog> top-layer modal.

(() => {
  if (window.__ssv3UatFeedback) return;

  const recentErrors = [];
  window.addEventListener("error", (ev) => {
    const msg = `${ev.message || "error"} @ ${ev.filename || ""}:${ev.lineno || 0}`;
    recentErrors.push(msg.slice(0, 280));
    if (recentErrors.length > 10) recentErrors.shift();
  });
  window.addEventListener("unhandledrejection", (ev) => {
    const reason = ev.reason ? (ev.reason.message || String(ev.reason)) : "unhandled_rejection";
    recentErrors.push(`PromiseRejection: ${String(reason)}`.slice(0, 280));
    if (recentErrors.length > 10) recentErrors.shift();
  });

  const style = document.createElement("style");
  style.textContent = `
    #uatPickBanner {
      position: fixed;
      top: 10px;
      left: 50%;
      transform: translateX(-50%);
      z-index: 99999;
      background: #1a2636;
      color: #ffd166;
      border: 2px solid #ffd166;
      border-radius: 6px;
      padding: 8px 14px;
      font: 700 12px/1.3 monospace;
      letter-spacing: 0.04em;
      box-shadow: 0 6px 24px rgba(0, 0, 0, 0.55);
      display: flex;
      align-items: center;
      gap: 10px;
      max-width: calc(100vw - 24px);
    }
    #uatPickBanner[hidden] { display: none; }
    #uatPickHighlight {
      position: fixed;
      pointer-events: none;
      z-index: 99998;
      border: 2px solid #ffd166;
      background: rgba(255, 209, 102, 0.14);
      border-radius: 4px;
      box-sizing: border-box;
    }
    #uatPickHighlight[hidden] { display: none; }
    dialog.uat-fb-dialog {
      width: min(560px, calc(100vw - 24px));
      background: #0a1420;
      color: #eef4ff;
      border: 1px solid #ffd166;
      border-left: 4px solid #ffd166;
      border-radius: 8px;
      padding: 16px;
      font: 13px/1.45 system-ui, -apple-system, sans-serif;
      box-shadow: 0 18px 48px rgba(0, 0, 0, 0.72);
    }
    dialog.uat-fb-dialog:modal {
      overscroll-behavior: contain;
    }
    dialog.uat-fb-dialog::backdrop {
      overflow: hidden;
      overscroll-behavior: contain;
      background: rgba(4, 10, 18, 0.72);
    }
    .uat-fb-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 10px;
    }
    .uat-fb-head h1 {
      margin: 0;
      font: 700 15px/1.2 monospace;
      color: #ffd166;
      letter-spacing: 0.05em;
    }
    .uat-fb-el {
      font: 11px/1.35 monospace;
      color: #8de4dd;
      background: #060d16;
      border: 1px solid rgba(141, 228, 221, 0.35);
      border-radius: 4px;
      padding: 6px 8px;
      margin-bottom: 10px;
      word-break: break-word;
    }
    .uat-fb-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 8px;
      margin-bottom: 10px;
    }
    .uat-fb-field label {
      display: block;
      font: 700 11px/1.2 monospace;
      color: #9ab6d1;
      margin-bottom: 4px;
    }
    .uat-fb-field select,
    .uat-fb-field input,
    .uat-fb-note {
      width: 100%;
      box-sizing: border-box;
      background: #050b12;
      color: #eef4ff;
      border: 1px solid rgba(141, 228, 221, 0.38);
      border-radius: 4px;
      padding: 7px 8px;
      font: 13px/1.4 monospace;
    }
    .uat-fb-note {
      min-height: 92px;
      resize: vertical;
      margin-bottom: 8px;
    }
    .uat-fb-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-top: 10px;
    }
    .uat-fb-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    .uat-fb-status {
      font: 12px/1.35 monospace;
      color: #62f5a8;
      margin-top: 8px;
      min-height: 18px;
    }
    .uat-fb-status.is-err {
      color: #ff8066;
    }
    .uat-fb-check {
      display: flex;
      align-items: center;
      gap: 6px;
      font: 12px/1.3 monospace;
      color: #b8d7ee;
    }
  `;
  document.head.appendChild(style);

  function mk(tag, props = {}, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (v === false || v === null || v === undefined) continue;
      if (k === "className") el.className = String(v);
      else if (k === "textContent") el.textContent = String(v);
      else if (k === "value") el.value = String(v);
      else if (k === "checked") el.checked = Boolean(v);
      else if (k === "autofocus") el.autofocus = true;
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
      else el.setAttribute(k, v === true ? "" : String(v));
    }
    for (const ch of children) {
      if (ch !== null && ch !== undefined) el.appendChild(typeof ch === "string" ? document.createTextNode(ch) : ch);
    }
    return el;
  }

  let pickMode = false;
  let lastPicked = null;
  let contextProvider = () => ({ surface: "web_unknown" });
  let tokenProvider = () => "";

  const highlight = mk("div", { id: "uatPickHighlight", hidden: true });
  const banner = mk(
    "div",
    { id: "uatPickBanner", hidden: true },
    mk("span", { textContent: "UAT PIN MODE · Click any UI element to pin feedback (ESC to cancel)" }),
    mk("button", { type: "button", className: "btn", textContent: "CANCEL", onClick: () => exitPickMode() })
  );

  const elSummary = mk("div", { id: "uatFbElementSummary", className: "uat-fb-el", textContent: "No element pinned" });
  const catSel = mk(
    "select",
    { id: "uatFbCategory" },
    mk("option", { value: "bug", textContent: "Bug / Broken" }),
    mk("option", { value: "confusing_copy", textContent: "Confusing Copy / Jargon" }),
    mk("option", { value: "not_fun", textContent: "Pacing / Not Fun" }),
    mk("option", { value: "layout", textContent: "Layout / Overlap" }),
    mk("option", { value: "idea", textContent: "Idea / Suggestion" })
  );
  const sevSel = mk(
    "select",
    { id: "uatFbSeverity" },
    mk("option", { value: "annoying", textContent: "Annoying" }),
    mk("option", { value: "blocker", textContent: "Blocker" }),
    mk("option", { value: "nit", textContent: "Small Nit" })
  );
  const stepInput = mk("input", { id: "uatFbStepId", type: "text", placeholder: "e.g. UAT-UX-01" });
  const noteInput = mk("textarea", {
    id: "uatFbNote",
    className: "uat-fb-note",
    placeholder: "What looked wrong, felt confusing, or broke?",
    autofocus: true,
  });
  const attachCanvasChk = mk("input", { id: "uatFbAttachCanvas", type: "checkbox", checked: true });
  const statusEl = mk("div", { id: "uatFbStatus", className: "uat-fb-status", textContent: "" });

  const closeBtn = mk("button", { type: "button", id: "uatFbCloseBtn", className: "btn", textContent: "CLOSE" });
  const repickBtn = mk("button", { type: "button", id: "uatFbRepickBtn", className: "btn amber", textContent: "REPICK ELEMENT" });
  const submitBtn = mk("button", { type: "button", id: "uatFbSubmitBtn", className: "btn green", textContent: "SEND FEEDBACK" });

  const dialog = mk(
    "dialog",
    { id: "uatFeedbackDialog", className: "uat-fb-dialog", closedby: "any", "aria-labelledby": "uatFeedbackTitle" },
    mk(
      "div",
      { className: "uat-fb-head" },
      mk("h1", { id: "uatFeedbackTitle", textContent: "PIN UAT FEEDBACK" }),
      closeBtn
    ),
    elSummary,
    mk(
      "div",
      { className: "uat-fb-grid" },
      mk("div", { className: "uat-fb-field" }, mk("label", { for: "uatFbCategory", textContent: "CATEGORY" }), catSel),
      mk("div", { className: "uat-fb-field" }, mk("label", { for: "uatFbSeverity", textContent: "SEVERITY" }), sevSel),
      mk("div", { className: "uat-fb-field" }, mk("label", { for: "uatFbStepId", textContent: "UAT STEP (OPTIONAL)" }), stepInput)
    ),
    mk("div", { className: "uat-fb-field" }, mk("label", { for: "uatFbNote", textContent: "NOTE" }), noteInput),
    mk(
      "div",
      { className: "uat-fb-row" },
      mk("label", { className: "uat-fb-check" }, attachCanvasChk, mk("span", { textContent: "Attach visible map/canvas snapshot" })),
      mk("div", { className: "uat-fb-actions" }, repickBtn, submitBtn)
    ),
    statusEl
  );

  // Reset returnValue on close per Modern Web Guidance
  dialog.addEventListener("close", () => {
    dialog.returnValue = "";
  });
  closeBtn.addEventListener("click", () => dialog.close("cancel"));
  repickBtn.addEventListener("click", () => {
    dialog.close("repick");
    enterPickMode();
  });

  // Progressive-enhancement light-dismiss fallback where closedby is unsupported
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    let pressedOutside = false;
    const isOutside = (e) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    dialog.addEventListener("pointerdown", (e) => { pressedOutside = isOutside(e); });
    dialog.addEventListener("pointerup", (e) => {
      if (pressedOutside && isOutside(e)) dialog.close("backdrop");
      pressedOutside = false;
    });
  }

  document.body.appendChild(highlight);
  document.body.appendChild(banner);
  document.body.appendChild(dialog);

  function isOverlayNode(node) {
    return !node || node === banner || node === highlight || node === dialog || banner.contains(node) || dialog.contains(node);
  }

  function computeSelector(el) {
    if (!el || !el.tagName) return "unknown";
    if (el.id) return `#${el.id}`;
    const parts = [];
    let cur = el;
    let depth = 0;
    while (cur && cur.tagName && cur !== document.body && depth < 4) {
      let seg = cur.tagName.toLowerCase();
      if (cur.id) {
        parts.unshift(`#${cur.id}`);
        break;
      }
      const cls = Array.from(cur.classList || []).filter((c) => c && !c.startsWith("uat-")).slice(0, 2);
      if (cls.length) seg += `.${cls.join(".")}`;
      if (cur.parentElement) {
        const sibs = Array.from(cur.parentElement.children).filter((ch) => ch.tagName === cur.tagName);
        if (sibs.length > 1) seg += `:nth-of-type(${sibs.indexOf(cur) + 1})`;
      }
      parts.unshift(seg);
      cur = cur.parentElement;
      depth += 1;
    }
    return parts.join(" > ") || el.tagName.toLowerCase();
  }

  function describeElement(el) {
    if (!el || !el.getBoundingClientRect) return { selector: "page", tag: "document", text: "" };
    const r = el.getBoundingClientRect();
    const rawTxt = String(el.textContent || el.value || el.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
    return {
      selector: computeSelector(el),
      id: el.id || "",
      tag: String(el.tagName || "").toLowerCase(),
      text: rawTxt.slice(0, 160),
      rect: { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) },
    };
  }

  function captureCanvasPngB64() {
    if (!attachCanvasChk.checked) return "";
    try {
      const canvases = Array.from(document.querySelectorAll("canvas")).filter((c) => {
        const r = c.getBoundingClientRect();
        return r.width >= 120 && r.height >= 80 && c.width > 0 && c.height > 0;
      });
      if (!canvases.length) return "";
      const c = canvases[0];
      const dataUrl = c.toDataURL("image/png");
      // Keep below 2.5 MB server limit (~1.8 MB binary cap here)
      if (dataUrl && dataUrl.length < 2_400_000) return dataUrl;
    } catch (_err) {
      return "";
    }
    return "";
  }

  function onMouseMove(e) {
    if (!pickMode) return;
    const t = e.target;
    if (isOverlayNode(t) || !t.getBoundingClientRect) {
      highlight.hidden = true;
      return;
    }
    const r = t.getBoundingClientRect();
    highlight.style.left = `${Math.max(0, r.left - 2)}px`;
    highlight.style.top = `${Math.max(0, r.top - 2)}px`;
    highlight.style.width = `${Math.max(4, r.width + 4)}px`;
    highlight.style.height = `${Math.max(4, r.height + 4)}px`;
    highlight.hidden = false;
  }

  function onPickClick(e) {
    if (!pickMode) return;
    const t = e.target;
    if (isOverlayNode(t)) return;
    e.preventDefault();
    e.stopPropagation();
    const info = describeElement(t);
    exitPickMode();
    openDialog(info);
  }

  function enterPickMode(prefillStepId = "") {
    if (prefillStepId) stepInput.value = String(prefillStepId).trim();
    if (dialog.open) dialog.close("repick");
    pickMode = true;
    banner.hidden = false;
    highlight.hidden = true;
    document.addEventListener("mousemove", onMouseMove, true);
    document.addEventListener("click", onPickClick, true);
  }

  function exitPickMode() {
    pickMode = false;
    banner.hidden = true;
    highlight.hidden = true;
    document.removeEventListener("mousemove", onMouseMove, true);
    document.removeEventListener("click", onPickClick, true);
  }

  function openDialog(elInfo = null) {
    lastPicked = elInfo || { selector: "page", tag: "document", text: "" };
    const snippet = lastPicked.text ? ` — "${lastPicked.text.slice(0, 80)}"` : "";
    elSummary.textContent = `Pinned: ${lastPicked.selector || lastPicked.id || "page"}${snippet}`;
    statusEl.textContent = "";
    statusEl.className = "uat-fb-status";
    submitBtn.disabled = false;
    if (!dialog.open) dialog.showModal();
    noteInput.focus();
  }

  async function submitFeedback() {
    const note = String(noteInput.value || "").trim();
    if (!note) {
      statusEl.textContent = "Please write a short note before sending.";
      statusEl.className = "uat-fb-status is-err";
      noteInput.focus();
      return;
    }
    submitBtn.disabled = true;
    statusEl.textContent = "Sending feedback...";
    statusEl.className = "uat-fb-status";

    const ctxRaw = (typeof contextProvider === "function" ? contextProvider() : {}) || {};
    const surface = String(ctxRaw.surface || (window.location.pathname.includes("creator") ? "web_creator" : "web_universe"));
    const payload = {
      surface,
      category: String(catSel.value || "bug"),
      severity: String(sevSel.value || "annoying"),
      uat_step_id: String(stepInput.value || "").trim(),
      note,
      element: lastPicked || {},
      context: {
        ship_id: ctxRaw.ship_id || "",
        frame_id: ctxRaw.frame_id || "",
        docked_station_id: ctxRaw.docked_station_id || "",
        ui_mode: ctxRaw.ui_mode || "",
        sim_time_s: ctxRaw.sim_time_s,
        viewport: `${window.innerWidth}x${window.innerHeight}`,
        url: window.location.pathname + window.location.search,
        recent_errors: recentErrors.slice(-10),
      },
    };
    const shot = captureCanvasPngB64();
    if (shot) payload.screenshot_png_b64 = shot;

    const tok = String((typeof tokenProvider === "function" ? tokenProvider() : "") || "").trim();
    const hdrs = { "Content-Type": "application/json" };
    if (tok) hdrs.Authorization = `Bearer ${tok}`;

    try {
      const resp = await fetch("/api/v2/uat/feedback", {
        method: "POST",
        headers: hdrs,
        body: JSON.stringify(payload),
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.ok && data.ok) {
        noteInput.value = "";
        statusEl.textContent = `Saved ${data.entry?.id || "feedback"} to UAT inbox.`;
        statusEl.className = "uat-fb-status";
        setTimeout(() => {
          if (dialog.open) dialog.close("submitted");
        }, 700);
      } else {
        const msg = resp.status === 401
          ? "Sign in with a player token first (or enter token in Menu) so feedback can be saved."
          : `Failed (${resp.status}): ${data.error || "unknown_error"}`;
        statusEl.textContent = msg;
        statusEl.className = "uat-fb-status is-err";
        submitBtn.disabled = false;
      }
    } catch (err) {
      statusEl.textContent = `Network error: ${err?.message || err}`;
      statusEl.className = "uat-fb-status is-err";
      submitBtn.disabled = false;
    }
  }

  submitBtn.addEventListener("click", submitFeedback);

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && pickMode) {
      e.preventDefault();
      e.stopPropagation();
      exitPickMode();
      return;
    }
    const isAltF12 = e.altKey && e.key === "F12";
    const isCtrlShiftF = e.ctrlKey && e.shiftKey && (e.key === "F" || e.key === "f");
    if (isAltF12 || isCtrlShiftF) {
      e.preventDefault();
      if (pickMode) exitPickMode();
      else enterPickMode();
    }
  }, true);

  document.querySelectorAll("#uatFeedbackBtn").forEach((btn) => {
    btn.addEventListener("click", () => enterPickMode());
  });

  window.__ssv3UatFeedback = {
    enterPickMode,
    exitPickMode,
    openDialog,
    getContext() { return typeof contextProvider === "function" ? (contextProvider() || {}) : {}; },
    getToken() { return typeof tokenProvider === "function" ? String(tokenProvider() || "") : ""; },
    setContextProvider(fn) { if (typeof fn === "function") contextProvider = fn; },
    setTokenProvider(fn) { if (typeof fn === "function") tokenProvider = fn; },
  };
})();
