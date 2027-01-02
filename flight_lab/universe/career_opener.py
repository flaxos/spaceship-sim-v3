"""Persistent Universe First-15-Minutes Career Opener (Track G · F-01, ADR-156).

Provides a tight, zero-friction, server-authoritative 5-beat career opener connecting:
  1. Undock & Clear Berth
  2. Epstein Flip-and-Burn Transfer
  3. Paid Delivery (contract or trade sale)
  4. Refuel Reaction Mass
  5. First Mining or Sensor Beat

All progress is derived from authoritative simulation state and persisted per account
in `runtime.config[CAREER_OPENER_CONFIG_KEY]`. Graduation payout (`500 Cr` + `+5` Ceres
Combine standing) is strictly zero-sum from `wallet_treasury_sol` (or richest station
wallet on Ceres-only fixtures) so `reconcile_ledger()['ok'] == True` is preserved.
"""
from __future__ import annotations

from typing import Any, Callable

CAREER_OPENER_CONFIG_KEY = "_pu_career_opener"
OPENER_GRADUATION_REWARD_CR = 500.0
OPENER_GRADUATION_STANDING_PTS = 5
OPENER_GRADUATION_FACTION = "ceres_combine"

OPENER_STEP_SPECS: tuple[dict[str, str], ...] = (
    {
        "step_id": "undock",
        "title": "Undock and clear berth",
        "prompt": "Pick a local job at Ceres, then cast off for your first delivery.",
        "action_id": "plot_first_hop",
        "action_label": "Plot first hop",
    },
    {
        "step_id": "flip_burn",
        "title": "Longburn flip-and-burn",
        "prompt": "Calculate and approve a flip-and-burn flight plan to Ceres High Depot or another port.",
        "action_id": "plot_flip_burn",
        "action_label": "Plot flip-and-burn",
    },
    {
        "step_id": "paid_delivery",
        "title": "Paid delivery",
        "prompt": "Accept a local freight job ($0 cargo) or sell stock for your first settled payout.",
        "action_id": "browse_jobs",
        "action_label": "Browse local jobs",
    },
    {
        "step_id": "refuel",
        "title": "Top up propellant",
        "prompt": "Refuel main propellant at any docked port service berth.",
        "action_id": "refuel_ship",
        "action_label": "Refuel at berth",
    },
    {
        "step_id": "mining_sensor",
        "title": "Mining or sensor beat",
        "prompt": "Survey an asteroid deposit, answer a radio hail, decode a black box, or run a sensor ping.",
        "action_id": "open_mining",
        "action_label": "Open belt mining",
    },
)


