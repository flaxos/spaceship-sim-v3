"""Track G · F-02 verification: Cockpit atmosphere, radio chatter, Watch-Officer callouts & payoff cards (ADR-157)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe.ceres_world import create_ceres_universe  # noqa: E402
from flight_lab.universe.clock import NS_PER_SECOND  # noqa: E402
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

                    asyncio.run(_run_cdp())
                finally:
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
