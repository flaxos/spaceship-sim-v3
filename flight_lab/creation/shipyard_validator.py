"""Shipyard Studio physics, propulsion, thermal, IR, and hull certification validator (CS-01 · ADR-095)."""
from __future__ import annotations

import copy
import math
from typing import Any

from ..universe.propulsion import G0_MPS2, PropulsionProfile
from .weapons_schema import (
    compute_pdc_sphere_coverage_pct,
    default_turret_normals,
    validate_identifier,
    validate_pdc_spec,
    validate_weapon_spec,
)

STEFAN_BOLTZMANN_W_M2_K4 = 5.670374419e-8
DEFAULT_RADIATOR_EMISSIVITY = 0.88
DEEP_SPACE_SINK_K = 220.0

VALID_ENGINE_FAMILIES = frozenset({"CHEMICAL", "NUCLEAR_THERMAL", "ELECTRIC", "FUSION_TORCH", "EPSTEIN_TORCH"})
STOCK_VISUAL_MODELS = (
    "kestrel_recon",
    "lab_courier",
    "morrigan_patrol",
    "corvette_escort",
    "heavy_tug",
    "bastion_gunship",
)
ROLE_DEFAULT_VISUAL_MODEL = {
    "recon": "kestrel_recon",
    "courier": "lab_courier",
    "patrol": "morrigan_patrol",
    "escort": "corvette_escort",
    "tug": "heavy_tug",
    "gunship": "bastion_gunship",
    "mining": "heavy_tug",
    "stealth": "kestrel_recon",
    "research": "lab_courier",
    "scout": "kestrel_recon",
    "racing": "morrigan_patrol",
    "transport_third": "heavy_tug",
    "transport_second": "lab_courier",
    "transport_first": "corvette_escort",
    "destroyer": "bastion_gunship",
    "cruiser": "bastion_gunship",
}


def _finite(val: Any) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


def _bound(val: Any, lo: float, hi: float, name: str) -> float:
    if not _finite(val):
        raise ValueError(f"invalid_number:{name}")
    f = float(val)
    if f < lo or f > hi:
        raise ValueError(f"out_of_bounds:{name}:{f}_not_in_[{lo},{hi}]")
    return f