class CareerOpenerTracker:
    """Account-scoped 5-beat First-15-Minutes Career Opener backed by live ship/world truth."""

    def __init__(self, world: Any, on_mutated: Callable[[], None] | None = None) -> None:
        self.world = world
        self.on_mutated = on_mutated
        # account_id -> {completed_steps: list[str], dismissed: bool, bonus_claimed: bool}
        self._accounts: dict[str, dict[str, Any]] = {}
        self.revision: int = 0

    def export_state(self) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for acct, st in sorted(self._accounts.items()):
            rows.append({
                "account_id": acct,
                "completed_steps": list(st.get("completed_steps", [])),
                "dismissed": bool(st.get("dismissed", False)),
                "bonus_claimed": bool(st.get("bonus_claimed", False)),
            })
        return {"revision": int(self.revision), "accounts": rows}

    def restore_state(self, saved: dict[str, Any]) -> None:
        self._accounts.clear()
        if not isinstance(saved, dict):
            return
        self.revision = int(saved.get("revision", 0))
        valid_ids = {s["step_id"] for s in OPENER_STEP_SPECS}
        for item in saved.get("accounts") or ():
            if not isinstance(item, dict):
                continue
            acct = str(item.get("account_id") or "").strip()
            if not acct:
                continue
            done_list = [str(s) for s in (item.get("completed_steps") or ()) if str(s) in valid_ids]
            self._accounts[acct] = {
                "completed_steps": done_list,
                "dismissed": bool(item.get("dismissed", False)),
                "bonus_claimed": bool(item.get("bonus_claimed", False)),
            }

    def _acct_entry(self, account_id: str) -> dict[str, Any]:
        aid = str(account_id).strip()
        ent = self._accounts.get(aid)
        if ent is None:
            ent = {"completed_steps": [], "dismissed": False, "bonus_claimed": False}
            self._accounts[aid] = ent
        return ent

    def _detect_live_completions(self, account_id: str, ship_id: str) -> set[str]:
        found: set[str] = set()
        world = self.world
        sched = getattr(world, "scheduler", None)
        node = sched.nodes.get(ship_id) if sched is not None else None
        autonomy = getattr(world, "autonomy", None)
        trade = getattr(world, "trade", None)
        mining = getattr(world, "mining", None)
        comms = getattr(world, "comms", None)
        combat = getattr(world, "combat", None)

        dock_st = ""
        fuel_kg = 0.0
        fuel_cap = 0.0
        pbody = "ceres"
        if node is not None:
            dock_st = str(node.docked_station_id or "") if getattr(node, "fidelity", "") == "DOCKED" else ""
            eng = getattr(node, "engineering", None)
            fuel_kg = float(getattr(eng, "main_fuel_kg", 0.0) or 0.0)
            fuel_cap = float(getattr(eng, "main_fuel_cap_kg", 0.0) or 0.0)
            pbody = str(getattr(node, "primary_body_id", "ceres") or "ceres").lower()

        # 1. Undock & clear berth
        ship_plans = []
        if autonomy is not None and isinstance(getattr(autonomy, "plans", None), dict):
            ship_plans = [p for p in autonomy.plans.values() if p.candidate.ship_id == ship_id]
        if (
            (node is not None and getattr(node, "fidelity", "") != "DOCKED")
            or (dock_st and dock_st != "ceres_low_depot")
        ):
            found.add("undock")

        # 2. Epstein flip-and-burn transfer
        active_or_done_plan = any(
            str(getattr(p, "status", "")).upper() in (
                "EXECUTING", "COMPLETED",
            )
            for p in ship_plans
        )
        if active_or_done_plan or (dock_st and dock_st != "ceres_low_depot") or pbody != "ceres":
            found.add("undock")
            found.add("flip_burn")

        # 3. Paid delivery (freight, passengers, or trade/story proceeds)
        acct_wid = trade.account_wallet_id(account_id) if trade is not None else ""
        if trade is not None:
            if any(
                str(c.status).upper() in ("COMPLETED", "SETTLED")
                and (str(c.assigned_ship_id or "") == str(ship_id) or str(c.assigned_account_id or "") == str(account_id))
                for c in getattr(trade, "contracts", {}).values()
            ):
                found.add("paid_delivery")
            elif acct_wid:
                for m in getattr(trade, "money_ledger", ()):
                    if str(m.get("credit_wallet", "")) == acct_wid:
                        rsn = str(m.get("reason", "")).lower()
                        if any(
                            rsn.startswith(pfx)
                            for pfx in ("contract_", "trade_sell", "spot_sell", "market_sell", "bounty_", "story_arc_chapter:")
                        ):
                            found.add("paid_delivery")
                            break

        passenger_ops = getattr(world, "passengers", None)
        if passenger_ops is not None and any(
            m.status == "COMPLETED" and m.settled_minor > 0
            and m.assigned_account_id == account_id for m in passenger_ops.manifests.values()
        ):
            found.add("paid_delivery")

        # 4. Refuel reaction mass
        if trade is not None:
            if any(
                str(j.ship_id) == str(ship_id)
                and (
                    str(getattr(j, "service_kind", "") or "").upper() == "REFUEL"
                    or str(getattr(j, "commodity_id", "") or "") == "main_fuel_kg"
                )
                and int(getattr(j, "moved_minor", 0) or 0) > 0
                for j in getattr(trade, "transfer_jobs", {}).values()
            ):
                found.add("refuel")
            elif acct_wid:
                for m in getattr(trade, "money_ledger", ()):
                    if str(m.get("debit_wallet", "")) == acct_wid:
                        rsn = str(m.get("reason", "")).lower()
                        if "refuel" in rsn or "main_fuel" in rsn or "resupply" in rsn:
                            found.add("refuel")
                            break

        # 5. First mining or sensor/comms beat
        if mining is not None:
            if any(account_id in getattr(d, "surveyed_by", set()) for d in getattr(mining, "deposits", {}).values()):
                found.add("mining_sensor")
            elif float(getattr(mining, "total_extracted_kg_for", lambda _s: 0.0)(ship_id) or 0.0) > 0.0:
                found.add("mining_sensor")
        if "mining_sensor" not in found and comms is not None:
            if any(
                str(getattr(h, "ship_id", "")) == str(ship_id) and str(getattr(h, "status", "")).upper() == "RESOLVED"
                for h in getattr(comms, "hails", ())
            ):
                found.add("mining_sensor")
            elif any(
                bool(getattr(bb, "decoded", False)) and str(getattr(bb, "recovered_by_account_id", "")) == str(account_id)
                for bb in getattr(comms, "black_boxes", {}).values()
            ):
                found.add("mining_sensor")
            elif any(str(getattr(msg, "sender_id", "")) == str(ship_id) for msg in getattr(comms, "messages", ())):
                found.add("mining_sensor")
        if "mining_sensor" not in found and combat is not None:
            st_map = getattr(combat, "ships", {}) if hasattr(combat, "ships") else {}
            c_ship = st_map.get(ship_id) if isinstance(st_map, dict) else None
            if c_ship is not None and int(getattr(c_ship, "sensor_ping_until_ns", 0) or 0) > 0:
                found.add("mining_sensor")

        return found

    def get_state(self, *, account_id: str, ship_id: str) -> dict[str, Any]:
        ent = self._acct_entry(account_id)
        sticky = list(ent["completed_steps"])
        sticky_set = set(sticky)
        live = self._detect_live_completions(account_id, ship_id)
        changed = False
        for spec in OPENER_STEP_SPECS:
            sid = spec["step_id"]
            if sid in live and sid not in sticky_set:
                sticky.append(sid)
                sticky_set.add(sid)
                changed = True
        if changed:
            ent["completed_steps"] = sticky
            self.revision += 1
            if self.on_mutated is not None:
                self.on_mutated()

        steps_out: list[dict[str, Any]] = []
        current_step: dict[str, Any] | None = None
        for idx, spec in enumerate(OPENER_STEP_SPECS):
            done = spec["step_id"] in sticky_set
            is_active = (not done) and (current_step is None)
            row = {
                "step_id": spec["step_id"],
                "index": idx + 1,
                "title": spec["title"],
                "prompt": spec["prompt"],
                "action_id": spec["action_id"],
                "action_label": spec["action_label"],
                "done": done,
                "active": is_active,
            }
            if is_active:
                current_step = row
            steps_out.append(row)

        completed_count = len(sticky_set)
        total_steps = len(OPENER_STEP_SPECS)
        all_done = completed_count >= total_steps
        return {
            "ok": True,
            "account_id": str(account_id),
            "ship_id": str(ship_id),
            "revision": int(self.revision),
            "steps": steps_out,
            "current_step": current_step,
            "completed_count": completed_count,
            "total_steps": total_steps,
            "completed": all_done,
            "dismissed": bool(ent["dismissed"]),
            "bonus_claimed": bool(ent["bonus_claimed"]),
            "graduation_reward_cr": OPENER_GRADUATION_REWARD_CR,
            "graduation_standing_pts": OPENER_GRADUATION_STANDING_PTS,
            "graduation_faction": OPENER_GRADUATION_FACTION,
        }

    def handle_action(self, action: str, *, account_id: str, ship_id: str) -> dict[str, Any]:
        act = str(action or "").strip().lower()
        ent = self._acct_entry(account_id)

        if act == "dismiss":
            if not ent["dismissed"]:
                ent["dismissed"] = True
                self.revision += 1
                if self.on_mutated is not None:
                    self.on_mutated()
            return self.get_state(account_id=account_id, ship_id=ship_id)

        if act == "resume":
            if ent["dismissed"]:
                ent["dismissed"] = False
                self.revision += 1
                if self.on_mutated is not None:
                    self.on_mutated()
            return self.get_state(account_id=account_id, ship_id=ship_id)

        if act == "claim_bonus":
            st = self.get_state(account_id=account_id, ship_id=ship_id)
            if ent["bonus_claimed"]:
                return {"ok": False, "reason": "bonus_already_claimed", "http_status": 409}
            if not st["completed"]:
                return {
                    "ok": False,
                    "reason": "opener_incomplete",
                    "detail": f"Complete all {st['total_steps']} beats first ({st['completed_count']}/{st['total_steps']}).",
                    "http_status": 409,
                }
            trade = getattr(self.world, "trade", None)
            now_ns = int(self.world.runtime.clock.sim_time_ns)
            paid_cr = 0.0
            reward_minor = int(round(OPENER_GRADUATION_REWARD_CR * 100.0))
            if trade is not None and reward_minor > 0:
                src_wid = "wallet_treasury_sol" if "wallet_treasury_sol" in trade.wallets else ""
                if not src_wid:
                    best_bal = -1
                    for wid, w in sorted(trade.wallets.items()):
                        if str(wid).startswith("wallet_station_") and int(w.get("balance_minor", 0)) > best_bal:
                            best_bal = int(w.get("balance_minor", 0))
                            src_wid = str(wid)
                if src_wid:
                    avail = max(0, int(trade.wallets[src_wid].get("balance_minor", 0)) - 10_000)
                    amt = min(reward_minor, avail)
                    if amt > 0:
                        dst_wid = trade.account_wallet_id(account_id)
                        trade.ensure_wallet(dst_wid, owner_account_id=account_id)
                        sref = f"career_opener_grad:{trade.universe_id}:{account_id}"
                        ok_t, _ = trade._transfer_money(
                            debit_wallet_id=src_wid,
                            credit_wallet_id=dst_wid,
                            amount_minor=amt,
                            settlement_ref=sref,
                            reason="career_opener_graduation_bonus",
                            epoch_ns=now_ns,
                        )
                        if ok_t:
                            paid_cr = amt / 100.0
                            trade._dirty_sql = True
            if trade is not None and hasattr(trade, "award_standing"):
                trade.award_standing(account_id, OPENER_GRADUATION_FACTION, OPENER_GRADUATION_STANDING_PTS)
            ent["bonus_claimed"] = True
            self.revision += 1
            if self.on_mutated is not None:
                self.on_mutated()
            return {
                "ok": True,
                "paid_cr": paid_cr,
                "standing_pts": OPENER_GRADUATION_STANDING_PTS,
                "faction_id": OPENER_GRADUATION_FACTION,
                **self.get_state(account_id=account_id, ship_id=ship_id),
            }

        return {"ok": False, "reason": f"unknown_action:{act}", "http_status": 400}
