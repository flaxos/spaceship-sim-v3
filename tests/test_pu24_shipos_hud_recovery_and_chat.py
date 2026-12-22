"""PU-24 · Persistent Universe ShipOS Backup Terminal (~), HUD-Out Recovery & Synced Crew Chat (ADR-112)."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from flight_lab.motion import add
from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, encode_v4_frame, fit_v4_frame_budget


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return int(exc.code), json.loads(raw)
        except Exception:
            return int(exc.code), {"raw": raw}


def _cdp_eval(ws_url: str, expr: str, *, timeout: float = 15.0):
    import base64
    import struct
    from urllib.parse import urlparse

    parsed = urlparse(ws_url)
    sock = socket.create_connection((parsed.hostname or "127.0.0.1", int(parsed.port or 80)), timeout=timeout)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        hs = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(hs.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("cdp_eof")
            buf += chunk
        buf = buf.split(b"\r\n\r\n", 1)[1]

        def _send(obj: dict) -> None:
            payload = json.dumps(obj).encode("utf-8")
            mask = os.urandom(4)
            hdr = bytearray([0x81])
            n = len(payload)
            if n < 126:
                hdr.append(0x80 | n)
            elif n < 65536:
                hdr.append(0x80 | 126)
                hdr.extend(struct.pack("!H", n))
            else:
                hdr.append(0x80 | 127)
                hdr.extend(struct.pack("!Q", n))
            hdr.extend(mask)
            masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            sock.sendall(bytes(hdr) + masked)

        def _recv() -> dict:
            nonlocal buf
            while True:
                while len(buf) < 2:
                    chunk = sock.recv(65536)
                    if not chunk:
                        raise RuntimeError("cdp_closed")
                    buf += chunk
                b1, b2 = buf[0], buf[1]
                masked = (b2 & 0x80) != 0
                length = b2 & 0x7F
                idx = 2
                if length == 126:
                    while len(buf) < 4:
                        buf += sock.recv(65536)
                    length = struct.unpack("!H", buf[2:4])[0]
                    idx = 4
                elif length == 127:
                    while len(buf) < 10:
                        buf += sock.recv(65536)
                    length = struct.unpack("!Q", buf[2:10])[0]
                    idx = 10
                total = idx + (4 if masked else 0) + length
                while len(buf) < total:
                    chunk = sock.recv(65536)
                    if not chunk:
                        raise RuntimeError("cdp_closed")
                    buf += chunk
                raw = buf[idx:total]
                buf = buf[total:]
                if masked:
                    m = raw[:4]
                    raw = bytes(b ^ m[i % 4] for i, b in enumerate(raw[4:]))
                if (b1 & 0x0F) == 1:
                    return json.loads(raw.decode("utf-8"))

        _send({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {"expression": expr, "awaitPromise": True, "returnByValue": True},
        })
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            msg = _recv()
            if msg.get("id") == 1:
                if "exceptionDetails" in msg.get("result", {}):
                    raise RuntimeError(f"cdp_js_exception:{msg['result']['exceptionDetails']}")
                return msg.get("result", {}).get("result", {}).get("value")
        raise TimeoutError("cdp_eval_timeout")
    finally:
        sock.close()


class _GatewayThread:
    def __init__(self, db_path: Path, *, seed: int = 51, setup_fn=None) -> None:
        self.db_path = db_path
        self.seed = seed
        self.setup_fn = setup_fn
        self.world = None
        self.creds: dict = {}
        self.extra: dict = {}
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_evt: asyncio.Event | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()
        assert self._ready.wait(timeout=8.0), "gateway failed to start"

    def run_on_loop(self, fn):
        fut = asyncio.run_coroutine_threadsafe(self._invoke(fn), self._loop)
        return fut.result(timeout=8.0)

    async def _invoke(self, fn):
        return fn(self.world)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._stop_evt = asyncio.Event()
        w, toks = create_ceres_universe(self.db_path, seed=self.seed, starter_drive="epstein_torch")
        self.world = w
        self.creds = toks
        if self.setup_fn is not None:
            self.extra = self.setup_fn(w, toks) or {}
        gw = PersistentApiGateway(
            w.runtime,
            w.store,
            w.auth,
            w.catalogue,
            bind_host="127.0.0.1",
            port=self.port,
            recovery_mgr=w.recovery,
            planner_handler=w.autonomy.request_transfer_plans,
            autonomy_handler=w.autonomy,
            service_handler=w.services,
            comms_handler=w.comms,
            logistics_handler=w.logistics,
            combat_handler=w.combat,
            commission_replacement_handler=w.commission_replacement_ship,
            metrics_handler=w.collect_operational_metrics,
            director_handler=w.director,
        )

        async def _main() -> None:
            await gw.start()
            self._ready.set()
            assert self._stop_evt is not None
            await self._stop_evt.wait()
            await gw.close()
            w.close()

        loop.run_until_complete(_main())
        loop.close()

    def stop(self) -> None:
        if self._loop is not None and self._stop_evt is not None:
            self._loop.call_soon_threadsafe(self._stop_evt.set)
        self._thread.join(timeout=6.0)


class Pu24ShipOsHudRecoveryAndChatTests(unittest.TestCase):
    def test_hud_emp_blackout_shipos_recovery_fow_chat_and_sqlite_reload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu24_shipos.db"
            world, _ = create_ceres_universe(db, seed=51, starter_drive="epstein_torch", player_ships=2)
            sid = "hesper_01"
            acct = "acc_captain"
            sess = f"{acct}:sos_s1"

            # 1. Inject real CS-04 Live Director hud_emp_blackout onto hesper_01
            f_code, fault = world.director.inject_fault(
                {"ship_id": sid, "fault_kind": "hud_emp_blackout", "severity": 1.0},
                admin_principal_id="acc_admin",
            )
            self.assertEqual(f_code, 200, fault)
            self.assertTrue(fault["ok"], fault)
            actor = world.runtime.registry.get(sid).actor
            self.assertFalse(actor.systems.hud_bus_online)

            # Verify bridge_view emits hud_bus_online == False
            bv_dark = build_bridge_view(
                account_id=acct, ship_id=sid, runtime=world.runtime, auth=world.auth,
                catalogue=world.catalogue, scheduler=world.scheduler, combat=world.combat, trade=world.trade,
            )
            self.assertFalse(bv_dark["combat"]["hud_bus_online"])

            # Verify ShipOS `status` and `alerts` diagnose HUD blackout clearly
            r_stat = world.execute_shipos(sid, principal_id=acct, session=sess, line="status")
            self.assertTrue(r_stat["ok"])
            self.assertTrue(any("HUD TRIPPED" in ln for ln in r_stat["lines"]), r_stat["lines"])
            r_al = world.execute_shipos(sid, principal_id=acct, session=sess, line="alerts")
            self.assertTrue(r_al["ok"])
            self.assertTrue(any("HUD BUS TRIPPED" in ln for ln in r_al["lines"]), r_al["lines"])

            # Verify HUD blackout persists across SQLite close & reopen!
            world.close(clean_shutdown=True)
            world2 = open_ceres_universe(db)
            try:
                a2 = world2.runtime.registry.get(sid).actor
                n2 = world2.scheduler.nodes[sid]
                self.assertFalse(a2.systems.hud_bus_online, "HUD bus blackout must survive SQLite reload")

                # Battery empty -> breaker hud reset must refuse honestly (no free power cheat!)
                saved_bat = float(n2.engineering.battery_j)
                n2.engineering.battery_j = 100_000.0
                r_low = world2.execute_shipos(sid, principal_id=acct, session=sess, line="breaker hud reset")
                self.assertFalse(r_low["ok"])
                self.assertEqual(r_low["reason"], "insufficient_battery")
                self.assertFalse(a2.systems.hud_bus_online)

                # With battery available -> `breaker hud reset` debits 0.5 MJ and restores HUD!
                n2.engineering.battery_j = max(saved_bat, 4_000_000.0)
                bat_pre = float(n2.engineering.battery_j)
                r_rst = world2.execute_shipos(sid, principal_id=acct, session=sess, line="breaker hud reset")
                self.assertTrue(r_rst["ok"], r_rst)
                self.assertTrue(a2.systems.hud_bus_online)
                self.assertLess(float(n2.engineering.battery_j), bat_pre - 499_000.0)

                # 2. Verify ShipOS helm, engineering, ops, plan preview & natural phrase execution
                self.assertTrue(world2.execute_shipos(sid, principal_id=acct, session=sess, line="undock")["ok"])
                self.assertTrue(world2.execute_shipos(sid, principal_id=acct, session=sess, line="claim helm")["ok"])
                r_fb = world2.execute_shipos(sid, principal_id=acct, session=sess, line="flipburn 3")
                self.assertTrue(r_fb["ok"], r_fb)
                self.assertEqual(a2.assist.mode, "HARD_FLIP_BURN")
                self.assertEqual(a2.assist.phase, "BRACE")
                self.assertTrue(world2.execute_shipos(sid, principal_id=acct, session=sess, line="abort")["ok"])
                self.assertTrue(world2.execute_shipos(sid, principal_id=acct, session=sess, line="rad ret")["ok"])
                self.assertFalse(n2.engineering.radiator_deployed)
                self.assertTrue(world2.execute_shipos(sid, principal_id=acct, session=sess, line="seal drive_bay")["ok"])
                self.assertTrue(a2.compartments.get("drive_bay").hatch_sealed)
                self.assertTrue(world2.execute_shipos(sid, principal_id=acct, session=sess, line="targetsub reactor")["ok"])
                self.assertEqual(a2.target_subsystem, "reactor")
                self.assertTrue(world2.execute_shipos(sid, principal_id=acct, session=sess, line="pdc intercept")["ok"])
                self.assertEqual(a2.pdc.mode, "INTERCEPT")
                r_plan = world2.execute_shipos(sid, principal_id=acct, session=sess, line="plan restore hud")
                self.assertTrue(r_plan["ok"] and r_plan["mode"] == "plan_preview")

                # 3. Verify A21 FoW on `targets`: un-pinged dark raider at 35 km must NEVER appear!
                sp_code, sp_dark = world2.director.spawn_entity(
                    {
                        "entity_kind": "pirate_ambush",
                        "entity_id": "raider_dark_fow_test",
                        "placement_mode": "relative_ship",
                        "reference_ship_id": sid,
                        "distance_km": 35.0,
                        "broadcast_transponder": False,
                    },
                    admin_principal_id="acc_admin",
                )
                self.assertEqual(sp_code, 200, sp_dark)
                self.assertTrue(sp_dark["ok"], sp_dark)
                r_tgts = world2.execute_shipos(sid, principal_id=acct, session=sess, line="targets")
                self.assertTrue(r_tgts["ok"])
                self.assertFalse(any("raider_dark_fow_test" in ln for ln in r_tgts["lines"]), r_tgts["lines"])

                # 4. Synced ship-private crew chat (`say ...`): visible on hesper_01, zero leak to meridian_02, survives SQLite reload!
                r_say = world2.execute_shipos(sid, principal_id=acct, session=sess, line="say Drive bay sealed, HUD online.")
                self.assertTrue(r_say["ok"], r_say)
                bv_h = build_bridge_view(
                    account_id=acct, ship_id=sid, runtime=world2.runtime, auth=world2.auth,
                    catalogue=world2.catalogue, scheduler=world2.scheduler, combat=world2.combat, trade=world2.trade,
                )
                bv_m = build_bridge_view(
                    account_id=acct, ship_id="meridian_02", runtime=world2.runtime, auth=world2.auth,
                    catalogue=world2.catalogue, scheduler=world2.scheduler, combat=world2.combat, trade=world2.trade,
                )
                self.assertTrue(any("Drive bay sealed" in m["text"] for m in bv_h.get("chat", [])))
                self.assertFalse(bv_m.get("chat"), "Ship crew chat must NEVER leak to another ship!")

                # Wire v=4 frame budget check
                snap_full = world2.runtime.snapshot_for(acct, sid)
                snap_full["bridge_view"] = bv_h
                raw_v4 = encode_v4_frame(fit_v4_frame_budget({"v": 4, "type": "keyframe", "ship_id": sid, "state": snap_full}))
                self.assertLessEqual(len(raw_v4), MAX_WIRE_V4_FRAME_BYTES)

                world2.close(clean_shutdown=True)
                world3 = open_ceres_universe(db)
                try:
                    self.assertTrue(any("Drive bay sealed" in m["text"] for m in world3.combat.ship_chat.get(sid, [])))
                finally:
                    world3.close()
            finally:
                try:
                    world2.store.close()
                except Exception:
                    pass

    def test_pu_shipos_and_chat_rbac_isolation_across_observer_eng_ops(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu24_rbac.db"
            sid = "hesper_01"

            def _setup(w, _toks):
                eng_tok = w.auth.create_account("acc_eng24", "Eng 24", role="MEMBER")["token"]
                ops_tok = w.auth.create_account("acc_ops24", "Ops 24", role="MEMBER")["token"]
                obs_tok = w.auth.create_account("acc_obs24", "Obs 24", role="MEMBER")["token"]
                w.auth.grant_ship_role("acc_captain", sid, "acc_eng24", "ENGINEERING")
                w.auth.grant_ship_role("acc_captain", sid, "acc_ops24", "OPS")
                w.auth.grant_ship_role("acc_captain", sid, "acc_obs24", "OBSERVER")
                w.runtime.registry.get(sid).actor.systems.hud_bus_online = False
                return {"eng_tok": eng_tok, "ops_tok": ops_tok, "obs_tok": obs_tok}

            gw = _GatewayThread(db, seed=52, setup_fn=_setup)
            gw.start()
            try:
                cap_h = {"Authorization": f"Bearer {gw.creds['accounts']['captain']['token']}"}
                eng_h = {"Authorization": f"Bearer {gw.extra['eng_tok']}"}
                ops_h = {"Authorization": f"Bearer {gw.extra['ops_tok']}"}
                obs_h = {"Authorization": f"Bearer {gw.extra['obs_tok']}"}

                st_u, udoc = _http_json(f"{gw.url}/api/v2/universe", headers=cap_h)
                self.assertEqual(st_u, 200)
                self.assertTrue(str(udoc["server_capabilities"]["server_build"]).startswith("pu-"))
                self.assertTrue(udoc["server_capabilities"]["pu_shipos"])
                self.assertTrue(udoc["server_capabilities"]["pu_crew_chat"])

                # OBSERVER can read `help`, `status`, `alerts`, `targets` (200 OK)
                for ro in ("help", "status", "alerts", "targets"):
                    c_ro, r_ro = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": ro}, headers=obs_h)
                    self.assertEqual(c_ro, 200, f"OBSERVER read-only `{ro}` failed: {r_ro}")
                # OBSERVER gets strict 403 on every mutating ShipOS command & chat!
                for mut in ("breaker hud reset", "cut", "fire", "jam on", "say hello"):
                    c_m, r_m = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": mut}, headers=obs_h)
                    self.assertEqual(c_m, 403, f"OBSERVER must get 403 on `{mut}`: {r_m}")
                c_ch, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/chat", method="POST", body={"text": "hi"}, headers=obs_h)
                self.assertEqual(c_ch, 403)

                # ENGINEERING-only mate can run `breaker hud reset`, denied 403 on `fire` (Ops) & `undock` (Helm)
                c_e_ok, r_e_ok = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "breaker hud reset"}, headers=eng_h)
                self.assertEqual(c_e_ok, 200, r_e_ok)
                c_e_ops, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "pdc intercept"}, headers=eng_h)
                self.assertEqual(c_e_ops, 403)
                c_e_hlm, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "undock"}, headers=eng_h)
                self.assertEqual(c_e_hlm, 403)

                # OPS-only mate can run `targetsub reactor` & `pdc intercept`, denied 403 on `rad ret` (Eng) & `undock` (Helm)
                c_o_ok, r_o_ok = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "targetsub reactor"}, headers=ops_h)
                self.assertEqual(c_o_ok, 200, r_o_ok)
                c_o_eng, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "rad ret"}, headers=ops_h)
                self.assertEqual(c_o_eng, 403)
                c_o_hlm, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "undock"}, headers=ops_h)
                self.assertEqual(c_o_hlm, 403)
            finally:
                gw.stop()

    def test_live_chrome_cdp_universe_shipos_hud_recovery_and_crew_chat(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not chrome:
            self.skipTest("headless chromium not installed")

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu24_cdp.db"
            sid = "hesper_01"

            def _setup(w, _toks):
                w.runtime.registry.get(sid).actor.systems.hud_bus_online = False

            gw = _GatewayThread(db, seed=53, setup_fn=_setup)
            gw.start()
            cap_tok = gw.creds["accounts"]["captain"]["token"]
            cdp_port = _free_port()
            proc = subprocess.Popen(
                [
                    chrome,
                    "--headless=new",
                    "--disable-gpu",
                    "--no-sandbox",
                    f"--remote-debugging-port={cdp_port}",
                    "--window-size=1440,960",
                    f"--user-data-dir={td}/chrome_prof",
                    "about:blank",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                ws_url = ""
                for _ in range(40):
                    try:
                        _, tabs = _http_json(f"http://127.0.0.1:{cdp_port}/json")
                        if isinstance(tabs, list) and tabs and tabs[0].get("webSocketDebuggerUrl"):
                            ws_url = tabs[0]["webSocketDebuggerUrl"]
                            break
                    except Exception:
                        pass
                    time.sleep(0.15)
                self.assertTrue(ws_url)

                pu_url = f"{gw.url}/universe#token={cap_tok}&ship_id={sid}"
                _cdp_eval(ws_url, f"location.href = {json.dumps(pu_url)}; true;")
                time.sleep(1.5)

                res_ui = _cdp_eval(
                    ws_url,
                    """(async () => {
                        const wait = (ms) => new Promise(r => setTimeout(r, ms));
                        let errs = [];
                        window.addEventListener('error', (e) => errs.push(String(e.message || e)));
                        for (let i = 0; i < 40; i++) {
                            if (document.getElementById('puShipOsDetails')?.open) break;
                            await wait(120);
                        }
                        const autoOpened = Boolean(document.getElementById('puShipOsDetails')?.open);
                        const ovDesktop = document.documentElement.scrollWidth - document.documentElement.clientWidth;
                        document.querySelector('[data-shipos-cmd="alerts"]')?.click();
                        await wait(250);
                        document.querySelector('[data-shipos-cmd="breaker hud reset"]')?.click();
                        await wait(250);
                        const inp = document.getElementById('puShipOsInput');
                        inp.value = 'say Copy, HUD back online!';
                        document.getElementById('puShipOsForm').requestSubmit();
                        await wait(300);
                        const logText = document.getElementById('puShipOsLog')?.textContent || '';
                        document.documentElement.style.width = '390px';
                        document.body.style.width = '390px';
                        await wait(120);
                        const ovMobile = document.documentElement.scrollWidth - document.documentElement.clientWidth;
                        return { autoOpened, ovDesktop, ovMobile, logText, errs };
                    })()""",
                )
                self.assertTrue(res_ui["autoOpened"], "ShipOS disclosure must auto-open when HUD bus is tripped!")
                self.assertEqual(res_ui["errs"], [])
                self.assertLessEqual(int(res_ui["ovDesktop"]), 2)
                self.assertLessEqual(int(res_ui["ovMobile"]), 2)
                self.assertIn("HUD BUS TRIPPED", res_ui["logText"])
                self.assertIn("Copy, HUD back online!", res_ui["logText"])

                # Verify authoritative Python state mutated end-to-end
                hud_ok, chat_len = gw.run_on_loop(
                    lambda w: (
                        bool(w.runtime.registry.get(sid).actor.systems.hud_bus_online),
                        len(w.combat.ship_chat.get(sid, [])),
                    )
                )
                self.assertTrue(hud_ok)
                self.assertGreaterEqual(chat_len, 1)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=4.0)
                except Exception:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
