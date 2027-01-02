"""A10.3b Verification: Hull schematic (real telemetry), web stations STE-300 retrofit, Creator Simulated badge, and PU ShipOS summary."""
from __future__ import annotations

import json
from pathlib import Path
import re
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

from flight_lab.universe.pu_shipos import execute_pu_shipos_line
from flight_lab.universe.ceres_world import create_ceres_universe
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread, _cdp_cmd

WEB_ROOT = ROOT / "web_cockpit"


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


class TestA10WebStationsAndShipOS(unittest.TestCase):
    def test_01_static_web_stations_copy_simulated_badge_and_zero_franchise_display_leaks(self) -> None:
        shell_js = (WEB_ROOT / "js" / "shell.js").read_text(encoding="utf-8")
        for expected in ("Connection & pairing", "Acknowledge alerts", "Resync now", "Text 200%", "Crew / Handoff"):
            self.assertIn(expected, shell_js, f"Missing STE-300 label in shell.js: {expected}")

        creator_html = (WEB_ROOT / "creator.html").read_text(encoding="utf-8")
        self.assertIn('id="creatorSimBadge"', creator_html)
        self.assertIn(">SIMULATED<", creator_html)

        eng_js = (WEB_ROOT / "js" / "pages" / "engineering.js").read_text(encoding="utf-8")
        self.assertIn("Use acceleration aid", eng_js)
        self.assertNotIn("INJECT G-JUICE", eng_js)

        hub_js = (WEB_ROOT / "js" / "pages" / "hub.js").read_text(encoding="utf-8")
        self.assertNotIn("G-Juice", hub_js)
        self.assertNotIn("Epstein", hub_js)

        # Ensure franchise display names do not leak into visible HTML text nodes in universe.html or creator.html.
        for page_name in ("universe.html", "creator.html"):
            txt = (WEB_ROOT / page_name).read_text(encoding="utf-8")
            for forbidden_display in (
                ">Epstein Torch",
                ">Tycho Station<",
                ">Tycho Union<",
                "PRESET: MCRN AMBER",
                "PRESET: UNN COBALT",
                "INJECT G-JUICE",
            ):
                self.assertNotIn(forbidden_display, txt, f"Franchise display leak {forbidden_display!r} in {page_name}")

        # Zero unsafe DOM sinks across all web_cockpit JS files.
        for jf in sorted(WEB_ROOT.rglob("*.js")):
            src = jf.read_text(encoding="utf-8")
            for bad in (".innerHTML", ".outerHTML", "document.write(", "eval("):
                self.assertNotIn(bad, src, f"Unsafe DOM sink {bad!r} in {jf}")

    def test_02_pu_shipos_status_prepends_readable_ste300_summary_and_preserves_detail_lines(self) -> None:
        with tempfile.TemporaryDirectory(prefix="a10_shipos_") as td:
            world, creds = create_ceres_universe(
                Path(td) / "shipos.db",
                seed=10302,
                npc_count=0,
            )
            cap_id = creds["accounts"]["captain"]["account_id"]
            res = execute_pu_shipos_line(
                world,
                ship_id="hesper_01",
                principal_id=cap_id,
                session="test:shipos",
                line="status",
            )
            self.assertTrue(res["ok"], res)
            lines = res.get("lines") or []
            self.assertGreaterEqual(len(lines), 7)
            self.assertTrue(lines[0].startswith("SUMMARY hesper_01"), lines[0])
            self.assertIn("Fuel ", lines[0])
            self.assertIn("Hull ", lines[0])
            self.assertIn("Condition ", lines[0])
            prefixes = [ln.split()[0] for ln in lines[1:7]]
            self.assertEqual(prefixes, ["SHIP", "NAV", "ENG", "ATMO", "OPS", "CMD"])

    def test_03_live_chrome_hull_schematic_renders_real_subsystems_without_fabricated_rooms(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium required for A10.3b schematic verification")
        with tempfile.TemporaryDirectory(prefix="a10_3b_chrome_") as td:
            gw = _LiveGwThread(Path(td) / "a10_3b.db", seed=10303)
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

                # Degrade real reactor subsystem on server and verify schematic updates from server truth.
                rec = gw.world.runtime.registry.get("hesper_01")
                self.assertIsNotNone(rec)
                rec.actor.subsystems.nodes["reactor"].health = 0.62
                rec.actor.subsystems.nodes["reactor"].status = "DEGRADED"
                time.sleep(1.2)

                snap = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": """(() => {
                        const card = document.getElementById('puHullSchematicCard');
                        const pill = document.getElementById('puHullSchematicPill')?.textContent || '';
                        const grid = document.getElementById('puHullSubsysGrid')?.textContent || '';
                        const decks = document.getElementById('puHullDeckStrip')?.textContent || '';
                        const hasSvg = Boolean(document.querySelector('#puHullSchematicSvgWrap svg'));
                        const overflow = document.documentElement.scrollWidth - window.innerWidth;
                        return {
                            present: Boolean(card),
                            hasSvg,
                            pill,
                            grid,
                            decks,
                            overflow,
                        };
                    })()""",
                })["result"]["value"]

                self.assertTrue(snap["present"])
                self.assertTrue(snap["hasSvg"])
                self.assertIn("[ACTUAL]", snap["pill"])
                for sub_name in ("Drive A", "Drive B", "Reactor", "Radiators", "Sensors", "PDC turret", "RCS quad"):
                    self.assertIn(sub_name, snap["grid"])
                self.assertIn("62%", snap["grid"], f"Degraded reactor 62% missing from schematic: {snap['grid']}")
                self.assertNotIn("Bay B", snap["grid"])
                self.assertNotIn("drone", snap["grid"].lower())
                self.assertIn("kPa", snap["decks"])
                self.assertLessEqual(snap["overflow"], 0)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
