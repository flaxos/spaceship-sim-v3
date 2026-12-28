"""Strict JSON schema validation and manifest loader for declarative ship hulls."""
import json
import math
from pathlib import Path

MANIFEST_DIR = Path(__file__).resolve().parent / "manifests"
VALID_ROLES = frozenset({
    "courier", "tug", "escort", "recon", "patrol", "gunship",
    "mining", "stealth", "research", "scout", "racing",
    "transport_third", "transport_second", "transport_first",
    "destroyer", "cruiser",
})
VALID_CABIN_CLASSES = frozenset({"THIRD_CLASS", "SECOND_CLASS", "FIRST_CLASS"})
CABIN_CLASS_RANK: dict[str, int] = {"THIRD_CLASS": 1, "SECOND_CLASS": 2, "FIRST_CLASS": 3}
VALID_BERTH_SIZES = frozenset({"SMALL", "MEDIUM", "LARGE", "CAPITAL"})
VALID_SEATS = frozenset({"helm", "engineering", "ops", "command", "tactical"})
VALID_BRIDGE_CLASSES = frozenset({"SMALL_CANOPY", "MEDIUM_DECK", "LARGE_CIC"})
REQUIRED_FIELDS = (
    "hull_id", "role_class", "dry_mass_kg", "inertia_diag_kg_m2",
    "main_fuel_cap_kg", "rcs_fuel_cap_kg", "main_max_n", "main_ve",
    "rcs_max_n", "rcs_torque_nm", "max_safe_g", "reactor_max_mw",
    "heatsink_max_k", "radiator_area_m2", "banks", "hardpoints", "geometry", "enabled_seats",
)


def _list_hulls():
    return tuple(sorted(p.stem for p in MANIFEST_DIR.glob("*.json")))


VALID_HULLS = _list_hulls()


def is_valid_hull(hull_id: str) -> bool:
    """Check whether `hull_id` is a stock playable hull or a validated Creation Suite overlay hull."""
    hid = str(hull_id or "").strip().lower()
    if hid in VALID_HULLS:
        return True
    from ..creation.registry import get_content_registry
    return get_content_registry().has_hull(hid)


def list_all_hulls() -> tuple[str, ...]:
    """Return sorted stock hulls followed by sorted custom overlay hulls."""
    from ..creation.registry import get_content_registry
    return get_content_registry().list_hull_ids()


def _pos_num(v, *, allow_zero=False):
    return type(v) in (int, float) and math.isfinite(v) and (v >= 0.0 if allow_zero else v > 0.0)


def _vec3(v):
    return isinstance(v, list) and len(v) == 3 and all(type(x) in (int, float) and math.isfinite(x) for x in v)


def _validate_geometry(geom):
    if not isinstance(geom, dict):
        raise ValueError("hull geometry must be an object")
    dims = geom.get("dimensions_m")
    if not _vec3(dims) or not all(x > 0.0 for x in dims):
        raise ValueError("invalid hull geometry.dimensions_m")
    if not _pos_num(geom.get("bounding_radius_m")):
        raise ValueError("invalid hull geometry.bounding_radius_m")
    bcls = geom.get("bridge_class")
    if bcls not in VALID_BRIDGE_CLASSES:
        raise ValueError(f"invalid hull geometry.bridge_class {bcls!r}")
    for vkey in ("bridge_eye_offset_m", "dock_collar_offset_m", "drive_bell_offset_m", "tether_hardpoint_m"):
        if not _vec3(geom.get(vkey)):
            raise ValueError(f"invalid hull geometry.{vkey}")
    muzzles = geom.get("muzzle_offsets_m")
    if not isinstance(muzzles, dict) or not {"railgun", "pdc"} <= set(muzzles):
        raise ValueError("invalid hull geometry.muzzle_offsets_m")
    for mkey in ("railgun", "pdc"):
        arr = muzzles[mkey]
        if not isinstance(arr, list) or not all(_vec3(pt) for pt in arr):
            raise ValueError(f"invalid hull geometry.muzzle_offsets_m.{mkey}")


