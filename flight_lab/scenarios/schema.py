"""Strict JSON schema validation and manifest loader for all V3 scenarios."""
import json
import math
from pathlib import Path

from ..ai import VALID_AI_PROFILES
from ..hulls import VALID_LOADOUTS, is_valid_hull, is_valid_loadout
from ..theater import VALID_THEATER_SECTORS

MANIFEST_DIR = Path(__file__).resolve().parent / "manifests"
VALID_SEATS = frozenset({"helm", "engineering", "ops", "command", "tactical"})
VALID_OBJECTIVES = frozenset({
    "beacon_dwell",
    "dock_or_abort",
    "rescue_hold",
    "encounter_survive_or_neutralize",
    "sector_sandbox",
    "fleet_coop",
    "fleet_skirmish",
    "campaign_mission",
    "ship_shakedown", "tactical_watch",
})


def _list_scenarios():
    return tuple(sorted(p.stem for p in MANIFEST_DIR.glob("*.json")))


VALID_SCENARIOS = _list_scenarios()


def is_valid_scenario(scenario_id: str) -> bool:
    """Return True if `scenario_id` is one of the 50 stock scenarios or a validated Creation Suite overlay scenario."""
    sid = str(scenario_id or "").strip().lower()
    if sid in VALID_SCENARIOS:
        return True
    from ..creation.registry import get_content_registry
    return get_content_registry().has_scenario(sid)


def list_all_scenarios() -> tuple[str, ...]:
    """Return sorted stock scenario IDs followed by sorted custom overlay scenario IDs."""
    from ..creation.registry import get_content_registry
    return get_content_registry().list_scenario_ids()


def _is_vec3(val):
    return isinstance(val, list) and len(val) == 3 and all(
        type(x) in (int, float) and math.isfinite(x) for x in val
    )


def _validate_ship_cfg(ship, label="ship"):
    if not isinstance(ship, dict) or not _is_vec3(ship.get("position_m")) or not _is_vec3(ship.get("velocity_mps")):
        raise ValueError(f"invalid {label} kinematics")
    for num_key in ("dry_mass_kg", "main_fuel_kg", "rcs_fuel_kg", "main_max_n", "main_ve", "rcs_max_n", "rcs_torque_nm", "max_safe_g", "tether_max_n"):
        if num_key in ship:
            val = ship[num_key]
            if type(val) not in (int, float) or not math.isfinite(val) or val < 0:
                raise ValueError(f"invalid {label} {num_key}")
    if "physics_model" in ship and ship["physics_model"] not in ("kinematic", "expanse_v1"):
        raise ValueError(f"invalid physics_model {ship['physics_model']!r}")
    if "inertia_diag" in ship and not _is_vec3(ship["inertia_diag"]):
        raise ValueError(f"invalid {label} inertia_diag")
    if "hull_id" in ship and str(ship["hull_id"]) != "lab_ship" and not is_valid_hull(str(ship["hull_id"])):
        raise ValueError(f"invalid {label} hull_id {ship['hull_id']!r}")
    if "loadout" in ship and not is_valid_loadout(str(ship["loadout"]).lower()):
        raise ValueError(f"invalid {label} loadout {ship['loadout']!r}")
    if "enabled_seats" in ship:
        s_seats = ship["enabled_seats"]
        if not isinstance(s_seats, list) or "helm" not in s_seats or not set(s_seats) <= VALID_SEATS:
            raise ValueError(f"invalid {label} enabled_seats: {s_seats!r}")
    if "initial_hud_blackout" in ship and not isinstance(ship["initial_hud_blackout"], bool):
        raise ValueError(f"invalid {label} initial_hud_blackout")
    if "unlimited_rcs" in ship and not isinstance(ship["unlimited_rcs"], bool):
        raise ValueError(f"invalid {label} unlimited_rcs")
    if "initial_bank_b_status" in ship and str(ship["initial_bank_b_status"]).upper() not in ("NOMINAL", "DEGRADED", "OFFLINE", "DESTROYED"):
        raise ValueError(f"invalid {label} initial_bank_b_status")
    if "initial_main_fuel_kg" in ship:
        val = ship["initial_main_fuel_kg"]
        if type(val) not in (int, float) or not math.isfinite(val) or val < 0:
            raise ValueError(f"invalid {label} initial_main_fuel_kg")


