"""UAT-03 Verification: Dual-Layer Lore & Copy Guide, Linter & Frame Label Modes (ADR-151)."""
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

from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import (  # noqa: E402
    _LiveGwThread,
    _cdp_cmd,
)
from tests.test_pu39_simple_vs_advanced_ui import _open_chrome  # noqa: E402
from tools.lint_lore_copy import lint_repo, main as lint_main  # noqa: E402


class TestUat03LoreCopyLint(unittest.TestCase):
    def test_01_repo_passes_lore_copy_lint(self) -> None:
        self.assertEqual(lint_repo(ROOT), [])
        self.assertEqual(lint_main(["--root", str(ROOT)]), 0)

    def test_02_linter_catches_slop_raw_frame_and_unsafe_dom(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uat03_lint_") as td:
            tr = Path(td)
            (tr / "docs").mkdir(parents=True)
            (tr / "web_cockpit" / "js").mkdir(parents=True)
            (tr / "cockpit").mkdir(parents=True)
            (tr / "docs" / "LORE_AND_COPY_GUIDE.md").write_text(
                "# Guide\n## Dual-Layer\n## Canonical Replacement\n## Banned\n",
                encoding="utf-8",
            )
            (tr / "web_cockpit" / "universe.html").write_text(
                '<span id="puFramePill">BCI:ceres</span>\n<p>A seamless experience!</p>\n',
                encoding="utf-8",
            )
            (tr / "web_cockpit" / "js" / "uat_feedback.js").write_text(
                f"el.{'inner' + 'HTML'} = 'bad';\n",
                encoding="utf-8",
            )
            (tr / "cockpit" / "orbital_transfer_panel.gd").write_text(
                'sit_txt = "In orbit (%s)" % _pretty_frame(str(_state.get("frame_id", "BCI:ceres")))\n',
                encoding="utf-8",
            )
            errs = lint_repo(tr)
            joined = "\n".join(errs)
            self.assertIn("seamless experience", joined)
            self.assertIn("BCI:ceres", joined)
            self.assertIn("unsafe DOM HTML sink", joined)
            self.assertIn("_pretty_frame_plain()", joined)
            self.assertEqual(lint_main(["--root", str(tr)]), 1)

    def test_03_chrome_cdp_frame_pill_simple_vs_advanced(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for CDP verification")
        with tempfile.TemporaryDirectory(prefix="uat03_cdp_") as td:
            fb_dir = Path(td) / "fb"
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(fb_dir)}):
                gw = _LiveGwThread(Path(td) / "uat03.db", seed=5301)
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
                            const simpleBtn = document.querySelector('[data-pu-ui-btn="simple"]');
                            if (simpleBtn) simpleBtn.click();
                            await new Promise(r => setTimeout(r, 120));
                            const simpleTxt = document.getElementById('puFramePill')?.textContent || '';
                            const moonAllTxt = document.querySelector('#puMoonFilterSelect option[value="ALL"]')?.textContent || '';

                            const advBtn = document.querySelector('[data-pu-ui-btn="advanced"]');
                            if (advBtn) advBtn.click();
                            await new Promise(r => setTimeout(r, 120));
                            const advTxt = document.getElementById('puFramePill')?.textContent || '';

                            if (simpleBtn) simpleBtn.click();
                            await new Promise(r => setTimeout(r, 120));
                            const backSimpleTxt = document.getElementById('puFramePill')?.textContent || '';
                            return { simpleTxt, advTxt, backSimpleTxt, moonAllTxt };
                        })()""",
                    }).get("result", {}).get("value") or {}
                    self.assertEqual(res.get("simpleTxt"), "1 Ceres Local Orbit", res)
                    self.assertNotIn("BCI:", res.get("simpleTxt", ""))
                    self.assertEqual(res.get("advTxt"), "1 Ceres Orbit (BCI:ceres)", res)
                    self.assertEqual(res.get("backSimpleTxt"), "1 Ceres Local Orbit", res)
                    self.assertEqual(res.get("moonAllTxt"), "MOONS: ALL (+EST.)", res)
                finally:
                    proc.terminate()
                    proc.wait(timeout=5)
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
