"""PU-44 Verification: Visual Shipyard Comparison Cards & Tsiolkovsky Interplanetary Range Calculator (ADR-132)."""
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


class TestPu44VisualShipyardAndRangeCalc(unittest.TestCase):
    def test_01_drydock_range_calculator_and_hull_comparison_fields(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu44_api_") as td:
            gw = _LiveGwThread(Path(td) / "pu44.db", seed=4401)
            gw.start()
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                st, doc = _http_json(
                    f"{gw.url}/api/v2/ships/hesper_01/drydock",
                    headers={"Authorization": f"Bearer {tok}"},
                )
                self.assertEqual(st, 200, doc)
                rc = doc.get("range_calculator") or {}
                self.assertGreater(rc.get("current_dv_km_s", 0), 50.0)
                dps = {d["profile_id"]: d for d in rc.get("drive_profiles", [])}
                self.assertIn("ceres_courier_ntr", dps)
                self.assertIn("epstein_torch", dps)
                self.assertTrue(dps["ceres_courier_ntr"]["full_tank_reachability"]["local_orbit"]["reachable"])
                self.assertFalse(dps["ceres_courier_ntr"]["full_tank_reachability"]["saturn"]["reachable"])
                self.assertTrue(dps["epstein_torch"]["full_tank_reachability"]["saturn"]["reachable"])

                hulls = doc.get("shipyard_hulls") or []
                self.assertGreaterEqual(len(hulls), 3)
                for h in hulls:
                    for key in ("fuel_cap_kg", "cargo_cap_kg", "dry_mass_kg", "weapons_summary", "recommended_role"):
                        self.assertIn(key, h)
            finally:
                gw.stop()

    def test_02_visual_shipyard_cards_and_range_chips_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu44_cdp_") as td:
            gw = _LiveGwThread(Path(td) / "pu44_cdp.db", seed=4402)
            gw.start()
            prof_dir = Path(td) / "chrome_prof"
            prof_dir.mkdir(exist_ok=True)
            with socket.socket() as s_tmp:
                s_tmp.bind(("127.0.0.1", 0))
                dbg_port = s_tmp.getsockname()[1]
            proc, ws_url = _open_chrome(chrome, prof_dir, dbg_port, 1440, 960)
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                _cdp_cmd(ws_url, "Runtime.enable")
                _cdp_cmd(ws_url, "Page.enable")
                _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe#token={tok}&ship=hesper_01"})
                time.sleep(1.8)

                res = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": """(async () => {
                        const det = document.getElementById('puShipyardVisualDetails');
                        det.open = true;
                        await new Promise(r => setTimeout(r, 120));
                        const epsteinOk = [...document.querySelectorAll('#puRangeCalcGrid .pu-range-chip.ok')].length;
                        const prev = document.getElementById('puRangeDrivePreviewSelect');
                        prev.value = 'ceres_courier_ntr';
                        prev.dispatchEvent(new Event('change', { bubbles: true }));
                        await new Promise(r => setTimeout(r, 80));
                        const ntrNo = [...document.querySelectorAll('#puRangeCalcGrid .pu-range-chip.no')].length;
                        const cards = document.querySelectorAll('#puShipyardCardsGrid .pu-shipyard-card').length;
                        return { epsteinOk, ntrNo, cards };
                    })()""",
                }).get("result", {}).get("value") or {}
                self.assertGreaterEqual(res.get("epsteinOk", 0), 4, res)
                self.assertGreaterEqual(res.get("ntrNo", 0), 3, res)
                self.assertGreaterEqual(res.get("cards", 0), 3, res)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
