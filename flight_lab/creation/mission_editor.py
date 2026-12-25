"""Visual Mission & Encounter Editor serializer, spatial clearance solver & 10-tick auditor (CS-02 · ADR-096)."""
from __future__ import annotations

import copy
from contextlib import contextmanager
import json
import math
import os
from typing import Any

from ..ai import VALID_AI_PROFILES
from ..hulls import is_valid_hull, load_hull, validate_scenario_capabilities
from ..mission_brief import build_mission_brief, humanize_id
from ..scale_registry import hull_geometry, resolve_contact_bounding_radius_m
from ..scenarios.schema import VALID_OBJECTIVES, VALID_SEATS, validate_manifest
from .weapons_schema import validate_identifier

MAX_RAW_SINGLE_SHIP_BYTES = 15_000
MIN_INTERACTIVE_HAIL_TICKS = 1_800  # 30.0 s at 60 Hz
VALID_CONTRACT_KINDS = frozenset({
    "haul_salvage",
    "gravity_salvage",
    "contested_delivery",
    "stealth_blockade",
    "convoy_resupply",
    "bounty_duel",
    "distress_escort",
    "distress_rescue",
})


def _hull_half_extents(hull_id: str | None) -> tuple[float, float, float]:
    """Return (half_length_x, half_beam_y, half_height_z) in meters."""
    if not hull_id or hull_id == "lab_ship":
        return (16.0, 5.0, 4.0)
    try:
        geo = hull_geometry(hull_id)
        dims = geo.get("dimensions_m") or [32.0, 12.0, 8.0]
        return (float(dims[0]) * 0.5, float(dims[1]) * 0.5, float(dims[2]) * 0.5)
    except Exception:
        return (16.0, 6.0, 4.5)


def oriented_box_overlap(
    pos_a: list[float] | tuple[float, ...],
    hull_a: str | None,
    pos_b: list[float] | tuple[float, ...],
    hull_b: str | None,
    margin_m: float = 2.0,
) -> bool:
    """Check whether two axis-aligned 1:1 ship hulls overlap at spawn (default facing +X)."""
    hx_a, hy_a, hz_a = _hull_half_extents(hull_a)
    hx_b, hy_b, hz_b = _hull_half_extents(hull_b)
    dx = abs(float(pos_a[0]) - float(pos_b[0]))
    dy = abs(float(pos_a[1]) - float(pos_b[1]))
    dz = abs(float(pos_a[2]) - float(pos_b[2]))
    return (
        dx < (hx_a + hx_b + margin_m)
        and dy < (hy_a + hy_b + margin_m)
        and dz < (hz_a + hz_b + margin_m)
    )


def _dist3(a: list[float] | tuple[float, ...], b: list[float] | tuple[float, ...]) -> float:
    return math.sqrt(
        (float(a[0]) - float(b[0])) ** 2
        + (float(a[1]) - float(b[1])) ** 2
        + (float(a[2]) - float(b[2])) ** 2
    )


def compute_circular_orbit_state(
    grav_source: dict[str, Any],
    *,
    orbit_radius_m: float,
    phase_deg: float = 0.0,
    inclination_deg: float = 0.0,
    prograde: bool = True,
) -> dict[str, Any]:
    """Compute circular Keplerian position_m and velocity_mps around a scenario gravity source."""
    mu = float(grav_source.get("mu", 0.0))
    if mu <= 0.0:
        raise ValueError("gravity_source_mu_must_be_positive")
    body_r = max(0.0, float(grav_source.get("radius_m", 0.0)))
    r = float(orbit_radius_m)
    if r <= body_r * 1.05:
        raise ValueError(f"orbit_radius_{r:.1f}m_inside_hazard_shell_{body_r * 1.05:.1f}m")
    g_pos = [float(c) for c in grav_source.get("position_m", [0.0, 0.0, 0.0])]
    g_vel = [float(c) for c in grav_source.get("velocity_mps", [0.0, 0.0, 0.0])]

    ph = math.radians(float(phase_deg))
    inc = math.radians(float(inclination_deg))
    v_circ = math.sqrt(mu / r)
    sign = 1.0 if prograde else -1.0

    rx_orb = r * math.cos(ph)
    ry_orb = r * math.sin(ph) * math.cos(inc)
    rz_orb = r * math.sin(ph) * math.sin(inc)

    vx_orb = -sign * v_circ * math.sin(ph)
    vy_orb = sign * v_circ * math.cos(ph) * math.cos(inc)
    vz_orb = sign * v_circ * math.cos(ph) * math.sin(inc)

    pos = [round(g_pos[0] + rx_orb, 2), round(g_pos[1] + ry_orb, 2), round(g_pos[2] + rz_orb, 2)]
    vel = [round(g_vel[0] + vx_orb, 4), round(g_vel[1] + vy_orb, 4), round(g_vel[2] + vz_orb, 4)]
    period_s = 2.0 * math.pi * math.sqrt((r ** 3) / mu)
    return {
        "position_m": pos,
        "velocity_mps": vel,
        "orbital_speed_mps": round(v_circ, 4),
        "period_s": round(period_s, 2),
    }


