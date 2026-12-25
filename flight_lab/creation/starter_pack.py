"""Bundled Outer Frontier Starter Content Pack installer for Creation Suite (CS-11 · ADR-137).

Installs 2 validated custom hulls (`frontier_runner`, `vesta_barge`) and 2 validated custom
missions (`frontier_ceres_express`, `frontier_adrift_salvage`) into the user overlay and
packages them into a verified, enabled `outer_frontier_pack.ssv3pack` archive.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from .mission_editor import build_preset_mission
from .pack_manager import build_ssv3pack, list_packs_status
from .registry import ContentRegistry, resolve_content_dir

STARTER_PACK_ID = "outer_frontier_pack"
STARTER_PACK_VERSION = "1.0.0"
STARTER_PACK_TITLE = "Outer Frontier Starter Pack"
STARTER_PACK_AUTHOR = "Belt Yardworks"
STARTER_PACK_DESCRIPTION = (
    "Ships two ready-to-fly Frontier hulls (Frontier Runner & Vesta Barge) "
    "and two verified orbital rendezvous and salvage missions."
)

STARTER_HULL_IDS = ("frontier_runner", "vesta_barge")
STARTER_SCENARIO_IDS = ("frontier_ceres_express", "frontier_adrift_salvage")


def _build_starter_hull_specs(reg: ContentRegistry) -> list[dict[str, Any]]:
    """Build custom starter hull manifests derived non-destructively from stock templates."""
    base_runner = copy.deepcopy(reg.get_hull("corvette_escort") or {})
    for drop_k in ("is_stock", "shipyard_metrics", "inertia_diag_kg_m2"):
        base_runner.pop(drop_k, None)
    base_runner.update({
        "hull_id": "frontier_runner",
        "title": "Frontier Runner · Long-Leg Courier",
        "role_class": "escort",
        "visual_model": "corvette_escort",
        "dry_mass_kg": 980.0,
        "main_fuel_cap_kg": 320.0,
        "rcs_fuel_cap_kg": 75.0,
        "cargo_cap_kg": 350.0,
        "main_max_n": 34_000.0,
        "main_ve": 38_000.0,
        "max_safe_g": 2.4,
        "reactor_max_mw": 22.0,
        "radiator_area_m2": 36.0,
        "railgun_ammo_cap": 20,
        "torpedo_ammo_cap": 4,
        "hardpoints": {
            "pd_turrets": 2,
            "railguns": 1,
            "torpedo_tubes": 1,
            "cm_racks": 16,
            "tether_winch": 0,
        },
    })

    base_barge = copy.deepcopy(reg.get_hull("heavy_tug") or {})
    for drop_k in ("is_stock", "shipyard_metrics", "inertia_diag_kg_m2"):
        base_barge.pop(drop_k, None)
    base_barge.update({
        "hull_id": "vesta_barge",
        "title": "Vesta Barge · Heavy Freight & Salvage",
        "role_class": "tug",
        "visual_model": "heavy_tug",
        "dry_mass_kg": 2150.0,
        "main_fuel_cap_kg": 520.0,
        "rcs_fuel_cap_kg": 140.0,
        "cargo_cap_kg": 1800.0,
        "main_max_n": 28_000.0,
        "main_ve": 32_000.0,
        "max_safe_g": 1.3,
        "reactor_max_mw": 18.0,
        "radiator_area_m2": 32.0,
        "railgun_ammo_cap": 0,
        "torpedo_ammo_cap": 0,
        "hardpoints": {
            "pd_turrets": 1,
            "railguns": 0,
            "torpedo_tubes": 0,
            "cm_racks": 6,
            "tether_winch": 1,
        },
    })
    return [base_runner, base_barge]


def _build_starter_scenario_specs() -> list[dict[str, Any]]:
    """Build custom starter missions referencing the Outer Frontier custom hulls."""
    express = build_preset_mission("orbital_dock", "frontier_ceres_express")
    express["title"] = "Frontier Ceres Express"
    express["ship"]["hull_id"] = "frontier_runner"
    express["briefing"] = (
        "Fly the long-leg Frontier Runner on an expedited orbital rendezvous above Ceres Moonlet "
        "and dock cleanly at Orbital Depot Alpha."
    )
    express["role_hint"] = "Helm + Engineering · Orbital rendezvous in the Frontier Runner"

    salvage = build_preset_mission("tether_rescue", "frontier_adrift_salvage")
    salvage["title"] = "Frontier Adrift Salvage"
    salvage["ship"]["hull_id"] = "vesta_barge"
    salvage["briefing"] = (
        "Pilot the Vesta Barge to intercept adrift Prospect Barge 01, latch the magnetic tow tether "
        "within 85 m, and haul it back to Tycho Collar."
    )
    salvage["role_hint"] = "Helm + Tow Ops · Heavy freight & derelict tow recovery"
    return [express, salvage]


def describe_outer_frontier_starter_pack(*, content_dir: str | Path | None = None) -> dict[str, Any]:
    """Return metadata and current install status for the bundled Outer Frontier Starter Pack."""
    cdir = resolve_content_dir(content_dir)
    reg = ContentRegistry(cdir)
    packs = list_packs_status(cdir)
    installed_ids = {str(p.get("pack_id") or "") for p in packs.get("installed_packs", ())}
    hulls_present = [hid for hid in STARTER_HULL_IDS if hid in reg.list_hull_ids()]
    scenarios_present = [sid for sid in STARTER_SCENARIO_IDS if reg.has_scenario(sid)]
    return {
        "ok": True,
        "pack_id": STARTER_PACK_ID,
        "version": STARTER_PACK_VERSION,
        "title": STARTER_PACK_TITLE,
        "author": STARTER_PACK_AUTHOR,
        "description": STARTER_PACK_DESCRIPTION,
        "hulls": list(STARTER_HULL_IDS),
        "scenarios": list(STARTER_SCENARIO_IDS),
        "installed": (STARTER_PACK_ID in installed_ids)
        and len(hulls_present) == len(STARTER_HULL_IDS)
        and len(scenarios_present) == len(STARTER_SCENARIO_IDS),
        "hulls_present": hulls_present,
        "scenarios_present": scenarios_present,
        "content_hash": reg.content_hash,
    }


def install_outer_frontier_starter_pack(
    *,
    content_dir: str | Path | None = None,
    overwrite: bool = True,
) -> dict[str, Any]:
    """Install the validated Outer Frontier hulls + missions and register `outer_frontier_pack.ssv3pack`."""
    cdir = resolve_content_dir(content_dir)
    reg = ContentRegistry(cdir)

    installed_hulls: list[str] = []
    for hull_spec in _build_starter_hull_specs(reg):
        hid = str(hull_spec["hull_id"])
        if overwrite or not (cdir / "hulls" / f"{hid}.json").exists():
            reg.save_item("hulls", hull_spec)
        installed_hulls.append(hid)

    installed_scenarios: list[str] = []
    for scen_spec in _build_starter_scenario_specs():
        sid = str(scen_spec["scenario_id"])
        if overwrite or not (cdir / "scenarios" / f"{sid}.json").exists():
            reg.save_item("scenarios", scen_spec)
        installed_scenarios.append(sid)

    pack_spec = {
        "pack_id": STARTER_PACK_ID,
        "title": STARTER_PACK_TITLE,
        "version": STARTER_PACK_VERSION,
        "author": STARTER_PACK_AUTHOR,
        "description": STARTER_PACK_DESCRIPTION,
        "include": {
            "hulls": list(STARTER_HULL_IDS),
            "scenarios": list(STARTER_SCENARIO_IDS),
        },
    }
    raw_b, manifest = build_ssv3pack(pack_spec, content_dir=cdir, write_to_overlay=True)
    reg.reload(force=True)
    return {
        "ok": True,
        "pack_id": manifest["pack_id"],
        "version": manifest["version"],
        "title": manifest["title"],
        "installed_hulls": installed_hulls,
        "installed_scenarios": installed_scenarios,
        "archive_bytes": len(raw_b),
        "archive_sha256": manifest["archive_sha256"],
        "file_count": manifest["file_count"],
        "content_hash": reg.content_hash,
        "manifest": manifest,
    }