def validate_hull(data):
    """Validate declarative ship hull manifest before tick 0."""
    if not isinstance(data, dict):
        raise ValueError("hull manifest must be a JSON object")
    for key in REQUIRED_FIELDS:
        if key not in data:
            raise ValueError(f"missing hull key {key}")
    if data["role_class"] not in VALID_ROLES:
        raise ValueError(f"invalid hull role_class {data['role_class']!r}")
    for key in (
        "dry_mass_kg", "main_fuel_cap_kg", "rcs_fuel_cap_kg", "main_max_n", "main_ve",
        "rcs_max_n", "rcs_torque_nm", "max_safe_g", "reactor_max_mw", "heatsink_max_k", "radiator_area_m2",
    ):
        if not _pos_num(data[key]):
            raise ValueError(f"invalid hull positive field {key}")
    inertia = data["inertia_diag_kg_m2"]
    if not isinstance(inertia, list) or len(inertia) != 3 or not all(_pos_num(x) for x in inertia):
        raise ValueError("invalid hull inertia_diag_kg_m2")
    banks = data["banks"]
    if not isinstance(banks, dict) or not {"a", "b"} <= set(banks):
        raise ValueError("hull banks must define 'a' and 'b'")
    hp = data["hardpoints"]
    if not isinstance(hp, dict):
        raise ValueError("hull hardpoints must be an object")
    for hkey in ("pd_turrets", "cm_racks", "tether_winch"):
        if hkey not in hp or type(hp[hkey]) is not int or hp[hkey] < 0:
            raise ValueError(f"invalid hull hardpoints.{hkey}")
    for opt_hkey in ("railguns", "torpedo_tubes"):
        if opt_hkey in hp and (type(hp[opt_hkey]) is not int or hp[opt_hkey] < 0):
            raise ValueError(f"invalid hull hardpoints.{opt_hkey}")
    if "torpedo_ammo_cap" in data and (type(data["torpedo_ammo_cap"]) is not int or data["torpedo_ammo_cap"] < 0):
        raise ValueError("invalid hull torpedo_ammo_cap")
    if "probe_ammo_cap" in data and (type(data["probe_ammo_cap"]) is not int or data["probe_ammo_cap"] < 0):
        raise ValueError("invalid hull probe_ammo_cap")
    if "cargo_cap_kg" in data and not _pos_num(data["cargo_cap_kg"], allow_zero=True):
        raise ValueError("invalid hull cargo_cap_kg")
    if "hab_berths" in data and (type(data["hab_berths"]) is not int or data["hab_berths"] < 0):
        raise ValueError("invalid hull hab_berths")
    if "cabin_class" in data and str(data["cabin_class"]).upper() not in VALID_CABIN_CLASSES:
        raise ValueError(f"invalid hull cabin_class {data['cabin_class']!r}")
    if "berth_size_class" in data and str(data["berth_size_class"]).upper() not in VALID_BERTH_SIZES:
        raise ValueError(f"invalid hull berth_size_class {data['berth_size_class']!r}")
    if "signature_multiplier" in data and not _pos_num(data["signature_multiplier"]):
        raise ValueError("invalid hull signature_multiplier")
    if "sensor_range_multiplier" in data and not _pos_num(data["sensor_range_multiplier"]):
        raise ValueError("invalid hull sensor_range_multiplier")
    if "mining_yield_multiplier" in data and not _pos_num(data["mining_yield_multiplier"]):
        raise ValueError("invalid hull mining_yield_multiplier")
    if "science_lab_tier" in data and (type(data["science_lab_tier"]) is not int or data["science_lab_tier"] < 0):
        raise ValueError("invalid hull science_lab_tier")
    if "min_crew" in data and (type(data["min_crew"]) is not int or data["min_crew"] < 1):
        raise ValueError("invalid hull min_crew")
    if "lore_summary" in data and not isinstance(data["lore_summary"], str):
        raise ValueError("invalid hull lore_summary")
    if "default_loadout" in data and not isinstance(data["default_loadout"], str):
        raise ValueError("invalid hull default_loadout")
    if "visual_model" in data and (not isinstance(data["visual_model"], str) or not data["visual_model"].strip()):
        raise ValueError("invalid hull visual_model")
    for opt_id_key in ("engine_profile_id", "railgun_id", "pdc_id"):
        if opt_id_key in data and not isinstance(data[opt_id_key], str):
            raise ValueError(f"invalid hull {opt_id_key}")
    if "railgun_muzzle_mps" in data and not _pos_num(data["railgun_muzzle_mps"]):
        raise ValueError("invalid hull railgun_muzzle_mps")
    if "railgun_cooldown_ticks" in data and (type(data["railgun_cooldown_ticks"]) is not int or data["railgun_cooldown_ticks"] < 0):
        raise ValueError("invalid hull railgun_cooldown_ticks")
    if "railgun_cap_draw_mj" in data and not _pos_num(data["railgun_cap_draw_mj"]):
        raise ValueError("invalid hull railgun_cap_draw_mj")
    if "railgun_waste_heat_mj" in data and not _pos_num(data["railgun_waste_heat_mj"], allow_zero=True):
        raise ValueError("invalid hull railgun_waste_heat_mj")
    _validate_geometry(data["geometry"])
    seats = data["enabled_seats"]
    if not isinstance(seats, list) or "helm" not in seats or not set(seats) <= VALID_SEATS:
        raise ValueError(f"invalid hull enabled_seats {seats!r}")
    return data


