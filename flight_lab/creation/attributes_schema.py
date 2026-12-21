"""Schema-backed Attribute, AI Doctrine & Sol Economy Override Packs (CS-05 · ADR-100).

Validates declarative JSON override packs (`content/attributes/<pack_id>.json`) covering:
1. Factions & Standing Matrices (starting reputation, dock access thresholds, tariff multipliers, pairings)
2. Difficulty & Balance Curves (`balance.py`, `HULL_BALANCE_TARGETS`, physiology & sensor/EW bounds)
3. AI Watch-Officer & NPC Tactical Profiles (`watch_officer.py`, `ai.py`)
4. Commodities, Station Production Recipes & 6h Upkeep (`trade.py`, `supply_network.py`, `npc_logistics.py`)

Enforces strict physical & economic conservation bounds:
- Rejects zero-damage/invulnerability cheats, zero-energy jamming/pinging, and hull-overlapping escort formations.
- Rejects inverted commodity price bands (`min > base` or `base > max`).
- Rejects zero-input perpetual-motion production recipes (`inputs == {}`) and self-amplifying commodity loops.
- Protects the canonical stock baseline (`"stock_canonical"`) from shadowing, overwrite, or deletion.
"""
from __future__ import annotations

import copy
import math
from typing import Any

from ..balance import DIFFICULTY_PRESETS, HULL_BALANCE_TARGETS, VALID_DIFFICULTIES
from ..narrative import FACTIONS as CANONICAL_FACTIONS
from ..universe.npc_logistics import STATION_UPKEEP_6H
from ..universe.supply_network import _ARCHETYPE_ECONOMY, ProductionRecipe
from ..universe.trade import COMMODITY_SPECS
from .weapons_schema import validate_identifier

STOCK_ATTRIBUTE_PACK_ID = "stock_canonical"
STOCK_ATTRIBUTE_PACK_IDS = frozenset({STOCK_ATTRIBUTE_PACK_ID})

CANONICAL_FACTION_TITLES: dict[str, str] = {
    "tycho_union": "Tycho Manufacturing Union",
    "ceres_combine": "Ceres Port Combine",
    "pallas_syndicate": "Pallas Free Syndicate",
    "coalition_navy": "Inner Coalition Navy",
}

DEFAULT_FACTION_RELATIONS: dict[str, dict[str, int]] = {
    "tycho_union": {
        "tycho_union": 100,
        "ceres_combine": 35,
        "pallas_syndicate": -15,
        "coalition_navy": -20,
    },
    "ceres_combine": {
        "tycho_union": 35,
        "ceres_combine": 100,
        "pallas_syndicate": 10,
        "coalition_navy": 25,
    },
    "pallas_syndicate": {
        "tycho_union": -15,
        "ceres_combine": 10,
        "pallas_syndicate": 100,
        "coalition_navy": -65,
    },
    "coalition_navy": {
        "tycho_union": -20,
        "ceres_combine": 25,
        "pallas_syndicate": -65,
        "coalition_navy": 100,
    },
}

STOCK_PHYSIOLOGY_AND_EW: dict[str, float] = {
    "g_juice_tolerance_mult": 1.75,
    "jammer_power_mw": 1.20,
    "lidar_ping_energy_mj": 1.00,
    "heatsink_margin_warn_k": 35.0,
    "spall_breach_chance_scale": 1.00,
}

STOCK_WATCH_OFFICER_TUNING: dict[str, float | int] = {
    "decision_cadence_ticks": 15,
    "stealth_reactor_cap": 0.65,
    "stealth_heatsink_vent_margin_k": 35.0,
    "pdc_close_defence_m": 1800.0,
    "salvo_engage_range_m": 6500.0,
    "rocket_salvo_range_m": 2600.0,
    "helm_aggressive_close_m": 2800.0,
    "command_juice_stress_threshold": 0.78,
}

STOCK_NPC_PROFILES: dict[str, dict[str, Any]] = {
    "raider_expanse": {
        "standoff_m": 1800.0,
        "max_evade_accel_mps2": 5.5,
        "pd_intercept_range_m": 900.0,
        "jink_period_ticks": 90,
    },
    "escort_friendly": {
        "pd_intercept_range_m": 950.0,
        "formation_offset_m": [-220.0, 180.0, 0.0],
    },
}


def relation_score_to_tier(score: int) -> str:
    if score >= 60:
        return "ALLIED"
    if score >= 20:
        return "FRIENDLY"
    if score > -20:
        return "NEUTRAL"
    if score > -60:
        return "RIVAL"
    return "HOSTILE"


