"""H-04 verification: opt-in --public-hardening, single-use invites, CLI create-invite & CDP modal (ADR-155)."""
from __future__ import annotations

import asyncio
import base64
from contextlib import redirect_stdout
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe import auth as auth_mod  # noqa: E402
from flight_lab.universe.ceres_world import create_ceres_universe  # noqa: E402
from flight_lab.universe.gateway_v2 import PersistentApiGateway  # noqa: E402
from flight_lab.universe_cli import main as pu_cli_main  # noqa: E402
from tools.tactical_browser_smoke import chrome as cdp_chrome  # noqa: E402


class _HardenedGwThread:
    def __init__(self, db_path: Path, **gw_kwargs) -> None:
        self.db_path = db_path
        self.gw_kwargs = gw_kwargs
        self.port = 0
        self.url = ""
        self.creds: dict = {}
        self.world = None
        self.gw: PersistentApiGateway | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._err: BaseException | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=20.0)
        if self._err is not None:
            raise self._err

    def _run(self) -> None:
        try:
            asyncio.run(self._main())
        except BaseException as exc:
            self._err = exc
            self._ready.set()

    async def _main(self) -> None:
        world, creds = create_ceres_universe(self.db_path, npc_count=2)
        world.runtime.start()
        self.world = world
        self.creds = creds
        gw = PersistentApiGateway(
            world.runtime,
            world.store,
            world.auth,
            catalogue=world.catalogue,
            bind_host="127.0.0.1",
            port=0,
            allowed_origins=set(self.gw_kwargs.pop("allowed_origins", {"https://allowed.example"})),
            **self.gw_kwargs,
        )
        await gw.start()
        assert gw._server is not None and gw._server.sockets
        self._loop = asyncio.get_running_loop()
        self.gw = gw
        self.port = int(gw._server.sockets[0].getsockname()[1])
        self.url = f"http://127.0.0.1:{self.port}"
        self._ready.set()
        try:
            while not self._stop.is_set():
                await asyncio.sleep(0.03)
        finally:
            try:
                await gw.close()
            finally:
                world.close(clean_shutdown=True)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)
        if self._err is not None:
            raise self._err

    def run_on_owner_thread(self, fn):
        assert self._loop is not None
        fut = asyncio.run_coroutine_threadsafe(self._invoke_sync(fn), self._loop)
        return fut.result(timeout=10.0)

    @staticmethod
    async def _invoke_sync(fn):
        return fn()


def _raw_http(
    port: int,
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=6.0)
    try:
        hdrs = dict(headers or {})
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        try:
            doc = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            doc = {"raw": raw.decode("utf-8", errors="replace")}
        return int(resp.status), resp_headers, doc
    finally:
        conn.close()


def _raw_ws_handshake(port: int, headers: dict[str, str] | None = None) -> tuple[socket.socket, int, str]:
    sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
    ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
    hdrs = {
        "Host": f"127.0.0.1:{port}",
        "Upgrade": "websocket",
        "Connection": "Upgrade",
        "Sec-WebSocket-Key": ws_key,
        "Sec-WebSocket-Version": "13",
    }
    if headers:
        hdrs.update(headers)
    req = f"GET /ws/v2/stream HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
    sock.sendall(req.encode("latin1"))
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
    head = buf.decode("latin1")
    first = head.split("\r\n", 1)[0]
    code = int(first.split(" ")[1]) if len(first.split(" ")) >= 2 else 0
    return sock, code, head


