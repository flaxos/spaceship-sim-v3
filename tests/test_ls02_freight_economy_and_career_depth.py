"""LS-02 · Freight Economy & Career Depth (ADR-105) Verification Suite.

Covers:
1. 100% mass-conserved station recipe audit (`audit_all_archetype_recipes`), distinct
   commodity grades/tiers/handling/propellant separation, and OPTIONAL demand deferral
   under SURVIVAL deficits.
2. Transparent local pricing (`explain_station_price`, `price_drivers`, 48h arrival
   cooling, strict `sell < buy` anti-arbitrage spread, explicit MERCHANT_SPECULATION vs
   FREIGHT_CONTRACT separation) and itemized contract pricing (`compute_contract_pricing`:
   handling, loaded-vs-empty rocket-equation burn delta, berth queue delay, deadhead vs
   return-load availability, demand-tier urgency).
3. Ceres round-trip persistence parity (uninterrupted vs save/rejoin: exact single
   custody receipt, single payout, single stock consumption), explicit `PRO_RATA`
   partial settlement, and recurring stock-backed Standing Contract Series (`1/3 -> 3/3`
   with streak bonus, idempotency, and OBSERVER 403 RBAC).
4. Saturn production chain (`Enceladus -> Titan -> Rhea` + `Titan -> Enceladus`
   filtration/pump spares return load unblocking `enceladus_potable_refine`), late-delivery
   consumer impact (`rhea_life_support_synth` blocking + price spike), and player + NPC
   shortage resolution & premium cooling.
5. 28-day multi-week Sol economy stability: zero phantom replenishments, zero runaway
   prices, zero free-money loops, zero stranded ports, and regional comparative advantage.
6. Live headless Chrome CDP `/universe` verification across `1440x960` desktop and
   `390x844 @ 145%` phone (`HIGH_CONTRAST`) covering contract type badges, expandable
   "Why this pay?" breakdown, 1-click `SELECT RETURN`, `ENROLL STANDING`, market grade/
   price-drivers table, and zero horizontal overflow or JS console errors.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.ephemeris import CATALOGUE_VERSION_CERES, CATALOGUE_VERSION_SOL
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.supply_network import (
    ProductionRecipe,
    audit_all_archetype_recipes,
    audit_recipe_conservation,
)
from flight_lab.universe.trade import (
    ARRIVAL_COOLING_WINDOW_NS,
    COMMODITY_SPECS,
    NS_PER_SECOND,
)


def _http_json(base: str, path: str, *, method: str = "GET", token: str = "", body: dict | None = None) -> tuple[int, dict]:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    raw = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        raw = json.dumps(body).encode("utf-8")
    req = Request(f"{base}{path}", data=raw, headers=headers, method=method)
    try:
        with urlopen(req, timeout=10) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {}
        return int(exc.code), payload


def _complete_transfer(world, ship_id: str, step_s: float = 120.0, max_steps: int = 200) -> None:
    for _ in range(max_steps):
        active = [
            j for j in world.trade.transfer_jobs.values()
            if j.ship_id == ship_id and j.status == "ACTIVE"
        ]
        if not active:
            return
        world.advance_by_seconds(step_s)
    raise AssertionError(f"Transfer did not finish for {ship_id}")


def _move_and_dock(world, ship_id: str, station_id: str, berth_id: str | None = None) -> None:
    node = world.scheduler.nodes[ship_id]
    now_ns = int(world.runtime.clock.sim_time_ns)
    if node.fidelity == "DOCKED":
        if node.docked_station_id == station_id:
            return
        prev_st = str(node.docked_station_id or "")
        prev_b = str(node.docked_berth_id or "")
        world.scheduler.undock_ship(ship_id, now_ns, push_off_mps=0.05)
        world.trade.on_undocked(ship_id, prev_st, prev_b, now_ns)
    st = world.catalogue.stations[station_id]
    use_berth = str(berth_id or (st.ports[0].berth_id if st.ports else "berth_alpha"))
    sv = world.catalogue.station_state_bci(station_id, now_ns)
    node.primary_body_id = st.parent_body_id
    node.position_m = sv.position_m
    node.velocity_mps = sv.velocity_mps
    node.fidelity = "DOCKED"
    node.docked_station_id = station_id
    node.docked_berth_id = use_berth
    node.station_keeping_station_id = station_id
    node.epoch_ns = now_ns
    world.trade.on_docked(ship_id, station_id, use_berth, now_ns)


def _make_gateway(world) -> PersistentApiGateway:
    return PersistentApiGateway(
        world.runtime,
        world.store,
        world.auth,
        world.catalogue,
        port=0,
        recovery_mgr=world.recovery,
        planner_handler=world.autonomy.request_transfer_plans,
        autonomy_handler=world.autonomy,
        service_handler=world.services,
        comms_handler=world.comms,
        logistics_handler=world.logistics,
    )


class LS02FreightEconomyAndCareerDepthTests(unittest.TestCase):
    def test_recipe_conservation_audit_and_distinct_commodities(self) -> None:
        audit = audit_all_archetype_recipes()
        self.assertTrue(audit["ok"], f"Recipe conservation violations: {audit['violations']}")
        self.assertGreaterEqual(audit["recipe_count"], 24)
        self.assertEqual(audit["violations"], [])

        # Deliberate violation (mass created out of thin air without extraction_source) must fail audit
        bad = ProductionRecipe(
            recipe_id="bad_phantom_forge",
            inputs={"water_ice_kg": 10.0},
            outputs={"potable_water_kg": 25.0},
            cycle_hours=6.0,
        )
        bad_res = audit_recipe_conservation(bad)
        self.assertFalse(bad_res["ok"])
        self.assertTrue(any("mass_imbalance" in v for v in bad_res["errors"]))

        # Verify commodity distinction: raw ice != potable water != propellant
        ice = COMMODITY_SPECS["water_ice_kg"]
        pot = COMMODITY_SPECS["potable_water_kg"]
        fuel = COMMODITY_SPECS["main_fuel_kg"]
        flt = COMMODITY_SPECS["filtration_spares_kg"]
        hab = COMMODITY_SPECS["hab_upgrades_lot"]

        self.assertEqual((ice.grade, ice.demand_tier, ice.is_propellant), ("BULK", "PRODUCTIVE", False))
        self.assertEqual((pot.grade, pot.demand_tier, pot.is_propellant), ("REFINED", "SURVIVAL", False))
        self.assertEqual((fuel.grade, fuel.demand_tier, fuel.is_propellant), ("REFINED", "PRODUCTIVE", True))
        self.assertEqual((flt.grade, flt.demand_tier, flt.handling_profile), ("PRECISION", "PRODUCTIVE", "SEALED_PALLET"))
        self.assertEqual((hab.grade, hab.demand_tier), ("PRECISION", "OPTIONAL"))

        # Verify OPTIONAL demand deferral under SURVIVAL deficit
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "ceres.db")
            world, _ = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            try:
                sid = "ceres_low_depot"
                p_healthy = world.trade.explain_station_price(sid, "hab_upgrades_lot")
                self.assertFalse(p_healthy["optional_deferred"])

                # Drop SURVIVAL potable_water_kg reserve below 40% target -> OPTIONAL upgrades defer
                world.trade.inventory[(sid, "potable_water_kg")].quantity_minor = 10_000
                has_def, def_list = world.trade.station_has_survival_deficit(sid)
                self.assertTrue(has_def)
                self.assertIn("potable_water_kg", def_list)
                p_deferred = world.trade.explain_station_price(sid, "hab_upgrades_lot")
                self.assertTrue(p_deferred["optional_deferred"])
                self.assertLess(p_deferred["buy_price_minor"], p_healthy["buy_price_minor"])
                self.assertTrue(any("deferred" in d.lower() for d in p_deferred["price_drivers"]))
            finally:
                world.close(clean_shutdown=True)

    def test_transparent_local_pricing_arrival_cooling_zero_arbitrage_and_contract_pricing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "sol.db")
            world, _ = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=0)
            try:
                # Strict anti-arbitrage spread across every station & commodity
                for sid, st in world.catalogue.stations.items():
                    if not st.public_visible:
                        continue
                    mkt = world.trade.station_market(sid)
                    self.assertTrue(mkt["ok"])
                    self.assertIn("capital", mkt["trade_mode_note"].lower())
                    for row in mkt["commodities"]:
                        spec = COMMODITY_SPECS[row["commodity_id"]]
                        self.assertGreaterEqual(row["buy_price_minor"], spec.min_price_minor)
                        self.assertLessEqual(row["buy_price_minor"], spec.max_price_minor)
                        self.assertLess(row["sell_price_minor"], row["buy_price_minor"], (sid, row["commodity_id"]))
                        self.assertEqual(row["trade_mode"], "MERCHANT_SPECULATION")
                        self.assertTrue(len(row["price_drivers"]) >= 1)

                # Scarcity spike & 48h arrival cooling
                sid = "ceres_high_depot"
                world.trade.inventory[(sid, "potable_water_kg")].quantity_minor = 40_000
                t0 = int(world.runtime.clock.sim_time_ns)
                p_scarce = world.trade.explain_station_price(sid, "potable_water_kg", now_ns=t0)
                world.trade.record_arrival(sid, "potable_water_kg", 250_000, t0)
                p_cooled = world.trade.explain_station_price(sid, "potable_water_kg", now_ns=t0 + 60 * NS_PER_SECOND)
                self.assertLess(p_cooled["buy_price_minor"], p_scarce["buy_price_minor"])
                self.assertGreater(p_cooled["arrival_cooling_pct"], 0.0)
                self.assertTrue(any("cooling" in d.lower() for d in p_cooled["price_drivers"]))
                p_after_48h = world.trade.explain_station_price(
                    sid, "potable_water_kg", now_ns=t0 + ARRIVAL_COOLING_WINDOW_NS + 60 * NS_PER_SECOND
                )
                self.assertEqual(p_after_48h["arrival_cooling_pct"], 0.0)
                self.assertEqual(p_after_48h["buy_price_minor"], p_scarce["buy_price_minor"])

                # Contract pricing breakdown: loaded burn delta, berth queue delay, deadhead vs return load
                base_p = world.trade.compute_contract_pricing(
                    "ceres_low_depot", "ceres_high_depot", "water_ice_kg", 500_000, ship_id="hesper_01"
                )
                self.assertGreater(base_p["loaded_fuel_kg"], base_p["empty_fuel_kg"])
                self.assertGreater(base_p["cargo_mass_fuel_delta_kg"], 0.0)
                self.assertTrue(base_p["has_return_load"])
                self.assertEqual(base_p["deadhead_or_return_minor"], 0)
                self.assertIn("Handling", base_p["pay_explanation"])
                self.assertIn("Loaded burn", base_p["pay_explanation"])

                # Occupy all berths at ceres_high_depot -> berth queue delay premium increases
                st_hi = world.catalogue.stations["ceres_high_depot"]
                res_ids = []
                for idx, port in enumerate(st_hi.ports):
                    sh_id = "hesper_01"
                    r = world.trade.reserve_berth(
                        ship_id=sh_id,
                        station_id="ceres_high_depot",
                        berth_id=port.berth_id,
                        principal_id="acc_captain",
                        duration_s=3_600.0,
                    )
                    if r.get("ok"):
                        res_ids.append((r["berth_reservation"]["berth_res_id"], sh_id))
                q_p = world.trade.compute_contract_pricing(
                    "ceres_low_depot", "ceres_high_depot", "water_ice_kg", 500_000, ship_id="hesper_01"
                )
                self.assertGreater(q_p["dest_wait_s"], 0.0)
                self.assertGreater(q_p["berth_delay_minor"], base_p["berth_delay_minor"])
                for rid, shid in res_ids:
                    world.trade.release_berth_reservation(rid, shid)

                # Shortage run vs standard freight urgency & no-return-load deadhead check
                dead_p = world.trade.compute_contract_pricing(
                    "ceres_low_depot", "rhea_research_ring", "volatiles_kg", 200_000, ship_id="hesper_01", contract_type="SHORTAGE_RUN"
                )
                self.assertFalse(dead_p["has_return_load"])
                self.assertGreater(dead_p["deadhead_or_return_minor"], 0)
                self.assertGreater(dead_p["urgency_and_risk_minor"], 0)

                # Card distinguishes FREIGHT_CONTRACT (0 capital at risk) from MERCHANT_SPECULATION
                card = world.trade.build_contract_card(world.trade.contracts["ctr_ceres_water_01"], ship_id="hesper_01")
                self.assertEqual(card["financials"]["trade_mode"], "FREIGHT_CONTRACT")
                self.assertEqual(card["financials"]["capital_at_risk_cr"], 0.0)
                self.assertGreaterEqual(len(card["return_loads"]), 1)
                self.assertEqual(card["return_loads"][0]["contract_id"], "ctr_ceres_rations_return_03")
            finally:
                world.close(clean_shutdown=True)

    def test_ceres_round_trip_persistence_pro_rata_and_standing_contracts(self) -> None:
        def _run_round_trip(reopen_mid_run: bool) -> dict:
            with tempfile.TemporaryDirectory() as tmp:
                db = os.path.join(tmp, "ceres_rt.db")
                world, tokens = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
                world.runtime.start()
                try:
                    cap_id = tokens["accounts"]["captain"]["account_id"]
                    wid = world.trade.account_wallet_id(cap_id)
                    start_bal = int(world.trade.wallets[wid]["balance_minor"])
                    start_ice_hi = world.trade.inventory[("ceres_high_depot", "water_ice_kg")].quantity_minor

                    # Outbound: ctr_ceres_water_01 (200 kg -> 2200 Cr)
                    acc1 = world.trade.accept_contract(
                        contract_id="ctr_ceres_water_01", ship_id="hesper_01", principal_id=cap_id, command_id="acc-rt-1"
                    )
                    self.assertTrue(acc1["ok"], acc1)
                    ld1 = world.trade.execute_trade(
                        ship_id="hesper_01", principal_id=cap_id, action="load_contract", contract_id="ctr_ceres_water_01", command_id="ld-rt-1"
                    )
                    self.assertTrue(ld1["ok"], ld1)
                    world.advance_by_seconds(15.0)

                    if reopen_mid_run:
                        world.close(clean_shutdown=True)
                        world = open_ceres_universe(db, require_recovery_if_unclean=False)
                        world.runtime.start()

                    _complete_transfer(world, "hesper_01")
                    _move_and_dock(world, "hesper_01", "ceres_high_depot")

                    dl1 = world.trade.execute_trade(
                        ship_id="hesper_01", principal_id=cap_id, action="deliver_contract", contract_id="ctr_ceres_water_01", command_id="dl-rt-1"
                    )
                    self.assertTrue(dl1["ok"], dl1)
                    world.advance_by_seconds(15.0)
                    if reopen_mid_run:
                        world.close(clean_shutdown=True)
                        world = open_ceres_universe(db, require_recovery_if_unclean=False)
                        world.runtime.start()
                    _complete_transfer(world, "hesper_01")

                    # Return load: ctr_ceres_rations_return_03 (120 kg -> 1400 Cr)
                    acc2 = world.trade.accept_contract(
                        contract_id="ctr_ceres_rations_return_03", ship_id="hesper_01", principal_id=cap_id, command_id="acc-rt-2"
                    )
                    self.assertTrue(acc2["ok"], acc2)
                    ld2 = world.trade.execute_trade(
                        ship_id="hesper_01", principal_id=cap_id, action="load_contract", contract_id="ctr_ceres_rations_return_03", command_id="ld-rt-2"
                    )
                    self.assertTrue(ld2["ok"], ld2)
                    _complete_transfer(world, "hesper_01")
                    _move_and_dock(world, "hesper_01", "ceres_low_depot")
                    dl2 = world.trade.execute_trade(
                        ship_id="hesper_01", principal_id=cap_id, action="deliver_contract", contract_id="ctr_ceres_rations_return_03", command_id="dl-rt-2"
                    )
                    self.assertTrue(dl2["ok"], dl2)
                    _complete_transfer(world, "hesper_01")

                    inv = world.trade.reconcile_ledger()
                    self.assertTrue(inv["ok"], inv)
                    end_bal = int(world.trade.wallets[wid]["balance_minor"])
                    receipts = [r for r in world.trade.custody_receipts.values() if r["ship_id"] == "hesper_01"]
                    return {
                        "delta_bal": end_bal - start_bal,
                        "ice_hi_gain": world.trade.inventory[("ceres_high_depot", "water_ice_kg")].quantity_minor - start_ice_hi,
                        "receipt_count": len(receipts),
                        "receipt_payouts": sorted(r["payout_minor"] for r in receipts),
                    }
                finally:
                    world.close(clean_shutdown=True)

        direct = _run_round_trip(reopen_mid_run=False)
        rejoined = _run_round_trip(reopen_mid_run=True)
        self.assertEqual(direct, rejoined)
        self.assertEqual(direct["delta_bal"], 220_000 + 140_000)
        self.assertEqual(direct["ice_hi_gain"], 450_000)
        self.assertEqual(direct["receipt_count"], 2)
        self.assertEqual(direct["receipt_payouts"], [140_000, 220_000])

        # Explicit PRO_RATA partial settlement + Standing Contract Series 3-run progression + RBAC
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "ceres_standing.db")
            world, tokens = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            world.runtime.start()
            try:
                cap_id = tokens["accounts"]["captain"]["account_id"]
                cap_tok = tokens["accounts"]["captain"]["token"]
                wid = world.trade.account_wallet_id(cap_id)

                # Create an OBSERVER account with read-only grant to hesper_01
                inv_obs = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs_acc = world.auth.redeem_invitation(inv_obs["invite_code"], account_id="acc_observer", display_name="Read-Only Observer")
                world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_observer", "OBSERVER")
                obs_tok = obs_acc["token"]

                # 1. Partial PRO_RATA contract delivery
                p_ctr = world.trade.create_dynamic_contract(
                    title="Pro-Rata Potable Water Run",
                    source_station_id="ceres_low_depot",
                    dest_station_id="ceres_high_depot",
                    commodity_id="potable_water_kg",
                    quantity_minor=100_000,
                    reward_minor=100_000,
                    deadline_ns=int(world.runtime.clock.sim_time_ns) + 14 * 86_400 * NS_PER_SECOND,
                    partial_policy="PRO_RATA",
                    epoch_ns=int(world.runtime.clock.sim_time_ns),
                )
                self.assertIsNotNone(p_ctr)
                assert p_ctr is not None
                bal_before = int(world.trade.wallets[wid]["balance_minor"])
                self.assertTrue(
                    world.trade.accept_contract(contract_id=p_ctr.contract_id, ship_id="hesper_01", principal_id=cap_id)["ok"]
                )
                # Load only 40 kg (40% of 100 kg)
                self.assertTrue(
                    world.trade.execute_trade(
                        ship_id="hesper_01", principal_id=cap_id, action="load_contract", contract_id=p_ctr.contract_id, amount_kg=40.0
                    )["ok"]
                )
                _complete_transfer(world, "hesper_01")
                _move_and_dock(world, "hesper_01", "ceres_high_depot")
                # Deliver with explicit settle_partial=True -> receives exact 40% payout (40_000 minor)
                self.assertTrue(
                    world.trade.execute_trade(
                        ship_id="hesper_01",
                        principal_id=cap_id,
                        action="deliver_contract",
                        contract_id=p_ctr.contract_id,
                        settle_partial=True,
                    )["ok"]
                )
                _complete_transfer(world, "hesper_01")
                self.assertEqual(p_ctr.status, "COMPLETED")
                self.assertEqual(int(world.trade.wallets[wid]["balance_minor"]) - bal_before, 40_000)
                rec = next(r for r in world.trade.custody_receipts.values() if r["contract_id"] == p_ctr.contract_id)
                self.assertEqual(rec["settlement_kind"], "PRO_RATA")
                self.assertEqual(rec["payout_minor"], 40_000)

                # 2. Standing Contract Series enrollment via HTTP v2 gateway (with OBSERVER 403 & idempotency)
                _move_and_dock(world, "hesper_01", "ceres_low_depot")

                async def _http_checks() -> str:
                    gw = _make_gateway(world)
                    host, port = await gw.start()
                    base = f"http://{host}:{port}"
                    try:
                        st_list, data_list = await asyncio.to_thread(
                            _http_json, base, "/api/v2/standing-contracts?ship_id=hesper_01", token=cap_tok
                        )
                        self.assertEqual(st_list, 200)
                        self.assertTrue(data_list["ok"])
                        series_ids = [s["series_id"] for s in data_list["standing_contracts"]]
                        self.assertIn("std_ceres_ice_shuttle", series_ids)

                        # OBSERVER forbidden (403)
                        st_obs, _ = await asyncio.to_thread(
                            _http_json,
                            base,
                            "/api/v2/standing-contracts/std_ceres_ice_shuttle/enroll",
                            method="POST",
                            token=obs_tok,
                            body={"ship_id": "hesper_01", "command_id": "obs-deny-1"},
                        )
                        self.assertEqual(st_obs, 403)

                        # Captain enroll + idempotent replay
                        st1, d1 = await asyncio.to_thread(
                            _http_json,
                            base,
                            "/api/v2/standing-contracts/std_ceres_ice_shuttle/enroll",
                            method="POST",
                            token=cap_tok,
                            body={"ship_id": "hesper_01", "command_id": "cap-enr-1"},
                        )
                        self.assertEqual(st1, 200, d1)
                        self.assertTrue(d1["ok"])
                        st2, d2 = await asyncio.to_thread(
                            _http_json,
                            base,
                            "/api/v2/standing-contracts/std_ceres_ice_shuttle/enroll",
                            method="POST",
                            token=cap_tok,
                            body={"ship_id": "hesper_01", "command_id": "cap-enr-1"},
                        )
                        self.assertEqual(st2, 200)
                        self.assertTrue(d2.get("replayed"))
                        self.assertEqual(d1["contract"]["contract_id"], d2["contract"]["contract_id"])
                        return str(d1["contract"]["contract_id"])
                    finally:
                        await gw.close()

                run1_cid = asyncio.run(_http_checks())
                series = world.trade.standing_series["std_ceres_ice_shuttle"]
                rewards_seen = []
                cur_cid = run1_cid
                for run_idx in (1, 2, 3):
                    ctr = world.trade.contracts[cur_cid]
                    self.assertEqual(ctr.contract_type, "STANDING")
                    self.assertEqual(ctr.standing_run_index, run_idx)
                    rewards_seen.append(ctr.reward_minor)
                    if ctr.status == "OFFERED":
                        self.assertTrue(
                            world.trade.accept_contract(contract_id=cur_cid, ship_id="hesper_01", principal_id=cap_id)["ok"]
                        )
                    _move_and_dock(world, "hesper_01", ctr.source_station_id)
                    self.assertTrue(
                        world.trade.execute_trade(
                            ship_id="hesper_01", principal_id=cap_id, action="load_contract", contract_id=cur_cid
                        )["ok"]
                    )
                    _complete_transfer(world, "hesper_01")
                    _move_and_dock(world, "hesper_01", ctr.dest_station_id)
                    self.assertTrue(
                        world.trade.execute_trade(
                            ship_id="hesper_01", principal_id=cap_id, action="deliver_contract", contract_id=cur_cid
                        )["ok"]
                    )
                    _complete_transfer(world, "hesper_01")
                    self.assertEqual(ctr.status, "COMPLETED")
                    self.assertEqual(series.completed_runs, run_idx)
                    if run_idx < 3:
                        self.assertIsNotNone(series.active_contract_id)
                        cur_cid = str(series.active_contract_id)
                self.assertEqual(series.status, "COMPLETED")
                # Streak bonus increases payout each consecutive run (+5% per run)
                self.assertLess(rewards_seen[0], rewards_seen[1])
                self.assertLess(rewards_seen[1], rewards_seen[2])
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

    def test_saturn_supply_chain_return_load_unblocks_recipe_and_late_delivery_impacts_consumer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "saturn_chain.db")
            world, tokens = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=0)
            world.runtime.start()
            try:
                world.logistics.enable_economy(True)
                cap_id = tokens["accounts"]["captain"]["account_id"]

                # 1. Verify Enceladus potable refining is initially blocked on filtration_spares_kg == 0
                self.assertEqual(world.trade.inventory[("enceladus_plume_harvest", "filtration_spares_kg")].quantity_minor, 0)
                pot_before = world.trade.inventory[("enceladus_plume_harvest", "potable_water_kg")].quantity_minor
                world.advance_by_seconds(12 * 3_600.0)
                enc_rcp = world.logistics.recipe_states[("enceladus_plume_harvest", "enceladus_potable_refine")]
                self.assertGreater(enc_rcp.runs_blocked_input, 0)
                self.assertEqual(enc_rcp.runs_completed, 0)
                # Titan->Enceladus return load contract exists and is surfaced on Enceladus->Titan contract card
                titan_ice_card = world.trade.build_contract_card(world.trade.contracts["ctr_saturn_titan_ice_01"], ship_id="hesper_01")
                ret_ids = [r["contract_id"] for r in titan_ice_card["return_loads"]]
                self.assertIn("ctr_saturn_enceladus_filters_return_02", ret_ids)

                # 2. Player delivers Titan->Enceladus filtration_spares_kg return load -> unblocks enceladus_potable_refine!
                _move_and_dock(world, "hesper_01", "titan_industrial_hub")
                self.assertTrue(
                    world.trade.accept_contract(
                        contract_id="ctr_saturn_enceladus_filters_return_02", ship_id="hesper_01", principal_id=cap_id
                    )["ok"]
                )
                self.assertTrue(
                    world.trade.execute_trade(
                        ship_id="hesper_01",
                        principal_id=cap_id,
                        action="load_contract",
                        contract_id="ctr_saturn_enceladus_filters_return_02",
                    )["ok"]
                )
                _complete_transfer(world, "hesper_01")
                _move_and_dock(world, "hesper_01", "enceladus_plume_harvest")
                self.assertTrue(
                    world.trade.execute_trade(
                        ship_id="hesper_01",
                        principal_id=cap_id,
                        action="deliver_contract",
                        contract_id="ctr_saturn_enceladus_filters_return_02",
                    )["ok"]
                )
                _complete_transfer(world, "hesper_01")

                world.advance_by_seconds(12 * 3_600.0)
                self.assertGreater(enc_rcp.runs_completed, 0, "Delivering filtration spares must unblock Enceladus potable water refining")
                self.assertGreater(
                    world.trade.inventory[("enceladus_plume_harvest", "potable_water_kg")].quantity_minor,
                    pot_before,
                )

                # 3. Late delivery consumer impact at Rhea Research Ring: empty volatiles_kg blocks rhea_life_support_synth
                world.trade.set_station_stock_minor("rhea_research_ring", "volatiles_kg", 0)
                world.advance_by_seconds(12 * 3_600.0)
                rhea_rcp = world.logistics.recipe_states[("rhea_research_ring", "rhea_life_support_synth")]
                self.assertGreater(rhea_rcp.runs_blocked_input, 0)
                rhea_price_blocked = world.trade.explain_station_price("rhea_research_ring", "volatiles_kg")
                self.assertTrue(any("blocked" in d.lower() or "empty" in d.lower() for d in rhea_price_blocked["price_drivers"]))

                # Deliver Titan -> Rhea volatiles contract -> unblocks rhea_life_support_synth & cools scarcity premium
                _move_and_dock(world, "hesper_01", "titan_industrial_hub")
                self.assertTrue(
                    world.trade.accept_contract(
                        contract_id="ctr_saturn_titan_rhea_supply_03", ship_id="hesper_01", principal_id=cap_id
                    )["ok"]
                )
                self.assertTrue(
                    world.trade.execute_trade(
                        ship_id="hesper_01",
                        principal_id=cap_id,
                        action="load_contract",
                        contract_id="ctr_saturn_titan_rhea_supply_03",
                    )["ok"]
                )
                _complete_transfer(world, "hesper_01")
                _move_and_dock(world, "hesper_01", "rhea_research_ring")
                self.assertTrue(
                    world.trade.execute_trade(
                        ship_id="hesper_01",
                        principal_id=cap_id,
                        action="deliver_contract",
                        contract_id="ctr_saturn_titan_rhea_supply_03",
                    )["ok"]
                )
                _complete_transfer(world, "hesper_01")
                rhea_price_after = world.trade.explain_station_price("rhea_research_ring", "volatiles_kg")
                self.assertLess(rhea_price_after["buy_price_minor"], rhea_price_blocked["buy_price_minor"])
                runs_before = rhea_rcp.runs_completed
                world.advance_by_seconds(12 * 3_600.0)
                self.assertGreater(rhea_rcp.runs_completed, runs_before)
                self.assertEqual(world.trade.phantom_replenishments, 0)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

    def test_28_day_multi_week_sol_economy_stability_and_regional_comparative_advantage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "sol_28d.db")
            world, _ = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=48)
            world.runtime.start()
            try:
                # Regional comparative advantage: Earth LEO Gateway sources water_ice_kg nearby (not Saturn/Pluto)
                sup = world.logistics._find_supplier_for("earth_leo_gateway", "water_ice_kg", min_qty_minor=50_000)
                self.assertIsNotNone(sup)
                sup_reg = world.logistics._station_region(str(sup))
                self.assertIn(sup_reg, ("earth_moon", "mars", "belt"), f"Expected inner-Sol comparative supplier, got {sup} ({sup_reg})")

                # Run 28 simulated days in 12h deterministic steps (56 steps)
                for _ in range(56):
                    world.advance_by_seconds(12 * 3_600.0)

                summary = world.logistics.public_summary()
                self.assertTrue(summary["ok"])
                self.assertEqual(world.trade.phantom_replenishments, 0)
                self.assertTrue(summary["refuelling_chains_ok"], f"Stranded region detected: {summary['regions']}")
                self.assertGreater(summary["trips_completed"], 10)
                self.assertGreater(summary["recipes_completed"], 20)

                # Zero runaway prices & zero free-money loops across every station & commodity
                for sid, st in world.catalogue.stations.items():
                    if not st.public_visible:
                        continue
                    for cid, spec in COMMODITY_SPECS.items():
                        p = world.trade.explain_station_price(sid, cid)
                        self.assertGreaterEqual(p["buy_price_minor"], spec.min_price_minor)
                        self.assertLessEqual(p["buy_price_minor"], spec.max_price_minor)
                        self.assertLess(p["sell_price_minor"], p["buy_price_minor"])
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

    def test_live_chrome_ls02_universe_economy_and_career_ui_cdp(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome_bin, "Headless Chrome/Chromium binary is required for LS-02 Web E2E checks")
        from tools.tactical_browser_smoke import chrome as cdp_chrome

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_p = Path(tmp)
                world, tokens = create_ceres_universe(tmp_p / "ls02_web.db", catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
                world.runtime.start()
                gw = _make_gateway(world)
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                cap_tok = tokens["accounts"]["captain"]["token"]
                adm_tok = tokens["accounts"]["admin"]["token"]
                try:
                    async with cdp_chrome(chrome_bin, tmp_p, "ls02-web") as br:
                        await br.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                        await br.navigate(
                            f"{base}/universe#token={cap_tok}&admin_token={adm_tok}&ship=hesper_01&palette=HIGH_CONTRAST&scale=1"
                        )
                        await br.wait(
                            "(() => document.querySelectorAll('#puContractCard .contract-card-row').length === 6 && "
                            "document.getElementById('puSelectReturnBtn') !== null && "
                            "document.getElementById('puStandingSelect')?.options?.length >= 1)()",
                            "LS-02 contract card, return-load button & standing series loaded",
                            timeout=12,
                        )

                        # 1. Verify contract type badge, grade/tier, expandable pay breakdown & 1-click SELECT RETURN
                        card_check = await br.evaluate(
                            """(() => {
                              const det = document.getElementById('puContractPayDetails');
                              const wasClosed = det ? !det.open : false;
                              if (det) det.open = true;
                              return {
                                wasClosed,
                                badge: document.querySelector('#puContractCard .contract-type-badge')?.textContent || '',
                                cardText: document.getElementById('puContractCard')?.innerText || '',
                                payDetail: det?.innerText || '',
                              };
                            })()"""
                        )
                        self.assertTrue(card_check["wasClosed"], "Why-this-pay disclosure should default closed")
                        self.assertIn("SHORTAGE RUN", card_check["badge"])
                        self.assertIn("PRECISION", card_check["cardText"])
                        self.assertIn("Cargo provided by the issuer", card_check["cardText"])
                        self.assertIn("Estimate excludes wages and upkeep", card_check["cardText"])
                        self.assertIn("Handling", card_check["payDetail"])
                        self.assertIn("Loaded burn", card_check["payDetail"])

                        # Click SELECT RETURN and confirm selection switches to return-load contract
                        await br.evaluate("document.getElementById('puSelectReturnBtn').click()")
                        await br.wait(
                            "(() => document.getElementById('puContractSelect')?.value === 'ctr_ceres_rations_return_03' && "
                            "document.getElementById('puContractCard')?.innerText?.includes('RETURN LOAD'))()",
                            "1-click SELECT RETURN switched to return-load contract",
                            timeout=6,
                        )

                        # 2. Enroll in Standing Contract Series and verify STANDING RUN 1/3 appears
                        await br.evaluate("document.getElementById('puStandingEnrollBtn').click()")
                        await br.wait(
                            "(() => (document.getElementById('puContractCard')?.innerText || '').includes('STANDING RUN 1/'))()",
                            "Standing Contract enrolled and Run 1/N selected",
                            timeout=10,
                        )

                        # 3. Expand Station Market Grades, Price Drivers & Speculation Risk table
                        mkt_check = await br.evaluate(
                            """(() => {
                              const md = document.getElementById('puMarketDetails');
                              const wasClosed = md ? !md.open : false;
                              if (md) md.open = true;
                              return {
                                wasClosed,
                                modeNote: document.getElementById('puTradeModeNote')?.innerText || '',
                                drivers: document.getElementById('puMarketDrivers')?.innerText || '',
                                rowCount: document.querySelectorAll('#puMarketTbody tr').length,
                                hasPotable: (document.getElementById('puMarketTbody')?.innerText || '').includes('Potable Life-Support Water'),
                              };
                            })()"""
                        )
                        self.assertTrue(mkt_check["wasClosed"], "Market detail table should default closed")
                        self.assertIn("MERCHANT SPECULATION (YOUR CAPITAL)", mkt_check["modeNote"])
                        self.assertIn("Why rate changed", mkt_check["drivers"])
                        self.assertEqual(mkt_check["rowCount"], len(COMMODITY_SPECS))
                        self.assertTrue(mkt_check["hasPotable"])

                        # 4. Verify 0 overflow & >= 34px buttons across Desktop 1440x960 and Phone 390x844 @ 145% with details open
                        await br.evaluate(
                            """(() => {
                              const sel = document.getElementById('puTextScaleSelect');
                              sel.value = '1.45';
                              sel.dispatchEvent(new Event('change', {bubbles: true}));
                            })()"""
                        )
                        for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                            await br.call("Emulation.setDeviceMetricsOverride", width=vw, height=vh, deviceScaleFactor=2 if mob else 1, mobile=mob)
                            await asyncio.sleep(0.15)
                            fit = await br.evaluate(
                                """(() => ({
                                  docOverflow: document.documentElement.scrollWidth - window.innerWidth,
                                  badBtns: [...document.querySelectorAll('button, select')].filter((el) => {
                                    if (!el.getClientRects().length) return false;
                                    const r = el.getBoundingClientRect();
                                    return r.right > window.innerWidth + 3 || r.height < 34;
                                  }).map((el) => el.id || el.textContent.trim().slice(0, 20)),
                                }))()"""
                            )
                            self.assertLessEqual(fit["docOverflow"], 2, f"LS-02 /universe overflow at {vw}x{vh}@145%: {fit}")
                            self.assertEqual(fit["badBtns"], [], f"LS-02 /universe cut-off/undersized controls at {vw}x{vh}@145%: {fit}")

                        self.assertEqual(br.errors, [], f"Browser console/page errors: {br.errors}")
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
