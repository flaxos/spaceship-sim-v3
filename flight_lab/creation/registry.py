"""Unified non-destructive Content Overlay Registry for Creation Suite (CS-01..CS-08 · ADR-095).

Stock repository manifests remain 100% read-only; custom hulls, engines, weapons, PDCs,
loadouts, scenarios, campaigns, attributes, and star systems live in an isolated user overlay directory.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from .shipyard_validator import (
    STOCK_VISUAL_MODELS,
    evaluate_shipyard_design,
    propulsion_profile_from_dict,
    validate_custom_engine_spec,
)
from .weapons_schema import (
    STOCK_PDCS,
    STOCK_WEAPONS,
    stock_pdcs_copy,
    stock_weapons_copy,
    validate_identifier,
    validate_pdc_spec,
    validate_weapon_spec,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
STOCK_HULL_DIR = REPO_ROOT / "flight_lab" / "hulls" / "manifests"
STOCK_SCENARIO_DIR = REPO_ROOT / "flight_lab" / "scenarios" / "manifests"

OVERLAY_CATEGORIES = (
    "hulls",
    "engines",
    "weapons",
    "pdcs",
    "loadouts",
    "scenarios",
    "campaigns",
    "attributes",
    "catalogues",
    "kitbash",
    "themes",
    "hotas",
)


def resolve_content_dir(explicit: str | Path | None = None) -> Path:
    """Resolve active Creation Suite overlay directory (honoring SSV3_CONTENT_DIR for isolated tests)."""
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    env_dir = os.environ.get("SSV3_CONTENT_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (Path.home() / ".local" / "share" / "spaceship-sim-v3" / "content").resolve()


class ContentRegistry:
    """Hot-reloadable, non-destructive content overlay registry merging stock & user-authored manifests."""

    def __init__(self, content_dir: str | Path | None = None) -> None:
        self._pinned_content_dir: bool = content_dir is not None
        self.content_dir: Path = resolve_content_dir(content_dir)
        self._stock_hulls: dict[str, dict[str, Any]] = {}
        self._stock_scenario_summaries: dict[str, dict[str, Any]] = {}
        self._custom_hulls: dict[str, dict[str, Any]] = {}
        self._custom_engines: dict[str, dict[str, Any]] = {}
        self._custom_weapons: dict[str, dict[str, Any]] = {}
        self._custom_pdcs: dict[str, dict[str, Any]] = {}
        self._custom_loadouts: dict[str, dict[str, Any]] = {}
        self._custom_scenarios: dict[str, dict[str, Any]] = {}
        self._custom_campaigns: dict[str, dict[str, Any]] = {}
        self._custom_attributes: dict[str, dict[str, Any]] = {}
        self._custom_catalogues: dict[str, dict[str, Any]] = {}
        self._custom_kitbash: dict[str, dict[str, Any]] = {}
        self._custom_themes: dict[str, dict[str, Any]] = {}
        self._custom_hotas: dict[str, dict[str, Any]] = {}
        self._quarantined: list[dict[str, str]] = []
        self._last_dir_sig: str = ""
        self.content_hash: str = ""
        self.reload(force=True)

    def _compute_dir_sig(self) -> str:
        parts: list[str] = [str(self.content_dir)]
        if self.content_dir.exists():
            for cat in ("engines", "weapons", "pdcs", "loadouts", "hulls", "scenarios", "campaigns", "attributes", "catalogues", "kitbash", "themes", "hotas"):
                cdir = self.content_dir / cat
                if not cdir.is_dir():
                    continue
                for p in sorted(cdir.glob("*.json")):
                    try:
                        st = p.stat()
                        parts.append(f"{cat}/{p.name}:{st.st_mtime_ns}:{st.st_size}")
                    except OSError:
                        continue
            for acat, ext in (("assets/models", "*.glb"), ("assets/audio", "*.wav")):
                adir = self.content_dir / acat
                if not adir.is_dir():
                    continue
                for p in sorted(adir.glob(ext)):
                    try:
                        st = p.stat()
                        parts.append(f"{acat}/{p.name}:{st.st_mtime_ns}:{st.st_size}")
                    except OSError:
                        continue
        return "|".join(parts)

    def refresh_if_changed(self) -> None:
        if not self._pinned_content_dir:
            cur_root = resolve_content_dir()
            if cur_root != self.content_dir:
                self.content_dir = cur_root
                self.reload(force=True)
                return
        sig = self._compute_dir_sig()
        if sig != self._last_dir_sig:
            self.reload(force=True)

    def reload(self, *, force: bool = False) -> None:
        sig = self._compute_dir_sig()
        if not force and sig == self._last_dir_sig:
            return
        self._last_dir_sig = sig
        self._quarantined = []

        # 1. Load immutable stock hulls & stock scenario metadata
        stock_hulls: dict[str, dict[str, Any]] = {}
        for p in sorted(STOCK_HULL_DIR.glob("*.json")):
            raw = json.loads(p.read_text(encoding="utf-8"))
            raw["is_stock"] = True
            raw.setdefault("visual_model", p.stem)
            stock_hulls[p.stem] = raw
        self._stock_hulls = stock_hulls

        if not self._stock_scenario_summaries:
            stock_scens: dict[str, dict[str, Any]] = {}
            for p in sorted(STOCK_SCENARIO_DIR.glob("*.json")):
                raw_s = json.loads(p.read_text(encoding="utf-8"))
                ships_s = raw_s.get("ships") if isinstance(raw_s.get("ships"), list) else ([raw_s["ship"]] if isinstance(raw_s.get("ship"), dict) else [])
                def_hull = str((ships_s[0].get("hull_id") if ships_s else "") or "corvette_escort")
                stock_scens[p.stem] = {
                    "scenario_id": p.stem,
                    "title": str(raw_s.get("title") or p.stem),
                    "objective_type": str((raw_s.get("objective") or {}).get("type", "")),
                    "ship_count": len(ships_s),
                    "contact_count": len(raw_s.get("contacts") or ()),
                    "default_hull_id": def_hull,
                    "has_narrative": bool(isinstance(raw_s.get("narrative"), dict) and raw_s["narrative"].get("hails")),
                    "is_stock": True,
                }
            self._stock_scenario_summaries = stock_scens

        # 2. Load custom engines, weapons, PDCs, loadouts BEFORE custom hulls, then custom scenarios, then custom campaigns
        self._custom_engines = {}
        self._custom_weapons = {}
        self._custom_pdcs = {}
        self._custom_loadouts = {}
        self._custom_hulls = {}
        self._custom_scenarios = {}
        self._custom_campaigns = {}
        self._custom_attributes = {}
        self._custom_catalogues = {}
        self._custom_kitbash = {}
        self._custom_themes = {}
        self._custom_hotas = {}

        if self.content_dir.exists():
            self._load_category("engines", self._load_engine_file)
            self._load_category("weapons", self._load_weapon_file)
            self._load_category("pdcs", self._load_pdc_file)
            self._load_category("loadouts", self._load_loadout_file)
            self._load_category("kitbash", self._load_kitbash_file)
            self._load_category("hulls", self._load_hull_file)
            self._load_category("scenarios", self._load_scenario_file)
            self._load_category("campaigns", self._load_campaign_file)
            self._load_category("attributes", self._load_attribute_file)
            self._load_category("catalogues", self._load_catalogue_file)
            self._load_category("themes", self._load_theme_file)
            self._load_category("hotas", self._load_hotas_file)

        digest_payload = json.dumps(
            {
                "engines": self._custom_engines,
                "weapons": self._custom_weapons,
                "pdcs": self._custom_pdcs,
                "loadouts": self._custom_loadouts,
                "kitbash": self._custom_kitbash,
                "hulls": self._custom_hulls,
                "scenarios": self._custom_scenarios,
                "campaigns": self._custom_campaigns,
                "attributes": self._custom_attributes,
                "catalogues": self._custom_catalogues,
                "themes": self._custom_themes,
                "hotas": self._custom_hotas,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        self.content_hash = hashlib.sha256(digest_payload).hexdigest()[:16]

    def _load_category(self, cat: str, loader_fn) -> None:
        cdir = self.content_dir / cat
        if not cdir.is_dir():
            return
        for p in sorted(cdir.glob("*.json")):
            if p.is_symlink():
                self._quarantined.append({"category": cat, "file": p.name, "reason": "symlink_rejected"})
                continue
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                loader_fn(p, doc)
            except Exception as exc:
                self._quarantined.append({"category": cat, "file": p.name, "reason": str(exc)})

    def _stock_engine_ids(self) -> set[str]:
        from ..universe.propulsion import PROPULSION_PROFILES
        return set(PROPULSION_PROFILES.keys())

    def _stock_loadout_ids(self) -> set[str]:
        from ..hulls.loadouts import LOADOUT_PRESETS
        return set(LOADOUT_PRESETS.keys())

    def _load_engine_file(self, p: Path, doc: dict[str, Any]) -> None:
        validated = validate_custom_engine_spec(doc)
        pid = validated["profile_id"]
        if pid in self._stock_engine_ids():
            raise ValueError(f"cannot_overwrite_stock_engine:{pid}")
        validated["is_stock"] = False
        self._custom_engines[pid] = validated

    def _load_weapon_file(self, p: Path, doc: dict[str, Any]) -> None:
        validated = validate_weapon_spec(doc)
        wid = validated["weapon_id"]
        if wid in STOCK_WEAPONS:
            raise ValueError(f"cannot_overwrite_stock_weapon:{wid}")
        validated["is_stock"] = False
        self._custom_weapons[wid] = validated

    def _load_pdc_file(self, p: Path, doc: dict[str, Any]) -> None:
        validated = validate_pdc_spec(doc)
        pid = validated["pdc_id"]
        if pid in STOCK_PDCS:
            raise ValueError(f"cannot_overwrite_stock_pdc:{pid}")
        validated["is_stock"] = False
        self._custom_pdcs[pid] = validated

    def _load_loadout_file(self, p: Path, doc: dict[str, Any]) -> None:
        validated = self.validate_custom_loadout(doc)
        lid = validated["loadout_id"]
        if lid in self._stock_loadout_ids():
            raise ValueError(f"cannot_overwrite_stock_loadout:{lid}")
        validated["is_stock"] = False
        self._custom_loadouts[lid] = validated

    def _load_hull_file(self, p: Path, doc: dict[str, Any]) -> None:
        res = evaluate_shipyard_design(doc, registry=self)
        resolved = res["resolved"]
        hid = resolved["hull_id"]
        if hid in self._stock_hulls or hid == "lab_ship":
            raise ValueError(f"cannot_overwrite_stock_hull:{hid}")
        resolved["is_stock"] = False
        resolved["shipyard_metrics"] = res["metrics"]
        self._custom_hulls[hid] = resolved

    def _load_scenario_file(self, p: Path, doc: dict[str, Any]) -> None:
        from .mission_editor import evaluate_mission_design

        res = evaluate_mission_design(doc, registry=self, run_10_tick_sim=False)
        resolved = res["resolved"]
        sid = resolved["scenario_id"]
        if sid in self._stock_scenario_summaries:
            raise ValueError(f"cannot_overwrite_stock_scenario:{sid}")
        resolved["is_stock"] = False
        self._custom_scenarios[sid] = resolved

    def _load_campaign_file(self, p: Path, doc: dict[str, Any]) -> None:
        from .story_linter import STOCK_CAMPAIGN_IDS, evaluate_campaign_design

        res = evaluate_campaign_design(doc, registry=self)
        resolved = res["resolved"]
        cid = resolved["campaign_id"]
        if cid in STOCK_CAMPAIGN_IDS:
            raise ValueError(f"cannot_overwrite_stock_campaign:{cid}")
        resolved["is_stock"] = False
        resolved["campaign_metrics"] = res["metrics"]
        self._custom_campaigns[cid] = resolved

    def _load_attribute_file(self, p: Path, doc: dict[str, Any]) -> None:
        from .attributes_schema import STOCK_ATTRIBUTE_PACK_IDS, evaluate_attribute_pack

        res = evaluate_attribute_pack(doc)
        resolved = res["resolved"]
        pid = resolved["pack_id"]
        if pid in STOCK_ATTRIBUTE_PACK_IDS:
            raise ValueError(f"cannot_overwrite_stock_attribute_pack:{pid}")
        resolved["is_stock"] = False
        resolved["attribute_metrics"] = res["metrics"]
        self._custom_attributes[pid] = resolved

    def _load_catalogue_file(self, p: Path, doc: dict[str, Any]) -> None:
        from .star_system_builder import STOCK_CATALOGUE_IDS, evaluate_star_system_design

        res = evaluate_star_system_design(doc, verify_live_planner=False)
        resolved = res["resolved"]
        cid = resolved["catalogue_id"]
        if cid in STOCK_CATALOGUE_IDS:
            raise ValueError(f"cannot_overwrite_stock_catalogue:{cid}")
        resolved["is_stock"] = False
        resolved["catalogue_metrics"] = res["metrics"]
        self._custom_catalogues[cid] = resolved

    def _load_kitbash_file(self, p: Path, doc: dict[str, Any]) -> None:
        from .kitbash_schema import STOCK_KITBASH_IDS, evaluate_kitbash_design

        res = evaluate_kitbash_design(doc, content_dir=self.content_dir)
        resolved = res["resolved"]
        kid = resolved["kitbash_id"]
        if kid in STOCK_KITBASH_IDS:
            raise ValueError(f"cannot_overwrite_stock_kitbash:{kid}")
        resolved["is_stock"] = False
        resolved["kitbash_metrics"] = res["metrics"]
        self._custom_kitbash[kid] = resolved

    def _load_theme_file(self, p: Path, doc: dict[str, Any]) -> None:
        from .pack_manager import STOCK_THEME_IDS, evaluate_theme_preset

        res = evaluate_theme_preset(doc)
        resolved = res["resolved"]
        tid = resolved["theme_id"]
        if tid in STOCK_THEME_IDS:
            raise ValueError(f"cannot_overwrite_stock_theme:{tid}")
        resolved["theme_metrics"] = res["metrics"]
        self._custom_themes[tid] = resolved

    def _load_hotas_file(self, p: Path, doc: dict[str, Any]) -> None:
        from .pack_manager import STOCK_HOTAS_IDS, evaluate_hotas_preset

        res = evaluate_hotas_preset(doc)
        resolved = res["resolved"]
        pid = resolved["profile_id"]
        if pid in STOCK_HOTAS_IDS:
            raise ValueError(f"cannot_overwrite_stock_hotas:{pid}")
        self._custom_hotas[pid] = resolved

    @staticmethod
    def validate_custom_loadout(data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("loadout_must_be_object")
        lid = validate_identifier(data.get("loadout_id"), "loadout_id")
        title = str(data.get("title") or lid).strip()
        if not title or len(title) > 96:
            raise ValueError("invalid_loadout_title")
        out: dict[str, Any] = {
            "loadout_id": lid,
            "title": title,
            "dry_mass_delta_kg": round(max(-100.0, min(2500.0, float(data.get("dry_mass_delta_kg", 0.0)))), 2),
            "inertia_scale": round(max(0.85, min(2.0, float(data.get("inertia_scale", 1.0)))), 3),
            "main_fuel_cap_delta_kg": round(max(0.0, min(5000.0, float(data.get("main_fuel_cap_delta_kg", 0.0)))), 2),
            "rcs_fuel_cap_delta_kg": round(max(0.0, min(500.0, float(data.get("rcs_fuel_cap_delta_kg", 0.0)))), 2),
            "cargo_cap_delta_kg": round(max(0.0, min(5000.0, float(data.get("cargo_cap_delta_kg", 0.0)))), 2),
            "railgun_ammo_cap_delta": max(0, min(64, int(data.get("railgun_ammo_cap_delta", 0)))),
            "torpedo_ammo_cap_delta": max(0, min(24, int(data.get("torpedo_ammo_cap_delta", 0)))),
            "torpedo_tubes_delta": max(0, min(6, int(data.get("torpedo_tubes_delta", 0)))),
            "cm_racks_delta": max(0, min(32, int(data.get("cm_racks_delta", 0)))),
            "avionics_mw_delta": round(max(0.0, min(5.0, float(data.get("avionics_mw_delta", 0.0)))), 3),
        }
        if data.get("requires_hardpoint") in ("railguns", "torpedo_tubes", "pd_turrets", "tether_winch"):
            out["requires_hardpoint"] = str(data["requires_hardpoint"])
            out["requires_min_count"] = max(1, min(4, int(data.get("requires_min_count", 1))))
        if data.get("weapon_mount") in ("FIXED_FORWARD", "TRACKING_GIMBAL"):
            out["weapon_mount"] = str(data["weapon_mount"])
            out["weapon_gimbal_deg"] = 0.0 if out["weapon_mount"] == "FIXED_FORWARD" else max(0.5, min(25.0, float(data.get("weapon_gimbal_deg", 8.0))))
        if data.get("ordnance_family") in ("rocket", "missile", "torpedo"):
            out["ordnance_family"] = str(data["ordnance_family"])
            out["ordnance_variant"] = str(data.get("ordnance_variant", "guided"))
            out["ordnance_ammo_cap"] = max(1, min(48, int(data.get("ordnance_ammo_cap", 8))))
        return out

    # --- Lookups ---
    def list_hull_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(sorted(self._stock_hulls.keys()) + sorted(self._custom_hulls.keys()))

    def has_hull(self, hull_id: str) -> bool:
        self.refresh_if_changed()
        hid = str(hull_id or "").strip().lower()
        return hid in self._stock_hulls or hid in self._custom_hulls

    def get_hull(self, hull_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        hid = str(hull_id or "").strip().lower()
        if hid in self._stock_hulls:
            return copy.deepcopy(self._stock_hulls[hid])
        if hid in self._custom_hulls:
            return copy.deepcopy(self._custom_hulls[hid])
        return None

    def get_engine_dict(self, profile_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        from ..universe.propulsion import PROPULSION_PROFILES
        pid = str(profile_id or "").strip().lower()
        if pid in PROPULSION_PROFILES:
            d = PROPULSION_PROFILES[pid].to_dict()
            d["is_stock"] = True
            return d
        if pid in self._custom_engines:
            return copy.deepcopy(self._custom_engines[pid])
        return None

    def get_custom_propulsion_profile(self, profile_id: str):
        self.refresh_if_changed()
        pid = str(profile_id or "").strip().lower()
        doc = self._custom_engines.get(pid)
        if doc is None:
            return None
        return propulsion_profile_from_dict(doc)

    def list_custom_engine_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(sorted(self._custom_engines.keys()))

    def get_weapon(self, weapon_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        wid = str(weapon_id or "").strip().lower()
        if wid in STOCK_WEAPONS:
            return copy.deepcopy(STOCK_WEAPONS[wid])
        if wid in self._custom_weapons:
            return copy.deepcopy(self._custom_weapons[wid])
        return None

    def get_pdc(self, pdc_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        pid = str(pdc_id or "").strip().lower()
        if pid in STOCK_PDCS:
            return copy.deepcopy(STOCK_PDCS[pid])
        if pid in self._custom_pdcs:
            return copy.deepcopy(self._custom_pdcs[pid])
        return None

    def get_custom_loadout(self, loadout_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        lid = str(loadout_id or "").strip().lower()
        if lid in self._custom_loadouts:
            return copy.deepcopy(self._custom_loadouts[lid])
        return None

    def list_custom_loadout_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(sorted(self._custom_loadouts.keys()))

    def list_scenario_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(sorted(self._stock_scenario_summaries.keys()) + sorted(self._custom_scenarios.keys()))

    def list_custom_scenario_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(sorted(self._custom_scenarios.keys()))

    def has_scenario(self, scenario_id: str) -> bool:
        self.refresh_if_changed()
        sid = str(scenario_id or "").strip().lower()
        return sid in self._stock_scenario_summaries or sid in self._custom_scenarios

    def get_scenario(self, scenario_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        sid = str(scenario_id or "").strip().lower()
        if sid in self._stock_scenario_summaries:
            p = STOCK_SCENARIO_DIR / f"{sid}.json"
            if p.exists():
                d = json.loads(p.read_text(encoding="utf-8"))
                d["is_stock"] = True
                return d
        if sid in self._custom_scenarios:
            return copy.deepcopy(self._custom_scenarios[sid])
        return None

    def scenarios_catalogue(self) -> dict[str, dict[str, Any]]:
        self.refresh_if_changed()
        out: dict[str, dict[str, Any]] = {}
        for sid, meta in self._stock_scenario_summaries.items():
            out[sid] = dict(meta)
        for sid, doc in self._custom_scenarios.items():
            ships_c = doc.get("ships") if isinstance(doc.get("ships"), list) else ([doc["ship"]] if isinstance(doc.get("ship"), dict) else [])
            def_hull = str((ships_c[0].get("hull_id") if ships_c else "") or "corvette_escort")
            out[sid] = {
                "scenario_id": sid,
                "title": str(doc.get("title") or sid),
                "objective_type": str((doc.get("objective") or {}).get("type", "")),
                "ship_count": len(ships_c),
                "contact_count": len(doc.get("contacts") or ()),
                "default_hull_id": def_hull,
                "briefing": str(doc.get("briefing") or ""),
                "has_narrative": bool(isinstance(doc.get("narrative"), dict) and doc["narrative"].get("hails")),
                "is_stock": False,
            }
        return out

    def list_campaign_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        from .story_linter import STOCK_CAMPAIGN_IDS

        return tuple(sorted(STOCK_CAMPAIGN_IDS) + sorted(self._custom_campaigns.keys()))

    def list_custom_campaign_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(sorted(self._custom_campaigns.keys()))

    def has_campaign(self, campaign_id: str) -> bool:
        self.refresh_if_changed()
        from .story_linter import STOCK_CAMPAIGN_IDS

        cid = str(campaign_id or "").strip().lower()
        return cid in STOCK_CAMPAIGN_IDS or cid in self._custom_campaigns

    def get_campaign(self, campaign_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        from ..campaigns.campaign_loader import stock_iron_in_the_dust_manifest

        cid = str(campaign_id or "").strip().lower()
        if cid == "iron_in_the_dust":
            return stock_iron_in_the_dust_manifest()
        if cid in self._custom_campaigns:
            return copy.deepcopy(self._custom_campaigns[cid])
        return None

    def campaigns_catalogue(self) -> dict[str, dict[str, Any]]:
        self.refresh_if_changed()
        from ..campaigns.campaign_loader import stock_iron_in_the_dust_manifest

        stock_doc = stock_iron_in_the_dust_manifest()
        out: dict[str, dict[str, Any]] = {
            "iron_in_the_dust": {
                "campaign_id": "iron_in_the_dust",
                "title": stock_doc["title"],
                "subtitle": stock_doc["subtitle"],
                "mission_count": len(stock_doc["missions"]),
                "entry_node_id": stock_doc["entry_node_id"],
                "is_stock": True,
            }
        }
        for cid, doc in self._custom_campaigns.items():
            out[cid] = {
                "campaign_id": cid,
                "title": str(doc.get("title") or cid),
                "subtitle": str(doc.get("subtitle") or ""),
                "mission_count": len(doc.get("missions") or ()),
                "entry_node_id": str(doc.get("entry_node_id") or ""),
                "is_stock": False,
            }
        return out

    def list_attribute_pack_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        from .attributes_schema import STOCK_ATTRIBUTE_PACK_IDS

        return tuple(sorted(STOCK_ATTRIBUTE_PACK_IDS) + sorted(self._custom_attributes.keys()))

    def list_custom_attribute_pack_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(sorted(self._custom_attributes.keys()))

    def has_attribute_pack(self, pack_id: str) -> bool:
        self.refresh_if_changed()
        from .attributes_schema import STOCK_ATTRIBUTE_PACK_IDS

        pid = str(pack_id or "").strip().lower()
        return pid in STOCK_ATTRIBUTE_PACK_IDS or pid in self._custom_attributes

    def get_attribute_pack(self, pack_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        from .attributes_schema import STOCK_ATTRIBUTE_PACK_ID, stock_canonical_attributes

        pid = str(pack_id or "").strip().lower()
        if pid == STOCK_ATTRIBUTE_PACK_ID:
            return stock_canonical_attributes()
        if pid in self._custom_attributes:
            return copy.deepcopy(self._custom_attributes[pid])
        return None

    def attributes_catalogue(self) -> dict[str, dict[str, Any]]:
        self.refresh_if_changed()
        from .attributes_schema import STOCK_ATTRIBUTE_PACK_ID, stock_canonical_attributes

        stock_doc = stock_canonical_attributes()
        out: dict[str, dict[str, Any]] = {
            STOCK_ATTRIBUTE_PACK_ID: {
                "pack_id": STOCK_ATTRIBUTE_PACK_ID,
                "title": stock_doc["title"],
                "description": stock_doc["description"],
                "modified_count": 0,
                "faction_count": len(stock_doc["factions"]),
                "is_stock": True,
            }
        }
        for pid, doc in self._custom_attributes.items():
            met = doc.get("attribute_metrics") or {}
            out[pid] = {
                "pack_id": pid,
                "title": str(doc.get("title") or pid),
                "description": str(doc.get("description") or ""),
                "modified_count": int(met.get("modified_count", 0)),
                "faction_count": len(doc.get("factions") or {}),
                "is_stock": False,
            }
        return out

    def list_catalogue_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(["ceres", "sol"] + sorted(self._custom_catalogues.keys()))

    def list_custom_catalogue_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(sorted(self._custom_catalogues.keys()))

    def has_catalogue(self, catalogue_id: str) -> bool:
        self.refresh_if_changed()
        from .star_system_builder import STOCK_CATALOGUE_IDS

        cid = str(catalogue_id or "").strip().lower()
        return cid in STOCK_CATALOGUE_IDS or cid in self._custom_catalogues

    def get_catalogue_manifest(self, catalogue_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        from .star_system_builder import STOCK_CATALOGUE_IDS, stock_catalogue_manifest

        cid = str(catalogue_id or "").strip().lower()
        if cid in STOCK_CATALOGUE_IDS:
            return stock_catalogue_manifest("sol" if "sol" in cid and "ceres" not in cid else "ceres")
        if cid in self._custom_catalogues:
            return copy.deepcopy(self._custom_catalogues[cid])
        return None

    def catalogues_summary(self) -> dict[str, dict[str, Any]]:
        self.refresh_if_changed()
        from ..universe.ephemeris import build_sol_ceres_catalogue, build_sol_system_catalogue

        c_ceres = build_sol_ceres_catalogue()
        c_sol = build_sol_system_catalogue()
        out: dict[str, dict[str, Any]] = {
            "ceres": {
                "catalogue_id": "ceres",
                "title": "Dawn Ceres Reference Sector",
                "description": "5 bodies · 2 orbital depots (700 km & 1,000 km)",
                "body_count": len(c_ceres.bodies),
                "station_count": len(c_ceres.stations),
                "catalogue_hash": c_ceres.catalogue_hash,
                "is_stock": True,
            },
            "sol": {
                "catalogue_id": "sol",
                "title": "Sol System (9 Regions · 35 Stations)",
                "description": "Canonical 32-body offline Solar System ephemeris",
                "body_count": len(c_sol.bodies),
                "station_count": len(c_sol.stations),
                "catalogue_hash": c_sol.catalogue_hash,
                "is_stock": True,
            },
        }
        for cid, doc in self._custom_catalogues.items():
            met = doc.get("catalogue_metrics") or {}
            out[cid] = {
                "catalogue_id": cid,
                "title": str(doc.get("title") or cid),
                "description": str(doc.get("description") or ""),
                "body_count": len(doc.get("bodies") or ()),
                "station_count": len(doc.get("stations") or ()),
                "starter_station_id": str(doc.get("starter_station_id") or ""),
                "catalogue_hash": str(met.get("catalogue_hash") or ""),
                "is_stock": False,
            }
        return out

    def list_kitbash_ids(self) -> tuple[str, ...]:
        self.refresh_if_changed()
        return tuple(sorted(self._custom_kitbash.keys()))

    def has_kitbash(self, kitbash_id: str) -> bool:
        self.refresh_if_changed()
        kid = str(kitbash_id or "").strip().lower()
        return kid in self._custom_kitbash

    def get_kitbash(self, kitbash_id: str) -> dict[str, Any] | None:
        self.refresh_if_changed()
        kid = str(kitbash_id or "").strip().lower()
        if kid in self._custom_kitbash:
            return copy.deepcopy(self._custom_kitbash[kid])
        return None

    def list_custom_binary_assets(self, kind: str) -> list[str]:
        sub = "assets/models" if kind == "glb" else "assets/audio"
        ext = "*.glb" if kind == "glb" else "*.wav"
        adir = self.content_dir / sub
        if not adir.is_dir():
            return []
        return sorted(p.name for p in adir.glob(ext) if p.is_file() and not p.is_symlink())

    def kitbash_catalogue(self) -> dict[str, dict[str, Any]]:
        self.refresh_if_changed()
        out: dict[str, dict[str, Any]] = {}
        for kid, doc in self._custom_kitbash.items():
            met = doc.get("kitbash_metrics") or {}
            out[kid] = {
                "kitbash_id": kid,
                "title": str(doc.get("title") or kid),
                "description": str(doc.get("description") or ""),
                "base_visual_model": str(doc.get("base_visual_model") or "corvette_escort"),
                "custom_glb_file": str(doc.get("custom_glb_file") or ""),
                "target_hull_id": str(doc.get("target_hull_id") or ""),
                "module_count": len(doc.get("modules") or ()),
                "mfd_preset_id": str((doc.get("mfd_layout") or {}).get("preset_id") or "combat_wall"),
                "pdc_sky_coverage_pct": float(met.get("pdc_sky_coverage_pct", 0.0)),
                "is_stock": False,
            }
        return out

    def save_binary_asset(self, kind: str, filename: str, raw_bytes: bytes) -> dict[str, Any]:
        """Validate & atomically save a binary .glb or .wav asset under content/assets/{models,audio}/."""
        from .kitbash_schema import inspect_glb_bytes, inspect_wav_bytes, validate_asset_filename

        k = str(kind or "").strip().lower()
        if k == "glb":
            clean_name = validate_asset_filename(filename, "glb")
            report = inspect_glb_bytes(raw_bytes)
            sub_dir = self.content_dir / "assets" / "models"
        elif k == "wav":
            clean_name = validate_asset_filename(filename, "wav")
            report = inspect_wav_bytes(raw_bytes)
            sub_dir = self.content_dir / "assets" / "audio"
        else:
            raise ValueError(f"unsupported_binary_asset_kind:{kind}")

        sub_dir.mkdir(parents=True, exist_ok=True)
        target_path = sub_dir / clean_name
        tmp_path = sub_dir / f".{clean_name}.tmp"
        tmp_path.write_bytes(bytes(raw_bytes))
        tmp_path.replace(target_path)
        self.reload(force=True)
        return {
            "ok": True,
            "kind": k,
            "filename": clean_name,
            "path": str(target_path),
            "inspection": report,
            "content_hash": self.content_hash,
        }

    def apply_kitbash_to_hull(self, kitbash_data: dict[str, Any], target_hull_id: str) -> dict[str, Any]:
        """Validate a CS-07 kitbash rig and bind its 1:1 sockets, modules, livery, MFD & FX onto a custom CS-01 hull."""
        from .kitbash_schema import build_compact_hull_kitbash_embed, evaluate_kitbash_design

        hid = validate_identifier(target_hull_id, "target_hull_id")
        if hid in self._stock_hulls or hid == "lab_ship":
            raise ValueError(f"cannot_overwrite_stock_hull:{hid}")
        hull_doc = self.get_hull(hid)
        if hull_doc is None:
            raise KeyError(f"unknown_custom_hull:{hid}")

        kb_in = copy.deepcopy(kitbash_data)
        kb_in["target_hull_id"] = hid
        ev_kb = evaluate_kitbash_design(kb_in, content_dir=self.content_dir)
        kb_res = ev_kb["resolved"]

        # Persist the kitbash rig itself first
        saved_kb = self.save_item("kitbash", kb_res)

        sock = kb_res["sockets"]
        hp = dict(hull_doc.get("hardpoints") or {})
        rg_n = int(hp.get("railguns", len(sock["muzzle_offsets_m"]["railgun"])))
        pd_n = int(hp.get("pd_turrets", len(sock["muzzle_offsets_m"]["pdc"])))

        # Ensure muzzle arrays satisfy shipyard_validator's max(1, count) length while preserving exact authored sockets
        L, _W, H = sock["dimensions_m"]
        rail_pts = list(sock["muzzle_offsets_m"]["railgun"])
        while len(rail_pts) < max(1, rg_n):
            rail_pts.append([round(L * 0.47, 2), round(len(rail_pts) * 1.4, 2), round(-H * 0.12, 2)])
        if len(rail_pts) > max(1, rg_n):
            rail_pts = rail_pts[: max(1, rg_n)]

        pdc_pts = list(sock["muzzle_offsets_m"]["pdc"])
        while len(pdc_pts) < max(1, pd_n):
            pdc_pts.append([round(L * 0.18, 2), 0.0, round(H * 0.48, 2)])

        hull_doc["visual_model"] = kb_res["base_visual_model"]
        hull_doc["kitbash_id"] = kb_res["kitbash_id"]
        hull_doc["kitbash"] = build_compact_hull_kitbash_embed(kb_res)
        geom = dict(hull_doc.get("geometry") or {})
        geom["dimensions_m"] = list(sock["dimensions_m"])
        geom["bounding_radius_m"] = float(sock["bounding_radius_m"])
        geom["bridge_class"] = str(sock["bridge_class"])
        geom["bridge_eye_offset_m"] = list(sock["bridge_eye_offset_m"])
        geom["dock_collar_offset_m"] = list(sock["dock_collar_offset_m"])
        geom["drive_bell_offset_m"] = list(sock["drive_bell_offset_m"])
        geom["tether_hardpoint_m"] = list(sock["tether_hardpoint_m"])
        geom["muzzle_offsets_m"] = {"railgun": rail_pts, "pdc": pdc_pts}
        hull_doc["geometry"] = geom
        # Recompute inertia tensor cleanly if dimensions changed materially
        hull_doc.pop("inertia_diag_kg_m2", None)
        hull_doc.pop("shipyard_metrics", None)

        saved_hull = self.save_item("hulls", hull_doc)
        return {
            "ok": True,
            "kitbash_id": saved_kb["item_id"],
            "hull_id": saved_hull["item_id"],
            "hull": saved_hull["item"],
            "kitbash": saved_kb["item"],
            "kitbash_metrics": ev_kb["metrics"],
            "hull_metrics": saved_hull["metrics"],
            "content_hash": self.content_hash,
        }

    def full_catalogue(self) -> dict[str, Any]:
        """Assemble full Shipyard Studio catalogue (stock + custom) for /api/v2/creator/catalogue."""
        self.refresh_if_changed()
        from ..hulls.loadouts import LOADOUT_PRESETS
        from ..universe.propulsion import PROPULSION_PROFILES

        engines: dict[str, Any] = {}
        for pid, prof in PROPULSION_PROFILES.items():
            if prof.family == "RCS":
                continue
            d = prof.to_dict()
            d["is_stock"] = True
            engines[pid] = d
        for pid, doc in self._custom_engines.items():
            engines[pid] = copy.deepcopy(doc)

        weapons = stock_weapons_copy()
        for wid, doc in self._custom_weapons.items():
            weapons[wid] = copy.deepcopy(doc)

        pdcs = stock_pdcs_copy()
        for pid, doc in self._custom_pdcs.items():
            pdcs[pid] = copy.deepcopy(doc)

        loadouts: dict[str, Any] = {}
        for lid, ldoc in LOADOUT_PRESETS.items():
            d = copy.deepcopy(ldoc)
            d["loadout_id"] = lid
            d["is_stock"] = True
            loadouts[lid] = d
        for lid, ldoc in self._custom_loadouts.items():
            loadouts[lid] = copy.deepcopy(ldoc)

        hulls: dict[str, Any] = {}
        for hid, hdoc in self._stock_hulls.items():
            d = copy.deepcopy(hdoc)
            if "shipyard_metrics" not in d:
                d["shipyard_metrics"] = evaluate_shipyard_design(d, registry=self)["metrics"]
            hulls[hid] = d
        for hid, hdoc in self._custom_hulls.items():
            hulls[hid] = copy.deepcopy(hdoc)

        return {
            "ok": True,
            "content_dir": str(self.content_dir),
            "content_hash": self.content_hash,
            "stock_visual_models": list(STOCK_VISUAL_MODELS),
            "hulls": hulls,
            "engines": engines,
            "weapons": weapons,
            "pdcs": pdcs,
            "loadouts": loadouts,
            "scenarios": self.scenarios_catalogue(),
            "campaigns": self.campaigns_catalogue(),
            "attributes": self.attributes_catalogue(),
            "catalogues": self.catalogues_summary(),
            "kitbash": self.kitbash_catalogue(),
            "themes": copy.deepcopy(self._custom_themes),
            "hotas": copy.deepcopy(self._custom_hotas),
            "custom_glb_assets": self.list_custom_binary_assets("glb"),
            "custom_wav_assets": self.list_custom_binary_assets("wav"),
            "quarantined": list(self._quarantined),
        }

    # --- Mutations (Strictly Overlay-Only; Never Mutates Stock Files) ---
    def save_item(self, category: str, data: dict[str, Any]) -> dict[str, Any]:
        self.refresh_if_changed()
        cat = str(category or "").strip().lower()
        metrics: dict[str, Any] | None = None
        warnings: list[str] = []

        if cat in ("engine", "engines"):
            cat_dir = "engines"
            validated = validate_custom_engine_spec(data)
            item_id = validated["profile_id"]
            if item_id in self._stock_engine_ids():
                raise ValueError(f"cannot_overwrite_stock_engine:{item_id}")
        elif cat in ("weapon", "weapons"):
            cat_dir = "weapons"
            validated = validate_weapon_spec(data)
            item_id = validated["weapon_id"]
            if item_id in STOCK_WEAPONS:
                raise ValueError(f"cannot_overwrite_stock_weapon:{item_id}")
        elif cat in ("pdc", "pdcs"):
            cat_dir = "pdcs"
            validated = validate_pdc_spec(data)
            item_id = validated["pdc_id"]
            if item_id in STOCK_PDCS:
                raise ValueError(f"cannot_overwrite_stock_pdc:{item_id}")
        elif cat in ("loadout", "loadouts"):
            cat_dir = "loadouts"
            validated = self.validate_custom_loadout(data)
            item_id = validated["loadout_id"]
            if item_id in self._stock_loadout_ids():
                raise ValueError(f"cannot_overwrite_stock_loadout:{item_id}")
        elif cat in ("hull", "hulls"):
            cat_dir = "hulls"
            ev = evaluate_shipyard_design(data, registry=self)
            validated = ev["resolved"]
            metrics = ev["metrics"]
            warnings = ev["warnings"]
            item_id = validated["hull_id"]
            if item_id in self._stock_hulls or item_id == "lab_ship":
                raise ValueError(f"cannot_overwrite_stock_hull:{item_id}")
        elif cat in ("scenario", "scenarios", "mission", "missions"):
            from .mission_editor import evaluate_mission_design

            cat_dir = "scenarios"
            item_id_pre = validate_identifier(data.get("scenario_id") if isinstance(data, dict) else "", "scenario_id")
            if item_id_pre in self._stock_scenario_summaries:
                raise ValueError(f"cannot_overwrite_stock_scenario:{item_id_pre}")
            ev = evaluate_mission_design(data, registry=self, run_10_tick_sim=True)
            validated = ev["resolved"]
            metrics = ev["metrics"]
            warnings = ev["warnings"]
            item_id = validated["scenario_id"]
        elif cat in ("campaign", "campaigns"):
            from .story_linter import STOCK_CAMPAIGN_IDS, evaluate_campaign_design

            cat_dir = "campaigns"
            item_id_pre = validate_identifier(data.get("campaign_id") if isinstance(data, dict) else "", "campaign_id")
            if item_id_pre in STOCK_CAMPAIGN_IDS:
                raise ValueError(f"cannot_overwrite_stock_campaign:{item_id_pre}")
            ev = evaluate_campaign_design(data, registry=self)
            validated = ev["resolved"]
            metrics = ev["metrics"]
            warnings = ev["warnings"]
            item_id = validated["campaign_id"]
        elif cat in ("attribute", "attributes", "attribute_pack", "attribute_packs"):
            from .attributes_schema import STOCK_ATTRIBUTE_PACK_IDS, evaluate_attribute_pack

            cat_dir = "attributes"
            item_id_pre = validate_identifier(data.get("pack_id") if isinstance(data, dict) else "", "pack_id")
            if item_id_pre in STOCK_ATTRIBUTE_PACK_IDS:
                raise ValueError(f"cannot_overwrite_stock_attribute_pack:{item_id_pre}")
            ev = evaluate_attribute_pack(data)
            validated = ev["resolved"]
            metrics = ev["metrics"]
            warnings = ev["warnings"]
            item_id = validated["pack_id"]
        elif cat in ("catalogue", "catalogues", "star_system", "star_systems"):
            from .star_system_builder import STOCK_CATALOGUE_IDS, evaluate_star_system_design

            cat_dir = "catalogues"
            raw_cid_in = str((data.get("catalogue_id") if isinstance(data, dict) else "") or "").strip().lower()
            if raw_cid_in in STOCK_CATALOGUE_IDS:
                raise ValueError(f"cannot_overwrite_stock_catalogue:{raw_cid_in}")
            item_id_pre = validate_identifier(raw_cid_in, "catalogue_id")
            if item_id_pre in STOCK_CATALOGUE_IDS:
                raise ValueError(f"cannot_overwrite_stock_catalogue:{item_id_pre}")
            ev = evaluate_star_system_design(data, verify_live_planner=True)
            validated = ev["resolved"]
            metrics = ev["metrics"]
            warnings = ev["warnings"]
            item_id = validated["catalogue_id"]
        elif cat in ("kitbash", "kitbashes"):
            from .kitbash_schema import STOCK_KITBASH_IDS, evaluate_kitbash_design

            cat_dir = "kitbash"
            raw_kid_in = str((data.get("kitbash_id") if isinstance(data, dict) else "") or "").strip().lower()
            if raw_kid_in in STOCK_KITBASH_IDS:
                raise ValueError(f"cannot_overwrite_stock_kitbash:{raw_kid_in}")
            item_id_pre = validate_identifier(raw_kid_in, "kitbash_id")
            if item_id_pre in STOCK_KITBASH_IDS:
                raise ValueError(f"cannot_overwrite_stock_kitbash:{item_id_pre}")
            ev = evaluate_kitbash_design(data, content_dir=self.content_dir)
            validated = ev["resolved"]
            metrics = ev["metrics"]
            warnings = ev["warnings"]
            item_id = validated["kitbash_id"]
        elif cat in ("theme", "themes"):
            from .pack_manager import evaluate_theme_preset

            cat_dir = "themes"
            ev = evaluate_theme_preset(data)
            validated = ev["resolved"]
            metrics = ev["metrics"]
            warnings = ev["warnings"]
            item_id = validated["theme_id"]
        elif cat in ("hotas", "hotas_profile", "hotas_profiles"):
            from .pack_manager import evaluate_hotas_preset

            cat_dir = "hotas"
            ev = evaluate_hotas_preset(data)
            validated = ev["resolved"]
            metrics = ev["metrics"]
            warnings = ev["warnings"]
            item_id = validated["profile_id"]
        else:
            raise ValueError(f"unsupported_category:{category}")

        target_dir = self.content_dir / cat_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / f"{item_id}.json"
        tmp_path = target_dir / f".{item_id}.json.tmp"
        tmp_path.write_text(json.dumps(validated, indent=2, sort_keys=False) + "\n", encoding="utf-8")
        tmp_path.replace(target_path)
        self.reload(force=True)
        return {
            "ok": True,
            "category": cat_dir,
            "item_id": item_id,
            "path": str(target_path),
            "content_hash": self.content_hash,
            "item": validated,
            "metrics": metrics,
            "warnings": warnings,
        }

    def delete_item(self, category: str, item_id: str) -> dict[str, Any]:
        self.refresh_if_changed()
        cat_map = {
            "hull": "hulls", "hulls": "hulls",
            "engine": "engines", "engines": "engines",
            "weapon": "weapons", "weapons": "weapons",
            "pdc": "pdcs", "pdcs": "pdcs",
            "loadout": "loadouts", "loadouts": "loadouts",
            "scenario": "scenarios", "scenarios": "scenarios",
            "mission": "scenarios", "missions": "scenarios",
            "campaign": "campaigns", "campaigns": "campaigns",
            "attribute": "attributes", "attributes": "attributes",
            "attribute_pack": "attributes", "attribute_packs": "attributes",
            "catalogue": "catalogues", "catalogues": "catalogues",
            "star_system": "catalogues", "star_systems": "catalogues",
            "kitbash": "kitbash", "kitbashes": "kitbash",
            "theme": "themes", "themes": "themes",
            "hotas": "hotas", "hotas_profile": "hotas", "hotas_profiles": "hotas",
        }
        cat_dir = cat_map.get(str(category or "").strip().lower())
        if not cat_dir:
            raise ValueError(f"unsupported_category:{category}")
        raw_del_id = str(item_id or "").strip().lower()
        from .attributes_schema import STOCK_ATTRIBUTE_PACK_IDS
        from .kitbash_schema import STOCK_KITBASH_IDS
        from .pack_manager import STOCK_HOTAS_IDS, STOCK_THEME_IDS
        from .star_system_builder import STOCK_CATALOGUE_IDS
        from .story_linter import STOCK_CAMPAIGN_IDS

        if cat_dir == "catalogues" and raw_del_id in STOCK_CATALOGUE_IDS:
            raise ValueError(f"cannot_delete_stock_item:catalogues:{raw_del_id}")
        if cat_dir == "kitbash" and raw_del_id in STOCK_KITBASH_IDS:
            raise ValueError(f"cannot_delete_stock_item:kitbash:{raw_del_id}")
        if cat_dir == "themes" and raw_del_id in STOCK_THEME_IDS:
            raise ValueError(f"cannot_delete_stock_item:themes:{raw_del_id}")
        if cat_dir == "hotas" and raw_del_id in STOCK_HOTAS_IDS:
            raise ValueError(f"cannot_delete_stock_item:hotas:{raw_del_id}")
        clean_id = validate_identifier(item_id, "item_id")

        if (
            (cat_dir == "hulls" and (clean_id in self._stock_hulls or clean_id == "lab_ship"))
            or (cat_dir == "engines" and clean_id in self._stock_engine_ids())
            or (cat_dir == "weapons" and clean_id in STOCK_WEAPONS)
            or (cat_dir == "pdcs" and clean_id in STOCK_PDCS)
            or (cat_dir == "loadouts" and clean_id in self._stock_loadout_ids())
            or (cat_dir == "scenarios" and clean_id in self._stock_scenario_summaries)
            or (cat_dir == "campaigns" and clean_id in STOCK_CAMPAIGN_IDS)
            or (cat_dir == "attributes" and clean_id in STOCK_ATTRIBUTE_PACK_IDS)
            or (cat_dir == "catalogues" and clean_id in STOCK_CATALOGUE_IDS)
            or (cat_dir == "kitbash" and clean_id in STOCK_KITBASH_IDS)
        ):
            raise ValueError(f"cannot_delete_stock_item:{cat_dir}:{clean_id}")
        target_path = self.content_dir / cat_dir / f"{clean_id}.json"
        if not target_path.exists():
            raise KeyError(f"custom_item_not_found:{cat_dir}:{clean_id}")
        target_path.unlink()
        self.reload(force=True)
        return {
            "ok": True,
            "category": cat_dir,
            "deleted_id": clean_id,
            "content_hash": self.content_hash,
        }


_DEFAULT_REGISTRY: ContentRegistry | None = None


def get_content_registry(content_dir: str | Path | None = None) -> ContentRegistry:
    global _DEFAULT_REGISTRY
    if content_dir is not None:
        return ContentRegistry(content_dir)
    resolved = resolve_content_dir(None)
    if _DEFAULT_REGISTRY is None or _DEFAULT_REGISTRY.content_dir != resolved:
        _DEFAULT_REGISTRY = ContentRegistry(resolved)
    else:
        _DEFAULT_REGISTRY.refresh_if_changed()
    return _DEFAULT_REGISTRY
