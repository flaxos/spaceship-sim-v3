"""Living Sol Sector Crises & Conserved Regional Goals (PU-37, ADR-125).

Provides an O(1)-idle, deterministic, strictly zero-sum escrowed macro-event director
spanning the four Persistent Universe career loops:
  1. STATION_SHORTAGE_CRISIS — public station commodity crunch; escrows a Treasury relief
     pool from `wallet_treasury_sol` into `wallet_escrow`, tracked automatically on real
     conserved deliveries (`execute_trade(sell)` & contract deliveries).
  2. PIRATE_BLOCKADE         — named Syndicate cruiser raiding a public hub's orbital space
     (safe 35 km standoff; A21 FoW compliant — announces sector & callsign only, never
     unspotted 3D coordinates); escrows a Treasury bounty released on verified destruction.
  3. BELT_MINERAL_RUSH       — spawns a finite-mass high-grade `BeltDeposit` tracked by
     `BeltMiningEngine.conservation_summary()` plus an escrowed Survey & Harvest Grant
     released when players/charters extract `goal_kg` from the rush deposit.
  4. SOL_RESCUE_EXPEDITION   — spawns a salvageable orbital `WRECK` with an embedded black
     box near a public hub; escrows a Treasury recovery grant released on PU-29 tow custody
     delivery OR PU-31 black-box decode.

All escrowed payouts are debited from `wallet_treasury_sol` on crisis activation and either
settled to contributors on resolution or refunded 100% back to `wallet_treasury_sol` on
deadline expiry (`reconcile_ledger()['ok'] == True`, `phantom_replenishments == 0`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Callable
import uuid

from ..motion import add, norm, scale
from .clock import NS_PER_SECOND
from .ephemeris import CERES_HIGH_DEPOT_RADIUS_M, CERES_LOW_DEPOT_RADIUS_M, OrbitalElements
from .mining import BeltDeposit
from .trade import (
    COMMODITY_SPECS,
    CURRENCY_MINOR_PER_CR,
    MINOR_PER_UNIT,
    EscrowHold,
    station_faction_id,
)

CRISES_CONFIG_KEY = "_pu_sector_crises"
CRISIS_ESCROW_WALLET_ID = "wallet_crisis_escrow"
CRISIS_KINDS = (
    "STATION_SHORTAGE_CRISIS",
    "PIRATE_BLOCKADE",
    "BELT_MINERAL_RUSH",
    "SOL_RESCUE_EXPEDITION",
)
DEFAULT_CRISIS_COOLDOWN_S = 7_200.0   # 2 sim-hours between organic macro crises
DEFAULT_CRISIS_DURATION_S = 21_600.0  # 6 sim-hours to resolve a crisis
MAX_ACTIVE_ORGANIC_CRISES = 1
MAX_ACTIVE_TOTAL_CRISES = 3
MAX_CRISIS_HISTORY = 16


@dataclass(frozen=True)
class AuthoredRecovery:
    wreck_id: str
    ship_name: str
    title: str
    ship_type: str
    brief: str


@dataclass
class SectorCrisis:
    """Persisted Sol macro crisis with escrowed Treasury reward & conserved progress."""

    crisis_id: str
    kind: str
    status: str  # ACTIVE | RESOLVED | EXPIRED
    title: str
    summary: str
    body_id: str
    station_id: str | None = None
    commodity_id: str | None = None
    target_entity_id: str | None = None
    goal_kg: float = 0.0
    progress_kg: float = 0.0
    reward_minor: int = 0
    standing_bonus: int = 12
    started_ns: int = 0
    deadline_ns: int = 0
    resolved_ns: int | None = None
    resolved_by_account: str | None = None
    receipt_id: str | None = None
    contributions_by_account: dict[str, float] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def progress_pct(self) -> float:
        if self.status == "RESOLVED":
            return 100.0
        if self.goal_kg <= 1e-6:
            return 0.0
        return round(max(0.0, min(100.0, (self.progress_kg / self.goal_kg) * 100.0)), 1)

    def to_dict(self, *, now_ns: int | None = None) -> dict[str, Any]:
        rem_s = None
        if self.status == "ACTIVE" and now_ns is not None:
            rem_s = round(max(0.0, (int(self.deadline_ns) - int(now_ns)) / float(NS_PER_SECOND)), 1)
        return {
            "crisis_id": self.crisis_id,
            "kind": self.kind,
            "status": self.status,
            "title": self.title,
            "summary": self.summary,
            "body_id": self.body_id,
            "station_id": self.station_id,
            "commodity_id": self.commodity_id,
            "target_entity_id": self.target_entity_id,
            "goal_kg": round(float(self.goal_kg), 2),
            "progress_kg": round(float(self.progress_kg), 2),
            "progress_pct": self.progress_pct(),
            "reward_minor": int(self.reward_minor),
            "reward_cr": round(int(self.reward_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "standing_bonus": int(self.standing_bonus),
            "started_ns": int(self.started_ns),
            "deadline_ns": int(self.deadline_ns),
            "remaining_s": rem_s,
            "resolved_ns": int(self.resolved_ns) if self.resolved_ns is not None else None,
            "resolved_by_account": self.resolved_by_account,
            "receipt_id": self.receipt_id,
            "contributions_by_account": {str(k): round(float(v), 2) for k, v in sorted(self.contributions_by_account.items())},
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SectorCrisis":
        return cls(
            crisis_id=str(raw["crisis_id"]),
            kind=str(raw.get("kind") or "STATION_SHORTAGE_CRISIS").upper(),
            status=str(raw.get("status") or "ACTIVE").upper(),
            title=str(raw.get("title") or "Sol Sector Crisis"),
            summary=str(raw.get("summary") or ""),
            body_id=str(raw.get("body_id") or "ceres"),
            station_id=str(raw["station_id"]) if raw.get("station_id") else None,
            commodity_id=str(raw["commodity_id"]) if raw.get("commodity_id") else None,
            target_entity_id=str(raw["target_entity_id"]) if raw.get("target_entity_id") else None,
            goal_kg=max(0.0, float(raw.get("goal_kg", 0.0))),
            progress_kg=max(0.0, float(raw.get("progress_kg", 0.0))),
            reward_minor=max(0, int(raw.get("reward_minor", 0))),
            standing_bonus=max(0, int(raw.get("standing_bonus", 12))),
            started_ns=int(raw.get("started_ns", 0)),
            deadline_ns=int(raw.get("deadline_ns", 0)),
            resolved_ns=int(raw["resolved_ns"]) if raw.get("resolved_ns") is not None else None,
            resolved_by_account=str(raw["resolved_by_account"]) if raw.get("resolved_by_account") else None,
            receipt_id=str(raw["receipt_id"]) if raw.get("receipt_id") else None,
            contributions_by_account={
                str(k): float(v)
                for k, v in (raw.get("contributions_by_account") or {}).items()
            },
            metadata=dict(raw.get("metadata") or {}),
        )


class SectorCrisisDirector:
    """O(1)-idle persistent director for conserved Sol-scale crises & regional goals."""

    def __init__(
        self,
        world: Any,
        *,
        enabled: bool = True,
        cooldown_s: float = DEFAULT_CRISIS_COOLDOWN_S,
        duration_s: float = DEFAULT_CRISIS_DURATION_S,
        on_mutated: Callable[[], None] | None = None,
    ) -> None:
        self.world = world
        self.enabled: bool = bool(enabled)
        self.cooldown_s: float = max(300.0, float(cooldown_s))
        self.duration_s: float = max(600.0, float(duration_s))
        self.next_crisis_ns: int = int(round(self.cooldown_s * NS_PER_SECOND))
        self.active_crises: dict[str, SectorCrisis] = {}
        self.history: list[SectorCrisis] = []
        self.cycle_index: int = 0
        self.seq: int = 0
        self.revision: int = 1
        self.on_mutated = on_mutated

    def _public_stations(self, body_id: str | None = None) -> list[Any]:
        cat = getattr(self.world, "catalogue", None)
        if cat is None:
            return []
        out = [st for st in cat.stations.values() if st.public_visible]
        if body_id:
            filt = [st for st in out if str(st.parent_body_id) == str(body_id)]
            if filt:
                out = filt
        out.sort(key=lambda s: str(s.station_id))
        return out

    def _pick_treasury_wallet(self) -> str:
        trade = getattr(self.world, "trade", None)
        if trade is None:
            return "wallet_treasury_sol"
        if "wallet_treasury_sol" in trade.wallets:
            return "wallet_treasury_sol"
        # Fallback to richest public station wallet if running Ceres-only without Sol treasury
        best_wid = ""
        best_bal = -1
        for wid, w in sorted(trade.wallets.items()):
            if str(wid).startswith("wallet_station_"):
                bal = int(w.get("balance_minor", 0))
                if bal > best_bal:
                    best_bal = bal
                    best_wid = str(wid)
        return best_wid or "wallet_treasury_sol"

    def _lock_crisis_escrow(self, crisis_id: str, amount_minor: int, now_ns: int) -> tuple[int, str | None]:
        """Lock zero-sum crisis reward from Sol Treasury into dedicated wallet_crisis_escrow."""
        trade = getattr(self.world, "trade", None)
        if trade is None or int(amount_minor) <= 0:
            return 0, None
        issuer_wid = self._pick_treasury_wallet()
        if issuer_wid not in trade.wallets:
            return 0, None
        avail = int(trade.wallets[issuer_wid].get("balance_minor", 0))
        lock_amt = min(int(amount_minor), max(0, avail - 100_000))
        if lock_amt <= 0:
            return 0, None
        trade.ensure_wallet(CRISIS_ESCROW_WALLET_ID, owner_account_id=None, owner_entity_id=None, initial_minor=0)
        sref = f"crisis_escrow_lock:{trade.universe_id}:{crisis_id}"
        ok_t, _err = trade._transfer_money(
            debit_wallet_id=issuer_wid,
            credit_wallet_id=CRISIS_ESCROW_WALLET_ID,
            amount_minor=lock_amt,
            settlement_ref=sref,
            reason=f"crisis_escrow_lock:{crisis_id}",
            epoch_ns=int(now_ns),
        )
        if not ok_t:
            return 0, None
        trade._dirty_sql = True
        return lock_amt, issuer_wid

    def _refund_crisis_escrow(self, crisis: SectorCrisis, now_ns: int) -> int:
        trade = getattr(self.world, "trade", None)
        if trade is None or int(crisis.reward_minor) <= 0:
            return 0
        if crisis.metadata.get("escrow_closed"):
            return 0
        issuer_wid = str(crisis.metadata.get("issuer_wallet_id") or self._pick_treasury_wallet())
        trade.ensure_wallet(CRISIS_ESCROW_WALLET_ID, owner_account_id=None, owner_entity_id=None, initial_minor=0)
        esc_bal = int(trade.wallets.get(CRISIS_ESCROW_WALLET_ID, {}).get("balance_minor", 0))
        rem = min(int(crisis.reward_minor), esc_bal)
        refunded = 0
        if rem > 0 and issuer_wid in trade.wallets:
            sref = f"crisis_escrow_refund:{trade.universe_id}:{crisis.crisis_id}"
            ok_r, _ = trade._transfer_money(
                debit_wallet_id=CRISIS_ESCROW_WALLET_ID,
                credit_wallet_id=issuer_wid,
                amount_minor=rem,
                settlement_ref=sref,
                reason=f"crisis_escrow_refund:{crisis.crisis_id}",
                epoch_ns=int(now_ns),
            )
            if ok_r:
                refunded = rem
        crisis.metadata["escrow_closed"] = True
        trade._dirty_sql = True
        return refunded

    def _settle_crisis(
        self,
        crisis: SectorCrisis,
        *,
        resolver_account_id: str,
        now_ns: int,
        manual_persist: bool = True,
    ) -> dict[str, Any]:
        """Settle escrowed Treasury pool proportionally to contributors & award faction standing."""
        if crisis.status != "ACTIVE":
            return {"ok": False, "reason": "crisis_not_active"}
        trade = getattr(self.world, "trade", None)
        paid_by_acct: dict[str, int] = {}
        total_paid = 0
        primary_acct = str(resolver_account_id or "acc_captain")
        if trade is not None:
            if not crisis.metadata.get("escrow_closed") and int(crisis.reward_minor) > 0:
                trade.ensure_wallet(CRISIS_ESCROW_WALLET_ID, owner_account_id=None, owner_entity_id=None, initial_minor=0)
                esc_bal = int(trade.wallets.get(CRISIS_ESCROW_WALLET_ID, {}).get("balance_minor", 0))
                rem = min(int(crisis.reward_minor), esc_bal)
                contribs = {
                    str(a): float(v)
                    for a, v in crisis.contributions_by_account.items()
                    if float(v) > 0.0 and not str(a).startswith("npc_")
                }
                if not contribs:
                    contribs = {primary_acct: 1.0}
                tot_c = sum(contribs.values())
                accts_sorted = sorted(contribs.keys())
                allocated = 0
                for idx_a, aid in enumerate(accts_sorted):
                    if idx_a == len(accts_sorted) - 1:
                        share = max(0, rem - allocated)
                    else:
                        share = int(math.floor(rem * (contribs[aid] / max(1e-9, tot_c))))
                    allocated += share
                    if share <= 0:
                        continue
                    wid = trade.account_wallet_id(aid)
                    trade.ensure_wallet(wid, owner_account_id=aid)
                    sref = f"crisis_payout:{trade.universe_id}:{crisis.crisis_id}:{aid}"
                    ok_p, _ = trade._transfer_money(
                        debit_wallet_id=CRISIS_ESCROW_WALLET_ID,
                        credit_wallet_id=wid,
                        amount_minor=share,
                        settlement_ref=sref,
                        reason=f"crisis_resolved:{crisis.crisis_id}",
                        epoch_ns=int(now_ns),
                    )
                    if ok_p:
                        paid_by_acct[aid] = share
                        total_paid += share
                leftover = max(0, rem - total_paid)
                issuer_wid = str(crisis.metadata.get("issuer_wallet_id") or self._pick_treasury_wallet())
                if leftover > 0 and issuer_wid in trade.wallets:
                    rref = f"crisis_leftover_refund:{trade.universe_id}:{crisis.crisis_id}"
                    trade._transfer_money(
                        debit_wallet_id=CRISIS_ESCROW_WALLET_ID,
                        credit_wallet_id=issuer_wid,
                        amount_minor=leftover,
                        settlement_ref=rref,
                        reason=f"crisis_leftover_refund:{crisis.crisis_id}",
                        epoch_ns=int(now_ns),
                    )
                crisis.metadata["escrow_closed"] = True

            fac = station_faction_id(str(crisis.station_id or ""), self.world.catalogue)
            recipients = list(paid_by_acct.keys()) or [primary_acct]
            for aid in recipients:
                if crisis.standing_bonus:
                    trade.award_standing(aid, fac, int(crisis.standing_bonus))
                if crisis.kind == "PIRATE_BLOCKADE" and fac != "coalition_navy":
                    trade.award_standing(aid, "coalition_navy", 5)

            rcpt_id = f"crcpt_{crisis.crisis_id}"
            sref_r = f"crisis_receipt:{trade.universe_id}:{crisis.crisis_id}"
            trade.custody_receipts[sref_r] = {
                "receipt_id": rcpt_id,
                "settlement_ref": sref_r,
                "kind": "CRISIS_RESOLVED",
                "crisis_id": crisis.crisis_id,
                "crisis_kind": crisis.kind,
                "title": crisis.title,
                "station_id": crisis.station_id,
                "body_id": crisis.body_id,
                "owner_account_id": primary_acct,
                "principal_id": primary_acct,
                "payout_minor": int(total_paid),
                "payout_cr": round(total_paid / float(CURRENCY_MINOR_PER_CR), 2),
                "payouts_by_account": paid_by_acct,
                "epoch_ns": int(now_ns),
            }
            crisis.receipt_id = rcpt_id
            trade._dirty_sql = True

        crisis.status = "RESOLVED"
        crisis.resolved_ns = int(now_ns)
        crisis.resolved_by_account = primary_acct
        if crisis.goal_kg > 0.0:
            crisis.progress_kg = max(crisis.progress_kg, crisis.goal_kg)
        self.active_crises.pop(crisis.crisis_id, None)
        self._remember_case(crisis)
        self.next_crisis_ns = int(now_ns) + int(round(self.cooldown_s * NS_PER_SECOND))
        self.revision += 1
        if manual_persist and self.on_mutated is not None:
            self.on_mutated()
        return {
            "ok": True,
            "kind": "pu_sector_crisis_resolved",
            "crisis_id": crisis.crisis_id,
            "crisis_kind": crisis.kind,
            "title": crisis.title,
            "resolved_by_account": primary_acct,
            "payout_minor": int(total_paid),
            "receipt_id": crisis.receipt_id,
        }

    def _body_has_active_player_autopilot(self, body_id: str) -> bool:
        aut = getattr(self.world, "autonomy", None)
        sched = getattr(self.world, "scheduler", None)
        if aut is None or sched is None:
            return False
        for sid, node in sched.nodes.items():
            if str(sid).startswith("npc_"):
                continue
            if str(node.primary_body_id) == str(body_id) and aut.active_plan_for_ship(sid) is not None:
                return True
        return False

    def open_ceres_tender_call(self, now_ns: int) -> dict[str, Any]:
        return self.open_authored_recovery(now_ns, AuthoredRecovery(
            "wreck_ceres_finch", "Finch", "Finch · Stranded Service Tender", "Service tender",
            "Anik Vale reported a drive failure on the Ceres Combine service tender.",
        ))

    def open_authored_recovery(self, now_ns: int, recovery: AuthoredRecovery) -> dict[str, Any]:
        wreck = self.world.runtime.registry.get(recovery.wreck_id)
        if wreck is not None:
            return {"ok": True, "wreck_id": wreck.entity_id}
        result = self.trigger_crisis(
            now_ns, kind="SOL_RESCUE_EXPEDITION", body_id="ceres", station_id="ceres_low_depot",
            authored_recovery=recovery,
        )
        return {"ok": True, "wreck_id": result["crisis"]["target_entity_id"]} if result["ok"] else result

    def open_authored_shortage(
        self, now_ns: int, *, crisis_id: str, station_id: str, commodity_id: str,
        goal_kg: float, duration_s: int, refinery_batches: int,
    ) -> dict[str, Any]:
        if len(self.active_crises) >= MAX_ACTIVE_TOTAL_CRISES:
            return {"ok": False, "reason": "max_active_crises_reached", "http_status": 409}
        station = self.world.catalogue.stations[station_id]
        commodity = COMMODITY_SPECS[commodity_id]
        case = SectorCrisis(
            crisis_id=crisis_id, kind="STATION_SHORTAGE_CRISIS", status="ACTIVE",
            title=f"{station.name} Filter Shortage",
            summary=f"Deliver {goal_kg:g} kg of {commodity.name}. The potable line is below its filter reserve.",
            body_id=station.parent_body_id, station_id=station_id, commodity_id=commodity_id,
            goal_kg=goal_kg, started_ns=now_ns, deadline_ns=now_ns + duration_s * NS_PER_SECOND,
            standing_bonus=0, metadata={
                "authored_shortage": True, "station_name": station.name,
                "commodity_name": commodity.name, "refinery_batches_at_open": refinery_batches,
            },
        )
        self.active_crises[crisis_id] = case
        self.revision += 1
        return {"ok": True}

    def _remember_case(self, case: SectorCrisis) -> None:
        if case.metadata.get("relief_order_id"):
            trade = self.world.trade
            order = trade.contracts.get(case.metadata["relief_order_id"])
            if order and order.status == "OFFERED":
                trade._release_contract_resources(order, new_status="CANCELLED", epoch_ns=case.resolved_ns)
        self.history.append(case)
        recent = self.history[-MAX_CRISIS_HISTORY:]
        pinned = [row for row in self.history[:-MAX_CRISIS_HISTORY] if row.metadata.get("authored_shortage")]
        self.history = pinned + recent

    def trigger_crisis(
        self,
        now_ns: int,
        *,
        kind: str | None = None,
        body_id: str | None = None,
        station_id: str | None = None,
        commodity_id: str | None = None,
        manual: bool = True,
        authored_recovery: AuthoredRecovery | None = None,
    ) -> dict[str, Any]:
        """Launch a conserved, persisted Sol sector crisis."""
        max_lim = MAX_ACTIVE_TOTAL_CRISES if manual else MAX_ACTIVE_ORGANIC_CRISES
        if len(self.active_crises) >= max_lim:
            self.next_crisis_ns = int(now_ns) + int(round(self.cooldown_s * NS_PER_SECOND))
            return {"ok": False, "reason": "max_active_crises_reached", "active_count": len(self.active_crises), "http_status": 409}

        req_kind = str(kind or "").strip().upper()
        if req_kind not in CRISIS_KINDS:
            req_kind = CRISIS_KINDS[self.cycle_index % len(CRISIS_KINDS)]

        # Resolve target station & body cleanly
        pub_sts = self._public_stations(body_id=body_id)
        if not pub_sts:
            pub_sts = self._public_stations()
        if not pub_sts:
            return {"ok": False, "reason": "no_public_stations", "http_status": 400}

        chosen_st = None
        if station_id:
            for st in pub_sts:
                if str(st.station_id) == str(station_id):
                    chosen_st = st
                    break
        if chosen_st is None:
            # Prefer a Ceres station when available & no specific body requested (accessible to starter ships!)
            if not body_id:
                ceres_sts = [s for s in pub_sts if s.parent_body_id == "ceres"]
                if ceres_sts:
                    chosen_st = ceres_sts[self.cycle_index % len(ceres_sts)]
            if chosen_st is None:
                chosen_st = pub_sts[self.cycle_index % len(pub_sts)]

        b_id = str(body_id or chosen_st.parent_body_id)
        st_id = str(chosen_st.station_id)
        st_name = str(chosen_st.name)

        # Organic safety: never drop a PIRATE_BLOCKADE on a body with active player AutonomyPlans
        if not manual and req_kind == "PIRATE_BLOCKADE" and self._body_has_active_player_autopilot(b_id):
            req_kind = "STATION_SHORTAGE_CRISIS"

        self.seq += 1
        crisis_id = f"crisis_{self.seq:03d}_{uuid.uuid4().hex[:6]}"
        deadline_ns = int(now_ns) + int(round(self.duration_s * NS_PER_SECOND))
        meta: dict[str, Any] = {"station_name": st_name}

        if req_kind == "STATION_SHORTAGE_CRISIS":
            trade = self.world.trade
            pick_cid = str(commodity_id or "").strip()
            if pick_cid not in COMMODITY_SPECS:
                # Choose most scarce industrial/survival commodity at chosen_st
                candidates = ("water_ice_kg", "refined_ore_kg", "rations_kg", "o2_kg", "volatiles_kg")
                best_ratio = 999.0
                pick_cid = "water_ice_kg"
                for cid in candidates:
                    slot = trade.inventory.get((st_id, cid))
                    if slot is None or slot.capacity_minor <= 0:
                        continue
                    ratio = float(slot.quantity_minor) / float(max(1, slot.capacity_minor))
                    if ratio < best_ratio and trade.available_capacity_minor(st_id, cid) >= 200 * MINOR_PER_UNIT:
                        best_ratio = ratio
                        pick_cid = cid
            spec = COMMODITY_SPECS[pick_cid]
            goal_kg = 240.0
            locked_m, issuer_w = self._lock_crisis_escrow(crisis_id, 300_000, int(now_ns))
            meta["issuer_wallet_id"] = issuer_w
            meta["commodity_name"] = spec.name
            crisis = SectorCrisis(
                crisis_id=crisis_id,
                kind="STATION_SHORTAGE_CRISIS",
                status="ACTIVE",
                title=f"{st_name} {spec.name} Shortage",
                summary=(
                    f"Emergency supply request at {st_name} ({b_id.upper()}): deliver {goal_kg:.0f} kg "
                    f"of {spec.name} via spot trade, contracts, or fleet charters for a "
                    f"{locked_m / CURRENCY_MINOR_PER_CR:,.0f} Cr Sol Treasury relief bonus."
                ),
                body_id=b_id,
                station_id=st_id,
                commodity_id=pick_cid,
                goal_kg=goal_kg,
                progress_kg=0.0,
                reward_minor=locked_m,
                standing_bonus=12,
                started_ns=int(now_ns),
                deadline_ns=deadline_ns,
                metadata=meta,
            )

        elif req_kind == "PIRATE_BLOCKADE":
            from .engineering import ShipEngineeringState
            from .propulsion import get_propulsion_profile, is_valid_propulsion_profile, starter_engineering_specs_for_drive
            from .scheduler import HybridShipNode

            st_sv = self.world.catalogue.station_state_bci(st_id, int(now_ns))
            st_pos, st_vel = st_sv.position_m, st_sv.velocity_mps
            r_dir = (1.0, 0.0, 0.0)
            pm = norm(st_pos)
            if pm > 1.0:
                r_dir = (-st_pos[1] / pm, st_pos[0] / pm, 0.0)
            spawn_pos = add(st_pos, scale(r_dir, 35_000.0))
            rid = f"npc_blockade_{self.seq:03d}"
            while rid in self.world.scheduler.nodes or self.world.runtime.registry.get(rid) is not None:
                rid = f"npc_blockade_{self.seq:03d}_{uuid.uuid4().hex[:4]}"
            if self.world.auth.get_account("npc_director") is None:
                self.world.auth.create_account("npc_director", "Live Director OPFOR/Contacts", role="MEMBER")
            drv = "epstein_torch" if is_valid_propulsion_profile("epstein_torch") else "ceres_courier_ntr"
            self.world.runtime.spawn_ship(
                rid,
                "morrigan_patrol",
                owner_account_id="npc_director",
                position_m=list(spawn_pos),
                velocity_mps=list(st_vel),
                frame_id=f"BCI:{b_id}",
                drive_profile=drv,
                faction="pallas_syndicate",
            )
            r_rec = self.world.runtime.registry.get(rid)
            if r_rec is not None:
                r_rec.is_npc = True
            eng = ShipEngineeringState(**starter_engineering_specs_for_drive(drv))
            r_node = HybridShipNode(
                ship_id=rid,
                primary_body_id=b_id,
                epoch_ns=int(now_ns),
                position_m=spawn_pos,
                velocity_mps=st_vel,
                fidelity="COAST_ANALYTIC",
                profile=get_propulsion_profile(drv),
                engineering=eng,
                faction="pallas_syndicate",
            )
            self.world.scheduler.add_node(r_node)
            self.world.sync_ship_actors_from_nodes(ship_ids={rid})
            locked_m, issuer_w = self._lock_crisis_escrow(crisis_id, 400_000, int(now_ns))
            meta["issuer_wallet_id"] = issuer_w
            meta["raider_id"] = rid
            crisis = SectorCrisis(
                crisis_id=crisis_id,
                kind="PIRATE_BLOCKADE",
                status="ACTIVE",
                title=f"Syndicate Blockade at {st_name}",
                summary=(
                    f"Pallas Syndicate raider {rid} is interdicting shipping lanes near {st_name} ({b_id.upper()}). "
                    f"Intercept and neutralize {rid} to claim a {locked_m / CURRENCY_MINOR_PER_CR:,.0f} Cr "
                    f"Sol Treasury clearance bounty (+12 local / +5 Navy standing)."
                ),
                body_id=b_id,
                station_id=st_id,
                target_entity_id=rid,
                goal_kg=1.0,
                progress_kg=0.0,
                reward_minor=locked_m,
                standing_bonus=12,
                started_ns=int(now_ns),
                deadline_ns=deadline_ns,
                metadata=meta,
            )

        elif req_kind == "BELT_MINERAL_RUSH":
            pick_cid = str(commodity_id or "").strip()
            if pick_cid not in ("water_ice_kg", "refined_ore_kg", "volatiles_kg"):
                pick_cid = "water_ice_kg" if (self.seq % 2 == 1) else "refined_ore_kg"
            spec = COMMODITY_SPECS[pick_cid]
            dep_id = f"belt_rush_{b_id}_{self.seq:03d}"
            while dep_id in self.world.mining.deposits:
                dep_id = f"belt_rush_{b_id}_{self.seq:03d}_{uuid.uuid4().hex[:4]}"
            # Place cleanly near the chosen station's orbital radius with small phase lead (~4-8 km)
            a_m = float(chosen_st.elements.a_m) if hasattr(chosen_st, "elements") else CERES_LOW_DEPOT_RADIUS_M
            m0 = float(chosen_st.elements.m0_rad) + math.radians(0.28 + 0.05 * (self.seq % 5))
            init_kg = 800
            dep = BeltDeposit(
                deposit_id=dep_id,
                name=f"Survey Rush Vein {b_id.upper()}-{self.seq:02d}",
                parent_body_id=b_id,
                elements=OrbitalElements(
                    a_m=a_m + 1_200.0,
                    e=0.0008,
                    i_rad=math.radians(0.12),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=m0,
                    epoch_ns=int(chosen_st.elements.epoch_ns),
                ),
                commodity_id=pick_cid,
                composition_grade="HIGH_GRADE",
                initial_minor=init_kg * MINOR_PER_UNIT,
                remaining_minor=init_kg * MINOR_PER_UNIT,
                radius_m=26.0,
                model_key="asteroid_02",
            )
            self.world.mining.deposits[dep_id] = dep
            self.world.mining.revision += 1
            goal_kg = 180.0
            locked_m, issuer_w = self._lock_crisis_escrow(crisis_id, 200_000, int(now_ns))
            meta["issuer_wallet_id"] = issuer_w
            meta["deposit_id"] = dep_id
            meta["deposit_name"] = dep.name
            meta["commodity_name"] = spec.name
            crisis = SectorCrisis(
                crisis_id=crisis_id,
                kind="BELT_MINERAL_RUSH",
                status="ACTIVE",
                title=f"{b_id.upper()} Mineral Rush ({spec.name})",
                summary=(
                    f"High-grade {init_kg} kg {spec.name} vein ({dep.name}, ID {dep_id}) sighted in {b_id.upper()} orbit. "
                    f"Prospect and extract {goal_kg:.0f} kg (manually or via BELT_MINING Charter) for a "
                    f"{locked_m / CURRENCY_MINOR_PER_CR:,.0f} Cr Sol Survey Grant."
                ),
                body_id=b_id,
                station_id=st_id,
                commodity_id=pick_cid,
                target_entity_id=dep_id,
                goal_kg=goal_kg,
                progress_kg=0.0,
                reward_minor=locked_m,
                standing_bonus=10,
                started_ns=int(now_ns),
                deadline_ns=deadline_ns,
                metadata=meta,
            )

        else:  # SOL_RESCUE_EXPEDITION
            st_sv = self.world.catalogue.station_state_bci(st_id, int(now_ns))
            st_pos, st_vel = st_sv.position_m, st_sv.velocity_mps
            r_dir = (0.0, 1.0, 0.0)
            pm = norm(st_pos)
            if pm > 1.0:
                r_dir = (-st_pos[1] / pm, st_pos[0] / pm, 0.0)
            w_pos = add(st_pos, scale(r_dir, 18_000.0))
            wid = authored_recovery.wreck_id if authored_recovery else f"wreck_crisis_{self.seq:03d}"
            while self.world.runtime.registry.get(wid) is not None:
                wid = f"wreck_crisis_{self.seq:03d}_{uuid.uuid4().hex[:4]}"
            self.world.runtime.registry.spawn_entity(
                wid,
                "WRECK",
                created_ns=int(now_ns),
                owner_account_id="npc_director",
                frame_id=f"BCI:{b_id}",
                manifest={
                    "source_ship_id": authored_recovery.ship_name if authored_recovery else f"rsv_expedition_{self.seq:02d}",
                    "hull_id": "lab_courier",
                    "dry_mass_kg": 4200.0,
                    "primary_body_id": b_id,
                    "position_m": [float(w_pos[0]), float(w_pos[1]), float(w_pos[2])],
                    "velocity_mps": [float(st_vel[0]), float(st_vel[1]), float(st_vel[2])],
                    "created_ns": int(now_ns),
                    "delivered": False,
                    "salvaged_alloy_kg": 0.0,
                    "crisis_id": crisis_id,
                },
            )
            locked_m, issuer_w = self._lock_crisis_escrow(crisis_id, 350_000, int(now_ns))
            meta["issuer_wallet_id"] = issuer_w
            meta["wreck_id"] = wid
            if authored_recovery:
                deadline_ns = int(now_ns) + 24 * 3600 * NS_PER_SECOND
                meta["public_brief"] = authored_recovery.brief
            crisis = SectorCrisis(
                crisis_id=crisis_id,
                kind="SOL_RESCUE_EXPEDITION",
                status="ACTIVE",
                title=authored_recovery.title if authored_recovery else f"Adrift Research Vessel ({st_name})",
                summary=(
                    f"{authored_recovery.ship_type if authored_recovery else 'Disabled research courier'} {wid} adrift in {b_id.upper()} orbit near {st_name}. "
                    f"Rendezvous and tow {wid} to station collar (or salvage & decode its black box) "
                    f"for a {locked_m / CURRENCY_MINOR_PER_CR:,.0f} Cr Sol Rescue Grant."
                ),
                body_id=b_id,
                station_id=st_id,
                target_entity_id=wid,
                goal_kg=1.0,
                progress_kg=0.0,
                reward_minor=locked_m,
                standing_bonus=14,
                started_ns=int(now_ns),
                deadline_ns=deadline_ns,
                metadata=meta,
            )

        self.active_crises[crisis.crisis_id] = crisis
        self.cycle_index += 1
        self.next_crisis_ns = int(now_ns) + int(round(self.cooldown_s * NS_PER_SECOND))
        self.revision += 1
        if manual and not authored_recovery and self.on_mutated is not None:
            self.on_mutated()
        return {"ok": True, "crisis": crisis.to_dict(now_ns=int(now_ns))}

    def extend_shortage_window(self, crisis_id: str, now_ns: int, source: str) -> int | None:
        """Give a live shortage one dispatch extension. No new escrow or change to the goal."""
        crisis = self.active_crises.get(crisis_id)
        if (crisis is None or crisis.kind != "STATION_SHORTAGE_CRISIS" or crisis.status != "ACTIVE"
                or crisis.deadline_ns <= now_ns or crisis.metadata.get("dispatch_extension_id")):
            return None
        crisis.deadline_ns += 30 * 60 * NS_PER_SECOND
        crisis.metadata["dispatch_extension_id"] = source
        self.revision += 1
        return crisis.deadline_ns

    # --- Conserved World Progress Hooks ---

    def on_station_delivery(
        self,
        station_id: str,
        commodity_id: str,
        delivered_kg: float,
        account_id: str,
        now_ns: int,
    ) -> list[dict[str, Any]]:
        """Credit real conserved cargo deliveries toward matching STATION_SHORTAGE_CRISIS goals."""
        if delivered_kg <= 0.0 or not self.active_crises:
            return []
        evs: list[dict[str, Any]] = []
        for cid in list(self.active_crises.keys()):
            cr = self.active_crises.get(cid)
            if cr is None or cr.status != "ACTIVE" or cr.kind != "STATION_SHORTAGE_CRISIS":
                continue
            if cr.station_id != str(station_id) or cr.commodity_id != str(commodity_id) or now_ns >= cr.deadline_ns:
                continue
            if str(account_id).startswith("npc_") and not cr.metadata.get("authored_shortage"):
                continue
            cr.progress_kg = round(cr.progress_kg + float(delivered_kg), 3)
            cr.contributions_by_account[str(account_id)] = (
                cr.contributions_by_account.get(str(account_id), 0.0) + float(delivered_kg)
            )
            self.revision += 1
            if cr.progress_kg + 1e-6 >= cr.goal_kg:
                evs.append(self._settle_crisis(cr, resolver_account_id=str(account_id), now_ns=int(now_ns)))
        return evs

    def on_deposit_extracted(
        self,
        deposit_id: str,
        extracted_kg: float,
        account_id: str,
        now_ns: int,
    ) -> list[dict[str, Any]]:
        """Credit real conserved belt extractions toward matching BELT_MINERAL_RUSH goals."""
        if extracted_kg <= 0.0 or not self.active_crises or str(account_id).startswith("npc_"):
            return []
        evs: list[dict[str, Any]] = []
        for cid in list(self.active_crises.keys()):
            cr = self.active_crises.get(cid)
            if cr is None or cr.status != "ACTIVE" or cr.kind != "BELT_MINERAL_RUSH":
                continue
            if cr.target_entity_id != str(deposit_id):
                continue
            cr.progress_kg = round(cr.progress_kg + float(extracted_kg), 3)
            cr.contributions_by_account[str(account_id)] = (
                cr.contributions_by_account.get(str(account_id), 0.0) + float(extracted_kg)
            )
            self.revision += 1
            if cr.progress_kg + 1e-6 >= cr.goal_kg:
                evs.append(self._settle_crisis(cr, resolver_account_id=str(account_id), now_ns=int(now_ns)))
        return evs

    def on_ship_destroyed(
        self,
        destroyed_ship_id: str,
        killer_account_id: str | None,
        now_ns: int,
    ) -> list[dict[str, Any]]:
        """Settle matching PIRATE_BLOCKADE when the named blockade ship is verified DESTROYED."""
        if not self.active_crises:
            return []
        evs: list[dict[str, Any]] = []
        for cid in list(self.active_crises.keys()):
            cr = self.active_crises.get(cid)
            if cr is None or cr.status != "ACTIVE" or cr.kind != "PIRATE_BLOCKADE":
                continue
            if cr.target_entity_id != str(destroyed_ship_id):
                continue
            acct = str(killer_account_id or "acc_captain")
            cr.progress_kg = 1.0
            cr.contributions_by_account[acct] = 1.0
            evs.append(self._settle_crisis(cr, resolver_account_id=acct, now_ns=int(now_ns)))
        return evs

    def on_wreck_recovered(
        self,
        wreck_id: str,
        account_id: str,
        now_ns: int,
        *,
        persist: bool = True,
    ) -> list[dict[str, Any]]:
        """Settle matching SOL_RESCUE_EXPEDITION on tow-collar delivery or black-box decode."""
        if not self.active_crises:
            return []
        evs: list[dict[str, Any]] = []
        for cid in list(self.active_crises.keys()):
            cr = self.active_crises.get(cid)
            if cr is None or cr.status != "ACTIVE" or cr.kind != "SOL_RESCUE_EXPEDITION":
                continue
            if cr.target_entity_id != str(wreck_id) or now_ns >= cr.deadline_ns:
                continue
            acct = str(account_id or "acc_captain")
            cr.progress_kg = 1.0
            cr.contributions_by_account[acct] = 1.0
            evs.append(self._settle_crisis(cr, resolver_account_id=acct, now_ns=int(now_ns), manual_persist=persist))
        return evs

    def advance_to(self, now_ns: int) -> list[dict[str, Any]]:
        """O(1) idle fast-path step expiring overdue crises (refunding escrow) and spawning new ones."""
        now_i = int(now_ns)
        evs: list[dict[str, Any]] = []

        if self.active_crises:
            for cid in list(self.active_crises.keys()):
                cr = self.active_crises.get(cid)
                if cr is None or cr.status != "ACTIVE":
                    continue
                if now_i >= int(cr.deadline_ns):
                    refunded = self._refund_crisis_escrow(cr, now_i)
                    cr.status = "EXPIRED"
                    cr.resolved_ns = now_i
                    self.active_crises.pop(cid, None)
                    self._remember_case(cr)
                    self.revision += 1
                    evs.append({
                        "kind": "pu_sector_crisis_expired",
                        "crisis_id": cr.crisis_id,
                        "crisis_kind": cr.kind,
                        "refunded_minor": int(refunded),
                    })

        if self.enabled and len(self.active_crises) < MAX_ACTIVE_ORGANIC_CRISES and now_i >= int(self.next_crisis_ns):
            # Defer organic crisis launch while any player ship is in an active AutonomyPlan or heliocentric cruise
            aut = getattr(self.world, "autonomy", None)
            sched = getattr(self.world, "scheduler", None)
            in_transit = False
            if aut is not None and sched is not None:
                for sid, node in sched.nodes.items():
                    if str(sid).startswith("npc_"):
                        continue
                    if str(node.primary_body_id).lower() == "sol" or aut.active_plan_for_ship(sid) is not None:
                        in_transit = True
                        break
            if in_transit:
                self.next_crisis_ns = now_i + int(round(self.cooldown_s * NS_PER_SECOND))
                return evs
            tr = self.trigger_crisis(now_i, manual=False)
            if tr.get("ok"):
                cr_d = tr["crisis"]
                evs.append({
                    "kind": "pu_sector_crisis_started",
                    "crisis_id": cr_d["crisis_id"],
                    "crisis_kind": cr_d["kind"],
                    "title": cr_d["title"],
                    "body_id": cr_d["body_id"],
                    "station_id": cr_d.get("station_id"),
                })
        return evs

    def get_state(self, now_ns: int) -> dict[str, Any]:
        now_i = int(now_ns)
        next_eta = (
            round(max(0.0, (int(self.next_crisis_ns) - now_i) / float(NS_PER_SECOND)), 1)
            if self.enabled and len(self.active_crises) < MAX_ACTIVE_ORGANIC_CRISES
            else None
        )
        return {
            "ok": True,
            "enabled": bool(self.enabled),
            "cooldown_s": round(float(self.cooldown_s), 1),
            "duration_s": round(float(self.duration_s), 1),
            "next_crisis_eta_s": next_eta,
            "active_count": len(self.active_crises),
            "active_crises": [
                cr.to_dict(now_ns=now_i)
                for _cid, cr in sorted(self.active_crises.items())
            ],
            "history": [cr.to_dict() for cr in reversed(self.history[-10:])],
            "revision": int(self.revision),
        }

    def export_state(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "cooldown_s": float(self.cooldown_s),
            "duration_s": float(self.duration_s),
            "next_crisis_ns": int(self.next_crisis_ns),
            "cycle_index": int(self.cycle_index),
            "seq": int(self.seq),
            "revision": int(self.revision),
            "active_crises": [cr.to_dict() for _cid, cr in sorted(self.active_crises.items())],
            "history": [cr.to_dict() for cr in self.history],
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        if not isinstance(saved, dict):
            return
        self.enabled = bool(saved.get("enabled", True))
        self.cooldown_s = max(300.0, float(saved.get("cooldown_s", DEFAULT_CRISIS_COOLDOWN_S)))
        self.duration_s = max(600.0, float(saved.get("duration_s", DEFAULT_CRISIS_DURATION_S)))
        self.next_crisis_ns = max(0, int(saved.get("next_crisis_ns", int(round(self.cooldown_s * NS_PER_SECOND)))))
        self.cycle_index = max(0, int(saved.get("cycle_index", 0)))
        self.seq = max(0, int(saved.get("seq", 0)))
        self.revision = max(1, int(saved.get("revision", 1)))
        self.active_crises = {}
        for item in saved.get("active_crises") or ():
            if isinstance(item, dict) and item.get("crisis_id"):
                cr = SectorCrisis.from_dict(item)
                self.active_crises[cr.crisis_id] = cr
        self.history = [
            SectorCrisis.from_dict(item)
            for item in (saved.get("history") or ())
            if isinstance(item, dict) and item.get("crisis_id")
        ]
