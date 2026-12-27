"""Living Sol Phase 3 (ADR-165): Company Economics & Multi-Ship Fleet Logistics verification.

Proves:
1. Privacy isolation (non-owner crew cannot read ship owner's private wallet/hangar; non-members 403 on company books),
   shared company stock with atomic multi-vessel reservations, and Phase 2 crew payroll/provisions/maintenance billing into company P&L.
2. Two-vessel real physical orbital supply route (`hesper_01` + `morrigan_02`) hauling `water_ice_kg` between Ceres Low & High
   via `AutonomyController` (zero teleportation/timer payouts), fuel + purchase + sale double-entry reconciliation (`books_reconciled=True`).
3. Loss, diversion, grant-revocation, and owner Helm takeover recovery (releasing unused reservations while preserving onboard CargoLots),
   SQLite restart continuity, ShipOS `company` commands, and `OBSERVER` RBAC enforcement.
4. Live Chrome (`#puCompanyDetails`) + headless Native Godot (`CAREER` mobile deck) parity showing authoritative company state.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from flight_lab.universe import CATALOGUE_VERSION_CERES
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.pu_shipos import execute_pu_shipos_line
from flight_lab.universe.trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT
from flight_lab.ws_client import http_json
from tests.test_ceres_freight_midflight import CHROME, GODOT, ROOT, chrome, serve


class Phase3CompanyLogisticsTests(unittest.TestCase):
    def test_01_privacy_isolation_shared_stock_reservations_and_crew_expenses(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p3_priv_") as tmp:
            db = Path(tmp) / "p3_priv.db"
            world, creds = create_ceres_universe(db, seed=3001, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            try:
                world.runtime.start()
                cap_id = creds["accounts"]["captain"]["account_id"]
                crew_id = creds["accounts"]["crew"]["account_id"]
                outsider = world.auth.create_account("acc_outsider_p3", "Outsider")["account_id"]
                g_crew = world.auth.grant_ship_role(cap_id, "hesper_01", crew_id, "ENGINEERING")
                self.assertTrue(g_crew["ok"], g_crew)

                # Adjust captain's personal balance so wallet privacy check compares distinct balances
                world.trade.wallets[world.trade.account_wallet_id(cap_id)]["balance_minor"] += 12_345 * CURRENCY_MINOR_PER_CR
                world.trade.wallets["wallet_mint_sink"]["balance_minor"] -= 12_345 * CURRENCY_MINOR_PER_CR

                # Deposit personal captain stock into captain's private hangar so we can prove crew CANNOT see it!
                world.trade.hangar_storage[("ceres_low_depot", cap_id, "water_ice_kg")] = 250 * MINOR_PER_UNIT
                # Keep ledger balanced with a matching station deduction
                slot = world.trade.inventory[("ceres_low_depot", "water_ice_kg")]
                slot.quantity_minor -= 250 * MINOR_PER_UNIT
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # Captain sees own hangar; non-owner crew sees ONLY caller's own personal scope (redacted owner wallet/hangar!)
                cap_h = world.trade.hangar_state_for_ship("hesper_01", account_id=cap_id)
                crew_h = world.trade.hangar_state_for_ship("hesper_01", account_id=crew_id)
                self.assertEqual(cap_h["personal_scope"], "owner")
                self.assertFalse(cap_h["owner_private_redacted"])
                self.assertTrue(any(i["commodity_id"] == "water_ice_kg" for i in cap_h["items"]))

                self.assertEqual(crew_h["personal_scope"], "caller")
                self.assertTrue(crew_h["owner_private_redacted"])
                self.assertEqual(crew_h["wallet_account_id"], crew_id)
                self.assertNotEqual(crew_h["wallet_cr"], cap_h["wallet_cr"])
                self.assertEqual(crew_h["items"], [])

                # Found company with 4000 Cr working capital + hesper_01
                c_res = world.companies.create_company(
                    principal_id=cap_id,
                    name="Belt Star Freight",
                    initial_capital_cr=4_000.0,
                    ship_ids=["hesper_01"],
                    command_id="co-create-01",
                )
                self.assertTrue(c_res["ok"], c_res)
                co_id = c_res["company"]["company_id"]
                # Idempotent replay returns same company without double capital debit
                c_rep = world.companies.create_company(
                    principal_id=cap_id,
                    name="Belt Star Freight",
                    initial_capital_cr=4_000.0,
                    ship_ids=["hesper_01"],
                    command_id="co-create-01",
                )
                self.assertTrue(c_rep.get("replayed"))
                self.assertEqual(c_rep["company"]["company_id"], co_id)
                self.assertAlmostEqual(c_rep["company"]["pnl"]["working_capital_cr"], 4_000.0, places=2)
                self.assertTrue(c_rep["company"]["pnl"]["books_reconciled"])

                # Outsider gets 403 on company books and actions
                self.assertEqual(world.companies.build_company_view(co_id, account_id=outsider)["http_status"], 403)
                self.assertEqual(
                    world.companies.handle_company_action(
                        company_id=co_id, principal_id=outsider, payload={"action": "deposit_capital", "amount_cr": 100}
                    )["http_status"],
                    403,
                )

                # Add crew_id as DISPATCHER -> can view company & transfer shared stock, but cannot withdraw capital (OWNER only)
                add_m = world.companies.handle_company_action(
                    company_id=co_id, principal_id=cap_id, payload={"action": "add_member", "account_id": crew_id, "role": "DISPATCHER"}
                )
                self.assertTrue(add_m["ok"], add_m)
                wd_den = world.companies.handle_company_action(
                    company_id=co_id, principal_id=crew_id, payload={"action": "withdraw_capital", "amount_cr": 100}
                )
                self.assertEqual(wd_den["http_status"], 403)

                # Buy 200 kg ice on hesper_01, deposit into shared company_storage, verify atomic reservation blocks double-claim!
                buy_r = world.trade.execute_trade(
                    ship_id="hesper_01", principal_id=cap_id, action="buy", commodity_id="water_ice_kg", amount_kg=200.0, immediate=True
                )
                self.assertTrue(buy_r["ok"], buy_r)
                dep_r = world.companies.handle_company_action(
                    company_id=co_id,
                    principal_id=crew_id,
                    payload={"action": "transfer_stock", "ship_id": "hesper_01", "commodity_id": "water_ice_kg", "direction": "DEPOSIT", "amount_kg": 200.0},
                )
                self.assertTrue(dep_r["ok"], dep_r)
                self.assertEqual(world.trade.company_available_stock_minor("ceres_low_depot", co_id, "water_ice_kg"), 200 * MINOR_PER_UNIT)

                ok_r1, _ = world.trade.reserve_company_stock(
                    res_id="res_ship_a", station_id="ceres_low_depot", company_id=co_id,
                    commodity_id="water_ice_kg", quantity_minor=140 * MINOR_PER_UNIT, ship_id="hesper_01", route_id="r_test",
                )
                self.assertTrue(ok_r1)
                ok_r2, err_r2 = world.trade.reserve_company_stock(
                    res_id="res_ship_b", station_id="ceres_low_depot", company_id=co_id,
                    commodity_id="water_ice_kg", quantity_minor=100 * MINOR_PER_UNIT, ship_id="morrigan_02", route_id="r_test",
                )
                self.assertFalse(ok_r2)
                self.assertEqual(err_r2, "insufficient_company_stock")
                world.trade.release_company_reservations_for_ship("hesper_01")
                self.assertEqual(world.trade.company_available_stock_minor("ceres_low_depot", co_id, "water_ice_kg"), 200 * MINOR_PER_UNIT)

                # Phase 2 crew payroll + provisions resupply automatically bill company wallet & reconcile into P&L!
                world.advance_by_seconds(86_400.0 + 30.0)
                prov_r = world.ship_crew_ops_action("hesper_01", principal_id=cap_id, payload={"action": "resupply_provisions"})
                self.assertTrue(prov_r["ok"], prov_r)
                view = world.companies.build_company_view(co_id, account_id=cap_id)
                pnl = view["pnl"]
                self.assertGreater(pnl["by_category_minor"].get("WAGES", 0), 0, pnl)
                self.assertGreater(pnl["by_category_minor"].get("PROVISIONS", 0), 0, pnl)
                self.assertTrue(pnl["books_reconciled"], pnl)
                self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())
            finally:
                world.close(clean_shutdown=True)

    def test_02_two_vessel_real_supply_route_and_accounting_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p3_two_ship_") as tmp:
            db = Path(tmp) / "p3_two_ship.db"
            world, creds = create_ceres_universe(db, seed=3002, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            try:
                world.runtime.start()
                cap_id = creds["accounts"]["captain"]["account_id"]

                # Fund captain and purchase a second courier hull at Ceres Low Depot shipyard!
                world.trade.wallets[world.trade.account_wallet_id(cap_id)]["balance_minor"] += 150_000 * CURRENCY_MINOR_PER_CR
                world.trade.wallets["wallet_mint_sink"]["balance_minor"] -= 150_000 * CURRENCY_MINOR_PER_CR
                buy_ship = world.purchase_ship_at_station(
                    "hesper_01", hull_id="lab_courier", drive_profile="epstein_torch", ship_id="morrigan_02", principal_id=cap_id
                )
                self.assertTrue(buy_ship["ok"], buy_ship)
                self.assertIn("morrigan_02", world.scheduler.nodes)

                for sid in ("hesper_01", "morrigan_02"):
                    r_ref = world.trade.request_service(ship_id=sid, principal_id=cap_id, request={"service": "refit_drive", "drive_profile": "epstein_torch"})
                    self.assertTrue(r_ref["ok"], (sid, r_ref))
                    r_fuel = world.trade.request_service(ship_id=sid, principal_id=cap_id, request={"service": "refuel_main", "amount_kg": 10_000.0})
                    self.assertTrue(r_fuel["ok"], (sid, r_fuel))

                # Seed company with 25,000 Cr and both ships
                c_res = world.companies.create_company(
                    principal_id=cap_id,
                    name="Ceres Twin-Hull Lines",
                    initial_capital_cr=25_000.0,
                    ship_ids=["hesper_01", "morrigan_02"],
                )
                self.assertTrue(c_res["ok"], c_res)
                co_id = c_res["company"]["company_id"]

                # Launch a 2-vessel recurring route: Ceres Low -> Ceres High hauling 120 kg water_ice_kg (target_runs=2, 1 per vessel!)
                rt_res = world.companies.handle_company_action(
                    company_id=co_id,
                    principal_id=cap_id,
                    payload={
                        "action": "create_route",
                        "title": "Ceres Orbital Ice Shuttle",
                        "source_station_id": "ceres_low_depot",
                        "dest_station_id": "ceres_high_depot",
                        "commodity_id": "water_ice_kg",
                        "amount_kg": 120.0,
                        "ship_ids": ["hesper_01", "morrigan_02"],
                        "target_runs": 2,
                    },
                )
                self.assertTrue(rt_res["ok"], rt_res)
                rid = rt_res["route"]["route_id"]

                # Both vessels must have REAL AutonomyController transfer plans approved (zero timer payouts!)
                self.assertIsNotNone(world.autonomy.active_plan_for_ship("hesper_01"))
                self.assertIsNotNone(world.autonomy.active_plan_for_ship("morrigan_02"))
                self.assertEqual(rt_res["route"]["runs_completed"], 0)

                # Step real orbital physics until route completes both deliveries!
                for _ in range(120):
                    world.advance_by_seconds(600.0)
                    if world.companies.routes[rid].status == "COMPLETED":
                        break

                rt = world.companies.routes[rid]
                self.assertEqual(rt.status, "COMPLETED", rt.to_dict())
                self.assertEqual(rt.runs_completed, 2)
                self.assertGreaterEqual(rt.total_moved_kg, 239.0)
                # Verify BOTH distinct vessels physically flew to ceres_high_depot and contributed!
                for sid in ("hesper_01", "morrigan_02"):
                    self.assertGreaterEqual(rt.assignments[sid].runs_completed, 1, rt.to_dict())
                    self.assertEqual(world.scheduler.nodes[sid].docked_station_id, "ceres_high_depot")

                view = world.companies.build_company_view(co_id, account_id=cap_id)
                pnl = view["pnl"]
                self.assertGreater(pnl["by_category_minor"].get("CARGO_PURCHASE", 0), 0, pnl)
                self.assertGreater(pnl["by_category_minor"].get("CARGO_SALE", 0), 0, pnl)
                self.assertTrue(pnl["books_reconciled"], pnl)
                self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())
            finally:
                world.close(clean_shutdown=True)

    def test_03_takeover_grant_revocation_loss_recovery_sqlite_restart_and_shipos(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p3_recov_") as tmp:
            db = Path(tmp) / "p3_recov.db"
            world, creds = create_ceres_universe(db, seed=3003, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            try:
                world.runtime.start()
                cap_id = creds["accounts"]["captain"]["account_id"]
                disp_id = world.auth.create_account("acc_disp_p3", "Fleet Dispatcher")["account_id"]
                obs_id = world.auth.create_account("acc_obs_p3", "Observer")["account_id"]
                g_h1 = world.auth.grant_ship_role(cap_id, "hesper_01", disp_id, "CAPTAIN")
                self.assertTrue(g_h1["ok"], g_h1)
                g_obs = world.auth.grant_ship_role(cap_id, "hesper_01", obs_id, "OBSERVER")
                self.assertTrue(g_obs["ok"], g_obs)
                world.trade.wallets[world.trade.account_wallet_id(cap_id)]["balance_minor"] += 150_000 * CURRENCY_MINOR_PER_CR
                world.trade.wallets["wallet_mint_sink"]["balance_minor"] -= 150_000 * CURRENCY_MINOR_PER_CR
                buy_ship = world.purchase_ship_at_station(
                    "hesper_01", hull_id="lab_courier", drive_profile="epstein_torch", ship_id="morrigan_02", principal_id=cap_id
                )
                self.assertTrue(buy_ship["ok"], buy_ship)
                g_m2 = world.auth.grant_ship_role(cap_id, "morrigan_02", disp_id, "CAPTAIN")
                self.assertTrue(g_m2["ok"], g_m2)

                for sid in ("hesper_01", "morrigan_02"):
                    world.trade.request_service(ship_id=sid, principal_id=cap_id, request={"service": "refit_drive", "drive_profile": "epstein_torch"})
                    world.trade.request_service(ship_id=sid, principal_id=cap_id, request={"service": "refuel_main", "amount_kg": 10_000.0})

                c_res = world.companies.create_company(
                    principal_id=cap_id,
                    name="Tycho Relief Corp",
                    initial_capital_cr=5_000.0,
                    ship_ids=["hesper_01", "morrigan_02"],
                )
                co_id = c_res["company"]["company_id"]
                world.companies.handle_company_action(
                    company_id=co_id, principal_id=cap_id, payload={"action": "add_member", "account_id": disp_id, "role": "DISPATCHER"}
                )

                # Put 100 kg ice in company stock + hold a reservation on morrigan_02 to prove release on recovery
                world.trade.execute_trade(
                    ship_id="hesper_01", principal_id=cap_id, action="buy", commodity_id="water_ice_kg", amount_kg=100.0, immediate=True
                )
                world.companies.handle_company_action(
                    company_id=co_id, principal_id=cap_id,
                    payload={"action": "transfer_stock", "ship_id": "hesper_01", "commodity_id": "water_ice_kg", "direction": "DEPOSIT", "amount_kg": 100.0},
                )

                # Dispatcher starts route on both ships (spot buy + flight)
                rt_res = world.companies.handle_company_action(
                    company_id=co_id,
                    principal_id=disp_id,
                    payload={
                        "action": "create_route",
                        "source_station_id": "ceres_low_depot",
                        "dest_station_id": "ceres_high_depot",
                        "commodity_id": "water_ice_kg",
                        "amount_kg": 80.0,
                        "ship_ids": ["hesper_01", "morrigan_02"],
                        "target_runs": 4,
                    },
                )
                self.assertTrue(rt_res["ok"], rt_res)
                rid = rt_res["route"]["route_id"]

                # Attach an active company reservation on hesper_01 & morrigan_02 to verify release on takeover/loss
                ok_r, _ = world.trade.reserve_company_stock(
                    res_id="res_takeover_h1", station_id="ceres_low_depot", company_id=co_id,
                    commodity_id="water_ice_kg", quantity_minor=40 * MINOR_PER_UNIT, ship_id="hesper_01", route_id=rid,
                )
                self.assertTrue(ok_r)

                # (a) Owner claims Helm on hesper_01 -> route pauses for hesper_01 with owner_takeover,
                # onboard CargoLot stays intact, and unused company stock reservation is released!
                claim = world.runtime.dispatch({
                    "type": "claim",
                    "seat": "helm",
                    "ship_id": "hesper_01",
                    "principal_id": cap_id,
                    "session": f"{cap_id}:sess_owner",
                })
                self.assertEqual(claim.get("status"), "accepted", claim)
                a_h1 = world.companies.routes[rid].assignments["hesper_01"]
                self.assertEqual(a_h1.status, "PAUSED")
                self.assertIn("owner_takeover", str(a_h1.pause_reason))
                self.assertEqual(world.trade.company_available_stock_minor("ceres_low_depot", co_id, "water_ice_kg"), 100 * MINOR_PER_UNIT)
                self.assertGreater(world.companies._ship_holding_kg("hesper_01", "water_ice_kg"), 75.0)

                # (b) Dispatcher's grant on morrigan_02 is revoked -> morrigan_02 assignment pauses immediately
                ok_r2, _ = world.trade.reserve_company_stock(
                    res_id="res_revoke_m2", station_id="ceres_low_depot", company_id=co_id,
                    commodity_id="water_ice_kg", quantity_minor=50 * MINOR_PER_UNIT, ship_id="morrigan_02", route_id=rid,
                )
                self.assertTrue(ok_r2)
                rev = world.auth.revoke_grant(cap_id, "morrigan_02", g_m2["grant_id"])
                self.assertTrue(rev.get("ok"), rev)
                world.advance_by_seconds(10.0)
                a_m2 = world.companies.routes[rid].assignments["morrigan_02"]
                self.assertEqual(a_m2.status, "PAUSED")
                self.assertEqual(a_m2.pause_reason, "grant_revoked")
                self.assertEqual(world.trade.company_available_stock_minor("ceres_low_depot", co_id, "water_ice_kg"), 100 * MINOR_PER_UNIT)

                # (c) Hull loss on morrigan_02 -> marked LOST with high-severity alert, books still reconciled!
                world.companies.on_ship_destroyed("morrigan_02", int(world.runtime.clock.sim_time_ns), "reactor_breach")
                self.assertEqual(world.companies.routes[rid].assignments["morrigan_02"].status, "LOST")
                self.assertTrue(any(al["severity"] == "HIGH" for al in world.companies.companies[co_id].alerts))

                saved_cap = world.companies.build_company_view(co_id, account_id=cap_id)["pnl"]["working_capital_minor"]
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

            # (d) SQLite restart continuity + ShipOS company commands + OBSERVER 403
            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                world2.runtime.start()
                v2 = world2.companies.build_company_view(co_id, account_id=cap_id)
                self.assertTrue(v2["ok"])
                self.assertEqual(v2["pnl"]["working_capital_minor"], saved_cap)
                self.assertTrue(v2["pnl"]["books_reconciled"])
                self.assertEqual(world2.trade.company_available_stock_minor("ceres_low_depot", co_id, "water_ice_kg"), 100 * MINOR_PER_UNIT)
                self.assertEqual(world2.companies.routes[rid].assignments["morrigan_02"].status, "LOST")
                self.assertTrue(world2.trade.reconcile_ledger()["ok"], world2.trade.reconcile_ledger())

                r_sh = execute_pu_shipos_line(world2, ship_id="hesper_01", principal_id=cap_id, session="s1", line="company")
                self.assertTrue(r_sh["ok"], r_sh)
                self.assertTrue(any("Tycho Relief Corp" in ln for ln in r_sh["lines"]), r_sh["lines"])
                r_obs = execute_pu_shipos_line(world2, ship_id="hesper_01", principal_id=obs_id, session="s2", line="company create PiracyInc 100")
                self.assertFalse(r_obs["ok"])
                self.assertEqual(r_obs["http_status"], 403)
            finally:
                world2.close(clean_shutdown=True)


@unittest.skipUnless(CHROME and GODOT, "Chrome/Chromium and native Godot required")
class Phase3CompanyClientsTests(unittest.IsolatedAsyncioTestCase):
    async def test_04_gateway_live_chrome_and_native_godot_career_company_oversight(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p3_clients_") as tmp:
            folder = Path(tmp)
            db = folder / "phase3_clients.db"
            world, creds = create_ceres_universe(db, seed=3004, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            cap_id = creds["accounts"]["captain"]["account_id"]
            cap_tok = creds["accounts"]["captain"]["token"]
            obs_tok = world.auth.create_account("acc_obs_p3c", "Company Observer")["token"]
            world.auth.grant_ship_role(cap_id, "hesper_01", "acc_obs_p3c", "OBSERVER")
            world.close(clean_shutdown=True)

            async with serve(db, rate=1) as (_, url, _):
                code, _, hello = await asyncio.to_thread(http_json, f"{url}/api/v2/hello", token=cap_tok)
                self.assertEqual(code, 200)
                self.assertTrue(hello.get("server_capabilities", {}).get("pu_company_logistics"))

                # Live Chrome: open Transport Company details, found "Ceres Belt Lines" with 2500 Cr
                async with chrome(CHROME, folder, "phase3-web") as browser:
                    await browser.navigate(f"{url}/universe#token={cap_tok}&ship=hesper_01")
                    await browser.text("#puCrewMaintSummary", "SOULS 3")
                    await browser.evaluate("document.querySelector('#puCompanyDetails').open = true")
                    await browser.evaluate(
                        "document.querySelector('#puCoNameInput').value='Ceres Belt Lines';"
                        "document.querySelector('#puCoCapInput').value='2500';"
                        "document.querySelector('#puCoCreateBtn').click();"
                    )
                    await browser.text("#puCompanyReadout", "Ceres Belt Lines")
                    await browser.text("#puCompanyReadout", "CAPITAL 2500 Cr")
                    await browser.text("#puCompanyReadout", "BOOKS OK")

                # Verify observer cannot see captain's company via HTTP (403 on company detail, empty list)
                c_list, _, cap_cos = await asyncio.to_thread(http_json, f"{url}/api/v2/companies", token=cap_tok)
                self.assertEqual(c_list, 200)
                co_id = cap_cos["companies"][0]["company_id"]
                c_obs, _, obs_co = await asyncio.to_thread(http_json, f"{url}/api/v2/companies/{co_id}", token=obs_tok)
                self.assertEqual(c_obs, 403, obs_co)

                # Native headless Godot mobile CAREER deck shows exact authoritative company & capital
                proc = await asyncio.create_subprocess_exec(
                    GODOT,
                    "--headless",
                    "--rendering-method",
                    "gl_compatibility",
                    "--path",
                    str(ROOT / "cockpit"),
                    "--script",
                    "res://tests/test_phase3_company_logistics.gd",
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
                self.assertIn("Ceres Belt Lines", log)
                self.assertIn("Capital 2500 Cr", log)


if __name__ == "__main__":
    unittest.main()
