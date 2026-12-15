import { el } from "./ship_client.js";
import { createThermalWatch } from "./thermal_watch.js";

const ROLE_NAMES = {
  tactical: "Tactical",
  helm: "Helm",
  engineering: "Engineering",
  ops: "Ops",
  command: "Command",
};
const STALE_AFTER_MS = 3500;

const displayState = (state) => String(state || "Standby")
  .toLowerCase().replaceAll("_", " ").replace(/^./, (ch) => ch.toUpperCase());

export function ownsWatch(snapshot, seat) {
  return Boolean(snapshot?.control_session && snapshot.seat_owners?.[seat] === snapshot.control_session);
}

function scopedTo(client, seat) {
  const scopes = client.principal?.scopes || [];
  return scopes.includes("admin") || scopes.includes(`seat:${seat}`);
}

function button(label, style, handler) {
  return el("button", { type: "button", className: `btn ${style}`, textContent: label, onClick: handler });
}

function setText(node, content) {
  if (node.textContent !== content) node.textContent = content;
}

export function createTacticalWatch(client, pageSeat, shell) {
  const dedicated = pageSeat === "tactical";
  const thermal = dedicated || pageSeat === "engineering" ? createThermalWatch() : null;
  const label = el("p", { className: "tactical-kicker", textContent: "Tactical watch" });
  const title = el(dedicated ? "h1" : "h2", {
    className: "tactical-title", tabindex: "-1", textContent: "Tactical Operations",
  });
  const liveBadge = el("span", { className: "pill muted", textContent: "Awaiting telemetry" });
  const stage = el("h3", { className: "tactical-stage" });
  const stepLabel = el("span", { className: "tactical-kicker" });
  const progress = el("progress", { className: "tactical-progress", "aria-label": "Mission progress" });
  const brief = el("p", { className: "tactical-brief" });
  const hint = el("p", { className: "tactical-hint" });
  const metrics = el("dl", { className: "tactical-metrics" });
  const buttons = el("div", { className: "tactical-actions" });
  const ownerInfo = el("p", { className: "tactical-owner", role: "status" });
  const feedback = el("p", { className: "tactical-feedback", role: "status" });
  const goToStation = el("a", { className: "btn" });
  const pairButton = button("Pair this station", "", () => shell.openPairDialog());
  const claimButton = button("Claim watch", "teal", () => takeWatch(true));
  const releaseButton = button("Release watch", "", () => takeWatch(false));
  const seatTools = el("div", { className: "btn-row" }, claimButton, releaseButton, goToStation, pairButton);
  const modes = el("select", { className: "field", "aria-label": "Qualification guidance" },
    ...[["CADET", "Cadet · guided"], ["QUALIFIED", "Qualified · compact"], ["VETERAN", "Veteran · minimal"]]
      .map(([value, textContent]) => el("option", { value, textContent })));
  modes.addEventListener("change", () => {
    request(`mode_${modes.value.toLowerCase()}`);
    sync();
  });
  const modeLabel = el("label", { className: "tactical-mode" }, "Guidance", modes);
  const help = el("details", { className: "tactical-help" },
    el("summary", { textContent: "Exercise guidance" }), hint);
  const log = el("ol", { className: "tactical-event-list" });
  const eventList = el("details", { className: "tactical-events", open: dedicated },
    el("summary", { textContent: "Event history" }), log);
  const focusButton = button("Focus watch", "", toggleFocus);
  focusButton.setAttribute("aria-pressed", "false");
  const fallback = el("div", { className: "tactical-fallback" },
    el("p", { textContent: "This scenario uses the Ops watch. Open /ops, or launch the Tactical Lesson from Training & Combat for dedicated Tactical training." }),
    el("a", { className: "btn teal", href: "/ops", textContent: "Open Ops" }));
  const content = el("div", { className: "tactical-task" },
    el("div", { className: "tactical-stage-row" }, stage, stepLabel),
    progress, brief, help, metrics, buttons, feedback,
    el("div", { className: "tactical-authority" }, ownerInfo, seatTools),
    el("div", { className: "tactical-preferences" }, modeLabel, focusButton),
    thermal?.panel, eventList);
  const card = el("section", { className: "panel tactical-watch", hidden: !dedicated },
    el("div", { className: "tactical-header" }, el("div", {}, label, title), liveBadge),
    fallback, content);
  let snapshot = null;
  let receivedAt = -Infinity;
  let pending = false;
  let actionMessage = "";
  let actionsKey = "";
  let metricsKey = "";
  let logKey = "";
  let lastFresh = false;
  let focused = false;
  let oldMode = "";
  let watchGeneration = 0;
  let previousTask = null;
  let committedSerial = null;
  fallback.hidden = true;
  content.hidden = true;

  function online() {
    return snapshot?.ship_id === client.activeShipId &&
      client.connected && performance.now() - receivedAt <= STALE_AFTER_MS;
  }

  function activeSeat() {
    const owner = snapshot?.tactical?.owner;
    if (pageSeat === owner) return owner;
    // Vacant support duties are temporarily covered by the lead. Let a
    // specialist take that duty from the card and release it between turns.
    if (!dedicated && snapshot?.enabled_seats?.includes(pageSeat) &&
        (pageSeat === snapshot.tactical.role || ownsWatch(snapshot, pageSeat))) return pageSeat;
    if (dedicated && owner === "ops" && snapshot.tactical.role === "tactical") return "ops";
    if (dedicated && snapshot?.enabled_seats?.includes("tactical")) return "tactical";
    return null;
  }

  function canAct() {
    const task = snapshot?.tactical;
    if (!task || !online() || (!dedicated && ![task.role, task.owner].includes(pageSeat))) return false;
    return scopedTo(client, task.owner) && ownsWatch(snapshot, task.owner);
  }

  function toggleFocus() {
    focused = !focused;
    document.body.classList.toggle("tactical-watch-focused", focused);
    focusButton.setAttribute("aria-pressed", String(focused));
    setText(focusButton, focused ? "Show full console" : "Focus watch");
    if (focused) title.focus();
    else focusButton.focus();
  }

  document.addEventListener("keydown", (ev) => {
    if (document.querySelector("dialog[open]")) return;
    if (focused && ev.key === "Escape" && !ev.defaultPrevented) toggleFocus();
  });

  async function request(action) {
    const task = snapshot?.tactical;
    if (pending || !canAct() || !Number.isSafeInteger(task.serial) || task.serial === committedSerial) return;
    const isMode = task.sprint === 52 && ["mode_cadet", "mode_qualified", "mode_veteran"].includes(action);
    if (!isMode && !(task.options || []).some(([id]) => id === action)) return;
    const generation = watchGeneration;
    pending = true;
    actionMessage = "Sending request…";
    sync();
    try {
      const result = await client.sendAction("tactical", { action, serial: task.serial });
      if (generation !== watchGeneration) return;
      if (result.ok) {
        const current = snapshot?.tactical;
        if (current?.serial === task.serial) committedSerial = task.serial;
        actionMessage = current?.state === "WAITING" || current?.serial === task.serial ?
          "Request accepted. Check the mission record for the result." : "";
      } else {
        actionMessage = `Request declined · ${displayState(result.ack?.reason || result.error || "unknown reason")}`;
      }
    } catch {
      if (generation === watchGeneration) actionMessage = "Link interrupted. Check the latest record before retrying.";
    } finally {
      if (generation === watchGeneration) {
        pending = false;
        sync();
      }
    }
  }

  async function takeWatch(claim) {
    const seat = activeSeat();
    if (!seat || pending || !online() || !scopedTo(client, seat)) return;
    if (claim ? snapshot.seat_owners?.[seat] : !ownsWatch(snapshot, seat)) return;
    const generation = watchGeneration;
    pending = true;
    actionMessage = claim ? "Requesting watch…" : "Releasing watch…";
    sync();
    try {
      const result = await client.claimSeat(seat, claim);
      if (generation !== watchGeneration) return;
      actionMessage = result.ok ? (claim ? "Watch claim accepted." : "Watch released.") :
        `Watch request declined · ${displayState(result.ack?.reason || result.error || "unknown reason")}`;
    } catch {
      if (generation === watchGeneration) actionMessage = "Link interrupted. Check the current watch owner.";
    } finally {
      if (generation === watchGeneration) {
        pending = false;
        sync();
      }
    }
  }

  function sync() {
    const task = snapshot?.tactical;
    thermal?.update(task?.thermal);
    const fresh = online();
    lastFresh = fresh;
    card.hidden = dedicated ? false : !task;
    fallback.hidden = !dedicated || !snapshot || Boolean(task);
    content.hidden = !task;
    liveBadge.className = fresh ? "pill ok" : "pill warn";
    setText(liveBadge, fresh ? "Live" : snapshot ? "Stale telemetry" : "Awaiting telemetry");
    if (!task) {
      setText(title, "Tactical Operations");
      if (focused) toggleFocus();
      return;
    }
    setText(title, task.title || "Tactical Operations");
    setText(label, dedicated ? "Tactical watch" : "Tactical operations");
    setText(stage, task.stage || displayState(task.state));
    const completed = !["ACTIVE", "WAITING"].includes(task.state);
    setText(stepLabel, completed ? displayState(task.state) : `Step ${task.step} of ${task.total}`);
    progress.max = Math.max(1, task.total || 1);
    progress.value = completed ? progress.max : Math.max(0, (task.step || 1) - 1);
    progress.hidden = completed || task.mode === "VETERAN";
    setText(brief, task.brief || "");
    setText(hint, task.hint || "");
    help.hidden = !task.hint;
    if (task.mode !== oldMode) help.open = task.mode === "CADET";
    oldMode = task.mode;
    focusButton.hidden = task.sprint !== 54 || !dedicated;
    if (focusButton.hidden && focused) toggleFocus();

    const seat = activeSeat();
    const responsible = ROLE_NAMES[task.owner];
    const requestedRole = ROLE_NAMES[task.role];
    const holder = snapshot.seat_owners?.[task.owner];
    const ownTurn = canAct();
    const busy = pending || task.serial === committedSerial;
    const claimScope = seat && scopedTo(client, seat);
    const delegation = responsible !== requestedRole && requestedRole ?
      ` · Covering ${requestedRole} until that watch is claimed` : "";
    setText(ownerInfo, !fresh ? "Actions resume when fresh telemetry arrives." :
      `${responsible || "Crew"} ${ownTurn ? "· Your watch" : holder ? "· Held by another crew member" : "· Watch open"}${delegation}`);
    claimButton.hidden = !claimScope || Boolean(snapshot.seat_owners?.[seat]);
    claimButton.disabled = pending || !fresh;
    setText(claimButton, `Claim ${ROLE_NAMES[seat] || "watch"}`);
    releaseButton.hidden = !claimScope || !ownsWatch(snapshot, seat);
    releaseButton.disabled = pending || !fresh;
    setText(releaseButton, `Release ${ROLE_NAMES[seat] || "watch"}`);
    pairButton.hidden = !seat || Boolean(claimScope);
    goToStation.hidden = Boolean(ownTurn || !responsible || pageSeat === task.owner || seat === task.owner);
    if (!goToStation.hidden) {
      goToStation.href = `/${task.owner}`;
      setText(goToStation, `Open ${responsible}`);
    }

    const options = Array.isArray(task.options) ? task.options : [];
    const nextActionsKey = JSON.stringify(options);
    if (nextActionsKey !== actionsKey) {
      const hadFocus = buttons.contains(document.activeElement);
      actionsKey = nextActionsKey;
      buttons.replaceChildren(...options.map(([id, text], index) =>
        button(text, index === 0 ? "teal" : "", () => request(id))));
      if (hadFocus) title.focus();
    }
    for (const actionButton of buttons.children) actionButton.setAttribute("aria-disabled", String(!ownTurn || busy));
    buttons.hidden = !options.length;
    modeLabel.hidden = task.sprint !== 52;
    modes.disabled = !ownTurn || busy || task.state !== "ACTIVE";
    modes.value = task.mode || "CADET";
    setText(feedback, actionMessage);

    const readings = Array.isArray(task.metrics) ? [...task.metrics] : [];
    if (task.skipped > 0) readings.push(["Skipped", task.skipped]);
    const nextMetricsKey = JSON.stringify(readings);
    if (nextMetricsKey !== metricsKey) {
      metricsKey = nextMetricsKey;
      metrics.replaceChildren(...readings.map(([key, value]) =>
        el("div", {}, el("dt", { textContent: key }), el("dd", { textContent: value }))));
    }
    metrics.hidden = !readings.length;
    const events = Array.isArray(task.log) ? task.log : [];
    const nextLogKey = JSON.stringify(events);
    if (nextLogKey !== logKey) {
      logKey = nextLogKey;
      log.replaceChildren(...[...events].reverse().map(([tick, text]) =>
        el("li", {}, el("span", { className: "mono", textContent: `${(Number(tick) / 60).toFixed(1)}s` }), text)));
    }
    eventList.hidden = !events.length;
  }

  client.addEventListener("topic", (ev) => {
    if (ev.detail.topic !== "tactical" || ev.detail.shipId !== client.activeShipId) return;
    const next = ev.detail.state;
    if (!next) return;
    if (snapshot && next.epoch !== snapshot.epoch) {
      watchGeneration += 1;
      pending = false;
      actionMessage = "";
      committedSerial = null;
    }
    snapshot = next;
    receivedAt = performance.now();
    if (snapshot.tactical?.serial !== previousTask?.serial ||
      snapshot.tactical?.state !== previousTask?.state) actionMessage = "";
    previousTask = snapshot.tactical;
    sync();
    card.dispatchEvent(new CustomEvent("watch-state", { detail: snapshot }));
  });
  client.addEventListener("connection", () => {
    receivedAt = -Infinity;
    committedSerial = null;
    sync();
  });
  client.addEventListener("principal", sync);
  client.addEventListener("ship-changed", () => {
    snapshot = null;
    previousTask = null;
    receivedAt = -Infinity;
    watchGeneration += 1;
    pending = false;
    committedSerial = null;
    actionMessage = "";
    sync();
    card.dispatchEvent(new CustomEvent("watch-state", { detail: null }));
  });
  window.setInterval(() => {
    if (lastFresh !== online()) sync();
  }, 250);
  sync();
  return card;
}
