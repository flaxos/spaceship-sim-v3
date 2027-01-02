"""A10.2 Unified ShipOS Industrial Design System Verification Suite.

Verifies:
  1. Exact linearized sRGB WCAG 2.1 contrast ratios across DEFAULT, HIGH_CONTRAST, and TRITANOPIA.
  2. 1:1 token synchronization across shipos_tokens.json, tokens.json, expanse_tokens.gd, and shipos_tokens.css.
  3. Offline SIL-OFL IBM Plex Sans font bundle, zero external font CDNs, zero scanlines, zero unsafe DOM sinks.
  4. Native Godot headless verification of shipos_format.gd, expanse_tokens.gd, and expanse_theme.gd.
  5. Live headless Chrome verification of web_cockpit/design_system.html at 1280x720, 390x844, and 200% scale,
     plus boundary-safe shipos_format.js checks and native <dialog> confirmation behavior.
"""
from __future__ import annotations

import asyncio
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import unittest

from tools.tactical_browser_smoke import chrome

ROOT = Path(__file__).resolve().parents[1]
THEME_DIR = ROOT / "cockpit" / "theme"
FONTS_DIR = ROOT / "cockpit" / "assets" / "fonts"
WEB_DIR = ROOT / "web_cockpit"


def _rel_luminance(hex_color: str) -> float:
    hx = hex_color.lstrip("#")
    rgb = [int(hx[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast_ratio(fg: str, bg: str) -> float:
    la, lb = _rel_luminance(fg), _rel_luminance(bg)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


class _SpecimenHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if clean.startswith("/fonts/"):
            return str(FONTS_DIR / clean[len("/fonts/"):])
        if clean.startswith("/assets/fonts/"):
            return str(FONTS_DIR / clean[len("/assets/fonts/"):])
        return super().translate_path(path)

    def log_message(self, format: str, *args) -> None:
        return


class TestA10DesignSystem(unittest.TestCase):
    def test_01_wcag_contrast_ratios_across_all_palettes(self) -> None:
        tokens = json.loads((THEME_DIR / "shipos_tokens.json").read_text(encoding="utf-8"))
        palettes = tokens["palettes"]
        self.assertEqual(set(palettes.keys()), {"DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"})
        for mode, pal in palettes.items():
            for bg_key in ("bg_void", "bg_panel", "bg_glass", "bg_button"):
                bg = pal[bg_key]
                for text_key in ("ink", "muted", "accent_teal", "accent_amber", "accent_caution", "accent_green", "danger"):
                    ratio = _contrast_ratio(pal[text_key], bg)
                    self.assertGreaterEqual(
                        ratio, 7.0,
                        f"{mode}: {text_key} ({pal[text_key]}) on {bg_key} ({bg}) = {ratio:.2f}:1 < 7.0:1",
                    )
                alert_ratio = _contrast_ratio(pal["alert_red"], bg)
                self.assertGreaterEqual(
                    alert_ratio, 4.5,
                    f"{mode}: alert_red on {bg_key} = {alert_ratio:.2f}:1 < 4.5:1",
                )
                for ctrl_key in ("border_muted", "border_focus"):
                    ratio = _contrast_ratio(pal[ctrl_key], bg)
                    self.assertGreaterEqual(
                        ratio, 3.0,
                        f"{mode}: {ctrl_key} on {bg_key} = {ratio:.2f}:1 < 3.0:1",
                    )

    def test_02_token_parity_json_css_and_gdscript(self) -> None:
        shipos = json.loads((THEME_DIR / "shipos_tokens.json").read_text(encoding="utf-8"))
        legacy = json.loads((THEME_DIR / "tokens.json").read_text(encoding="utf-8"))
        self.assertEqual(shipos["symbols"], legacy["symbols"])
        self.assertEqual(set(shipos["palettes"].keys()), set(legacy["palettes"].keys()))

        gd_src = (THEME_DIR / "expanse_tokens.gd").read_text(encoding="utf-8")
        css_src = (WEB_DIR / "css" / "shipos_tokens.css").read_text(encoding="utf-8")
        for mode, pal in shipos["palettes"].items():
            for key, val in pal.items():
                if isinstance(val, str) and val.startswith("#"):
                    self.assertIn(f'"{key}": "{val}"', gd_src, f"Missing {mode}.{key} in expanse_tokens.gd")
                    css_var = "--" + key.replace("_", "-")
                    self.assertIn(f"{css_var}: {val};", css_src, f"Missing {mode}.{css_var} in shipos_tokens.css")

    def test_03_offline_fonts_no_scanlines_no_unsafe_dom(self) -> None:
        for fname in (
            "IBMPlexSans-Regular.ttf",
            "IBMPlexSans-Medium.ttf",
            "IBMPlexSans-SemiBold.ttf",
            "IBMPlexSans-Bold.ttf",
            "IBMPlexSans-OFL-LICENSE.txt",
        ):
            p = FONTS_DIR / fname
            self.assertTrue(p.is_file() and p.stat().st_size > 1000, f"Missing or corrupt font asset: {p}")

        for rel in (
            WEB_DIR / "css" / "shipos_tokens.css",
            WEB_DIR / "css" / "expanse.css",
            WEB_DIR / "design_system.html",
        ):
            txt = rel.read_text(encoding="utf-8")
            self.assertNotIn("fonts.googleapis.com", txt, f"External CDN font found in {rel}")
            self.assertNotIn("fonts.gstatic.com", txt, f"External CDN font found in {rel}")
            self.assertNotIn("repeating-linear-gradient(0deg", txt, f"Scanline gradient found in {rel}")

        unsafe_sinks = ("inner" + "HTML", "outer" + "HTML", "insertAdjacent" + "HTML")
        for js_path in (WEB_DIR / "js" / "shipos_format.js", WEB_DIR / "js" / "shipos_components.js"):
            src = js_path.read_text(encoding="utf-8")
            for sink in unsafe_sinks:
                self.assertNotIn(sink, src, f"Unsafe DOM sink {sink} found in {js_path}")

    def test_04_native_godot_design_system_and_formatter(self) -> None:
        godot_bin = shutil.which("godot") or shutil.which("godot4")
        if not godot_bin:
            self.skipTest("Godot binary not available on PATH")
        proc = subprocess.run(
            [godot_bin, "--headless", "--path", str(ROOT / "cockpit"), "--script", "res://tests/test_a10_design_system.gd"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"Godot A10.2 test failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("PASS A10.2 native Godot design system & formatter", proc.stdout)

    def test_05_chrome_specimen_contrast_layout_scale_and_formatter(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not available on PATH")

        handler = partial(_SpecimenHandler, directory=str(WEB_DIR))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        async def _run() -> None:
            shm = Path("/dev/shm") if Path("/dev/shm").is_dir() else None
            with tempfile.TemporaryDirectory(prefix="a10-ds-chrome-", dir=shm) as td:
                async with chrome(chrome_bin, Path(td), "a10-ds") as browser:
                    url = f"http://127.0.0.1:{port}/design_system.html"

                    # Verify desktop 1280x720, mobile 390x844, and 200% font scale
                    for label, w, h, mobile, scale in (
                        ("desktop_1280", 1280, 720, False, "1"),
                        ("phone_390", 390, 844, True, "1"),
                        ("desktop_200pct", 1280, 720, False, "2"),
                    ):
                        await browser.call(
                            "Emulation.setDeviceMetricsOverride",
                            width=w, height=h, deviceScaleFactor=1, mobile=mobile,
                        )
                        await browser.navigate(url)
                        await browser.wait("Boolean(document.getElementById('specOpenAbortBtn'))", "specimen rendered")
                        if scale != "1":
                            await browser.evaluate(f"document.documentElement.style.setProperty('--ui-scale', '{scale}')")
                        await asyncio.sleep(0.15)
                        audit = await browser.evaluate("""(() => {
                            const bodyPx = parseFloat(getComputedStyle(document.body).fontSize) || 0;
                            const btns = [...document.querySelectorAll('button')].filter(b => b.getBoundingClientRect().width > 0);
                            const minH = Math.min(...btns.map(b => Math.round(b.getBoundingClientRect().height)));
                            const overflow = Math.max(0, document.documentElement.scrollWidth - window.innerWidth);
                            const text = document.body.innerText || '';
                            return {
                                bodyPx,
                                btnCount: btns.length,
                                minH,
                                overflow,
                                hasSimulated: text.includes('Simulated'),
                                hasActual: text.includes('[ACTUAL]'),
                                metricValue: document.querySelector('#metricGridMount')?.innerText || '',
                            };
                        })()""")
                        self.assertGreaterEqual(audit["bodyPx"], 16.0 if scale == "1" else 30.0, (label, audit))
                        self.assertGreaterEqual(audit["minH"], 48, f"{label}: button height < 48px: {audit}")
                        self.assertEqual(audit["overflow"], 0, f"{label}: horizontal overflow detected: {audit}")
                        self.assertTrue(audit["hasSimulated"], f"{label}: specimen must badge Simulated")
                        self.assertFalse(audit["hasActual"], f"{label}: simulated specimen must never claim [ACTUAL]")
                        self.assertIn("0.51", audit["metricValue"], f"{label}: 0.504 must round up to 0.51 across <0.5 gate")
                        self.assertIn("2,200", audit["metricValue"])

                    # Verify native <dialog> confirmation autofocuses safe Keep button and resets returnValue
                    await browser.call("Emulation.setDeviceMetricsOverride", width=1280, height=720, deviceScaleFactor=1, mobile=False)
                    await browser.navigate(url)
                    await browser.wait("Boolean(document.getElementById('specOpenAbortBtn'))", "specimen rendered")
                    dlg_res = await browser.call(
                        "Runtime.evaluate",
                        returnByValue=True,
                        awaitPromise=True,
                        expression="""(async () => {
                            const openBtn = document.getElementById('specOpenAbortBtn');
                            openBtn.click();
                            const dlg = document.getElementById('specAbortDialog');
                            const isOpen = dlg.open;
                            const activeTxt = document.activeElement?.textContent?.trim();
                            const keepBtn = [...dlg.querySelectorAll('button')].find(b => b.value === 'cancel');
                            keepBtn.click();
                            await new Promise(r => setTimeout(r, 50));
                            return {
                                isOpen,
                                activeTxt,
                                closedAfterKeep: !dlg.open,
                                returnValCleared: dlg.returnValue === '',
                                resultText: document.getElementById('dialogResult')?.textContent || '',
                            };
                        })()""",
                    )
                    dlg_check = dlg_res["result"]["value"]
                    self.assertTrue(dlg_check["isOpen"])
                    self.assertEqual(dlg_check["activeTxt"], "Keep flight plan")
                    self.assertTrue(dlg_check["closedAfterKeep"])
                    self.assertTrue(dlg_check["returnValCleared"])
                    self.assertIn("Kept flight plan", dlg_check["resultText"])

                    # Verify JS formatter unit edge cases in real browser runtime
                    fmt_res = await browser.call(
                        "Runtime.evaluate",
                        returnByValue=True,
                        awaitPromise=True,
                        expression="""(async () => {
                            const f = await import('/js/shipos_format.js');
                            return {
                                mass: f.formatMassKg(450),
                                minSafe: f.formatMassKg(39.96, { decimals: 1, limit: 40, mode: 'min_safe' }),
                                maxSafe: f.formatSpeed(0.504, 'm/s', { decimals: 2, limit: 0.5, mode: 'max_safe' }),
                                unknown: f.formatMassKg(NaN),
                                dur: f.formatDuration(7500),
                                cr: f.formatCredits(2200),
                                ang: f.formatAngle(12),
                                pct: f.formatPercent(40),
                                stale: f.formatAuthority('stale', 18).text,
                            };
                        })()""",
                    )
                    fmt_check = fmt_res["result"]["value"]
                    self.assertEqual(fmt_check["mass"], "450\u00a0kg")
                    self.assertEqual(fmt_check["minSafe"], "39.9\u00a0kg")
                    self.assertEqual(fmt_check["maxSafe"], "0.51\u00a0m/s")
                    self.assertEqual(fmt_check["unknown"], "—")
                    self.assertEqual(fmt_check["dur"], "2\u00a0h 05\u00a0min")
                    self.assertEqual(fmt_check["cr"], "2,200\u00a0Cr")
                    self.assertEqual(fmt_check["ang"], "12°")
                    self.assertEqual(fmt_check["pct"], "40%")
                    self.assertEqual(fmt_check["stale"], "Stale · Age 18\u00a0s")
                    self.assertEqual(browser.errors, [], f"Browser console errors: {browser.errors}")

        try:
            asyncio.run(_run())
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
