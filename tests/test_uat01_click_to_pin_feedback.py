"""UAT-01 Verification: Click-to-Pin Feedback store, REST APIs, CLI & Chrome CDP overlay (ADR-149)."""
from __future__ import annotations

import asyncio
import base64
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.creation.studio_server import CreatorStudioServer  # noqa: E402
from flight_lab.uat_feedback import (  # noqa: E402
    INBOX_JSONL_NAME,
    INBOX_MD_NAME,
    MAX_PNG_BYTES,
    list_feedback_entries,
    main as uat_cli_main,
    save_feedback_entry,
    update_feedback_status,
)
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import (  # noqa: E402
    _LiveGwThread,
    _cdp_cmd,
    _http_json,
)
from tests.test_pu39_simple_vs_advanced_ui import _open_chrome  # noqa: E402

# Minimal valid 1x1 transparent PNG
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


class _CreatorThread:
    def __init__(self, content_dir: Path) -> None:
        self.content_dir = content_dir
        self.url = ""
        self._loop: asyncio.AbstractEventLoop | None = None
        self._srv: CreatorStudioServer | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        srv = CreatorStudioServer(bind_host="127.0.0.1", port=0, content_dir=self.content_dir)
        self._srv = srv
        host, port = loop.run_until_complete(srv.start())
        self.url = f"http://{host}:{port}"
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(srv.close())
            loop.close()

    def start(self) -> None:
        self._thread.start()
        assert self._ready.wait(timeout=5.0)

    def stop(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5.0)


