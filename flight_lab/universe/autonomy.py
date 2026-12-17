"""Durable FlightPlan FSM, bounded offline autonomy executor, crash-safe accounting & absence summary (PU-06)."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from typing import Any

from ..motion import ZERO, add, clamp, cross, dot, norm, normalize, scale, sub
from .astrodynamics import multi_body_accel_bci, propagate_numeric_adaptive
from .clock import NS_PER_SECOND
from .engineering import advance_engineering_interval
from .ephemeris import CelestialCatalogue
from .frames import q_from_basis, q_norm
from .planner import ManoeuvreStage, PlanCandidate, plan_station_transfer
from .propulsion import check_non_relativistic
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

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "revision": int(self.revision),
            "sequence": int(self.sequence),
            "phase": self.phase,
            "last_epoch_ns": str(self.last_epoch_ns),
            "started_ns": str(self.started_ns) if self.started_ns is not None else None,
            "stage_elapsed_s": round(float(self.stage_elapsed_s), 6),
            "delivered_impulse_n_s": round(float(self.delivered_impulse_n_s), 6),
            "consumed_propellant_kg": round(float(self.consumed_propellant_kg), 6),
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
    ) -> None:
        self.catalogue = catalogue
        self.scheduler = scheduler
        self.store = store
        self.universe_id = str(universe_id)
        self.plans: dict[str, ManagedFlightPlan] = {}
        self.standing_orders: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self._event_seq = 0
        self.on_state_mutated: Any | None = None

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
        dest_station = str(request.get("dest_station_id", "ceres_high_depot"))
        dest_berth = str(request.get("dest_berth_id", "berth_alpha"))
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
        res = plan_station_transfer(
            self.catalogue, node, dest_station, dest_berth,
            depart_epoch_ns=dep_ns,
            min_fuel_reserve_kg=min_res,
        )
        if not res.get("ok"):
            return res
        proposed = []
        for cand in res["candidates"]:
            mp = self.propose_candidate(cand)
            proposed.append(mp.to_dict())
        self._emit(ship_id, node.epoch_ns, "plans_proposed", {"principal_id": principal_id, "count": len(proposed)})
        return {
            "ok": True,
            "ship_id": ship_id,
            "hohmann_reference": res["hohmann_reference"],
            "candidates": proposed,
        }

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

        # Enforce one_active_plan per ship!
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

        orders = self.get_standing_orders(mp.candidate.ship_id)
        try:
            max_prop = float(approval.get("max_propellant_kg", mp.candidate.estimated_propellant_kg * 1.35 + 10.0))
            min_res = float(approval.get("min_fuel_reserve_kg", orders.get("min_fuel_reserve_kg", 30.0)))
            max_t = float(approval.get("max_temp_k", orders.get("max_temp_k", 900.0)))
        except (TypeError, ValueError):
            return {"ok": False, "reason": "invalid_authority_limits"}
        if not (math.isfinite(max_prop) and max_prop > 0.0 and math.isfinite(min_res) and min_res >= 0.0 and math.isfinite(max_t) and 300.0 <= max_t <= 2000.0):
            return {"ok": False, "reason": "invalid_authority_limits"}
        limits = {
            "allow_offline_execution": bool(approval.get("allow_offline_execution", True)),
            "max_propellant_kg": max_prop,
            "min_fuel_reserve_kg": min_res,
            "max_temp_k": max_t,
        }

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
        if node is not None:
            node.thrust_controller = None
            if node.fidelity == "POWERED":
                node.fidelity = "ACTIVE"
        mp = self.active_plan_for_ship(ship_id)
        if mp is not None:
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
            min_res = float(mp.authority_limits.get("min_fuel_reserve_kg", 30.0))
            if node.engineering.main_fuel_kg <= min_res:
                return {"ok": False, "reason": "insufficient_fuel_reserve_to_resume"}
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
        if target_epoch_ns <= node.epoch_ns or node.fidelity == "DESTROYED":
            return {"ok": True, "epoch_ns": node.epoch_ns, "events": []}

        emitted: list[dict[str, Any]] = []
        while node.epoch_ns < target_epoch_ns and node.fidelity != "DESTROYED":
            mp = self.active_plan_for_ship(ship_id)
            if mp is None or mp.status == "HOLDING":
                # No active executing plan -> normal passive/docked propagation!
                self.scheduler._advance_single_node(node, target_epoch_ns)
                break

            if mp.status in ("APPROVED", "QUEUED"):
                if node.epoch_ns < mp.candidate.depart_epoch_ns:
                    next_stop = min(target_epoch_ns, mp.candidate.depart_epoch_ns)
                    self.scheduler._advance_single_node(node, next_stop)
                    mp.progress.last_epoch_ns = node.epoch_ns
                    if node.epoch_ns < mp.candidate.depart_epoch_ns:
                        break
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
                emitted.append(self._emit(ship_id, node.epoch_ns, "plan_completed", {"plan_id": mp.candidate.plan_id}))
                self._persist_plan(mp)
                continue

            stage = mp.candidate.stages[mp.progress.sequence]
            mp.progress.phase = stage.kind

            # Check offline authority limits BEFORE stepping further!
            min_res = float(mp.authority_limits.get("min_fuel_reserve_kg", 20.0))
            max_prop = float(mp.authority_limits.get("max_propellant_kg", 1e9))
            max_temp = float(mp.authority_limits.get("max_temp_k", 920.0))
            if stage.kind in ("BURN", "INSERT", "CORRECT", "RENDEZVOUS"):
                if node.engineering.main_fuel_kg <= min_res or mp.progress.consumed_propellant_kg >= max_prop:
                    mp.status = "HOLDING"
                    mp.progress.phase = "HOLDING"
                    mp.progress.suspended_reason = "reserve_limit_reached"
                    node.thrust_controller = None
                    emitted.append(self._emit(ship_id, node.epoch_ns, "plan_held_reserve_limit", {"plan_id": mp.candidate.plan_id}))
                    self._persist_plan(mp)
                    continue
                if node.engineering.temp_k >= max_temp or node.engineering.thermal_tripped:
                    mp.status = "HOLDING"
                    mp.progress.phase = "HOLDING"
                    mp.progress.suspended_reason = "thermal_limit_reached"
                    node.thrust_controller = None
                    emitted.append(self._emit(ship_id, node.epoch_ns, "plan_held_thermal_limit", {"plan_id": mp.candidate.plan_id}))
                    self._persist_plan(mp)
                    continue

            rem_stage_s = max(0.0, stage.duration_s - mp.progress.stage_elapsed_s)
            rem_stage_ns = int(round(rem_stage_s * NS_PER_SECOND))
            step_end_ns = min(target_epoch_ns, node.epoch_ns + max(1, rem_stage_ns))
            step_dt_s = (step_end_ns - node.epoch_ns) / float(NS_PER_SECOND)

            if stage.kind in ("ALIGN", "COAST", "HOLD"):
                node.thrust_controller = None
                self.scheduler._advance_single_node(node, step_end_ns)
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
            elif stage.kind in ("BURN", "INSERT", "CORRECT"):
                res_b = self._execute_finite_burn_chunk(node, mp, stage, step_end_ns)
                emitted.extend(res_b["events"])
            elif stage.kind == "RENDEZVOUS":
                done_rv, rv_evs = self._execute_rendezvous_chunk(node, mp, stage, step_end_ns)
                emitted.extend(rv_evs)
                if done_rv:
                    mp.progress.stage_elapsed_s = stage.duration_s
                elif mp.status == "EXECUTING" and mp.progress.stage_elapsed_s >= stage.duration_s - 1e-6:
                    mp.status = "HOLDING"
                    mp.progress.phase = "HOLDING"
                    mp.progress.suspended_reason = "rendezvous_timeout"
                    node.thrust_controller = None
                    emitted.append(self._emit(ship_id, node.epoch_ns, "plan_held_rendezvous_timeout", {"plan_id": mp.candidate.plan_id}))
                    mp.history.append({"epoch_ns": str(node.epoch_ns), "event": "rendezvous_timeout"})
                    self._persist_plan(mp)
                    continue
            elif stage.kind == "DOCK":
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
                    mp.status = "HOLDING"
                    mp.progress.phase = "HOLDING"
                    mp.progress.suspended_reason = f"dock_rejected:{d_res.get('reason')}"
                    emitted.append(self._emit(ship_id, node.epoch_ns, "plan_dock_rejected", d_res))
                    self._persist_plan(mp)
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
            else:
                self._persist_plan(mp)

        return {"ok": True, "epoch_ns": node.epoch_ns, "events": emitted}

    def _execute_finite_burn_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> dict[str, Any]:
        """Exact-once chunked finite burn accounting impulse, propellant & kinematics atomically."""
        events: list[dict[str, Any]] = []
        chunk_ns = 10 * NS_PER_SECOND
        while node.epoch_ns < step_end_ns and mp.status == "EXECUTING" and not node.engineering.destroyed:
            t_cur = node.epoch_ns
            t_nxt = min(step_end_ns, t_cur + chunk_ns)
            dt_s = (t_nxt - t_cur) / float(NS_PER_SECOND)
            if dt_s <= 0.0:
                break

            if stage.direction_mode == "PROGRADE":
                u_dir = normalize(node.velocity_mps, fallback=stage.direction_bci)
            elif stage.direction_mode == "RETROGRADE":
                u_dir = scale(normalize(node.velocity_mps, fallback=stage.direction_bci), -1.0)
            else:
                u_dir = normalize(stage.direction_bci, fallback=(1.0, 0.0, 0.0))

            m0 = node.engineering.total_mass_kg
            eng_out = advance_engineering_interval(
                node.engineering, dt_s,
                requested_thrust_n=stage.thrust_n,
                profile=node.profile,
                external_heat_w=node.external_heat_w,
            )
            f_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
            mdot = eng_out.consumed_main_fuel_kg / max(1e-12, dt_s)

            def _acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, t_cur + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_eff <= 0.0:
                    return ag
                mt = max(1.0, m0 - mdot * t)
                return add(ag, scale(u_dir, f_eff / mt))

            rk = propagate_numeric_adaptive(
                node.position_m, node.velocity_mps, 0.0, dt_s, _acc,
                rtol=1e-10, atol_pos=1e-5, atol_vel=1e-8,
            )
            if not rk.ok or not check_non_relativistic(norm(rk.v)):
                mp.status = "FAILED"
                break

            node.position_m = rk.r
            node.velocity_mps = rk.v
            node.q_wxyz = _direction_to_quat(u_dir)
            node.epoch_ns = t_nxt
            node.fidelity = "POWERED"

            # Atomic progress accounting coupled directly to this step!
            mp.progress.stage_elapsed_s += dt_s
            mp.progress.last_epoch_ns = t_nxt
            mp.progress.delivered_impulse_n_s += eng_out.delivered_impulse_n_s
            mp.progress.consumed_propellant_kg += eng_out.consumed_main_fuel_kg

            for ev in eng_out.events:
                events.append(self._emit(node.ship_id, t_nxt, ev["kind"], ev))
            if node.engineering.destroyed:
                node.fidelity = "DESTROYED"
                mp.status = "FAILED"
                break
            max_temp = float(mp.authority_limits.get("max_temp_k", 920.0))
            min_res = float(mp.authority_limits.get("min_fuel_reserve_kg", 20.0))
            if node.engineering.temp_k >= max_temp or node.engineering.thermal_tripped:
                mp.status = "HOLDING"
                mp.progress.phase = "HOLDING"
                mp.progress.suspended_reason = "thermal_limit_reached"
                events.append(self._emit(node.ship_id, t_nxt, "plan_held_thermal_limit", {"temp_k": node.engineering.temp_k}))
                break
            if node.engineering.main_fuel_kg <= min_res:
                mp.status = "HOLDING"
                mp.progress.phase = "HOLDING"
                mp.progress.suspended_reason = "reserve_limit_reached"
                events.append(self._emit(node.ship_id, t_nxt, "plan_held_reserve_limit", {"main_fuel_kg": node.engineering.main_fuel_kg}))
                break

        return {"events": events}

    def _execute_rendezvous_chunk(
        self,
        node: HybridShipNode,
        mp: ManagedFlightPlan,
        stage: ManoeuvreStage,
        step_end_ns: int,
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Closed-loop finite-thrust terminal rendezvous matching moving rotating port position & velocity."""
        events: list[dict[str, Any]] = []
        st_id = str(stage.target_station_id)
        b_id = str(stage.target_berth_id)
        port_spec = next(p for p in self.catalogue.stations[st_id].ports if p.berth_id == b_id)

        while node.epoch_ns < step_end_ns and mp.status == "EXECUTING" and not node.engineering.destroyed:
            t_cur = node.epoch_ns
            ps = self.catalogue.port_state_bci(st_id, b_id, t_cur)
            dr = sub(ps.position_m, node.position_m)
            dv = sub(ps.velocity_mps, node.velocity_mps)
            dist = norm(dr)
            vrel = norm(dv)
            if dist <= port_spec.capture_radius_m * 0.6 and vrel <= port_spec.max_rel_speed_mps * 0.5:
                return True, events

            dt_step_ns = NS_PER_SECOND if dist < 400.0 else 2 * NS_PER_SECOND
            t_nxt = min(step_end_ns, t_cur + dt_step_ns)
            dt_s = (t_nxt - t_cur) / float(NS_PER_SECOND)
            if dt_s <= 0.0:
                break
            # Thrifty rendezvous: coast ballistically inside intercept cone unless braking or course fix is needed.
            a_max = max(0.05, stage.thrust_n / max(1.0, node.engineering.total_mass_kg))
            r_hat_rv = normalize(dr, fallback=(1.0, 0.0, 0.0))
            v_ship_rel = sub(node.velocity_mps, ps.velocity_mps)
            v_close_now = dot(v_ship_rel, r_hat_rv)
            v_tan_mag = norm(sub(v_ship_rel, scale(r_hat_rv, v_close_now)))
            v_cap_mps = 18.0 if dist > 1500.0 else (10.0 if dist > 200.0 else 3.5)
            v_des_mag = min(math.sqrt(max(0.0, 0.55 * a_max * max(0.0, dist - 2.0))), v_cap_mps)
            if v_tan_mag > max(0.35, 0.6 * max(v_des_mag, 0.4)):
                v_des_mag *= clamp(0.35 / max(v_tan_mag, 0.35), 0.15, 0.6)
            v_des_rel = scale(r_hat_rv, v_des_mag) if dist > 1.0 else ZERO
            # Velocity error in BCI frame: want (v_ship - v_port) == v_des_rel -> dv_err = (v_port + v_des_rel) - v_ship
            dv_cmd = sub(add(ps.velocity_mps, v_des_rel), node.velocity_mps)
            dv_err_mag = norm(dv_cmd)
            dv_db = max(0.45, 0.08 * v_des_mag) if dist > 300.0 else (max(0.18, 0.06 * v_des_mag) if dist > 60.0 else 0.06)
            stopping_margin = dist - (max(0.0, v_close_now) * max(0.0, v_close_now)) / max(0.1, 2.0 * a_max * 0.60)
            need_braking = (v_close_now > max(0.3, v_des_mag * 1.12)) or (stopping_margin <= max(12.0, 0.12 * dist) and v_close_now > 0.25)
            coast_ok = (dist > port_spec.capture_radius_m * 1.2) and (dv_err_mag <= dv_db) and not need_braking
            if coast_ok:
                req_f = 0.0
                u_dir = scale(r_hat_rv, -1.0)
            else:
                a_port = multi_body_accel_bci(ps.position_m, node.primary_body_id, t_cur, self.catalogue)
                a_ship = multi_body_accel_bci(node.position_m, node.primary_body_id, t_cur, self.catalogue)
                a_cmd = add(scale(dv_cmd, 1.0 / max(dt_s, 1.25)), sub(a_port, a_ship))
                req_f = min(stage.thrust_n, norm(a_cmd) * node.engineering.total_mass_kg)
                u_dir = normalize(a_cmd, fallback=scale(r_hat_rv, -1.0))

            m0 = node.engineering.total_mass_kg
            eng_out = advance_engineering_interval(
                node.engineering, dt_s,
                requested_thrust_n=req_f,
                profile=node.profile,
                external_heat_w=node.external_heat_w,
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
            node.q_wxyz = _direction_to_quat(u_dir)
            node.epoch_ns = t_nxt
            node.fidelity = "POWERED" if f_eff > 0.0 else "ACTIVE"
            mp.progress.stage_elapsed_s += dt_s
            mp.progress.last_epoch_ns = t_nxt
            mp.progress.delivered_impulse_n_s += eng_out.delivered_impulse_n_s
            mp.progress.consumed_propellant_kg += eng_out.consumed_main_fuel_kg

            self.scheduler._apply_eng_events(node, t_nxt, eng_out.events)
            for ev in eng_out.events:
                events.append(self._emit(node.ship_id, t_nxt, ev["kind"], ev))
            if node.engineering.destroyed:
                node.fidelity = "DESTROYED"
                mp.status = "FAILED"
                mp.progress.phase = "FAILED"
                break
            max_temp = float(mp.authority_limits.get("max_temp_k", 920.0))
            min_res = float(mp.authority_limits.get("min_fuel_reserve_kg", 20.0))
            if node.engineering.temp_k >= max_temp or node.engineering.thermal_tripped:
                mp.status = "HOLDING"
                mp.progress.phase = "HOLDING"
                mp.progress.suspended_reason = "thermal_limit_reached"
                events.append(self._emit(node.ship_id, t_nxt, "plan_held_thermal_limit", {"temp_k": node.engineering.temp_k}))
                break
            if node.engineering.main_fuel_kg <= min_res:
                mp.status = "HOLDING"
                mp.progress.phase = "HOLDING"
                mp.progress.suspended_reason = "reserve_limit_reached"
                events.append(self._emit(node.ship_id, t_nxt, "plan_held_reserve_limit", {"main_fuel_kg": node.engineering.main_fuel_kg}))
                break

        # Final arrival check at end of step
        ps_end = self.catalogue.port_state_bci(st_id, b_id, node.epoch_ns)
        arrived = (
            not node.engineering.destroyed
            and norm(sub(ps_end.position_m, node.position_m)) <= port_spec.capture_radius_m
            and norm(sub(ps_end.velocity_mps, node.velocity_mps)) <= port_spec.max_rel_speed_mps
        )
        return arrived, events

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
        if active is not None:
            eta_s = max(0.0, (active.candidate.arrival_epoch_ns - node.epoch_ns) / float(NS_PER_SECOND))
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
            "delivered_impulse_n_s": round(latest_plan.progress.delivered_impulse_n_s, 2) if latest_plan else 0.0,
            "consumed_propellant_kg": round(latest_plan.progress.consumed_propellant_kg, 3) if latest_plan else 0.0,
            "eta_s": round(eta_s, 1) if eta_s is not None else None,
            "main_fuel_kg": round(node.engineering.main_fuel_kg, 2),
            "rcs_fuel_kg": round(node.engineering.rcs_fuel_kg, 2),
            "temp_k": round(node.engineering.temp_k, 1),
            "o2_kg": round(node.engineering.o2_kg, 2),
            "hull_integrity": round(node.engineering.hull_integrity, 3),
            "events_since": ship_evs[-20:],
        }

    def enrich_snapshot(self, ship_id: str, snap: dict[str, Any]) -> None:
        """Attach live hybrid kinematics, plan status & absence summary into API v2 / UI snapshots."""
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return
        snap["orbital_state"] = node.to_dict()
        ap = self.active_plan_for_ship(ship_id)
        snap["active_plan"] = ap.to_dict() if ap else None
        snap["absence_summary"] = self.return_after_absence_summary(ship_id, since_epoch_ns=0)

    def export_state(self) -> dict[str, Any]:
        return {
            "universe_id": self.universe_id,
            "event_seq": self._event_seq,
            "events": list(self.events[-256:]),
            "standing_orders": dict(self.standing_orders),
            "nodes": {sid: n.to_dict() for sid, n in sorted(self.scheduler.nodes.items())},
            "plans": {
                pid: {
                    "plan_id": mp.candidate.plan_id,
                    "profile_name": mp.candidate.profile_name,
                    "ship_id": mp.candidate.ship_id,
                    "primary_body_id": mp.candidate.primary_body_id,
                    "dest_station_id": mp.candidate.dest_station_id,
                    "dest_berth_id": mp.candidate.dest_berth_id,
                    "depart_epoch_ns": mp.candidate.depart_epoch_ns,
                    "arrival_epoch_ns": mp.candidate.arrival_epoch_ns,
                    "valid_until_ns": mp.candidate.valid_until_ns,
                    "total_dv_mps": mp.candidate.total_dv_mps,
                    "estimated_propellant_kg": mp.candidate.estimated_propellant_kg,
                    "fuel_reserve_after_kg": mp.candidate.fuel_reserve_after_kg,
                    "peak_temp_k": mp.candidate.peak_temp_k,
                    "candidate_hash": mp.candidate.candidate_hash,
                    "stages": [s.to_dict() for s in mp.candidate.stages],
                    "trajectory_samples": list(mp.candidate.trajectory_samples),
                    "warnings": list(mp.candidate.warnings),
                    "revision": mp.revision,
                    "status": mp.status,
                    "approved_by": mp.approved_by,
                    "approved_ns": mp.approved_ns,
                    "authority_limits": dict(mp.authority_limits),
                    "progress": mp.progress.to_dict(),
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
        self.events = [dict(e) for e in saved.get("events", ())]
        self.standing_orders = dict(saved.get("standing_orders", {}))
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
                docked_station_id=nd.get("docked_station_id"),
                docked_berth_id=nd.get("docked_berth_id"),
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

    def _persist_plan(self, mp: ManagedFlightPlan) -> None:
        """Persist plan & progress into SQLite when bound to a UniverseStore (best-effort if ship exists)."""
        if self.store is None:
            return
        row = self.store.conn.execute(
            "SELECT 1 FROM ships WHERE universe_id=? AND ship_id=?",
            (self.universe_id, mp.candidate.ship_id),
        ).fetchone()
        if row is None:
            return
        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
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
                    json.dumps(mp.candidate.summary_dict(), sort_keys=True),
                    json.dumps(mp.authority_limits, sort_keys=True),
                ),
            )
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
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise
