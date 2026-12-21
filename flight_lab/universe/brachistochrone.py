"""Epstein Inertial Fusion Torch Brachistochrone Flip-and-Burn planner (PU-19, ADR-093)."""
from __future__ import annotations

import math
import time
import uuid
from typing import Any

from ..motion import ZERO, add, cross, dot, norm, normalize, scale, sub
from .astrodynamics import (
    effective_navigation_radius_m,
    light_delay_seconds,
    multi_body_accel_bci,
    orbital_elements,
    propagate_universal,
)
from .clock import NS_PER_SECOND
from .crew_envelope import (
    DEFAULT_CREW_G_BAND,
    max_sustained_high_g_duration_s,
    normalize_crew_g_band,
    resolve_crew_g_cap,
)
from .ephemeris import CelestialCatalogue
from .frames import SOL_ICRF, StateVector
from .interplanetary import (
    VALID_ARRIVAL_MODES,
    compute_alternate_stations,
    lowest_common_body_ancestor,
)
from .propulsion import (
    C_MPS,
    G0_MPS2,
    check_non_relativistic,
    propellant_required_kg,
)
from .scheduler import HybridShipNode

# Strictly below NON_RELATIVISTIC_SPEED_LIMIT_MPS (0.01 c) with margin for orbital speeds
MAX_BRACHISTOCHRONE_CRUISE_SPEED_MPS = 0.0082 * C_MPS  # ~2,458 km/s

# Profile table: (nominal_accel_g, max_torch_tof_s, label)
BRACHISTOCHRONE_PROFILE_SPECS: dict[str, tuple[float, float, str]] = {
    "FAST": (1.0, 16.0 * 86_400.0, "1.0G HARD BURN"),
    "BALANCED": (0.3, 26.0 * 86_400.0, "0.3G CRUISE"),
    "LOW_G": (0.1, 40.0 * 86_400.0, "0.1G ECONOMY"),
}

FLIP_SLEW_DURATION_S = 30.0
PRE_BURN_ALIGN_S = 15.0
ACCEL_HEADROOM_FRAC = 0.04   # Keep planned accel 4% below crew cap for mass/gravity smoothing
BRAKING_RESERVE_FRAC = 0.14  # Reserve 14% acceleration headroom on braking leg strictly inside approved crew cap


