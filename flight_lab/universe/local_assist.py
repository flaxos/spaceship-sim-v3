"""Authoritative 60 Hz Persistent Universe local bridge flight assists (PU-15).

Implements real-propellant, real-inertia shipboard proximity assists that execute only
while an authorized helm pilot holds the seat, automatically yield on manual stick input,
urgent cut, seat release, or disconnect (ADR-078), and use zero training exemptions.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from ..motion import (
    ZERO,
    add,
    angle_between_vectors,
    clamp,
    conjugate,
    cross,
    dot,
    norm,
    normalize,
    product,
    rotate,
    rotate_inv,
    scale,
    sub,
)
from .bridge_view import (
    LOCAL_REF_SPEED_THRESHOLD_M,
    evaluate_port_corridor,
    resolve_reference_velocity_frame,
)
from .clock import NS_PER_SECOND
from .crew_envelope import DEFAULT_CREW_G_BAND, G0_MPS2, resolve_crew_g_cap
from .ephemeris import CelestialCatalogue
from .propulsion import PROPULSION_PROFILES
from .scheduler import HybridShipNode

PU_ASSIST_MODES = frozenset({
    "HOLD_ATTITUDE",
    "KILL_VELOCITY",
    "FLIP_RETROGRADE",
    "HARD_FLIP_BURN",
    "ALIGN_TARGET",
    "DOCK_ALIGN",
    "RENDEZVOUS_TARGET",
})

MAX_DOCK_ALIGN_RANGE_M = 25_000.0
MAX_RENDEZVOUS_RANGE_M = 2_500_000.0
LOCAL_REF_RANGE_M = LOCAL_REF_SPEED_THRESHOLD_M
MAX_SLEW_RATE_RAD_S = 0.70
MAX_HARD_FLIP_SLEW_RAD_S = 1.45


@dataclass(frozen=True)
class AssistCommand:
    """Authoritative actuator output computed for a single 60 Hz boundary step."""

    throttle: float = 0.0
    rcs_body: tuple[float, float, float] = ZERO  # normalized body-frame [-1, 1] vector (norm <= 1)
    omega_body: tuple[float, float, float] = ZERO  # body-frame angular rate (rad/s)
    phase: str = "ACTIVE"
    abort_reason: str | None = None


def _slew_to_quat_body_omega(
    q_cur: tuple[float, float, float, float],
    q_des: tuple[float, float, float, float],
    *,
    omega_ff_bci: tuple[float, float, float] = ZERO,
    k_att: float = 2.2,
    max_rate: float = MAX_SLEW_RATE_RAD_S,
) -> tuple[tuple[float, float, float], float]:
    """Shortest-arc quaternion PD controller with optional rotating-frame angular feed-forward."""
    q_err = product(conjugate(q_cur), q_des)
    if q_err[0] < 0.0:
        q_err = (-q_err[0], -q_err[1], -q_err[2], -q_err[3])
    sin_half = math.hypot(q_err[1], q_err[2], q_err[3])
    ang = 2.0 * math.atan2(sin_half, max(0.0, q_err[0]))
    if sin_half < 1e-6 or ang < 1e-4:
        omega_pd = ZERO
    else:
        ax = (q_err[1] / sin_half, q_err[2] / sin_half, q_err[3] / sin_half)
        omega_pd = scale(ax, min(max_rate, k_att * ang))
    omega_ff_body = rotate_inv(q_cur, omega_ff_bci) if norm(omega_ff_bci) > 1e-9 else ZERO
    tot = add(omega_pd, omega_ff_body)
    mag = norm(tot)
    cap = max_rate + norm(omega_ff_body)
    if mag > cap and mag > 1e-9:
        tot = scale(tot, cap / mag)
    return tot, math.degrees(ang)


def _slew_nose_to_dir_body_omega(
    q_cur: tuple[float, float, float, float],
    target_dir_bci: tuple[float, float, float],
    *,
    k_att: float = 2.4,
    max_rate: float = MAX_SLEW_RATE_RAD_S,
) -> tuple[tuple[float, float, float], float]:
    """Shortest-arc nose (+X) alignment rate in ship body coordinates."""
    u_des = normalize(target_dir_bci, fallback=(1.0, 0.0, 0.0))
    ship_fwd = rotate(q_cur, (1.0, 0.0, 0.0))
    ang = angle_between_vectors(ship_fwd, u_des)
    if ang < 1e-4:
        return ZERO, 0.0
    ax_bci = cross(ship_fwd, u_des)
    if norm(ax_bci) < 1e-5:
        ax_bci = rotate(q_cur, (0.0, 0.0, 1.0))
    ax_body = normalize(rotate_inv(q_cur, ax_bci), fallback=(0.0, 0.0, 1.0))
    return scale(ax_body, min(max_rate, k_att * ang)), math.degrees(ang)


def _resolve_reference_target(
    node: HybridShipNode,
    catalogue: CelestialCatalogue,
    now_ns: int,
    *,
    target_id: str | None = None,
    berth_id: str | None = None,
    scheduler_nodes: dict[str, HybridShipNode] | None = None,
    registry_records: dict[str, Any] | None = None,
    mining: Any | None = None,
    phase_b: Any | None = None,
) -> dict[str, Any] | None:
    """Resolve authoritative BCI target pose & velocity for local bridge assist."""
    if target_id and target_id.startswith("tender:"):
        st_id = target_id.split(":", 1)[1].strip()
        if st_id in catalogue.stations:
            st = catalogue.stations[st_id]
            if st.public_visible and st.parent_body_id == node.primary_body_id:
                st_sv = catalogue.station_state_bci(st_id, now_ns)
                return {
                    "kind": "ship",
                    "entity_kind": "tender_standoff",
                    "target_id": target_id,
                    "station_id": st_id,
                    "position_m": st_sv.position_m,
                    "velocity_mps": st_sv.velocity_mps,
                    "q_wxyz": st_sv.q_wxyz,
                    "omega_rad_s": st_sv.omega_rad_s,
                    "station_position_m": st_sv.position_m,
                    "station_velocity_mps": st_sv.velocity_mps,
                }
        return None

    if target_id and phase_b is not None and target_id.startswith("race_gate:"):
        parts = target_id.split(":")
        if len(parts) == 3:
            circ_id = parts[1].strip()
            try:
                gate_idx = int(parts[2])
            except ValueError:
                gate_idx = -1
            circuits = phase_b._circuits_for_catalogue() if hasattr(phase_b, "_circuits_for_catalogue") else {}
            circ = circuits.get(circ_id)
            if circ is not None and circ.body_id == node.primary_body_id and 0 <= gate_idx < len(circ.gates):
                gate = circ.gates[gate_idx]
                return {
                    "kind": "ship",
                    "entity_kind": "race_gate",
                    "target_id": target_id,
                    "circuit_id": circ_id,
                    "gate_index": gate_idx,
                    "gate_radius_m": float(gate.radius_m),
                    "position_m": tuple(float(c) for c in gate.position_bci_m),
                    "velocity_mps": ZERO,
                    "q_wxyz": (1.0, 0.0, 0.0, 0.0),
                    "omega_rad_s": ZERO,
                }
        return None

    if target_id and phase_b is not None and target_id.startswith("escort:"):
        esc_id = target_id.split(":", 1)[1].strip()
        esc = getattr(phase_b, "escorts", {}).get(esc_id)
        if esc is not None and scheduler_nodes and esc.convoy_ship_id in scheduler_nodes:
            conv = scheduler_nodes[esc.convoy_ship_id]
            if conv.ship_id != node.ship_id and conv.fidelity != "DESTROYED" and conv.primary_body_id == node.primary_body_id:
                return {
                    "kind": "ship",
                    "entity_kind": "escort_convoy",
                    "target_id": target_id,
                    "escort_id": esc_id,
                    "convoy_ship_id": conv.ship_id,
                    "position_m": conv.position_m,
                    "velocity_mps": conv.velocity_mps,
                    "q_wxyz": conv.q_wxyz,
                    "omega_rad_s": conv.omega_rad_s,
                }
        return None

    if target_id and phase_b is not None and target_id.startswith("survey:"):
        sv_id = target_id.split(":", 1)[1].strip()
        sv = getattr(phase_b, "surveys", {}).get(sv_id)
        if sv is not None and sv.target_body_id == node.primary_body_id:
            if sv.target_deposit_id and mining is not None and hasattr(mining, "get_deposit_state_bci"):
                dep_st = mining.get_deposit_state_bci(sv.target_deposit_id, now_ns)
                if dep_st is not None:
                    dep_obj, d_pos, d_vel = dep_st
                    if dep_obj.parent_body_id == node.primary_body_id:
                        return {
                            "kind": "ship",
                            "entity_kind": "science_survey",
                            "target_id": target_id,
                            "survey_id": sv_id,
                            "position_m": d_pos,
                            "velocity_mps": d_vel,
                            "q_wxyz": (1.0, 0.0, 0.0, 0.0),
                            "omega_rad_s": ZERO,
                        }
            # Open-orbit science survey point around target body (deterministic circular orbit)
            body = catalogue.bodies.get(sv.target_body_id)
            if sv.sponsor_station_id in catalogue.stations and catalogue.stations[sv.sponsor_station_id].parent_body_id == node.primary_body_id:
                st_sv = catalogue.station_state_bci(sv.sponsor_station_id, now_ns)
                v_dir = normalize(st_sv.velocity_mps, fallback=(0.0, 1.0, 0.0))
                s_pos = add(st_sv.position_m, scale(v_dir, 22_000.0))
                s_vel = tuple(st_sv.velocity_mps)
            elif body is not None:
                r_orb = float(body.radius_m) * 1.85 + 180_000.0
                v_orb = math.sqrt(float(body.gm_m3_s2) / max(1.0, r_orb)) if float(body.gm_m3_s2) > 0.0 else 0.0
                s_pos = (r_orb, 0.0, 0.0)
                s_vel = (0.0, v_orb, 0.0)
            else:
                return None
            return {
                "kind": "ship",
                "entity_kind": "science_survey",
                "target_id": target_id,
                "survey_id": sv_id,
                "position_m": s_pos,
                "velocity_mps": s_vel,
                "q_wxyz": (1.0, 0.0, 0.0, 0.0),
                "omega_rad_s": ZERO,
            }
        return None

    if target_id and target_id in catalogue.stations:
        st = catalogue.stations[target_id]
        if st.public_visible and st.parent_body_id == node.primary_body_id:
            bid = berth_id or (st.ports[0].berth_id if st.ports else "berth_alpha")
            if not any(p.berth_id == bid for p in st.ports) and st.ports:
                bid = st.ports[0].berth_id
            ps = catalogue.port_state_bci(target_id, bid, now_ns)
            st_sv = catalogue.station_state_bci(target_id, now_ns)
            return {
                "kind": "station",
                "target_id": target_id,
                "station_id": target_id,
                "berth_id": bid,
                "position_m": ps.position_m,
                "velocity_mps": ps.velocity_mps,
                "q_wxyz": ps.q_wxyz,
                "omega_rad_s": ps.omega_rad_s,
                "station_position_m": st_sv.position_m,
                "station_velocity_mps": st_sv.velocity_mps,
            }

    if target_id and scheduler_nodes and target_id in scheduler_nodes:
        other = scheduler_nodes[target_id]
        if other.ship_id != node.ship_id and other.fidelity != "DESTROYED" and other.primary_body_id == node.primary_body_id:
            return {
                "kind": "ship",
                "target_id": target_id,
                "position_m": other.position_m,
                "velocity_mps": other.velocity_mps,
                "q_wxyz": other.q_wxyz,
                "omega_rad_s": other.omega_rad_s,
            }

    if target_id and registry_records and target_id in registry_records:
        wrec = registry_records[target_id]
        if getattr(wrec, "kind", "") == "WRECK":
            w_body = str(wrec.manifest.get("primary_body_id") or wrec.frame_id.replace("BCI:", ""))
            if w_body == node.primary_body_id:
                w_pos = tuple(float(c) for c in wrec.manifest.get("position_m", [0.0, 0.0, 0.0]))
                w_vel = tuple(float(c) for c in wrec.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))
                return {
                    "kind": "ship",
                    "entity_kind": "wreck",
                    "target_id": target_id,
                    "position_m": w_pos,
                    "velocity_mps": w_vel,
                    "q_wxyz": (1.0, 0.0, 0.0, 0.0),
                    "omega_rad_s": ZERO,
                }

    if target_id and mining is not None and hasattr(mining, "get_deposit_state_bci"):
        dep_st = mining.get_deposit_state_bci(target_id, now_ns)
        if dep_st is not None:
            dep_obj, d_pos, d_vel = dep_st
            if dep_obj.parent_body_id == node.primary_body_id:
                return {
                    "kind": "ship",
                    "entity_kind": "deposit",
                    "target_id": target_id,
                    "position_m": d_pos,
                    "velocity_mps": d_vel,
                    "q_wxyz": (1.0, 0.0, 0.0, 0.0),
                    "omega_rad_s": ZERO,
                }

    # Fallback: nearest public station on primary_body_id
    best_d = math.inf
    best_sid: str | None = None
    for sid in sorted(catalogue.stations.keys()):
        st = catalogue.stations[sid]
        if not st.public_visible or st.parent_body_id != node.primary_body_id:
            continue
        sv = catalogue.station_state_bci(sid, now_ns)
        d = norm(sub(sv.position_m, node.position_m))
        if d < best_d:
            best_d = d
            best_sid = sid
    if best_sid is not None:
        st = catalogue.stations[best_sid]
        bid = berth_id or (st.ports[0].berth_id if st.ports else "berth_alpha")
        if not any(p.berth_id == bid for p in st.ports) and st.ports:
            bid = st.ports[0].berth_id
        ps = catalogue.port_state_bci(best_sid, bid, now_ns)
        st_sv = catalogue.station_state_bci(best_sid, now_ns)
        return {
            "kind": "station",
            "target_id": best_sid,
            "station_id": best_sid,
            "berth_id": bid,
            "position_m": ps.position_m,
            "velocity_mps": ps.velocity_mps,
            "q_wxyz": ps.q_wxyz,
            "omega_rad_s": ps.omega_rad_s,
            "station_position_m": st_sv.position_m,
            "station_velocity_mps": st_sv.velocity_mps,
        }
    return None


def compute_pu_local_assist(
    *,
    mode: str,
    node: HybridShipNode,
    catalogue: CelestialCatalogue,
    now_ns: int,
    target_id: str | None = None,
    berth_id: str | None = None,
    hold_q_wxyz: tuple[float, float, float, float] | None = None,
    scheduler_nodes: dict[str, HybridShipNode] | None = None,
    registry_records: dict[str, Any] | None = None,
    mining: Any | None = None,
    phase_b: Any | None = None,
    crew_g_band: str = DEFAULT_CREW_G_BAND,
    max_crew_g: float | None = None,
    countdown_remaining_s: float = 0.0,
    fallback_dir_bci: tuple[float, float, float] | None = None,
    burned_once: bool = False,
) -> AssistCommand:
    """Compute physical 60 Hz actuator commands for a PU local bridge assist mode."""
    mode_u = str(mode or "MANUAL").upper()
    if mode_u not in PU_ASSIST_MODES:
        return AssistCommand(phase="MANUAL")
    if node.fidelity == "DESTROYED":
        return AssistCommand(phase="FAULT", abort_reason="ship_destroyed")
    if node.fidelity == "DOCKED" and mode_u != "HOLD_ATTITUDE":
        return AssistCommand(phase="DOCKED", abort_reason="ship_is_docked")

    q_cur = tuple(node.q_wxyz)
    mass_kg = max(1.0, float(node.engineering.total_mass_kg))
    rcs_max_n = float(PROPULSION_PROFILES["rcs_hydrazine"].max_thrust_n)
    a_rcs_max = max(1e-4, rcs_max_n / mass_kg)
    f_main_max = node.profile.max_available_thrust_n(
        available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
        mass_kg=mass_kg,
        thermal_derate=node.engineering.thermal_derate(),
    )
    a_main_max = max(1e-4, f_main_max / mass_kg)
    ref = _resolve_reference_target(
        node, catalogue, now_ns,
        target_id=target_id, berth_id=berth_id, scheduler_nodes=scheduler_nodes,
        registry_records=registry_records, mining=mining, phase_b=phase_b,
    )
    eff_crew_g = resolve_crew_g_cap(crew_g_band=crew_g_band, max_crew_g=max_crew_g)
    if (
        mode_u == "RENDEZVOUS_TARGET"
        and ref is not None
        and str(ref.get("entity_kind") or ref.get("kind") or "") == "race_gate"
    ):
        # Dedicated racing/high-G hulls may pull up to their rated structural envelope through race gates (A6).
        hull_g = max(1.0, float(getattr(node.engineering, "max_safe_g", 1.0)))
        eff_crew_g = max(eff_crew_g, min(hull_g, 4.5))
    if bool(getattr(node.engineering, "g_loc_active", False)):
        eff_crew_g = min(eff_crew_g, max(0.1, float(getattr(node.engineering, "max_safe_g", 1.0))) * 0.25)
    a_crew_max = min(a_main_max, eff_crew_g * G0_MPS2)
    thr_crew_cap = clamp(a_crew_max / a_main_max, 0.0, 1.0)
    has_rcs = float(node.engineering.rcs_fuel_kg) > 1e-6
    has_main = float(node.engineering.main_fuel_kg) > 1e-6 and not bool(node.engineering.thermal_tripped)

    if mode_u == "HOLD_ATTITUDE":
        q_ref = hold_q_wxyz if hold_q_wxyz is not None else q_cur
        omega_b, err_deg = _slew_to_quat_body_omega(q_cur, q_ref)
        return AssistCommand(omega_body=omega_b, phase="HOLD" if err_deg <= 1.5 else "SLEW")

    if mode_u == "ALIGN_TARGET":
        if ref is None:
            return AssistCommand(phase="FAULT", abort_reason="no_target")
        los = sub(ref["position_m"], node.position_m)
        if norm(los) < 0.2:
            return AssistCommand(phase="TARGET_LOCKED")
        omega_b, err_deg = _slew_nose_to_dir_body_omega(q_cur, los)
        return AssistCommand(omega_body=omega_b, phase="TARGET_LOCKED" if err_deg <= 2.5 else "SLEW")

    ref_vel = ZERO
    if ref is not None:
        _vf, ref_vel, _tv = resolve_reference_velocity_frame(
            ship_pos=node.position_m,
            docked=(node.fidelity == "DOCKED"),
            target_kind=str(ref.get("kind", "")),
            target_pos=ref.get("position_m"),
            target_vel=ref.get("velocity_mps"),
            station_pos=ref.get("station_position_m"),
            station_vel=ref.get("station_velocity_mps"),
            berth_pos=ref.get("position_m") if ref.get("kind") == "station" else None,
            berth_vel=ref.get("velocity_mps") if ref.get("kind") == "station" else None,
        )
    rel_v = sub(node.velocity_mps, ref_vel)
    v_mag = norm(rel_v)

    if mode_u == "FLIP_RETROGRADE":
        if v_mag <= 0.12:
            return AssistCommand(phase="HOLD")
        retro_dir = scale(rel_v, -1.0 / v_mag)
        omega_b, err_deg = _slew_nose_to_dir_body_omega(q_cur, retro_dir)
        return AssistCommand(omega_body=omega_b, phase="RETRO_LOCKED" if err_deg <= 3.0 else "SLEW")

    if mode_u == "HARD_FLIP_BURN":
        if float(countdown_remaining_s or 0.0) > 1e-3:
            q_ref = hold_q_wxyz if hold_q_wxyz is not None else q_cur
            omega_b, _ = _slew_to_quat_body_omega(q_cur, q_ref)
            return AssistCommand(omega_body=omega_b, phase="BRACE")
        if not burned_once and v_mag <= 0.5 and fallback_dir_bci is not None:
            omega_b, err_deg = _slew_nose_to_dir_body_omega(
                q_cur, fallback_dir_bci, k_att=3.8, max_rate=MAX_HARD_FLIP_SLEW_RAD_S
            )
            if err_deg <= 3.0:
                return AssistCommand(phase="HOLD")
            return AssistCommand(omega_body=omega_b, phase="HARD_FLIP")
        if v_mag <= 0.08:
            return AssistCommand(phase="HOLD")
        if not has_rcs and not has_main:
            return AssistCommand(phase="FAULT", abort_reason="insufficient_propellant")
        retro_dir = scale(rel_v, -1.0 / v_mag)
        if v_mag > 1.25 and has_main:
            omega_b, err_deg = _slew_nose_to_dir_body_omega(
                q_cur, retro_dir, k_att=3.8, max_rate=MAX_HARD_FLIP_SLEW_RAD_S
            )
            thr_max_hard = min(1.0, thr_crew_cap)
            if err_deg > 10.0:
                return AssistCommand(throttle=0.0, omega_body=omega_b, phase="HARD_FLIP")
            thr = clamp((v_mag / 0.45) / a_main_max, min(0.20, thr_max_hard), thr_max_hard)
            return AssistCommand(throttle=thr, omega_body=omega_b, phase="HARD_BURN")
        if not has_rcs:
            return AssistCommand(phase="FAULT", abort_reason="insufficient_rcs_propellant")
        des_a = min(a_rcs_max, v_mag / 0.55)
        frac = clamp(des_a / a_rcs_max, 0.0, 1.0)
        rcs_body = rotate_inv(q_cur, scale(retro_dir, frac))
        return AssistCommand(rcs_body=rcs_body, phase="RCS_TRIM")

    if mode_u == "KILL_VELOCITY":
        if v_mag <= 0.05:
            return AssistCommand(phase="HOLD")
        if not has_rcs and not has_main:
            return AssistCommand(phase="FAULT", abort_reason="insufficient_propellant")
        retro_dir = scale(rel_v, -1.0 / v_mag)
        # Use main drive when relative speed exceeds 1.2 m/s and main fuel is available
        if v_mag > 1.2 and has_main:
            omega_b, err_deg = _slew_nose_to_dir_body_omega(q_cur, retro_dir)
            thr_max_kill = min(0.95, thr_crew_cap)
            thr = clamp((v_mag / 1.5) / a_main_max, min(0.08, thr_max_kill), thr_max_kill) if err_deg <= 12.0 else 0.0
            return AssistCommand(
                throttle=thr,
                omega_body=omega_b,
                phase="MAIN_BRAKE" if thr > 0.0 else "FLIP_BRAKE",
            )
        if not has_rcs:
            return AssistCommand(phase="FAULT", abort_reason="insufficient_rcs_propellant")
        # Fine proportional 6-DOF RCS braking along -rel_v (zero sign-reversal chatter!)
        des_a = min(a_rcs_max, v_mag / 0.85)
        frac = clamp(des_a / a_rcs_max, 0.0, 1.0)
        rcs_bci = scale(retro_dir, frac)
        rcs_body = rotate_inv(q_cur, rcs_bci)
        return AssistCommand(rcs_body=rcs_body, phase="RCS_BRAKE")

    if mode_u == "RENDEZVOUS_TARGET":
        if ref is None or not target_id or str(ref.get("target_id", "")) != str(target_id):
            return AssistCommand(phase="FAULT", abort_reason="no_rendezvous_target")
        tgt_pos = tuple(ref["position_m"])
        tgt_vel = tuple(ref["velocity_mps"])
        rel_p = sub(tgt_pos, node.position_m)
        dist_m = norm(rel_p)
        if dist_m > MAX_RENDEZVOUS_RANGE_M:
            return AssistCommand(phase="FAULT", abort_reason="target_too_far_for_rendezvous")
        if not has_rcs and not has_main:
            return AssistCommand(phase="FAULT", abort_reason="insufficient_propellant")

        # Determine safe mission-appropriate standoff distance by target type
        ent_kind = str(ref.get("entity_kind") or ref.get("kind") or "ship")
        standoff_m = 150.0
        if ent_kind == "deposit":
            standoff_m = 120.0  # Inside <= 250 m mining laser & <= 5 km prospect envelope
        elif ent_kind == "wreck":
            standoff_m = 80.0   # Inside <= 150 m grapple & salvage envelope
        elif ent_kind == "station":
            standoff_m = 250.0  # Safe approach point ready for DOCK_ALIGN
        elif ent_kind == "tender_standoff":
            standoff_m = 1_200.0  # Inside <= 2.5 km Orbital Tender shuttle standoff envelope
        elif ent_kind == "escort_convoy":
            standoff_m = 2_000.0  # Inside <= 15 km Convoy Escort formation umbrella
        elif ent_kind == "science_survey":
            standoff_m = 1_500.0  # Inside >= 10 km Deep-Sol Science Survey range
        elif ent_kind == "race_gate":
            standoff_m = 0.0  # High-speed fly-through checkpoint gate!
        else:
            rec_t = registry_records.get(str(target_id)) if registry_records else None
            if rec_t is not None and str(getattr(rec_t, "faction", "")).lower() == "pallas_syndicate":
                standoff_m = 2_500.0  # Inside railgun & torpedo weapon envelope without collision

        rel_v_t = sub(node.velocity_mps, tgt_vel)
        v_rel_mag = norm(rel_v_t)
        u_to_tgt = normalize(rel_p, fallback=(1.0, 0.0, 0.0))

        # High-speed fly-through arrival for 3D Slingshot Race Gates (zero dead-stop needed!)
        if ent_kind == "race_gate":
            gate_r = max(400.0, float(ref.get("gate_radius_m", 1_800.0)))
            if dist_m <= 0.72 * gate_r:
                omega_b, _ = _slew_nose_to_dir_body_omega(q_cur, u_to_tgt)
                return AssistCommand(omega_body=omega_b, phase="ON_STATION")

        # Desired hover point at `standoff_m` along the line from target back toward our ship
        wp_pos = tgt_pos if standoff_m <= 0.0 else sub(tgt_pos, scale(u_to_tgt, standoff_m))

        # Planetoid collision-avoidance clearance: arc smoothly around primary body if chord dips below 1.15 R
        body_obj = catalogue.bodies.get(node.primary_body_id)
        if body_obj is not None and float(body_obj.radius_m) > 0.0 and dist_m > 5_000.0:
            min_safe_r = float(body_obj.radius_m) * 1.16
            seg = sub(wp_pos, node.position_m)
            seg_len2 = dot(seg, seg)
            if seg_len2 > 1.0:
                t_closest = clamp(-dot(node.position_m, seg) / seg_len2, 0.0, 1.0)
                if 0.02 < t_closest < 0.98:
                    closest_pt = add(node.position_m, scale(seg, t_closest))
                    if norm(closest_pt) < min_safe_r:
                        r_mid = add(node.position_m, wp_pos)
                        side_dir = normalize(r_mid, fallback=(0.0, 0.0, 1.0))
                        if norm(r_mid) < 1.0:
                            side_dir = normalize(cross(seg, (0.0, 0.0, 1.0)), fallback=(0.0, 1.0, 0.0))
                        wp_pos = scale(side_dir, float(body_obj.radius_m) * 1.32)

        err_p = sub(wp_pos, node.position_m)
        err_d = norm(err_p)

        # Already safely on station!
        arrival_tolerance_m = 30.0 if ent_kind == "wreck" else max(45.0, 0.15 * standoff_m)
        if ent_kind != "race_gate" and abs(dist_m - standoff_m) <= arrival_tolerance_m and v_rel_mag <= 1.2:
            omega_b, _ = _slew_nose_to_dir_body_omega(q_cur, u_to_tgt)
            if v_rel_mag <= 0.18 and err_d <= 20.0:
                return AssistCommand(omega_body=omega_b, phase="ON_STATION")
            if has_rcs:
                v_des = scale(normalize(err_p, fallback=u_to_tgt), clamp(0.18 * err_d, 0.0, 1.2)) if err_d > 2.0 else ZERO
                a_cmd = scale(sub(v_des, rel_v_t), 1.0)
                a_m = norm(a_cmd)
                rcs_b = rotate_inv(q_cur, scale(a_cmd, clamp(a_m / a_rcs_max, 0.0, 1.0) / max(1e-9, a_m))) if a_m > 1e-4 else ZERO
                return AssistCommand(rcs_body=rcs_b, omega_body=omega_b, phase="ON_STATION")
            return AssistCommand(omega_body=omega_b, phase="ON_STATION")

        # Newtonian flip-and-burn closing speed profile with safe crew-G braking margin
        a_brake = max(0.15, 0.35 * a_crew_max)
        if ent_kind == "race_gate":
            race_v_max = min(5_500.0, max(1_800.0, 1_400.0 * eff_crew_g))
            a_race_turn = max(0.35, 0.55 * a_crew_max)
            v_cap = clamp(max(95.0, math.sqrt(max(0.0, 2.0 * a_race_turn * err_d))), 95.0, race_v_max)
        else:
            v_max_close = min(650.0, max(12.0, 0.30 * err_d))
            v_cap = clamp(math.sqrt(max(0.0, 2.0 * a_brake * err_d)), 0.0, v_max_close)
        v_des_rel = scale(normalize(err_p, fallback=u_to_tgt), v_cap) if err_d > 1.0 else ZERO
        dv_vec = sub(v_des_rel, rel_v_t)
        dv_mag = norm(dv_vec)

        if dv_mag > 1.1 and has_main:
            burn_dir = scale(dv_vec, 1.0 / dv_mag)
            omega_b, err_deg = _slew_nose_to_dir_body_omega(q_cur, burn_dir, k_att=2.6, max_rate=MAX_SLEW_RATE_RAD_S)
            thr_max_rv = min(0.95, thr_crew_cap)
            if err_deg > 14.0:
                return AssistCommand(throttle=0.0, omega_body=omega_b, phase="RENDEZVOUS_SLEW")
            a_req = min(dv_mag / 1.2, a_crew_max)
            thr = clamp(a_req / a_main_max, min(0.08, thr_max_rv), thr_max_rv)
            is_braking = dot(burn_dir, u_to_tgt) < 0.0
            return AssistCommand(
                throttle=thr,
                omega_body=omega_b,
                phase="RENDEZVOUS_BRAKE" if is_braking else "RENDEZVOUS_BURN",
            )

        omega_b, _ = _slew_nose_to_dir_body_omega(q_cur, u_to_tgt)
        if has_rcs and dv_mag > 0.05:
            a_cmd = min(a_rcs_max, dv_mag / 0.9)
            frac = clamp(a_cmd / a_rcs_max, 0.0, 1.0)
            rcs_body = rotate_inv(q_cur, scale(dv_vec, frac / dv_mag))
            return AssistCommand(rcs_body=rcs_body, omega_body=omega_b, phase="RENDEZVOUS_RCS")
        if ent_kind == "race_gate" or abs(dist_m - standoff_m) > max(45.0, 0.15 * standoff_m) or v_rel_mag > 1.2:
            return AssistCommand(omega_body=omega_b, phase="RENDEZVOUS_COAST")
        return AssistCommand(omega_body=omega_b, phase="ON_STATION")

    # DOCK_ALIGN: station-center-relative predictive intercept + rotating-port corridor alignment
    if ref is None or ref.get("kind") != "station":
        return AssistCommand(phase="FAULT", abort_reason="no_dock_station")
    st_id = str(ref["station_id"])
    b_id = str(ref["berth_id"])
    dist_now = norm(sub(node.position_m, ref["position_m"]))
    if dist_now > MAX_DOCK_ALIGN_RANGE_M:
        return AssistCommand(phase="FAULT", abort_reason="target_too_far_for_dock_align")
    if not has_rcs and not has_main:
        return AssistCommand(phase="FAULT", abort_reason="insufficient_propellant")

    metrics, ps_now, st_sv_now = evaluate_port_corridor(node, catalogue, st_id, b_id, now_ns)
    port_fwd_now = rotate(ps_now.q_wxyz, (1.0, 0.0, 0.0))
    rel_p_now = sub(node.position_m, ps_now.position_m)
    rel_v_now = sub(node.velocity_mps, ps_now.velocity_mps)
    vrel_now = norm(rel_v_now)
    axial_now = dot(rel_p_now, port_fwd_now)
    lat_vec_now = sub(rel_p_now, scale(port_fwd_now, axial_now))
    lat_now = norm(lat_vec_now)
    in_cone_now = axial_now >= 0.5 and lat_now <= max(2.8, 0.32 * max(0.0, axial_now) + 1.8)

    # Work in station-center inertial relative frame so orbital motion (~200 m/s) cancels identically!
    r_ship_st = sub(node.position_m, st_sv_now.position_m)
    v_ship_st = sub(node.velocity_mps, st_sv_now.velocity_mps)

    # Target point inside the capture cone slightly ahead of collar
    standoff_m = 3.5 if in_cone_now else max(12.0, min(28.0, max(axial_now, 12.0)))
    # Never flip away for main-drive intercept while already inside a valid latch corridor!
    use_intercept = (
        not metrics.get("corridor_ok")
        and (dist_now > 20.5 or vrel_now > 1.35 or not in_cone_now)
    )

    if use_intercept:
        t_lead = 0.0 if dist_now <= 26.0 else clamp(dist_now / max(3.5, min(10.0, vrel_now + 3.5)), 0.5, 4.0)
        if t_lead > 0.0:
            t_fut_ns = now_ns + int(round(t_lead * NS_PER_SECOND))
            ps_lead = catalogue.port_state_bci(st_id, b_id, t_fut_ns)
            st_lead = catalogue.station_state_bci(st_id, t_fut_ns)
        else:
            ps_lead = ps_now
            st_lead = st_sv_now
        r_port_st_lead = sub(ps_lead.position_m, st_lead.position_m)
        v_port_st_lead = sub(ps_lead.velocity_mps, st_lead.velocity_mps)
        lead_fwd = rotate(ps_lead.q_wxyz, (1.0, 0.0, 0.0))
        offset = scale(lead_fwd, standoff_m)
        # Arc around the station hub if the ship is behind the port plane.
        if axial_now < -4.0 and norm(r_ship_st) < 160.0:
            side_vec = sub(r_ship_st, scale(port_fwd_now, dot(r_ship_st, port_fwd_now)))
            side_dir = normalize(side_vec, fallback=rotate(ps_now.q_wxyz, (0.0, 1.0, 0.0)))
            lead_side = rotate(ps_lead.q_wxyz, rotate_inv(ps_now.q_wxyz, side_dir))
            offset = add(offset, scale(lead_side, 95.0))
        err_p = sub(add(r_port_st_lead, offset), r_ship_st)
        err_d = norm(err_p)
        a_brake = max(0.06, 0.30 * a_crew_max)
        v_cap = clamp(math.sqrt(max(0.0, 2.0 * a_brake * err_d)), 0.35, min(9.0, 0.35 * err_d + 0.35))
        # Match the rotating waypoint's velocity as well as the port's.
        v_wp = add(v_port_st_lead, cross(ps_lead.omega_rad_s, offset))
        v_des_st = add(v_wp, scale(normalize(err_p, fallback=lead_fwd), v_cap)) if err_d > 0.25 else v_wp
        dv_vec = sub(v_des_st, v_ship_st)
        dv_mag = norm(dv_vec)
        if dv_mag > 0.18:
            a_cmd_mag = min(dv_mag / 1.1, a_crew_max)
            if has_main and (not has_rcs or a_cmd_mag > 0.90 * a_rcs_max):
                burn_dir = scale(dv_vec, 1.0 / dv_mag)
                omega_b, err_deg = _slew_nose_to_dir_body_omega(q_cur, burn_dir)
                thr_max_dock = min(0.90, thr_crew_cap)
                thr = clamp(a_cmd_mag / a_main_max, min(0.06, thr_max_dock), thr_max_dock) if err_deg <= 14.0 else 0.0
                return AssistCommand(
                    throttle=thr,
                    omega_body=omega_b,
                    phase="INTERCEPT_BURN" if thr > 0.0 else "INTERCEPT_SLEW",
                )
        # Keep tracking the intercept waypoint when RCS can supply the correction.
        # A small velocity error alone does not put the ship on the final approach.
        omega_b, _ = _slew_to_quat_body_omega(q_cur, ps_now.q_wxyz, omega_ff_bci=ps_now.omega_rad_s)
        rcs = scale(normalize(dv_vec), min(1.0, dv_mag / (1.1 * a_rcs_max))) if has_rcs and dv_mag > 1e-4 else ZERO
        return AssistCommand(rcs_body=rotate_inv(q_cur, rcs), omega_body=omega_b, phase="INTERCEPT_TRIM")

    # Final proximity collar alignment: match rotating port orientation + centripetal feed-forward + RCS hover
    omega_b, att_err_deg = _slew_to_quat_body_omega(
        q_cur,
        ps_now.q_wxyz,
        omega_ff_bci=ps_now.omega_rad_s,
        k_att=2.6,
    )
    hover_pos = add(ps_now.position_m, scale(port_fwd_now, 4.0))
    pos_err = sub(hover_pos, node.position_m)
    err_d = norm(pos_err)
    v_cap = clamp(0.20 * err_d, 0.0, 1.1)
    v_rel_des = scale(normalize(pos_err, fallback=port_fwd_now), v_cap) if err_d > 0.08 else ZERO
    a_fb = scale(sub(v_rel_des, rel_v_now), 1.0 / 1.0)
    # Exact centripetal acceleration of the rotating port collar around station center
    r_port_st = sub(ps_now.position_m, st_sv_now.position_m)
    a_cent = cross(ps_now.omega_rad_s, cross(ps_now.omega_rad_s, r_port_st))
    a_tot = add(a_fb, a_cent)
    a_mag = norm(a_tot)

    rcs_body = ZERO
    if has_rcs and a_mag > 1e-4:
        frac = clamp(a_mag / a_rcs_max, 0.0, 1.0)
        rcs_body = rotate_inv(q_cur, scale(a_tot, frac / a_mag))

    if metrics.get("corridor_ok"):
        phase = "READY_TO_LATCH"
    elif att_err_deg > 12.0:
        phase = "COLLAR_ALIGN"
    else:
        phase = "FINAL_APPROACH"
    return AssistCommand(rcs_body=rcs_body, omega_body=omega_b, phase=phase)
