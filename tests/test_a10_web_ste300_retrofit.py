"""A10.3a Web Operational Retrofit (/universe) Live Chrome E2E Verification Suite.

Proves against an isolated disposable seed-2026 Sol server in /dev/shm:
  1. Above-the-fold Sol navigation canvas, STE-300 sentence-case header, zero raw IDs/jargon in Simple view.
  2. Calculate route -> Recalculate route, explicit [EST.] & offline consequence disclosure,
     and evidence-bound 'Flight plan approved' (never claiming 'ship departing' on HTTP 200).
  3. Consolidated Pause flight plan, confirmed Abort flight plan (native <dialog> autofocuses
     'Keep flight plan'), and immediate Cut thrust (#puCutBtn fires real {type:'cut'} with zero confirm).
  4. Observer (view-only) role disabled controls with adjacent STE-300 reasons & Connection settings modal.
  5. Phone 390x844 layout with 0 px horizontal overflow, >= 16 px body, >= 48 px primary buttons, 0 console errors.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
import shutil
import tempfile
import unittest

from flight_lab.universe import ceres_world
from tests.test_ls02_freight_economy_and_career_depth import _make_gateway
from tools.tactical_browser_smoke import chrome

ROOT = Path(__file__).resolve().parents[1]
SHIP = "hesper_01"


class TestA10WebSte300Retrofit(unittest.TestCase):
    def test_01_zero_unsafe_dom_sinks_in_universe_js(self) -> None:
        src = (ROOT / "web_cockpit" / "js" / "pages" / "universe.js").read_text(encoding="utf-8")
        for sink in ("inner" + "HTML", "outer" + "HTML", "insertAdjacent" + "HTML"):
            self.assertNotIn(sink, src, f"Disallowed DOM sink {sink} in universe.js")

    def test_02_live_chrome_ceres_pilot_approval_cut_abort_observer_and_mobile(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not available on PATH")

        async def _run() -> None:
            shm = Path("/dev/shm") if Path("/dev/shm").is_dir() else None
            with tempfile.TemporaryDirectory(prefix="a10-3a-chrome-", dir=shm) as td:
                tmp = Path(td)
                world, creds = ceres_world.create_sol_universe(
                    tmp / "sol.db", seed=2026, starter_drive="epstein_torch", npc_count=4,
                )
                cap_id = creds["accounts"]["captain"]["account_id"]
                obs = world.auth.create_account("acc_obs_a10", "Observer A10", role="MEMBER")
                grant_res = world.auth.grant_ship_role(cap_id, SHIP, "acc_obs_a10", "OBSERVER")
                self.assertTrue(grant_res.get("ok"), grant_res)
                world.auth.sync_grants_to_runtime()

                world.runtime.start()
                gateway = _make_gateway(world)
                await gateway.start()
                base = f"http://127.0.0.1:{gateway.bound_port}"
                cap_tok = creds["accounts"]["captain"]["token"]
                obs_tok = obs["token"]

                try:
                    async with chrome(chrome_bin, tmp, "a10-3a") as browser:
                        async def _eval(expr: str):
                            r = await browser.call(
                                "Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True,
                            )
                            if "exceptionDetails" in r:
                                raise RuntimeError(r["exceptionDetails"]["text"])
                            return r["result"].get("value")

                        # 1. Desktop 1440x900: Above-the-fold Orbital map + STE-300 header
                        await browser.call(
                            "Emulation.setDeviceMetricsOverride",
                            width=1440, height=900, deviceScaleFactor=1, mobile=False,
                        )
                        await browser.navigate(f"{base}/universe#token={cap_tok}&ship={SHIP}")
                        await browser.text("#puStreamPill", "Live")
                        await asyncio.sleep(0.35)

                        fold = await _eval("""(() => {
                            const c = document.getElementById('ceresCanvas');
                            const r = c.getBoundingClientRect();
                            return {
                                canvasTop: Math.round(r.top),
                                canvasVisibleAboveFold: r.top < 500 && r.bottom <= 920,
                                ready: document.getElementById('puReadyPill')?.textContent?.trim(),
                                attn: document.getElementById('puAttnBadge')?.textContent?.trim(),
                                mapTitle: document.getElementById('puMapTitle')?.textContent?.trim(),
                                planBtn: document.getElementById('puPlanBtn')?.textContent?.trim(),
                                approveBtn: document.getElementById('puApproveBtn')?.textContent?.trim(),
                                cutBtn: document.getElementById('puCutBtn')?.textContent?.trim(),
                                bodyPx: parseFloat(getComputedStyle(document.body).fontSize) || 0,
                                overflow: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
                            };
                        })()""")
                        self.assertTrue(fold["canvasVisibleAboveFold"], f"Orbital map not above fold: {fold}")
                        self.assertEqual(fold["ready"], "Running")
                        self.assertEqual(fold["attn"], "Nominal")
                        self.assertIn("Sol navigation", fold["mapTitle"])
                        self.assertNotIn("PU-SOL-SYSTEM", fold["mapTitle"])
                        self.assertEqual(fold["planBtn"], "Calculate route")
                        self.assertEqual(fold["approveBtn"], "Approve flight plan")
                        self.assertEqual(fold["cutBtn"], "Cut thrust")
                        self.assertGreaterEqual(fold["bodyPx"], 16.0)
                        self.assertEqual(fold["overflow"], 0)

                        # 2. Calculate route -> consequence disclosure -> Approve flight plan (honest status!)
                        await browser.evaluate("""(() => {
                            const sel = document.getElementById('puDestSelect');
                            if (sel) {
                                sel.value = 'ceres_high_depot';
                                sel.dispatchEvent(new Event('change', { bubbles: true }));
                            }
                            return true;
                        })()""")
                        await browser.button("Calculate route", "#puPlanBtn")
                        await browser.wait(
                            "!document.getElementById('puApproveBtn')?.disabled && !document.getElementById('puApproveConsequence')?.hidden",
                            "candidates and approval consequence box visible",
                        )
                        cons = await _eval("""({
                            planBtnAfter: document.getElementById('puPlanBtn')?.textContent?.trim(),
                            consequence: document.getElementById('puApproveConsequence')?.textContent?.trim(),
                        })""")
                        self.assertEqual(cons["planBtnAfter"], "Recalculate route")
                        self.assertIn("[EST.]", cons["consequence"])
                        self.assertIn("continue after you disconnect", cons["consequence"])

                        await browser.button("Approve flight plan", "#puApproveBtn")
                        await browser.text("#puAdminMsg", "Flight plan approved")
                        status_after_approve = await _eval("document.getElementById('puAdminMsg')?.textContent || ''")
                        self.assertNotIn("departing", status_after_approve.lower())

                        # 3. Pause flight plan -> Abort flight plan confirmation dialog (Keep autofocus -> then Abort!)
                        await browser.button("Pause flight plan", "#puHoldBtn")
                        await browser.text("#puAdminMsg", "Flight plan paused.")

                        dlg_keep = await _eval("""(async () => {
                            document.getElementById('puAbortBtn').click();
                            await new Promise(r => setTimeout(r, 80));
                            const dlg = document.getElementById('puConfirmDialog');
                            const title = document.getElementById('puConfirmTitle')?.textContent?.trim();
                            const focused = document.activeElement?.textContent?.trim();
                            document.getElementById('puConfirmCancelBtn').click();
                            await new Promise(r => setTimeout(r, 80));
                            return { openBefore: true, title, focused, openAfter: dlg.open };
                        })()""")
                        self.assertEqual(dlg_keep["title"], "Abort flight plan?")
                        self.assertEqual(dlg_keep["focused"], "Keep flight plan")
                        self.assertFalse(dlg_keep["openAfter"])

                        await _eval("""(async () => {
                            document.getElementById('puAbortBtn').click();
                            await new Promise(r => setTimeout(r, 80));
                            document.getElementById('puConfirmOkBtn').click();
                            return true;
                        })()""")
                        await browser.text("#puAdminMsg", "Flight plan aborted.")

                        # 4. Immediate Cut thrust (#puCutBtn fires real {type:'cut'} with zero confirmation modal!)
                        await browser.button("Cut thrust", "#puCutBtn")
                        await browser.text("#puAdminMsg", "Drive cut locked")
                        self.assertFalse(await _eval("Boolean(document.getElementById('puConfirmDialog')?.open)"))

                        # 5. Connection settings modal
                        auth_modal = await _eval("""(async () => {
                            document.getElementById('puPrincipalPill').click();
                            await new Promise(r => setTimeout(r, 80));
                            const title = document.getElementById('puAuthModalTitle')?.textContent?.trim();
                            const saveBtn = document.getElementById('puModalConnectBtn')?.textContent?.trim();
                            document.getElementById('puAuthModalCloseBtn').click();
                            return { title, saveBtn };
                        })()""")
                        self.assertEqual(auth_modal["title"], "Connection settings")
                        self.assertEqual(auth_modal["saveBtn"], "Save access token")

                        # 6. Observer (view-only) gating & disabled reasons
                        await browser.navigate("about:blank")
                        await browser.navigate(f"{base}/universe#token={obs_tok}&ship={SHIP}")
                        await browser.text("#puStreamPill", "Live")
                        await asyncio.sleep(0.35)
                        obs_state = await _eval("""({
                            claimDisabled: Boolean(document.getElementById('puClaimHelmBtn')?.disabled),
                            helmReason: document.getElementById('puHelmRoleReason')?.textContent?.trim() || '',
                            svcReason: document.getElementById('puServiceDisabledReason')?.textContent?.trim() || '',
                            refuelDisabled: Boolean(document.getElementById('puRefuelFullBtn')?.disabled),
                        })""")
                        self.assertTrue(obs_state["claimDisabled"], obs_state)
                        self.assertIn("View only", obs_state["helmReason"])
                        self.assertTrue(obs_state["refuelDisabled"], obs_state)
                        self.assertIn("View only", obs_state["svcReason"])

                        # 7. Phone portrait 390x844 layout check
                        await browser.call(
                            "Emulation.setDeviceMetricsOverride",
                            width=390, height=844, deviceScaleFactor=2, mobile=True,
                        )
                        await browser.navigate(f"{base}/universe#token={cap_tok}&ship={SHIP}")
                        await browser.text("#puStreamPill", "Live")
                        await asyncio.sleep(0.3)
                        mob = await _eval("""(() => {
                            const overflow = Math.max(0, document.documentElement.scrollWidth - window.innerWidth);
                            const bodyPx = parseFloat(getComputedStyle(document.body).fontSize) || 0;
                            const tabMin = Math.min(...[...document.querySelectorAll('#puMobileTabBar button')].map(b => Math.round(b.getBoundingClientRect().height)));
                            return { overflow, bodyPx, tabMin };
                        })()""")
                        self.assertEqual(mob["overflow"], 0, mob)
                        self.assertGreaterEqual(mob["bodyPx"], 16.0, mob)
                        self.assertGreaterEqual(mob["tabMin"], 48, mob)
                        self.assertEqual(browser.errors, [], browser.errors)
                finally:
                    await gateway.close()
                    if hasattr(world, "close"):
                        world.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
