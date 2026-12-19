"""Authoritative Crew Acceleration Envelope & Burn Cap Policy (Flight Audit P1, F2.1-F2.3).

Single source of truth shared by planning (brachistochrone, intra-SOI, interplanetary),
autonomous execution (all five burn executors), proximity assists, and PU engineering.
Does NOT alter hardware propulsion specs in propulsion.py.
"""
from __future__ import annotations

import math
from typing import Any

G0_MPS2 = 9.80665

# Sustained / opt-in crew acceleration envelopes (strictly axial +X eyeballs-in above 0.3 G)
CREW_ENVELOPE_BANDS: dict[str, dict[str, Any]] = {
    "COMFORT": {
        "max_g": 1.0,
        "sustained_g": 1.0,
        "max_duration_s": None,         # indefinite sustained comfort (zero net stress accumulation)
        "opt_in_required": False,
        "axial_only_above_g": 0.3,
        "slew_throttle_gate_deg": 12.0,
    },
    "HARD_BURN": {
        "max_g": 1.8,
        "sustained_g": 1.0,
        "max_duration_s": 840.0,        # bounded high-G window before crew G-LOC threshold
        "opt_in_required": True,
        "axial_only_above_g": 0.3,
        "slew_throttle_gate_deg": 8.0,
    },
    "EMERGENCY": {
        "max_g": 2.5,
        "sustained_g": 1.0,
        "max_duration_s": 270.0,        # short combat/abort burst bounded by drive/hull max & stress
        "opt_in_required": True,
        "axial_only_above_g": 0.3,
        "slew_throttle_gate_deg": 6.0,
    },
}

DEFAULT_CREW_G_BAND = "COMFORT"

# Profile acceleration caps for short ballistic impulse burns (bounded further by band max_g)
BALLISTIC_PROFILE_MAX_G: dict[str, float] = {
    "FAST": 1.0,
    "BALANCED": 0.85,
    "FUEL_SAVER": 0.70,
    "LOW_G": 0.35,
    "LOW_SIG": 0.25,
    "CONTINUOUS_BURN": 1.0,
}

# Realistic RCS slew rate for autonomy throttle-down reorientations (rad/s, ~25.8 deg/s)
AUTONOMY_SLEW_RATE_RAD_S = 0.45


def normalize_crew_g_band(raw_band: Any) -> str | None:
    """Return canonical band name ('COMFORT' | 'HARD_BURN' | 'EMERGENCY') or None if invalid."""
    if raw_band is None:
        return DEFAULT_CREW_G_BAND
    if not isinstance(raw_band, str):
        return None
    b = raw_band.strip().upper()
    if not b:
        return DEFAULT_CREW_G_BAND
    return b if b in CREW_ENVELOPE_BANDS else None


def band_spec(band: str) -> dict[str, Any]:
    return CREW_ENVELOPE_BANDS[band if band in CREW_ENVELOPE_BANDS else DEFAULT_CREW_G_BAND]


def resolve_crew_g_cap(
    *,
    crew_g_band: str = DEFAULT_CREW_G_BAND,
    max_crew_g: float | None = None,
    profile_cap_g: float | None = None,
) -> float:
    """Resolve effective hard acceleration ceiling (G) honoring both band and profile caps."""
    spec = band_spec(crew_g_band)
    cap_g = float(spec["max_g"])
    if max_crew_g is not None and math.isfinite(float(max_crew_g)) and float(max_crew_g) > 0.0:
        cap_g = min(cap_g, float(max_crew_g))
    if profile_cap_g is not None and math.isfinite(float(profile_cap_g)) and float(profile_cap_g) > 0.0:
        cap_g = min(cap_g, float(profile_cap_g))
    return max(0.01, cap_g)


def crew_stress_rate_per_s(accel_g: float, max_safe_g: float = 1.0) -> float:
    """Return signed crew_stress rate (1/s): positive above max_safe_g, negative (recovery) at or below."""
    eff_safe = max(0.1, float(max_safe_g))
    a_g = max(0.0, float(accel_g))
    if a_g > eff_safe + 1e-6:
        excess = a_g - eff_safe
        return 0.00045 * excess + 0.00125 * (excess * excess)
    return -0.0025 if a_g <= 0.31 else -0.0010


def max_sustained_high_g_duration_s(accel_g: float, max_safe_g: float = 1.0, stress_budget: float = 0.85) -> float:
    """Return safe burn duration (s) before cumulative crew stress reaches `stress_budget`."""
    rate = crew_stress_rate_per_s(accel_g, max_safe_g=max_safe_g)
    if rate <= 0.0:
        return math.inf
    return max(1.0, float(stress_budget) / rate)


def slew_gate_deg_for_band(crew_g_band: str) -> float:
    return float(band_spec(crew_g_band)["slew_throttle_gate_deg"])
