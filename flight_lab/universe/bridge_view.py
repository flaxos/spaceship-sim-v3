"""Server-subtracted binary64 -> float32-safe 3D bridge & tactical projection (PU-14).

Pure read-only projection attached to scoped ship snapshots so the native Godot 3D
FlightView cockpit and 3D CIC Tactical scene fly the real Persistent Universe ship
without float32 jitter, without mutating authority, and with strict A21 Fog-of-War.
"""
from __future__ import annotations

import math
from typing import Any

from ..motion import (
    ZERO,
    angle_between_vectors,
    attitude_euler_deg,
    dot,
    norm,
    normalize,
    quat_angle,
    rotate,
    scale,
    sub,
)
from .auth import AuthService
from .ephemeris import CelestialCatalogue, StationSpec
from .runtime import UniverseRuntime
from .scheduler import HybridPropagationScheduler, HybridShipNode

MAX_LOCAL_STATIONS = 6
MAX_NEARBY_SHIPS = 8
MAX_NEARBY_SHIP_RANGE_M = 100_000.0
LOCAL_REF_SPEED_THRESHOLD_M = 50_000.0


def _r3(v: tuple[float, float, float], ndigits: int = 3) -> list[float]:
    return [round(float(v[0]), ndigits), round(float(v[1]), ndigits), round(float(v[2]), ndigits)]


def _choose_reference_station(
    node: HybridShipNode,
    catalogue: CelestialCatalogue,
    now_ns: int,
    active_plan: Any | None,
    *,
    selected_target_id: str | None = None,
    selected_berth_id: str | None = None,
) -> tuple[StationSpec | None, str | None, list[tuple[float, StationSpec, Any]]]:
    """Select the primary local reference station + nearest public stations on primary_body_id."""
    candidates: list[tuple[float, StationSpec, Any]] = []
    for sid in sorted(catalogue.stations.keys()):
        st = catalogue.stations[sid]
        if not st.public_visible or st.parent_body_id != node.primary_body_id:
            continue
        sv = catalogue.station_state_bci(sid, now_ns)
        dist = norm(sub(sv.position_m, node.position_m))
        candidates.append((dist, st, sv))
    candidates.sort(key=lambda item: (item[0], item[1].station_id))

    if not candidates:
        return None, None, []

    if selected_target_id and selected_target_id in catalogue.stations:
        st_sel = catalogue.stations[selected_target_id]
        if st_sel.public_visible and st_sel.parent_body_id == node.primary_body_id:
            if selected_berth_id and any(p.berth_id == selected_berth_id for p in st_sel.ports):
                return st_sel, selected_berth_id, candidates
            best_b = st_sel.ports[0].berth_id if st_sel.ports else "berth_alpha"
            best_d = math.inf
            for p in st_sel.ports:
                ps = catalogue.port_state_bci(st_sel.station_id, p.berth_id, now_ns)
                d = norm(sub(ps.position_m, node.position_m))
                if d < best_d:
                    best_d = d
                    best_b = p.berth_id
            return st_sel, best_b, candidates

    if node.docked_station_id and node.docked_station_id in catalogue.stations:
        st_dock = catalogue.stations[node.docked_station_id]
        if st_dock.parent_body_id == node.primary_body_id:
            berth = node.docked_berth_id or (st_dock.ports[0].berth_id if st_dock.ports else "berth_alpha")
            return st_dock, berth, candidates

    if active_plan is not None:
        dest_sid = getattr(getattr(active_plan, "candidate", None), "dest_station_id", None)
        dest_bid = getattr(getattr(active_plan, "candidate", None), "dest_berth_id", None)
        if dest_sid and dest_sid in catalogue.stations:
            st_dest = catalogue.stations[dest_sid]
            if st_dest.parent_body_id == node.primary_body_id:
                berth = dest_bid or (st_dest.ports[0].berth_id if st_dest.ports else "berth_alpha")
                return st_dest, berth, candidates

    nearest_st = candidates[0][1]
    best_berth = nearest_st.ports[0].berth_id if nearest_st.ports else "berth_alpha"
    best_b_dist = math.inf
    for p in nearest_st.ports:
        ps = catalogue.port_state_bci(nearest_st.station_id, p.berth_id, now_ns)
        d = norm(sub(ps.position_m, node.position_m))
        if d < best_b_dist:
            best_b_dist = d
            best_berth = p.berth_id
    return nearest_st, best_berth, candidates


