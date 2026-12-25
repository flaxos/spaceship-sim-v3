"""PU-39 Verification: Simple Mode vs Advanced Mode on Web /universe (Progressive Disclosure & Popover)."""
from __future__ import annotations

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

from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import (  # noqa: E402
    _LiveGwThread,
    _cdp_cmd,
)


def _open_chrome(chrome: str, prof_dir: Path, dbg_port: int, w: int = 1440, h: int = 960) -> tuple[subprocess.Popen, str]:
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


class TestPu39SimpleVsAdvancedUi(unittest.TestCase):
    def test_01_simple_mode_default_reduction_toggle_persistence_and_popover_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu39_cdp_") as td:
            gw = _LiveGwThread(Path(td) / "pu39.db", seed=3901)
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

                res = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": """(async () => {
                        const errs = [];
                        window.addEventListener('error', (e) => errs.push(String(e.message || e)));
                        window.addEventListener('unhandledrejection', (e) => errs.push(String(e.reason || e)));

                        const visCount = () => [...document.querySelectorAll('button, select, input')].filter((el) => {
                            if (el.disabled && el.offsetParent === null) return false;
                            return el.getClientRects().length > 0 && window.getComputedStyle(el).display !== 'none';
                        }).length;
                        const isShown = (id) => {
                            const el = document.getElementById(id);
                            return Boolean(el && el.getClientRects().length > 0 && window.getComputedStyle(el).display !== 'none');
                        };

                        const defaultMode = document.documentElement.dataset.puUiMode;
                        const simpleVisible = visCount();
                        const coreShownSimple = {
                            canvas: isShown('ceresCanvas'),
                            dest: isShown('puDestSelect'),
                            plan: isShown('puPlanBtn'),
                            card: isShown('puContractCard'),
                            mining: isShown('puMiningDetails'),
                            hangar: isShown('puHangarDetails'),
                            crises: isShown('puCrisesDetails'),
                            arb: isShown('puArbitrageDetails'),
                            career: isShown('puCareerDetails'),
                            footer: isShown('puSimpleAdvancedFooter'),
                        };
                        const advHiddenSimple = {
                            engDc: !isShown('puEngDcDetails'),
                            tether: !isShown('puTetherDetails'),
                            shipos: !isShown('puShipOsDetails'),
                            lobby: !isShown('puLobbyDetails'),
                            standing: !isShown('puStandingForm'),
                            adminBtn: !isShown('puDeckAdminBtn'),
                        };

                        // Open native Settings Popover and confirm Admin Speed row is shown
                        document.getElementById('puSettingsBtn').click();
                        await new Promise(r => setTimeout(r, 80));
                        const pop = document.getElementById('puSettingsPopover');
                        const popoverOpen = Boolean(pop && (pop.matches(':popover-open') || pop.classList.contains(':popover-open')));
                        const speedVisible = isShown('puSimpleClockRow');
                        document.getElementById('puSettingsCloseBtn').click();
                        await new Promise(r => setTimeout(r, 80));

                        // Switch to ADVANCED mode
                        document.getElementById('puUiAdvancedBtn').click();
                        await new Promise(r => setTimeout(r, 120));
                        const advMode = document.documentElement.dataset.puUiMode;
                        const advVisible = visCount();
                        const advShown = {
                            engDc: isShown('puEngDcDetails'),
                            tether: isShown('puTetherDetails'),
                            shipos: isShown('puShipOsDetails'),
                            lobby: isShown('puLobbyDetails'),
                            standing: isShown('puStandingForm'),
                            adminBtn: isShown('puDeckAdminBtn'),
                            footerHidden: !isShown('puSimpleAdvancedFooter'),
                        };
                        return {
                            defaultMode, simpleVisible, coreShownSimple, advHiddenSimple,
                            popoverOpen, speedVisible, advMode, advVisible, advShown, errs,
                        };
                    })()""",
                })
                v = res.get("result", {}).get("value") or {}
                self.assertEqual(v.get("errs"), [], v)
                self.assertEqual(v.get("defaultMode"), "simple", v)
                self.assertTrue(all(v["coreShownSimple"].values()), v["coreShownSimple"])
                self.assertTrue(all(v["advHiddenSimple"].values()), v["advHiddenSimple"])
                self.assertTrue(v.get("popoverOpen"), v)
                self.assertTrue(v.get("speedVisible"), v)
                self.assertEqual(v.get("advMode"), "advanced", v)
                self.assertTrue(all(v["advShown"].values()), v["advShown"])
                # Simple Mode cuts visible interactive controls dramatically (note some <details> are closed in both modes)
                ratio = float(v["simpleVisible"]) / max(1.0, float(v["advVisible"]))
                print(f"\n[PU-39] visible controls: simple={v['simpleVisible']} vs advanced={v['advVisible']} ({ratio*100:.1f}%)")
                self.assertLess(v["simpleVisible"], v["advVisible"] * 0.65, f"Expected >=35% clutter reduction: {v}")

                # Verify persistence across reload ("advanced" remembered)
                _cdp_cmd(ws_url, "Page.reload")
                time.sleep(1.2)
                re_mode = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "returnByValue": True,
                    "expression": "document.documentElement.dataset.puUiMode",
                }).get("result", {}).get("value")
                self.assertEqual(re_mode, "advanced")

                # Return cleanly to Simple Mode
                _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "returnByValue": True,
                    "expression": "document.getElementById('puUiSimpleBtn').click(); document.documentElement.dataset.puUiMode",
                })
                back_mode = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "returnByValue": True,
                    "expression": "document.documentElement.dataset.puUiMode",
                }).get("result", {}).get("value")
                self.assertEqual(back_mode, "simple")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                gw.stop()

    def test_02_responsive_simple_and_advanced_zero_overflow_and_touch_targets_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu39_resp_") as td:
            gw = _LiveGwThread(Path(td) / "pu39_r.db", seed=3902)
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
                _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe#token={tok}&admin_token={adm_tok}&ship=hesper_01&scale=1.45"})
                time.sleep(1.5)

                for ui_mode in ("simple", "advanced"):
                    _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "expression": f"document.getElementById('{'puUiSimpleBtn' if ui_mode == 'simple' else 'puUiAdvancedBtn'}').click();"
                    })
                    for vw, vh, is_mob in ((1440, 960, False), (390, 844, True), (320, 640, True)):
                        _cdp_cmd(ws_url, "Emulation.setDeviceMetricsOverride", {
                            "width": vw, "height": vh, "deviceScaleFactor": 2 if is_mob else 1, "mobile": is_mob,
                        })
                        time.sleep(0.1)
                        chk = _cdp_cmd(ws_url, "Runtime.evaluate", {
                            "returnByValue": True,
                            "expression": """(() => {
                                const overflow = document.documentElement.scrollWidth - window.innerWidth;
                                const badBtns = [...document.querySelectorAll('button, select')].filter((el) => {
                                    if (!el.getClientRects().length) return false;
                                    const r = el.getBoundingClientRect();
                                    return r.right > window.innerWidth + 3 || r.height < 34;
                                }).map((el) => ({ id: el.id || el.textContent.trim().slice(0, 18), r: Math.round(el.getBoundingClientRect().right), h: Math.round(el.getBoundingClientRect().height) }));
                                return { overflow, badBtns };
                            })()""",
                        }).get("result", {}).get("value") or {}
                        self.assertLessEqual(chk.get("overflow", 99), 2, f"{ui_mode} {vw}x{vh}@145% overflow: {chk}")
                        self.assertEqual(chk.get("badBtns"), [], f"{ui_mode} {vw}x{vh}@145% bad controls: {chk}")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
