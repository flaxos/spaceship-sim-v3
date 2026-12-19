"""Declarative schemas, stock baselines & physical conservation validators for Custom Weapons, Ordnance & Rotary PDCs (CS-01 · ADR-095)."""
from __future__ import annotations

import copy
import math
import re
from typing import Any

from ..motion import normalize

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,47}$")

VALID_WEAPON_KINDS = frozenset({"RAILGUN", "ORDNANCE"})
VALID_MOUNT_TYPES = frozenset({"FIXED_FORWARD", "TRACKING_GIMBAL"})
VALID_ORDNANCE_FAMILIES = frozenset({"rocket", "missile", "torpedo"})
VALID_ORDNANCE_VARIANTS = frozenset({"unguided", "guided", "smart"})

STOCK_WEAPONS: dict[str, dict[str, Any]] = {
    "stock_railgun_standard": {
        "weapon_id": "stock_railgun_standard",
        "kind": "RAILGUN",
        "title": "Nariman V-6000 Fixed Railgun",
        "mount_type": "FIXED_FORWARD",
        "gimbal_deg": 0.0,
        "projectile_mass_kg": 0.030,
        "muzzle_velocity_mps": 6000.0,
        "charge_ticks": 35,
        "capacitor_draw_mj": 2.5,
        "waste_heat_mj": 0.6,
        "recoil_ns": 180.0,
        "subsystem_damage": 0.65,
        "ammo_unit_mass_kg": 0.25,
        "is_stock": True,
    },
    "stock_railgun_heavy": {
        "weapon_id": "stock_railgun_heavy",
        "kind": "RAILGUN",
        "title": "Faraday Heavy Sabot Railgun",
        "mount_type": "FIXED_FORWARD",
        "gimbal_deg": 0.0,
        "projectile_mass_kg": 0.0367,
        "muzzle_velocity_mps": 6000.0,
        "charge_ticks": 35,
        "capacitor_draw_mj": 3.2,
        "waste_heat_mj": 0.9,
        "recoil_ns": 220.0,
        "subsystem_damage": 0.85,
        "ammo_unit_mass_kg": 0.35,
        "is_stock": True,
    },
    "stock_railgun_gimbal_twin": {
        "weapon_id": "stock_railgun_gimbal_twin",
        "kind": "RAILGUN",
        "title": "Bastion 12-Deg Tracking-Gimbal Twin Rail",
        "mount_type": "TRACKING_GIMBAL",
        "gimbal_deg": 12.0,
        "projectile_mass_kg": 0.0317,
        "muzzle_velocity_mps": 6000.0,
        "charge_ticks": 24,
        "capacitor_draw_mj": 2.8,
        "waste_heat_mj": 0.8,
        "recoil_ns": 190.0,
        "subsystem_damage": 0.68,
        "ammo_unit_mass_kg": 0.30,
        "is_stock": True,
    },
    "stock_ordnance_rocket_pod": {
        "weapon_id": "stock_ordnance_rocket_pod",
        "kind": "ORDNANCE",
        "title": "70mm Unguided Salvo Rocket Pod",
        "ordnance_family": "rocket",
        "ordnance_variant": "unguided",
        "ammo_cap": 16,
        "dry_mass_delta_kg": 95.0,
        "avionics_mw_delta": 0.05,
        "is_stock": True,
    },
    "stock_ordnance_missile_rack": {
        "weapon_id": "stock_ordnance_missile_rack",
        "kind": "ORDNANCE",
        "title": "Guided Interceptor Missile Rack",
        "ordnance_family": "missile",
        "ordnance_variant": "guided",
        "ammo_cap": 10,
        "dry_mass_delta_kg": 130.0,
        "avionics_mw_delta": 0.12,
        "is_stock": True,
    },
    "stock_ordnance_smart_torp": {
        "weapon_id": "stock_ordnance_smart_torp",
        "kind": "ORDNANCE",
        "title": "Smart Retargeting Torpedo Bay",
        "ordnance_family": "torpedo",
        "ordnance_variant": "smart",
        "ammo_cap": 6,
        "dry_mass_delta_kg": 165.0,
        "avionics_mw_delta": 0.25,
        "is_stock": True,
    },
}

