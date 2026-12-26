"""PU-45 Verification: Faction Story Arcs, Genuine Objective Gating, Zero-Sum Conservation & Persistence (ADR-133)."""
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

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe  # noqa: E402
from flight_lab.universe.pu_shipos import execute_pu_shipos_line  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import (  # noqa: E402
    _LiveGwThread,
    _cdp_cmd,
    _http_json,
)
from tests.test_pu39_simple_vs_advanced_ui import _open_chrome  # noqa: E402


class TestPu45PuStoryArcs(unittest.TestCase):
    def test_01_story_arc_objective_gating_zero_sum_persistence_and_shipos(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu45_sim_") as td:
            db = Path(td) / "pu45.db"
            world, creds = create_ceres_universe(db, seed=4501)
            cap_id = creds["accounts"]["captain"]["account_id"]

            # 1. Start Ceres Water Compact -> Ch1 (docked at ceres_low_depot) is met immediately
            s_res = world.start_story_arc("arc_ceres_water_compact", account_id=cap_id, ship_id="hesper_01")
            self.assertTrue(s_res["ok"], s_res)
            self.assertTrue(s_res["active_arc"]["current_chapter"]["objective_met"])

            # 2. Choose guild_patronage branch (+300 Cr, +10 standing) and claim Ch1
            c_res = world.choose_story_arc_option("arc_ceres_water_compact", "guild_patronage", account_id=cap_id, ship_id="hesper_01")
            self.assertTrue(c_res["ok"])
            cl1 = world.claim_story_arc_chapter("arc_ceres_water_compact", account_id=cap_id, ship_id="hesper_01")
            self.assertTrue(cl1["ok"], cl1)
            self.assertAlmostEqual(cl1["paid_cr"], 300.0, places=2)
            self.assertEqual(cl1["standing_pts"], 10)
            self.assertTrue(world.trade.reconcile_ledger()["ok"])

            # 3. Ch2 requires Ceres High Depot or delivery -> blocked with 409 before completion
            blocked = world.claim_story_arc_chapter("arc_ceres_water_compact", account_id=cap_id, ship_id="hesper_01")
            self.assertFalse(blocked["ok"])
            self.assertEqual(blocked["http_status"], 409)
            self.assertEqual(blocked["reason"], "objective_incomplete")

            # 4. ShipOS parity ('story') + close/reopen SQLite persistence check
            sh_r = execute_pu_shipos_line(world, ship_id="hesper_01", principal_id=cap_id, session="shipos", line="story")
            self.assertTrue(sh_r["ok"], sh_r)
            self.assertTrue(any("arc_ceres_water_compact" in l for l in sh_r["lines"]), sh_r["lines"])
            world.persist(clean_shutdown=True)
            world.close(clean_shutdown=True)

            world2 = open_ceres_universe(db, universe_id=world.runtime.universe_id)
            try:
                sa2 = world2.get_story_arcs("hesper_01", account_id=cap_id)
                self.assertEqual(sa2["active_arc"]["chapter_index"], 1)
                self.assertEqual(sa2["active_arc"]["completed_chapters"], ["ch1_berth_check"])
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.close(clean_shutdown=True)

    def test_02_story_arcs_rest_rbac_and_web_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu45_cdp_") as td:
            gw = _LiveGwThread(Path(td) / "pu45_cdp.db", seed=4502)
            gw.start()
            prof_dir = Path(td) / "chrome_prof"
            prof_dir.mkdir(exist_ok=True)
            with socket.socket() as s_tmp:
                s_tmp.bind(("127.0.0.1", 0))
                dbg_port = s_tmp.getsockname()[1]
            proc, ws_url = _open_chrome(chrome, prof_dir, dbg_port, 1440, 960)
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                obs_tok = gw.extra.get("obs_tok") or gw.extra.get("obs_token", "")
                self.assertTrue(obs_tok)
                st_f, _ = _http_json(
                    f"{gw.url}/api/v2/story-arcs/arc_ceres_water_compact/start",
                    method="POST",
                    headers={"Authorization": f"Bearer {obs_tok}"},
                    body={"ship_id": "hesper_01"},
                )
                self.assertEqual(st_f, 403)

                _cdp_cmd(ws_url, "Runtime.enable")
                _cdp_cmd(ws_url, "Page.enable")
                _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe#token={tok}&ship=hesper_01"})
                time.sleep(1.8)

                res = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": """(async () => {
                        const det = document.getElementById('puStoryArcsDetails');
                        det.open = true;
                        await new Promise(r => setTimeout(r, 150));
                        const startBtn = [...document.querySelectorAll('#puStoryArcsList button')].find(b => b.textContent.includes('START STORY ARC'));
                        if (startBtn) startBtn.click();
                        await new Promise(r => setTimeout(r, 350));
                        return {
                            arcCount: document.querySelectorAll('#puStoryArcsList .pu-fleet-card').length,
                            missionBadge: document.getElementById('puMissionBadge')?.textContent || '',
                            primaryLabel: document.getElementById('puMissionPrimaryBtn')?.textContent || '',
                        };
                    })()""",
                }).get("result", {}).get("value") or {}
                self.assertEqual(res.get("arcCount"), 6, res)
                self.assertIn("STORY ARC", res.get("missionBadge", ""), res)
                self.assertIn("CLAIM CHAPTER REWARD", res.get("primaryLabel", ""), res)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
