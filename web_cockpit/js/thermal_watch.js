import { el } from "./ship_client.js";

const numeric = new Intl.NumberFormat("en", { maximumFractionDigits: 2 });
const coolantFormat = new Intl.NumberFormat("en", { maximumFractionDigits: 3 });
const quantity = (value, unit, format = numeric) => Number.isFinite(value) ? `${format.format(value)} ${unit}` : "—";

export function createThermalWatch() {
  const readingValues = new Map();
  const readings = el("dl", { className: "tactical-metrics" },
    ...["Stored heat", "Heat trend", "Coolant"].map((label) => {
      const value = el("dd");
      readingValues.set(label, value);
      return el("div", {}, el("dt", { textContent: label }), value);
    }));
  const canvas = el("canvas", {
    role: "img",
    "aria-label": "Stored heat by simulation tick. Diamonds mark logged events. Sample readings follow the plot.",
  });
  const chartScale = el("span", { className: "mono" });
  const chartTime = el("span", { className: "mono" });
  const chart = el("figure", { className: "thermal-chart" },
    canvas,
    el("figcaption", {}, chartScale, chartTime, el("span", { className: "thermal-marker" }, "◇ Marked event")));
  const noSamples = el("p", { className: "tactical-secondary", textContent: "Waiting for heat samples." });
  const sources = el("dl", { className: "thermal-sources" });
  const contributions = el("div", {},
    el("h5", { textContent: "Service contributions" }), sources);
  const events = el("ol", { className: "tactical-event-list" });
  const latest = el("div", {},
    el("h5", { textContent: "Latest marked events" }), events);
  const rows = el("tbody");
  const sampleDetails = el("details", { className: "tactical-help thermal-samples" },
    el("summary", { textContent: "Sample readings" }),
    el("table", {},
      el("thead", {},
        el("tr", {}, ...["Tick", "Stored heat", "Event"].map((header) =>
          el("th", { textContent: header, scope: "col" })))),
      rows));
  const panel = el("section", { className: "thermal-watch", hidden: true },
    el("h4", { className: "panel-title", textContent: "Thermal ledger" }),
    readings, chart, noSamples,
    el("details", { className: "tactical-help" },
      el("summary", { textContent: "How to read this loop" }),
      el("p", { className: "tactical-hint" },
        "Stored heat (MJ) uses up room for new work. A negative trend (MW) means cooling is freeing room. " +
        "Coolant (kg) is the fluid moving that heat. The sources below add up all heat received since departure. " +
        "Diamonds mark ship events. Open Sample readings to compare the exact tick.")),
    el("div", { className: "thermal-details" }, contributions, latest),
    sampleDetails);

  let dataKey = "";
  let history = [];
  let chartMax = 0;
  const observer = new ResizeObserver(draw);
  observer.observe(canvas);
  window.addEventListener("ssv3-palette", draw);

  function draw() {
    if (panel.hidden || !history.length) return;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return;
    const scale = Math.min(window.devicePixelRatio || 1, 3);
    const pixelsWide = Math.round(width * scale);
    const pixelsTall = Math.round(height * scale);
    if (canvas.width !== pixelsWide) canvas.width = pixelsWide;
    if (canvas.height !== pixelsTall) canvas.height = pixelsTall;
    const context = canvas.getContext("2d");
    if (!context) return;
    context.setTransform(scale, 0, 0, scale, 0, 0);
    context.clearRect(0, 0, width, height);

    const palette = getComputedStyle(panel);
    const margin = 7;
    const plotWidth = Math.max(1, width - 2 * margin);
    const plotHeight = Math.max(1, height - 2 * margin);
    const start = history[0][0];
    const end = history.at(-1)[0];
    const xAt = (tick) => end === start ? width / 2 : margin + (tick - start) / (end - start) * plotWidth;
    const yAt = (heat) => height - margin - heat / chartMax * plotHeight;

    context.strokeStyle = palette.getPropertyValue("--border-muted");
    context.lineWidth = 1;
    for (const fraction of [0, 0.5, 1]) {
      const y = yAt(chartMax * fraction);
      context.beginPath();
      context.moveTo(margin, y);
      context.lineTo(width - margin, y);
      context.stroke();
    }

    context.strokeStyle = palette.getPropertyValue("--accent-teal");
    context.lineWidth = 2;
    context.beginPath();
    history.forEach(([tick, heat], index) => {
      if (index === 0) context.moveTo(xAt(tick), yAt(heat));
      else context.lineTo(xAt(tick), yAt(heat));
    });
    context.stroke();
    if (history.length === 1) {
      context.fillStyle = context.strokeStyle;
      context.beginPath();
      context.arc(xAt(start), yAt(history[0][1]), 2.5, 0, Math.PI * 2);
      context.fill();
    }

    context.strokeStyle = palette.getPropertyValue("--accent-amber");
    for (const [tick, heat, marker] of history) {
      if (!marker) continue;
      const x = xAt(tick);
      const y = yAt(heat);
      context.setLineDash([2, 3]);
      context.lineWidth = 1;
      context.beginPath();
      context.moveTo(x, margin);
      context.lineTo(x, height - margin);
      context.stroke();
      context.setLineDash([]);
      context.lineWidth = 2;
      context.fillStyle = palette.getPropertyValue("--bg-panel");
      context.beginPath();
      context.moveTo(x, y - 5);
      context.lineTo(x + 5, y);
      context.lineTo(x, y + 5);
      context.lineTo(x - 5, y);
      context.closePath();
      context.fill();
      context.stroke();
    }
  }

  function update(data) {
    panel.hidden = !data;
    if (!data) {
      dataKey = "";
      return;
    }
    const nextKey = JSON.stringify(data);
    if (dataKey === nextKey) return;
    dataKey = nextKey;
    const { stored_mj, capacity_mj, trend_mw, coolant_kg } = data;
    readingValues.get("Stored heat").textContent = Number.isFinite(capacity_mj) ?
      `${quantity(stored_mj, "MJ")} / ${quantity(capacity_mj, "MJ")}` : quantity(stored_mj, "MJ");
    const trend = trend_mw > 0 ? "Rising" : trend_mw < 0 ? "Falling" : "Steady";
    readingValues.get("Heat trend").textContent = Number.isFinite(trend_mw) ?
      `${trend} · ${trend_mw > 0 ? "+" : ""}${quantity(trend_mw, "MW")}` : "—";
    readingValues.get("Coolant").textContent = quantity(coolant_kg, "kg", coolantFormat);

    history = (data.history || []).filter(([tick, heat]) => Number.isFinite(tick) && Number.isFinite(heat))
      .sort(([a], [b]) => a - b);
    chartMax = Math.max(1, capacity_mj || 0, ...history.map(([, heat]) => heat));
    chart.hidden = !history.length;
    noSamples.hidden = Boolean(history.length);
    sampleDetails.hidden = !history.length;
    chartScale.textContent = `Heat · 0–${numeric.format(chartMax)} MJ`;
    chartTime.textContent = history.length ? `T${history[0][0]}–T${history.at(-1)[0]}` : "";
    rows.replaceChildren(...[...history].reverse().map(([tick, heat, marker]) =>
      el("tr", {}, el("th", { scope: "row", textContent: tick }),
        el("td", { textContent: quantity(heat, "MJ") }), el("td", { textContent: marker ? "Recorded" : "—" }))));

    const entries = data.sources || [];
    contributions.hidden = !entries.length;
    sources.replaceChildren(...entries.flatMap(([label, heat]) =>
      [el("dt", { textContent: label }), el("dd", { textContent: quantity(heat, "MJ") })]));
    const signatures = data.events || [];
    latest.hidden = !signatures.length;
    events.replaceChildren(...[...signatures].reverse().map(([tick, label]) =>
      el("li", {}, el("span", { className: "mono", textContent: `T${tick}` }), label)));
    draw();
  }

  return { panel, update };
}