def validate_custom_engine_spec(data: dict[str, Any]) -> dict[str, Any]:
    """Validate a custom propulsion drive enforcing non-relativistic v_e, jet-power & waste-heat conservation."""
    if not isinstance(data, dict):
        raise ValueError("engine_spec_must_be_object")
    pid = validate_identifier(data.get("profile_id"), "profile_id")
    fam = str(data.get("family") or "EPSTEIN_TORCH").strip().upper()
    if fam not in VALID_ENGINE_FAMILIES:
        raise ValueError(f"invalid_engine_family:{fam}")
    name = str(data.get("name") or pid).strip()
    if not name or len(name) > 96:
        raise ValueError("invalid_engine_name")

    # Non-relativistic ceiling: Isp <= 350,000 s (v_e <= 3.43e6 m/s ~ 0.0114 c)
    isp_s = _bound(data.get("isp_s", 300_000.0 if fam == "EPSTEIN_TORCH" else 22_000.0), 180.0, 350_000.0, "isp_s")
    if fam == "CHEMICAL" and isp_s > 600.0:
        raise ValueError(f"conservation_violation:chemical_isp_{isp_s}_exceeds_600s_thermochemical_ceiling")
    if fam == "NUCLEAR_THERMAL" and isp_s > 2_500.0:
        raise ValueError(f"conservation_violation:ntr_isp_{isp_s}_exceeds_2500s_solid_gas_core_ceiling")

    thrust_n = _bound(data.get("max_thrust_n", 180_000.0), 5.0, 2_500_000.0, "max_thrust_n")
    min_thr = _bound(data.get("min_throttle", 0.01), 0.0, 0.40, "min_throttle")
    jet_eff = _bound(data.get("jet_efficiency", 0.90), 0.15, 0.98, "jet_efficiency")
    # Prevent zero-heat perpetual drives: minimum waste-heat fraction >= 0.00002 (20 ppm of jet power)
    min_hf = 0.00002 if fam == "EPSTEIN_TORCH" else (0.001 if fam == "FUSION_TORCH" else 0.008)
    heat_frac = _bound(data.get("heat_fraction", max(min_hf, 0.00004)), min_hf, 0.60, "heat_fraction")
    max_burn_s = _bound(data.get("max_continuous_burn_s", 86400.0 * 7.0), 60.0, 86400.0 * 60.0, "max_continuous_burn_s")
    cooldown_s = _bound(data.get("restart_cooldown_s", 10.0), 0.0, 600.0, "restart_cooldown_s")
    max_g = _bound(data.get("max_accel_g", 2.5), 0.05, 12.0, "max_accel_g")

    v_e = isp_s * G0_MPS2
    jet_power_w = 0.5 * thrust_n * v_e
    default_pow_w = 0.0 if fam == "CHEMICAL" else (
        round(jet_power_w / max(0.15, jet_eff), 1) if fam == "ELECTRIC" else max(250_000.0, round(jet_power_w * 0.0005, 1))
    )
    max_pow_w = _bound(data.get("max_power_w", default_pow_w), 0.0, 5.0e11, "max_power_w")
    if fam in ("ELECTRIC", "FUSION_TORCH", "EPSTEIN_TORCH") and max_pow_w <= 0.0:
        raise ValueError(f"conservation_violation:{fam.lower()}_requires_positive_max_power_w")
    if fam == "ELECTRIC":
        max_phys_f = (2.0 * jet_eff * max_pow_w) / v_e
        if thrust_n > max_phys_f * 1.05:
            raise ValueError(
                f"conservation_violation:electric_thrust_{thrust_n:.1f}N_exceeds_jet_power_limit_{max_phys_f:.1f}N"
            )

    prop_kind = str(data.get("propellant_kind") or "reaction_mass_water").strip().lower() or "reaction_mass"
    prof = PropulsionProfile(
        profile_id=pid,
        family=fam,
        name=name,
        max_thrust_n=round(thrust_n, 2),
        isp_s=round(isp_s, 2),
        min_throttle=round(min_thr, 4),
        max_power_w=round(max_pow_w, 1),
        jet_efficiency=round(jet_eff, 4),
        heat_fraction=round(heat_frac, 6),
        max_continuous_burn_s=round(max_burn_s, 1),
        restart_cooldown_s=round(cooldown_s, 1),
        max_accel_g=round(max_g, 2),
        propellant_kind=prop_kind,
        spec_version="pu-drive-custom-v1",
    )
    return prof.to_dict()


def propulsion_profile_from_dict(d: dict[str, Any]) -> PropulsionProfile:
    validated = validate_custom_engine_spec(d)
    return PropulsionProfile(
        profile_id=validated["profile_id"],
        family=validated["family"],
        name=validated["name"],
        max_thrust_n=float(validated["max_thrust_n"]),
        isp_s=float(validated["isp_s"]),
        min_throttle=float(validated["min_throttle"]),
        max_power_w=float(validated["max_power_w"]),
        jet_efficiency=float(validated["jet_efficiency"]),
        heat_fraction=float(validated["heat_fraction"]),
        max_continuous_burn_s=float(validated["max_continuous_burn_s"]),
        restart_cooldown_s=float(validated["restart_cooldown_s"]),
        max_accel_g=float(validated["max_accel_g"]),
        propellant_kind=str(validated["propellant_kind"]),
        spec_version=str(validated.get("spec_version", "pu-drive-custom-v1")),
    )


def _radiator_equilibrium_k(waste_heat_w: float, radiator_area_m2: float) -> float:
    area = max(1.0, float(radiator_area_m2))
    # Two-sided radiator panel effective area factor = 1.8
    eff_area = area * 1.8
    q_flux = max(0.0, float(waste_heat_w)) / (DEFAULT_RADIATOR_EMISSIVITY * STEFAN_BOLTZMANN_W_M2_K4 * eff_area)
    return (q_flux + (DEEP_SPACE_SINK_K ** 4)) ** 0.25