class TestUat01ClickToPinFeedback(unittest.TestCase):
    def test_01_store_png_validation_markdown_and_cli(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uat01_store_") as td:
            fb_dir = Path(td) / "fb"
            bad_note = save_feedback_entry({"note": "   "}, base_dir=fb_dir)
            self.assertFalse(bad_note["ok"])
            self.assertEqual(bad_note["http_status"], 400)

            bad_png = save_feedback_entry(
                {"note": "bad png", "screenshot_png_b64": base64.b64encode(b"NOTAPNG").decode("ascii")},
                base_dir=fb_dir,
            )
            self.assertFalse(bad_png["ok"])
            self.assertEqual(bad_png["error"], "invalid_png")

            huge_png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * (MAX_PNG_BYTES + 10)).decode("ascii")
            too_big = save_feedback_entry({"note": "huge", "screenshot_png_b64": huge_png}, base_dir=fb_dir)
            self.assertFalse(too_big["ok"])
            self.assertEqual(too_big["http_status"], 413)

            res = save_feedback_entry(
                {
                    "surface": "web_universe",
                    "category": "confusing_copy",
                    "severity": "annoying",
                    "uat_step_id": "UAT-UX-01",
                    "note": "BCI:ceres label looks like internal debug text.",
                    "element": {"selector": "#puFramePill", "tag": "span", "text": "BCI:ceres", "rect": {"x": 10, "y": 20, "w": 80, "h": 24}},
                    "context": {"ship_id": "hesper_01", "ui_mode": "simple", "recent_errors": ["TypeError: sample"]},
                    "screenshot_png_b64": "data:image/png;base64," + base64.b64encode(TINY_PNG).decode("ascii"),
                },
                base_dir=fb_dir,
                principal_id="acc_captain",
                principal_role="CAPTAIN",
                server_build="pu-51",
            )
            self.assertTrue(res["ok"], res)
            eid = res["entry"]["id"]
            self.assertTrue((fb_dir / INBOX_JSONL_NAME).exists())
            md_txt = (fb_dir / INBOX_MD_NAME).read_text(encoding="utf-8")
            self.assertIn(eid, md_txt)
            self.assertIn("BCI:ceres label looks like internal debug text.", md_txt)
            self.assertTrue((fb_dir / "captures" / f"{eid}.png").read_bytes().startswith(b"\x89PNG"))

            upd = update_feedback_status(eid, "FIXED", resolution_note="Replaced with Ceres Local Orbit", base_dir=fb_dir)
            self.assertTrue(upd["ok"], upd)
            self.assertEqual(upd["entry"]["status"], "FIXED")
            self.assertEqual(len(list_feedback_entries(fb_dir, status="OPEN")), 0)
            self.assertEqual(len(list_feedback_entries(fb_dir, status="FIXED")), 1)
            self.assertIn("Replaced with Ceres Local Orbit", (fb_dir / INBOX_MD_NAME).read_text(encoding="utf-8"))

            rc = uat_cli_main(["list", "--dir", str(fb_dir), "--status", "FIXED"])
            self.assertEqual(rc, 0)
            rc_p = uat_cli_main(["path", "--dir", str(fb_dir)])
            self.assertEqual(rc_p, 0)

    def test_02_gateway_rbac_and_creator_feedback_endpoints(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uat01_api_") as td:
            fb_dir = Path(td) / "fb"
            c_dir = Path(td) / "content"
            c_dir.mkdir(exist_ok=True)
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(fb_dir)}):
                gw = _LiveGwThread(Path(td) / "uat01.db", seed=5101)
                gw.start()
                cs = _CreatorThread(c_dir)
                cs.start()
                try:
                    cap_tok = gw.creds["accounts"]["captain"]["token"]
                    adm_tok = gw.creds["accounts"]["admin"]["token"]
                    obs_tok = gw.extra.get("obs_tok") or gw.extra.get("obs_token", "")
                    self.assertTrue(obs_tok)

                    # Unauthenticated -> 401
                    st_401, _ = _http_json(
                        f"{gw.url}/api/v2/uat/feedback",
                        method="POST",
                        body={"note": "no auth"},
                    )
                    self.assertEqual(st_401, 401)

                    # Observer CAN submit feedback
                    st_obs, d_obs = _http_json(
                        f"{gw.url}/api/v2/uat/feedback",
                        method="POST",
                        headers={"Authorization": f"Bearer {obs_tok}"},
                        body={"surface": "web_universe", "category": "bug", "severity": "nit", "note": "Observer pin works"},
                    )
                    self.assertEqual(st_obs, 200, d_obs)
                    eid = d_obs["entry"]["id"]

                    # Captain can list, CANNOT change status (403 admin_required)
                    st_list, d_list = _http_json(f"{gw.url}/api/v2/uat/feedback", headers={"Authorization": f"Bearer {cap_tok}"})
                    self.assertEqual(st_list, 200, d_list)
                    self.assertEqual(d_list["open_count"], 1)

                    st_403, _ = _http_json(
                        f"{gw.url}/api/v2/uat/feedback/{eid}/status",
                        method="POST",
                        headers={"Authorization": f"Bearer {cap_tok}"},
                        body={"status": "FIXED"},
                    )
                    self.assertEqual(st_403, 403)

                    # Admin CAN resolve
                    st_adm, d_adm = _http_json(
                        f"{gw.url}/api/v2/uat/feedback/{eid}/status",
                        method="POST",
                        headers={"Authorization": f"Bearer {adm_tok}"},
                        body={"status": "TRIAGED", "resolution_note": "Confirmed"},
                    )
                    self.assertEqual(st_adm, 200, d_adm)
                    self.assertEqual(d_adm["entry"]["status"], "TRIAGED")

                    # Creator Studio server serves JS + accepts feedback
                    st_cr, d_cr = _http_json(
                        f"{cs.url}/api/v2/uat/feedback",
                        method="POST",
                        body={"surface": "web_creator", "category": "idea", "note": "Creator studio pin"},
                    )
                    self.assertEqual(st_cr, 200, d_cr)
                    self.assertTrue(d_cr["ok"])
                finally:
                    cs.stop()
                    gw.stop()

    def test_03_web_universe_and_creator_click_to_pin_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for CDP verification")
        with tempfile.TemporaryDirectory(prefix="uat01_cdp_") as td:
            fb_dir = Path(td) / "fb"
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(fb_dir)}):
                gw = _LiveGwThread(Path(td) / "uat01_cdp.db", seed=5102)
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
                    time.sleep(1.5)

                    res = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "awaitPromise": True,
                        "returnByValue": True,
                        "expression": """(async () => {
                            const btn = document.getElementById('uatFeedbackBtn');
                            if (!btn) return { ok: false, step: 'missing_btn' };
                            btn.click();
                            await new Promise(r => setTimeout(r, 80));
                            const bannerVis = !document.getElementById('uatPickBanner').hidden;
                            const target = document.getElementById('puClockPill');
                            target.click();
                            await new Promise(r => setTimeout(r, 120));
                            const dlg = document.getElementById('uatFeedbackDialog');
                            const summary = document.getElementById('uatFbElementSummary').textContent;
                            document.getElementById('uatFbCategory').value = 'confusing_copy';
                            document.getElementById('uatFbNote').value = 'Clock pill test pin from CDP';
                            document.getElementById('uatFbSubmitBtn').click();
                            await new Promise(r => setTimeout(r, 400));
                            return {
                                ok: true,
                                bannerVis,
                                dlgWasOpen: dlg.open,
                                summary,
                                status: document.getElementById('uatFbStatus').textContent,
                            };
                        })()""",
                    }).get("result", {}).get("value") or {}
                    self.assertTrue(res.get("ok"), res)
                    self.assertTrue(res.get("bannerVis"), res)
                    self.assertIn("#puClockPill", res.get("summary", ""), res)
                    entries = list_feedback_entries(fb_dir)
                    self.assertEqual(len(entries), 1, entries)
                    self.assertEqual(entries[0]["category"], "confusing_copy")
                    self.assertEqual(entries[0]["element"].get("selector"), "#puClockPill")
                    self.assertIn("Clock pill test pin from CDP", (fb_dir / INBOX_MD_NAME).read_text(encoding="utf-8"))

                    # Verify zero innerHTML usage in uat_feedback.js
                    js_src = (ROOT / "web_cockpit" / "js" / "uat_feedback.js").read_text(encoding="utf-8")
                    self.assertNotIn("innerHTML", js_src)

                    # Verify /creator includes #uatFeedbackBtn
                    _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/creator"})
                    time.sleep(0.8)
                    cr_ok = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "returnByValue": True,
                        "expression": "Boolean(document.getElementById('uatFeedbackBtn') && window.__ssv3UatFeedback)",
                    }).get("result", {}).get("value")
                    self.assertTrue(cr_ok, "Creator page missing #uatFeedbackBtn or __ssv3UatFeedback")
                finally:
                    proc.terminate()
                    proc.wait(timeout=5)
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