def validate_manifest(data):
    """Validate scenario dict against required schema before simulation tick 0."""
    if not isinstance(data, dict):
        raise ValueError("manifest must be a JSON object")
    required = ("scenario_id", "seed", "enabled_seats", "contacts", "objective")
    for key in required:
        if key not in data:
            raise ValueError(f"missing scenario key {key}")
    if "ship" not in data and "ships" not in data:
        raise ValueError("missing scenario key ship")

    seats = data["enabled_seats"]
    tactical_only = (
        isinstance(data.get("objective"), dict)
        and data["objective"].get("type") == "tactical_watch"
        and data["objective"].get("watch") == "dedicated"
        and "tactical" in seats
    )
    if not isinstance(seats, list) or ("helm" not in seats and not tactical_only) or not set(seats) <= VALID_SEATS:
        raise ValueError(f"invalid enabled_seats: {seats!r}")

    ships = data.get("ships")
    ship_ids = set()
    factions = set()
    if ships is not None:
        if not isinstance(ships, list) or not ships:
            raise ValueError("ships must be a non-empty list")
        for idx, scfg in enumerate(ships):
            _validate_ship_cfg(scfg, f"ships[{idx}]")
            sid = scfg.get("id")
            if not isinstance(sid, str) or not sid or sid in ship_ids:
                raise ValueError(f"invalid or duplicate ship id {sid!r}")
            ship_ids.add(sid)
            factions.add(str(scfg.get("faction", "alpha")))
    if "ship" in data:
        _validate_ship_cfg(data["ship"], "ship")
        if ships is None:
            sid = data["ship"].get("id", "lab_ship")
            ship_ids.add(sid)
            factions.add(str(data["ship"].get("faction", "alpha")))

    contacts = data["contacts"]
    if not isinstance(contacts, list) or not contacts:
        raise ValueError("contacts must be a non-empty list")
    contact_ids = set()
    for c in contacts:
        if not isinstance(c, dict) or not c.get("id") or not _is_vec3(c.get("position_m")):
            raise ValueError(f"invalid contact {c!r}")
        if "velocity_mps" in c and not _is_vec3(c["velocity_mps"]):
            raise ValueError(f"invalid contact velocity {c['id']}")
        if "ai_profile" in c and c["ai_profile"] not in VALID_AI_PROFILES:
            raise ValueError(f"invalid contact ai_profile {c['ai_profile']!r}")
        if "gravity_bound" in c and not isinstance(c["gravity_bound"], bool):
            raise ValueError(f"invalid contact gravity_bound {c['id']}")
        if "orbit_parent" in c and (not isinstance(c["orbit_parent"], str) or not c["orbit_parent"]):
            raise ValueError(f"invalid contact orbit_parent {c['id']}")
        for fk in ("orbit_radius_m", "orbit_phase_rad", "orbit_omega_rad_s", "orbit_inclination_rad", "jump_radius_m"):
            if fk in c and (type(c[fk]) not in (int, float) or not math.isfinite(c[fk])):
                raise ValueError(f"invalid contact {fk} {c['id']}")
        if c.get("kind") == "gate" and c.get("dest_sector") not in VALID_THEATER_SECTORS:
            raise ValueError(f"invalid gate dest_sector {c['id']}")
        if "anonymous_until_tracked" in c and not isinstance(c["anonymous_until_tracked"], bool):
            raise ValueError(f"invalid contact anonymous_until_tracked {c['id']}")
        if "thermal_burst" in c:
            tb = c["thermal_burst"]
            if not isinstance(tb, dict):
                raise ValueError(f"invalid contact thermal_burst {c['id']}")
            for bk in ("start_tick", "end_tick"):
                if bk not in tb or type(tb[bk]) is not int or tb[bk] < 0:
                    raise ValueError(f"invalid contact thermal_burst {bk} {c['id']}")
            if tb["end_tick"] < tb["start_tick"]:
                raise ValueError(f"invalid contact thermal_burst window {c['id']}")
            em_b = tb.get("emission", 2.2)
            if type(em_b) not in (int, float) or not math.isfinite(em_b) or em_b < 0.0:
                raise ValueError(f"invalid contact thermal_burst emission {c['id']}")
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
    if obj["type"] == "fleet_coop":
        if len(ship_ids) < 2:
            raise ValueError("fleet_coop requires at least two ships")
        if obj.get("hostile_id") and obj["hostile_id"] not in contact_ids:
            raise ValueError("fleet_coop hostile_id missing from contacts")
    if obj["type"] == "fleet_skirmish":
        if len(ship_ids) < 2 or len(factions) < 2:
            raise ValueError("fleet_skirmish requires opposing ship factions")
    if obj["type"] == "tactical_watch":
        from ..operations import validate_operation
        validate_operation(data, contact_ids)
    if obj["type"] == "ship_shakedown":
        if berth is None or obj.get("berth_id") not in contact_ids or obj.get("target_id") not in contact_ids:
            raise ValueError("ship_shakedown requires valid berth, berth_id, and target_id in contacts")
    if obj["type"] == "campaign_mission":
        vcs = obj.get("victory_conditions")
        if not isinstance(vcs, list) or not vcs:
            raise ValueError("campaign_mission requires non-empty victory_conditions list")
        valid_kinds = {
            "dock_berth", "neutralize_contacts", "dwell_target",
            "tether_contact", "recover_black_box", "transfer_completed",
            "flag_set", "survive_ticks",
        }
        for vc in vcs:
            if not isinstance(vc, dict) or vc.get("kind") not in valid_kinds:
                raise ValueError(f"invalid campaign_mission victory condition {vc!r}")
            for cref in ("berth_id", "target_id", "tether_target_id"):
                if vc.get(cref) and vc[cref] not in contact_ids:
                    raise ValueError(f"campaign_mission condition references missing contact {vc[cref]!r}")
            for cid in vc.get("contact_ids", ()):
                if cid not in contact_ids:
                    raise ValueError(f"campaign_mission condition references missing contact {cid!r}")
    if "continuous_save" in data and not isinstance(data["continuous_save"], bool):
        raise ValueError("continuous_save must be boolean")
    if "unlimited_rcs" in data and not isinstance(data["unlimited_rcs"], bool):
        raise ValueError("unlimited_rcs must be boolean")
    if "stranded_loss_enabled" in data and not isinstance(data["stranded_loss_enabled"], bool):
        raise ValueError("stranded_loss_enabled must be boolean")
    for text_key in ("briefing", "role_hint"):
        if text_key in data and (not isinstance(data[text_key], str) or not data[text_key].strip()):
            raise ValueError(f"invalid {text_key}")
    for list_key in ("win_conditions", "loss_conditions"):
        if list_key in data:
            items = data[list_key]
            if not isinstance(items, list) or not items or not all(isinstance(x, str) and x.strip() for x in items):
                raise ValueError(f"invalid {list_key}")
    if "key_landmarks" in data:
        lms = data["key_landmarks"]
        if not isinstance(lms, list) or not all(isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"] for x in lms):
            raise ValueError("invalid key_landmarks")
    if "sensor_config" in data:
        sc = data["sensor_config"]
        if not isinstance(sc, dict):
            raise ValueError("sensor_config must be a mapping")
        for sk in (
            "passive_range_m", "active_range_mult", "ping_range_mult", "bearing_range_mult",
            "flare_detect_range_m", "flare_emission_threshold", "flare_cone_deg",
        ):
            if sk in sc and (type(sc[sk]) not in (int, float) or not math.isfinite(sc[sk]) or sc[sk] <= 0.0):
                raise ValueError(f"invalid sensor_config {sk}")
        for ik in ("flare_persist_ticks", "last_known_ttl_ticks"):
            if ik in sc and (type(sc[ik]) is not int or sc[ik] <= 0):
                raise ValueError(f"invalid sensor_config {ik}")
    if "theater_sector" in data and data["theater_sector"] not in VALID_THEATER_SECTORS:
        raise ValueError(f"invalid theater_sector {data['theater_sector']!r}")
    grav_ids = set()
    for g in data.get("gravity_sources", ()):
        if not isinstance(g, dict) or not g.get("id") or not _is_vec3(g.get("position_m")):
            raise ValueError(f"invalid gravity source {g!r}")
        if "velocity_mps" in g and not _is_vec3(g["velocity_mps"]):
            raise ValueError(f"invalid gravity velocity_mps {g['id']}")
        for fk in ("mu", "radius_m", "soi_radius_m"):
            v = g.get(fk)
            if type(v) not in (int, float) or not math.isfinite(v) or v < 0:
                raise ValueError(f"invalid gravity {fk}")
        if "orbit_parent" in g:
            if not isinstance(g["orbit_parent"], str) or not g["orbit_parent"]:
                raise ValueError(f"invalid gravity orbit_parent {g['id']}")
            r_orb = g.get("orbit_radius_m")
            if type(r_orb) not in (int, float) or not math.isfinite(r_orb) or r_orb <= 0.0:
                raise ValueError(f"invalid gravity orbit_radius_m {g['id']}")
        for ok in ("orbit_phase_rad", "orbit_omega_rad_s", "orbit_inclination_rad"):
            if ok in g and (type(g[ok]) not in (int, float) or not math.isfinite(g[ok])):
                raise ValueError(f"invalid gravity {ok} {g['id']}")
        grav_ids.add(g["id"])
    for g in data.get("gravity_sources", ()):
        if "orbit_parent" in g and (g["orbit_parent"] not in grav_ids or g["orbit_parent"] == g["id"]):
            raise ValueError(f"unknown gravity orbit_parent {g['orbit_parent']!r}")
    return data


def load_scenario(scenario_id):
    path = MANIFEST_DIR / f"{scenario_id}.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        return validate_manifest(data)
    from ..creation.registry import get_content_registry
    custom = get_content_registry().get_scenario(str(scenario_id or ""))
    if custom is not None:
        return validate_manifest(custom)
    raise ValueError(f"unknown scenario {scenario_id!r}")
