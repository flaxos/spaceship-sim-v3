"""A10.6 Release Gates: Copy governance v2, pseudolocalization (+40%), 200% text scale, RTL reflow, and before/after proof."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread, _cdp_cmd
from tools.lint_lore_copy import lint_repo


def _open_chrome(chrome: str, prof_dir: Path, dbg_port: int, w: int = 1280, h: int = 720) -> tuple[subprocess.Popen, str]:
    proc = subprocess.Popen(
        [
            chrome,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            f"--remote-debugging-port={dbg_port}",
            f"--user-data-dir={prof_dir}",
            f"--window-size={w},{h}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ws_url = ""
    for _ in range(50):
        try:
            with urlopen(f"http://127.0.0.1:{dbg_port}/json/list", timeout=1.0) as resp:
                pages = json.loads(resp.read().decode("utf-8"))
                if pages and pages[0].get("webSocketDebuggerUrl"):
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
        except Exception:
            time.sleep(0.1)
    if not ws_url:
        proc.terminate()
        raise RuntimeError("Failed to obtain Chrome CDP websocket")
    return proc, ws_url


class TestA10ReleaseGates(unittest.TestCase):
    def test_01_copy_governance_registry_sync_and_review_queue(self) -> None:
        self.assertEqual(lint_repo(ROOT), [])

        msg_web = ROOT / "data" / "copy" / "shipos_messages_en.json"
        msg_gd = ROOT / "cockpit" / "assets" / "copy" / "shipos_messages_en.json"
        self.assertEqual(
            hashlib.sha256(msg_web.read_bytes()).hexdigest(),
            hashlib.sha256(msg_gd.read_bytes()).hexdigest(),
        )

        rq = json.loads((ROOT / "data" / "copy" / "lint_review_queue.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(rq.get("entries", [])), 5)

        for mod in ("tools.ste300_check", "tools.audit_a10_inventory"):
            args = [sys.executable, "-m", mod] + (["--verify"] if mod.endswith("inventory") else [])
            res = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True, timeout=60)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_02_matched_before_and_after_visual_proof_metrics(self) -> None:
        base_dir = ROOT / "docs" / "persistent" / "a10_inventory" / "baseline"
        after_dir = ROOT / "docs" / "persistent" / "a10_inventory" / "after"
        before_doc = json.loads((base_dir / "before_metrics.json").read_text(encoding="utf-8"))
        after_doc = json.loads((after_dir / "after_metrics.json").read_text(encoding="utf-8"))

        self.assertEqual(after_doc.get("console_errors"), [])
        total_after_bytes = 0
        for key in ("desktop_1440_bridge", "desktop_1280_route", "phone_390_portrait"):
            b = before_doc["captures"][key]
            a = after_doc["captures"][key]
            png = after_dir / a["file"]
            self.assertTrue(png.is_file(), f"Missing after screenshot: {png}")
            total_after_bytes += png.stat().st_size

            self.assertIn("IBM Plex Sans", a["body_font_family"])
            self.assertGreaterEqual(float(a["body_font_px"]), 16.0)
            self.assertEqual(int(a["horizontal_overflow_px"]), 0, key)
            self.assertEqual(a["raw_id_hits_in_first_2000_chars"], [], key)
            # Quantitatively prove dramatic reduction in sub-48px buttons and ALL-CAPS shouting
            self.assertLess(int(a["buttons_below_48px"]), int(b["buttons_below_48px"]) // 2, key)
            self.assertLess(int(a["all_caps_button_count"]), int(b["all_caps_button_count"]) // 2, key)
        self.assertLessEqual(total_after_bytes, 420 * 1024, f"After PNG bundle too large: {total_after_bytes} B")

    def test_03_live_chrome_pseudoloc_40pct_200pct_scale_and_rtl_reflow(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not chrome:
            self.skipTest("Chrome/Chromium binary required for live reflow gates")
        with tempfile.TemporaryDirectory(prefix="a10_6_reflow_") as td:
            gw = _LiveGwThread(Path(td) / "a10_6.db", seed=10603)
            gw.start()
            prof_dir = Path(td) / "prof"
            prof_dir.mkdir(exist_ok=True)
            with socket.socket() as s_tmp:
                s_tmp.bind(("127.0.0.1", 0))
                dbg_port = s_tmp.getsockname()[1]
            proc, ws_url = _open_chrome(chrome, prof_dir, dbg_port, 1280, 720)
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
                        const overflow = () => Math.max(0, document.documentElement.scrollWidth - window.innerWidth);
                        const baseOverflow = overflow();

                        // 1. +40% pseudolocalization expansion across visible buttons & headings
                        const nodes = [...document.querySelectorAll('button, h1, h2, h3, .pill')].filter((el) => {
                            const r = el.getBoundingClientRect();
                            return r.width > 0 && r.height > 0 && el.childElementCount === 0 && (el.textContent || '').trim().length > 2;
                        });
                        const orig = nodes.map((el) => el.textContent);
                        for (const el of nodes) {
                            const t = el.textContent.trim();
                            const padLen = Math.max(3, Math.ceil(t.length * 0.4));
                            el.textContent = `[${t} ${'x'.repeat(padLen)}]`;
                        }
                        await new Promise((r) => setTimeout(r, 80));
                        const pseudoOverflow = overflow();
                        nodes.forEach((el, i) => { el.textContent = orig[i]; });

                        // 2. 200% text scale reflow
                        document.documentElement.style.setProperty('--ui-scale', '2');
                        await new Promise((r) => setTimeout(r, 80));
                        const scale200Overflow = overflow();
                        document.documentElement.style.setProperty('--ui-scale', '1');

                        // 3. RTL logical-property layout reflow
                        document.documentElement.dir = 'rtl';
                        await new Promise((r) => setTimeout(r, 80));
                        const rtlOverflow = overflow();
                        document.documentElement.dir = 'ltr';

                        // 4. Verify zero 'Tycho' franchise leaks in visible primary mission rail
                        const bodyText = document.body.innerText || '';
                        const hasTycho = /\\bTycho\\b/.test(bodyText);
                        const hasEpstein = /\\bEpstein\\b/.test(bodyText);

                        return {
                            baseOverflow,
                            pseudoOverflow,
                            scale200Overflow,
                            rtlOverflow,
                            hasTycho,
                            hasEpstein,
                            testedNodes: nodes.length,
                        };
                    })()""",
                })["result"]["value"]

                self.assertGreater(res["testedNodes"], 15)
                self.assertEqual(res["baseOverflow"], 0, res)
                self.assertEqual(res["pseudoOverflow"], 0, res)
                self.assertEqual(res["scale200Overflow"], 0, res)
                self.assertEqual(res["rtlOverflow"], 0, res)
                self.assertFalse(res["hasTycho"], "Visible 'Tycho' text leaked into /universe DOM")
                self.assertFalse(res["hasEpstein"], "Visible 'Epstein' text leaked into /universe DOM")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
