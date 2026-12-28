"""Hybrid 6-mode propagator, swept encounter/collision root bracketing & offline vulnerability (PU-05)."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Callable

from ..motion import ZERO, add, angle_between_vectors, dot, norm, normalize, quat_angle, rotate, scale, sub
from .astrodynamics import (
    effective_navigation_radius_m,
    multi_body_accel_bci,
    navigation_primary_body,
    orbital_elements,
    propagate_numeric_adaptive,
    propagate_universal,
    third_body_perturbation_bci,
)
from .clock import NS_PER_SECOND
from .engineering import ShipEngineeringState, advance_engineering_interval
from .ephemeris import CelestialCatalogue
from .frames import SOL_ICRF, StateVector
from .propulsion import (
    PropulsionProfile,
    check_non_relativistic,
    get_propulsion_profile,
)

VALID_FIDELITIES = frozenset({
    "ACTIVE", "POWERED", "COAST_ANALYTIC", "COAST_NUMERIC", "DOCKED", "DESTROYED",
})


@dataclass
class HybridShipNode:
    """Single ship's hybrid propagation & engineering state anchored to `BCI:<primary_body_id>`."""

    ship_id: str
    primary_body_id: str
    epoch_ns: int
    position_m: tuple[float, float, float]
    velocity_mps: tuple[float, float, float]
    q_wxyz: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)
    omega_rad_s: tuple[float, float, float] = (0.0, 0.0, 0.0)
    fidelity: str = "COAST_ANALYTIC"
    profile: PropulsionProfile = field(default_factory=lambda: get_propulsion_profile("ceres_courier_ntr"))
    engineering: ShipEngineeringState = field(default_factory=ShipEngineeringState)
    faction: str = "alpha"
    hostile_to: set[str] = field(default_factory=set)
    collision_radius_m: float = 25.0
    encounter_radius_m: float = 2_500.0
    docked_station_id: str | None = None
    docked_berth_id: str | None = None
    station_keeping_station_id: str | None = None
    station_keeping_offset_rad: float = 0.0
    is_background_logistics: bool = False
    cumulative_analytic_err_m: float = 0.0
    # Optional thrust callback: (t_s_rel, r_bci, v_bci, eng) -> (thrust_n, unit_dir_bci)
    thrust_controller: Callable[[float, tuple[float, float, float], tuple[float, float, float], ShipEngineeringState], tuple[float, tuple[float, float, float]]] | None = None
    last_delivered_thrust_n: float = 0.0
    external_heat_w: float = 0.0
    events: list[dict[str, Any]] = field(default_factory=list)

    @property
    def docked_frame_id(self) -> str | None:
        if self.fidelity == "DOCKED" and self.docked_station_id and self.docked_berth_id:
            return f"PORT:{self.docked_station_id}:{self.docked_berth_id}"
        return None

    @property
    def frame_id(self) -> str:
        # position_m, velocity_mps, q_wxyz & omega_rad_s are always stored in BCI:<primary_body_id>.
        return f"BCI:{self.primary_body_id}"

    def to_dict(self) -> dict[str, Any]:
        docked_fid = self.docked_frame_id
        out = {
            "ship_id": self.ship_id,
            "primary_body_id": self.primary_body_id,
            "frame_id": self.frame_id,
            "docked_frame_id": docked_fid,
            "epoch_ns": str(self.epoch_ns),
            "position_m": list(self.position_m),
            "velocity_mps": list(self.velocity_mps),
            "q_wxyz": list(self.q_wxyz),
            "omega_rad_s": list(self.omega_rad_s),
            "fidelity": self.fidelity,
            "profile_id": self.profile.profile_id,
            "faction": str(self.faction),
            "hostile_to": sorted(self.hostile_to),
            "collision_radius_m": float(self.collision_radius_m),
            "encounter_radius_m": float(self.encounter_radius_m),
            "docked_station_id": self.docked_station_id,
            "docked_berth_id": self.docked_berth_id,
            "station_keeping_station_id": self.station_keeping_station_id,
            "station_keeping_offset_rad": float(self.station_keeping_offset_rad),
            "engineering": self.engineering.to_dict(),
        }
        if docked_fid is not None:
            out["port_relative"] = {
                "frame_id": docked_fid,
                "position_m": [0.0, 0.0, 0.0],
                "velocity_mps": [0.0, 0.0, 0.0],
                "q_wxyz": [1.0, 0.0, 0.0, 0.0],
            }
        return out


