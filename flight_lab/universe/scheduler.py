"""Hybrid 6-mode propagator, swept encounter/collision root bracketing & offline vulnerability (PU-05)."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Callable

from ..motion import ZERO, add, dot, norm, normalize, scale, sub
from .astrodynamics import (
    multi_body_accel_bci,
    propagate_numeric_adaptive,
    propagate_universal,
    third_body_perturbation_bci,
)
from .clock import NS_PER_SECOND
from .engineering import ShipEngineeringState, advance_engineering_interval
from .ephemeris import CelestialCatalogue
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
    cumulative_analytic_err_m: float = 0.0
    # Optional thrust callback: (t_s_rel, r_bci, v_bci, eng) -> (thrust_n, unit_dir_bci)
    thrust_controller: Callable[[float, tuple[float, float, float], tuple[float, float, float], ShipEngineeringState], tuple[float, tuple[float, float, float]]] | None = None
    external_heat_w: float = 0.0
    events: list[dict[str, Any]] = field(default_factory=list)

    @property
    def frame_id(self) -> str:
        if self.fidelity == "DOCKED" and self.docked_station_id and self.docked_berth_id:
            return f"PORT:{self.docked_station_id}:{self.docked_berth_id}"
        return f"BCI:{self.primary_body_id}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "ship_id": self.ship_id,
            "primary_body_id": self.primary_body_id,
            "frame_id": self.frame_id,
            "epoch_ns": str(self.epoch_ns),
            "position_m": list(self.position_m),
            "velocity_mps": list(self.velocity_mps),
            "q_wxyz": list(self.q_wxyz),
            "omega_rad_s": list(self.omega_rad_s),
            "fidelity": self.fidelity,
            "profile_id": self.profile.profile_id,
            "docked_station_id": self.docked_station_id,
            "docked_berth_id": self.docked_berth_id,
            "engineering": self.engineering.to_dict(),
        }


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

    def dock_ship(self, ship_id: str, station_id: str, berth_id: str, epoch_ns: int) -> dict[str, Any]:
        node = self.nodes[ship_id]
        if node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        ps = self.catalogue.port_state_bci(station_id, berth_id, epoch_ns)
        st = self.catalogue.stations[station_id]
        port = next((p for p in st.ports if p.berth_id == berth_id), None)
        if port is None:
            return {"ok": False, "reason": "unknown_berth"}
        dist = norm(sub(node.position_m, ps.position_m))
        vrel = norm(sub(node.velocity_mps, ps.velocity_mps))
        if dist > port.capture_radius_m:
            return {"ok": False, "reason": "outside_capture_radius", "distance_m": dist}
        if vrel > port.max_rel_speed_mps:
            return {"ok": False, "reason": "approach_speed_too_high", "rel_speed_mps": vrel}
        node.fidelity = "DOCKED"
        node.docked_station_id = station_id
        node.docked_berth_id = berth_id
        node.thrust_controller = None
        self._sync_docked_pose(node, epoch_ns)
        ev = {"kind": "docked_latched", "epoch_ns": int(epoch_ns), "station_id": station_id, "berth_id": berth_id}
        node.events.append(ev)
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
        ev = {"kind": "undocked", "epoch_ns": int(epoch_ns), "station_id": st_id, "berth_id": b_id}
        node.events.append(ev)
        return {"ok": True, **ev}

    def qualify_analytic_coast(self, node: HybridShipNode, dt_s: float) -> tuple[bool, float]:
        """Conservative third-body error bound 0.5 * a_pert * dt^2 vs cumulative analytic budget."""
        if node.thrust_controller is not None or node.fidelity in ("ACTIVE", "POWERED", "DOCKED", "DESTROYED"):
            return False, math.inf
        a_pert = norm(third_body_perturbation_bci(node.position_m, node.primary_body_id, node.epoch_ns, self.catalogue))
        err_est = 0.5 * a_pert * (dt_s * dt_s)
        return (node.cumulative_analytic_err_m + err_est) <= self.analytic_pos_budget_m, err_est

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

    def _detect_swept_pair_encounters(
        self,
        target_epoch_ns: int,
        *,
        ignore_pairs: set[tuple[str, str]] | None = None,
    ) -> list[tuple[float, str, str, str]]:
        """Broad-phase + curved-orbit swept encounter/collision check across active non-destroyed ships."""
        ships = [n for n in self.nodes.values() if n.fidelity not in ("DESTROYED", "DOCKED")]
        if len(ships) < 2:
            return []
        hits: list[tuple[float, str, str, str]] = []
        for i in range(len(ships)):
            a = ships[i]
            for j in range(i + 1, len(ships)):
                b = ships[j]
                if a.primary_body_id != b.primary_body_id:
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
                # Quick coarse orbital distance bound using states synchronized to t0_ns
                pa0 = propagate_universal(a.position_m, a.velocity_mps, off_a, self.catalogue.bodies[a.primary_body_id].gm_m3_s2) if abs(off_a) > 1e-9 else None
                pb0 = propagate_universal(b.position_m, b.velocity_mps, off_b, self.catalogue.bodies[b.primary_body_id].gm_m3_s2) if abs(off_b) > 1e-9 else None
                ra0, va0 = (pa0.r, pa0.v) if (pa0 and pa0.ok) else (a.position_m, a.velocity_mps)
                rb0, vb0 = (pb0.r, pb0.v) if (pb0 and pb0.ok) else (b.position_m, b.velocity_mps)
                d0 = norm(sub(ra0, rb0))
                vrel0 = norm(sub(va0, vb0))
                if d0 > thresh_enc + (vrel0 + 10.0) * dt_s + 50_000.0 and dt_s < 3600.0:
                    continue
                mu = self.catalogue.bodies[a.primary_body_id].gm_m3_s2
                n_samp = max(12, min(96, int(dt_s / 20.0) + 8))
                prev_t = 0.0
                r_rel0 = sub(ra0, rb0)
                for k in range(1, n_samp + 1):
                    tk = dt_s * (k / n_samp)
                    pa = propagate_universal(a.position_m, a.velocity_mps, off_a + tk, mu)
                    pb = propagate_universal(b.position_m, b.velocity_mps, off_b + tk, mu)
                    if not (pa.ok and pb.ok):
                        continue
                    r_rel1 = sub(pa.r, pb.r)
                    dk = norm(r_rel1)
                    # Check both direct sample hit AND linear chord minimum between samples (catches grazing!)
                    seg = sub(r_rel1, r_rel0)
                    seg_sq = dot(seg, seg)
                    u = max(0.0, min(1.0, -dot(r_rel0, seg) / seg_sq)) if seg_sq > 1e-12 else 0.0
                    d_chord = norm(add(r_rel0, scale(seg, u)))
                    if min(dk, d_chord) <= thresh_enc:
                        t_hit = prev_t + u * (tk - prev_t)
                        kind = "collision" if min(dk, d_chord) <= thresh_col else "hostile_encounter"
                        hits.append((t_hit, kind, a.ship_id, b.ship_id))
                        break
                    prev_t, r_rel0 = tk, r_rel1
        hits.sort(key=lambda h: h[0])
        return hits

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
            self._sync_docked_pose(node, target_epoch_ns)
            eng_out = advance_engineering_interval(node.engineering, dt_s, external_heat_w=node.external_heat_w)
            self._apply_eng_events(node, target_epoch_ns, eng_out.events)
            return {"mode": "DOCKED", "dt_s": dt_s, "events": eng_out.events}

        # Check primary body surface grazing/impact before long coast
        impact_t = self._check_surface_grazing(node, dt_s) if node.thrust_controller is None else None
        if impact_t is not None and impact_t <= dt_s:
            impact_ns = t0_ns + int(round(impact_t * NS_PER_SECOND))
            if impact_t > 1e-6:
                self._advance_coast_kinematics(node, impact_t, force_numeric=force_numeric)
                advance_engineering_interval(node.engineering, impact_t, external_heat_w=node.external_heat_w)
            node.epoch_ns = impact_ns
            node.fidelity = "DESTROYED"
            node.engineering.hull_integrity = 0.0
            node.engineering.destroyed = True
            node.engineering.destroy_reason = f"surface_impact:{node.primary_body_id}"
            ev = {"kind": "surface_impact", "epoch_ns": impact_ns, "body_id": node.primary_body_id}
            node.events.append(ev)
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
                node.fidelity = "COAST_NUMERIC"
                node.cumulative_analytic_err_m = 0.0
                self._advance_coast_kinematics(node, dt_s, force_numeric=True)
        else:
            node.fidelity = "COAST_NUMERIC"
            node.cumulative_analytic_err_m = 0.0
            self._advance_coast_kinematics(node, dt_s, force_numeric=True)

        node.epoch_ns = int(target_epoch_ns)
        eng_out = advance_engineering_interval(node.engineering, dt_s, external_heat_w=node.external_heat_w)
        self._apply_eng_events(node, target_epoch_ns, eng_out.events)
        return {"mode": node.fidelity, "dt_s": dt_s, "events": eng_out.events}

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
        node.fidelity = "POWERED"
        node.cumulative_analytic_err_m = 0.0
        t_cur_ns = node.epoch_ns
        total_imp = 0.0
        total_fuel = 0.0
        all_events: list[dict[str, Any]] = []

        # Sub-intervals of <= 10 s keep continuous mass depletion m(t) accurate to < 1e-4 while fast!
        max_chunk_ns = 10 * NS_PER_SECOND
        while t_cur_ns < target_epoch_ns and not node.engineering.destroyed:
            t_next_ns = min(target_epoch_ns, t_cur_ns + max_chunk_ns)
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
            mdot = eng_out.consumed_main_fuel_kg / max(1e-12, dt_s)

            def _powered_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_cur_ns + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_eff <= 0.0:
                    return ag
                m_t = max(1.0, m0 - mdot * t)
                return add(ag, scale(u_dir, f_eff / m_t))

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
            node.fidelity = "DESTROYED"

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
            a.fidelity = "ACTIVE"
            b.fidelity = "ACTIVE"
            if kind == "collision":
                v_imp = norm(sub(a.velocity_mps, b.velocity_mps))
                ev = {"kind": "swept_collision", "epoch_ns": hit_ns, "ships": [sid_a, sid_b], "impact_speed_mps": v_imp}
                all_events.append(ev)
                for n in (a, b):
                    n.events.append(ev)
                    dmg = min(1.0, 0.35 + v_imp / 40.0)
                    n.engineering.hull_integrity = max(0.0, n.engineering.hull_integrity - dmg)
                    if n.engineering.hull_integrity <= 0.0:
                        n.engineering.destroyed = True
                        n.engineering.destroy_reason = "swept_collision"
                        n.fidelity = "DESTROYED"
            else:
                ev = {"kind": "hostile_encounter_engaged", "epoch_ns": hit_ns, "ships": [sid_a, sid_b]}
                all_events.append(ev)
                for n in (a, b):
                    n.events.append(ev)
                    # Unattended victim takes real hull damage in hostile encounter (D03!)
                    n.engineering.hull_integrity = max(0.0, n.engineering.hull_integrity - 0.25)
                    if n.engineering.hull_integrity <= 0.0:
                        n.engineering.destroyed = True
                        n.engineering.destroy_reason = "offline_hostile_destruction"
                        n.fidelity = "DESTROYED"
            if hit_ns >= target_epoch_ns:
                break

        # Advance every node cleanly to target_epoch_ns
        for sid in sorted(self.nodes.keys()):
            res = self._advance_single_node(self.nodes[sid], target_epoch_ns, force_numeric=force_numeric)
            all_events.extend(res.get("events", []))
        return {"target_epoch_ns": int(target_epoch_ns), "events": all_events}