def auto_resolve_spawn_overlaps(scenario_input: dict[str, Any]) -> dict[str, Any]:
    """Deterministically nudge overlapping ships/contacts outside 1:1 bounding clearance & gravity surfaces."""
    data = copy.deepcopy(scenario_input)
    gravs = data.get("gravity_sources") or []
    ships = data.get("ships") if isinstance(data.get("ships"), list) else ([data["ship"]] if isinstance(data.get("ship"), dict) else [])
    contacts = data.get("contacts") if isinstance(data.get("contacts"), list) else []

    # 1. Push any entity spawned inside a gravity body outside 1.20 * radius_m
    for ent in list(ships) + list(contacts):
        pos = ent.get("position_m")
        if not isinstance(pos, list) or len(pos) != 3:
            continue
        for g in gravs:
            gpos = g.get("position_m") or [0.0, 0.0, 0.0]
            min_r = float(g.get("radius_m", 0.0)) * 1.20 + 40.0
            d = _dist3(pos, gpos)
            if min_r > 40.0 and d < min_r:
                if d < 1e-3:
                    pos[0] = round(float(gpos[0]) + min_r, 2)
                else:
                    scale_f = min_r / d
                    pos[0] = round(float(gpos[0]) + (float(pos[0]) - float(gpos[0])) * scale_f, 2)
                    pos[1] = round(float(gpos[1]) + (float(pos[1]) - float(gpos[1])) * scale_f, 2)
                    pos[2] = round(float(gpos[2]) + (float(pos[2]) - float(gpos[2])) * scale_f, 2)

    # 2. Deconflict ship-vs-ship overlaps along abeam +Y
    for i in range(len(ships)):
        for j in range(i + 1, len(ships)):
            sa, sb = ships[i], ships[j]
            guard = 0
            while oriented_box_overlap(sa["position_m"], sa.get("hull_id"), sb["position_m"], sb.get("hull_id"), margin_m=12.0) and guard < 16:
                _, hy_a, _ = _hull_half_extents(sa.get("hull_id"))
                _, hy_b, _ = _hull_half_extents(sb.get("hull_id"))
                sb["position_m"][1] = round(float(sb["position_m"][1]) + hy_a + hy_b + 30.0, 2)
                guard += 1

    # 3. Deconflict ship-vs-contact overlaps (move ship back along -X standoff)
    for s in ships:
        hx_s, hy_s, hz_s = _hull_half_extents(s.get("hull_id"))
        sr = max(hx_s, hy_s, hz_s)
        for c in contacts:
            cr = resolve_contact_bounding_radius_m(str(c.get("id", "contact")), c)
            min_sep = sr + cr + 35.0
            d = _dist3(s["position_m"], c["position_m"])
            if d < min_sep:
                s["position_m"][0] = round(float(c["position_m"][0]) - min_sep, 2)

    # Sync berth position if berth contact was moved
    if isinstance(data.get("berth"), dict):
        bid = data["berth"].get("id")
        for c in contacts:
            if c.get("id") == bid:
                data["berth"]["position_m"] = list(c["position_m"])
                if "velocity_mps" in c:
                    data["berth"]["velocity_mps"] = list(c["velocity_mps"])
                break
    return data


def _sanitize_text_no_underscores(text: str) -> str:
    """Replace raw snake_case identifiers in player-facing brief/win/loss lines if needed."""
    if "_" not in text:
        return text.strip()
    tokens = text.strip().split()
    out: list[str] = []
    for tok in tokens:
        stripped = tok.strip(".,;:()[]\"'")
        if "_" in stripped and stripped.replace("_", "").isalnum():
            prefix = tok[: len(tok) - len(tok.lstrip(".,;:()[]\"'"))]
            suffix = tok[len(tok.rstrip(".,;:()[]\"'")) :]
            out.append(f"{prefix}{humanize_id(stripped)}{suffix}")
        else:
            out.append(tok)
    return " ".join(out)