class HybridPropagationScheduler:
    """Authoritative 6-mode hybrid orbital scheduler with swept collision/encounter bracketing (A06-A08, A16, P03)."""

    def __init__(
        self,
        catalogue: CelestialCatalogue,
        *,
        analytic_pos_budget_m: float = 50.0,
        active_tick_s: float = 1.0 / 60.0,
    ) -> None:
        self.catalogue = catalogue
        self.analytic_pos_budget_m = float(analytic_pos_budget_m)
        self.active_tick_s = float(active_tick_s)
        self.nodes: dict[str, HybridShipNode] = {}
        self._active_collisions: set[tuple[str, str]] = set()
        self._active_encounters: set[tuple[str, str]] = set()
        self.berth_reserved_by_fn: Callable[[str, str, str, int], str | None] | None = None
        self.berth_size_check_fn: Callable[[str, str], dict[str, Any] | None] | None = None
        self.on_ship_docked: Callable[[str, str, str, int], None] | None = None
        self.on_ship_undocked: Callable[[str, str, str, int], None] | None = None
        self.on_ship_destroyed: Callable[[str, int, str], None] | None = None
        self.promotion_reasons: dict[str, int] = {}

    def record_promotion_reason(self, reason: str) -> None:
        key = str(reason)
        self.promotion_reasons[key] = self.promotion_reasons.get(key, 0) + 1

    def add_node(self, node: HybridShipNode) -> None:
        if node.fidelity == "DOCKED" and node.docked_station_id and node.docked_berth_id:
            self._sync_docked_pose(node, node.epoch_ns)
        self.nodes[node.ship_id] = node

    def _sync_docked_pose(self, node: HybridShipNode, epoch_ns: int) -> None:
        assert node.docked_station_id and node.docked_berth_id
        ps = self.catalogue.port_state_bci(node.docked_station_id, node.docked_berth_id, epoch_ns)
        node.position_m = ps.position_m
        node.velocity_mps = ps.velocity_mps
        node.q_wxyz = ps.q_wxyz
        node.omega_rad_s = ps.omega_rad_s
        node.epoch_ns = int(epoch_ns)

    def node_state_sol(self, node: HybridShipNode) -> StateVector:
        """Transform `node` kinematics cleanly to `SOL_ICRF` at `node.epoch_ns`."""
        if node.primary_body_id == self.catalogue.root_body_id:
            return StateVector(
                SOL_ICRF,
                int(node.epoch_ns),
                node.position_m,
                node.velocity_mps,
                node.q_wxyz,
                node.omega_rad_s,
            )
        sv = StateVector(
            node.frame_id,
            int(node.epoch_ns),
            node.position_m,
            node.velocity_mps,
            node.q_wxyz,
            node.omega_rad_s,
        )
        return self.catalogue.frames.transform(sv, SOL_ICRF)

    def reparent_node(
        self,
        node: HybridShipNode,
        new_primary_body_id: str,
        *,
        reason: str = "soi_transition",
    ) -> dict[str, Any] | None:
        """Atomically reparent `node` to `BCI:<new_primary_body_id>` preserving SOL_ICRF state & attitude."""
        if node.fidelity in ("DOCKED", "DESTROYED") or node.primary_body_id == new_primary_body_id:
            return None
        if new_primary_body_id not in self.catalogue.bodies:
            raise KeyError(f"unknown_primary_body:{new_primary_body_id}")
        old_body = node.primary_body_id
        sv = StateVector(
            node.frame_id,
            int(node.epoch_ns),
            node.position_m,
            node.velocity_mps,
            node.q_wxyz,
            node.omega_rad_s,
        )
        converted = self.catalogue.frames.transform(sv, f"BCI:{new_primary_body_id}")
        node.primary_body_id = str(new_primary_body_id)
        node.position_m = converted.position_m
        node.velocity_mps = converted.velocity_mps
        node.q_wxyz = converted.q_wxyz
        node.omega_rad_s = converted.omega_rad_s
        node.cumulative_analytic_err_m = 0.0
        ev = {
            "kind": "primary_body_changed",
            "epoch_ns": int(node.epoch_ns),
            "ship_id": node.ship_id,
            "from_body_id": old_body,
            "to_body_id": node.primary_body_id,
            "reason": reason,
        }
        node.events.append(ev)
        self.record_promotion_reason("reparent")
        return ev

    def maybe_reparent_node(self, node: HybridShipNode) -> dict[str, Any] | None:
        """Check Hill-sphere hysteresis navigation label and reparent if crossing domain boundary."""
        if node.fidelity in ("DOCKED", "DESTROYED"):
            return None
        if node.primary_body_id == self.catalogue.root_body_id:
            r_sol = node.position_m
        else:
            bpos = self.catalogue.body_positions_sol(int(node.epoch_ns))[node.primary_body_id]
            r_sol = (bpos[0] + node.position_m[0], bpos[1] + node.position_m[1], bpos[2] + node.position_m[2])
        target = navigation_primary_body(
            self.catalogue,
            r_sol,
            int(node.epoch_ns),
            current_body_id=node.primary_body_id,
        )
        if target != node.primary_body_id:
            return self.reparent_node(node, target, reason="navigation_hill_transition")
        return None

    def dock_ship(self, ship_id: str, station_id: str, berth_id: str, epoch_ns: int) -> dict[str, Any]:
        node = self.nodes.get(ship_id)
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        st = self.catalogue.stations.get(station_id)
        if st is None:
            return {"ok": False, "reason": "unknown_station"}
        port = next((p for p in st.ports if p.berth_id == berth_id), None)
        if port is None:
            return {"ok": False, "reason": "unknown_berth"}
        if self.berth_size_check_fn is not None:
            size_refusal = self.berth_size_check_fn(ship_id, station_id)
            if isinstance(size_refusal, dict) and not size_refusal.get("ok", True):
                return size_refusal

        # Enforce exclusive berth occupancy before modifying ship pose or latch state
        occupant = next(
            (
                other.ship_id
                for other in sorted(self.nodes.values(), key=lambda n: n.ship_id)
                if other.ship_id != ship_id
                and other.fidelity == "DOCKED"
                and other.docked_station_id == station_id
                and other.docked_berth_id == berth_id
            ),
            None,
        )
        if occupant is not None:
            return {"ok": False, "reason": "berth_occupied", "occupant_ship_id": occupant}
        if self.berth_reserved_by_fn is not None:
            res_holder = self.berth_reserved_by_fn(station_id, berth_id, ship_id, int(epoch_ns))
            if res_holder is not None and res_holder != ship_id:
                return {"ok": False, "reason": "berth_reserved", "reserved_ship_id": res_holder}
        if node.fidelity == "DOCKED":
            return {
                "ok": False,
                "reason": "ship_already_docked",
                "station_id": node.docked_station_id,
                "berth_id": node.docked_berth_id,
            }

        ps = self.catalogue.port_state_bci(station_id, berth_id, epoch_ns)
        rel_pos = sub(node.position_m, ps.position_m)
        dist = norm(rel_pos)
        vrel = norm(sub(node.velocity_mps, ps.velocity_mps))
        if dist > port.capture_radius_m:
            return {"ok": False, "reason": "outside_capture_radius", "distance_m": dist}
        if vrel > port.max_rel_speed_mps:
            return {"ok": False, "reason": "approach_speed_too_high", "rel_speed_mps": vrel}

        # Enforce forward approach corridorcone (PORT +X points outward from station bulkhead)
        port_fwd = rotate(ps.q_wxyz, (1.0, 0.0, 0.0))
        axial_m = dot(rel_pos, port_fwd)
        lateral_m = norm(sub(rel_pos, scale(port_fwd, axial_m)))
        max_lat_m = max(3.0, 0.35 * max(0.0, axial_m) + 2.0)
        if axial_m < -2.0 or lateral_m > max_lat_m:
            return {
                "ok": False,
                "reason": "outside_dock_corridor",
                "axial_m": axial_m,
                "lateral_m": lateral_m,
                "max_lateral_m": max_lat_m,
            }

        # Enforce attitude & roll alignment against rotating port collar before capture
        ship_fwd = rotate(node.q_wxyz, (1.0, 0.0, 0.0))
        port_up = rotate(ps.q_wxyz, (0.0, 0.0, 1.0))
        ship_up = rotate(node.q_wxyz, (0.0, 0.0, 1.0))
        fwd_angle_deg = math.degrees(angle_between_vectors(ship_fwd, port_fwd))
        roll_angle_deg = math.degrees(angle_between_vectors(ship_up, port_up))
        att_angle_deg = math.degrees(quat_angle(node.q_wxyz, ps.q_wxyz))
        if fwd_angle_deg > 12.0 or roll_angle_deg > 18.0 or att_angle_deg > 20.0:
            return {
                "ok": False,
                "reason": "attitude_misaligned",
                "angle_deg": fwd_angle_deg,
                "roll_deg": roll_angle_deg,
                "attitude_err_deg": att_angle_deg,
            }

        closing_mps = -dot(rel_pos, sub(node.velocity_mps, ps.velocity_mps)) / dist if dist > 1e-6 else 0.0
        pre_dock_metrics = {
            "range_m": round(dist, 4),
            "axial_m": round(abs(axial_m), 4),
            "signed_axial_m": round(axial_m, 4),
            "lateral_m": round(lateral_m, 4),
            "max_lateral_m": round(max_lat_m, 4),
            "closing_mps": round(closing_mps, 4),
            "rel_speed_mps": round(vrel, 4),
            "angle_deg": round(fwd_angle_deg, 2),
            "roll_deg": round(roll_angle_deg, 2),
            "attitude_err_deg": round(att_angle_deg, 2),
            "corridor_ok": True,
        }

        node.fidelity = "DOCKED"
        node.docked_station_id = station_id
        node.docked_berth_id = berth_id
        node.station_keeping_station_id = None
        node.thrust_controller = None
        node.last_delivered_thrust_n = 0.0
        self._sync_docked_pose(node, epoch_ns)
        ev = {
            "kind": "docked_latched",
            "epoch_ns": int(epoch_ns),
            "station_id": station_id,
            "berth_id": berth_id,
            "pre_dock_metrics": pre_dock_metrics,
        }
        node.events.append(ev)
        self.record_promotion_reason("dock")
        if self.on_ship_docked is not None:
            self.on_ship_docked(ship_id, station_id, berth_id, int(epoch_ns))
        return {"ok": True, **ev}

    def undock_ship(self, ship_id: str, epoch_ns: int, *, push_off_mps: float = 0.0) -> dict[str, Any]:
        """Undock from rotating port: inherits exact port position & rotating velocity V_st + omega x r_port!"""
        node = self.nodes[ship_id]
        if node.fidelity != "DOCKED" or not node.docked_station_id or not node.docked_berth_id:
            return {"ok": False, "reason": "not_docked"}
        self._sync_docked_pose(node, epoch_ns)
        st_id, b_id = node.docked_station_id, node.docked_berth_id
        if push_off_mps > 0.0:
            st_sv = self.catalogue.station_state_bci(st_id, epoch_ns)
            out_dir = normalize(sub(node.position_m, st_sv.position_m), fallback=(1.0, 0.0, 0.0))
            node.velocity_mps = add(node.velocity_mps, scale(out_dir, float(push_off_mps)))
        node.docked_station_id = None
        node.docked_berth_id = None
        node.fidelity = "ACTIVE"
        if self.on_ship_undocked is not None:
            self.on_ship_undocked(ship_id, st_id, b_id, int(epoch_ns))
        ev = {"kind": "undocked", "epoch_ns": int(epoch_ns), "station_id": st_id, "berth_id": b_id}
        node.events.append(ev)
        self.record_promotion_reason("undock")
        return {"ok": True, **ev}

    def qualify_analytic_coast(self, node: HybridShipNode, dt_s: float) -> tuple[bool, float]:
        """Conservative third-body error bound 0.5 * a_pert * dt^2 vs cumulative analytic budget."""
        if node.thrust_controller is not None or node.fidelity in ("ACTIVE", "POWERED", "DOCKED", "DESTROYED"):
            return False, math.inf
        a_pert = norm(third_body_perturbation_bci(node.position_m, node.primary_body_id, node.epoch_ns, self.catalogue))
        err_est = 0.5 * a_pert * (dt_s * dt_s)
        # Heliocentric background logistics freighters use a relaxed 50 km conic budget (3e-7 relative @ 1 AU)
        # while preserving full Hill-sphere reparenting, surface grazing, and swept-pair checks.
        budget_m = (
            max(self.analytic_pos_budget_m, 50_000.0)
            if (node.is_background_logistics and node.primary_body_id == self.catalogue.root_body_id)
            else self.analytic_pos_budget_m
        )
        return (node.cumulative_analytic_err_m + err_est) <= budget_m, err_est

    def _check_surface_grazing(self, node: HybridShipNode, dt_s: float) -> float | None:
        """Check whether coast trajectory intersects primary body radius during [0, dt_s]; returns root t_s or None."""
        body = self.catalogue.bodies[node.primary_body_id]
        mu = body.gm_m3_s2
        r0 = node.position_m
        v0 = node.velocity_mps
        # Fast periapsis pre-filter: if two-body periapsis is well above surface + margin, safe!
        r0_m = norm(r0)
        if r0_m <= body.radius_m:
            return 0.0
        # Also verify non-primary nearby/perturber bodies cannot suffer direct surface grazing during long coasts
        if node.primary_body_id == self.catalogue.root_body_id or dt_s > 600.0:
            sv_sol = self.node_state_sol(node)
            sx, sy, sz = sv_sol.position_m
            pos_map = self.catalogue.body_positions_for_primary(node.primary_body_id, node.epoch_ns)
            for bid, b_pos in pos_map.items():
                if bid == node.primary_body_id:
                    continue
                bspec = self.catalogue.bodies[bid]
                dx = sx - b_pos[0]
                dy = sy - b_pos[1]
                dz = sz - b_pos[2]
                if dx * dx + dy * dy + dz * dz <= bspec.radius_m * bspec.radius_m:
                    self.reparent_node(node, bid, reason="surface_impact_body")
                    return 0.0
        h_mag = norm((
            r0[1] * v0[2] - r0[2] * v0[1],
            r0[2] * v0[0] - r0[0] * v0[2],
            r0[0] * v0[1] - r0[1] * v0[0],
        ))
        v2 = dot(v0, v0)
        e_vec = scale(sub(scale(r0, v2 - mu / r0_m), scale(v0, dot(r0, v0))), 1.0 / mu)
        e = norm(e_vec)
        p = (h_mag * h_mag) / mu
        r_peri = p / (1.0 + e) if h_mag > 1e-6 else 0.0
        if r_peri > body.radius_m * 1.05:
            return None
        # Sample along interval & bisect exact impact root
        n_samp = max(8, min(128, int(dt_s / 30.0) + 4))
        prev_t = 0.0
        prev_alt = r0_m - body.radius_m
        for k in range(1, n_samp + 1):
            tk = dt_s * (k / n_samp)
            pr = propagate_universal(r0, v0, tk, mu)
            if not pr.ok:
                continue
            alt = norm(pr.r) - body.radius_m
            if alt <= 0.0:
                ta, tb = prev_t, tk
                for _ in range(36):
                    tm = 0.5 * (ta + tb)
                    pm = propagate_universal(r0, v0, tm, mu)
                    if pm.ok and norm(pm.r) - body.radius_m > 0.0:
                        ta = tm
                    else:
                        tb = tm
                return 0.5 * (ta + tb)
            prev_t, prev_alt = tk, alt
        return None

    def _pair_rel_dist(
        self,
        a: HybridShipNode,
        b: HybridShipNode,
        off_a: float,
        off_b: float,
        t_s: float,
        mu: float,
    ) -> float | None:
        pa = propagate_universal(a.position_m, a.velocity_mps, off_a + t_s, mu)
        pb = propagate_universal(b.position_m, b.velocity_mps, off_b + t_s, mu)
        if not (pa.ok and pb.ok):
            return None
        return norm(sub(pa.r, pb.r))

    def _refine_first_entry(
        self,
        a: HybridShipNode,
        b: HybridShipNode,
        off_a: float,
        off_b: float,
        mu: float,
        t_lo: float,
        t_hi: float,
        thresh: float,
    ) -> float | None:
        """Refine exact first-entry root `d(t) == thresh` on `[t_lo, t_hi]` to sub-microsecond accuracy."""
        d_lo = self._pair_rel_dist(a, b, off_a, off_b, t_lo, mu)
        if d_lo is not None and d_lo <= thresh:
            return t_lo
        # Find minimum via golden-section search in case d(t_hi) > thresh as well
        t_inner = t_hi
        d_hi = self._pair_rel_dist(a, b, off_a, off_b, t_hi, mu)
        if d_hi is None or d_hi > thresh:
            phi = 0.6180339887498949
            g_lo, g_hi = t_lo, t_hi
            x1 = g_hi - phi * (g_hi - g_lo)
            x2 = g_lo + phi * (g_hi - g_lo)
            f1 = self._pair_rel_dist(a, b, off_a, off_b, x1, mu)
            f2 = self._pair_rel_dist(a, b, off_a, off_b, x2, mu)
            for _ in range(28):
                if f1 is None or f2 is None:
                    break
                if f1 <= thresh or f2 <= thresh:
                    if f1 <= thresh:
                        t_inner = x1
                    else:
                        t_inner = x2
                    if f1 <= f2:
                        g_hi, x2, f2 = x2, x1, f1
                        x1 = g_hi - phi * (g_hi - g_lo)
                        f1 = self._pair_rel_dist(a, b, off_a, off_b, x1, mu)
                    else:
                        g_lo, x1, f1 = x1, x2, f2
                        x2 = g_lo + phi * (g_hi - g_lo)
                        f2 = self._pair_rel_dist(a, b, off_a, off_b, x2, mu)
                elif f1 < f2:
                    g_hi, x2, f2 = x2, x1, f1
                    x1 = g_hi - phi * (g_hi - g_lo)
                    f1 = self._pair_rel_dist(a, b, off_a, off_b, x1, mu)
                else:
                    g_lo, x1, f1 = x1, x2, f2
                    x2 = g_lo + phi * (g_hi - g_lo)
                    f2 = self._pair_rel_dist(a, b, off_a, off_b, x2, mu)
            d_inner = self._pair_rel_dist(a, b, off_a, off_b, t_inner, mu)
            if d_inner is None or d_inner > thresh:
                cand_t = 0.5 * (g_lo + g_hi)
                d_cand = self._pair_rel_dist(a, b, off_a, off_b, cand_t, mu)
                if d_cand is None or d_cand > thresh:
                    return None
                t_inner = cand_t

        lo, hi = t_lo, t_inner
        for _ in range(40):
            if (hi - lo) <= 1e-7:
                break
            mid = 0.5 * (lo + hi)
            dm = self._pair_rel_dist(a, b, off_a, off_b, mid, mu)
            if dm is None or dm <= thresh:
                hi = mid
            else:
                lo = mid
        return hi

    def _ship_radial_annulus(self, node: HybridShipNode, max_dt_s: float = 0.0) -> tuple[float, float, float]:
        """Conservative (r_min_m, r_max_m, v_max_mps) around `primary_body_id`."""
        r0 = node.position_m
        v0 = node.velocity_mps
        r_mag = norm(r0)
        v_sq = dot(v0, v0)
        if node.thrust_controller is not None:
            if max_dt_s > 0.0 and max_dt_s <= 600.0 and r_mag > 1.0:
                v_cur = math.sqrt(v_sq)
                a_max = max(50.0, node.profile.max_thrust_n / max(1.0, node.engineering.dry_mass_kg))
                dr = v_cur * max_dt_s + 0.5 * a_max * max_dt_s * max_dt_s + 50_000.0
                return (max(0.0, r_mag - dr), r_mag + dr, v_cur + a_max * max_dt_s + 50.0)
            return (0.0, math.inf, math.inf)
        body = self.catalogue.bodies.get(node.primary_body_id)
        if body is None or body.gm_m3_s2 <= 0.0:
            return (0.0, math.inf, math.inf)
        mu = body.gm_m3_s2
        if r_mag <= 1.0:
            return (0.0, math.inf, math.inf)
        energy = 0.5 * v_sq - mu / r_mag
        if energy >= -1e-9:
            return (0.0, math.inf, math.inf)
        a_m = -mu / (2.0 * energy)
        hx = r0[1] * v0[2] - r0[2] * v0[1]
        hy = r0[2] * v0[0] - r0[0] * v0[2]
        hz = r0[0] * v0[1] - r0[1] * v0[0]
        h_sq = hx * hx + hy * hy + hz * hz
        ecc = math.sqrt(max(0.0, 1.0 + (2.0 * energy * h_sq) / (mu * mu)))
        if ecc >= 0.98:
            return (0.0, math.inf, math.inf)
        r_p = max(1.0, a_m * (1.0 - ecc))
        r_a = a_m * (1.0 + ecc)
        v_max = math.sqrt(max(v_sq, mu * max(0.0, 2.0 / r_p - 1.0 / a_m))) + 50.0
        pad = max(50_000.0, 1e-4 * r_a + 100_000.0) if node.primary_body_id == self.catalogue.root_body_id else max(50_000.0, 0.01 * r_a)
        return (max(0.0, r_p - pad), r_a + pad, v_max)

    def _detect_swept_pair_encounters(
        self,
        target_epoch_ns: int,
        *,
        ignore_pairs: set[tuple[str, str]] | None = None,
        exclude_sids: set[str] | None = None,
        only_sids: set[str] | None = None,
        skip_bodies: set[str] | None = None,
    ) -> list[tuple[float, str, str, str]]:
        """Broad-phase (body bounding-sphere + radial annulus sweep-line) + curved-orbit root bracketing."""
        ships = sorted(
            (
                n for n in self.nodes.values()
                if n.fidelity not in ("DESTROYED", "DOCKED")
                and (exclude_sids is None or n.ship_id not in exclude_sids)
                and (skip_bodies is None or n.primary_body_id not in skip_bodies)
            ),
            key=lambda n: n.ship_id,
        )
        if len(ships) < 2:
            return []
        hits: list[tuple[float, str, str, str]] = []
        sol_cache: dict[str, StateVector] = {}

        def _sol_sv(node: HybridShipNode) -> StateVector:
            sv = sol_cache.get(node.ship_id)
            if sv is None:
                sv = self.node_state_sol(node)
                sol_cache[node.ship_id] = sv
            return sv

        # Group ships by primary body so N=1,000 coasts scale as O(N log N) instead of O(N^2)
        by_body: dict[str, list[tuple[float, float, float, HybridShipNode]]] = {}
        body_bounds: dict[str, tuple[tuple[float, float, float], float, float, float]] = {}
        for s in ships:
            dt_s_node = max(0.0, (int(target_epoch_ns) - int(s.epoch_ns)) / float(NS_PER_SECOND))
            ann_mn, ann_mx, vmax = self._ship_radial_annulus(s, max_dt_s=dt_s_node)
            by_body.setdefault(s.primary_body_id, []).append((ann_mn, ann_mx, vmax, s))

        # Same-body radial annulus sweep-line (exact O(N log N + intersecting_pairs))
        for bid, items in by_body.items():
            if len(items) < 2:
                continue
            if only_sids is not None and not any(x[3].ship_id in only_sids for x in items):
                continue
            mu = self.catalogue.bodies[bid].gm_m3_s2
            items.sort(key=lambda item: (item[0], item[3].ship_id))
            prop_cache: dict[tuple[str, float], Any] = {}

            def _prop_cached(sh: HybridShipNode, dt_eval: float) -> Any:
                pk = (sh.ship_id, round(dt_eval, 6))
                res_p = prop_cache.get(pk)
                if res_p is None:
                    res_p = propagate_universal(sh.position_m, sh.velocity_mps, dt_eval, mu)
                    prop_cache[pk] = res_p
                return res_p

            max_body_thresh = max((max(x[3].collision_radius_m, x[3].encounter_radius_m) for x in items), default=0.0) * 2.0 + 10_000.0
            for i in range(len(items)):
                r_min_a, r_max_a, v_max_a, a = items[i]
                limit_r = r_max_a + max_body_thresh
                for j in range(i + 1, len(items)):
                    r_min_b, _r_max_b, v_max_b, b = items[j]
                    if r_min_b > limit_r:
                        break
                    if only_sids is not None and a.ship_id not in only_sids and b.ship_id not in only_sids:
                        continue
                    if a.station_keeping_station_id and b.station_keeping_station_id:
                        continue
                    pair_key = (min(a.ship_id, b.ship_id), max(a.ship_id, b.ship_id))
                    if ignore_pairs and pair_key in ignore_pairs:
                        continue
                    t0_ns = max(a.epoch_ns, b.epoch_ns)
                    dt_s = (target_epoch_ns - t0_ns) / float(NS_PER_SECOND)
                    if dt_s <= 1e-9:
                        continue
                    off_a = (t0_ns - a.epoch_ns) / float(NS_PER_SECOND)
                    off_b = (t0_ns - b.epoch_ns) / float(NS_PER_SECOND)
                    hostile = (b.faction in a.hostile_to) or (a.faction in b.hostile_to)
                    thresh_col = a.collision_radius_m + b.collision_radius_m
                    thresh_enc = max(a.encounter_radius_m, b.encounter_radius_m) if hostile else thresh_col
                    pa0 = _prop_cached(a, off_a) if abs(off_a) > 1e-9 else None
                    pb0 = _prop_cached(b, off_b) if abs(off_b) > 1e-9 else None
                    ra0, va0 = (pa0.r, pa0.v) if (pa0 and pa0.ok) else (a.position_m, a.velocity_mps)
                    rb0, vb0 = (pb0.r, pb0.v) if (pb0 and pb0.ok) else (b.position_m, b.velocity_mps)
                    d0 = norm(sub(ra0, rb0))
                    if d0 > thresh_col * 1.15:
                        self._active_collisions.discard(pair_key)
                    if d0 > thresh_enc * 1.15:
                        self._active_encounters.discard(pair_key)
                    vrel0 = norm(sub(va0, vb0))
                    if math.isfinite(v_max_a) and math.isfinite(v_max_b):
                        if d0 > thresh_enc + (v_max_a + v_max_b) * dt_s + 50_000.0:
                            continue
                    elif d0 > thresh_enc + (vrel0 + 10.0) * dt_s + 50_000.0 and dt_s < 3600.0:
                        continue

                    if d0 <= thresh_col and pair_key not in self._active_collisions:
                        hits.append((0.0, "collision", a.ship_id, b.ship_id))
                        continue
                    if hostile and d0 <= thresh_enc and pair_key not in self._active_encounters:
                        hits.append((0.0, "hostile_encounter", a.ship_id, b.ship_id))
                        continue

                    n_samp = max(12, min(96, int(dt_s / 20.0) + 8))
                    prev_t = 0.0
                    r_rel0 = sub(ra0, rb0)
                    for k in range(1, n_samp + 1):
                        tk = dt_s * (k / n_samp)
                        pa = _prop_cached(a, off_a + tk)
                        pb = _prop_cached(b, off_b + tk)
                        if not (pa.ok and pb.ok):
                            continue
                        r_rel1 = sub(pa.r, pb.r)
                        dk = norm(r_rel1)
                        if dk > thresh_col * 1.15:
                            self._active_collisions.discard(pair_key)
                        if dk > thresh_enc * 1.15:
                            self._active_encounters.discard(pair_key)
                        seg = sub(r_rel1, r_rel0)
                        seg_sq = dot(seg, seg)
                        u = max(0.0, min(1.0, -dot(r_rel0, seg) / seg_sq)) if seg_sq > 1e-12 else 0.0
                        d_chord = norm(add(r_rel0, scale(seg, u)))
                        sag_pad = max(10.0, 0.05 * math.sqrt(seg_sq))
                        if min(dk, d_chord) <= thresh_enc + sag_pad:
                            t_col = (
                                self._refine_first_entry(a, b, off_a, off_b, mu, prev_t, tk, thresh_col)
                                if pair_key not in self._active_collisions
                                else None
                            )
                            t_enc = (
                                self._refine_first_entry(a, b, off_a, off_b, mu, prev_t, tk, thresh_enc)
                                if (hostile and pair_key not in self._active_encounters)
                                else None
                            )
                            if t_col is not None and (t_enc is None or t_col <= t_enc + 1e-6):
                                hits.append((t_col, "collision", a.ship_id, b.ship_id))
                                break
                            if t_enc is not None:
                                hits.append((t_enc, "hostile_encounter", a.ship_id, b.ship_id))
                                break
                        prev_t, r_rel0 = tk, r_rel1

        # Cross-body SOI-border proximity check using body-level SOL bounding spheres first
        body_ids = sorted(by_body.keys())
        if len(body_ids) > 1:
            root_star = self.catalogue.root_body_id
            mu_sol = self.catalogue.bodies[root_star].gm_m3_s2
            body_min_ns: dict[str, int] = {}
            for bid in body_ids:
                items = by_body[bid]
                b_ref_ns = max(x[3].epoch_ns for x in items)
                body_min_ns[bid] = min(x[3].epoch_ns for x in items)
                b_sv = self.catalogue.body_state_sol(bid, b_ref_ns)
                max_r_b = 0.0
                max_v_b = 0.0
                max_thresh_b = 0.0
                unbounded_b = False
                for _mn, mx, _vmx, s in items:
                    max_r_b = max(max_r_b, norm(s.position_m))
                    if math.isfinite(mx):
                        max_r_b = max(max_r_b, mx)
                    else:
                        unbounded_b = True
                    max_v_b = max(max_v_b, norm(s.velocity_mps))
                    max_thresh_b = max(max_thresh_b, s.collision_radius_m, s.encounter_radius_m)
                if unbounded_b or bid == root_star:
                    max_r_b = math.inf
                body_bounds[bid] = (b_sv.position_m, max_r_b, max_v_b, max_thresh_b)

            for bi in range(len(body_ids)):
                bid_a = body_ids[bi]
                pos_a, r_a, v_a, th_a = body_bounds[bid_a]
                items_a = by_body[bid_a]
                for bj in range(bi + 1, len(body_ids)):
                    bid_b = body_ids[bj]
                    pos_b, r_b, v_b, th_b = body_bounds[bid_b]
                    items_b = by_body[bid_b]
                    max_dt_pair = max(
                        max(0.0, (target_epoch_ns - min(body_min_ns[bid_a], body_min_ns[bid_b])) / float(NS_PER_SECOND)),
                        1.0,
                    )
                    if math.isfinite(r_a) and math.isfinite(r_b):
                        d_bodies = norm(sub(pos_a, pos_b))
                        # Upper bound on relative displacement over max_dt_pair
                        sep_pad = (v_a + v_b + 120_000.0) * max_dt_pair + th_a + th_b + 50_000.0
                        if d_bodies - r_a - r_b > sep_pad:
                            continue
                    # Fast heliocentric band filter when one side orbits "sol" directly and the other is a localized body
                    sol_band_b = (norm(pos_b), r_b + (v_b + 60_000.0) * max_dt_pair + th_b + 50_000.0) if (bid_a == root_star and math.isfinite(r_b)) else None
                    sol_band_a = (norm(pos_a), r_a + (v_a + 60_000.0) * max_dt_pair + th_a + 50_000.0) if (bid_b == root_star and math.isfinite(r_a)) else None
                    for _a0, _a1, _av, a in items_a:
                        if sol_band_b is not None and math.isfinite(_a1):
                            rb_c, rb_pad = sol_band_b
                            if _a1 + _av * max_dt_pair < rb_c - rb_pad or _a0 - _av * max_dt_pair > rb_c + rb_pad:
                                continue
                        for _b0, _b1, _bv, b in items_b:
                            if sol_band_a is not None and math.isfinite(_b1):
                                ra_c, ra_pad = sol_band_a
                                if _b1 + _bv * max_dt_pair < ra_c - ra_pad or _b0 - _bv * max_dt_pair > ra_c + ra_pad:
                                    continue
                            if a.station_keeping_station_id and b.station_keeping_station_id:
                                continue
                            pair_key = (min(a.ship_id, b.ship_id), max(a.ship_id, b.ship_id))
                            if ignore_pairs and pair_key in ignore_pairs:
                                continue
                            sa_sol = _sol_sv(a)
                            sb_sol = _sol_sv(b)
                            t0_ns = max(a.epoch_ns, b.epoch_ns)
                            dt_s = (target_epoch_ns - t0_ns) / float(NS_PER_SECOND)
                            if dt_s <= 1e-9:
                                continue
                            # Align both cross-body states to common start epoch t0_ns before comparing positions
                            off_a_sol = (t0_ns - sa_sol.epoch_ns) / float(NS_PER_SECOND)
                            off_b_sol = (t0_ns - sb_sol.epoch_ns) / float(NS_PER_SECOND)
                            pa0_sol = propagate_universal(sa_sol.position_m, sa_sol.velocity_mps, off_a_sol, mu_sol) if abs(off_a_sol) > 1e-9 else None
                            pb0_sol = propagate_universal(sb_sol.position_m, sb_sol.velocity_mps, off_b_sol, mu_sol) if abs(off_b_sol) > 1e-9 else None
                            ra0_sol, va0_sol = (pa0_sol.r, pa0_sol.v) if (pa0_sol and pa0_sol.ok) else (sa_sol.position_m, sa_sol.velocity_mps)
                            rb0_sol, vb0_sol = (pb0_sol.r, pb0_sol.v) if (pb0_sol and pb0_sol.ok) else (sb_sol.position_m, sb_sol.velocity_mps)
                            vrel_sol = norm(sub(va0_sol, vb0_sol))
                            d_sol0 = norm(sub(ra0_sol, rb0_sol))
                            hostile = (b.faction in a.hostile_to) or (a.faction in b.hostile_to)
                            thresh_col = a.collision_radius_m + b.collision_radius_m
                            thresh_enc = max(a.encounter_radius_m, b.encounter_radius_m) if hostile else thresh_col
                            if d_sol0 <= thresh_enc + (vrel_sol + 50.0) * dt_s + 20_000.0:
                                p_a = propagate_universal(ra0_sol, va0_sol, dt_s, mu_sol)
                                p_b = propagate_universal(rb0_sol, vb0_sol, dt_s, mu_sol)
                                r0_c = sub(ra0_sol, rb0_sol)
                                r1_c = sub(p_a.r if p_a.ok else ra0_sol, p_b.r if p_b.ok else rb0_sol)
                                seg_c = sub(r1_c, r0_c)
                                seg_sq = dot(seg_c, seg_c)
                                u = max(0.0, min(1.0, -dot(r0_c, seg_c) / seg_sq)) if seg_sq > 1e-12 else 0.0
                                d_c = norm(add(r0_c, scale(seg_c, u)))
                                if d_c <= thresh_col and pair_key not in self._active_collisions:
                                    hits.append((u * dt_s, "collision", a.ship_id, b.ship_id))
                                elif hostile and d_c <= thresh_enc and pair_key not in self._active_encounters:
                                    hits.append((u * dt_s, "hostile_encounter", a.ship_id, b.ship_id))
        # Sort by absolute encounter epoch (hit_ns) so staggered-epoch pairs preserve strict chronology!
        hits.sort(
            key=lambda h: (
                max(int(self.nodes[h[2]].epoch_ns), int(self.nodes[h[3]].epoch_ns)) + int(round(h[0] * NS_PER_SECOND)),
                h[2],
                h[3],
            )
        )
        return hits

    def apply_pair_event(
        self,
        sid_a: str,
        sid_b: str,
        kind: str,
        hit_ns: int,
    ) -> list[dict[str, Any]]:
        """Apply resolved swept collision or hostile encounter at exact `hit_ns`."""
        a = self.nodes[sid_a]
        b = self.nodes[sid_b]
        pair_key = (min(sid_a, sid_b), max(sid_a, sid_b))
        out_events: list[dict[str, Any]] = []
        if kind == "collision":
            self._active_collisions.add(pair_key)
            v_imp = norm(sub(a.velocity_mps, b.velocity_mps))
            ev = {"kind": "swept_collision", "epoch_ns": int(hit_ns), "ships": [sid_a, sid_b], "impact_speed_mps": v_imp}
            out_events.append(ev)
            for n in (a, b):
                n.events.append(ev)
                dmg = min(1.0, 0.35 + v_imp / 40.0)
                n.engineering.hull_integrity = max(0.0, n.engineering.hull_integrity - dmg)
                if n.engineering.hull_integrity <= 0.0:
                    n.engineering.destroyed = True
                    n.engineering.destroy_reason = "swept_collision"
                    n.fidelity = "DESTROYED"
                    n.thrust_controller = None
                    if self.on_ship_destroyed is not None:
                        self.on_ship_destroyed(n.ship_id, int(hit_ns), n.engineering.destroy_reason)
        else:
            self._active_encounters.add(pair_key)
            ev = {"kind": "hostile_encounter_engaged", "epoch_ns": int(hit_ns), "ships": [sid_a, sid_b]}
            out_events.append(ev)
            for n in (a, b):
                n.events.append(ev)
                n.engineering.hull_integrity = max(0.0, n.engineering.hull_integrity - 0.25)
                if n.engineering.hull_integrity <= 0.0:
                    n.engineering.destroyed = True
                    n.engineering.destroy_reason = "offline_hostile_destruction"
                    n.fidelity = "DESTROYED"
                    n.thrust_controller = None
                    if self.on_ship_destroyed is not None:
                        self.on_ship_destroyed(n.ship_id, int(hit_ns), n.engineering.destroy_reason)
        return out_events

    def sweep_powered_pairs(
        self,
        start_positions: dict[str, tuple[float, float, float]],
        start_velocities: dict[str, tuple[float, float, float]],
        t0_ns: int,
        t1_ns: int,
        powered_ids: set[str],
        *,
        start_bodies: dict[str, str] | None = None,
    ) -> list[tuple[int, str, str, str]]:
        """Broad-phase radial-interval sweep + chord collision/encounter check for burning ships."""
        dt_s = (int(t1_ns) - int(t0_ns)) / float(NS_PER_SECOND)
        if dt_s <= 1e-9 or not powered_ids:
            return []

        # Fast path when few ships burned: scan only matching-body nodes overlapping powered radial envelopes
        powered_valid = [
            sid for sid in sorted(powered_ids)
            if sid in start_positions and (sid in self.nodes) and self.nodes[sid].fidelity not in ("DESTROYED", "DOCKED")
        ]
        if not powered_valid:
            return []
        powered_bodies: set[str] = set()
        reparented_any = False
        for sid in powered_valid:
            na = self.nodes[sid]
            b0 = start_bodies.get(sid, na.primary_body_id) if start_bodies is not None else na.primary_body_id
            powered_bodies.add(b0)
            powered_bodies.add(na.primary_body_id)
            if b0 != na.primary_body_id:
                reparented_any = True

        # Partition by body and build O(N log N) radial-interval index [r_min, r_max] over start_positions!
        by_body_items: dict[str, list[tuple[float, float, str, bool]]] = {}
        reparented_sids: set[str] = set()
        for sid, p0 in start_positions.items():
            n = self.nodes.get(sid)
            if n is None or n.fidelity in ("DESTROYED", "DOCKED"):
                continue
            b0 = start_bodies.get(sid, n.primary_body_id) if start_bodies is not None else n.primary_body_id
            b1 = n.primary_body_id
            if not reparented_any and b0 not in powered_bodies and b1 not in powered_bodies:
                continue
            if b0 != b1:
                reparented_sids.add(sid)
                by_body_items.setdefault(b0, []).append((0.0, math.inf, sid, sid in powered_ids))
                by_body_items.setdefault(b1, []).append((0.0, math.inf, sid, sid in powered_ids))
            else:
                p1 = n.position_m
                r0_m = norm(p0)
                r1_m = norm(p1)
                chord = norm(sub(p1, p0))
                pad = max(n.collision_radius_m, n.encounter_radius_m) + 0.15 * chord + 10_000.0
                by_body_items.setdefault(b1, []).append((max(0.0, min(r0_m, r1_m) - pad), max(r0_m, r1_m) + pad, sid, sid in powered_ids))

        body_pos_t0: dict[str, tuple[float, float, float]] = {}
        body_pos_t1: dict[str, tuple[float, float, float]] = {}

        def _bpos(bid: str, epoch_ns: int, cache: dict[str, tuple[float, float, float]]) -> tuple[float, float, float]:
            p = cache.get(bid)
            if p is None:
                p = self.catalogue.body_state_sol(bid, epoch_ns).position_m
                cache[bid] = p
            return p

        hits: list[tuple[int, str, str, str]] = []
        seen_pairs: set[tuple[str, str]] = set()
        for _bid, items in by_body_items.items():
            if len(items) < 2 or not any(it[3] for it in items):
                continue
            items.sort(key=lambda it: (it[0], it[2]))
            for i in range(len(items)):
                _mn_a, mx_a, sid_a, pwr_a = items[i]
                for j in range(i + 1, len(items)):
                    mn_b, _mx_b, sid_b, pwr_b = items[j]
                    if mn_b > mx_a:
                        break
                    if not (pwr_a or pwr_b) or sid_a == sid_b:
                        continue
                    pair_key = (min(sid_a, sid_b), max(sid_a, sid_b))
                    if pair_key in seen_pairs:
                        continue
                    seen_pairs.add(pair_key)
                    sa, sb = pair_key
                    na, nb = self.nodes[sa], self.nodes[sb]
                    ba0 = start_bodies.get(sa, na.primary_body_id) if start_bodies is not None else na.primary_body_id
                    bb0 = start_bodies.get(sb, nb.primary_body_id) if start_bodies is not None else nb.primary_body_id
                    ba1 = na.primary_body_id
                    bb1 = nb.primary_body_id
                    if ba0 == bb0 == ba1 == bb1:
                        r0 = sub(start_positions[sa], start_positions[sb])
                        r1 = sub(na.position_m, nb.position_m)
                    else:
                        # Reparenting crossed a Hill boundary mid-burn: evaluate endpoints strictly in common SOL_ICRF!
                        sa_r0 = add(_bpos(ba0, int(t0_ns), body_pos_t0), start_positions[sa])
                        sb_r0 = add(_bpos(bb0, int(t0_ns), body_pos_t0), start_positions[sb])
                        sa_r1 = add(_bpos(ba1, int(t1_ns), body_pos_t1), na.position_m)
                        sb_r1 = add(_bpos(bb1, int(t1_ns), body_pos_t1), nb.position_m)
                        r0 = sub(sa_r0, sb_r0)
                        r1 = sub(sa_r1, sb_r1)
                    seg = sub(r1, r0)
                    seg_sq = dot(seg, seg)
                    u = max(0.0, min(1.0, -dot(r0, seg) / seg_sq)) if seg_sq > 1e-12 else 0.0
                    d_min = norm(add(r0, scale(seg, u)))
                    hostile = (nb.faction in na.hostile_to) or (na.faction in nb.hostile_to)
                    thresh_col = na.collision_radius_m + nb.collision_radius_m
                    thresh_enc = max(na.encounter_radius_m, nb.encounter_radius_m) if hostile else thresh_col
                    if d_min <= thresh_col and pair_key not in self._active_collisions:
                        hit_ns = int(t0_ns) + int(round(u * dt_s * NS_PER_SECOND))
                        hits.append((hit_ns, "collision", sa, sb))
                    elif hostile and d_min <= thresh_enc and pair_key not in self._active_encounters:
                        hit_ns = int(t0_ns) + int(round(u * dt_s * NS_PER_SECOND))
                        hits.append((hit_ns, "hostile_encounter", sa, sb))
        hits.sort(key=lambda h: (h[0], h[2], h[3]))
        return hits

    def _max_coast_step_s(self, node: HybridShipNode) -> float:
        v_cur = max(1.0, norm(node.velocity_mps))
        root_star = self.catalogue.root_body_id
        if node.primary_body_id == root_star:
            pos_map = self.catalogue.body_positions_sol(node.epoch_ns)
            rx, ry, rz = node.position_m
            min_clear_s = 5.0 * 86_400.0
            for bid, b in self.catalogue.bodies.items():
                if b.parent_id != root_star:
                    continue
                bx, by, bz = pos_map[bid]
                d = math.hypot(rx - bx, ry - by, rz - bz)
                r_nav_b = effective_navigation_radius_m(self.catalogue, bid)
                t_b = 0.30 * max(0.0, d - r_nav_b) / v_cur
                if t_b < min_clear_s:
                    min_clear_s = t_b
            return max(21_600.0, min(5.0 * 86_400.0, min_clear_s))
        r_nav = effective_navigation_radius_m(self.catalogue, node.primary_body_id)
        return min(21_600.0, max(120.0, 0.20 * r_nav / v_cur))

    def _advance_single_node(
        self,
        node: HybridShipNode,
        target_epoch_ns: int,
        *,
        force_numeric: bool = False,
    ) -> dict[str, Any]:
        """Advance a single ship node to `target_epoch_ns` under its qualified fidelity mode."""
        t0_ns = node.epoch_ns
        if target_epoch_ns <= t0_ns or node.fidelity == "DESTROYED":
            return {"mode": node.fidelity, "dt_s": 0.0, "events": []}
        dt_s = (int(target_epoch_ns) - int(t0_ns)) / float(NS_PER_SECOND)

        if node.fidelity == "DOCKED":
            node.last_delivered_thrust_n = 0.0
            self._sync_docked_pose(node, target_epoch_ns)
            eng_out = advance_engineering_interval(node.engineering, dt_s, external_heat_w=node.external_heat_w)
            self._apply_eng_events(node, target_epoch_ns, eng_out.events)
            return {"mode": "DOCKED", "dt_s": dt_s, "events": eng_out.events}

        if node.station_keeping_station_id and node.thrust_controller is None:
            st = self.catalogue.stations.get(node.station_keeping_station_id)
            if st is not None and st.parent_body_id == node.primary_body_id:
                sv = self.catalogue.station_state_bci(st.station_id, target_epoch_ns)
                ang = float(node.station_keeping_offset_rad)
                if abs(ang) > 1e-9:
                    ca, sa = math.cos(ang), math.sin(ang)
                    px, py, pz = sv.position_m
                    vx, vy, vz = sv.velocity_mps
                    node.position_m = (px * ca - py * sa, px * sa + py * ca, pz)
                    node.velocity_mps = (vx * ca - vy * sa, vx * sa + vy * ca, vz)
                else:
                    node.position_m = sv.position_m
                    node.velocity_mps = sv.velocity_mps
                node.epoch_ns = int(target_epoch_ns)
                node.fidelity = "COAST_ANALYTIC"
                node.last_delivered_thrust_n = 0.0
                eng_out = advance_engineering_interval(node.engineering, dt_s, external_heat_w=node.external_heat_w)
                self._apply_eng_events(node, target_epoch_ns, eng_out.events)
                return {"mode": "COAST_ANALYTIC", "dt_s": dt_s, "events": eng_out.events}

        # Check primary body & Hill-sphere reparenting across sub-intervals on long coasts
        rep_pre_events: list[dict[str, Any]] = []
        if node.fidelity in ("COAST_ANALYTIC", "COAST_NUMERIC", "ACTIVE") and node.thrust_controller is None:
            rep_pre = self.maybe_reparent_node(node)
            if rep_pre is not None:
                rep_pre_events.append(rep_pre)
            max_coast_dt = self._max_coast_step_s(node)
            if dt_s > max_coast_dt + 1.0:
                events_accum: list[dict[str, Any]] = list(rep_pre_events)
                rem_ns = int(target_epoch_ns)
                while node.epoch_ns < rem_ns and node.fidelity not in ("DESTROYED", "DOCKED"):
                    step_s = self._max_coast_step_s(node)
                    step_ns = min(rem_ns, node.epoch_ns + max(1, int(round(step_s * NS_PER_SECOND))))
                    sub_res = self._advance_single_node(node, step_ns, force_numeric=force_numeric)
                    events_accum.extend(sub_res.get("events", []))
                return {"mode": node.fidelity, "dt_s": dt_s, "events": events_accum}

        # Check primary body surface grazing/impact before long coast
        impact_t = self._check_surface_grazing(node, dt_s) if node.thrust_controller is None else None
        if impact_t is not None and impact_t <= dt_s:
            impact_ns = t0_ns + int(round(impact_t * NS_PER_SECOND))
            if impact_t > 1e-6:
                self._advance_coast_kinematics(node, impact_t, force_numeric=force_numeric)
                advance_engineering_interval(node.engineering, impact_t, external_heat_w=node.external_heat_w)
            node.epoch_ns = impact_ns
            node.fidelity = "DESTROYED"
            node.last_delivered_thrust_n = 0.0
            node.engineering.hull_integrity = 0.0
            node.engineering.destroyed = True
            node.engineering.destroy_reason = f"surface_impact:{node.primary_body_id}"
            ev = {"kind": "surface_impact", "epoch_ns": impact_ns, "body_id": node.primary_body_id}
            node.events.append(ev)
            self.record_promotion_reason("surface_impact")
            if self.on_ship_destroyed is not None:
                self.on_ship_destroyed(node.ship_id, impact_ns, node.engineering.destroy_reason)
            return {"mode": "DESTROYED", "dt_s": impact_t, "events": [ev]}

        # POWERED or ACTIVE with thrust controller -> coupled finite-burn RK5(4) + engineering!
        if node.thrust_controller is not None:
            return self._advance_powered(node, target_epoch_ns)

        # Coasting: select COAST_ANALYTIC vs COAST_NUMERIC via conservative perturbation budget
        if not force_numeric and node.fidelity in ("COAST_ANALYTIC", "COAST_NUMERIC", "ACTIVE"):
            ok_ana, err_est = self.qualify_analytic_coast(node, dt_s)
            if ok_ana:
                node.fidelity = "COAST_ANALYTIC"
                node.cumulative_analytic_err_m += err_est
                self._advance_coast_kinematics(node, dt_s, force_numeric=False)
            else:
                if node.fidelity != "COAST_NUMERIC":
                    self.record_promotion_reason("coast_error_or_numeric")
                node.fidelity = "COAST_NUMERIC"
                node.cumulative_analytic_err_m = 0.0
                self._advance_coast_kinematics(node, dt_s, force_numeric=True)
        else:
            if node.fidelity != "COAST_NUMERIC":
                self.record_promotion_reason("coast_error_or_numeric")
            node.fidelity = "COAST_NUMERIC"
            node.cumulative_analytic_err_m = 0.0
            self._advance_coast_kinematics(node, dt_s, force_numeric=True)

        node.epoch_ns = int(target_epoch_ns)
        node.last_delivered_thrust_n = 0.0
        eng_out = advance_engineering_interval(node.engineering, dt_s, external_heat_w=node.external_heat_w)
        self._apply_eng_events(node, target_epoch_ns, eng_out.events)
        rep_post = self.maybe_reparent_node(node)
        evs_out = list(rep_pre_events) + list(eng_out.events)
        if rep_post is not None:
            evs_out.append(rep_post)
        return {"mode": node.fidelity, "dt_s": dt_s, "events": evs_out}

    def _advance_coast_kinematics(self, node: HybridShipNode, dt_s: float, *, force_numeric: bool) -> None:
        body = self.catalogue.bodies[node.primary_body_id]
        if not force_numeric:
            res = propagate_universal(node.position_m, node.velocity_mps, dt_s, body.gm_m3_s2)
            if res.ok and check_non_relativistic(norm(res.v)):
                node.position_m = res.r
                node.velocity_mps = res.v
                return
        # Fallback or explicit COAST_NUMERIC under full smooth multi-body gravity!
        t0_ns = node.epoch_ns
        rk = propagate_numeric_adaptive(
            node.position_m,
            node.velocity_mps,
            0.0,
            dt_s,
            lambda t, r, _v: multi_body_accel_bci(r, node.primary_body_id, t0_ns + int(round(t * NS_PER_SECOND)), self.catalogue),
            rtol=1e-10,
            atol_pos=1e-5,
            atol_vel=1e-8,
        )
        if not rk.ok or not check_non_relativistic(norm(rk.v)):
            raise RuntimeError(f"numeric_coast_failed:{node.ship_id}:{rk.reason}")
        node.position_m = rk.r
        node.velocity_mps = rk.v

    def _advance_powered(self, node: HybridShipNode, target_epoch_ns: int) -> dict[str, Any]:
        """Advance coupled finite-thrust burn over [t0, target] using sub-interval RK5(4) + exact mass & thermal debit."""
        if node.fidelity != "POWERED":
            self.record_promotion_reason("burn_start")
        node.fidelity = "POWERED"
        node.cumulative_analytic_err_m = 0.0
        t_cur_ns = node.epoch_ns
        total_imp = 0.0
        total_fuel = 0.0
        all_events: list[dict[str, Any]] = []

        # Adaptive chunk sizing: keep 10 s near low/close body orbits, scale smoothly in deep space / electric spirals
        while t_cur_ns < target_epoch_ns and not node.engineering.destroyed:
            self.maybe_reparent_node(node)
            body_cur = self.catalogue.bodies[node.primary_body_id]
            r_cur_m = max(body_cur.radius_m, norm(node.position_m))
            t_orb_s = 2.0 * math.pi * math.sqrt((r_cur_m ** 3) / max(1.0, body_cur.gm_m3_s2))
            if node.primary_body_id == self.catalogue.root_body_id or r_cur_m >= 8.0 * body_cur.radius_m:
                chunk_s = max(15.0, min(7200.0, 0.03 * t_orb_s))
            elif node.profile.family == "ELECTRIC":
                chunk_s = max(20.0, min(600.0, t_orb_s / 18.0))
            else:
                chunk_s = max(15.0, min(180.0, max(20.0, t_orb_s / 24.0)))
            t_next_ns = min(target_epoch_ns, t_cur_ns + int(round(chunk_s * NS_PER_SECOND)))
            dt_s = (t_next_ns - t_cur_ns) / float(NS_PER_SECOND)
            if dt_s <= 0.0:
                break
            req_f, thrust_dir = node.thrust_controller(
                (t_cur_ns - node.epoch_ns) / float(NS_PER_SECOND),
                node.position_m,
                node.velocity_mps,
                node.engineering,
            ) if node.thrust_controller else (0.0, (1.0, 0.0, 0.0))
            u_dir = normalize(thrust_dir, fallback=(1.0, 0.0, 0.0))

            m0 = node.engineering.total_mass_kg
            eng_out = advance_engineering_interval(
                node.engineering,
                dt_s,
                requested_thrust_n=req_f,
                profile=node.profile,
                external_heat_w=node.external_heat_w,
            )
            f_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
            node.last_delivered_thrust_n = float(f_eff)
            mdot = eng_out.consumed_main_fuel_kg / max(1e-12, dt_s)

            def _powered_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_cur_ns + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_eff <= 0.0:
                    return ag
                m_t = max(1.0, m0 - mdot * t)
                return add(ag, scale(u_dir, f_eff / m_t))

            if dt_s <= 0.1 or (dt_s <= 2.0 and node.primary_body_id == self.catalogue.root_body_id):
                # Symplectic Velocity-Verlet for live 60 Hz or short <=2s heliocentric steps (O(dt^3) < 1e-10 m in Sol)
                a0 = _powered_acc(0.0, node.position_m, node.velocity_mps)
                r1 = add(add(node.position_m, scale(node.velocity_mps, dt_s)), scale(a0, 0.5 * dt_s * dt_s))
                a1 = _powered_acc(dt_s, r1, node.velocity_mps)
                v1 = add(node.velocity_mps, scale(add(a0, a1), 0.5 * dt_s))
                if not check_non_relativistic(norm(v1)):
                    raise RuntimeError(f"powered_prop_failed:{node.ship_id}:relativistic")
                node.position_m = r1
                node.velocity_mps = v1
            else:
                rk = propagate_numeric_adaptive(
                    node.position_m,
                    node.velocity_mps,
                    0.0,
                    dt_s,
                    _powered_acc,
                    rtol=1e-10,
                    atol_pos=1e-5,
                    atol_vel=1e-8,
                )
                if not rk.ok or not check_non_relativistic(norm(rk.v)):
                    raise RuntimeError(f"powered_prop_failed:{node.ship_id}:{rk.reason}")
                node.position_m = rk.r
                node.velocity_mps = rk.v
            t_cur_ns = t_next_ns
            node.epoch_ns = t_cur_ns
            total_imp += eng_out.delivered_impulse_n_s
            total_fuel += eng_out.consumed_main_fuel_kg
            self._apply_eng_events(node, t_cur_ns, eng_out.events)
            all_events.extend(eng_out.events)

        return {
            "mode": node.fidelity,
            "delivered_impulse_n_s": total_imp,
            "consumed_main_fuel_kg": total_fuel,
            "events": all_events,
        }

    def _apply_eng_events(self, node: HybridShipNode, epoch_ns: int, evs: list[dict[str, Any]]) -> None:
        for e in evs:
            rec = {"epoch_ns": int(epoch_ns), **e}
            node.events.append(rec)
        if node.engineering.destroyed:
            was_dead = (node.fidelity == "DESTROYED")
            node.fidelity = "DESTROYED"
            if not was_dead and self.on_ship_destroyed is not None:
                self.on_ship_destroyed(node.ship_id, int(epoch_ns), str(node.engineering.destroy_reason or "engineering_destroyed"))

    def advance_all(self, target_epoch_ns: int, *, force_numeric: bool = False) -> dict[str, Any]:
        """Advance all registered ships to `target_epoch_ns` with swept encounter/collision splitting!"""
        all_events: list[dict[str, Any]] = []
        processed_pairs: set[tuple[str, str]] = set()
        # Check for swept pairwise collisions or hostile encounters and split at earliest root
        for _guard in range(16):
            hits = self._detect_swept_pair_encounters(target_epoch_ns, ignore_pairs=processed_pairs)
            if not hits:
                break
            t_hit_s, kind, sid_a, sid_b = hits[0]
            processed_pairs.add((min(sid_a, sid_b), max(sid_a, sid_b)))
            a = self.nodes[sid_a]
            b = self.nodes[sid_b]
            hit_ns = max(a.epoch_ns, b.epoch_ns) + int(round(t_hit_s * NS_PER_SECOND))
            if hit_ns > target_epoch_ns:
                break
            # Materialize coupled pair to exact encounter epoch!
            self._advance_single_node(a, hit_ns, force_numeric=force_numeric)
            self._advance_single_node(b, hit_ns, force_numeric=force_numeric)
            if a.fidelity != "DESTROYED":
                a.fidelity = "ACTIVE"
                self.record_promotion_reason(kind)
            if b.fidelity != "DESTROYED":
                b.fidelity = "ACTIVE"
                self.record_promotion_reason(kind)
            all_events.extend(self.apply_pair_event(sid_a, sid_b, kind, hit_ns))
            if hit_ns >= target_epoch_ns:
                break

        # Advance every node cleanly to target_epoch_ns
        for sid in sorted(self.nodes.keys()):
            res = self._advance_single_node(self.nodes[sid], target_epoch_ns, force_numeric=force_numeric)
            all_events.extend(res.get("events", []))
        return {"target_epoch_ns": int(target_epoch_ns), "events": all_events}
