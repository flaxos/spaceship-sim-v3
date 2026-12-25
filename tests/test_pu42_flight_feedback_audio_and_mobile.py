"""PU-42 Verification: Burn Timeline Real-Time ETA, Web Audio Cues Toggle & Mobile Bottom Bar (ADR-130)."""
from __future__ import annotations

import asyncio
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import (  # noqa: E402
    _LiveGwThread,
    _http_json,
)
from tools.tactical_browser_smoke import chrome as cdp_chrome  # noqa: E402


class TestPu42FlightFeedbackAudioAndMobile(unittest.TestCase):
    def test_01_burn_timeline_eta_audio_toggle_and_mobile_tab_bar_cdp(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome_bin, "Chrome/Chromium binary required for live CDP UI verification")

        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu42_cdp_") as td:
                gw = _LiveGwThread(Path(td) / "pu42.db", seed=4201)
                gw.start()
                try:
                    tok = gw.creds["accounts"]["captain"]["token"]
                    adm_tok = gw.creds["accounts"]["admin"]["token"]
                    async with cdp_chrome(chrome_bin, Path(td), "pu42") as browser:
                        await browser.call(
                            "Emulation.setDeviceMetricsOverride",
                            width=1440, height=960, deviceScaleFactor=1, mobile=False,
                        )
                        await browser.navigate(f"{gw.url}/universe#token={tok}&admin_token={adm_tok}&ship=hesper_01")
                        await browser.wait("Boolean(document.getElementById('puBurnTimelineCard'))", "PU universe loaded")

                        # Plan and approve transfer to Ceres High Depot so burn timeline activates
                        st_p, plans_res = await asyncio.to_thread(
                            _http_json,
                            f"{gw.url}/api/v2/ships/hesper_01/plans",
                            method="POST",
                            headers={"Authorization": f"Bearer {tok}"},
                            body={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha", "arrival_mode": "DOCK"},
                        )
                        self.assertEqual(st_p, 200, plans_res)
                        bal = next(c for c in plans_res["candidates"] if c["profile_name"] == "BALANCED")
                        st_a, app_res = await asyncio.to_thread(
                            _http_json,
                            f"{gw.url}/api/v2/plans/{bal['plan_id']}/approve",
                            method="POST",
                            headers={"Authorization": f"Bearer {tok}"},
                            body={"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True, "supersede_existing": True},
                        )
                        self.assertEqual(st_a, 200, app_res)
                        await browser.wait(
                            "document.getElementById('puBurnTimelineCard')?.hidden === false",
                            "burn timeline visible",
                        )

                        t1 = await browser.evaluate("""(() => ({
                            hidden: document.getElementById('puBurnTimelineCard')?.hidden,
                            eta: document.getElementById('puBurnEtaReadout')?.textContent || '',
                            mobBarDeskShown: getComputedStyle(document.getElementById('puMobileTabBar')).display !== 'none',
                            soundText: document.getElementById('puSoundToggleBtn')?.textContent || '',
                        }))()""")
                        self.assertFalse(t1.get("hidden"), t1)
                        self.assertIn("Sim ETA", t1.get("eta", ""))
                        self.assertFalse(t1.get("mobBarDeskShown"), "Mobile tab bar must be hidden on desktop")
                        self.assertEqual(t1.get("soundText"), "SOUND: ON")

                        st_c, _ = await asyncio.to_thread(
                            _http_json,
                            f"{gw.url}/api/v2/admin/clock",
                            method="POST",
                            headers={"Authorization": f"Bearer {adm_tok}"},
                            body={"action": "set_rate", "rate_num": 4, "rate_den": 1},
                        )
                        self.assertEqual(st_c, 200)
                        await browser.wait(
                            "(document.getElementById('puBurnEtaReadout')?.textContent || '').includes('at 4x')",
                            "4x scaled ETA readout",
                        )
                        t4 = (await browser.call(
                            "Runtime.evaluate",
                            awaitPromise=True,
                            returnByValue=True,
                            expression="""(async () => {
                                const eta = document.getElementById('puBurnEtaReadout')?.textContent || '';
                                document.getElementById('puSettingsBtn').click();
                                await new Promise(r => setTimeout(r, 80));
                                document.getElementById('puSoundToggleBtn').click();
                                const soundAfter = document.getElementById('puSoundToggleBtn')?.textContent || '';
                                document.getElementById('puSettingsCloseBtn').click();
                                return { eta, soundAfter };
                            })()""",
                        )).get("result", {}).get("value") or {}
                        self.assertIn("at 4x", t4.get("eta", ""), t4)
                        self.assertEqual(t4.get("soundAfter"), "SOUND: OFF")

                        # Switch to Phone 390x844 in persistent CDP session and confirm mobile tab bar
                        await browser.call(
                            "Emulation.setDeviceMetricsOverride",
                            width=390, height=844, deviceScaleFactor=2, mobile=True,
                        )
                        await browser.wait(
                            "getComputedStyle(document.getElementById('puMobileTabBar')).display !== 'none'",
                            "mobile tab bar visible at 390px",
                        )
                        mob = (await browser.call(
                            "Runtime.evaluate",
                            awaitPromise=True,
                            returnByValue=True,
                            expression="""(async () => {
                                const bar = document.getElementById('puMobileTabBar');
                                const barRect = bar.getBoundingClientRect();
                                const jobsBtn = document.getElementById('puMobTabJobs');
                                const btnH = jobsBtn.getBoundingClientRect().height;
                                jobsBtn.click();
                                await new Promise(r => setTimeout(r, 80));
                                return {
                                    display: getComputedStyle(bar).display,
                                    barH: Math.round(barRect.height),
                                    btnH: Math.round(btnH),
                                    deck: document.getElementById('puWorkspaceGrid')?.dataset.puDeckFilter,
                                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                                };
                            })()""",
                        )).get("result", {}).get("value") or {}
                        self.assertNotEqual(mob.get("display"), "none", mob)
                        self.assertGreaterEqual(mob.get("btnH", 0), 44, mob)
                        self.assertEqual(mob.get("deck"), "industry", mob)
                        self.assertLessEqual(mob.get("overflow", 99), 2, mob)
                        self.assertEqual(browser.errors, [])
                finally:
                    gw.stop()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
