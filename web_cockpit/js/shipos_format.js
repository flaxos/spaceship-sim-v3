// Spaceship Sim V3 — ShipOS STE-300 Boundary-Safe Unit & Authority Formatter (A10.2)
// Mirrors cockpit/shipos_format.gd 1:1. Uses nonbreaking spaces (\u00A0) between
// numeric values and SI symbols, never reports 0 for unknown telemetry, and never
// rounds a value across a safety threshold into the safe region.

export const NBSP = "\u00A0";

export function isFiniteNumber(v) {
  return typeof v === "number" && Number.isFinite(v);
}

/**
 * Format a finite number with boundary-safe rounding relative to a threshold.
 * - mode === "max_safe": safe region is value <= limit (e.g. closing speed < 0.5 m/s).
 *   If value > limit, rounds UP (ceil) so 0.504 never displays as 0.50!
 * - mode === "min_safe": safe region is value >= limit (e.g. fuel >= 40 kg).
 *   If value < limit, rounds DOWN (floor) so 39.96 never displays as 40.0!
 */
export function formatThresholdAware(value, decimals = 1, limit = null, mode = "max_safe") {
  if (!isFiniteNumber(value)) return "—";
  const factor = Math.pow(10, Math.max(0, decimals));
  let rounded = Math.round(value * factor) / factor;
  if (isFiniteNumber(limit)) {
    if (mode === "max_safe" && value > limit && rounded <= limit) {
      rounded = Math.ceil(value * factor) / factor;
    } else if (mode === "min_safe" && value < limit && rounded >= limit) {
      rounded = Math.floor(value * factor) / factor;
    }
  }
  return rounded.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

export function formatMassKg(kg, { decimals = 0, limit = null, mode = "min_safe" } = {}) {
  if (!isFiniteNumber(kg)) return "—";
  return `${formatThresholdAware(kg, decimals, limit, mode)}${NBSP}kg`;
}

export function formatSpeed(val, unit = "m/s", { decimals = 1, limit = null, mode = "max_safe" } = {}) {
  if (!isFiniteNumber(val)) return "—";
  return `${formatThresholdAware(val, decimals, limit, mode)}${NBSP}${unit}`;
}

export function formatCredits(cr) {
  if (!isFiniteNumber(cr)) return "—";
  const rounded = Math.round(cr);
  return `${rounded.toLocaleString("en-US")}${NBSP}Cr`;
}

export function formatAngle(deg, decimals = 0) {
  if (!isFiniteNumber(deg)) return "—";
  return `${formatThresholdAware(deg, decimals)}°`;
}

export function formatPercent(pct, decimals = 0) {
  if (!isFiniteNumber(pct)) return "—";
  return `${formatThresholdAware(pct, decimals)}%`;
}

export function formatPressure(kpa, decimals = 1) {
  if (!isFiniteNumber(kpa)) return "—";
  return `${formatThresholdAware(kpa, decimals)}${NBSP}kPa`;
}

export function formatTemp(kelvin, decimals = 0) {
  if (!isFiniteNumber(kelvin)) return "—";
  return `${formatThresholdAware(kelvin, decimals)}${NBSP}K`;
}

export function formatDuration(totalSeconds) {
  if (!isFiniteNumber(totalSeconds) || totalSeconds < 0) return "—";
  const s = Math.round(totalSeconds);
  if (s < 60) return `${s}${NBSP}s`;
  const days = Math.floor(s / 86400);
  const hours = Math.floor((s % 86400) / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const remS = s % 60;
  if (days > 0) return `${days}${NBSP}d ${String(hours).padStart(2, "0")}${NBSP}h`;
  if (hours > 0) return `${hours}${NBSP}h ${String(mins).padStart(2, "0")}${NBSP}min`;
  return remS > 0 ? `${mins}${NBSP}min ${String(remS).padStart(2, "0")}${NBSP}s` : `${mins}${NBSP}min`;
}

export function formatAuthority(source, ageSeconds = null) {
  switch (source) {
    case "server":
      return { text: "[ACTUAL]", spoken: "actual", authority: "server" };
    case "estimate":
      return { text: "[EST.]", spoken: "estimated", authority: "estimate" };
    case "stale": {
      const age = isFiniteNumber(ageSeconds) ? Math.max(0, Math.round(ageSeconds)) : null;
      const text = age === null ? "Stale" : `Stale · Age ${age}${NBSP}s`;
      return { text, spoken: age === null ? "stale data" : `stale data, age ${age} seconds`, authority: "stale" };
    }
    case "demo":
      return { text: "Simulated", spoken: "simulated reference data", authority: "demo" };
    default:
      return { text: "Unknown", spoken: "unknown source", authority: "unknown" };
  }
}
