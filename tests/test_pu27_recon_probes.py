"""PU-27 · Persistent Universe Launchable Recon Sensor Probes & Live 3D CIC Ops Deck (ADR-115)."""
from __future__ import annotations

import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.motion import add, norm, scale, sub
from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, encode_v4_frame, fit_v4_frame_budget


def _find_chrome() -> str | None:
    for cand in ("google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(cand)
        if p:
            return p
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(url: str, *, method: str = "GET", body: dict | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    raw = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Accept": "application/json", **(headers or {})}
    if raw is not None:
        hdrs["Content-Type"] = "application/json"
    req = Request(url, data=raw, method=method, headers=hdrs)
    try:
        with urlopen(req, timeout=10.0) as resp:
            txt = resp.read().decode("utf-8", errors="replace")
            return int(resp.status), json.loads(txt) if txt.strip() else {}
    except HTTPError as exc:
        txt = exc.read().decode("utf-8", errors="replace")
        try:
            doc = json.loads(txt) if txt.strip() else {}
        except Exception:
            doc = {"raw": txt}
        return int(exc.code), doc


def _cdp_cmd(ws_url: str, method: str, params: dict, timeout: float = 12.0) -> dict:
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

        payload = json.dumps({"id": 1, "method": method, "params": params}).encode("utf-8")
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
        sock.sendall(bytes(hdr) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            while len(buf) < 2:
                chunk = sock.recv(65536)
                if not chunk:
                    raise RuntimeError("cdp_closed")
                buf += chunk
            op = buf[0] & 0x0F
            masked = (buf[1] & 0x80) != 0
            ln = buf[1] & 0x7F
            off = 2
            if ln == 126:
                while len(buf) < off + 2:
                    buf += sock.recv(65536)
                ln = struct.unpack("!H", buf[off:off + 2])[0]
                off += 2
            elif ln == 127:
                while len(buf) < off + 8:
                    buf += sock.recv(65536)
                ln = struct.unpack("!Q", buf[off:off + 8])[0]
                off += 8
            mkey = b""
            if masked:
                while len(buf) < off + 4:
                    buf += sock.recv(65536)
                mkey = buf[off:off + 4]
                off += 4
            while len(buf) < off + ln:
                buf += sock.recv(65536)
            raw = buf[off:off + ln]
            buf = buf[off + ln:]
            if masked:
                raw = bytes(b ^ mkey[i % 4] for i, b in enumerate(raw))
            if op == 1:
                doc = json.loads(raw.decode("utf-8"))
                if doc.get("id") == 1:
                    return doc.get("result", {})
        raise TimeoutError(f"CDP {method} timed out")
    finally:
        sock.close()


def _cdp_eval(ws_url: str, expr: str, timeout: float = 12.0):
    res = _cdp_cmd(ws_url, "Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True}, timeout=timeout)
    if "exceptionDetails" in res:
        raise AssertionError(f"CDP JS exception: {res['exceptionDetails']}")
    return res.get("result", {}).get("value")


def _cdp_set_viewport(ws_url: str, width: int, height: int) -> None:
    _cdp_cmd(
        ws_url,
        "Emulation.setDeviceMetricsOverride",
        {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": width < 600},
        timeout=8.0,
    )


class _GatewayThread:
    def __init__(self, db_path: Path, *, seed: int = 81, setup_fn=None) -> None:
        self.db_path = db_path
        self.seed = seed
        self.setup_fn = setup_fn
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.creds: dict = {}
        self.extra: dict = {}
        self.world = None
        self.gateway: PersistentApiGateway | None = None
        self._ready = threading.Event()
        self._err: Exception | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_evt: asyncio.Event | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._stop_evt = asyncio.Event()

        async def _main() -> None:
            world, tokens = create_ceres_universe(
                self.db_path,
                seed=self.seed,
                npc_count=0,
                starter_drive="epstein_torch",
            )
            self.world = world
            self.creds = tokens
            if self.setup_fn is not None:
                self.extra = self.setup_fn(world, tokens) or {}
            gw = PersistentApiGateway(
                world.runtime,
                world.store,
                world.auth,
                world.catalogue,
                bind_host="127.0.0.1",
                port=self.port,
                recovery_mgr=world.recovery,
                planner_handler=world.autonomy.request_transfer_plans,
                autonomy_handler=world.autonomy,
                service_handler=world.services,
                comms_handler=world.comms,
                logistics_handler=world.logistics,
                combat_handler=world.combat,
                advance_milestone_handler=world.advance_to_milestone,
                director_handler=world.director,
            )
            self.gateway = gw
            await gw.start()
            self._ready.set()
            await self._stop_evt.wait()
            await gw.close()
            world.close(clean_shutdown=True)

        try:
            loop.run_until_complete(_main())
        except Exception as exc:
            self._err = exc
            self._ready.set()
        finally:
            loop.close()

    def start(self) -> None:
        self._thread.start()
        if not self._ready.wait(timeout=15.0):
            raise TimeoutError("PU-27 gateway failed to start")
        if self._err is not None:
            raise self._err

    def run_on_loop(self, fn):
        fut: asyncio.Future = asyncio.run_coroutine_threadsafe(self._call_async(fn), self._loop)
        return fut.result(timeout=10.0)

    async def _call_async(self, fn):
        return fn(self.world)

    def stop(self) -> None:
        if self._loop is not None and self._stop_evt is not None:
            self._loop.call_soon_threadsafe(self._stop_evt.set)
        self._thread.join(timeout=6.0)


class Pu27ReconProbesTests(unittest.TestCase):
    def test_stealth_recon_probe_around_ceres_occlusion_pulse_pdc_intercept_rearm_and_sqlite_reload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu27_probes.db"
            world, _ = create_ceres_universe(db, seed=81, npc_count=0, starter_drive="epstein_torch")
            sid = "hesper_01"
            acct = "acc_captain"
            sess = f"{acct}:prb_s1"

            self.assertTrue(world.execute_shipos(sid, principal_id=acct, session=sess, line="undock")["ok"])
            node = world.scheduler.nodes[sid]
            actor = world.runtime.registry.get(sid).actor
            ceres_r = float(world.catalogue.bodies["ceres"].radius_m)

            # Position hesper_01 in Ceres orbit & spawn dark pirate 40 km away (> 30 km own-ship LIDAR ping range,
            # inside 100 km tactical bridge_view range, broadcast_transponder=False)
            node.position_m = (ceres_r * 1.06, -20_000.0, 0.0)
            node.velocity_mps = (0.0, 290.0, 0.0)
            sp_c, sp_r = world.director.spawn_entity(
                {
                    "entity_kind": "pirate_ambush",
                    "entity_id": "raider_behind_ceres",
                    "placement_mode": "coordinates",
                    "body_id": "ceres",
                    "position_m": [ceres_r * 1.06, 20_000.0, 0.0],
                    "broadcast_transponder": False,
                },
                admin_principal_id="acc_admin",
            )
            self.assertEqual(sp_c, 200, sp_r)
            # Confirm dark pirate at 40 km is hidden from own ship even with direct checks!
            now_ns = int(world.runtime.clock.sim_time_ns)
            det0, rsn0 = world.combat.is_sensor_detected_by(sid, "raider_behind_ceres", now_ns)
            self.assertFalse(det0, f"Dark pirate at 40 km must be hidden: {rsn0}")

            # 1. Cold-gas Recon Probe launch: decrements probe_ammo, debits 0.4 MJ cap, applies real recoil, stays STEALTH (NOT weapons_hot!)
            prb_pre = int(actor.systems.probe_ammo)
            cap_pre = float(actor.systems.pd_capacitor_mj)
            vel_pre = tuple(node.velocity_mps)
            r_lp = world.execute_shipos(sid, principal_id=acct, session=sess, line="probe")
            self.assertTrue(r_lp["ok"], r_lp)
            self.assertEqual(int(actor.systems.probe_ammo), prb_pre - 1)
            self.assertAlmostEqual(float(actor.systems.pd_capacitor_mj), cap_pre - 0.4, places=3)
            self.assertGreater(norm(sub(node.velocity_mps, vel_pre)), 1e-4, "Probe cold-gas ejection must apply real recoil")
            self.assertNotIn(sid, world.combat.weapons_hot_until_ns, "Stealth cold-gas probe launch must NOT mark ship weapons_hot!")
            self.assertEqual(len(world.combat.probes), 1)
            prb = world.combat.probes[0]

            # 2. Place probe 15 km from dark pirate (> 12 km passive bubble, <= 20 km one-shot pulse!)
            prb["position_m"] = [ceres_r * 1.06 + 15_000.0, 20_000.0, 0.0]
            det_pre_pulse, _ = world.combat.is_sensor_detected_by(sid, "raider_behind_ceres", now_ns)
            self.assertFalse(det_pre_pulse, "At 15 km (> 12 km passive bubble), dark pirate must stay hidden until pulsed!")

            # Trigger one-shot 20 km active probe pulse -> reveals dark pirate beyond ship LIDAR range!
            r_pp = world.execute_shipos(sid, principal_id=acct, session=sess, line="pulseprobe")
            self.assertTrue(r_pp["ok"], r_pp)
            det_post, src_post = world.combat.is_sensor_detected_by(sid, "raider_behind_ceres", now_ns)
            self.assertTrue(det_post)
            self.assertEqual(src_post, "RECON_PROBE_PULSE")

            # Also verify true solid-planetoid horizon occlusion: move raider across Ceres's core so ship->raider LOS
            # slices through Ceres (r_min = 0.85 R < R) -> probe elevated clear of limb STILL spots it (`RECON_PROBE_PULSE`)!
            r_node_occ = world.scheduler.nodes["raider_behind_ceres"]
            saved_r_pos = tuple(r_node_occ.position_m)
            saved_p_pos = list(prb["position_m"])
            node.position_m = (ceres_r * 0.85, -ceres_r * 0.65, 0.0)
            r_node_occ.position_m = (ceres_r * 0.85, ceres_r * 0.65, 0.0)
            prb["position_m"] = [ceres_r * 0.85 + 15_000.0, ceres_r * 0.65, 0.0]
            det_occ, src_occ = world.combat.is_sensor_detected_by(sid, "raider_behind_ceres", now_ns)
            self.assertTrue(det_occ and src_occ == "RECON_PROBE_PULSE", "Flanked probe must see dark pirate behind Ceres horizon!")
            # Restore 40 km geometry for bridge_view & PDC test
            node.position_m = (ceres_r * 1.06, -20_000.0, 0.0)
            r_node_occ.position_m = saved_r_pos
            prb["position_m"] = saved_p_pos

            # Verify strict faction A21 FoW: enemy pirate NEVER inherits hesper_01's probe!
            en_det, _ = world.combat.is_probe_detected_by("raider_behind_ceres", sid)
            self.assertFalse(en_det, "Enemy ship must NEVER inherit friendly recon probe visibility!")

            # Second pulse on same probe must refuse honestly (`probe_pulse_used`)
            r_pp2 = world.execute_shipos(sid, principal_id=acct, session=sess, line="pulseprobe")
            self.assertFalse(r_pp2["ok"])
            self.assertEqual(r_pp2["reason"], "probe_pulse_used")

            # Verify bridge_view emits probe + reveals dark pirate as SENSOR_DETECTED around Ceres occlusion + fits Wire v=4 <= 16 KiB!
            bv = build_bridge_view(
                account_id=acct, ship_id=sid, runtime=world.runtime, auth=world.auth,
                catalogue=world.catalogue, scheduler=world.scheduler, combat=world.combat, trade=world.trade,
            )
            self.assertEqual(len(bv.get("probes", [])), 1)
            self.assertTrue(bv["probes"][0]["pulsing"])
            raider_vis = [ns for ns in bv["nearby_ships"] if ns["ship_id"] == "raider_behind_ceres"]
            self.assertEqual(len(raider_vis), 1, bv["nearby_ships"])
            self.assertEqual(raider_vis[0]["detection"], "RECON_PROBE_PULSE")
            self.assertEqual(raider_vis[0]["visibility"], "SENSOR_DETECTED")
            self.assertFalse(raider_vis[0]["occluded"])
            snap_full = world.runtime.snapshot_for(acct, sid)
            snap_full["bridge_view"] = bv
            raw_v4 = encode_v4_frame(fit_v4_frame_budget({"v": 4, "type": "keyframe", "ship_id": sid, "state": snap_full}))
            self.assertLessEqual(len(raw_v4), MAX_WIRE_V4_FRAME_BYTES)

            # 3. SQLite close & reopen preserves BOTH depleted probe_ammo AND live active probes!
            world.close(clean_shutdown=True)
            world2 = open_ceres_universe(db)
            try:
                a2 = world2.runtime.registry.get(sid).actor
                self.assertEqual(int(a2.systems.probe_ammo), prb_pre - 1)
                self.assertEqual(len(world2.combat.probes), 1)
                self.assertTrue(world2.combat.probes[0]["pulse_used"])

                # 4. Hostile rotary PDC shoot-down inside 900 m spends real enemy PDC ammo & destroys probe!
                r2_node = world2.scheduler.nodes["raider_behind_ceres"]
                r2_actor = world2.runtime.registry.get("raider_behind_ceres").actor
                pd_pre = int(r2_actor.systems.pd_ammo)
                world2.combat.probes[0]["position_m"] = list(add(r2_node.position_m, (450.0, 0.0, 0.0)))
                world2.combat.probes[0]["velocity_mps"] = list(r2_node.velocity_mps)
                world2.advance_by_seconds(0.5)
                self.assertEqual(len(world2.combat.probes), 0, "Hostile PDC inside 900 m must shoot down enemy recon probe!")
                self.assertLess(int(r2_actor.systems.pd_ammo), pd_pre, "PDC probe intercept must spend finite PDC ammo")

                # 5. Docked conserved `rearm_weapons` replenishes probe_ammo back to cap with exact zero-sum ledger!
                st_id = "ceres_low_depot"
                n2 = world2.scheduler.nodes[sid]
                n2.fidelity = "DOCKED"
                n2.docked_station_id = st_id
                n2.docked_berth_id = "berth_alpha"
                rearm = world2.trade.request_service(
                    ship_id=sid,
                    principal_id=acct,
                    request={"service": "rearm_weapons", "command_id": "pu27_rearm_prb"},
                )
                self.assertTrue(rearm["ok"], rearm)
                self.assertEqual(int(a2.systems.probe_ammo), int(a2.systems.probe_ammo_cap))
                self.assertEqual(int(rearm["rearmed"]["probes"]), 1)
                led = world2.trade.reconcile_ledger()
                self.assertTrue(led["ok"], led)
                self.assertEqual(led["phantom_replenishments"], 0)
            finally:
                world2.close()

    def test_recon_probes_http_and_shipos_rbac_and_seat_occupancy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu27_rbac.db"
            sid = "hesper_01"

            def _setup(w, _toks):
                eng_tok = w.auth.create_account("acc_eng27", "Eng 27", role="MEMBER")["token"]
                ops_tok = w.auth.create_account("acc_ops27", "Ops 27", role="MEMBER")["token"]
                obs_tok = w.auth.create_account("acc_obs27", "Obs 27", role="MEMBER")["token"]
                w.auth.grant_ship_role("acc_captain", sid, "acc_eng27", "ENGINEERING")
                w.auth.grant_ship_role("acc_captain", sid, "acc_ops27", "OPS")
                w.auth.grant_ship_role("acc_captain", sid, "acc_obs27", "OBSERVER")
                w.runtime.dispatch({"type": "undock", "ship_id": sid, "principal_id": "acc_captain", "session": "acc_captain:u"})
                return {"eng_tok": eng_tok, "ops_tok": ops_tok, "obs_tok": obs_tok}

            gw = _GatewayThread(db, seed=82, setup_fn=_setup)
            gw.start()
            try:
                cap_h = {"Authorization": f"Bearer {gw.creds['accounts']['captain']['token']}"}
                eng_h = {"Authorization": f"Bearer {gw.extra['eng_tok']}"}
                ops_h = {"Authorization": f"Bearer {gw.extra['ops_tok']}"}
                obs_h = {"Authorization": f"Bearer {gw.extra['obs_tok']}"}

                c_u, udoc = _http_json(f"{gw.url}/api/v2/universe", headers=cap_h)
                self.assertEqual(c_u, 200)
                self.assertTrue(str(udoc["server_capabilities"]["server_build"]).startswith("pu-"))
                self.assertTrue(udoc["server_capabilities"]["pu_recon_probes"])

                # OBSERVER & ENGINEERING-only get strict 403 forbidden_role on /ops launch_probe & ShipOS probe!
                for name, hdr in [("OBSERVER", obs_h), ("ENG-only", eng_h)]:
                    c1, r1 = _http_json(
                        f"{gw.url}/api/v2/ships/{sid}/ops",
                        method="POST",
                        body={"action": "launch_probe", "params": {}},
                        headers=hdr,
                    )
                    self.assertEqual(c1, 403, f"{name} must get 403 on /ops launch_probe: {r1}")
                    self.assertEqual(r1.get("error"), "forbidden_role")

                    c2, r2 = _http_json(
                        f"{gw.url}/api/v2/ships/{sid}/shipos",
                        method="POST",
                        body={"line": "probe"},
                        headers=hdr,
                    )
                    self.assertEqual(c2, 403, f"{name} must get 403 on ShipOS probe: {r2}")

                # OPS claims ops seat -> CAPTAIN session gets `occupied`, OPS launches & pulses probe cleanly!
                c_cl, _ = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/commands",
                    method="POST",
                    body={"type": "claim", "seat": "ops", "session": "ops_s1"},
                    headers=ops_h,
                )
                self.assertEqual(c_cl, 200)

                c_occ, r_occ = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/ops",
                    method="POST",
                    body={"action": "launch_probe", "params": {}, "session": "cap_s2"},
                    headers=cap_h,
                )
                self.assertEqual(c_occ, 400, r_occ)
                self.assertEqual(r_occ.get("reason"), "occupied")

                c_lp, r_lp = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/ops",
                    method="POST",
                    body={"action": "launch_probe", "params": {}, "session": "ops_s1"},
                    headers=ops_h,
                )
                self.assertEqual(c_lp, 200, r_lp)
                self.assertEqual(r_lp["status"], "accepted")

                c_pp, r_pp = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/ops",
                    method="POST",
                    body={"action": "pulse_probe", "params": {}, "session": "ops_s1"},
                    headers=ops_h,
                )
                self.assertEqual(c_pp, 200, r_pp)
                self.assertEqual(r_pp["status"], "accepted")
            finally:
                gw.stop()

    def test_live_chrome_cdp_universe_recon_probes_e2e(self) -> None:
        chrome = _find_chrome()
        if not chrome:
            self.skipTest("Chrome/Chromium binary not installed")

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu27_cdp.db"
            sid = "hesper_01"

            def _setup(w, _toks):
                w.runtime.dispatch({"type": "undock", "ship_id": sid, "principal_id": "acc_captain", "session": "acc_captain:u"})
                return {"prb0": int(w.runtime.registry.get(sid).actor.systems.probe_ammo)}

            gw = _GatewayThread(db, seed=83, setup_fn=_setup)
            gw.start()
            cdp_port = _free_port()
            proc = subprocess.Popen(
                [
                    chrome,
                    "--headless=new",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    f"--remote-debugging-port={cdp_port}",
                    f"--user-data-dir={td}/chrome_prof",
                    "about:blank",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                ws_url = None
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    try:
                        st, tabs = _http_json(f"http://127.0.0.1:{cdp_port}/json")
                        if st == 200 and isinstance(tabs, list) and tabs:
                            ws_url = tabs[0].get("webSocketDebuggerUrl")
                            if ws_url:
                                break
                    except Exception:
                        pass
                    time.sleep(0.2)
                self.assertIsNotNone(ws_url, "Chrome CDP failed to expose target")

                cap_tok = gw.creds["accounts"]["captain"]["token"]
                pu_url = f"{gw.url}/universe?token={cap_tok}&ship={sid}"
                _cdp_set_viewport(ws_url, 1440, 960)
                _cdp_eval(ws_url, f"location.href = {json.dumps(pu_url)}; true;")
                time.sleep(1.6)

                res_ui = _cdp_eval(ws_url, """
                    (async () => {
                        window.__pu27Errs = [];
                        window.addEventListener('error', (e) => window.__pu27Errs.push(String(e.message || e)));
                        window.addEventListener('unhandledrejection', (e) => window.__pu27Errs.push(String(e.reason || e)));
                        const wait = (ms) => new Promise((r) => setTimeout(r, ms));
                        const pulseDisBefore = document.getElementById('puPulseProbeBtn')?.disabled;
                        document.getElementById('puLaunchProbeBtn').click();
                        await wait(500);
                        const readoutAfterLaunch = document.getElementById('puCombatReadout')?.textContent || '';
                        const pulseDisAfterLaunch = document.getElementById('puPulseProbeBtn')?.disabled;
                        document.getElementById('puPulseProbeBtn').click();
                        await wait(500);
                        const pulseTxtAfter = document.getElementById('puPulseProbeBtn')?.textContent || '';
                        return {
                            pulseDisBefore,
                            pulseDisAfterLaunch,
                            readoutAfterLaunch,
                            pulseTxtAfter,
                            overflowDesk: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                            errs: window.__pu27Errs || [],
                        };
                    })()
                """)
                self.assertEqual(res_ui["errs"], [], f"Unexpected JS errors: {res_ui['errs']}")
                self.assertTrue(res_ui["pulseDisBefore"])
                self.assertFalse(res_ui["pulseDisAfterLaunch"])
                self.assertIn("(1 LIVE)", res_ui["readoutAfterLaunch"])
                self.assertIn("PULSING", res_ui["pulseTxtAfter"])
                self.assertLessEqual(int(res_ui["overflowDesk"]), 2, f"Desktop overflow > 2px: {res_ui['overflowDesk']}")

                srv = gw.run_on_loop(lambda w: {
                    "ammo": int(w.runtime.registry.get(sid).actor.systems.probe_ammo),
                    "probes": len(w.combat.probes),
                    "pulsed": bool(w.combat.probes[0]["pulse_used"]) if w.combat.probes else False,
                })
                self.assertEqual(srv["ammo"], gw.extra["prb0"] - 1)
                self.assertEqual(srv["probes"], 1)
                self.assertTrue(srv["pulsed"])

                _cdp_set_viewport(ws_url, 390, 844)
                time.sleep(0.35)
                ov_mob = _cdp_eval(ws_url, "document.documentElement.scrollWidth - document.documentElement.clientWidth")
                self.assertLessEqual(int(ov_mob), 2, f"Mobile 390x844 overflow > 2px: {ov_mob}")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5.0)
                except Exception:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