def build_preset_mission(preset_kind: str, scenario_id: str = "custom_mission_01") -> dict[str, Any]:
    """Return a clean, audit-passing starter scenario manifest for the Visual Mission Editor."""
    sid = validate_identifier(scenario_id, "scenario_id")
    kind = str(preset_kind or "combat_duel").strip().lower()

    if kind == "orbital_dock":
        g_src = {"id": "ceres_moonlet", "position_m": [0.0, 0.0, 0.0], "mu": 1_600_000_000.0, "radius_m": 1500.0, "soi_radius_m": 35000.0}
        st_orb = compute_circular_orbit_state(g_src, orbit_radius_m=12000.0, phase_deg=0.0)
        sh_orb = compute_circular_orbit_state(g_src, orbit_radius_m=12000.0, phase_deg=-4.5)
        return {
            "scenario_id": sid,
            "title": "Orbital Station Rendezvous and Latch",
            "seed": 42,
            "enabled_seats": ["helm", "engineering", "ops"],
            "continuous_save": True,
            "ship": {
                "id": "player_ship",
                "hull_id": "corvette_escort",
                "physics_model": "expanse_v1",
                "position_m": sh_orb["position_m"],
                "velocity_mps": sh_orb["velocity_mps"],
            },
            "gravity_sources": [g_src],
            "berth": {
                "id": "orbital_depot_alpha",
                "position_m": st_orb["position_m"],
                "velocity_mps": st_orb["velocity_mps"],
                "forward_world": [-1.0, 0.0, 0.0],
                "up_world": [0.0, 0.0, 1.0],
            },
            "contacts": [
                {
                    "id": "orbital_depot_alpha",
                    "kind": "berth",
                    "gravity_bound": True,
                    "position_m": st_orb["position_m"],
                    "velocity_mps": st_orb["velocity_mps"],
                    "forward_world": [-1.0, 0.0, 0.0],
                    "up_world": [0.0, 0.0, 1.0],
                    "emission": 1.6,
                },
                {
                    "id": "abort_beacon_01",
                    "kind": "beacon",
                    "gravity_bound": True,
                    "position_m": compute_circular_orbit_state(g_src, orbit_radius_m=12600.0, phase_deg=2.0)["position_m"],
                    "velocity_mps": compute_circular_orbit_state(g_src, orbit_radius_m=12600.0, phase_deg=2.0)["velocity_mps"],
                    "emission": 1.1,
                },
            ],
            "objective": {
                "type": "dock_or_abort",
                "berth_id": "orbital_depot_alpha",
                "abort_id": "abort_beacon_01",
                "abort_radius_m": 60.0,
                "abort_speed_mps": 1.0,
                "dwell_ticks": 180,
            },
            "briefing": "Match Keplerian orbit with Orbital Depot Alpha above Ceres Moonlet and execute a hard collar latch, or break off cleanly to Abort Beacon 01.",
            "role_hint": "Helm + Engineering · Phased orbital approach and collar alignment",
            "win_conditions": [
                "Hard latch at Orbital Depot Alpha",
                "OR hold station at Abort Beacon 01 for 3 s",
            ],
            "loss_conditions": [
                "Collar impact or planetoid surface collision",
                "Deplete all propellant before arrival",
            ],
        }

    if kind == "tether_rescue":
        return {
            "scenario_id": sid,
            "title": "Derelict Tow and Berth Recovery",
            "seed": 77,
            "enabled_seats": ["helm", "engineering", "ops", "command"],
            "ship": {
                "id": "rescue_tug",
                "hull_id": "heavy_tug",
                "physics_model": "expanse_v1",
                "position_m": [0.0, 0.0, 0.0],
                "velocity_mps": [0.0, 0.0, 0.0],
            },
            "berth": {
                "id": "tycho_collar",
                "position_m": [2400.0, 0.0, 0.0],
                "velocity_mps": [0.0, 0.0, 0.0],
                "forward_world": [-1.0, 0.0, 0.0],
                "up_world": [0.0, 0.0, 1.0],
            },
            "contacts": [
                {
                    "id": "tycho_collar",
                    "kind": "berth",
                    "position_m": [2400.0, 0.0, 0.0],
                    "velocity_mps": [0.0, 0.0, 0.0],
                    "forward_world": [-1.0, 0.0, 0.0],
                    "up_world": [0.0, 0.0, 1.0],
                    "emission": 1.6,
                },
                {
                    "id": "prospect_barge_01",
                    "kind": "salvage",
                    "position_m": [1100.0, -120.0, 0.0],
                    "velocity_mps": [0.3, -0.1, 0.0],
                    "mass_kg": 1200.0,
                    "emission": 1.2,
                },
            ],
            "objective": {
                "type": "campaign_mission",
                "victory_mode": "all",
                "victory_conditions": [
                    {"kind": "tether_contact", "target_id": "prospect_barge_01"},
                    {"kind": "dock_berth", "berth_id": "tycho_collar"},
                ],
            },
            "briefing": "Rendezvous with adrift Prospect Barge 01, attach the magnetic tow tether within 85 m, and haul the derelict back to Tycho Collar.",
            "role_hint": "Helm + Engineering · Smooth braking to < 0.85 m/s and tension-controlled tow",
            "win_conditions": [
                "Grapple Prospect Barge 01 with magnetic tether",
                "Hard latch at Tycho Collar with barge in tow",
            ],
            "loss_conditions": [
                "Own ship mission-killed or out of propellant",
            ],
        }

    if kind == "squadron_2v2":
        return {
            "scenario_id": sid,
            "title": "Squadron 2v2 Fleet Engagement",
            "seed": 108,
            "enabled_seats": ["helm", "engineering", "ops", "command"],
            "ships": [
                {
                    "id": "alpha_lead",
                    "faction": "alpha",
                    "hull_id": "corvette_escort",
                    "loadout": "guided_missile_rack",
                    "physics_model": "expanse_v1",
                    "position_m": [0.0, -120.0, 0.0],
                    "velocity_mps": [15.0, 0.0, 0.0],
                },
                {
                    "id": "alpha_wing",
                    "faction": "alpha",
                    "hull_id": "morrigan_patrol",
                    "physics_model": "expanse_v1",
                    "position_m": [-80.0, 140.0, 0.0],
                    "velocity_mps": [15.0, 0.0, 0.0],
                    "initial_watch_officers": {"helm": "AGGRESSIVE", "ops": "AGGRESSIVE", "engineering": "CONSERVATIVE"},
                },
                {
                    "id": "bravo_lead",
                    "faction": "bravo",
                    "hull_id": "corvette_escort",
                    "physics_model": "expanse_v1",
                    "position_m": [4200.0, -100.0, 0.0],
                    "velocity_mps": [-15.0, 0.0, 0.0],
                    "initial_watch_officers": {"helm": "AGGRESSIVE", "ops": "AGGRESSIVE", "engineering": "CONSERVATIVE"},
                },
                {
                    "id": "bravo_wing",
                    "faction": "bravo",
                    "hull_id": "kestrel_recon",
                    "physics_model": "expanse_v1",
                    "position_m": [4300.0, 150.0, 0.0],
                    "velocity_mps": [-15.0, 0.0, 0.0],
                    "initial_watch_officers": {"helm": "AGGRESSIVE", "ops": "CONSERVATIVE", "engineering": "CONSERVATIVE"},
                },
            ],
            "contacts": [
                {
                    "id": "arena_center_nav",
                    "kind": "beacon",
                    "position_m": [2100.0, 0.0, 0.0],
                    "velocity_mps": [0.0, 0.0, 0.0],
                    "emission": 1.2,
                }
            ],
            "objective": {"type": "fleet_skirmish"},
            "briefing": "Two-ship Alpha division intercepts opposing Bravo squadron near Arena Center Nav. Coordinate PDC screens, missile salvos, and railgun crossfire.",
            "role_hint": "Multi-Crew or Solo + Watch Officers · Focus fire and manage radiator vulnerability",
            "win_conditions": [
                "Mission-kill all opposing Bravo vessels",
            ],
            "loss_conditions": [
                "All friendly Alpha vessels mission-killed",
            ],
        }

    if kind == "freight_contract":
        return {
            "scenario_id": sid,
            "title": "Belt Freight Contract · Ice Core Delivery",
            "seed": 73,
            "continuous_save": True,
            "enabled_seats": ["helm", "engineering", "ops", "command"],
            "ship": {
                "id": "hauler_01",
                "hull_id": "heavy_tug",
                "physics_model": "expanse_v1",
                "position_m": [0.0, 0.0, 0.0],
                "velocity_mps": [0.0, 0.0, 0.0],
                "tether_max_n": 900.0,
                "faction": "alpha",
            },
            "contacts": [
                {
                    "id": "freight_pod_alpha",
                    "kind": "salvage",
                    "position_m": [480.0, 80.0, 0.0],
                    "velocity_mps": [0.0, 0.0, 0.0],
                    "mass_kg": 480.0,
                    "emission": 1.8,
                },
                {
                    "id": "ceres_north_collar",
                    "kind": "berth",
                    "position_m": [260.0, -280.0, 0.0],
                    "velocity_mps": [0.0, 0.0, 0.0],
                    "forward_world": [0.0, 1.0, 0.0],
                    "up_world": [0.0, 0.0, 1.0],
                    "emission": 1.6,
                },
                {
                    "id": "tycho_south_collar",
                    "kind": "berth",
                    "position_m": [-360.0, 210.0, 0.0],
                    "velocity_mps": [0.0, 0.0, 0.0],
                    "forward_world": [1.0, 0.0, 0.0],
                    "up_world": [0.0, 0.0, 1.0],
                    "emission": 2.0,
                },
            ],
            "berth": {
                "id": "tycho_south_collar",
                "position_m": [-360.0, 210.0, 0.0],
                "velocity_mps": [0.0, 0.0, 0.0],
                "forward_world": [1.0, 0.0, 0.0],
                "up_world": [0.0, 0.0, 1.0],
            },
            "contracts": [
                {
                    "id": "freight_ice_core_01",
                    "kind": "haul_salvage",
                    "title": "Haul Refined Ice Core Pod to Tycho South Collar",
                    "target_id": "freight_pod_alpha",
                    "dest_berth": "tycho_south_collar",
                    "customer": "Tycho Union Logistics",
                    "cargo_label": "Refined Ice Core (480 kg)",
                    "reward_credits": 950,
                    "deadline_s": 3600.0,
                }
            ],
            "objective": {
                "type": "sector_sandbox",
                "berth_id": "tycho_south_collar",
                "target_id": "freight_pod_alpha",
            },
            "briefing": "Accept the Tycho Union freight manifest, grapple adrift Freight Pod Alpha (480 kg), and deliver intact custody to Tycho South Collar before the 60-minute deadline.",
            "role_hint": "Helm + Winch · Accept manifest, grapple within 85 m, deliver to Tycho South Collar",
            "win_conditions": [
                "Accept freight contract and deliver Freight Pod Alpha to Tycho South Collar for 950 cr",
            ],
            "loss_conditions": [
                "Cargo pod or tug destroyed, or deadline expired",
            ],
        }

    # Default: combat_duel
    return {
        "scenario_id": sid,
        "title": "Belt Intercept · Raider Patrol Duel",
        "seed": 24,
        "enabled_seats": ["helm", "engineering", "ops", "command"],
        "ship": {
            "id": "vanguard_01",
            "hull_id": "corvette_escort",
            "loadout": "guided_missile_rack",
            "physics_model": "expanse_v1",
            "position_m": [0.0, 0.0, 0.0],
            "velocity_mps": [0.0, 0.0, 0.0],
        },
        "contacts": [
            {
                "id": "corsair_raider",
                "kind": "hostile",
                "hostile": True,
                "ai_profile": "raider_expanse",
                "position_m": [3200.0, 180.0, 0.0],
                "velocity_mps": [-18.0, 0.0, 0.0],
                "emission": 1.5,
                "subsystems": {"reactor": 1.0, "drive_a": 1.0, "drive_b": 1.0, "pd_turret": 1.0},
            },
            {
                "id": "safe_harbor_nav",
                "kind": "beacon",
                "position_m": [4200.0, -400.0, 0.0],
                "velocity_mps": [0.0, 0.0, 0.0],
                "emission": 1.1,
            },
        ],
        "objective": {
            "type": "encounter_survive_or_neutralize",
            "hostile_id": "corsair_raider",
            "safe_id": "safe_harbor_nav",
            "safe_radius_m": 50.0,
            "safe_speed_mps": 0.8,
            "dwell_ticks": 180,
        },
        "briefing": "Hostile Corsair Raider detected closing on your patrol lane. Neutralize the raider with railgun and missile fire, or break contact to Safe Harbor Nav.",
        "role_hint": "Helm + Ops + Tactical · Manage PDC intercept arcs, LIDAR lock, and spinal rail lead",
        "win_conditions": [
            "Neutralize Corsair Raider",
            "OR hold station within 50 m of Safe Harbor Nav for 3 s",
        ],
        "loss_conditions": [
            "Own ship mission-killed or out of propellant",
        ],
    }