def stock_canonical_attributes() -> dict[str, Any]:
    """Build a fresh deep copy of the canonical stock game attributes, AI doctrines & Sol economy rules."""
    factions: dict[str, dict[str, Any]] = {}
    for fid in CANONICAL_FACTIONS:
        rels = {other: int(DEFAULT_FACTION_RELATIONS[fid][other]) for other in CANONICAL_FACTIONS}
        factions[fid] = {
            "faction_id": fid,
            "title": CANONICAL_FACTION_TITLES[fid],
            "initial_reputation": 0,
            "dock_access_min_rep": -25,
            "tariff_multiplier": 1.00,
            "relations": rels,
            "relation_tiers": {other: relation_score_to_tier(sc) for other, sc in rels.items()},
        }

    diff_presets: dict[str, dict[str, Any]] = {}
    for dkey in VALID_DIFFICULTIES:
        src = DIFFICULTY_PRESETS[dkey]
        diff_presets[dkey] = {
            "title": str(src["title"]),
            "incoming_damage_scale": float(src["incoming_damage_scale"]),
            "outgoing_damage_scale": float(src["outgoing_damage_scale"]),
            "hostile_cooldown_scale": float(src["hostile_cooldown_scale"]),
            "sensor_range_scale": float(src["sensor_range_scale"]),
            "payout_scale": float(src["payout_scale"]),
            "g_stress_scale": float(src["g_stress_scale"]),
        }

    hull_targets: dict[str, dict[str, Any]] = {
        hid: {"role": str(val["role"]), "dark_ir_max_m": float(val["dark_ir_max_m"])}
        for hid, val in sorted(HULL_BALANCE_TARGETS.items())
    }

    commodities: dict[str, dict[str, Any]] = {}
    for cid, spec in sorted(COMMODITY_SPECS.items()):
        commodities[cid] = {
            "commodity_id": cid,
            "name": spec.name,
            "unit": spec.unit,
            "kg_per_minor_unit": float(spec.kg_per_minor_unit),
            "base_price_minor": int(spec.base_price_minor),
            "min_price_minor": int(spec.min_price_minor),
            "max_price_minor": int(spec.max_price_minor),
            "target_stock_minor": int(spec.target_stock_minor),
        }

    archetype_recipes: dict[str, dict[str, Any]] = {}
    for arch, econ in sorted(_ARCHETYPE_ECONOMY.items()):
        recs = list(econ.get("recipes") or ())
        if not recs:
            continue
        r0: ProductionRecipe = recs[0]
        archetype_recipes[arch] = {
            "archetype": arch,
            "recipe_id": r0.recipe_id,
            "cycle_hours": float(r0.cycle_hours),
            "inputs": {k: float(v) for k, v in sorted(r0.inputs.items())},
            "outputs": {k: float(v) for k, v in sorted(r0.outputs.items())},
        }

    return {
        "pack_id": STOCK_ATTRIBUTE_PACK_ID,
        "title": "Stock Canonical Balance & Sol Economy",
        "description": "Immutable reference baseline matching shipped Spaceship Sim V3 combat, AI doctrine, and PU-11 Sol logistics laws.",
        "factions": factions,
        "difficulty_presets": diff_presets,
        "hull_balance_targets": hull_targets,
        "physiology_and_ew": copy.deepcopy(STOCK_PHYSIOLOGY_AND_EW),
        "watch_officer": copy.deepcopy(STOCK_WATCH_OFFICER_TUNING),
        "npc_profiles": copy.deepcopy(STOCK_NPC_PROFILES),
        "economy": {
            "commodities": commodities,
            "station_upkeep_6h": {k: float(v) for k, v in sorted(STATION_UPKEEP_6H.items())},
            "archetype_recipes": archetype_recipes,
        },
        "is_stock": True,
    }


