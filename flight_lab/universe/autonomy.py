"""Durable FlightPlan FSM, bounded offline autonomy executor, crash-safe accounting & absence summary (PU-06)."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import json
import math
import time
from typing import Any, Callable
import zlib

from ..motion import ZERO, add, angle_between_vectors, clamp, cross, dot, norm, normalize, quat_angle, rotate, scale, sub
from .astrodynamics import (
    compute_hill_radius_m,
    effective_navigation_radius_m,
    light_delay_seconds,
    multi_body_accel_bci,
    orbital_elements,
    propagate_numeric_adaptive,
    propagate_universal,
    solve_lambert_multi_rev,
)
from .clock import NS_PER_SECOND
from .crew_envelope import (
    AUTONOMY_SLEW_RATE_RAD_S,
    CREW_ENVELOPE_BANDS,
    DEFAULT_CREW_G_BAND,
    G0_MPS2,
    normalize_crew_g_band,
    resolve_crew_g_cap,
    slew_gate_deg_for_band,
)
from .engineering import advance_engineering_interval
from .ephemeris import CelestialCatalogue
from .frames import SOL_ICRF, StateVector, q_from_basis, q_norm
from .planner import ManoeuvreStage, PlanCandidate, plan_station_transfer, solve_lambert_universal
from .propulsion import check_non_relativistic, propellant_required_kg
from .scheduler import HybridPropagationScheduler, HybridShipNode
from .storage import UniverseStore

ACTIVE_PLAN_STATUSES = frozenset({"APPROVED", "QUEUED", "EXECUTING", "HOLDING"})


def _direction_to_quat(
    fwd_bci: tuple[float, float, float],
    up_hint: tuple[float, float, float] = (0.0, 0.0, 1.0),
) -> tuple[float, float, float, float]:
    """Build unit body->BCI quaternion with +X aligned along fwd_bci."""
    fwd = normalize(fwd_bci, fallback=(1.0, 0.0, 0.0))
    hint_n = normalize(up_hint, fallback=(0.0, 0.0, 1.0))
    ref = hint_n if abs(dot(fwd, hint_n)) < 0.95 else (0.0, 1.0, 0.0)
    side = normalize(cross(ref, fwd), fallback=(0.0, 1.0, 0.0))
    up = normalize(cross(fwd, side), fallback=(0.0, 0.0, 1.0))
    return q_from_basis(fwd, side, up)


def _slerp_quat(
    q0: tuple[float, float, float, float],
    q1: tuple[float, float, float, float],
    frac: float,
) -> tuple[float, float, float, float]:
    """Shortest-arc spherical interpolation between unit quaternions q0 -> q1."""
    t = clamp(float(frac), 0.0, 1.0)
    a = q_norm(q0)
    b = q_norm(q1)
    d = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]
    if d < 0.0:
        b = (-b[0], -b[1], -b[2], -b[3])
        d = -d
    if d > 0.9995:
        return q_norm((
            a[0] + t * (b[0] - a[0]),
            a[1] + t * (b[1] - a[1]),
            a[2] + t * (b[2] - a[2]),
            a[3] + t * (b[3] - a[3]),
        ))
    theta0 = math.acos(clamp(d, -1.0, 1.0))
    sin0 = math.sin(theta0)
    w0 = math.sin((1.0 - t) * theta0) / sin0
    w1 = math.sin(t * theta0) / sin0
    return q_norm((
        w0 * a[0] + w1 * b[0],
        w0 * a[1] + w1 * b[1],
        w0 * a[2] + w1 * b[2],
        w0 * a[3] + w1 * b[3],
    ))


@dataclass
class PlanProgress:
    plan_id: str
    revision: int
    sequence: int = 0
    phase: str = "QUEUED"
    last_epoch_ns: int = 0
    started_ns: int | None = None
    stage_elapsed_s: float = 0.0
    delivered_impulse_n_s: float = 0.0
    consumed_propellant_kg: float = 0.0
    event_cursor: int = 0
    suspended_reason: str | None = None

    def to_dict(self, *, exact: bool = False) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "revision": int(self.revision),
            "sequence": int(self.sequence),
            "phase": self.phase,
            "last_epoch_ns": str(self.last_epoch_ns),
            "started_ns": str(self.started_ns) if self.started_ns is not None else None,
            "stage_elapsed_s": float(self.stage_elapsed_s) if exact else round(float(self.stage_elapsed_s), 6),
            "delivered_impulse_n_s": float(self.delivered_impulse_n_s) if exact else round(float(self.delivered_impulse_n_s), 6),
            "consumed_propellant_kg": float(self.consumed_propellant_kg) if exact else round(float(self.consumed_propellant_kg), 6),
            "event_cursor": int(self.event_cursor),
            "suspended_reason": self.suspended_reason,
        }


@dataclass
class ManagedFlightPlan:
    candidate: PlanCandidate
    revision: int = 1
    status: str = "PROPOSED"
    approved_by: str | None = None
    approved_ns: int | None = None
    authority_limits: dict[str, Any] = field(default_factory=dict)
    progress: PlanProgress = field(init=False)
    history: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.progress = PlanProgress(
            plan_id=self.candidate.plan_id,
            revision=self.revision,
            sequence=0,
            phase="PROPOSED",
            last_epoch_ns=self.candidate.depart_epoch_ns,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.candidate.summary_dict(),
            "revision": int(self.revision),
            "status": self.status,
            "approved_by": self.approved_by,
            "approved_ns": str(self.approved_ns) if self.approved_ns is not None else None,
            "authority_limits": dict(self.authority_limits),
            "progress": self.progress.to_dict(),
            "history": list(self.history[-32:]),
        }


class AutonomyController:
    """Authoritative bounded offline autonomy engine enforcing explicit approval, exact-once accounting & safe holds."""

    def __init__(
        self,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        *,
        store: UniverseStore | None = None,
        universe_id: str = "u-default",
        is_ship_online_fn: Callable[[str], bool] | None = None,
        comms_handler: Any | None = None,
    ) -> None:
        self.catalogue = catalogue
        self.scheduler = scheduler
        self.store = store
        self.universe_id = str(universe_id)
        self.is_ship_online_fn = is_ship_online_fn
        self.comms_handler = comms_handler
        self._online_ships: set[str] = set()
        self.plans: dict[str, ManagedFlightPlan] = {}
        self.standing_orders: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self._event_seq = 0
        self.on_state_mutated: Any | None = None
        self._persisted_manoeuvre_keys: set[tuple[str, int]] = set()
        self._dirty_plan_ids: set[str] = set()
        self._last_plan_flush_wall_s: float = time.monotonic()
        self._planner_latencies_ms: deque[float] = deque(maxlen=256)
        self._sol_broadphase_valid_until_ns: int = -1
        self._sol_broadphase_node_count: int = -1
        self._lazy_slots: dict[str, int] = {}
        self._lazy_slots_node_count: int = -1

    def planner_latency_stats(self) -> dict[str, Any]:
        lats = sorted(self._planner_latencies_ms)
        if not lats:
            return {"count": 0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
        n = len(lats)
        return {
            "count": n,
            "p50": lats[n // 2],
            "p95": lats[min(n - 1, int(0.95 * n))],
            "p99": lats[min(n - 1, int(0.99 * n))],
            "max": lats[-1],
        }

    def set_ship_online(self, ship_id: str, online: bool) -> None:
        sid = str(ship_id)
        if online:
            self._online_ships.add(sid)
        else:
            self._online_ships.discard(sid)

    def is_ship_online(self, ship_id: str) -> bool:
        sid = str(ship_id)
        if sid in self._online_ships:
            return True
        if self.is_ship_online_fn is not None:
            return bool(self.is_ship_online_fn(sid))
        return False

    def _hold_for_authority(
        self,
        mp: ManagedFlightPlan,
        node: HybridShipNode | None,
        ship_id: str,
        *,
        reason: str,
        event_kind: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if node is not None:
            node.thrust_controller = None
            node.last_delivered_thrust_n = 0.0
            if node.fidelity == "POWERED":
                node.fidelity = "ACTIVE"
            now_ns = int(node.epoch_ns)
        else:
            now_ns = int(mp.progress.last_epoch_ns)
        mp.status = "HOLDING"
        mp.progress.phase = "HOLDING"
        mp.progress.suspended_reason = str(reason)
        mp.progress.last_epoch_ns = now_ns
        ev = self._emit(ship_id, now_ns, event_kind, {"plan_id": mp.candidate.plan_id, **(payload or {})})
        mp.progress.event_cursor = ev["event_seq"]
        mp.history.append({"epoch_ns": str(now_ns), "event": event_kind, "reason": str(reason)})
        self._persist_plan(mp)
        self._notify_mutated(ship_id, persist=False)
        return ev

    def enforce_offline_permissions(self, ship_id: str | None = None) -> list[dict[str, Any]]:
        """Immediately hold active plans that forbid offline execution whenever their ship is offline."""
        held: list[dict[str, Any]] = []
        for mp in self.plans.values():
            sid = mp.candidate.ship_id
            if ship_id is not None and sid != str(ship_id):
                continue
            if mp.status not in ("APPROVED", "QUEUED", "EXECUTING"):
                continue
            if not bool(mp.authority_limits.get("allow_offline_execution", True)) and not self.is_ship_online(sid):
                node = self.scheduler.nodes.get(sid)
                held.append(self._hold_for_authority(
                    mp,
                    node,
                    sid,
                    reason="offline_execution_not_allowed",
                    event_kind="plan_held_offline_not_allowed",
                ))
        return held

    def _notify_mutated(self, ship_id: str | None = None, *, persist: bool = True) -> None:
        if self.on_state_mutated is not None:
            self.on_state_mutated(ship_id, persist=persist)

    def _emit(self, ship_id: str, epoch_ns: int, kind: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        self._event_seq += 1
        ev = {
            "event_seq": self._event_seq,
            "ship_id": str(ship_id),
            "epoch_ns": int(epoch_ns),
            "kind": str(kind),
            "payload": dict(payload or {}),
        }
        self.events.append(ev)
        if len(self.events) > 512:
            del self.events[:-512]
        return ev

    def ship_for_plan(self, plan_id: str) -> str | None:
        mp = self.plans.get(str(plan_id))
        return mp.candidate.ship_id if mp else None

    def trajectory_samples(self, plan_id: str) -> list[dict[str, Any]]:
        mp = self.plans.get(str(plan_id))
        return list(mp.candidate.trajectory_samples) if mp else []

    def get_standing_orders(self, ship_id: str) -> dict[str, Any]:
        return dict(self.standing_orders.get(str(ship_id), {
            "revision": 1,
            "min_fuel_reserve_kg": 30.0,
            "max_temp_k": 900.0,
            "crew_g_band": DEFAULT_CREW_G_BAND,
            "max_crew_g": 1.0,
            "abort_on_hostile": True,
            "auto_dock_authorized": True,
        }))

    def set_standing_orders(self, ship_id: str, principal_id: str, policy: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(policy, dict):
            return {"ok": False, "reason": "invalid_policy_object"}
        cur = self.get_standing_orders(ship_id)
        validated: dict[str, Any] = {}
        bounds = {
            "min_fuel_reserve_kg": (0.0, 5000.0),
            "max_temp_k": (300.0, 2000.0),
            "max_crew_g": (0.05, 2.5),
        }
        for k, (lo, hi) in bounds.items():
            if k in policy:
                raw = policy[k]
                if isinstance(raw, bool):
                    return {"ok": False, "reason": f"invalid_{k}"}
                try:
                    val = float(raw)
                except (TypeError, ValueError):
                    return {"ok": False, "reason": f"invalid_{k}"}
                if not math.isfinite(val) or val < lo or val > hi:
                    return {"ok": False, "reason": f"out_of_range_{k}"}
                validated[k] = val
        if "crew_g_band" in policy:
            nb = normalize_crew_g_band(policy["crew_g_band"])
            if nb is None:
                return {"ok": False, "reason": "invalid_crew_g_band"}
            validated["crew_g_band"] = nb
        for k in ("abort_on_hostile", "auto_dock_authorized"):
            if k in policy:
                if not isinstance(policy[k], bool):
                    return {"ok": False, "reason": f"invalid_{k}"}
                validated[k] = policy[k]
        updated = {
            **cur,
            **validated,
            "revision": int(cur.get("revision", 0)) + 1,
            "approved_by": str(principal_id),
        }
        self.standing_orders[str(ship_id)] = updated
        self._notify_mutated(str(ship_id), persist=True)
        return {"ok": True, "standing_orders": updated}

    def active_plan_for_ship(self, ship_id: str) -> ManagedFlightPlan | None:
        for mp in self.plans.values():
            if mp.candidate.ship_id == str(ship_id) and mp.status in ACTIVE_PLAN_STATUSES:
                return mp
        return None

    def _berth_occupancy_info(
        self,
        station_id: str,
        berth_id: str,
        ship_id: str,
        epoch_ns: int,
    ) -> dict[str, Any] | None:
        """Check whether `(station_id, berth_id)` is occupied, reserved, or targeted for DOCK by another ship."""
        st_s = str(station_id)
        b_s = str(berth_id)
        sid_s = str(ship_id)
        for other in sorted(self.scheduler.nodes.values(), key=lambda n: n.ship_id):
            if (
                other.ship_id != sid_s
                and other.fidelity == "DOCKED"
                and other.docked_station_id == st_s
                and other.docked_berth_id == b_s
            ):
                return {"kind": "docked", "ship_id": other.ship_id}
        if self.scheduler.berth_reserved_by_fn is not None:
            res_holder = self.scheduler.berth_reserved_by_fn(st_s, b_s, sid_s, int(epoch_ns))
            if res_holder is not None and str(res_holder) != sid_s:
                return {"kind": "reserved", "ship_id": str(res_holder)}
        for other_mp in self.plans.values():
            if (
                other_mp.candidate.ship_id != sid_s
                and other_mp.status in ACTIVE_PLAN_STATUSES
                and other_mp.candidate.arrival_mode == "DOCK"
                and other_mp.candidate.dest_station_id == st_s
                and other_mp.candidate.dest_berth_id == b_s
            ):
                return {
                    "kind": "inbound_plan",
                    "ship_id": other_mp.candidate.ship_id,
                    "plan_id": other_mp.candidate.plan_id,
                }
        return None

    def _station_berth_availability(
        self,
        station_id: str,
        ship_id: str,
        epoch_ns: int,
    ) -> tuple[list[str], dict[str, dict[str, Any]]]:
        """Return `(free_berth_ids, occupied_berths_map)` in port declaration order."""
        st = self.catalogue.stations.get(str(station_id))
        if st is None or not st.ports:
            return [], {}
        free: list[str] = []
        occupied: dict[str, dict[str, Any]] = {}
        for port in st.ports:
            occ = self._berth_occupancy_info(st.station_id, port.berth_id, ship_id, epoch_ns)
            if occ is None:
                free.append(port.berth_id)
            else:
                occupied[port.berth_id] = occ
        return free, occupied

    def propose_candidate(self, candidate: PlanCandidate) -> ManagedFlightPlan:
        mp = ManagedFlightPlan(candidate=candidate, status="PROPOSED")
        self.plans[candidate.plan_id] = mp
        self._persist_plan(mp)
        return mp

    def request_transfer_plans(
        self,
        *,
        ship_id: str,
        principal_id: str,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        dest_body_id = str(request.get("dest_body_id") or "").strip() or None
        raw_dest = request.get("dest_station_id")
        if raw_dest is None or not str(raw_dest).strip():
            dest_station: str | None = "ceres_high_depot" if dest_body_id is None else None
        else:
            dest_station = str(raw_dest).strip()
        raw_arr = request.get("arrival_mode")
        if raw_arr is not None:
            arr_mode = str(raw_arr).upper()
        elif dest_station is None and dest_body_id is not None:
            arr_mode = "ORBIT"
        else:
            arr_mode = "DOCK"
        raw_berth = str(request.get("dest_berth_id") or "").strip()
        raw_allow_occ = request.get("allow_occupied_berth", False)
        raw_strict_berth = request.get("strict_berth", False)
        if not isinstance(raw_allow_occ, bool):
            return {"ok": False, "reason": "invalid_allow_occupied_berth"}
        if not isinstance(raw_strict_berth, bool):
            return {"ok": False, "reason": "invalid_strict_berth"}
        berth_auto_selected = False
        auto_selected_from_occupied: str | None = None
        berth_reassigned = False
        requested_berth_id: str | None = None
        reassigned_from_occupied_by: str | None = None
        berth_occ_warning: str | None = None
        if raw_berth:
            dest_berth = raw_berth
            if arr_mode == "DOCK" and dest_station and dest_station in self.catalogue.stations:
                st_obj = self.catalogue.stations[dest_station]
                if any(p.berth_id == dest_berth for p in st_obj.ports):
                    free_berths, occ_map = self._station_berth_availability(dest_station, ship_id, node.epoch_ns)
                    if dest_berth in occ_map:
                        occ = occ_map[dest_berth]
                        if raw_strict_berth or (not free_berths and not raw_allow_occ):
                            return {
                                "ok": False,
                                "reason": "BERTH_OCCUPIED",
                                "detail": f"berth_occupied:{dest_station}:{dest_berth}",
                                "station_id": dest_station,
                                "berth_id": dest_berth,
                                "occupied_by": occ["ship_id"],
                                "occupancy_kind": occ["kind"],
                                "available_berths": free_berths,
                            }
                        if free_berths and not raw_allow_occ:
                            requested_berth_id = raw_berth
                            dest_berth = free_berths[0]
                            berth_reassigned = True
                            reassigned_from_occupied_by = str(occ["ship_id"])
                            berth_occ_warning = f"berth_reassigned_from_occupied:{raw_berth}->{dest_berth}:{occ['ship_id']}"
                        else:
                            berth_occ_warning = f"berth_currently_occupied:{dest_berth}:{occ['ship_id']}"
        elif dest_station and dest_station in self.catalogue.stations and self.catalogue.stations[dest_station].ports:
            st_obj = self.catalogue.stations[dest_station]
            if arr_mode == "DOCK":
                free_berths, occ_map = self._station_berth_availability(dest_station, ship_id, node.epoch_ns)
                if free_berths:
                    dest_berth = free_berths[0]
                    if dest_berth != st_obj.ports[0].berth_id:
                        berth_auto_selected = True
                        auto_selected_from_occupied = st_obj.ports[0].berth_id
                elif not raw_allow_occ:
                    return {
                        "ok": False,
                        "reason": "BERTH_OCCUPIED",
                        "detail": f"all_berths_occupied:{dest_station}",
                        "station_id": dest_station,
                        "occupied_berths": {bid: dict(info) for bid, info in occ_map.items()},
                        "available_berths": [],
                    }
                else:
                    dest_berth = st_obj.ports[0].berth_id
                    occ0 = occ_map.get(dest_berth, {})
                    berth_occ_warning = f"berth_currently_occupied:{dest_berth}:{occ0.get('ship_id', 'unknown')}"
            else:
                dest_berth = st_obj.ports[0].berth_id
        else:
            dest_berth = "berth_alpha"
        orders = self.get_standing_orders(ship_id)
        raw_res = request.get("min_fuel_reserve_kg", orders.get("min_fuel_reserve_kg", 30.0))
        if isinstance(raw_res, bool):
            return {"ok": False, "reason": "invalid_min_fuel_reserve_kg"}
        try:
            min_res = float(raw_res)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "invalid_min_fuel_reserve_kg"}
        if not math.isfinite(min_res) or min_res < 0.0:
            return {"ok": False, "reason": "invalid_min_fuel_reserve_kg"}
        raw_dep = request.get("depart_epoch_ns")
        dep_ns: int | None = None
        if raw_dep is not None:
            if isinstance(raw_dep, bool):
                return {"ok": False, "reason": "invalid_depart_epoch_ns"}
            try:
                dep_ns = int(raw_dep)
            except (TypeError, ValueError):
                return {"ok": False, "reason": "invalid_depart_epoch_ns"}
        max_revs = int(max(0, min(2, int(request.get("max_revs", 1)))))
        dep_win_raw = request.get("depart_window_s")
        dep_win_s = float(dep_win_raw) if dep_win_raw is not None and not isinstance(dep_win_raw, bool) else None
        max_tof_raw = request.get("max_tof_s")
        max_tof_s = float(max_tof_raw) if max_tof_raw is not None and not isinstance(max_tof_raw, bool) else None
        traj_mode = str(request.get("trajectory_mode") or "auto").strip().lower()
        raw_band = request.get("crew_g_band", orders.get("crew_g_band", DEFAULT_CREW_G_BAND))
        crew_band = normalize_crew_g_band(raw_band)
        if crew_band is None:
            return {"ok": False, "reason": "invalid_crew_g_band"}
        raw_max_g = request.get("max_crew_g")
        if raw_max_g is None and crew_band == DEFAULT_CREW_G_BAND and "max_crew_g" in orders:
            raw_max_g = orders.get("max_crew_g")
        req_max_g: float | None = None
        if raw_max_g is not None:
            if isinstance(raw_max_g, bool):
                return {"ok": False, "reason": "invalid_max_crew_g"}
            try:
                req_max_g = float(raw_max_g)
            except (TypeError, ValueError):
                return {"ok": False, "reason": "invalid_max_crew_g"}
            if not math.isfinite(req_max_g) or req_max_g <= 0.0 or req_max_g > 2.5:
                return {"ok": False, "reason": "invalid_max_crew_g"}
        req_max_temp = request.get("max_temp_k", orders.get("max_temp_k"))
        max_temp_plan = float(req_max_temp) if (req_max_temp is not None and not isinstance(req_max_temp, bool)) else None
        t0_plan = time.perf_counter()
        res = plan_station_transfer(
            self.catalogue, node, dest_station, dest_berth,
            depart_epoch_ns=dep_ns,
            min_fuel_reserve_kg=min_res,
            arrival_mode=arr_mode,
            dest_body_id=dest_body_id,
            max_revs=max_revs,
            depart_window_s=dep_win_s,
            max_tof_s=max_tof_s,
            trajectory_mode=traj_mode,
            crew_g_band=crew_band,
            max_crew_g=req_max_g,
            max_temp_k=max_temp_plan,
        )
        self._planner_latencies_ms.append(round((time.perf_counter() - t0_plan) * 1000.0, 3))
        if not res.get("ok"):
            return res
        proposed = []
        for cand in res["candidates"]:
            if berth_auto_selected and f"auto_selected_free_berth:{dest_berth}" not in cand.warnings:
                cand.warnings.append(f"auto_selected_free_berth:{dest_berth}")
            if berth_occ_warning and berth_occ_warning not in cand.warnings:
                cand.warnings.append(berth_occ_warning)
            mp = self.propose_candidate(cand)
            proposed.append(mp.to_dict())
        self._emit(ship_id, node.epoch_ns, "plans_proposed", {"principal_id": principal_id, "count": len(proposed)})
        out: dict[str, Any] = {
            "ok": True,
            "ship_id": ship_id,
            "hohmann_reference": res.get("hohmann_reference", {}),
            "candidates": proposed,
        }
        if berth_auto_selected:
            out["berth_auto_selected"] = True
            out["auto_selected_from_occupied"] = auto_selected_from_occupied
        if berth_reassigned:
            out["berth_reassigned"] = True
            out["requested_berth_id"] = requested_berth_id
            out["reassigned_from_occupied_by"] = reassigned_from_occupied_by
        for k in (
            "dest_station_id",
            "dest_berth_id",
            "dest_body_id",
            "arrival_mode",
            "transfer_kind",
            "trajectory_frame",
            "light_delay_s",
            "alternate_stations",
            "brachistochrone_rejected_reason",
        ):
            if k in res:
                out[k] = res[k]
        return out

    def approve_plan(
        self,
        plan_id: str,
        principal_id: str,
        approval: dict[str, Any],
    ) -> dict[str, Any]:
        """Explicit human approval binding candidate_hash, validity window, and offline authority limits."""
        mp = self.plans.get(str(plan_id))
        if mp is None:
            return {"ok": False, "reason": "unknown_plan"}
        if mp.status != "PROPOSED":
            return {"ok": False, "reason": f"plan_not_proposed:{mp.status}"}

        req_hash = str(approval.get("candidate_hash", ""))
        if req_hash != mp.candidate.candidate_hash:
            return {"ok": False, "reason": "candidate_hash_mismatch"}

        node = self.scheduler.nodes.get(mp.candidate.ship_id)
        if node is None or node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "ship_not_active"}

        now_ns = node.epoch_ns
        if now_ns > mp.candidate.valid_until_ns or now_ns > mp.candidate.depart_epoch_ns + 120 * NS_PER_SECOND:
            mp.status = "EXPIRED"
            self._persist_plan(mp)
            return {"ok": False, "reason": "candidate_expired"}

        # Validate ALL authority limits BEFORE checking/superseding any existing active plan!
        orders = self.get_standing_orders(mp.candidate.ship_id)
        raw_offline = approval.get("allow_offline_execution", True)
        raw_allow_partial = approval.get("allow_partial_burn", False)
        if not isinstance(raw_offline, bool) or not isinstance(raw_allow_partial, bool):
            return {"ok": False, "reason": "invalid_authority_limits"}
        prop_mult = 2.25 if getattr(mp.candidate, "transfer_kind", "INTRA_SOI") != "INTRA_SOI" else 1.45
        raw_max_prop = approval.get("max_propellant_kg", mp.candidate.estimated_propellant_kg * prop_mult + 25.0)
        default_min_res = (
            mp.candidate.min_fuel_reserve_kg
            if getattr(mp.candidate, "min_fuel_reserve_kg", None) is not None
            else orders.get("min_fuel_reserve_kg", 30.0)
        )
        raw_min_res = approval.get("min_fuel_reserve_kg", default_min_res)
        raw_max_t = approval.get("max_temp_k", orders.get("max_temp_k", 900.0))
        default_band = getattr(mp.candidate, "crew_g_band", None) or orders.get("crew_g_band", DEFAULT_CREW_G_BAND)
        raw_band_ap = approval.get("crew_g_band", default_band)
        crew_band_ap = normalize_crew_g_band(raw_band_ap)
        if crew_band_ap is None:
            return {"ok": False, "reason": "invalid_authority_limits"}
        cand_max_g = getattr(mp.candidate, "max_crew_g", None)
        if cand_max_g is None and getattr(mp.candidate, "transfer_kind", "") == "BRACHISTOCHRONE" and mp.candidate.accel_g > 0.0:
            cand_max_g = float(mp.candidate.accel_g)
        default_max_g = (
            float(cand_max_g)
            if cand_max_g is not None
            else resolve_crew_g_cap(crew_g_band=crew_band_ap, max_crew_g=orders.get("max_crew_g"))
        )
        raw_max_g_ap = approval.get("max_crew_g", default_max_g)
        raw_confirm_hg = approval.get("confirm_high_g", False)
        if not isinstance(raw_confirm_hg, bool):
            return {"ok": False, "reason": "invalid_authority_limits"}
        if any(isinstance(v, bool) for v in (raw_max_prop, raw_min_res, raw_max_t, raw_max_g_ap)):
            return {"ok": False, "reason": "invalid_authority_limits"}
        try:
            max_prop = float(raw_max_prop)
            min_res = float(raw_min_res)
            max_t = float(raw_max_t)
            max_g_ap = float(raw_max_g_ap)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "invalid_authority_limits"}
        if not (
            math.isfinite(max_prop) and max_prop > 0.0
            and math.isfinite(min_res) and min_res >= 0.0
            and math.isfinite(max_t) and 300.0 <= max_t <= 2000.0
            and math.isfinite(max_g_ap) and 0.05 <= max_g_ap <= 2.5
        ):
            return {"ok": False, "reason": "invalid_authority_limits"}
        band_max_g = float(CREW_ENVELOPE_BANDS[crew_band_ap]["max_g"])
        if max_g_ap > band_max_g + 1e-6:
            return {
                "ok": False,
                "reason": "max_crew_g_exceeds_band",
                "crew_g_band": crew_band_ap,
                "band_max_g": band_max_g,
                "max_crew_g": max_g_ap,
            }
        needs_high_g_opt_in = (
            max_g_ap > float(node.engineering.max_safe_g) + 1e-6
            or (crew_band_ap != DEFAULT_CREW_G_BAND and ("crew_g_band" in approval or max_g_ap > float(node.engineering.max_safe_g) + 1e-6))
        )
        if needs_high_g_opt_in and not raw_confirm_hg:
            return {
                "ok": False,
                "reason": "high_g_opt_in_required",
                "crew_g_band": crew_band_ap,
                "max_crew_g": round(max_g_ap, 4),
                "max_safe_g": float(node.engineering.max_safe_g),
            }
        est_prop_kg = max(0.0, float(mp.candidate.estimated_propellant_kg))
        usable_fuel_kg = max(0.0, float(node.engineering.main_fuel_kg) - min_res)
        is_transfer = (mp.candidate.profile_name != "CONTINUOUS_BURN")
        if is_transfer and not raw_allow_partial:
            if usable_fuel_kg + 1e-9 < est_prop_kg:
                return {
                    "ok": False,
                    "reason": "insufficient_fuel_for_reserve",
                    "required_propellant_kg": round(est_prop_kg, 4),
                    "usable_fuel_kg": round(usable_fuel_kg, 4),
                    "min_fuel_reserve_kg": min_res,
                }
            if max_prop + 1e-9 < est_prop_kg:
                return {
                    "ok": False,
                    "reason": "insufficient_propellant_budget",
                    "required_propellant_kg": round(est_prop_kg, 4),
                    "max_propellant_kg": max_prop,
                }
        elif usable_fuel_kg <= 1e-9:
            return {
                "ok": False,
                "reason": "insufficient_fuel_for_reserve",
                "required_propellant_kg": round(est_prop_kg, 4),
                "usable_fuel_kg": round(usable_fuel_kg, 4),
                "min_fuel_reserve_kg": min_res,
            }
        raw_allow_occ_ap = approval.get("allow_occupied_berth", False)
        if not isinstance(raw_allow_occ_ap, bool):
            return {"ok": False, "reason": "invalid_authority_limits"}
        if (
            mp.candidate.arrival_mode == "DOCK"
            and mp.candidate.dest_station_id
            and mp.candidate.dest_berth_id
            and not raw_allow_occ_ap
        ):
            occ_ap = self._berth_occupancy_info(
                str(mp.candidate.dest_station_id),
                str(mp.candidate.dest_berth_id),
                mp.candidate.ship_id,
                now_ns,
            )
            if occ_ap is not None:
                free_ap, _ = self._station_berth_availability(str(mp.candidate.dest_station_id), mp.candidate.ship_id, now_ns)
                return {
                    "ok": False,
                    "reason": "berth_occupied",
                    "station_id": mp.candidate.dest_station_id,
                    "berth_id": mp.candidate.dest_berth_id,
                    "occupied_by": occ_ap["ship_id"],
                    "occupancy_kind": occ_ap["kind"],
                    "available_berths": free_ap,
                }
        limits = {
            "allow_offline_execution": raw_offline,
            "max_propellant_kg": max_prop,
            "min_fuel_reserve_kg": min_res,
            "max_temp_k": max_t,
            "crew_g_band": crew_band_ap,
            "max_crew_g": round(max_g_ap, 4),
            "confirm_high_g": raw_confirm_hg,
        }

        # Enforce one_active_plan per ship only after replacement limits are verified valid!
        existing = self.active_plan_for_ship(mp.candidate.ship_id)
        if existing is not None and existing.candidate.plan_id != plan_id:
            if approval.get("supersede_existing"):
                node.thrust_controller = None
                if node.fidelity == "POWERED":
                    node.fidelity = "ACTIVE"
                existing.status = "SUPERSEDED"
                self._persist_plan(existing)
            else:
                return {"ok": False, "reason": "one_active_plan_conflict", "active_plan_id": existing.candidate.plan_id}

        mp.status = "APPROVED"
        mp.approved_by = str(principal_id)
        mp.approved_ns = int(now_ns)
        mp.authority_limits = limits
        mp.progress.last_epoch_ns = int(now_ns)
        mp.progress.phase = "QUEUED"
        mp.status = "QUEUED"
        ev = self._emit(mp.candidate.ship_id, now_ns, "plan_approved", {
            "plan_id": plan_id, "approved_by": principal_id, "candidate_hash": req_hash, "limits": limits,
        })
        mp.progress.event_cursor = ev["event_seq"]
        mp.history.append({"epoch_ns": str(now_ns), "event": "plan_approved", "by": principal_id})
        self._persist_plan(mp)
        self._notify_mutated(mp.candidate.ship_id, persist=False)
        return {"ok": True, "plan": mp.to_dict()}

    def hard_cut(self, ship_id: str, principal_id: str, *, reason: str = "manual_hard_cut") -> dict[str, Any]:
        """Immediate hard cut / manual takeover: zeroes thrust, suspends active plan to HOLDING, never auto-resumes!"""
        node = self.scheduler.nodes.get(str(ship_id))
        had_ctrl = bool(node is not None and node.thrust_controller is not None)
        if node is not None:
            node.thrust_controller = None
            node.last_delivered_thrust_n = 0.0
            if node.fidelity == "POWERED":
                node.fidelity = "ACTIVE"
        mp = self.active_plan_for_ship(ship_id)
        if mp is not None:
            # Idempotent guard: if plan is ALREADY HOLDING with no active thrust controller,
            # do NOT append duplicate history or fsync SQLite on every 60 Hz manual flight tick!
            if mp.status == "HOLDING" and not had_ctrl:
                return {
                    "ok": True,
                    "status": "HOLDING",
                    "plan_id": mp.candidate.plan_id,
                    "reason": mp.progress.suspended_reason or reason,
                    "already_holding": True,
                }
            mp.status = "HOLDING"
            mp.progress.phase = "HOLDING"
            mp.progress.suspended_reason = str(reason)
            now_ns = node.epoch_ns if node else mp.progress.last_epoch_ns
            ev = self._emit(ship_id, now_ns, "plan_suspended_hard_cut", {
                "plan_id": mp.candidate.plan_id, "principal_id": principal_id, "reason": reason,
            })
            mp.progress.event_cursor = ev["event_seq"]
            mp.history.append({"epoch_ns": str(now_ns), "event": "hard_cut", "reason": reason})
            self._persist_plan(mp)
            self._notify_mutated(ship_id, persist=False)
            return {"ok": True, "status": "HOLDING", "plan_id": mp.candidate.plan_id, "reason": reason}
        return {"ok": True, "status": "IDLE", "reason": reason}

    def hold_plans_for_principal(self, ship_id: str, account_id: str, *, reason: str = "grant_revoked") -> int:
        """Hold any active plan on `ship_id` approved by `account_id` immediately in memory + SQLite."""
        held = 0
        for mp in self.plans.values():
            if mp.candidate.ship_id == str(ship_id) and mp.approved_by == str(account_id) and mp.status in ("APPROVED", "QUEUED", "EXECUTING"):
                self.hard_cut(str(ship_id), str(account_id), reason=reason)
                held += 1
        return held

    def plan_action(self, plan_id: str, principal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        mp = self.plans.get(str(plan_id))
        if mp is None:
            return {"ok": False, "reason": "unknown_plan"}
        action = str(payload.get("action", "")).lower()
        node = self.scheduler.nodes.get(mp.candidate.ship_id)
        now_ns = node.epoch_ns if node else mp.progress.last_epoch_ns

        if action in ("cut", "hold"):
            if mp.status not in ACTIVE_PLAN_STATUSES:
                return {"ok": False, "reason": f"plan_not_active:{mp.status}"}
            return self.hard_cut(mp.candidate.ship_id, principal_id, reason=str(payload.get("reason", action)))
        if action == "abort":
            if mp.status not in ("PROPOSED", "APPROVED", "QUEUED", "EXECUTING", "HOLDING"):
                return {"ok": False, "reason": f"cannot_abort_from:{mp.status}"}
            if node:
                node.thrust_controller = None
                if node.fidelity == "POWERED":
                    node.fidelity = "ACTIVE"
            mp.status = "ABORTED"
            mp.progress.phase = "ABORTED"
            mp.progress.suspended_reason = str(payload.get("reason", "crew_abort"))
            self._emit(mp.candidate.ship_id, now_ns, "plan_aborted", {"plan_id": plan_id, "principal_id": principal_id})
            mp.history.append({"epoch_ns": str(now_ns), "event": "plan_aborted", "by": principal_id})
            self._persist_plan(mp)
            self._notify_mutated(mp.candidate.ship_id, persist=False)
            return {"ok": True, "status": "ABORTED", "plan_id": plan_id}
        if action == "resume":
            if mp.status != "HOLDING":
                return {"ok": False, "reason": f"cannot_resume_from:{mp.status}"}
            if node is None or node.fidelity == "DESTROYED":
                return {"ok": False, "reason": "ship_destroyed"}
            if not bool(mp.authority_limits.get("allow_offline_execution", True)) and not self.is_ship_online(mp.candidate.ship_id):
                return {"ok": False, "reason": "offline_execution_not_allowed"}
            if mp.progress.sequence < len(mp.candidate.stages):
                next_stage = mp.candidate.stages[mp.progress.sequence]
                if next_stage.kind == "DOCK" and not bool(self.get_standing_orders(mp.candidate.ship_id).get("auto_dock_authorized", True)):
                    return {"ok": False, "reason": "auto_dock_not_authorized"}
            min_res = float(mp.authority_limits.get("min_fuel_reserve_kg", 30.0))
            max_prop = float(mp.authority_limits.get("max_propellant_kg", 1e9))
            if node.engineering.main_fuel_kg <= min_res + 1e-9:
                return {"ok": False, "reason": "insufficient_fuel_reserve_to_resume"}
            rem_stages = mp.candidate.stages[mp.progress.sequence:]
            if any(st.kind in ("BURN", "INSERT", "CORRECT", "RENDEZVOUS") for st in rem_stages) and mp.progress.consumed_propellant_kg >= max_prop - 1e-9:
                return {"ok": False, "reason": "propellant_budget_exhausted_to_resume"}
            if node.fidelity == "DOCKED" and mp.progress.sequence == 0 and now_ns < mp.candidate.depart_epoch_ns:
                mp.status = "QUEUED"
                mp.progress.phase = "QUEUED"
                mp.progress.suspended_reason = None
                mp.progress.last_epoch_ns = now_ns
                self._emit(mp.candidate.ship_id, now_ns, "plan_resumed", {"plan_id": plan_id, "principal_id": principal_id})
                mp.history.append({"epoch_ns": str(now_ns), "event": "plan_resumed", "by": principal_id})
                self._persist_plan(mp)
                self._notify_mutated(mp.candidate.ship_id, persist=False)
                return {"ok": True, "status": "QUEUED", "plan_id": plan_id}
            if node.fidelity == "DOCKED":
                u_res = self.scheduler.undock_ship(mp.candidate.ship_id, now_ns, push_off_mps=0.1)
                self._emit(mp.candidate.ship_id, now_ns, "plan_auto_undock", u_res)
            mp.status = "EXECUTING"
            mp.progress.phase = mp.candidate.stages[mp.progress.sequence].kind if mp.progress.sequence < len(mp.candidate.stages) else "COMPLETED"
            mp.progress.suspended_reason = None
            mp.progress.last_epoch_ns = now_ns
            self._emit(mp.candidate.ship_id, now_ns, "plan_resumed", {"plan_id": plan_id, "principal_id": principal_id})
            mp.history.append({"epoch_ns": str(now_ns), "event": "plan_resumed", "by": principal_id})
            self._persist_plan(mp)
            self._notify_mutated(mp.candidate.ship_id, persist=False)
            return {"ok": True, "status": "EXECUTING", "plan_id": plan_id}
        return {"ok": False, "reason": f"unsupported_action:{action}"}

    def advance_ship_to(self, ship_id: str, target_epoch_ns: int) -> dict[str, Any]:
        """Advance ship & its approved autonomous plan cleanly to `target_epoch_ns` with exact-once accounting."""
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            mp_dead = self.active_plan_for_ship(ship_id)
            if mp_dead is not None and mp_dead.status in ACTIVE_PLAN_STATUSES:
                mp_dead.status = "FAILED"
                mp_dead.progress.phase = "FAILED"
                mp_dead.progress.suspended_reason = str(node.engineering.destroy_reason or "ship_destroyed")
                node.thrust_controller = None
                self._persist_plan(mp_dead)
            return {"ok": True, "epoch_ns": node.epoch_ns, "events": []}
        if target_epoch_ns <= node.epoch_ns:
            return {"ok": True, "epoch_ns": node.epoch_ns, "events": []}

        emitted: list[dict[str, Any]] = []
        while node.epoch_ns < target_epoch_ns and node.fidelity != "DESTROYED":
            mp = self.active_plan_for_ship(ship_id)
            if mp is None or mp.status == "HOLDING":
                # No active executing plan -> normal passive/docked propagation!
                self.scheduler._advance_single_node(node, target_epoch_ns)
                break

            prev_progress_key = (
                int(node.epoch_ns),
                str(mp.candidate.plan_id),
                str(mp.status),
                int(mp.progress.sequence),
                float(mp.progress.stage_elapsed_s),
            )

            if not bool(mp.authority_limits.get("allow_offline_execution", True)) and not self.is_ship_online(ship_id):
                emitted.append(self._hold_for_authority(
                    mp,
                    node,
                    ship_id,
                    reason="offline_execution_not_allowed",
                    event_kind="plan_held_offline_not_allowed",
                ))
                continue

            if mp.status in ("APPROVED", "QUEUED"):
                if node.epoch_ns < mp.candidate.depart_epoch_ns:
                    next_stop = min(target_epoch_ns, mp.candidate.depart_epoch_ns)
                    self.scheduler._advance_single_node(node, next_stop)
                    mp.progress.last_epoch_ns = node.epoch_ns
                    if node.epoch_ns < mp.candidate.depart_epoch_ns:
                        break
                # Re-check offline permission and propellant reserve at departure before auto-undocking or burning!
                if not bool(mp.authority_limits.get("allow_offline_execution", True)) and not self.is_ship_online(ship_id):
                    emitted.append(self._hold_for_authority(
                        mp,
                        node,
                        ship_id,
                        reason="offline_execution_not_allowed",
                        event_kind="plan_held_offline_not_allowed",
                    ))
                    continue
                if any(st.kind in ("BURN", "INSERT", "CORRECT", "RENDEZVOUS") for st in mp.candidate.stages[mp.progress.sequence:]):
                    _mr, _mp_lim, _av_res, _av_prop = self._plan_propellant_budget_kg(node, mp)
                    if _av_res <= 1e-9 or _av_prop <= 1e-9:
                        self._hold_for_propellant_limit(node, mp, node.epoch_ns, emitted)
                        self._persist_plan(mp)
                        continue
                # Begin execution! Auto-undock inheriting rotating port velocity if currently docked
                if node.fidelity == "DOCKED":
                    u_res = self.scheduler.undock_ship(ship_id, node.epoch_ns, push_off_mps=0.1)
                    emitted.append(self._emit(ship_id, node.epoch_ns, "plan_auto_undock", u_res))
                mp.status = "EXECUTING"
                mp.progress.started_ns = node.epoch_ns
                mp.progress.last_epoch_ns = node.epoch_ns
                mp.history.append({"epoch_ns": str(node.epoch_ns), "event": "plan_started"})
                self._persist_plan(mp)

            if mp.progress.sequence >= len(mp.candidate.stages):
                mp.status = "COMPLETED"
                mp.progress.phase = "COMPLETED"
                node.thrust_controller = None
                node.last_delivered_thrust_n = 0.0
                emitted.append(self._emit(ship_id, node.epoch_ns, "plan_completed", {"plan_id": mp.candidate.plan_id}))
                self._persist_plan(mp)
                continue

            stage = mp.candidate.stages[mp.progress.sequence]
            mp.progress.phase = stage.kind

            # Check offline authority limits BEFORE stepping further!
            min_res, max_prop, avail_res_kg, avail_prop_kg = self._plan_propellant_budget_kg(node, mp)
            max_temp = float(mp.authority_limits.get("max_temp_k", 920.0))
            if stage.kind in ("BURN", "INSERT", "CORRECT", "RENDEZVOUS"):
                if avail_res_kg <= 1e-9 or avail_prop_kg <= 1e-9:
                    self._hold_for_propellant_limit(node, mp, node.epoch_ns, emitted)
                    self._persist_plan(mp)
                    continue
                if node.engineering.temp_k >= max_temp or node.engineering.thermal_tripped:
                    mp.status = "HOLDING"
                    mp.progress.phase = "HOLDING"
                    mp.progress.suspended_reason = "thermal_limit_reached"
                    node.thrust_controller = None
                    node.last_delivered_thrust_n = 0.0
                    emitted.append(self._emit(ship_id, node.epoch_ns, "plan_held_thermal_limit", {"plan_id": mp.candidate.plan_id}))
                    self._persist_plan(mp)
                    continue

            rem_stage_s = max(0.0, stage.duration_s - mp.progress.stage_elapsed_s)
            rem_stage_ns = int(round(rem_stage_s * NS_PER_SECOND))
            step_end_ns = min(target_epoch_ns, node.epoch_ns + max(1, rem_stage_ns))
            step_dt_s = (step_end_ns - node.epoch_ns) / float(NS_PER_SECOND)
            st_mode = str(stage.params.get("mode", "")) if stage.params else ""

            if (
                stage.kind in ("ALIGN", "COAST", "HOLD", "BURN", "INSERT", "CORRECT")
                and st_mode not in ("approach_to_periapsis", "brachistochrone_brake", "dynamic_capture", "electric_spiral_capture")
                and rem_stage_s <= 1e-9
            ):
                mp.progress.stage_elapsed_s = stage.duration_s
            elif stage.kind in ("ALIGN", "COAST", "HOLD"):
                node.thrust_controller = None
                if stage.kind == "HOLD" and st_mode == "flyby_verify":
                    tgt_b = str(stage.params.get("target_body_id") or mp.candidate.dest_body_id or node.primary_body_id)
                    if tgt_b in self.catalogue.bodies:
                        sv_tgt = self.catalogue.frames.transform(
                            StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps),
                            f"BCI:{tgt_b}",
                        )
                        emitted.append(self._emit(ship_id, node.epoch_ns, "flyby_verified", {
                            "body_id": tgt_b,
                            "range_m": round(norm(sv_tgt.position_m), 2),
                            "altitude_m": round(norm(sv_tgt.position_m) - self.catalogue.bodies[tgt_b].radius_m, 2),
                            "rel_speed_mps": round(norm(sv_tgt.velocity_mps), 3),
                        }))
                    self.scheduler._advance_single_node(node, step_end_ns)
                    mp.progress.stage_elapsed_s = stage.duration_s
                    mp.progress.last_epoch_ns = node.epoch_ns
                elif stage.kind == "COAST" and st_mode == "approach_to_periapsis":
                    tgt_b = str(stage.params.get("target_body_id") or mp.candidate.dest_body_id or node.primary_body_id)
                    r_cap = float(stage.params.get("capture_radius_m", self.catalogue.bodies[tgt_b].radius_m * 1.5))
                    half_cap_s = max(60.0, 0.45 * float(stage.params.get("est_capture_dur_s", 120.0)))
                    sv_t0 = self.catalogue.frames.transform(
                        StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps),
                        f"BCI:{tgt_b}",
                    )
                    d0 = norm(sv_t0.position_m)
                    v0_sq = max(1.0, dot(sv_t0.velocity_mps, sv_t0.velocity_mps))
                    rdot0 = dot(sv_t0.position_m, sv_t0.velocity_mps)
                    t_ca0 = -rdot0 / v0_sq if rdot0 < 0.0 else 0.0
                    r_nav_t = effective_navigation_radius_m(self.catalogue, tgt_b)
                    if rdot0 < 0.0:
                        if d0 > max(r_cap * 4.0, r_nav_t * 1.15):
                            sub_max = min(21_600.0, max(60.0, 0.35 * max(60.0, t_ca0)))
                        else:
                            sub_max = min(3_600.0, max(20.0, 0.25 * max(60.0, t_ca0)))
                    else:
                        sub_max = 1800.0
                    sub_end_ns = min(step_end_ns, node.epoch_ns + max(1, int(round(sub_max * NS_PER_SECOND))))
                    actual_dt = (sub_end_ns - node.epoch_ns) / float(NS_PER_SECOND)
                    self.scheduler._advance_single_node(node, sub_end_ns, force_numeric=True)
                    mp.progress.stage_elapsed_s += actual_dt
                    mp.progress.last_epoch_ns = node.epoch_ns

                    sv_t1 = self.catalogue.frames.transform(
                        StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps),
                        f"BCI:{tgt_b}",
                    )
                    d1 = norm(sv_t1.position_m)
                    v1_sq = max(1.0, dot(sv_t1.velocity_mps, sv_t1.velocity_mps))
                    rdot1 = dot(sv_t1.position_m, sv_t1.velocity_mps)
                    t_ca1 = -rdot1 / v1_sq if rdot1 < 0.0 else 0.0
                    v_inb = max(0.0, -rdot1 / max(1.0, d1))
                    is_flyby = str(stage.params.get("arrival_mode", "")).upper() == "FLYBY"
                    if is_flyby:
                        d_stop_req = 0.0
                    else:
                        a_cap_max = max(0.5, float(node.profile.max_thrust_n) / max(1.0, node.engineering.total_mass_kg))
                        d_stop_req = (v_inb * v_inb) / (2.0 * a_cap_max) * 1.55
                    r_trig_cap = max(r_cap * (1.4 if is_flyby else 2.2), self.catalogue.bodies[tgt_b].radius_m * 2.2 + d_stop_req, d_stop_req * 1.4)
                    r_trig_cap = min(r_trig_cap, max(r_cap * 2.4, r_nav_t * 0.85))
                    near_cap = (d1 <= r_trig_cap) or (d1 <= 0.90 * r_nav_t and ((rdot0 < 0.0 and rdot1 >= 0.0) or rdot1 >= 0.0))
                    due_trig = (d1 <= max(r_trig_cap * 1.15, r_nav_t * 0.35) and (t_ca1 <= half_cap_s or (not is_flyby and d1 <= r_trig_cap) or rdot1 >= 0.0))
                    if near_cap and (due_trig or (not is_flyby and d1 <= r_trig_cap) or (rdot0 < 0.0 and rdot1 >= 0.0) or (d1 <= 0.90 * r_nav_t and rdot1 >= 0.0)):
                        if d1 <= r_nav_t * 1.08:
                            self.scheduler.reparent_node(node, tgt_b, reason="capture_periapsis_entry")
                        mp.progress.stage_elapsed_s = stage.duration_s
                    elif mp.progress.stage_elapsed_s >= stage.duration_s - 1e-6:
                        if rdot1 < 0.0 and d1 > r_cap * 1.5 and stage.duration_s < 180.0 * 86_400.0:
                            # Extend approach coast smoothly until reaching actual capture periapsis
                            stage.duration_s += min(86_400.0, max(600.0, t_ca1 * 0.85))
                else:
                    if stage.kind == "ALIGN" and st_mode == "brachistochrone_flip" and not stage.params.get("_flip_started_emitted"):
                        stage.params["_flip_started_emitted"] = True
                        emitted.append(self._emit(ship_id, node.epoch_ns, "flip_burn_started", {
                            "plan_id": mp.candidate.plan_id,
                            "sequence": int(stage.sequence),
                            "accel_g": float(stage.params.get("accel_g", mp.candidate.accel_g)),
                        }))
                        mp.history.append({"epoch_ns": str(node.epoch_ns), "event": "flip_burn_started"})
                    force_num_coast = (
                        (stage.kind == "COAST" and stage.sequence >= 4 and len(mp.candidate.stages) >= 7)
                        or (stage.kind == "COAST" and st_mode == "brachistochrone_coast")
                    )
                    self.scheduler._advance_single_node(node, step_end_ns, force_numeric=force_num_coast)
                    prev_el = mp.progress.stage_elapsed_s
                    new_el = prev_el + step_dt_s
                    if stage.kind == "ALIGN":
                        q_tgt = _direction_to_quat(stage.direction_bci)
                        rem_frac = clamp(step_dt_s / max(1e-3, stage.duration_s - prev_el), 0.0, 1.0)
                        node.q_wxyz = _slerp_quat(node.q_wxyz, q_tgt, rem_frac)
                    elif stage.kind == "COAST" and (mp.progress.sequence + 1) < len(mp.candidate.stages):
                        nxt_st = mp.candidate.stages[mp.progress.sequence + 1]
                        if nxt_st.kind in ("INSERT", "BURN", "CORRECT"):
                            slew_win = min(30.0, max(5.0, stage.duration_s * 0.35))
                            pre_start = max(0.0, stage.duration_s - slew_win)
                            if new_el > pre_start:
                                q_tgt = _direction_to_quat(nxt_st.direction_bci)
                                win_prev = max(prev_el, pre_start)
                                rem_frac = clamp((new_el - win_prev) / max(1e-3, stage.duration_s - win_prev), 0.0, 1.0)
                                node.q_wxyz = _slerp_quat(node.q_wxyz, q_tgt, rem_frac)
                    mp.progress.stage_elapsed_s = new_el
                    mp.progress.last_epoch_ns = node.epoch_ns
            elif stage.kind == "BURN" and st_mode == "brachistochrone_accel":
                res_ba = self._execute_brachistochrone_accel_chunk(node, mp, stage, step_end_ns)
                emitted.extend(res_ba["events"])
            elif stage.kind == "BURN" and st_mode == "brachistochrone_brake":
                res_bb = self._execute_brachistochrone_brake_chunk(node, mp, stage, step_end_ns)
                emitted.extend(res_bb["events"])
            elif stage.kind == "BURN" and st_mode == "electric_spiral_escape":
                res_e = self._execute_electric_spiral_escape(node, mp, stage, step_end_ns)
                emitted.extend(res_e["events"])
            elif stage.kind == "CORRECT" and st_mode == "bplane_mcc":
                res_m = self._execute_bplane_mcc_chunk(node, mp, stage, step_end_ns)
                emitted.extend(res_m["events"])
            elif stage.kind == "CORRECT" and st_mode == "low_thrust_steer":
                res_lt = self._execute_low_thrust_steer_chunk(node, mp, stage, step_end_ns)
                emitted.extend(res_lt["events"])
            elif stage.kind == "INSERT" and st_mode in ("dynamic_capture", "electric_spiral_capture"):
                res_c = self._execute_dynamic_capture_chunk(node, mp, stage, step_end_ns)
                emitted.extend(res_c["events"])
            elif stage.kind == "INSERT" and st_mode == "moon_orbit_hop":
                done_mh, mh_evs = self._execute_interplanetary_rendezvous_chunk(node, mp, stage, step_end_ns, stop_at_orbit=True)
                emitted.extend(mh_evs)
                if done_mh:
                    mp.progress.stage_elapsed_s = stage.duration_s
            elif stage.kind in ("BURN", "INSERT", "CORRECT"):
                res_b = self._execute_finite_burn_chunk(node, mp, stage, step_end_ns)
                emitted.extend(res_b["events"])
            elif stage.kind == "RENDEZVOUS":
                if st_mode == "interplanetary_rendezvous":
                    done_rv, rv_evs = self._execute_interplanetary_rendezvous_chunk(node, mp, stage, step_end_ns)
                elif st_mode == "brachistochrone_rendezvous":
                    tgt_b_rv = str(stage.params.get("target_body_id") or mp.candidate.dest_body_id or node.primary_body_id)
                    if node.primary_body_id == tgt_b_rv and stage.target_station_id in self.catalogue.stations:
                        sv_chk = self.catalogue.station_state_bci(str(stage.target_station_id), node.epoch_ns)
                        d_chk = norm(sub(node.position_m, sv_chk.position_m))
                        v_chk = norm(sub(node.velocity_mps, sv_chk.velocity_mps))
                        if (d_chk <= 12_000.0 and v_chk <= 60.0) or d_chk <= 2_500.0:
                            done_rv, rv_evs = self._execute_rendezvous_chunk(node, mp, stage, step_end_ns)
                        else:
                            done_rv, rv_evs = self._execute_interplanetary_rendezvous_chunk(node, mp, stage, step_end_ns)
                    else:
                        done_rv, rv_evs = self._execute_interplanetary_rendezvous_chunk(node, mp, stage, step_end_ns)
                else:
                    done_rv, rv_evs = self._execute_rendezvous_chunk(node, mp, stage, step_end_ns)
                emitted.extend(rv_evs)
                if done_rv:
                    mp.progress.stage_elapsed_s = stage.duration_s
                elif mp.status == "EXECUTING" and mp.progress.stage_elapsed_s >= stage.duration_s - 1e-6:
                    mp.status = "HOLDING"
                    mp.progress.phase = "HOLDING"
                    mp.progress.suspended_reason = "rendezvous_timeout"
                    node.thrust_controller = None
                    node.last_delivered_thrust_n = 0.0
                    emitted.append(self._emit(ship_id, node.epoch_ns, "plan_held_rendezvous_timeout", {"plan_id": mp.candidate.plan_id}))
                    mp.history.append({"epoch_ns": str(node.epoch_ns), "event": "rendezvous_timeout"})
                    self._persist_plan(mp)
                    continue
            elif stage.kind == "DOCK":
                orders_now = self.get_standing_orders(ship_id)
                if not bool(orders_now.get("auto_dock_authorized", True)):
                    emitted.append(self._hold_for_authority(
                        mp,
                        node,
                        ship_id,
                        reason="auto_dock_not_authorized",
                        event_kind="plan_held_auto_dock_unauthorized",
                        payload={
                            "station_id": stage.target_station_id,
                            "berth_id": stage.target_berth_id,
                        },
                    ))
                    continue
                d_res = self.scheduler.dock_ship(
                    ship_id,
                    str(stage.target_station_id),
                    str(stage.target_berth_id),
                    node.epoch_ns,
                )
                if d_res.get("ok"):
                    emitted.append(self._emit(ship_id, node.epoch_ns, "plan_docked", d_res))
                    mp.progress.stage_elapsed_s = stage.duration_s
                else:
                    emitted.append(self._hold_for_authority(
                        mp,
                        node,
                        ship_id,
                        reason=f"dock_rejected:{d_res.get('reason')}",
                        event_kind="plan_dock_rejected",
                        payload=d_res,
                    ))
                    continue

            # Advance to next stage if completed!
            if mp.status == "EXECUTING" and mp.progress.stage_elapsed_s >= stage.duration_s - 1e-6:
                ev = self._emit(ship_id, node.epoch_ns, "stage_completed", {
                    "plan_id": mp.candidate.plan_id, "sequence": stage.sequence, "kind": stage.kind,
                    "delivered_impulse_n_s": round(mp.progress.delivered_impulse_n_s, 3),
                    "consumed_propellant_kg": round(mp.progress.consumed_propellant_kg, 4),
                })
                mp.progress.event_cursor = ev["event_seq"]
                mp.history.append({"epoch_ns": str(node.epoch_ns), "event": f"stage_{stage.sequence}_{stage.kind}_done"})
                mp.progress.sequence += 1
                mp.progress.stage_elapsed_s = 0.0
                if mp.progress.sequence >= len(mp.candidate.stages):
                    mp.status = "COMPLETED"
                    mp.progress.phase = "COMPLETED"
                    node.thrust_controller = None
                    emitted.append(self._emit(ship_id, node.epoch_ns, "plan_completed", {"plan_id": mp.candidate.plan_id}))
                self._persist_plan(mp)
            elif mp.status in ("HOLDING", "FAILED"):
                self._persist_plan(mp)
            else:
                self._dirty_plan_ids.add(mp.candidate.plan_id)

            # Monotonic-progress invariant: every loop iteration MUST advance epoch, stage, elapsed time, or plan status.
            post_mp = self.active_plan_for_ship(ship_id)
            if (
                node.fidelity != "DESTROYED"
                and post_mp is mp
                and str(mp.status) == prev_progress_key[2]
                and int(node.epoch_ns) <= prev_progress_key[0]
                and int(mp.progress.sequence) == prev_progress_key[3]
                and float(mp.progress.stage_elapsed_s) <= prev_progress_key[4] + 1e-12
            ):
                if mp.status == "EXECUTING" and mp.progress.sequence < len(mp.candidate.stages):
                    st_chk = mp.candidate.stages[mp.progress.sequence]
                    if st_chk.kind in ("ALIGN", "COAST", "HOLD", "BURN", "INSERT", "CORRECT") and (st_chk.duration_s - mp.progress.stage_elapsed_s) <= 1e-6:
                        mp.progress.stage_elapsed_s = st_chk.duration_s
                        continue
                emitted.append(self._hold_for_authority(
                    mp,
                    node,
                    ship_id,
                    reason="executor_stalled_no_progress",
                    event_kind="plan_held_executor_stall",
                    payload={"sequence": int(mp.progress.sequence), "phase": str(mp.progress.phase)},
                ))
                continue

        return {"ok": True, "epoch_ns": node.epoch_ns, "events": emitted}

    def _fail_if_destroyed(self, ship_id: str, node: HybridShipNode) -> None:
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            mp_dead = self.active_plan_for_ship(ship_id)
            if mp_dead is not None and mp_dead.status in ACTIVE_PLAN_STATUSES:
                mp_dead.status = "FAILED"
                mp_dead.progress.phase = "FAILED"
                mp_dead.progress.suspended_reason = str(node.engineering.destroy_reason or "ship_destroyed")
                node.thrust_controller = None
                self._persist_plan(mp_dead)

    def _post_pair_event_cleanup(self, ev: dict[str, Any]) -> list[dict[str, Any]]:
        extra: list[dict[str, Any]] = []
        kind = str(ev.get("kind", ""))
        for sid in ev.get("ships", ()):
            n = self.scheduler.nodes.get(sid)
            mp = self.active_plan_for_ship(sid)
            if mp is None:
                continue
            if n is None or n.fidelity == "DESTROYED" or n.engineering.destroyed:
                mp.status = "FAILED"
                mp.progress.phase = "FAILED"
                mp.progress.suspended_reason = str(n.engineering.destroy_reason if n else "destroyed")
                self._persist_plan(mp)
            elif kind == "hostile_encounter_engaged":
                orders = self.get_standing_orders(sid)
                if bool(orders.get("abort_on_hostile", True)) and mp.status in ("APPROVED", "QUEUED", "EXECUTING"):
                    extra.append(self._hold_for_authority(
                        mp,
                        n,
                        sid,
                        reason="hostile_encounter_abort",
                        event_kind="plan_held_hostile_encounter",
                        payload={"other_ships": [s for s in ev.get("ships", ()) if s != sid]},
                    ))
        return extra

    def advance_universe_step(
        self,
        target_epoch_ns: int,
        *,
        ignore_ship_plans: set[str] | None = None,
        lazy_live_step: bool = False,
        always_active_sids: set[str] | None = None,
        touched_out: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Lockstep multi-ship advance combining autonomous plans with swept collision/encounter checks."""
        target_epoch_ns = int(target_epoch_ns)
        all_events: list[dict[str, Any]] = []
        ignored = set(ignore_ship_plans or ())
        self.enforce_offline_permissions()

        # Hybrid lazy-horizon scheduling for live 60 Hz ticks when fleet > 16 ships (TDD P02 / ADR-082 / ADR-091):
        # Player/non-NPC, online-subscribed, ACTIVE encounter, and same-body-as-player ships advance every 16.67 ms tick;
        # distant autonomous NPC ships on other bodies integrate deterministically on staggered 1.0 s horizons
        # with periodic 10.0 s broad-phase lookahead promoting any approaching pair to ACTIVE before impact.
        due_sids: set[str] | None = None
        skip_bodies: set[str] | None = None
        if lazy_live_step and len(self.scheduler.nodes) > 16:
            always_active = set(always_active_sids or ())
            plan_sids = {
                mp.candidate.ship_id
                for mp in self.plans.values()
                if mp.status in ("APPROVED", "QUEUED", "EXECUTING", "HOLDING")
            }
            tick_slot = (target_epoch_ns * 60) // NS_PER_SECOND
            # Periodic 10.0 s lookahead sweep across fleet to promote approaching pairs cleanly
            need_sol_sweep = (
                target_epoch_ns > self._sol_broadphase_valid_until_ns
                or len(self.scheduler.nodes) != self._sol_broadphase_node_count
            )
            if need_sol_sweep:
                lookahead_ns = target_epoch_ns + 10 * NS_PER_SECOND
                sol_hits = self.scheduler._detect_swept_pair_encounters(lookahead_ns)
                for _t_s, _k, sa, sb in sol_hits:
                    for s_hit in (sa, sb):
                        nd_h = self.scheduler.nodes.get(s_hit)
                        if nd_h is not None and nd_h.fidelity != "DESTROYED":
                            always_active.add(s_hit)
                self._sol_broadphase_valid_until_ns = lookahead_ns
                self._sol_broadphase_node_count = len(self.scheduler.nodes)

            # Bodies with an active online/manual ship stay full 60 Hz (O(|always_active|), avoiding full-fleet pass)
            root_star = self.catalogue.root_body_id
            hot_bodies: set[str] = set()
            for a_sid in always_active:
                a_nd = self.scheduler.nodes.get(a_sid)
                if a_nd is not None and a_nd.fidelity != "DESTROYED" and a_nd.primary_body_id != root_star:
                    hot_bodies.add(a_nd.primary_body_id)

            due_sids = set()
            sol_active_present = False
            due_bodies: set[str] = set()
            skipped_non_sol_bodies: set[str] = set()
            lazy_slots = self._lazy_slots
            if len(self.scheduler.nodes) != self._lazy_slots_node_count:
                lazy_slots.clear()
                p_idx = 0
                c_idx = 30
                for s_key in sorted(self.scheduler.nodes.keys()):
                    nd_k = self.scheduler.nodes[s_key]
                    if nd_k.fidelity in ("POWERED", "COAST_NUMERIC", "DOCKED") or nd_k.thrust_controller is not None:
                        lazy_slots[s_key] = p_idx
                        p_idx += 1
                    else:
                        lazy_slots[s_key] = c_idx
                        c_idx += 1
                self._lazy_slots_node_count = len(self.scheduler.nodes)
            tick_mod_60 = tick_slot % 60
            tick_mod_600 = tick_slot % 600
            for sid, nd in self.scheduler.nodes.items():
                fid = nd.fidelity
                if fid == "DESTROYED" or int(nd.epoch_ns) >= target_epoch_ns:
                    continue
                pbid = nd.primary_body_id
                is_npc = sid.startswith("npc_")
                if (
                    sid in always_active
                    or fid == "ACTIVE"
                    or (pbid in hot_bodies)
                    or (not is_npc and pbid != root_star and (sid in plan_sids or fid in ("COAST_NUMERIC", "DOCKED")))
                ):
                    due_sids.add(sid)
                    if pbid == root_star:
                        sol_active_present = True
                    else:
                        due_bodies.add(pbid)
                elif fid in ("POWERED", "COAST_NUMERIC", "DOCKED") or nd.thrust_controller is not None or sid in plan_sids:
                    slot = lazy_slots.get(sid)
                    if slot is None:
                        slot = len(lazy_slots)
                        lazy_slots[sid] = slot
                    if tick_mod_60 == (slot % 60) or (target_epoch_ns - int(nd.epoch_ns)) >= NS_PER_SECOND:
                        due_sids.add(sid)
                        if pbid != root_star:
                            due_bodies.add(pbid)
                    elif pbid != root_star:
                        skipped_non_sol_bodies.add(pbid)
                else:
                    slot = lazy_slots.get(sid)
                    if slot is None:
                        slot = len(lazy_slots)
                        lazy_slots[sid] = slot
                    if tick_mod_600 == (slot % 600) or (target_epoch_ns - int(nd.epoch_ns)) >= 10 * NS_PER_SECOND:
                        due_sids.add(sid)
                        if pbid != root_star:
                            due_bodies.add(pbid)
                    elif pbid != root_star:
                        skipped_non_sol_bodies.add(pbid)
            cold_bodies = skipped_non_sol_bodies - due_bodies
            if not sol_active_present:
                cold_bodies.add(root_star)
            if cold_bodies:
                skip_bodies = cold_bodies

        iter_sids_all = sorted(due_sids) if due_sids is not None else sorted(self.scheduler.nodes.keys())

        for _guard in range(50_000):
            active_epochs = [
                int(self.scheduler.nodes[sid].epoch_ns)
                for sid in iter_sids_all
                if self.scheduler.nodes[sid].fidelity != "DESTROYED"
                and int(self.scheduler.nodes[sid].epoch_ns) < target_epoch_ns
            ]
            if not active_epochs:
                break
            cur_ns = min(active_epochs)
            next_stop_ns = target_epoch_ns
            for ep in active_epochs:
                if ep > cur_ns and ep < next_stop_ns:
                    next_stop_ns = ep

            powered_ids: set[str] = set()
            state_changed_at_cur = False
            for sid in iter_sids_all:
                node = self.scheduler.nodes[sid]
                if node.fidelity == "DESTROYED" or int(node.epoch_ns) != cur_ns or sid in ignored:
                    continue
                mp = self.active_plan_for_ship(sid)
                if mp is None or mp.status == "HOLDING":
                    continue
                if not bool(mp.authority_limits.get("allow_offline_execution", True)) and not self.is_ship_online(sid):
                    all_events.append(self._hold_for_authority(
                        mp, node, sid,
                        reason="offline_execution_not_allowed",
                        event_kind="plan_held_offline_not_allowed",
                    ))
                    continue
                if mp.status in ("APPROVED", "QUEUED"):
                    if cur_ns < mp.candidate.depart_epoch_ns:
                        next_stop_ns = min(next_stop_ns, mp.candidate.depart_epoch_ns)
                        continue
                    if any(st.kind in ("BURN", "INSERT", "CORRECT", "RENDEZVOUS") for st in mp.candidate.stages[mp.progress.sequence:]):
                        _mr, _mp_lim, _av_res, _av_prop = self._plan_propellant_budget_kg(node, mp)
                        if _av_res <= 1e-9 or _av_prop <= 1e-9:
                            self._hold_for_propellant_limit(node, mp, cur_ns, all_events)
                            self._persist_plan(mp)
                            continue
                    if node.fidelity == "DOCKED":
                        u_res = self.scheduler.undock_ship(sid, cur_ns, push_off_mps=0.1)
                        all_events.append(self._emit(sid, cur_ns, "plan_auto_undock", u_res))
                    mp.status = "EXECUTING"
                    mp.progress.started_ns = cur_ns
                    mp.progress.last_epoch_ns = cur_ns
                    mp.history.append({"epoch_ns": str(cur_ns), "event": "plan_started"})
                    self._persist_plan(mp)
                if mp.status == "EXECUTING":
                    if mp.progress.sequence >= len(mp.candidate.stages):
                        mp.status = "COMPLETED"
                        mp.progress.phase = "COMPLETED"
                        node.thrust_controller = None
                        all_events.append(self._emit(sid, cur_ns, "plan_completed", {"plan_id": mp.candidate.plan_id}))
                        self._persist_plan(mp)
                        continue
                    st = mp.candidate.stages[mp.progress.sequence]
                    if st.kind == "DOCK":
                        orders_now = self.get_standing_orders(sid)
                        if not bool(orders_now.get("auto_dock_authorized", True)):
                            all_events.append(self._hold_for_authority(
                                mp, node, sid,
                                reason="auto_dock_not_authorized",
                                event_kind="plan_held_auto_dock_unauthorized",
                                payload={"station_id": st.target_station_id, "berth_id": st.target_berth_id},
                            ))
                            continue
                        d_res = self.scheduler.dock_ship(sid, str(st.target_station_id), str(st.target_berth_id), cur_ns)
                        if d_res.get("ok"):
                            all_events.append(self._emit(sid, cur_ns, "plan_docked", d_res))
                            mp.progress.sequence += 1
                            mp.progress.stage_elapsed_s = 0.0
                            if mp.progress.sequence >= len(mp.candidate.stages):
                                mp.status = "COMPLETED"
                                mp.progress.phase = "COMPLETED"
                                node.thrust_controller = None
                                all_events.append(self._emit(sid, cur_ns, "plan_completed", {"plan_id": mp.candidate.plan_id}))
                            self._persist_plan(mp)
                            state_changed_at_cur = True
                        else:
                            all_events.append(self._hold_for_authority(
                                mp, node, sid,
                                reason=f"dock_rejected:{d_res.get('reason')}",
                                event_kind="plan_dock_rejected",
                                payload=d_res,
                            ))
                        continue
                    rem_ns = max(1, int(round(max(0.0, st.duration_s - mp.progress.stage_elapsed_s) * NS_PER_SECOND)))
                    if st.kind in ("BURN", "INSERT", "CORRECT"):
                        powered_ids.add(sid)
                        step_cap_s = 5.0
                        if node.engineering.temp_k < node.engineering.t_warn_k - 80.0:
                            near_other = False
                            for osid, onode in self.scheduler.nodes.items():
                                if osid == sid or onode.fidelity in ("DESTROYED", "DOCKED") or onode.primary_body_id != node.primary_body_id:
                                    continue
                                d_other = norm(sub(node.position_m, onode.position_m))
                                prox_limit = 50_000_000.0 if node.primary_body_id == self.catalogue.root_body_id else max(150_000.0, float(onode.encounter_radius_m) * 3.0)
                                if d_other < prox_limit:
                                    near_other = True
                                    break
                            if not near_other:
                                mode_s = str(st.params.get("mode", "")) if st.params else ""
                                if mode_s in ("brachistochrone_accel", "brachistochrone_brake"):
                                    if node.primary_body_id == self.catalogue.root_body_id and rem_ns > 1800 * NS_PER_SECOND:
                                        step_cap_s = 1_800.0
                                    elif rem_ns > 120 * NS_PER_SECOND:
                                        step_cap_s = 60.0
                                    else:
                                        step_cap_s = 10.0
                                elif mode_s == "low_thrust_steer" and node.primary_body_id == self.catalogue.root_body_id:
                                    step_cap_s = 43_200.0 if rem_ns > 86_400 * NS_PER_SECOND else 3_600.0
                                elif mode_s == "moon_orbit_hop" and node.primary_body_id != st.params.get("target_body_id"):
                                    step_cap_s = 1_800.0
                                elif node.primary_body_id == self.catalogue.root_body_id or node.profile.family == "ELECTRIC":
                                    step_cap_s = 3600.0 if st.duration_s > 600.0 else 60.0
                                else:
                                    step_cap_s = 60.0
                        cap_ns = int(round(step_cap_s * NS_PER_SECOND))
                        next_stop_ns = min(next_stop_ns, cur_ns + min(cap_ns, rem_ns))
                    elif st.kind == "RENDEZVOUS":
                        powered_ids.add(sid)
                        rv_cap_s = 2.0
                        near_rv_ship = False
                        for osid, onode in self.scheduler.nodes.items():
                            if osid != sid and onode.fidelity not in ("DESTROYED", "DOCKED") and onode.primary_body_id == node.primary_body_id:
                                if norm(sub(node.position_m, onode.position_m)) < max(150_000.0, float(onode.encounter_radius_m) * 3.0):
                                    near_rv_ship = True
                                    break
                        if not near_rv_ship and st.target_station_id in self.catalogue.stations:
                            st_rv = self.catalogue.stations[st.target_station_id]
                            if st_rv.parent_body_id == node.primary_body_id:
                                sv_rv = self.catalogue.station_state_bci(st.target_station_id, cur_ns)
                                dist_st = norm(sub(node.position_m, sv_rv.position_m))
                                if dist_st > 50_000.0:
                                    rv_cap_s = 120.0
                                    leg_p = st.params.get("phase_leg") if st.params else None
                                    if isinstance(leg_p, dict) and leg_p.get("state") == "coast" and dist_st > 5_000_000.0:
                                        c_end_ns = int(leg_p.get("coast_end_ns") or 0)
                                        rem_c_s = (c_end_ns - cur_ns) / float(NS_PER_SECOND)
                                        if rem_c_s > 2_400.0:
                                            rv_cap_s = min(1_800.0, max(120.0, (rem_c_s - 1_800.0) * 0.5))
                                if node.profile.family == "ELECTRIC" and dist_st > 25_000.0:
                                    rv_cap_s = max(rv_cap_s, 1_800.0)
                            elif st.params.get("mode") in ("interplanetary_rendezvous", "brachistochrone_rendezvous"):
                                phase_leg = st.params.get("phase_leg")
                                if isinstance(phase_leg, dict) and phase_leg.get("state") == "coast":
                                    c_end_ns = int(phase_leg.get("coast_end_ns") or 0)
                                    rem_c_s = (c_end_ns - cur_ns) / float(NS_PER_SECOND)
                                    rv_cap_s = min(1_800.0, max(180.0, (rem_c_s - 1_800.0) * 0.5)) if rem_c_s > 2_400.0 else 180.0
                                else:
                                    rv_cap_s = 180.0
                        rv_cap_ns = int(round(rv_cap_s * NS_PER_SECOND))
                        next_stop_ns = min(next_stop_ns, cur_ns + min(rv_cap_ns, rem_ns))
                    elif st.kind in ("ALIGN", "COAST", "HOLD"):
                        next_stop_ns = min(next_stop_ns, cur_ns + rem_ns)

            if state_changed_at_cur and next_stop_ns <= cur_ns:
                continue
            if next_stop_ns <= cur_ns:
                next_stop_ns = target_epoch_ns

            ballistic_hits = self.scheduler._detect_swept_pair_encounters(
                next_stop_ns,
                exclude_sids=powered_ids,
                only_sids=due_sids,
                skip_bodies=skip_bodies,
            )
            pending_hit: tuple[int, str, str, str] | None = None
            if ballistic_hits:
                t_hit_s, kind, sid_a, sid_b = ballistic_hits[0]
                t0_pair = max(int(self.scheduler.nodes[sid_a].epoch_ns), int(self.scheduler.nodes[sid_b].epoch_ns))
                hit_ns = t0_pair + int(round(t_hit_s * NS_PER_SECOND))
                if hit_ns <= cur_ns:
                    evs = self.scheduler.apply_pair_event(sid_a, sid_b, kind, cur_ns)
                    all_events.extend(evs)
                    for e in evs:
                        all_events.extend(self._post_pair_event_cleanup(e))
                    continue
                if hit_ns <= next_stop_ns:
                    next_stop_ns = hit_ns
                    pending_hit = (hit_ns, kind, sid_a, sid_b)

            start_pos: dict[str, tuple[float, float, float]] = {}
            start_vel: dict[str, tuple[float, float, float]] = {}
            start_bodies: dict[str, str] = {}
            step_powered: set[str] = set()
            for sid in iter_sids_all:
                node = self.scheduler.nodes[sid]
                if node.fidelity not in ("DESTROYED", "DOCKED") and int(node.epoch_ns) == cur_ns:
                    start_pos[sid] = tuple(node.position_m)
                    start_vel[sid] = tuple(node.velocity_mps)
                    start_bodies[sid] = str(node.primary_body_id)
                    if sid in powered_ids or node.thrust_controller is not None:
                        step_powered.add(sid)

            for sid in iter_sids_all:
                node = self.scheduler.nodes[sid]
                if node.fidelity == "DESTROYED" or int(node.epoch_ns) >= next_stop_ns:
                    continue
                if due_sids is not None and int(node.epoch_ns) != cur_ns:
                    continue
                if touched_out is not None:
                    touched_out.add(sid)
                if sid in ignored:
                    res = self.scheduler._advance_single_node(node, next_stop_ns)
                    all_events.extend(res.get("events", []))
                else:
                    res = self.advance_ship_to(sid, next_stop_ns)
                    all_events.extend(res.get("events", []))
                    self._fail_if_destroyed(sid, node)

            if step_powered:
                p_hits = self.scheduler.sweep_powered_pairs(
                    start_pos, start_vel, cur_ns, next_stop_ns, step_powered, start_bodies=start_bodies
                )
                for h_ns, h_kind, ha, hb in p_hits:
                    na = self.scheduler.nodes.get(ha)
                    nb = self.scheduler.nodes.get(hb)
                    if na and nb and na.fidelity != "DESTROYED" and nb.fidelity != "DESTROYED":
                        evs = self.scheduler.apply_pair_event(ha, hb, h_kind, h_ns)
                        all_events.extend(evs)
                        for e in evs:
                            all_events.extend(self._post_pair_event_cleanup(e))

            if pending_hit is not None:
                hit_ns, kind, sid_a, sid_b = pending_hit
                na = self.scheduler.nodes.get(sid_a)
                nb = self.scheduler.nodes.get(sid_b)
                if na and nb and na.fidelity != "DESTROYED" and nb.fidelity != "DESTROYED":
                    evs = self.scheduler.apply_pair_event(sid_a, sid_b, kind, hit_ns)
                    all_events.extend(evs)
                    for e in evs:
                        all_events.extend(self._post_pair_event_cleanup(e))

        if self._dirty_plan_ids and (time.monotonic() - self._last_plan_flush_wall_s) >= 2.0:
            self.flush_dirty_plans()
        return all_events

    def _brachistochrone_target_state(
        self,
        stage: ManoeuvreStage,
        frame_id: str,
        epoch_ns: int,
        node: HybridShipNode,
        *,
        lead_s: float = 0.0,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """Authoritative target (position_m, velocity_mps) in `frame_id` for closed-loop Brachistochrone guidance."""
        params = stage.params or {}
        st_id = stage.target_station_id or params.get("dest_station_id")
        b_id = stage.target_berth_id or params.get("dest_berth_id")
        dst_body = str(params.get("target_body_id") or node.primary_body_id)
        if st_id and str(st_id) in self.catalogue.stations:
            st = self.catalogue.stations[str(st_id)]
            # Prevent fast low-orbit station phase aliasing (e.g. 90-min Earth LEO ±7.7 km/s) during far lead-intercept!
            b_dst = self.catalogue.bodies.get(st.parent_body_id)
            t_orb_st = (
                2.0 * math.pi * math.sqrt((st.elements.a_m ** 3) / max(1.0, b_dst.gm_m3_s2))
                if (b_dst is not None and st.elements is not None)
                else 1e9
            )
            if lead_s > 0.20 * t_orb_st and st.parent_body_id != self.catalogue.root_body_id and b_dst is not None:
                sv_ship_dst = self.catalogue.frames.transform(
                    StateVector(node.frame_id, int(node.epoch_ns), node.position_m, node.velocity_mps),
                    f"BCI:{st.parent_body_id}",
                )
                u_rad = normalize(sv_ship_dst.position_m, fallback=(1.0, 0.0, 0.0))
                z_ref = (0.0, 0.0, 1.0) if abs(dot(u_rad, (0.0, 0.0, 1.0))) < 0.92 else (0.0, 1.0, 0.0)
                u_tan = normalize(cross(z_ref, u_rad), fallback=(0.0, 1.0, 0.0))
                r_orb = max(b_dst.radius_m * 1.15, float(st.elements.a_m))
                v_circ = math.sqrt(max(1.0, b_dst.gm_m3_s2) / r_orb)
                sv_smooth = StateVector(
                    f"BCI:{st.parent_body_id}", int(epoch_ns), scale(u_rad, r_orb), scale(u_tan, v_circ)
                )
                sv_f = self.catalogue.frames.transform(sv_smooth, frame_id)
                return sv_f.position_m, sv_f.velocity_mps
            if b_id and any(p.berth_id == str(b_id) for p in st.ports):
                sv_bci = self.catalogue.port_state_bci(str(st_id), str(b_id), int(epoch_ns))
            else:
                sv_bci = self.catalogue.station_state_bci(str(st_id), int(epoch_ns))
            sv_f = self.catalogue.frames.transform(sv_bci, frame_id)
            return sv_f.position_m, sv_f.velocity_mps

        b_spec = self.catalogue.bodies[dst_body]
        r_orb = max(b_spec.radius_m * 1.45, float(params.get("target_orbit_radius_m", b_spec.radius_m * 1.6)))
        sv_ship_dst = self.catalogue.frames.transform(
            StateVector(node.frame_id, int(node.epoch_ns), node.position_m, node.velocity_mps),
            f"BCI:{dst_body}",
        )
        u_rad = normalize(sv_ship_dst.position_m, fallback=(1.0, 0.0, 0.0))
        z_ref = (0.0, 0.0, 1.0) if abs(dot(u_rad, (0.0, 0.0, 1.0))) < 0.92 else (0.0, 1.0, 0.0)
        u_tan = normalize(cross(z_ref, u_rad), fallback=(0.0, 1.0, 0.0))
        v_circ = math.sqrt(max(1.0, b_spec.gm_m3_s2) / r_orb)
        sv_bci = StateVector(f"BCI:{dst_body}", int(epoch_ns), scale(u_rad, r_orb), scale(u_tan, v_circ))
        sv_f = self.catalogue.frames.transform(sv_bci, frame_id)
        return sv_f.position_m, sv_f.velocity_mps

    @staticmethod
    def _plan_propellant_budget_kg(
        node: HybridShipNode,
        mp: ManagedFlightPlan,
    ) -> tuple[float, float, float, float]:
        """Return (min_fuel_reserve_kg, max_propellant_kg, avail_above_reserve_kg, avail_in_budget_kg)."""
        min_res = float(mp.authority_limits.get("min_fuel_reserve_kg", 20.0))
        max_prop = float(mp.authority_limits.get("max_propellant_kg", 1e9))
        avail_res = max(0.0, float(node.engineering.main_fuel_kg) - min_res)
        avail_prop = max(0.0, max_prop - float(mp.progress.consumed_propellant_kg))
        return min_res, max_prop, avail_res, avail_prop

    def _hold_for_propellant_limit(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        t_ns: int,
        events: list[dict[str, Any]],
    ) -> None:
        min_res, max_prop, avail_res, avail_prop = self._plan_propellant_budget_kg(node, mp)
        limit_kind = "max_propellant_kg" if avail_prop < avail_res else "min_fuel_reserve_kg"
        mp.status = "HOLDING"
        mp.progress.phase = "HOLDING"
        mp.progress.suspended_reason = "reserve_limit_reached"
        node.thrust_controller = None
        node.last_delivered_thrust_n = 0.0
        if node.fidelity == "POWERED":
            node.fidelity = "ACTIVE"
        events.append(self._emit(node.ship_id, t_ns, "plan_held_reserve_limit", {
            "plan_id": mp.candidate.plan_id,
            "limit_kind": limit_kind,
            "main_fuel_kg": round(float(node.engineering.main_fuel_kg), 6),
            "min_fuel_reserve_kg": min_res,
            "consumed_propellant_kg": round(float(mp.progress.consumed_propellant_kg), 6),
            "max_propellant_kg": max_prop,
        }))

    def _clamp_burn_step_to_budget(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        t_cur: int,
        t_nxt: int,
        req_f: float,
        events: list[dict[str, Any]],
    ) -> tuple[int, float, float] | None:
        """Clamp step end timestamp BEFORE burning so neither reserve floor nor max_propellant_kg can be overshot."""
        _min_res, _max_prop, avail_res, avail_prop = self._plan_propellant_budget_kg(node, mp)
        rem_budget_kg = min(avail_res, avail_prop)
        if req_f > 0.0:
            if rem_budget_kg <= 1e-9:
                self._hold_for_propellant_limit(node, mp, t_cur, events)
                return None
            dt_raw = max(1e-9, (t_nxt - t_cur) / float(NS_PER_SECOND))
            max_bat_rate_w = max(0.0, node.engineering.battery_cap_j) / 60.0
            bat_power_w = min(node.engineering.battery_j / max(dt_raw, 1.0), max_bat_rate_w)
            avail_power = node.engineering.reactor_power_w + bat_power_w
            f_cap_est = node.profile.max_available_thrust_n(
                available_power_w=max(0.0, avail_power - node.engineering.hotel_load_w),
                mass_kg=node.engineering.total_mass_kg,
                thermal_derate=node.engineering.thermal_derate(),
            )
            f_est = min(float(req_f), f_cap_est)
            mdot_est = node.profile.mass_flow_kg_s(f_est)
            if mdot_est > 0.0:
                dt_budget_s = rem_budget_kg / mdot_est
                if dt_budget_s < dt_raw:
                    dt_budget_ns = int(math.floor(dt_budget_s * NS_PER_SECOND))
                    if dt_budget_ns <= 0:
                        self._hold_for_propellant_limit(node, mp, t_cur, events)
                        return None
                    t_nxt = min(t_nxt, t_cur + dt_budget_ns)
        dt_s = (t_nxt - t_cur) / float(NS_PER_SECOND)
        if dt_s <= 0.0:
            return None
        return t_nxt, dt_s, rem_budget_kg

    @staticmethod
    def _plan_crew_envelope(
        node: HybridShipNode,
        mp: ManagedFlightPlan,
    ) -> tuple[str, float]:
        """Return authoritative (crew_g_band, max_crew_g) active for this plan."""
        raw_band = mp.authority_limits.get("crew_g_band") or getattr(mp.candidate, "crew_g_band", DEFAULT_CREW_G_BAND)
        band = normalize_crew_g_band(raw_band) or DEFAULT_CREW_G_BAND
        raw_g = mp.authority_limits.get("max_crew_g")
        if raw_g is None:
            raw_g = getattr(mp.candidate, "max_crew_g", None)
        if raw_g is None and getattr(mp.candidate, "transfer_kind", "") == "BRACHISTOCHRONE" and mp.candidate.accel_g > 0.0:
            raw_g = float(mp.candidate.accel_g)
        return band, resolve_crew_g_cap(crew_g_band=band, max_crew_g=raw_g)

    def _cap_thrust_to_crew_envelope(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        req_f: float,
        *,
        dt_s: float = 0.0,
    ) -> float:
        """Dynamically cap requested thrust so delivered acceleration never exceeds approved max_crew_g."""
        f_in = max(0.0, float(req_f))
        if f_in <= 0.0:
            return 0.0
        _band, max_g = self._plan_crew_envelope(node, mp)
        if node.engineering.g_loc_active:
            max_g = min(max_g, max(0.1, float(node.engineering.max_safe_g) * 0.25))
        m_now = max(1.0, float(node.engineering.total_mass_kg))
        f_cap_now = m_now * max_g * G0_MPS2
        f_out = min(f_in, f_cap_now)
        if dt_s > 0.0 and f_out > 0.0:
            dm_est = node.profile.mass_flow_kg_s(f_out) * float(dt_s)
            m_end = max(float(node.engineering.dry_mass_kg), m_now - dm_est)
            f_out = min(f_out, m_end * max_g * G0_MPS2)
        return max(0.0, f_out)

    def _maybe_slew_before_burn(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        req_f: float,
        u_dir: tuple[float, float, float],
        t_cur: int,
        step_end_ns: int,
        events: list[dict[str, Any]],
        *,
        count_stage_elapsed: bool = True,
    ) -> bool:
        """Throttle to zero and slew smoothly via RCS before thrusting when misalignment exceeds crew envelope gate."""
        if req_f <= 0.0 or node.epoch_ns >= step_end_ns:
            return False
        m0 = max(1.0, float(node.engineering.total_mass_kg))
        req_g = float(req_f) / (m0 * G0_MPS2)
        if req_g <= 0.05:
            return False
        band, _max_g = self._plan_crew_envelope(node, mp)
        gate_deg = slew_gate_deg_for_band(band)
        ship_fwd = rotate(node.q_wxyz, (1.0, 0.0, 0.0))
        ang_rad = angle_between_vectors(ship_fwd, u_dir)
        ang_deg = math.degrees(ang_rad)
        need_slew = (req_g > 0.30 and ang_deg > gate_deg) or (req_g > 0.05 and ang_deg > 25.0)
        if not need_slew:
            return False

        slew_need_s = max(0.5, ang_rad / AUTONOMY_SLEW_RATE_RAD_S)
        rem_step_s = max(0.0, (step_end_ns - t_cur) / float(NS_PER_SECOND))
        if rem_step_s <= 0.0:
            return False
        dt_slew_s = min(slew_need_s, rem_step_s)
        t_nxt = min(step_end_ns, t_cur + max(1, int(round(dt_slew_s * NS_PER_SECOND))))
        dt_s = (t_nxt - t_cur) / float(NS_PER_SECOND)
        if dt_s <= 0.0:
            return False

        eng_out = advance_engineering_interval(
            node.engineering,
            dt_s,
            requested_thrust_n=0.0,
            profile=node.profile,
            external_heat_w=node.external_heat_w,
            enforce_crew_g_limit=True,
        )
        rk = propagate_numeric_adaptive(
            node.position_m,
            node.velocity_mps,
            0.0,
            dt_s,
            lambda t, r, _v: multi_body_accel_bci(r, node.primary_body_id, t_cur + int(round(t * NS_PER_SECOND)), self.catalogue),
            rtol=1e-9,
            atol_pos=1e-4,
            atol_vel=1e-7,
        )
        if not rk.ok or not check_non_relativistic(norm(rk.v)):
            mp.status = "FAILED"
            return True
        node.position_m = rk.r
        node.velocity_mps = rk.v
        q_target = _direction_to_quat(u_dir)
        frac = clamp(dt_s / max(1e-6, slew_need_s), 0.0, 1.0)
        node.q_wxyz = q_target if frac >= 0.999 else _slerp_quat(node.q_wxyz, q_target, frac)
        node.epoch_ns = t_nxt
        node.fidelity = "ACTIVE"
        node.last_delivered_thrust_n = 0.0
        if count_stage_elapsed:
            mp.progress.stage_elapsed_s += dt_s
        mp.progress.last_epoch_ns = t_nxt
        for ev in eng_out.events:
            events.append(self._emit(node.ship_id, t_nxt, ev["kind"], ev))
        return True

    def _check_post_burn_limits(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        t_nxt: int,
        events: list[dict[str, Any]],
    ) -> bool:
        """Check destruction, thermal trip, crew G-LOC, fuel reserve floor, and approved max_propellant_kg after a burn step."""
        if node.engineering.destroyed:
            node.fidelity = "DESTROYED"
            mp.status = "FAILED"
            mp.progress.phase = "FAILED"
            node.thrust_controller = None
            return True
        max_temp = float(mp.authority_limits.get("max_temp_k", 920.0))
        if node.engineering.temp_k >= max_temp or node.engineering.thermal_tripped:
            mp.status = "HOLDING"
            mp.progress.phase = "HOLDING"
            mp.progress.suspended_reason = "thermal_limit_reached"
            node.thrust_controller = None
            node.last_delivered_thrust_n = 0.0
            if node.fidelity == "POWERED":
                node.fidelity = "ACTIVE"
            events.append(self._emit(node.ship_id, t_nxt, "plan_held_thermal_limit", {"temp_k": node.engineering.temp_k}))
            return True
        if node.engineering.g_loc_active:
            mp.status = "HOLDING"
            mp.progress.phase = "HOLDING"
            mp.progress.suspended_reason = "crew_g_limit_reached"
            node.thrust_controller = None
            node.last_delivered_thrust_n = 0.0
            if node.fidelity == "POWERED":
                node.fidelity = "ACTIVE"
            events.append(self._emit(node.ship_id, t_nxt, "plan_held_crew_g_limit", {
                "crew_stress": round(float(node.engineering.crew_stress), 4),
                "last_accel_g": round(float(node.engineering.last_accel_g), 4),
            }))
            return True
        _min_res, _max_prop, avail_res, avail_prop = self._plan_propellant_budget_kg(node, mp)
        if avail_res <= 1e-9 or avail_prop <= 1e-9:
            self._hold_for_propellant_limit(node, mp, t_nxt, events)
            return True
        return False

    def _execute_brachistochrone_accel_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> dict[str, Any]:
        """Closed-loop gravity-compensated Brachistochrone acceleration burn toward moving intercept midpoint."""
        events: list[dict[str, Any]] = []
        params = stage.params or {}
        lca_b = str(params.get("lca_body_id") or node.primary_body_id)
        lca_frame = SOL_ICRF if lca_b == self.catalogue.root_body_id else f"BCI:{lca_b}"
        accel_g = max(0.05, float(params.get("accel_g", mp.candidate.accel_g or 0.3)))
        t_arr_ns = int(params.get("t_arr_ns") or mp.candidate.arrival_epoch_ns)
        t_brake_start_ns = int(params.get("t_brake_start_ns") or (t_arr_ns - int(round(stage.duration_s * NS_PER_SECOND))))
        raw_clear = params.get("clearance_offset_m")
        clear_off = (
            (float(raw_clear[0]), float(raw_clear[1]), float(raw_clear[2]))
            if isinstance(raw_clear, (list, tuple)) and len(raw_clear) == 3
            else ZERO
        )
        v_speed_cap = 0.0086 * 299_792_458.0

        while node.epoch_ns < step_end_ns and mp.status == "EXECUTING" and not node.engineering.destroyed:
            t_cur = int(node.epoch_ns)
            t1_rem = max(0.0, stage.duration_s - mp.progress.stage_elapsed_s)
            if t1_rem <= 1e-9:
                mp.progress.stage_elapsed_s = stage.duration_s
                break
            rem_step_s = max(0.0, (step_end_ns - t_cur) / float(NS_PER_SECOND))
            sv_s = self.catalogue.frames.transform(
                StateVector(node.frame_id, t_cur, node.position_m, node.velocity_mps),
                lca_frame,
            )
            r_t, v_t = self._brachistochrone_target_state(
                stage, lca_frame, t_arr_ns, node,
                lead_s=max(0.0, (t_arr_ns - t_cur) / float(NS_PER_SECOND)),
            )
            t_accel_end_ns = t_cur + int(round(t1_rem * NS_PER_SECOND))
            t_cf = max(0.0, (t_brake_start_ns - t_accel_end_ns) / float(NS_PER_SECOND))
            t_brake = max(10.0, (t_arr_ns - t_brake_start_ns) / float(NS_PER_SECOND))
            denom = max(1.0, 0.5 * t1_rem + t_cf + 0.5 * t_brake)
            dr_total = sub(r_t, sv_s.position_m)

            t_g_eff = min(t1_rem + t_cf + t_brake, 900.0 if lca_b != self.catalogue.root_body_id else 14.0 * 86_400.0)
            mu_lca = self.catalogue.bodies[lca_b].gm_m3_s2
            rs_m = max(1.0, norm(sv_s.position_m))
            rt_m = max(1.0, norm(r_t))
            a_g_s = scale(sv_s.position_m, -mu_lca / (rs_m ** 3))
            a_g_t = scale(r_t, -mu_lca / (rt_m ** 3))
            dr_grav = scale(add(a_g_s, a_g_t), 0.25 * t_g_eff * t_g_eff)

            v_mid_star = scale(
                sub(sub(sub(dr_total, scale(sv_s.velocity_mps, 0.5 * t1_rem)), scale(v_t, 0.5 * t_brake)), dr_grav),
                1.0 / denom,
            )
            if norm(clear_off) > 1.0:
                v_mid_star = add(v_mid_star, scale(clear_off, 1.0 / max(30.0, 0.5 * (t1_rem + t_cf + t_brake))))
            vm_mag = norm(v_mid_star)
            if vm_mag > v_speed_cap:
                v_mid_star = scale(v_mid_star, v_speed_cap / vm_mag)

            dv_need = sub(v_mid_star, sv_s.velocity_mps)
            dv_need_mag = norm(dv_need)
            m0 = float(node.engineering.total_mass_kg)
            f_max = node.profile.max_available_thrust_n(
                available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
                mass_kg=m0,
                thermal_derate=node.engineering.thermal_derate(),
            )
            a_nom = accel_g * 9.80665
            a_req_vec = scale(dv_need, 1.0 / max(1.0, t1_rem))
            a_req_mag = norm(a_req_vec)
            u_dir = normalize(dv_need, fallback=stage.direction_bci)

            # Local planetoid limb clearance guard on low-orbit departure
            if node.primary_body_id != self.catalogue.root_body_id:
                b_cur = self.catalogue.bodies[node.primary_body_id]
                r_cur_m = norm(node.position_m)
                if r_cur_m < b_cur.radius_m * 1.32:
                    r_hat = normalize(node.position_m, fallback=(1.0, 0.0, 0.0))
                    rd = dot(u_dir, r_hat)
                    if rd < -0.05:
                        u_dir = normalize(add(u_dir, scale(r_hat, -rd + 0.12)), fallback=normalize(node.velocity_mps))

            # Enforce approved crew acceleration envelope strictly (no hidden +35% / 0.5G override)
            _crew_band, max_crew_g = self._plan_crew_envelope(node, mp)
            a_crew_cap = min(max_crew_g, max(0.05, accel_g)) * G0_MPS2
            a_cap = min(f_max / max(1.0, m0), a_crew_cap)
            req_f = min(f_max, m0 * min(a_cap, a_req_mag))
            if dv_need_mag <= 0.5:
                req_f = 0.0

            if node.primary_body_id == self.catalogue.root_body_id and t1_rem > 3_600.0:
                chunk_s = 1_800.0
            elif t1_rem > 300.0 and (node.primary_body_id == self.catalogue.root_body_id or norm(node.position_m) > self.catalogue.bodies[node.primary_body_id].radius_m * 2.5):
                chunk_s = 120.0
            elif t1_rem > 30.0:
                chunk_s = 15.0
            else:
                chunk_s = 2.0
            chunk_s = min(chunk_s, rem_step_s, t1_rem)
            t_nxt = min(step_end_ns, t_cur + max(1, int(round(chunk_s * NS_PER_SECOND))))
            dt_try = max(0.0, (t_nxt - t_cur) / float(NS_PER_SECOND))
            req_f = self._cap_thrust_to_crew_envelope(node, mp, req_f, dt_s=dt_try)
            if self._maybe_slew_before_burn(node, mp, req_f, u_dir, t_cur, step_end_ns, events, count_stage_elapsed=True):
                continue
            clamped = self._clamp_burn_step_to_budget(node, mp, t_cur, t_nxt, req_f, events)
            if clamped is None:
                break
            t_nxt, dt_s, spend_cap_kg = clamped

            eng_out = advance_engineering_interval(
                node.engineering,
                dt_s,
                requested_thrust_n=req_f,
                profile=node.profile,
                external_heat_w=node.external_heat_w,
                max_main_fuel_spend_kg=spend_cap_kg,
                enforce_crew_g_limit=True,
            )
            f_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
            mdot = eng_out.consumed_main_fuel_kg / max(1e-12, dt_s)

            def _ba_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_cur + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_eff <= 0.0:
                    return ag
                return add(ag, scale(u_dir, f_eff / max(1.0, m0 - mdot * t)))

            rk = propagate_numeric_adaptive(
                node.position_m, node.velocity_mps, 0.0, dt_s, _ba_acc,
                rtol=1e-9, atol_pos=1e-4, atol_vel=1e-7,
            )
            if not rk.ok or not check_non_relativistic(norm(rk.v)):
                mp.status = "FAILED"
                break

            node.position_m = rk.r
            node.velocity_mps = rk.v
            node.q_wxyz = _direction_to_quat(u_dir)
            node.epoch_ns = t_nxt
            node.fidelity = "POWERED" if f_eff > 0.0 else "ACTIVE"
            node.last_delivered_thrust_n = float(f_eff)
            ev_rep = self.scheduler.maybe_reparent_node(node)
            if ev_rep is not None:
                events.append(ev_rep)

            mp.progress.stage_elapsed_s += dt_s
            mp.progress.last_epoch_ns = t_nxt
            mp.progress.delivered_impulse_n_s += eng_out.delivered_impulse_n_s
            mp.progress.consumed_propellant_kg += eng_out.consumed_main_fuel_kg
            for ev in eng_out.events:
                events.append(self._emit(node.ship_id, t_nxt, ev["kind"], ev))
            if self._check_post_burn_limits(node, mp, t_nxt, events):
                break

        return {"events": events}

    def _execute_brachistochrone_brake_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> dict[str, Any]:
        """Closed-loop gravity-compensated Brachistochrone deceleration burn to moving destination staging box."""
        events: list[dict[str, Any]] = []
        params = stage.params or {}
        lca_b = str(params.get("lca_body_id") or node.primary_body_id)
        src_b = str(params.get("src_body_id") or lca_b)
        dst_b = str(params.get("target_body_id") or mp.candidate.dest_body_id or node.primary_body_id)
        cross_body = (src_b != dst_b)
        lca_frame = SOL_ICRF if lca_b == self.catalogue.root_body_id else f"BCI:{lca_b}"
        st_id = stage.target_station_id or params.get("dest_station_id")
        arr_mode = str(params.get("arrival_mode", mp.candidate.arrival_mode or "DOCK")).upper()
        accel_g = max(0.05, float(params.get("accel_g", mp.candidate.accel_g or 0.3)))
        b_dst_spec = self.catalogue.bodies[dst_b]
        r_orb_tgt = float(params.get("target_orbit_radius_m", b_dst_spec.radius_m * 1.6))
        r_cap_orbit = max(b_dst_spec.radius_m * 1.45, r_orb_tgt)
        if "_max_brake_dur_s" not in params:
            stage.params["_max_brake_dur_s"] = max(stage.duration_s * 1.65, stage.duration_s + 86_400.0)
        max_brake_dur_s = float(stage.params["_max_brake_dur_s"])

        while node.epoch_ns < step_end_ns and mp.status == "EXECUTING" and not node.engineering.destroyed:
            t_cur = int(node.epoch_ns)
            # Explicit destination SOI capture check before computing relative vector
            if node.primary_body_id != dst_b and dst_b in self.catalogue.bodies:
                sv_dst_chk = self.catalogue.frames.transform(
                    StateVector(node.frame_id, t_cur, node.position_m, node.velocity_mps),
                    f"BCI:{dst_b}",
                )
                r_nav_dst = effective_navigation_radius_m(self.catalogue, dst_b)
                if norm(sv_dst_chk.position_m) <= r_nav_dst * 0.96:
                    ev_rep = self.scheduler.reparent_node(node, dst_b, reason="brachistochrone_soi_entry")
                    if ev_rep is not None:
                        events.append(ev_rep)

            in_dst = (node.primary_body_id == dst_b)
            g_frame = f"BCI:{dst_b}" if in_dst else lca_frame
            g_body_id = dst_b if in_dst else lca_b

            sv_s = self.catalogue.frames.transform(
                StateVector(node.frame_id, t_cur, node.position_m, node.velocity_mps),
                g_frame,
            )
            h_st_hat: tuple[float, float, float] = (0.0, 0.0, 1.0)
            if cross_body and in_dst:
                # Match destination station's exact orbital plane & prograde sense so LEO/LMO rendezvous is 100% coplanar!
                if st_id and str(st_id) in self.catalogue.stations:
                    sv_st_pl = self.catalogue.station_state_bci(str(st_id), t_cur)
                    h_st_raw = cross(sv_st_pl.position_m, sv_st_pl.velocity_mps)
                    if norm(h_st_raw) > 1e-3:
                        h_st_hat = normalize(h_st_raw)
                r_in_plane = sub(sv_s.position_m, scale(h_st_hat, dot(sv_s.position_m, h_st_hat)))
                if norm(r_in_plane) < 1e-3:
                    ref_ax = (1.0, 0.0, 0.0) if abs(dot(h_st_hat, (1.0, 0.0, 0.0))) < 0.9 else (0.0, 1.0, 0.0)
                    r_in_plane = cross(h_st_hat, ref_ax)
                u_rad_c = normalize(r_in_plane, fallback=(1.0, 0.0, 0.0))
                u_tan_c = normalize(cross(h_st_hat, u_rad_c), fallback=(0.0, 1.0, 0.0))
                r_ship_mag = max(1.0, norm(sv_s.position_m))
                r_stage_c = max(r_cap_orbit * 1.35, b_dst_spec.radius_m * 1.85)
                v_circ_c = math.sqrt(max(1.0, b_dst_spec.gm_m3_s2) / r_stage_c)
                if r_ship_mag > r_stage_c * 1.45:
                    # Aim tangentially past the prograde limb in the station's orbital plane!
                    u_limb_c = normalize(add(scale(u_rad_c, 0.45), scale(u_tan_c, 0.89)), fallback=u_tan_c)
                    u_v_limb = normalize(cross(h_st_hat, u_limb_c), fallback=u_tan_c)
                    r_t = scale(u_limb_c, r_stage_c)
                    v_t = scale(u_v_limb, v_circ_c)
                else:
                    r_t = scale(u_rad_c, r_stage_c)
                    v_t = scale(u_tan_c, v_circ_c)
            else:
                r_t, v_t = self._brachistochrone_target_state(stage, g_frame, t_cur, node)
            dr = sub(r_t, sv_s.position_m)
            dist = norm(dr)
            v_rel = sub(sv_s.velocity_mps, v_t)
            v_rel_mag = norm(v_rel)

            # Clean early handoff into RENDEZVOUS / ORBIT / FLYBY once captured!
            if in_dst:
                if cross_body:
                    if arr_mode == "FLYBY":
                        if norm(sv_s.position_m) <= max(r_cap_orbit * 3.0, 80_000.0):
                            mp.progress.stage_elapsed_s = stage.duration_s
                            break
                    else:
                        el_cap = orbital_elements(sv_s.position_m, sv_s.velocity_mps, b_dst_spec.gm_m3_s2)
                        r_now_dst = norm(sv_s.position_m)
                        h_ship_vec = cross(sv_s.position_m, sv_s.velocity_mps)
                        h_align = dot(normalize(h_ship_vec, fallback=(0.0, 0.0, 0.0)), h_st_hat) if norm(h_ship_vec) > 1e-3 else 0.0
                        if (
                            el_cap.specific_energy_j_kg < 0.0
                            and el_cap.eccentricity < 0.45
                            and el_cap.periapsis_m > b_dst_spec.radius_m * 1.15
                            and h_align >= 0.92
                            and r_now_dst <= max(r_cap_orbit * 2.4, b_dst_spec.radius_m * 2.5)
                        ):
                            mp.progress.stage_elapsed_s = stage.duration_s
                            events.append(self._emit(node.ship_id, t_cur, "brachistochrone_capture_ready", {
                                "body_id": dst_b,
                                "station_id": str(st_id) if st_id else None,
                                "orbit_radius_m": round(r_now_dst, 2),
                                "eccentricity": round(el_cap.eccentricity, 4),
                            }))
                            break
                elif st_id is not None:
                    if dist <= 1_800.0 and v_rel_mag <= 8.0:
                        mp.progress.stage_elapsed_s = stage.duration_s
                        events.append(self._emit(node.ship_id, t_cur, "brachistochrone_capture_ready", {
                            "station_id": str(st_id), "distance_m": round(dist, 2), "rel_speed_mps": round(v_rel_mag, 3),
                        }))
                        break
                elif arr_mode == "FLYBY":
                    if dist <= max(r_orb_tgt * 1.4, 50_000.0):
                        mp.progress.stage_elapsed_s = stage.duration_s
                        break
                else:
                    if dist <= max(r_orb_tgt * 0.25, 25_000.0) and v_rel_mag <= 35.0:
                        mp.progress.stage_elapsed_s = stage.duration_s
                        break

            rem_step_s = max(0.0, (step_end_ns - t_cur) / float(NS_PER_SECOND))
            if rem_step_s <= 0.0:
                break

            m0 = float(node.engineering.total_mass_kg)
            f_max = node.profile.max_available_thrust_n(
                available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
                mass_kg=m0,
                thermal_derate=node.engineering.thermal_derate(),
            )
            a_ship_max = f_max / max(1.0, m0)
            _crew_band_b, max_crew_g_b = self._plan_crew_envelope(node, mp)
            a_crew_cap = min(max_crew_g_b, max(0.05, accel_g)) * G0_MPS2
            a_ctrl_max = min(a_ship_max, a_crew_cap)
            a_nom = min(a_ctrl_max, max(0.05 * G0_MPS2, accel_g * G0_MPS2))

            if not in_dst and dist > 100_000.0:
                # Deep-space interplanetary braking (SOL_ICRF): Apollo ZEM/ZEV aiming cleanly at destination body center
                t_go = max(60.0, min(45.0 * 86_400.0, (2.0 * dist) / max(v_rel_mag, 50.0)))
                for _ in range(2):
                    if dst_b in self.catalogue.bodies and g_frame == SOL_ICRF:
                        b_sv = self.catalogue.body_state_sol(dst_b, t_cur + int(round(t_go * NS_PER_SECOND)))
                        # Prograde limb standoff so interplanetary approach never dives down planet's radial plumb line!
                        u_app = normalize(sub(sv_s.position_m, b_sv.position_m), fallback=(1.0, 0.0, 0.0))
                        z_ref_l = (0.0, 0.0, 1.0) if abs(dot(u_app, (0.0, 0.0, 1.0))) < 0.92 else (0.0, 1.0, 0.0)
                        u_limb_l = normalize(cross(z_ref_l, u_app), fallback=(0.0, 1.0, 0.0))
                        r_standoff = max(r_cap_orbit * 1.6, b_dst_spec.radius_m * 2.8)
                        r_lead = add(b_sv.position_m, scale(u_limb_l, r_standoff))
                        v_lead = b_sv.velocity_mps
                    else:
                        r_lead, v_lead = self._brachistochrone_target_state(
                            stage, g_frame, t_cur + int(round(t_go * NS_PER_SECOND)), node, lead_s=t_go,
                        )
                    dr_lead_rel = sub(sub(r_lead, sv_s.position_m), scale(v_lead, t_go))
                    d_lead_rel = norm(dr_lead_rel)
                    v_lead_rel = norm(sub(sv_s.velocity_mps, v_lead))
                    t_go = max(60.0, min(45.0 * 86_400.0, (2.0 * d_lead_rel) / max(v_lead_rel, 50.0)))
                mu_g = self.catalogue.bodies[g_body_id].gm_m3_s2
                rs_m = max(1.0, norm(sv_s.position_m))
                rl_m = max(1.0, norm(r_lead))
                a_g_s = scale(sv_s.position_m, -mu_g / (rs_m ** 3))
                a_g_lead = scale(r_lead, -mu_g / (rl_m ** 3))
                a_g_avg = scale(add(a_g_s, a_g_lead), 0.5)
                zem = sub(sub(r_lead, sv_s.position_m), scale(sv_s.velocity_mps, t_go))
                zev = sub(v_lead, sv_s.velocity_mps)
                a_cmd = sub(
                    sub(scale(zem, 6.0 / (t_go * t_go)), scale(zev, 2.0 / t_go)),
                    a_g_avg,
                )
            else:
                # Inside destination SOI (or close approach): smooth velocity-nulling curve with limb occlusion bypass
                r_tgt_eff, v_tgt_eff = r_t, v_t
                if in_dst and dst_b != self.catalogue.root_body_id and dist > 2_000.0:
                    b_dst_spec = self.catalogue.bodies[dst_b]
                    # Check if direct chord r_s -> r_t passes through planet/moon interior (< 1.14 * R_body)
                    d_ch = sub(r_t, sv_s.position_m)
                    d_ch2 = dot(d_ch, d_ch)
                    if d_ch2 > 1.0:
                        t_cl = max(0.0, min(1.0, -dot(sv_s.position_m, d_ch) / d_ch2))
                        cl_pt = add(sv_s.position_m, scale(d_ch, t_cl))
                        safe_r = b_dst_spec.radius_m * 1.18
                        if norm(cl_pt) < safe_r:
                            # Steer around the prograde limb at safe altitude above station orbit
                            r_ship_hat = normalize(sv_s.position_m, fallback=(1.0, 0.0, 0.0))
                            r_tgt_hat = normalize(r_t, fallback=(0.0, 1.0, 0.0))
                            # Tangent direction from ship toward target along planet circumference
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

                d_goal = 120.0 if (st_id is not None and r_tgt_eff == r_t) else 2_000.0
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

                # Cancel ship's own gravity cleanly on intra-SOI legs; add target gravity feed-forward only inside
                # close 20 km proximity. During cross-body planetary capture (> 20 km), let natural gravity curve the capture orbit.
                a_g_s = multi_body_accel_bci(sv_s.position_m, g_body_id, t_cur, self.catalogue)
                if dist <= 20_000.0 and r_tgt_eff == r_t:
                    a_g_t = multi_body_accel_bci(r_t, g_body_id, t_cur, self.catalogue)
                    a_grav_ff = sub(a_g_t, a_g_s)
                elif cross_body and in_dst:
                    a_grav_ff = ZERO
                else:
                    a_grav_ff = scale(a_g_s, -1.0)
                a_cmd = add(add(scale(u_r, a_par), a_lat_vec), a_grav_ff)

            # Surface clearance guard around planetoid/moon during close curved braking
            if node.primary_body_id != self.catalogue.root_body_id:
                b_cur = self.catalogue.bodies[node.primary_body_id]
                r_b_cur = norm(node.position_m)
                if r_b_cur < b_cur.radius_m * 1.18:
                    r_hat = normalize(node.position_m, fallback=(1.0, 0.0, 0.0))
                    v_rad = dot(node.velocity_mps, r_hat)
                    if v_rad < 0.0 or dot(a_cmd, r_hat) < 0.0:
                        a_cmd = add(a_cmd, scale(r_hat, max(a_nom, abs(v_rad) / 8.0) - min(0.0, dot(a_cmd, r_hat))))

            a_cmd_mag = norm(a_cmd)
            u_dir = normalize(a_cmd, fallback=scale(normalize(v_rel, fallback=(1.0, 0.0, 0.0)), -1.0))
            req_f = min(f_max, m0 * min(a_ctrl_max, a_cmd_mag))

            # Adaptive distance- and stopping-time-aware chunking (zero target overshoot!)
            if dist > 5e10:
                base_chunk = 1_800.0
            elif dist > 5e9:
                base_chunk = 600.0
            elif dist > 5e8:
                base_chunk = 180.0
            elif dist > 5e7:
                base_chunk = 45.0
            elif dist > 5e6:
                base_chunk = 15.0
            elif dist > 2e5:
                base_chunk = 5.0
            elif dist > 1e4:
                base_chunk = 2.0
            else:
                base_chunk = 1.0
            t_close = dist / max(v_rel_mag, 1.0)
            t_vzero = v_rel_mag / max(0.5, min(a_ctrl_max, a_cmd_mag))
            chunk_s = min(base_chunk, max(1.0, 0.12 * t_close), max(1.0, 0.28 * t_vzero), rem_step_s)
            t_nxt = min(step_end_ns, t_cur + max(1, int(round(chunk_s * NS_PER_SECOND))))
            dt_try = max(0.0, (t_nxt - t_cur) / float(NS_PER_SECOND))
            req_f = self._cap_thrust_to_crew_envelope(node, mp, req_f, dt_s=dt_try)
            if self._maybe_slew_before_burn(node, mp, req_f, u_dir, t_cur, step_end_ns, events, count_stage_elapsed=True):
                continue
            clamped = self._clamp_burn_step_to_budget(node, mp, t_cur, t_nxt, req_f, events)
            if clamped is None:
                break
            t_nxt, dt_s, spend_cap_kg = clamped

            eng_out = advance_engineering_interval(
                node.engineering,
                dt_s,
                requested_thrust_n=req_f,
                profile=node.profile,
                external_heat_w=node.external_heat_w,
                max_main_fuel_spend_kg=spend_cap_kg,
                enforce_crew_g_limit=True,
            )
            f_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
            mdot = eng_out.consumed_main_fuel_kg / max(1e-12, dt_s)

            def _bb_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_cur + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_eff <= 0.0:
                    return ag
                return add(ag, scale(u_dir, f_eff / max(1.0, m0 - mdot * t)))

            rk = propagate_numeric_adaptive(
                node.position_m, node.velocity_mps, 0.0, dt_s, _bb_acc,
                rtol=1e-9, atol_pos=1e-4, atol_vel=1e-7,
            )
            if not rk.ok or not check_non_relativistic(norm(rk.v)):
                mp.status = "FAILED"
                break

            node.position_m = rk.r
            node.velocity_mps = rk.v
            node.q_wxyz = _direction_to_quat(u_dir)
            node.epoch_ns = t_nxt
            node.fidelity = "POWERED" if f_eff > 0.0 else "ACTIVE"
            node.last_delivered_thrust_n = float(f_eff)
            ev_rep = self.scheduler.maybe_reparent_node(node)
            if ev_rep is not None:
                events.append(ev_rep)

            mp.progress.stage_elapsed_s += dt_s
            mp.progress.last_epoch_ns = t_nxt
            mp.progress.delivered_impulse_n_s += eng_out.delivered_impulse_n_s
            mp.progress.consumed_propellant_kg += eng_out.consumed_main_fuel_kg
            for ev in eng_out.events:
                events.append(self._emit(node.ship_id, t_nxt, ev["kind"], ev))
            if self._check_post_burn_limits(node, mp, t_nxt, events):
                break

            # Smooth bounded extension if gravity loss delayed terminal capture by a small margin
            if mp.progress.stage_elapsed_s >= stage.duration_s - 1e-6:
                if (not in_dst or dist > 1_800.0 or v_rel_mag > 8.0) and stage.duration_s < max_brake_dur_s:
                    ext_s = min(max_brake_dur_s - stage.duration_s, max(30.0, min(3_600.0, t_go * 0.6)))
                    stage.duration_s += ext_s

        return {"events": events}

    def _execute_finite_burn_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> dict[str, Any]:
        """Exact-once chunked finite burn accounting impulse, propellant & kinematics atomically."""
        events: list[dict[str, Any]] = []
        st_mode = str(stage.params.get("mode", "")) if stage.params else ""
        src_b = str(stage.params.get("src_body_id") or node.primary_body_id) if stage.params else node.primary_body_id
        lca_b = str(stage.params.get("lca_body_id") or node.primary_body_id) if stage.params else node.primary_body_id
        raw_v_tgt = stage.params.get("target_v_lca") if stage.params else None
        raw_v_inf = stage.params.get("v_inf_lca") if stage.params else None
        raw_r_ign = stage.params.get("target_r_ign_m") if stage.params else None
        t_orb_est = float(stage.params.get("t_orb_src_s") or 0.0) if stage.params else 0.0

        while node.epoch_ns < step_end_ns and mp.status == "EXECUTING" and not node.engineering.destroyed:
            t_cur = node.epoch_ns
            body_cur = self.catalogue.bodies[node.primary_body_id]
            r_cur_m = max(body_cur.radius_m, norm(node.position_m))
            t_orb_s = 2.0 * math.pi * math.sqrt((r_cur_m ** 3) / max(1.0, body_cur.gm_m3_s2))
            rem_step_s = max(0.0, (step_end_ns - t_cur) / float(NS_PER_SECOND))

            # Closed-loop escape energy & LCA velocity vector steering for interplanetary departure
            dir_mode = stage.direction_mode
            dt_energy_cap_s = rem_step_s
            u_esc_steer: tuple[float, float, float] | None = None
            if st_mode == "interplanetary_escape":
                t_orb_ref = t_orb_est if t_orb_est > 1.0 else t_orb_s
                long_arc = stage.duration_s > 0.08 * t_orb_ref
                v_inf_sq_val = sum(float(x) * float(x) for x in raw_v_inf) if raw_v_inf else 0.0
                v_inf_mag = math.sqrt(v_inf_sq_val)
                v_esc_loc = math.sqrt((2.0 * body_cur.gm_m3_s2) / max(1.0, r_cur_m))
                thresh_mult = 1.25 if (node.profile.family == "FUSION_TORCH" and src_b != lca_b) else 2.0
                high_excess_mode = (raw_v_tgt is not None) and (src_b != lca_b) and (v_inf_mag > thresh_mult * v_esc_loc or node.primary_body_id != src_b)
                if raw_v_tgt and (high_excess_mode or (src_b != lca_b and node.primary_body_id != src_b)):
                    lca_frame = SOL_ICRF if lca_b == self.catalogue.root_body_id else f"BCI:{lca_b}"
                    sv_lca_now = self.catalogue.frames.transform(
                        StateVector(node.frame_id, t_cur, node.position_m, node.velocity_mps),
                        lca_frame,
                    )
                    v_tgt_lca_vec = (float(raw_v_tgt[0]), float(raw_v_tgt[1]), float(raw_v_tgt[2]))
                    dv_lca_vec = sub(v_tgt_lca_vec, sv_lca_now.velocity_mps)
                    v_cur_mag = norm(node.velocity_mps)
                    if node.primary_body_id == src_b and r_cur_m < body_cur.radius_m * 1.45 and v_cur_mag < 1.15 * v_esc_loc:
                        t_pro = normalize(node.velocity_mps, fallback=stage.direction_bci)
                        u_esc_steer = normalize(add(scale(t_pro, 0.7), scale(normalize(dv_lca_vec), 0.3)), fallback=t_pro)
                    else:
                        u_esc_steer = normalize(dv_lca_vec, fallback=stage.direction_bci)
                        dir_mode = "FIXED"
                if node.primary_body_id == src_b:
                    if src_b == lca_b and raw_v_tgt:
                        r_ref = max(body_cur.radius_m * 1.05, norm(tuple(float(x) for x in raw_r_ign))) if raw_r_ign else r_cur_m
                        v_tgt_sq = sum(float(x) * float(x) for x in raw_v_tgt)
                        eps_tgt = 0.5 * v_tgt_sq - body_cur.gm_m3_s2 / r_ref
                    elif raw_v_inf:
                        eps_tgt = 0.5 * v_inf_sq_val
                    else:
                        eps_tgt = None
                    if eps_tgt is not None:
                        v_cur_sq = dot(node.velocity_mps, node.velocity_mps)
                        eps_cur = 0.5 * v_cur_sq - body_cur.gm_m3_s2 / r_cur_m
                        eps_tol = max(150.0, 0.004 * abs(eps_tgt))
                        is_moon_hyperbolic = (src_b in self.catalogue.bodies and self.catalogue.bodies[src_b].parent_id not in (None, lca_b) and v_inf_mag > 2.0 * v_esc_loc)
                        if u_esc_steer is not None and is_moon_hyperbolic and raw_v_tgt:
                            v_rem_lca = norm(sub(v_tgt_lca_vec, sv_lca_now.velocity_mps))
                            v_stop_tol = max(15.0, 0.005 * max(v_inf_mag, norm(v_tgt_lca_vec)))
                            if v_rem_lca <= v_stop_tol:
                                mp.progress.stage_elapsed_s = stage.duration_s
                                events.append(self._emit(node.ship_id, t_cur, "escape_energy_cutoff", {"v_rem_lca": round(v_rem_lca, 2), "eps_tgt": round(eps_tgt, 1)}))
                                break
                            a_est = max(0.05, stage.thrust_n / max(1.0, node.engineering.total_mass_kg))
                            dt_energy_cap_s = max(1.0, min(rem_step_s, (v_rem_lca / a_est) * 1.02))
                        elif eps_cur >= eps_tgt - eps_tol:
                            mp.progress.stage_elapsed_s = stage.duration_s
                            events.append(self._emit(node.ship_id, t_cur, "escape_energy_cutoff", {"eps_cur": round(eps_cur, 1), "eps_tgt": round(eps_tgt, 1)}))
                            break
                        else:
                            a_est = max(0.05, stage.thrust_n / max(1.0, node.engineering.total_mass_kg))
                            v_est = max(50.0, math.sqrt(max(0.0, v_cur_sq)))
                            dt_need = (eps_tgt - eps_cur) / (v_est * a_est)
                            dt_energy_cap_s = max(1.0, min(rem_step_s, dt_need * 1.02))
                    if long_arc and u_esc_steer is None:
                        dir_mode = "PROGRADE"
                        if src_b != lca_b and raw_v_inf and norm(node.velocity_mps) > 0.9 * math.sqrt((2.0 * body_cur.gm_m3_s2) / r_cur_m):
                            inf_tup = tuple(float(x) for x in raw_v_inf)
                            u_esc_steer = normalize(add(scale(normalize(node.velocity_mps), 0.45), scale(normalize(inf_tup), 0.55)), fallback=normalize(node.velocity_mps))
                            dir_mode = "FIXED"

            if node.primary_body_id == self.catalogue.root_body_id:
                chunk_s = max(15.0, min(43_200.0 if node.profile.family == "ELECTRIC" else 7_200.0, 0.03 * t_orb_s))
            elif r_cur_m >= 8.0 * body_cur.radius_m:
                chunk_s = max(15.0, min(7200.0, 0.03 * t_orb_s))
            elif node.profile.family == "ELECTRIC":
                chunk_s = max(60.0, min(1800.0, 0.25 * t_orb_s))
            elif st_mode == "interplanetary_escape":
                chunk_s = max(15.0, min(180.0, max(20.0, t_orb_s / 24.0)))
            else:
                chunk_s = 10.0
            chunk_s = min(chunk_s, dt_energy_cap_s)
            t_nxt = min(step_end_ns, t_cur + max(1, int(round(chunk_s * NS_PER_SECOND))))

            if u_esc_steer is not None:
                u_dir = u_esc_steer
                if r_cur_m < body_cur.radius_m * 1.35:
                    r_hat_loc = normalize(node.position_m, fallback=(1.0, 0.0, 0.0))
                    rd = dot(u_dir, r_hat_loc)
                    if rd < -0.08:
                        u_dir = normalize(add(u_dir, scale(r_hat_loc, -rd + 0.08)), fallback=normalize(node.velocity_mps))
            elif dir_mode == "PROGRADE":
                u_dir = normalize(node.velocity_mps, fallback=stage.direction_bci)
            elif dir_mode == "RETROGRADE":
                u_dir = scale(normalize(node.velocity_mps, fallback=stage.direction_bci), -1.0)
            else:
                u_dir = normalize(stage.direction_bci, fallback=(1.0, 0.0, 0.0))
                if st_mode == "interplanetary_escape" and r_cur_m < body_cur.radius_m * 1.35:
                    r_hat_loc = normalize(node.position_m, fallback=(1.0, 0.0, 0.0))
                    rd = dot(u_dir, r_hat_loc)
                    if rd < -0.10:
                        u_dir = normalize(add(u_dir, scale(r_hat_loc, -rd + 0.05)), fallback=normalize(node.velocity_mps))

            dt_try = max(0.0, (t_nxt - t_cur) / float(NS_PER_SECOND))
            req_f_fb = self._cap_thrust_to_crew_envelope(node, mp, float(stage.thrust_n), dt_s=dt_try)
            if self._maybe_slew_before_burn(node, mp, req_f_fb, u_dir, t_cur, step_end_ns, events, count_stage_elapsed=False):
                continue
            clamped = self._clamp_burn_step_to_budget(node, mp, t_cur, t_nxt, req_f_fb, events)
            if clamped is None:
                break
            t_nxt, dt_s, spend_cap_kg = clamped

            m0 = node.engineering.total_mass_kg
            eng_out = advance_engineering_interval(
                node.engineering, dt_s,
                requested_thrust_n=req_f_fb,
                profile=node.profile,
                external_heat_w=node.external_heat_w,
                max_main_fuel_spend_kg=spend_cap_kg,
                enforce_crew_g_limit=True,
            )
            f_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
            mdot = eng_out.consumed_main_fuel_kg / max(1e-12, dt_s)

            def _acc(t: float, r: tuple[float, float, float], v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_cur + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_eff <= 0.0:
                    return ag
                mt = max(1.0, m0 - mdot * t)
                if dir_mode == "PROGRADE":
                    ut = normalize(v, fallback=u_dir)
                elif dir_mode == "RETROGRADE":
                    ut = scale(normalize(v, fallback=u_dir), -1.0)
                else:
                    ut = u_dir
                return add(ag, scale(ut, f_eff / mt))

            if node.profile.family == "ELECTRIC":
                rk = propagate_numeric_adaptive(
                    node.position_m, node.velocity_mps, 0.0, dt_s, _acc,
                    rtol=1e-6, atol_pos=1.0, atol_vel=1e-3,
                )
            else:
                rk = propagate_numeric_adaptive(
                    node.position_m, node.velocity_mps, 0.0, dt_s, _acc,
                    rtol=1e-9, atol_pos=1e-4, atol_vel=1e-7,
                )
            if not rk.ok or not check_non_relativistic(norm(rk.v)):
                mp.status = "FAILED"
                break

            node.position_m = rk.r
            node.velocity_mps = rk.v
            node.q_wxyz = _direction_to_quat(u_dir)
            node.epoch_ns = t_nxt
            node.fidelity = "POWERED"
            node.last_delivered_thrust_n = float(f_eff)

            # Atomic progress accounting coupled directly to this step!
            mp.progress.stage_elapsed_s += dt_s
            mp.progress.last_epoch_ns = t_nxt
            mp.progress.delivered_impulse_n_s += eng_out.delivered_impulse_n_s
            mp.progress.consumed_propellant_kg += eng_out.consumed_main_fuel_kg

            for ev in eng_out.events:
                events.append(self._emit(node.ship_id, t_nxt, ev["kind"], ev))
            if self._check_post_burn_limits(node, mp, t_nxt, events):
                break

        return {"events": events}

    def _rendezvous_ready(self, node: HybridShipNode, ps: Any, port_spec: Any) -> bool:
        rel_pos = sub(node.position_m, ps.position_m)
        dist = norm(rel_pos)
        vrel = norm(sub(ps.velocity_mps, node.velocity_mps))
        if dist > port_spec.capture_radius_m * 0.6 or vrel > port_spec.max_rel_speed_mps * 0.5:
            return False
        port_fwd = rotate(ps.q_wxyz, (1.0, 0.0, 0.0))
        axial_m = dot(rel_pos, port_fwd)
        lateral_m = norm(sub(rel_pos, scale(port_fwd, axial_m)))
        max_lat_m = max(2.2, 0.25 * max(0.0, axial_m) + 1.2)
        if axial_m < -0.5 or lateral_m > max_lat_m:
            return False
        ship_fwd = rotate(node.q_wxyz, (1.0, 0.0, 0.0))
        port_up = rotate(ps.q_wxyz, (0.0, 0.0, 1.0))
        ship_up = rotate(node.q_wxyz, (0.0, 0.0, 1.0))
        fwd_err_deg = math.degrees(angle_between_vectors(ship_fwd, port_fwd))
        roll_err_deg = math.degrees(angle_between_vectors(ship_up, port_up))
        att_err_deg = math.degrees(quat_angle(node.q_wxyz, ps.q_wxyz))
        return fwd_err_deg <= 8.0 and roll_err_deg <= 12.0 and att_err_deg <= 14.0

    def _execute_rendezvous_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Closed-loop finite-thrust terminal rendezvous entering corridor & matching rotating port pose."""
        events: list[dict[str, Any]] = []
        st_id = str(stage.target_station_id)
        b_id = str(stage.target_berth_id)
        port_spec = next(p for p in self.catalogue.stations[st_id].ports if p.berth_id == b_id)

        while node.epoch_ns < step_end_ns and mp.status == "EXECUTING" and not node.engineering.destroyed:
            t_cur = node.epoch_ns
            ps = self.catalogue.port_state_bci(st_id, b_id, t_cur)
            if self._rendezvous_ready(node, ps, port_spec):
                return True, events

            st_sv = self.catalogue.station_state_bci(st_id, t_cur)
            port_arm = sub(ps.position_m, st_sv.position_m)
            a_centrip = cross(ps.omega_rad_s, cross(ps.omega_rad_s, port_arm))

            rel_pos = sub(node.position_m, ps.position_m)
            port_fwd = rotate(ps.q_wxyz, (1.0, 0.0, 0.0))
            axial_m = dot(rel_pos, port_fwd)
            lateral_m = norm(sub(rel_pos, scale(port_fwd, axial_m)))
            dist = norm(rel_pos)

            # Guide toward outward standoff on fast-spinning docking collars, or standard 28 m corridor on calm depots
            high_spin = norm(ps.omega_rad_s) > 0.005
            in_corridor = axial_m >= -0.25 and lateral_m <= max(2.2, 0.25 * max(0.0, axial_m) + 1.0)
            if high_spin and dist > 35.0 and not in_corridor:
                target_off = scale(port_fwd, 18.0)
                target_pos = add(ps.position_m, target_off)
                target_vel = add(ps.velocity_mps, cross(ps.omega_rad_s, target_off))
            elif dist <= (35.0 if high_spin else 28.0) and not in_corridor:
                standoff = (6.0 if axial_m < 0.0 else clamp(0.28 * dist, 1.5, 6.0)) if high_spin else (4.0 if axial_m < 0.0 else clamp(0.25 * dist, 1.0, 4.0))
                target_off = scale(port_fwd, standoff)
                target_pos = add(ps.position_m, target_off)
                target_vel = add(ps.velocity_mps, cross(ps.omega_rad_s, target_off))
            else:
                target_pos = ps.position_m
                target_vel = ps.velocity_mps

            dr = sub(target_pos, node.position_m)
            dist_tgt = norm(dr)
            dt_step_ns = NS_PER_SECOND if dist < 400.0 else 2 * NS_PER_SECOND
            t_nxt = min(step_end_ns, t_cur + dt_step_ns)
            dt_s = (t_nxt - t_cur) / float(NS_PER_SECOND)
            if dt_s <= 0.0:
                break

            rv_thrust_cap = min(8000.0, max(float(stage.thrust_n), min(float(node.profile.max_thrust_n), 1000.0))) if dist <= 220.0 else float(stage.thrust_n)
            rv_thrust_cap = self._cap_thrust_to_crew_envelope(node, mp, rv_thrust_cap, dt_s=dt_s)
            if dist <= 180.0:
                # Inside 180 m docking collar, ship slerps to port attitude -> keep lateral/RCS pulses strictly <= 0.30 G
                rv_thrust_cap = min(rv_thrust_cap, max(1.0, node.engineering.total_mass_kg) * 0.30 * G0_MPS2)
            a_max = max(0.05, rv_thrust_cap / max(1.0, node.engineering.total_mass_kg))
            r_hat_rv = normalize(dr, fallback=scale(port_fwd, -1.0))
            v_ship_rel = sub(node.velocity_mps, target_vel)
            v_close_now = dot(v_ship_rel, r_hat_rv)
            v_tan_mag = norm(sub(v_ship_rel, scale(r_hat_rv, v_close_now)))
            v_cap_mps = 18.0 if dist_tgt > 1500.0 else (10.0 if dist_tgt > 200.0 else 4.0)
            v_kin_cap = math.sqrt(max(0.0, 0.55 * a_max * max(0.0, dist_tgt - 0.5)))
            v_des_mag = min(v_kin_cap, v_cap_mps)
            if v_tan_mag > max(0.35, 0.6 * max(v_des_mag, 0.4)):
                v_des_mag *= clamp(0.35 / max(v_tan_mag, 0.35), 0.15, 0.6)
                if dist_tgt > 18.0 and (high_spin or a_max >= 0.4):
                    v_des_mag = max(v_des_mag, min(v_kin_cap, v_cap_mps, max(1.6, 0.04 * dist_tgt)))
            v_des_rel = scale(r_hat_rv, v_des_mag) if dist_tgt > 0.4 else ZERO
            dv_cmd = sub(add(target_vel, v_des_rel), node.velocity_mps)
            dv_err_mag = norm(dv_cmd)
            dv_db = max(0.45, 0.08 * v_des_mag) if dist > 300.0 else (max(0.18, 0.06 * v_des_mag) if dist > 60.0 else 0.05)
            stopping_margin = dist_tgt - (max(0.0, v_close_now) * max(0.0, v_close_now)) / max(0.1, 2.0 * a_max * 0.60)
            need_braking = (v_close_now > max(0.3, v_des_mag * 1.12)) or (stopping_margin <= max(12.0, 0.12 * dist_tgt) and v_close_now > 0.25)
            coast_ok = (dist > port_spec.capture_radius_m * 1.2) and (dv_err_mag <= dv_db) and not need_braking
            if coast_ok:
                req_f = 0.0
                u_dir = scale(r_hat_rv, -1.0)
            else:
                a_port = multi_body_accel_bci(ps.position_m, node.primary_body_id, t_cur, self.catalogue)
                if dist <= 180.0:
                    a_port = add(a_port, scale(a_centrip, clamp(1.0 - dist / 180.0, 0.0, 1.0)))
                a_ship = multi_body_accel_bci(node.position_m, node.primary_body_id, t_cur, self.catalogue)
                a_cmd = add(scale(dv_cmd, 1.0 / max(dt_s, 1.25)), sub(a_port, a_ship))
                req_f = min(rv_thrust_cap, norm(a_cmd) * node.engineering.total_mass_kg)
                u_dir = normalize(a_cmd, fallback=scale(r_hat_rv, -1.0))

            req_f = self._cap_thrust_to_crew_envelope(node, mp, req_f, dt_s=dt_s)
            if dist > 180.0 and self._maybe_slew_before_burn(node, mp, req_f, u_dir, t_cur, step_end_ns, events, count_stage_elapsed=True):
                continue
            clamped = self._clamp_burn_step_to_budget(node, mp, t_cur, t_nxt, req_f, events)
            if clamped is None:
                break
            t_nxt, dt_s, spend_cap_kg = clamped

            m0 = node.engineering.total_mass_kg
            eng_out = advance_engineering_interval(
                node.engineering, dt_s,
                requested_thrust_n=req_f,
                profile=node.profile,
                external_heat_w=node.external_heat_w,
                max_main_fuel_spend_kg=spend_cap_kg,
                enforce_crew_g_limit=True,
            )
            f_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
            mdot = eng_out.consumed_main_fuel_kg / max(1e-12, dt_s)

            def _rv_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_cur + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_eff <= 0.0:
                    return ag
                return add(ag, scale(u_dir, f_eff / max(1.0, m0 - mdot * t)))

            rk = propagate_numeric_adaptive(node.position_m, node.velocity_mps, 0.0, dt_s, _rv_acc, rtol=1e-9, atol_pos=1e-4, atol_vel=1e-7)
            if not rk.ok or not check_non_relativistic(norm(rk.v)):
                mp.status = "HOLDING"
                mp.progress.phase = "HOLDING"
                mp.progress.suspended_reason = f"rendezvous_prop_error:{rk.reason}"
                break

            node.position_m = rk.r
            node.velocity_mps = rk.v
            ps_nxt = self.catalogue.port_state_bci(st_id, b_id, t_nxt)
            if dist <= 180.0 or (stage.duration_s - mp.progress.stage_elapsed_s) <= 45.0:
                slew_rate = 2.0 if dist <= 35.0 else 0.75
                node.q_wxyz = _slerp_quat(node.q_wxyz, ps_nxt.q_wxyz, clamp(dt_s * slew_rate, 0.0, 1.0))
            else:
                node.q_wxyz = _direction_to_quat(u_dir)
            node.epoch_ns = t_nxt
            node.fidelity = "POWERED" if f_eff > 0.0 else "ACTIVE"
            node.last_delivered_thrust_n = float(f_eff)
            mp.progress.stage_elapsed_s += dt_s
            mp.progress.last_epoch_ns = t_nxt
            mp.progress.delivered_impulse_n_s += eng_out.delivered_impulse_n_s
            mp.progress.consumed_propellant_kg += eng_out.consumed_main_fuel_kg

            self.scheduler._apply_eng_events(node, t_nxt, eng_out.events)
            for ev in eng_out.events:
                events.append(self._emit(node.ship_id, t_nxt, ev["kind"], ev))
            if self._check_post_burn_limits(node, mp, t_nxt, events):
                break

        if mp.status != "EXECUTING":
            return False, events
        ps_end = self.catalogue.port_state_bci(st_id, b_id, node.epoch_ns)
        arrived = (not node.engineering.destroyed) and self._rendezvous_ready(node, ps_end, port_spec)
        return arrived, events

    @staticmethod
    def _solve_3x3(A: list[list[float]], b: list[float]) -> list[float] | None:
        m = [[float(A[r][c]) for c in range(3)] + [float(b[r])] for r in range(3)]
        for col in range(3):
            piv = max(range(col, 3), key=lambda r: abs(m[r][col]))
            m[col], m[piv] = m[piv], m[col]
            if abs(m[col][col]) <= 1e-14:
                return None
            div = m[col][col]
            for c in range(col, 4):
                m[col][c] /= div
            for r in range(3):
                if r != col and abs(m[r][col]) > 1e-18:
                    fac = m[r][col]
                    for c in range(col, 4):
                        m[r][c] -= fac * m[col][c]
        return [m[0][3], m[1][3], m[2][3]]

    def _compute_bplane_aim(
        self,
        lca_body_id: str,
        target_body_id: str,
        dest_station_id: str | None,
        aim_radius_m: float,
        t_arr_ns: int,
        v_pred_arr: tuple[float, float, float],
    ) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
        """Return (r_aim_lca, r_tgt_lca, v_tgt_lca) on prograde capture corridor outside surface hazard."""
        t_frame = SOL_ICRF if lca_body_id == self.catalogue.root_body_id else f"BCI:{lca_body_id}"
        sv_tgt = self.catalogue.frames.transform(
            StateVector(f"BCI:{target_body_id}", t_arr_ns, ZERO, ZERO),
            t_frame,
        )
        r_t, v_t = sv_tgt.position_m, sv_tgt.velocity_mps
        if dest_station_id and dest_station_id in self.catalogue.stations:
            st_sv = self.catalogue.station_state_bci(dest_station_id, t_arr_ns)
            h_plane = normalize(cross(st_sv.position_m, st_sv.velocity_mps), fallback=(0.0, 0.0, 1.0))
        else:
            h_plane = (0.0, 0.0, 1.0)
        v_in = sub(v_pred_arr, v_t)
        v_in_sq = max(100.0, dot(v_in, v_in))
        b_vec = cross(v_in, h_plane)
        if norm(b_vec) <= 1e-6:
            b_vec = cross(h_plane, (1.0, 0.0, 0.0))
        mu_tgt = self.catalogue.bodies[target_body_id].gm_m3_s2
        r_p_des = max(self.catalogue.bodies[target_body_id].radius_m * 1.45, float(aim_radius_m))
        b_raw = math.sqrt(r_p_des * r_p_des + (2.0 * mu_tgt * r_p_des) / v_in_sq)
        b_aim = min(b_raw, r_p_des * 1.60)
        r_aim = add(r_t, scale(normalize(b_vec, fallback=(1.0, 0.0, 0.0)), b_aim))
        return r_aim, r_t, v_t

    def _execute_electric_spiral_escape(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> dict[str, Any]:
        out = self._execute_finite_burn_chunk(node, mp, stage, step_end_ns)
        rep = self.scheduler.maybe_reparent_node(node)
        if rep:
            out["events"].append(self._emit(node.ship_id, node.epoch_ns, "primary_body_changed", rep))
        src_b = str(stage.params.get("src_body_id") or "")
        lca_b = str(stage.params.get("lca_body_id") or self.catalogue.root_body_id)
        if node.primary_body_id == lca_b:
            mp.progress.stage_elapsed_s = stage.duration_s
            return out
        if src_b and node.primary_body_id == src_b:
            el = orbital_elements(node.position_m, node.velocity_mps, self.catalogue.bodies[src_b].gm_m3_s2)
            r_h = compute_hill_radius_m(self.catalogue, src_b)
            if el.specific_energy_j_kg >= 0.0 and norm(node.position_m) >= 0.70 * r_h:
                self.scheduler.reparent_node(node, lca_b, reason="electric_spiral_escape_complete")
                mp.progress.stage_elapsed_s = stage.duration_s
        return out

    def _execute_bplane_mcc_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        if not stage.params.get("mcc_solved"):
            self.scheduler.maybe_reparent_node(node)
            lca_b = str(stage.params.get("lca_body_id") or self.catalogue.root_body_id)
            tgt_b = str(stage.params.get("target_body_id") or mp.candidate.dest_body_id or "ceres")
            dst_st = stage.params.get("dest_station_id")
            aim_r = float(stage.params.get("aim_radius_m", self.catalogue.bodies[tgt_b].radius_m * 1.4))
            t_arr_ns = int(stage.params.get("arrival_epoch_ns", mp.candidate.arrival_epoch_ns))
            t_frame = SOL_ICRF if lca_b == self.catalogue.root_body_id else f"BCI:{lca_b}"

            sv0 = self.catalogue.frames.transform(
                StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps), t_frame
            )
            r0_lca, v0_lca = sv0.position_m, sv0.velocity_mps
            dt_rem = max(300.0, (t_arr_ns - node.epoch_ns) / float(NS_PER_SECOND))
            if t_arr_ns <= node.epoch_ns + 300 * NS_PER_SECOND:
                sv_t0 = self.catalogue.frames.transform(StateVector(f"BCI:{tgt_b}", node.epoch_ns, ZERO, ZERO), t_frame)
                dist_now = norm(sub(sv_t0.position_m, r0_lca))
                v_rel_now = max(100.0, norm(sub(v0_lca, sv_t0.velocity_mps)))
                dt_rem = max(600.0, dist_now / v_rel_now)
                t_arr_ns = node.epoch_ns + int(round(dt_rem * NS_PER_SECOND))

            def _prop_end(v_try: tuple[float, float, float], *, jac_eval: bool = False) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
                if lca_b in self.catalogue.bodies:
                    el_try = orbital_elements(r0_lca, v_try, self.catalogue.bodies[lca_b].gm_m3_s2)
                    if el_try.regime != "RADIAL" and el_try.periapsis_m <= self.catalogue.bodies[lca_b].radius_m * 1.05:
                        return None
                if jac_eval:
                    rt, ap, av, ms = (1e-5, 2_000.0, 0.5, 25_000)
                elif dt_rem < 50.0 * 86_400.0:
                    rt, ap, av, ms = (1e-7, 100.0, 0.05, 45_000)
                else:
                    rt, ap, av, ms = (1e-5, 1_000.0, 0.5, 40_000)
                rk = propagate_numeric_adaptive(
                    r0_lca, v_try, 0.0, dt_rem,
                    lambda t, r, _v: multi_body_accel_bci(r, lca_b, node.epoch_ns + int(round(t * NS_PER_SECOND)), self.catalogue),
                    rtol=rt, atol_pos=ap, atol_vel=av, max_steps=ms,
                )
                return (rk.r, rk.v) if rk.ok else None

            end0 = _prop_end(v0_lca)
            dv_vec = ZERO
            if end0 is not None:
                r_aim, _r_t_arr, _ = self._compute_bplane_aim(lca_b, tgt_b, dst_st, aim_r, t_arr_ns, end0[1])
                miss0 = norm(sub(r_aim, end0[0]))
                v_cur = v0_lca
                if miss0 > max(2_500.0, 0.05 * aim_r):
                    mu_lca = self.catalogue.bodies[lca_b].gm_m3_s2
                    r_lca_min = self.catalogue.bodies[lca_b].radius_m * (10.0 if lca_b == self.catalogue.root_body_id else 1.04)
                    lam_br = []
                    for pf in (True, False):
                        for b_try in solve_lambert_multi_rev(r0_lca, r_aim, dt_rem, mu_lca, prograde=pf, max_revs=0):
                            if norm(r0_lca) > 0.0 and orbital_elements(r0_lca, b_try.v1_mps, mu_lca).periapsis_m <= r_lca_min:
                                continue
                            lam_br.append(b_try)
                    if not lam_br:
                        lam_br = solve_lambert_multi_rev(r0_lca, r_aim, dt_rem, mu_lca, prograde=True, max_revs=0)
                    if lam_br:
                        v_lam = min(lam_br, key=lambda b: norm(sub(b.v1_mps, v0_lca))).v1_mps
                        if check_non_relativistic(norm(v_lam)):
                            v_cur = v_lam
                    best_v = v_cur
                    end_c = _prop_end(v_cur)
                    best_miss = norm(sub(r_aim, end_c[0])) if end_c else math.inf
                    if end0 is not None and miss0 < best_miss:
                        best_v, best_miss = v0_lca, miss0
                    v_cur = best_v
                    for _ in range(2):
                        ec = _prop_end(v_cur)
                        if ec is None:
                            break
                        err_vec = sub(r_aim, ec[0])
                        err_mag = norm(err_vec)
                        if err_mag <= max(5_000.0, 0.04 * aim_r):
                            best_v, best_miss = v_cur, err_mag
                            break
                        eps_dv = max(0.5, min(250.0, 0.005 * norm(v_cur)))
                        jac: list[list[float]] = [[0.0, 0.0, 0.0] for _ in range(3)]
                        ok_j = True
                        for k in range(3):
                            vp = (
                                v_cur[0] + (eps_dv if k == 0 else 0.0),
                                v_cur[1] + (eps_dv if k == 1 else 0.0),
                                v_cur[2] + (eps_dv if k == 2 else 0.0),
                            )
                            ep = _prop_end(vp, jac_eval=True)
                            if ep is None:
                                ok_j = False
                                break
                            dr = sub(ep[0], ec[0])
                            jac[0][k] = dr[0] / eps_dv
                            jac[1][k] = dr[1] / eps_dv
                            jac[2][k] = dr[2] / eps_dv
                        if not ok_j:
                            break
                        step_dv = self._solve_3x3(jac, [err_vec[0], err_vec[1], err_vec[2]])
                        if step_dv is None:
                            break
                        s_vec = (step_dv[0], step_dv[1], step_dv[2])
                        s_mag = norm(s_vec)
                        max_step_dv = max(500.0, 0.15 * norm(v_cur))
                        if s_mag > max_step_dv:
                            s_vec = scale(s_vec, max_step_dv / s_mag)
                        v_next = add(v_cur, s_vec)
                        en = _prop_end(v_next)
                        if en is None:
                            break
                        m_next = norm(sub(r_aim, en[0]))
                        if m_next < best_miss:
                            best_v, best_miss = v_next, m_next
                            v_cur = v_next
                        else:
                            v_half = add(v_cur, scale(s_vec, 0.5))
                            eh = _prop_end(v_half)
                            if eh and norm(sub(r_aim, eh[0])) < best_miss:
                                best_v, best_miss = v_half, norm(sub(r_aim, eh[0]))
                                v_cur = v_half
                            else:
                                break
                    dv_vec = sub(best_v, v0_lca)
            dv_mag = norm(dv_vec)
            stage.params["mcc_solved"] = True
            stage.params["mcc_dv_mps"] = round(dv_mag, 3)
            _min_res_m, _max_prop_m, avail_res_m, avail_prop_m = self._plan_propellant_budget_kg(node, mp)
            avail_kg = min(avail_res_m, avail_prop_m)
            if dv_mag < 0.05 or avail_kg <= 1e-9:
                stage.duration_s = 1.0
                stage.thrust_n = 0.0
                mp.progress.stage_elapsed_s = 1.0
                mp.progress.last_epoch_ns = node.epoch_ns
                events.append(self._emit(node.ship_id, node.epoch_ns, "mcc_skipped_on_corridor", {"dv_mps": round(dv_mag, 3)}))
                return {"events": events}
            max_mcc_dv = node.profile.exhaust_velocity_mps * math.log(node.engineering.total_mass_kg / max(1.0, node.engineering.total_mass_kg - avail_kg)) if avail_kg > 0 else 0.0
            eff_dv = min(dv_mag, max(0.0, max_mcc_dv * 0.65))
            fuel_m = propellant_required_kg(node.engineering.total_mass_kg, eff_dv, node.profile.isp_s)
            f_req = max(1.0, self._cap_thrust_to_crew_envelope(node, mp, float(stage.thrust_n)))
            stage.thrust_n = f_req
            dur_s = max(1.0, fuel_m / max(1e-9, f_req / node.profile.exhaust_velocity_mps))
            stage.direction_bci = normalize(dv_vec, fallback=(1.0, 0.0, 0.0))
            stage.direction_mode = "FIXED"
            stage.target_dv_mps = eff_dv
            stage.duration_s = dur_s
            events.append(self._emit(node.ship_id, node.epoch_ns, "mcc_burn_scheduled", {"dv_mps": round(eff_dv, 2), "duration_s": round(dur_s, 1)}))

        step_cap_ns = min(step_end_ns, node.epoch_ns + max(1, int(round(max(0.0, stage.duration_s - mp.progress.stage_elapsed_s) * NS_PER_SECOND))))
        b_out = self._execute_finite_burn_chunk(node, mp, stage, step_cap_ns)
        events.extend(b_out["events"])
        return {"events": events}

    def _execute_low_thrust_steer_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        lca_b = str(stage.params.get("lca_body_id") or self.catalogue.root_body_id)
        tgt_b = str(stage.params.get("target_body_id") or mp.candidate.dest_body_id or "mars")
        t_arr_ns = int(stage.params.get("arrival_epoch_ns", mp.candidate.arrival_epoch_ns))
        t_frame = SOL_ICRF if lca_b == self.catalogue.root_body_id else f"BCI:{lca_b}"
        mu_lca = self.catalogue.bodies[lca_b].gm_m3_s2
        r_nav_t = effective_navigation_radius_m(self.catalogue, tgt_b)

        while node.epoch_ns < step_end_ns and mp.status == "EXECUTING" and not node.engineering.destroyed:
            self.scheduler.maybe_reparent_node(node)
            sv_tgt_local = self.catalogue.frames.transform(
                StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps),
                f"BCI:{tgt_b}",
            )
            d_t = norm(sv_tgt_local.position_m)
            rdot_t = dot(sv_tgt_local.position_m, sv_tgt_local.velocity_mps)
            rel_v_t = norm(sv_tgt_local.velocity_mps)
            if d_t <= 0.75 * r_nav_t and rdot_t < 0.0 and (rel_v_t <= 1_100.0 or d_t <= 0.18 * r_nav_t):
                self.scheduler.reparent_node(node, tgt_b, reason="low_thrust_capture_entry")
                mp.progress.stage_elapsed_s = stage.duration_s
                break

            sv_lca = self.catalogue.frames.transform(
                StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps), t_frame
            )
            a_ship_max = max(1e-5, float(stage.thrust_n) / max(1.0, node.engineering.total_mass_kg))
            t_brake_need_s = rel_v_t / a_ship_max
            dt_sched = (t_arr_ns - node.epoch_ns) / float(NS_PER_SECOND)
            dt_rem = max(43_200.0, dt_sched if dt_sched > 86_400.0 else max(43_200.0, d_t / max(450.0, rel_v_t)))
            t_q_ns = node.epoch_ns + int(round(dt_rem * NS_PER_SECOND))
            sv_tb, _r_t_b, _v_t_b = self._compute_bplane_aim(
                lca_b, tgt_b, stage.params.get("dest_station_id"),
                float(stage.params.get("aim_radius_m", self.catalogue.bodies[tgt_b].radius_m * 2.0)),
                t_q_ns, sv_lca.velocity_mps,
            )
            # Two-phase low-thrust guidance: Lambert intercept + coast in mid-cruise, then ZEM/ZEV braking in final ~110 days
            coast_instead = False
            use_zem_zev = (dt_sched <= 110.0 * 86_400.0) or (d_t <= 25.0 * r_nav_t)
            if use_zem_zev:
                pr_zem = propagate_universal(sv_lca.position_m, sv_lca.velocity_mps, dt_rem, mu_lca)
                if pr_zem.ok:
                    zem = sub(sv_tb, pr_zem.r)
                    zev = sub(_v_t_b, pr_zem.v)
                    a_cmd = sub(scale(zem, 6.0 / (dt_rem * dt_rem)), scale(zev, 2.0 / dt_rem))
                    a_cmd_mag = norm(a_cmd)
                    stage.direction_bci = normalize(a_cmd, fallback=(1.0, 0.0, 0.0))
                    stage.direction_mode = "FIXED"
                    if d_t > 2.5 * r_nav_t and a_cmd_mag < 0.35 * a_ship_max and norm(zem) < 4e8 and norm(zev) < 120.0:
                        coast_instead = True
            else:
                lam = solve_lambert_multi_rev(sv_lca.position_m, sv_tb, dt_rem, mu_lca, prograde=True, max_revs=0)
                if lam:
                    v_des = min(lam, key=lambda b: norm(sub(b.v1_mps, sv_lca.velocity_mps))).v1_mps
                    dv_dir = sub(v_des, sv_lca.velocity_mps)
                    stage.direction_bci = normalize(dv_dir, fallback=(1.0, 0.0, 0.0))
                    stage.direction_mode = "FIXED"
                    coast_instead = norm(dv_dir) < 40.0 and d_t > 4.0 * r_nav_t
            if coast_instead:
                c_end = min(step_end_ns, node.epoch_ns + 43_200 * NS_PER_SECOND)
                dt_c = (c_end - node.epoch_ns) / float(NS_PER_SECOND)
                self.scheduler._advance_single_node(node, c_end, force_numeric=True)
                mp.progress.stage_elapsed_s += dt_c
                mp.progress.last_epoch_ns = node.epoch_ns
                continue
            sub_step_lt = 43_200 if d_t > 5.0 * r_nav_t else (14_400 if d_t > r_nav_t else 3_600)
            if mp.progress.stage_elapsed_s + sub_step_lt >= stage.duration_s - 3600.0 and stage.duration_s < 730.0 * 86_400.0:
                stage.duration_s = min(730.0 * 86_400.0, mp.progress.stage_elapsed_s + sub_step_lt + 20.0 * 86_400.0)
            sub_end = min(step_end_ns, node.epoch_ns + sub_step_lt * NS_PER_SECOND)
            b_out = self._execute_finite_burn_chunk(node, mp, stage, sub_end)
            events.extend(b_out["events"])
        return {"events": events}

    def _execute_dynamic_capture_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        tgt_b = str(stage.params.get("target_body_id") or mp.candidate.dest_body_id or node.primary_body_id)
        dst_st = stage.params.get("dest_station_id")
        arr_mode = str(stage.params.get("arrival_mode", mp.candidate.arrival_mode)).upper()
        body = self.catalogue.bodies[tgt_b]
        mu = body.gm_m3_s2
        r_tgt = max(body.radius_m * 1.25, float(stage.params.get("target_orbit_radius_m", body.radius_m * 1.5)))
        r_nav = effective_navigation_radius_m(self.catalogue, tgt_b)

        while node.epoch_ns < step_end_ns and mp.status == "EXECUTING" and not node.engineering.destroyed:
            t_cur = node.epoch_ns
            if node.primary_body_id != tgt_b:
                sv_chk = self.catalogue.frames.transform(
                    StateVector(node.frame_id, t_cur, node.position_m, node.velocity_mps),
                    f"BCI:{tgt_b}",
                )
                if norm(sv_chk.position_m) <= 0.96 * r_nav:
                    rep = self.scheduler.reparent_node(node, tgt_b, reason="dynamic_capture_reparent")
                    if rep:
                        events.append(self._emit(node.ship_id, t_cur, "primary_body_changed", rep))
                r_vec, v_vec = sv_chk.position_m, sv_chk.velocity_mps
            else:
                r_vec, v_vec = node.position_m, node.velocity_mps

            r_mag = max(body.radius_m * 0.5, norm(r_vec))
            r_hat = normalize(r_vec, fallback=(1.0, 0.0, 0.0))
            if dst_st and dst_st in self.catalogue.stations and self.catalogue.stations[dst_st].parent_body_id == tgt_b:
                sv_st = self.catalogue.station_state_bci(dst_st, t_cur)
                h_des = normalize(cross(sv_st.position_m, sv_st.velocity_mps), fallback=(0.0, 0.0, 1.0))
            else:
                h_des = normalize(cross(r_vec, v_vec), fallback=(0.0, 0.0, 1.0))
            t_hat = normalize(cross(h_des, r_hat), fallback=normalize(v_vec, fallback=(0.0, 1.0, 0.0)))
            v_circ = math.sqrt(mu / r_mag)
            el = orbital_elements(r_vec, v_vec, mu)
            rdot_loc = dot(v_vec, r_hat)

            is_elec = node.profile.family == "ELECTRIC"
            if el.specific_energy_j_kg >= 0.0 or el.eccentricity > 0.45:
                v_rad_lift = (0.28 * v_circ) if r_mag < r_tgt * 1.05 else 0.0
            elif is_elec and abs(r_mag - r_tgt) > 0.18 * r_tgt:
                # Continuous low-thrust spiral down/up to target station orbit without Impulsive Lambert hop
                v_rad_lift = 0.0
            elif (not is_elec) and (arr_mode in ("RENDEZVOUS", "DOCK") and bool(dst_st)) and abs(r_mag - r_tgt) > 0.30 * r_tgt and r_mag <= 0.90 * r_nav:
                # Circularize cleanly at current apo/peri radius once safely inside 0.90 * r_nav, then let Lambert rendezvous bridge to target orbit
                v_rad_lift = 0.0
            else:
                tau_r = max(120.0, r_mag / max(50.0, v_circ))
                v_rad_lift = clamp((r_tgt - r_mag) / tau_r, -0.08 * v_circ, 0.08 * v_circ)
            if is_elec and el.specific_energy_j_kg < 0.0 and abs(r_mag - r_tgt) > 0.18 * r_tgt:
                # Smooth continuous blend with no discontinuous e threshold (avoids bang-bang oscillation).
                orbit_cap_rad = 0.72 * r_nav if arr_mode == "ORBIT" else 1.18 * r_tgt
                if r_mag > orbit_cap_rad:
                    e_blend = clamp((0.85 - el.eccentricity) / 0.25, 0.0, 1.0)
                    r_blend = clamp((r_mag - orbit_cap_rad) / max(1.0, 0.20 * orbit_cap_rad), 0.0, 1.0)
                    sp_w = e_blend * r_blend
                    inward_frac = 0.45 if r_mag > 12.0 * r_tgt else 0.28
                    t_mult = 1.0 - 0.10 * sp_w
                    v_rad_lift = (-inward_frac * v_circ * sp_w) + ((1.0 - sp_w) * v_rad_lift)
                elif arr_mode == "ORBIT":
                    t_mult = 1.0
                    v_rad_lift = 0.0
                else:
                    t_mult = 1.08
                    v_rad_lift = 0.18 * v_circ
            else:
                t_mult = 1.0
            if (el.regime != "RADIAL" and el.periapsis_m < body.radius_m * 1.32) or (r_mag < body.radius_m * 1.50 and rdot_loc < 0.0):
                t_mult = max(t_mult, 1.0)
                v_rad_lift = max(v_rad_lift, max(0.0, -rdot_loc) * 1.15 + 0.55 * v_circ)
            v_des = add(scale(t_hat, v_circ * t_mult), scale(r_hat, v_rad_lift))
            dv_vec = sub(v_des, v_vec)
            dv_mag = norm(dv_vec)

            bound_ok = (
                node.primary_body_id == tgt_b
                and r_mag <= 0.95 * r_nav
                and el.regime in ("CIRCULAR", "ELLIPTIC")
                and el.eccentricity <= 0.14
                and el.periapsis_m > body.radius_m * 1.10
            )
            tol_dv = max(4.0, 0.012 * v_circ) if arr_mode in ("RENDEZVOUS", "DOCK") else max(2.5, 0.008 * v_circ)
            circular_handoff = (
                (not is_elec)
                and bound_ok
                and (arr_mode in ("RENDEZVOUS", "DOCK") and bool(dst_st))
                and el.eccentricity <= 0.10
                and abs(r_mag - r_tgt) > 0.25 * r_tgt
            )
            if circular_handoff or (bound_ok and (dv_mag <= tol_dv or (abs(r_mag - r_tgt) / max(1.0, r_tgt) <= 0.18 and dv_mag <= tol_dv * 2.0))):
                events.append(self._emit(node.ship_id, t_cur, "orbit_captured", {
                    "body_id": tgt_b, "radius_m": round(r_mag, 1), "eccentricity": round(el.eccentricity, 5),
                }))
                mp.progress.stage_elapsed_s = stage.duration_s
                break
            if is_elec and mp.progress.stage_elapsed_s + 3_600.0 >= stage.duration_s and stage.duration_s < 180.0 * 86_400.0:
                stage.duration_s = min(180.0 * 86_400.0, stage.duration_s + 30.0 * 86_400.0)

            t_orb_s = 2.0 * math.pi * math.sqrt((r_mag ** 3) / max(1.0, mu))
            if node.profile.family == "ELECTRIC":
                sub_s = min(3600.0, max(30.0, 0.20 * t_orb_s))
            else:
                sub_cap = 900.0 if r_mag > 4.0 * body.radius_m else (180.0 if dv_mag > tol_dv * 4.0 else 30.0)
                sub_s = min(sub_cap, max(5.0, 0.03 * t_orb_s))
            t_nxt = min(step_end_ns, t_cur + max(1, int(round(sub_s * NS_PER_SECOND))))
            dt_s = (t_nxt - t_cur) / float(NS_PER_SECOND)
            if dt_s <= 0.0:
                break

            m0 = node.engineering.total_mass_kg
            f_req = min(float(stage.thrust_n), (dv_mag / max(dt_s, 1.0)) * m0)
            f_req = self._cap_thrust_to_crew_envelope(node, mp, f_req, dt_s=dt_s)
            u_dir = normalize(dv_vec, fallback=scale(normalize(v_vec), -1.0))
            if self._maybe_slew_before_burn(node, mp, f_req, u_dir, t_cur, step_end_ns, events, count_stage_elapsed=True):
                continue
            clamped = self._clamp_burn_step_to_budget(node, mp, t_cur, t_nxt, f_req, events)
            if clamped is None:
                break
            t_nxt, dt_s, spend_cap_kg = clamped

            eng_out = advance_engineering_interval(
                node.engineering, dt_s, requested_thrust_n=f_req, profile=node.profile,
                external_heat_w=node.external_heat_w, max_main_fuel_spend_kg=spend_cap_kg,
                enforce_crew_g_limit=True,
            )
            f_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
            mdot = eng_out.consumed_main_fuel_kg / max(1e-12, dt_s)

            def _cap_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_cur + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_eff <= 0.0:
                    return ag
                return add(ag, scale(u_dir, f_eff / max(1.0, m0 - mdot * t)))

            if node.profile.family == "ELECTRIC":
                rk = propagate_numeric_adaptive(node.position_m, node.velocity_mps, 0.0, dt_s, _cap_acc, rtol=1e-6, atol_pos=1.0, atol_vel=1e-3)
            else:
                rk = propagate_numeric_adaptive(node.position_m, node.velocity_mps, 0.0, dt_s, _cap_acc, rtol=1e-9, atol_pos=1e-4, atol_vel=1e-7)
            if not rk.ok or not check_non_relativistic(norm(rk.v)):
                mp.status = "HOLDING"
                mp.progress.phase = "HOLDING"
                mp.progress.suspended_reason = f"capture_prop_error:{rk.reason}"
                break

            node.position_m = rk.r
            node.velocity_mps = rk.v
            node.q_wxyz = _direction_to_quat(u_dir)
            node.epoch_ns = t_nxt
            node.fidelity = "POWERED"
            node.last_delivered_thrust_n = float(f_eff)
            mp.progress.stage_elapsed_s += dt_s
            mp.progress.last_epoch_ns = t_nxt
            mp.progress.delivered_impulse_n_s += eng_out.delivered_impulse_n_s
            mp.progress.consumed_propellant_kg += eng_out.consumed_main_fuel_kg
            self.scheduler._apply_eng_events(node, t_nxt, eng_out.events)
            for ev in eng_out.events:
                events.append(self._emit(node.ship_id, t_nxt, ev["kind"], ev))
            if self._check_post_burn_limits(node, mp, t_nxt, events):
                break
            if mp.progress.stage_elapsed_s >= stage.duration_s - 1e-6 and mp.status == "EXECUTING":
                if stage.duration_s < 86_400.0 * 14.0:
                    stage.duration_s += max(120.0, sub_s * 20.0)
        return {"events": events}

    def _execute_interplanetary_rendezvous_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
        *,
        stop_at_orbit: bool = False,
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Bridge from interplanetary capture orbit (incl. moon hops & phasing transfers) into orbit or terminal docking."""
        events: list[dict[str, Any]] = []
        st_id = str(stage.target_station_id or "")
        b_id = str(stage.target_berth_id or "")
        st_dest = self.catalogue.stations.get(st_id)
        dst_body = str(stage.params.get("target_body_id") or (st_dest.parent_body_id if st_dest is not None else node.primary_body_id))

        zero_advance_turns = 0
        last_rv_epoch_ns = int(node.epoch_ns)
        while node.epoch_ns < step_end_ns and mp.status == "EXECUTING" and not node.engineering.destroyed:
            if int(node.epoch_ns) > last_rv_epoch_ns:
                last_rv_epoch_ns = int(node.epoch_ns)
                zero_advance_turns = 0
            else:
                zero_advance_turns += 1
                if zero_advance_turns > 16:
                    break
            hop = str(stage.params.get("hop_state", ""))

            if node.primary_body_id != dst_body and hop != "terminal":
                parent_planet = self.catalogue.bodies[dst_body].parent_id or self.catalogue.root_body_id
                if node.primary_body_id == parent_planet:
                    if not hop or hop == "plan_hop":
                        mu_p = self.catalogue.bodies[parent_planet].gm_m3_s2
                        moon_r = self.catalogue.bodies[dst_body].elements.a_m if self.catalogue.bodies[dst_body].elements else 4e8
                        ship_r = max(1e5, norm(node.position_m))
                        t_hop_s = max(1800.0, math.pi * math.sqrt(((0.5 * (ship_r + moon_r)) ** 3) / max(1.0, mu_p)))
                        best_br = None
                        best_dv = math.inf
                        for mul in (0.6, 0.85, 1.0, 1.25):
                            dt_h = t_hop_s * mul
                            m_rv = self.catalogue.body_state_parent_bci(dst_body, node.epoch_ns + int(round(dt_h * NS_PER_SECOND)))
                            for pf_h in (True, False):
                                sol = solve_lambert_universal(node.position_m, m_rv[0], dt_h, mu_p, prograde=pf_h)
                                if sol.ok:
                                    el_h = orbital_elements(node.position_m, sol.v1_mps, mu_p)
                                    if el_h.regime != "RADIAL" and el_h.periapsis_m <= self.catalogue.bodies[parent_planet].radius_m * 1.10:
                                        continue
                                    dv_h = norm(sub(sol.v1_mps, node.velocity_mps))
                                    if dv_h < best_dv:
                                        best_dv = dv_h
                                        best_br = (dt_h, sol.v1_mps)
                        if best_br is not None:
                            dt_h, v1_h = best_br
                            dv_vec = sub(v1_h, node.velocity_mps)
                            dv_mag = norm(dv_vec)
                            stage.params["hop_state"] = "coast_to_moon"
                            stage.params["hop_arr_ns"] = str(node.epoch_ns + int(round(dt_h * NS_PER_SECOND)))
                            fuel_h = propellant_required_kg(node.engineering.total_mass_kg, dv_mag, node.profile.isp_s)
                            f_hop_use = max(1.0, self._cap_thrust_to_crew_envelope(node, mp, float(stage.thrust_n)))
                            dur_h = max(1.0, fuel_h / max(1e-9, f_hop_use / node.profile.exhaust_velocity_mps))
                            if stop_at_orbit:
                                stage.duration_s = min(30.0 * 86_400.0, max(stage.duration_s, mp.progress.stage_elapsed_s + dur_h + dt_h + 43_200.0))
                            tmp_stage = ManoeuvreStage(
                                sequence=stage.sequence, manoeuvre_id=stage.manoeuvre_id + "_hop", kind="BURN",
                                earliest_ns=node.epoch_ns, latest_ns=node.epoch_ns + int(round((dur_h + 15.0) * NS_PER_SECOND)),
                                duration_s=dur_h, thrust_n=f_hop_use,
                                direction_bci=normalize(dv_vec, fallback=(1.0, 0.0, 0.0)), direction_mode="FIXED",
                            )
                            b_res = self._execute_finite_burn_chunk(node, mp, tmp_stage, min(step_end_ns, tmp_stage.latest_ns))
                            events.extend(b_res["events"])
                            if mp.status != "EXECUTING":
                                break
                            continue
                    elif hop == "coast_to_moon":
                        r_nav_m = effective_navigation_radius_m(self.catalogue, dst_body)
                        sv_m = self.catalogue.frames.transform(
                            StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps),
                            f"BCI:{dst_body}",
                        )
                        if norm(sv_m.position_m) <= r_nav_m * 0.92:
                            self.scheduler.reparent_node(node, dst_body, reason="moon_hop_hill_entry")
                            stage.params["hop_state"] = "capture_moon"
                            continue
                        sub_end = min(step_end_ns, node.epoch_ns + 1800 * NS_PER_SECOND)
                        dt_sub = (sub_end - node.epoch_ns) / float(NS_PER_SECOND)
                        self.scheduler._advance_single_node(node, sub_end)
                        mp.progress.stage_elapsed_s += dt_sub
                        mp.progress.last_epoch_ns = node.epoch_ns
                        sv_m2 = self.catalogue.frames.transform(
                            StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps),
                            f"BCI:{dst_body}",
                        )
                        if norm(sv_m2.position_m) <= r_nav_m * 0.92:
                            self.scheduler.reparent_node(node, dst_body, reason="moon_hop_hill_entry")
                            stage.params["hop_state"] = "capture_moon"
                        elif stop_at_orbit:
                            # If overshot coast window without Hill entry, re-solve moon hop leg cleanly
                            hop_arr_ns = int(stage.params.get("hop_arr_ns") or 0)
                            if hop_arr_ns and node.epoch_ns >= hop_arr_ns + 7200 * NS_PER_SECOND:
                                stage.params["hop_state"] = "plan_hop"
                            elif mp.progress.stage_elapsed_s >= stage.duration_s - 3600.0 and stage.duration_s < 30.0 * 86_400.0:
                                stage.duration_s = min(30.0 * 86_400.0, stage.duration_s + 86_400.0)
                        continue
                sv_dst_chk_rv = self.catalogue.frames.transform(
                    StateVector(node.frame_id, node.epoch_ns, node.position_m, node.velocity_mps),
                    f"BCI:{dst_body}",
                )
                r_nav_dst_rv = effective_navigation_radius_m(self.catalogue, dst_body)
                if norm(sv_dst_chk_rv.position_m) <= 1.05 * r_nav_dst_rv:
                    rep_rv = self.scheduler.reparent_node(node, dst_body, reason="rendezvous_frame_switch")
                    if rep_rv:
                        events.append(self._emit(node.ship_id, node.epoch_ns, "primary_body_changed", rep_rv))
                    stage.params["hop_state"] = "capture_moon"
                    continue
                mp.status = "HOLDING"
                mp.progress.phase = "HOLDING"
                mp.progress.suspended_reason = "outside_destination_soi"
                node.last_delivered_thrust_n = 0.0
                events.append(self._emit(node.ship_id, node.epoch_ns, "plan_held_outside_soi", {
                    "plan_id": mp.candidate.plan_id,
                    "target_body_id": dst_body,
                    "distance_m": round(norm(sv_dst_chk_rv.position_m), 2),
                    "navigation_radius_m": round(r_nav_dst_rv, 2),
                }))
                break

            if hop == "capture_moon":
                r_orb_tgt = float(
                    stage.params.get(
                        "target_orbit_radius_m",
                        st_dest.elements.a_m if st_dest is not None else self.catalogue.bodies[dst_body].radius_m * 1.5,
                    )
                )
                cap_st = ManoeuvreStage(
                    sequence=stage.sequence, manoeuvre_id=stage.manoeuvre_id + "_mcap", kind="INSERT",
                    earliest_ns=node.epoch_ns, latest_ns=node.epoch_ns + 7200 * NS_PER_SECOND,
                    duration_s=7200.0, thrust_n=stage.thrust_n,
                    params={
                        "mode": "dynamic_capture", "target_body_id": dst_body,
                        "dest_station_id": st_id or None, "target_orbit_radius_m": r_orb_tgt,
                        "arrival_mode": "ORBIT" if stop_at_orbit else "RENDEZVOUS",
                    },
                )
                cap_res = self._execute_dynamic_capture_chunk(node, mp, cap_st, step_end_ns)
                events.extend(cap_res["events"])
                if mp.status != "EXECUTING":
                    break
                mu_m = self.catalogue.bodies[dst_body].gm_m3_s2
                el_m = orbital_elements(node.position_m, node.velocity_mps, mu_m)
                if el_m.regime in ("CIRCULAR", "ELLIPTIC") and el_m.eccentricity <= 0.14:
                    if stop_at_orbit or st_dest is None:
                        return True, events
                    stage.params["hop_state"] = "local_phase"
                elif stop_at_orbit and mp.progress.stage_elapsed_s >= stage.duration_s - 1800.0 and stage.duration_s < 30.0 * 86_400.0:
                    stage.duration_s = min(30.0 * 86_400.0, stage.duration_s + 14_400.0)
                continue

            if stop_at_orbit or st_dest is None:
                mu_d = self.catalogue.bodies[dst_body].gm_m3_s2
                if node.primary_body_id == dst_body:
                    el_d = orbital_elements(node.position_m, node.velocity_mps, mu_d)
                    if el_d.regime in ("CIRCULAR", "ELLIPTIC") and el_d.eccentricity <= 0.14:
                        return True, events
                    stage.params["hop_state"] = "capture_moon"
                    continue
                stage.params["hop_state"] = "plan_hop"
                continue

            ps = self.catalogue.port_state_bci(st_id, b_id, node.epoch_ns)
            dist_p = norm(sub(node.position_m, ps.position_m))
            vrel_p = norm(sub(node.velocity_mps, ps.velocity_mps))
            if ((dist_p <= 12_000.0 and vrel_p <= 60.0) or (dist_p <= 2_500.0 and vrel_p <= 120.0)) and dist_p <= 25_000.0:
                stage.params["hop_state"] = "terminal"
                return self._execute_rendezvous_chunk(node, mp, stage, step_end_ns)
            if hop == "terminal" and dist_p <= 25_000.0 and vrel_p <= 200.0:
                return self._execute_rendezvous_chunk(node, mp, stage, step_end_ns)

            phase_leg = stage.params.get("phase_leg")
            if not isinstance(phase_leg, dict):
                mu_loc = self.catalogue.bodies[dst_body].gm_m3_s2
                r_orb = self.catalogue.bodies[dst_body].radius_m
                r_ship_cur = max(r_orb, norm(node.position_m))
                a_trans = 0.5 * (r_ship_cur + st_dest.elements.a_m)
                t_hoh_loc = math.pi * math.sqrt((a_trans ** 3) / max(1.0, mu_loc))
                best_sol = None
                cand_tofs = [max(300.0, t_hoh_loc * (0.25 + 0.12 * k)) for k in range(1, 14)]
                if dist_p < 0.35 * st_dest.elements.a_m and dist_p < 500_000.0:
                    cand_tofs = [min(max(240.0, dist_p / s), max(360.0, t_hoh_loc * 0.6)) for s in (120.0, 220.0, 380.0, 650.0)] + [max(180.0, t_hoh_loc * f) for f in (0.04, 0.08, 0.15, 0.25)]
                is_brach_rv = str(stage.params.get("mode", "")) == "brachistochrone_rendezvous"
                peri_clear_mul = 1.015 if (is_brach_rv and st_dest is not None and st_dest.elements.a_m < r_orb * 1.12) else 1.04
                for tof_loc in cand_tofs:
                    t_arr_l = node.epoch_ns + int(round(tof_loc * NS_PER_SECOND))
                    if t_arr_l >= self.catalogue.validity_end_ns:
                        continue
                    ps_a = self.catalogue.port_state_bci(st_id, b_id, t_arr_l)
                    for prog_flag in (True, False):
                        sol_l = solve_lambert_universal(node.position_m, ps_a.position_m, tof_loc, mu_loc, prograde=prog_flag)
                        if not sol_l.ok:
                            continue
                        el_l = orbital_elements(node.position_m, sol_l.v1_mps, mu_loc)
                        if el_l.periapsis_m <= r_orb * peri_clear_mul:
                            continue
                        if is_brach_rv:
                            h_now_l = cross(node.position_m, node.velocity_mps)
                            h_new_l = cross(node.position_m, sol_l.v1_mps)
                            if norm(h_now_l) > 1e-3 and norm(h_new_l) > 1e-3 and dot(h_now_l, h_new_l) <= 0.0:
                                continue
                        dv_tot_l = norm(sub(sol_l.v1_mps, node.velocity_mps)) + norm(sub(ps_a.velocity_mps, sol_l.v2_mps))
                        if best_sol is None or dv_tot_l < best_sol[0]:
                            best_sol = (dv_tot_l, tof_loc, t_arr_l, sol_l.v1_mps, ps_a.velocity_mps, sol_l.v2_mps, prog_flag)
                if best_sol is not None:
                    _, tof_loc_b, t_arr_l, v1_l, _vp_a, _v2_l, prog_use = best_sol
                    dv1_l = sub(v1_l, node.velocity_mps)
                    dv1_mag = norm(dv1_l)
                    f_l = max(1.0, self._cap_thrust_to_crew_envelope(node, mp, float(stage.thrust_n)))
                    fuel1 = propellant_required_kg(node.engineering.total_mass_kg, dv1_mag, node.profile.isp_s)
                    dur1 = max(1.0, fuel1 / max(1e-9, f_l / node.profile.exhaust_velocity_mps))
                    if is_brach_rv:
                        stage.duration_s = min(7.0 * 86_400.0, max(stage.duration_s, mp.progress.stage_elapsed_s + dur1 + tof_loc_b + 7200.0))
                    else:
                        stage.duration_s = max(stage.duration_s, dur1 + tof_loc_b + 7200.0)
                    stage.params["phase_leg"] = {
                        "state": "burn1",
                        "burn1_end_ns": str(node.epoch_ns + int(round((dur1 + 20.0) * NS_PER_SECOND))),
                        "coast_end_ns": str(t_arr_l),
                        "target_v1": [round(x, 6) for x in v1_l],
                        "dir1": [round(x, 8) for x in normalize(dv1_l, fallback=(1.0, 0.0, 0.0))],
                        "dv2_est": round(norm(sub(_vp_a, _v2_l)), 3),
                        "prograde": bool(prog_use),
                        "corr_count": 0,
                        "hops": int(stage.params.get("phase_hops", 0)) + 1,
                    }
                    stage.params["phase_hops"] = int(stage.params.get("phase_hops", 0)) + 1
                elif dist_p > 25_000.0 and str(stage.params.get("mode", "")) == "brachistochrone_rendezvous":
                    # Never drop into low-speed terminal collar hover far from a tight LEO station; re-circularize first!
                    stage.params["hop_state"] = "capture_moon"
                    continue
                else:
                    stage.params["hop_state"] = "terminal"
                    return self._execute_rendezvous_chunk(node, mp, stage, step_end_ns)

            leg = stage.params["phase_leg"]
            l_st = str(leg["state"])
            if l_st == "burn1":
                b1_end = int(leg["burn1_end_ns"])
                if node.epoch_ns < b1_end:
                    # Closed-loop burn toward target departure velocity
                    v1_tgt = tuple(float(x) for x in (leg.get("target_v1") or [0.0, 0.0, 0.0]))
                    dv_rem_v = sub(v1_tgt, node.velocity_mps)
                    if leg.get("target_v1") and norm(dv_rem_v) <= max(2.0, 0.015 * norm(v1_tgt)):
                        leg["state"] = "coast"
                        continue
                    dir_b = normalize(dv_rem_v, fallback=tuple(float(x) for x in leg["dir1"])) if leg.get("target_v1") else tuple(float(x) for x in leg["dir1"])
                    m_now = max(1.0, node.engineering.total_mass_kg)
                    f_nom_b1 = max(1.0, self._cap_thrust_to_crew_envelope(node, mp, float(stage.thrust_n)))
                    raw_rem_b = norm(dv_rem_v) * m_now / f_nom_b1
                    rem_b = max(1.0, raw_rem_b)
                    f_use_b1 = f_nom_b1 if raw_rem_b >= 1.0 else max(1.0, norm(dv_rem_v) * m_now / rem_b)
                    if self._maybe_slew_before_burn(node, mp, f_use_b1, dir_b, node.epoch_ns, step_end_ns, events, count_stage_elapsed=True):
                        continue
                    b1_cap = min(step_end_ns, node.epoch_ns + max(1, int(round(min(rem_b, 300.0) * NS_PER_SECOND))))
                    tmp_b = ManoeuvreStage(
                        sequence=stage.sequence, manoeuvre_id=stage.manoeuvre_id + "_p1", kind="BURN",
                        earliest_ns=node.epoch_ns, latest_ns=b1_cap,
                        duration_s=max(1.0, (b1_cap - node.epoch_ns) / float(NS_PER_SECOND)),
                        thrust_n=f_use_b1,
                        direction_bci=dir_b,
                        direction_mode="FIXED",
                    )
                    res_p1 = self._execute_finite_burn_chunk(node, mp, tmp_b, b1_cap)
                    events.extend(res_p1["events"])
                    if mp.status != "EXECUTING":
                        break
                if node.epoch_ns >= b1_end:
                    leg["state"] = "coast"
            elif l_st == "coast":
                c_end = int(leg["coast_end_ns"])
                if node.epoch_ns < c_end:
                    # Two-stage closed-loop Lambert verniers along coast (mid-leg & final approach)
                    rem_s = (c_end - node.epoch_ns) / float(NS_PER_SECOND)
                    total_c = max(200.0, (c_end - int(leg["burn1_end_ns"])) / float(NS_PER_SECOND))
                    cc = int(leg.get("corr_count", 0))
                    want_corr = (
                        (cc == 0 and 120.0 < rem_s <= 0.68 * total_c)
                        or (cc == 1 and 90.0 < rem_s <= min(3_600.0, 0.30 * total_c))
                        or (cc == 2 and 45.0 < rem_s <= min(900.0, 0.14 * total_c))
                        or (cc == 3 and 30.0 < rem_s <= 240.0)
                    )
                    if want_corr:
                        mu_loc = self.catalogue.bodies[dst_body].gm_m3_s2
                        ps_arr = self.catalogue.port_state_bci(st_id, b_id, c_end)
                        r_orb_c = self.catalogue.bodies[dst_body].radius_m
                        sol_c = None
                        best_cdv = math.inf
                        is_brach_c = str(stage.params.get("mode", "")) == "brachistochrone_rendezvous"
                        peri_c_mul = 1.015 if (is_brach_c and st_dest is not None and st_dest.elements.a_m < r_orb_c * 1.12) else 1.03
                        for pf in (bool(leg.get("prograde", True)), not bool(leg.get("prograde", True))):
                            sc_try = solve_lambert_universal(node.position_m, ps_arr.position_m, rem_s, mu_loc, prograde=pf)
                            if not sc_try.ok:
                                continue
                            el_c = orbital_elements(node.position_m, sc_try.v1_mps, mu_loc)
                            if el_c.regime != "RADIAL" and el_c.periapsis_m <= r_orb_c * peri_c_mul:
                                continue
                            if is_brach_c:
                                h_now_c = cross(node.position_m, node.velocity_mps)
                                h_new_c = cross(node.position_m, sc_try.v1_mps)
                                if norm(h_now_c) > 1e-3 and norm(h_new_c) > 1e-3 and dot(h_now_c, h_new_c) <= 0.0:
                                    continue
                            dv_t = norm(sub(sc_try.v1_mps, node.velocity_mps))
                            if dv_t < best_cdv:
                                best_cdv = dv_t
                                sol_c = sc_try
                        if sol_c is not None and 1.0 < best_cdv < 2500.0:
                            dv_corr = sub(sol_c.v1_mps, node.velocity_mps)
                            dv_cm = best_cdv
                            f_c = max(1.0, self._cap_thrust_to_crew_envelope(node, mp, float(stage.thrust_n)))
                            fuel_c = propellant_required_kg(node.engineering.total_mass_kg, dv_cm, node.profile.isp_s)
                            raw_dur_c = fuel_c / max(1e-9, f_c / node.profile.exhaust_velocity_mps)
                            dur_c = max(1.0, min(rem_s * 0.25, raw_dur_c))
                            f_use_c = f_c if raw_dur_c >= 1.0 else max(1.0, dv_cm * node.engineering.total_mass_kg / dur_c)
                            dir_c = normalize(dv_corr, fallback=(1.0, 0.0, 0.0))
                            if self._maybe_slew_before_burn(node, mp, f_use_c, dir_c, node.epoch_ns, step_end_ns, events, count_stage_elapsed=True):
                                continue
                            c_b_end = min(step_end_ns, node.epoch_ns + max(1, int(round(dur_c * NS_PER_SECOND))))
                            tmp_c = ManoeuvreStage(
                                sequence=stage.sequence, manoeuvre_id=stage.manoeuvre_id + "_pc", kind="BURN",
                                earliest_ns=node.epoch_ns, latest_ns=c_b_end,
                                duration_s=max(1.0, (c_b_end - node.epoch_ns) / float(NS_PER_SECOND)),
                                thrust_n=f_use_c,
                                direction_bci=dir_c,
                                direction_mode="FIXED",
                            )
                            res_pc = self._execute_finite_burn_chunk(node, mp, tmp_c, c_b_end)
                            events.extend(res_pc["events"])
                            if mp.status != "EXECUTING":
                                break
                        leg["corr_count"] = cc + 1
                        continue
                    nxt_c = min(step_end_ns, c_end)
                    if cc == 0 and total_c > 300.0:
                        t_gate1 = c_end - int(round(0.62 * total_c * NS_PER_SECOND))
                        if t_gate1 > node.epoch_ns:
                            nxt_c = min(nxt_c, t_gate1)
                    elif cc == 1 and total_c > 300.0:
                        t_gate2 = c_end - int(round(min(3_200.0, 0.26 * total_c) * NS_PER_SECOND))
                        if t_gate2 > node.epoch_ns:
                            nxt_c = min(nxt_c, t_gate2)
                    elif cc == 2 and total_c > 240.0:
                        t_gate3 = c_end - int(round(min(720.0, 0.11 * total_c) * NS_PER_SECOND))
                        if t_gate3 > node.epoch_ns:
                            nxt_c = min(nxt_c, t_gate3)
                    elif cc == 3 and total_c > 180.0:
                        t_gate4 = c_end - int(round(180.0 * NS_PER_SECOND))
                        if t_gate4 > node.epoch_ns:
                            nxt_c = min(nxt_c, t_gate4)
                    dv2_est_c = float(leg.get("dv2_est", 0.0))
                    a_br_c = max(0.05, self._cap_thrust_to_crew_envelope(node, mp, float(stage.thrust_n)) / max(1.0, node.engineering.total_mass_kg))
                    t_lead_s = min(0.30 * total_c, 0.50 * (dv2_est_c / a_br_c)) if dv2_est_c > 80.0 else 0.0
                    if t_lead_s > 15.0:
                        t_lead_gate = c_end - int(round(t_lead_s * NS_PER_SECOND))
                        if t_lead_gate > node.epoch_ns:
                            nxt_c = min(nxt_c, t_lead_gate)
                    dt_c = (nxt_c - node.epoch_ns) / float(NS_PER_SECOND)
                    self.scheduler._advance_single_node(node, nxt_c)
                    mp.progress.stage_elapsed_s += dt_c
                    mp.progress.last_epoch_ns = node.epoch_ns
                ps_c = self.catalogue.port_state_bci(st_id, b_id, node.epoch_ns)
                d_cur = norm(sub(node.position_m, ps_c.position_m))
                rem_after_s = (c_end - node.epoch_ns) / float(NS_PER_SECOND)
                dv2_est_after = float(leg.get("dv2_est", 0.0))
                a_br_after = max(0.05, self._cap_thrust_to_crew_envelope(node, mp, float(stage.thrust_n)) / max(1.0, node.engineering.total_mass_kg))
                lead_trig_s = min(0.30 * max(200.0, (c_end - int(leg["burn1_end_ns"])) / float(NS_PER_SECOND)), 0.50 * (dv2_est_after / a_br_after)) if dv2_est_after > 80.0 else 0.0
                if node.epoch_ns >= c_end or d_cur <= 3_500.0 or (lead_trig_s > 15.0 and rem_after_s <= lead_trig_s + 1.0):
                    if node.epoch_ns >= c_end and d_cur > 15_000.0 and int(leg.get("hops", 1)) < (10 if d_cur > 150_000.0 else 6):
                        stage.params.pop("phase_leg", None)
                        continue
                    if node.epoch_ns >= c_end and d_cur > 150_000.0:
                        mp.status = "HOLDING"
                        mp.progress.phase = "HOLDING"
                        mp.progress.suspended_reason = "rendezvous_corridor_missed"
                        break
                    leg["state"] = "brake"
            elif l_st == "brake":
                ps_b = self.catalogue.port_state_bci(st_id, b_id, node.epoch_ns)
                d_br = norm(sub(node.position_m, ps_b.position_m))
                dv_match = sub(ps_b.velocity_mps, node.velocity_mps)
                dvm = norm(dv_match)
                if dvm <= 25.0:
                    if d_br <= 25_000.0:
                        stage.params["hop_state"] = "terminal"
                        stage.params.pop("phase_leg", None)
                        return self._execute_rendezvous_chunk(node, mp, stage, step_end_ns)
                    if int(leg.get("hops", 1)) >= 8:
                        mp.status = "HOLDING"
                        mp.progress.phase = "HOLDING"
                        mp.progress.suspended_reason = "rendezvous_corridor_missed"
                        break
                    stage.params.pop("phase_leg", None)
                    continue
                if d_br > 150_000.0 and dvm > 250.0 and node.epoch_ns >= int(leg["coast_end_ns"]):
                    # Finite arrival burn drifted too far from fast-orbiting station -> safely re-circularize & re-phase
                    mu_b_chk = self.catalogue.bodies[dst_body].gm_m3_s2
                    r_b_chk = self.catalogue.bodies[dst_body].radius_m
                    el_b_chk = orbital_elements(node.position_m, node.velocity_mps, mu_b_chk)
                    stage.params.pop("phase_leg", None)
                    if el_b_chk.regime not in ("CIRCULAR", "ELLIPTIC") or el_b_chk.eccentricity > 0.20 or el_b_chk.periapsis_m < r_b_chk * 1.08:
                        stage.params["hop_state"] = "capture_moon"
                    else:
                        stage.params["hop_state"] = "local_phase"
                    continue
                f_br = max(1.0, self._cap_thrust_to_crew_envelope(node, mp, float(stage.thrust_n)))
                raw_dt_br = dvm * node.engineering.total_mass_kg / f_br
                dt_br = min(30.0, max(1.0, raw_dt_br))
                f_use_br = f_br if raw_dt_br >= 1.0 else max(1.0, dvm * node.engineering.total_mass_kg / dt_br)
                dir_br = normalize(dv_match, fallback=(1.0, 0.0, 0.0))
                if self._maybe_slew_before_burn(node, mp, f_use_br, dir_br, node.epoch_ns, step_end_ns, events, count_stage_elapsed=True):
                    continue
                br_end = min(step_end_ns, node.epoch_ns + max(1, int(round(dt_br * NS_PER_SECOND))))
                tmp_br = ManoeuvreStage(
                    sequence=stage.sequence, manoeuvre_id=stage.manoeuvre_id + "_p2", kind="BURN",
                    earliest_ns=node.epoch_ns, latest_ns=br_end,
                    duration_s=max(1.0, (br_end - node.epoch_ns) / float(NS_PER_SECOND)),
                    thrust_n=f_use_br,
                    direction_bci=dir_br,
                    direction_mode="FIXED",
                )
                res_br = self._execute_finite_burn_chunk(node, mp, tmp_br, br_end)
                events.extend(res_br["events"])
                if mp.status != "EXECUTING":
                    break
            else:
                stage.params["hop_state"] = "terminal"
                return self._execute_rendezvous_chunk(node, mp, stage, step_end_ns)

        if mp.status != "EXECUTING":
            return False, events
        if stop_at_orbit or st_dest is None:
            el_fin = orbital_elements(node.position_m, node.velocity_mps, self.catalogue.bodies[dst_body].gm_m3_s2)
            return (not node.engineering.destroyed) and node.primary_body_id == dst_body and el_fin.regime in ("CIRCULAR", "ELLIPTIC") and el_fin.eccentricity <= 0.14, events
        ps_end = self.catalogue.port_state_bci(st_id, b_id, node.epoch_ns)
        arrived = (not node.engineering.destroyed) and self._rendezvous_ready(node, ps_end, next(p for p in st_dest.ports if p.berth_id == b_id))
        return arrived, events

    def _estimate_live_eta_s(self, node: HybridShipNode, mp: ManagedFlightPlan) -> float:
        """Compute dynamic, stage-aware nominal ETA (seconds) without conflating conservative timeout windows."""
        cand = mp.candidate
        now_ns = int(node.epoch_ns)
        if mp.status in ("APPROVED", "QUEUED"):
            wait_s = max(0.0, (int(cand.depart_epoch_ns) - now_ns) / float(NS_PER_SECOND))
            nom_arr = int(cand.nominal_arrival_epoch_ns) if cand.nominal_arrival_epoch_ns is not None else int(cand.arrival_epoch_ns)
            nom_dur = max(0.0, (nom_arr - int(cand.depart_epoch_ns)) / float(NS_PER_SECOND))
            return max(0.0, wait_s + nom_dur)

        stages = cand.stages
        seq = int(mp.progress.sequence)
        if seq >= len(stages):
            return 0.0

        same_body = (str(cand.dest_body_id or cand.primary_body_id) == str(cand.primary_body_id))

        def _stage_nominal_s(st: ManoeuvreStage) -> float:
            if st.kind == "DOCK":
                return 1.0
            if st.kind == "RENDEZVOUS":
                nom = st.params.get("nominal_duration_s") if st.params else None
                if nom is not None:
                    return max(1.0, float(nom))
                return min(float(st.duration_s), 60.0 if same_body else 3_600.0)
            return max(0.0, float(st.duration_s))

        cur_st = stages[seq]
        rem_stage_s = max(0.0, float(cur_st.duration_s) - float(mp.progress.stage_elapsed_s))
        cur_rem = rem_stage_s
        if cur_st.kind == "DOCK":
            cur_rem = 1.0
        elif cur_st.kind == "RENDEZVOUS":
            st_id = cur_st.target_station_id or cand.dest_station_id
            b_id = cur_st.target_berth_id or cand.dest_berth_id
            dst_b = str((cur_st.params or {}).get("target_body_id") or cand.dest_body_id or node.primary_body_id)
            if st_id and str(st_id) in self.catalogue.stations and node.primary_body_id == dst_b:
                st_obj = self.catalogue.stations[str(st_id)]
                if not b_id or not any(p.berth_id == b_id for p in st_obj.ports):
                    b_id = st_obj.ports[0].berth_id if st_obj.ports else None
                if b_id:
                    ps = self.catalogue.port_state_bci(str(st_id), str(b_id), now_ns)
                    rel_p = sub(ps.position_m, node.position_m)
                    d_port = norm(rel_p)
                    rel_v = sub(node.velocity_mps, ps.velocity_mps)
                    v_rel = norm(rel_v)
                    v_close = dot(rel_p, rel_v) / max(1e-6, d_port)
                    if d_port <= 25.0:
                        cur_rem = clamp(d_port / max(0.35, v_close, v_rel * 0.5) + 1.0, 0.5, 12.0)
                    elif d_port <= 15_000.0:
                        a_rv = max(0.15, float(cur_st.thrust_n or 2_000.0) / max(1.0, node.engineering.total_mass_kg))
                        v_est = max(v_close, min(40.0, max(2.0, math.sqrt(2.0 * a_rv * d_port) * 0.35)))
                        cur_rem = min(rem_stage_s, d_port / max(0.5, v_est) + 12.0)
                    else:
                        cur_rem = min(rem_stage_s, max(120.0, min(_stage_nominal_s(cur_st), d_port / max(50.0, v_rel) + 600.0)))
                else:
                    cur_rem = min(rem_stage_s, _stage_nominal_s(cur_st))
            else:
                cur_rem = min(rem_stage_s, _stage_nominal_s(cur_st))
        elif cur_st.kind == "BURN" and (cur_st.params or {}).get("mode") == "brachistochrone_brake" and rem_stage_s <= 1.0:
            # If braking ran slightly beyond nominal duration, estimate live stopping tail rather than 0.0
            st_id = cur_st.target_station_id or cand.dest_station_id
            b_id = cur_st.target_berth_id or cand.dest_berth_id
            dst_b = str((cur_st.params or {}).get("target_body_id") or cand.dest_body_id or node.primary_body_id)
            if st_id and str(st_id) in self.catalogue.stations and node.primary_body_id == dst_b:
                st_obj = self.catalogue.stations[str(st_id)]
                b_use = b_id if (b_id and any(p.berth_id == b_id for p in st_obj.ports)) else st_obj.ports[0].berth_id
                ps = self.catalogue.port_state_bci(str(st_id), b_use, now_ns)
                v_rel = norm(sub(node.velocity_mps, ps.velocity_mps))
                a_brk = max(0.5, float(cand.accel_g or 0.3) * G0_MPS2)
                cur_rem = max(1.0, v_rel / a_brk)

        tail_s = sum(_stage_nominal_s(s) for s in stages[seq + 1:])
        return max(0.0, cur_rem + tail_s)

    def return_after_absence_summary(self, ship_id: str, since_epoch_ns: int = 0) -> dict[str, Any]:
        """Build the committed Return-After-Absence Bridge Summary for reconnecting crew."""
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        ship_evs = [e for e in self.events if e["ship_id"] == str(ship_id) and int(e["epoch_ns"]) >= int(since_epoch_ns)]
        active = self.active_plan_for_ship(ship_id)
        latest_plan = active
        if latest_plan is None:
            mine = [p for p in self.plans.values() if p.candidate.ship_id == str(ship_id)]
            executed = [p for p in mine if p.approved_ns is not None]
            if executed:
                latest_plan = max(executed, key=lambda p: (int(p.approved_ns or 0), int(p.progress.last_epoch_ns)))
            elif mine:
                latest_plan = mine[-1]
        eta_s = None
        max_window_eta_s = None
        if active is not None:
            eta_s = self._estimate_live_eta_s(node, active)
            max_window_eta_s = max(0.0, (active.candidate.arrival_epoch_ns - node.epoch_ns) / float(NS_PER_SECOND))
        return {
            "ok": True,
            "ship_id": str(ship_id),
            "since_epoch_ns": str(since_epoch_ns),
            "current_epoch_ns": str(node.epoch_ns),
            "elapsed_s": round(max(0.0, (node.epoch_ns - int(since_epoch_ns)) / float(NS_PER_SECOND)), 2),
            "fidelity": node.fidelity,
            "docked_station_id": node.docked_station_id,
            "docked_berth_id": node.docked_berth_id,
            "plan_status": latest_plan.status if latest_plan else "NONE",
            "plan_phase": latest_plan.progress.phase if latest_plan else "IDLE",
            "suspended_reason": latest_plan.progress.suspended_reason if latest_plan else None,
            "delivered_impulse_n_s": round(latest_plan.progress.delivered_impulse_n_s, 2) if latest_plan else 0.0,
            "consumed_propellant_kg": round(latest_plan.progress.consumed_propellant_kg, 3) if latest_plan else 0.0,
            "eta_s": round(eta_s, 1) if eta_s is not None else None,
            "max_window_eta_s": round(max_window_eta_s, 1) if max_window_eta_s is not None else None,
            "main_fuel_kg": round(node.engineering.main_fuel_kg, 2),
            "rcs_fuel_kg": round(node.engineering.rcs_fuel_kg, 2),
            "temp_k": round(node.engineering.temp_k, 1),
            "o2_kg": round(node.engineering.o2_kg, 2),
            "hull_integrity": round(node.engineering.hull_integrity, 3),
            "events_since": ship_evs[-20:],
        }

    def enrich_snapshot(self, ship_id: str, snap: dict[str, Any]) -> None:
        """Attach live hybrid kinematics, local station poses, plan status & absence summary into API v2 / UI snapshots."""
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return
        snap["orbital_state"] = node.to_dict()
        ap = self.active_plan_for_ship(ship_id)
        if ap is not None:
            ap_dict = ap.to_dict()
            if ap.candidate.transfer_kind == "BRACHISTOCHRONE" or ap.candidate.flip_epoch_ns is not None:
                now_ns_p = int(node.epoch_ns)
                flip_ns = ap.candidate.flip_epoch_ns
                flip_in_s = ((int(flip_ns) - now_ns_p) / float(NS_PER_SECOND)) if flip_ns is not None else None
                cur_seq = int(ap.progress.sequence)
                cur_st = ap.candidate.stages[cur_seq] if 0 <= cur_seq < len(ap.candidate.stages) else None
                cur_mode = str(cur_st.params.get("mode", "")) if (cur_st is not None and cur_st.params) else ""
                if cur_mode == "brachistochrone_accel":
                    b_phase = "ACCEL"
                elif cur_mode == "brachistochrone_coast":
                    b_phase = "COAST"
                elif cur_mode == "brachistochrone_flip":
                    b_phase = "FLIP"
                elif cur_mode == "brachistochrone_brake":
                    b_phase = "BRAKE"
                elif cur_st is not None:
                    b_phase = str(cur_st.kind)
                else:
                    b_phase = str(ap.progress.phase)
                ap_dict["brachistochrone_telemetry"] = {
                    "burn_phase": b_phase,
                    "accel_g": round(float(ap.candidate.accel_g), 4),
                    "flip_in_s": round(float(flip_in_s), 2) if flip_in_s is not None else None,
                    "flip_passed": bool(flip_in_s is not None and flip_in_s <= 0.0),
                    "burn_profile": ap.candidate.burn_profile,
                }
            snap["active_plan"] = ap_dict
        else:
            snap["active_plan"] = None
        snap["absence_summary"] = self.return_after_absence_summary(ship_id, since_epoch_ns=0)
        station_poses: dict[str, Any] = {}
        now_ns = int(node.epoch_ns)
        for sid, st in sorted(self.catalogue.stations.items()):
            if not st.public_visible or st.parent_body_id != node.primary_body_id:
                continue
            sv = self.catalogue.station_state_bci(sid, now_ns)
            ports_pos: dict[str, list[float]] = {}
            for p in st.ports:
                ps = self.catalogue.port_state_bci(sid, p.berth_id, now_ns)
                ports_pos[p.berth_id] = [round(ps.position_m[0], 2), round(ps.position_m[1], 2), round(ps.position_m[2], 2)]
            station_poses[sid] = {
                "position_m": [round(sv.position_m[0], 2), round(sv.position_m[1], 2), round(sv.position_m[2], 2)],
                "velocity_mps": [round(sv.velocity_mps[0], 3), round(sv.velocity_mps[1], 3), round(sv.velocity_mps[2], 3)],
                "epoch_ns": str(now_ns),
                "ports": ports_pos,
            }
        snap["station_poses"] = station_poses
        if self.comms_handler is not None and hasattr(self.comms_handler, "summary_for_ship"):
            dest_hint = ap.candidate.dest_station_id if ap is not None else None
            snap["comms_summary"] = self.comms_handler.summary_for_ship(ship_id, dest_id=dest_hint)

    def export_state(self) -> dict[str, Any]:
        self.flush_dirty_plans()
        return {
            "universe_id": self.universe_id,
            "event_seq": self._event_seq,
            "events": list(self.events[-256:]),
            "standing_orders": dict(self.standing_orders),
            "active_collisions": [list(p) for p in sorted(self.scheduler._active_collisions)],
            "active_encounters": [list(p) for p in sorted(self.scheduler._active_encounters)],
            "nodes": {sid: n.to_dict() for sid, n in sorted(self.scheduler.nodes.items())},
            "plans": {
                pid: {
                    "plan_id": mp.candidate.plan_id,
                    "profile_name": mp.candidate.profile_name,
                    "ship_id": mp.candidate.ship_id,
                    "primary_body_id": mp.candidate.primary_body_id,
                    "dest_station_id": mp.candidate.dest_station_id,
                    "dest_berth_id": mp.candidate.dest_berth_id,
                    "dest_body_id": mp.candidate.dest_body_id,
                    "arrival_mode": mp.candidate.arrival_mode,
                    "transfer_kind": mp.candidate.transfer_kind,
                    "trajectory_frame": mp.candidate.trajectory_frame,
                    "n_revs": mp.candidate.n_revs,
                    "depart_window_wait_s": mp.candidate.depart_window_wait_s,
                    "alternate_stations": list(mp.candidate.alternate_stations),
                    "drive_profile_id": mp.candidate.drive_profile_id,
                    "light_delay_s": mp.candidate.light_delay_s,
                    "accel_g": mp.candidate.accel_g,
                    "flip_epoch_ns": mp.candidate.flip_epoch_ns,
                    "flip_point_m": list(mp.candidate.flip_point_m) if mp.candidate.flip_point_m is not None else None,
                    "has_coast": mp.candidate.has_coast,
                    "burn_profile": mp.candidate.burn_profile,
                    "min_fuel_reserve_kg": mp.candidate.min_fuel_reserve_kg,
                    "crew_g_band": mp.candidate.crew_g_band,
                    "max_crew_g": mp.candidate.max_crew_g,
                    "nominal_arrival_epoch_ns": mp.candidate.nominal_arrival_epoch_ns,
                    "depart_epoch_ns": mp.candidate.depart_epoch_ns,
                    "arrival_epoch_ns": mp.candidate.arrival_epoch_ns,
                    "valid_until_ns": mp.candidate.valid_until_ns,
                    "total_dv_mps": mp.candidate.total_dv_mps,
                    "estimated_propellant_kg": mp.candidate.estimated_propellant_kg,
                    "fuel_reserve_after_kg": mp.candidate.fuel_reserve_after_kg,
                    "peak_temp_k": mp.candidate.peak_temp_k,
                    "candidate_hash": mp.candidate.candidate_hash,
                    "stages": [s.to_dict(exact=True) for s in mp.candidate.stages],
                    "trajectory_samples": list(mp.candidate.trajectory_samples),
                    "warnings": list(mp.candidate.warnings),
                    "revision": mp.revision,
                    "status": mp.status,
                    "approved_by": mp.approved_by,
                    "approved_ns": mp.approved_ns,
                    "authority_limits": dict(mp.authority_limits),
                    "progress": mp.progress.to_dict(exact=True),
                    "history": list(mp.history[-64:]),
                }
                for pid, mp in sorted(self.plans.items())
            },
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        """Restore exact plans, progress cursors, nodes & engineering stores after crash/restart!"""
        from .engineering import ShipEngineeringState
        from .propulsion import get_propulsion_profile

        self._event_seq = int(saved.get("event_seq", 0))
        self._persisted_manoeuvre_keys.clear()
        self._dirty_plan_ids.clear()
        self.events = [dict(e) for e in saved.get("events", ())]
        self.standing_orders = dict(saved.get("standing_orders", {}))
        self.scheduler._active_collisions = {
            (str(p[0]), str(p[1])) for p in saved.get("active_collisions", ()) if len(p) == 2
        }
        self.scheduler._active_encounters = {
            (str(p[0]), str(p[1])) for p in saved.get("active_encounters", ()) if len(p) == 2
        }
        self.scheduler.nodes.clear()
        for sid, nd in saved.get("nodes", {}).items():
            eng = ShipEngineeringState.from_dict(nd["engineering"])
            node = HybridShipNode(
                ship_id=str(sid),
                primary_body_id=str(nd["primary_body_id"]),
                epoch_ns=int(nd["epoch_ns"]),
                position_m=tuple(float(x) for x in nd["position_m"]),
                velocity_mps=tuple(float(x) for x in nd["velocity_mps"]),
                q_wxyz=tuple(float(x) for x in nd.get("q_wxyz", (1.0, 0.0, 0.0, 0.0))),
                omega_rad_s=tuple(float(x) for x in nd.get("omega_rad_s", (0.0, 0.0, 0.0))),
                fidelity=str(nd["fidelity"]),
                profile=get_propulsion_profile(str(nd["profile_id"])),
                engineering=eng,
                faction=str(nd.get("faction", "alpha")),
                hostile_to=set(nd.get("hostile_to", ())),
                collision_radius_m=float(nd.get("collision_radius_m", 25.0)),
                encounter_radius_m=float(nd.get("encounter_radius_m", 2_500.0)),
                docked_station_id=nd.get("docked_station_id"),
                docked_berth_id=nd.get("docked_berth_id"),
                station_keeping_station_id=nd.get("station_keeping_station_id"),
                station_keeping_offset_rad=float(nd.get("station_keeping_offset_rad", 0.0)),
            )
            self.scheduler.nodes[str(sid)] = node

        self.plans.clear()
        for pid, pd in saved.get("plans", {}).items():
            stages = [
                ManoeuvreStage(
                    sequence=int(sd["sequence"]),
                    manoeuvre_id=str(sd["manoeuvre_id"]),
                    kind=str(sd["kind"]),
                    earliest_ns=int(sd["earliest_ns"]),
                    latest_ns=int(sd["latest_ns"]),
                    duration_s=float(sd["duration_s"]),
                    thrust_n=float(sd["thrust_n"]),
                    direction_bci=tuple(float(c) for c in sd["direction_bci"]),
                    direction_mode=str(sd["direction_mode"]),
                    target_dv_mps=float(sd["target_dv_mps"]),
                    target_station_id=sd.get("target_station_id"),
                    target_berth_id=sd.get("target_berth_id"),
                    notes=str(sd.get("notes", "")),
                    params=dict(sd.get("params", {})),
                )
                for sd in pd["stages"]
            ]
            cand = PlanCandidate(
                plan_id=str(pd["plan_id"]),
                profile_name=str(pd["profile_name"]),
                ship_id=str(pd["ship_id"]),
                primary_body_id=str(pd["primary_body_id"]),
                dest_station_id=pd.get("dest_station_id"),
                dest_berth_id=pd.get("dest_berth_id"),
                depart_epoch_ns=int(pd["depart_epoch_ns"]),
                arrival_epoch_ns=int(pd["arrival_epoch_ns"]),
                valid_until_ns=int(pd["valid_until_ns"]),
                total_dv_mps=float(pd["total_dv_mps"]),
                estimated_propellant_kg=float(pd["estimated_propellant_kg"]),
                fuel_reserve_after_kg=float(pd["fuel_reserve_after_kg"]),
                peak_temp_k=float(pd["peak_temp_k"]),
                stages=stages,
                trajectory_samples=list(pd.get("trajectory_samples", ())),
                candidate_hash=str(pd["candidate_hash"]),
                warnings=list(pd.get("warnings", ())),
                dest_body_id=pd.get("dest_body_id"),
                arrival_mode=str(pd.get("arrival_mode", "DOCK")),
                transfer_kind=str(pd.get("transfer_kind", "INTRA_SOI")),
                trajectory_frame=pd.get("trajectory_frame"),
                n_revs=int(pd.get("n_revs", 0)),
                depart_window_wait_s=float(pd.get("depart_window_wait_s", 0.0)),
                alternate_stations=list(pd.get("alternate_stations", ())),
                drive_profile_id=str(pd.get("drive_profile_id", "")),
                light_delay_s=float(pd.get("light_delay_s", 0.0)),
                accel_g=float(pd.get("accel_g", 0.0)),
                flip_epoch_ns=int(pd["flip_epoch_ns"]) if pd.get("flip_epoch_ns") is not None else None,
                flip_point_m=[float(x) for x in pd["flip_point_m"]] if pd.get("flip_point_m") is not None else None,
                has_coast=bool(pd.get("has_coast", False)),
                burn_profile=str(pd.get("burn_profile", "")),
                min_fuel_reserve_kg=float(pd["min_fuel_reserve_kg"]) if pd.get("min_fuel_reserve_kg") is not None else None,
                crew_g_band=str(pd.get("crew_g_band", DEFAULT_CREW_G_BAND)),
                max_crew_g=float(pd["max_crew_g"]) if pd.get("max_crew_g") is not None else None,
                nominal_arrival_epoch_ns=int(pd["nominal_arrival_epoch_ns"]) if pd.get("nominal_arrival_epoch_ns") is not None else None,
            )
            mp = ManagedFlightPlan(
                candidate=cand,
                revision=int(pd["revision"]),
                status=str(pd["status"]),
                approved_by=pd.get("approved_by"),
                approved_ns=int(pd["approved_ns"]) if pd.get("approved_ns") is not None else None,
                authority_limits=dict(pd.get("authority_limits", {})),
                history=list(pd.get("history", ())),
            )
            pr = pd["progress"]
            mp.progress = PlanProgress(
                plan_id=str(pr["plan_id"]),
                revision=int(pr["revision"]),
                sequence=int(pr["sequence"]),
                phase=str(pr["phase"]),
                last_epoch_ns=int(pr["last_epoch_ns"]),
                started_ns=int(pr["started_ns"]) if pr.get("started_ns") is not None else None,
                stage_elapsed_s=float(pr["stage_elapsed_s"]),
                delivered_impulse_n_s=float(pr["delivered_impulse_n_s"]),
                consumed_propellant_kg=float(pr["consumed_propellant_kg"]),
                event_cursor=int(pr["event_cursor"]),
                suspended_reason=pr.get("suspended_reason"),
            )
            self.plans[str(pid)] = mp
        self._reconcile_store_plans()

    def _reconcile_store_plans(self) -> None:
        """Reconcile any uncheckpointed active flight_plans rows left by an unclean crash."""
        if self.store is None:
            return
        rows = self.store.conn.execute(
            """
            SELECT plan_id, revision, status
            FROM flight_plans
            WHERE universe_id=? AND status IN('APPROVED','QUEUED','EXECUTING','HOLDING')
            """,
            (self.universe_id,),
        ).fetchall()
        stale_ids = [str(r["plan_id"]) for r in rows if str(r["plan_id"]) not in self.plans]
        if stale_ids:
            self.store.conn.execute("BEGIN IMMEDIATE")
            try:
                for pid in stale_ids:
                    self.store.conn.execute(
                        "UPDATE flight_plans SET status='SUPERSEDED' WHERE universe_id=? AND plan_id=? AND status IN('APPROVED','QUEUED','EXECUTING','HOLDING')",
                        (self.universe_id, pid),
                    )
                self.store.conn.execute("COMMIT")
            except Exception:
                self.store.conn.execute("ROLLBACK")
                raise

    def flush_dirty_plans(self) -> None:
        if not self._dirty_plan_ids:
            return
        dirty = [self.plans[pid] for pid in sorted(self._dirty_plan_ids) if pid in self.plans]
        self._dirty_plan_ids.clear()
        self._persist_plans(dirty)
        self._last_plan_flush_wall_s = time.monotonic()

    def _persist_plan(self, mp: ManagedFlightPlan) -> None:
        """Persist plan & progress into SQLite when bound to a UniverseStore (best-effort if ship exists)."""
        self._dirty_plan_ids.discard(mp.candidate.plan_id)
        self._persist_plans([mp])

    def _persist_plans(self, mps: list[ManagedFlightPlan]) -> None:
        """Persist one or more flight plans & progress rows into SQLite in a single transaction."""
        if self.store is None or not mps:
            return
        valid_mps: list[ManagedFlightPlan] = []
        ship_cache: dict[str, bool] = {}
        for mp in mps:
            sid = mp.candidate.ship_id
            ok_ship = ship_cache.get(sid)
            if ok_ship is None:
                row = self.store.conn.execute(
                    "SELECT 1 FROM ships WHERE universe_id=? AND ship_id=?",
                    (self.universe_id, sid),
                ).fetchone()
                ok_ship = row is not None
                ship_cache[sid] = ok_ship
            if ok_ship:
                valid_mps.append(mp)
        if not valid_mps:
            return
        self.store.conn.execute("BEGIN IMMEDIATE")
        newly_persisted_keys: list[tuple[str, int]] = []
        try:
            for mp in valid_mps:
                if mp.status in ACTIVE_PLAN_STATUSES:
                    self.store.conn.execute(
                        """
                        UPDATE flight_plans
                        SET status='SUPERSEDED'
                        WHERE universe_id=? AND ship_id=? AND plan_id!=?
                          AND status IN('APPROVED','QUEUED','EXECUTING','HOLDING')
                        """,
                        (self.universe_id, mp.candidate.ship_id, mp.candidate.plan_id),
                    )
                req_json = getattr(mp, "_cached_req_json", None)
                if req_json is None:
                    req_json = json.dumps(mp.candidate.summary_dict(), sort_keys=True)
                    setattr(mp, "_cached_req_json", req_json)
                self.store.conn.execute(
                    """
                    INSERT INTO flight_plans(
                      universe_id, plan_id, revision, ship_id, candidate_hash, status,
                      approved_by, approved_ns, validity_ns, request_json, authority_json
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(universe_id, plan_id, revision) DO UPDATE SET
                      status=excluded.status,
                      approved_by=excluded.approved_by,
                      approved_ns=excluded.approved_ns,
                      authority_json=excluded.authority_json
                    """,
                    (
                        self.universe_id, mp.candidate.plan_id, int(mp.revision), mp.candidate.ship_id,
                        mp.candidate.candidate_hash, mp.status, mp.approved_by, mp.approved_ns,
                        int(mp.candidate.valid_until_ns),
                        req_json,
                        json.dumps(mp.authority_limits, sort_keys=True),
                    ),
                )
                mkey = (mp.candidate.plan_id, int(mp.revision))
                if mkey not in self._persisted_manoeuvre_keys:
                    for st in mp.candidate.stages:
                        self.store.conn.execute(
                            """
                            INSERT OR IGNORE INTO manoeuvres(
                              universe_id, plan_id, plan_revision, sequence, manoeuvre_id,
                              kind, earliest_ns, latest_ns, definition_json
                            ) VALUES(?,?,?,?,?,?,?,?,?)
                            """,
                            (
                                self.universe_id, mp.candidate.plan_id, int(mp.revision),
                                int(st.sequence), st.manoeuvre_id, st.kind,
                                int(st.earliest_ns), int(st.latest_ns),
                                json.dumps(st.to_dict(), sort_keys=True),
                            ),
                        )
                    newly_persisted_keys.append(mkey)
                seq_idx = min(mp.progress.sequence, max(0, len(mp.candidate.stages) - 1))
                if mp.candidate.stages:
                    self.store.conn.execute(
                        """
                        INSERT INTO plan_progress(
                          universe_id, plan_id, plan_revision, sequence, phase, last_epoch_ns,
                          started_ns, delivered_impulse_n_s, consumed_propellant_kg, event_cursor, controller_json
                        ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(universe_id, plan_id, plan_revision) DO UPDATE SET
                          sequence=excluded.sequence,
                          phase=excluded.phase,
                          last_epoch_ns=excluded.last_epoch_ns,
                          started_ns=excluded.started_ns,
                          delivered_impulse_n_s=excluded.delivered_impulse_n_s,
                          consumed_propellant_kg=excluded.consumed_propellant_kg,
                          event_cursor=excluded.event_cursor,
                          controller_json=excluded.controller_json
                        """,
                        (
                            self.universe_id, mp.candidate.plan_id, int(mp.revision), seq_idx,
                            mp.progress.phase, int(mp.progress.last_epoch_ns), mp.progress.started_ns,
                            float(mp.progress.delivered_impulse_n_s), float(mp.progress.consumed_propellant_kg),
                            int(mp.progress.event_cursor),
                            json.dumps({"stage_elapsed_s": mp.progress.stage_elapsed_s, "suspended_reason": mp.progress.suspended_reason}),
                        ),
                    )
            self.store.conn.execute("COMMIT")
            self._persisted_manoeuvre_keys.update(newly_persisted_keys)
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise


_WORLD_EVENT_KINDS = frozenset({
    "swept_collision",
    "hostile_encounter_engaged",
    "surface_impact",
    "entity_destroyed",
})


def apply_due_scheduled_events(
    runtime: Any,
    scheduler: HybridPropagationScheduler,
    up_to_ns: int,
) -> list[dict[str, Any]]:
    """Apply all pending scheduled events due `<= up_to_ns` once in deterministic order."""
    emitted: list[dict[str, Any]] = []
    due = [
        ev for ev in runtime.scheduled_events
        if ev.get("status") == "PENDING" and int(ev.get("due_ns", 0)) <= int(up_to_ns)
    ]
    due.sort(key=lambda e: (int(e["due_ns"]), int(e.get("priority", 0)), str(e.get("entity_id") or ""), str(e["event_id"])))
    for sev in due:
        if sev["event_id"] in runtime.consumed_event_ids:
            sev["status"] = "APPLIED"
            continue
        sev["status"] = "APPLIED"
        emitted.append(runtime._apply_scheduled_event(sev))
        if sev.get("kind") == "thermal_spike" and sev.get("entity_id"):
            node = scheduler.nodes.get(str(sev["entity_id"]))
            if node is not None:
                node.engineering.temp_k += float((sev.get("payload") or {}).get("delta_k", 120.0))
    return emitted


def record_scheduler_events_on_runtime(
    runtime: Any,
    scheduler: HybridPropagationScheduler,
    evs: list[dict[str, Any]],
) -> None:
    """Mirror significant scheduler/encounter events into UniverseRuntime event log & entity tombstones."""
    for ev in evs:
        kind = str(ev.get("kind", ""))
        if kind not in _WORLD_EVENT_KINDS:
            continue
        sids = list(ev.get("ships") or ())
        eid = str(ev.get("entity_id") or (sids[0] if sids else "")) or None
        runtime._record_event(
            kind=kind,
            priority=0 if kind in ("swept_collision", "surface_impact", "entity_destroyed") else 10,
            entity_id=eid,
            payload=dict(ev),
        )
    for sid, node in scheduler.nodes.items():
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            rec = runtime.registry.get(sid)
            if rec is not None and rec.lifecycle != "DESTROYED":
                rec.lifecycle = "DESTROYED"
                rec.destroyed_ns = int(node.epoch_ns)
                rec.destroy_reason = str(node.engineering.destroy_reason or "destroyed")
                runtime._manual_watchdogs.pop(sid, None)
                runtime._record_event(
                    kind="entity_destroyed",
                    priority=10,
                    entity_id=sid,
                    payload={"reason": rec.destroy_reason},
                )


def advance_autonomy_with_scheduled_events(
    runtime: Any,
    autonomy: AutonomyController,
    target_ns: int,
    *,
    ignore_ship_plans: set[str] | None = None,
    lazy_live_step: bool = False,
    always_active_sids: set[str] | None = None,
    touched_out: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Advance all ships & autonomous plans chronologically through scheduled events up to `target_ns`."""
    target_ns = int(target_ns)
    emitted: list[dict[str, Any]] = []
    sched = autonomy.scheduler

    # First apply any scheduled events already due at current epoch
    if lazy_live_step and not any(ev.get("status") == "PENDING" and int(ev.get("due_ns", 0)) <= target_ns for ev in runtime.scheduled_events):
        evs = autonomy.advance_universe_step(
            target_ns,
            ignore_ship_plans=ignore_ship_plans,
            lazy_live_step=True,
            always_active_sids=always_active_sids,
            touched_out=touched_out,
        )
        record_scheduler_events_on_runtime(runtime, sched, evs)
        emitted.extend(evs)
        return emitted

    active_epochs = [int(n.epoch_ns) for n in sched.nodes.values() if n.fidelity != "DESTROYED"]
    cur_start_ns = min(active_epochs) if active_epochs else int(runtime.clock.sim_time_ns)
    emitted.extend(apply_due_scheduled_events(runtime, sched, cur_start_ns))

    for _guard in range(10_000):
        pending_due = sorted(
            int(ev["due_ns"])
            for ev in runtime.scheduled_events
            if ev.get("status") == "PENDING" and int(ev.get("due_ns", 0)) <= target_ns
        )
        next_ev_ns = pending_due[0] if pending_due else None
        stop_ns = min(target_ns, next_ev_ns) if next_ev_ns is not None else target_ns

        active_epochs = [
            int(n.epoch_ns) for n in sched.nodes.values()
            if n.fidelity != "DESTROYED" and int(n.epoch_ns) < stop_ns
        ]
        if active_epochs:
            evs = autonomy.advance_universe_step(
                stop_ns,
                ignore_ship_plans=ignore_ship_plans,
                lazy_live_step=False,
                always_active_sids=always_active_sids,
                touched_out=touched_out,
            )
            record_scheduler_events_on_runtime(runtime, sched, evs)
            emitted.extend(evs)

        if next_ev_ns is not None and next_ev_ns <= target_ns:
            emitted.extend(apply_due_scheduled_events(runtime, sched, next_ev_ns))
        else:
            break

        rem_pending = any(
            ev.get("status") == "PENDING" and int(ev.get("due_ns", 0)) <= target_ns
            for ev in runtime.scheduled_events
        )
        rem_epochs = any(
            n.fidelity != "DESTROYED" and int(n.epoch_ns) < target_ns
            for n in sched.nodes.values()
        )
        if not rem_pending and not rem_epochs:
            break

    return emitted
