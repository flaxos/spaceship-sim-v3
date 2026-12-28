"""Physics-grounded stealth signature & faction port-consequence model (Track G · F-03, ADR-158).

Pure read-only helpers connecting ship thermodynamics/drive state to stealth evasion,
pirate/customs encounters, and persistent faction heat consequences:
  - `running_cold`: radiators retracted, main drive cut (`<= 1.0 N`), heatsink `< 950 K`.
  - `port_status`: `CLEAR` (`0..19`), `WATCHLIST` (`20..59`, `+15%` tariff surcharge),
    `DENIED` (`>= 60`, docking refused until amnesty settled).
"""
from __future__ import annotations

from typing import Any

HEAT_WATCHLIST_THRESHOLD = 20
HEAT_DENIED_THRESHOLD = 60
WATCHLIST_TARIFF_SURCHARGE_PCT = 15
COLD_DRIVE_TEMP_LIMIT_K = 950.0
COLD_DRIVE_TEMP_LIMIT_K_STEALTH = 1100.0


def compute_ship_stealth_profile(node: Any, actor: Any | None = None) -> dict[str, Any]:
    """Compute a ship's real-time infrared/transponder signature from authoritative state."""
    if node is None:
        return {
            "signature_level": "COLD",
            "running_cold": True,
            "radiator_deployed": False,
            "delivered_thrust_n": 0.0,
            "drive_temp_k": 300.0,
            "iff_mode": "COALITION",
            "signature_multiplier": 1.0,
            "stealth_hull_bonus": False,
            "status_text": "Running Cold — No Active Drive Signature",
        }
    eng = getattr(node, "engineering", None)
    rad_dep = bool(getattr(eng, "radiator_deployed", True)) if eng is not None else True
    temp_k = float(getattr(eng, "drive_temp_k", 300.0) or 300.0) if eng is not None else 300.0
    thrust_n = float(getattr(node, "last_delivered_thrust_n", 0.0) or 0.0)
    sig_mult = 1.0
    if actor is not None:
        if hasattr(actor, "radiator_deployed"):
            rad_dep = bool(actor.radiator_deployed)
        if hasattr(actor, "delivered_thrust_n"):
            thrust_n = max(thrust_n, float(actor.delivered_thrust_n or 0.0))
        elif hasattr(actor, "systems") and hasattr(actor.systems, "drive_temp_k"):
            temp_k = max(temp_k, float(actor.systems.drive_temp_k or 0.0))
        if hasattr(actor, "systems"):
            sig_mult = max(0.15, min(3.0, float(getattr(actor.systems, "signature_multiplier", 1.0) or 1.0)))
    iff_mode = str(getattr(actor, "iff_mode", "COALITION") if actor is not None else "COALITION").upper()
    stealth_bonus = sig_mult <= 0.55
    cold_limit_k = COLD_DRIVE_TEMP_LIMIT_K_STEALTH if stealth_bonus else COLD_DRIVE_TEMP_LIMIT_K

    running_cold = (not rad_dep) and (thrust_n <= 1.0) and (temp_k < cold_limit_k)
    if running_cold:
        sig_lvl = "COLD"
        txt = (
            "Stealth Hull Running Cold — Deep Cryo-Sink Active"
            if stealth_bonus
            else "Running Cold — Radiators Retracted, Drive Cut"
        )
    elif thrust_n > 1.0 or temp_k >= cold_limit_k:
        sig_lvl = "TORCH_HOT"
        txt = "Torch Plume Visible — Cut Drive & Retract Radiators to Go Cold"
    else:
        sig_lvl = "LOW"
        txt = (
            "Low-Observable Hull — Retract Radiators to Run Fully Cold"
            if stealth_bonus
            else "Low Signature — Retract Radiators to Run Fully Cold"
        )

    return {
        "signature_level": sig_lvl,
        "running_cold": bool(running_cold),
        "radiator_deployed": bool(rad_dep),
        "delivered_thrust_n": round(thrust_n, 2),
        "drive_temp_k": round(temp_k, 1),
        "iff_mode": iff_mode,
        "signature_multiplier": round(sig_mult, 2),
        "stealth_hull_bonus": bool(stealth_bonus),
        "status_text": txt,
    }


def port_consequence_for_heat(heat: int) -> dict[str, Any]:
    """Map persistent `(account_id, faction_id)` heat (`0..100`) to port access & tariff rules."""
    h = max(0, min(100, int(heat)))
    if h >= HEAT_DENIED_THRESHOLD:
        status = "DENIED"
        surcharge_pct = WATCHLIST_TARIFF_SURCHARGE_PCT
        amnesty_cr = max(100.0, float(h * 10))
        note = "Docking refused due to hostile heat — settle amnesty fine to restore port access."
    elif h >= HEAT_WATCHLIST_THRESHOLD:
        status = "WATCHLIST"
        surcharge_pct = WATCHLIST_TARIFF_SURCHARGE_PCT
        amnesty_cr = max(100.0, float(h * 10))
        note = f"Port watchlist active (+{surcharge_pct}% tariff surcharge). Pay amnesty to clear."
    else:
        status = "CLEAR"
        surcharge_pct = 0
        amnesty_cr = 0.0
        note = "Clear port access — standard berth tariffs apply."
    return {
        "heat": h,
        "port_status": status,
        "tariff_surcharge_pct": surcharge_pct,
        "amnesty_cr": amnesty_cr,
        "note": note,
    }
