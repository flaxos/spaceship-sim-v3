"""H-03 Verification: Remote ZeroTier session modal, URL scrubbing, WS backoff & SQLite backup rotation (ADR-154)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe import UniverseStore, create_ceres_universe  # noqa: E402
from flight_lab.universe_cli import main as pu_cli_main  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread  # noqa: E402
from tools.tactical_browser_smoke import chrome as cdp_chrome  # noqa: E402


class TestH03RemoteSessionAndBackups(unittest.TestCase):
    def test_01_rotate_backups_prunes_and_preserves_on_verify_failure(self) -> None:
        with tempfile.TemporaryDirectory(prefix="h03_bak_") as td:
            td_p = Path(td)
            db = td_p / "h03.db"
            bdir = td_p / "backups"
            world, _ = create_ceres_universe(db, npc_count=2)
            try:
                world.runtime.start()
                uid = world.runtime.universe_id
                r1 = world.store.rotate_backups(bdir, universe_id=uid, keep=2)
                self.assertTrue(r1["ok"])
                time.sleep(0.02)
                r2 = world.store.rotate_backups(bdir, universe_id=uid, keep=2)
                time.sleep(0.02)
                r3 = world.store.rotate_backups(bdir, universe_id=uid, keep=2)
                self.assertEqual(len(r3["kept"]), 2)
                self.assertEqual(len(r3["pruned"]), 1)
                self.assertEqual(r3["pruned"][0], r1["created"])
                self.assertFalse(Path(r1["created"]).exists())
                self.assertTrue(Path(r2["created"]).exists())
                self.assertTrue(Path(r3["created"]).exists())

                # Verify failed backup does NOT prune existing backups and deletes bad temp file
                with mock.patch.object(UniverseStore, "verify_backup", side_effect=RuntimeError("corrupt_test")):
                    with self.assertRaises(RuntimeError):
                        world.store.rotate_backups(bdir, universe_id=uid, keep=1)
                remaining = sorted(bdir.glob(f"{uid}_*.sqlite"))
                self.assertEqual(len(remaining), 2, remaining)
            finally:
                world.close(clean_shutdown=True)

    def test_02_cli_backup_rotate_and_upgrade_check_zero_mutation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="h03_cli_") as td:
            td_p = Path(td)
            db = td_p / "h03_cli.db"
            bdir = td_p / "baks"
            world, _ = create_ceres_universe(db, npc_count=2)
            uid = world.runtime.universe_id
            world.close(clean_shutdown=True)

            before_sha = hashlib.sha256(db.read_bytes()).hexdigest()
            rc_rot = pu_cli_main(["backup-rotate", "--db", str(db), "--backup-dir", str(bdir), "--keep", "3", "--universe-id", uid])
            self.assertEqual(rc_rot, 0)
            self.assertEqual(len(list(bdir.glob(f"{uid}_*.sqlite"))), 1)

            rc_chk = pu_cli_main(["upgrade-check", "--db", str(db), "--universe-id", uid])
            self.assertEqual(rc_chk, 0)
            after_sha = hashlib.sha256(db.read_bytes()).hexdigest()
            self.assertEqual(before_sha, after_sha, "upgrade-check must never mutate source DB")

    @unittest.skipUnless(
        bool(shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")),
        "Chrome/Chromium binary required for CDP session/reconnect verification",
    )
    def test_03_auth_modal_url_scrub_ws_reconnect_and_unstuck_buttons_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        assert chrome is not None
        with tempfile.TemporaryDirectory(prefix="h03_cdp_") as td:
            td_p = Path(td)
            fb_dir = td_p / "fb"
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(fb_dir)}):
                gw = _LiveGwThread(td_p / "h03_cdp.db", seed=5401)
                gw.start()
                try:
                    tok = gw.creds["accounts"]["captain"]["token"]

                    async def _run_cdp() -> None:
                        async with cdp_chrome(chrome, td_p, "h03-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.call("Page.addScriptToEvaluateOnNewDocument", source=(
                                "window.__ssv3TestWs = [];"
                                "const _OrigWS = window.WebSocket;"
                                "window.WebSocket = class extends _OrigWS {"
                                "  constructor(...args) { super(...args); window.__ssv3TestWs.push(this); }"
                                "};"
                            ))
                            await browser.navigate(f"{gw.url}/universe#token={tok}&ship=hesper_01")
                            await browser.wait(
                                "(document.getElementById('puStreamPill')?.textContent || '') === 'WS v4 LIVE'",
                                "Web /universe authenticates and connects WS v4 LIVE",
                                timeout=12.0,
                            )

                            async def _eval_async(expr: str):
                                r = await browser.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
                                if "exceptionDetails" in r:
                                    raise RuntimeError(r["exceptionDetails"]["text"])
                                return r["result"].get("value")

                            # 1. Verify stale busy button gets swept, auth modal opens cleanly, and sign-out scrubs #token=
                            res1 = await _eval_async("""(async () => {
                                const pill = document.getElementById('puPrincipalPill');
                                const approve = document.getElementById('puApproveBtn');
                                approve.disabled = true;
                                approve.dataset.puBusy = '1';
                                approve.dataset.puBusySince = String(Date.now() - 15000);
                                document.getElementById('puModalReconnectBtn')?.click();
                                await new Promise(r => setTimeout(r, 350));
                                const busyCleared = approve.dataset.puBusy !== '1';
                                pill.click();
                                await new Promise(r => setTimeout(r, 120));
                                const modalOpen = Boolean(document.getElementById('puAuthModal')?.open);
                                const statusTxt = document.getElementById('puModalSessionStatus')?.textContent || '';
                                document.getElementById('puModalSignOutBtn').click();
                                await new Promise(r => setTimeout(r, 120));
                                return {
                                    busyCleared,
                                    modalOpen,
                                    statusTxt,
                                    hashAfter: window.location.hash,
                                    storedAfter: localStorage.getItem('pu_ceres_bearer_token') || '',
                                };
                            })()""")
                            self.assertTrue(res1.get("busyCleared"), res1)
                            self.assertTrue(res1.get("modalOpen"), res1)
                            self.assertIn("CAPTAIN", res1.get("statusTxt", ""), res1)
                            self.assertNotIn("token=", res1.get("hashAfter", ""), res1)
                            self.assertEqual(res1.get("storedAfter"), "", res1)

                            # 2. Reload page and confirm user stays signed out
                            await browser.call("Page.reload")
                            await browser.wait(
                                "Boolean(document.getElementById('puPrincipalPill')?.hidden) && (document.getElementById('puAuthAlertTitle')?.textContent || '').includes('CONNECT')",
                                "Reload after sign-out stays signed out",
                                timeout=10.0,
                            )

                            # 3. Sign back in cleanly via fresh navigation & verify WS drop -> RECONNECTING... -> WS v4 LIVE
                            await browser.navigate("about:blank")
                            await browser.navigate(f"{gw.url}/universe#token={tok}&ship=hesper_01")
                            await browser.wait(
                                "(document.getElementById('puStreamPill')?.textContent || '') === 'WS v4 LIVE' && (window.__ssv3TestWs || []).some(w => w.readyState === 1)",
                                "Re-authenticated WS v4 LIVE tracked cleanly",
                                timeout=12.0,
                            )
                            drop_res = await _eval_async("""(async () => {
                                const ws0 = (window.__ssv3TestWs || []).find(w => w.readyState === 1);
                                const before = document.getElementById('puStreamPill')?.textContent || '';
                                ws0.close(4000, 'simulated_wan_drop');
                                await new Promise(r => setTimeout(r, 200));
                                const mid = document.getElementById('puStreamPill')?.textContent || '';
                                for (let i = 0; i < 35; i++) {
                                    if ((document.getElementById('puStreamPill')?.textContent || '') === 'WS v4 LIVE') break;
                                    await new Promise(r => setTimeout(r, 150));
                                }
                                const after = document.getElementById('puStreamPill')?.textContent || '';
                                return { before, mid, after, totalWs: window.__ssv3TestWs.length };
                            })()""")
                            self.assertEqual(drop_res.get("before"), "WS v4 LIVE", drop_res)
                            self.assertEqual(drop_res.get("mid"), "RECONNECTING…", drop_res)
                            self.assertEqual(drop_res.get("after"), "WS v4 LIVE", drop_res)
                            self.assertGreaterEqual(drop_res.get("totalWs", 0), 2, drop_res)

                    asyncio.run(_run_cdp())
                finally:
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