class TestH04PublicHardeningAndInvites(unittest.TestCase):
    def test_01_public_hardening_headers_origin_te_body_caps_and_xff(self) -> None:
        with tempfile.TemporaryDirectory(prefix="h04_sec_") as td:
            gw = _HardenedGwThread(
                Path(td) / "h04_sec.db",
                public_hardening=True,
                trusted_proxies=set(),  # Untrusted peer: spoofed XFF must be ignored
                auth_rate_limit_per_min=2,
                http_rate_limit_per_min=50,
                max_ws_per_ip=1,
            )
            gw.start()
            try:
                # 1. Hardened security headers
                st, hdrs, _ = _raw_http(gw.port, "GET", "/health")
                self.assertEqual(st, 200)
                self.assertEqual(hdrs.get("x-frame-options"), "DENY")
                self.assertIn("frame-ancestors 'none'", hdrs.get("content-security-policy", ""))
                self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")
                self.assertEqual(hdrs.get("referrer-policy"), "no-referrer")

                # 2. Strict Origin check
                st_evil, _, doc_evil = _raw_http(gw.port, "GET", "/health", headers={"Origin": "https://evil.example"})
                self.assertEqual(st_evil, 403)
                self.assertEqual(doc_evil.get("error"), "origin_forbidden")
                st_ok, _, _ = _raw_http(gw.port, "GET", "/health", headers={"Origin": "https://allowed.example"})
                self.assertEqual(st_ok, 200)

                # 3. Transfer-Encoding rejected cleanly
                st_te, _, doc_te = _raw_http(gw.port, "POST", "/api/v2/auth/redeem-invite", body=b"", headers={"Transfer-Encoding": "chunked"})
                self.assertEqual(st_te, 400)
                self.assertEqual(doc_te.get("error"), "unsupported_transfer_encoding")

                # 4. 16 KiB unauth POST body cap (redeem-invite & arbitrary unauth POST)
                big = b"{" + b"x" * 20000 + b"}"
                st_big1, _, _ = _raw_http(
                    gw.port, "POST", "/api/v2/auth/redeem-invite", body=big, headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_big1, 413)
                st_big2, _, _ = _raw_http(
                    gw.port, "POST", "/api/v2/uat/feedback", body=big, headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_big2, 413)

                # 5. Auth rate limit ignores spoofed X-Forwarded-For from untrusted peer
                s1, _, _ = _raw_http(gw.port, "GET", "/api/v2/me", headers={"X-Forwarded-For": "198.51.100.1"})
                s2, _, _ = _raw_http(gw.port, "GET", "/api/v2/me", headers={"X-Forwarded-For": "198.51.100.2"})
                s3, h3, d3 = _raw_http(gw.port, "GET", "/api/v2/me", headers={"X-Forwarded-For": "198.51.100.3"})
                self.assertEqual((s1, s2, s3), (401, 401, 429))
                self.assertIn("retry-after", h3)
                self.assertEqual(d3.get("error"), "rate_limited")

                # 6. Per-IP concurrent WebSocket cap, non-ASCII key non-leak & slot release on close
                ws_bad, c_bad, _ = _raw_ws_handshake(gw.port, headers={"Sec-WebSocket-Key": "café"})
                ws_bad.close()
                self.assertEqual(c_bad, 400)
                # Ensure bad WS handshake did not leak slot
                ws1, c1, _ = _raw_ws_handshake(gw.port)
                self.assertEqual(c1, 101)
                try:
                    ws2, c2, h2 = _raw_ws_handshake(gw.port)
                    try:
                        self.assertEqual(c2, 429)
                        self.assertIn("Retry-After: 10", h2)
                    finally:
                        ws2.close()
                finally:
                    ws1.close()
                # Wait briefly for gateway finally block to release WS slot
                released = False
                for _ in range(30):
                    ws3, c3, _ = _raw_ws_handshake(gw.port)
                    ws3.close()
                    if c3 == 101:
                        released = True
                        break
                    time.sleep(0.05)
                self.assertTrue(released, "WS slot should be released after closing first socket")
            finally:
                gw.stop()

    def test_02_trusted_proxy_xff_and_http_rate_limit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="h04_px_") as td:
            gw = _HardenedGwThread(
                Path(td) / "h04_px.db",
                public_hardening=True,
                trusted_proxies={"127.0.0.1"},
                auth_rate_limit_per_min=20,
                http_rate_limit_per_min=2,
            )
            gw.start()
            try:
                # Appending proxy format: spoofed leftmost hop MUST NOT bypass rightmost untrusted hop bucket.
                a1, _, _ = _raw_http(gw.port, "GET", "/health", headers={"X-Forwarded-For": "198.51.100.1, 203.0.113.10"})
                a2, _, _ = _raw_http(gw.port, "GET", "/health", headers={"X-Forwarded-For": "198.51.100.2, 203.0.113.10"})
                a3, ah3, _ = _raw_http(gw.port, "GET", "/health", headers={"X-Forwarded-For": "198.51.100.3, 203.0.113.10"})
                b1, _, _ = _raw_http(gw.port, "GET", "/health", headers={"X-Forwarded-For": "203.0.113.20"})
                self.assertEqual((a1, a2, a3, b1), (200, 200, 429, 200))
                self.assertIn("retry-after", ah3)
                # Conflicting duplicate Content-Length rejected cleanly
                raw_sock = socket.create_connection(("127.0.0.1", gw.port), timeout=5.0)
                try:
                    raw_sock.sendall(
                        b"POST /api/v2/auth/redeem-invite HTTP/1.1\r\n"
                        b"Host: 127.0.0.1\r\n"
                        b"X-Forwarded-For: 203.0.113.30\r\n"
                        b"Content-Length: 2\r\nContent-Length: 10\r\n\r\n{}"
                    )
                    resp_raw = raw_sock.recv(4096).decode("latin1")
                    self.assertIn("400 Bad Request", resp_raw)
                    self.assertIn("conflicting_content_length", resp_raw)
                finally:
                    raw_sock.close()
            finally:
                gw.stop()

    def test_03_admin_invites_crud_revoke_atomic_redemption_and_cli(self) -> None:
        with tempfile.TemporaryDirectory(prefix="h04_inv_") as td:
            db_path = Path(td) / "h04_inv.db"
            gw = _HardenedGwThread(
                db_path,
                public_hardening=True,
                auth_rate_limit_per_min=30,
                http_rate_limit_per_min=200,
            )
            gw.start()
            try:
                adm_tok = gw.creds["accounts"]["admin"]["token"]
                cap_tok = gw.creds["accounts"]["captain"]["token"]
                adm_h = {"Authorization": f"Bearer {adm_tok}", "Content-Type": "application/json"}
                cap_h = {"Authorization": f"Bearer {cap_tok}", "Content-Type": "application/json"}

                # Non-admin denied
                st_g, _, _ = _raw_http(gw.port, "GET", "/api/v2/admin/invites", headers=cap_h)
                st_p, _, _ = _raw_http(gw.port, "POST", "/api/v2/admin/invites", body=b"{}", headers=cap_h)
                self.assertEqual((st_g, st_p), (403, 403))

                # Invalid ship_id / crew_roles rejected before creating invite
                before_inv_cnt = len(gw.run_on_owner_thread(lambda: gw.world.auth.list_invitations()))
                st_bs, _, d_bs = _raw_http(
                    gw.port, "POST", "/api/v2/admin/invites",
                    body=json.dumps({"ship_id": "nonexistent_99", "crew_roles": ["HELM"]}).encode("utf-8"),
                    headers=adm_h,
                )
                st_br, _, d_br = _raw_http(
                    gw.port, "POST", "/api/v2/admin/invites",
                    body=json.dumps({"ship_id": "hesper_01", "crew_roles": ["SPACE_WIZARD"]}).encode("utf-8"),
                    headers=adm_h,
                )
                self.assertEqual(st_bs, 400)
                self.assertEqual(d_bs.get("error"), "unknown_ship")
                self.assertEqual(st_br, 400)
                self.assertEqual(d_br.get("error"), "invalid_crew_roles")
                self.assertEqual(len(gw.run_on_owner_thread(lambda: gw.world.auth.list_invitations())), before_inv_cnt)
                # Empty/multi-segment revoke ID rejected cleanly with 400
                st_ri, _, d_ri = _raw_http(gw.port, "POST", "/api/v2/admin/invites/a/b/revoke", headers=adm_h)
                self.assertEqual(st_ri, 400)
                self.assertEqual(d_ri.get("error"), "invalid_invite_id")

                # Create valid invite with ship grant
                st_cr, _, d_cr = _raw_http(
                    gw.port, "POST", "/api/v2/admin/invites",
                    body=json.dumps({"target_role": "MEMBER", "ship_id": "hesper_01", "crew_roles": ["HELM", "OPS"]}).encode("utf-8"),
                    headers=adm_h,
                )
                self.assertEqual(st_cr, 200, d_cr)
                inv_id = d_cr["invite_id"]
                inv_code = d_cr["invite_code"]
                self.assertTrue(inv_code.startswith("INV-"))

                # List exposes metadata + grant, NEVER raw code or hash
                st_ls, _, d_ls = _raw_http(gw.port, "GET", "/api/v2/admin/invites", headers=adm_h)
                self.assertEqual(st_ls, 200)
                raw_ls = json.dumps(d_ls)
                self.assertNotIn(inv_code, raw_ls)
                self.assertNotIn("code_hash", raw_ls)
                self.assertEqual(d_ls["invites"][0]["grant"], {"ship_id": "hesper_01", "crew_roles": ["HELM", "OPS"]})

                # Redeem once -> succeeds, grants apply, account count +1
                before_cnt = gw.run_on_owner_thread(lambda: gw.world.store.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
                st_rd1, _, d_rd1 = _raw_http(
                    gw.port, "POST", "/api/v2/auth/redeem-invite",
                    body=json.dumps({"invite_code": inv_code, "display_name": "Belt Guest"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_rd1, 200, d_rd1)
                self.assertEqual(d_rd1.get("ship_id"), "hesper_01")
                self.assertEqual(d_rd1.get("crew_roles"), ["HELM", "OPS"])
                new_tok = d_rd1["token"]
                after_cnt1 = gw.run_on_owner_thread(lambda: gw.world.store.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
                self.assertEqual(after_cnt1, before_cnt + 1)

                # New token can read granted ship
                st_me, _, d_me = _raw_http(gw.port, "GET", "/api/v2/ships", headers={"Authorization": f"Bearer {new_tok}"})
                self.assertEqual(st_me, 200, d_me)
                self.assertIn("hesper_01", json.dumps(d_me))

                # Second redemption -> 409 and ZERO orphan account row
                st_rd2, _, d_rd2 = _raw_http(
                    gw.port, "POST", "/api/v2/auth/redeem-invite",
                    body=json.dumps({"invite_code": inv_code, "display_name": "Duplicate"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_rd2, 409, d_rd2)
                self.assertEqual(d_rd2.get("reason"), "invite_already_redeemed")
                after_cnt2 = gw.run_on_owner_thread(lambda: gw.world.store.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
                self.assertEqual(after_cnt2, after_cnt1)

                # Revoking already-redeemed invite -> 409
                st_rv_done, _, _ = _raw_http(gw.port, "POST", f"/api/v2/admin/invites/{inv_id}/revoke", headers=adm_h)
                self.assertEqual(st_rv_done, 409)

                # Create second invite via live CLI (`--url`), then revoke and verify 409 on redeem
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc_live = pu_cli_main([
                        "create-invite", "--url", gw.url, "--admin-token", adm_tok,
                        "--ship", "hesper_01", "--role", "OBSERVER",
                    ])
                self.assertEqual(rc_live, 0)
                cli_inv = json.loads(buf.getvalue())
                self.assertTrue(cli_inv["invite_code"].startswith("INV-"))

                st_rv, _, _ = _raw_http(gw.port, "POST", f"/api/v2/admin/invites/{cli_inv['invite_id']}/revoke", headers=adm_h)
                self.assertEqual(st_rv, 200)
                st_rd_rv, _, d_rd_rv = _raw_http(
                    gw.port, "POST", "/api/v2/auth/redeem-invite",
                    body=json.dumps({"invite_code": cli_inv["invite_code"], "display_name": "Too Late"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_rd_rv, 409)
                self.assertEqual(d_rd_rv.get("reason"), "invite_revoked")
                self.assertEqual(
                    gw.run_on_owner_thread(lambda: gw.world.store.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]),
                    after_cnt1,
                )

                # Simulate deterministic race right before BEGIN IMMEDIATE: loser rolls back with ZERO orphan account
                def _run_race():
                    race_inv = gw.world.auth.create_invitation("acc_admin", target_role="MEMBER")
                    orig_hash = auth_mod.hash_secret

                    def _race_hash(secret: str, **kw):
                        gw.world.store.conn.execute(
                            "UPDATE invitations SET redeemed_by='acc_captain', redeemed_utc='2026-12-26T00:00:00Z' WHERE invite_id=?",
                            (race_inv["invite_id"],),
                        )
                        gw.world.store.conn.commit()
                        return orig_hash(secret, **kw)

                    with mock.patch.object(auth_mod, "hash_secret", side_effect=_race_hash):
                        res = gw.world.auth.redeem_invitation(
                            race_inv["invite_code"], account_id="acc_loser_race", display_name="Loser",
                        )
                    orphan = gw.world.store.conn.execute("SELECT 1 FROM accounts WHERE account_id='acc_loser_race'").fetchone()
                    return res, orphan

                race_res, orphan_row = gw.run_on_owner_thread(_run_race)
                self.assertEqual(race_res, {"ok": False, "reason": "invite_already_redeemed"})
                self.assertIsNone(orphan_row, "Atomic rollback must leave zero orphan account rows")
                # Verify trade.py deferred SQLite cache commit does NOT poison caches on outer rollback
                def _verify_rollback_cache():
                    from flight_lab.universe.trade import FreightContract
                    tr = gw.world.trade
                    conn = gw.world.store.conn
                    uid = gw.world.runtime.universe_id
                    ctr = FreightContract(
                        contract_id="ctr_rb_test",
                        title="Rollback Cache Test",
                        source_station_id="ceres_low_depot",
                        dest_station_id="ceres_high_depot",
                        commodity_id="water_ice_kg",
                        quantity_minor=10,
                        reward_minor=100,
                        deadline_ns=int(gw.world.runtime.clock.sim_time_ns) + 10_000_000_000,
                    )
                    tr.contracts["ctr_rb_test"] = ctr
                    conn.execute("BEGIN IMMEDIATE")
                    tr.sync_to_sqlite(conn, uid, defer_cache_commit=True)
                    conn.execute("ROLLBACK")
                    tr.discard_sqlite_commit()
                    missing = conn.execute("SELECT 1 FROM contracts WHERE universe_id=? AND contract_id='ctr_rb_test'", (uid,)).fetchone()
                    conn.execute("BEGIN IMMEDIATE")
                    tr.sync_to_sqlite(conn, uid, defer_cache_commit=True)
                    conn.execute("COMMIT")
                    tr.finalize_sqlite_commit()
                    present = conn.execute("SELECT 1 FROM contracts WHERE universe_id=? AND contract_id='ctr_rb_test'", (uid,)).fetchone()
                    # Mutate loaded_minor without bumping revision -> cache sig MUST detect and persist updated objective_json
                    ctr.loaded_minor = 7
                    conn.execute("BEGIN IMMEDIATE")
                    tr.sync_to_sqlite(conn, uid, defer_cache_commit=True)
                    conn.execute("COMMIT")
                    tr.finalize_sqlite_commit()
                    obj_row = conn.execute("SELECT objective_json FROM contracts WHERE universe_id=? AND contract_id='ctr_rb_test'", (uid,)).fetchone()
                    tr.contracts.pop("ctr_rb_test", None)
                    conn.execute("DELETE FROM contracts WHERE universe_id=? AND contract_id='ctr_rb_test'", (uid,))
                    return missing, present, (json.loads(obj_row[0])["loaded_minor"] if obj_row else None)

                rb_miss, rb_pres, loaded_saved = gw.run_on_owner_thread(_verify_rollback_cache)
                self.assertIsNone(rb_miss)
                self.assertIsNotNone(rb_pres)
                self.assertEqual(loaded_saved, 7)
            finally:
                gw.stop()

            # Offline CLI create-invite (--db) validation + creation
            rc_bad = pu_cli_main(["create-invite", "--db", str(db_path), "--ship", "nope_01"])
            self.assertEqual(rc_bad, 1)
            rc_bad_role = pu_cli_main(["create-invite", "--db", str(db_path), "--ship", "hesper_01", "--role", "FAKE"])
            self.assertEqual(rc_bad_role, 1)
            buf_off = io.StringIO()
            with redirect_stdout(buf_off):
                rc_off = pu_cli_main([
                    "create-invite", "--db", str(db_path), "--ship", "hesper_01", "--role", "HELM,OPS",
                ])
            self.assertEqual(rc_off, 0)
            off_doc = json.loads(buf_off.getvalue())
            self.assertTrue(off_doc["ok"])
            self.assertTrue(off_doc["invite_code"].startswith("INV-"))

    @unittest.skipUnless(
        bool(shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")),
        "Chrome/Chromium binary required for CDP invite redemption verification",
    )
    def test_04_invite_redemption_modal_e2e_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        assert chrome is not None
        with tempfile.TemporaryDirectory(prefix="h04_cdp_") as td:
            td_p = Path(td)
            fb_dir = td_p / "fb"
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(fb_dir)}):
                gw = _HardenedGwThread(
                    td_p / "h04_cdp.db",
                    public_hardening=True,
                    allowed_origins=set(),
                    auth_rate_limit_per_min=20,
                    http_rate_limit_per_min=200,
                )
                gw.start()
                try:
                    adm_tok = gw.creds["accounts"]["admin"]["token"]
                    st, _, inv = _raw_http(
                        gw.port, "POST", "/api/v2/admin/invites",
                        body=json.dumps({"target_role": "MEMBER", "ship_id": "hesper_01", "crew_roles": ["HELM", "OPS"]}).encode("utf-8"),
                        headers={"Authorization": f"Bearer {adm_tok}", "Content-Type": "application/json"},
                    )
                    self.assertEqual(st, 200, inv)
                    inv_code = inv["invite_code"]

                    async def _run() -> None:
                        async with cdp_chrome(chrome, td_p, "h04-inv") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{gw.url}/universe")
                            await browser.wait(
                                "document.readyState === 'complete' && Boolean(document.getElementById('puBannerSignInBtn')) && (document.getElementById('puAuthAlertTitle')?.textContent || '').includes('CONNECT')",
                                "Unauthenticated /universe finishes module init and shows sign-in banner",
                                timeout=12.0,
                            )

                            async def _eval_async(expr: str):
                                r = await browser.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
                                if "exceptionDetails" in r:
                                    raise RuntimeError(r["exceptionDetails"]["text"])
                                return r["result"].get("value")

                            step = await _eval_async(f"""(async () => {{
                                document.getElementById('puBannerSignInBtn').click();
                                await new Promise(r => setTimeout(r, 120));
                                const open = Boolean(document.getElementById('puAuthModal')?.open);
                                document.getElementById('puInviteCodeInput').value = {json.dumps(inv_code)};
                                document.getElementById('puInviteNameInput').value = 'Ceres Guest';
                                document.getElementById('puRedeemInviteBtn').click();
                                for (let i = 0; i < 60; i++) {{
                                    if ((document.getElementById('puStreamPill')?.textContent || '') === 'WS v4 LIVE' && !Boolean(document.getElementById('puAuthModal')?.open)) break;
                                    await new Promise(r => setTimeout(r, 150));
                                }}
                                return {{
                                    open,
                                    modalAfter: Boolean(document.getElementById('puAuthModal')?.open),
                                    stream: document.getElementById('puStreamPill')?.textContent || '',
                                    principal: document.getElementById('puPrincipalPill')?.textContent || '',
                                    hasToken: Boolean(localStorage.getItem('pu_ceres_bearer_token')),
                                }};
                            }})()""")
                            self.assertTrue(step["open"], step)
                            self.assertFalse(step["modalAfter"], step)
                            self.assertEqual(step["stream"], "WS v4 LIVE", step)
                            self.assertTrue(step["hasToken"], step)
                            self.assertIn("CERES GUEST", step["principal"].upper(), step)

                    asyncio.run(_run())
                finally:
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