STOCK_PDCS: dict[str, dict[str, Any]] = {
    "stock_pdc_40mm_nariman": {
        "pdc_id": "stock_pdc_40mm_nariman",
        "title": "Nariman 40mm Rotary Point-Defense Cannon",
        "caliber_mm": 40,
        "tracer_speed_mps": 2400.0,
        "slew_rate_deg_s": 240.0,
        "intercept_range_m": 900.0,
        "manual_flak_range_m": 1150.0,
        "strafe_range_m": 1500.0,
        "fire_cone_deg": 8.0,
        "arc_cos_limit": -0.15,
        "burst_power_mw": 0.25,
        "bursts_per_turret": 24,
        "strafe_damage": 0.14,
        "is_stock": True,
    },
    "stock_pdc_30mm_viper": {
        "pdc_id": "stock_pdc_30mm_viper",
        "title": "Viper 30mm High-Slew Interceptor CIWS",
        "caliber_mm": 30,
        "tracer_speed_mps": 2750.0,
        "slew_rate_deg_s": 320.0,
        "intercept_range_m": 1050.0,
        "manual_flak_range_m": 1250.0,
        "strafe_range_m": 1350.0,
        "fire_cone_deg": 6.5,
        "arc_cos_limit": -0.12,
        "burst_power_mw": 0.30,
        "bursts_per_turret": 30,
        "strafe_damage": 0.11,
        "is_stock": True,
    },
}


def _finite_num(val: Any) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


def _check_range(val: Any, lo: float, hi: float, field_name: str) -> float:
    if not _finite_num(val):
        raise ValueError(f"invalid_number:{field_name}")
    f = float(val)
    if f < lo or f > hi:
        raise ValueError(f"out_of_bounds:{field_name}:{f}_not_in_[{lo},{hi}]")
    return f


def validate_identifier(raw_id: Any, label: str = "id") -> str:
    s = str(raw_id or "").strip().lower()
    if not ID_PATTERN.match(s):
        raise ValueError(f"invalid_{label}:{raw_id!r}_must_match_[a-z][a-z0-9_]{{2,47}}")
    return s


def validate_weapon_spec(data: dict[str, Any]) -> dict[str, Any]:
    """Validate declarative Railgun or Ordnance specification enforcing momentum & energy conservation."""
    if not isinstance(data, dict):
        raise ValueError("weapon_spec_must_be_object")
    wid = validate_identifier(data.get("weapon_id"), "weapon_id")
    kind = str(data.get("kind") or "RAILGUN").strip().upper()
    if kind not in VALID_WEAPON_KINDS:
        raise ValueError(f"invalid_weapon_kind:{kind}")
    title = str(data.get("title") or wid).strip()
    if not title or len(title) > 96:
        raise ValueError("invalid_weapon_title")

    if kind == "ORDNANCE":
        fam = str(data.get("ordnance_family") or "missile").strip().lower()
        var = str(data.get("ordnance_variant") or "guided").strip().lower()
        if fam not in VALID_ORDNANCE_FAMILIES:
            raise ValueError(f"invalid_ordnance_family:{fam}")
        if var not in VALID_ORDNANCE_VARIANTS:
            raise ValueError(f"invalid_ordnance_variant:{var}")
        if fam == "rocket" and var == "smart":
            raise ValueError("incompatible_ordnance:rocket_cannot_be_smart")
        ammo_cap = int(_check_range(data.get("ammo_cap", 8), 1, 48, "ammo_cap"))
        dry_delta = _check_range(data.get("dry_mass_delta_kg", 110.0), 20.0, 1200.0, "dry_mass_delta_kg")
        av_mw = _check_range(data.get("avionics_mw_delta", 0.10), 0.01, 3.0, "avionics_mw_delta")
        return {
            "weapon_id": wid,
            "kind": "ORDNANCE",
            "title": title,
            "ordnance_family": fam,
            "ordnance_variant": var,
            "ammo_cap": ammo_cap,
            "dry_mass_delta_kg": round(dry_delta, 2),
            "avionics_mw_delta": round(av_mw, 3),
        }

    # RAILGUN conservation rules:
    # 1. Newton's 3rd Law: recoil impulse p = m_slug * v_muzzle (no zero-recoil cheat slugs!)
    # 2. Energy conservation: capacitor_draw_mj >= kinetic_energy_mj / 0.55 (max 55% rail efficiency) + waste heat
    mount = str(data.get("mount_type") or "FIXED_FORWARD").strip().upper()
    if mount not in VALID_MOUNT_TYPES:
        raise ValueError(f"invalid_mount_type:{mount}")
    gimbal_deg = 0.0 if mount == "FIXED_FORWARD" else _check_range(data.get("gimbal_deg", 8.0), 0.5, 25.0, "gimbal_deg")
    m_slug = _check_range(data.get("projectile_mass_kg", 0.030), 0.005, 5.0, "projectile_mass_kg")
    v_muz = _check_range(data.get("muzzle_velocity_mps", 6000.0), 1500.0, 15000.0, "muzzle_velocity_mps")
    charge_ticks = int(_check_range(data.get("charge_ticks", 35), 12, 240, "charge_ticks"))

    kinetic_mj = 0.5 * m_slug * (v_muz ** 2) / 1e6
    min_cap_mj = max(0.5, kinetic_mj / 0.55)
    raw_cap = data.get("capacitor_draw_mj", round(max(2.5, min_cap_mj), 2))
    cap_mj = _check_range(raw_cap, 0.5, 250.0, "capacitor_draw_mj")
    if cap_mj + 1e-3 < min_cap_mj:
        raise ValueError(
            f"conservation_violation:capacitor_draw_mj_{cap_mj:.2f}_below_kinetic_minimum_{min_cap_mj:.2f}_for_{kinetic_mj:.2f}MJ_slug"
        )
    min_waste_mj = max(0.1, cap_mj - kinetic_mj)
    raw_heat = data.get("waste_heat_mj", round(min_waste_mj, 2))
    waste_mj = _check_range(raw_heat, 0.05, 250.0, "waste_heat_mj")

    exact_recoil_ns = m_slug * v_muz
    if "recoil_ns" in data and data["recoil_ns"] is not None:
        user_recoil = _check_range(data["recoil_ns"], 1.0, 100000.0, "recoil_ns")
        if user_recoil < exact_recoil_ns * 0.90:
            raise ValueError(
                f"conservation_violation:recoil_ns_{user_recoil:.1f}_below_newtonian_momentum_{exact_recoil_ns:.1f}"
            )
        recoil_ns = max(exact_recoil_ns, user_recoil)
    else:
        recoil_ns = exact_recoil_ns

    # Damage scales physically with kinetic energy unless explicitly capped lower
    max_phys_dmg = min(1.35, 0.35 + 0.55 * math.sqrt(max(0.05, kinetic_mj / 0.54)))
    dmg = _check_range(data.get("subsystem_damage", round(min(0.95, max_phys_dmg * 0.75), 2)), 0.15, 1.35, "subsystem_damage")
    if dmg > max_phys_dmg + 0.08:
        raise ValueError(
            f"conservation_violation:subsystem_damage_{dmg:.2f}_exceeds_slug_kinetic_limit_{max_phys_dmg:.2f}"
        )
    ammo_unit_kg = _check_range(data.get("ammo_unit_mass_kg", max(0.15, m_slug * 4.0)), max(0.05, m_slug), 50.0, "ammo_unit_mass_kg")

    return {
        "weapon_id": wid,
        "kind": "RAILGUN",
        "title": title,
        "mount_type": mount,
        "gimbal_deg": round(gimbal_deg, 2),
        "projectile_mass_kg": round(m_slug, 4),
        "muzzle_velocity_mps": round(v_muz, 1),
        "kinetic_energy_mj": round(kinetic_mj, 3),
        "charge_ticks": charge_ticks,
        "capacitor_draw_mj": round(cap_mj, 2),
        "waste_heat_mj": round(waste_mj, 2),
        "recoil_ns": round(recoil_ns, 2),
        "subsystem_damage": round(dmg, 3),
        "ammo_unit_mass_kg": round(ammo_unit_kg, 3),
    }


