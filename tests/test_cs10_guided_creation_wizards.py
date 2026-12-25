"""CS-10 Verification: Guided Quick-Start Ship & Mission Wizards (ADR-136)."""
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

from tests.test_cs02_mission_editor import _LiveCreatorThread  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _cdp_cmd  # noqa: E402
from tests.test_pu39_simple_vs_advanced_ui import _open_chrome  # noqa: E402


class TestCs10GuidedCreationWizards(unittest.TestCase):
    def test_01_quick_start_ship_and_mission_wizards_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome binary required for CS-10 CDP verification")
        with tempfile.TemporaryDirectory(prefix="cs10_wiz_") as td:
            srv = _LiveCreatorThread(Path(td) / "overlay")
            srv.start()
            prof_dir = Path(td) / "chrome_prof"
            prof_dir.mkdir(exist_ok=True)
            with socket.socket() as s_tmp:
                s_tmp.bind(("127.0.0.1", 0))
                dbg_port = s_tmp.getsockname()[1]
            proc, ws_url = _open_chrome(chrome, prof_dir, dbg_port, 1440, 960)
            try:
                _cdp_cmd(ws_url, "Runtime.enable")
                _cdp_cmd(ws_url, "Page.enable")
                _cdp_cmd(ws_url, "Page.navigate", {"url": f"{srv.url}/creator#admin_token={srv.admin_token}"})
                time.sleep(1.5)

                res = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": """(async () => {
                        const wiz = document.getElementById('csQuickWizardBanner');
                        wiz.open = true;
                        document.getElementById('csWizShipName').value = 'Atlas Fast Courier';
                        document.getElementById('csWizShipRole').value = 'courier';
                        document.getElementById('csWizShipCreateBtn').click();
                        await new Promise(r => setTimeout(r, 700));
                        const hullId = document.getElementById('hullId')?.value || '';
                        const hullToast = document.getElementById('statusToast')?.textContent || '';

                        document.getElementById('csWizMissionName').value = 'Ceres Wiz Supply';
                        document.getElementById('csWizMissionKind').value = 'freight_contract';
                        document.getElementById('csWizMissionCreateBtn').click();
                        await new Promise(r => setTimeout(r, 800));
                        const msnId = document.getElementById('msnId')?.value || '';
                        const msnToast = document.getElementById('msnStatusToast')?.textContent || '';
                        return { hullId, hullToast, msnId, msnToast };
                    })()""",
                }).get("result", {}).get("value") or {}
                self.assertEqual(res.get("hullId"), "custom_atlas_fast_courier", res)
                self.assertEqual(res.get("msnId"), "custom_ceres_wiz_supply", res)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                srv.stop()


if __name__ == "__main__":
    unittest.main()