@contextmanager
def _scoped_registry_env(registry: Any | None):
    if registry is None:
        yield
        return
    from .registry import resolve_content_dir

    prev_cdir = os.environ.get("SSV3_CONTENT_DIR")
    need_swap = bool(getattr(registry, "content_dir", None) and registry.content_dir != resolve_content_dir(None))
    if need_swap:
        os.environ["SSV3_CONTENT_DIR"] = str(registry.content_dir)
    try:
        yield
    finally:
        if need_swap:
            if prev_cdir is None:
                os.environ.pop("SSV3_CONTENT_DIR", None)
            else:
                os.environ["SSV3_CONTENT_DIR"] = prev_cdir


def evaluate_mission_design(
    scenario_input: dict[str, Any],
    *,
    registry: Any | None = None,
    run_10_tick_sim: bool = True,
    auto_deconflict: bool = False,
) -> dict[str, Any]:
    """Validate, lint, and dry-run a scenario manifest (enforcing all schema, 1:1 clearance & 15 KB wire gates)."""
    if not isinstance(scenario_input, dict):
        raise ValueError("scenario_manifest_must_be_object")
    with _scoped_registry_env(registry):
        return _evaluate_mission_design_impl(
            scenario_input,
            registry=registry,
            run_10_tick_sim=run_10_tick_sim,
            auto_deconflict=auto_deconflict,
        )