def validate_pdc_spec(data: dict[str, Any]) -> dict[str, Any]:
    """Validate declarative Rotary PDC specification enforcing physical slew, blind-arc, and power bounds."""
    if not isinstance(data, dict):
        raise ValueError("pdc_spec_must_be_object")
    pid = validate_identifier(data.get("pdc_id"), "pdc_id")
    title = str(data.get("title") or pid).strip()
    if not title or len(title) > 96:
        raise ValueError("invalid_pdc_title")

    caliber = int(_check_range(data.get("caliber_mm", 40), 15, 60, "caliber_mm"))
    tracer_v = _check_range(data.get("tracer_speed_mps", 2400.0), 1000.0, 4500.0, "tracer_speed_mps")
    slew_deg = _check_range(data.get("slew_rate_deg_s", 240.0), 60.0, 540.0, "slew_rate_deg_s")
    int_rng = _check_range(data.get("intercept_range_m", 900.0), 350.0, 1800.0, "intercept_range_m")
    flak_rng = _check_range(data.get("manual_flak_range_m", max(int_rng + 150.0, 1150.0)), int_rng, 2200.0, "manual_flak_range_m")
    strafe_rng = _check_range(data.get("strafe_range_m", 1500.0), 500.0, 2500.0, "strafe_range_m")
    cone_deg = _check_range(data.get("fire_cone_deg", 8.0), 2.0, 18.0, "fire_cone_deg")
    # arc_cos_limit >= -0.35 guarantees a single hull-mounted turret cannot fire through the ship's opposite belly!
    arc_cos = _check_range(data.get("arc_cos_limit", -0.15), -0.35, 0.50, "arc_cos_limit")
    burst_mw = _check_range(data.get("burst_power_mw", 0.25), 0.05, 3.0, "burst_power_mw")
    bursts = int(_check_range(data.get("bursts_per_turret", 24), 6, 96, "bursts_per_turret"))
    strafe_dmg = _check_range(data.get("strafe_damage", round(0.08 + 0.0015 * caliber, 3)), 0.04, 0.28, "strafe_damage")

    normals_out: list[list[float]] | None = None
    if "turret_normals" in data and data["turret_normals"] is not None:
        raw_n = data["turret_normals"]
        if not isinstance(raw_n, list) or not (1 <= len(raw_n) <= 8):
            raise ValueError("invalid_turret_normals_list")
        normals_out = []
        for idx, vec in enumerate(raw_n):
            if not isinstance(vec, (list, tuple)) or len(vec) != 3 or not all(_finite_num(c) for c in vec):
                raise ValueError(f"invalid_turret_normal[{idx}]")
            mag = math.hypot(float(vec[0]), float(vec[1]), float(vec[2]))
            if mag < 1e-4:
                raise ValueError(f"zero_turret_normal[{idx}]")
            un = normalize((float(vec[0]), float(vec[1]), float(vec[2])))
            normals_out.append([round(un[0], 4), round(un[1], 4), round(un[2], 4)])

    out: dict[str, Any] = {
        "pdc_id": pid,
        "title": title,
        "caliber_mm": caliber,
        "tracer_speed_mps": round(tracer_v, 1),
        "slew_rate_deg_s": round(slew_deg, 1),
        "intercept_range_m": round(int_rng, 1),
        "manual_flak_range_m": round(flak_rng, 1),
        "strafe_range_m": round(strafe_rng, 1),
        "fire_cone_deg": round(cone_deg, 2),
        "arc_cos_limit": round(arc_cos, 3),
        "burst_power_mw": round(burst_mw, 3),
        "bursts_per_turret": bursts,
        "strafe_damage": round(strafe_dmg, 3),
    }
    if normals_out is not None:
        out["turret_normals"] = normals_out
    return out