def evaluate_shipyard_design(
    hull_input: dict[str, Any],
    *,
    registry: Any | None = None,
) -> dict[str, Any]:
    """Validate & resolve a custom hull design (merging optional engine/railgun/pdc/ordnance IDs)
    and return live engineering, thermal, IR, Δv, and PDC coverage certification metrics."""
    from ..hulls.schema import (
        DEFAULT_CABIN_CLASS_BY_ROLE,
        DEFAULT_HAB_BERTHS_BY_ROLE,
        VALID_BERTH_SIZES,
        VALID_BRIDGE_CLASSES,
        VALID_CABIN_CLASSES,
        VALID_ROLES,
        validate_hull,
    )

    if not isinstance(hull_input, dict):
        raise ValueError("hull_design_must_be_object")

    data = copy.deepcopy(hull_input)
    hid = validate_identifier(data.get("hull_id"), "hull_id")
    data["hull_id"] = hid
    role = str(data.get("role_class") or "escort").strip().lower()
    if role not in VALID_ROLES:
        raise ValueError(f"invalid_role_class:{role}")
    data["role_class"] = role
    data["title"] = str(data.get("title") or hid.replace("_", " ").title()).strip()

    vis_model = str(data.get("visual_model") or ROLE_DEFAULT_VISUAL_MODEL.get(role, "corvette_escort")).strip().lower()
    if vis_model not in STOCK_VISUAL_MODELS:
        raise ValueError(f"invalid_visual_model:{vis_model}")
    data["visual_model"] = vis_model

    # Resolve optional linked Engine profile
    engine_doc: dict[str, Any] | None = None
    eng_id = str(data.get("engine_profile_id") or "").strip().lower()
    if isinstance(data.get("engine_spec"), dict):
        engine_doc = validate_custom_engine_spec(data["engine_spec"])
        eng_id = engine_doc["profile_id"]
        data["engine_profile_id"] = eng_id
    elif eng_id and registry is not None:
        engine_doc = registry.get_engine_dict(eng_id)
        if engine_doc is None:
            raise ValueError(f"unknown_engine_profile:{eng_id}")
    if engine_doc is not None:
        data["main_max_n"] = float(engine_doc["max_thrust_n"])
        data["main_ve"] = round(float(engine_doc["isp_s"]) * G0_MPS2, 2)

    # Resolve optional linked Railgun / Weapon spec
    rail_doc: dict[str, Any] | None = None
    rail_id = str(data.get("railgun_id") or "").strip().lower()
    if isinstance(data.get("railgun_spec"), dict):
        rail_doc = validate_weapon_spec(data["railgun_spec"])
        data["railgun_spec"] = rail_doc
        data["railgun_id"] = rail_doc["weapon_id"]
    elif rail_id and registry is not None:
        rail_doc = registry.get_weapon(rail_id)
        if rail_doc is None or rail_doc.get("kind") != "RAILGUN":
            raise ValueError(f"unknown_railgun:{rail_id}")
        data["railgun_spec"] = copy.deepcopy(rail_doc)

    # Resolve optional linked PDC spec
    pdc_doc: dict[str, Any] | None = None
    pdc_id = str(data.get("pdc_id") or "").strip().lower()
    if isinstance(data.get("pdc_spec"), dict):
        pdc_doc = validate_pdc_spec(data["pdc_spec"])
        data["pdc_spec"] = pdc_doc
        data["pdc_id"] = pdc_doc["pdc_id"]
    elif pdc_id and registry is not None:
        pdc_doc = registry.get_pdc(pdc_id)
        if pdc_doc is None:
            raise ValueError(f"unknown_pdc:{pdc_id}")
        data["pdc_spec"] = copy.deepcopy(pdc_doc)

    # Auto-derive sensible 1:1 geometry & inertia defaults when author edits dimensions/mass
    dry_kg = _bound(data.get("dry_mass_kg", 1100.0), 150.0, 250_000.0, "dry_mass_kg")
    data["dry_mass_kg"] = round(dry_kg, 2)
    geom = dict(data.get("geometry") or {})
    dims = geom.get("dimensions_m") or [46.0, 12.0, 12.0]
    if not isinstance(dims, list) or len(dims) != 3:
        raise ValueError("invalid_dimensions_m")
    L = _bound(dims[0], 12.0, 320.0, "length_m")
    W = _bound(dims[1], 4.0, 140.0, "beam_m")
    H = _bound(dims[2], 3.5, 140.0, "height_m")
    geom["dimensions_m"] = [round(L, 2), round(W, 2), round(H, 2)]
    min_bound_r = round(0.5 * math.hypot(L, max(W, H)), 2)
    geom["bounding_radius_m"] = round(max(min_bound_r, float(geom.get("bounding_radius_m") or min_bound_r)), 2)
    bcls = str(geom.get("bridge_class") or (
        "SMALL_CANOPY" if role in ("recon", "scout", "racing", "stealth")
        else ("LARGE_CIC" if role in ("gunship", "tug", "mining", "destroyer", "cruiser", "transport_third", "transport_second", "transport_first") else "MEDIUM_DECK")
    )).upper()
    if bcls not in VALID_BRIDGE_CLASSES:
        raise ValueError(f"invalid_bridge_class:{bcls}")
    geom["bridge_class"] = bcls
    geom.setdefault("bridge_eye_offset_m", [round(L * 0.22, 2), 0.0, round(H * 0.44, 2)])
    geom.setdefault("dock_collar_offset_m", [round(L * 0.50, 2), 0.0, 0.0])
    geom.setdefault("drive_bell_offset_m", [round(-L * 0.50, 2), 0.0, 0.0])
    geom.setdefault("tether_hardpoint_m", [round(L * 0.44, 2), 0.0, round(-H * 0.18, 2)])

    if float(geom["dock_collar_offset_m"][0]) <= 0.0:
        raise ValueError("geometry_error:dock_collar_offset_x_must_be_positive_bow")
    if float(geom["drive_bell_offset_m"][0]) >= 0.0:
        raise ValueError("geometry_error:drive_bell_offset_x_must_be_negative_stern")

    hp = dict(data.get("hardpoints") or {})
    pd_n = int(_bound(hp.get("pd_turrets", 2), 0, 8, "pd_turrets"))
    rg_n = int(_bound(hp.get("railguns", 1), 0, 4, "railguns"))
    tp_n = int(_bound(hp.get("torpedo_tubes", 2), 0, 8, "torpedo_tubes"))
    cm_n = int(_bound(hp.get("cm_racks", 12), 0, 48, "cm_racks"))
    tw_n = int(_bound(hp.get("tether_winch", 0), 0, 2, "tether_winch"))
    hp = {"pd_turrets": pd_n, "railguns": rg_n, "torpedo_tubes": tp_n, "cm_racks": cm_n, "tether_winch": tw_n}
    data["hardpoints"] = hp

    # Ensure muzzle offsets match hardpoint counts cleanly
    muzzles = dict(geom.get("muzzle_offsets_m") or {})
    if not isinstance(muzzles.get("railgun"), list) or len(muzzles["railgun"]) != max(1, rg_n):
        if rg_n <= 1:
            muzzles["railgun"] = [[round(L * 0.48, 2), 0.0, round(-H * 0.12, 2)]]
        else:
            muzzles["railgun"] = [
                [round(L * 0.48, 2), round((i - (rg_n - 1) * 0.5) * 2.4, 2), round(-H * 0.12, 2)]
                for i in range(rg_n)
            ]
    if not isinstance(muzzles.get("pdc"), list) or len(muzzles["pdc"]) < max(1, pd_n):
        pdc_pts: list[list[float]] = []
        for i in range(max(1, pd_n)):
            x_off = round(L * (0.18 if (i % 2 == 0) else -0.14), 2)
            y_off = round((W * 0.36) * (1.0 if (i % 2 == 0) else -1.0), 2)
            z_off = round((H * 0.32) * (1.0 if (i < (pd_n + 1) // 2 or pd_n == 1) else -1.0), 2)
            pdc_pts.append([x_off, y_off, z_off])
        muzzles["pdc"] = pdc_pts
    geom["muzzle_offsets_m"] = muzzles
    data["geometry"] = geom

    # Inertia tensor defaults & physical triangle inequality guard (I_x + I_y >= I_z * 0.90)
    if "inertia_diag_kg_m2" not in data or not isinstance(data["inertia_diag_kg_m2"], list):
        ix = round(dry_kg * (W * W + H * H) / 12.0, 2)
        iy = round(dry_kg * (L * L + H * H) / 12.0, 2)
        iz = round(dry_kg * (L * L + W * W) / 12.0, 2)
        data["inertia_diag_kg_m2"] = [max(50.0, ix), max(80.0, iy), max(80.0, iz)]
    ix, iy, iz = [float(x) for x in data["inertia_diag_kg_m2"]]
    if (ix + iy < iz * 0.85) or (ix + iz < iy * 0.85) or (iy + iz < ix * 0.85):
        raise ValueError(f"conservation_violation:unphysical_inertia_tensor_triangle_inequality:[{ix},{iy},{iz}]")

    data.setdefault("main_fuel_cap_kg", 220.0)
    data.setdefault("rcs_fuel_cap_kg", 60.0)
    data.setdefault("main_max_n", 30_000.0)
    data.setdefault("main_ve", 32_000.0)
    data.setdefault("rcs_max_n", 750.0)
    data.setdefault("rcs_torque_nm", 900.0)
    data.setdefault("rcs_ve", 1400.0)
    data.setdefault("max_safe_g", 2.2)
    data.setdefault("reactor_max_mw", 18.0)
    data.setdefault("heatsink_max_k", 560.0)
    data.setdefault("radiator_area_m2", 30.0)
    data.setdefault("cargo_cap_kg", 200.0)
    data.setdefault("probe_ammo_cap", 4)
    data.setdefault("torpedo_ammo_cap", tp_n * 4)
    data.setdefault("railgun_ammo_cap", rg_n * 20 if rg_n > 0 else 0)
    data.setdefault("banks", {
        "a": {"rated_fraction": 0.5, "heat_multiplier": 1.0},
        "b": {"rated_fraction": 0.5, "heat_multiplier": 1.0},
    })
    data.setdefault("bus_split", {"drive": 0.52, "rcs": 0.14, "coolant": 0.14, "sensors": 0.10, "pd": 0.10})
    data.setdefault("enabled_seats", ["helm", "engineering", "ops", "command", "tactical"])

    # Phase-A / Phase-B 16-Hull Role Capabilities & Certification Fields (ADR-169 / ADR-171)
    default_cabin = DEFAULT_CABIN_CLASS_BY_ROLE.get(role, "SECOND_CLASS")
    cabin_cls = str(data.get("cabin_class") or default_cabin).strip().upper()
    if cabin_cls not in VALID_CABIN_CLASSES:
        raise ValueError(f"invalid_cabin_class:{cabin_cls}")
    data["cabin_class"] = cabin_cls

    default_berths = int(DEFAULT_HAB_BERTHS_BY_ROLE.get(role, 4))
    hab_berths = int(_bound(data.get("hab_berths", default_berths), 0, 120, "hab_berths"))
    data["hab_berths"] = hab_berths

    if data.get("berth_size_class"):
        berth_sz = str(data["berth_size_class"]).strip().upper()
        if berth_sz not in VALID_BERTH_SIZES:
            raise ValueError(f"invalid_berth_size_class:{berth_sz}")
    else:
        if L >= 130.0 or dry_kg >= 25_000.0 or role in ("mining", "cruiser", "transport_third"):
            berth_sz = "CAPITAL"
        elif L >= 70.0 or dry_kg >= 5_000.0 or role in ("destroyer", "gunship", "tug", "transport_second", "transport_first"):
            berth_sz = "LARGE"
        elif L <= 35.0 and dry_kg <= 950.0 and role in ("recon", "scout", "racing", "stealth"):
            berth_sz = "SMALL"
        else:
            berth_sz = "MEDIUM"
    data["berth_size_class"] = berth_sz

    default_sig = 0.35 if role == "stealth" else (0.70 if role in ("recon", "scout") else 1.0)
    sig_mult = round(_bound(data.get("signature_multiplier", default_sig), 0.15, 3.0, "signature_multiplier"), 3)
    data["signature_multiplier"] = sig_mult

    default_sens = 1.85 if role in ("research", "scout") else (1.35 if role in ("recon", "stealth", "cruiser") else 1.0)
    sens_mult = round(_bound(data.get("sensor_range_multiplier", default_sens), 0.5, 3.0, "sensor_range_multiplier"), 3)
    data["sensor_range_multiplier"] = sens_mult

    default_mine = 2.5 if role == "mining" else (1.5 if role == "tug" else 1.0)
    mine_mult = round(_bound(data.get("mining_yield_multiplier", default_mine), 0.5, 5.0, "mining_yield_multiplier"), 3)
    data["mining_yield_multiplier"] = mine_mult

    default_lab = 2 if role == "research" else (1 if role == "scout" else 0)
    lab_tier = int(_bound(data.get("science_lab_tier", default_lab), 0, 3, "science_lab_tier"))
    data["science_lab_tier"] = lab_tier

    default_min_crew = (
        6 if role == "cruiser"
        else (5 if role == "destroyer" else (4 if role in ("mining", "transport_third") else (3 if role in ("gunship", "transport_second", "research") else (1 if role in ("racing", "scout", "recon") else 2))))
    )
    min_crew = int(_bound(data.get("min_crew", default_min_crew), 1, 32, "min_crew"))
    data["min_crew"] = min_crew

    if "lore_summary" in data and data["lore_summary"] is not None:
        lore_s = str(data["lore_summary"]).strip()
        if len(lore_s) > 320:
            lore_s = lore_s[:320]
        data["lore_summary"] = lore_s

    if rail_doc is not None:
        data["weapon_mount"] = rail_doc["mount_type"]
        data["weapon_gimbal_deg"] = float(rail_doc["gimbal_deg"])
        data["railgun_damage"] = float(rail_doc["subsystem_damage"])
        data["railgun_recoil_ns"] = float(rail_doc["recoil_ns"])
        data["railgun_muzzle_mps"] = float(rail_doc["muzzle_velocity_mps"])
        data["railgun_cooldown_ticks"] = int(rail_doc["charge_ticks"])
        data["railgun_cap_draw_mj"] = float(rail_doc["capacitor_draw_mj"])
        data["railgun_waste_heat_mj"] = float(rail_doc["waste_heat_mj"])

    # Run canonical hull schema check
    validate_hull(data)

    # Compute live engineering, Δv, TWR, thermal, IR, and PDC sky-coverage report
    fuel_kg = float(data["main_fuel_cap_kg"])
    rcs_kg = float(data["rcs_fuel_cap_kg"])
    cargo_cap = float(data.get("cargo_cap_kg", 200.0))
    wet_kg = dry_kg + fuel_kg + rcs_kg
    empty_main_kg = dry_kg + rcs_kg
    ve = float(data["main_ve"])
    isp_eff = ve / G0_MPS2
    thrust_n = float(data["main_max_n"])

    dv_unloaded = ve * math.log(wet_kg / empty_main_kg) if fuel_kg > 0 else 0.0
    dv_loaded = ve * math.log((wet_kg + cargo_cap) / (empty_main_kg + cargo_cap)) if fuel_kg > 0 else 0.0
    twr_wet_g = thrust_n / (wet_kg * G0_MPS2)
    twr_dry_g = thrust_n / (empty_main_kg * G0_MPS2)
    mdot = thrust_n / max(1.0, ve)
    burn_endurance_s = fuel_kg / max(1e-9, mdot)

    heat_frac = float(engine_doc["heat_fraction"]) if engine_doc else (0.00004 if isp_eff > 100_000 else (0.004 if isp_eff > 10_000 else 0.015))
    f_03g = min(thrust_n, wet_kg * 0.3 * G0_MPS2)
    q_03g_w = 0.5 * f_03g * ve * heat_frac
    q_max_w = 0.5 * thrust_n * ve * heat_frac
    rad_area = float(data["radiator_area_m2"])
    eq_03g_k = _radiator_equilibrium_k(q_03g_w, rad_area)
    eq_max_k = _radiator_equilibrium_k(q_max_w, rad_area)

    reactor_mw = float(data["reactor_max_mw"])
    avionics_mw = float(data.get("avionics_mw", 0.5))
    pdc_burst_mw = float((pdc_doc or {}).get("burst_power_mw", 0.25)) * pd_n
    rail_avg_mw = (
        (float(data.get("railgun_cap_draw_mj", 2.5)) / max(0.2, int(data.get("railgun_cooldown_ticks", 35)) / 60.0))
        if rg_n > 0 else 0.0
    )
    peak_combat_draw_mw = avionics_mw + pdc_burst_mw + rail_avg_mw * 0.35
    reactor_margin_mw = reactor_mw - peak_combat_draw_mw

    # IR signature approximation aligned with ShipSystems / SensorSuite & stealth hull baffles
    open_ir_kw = round((18.0 + reactor_mw * 2.2 + rad_area * 0.45) * sig_mult, 1)
    dark_ir_kw = round(max(3.0, open_ir_kw * 0.34), 1)
    torch_ir_kw = round(open_ir_kw + (thrust_n / 1000.0) * 14.5 * max(0.55, sig_mult), 1)
    dark_detect_m = round(650.0 + 185.0 * math.sqrt(dark_ir_kw), 0)
    torch_detect_m = round(900.0 + 340.0 * math.sqrt(torch_ir_kw), 0)

    if pdc_doc and pdc_doc.get("turret_normals"):
        t_norms = [tuple(float(c) for c in v) for v in pdc_doc["turret_normals"][:pd_n]] if pd_n > 0 else []
    else:
        t_norms = default_turret_normals(pd_n)
    arc_cos = float((pdc_doc or {}).get("arc_cos_limit", -0.15))
    pdc_cov = compute_pdc_sphere_coverage_pct(t_norms, arc_cos_limit=arc_cos)

    recoil_ns = float(data.get("railgun_recoil_ns", 180.0)) if rg_n > 0 else 0.0
    recoil_dv_mps = recoil_ns / wet_kg if wet_kg > 0 else 0.0

    warnings: list[str] = []
    if eq_max_k > 850.0:
        warnings.append(f"Full-throttle steady radiator temperature ({eq_max_k:.0f} K) exceeds 850 K trip — increase radiator_area_m2 or throttle back.")
    if twr_wet_g > float(data["max_safe_g"]) * 1.6:
        warnings.append(f"Full wet TWR ({twr_wet_g:.2f} G) exceeds structural/crew G-limit ({data['max_safe_g']} G) without G-Juice.")
    if reactor_margin_mw < 1.0:
        warnings.append(f"Tight reactor combat margin ({reactor_margin_mw:.2f} MW) under simultaneous PDC + railgun recharge.")
    if pd_n == 0 and rg_n == 0:
        warnings.append("Unarmed civilian frame (0 PDCs, 0 railguns) — ineligible for combat encounter objectives.")

    role_certification = {
        "role_class": role,
        "cabin_class": cabin_cls,
        "hab_berths": hab_berths,
        "berth_size_class": berth_sz,
        "signature_multiplier": sig_mult,
        "sensor_range_multiplier": sens_mult,
        "mining_yield_multiplier": mine_mult,
        "science_lab_tier": lab_tier,
        "min_crew": min_crew,
        "max_mining_pulse_kg": round(120.0 * mine_mult, 1),
        "prospect_range_m": round(5_000.0 * sens_mult, 0),
        "racing_light_eligible": role in ("racing", "recon", "scout", "courier"),
        "capital_tender_required_at_outposts": berth_sz in ("LARGE", "CAPITAL"),
    }

    metrics = {
        "dry_mass_kg": round(dry_kg, 1),
        "wet_mass_kg": round(wet_kg, 1),
        "cargo_cap_kg": round(cargo_cap, 1),
        "isp_s": round(isp_eff, 1),
        "exhaust_velocity_mps": round(ve, 1),
        "delta_v_unloaded_mps": round(dv_unloaded, 1),
        "delta_v_loaded_mps": round(dv_loaded, 1),
        "twr_wet_g": round(twr_wet_g, 3),
        "twr_dry_g": round(twr_dry_g, 3),
        "burn_endurance_s": round(burn_endurance_s, 1),
        "steady_radiator_03g_k": round(eq_03g_k, 1),
        "steady_radiator_max_k": round(eq_max_k, 1),
        "reactor_max_mw": round(reactor_mw, 2),
        "peak_combat_draw_mw": round(peak_combat_draw_mw, 2),
        "reactor_margin_mw": round(reactor_margin_mw, 2),
        "dark_ir_kw": dark_ir_kw,
        "open_ir_kw": open_ir_kw,
        "torch_ir_kw": torch_ir_kw,
        "dark_detect_range_m": dark_detect_m,
        "torch_detect_range_m": torch_detect_m,
        "pdc_coverage_pct": pdc_cov["coverage_pct"],
        "pdc_overlap_pct": pdc_cov["multi_overlap_pct"],
        "pdc_blind_sectors": pdc_cov["blind_sectors"],
        "railgun_recoil_dv_mps": round(recoil_dv_mps, 4),
        "role_certification": role_certification,
    }
    return {
        "valid": True,
        "resolved": data,
        "metrics": metrics,
        "role_certification": role_certification,
        "warnings": warnings,
    }
