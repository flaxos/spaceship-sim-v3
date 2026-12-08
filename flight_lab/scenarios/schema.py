"""Strict JSON schema validation and manifest loader for all V3 scenarios."""
import json
import math
from pathlib import Path

MANIFEST_DIR = Path(__file__).resolve().parent / "manifests"
VALID_SEATS = frozenset({"helm", "engineering", "ops"})
VALID_OBJECTIVES = frozenset({
    "beacon_dwell",
    "dock_or_abort",
    "rescue_hold",
    "encounter_survive_or_neutralize",
    "sector_sandbox",
})


def _list_scenarios():
    return tuple(sorted(p.stem for p in MANIFEST_DIR.glob("*.json")))


VALID_SCENARIOS = _list_scenarios()


def _is_vec3(val):
    return isinstance(val, list) and len(val) == 3 and all(
        type(x) in (int, float) and math.isfinite(x) for x in val
    )


def validate_manifest(data):
    """Validate scenario dict against required schema before simulation tick 0."""
    if not isinstance(data, dict):
        raise ValueError("manifest must be a JSON object")
    required = ("scenario_id", "seed", "enabled_seats", "ship", "contacts", "objective")
    for key in required:
        if key not in data:
            raise ValueError(f"missing scenario key {key}")

    seats = data["enabled_seats"]
    if not isinstance(seats, list) or "helm" not in seats or not set(seats) <= VALID_SEATS:
        raise ValueError(f"invalid enabled_seats: {seats!r}")

    ship = data["ship"]
    if not isinstance(ship, dict) or not _is_vec3(ship.get("position_m")) or not _is_vec3(ship.get("velocity_mps")):
        raise ValueError("invalid ship kinematics")
    for num_key in ("dry_mass_kg", "main_fuel_kg", "rcs_fuel_kg", "main_max_n", "main_ve", "rcs_max_n", "rcs_torque_nm", "max_safe_g"):
        if num_key in ship:
            val = ship[num_key]
            if type(val) not in (int, float) or not math.isfinite(val) or val < 0:
                raise ValueError(f"invalid ship {num_key}")
    if "physics_model" in ship and ship["physics_model"] not in ("kinematic", "expanse_v1"):
        raise ValueError(f"invalid physics_model {ship['physics_model']!r}")
    if "inertia_diag" in ship and not _is_vec3(ship["inertia_diag"]):
        raise ValueError("invalid ship inertia_diag")

    contacts = data["contacts"]
    if not isinstance(contacts, list) or not contacts:
        raise ValueError("contacts must be a non-empty list")
    contact_ids = set()
    for c in contacts:
        if not isinstance(c, dict) or not c.get("id") or not _is_vec3(c.get("position_m")):
            raise ValueError(f"invalid contact {c!r}")
        if "velocity_mps" in c and not _is_vec3(c["velocity_mps"]):
            raise ValueError(f"invalid contact velocity {c['id']}")
        contact_ids.add(c["id"])

    berth = data.get("berth")
    if berth is not None:
        if not isinstance(berth, dict) or not berth.get("id") or not _is_vec3(berth.get("position_m")):
            raise ValueError("invalid berth definition")
        if berth["id"] not in contact_ids:
            raise ValueError(f"berth {berth['id']} missing from contacts")

    obj = data["objective"]
    if not isinstance(obj, dict) or obj.get("type") not in VALID_OBJECTIVES:
        raise ValueError(f"invalid objective {obj!r}")
    if obj["type"] == "beacon_dwell" and obj.get("target_id") not in contact_ids:
        raise ValueError("objective target_id missing from contacts")
    if obj["type"] == "dock_or_abort":
        if berth is None or obj.get("berth_id") != berth["id"] or obj.get("abort_id") not in contact_ids:
            raise ValueError("dock_or_abort references missing berth or abort_id")
    if obj["type"] == "rescue_hold" and obj.get("target_id") not in contact_ids:
        raise ValueError("rescue_hold target_id missing from contacts")
    if obj["type"] == "encounter_survive_or_neutralize":
        if obj.get("hostile_id") not in contact_ids or obj.get("safe_id") not in contact_ids:
            raise ValueError("encounter objective references missing contact")
        if "ops" not in seats:
            raise ValueError("encounter scenario requires ops seat")
    if obj["type"] == "sector_sandbox":
        if berth is None or obj.get("berth_id") not in contact_ids:
            raise ValueError("sector_sandbox requires valid berth and berth_id in contacts")
    for g in data.get("gravity_sources", ()):
        if not isinstance(g, dict) or not g.get("id") or not _is_vec3(g.get("position_m")):
            raise ValueError(f"invalid gravity source {g!r}")
        for fk in ("mu", "radius_m", "soi_radius_m"):
            v = g.get(fk)
            if type(v) not in (int, float) or not math.isfinite(v) or v < 0:
                raise ValueError(f"invalid gravity {fk}")
    return data


def load_scenario(scenario_id):
    path = MANIFEST_DIR / f"{scenario_id}.json"
    if not path.exists():
        raise ValueError(f"unknown scenario {scenario_id!r}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return validate_manifest(data)
