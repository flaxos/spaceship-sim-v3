"""Authoritative combat, stealth & economy balance tables and difficulty presets (Sprint 35 / ADR-039)."""
from __future__ import annotations

VALID_DIFFICULTIES = ("rookie", "spacer", "belter_hardcore")

DIFFICULTY_PRESETS = {
    "rookie": {
        "title": "Rookie Spacer",
        "incoming_damage_scale": 0.70,
        "outgoing_damage_scale": 1.20,
        "hostile_cooldown_scale": 1.35,
        "sensor_range_scale": 1.15,
        "payout_scale": 1.25,
        "g_stress_scale": 0.75,
    },
    "spacer": {
        "title": "Belt Spacer (Canonical)",
        "incoming_damage_scale": 1.0,
        "outgoing_damage_scale": 1.0,
        "hostile_cooldown_scale": 1.0,
        "sensor_range_scale": 1.0,
        "payout_scale": 1.0,
        "g_stress_scale": 1.0,
    },
    "belter_hardcore": {
        "title": "Hardcore Belt Spacer",
        "incoming_damage_scale": 1.30,
        "outgoing_damage_scale": 0.90,
        "hostile_cooldown_scale": 0.80,
        "sensor_range_scale": 0.88,
        "payout_scale": 1.40,
        "g_stress_scale": 1.25,
    },
}

# Target survivability & detection calibration anchors across all 6 hulls
HULL_BALANCE_TARGETS = {
    "kestrel_recon": {"role": "Stealth Scout", "dark_ir_max_m": 1600.0},
    "lab_courier": {"role": "Blockade Runner", "dark_ir_max_m": 1900.0},
    "heavy_tug": {"role": "Salvage Tender", "dark_ir_max_m": 2200.0},
    "corvette_escort": {"role": "Fast Escort", "dark_ir_max_m": 2100.0},
    "morrigan_patrol": {"role": "Patrol Interceptor", "dark_ir_max_m": 1950.0},
    "bastion_gunship": {"role": "Siege Gunship", "dark_ir_max_m": 2600.0},
}


def get_difficulty(name: str | None, *, attribute_pack: dict | None = None) -> tuple[str, dict]:
    key = str(name or "spacer").strip().lower()
    if key not in DIFFICULTY_PRESETS:
        raise ValueError(f"unknown difficulty {name!r}; expected one of {VALID_DIFFICULTIES}")
    out = dict(DIFFICULTY_PRESETS[key])
    if isinstance(attribute_pack, dict):
        ov = (attribute_pack.get("difficulty_presets") or {}).get(key)
        if isinstance(ov, dict):
            for k in (
                "title",
                "incoming_damage_scale",
                "outgoing_damage_scale",
                "hostile_cooldown_scale",
                "sensor_range_scale",
                "payout_scale",
                "g_stress_scale",
            ):
                if k in ov:
                    out[k] = str(ov[k]) if k == "title" else float(ov[k])
    return key, out
