"""PU-40 Verification: Plain-English Bridge Copy, Active Mission Card & Local-First Job Board (ADR-128)."""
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
)
from tests.test_pu39_simple_vs_advanced_ui import _open_chrome  # noqa: E402

FORBIDDEN_JARGON = (
    "conserved finite mass",
    "immutable custody receipts",
    "organic encounters",
    "zero-sum",
    "physical c light delay",
    "strategic transfer planner & autonomy",
    "return-after-absence",
    "atomic seat handoffs",
    "physical trade",
    "conserved arbitrage",
    "conserved player refinery",
    "conserved sol",
)


class TestPu40PlainEnglishBridgeAndMissionCard(unittest.TestCase):
    def test_01_plain_english_copy_local_first_jobs_and_active_mission_card_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu40_cdp_") as td:
            gw = _LiveGwThread(Path(td) / "pu40.db", seed=4001)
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
                time.sleep(2.0)

                # 1. Plain-English copy audit in BOTH Simple and Advanced modes + Spot Market disclosure
                copy_res = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": f"""(async () => {{
                        const errs = [];
                        window.addEventListener('error', (e) => errs.push(String(e.message || e)));
                        window.addEventListener('unhandledrejection', (e) => errs.push(String(e.reason || e)));
                        const forbidden = {list(FORBIDDEN_JARGON)!r};
                        const findJargon = (txt) => {{
                            const low = (txt || '').toLowerCase();
                            return forbidden.filter((f) => low.includes(f));
                        }};

                        const simpleText = document.body.innerText;
                        const simpleJargon = findJargon(simpleText);
                        const idleState = {{
                            state: document.getElementById('puActiveMissionCard')?.dataset.missionState,
                            badge: document.getElementById('puMissionBadge')?.textContent || '',
                            title: document.getElementById('puMissionTitle')?.textContent || '',
                            btn: document.getElementById('puMissionPrimaryBtn')?.textContent || '',
                            cancelHidden: Boolean(document.getElementById('puMissionCancelBtn')?.hidden),
                            spotWasClosed: !document.getElementById('puSpotTradeDetails')?.open,
                        }};

                        // Open Spot Market and verify separate buy/sell controls are revealed
                        document.getElementById('puSpotTradeDetails').querySelector('summary').click();
                        await new Promise(r => setTimeout(r, 80));
                        const spotOpened = Boolean(document.getElementById('puSpotTradeDetails')?.open &&
                            document.getElementById('puSpotBuyBtn')?.getClientRects().length > 0 &&
                            document.getElementById('puSpotSellBtn')?.getClientRects().length > 0);
                        document.getElementById('puSpotTradeDetails').querySelector('summary').click();

                        // Switch to Advanced mode and confirm zero jargon there too
                        document.getElementById('puUiAdvancedBtn').click();
                        await new Promise(r => setTimeout(r, 120));
                        const advJargon = findJargon(document.body.innerText);
                        document.getElementById('puUiSimpleBtn').click();
                        await new Promise(r => setTimeout(r, 80));

                        // Verify LOCAL JOBS filter defaults active and shows only Ceres jobs
                        const localPressed = document.getElementById('puContractScopeLocalBtn')?.getAttribute('aria-pressed');
                        const localOpts = [...document.getElementById('puContractSelect').options].map((o) => ({{ val: o.value, txt: o.textContent }}));

                        // Switch to ALL SOL and verify remote (non-Ceres) jobs appear
                        document.getElementById('puContractScopeAllBtn').click();
                        await new Promise(r => setTimeout(r, 80));
                        const allOpts = [...document.getElementById('puContractSelect').options].map((o) => ({{ val: o.value, txt: o.textContent }}));

                        // Back to LOCAL JOBS
                        document.getElementById('puContractScopeLocalBtn').click();
                        await new Promise(r => setTimeout(r, 80));
                        return {{ errs, simpleJargon, advJargon, idleState, spotOpened, localPressed, localOpts, allOpts }};
                    }})()""",
                }).get("result", {}).get("value") or {}

                self.assertEqual(copy_res.get("errs"), [], copy_res)
                self.assertEqual(copy_res.get("simpleJargon"), [], f"Jargon found in Simple Mode: {copy_res.get('simpleJargon')}")
                self.assertEqual(copy_res.get("advJargon"), [], f"Jargon found in Advanced Mode: {copy_res.get('advJargon')}")
                self.assertEqual(copy_res["idleState"]["state"], "idle", copy_res["idleState"])
                self.assertIn("NO ACTIVE MISSION", str(copy_res["idleState"]["badge"]).upper())
                self.assertIn("free", copy_res["idleState"]["title"].lower())
                self.assertTrue(copy_res["idleState"]["cancelHidden"])
                self.assertTrue(copy_res["idleState"]["spotWasClosed"])
                self.assertTrue(copy_res.get("spotOpened"))
                self.assertEqual(copy_res.get("localPressed"), "true")
                self.assertGreaterEqual(len(copy_res["localOpts"]), 1)
                self.assertTrue(
                    all("ceres" in o["txt"].lower() for o in copy_res["localOpts"]),
                    f"LOCAL JOBS leaked non-Ceres contracts: {copy_res['localOpts']}",
                )
                self.assertGreater(
                    len(copy_res["allOpts"]),
                    len(copy_res["localOpts"]),
                    f"ALL SOL should include remote jobs beyond local Ceres jobs: {copy_res['allOpts']}",
                )
                self.assertTrue(
                    any("saturn" in o["txt"].lower() or "enceladus" in o["txt"].lower() or "earth" in o["txt"].lower() for o in copy_res["allOpts"]),
                    f"ALL SOL missing remote system contracts: {copy_res['allOpts']}",
                )

                # 2. Accept Ceres local contract -> Active Mission Card guides Load -> advances to Dropoff -> Cancel
                flow_res = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": """(async () => {
                        const waitFor = async (fn, ms = 6000) => {
                            const t0 = Date.now();
                            while (Date.now() - t0 < ms) {
                                if (fn()) return true;
                                await new Promise(r => setTimeout(r, 120));
                            }
                            return false;
                        };
                        const sel = document.getElementById('puContractSelect');
                        sel.value = 'ctr_ceres_water_01';
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                        await new Promise(r => setTimeout(r, 100));
                        document.getElementById('puCtrAcceptBtn').click();
                        const okAcc = await waitFor(() =>
                            document.getElementById('puActiveMissionCard')?.dataset.missionState === 'active' &&
                            !document.getElementById('puMissionSteps')?.hidden
                        );
                        const afterAccept = {
                            okAcc,
                            badge: document.getElementById('puMissionBadge')?.textContent || '',
                            cost: document.getElementById('puMissionCostPill')?.textContent || '',
                            stepsCount: document.querySelectorAll('#puMissionSteps li').length,
                            step3State: document.getElementById('puMissionStep3')?.dataset.stepState,
                            primaryAction: document.getElementById('puMissionPrimaryBtn')?.dataset.missionAction,
                            primaryLabel: document.getElementById('puMissionPrimaryBtn')?.textContent || '',
                            remoteWarnHidden: Boolean(document.getElementById('puMissionRemoteWarn')?.hidden),
                        };

                        // Click primary action to LOAD cargo directly from the Active Mission Card
                        document.getElementById('puMissionPrimaryBtn').click();
                        const okLoaded = await waitFor(() => {
                            const act = document.getElementById('puMissionPrimaryBtn')?.dataset.missionAction;
                            const lbl = document.getElementById('puMissionPrimaryBtn')?.textContent || '';
                            const s3 = document.getElementById('puMissionStep3')?.dataset.stepState;
                            return (s3 === 'done' && act === 'plot_dropoff') || (act === 'none' && (lbl.includes('Loading ·') || lbl.includes('TRANSFER IN PROGRESS')));
                        }, 8000);
                        const afterLoad = {
                            okLoaded,
                            step3State: document.getElementById('puMissionStep3')?.dataset.stepState,
                            step4State: document.getElementById('puMissionStep4')?.dataset.stepState,
                            primaryAction: document.getElementById('puMissionPrimaryBtn')?.dataset.missionAction,
                            primaryLabel: document.getElementById('puMissionPrimaryBtn')?.textContent || '',
                        };

                        // Cancel via Active Mission Card
                        document.getElementById('puMissionCancelBtn').click();
                        const okCancel = await waitFor(() =>
                            document.getElementById('puActiveMissionCard')?.dataset.missionState === 'idle'
                        );

                        // Switch to ALL SOL and accept a remote Saturn/Earth contract -> verify remote warning!
                        document.getElementById('puContractScopeAllBtn').click();
                        await new Promise(r => setTimeout(r, 100));
                        const remoteOpt = [...sel.options].find((o) => /enceladus|saturn|earth|luna/i.test(o.textContent));
                        let remoteWarn = { found: false };
                        if (remoteOpt) {
                            sel.value = remoteOpt.value;
                            sel.dispatchEvent(new Event('change', { bubbles: true }));
                            await new Promise(r => setTimeout(r, 100));
                            document.getElementById('puCtrAcceptBtn').click();
                            const okRem = await waitFor(() =>
                                document.getElementById('puActiveMissionCard')?.dataset.missionState === 'warn' &&
                                !document.getElementById('puMissionRemoteWarn')?.hidden
                            );
                            remoteWarn = {
                                found: true,
                                okRem,
                                cid: remoteOpt.value,
                                warnText: document.getElementById('puMissionRemoteWarn')?.textContent || '',
                            };
                            document.getElementById('puMissionCancelBtn').click();
                            await waitFor(() => document.getElementById('puActiveMissionCard')?.dataset.missionState === 'idle');
                        }
                        return { afterAccept, afterLoad, okCancel, remoteWarn };
                    })()""",
                }).get("result", {}).get("value") or {}

                aa = flow_res["afterAccept"]
                self.assertTrue(aa["okAcc"], flow_res)
                self.assertIn("ACTIVE MISSION", aa["badge"])
                self.assertIn("CARGO PROVIDED", aa["cost"])
                self.assertEqual(aa["stepsCount"], 4)
                self.assertEqual(aa["step3State"], "active", aa)
                self.assertEqual(aa["primaryAction"], "load", aa)
                self.assertTrue(aa["remoteWarnHidden"])

                al = flow_res["afterLoad"]
                self.assertTrue(al["okLoaded"], flow_res)
                if al["primaryAction"] == "plot_dropoff":
                    self.assertEqual(al["step3State"], "done")
                    self.assertEqual(al["step4State"], "active")
                    self.assertIn("dropoff", al["primaryLabel"].lower())
                else:
                    self.assertEqual(al["primaryAction"], "none")
                    self.assertIn("loading", al["primaryLabel"].lower())
                self.assertTrue(flow_res["okCancel"], flow_res)

                rw = flow_res["remoteWarn"]
                self.assertTrue(rw["found"], rw)
                self.assertTrue(rw["okRem"], rw)
                self.assertIn("different system", rw["warnText"].lower())
                self.assertIn("ceres", rw["warnText"].lower())
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                gw.stop()

    def test_02_responsive_active_mission_card_zero_overflow_and_touch_targets_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu40_resp_") as td:
            gw = _LiveGwThread(Path(td) / "pu40_r.db", seed=4002)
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
                time.sleep(1.8)

                # Accept a local contract so the full 4-step Active Mission Card + Cancel button are visible
                _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "expression": """(async () => {
                        const sel = document.getElementById('puContractSelect');
                        sel.value = 'ctr_ceres_water_01';
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                        await new Promise(r => setTimeout(r, 100));
                        document.getElementById('puCtrAcceptBtn').click();
                        await new Promise(r => setTimeout(r, 600));
                    })()""",
                })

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
                                const card = document.getElementById('puActiveMissionCard');
                                const cardOverflow = card ? (card.scrollWidth - card.clientWidth) : 0;
                                const badBtns = [...document.querySelectorAll('button, select')].filter((el) => {
                                    if (!el.getClientRects().length) return false;
                                    const r = el.getBoundingClientRect();
                                    return r.right > window.innerWidth + 3 || r.height < 34;
                                }).map((el) => ({ id: el.id || el.textContent.trim().slice(0, 18), r: Math.round(el.getBoundingClientRect().right), h: Math.round(el.getBoundingClientRect().height) }));
                                return { overflow, cardOverflow, badBtns };
                            })()""",
                        }).get("result", {}).get("value") or {}
                        self.assertLessEqual(chk.get("overflow", 99), 2, f"{ui_mode} {vw}x{vh}@145% overflow: {chk}")
                        self.assertLessEqual(chk.get("cardOverflow", 99), 2, f"{ui_mode} {vw}x{vh}@145% card overflow: {chk}")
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
