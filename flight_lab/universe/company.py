"""Authoritative Persistent Universe Company Economics & Multi-Ship Fleet Logistics (Living Sol Phase 3 · ADR-165).

Owns:
- `ShippingCompany` accounts backed by zero-sum `wallet_company_{company_id}` wallets inside
  `PhysicalTradeEngine` (strictly reconciled in `reconcile_ledger()`).
- Categorized double-entry operating P&L (`FREIGHT_REVENUE`, `CARGO_SALE`, `CARGO_PURCHASE`,
  `FUEL`, `WAGES`, `MAINTENANCE`, `PROVISIONS`, `SPARES`, `CAPITAL_IN`, `CAPITAL_OUT`).
- Member roles (`OWNER`, `DIRECTOR`, `DISPATCHER`, `PILOT`) with strict privacy isolation:
  company books and shared `company_storage` never expose any member's personal wallet or personal hangar.
- Multi-leg, multi-vessel `CompanyRoute` dispatch executing real `AutonomyController` orbital flights
  with finite fuel, wear, and cargo custody (never awarding money for abstract timers).
- Safe loss, diversion, grant-revocation, and owner-takeover recovery that releases every unused
  shared-stock reservation while keeping onboard `CargoLot`s intact and books reconciled.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re
from typing import Any, Callable
import uuid

from .clock import NS_PER_SECOND
from .trade import COMMODITY_SPECS, CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT

COMPANY_CONFIG_KEY = "_pu_companies"

VALID_COMPANY_ROLES = ("OWNER", "DIRECTOR", "DISPATCHER", "PILOT")
VALID_PNL_CATEGORIES = (
    "CAPITAL_IN",
    "CAPITAL_OUT",
    "FREIGHT_REVENUE",
    "CARGO_SALE",
    "CARGO_PURCHASE",
    "FUEL",
    "WAGES",
    "MAINTENANCE",
    "PROVISIONS",
    "SPARES",
    "PASSENGER_REVENUE",
    "PASSENGER_REFUND",
    "OTHER_REVENUE",
    "OTHER",
)
REVENUE_CATEGORIES = frozenset(("FREIGHT_REVENUE", "CARGO_SALE", "PASSENGER_REVENUE", "OTHER_REVENUE"))
EXPENSE_CATEGORIES = frozenset(("CARGO_PURCHASE", "FUEL", "WAGES", "MAINTENANCE", "PROVISIONS", "SPARES", "PASSENGER_REFUND", "OTHER"))


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", str(text or "company").strip().lower()).strip("_")
    return (cleaned or "company")[:18]


def _canonical_digest(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass
class CompanyRouteLeg:
    source_station_id: str
    dest_station_id: str
    commodity_id: str
    amount_kg: float = 150.0
    source_mode: str = "STATION_MARKET"  # STATION_MARKET | COMPANY_STOCK
    dest_mode: str = "STATION_MARKET"    # STATION_MARKET | COMPANY_STOCK

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_station_id": self.source_station_id,
            "dest_station_id": self.dest_station_id,
            "commodity_id": self.commodity_id,
            "amount_kg": round(float(self.amount_kg), 2),
            "source_mode": self.source_mode,
            "dest_mode": self.dest_mode,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CompanyRouteLeg":
        return cls(
            source_station_id=str(d["source_station_id"]),
            dest_station_id=str(d["dest_station_id"]),
            commodity_id=str(d["commodity_id"]),
            amount_kg=max(1.0, float(d.get("amount_kg", 150.0))),
            source_mode=str(d.get("source_mode", "STATION_MARKET")).upper(),
            dest_mode=str(d.get("dest_mode", "STATION_MARKET")).upper(),
        )


@dataclass
class CompanyShipAssignment:
    ship_id: str
    authorized_by: str
    leg_index: int = 0
    status: str = "ACTIVE"  # ACTIVE | PAUSED | COMPLETED | LOST
    pause_reason: str | None = None
    active_plan_id: str | None = None
    active_reservation_id: str | None = None
    runs_completed: int = 0
    moved_kg: float = 0.0
    updated_ns: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ship_id": self.ship_id,
            "authorized_by": self.authorized_by,
            "leg_index": int(self.leg_index),
            "status": self.status,
            "pause_reason": self.pause_reason,
            "active_plan_id": self.active_plan_id,
            "active_reservation_id": self.active_reservation_id,
            "runs_completed": int(self.runs_completed),
            "moved_kg": round(float(self.moved_kg), 2),
            "updated_ns": int(self.updated_ns),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CompanyShipAssignment":
        return cls(
            ship_id=str(d["ship_id"]),
            authorized_by=str(d.get("authorized_by", "")),
            leg_index=int(d.get("leg_index", 0)),
            status=str(d.get("status", "ACTIVE")).upper(),
            pause_reason=d.get("pause_reason"),
            active_plan_id=d.get("active_plan_id"),
            active_reservation_id=d.get("active_reservation_id"),
            runs_completed=int(d.get("runs_completed", 0)),
            moved_kg=float(d.get("moved_kg", 0.0)),
            updated_ns=int(d.get("updated_ns", 0)),
        )


@dataclass
class CompanyRoute:
    route_id: str
    company_id: str
    title: str
    legs: list[CompanyRouteLeg] = field(default_factory=list)
    assignments: dict[str, CompanyShipAssignment] = field(default_factory=dict)
    target_runs: int = 4
    runs_completed: int = 0
    total_moved_kg: float = 0.0
    status: str = "ACTIVE"  # ACTIVE | PAUSED | COMPLETED | CANCELLED
    created_by: str = "acc_captain"
    created_ns: int = 0
    updated_ns: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "route_id": self.route_id,
            "company_id": self.company_id,
            "title": self.title,
            "legs": [leg.to_dict() for leg in self.legs],
            "assignments": [self.assignments[k].to_dict() for k in sorted(self.assignments.keys())],
            "target_runs": int(self.target_runs),
            "runs_completed": int(self.runs_completed),
            "total_moved_kg": round(float(self.total_moved_kg), 2),
            "status": self.status,
            "created_by": self.created_by,
            "created_ns": int(self.created_ns),
            "updated_ns": int(self.updated_ns),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CompanyRoute":
        legs = [CompanyRouteLeg.from_dict(x) for x in d.get("legs", ()) if isinstance(x, dict)]
        assigns: dict[str, CompanyShipAssignment] = {}
        for item in d.get("assignments", ()):
            if isinstance(item, dict) and item.get("ship_id"):
                a = CompanyShipAssignment.from_dict(item)
                assigns[a.ship_id] = a
        return cls(
            route_id=str(d["route_id"]),
            company_id=str(d["company_id"]),
            title=str(d.get("title", "Company Supply Route")),
            legs=legs,
            assignments=assigns,
            target_runs=max(1, int(d.get("target_runs", 4))),
            runs_completed=int(d.get("runs_completed", 0)),
            total_moved_kg=float(d.get("total_moved_kg", 0.0)),
            status=str(d.get("status", "ACTIVE")).upper(),
            created_by=str(d.get("created_by", "acc_captain")),
            created_ns=int(d.get("created_ns", 0)),
            updated_ns=int(d.get("updated_ns", 0)),
        )


@dataclass
class ShippingCompany:
    company_id: str
    name: str
    owner_account_id: str
    wallet_id: str
    members: dict[str, str] = field(default_factory=dict)
    ship_ids: list[str] = field(default_factory=list)
    pnl_totals_minor: dict[str, int] = field(default_factory=dict)
    ledger_entries: list[dict[str, Any]] = field(default_factory=list)
    alerts: list[dict[str, Any]] = field(default_factory=list)
    created_ns: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "company_id": self.company_id,
            "name": self.name,
            "owner_account_id": self.owner_account_id,
            "wallet_id": self.wallet_id,
            "members": {str(k): str(v) for k, v in sorted(self.members.items())},
            "ship_ids": list(self.ship_ids),
            "pnl_totals_minor": {str(k): int(v) for k, v in sorted(self.pnl_totals_minor.items())},
            "ledger_entries": list(self.ledger_entries[-200:]),
            "alerts": list(self.alerts[-60:]),
            "created_ns": int(self.created_ns),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ShippingCompany":
        return cls(
            company_id=str(d["company_id"]),
            name=str(d.get("name", "Independent Lines")),
            owner_account_id=str(d["owner_account_id"]),
            wallet_id=str(d["wallet_id"]),
            members={str(k): str(v).upper() for k, v in (d.get("members") or {}).items()},
            ship_ids=[str(s) for s in d.get("ship_ids", ())],
            pnl_totals_minor={str(k): int(v) for k, v in (d.get("pnl_totals_minor") or {}).items()},
            ledger_entries=[dict(e) for e in d.get("ledger_entries", ()) if isinstance(e, dict)],
            alerts=[dict(a) for a in d.get("alerts", ()) if isinstance(a, dict)],
            created_ns=int(d.get("created_ns", 0)),
        )


class CompanyLogisticsDirector:
    """Authoritative director for transport companies, double-entry fleet books, shared stock & multi-vessel routes."""

    def __init__(
        self,
        *,
        world: Any = None,
        on_mutated: Callable[[str | None], None] | None = None,
    ) -> None:
        self.world = world
        self.on_mutated = on_mutated
        self.companies: dict[str, ShippingCompany] = {}
        self.routes: dict[str, CompanyRoute] = {}
        self.last_step_ns: int = 0
        self._seq: int = 0
        self._command_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _check_idempotent(
        self,
        principal_id: str,
        command_id: str | None,
        payload: dict[str, Any],
    ) -> tuple[str | None, str | None, dict[str, Any] | None]:
        if not command_id:
            return None, None, None
        key = (str(principal_id), str(command_id))
        dig = _canonical_digest(payload)
        prev = self._command_cache.get(key)
        if prev is not None:
            prev_dig, prev_res = prev
            if prev_dig != dig:
                return key[1], dig, {"ok": False, "reason": "command_id_conflict", "http_status": 409}
            return key[1], dig, {**prev_res, "replayed": True}
        return key[1], dig, None

    def _store_idempotent(
        self,
        principal_id: str,
        cmd_id: str | None,
        dig: str | None,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        if cmd_id and dig and not result.get("replayed") and result.get("reason") != "command_id_conflict":
            self._command_cache[(str(principal_id), str(cmd_id))] = (dig, dict(result))
            if len(self._command_cache) > 512:
                self._command_cache.pop(next(iter(self._command_cache)), None)
        return result

    def company_for_ship(self, ship_id: str) -> ShippingCompany | None:
        sid = str(ship_id)
        for co in self.companies.values():
            if sid in co.ship_ids:
                return co
        return None

    def company_for_wallet(self, wallet_id: str) -> ShippingCompany | None:
        wid = str(wallet_id or "")
        for co in self.companies.values():
            if co.wallet_id == wid:
                return co
        return None

    def ship_payer_wallet_id(self, ship_id: str, fallback_account_id: str) -> str | None:
        co = self.company_for_ship(ship_id)
        if co is not None and self.world is not None:
            self.world.trade.ensure_wallet(co.wallet_id, owner_entity_id=co.company_id, initial_minor=0)
            return co.wallet_id
        return None

    def record_ledger_entry(
        self,
        co: ShippingCompany,
        *,
        category: str,
        signed_minor: int,
        memo: str,
        epoch_ns: int,
        ship_id: str | None = None,
        route_id: str | None = None,
    ) -> None:
        cat = str(category).upper()
        if cat not in VALID_PNL_CATEGORIES:
            cat = "OTHER"
        amt = int(signed_minor)
        bal = int(self.world.trade.wallets.get(co.wallet_id, {}).get("balance_minor", 0)) if self.world is not None else 0
        co.pnl_totals_minor[cat] = int(co.pnl_totals_minor.get(cat, 0)) + abs(amt)
        co.ledger_entries.append({
            "entry_id": f"ent_{self._next_seq():05d}",
            "category": cat,
            "signed_minor": amt,
            "amount_cr": round(amt / float(CURRENCY_MINOR_PER_CR), 2),
            "balance_after_minor": bal,
            "ship_id": ship_id,
            "route_id": route_id,
            "memo": str(memo)[:140],
            "epoch_ns": int(epoch_ns),
        })
        if len(co.ledger_entries) > 250:
            co.ledger_entries = co.ledger_entries[-200:]

    def record_ship_expense(self, ship_id: str, category: str, amount_minor: int, memo: str, epoch_ns: int) -> None:
        co = self.company_for_ship(ship_id)
        if co is None or int(amount_minor) <= 0:
            return
        self.record_ledger_entry(
            co,
            category=category,
            signed_minor=-abs(int(amount_minor)),
            memo=memo,
            epoch_ns=epoch_ns,
            ship_id=ship_id,
        )

    def record_ship_revenue(self, ship_id: str, category: str, amount_minor: int, memo: str, epoch_ns: int) -> None:
        co = self.company_for_ship(ship_id)
        if co is None or int(amount_minor) <= 0:
            return
        self.record_ledger_entry(
            co,
            category=category,
            signed_minor=abs(int(amount_minor)),
            memo=memo,
            epoch_ns=epoch_ns,
            ship_id=ship_id,
        )

    def _push_alert(self, co: ShippingCompany, *, severity: str, kind: str, message: str, epoch_ns: int, ship_id: str | None = None, route_id: str | None = None) -> None:
        co.alerts.append({
            "alert_id": f"calert_{self._next_seq():05d}",
            "severity": str(severity).upper(),
            "kind": str(kind),
            "message": str(message)[:200],
            "ship_id": ship_id,
            "route_id": route_id,
            "epoch_ns": int(epoch_ns),
        })
        if len(co.alerts) > 80:
            co.alerts = co.alerts[-60:]

    def _member_role(self, co: ShippingCompany, account_id: str) -> str | None:
        if str(account_id) == co.owner_account_id:
            return "OWNER"
        return co.members.get(str(account_id))

    def _can_manage(self, co: ShippingCompany, account_id: str) -> bool:
        return self._member_role(co, account_id) in ("OWNER", "DIRECTOR")

    def _can_dispatch(self, co: ShippingCompany, account_id: str) -> bool:
        return self._member_role(co, account_id) in ("OWNER", "DIRECTOR", "DISPATCHER")

    def _company_pnl_summary(self, co: ShippingCompany) -> dict[str, Any]:
        bal_m = int(self.world.trade.wallets.get(co.wallet_id, {}).get("balance_minor", 0)) if self.world is not None else 0
        rev_m = sum(int(co.pnl_totals_minor.get(c, 0)) for c in REVENUE_CATEGORIES)
        exp_m = sum(int(co.pnl_totals_minor.get(c, 0)) for c in EXPENSE_CATEGORIES)
        cap_in = int(co.pnl_totals_minor.get("CAPITAL_IN", 0))
        cap_out = int(co.pnl_totals_minor.get("CAPITAL_OUT", 0))
        net_op = rev_m - exp_m
        # Double-entry accounting reconciliation check: working_capital == net_capital + net_operating_profit
        expected_bal = (cap_in - cap_out) + net_op
        return {
            "working_capital_minor": bal_m,
            "working_capital_cr": round(bal_m / float(CURRENCY_MINOR_PER_CR), 2),
            "capital_contributed_minor": cap_in,
            "capital_withdrawn_minor": cap_out,
            "revenue_minor": rev_m,
            "revenue_cr": round(rev_m / float(CURRENCY_MINOR_PER_CR), 2),
            "operating_expenses_minor": exp_m,
            "operating_expenses_cr": round(exp_m / float(CURRENCY_MINOR_PER_CR), 2),
            "net_operating_profit_minor": net_op,
            "net_operating_profit_cr": round(net_op / float(CURRENCY_MINOR_PER_CR), 2),
            "expected_balance_minor": expected_bal,
            "books_reconciled": bal_m == expected_bal,
            "by_category_minor": {k: int(v) for k, v in sorted(co.pnl_totals_minor.items())},
        }

    def build_company_view(self, company_id: str, *, account_id: str) -> dict[str, Any]:
        co = self.companies.get(str(company_id))
        if co is None:
            return {"ok": False, "reason": "unknown_company", "http_status": 404}
        role = self._member_role(co, str(account_id))
        if role is None and not (self.world is not None and self.world.auth.is_admin(str(account_id))):
            return {"ok": False, "reason": "not_company_member", "http_status": 403}

        pnl = self._company_pnl_summary(co)
        # Shared company stock across all stations (never private hangars!)
        stock_by_station: dict[str, list[dict[str, Any]]] = {}
        if self.world is not None:
            for (sid, cid_co, comm), qty_m in sorted(self.world.trade.company_storage.items()):
                if cid_co != co.company_id or int(qty_m) <= 0:
                    continue
                avail_m = self.world.trade.company_available_stock_minor(sid, co.company_id, comm)
                sp = self.world.trade.commodity_specs.get(comm)
                stock_by_station.setdefault(sid, []).append({
                    "commodity_id": comm,
                    "name": sp.name if sp else comm,
                    "total_minor": int(qty_m),
                    "available_minor": int(avail_m),
                    "reserved_minor": max(0, int(qty_m) - int(avail_m)),
                    "total_kg": round(int(qty_m) * (sp.kg_per_minor_unit if sp else 0.001), 2),
                    "available_kg": round(int(avail_m) * (sp.kg_per_minor_unit if sp else 0.001), 2),
                })

        ships_out: list[dict[str, Any]] = []
        if self.world is not None:
            for sid in co.ship_ids:
                node = self.world.scheduler.nodes.get(sid)
                if node is None:
                    continue
                ap = self.world.autonomy.active_plan_for_ship(sid)
                ships_out.append({
                    "ship_id": sid,
                    "fidelity": node.fidelity,
                    "docked_station_id": node.docked_station_id,
                    "primary_body_id": node.primary_body_id,
                    "main_fuel_kg": round(float(node.engineering.main_fuel_kg), 1),
                    "main_fuel_cap_kg": round(float(node.engineering.main_fuel_cap_kg), 1),
                    "cargo_mass_kg": round(float(node.engineering.cargo_mass_kg), 1),
                    "cargo_cap_kg": round(float(node.engineering.cargo_cap_kg), 1),
                    "active_dest_station_id": ap.candidate.dest_station_id if ap is not None else None,
                })

        routes_out = [
            r.to_dict() for r in sorted(self.routes.values(), key=lambda x: (x.created_ns, x.route_id))
            if r.company_id == co.company_id
        ]
        active_res = [
            dict(r) for r in self.world.trade.company_reservations.values()
            if r.get("company_id") == co.company_id and r.get("status") == "ACTIVE"
        ] if self.world is not None else []
        return {
            "ok": True,
            "company_id": co.company_id,
            "name": co.name,
            "owner_account_id": co.owner_account_id,
            "your_role": role or "ADMIN",
            "wallet_id": co.wallet_id,
            "members": dict(co.members),
            "ship_ids": list(co.ship_ids),
            "ships": ships_out,
            "pnl": pnl,
            "shared_stock": stock_by_station,
            "active_reservations": active_res,
            "routes": routes_out,
            "ledger_tail": list(co.ledger_entries[-24:]),
            "alerts": list(co.alerts[-16:]),
        }

    def list_companies_for_account(self, account_id: str) -> dict[str, Any]:
        aid = str(account_id)
        out: list[dict[str, Any]] = []
        for cid, co in sorted(self.companies.items()):
            if self._member_role(co, aid) is not None:
                out.append(self.build_company_view(cid, account_id=aid))
        return {"ok": True, "account_id": aid, "companies": out}

    def ship_company_summary_compact(self, ship_id: str, account_id: str) -> dict[str, Any]:
        co = self.company_for_ship(ship_id)
        if co is None:
            return {}
        role = self._member_role(co, str(account_id))
        if role is None:
            return {}
        pnl = self._company_pnl_summary(co)
        active_routes = [r for r in self.routes.values() if r.company_id == co.company_id and r.status == "ACTIVE"]
        return {
            "company_id": co.company_id,
            "name": co.name,
            "your_role": role,
            "working_capital_cr": pnl["working_capital_cr"],
            "net_operating_profit_cr": pnl["net_operating_profit_cr"],
            "fleet_size": len(co.ship_ids),
            "active_routes": len(active_routes),
            "alert_count": len(co.alerts),
        }

    def create_company(
        self,
        *,
        principal_id: str,
        name: str,
        initial_capital_cr: float = 0.0,
        ship_ids: list[str] | None = None,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        pid = str(principal_id)
        clean_name = str(name or "").strip()[:60]
        if not clean_name:
            return {"ok": False, "reason": "company_name_required", "http_status": 400}
        cid_k, dig, replay = self._check_idempotent(
            pid, command_id, {"op": "create_company", "name": clean_name, "initial_capital_cr": initial_capital_cr, "ship_ids": ship_ids or []}
        )
        if replay is not None:
            return replay

        now_ns = int(self.world.runtime.clock.sim_time_ns)
        cap_m = max(0, int(round(float(initial_capital_cr or 0.0) * CURRENCY_MINOR_PER_CR)))
        payer_wid = self.world.trade.account_wallet_id(pid)
        if cap_m > 0 and int(self.world.trade.wallets[payer_wid]["balance_minor"]) < cap_m:
            return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "insufficient_funds", "http_status": 400})

        co_id = f"co_{_slug(clean_name)}_{self._next_seq():03d}"
        wal_id = f"wallet_company_{co_id}"
        self.world.trade.ensure_wallet(wal_id, owner_entity_id=co_id, initial_minor=0)
        co = ShippingCompany(
            company_id=co_id,
            name=clean_name,
            owner_account_id=pid,
            wallet_id=wal_id,
            members={pid: "OWNER"},
            created_ns=now_ns,
        )
        self.companies[co_id] = co

        if cap_m > 0:
            sref = f"co_cap_in:{self.world.trade.universe_id}:{co_id}:{self._next_seq()}"
            ok_t, err_t = self.world.trade._transfer_money(
                debit_wallet_id=payer_wid,
                credit_wallet_id=wal_id,
                amount_minor=cap_m,
                settlement_ref=sref,
                reason=f"company_capital_in:{co_id}",
                epoch_ns=now_ns,
            )
            if not ok_t:
                self.companies.pop(co_id, None)
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_t or "capital_transfer_failed", "http_status": 400})
            self.record_ledger_entry(co, category="CAPITAL_IN", signed_minor=cap_m, memo=f"Initial capitalization by {pid}", epoch_ns=now_ns)

        for sid in (ship_ids or ()):
            s_clean = str(sid).strip()
            rec = self.world.runtime.registry.get(s_clean)
            if rec is not None and rec.kind == "SHIP" and (rec.owner_account_id == pid or self.world.auth.is_admin(pid)):
                if self.company_for_ship(s_clean) is None:
                    co.ship_ids.append(s_clean)

        res = {"ok": True, "company": self.build_company_view(co_id, account_id=pid)}
        if self.on_mutated:
            self.on_mutated(None)
        return self._store_idempotent(pid, cid_k, dig, res)

    def handle_company_action(
        self,
        *,
        company_id: str,
        principal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        co = self.companies.get(str(company_id))
        if co is None:
            return {"ok": False, "reason": "unknown_company", "http_status": 404}
        pid = str(principal_id)
        role = self._member_role(co, pid)
        if role is None:
            return {"ok": False, "reason": "not_company_member", "http_status": 403}

        action = str(payload.get("action", "")).strip().lower()
        cmd_id = payload.get("command_id")
        cid_k, dig, replay = self._check_idempotent(
            pid, str(cmd_id) if cmd_id else None, {"company_id": co.company_id, "action": action, **{k: v for k, v in payload.items() if k != "command_id"}}
        )
        if replay is not None:
            return replay

        now_ns = int(self.world.runtime.clock.sim_time_ns)

        if action == "deposit_capital":
            amt_m = int(round(float(payload.get("amount_cr", 0.0)) * CURRENCY_MINOR_PER_CR))
            if amt_m <= 0:
                return {"ok": False, "reason": "invalid_amount", "http_status": 400}
            payer_wid = self.world.trade.account_wallet_id(pid)
            sref = f"co_cap_in:{self.world.trade.universe_id}:{co.company_id}:{self._next_seq()}"
            ok_t, err_t = self.world.trade._transfer_money(
                debit_wallet_id=payer_wid, credit_wallet_id=co.wallet_id, amount_minor=amt_m,
                settlement_ref=sref, reason=f"company_capital_in:{co.company_id}", epoch_ns=now_ns,
            )
            if not ok_t:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_t or "insufficient_funds", "http_status": 400})
            self.record_ledger_entry(co, category="CAPITAL_IN", signed_minor=amt_m, memo=f"Capital deposit by {pid}", epoch_ns=now_ns)
            res = {"ok": True, "action": action, "company": self.build_company_view(co.company_id, account_id=pid)}
            if self.on_mutated:
                self.on_mutated(None)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "withdraw_capital":
            if role != "OWNER":
                return {"ok": False, "reason": "owner_role_required", "http_status": 403}
            amt_m = int(round(float(payload.get("amount_cr", 0.0)) * CURRENCY_MINOR_PER_CR))
            if amt_m <= 0:
                return {"ok": False, "reason": "invalid_amount", "http_status": 400}
            dst_wid = self.world.trade.account_wallet_id(pid)
            sref = f"co_cap_out:{self.world.trade.universe_id}:{co.company_id}:{self._next_seq()}"
            ok_t, err_t = self.world.trade._transfer_money(
                debit_wallet_id=co.wallet_id, credit_wallet_id=dst_wid, amount_minor=amt_m,
                settlement_ref=sref, reason=f"company_capital_out:{co.company_id}", epoch_ns=now_ns,
            )
            if not ok_t:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_t or "insufficient_funds", "http_status": 400})
            self.record_ledger_entry(co, category="CAPITAL_OUT", signed_minor=-amt_m, memo=f"Owner draw by {pid}", epoch_ns=now_ns)
            res = {"ok": True, "action": action, "company": self.build_company_view(co.company_id, account_id=pid)}
            if self.on_mutated:
                self.on_mutated(None)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "add_member":
            if not self._can_manage(co, pid):
                return {"ok": False, "reason": "director_role_required", "http_status": 403}
            target_aid = str(payload.get("account_id", "")).strip()
            new_role = str(payload.get("role", "DISPATCHER")).strip().upper()
            if new_role not in VALID_COMPANY_ROLES or new_role == "OWNER":
                return {"ok": False, "reason": "invalid_member_role", "http_status": 400}
            if not target_aid or self.world.auth.get_account(target_aid) is None:
                return {"ok": False, "reason": "unknown_account", "http_status": 404}
            co.members[target_aid] = new_role
            res = {"ok": True, "action": action, "company": self.build_company_view(co.company_id, account_id=pid)}
            if self.on_mutated:
                self.on_mutated(None)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "assign_ship":
            if not self._can_manage(co, pid):
                return {"ok": False, "reason": "director_role_required", "http_status": 403}
            sid = str(payload.get("ship_id", "")).strip()
            rec = self.world.runtime.registry.get(sid)
            if rec is None or rec.kind != "SHIP":
                return {"ok": False, "reason": "unknown_ship", "http_status": 404}
            if rec.owner_account_id != pid and not self.world.auth.is_admin(pid):
                return {"ok": False, "reason": "must_own_ship_to_assign", "http_status": 403}
            existing = self.company_for_ship(sid)
            if existing is not None and existing.company_id != co.company_id:
                return {"ok": False, "reason": "ship_already_in_another_company", "http_status": 409}
            if sid not in co.ship_ids:
                co.ship_ids.append(sid)
            res = {"ok": True, "action": action, "company": self.build_company_view(co.company_id, account_id=pid)}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "remove_ship":
            if not self._can_manage(co, pid):
                return {"ok": False, "reason": "director_role_required", "http_status": 403}
            sid = str(payload.get("ship_id", "")).strip()
            if sid in co.ship_ids:
                co.ship_ids.remove(sid)
            self._pause_ship_assignments(sid, reason="removed_from_company", epoch_ns=now_ns)
            res = {"ok": True, "action": action, "company": self.build_company_view(co.company_id, account_id=pid)}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "transfer_stock":
            if not self._can_dispatch(co, pid):
                return {"ok": False, "reason": "dispatcher_role_required", "http_status": 403}
            sid = str(payload.get("ship_id", "")).strip()
            if sid not in co.ship_ids:
                return {"ok": False, "reason": "ship_not_in_company", "http_status": 400}
            comm = str(payload.get("commodity_id", "")).strip()
            direction = str(payload.get("direction", "DEPOSIT")).strip().upper()
            amt_kg = float(payload.get("amount_kg", 0.0))
            if comm not in COMMODITY_SPECS or amt_kg <= 0.0 or direction not in ("DEPOSIT", "WITHDRAW"):
                return {"ok": False, "reason": "invalid_stock_transfer", "http_status": 400}
            qty_m = int(round(amt_kg * MINOR_PER_UNIT))
            t_res = self.world.trade.transfer_ship_company_stock(
                ship_id=sid,
                company_id=co.company_id,
                commodity_id=comm,
                quantity_minor=qty_m,
                direction=direction,
                principal_id=pid,
                epoch_ns=now_ns,
            )
            if not t_res.get("ok"):
                return self._store_idempotent(pid, cid_k, dig, t_res)
            res = {"ok": True, "action": action, "transfer": t_res, "company": self.build_company_view(co.company_id, account_id=pid)}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "create_route":
            if not self._can_dispatch(co, pid):
                return {"ok": False, "reason": "dispatcher_role_required", "http_status": 403}
            raw_legs = payload.get("legs")
            if not isinstance(raw_legs, list) or not raw_legs:
                # Single-leg convenience payload
                src_s = str(payload.get("source_station_id", "")).strip()
                dst_s = str(payload.get("dest_station_id", "")).strip()
                comm_s = str(payload.get("commodity_id", "water_ice_kg")).strip()
                amt_k = float(payload.get("amount_kg", 150.0))
                raw_legs = [{
                    "source_station_id": src_s,
                    "dest_station_id": dst_s,
                    "commodity_id": comm_s,
                    "amount_kg": amt_k,
                    "source_mode": str(payload.get("source_mode", "STATION_MARKET")).upper(),
                    "dest_mode": str(payload.get("dest_mode", "STATION_MARKET")).upper(),
                }]
            legs: list[CompanyRouteLeg] = []
            for rl in raw_legs:
                if not isinstance(rl, dict):
                    return {"ok": False, "reason": "invalid_route_leg", "http_status": 400}
                leg = CompanyRouteLeg.from_dict(rl)
                if (
                    leg.source_station_id not in self.world.catalogue.stations
                    or leg.dest_station_id not in self.world.catalogue.stations
                    or leg.source_station_id == leg.dest_station_id
                    or leg.commodity_id not in COMMODITY_SPECS
                ):
                    return {"ok": False, "reason": "invalid_route_leg_stations_or_commodity", "http_status": 400}
                legs.append(leg)

            req_ships = [str(s).strip() for s in (payload.get("ship_ids") or ()) if str(s).strip()]
            if not req_ships:
                return {"ok": False, "reason": "at_least_one_ship_required", "http_status": 400}
            for s_id in req_ships:
                if s_id not in co.ship_ids:
                    return {"ok": False, "reason": f"ship_not_in_company:{s_id}", "http_status": 400}
                if not self.world.auth.can_command_ship(pid, s_id):
                    return {"ok": False, "reason": f"cannot_dispatch_ship:{s_id}", "http_status": 403}
                # Ensure ship isn't already assigned to another ACTIVE company route
                for ex_r in self.routes.values():
                    if ex_r.status == "ACTIVE" and s_id in ex_r.assignments and ex_r.assignments[s_id].status == "ACTIVE":
                        return {"ok": False, "reason": f"ship_already_on_active_route:{s_id}", "http_status": 409}

            rid = f"route_{co.company_id}_{self._next_seq():04d}_{uuid.uuid4().hex[:4]}"
            title = str(payload.get("title") or f"{legs[0].source_station_id} -> {legs[0].dest_station_id}").strip()[:96]
            target_runs = max(1, min(100, int(payload.get("target_runs", 4))))
            assigns = {
                s_id: CompanyShipAssignment(ship_id=s_id, authorized_by=pid, leg_index=0, status="ACTIVE", updated_ns=now_ns)
                for s_id in req_ships
            }
            route = CompanyRoute(
                route_id=rid,
                company_id=co.company_id,
                title=title,
                legs=legs,
                assignments=assigns,
                target_runs=target_runs,
                status="ACTIVE",
                created_by=pid,
                created_ns=now_ns,
                updated_ns=now_ns,
            )
            self.routes[rid] = route
            # Immediately trigger initial dispatch step for docked vessels!
            self._step_route(route, now_ns)
            res = {"ok": True, "action": action, "route": route.to_dict(), "company": self.build_company_view(co.company_id, account_id=pid)}
            if self.on_mutated:
                self.on_mutated(req_ships[0])
            return self._store_idempotent(pid, cid_k, dig, res)

        if action in ("pause_route", "resume_route", "cancel_route"):
            if not self._can_dispatch(co, pid):
                return {"ok": False, "reason": "dispatcher_role_required", "http_status": 403}
            rid = str(payload.get("route_id", "")).strip()
            route = self.routes.get(rid)
            if route is None or route.company_id != co.company_id:
                return {"ok": False, "reason": "unknown_route", "http_status": 404}
            if action == "pause_route":
                route.status = "PAUSED"
                for a in route.assignments.values():
                    if a.status == "ACTIVE":
                        a.status = "PAUSED"
                        a.pause_reason = "dispatcher_paused"
                        self.world.trade.release_company_reservations_for_ship(a.ship_id, route_id=rid)
                        a.active_reservation_id = None
            elif action == "resume_route":
                if route.status in ("COMPLETED", "CANCELLED"):
                    return {"ok": False, "reason": f"route_terminal:{route.status}", "http_status": 400}
                route.status = "ACTIVE"
                for a in route.assignments.values():
                    if a.status == "PAUSED":
                        a.status = "ACTIVE"
                        a.pause_reason = None
                        a.authorized_by = pid
                self._step_route(route, now_ns)
            else:
                route.status = "CANCELLED"
                for a in route.assignments.values():
                    if a.status in ("ACTIVE", "PAUSED"):
                        a.status = "PAUSED"
                        a.pause_reason = "route_cancelled"
                        self.world.trade.release_company_reservations_for_ship(a.ship_id, route_id=rid)
                        a.active_reservation_id = None
            route.updated_ns = now_ns
            res = {"ok": True, "action": action, "route": route.to_dict(), "company": self.build_company_view(co.company_id, account_id=pid)}
            if self.on_mutated:
                self.on_mutated(None)
            return self._store_idempotent(pid, cid_k, dig, res)

        return {"ok": False, "reason": f"unsupported_company_action:{action}", "http_status": 400}

    def _pause_ship_assignments(
        self,
        ship_id: str,
        *,
        reason: str,
        epoch_ns: int,
        only_authorized_by: str | None = None,
        mark_lost: bool = False,
    ) -> None:
        sid = str(ship_id)
        for route in self.routes.values():
            a = route.assignments.get(sid)
            if a is None or a.status not in ("ACTIVE", "PAUSED"):
                continue
            if only_authorized_by is not None and a.authorized_by != str(only_authorized_by):
                continue
            a.status = "LOST" if mark_lost else "PAUSED"
            a.pause_reason = str(reason)
            a.updated_ns = int(epoch_ns)
            if self.world is not None:
                self.world.trade.release_company_reservations_for_ship(sid, route_id=route.route_id)
            a.active_reservation_id = None
            co = self.companies.get(route.company_id)
            if co is not None:
                self._push_alert(
                    co,
                    severity="HIGH" if mark_lost else "WARN",
                    kind=f"route_ship_{reason}",
                    message=f"{sid} on route '{route.title}' {'lost' if mark_lost else 'paused'} ({reason}); unused reservations released.",
                    epoch_ns=int(epoch_ns),
                    ship_id=sid,
                    route_id=route.route_id,
                )

    def on_ship_destroyed(self, ship_id: str, epoch_ns: int, reason: str) -> None:
        self._pause_ship_assignments(ship_id, reason=f"destroyed:{reason}", epoch_ns=epoch_ns, mark_lost=True)

    def on_grant_revoked(self, ship_id: str, account_id: str, epoch_ns: int) -> None:
        self._pause_ship_assignments(ship_id, reason="grant_revoked", epoch_ns=epoch_ns, only_authorized_by=account_id)

    def on_human_takeover(self, ship_id: str, principal_id: str, epoch_ns: int) -> None:
        self._pause_ship_assignments(ship_id, reason=f"owner_takeover:{principal_id}", epoch_ns=epoch_ns)

    def _ship_holding_kg(self, ship_id: str, commodity_id: str) -> float:
        total_m = 0
        for lot in self.world.trade.cargo_lots.values():
            if lot.custodian_entity_id == ship_id and lot.commodity_id == commodity_id and lot.status == "HOLD" and not lot.contract_id:
                total_m += int(lot.quantity_minor)
        return total_m / float(MINOR_PER_UNIT)

    def _dispatch_ship_flight(self, ship_id: str, auth_by: str, dest_station_id: str) -> tuple[bool, str | None, str | None]:
        plan_res = self.world.autonomy.request_transfer_plans(
            ship_id=ship_id,
            principal_id=auth_by,
            request={"dest_station_id": str(dest_station_id), "arrival_mode": "DOCK"},
        )
        if not plan_res.get("ok") or not plan_res.get("candidates"):
            return False, None, f"route_infeasible:{plan_res.get('reason', 'no_candidates')}"
        cands = list(plan_res["candidates"])
        chosen = next((c for c in cands if str(c.get("profile_name", "")).upper() == "BALANCED"), cands[0])
        app = self.world.autonomy.approve_plan(
            str(chosen["plan_id"]),
            auth_by,
            {
                "candidate_hash": str(chosen["candidate_hash"]),
                "allow_offline_execution": True,
                "offline_execution_authorized": True,
                "auto_dock_authorized": True,
            },
        )
        if not app.get("ok"):
            return False, None, f"plan_approval_failed:{app.get('reason', 'denied')}"
        return True, str(chosen["plan_id"]), None

    def _auto_refuel_company_ship(self, co: ShippingCompany, ship_id: str, auth_by: str, now_ns: int) -> None:
        node = self.world.scheduler.nodes.get(ship_id)
        if node is None or node.fidelity != "DOCKED":
            return
        cap = float(node.engineering.main_fuel_cap_kg)
        cur = float(node.engineering.main_fuel_kg)
        if cap > 1.0 and cur < 0.55 * cap:
            need = max(10.0, cap - cur)
            r_ref = self.world.trade.request_service(
                ship_id=ship_id,
                principal_id=auth_by,
                request={"service": "refuel_main", "amount_kg": need},
                payer_wallet_id=co.wallet_id,
            )
            if r_ref.get("ok") and int(r_ref.get("cost_minor", 0)) > 0:
                self.record_ledger_entry(
                    co,
                    category="FUEL",
                    signed_minor=-int(r_ref["cost_minor"]),
                    memo=f"Refuel {ship_id} (+{float(r_ref.get('transferred_kg', 0)):.0f} kg) @ {node.docked_station_id}",
                    epoch_ns=now_ns,
                    ship_id=ship_id,
                )

    def _step_route(self, route: CompanyRoute, now_ns: int) -> list[dict[str, Any]]:
        if route.status != "ACTIVE" or not route.legs:
            return []
        co = self.companies.get(route.company_id)
        if co is None:
            return []
        events: list[dict[str, Any]] = []

        for sid in sorted(route.assignments.keys()):
            if route.runs_completed >= route.target_runs:
                break
            a = route.assignments[sid]
            if a.status != "ACTIVE":
                continue
            node = self.world.scheduler.nodes.get(sid)
            rec = self.world.runtime.registry.get(sid)
            if node is None or rec is None or node.fidelity == "DESTROYED" or node.engineering.destroyed:
                self._pause_ship_assignments(sid, reason="ship_destroyed", epoch_ns=now_ns, mark_lost=True)
                continue

            # Human helm takeover yields immediately!
            actor = getattr(rec, "actor", None)
            if actor is not None and getattr(getattr(actor, "pilot", None), "owner", None) is not None:
                self._pause_ship_assignments(sid, reason="owner_takeover", epoch_ns=now_ns)
                continue

            # Authorization check: if dispatcher lost ship grant, pause and release reservations!
            if not self.world.auth.can_command_ship(a.authorized_by, sid):
                self._pause_ship_assignments(sid, reason="grant_revoked", epoch_ns=now_ns)
                continue

            # If ship is currently executing a real AutonomyController flight, wait for arrival
            ap = self.world.autonomy.active_plan_for_ship(sid)
            if ap is not None:
                if ap.status == "HOLDING":
                    a.status = "PAUSED"
                    a.pause_reason = "plan_holding"
                    a.updated_ns = now_ns
                    self.world.trade.release_company_reservations_for_ship(sid, route_id=route.route_id)
                    a.active_reservation_id = None
                    self._push_alert(
                        co,
                        severity="WARN",
                        kind="route_diverted_holding",
                        message=f"{sid} entered HOLDING on '{route.title}'; awaiting owner review.",
                        epoch_ns=now_ns,
                        ship_id=sid,
                        route_id=route.route_id,
                    )
                continue

            if a.active_plan_id and a.active_plan_id in self.world.autonomy.plans:
                prev_mp = self.world.autonomy.plans[a.active_plan_id]
                if prev_mp.status in ("ABORTED", "HOLDING", "EXPIRED"):
                    a.status = "PAUSED"
                    a.pause_reason = f"plan_{prev_mp.status.lower()}"
                    a.updated_ns = now_ns
                    self.world.trade.release_company_reservations_for_ship(sid, route_id=route.route_id)
                    a.active_reservation_id = None
                    self._push_alert(
                        co,
                        severity="WARN",
                        kind=f"route_plan_{prev_mp.status.lower()}",
                        message=f"{sid} transfer plan {prev_mp.status} on '{route.title}'; route paused for review.",
                        epoch_ns=now_ns,
                        ship_id=sid,
                        route_id=route.route_id,
                    )
                    continue
                if prev_mp.status == "COMPLETED":
                    a.active_plan_id = None

            if node.fidelity != "DOCKED" or not node.docked_station_id:
                continue

            leg = route.legs[a.leg_index % len(route.legs)]
            docked_st = str(node.docked_station_id)
            holding_kg = self._ship_holding_kg(sid, leg.commodity_id)
            self._auto_refuel_company_ship(co, sid, a.authorized_by, now_ns)

            # Case 1: Docked at destination with cargo -> unload into company stock or sell to market!
            if docked_st == leg.dest_station_id and holding_kg >= 1.0:
                if leg.dest_mode == "COMPANY_STOCK":
                    u_res = self.world.trade.transfer_ship_company_stock(
                        ship_id=sid,
                        company_id=co.company_id,
                        commodity_id=leg.commodity_id,
                        quantity_minor=int(round(holding_kg * MINOR_PER_UNIT)),
                        direction="DEPOSIT",
                        principal_id=a.authorized_by,
                        epoch_ns=now_ns,
                    )
                    if not u_res.get("ok"):
                        a.status = "PAUSED"
                        a.pause_reason = f"unload_blocked:{u_res.get('reason')}"
                        continue
                    moved_kg = float(u_res.get("moved_kg", holding_kg))
                else:
                    s_res = self.world.trade.execute_trade(
                        ship_id=sid,
                        principal_id=a.authorized_by,
                        action="sell",
                        commodity_id=leg.commodity_id,
                        amount_kg=holding_kg,
                        immediate=True,
                        payer_wallet_id=co.wallet_id,
                    )
                    if not s_res.get("ok"):
                        a.status = "PAUSED"
                        a.pause_reason = f"sell_blocked:{s_res.get('reason')}"
                        continue
                    moved_kg = holding_kg
                    earned_m = int(s_res.get("total_minor", 0))
                    if earned_m > 0:
                        self.record_ledger_entry(
                            co,
                            category="CARGO_SALE",
                            signed_minor=earned_m,
                            memo=f"{sid} delivered {moved_kg:.0f} kg {leg.commodity_id} @ {docked_st}",
                            epoch_ns=now_ns,
                            ship_id=sid,
                            route_id=route.route_id,
                        )
                a.runs_completed += 1
                a.moved_kg += moved_kg
                route.runs_completed += 1
                route.total_moved_kg += moved_kg
                a.leg_index = (a.leg_index + 1) % len(route.legs)
                a.updated_ns = now_ns
                route.updated_ns = now_ns
                events.append({
                    "kind": "company_route_leg_completed",
                    "company_id": co.company_id,
                    "route_id": route.route_id,
                    "ship_id": sid,
                    "dest_station_id": docked_st,
                    "moved_kg": round(moved_kg, 2),
                    "runs_completed": route.runs_completed,
                    "epoch_ns": now_ns,
                })
                if route.runs_completed >= route.target_runs:
                    route.status = "COMPLETED"
                    for a_all in route.assignments.values():
                        if a_all.status == "ACTIVE":
                            a_all.status = "COMPLETED"
                        self.world.trade.release_company_reservations_for_ship(a_all.ship_id, route_id=route.route_id)
                    break
                # Continue into next leg seamlessly!
                leg = route.legs[a.leg_index % len(route.legs)]
                holding_kg = self._ship_holding_kg(sid, leg.commodity_id)

            # Case 2: Carrying leg cargo at non-dest station -> fly to dest!
            if holding_kg >= 1.0 and docked_st != leg.dest_station_id:
                ok_fl, plan_id, err_fl = self._dispatch_ship_flight(sid, a.authorized_by, leg.dest_station_id)
                if ok_fl:
                    a.active_plan_id = plan_id
                    a.updated_ns = now_ns
                else:
                    a.status = "PAUSED"
                    a.pause_reason = err_fl
                    self._push_alert(co, severity="WARN", kind="route_flight_blocked", message=f"{sid} could not plot flight to {leg.dest_station_id}: {err_fl}", epoch_ns=now_ns, ship_id=sid, route_id=route.route_id)
                continue

            # Case 3: Empty at source station -> load from company stock (with atomic reservation) or buy from market, then fly!
            if docked_st == leg.source_station_id and holding_kg < 1.0:
                free_kg = self.world.trade.ship_free_cargo_kg(sid)
                want_kg = min(float(leg.amount_kg), free_kg)
                if want_kg < 1.0:
                    a.status = "PAUSED"
                    a.pause_reason = "ship_hold_full"
                    continue
                if leg.source_mode == "COMPANY_STOCK":
                    avail_m = self.world.trade.company_available_stock_minor(docked_st, co.company_id, leg.commodity_id)
                    load_m = min(avail_m, int(round(want_kg * MINOR_PER_UNIT)))
                    if load_m < MINOR_PER_UNIT:
                        continue  # wait for shared stock to arrive without cancelling
                    res_id = f"cres_{route.route_id}_{sid}_{self._next_seq()}"
                    ok_r, _ = self.world.trade.reserve_company_stock(
                        res_id=res_id,
                        station_id=docked_st,
                        company_id=co.company_id,
                        commodity_id=leg.commodity_id,
                        quantity_minor=load_m,
                        ship_id=sid,
                        route_id=route.route_id,
                        direction="OUT",
                    )
                    if not ok_r:
                        continue
                    a.active_reservation_id = res_id
                    c_res = self.world.trade.consume_company_reservation(
                        res_id=res_id,
                        ship_id=sid,
                        owner_account_id=co.owner_account_id,
                        epoch_ns=now_ns,
                    )
                    a.active_reservation_id = None
                    if not c_res.get("ok"):
                        self.world.trade.release_company_reservations_for_ship(sid, route_id=route.route_id)
                        continue
                else:
                    b_res = self.world.trade.execute_trade(
                        ship_id=sid,
                        principal_id=a.authorized_by,
                        action="buy",
                        commodity_id=leg.commodity_id,
                        amount_kg=want_kg,
                        immediate=True,
                        payer_wallet_id=co.wallet_id,
                    )
                    if not b_res.get("ok"):
                        if b_res.get("reason") == "insufficient_funds":
                            a.status = "PAUSED"
                            a.pause_reason = "insufficient_working_capital"
                            self._push_alert(co, severity="WARN", kind="low_working_capital", message=f"{sid} paused on '{route.title}': insufficient company working capital.", epoch_ns=now_ns, ship_id=sid, route_id=route.route_id)
                        continue
                    spent_m = int(b_res.get("total_minor", 0))
                    if spent_m > 0:
                        self.record_ledger_entry(
                            co,
                            category="CARGO_PURCHASE",
                            signed_minor=-spent_m,
                            memo=f"{sid} bought {want_kg:.0f} kg {leg.commodity_id} @ {docked_st}",
                            epoch_ns=now_ns,
                            ship_id=sid,
                            route_id=route.route_id,
                        )
                ok_fl, plan_id, err_fl = self._dispatch_ship_flight(sid, a.authorized_by, leg.dest_station_id)
                if ok_fl:
                    a.active_plan_id = plan_id
                    a.updated_ns = now_ns
                else:
                    a.status = "PAUSED"
                    a.pause_reason = err_fl
                    self._push_alert(co, severity="WARN", kind="route_flight_blocked", message=f"{sid} loaded cargo but flight failed: {err_fl}", epoch_ns=now_ns, ship_id=sid, route_id=route.route_id)
                continue

            # Case 4: Empty at another station -> reposition to source station!
            if docked_st != leg.source_station_id and holding_kg < 1.0:
                ok_fl, plan_id, err_fl = self._dispatch_ship_flight(sid, a.authorized_by, leg.source_station_id)
                if ok_fl:
                    a.active_plan_id = plan_id
                    a.updated_ns = now_ns
                else:
                    a.status = "PAUSED"
                    a.pause_reason = err_fl

        return events

    def advance_to(self, target_ns: int) -> list[dict[str, Any]]:
        t_ns = int(target_ns)
        if self.world is None or t_ns <= self.last_step_ns:
            return []
        self.last_step_ns = t_ns
        if not self.routes:
            return []
        events: list[dict[str, Any]] = []
        for rid in sorted(self.routes.keys()):
            route = self.routes[rid]
            if route.status == "ACTIVE":
                events.extend(self._step_route(route, t_ns))
        return events

    def export_state(self) -> dict[str, Any]:
        return {
            "last_step_ns": int(self.last_step_ns),
            "seq": int(self._seq),
            "companies": [self.companies[k].to_dict() for k in sorted(self.companies.keys())],
            "routes": [self.routes[k].to_dict() for k in sorted(self.routes.keys())],
            "command_cache": {
                f"{k[0]}::{k[1]}": [v[0], v[1]] for k, v in sorted(self._command_cache.items())
            },
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        if not isinstance(saved, dict):
            return
        self.last_step_ns = int(saved.get("last_step_ns", 0))
        self._seq = int(saved.get("seq", 0))
        self.companies = {
            str(c["company_id"]): ShippingCompany.from_dict(c)
            for c in saved.get("companies", ())
            if isinstance(c, dict) and c.get("company_id")
        }
        self.routes = {
            str(r["route_id"]): CompanyRoute.from_dict(r)
            for r in saved.get("routes", ())
            if isinstance(r, dict) and r.get("route_id")
        }
        self._command_cache = {}
        for k, pair in (saved.get("command_cache") or {}).items():
            if "::" in str(k) and isinstance(pair, list) and len(pair) == 2:
                pid, cid = str(k).split("::", 1)
                self._command_cache[(pid, cid)] = (str(pair[0]), dict(pair[1]))
