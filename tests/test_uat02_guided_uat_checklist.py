"""UAT-02 Verification: Guided UAT Checklist Runner Drawer, Session Reports & Auto-Detect (ADR-150)."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.uat_feedback import (  # noqa: E402
    UAT_CHECKLIST_TRACKS,
    list_uat_sessions,
    main as uat_cli_main,
    save_feedback_entry,
    save_uat_session_report,
)
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import (  # noqa: E402
    _LiveGwThread,
    _cdp_cmd,
    _http_json,
)
from tests.test_pu39_simple_vs_advanced_ui import _open_chrome  # noqa: E402


class TestUat02GuidedUatChecklist(unittest.TestCase):
    def test_01_session_report_markdown_links_pins_and_cli(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uat02_sess_") as td:
            fb_dir = Path(td) / "fb"
            pin = save_feedback_entry(
                {"surface": "web_universe", "category": "confusing_copy", "uat_step_id": "UAT-B03", "note": "Map zoom hint unclear"},
                base_dir=fb_dir,
                principal_id="acc_captain",
            )
            self.assertTrue(pin["ok"])
            pin_id = pin["entry"]["id"]

            rep = save_uat_session_report(
                {
                    "surface": "web_universe",
                    "tester_name": "Flax",
                    "summary_note": "Quick basics pass",
                    "steps": {
                        "UAT-B01": {"status": "PASS", "auto_detected": True},
                        "UAT-B03": {"status": "FLAGGED", "auto_detected": False, "note": "Zoom unclear"},
                    },
                },
                base_dir=fb_dir,
                principal_id="acc_captain",
                principal_role="CAPTAIN",
            )
            self.assertTrue(rep["ok"], rep)
            self.assertEqual(rep["counts"]["PASS"], 1)
            self.assertEqual(rep["counts"]["FLAGGED"], 1)
            md_txt = Path(rep["report_md"]).read_text(encoding="utf-8")
            self.assertIn(pin_id, md_txt)
            self.assertIn("Quick basics pass", md_txt)
            self.assertEqual(len(list_uat_sessions(fb_dir)), 1)
            self.assertEqual(uat_cli_main(["sessions", "--dir", str(fb_dir)]), 0)
            self.assertEqual(sum(len(t["steps"]) for t in UAT_CHECKLIST_TRACKS), 14)

    def test_02_gateway_checklist_sessions_and_chrome_cdp_auto_open(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for CDP verification")
        with tempfile.TemporaryDirectory(prefix="uat02_cdp_") as td:
            fb_dir = Path(td) / "fb"
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(fb_dir)}):
                gw = _LiveGwThread(Path(td) / "uat02.db", seed=5201)
                gw.start()
                prof_dir = Path(td) / "chrome_prof"
                prof_dir.mkdir(exist_ok=True)
                with socket.socket() as s_tmp:
                    s_tmp.bind(("127.0.0.1", 0))
                    dbg_port = s_tmp.getsockname()[1]
                proc, ws_url = _open_chrome(chrome, prof_dir, dbg_port, 1440, 960)
                try:
                    tok = gw.creds["accounts"]["captain"]["token"]
                    hdr = {"Authorization": f"Bearer {tok}"}

                    st_cl, cl_d = _http_json(f"{gw.url}/api/v2/uat/checklist", headers=hdr)
                    self.assertEqual(st_cl, 200, cl_d)
                    self.assertEqual(len(cl_d.get("tracks") or []), 3)

                    _cdp_cmd(ws_url, "Runtime.enable")
                    _cdp_cmd(ws_url, "Page.enable")
                    _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe?uat=1#token={tok}&ship=hesper_01"})
                    time.sleep(1.8)

                    res = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "awaitPromise": True,
                        "returnByValue": True,
                        "expression": """(async () => {
                            window.__ssv3UatChecklist?.evaluateAutoDetects();
                            await new Promise(r => setTimeout(r, 150));
                            const openNow = Boolean(window.__ssv3UatChecklist?.isOpen());
                            const b01Auto = Boolean(window.__ssv3UatChecklist?.getState()?.['UAT-B01']?.auto_detected);
                            const passBtn = document.querySelector('[data-uat-step="UAT-B01"] button');
                            if (passBtn) passBtn.click();
                            await new Promise(r => setTimeout(r, 80));
                            const flagBtn = [...document.querySelectorAll('[data-uat-step="UAT-B03"] button')].find(b => b.textContent === 'FLAG ISSUE');
                            if (flagBtn) flagBtn.click();
                            await new Promise(r => setTimeout(r, 80));
                            const stepPrefill = document.getElementById('uatFbStepId')?.value || '';
                            window.__ssv3UatFeedback?.exitPickMode();
                            document.getElementById('uatClExportBtn')?.click();
                            await new Promise(r => setTimeout(r, 350));
                            return {
                                openNow,
                                b01Auto,
                                stepPrefill,
                                status: document.getElementById('uatClStatus')?.textContent || '',
                            };
                        })()""",
                    }).get("result", {}).get("value") or {}
                    self.assertTrue(res.get("openNow"), res)
                    self.assertTrue(res.get("b01Auto"), res)
                    self.assertEqual(res.get("stepPrefill"), "UAT-B03", res)
                    self.assertIn("Exported uat_session_", res.get("status", ""), res)

                    st_ss, ss_d = _http_json(f"{gw.url}/api/v2/uat/sessions", headers=hdr)
                    self.assertEqual(st_ss, 200, ss_d)
                    self.assertEqual(len(ss_d.get("sessions") or []), 1)
                    self.assertEqual(ss_d["sessions"][0]["counts"]["PASS"], 1)
                    self.assertEqual(ss_d["sessions"][0]["counts"]["FLAGGED"], 1)
                    # Verify pure DOM APIs in uat_checklist.js
                    cl_js = (ROOT / "web_cockpit" / "js" / "uat_checklist.js").read_text(encoding="utf-8")
                    self.assertNotIn("inner" + "HTML", cl_js)
                finally:
                    proc.terminate()
                    proc.wait(timeout=5)
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
