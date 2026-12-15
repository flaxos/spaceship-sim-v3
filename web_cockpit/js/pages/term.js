// /term — ShipOS Web Terminal, Tab Completion, Interactive Draft Confirmation, Crew Chat & Alert Wall
import "../components.js";
import { ShipClient, el, reasonLabel } from "../ship_client.js";
import { formatMissionClock } from "../labels.js";
import { mountShell } from "../shell.js";
import { createToggletip } from "../tooltips.js";

const SHIPOS_VERBS = [
  "help", "status", "alerts", "ack", "say", "plan", "ask", "confirm", "cancel",
  "claim", "release", "handoff", "arm", "cut", "sas", "flip", "prograde", "heading", "align",
  "orbit", "plot", "exec", "clearplot", "hold", "killvel", "goto", "abort", "fire",
  "dock", "undock", "tether", "standby", "cruise", "service", "power", "split",
  "coolant", "radiator", "bank", "breaker", "patch", "vent", "pressurize", "hatch",
  "dc", "juice", "overdrive", "sensor", "ping", "targetsub", "lock", "designate", "unlock",
  "salvo", "pdc", "pdcburst", "flak", "pdcprio", "rocket", "missile", "ordnance",
  "jammer", "iff", "torpedo", "chaff", "alert", "dcprio", "hail", "watch", "c2",
  "shakedown", "hud", "shutter", "camwall", "pin", "unpin",
];

const client = new ShipClient(["summary", "shipos", "alerts"]);
const shell = mountShell(client, "term");
const root = document.getElementById("workspace");

const history = [];
let histIdx = -1;
let lastChatSig = "";
let lastAlertSig = "";
let lastDraftSig = "";

async function sendTermAction(action, payload, label) {
  const res = await client.sendAction(action, payload);
  if (!res?.ok || (res.ack && res.ack.status !== "accepted")) {
    shell.showToast(`${label || action}: ${reasonLabel(res?.ack?.reason || res?.error || "denied")}`, "err");
  }
  return res;
}

const logEl = el("div", { className: "term-log", role: "log", "aria-live": "polite" });
const draftZone = el("div", { style: "display:none;margin-bottom:8px;" });
const cmdInput = el("input", {
  className: "field",
  "aria-label": "ShipOS command line",
  placeholder: "Enter ShipOS command (Tab completes verbs, ↑/↓ history) — e.g. status, lock, salvo 2, pdcburst, plan cut drive",
  style: "flex:1 1 320px;",
  autocomplete: "off",
});
const hintLine = el("div", { className: "mono", style: "font-size:11px;color:var(--muted);min-block-size:16px;" });

const chatBox = el("div", { className: "scroll-box", style: "block-size:170px;background:#030711;border:1px solid var(--border-muted);padding:8px;font-family:var(--font-mono);font-size:11px;" });
const chatInput = el("input", { className: "field", "aria-label": "Crew channel message", placeholder: "Crew channel message...", style: "flex:1 1 160px;" });
const alertBox = el("div", { className: "scroll-box", style: "block-size:190px;background:#030711;border:1px solid var(--border-muted);padding:8px;font-family:var(--font-mono);font-size:11px;" });

function appendLog(text, cls = "sys") {
  const ts = new Date().toTimeString().slice(0, 8);
  logEl.appendChild(el("div", { className: `term-line ${cls}`, textContent: `[${ts}] ${text}` }));
  logEl.scrollTop = logEl.scrollHeight;
}

async function runCmd(line) {
  const clean = String(line || "").trim();
  if (!clean) return;
  history.unshift(clean);
  if (history.length > 80) history.pop();
  histIdx = -1;
  appendLog(`shipos> ${clean}`, "cmd");
  const res = await client.sendShipOS(clean);
  if (res.reply?.text) {
    appendLog(res.reply.text, res.ok ? "ok" : "err");
  } else if (res.ack) {
    appendLog(`[${res.ack.status}] ${res.ack.reason}`, res.ok ? "ok" : "err");
  } else {
    appendLog(`ERROR: ${res.error || "command_failed"}`, "err");
  }
}

