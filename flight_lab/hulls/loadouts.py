"""Declarative drydock loadout presets adjusting hull mass, inertia, caps, EW, and ordnance."""

from __future__ import annotations

import copy


LOADOUT_PRESETS = {
    "standard": {
        "title": "Standard Baseline Fit",
        "dry_mass_delta_kg": 0.0,
        "inertia_scale": 1.0,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 0.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.0,
    },
    "aux_fuel_tank": {
        "title": "Auxiliary Deuterium Tank",
        "dry_mass_delta_kg": 140.0,
        "inertia_scale": 1.08,
        "main_fuel_cap_delta_kg": 120.0,
        "rcs_fuel_cap_delta_kg": 30.0,
        "cargo_cap_delta_kg": 0.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.0,
    },
    "cargo_pod": {
        "title": "External Salvage Cargo Pod",
        "dry_mass_delta_kg": 180.0,
        "inertia_scale": 1.12,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 400.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.0,
    },
    "passenger_cabins": {
        "title": "Pressurized Passenger Cabin Module (2nd Class)",
        "dry_mass_delta_kg": 160.0,
        "inertia_scale": 1.07,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": -300.0,
        "hab_berths_delta": 8,
        "cabin_class_override": "SECOND_CLASS",
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.05,
    },
    "steerage_bunks": {
        "title": "Bulk Steerage Bunk Module (3rd Class)",
        "dry_mass_delta_kg": 220.0,
        "inertia_scale": 1.10,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": -450.0,
        "hab_berths_delta": 16,
        "cabin_class_override": "THIRD_CLASS",
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.06,
    },
    "luxury_staterooms": {
        "title": "Executive First-Class Stateroom Suite (1st Class)",
        "dry_mass_delta_kg": 240.0,
        "inertia_scale": 1.09,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": -350.0,
        "hab_berths_delta": 4,
        "cabin_class_override": "FIRST_CLASS",
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.10,
    },
    "mining_laser_rig": {
        "title": "Multi-Beam Industrial Mining Laser Rig",
        "dry_mass_delta_kg": 210.0,
        "inertia_scale": 1.09,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 0.0,
        "mining_yield_delta": 1.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.35,
    },
    "cryo_stealth_baffles": {
        "title": "Cryo-Sink & Radar-Absorbent Stealth Baffles",
        "dry_mass_delta_kg": 150.0,
        "inertia_scale": 1.06,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": -100.0,
        "signature_scale": 0.55,
        "heatsink_max_k_delta": 120.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 2,
        "avionics_mw_delta": 0.10,
    },
    "survey_sensor_pod": {
        "title": "Deep-Sol Multi-Spectral Survey & Probe Pod",
        "dry_mass_delta_kg": 120.0,
        "inertia_scale": 1.05,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": -80.0,
        "sensor_range_scale": 1.45,
        "probe_ammo_cap_delta": 4,
        "science_lab_tier_delta": 1,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.18,
    },
    "jammer_pod": {
        "title": "Wideband EM/IR EW Pod",
        "dry_mass_delta_kg": 90.0,
        "inertia_scale": 1.04,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 0.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 6,
        "jammer_mw": 0.85,
        "avionics_mw_delta": 0.15,
    },
    "heavy_rail": {
        "title": "High-Impulse Rail Capacitor & Sabot Drum",
        "requires_hardpoint": "railguns",
        "dry_mass_delta_kg": 260.0,
        "inertia_scale": 1.15,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 0.0,
        "railgun_ammo_cap_delta": 12,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "railgun_damage": 0.85,
        "railgun_recoil_ns": 220.0,
        "avionics_mw_delta": 0.50,
    },
    "torp_salvo_rack": {
        "title": "Conformal Torpedo Salvo Rack",
        "requires_hardpoint": "torpedo_tubes",
        "dry_mass_delta_kg": 210.0,
        "inertia_scale": 1.10,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 0.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 6,
        "torpedo_tubes_delta": 2,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.20,
    },
    "rocket_pod": {
        "title": "Unguided 70mm Salvo Rocket Pod",
        "requires_hardpoint": "pd_turrets",
        "requires_min_count": 1,
        "dry_mass_delta_kg": 95.0,
        "inertia_scale": 1.04,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 0.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.05,
        "ordnance_family": "rocket",
        "ordnance_variant": "unguided",
        "ordnance_ammo_cap": 16,
    },
    "guided_missile_rack": {
        "title": "Guided Interceptor Missile Rack",
        "requires_hardpoint": "torpedo_tubes",
        "requires_min_count": 1,
        "dry_mass_delta_kg": 130.0,
        "inertia_scale": 1.06,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 0.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.12,
        "ordnance_family": "missile",
        "ordnance_variant": "guided",
        "ordnance_ammo_cap": 10,
    },
    "smart_torp_bay": {
        "title": "Smart Retargeting Torpedo Bay",
        "requires_hardpoint": "torpedo_tubes",
        "requires_min_count": 1,
        "dry_mass_delta_kg": 165.0,
        "inertia_scale": 1.08,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 0.0,
        "railgun_ammo_cap_delta": 0,
        "torpedo_ammo_cap_delta": 4,
        "torpedo_tubes_delta": 1,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.25,
        "ordnance_family": "torpedo",
        "ordnance_variant": "smart",
    },
    "gimbal_rail": {
        "title": "12-Deg Tracking-Gimbal Twin-Rail Mount",
        "requires_hardpoint": "railguns",
        "requires_min_count": 2,
        "dry_mass_delta_kg": 190.0,
        "inertia_scale": 1.11,
        "main_fuel_cap_delta_kg": 0.0,
        "rcs_fuel_cap_delta_kg": 0.0,
        "cargo_cap_delta_kg": 0.0,
        "railgun_ammo_cap_delta": 8,
        "torpedo_ammo_cap_delta": 0,
        "torpedo_tubes_delta": 0,
        "cm_racks_delta": 0,
        "avionics_mw_delta": 0.35,
        "weapon_mount": "TRACKING_GIMBAL",
        "weapon_gimbal_deg": 12.0,
    },
}
VALID_LOADOUTS = tuple(LOADOUT_PRESETS.keys())