def _evaluate_mission_design_impl(
    scenario_input: dict[str, Any],
    *,
    registry: Any | None = None,
    run_10_tick_sim: bool = True,
    auto_deconflict: bool = False,
) -> dict[str, Any]:

    data = copy.deepcopy(scenario_input)
    sid = validate_identifier(data.get("scenario_id"), "scenario_id")
    data["scenario_id"] = sid
    data["title"] = _sanitize_text_no_underscores(str(data.get("title") or humanize_id(sid)))
    data["seed"] = int(data.get("seed", 42))

    # Normalize enabled_seats
    seats_in = data.get("enabled_seats")
    if not isinstance(seats_in, list) or not seats_in:
        seats_in = ["helm", "engineering", "ops", "command"]
    obj_in = data.get("objective") if isinstance(data.get("objective"), dict) else {}
    if obj_in.get("type") == "encounter_survive_or_neutralize" and "ops" not in seats_in:
        seats_in = list(seats_in) + ["ops"]
    data["enabled_seats"] = [str(s).lower() for s in seats_in if str(s).lower() in VALID_SEATS]

    # Auto-sync berth into contacts so authors never hit berth-missing-from-contacts by accident
    contacts = list(data.get("contacts") or [])
    berth = data.get("berth")
    if isinstance(berth, dict) and berth.get("id") and isinstance(berth.get("position_m"), list):
        bid = str(berth["id"]).strip()
        berth["id"] = bid
        existing_b = next((c for c in contacts if isinstance(c, dict) and c.get("id") == bid), None)
        if existing_b is None:
            b_contact: dict[str, Any] = {
                "id": bid,
                "kind": "berth",
                "position_m": [float(x) for x in berth["position_m"]],
                "velocity_mps": [float(x) for x in berth.get("velocity_mps", [0.0, 0.0, 0.0])],
                "forward_world": [float(x) for x in berth.get("forward_world", [-1.0, 0.0, 0.0])],
                "up_world": [float(x) for x in berth.get("up_world", [0.0, 0.0, 1.0])],
                "emission": 1.6,
            }
            contacts.insert(0, b_contact)
        else:
            existing_b["position_m"] = [float(x) for x in berth["position_m"]]
            if "velocity_mps" in berth:
                existing_b["velocity_mps"] = [float(x) for x in berth["velocity_mps"]]
    data["contacts"] = contacts

    if auto_deconflict:
        data = auto_resolve_spawn_overlaps(data)
        contacts = data["contacts"]

    # Ensure player-facing briefing / role_hint / win_conditions / loss_conditions are populated and underscore-clean
    data["briefing"] = _sanitize_text_no_underscores(
        str(data.get("briefing") or f"Execute {data['title']} according to mission parameters.")
    )
    data["role_hint"] = _sanitize_text_no_underscores(
        str(data.get("role_hint") or "Helm + Crew · Coordinate navigation, sensors, and ship systems")
    )
    raw_wins = data.get("win_conditions")
    if not isinstance(raw_wins, list) or not [w for w in raw_wins if str(w).strip()]:
        raw_wins = [f"Complete {humanize_id(str(obj_in.get('type') or 'mission'))} objective"]
    data["win_conditions"] = [_sanitize_text_no_underscores(str(w)) for w in raw_wins if str(w).strip()]

    raw_losses = data.get("loss_conditions")
    if not isinstance(raw_losses, list) or not [l for l in raw_losses if str(l).strip()]:
        raw_losses = ["Own ship mission-killed or out of propellant"]
    data["loss_conditions"] = [_sanitize_text_no_underscores(str(l)) for l in raw_losses if str(l).strip()]

    # 1. Canonical scenario schema check
    validate_manifest(data)

    # 2. Strict mission_brief check (matching tools/audit_scenarios.py)
    brief = build_mission_brief(data)
    if "_" in brief["title"] or any("_" in w for w in brief["win_conditions"]) or any("_" in l for l in brief["loss_conditions"]):
        raise ValueError("audit_violation:raw_underscore_token_in_mission_brief_text")

    # 3. Validate ship hull IDs & hull-to-scenario seat/hardpoint capabilities
    ships = data.get("ships") if isinstance(data.get("ships"), list) else [data["ship"]]
    for idx, scfg in enumerate(ships):
        hid = scfg.get("hull_id")
        if hid and hid != "lab_ship":
            if not is_valid_hull(str(hid)):
                raise ValueError(f"unknown_hull_on_ship[{idx}]:{hid}")
            hdoc = load_hull(str(hid))
            if idx > 0 and "enabled_seats" not in scfg:
                hull_seats = set(hdoc["enabled_seats"])
                if not set(data["enabled_seats"]) <= hull_seats:
                    scfg["enabled_seats"] = [s for s in data["enabled_seats"] if s in hull_seats] or ["helm"]
            per_ship_m = dict(data, enabled_seats=scfg.get("enabled_seats", data["enabled_seats"]))
            validate_scenario_capabilities(hdoc, per_ship_m)

    # 4. 1:1 Spatial Clearance & Gravity Body Collision Checks
    warnings: list[str] = []
    min_clearance_m: float | None = None

    for i in range(len(ships)):
        for j in range(i + 1, len(ships)):
            sa, sb = ships[i], ships[j]
            if oriented_box_overlap(sa["position_m"], sa.get("hull_id"), sb["position_m"], sb.get("hull_id")):
                raise ValueError(f"audit_violation:hull_spawn_overlap:{sa.get('id', i)}<->{sb.get('id', j)}")
            ra = max(_hull_half_extents(sa.get("hull_id")))
            rb = max(_hull_half_extents(sb.get("hull_id")))
            clr = _dist3(sa["position_m"], sb["position_m"]) - (ra + rb)
            min_clearance_m = clr if min_clearance_m is None else min(min_clearance_m, clr)

    for idx_s, s in enumerate(ships):
        sr = max(_hull_half_extents(s.get("hull_id")))
        sid_lbl = str(s.get("id", f"ship_{idx_s}"))
        for c in contacts:
            cid = str(c.get("id"))
            cr = resolve_contact_bounding_radius_m(cid, c)
            d = _dist3(s["position_m"], c["position_m"])
            clr = d - (sr + cr)
            min_clearance_m = clr if min_clearance_m is None else min(min_clearance_m, clr)
            if d < 10.0 and not bool(s.get("initial_docked", False)):
                raise ValueError(
                    f"audit_violation:ship_contact_coincident_spawn:{sid_lbl}<->{cid} (sep={d:.1f}m < 10.0m)"
                )
            if clr < 0.0 and c.get("kind") != "berth":
                warnings.append(
                    f"Close spawn standoff between '{sid_lbl}' and '{cid}' ({d:.1f} m center-to-center; click AUTO-FIX OVERLAPS if unintended)."
                )

    gravs = data.get("gravity_sources") or []
    for g in gravs:
        gid = str(g["id"])
        gpos = g["position_m"]
        gr = float(g.get("radius_m", 0.0))
        if gr <= 0.0:
            continue
        for ent in list(ships) + list(contacts):
            eid = str(ent.get("id", "ship"))
            d = _dist3(ent["position_m"], gpos)
            if d < gr * 1.02:
                raise ValueError(f"audit_violation:spawn_inside_gravity_body:{eid}_inside_{gid} ({d:.1f}m < {gr * 1.02:.1f}m)")
            if d < gr * 1.15:
                warnings.append(f"Entity '{eid}' spawns inside {gid}'s 1.15x low-altitude hazard shell ({d:.0f} m < {gr * 1.15:.0f} m).")

    # 5. Campaign duplicate dock_berth loophole & interactive hail timeout rules
    obj = data["objective"]
    if obj.get("type") == "campaign_mission" and str(obj.get("victory_mode", "any")).lower() == "any":
        vcs = obj.get("victory_conditions") or ()
        seen_berths: dict[str, int] = {}
        for vc in vcs:
            if vc.get("kind") == "dock_berth":
                bkey = str(vc.get("berth_id") or "")
                seen_berths[bkey] = seen_berths.get(bkey, 0) + 1
                if seen_berths[bkey] > 1:
                    raise ValueError(f"audit_violation:duplicate_dock_berth_rule:{bkey}")

    # 5b. Freight / Sector Contracts cross-reference & economic sanity check
    raw_contracts = data.get("contracts")
    validated_contracts: list[dict[str, Any]] = []
    if raw_contracts is not None:
        if not isinstance(raw_contracts, list):
            raise ValueError("audit_violation:contracts_must_be_list")
        contact_ids = {str(c.get("id")) for c in contacts if isinstance(c, dict) and c.get("id")}
        berth_ids = {str(c.get("id")) for c in contacts if isinstance(c, dict) and c.get("kind") == "berth" and c.get("id")}
        seen_cids: set[str] = set()
        for idx_c, raw_c in enumerate(raw_contracts):
            if not isinstance(raw_c, dict):
                raise ValueError(f"audit_violation:contract[{idx_c}]_must_be_object")
            cid = validate_identifier(raw_c.get("id"), f"contracts[{idx_c}].id")
            if cid in seen_cids:
                raise ValueError(f"audit_violation:duplicate_contract_id:{cid}")
            seen_cids.add(cid)
            ckind = str(raw_c.get("kind") or "").strip().lower()
            if ckind not in VALID_CONTRACT_KINDS:
                raise ValueError(f"audit_violation:invalid_contract_kind:{cid}:{ckind}")
            ctitle = _sanitize_text_no_underscores(str(raw_c.get("title") or humanize_id(cid))).strip()
            if not ctitle:
                raise ValueError(f"audit_violation:empty_contract_title:{cid}")
            reward_raw = raw_c.get("reward_credits", 500)
            if type(reward_raw) not in (int, float) or not math.isfinite(float(reward_raw)):
                raise ValueError(f"audit_violation:invalid_contract_reward:{cid}")
            reward_int = int(round(float(reward_raw)))
            if reward_int <= 0 or reward_int > 1_000_000:
                raise ValueError(f"audit_violation:contract_reward_out_of_bounds:{cid}:{reward_int}")
            deadline_raw = raw_c.get("deadline_s", 3600.0)
            if type(deadline_raw) not in (int, float) or not math.isfinite(float(deadline_raw)):
                raise ValueError(f"audit_violation:invalid_contract_deadline:{cid}")
            deadline_f = round(float(deadline_raw), 2)
            if deadline_f <= 0.0 or deadline_f > 2_592_000.0:
                raise ValueError(f"audit_violation:contract_deadline_out_of_bounds:{cid}:{deadline_f}")

            norm_c: dict[str, Any] = {
                "id": cid,
                "kind": ckind,
                "title": ctitle,
                "reward_credits": reward_int,
                "deadline_s": deadline_f,
            }
            dest_berth = str(raw_c.get("dest_berth") or "").strip()
            if ckind in ("haul_salvage", "gravity_salvage", "contested_delivery", "stealth_blockade", "convoy_resupply", "distress_escort", "distress_rescue"):
                if not dest_berth or dest_berth not in berth_ids:
                    raise ValueError(f"audit_violation:contract_missing_dest_berth:{cid}:{dest_berth}")
                norm_c["dest_berth"] = dest_berth
            elif dest_berth:
                if dest_berth not in berth_ids:
                    raise ValueError(f"audit_violation:contract_missing_dest_berth:{cid}:{dest_berth}")
                norm_c["dest_berth"] = dest_berth

            target_id = str(raw_c.get("target_id") or "").strip()
            if ckind in ("haul_salvage", "gravity_salvage"):
                if not target_id or target_id not in contact_ids:
                    raise ValueError(f"audit_violation:contract_missing_target_id:{cid}:{target_id}")
                norm_c["target_id"] = target_id
            elif target_id:
                if target_id not in contact_ids:
                    raise ValueError(f"audit_violation:contract_missing_target_id:{cid}:{target_id}")
                norm_c["target_id"] = target_id

            hostile_id = str(raw_c.get("hostile_id") or "").strip()
            if ckind in ("bounty_duel", "distress_escort", "distress_rescue"):
                if not hostile_id or hostile_id not in contact_ids:
                    raise ValueError(f"audit_violation:contract_missing_hostile_id:{cid}:{hostile_id}")
                norm_c["hostile_id"] = hostile_id
            elif hostile_id:
                if hostile_id not in contact_ids:
                    raise ValueError(f"audit_violation:contract_missing_hostile_id:{cid}:{hostile_id}")
                norm_c["hostile_id"] = hostile_id

            if raw_c.get("customer"):
                norm_c["customer"] = _sanitize_text_no_underscores(str(raw_c["customer"]))[:80]
            if raw_c.get("cargo_label"):
                norm_c["cargo_label"] = _sanitize_text_no_underscores(str(raw_c["cargo_label"]))[:100]
            if raw_c.get("commodity_id"):
                norm_c["commodity_id"] = validate_identifier(raw_c["commodity_id"], f"contracts[{idx_c}].commodity_id")
            if raw_c.get("quantity_kg") is not None:
                qty_f = float(raw_c["quantity_kg"])
                if not math.isfinite(qty_f) or qty_f <= 0.0 or qty_f > 500_000.0:
                    raise ValueError(f"audit_violation:contract_quantity_out_of_bounds:{cid}:{qty_f}")
                norm_c["quantity_kg"] = round(qty_f, 2)
            validated_contracts.append(norm_c)
        data["contracts"] = validated_contracts

    narr = data.get("narrative")
    if isinstance(narr, dict):
        from .story_linter import evaluate_narrative_design

        narr_ev = evaluate_narrative_design(narr, scenario_context=data, registry=registry)
        data["narrative"] = narr_ev["resolved"]
        warnings.extend(narr_ev["warnings"])

    # 6. Deterministic 10-tick in-memory Simulation dry-run & 15,000 B Wire budget check
    raw_bytes = 0
    boot_status = "SKIPPED"
    if run_10_tick_sim:
        from ..simulation import Simulation

        sim = Simulation(sid, seed=0, manifest_data=data)
        for _ in range(10):
            sim.step()
        if sim.finished:
            raise ValueError(f"audit_violation:instant_finish_within_10_ticks:{sim.outcome}")
        sn = sim.snapshot_for(sim.primary_ship_id)
        raw_bytes = len(json.dumps(sn, separators=(",", ":")).encode("utf-8"))
        if raw_bytes > MAX_RAW_SINGLE_SHIP_BYTES:
            raise ValueError(f"audit_violation:wire_budget_exceeded:{raw_bytes}B>{MAX_RAW_SINGLE_SHIP_BYTES}B")
        ms = sn.get("mission_status") or sim.mission_status_for(sim.primary_ship_id)
        if not isinstance(ms, dict) or not ms.get("step") or not ms.get("sit"):
            raise ValueError("audit_violation:missing_live_mission_status")
        boot_status = "IN_PROGRESS · 10-TICK OK"
        if raw_bytes > int(MAX_RAW_SINGLE_SHIP_BYTES * 0.90):
            warnings.append(f"Snapshot size ({raw_bytes} B) is above 90% of the 15,000 B single-ship budget.")

    # Compute arena span across all entities
    all_pts = [ent["position_m"] for ent in list(ships) + list(contacts) + list(gravs) if isinstance(ent.get("position_m"), list)]
    max_span_m = 0.0
    for i in range(len(all_pts)):
        for j in range(i + 1, len(all_pts)):
            max_span_m = max(max_span_m, _dist3(all_pts[i], all_pts[j]))

    metrics = {
        "ship_count": len(ships),
        "contact_count": len(contacts),
        "gravity_source_count": len(gravs),
        "contract_count": len(validated_contracts),
        "objective_type": str(obj.get("type")),
        "raw_snapshot_bytes": raw_bytes,
        "wire_budget_max_bytes": MAX_RAW_SINGLE_SHIP_BYTES,
        "wire_budget_pct": round((raw_bytes / MAX_RAW_SINGLE_SHIP_BYTES) * 100.0, 1) if raw_bytes > 0 else 0.0,
        "boot_status": boot_status,
        "min_spawn_clearance_m": round(min_clearance_m, 1) if min_clearance_m is not None else 0.0,
        "arena_span_km": round(max_span_m / 1000.0, 2),
        "mission_brief": brief,
    }
    return {
        "valid": True,
        "resolved": data,
        "metrics": metrics,
        "warnings": warnings,
    }


__all__ = [
    "MAX_RAW_SINGLE_SHIP_BYTES",
    "MIN_INTERACTIVE_HAIL_TICKS",
    "VALID_AI_PROFILES",
    "VALID_CONTRACT_KINDS",
    "VALID_OBJECTIVES",
    "auto_resolve_spawn_overlaps",
    "build_preset_mission",
    "compute_circular_orbit_state",
    "evaluate_mission_design",
    "oriented_box_overlap",
]
