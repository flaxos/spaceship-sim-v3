"""Track G · F-02 verification: Cockpit atmosphere, radio chatter, Watch-Officer callouts & payoff cards (ADR-157)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe  # noqa: E402
from flight_lab.universe.clock import NS_PER_SECOND  # noqa: E402
from flight_lab.universe.gateway_v2 import PersistentApiGateway  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread, _http_json  # noqa: E402
from tools.tactical_browser_smoke import chrome as cdp_chrome  # noqa: E402


class TestF02AtmosphereAndPayoff(unittest.TestCase):
    def test_01_chatter_cooldown_watch_officer_callouts_and_payoff_ack(self) -> None:
        with tempfile.TemporaryDirectory(prefix="f02_sim_") as td:
            world, creds = create_ceres_universe(Path(td) / "f02.db", seed=5201)
            try:
                cap_id = creds["accounts"]["captain"]["account_id"]
                t0 = int(world.runtime.clock.sim_time_ns)
                s1 = world.get_ship_atmosphere("hesper_01")
                self.assertTrue(s1["ok"])
                self.assertEqual(len(s1["chatter"]), 1)
                self.assertTrue(s1["ticker"])

                # Cooldown prevents spam within 45 sim-seconds
                world.runtime.clock.sim_time_ns = t0 + 10 * NS_PER_SECOND
                s2 = world.get_ship_atmosphere("hesper_01")
                self.assertEqual(len(s2["chatter"]), 1)

                # After 46 s new contextual line emits
                world.runtime.clock.sim_time_ns = t0 + 46 * NS_PER_SECOND
                s3 = world.get_ship_atmosphere("hesper_01")
                self.assertEqual(len(s3["chatter"]), 2)

                # Low fuel & high heatsink trigger Watch-Officer callouts
                eng = world.scheduler.nodes["hesper_01"].engineering
                eng.main_fuel_kg = eng.main_fuel_cap_kg * 0.12
                eng.drive_temp_k = 1050.0
                s4 = world.get_ship_atmosphere("hesper_01")
                officers = [c["officer"] for c in s4["callouts"]]
                self.assertIn("ENGINEER", officers)
                self.assertGreaterEqual(len(s4["callouts"]), 2)

                # Story arc claim emits PAYDAY card; ack dismisses it
                world.start_story_arc("arc_ceres_water_compact", account_id=cap_id, ship_id="hesper_01")
                world.claim_story_arc_chapter("arc_ceres_water_compact", account_id=cap_id, ship_id="hesper_01")
                s5 = world.get_ship_atmosphere("hesper_01")
                self.assertIsNotNone(s5["latest_payoff"])
                self.assertEqual(s5["latest_payoff"]["kind"], "PAYDAY")
                cid = s5["latest_payoff"]["card_id"]
                world.ack_ship_payoff("hesper_01", cid)
                s6 = world.get_ship_atmosphere("hesper_01")
                self.assertIsNone(s6["latest_payoff"])
            finally:
                world.close(clean_shutdown=True)

    def _fly_ceres_freight(self, world, ship, account, contract):
        self.assertTrue(world.trade.accept_contract(
            contract_id=contract, ship_id=ship, principal_id=account,
        )["ok"])
        self.assertTrue(world.trade.execute_trade(
            action="load_contract", contract_id=contract, ship_id=ship, principal_id=account,
        )["ok"])
        world.advance_by_seconds(60)
        self.assertIsNone(world.get_ship_atmosphere(ship)["latest_payoff"])
        result = world.autonomy.request_transfer_plans(
            ship_id=ship, principal_id=account, request={"dest_station_id": "ceres_high_depot"},
        )
        plan = next(c for c in result["candidates"] if c["profile_name"] == "BALANCED")
        self.assertTrue(world.autonomy.approve_plan(
            plan["plan_id"], account, {"candidate_hash": plan["candidate_hash"]},
        )["ok"])
        for _ in range(40):
            world.advance_by_seconds(60)
            if world.scheduler.nodes[ship].docked_station_id == "ceres_high_depot":
                break
        self.assertEqual(world.scheduler.nodes[ship].docked_station_id, "ceres_high_depot")

    @unittest.skipUnless(shutil.which("godot"), "Godot required for native mobile continuity")
    def test_mobile_rejoins_ceres_freight_at_the_delivery_berth(self) -> None:
        async def run(db: Path) -> None:
            world, creds = create_ceres_universe(db, starter_drive="epstein_torch")
            gateway = PersistentApiGateway(
                world.runtime, world.store, world.auth, world.catalogue, port=0,
                service_handler=world.services,
                autonomy_handler=world.autonomy,
            )
            try:
                world.runtime.start()
                self._fly_ceres_freight(world, "hesper_01", "acc_captain", "ctr_ceres_water_01")
                host, port = await gateway.start()
                env = dict(os.environ, XDG_DATA_HOME=str(db.parent / "godot"),
                           SSV3_TEST_PU_URL=f"http://{host}:{port}",
                           SSV3_TEST_PU_TOKEN=creds["accounts"]["captain"]["token"])
                proc = await asyncio.create_subprocess_exec(
                    shutil.which("godot"), "--headless", "--rendering-method", "gl_compatibility",
                    "--path", str(ROOT / "cockpit"), "--script",
                    "res://tests/test_mobile_freight_rejoin.gd", "--", "--mobile-ui", "1",
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env,
                )

                async def tick() -> None:
                    while True:
                        await asyncio.sleep(0.1)
                        world.advance_by_seconds(0.5)

                ticking = asyncio.create_task(tick())
                try:
                    output, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
                finally:
                    ticking.cancel()
                    await asyncio.gather(ticking, return_exceptions=True)
                    if proc.returncode is None:
                        proc.kill()
                        await proc.wait()
                log = output.decode(errors="replace")
                self.assertEqual(proc.returncode, 0, log)
                self.assertNotIn("SCRIPT ERROR", log)
                self.assertNotIn("String formatting error", log)
                self.assertIn("MOBILE FREIGHT REJOIN PASS", log)
            finally:
                await gateway.close()
                world.close(clean_shutdown=True)

        with tempfile.TemporaryDirectory(prefix="f02_mobile_rejoin_") as tmp:
            asyncio.run(run(Path(tmp) / "world.db"))

    def test_freight_payday_follows_settlement_once_across_reload(self) -> None:
        ship, account, contract = "hesper_01", "acc_captain", "ctr_ceres_water_01"
        with tempfile.TemporaryDirectory(prefix="f02_freight_") as td:
            path = Path(td) / "world.db"
            world, _ = create_ceres_universe(path, starter_drive="epstein_torch")
            try:
                world.runtime.start()
                self._fly_ceres_freight(world, ship, account, contract)
                arrival = world.get_ship_atmosphere(ship)["latest_payoff"]
                self.assertEqual(arrival["kind"], "ARRIVAL")
                self.assertIn("Ceres High Depot", arrival["title"])

                unload = dict(action="deliver_contract", contract_id=contract, ship_id=ship,
                              principal_id=account, command_id="delivery")
                delivery = world.trade.execute_trade(**unload)
                self.assertTrue(delivery["ok"], delivery)
                world.advance_by_seconds(1)
                self.assertGreater(world.trade.contracts[contract].delivered_minor, 0)
                self.assertEqual(world.get_ship_atmosphere(ship)["latest_payoff"]["card_id"], arrival["card_id"])
            finally:
                world.close(clean_shutdown=True)

            world = open_ceres_universe(path)
            try:
                world.runtime.start()
                self.assertEqual(world.trade.execute_trade(**unload)["transfer"], delivery["transfer"])
                world.advance_by_seconds(60)
                payoff = world.get_ship_atmosphere(ship)["latest_payoff"]
                self.assertEqual(payoff["kind"], "PAYDAY")
                self.assertEqual(payoff["metrics"], [{"label": "PAYOUT", "value": "+2200.00 Cr"}])
                self.assertEqual(world.trade.execute_trade(**unload)["transfer"], delivery["transfer"])
                world.advance_by_seconds(60)
                cards = world.get_ship_atmosphere(ship)["payoff_cards"]
                self.assertEqual([card["card_id"] for card in cards if card["kind"] == "PAYDAY"], [payoff["card_id"]])
                payouts = [row["amount_minor"] for row in world.trade.money_ledger
                           if row["reason"] == f"contract_payout:{contract}"]
                self.assertEqual(payouts, [220_000])
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

            world = open_ceres_universe(path)
            try:
                world.runtime.start()
                self.assertEqual(world.trade.execute_trade(**unload)["transfer"], delivery["transfer"])
                world.advance_by_seconds(60)
                # Cockpit cards are session feedback. Replaying an already paid
                # delivery after reconnect must not create another card or payout.
                self.assertIsNone(world.get_ship_atmosphere(ship)["latest_payoff"])
                payouts = [row["amount_minor"] for row in world.trade.money_ledger
                           if row["reason"] == f"contract_payout:{contract}"]
                self.assertEqual(payouts, [220_000])
                self.assertEqual(sum(r["contract_id"] == contract for r in world.trade.custody_receipts.values()), 1)
            finally:
                world.close(clean_shutdown=True)

    @unittest.skipUnless(
        bool(shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")),
        "Chrome/Chromium binary required for CDP atmosphere verification",
    )
    def test_02_fow_isolation_and_web_radio_ticker_payoff_card_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        assert chrome is not None
        with tempfile.TemporaryDirectory(prefix="f02_cdp_") as td:
            td_p = Path(td)
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(td_p / "fb")}):
                gw = _LiveGwThread(td_p / "f02_cdp.db", seed=5202)
                gw.start()
                try:
                    tok = gw.creds["accounts"]["captain"]["token"]
                    # Capabilities advertise pu_atmosphere
                    sc_h, hello = _http_json(f"{gw.url}/api/v2/hello")
                    self.assertEqual(sc_h, 200)
                    self.assertTrue(hello["server_capabilities"]["pu_atmosphere"])

                    # Unauthorized / unknown ship returns 404 (FoW isolation)
                    sc_404, _ = _http_json(
                        f"{gw.url}/api/v2/ships/npc_hidden_99/atmosphere",
                        headers={"Authorization": f"Bearer {tok}"},
                    )
                    self.assertEqual(sc_404, 404)

                    # Claim starter story chapter via REST to emit a real PAYDAY card
                    sc_sa, _ = _http_json(
                        f"{gw.url}/api/v2/story-arcs/arc_ceres_water_compact/start",
                        method="POST",
                        headers={"Authorization": f"Bearer {tok}"},
                        body={"ship_id": "hesper_01"},
                    )
                    self.assertEqual(sc_sa, 200)
                    sc_cl, _ = _http_json(
                        f"{gw.url}/api/v2/story-arcs/arc_ceres_water_compact/claim",
                        method="POST",
                        headers={"Authorization": f"Bearer {tok}"},
                        body={"ship_id": "hesper_01"},
                    )
                    self.assertEqual(sc_cl, 200)

                    async def _run_cdp() -> None:
                        async with cdp_chrome(chrome, td_p, "f02-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{gw.url}/universe#token={tok}&ship=hesper_01")
                            await browser.wait(
                                "document.getElementById('puPayoffCard') && !document.getElementById('puPayoffCard').hidden",
                                "Web /universe displays PAYDAY payoff card",
                                timeout=12.0,
                            )

                            async def _eval_async(expr: str):
                                r = await browser.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
                                if "exceptionDetails" in r:
                                    raise RuntimeError(r["exceptionDetails"]["text"])
                                return r["result"].get("value")

                            res = await _eval_async("""(async () => {
                                const ticker = document.getElementById('puRadioTicker')?.textContent || '';
                                const kind = document.getElementById('puPayoffKind')?.textContent || '';
                                const title = document.getElementById('puPayoffTitle')?.textContent || '';
                                document.getElementById('puPayoffDismissBtn').click();
                                await new Promise(r => setTimeout(r, 350));
                                const hiddenAfter = Boolean(document.getElementById('puPayoffCard')?.hidden);
                                return { ticker, kind, title, hiddenAfter };
                            })()""")
                            self.assertNotIn("Standing by", res["ticker"], res)
                            self.assertEqual(res["kind"], "PAYDAY", res)
                            self.assertTrue(res["title"], res)
                            self.assertTrue(res["hiddenAfter"], res)
                            self.assertFalse([err for err in browser.errors if "renderAtmosphere" in err], browser.errors)

                    asyncio.run(_run_cdp())
                finally:
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
