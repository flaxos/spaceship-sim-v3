"""PU-42 Verification: Burn Timeline Real-Time ETA, Web Audio Cues Toggle & Mobile Bottom Bar (ADR-130)."""
from __future__ import annotations

from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import (  # noqa: E402
    _LiveGwThread,
    _cdp_cmd,
    _http_json,
)
from tests.test_pu39_simple_vs_advanced_ui import _open_chrome  # noqa: E402


class TestPu42FlightFeedbackAudioAndMobile(unittest.TestCase):
    def test_01_burn_timeline_eta_audio_toggle_and_mobile_tab_bar_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu42_cdp_") as td:
            gw = _LiveGwThread(Path(td) / "pu42.db", seed=4201)
            gw.start()
            prof_dir = Path(td) / "chrome_prof"
            prof_dir.mkdir(exist_ok=True)
            with socket.socket() as s_tmp:
                s_tmp.bind(("127.0.0.1", 0))
                dbg_port = s_tmp.getsockname()[1]
            proc, ws_url = _open_chrome(chrome, prof_dir, dbg_port, 1440, 960)
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                adm_tok = gw.creds["accounts"]["admin"]["token"]
                _cdp_cmd(ws_url, "Runtime.enable")
                _cdp_cmd(ws_url, "Page.enable")
                _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe#token={tok}&admin_token={adm_tok}&ship=hesper_01"})
                time.sleep(1.8)

                # Plan and approve transfer to Ceres High Depot so burn timeline activates
                st_p, plans_res = _http_json(
                    f"{gw.url}/api/v2/ships/hesper_01/transfer-plan",
                    method="POST",
                    headers={"Authorization": f"Bearer {tok}"},
                    body={"dest_station_id": "ceres_high_depot", "arrival_mode": "DOCK"},
                )
                self.assertEqual(st_p, 200, plans_res)
                pid = plans_res["plan_id"]
                cid = plans_res["candidates"][0]["candidate_id"]
                _http_json(
                    f"{gw.url}/api/v2/ships/hesper_01/transfer-plan/{pid}/approve",
                    method="POST",
                    headers={"Authorization": f"Bearer {tok}"},
                    body={"candidate_id": cid, "authorize_offline_execution": True},
                )
                time.sleep(1.2)

                # Check burn timeline at 1x, then bump clock to 4x and verify Real-world wait scales down
                t1 = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "returnByValue": True,
                    "expression": """(() => ({
                        hidden: document.getElementById('puBurnTimelineCard')?.hidden,
                        eta: document.getElementById('puBurnEtaReadout')?.textContent || '',
                        mobBarDeskShown: getComputedStyle(document.getElementById('puMobileTabBar')).display !== 'none',
                        soundText: document.getElementById('puSoundToggleBtn')?.textContent || '',
                    }))()""",
                }).get("result", {}).get("value") or {}
                self.assertFalse(t1.get("hidden"), t1)
                self.assertIn("Sim ETA", t1.get("eta", ""))
                self.assertFalse(t1.get("mobBarDeskShown"), "Mobile tab bar must be hidden on desktop")
                self.assertEqual(t1.get("soundText"), "SOUND: ON")

                _http_json(
                    f"{gw.url}/api/v2/admin/clock",
                    method="POST",
                    headers={"Authorization": f"Bearer {adm_tok}"},
                    body={"action": "set_rate", "rate": 4},
                )
                time.sleep(1.0)
                t4 = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": """(async () => {
                        const eta = document.getElementById('puBurnEtaReadout')?.textContent || '';
                        document.getElementById('puSettingsBtn').click();
                        await new Promise(r => setTimeout(r, 80));
                        document.getElementById('puSoundToggleBtn').click();
                        const soundAfter = document.getElementById('puSoundToggleBtn')?.textContent || '';
                        document.getElementById('puSettingsCloseBtn').click();
                        return { eta, soundAfter };
                    })()""",
                }).get("result", {}).get("value") or {}
                self.assertIn("at 4x", t4.get("eta", ""), t4)
                self.assertEqual(t4.get("soundAfter"), "SOUND: OFF")

                # Switch to Phone 390x844 and confirm sticky mobile tab bar >= 44px switches decks with 0 overflow
                _cdp_cmd(ws_url, "Emulation.setDeviceMetricsOverride", {
                    "width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True,
                })
                time.sleep(0.15)
                mob = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": """(async () => {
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
                }).get("result", {}).get("value") or {}
                self.assertNotEqual(mob.get("display"), "none", mob)
                self.assertGreaterEqual(mob.get("btnH", 0), 44, mob)
                self.assertEqual(mob.get("deck"), "industry", mob)
                self.assertLessEqual(mob.get("overflow", 99), 2, mob)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
