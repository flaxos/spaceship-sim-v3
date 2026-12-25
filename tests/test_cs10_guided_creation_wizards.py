"""CS-10 Verification: Guided Quick-Start Ship & Mission Wizards (ADR-136)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.creation.registry import ContentRegistry  # noqa: E402
from flight_lab.creation.studio_server import CreatorStudioServer  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _cdp_cmd  # noqa: E402
from tests.test_pu39_simple_vs_advanced_ui import _open_chrome  # noqa: E402


class TestCs10GuidedCreationWizards(unittest.TestCase):
    def test_01_quick_start_ship_and_mission_wizards_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome binary required for CS-10 CDP verification")

        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="cs10_wiz_") as td:
                cdir = Path(td) / "overlay"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    srv = CreatorStudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir)
                    host, port = await srv.start()
                    url = f"http://{host}:{port}/creator"
                    prof_dir = Path(td) / "chrome_prof"
                    prof_dir.mkdir(exist_ok=True)
                    with socket.socket() as s_tmp:
                        s_tmp.bind(("127.0.0.1", 0))
                        dbg_port = s_tmp.getsockname()[1]
                    proc, ws_url = _open_chrome(chrome, prof_dir, dbg_port, 1440, 960)
                    try:
                        await asyncio.to_thread(_cdp_cmd, ws_url, "Runtime.enable")
                        await asyncio.to_thread(_cdp_cmd, ws_url, "Page.enable")
                        await asyncio.to_thread(_cdp_cmd, ws_url, "Page.navigate", {"url": url})
                        await asyncio.sleep(1.5)

                        res = await asyncio.to_thread(
                            _cdp_cmd,
                            ws_url,
                            "Runtime.evaluate",
                            {
                                "awaitPromise": True,
                                "returnByValue": True,
                                "expression": """(async () => {
                                    const wiz = document.getElementById('csQuickWizardBanner');
                                    wiz.open = true;
                                    document.getElementById('csWizShipName').value = 'Atlas Fast Courier';
                                    document.getElementById('csWizShipRole').value = 'courier';
                                    document.getElementById('csWizShipCreateBtn').click();
                                    await new Promise(r => setTimeout(r, 900));
                                    const hullId = document.getElementById('hullId')?.value || '';
                                    const hullToast = document.getElementById('actionStatusToast')?.textContent || '';

                                    document.getElementById('csWizMissionName').value = 'Ceres Wiz Supply';
                                    document.getElementById('csWizMissionKind').value = 'freight_contract';
                                    document.getElementById('csWizMissionCreateBtn').click();
                                    await new Promise(r => setTimeout(r, 1200));
                                    const msnId = document.getElementById('msnId')?.value || '';
                                    const msnToast = document.getElementById('msnToast')?.textContent || '';
                                    return { hullId, hullToast, msnId, msnToast };
                                })()""",
                            },
                        )
                        val = (res.get("result") or {}).get("value") or {}
                        self.assertEqual(val.get("hullId"), "custom_atlas_fast_courier", val)
                        self.assertEqual(val.get("msnId"), "custom_ceres_wiz_supply", val)

                        reg = ContentRegistry(cdir)
                        reg.reload(force=True)
                        self.assertIn("custom_atlas_fast_courier", reg.list_hull_ids())
                        self.assertTrue(reg.has_scenario("custom_ceres_wiz_supply"))
                    finally:
                        proc.terminate()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        await srv.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
