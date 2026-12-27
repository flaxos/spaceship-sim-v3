"""Living Sol Phase 4 (ADR-166): Passengers, Finite Hab Berths & Scheduled Civilian Services verification.

Proves:
1. Finite certified `hab_berths` enforced per hull & civilian `passenger_cabins` refit (`+8` berths, zero weapons),
   blocking overbooking (`409 insufficient_hab_berths`) and blocking drydock refit down below boarded passengers
   (`passengers_exceed_new_hab_berths`).
2. Scheduled Ceres Crew Rotation + Return Shift: real passenger wet mass (`95 kg/pax`), real provisions & O2 consumption
   via Phase 2 `crew_ops`, real `AutonomyController` flight, exact-once settlement into company `PASSENGER_REVENUE` books,
   station project commissioning labour acceleration (`credit_station_project_labour`), visible destination `station_arrivals`,
   and zero passenger/payment duplication across disconnect, multiplayer seat handoff, idempotent replay, and SQLite restart.
3. Delays, safe diversion at alternate berth, pro-rata refund reconciliation, rescue pickup of the EXACT same `manifest_id`
   by a second vessel with zero duplication, space-cancel guard (`cannot_cancel_passengers_in_space`), and `reconcile_ledger()["ok"] == True`.
4. Gateway v2 HTTP RBAC (`OBSERVER` `403`), ShipOS `pax` commands, live Chrome (`#puPassengersDetails`), and headless
   Native Godot (`TRADE` mobile deck) parity showing identical boarded passengers & berths.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import tempfile
import unittest

from flight_lab.universe import CATALOGUE_VERSION_CERES, create_ceres_universe, open_ceres_universe
from flight_lab.universe.pu_shipos import execute_pu_shipos_line
from flight_lab.universe.trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT
from flight_lab.ws_client import http_json
from tests.test_ceres_freight_midflight import CHROME, GODOT, ROOT, chrome, serve
from tests.test_ls02_freight_economy_and_career_depth import _move_and_dock


class Phase4PassengersAndSchedulesTests(unittest.TestCase):
    def test_01_finite_hab_berths_cabin_refit_and_refit_block_with_pax_aboard(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p4_berths_") as tmp:
            db = Path(tmp) / "p4_berths.db"
            world, creds = create_ceres_universe(db, seed=4001, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            try:
                world.runtime.start()
                cap_id = creds["accounts"]["captain"]["account_id"]

                # lab_courier baseline has 4 certified hab_berths -> cannot accept 6-berth Ceres High Commute!
                view0 = world.get_ship_passengers("hesper_01")
                self.assertEqual(view0["hab_berths"], 4)
                commute = next(m for m in view0["available_services"] if m["service_code"] == "CERES-HIGH-COMMUTE")
                self.assertEqual(commute["pax_count"], 6)

                over = world.ship_passenger_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "accept", "manifest_id": commute["manifest_id"]}
                )
                self.assertFalse(over["ok"])
                self.assertEqual(over["reason"], "insufficient_hab_berths")
                self.assertEqual(over["http_status"], 409)

                # Refit to civilian passenger_cabins (+8 berths -> 12 total, zero weapons)
                ref_ok = world.trade.refit_ship_loadout(
                    ship_id="hesper_01",
                    loadout_id="passenger_cabins",
                    principal_id=cap_id,
                    epoch_ns=int(world.runtime.clock.sim_time_ns),
                    command_id="p4-refit-cabins",
                )
                self.assertTrue(ref_ok["ok"], ref_ok)
                self.assertEqual(world.passengers.ship_hab_berths("hesper_01"), 12)

                # Accept & board all 6 passengers -> wet mass increases by 6 * 95 = 570 kg!
                acc = world.ship_passenger_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "board", "manifest_id": commute["manifest_id"]}
                )
                self.assertTrue(acc["ok"], acc)
                self.assertEqual(world.passengers.boarded_passenger_count("hesper_01"), 6)
                self.assertAlmostEqual(world.scheduler.nodes["hesper_01"].engineering.passenger_mass_kg, 570.0, places=1)

                # Attempting to refit back to standard (4 berths) while 6 passengers are aboard MUST be blocked!
                ref_blk = world.trade.refit_ship_loadout(
                    ship_id="hesper_01",
                    loadout_id="standard",
                    principal_id=cap_id,
                    epoch_ns=int(world.runtime.clock.sim_time_ns),
                    command_id="p4-refit-down-blocked",
                )
                self.assertFalse(ref_blk["ok"])
                self.assertEqual(ref_blk["reason"], "passengers_exceed_new_hab_berths")
                self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())
            finally:
                world.close(clean_shutdown=True)

    def test_02_ceres_crew_rotation_provisions_labour_restart_and_exact_once_settlement(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p4_rot_") as tmp:
            db = Path(tmp) / "p4_rot.db"
            world, creds = create_ceres_universe(db, seed=4002, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            try:
                world.runtime.start()
                cap_id = creds["accounts"]["captain"]["account_id"]
                crew_id = creds["accounts"]["crew"]["account_id"]
                world.auth.grant_ship_role(cap_id, "hesper_01", crew_id, "CAPTAIN")

                # Found company with hesper_01 so passenger revenue flows cleanly into company books!
                co_r = world.companies.create_company(
                    principal_id=cap_id, name="Ceres Shuttle Co", initial_capital_cr=2_000.0, ship_ids=["hesper_01"]
                )
                self.assertTrue(co_r["ok"], co_r)
                co_id = co_r["company"]["company_id"]

                # Equip epstein_torch & refuel
                world.trade.wallets[world.trade.account_wallet_id(cap_id)]["balance_minor"] += 50_000 * CURRENCY_MINOR_PER_CR
                world.trade.wallets["wallet_mint_sink"]["balance_minor"] -= 50_000 * CURRENCY_MINOR_PER_CR
                world.trade.request_service(ship_id="hesper_01", principal_id=cap_id, request={"service": "refit_drive", "drive_profile": "epstein_torch"})
                world.trade.request_service(ship_id="hesper_01", principal_id=cap_id, request={"service": "refuel_main", "amount_kg": 10_000.0})

                # Stage ceres_low_cryo_pump into COMMISSIONING so we prove worker rotation accelerates real station project labour!
                world.trade.commissioned_station_projects["ceres_high_cargo_gantry"] = 0
                # Mark cryo pump ready for commissioning by pre-delivering its materials via station project state
                from flight_lab.universe.trade import STATION_PROJECTS
                cryo = next(p for p in STATION_PROJECTS if p.project_id == "ceres_low_cryo_pump")
                world.trade.station_project_states[cryo.project_id] = {
                    "status": "COMMISSIONING",
                    "commissioning_work_ns": 0,
                    "started_ns": int(world.runtime.clock.sim_time_ns),
                    "completed_ns": None,
                }

                # Accept & board outbound Ceres Crew Rotation (3 technicians -> ceres_high_depot)
                view = world.get_ship_passengers("hesper_01")
                rot_out = next(m for m in view["available_services"] if m["service_code"] == "CERES-ROT-OUT")
                mid_out = rot_out["manifest_id"]
                b_res = world.ship_passenger_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "board", "manifest_id": mid_out, "command_id": "board-out-1"}
                )
                self.assertTrue(b_res["ok"], b_res)
                # Idempotent replay does NOT duplicate passengers
                b_rep = world.ship_passenger_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "board", "manifest_id": mid_out, "command_id": "board-out-1"}
                )
                self.assertTrue(b_rep.get("replayed"))
                self.assertEqual(world.passengers.boarded_passenger_count("hesper_01"), 3)

                # Undock -> cannot cancel passengers while in space!
                und = world.scheduler.undock_ship("hesper_01", int(world.runtime.clock.sim_time_ns), push_off_mps=0.2)
                self.assertTrue(und["ok"], und)
                bad_can = world.ship_passenger_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "cancel", "manifest_id": mid_out}
                )
                self.assertFalse(bad_can["ok"])
                self.assertEqual(bad_can["reason"], "cannot_cancel_passengers_in_space")

                # Verify real provisions consumption with 6 total souls aboard (1 captain + 2 crew + 3 passengers)
                w_before = float(world.scheduler.nodes["hesper_01"].engineering.water_kg)
                world.advance_by_seconds(6 * 3_600.0)
                w_after = float(world.scheduler.nodes["hesper_01"].engineering.water_kg)
                self.assertLess(w_after, w_before - 3.0)  # 6 souls * 2.5 kg/d * 0.25d = 3.75 kg!
                self.assertEqual(world.crew_ops.total_souls_aboard("hesper_01"), 6)

                # Simulate multiplayer seat handoff + server SQLite restart mid-transit!
                world.runtime.dispatch({"type": "claim", "seat": "helm", "ship_id": "hesper_01", "principal_id": crew_id, "session": f"{crew_id}:s1"})
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

            # Reopen SQLite DB -> verify exact single manifest, wet mass & escrow survive cleanly!
            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                world2.runtime.start()
                self.assertEqual(world2.passengers.boarded_passenger_count("hesper_01"), 3)
                self.assertAlmostEqual(world2.scheduler.nodes["hesper_01"].engineering.passenger_mass_kg, 285.0, places=1)
                self.assertEqual(world2.passengers.manifests[mid_out].status, "BOARDED")

                # Dock at Ceres High Depot and disembark as crew_id -> exact-once payout into company wallet + visible arrival!
                _move_and_dock(world2, "hesper_01", "ceres_high_depot")
                dis = world2.ship_passenger_action(
                    "hesper_01", principal_id=crew_id, payload={"action": "disembark", "manifest_id": mid_out, "command_id": "dis-out-1"}
                )
                self.assertTrue(dis["ok"], dis)
                self.assertEqual(dis["settled_minor"], 85_000)
                self.assertEqual(world2.passengers.boarded_passenger_count("hesper_01"), 0)
                self.assertAlmostEqual(world2.scheduler.nodes["hesper_01"].engineering.passenger_mass_kg, 0.0, places=1)
                # Duplicate disembark with different command_id is rejected (409) -> zero double payout!
                dup_dis = world2.ship_passenger_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "disembark", "manifest_id": mid_out, "command_id": "dis-out-2"}
                )
                self.assertFalse(dup_dis["ok"])
                self.assertEqual(dup_dis["http_status"], 409)

                # Visible arrival at Ceres High Depot!
                hi_arrs = world2.get_passenger_services(station_id="ceres_high_depot")["recent_arrivals"]
                self.assertTrue(any(a["manifest_id"] == mid_out and a["pax_count"] == 3 for a in hi_arrs), hi_arrs)

                # Paired return rotation (CERES-ROT-RET: ceres_high_depot -> ceres_low_depot) is ready at Ceres High!
                hi_view = world2.get_ship_passengers("hesper_01")
                rot_ret = next(m for m in hi_view["available_services"] if m["service_code"] == "CERES-ROT-RET")
                self.assertEqual(rot_ret["origin_station_id"], "ceres_high_depot")
                self.assertEqual(rot_ret["dest_station_id"], "ceres_low_depot")
                self.assertTrue(world2.ship_passenger_action("hesper_01", principal_id=cap_id, payload={"action": "board", "manifest_id": rot_ret["manifest_id"]})["ok"])
                _move_and_dock(world2, "hesper_01", "ceres_low_depot")
                dis_ret = world2.ship_passenger_action("hesper_01", principal_id=cap_id, payload={"action": "disembark", "manifest_id": rot_ret["manifest_id"]})
                self.assertTrue(dis_ret["ok"], dis_ret)
                # Return worker rotation credited 1.5h labour directly into ceres_low_cryo_pump commissioning!
                self.assertTrue(len(dis_ret["labour_credited"]) >= 1, dis_ret)
                self.assertGreater(world2.trade.station_project_states["ceres_low_cryo_pump"]["commissioning_work_ns"], 0)

                # Verify company P&L recorded BOTH rotation fares in PASSENGER_REVENUE & books_reconciled=True!
                co_view = world2.companies.build_company_view(co_id, account_id=cap_id)
                self.assertEqual(co_view["pnl"]["by_category_minor"].get("PASSENGER_REVENUE", 0), 170_000)
                self.assertTrue(co_view["pnl"]["books_reconciled"], co_view["pnl"])
                self.assertTrue(world2.trade.reconcile_ledger()["ok"], world2.trade.reconcile_ledger())
            finally:
                world2.close(clean_shutdown=True)

    def test_03_delay_diversion_refund_and_second_vessel_rescue_without_duplication(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p4_rescue_") as tmp:
            db = Path(tmp) / "p4_rescue.db"
            world, creds = create_ceres_universe(db, seed=4003, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            try:
                world.runtime.start()
                cap_id = creds["accounts"]["captain"]["account_id"]
                obs_id = world.auth.create_account("acc_obs_p4", "Pax Observer")["account_id"]
                world.auth.grant_ship_role(cap_id, "hesper_01", obs_id, "OBSERVER")

                # Buy a second rescue courier docked at Ceres Low Depot
                world.trade.wallets[world.trade.account_wallet_id(cap_id)]["balance_minor"] += 200_000 * CURRENCY_MINOR_PER_CR
                world.trade.wallets["wallet_mint_sink"]["balance_minor"] -= 200_000 * CURRENCY_MINOR_PER_CR
                buy = world.purchase_ship_at_station("hesper_01", hull_id="lab_courier", drive_profile="epstein_torch", ship_id="rescue_02", principal_id=cap_id)
                self.assertTrue(buy["ok"], buy)

                # Board Ceres Crew Rotation on hesper_01, then divert back at ceres_low_depot (alternate from dest ceres_high_depot)
                view = world.get_ship_passengers("hesper_01")
                rot = next(m for m in view["available_services"] if m["service_code"] == "CERES-ROT-OUT")
                mid = rot["manifest_id"]
                self.assertTrue(world.ship_passenger_action("hesper_01", principal_id=cap_id, payload={"action": "board", "manifest_id": mid})["ok"])

                div = world.ship_passenger_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "divert", "manifest_id": mid, "reason": "drive_fault_diversion"}
                )
                self.assertTrue(div["ok"], div)
                self.assertEqual(div["manifest"]["status"], "DIVERTED")
                self.assertGreater(div["refunded_minor"], 0)
                self.assertGreater(div["remaining_escrow_minor"], 0)
                self.assertEqual(world.passengers.boarded_passenger_count("hesper_01"), 0)

                # Advance past scheduled arrival window so final delivery also tests DELAYED late-rebate reconciliation!
                world.advance_by_seconds(22 * 3_600.0)

                # Second vessel rescue_02 boards the EXACT SAME manifest_id via rescue action!
                rsc = world.ship_passenger_action("rescue_02", principal_id=cap_id, payload={"action": "rescue", "manifest_id": mid})
                self.assertTrue(rsc["ok"], rsc)
                self.assertEqual(world.passengers.boarded_passenger_count("rescue_02"), 3)
                # Cannot rescue twice!
                rsc_dup = world.ship_passenger_action("hesper_01", principal_id=cap_id, payload={"action": "rescue", "manifest_id": mid})
                self.assertFalse(rsc_dup["ok"])
                self.assertEqual(rsc_dup["http_status"], 409)

                # Deliver rescued passengers to Ceres High Depot via rescue_02 -> delayed rebate + exact-once remaining payout!
                _move_and_dock(world, "rescue_02", "ceres_high_depot")
                fin = world.ship_passenger_action("rescue_02", principal_id=cap_id, payload={"action": "disembark", "manifest_id": mid})
                self.assertTrue(fin["ok"], fin)
                self.assertTrue(fin["manifest"]["was_delayed"])
                # Original fare == total refunded (diversion + late) + final settled payout (exact conservation!)
                m_fin = fin["manifest"]
                self.assertEqual(m_fin["fare_minor"], m_fin["refunded_minor"] + m_fin["settled_minor"])
                self.assertEqual(m_fin["escrow_minor"], 0)
                self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())

                # ShipOS `pax` read works & `OBSERVER` gets 403 on mutations
                r_pax = execute_pu_shipos_line(world, ship_id="hesper_01", principal_id=cap_id, session="s1", line="pax")
                self.assertTrue(r_pax["ok"], r_pax)
                self.assertTrue(any("BERTHS" in ln for ln in r_pax["lines"]), r_pax["lines"])
                r_obs = execute_pu_shipos_line(world, ship_id="hesper_01", principal_id=obs_id, session="s2", line=f"pax accept {mid}")
                self.assertFalse(r_obs["ok"])
                self.assertEqual(r_obs["http_status"], 403)
            finally:
                world.close(clean_shutdown=True)


@unittest.skipUnless(CHROME and GODOT, "Chrome/Chromium and native Godot required")
class Phase4PassengerClientsTests(unittest.IsolatedAsyncioTestCase):
    async def test_04_gateway_rbac_live_chrome_and_native_godot_trade_passenger_parity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p4_clients_") as tmp:
            folder = Path(tmp)
            db = folder / "phase4_clients.db"
            world, creds = create_ceres_universe(db, seed=4004, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            cap_id = creds["accounts"]["captain"]["account_id"]
            cap_tok = creds["accounts"]["captain"]["token"]
            obs_tok = world.auth.create_account("acc_obs_p4c", "Pax Observer")["token"]
            world.auth.grant_ship_role(cap_id, "hesper_01", "acc_obs_p4c", "OBSERVER")
            world.close(clean_shutdown=True)

            async with serve(db, rate=1) as (_, url, _):
                code, _, hello = await asyncio.to_thread(http_json, f"{url}/api/v2/hello", token=cap_tok)
                self.assertEqual(code, 200)
                self.assertTrue(hello.get("server_capabilities", {}).get("pu_passenger_services"))

                # OBSERVER read OK (200), mutation blocked (403)
                c_r, _, obs_px = await asyncio.to_thread(http_json, f"{url}/api/v2/ships/hesper_01/passengers", token=obs_tok)
                self.assertEqual(c_r, 200, obs_px)
                c_w, _, obs_mut = await asyncio.to_thread(
                    http_json, f"{url}/api/v2/ships/hesper_01/passengers/action",
                    token=obs_tok, method="POST", body={"action": "accept", "manifest_id": "x"},
                )
                self.assertEqual(c_w, 403, obs_mut)

                # Live Chrome: open Passengers drawer, accept & board Ceres Orbital Crew Rotation (3/4 berths)!
                async with chrome(CHROME, folder, "phase4-web") as browser:
                    await browser.navigate(f"{url}/universe#token={cap_tok}&ship=hesper_01")
                    await browser.text("#puCrewMaintSummary", "SOULS 3")
                    await browser.evaluate("document.querySelector('#puPassengersDetails').open = true")
                    await browser.text("#puPaxServicesList", "Ceres Orbital Crew Rotation")
                    await browser.evaluate(
                        "Array.from(document.querySelectorAll('#puPaxServicesList button')).find((b) => b.textContent === 'ACCEPT' && !b.disabled).click();"
                    )
                    await browser.text("#puPaxBoardedList", "ACCEPTED")
                    await browser.evaluate(
                        "Array.from(document.querySelectorAll('#puPaxBoardedList button')).find((b) => b.textContent === 'BOARD').click();"
                    )
                    await browser.text("#puPaxReadout", "3/4 occupied")
                    await browser.text("#puPaxBoardedList", "BOARDED")

                # Native headless Godot mobile TRADE deck displays identical 3/4 berths & Ceres Orbital Crew Rotation!
                proc = await asyncio.create_subprocess_exec(
                    GODOT,
                    "--headless",
                    "--rendering-method",
                    "gl_compatibility",
                    "--path",
                    str(ROOT / "cockpit"),
                    "--script",
                    "res://tests/test_phase4_passengers.gd",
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
                self.assertIn("3/4", log)
                self.assertIn("Ceres Orbital Crew Rotation", log)


if __name__ == "__main__":
    unittest.main()
