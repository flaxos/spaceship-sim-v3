"""PU-09 interplanetary, multi-body, multi-rev & low-thrust route planner and diagnostics (G4, A17-A19, P05)."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import time
from typing import Any
import uuid

from ..motion import ZERO, add, cross, dot, norm, normalize, scale, sub
from .astrodynamics import (
    compute_hill_radius_m,
    light_delay_seconds,
    lowest_common_body_ancestor,
    multi_body_accel_bci,
    orbital_elements,
    propagate_numeric_adaptive,
    propagate_universal,
    solve_lambert_multi_rev,
)
from .clock import NS_PER_SECOND
from .crew_envelope import (
    BALLISTIC_PROFILE_MAX_G,
    DEFAULT_CREW_G_BAND,
    G0_MPS2,
    normalize_crew_g_band,
    resolve_crew_g_cap,
)
from .engineering import STEFAN_BOLTZMANN
from .ephemeris import CelestialCatalogue
from .frames import SOL_ICRF, StateVector
from .propulsion import (
    NON_RELATIVISTIC_SPEED_LIMIT_MPS,
    check_non_relativistic,
    propellant_required_kg,
)
from .scheduler import HybridShipNode

VALID_ARRIVAL_MODES = frozenset({"DOCK", "RENDEZVOUS", "ORBIT", "FLYBY"})


def compute_alternate_stations(
    catalogue: CelestialCatalogue,
    origin_body_id: str,
    dest_body_id: str,
    dest_station_id: str | None,
    *,
    limit: int = 4,
) -> list[dict[str, Any]]:
    """Identify ordered alternate public stations (same-body backup, regional fallback, en-route relay)."""
    alternates: list[dict[str, Any]] = []
    seen: set[str] = {str(dest_station_id)} if dest_station_id else set()
    dest_region = catalogue.body_region(dest_body_id)

    def _add(sid: str, reason: str) -> None:
        if sid in seen or sid not in catalogue.stations or len(alternates) >= limit:
            return
        st = catalogue.stations[sid]
        if not st.public_visible or not st.ports:
            return
        seen.add(sid)
        alternates.append({
            "station_id": st.station_id,
            "name": st.name,
            "parent_body_id": st.parent_body_id,
            "region_id": st.region_id or catalogue.body_region(st.parent_body_id),
            "berth_id": st.ports[0].berth_id,
            "a_m": float(st.elements.a_m),
            "reason": reason,
        })

    # 1. Same body alternate docks
    for sid, st in sorted(catalogue.stations.items()):
        if st.parent_body_id == dest_body_id:
            _add(sid, "same_body_backup")

    # 2. Same region alternate ports
    for sid, st in sorted(catalogue.stations.items()):
        r_id = st.region_id or catalogue.body_region(st.parent_body_id)
        if dest_region and r_id == dest_region:
            _add(sid, "regional_backup")

    # 3. En-route belt / inner / outer major hubs
    preferred_relays = (
        "ceres_low_depot",
        "earth_leo_gateway",
        "mars_ares_hub",
        "jupiter_halo_depot",
        "titan_industrial_hub",
        "triton_rescue_depot",
        "pluto_outer_archive",
    )
    for sid in preferred_relays:
        if sid in catalogue.stations and catalogue.stations[sid].parent_body_id != origin_body_id:
            _add(sid, "enroute_diversion")

    return alternates


def _anchor_under_lca(catalogue: CelestialCatalogue, body_id: str, lca_body_id: str) -> str:
    """Return immediate child of `lca_body_id` containing `body_id` (or `body_id` if equal to LCA)."""
    if body_id == lca_body_id:
        return lca_body_id
    cur = body_id
    while cur in catalogue.bodies:
        parent = catalogue.bodies[cur].parent_id
        if parent == lca_body_id:
            return cur
        if parent is None:
            return cur
        cur = parent
    return body_id


def _oberth_escape_vector(
    catalogue: CelestialCatalogue,
    node: HybridShipNode,
    src_body_id: str,
    lca_body_id: str,
    t_dep_ns: int,
    v_req_lca: tuple[float, float, float],
    thrust_n: float,
    est_burn_s: float = 0.0,
) -> tuple[int, tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], float, tuple[float, float, float], tuple[float, float, float]] | None:
    """Compute local phased Oberth escape burn (t_burn_ns, r_ign_bci, v_ign_bci, dv1_bci, dv_mag, r_esc_bci, v_esc_bci)."""
    src_body = catalogue.bodies[src_body_id]
    mu_src = src_body.gm_m3_s2
    # Express src_body velocity inside BCI:<lca>
    sv_src_sol = catalogue.body_state_sol(src_body_id, t_dep_ns)
    sv_lca_sol = catalogue.body_state_sol(lca_body_id, t_dep_ns)
    v_src_in_lca = sub(sv_src_sol.velocity_mps, sv_lca_sol.velocity_mps)
    v_inf_out = sub(v_req_lca, v_src_in_lca)
    v_inf_mag = norm(v_inf_out)

    def _pose_src(ep_ns: int) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
        if node.fidelity == "DOCKED" and node.docked_station_id and node.docked_berth_id:
            ps = catalogue.port_state_bci(node.docked_station_id, node.docked_berth_id, ep_ns)
            return ps.position_m, ps.velocity_mps
        dt_q = (ep_ns - node.epoch_ns) / float(NS_PER_SECOND)
        if abs(dt_q) <= 1e-9:
            return node.position_m, node.velocity_mps
        pr = propagate_universal(node.position_m, node.velocity_mps, dt_q, mu_src)
        if not pr.ok:
            return None
        return pr.r, pr.v

    p0 = _pose_src(t_dep_ns)
    if p0 is None:
        return None
    r0_mag = max(src_body.radius_m * 1.05, norm(p0[0]))
    orbit_t_s = 2.0 * math.pi * math.sqrt((r0_mag ** 3) / max(1.0, mu_src))

    # Ideal hyperbola periapsis target direction aligned with outgoing asymptote u_inf
    u_inf = normalize(v_inf_out, fallback=(1.0, 0.0, 0.0))
    best = None
    n_phase = 16
    h0 = cross(p0[0], p0[1])
    h_hat = normalize(h0, fallback=(0.0, 0.0, 1.0))

    if v_inf_mag > 1.0:
        e_hyp = 1.0 + (r0_mag * v_inf_mag * v_inf_mag) / max(1.0, mu_src)
        inv_e = 1.0 / e_hyp
        sq_e = math.sqrt(max(0.0, e_hyp * e_hyp - 1.0)) / e_hyp
        u_proj = sub(u_inf, scale(h_hat, dot(u_inf, h_hat)))
        if norm(u_proj) > 1e-6:
            u_plane = normalize(u_proj)
            r_p_ideal = normalize(sub(scale(u_plane, -inv_e), scale(cross(h_hat, u_plane), sq_e)), fallback=u_plane)
        else:
            r_p_ideal = normalize(p0[0], fallback=(1.0, 0.0, 0.0))
    else:
        r_p_ideal = normalize(p0[0], fallback=(1.0, 0.0, 0.0))

    # Scan one local orbit to pick best periapsis phasing for the burn's energy midpoint
    t_mid_off_s = min(0.35 * orbit_t_s, 0.45 * max(0.0, float(est_burn_s)))
    high_excess = v_inf_mag > 2.2 * norm(p0[1])
    best_align = -2.0
    best_mid_ep = t_dep_ns + int(round(t_mid_off_s * NS_PER_SECOND))
    for k in range(n_phase):
        ep_k = t_dep_ns + int(round(((k / float(n_phase)) * min(orbit_t_s, 21_600.0)) * NS_PER_SECOND))
        pk = _pose_src(ep_k + int(round(t_mid_off_s * NS_PER_SECOND)))
        if pk is None:
            continue
        r_hat_k = normalize(pk[0], fallback=(1.0, 0.0, 0.0))
        if high_excess:
            # High-excess torch burn wants starting position clear on the asymptote hemisphere
            score = dot(r_hat_k, u_inf)
        else:
            score = dot(r_hat_k, r_p_ideal)
        if score > best_align:
            best_align = score
            best_mid_ep = ep_k
    best_ep = max(t_dep_ns, best_mid_ep)

    # Refine escape velocity & finite burn vector at best_ep
    align_s = 10.0
    t_ign = best_ep + int(round(align_s * NS_PER_SECOND))
    if node.fidelity == "DOCKED" and node.docked_station_id and node.docked_berth_id:
        st_sv = catalogue.station_state_bci(node.docked_station_id, best_ep)
        ps_d = catalogue.port_state_bci(node.docked_station_id, node.docked_berth_id, best_ep)
        out_d = normalize(sub(ps_d.position_m, st_sv.position_m), fallback=(1.0, 0.0, 0.0))
        pr_a = propagate_universal(ps_d.position_m, add(ps_d.velocity_mps, scale(out_d, 0.1)), align_s, mu_src)
        pose_ign = (pr_a.r, pr_a.v) if pr_a.ok else (ps_d.position_m, ps_d.velocity_mps)
    else:
        pose_ign = _pose_src(t_ign)
    if pose_ign is None:
        return None
    r_ign, v_ign = pose_ign
    r_ign_mag = max(src_body.radius_m * 1.05, norm(r_ign))
    t_hat_ign = normalize(v_ign, fallback=normalize(cross(h_hat, r_ign), fallback=(0.0, 1.0, 0.0)))

    # Desired hyperbolic departure speed at r_ign: Oberth vis-viva v_hyp = sqrt(v_inf^2 + 2*mu/r)
    v_hyp_mag = math.sqrt(v_inf_mag * v_inf_mag + (2.0 * mu_src) / r_ign_mag)
    # Blend tangent prograde with outgoing asymptote component (including plane change component)
    e_hyp_actual = 1.0 + (r_ign_mag * v_inf_mag * v_inf_mag) / max(1.0, mu_src)
    # Asymptote-rotated tangent angle plus out-of-plane component
    v_desired_dir = normalize(
        add(scale(t_hat_ign, 0.65 if v_inf_mag < 3.0 * norm(v_ign) else 0.25), scale(u_inf, 0.35 if v_inf_mag < 3.0 * norm(v_ign) else 0.85)),
        fallback=t_hat_ign,
    )
    # For clean asymptote direction matching: solve exact rotated periapsis velocity plus out-of-plane projection
    v_plane_dir = normalize(
        add(v_inf_out, scale(t_hat_ign, norm(v_ign) * 0.4)),
        fallback=t_hat_ign,
    )
    # If ship is fast (fusion torch / high excess), direct asymptote dominates; if circular Oberth, tangent dominates
    if v_inf_mag > 2.5 * norm(v_ign):
        # Asymptote direction + direct excess
        v_target_ign = add(v_inf_out, scale(t_hat_ign, math.sqrt((2.0 * mu_src) / r_ign_mag) * 0.25))
        if norm(v_target_ign) < v_hyp_mag:
            v_target_ign = scale(normalize(v_target_ign, fallback=u_inf), v_hyp_mag)
    else:
        # Pure vis-viva Oberth magnitude in blended plane-change escape tangent
        h_esc = cross(r_ign, u_inf)
        if norm(h_esc) > 1e-6:
            t_esc = normalize(cross(normalize(h_esc), normalize(r_ign)), fallback=t_hat_ign)
            if dot(t_esc, t_hat_ign) < 0.0 and dot(t_esc, u_inf) < 0.0:
                t_esc = scale(t_esc, -1.0)
        else:
            t_esc = t_hat_ign
        # Small radial bend toward asymptote when e_hyp moderate
        esc_dir = normalize(add(scale(t_esc, 0.85), scale(u_inf, 0.30)), fallback=t_esc)
        v_target_ign = scale(esc_dir, v_hyp_mag)

    dv1_vec = sub(v_target_ign, v_ign)
    dv1_mag = norm(dv1_vec)
    # Clamp sanity and verify periapsis does not plunge into src_body
    el_check = orbital_elements(r_ign, add(v_ign, dv1_vec), mu_src)
    if el_check.regime != "RADIAL" and el_check.periapsis_m < src_body.radius_m * 0.98:
        if v_inf_mag > 2.2 * norm(v_ign):
            r_hat_ign = normalize(r_ign, fallback=(1.0, 0.0, 0.0))
            clear_dir = normalize(add(u_inf, scale(r_hat_ign, 0.65)), fallback=t_hat_ign)
            dv1_vec = sub(scale(clear_dir, v_hyp_mag), v_ign)
        else:
            dv1_vec = sub(scale(t_hat_ign, v_hyp_mag), v_ign)
        dv1_mag = norm(dv1_vec)

    return best_ep, r_ign, v_ign, dv1_vec, dv1_mag, r_ign, add(v_ign, dv1_vec)


def _sample_lca_trajectory(
    catalogue: CelestialCatalogue,
    lca_body_id: str,
    r0_lca: tuple[float, float, float],
    v0_lca: tuple[float, float, float],
    t0_ns: int,
    dur_s: float,
    *,
    n_points: int = 36,
) -> list[dict[str, Any]]:
    mu = catalogue.bodies[lca_body_id].gm_m3_s2
    samples: list[dict[str, Any]] = []
    frame_label = SOL_ICRF if lca_body_id == catalogue.root_body_id else f"BCI:{lca_body_id}"
    for k in range(n_points + 1):
        dt = dur_s * (k / max(1, n_points))
        pr = propagate_universal(r0_lca, v0_lca, dt, mu)
        if pr.ok:
            samples.append({
                "epoch_ns": str(t0_ns + int(round(dt * NS_PER_SECOND))),
                "frame_id": frame_label,
                "r_m": [round(c, 2) for c in pr.r],
                "v_mps": [round(c, 4) for c in pr.v],
            })
    return samples


def plan_interplanetary_transfer(
    catalogue: CelestialCatalogue,
    node: HybridShipNode,
    *,
    dest_station_id: str | None = None,
    dest_berth_id: str | None = None,
    dest_body_id: str | None = None,
    arrival_mode: str = "DOCK",
    depart_epoch_ns: int | None = None,
    min_fuel_reserve_kg: float = 30.0,
    max_wall_s: float = 4.5,
    max_revs: int = 1,
    depart_window_s: float | None = None,
    max_tof_s: float | None = None,
    profiles: tuple[str, ...] = ("FAST", "BALANCED", "FUEL_SAVER", "LOW_G", "LOW_SIG"),
    plan_candidate_cls: Any = None,
    stage_cls: Any = None,
    crew_g_band: str = DEFAULT_CREW_G_BAND,
    max_crew_g: float | None = None,
) -> dict[str, Any]:
    """Solve cross-body, multi-rev, low-thrust & alternate-mode planetary/interplanetary transfer candidates."""
    t_wall_start = time.perf_counter()
    band = normalize_crew_g_band(crew_g_band)
    if band is None:
        return {"ok": False, "reason": "INVALID_CREW_G_BAND", "detail": f"unsupported_crew_g_band:{crew_g_band}"}
    arr_mode = str(arrival_mode or "DOCK").upper()
    if arr_mode not in VALID_ARRIVAL_MODES:
        return {"ok": False, "reason": "INVALID_ARRIVAL_MODE", "detail": f"unsupported_arrival_mode:{arr_mode}"}
    if node.fidelity == "DESTROYED" or node.engineering.destroyed:
        return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": "ship_destroyed"}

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
        return {"ok": False, "reason": "OUTSIDE_MODEL", "detail": f"unknown_primary_or_dest_body:{src_body}->{dst_body}"}

    base_dep_ns = int(depart_epoch_ns if depart_epoch_ns is not None else node.epoch_ns)
    if base_dep_ns < node.epoch_ns:
        return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": "departure_in_past"}

    root_star = catalogue.root_body_id
    lca_body = lowest_common_body_ancestor(catalogue, src_body, dst_body)
    anchor_src = _anchor_under_lca(catalogue, src_body, lca_body)
    anchor_dst = _anchor_under_lca(catalogue, dst_body, lca_body)
    transfer_frame = SOL_ICRF if lca_body == root_star else f"BCI:{lca_body}"
    transfer_kind = "INTERPLANETARY" if lca_body == root_star else ("INTRA_SOI" if src_body == dst_body else "LOCAL_SYSTEM")

    mu_lca = catalogue.bodies[lca_body].gm_m3_s2
    lca_radius_m = catalogue.bodies[lca_body].radius_m

    # Determine origin & destination radii in LCA frame for Hohmann / synodic estimates
    if anchor_src == lca_body:
        sv_lca0 = catalogue.frames.transform(
            StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps),
            transfer_frame,
        )
        r1_lca = max(lca_radius_m * 1.05, norm(sv_lca0.position_m))
    else:
        el1 = catalogue.bodies[anchor_src].elements
        r1_lca = el1.a_m if el1 else lca_radius_m * 2.0

    if anchor_dst == lca_body:
        r2_lca = st_dest.elements.a_m if st_dest is not None else max(lca_radius_m * 1.8, r1_lca * 1.1)
    else:
        el2 = catalogue.bodies[anchor_dst].elements
        r2_lca = el2.a_m if el2 else r1_lca * 1.5

    dst_body_spec = catalogue.bodies[dst_body]
    capture_orbit_r = st_dest.elements.a_m if (st_dest is not None and st_dest.parent_body_id == dst_body) else max(dst_body_spec.radius_m * 1.45, dst_body_spec.radius_m + 350_000.0)
    if anchor_dst == dst_body:
        capture_body = dst_body
        r_cap_primary = capture_orbit_r
    else:
        capture_body = anchor_dst
        # If targeting a moon around giant planet, capture around moon directly or moon's orbit radius around planet
        if dst_body in catalogue.bodies and catalogue.bodies[dst_body].elements is not None:
            r_cap_primary = capture_orbit_r
        else:
            r_cap_primary = capture_orbit_r

    a_hoh = 0.5 * (r1_lca + r2_lca)
    t_hoh = math.pi * math.sqrt((a_hoh ** 3) / max(1.0, mu_lca))
    t_p1 = 2.0 * math.pi * math.sqrt((r1_lca ** 3) / max(1.0, mu_lca))
    t_p2 = 2.0 * math.pi * math.sqrt((r2_lca ** 3) / max(1.0, mu_lca))
    if abs(t_p1 - t_p2) > 1.0:
        t_syn = (t_p1 * t_p2) / abs(t_p1 - t_p2)
    else:
        t_syn = t_p1

    f_max = node.profile.max_available_thrust_n(
        available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
        mass_kg=node.engineering.total_mass_kg,
        thermal_derate=1.0,
    )
    m0 = node.engineering.total_mass_kg
    avail_fuel_kg = max(0.0, node.engineering.main_fuel_kg - float(min_fuel_reserve_kg))
    ve = node.profile.exhaust_velocity_mps
    max_dv_cap = ve * math.log(m0 / max(1.0, m0 - avail_fuel_kg)) if avail_fuel_kg > 0.0 else 0.0

    # Target light delay at request epoch
    ref_delay_s = 0.0
    src_sol0 = catalogue.frames.transform(
        StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps), SOL_ICRF
    ).position_m
    if st_dest is not None:
        dst_sv0 = catalogue.frames.transform(catalogue.station_state_bci(st_dest.station_id, node.epoch_ns), SOL_ICRF).position_m
    else:
        dst_sv0 = catalogue.body_state_sol(dst_body, node.epoch_ns).position_m
    ref_delay_s = light_delay_seconds(norm(sub(dst_sv0, src_sol0)))
    alternates = compute_alternate_stations(catalogue, src_body, dst_body, st_id)

    # Low-thrust ELECTRIC branch
    if node.profile.family == "ELECTRIC" and src_body != dst_body:
        return _plan_electric_interplanetary(
            catalogue=catalogue,
            node=node,
            src_body=src_body,
            dst_body=dst_body,
            anchor_src=anchor_src,
            anchor_dst=anchor_dst,
            lca_body=lca_body,
            st_dest=st_dest,
            dest_berth_id=dest_berth_id,
            arr_mode=arr_mode,
            transfer_frame=transfer_frame,
            r1_lca=r1_lca,
            r2_lca=r2_lca,
            r_cap_primary=capture_orbit_r,
            base_dep_ns=base_dep_ns,
            min_fuel_reserve_kg=min_fuel_reserve_kg,
            f_max=f_max,
            max_dv_cap=max_dv_cap,
            ref_delay_s=ref_delay_s,
            alternates=alternates,
            profiles=profiles,
            plan_candidate_cls=plan_candidate_cls,
            stage_cls=stage_cls,
            crew_g_band=band,
            max_crew_g=max_crew_g,
        )

    # Fast/Ballistic Lambert + Patched-Conic + Differential B-Plane Shooting for CHEMICAL / NTR / TORCH
    # Build scan grid respecting catalogue validity horizon
    max_valid_rem_s = max(3600.0, (catalogue.validity_end_ns - base_dep_ns) / float(NS_PER_SECOND) - 86_400.0)
    tof_cap_s = min(max_valid_rem_s * 0.85, float(max_tof_s) if max_tof_s else 12.0 * 365.25 * 86_400.0)

    max_win_s = min(t_syn, 420.0 * 86_400.0, max_valid_rem_s * 0.15)
    if depart_epoch_ns is not None and depart_window_s is None:
        wait_grid_s = (0.0,)
    else:
        win = float(depart_window_s) if depart_window_s is not None else max_win_s
        n_w = 8 if lca_body == root_star else 6
        wait_grid_s = tuple(round((win * k) / float(n_w), 1) for k in range(n_w + 1))

    # Build rich TOF grid spanning torch/hyperbolic short trips -> Hohmann -> multi-rev slow transfers
    if node.profile.family == "FUSION_TORCH":
        base_tof_muls = [0.05, 0.10, 0.20, 0.35, 0.55, 0.78, 0.95, 1.15, 1.45, 1.90, 2.50]
    elif lca_body != root_star:
        # Non-torch local-system (NTR/chemical): avoid extreme sub-Hohmann arcs requiring huge LEO finite-burn angles
        base_tof_muls = [0.45, 0.65, 0.85, 1.0, 1.25, 1.60, 2.10]
    else:
        base_tof_muls = [0.30, 0.50, 0.75, 0.95, 1.15, 1.45, 1.90, 2.50]
    if r2_lca > 8.0 * 149_597_870_700.0 or r1_lca > 8.0 * 149_597_870_700.0:
        # Outer-planet scale (Saturn-Neptune, Pluto): add day/month scales for fusion torch!
        base_tof_muls = [0.008, 0.015, 0.03, 0.06, 0.12, 0.25, 0.45, 0.75, 1.0] if node.profile.family == "FUSION_TORCH" else [0.45, 0.75, 1.0, 1.35]
    tof_candidates_s: list[float] = []
    for mul in base_tof_muls:
        ts = max(3600.0, t_hoh * mul)
        if ts <= tof_cap_s:
            tof_candidates_s.append(ts)
    # Also ensure explicit medium-horizon grid (20d, 60d, 120d, 200d) when in SOL_ICRF for torch
    if lca_body == root_star:
        for d in (12.0, 30.0, 75.0, 140.0, 220.0):
            ts = d * 86_400.0
            if ts <= tof_cap_s:
                tof_candidates_s.append(ts)
    tof_candidates_s = sorted(set(round(x, 1) for x in tof_candidates_s))

    def _lca_pose_of_anchor(body_id: str, ep_ns: int) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        if body_id == lca_body:
            if body_id == src_body:
                sv_s = catalogue.frames.transform(
                    StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps), transfer_frame
                )
                dt_l = (ep_ns - node.epoch_ns) / float(NS_PER_SECOND)
                pr_l = propagate_universal(sv_s.position_m, sv_s.velocity_mps, dt_l, mu_lca)
                return (pr_l.r, pr_l.v) if pr_l.ok else (sv_s.position_m, sv_s.velocity_mps)
            assert st_dest is not None
            ps = catalogue.station_state_bci(st_dest.station_id, ep_ns)
            return ps.position_m, ps.velocity_mps
        sv_b = catalogue.body_state_sol(body_id, ep_ns)
        sv_p = catalogue.body_state_sol(lca_body, ep_ns)
        return sub(sv_b.position_m, sv_p.position_m), sub(sv_b.velocity_mps, sv_p.velocity_mps)

    # Evaluate valid Lambert branches across departure waits & TOFs
    evaluated: list[dict[str, Any]] = []
    saw_relativistic_only = False
    saw_insufficient_fuel = False
    best_required_dv = math.inf

    for wait_s in wait_grid_s:
        if time.perf_counter() - t_wall_start > max_wall_s * 0.72:
            break
        t_dep_ns = base_dep_ns + int(round(wait_s * NS_PER_SECOND))
        r1_vec, v1_body = _lca_pose_of_anchor(anchor_src, t_dep_ns)

        # Departure local orbit escape specifics
        mu_src = catalogue.bodies[src_body].gm_m3_s2
        if node.fidelity == "DOCKED" and node.docked_station_id and node.docked_berth_id:
            r_src_orb = norm(catalogue.port_state_bci(node.docked_station_id, node.docked_berth_id, t_dep_ns).position_m)
        else:
            r_src_orb = max(catalogue.bodies[src_body].radius_m * 1.05, norm(node.position_m))
        v_esc_sq_src = (2.0 * mu_src / r_src_orb) if src_body != lca_body else 0.0
        v_loc_src = math.sqrt(mu_src / r_src_orb) if src_body != lca_body else norm(v1_body)

        # Additional moon-escape hop if src_body is a moon under anchor_src (e.g. titan -> saturn -> sol)
        moon_esc_src_dv = 0.0
        if src_body != anchor_src and anchor_src != lca_body:
            mu_anc = catalogue.bodies[anchor_src].gm_m3_s2
            el_m = catalogue.bodies[src_body].elements
            if el_m is not None:
                v_m_orb = math.sqrt(mu_anc / el_m.a_m)
                moon_esc_src_dv = max(0.0, (math.sqrt(2.0) - 1.0) * v_m_orb)

        mu_dst = catalogue.bodies[dst_body].gm_m3_s2
        v_esc_sq_dst = (2.0 * mu_dst / capture_orbit_r) if anchor_dst != lca_body else 0.0
        v_loc_dst = math.sqrt(mu_dst / capture_orbit_r) if anchor_dst != lca_body else 0.0

        moon_cap_dst_dv = 0.0
        if dst_body != anchor_dst and anchor_dst != lca_body:
            mu_anc_d = catalogue.bodies[anchor_dst].gm_m3_s2
            el_md = catalogue.bodies[dst_body].elements
            if el_md is not None:
                v_md = math.sqrt(mu_anc_d / el_md.a_m)
                moon_cap_dst_dv = max(0.0, (math.sqrt(2.0) - 1.0) * v_md)

        for tof_s in tof_candidates_s:
            t_arr_ns = t_dep_ns + int(round(tof_s * NS_PER_SECOND))
            if t_arr_ns >= catalogue.validity_end_ns:
                continue
            r2_vec, v2_body = _lca_pose_of_anchor(anchor_dst, t_arr_ns)

            # Solve 0..max_revs prograde branches cleanly; add short-way retrograde branch only when needed or ultra-fast hyperbolic
            branches = list(solve_lambert_multi_rev(r1_vec, r2_vec, tof_s, mu_lca, prograde=True, max_revs=max_revs))
            if norm(r1_vec) > 0.0 and norm(r2_vec) > 0.0:
                min_pg_v1 = min((norm(sub(b.v1_mps, v1_body)) for b in branches), default=math.inf)
                if (not branches) or (lca_body == root_star and min_pg_v1 > 45_000.0):
                    retro_0 = solve_lambert_multi_rev(r1_vec, r2_vec, tof_s, mu_lca, prograde=False, max_revs=0)
                    branches.extend(retro_0)
            for br in branches:
                if not check_non_relativistic(norm(br.v1_mps)) or not check_non_relativistic(norm(br.v2_mps)):
                    saw_relativistic_only = True
                    continue
                if lca_body == root_star:
                    # Check safe solar clearance (>10 solar radii) & peak heliocentric speed
                    el_c = orbital_elements(r1_vec, br.v1_mps, mu_lca)
                    if el_c.periapsis_m <= lca_radius_m * 10.0:
                        continue
                    v_max_peri = math.sqrt(max(0.0, 2.0 * (el_c.specific_energy_j_kg + mu_lca / el_c.periapsis_m)))
                    if not check_non_relativistic(v_max_peri * 1.05):
                        saw_relativistic_only = True
                        continue
                else:
                    el_c = orbital_elements(r1_vec, br.v1_mps, mu_lca)
                    if el_c.periapsis_m <= lca_radius_m * 1.04:
                        continue

                v_inf1 = sub(br.v1_mps, v1_body)
                v_inf2 = sub(v2_body, br.v2_mps)
                v1_inf_mag = norm(v_inf1)
                v2_inf_mag = norm(v_inf2)

                if src_body == lca_body:
                    dv1_est = v1_inf_mag
                else:
                    dv1_est = max(1.0, math.sqrt(v1_inf_mag * v1_inf_mag + v_esc_sq_src) - v_loc_src) + moon_esc_src_dv

                if arr_mode == "FLYBY":
                    dv2_est = 0.0
                elif anchor_dst == lca_body:
                    dv2_est = v2_inf_mag
                else:
                    dv2_est = max(1.0, math.sqrt(v2_inf_mag * v2_inf_mag + v_esc_sq_dst) - v_loc_dst) + moon_cap_dst_dv

                # Total Δv budget including MCC & rendezvous allowance (15% + 12 m/s)
                dv_tot_est = (dv1_est + dv2_est) * 1.15 + 12.0
                best_required_dv = min(best_required_dv, dv_tot_est)
                if dv_tot_est > max_dv_cap:
                    saw_insufficient_fuel = True
                    continue

                # Compute propellant & check thermal / continuous burn duty
                fuel_need = propellant_required_kg(m0, dv_tot_est, node.profile.isp_s)
                if fuel_need > avail_fuel_kg:
                    saw_insufficient_fuel = True
                    continue

                evaluated.append({
                    "wait_s": wait_s,
                    "t_dep_ns": t_dep_ns,
                    "tof_s": tof_s,
                    "t_arr_ns": t_arr_ns,
                    "n_rev": br.n_rev,
                    "branch": br.branch,
                    "v_helio_1": br.v1_mps,
                    "v_helio_2": br.v2_mps,
                    "v_inf1": v_inf1,
                    "v_inf2": v_inf2,
                    "r1_lca": r1_vec,
                    "r2_lca": r2_vec,
                    "dv1_est": dv1_est,
                    "dv2_est": dv2_est,
                    "dv_tot_est": dv_tot_est,
                    "fuel_need": fuel_need,
                })

    if not evaluated:
        if saw_insufficient_fuel:
            return {
                "ok": False,
                "reason": "INSUFFICIENT_RESOURCES",
                "detail": f"required_dv={best_required_dv:.1f}m/s>available_dv={max_dv_cap:.1f}m/s",
                "required_dv_mps": round(best_required_dv, 2),
                "available_dv_mps": round(max_dv_cap, 2),
            }
        if saw_relativistic_only:
            return {
                "ok": False,
                "reason": "OUTSIDE_MODEL",
                "detail": "non_relativistic_speed_ceiling_exceeded_0.01c",
            }
        return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": "no_valid_transfer_window_within_constraints"}

    # Pick distinct Pareto-diverse winners for requested profiles!
    profile_throttle: dict[str, float] = {
        "FAST": 1.00,
        "BALANCED": 0.85,
        "FUEL_SAVER": 0.70,
        "LOW_G": 0.35,
        "LOW_SIG": 0.25,
    }
    dv_min_obs = min(e["dv_tot_est"] for e in evaluated)
    tof_min_obs = min(e["wait_s"] + e["tof_s"] for e in evaluated)

    def _pick_for_profile(pname: str) -> dict[str, Any]:
        if pname == "FAST":
            return min(evaluated, key=lambda e: (e["wait_s"] + e["tof_s"], e["dv_tot_est"]))
        if pname == "FUEL_SAVER":
            return min(evaluated, key=lambda e: (e["dv_tot_est"], e["wait_s"] + e["tof_s"]))
        if pname == "BALANCED":
            return min(
                evaluated,
                key=lambda e: 0.55 * (e["dv_tot_est"] / max(1.0, dv_min_obs)) + 0.45 * ((e["wait_s"] + e["tof_s"]) / max(1.0, tof_min_obs)),
            )
        # LOW_G / LOW_SIG prefer minimum propellant and gentler transfers
        return min(evaluated, key=lambda e: (e["dv_tot_est"] * 1.1 + 0.1 * (e["wait_s"] / 86400.0), e["tof_s"]))

    # Radiative heat rejection capacity so planned burns never exceed ship's radiator ceiling
    area_eff = node.engineering.radiator_area_m2 if node.engineering.radiator_deployed else node.engineering.radiator_area_m2 * 0.08
    t_safe_k = max(320.0, node.engineering.t_warn_k - 15.0)
    rad_w_max = max(
        0.0,
        2.0 * node.engineering.radiator_emissivity * STEFAN_BOLTZMANN * area_eff
        * ((t_safe_k ** 4) - (max(0.0, node.engineering.t_ambient_k) ** 4))
        - 0.15 * node.engineering.hotel_load_w,
    )
    q_buf_j = node.engineering.heat_capacity_j_k * max(10.0, (node.engineering.t_warn_k - 25.0) - node.engineering.temp_k)
    f_min_floor = max(1.0, f_max * max(node.profile.min_throttle, 0.04))

    def _thermal_safe_thrust(f_want: float, dv_est: float) -> float:
        fuel_est = propellant_required_kg(m0, dv_est, node.profile.isp_s)
        dur_est = max(1.0, fuel_est / max(1e-9, max(1.0, f_want) / ve))
        q_gen = node.profile.waste_heat_w(f_want)
        if q_gen <= rad_w_max:
            return f_want
        if (q_gen - rad_w_max) * dur_est <= q_buf_j * 0.75:
            return f_want
        q_allow = rad_w_max + (q_buf_j * 0.75) / max(60.0, dur_est * 2.5)
        f_lim = (2.0 * q_allow) / max(1e-6, ve * max(1e-6, node.profile.heat_fraction))
        return max(f_min_floor, min(f_want, f_lim))

    candidates: list[Any] = []
    failure_reasons: list[str] = []
    for pname in profiles:
        if time.perf_counter() - t_wall_start > max_wall_s:
            break
        pick = _pick_for_profile(pname)
        thr_frac = profile_throttle.get(pname, 0.85)
        prof_g_cap = None if (pname == "FAST" and band != DEFAULT_CREW_G_BAND) else BALLISTIC_PROFILE_MAX_G.get(pname)
        eff_crew_g = resolve_crew_g_cap(crew_g_band=band, max_crew_g=max_crew_g, profile_cap_g=prof_g_cap)
        f_crew_lim = max(1.0, m0 * eff_crew_g * G0_MPS2)
        f_burn = min(f_crew_lim, _thermal_safe_thrust(max(1.0, f_max * thr_frac), max(pick["dv1_est"], pick["dv2_est"])))

        t_dep_plan_ns = pick["t_dep_ns"]
        est_b1_s = max(1.0, propellant_required_kg(m0, pick["dv1_est"], node.profile.isp_s) / max(1e-9, f_burn / ve))
        mu_src_cur = catalogue.bodies[src_body].gm_m3_s2
        r_orb_src_est = max(catalogue.bodies[src_body].radius_m * 1.05, norm(node.position_m))
        t_orb_src_s = 2.0 * math.pi * math.sqrt((r_orb_src_est ** 3) / max(1.0, mu_src_cur))
        # Phased Oberth escape solution from ship's actual local orbit
        if src_body == lca_body:
            best_dep_ns = t_dep_plan_ns
            r_ign, v_ign = _lca_pose_of_anchor(src_body, t_dep_plan_ns)
            v_helio_1_use = pick["v_helio_1"]
            dv1_vec = sub(v_helio_1_use, v_ign)
            dv1 = norm(dv1_vec)
            if t_orb_src_s > 60.0 and pick["tof_s"] > t_orb_src_s * 1.5:
                t_arr_fix_ns = pick["t_arr_ns"]
                t_mid_off = min(0.35 * t_orb_src_s, 0.45 * est_b1_s)
                best_cost = math.inf
                for k_ph in range(24):
                    tk_ns = t_dep_plan_ns + int(round(((k_ph / 24.0) * t_orb_src_s) * NS_PER_SECOND))
                    if tk_ns >= t_arr_fix_ns - 600 * NS_PER_SECOND:
                        continue
                    r_k, v_k = _lca_pose_of_anchor(src_body, tk_ns + int(round((10.0 + t_mid_off) * NS_PER_SECOND)))
                    dt_k = (t_arr_fix_ns - (tk_ns + int(round((10.0 + t_mid_off) * NS_PER_SECOND)))) / float(NS_PER_SECOND)
                    br_k = solve_lambert_multi_rev(r_k, pick["r2_lca"], dt_k, mu_lca, prograde=True, max_revs=0)
                    if not br_k:
                        continue
                    v1_k = br_k[0].v1_mps
                    align_cos = dot(normalize(v_k), normalize(v1_k))
                    if align_cos < 0.0:
                        continue
                    dv_vec_k = sub(v1_k, v_k)
                    cost = norm(dv_vec_k) + 2500.0 * (1.0 - align_cos)
                    if cost < best_cost:
                        best_cost = cost
                        best_dep_ns = tk_ns
                        r_ign, v_ign = r_k, v_k
                        dv1_vec = dv_vec_k
                        dv1 = norm(dv_vec_k)
                        v_helio_1_use = v1_k
            pick = dict(pick)
            pick["v_helio_1"] = v_helio_1_use
        else:
            esc = _oberth_escape_vector(catalogue, node, src_body, lca_body, t_dep_plan_ns, pick["v_helio_1"], f_burn, est_burn_s=est_b1_s)
            if esc is None:
                failure_reasons.append(f"{pname}:NO_FEASIBLE_ROUTE")
                continue
            best_dep_ns, r_ign, v_ign, dv1_vec, dv1, _, _ = esc
            f_burn = _thermal_safe_thrust(f_burn, dv1)

        ve_cur = node.profile.exhaust_velocity_mps
        fuel1_kg = propellant_required_kg(m0, dv1, node.profile.isp_s)
        dur1_s = max(1.0, fuel1_kg / max(1e-9, f_burn / ve_cur))

        dv2 = pick["dv2_est"]
        fuel2_kg = propellant_required_kg(max(1.0, m0 - fuel1_kg), dv2, node.profile.isp_s)
        dur2_s = max(1.0, fuel2_kg / max(1e-9, f_burn / ve_cur)) if dv2 > 0.0 else 0.0

        # MCC + terminal rendezvous fuel margin
        mcc_dv = max(12.0, (dv1 + dv2) * 0.12)
        mcc_fuel = propellant_required_kg(max(1.0, m0 - fuel1_kg - fuel2_kg), mcc_dv, node.profile.isp_s)
        est_fuel_kg = fuel1_kg + fuel2_kg + mcc_fuel
        if est_fuel_kg > avail_fuel_kg:
            failure_reasons.append(f"{pname}:INSUFFICIENT_RESOURCES")
            continue

        align_s = 10.0
        tof_s = pick["tof_s"]
        coast_total_s = max(180.0, tof_s - dur1_s)
        c1_s = coast_total_s * 0.42
        mcc1_s = max(20.0, min(600.0, coast_total_s * 0.02))
        c2_s = coast_total_s * 0.38
        mcc2_s = max(20.0, min(600.0, coast_total_s * 0.02))
        c3_s = max(60.0, coast_total_s - c1_s - c2_s - mcc1_s - mcc2_s)

        t_s0 = best_dep_ns
        t_s1 = t_s0 + int(round(align_s * NS_PER_SECOND))
        t_s2 = t_s1 + int(round(dur1_s * NS_PER_SECOND))
        t_s3 = t_s2 + int(round(c1_s * NS_PER_SECOND))
        t_s4 = t_s3 + int(round(mcc1_s * NS_PER_SECOND))
        t_s5 = t_s4 + int(round(c2_s * NS_PER_SECOND))
        t_s6 = t_s5 + int(round(mcc2_s * NS_PER_SECOND))
        t_s7 = t_s6 + int(round(c3_s * NS_PER_SECOND))

        t_arr_target_ns = t_s7
        capture_body_use = dst_body if (anchor_dst == dst_body or lca_body != catalogue.root_body_id) else anchor_dst
        # Compute accurate capture target radius around capture_body_use
        if capture_body_use == dst_body:
            r_cap_use = capture_orbit_r
        else:
            el_sub = catalogue.bodies[dst_body].elements
            r_cap_use = max(catalogue.bodies[capture_body_use].radius_m * 1.4, el_sub.a_m * 0.9 if el_sub else capture_orbit_r)

        plan_id = f"plan_{node.ship_id}_{pname.lower()}_{uuid.uuid4().hex[:8]}"
        mcc_params = {
            "mode": "bplane_mcc",
            "lca_body_id": lca_body,
            "target_body_id": capture_body_use,
            "final_body_id": dst_body,
            "dest_station_id": st_id,
            "dest_berth_id": dest_berth_id,
            "arrival_epoch_ns": str(t_arr_target_ns),
            "arrival_mode": arr_mode,
            "aim_radius_m": float(r_cap_use),
        }

        stages = [
            stage_cls(
                sequence=0, manoeuvre_id=f"{plan_id}_s0_align", kind="ALIGN",
                earliest_ns=t_s0, latest_ns=t_s1, duration_s=align_s,
                direction_bci=normalize(dv1_vec, fallback=(1.0, 0.0, 0.0)),
                notes=f"Align for {src_body.upper()} -> {dst_body.upper()} departure",
            ),
            stage_cls(
                sequence=1, manoeuvre_id=f"{plan_id}_s1_depart", kind="BURN",
                earliest_ns=t_s1, latest_ns=t_s2, duration_s=dur1_s,
                thrust_n=f_burn,
                direction_bci=normalize(dv1_vec, fallback=(1.0, 0.0, 0.0)),
                direction_mode="FIXED",
                target_dv_mps=dv1,
                notes=f"Escape & transfer injection burn ({dv1:.1f} m/s, {dur1_s:.1f}s)",
                params={
                    "mode": "interplanetary_escape",
                    "src_body_id": src_body,
                    "lca_body_id": lca_body,
                    "target_v_lca": [round(x, 6) for x in pick["v_helio_1"]],
                    "v_inf_lca": [round(x, 6) for x in pick["v_inf1"]],
                    "target_r_ign_m": [round(x, 2) for x in r_ign],
                    "t_orb_src_s": round(t_orb_src_s, 2),
                },
            ),
            stage_cls(
                sequence=2, manoeuvre_id=f"{plan_id}_s2_coast1", kind="COAST",
                earliest_ns=t_s2, latest_ns=t_s3, duration_s=c1_s,
                notes=f"Transfer coast leg 1 ({c1_s / 86400.0:.2f} d)",
            ),
            stage_cls(
                sequence=3, manoeuvre_id=f"{plan_id}_s3_mcc1", kind="CORRECT",
                earliest_ns=t_s3, latest_ns=t_s4, duration_s=mcc1_s,
                thrust_n=f_burn,
                direction_mode="B_PLANE_MCC",
                target_dv_mps=mcc_dv * 0.5,
                notes="Closed-loop N-body B-plane midcourse correction #1",
                params={**mcc_params, "mcc_index": 1},
            ),
            stage_cls(
                sequence=4, manoeuvre_id=f"{plan_id}_s4_coast2", kind="COAST",
                earliest_ns=t_s4, latest_ns=t_s5, duration_s=c2_s,
                notes=f"Transfer coast leg 2 ({c2_s / 86400.0:.2f} d)",
            ),
            stage_cls(
                sequence=5, manoeuvre_id=f"{plan_id}_s5_mcc2", kind="CORRECT",
                earliest_ns=t_s5, latest_ns=t_s6, duration_s=mcc2_s,
                thrust_n=f_burn,
                direction_mode="B_PLANE_MCC",
                target_dv_mps=mcc_dv * 0.5,
                notes="Approach corridor B-plane correction #2",
                params={**mcc_params, "mcc_index": 2},
            ),
            stage_cls(
                sequence=6, manoeuvre_id=f"{plan_id}_s6_approach", kind="COAST",
                earliest_ns=t_s6, latest_ns=t_s7, duration_s=c3_s,
                notes=f"Final approach coast to {capture_body_use.upper()} capture corridor",
                params={
                    "mode": "approach_to_periapsis",
                    "target_body_id": capture_body_use,
                    "capture_radius_m": float(r_cap_use),
                    "arrival_mode": arr_mode,
                    "est_capture_dur_s": float(dur2_s),
                },
            ),
        ]

        t_cursor = t_s7
        seq = 7
        if arr_mode == "FLYBY":
            t_fb = t_cursor + 120 * NS_PER_SECOND
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_flyby", kind="HOLD",
                    earliest_ns=t_cursor, latest_ns=t_fb, duration_s=120.0,
                    notes=f"Gravity-sampled {capture_body_use.upper()} flyby periapsis verification",
                    params={"mode": "flyby_verify", "target_body_id": capture_body_use, "final_body_id": dst_body},
                )
            )
            t_cursor = t_fb
            seq += 1
        else:
            ins_dur = max(120.0, dur2_s * 1.35)
            t_ins = t_cursor + int(round(ins_dur * NS_PER_SECOND))
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_insert", kind="INSERT",
                    earliest_ns=t_cursor, latest_ns=t_ins, duration_s=ins_dur,
                    thrust_n=f_burn,
                    direction_mode="CAPTURE_ORBIT",
                    target_dv_mps=dv2,
                    notes=f"Periapsis capture & orbit stabilization around {capture_body_use.upper()}",
                    params={
                        "mode": "dynamic_capture",
                        "target_body_id": capture_body_use,
                        "final_body_id": dst_body,
                        "dest_station_id": st_id,
                        "dest_berth_id": dest_berth_id,
                        "target_orbit_radius_m": float(r_cap_use),
                        "arrival_mode": arr_mode,
                    },
                )
            )
            t_cursor = t_ins
            seq += 1

        if arr_mode == "ORBIT" and dst_body != capture_body_use:
            hop_dur = 172_800.0
            t_hop = t_cursor + int(round(hop_dur * NS_PER_SECOND))
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_moon_orbit", kind="INSERT",
                    earliest_ns=t_cursor, latest_ns=t_hop, duration_s=hop_dur,
                    thrust_n=f_burn,
                    direction_mode="TARGET_PORT",
                    target_station_id=st_id,
                    target_berth_id=dest_berth_id,
                    notes=f"Moon transfer & orbit capture around {dst_body.upper()}",
                    params={
                        "mode": "moon_orbit_hop",
                        "target_body_id": dst_body,
                        "target_orbit_radius_m": float(capture_orbit_r),
                        "dest_station_id": st_id,
                        "arrival_mode": "ORBIT",
                    },
                )
            )
            t_cursor = t_hop
            seq += 1

        if arr_mode in ("RENDEZVOUS", "DOCK") and st_id is not None:
            rv_dur = 28_800.0 if dst_body == capture_body_use else 172_800.0
            t_rv = t_cursor + int(round(rv_dur * NS_PER_SECOND))
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_rendezvous", kind="RENDEZVOUS",
                    earliest_ns=t_cursor, latest_ns=t_rv, duration_s=rv_dur,
                    thrust_n=f_burn,
                    direction_mode="TARGET_PORT",
                    target_station_id=st_id,
                    target_berth_id=dest_berth_id,
                    notes=f"Phasing & terminal rendezvous to {st_id}:{dest_berth_id}",
                    params={"mode": "interplanetary_rendezvous", "target_body_id": dst_body},
                )
            )
            t_cursor = t_rv
            seq += 1

        if arr_mode == "DOCK" and st_id is not None:
            t_dk = t_cursor + 60 * NS_PER_SECOND
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_dock", kind="DOCK",
                    earliest_ns=t_cursor, latest_ns=t_dk, duration_s=10.0,
                    target_station_id=st_id,
                    target_berth_id=dest_berth_id,
                    notes=f"Hard latch at {st_id}:{dest_berth_id}",
                )
            )
            t_cursor = t_dk

        samples = _sample_lca_trajectory(catalogue, lca_body, pick["r1_lca"], pick["v_helio_1"], t_s2, tof_s, n_points=36)
        warnings_list: list[str] = []
        if pick["wait_s"] > 60.0:
            warnings_list.append(f"departure_window_wait_{int(round(pick['wait_s']))}s")
        if pick["n_rev"] > 0:
            warnings_list.append(f"multi_rev_{pick['n_rev']}_{pick['branch'].lower()}")
        if dur1_s > node.profile.max_continuous_burn_s:
            warnings_list.append("extended_burn_beyond_nominal_continuous_duty")

        cand = plan_candidate_cls(
            plan_id=plan_id,
            profile_name=pname,
            ship_id=node.ship_id,
            primary_body_id=node.primary_body_id,
            dest_station_id=st_id,
            dest_berth_id=dest_berth_id,
            dest_body_id=dst_body,
            arrival_mode=arr_mode,
            transfer_kind=transfer_kind,
            trajectory_frame=transfer_frame,
            n_revs=int(pick["n_rev"]),
            depart_window_wait_s=float(pick["wait_s"]),
            alternate_stations=list(alternates),
            drive_profile_id=node.profile.profile_id,
            light_delay_s=float(ref_delay_s),
            depart_epoch_ns=t_s0,
            arrival_epoch_ns=t_cursor,
            valid_until_ns=t_s0 + 3600 * NS_PER_SECOND,
            total_dv_mps=float(dv1 + dv2 + mcc_dv),
            estimated_propellant_kg=float(est_fuel_kg),
            fuel_reserve_after_kg=max(0.0, node.engineering.main_fuel_kg - est_fuel_kg),
            peak_temp_k=min(node.engineering.t_warn_k - 25.0, node.engineering.temp_k + min(240.0, dur1_s * 0.25)),
            stages=stages,
            trajectory_samples=samples,
            warnings=warnings_list,
            min_fuel_reserve_kg=float(min_fuel_reserve_kg),
            crew_g_band=band,
            max_crew_g=round(eff_crew_g, 4),
        )
        candidates.append(cand)

    if not candidates:
        reason = "INSUFFICIENT_RESOURCES" if any("INSUFFICIENT_RESOURCES" in f for f in failure_reasons) else "NO_FEASIBLE_ROUTE"
        return {"ok": False, "reason": reason, "details": failure_reasons}

    return {
        "ok": True,
        "ship_id": node.ship_id,
        "dest_station_id": st_id,
        "dest_berth_id": dest_berth_id,
        "dest_body_id": dst_body,
        "arrival_mode": arr_mode,
        "transfer_kind": transfer_kind,
        "trajectory_frame": transfer_frame,
        "light_delay_s": round(ref_delay_s, 4),
        "alternate_stations": alternates,
        "hohmann_reference": {
            "r1_m": r1_lca,
            "r2_m": r2_lca,
            "mu_m3_s2": mu_lca,
            "t_transfer_s": t_hoh,
            "lca_body_id": lca_body,
        },
        "candidates": candidates,
    }


def _plan_electric_interplanetary(
    *,
    catalogue: CelestialCatalogue,
    node: HybridShipNode,
    src_body: str,
    dst_body: str,
    anchor_src: str,
    anchor_dst: str,
    lca_body: str,
    st_dest: Any,
    dest_berth_id: str | None,
    arr_mode: str,
    transfer_frame: str,
    r1_lca: float,
    r2_lca: float,
    r_cap_primary: float,
    base_dep_ns: int,
    min_fuel_reserve_kg: float,
    f_max: float,
    max_dv_cap: float,
    ref_delay_s: float,
    alternates: list[dict[str, Any]],
    profiles: tuple[str, ...],
    plan_candidate_cls: Any,
    stage_cls: Any,
    crew_g_band: str = DEFAULT_CREW_G_BAND,
    max_crew_g: float | None = None,
) -> dict[str, Any]:
    """Build low-thrust electric spiral-escape -> Lambert-steered cruise -> spiral-capture plans (A17, §7.1)."""
    if f_max <= 1e-6:
        return {"ok": False, "reason": "INSUFFICIENT_RESOURCES", "detail": "zero_available_electric_thrust"}
    m0 = node.engineering.total_mass_kg
    avail_fuel_kg = max(0.0, node.engineering.main_fuel_kg - float(min_fuel_reserve_kg))
    ve = node.profile.exhaust_velocity_mps
    mu_lca = catalogue.bodies[lca_body].gm_m3_s2
    mu_src = catalogue.bodies[src_body].gm_m3_s2
    mu_dst = catalogue.bodies[dst_body].gm_m3_s2

    if node.fidelity == "DOCKED" and node.docked_station_id and node.docked_berth_id:
        r0_src = norm(catalogue.port_state_bci(node.docked_station_id, node.docked_berth_id, base_dep_ns).position_m)
    else:
        r0_src = max(catalogue.bodies[src_body].radius_m * 1.05, norm(node.position_m))

    # Edelbaum low-thrust spiral escape Δv (~v_circ) + heliocentric transfer Δv + spiral capture
    el_cur = orbital_elements(node.position_m, node.velocity_mps, mu_src) if src_body != lca_body else None
    already_unbound = (src_body == lca_body) or (el_cur is not None and el_cur.specific_energy_j_kg >= 0.0)
    dv_esc = 0.0 if already_unbound else math.sqrt(mu_src / r0_src) * 1.02

    v1_lca = math.sqrt(mu_lca / r1_lca)
    v2_lca = math.sqrt(mu_lca / r2_lca)
    el1 = catalogue.bodies[anchor_src].elements if anchor_src != lca_body else None
    el2 = catalogue.bodies[anchor_dst].elements if anchor_dst != lca_body else None
    di_lca = abs((el1.i_rad if el1 else 0.0) - (el2.i_rad if el2 else 0.0))
    # Edelbaum low-thrust transfer Δv between circular inclined orbits: sqrt(v1^2 + v2^2 - 2 v1 v2 cos(pi/2 * di))
    dv_helio = math.sqrt(max(0.0, v1_lca * v1_lca + v2_lca * v2_lca - 2.0 * v1_lca * v2_lca * math.cos(0.5 * math.pi * di_lca)))
    dv_helio = max(dv_helio, 0.25 * abs(v1_lca - v2_lca) + 120.0)

    dv_cap = 0.0 if (arr_mode == "FLYBY" or anchor_dst == lca_body) else math.sqrt(mu_dst / r_cap_primary) * 1.02
    dv_tot = (dv_esc + dv_helio + dv_cap) * 1.10

    if dv_tot > max_dv_cap:
        return {
            "ok": False,
            "reason": "INSUFFICIENT_RESOURCES",
            "detail": f"electric_dv={dv_tot:.1f}m/s>available_dv={max_dv_cap:.1f}m/s",
            "required_dv_mps": round(dv_tot, 2),
            "available_dv_mps": round(max_dv_cap, 2),
        }

    # Check peak solar speed against non-relativistic ceiling
    if not check_non_relativistic(max(v1_lca, v2_lca) * 1.25):
        return {"ok": False, "reason": "OUTSIDE_MODEL", "detail": "non_relativistic_speed_ceiling_exceeded_0.01c"}

    thr_map = {"FAST": 1.00, "BALANCED": 0.90, "FUEL_SAVER": 0.80, "LOW_G": 0.65, "LOW_SIG": 0.50}
    candidates: list[Any] = []
    capture_body_use = dst_body if (anchor_dst == dst_body or lca_body != catalogue.root_body_id) else anchor_dst
    st_id = st_dest.station_id if st_dest is not None else None
    t_hoh = math.pi * math.sqrt(((0.5 * (r1_lca + r2_lca)) ** 3) / max(1.0, mu_lca))

    for pname in profiles:
        thr = thr_map.get(pname, 0.85)
        f_burn = max(0.5, f_max * thr)
        mdot = f_burn / ve
        fuel_tot = propellant_required_kg(m0, dv_tot, node.profile.isp_s)
        if fuel_tot > avail_fuel_kg:
            continue

        dur_esc = propellant_required_kg(m0, dv_esc, node.profile.isp_s) / mdot if dv_esc > 0.0 else 0.0
        dur_hel = propellant_required_kg(max(1.0, m0 * 0.92), dv_helio, node.profile.isp_s) / mdot
        dur_cap = propellant_required_kg(max(1.0, m0 - fuel_tot * 0.7), dv_cap, node.profile.isp_s) / mdot if dv_cap > 0.0 else 0.0

        # Ensure realistic coast + electric burn horizon
        tof_lca = max(dur_hel, t_hoh * (0.95 / max(0.5, thr)))
        t_arr_target_ns = base_dep_ns + int(round((10.0 + dur_esc + tof_lca) * NS_PER_SECOND))
        if t_arr_target_ns >= catalogue.validity_end_ns:
            continue

        plan_id = f"plan_{node.ship_id}_{pname.lower()}_lt_{uuid.uuid4().hex[:8]}"
        t_cur = base_dep_ns
        stages = []
        seq = 0

        t_al = t_cur + 10 * NS_PER_SECOND
        stages.append(
            stage_cls(
                sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_align", kind="ALIGN",
                earliest_ns=t_cur, latest_ns=t_al, duration_s=10.0,
                direction_bci=(1.0, 0.0, 0.0),
                notes="Deploy ion array & orient prograde for continuous low-thrust departure",
            )
        )
        t_cur = t_al
        seq += 1

        if dur_esc > 1.0:
            t_esc = t_cur + int(round(dur_esc * NS_PER_SECOND))
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_spiral_esc", kind="BURN",
                    earliest_ns=t_cur, latest_ns=t_esc, duration_s=dur_esc,
                    thrust_n=f_burn,
                    direction_mode="PROGRADE",
                    target_dv_mps=dv_esc,
                    notes=f"Low-thrust spiral escape from {src_body.upper()} ({dv_esc:.1f} m/s)",
                    params={"mode": "electric_spiral_escape", "src_body_id": src_body, "lca_body_id": lca_body},
                )
            )
            t_cur = t_esc
            seq += 1

        t_hel_end = t_cur + int(round(tof_lca * NS_PER_SECOND))
        stages.append(
            stage_cls(
                sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_lt_cruise", kind="CORRECT",
                earliest_ns=t_cur, latest_ns=t_hel_end, duration_s=tof_lca,
                thrust_n=f_burn,
                direction_mode="LOW_THRUST_STEER",
                target_dv_mps=dv_helio,
                notes=f"Continuous power-limited Lambert-steered transit to {dst_body.upper()}",
                params={
                    "mode": "low_thrust_steer",
                    "lca_body_id": lca_body,
                    "target_body_id": capture_body_use,
                    "final_body_id": dst_body,
                    "dest_station_id": st_id,
                    "dest_berth_id": dest_berth_id,
                    "arrival_epoch_ns": str(t_hel_end),
                    "arrival_mode": arr_mode,
                    "aim_radius_m": float(r_cap_primary),
                },
            )
        )
        t_cur = t_hel_end
        seq += 1

        if arr_mode == "FLYBY":
            t_fb = t_cur + 120 * NS_PER_SECOND
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_flyby", kind="HOLD",
                    earliest_ns=t_cur, latest_ns=t_fb, duration_s=120.0,
                    notes=f"Low-thrust {capture_body_use.upper()} flyby verification",
                    params={"mode": "flyby_verify", "target_body_id": capture_body_use, "final_body_id": dst_body},
                )
            )
            t_cur = t_fb
            seq += 1
        else:
            t_cap = t_cur + int(round(max(120.0, dur_cap * 1.15) * NS_PER_SECOND))
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_spiral_cap", kind="INSERT",
                    earliest_ns=t_cur, latest_ns=t_cap, duration_s=max(120.0, dur_cap * 1.15),
                    thrust_n=f_burn,
                    direction_mode="RETROGRADE",
                    target_dv_mps=dv_cap,
                    notes=f"Low-thrust capture spiral around {capture_body_use.upper()}",
                    params={
                        "mode": "electric_spiral_capture",
                        "target_body_id": capture_body_use,
                        "final_body_id": dst_body,
                        "dest_station_id": st_id,
                        "dest_berth_id": dest_berth_id,
                        "target_orbit_radius_m": float(r_cap_primary),
                        "arrival_mode": arr_mode,
                    },
                )
            )
            t_cur = t_cap
            seq += 1

        if arr_mode == "ORBIT" and dst_body != capture_body_use:
            hop_dur = max(172_800.0, dur_cap * 1.2)
            t_hop = t_cur + int(round(hop_dur * NS_PER_SECOND))
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_moon_orbit", kind="INSERT",
                    earliest_ns=t_cur, latest_ns=t_hop, duration_s=hop_dur,
                    thrust_n=f_burn,
                    direction_mode="TARGET_PORT",
                    target_station_id=st_id,
                    target_berth_id=dest_berth_id,
                    notes=f"Low-thrust moon transfer & orbit capture around {dst_body.upper()}",
                    params={
                        "mode": "moon_orbit_hop",
                        "target_body_id": dst_body,
                        "target_orbit_radius_m": float(r_cap_primary),
                        "dest_station_id": st_id,
                        "arrival_mode": "ORBIT",
                    },
                )
            )
            t_cur = t_hop
            seq += 1

        if arr_mode in ("RENDEZVOUS", "DOCK") and st_id is not None:
            t_rv = t_cur + 86_400 * NS_PER_SECOND
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_rendezvous", kind="RENDEZVOUS",
                    earliest_ns=t_cur, latest_ns=t_rv, duration_s=86_400.0,
                    thrust_n=f_burn,
                    direction_mode="TARGET_PORT",
                    target_station_id=st_id,
                    target_berth_id=dest_berth_id,
                    notes=f"Low-thrust terminal match onto {st_id}:{dest_berth_id}",
                    params={"mode": "interplanetary_rendezvous", "target_body_id": dst_body},
                )
            )
            t_cur = t_rv
            seq += 1

        if arr_mode == "DOCK" and st_id is not None:
            t_dk = t_cur + 60 * NS_PER_SECOND
            stages.append(
                stage_cls(
                    sequence=seq, manoeuvre_id=f"{plan_id}_s{seq}_dock", kind="DOCK",
                    earliest_ns=t_cur, latest_ns=t_dk, duration_s=10.0,
                    target_station_id=st_id,
                    target_berth_id=dest_berth_id,
                    notes=f"Hard latch at {st_id}:{dest_berth_id}",
                )
            )
            t_cur = t_dk

        # Construct representative heliocentric / LCA trajectory preview
        sv1_b = catalogue.body_state_sol(anchor_src, base_dep_ns)
        sv2_b = catalogue.body_state_sol(anchor_dst, t_hel_end)
        sv_p0 = catalogue.body_state_sol(lca_body, base_dep_ns)
        sv_p1 = catalogue.body_state_sol(lca_body, t_hel_end)
        r1_s = sub(sv1_b.position_m, sv_p0.position_m)
        r2_s = sub(sv2_b.position_m, sv_p1.position_m)
        brs = []
        for pf_p in (True, False):
            brs.extend(solve_lambert_multi_rev(r1_s, r2_s, tof_lca, mu_lca, prograde=pf_p, max_revs=0))
        v_s0 = min(brs, key=lambda b: norm(sub(b.v1_mps, sub(sv1_b.velocity_mps, sv_p0.velocity_mps)))).v1_mps if brs else sub(sv1_b.velocity_mps, sv_p0.velocity_mps)
        samples = _sample_lca_trajectory(catalogue, lca_body, r1_s, v_s0, base_dep_ns, tof_lca, n_points=32)

        candidates.append(
            plan_candidate_cls(
                plan_id=plan_id,
                profile_name=pname,
                ship_id=node.ship_id,
                primary_body_id=node.primary_body_id,
                dest_station_id=st_id,
                dest_berth_id=dest_berth_id,
                dest_body_id=dst_body,
                arrival_mode=arr_mode,
                transfer_kind="LOW_THRUST",
                trajectory_frame=transfer_frame,
                n_revs=0,
                depart_window_wait_s=0.0,
                alternate_stations=list(alternates),
                drive_profile_id=node.profile.profile_id,
                light_delay_s=float(ref_delay_s),
                depart_epoch_ns=base_dep_ns,
                arrival_epoch_ns=t_cur,
                valid_until_ns=base_dep_ns + 7200 * NS_PER_SECOND,
                total_dv_mps=float(dv_tot),
                estimated_propellant_kg=float(fuel_tot),
                fuel_reserve_after_kg=max(0.0, node.engineering.main_fuel_kg - fuel_tot),
                peak_temp_k=min(node.engineering.t_warn_k - 60.0, node.engineering.temp_k + 45.0),
                stages=stages,
                trajectory_samples=samples,
                warnings=["continuous_low_thrust_spiral"],
                min_fuel_reserve_kg=float(min_fuel_reserve_kg),
                crew_g_band=crew_g_band,
                max_crew_g=round(resolve_crew_g_cap(crew_g_band=crew_g_band, max_crew_g=max_crew_g), 4),
            )
        )

    if not candidates:
        return {"ok": False, "reason": "INSUFFICIENT_RESOURCES", "detail": "insufficient_propellant_for_electric_route"}
    return {
        "ok": True,
        "ship_id": node.ship_id,
        "dest_station_id": st_id,
        "dest_berth_id": dest_berth_id,
        "dest_body_id": dst_body,
        "arrival_mode": arr_mode,
        "transfer_kind": "LOW_THRUST",
        "trajectory_frame": transfer_frame,
        "light_delay_s": round(ref_delay_s, 4),
        "alternate_stations": alternates,
        "hohmann_reference": {
            "r1_m": r1_lca,
            "r2_m": r2_lca,
            "mu_m3_s2": mu_lca,
            "t_transfer_s": t_hoh,
            "lca_body_id": lca_body,
        },
        "candidates": candidates,
    }
