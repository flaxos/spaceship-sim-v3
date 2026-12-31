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
    add,
    angle_between_vectors,
    attitude_euler_deg,
    clamp,
    dot,
    norm,
    normalize,
    quat_angle,
    rotate,
    scale,
    sub,
)
from .auth import AuthService
from .clock import NS_PER_SECOND
from .crew_envelope import AUTONOMY_SLEW_RATE_RAD_S, G0_MPS2
from .ephemeris import CelestialCatalogue, StationSpec
from .runtime import UniverseRuntime
from .scheduler import HybridPropagationScheduler, HybridShipNode

MAX_LOCAL_STATIONS = 6
MAX_NEARBY_SHIPS = 8
MAX_NEARBY_SHIP_RANGE_M = 100_000.0
LOCAL_REF_SPEED_THRESHOLD_M = 50_000.0
ROTATING_BERTH_FRAME_RANGE_M = 40.0
NAV_GUIDANCE_MIN_SPEED_MPS = 0.25
RETRO_LOCK_TOL_DEG = 8.0


def resolve_reference_velocity_frame(
    *,
    ship_pos: tuple[float, float, float],
    docked: bool = False,
    target_kind: str | None = None,
    target_pos: tuple[float, float, float] | None = None,
    target_vel: tuple[float, float, float] | None = None,
    station_pos: tuple[float, float, float] | None = None,
    station_vel: tuple[float, float, float] | None = None,
    berth_pos: tuple[float, float, float] | None = None,
    berth_vel: tuple[float, float, float] | None = None,
) -> tuple[str, tuple[float, float, float], tuple[float, float, float]]:
    """Single source of truth for HUD & local-assist velocity reference frames (F3.1).

    Returns `(velocity_frame, ref_vel_for_hud, true_target_vel)`:
      - `TARGET_SHIP`: selected ship within 50 km (`ref_vel = target_vel`).
      - `ROTATING_BERTH`: docked or within 40 m collar zone of the port (`ref_vel = berth_vel`).
      - `STATION_ORBIT`: station-center within 50 km outside collar zone (`ref_vel = station_vel`).
      - `BODY_ORBIT`: beyond 50 km (or no local reference) -> `ref_vel = ZERO` (`BCI:<body_id>`),
        while `true_target_vel` still carries the target's true inertial velocity for accurate closing rate!
    """
    if target_kind == "ship" and target_pos is not None and target_vel is not None:
        dist_m = norm(sub(target_pos, ship_pos))
        if dist_m <= LOCAL_REF_SPEED_THRESHOLD_M:
            return "TARGET_SHIP", tuple(target_vel), tuple(target_vel)
        return "BODY_ORBIT", ZERO, tuple(target_vel)

    if target_kind == "station" and station_pos is not None and station_vel is not None:
        st_dist_m = norm(sub(station_pos, ship_pos))
        b_pos = berth_pos if berth_pos is not None else station_pos
        b_vel = berth_vel if berth_vel is not None else station_vel
        berth_dist_m = norm(sub(b_pos, ship_pos))
        if docked or berth_dist_m <= ROTATING_BERTH_FRAME_RANGE_M:
            return "ROTATING_BERTH", tuple(b_vel), tuple(b_vel)
        if st_dist_m <= LOCAL_REF_SPEED_THRESHOLD_M:
            return "STATION_ORBIT", tuple(station_vel), tuple(station_vel)
        return "BODY_ORBIT", ZERO, tuple(station_vel)

    return "BODY_ORBIT", ZERO, ZERO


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
    combat: Any | None = None,
    trade: Any | None = None,
    comms: Any | None = None,
    mining: Any | None = None,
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
    sel_wreck_pos: tuple[float, float, float] | None = None
    sel_wreck_vel: tuple[float, float, float] | None = None
    mining_eng = mining if mining is not None else getattr(runtime, "_mining_engine", None)
    if raw_sel_tid:
        if raw_sel_tid in catalogue.stations:
            st_chk = catalogue.stations[raw_sel_tid]
            if st_chk.public_visible and st_chk.parent_body_id == node.primary_body_id:
                valid_sel_tid = str(raw_sel_tid)
        elif raw_sel_tid in scheduler.nodes and raw_sel_tid != ship_id:
            o_chk = scheduler.nodes[raw_sel_tid]
            can_see_sel = auth.can_view_ship(account_id, raw_sel_tid)
            if not can_see_sel and combat is not None:
                can_see_sel, _ = combat.is_sensor_detected_by(ship_id, raw_sel_tid, now_ns)
            if can_see_sel and o_chk.fidelity != "DESTROYED" and o_chk.primary_body_id == node.primary_body_id:
                valid_sel_tid = str(raw_sel_tid)
                sel_ship_node = o_chk
        else:
            w_chk = runtime.registry.get(str(raw_sel_tid))
            if w_chk is not None and w_chk.kind == "WRECK":
                w_body = str(w_chk.manifest.get("primary_body_id") or w_chk.frame_id.replace("BCI:", ""))
                if w_body == node.primary_body_id:
                    w_p = tuple(float(c) for c in w_chk.manifest.get("position_m", [0.0, 0.0, 0.0]))
                    w_v = tuple(float(c) for c in w_chk.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))
                    if norm(sub(w_p, ship_pos)) <= 50_000.0:
                        valid_sel_tid = str(raw_sel_tid)
                        sel_wreck_pos = w_p
                        sel_wreck_vel = w_v
            elif mining_eng is not None and hasattr(mining_eng, "get_deposit_state_bci"):
                dep_st = mining_eng.get_deposit_state_bci(str(raw_sel_tid), now_ns)
                if dep_st is not None:
                    dep_obj, d_p, d_v = dep_st
                    if dep_obj.parent_body_id == node.primary_body_id and norm(sub(d_p, ship_pos)) <= 100_000.0:
                        valid_sel_tid = str(raw_sel_tid)
                        sel_wreck_pos = d_p
                        sel_wreck_vel = d_v

    ref_st, ref_berth_id, local_candidates = _choose_reference_station(
        node, catalogue, now_ns, active_plan,
        selected_target_id=valid_sel_tid, selected_berth_id=raw_sel_bid,
    )
    ref_station_dict: dict[str, Any] | None = None
    ref_vel_for_hud = ZERO
    target_vel_true = ZERO
    velocity_frame = "BODY_ORBIT"
    ref_rel_pos = ZERO
    ref_target_id = body.body_id if body is not None else "ceres"
    dock_metrics: dict[str, Any] = {}
    ref_st_pos: tuple[float, float, float] | None = None
    ref_st_vel: tuple[float, float, float] | None = None
    ref_berth_pos: tuple[float, float, float] | None = None
    ref_berth_vel: tuple[float, float, float] | None = None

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
        ref_st_pos = st_sv.position_m
        ref_st_vel = st_sv.velocity_mps
        ref_berth_pos = ps.position_m
        ref_berth_vel = ps.velocity_mps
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
        if trade is not None and hasattr(trade, "station_industry_status"):
            from .sol_hubs import build_hub_visual_profile
            ref_station_dict["hub_visual"] = build_hub_visual_profile(
                trade, ref_st.station_id, world=getattr(trade, "_world_ref", None)
            )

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
    def _segment_occluded_by_sphere(
        a: tuple[float, float, float],
        b: tuple[float, float, float],
        center: tuple[float, float, float],
        radius_m: float,
    ) -> bool:
        ab = sub(b, a)
        ab2 = dot(ab, ab)
        if ab2 <= 1e-6 or radius_m <= 0.0:
            return False
        t_param = dot(sub(center, a), ab) / ab2
        if t_param <= 0.02 or t_param >= 0.98:
            return False
        closest = add(a, scale(ab, t_param))
        return norm(sub(closest, center)) < radius_m

    station_occluders: list[tuple[str, tuple[float, float, float], float]] = []
    for _dist_m, st_occ, sv_occ in local_candidates[:MAX_LOCAL_STATIONS]:
        max_arm = max((norm(p.offset_m) for p in st_occ.ports), default=80.0)
        occ_r = max(45.0, min(95.0, max_arm * 0.72))
        station_occluders.append((st_occ.station_id, sv_occ.position_m, occ_r))

    nearby_ships: list[dict[str, Any]] = []
    umbilical_partner: dict[str, Any] | None = None
    visible_candidates: list[tuple[float, str, HybridShipNode, str | None]] = []
    out_of_range_candidates: list[tuple[float, str, HybridShipNode]] = []
    grants_map = runtime.grants
    entities_map = runtime.registry._records
    own_body = node.primary_body_id
    for other_sid, other_node in scheduler.nodes.items():
        if other_sid == ship_id or other_node.fidelity == "DESTROYED" or other_node.primary_body_id != own_body:
            continue
        o_rec = entities_map.get(other_sid)
        if o_rec is None or o_rec.kind != "SHIP":
            continue
        auth_vis = (
            (o_rec.owner_account_id == account_id or bool(grants_map.get(other_sid, {}).get(account_id)))
            and auth.can_view_ship(account_id, other_sid)
        )
        det_src: str | None = None
        if not auth_vis:
            if combat is not None:
                is_det, src_lbl = combat.is_sensor_detected_by(ship_id, other_sid, now_ns)
                if is_det:
                    det_src = src_lbl
            if det_src is None:
                continue
        d_m = norm(sub(other_node.position_m, ship_pos))
        if d_m <= MAX_NEARBY_SHIP_RANGE_M:
            visible_candidates.append((d_m, other_sid, other_node, det_src))
        elif auth_vis:
            out_of_range_candidates.append((d_m, other_sid, other_node))
    visible_candidates.sort(key=lambda item: (item[0], item[1]))
    out_of_range_candidates.sort(key=lambda item: (item[0], item[1]))
    for d_m, other_sid, other_node, det_src in visible_candidates[:MAX_NEARBY_SHIPS]:
        o_rec = runtime.registry.get(other_sid)
        o_hull = getattr(getattr(o_rec, "actor", None), "systems", None)
        hull_id = str(getattr(o_hull, "hull_id", "lab_courier")) if o_hull is not None else "lab_courier"
        rel_p = sub(other_node.position_m, ship_pos)
        rel_v = sub(other_node.velocity_mps, ship_vel)
        o_fwd = rotate(other_node.q_wxyz, (1.0, 0.0, 0.0))
        o_up = rotate(other_node.q_wxyz, (0.0, 0.0, 1.0))
        occluded_by: str | None = None
        if body is not None and _segment_occluded_by_sphere(ship_pos, other_node.position_m, ZERO, float(body.radius_m) * 1.005):
            occluded_by = f"body:{own_body}"
        else:
            for st_occ_id, st_occ_pos, st_occ_r in station_occluders:
                if _segment_occluded_by_sphere(ship_pos, other_node.position_m, st_occ_pos, st_occ_r):
                    occluded_by = f"station:{st_occ_id}"
                    break
        is_hostile = bool(combat is not None and combat.is_hostile_pair(ship_id, other_sid))
        probe_relayed = det_src in ("RECON_PROBE", "RECON_PROBE_PULSE")
        entry: dict[str, Any] = {
            "ship_id": other_sid,
            "hull_id": hull_id,
            "fidelity": other_node.fidelity,
            "range_m": round(d_m, 2),
            "rel_position_m": _r3(rel_p, 2),
            "rel_velocity_mps": _r3(rel_v, 3),
            "forward_world": _r3(o_fwd, 4),
            "up_world": _r3(o_up, 4),
            "occluded": bool(occluded_by is not None and not probe_relayed),
            "visibility": "SENSOR_DETECTED" if probe_relayed else ("OCCLUDED" if occluded_by is not None else ("SENSOR_DETECTED" if det_src is not None else "CLEAR")),
        }
        if is_hostile:
            entry["hostile"] = True
            entry["hull_integrity"] = round(float(other_node.engineering.hull_integrity), 3)
        if det_src is not None:
            entry["detection"] = det_src
            entry["transponder_dark"] = True
        if occluded_by is not None:
            entry["occluded_by"] = occluded_by
        if other_node.fidelity == "DOCKED" and other_node.docked_station_id:
            entry["docked_station_id"] = other_node.docked_station_id
        rel_spd_s = norm(rel_v)
        umb_rdy = bool(
            not is_hostile
            and occluded_by is None
            and node.fidelity != "DOCKED"
            and other_node.fidelity != "DOCKED"
            and d_m <= 150.0
            and rel_spd_s <= 2.5
        )
        if umb_rdy:
            entry["umbilical_ready"] = True
            if umbilical_partner is None:
                umbilical_partner = {
                    "connected_ship": other_sid,
                    "distance_m": round(d_m, 2),
                    "rel_speed_mps": round(rel_spd_s, 3),
                }
        nearby_ships.append(entry)

    fleet_contacts_out_of_range: list[dict[str, Any]] = []
    for d_m, other_sid, other_node in out_of_range_candidates[:MAX_NEARBY_SHIPS]:
        o_rec = runtime.registry.get(other_sid)
        o_hull = getattr(getattr(o_rec, "actor", None), "systems", None)
        hull_id = str(getattr(o_hull, "hull_id", "lab_courier")) if o_hull is not None else "lab_courier"
        oor_entry: dict[str, Any] = {
            "ship_id": other_sid,
            "hull_id": hull_id,
            "fidelity": other_node.fidelity,
            "range_m": round(d_m, 2),
            "position_m": _r3(other_node.position_m, 1),
            "visibility": "OUT_OF_RANGE",
        }
        if other_node.fidelity == "DOCKED" and other_node.docked_station_id:
            oor_entry["docked_station_id"] = other_node.docked_station_id
        fleet_contacts_out_of_range.append(oor_entry)
    nearby_ships_truncated = max(0, len(visible_candidates) - len(nearby_ships))
    out_of_range_truncated = max(0, len(out_of_range_candidates) - len(fleet_contacts_out_of_range))

    hdg_deg, pit_deg, rol_deg = attitude_euler_deg(ship_q)
    if sel_ship_node is not None:
        ref_rel_pos = sub(sel_ship_node.position_m, ship_pos)
        ref_target_id = str(sel_ship_node.ship_id)
        velocity_frame, ref_vel_for_hud, target_vel_true = resolve_reference_velocity_frame(
            ship_pos=ship_pos,
            docked=(node.fidelity == "DOCKED"),
            target_kind="ship",
            target_pos=sel_ship_node.position_m,
            target_vel=sel_ship_node.velocity_mps,
        )
    elif sel_wreck_pos is not None and sel_wreck_vel is not None and valid_sel_tid is not None:
        ref_rel_pos = sub(sel_wreck_pos, ship_pos)
        ref_target_id = str(valid_sel_tid)
        velocity_frame, ref_vel_for_hud, target_vel_true = resolve_reference_velocity_frame(
            ship_pos=ship_pos,
            docked=(node.fidelity == "DOCKED"),
            target_kind="ship",
            target_pos=sel_wreck_pos,
            target_vel=sel_wreck_vel,
        )
    elif ref_station_dict is not None and ref_st_pos is not None and ref_st_vel is not None:
        velocity_frame, ref_vel_for_hud, target_vel_true = resolve_reference_velocity_frame(
            ship_pos=ship_pos,
            docked=(node.fidelity == "DOCKED"),
            target_kind="station",
            station_pos=ref_st_pos,
            station_vel=ref_st_vel,
            berth_pos=ref_berth_pos,
            berth_vel=ref_berth_vel,
        )
    else:
        velocity_frame, ref_vel_for_hud, target_vel_true = "BODY_ORBIT", ZERO, ZERO

    rel_vel_hud = sub(ship_vel, ref_vel_for_hud)
    speed_mps = norm(rel_vel_hud)
    orbital_speed_mps = norm(ship_vel)
    target_rel_vel = sub(ship_vel, target_vel_true)
    target_rel_speed_mps = norm(target_rel_vel)
    has_local_ref = sel_ship_node is not None or sel_wreck_pos is not None or ref_station_dict is not None
    range_m = norm(ref_rel_pos) if has_local_ref else (norm(ship_pos) if body is not None else 0.0)
    # True closing rate against the target's actual velocity at ALL ranges (never drops station velocity > 50 km!)
    closing_mps = (dot(ref_rel_pos, target_rel_vel) / range_m) if (has_local_ref and range_m > 1e-6) else 0.0

    f_max = node.profile.max_available_thrust_n(
        available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
        mass_kg=node.engineering.total_mass_kg,
        thermal_derate=node.engineering.thermal_derate(),
    )
    a_max = max(0.01, f_max / max(1.0, node.engineering.total_mass_kg))
    actor_delivered = float(getattr(actor, "delivered", 0.0)) if actor is not None else 0.0
    if actor_delivered > 1e-9:
        delivered = clamp(actor_delivered, 0.0, 1.0)
        delivered_n = delivered * f_max
    elif node.fidelity == "POWERED":
        real_ap_n = max(0.0, float(getattr(node, "last_delivered_thrust_n", 0.0)))
        delivered_n = min(f_max, real_ap_n)
        delivered = clamp(delivered_n / max(1.0, f_max), 0.0, 1.0)
    else:
        delivered = 0.0
        delivered_n = 0.0
    accel_g = delivered_n / max(1.0, node.engineering.total_mass_kg) / G0_MPS2
    rcs_n = list(getattr(actor, "rcs_force", (0.0, 0.0, 0.0))) if actor is not None else [0.0, 0.0, 0.0]

    ship_fwd = rotate(ship_q, (1.0, 0.0, 0.0))
    if speed_mps >= NAV_GUIDANCE_MIN_SPEED_MPS:
        v_hat = normalize(rel_vel_hud, fallback=(1.0, 0.0, 0.0))
        cos_pro = clamp(dot(ship_fwd, v_hat), -1.0, 1.0)
        prograde_err_deg = math.degrees(math.acos(cos_pro))
        retro_err_deg = 180.0 - prograde_err_deg
        flying_aft = (speed_mps >= 0.5) and (prograde_err_deg >= 120.0)
        retro_locked = retro_err_deg <= RETRO_LOCK_TOL_DEG
    else:
        prograde_err_deg = 0.0
        retro_err_deg = 180.0
        flying_aft = False
        retro_locked = False

    brake_capable = (
        f_max > 1e-3
        and float(node.engineering.main_fuel_kg) > 1e-6
        and not bool(node.engineering.thermal_tripped)
    )
    # Crew-envelope braking authority for HUD stopping guidance (honors default 1.0G comfort on high-G torches)
    a_brake_auth = min(a_max, max(0.1, float(getattr(node.engineering, "max_safe_g", 1.0))) * G0_MPS2) if brake_capable else 0.0
    t_flip_s = (math.radians(retro_err_deg) / AUTONOMY_SLEW_RATE_RAD_S) if speed_mps >= NAV_GUIDANCE_MIN_SPEED_MPS else 0.0
    v_brake = closing_mps if closing_mps > NAV_GUIDANCE_MIN_SPEED_MPS else speed_mps
    if brake_capable and a_brake_auth > 1e-4:
        d_brake_burn_m = (v_brake * v_brake) / (2.0 * a_brake_auth) if v_brake > 0.05 else 0.0
        d_flip_lead_m = max(0.0, closing_mps) * t_flip_s
        d_stop_m = d_brake_burn_m + d_flip_lead_m
        brake_time_s = (v_brake / a_brake_auth) + t_flip_s if v_brake > 0.05 else 0.0
        if flying_aft and delivered >= 0.02:
            decel_live = a_max * delivered * max(0.0, math.cos(math.radians(retro_err_deg)))
            t_stop_live_s = (v_brake / decel_live) if decel_live > 0.05 else brake_time_s
        else:
            t_stop_live_s = brake_time_s
        brake_margin_m = range_m - d_stop_m
        t_to_flip_s = max(0.0, brake_margin_m / closing_mps) if (closing_mps > 0.5 and node.fidelity != "DOCKED") else None
        if closing_mps > 0.5 and node.fidelity != "DOCKED":
            avail_dist = max(1.0, range_m - 25.0 - d_flip_lead_m)
            v_eff = speed_mps if (speed_mps > v_brake + 1.5) else v_brake
            recommended_brake_throttle = clamp((v_eff * v_eff) / (2.0 * a_max * avail_dist), 0.0, 1.0)
        else:
            recommended_brake_throttle = 0.0
    else:
        d_stop_m = 0.0
        brake_time_s = 0.0
        t_stop_live_s = None
        brake_margin_m = None
        t_to_flip_s = None
        recommended_brake_throttle = 0.0

    if node.fidelity == "DOCKED":
        brake_state = "DOCKED"
    elif not brake_capable and speed_mps >= 0.5:
        brake_state = "NO_BRAKE"
    elif speed_mps < NAV_GUIDANCE_MIN_SPEED_MPS:
        brake_state = "STATIONARY"
    elif flying_aft and speed_mps <= 2.0 and delivered >= 0.02:
        brake_state = "CUT_READY"
    elif flying_aft and delivered >= 0.05:
        brake_state = "BRAKING"
    elif closing_mps > 1.0 and brake_margin_m is not None and brake_margin_m < 0.0:
        brake_state = "OVERSHOOT"
    elif closing_mps > 1.0 and brake_margin_m is not None and brake_margin_m <= max(40.0, d_stop_m * 0.18):
        brake_state = "BURN_NOW" if retro_locked else "FLIP_NOW"
    elif closing_mps <= 0.5 and not flying_aft:
        brake_state = "OPENING"
    else:
        brake_state = "COAST"

    assist_obj = getattr(actor, "assist", None) if actor is not None else None
    assist_mode_str = str(getattr(assist_obj, "mode", "MANUAL")) if assist_obj is not None else "MANUAL"
    assist_phase_str = str(getattr(assist_obj, "phase", "IDLE")) if assist_obj is not None else "IDLE"
    assist_tid = getattr(assist_obj, "target_id", None) if assist_obj is not None else None
    if assist_tid and assist_tid in scheduler.nodes and not auth.can_view_ship(account_id, str(assist_tid)):
        assist_tid = None

    local_assist_dict = {
        "mode": assist_mode_str,
        "phase": assist_phase_str,
        "target_id": assist_tid,
        "berth_id": getattr(actor, "pu_assist_berth_id", None) if actor is not None else None,
        "active": assist_mode_str != "MANUAL",
    }
    cd_until = getattr(actor, "pu_assist_countdown_until_ns", None) if actor is not None else None
    if cd_until is not None and int(cd_until) > int(now_ns):
        local_assist_dict["countdown_s"] = round((int(cd_until) - int(now_ns)) / float(NS_PER_SECOND), 2)

    # PU-21: Nearby orbiting WRECK records, active ordnance/projectiles/CMs & own-ship combat status
    comms_svc = comms if comms is not None else getattr(runtime, "_comms_service", None)
    nearby_wrecks: list[dict[str, Any]] = []
    wreck_cands: list[tuple[float, str, Any]] = []
    for wid, wrec in entities_map.items():
        if wrec.kind != "WRECK" or wrec.manifest.get("delivered") or wrec.lifecycle == "RETIRED":
            continue
        w_body = str(wrec.manifest.get("primary_body_id") or wrec.frame_id.replace("BCI:", ""))
        if w_body != own_body:
            continue
        w_pos = tuple(float(c) for c in wrec.manifest.get("position_m", [0.0, 0.0, 0.0]))
        d_w = norm(sub(w_pos, ship_pos))
        if d_w > 50_000.0:
            continue
        if body is not None and _segment_occluded_by_sphere(ship_pos, w_pos, ZERO, float(body.radius_m) * 1.005):
            continue
        wreck_cands.append((d_w, wid, wrec))
    wreck_cands.sort(key=lambda item: (item[0], item[1]))
    for d_w, wid, wrec in wreck_cands[:8]:
        w_pos = tuple(float(c) for c in wrec.manifest.get("position_m", [0.0, 0.0, 0.0]))
        w_vel = tuple(float(c) for c in wrec.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))
        rel_p = sub(w_pos, ship_pos)
        rel_v = sub(w_vel, ship_vel)
        rel_spd = norm(rel_v)
        alloy_rem = max(0.0, float(wrec.manifest.get("salvage_alloy_kg", 0.0)) - float(wrec.manifest.get("salvaged_alloy_kg", 0.0)))
        cargo_rem_kg = 0.0
        if trade is not None and hasattr(trade, "cargo_lots"):
            cspecs = getattr(trade, "commodity_specs", {})
            for lot in trade.cargo_lots.values():
                if lot.status == "LOST" and lot.wreck_id == wid and int(lot.quantity_minor) > 0:
                    sp = cspecs.get(lot.commodity_id)
                    if sp is not None:
                        cargo_rem_kg += float(lot.quantity_minor) * float(sp.kg_per_minor_unit)
        has_recorder = comms_svc is not None and comms_svc.has_unclaimed_rescue_recorder(wrec)
        nearby_wrecks.append({
            "wreck_id": wid,
            "origin_entity_id": str(wrec.manifest.get("origin_entity_id", wid)),
            "hull_id": str(wrec.manifest.get("hull_id", "corvette_escort")),
            "range_m": round(d_w, 2),
            "rel_speed_mps": round(rel_spd, 3),
            "rel_position_m": _r3(rel_p, 2),
            "rel_velocity_mps": _r3(rel_v, 3),
            "alloy_kg": round(alloy_rem, 2),
            "cargo_kg": round(cargo_rem_kg, 2),
            "salvage_ready": bool(d_w <= 120.0 and rel_spd <= 2.0 and (alloy_rem > 0.01 or cargo_rem_kg > 0.01 or has_recorder)),
            "grapple_ready": bool(d_w <= 140.0 and rel_spd <= 1.25),
        })

    proj_out: list[dict[str, Any]] = []
    salvo_out: list[dict[str, Any]] = []
    cm_out: list[dict[str, Any]] = []
    probe_out: list[dict[str, Any]] = []
    tracer_out: list[dict[str, Any]] = []
    fx_out: list[dict[str, Any]] = []
    if combat is not None:
        for pr in combat.projectiles[:12]:
            if not pr.get("active") or pr.get("primary_body_id") != own_body:
                continue
            pp = tuple(float(c) for c in pr["position_m"])
            if norm(sub(pp, ship_pos)) > 60_000.0:
                continue
            if body is not None and _segment_occluded_by_sphere(ship_pos, pp, ZERO, float(body.radius_m) * 1.005):
                continue
            pv = tuple(float(c) for c in pr["velocity_mps"])
            rel_pv = sub(pv, ship_vel)
            p_dir = normalize(rel_pv, fallback=tuple(float(c) for c in pr.get("dir_world", [1.0, 0.0, 0.0])))
            proj_out.append({
                "id": pr["id"],
                "kind": pr.get("kind", "railgun"),
                "owner": pr.get("owner_ship"),
                "rel_position_m": _r3(sub(pp, ship_pos), 2),
                "rel_velocity_mps": _r3(rel_pv, 2),
                "dir_world": _r3(p_dir, 4),
            })
        for slv in combat.salvos[:12]:
            if not slv.get("active") or slv.get("primary_body_id") != own_body:
                continue
            sp_pos = tuple(float(c) for c in slv["position_m"])
            rel_sp = sub(sp_pos, ship_pos)
            dist_s = norm(rel_sp)
            if dist_s > 60_000.0:
                continue
            if body is not None and _segment_occluded_by_sphere(ship_pos, sp_pos, ZERO, float(body.radius_m) * 1.005):
                continue
            sp_vel = tuple(float(c) for c in slv["velocity_mps"])
            rel_sv = sub(sp_vel, ship_vel)
            s_dir = normalize(rel_sv, fallback=(1.0, 0.0, 0.0))
            cls_s = (-dot(rel_sp, rel_sv) / dist_s) if dist_s > 1.0 else 0.0
            tti_s = round(min(999.0, dist_s / max(1.0, cls_s)), 1) if cls_s > 1.0 else None
            salvo_out.append({
                "id": slv["id"],
                "kind": slv.get("kind", "torpedo"),
                "owner": slv.get("owner_ship"),
                "target_id": slv.get("target_id"),
                "incoming": bool(slv.get("target_id") == ship_id),
                "tti_s": tti_s,
                "rel_position_m": _r3(rel_sp, 2),
                "rel_velocity_mps": _r3(rel_sv, 2),
                "dir_world": _r3(s_dir, 4),
            })
        for cm in combat.countermeasures[:12]:
            if not cm.get("active") or cm.get("primary_body_id") != own_body:
                continue
            cp = tuple(float(c) for c in cm["position_m"])
            if norm(sub(cp, ship_pos)) > 30_000.0:
                continue
            cm_out.append({
                "id": cm["id"],
                "owner": cm.get("owner_ship"),
                "rel_position_m": _r3(sub(cp, ship_pos), 2),
            })
        for tr in getattr(combat, "recent_tracers", ())[:10]:
            if tr.get("primary_body_id") != own_body:
                continue
            tp = tuple(float(c) for c in tr["position_m"])
            if norm(sub(tp, ship_pos)) > 15_000.0:
                continue
            if body is not None and _segment_occluded_by_sphere(ship_pos, tp, ZERO, float(body.radius_m) * 1.005):
                continue
            tracer_out.append({
                "id": tr["id"],
                "rel_position_m": _r3(sub(tp, ship_pos), 2),
                "dir_world": [round(float(c), 4) for c in tr.get("dir_world", [1.0, 0.0, 0.0])[:3]],
            })
        for fx in getattr(combat, "recent_fx", ())[-12:]:
            if fx.get("ship_id") == ship_id and int(fx.get("expires_ns", 0)) > int(now_ns):
                fx_out.append({"reason": str(fx["reason"]), "tick": int(fx.get("tick", 0))})
        if len(fx_out) > 6:
            fx_out = fx_out[-6:]
        obs_fac_b = str(getattr(rec, "faction", "") or node.faction or "").lower()
        for prb in getattr(combat, "probes", ()):
            if not prb.get("active", True) or str(prb.get("primary_body_id", "")) != own_body:
                continue
            p_own = str(prb.get("owner_ship", ""))
            p_fac = str(prb.get("faction", "")).lower()
            if p_own != ship_id and not (obs_fac_b and p_fac and obs_fac_b == p_fac):
                continue
            pp = tuple(float(c) for c in prb["position_m"])
            pv = tuple(float(c) for c in prb["velocity_mps"])
            max_t = max(1.0, float(prb.get("max_ttl_s", 300.0)))
            ttl_s = max(0.0, float(prb.get("ttl_s", 0.0)))
            probe_out.append({
                "id": str(prb["id"]),
                "label": str(prb.get("label", prb["id"])),
                "owner_ship": p_own,
                "rel_position_m": _r3(sub(pp, ship_pos), 2),
                "rel_velocity_mps": _r3(sub(pv, ship_vel), 2),
                "range_m": round(float(prb.get("range_m", 12_000.0)), 1),
                "pulsing": float(prb.get("pulse_rem_s", 0.0)) > 0.0,
                "pulse_used": bool(prb.get("pulse_used", False)),
                "battery_pct": int(round(clamp(ttl_s / max_t, 0.0, 1.0) * 100.0)),
                "ttl_s": round(ttl_s, 1),
            })
            if len(probe_out) >= 6:
                break

    combat_summary: dict[str, Any] | None = None
    if actor is not None and hasattr(actor, "systems"):
        sys_o = actor.systems
        pdc_o = getattr(actor, "pdc", None)
        ping_until = int(combat.sensor_ping_until_ns.get(ship_id, 0)) if combat is not None else 0
        ping_rem_s = max(0.0, (ping_until - int(now_ns)) / float(NS_PER_SECOND)) if ping_until > int(now_ns) else 0.0
        muzzle_v = float(getattr(sys_o, "railgun_muzzle_mps", 6000.0))
        bore_err: float | None = None
        bore_aligned = False
        if combat is not None and sel_ship_node is not None:
            _, bore_err, bore_aligned = combat._compute_boresight_dir(node, actor, sel_ship_node.ship_id, muzzle_v)
        subs_snap: dict[str, Any] = {}
        if hasattr(actor, "subsystems") and hasattr(actor.subsystems, "nodes"):
            for sk, sn in actor.subsystems.nodes.items():
                subs_snap[sk] = {"status": sn.status, "health": round(float(sn.health), 2)}
        jam_act = bool(combat is not None and ship_id in getattr(combat, "jammer_ships", ()))
        rad_dep = bool(node.engineering.radiator_deployed)
        area_ir = float(node.engineering.radiator_area_m2) * (1.0 if rad_dep else 0.08)
        ir_kw = (2.0 * float(node.engineering.radiator_emissivity) * 5.670374419e-8 * area_ir * max(0.0, (float(node.engineering.temp_k) ** 4) - (float(node.engineering.t_ambient_k) ** 4))) / 1000.0 + (18.0 if jam_act else 0.0)
        j_timer = float(getattr(node.engineering, "juice_timer_s", 0.0))
        eff_g = float(node.engineering.max_safe_g) * (1.75 if j_timer > 0.0 else 1.0)
        comp_snap: dict[str, Any] | None = None
        if hasattr(actor, "compartments") and hasattr(actor.compartments, "snapshot_dict"):
            comp_snap = actor.compartments.snapshot_dict()
        combat_summary = {
            "loadout_id": str(getattr(sys_o, "loadout_id", "standard")),
            "weapon_mount": str(getattr(sys_o, "weapon_mount", "FIXED_FORWARD")),
            "weapon_gimbal_deg": round(float(getattr(sys_o, "weapon_gimbal_deg", 0.0)), 1),
            "railgun_ammo": int(getattr(sys_o, "railgun_ammo", 0)),
            "railgun_ammo_cap": int(getattr(sys_o, "railgun_ammo_cap", 0)),
            "torpedo_ammo": int(getattr(sys_o, "torpedo_ammo", 0)),
            "torpedo_ammo_cap": int(getattr(sys_o, "torpedo_ammo_cap", 0)),
            "ordnance_family": str(getattr(sys_o, "ordnance_family", "torpedo")),
            "ordnance_ammo": int(getattr(sys_o, "ordnance_ammo", 0)),
            "cm_ammo": int(getattr(sys_o, "cm_ammo", 0)),
            "pd_ammo": int(getattr(sys_o, "pd_ammo", 0)),
            "probe_ammo": int(getattr(sys_o, "probe_ammo", 0)),
            "probe_ammo_cap": int(getattr(sys_o, "probe_ammo_cap", 0)),
            "pd_capacitor_mj": round(float(getattr(sys_o, "pd_capacitor_mj", 0.0)), 2),
            "pd_capacitor_max_mj": round(float(getattr(sys_o, "pd_capacitor_max_mj", 12.0)), 2),
            "pdc_mode": str(getattr(pdc_o, "mode", "HOLD")) if pdc_o is not None else "HOLD",
            "pdc_blind_arc": bool(getattr(pdc_o, "blind_arc_active", False)) if pdc_o is not None else False,
            "ping_active": ping_rem_s > 0.0,
            "ping_remaining_s": round(ping_rem_s, 1),
            "boresight_target_id": sel_ship_node.ship_id if sel_ship_node is not None else None,
            "boresight_err_deg": bore_err,
            "boresight_aligned": bool(bore_aligned),
            "subsystems": subs_snap,
            "radiator_deployed": rad_dep,
            "ir_signature_kw": round(ir_kw, 1),
            "jammer_enabled": jam_act,
            "jammer_active": jam_act,
            "target_subsystem": str(actor.target_subsystem) if getattr(actor, "target_subsystem", None) else None,
            "juice_doses": int(getattr(sys_o, "juice_doses", 3)),
            "juice_doses_cap": int(getattr(sys_o, "juice_doses_cap", 3)),
            "juice_active": j_timer > 0.0,
            "juice_timer_s": round(j_timer, 1),
            "stim_load": round(float(getattr(node.engineering, "stim_load", 0.0)), 3),
            "effective_max_safe_g": round(eff_g, 2),
            "hud_bus_online": bool(getattr(sys_o, "hud_bus_online", True)),
            "alert_condition": str(getattr(actor, "alert_condition", "GREEN")).upper(),
            "dc_priority_deck": getattr(actor, "dc_priority_deck", None),
            "iff_mode": str(getattr(actor, "iff_mode", "COALITION")).upper(),
            "watch_officers": (
                combat.get_watch_officers_snapshot(ship_id, actor)
                if (combat is not None and hasattr(combat, "get_watch_officers_snapshot"))
                else {}
            ),
            "tether": (
                combat.get_tether_snapshot_for_ship(ship_id, int(now_ns))
                if (combat is not None and hasattr(combat, "get_tether_snapshot_for_ship"))
                else {"state": "FREE", "target_id": None, "tension_n": 0.0, "max_tension_n": 12000.0}
            ),
        }
        if umbilical_partner is not None:
            combat_summary["transfer_manifold"] = umbilical_partner
        if comp_snap is not None:
            combat_summary["compartments"] = comp_snap

        sol_node = sel_ship_node
        if sol_node is None and combat is not None:
            for _d_c, _sid_c, _n_c, _det_c in visible_candidates:
                if combat.is_hostile_pair(ship_id, _sid_c):
                    sol_node = _n_c
                    break
        if sol_node is not None:
            sol_rel_p = sub(sol_node.position_m, ship_pos)
            sol_d_m = norm(sol_rel_p)
            sol_rel_v = sub(ship_vel, sol_node.velocity_mps)
            sol_cls_mps = (dot(sol_rel_p, sol_rel_v) / sol_d_m) if sol_d_m > 1e-6 else 0.0
            sol_locked = bool(sel_ship_node is not None and sel_ship_node.ship_id == sol_node.ship_id)
            sol_hostile = bool(combat is not None and combat.is_hostile_pair(ship_id, sol_node.ship_id))
            sol_bore_err = bore_err
            sol_bore_aligned = bore_aligned
            if not sol_locked and combat is not None:
                _, sol_bore_err, sol_bore_aligned = combat._compute_boresight_dir(node, actor, sol_node.ship_id, muzzle_v)
            lead_s = round(sol_d_m / max(500.0, muzzle_v), 2)
            rail_ammo = int(getattr(sys_o, "railgun_ammo", 0))
            torp_ammo = int(getattr(sys_o, "torpedo_ammo", 0))
            rail_in_range = bool(sol_d_m <= 60_000.0 and rail_ammo > 0)
            torp_in_range = bool(sol_d_m <= 120_000.0 and torp_ammo > 0)
            if node.fidelity == "DOCKED":
                sol_advice = "Undock before engaging weapons."
            elif not sol_locked:
                sol_advice = f"Click LOCK TGT on {sol_node.ship_id} ({sol_d_m / 1000.0:.1f} km) to arm boresight lead."
            elif sol_bore_aligned and rail_in_range:
                sol_advice = f"RAIL SOLUTION LOCKED ({sol_d_m / 1000.0:.1f} km · lead {lead_s:.2f}s) — FIRE RAIL [P]"
            elif not sol_bore_aligned and sol_bore_err is not None:
                sol_advice = f"Slew nose to target ({sol_bore_err:.1f} deg off) — click ALIGN TGT [N]"
            elif torp_in_range:
                sol_advice = f"Torpedo solution ready ({sol_d_m / 1000.0:.1f} km) — TORPEDO [/]"
            else:
                sol_advice = f"Tracking {sol_node.ship_id} at {sol_d_m / 1000.0:.1f} km (closing {sol_cls_mps:+.0f} m/s)"
            combat_summary["fire_solution"] = {
                "target_id": str(sol_node.ship_id),
                "locked": sol_locked,
                "hostile": sol_hostile,
                "range_km": round(sol_d_m / 1000.0, 2),
                "closing_mps": round(sol_cls_mps, 1),
                "lead_time_s": lead_s,
                "boresight_err_deg": sol_bore_err,
                "boresight_aligned": bool(sol_bore_aligned),
                "rail_in_range": rail_in_range,
                "torp_in_range": torp_in_range,
                "advice": sol_advice,
            }

    out_bv: dict[str, Any] = {
        "origin_frame_id": node.frame_id,
        "frame_revision": int(rec.frame_revision),
        "primary_body": primary_body_dict,
        "reference_station": ref_station_dict,
        "local_stations": local_stations,
        "nearby_ships": nearby_ships,
        "nearby_ships_range_m": MAX_NEARBY_SHIP_RANGE_M,
        "nearby_ships_truncated": int(nearby_ships_truncated),
        "out_of_range_ship_count": len(out_of_range_candidates),
        "out_of_range_truncated": int(out_of_range_truncated),
        "fleet_contacts_out_of_range": fleet_contacts_out_of_range,
        "selected_target_id": valid_sel_tid,
        "local_assist": local_assist_dict,
        "telemetry": {
            "heading_deg": round(hdg_deg, 2),
            "pitch_deg": round(pit_deg, 2),
            "roll_deg": round(rol_deg, 2),
            "velocity_frame": velocity_frame,
            "hud_rel_velocity_mps": _r3(rel_vel_hud, 4),
            "body_orbit_velocity_mps": _r3(ship_vel, 4),
            "target_rel_velocity_mps": _r3(target_rel_vel, 4),
            "target_rel_speed_mps": round(target_rel_speed_mps, 3),
            "speed_mps": round(speed_mps, 3),
            "orbital_speed_mps": round(orbital_speed_mps, 3),
            "range_m": round(range_m, 2),
            "closing_mps": round(closing_mps, 3),
            "altitude_m": round(altitude_m, 2),
            "accel_g": round(accel_g, 4),
            "delivered": round(delivered, 4),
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
                "velocity_frame": velocity_frame,
                "range_m": round(range_m, 2),
                "rel_speed_mps": round(speed_mps, 3),
                "closing_mps": round(closing_mps, 3),
                "d_stop_m": round(d_stop_m, 2) if brake_capable else None,
                "stop_distance_m": round(d_stop_m, 2),
                "brake_time_s": round(brake_time_s, 2),
                "t_stop_live_s": round(t_stop_live_s, 2) if t_stop_live_s is not None else None,
                "t_flip_s": round(t_flip_s, 2),
                "t_to_flip_s": round(t_to_flip_s, 2) if t_to_flip_s is not None else None,
                "brake_margin_m": round(brake_margin_m, 2) if brake_margin_m is not None else None,
                "brake_capable": bool(brake_capable),
                "brake_state": brake_state,
                "recommended_brake_throttle": round(recommended_brake_throttle, 3),
                "prograde_err_deg": round(prograde_err_deg, 2),
                "retro_err_deg": round(retro_err_deg, 2),
                "flying_aft": bool(flying_aft),
                "retro_locked": bool(retro_locked),
                "a_max_mps2": round(a_brake_auth, 4),
            },
        },
    }
    if combat_summary is not None:
        out_bv["combat"] = combat_summary
    if nearby_wrecks:
        out_bv["nearby_wrecks"] = nearby_wrecks
    if mining_eng is not None and hasattr(mining_eng, "nearby_deposits_for_bridge"):
        near_deps = mining_eng.nearby_deposits_for_bridge(
            ship_id=ship_id,
            account_id=account_id,
            now_ns=int(now_ns),
        )
        if near_deps:
            out_bv["nearby_deposits"] = near_deps
    if proj_out:
        out_bv["projectiles"] = proj_out
    if salvo_out:
        out_bv["salvos"] = salvo_out
    if cm_out:
        out_bv["countermeasures"] = cm_out
    if probe_out:
        out_bv["probes"] = probe_out
    if tracer_out:
        out_bv["pdc_tracers"] = tracer_out
    if fx_out:
        out_bv["combat_fx_events"] = fx_out
    if combat is not None:
        chat_msgs = getattr(combat, "ship_chat", {}).get(str(ship_id))
        if chat_msgs:
            out_bv["chat"] = list(chat_msgs[-8:])
        if hasattr(combat, "snapshot_pins_and_c2_for_ship"):
            pc2 = combat.snapshot_pins_and_c2_for_ship(ship_id, int(now_ns), account_id=account_id, auth=auth)
            if pc2.get("cic_pins"):
                out_bv["cic_pins"] = pc2["cic_pins"]
            if pc2.get("c2_orders"):
                out_bv["c2_orders"] = pc2["c2_orders"]
            if pc2.get("c2_pending_for_me"):
                out_bv["c2_pending_for_me"] = pc2["c2_pending_for_me"]
            if pc2.get("datalink_allies"):
                out_bv["datalink_allies"] = pc2["datalink_allies"]
    if comms_svc is not None and hasattr(comms_svc, "comms_deck_for_ship"):
        deck = comms_svc.comms_deck_for_ship(ship_id, now_ns=int(now_ns), account_id=account_id, trade=trade)
        has_standing = any(int(v) > 0 for v in (deck.get("reputation") or {}).values())
        if deck.get("active_hail") or deck.get("comms_history") or deck.get("black_boxes") or has_standing or deck.get("civilian_watch"):
            out_bv["comms_deck"] = deck
    ho_map = getattr(runtime, "handoff_offers", None)
    if isinstance(ho_map, dict):
        ship_ho = ho_map.get(str(ship_id))
        if isinstance(ship_ho, dict) and ship_ho:
            out_bv["handoff_offers"] = {str(k): dict(v) for k, v in ship_ho.items()}
    rdy_set = getattr(runtime, "ready_accounts", None)
    if isinstance(rdy_set, set) and rdy_set:
        out_bv["lobby_ready"] = {
            "you_ready": str(account_id) in rdy_set,
            "ready_count": len(rdy_set),
        }
    return out_bv