def get_loadout_preset(loadout_id: str | None) -> dict | None:
    """Resolve stock loadout preset or Creation Suite custom overlay loadout."""
    lid = str(loadout_id or "standard").strip().lower()
    if lid in LOADOUT_PRESETS:
        return LOADOUT_PRESETS[lid]
    from ..creation.registry import get_content_registry
    return get_content_registry().get_custom_loadout(lid)


def is_valid_loadout(loadout_id: str | None) -> bool:
    return get_loadout_preset(loadout_id) is not None


def list_all_loadouts() -> tuple[str, ...]:
    from ..creation.registry import get_content_registry
    return VALID_LOADOUTS + get_content_registry().list_custom_loadout_ids()


def apply_loadout_to_hull(hull_dict: dict, loadout_id: str | None) -> dict:
    """Return a copy of `hull_dict` with validated drydock loadout modifiers applied."""
    lid = str(loadout_id or "standard").lower()
    preset = get_loadout_preset(lid)
    if preset is None:
        raise ValueError(f"unknown_loadout:{loadout_id}")

    out = copy.deepcopy(hull_dict)
    hp = dict(out.get("hardpoints") or {})
    req_hp = preset.get("requires_hardpoint")
    req_min = int(preset.get("requires_min_count", 1))
    if req_hp and int(hp.get(req_hp, 0)) < req_min:
        raise ValueError(f"loadout_incompatible_hull:{lid}")

    out["loadout_id"] = lid
    out["dry_mass_kg"] = round(float(out.get("dry_mass_kg", 850.0)) + float(preset["dry_mass_delta_kg"]), 2)
    iscale = float(preset["inertia_scale"])
    inertia = out.get("inertia_diag_kg_m2", [420.0, 950.0, 950.0])
    out["inertia_diag_kg_m2"] = [round(float(x) * iscale, 2) for x in inertia]
    out["main_fuel_cap_kg"] = round(float(out.get("main_fuel_cap_kg", 120.0)) + float(preset["main_fuel_cap_delta_kg"]), 2)
    out["rcs_fuel_cap_kg"] = round(float(out.get("rcs_fuel_cap_kg", 30.0)) + float(preset["rcs_fuel_cap_delta_kg"]), 2)
    out["cargo_cap_kg"] = round(max(50.0, float(out.get("cargo_cap_kg", 200.0)) + float(preset["cargo_cap_delta_kg"])), 2)
    from .schema import (
        CABIN_CLASS_RANK,
        hull_cabin_class,
        hull_hab_berths,
        hull_mining_yield_multiplier,
        hull_sensor_range_multiplier,
        hull_signature_multiplier,
    )
    out["hab_berths"] = max(0, int(hull_hab_berths(out)) + int(preset.get("hab_berths_delta", 0)))
    base_cls = hull_cabin_class(out)
    ov_cls = str(preset.get("cabin_class_override") or "").strip().upper()
    if ov_cls in CABIN_CLASS_RANK:
        # Fitting a cabin module sets the ship's certified cabin class (never downgrades a luxury yacht unless explicitly fitting steerage)
        out["cabin_class"] = ov_cls
    else:
        out["cabin_class"] = base_cls
    out["signature_multiplier"] = round(
        max(0.15, min(3.0, hull_signature_multiplier(out) * float(preset.get("signature_scale", 1.0)))),
        3,
    )
    out["sensor_range_multiplier"] = round(
        max(0.5, min(3.0, hull_sensor_range_multiplier(out) * float(preset.get("sensor_range_scale", 1.0)))),
        3,
    )
    out["mining_yield_multiplier"] = round(
        max(0.5, min(5.0, hull_mining_yield_multiplier(out) + float(preset.get("mining_yield_delta", 0.0)))),
        3,
    )
    if float(preset.get("heatsink_max_k_delta", 0.0)):
        out["heatsink_max_k"] = round(float(out.get("heatsink_max_k", 550.0)) + float(preset["heatsink_max_k_delta"]), 1)
    if int(preset.get("probe_ammo_cap_delta", 0)):
        out["probe_ammo_cap"] = max(0, int(out.get("probe_ammo_cap", 2)) + int(preset["probe_ammo_cap_delta"]))
    if int(preset.get("science_lab_tier_delta", 0)):
        out["science_lab_tier"] = max(0, int(out.get("science_lab_tier", 0)) + int(preset["science_lab_tier_delta"]))
    out["railgun_ammo_cap"] = max(0, int(out.get("railgun_ammo_cap", 0)) + int(preset["railgun_ammo_cap_delta"]))
    out["torpedo_ammo_cap"] = max(0, int(out.get("torpedo_ammo_cap", 0)) + int(preset["torpedo_ammo_cap_delta"]))

    hp["torpedo_tubes"] = max(0, int(hp.get("torpedo_tubes", 0)) + int(preset["torpedo_tubes_delta"]))
    hp["cm_racks"] = max(0, int(hp.get("cm_racks", 0)) + int(preset["cm_racks_delta"]))
    out["hardpoints"] = hp

    out["avionics_mw"] = round(float(out.get("avionics_mw", 0.5)) + float(preset["avionics_mw_delta"]), 3)
    if "jammer_mw" in preset:
        out["jammer_mw"] = float(preset["jammer_mw"])
    if "railgun_damage" in preset:
        out["railgun_damage"] = float(preset["railgun_damage"])
    if "railgun_recoil_ns" in preset:
        out["railgun_recoil_ns"] = float(preset["railgun_recoil_ns"])
    out["weapon_mount"] = str(preset.get("weapon_mount", out.get("weapon_mount", "FIXED_FORWARD")))
    out["weapon_gimbal_deg"] = float(preset.get("weapon_gimbal_deg", out.get("weapon_gimbal_deg", 0.0)))
    out["ordnance_family"] = str(preset.get("ordnance_family", out.get("ordnance_family", "")))
    out["ordnance_variant"] = str(preset.get("ordnance_variant", out.get("ordnance_variant", "")))
    out["ordnance_ammo_cap"] = max(0, int(preset.get("ordnance_ammo_cap", out.get("ordnance_ammo_cap", 0))))
    return out
