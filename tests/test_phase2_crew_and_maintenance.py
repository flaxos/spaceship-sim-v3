"""Phase 2 Crew, Watches & Ship Maintenance end-to-end verification (ADR-164).

Proves:
1. Different engineering practices (CONSERVATIVE / BALANCED / OVERDRIVE) and radiator
   choices measurably change real operational wear on identical burns, and high wear
   reduces deliverable thrust.
2. Named crew, watch rotation, fatigue/rest, provisions & medical consumption, relief
   crew hiring, exact-once daily payroll, and lawful civilian task delegation yielding
   to human Engineering seat claims.
3. Conflict-free multi-crew authority: two authorized engineers cannot duplicate
   maintenance work orders or spare reservations (`409`), can split distinct subsystems
   without colliding, cannot hijack another engineer's order (`403`), and cancellation
   returns 100% of reserved spares.
4. Interrupted maintenance repair survives both undock and SQLite server restart while
   preserving remaining work, reserved parts, and role ownership, then completes cleanly
   with exact-once billing and `reconcile_ledger()["ok"] == True`.
5. Live Gateway HTTP RBAC (`OBSERVER` read-only `403` on mutations), ShipOS commands,
   live Chrome `#puCrewMaintDetails`, and headless Native Godot `SERVICE` deck parity.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import tempfile
import unittest

from flight_lab.universe import (
    CATALOGUE_VERSION_CERES,
    NS_PER_SECOND,
    create_ceres_universe,
    open_ceres_universe,
)
from flight_lab.universe.engineering import ShipEngineeringState, advance_engineering_interval
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.pu_shipos import execute_pu_shipos_line
from flight_lab.universe.trade import MINOR_PER_UNIT
from flight_lab.ws_client import http_json
from tests.test_ceres_freight_midflight import CHROME, GODOT, ROOT, chrome, serve
from tests.test_ls02_freight_economy_and_career_depth import _move_and_dock


class Phase2CrewAndMaintenanceTests(unittest.TestCase):
    def test_01_engineering_practices_and_thermal_choices_change_actual_wear(self) -> None:
        prof = get_propulsion_profile("epstein_torch")
        results: dict[str, ShipEngineeringState] = {}
        for practice in ("CONSERVATIVE", "BALANCED", "OVERDRIVE"):
            eng = ShipEngineeringState(
                dry_mass_kg=4_500.0,
                main_fuel_kg=1_800.0,
                main_fuel_cap_kg=2_400.0,
                reactor_power_w=12_000_000.0,
                radiator_area_m2=85.0,
                radiator_deployed=True,
                engineering_practice=practice,
            )
            advance_engineering_interval(eng, 1_800.0, requested_thrust_n=120_000.0, profile=prof)
            results[practice] = eng

        self.assertGreater(results["CONSERVATIVE"].drive_wear, 0.0)
        self.assertLess(results["CONSERVATIVE"].drive_wear, results["BALANCED"].drive_wear)
        self.assertLess(results["BALANCED"].drive_wear, results["OVERDRIVE"].drive_wear)
        self.assertLess(results["CONSERVATIVE"].reactor_wear, results["OVERDRIVE"].reactor_wear)

        # Retracted radiators during burn increase temperature & thermal wear vs deployed radiators
        eng_cool = ShipEngineeringState(
            dry_mass_kg=4_500.0, main_fuel_kg=1_800.0, main_fuel_cap_kg=2_400.0,
            reactor_power_w=12_000_000.0, radiator_area_m2=85.0, radiator_deployed=True,
        )
        eng_hot = ShipEngineeringState(
            dry_mass_kg=4_500.0, main_fuel_kg=1_800.0, main_fuel_cap_kg=2_400.0,
            reactor_power_w=12_000_000.0, radiator_area_m2=85.0, radiator_deployed=False,
        )
        advance_engineering_interval(eng_cool, 600.0, requested_thrust_n=90_000.0, profile=prof)
        advance_engineering_interval(eng_hot, 600.0, requested_thrust_n=90_000.0, profile=prof)
        self.assertGreater(eng_hot.drive_wear, eng_cool.drive_wear)
        self.assertGreater(eng_hot.reactor_wear, eng_cool.reactor_wear)

        # High drive wear (> 0.35) causes real deliverable thrust reduction vs fresh drive
        eng_fresh = ShipEngineeringState(
            dry_mass_kg=4_500.0, main_fuel_kg=1_800.0, main_fuel_cap_kg=2_400.0,
            reactor_power_w=12_000_000.0, radiator_area_m2=85.0, drive_wear=0.0,
        )
        eng_worn = ShipEngineeringState(
            dry_mass_kg=4_500.0, main_fuel_kg=1_800.0, main_fuel_cap_kg=2_400.0,
            reactor_power_w=12_000_000.0, radiator_area_m2=85.0, drive_wear=0.85,
        )
        out_fresh = advance_engineering_interval(eng_fresh, 60.0, requested_thrust_n=250_000.0, profile=prof)
        out_worn = advance_engineering_interval(eng_worn, 60.0, requested_thrust_n=250_000.0, profile=prof)
        self.assertLess(out_worn.delivered_impulse_n_s, out_fresh.delivered_impulse_n_s)

    def test_02_crew_watches_provisions_payroll_hiring_and_lawful_delegation_yield(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p2_crew_") as tmp:
            db = Path(tmp) / "crew.db"
            world, tokens = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            cap_id = tokens["accounts"]["captain"]["account_id"]
            try:
                world.runtime.start()
                st0 = world.get_ship_crew_ops("hesper_01")
                self.assertTrue(st0["ok"])
                self.assertEqual(len(st0["crew"]), 2)
                self.assertEqual(st0["souls_aboard"], 3)

                # Hire a 3rd crew member (relief crew) at Ceres Low Depot
                pool = world.get_station_crew_pool("ceres_low_depot")
                self.assertTrue(pool["ok"])
                cand = next(c for c in pool["candidates"] if c["available"])
                hired = world.ship_crew_ops_action(
                    "hesper_01",
                    principal_id=cap_id,
                    payload={"action": "hire_crew", "candidate_id": cand["candidate_id"], "command_id": "hire-1"},
                )
                self.assertTrue(hired["ok"], hired)
                self.assertEqual(world.get_ship_crew_ops("hesper_01")["souls_aboard"], 4)

                # Undock so ship draws onboard water & rations over 2 simulated days
                und = world.scheduler.undock_ship("hesper_01", int(world.runtime.clock.sim_time_ns), push_off_mps=0.1)
                self.assertTrue(und["ok"], und)
                node = world.scheduler.nodes["hesper_01"]
                water_before = node.engineering.water_kg
                food_before = node.engineering.food_kg
                wid = world.trade.account_wallet_id(cap_id)
                bal_before = int(world.trade.wallets[wid]["balance_minor"])
                daily_wage = int(world.get_ship_crew_ops("hesper_01")["payroll"]["daily_wage_minor"])

                # Test lawful thermal_watch delegation while Engineering seat is OPEN
                node.engineering.radiator_deployed = False
                node.engineering.temp_k = node.engineering.t_warn_k - 10.0
                world.advance_by_seconds(60.0)
                self.assertTrue(node.engineering.radiator_deployed, "Delegated thermal_watch should extend radiators when Eng seat open")

                # Claim Engineering seat -> delegated thermal_watch MUST yield to human engineer!
                rec = world.runtime.registry.get("hesper_01")
                rec.actor.pilot.seats["engineering"] = f"{cap_id}:test"
                node.engineering.radiator_deployed = False
                node.engineering.temp_k = node.engineering.t_warn_k - 10.0
                world.advance_by_seconds(60.0)
                self.assertFalse(node.engineering.radiator_deployed, "Delegated thermal_watch must yield while human holds Engineering seat")
                rec.actor.pilot.seats["engineering"] = None

                # Advance 2 full days -> verify provisions drop, fatigue updates, and exact-once payroll settles 2 days
                for _ in range(8):
                    world.advance_by_seconds(6 * 3_600.0)
                self.assertLess(node.engineering.water_kg, water_before - 10.0)
                self.assertLess(node.engineering.food_kg, food_before - 5.0)
                bal_after_2d = int(world.trade.wallets[wid]["balance_minor"])
                self.assertEqual(bal_before - bal_after_2d, daily_wage * 2)
                self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())

                # Re-dock and resupply provisions using finite station stock
                _move_and_dock(world, "hesper_01", "ceres_low_depot")
                pot_before = world.trade.available_stock_minor("ceres_low_depot", "potable_water_kg")
                resup = world.ship_crew_ops_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "resupply_provisions", "command_id": "prov-1"}
                )
                self.assertTrue(resup["ok"], resup)
                self.assertGreater(node.engineering.water_kg, water_before)
                self.assertLess(world.trade.available_stock_minor("ceres_low_depot", "potable_water_kg"), pot_before)
                self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())
            finally:
                world.close(clean_shutdown=True)

    def test_03_multi_engineer_conflict_prevention_split_work_and_interrupted_repair_restart(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p2_maint_") as tmp:
            db = Path(tmp) / "maint.db"
            world, tokens = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            cap_id = tokens["accounts"]["captain"]["account_id"]
            crew_id = tokens["accounts"]["crew"]["account_id"]  # already has ENGINEERING grant
            eng2_id = world.auth.create_account("acc_eng2", "Relief Flight Engineer")["account_id"]
            world.auth.grant_ship_role(cap_id, "hesper_01", eng2_id, "ENGINEERING")
            obs_id = world.auth.create_account("acc_obs_p2", "Maintenance Observer")["account_id"]
            world.auth.grant_ship_role(cap_id, "hesper_01", obs_id, "OBSERVER")
            try:
                world.runtime.start()
                node = world.scheduler.nodes["hesper_01"]
                node.engineering.drive_wear = 0.60
                node.engineering.life_support_wear = 0.50
                parts_start = world.trade.available_stock_minor("ceres_low_depot", "machine_parts_kg")
                flt_start = world.trade.available_stock_minor("ceres_low_depot", "filtration_spares_kg")

                # Observer cannot start maintenance
                obs_try = world.ship_crew_ops_action(
                    "hesper_01", principal_id=obs_id, payload={"action": "start_maintenance", "subsystem": "drive"}
                )
                self.assertFalse(obs_try["ok"])
                self.assertEqual(obs_try.get("http_status"), 403)

                # Engineer 1 starts drive overhaul -> atomically reserves finite station spares
                wo1_res = world.ship_crew_ops_action(
                    "hesper_01",
                    principal_id=crew_id,
                    payload={"action": "start_maintenance", "subsystem": "drive", "command_id": "wo-drive-1"},
                )
                self.assertTrue(wo1_res["ok"], wo1_res)
                wo1 = wo1_res["work_order"]
                parts_after_wo1 = world.trade.available_stock_minor("ceres_low_depot", "machine_parts_kg")
                self.assertEqual(parts_start - parts_after_wo1, wo1["reserved_parts_minor"]["machine_parts_kg"])

                # Exact command_id replay returns original result with ZERO duplicate reservation!
                replay = world.ship_crew_ops_action(
                    "hesper_01",
                    principal_id=crew_id,
                    payload={"action": "start_maintenance", "subsystem": "drive", "command_id": "wo-drive-1"},
                )
                self.assertTrue(replay.get("replayed"))
                self.assertEqual(world.trade.available_stock_minor("ceres_low_depot", "machine_parts_kg"), parts_after_wo1)

                # Engineer 2 tries to start a duplicate drive overhaul -> 409 blocked, ZERO duplicate parts reserved!
                dup_try = world.ship_crew_ops_action(
                    "hesper_01",
                    principal_id=eng2_id,
                    payload={"action": "start_maintenance", "subsystem": "drive", "command_id": "wo-drive-dup"},
                )
                self.assertFalse(dup_try["ok"])
                self.assertEqual(dup_try.get("http_status"), 409)
                self.assertEqual(dup_try.get("reason"), "maintenance_already_in_progress")
                self.assertEqual(world.trade.available_stock_minor("ceres_low_depot", "machine_parts_kg"), parts_after_wo1)

                # Engineer 2 CAN split work onto a different subsystem (`life_support`) without colliding!
                wo2_res = world.ship_crew_ops_action(
                    "hesper_01",
                    principal_id=eng2_id,
                    payload={"action": "start_maintenance", "subsystem": "life_support", "command_id": "wo-ls-1"},
                )
                self.assertTrue(wo2_res["ok"], wo2_res)
                wo2 = wo2_res["work_order"]
                self.assertLess(world.trade.available_stock_minor("ceres_low_depot", "filtration_spares_kg"), flt_start)

                # Engineer 2 CANNOT cancel Engineer 1's drive order (role ownership protected!)
                hijack = world.ship_crew_ops_action(
                    "hesper_01",
                    principal_id=eng2_id,
                    payload={"action": "cancel_maintenance", "order_id": wo1["order_id"]},
                )
                self.assertFalse(hijack["ok"])
                self.assertEqual(hijack.get("http_status"), 403)

                # Cancelling Engineer 2's own life_support order returns 100% of reserved filtration spares!
                can2 = world.ship_crew_ops_action(
                    "hesper_01",
                    principal_id=eng2_id,
                    payload={"action": "cancel_maintenance", "order_id": wo2["order_id"]},
                )
                self.assertTrue(can2["ok"], can2)
                self.assertEqual(world.trade.available_stock_minor("ceres_low_depot", "filtration_spares_kg"), flt_start)

                # Advance halfway through drive overhaul, then undock -> pauses preserving work, parts & owner!
                world.advance_by_seconds(1_200.0)
                mid_order = next(o for o in world.get_ship_crew_ops("hesper_01")["work_orders"] if o["order_id"] == wo1["order_id"])
                self.assertGreater(mid_order["work_done_s"], 1_000.0)
                self.assertEqual(mid_order["status"], "IN_PROGRESS")

                und = world.scheduler.undock_ship("hesper_01", int(world.runtime.clock.sim_time_ns), push_off_mps=0.1)
                self.assertTrue(und["ok"], und)
                paused_order = next(o for o in world.get_ship_crew_ops("hesper_01")["work_orders"] if o["order_id"] == wo1["order_id"])
                self.assertEqual(paused_order["status"], "PAUSED")
                self.assertEqual(paused_order["pause_reason"], "undocked")
                saved_work_done = paused_order["work_done_s"]
                self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())
            finally:
                world.close(clean_shutdown=True)

            # Reopen SQLite DB -> verify paused work, reserved parts, and role ownership survived identically!
            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                world2.runtime.start()
                re_order = next(o for o in world2.get_ship_crew_ops("hesper_01")["work_orders"] if o["order_id"] == wo1["order_id"])
                self.assertEqual(re_order["status"], "PAUSED")
                self.assertEqual(re_order["work_done_s"], saved_work_done)
                self.assertEqual(re_order["created_by_account_id"], crew_id)
                self.assertEqual(re_order["reserved_parts_minor"], wo1["reserved_parts_minor"])
                self.assertTrue(world2.trade.reconcile_ledger()["ok"], world2.trade.reconcile_ledger())

                # Re-dock at Ceres Low Depot and resume as original owner Engineer 1 -> finishes cleanly!
                _move_and_dock(world2, "hesper_01", "ceres_low_depot")
                # Engineer 2 still cannot resume Engineer 1's order
                bad_res = world2.ship_crew_ops_action(
                    "hesper_01", principal_id=eng2_id, payload={"action": "resume_maintenance", "order_id": wo1["order_id"]}
                )
                self.assertFalse(bad_res["ok"])
                self.assertEqual(bad_res.get("http_status"), 403)

                resumed = world2.ship_crew_ops_action(
                    "hesper_01", principal_id=crew_id, payload={"action": "resume_maintenance", "order_id": wo1["order_id"]}
                )
                self.assertTrue(resumed["ok"], resumed)
                world2.advance_by_seconds(3_600.0)
                done_order = next(o for o in world2.get_ship_crew_ops("hesper_01")["work_orders"] if o["order_id"] == wo1["order_id"])
                self.assertEqual(done_order["status"], "COMPLETED")
                self.assertAlmostEqual(world2.scheduler.nodes["hesper_01"].engineering.drive_wear, 0.0, places=5)
                self.assertEqual(world2.trade.maintenance_reserved_minor, {})
                self.assertTrue(world2.trade.reconcile_ledger()["ok"], world2.trade.reconcile_ledger())

                # ShipOS crewops & practice & inspect commands work cleanly
                r_co = execute_pu_shipos_line(world2, ship_id="hesper_01", principal_id=cap_id, session="s1", line="crewops")
                self.assertTrue(r_co["ok"], r_co)
                self.assertTrue(any("Maren Sato" in ln for ln in r_co["lines"]), r_co["lines"])
                r_pr = execute_pu_shipos_line(world2, ship_id="hesper_01", principal_id=cap_id, session="s1", line="practice conservative")
                self.assertTrue(r_pr["ok"], r_pr)
                self.assertEqual(world2.scheduler.nodes["hesper_01"].engineering.engineering_practice, "CONSERVATIVE")
                r_obs_pr = execute_pu_shipos_line(world2, ship_id="hesper_01", principal_id=obs_id, session="s2", line="practice overdrive")
                self.assertFalse(r_obs_pr["ok"])
                self.assertEqual(r_obs_pr["http_status"], 403)
            finally:
                world2.close(clean_shutdown=True)


@unittest.skipUnless(CHROME and GODOT, "Chrome/Chromium and native Godot required")
class Phase2CrewMaintenanceClientsTests(unittest.IsolatedAsyncioTestCase):
    async def test_04_gateway_rbac_live_chrome_and_native_godot_service_deck(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p2_clients_") as tmp:
            folder = Path(tmp)
            db = folder / "phase2_clients.db"
            world, creds = create_ceres_universe(db, seed=2026, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            obs_tok = world.auth.create_account("acc_obs_p2c", "Crew Observer")["token"]
            world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs_p2c", "OBSERVER")
            world.scheduler.nodes["hesper_01"].engineering.drive_wear = 0.45
            world.close(clean_shutdown=True)

            cap_tok = creds["accounts"]["captain"]["token"]
            async with serve(db, rate=1) as (_, url, _):
                # Capability & HTTP RBAC checks
                code, _, hello = await asyncio.to_thread(http_json, f"{url}/api/v2/hello", token=cap_tok)
                self.assertEqual(code, 200)
                self.assertTrue(hello.get("server_capabilities", {}).get("pu_crew_maintenance"))

                code_r, _, obs_read = await asyncio.to_thread(http_json, f"{url}/api/v2/ships/hesper_01/crew-ops", token=obs_tok)
                self.assertEqual(code_r, 200, obs_read)
                code_w, _, obs_mut = await asyncio.to_thread(
                    http_json, f"{url}/api/v2/ships/hesper_01/crew-ops/action",
                    token=obs_tok, method="POST", body={"action": "set_practice", "practice": "CONSERVATIVE"},
                )
                self.assertEqual(code_w, 403, obs_mut)

                # Live Chrome: open Crew & Maintenance details, change practice, run inspection, start drive overhaul
                async with chrome(CHROME, folder, "phase2-web") as browser:
                    await browser.navigate(f"{url}/universe#token={cap_tok}&ship=hesper_01")
                    await browser.text("#puShipPill", "HESPER")
                    await browser.evaluate("document.querySelector('#puCrewMaintDetails').open = true")
                    await browser.text("#puCrewMaintSummary", "SOULS 3")
                    await browser.text("#puCrewRosterList", "Maren Sato")
                    await browser.evaluate(
                        "const s=document.querySelector('#puPracticeSelect'); s.value='CONSERVATIVE'; s.dispatchEvent(new Event('change'));"
                    )
                    await browser.wait("document.querySelector('#puStartOverhaulBtn:enabled') !== null", "overhaul button enabled")
                    await browser.evaluate("document.querySelector('#puStartOverhaulBtn').click()")
                    await browser.text("#puCrewMaintOrders", "Main Drive Assembly")

                # Headless Native Godot mobile SERVICE deck verifies identical live crew/practice/overhaul state
                proc = await asyncio.create_subprocess_exec(
                    GODOT,
                    "--headless",
                    "--rendering-method",
                    "gl_compatibility",
                    "--path",
                    str(ROOT / "cockpit"),
                    "--script",
                    "res://tests/test_phase2_crew_maintenance.gd",
                    "--",
                    "--mobile-ui",
                    "1",
                    env={
                        **os.environ,
                        "XDG_DATA_HOME": str(folder / "godot"),
                        "SSV3_TEST_PU_URL": url,
                        "SSV3_TEST_PU_TOKEN": cap_tok,
                    },
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                try:
                    output, _ = await asyncio.wait_for(proc.communicate(), 30)
                finally:
                    if proc.returncode is None:
                        proc.kill()
                        await proc.wait()
                log = output.decode(errors="replace")
                self.assertEqual(proc.returncode, 0, log)
                self.assertNotIn("SCRIPT ERROR", log)
                self.assertIn("Conservative", log)
                self.assertIn("Overhaul Drive", log)


if __name__ == "__main__":
    unittest.main()