const form = el("form", {
  className: "btn-row",
  style: "margin-top:8px;",
  onSubmit: (ev) => {
    ev.preventDefault();
    const val = cmdInput.value;
    cmdInput.value = "";
    hintLine.textContent = "";
    runCmd(val);
  },
}, cmdInput, el("button", { type: "submit", className: "btn teal", textContent: "RUN" }));

cmdInput.addEventListener("keydown", (ev) => {
  if (ev.key === "ArrowUp") {
    if (history.length) {
      ev.preventDefault();
      histIdx = Math.min(history.length - 1, histIdx + 1);
      cmdInput.value = history[histIdx];
    }
  } else if (ev.key === "ArrowDown") {
    ev.preventDefault();
    histIdx = Math.max(-1, histIdx - 1);
    cmdInput.value = histIdx >= 0 ? history[histIdx] : "";
  } else if (ev.key === "Tab") {
    ev.preventDefault();
    const prefix = cmdInput.value.trim().toLowerCase();
    if (!prefix || prefix.includes(" ")) return;
    const matches = SHIPOS_VERBS.filter((v) => v.startsWith(prefix));
    if (matches.length === 1) {
      cmdInput.value = `${matches[0]} `;
      hintLine.textContent = "";
    } else if (matches.length > 1) {
      hintLine.textContent = `MATCHES: ${matches.slice(0, 12).join("  ")}`;
    }
  }
});

const quickChips = el("div", { className: "btn-row", style: "margin-bottom:8px;" },
  ...["status", "help", "alerts", "ack all", "ping", "lock", "salvo 2", "pdcburst", "juice", "pin waypoint 0,0,0 MARK", "plan cool drive and retract radiators"].map((q) =>
    el("button", { type: "button", className: "btn", textContent: q.startsWith("plan") ? "PLAN EXAMPLE" : (q.startsWith("pin ") ? "PIN MARK" : q), onClick: () => runCmd(q) })
  )
);

const termPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h2", { className: "panel-title", textContent: "SHIPOS EMERGENCY & COMMAND TERMINAL (/TERM)" }),
      createToggletip("cic_pins")
    ),
    el("button", { type: "button", className: "btn", textContent: "CLEAR", onClick: () => logEl.replaceChildren() })
  ),
  quickChips,
  draftZone,
  logEl,
  form,
  hintLine
);