def evaluate_port_corridor(
    node: HybridShipNode,
    catalogue: CelestialCatalogue,
    station_id: str,
    berth_id: str,
    now_ns: int,
) -> tuple[dict[str, Any], Any, Any]:
    """Compute exact server-authoritative docking corridor metrics matching scheduler.dock_ship()."""
    st = catalogue.stations[station_id]
    port = next((p for p in st.ports if p.berth_id == berth_id), st.ports[0])
    ps = catalogue.port_state_bci(station_id, port.berth_id, now_ns)
    st_sv = catalogue.station_state_bci(station_id, now_ns)

    rel_ship_from_port = sub(node.position_m, ps.position_m)
    dist = norm(rel_ship_from_port)
    rel_v_ship_from_port = sub(node.velocity_mps, ps.velocity_mps)
    vrel = norm(rel_v_ship_from_port)

    port_fwd = rotate(ps.q_wxyz, (1.0, 0.0, 0.0))
    port_up = rotate(ps.q_wxyz, (0.0, 0.0, 1.0))
    ship_fwd = rotate(node.q_wxyz, (1.0, 0.0, 0.0))
    ship_up = rotate(node.q_wxyz, (0.0, 0.0, 1.0))

    axial_m = dot(rel_ship_from_port, port_fwd)
    lateral_vec = sub(rel_ship_from_port, scale(port_fwd, axial_m))
    lateral_m = norm(lateral_vec)
    max_lat_m = max(3.0, 0.35 * max(0.0, axial_m) + 2.0)

    closing_mps = -dot(rel_ship_from_port, rel_v_ship_from_port) / dist if dist > 1e-6 else 0.0
    lat_vel_vec = sub(rel_v_ship_from_port, scale(port_fwd, dot(rel_v_ship_from_port, port_fwd)))
    lateral_mps = norm(lat_vel_vec)

    fwd_angle_deg = math.degrees(angle_between_vectors(ship_fwd, port_fwd))
    roll_angle_deg = math.degrees(angle_between_vectors(ship_up, port_up))
    att_angle_deg = math.degrees(quat_angle(node.q_wxyz, ps.q_wxyz))

    corridor_ok = (
        node.fidelity != "DOCKED"
        and node.fidelity != "DESTROYED"
        and dist <= port.capture_radius_m
        and vrel <= port.max_rel_speed_mps
        and axial_m >= -2.0
        and lateral_m <= max_lat_m
        and fwd_angle_deg <= 12.0
        and roll_angle_deg <= 18.0
        and att_angle_deg <= 20.0
    )

    metrics = {
        "range_m": round(dist, 3),
        "axial_m": round(abs(axial_m), 3),
        "signed_axial_m": round(axial_m, 3),
        "lateral_m": round(lateral_m, 3),
        "max_lateral_m": round(max_lat_m, 3),
        "closing_mps": round(closing_mps, 4),
        "lateral_mps": round(lateral_mps, 4),
        "rel_speed_mps": round(vrel, 4),
        "angle_deg": round(fwd_angle_deg, 2),
        "roll_deg": round(roll_angle_deg, 2),
        "attitude_err_deg": round(att_angle_deg, 2),
        "capture_radius_m": round(float(port.capture_radius_m), 2),
        "max_rel_speed_mps": round(float(port.max_rel_speed_mps), 3),
        "corridor_ok": bool(corridor_ok),
    }
    return metrics, ps, st_sv


