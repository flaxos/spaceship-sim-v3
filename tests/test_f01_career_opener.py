"""Track G · F-01 verification: First-15-Minutes PU Career Opener (ADR-156)."""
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
from flight_lab.universe.trade import FreightContract, TransferJob  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread, _http_json  # noqa: E402
from tools.tactical_browser_smoke import chrome as cdp_chrome  # noqa: E402


class TestF01CareerOpener(unittest.TestCase):
    def test_01_five_beat_sticky_progression_zero_sum_bonus_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="f01_sim_") as td:
            db = Path(td) / "f01.db"
            world, creds = create_ceres_universe(db, seed=5101)
            cap_id = creds["accounts"]["captain"]["account_id"]

            # Initial state: docked at ceres_low_depot with 0/5 beats complete
            st0 = world.get_career_opener("hesper_01", account_id=cap_id)
            self.assertTrue(st0["ok"])
            self.assertEqual(st0["completed_count"], 0)
            self.assertEqual(st0["total_steps"], 5)
            self.assertFalse(st0["completed"])
            self.assertEqual(st0["current_step"]["step_id"], "undock")

            # Incomplete claim returns 409
            blk = world.career_opener_action("claim_bonus", account_id=cap_id, ship_id="hesper_01")
            self.assertFalse(blk["ok"])
            self.assertEqual(blk["http_status"], 409)
            self.assertEqual(blk["reason"], "opener_incomplete")

            # Beat 1 & 2: move ship to ceres_high_depot (satisfies undock + flip_burn)
            node = world.scheduler.nodes["hesper_01"]
            node.docked_station_id = "ceres_high_depot"
            st1 = world.get_career_opener("hesper_01", account_id=cap_id)
            self.assertEqual(st1["completed_count"], 2, st1)
            self.assertEqual(st1["current_step"]["step_id"], "paid_delivery")

            # Return to ceres_low_depot -> beats 1 & 2 MUST stay sticky!
            node.docked_station_id = "ceres_low_depot"
            st_sticky = world.get_career_opener("hesper_01", account_id=cap_id)
            self.assertEqual(st_sticky["completed_count"], 2)

            # Beat 3: completed freight contract
            world.trade.contracts["ctr_f01"] = FreightContract(
                contract_id="ctr_f01",
                title="Starter Run",
                source_station_id="ceres_low_depot",
                dest_station_id="ceres_high_depot",
                commodity_id="water_ice_kg",
                quantity_minor=10,
                reward_minor=500,
                deadline_ns=int(world.runtime.clock.sim_time_ns) + 10_000_000_000,
                assigned_ship_id="hesper_01",
                assigned_account_id=cap_id,
                status="COMPLETED",
            )
            # Beat 4: refuel job moved_minor > 0
            world.trade.transfer_jobs["job_f01_refuel"] = TransferJob(
                transfer_id="job_f01_refuel",
                ship_id="hesper_01",
                station_id="ceres_low_depot",
                berth_id="berth_alpha",
                direction="LOAD",
                commodity_id="main_fuel_kg",
                service_kind="REFUEL",
                target_minor=50,
                moved_minor=50,
                unit_price_minor=10,
                rate_minor_s=10.0,
                status="COMPLETED",
            )
            # Beat 5: resolve a comms hail
            h_res = world.comms.trigger_encounter(
                ship_id="hesper_01",
                encounter_kind="DISTRESS_BEACON",
                now_ns=int(world.runtime.clock.sim_time_ns),
                respect_light_delay=False,
            )
            rep = world.comms.reply_to_hail(
                ship_id="hesper_01",
                hail_id=h_res["hail"]["id"],
                choice_id="relay_patrol",
                principal_id=cap_id,
                session="s_f01",
                now_ns=int(world.runtime.clock.sim_time_ns),
                trade=world.trade,
                combat=world.combat,
                runtime=world.runtime,
            )
            self.assertTrue(rep["ok"], rep)

            st_all = world.get_career_opener("hesper_01", account_id=cap_id)
            self.assertTrue(st_all["completed"], st_all)
            self.assertEqual(st_all["completed_count"], 5)

            # Claim graduation bonus (+500 Cr zero-sum, +5 ceres_combine standing)
            cl = world.career_opener_action("claim_bonus", account_id=cap_id, ship_id="hesper_01")
            self.assertTrue(cl["ok"], cl)
            self.assertAlmostEqual(cl["paid_cr"], 500.0, places=2)
            self.assertEqual(cl["standing_pts"], 5)
            self.assertTrue(cl["bonus_claimed"])
            self.assertTrue(world.trade.reconcile_ledger()["ok"])

            # Double-claim blocked (409)
            cl2 = world.career_opener_action("claim_bonus", account_id=cap_id, ship_id="hesper_01")
            self.assertFalse(cl2["ok"])
            self.assertEqual(cl2["http_status"], 409)
            self.assertEqual(cl2["reason"], "bonus_already_claimed")

            # Dismiss & persist across close/reopen
            world.career_opener_action("dismiss", account_id=cap_id, ship_id="hesper_01")
            world.close(clean_shutdown=True)

            w2 = open_ceres_universe(db, universe_id=world.runtime.universe_id)
            try:
                st_re = w2.get_career_opener("hesper_01", account_id=cap_id)
                self.assertEqual(st_re["completed_count"], 5)
                self.assertTrue(st_re["bonus_claimed"])
                self.assertTrue(st_re["dismissed"])
                self.assertTrue(w2.trade.reconcile_ledger()["ok"])
                st_res = w2.career_opener_action("resume", account_id=cap_id, ship_id="hesper_01")
                self.assertFalse(st_res["dismissed"])
            finally:
                w2.close(clean_shutdown=True)

    @unittest.skipUnless(
        bool(shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")),
        "Chrome/Chromium binary required for CDP career opener verification",
    )
    def test_02_rest_rbac_and_web_opener_bar_skip_resume_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        assert chrome is not None
        with tempfile.TemporaryDirectory(prefix="f01_cdp_") as td:
            td_p = Path(td)
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(td_p / "fb")}):
                gw = _LiveGwThread(td_p / "f01_cdp.db", seed=5102)
                gw.start()
                try:
                    tok = gw.creds["accounts"]["captain"]["token"]
                    obs_tok = gw.extra.get("obs_tok") or gw.extra.get("obs_token", "")
                    # Observer cannot claim bonus (403)
                    sc_f, _ = _http_json(
                        f"{gw.url}/api/v2/career-opener/action",
                        method="POST",
                        headers={"Authorization": f"Bearer {obs_tok}"},
                        body={"action": "claim_bonus", "ship_id": "hesper_01"},
                    )
                    self.assertEqual(sc_f, 403)

                    # Capabilities advertise pu_career_opener
                    sc_h, hello = _http_json(f"{gw.url}/api/v2/hello")
                    self.assertEqual(sc_h, 200)
                    self.assertTrue(hello["server_capabilities"]["pu_career_opener"])

                    async def _run_cdp() -> None:
                        async with cdp_chrome(chrome, td_p, "f01-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{gw.url}/universe#token={tok}&ship=hesper_01")
                            await browser.wait(
                                "document.getElementById('puCareerOpenerBar') && !document.getElementById('puCareerOpenerBar').hidden",
                                "Web /universe renders First-15-Min Career Opener bar",
                                timeout=12.0,
                            )

                            async def _eval_async(expr: str):
                                r = await browser.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
                                if "exceptionDetails" in r:
                                    raise RuntimeError(r["exceptionDetails"]["text"])
                                return r["result"].get("value")

                            res = await _eval_async("""(async () => {
                                const badge = document.getElementById('puOpenerBadge')?.textContent || '';
                                const beatCount = document.querySelectorAll('#puOpenerBeats .pu-opener-beat').length;
                                const missionBadge = document.getElementById('puMissionBadge')?.textContent || '';
                                document.getElementById('puOpenerSkipBtn').click();
                                await new Promise(r => setTimeout(r, 350));
                                const hiddenAfterSkip = Boolean(document.getElementById('puCareerOpenerBar')?.hidden);
                                const resumeReady = !Boolean(document.getElementById('puResumeOpenerBtn')?.hidden);
                                document.getElementById('puResumeOpenerBtn').click();
                                await new Promise(r => setTimeout(r, 350));
                                const shownAfterResume = !Boolean(document.getElementById('puCareerOpenerBar')?.hidden);
                                return { badge, beatCount, missionBadge, hiddenAfterSkip, resumeReady, shownAfterResume };
                            })()""")
                            self.assertIn("OPENER", res["badge"], res)
                            self.assertEqual(res["beatCount"], 5, res)
                            self.assertIn("NO ACTIVE MISSION", str(res["missionBadge"]).upper(), res)
                            self.assertTrue(res["hiddenAfterSkip"], res)
                            self.assertTrue(res["resumeReady"], res)
                            self.assertTrue(res["shownAfterResume"], res)

                            # Isolate the fourth beat with a finite 10 kg tank deficit.
                            world = gw.world
                            cap_id = gw.creds["accounts"]["captain"]["account_id"]
                            opener = world.career_opener._acct_entry(cap_id)
                            opener["completed_steps"] = ["undock", "flip_burn", "paid_delivery"]
                            eng = world.scheduler.nodes["hesper_01"].engineering
                            eng.main_fuel_kg = eng.main_fuel_cap_kg - 10
                            await browser.call("Page.reload")
                            await browser.wait(
                                "document.getElementById('puOpenerActionBtn')?.dataset.openerAction === 'refuel_ship'",
                                "opener offers the refuel action",
                            )
                            await browser.evaluate("document.getElementById('puOpenerActionBtn').click()")
                            await browser.wait(
                                "document.getElementById('puOpenerActionBtn')?.dataset.openerAction === 'open_mining'",
                                "refuel action advances the opener",
                            )
                            self.assertEqual(eng.main_fuel_kg, eng.main_fuel_cap_kg)
                            charges = [row for row in world.trade.money_ledger if row["reason"] == "refuel_main"]
                            self.assertEqual(len(charges), 1)

                    asyncio.run(_run_cdp())
                finally:
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