def default_turret_normals(turret_count: int) -> list[tuple[float, float, float]]:
    """Canonical stock turret hemisphere normals for 1..N PDC mounts."""
    c = max(0, int(turret_count))
    if c == 0:
        return []
    if c == 1:
        return [(0.0, 0.0, 1.0)]
    if c == 2:
        return [(0.0, 0.0, 1.0), (0.0, 0.0, -1.0)]
    if c == 3:
        return [
            normalize((0.15, 0.0, 1.0)),
            normalize((-0.15, 0.0, 1.0)),
            (0.0, 0.0, -1.0),
        ]
    base = [
        normalize((0.15, 0.0, 1.0)),
        normalize((-0.15, 0.0, 1.0)),
        normalize((0.15, 0.0, -1.0)),
        normalize((-0.15, 0.0, -1.0)),
    ]
    if c >= 5:
        base.append(normalize((0.0, 1.0, 0.1)))
    if c >= 6:
        base.append(normalize((0.0, -1.0, -0.1)))
    while len(base) < c:
        base.append((0.0, 0.0, 1.0 if (len(base) % 2 == 0) else -1.0))
    return base[:c]


def compute_pdc_sphere_coverage_pct(
    turret_normals: list[tuple[float, float, float]],
    arc_cos_limit: float = -0.15,
    samples: int = 256,
) -> dict[str, Any]:
    """Deterministic Fibonacci-sphere integration of 3D sky coverage & blind-arc sectors for PDC mounts."""
    if not turret_normals:
        return {"coverage_pct": 0.0, "multi_overlap_pct": 0.0, "blind_sectors": ["ALL (0 PDC TURRETS)"]}
    golden = math.pi * (3.0 - math.sqrt(5.0))
    covered = 0
    overlapped = 0
    sector_blind: set[str] = set()
    for i in range(samples):
        z = 1.0 - (2.0 * i + 1.0) / float(samples)
        r = math.sqrt(max(0.0, 1.0 - z * z))
        theta = golden * i
        x = math.cos(theta) * r
        y = math.sin(theta) * r
        hits = sum(1 for nx, ny, nz in turret_normals if (x * nx + y * ny + z * nz) >= arc_cos_limit)
        if hits >= 1:
            covered += 1
            if hits >= 2:
                overlapped += 1
        else:
            if z < -0.45:
                sector_blind.add("VENTRAL")
            elif z > 0.45:
                sector_blind.add("DORSAL")
            elif x < -0.55:
                sector_blind.add("AFT_BAFFLE")
            elif x > 0.55:
                sector_blind.add("BOW")
            elif y > 0.0:
                sector_blind.add("PORT")
            else:
                sector_blind.add("STARBOARD")
    return {
        "coverage_pct": round(100.0 * covered / float(samples), 1),
        "multi_overlap_pct": round(100.0 * overlapped / float(samples), 1),
        "blind_sectors": sorted(sector_blind),
    }


def stock_weapons_copy() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(STOCK_WEAPONS)


def stock_pdcs_copy() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(STOCK_PDCS)
