"""Living Sol Phase 5: Interactive Native Godot/Android Parity, Bridge Atmosphere, Active Mission Card & Cross-Phase Acceptance (ADR-167)."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.ephemeris import CATALOGUE_VERSION_CERES, CATALOGUE_VERSION_SOL
from flight_lab.universe.trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT
from flight_lab.ws_client import http_json
from tests.test_ceres_freight_midflight import CHROME, GODOT, ROOT, chrome, serve
from tests.test_ls02_freight_economy_and_career_depth import _move_and_dock


class Phase5CrossPhaseLivingSolTests(unittest.TestCase):
    def test_01_unified_four_phase_living_sol_scenario_and_atmosphere_payoffs(self) -> None:
        """All 4 Living Sol phases + Bridge Atmosphere interacting in one continuous persistent world across SQLite restart."""
        with tempfile.TemporaryDirectory(prefix="p5_unified_") as tmp:
            db = Path(tmp) / "living_sol_unified.db"
            world, creds = create_ceres_universe(db, seed=5001, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=0)
            cap_id = creds["accounts"]["captain"]["account_id"]
            closed = False
            try:
                # Fund captain via zero-sum mint sink so we can exercise company + refit + crew smoothly
                cap_wid = world.trade.account_wallet_id(cap_id)
                world.trade.wallets[cap_wid]["balance_minor"] += 25_000 * CURRENCY_MINOR_PER_CR
                world.trade.wallets["wallet_mint_sink"]["balance_minor"] -= 25_000 * CURRENCY_MINOR_PER_CR

                # PHASE 1: Complete Ceres High cargo gantry so Ceres Low Cryo Pump unlocks & enters COMMISSIONING
                world.trade.set_station_stock_minor("ceres_high_depot", "machine_parts_kg", 300 * MINOR_PER_UNIT)
                world.advance_by_seconds(120.0)
                projs = {p["project_id"]: p for p in world.trade.station_services("ceres_low_depot")["station_projects"]}
                self.assertEqual(projs["ceres_high_cargo_gantry"]["status"], "COMMISSIONED", projs)
                # Supply Cryo Pump requirements (80 kg consumed by commissioning + 40 kg dockyard spares left for ship overhaul)
                world.trade.set_station_stock_minor("ceres_low_depot", "volatiles_kg", 240 * MINOR_PER_UNIT)
                world.trade.set_station_stock_minor("ceres_low_depot", "filtration_spares_kg", 120 * MINOR_PER_UNIT)
                world.advance_by_seconds(120.0)
                projs2 = {p["project_id"]: p for p in world.trade.station_services("ceres_low_depot")["station_projects"]}
                self.assertEqual(projs2["ceres_low_cryo_pump"]["status"], "COMMISSIONING", projs2["ceres_low_cryo_pump"])
                rem_before_s = float(projs2["ceres_low_cryo_pump"]["commissioning_remaining_s"])
                self.assertGreater(rem_before_s, 1000.0)

                # PHASE 2 + ATMOSPHERE: High wear & low provisions trigger Watch-Officer callouts; resupply, hire relief & start overhaul
                eng = world.scheduler.nodes["hesper_01"].engineering
                eng.drive_wear = 0.52
                eng.reactor_wear = 0.28
                eng.water_kg = 18.0
                atmo_warn = world.get_ship_atmosphere("hesper_01")
                callout_ids = {c["id"] for c in atmo_warn.get("callouts", [])}
                self.assertIn("co_drive_wear", callout_ids, atmo_warn["callouts"])
                self.assertIn("co_provisions", callout_ids, atmo_warn["callouts"])

                self.assertTrue(
                    world.ship_crew_ops_action("hesper_01", principal_id=cap_id, payload={"action": "resupply_provisions"})["ok"]
                )
                pool = world.get_station_crew_pool("ceres_low_depot")
                cand_id = next(c["candidate_id"] for c in pool["candidates"] if c["available"])
                hire_r = world.ship_crew_ops_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "hire_crew", "candidate_id": cand_id}
                )
                self.assertTrue(hire_r["ok"], hire_r)
                self.assertEqual(len(world.get_ship_crew_ops("hesper_01")["crew"]), 3)
                ov_r = world.ship_crew_ops_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "start_maintenance", "subsystem": "reactor"}
                )
                self.assertTrue(ov_r["ok"], ov_r)

                # PHASE 3: Found shipping company owning hesper_01 (and assign meridian_02 if present)
                co_r = world.create_company(
                    principal_id=cap_id,
                    payload={"name": "Belt Unified Transit", "initial_capital_cr": 5000.0, "ship_ids": ["hesper_01"]},
                )
                self.assertTrue(co_r["ok"], co_r)
                co_id = co_r["company"]["company_id"]

                # PHASE 4 + ATMOSPHERE: Refit passenger_cabins (+8 -> 12 berths), run outbound + return rotations!
                ref_r = world.refit_ship_loadout("hesper_01", loadout_id="passenger_cabins", principal_id=cap_id)
                self.assertTrue(ref_r["ok"], ref_r)
                self.assertEqual(world.passengers.ship_hab_berths("hesper_01"), 12)

                px_v = world.get_ship_passengers("hesper_01")
                rot_out = next(m for m in px_v["available_services"] if m["service_code"] == "CERES-ROT-OUT")
                self.assertTrue(
                    world.ship_passenger_action("hesper_01", principal_id=cap_id, payload={"action": "board", "manifest_id": rot_out["manifest_id"]})["ok"]
                )
                _move_and_dock(world, "hesper_01", "ceres_high_depot")
                dis_out = world.ship_passenger_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "disembark", "manifest_id": rot_out["manifest_id"]}
                )
                self.assertTrue(dis_out["ok"], dis_out)

                # Verify PAYDAY card emitted and company books recorded PASSENGER_REVENUE!
                atmo_pay = world.get_ship_atmosphere("hesper_01")
                pay_cards = [c for c in atmo_pay.get("payoff_cards", []) if c["kind"] == "PAYDAY" and "Passenger Service" in c["title"]]
                self.assertTrue(pay_cards, atmo_pay)
                self.assertTrue(any(m["label"] == "FARE" for m in pay_cards[-1]["metrics"]), pay_cards[-1])

                co_view = world.get_company(co_id, account_id=cap_id)
                self.assertGreater(co_view["pnl"]["by_category_minor"].get("PASSENGER_REVENUE", 0), 0, co_view["pnl"])
                self.assertTrue(co_view["pnl"]["books_reconciled"], co_view)

                # Board paired return shift CERES-ROT-RET back to Ceres Low -> accelerates ceres_low_cryo_pump commissioning + LABOUR metric!
                px_hi = world.get_ship_passengers("hesper_01")
                rot_ret = next(m for m in px_hi["available_services"] if m["service_code"] == "CERES-ROT-RET")
                self.assertTrue(
                    world.ship_passenger_action("hesper_01", principal_id=cap_id, payload={"action": "board", "manifest_id": rot_ret["manifest_id"]})["ok"]
                )
                _move_and_dock(world, "hesper_01", "ceres_low_depot")
                dis_ret = world.ship_passenger_action(
                    "hesper_01", principal_id=cap_id, payload={"action": "disembark", "manifest_id": rot_ret["manifest_id"]}
                )
                self.assertTrue(dis_ret["ok"], dis_ret)
                self.assertTrue(dis_ret.get("labour_credited"), dis_ret)
                projs3 = {p["project_id"]: p for p in world.trade.station_services("ceres_low_depot")["station_projects"]}
                self.assertLess(float(projs3["ceres_low_cryo_pump"]["commissioning_remaining_s"]), rem_before_s - 3000.0)
                atmo_ret = world.get_ship_atmosphere("hesper_01")
                ret_cards = [c for c in atmo_ret.get("payoff_cards", []) if any(m["label"] == "LABOUR" for m in c.get("metrics", []))]
                self.assertTrue(ret_cards, atmo_ret["payoff_cards"])

                # Divert a 6-berth commuter shift on our 12-berth cabin vessel -> stranded rescue callout appears in atmosphere!
                px_lo = world.get_ship_passengers("hesper_01")
                commute = next(m for m in px_lo["available_services"] if m["service_code"] == "CERES-HIGH-COMMUTE")
                self.assertTrue(
                    world.ship_passenger_action("hesper_01", principal_id=cap_id, payload={"action": "board", "manifest_id": commute["manifest_id"]})["ok"]
                )
                self.assertTrue(
                    world.ship_passenger_action("hesper_01", principal_id=cap_id, payload={"action": "divert", "manifest_id": commute["manifest_id"]})["ok"]
                )
                atmo_div = world.get_ship_atmosphere("hesper_01")
                self.assertTrue(
                    any(str(c["id"]).startswith("co_pax_rescue_") for c in atmo_div.get("callouts", [])),
                    atmo_div["callouts"],
                )

                # Ledger conservation + SQLite restart durability across all 4 phases simultaneously!
                rec_pre = world.trade.reconcile_ledger()
                self.assertTrue(rec_pre["ok"], rec_pre)
                self.assertTrue(rec_pre["reserve_conservation_ok"], rec_pre)
                world.close(clean_shutdown=True)
                closed = True

                world2 = open_ceres_universe(db)
                try:
                    rec_post = world2.trade.reconcile_ledger()
                    self.assertTrue(rec_post["ok"], rec_post)
                    self.assertTrue(rec_post["reserve_conservation_ok"], rec_post)
                    self.assertEqual(len(world2.get_ship_crew_ops("hesper_01")["crew"]), 3)
                    co_post = world2.get_company(co_id, account_id=cap_id)
                    self.assertTrue(co_post["pnl"]["books_reconciled"], co_post)
                    self.assertEqual(world2.passengers.ship_hab_berths("hesper_01"), 12)
                    self.assertTrue(world2.get_ship_passengers("hesper_01")["diverted_rescues"])
                finally:
                    world2.close(clean_shutdown=True)
            finally:
                if not closed:
                    world.close(clean_shutdown=True)

    def test_02_openapi_v2_covers_all_living_sol_and_track_eg_routes(self) -> None:
        spec = json.loads((ROOT / "docs" / "openapi_v2.json").read_text(encoding="utf-8"))
        paths = spec.get("paths", {})
        required = [
            "/api/v2/ships/{id}/atmosphere",
            "/api/v2/ships/{id}/atmosphere/ack",
            "/api/v2/ships/{id}/stealth",
            "/api/v2/factions/{faction_id}/amnesty",
            "/api/v2/career-opener",
            "/api/v2/career-opener/action",
            "/api/v2/uat/feedback",
            "/api/v2/uat/checklist",
            "/api/v2/uat/sessions",
            "/api/v2/ships/{id}/crew-ops",
            "/api/v2/ships/{id}/crew-ops/action",
            "/api/v2/stations/{id}/crew-pool",
            "/api/v2/companies",
            "/api/v2/companies/{company_id}",
            "/api/v2/companies/{company_id}/action",
            "/api/v2/passengers/services",
            "/api/v2/ships/{id}/passengers",
            "/api/v2/ships/{id}/passengers/action",
        ]
        for path in required:
            self.assertIn(path, paths, f"Missing OpenAPI v2 path: {path}")


@unittest.skipUnless(CHROME and GODOT, "Chrome/Chromium and native Godot required")
class Phase5InteractiveNativeAndChromeParityTests(unittest.IsolatedAsyncioTestCase):
    async def test_03_live_interactive_godot_android_mutations_reflected_in_chrome_and_mission_card(self) -> None:
        """Drive interactive SERVICE/CAREER/TRADE mutations directly from Native Godot/Android HUD, then prove Chrome & Active Mission Card parity."""
        with tempfile.TemporaryDirectory(prefix="p5_clients_") as tmp:
            folder = Path(tmp)
            db = folder / "phase5_parity.db"
            world, creds = create_ceres_universe(db, seed=5005, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            cap_id = creds["accounts"]["captain"]["account_id"]
            cap_tok = creds["accounts"]["captain"]["token"]
            cap_wid = world.trade.account_wallet_id(cap_id)
            world.trade.wallets[cap_wid]["balance_minor"] += 10_000 * CURRENCY_MINOR_PER_CR
            world.trade.wallets["wallet_mint_sink"]["balance_minor"] -= 10_000 * CURRENCY_MINOR_PER_CR
            world.scheduler.nodes["hesper_01"].engineering.reactor_wear = 0.28
            world.close(clean_shutdown=True)

            async with serve(db, rate=1) as (_, url, _):
                # 1. Run interactive Native Godot / Android mobile HUD test (mutates Phase 2, 3, and 4 directly from Godot buttons!)
                proc = await asyncio.create_subprocess_exec(
                    GODOT,
                    "--headless",
                    "--rendering-method",
                    "gl_compatibility",
                    "--path",
                    str(ROOT / "cockpit"),
                    "--script",
                    "res://tests/test_phase5_living_sol_interactive_ui.gd",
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
                    output, _ = await asyncio.wait_for(proc.communicate(), 40)
                finally:
                    if proc.returncode is None:
                        proc.kill()
                        await proc.wait()
                log = output.decode(errors="replace")
                self.assertEqual(proc.returncode, 0, log)
                self.assertNotIn("SCRIPT ERROR", log)
                self.assertIn("PHASE5_GODOT_SERVICE_OK", log)
                self.assertIn("PHASE5_GODOT_CAREER_OK", log)
                self.assertIn("PHASE5_GODOT_TRADE_OK", log)

                # 2. Verify authoritative Python REST state reflects all 3 Godot mutations
                c1, _, crew_res = await asyncio.to_thread(http_json, f"{url}/api/v2/ships/hesper_01/crew-ops", token=cap_tok)
                self.assertEqual(c1, 200, crew_res)
                self.assertEqual(len(crew_res["crew"]), 3, crew_res)
                self.assertTrue(any(o["subsystem"] == "reactor" for o in crew_res["work_orders"]), crew_res)

                c2, _, co_res = await asyncio.to_thread(http_json, f"{url}/api/v2/companies", token=cap_tok)
                self.assertEqual(c2, 200, co_res)
                self.assertTrue(any(co["name"] == "Sol Meridian Lines" for co in co_res["companies"]), co_res)

                c3, _, px_res = await asyncio.to_thread(http_json, f"{url}/api/v2/ships/hesper_01/passengers", token=cap_tok)
                self.assertEqual(c3, 200, px_res)
                self.assertEqual(px_res["boarded_pax"], 3, px_res)

                # 3. Open live Chrome /universe and confirm immediate parity including pinned Active Mission Card!
                async with chrome(CHROME, folder, "phase5-web") as browser:
                    await browser.navigate(f"{url}/universe#token={cap_tok}&ship=hesper_01")
                    await browser.text("#puMissionBadge", "ACTIVE MISSION · PASSENGER ROTATION")
                    await browser.text("#puMissionTitle", "Ceres Orbital Crew Rotation")
                    await browser.text("#puMissionPrimaryBtn", "PLOT COURSE TO DESTINATION")
                    await browser.text("#puCrewMaintSummary", "SOULS 7")
                    await browser.evaluate("document.querySelector('#puCompanyDetails').open = true")
                    await browser.text("#puCompanyReadout", "Sol Meridian Lines")
                    await browser.evaluate("document.querySelector('#puPassengersDetails').open = true")
                    await browser.text("#puPaxReadout", "3/4 occupied")


if __name__ == "__main__":
    unittest.main()