const exportBtn = el("button", {
  type: "button",
  className: "btn teal",
  textContent: "EXPORT ALERTS JSON",
  onClick: () => {
    const blob = new Blob([JSON.stringify(client.state?.alerts || [], null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = el("a", { href: url, download: `ship_alerts_${client.activeShipId || "ship"}.json` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    shell.showToast("Exported alert log JSON", "ok");
  },
});

const chatForm = el("form", {
  className: "btn-row",
  style: "margin-top:6px;",
  onSubmit: async (ev) => {
    ev.preventDefault();
    const txt = chatInput.value.trim();
    if (!txt) return;
    const res = await sendTermAction("chat", { text: txt }, "Bridge Chat");
    if (res?.ok && (!res.ack || res.ack.status === "accepted")) chatInput.value = "";
  },
}, chatInput, el("button", { type: "submit", className: "btn amber", textContent: "SEND" }));

const sideCol = el("div", { style: "display:grid;gap:12px;" },
  el("section", { className: "panel accent-amber" },
    el("div", { className: "panel-head" },
      el("h3", { className: "panel-title amber", textContent: "CREW BRIDGE CHAT" })
    ),
    chatBox,
    chatForm
  ),
  el("section", { className: "panel accent-danger" },
    el("div", { className: "panel-head" },
      el("h3", { className: "panel-title danger", textContent: "SHIP ALERT TICKER" }),
      el("div", { className: "btn-row" },
        el("button", { type: "button", className: "btn", textContent: "ACK ALL", onClick: () => sendTermAction("alert_ack", { target: "all" }, "Ack All") }),
        exportBtn
      )
    ),
    alertBox
  )
);

root.append(el("div", { className: "grid-term" }, termPanel, sideCol));

function renderState(s) {
  // Interactive [ANTIGRAVITY_SDK] / ShipOS Phrase Draft Confirmation Card
  const dp = s.draft_plan;
  const draftSig = dp && dp.draft_id ? `${dp.draft_id}:${dp.summary || dp.line || ""}` : "none";
  if (draftSig !== lastDraftSig) {
    lastDraftSig = draftSig;
    if (dp && dp.draft_id) {
      draftZone.style.display = "block";
      const adv = dp.advisor ? `[${String(dp.advisor).toUpperCase()}] ` : "";
      const steps = (dp.steps || dp.actions || []).map((st) => typeof st === "string" ? st : JSON.stringify(st)).join(" ; ");
      draftZone.replaceChildren(
        el("div", { className: "panel accent-amber", style: "padding:10px;" },
          el("div", { className: "kv-label", textContent: `${adv}DRAFT #${dp.draft_id} — EXPLICIT CREW CONFIRMATION REQUIRED` }),
          el("div", { className: "mono", style: "margin:6px 0;font-size:12px;color:var(--ink);", textContent: dp.summary || steps || dp.line || "Proposed action plan" }),
          el("div", { className: "btn-row" },
            el("button", {
              type: "button",
              className: "btn green",
              textContent: "CONFIRM DRAFT",
              onClick: () => sendTermAction("phrase_confirm", { draft_id: Number(dp.draft_id), accept: true }, "Confirm Draft"),
            }),
            el("button", {
              type: "button",
              className: "btn danger",
              textContent: "CANCEL DRAFT",
              onClick: () => sendTermAction("phrase_confirm", { draft_id: Number(dp.draft_id), accept: false }, "Cancel Draft"),
            })
          )
        )
      );
    } else {
      draftZone.style.display = "none";
    }
  }

  // Crew chat sync (seq/tail signature handles full ring buffers cleanly!)
  const chats = Array.isArray(s.chat_log) ? s.chat_log : [];
  const lastChat = chats.length ? chats[chats.length - 1] : null;
  const chatSig = chats.length ? `${chats.length}:${lastChat.seq ?? lastChat.tick ?? ""}:${lastChat.text || ""}` : "empty";
  if (chatSig !== lastChatSig) {
    lastChatSig = chatSig;
    chatBox.replaceChildren(...chats.slice(-40).map((c) =>
      el("div", { className: "term-line sys", textContent: `${formatMissionClock(c.tick)} [${String(c.seat || "crew").toUpperCase()}]: ${c.text || ""}` })
    ));
    chatBox.scrollTop = chatBox.scrollHeight;
  }

  // Alert wall sync (diffed by signature)
  const alerts = Array.isArray(s.alerts) ? s.alerts : [];
  const alertSig = JSON.stringify(alerts.slice(-30).map((a) => [a.tick, a.acked, a.code, a.message || a.text || ""]));
  if (alertSig !== lastAlertSig) {
    lastAlertSig = alertSig;
    alertBox.replaceChildren(...(alerts.length ? alerts.slice(-30).reverse().map((a) =>
      el("div", {
        className: `term-line ${a.acked ? "muted" : (a.severity === "CRITICAL" ? "err" : "cmd")}`,
        textContent: `${a.acked ? "[ACK]" : "[!]"} ${formatMissionClock(a.tick)} ${a.message || a.text || a.code || a.kind || ""}`,
      })
    ) : [el("div", { className: "term-line muted", textContent: "NO ACTIVE ALERTS — ALL BUSES NOMINAL" })]));
  }
}

client.addEventListener("state", (ev) => renderState(ev.detail || {}));
client.addEventListener("ship-event", (ev) => {
  const e = ev.detail || {};
  if (e.reason === "shipos_reply" && e.text) appendLog(e.text, "sys");
});
appendLog("ShipOS Web Terminal ready. Authenticate or enter `help` / `status`.", "sys");
client.init();