def _target_state_in_frame(
    catalogue: CelestialCatalogue,
    *,
    dest_station_id: str | None,
    dest_berth_id: str | None,
    dest_body_id: str,
    target_frame: str,
    epoch_ns: int,
    staging_orbit_r_m: float,
    approach_dir_hint: tuple[float, float, float] = (1.0, 0.0, 0.0),
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Return authoritative (position_m, velocity_mps) of target station/port or body staging point in `target_frame`."""
    if dest_station_id is not None and dest_station_id in catalogue.stations:
        st = catalogue.stations[dest_station_id]
        if dest_berth_id and any(p.berth_id == dest_berth_id for p in st.ports):
            sv_bci = catalogue.port_state_bci(dest_station_id, dest_berth_id, epoch_ns)
        else:
            sv_bci = catalogue.station_state_bci(dest_station_id, epoch_ns)
        sv_f = catalogue.frames.transform(sv_bci, target_frame)
        return sv_f.position_m, sv_f.velocity_mps

    # Body-only ORBIT / FLYBY: circular staging point at staging_orbit_r_m on approach limb
    b_spec = catalogue.bodies[dest_body_id]
    u_rad = normalize(approach_dir_hint, fallback=(1.0, 0.0, 0.0))
    z_ref = (0.0, 0.0, 1.0) if abs(dot(u_rad, (0.0, 0.0, 1.0))) < 0.92 else (0.0, 1.0, 0.0)
    u_tan = normalize(cross(z_ref, u_rad), fallback=(0.0, 1.0, 0.0))
    r_orb = max(b_spec.radius_m * 1.45, float(staging_orbit_r_m))
    v_circ = math.sqrt(max(1.0, b_spec.gm_m3_s2) / r_orb)
    sv_bci = StateVector(
        f"BCI:{dest_body_id}",
        int(epoch_ns),
        scale(u_rad, r_orb),
        scale(u_tan, v_circ),
    )
    sv_f = catalogue.frames.transform(sv_bci, target_frame)
    return sv_f.position_m, sv_f.velocity_mps


def _ship_departure_state_in_frame(
    catalogue: CelestialCatalogue,
    node: HybridShipNode,
    target_frame: str,
    t_ign_ns: int,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Return ship (position_m, velocity_mps) at ignition epoch `t_ign_ns` in `target_frame`."""
    t_dep_ns = max(int(node.epoch_ns), int(t_ign_ns) - int(round(PRE_BURN_ALIGN_S * NS_PER_SECOND)))
    if node.fidelity == "DOCKED" and node.docked_station_id and node.docked_berth_id:
        st_sv = catalogue.station_state_bci(node.docked_station_id, t_dep_ns)
        ps_dep = catalogue.port_state_bci(node.docked_station_id, node.docked_berth_id, t_dep_ns)
        out_dir = normalize(sub(ps_dep.position_m, st_sv.position_m), fallback=(1.0, 0.0, 0.0))
        v_undock = add(ps_dep.velocity_mps, scale(out_dir, 0.1))
        mu_src = catalogue.bodies[node.primary_body_id].gm_m3_s2
        pr = propagate_universal(ps_dep.position_m, v_undock, PRE_BURN_ALIGN_S, mu_src)
        r_bci, v_bci = (pr.r, pr.v) if pr.ok else (ps_dep.position_m, v_undock)
        sv_f = catalogue.frames.transform(
            StateVector(f"BCI:{node.primary_body_id}", int(t_ign_ns), r_bci, v_bci),
            target_frame,
        )
        return sv_f.position_m, sv_f.velocity_mps

    dt_s = max(0.0, (int(t_ign_ns) - int(node.epoch_ns)) / float(NS_PER_SECOND))
    if dt_s > 1e-6:
        mu_src = catalogue.bodies[node.primary_body_id].gm_m3_s2
        pr = propagate_universal(node.position_m, node.velocity_mps, dt_s, mu_src)
        r_bci, v_bci = (pr.r, pr.v) if pr.ok else (node.position_m, node.velocity_mps)
    else:
        r_bci, v_bci = node.position_m, node.velocity_mps
    sv_f = catalogue.frames.transform(
        StateVector(f"BCI:{node.primary_body_id}", int(t_ign_ns), r_bci, v_bci),
        target_frame,
    )
    return sv_f.position_m, sv_f.velocity_mps


def _chord_clearance_offset(
    r0: tuple[float, float, float],
    r1: tuple[float, float, float],
    v0: tuple[float, float, float],
    body_radius_m: float,
) -> tuple[float, float, float]:
    """Compute a perpendicular limb-clearance offset if straight chord r0->r1 grazes central body."""
    d = sub(r1, r0)
    d2 = dot(d, d)
    if d2 <= 1.0 or body_radius_m <= 0.0:
        return ZERO
    t_cl = max(0.0, min(1.0, -dot(r0, d) / d2))
    closest = add(r0, scale(d, t_cl))
    r_min = norm(closest)
    safe_r = body_radius_m * 1.28
    if r_min >= safe_r:
        return ZERO
    u_ch = normalize(d, fallback=(1.0, 0.0, 0.0))
    # Prefer prograde side of the chord so we bend cleanly with orbital motion
    v_perp = sub(v0, scale(u_ch, dot(v0, u_ch)))
    if norm(v_perp) > 1e-3:
        n_dir = normalize(v_perp)
    elif norm(closest) > 1.0:
        n_dir = normalize(closest)
    else:
        z_ref = (0.0, 0.0, 1.0) if abs(dot(u_ch, (0.0, 0.0, 1.0))) < 0.9 else (0.0, 1.0, 0.0)
        n_dir = normalize(cross(z_ref, u_ch), fallback=(0.0, 1.0, 0.0))
    lift_m = max(safe_r - r_min + 0.15 * body_radius_m, 0.25 * body_radius_m)
    return scale(n_dir, lift_m)


def _sample_brachistochrone_trajectory(
    *,
    r0: tuple[float, float, float],
    v0: tuple[float, float, float],
    v_mid: tuple[float, float, float],
    v_arr: tuple[float, float, float],
    t_ign_ns: int,
    t_accel_s: float,
    t_coast_s: float,
    t_flip_s: float,
    t_brake_s: float,
    frame_label: str,
    clearance_offset: tuple[float, float, float] = ZERO,
    n_points: int = 36,
) -> tuple[list[dict[str, Any]], tuple[float, float, float]]:
    """Sample piecewise ACCEL -> [COAST] -> FLIP -> BRAKE curve in `frame_label` and return exact flip midpoint."""
    a1 = scale(sub(v_mid, v0), 1.0 / max(1e-6, t_accel_s))
    a2 = scale(sub(v_arr, v_mid), 1.0 / max(1e-6, t_brake_s))
    t_tot = t_accel_s + t_coast_s + t_flip_s + t_brake_s
    t_flip_mid = t_accel_s + t_coast_s + 0.5 * t_flip_s

    def _eval(t: float) -> tuple[tuple[float, float, float], tuple[float, float, float], str]:
        if t <= t_accel_s:
            r = add(add(r0, scale(v0, t)), scale(a1, 0.5 * t * t))
            v = add(v0, scale(a1, t))
            phase = "ACCEL"
        elif t <= t_accel_s + t_coast_s + t_flip_s:
            r_end1 = add(add(r0, scale(v0, t_accel_s)), scale(a1, 0.5 * t_accel_s * t_accel_s))
            dt_c = t - t_accel_s
            r = add(r_end1, scale(v_mid, dt_c))
            v = v_mid
            phase = "COAST" if dt_c < t_coast_s else "FLIP"
        else:
            r_end1 = add(add(r0, scale(v0, t_accel_s)), scale(a1, 0.5 * t_accel_s * t_accel_s))
            r_endc = add(r_end1, scale(v_mid, t_coast_s + t_flip_s))
            dt_b = min(t_brake_s, t - (t_accel_s + t_coast_s + t_flip_s))
            r = add(add(r_endc, scale(v_mid, dt_b)), scale(a2, 0.5 * dt_b * dt_b))
            v = add(v_mid, scale(a2, dt_b))
            phase = "BRAKE"
        # Smooth sinusoidal limb-clearance arch peaking at midpoint if central body obstructs direct chord
        if norm(clearance_offset) > 1.0 and t_tot > 1e-6:
            arch = math.sin(math.pi * max(0.0, min(1.0, t / t_tot)))
            r = add(r, scale(clearance_offset, arch))
        return r, v, phase

    flip_pos, _, _ = _eval(t_flip_mid)
    times = sorted(
        set(
            [t_tot * (k / max(1, n_points)) for k in range(n_points + 1)]
            + [t_accel_s, t_flip_mid, t_accel_s + t_coast_s + t_flip_s]
        )
    )
    # Keep total sample count bounded <= 40
    if len(times) > 40:
        stride = max(1, len(times) // 38)
        times = sorted(set(times[::stride] + [0.0, t_flip_mid, t_tot]))

    samples: list[dict[str, Any]] = []
    for t in times:
        r_t, v_t, ph = _eval(t)
        samples.append({
            "epoch_ns": str(t_ign_ns + int(round(t * NS_PER_SECOND))),
            "frame_id": frame_label,
            "phase": ph,
            "r_m": [round(c, 2) for c in r_t],
            "v_mps": [round(c, 4) for c in v_t],
        })
    return samples, flip_pos


def _rk4_gravity_step(
    catalogue: CelestialCatalogue,
    lca_body: str,
    r: tuple[float, float, float],
    v: tuple[float, float, float],
    t_ns: int,
    dt_s: float,
    a_thr: tuple[float, float, float],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Single 4th-order Runge-Kutta step under multi-body gravity + thrust acceleration in `lca_body` frame."""
    def _acc(t_off: float, r_x: tuple[float, float, float]) -> tuple[float, float, float]:
        ag = multi_body_accel_bci(r_x, lca_body, t_ns + int(round(t_off * NS_PER_SECOND)), catalogue)
        return add(ag, a_thr)

    k1_r = v
    k1_v = _acc(0.0, r)
    half = 0.5 * dt_s
    r2 = add(r, scale(k1_r, half))
    v2 = add(v, scale(k1_v, half))
    k2_r = v2
    k2_v = _acc(half, r2)
    r3 = add(r, scale(k2_r, half))
    v3 = add(v, scale(k2_v, half))
    k3_r = v3
    k3_v = _acc(half, r3)
    r4 = add(r, scale(k3_r, dt_s))
    v4 = add(v, scale(k3_v, dt_s))
    k4_r = v4
    k4_v = _acc(dt_s, r4)

    r_nxt = add(r, scale(add(add(k1_r, scale(add(k2_r, k3_r), 2.0)), k4_r), dt_s / 6.0))
    v_nxt = add(v, scale(add(add(k1_v, scale(add(k2_v, k3_v), 2.0)), k4_v), dt_s / 6.0))
    return r_nxt, v_nxt


def _simulate_brachistochrone_trajectory(
    *,
    catalogue: CelestialCatalogue,
    lca_body: str,
    src_body: str,
    dst_body: str,
    frame_label: str,
    r0: tuple[float, float, float],
    v0: tuple[float, float, float],
    m0_kg: float,
    dry_mass_kg: float,
    ve_mps: float,
    f_max_n: float,
    actual_g: float,
    t_ign_ns: int,
    t_accel_s: float,
    t_coast_s: float,
    t_flip_s: float,
    t_brake_s: float,
    t_s_brake_end_ns: int,
    dest_station_id: str | None,
    dest_berth_id: str | None,
    staging_orbit_r_m: float,
    arrival_mode: str,
    clearance_offset: tuple[float, float, float] = ZERO,
    u_acc_fallback: tuple[float, float, float] = (1.0, 0.0, 0.0),
) -> tuple[list[dict[str, Any]], tuple[float, float, float], int]:
    """Fast gravity-integrated closed-loop Brachistochrone trajectory rollout matching autonomy execution."""
    cross_body = (src_body != dst_body)
    mu_lca = catalogue.bodies[lca_body].gm_m3_s2
    b_dst_spec = catalogue.bodies[dst_body]
    r_cap_orbit = max(b_dst_spec.radius_m * 1.45, float(staging_orbit_r_m))
    r_nav_dst = effective_navigation_radius_m(catalogue, dst_body)
    t_s_flip_end_ns = t_ign_ns + int(round((t_accel_s + t_coast_s + t_flip_s) * NS_PER_SECOND))
    v_speed_cap = 0.0086 * C_MPS
    a_crew_cap = max(0.05, float(actual_g)) * G0_MPS2

    def _target_for_guidance(
        r_ship_f: tuple[float, float, float],
        v_ship_f: tuple[float, float, float],
        t_cur_ns: int,
        t_eval_ns: int,
        lead_s: float,
        target_frame: str,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        if dest_station_id is not None and dest_station_id in catalogue.stations:
            st = catalogue.stations[dest_station_id]
            b_d = catalogue.bodies.get(st.parent_body_id)
            t_orb_st = (
                2.0 * math.pi * math.sqrt((st.elements.a_m ** 3) / max(1.0, b_d.gm_m3_s2))
                if (b_d is not None and st.elements is not None)
                else 1e9
            )
            if lead_s > 0.20 * t_orb_st and st.parent_body_id != catalogue.root_body_id and b_d is not None:
                sv_ship_d = catalogue.frames.transform(
                    StateVector(frame_label, t_cur_ns, r_ship_f, v_ship_f),
                    f"BCI:{st.parent_body_id}",
                )
                u_rad = normalize(sv_ship_d.position_m, fallback=(1.0, 0.0, 0.0))
                z_ref = (0.0, 0.0, 1.0) if abs(dot(u_rad, (0.0, 0.0, 1.0))) < 0.92 else (0.0, 1.0, 0.0)
                u_tan = normalize(cross(z_ref, u_rad), fallback=(0.0, 1.0, 0.0))
                r_orb = max(b_d.radius_m * 1.15, float(st.elements.a_m))
                v_circ = math.sqrt(max(1.0, b_d.gm_m3_s2) / r_orb)
                sv_sm = StateVector(
                    f"BCI:{st.parent_body_id}", int(t_eval_ns), scale(u_rad, r_orb), scale(u_tan, v_circ)
                )
                sv_out = catalogue.frames.transform(sv_sm, target_frame)
                return sv_out.position_m, sv_out.velocity_mps
            if dest_berth_id and any(p.berth_id == dest_berth_id for p in st.ports):
                sv_bci = catalogue.port_state_bci(dest_station_id, dest_berth_id, t_eval_ns)
            else:
                sv_bci = catalogue.station_state_bci(dest_station_id, t_eval_ns)
            sv_out = catalogue.frames.transform(sv_bci, target_frame)
            return sv_out.position_m, sv_out.velocity_mps
        sv_ship_d = catalogue.frames.transform(
            StateVector(frame_label, t_cur_ns, r_ship_f, v_ship_f),
            f"BCI:{dst_body}",
        )
        u_rad = normalize(sv_ship_d.position_m, fallback=(1.0, 0.0, 0.0))
        z_ref = (0.0, 0.0, 1.0) if abs(dot(u_rad, (0.0, 0.0, 1.0))) < 0.92 else (0.0, 1.0, 0.0)
        u_tan = normalize(cross(z_ref, u_rad), fallback=(0.0, 1.0, 0.0))
        r_orb = max(b_dst_spec.radius_m * 1.45, float(staging_orbit_r_m))
        v_circ = math.sqrt(max(1.0, b_dst_spec.gm_m3_s2) / r_orb)
        sv_out = catalogue.frames.transform(
            StateVector(f"BCI:{dst_body}", int(t_eval_ns), scale(u_rad, r_orb), scale(u_tan, v_circ)),
            target_frame,
        )
        return sv_out.position_m, sv_out.velocity_mps

    raw_pts: list[tuple[int, str, tuple[float, float, float], tuple[float, float, float]]] = []
    pinned_indices: set[int] = {0}

    r_cur, v_cur = r0, v0
    m_cur = max(1.0, float(m0_kg))
    t_cur = int(t_ign_ns)
    raw_pts.append((t_cur, "ACCEL", r_cur, v_cur))

    # 1. ACCEL leg (mirrors autonomy._execute_brachistochrone_accel_chunk)
    accel_dts: list[float] = []
    if cross_body and t_accel_s > 600.0:
        # Fine initial steps to accurately integrate escape from origin gravity well, then ~3600s steering cadence
        rem_a = float(t_accel_s)
        for init_dt in (60.0, 120.0, 240.0, 480.0, 960.0, 1_800.0, 1_800.0, 1_800.0, 1_800.0):
            if rem_a <= init_dt * 1.5:
                break
            accel_dts.append(init_dt)
            rem_a -= init_dt
        n_rem = max(16, min(64, int(math.ceil(rem_a / 3_600.0))))
        for _ in range(n_rem):
            accel_dts.append(rem_a / n_rem)
    else:
        n_acc = max(10, min(28, int(math.ceil(t_accel_s / 15.0))))
        for _ in range(n_acc):
            accel_dts.append(t_accel_s / n_acc)

    t_acc_el = 0.0
    for dt_s in accel_dts:
        if dt_s <= 1e-6:
            continue
        t1_rem = max(1.0, t_accel_s - t_acc_el)
        r_t, v_t = _target_for_guidance(
            r_cur, v_cur, t_cur, t_s_brake_end_ns,
            lead_s=max(0.0, (t_s_brake_end_ns - t_cur) / float(NS_PER_SECOND)),
            target_frame=frame_label,
        )
        t_accel_end_ns = t_cur + int(round(t1_rem * NS_PER_SECOND))
        t_cf = max(0.0, (t_s_flip_end_ns - t_accel_end_ns) / float(NS_PER_SECOND))
        t_brk = max(10.0, (t_s_brake_end_ns - t_s_flip_end_ns) / float(NS_PER_SECOND))
        denom = max(1.0, 0.5 * t1_rem + t_cf + 0.5 * t_brk)
        dr_total = sub(r_t, r_cur)
        t_g_eff = min(t1_rem + t_cf + t_brk, 900.0 if lca_body != catalogue.root_body_id else 14.0 * 86_400.0)
        rs_m = max(1.0, norm(r_cur))
        rt_m = max(1.0, norm(r_t))
        a_g_s = scale(r_cur, -mu_lca / (rs_m ** 3))
        a_g_t = scale(r_t, -mu_lca / (rt_m ** 3))
        dr_grav = scale(add(a_g_s, a_g_t), 0.25 * t_g_eff * t_g_eff)
        v_mid_star = scale(
            sub(sub(sub(dr_total, scale(v_cur, 0.5 * t1_rem)), scale(v_t, 0.5 * t_brk)), dr_grav),
            1.0 / denom,
        )
        if norm(clearance_offset) > 1.0:
            v_mid_star = add(v_mid_star, scale(clearance_offset, 1.0 / max(30.0, 0.5 * (t1_rem + t_cf + t_brk))))
        vm_mag = norm(v_mid_star)
        if vm_mag > v_speed_cap:
            v_mid_star = scale(v_mid_star, v_speed_cap / vm_mag)
        dv_need = sub(v_mid_star, v_cur)
        dv_need_mag = norm(dv_need)
        a_req = dv_need_mag / max(1.0, t1_rem)
        u_dir = normalize(dv_need, fallback=u_acc_fallback)
        # Local limb clearance guard on low-orbit departure
        if src_body != catalogue.root_body_id:
            sv_src = catalogue.frames.transform(StateVector(frame_label, t_cur, r_cur, v_cur), f"BCI:{src_body}")
            b_src = catalogue.bodies[src_body]
            if norm(sv_src.position_m) < b_src.radius_m * 1.32:
                r_hat = normalize(sv_src.position_m, fallback=(1.0, 0.0, 0.0))
                rd = dot(u_dir, r_hat)
                if rd < -0.05:
                    u_dir = normalize(add(u_dir, scale(r_hat, -rd + 0.12)), fallback=normalize(sv_src.velocity_mps))
        a_cap_now = min(f_max_n / max(1.0, m_cur), a_crew_cap)
        a_mag = 0.0 if dv_need_mag <= 0.5 else min(a_cap_now, a_req)
        a_thr = scale(u_dir, a_mag)
        # Sub-step large interplanetary RK4 segments so solar curvature stays exact
        n_sub = 2 if dt_s > 6_000.0 else 1
        sub_dt = dt_s / n_sub
        for _ in range(n_sub):
            r_cur, v_cur = _rk4_gravity_step(catalogue, lca_body, r_cur, v_cur, t_cur, sub_dt, a_thr)
            t_cur += int(round(sub_dt * NS_PER_SECOND))
            if a_mag > 0.0 and ve_mps > 1.0:
                m_cur = max(dry_mass_kg, m_cur - (m_cur * a_mag / ve_mps) * sub_dt)
        t_acc_el += dt_s
        raw_pts.append((t_cur, "ACCEL", r_cur, v_cur))

    pinned_indices.add(len(raw_pts) - 1)

    # 2. COAST leg (pure multi-body gravity)
    if t_coast_s > 1e-6:
        n_c = max(4, min(10, int(math.ceil(t_coast_s / 36_000.0))))
        dt_c = t_coast_s / n_c
        for _ in range(n_c):
            r_cur, v_cur = _rk4_gravity_step(catalogue, lca_body, r_cur, v_cur, t_cur, dt_c, ZERO)
            t_cur += int(round(dt_c * NS_PER_SECOND))
            raw_pts.append((t_cur, "COAST", r_cur, v_cur))
        pinned_indices.add(len(raw_pts) - 1)

    # 3. FLIP leg (2 exact half-steps -> exact start-of-flip, mid-turn flip_point_m, start-of-braking)
    if t_flip_s > 1e-6:
        raw_pts.append((t_cur, "FLIP", r_cur, v_cur))
        pinned_indices.add(len(raw_pts) - 1)
        half_flip = 0.5 * t_flip_s
        r_cur, v_cur = _rk4_gravity_step(catalogue, lca_body, r_cur, v_cur, t_cur, half_flip, ZERO)
        t_cur += int(round(half_flip * NS_PER_SECOND))
        flip_pos = r_cur
        raw_pts.append((t_cur, "FLIP", r_cur, v_cur))
        pinned_indices.add(len(raw_pts) - 1)
        r_cur, v_cur = _rk4_gravity_step(catalogue, lca_body, r_cur, v_cur, t_cur, half_flip, ZERO)
        t_cur += int(round(half_flip * NS_PER_SECOND))
        raw_pts.append((t_cur, "BRAKE", r_cur, v_cur))
        pinned_indices.add(len(raw_pts) - 1)
    else:
        flip_pos = r_cur
        raw_pts.append((t_cur, "BRAKE", r_cur, v_cur))
        pinned_indices.add(len(raw_pts) - 1)

    # 4. BRAKE leg (mirrors autonomy._execute_brachistochrone_brake_chunk)
    t_brake_el = 0.0
    max_brake_sim_s = max(t_brake_s * 1.18, t_brake_s + 60.0)
    in_dst = (not cross_body)
    for _step in range(56):
        if t_brake_el >= max_brake_sim_s - 1e-6:
            break
        if cross_body and not in_dst:
            sv_d_chk = catalogue.frames.transform(StateVector(frame_label, t_cur, r_cur, v_cur), f"BCI:{dst_body}")
            if norm(sv_d_chk.position_m) <= r_nav_dst * 0.96:
                in_dst = True

        g_frame = f"BCI:{dst_body}" if in_dst else frame_label
        g_body_id = dst_body if in_dst else lca_body
        sv_s = catalogue.frames.transform(StateVector(frame_label, t_cur, r_cur, v_cur), g_frame)
        h_st_hat: tuple[float, float, float] = (0.0, 0.0, 1.0)
        if cross_body and in_dst:
            if dest_station_id and dest_station_id in catalogue.stations:
                sv_st_pl = catalogue.station_state_bci(dest_station_id, t_cur)
                h_raw = cross(sv_st_pl.position_m, sv_st_pl.velocity_mps)
                if norm(h_raw) > 1e-3:
                    h_st_hat = normalize(h_raw)
            r_in_pl = sub(sv_s.position_m, scale(h_st_hat, dot(sv_s.position_m, h_st_hat)))
            if norm(r_in_pl) < 1e-3:
                ref_ax = (1.0, 0.0, 0.0) if abs(dot(h_st_hat, (1.0, 0.0, 0.0))) < 0.9 else (0.0, 1.0, 0.0)
                r_in_pl = cross(h_st_hat, ref_ax)
            u_rad_c = normalize(r_in_pl, fallback=(1.0, 0.0, 0.0))
            u_tan_c = normalize(cross(h_st_hat, u_rad_c), fallback=(0.0, 1.0, 0.0))
            r_stage_c = max(r_cap_orbit * 1.35, b_dst_spec.radius_m * 1.85)
            v_circ_c = math.sqrt(max(1.0, b_dst_spec.gm_m3_s2) / r_stage_c)
            if norm(sv_s.position_m) > r_stage_c * 1.45:
                u_limb_c = normalize(add(scale(u_rad_c, 0.45), scale(u_tan_c, 0.89)), fallback=u_tan_c)
                r_t = scale(u_limb_c, r_stage_c)
                v_t = scale(normalize(cross(h_st_hat, u_limb_c), fallback=u_tan_c), v_circ_c)
            else:
                r_t = scale(u_rad_c, r_stage_c)
                v_t = scale(u_tan_c, v_circ_c)
        else:
            r_t, v_t = _target_for_guidance(r_cur, v_cur, t_cur, t_cur, 0.0, g_frame)

        dr = sub(r_t, sv_s.position_m)
        dist = norm(dr)
        v_rel = sub(sv_s.velocity_mps, v_t)
        v_rel_mag = norm(v_rel)

        # Capture exit checks matching autonomy.py
        if in_dst:
            if cross_body:
                if arrival_mode == "FLYBY":
                    if norm(sv_s.position_m) <= max(r_cap_orbit * 3.0, 80_000.0):
                        break
                else:
                    el_cap = orbital_elements(sv_s.position_m, sv_s.velocity_mps, b_dst_spec.gm_m3_s2)
                    r_now_d = norm(sv_s.position_m)
                    h_ship_v = cross(sv_s.position_m, sv_s.velocity_mps)
                    h_align = dot(normalize(h_ship_v, fallback=ZERO), h_st_hat) if norm(h_ship_v) > 1e-3 else 0.0
                    if (
                        el_cap.specific_energy_j_kg < 0.0
                        and el_cap.eccentricity < 0.45
                        and el_cap.periapsis_m > b_dst_spec.radius_m * 1.15
                        and h_align >= 0.92
                        and r_now_d <= max(r_cap_orbit * 2.4, b_dst_spec.radius_m * 2.5)
                    ):
                        break
            elif dest_station_id is not None:
                if dist <= 1_800.0 and v_rel_mag <= 8.0:
                    break
            elif arrival_mode == "FLYBY":
                if dist <= max(staging_orbit_r_m * 1.4, 50_000.0):
                    break
            else:
                if dist <= max(staging_orbit_r_m * 0.25, 25_000.0) and v_rel_mag <= 35.0:
                    break

        a_ctrl_max = min(f_max_n / max(1.0, m_cur), a_crew_cap)
        a_nom = a_ctrl_max
        if not in_dst and dist > 100_000.0:
            t_go = max(60.0, min(45.0 * 86_400.0, (2.0 * dist) / max(v_rel_mag, 50.0)))
            r_lead, v_lead = r_t, v_t
            for _ in range(2):
                if g_frame == SOL_ICRF:
                    b_sv = catalogue.body_state_sol(dst_body, t_cur + int(round(t_go * NS_PER_SECOND)))
                    u_app = normalize(sub(sv_s.position_m, b_sv.position_m), fallback=(1.0, 0.0, 0.0))
                    z_ref_l = (0.0, 0.0, 1.0) if abs(dot(u_app, (0.0, 0.0, 1.0))) < 0.92 else (0.0, 1.0, 0.0)
                    u_limb_l = normalize(cross(z_ref_l, u_app), fallback=(0.0, 1.0, 0.0))
                    r_standoff = max(r_cap_orbit * 1.6, b_dst_spec.radius_m * 2.8)
                    r_lead = add(b_sv.position_m, scale(u_limb_l, r_standoff))
                    v_lead = b_sv.velocity_mps
                else:
                    r_lead, v_lead = _target_for_guidance(
                        r_cur, v_cur, t_cur, t_cur + int(round(t_go * NS_PER_SECOND)), t_go, g_frame
                    )
                dr_lead_rel = sub(sub(r_lead, sv_s.position_m), scale(v_lead, t_go))
                v_lead_rel = norm(sub(sv_s.velocity_mps, v_lead))
                t_go = max(60.0, min(45.0 * 86_400.0, (2.0 * norm(dr_lead_rel)) / max(v_lead_rel, 50.0)))
            mu_g = catalogue.bodies[g_body_id].gm_m3_s2
            rs_m = max(1.0, norm(sv_s.position_m))
            rl_m = max(1.0, norm(r_lead))
            a_g_avg = scale(add(scale(sv_s.position_m, -mu_g / (rs_m ** 3)), scale(r_lead, -mu_g / (rl_m ** 3))), 0.5)
            zem = sub(sub(r_lead, sv_s.position_m), scale(sv_s.velocity_mps, t_go))
            zev = sub(v_lead, sv_s.velocity_mps)
            a_cmd = sub(sub(scale(zem, 6.0 / (t_go * t_go)), scale(zev, 2.0 / t_go)), a_g_avg)
        else:
            r_tgt_eff, v_tgt_eff = r_t, v_t
            if in_dst and dst_body != catalogue.root_body_id and dist > 2_000.0:
                d_ch = sub(r_t, sv_s.position_m)
                d_ch2 = dot(d_ch, d_ch)
                if d_ch2 > 1.0:
                    t_cl = max(0.0, min(1.0, -dot(sv_s.position_m, d_ch) / d_ch2))
                    cl_pt = add(sv_s.position_m, scale(d_ch, t_cl))
                    safe_r = b_dst_spec.radius_m * 1.18
                    if norm(cl_pt) < safe_r:
                        r_ship_hat = normalize(sv_s.position_m, fallback=(1.0, 0.0, 0.0))
                        r_tgt_hat = normalize(r_t, fallback=(0.0, 1.0, 0.0))
                        t_dir = sub(r_tgt_hat, scale(r_ship_hat, dot(r_tgt_hat, r_ship_hat)))
                        if norm(t_dir) < 1e-3:
                            v_t_perp = sub(v_t, scale(r_ship_hat, dot(v_t, r_ship_hat)))
                            t_dir = v_t_perp if norm(v_t_perp) > 1e-3 else cross((0.0, 0.0, 1.0), r_ship_hat)
                        u_limb = normalize(add(r_ship_hat, scale(normalize(t_dir, fallback=(0.0, 1.0, 0.0)), 0.85)), fallback=r_ship_hat)
                        r_limb_alt = max(safe_r * 1.08, norm(r_t) * 1.06)
                        r_tgt_eff = scale(u_limb, r_limb_alt)
                        v_circ_limb = math.sqrt(max(1.0, b_dst_spec.gm_m3_s2) / r_limb_alt)
                        u_tan_limb = normalize(sub(r_tgt_hat, scale(u_limb, dot(r_tgt_hat, u_limb))), fallback=normalize(v_t))
                        v_tgt_eff = scale(u_tan_limb, v_circ_limb)

            dr_eff = sub(r_tgt_eff, sv_s.position_m)
            dist_eff = norm(dr_eff)
            v_rel_eff = sub(sv_s.velocity_mps, v_tgt_eff)
            u_r = normalize(dr_eff, fallback=scale(normalize(v_rel_eff, fallback=(1.0, 0.0, 0.0)), -1.0))
            v_c = dot(v_rel_eff, u_r)
            v_lat = sub(v_rel_eff, scale(u_r, v_c))
            d_goal = 120.0 if (dest_station_id is not None and r_tgt_eff == r_t) else 2_000.0
            d_rem = max(0.0, dist_eff - d_goal)
            v_des = math.sqrt(max(0.0, 2.0 * (0.86 * a_nom) * d_rem))
            a_stop = (v_c * v_c) / max(2.0, 2.0 * max(1.0, d_rem)) if v_c > 0.0 else 0.0
            t_go = max(2.0, (2.0 * max(dist_eff, 1.0)) / max(abs(v_c), v_des, 10.0))
            tau_los = max(2.0, min(90.0, t_go * 0.14))
            tau_lat = max(2.0, min(120.0, t_go * 0.20))
            if v_c > v_des * 1.02 or (v_c > 0.0 and a_stop >= 0.70 * a_nom):
                a_par = -min(a_ctrl_max, max(a_stop * 1.06, (v_c - v_des) / tau_los))
            elif v_c < v_des * 0.88:
                a_par = min(a_nom, (v_des - v_c) / tau_los)
            else:
                a_par = -a_stop
            a_lat_vec = scale(v_lat, -1.0 / tau_lat)
            a_lat_mag = norm(a_lat_vec)
            lat_cap = 0.65 * a_ctrl_max
            if a_lat_mag > lat_cap:
                a_lat_vec = scale(a_lat_vec, lat_cap / a_lat_mag)
            a_g_s = multi_body_accel_bci(sv_s.position_m, g_body_id, t_cur, catalogue)
            if dist <= 20_000.0 and r_tgt_eff == r_t:
                a_g_t = multi_body_accel_bci(r_t, g_body_id, t_cur, catalogue)
                a_grav_ff = sub(a_g_t, a_g_s)
            elif cross_body and in_dst:
                a_grav_ff = ZERO
            else:
                a_grav_ff = scale(a_g_s, -1.0)
            a_cmd = add(add(scale(u_r, a_par), a_lat_vec), a_grav_ff)

        a_cmd_mag = norm(a_cmd)
        u_dir = normalize(a_cmd, fallback=scale(normalize(v_rel, fallback=(1.0, 0.0, 0.0)), -1.0))
        a_mag = min(a_ctrl_max, a_cmd_mag)
        a_thr = scale(u_dir, a_mag)

        rem_b = max(0.0, max_brake_sim_s - t_brake_el)
        t_close = dist / max(v_rel_mag, 1.0)
        t_vzero = v_rel_mag / max(0.5, max(1e-3, a_mag))
        base_dt = max(10.0, t_brake_s / 24.0) if not in_dst else max(4.0, t_brake_s / 24.0)
        dt_b = min(rem_b, base_dt, max(3.0, 0.16 * t_close), max(3.0, 0.30 * t_vzero))
        if cross_body and not in_dst and dist < r_nav_dst * 3.0:
            dt_b = min(dt_b, max(60.0, (dist - 0.90 * r_nav_dst) / max(v_rel_mag, 100.0)))
        if dt_b <= 1e-4:
            break
        n_sub = 2 if dt_b > 6_000.0 else 1
        sub_dt = dt_b / n_sub
        for _ in range(n_sub):
            r_cur, v_cur = _rk4_gravity_step(catalogue, lca_body, r_cur, v_cur, t_cur, sub_dt, a_thr)
            t_cur += int(round(sub_dt * NS_PER_SECOND))
            if a_mag > 0.0 and ve_mps > 1.0:
                m_cur = max(dry_mass_kg, m_cur - (m_cur * a_mag / ve_mps) * sub_dt)
        t_brake_el += dt_b
        raw_pts.append((t_cur, "BRAKE", r_cur, v_cur))

    predicted_brake_end_ns = int(t_cur)
    pinned_indices.add(len(raw_pts) - 1)

    # Compact to <= 40 samples while ALWAYS preserving pinned phase checkpoints
    if len(raw_pts) > 40:
        unpinned = [i for i in range(len(raw_pts)) if i not in pinned_indices]
        keep_extra = max(0, 40 - len(pinned_indices))
        chosen = set(pinned_indices)
        if keep_extra > 0 and unpinned:
            step = max(1.0, len(unpinned) / float(keep_extra))
            for k in range(keep_extra):
                idx_u = min(len(unpinned) - 1, int(round(k * step)))
                chosen.add(unpinned[idx_u])
        selected = [raw_pts[i] for i in sorted(chosen)]
    else:
        selected = raw_pts

    samples: list[dict[str, Any]] = []
    for ep_ns, ph, r_pt, v_pt in selected:
        samples.append({
            "epoch_ns": str(ep_ns),
            "frame_id": frame_label,
            "phase": ph,
            "r_m": [round(c, 2) for c in r_pt],
            "v_mps": [round(c, 4) for c in v_pt],
        })
    return samples, flip_pos, predicted_brake_end_ns


def plan_brachistochrone_candidates(
    catalogue: CelestialCatalogue,
    node: HybridShipNode,
    *,
    dest_station_id: str | None = None,
    dest_berth_id: str | None = None,
    dest_body_id: str | None = None,
    arrival_mode: str = "DOCK",
    depart_epoch_ns: int | None = None,
    min_fuel_reserve_kg: float = 30.0,
    max_tof_s: float | None = None,
    profiles: tuple[str, ...] = ("FAST", "BALANCED", "LOW_G"),
    crew_g_band: str = DEFAULT_CREW_G_BAND,
    max_crew_g: float | None = None,
    max_temp_k: float | None = None,
    plan_candidate_cls: Any = None,
    stage_cls: Any = None,
) -> dict[str, Any]:
    """Solve deterministic Flip-and-Burn Brachistochrone candidates (intra-SOI & interplanetary)."""
    arr_mode = str(arrival_mode or "DOCK").upper()
    if arr_mode not in VALID_ARRIVAL_MODES:
        return {"ok": False, "reason": "INVALID_ARRIVAL_MODE", "detail": f"unsupported_arrival_mode:{arr_mode}"}
    if node.fidelity == "DESTROYED" or node.engineering.destroyed:
        return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": "ship_destroyed"}
    norm_band = normalize_crew_g_band(crew_g_band)
    if norm_band is None:
        return {"ok": False, "reason": "INVALID_CREW_ENVELOPE", "detail": f"unsupported_crew_g_band:{crew_g_band}"}

    st_dest = None
    if dest_station_id is not None and str(dest_station_id).strip():
        st_id = str(dest_station_id).strip()
        if st_id not in catalogue.stations:
            return {"ok": False, "reason": "TARGET_UNCERTAIN", "detail": f"unknown_station:{st_id}"}
        st_dest = catalogue.stations[st_id]
        if arr_mode == "DOCK":
            if not st_dest.ports:
                return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": f"station_has_no_ports:{st_id}"}
            berths = {p.berth_id for p in st_dest.ports}
            if not dest_berth_id:
                dest_berth_id = st_dest.ports[0].berth_id
            elif dest_berth_id not in berths:
                return {"ok": False, "reason": "TARGET_UNCERTAIN", "detail": f"unknown_berth:{st_id}:{dest_berth_id}"}
        elif not dest_berth_id and st_dest.ports:
            dest_berth_id = st_dest.ports[0].berth_id
        dst_body = st_dest.parent_body_id
    else:
        st_id = None
        if not dest_body_id or str(dest_body_id) not in catalogue.bodies:
            return {"ok": False, "reason": "TARGET_UNCERTAIN", "detail": f"unknown_body:{dest_body_id}"}
        if arr_mode == "DOCK":
            return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": "dock_requires_station"}
        dst_body = str(dest_body_id)
        dest_berth_id = None

    src_body = node.primary_body_id
    if src_body not in catalogue.bodies or dst_body not in catalogue.bodies:
        return {"ok": False, "reason": "OUTSIDE_MODEL", "detail": f"unknown_body:{src_body}->{dst_body}"}

    t_dep_ns = int(depart_epoch_ns if depart_epoch_ns is not None else node.epoch_ns)
    if t_dep_ns < int(node.epoch_ns):
        return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": "departure_in_past"}
    t_ign_ns = t_dep_ns + int(round(PRE_BURN_ALIGN_S * NS_PER_SECOND))

    root_star = catalogue.root_body_id
    lca_body = lowest_common_body_ancestor(catalogue, src_body, dst_body)
    transfer_frame = SOL_ICRF if lca_body == root_star else f"BCI:{lca_body}"
    dst_body_spec = catalogue.bodies[dst_body]
    staging_orbit_r = (
        st_dest.elements.a_m
        if (st_dest is not None and st_dest.parent_body_id == dst_body)
        else max(dst_body_spec.radius_m * 1.45, dst_body_spec.radius_m + 350_000.0)
    )

    r0_f, v0_f = _ship_departure_state_in_frame(catalogue, node, transfer_frame, t_ign_ns)

    # Light-delay and alternate stations for full contract parity
    src_sol0 = catalogue.frames.transform(
        StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps), SOL_ICRF
    ).position_m
    if st_dest is not None:
        dst_sol0 = catalogue.frames.transform(catalogue.station_state_bci(st_dest.station_id, node.epoch_ns), SOL_ICRF).position_m
    else:
        dst_sol0 = catalogue.body_state_sol(dst_body, node.epoch_ns).position_m
    ref_delay_s = light_delay_seconds(norm(sub(dst_sol0, src_sol0)))
    alternates = compute_alternate_stations(catalogue, src_body, dst_body, st_id)

    m0 = float(node.engineering.total_mass_kg)
    avail_fuel_kg = max(0.0, float(node.engineering.main_fuel_kg) - float(min_fuel_reserve_kg))
    ve = float(node.profile.exhaust_velocity_mps)
    max_dv_cap = ve * math.log(m0 / max(1.0, m0 - avail_fuel_kg)) if avail_fuel_kg > 0.0 else 0.0
    f_max = node.profile.max_available_thrust_n(
        available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
        mass_kg=m0,
        thermal_derate=1.0,
    )
    a_ship_max = f_max / max(1.0, m0)
    if a_ship_max <= 1e-4 or avail_fuel_kg <= 1e-3:
        return {"ok": False, "reason": "INSUFFICIENT_RESOURCES", "detail": "insufficient_thrust_or_propellant"}

    # Reserve 26% of usable Δv budget for gravity losses, planetary capture, closed-loop margin & reserve safety
    dv_usable = max(0.0, max_dv_cap * 0.74)

    candidates: list[Any] = []
    failure_reasons: list[str] = []

    area_eff = node.engineering.radiator_area_m2 if node.engineering.radiator_deployed else node.engineering.radiator_area_m2 * 0.08
    rad_k = max(1e-18, 2.0 * node.engineering.radiator_emissivity * 5.670374419e-8 * area_eff)
    t_lim_k = min(
        float(max_temp_k) if (max_temp_k is not None and math.isfinite(float(max_temp_k)) and float(max_temp_k) > 300.0) else (node.engineering.t_trip_k - 30.0),
        node.engineering.t_trip_k - 30.0,
    )
    q_max_steady_w = max(
        0.0,
        rad_k * max(0.0, (t_lim_k ** 4) - (max(0.0, node.engineering.t_ambient_k) ** 4)) - 0.15 * node.engineering.hotel_load_w,
    )
    q_at_fmax_w = node.profile.waste_heat_w(f_max)
    f_therm_steady = (f_max * (q_max_steady_w / q_at_fmax_w)) if q_at_fmax_w > 1e-6 else f_max
    eff_band_cap = resolve_crew_g_cap(crew_g_band=norm_band, max_crew_g=max_crew_g)
    ship_frac = 0.98 if norm_band == "EMERGENCY" else 0.92

    def _solve_profile_accel(
        a_cap_try: float,
        eff_max_tof: float,
        r_t0_in: tuple[float, float, float],
        d_init_in: float,
        max_high_g_s: float | None,
    ) -> tuple[bool, dict[str, Any], str]:
        a_acc = max(1e-4, a_cap_try * (1.0 - ACCEL_HEADROOM_FRAC))
        a_brk = max(1e-4, a_cap_try * (1.0 - BRAKING_RESERVE_FRAC))
        a_harm = (2.0 * a_acc * a_brk) / max(1e-9, a_acc + a_brk)
        t_est = max(60.0, 2.0 * math.sqrt(d_init_in / a_harm) + FLIP_SLEW_DURATION_S)
        feasible_loc = False
        sol_loc: dict[str, Any] = {}
        fail_loc = "NO_FEASIBLE_ROUTE"

        # Fixed-point moving-target iteration (6 passes -> < 1 ms wall, exact moving intercept)
        for _it in range(6):
            t_arr_try = t_ign_ns + int(round(t_est * NS_PER_SECOND))
            r_t, v_t = _target_state_in_frame(
                catalogue,
                dest_station_id=st_id,
                dest_berth_id=dest_berth_id,
                dest_body_id=dst_body,
                target_frame=transfer_frame,
                epoch_ns=t_arr_try,
                staging_orbit_r_m=staging_orbit_r,
                approach_dir_hint=sub(r0_f, r_t0_in),
            )
            v_avg = scale(add(v0_f, v_t), 0.5)
            dv_orb_vec = sub(v_t, v0_f)
            dv_orb = norm(dv_orb_vec)
            s_vec = sub(sub(r_t, r0_f), scale(v_avg, t_est))
            s_mag = norm(s_vec)

            # Check non-relativistic & fuel speed caps
            v_rel_rel_cap = max(500.0, MAX_BRACHISTOCHRONE_CRUISE_SPEED_MPS - norm(v_avg))
            # For symmetric accel/brake with velocity change dv_orb:
            # |dv1| + |dv2| <= 2 * v_rel + dv_orb  (exact triangle bound)
            if dv_usable <= dv_orb + 20.0:
                fail_loc = "INSUFFICIENT_RESOURCES"
                feasible_loc = False
                break
            v_rel_fuel_cap = max(50.0, 0.49 * (dv_usable - dv_orb))
            v_rel_cap = min(v_rel_rel_cap, v_rel_fuel_cap)
            if max_high_g_s is not None and math.isfinite(max_high_g_s):
                v_rel_cap = min(v_rel_cap, max(50.0, a_brk * max_high_g_s * 0.88))

            # Asymmetric-reserve Brachistochrone relative peak speed vs capped trapezoidal cruise
            # Exact identity: s = v_rel^2 / a_harm + v_rel * (t_coast + t_flip)
            t_flip = FLIP_SLEW_DURATION_S if s_mag > 15_000.0 else 15.0
            disc = (t_flip * t_flip) + (4.0 * s_mag / a_harm)
            v_rel_sym = 0.5 * a_harm * (-t_flip + math.sqrt(max(0.0, disc)))
            if v_rel_sym <= v_rel_cap:
                v_rel = max(10.0, v_rel_sym)
                t_b1 = max(10.0, v_rel / a_acc)
                t_b2 = max(10.0, v_rel / a_brk)
                t_coast = 0.0
            else:
                v_rel = v_rel_cap
                t_b1 = max(10.0, v_rel / a_acc)
                t_b2 = max(10.0, v_rel / a_brk)
                t_coast = max(0.0, ((s_mag - (v_rel * v_rel) / a_harm) / max(1.0, v_rel)) - t_flip)

            t_new = t_b1 + t_b2 + t_coast + t_flip
            if t_new > eff_max_tof:
                fail_loc = "INSUFFICIENT_RESOURCES"
                feasible_loc = False
                break

            u_s = normalize(s_vec, fallback=normalize(sub(r_t, r0_f), fallback=(1.0, 0.0, 0.0)))
            v_mid = add(v_avg, scale(u_s, v_rel))
            if not check_non_relativistic(norm(v_mid)) or not check_non_relativistic(norm(v_t)):
                fail_loc = "OUTSIDE_MODEL"
                feasible_loc = False
                break

            dv1_vec = sub(v_mid, v0_f)
            dv2_vec = sub(v_t, v_mid)
            dv1 = norm(dv1_vec)
            dv2 = norm(dv2_vec)
            # Actual finite burn durations matched to exact velocity legs with explicit braking reserve
            t_accel = max(10.0, dv1 / a_acc)
            t_brake = max(10.0, dv2 / a_brk)
            t_new_exact = t_accel + t_coast + t_flip + t_brake

            sol_loc = {
                "r_t": r_t,
                "v_t": v_t,
                "v_mid": v_mid,
                "dv1_vec": dv1_vec,
                "dv2_vec": dv2_vec,
                "dv1": dv1,
                "dv2": dv2,
                "t_accel": t_accel,
                "t_coast": t_coast,
                "t_flip": t_flip,
                "t_brake": t_brake,
                "t_tot": t_new_exact,
                "v_rel": v_rel,
            }
            feasible_loc = True
            if abs(t_new_exact - t_est) <= max(1.0, 0.002 * t_est):
                t_est = t_new_exact
                break
            t_est = 0.65 * t_new_exact + 0.35 * t_est

        return feasible_loc, sol_loc, fail_loc

    for pname in profiles:
        spec = BRACHISTOCHRONE_PROFILE_SPECS.get(pname)
        if spec is None:
            continue
        req_g, prof_max_tof_s, _lbl = spec
        eff_max_tof = min(prof_max_tof_s, float(max_tof_s)) if (max_tof_s is not None and max_tof_s > 0.0) else prof_max_tof_s
        prof_target_g = eff_band_cap if (pname == "FAST" and norm_band != DEFAULT_CREW_G_BAND) else min(req_g, eff_band_cap)
        a_nom = min(a_ship_max * ship_frac, prof_target_g * G0_MPS2)
        if a_nom <= 1e-4:
            failure_reasons.append(f"{pname}:INSUFFICIENT_RESOURCES")
            continue
        actual_g = a_nom / G0_MPS2
        envelope_warnings: list[str] = []

        # Initial chord estimate at t_ign_ns
        r_t0, v_t0 = _target_state_in_frame(
            catalogue,
            dest_station_id=st_id,
            dest_berth_id=dest_berth_id,
            dest_body_id=dst_body,
            target_frame=transfer_frame,
            epoch_ns=t_ign_ns,
            staging_orbit_r_m=staging_orbit_r,
            approach_dir_hint=sub(r0_f, dst_sol0 if lca_body == root_star else ZERO),
        )
        d_init = max(100.0, norm(sub(r_t0, r0_f)))

        max_hg_s: float | None = None
        if actual_g > node.engineering.max_safe_g + 1e-6:
            max_hg_s = max_sustained_high_g_duration_s(actual_g, max_safe_g=node.engineering.max_safe_g, stress_budget=0.85)

        feasible, sol_data, fail_tag = _solve_profile_accel(a_nom, eff_max_tof, r_t0, d_init, max_hg_s)

        # Enforce sustained high-G duration budget: if burn legs still exceed crew G-LOC window, fall back cleanly to sustained comfort G
        if max_hg_s is not None and (
            (not feasible)
            or max(float(sol_data.get("t_accel", 0.0)), float(sol_data.get("t_brake", 0.0))) > max_hg_s
        ):
            a_comfort = min(a_nom, max(0.05 * G0_MPS2, node.engineering.max_safe_g * G0_MPS2))
            if a_comfort < a_nom - 1e-4:
                a_nom = a_comfort
                actual_g = a_nom / G0_MPS2
                envelope_warnings.append("high_g_duration_capped_to_comfort")
                feasible, sol_data, fail_tag = _solve_profile_accel(a_nom, eff_max_tof, r_t0, d_init, None)

        # Thermal coupling: cap sustained burn acceleration if equilibrium heat exceeds thermal limit within the burn duration
        if feasible and sol_data:
            f_try = min(f_max, max(1.0, m0 * a_nom * (1.0 - ACCEL_HEADROOM_FRAC)))
            q_try = node.profile.waste_heat_w(f_try) + 0.15 * node.engineering.hotel_load_w
            t_eq_try = (max(0.0, node.engineering.t_ambient_k) ** 4 + q_try / rad_k) ** 0.25
            if t_eq_try > t_lim_k and f_therm_steady < f_try - 1.0:
                q_rad_avg = 0.5 * rad_k * ((t_lim_k ** 4) + (max(0.0, node.engineering.temp_k) ** 4))
                net_q = max(1.0, q_try - q_rad_avg)
                t_therm_safe_s = max(30.0, node.engineering.heat_capacity_j_k * max(0.0, t_lim_k - node.engineering.temp_k) / net_q)
                if max(float(sol_data["t_accel"]), float(sol_data["t_brake"])) > t_therm_safe_s:
                    a_therm = min(a_nom, max(0.05 * G0_MPS2, f_therm_steady / max(1.0, m0)))
                    if a_therm < a_nom - 1e-4:
                        a_nom = a_therm
                        actual_g = a_nom / G0_MPS2
                        envelope_warnings.append("thermal_envelope_capped")
                        max_hg_2 = (
                            max_sustained_high_g_duration_s(actual_g, max_safe_g=node.engineering.max_safe_g, stress_budget=0.85)
                            if actual_g > node.engineering.max_safe_g + 1e-6
                            else None
                        )
                        feasible, sol_data, fail_tag = _solve_profile_accel(a_nom, eff_max_tof, r_t0, d_init, max_hg_2)

        a_plan = a_nom * (1.0 - BRAKING_RESERVE_FRAC)

        if not feasible or not sol_data:
            failure_reasons.append(f"{pname}:{fail_tag}")
            continue

        dv1 = sol_data["dv1"]
        dv2 = sol_data["dv2"]
        t_accel = sol_data["t_accel"]
        t_coast = sol_data["t_coast"]
        t_flip = sol_data["t_flip"]
        t_brake = sol_data["t_brake"]
        v_mid = sol_data["v_mid"]
        r_t = sol_data["r_t"]
        v_t = sol_data["v_t"]
        dv1_vec = sol_data["dv1_vec"]
        dv2_vec = sol_data["dv2_vec"]

        # Account for local planet/moon escape gravity loss on heavy wells (Earth, Mars, Jupiter)
        g_src_surface = (
            catalogue.bodies[src_body].gm_m3_s2 / max(1.0, catalogue.bodies[src_body].radius_m ** 2)
            if src_body != lca_body
            else 0.0
        )
        grav_margin_frac = 0.08 if g_src_surface < 3.0 else 0.14
        dv_total_est = (dv1 + dv2) * (1.0 + grav_margin_frac) + (25.0 if arr_mode in ("DOCK", "RENDEZVOUS") else 5.0)
        est_fuel_kg = propellant_required_kg(m0, dv_total_est, node.profile.isp_s)
        if est_fuel_kg > avail_fuel_kg:
            failure_reasons.append(f"{pname}:INSUFFICIENT_RESOURCES")
            continue

        # Check central body limb clearance for intra-SOI legs
        lca_radius = catalogue.bodies[lca_body].radius_m
        clear_off = _chord_clearance_offset(r0_f, r_t, v0_f, lca_radius) if src_body == dst_body else ZERO

        # Compute exact stage epochs (planned at a_plan with explicit 20% braking reserve inside actual_g cap)
        f_burn = min(f_max, max(1.0, m0 * a_plan))
        t_s0 = t_dep_ns
        t_s1 = t_ign_ns
        t_s2 = t_s1 + int(round(t_accel * NS_PER_SECOND))
        t_s_coast_end = t_s2 + int(round(t_coast * NS_PER_SECOND))
        t_s_flip_end = t_s_coast_end + int(round(t_flip * NS_PER_SECOND))
        t_s_brake_end = t_s_flip_end + int(round(t_brake * NS_PER_SECOND))
        flip_epoch_ns = t_s_coast_end + int(round(0.5 * t_flip * NS_PER_SECOND))
        has_coast = t_coast >= 30.0
        burn_profile = "ACCEL -> COAST -> FLIP -> BRAKE" if has_coast else "ACCEL -> FLIP -> BRAKE"

        plan_id = f"plan_{node.ship_id}_{pname.lower()}_{uuid.uuid4().hex[:8]}"
        u_acc = normalize(dv1_vec, fallback=(1.0, 0.0, 0.0))
        u_brk = normalize(dv2_vec, fallback=(-1.0, 0.0, 0.0))

        common_params: dict[str, Any] = {
            "lca_body_id": lca_body,
            "src_body_id": src_body,
            "target_body_id": dst_body,
            "dest_station_id": st_id,
            "dest_berth_id": dest_berth_id,
            "arrival_mode": arr_mode,
            "accel_g": round(actual_g, 4),
            "plan_accel_g": round(a_plan / G0_MPS2, 4),
            "braking_reserve_frac": BRAKING_RESERVE_FRAC,
            "t_arr_ns": int(t_s_brake_end),
            "t_flip_start_ns": int(t_s_coast_end),
            "t_brake_start_ns": int(t_s_flip_end),
            "v_cruise_max_mps": round(float(sol_data["v_rel"]) * 1.12, 3),
            "target_orbit_radius_m": float(staging_orbit_r),
            "clearance_offset_m": [round(c, 2) for c in clear_off],
        }

        stages: list[Any] = []
        seq = 0
        stages.append(
            stage_cls(
                sequence=seq,
                manoeuvre_id=f"{plan_id}_s{seq}_align",
                kind="ALIGN",
                earliest_ns=t_s0,
                latest_ns=t_s1,
                duration_s=PRE_BURN_ALIGN_S,
                direction_bci=u_acc,
                notes=f"Align nose to {actual_g:.2f}G Epstein acceleration vector",
                params={"mode": "brachistochrone_align", **common_params},
            )
        )
        seq += 1
        stages.append(
            stage_cls(
                sequence=seq,
                manoeuvre_id=f"{plan_id}_s{seq}_accel",
                kind="BURN",
                earliest_ns=t_s1,
                latest_ns=t_s2,
                duration_s=t_accel,
                thrust_n=f_burn,
                direction_bci=u_acc,
                direction_mode="FIXED",
                target_dv_mps=dv1,
                target_station_id=st_id,
                target_berth_id=dest_berth_id,
                notes=f"Epstein {actual_g:.2f}G acceleration burn ({dv1 / 1000.0:.2f} km/s, {t_accel / 60.0:.1f} min)",
                params={"mode": "brachistochrone_accel", **common_params},
            )
        )
        seq += 1
        if has_coast:
            stages.append(
                stage_cls(
                    sequence=seq,
                    manoeuvre_id=f"{plan_id}_s{seq}_coast",
                    kind="COAST",
                    earliest_ns=t_s2,
                    latest_ns=t_s_coast_end,
                    duration_s=t_coast,
                    notes=f"High-speed ballistic cruise coast ({norm(v_mid) / 1000.0:.1f} km/s, {t_coast / 3600.0:.1f} h)",
                    params={"mode": "brachistochrone_coast", **common_params},
                )
            )
            seq += 1
        stages.append(
            stage_cls(
                sequence=seq,
                manoeuvre_id=f"{plan_id}_s{seq}_flip",
                kind="ALIGN",
                earliest_ns=t_s_coast_end,
                latest_ns=t_s_flip_end,
                duration_s=t_flip,
                direction_bci=u_brk,
                notes=f"180 deg Flip-and-Burn turnaround ({t_flip:.0f}s RCS slew)",
                params={"mode": "brachistochrone_flip", **common_params},
            )
        )
        seq += 1
        stages.append(
            stage_cls(
                sequence=seq,
                manoeuvre_id=f"{plan_id}_s{seq}_brake",
                kind="BURN",
                earliest_ns=t_s_flip_end,
                latest_ns=t_s_brake_end,
                duration_s=t_brake,
                thrust_n=f_burn,
                direction_bci=u_brk,
                direction_mode="FIXED",
                target_dv_mps=dv2,
                target_station_id=st_id,
                target_berth_id=dest_berth_id,
                notes=f"Epstein {actual_g:.2f}G deceleration burn ({dv2 / 1000.0:.2f} km/s, {t_brake / 60.0:.1f} min)",
                params={"mode": "brachistochrone_brake", **common_params},
            )
        )
        seq += 1

        t_cursor = t_s_brake_end
        nominal_rv_s = 0.0
        nominal_dock_s = 0.0
        if arr_mode == "FLYBY":
            t_fb = t_cursor + 60 * NS_PER_SECOND
            stages.append(
                stage_cls(
                    sequence=seq,
                    manoeuvre_id=f"{plan_id}_s{seq}_flyby",
                    kind="HOLD",
                    earliest_ns=t_cursor,
                    latest_ns=t_fb,
                    duration_s=60.0,
                    notes=f"Brachistochrone flyby verification past {dst_body.upper()}",
                    params={"mode": "flyby_verify", "target_body_id": dst_body, "final_body_id": dst_body},
                )
            )
            t_cursor = t_fb
            seq += 1
        elif arr_mode in ("RENDEZVOUS", "DOCK") and st_id is not None:
            rv_dur = 240.0 if src_body == dst_body else 28_800.0
            if src_body == dst_body:
                nominal_rv_s = 40.0
            else:
                t_orb_dst = 2.0 * math.pi * math.sqrt((max(1.0, staging_orbit_r) ** 3) / max(1.0, dst_body_spec.gm_m3_s2))
                nominal_rv_s = min(rv_dur, max(1_800.0, 2.5 * t_orb_dst))
            t_rv = t_cursor + int(round(rv_dur * NS_PER_SECOND))
            m_arr_est = max(node.engineering.dry_mass_kg, m0 - est_fuel_kg)
            f_rv_crew = min(f_max, max(1.0, m_arr_est * actual_g * G0_MPS2))
            stages.append(
                stage_cls(
                    sequence=seq,
                    manoeuvre_id=f"{plan_id}_s{seq}_rendezvous",
                    kind="RENDEZVOUS",
                    earliest_ns=t_cursor,
                    latest_ns=t_rv,
                    duration_s=rv_dur,
                    thrust_n=f_rv_crew if src_body != dst_body else min(f_rv_crew, 24_000.0),
                    direction_mode="TARGET_PORT",
                    target_station_id=st_id,
                    target_berth_id=dest_berth_id,
                    notes=f"Terminal collar approach ({st_id}:{dest_berth_id})",
                    params={
                        "mode": "brachistochrone_rendezvous",
                        "target_body_id": dst_body,
                        "nominal_duration_s": round(nominal_rv_s, 1),
                    },
                )
            )
            t_cursor = t_rv
            seq += 1
            if arr_mode == "DOCK":
                nominal_dock_s = 1.0
                t_dk = t_cursor + 60 * NS_PER_SECOND
                stages.append(
                    stage_cls(
                        sequence=seq,
                        manoeuvre_id=f"{plan_id}_s{seq}_dock",
                        kind="DOCK",
                        earliest_ns=t_cursor,
                        latest_ns=t_dk,
                        duration_s=10.0,
                        target_station_id=st_id,
                        target_berth_id=dest_berth_id,
                        notes=f"Hard latch at {st_id}:{dest_berth_id}",
                    )
                )
                t_cursor = t_dk

        samples, flip_pos, pred_brake_end_ns = _simulate_brachistochrone_trajectory(
            catalogue=catalogue,
            lca_body=lca_body,
            src_body=src_body,
            dst_body=dst_body,
            frame_label=transfer_frame,
            r0=r0_f,
            v0=v0_f,
            m0_kg=m0,
            dry_mass_kg=float(node.engineering.dry_mass_kg),
            ve_mps=ve,
            f_max_n=f_max,
            actual_g=actual_g,
            t_ign_ns=t_ign_ns,
            t_accel_s=t_accel,
            t_coast_s=t_coast,
            t_flip_s=t_flip,
            t_brake_s=t_brake,
            t_s_brake_end_ns=t_s_brake_end,
            dest_station_id=st_id,
            dest_berth_id=dest_berth_id,
            staging_orbit_r_m=staging_orbit_r,
            arrival_mode=arr_mode,
            clearance_offset=clear_off,
            u_acc_fallback=u_acc,
        )
        nominal_arrival_ns = min(
            int(t_cursor),
            int(pred_brake_end_ns) + int(round((nominal_rv_s + nominal_dock_s) * NS_PER_SECOND)),
        )

        # Estimate steady-state radiator equilibrium temp for this thrust level
        q_w = node.profile.waste_heat_w(f_burn) + 0.15 * node.engineering.hotel_load_w
        t_eq = (max(0.0, node.engineering.t_ambient_k) ** 4 + q_w / rad_k) ** 0.25
        peak_temp_k = min(node.engineering.t_trip_k, max(node.engineering.temp_k, t_eq))

        warnings_list: list[str] = list(envelope_warnings)
        if has_coast:
            warnings_list.append("trapezoidal_cruise_coast_capped")
        if peak_temp_k >= node.engineering.t_warn_k - 20.0:
            warnings_list.append("high_thermal_load")
        if norm(clear_off) > 1.0:
            warnings_list.append("limb_clearance_curved_arc")
        if norm_band != DEFAULT_CREW_G_BAND and actual_g > node.engineering.max_safe_g + 1e-6:
            warnings_list.append(f"high_g_opt_in_required:{norm_band}")

        cand = plan_candidate_cls(
            plan_id=plan_id,
            profile_name=pname,
            ship_id=node.ship_id,
            primary_body_id=node.primary_body_id,
            dest_station_id=st_id,
            dest_berth_id=dest_berth_id if arr_mode == "DOCK" else None,
            dest_body_id=dst_body,
            arrival_mode=arr_mode,
            transfer_kind="BRACHISTOCHRONE",
            trajectory_frame=transfer_frame,
            n_revs=0,
            depart_window_wait_s=0.0,
            alternate_stations=list(alternates),
            drive_profile_id=node.profile.profile_id,
            light_delay_s=float(ref_delay_s),
            depart_epoch_ns=t_s0,
            arrival_epoch_ns=t_cursor,
            valid_until_ns=t_s0 + 3600 * NS_PER_SECOND,
            total_dv_mps=float(dv_total_est),
            estimated_propellant_kg=float(est_fuel_kg),
            fuel_reserve_after_kg=max(0.0, float(node.engineering.main_fuel_kg) - est_fuel_kg),
            peak_temp_k=float(peak_temp_k),
            stages=stages,
            trajectory_samples=samples,
            warnings=warnings_list,
            accel_g=round(actual_g, 4),
            flip_epoch_ns=int(flip_epoch_ns),
            flip_point_m=[round(c, 2) for c in flip_pos],
            has_coast=bool(has_coast),
            burn_profile=burn_profile,
            min_fuel_reserve_kg=float(min_fuel_reserve_kg),
            crew_g_band=norm_band,
            max_crew_g=round(actual_g, 4),
            nominal_arrival_epoch_ns=int(nominal_arrival_ns),
        )
        candidates.append(cand)

    if not candidates:
        primary = "INSUFFICIENT_RESOURCES" if any("INSUFFICIENT_RESOURCES" in r for r in failure_reasons) else "NO_FEASIBLE_ROUTE"
        return {"ok": False, "reason": primary, "details": failure_reasons}

    return {
        "ok": True,
        "ship_id": node.ship_id,
        "dest_station_id": st_id,
        "dest_berth_id": dest_berth_id,
        "dest_body_id": dst_body,
        "arrival_mode": arr_mode,
        "transfer_kind": "BRACHISTOCHRONE",
        "trajectory_frame": transfer_frame,
        "light_delay_s": round(ref_delay_s, 4),
        "alternate_stations": alternates,
        "candidates": candidates,
    }