DEFAULT_HAB_BERTHS_BY_ROLE: dict[str, int] = {
    "courier": 4,
    "tug": 4,
    "mining": 8,
    "escort": 6,
    "gunship": 4,
    "recon": 2,
    "scout": 2,
    "patrol": 2,
    "stealth": 2,
    "research": 6,
    "racing": 1,
    "transport_third": 24,
    "transport_second": 16,
    "transport_first": 8,
    "destroyer": 6,
    "cruiser": 12,
}

DEFAULT_CABIN_CLASS_BY_ROLE: dict[str, str] = {
    "mining": "THIRD_CLASS",
    "transport_third": "THIRD_CLASS",
    "transport_second": "SECOND_CLASS",
    "transport_first": "FIRST_CLASS",
}


def hull_hab_berths(hull_dict: dict) -> int:
    """Return finite certified passenger/hab berth count for a hull (with role fallback)."""
    raw = hull_dict.get("hab_berths")
    if isinstance(raw, int) and raw >= 0:
        return int(raw)
    role = str(hull_dict.get("role_class", "courier")).strip().lower()
    return int(DEFAULT_HAB_BERTHS_BY_ROLE.get(role, 4))


def hull_cabin_class(hull_dict: dict) -> str:
    """Return certified passenger cabin class (`THIRD_CLASS`, `SECOND_CLASS`, `FIRST_CLASS`)."""
    raw = str(hull_dict.get("cabin_class") or "").strip().upper()
    if raw in VALID_CABIN_CLASSES:
        return raw
    role = str(hull_dict.get("role_class", "courier")).strip().lower()
    return DEFAULT_CABIN_CLASS_BY_ROLE.get(role, "SECOND_CLASS")


def hull_signature_multiplier(hull_dict: dict) -> float:
    raw = hull_dict.get("signature_multiplier")
    if isinstance(raw, (int, float)) and math.isfinite(raw) and raw > 0.0:
        return max(0.15, min(3.0, float(raw)))
    return 1.0


def hull_sensor_range_multiplier(hull_dict: dict) -> float:
    raw = hull_dict.get("sensor_range_multiplier")
    if isinstance(raw, (int, float)) and math.isfinite(raw) and raw > 0.0:
        return max(0.5, min(3.0, float(raw)))
    return 1.0


def hull_mining_yield_multiplier(hull_dict: dict) -> float:
    raw = hull_dict.get("mining_yield_multiplier")
    if isinstance(raw, (int, float)) and math.isfinite(raw) and raw > 0.0:
        return max(0.5, min(5.0, float(raw)))
    if str(hull_dict.get("hull_id", "")).lower() == "heavy_tug":
        return 1.5
    return 1.0


def hull_min_crew(hull_dict: dict) -> int:
    raw = hull_dict.get("min_crew")
    if isinstance(raw, int) and raw >= 1:
        return int(raw)
    return 2


def load_hull(hull_id):
    path = MANIFEST_DIR / f"{hull_id}.json"
    if path.exists():
        return validate_hull(json.loads(path.read_text(encoding="utf-8")))
    from ..creation.registry import get_content_registry
    custom = get_content_registry().get_hull(str(hull_id or ""))
    if custom is not None:
        return validate_hull(custom)
    raise ValueError(f"unknown hull {hull_id!r}")


def validate_scenario_capabilities(hull, manifest):
    """Ensure scenario seats and contract objectives fit the selected hull capabilities."""
    validate_hull(hull)
    hull_seats = set(hull["enabled_seats"])
    req_seats = set(manifest.get("enabled_seats", ["helm"]))
    if not req_seats <= hull_seats:
        missing = sorted(req_seats - hull_seats)
        raise ValueError(f"hull {hull['hull_id']} lacks required seats {missing}")
    hp = hull["hardpoints"]
    obj_type = manifest.get("objective", {}).get("type")
    if obj_type == "rescue_hold" and hp.get("tether_winch", 0) < 1:
        raise ValueError(f"hull {hull['hull_id']} lacks tether_winch required for rescue_hold")
    if obj_type == "encounter_survive_or_neutralize" and (hp.get("pd_turrets", 0) < 1 and hp.get("railguns", 0) < 1):
        raise ValueError(f"hull {hull['hull_id']} lacks offensive/PD hardpoints for encounter")
