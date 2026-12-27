"""Authoritative Persistent Universe Career Logbook & Autonomous Fleet Charters (PU-35, ADR-123).

Provides:
  1. Owner-scoped Career Logbook & Financial Statement (`build_career_logbook`) aggregated purely
     from authoritative `PhysicalTradeEngine` wallets, custody receipts, money ledger, faction
     standing, hangar lockers, and fleet ship records (strict A21 isolation, zero fake counters).
  2. Multi-ship Persistent Fleet Charters (`FleetCharter`, `FleetCharterDirector`) driving real
     `AutonomyController` orbital transfers + real conserved `PhysicalTradeEngine` hangar shuttles
     or spot-trade routes with O(1) idle overhead, strict human Helm yield, and SQLite persistence.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Callable
import uuid

from .trade import COMMODITY_SPECS, CURRENCY_MINOR_PER_CR

VALID_CHARTER_MODES = ("HANGAR_SHUTTLE", "SPOT_TRADE", "BELT_MINING")
MAX_CHARTER_RUNS = 20


def career_rank_for_score(score: int) -> tuple[str, int]:
    """Deterministically map career score to `(rank_title, next_rank_threshold)`."""
    s = max(0, int(score))
    if s >= 100:
        return "SOL MAGNATE", 100
    if s >= 50:
        return "SQUADRON FACTOR", 100
    if s >= 20:
        return "INDEPENDENT CAPTAIN", 50
    if s >= 5:
        return "BELT PROSPECTOR", 20
    return "CADET COURIER", 5


def _receipt_belongs_to_account(rcpt: dict[str, Any], account_id: str) -> bool:
    aid = str(account_id)
    for k in (
        "owner_account_id",
        "from_account_id",
        "to_account_id",
        "buyer_account_id",
        "assigned_account_id",
        "principal_id",
    ):
        if str(rcpt.get(k) or "") == aid:
            return True
    return False


@dataclass
class FleetCharter:
    """Persisted multi-leg autonomous station-to-station supply charter for a player ship."""

    charter_id: str
    ship_id: str
    owner_account_id: str
    authorized_by: str
    mode: str  # HANGAR_SHUTTLE | SPOT_TRADE | BELT_MINING
    source_station_id: str
    dest_station_id: str
    commodity_id: str
    amount_kg: float
    deposit_id: str | None = None
    max_runs: int = 5
    runs_completed: int = 0
    total_moved_kg: float = 0.0
    total_net_profit_minor: int = 0
    status: str = "ACTIVE"  # ACTIVE | PAUSED | COMPLETED | CANCELLED
    phase: str = "IDLE_AT_SOURCE"  # IDLE_AT_SOURCE | TRANSIT_OUTBOUND | IDLE_AT_DEST | TRANSIT_RETURN | COMPLETED
    pause_reason: str | None = None
    active_plan_id: str | None = None
    last_buy_cost_minor: int = 0
    created_ns: int = 0
    updated_ns: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "charter_id": self.charter_id,
            "ship_id": self.ship_id,
            "owner_account_id": self.owner_account_id,
            "authorized_by": self.authorized_by,
            "mode": self.mode,
            "source_station_id": self.source_station_id,
            "dest_station_id": self.dest_station_id,
            "commodity_id": self.commodity_id,
            "deposit_id": self.deposit_id,
            "amount_kg": round(float(self.amount_kg), 2),
            "max_runs": int(self.max_runs),
            "runs_completed": int(self.runs_completed),
            "total_moved_kg": round(float(self.total_moved_kg), 2),
            "total_net_profit_minor": int(self.total_net_profit_minor),
            "total_net_profit_cr": round(int(self.total_net_profit_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "status": self.status,
            "phase": self.phase,
            "pause_reason": self.pause_reason,
            "active_plan_id": self.active_plan_id,
            "last_buy_cost_minor": int(self.last_buy_cost_minor),
            "created_ns": int(self.created_ns),
            "updated_ns": int(self.updated_ns),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "FleetCharter":
        return cls(
            charter_id=str(raw["charter_id"]),
            ship_id=str(raw["ship_id"]),
            owner_account_id=str(raw["owner_account_id"]),
            authorized_by=str(raw.get("authorized_by", raw["owner_account_id"])),
            mode=str(raw.get("mode", "HANGAR_SHUTTLE")).upper(),
            source_station_id=str(raw["source_station_id"]),
            dest_station_id=str(raw["dest_station_id"]),
            commodity_id=str(raw["commodity_id"]),
            deposit_id=str(raw["deposit_id"]) if raw.get("deposit_id") else None,
            amount_kg=float(raw.get("amount_kg", 100.0)),
            max_runs=max(1, min(MAX_CHARTER_RUNS, int(raw.get("max_runs", 5)))),
            runs_completed=max(0, int(raw.get("runs_completed", 0))),
            total_moved_kg=max(0.0, float(raw.get("total_moved_kg", 0.0))),
            total_net_profit_minor=int(raw.get("total_net_profit_minor", 0)),
            status=str(raw.get("status", "PAUSED")).upper(),
            phase=str(raw.get("phase", "IDLE_AT_SOURCE")).upper(),
            pause_reason=str(raw["pause_reason"]) if raw.get("pause_reason") else None,
            active_plan_id=str(raw["active_plan_id"]) if raw.get("active_plan_id") else None,
            last_buy_cost_minor=max(0, int(raw.get("last_buy_cost_minor", 0))),
            created_ns=int(raw.get("created_ns", 0)),
            updated_ns=int(raw.get("updated_ns", 0)),
        )


class FleetCharterDirector:
    """Manages player Fleet Charters using real AutonomyController & conserved PhysicalTradeEngine."""

    def __init__(
        self,
        catalogue: Any,
        scheduler: Any,
        autonomy: Any,
        trade: Any,
        runtime: Any,
        *,
        mining: Any | None = None,
        world: Any | None = None,
        on_charter_mutated: Callable[[str], None] | None = None,
    ) -> None:
        self.catalogue = catalogue
        self.scheduler = scheduler
        self.autonomy = autonomy
        self.trade = trade
        self.runtime = runtime
        self.mining = mining
        self.world = world
        self.on_charter_mutated = on_charter_mutated
        self.charters: dict[str, FleetCharter] = {}  # keyed by ship_id (at most 1 current charter per ship)
        self.completed_charter_runs_by_account: dict[str, int] = {}
        self.revision: int = 1

    def get_charter_for_ship(self, ship_id: str) -> dict[str, Any]:
        ch = self.charters.get(str(ship_id))
        return {
            "ok": True,
            "ship_id": str(ship_id),
            "charter": ch.to_dict() if ch is not None else None,
            "revision": int(self.revision),
        }

    def pause_ship_charter(self, ship_id: str, *, reason: str, now_ns: int | None = None) -> bool:
        ch = self.charters.get(str(ship_id))
        if ch is None or ch.status != "ACTIVE":
            return False
        ch.status = "PAUSED"
        ch.pause_reason = str(reason)
        if now_ns is not None:
            ch.updated_ns = int(now_ns)
        self.revision += 1
        return True

    def start_charter(
        self,
        ship_id: str,
        *,
        mode: str = "HANGAR_SHUTTLE",
        source_station_id: str | None = None,
        dest_station_id: str = "",
        commodity_id: str = "",
        deposit_id: str | None = None,
        amount_kg: float | None = None,
        max_runs: int = 5,
        principal_id: str,
        now_ns: int,
    ) -> dict[str, Any]:
        sid = str(ship_id)
        node = self.scheduler.nodes.get(sid)
        rec = self.runtime.registry.get(sid) if self.runtime is not None else None
        if node is None or rec is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed", "http_status": 400}

        mode_u = str(mode or "HANGAR_SHUTTLE").strip().upper()
        if mode_u not in VALID_CHARTER_MODES:
            return {"ok": False, "reason": f"invalid_charter_mode:{mode_u}", "http_status": 400}

        dep_id_clean: str | None = None
        if mode_u == "BELT_MINING":
            if self.mining is None:
                return {"ok": False, "reason": "mining_unavailable", "http_status": 400}
            dep_id_clean = str(deposit_id or "").strip()
            if not dep_id_clean:
                # Default to first non-depleted deposit on the ship's current body
                for did_c, d_obj in sorted(self.mining.deposits.items()):
                    if d_obj.parent_body_id == node.primary_body_id and d_obj.remaining_minor > 0:
                        dep_id_clean = did_c
                        break
            dep_obj = self.mining.deposits.get(dep_id_clean)
            if dep_obj is None:
                return {"ok": False, "reason": f"unknown_deposit:{dep_id_clean}", "http_status": 404}
            if int(dep_obj.remaining_minor) <= 0:
                return {"ok": False, "reason": "deposit_depleted", "http_status": 400}
            cid = str(dep_obj.commodity_id)
            src_st = str(source_station_id or "").strip()
            if not src_st:
                if (
                    node.docked_station_id
                    and node.docked_station_id in self.catalogue.stations
                    and self.catalogue.stations[node.docked_station_id].parent_body_id == dep_obj.parent_body_id
                ):
                    src_st = str(node.docked_station_id)
                else:
                    for cand_sid in sorted(self.catalogue.stations.keys()):
                        st_o = self.catalogue.stations[cand_sid]
                        if st_o.public_visible and st_o.parent_body_id == dep_obj.parent_body_id:
                            src_st = cand_sid
                            break
            if src_st not in self.catalogue.stations or not self.catalogue.stations[src_st].public_visible:
                return {"ok": False, "reason": f"unknown_source_station:{src_st}", "http_status": 400}
            if self.catalogue.stations[src_st].parent_body_id != dep_obj.parent_body_id:
                return {"ok": False, "reason": "deposit_different_body", "http_status": 400}
            dst_st = src_st
        else:
            cid = str(commodity_id or "").strip()
            if cid not in COMMODITY_SPECS:
                return {"ok": False, "reason": f"unknown_commodity:{cid}", "http_status": 400}

            dst_st = str(dest_station_id or "").strip()
            if dst_st not in self.catalogue.stations or not self.catalogue.stations[dst_st].public_visible:
                return {"ok": False, "reason": f"unknown_dest_station:{dst_st}", "http_status": 400}

            src_st = str(source_station_id or "").strip()
            if not src_st:
                if node.docked_station_id and node.docked_station_id in self.catalogue.stations:
                    src_st = str(node.docked_station_id)
                else:
                    for cand_sid in sorted(self.catalogue.stations.keys()):
                        st_o = self.catalogue.stations[cand_sid]
                        if st_o.public_visible and st_o.parent_body_id == node.primary_body_id and cand_sid != dst_st:
                            src_st = cand_sid
                            break
            if src_st not in self.catalogue.stations or not self.catalogue.stations[src_st].public_visible:
                return {"ok": False, "reason": f"unknown_source_station:{src_st}", "http_status": 400}
            if src_st == dst_st:
                return {"ok": False, "reason": "identical_source_and_dest", "http_status": 400}

        try:
            runs_i = int(max_runs)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "invalid_max_runs", "http_status": 400}
        if runs_i < 1 or runs_i > MAX_CHARTER_RUNS:
            return {"ok": False, "reason": "invalid_max_runs", "max_runs": MAX_CHARTER_RUNS, "http_status": 400}

        cap_kg = max(10.0, float(node.engineering.cargo_cap_kg))
        amt_kg = cap_kg if amount_kg is None else max(1.0, min(cap_kg, float(amount_kg)))
        owner_id = str(getattr(rec, "owner_account_id", None) or principal_id)

        ch = FleetCharter(
            charter_id=f"ch_{uuid.uuid4().hex[:8]}",
            ship_id=sid,
            owner_account_id=owner_id,
            authorized_by=str(principal_id),
            mode=mode_u,
            source_station_id=src_st,
            dest_station_id=dst_st,
            commodity_id=cid,
            deposit_id=dep_id_clean,
            amount_kg=amt_kg,
            max_runs=runs_i,
            status="ACTIVE",
            phase="IDLE_AT_SOURCE",
            created_ns=int(now_ns),
            updated_ns=int(now_ns),
        )
        self.charters[sid] = ch
        self.revision += 1

        # Immediately attempt to dispatch first leg (or pause cleanly if human holds helm / missing cargo)
        evs = self._step_one(ch, int(now_ns))
        if self.on_charter_mutated is not None:
            self.on_charter_mutated(sid)
        return {
            "ok": True,
            "charter": ch.to_dict(),
            "events": evs,
        }

    def control_charter(
        self,
        ship_id: str,
        *,
        action: str,
        now_ns: int,
    ) -> dict[str, Any]:
        sid = str(ship_id)
        act = str(action or "").strip().lower()
        ch = self.charters.get(sid)
        if ch is None:
            return {"ok": False, "reason": "no_charter_for_ship", "http_status": 404}
        if act == "pause":
            if ch.status == "ACTIVE":
                ch.status = "PAUSED"
                ch.pause_reason = "operator_paused"
                ch.updated_ns = int(now_ns)
                self.revision += 1
        elif act == "resume":
            if ch.status == "PAUSED":
                ch.status = "ACTIVE"
                ch.pause_reason = None
                ch.updated_ns = int(now_ns)
                self.revision += 1
                self._step_one(ch, int(now_ns))
            else:
                return {"ok": False, "reason": f"cannot_resume:{ch.status}", "http_status": 400}
        elif act in ("cancel", "stop"):
            ch.status = "CANCELLED"
            ch.pause_reason = "operator_cancelled"
            ch.updated_ns = int(now_ns)
            self.revision += 1
        else:
            return {"ok": False, "reason": f"invalid_charter_action:{act}", "http_status": 400}
        if self.on_charter_mutated is not None:
            self.on_charter_mutated(sid)
        return {"ok": True, "charter": ch.to_dict()}

    def _auto_refuel_if_needed(self, ch: FleetCharter, node: Any) -> None:
        cap = float(node.engineering.main_fuel_cap_kg)
        cur = float(node.engineering.main_fuel_kg)
        if cap > 1.0 and cur < 0.45 * cap:
            need = max(10.0, cap - cur)
            self.trade.request_service(
                ship_id=ch.ship_id,
                principal_id=ch.owner_account_id,
                request={"service": "refuel_main", "amount_kg": need},
            )

    def _dispatch_flight(self, ch: FleetCharter, target_station_id: str, now_ns: int) -> tuple[bool, str | None]:
        plan_res = self.autonomy.request_transfer_plans(
            ship_id=ch.ship_id,
            principal_id=ch.authorized_by,
            request={"dest_station_id": str(target_station_id), "arrival_mode": "DOCK"},
        )
        if not plan_res.get("ok") or not plan_res.get("candidates"):
            return False, f"route_infeasible:{plan_res.get('reason', 'no_candidates')}"
        cands = list(plan_res["candidates"])
        chosen = next((c for c in cands if str(c.get("profile_name", "")).upper() == "BALANCED"), cands[0])
        app_res = self.autonomy.approve_plan(
            str(chosen["plan_id"]),
            ch.authorized_by,
            {
                "candidate_hash": str(chosen["candidate_hash"]),
                "offline_execution_authorized": True,
                "auto_dock_authorized": True,
            },
        )
        if not app_res.get("ok"):
            return False, f"plan_approval_failed:{app_res.get('reason', 'denied')}"
        ch.active_plan_id = str(chosen["plan_id"])
        ch.updated_ns = int(now_ns)
        return True, None

    def _step_one(self, ch: FleetCharter, now_ns: int) -> list[dict[str, Any]]:
        if ch.status != "ACTIVE":
            return []
        node = self.scheduler.nodes.get(ch.ship_id)
        rec = self.runtime.registry.get(ch.ship_id) if self.runtime is not None else None
        if node is None or rec is None or node.fidelity == "DESTROYED" or node.engineering.destroyed:
            ch.status = "CANCELLED"
            ch.pause_reason = "ship_destroyed"
            ch.updated_ns = int(now_ns)
            self.revision += 1
            return []

        # Strict human pilot priority: if any human holds Helm, yield immediately!
        actor = getattr(rec, "actor", None)
        if actor is not None and getattr(getattr(actor, "pilot", None), "owner", None) is not None:
            ch.status = "PAUSED"
            ch.pause_reason = "human_helm_control"
            ch.updated_ns = int(now_ns)
            self.revision += 1
            return []

        # If an autonomous transfer plan is currently running, let AutonomyController fly it!
        active_mp = self.autonomy.active_plan_for_ship(ch.ship_id)
        if active_mp is not None:
            if active_mp.status == "HOLDING":
                ch.status = "PAUSED"
                ch.pause_reason = "plan_holding"
                ch.updated_ns = int(now_ns)
                self.revision += 1
            return []

        if ch.active_plan_id and ch.active_plan_id in self.autonomy.plans:
            prev_mp = self.autonomy.plans[ch.active_plan_id]
            if prev_mp.status in ("ABORTED", "HOLDING", "EXPIRED"):
                ch.status = "PAUSED"
                ch.pause_reason = f"plan_{prev_mp.status.lower()}"
                ch.updated_ns = int(now_ns)
                self.revision += 1
                return []
            if prev_mp.status == "COMPLETED":
                ch.active_plan_id = None

        if ch.mode == "BELT_MINING":
            return self._step_mining_charter(ch, node, int(now_ns))

        if node.fidelity != "DOCKED" or not node.docked_station_id:
            # In free flight with no active plan -> plot to source or dest depending on cargo
            hold_m = self.trade._ship_free_hold_minor_by_cid(ch.ship_id).get(ch.commodity_id, 0)
            target_st = ch.dest_station_id if hold_m > 0 else ch.source_station_id
            ok_fl, err_fl = self._dispatch_flight(ch, target_st, now_ns)
            if not ok_fl:
                ch.status = "PAUSED"
                ch.pause_reason = err_fl
            else:
                ch.phase = "TRANSIT_OUTBOUND" if target_st == ch.dest_station_id else "TRANSIT_RETURN"
            self.revision += 1
            return []

        cur_st = str(node.docked_station_id)
        evs: list[dict[str, Any]] = []

        if cur_st == ch.dest_station_id and ch.phase in ("TRANSIT_OUTBOUND", "IDLE_AT_DEST"):
            # Unload at destination!
            hold_m = self.trade._ship_free_hold_minor_by_cid(ch.ship_id).get(ch.commodity_id, 0)
            moved_kg = 0.0
            if hold_m > 0:
                if ch.mode == "HANGAR_SHUTTLE":
                    dep_r = self.trade.hangar_transfer(
                        ship_id=ch.ship_id,
                        action="deposit",
                        commodity_id=ch.commodity_id,
                        amount_kg=None,
                        principal_id=ch.owner_account_id,
                        epoch_ns=int(now_ns),
                    )
                    if not dep_r.get("ok"):
                        ch.status = "PAUSED"
                        ch.pause_reason = f"dest_hangar_blocked:{dep_r.get('reason', 'error')}"
                        ch.updated_ns = int(now_ns)
                        self.revision += 1
                        return evs
                    moved_kg = float(dep_r.get("moved_kg", 0.0))
                else:
                    wal_id = self.trade.account_wallet_id(ch.owner_account_id)
                    wal_pre = int(self.trade.wallets[wal_id]["balance_minor"])
                    sell_r = self.trade.execute_trade(
                        ship_id=ch.ship_id,
                        principal_id=ch.owner_account_id,
                        action="sell",
                        commodity_id=ch.commodity_id,
                        amount_kg=float(hold_m) * float(COMMODITY_SPECS[ch.commodity_id].kg_per_minor_unit),
                        immediate=True,
                    )
                    if not sell_r.get("ok"):
                        ch.status = "PAUSED"
                        ch.pause_reason = f"dest_sell_blocked:{sell_r.get('reason', 'error')}"
                        ch.updated_ns = int(now_ns)
                        self.revision += 1
                        return evs
                    wal_post = int(self.trade.wallets[wal_id]["balance_minor"])
                    rev_minor = max(0, wal_post - wal_pre)
                    ch.total_net_profit_minor += (rev_minor - int(ch.last_buy_cost_minor))
                    ch.last_buy_cost_minor = 0
                    moved_kg = float(hold_m) * float(COMMODITY_SPECS[ch.commodity_id].kg_per_minor_unit)

            ch.runs_completed += 1
            ch.total_moved_kg += moved_kg
            self.completed_charter_runs_by_account[ch.owner_account_id] = (
                self.completed_charter_runs_by_account.get(ch.owner_account_id, 0) + 1
            )
            ch.updated_ns = int(now_ns)
            evs.append({
                "kind": "pu_charter_leg_completed",
                "ship_id": ch.ship_id,
                "charter_id": ch.charter_id,
                "mode": ch.mode,
                "runs_completed": ch.runs_completed,
                "max_runs": ch.max_runs,
                "moved_kg": round(moved_kg, 2),
                "dest_station_id": ch.dest_station_id,
            })

            if ch.runs_completed >= ch.max_runs:
                ch.status = "COMPLETED"
                ch.phase = "COMPLETED"
                self.revision += 1
                evs.append({
                    "kind": "pu_charter_completed",
                    "ship_id": ch.ship_id,
                    "charter_id": ch.charter_id,
                    "runs_completed": ch.runs_completed,
                    "total_moved_kg": round(ch.total_moved_kg, 2),
                })
                return evs

            self._auto_refuel_if_needed(ch, node)
            ok_ret, err_ret = self._dispatch_flight(ch, ch.source_station_id, now_ns)
            if not ok_ret:
                ch.status = "PAUSED"
                ch.pause_reason = err_ret
            else:
                ch.phase = "TRANSIT_RETURN"
            self.revision += 1
            return evs

        if cur_st == ch.source_station_id:
            if ch.runs_completed >= ch.max_runs:
                ch.status = "COMPLETED"
                ch.phase = "COMPLETED"
                self.revision += 1
                return evs
            self._auto_refuel_if_needed(ch, node)
            hold_m = self.trade._ship_free_hold_minor_by_cid(ch.ship_id).get(ch.commodity_id, 0)
            if hold_m <= 0:
                if ch.mode == "HANGAR_SHUTTLE":
                    wd_r = self.trade.hangar_transfer(
                        ship_id=ch.ship_id,
                        action="withdraw",
                        commodity_id=ch.commodity_id,
                        amount_kg=ch.amount_kg,
                        principal_id=ch.owner_account_id,
                        epoch_ns=int(now_ns),
                    )
                    if not wd_r.get("ok"):
                        ch.status = "PAUSED"
                        ch.pause_reason = f"source_hangar_empty:{wd_r.get('reason', 'empty')}"
                        ch.updated_ns = int(now_ns)
                        self.revision += 1
                        return evs
                else:
                    wal_id = self.trade.account_wallet_id(ch.owner_account_id)
                    wal_pre = int(self.trade.wallets[wal_id]["balance_minor"])
                    buy_r = self.trade.execute_trade(
                        ship_id=ch.ship_id,
                        principal_id=ch.owner_account_id,
                        action="buy",
                        commodity_id=ch.commodity_id,
                        amount_kg=ch.amount_kg,
                        immediate=True,
                    )
                    if not buy_r.get("ok"):
                        ch.status = "PAUSED"
                        ch.pause_reason = f"source_buy_blocked:{buy_r.get('reason', 'error')}"
                        ch.updated_ns = int(now_ns)
                        self.revision += 1
                        return evs
                    wal_post = int(self.trade.wallets[wal_id]["balance_minor"])
                    ch.last_buy_cost_minor = max(0, wal_pre - wal_post)
            ok_out, err_out = self._dispatch_flight(ch, ch.dest_station_id, now_ns)
            if not ok_out:
                ch.status = "PAUSED"
                ch.pause_reason = err_out
            else:
                ch.phase = "TRANSIT_OUTBOUND"
            self.revision += 1
            return evs

        # Docked at another station (positioning flight to source_station_id)
        self._auto_refuel_if_needed(ch, node)
        ok_pos, err_pos = self._dispatch_flight(ch, ch.source_station_id, now_ns)
        if not ok_pos:
            ch.status = "PAUSED"
            ch.pause_reason = err_pos
        else:
            ch.phase = "TRANSIT_RETURN"
        self.revision += 1
        return evs

    def _step_mining_charter(self, ch: FleetCharter, node: Any, now_ns: int) -> list[dict[str, Any]]:
        """Real Newtonian BELT_MINING charter: undock -> RK4 rendezvous -> prospect & laser extract -> return & hangar deposit (PU-37)."""
        evs: list[dict[str, Any]] = []
        if self.mining is None or self.world is None or not ch.deposit_id:
            ch.status = "PAUSED"
            ch.pause_reason = "mining_unavailable"
            ch.updated_ns = int(now_ns)
            self.revision += 1
            return evs

        dep = self.mining.deposits.get(ch.deposit_id)
        hold_m = self.trade._ship_free_hold_minor_by_cid(ch.ship_id).get(ch.commodity_id, 0)

        # Case 1: Docked at home station -> stash/sell mined ore, then launch next run
        if node.fidelity == "DOCKED" and node.docked_station_id:
            cur_st = str(node.docked_station_id)
            if cur_st != ch.source_station_id:
                self._auto_refuel_if_needed(ch, node)
                ok_p, err_p = self._dispatch_flight(ch, ch.source_station_id, now_ns)
                if not ok_p:
                    ch.status = "PAUSED"
                    ch.pause_reason = err_p
                else:
                    ch.phase = "MINING_RETURN"
                self.revision += 1
                return evs

            if hold_m > 0 and ch.phase in ("MINING_RETURN", "IDLE_AT_SOURCE"):
                moved_kg = 0.0
                dep_r = self.trade.hangar_transfer(
                    ship_id=ch.ship_id,
                    action="deposit",
                    commodity_id=ch.commodity_id,
                    amount_kg=None,
                    principal_id=ch.owner_account_id,
                    epoch_ns=int(now_ns),
                )
                if dep_r.get("ok"):
                    moved_kg = float(dep_r.get("moved_kg", 0.0))
                else:
                    # Graceful overflow fallback: sell directly on home station spot market (zero-sum)
                    wal_id = self.trade.account_wallet_id(ch.owner_account_id)
                    wal_pre = int(self.trade.wallets.get(wal_id, {}).get("balance_minor", 0))
                    kg_amt = float(hold_m) * float(COMMODITY_SPECS[ch.commodity_id].kg_per_minor_unit)
                    sell_r = self.trade.execute_trade(
                        ship_id=ch.ship_id,
                        principal_id=ch.owner_account_id,
                        action="sell",
                        commodity_id=ch.commodity_id,
                        amount_kg=kg_amt,
                        immediate=True,
                    )
                    if not sell_r.get("ok"):
                        ch.status = "PAUSED"
                        ch.pause_reason = f"mining_unload_blocked:{sell_r.get('reason', 'error')}"
                        ch.updated_ns = int(now_ns)
                        self.revision += 1
                        return evs
                    wal_post = int(self.trade.wallets.get(wal_id, {}).get("balance_minor", 0))
                    ch.total_net_profit_minor += max(0, wal_post - wal_pre)
                    moved_kg = kg_amt

                ch.runs_completed += 1
                ch.total_moved_kg += moved_kg
                self.completed_charter_runs_by_account[ch.owner_account_id] = (
                    self.completed_charter_runs_by_account.get(ch.owner_account_id, 0) + 1
                )
                ch.updated_ns = int(now_ns)
                evs.append({
                    "kind": "pu_charter_leg_completed",
                    "ship_id": ch.ship_id,
                    "charter_id": ch.charter_id,
                    "mode": "BELT_MINING",
                    "deposit_id": ch.deposit_id,
                    "runs_completed": ch.runs_completed,
                    "max_runs": ch.max_runs,
                    "moved_kg": round(moved_kg, 2),
                    "dest_station_id": ch.source_station_id,
                })

            if ch.runs_completed >= ch.max_runs:
                ch.status = "COMPLETED"
                ch.phase = "COMPLETED"
                self.revision += 1
                evs.append({
                    "kind": "pu_charter_completed",
                    "ship_id": ch.ship_id,
                    "charter_id": ch.charter_id,
                    "mode": "BELT_MINING",
                    "runs_completed": ch.runs_completed,
                    "total_moved_kg": round(ch.total_moved_kg, 2),
                })
                return evs

            if dep is None or int(dep.remaining_minor) <= 0:
                ch.status = "COMPLETED"
                ch.phase = "COMPLETED"
                ch.pause_reason = "deposit_depleted"
                self.revision += 1
                return evs

            self._auto_refuel_if_needed(ch, node)
            ud = self.scheduler.undock_ship(ch.ship_id, int(now_ns), push_off_mps=0.2)
            if not ud.get("ok"):
                ch.status = "PAUSED"
                ch.pause_reason = f"undock_failed:{ud.get('reason', 'error')}"
                ch.updated_ns = int(now_ns)
                self.revision += 1
                return evs
            self.world.sync_ship_actors_from_nodes(ship_ids={ch.ship_id})
            ch.phase = "MINING_TRANSIT_OUT"
            ch.updated_ns = int(now_ns)
            self.revision += 1
            return evs

        # Case 2: Undocked & carrying ore (or deposit gone) -> fly real AutonomyController return to home depot
        if ch.phase == "MINING_RETURN" or hold_m > 0 or dep is None or int(dep.remaining_minor) <= 0:
            ok_ret, err_ret = self._dispatch_flight(ch, ch.source_station_id, now_ns)
            if not ok_ret:
                ch.status = "PAUSED"
                ch.pause_reason = err_ret
            else:
                ch.phase = "MINING_RETURN"
            ch.updated_ns = int(now_ns)
            self.revision += 1
            return evs

        # Case 3: Undocked & transiting toward asteroid deposit via real RK4 RENDEZVOUS_TARGET (zero teleport!)
        dt_budget_s = max(0.0, (int(now_ns) - int(ch.updated_ns)) / 1_000_000_000.0)
        if dt_budget_s <= 1e-6:
            return evs
        rv_step = self.world._step_charter_rendezvous_to_deposit(
            ch.ship_id,
            ch.deposit_id,
            max_sim_s=min(900.0, dt_budget_s),
            target_epoch_ns=int(now_ns),
        )
        ch.updated_ns = int(now_ns)
        if not rv_step.get("ok"):
            ch.status = "PAUSED"
            ch.pause_reason = f"mining_rendezvous_failed:{rv_step.get('reason', 'error')}"
            self.revision += 1
            return evs
        if not rv_step.get("reached"):
            # Still flying physically along orbital rendezvous trajectory
            ch.phase = "MINING_TRANSIT_OUT"
            return evs

        # Reached ON_STATION (<= 250m, <= 3.0 m/s): prospect if needed & run real conserved laser extraction!
        if not dep.is_surveyed(account_id=ch.owner_account_id, ship_id=ch.ship_id):
            pr = self.world.prospect_ship_deposit(
                ch.ship_id,
                deposit_id=ch.deposit_id,
                principal_id=ch.owner_account_id,
                session=f"{ch.owner_account_id}:charter",
                epoch_ns=int(now_ns),
            )
            if not pr.get("ok"):
                ch.status = "PAUSED"
                ch.pause_reason = f"mining_prospect_failed:{pr.get('reason', 'error')}"
                self.revision += 1
                return evs

        free_kg = self.trade.ship_free_cargo_kg(ch.ship_id)
        want_kg = min(float(ch.amount_kg), free_kg, 120.0)
        if want_kg >= 1.0:
            ex = self.world.extract_ship_deposit(
                ch.ship_id,
                deposit_id=ch.deposit_id,
                amount_kg=want_kg,
                principal_id=ch.owner_account_id,
                session=f"{ch.owner_account_id}:charter",
                epoch_ns=int(now_ns),
            )
            if not ex.get("ok"):
                # Recharge / cool down next step if capacitor or thermal limit hit
                rsn = str(ex.get("reason", "extract_failed"))
                if rsn in ("capacitor_low", "thermal_tripped"):
                    return evs
                ch.status = "PAUSED"
                ch.pause_reason = f"mining_extract_failed:{rsn}"
                self.revision += 1
                return evs

        # Ore loaded in hold -> dispatch real AutonomyController return to home depot!
        ok_ret, err_ret = self._dispatch_flight(ch, ch.source_station_id, now_ns)
        if not ok_ret:
            ch.status = "PAUSED"
            ch.pause_reason = err_ret
        else:
            ch.phase = "MINING_RETURN"
        self.revision += 1
        return evs

    def advance_to(self, now_ns: int) -> list[dict[str, Any]]:
        """O(1) idle fast-path step advancing active Fleet Charters."""
        if not self.charters:
            return []
        has_active = False
        for ch in self.charters.values():
            if ch.status == "ACTIVE":
                has_active = True
                break
        if not has_active:
            return []
        evs: list[dict[str, Any]] = []
        for sid in sorted(self.charters.keys()):
            ch = self.charters[sid]
            if ch.status == "ACTIVE":
                evs.extend(self._step_one(ch, int(now_ns)))
        return evs

    def export_state(self) -> dict[str, Any]:
        return {
            "revision": int(self.revision),
            "charters": [ch.to_dict() for _sid, ch in sorted(self.charters.items())],
            "completed_charter_runs_by_account": {
                str(k): int(v) for k, v in sorted(self.completed_charter_runs_by_account.items())
            },
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        if not isinstance(saved, dict):
            return
        self.revision = max(1, int(saved.get("revision", 1)))
        self.charters = {}
        for item in saved.get("charters", ()):
            if isinstance(item, dict) and item.get("ship_id"):
                ch = FleetCharter.from_dict(item)
                self.charters[ch.ship_id] = ch
        raw_runs = saved.get("completed_charter_runs_by_account") or {}
        self.completed_charter_runs_by_account = {str(k): max(0, int(v)) for k, v in raw_runs.items()}


def build_career_logbook(
    *,
    account_id: str,
    trade: Any,
    runtime: Any,
    scheduler: Any,
    auth: Any,
    charters: FleetCharterDirector | None = None,
) -> dict[str, Any]:
    """Build strictly owner-scoped Career Logbook, net worth & custody receipt audit (PU-35)."""
    aid = str(account_id)
    acct = auth.get_account(aid) if auth is not None else None
    if isinstance(acct, dict):
        disp_name = str(acct.get("display_name") or aid)
    elif acct is not None:
        disp_name = str(getattr(acct, "display_name", aid) or aid)
    else:
        disp_name = aid

    wal_id = trade.account_wallet_id(aid)
    wal_minor = int(trade.wallets.get(wal_id, {}).get("balance_minor", 0))
    wallet_cr = round(wal_minor / float(CURRENCY_MINOR_PER_CR), 2)

    earned_minor = 0
    spent_minor = 0
    tx_rows: list[dict[str, Any]] = []
    for m in trade.money_ledger:
        dw = str(m.get("debit_wallet", ""))
        cw = str(m.get("credit_wallet", ""))
        amt = int(m.get("amount_minor", 0))
        if cw == wal_id:
            earned_minor += amt
            tx_rows.append({
                "event_seq": int(m.get("event_seq", 0)),
                "direction": "CREDIT",
                "amount_cr": round(amt / float(CURRENCY_MINOR_PER_CR), 2),
                "reason": str(m.get("reason", "")),
                "settlement_ref": str(m.get("settlement_ref", "")),
            })
        elif dw == wal_id:
            spent_minor += amt
            tx_rows.append({
                "event_seq": int(m.get("event_seq", 0)),
                "direction": "DEBIT",
                "amount_cr": round(amt / float(CURRENCY_MINOR_PER_CR), 2),
                "reason": str(m.get("reason", "")),
                "settlement_ref": str(m.get("settlement_ref", "")),
            })

    my_receipts: list[dict[str, Any]] = []
    asteroids_mined_kg = 0.0
    refinery_batches = 0
    wrecks_salvaged = 0
    hulls_purchased = 0
    crises_resolved = 0
    crew_sent_cr = 0.0
    crew_recv_cr = 0.0
    for rcpt in trade.custody_receipts.values():
        if not isinstance(rcpt, dict) or not _receipt_belongs_to_account(rcpt, aid):
            continue
        my_receipts.append(dict(rcpt))
        rk = str(rcpt.get("kind", "")).upper()
        if rk == "ASTEROID_EXTRACTION":
            asteroids_mined_kg += float(rcpt.get("mass_kg", 0.0))
        elif rk == "REFINERY_OUTPUT":
            refinery_batches += int(rcpt.get("batches", 1))
        elif rk in ("HULL_SALVAGE_DELIVERY", "TOW_RESCUE_DOCK"):
            wrecks_salvaged += 1
        elif rk == "SHIPYARD_PURCHASE":
            hulls_purchased += 1
        elif rk == "CRISIS_RESOLVED":
            crises_resolved += 1
        elif rk == "CREW_PAYMENT":
            if str(rcpt.get("from_account_id", "")) == aid:
                crew_sent_cr += float(rcpt.get("amount_cr", 0.0))
            if str(rcpt.get("to_account_id", "")) == aid:
                crew_recv_cr += float(rcpt.get("amount_cr", 0.0))

    my_receipts.sort(key=lambda r: (-int(r.get("epoch_ns", 0)), str(r.get("receipt_id", ""))))

    contracts_completed = sum(
        1 for c in trade.contracts.values()
        if c.status == "COMPLETED" and str(c.assigned_account_id or "") == aid
    )
    bounties_claimed = sum(
        1 for b in trade.bounties.values()
        if str(b.get("status", "")) == "CLAIMED" and str(b.get("assigned_account_id") or "") == aid
    )

    # Personal Hangar inventory summary across ALL stations for this account
    hangar_by_st: dict[str, dict[str, Any]] = {}
    hangar_total_kg = 0.0
    for (s_id, o_id, cid), qty in sorted(trade.hangar_storage.items()):
        if o_id != aid or int(qty) <= 0:
            continue
        sp = COMMODITY_SPECS.get(cid)
        if sp is None:
            continue
        m_kg = float(qty) * float(sp.kg_per_minor_unit)
        hangar_total_kg += m_kg
        b = hangar_by_st.setdefault(s_id, {"station_id": s_id, "used_kg": 0.0, "item_count": 0})
        b["used_kg"] = round(float(b["used_kg"]) + m_kg, 2)
        b["item_count"] = int(b["item_count"]) + 1

    # Owned ships + visible charters
    owned_ships: list[dict[str, Any]] = []
    active_charters: list[dict[str, Any]] = []
    vis_sids = set(auth.visible_ship_ids(aid)) if auth is not None else set()
    for sid, rec in sorted(runtime.registry._records.items()):
        if rec.kind != "SHIP":
            continue
        ch_obj = charters.charters.get(sid) if charters is not None else None
        if ch_obj is not None and sid in vis_sids:
            active_charters.append(ch_obj.to_dict())
        if str(rec.owner_account_id or "") != aid:
            continue
        nd = scheduler.nodes.get(sid)
        owned_ships.append({
            "ship_id": sid,
            "hull_id": str(rec.manifest.get("hull_id", "lab_courier")),
            "fidelity": nd.fidelity if nd is not None else rec.fidelity,
            "docked_station_id": nd.docked_station_id if nd is not None else None,
            "charter_status": ch_obj.status if ch_obj is not None else None,
        })

    standing_map = trade.get_account_standing(aid)
    total_standing_pts = sum(int(v.get("points", 0)) for v in standing_map.values())
    charter_runs = int(charters.completed_charter_runs_by_account.get(aid, 0)) if charters is not None else 0
    career_score = (
        total_standing_pts
        + 3 * contracts_completed
        + 4 * bounties_claimed
        + 2 * refinery_batches
        + 2 * charter_runs
        + 2 * wrecks_salvaged
        + 5 * crises_resolved
        + int(asteroids_mined_kg // 100.0)
    )
    rank_title, next_rank_score = career_rank_for_score(career_score)

    return {
        "ok": True,
        "account_id": aid,
        "display_name": disp_name,
        "rank": rank_title,
        "career_score": int(career_score),
        "next_rank_score": int(next_rank_score),
        "wallet_cr": wallet_cr,
        "total_earned_cr": round(earned_minor / float(CURRENCY_MINOR_PER_CR), 2),
        "total_spent_cr": round(spent_minor / float(CURRENCY_MINOR_PER_CR), 2),
        "net_profit_cr": round((earned_minor - spent_minor) / float(CURRENCY_MINOR_PER_CR), 2),
        "stats": {
            "contracts_completed": int(contracts_completed),
            "bounties_claimed": int(bounties_claimed),
            "asteroids_mined_kg": round(asteroids_mined_kg, 2),
            "refinery_batches_completed": int(refinery_batches),
            "charter_runs_completed": int(charter_runs),
            "wrecks_salvaged": int(wrecks_salvaged),
            "hulls_purchased": int(hulls_purchased),
            "crises_resolved": int(crises_resolved),
            "crew_payments_sent_cr": round(crew_sent_cr, 2),
            "crew_payments_received_cr": round(crew_recv_cr, 2),
            "hangar_total_kg": round(hangar_total_kg, 2),
            "owned_ship_count": len(owned_ships),
        },
        "faction_standing": standing_map,
        "hangar_stations": list(hangar_by_st.values()),
        "owned_ships": owned_ships,
        "charters": active_charters,
        "recent_receipts": my_receipts[:15],
        "recent_transactions": list(reversed(tx_rows[-12:])),
    }