def build_preset_attribute_pack(preset_kind: str, pack_id: str | None = None) -> dict[str, Any]:
    """Return a ready-to-edit Attribute Pack template for one of 4 curated design archetypes."""
    kind = str(preset_kind or "stock_canonical").strip().lower()
    doc = stock_canonical_attributes()
    doc.pop("is_stock", None)

    if kind in ("stock", "stock_canonical", "canonical"):
        doc["pack_id"] = str(pack_id or "custom_balanced_pack_01")
        doc["title"] = "Custom Canonical Tuned Pack"
        doc["description"] = "Cloned from canonical stock baseline for surgical attribute & economy tuning."
        return doc

    if kind == "frontier_scarcity":
        doc["pack_id"] = str(pack_id or "custom_frontier_scarcity_01")
        doc["title"] = "Frontier Scarcity & Hardcore Belt"
        doc["description"] = "Tighter life-support upkeep, pricier fusion feedstock, and lethal high-stress Belt skirmishes."
        doc["factions"]["pallas_syndicate"]["tariff_multiplier"] = 1.35
        doc["factions"]["coalition_navy"]["dock_access_min_rep"] = -5
        doc["difficulty_presets"]["spacer"]["incoming_damage_scale"] = 1.15
        doc["difficulty_presets"]["spacer"]["g_stress_scale"] = 1.15
        doc["difficulty_presets"]["belter_hardcore"]["incoming_damage_scale"] = 1.45
        doc["difficulty_presets"]["belter_hardcore"]["payout_scale"] = 1.60
        doc["economy"]["station_upkeep_6h"]["rations_kg"] = 1.25
        doc["economy"]["station_upkeep_6h"]["o2_kg"] = 3.80
        doc["economy"]["station_upkeep_6h"]["medical_kg"] = 0.50
        doc["economy"]["commodities"]["main_fuel_kg"]["base_price_minor"] = 260
        doc["economy"]["commodities"]["main_fuel_kg"]["max_price_minor"] = 880
        doc["economy"]["commodities"]["he3_kg"]["base_price_minor"] = 2600
        doc["economy"]["commodities"]["he3_kg"]["max_price_minor"] = 7500
        return doc

    if kind == "high_traffic_boom":
        doc["pack_id"] = str(pack_id or "custom_high_traffic_boom_01")
        doc["title"] = "Golden Age Industrial Boom"
        doc["description"] = "Faster refinery & plume cycles, higher contract rewards, and brisk interplanetary trade throughput."
        doc["factions"]["tycho_union"]["tariff_multiplier"] = 0.85
        doc["factions"]["ceres_combine"]["tariff_multiplier"] = 0.85
        doc["difficulty_presets"]["rookie"]["payout_scale"] = 1.45
        doc["difficulty_presets"]["spacer"]["payout_scale"] = 1.25
        for arch in ("COMMERCIAL_HUB", "WATER_HARVESTER", "REFINERY", "DRYDOCK_MFG", "INDUSTRIAL_HUB"):
            if arch in doc["economy"]["archetype_recipes"]:
                cur_h = float(doc["economy"]["archetype_recipes"][arch]["cycle_hours"])
                doc["economy"]["archetype_recipes"][arch]["cycle_hours"] = round(max(2.0, cur_h * 0.75), 2)
        return doc

    if kind == "stealth_cold_war":
        doc["pack_id"] = str(pack_id or "custom_stealth_cold_war_01")
        doc["title"] = "Silent Running Cold War"
        doc["description"] = "Lower passive dark-IR envelopes, disciplined stealth watch-officers, and long-range raider standoffs."
        doc["factions"]["coalition_navy"]["relations"]["tycho_union"] = -55
        doc["factions"]["tycho_union"]["relations"]["coalition_navy"] = -55
        for hid in doc["hull_balance_targets"]:
            doc["hull_balance_targets"][hid]["dark_ir_max_m"] = round(
                max(800.0, doc["hull_balance_targets"][hid]["dark_ir_max_m"] * 0.82), 1
            )
        doc["physiology_and_ew"]["jammer_power_mw"] = 1.45
        doc["physiology_and_ew"]["lidar_ping_energy_mj"] = 1.35
        doc["watch_officer"]["stealth_reactor_cap"] = 0.55
        doc["watch_officer"]["salvo_engage_range_m"] = 7800.0
        doc["npc_profiles"]["raider_expanse"]["standoff_m"] = 2450.0
        doc["npc_profiles"]["raider_expanse"]["max_evade_accel_mps2"] = 6.8
        return doc

    raise ValueError(f"unknown_attribute_preset:{preset_kind}")


