"""Bounded strategic trajectory planner: Universal Lambert solver & finite-burn refinement (PU-06, A17-A19)."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
import time
import uuid
from typing import Any

from ..motion import ZERO, add, cross, dot, norm, normalize, scale, sub
from .astrodynamics import (
    ceres_hohmann_reference,
    light_delay_seconds,
    multi_body_accel_bci,
    orbital_elements,
    propagate_numeric_adaptive,
    propagate_universal,
    stumpff_c_s,
)
from .clock import NS_PER_SECOND
from .crew_envelope import (
    BALLISTIC_PROFILE_MAX_G,
    DEFAULT_CREW_G_BAND,
    G0_MPS2,
    normalize_crew_g_band,
    resolve_crew_g_cap,
)
from .engineering import ShipEngineeringState
from .ephemeris import CelestialCatalogue
from .frames import SOL_ICRF, StateVector
from .interplanetary import (
    VALID_ARRIVAL_MODES,
    compute_alternate_stations,
    plan_interplanetary_transfer,
)
from .brachistochrone import plan_brachistochrone_candidates
from .propulsion import PropulsionProfile, check_non_relativistic, propellant_required_kg
from .scheduler import HybridPropagationScheduler, HybridShipNode


@dataclass(frozen=True)
class LambertSolution:
    ok: bool
    v1_mps: tuple[float, float, float]
    v2_mps: tuple[float, float, float]
    iterations: int = 0
    reason: str = "ok"


def solve_lambert_universal(
    r1: tuple[float, float, float],
    r2: tuple[float, float, float],
    tof_s: float,
    mu: float,
    *,
    prograde: bool = True,
    tol: float = 1e-10,
    max_iter: int = 80,
) -> LambertSolution:
    """Safeguarded universal-variable Lambert solver (0-rev) returning exact departure & arrival velocities."""
    tof = float(tof_s)
    mu = float(mu)
    if tof <= 0.0 or mu <= 0.0:
        return LambertSolution(False, ZERO, ZERO, 0, "invalid_tof_or_mu")
    r1_m = norm(r1)
    r2_m = norm(r2)
    if r1_m <= 1e-6 or r2_m <= 1e-6:
        return LambertSolution(False, ZERO, ZERO, 0, "degenerate_radius")

    cos_dnu = max(-1.0, min(1.0, dot(r1, r2) / (r1_m * r2_m)))
    cz = cross(r1, r2)[2]
    if prograde:
        dnu = math.acos(cos_dnu) if cz >= 0.0 else (2.0 * math.pi - math.acos(cos_dnu))
    else:
        dnu = math.acos(cos_dnu) if cz < 0.0 else (2.0 * math.pi - math.acos(cos_dnu))

    # Guard exact 0 or pi transfer singularity cleanly by small plane hint
    if abs(math.sin(dnu)) < 1e-10:
        return LambertSolution(False, ZERO, ZERO, 0, "collinear_transfer_singularity")

    denom_1mc = max(1e-15, 1.0 - cos_dnu)
    A = math.sin(dnu) * math.sqrt((r1_m * r2_m) / denom_1mc)
    if abs(A) < 1e-12:
        return LambertSolution(False, ZERO, ZERO, 0, "degenerate_transfer_geometry")

    sqrt_mu = math.sqrt(mu)

    def _tof_of_z(z: float) -> tuple[float | None, float, float, float]:
        C, S = stumpff_c_s(z)
        if C <= 1e-15:
            return None, 0.0, C, S
        y = r1_m + r2_m + A * (z * S - 1.0) / math.sqrt(C)
        if y <= 0.0:
            return None, y, C, S
        chi = math.sqrt(y / C)
        t_val = (chi * chi * chi * S + A * math.sqrt(y)) / sqrt_mu
        return t_val, y, C, S

    # Bracket z in (-4*pi^2, 4*pi^2 - eps) where t(z) is strictly increasing!
    z_lo = -4.0 * math.pi * math.pi
    z_hi = 4.0 * math.pi * math.pi - 1e-4

    # Shrink z_lo upward until y(z_lo) > 0
    for _ in range(80):
        t_lo, _, _, _ = _tof_of_z(z_lo)
        if t_lo is not None and t_lo <= tof:
            break
        if t_lo is not None and t_lo > tof:
            # Need even more hyperbolic z_lo
            z_lo *= 2.0
            if z_lo < -2000.0:
                return LambertSolution(False, ZERO, ZERO, 0, "tof_too_short")
        else:
            z_lo = 0.5 * (z_lo + z_hi)

    t_hi, _, _, _ = _tof_of_z(z_hi)
    if t_hi is None or t_hi < tof:
        return LambertSolution(False, ZERO, ZERO, 0, "tof_exceeds_zero_rev_limit")

    z = 0.5 * (z_lo + z_hi)
    y_final = 0.0
    for it in range(1, max_iter + 1):
        t_cur, y_cur, C, S = _tof_of_z(z)
        if t_cur is None:
            z_lo = z
            z = 0.5 * (z_lo + z_hi)
            continue
        err = t_cur - tof
        if abs(err) <= tol * max(1.0, tof) or abs(z_hi - z_lo) <= 1e-13:
            y_final = y_cur
            f = 1.0 - y_final / r1_m
            g = A * math.sqrt(y_final / mu)
            g_dot = 1.0 - y_final / r2_m
            if abs(g) <= 1e-12:
                return LambertSolution(False, ZERO, ZERO, it, "singular_g")
            v1 = scale(sub(r2, scale(r1, f)), 1.0 / g)
            v2 = scale(sub(scale(r2, g_dot), r1), 1.0 / g)
            return LambertSolution(True, v1, v2, it, "ok")
        if err < 0.0:
            z_lo = z
        else:
            z_hi = z
        z = 0.5 * (z_lo + z_hi)

    return LambertSolution(False, ZERO, ZERO, max_iter, "lambert_non_convergence")


@dataclass
class ManoeuvreStage:
    sequence: int
    manoeuvre_id: str
    kind: str  # ALIGN | BURN | COAST | CORRECT | INSERT | RENDEZVOUS | DOCK | HOLD
    earliest_ns: int
    latest_ns: int
    duration_s: float
    thrust_n: float = 0.0
    direction_bci: tuple[float, float, float] = (1.0, 0.0, 0.0)
    direction_mode: str = "FIXED"  # FIXED | PROGRADE | RETROGRADE | TARGET_PORT
    target_dv_mps: float = 0.0
    target_station_id: str | None = None
    target_berth_id: str | None = None
    notes: str = ""
    params: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, *, exact: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "sequence": int(self.sequence),
            "manoeuvre_id": self.manoeuvre_id,
            "kind": self.kind,
            "earliest_ns": str(self.earliest_ns),
            "latest_ns": str(self.latest_ns),
            "duration_s": float(self.duration_s) if exact else round(float(self.duration_s), 6),
            "thrust_n": float(self.thrust_n) if exact else round(float(self.thrust_n), 6),
            "direction_bci": [float(c) for c in self.direction_bci] if exact else [round(float(c), 9) for c in self.direction_bci],
            "direction_mode": self.direction_mode,
            "target_dv_mps": float(self.target_dv_mps) if exact else round(float(self.target_dv_mps), 6),
            "target_station_id": self.target_station_id,
            "target_berth_id": self.target_berth_id,
            "notes": self.notes,
        }
        if self.params:
            out["params"] = dict(self.params)
        return out


@dataclass
class PlanCandidate:
    plan_id: str
    profile_name: str  # FAST | BALANCED | FUEL_SAVER | LOW_G | LOW_SIG | CONTINUOUS_BURN
    ship_id: str
    primary_body_id: str
    dest_station_id: str | None
    dest_berth_id: str | None
    depart_epoch_ns: int
    arrival_epoch_ns: int
    valid_until_ns: int
    total_dv_mps: float
    estimated_propellant_kg: float
    fuel_reserve_after_kg: float
    peak_temp_k: float
    stages: list[ManoeuvreStage]
    trajectory_samples: list[dict[str, Any]]
    candidate_hash: str = ""
    warnings: list[str] = field(default_factory=list)
    dest_body_id: str | None = None
    arrival_mode: str = "DOCK"
    transfer_kind: str = "INTRA_SOI"
    trajectory_frame: str | None = None
    n_revs: int = 0
    depart_window_wait_s: float = 0.0
    alternate_stations: list[dict[str, Any]] = field(default_factory=list)
    drive_profile_id: str = ""
    light_delay_s: float = 0.0
    accel_g: float = 0.0
    flip_epoch_ns: int | None = None
    flip_point_m: list[float] | None = None
    has_coast: bool = False
    burn_profile: str = ""
    min_fuel_reserve_kg: float | None = None
    crew_g_band: str = DEFAULT_CREW_G_BAND
    max_crew_g: float | None = None
    nominal_arrival_epoch_ns: int | None = None

    def __post_init__(self) -> None:
        if not self.candidate_hash:
            canonical: dict[str, Any] = {
                "profile_name": self.profile_name,
                "ship_id": self.ship_id,
                "primary_body_id": self.primary_body_id,
                "dest_station_id": self.dest_station_id,
                "dest_berth_id": self.dest_berth_id,
                "depart_epoch_ns": str(self.depart_epoch_ns),
                "arrival_epoch_ns": str(self.arrival_epoch_ns),
                "stages": [s.to_dict() for s in self.stages],
            }
            if self.arrival_mode != "DOCK" or self.transfer_kind != "INTRA_SOI":
                canonical["arrival_mode"] = self.arrival_mode
                canonical["dest_body_id"] = self.dest_body_id
                canonical["transfer_kind"] = self.transfer_kind
            if self.min_fuel_reserve_kg is not None:
                canonical["min_fuel_reserve_kg"] = round(float(self.min_fuel_reserve_kg), 6)
            if self.crew_g_band != DEFAULT_CREW_G_BAND or self.max_crew_g is not None:
                canonical["crew_g_band"] = str(self.crew_g_band)
                if self.max_crew_g is not None:
                    canonical["max_crew_g"] = round(float(self.max_crew_g), 4)
            self.candidate_hash = hashlib.sha256(
                json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()

    def summary_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "plan_id": self.plan_id,
            "candidate_hash": self.candidate_hash,
            "profile_name": self.profile_name,
            "ship_id": self.ship_id,
            "primary_body_id": self.primary_body_id,
            "dest_station_id": self.dest_station_id,
            "dest_berth_id": self.dest_berth_id,
            "dest_body_id": self.dest_body_id or self.primary_body_id,
            "arrival_mode": self.arrival_mode,
            "transfer_kind": self.transfer_kind,
            "trajectory_frame": self.trajectory_frame or f"BCI:{self.primary_body_id}",
            "n_revs": int(self.n_revs),
            "depart_window_wait_s": round(float(self.depart_window_wait_s), 1),
            "alternate_stations": list(self.alternate_stations),
            "drive_profile_id": self.drive_profile_id,
            "light_delay_s": round(float(self.light_delay_s), 4),
            "depart_epoch_ns": str(self.depart_epoch_ns),
            "arrival_epoch_ns": str(self.arrival_epoch_ns),
            "tof_s": round((self.arrival_epoch_ns - self.depart_epoch_ns) / float(NS_PER_SECOND), 2),
            "nominal_arrival_epoch_ns": str(
                int(self.nominal_arrival_epoch_ns) if self.nominal_arrival_epoch_ns is not None else int(self.arrival_epoch_ns)
            ),
            "nominal_tof_s": round(
                max(
                    0.0,
                    (
                        (int(self.nominal_arrival_epoch_ns) if self.nominal_arrival_epoch_ns is not None else int(self.arrival_epoch_ns))
                        - self.depart_epoch_ns
                    )
                    / float(NS_PER_SECOND),
                ),
                2,
            ),
            "max_window_s": round(max(0.0, (self.arrival_epoch_ns - self.depart_epoch_ns) / float(NS_PER_SECOND)), 2),
            "eta_padding_s": round(
                max(
                    0.0,
                    (
                        int(self.arrival_epoch_ns)
                        - (int(self.nominal_arrival_epoch_ns) if self.nominal_arrival_epoch_ns is not None else int(self.arrival_epoch_ns))
                    )
                    / float(NS_PER_SECOND),
                ),
                2,
            ),
            "valid_until_ns": str(self.valid_until_ns),
            "total_dv_mps": round(self.total_dv_mps, 3),
            "estimated_propellant_kg": round(self.estimated_propellant_kg, 3),
            "fuel_reserve_after_kg": round(self.fuel_reserve_after_kg, 3),
            "peak_temp_k": round(self.peak_temp_k, 2),
            "stages": [s.to_dict() for s in self.stages],
            "sample_count": len(self.trajectory_samples),
            "warnings": list(self.warnings),
        }
        if self.min_fuel_reserve_kg is not None:
            out["min_fuel_reserve_kg"] = round(float(self.min_fuel_reserve_kg), 3)
        out["crew_g_band"] = str(self.crew_g_band)
        if self.max_crew_g is not None:
            out["max_crew_g"] = round(float(self.max_crew_g), 4)
        if self.transfer_kind == "BRACHISTOCHRONE" or self.flip_epoch_ns is not None:
            out["accel_g"] = round(float(self.accel_g), 4)
            out["flip_epoch_ns"] = str(self.flip_epoch_ns) if self.flip_epoch_ns is not None else None
            out["flip_point_m"] = list(self.flip_point_m) if self.flip_point_m is not None else None
            out["has_coast"] = bool(self.has_coast)
            out["burn_profile"] = self.burn_profile
        return out


def _finite_burn_duration_s(m0_kg: float, dv_mps: float, thrust_n: float, isp_s: float) -> tuple[float, float]:
    dm = propellant_required_kg(m0_kg, dv_mps, isp_s)
    ve = float(isp_s) * 9.80665
    mdot = max(1e-9, float(thrust_n) / ve)
    return dm / mdot, dm


def _sample_coast_trajectory(
    r0: tuple[float, float, float],
    v0: tuple[float, float, float],
    t0_ns: int,
    dur_s: float,
    mu: float,
    n_points: int = 24,
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    for k in range(n_points + 1):
        dt = dur_s * (k / max(1, n_points))
        pr = propagate_universal(r0, v0, dt, mu)
        if pr.ok:
            samples.append({
                "epoch_ns": str(t0_ns + int(round(dt * NS_PER_SECOND))),
                "r_m": [round(c, 2) for c in pr.r],
                "v_mps": [round(c, 4) for c in pr.v],
            })
    return samples


def _rk4_ballistic_step(
    r: tuple[float, float, float],
    v: tuple[float, float, float],
    t_ns: int,
    dt_s: float,
    primary_body_id: str,
    catalogue: CelestialCatalogue,
    u_dir: tuple[float, float, float] | None = None,
    thrust_n: float = 0.0,
    m_start_kg: float = 1_000.0,
    mdot_kg_s: float = 0.0,
) -> tuple[tuple[float, float, float], tuple[float, float, float], float]:
    def _acc(t_off: float, r_x: tuple[float, float, float]) -> tuple[float, float, float]:
        ag = multi_body_accel_bci(r_x, primary_body_id, t_ns + int(round(t_off * NS_PER_SECOND)), catalogue)
        if thrust_n > 0.0 and u_dir is not None:
            m_t = max(1.0, m_start_kg - mdot_kg_s * t_off)
            return add(ag, scale(u_dir, thrust_n / m_t))
        return ag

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
    m_nxt = max(1.0, m_start_kg - mdot_kg_s * dt_s)
    return r_nxt, v_nxt, m_nxt


def _sample_ballistic_transfer_trajectory(
    *,
    catalogue: CelestialCatalogue,
    primary_body_id: str,
    r_ign: tuple[float, float, float],
    v_ign: tuple[float, float, float],
    t_s1: int,
    dur1_s: float,
    u_dep: tuple[float, float, float],
    f_burn: float,
    m0_kg: float,
    fuel1_kg: float,
    coast_s: float,
    dur2_s: float,
    u_arr: tuple[float, float, float],
    f_burn_arr: float,
    fuel2_kg: float,
    include_insert: bool = True,
) -> list[dict[str, Any]]:
    """Sample full multi-body finite-burn departure -> coast -> arrival-insert trajectory."""
    samples: list[dict[str, Any]] = []
    frame_label = f"BCI:{primary_body_id}"
    r_cur, v_cur, m_cur = r_ign, v_ign, max(1.0, float(m0_kg))
    t_cur = int(t_s1)

    def _rec(phase: str) -> None:
        samples.append({
            "epoch_ns": str(t_cur),
            "frame_id": frame_label,
            "phase": phase,
            "r_m": [round(c, 2) for c in r_cur],
            "v_mps": [round(c, 4) for c in v_cur],
        })

    _rec("BURN")
    n_b1 = max(2, min(6, int(math.ceil(dur1_s / 60.0))))
    mdot1 = fuel1_kg / max(1e-9, dur1_s)
    dt1 = dur1_s / n_b1 if dur1_s > 0.0 else 0.0
    for _ in range(n_b1):
        if dt1 <= 0.0:
            break
        r_cur, v_cur, m_cur = _rk4_ballistic_step(
            r_cur, v_cur, t_cur, dt1, primary_body_id, catalogue,
            u_dir=u_dep, thrust_n=f_burn, m_start_kg=m_cur, mdot_kg_s=mdot1,
        )
        t_cur += int(round(dt1 * NS_PER_SECOND))
        _rec("BURN")

    n_c = 20
    dt_c = coast_s / n_c if coast_s > 0.0 else 0.0
    for _ in range(n_c):
        if dt_c <= 0.0:
            break
        r_cur, v_cur, m_cur = _rk4_ballistic_step(
            r_cur, v_cur, t_cur, dt_c, primary_body_id, catalogue,
            u_dir=None, thrust_n=0.0, m_start_kg=m_cur, mdot_kg_s=0.0,
        )
        t_cur += int(round(dt_c * NS_PER_SECOND))
        _rec("COAST")

    if include_insert and dur2_s > 0.0:
        n_b2 = max(2, min(6, int(math.ceil(dur2_s / 60.0))))
        mdot2 = fuel2_kg / max(1e-9, dur2_s)
        dt2 = dur2_s / n_b2
        for _ in range(n_b2):
            r_cur, v_cur, m_cur = _rk4_ballistic_step(
                r_cur, v_cur, t_cur, dt2, primary_body_id, catalogue,
                u_dir=u_arr, thrust_n=f_burn_arr, m_start_kg=m_cur, mdot_kg_s=mdot2,
            )
            t_cur += int(round(dt2 * NS_PER_SECOND))
            _rec("INSERT")

    return samples


def plan_station_transfer(
    catalogue: CelestialCatalogue,
    node: HybridShipNode,
    dest_station_id: str | None,
    dest_berth_id: str | None = "berth_alpha",
    *,
    depart_epoch_ns: int | None = None,
    min_fuel_reserve_kg: float = 30.0,
    max_wall_s: float = 4.0,
    profiles: tuple[str, ...] = ("FAST", "BALANCED", "FUEL_SAVER", "LOW_G", "LOW_SIG"),
    arrival_mode: str = "DOCK",
    dest_body_id: str | None = None,
    max_revs: int = 1,
    depart_window_s: float | None = None,
    max_tof_s: float | None = None,
    trajectory_mode: str = "auto",
    crew_g_band: str = DEFAULT_CREW_G_BAND,
    max_crew_g: float | None = None,
    max_temp_k: float | None = None,
) -> dict[str, Any]:
    """Solve intra-SOI, interplanetary, multi-rev, low-thrust & Epstein Brachistochrone transfer candidates."""
    t_wall_start = time.perf_counter()
    arr_mode = str(arrival_mode or "DOCK").upper()
    if arr_mode not in VALID_ARRIVAL_MODES:
        return {"ok": False, "reason": "INVALID_ARRIVAL_MODE", "detail": f"unsupported_arrival_mode:{arr_mode}"}
    if node.fidelity == "DESTROYED" or node.engineering.destroyed:
        return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": "ship_destroyed"}
    norm_band = normalize_crew_g_band(crew_g_band)
    if norm_band is None:
        return {"ok": False, "reason": "INVALID_CREW_ENVELOPE", "detail": f"unsupported_crew_g_band:{crew_g_band}"}

    traj_mode = str(trajectory_mode or "auto").strip().lower()
    use_brach = (traj_mode == "brachistochrone") or (traj_mode == "auto" and node.profile.family == "EPSTEIN_TORCH")
    if use_brach:
        brach_profs = tuple(p for p in ("FAST", "BALANCED", "LOW_G") if p in profiles) or ("FAST", "BALANCED", "LOW_G")
        brach_res = plan_brachistochrone_candidates(
            catalogue,
            node,
            dest_station_id=dest_station_id,
            dest_berth_id=dest_berth_id,
            dest_body_id=dest_body_id,
            arrival_mode=arr_mode,
            depart_epoch_ns=depart_epoch_ns,
            min_fuel_reserve_kg=min_fuel_reserve_kg,
            max_tof_s=max_tof_s,
            profiles=brach_profs,
            crew_g_band=norm_band,
            max_crew_g=max_crew_g,
            max_temp_k=max_temp_k,
            plan_candidate_cls=PlanCandidate,
            stage_cls=ManoeuvreStage,
        )
        if traj_mode == "brachistochrone":
            if brach_res.get("ok"):
                brach_res.setdefault("hohmann_reference", {})
            return brach_res
        # Auto mode for EPSTEIN_TORCH: pair Brachistochrone candidates with 1 stealth ballistic LOW_SIG fallback
        ballistic_res = plan_station_transfer(
            catalogue,
            node,
            dest_station_id,
            dest_berth_id,
            depart_epoch_ns=depart_epoch_ns,
            min_fuel_reserve_kg=min_fuel_reserve_kg,
            max_wall_s=min(1.5, max_wall_s),
            profiles=("LOW_SIG",),
            arrival_mode=arr_mode,
            dest_body_id=dest_body_id,
            max_revs=max_revs,
            depart_window_s=depart_window_s,
            max_tof_s=max_tof_s,
            trajectory_mode="ballistic",
            crew_g_band=norm_band,
            max_crew_g=max_crew_g,
            max_temp_k=max_temp_k,
        )
        if brach_res.get("ok"):
            cands = list(brach_res["candidates"])
            if ballistic_res.get("ok"):
                for bc in ballistic_res.get("candidates", []):
                    cands.append(bc)
            brach_res["candidates"] = cands
            brach_res["hohmann_reference"] = ballistic_res.get("hohmann_reference", {}) if ballistic_res.get("ok") else {}
            return brach_res
        if ballistic_res.get("ok"):
            for bc in ballistic_res.get("candidates", []):
                if "single_tank_brachistochrone_exceeded_refuel_at_outer_depot" not in bc.warnings:
                    bc.warnings.append("single_tank_brachistochrone_exceeded_refuel_at_outer_depot")
            ballistic_res["brachistochrone_rejected_reason"] = str(brach_res.get("reason", "INSUFFICIENT_RESOURCES"))
            return ballistic_res
        return brach_res

    # Route body-only destinations, cross-body routes, and electric drives through PU-09 interplanetary solver
    st_id_clean = str(dest_station_id).strip() if dest_station_id is not None and str(dest_station_id).strip() else None
    if st_id_clean is None:
        return plan_interplanetary_transfer(
            catalogue,
            node,
            dest_station_id=None,
            dest_berth_id=None,
            dest_body_id=dest_body_id,
            arrival_mode=arr_mode,
            depart_epoch_ns=depart_epoch_ns,
            min_fuel_reserve_kg=min_fuel_reserve_kg,
            max_wall_s=max_wall_s,
            max_revs=max_revs,
            depart_window_s=depart_window_s,
            max_tof_s=max_tof_s,
            profiles=profiles,
            crew_g_band=norm_band,
            max_crew_g=max_crew_g,
            plan_candidate_cls=PlanCandidate,
            stage_cls=ManoeuvreStage,
        )

    if st_id_clean not in catalogue.stations:
        return {"ok": False, "reason": "TARGET_UNCERTAIN", "detail": f"unknown_station:{st_id_clean}"}

    st_dest = catalogue.stations[st_id_clean]
    if not st_dest.ports:
        return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": f"station_has_no_ports:{st_id_clean}"}
    berth_ids = {p.berth_id for p in st_dest.ports}
    use_berth = str(dest_berth_id) if (dest_berth_id is not None and str(dest_berth_id).strip()) else st_dest.ports[0].berth_id
    if arr_mode == "DOCK" and use_berth not in berth_ids:
        return {"ok": False, "reason": "TARGET_UNCERTAIN", "detail": f"unknown_berth:{st_id_clean}:{use_berth}"}
    if use_berth not in berth_ids:
        use_berth = st_dest.ports[0].berth_id

    if st_dest.parent_body_id != node.primary_body_id or node.profile.family == "ELECTRIC":
        return plan_interplanetary_transfer(
            catalogue,
            node,
            dest_station_id=st_id_clean,
            dest_berth_id=use_berth,
            dest_body_id=st_dest.parent_body_id,
            arrival_mode=arr_mode,
            depart_epoch_ns=depart_epoch_ns,
            min_fuel_reserve_kg=min_fuel_reserve_kg,
            max_wall_s=max_wall_s,
            max_revs=max_revs,
            depart_window_s=depart_window_s,
            max_tof_s=max_tof_s,
            profiles=profiles,
            crew_g_band=norm_band,
            max_crew_g=max_crew_g,
            plan_candidate_cls=PlanCandidate,
            stage_cls=ManoeuvreStage,
        )

    dest_station_id = st_id_clean
    dest_berth_id = use_berth

    body = catalogue.bodies[node.primary_body_id]
    mu = body.gm_m3_s2
    t_dep_ns = int(depart_epoch_ns if depart_epoch_ns is not None else node.epoch_ns)
    if t_dep_ns < node.epoch_ns:
        return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": "departure_in_past"}

    # Propagate baseline departure pose to base_dep_ns
    base_dep_ns = t_dep_ns
    if node.fidelity == "DOCKED" and node.docked_station_id and node.docked_berth_id:
        ps = catalogue.port_state_bci(node.docked_station_id, node.docked_berth_id, base_dep_ns)
        r_dep0, v_dep0 = ps.position_m, ps.velocity_mps
    elif base_dep_ns > node.epoch_ns:
        pr = propagate_universal(node.position_m, node.velocity_mps, (base_dep_ns - node.epoch_ns) / float(NS_PER_SECOND), mu)
        if not pr.ok:
            return {"ok": False, "reason": "NO_FEASIBLE_ROUTE", "detail": pr.reason}
        r_dep0, v_dep0 = pr.r, pr.v
    else:
        r_dep0, v_dep0 = node.position_m, node.velocity_mps

    r1_m = norm(r_dep0)
    r2_m = st_dest.elements.a_m
    hoh = ceres_hohmann_reference(r1_m, r2_m, mu)
    t_hoh = hoh["t_transfer_s"]
    t_p1 = 2.0 * math.pi * math.sqrt((r1_m ** 3) / mu)
    t_p2 = 2.0 * math.pi * math.sqrt((r2_m ** 3) / mu)
    if abs(t_p1 - t_p2) > 1.0:
        t_syn = min(28_800.0, (t_p1 * t_p2) / abs(t_p1 - t_p2))
    else:
        t_syn = min(28_800.0, t_p1)

    align_s = 10.0

    def _pose_at_ns(epoch_ns_q: int) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
        if node.fidelity == "DOCKED" and node.docked_station_id and node.docked_berth_id:
            ps_q = catalogue.port_state_bci(node.docked_station_id, node.docked_berth_id, epoch_ns_q)
            return ps_q.position_m, ps_q.velocity_mps
        dt_q = (epoch_ns_q - node.epoch_ns) / float(NS_PER_SECOND)
        if abs(dt_q) <= 1e-9:
            return node.position_m, node.velocity_mps
        pr_q = propagate_universal(node.position_m, node.velocity_mps, dt_q, mu)
        if not pr_q.ok:
            return None
        return pr_q.r, pr_q.v

    def _search_profile(tof_mul: float, f_burn_est: float, wait_offsets: tuple[float, ...]) -> tuple[float, float, float, int, tuple[float, float, float], tuple[float, float, float], LambertSolution, tuple[float, float, float], tuple[float, float, float]] | None:
        best_sol = None
        m0_est = max(1.0, node.engineering.total_mass_kg)
        for wait_s in wait_offsets:
            if time.perf_counter() - t_wall_start > max_wall_s:
                break
            t_dep_w = base_dep_ns + int(round(wait_s * NS_PER_SECOND))
            t_ign_w = t_dep_w + int(round(align_s * NS_PER_SECOND))
            pose_ign = _pose_at_ns(t_ign_w)
            if pose_ign is None:
                continue
            r_ign, v_ign = pose_ign
            for delta_f in (0.0, -0.06, 0.06, -0.12, 0.12, -0.18, 0.18):
                tof_s = max(600.0, t_hoh * max(0.45, tof_mul + delta_f))
                t_arr_ns = t_ign_w + int(round(tof_s * NS_PER_SECOND))
                dest_port = catalogue.port_state_bci(dest_station_id, dest_berth_id, t_arr_ns)
                sol = solve_lambert_universal(r_ign, dest_port.position_m, tof_s, mu, prograde=True)
                if not sol.ok:
                    continue
                el_t = orbital_elements(r_ign, sol.v1_mps, mu)
                if el_t.periapsis_m <= body.radius_m * 1.04:
                    continue
                dv1_vec = sub(sol.v1_mps, v_ign)
                dv2_vec = sub(dest_port.velocity_mps, sol.v2_mps)
                dv_tot = norm(dv1_vec) + norm(dv2_vec)
                if not math.isfinite(dv_tot):
                    continue
                # Penalize huge hyperbolic outliers gently while preferring minimal Δv across phasing windows
                cand_tuple = (dv_tot, wait_s, tof_s, t_dep_w, r_ign, v_ign, sol, dv1_vec, dv2_vec)
                if best_sol is None or dv_tot < best_sol[0]:
                    best_sol = cand_tuple
        return best_sol

    # Profile multipliers for TOF & thrust throttle
    profile_specs: dict[str, tuple[float, float]] = {
        "FAST": (0.72, 1.00),
        "BALANCED": (0.95, 0.85),
        "FUEL_SAVER": (1.02, 0.70),
        "LOW_G": (1.08, 0.35),
        "LOW_SIG": (1.15, 0.25),
    }

    wait_sweep = tuple(round((t_syn * k) / 24.0, 2) for k in range(1, 25))
    max_sane_immediate_dv = max(hoh["dv_total_mps"] * 1.85 + 60.0, 260.0)

    candidates: list[PlanCandidate] = []
    failure_reasons: list[str] = []

    for pname in profiles:
        if time.perf_counter() - t_wall_start > max_wall_s:
            if not candidates:
                return {"ok": False, "reason": "TIME_BUDGET_EXCEEDED", "detail": f"exceeded {max_wall_s}s"}
            break
        tof_mul, thr_frac = profile_specs.get(pname, (1.0, 0.8))
        f_max_tmp = node.profile.max_available_thrust_n(
            available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
            mass_kg=node.engineering.total_mass_kg,
            thermal_derate=1.0,
        )
        f_burn_tmp = max(1.0, f_max_tmp * thr_frac)
        best_sol = _search_profile(tof_mul, f_burn_tmp, (0.0,))
        if best_sol is None or (depart_epoch_ns is None and best_sol[0] > max_sane_immediate_dv):
            phased = _search_profile(tof_mul, f_burn_tmp, wait_sweep)
            if phased is not None and (best_sol is None or phased[0] < best_sol[0] * 0.85):
                best_sol = phased

        if best_sol is None:
            failure_reasons.append(f"{pname}:NO_FEASIBLE_ROUTE")
            continue

        dv_tot, wait_s_chosen, tof_s, t_dep_ns_w, r_ign, v_ign, sol, dv1_vec, dv2_vec = best_sol

        # Include exact auto-undock radial push_off (0.1 m/s) during the 10s ALIGN drift when currently DOCKED
        t_ign_w = t_dep_ns_w + int(round(align_s * NS_PER_SECOND))
        if node.fidelity == "DOCKED" and node.docked_station_id and node.docked_berth_id:
            st_sv = catalogue.station_state_bci(node.docked_station_id, t_dep_ns_w)
            ps_dep = catalogue.port_state_bci(node.docked_station_id, node.docked_berth_id, t_dep_ns_w)
            out_dir = normalize(sub(ps_dep.position_m, st_sv.position_m), fallback=(1.0, 0.0, 0.0))
            v_undock = add(ps_dep.velocity_mps, scale(out_dir, 0.1))
            pr_ign = propagate_universal(ps_dep.position_m, v_undock, align_s, mu)
            if pr_ign.ok:
                r_ign, v_ign = pr_ign.r, pr_ign.v
                t_arr_w = t_ign_w + int(round(tof_s * NS_PER_SECOND))
                dp_w = catalogue.port_state_bci(dest_station_id, dest_berth_id, t_arr_w)
                sol_u = solve_lambert_universal(r_ign, dp_w.position_m, tof_s, mu, prograde=True)
                if sol_u.ok:
                    sol = sol_u
                    dv1_vec = sub(sol.v1_mps, v_ign)
                    dv2_vec = sub(dp_w.velocity_mps, sol.v2_mps)

        f_max = node.profile.max_available_thrust_n(
            available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
            mass_kg=node.engineering.total_mass_kg,
            thermal_derate=1.0,
        )
        m0 = node.engineering.total_mass_kg
        prof_g_cap = BALLISTIC_PROFILE_MAX_G.get(pname) if norm_band == DEFAULT_CREW_G_BAND else None
        eff_crew_g = resolve_crew_g_cap(
            crew_g_band=norm_band,
            max_crew_g=max_crew_g,
            profile_cap_g=prof_g_cap,
        )
        f_crew_cap = max(1.0, m0 * eff_crew_g * G0_MPS2)
        f_burn = min(f_crew_cap, max(1.0, f_max * thr_frac))

        # 3-iteration finite-burn differential shooting under full multi-body gravity + exact final burn propagation
        t_arr_target = t_ign_w + int(round(tof_s * NS_PER_SECOND))
        dest_arr = catalogue.port_state_bci(dest_station_id, dest_berth_id, t_arr_target)
        r_coast0, v_coast0, rem_s = r_ign, sol.v1_mps, tof_s
        dv1 = norm(dv1_vec)
        dur1_s, fuel1_kg = _finite_burn_duration_s(m0, dv1, f_burn, node.profile.isp_s)
        for _ in range(3):
            dv1_try = norm(dv1_vec)
            dur1_try, fuel1_try = _finite_burn_duration_s(m0, dv1_try, f_burn, node.profile.isp_s)
            if dur1_try <= 0.1 or dur1_try >= tof_s - 60.0:
                break
            u_try = normalize(dv1_vec, fallback=(1.0, 0.0, 0.0))
            mdot_try = fuel1_try / max(1e-9, dur1_try)

            def _burn_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_ign_w + int(round(t * NS_PER_SECOND)), catalogue)
                return add(ag, scale(u_try, f_burn / max(1.0, m0 - mdot_try * t)))

            rk1 = propagate_numeric_adaptive(r_ign, v_ign, 0.0, dur1_try, _burn_acc, rtol=1e-9, atol_pos=1e-4, atol_vel=1e-7)
            if not rk1.ok:
                break
            t_s2_try = t_ign_w + int(round(dur1_try * NS_PER_SECOND))
            rem_try = (t_arr_target - t_s2_try) / float(NS_PER_SECOND)
            if rem_try <= 60.0:
                break
            sol_rem = solve_lambert_universal(rk1.r, dest_arr.position_m, rem_try, mu, prograde=True)
            if not sol_rem.ok:
                break
            el_rem = orbital_elements(rk1.r, sol_rem.v1_mps, mu)
            if el_rem.periapsis_m <= body.radius_m * 1.04:
                break
            dv_corr = sub(sol_rem.v1_mps, rk1.v)
            dv1_vec = add(dv1_vec, dv_corr)
            dv1 = norm(dv1_vec)
            dur1_s, fuel1_kg = _finite_burn_duration_s(m0, dv1, f_burn, node.profile.isp_s)
            r_coast0, v_coast0, rem_s = rk1.r, rk1.v, rem_try
            dv2_vec = sub(dest_arr.velocity_mps, sol_rem.v2_mps)
            if norm(dv_corr) <= 0.05:
                break

        # Final re-propagation with converged (dv1_vec, dur1_s) so coast & arrival burn align with execution
        if 0.1 < dur1_s < tof_s - 60.0:
            u_fin = normalize(dv1_vec, fallback=(1.0, 0.0, 0.0))
            mdot_fin = fuel1_kg / max(1e-9, dur1_s)

            def _burn_acc_fin(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_ign_w + int(round(t * NS_PER_SECOND)), catalogue)
                return add(ag, scale(u_fin, f_burn / max(1.0, m0 - mdot_fin * t)))

            rk_fin = propagate_numeric_adaptive(r_ign, v_ign, 0.0, dur1_s, _burn_acc_fin, rtol=1e-9, atol_pos=1e-4, atol_vel=1e-7)
            if rk_fin.ok:
                t_s2_fin = t_ign_w + int(round(dur1_s * NS_PER_SECOND))
                rem_fin = (t_arr_target - t_s2_fin) / float(NS_PER_SECOND)
                if rem_fin > 60.0:
                    r_coast0, v_coast0, rem_s = rk_fin.r, rk_fin.v, rem_fin
                    sol_fin = solve_lambert_universal(rk_fin.r, dest_arr.position_m, rem_fin, mu, prograde=True)
                    if sol_fin.ok:
                        dv2_vec = sub(dest_arr.velocity_mps, sol_fin.v2_mps)

        dv2 = norm(dv2_vec)
        m_arr_est = max(node.engineering.dry_mass_kg, m0 - fuel1_kg)
        f_burn_arr = min(f_burn, max(1.0, m_arr_est * eff_crew_g * G0_MPS2))
        dur2_s, fuel2_kg = _finite_burn_duration_s(max(1.0, m0 - fuel1_kg), dv2, f_burn_arr, node.profile.isp_s)
        dv_tot = dv1 + dv2

        # Include 20% finite-burn & terminal rendezvous reserve budget
        dv_budget = dv_tot * 1.20 + 8.0
        rendez_fuel_kg = propellant_required_kg(max(1.0, m0 - fuel1_kg - fuel2_kg), dv_tot * 0.20 + 8.0, node.profile.isp_s)
        est_fuel_kg = fuel1_kg + fuel2_kg + rendez_fuel_kg

        if est_fuel_kg > node.engineering.main_fuel_kg - min_fuel_reserve_kg:
            failure_reasons.append(f"{pname}:INSUFFICIENT_RESOURCES")
            continue

        # Check non-relativistic speed bound on transfer velocities
        if not check_non_relativistic(norm(sol.v1_mps)) or not check_non_relativistic(norm(sol.v2_mps)):
            failure_reasons.append(f"{pname}:OUTSIDE_MODEL")
            continue

        # Build finite-burn multi-stage plan tailored to arrival_mode (DOCK | RENDEZVOUS | ORBIT | FLYBY)
        coast_s = max(30.0, rem_s - 0.5 * dur2_s)
        rendez_s = 1200.0 if arr_mode in ("RENDEZVOUS", "DOCK") else 0.0
        t_s0 = t_dep_ns_w
        t_s1 = t_s0 + int(round(align_s * NS_PER_SECOND))
        t_s2 = t_s1 + int(round(dur1_s * NS_PER_SECOND))
        t_s3 = t_s2 + int(round(coast_s * NS_PER_SECOND))
        t_s4 = t_s3 + int(round(dur2_s * NS_PER_SECOND))
        t_s5 = t_s4 + int(round(rendez_s * NS_PER_SECOND))

        plan_id = f"plan_{node.ship_id}_{pname.lower()}_{uuid.uuid4().hex[:8]}"
        stages = [
            ManoeuvreStage(
                sequence=0, manoeuvre_id=f"{plan_id}_s0_align", kind="ALIGN",
                earliest_ns=t_s0, latest_ns=t_s1, duration_s=align_s,
                direction_bci=normalize(dv1_vec, fallback=(0.0, 1.0, 0.0)),
                notes="Slew to departure burn vector" + (f" (after {wait_s_chosen / 60.0:.0f}m window wait)" if wait_s_chosen > 1.0 else ""),
            ),
            ManoeuvreStage(
                sequence=1, manoeuvre_id=f"{plan_id}_s1_depart", kind="BURN",
                earliest_ns=t_s1, latest_ns=t_s2, duration_s=dur1_s,
                thrust_n=f_burn,
                direction_bci=normalize(dv1_vec, fallback=(0.0, 1.0, 0.0)),
                direction_mode="FIXED",
                target_dv_mps=dv1,
                notes=f"Finite departure transfer injection ({dv1:.2f} m/s, {dur1_s:.1f}s)",
            ),
            ManoeuvreStage(
                sequence=2, manoeuvre_id=f"{plan_id}_s2_coast", kind="COAST",
                earliest_ns=t_s2, latest_ns=t_s3, duration_s=coast_s,
                notes=f"Orbital transfer coast ({coast_s / 60.0:.1f} min)",
            ),
        ]
        if arr_mode == "FLYBY":
            dv_tot = dv1
            dv_budget = dv1 * 1.05 + 2.0
            est_fuel_kg = fuel1_kg
            t_final_ns = t_s3
            stages.append(
                ManoeuvreStage(
                    sequence=3, manoeuvre_id=f"{plan_id}_s3_flyby", kind="HOLD",
                    earliest_ns=t_s3, latest_ns=t_s3 + 30 * NS_PER_SECOND, duration_s=30.0,
                    notes=f"Gravity flyby past {dest_station_id}",
                )
            )
            t_final_ns = t_s3 + 30 * NS_PER_SECOND
        else:
            stages.append(
                ManoeuvreStage(
                    sequence=3, manoeuvre_id=f"{plan_id}_s3_insert", kind="INSERT",
                    earliest_ns=t_s3, latest_ns=t_s4, duration_s=dur2_s,
                    thrust_n=f_burn_arr,
                    direction_bci=normalize(dv2_vec, fallback=(0.0, 1.0, 0.0)),
                    direction_mode="FIXED",
                    target_dv_mps=dv2,
                    notes=f"Arrival circularisation burn ({dv2:.2f} m/s, {dur2_s:.1f}s)",
                )
            )
            t_final_ns = t_s4
            if arr_mode in ("RENDEZVOUS", "DOCK"):
                m_rv_est = max(node.engineering.dry_mass_kg, m0 - fuel1_kg - fuel2_kg)
                f_burn_rv = min(f_burn_arr, max(1.0, m_rv_est * eff_crew_g * G0_MPS2))
                stages.append(
                    ManoeuvreStage(
                        sequence=4, manoeuvre_id=f"{plan_id}_s4_rendezvous", kind="RENDEZVOUS",
                        earliest_ns=t_s4, latest_ns=t_s5, duration_s=rendez_s,
                        thrust_n=f_burn_rv,
                        direction_mode="TARGET_PORT",
                        target_station_id=dest_station_id,
                        target_berth_id=dest_berth_id,
                        notes=f"Closed-loop moving collar approach ({dest_station_id}:{dest_berth_id})",
                        params={"nominal_duration_s": 180.0},
                    )
                )
                t_final_ns = t_s5
            if arr_mode == "DOCK":
                stages.append(
                    ManoeuvreStage(
                        sequence=5, manoeuvre_id=f"{plan_id}_s5_dock", kind="DOCK",
                        earliest_ns=t_s5, latest_ns=t_s5 + 60 * NS_PER_SECOND, duration_s=10.0,
                        target_station_id=dest_station_id,
                        target_berth_id=dest_berth_id,
                        notes=f"Hard latch at {dest_station_id}:{dest_berth_id}",
                    )
                )

        alternates_local = compute_alternate_stations(catalogue, node.primary_body_id, st_dest.parent_body_id, dest_station_id)
        samples = _sample_ballistic_transfer_trajectory(
            catalogue=catalogue,
            primary_body_id=node.primary_body_id,
            r_ign=r_ign,
            v_ign=v_ign,
            t_s1=t_s1,
            dur1_s=dur1_s,
            u_dep=normalize(dv1_vec, fallback=(0.0, 1.0, 0.0)),
            f_burn=f_burn,
            m0_kg=m0,
            fuel1_kg=fuel1_kg,
            coast_s=coast_s,
            dur2_s=dur2_s,
            u_arr=normalize(dv2_vec, fallback=(0.0, 1.0, 0.0)),
            f_burn_arr=f_burn_arr,
            fuel2_kg=fuel2_kg,
            include_insert=(arr_mode != "FLYBY"),
        )
        if arr_mode in ("RENDEZVOUS", "DOCK"):
            nom_arr_ns = min(t_final_ns, t_s4 + int(round((180.0 + (1.0 if arr_mode == "DOCK" else 0.0)) * NS_PER_SECOND)))
        else:
            nom_arr_ns = t_final_ns
        warnings_list: list[str] = []
        if wait_s_chosen > 1.0:
            warnings_list.append(f"departure_window_wait_{int(round(wait_s_chosen))}s")
        cand = PlanCandidate(
            plan_id=plan_id,
            profile_name=pname,
            ship_id=node.ship_id,
            primary_body_id=node.primary_body_id,
            dest_station_id=dest_station_id,
            dest_berth_id=dest_berth_id if arr_mode == "DOCK" else None,
            dest_body_id=st_dest.parent_body_id,
            arrival_mode=arr_mode,
            transfer_kind="INTRA_SOI",
            trajectory_frame=f"BCI:{node.primary_body_id}",
            n_revs=0,
            depart_window_wait_s=float(wait_s_chosen),
            alternate_stations=alternates_local,
            drive_profile_id=node.profile.profile_id,
            light_delay_s=0.0,
            depart_epoch_ns=t_dep_ns_w,
            arrival_epoch_ns=t_final_ns,
            valid_until_ns=t_dep_ns_w + 1800 * NS_PER_SECOND,
            total_dv_mps=dv_budget,
            estimated_propellant_kg=est_fuel_kg,
            fuel_reserve_after_kg=max(0.0, node.engineering.main_fuel_kg - est_fuel_kg),
            peak_temp_k=min(node.engineering.t_warn_k - 30.0, node.engineering.temp_k + dur1_s * 0.4),
            stages=stages,
            trajectory_samples=samples,
            warnings=warnings_list,
            min_fuel_reserve_kg=float(min_fuel_reserve_kg),
            crew_g_band=norm_band,
            max_crew_g=round(eff_crew_g, 4),
            nominal_arrival_epoch_ns=int(nom_arr_ns),
        )
        candidates.append(cand)

    if not candidates:
        primary_reason = "INSUFFICIENT_RESOURCES" if any("INSUFFICIENT_RESOURCES" in r for r in failure_reasons) else "NO_FEASIBLE_ROUTE"
        return {"ok": False, "reason": primary_reason, "details": failure_reasons}

    return {
        "ok": True,
        "ship_id": node.ship_id,
        "dest_station_id": dest_station_id,
        "dest_berth_id": dest_berth_id,
        "dest_body_id": st_dest.parent_body_id,
        "arrival_mode": arr_mode,
        "transfer_kind": "INTRA_SOI",
        "trajectory_frame": f"BCI:{node.primary_body_id}",
        "alternate_stations": compute_alternate_stations(catalogue, node.primary_body_id, st_dest.parent_body_id, dest_station_id),
        "hohmann_reference": hoh,
        "candidates": candidates,
    }


def plan_continuous_burn(
    node: HybridShipNode,
    *,
    duration_s: float = 2700.0,
    throttle: float = 0.65,
    direction_mode: str = "PROGRADE",
    start_epoch_ns: int | None = None,
    min_fuel_reserve_kg: float = 30.0,
    crew_g_band: str = DEFAULT_CREW_G_BAND,
    max_crew_g: float | None = None,
) -> dict[str, Any]:
    """Create an immutable approved long-duration finite burn plan (e.g. A09 45-min continuous burn)."""
    norm_band = normalize_crew_g_band(crew_g_band)
    if norm_band is None:
        return {"ok": False, "reason": "INVALID_CREW_ENVELOPE", "detail": f"unsupported_crew_g_band:{crew_g_band}"}
    t0_ns = int(start_epoch_ns if start_epoch_ns is not None else node.epoch_ns)
    dur = float(duration_s)
    m0 = node.engineering.total_mass_kg
    eff_crew_g = resolve_crew_g_cap(crew_g_band=norm_band, max_crew_g=max_crew_g)
    f_max = node.profile.max_available_thrust_n(
        available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
        mass_kg=m0,
        thermal_derate=1.0,
    )
    f_crew_cap = max(1.0, m0 * eff_crew_g * G0_MPS2)
    f_burn = min(f_crew_cap, max(1.0, f_max * max(0.05, min(1.0, float(throttle)))))
    est_fuel = node.profile.mass_flow_kg_s(f_burn) * dur
    if est_fuel > node.engineering.main_fuel_kg - min_fuel_reserve_kg:
        return {"ok": False, "reason": "INSUFFICIENT_RESOURCES", "required_kg": est_fuel, "available_kg": node.engineering.main_fuel_kg}

    mf = max(1.0, m0 - est_fuel)
    dv = node.profile.exhaust_velocity_mps * math.log(m0 / mf)
    t1_ns = t0_ns + int(round(dur * NS_PER_SECOND))
    plan_id = f"plan_{node.ship_id}_burn_{uuid.uuid4().hex[:8]}"
    stages = [
        ManoeuvreStage(
            sequence=0, manoeuvre_id=f"{plan_id}_s0_burn", kind="BURN",
            earliest_ns=t0_ns, latest_ns=t1_ns, duration_s=dur,
            thrust_n=f_burn,
            direction_bci=normalize(node.velocity_mps, fallback=(0.0, 1.0, 0.0)),
            direction_mode=str(direction_mode).upper(),
            target_dv_mps=dv,
            notes=f"Continuous {dur / 60.0:.1f}-minute finite burn ({f_burn:.0f} N)",
        )
    ]
    cand = PlanCandidate(
        plan_id=plan_id,
        profile_name="CONTINUOUS_BURN",
        ship_id=node.ship_id,
        primary_body_id=node.primary_body_id,
        dest_station_id=None,
        dest_berth_id=None,
        depart_epoch_ns=t0_ns,
        arrival_epoch_ns=t1_ns,
        valid_until_ns=t0_ns + 3600 * NS_PER_SECOND,
        total_dv_mps=dv,
        estimated_propellant_kg=est_fuel,
        fuel_reserve_after_kg=max(0.0, node.engineering.main_fuel_kg - est_fuel),
        peak_temp_k=min(node.engineering.t_warn_k, node.engineering.temp_k + 120.0),
        stages=stages,
        trajectory_samples=[],
        min_fuel_reserve_kg=float(min_fuel_reserve_kg),
        crew_g_band=norm_band,
        max_crew_g=round(eff_crew_g, 4),
    )
    return {"ok": True, "candidate": cand}