def build_bridge_view(
    *,
    account_id: str,
    ship_id: str,
    runtime: UniverseRuntime,
    auth: AuthService,
    catalogue: CelestialCatalogue,
    scheduler: HybridPropagationScheduler,
    active_plan: Any | None = None,
) -> dict[str, Any] | None:
    """Build a compact, server-subtracted LOCAL:<ship_id> 3D bridge projection.

    Guarantees:
      - All coordinates are subtracted in binary64 Python against the own ship's exact BCI pose.
      - Zero unauthorized ships are ever included (strict A21 Fog-of-War via auth.can_view_ship).
      - Pure read-only: never mutates runtime, scheduler, or store state.
    """
    if not auth.can_view_ship(account_id, ship_id):
        return None
    node = scheduler.nodes.get(str(ship_id))
    rec = runtime.registry.get(str(ship_id))
    if node is None or rec is None:
        return None

    now_ns = int(node.epoch_ns)
    body = catalogue.bodies.get(node.primary_body_id)
    ship_pos = tuple(node.position_m)
    ship_vel = tuple(node.velocity_mps)
    ship_q = tuple(node.q_wxyz)
    actor = rec.actor

    primary_body_dict: dict[str, Any] | None = None
    altitude_m = 0.0
    if body is not None:
        r_body_rel = (-ship_pos[0], -ship_pos[1], -ship_pos[2])
        r_norm = norm(ship_pos)
        altitude_m = max(0.0, r_norm - float(body.radius_m))
        primary_body_dict = {
            "body_id": body.body_id,
            "name": body.name,
            "radius_m": round(float(body.radius_m), 2),
            "mu": float(body.gm_m3_s2),
            "rel_position_m": _r3(r_body_rel, 2),
            "distance_m": round(r_norm, 2),
        }

    raw_sel_tid = getattr(actor, "pu_selected_target_id", None) if actor is not None else None
    raw_sel_bid = getattr(actor, "pu_selected_berth_id", None) if actor is not None else None
    valid_sel_tid: str | None = None
    sel_ship_node: HybridShipNode | None = None
    if raw_sel_tid:
        if raw_sel_tid in catalogue.stations:
            st_chk = catalogue.stations[raw_sel_tid]
            if st_chk.public_visible and st_chk.parent_body_id == node.primary_body_id:
                valid_sel_tid = str(raw_sel_tid)
        elif raw_sel_tid in scheduler.nodes and raw_sel_tid != ship_id and auth.can_view_ship(account_id, raw_sel_tid):
            o_chk = scheduler.nodes[raw_sel_tid]
            if o_chk.fidelity != "DESTROYED" and o_chk.primary_body_id == node.primary_body_id:
                valid_sel_tid = str(raw_sel_tid)
                sel_ship_node = o_chk

    ref_st, ref_berth_id, local_candidates = _choose_reference_station(
        node, catalogue, now_ns, active_plan,
        selected_target_id=valid_sel_tid, selected_berth_id=raw_sel_bid,
    )
    ref_station_dict: dict[str, Any] | None = None
    ref_vel_for_hud = ZERO
    ref_rel_pos = ZERO
    ref_target_id = body.body_id if body is not None else "ceres"
    dock_metrics: dict[str, Any] = {}

    if ref_st is not None and ref_berth_id is not None:
        dock_metrics, ps, st_sv = evaluate_port_corridor(node, catalogue, ref_st.station_id, ref_berth_id, now_ns)
        st_rel_pos = sub(st_sv.position_m, ship_pos)
        st_rel_vel = sub(st_sv.velocity_mps, ship_vel)
        berth_rel_pos = sub(ps.position_m, ship_pos)
        berth_rel_vel = sub(ps.velocity_mps, ship_vel)
        port_outward = normalize(sub(ps.position_m, st_sv.position_m), fallback=rotate(ps.q_wxyz, (1.0, 0.0, 0.0)))
        port_up = rotate(ps.q_wxyz, (0.0, 0.0, 1.0))
        st_range_m = norm(st_rel_pos)
        ref_rel_pos = berth_rel_pos
        ref_target_id = ref_st.station_id
        if st_range_m <= LOCAL_REF_SPEED_THRESHOLD_M or node.fidelity == "DOCKED":
            ref_vel_for_hud = ps.velocity_mps
        ref_station_dict = {
            "station_id": ref_st.station_id,
            "name": ref_st.name,
            "berth_id": ref_berth_id,
            "range_m": round(st_range_m, 2),
            "station_rel_position_m": _r3(st_rel_pos, 3),
            "station_rel_velocity_mps": _r3(st_rel_vel, 4),
            "berth_rel_position_m": _r3(berth_rel_pos, 3),
            "berth_rel_velocity_mps": _r3(berth_rel_vel, 4),
            "berth_forward_world": _r3(port_outward, 5),
            "berth_up_world": _r3(port_up, 5),
            "dock_state": "HARD_LATCH" if node.fidelity == "DOCKED" else ("CORRIDOR" if dock_metrics.get("corridor_ok") else "FREE"),
            "dock_metrics": dock_metrics,
        }

    local_stations: list[dict[str, Any]] = []
    for dist_m, st, sv in local_candidates[:MAX_LOCAL_STATIONS]:
        rel_p = sub(sv.position_m, ship_pos)
        rel_v = sub(sv.velocity_mps, ship_vel)
        st_fwd = rotate(sv.q_wxyz, (1.0, 0.0, 0.0))
        st_up = rotate(sv.q_wxyz, (0.0, 0.0, 1.0))
        local_stations.append({
            "station_id": st.station_id,
            "name": st.name,
            "berth_id": st.ports[0].berth_id if st.ports else "berth_alpha",
            "range_m": round(dist_m, 2),
            "rel_position_m": _r3(rel_p, 2),
            "rel_velocity_mps": _r3(rel_v, 3),
            "forward_world": _r3(st_fwd, 4),
            "up_world": _r3(st_up, 4),
        })

    # Strict A21 Fog-of-War: ONLY include other ships explicitly visible to `account_id`!
    nearby_ships: list[dict[str, Any]] = []
    visible_candidates: list[tuple[float, str, HybridShipNode]] = []
    grants_map = runtime.grants
    entities_map = runtime.registry._records
    own_body = node.primary_body_id
    for other_sid, other_node in scheduler.nodes.items():
        if other_sid == ship_id or other_node.fidelity == "DESTROYED" or other_node.primary_body_id != own_body:
            continue
        o_rec = entities_map.get(other_sid)
        if o_rec is None or o_rec.kind != "SHIP":
            continue
        if o_rec.owner_account_id != account_id and not grants_map.get(other_sid, {}).get(account_id):
            continue
        if not auth.can_view_ship(account_id, other_sid):
            continue
        d_m = norm(sub(other_node.position_m, ship_pos))
        if d_m <= MAX_NEARBY_SHIP_RANGE_M:
            visible_candidates.append((d_m, other_sid, other_node))
    visible_candidates.sort(key=lambda item: (item[0], item[1]))
    for d_m, other_sid, other_node in visible_candidates[:MAX_NEARBY_SHIPS]:
        o_rec = runtime.registry.get(other_sid)
        o_hull = getattr(getattr(o_rec, "actor", None), "systems", None)
        hull_id = str(getattr(o_hull, "hull_id", "lab_courier")) if o_hull is not None else "lab_courier"
        rel_p = sub(other_node.position_m, ship_pos)
        rel_v = sub(other_node.velocity_mps, ship_vel)
        o_fwd = rotate(other_node.q_wxyz, (1.0, 0.0, 0.0))
        o_up = rotate(other_node.q_wxyz, (0.0, 0.0, 1.0))
        nearby_ships.append({
            "ship_id": other_sid,
            "hull_id": hull_id,
            "fidelity": other_node.fidelity,
            "range_m": round(d_m, 2),
            "rel_position_m": _r3(rel_p, 2),
            "rel_velocity_mps": _r3(rel_v, 3),
            "forward_world": _r3(o_fwd, 4),
            "up_world": _r3(o_up, 4),
        })

    hdg_deg, pit_deg, rol_deg = attitude_euler_deg(ship_q)
    if sel_ship_node is not None:
        ref_rel_pos = sub(sel_ship_node.position_m, ship_pos)
        ref_target_id = str(sel_ship_node.ship_id)
        if norm(ref_rel_pos) <= LOCAL_REF_SPEED_THRESHOLD_M:
            ref_vel_for_hud = sel_ship_node.velocity_mps
    rel_vel_hud = sub(ship_vel, ref_vel_for_hud)
    speed_mps = norm(rel_vel_hud)
    orbital_speed_mps = norm(ship_vel)
    has_local_ref = sel_ship_node is not None or ref_station_dict is not None
    range_m = norm(ref_rel_pos) if has_local_ref else (norm(ship_pos) if body is not None else 0.0)
    closing_mps = (dot(ref_rel_pos, rel_vel_hud) / range_m) if (has_local_ref and range_m > 1e-6) else 0.0

    f_max = node.profile.max_available_thrust_n(
        available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
        mass_kg=node.engineering.total_mass_kg,
        thermal_derate=node.engineering.thermal_derate(),
    )
    a_max = max(0.01, f_max / max(1.0, node.engineering.total_mass_kg))
    delivered = float(getattr(actor, "delivered", 0.0)) if actor is not None else 0.0
    if node.fidelity == "POWERED" and delivered <= 0.0 and active_plan is not None:
        delivered = 0.75
    delivered_n = delivered * f_max
    accel_g = delivered_n / max(1.0, node.engineering.total_mass_kg) / 9.80665
    rcs_n = list(getattr(actor, "rcs_force", (0.0, 0.0, 0.0))) if actor is not None else [0.0, 0.0, 0.0]

    ship_fwd = rotate(ship_q, (1.0, 0.0, 0.0))
    retro_locked = False
    if speed_mps > 0.25:
        v_hat = normalize(rel_vel_hud, fallback=(1.0, 0.0, 0.0))
        retro_locked = dot(ship_fwd, (-v_hat[0], -v_hat[1], -v_hat[2])) >= math.cos(math.radians(8.0))
    brake_time_s = speed_mps / a_max if speed_mps > 0.05 else 0.0
    stop_dist_m = 0.5 * speed_mps * brake_time_s

    assist_obj = getattr(actor, "assist", None) if actor is not None else None
    assist_mode_str = str(getattr(assist_obj, "mode", "MANUAL")) if assist_obj is not None else "MANUAL"
    assist_phase_str = str(getattr(assist_obj, "phase", "IDLE")) if assist_obj is not None else "IDLE"
    assist_tid = getattr(assist_obj, "target_id", None) if assist_obj is not None else None
    if assist_tid and assist_tid in scheduler.nodes and not auth.can_view_ship(account_id, str(assist_tid)):
        assist_tid = None

    return {
        "origin_frame_id": node.frame_id,
        "frame_revision": int(rec.frame_revision),
        "primary_body": primary_body_dict,
        "reference_station": ref_station_dict,
        "local_stations": local_stations,
        "nearby_ships": nearby_ships,
        "selected_target_id": valid_sel_tid,
        "local_assist": {
            "mode": assist_mode_str,
            "phase": assist_phase_str,
            "target_id": assist_tid,
            "berth_id": getattr(actor, "pu_assist_berth_id", None) if actor is not None else None,
            "active": assist_mode_str != "MANUAL",
        },
        "telemetry": {
            "heading_deg": round(hdg_deg, 2),
            "pitch_deg": round(pit_deg, 2),
            "roll_deg": round(rol_deg, 2),
            "speed_mps": round(speed_mps, 3),
            "orbital_speed_mps": round(orbital_speed_mps, 3),
            "range_m": round(range_m, 2),
            "closing_mps": round(closing_mps, 3),
            "altitude_m": round(altitude_m, 2),
            "accel_g": round(accel_g, 4),
            "delivered_n": round(delivered_n, 1),
            "max_accel_mps2": round(a_max, 4),
            "rcs_delivered_n": [round(float(c), 2) for c in rcs_n[:3]],
            "main_fuel_cap_kg": round(float(node.engineering.main_fuel_cap_kg), 2),
            "rcs_fuel_cap_kg": round(float(node.engineering.rcs_fuel_cap_kg), 2),
            "o2_kg": round(float(node.engineering.o2_kg), 2),
            "o2_cap_kg": round(float(node.engineering.o2_cap_kg), 2),
            "hull_integrity": round(float(node.engineering.hull_integrity), 4),
            "target_id": ref_target_id,
            "nav_guidance": {
                "target_id": ref_target_id,
                "range_m": round(range_m, 2),
                "rel_speed_mps": round(speed_mps, 3),
                "closing_mps": round(closing_mps, 3),
                "stop_distance_m": round(stop_dist_m, 2),
                "brake_time_s": round(brake_time_s, 2),
                "retro_locked": bool(retro_locked),
            },
        },
    }