def _req_finite_float(val: Any, field: str, lo: float, hi: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid_number:{field}") from exc
    if not math.isfinite(num):
        raise ValueError(f"non_finite_number:{field}")
    if num < lo - 1e-9 or num > hi + 1e-9:
        raise ValueError(f"out_of_bounds:{field}:{num}_not_in_[{lo},{hi}]")
    return round(min(hi, max(lo, num)), 6)


def _req_int(val: Any, field: str, lo: int, hi: int) -> int:
    if isinstance(val, bool):
        raise ValueError(f"invalid_integer:{field}")
    try:
        num_f = float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid_integer:{field}") from exc
    if not math.isfinite(num_f) or abs(num_f - round(num_f)) > 1e-6:
        raise ValueError(f"invalid_integer:{field}")
    num = int(round(num_f))
    if num < lo or num > hi:
        raise ValueError(f"out_of_bounds:{field}:{num}_not_in_[{lo},{hi}]")
    return num


def compute_attribute_diff(resolved: dict[str, Any], baseline: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Compute a deterministic flat list of stock-vs-modified leaf diffs across an Attribute Pack."""
    base = baseline if baseline is not None else stock_canonical_attributes()
    diffs: list[dict[str, Any]] = []

    def _walk(section: str, path: str, s_val: Any, c_val: Any) -> None:
        if isinstance(s_val, dict) and isinstance(c_val, dict):
            for k in sorted(set(s_val.keys()) | set(c_val.keys())):
                if k in ("relation_tiers", "is_stock"):
                    continue
                sub_p = f"{path}.{k}" if path else str(k)
                if k not in s_val:
                    diffs.append({
                        "section": section,
                        "path": sub_p,
                        "stock_value": None,
                        "custom_value": copy.deepcopy(c_val[k]),
                        "delta_pct": None,
                        "change": "ADDED",
                    })
                elif k not in c_val:
                    diffs.append({
                        "section": section,
                        "path": sub_p,
                        "stock_value": copy.deepcopy(s_val[k]),
                        "custom_value": None,
                        "delta_pct": None,
                        "change": "REMOVED",
                    })
                else:
                    _walk(section, sub_p, s_val[k], c_val[k])
            return

        if isinstance(s_val, (int, float)) and isinstance(c_val, (int, float)) and not isinstance(s_val, bool):
            if abs(float(c_val) - float(s_val)) > 1e-6:
                pct = None
                if abs(float(s_val)) > 1e-9:
                    pct = round(((float(c_val) - float(s_val)) / abs(float(s_val))) * 100.0, 2)
                diffs.append({
                    "section": section,
                    "path": path,
                    "stock_value": s_val,
                    "custom_value": c_val,
                    "delta_pct": pct,
                    "change": "MODIFIED",
                })
            return

        if s_val != c_val:
            diffs.append({
                "section": section,
                "path": path,
                "stock_value": copy.deepcopy(s_val),
                "custom_value": copy.deepcopy(c_val),
                "delta_pct": None,
                "change": "MODIFIED",
            })

    for top_sec in (
        "factions",
        "difficulty_presets",
        "hull_balance_targets",
        "physiology_and_ew",
        "watch_officer",
        "npc_profiles",
        "economy",
    ):
        _walk(top_sec, top_sec, base.get(top_sec, {}), resolved.get(top_sec, {}))
    return diffs


def evaluate_attribute_pack(
    data: dict[str, Any],
    *,
    allow_stock_id: bool = False,
) -> dict[str, Any]:
    """Validate & normalize an Attribute Pack against physical, tactical, and zero-cheat economic laws."""
    if not isinstance(data, dict):
        raise ValueError("attribute_pack_must_be_object")

    pack_id = validate_identifier(data.get("pack_id"), "pack_id")
    if not allow_stock_id and pack_id in STOCK_ATTRIBUTE_PACK_IDS:
        raise ValueError(f"cannot_overwrite_stock_attribute_pack:{pack_id}")

    title = str(data.get("title") or pack_id).strip()
    if not title or len(title) > 120:
        raise ValueError("invalid_attribute_pack_title")
    description = str(data.get("description") or "").strip()[:400]

    stock = stock_canonical_attributes()
    warnings: list[str] = []

    # 1. Factions & Standing Matrix
    raw_factions = data.get("factions") if isinstance(data.get("factions"), dict) else stock["factions"]
    for req_f in CANONICAL_FACTIONS:
        if req_f not in raw_factions:
            raise ValueError(f"missing_canonical_faction:{req_f}")
    if len(raw_factions) > 12:
        raise ValueError("too_many_factions:max_12")

    faction_ids = [validate_identifier(fid, "faction_id") for fid in sorted(raw_factions.keys())]
    factions_out: dict[str, dict[str, Any]] = {}
    for fid in faction_ids:
        f_src = raw_factions.get(fid)
        if not isinstance(f_src, dict):
            raise ValueError(f"faction_entry_must_be_object:{fid}")
        f_stock = stock["factions"].get(fid, {})
        ftitle = str(f_src.get("title") or f_stock.get("title") or fid).strip()
        if not ftitle or len(ftitle) > 96:
            raise ValueError(f"invalid_faction_title:{fid}")
        init_rep = _req_int(f_src.get("initial_reputation", f_stock.get("initial_reputation", 0)), f"factions.{fid}.initial_reputation", -100, 100)
        dock_min = _req_int(f_src.get("dock_access_min_rep", f_stock.get("dock_access_min_rep", -25)), f"factions.{fid}.dock_access_min_rep", -100, 50)
        tariff = round(_req_finite_float(f_src.get("tariff_multiplier", f_stock.get("tariff_multiplier", 1.0)), f"factions.{fid}.tariff_multiplier", 0.50, 2.50), 3)
        if init_rep < dock_min:
            warnings.append(f"Faction '{fid}' initial_reputation ({init_rep}) starts below dock_access_min_rep ({dock_min}); starter ships will be denied docking clearance until reputation improves.")

        raw_rels = f_src.get("relations") if isinstance(f_src.get("relations"), dict) else {}
        rels_out: dict[str, int] = {}
        for other_id in faction_ids:
            if other_id == fid:
                if other_id in raw_rels and int(raw_rels[other_id]) < 0:
                    raise ValueError(f"faction_self_hostility_forbidden:{fid}")
                rels_out[other_id] = 100
            else:
                def_rel = f_stock.get("relations", {}).get(other_id, 0)
                rels_out[other_id] = _req_int(raw_rels.get(other_id, def_rel), f"factions.{fid}.relations.{other_id}", -100, 100)

        factions_out[fid] = {
            "faction_id": fid,
            "title": ftitle,
            "initial_reputation": init_rep,
            "dock_access_min_rep": dock_min,
            "tariff_multiplier": tariff,
            "relations": rels_out,
            "relation_tiers": {other: relation_score_to_tier(sc) for other, sc in rels_out.items()},
        }

    # 2. Difficulty Presets, Hull IR Balance Targets & Physiology / EW Constants
    raw_diff = data.get("difficulty_presets") if isinstance(data.get("difficulty_presets"), dict) else stock["difficulty_presets"]
    diff_out: dict[str, dict[str, Any]] = {}
    for dkey in VALID_DIFFICULTIES:
        d_src = raw_diff.get(dkey)
        if d_src is None:
            d_src = stock["difficulty_presets"][dkey]
        if not isinstance(d_src, dict):
            raise ValueError(f"difficulty_preset_must_be_object:{dkey}")
        d_stock = stock["difficulty_presets"][dkey]
        d_title = str(d_src.get("title") or d_stock["title"]).strip()[:80]
        diff_out[dkey] = {
            "title": d_title or d_stock["title"],
            "incoming_damage_scale": round(_req_finite_float(d_src.get("incoming_damage_scale", d_stock["incoming_damage_scale"]), f"difficulty_presets.{dkey}.incoming_damage_scale", 0.25, 3.00), 3),
            "outgoing_damage_scale": round(_req_finite_float(d_src.get("outgoing_damage_scale", d_stock["outgoing_damage_scale"]), f"difficulty_presets.{dkey}.outgoing_damage_scale", 0.25, 3.00), 3),
            "hostile_cooldown_scale": round(_req_finite_float(d_src.get("hostile_cooldown_scale", d_stock["hostile_cooldown_scale"]), f"difficulty_presets.{dkey}.hostile_cooldown_scale", 0.40, 2.50), 3),
            "sensor_range_scale": round(_req_finite_float(d_src.get("sensor_range_scale", d_stock["sensor_range_scale"]), f"difficulty_presets.{dkey}.sensor_range_scale", 0.50, 2.00), 3),
            "payout_scale": round(_req_finite_float(d_src.get("payout_scale", d_stock["payout_scale"]), f"difficulty_presets.{dkey}.payout_scale", 0.25, 3.00), 3),
            "g_stress_scale": round(_req_finite_float(d_src.get("g_stress_scale", d_stock["g_stress_scale"]), f"difficulty_presets.{dkey}.g_stress_scale", 0.25, 2.50), 3),
        }

    if diff_out["rookie"]["incoming_damage_scale"] > diff_out["belter_hardcore"]["incoming_damage_scale"]:
        warnings.append("Difficulty progression inversion: 'rookie' incoming_damage_scale exceeds 'belter_hardcore'.")

    raw_hulls = data.get("hull_balance_targets") if isinstance(data.get("hull_balance_targets"), dict) else stock["hull_balance_targets"]
    hull_targets_out: dict[str, dict[str, Any]] = {}
    for hid, h_stock in sorted(stock["hull_balance_targets"].items()):
        h_src = raw_hulls.get(hid, h_stock)
        if not isinstance(h_src, dict):
            raise ValueError(f"hull_balance_target_must_be_object:{hid}")
        hull_targets_out[hid] = {
            "role": str(h_src.get("role") or h_stock["role"]).strip()[:64] or h_stock["role"],
            "dark_ir_max_m": round(_req_finite_float(h_src.get("dark_ir_max_m", h_stock["dark_ir_max_m"]), f"hull_balance_targets.{hid}.dark_ir_max_m", 600.0, 6000.0), 1),
        }

    raw_phys = data.get("physiology_and_ew") if isinstance(data.get("physiology_and_ew"), dict) else stock["physiology_and_ew"]
    phys_out = {
        "g_juice_tolerance_mult": round(_req_finite_float(raw_phys.get("g_juice_tolerance_mult", STOCK_PHYSIOLOGY_AND_EW["g_juice_tolerance_mult"]), "physiology_and_ew.g_juice_tolerance_mult", 1.10, 2.50), 3),
        "jammer_power_mw": round(_req_finite_float(raw_phys.get("jammer_power_mw", STOCK_PHYSIOLOGY_AND_EW["jammer_power_mw"]), "physiology_and_ew.jammer_power_mw", 0.40, 4.00), 3),
        "lidar_ping_energy_mj": round(_req_finite_float(raw_phys.get("lidar_ping_energy_mj", STOCK_PHYSIOLOGY_AND_EW["lidar_ping_energy_mj"]), "physiology_and_ew.lidar_ping_energy_mj", 0.25, 5.00), 3),
        "heatsink_margin_warn_k": round(_req_finite_float(raw_phys.get("heatsink_margin_warn_k", STOCK_PHYSIOLOGY_AND_EW["heatsink_margin_warn_k"]), "physiology_and_ew.heatsink_margin_warn_k", 10.0, 120.0), 1),
        "spall_breach_chance_scale": round(_req_finite_float(raw_phys.get("spall_breach_chance_scale", STOCK_PHYSIOLOGY_AND_EW["spall_breach_chance_scale"]), "physiology_and_ew.spall_breach_chance_scale", 0.25, 2.50), 3),
    }

    # 3. Watch-Officer Doctrines & NPC Tactical AI Profiles
    raw_wo = data.get("watch_officer") if isinstance(data.get("watch_officer"), dict) else stock["watch_officer"]
    wo_out = {
        "decision_cadence_ticks": _req_int(raw_wo.get("decision_cadence_ticks", STOCK_WATCH_OFFICER_TUNING["decision_cadence_ticks"]), "watch_officer.decision_cadence_ticks", 5, 60),
        "stealth_reactor_cap": round(_req_finite_float(raw_wo.get("stealth_reactor_cap", STOCK_WATCH_OFFICER_TUNING["stealth_reactor_cap"]), "watch_officer.stealth_reactor_cap", 0.35, 0.90), 3),
        "stealth_heatsink_vent_margin_k": round(_req_finite_float(raw_wo.get("stealth_heatsink_vent_margin_k", STOCK_WATCH_OFFICER_TUNING["stealth_heatsink_vent_margin_k"]), "watch_officer.stealth_heatsink_vent_margin_k", 10.0, 100.0), 1),
        "pdc_close_defence_m": round(_req_finite_float(raw_wo.get("pdc_close_defence_m", STOCK_WATCH_OFFICER_TUNING["pdc_close_defence_m"]), "watch_officer.pdc_close_defence_m", 600.0, 3500.0), 1),
        "salvo_engage_range_m": round(_req_finite_float(raw_wo.get("salvo_engage_range_m", STOCK_WATCH_OFFICER_TUNING["salvo_engage_range_m"]), "watch_officer.salvo_engage_range_m", 1500.0, 12000.0), 1),
        "rocket_salvo_range_m": round(_req_finite_float(raw_wo.get("rocket_salvo_range_m", STOCK_WATCH_OFFICER_TUNING["rocket_salvo_range_m"]), "watch_officer.rocket_salvo_range_m", 800.0, 5000.0), 1),
        "helm_aggressive_close_m": round(_req_finite_float(raw_wo.get("helm_aggressive_close_m", STOCK_WATCH_OFFICER_TUNING["helm_aggressive_close_m"]), "watch_officer.helm_aggressive_close_m", 900.0, 6000.0), 1),
        "command_juice_stress_threshold": round(_req_finite_float(raw_wo.get("command_juice_stress_threshold", STOCK_WATCH_OFFICER_TUNING["command_juice_stress_threshold"]), "watch_officer.command_juice_stress_threshold", 0.45, 0.95), 3),
    }

    raw_npc = data.get("npc_profiles") if isinstance(data.get("npc_profiles"), dict) else stock["npc_profiles"]
    raider_src = raw_npc.get("raider_expanse", stock["npc_profiles"]["raider_expanse"])
    escort_src = raw_npc.get("escort_friendly", stock["npc_profiles"]["escort_friendly"])
    if not isinstance(raider_src, dict) or not isinstance(escort_src, dict):
        raise ValueError("npc_profile_must_be_object")

    raw_form = escort_src.get("formation_offset_m", STOCK_NPC_PROFILES["escort_friendly"]["formation_offset_m"])
    if not isinstance(raw_form, (list, tuple)) or len(raw_form) != 3:
        raise ValueError("invalid_escort_formation_offset_m")
    fx = round(_req_finite_float(raw_form[0], "npc_profiles.escort_friendly.formation_offset_m[0]", -1500.0, 1500.0), 1)
    fy = round(_req_finite_float(raw_form[1], "npc_profiles.escort_friendly.formation_offset_m[1]", -1500.0, 1500.0), 1)
    fz = round(_req_finite_float(raw_form[2], "npc_profiles.escort_friendly.formation_offset_m[2]", -1500.0, 1500.0), 1)
    form_dist = math.sqrt(fx * fx + fy * fy + fz * fz)
    if form_dist < 80.0:
        raise ValueError(f"escort_formation_clearance_violation:{form_dist:.1f}m_lt_80m")

    npc_out = {
        "raider_expanse": {
            "standoff_m": round(_req_finite_float(raider_src.get("standoff_m", STOCK_NPC_PROFILES["raider_expanse"]["standoff_m"]), "npc_profiles.raider_expanse.standoff_m", 600.0, 6000.0), 1),
            "max_evade_accel_mps2": round(_req_finite_float(raider_src.get("max_evade_accel_mps2", STOCK_NPC_PROFILES["raider_expanse"]["max_evade_accel_mps2"]), "npc_profiles.raider_expanse.max_evade_accel_mps2", 1.5, 18.0), 2),
            "pd_intercept_range_m": round(_req_finite_float(raider_src.get("pd_intercept_range_m", STOCK_NPC_PROFILES["raider_expanse"]["pd_intercept_range_m"]), "npc_profiles.raider_expanse.pd_intercept_range_m", 350.0, 1800.0), 1),
            "jink_period_ticks": _req_int(raider_src.get("jink_period_ticks", STOCK_NPC_PROFILES["raider_expanse"]["jink_period_ticks"]), "npc_profiles.raider_expanse.jink_period_ticks", 30, 240),
        },
        "escort_friendly": {
            "pd_intercept_range_m": round(_req_finite_float(escort_src.get("pd_intercept_range_m", STOCK_NPC_PROFILES["escort_friendly"]["pd_intercept_range_m"]), "npc_profiles.escort_friendly.pd_intercept_range_m", 350.0, 1800.0), 1),
            "formation_offset_m": [fx, fy, fz],
        },
    }

    # 4. Economy: Commodities, 6h Station Upkeep & Archetype Production Recipes
    raw_econ = data.get("economy") if isinstance(data.get("economy"), dict) else stock["economy"]
    raw_comms = raw_econ.get("commodities") if isinstance(raw_econ.get("commodities"), dict) else stock["economy"]["commodities"]
    for cid in COMMODITY_SPECS:
        if cid not in raw_comms:
            raise ValueError(f"missing_canonical_commodity:{cid}")
    unknown_comms = set(raw_comms.keys()) - set(COMMODITY_SPECS.keys())
    if unknown_comms:
        raise ValueError(f"unknown_commodity_ids:{sorted(unknown_comms)}")

    comms_out: dict[str, dict[str, Any]] = {}
    for cid, spec in sorted(COMMODITY_SPECS.items()):
        c_src = raw_comms[cid]
        if not isinstance(c_src, dict):
            raise ValueError(f"commodity_entry_must_be_object:{cid}")
        min_p = _req_int(c_src.get("min_price_minor", spec.min_price_minor), f"economy.commodities.{cid}.min_price_minor", 10, 150_000)
        base_p = _req_int(c_src.get("base_price_minor", spec.base_price_minor), f"economy.commodities.{cid}.base_price_minor", 10, 150_000)
        max_p = _req_int(c_src.get("max_price_minor", spec.max_price_minor), f"economy.commodities.{cid}.max_price_minor", 10, 250_000)
        if not (min_p <= base_p <= max_p):
            raise ValueError(f"inverted_commodity_price_band:{cid}:{min_p}<={base_p}<={max_p}")
        kg_per_m = _req_finite_float(c_src.get("kg_per_minor_unit", spec.kg_per_minor_unit), f"economy.commodities.{cid}.kg_per_minor_unit", 0.0005, 0.050)
        tgt_m = _req_int(c_src.get("target_stock_minor", spec.target_stock_minor), f"economy.commodities.{cid}.target_stock_minor", 10_000, 50_000_000)
        comms_out[cid] = {
            "commodity_id": cid,
            "name": str(c_src.get("name") or spec.name).strip()[:80] or spec.name,
            "unit": spec.unit,
            "kg_per_minor_unit": kg_per_m,
            "base_price_minor": base_p,
            "min_price_minor": min_p,
            "max_price_minor": max_p,
            "target_stock_minor": tgt_m,
        }

    raw_upkeep = raw_econ.get("station_upkeep_6h") if isinstance(raw_econ.get("station_upkeep_6h"), dict) else stock["economy"]["station_upkeep_6h"]
    unknown_upkeep = set(raw_upkeep.keys()) - set(COMMODITY_SPECS.keys())
    if unknown_upkeep:
        raise ValueError(f"unknown_upkeep_commodity:{sorted(unknown_upkeep)}")
    upkeep_out: dict[str, float] = {}
    for cid in sorted(set(STATION_UPKEEP_6H.keys()) | set(raw_upkeep.keys())):
        def_u = STATION_UPKEEP_6H.get(cid, 0.0)
        upkeep_out[cid] = round(_req_finite_float(raw_upkeep.get(cid, def_u), f"economy.station_upkeep_6h.{cid}", 0.0, 25.0), 3)

    raw_recipes = raw_econ.get("archetype_recipes") if isinstance(raw_econ.get("archetype_recipes"), dict) else stock["economy"]["archetype_recipes"]
    stock_recipes = stock["economy"]["archetype_recipes"]
    unknown_archs = set(raw_recipes.keys()) - set(stock_recipes.keys())
    if unknown_archs:
        raise ValueError(f"unknown_station_archetype:{sorted(unknown_archs)}")

    recipes_out: dict[str, dict[str, Any]] = {}
    produced_across_archetypes: set[str] = set()
    for arch, s_rec in sorted(stock_recipes.items()):
        r_src = raw_recipes.get(arch, s_rec)
        if not isinstance(r_src, dict):
            raise ValueError(f"archetype_recipe_must_be_object:{arch}")
        rec_id = validate_identifier(r_src.get("recipe_id", s_rec["recipe_id"]), f"archetype_recipes.{arch}.recipe_id")
        cyc_h = round(_req_finite_float(r_src.get("cycle_hours", s_rec["cycle_hours"]), f"archetype_recipes.{arch}.cycle_hours", 0.5, 48.0), 2)
        in_raw = r_src.get("inputs")
        out_raw = r_src.get("outputs")
        if not isinstance(in_raw, dict) or len(in_raw) == 0:
            raise ValueError(f"recipe_requires_finite_inputs:{arch}:{rec_id}")
        if not isinstance(out_raw, dict) or len(out_raw) == 0:
            raise ValueError(f"recipe_requires_positive_outputs:{arch}:{rec_id}")

        in_clean: dict[str, float] = {}
        for cid, qty in sorted(in_raw.items()):
            if cid not in COMMODITY_SPECS:
                raise ValueError(f"recipe_unknown_input_commodity:{arch}:{cid}")
            in_clean[cid] = round(_req_finite_float(qty, f"archetype_recipes.{arch}.inputs.{cid}", 0.1, 2500.0), 3)

        out_clean: dict[str, float] = {}
        for cid, qty in sorted(out_raw.items()):
            if cid not in COMMODITY_SPECS:
                raise ValueError(f"recipe_unknown_output_commodity:{arch}:{cid}")
            q_val = round(_req_finite_float(qty, f"archetype_recipes.{arch}.outputs.{cid}", 0.1, 2500.0), 3)
            if cid in in_clean and q_val >= in_clean[cid] - 1e-6:
                raise ValueError(f"recipe_self_amplification_forbidden:{arch}:{cid}")
            out_clean[cid] = q_val
            produced_across_archetypes.add(cid)

        recipes_out[arch] = {
            "archetype": arch,
            "recipe_id": rec_id,
            "cycle_hours": cyc_h,
            "inputs": in_clean,
            "outputs": out_clean,
        }

    for up_cid, up_qty in upkeep_out.items():
        if up_qty > 0.0 and up_cid not in produced_across_archetypes:
            warnings.append(f"Upkeep commodity '{up_cid}' ({up_qty}/6h/station) is not produced by any station archetype recipe — inevitable long-term depletion.")

    resolved: dict[str, Any] = {
        "pack_id": pack_id,
        "title": title,
        "description": description,
        "factions": factions_out,
        "difficulty_presets": diff_out,
        "hull_balance_targets": hull_targets_out,
        "physiology_and_ew": phys_out,
        "watch_officer": wo_out,
        "npc_profiles": npc_out,
        "economy": {
            "commodities": comms_out,
            "station_upkeep_6h": upkeep_out,
            "archetype_recipes": recipes_out,
        },
    }

    diffs = compute_attribute_diff(resolved, baseline=stock)

    # Estimate Sol-wide 6h max theoretical production vs 35-station upkeep for instant static guidance
    est_station_count = 35
    upkeep_6h_total = {cid: round(qty * est_station_count, 2) for cid, qty in upkeep_out.items() if qty > 0.0}
    prod_6h_per_arch_instance: dict[str, float] = {}
    for rdoc in recipes_out.values():
        scale_6h = 6.0 / max(0.5, float(rdoc["cycle_hours"]))
        for cid, o_qty in rdoc["outputs"].items():
            # Typical ~2 stations per archetype across Sol's 35 stations
            prod_6h_per_arch_instance[cid] = round(prod_6h_per_arch_instance.get(cid, 0.0) + o_qty * scale_6h * 2.0, 2)
    for cid, req_tot in upkeep_6h_total.items():
        est_prod = prod_6h_per_arch_instance.get(cid, 0.0)
        if est_prod < req_tot:
            warnings.append(
                f"Estimated Sol 6h upkeep for '{cid}' ({req_tot:.1f}) exceeds nominal recipe capacity (~{est_prod:.1f}) — run the 30-Day Economy Simulator to inspect regional stockout curves."
            )

    metrics = {
        "modified_count": len(diffs),
        "faction_count": len(factions_out),
        "commodity_count": len(comms_out),
        "archetype_recipe_count": len(recipes_out),
        "sol_6h_upkeep_estimate": upkeep_6h_total,
        "sol_6h_nominal_output_estimate": prod_6h_per_arch_instance,
    }
    return {
        "valid": True,
        "resolved": resolved,
        "diffs": diffs,
        "metrics": metrics,
        "warnings": warnings,
    }


def resolve_attribute_pack(
    pack_or_id: str | dict[str, Any] | None,
    *,
    registry: Any | None = None,
) -> dict[str, Any] | None:
    """Resolve an optional pack ID or raw pack dict into a validated Attribute Pack dictionary."""
    if pack_or_id is None or pack_or_id == "" or pack_or_id == STOCK_ATTRIBUTE_PACK_ID:
        return None
    if isinstance(pack_or_id, dict):
        pid = str(pack_or_id.get("pack_id") or "inline_attribute_pack")
        doc = dict(pack_or_id)
        doc["pack_id"] = pid
        return evaluate_attribute_pack(doc, allow_stock_id=(pid == STOCK_ATTRIBUTE_PACK_ID))["resolved"]
    pid_str = str(pack_or_id).strip().lower()
    if not pid_str or pid_str == STOCK_ATTRIBUTE_PACK_ID:
        return None
    reg = registry
    if reg is None:
        from .registry import get_content_registry

        reg = get_content_registry()
    loaded = reg.get_attribute_pack(pid_str)
    if loaded is None:
        raise ValueError(f"unknown_attribute_pack:{pid_str}")
    return loaded
