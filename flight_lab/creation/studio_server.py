"""Zero-dependency Creation Suite REST dispatcher & standalone local HTTP server (CS-01 · ADR-095).

Mounted under `/api/v2/creator/*` on:
1. Standalone `CreatorStudioServer` (`python3 -m flight_lab.creation_cli serve --port 8780`)
2. Persistent Universe `PersistentApiGateway` (`gateway_v2.py`)
3. Tactical/Standalone `ShipApiGateway` (`api_gateway.py`)
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Callable
import urllib.parse

from .attributes_schema import (
    STOCK_ATTRIBUTE_PACK_ID,
    build_preset_attribute_pack,
    evaluate_attribute_pack,
    stock_canonical_attributes,
)
from .economy_sim import simulate_sol_economy
from .kitbash_schema import (
    STOCK_KITBASH_IDS,
    build_preset_kitbash,
    evaluate_kitbash_design,
)
from .mission_editor import (
    VALID_AI_PROFILES,
    VALID_CONTRACT_KINDS,
    VALID_OBJECTIVES,
    build_preset_mission,
    compute_circular_orbit_state,
    evaluate_mission_design,
)
from .registry import ContentRegistry, REPO_ROOT, get_content_registry
from .shipyard_validator import evaluate_shipyard_design, validate_custom_engine_spec
from .star_system_builder import (
    STOCK_CATALOGUE_IDS,
    build_celestial_catalogue_from_manifest,
    build_preset_star_system,
    compute_transfer_matrix,
    evaluate_star_system_design,
)
from .story_linter import (
    build_preset_campaign,
    build_preset_story,
    evaluate_campaign_design,
    evaluate_narrative_design,
    simulate_narrative_walkthrough,
)
from .weapons_schema import validate_identifier, validate_pdc_spec, validate_weapon_spec

WEB_ROOT = REPO_ROOT / "web_cockpit"
ICONS_DIR = REPO_ROOT / "cockpit" / "assets" / "icons"
FONTS_DIR = REPO_ROOT / "cockpit" / "assets" / "fonts"
THEME_TOKENS_PATH = REPO_ROOT / "cockpit" / "theme" / "tokens.json"

ALLOWED_PLAYTEST_SCENARIOS = frozenset({
    "flight_lab_02",
    "encounter_01",
    "orbital_skirmish_01",
    "sector_01",
    "sector_sandbox_v2",
    "expanse_transit_01",
})


def dispatch_creator_api(
    method: str,
    path: str,
    data: dict[str, Any],
    *,
    registry: ContentRegistry | None = None,
    can_write: bool = True,
    on_spawn_pu_ship: Callable[..., dict[str, Any]] | None = None,
    allow_playtest_launch: bool = False,
    admin_principal_id: str = "acc_admin",
) -> tuple[int, dict[str, Any]] | None:
    """Handle `/api/v2/creator/*` routes cleanly. Returns `(http_status, payload)` or `None` if path doesn't match."""
    if not path.startswith("/api/v2/creator/"):
        return None
    reg = registry if registry is not None else get_content_registry()

    if method == "GET" and path == "/api/v2/creator/catalogue":
        cat = reg.full_catalogue()
        cat["can_write"] = bool(can_write)
        cat["pu_spawn_available"] = bool(on_spawn_pu_ship is not None)
        cat["playtest_available"] = bool(allow_playtest_launch)
        cat["playtest_scenarios"] = sorted(set(ALLOWED_PLAYTEST_SCENARIOS) | set(reg.list_custom_scenario_ids()))
        cat["valid_objectives"] = sorted(VALID_OBJECTIVES)
        cat["valid_ai_profiles"] = sorted(VALID_AI_PROFILES)
        cat["valid_contract_kinds"] = sorted(VALID_CONTRACT_KINDS)
        cat["live_director_available"] = True
        cat["attribute_studio_available"] = True
        cat["star_system_builder_available"] = True
        cat["kitbash_studio_available"] = True
        cat["proving_grounds_available"] = True
        cat["pack_manager_available"] = True
        from .pack_manager import build_pack_sync_manifest
        from .proving_grounds import list_saved_replays

        cat["saved_replays"] = list_saved_replays(reg.content_dir)
        cat["pack_sync"] = build_pack_sync_manifest(reg.content_dir)
        return 200, cat

    if method == "GET" and path == "/api/v2/creator/proving/presets":
        from .proving_grounds import PROVING_PRESETS

        return 200, {"ok": True, "presets": PROVING_PRESETS}

    if method == "GET" and path == "/api/v2/creator/proving/replays":
        from .proving_grounds import list_saved_replays

        return 200, {"ok": True, "replays": list_saved_replays(reg.content_dir)}

    if method == "GET" and path.startswith("/api/v2/creator/proving/spline/"):
        from .proving_grounds import get_replay_spline

        rid = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        try:
            sp = get_replay_spline(rid, content_dir=reg.content_dir)
            return 200, {"ok": True, "replay_id": rid, "spline": sp}
        except KeyError as exc:
            return 404, {"ok": False, "error": str(exc)}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/proving/run":
        from .proving_grounds import run_proving_grounds

        cfg = data.get("config") if isinstance(data.get("config"), dict) else data
        if not isinstance(cfg, dict):
            return 400, {"ok": False, "error": "proving_config_object_required"}
        if bool(cfg.get("save_replay", True)) and not can_write:
            return 403, {"ok": False, "error": "creator_write_requires_admin"}
        try:
            res = run_proving_grounds(cfg, content_dir=reg.content_dir)
            return 200, res
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path == "/api/v2/creator/packs/list":
        from .pack_manager import list_packs_status

        return 200, list_packs_status(reg.content_dir)

    if method == "GET" and path == "/api/v2/creator/starter-pack":
        from .starter_pack import describe_outer_frontier_starter_pack

        return 200, describe_outer_frontier_starter_pack(content_dir=reg.content_dir)

    if method == "GET" and path == "/api/v2/creator/packs/sync-manifest":
        from .pack_manager import build_pack_sync_manifest

        return 200, build_pack_sync_manifest(reg.content_dir)

    if method == "GET" and path.startswith("/api/v2/creator/packs/download/"):
        from .pack_manager import get_pack_archive_bytes

        pid = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        try:
            raw_b = get_pack_archive_bytes(pid, content_dir=reg.content_dir)
            return 200, {
                "ok": True,
                "pack_id": pid,
                "filename": f"{pid}.ssv3pack",
                "archive_bytes": len(raw_b),
                "archive_sha256": hashlib.sha256(raw_b).hexdigest(),
                "content_b64": base64.b64encode(raw_b).decode("ascii"),
            }
        except KeyError as exc:
            return 404, {"ok": False, "error": str(exc)}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/themes/preset/"):
        from .pack_manager import build_preset_theme, evaluate_theme_preset

        kind = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        ev = evaluate_theme_preset(build_preset_theme(kind))
        return 200, {"ok": True, "theme": ev["resolved"], "metrics": ev["metrics"]}

    if method == "GET" and path.startswith("/api/v2/creator/hotas/preset/"):
        from .pack_manager import build_preset_hotas, evaluate_hotas_preset

        kind = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        ev = evaluate_hotas_preset(build_preset_hotas(kind))
        return 200, {"ok": True, "hotas": ev["resolved"], "metrics": ev["metrics"]}

    if method == "GET" and path.startswith("/api/v2/creator/kitbash/preset/"):
        preset_kind = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        try:
            doc = build_preset_kitbash(preset_kind)
            ev = evaluate_kitbash_design(doc, content_dir=reg.content_dir)
            return 200, {
                "ok": True,
                "kitbash": ev["resolved"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/kitbash/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            kb_id = urllib.parse.unquote(parts[4]).strip().lower()
            doc = reg.get_kitbash(kb_id)
            if doc is None:
                return 404, {"ok": False, "error": f"unknown_kitbash:{kb_id}"}
            try:
                ev = evaluate_kitbash_design(doc, content_dir=reg.content_dir)
                return 200, {
                    "ok": True,
                    "kitbash": ev["resolved"],
                    "metrics": ev["metrics"],
                    "warnings": ev["warnings"],
                }
            except Exception as exc:
                return 200, {"ok": True, "kitbash": doc, "metrics": None, "warnings": [str(exc)]}

    if method == "POST" and path == "/api/v2/creator/kitbash/validate":
        kb_data = (
            data.get("kitbash")
            if isinstance(data.get("kitbash"), dict)
            else (data.get("data") if isinstance(data.get("data"), dict) else data)
        )
        if not isinstance(kb_data, dict):
            return 400, {"ok": False, "valid": False, "error": "kitbash_object_required"}
        try:
            kid_in = str(kb_data.get("kitbash_id") or "").strip().lower()
            allow_stock = bool(data.get("allow_stock_id", False)) and kid_in in STOCK_KITBASH_IDS
            ev = evaluate_kitbash_design(kb_data, content_dir=reg.content_dir, allow_stock_id=allow_stock)
            return 200, {
                "ok": True,
                "valid": True,
                "category": "kitbash",
                "resolved": ev["resolved"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 200, {"ok": True, "valid": False, "category": "kitbash", "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/catalogues/preset/"):
        preset_kind = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        try:
            doc = build_preset_star_system(preset_kind)
            ev = evaluate_star_system_design(doc, verify_live_planner=True)
            return 200, {
                "ok": True,
                "catalogue": ev["resolved"],
                "catalogue_hash": ev["catalogue_hash"],
                "transfer_matrix": ev["transfer_matrix"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/catalogues/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            cat_id = urllib.parse.unquote(parts[4]).strip().lower()
            doc = reg.get_catalogue_manifest(cat_id)
            if doc is None:
                return 404, {"ok": False, "error": f"unknown_catalogue:{cat_id}"}
            try:
                ev = evaluate_star_system_design(
                    doc,
                    allow_stock_id=(cat_id in STOCK_CATALOGUE_IDS),
                    verify_live_planner=(cat_id not in ("sol", "pu-sol-system-v1", "stock_sol")),
                )
                return 200, {
                    "ok": True,
                    "catalogue": ev["resolved"],
                    "catalogue_hash": ev["catalogue_hash"],
                    "transfer_matrix": ev["transfer_matrix"],
                    "metrics": ev["metrics"],
                    "warnings": ev["warnings"],
                }
            except Exception as exc:
                return 200, {
                    "ok": True,
                    "catalogue": doc,
                    "catalogue_hash": "",
                    "transfer_matrix": None,
                    "metrics": None,
                    "warnings": [str(exc)],
                }

    if method == "POST" and path == "/api/v2/creator/catalogues/validate":
        cat_data = (
            data.get("catalogue")
            if isinstance(data.get("catalogue"), dict)
            else (data.get("data") if isinstance(data.get("data"), dict) else data)
        )
        if not isinstance(cat_data, dict):
            return 400, {"ok": False, "valid": False, "error": "catalogue_object_required"}
        try:
            cid_in = str(cat_data.get("catalogue_id") or "").strip().lower()
            allow_stock = bool(data.get("allow_stock_id", False)) and cid_in in STOCK_CATALOGUE_IDS
            verify_lp = bool(data.get("verify_live_planner", False))
            ev = evaluate_star_system_design(cat_data, allow_stock_id=allow_stock, verify_live_planner=verify_lp)
            return 200, {
                "ok": True,
                "valid": True,
                "category": "catalogues",
                "resolved": ev["resolved"],
                "catalogue_hash": ev["catalogue_hash"],
                "transfer_matrix": ev["transfer_matrix"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 200, {"ok": True, "valid": False, "category": "catalogues", "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/catalogues/transfer-matrix":
        cat_data = (
            data.get("catalogue")
            if isinstance(data.get("catalogue"), dict)
            else (data.get("data") if isinstance(data.get("data"), dict) else None)
        )
        if cat_data is None and data.get("catalogue_id"):
            cat_data = reg.get_catalogue_manifest(str(data["catalogue_id"]))
            if cat_data is None:
                return 404, {"ok": False, "error": f"unknown_catalogue:{data['catalogue_id']}"}
        if not isinstance(cat_data, dict):
            return 400, {"ok": False, "error": "catalogue_object_required"}
        try:
            cat_obj = build_celestial_catalogue_from_manifest(cat_data)
            mat = compute_transfer_matrix(cat_obj, epoch_ns=int(data.get("epoch_ns", 0)))
            return 200, {"ok": True, "catalogue_hash": cat_obj.catalogue_hash, "transfer_matrix": mat}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/attributes/preset/"):
        preset_kind = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        try:
            pack_doc = build_preset_attribute_pack(preset_kind)
            ev = evaluate_attribute_pack(pack_doc, allow_stock_id=True)
            return 200, {
                "ok": True,
                "attribute_pack": ev["resolved"],
                "diffs": ev["diffs"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
                "stock_baseline": stock_canonical_attributes(),
            }
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/attributes/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            pack_id = urllib.parse.unquote(parts[4]).strip().lower()
            doc = reg.get_attribute_pack(pack_id)
            if doc is None:
                return 404, {"ok": False, "error": f"unknown_attribute_pack:{pack_id}"}
            try:
                ev = evaluate_attribute_pack(doc, allow_stock_id=(pack_id == STOCK_ATTRIBUTE_PACK_ID))
                return 200, {
                    "ok": True,
                    "attribute_pack": doc,
                    "diffs": ev["diffs"],
                    "metrics": ev["metrics"],
                    "warnings": ev["warnings"],
                    "stock_baseline": stock_canonical_attributes(),
                }
            except Exception as exc:
                return 200, {
                    "ok": True,
                    "attribute_pack": doc,
                    "diffs": [],
                    "metrics": None,
                    "warnings": [str(exc)],
                    "stock_baseline": stock_canonical_attributes(),
                }

    if method == "POST" and path == "/api/v2/creator/attributes/validate":
        pack_data = (
            data.get("attribute_pack")
            if isinstance(data.get("attribute_pack"), dict)
            else (data.get("data") if isinstance(data.get("data"), dict) else data)
        )
        if not isinstance(pack_data, dict):
            return 400, {"ok": False, "valid": False, "error": "attribute_pack_object_required"}
        try:
            pid_in = str(pack_data.get("pack_id") or "")
            allow_stock = bool(data.get("allow_stock_id", False)) and pid_in == STOCK_ATTRIBUTE_PACK_ID
            ev = evaluate_attribute_pack(pack_data, allow_stock_id=allow_stock)
            return 200, {
                "ok": True,
                "valid": True,
                "category": "attributes",
                "resolved": ev["resolved"],
                "diffs": ev["diffs"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 200, {"ok": True, "valid": False, "category": "attributes", "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/economy/simulate":
        pack_data: dict[str, Any] | None = None
        if isinstance(data.get("attribute_pack"), dict):
            pack_data = data["attribute_pack"]
        elif isinstance(data.get("data"), dict):
            pack_data = data["data"]
        elif data.get("pack_id"):
            pack_data = reg.get_attribute_pack(str(data["pack_id"]))
            if pack_data is None:
                return 404, {"ok": False, "error": f"unknown_attribute_pack:{data['pack_id']}"}
        try:
            sim_res = simulate_sol_economy(
                pack_data,
                days=int(data.get("days", 30)),
                npc_count=int(data.get("npc_count", 72)),
                seed=int(data.get("seed", 2026)),
            )
            return 200, sim_res
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/story/preset/"):
        preset_kind = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        try:
            narr_doc = build_preset_story(preset_kind, f"custom_{preset_kind}_01")
            ev = evaluate_narrative_design(narr_doc, registry=reg)
            return 200, {
                "ok": True,
                "narrative": ev["resolved"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/story/validate":
        narr_data = data.get("narrative") if isinstance(data.get("narrative"), dict) else data.get("data")
        if not isinstance(narr_data, dict):
            return 400, {"ok": False, "valid": False, "error": "narrative_object_required"}
        scen_ctx: dict[str, Any] | None = data.get("scenario") if isinstance(data.get("scenario"), dict) else None
        if scen_ctx is None and data.get("scenario_id"):
            scen_ctx = reg.get_scenario(str(data["scenario_id"]))
        try:
            ev = evaluate_narrative_design(
                narr_data,
                scenario_context=scen_ctx,
                incoming_flags=data.get("incoming_flags") if isinstance(data.get("incoming_flags"), dict) else None,
                registry=reg,
            )
            return 200, {
                "ok": True,
                "valid": True,
                "category": "story",
                "resolved": ev["resolved"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 200, {"ok": True, "valid": False, "category": "story", "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/story/simulate":
        narr_data = data.get("narrative") if isinstance(data.get("narrative"), dict) else data.get("data")
        if not isinstance(narr_data, dict):
            return 400, {"ok": False, "error": "narrative_object_required"}
        scen_ctx = data.get("scenario") if isinstance(data.get("scenario"), dict) else None
        if scen_ctx is None and data.get("scenario_id"):
            scen_ctx = reg.get_scenario(str(data["scenario_id"]))
        try:
            sim_out = simulate_narrative_walkthrough(
                narr_data,
                steps=data.get("steps") if isinstance(data.get("steps"), list) else (),
                initial_iff=str(data.get("initial_iff") or "COALITION"),
                iff_compromised=bool(data.get("iff_compromised", False)),
                scenario_context=scen_ctx,
            )
            return 200, sim_out
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/campaigns/preset/"):
        preset_kind = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        try:
            camp_doc = build_preset_campaign(preset_kind, f"custom_{preset_kind}_01")
            ev = evaluate_campaign_design(camp_doc, registry=reg)
            return 200, {
                "ok": True,
                "campaign": ev["resolved"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/campaigns/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            camp_id = urllib.parse.unquote(parts[4]).strip().lower()
            doc = reg.get_campaign(camp_id)
            if doc is None:
                return 404, {"ok": False, "error": f"unknown_campaign:{camp_id}"}
            try:
                ev = evaluate_campaign_design(doc, registry=reg)
                return 200, {"ok": True, "campaign": doc, "metrics": ev["metrics"], "warnings": ev["warnings"]}
            except Exception as exc:
                return 200, {"ok": True, "campaign": doc, "metrics": None, "warnings": [str(exc)]}

    if method == "POST" and path == "/api/v2/creator/campaigns/validate":
        camp_data = data.get("campaign") if isinstance(data.get("campaign"), dict) else (
            data.get("data") if isinstance(data.get("data"), dict) else data
        )
        if not isinstance(camp_data, dict):
            return 400, {"ok": False, "valid": False, "error": "campaign_object_required"}
        try:
            ev = evaluate_campaign_design(camp_data, registry=reg)
            return 200, {
                "ok": True,
                "valid": True,
                "category": "campaigns",
                "resolved": ev["resolved"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 200, {"ok": True, "valid": False, "category": "campaigns", "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/missions/preset/"):
        preset_kind = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        try:
            preset_doc = build_preset_mission(preset_kind, f"custom_{preset_kind}_01")
            ev = evaluate_mission_design(preset_doc, registry=reg, run_10_tick_sim=True)
            return 200, {"ok": True, "scenario": ev["resolved"], "metrics": ev["metrics"], "warnings": ev["warnings"]}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "GET" and path.startswith("/api/v2/creator/missions/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            scen_id = urllib.parse.unquote(parts[4]).strip().lower()
            doc = reg.get_scenario(scen_id)
            if doc is None:
                return 404, {"ok": False, "error": f"unknown_scenario:{scen_id}"}
            try:
                ev = evaluate_mission_design(doc, registry=reg, run_10_tick_sim=True)
                return 200, {"ok": True, "scenario": doc, "metrics": ev["metrics"], "warnings": ev["warnings"]}
            except Exception as exc:
                return 200, {"ok": True, "scenario": doc, "metrics": None, "warnings": [str(exc)]}

    if method == "POST" and path == "/api/v2/creator/missions/orbit-snap":
        grav = data.get("gravity_source")
        if not isinstance(grav, dict):
            return 400, {"ok": False, "error": "gravity_source_object_required"}
        try:
            orb = compute_circular_orbit_state(
                grav,
                orbit_radius_m=float(data.get("orbit_radius_m", 10000.0)),
                phase_deg=float(data.get("phase_deg", 0.0)),
                inclination_deg=float(data.get("inclination_deg", 0.0)),
                prograde=bool(data.get("prograde", True)),
            )
            return 200, {"ok": True, **orb}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/missions/validate":
        item_data = data.get("data") if isinstance(data.get("data"), dict) else data
        if not isinstance(item_data, dict):
            return 400, {"ok": False, "valid": False, "error": "data_object_required"}
        auto_fix = bool(data.get("auto_deconflict", False))
        try:
            ev = evaluate_mission_design(item_data, registry=reg, run_10_tick_sim=True, auto_deconflict=auto_fix)
            return 200, {
                "ok": True,
                "valid": True,
                "category": "scenarios",
                "resolved": ev["resolved"],
                "metrics": ev["metrics"],
                "warnings": ev["warnings"],
            }
        except Exception as exc:
            return 200, {"ok": True, "valid": False, "category": "scenarios", "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/shipyard/validate":
        cat_kind = str(data.get("category") or "hull").strip().lower()
        item_data = data.get("data")
        if not isinstance(item_data, dict):
            return 400, {"ok": False, "valid": False, "error": "data_object_required"}
        try:
            if cat_kind in ("hull", "hulls"):
                ev = evaluate_shipyard_design(item_data, registry=reg)
                return 200, {
                    "ok": True,
                    "valid": True,
                    "category": "hulls",
                    "resolved": ev["resolved"],
                    "metrics": ev["metrics"],
                    "warnings": ev["warnings"],
                }
            if cat_kind in ("engine", "engines"):
                resolved = validate_custom_engine_spec(item_data)
                return 200, {"ok": True, "valid": True, "category": "engines", "resolved": resolved, "warnings": []}
            if cat_kind in ("weapon", "weapons"):
                resolved = validate_weapon_spec(item_data)
                return 200, {"ok": True, "valid": True, "category": "weapons", "resolved": resolved, "warnings": []}
            if cat_kind in ("pdc", "pdcs"):
                resolved = validate_pdc_spec(item_data)
                return 200, {"ok": True, "valid": True, "category": "pdcs", "resolved": resolved, "warnings": []}
            if cat_kind in ("loadout", "loadouts"):
                resolved = reg.validate_custom_loadout(item_data)
                return 200, {"ok": True, "valid": True, "category": "loadouts", "resolved": resolved, "warnings": []}
            return 400, {"ok": False, "valid": False, "error": f"unsupported_category:{cat_kind}"}
        except Exception as exc:
            return 200, {"ok": True, "valid": False, "category": cat_kind, "error": str(exc)}

    if not can_write:
        return 403, {"ok": False, "error": "creator_write_requires_admin"}

    if method == "GET" and path == "/api/v2/creator/encounters/catalogue":
        from ..universe.civilian_encounters import CONTENT_PATH, stock_anchors

        return 200, {"ok": True, "regions": sorted(stock_anchors()[1]),
                     "document": json.loads(CONTENT_PATH.read_text(encoding="utf-8"))}

    if method == "POST" and path == "/api/v2/creator/encounters/rehearse":
        from ..universe.civilian_encounters import rehearse

        try:
            preview = rehearse(data.get("document"), seed=data.get("seed", 2026), region=data.get("region", "belt"),
                               template_id=data.get("template_id", ""), choices=data.get("choices", []))
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, {"ok": True, "preview": preview}

    if method == "POST" and path == "/api/v2/creator/shipyard/save":
        cat_kind = str(data.get("category") or "hull").strip().lower()
        item_data = data.get("data")
        if not isinstance(item_data, dict):
            return 400, {"ok": False, "error": "data_object_required"}
        try:
            saved = reg.save_item(cat_kind, item_data)
            return 200, saved
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "DELETE" and path.startswith("/api/v2/creator/shipyard/"):
        parts = [p for p in path.split("/") if p]
        # ["api", "v2", "creator", "shipyard", "<category>", "<item_id>"]
        if len(parts) == 6:
            cat_kind, item_id = parts[4], urllib.parse.unquote(parts[5])
            try:
                res = reg.delete_item(cat_kind, item_id)
                return 200, res
            except KeyError as exc:
                return 404, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/shipyard/spawn-pu":
        if on_spawn_pu_ship is None:
            return 501, {"ok": False, "error": "pu_spawn_not_connected_open_creator_on_pu_server_port"}
        hid = str(data.get("hull_id") or "").strip().lower()
        if not reg.has_hull(hid):
            return 400, {"ok": False, "error": f"unknown_hull:{hid}"}
        hull_doc = reg.get_hull(hid) or {}
        drv = str(data.get("drive_profile") or hull_doc.get("engine_profile_id") or "epstein_torch").strip().lower()
        st_id = str(data.get("station_id") or "ceres_low_depot").strip()
        res = on_spawn_pu_ship(
            ship_id=data.get("ship_id"),
            hull_id=hid,
            station_id=st_id,
            berth_id=data.get("berth_id"),
            drive_profile=drv,
            owner_account_id=str(data.get("owner_account_id") or "acc_captain"),
            admin_principal_id=admin_principal_id,
        )
        return (200 if res.get("ok") else int(res.get("http_status", 400))), res

    if method == "POST" and path == "/api/v2/creator/shipyard/playtest":
        if not allow_playtest_launch:
            return 403, {"ok": False, "error": "playtest_launch_local_loopback_only"}
        hid = str(data.get("hull_id") or "").strip().lower()
        if not reg.has_hull(hid):
            return 400, {"ok": False, "error": f"unknown_hull:{hid}"}
        scen = str(data.get("scenario_id") or "flight_lab_02").strip().lower()
        if scen not in ALLOWED_PLAYTEST_SCENARIOS and not reg.has_scenario(scen):
            return 400, {"ok": False, "error": f"disallowed_playtest_scenario:{scen}"}
        lid = str(data.get("loadout_id") or "standard").strip().lower()
        dry_run = bool(data.get("dry_run", False))
        godot_bin = shutil.which("godot") or ("/home/flax/bin/godot" if Path("/home/flax/bin/godot").exists() else "")
        cmd = [
            sys.executable, "-m", "flight_lab.launch",
            "--scenario", scen,
            "--hull", hid,
            "--loadout", lid,
            "--wire-v3",
        ]
        if godot_bin:
            cmd.extend(["--godot", godot_bin])
        if dry_run:
            # Verify Simulation boots 5 ticks cleanly with the custom hull & loadout without opening a desktop window!
            from ..simulation import Simulation
            sim = Simulation(scen, hull_id=hid, loadout_id=lid, seed=42)
            for _ in range(5):
                sim.step()
            snap = sim.snapshot()
            return 200, {
                "ok": True,
                "dry_run": True,
                "scenario_id": scen,
                "hull_id": snap.get("hull_id"),
                "dry_mass_kg": snap.get("dry_mass_kg"),
                "main_max_n": snap.get("main_max_n"),
                "command": cmd,
            }
        env = dict(os.environ)
        env["SSV3_CONTENT_DIR"] = str(reg.content_dir)
        proc = subprocess.Popen(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return 200, {
            "ok": True,
            "launched_pid": proc.pid,
            "scenario_id": scen,
            "hull_id": hid,
            "loadout_id": lid,
        }

    if method == "POST" and path == "/api/v2/creator/missions/save":
        item_data = data.get("data") if isinstance(data.get("data"), dict) else data
        if not isinstance(item_data, dict):
            return 400, {"ok": False, "error": "data_object_required"}
        try:
            saved = reg.save_item("scenarios", item_data)
            return 200, saved
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "DELETE" and path.startswith("/api/v2/creator/missions/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            scen_id = urllib.parse.unquote(parts[4]).strip().lower()
            try:
                res = reg.delete_item("scenarios", scen_id)
                return 200, res
            except KeyError as exc:
                return 404, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/missions/playtest":
        if not allow_playtest_launch:
            return 403, {"ok": False, "error": "playtest_launch_local_loopback_only"}
        scen = str(data.get("scenario_id") or "").strip().lower()
        if not reg.has_scenario(scen):
            return 400, {"ok": False, "error": f"unknown_scenario:{scen}"}
        hid = str(data.get("hull_id") or "").strip().lower()
        if hid and not reg.has_hull(hid):
            return 400, {"ok": False, "error": f"unknown_hull:{hid}"}
        lid = str(data.get("loadout_id") or "").strip().lower()
        dry_run = bool(data.get("dry_run", False))
        godot_bin = shutil.which("godot") or ("/home/flax/bin/godot" if Path("/home/flax/bin/godot").exists() else "")
        cmd = [sys.executable, "-m", "flight_lab.launch", "--scenario", scen, "--wire-v3"]
        if hid:
            cmd.extend(["--hull", hid])
        if lid:
            cmd.extend(["--loadout", lid])
        if godot_bin:
            cmd.extend(["--godot", godot_bin])
        if dry_run:
            from ..simulation import Simulation

            sim = Simulation(scen, hull_id=(hid or None), loadout_id=(lid or None), seed=42)
            for _ in range(15):
                sim.step()
            snap = sim.snapshot_for(sim.primary_ship_id)
            return 200, {
                "ok": True,
                "dry_run": True,
                "scenario_id": scen,
                "ship_id": sim.primary_ship_id,
                "hull_id": snap.get("hull_id"),
                "contact_count": len(sim.contacts),
                "outcome": sim.outcome,
                "command": cmd,
            }
        env = dict(os.environ)
        env["SSV3_CONTENT_DIR"] = str(reg.content_dir)
        proc = subprocess.Popen(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return 200, {
            "ok": True,
            "launched_pid": proc.pid,
            "scenario_id": scen,
            "hull_id": hid or None,
        }

    if method == "POST" and path == "/api/v2/creator/story/attach-scenario":
        narr_data = data.get("narrative")
        if not isinstance(narr_data, dict):
            return 400, {"ok": False, "error": "narrative_object_required"}
        try:
            target_sid = validate_identifier(data.get("target_scenario_id"), "target_scenario_id")
            base_sid = str(data.get("base_scenario_id") or target_sid).strip().lower()
            base_doc = reg.get_scenario(target_sid) or reg.get_scenario(base_sid)
            if base_doc is None:
                base_doc = build_preset_mission("combat_duel", target_sid)
            merged = json.loads(json.dumps(base_doc))
            merged.pop("is_stock", None)
            merged["scenario_id"] = target_sid
            if data.get("title"):
                merged["title"] = str(data["title"]).strip()[:120]
            narr_copy = json.loads(json.dumps(narr_data))
            narr_copy["mission_id"] = target_sid
            if narr_copy.get("briefing"):
                merged["briefing"] = str(narr_copy["briefing"]).strip()
            merged["narrative"] = narr_copy
            saved = reg.save_item("scenarios", merged)
            return 200, saved
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/campaigns/save":
        camp_data = data.get("campaign") if isinstance(data.get("campaign"), dict) else (
            data.get("data") if isinstance(data.get("data"), dict) else data
        )
        if not isinstance(camp_data, dict):
            return 400, {"ok": False, "error": "campaign_object_required"}
        try:
            saved = reg.save_item("campaigns", camp_data)
            return 200, saved
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "DELETE" and path.startswith("/api/v2/creator/campaigns/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            camp_id = urllib.parse.unquote(parts[4]).strip().lower()
            try:
                res = reg.delete_item("campaigns", camp_id)
                return 200, res
            except KeyError as exc:
                return 404, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/attributes/save":
        pack_data = (
            data.get("attribute_pack")
            if isinstance(data.get("attribute_pack"), dict)
            else (data.get("data") if isinstance(data.get("data"), dict) else data)
        )
        if not isinstance(pack_data, dict):
            return 400, {"ok": False, "error": "attribute_pack_object_required"}
        try:
            saved = reg.save_item("attributes", pack_data)
            return 200, saved
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "DELETE" and path.startswith("/api/v2/creator/attributes/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            pack_id = urllib.parse.unquote(parts[4]).strip().lower()
            try:
                res = reg.delete_item("attributes", pack_id)
                return 200, res
            except KeyError as exc:
                return 404, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/catalogues/save":
        cat_data = (
            data.get("catalogue")
            if isinstance(data.get("catalogue"), dict)
            else (data.get("data") if isinstance(data.get("data"), dict) else data)
        )
        if not isinstance(cat_data, dict):
            return 400, {"ok": False, "error": "catalogue_object_required"}
        try:
            saved = reg.save_item("catalogues", cat_data)
            return 200, saved
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "DELETE" and path.startswith("/api/v2/creator/catalogues/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            cat_id = urllib.parse.unquote(parts[4]).strip().lower()
            try:
                res = reg.delete_item("catalogues", cat_id)
                return 200, res
            except KeyError as exc:
                return 404, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/kitbash/save":
        kb_data = (
            data.get("kitbash")
            if isinstance(data.get("kitbash"), dict)
            else (data.get("data") if isinstance(data.get("data"), dict) else data)
        )
        if not isinstance(kb_data, dict):
            return 400, {"ok": False, "error": "kitbash_object_required"}
        try:
            saved = reg.save_item("kitbash", kb_data)
            return 200, saved
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/kitbash/apply-to-hull":
        kb_data = data.get("kitbash") if isinstance(data.get("kitbash"), dict) else data.get("data")
        target_hid = str(data.get("target_hull_id") or (kb_data.get("target_hull_id") if isinstance(kb_data, dict) else "") or "").strip().lower()
        if not isinstance(kb_data, dict) or not target_hid:
            return 400, {"ok": False, "error": "kitbash_and_target_hull_id_required"}
        try:
            out = reg.apply_kitbash_to_hull(kb_data, target_hid)
            return 200, out
        except KeyError as exc:
            return 404, {"ok": False, "error": str(exc)}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/kitbash/upload-asset":
        kind = str(data.get("kind") or "").strip().lower()
        fname = str(data.get("filename") or "").strip().lower()
        b64 = data.get("content_b64")
        if not kind or not fname or not isinstance(b64, str):
            return 400, {"ok": False, "error": "kind_filename_and_content_b64_required"}
        try:
            raw_bytes = base64.b64decode(b64, validate=True)
            res = reg.save_binary_asset(kind, fname, raw_bytes)
            return 200, res
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "DELETE" and path.startswith("/api/v2/creator/kitbash/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            kb_id = urllib.parse.unquote(parts[4]).strip().lower()
            try:
                res = reg.delete_item("kitbash", kb_id)
                return 200, res
            except KeyError as exc:
                return 404, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path.startswith("/api/v2/creator/proving/spline/"):
        from .proving_grounds import save_replay_spline

        rid = urllib.parse.unquote(path.split("/")[-1]).strip().lower()
        sp_doc = data.get("spline") if isinstance(data.get("spline"), dict) else data
        try:
            res = save_replay_spline(rid, sp_doc, content_dir=reg.content_dir)
            return 200, res
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/proving/launch-replay":
        if not allow_playtest_launch:
            return 403, {"ok": False, "error": "replay_launch_local_loopback_only"}
        try:
            rid = validate_identifier(data.get("replay_id") or "", "replay_id")
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}
        trace_p = reg.content_dir / "replays" / f"{rid}.jsonl"
        if not trace_p.is_file() or trace_p.is_symlink():
            return 404, {"ok": False, "error": f"unknown_replay:{rid}"}
        dry_run = bool(data.get("dry_run", False))
        godot_bin = shutil.which("godot") or ("/home/flax/bin/godot" if Path("/home/flax/bin/godot").exists() else "godot")
        cmd = [godot_bin, "--path", str(REPO_ROOT / "cockpit"), "--", "--replay", str(trace_p)]
        if dry_run:
            return 200, {"ok": True, "dry_run": True, "replay_id": rid, "trace_path": str(trace_p), "command": cmd}
        env = dict(os.environ)
        env["SSV3_CONTENT_DIR"] = str(reg.content_dir)
        proc = subprocess.Popen(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return 200, {"ok": True, "launched_pid": proc.pid, "replay_id": rid, "trace_path": str(trace_p)}

    if method == "POST" and path == "/api/v2/creator/starter-pack/install":
        from .starter_pack import install_outer_frontier_starter_pack

        overwrite = bool(data.get("overwrite", True)) if isinstance(data, dict) else True
        try:
            res = install_outer_frontier_starter_pack(content_dir=reg.content_dir, overwrite=overwrite)
            reg.reload(force=True)
            res["content_hash"] = reg.content_hash
            return 200, res
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/packs/build":
        from .pack_manager import build_ssv3pack, explain_pack_error

        spec = data.get("pack") if isinstance(data.get("pack"), dict) else data
        try:
            raw_b, manifest = build_ssv3pack(spec, content_dir=reg.content_dir, write_to_overlay=True)
            reg.reload(force=True)
            return 200, {
                "ok": True,
                "pack_id": manifest["pack_id"],
                "version": manifest["version"],
                "archive_bytes": len(raw_b),
                "archive_sha256": manifest["archive_sha256"],
                "manifest": manifest,
                "content_hash": reg.content_hash,
            }
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc), "error_friendly": explain_pack_error(exc)}

    if method == "POST" and path == "/api/v2/creator/packs/install":
        from .pack_manager import PackQuarantineError, explain_pack_error, install_ssv3pack

        b64 = data.get("content_b64")
        fname = str(data.get("filename") or "uploaded.ssv3pack").strip()
        if not isinstance(b64, str) or not b64:
            return 400, {"ok": False, "error": "content_b64_required", "error_friendly": "Select a valid .ssv3pack file first."}
        try:
            raw_b = base64.b64decode(b64, validate=True)
        except Exception:
            return 400, {"ok": False, "error": "invalid_base64_payload", "error_friendly": "Could not decode the uploaded .ssv3pack file."}
        try:
            res = install_ssv3pack(raw_b, content_dir=reg.content_dir, source_filename=fname, record_quarantine=True)
            reg.reload(force=True)
            return 200, res
        except PackQuarantineError as exc:
            return 400, {"ok": False, "quarantined": True, "error": str(exc), "error_friendly": explain_pack_error(exc)}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc), "error_friendly": explain_pack_error(exc)}

    if method == "POST" and path == "/api/v2/creator/packs/toggle":
        from .pack_manager import set_pack_enabled

        pid = str(data.get("pack_id") or "").strip().lower()
        en = bool(data.get("enabled", True))
        try:
            res = set_pack_enabled(pid, en, content_dir=reg.content_dir)
            reg.reload(force=True)
            return 200, res
        except KeyError as exc:
            return 404, {"ok": False, "error": str(exc)}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "DELETE" and path.startswith("/api/v2/creator/packs/"):
        from .pack_manager import uninstall_pack

        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            pid = urllib.parse.unquote(parts[4]).strip().lower()
            try:
                res = uninstall_pack(pid, content_dir=reg.content_dir)
                reg.reload(force=True)
                return 200, res
            except KeyError as exc:
                return 404, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/themes/save":
        tdoc = data.get("theme") if isinstance(data.get("theme"), dict) else data
        try:
            return 200, reg.save_item("themes", tdoc)
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "DELETE" and path.startswith("/api/v2/creator/themes/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            try:
                return 200, reg.delete_item("themes", urllib.parse.unquote(parts[4]).strip().lower())
            except KeyError as exc:
                return 404, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

    if method == "POST" and path == "/api/v2/creator/hotas/save":
        hdoc = data.get("hotas") if isinstance(data.get("hotas"), dict) else data
        try:
            return 200, reg.save_item("hotas", hdoc)
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if method == "DELETE" and path.startswith("/api/v2/creator/hotas/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 5:
            try:
                return 200, reg.delete_item("hotas", urllib.parse.unquote(parts[4]).strip().lower())
            except KeyError as exc:
                return 404, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

    return 404, {"ok": False, "error": "creator_route_not_found"}


class CreatorStudioServer:
    """Lightweight loopback-bound HTTP server hosting `/creator` & `/api/v2/creator/*`."""

    def __init__(
        self,
        *,
        bind_host: str = "127.0.0.1",
        port: int = 8780,
        content_dir: str | Path | None = None,
        allow_playtest_launch: bool = True,
    ) -> None:
        self.bind_host = bind_host
        self.port = int(port)
        self.registry = ContentRegistry(content_dir)
        self.allow_playtest_launch = bool(allow_playtest_launch) and bind_host in ("127.0.0.1", "::1", "localhost")
        self._server: asyncio.AbstractServer | None = None
        self._rehearsal_director: Any | None = None

    def _get_rehearsal_director(self) -> Any:
        if self._rehearsal_director is None:
            from ..simulation import Simulation
            from .director import SimulationLiveDirector

            self._rehearsal_director = SimulationLiveDirector(
                Simulation("encounter_01", seed=42),
                mode_label="rehearsal_sandbox",
                allow_scenario_switch=True,
            )
        return self._rehearsal_director

    async def start(self) -> tuple[str, int]:
        self._server = await asyncio.start_server(self._handle_conn, self.bind_host, self.port)
        sock = self._server.sockets[0].getsockname()
        self.port = int(sock[1])
        return str(sock[0]), self.port

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _send_http(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        reason: str,
        body: bytes,
        *,
        content_type: str = "application/json; charset=utf-8",
    ) -> None:
        hdr = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\n"
            "Connection: close\r\n\r\n"
        ).encode("latin1")
        writer.write(hdr + body)
        await writer.drain()

    async def _send_json(self, writer: asyncio.StreamWriter, status: int, doc: dict[str, Any]) -> None:
        reasons = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 500: "Internal Server Error", 501: "Not Implemented"}
        raw = json.dumps(doc, separators=(",", ":")).encode("utf-8")
        await self._send_http(writer, status, reasons.get(status, "OK"), raw)

    async def _handle_conn(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head_raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
            lines = head_raw.decode("latin1").split("\r\n")
            req_parts = lines[0].split(" ")
            if len(req_parts) < 2:
                return
            method = req_parts[0].upper()
            parsed = urllib.parse.urlsplit(req_parts[1])
            path = parsed.path or "/"
            headers: dict[str, str] = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            clen = int(headers.get("content-length", "0") or "0")
            is_large_upload = method == "POST" and path in (
                "/api/v2/creator/kitbash/upload-asset",
                "/api/v2/creator/packs/install",
            )
            is_uat_feedback = method == "POST" and path == "/api/v2/uat/feedback"
            max_clen = 48_000_000 if is_large_upload else (4_000_000 if is_uat_feedback else 2_000_000)
            if clen < 0 or clen > max_clen:
                await self._send_json(writer, 400, {"ok": False, "error": "payload_too_large"})
                return
            read_timeout = 15.0 if clen > 2_000_000 else 5.0
            body = await asyncio.wait_for(reader.readexactly(clen), timeout=read_timeout) if clen > 0 else b""

            if method == "GET" and path in ("/health", "/ready"):
                await self._send_json(writer, 200, {"ok": True, "ready": True, "service": "creation_suite", "content_hash": self.registry.content_hash})
                return
            if method == "GET" and path == "/api/v1/theme/tokens.json" and THEME_TOKENS_PATH.exists():
                await self._send_http(writer, 200, "OK", THEME_TOKENS_PATH.read_bytes())
                return

            if path == "/api/v2/uat/feedback":
                from ..uat_feedback import list_feedback_entries, save_feedback_entry

                if method == "GET":
                    all_entries = list_feedback_entries(limit=0)
                    open_cnt = sum(1 for e in all_entries if str(e.get("status", "OPEN")).upper() == "OPEN")
                    await self._send_json(writer, 200, {"ok": True, "entries": all_entries[:100], "open_count": open_cnt})
                    return
                if method == "POST":
                    data_fb: dict[str, Any] = {}
                    if body:
                        try:
                            parsed_fb = json.loads(body.decode("utf-8"))
                            if not isinstance(parsed_fb, dict):
                                await self._send_json(writer, 400, {"ok": False, "error": "json_object_required"})
                                return
                            data_fb = parsed_fb
                        except Exception:
                            await self._send_json(writer, 400, {"ok": False, "error": "invalid_json"})
                            return
                    res_fb = save_feedback_entry(
                        data_fb,
                        principal_id="local_creator",
                        principal_role="CREATOR",
                        server_build="creator_studio",
                    )
                    await self._send_json(writer, 200 if res_fb.get("ok") else int(res_fb.get("http_status", 400)), res_fb)
                    return

            if path == "/api/v2/uat/checklist" and method == "GET":
                from ..uat_feedback import UAT_CHECKLIST_TRACKS

                await self._send_json(writer, 200, {"ok": True, "tracks": list(UAT_CHECKLIST_TRACKS)})
                return

            if path == "/api/v2/uat/sessions" and method == "POST":
                from ..uat_feedback import save_uat_session_report

                data_s: dict[str, Any] = {}
                if body:
                    try:
                        parsed_s = json.loads(body.decode("utf-8"))
                        if not isinstance(parsed_s, dict):
                            await self._send_json(writer, 400, {"ok": False, "error": "json_object_required"})
                            return
                        data_s = parsed_s
                    except Exception:
                        await self._send_json(writer, 400, {"ok": False, "error": "invalid_json"})
                        return
                res_s = save_uat_session_report(
                    data_s,
                    principal_id="local_creator",
                    principal_role="CREATOR",
                    server_build="creator_studio",
                )
                await self._send_json(writer, 200 if res_s.get("ok") else int(res_s.get("http_status", 400)), res_s)
                return

            if path.startswith("/api/v2/admin/director/"):
                from .director import dispatch_director_api

                data_dir: dict[str, Any] = {}
                if body:
                    try:
                        parsed_dir = json.loads(body.decode("utf-8"))
                        if not isinstance(parsed_dir, dict):
                            await self._send_json(writer, 400, {"ok": False, "error": "json_object_required"})
                            return
                        data_dir = parsed_dir
                    except Exception:
                        await self._send_json(writer, 400, {"ok": False, "error": "invalid_json"})
                        return
                res_dir = dispatch_director_api(
                    method,
                    path,
                    data_dir,
                    director=self._get_rehearsal_director(),
                    is_admin=True,
                    admin_principal_id="local_creator",
                )
                if res_dir is not None:
                    code, payload = res_dir
                    await self._send_json(writer, code, payload)
                    return

            if path.startswith("/api/v2/creator/"):
                data: dict[str, Any] = {}
                if body:
                    try:
                        parsed_body = json.loads(body.decode("utf-8"))
                        if not isinstance(parsed_body, dict):
                            await self._send_json(writer, 400, {"ok": False, "error": "json_object_required"})
                            return
                        data = parsed_body
                    except Exception:
                        await self._send_json(writer, 400, {"ok": False, "error": "invalid_json"})
                        return
                use_worker_thread = method == "POST" and path in (
                    "/api/v2/creator/proving/run",
                    "/api/v2/creator/economy/simulate",
                    "/api/v2/creator/packs/build",
                    "/api/v2/creator/packs/install",
                )
                if use_worker_thread:
                    res = await asyncio.to_thread(
                        dispatch_creator_api,
                        method,
                        path,
                        data,
                        registry=self.registry,
                        can_write=True,
                        on_spawn_pu_ship=None,
                        allow_playtest_launch=self.allow_playtest_launch,
                    )
                else:
                    res = dispatch_creator_api(
                        method,
                        path,
                        data,
                        registry=self.registry,
                        can_write=True,
                        on_spawn_pu_ship=None,
                        allow_playtest_launch=self.allow_playtest_launch,
                    )
                if res is not None:
                    code, payload = res
                    await self._send_json(writer, code, payload)
                    return

            if method == "GET" and not path.startswith("/api/"):
                await self._serve_static(writer, path)
                return

            await self._send_json(writer, 404, {"ok": False, "error": "not_found"})
        except Exception:
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _serve_static(self, writer: asyncio.StreamWriter, path: str) -> None:
        if ".." in path:
            await self._send_json(writer, 403, {"error": "forbidden"})
            return
        if path in ("/", "/creator"):
            target = WEB_ROOT / "creator.html"
        elif path.startswith("/assets/icons/") or path.startswith("/icons/"):
            target = ICONS_DIR / Path(path).name
        elif path.startswith("/assets/fonts/") or path.startswith("/fonts/"):
            target = FONTS_DIR / Path(path).name
        else:
            rel = path.lstrip("/")
            target = WEB_ROOT / rel
            if not target.exists() and not rel.endswith(".html"):
                target = WEB_ROOT / f"{rel}.html"
        if not target.exists() or not target.is_file():
            await self._send_json(writer, 404, {"error": "not_found"})
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        await self._send_http(writer, 200, "OK", target.read_bytes(), content_type=ctype)
