"""Track G · F-03 verification: Stealth evasion, faction heat, port consequences, amnesty & blockade bonus (ADR-158)."""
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

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread, _http_json  # noqa: E402
from tools.tactical_browser_smoke import chrome as cdp_chrome  # noqa: E402


class TestF03RiskRewardAndConsequences(unittest.TestCase):
    def test_01_cold_evasion_distress_trap_pirate_slip_heat_dock_denial_and_amnesty(self) -> None:
        with tempfile.TemporaryDirectory(prefix="f03_sim_") as td:
            db = Path(td) / "f03.db"
            world, creds = create_ceres_universe(db, seed=5301)
            cap_id = creds["accounts"]["captain"]["account_id"]
            now_ns = int(world.runtime.clock.sim_time_ns)
            node = world.scheduler.nodes["hesper_01"]
            actor = world.runtime.registry.get("hesper_01").actor

            # 1. Customs inspection running HOT -> evade_cold fails (+25 heat, -2 standing, 150 Cr fine)
            node.engineering.radiator_deployed = True
            actor.radiator_deployed = True
            node.last_delivered_thrust_n = 5000.0
            actor.delivered_thrust_n = 5000.0
            h_hot = world.comms.trigger_encounter(
                ship_id="hesper_01", encounter_kind="CUSTOMS_INSPECTION",
                station_id="ceres_low_depot", now_ns=now_ns, respect_light_delay=False,
            )
            r_hot = world.comms.reply_to_hail(
                ship_id="hesper_01", hail_id=h_hot["hail"]["id"], choice_id="evade_cold",
                principal_id=cap_id, session="s1", now_ns=now_ns,
                trade=world.trade, combat=world.combat, runtime=world.runtime,
            )
            self.assertTrue(r_hot["ok"])
            self.assertFalse(r_hot["cold_matched"])
            self.assertEqual(r_hot["heat_delta"], 25)
            self.assertAlmostEqual(r_hot["fine_paid_cr"], 150.0, places=2)
            self.assertEqual(world.trade.get_port_consequence(cap_id, "ceres_low_depot")["port_status"], "WATCHLIST")
            self.assertEqual(world.trade.get_port_consequence(cap_id, "ceres_low_depot")["tariff_surcharge_pct"], 15)

            # 2. Customs inspection running COLD -> evade_cold succeeds with zero added heat/fine
            node.engineering.radiator_deployed = False
            actor.radiator_deployed = False
            node.last_delivered_thrust_n = 0.0
            actor.delivered_thrust_n = 0.0
            node.engineering.drive_temp_k = 400.0
            h_cold = world.comms.trigger_encounter(
                ship_id="hesper_01", encounter_kind="CUSTOMS_INSPECTION",
                station_id="ceres_low_depot", now_ns=now_ns + 1, respect_light_delay=False,
            )
            r_cold = world.comms.reply_to_hail(
                ship_id="hesper_01", hail_id=h_cold["hail"]["id"], choice_id="evade_cold",
                principal_id=cap_id, session="s1", now_ns=now_ns + 1,
                trade=world.trade, combat=world.combat, runtime=world.runtime,
            )
            self.assertTrue(r_cold["cold_matched"])
            self.assertEqual(r_cold["heat_delta"], 0)
            self.assertEqual(r_cold["fine_paid_cr"], 0.0)

            # 3. Distress beacon trap_scan (bait vs genuine) & salvage_vulture (+250 Cr, +25 heat)
            h_bait = world.comms.trigger_encounter(
                ship_id="hesper_01", encounter_kind="DISTRESS_BEACON",
                now_ns=now_ns + 2, respect_light_delay=False, metadata={"is_ambush_bait": True},
            )
            r_bait = world.comms.reply_to_hail(
                ship_id="hesper_01", hail_id=h_bait["hail"]["id"], choice_id="trap_scan",
                principal_id=cap_id, session="s1", now_ns=now_ns + 2,
                trade=world.trade, combat=world.combat, runtime=world.runtime,
            )
            self.assertEqual(r_bait["standing_faction"], "coalition_navy")
            self.assertEqual(r_bait["standing_delta"], 3)

            h_vult = world.comms.trigger_encounter(
                ship_id="hesper_01", encounter_kind="DISTRESS_BEACON",
                now_ns=now_ns + 3, respect_light_delay=False,
            )
            r_vult = world.comms.reply_to_hail(
                ship_id="hesper_01", hail_id=h_vult["hail"]["id"], choice_id="salvage_vulture",
                principal_id=cap_id, session="s1", now_ns=now_ns + 3,
                trade=world.trade, combat=world.combat, runtime=world.runtime,
            )
            self.assertAlmostEqual(r_vult["payout_cr"], 250.0, places=2)
            self.assertEqual(world.trade.get_faction_heat(cap_id, "ceres_combine"), 50)

            # 4. Push heat >= 60 -> DENIED dock refusal, then pay zero-sum amnesty -> CLEAR!
            world.trade.adjust_faction_heat(cap_id, "ceres_combine", 15)
            self.assertEqual(world.trade.get_port_consequence(cap_id, "ceres_low_depot")["port_status"], "DENIED")
            d_rej = world._on_manual_dock("hesper_01", "ceres_low_depot", "berth_alpha", cap_id, "s1")
            self.assertFalse(d_rej["ok"])
            self.assertEqual(d_rej["reason"], "port_access_denied_hostile_heat")

            # Blockade runner hazard bonus stays strictly zero-sum
            b_cr = world.trade.pay_blockade_hazard_bonus(
                account_id=cap_id, station_id="ceres_low_depot",
                base_reward_minor=100_000, running_cold=True, now_ns=now_ns + 4, ref_tag="f03",
            )
            self.assertAlmostEqual(b_cr, 150.0, places=2)

            # Reload persistence check for faction_heat
            world.close(clean_shutdown=True)
            w2 = open_ceres_universe(db, universe_id=world.runtime.universe_id)
            try:
                self.assertEqual(w2.trade.get_faction_heat(cap_id, "ceres_combine"), 65)
                am = w2.pay_faction_amnesty("ceres_combine", account_id=cap_id)
                self.assertTrue(am["ok"], am)
                self.assertEqual(am["heat"], 0)
                self.assertEqual(am["port_status"], "CLEAR")
                self.assertTrue(w2.trade.reconcile_ledger()["ok"])
            finally:
                w2.close(clean_shutdown=True)

    @unittest.skipUnless(
        bool(shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")),
        "Chrome/Chromium binary required for CDP stealth/amnesty verification",
    )
    def test_02_rest_stealth_amnesty_and_web_badge_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        assert chrome is not None
        with tempfile.TemporaryDirectory(prefix="f03_cdp_") as td:
            td_p = Path(td)
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(td_p / "fb")}):
                gw = _LiveGwThread(td_p / "f03_cdp.db", seed=5302)
                gw.start()
                try:
                    tok = gw.creds["accounts"]["captain"]["token"]
                    cap_id = gw.creds["accounts"]["captain"]["account_id"]
                    sc_h, hello = _http_json(f"{gw.url}/api/v2/hello")
                    self.assertEqual(sc_h, 200)
                    self.assertTrue(hello["server_capabilities"]["pu_stealth_and_consequences"])

                    gw.world.trade.adjust_faction_heat(cap_id, "ceres_combine", 30)
                    sc_s, st_doc = _http_json(
                        f"{gw.url}/api/v2/ships/hesper_01/stealth",
                        headers={"Authorization": f"Bearer {tok}"},
                    )
                    self.assertEqual(sc_s, 200)
                    self.assertEqual(st_doc["port"]["port_status"], "WATCHLIST")

                    async def _run_cdp() -> None:
                        async with cdp_chrome(chrome, td_p, "f03-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{gw.url}/universe#token={tok}&ship=hesper_01")
                            await browser.wait(
                                "document.getElementById('puPayAmnestyBtn') && !document.getElementById('puPayAmnestyBtn').hidden",
                                "WATCHLIST heat reveals PAY AMNESTY button",
                                timeout=12.0,
                            )

                            async def _eval_async(expr: str):
                                r = await browser.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
                                if "exceptionDetails" in r:
                                    raise RuntimeError(r["exceptionDetails"]["text"])
                                return r["result"].get("value")

                            res = await _eval_async("""(async () => {
                                const before = document.getElementById('puStealthPortBadge')?.textContent || '';
                                document.getElementById('puPayAmnestyBtn').click();
                                for (let i = 0; i < 30; i++) {
                                    if (document.getElementById('puPayAmnestyBtn')?.hidden) break;
                                    await new Promise(r => setTimeout(r, 150));
                                }
                                const after = document.getElementById('puStealthPortBadge')?.textContent || '';
                                const btnHidden = Boolean(document.getElementById('puPayAmnestyBtn')?.hidden);
                                return { before, after, btnHidden };
                            })()""")
                            self.assertIn("WATCHLIST", res["before"], res)
                            self.assertIn("CLEAR", res["after"], res)
                            self.assertTrue(res["btnHidden"], res)

                    asyncio.run(_run_cdp())
                finally:
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
