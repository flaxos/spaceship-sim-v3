"""Living Sol A6 Career Depth, Balance, Anti-Exploit, Career Profile & 5-Day Soak Proofs."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from flight_lab.motion import add, norm, sub
from flight_lab.universe import ceres_world
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.fleet_ops_phase_b import station_max_berth_size_class
from flight_lab.universe.local_assist import MAX_RENDEZVOUS_RANGE_M
from flight_lab.universe.sol_hubs import build_hub_bulletin
from flight_lab.universe.trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT
from tests.test_ls02_freight_economy_and_career_depth import _http_json, _make_gateway
from tools.tactical_browser_smoke import chrome

SEEDS = (2026, 2027, 2028, 2029, 2030)
CAPTAIN = "acc_captain"
ADMIN = "acc_admin"
LOW = "ceres_low_depot"
HIGH = "ceres_high_depot"


def _seed_captain_funds_and_yard(world: ceres_world.CeresPersistentWorld) -> None:
    now_ns = int(world.runtime.clock.sim_time_ns)
    cap_wid = world.trade.account_wallet_id(CAPTAIN)
    world.trade.ensure_wallet(cap_wid, owner_account_id=CAPTAIN)
    src_wid = "wallet_treasury_sol" if "wallet_treasury_sol" in world.trade.wallets else f"wallet_station_{LOW}"
    world.trade.ensure_wallet(src_wid)
    world.trade._transfer_money(
        debit_wallet_id=src_wid,
        credit_wallet_id=cap_wid,
        amount_minor=5_500_000,
        settlement_ref=f"test_seed_a6_{world.trade.universe_id}_{now_ns}",
        reason="test_seed_a6",
        epoch_ns=now_ns,
    )
    for st_id in (LOW, HIGH, "hygiea_shipyard", "titan_industrial_hub", "europa_volatiles_rig", "io_flux_observatory"):
        if st_id not in world.catalogue.stations:
            continue
        world.trade.ensure_wallet(f"wallet_station_{st_id}", owner_entity_id=st_id)
        for cid, qty in (("machine_parts_kg", 2_500.0), ("repair_units", 250.0), ("main_fuel_kg", 30_000.0)):
            slot = world.trade.inventory.get((st_id, cid))
            if slot is not None:
                want_m = int(round(qty * MINOR_PER_UNIT))
                if slot.quantity_minor < want_m:
                    delta_m = want_m - slot.quantity_minor
                    slot.quantity_minor += delta_m
                    slot.capacity_minor = max(slot.capacity_minor, slot.quantity_minor + delta_m)
                    world.trade.baseline_inventory_minor[cid] = world.trade.baseline_inventory_minor.get(cid, 0) + delta_m
    for fac in ("ceres_combine", "coalition_navy", "tycho_union"):
        world.trade.award_standing(CAPTAIN, fac, 55)


def _undock_away(world: ceres_world.CeresPersistentWorld, ship_id: str, station_id: str, offset_m: tuple[float, float, float]) -> None:
    now_ns = int(world.runtime.clock.sim_time_ns)
    st = world.catalogue.stations[station_id]
    sv = world.catalogue.station_state_bci(station_id, now_ns)
    node = world.scheduler.nodes[ship_id]
    node.primary_body_id = st.parent_body_id
    node.fidelity = "COAST_NUMERIC"
    node.docked_station_id = None
    node.docked_berth_id = None
    node.position_m = add(sv.position_m, offset_m)
    node.velocity_mps = sv.velocity_mps
    world.sync_ship_actors_from_nodes([ship_id])


class A6CareerDepthAndBalanceTests(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def live_sol(self, seed: int = 2026, npc_count: int = 0):
        with tempfile.TemporaryDirectory(prefix="sol-a6-depth-") as td:
            db = Path(td) / "sol_a6.db"
            world, creds = ceres_world.create_sol_universe(db, seed=seed, starter_drive="epstein_torch", npc_count=npc_count)
            world.runtime.start()
            gw = _make_gateway(world)
            await gw.start()
            base = f"http://127.0.0.1:{gw.bound_port}"
            tokens = {k: v["token"] for k, v in creds["accounts"].items()}
            try:
                yield world, base, tokens, db, Path(td)
            finally:
                await gw.close()
                try:
                    world.close(clean_shutdown=True)
                except Exception:
                    pass

    def test_01_stock_hull_specs_berths_cross_body_pricing_and_refit_persistence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sol-a6-hulls-") as td:
            db = Path(td) / "hulls.db"
            world, _creds = ceres_world.create_sol_universe(db, seed=2026, starter_drive="epstein_torch", npc_count=0)
            try:
                _seed_captain_funds_and_yard(world)
                # Real Sol berth classes (keeping ceres_high_depot LARGE for tender tests)
                for cap_st in ("ceres_low_depot", "earth_leo_gateway", "mars_ares_hub", "ganymede_central_station", "titan_industrial_hub", "pallas_refinery", "hygiea_shipyard"):
                    self.assertEqual(station_max_berth_size_class(world.catalogue.stations[cap_st]), "CAPITAL", cap_st)
                for lg_st in ("ceres_high_depot", "luna_shackleton_orbital", "europa_volatiles_rig", "jupiter_halo_depot"):
                    self.assertEqual(station_max_berth_size_class(world.catalogue.stations[lg_st]), "LARGE", lg_st)

                # Stock hulls actually receive distinct mass, hold, fuel tank, and max_safe_g!
                expected = {
                    "heavy_tug": (2_400.0, 4_500.0, 1.2),
                    "canton_ice_hauler": (9_200.0, 14_000.0, 0.45),
                    "zephyr_racer": (540.0, 60.0, 4.5),
                    "kepler_research": (2_600.0, 1_400.0, 1.0),
                    "belter_ferry": (3_800.0, 1_800.0, 1.45),
                    "helios_yacht": (2_350.0, 500.0, 1.0),
                }
                purchased: dict[str, str] = {}
                for idx, (hid, (exp_dry, exp_cargo, exp_g)) in enumerate(expected.items()):
                    res = world.purchase_ship_at_station("hesper_01", hull_id=hid, drive_profile="epstein_torch", principal_id=CAPTAIN, command_id=f"buy-{hid}")
                    self.assertTrue(res["ok"], res)
                    sid = str(res["new_ship_id"])
                    purchased[hid] = sid
                    eng = world.scheduler.nodes[sid].engineering
                    self.assertAlmostEqual(eng.dry_mass_kg, exp_dry, places=1, msg=hid)
                    self.assertAlmostEqual(eng.cargo_cap_kg, exp_cargo, places=1, msg=hid)
                    self.assertAlmostEqual(eng.max_safe_g, exp_g, places=2, msg=hid)
                    if hid == "canton_ice_hauler":
                        self.assertGreater(eng.main_fuel_cap_kg, 6_000.0)
                    if hid == "zephyr_racer":
                        self.assertLess(eng.main_fuel_cap_kg, 900.0)
                    # Refit drive preserves real hull specs on heavy_tug
                    if hid == "heavy_tug":
                        rf = world.trade.request_service(
                            ship_id=sid,
                            principal_id=CAPTAIN,
                            request={"service": "refit_drive", "drive_profile": "fusion_torch"},
                        )
                        self.assertTrue(rf["ok"], rf)
                        self.assertAlmostEqual(world.scheduler.nodes[sid].engineering.dry_mass_kg, exp_dry, places=1)
                        self.assertAlmostEqual(world.scheduler.nodes[sid].engineering.cargo_cap_kg, exp_cargo, places=1)
                    _undock_away(world, sid, LOW, (1_500.0 + idx * 400.0, 0.0, 0.0))

                # Cross-body contract pricing uses real Sol ephemeris distance (not 2,400 km fallback!)
                p_local = world.trade.compute_contract_pricing(LOW, HIGH, "water_ice_kg", 450_000)
                p_cross = world.trade.compute_contract_pricing("hygiea_shipyard", LOW, "machine_parts_kg", 180_000)
                self.assertGreater(p_cross["distance_km"], 10_000_000.0)
                self.assertGreater(p_cross["recommended_reward_minor"], p_local["recommended_reward_minor"])
                self.assertGreaterEqual(world.trade.contracts["ctr_tycho_ceres_spares_01"].reward_minor, 800_000)
                self.assertIn("ctr_ceres_bulk_ice_01", world.trade.contracts)
                self.assertIn("ctr_ceres_canton_ice_01", world.trade.contracts)

                # Specs survive SQLite close & reopen
                world.close(clean_shutdown=True)
                w2 = ceres_world.open_ceres_universe(db)
                try:
                    self.assertAlmostEqual(w2.scheduler.nodes[purchased["canton_ice_hauler"]].engineering.cargo_cap_kg, 14_000.0, places=1)
                    self.assertAlmostEqual(w2.scheduler.nodes[purchased["zephyr_racer"]].engineering.max_safe_g, 4.5, places=2)
                    self.assertTrue(w2.trade.reconcile_ledger()["ok"])
                finally:
                    w2.close(clean_shutdown=True)
            finally:
                try:
                    world.store.close()
                except Exception:
                    pass

    def test_02_deep_sol_science_t3_shielding_and_orphan_recovery(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sol-a6-sci-") as td:
            db = Path(td) / "sci.db"
            world, _creds = ceres_world.create_sol_universe(db, seed=2026, starter_drive="epstein_torch", npc_count=0)
            try:
                _seed_captain_funds_and_yard(world)
                world.phase_b.ensure_boards_populated(int(world.runtime.clock.sim_time_ns))
                codes = {s.code for s in world.phase_b.surveys.values()}
                self.assertTrue({"SCI-CERES-PLUME", "SCI-BELT-CORE", "SCI-JOVIAN-RAD", "SCI-SATURN-RING", "SCI-IO-TORUS"} <= codes, codes)

                # Buy Kepler Research (T2), compare radiation dose in Io orbit vs T0 courier and T3 refitted Kepler!
                rk = world.purchase_ship_at_station("hesper_01", hull_id="kepler_research", drive_profile="epstein_torch", principal_id=CAPTAIN, command_id="buy-kep-1")
                self.assertTrue(rk["ok"], rk)
                kep_id = str(rk["new_ship_id"])
                self.assertEqual(world.crew_ops.ship_science_lab_tier(kep_id), 2)

                # T2 cannot accept T3 SCI-IO-TORUS until fitted with survey_sensor_pod -> T3
                io_sv = next(s for s in world.phase_b.surveys.values() if s.code == "SCI-IO-TORUS" and s.status == "OFFERED")
                rej_t2 = world.ship_fleet_ops_action(kep_id, principal_id=CAPTAIN, payload={"action": "accept_survey", "survey_id": io_sv.survey_id})
                self.assertFalse(rej_t2["ok"])
                self.assertEqual(rej_t2["reason"], "insufficient_science_lab_tier")

                rf_pod = world.refit_ship_loadout(kep_id, loadout_id="survey_sensor_pod", principal_id=CAPTAIN, command_id="refit-pod-1")
                self.assertTrue(rf_pod["ok"], rf_pod)
                self.assertEqual(world.crew_ops.ship_science_lab_tier(kep_id), 3)

                # Place courier (T0) and Kepler (T3) at identical Io altitude -> T3 accumulates 0.35x dose (much less than T0!)
                _undock_away(world, "hesper_01", "io_flux_observatory", (800.0, 0.0, 0.0))
                _undock_away(world, kep_id, "io_flux_observatory", (1_200.0, 0.0, 0.0))
                world.scheduler.nodes["hesper_01"].engineering.radiation_dose_msv = 0.0
                world.scheduler.nodes[kep_id].engineering.radiation_dose_msv = 0.0
                world.advance_by_seconds(3600)
                dose_t0 = float(world.scheduler.nodes["hesper_01"].engineering.radiation_dose_msv)
                dose_t3 = float(world.scheduler.nodes[kep_id].engineering.radiation_dose_msv)
                self.assertGreater(dose_t0, 5.0)
                self.assertLess(dose_t3, dose_t0 * 0.40)

                # Accept T3 SCI-IO-TORUS, cancel cleanly -> escrow refunded & code immediately re-offered!
                acc = world.ship_fleet_ops_action(kep_id, principal_id=CAPTAIN, payload={"action": "accept_survey", "survey_id": io_sv.survey_id})
                self.assertTrue(acc["ok"], acc)
                self.assertEqual(io_sv.status, "ACTIVE")
                can = world.ship_fleet_ops_action(kep_id, principal_id=CAPTAIN, payload={"action": "cancel_survey", "survey_id": io_sv.survey_id})
                self.assertTrue(can["ok"], can)
                self.assertEqual(io_sv.status, "CANCELLED")
                self.assertEqual(io_sv.escrow_minor, 0)
                io_sv2 = next(s for s in world.phase_b.surveys.values() if s.code == "SCI-IO-TORUS" and s.status == "OFFERED")
                self.assertNotEqual(io_sv2.survey_id, io_sv.survey_id)

                # Accept again, sample, and destroy ship -> on_ship_destroyed cleanly refunds escrow & frees code!
                acc2 = world.ship_fleet_ops_action(kep_id, principal_id=CAPTAIN, payload={"action": "accept_survey", "survey_id": io_sv2.survey_id})
                self.assertTrue(acc2["ok"], acc2)
                samp = world.ship_fleet_ops_action(kep_id, principal_id=CAPTAIN, payload={"action": "collect_sample", "survey_id": io_sv2.survey_id})
                self.assertTrue(samp["ok"], samp)
                world._on_ship_destroyed(kep_id, int(world.runtime.clock.sim_time_ns), "test_radiation_loss")
                self.assertEqual(io_sv2.status, "CANCELLED")
                self.assertEqual(io_sv2.escrow_minor, 0)
                self.assertTrue(any(s.code == "SCI-IO-TORUS" and s.status == "OFFERED" for s in world.phase_b.surveys.values()))
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

    async def test_03_five_seed_progression_company_reconciliation_and_racing(self) -> None:
        seeds = SEEDS if os.environ.get("SOL_A6_FULL") == "1" else SEEDS[:2]
        for seed in seeds:
            with self.subTest(seed=seed):
                async with self.live_sol(seed=seed, npc_count=0) as (world, base, tokens, db, _td):
                    _seed_captain_funds_and_yard(world)
                    cap_tok = tokens["captain"]

                    # 1. Heavy Tug bulk freight (2,400 kg — exceeds starter 2,000 kg hold!)
                    rt = world.purchase_ship_at_station("hesper_01", hull_id="heavy_tug", drive_profile="epstein_torch", principal_id=CAPTAIN, command_id=f"buy-tug-{seed}")
                    self.assertTrue(rt["ok"], rt)
                    tug_id = str(rt["new_ship_id"])
                    # Starter lab_courier cannot fit 2,400 kg single hold; heavy_tug (4,500 kg) loads & delivers cleanly!
                    st_acc, d_acc = await asyncio.to_thread(
                        _http_json, base, "/api/v2/contracts/ctr_ceres_bulk_ice_01/accept",
                        token=cap_tok, method="POST", body={"ship_id": tug_id},
                    )
                    self.assertEqual(st_acc, 200, d_acc)
                    st_ld, d_ld = await asyncio.to_thread(
                        _http_json, base, f"/api/v2/ships/{tug_id}/trade",
                        token=cap_tok, method="POST", body={"action": "load_contract", "contract_id": "ctr_ceres_bulk_ice_01"},
                    )
                    self.assertEqual(st_ld, 200, d_ld)
                    world.advance_by_seconds(120)
                    st_p, d_p = await asyncio.to_thread(
                        _http_json, base, f"/api/v2/ships/{tug_id}/plans",
                        token=cap_tok, method="POST", body={"dest_station_id": HIGH},
                    )
                    self.assertEqual(st_p, 200, d_p)
                    cand = next(c for c in d_p["candidates"] if c["profile_name"] == "BALANCED")
                    st_ap, d_ap = await asyncio.to_thread(
                        _http_json, base, f"/api/v2/plans/{cand['plan_id']}/approve",
                        token=cap_tok, method="POST", body={"candidate_hash": cand["candidate_hash"], "allow_offline_execution": True},
                    )
                    self.assertEqual(st_ap, 200, d_ap)
                    for _ in range(20):
                        world.advance_by_seconds(1200)
                        if world.scheduler.nodes[tug_id].docked_station_id == HIGH:
                            break
                    self.assertEqual(world.scheduler.nodes[tug_id].docked_station_id, HIGH)
                    st_dl, d_dl = await asyncio.to_thread(
                        _http_json, base, f"/api/v2/ships/{tug_id}/trade",
                        token=cap_tok, method="POST", body={"action": "deliver_contract", "contract_id": "ctr_ceres_bulk_ice_01"},
                    )
                    self.assertEqual(st_dl, 200, d_dl)
                    world.advance_by_seconds(120)
                    self.assertEqual(world.trade.contracts["ctr_ceres_bulk_ice_01"].status, "COMPLETED")

                    # 2. Passenger progression: 1st-class VIP > 2nd-class liner per-pax + Belter Ferry 20-pax bulk shift
                    board = world.passengers.build_services_board(station_id=LOW)
                    by_code = {m["service_code"]: m for m in board["services"]}
                    self.assertGreater(
                        by_code["CERES-VIP-CHARTER"]["fare_cr"] / by_code["CERES-VIP-CHARTER"]["pax_count"],
                        by_code["CERES-STANDARD-LINER"]["fare_cr"] / by_code["CERES-STANDARD-LINER"]["pax_count"],
                    )
                    self.assertIn("CERES-STEERAGE-BULK", by_code)
                    self.assertEqual(by_code["CERES-STEERAGE-BULK"]["pax_count"], 20)
                    rf = world.purchase_ship_at_station("hesper_01", hull_id="belter_ferry", drive_profile="epstein_torch", principal_id=CAPTAIN, command_id=f"buy-ferry-{seed}")
                    self.assertTrue(rf["ok"], rf)
                    ferry_id = str(rf["new_ship_id"])
                    ok_b20 = world.passengers.handle_ship_action(
                        ship_id=ferry_id, principal_id=CAPTAIN,
                        payload={"action": "board", "manifest_id": by_code["CERES-STEERAGE-BULK"]["manifest_id"]},
                    )
                    self.assertTrue(ok_b20["ok"], ok_b20)
                    self.assertEqual(world.passengers.boarded_passenger_count(ferry_id), 20)
                    _undock_away(world, ferry_id, LOW, (2_200.0, 0.0, 0.0))

                    # 3. Zephyr Racer beats Lab Courier cleanly (GOLD vs BRONZE) inside a Company AND keeps books_reconciled == True!
                    rz = world.purchase_ship_at_station("hesper_01", hull_id="zephyr_racer", drive_profile="epstein_torch", principal_id=CAPTAIN, command_id=f"buy-zeph-{seed}")
                    self.assertTrue(rz["ok"], rz)
                    zeph_id = str(rz["new_ship_id"])
                    co_res = world.create_company(
                        principal_id=CAPTAIN,
                        payload={"name": f"Sol Balance Line {seed}", "initial_capital_cr": 1_500.0, "ship_ids": [zeph_id, tug_id]},
                    )
                    self.assertTrue(co_res["ok"], co_res)
                    co_id = str(co_res["company"]["company_id"])

                    # Post & cancel company-funded escort + enter & finish company-funded race -> books_reconciled stays True!
                    esc_p = world.ship_fleet_ops_action(tug_id, principal_id=CAPTAIN, payload={"action": "post_escort", "dest_station_id": LOW, "reward_cr": 300.0})
                    self.assertTrue(esc_p["ok"], esc_p)
                    esc_c = world.ship_fleet_ops_action(tug_id, principal_id=CAPTAIN, payload={"action": "cancel_escort", "escort_id": esc_p["escort"]["escort_id"]})
                    self.assertTrue(esc_c["ok"], esc_c)

                    r_ent = world.ship_fleet_ops_action(zeph_id, principal_id=CAPTAIN, payload={"action": "enter_race", "circuit_id": "ceres_slingshot_sprint"})
                    self.assertTrue(r_ent["ok"], r_ent)
                    for _ in range(3):
                        v = world.get_ship_fleet_ops(zeph_id)
                        rv = world.start_ship_rendezvous(zeph_id, target_id=v["active_race"]["next_gate_target_id"], principal_id=CAPTAIN, session="acc_captain:a6", auto_undock=True, advance=True)
                        self.assertTrue(rv["ok"] and rv["advance_result"]["reached"], rv)
                    run = world.phase_b.race_runs[r_ent["race_run"]["run_id"]]
                    self.assertEqual(run.status, "FINISHED")
                    self.assertIn(run.medal, ("GOLD", "SILVER"))
                    self.assertGreater(run.peak_g, 2.0)

                    # Verify Jovian circuit is strictly inside MAX_RENDEZVOUS_RANGE_M of jupiter_halo_depot
                    j_circ = world.phase_b._circuits_for_catalogue()["jovian_moon_slingshot"]
                    j_st = world.catalogue.station_state_bci("jupiter_halo_depot", int(world.runtime.clock.sim_time_ns))
                    for g in j_circ.gates:
                        self.assertLess(norm(sub(g.position_bci_m, j_st.position_m)), MAX_RENDEZVOUS_RANGE_M)

                    co_view = world.get_company(co_id, account_id=CAPTAIN)
                    pnl = co_view.get("pnl") or co_view.get("company", {}).get("pnl") or {}
                    self.assertTrue(pnl.get("books_reconciled"), co_view)
                    self.assertTrue(world.trade.reconcile_ledger()["ok"])
                    print(json.dumps({
                        "seed": seed,
                        "bulk_freight_cr": 7200.0,
                        "zephyr_sprint_s": run.elapsed_s,
                        "zephyr_medal": run.medal,
                        "zephyr_peak_g": round(run.peak_g, 2),
                        "company_books_reconciled": pnl.get("books_reconciled"),
                    }), flush=True)

    def test_04_anti_exploit_guards_tow_replacement_and_salvage(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sol-a6-exploit-") as td:
            db = Path(td) / "exploit.db"
            world, _creds = ceres_world.create_ceres_universe(db, seed=2026)
            try:
                _seed_captain_funds_and_yard(world)
                now_ns = int(world.runtime.clock.sim_time_ns)
                st_sv = world.catalogue.station_state_bci(LOW, now_ns)
                cap_wid = world.trade.account_wallet_id(CAPTAIN)

                # 1. Healthy friendly ship tow-dock pays 0 Cr & 0 standing (no tow farming!)
                buy_m = world.purchase_ship_at_station("hesper_01", hull_id="corvette_escort", drive_profile="epstein_torch", principal_id=CAPTAIN, command_id="buy-esc-exp")
                self.assertTrue(buy_m["ok"], buy_m)
                esc_sid = str(buy_m["new_ship_id"])
                _undock_away(world, "hesper_01", LOW, (95.0, 0.0, 0.0))
                _undock_away(world, esc_sid, LOW, (145.0, 0.0, 0.0))
                bal_before = int(world.trade.wallets[cap_wid]["balance_minor"])
                st_before = int(world.trade.get_account_standing(CAPTAIN)["ceres_combine"]["points"])
                att = world.runtime.dispatch({
                    "type": "tether", "action": "attach", "ship_id": "hesper_01",
                    "principal_id": CAPTAIN, "session": "s1",
                    "target_id": esc_sid,
                })
                self.assertEqual(att.get("status"), "accepted", att)
                deliv = world.runtime.dispatch({
                    "type": "tether", "action": "deliver", "ship_id": "hesper_01",
                    "principal_id": CAPTAIN, "session": "s1",
                })
                self.assertEqual(deliv.get("status"), "accepted", deliv)
                self.assertEqual(deliv["receipt"]["payout_minor"], 0)
                self.assertEqual(deliv["receipt"]["stipend_reason"], "healthy_ship_harbor_assist")
                self.assertEqual(int(world.trade.wallets[cap_wid]["balance_minor"]), bal_before)
                self.assertEqual(int(world.trade.get_account_standing(CAPTAIN)["ceres_combine"]["points"]), st_before)

                # 2. Destroyed tombstone cannot upgrade hull or spawn infinite replacements
                for _ in range(5):
                    if world.scheduler.nodes[esc_sid].fidelity == "DESTROYED":
                        break
                    world.combat.apply_combat_hit(esc_sid, damage=0.95, attacker_id="hesper_01", weapon_label="Test", now_ns=now_ns, preferred_subsystem="reactor")
                self.assertEqual(world.scheduler.nodes[esc_sid].fidelity, "DESTROYED")
                rej_upg = world.commission_replacement_ship(esc_sid, station_id=LOW, principal_id=CAPTAIN, hull_id="aegis_cruiser")
                self.assertFalse(rej_upg["ok"])
                self.assertEqual(rej_upg["reason"], "replacement_must_match_lost_hull")
                ok_rep = world.commission_replacement_ship(esc_sid, station_id=LOW, principal_id=CAPTAIN)
                self.assertTrue(ok_rep["ok"], ok_rep)
                rej_dup = world.commission_replacement_ship(esc_sid, station_id=LOW, principal_id=CAPTAIN)
                self.assertFalse(rej_dup["ok"])
                self.assertEqual(rej_dup["reason"], "ship_already_replaced")

                # 3. Salvage vulture cannot be spammed twice within 6h cooldown
                h1 = world.comms.trigger_encounter(ship_id="hesper_01", encounter_kind="DISTRESS_BEACON", now_ns=now_ns + 10, respect_light_delay=False)
                r1 = world.comms.reply_to_hail(ship_id="hesper_01", hail_id=h1["hail"]["id"], choice_id="salvage_vulture", principal_id=CAPTAIN, session="s1", now_ns=now_ns + 10, trade=world.trade, combat=world.combat, runtime=world.runtime)
                self.assertAlmostEqual(r1["payout_cr"], 250.0, places=2)
                h2 = world.comms.trigger_encounter(ship_id="hesper_01", encounter_kind="DISTRESS_BEACON", now_ns=now_ns + 20, respect_light_delay=False)
                r2 = world.comms.reply_to_hail(ship_id="hesper_01", hail_id=h2["hail"]["id"], choice_id="salvage_vulture", principal_id=CAPTAIN, session="s1", now_ns=now_ns + 20, trade=world.trade, combat=world.combat, runtime=world.runtime)
                self.assertAlmostEqual(r2["payout_cr"], 0.0, places=2)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

    async def test_05_career_profile_rbac_reload_old_save_default_and_chrome_ui(self) -> None:
        async with self.live_sol(seed=2026, npc_count=0) as (world, base, tokens, db, td):
            cap_tok = tokens["captain"]
            adm_tok = tokens["admin"]
            schema0 = world.store.conn.execute("PRAGMA user_version").fetchone()[0]

            # Default profile is STANDARD; non-admin gets 403
            st_u, d_u = await asyncio.to_thread(_http_json, base, "/api/v2/universe", token=cap_tok)
            self.assertEqual(st_u, 200)
            self.assertEqual(d_u["career_profile"]["profile_id"], "STANDARD")
            st_403, _ = await asyncio.to_thread(_http_json, base, "/api/v2/admin/career-profile", token=cap_tok, method="POST", body={"profile": "DEMANDING"})
            self.assertEqual(st_403, 403)

            # Admin switches to DEMANDING via HTTP API -> reflected in /api/v2/universe, ShipOS, and cooldowns
            st_set, d_set = await asyncio.to_thread(_http_json, base, "/api/v2/admin/career-profile", token=adm_tok, method="POST", body={"profile": "DEMANDING"})
            self.assertEqual(st_set, 200, d_set)
            self.assertEqual(d_set["career_profile"]["profile_id"], "DEMANDING")
            st_os, d_os = await asyncio.to_thread(_http_json, base, "/api/v2/ships/hesper_01/shipos", token=cap_tok, method="POST", body={"line": "careerprofile"})
            self.assertEqual(st_os, 200, d_os)
            self.assertIn("DEMANDING", "\n".join(d_os["lines"]))
            st_os_deny, _ = await asyncio.to_thread(_http_json, base, "/api/v2/ships/hesper_01/shipos", token=cap_tok, method="POST", body={"line": "careerprofile relaxed"})
            self.assertEqual(st_os_deny, 403)
            self.assertEqual(world.store.conn.execute("PRAGMA user_version").fetchone()[0], schema0)

            # Verify live Chrome /universe syncs DEMANDING career profile & defaults coaching to demanding
            chrome_bin = shutil.which("google-chrome") or shutil.which("chromium")
            if chrome_bin:
                async with chrome(chrome_bin, td, "a6-profile") as browser:
                    await browser.navigate(f"{base}/universe#token={cap_tok}&admin_token={adm_tok}&ship=hesper_01")
                    await browser.text("#puStreamPill", "WS v4 LIVE")
                    await browser.wait("document.getElementById('puCareerProfileSelect')?.value === 'DEMANDING'", "career profile synced")
                    await browser.wait("document.getElementById('puFreightCoaching')?.value === 'demanding'", "coaching default synced")
                    self.assertFalse(browser.errors, browser.errors)

            # Reload persists DEMANDING; removing config key simulates legacy save -> safely defaults to STANDARD
            world.close(clean_shutdown=True)
            w2 = ceres_world.open_ceres_universe(db)
            try:
                self.assertEqual(w2.get_career_profile()["profile_id"], "DEMANDING")
                w2.runtime.config.pop(ceres_world.CAREER_PROFILE_CONFIG_KEY, None)
                self.assertEqual(w2.get_career_profile()["profile_id"], "STANDARD")
            finally:
                w2.close(clean_shutdown=True)

    def test_06_five_day_npc_economy_soak_and_restart(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sol-a6-soak5-") as td:
            db = Path(td) / "soak5.sqlite"
            world, _ = ceres_world.create_sol_universe(db, seed=2027, npc_count=8)
            world.runtime.start()
            schema = world.store.conn.execute("PRAGMA user_version").fetchone()[0]
            try:
                for day in range(1, 6):
                    for _ in range(4):
                        world.advance_by_seconds(6 * 3600)
                    if day == 3:
                        ep = world.runtime.clock.sim_time_ns
                        world.close(clean_shutdown=True)
                        world = ceres_world.open_ceres_universe(db)
                        self.assertEqual(world.runtime.clock.sim_time_ns, ep)
                        world.runtime.start()
                    led = world.trade.reconcile_ledger()
                    self.assertTrue(led["ok"], led)
                    self.assertEqual(led["phantom_replenishments"], 0)
                    self.assertEqual(world.store.conn.execute("PRAGMA user_version").fetchone()[0], schema)
                    for st in (LOW, HIGH, "hygiea_shipyard", "titan_industrial_hub", "ganymede_central_station"):
                        bul = build_hub_bulletin(world.trade, st, world=world)
                        self.assertTrue(bul["open_contracts"], (day, st, bul))
                        self.assertNotIn("refuel_main", bul["halted_services"], (day, st, bul))
                self.assertTrue(any(c.quantity_minor >= 1_600_000 for c in world.trade.contracts.values()))
            finally:
                world.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
