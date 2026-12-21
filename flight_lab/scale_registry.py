"""Canonical 1:1 physical scale registry (1 Godot unit = 1.0 meter, ADR-075 & ADR-076).

Single Python source of truth for playable hull physical dimensions, exterior structures,
3-class bridge interior dimensions, collar-flush visual docking offsets, and hull-proportional
exterior camera distances. Playable hull dimensions are loaded directly from declarative
manifests under `flight_lab/hulls/manifests/*.json` to prevent drift.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from .hulls.schema import VALID_HULLS, is_valid_hull, list_all_hulls, load_hull

# Canonical 1:1 meter specs for exterior NPC hulls, salvage pods, beacons & stations (ADR-076)
STRUCTURE_GEOMETRY: dict[str, dict[str, Any]] = {
    "freighter_hull": {
        "id": "freighter_hull",
        "title": "Belt Ore Freighter",
        "dimensions_m": [185.0, 36.0, 32.0],
        "bounding_radius_m": 96.0,
        "drive_bell_offset_m": [-92.5, 0.0, 0.0],
    },
    "wreck_hulk": {
        "id": "wreck_hulk",
        "title": "Derelict Wreck Hulk",
        "dimensions_m": [42.0, 16.0, 14.0],
        "bounding_radius_m": 24.0,
    },
    "salvage_pod": {
        "id": "salvage_pod",
        "title": "Belt Salvage Cargo Pod",
        "dimensions_m": [14.0, 5.0, 5.0],
        "bounding_radius_m": 7.5,
        "tow_ring_offset_m": [7.0, 0.0, 0.0],
    },
    "nav_beacon": {
        "id": "nav_beacon",
        "title": "Orbital Nav Beacon",
        "dimensions_m": [4.0, 4.0, 10.0],
        "bounding_radius_m": 5.5,
    },
    "belt_station": {
        "id": "belt_station",
        "title": "Belt Ring Station",
        "dimensions_m": [640.0, 260.0, 260.0],
        "bounding_radius_m": 340.0,
        "drum_diameter_m": 260.0,
        "collar_diameter_m": 18.0,
        "dock_collar_offset_m": [320.0, 0.0, 0.0],
    },
}

# Canonical 1:1 interior bridge dimensions (width_m, length_m, height_m)
BRIDGE_INTERIOR_DIMS_M: dict[str, list[float]] = {
    "SMALL_CANOPY": [2.2, 2.6, 1.7],
    "MEDIUM_DECK": [4.8, 5.6, 2.6],
    "LARGE_CIC": [7.5, 9.0, 3.4],
}

# Dual-Layer depth clipping invariants (ADR-075)
EXTERIOR_CAMERA_NEAR_M = 1.0
EXTERIOR_CAMERA_FAR_M = 250_000.0
EXTERIOR_SHADOW_MAX_DIST_M = 1_200.0
INTERIOR_CAMERA_NEAR_M = 0.04
INTERIOR_CAMERA_FAR_M = 20.0


@lru_cache(maxsize=16)
def _stock_hull_geometry(hull_id: str) -> dict[str, Any]:
    manifest = load_hull(hull_id)
    geom = dict(manifest["geometry"])
    geom["hull_id"] = manifest["hull_id"]
    geom["title"] = manifest.get("title", manifest["hull_id"])
    geom["visual_model"] = manifest.get("visual_model", manifest["hull_id"])
    return geom


def hull_geometry(hull_id: str) -> dict[str, Any]:
    """Return canonical 1:1 physical geometry dictionary for a stock or custom playable hull."""
    hid = str(hull_id or "").strip().lower()
    if hid in VALID_HULLS:
        return dict(_stock_hull_geometry(hid))
    if hid and is_valid_hull(hid):
        from .creation.registry import get_content_registry

        reg = get_content_registry()
        raw_custom = reg.get_hull(hid)
        manifest = raw_custom if raw_custom is not None else load_hull(hid)
        geom = dict(manifest["geometry"])
        geom["hull_id"] = manifest["hull_id"]
        geom["title"] = manifest.get("title", manifest["hull_id"])
        geom["visual_model"] = manifest.get("visual_model", "corvette_escort")
        if isinstance(manifest.get("kitbash"), dict):
            geom["kitbash"] = dict(manifest["kitbash"])
        elif manifest.get("kitbash_id"):
            kb_doc = reg.get_kitbash(str(manifest["kitbash_id"]))
            if kb_doc is not None:
                from .creation.kitbash_schema import build_compact_hull_kitbash_embed

                geom["kitbash"] = build_compact_hull_kitbash_embed(kb_doc)
        return geom
    return dict(_stock_hull_geometry("lab_courier"))


def structure_geometry(structure_id: str) -> dict[str, Any]:
    """Return canonical 1:1 physical geometry dictionary for an exterior structure or NPC hull."""
    if structure_id not in STRUCTURE_GEOMETRY:
        raise ValueError(f"unknown structure {structure_id!r}")
    return dict(STRUCTURE_GEOMETRY[structure_id])


def all_hull_geometries(*, include_custom: bool = False) -> dict[str, dict[str, Any]]:
    ids = list_all_hulls() if include_custom else VALID_HULLS
    return {hid: hull_geometry(hid) for hid in ids}


def resolve_contact_model_key(contact_id: str, contact: dict[str, Any] | None = None) -> str:
    """Resolve canonical 1:1 visual/bounding model key matching cockpit/scale_registry.gd."""
    c = contact or {}
    explicit = str(c.get("hull_id") or c.get("model_key") or "").strip().lower()
    if explicit in VALID_HULLS or explicit in STRUCTURE_GEOMETRY or (explicit and is_valid_hull(explicit)):
        return explicit
    tkind = str(c.get("kind", "ship")).strip().lower()
    low = str(contact_id or c.get("id") or "").strip().lower()
    if tkind == "salvage":
        if any(k in low for k in ("pod", "crate", "container", "cargo")):
            return "salvage_pod"
        return "wreck_hulk"
    if tkind == "berth" or any(k in low for k in ("station", "depot", "yards", "collar")):
        return "belt_station"
    if any(k in low for k in ("bastion", "gunship", "iron_crown", "enforcer")):
        return "bastion_gunship"
    if any(k in low for k in ("tug", "resolute", "mule")):
        return "heavy_tug"
    if "prospect" in low and "barge" in low:
        return "wreck_hulk"
    if any(k in low for k in ("freight", "hauler", "barge", "ferry", "lark")):
        return "freighter_hull"
    if any(k in low for k in ("kestrel", "skiff", "scout", "jackal")):
        return "kestrel_recon"
    if any(k in low for k in ("courier", "halcyon", "hesper")):
        return "lab_courier"
    if any(k in low for k in ("corvette", "meridian", "rocinante", "corsair", "raider", "vanguard")):
        return "corvette_escort"
    return "morrigan_patrol"


def resolve_contact_bounding_radius_m(contact_id: str, contact: dict[str, Any] | None = None) -> float:
    """Return canonical 1:1 bounding radius in meters for a ship or exterior contact."""
    key = resolve_contact_model_key(contact_id, contact)
    if key in VALID_HULLS or (key not in STRUCTURE_GEOMETRY and is_valid_hull(key)):
        return float(hull_geometry(key).get("bounding_radius_m", 17.5))
    if key in STRUCTURE_GEOMETRY:
        return float(STRUCTURE_GEOMETRY[key].get("bounding_radius_m", 24.0))
    return 19.5


def tether_attach_range_m(
    own_hull_id: str,
    target_id: str,
    target_contact: dict[str, Any] | None = None,
    *,
    base_range_m: float = 85.0,
    surface_clearance_m: float = 45.0,
) -> float:
    """1:1 scale-aware magnetic grapple launch envelope (guarantees safe hull-to-hull standoff)."""
    own_r = float(hull_geometry(own_hull_id).get("bounding_radius_m", 17.5))
    tgt_r = resolve_contact_bounding_radius_m(target_id, target_contact)
    return round(max(float(base_range_m), own_r + tgt_r + float(surface_clearance_m)), 1)


def orbit_camera_distance_m(hull_id: str) -> float:
    """Default hull-proportional exterior orbit camera distance (1.45x ship length)."""
    dims = hull_geometry(hull_id)["dimensions_m"]
    return round(max(12.0, float(dims[0]) * 1.45), 2)


def visual_station_berth_offset_m(hull_id: str, station_id: str = "belt_station", *, station_collar_at_origin: bool = True) -> float:
    """Visual distance along -berth_forward so the station's 18 m docking collar sits flush
    against the ship's nose collar at authoritative berth_position_m (dist = 0 m) without
    altering any center-of-mass docking physics or breaking existing fixtures.

    `belt_station.glb` places `Sta_DockCollar` at local origin with its 640 m spine extending
    aft, so offsetting by `ship_collar_x` aligns nose collar to station bay collar flush.
    """
    ship_collar_x = float(hull_geometry(hull_id)["dock_collar_offset_m"][0])
    if station_collar_at_origin:
        return round(ship_collar_x, 2)
    station_collar_x = float(structure_geometry(station_id)["dock_collar_offset_m"][0])
    return round(ship_collar_x + station_collar_x, 2)


def export_scale_registry() -> dict[str, Any]:
    """Export complete 1:1 scale registry payload for APIs, tests, and asset verification."""
    return {
        "unit": "1_godot_unit_eq_1_meter",
        "depth_layers": {
            "exterior_near_m": EXTERIOR_CAMERA_NEAR_M,
            "exterior_far_m": EXTERIOR_CAMERA_FAR_M,
            "exterior_shadow_max_m": EXTERIOR_SHADOW_MAX_DIST_M,
            "interior_near_m": INTERIOR_CAMERA_NEAR_M,
            "interior_far_m": INTERIOR_CAMERA_FAR_M,
        },
        "hulls": all_hull_geometries(),
        "structures": {k: dict(v) for k, v in STRUCTURE_GEOMETRY.items()},
        "bridges_m": {k: list(v) for k, v in BRIDGE_INTERIOR_DIMS_M.items()},
    }
