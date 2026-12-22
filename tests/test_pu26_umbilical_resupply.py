"""PU-26 · Persistent Universe Ship-to-Ship Underway Resupply Umbilical & Magazine Persistence (ADR-114)."""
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
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.motion import add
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
    def __init__(self, db_path: Path, *, seed: int = 71, setup_fn=None) -> None:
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
                player_ships=2,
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
            raise TimeoutError("PU-26 gateway failed to start")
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


class Pu26UmbilicalResupplyTests(unittest.TestCase):
    def test_umbilical_envelope_conservation_thermodynamics_fow_and_sqlite_reload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu26_umb.db"
            world, _ = create_ceres_universe(db, seed=71, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            donor = "hesper_01"
            recv = "meridian_02"
            acct = "acc_captain"
            sess = f"{acct}:umb_s1"

            # 1. Docked transfer refused (must use station services when docked)
            r_dock = world.execute_shipos(donor, principal_id=acct, session=sess, line=f"resupply {recv} fuel 100")
            self.assertFalse(r_dock["ok"])
            self.assertEqual(r_dock["reason"], "ship_docked_use_station_services")

            # Undock both ships cleanly
            self.assertTrue(world.execute_shipos(donor, principal_id=acct, session=sess, line="undock")["ok"])
            self.assertTrue(world.execute_shipos(recv, principal_id=acct, session=sess, line="undock")["ok"])
            d_node = world.scheduler.nodes[donor]
            r_node = world.scheduler.nodes[recv]
            d_actor = world.runtime.registry.get(donor).actor
            r_actor = world.runtime.registry.get(recv).actor

            # 2. Range > 150 m refused; rel_speed > 2.5 m/s refused
            r_node.position_m = add(d_node.position_m, (240.0, 0.0, 0.0))
            r_node.velocity_mps = d_node.velocity_mps
            r_far = world.execute_shipos(donor, principal_id=acct, session=sess, line=f"resupply {recv} fuel 100")
            self.assertFalse(r_far["ok"])
            self.assertEqual(r_far["reason"], "outside_umbilical_range")

            r_node.position_m = add(d_node.position_m, (80.0, 0.0, 0.0))
            r_node.velocity_mps = add(d_node.velocity_mps, (4.2, 0.0, 0.0))
            r_fast = world.execute_shipos(donor, principal_id=acct, session=sess, line=f"resupply {recv} fuel 100")
            self.assertFalse(r_fast["ok"])
            self.assertEqual(r_fast["reason"], "relative_speed_too_high")

            # 3. Dark hostile raider refused by A21 FoW (target_not_visible) and even if visible, refused as hostile!
            sp_c, sp_r = world.director.spawn_entity(
                {
                    "entity_kind": "pirate_ambush",
                    "entity_id": "raider_umb_hostile",
                    "placement_mode": "relative_ship",
                    "reference_ship_id": donor,
                    "distance_km": 0.10,
                    "broadcast_transponder": False,
                },
                admin_principal_id="acc_admin",
            )
            self.assertEqual(sp_c, 200, sp_r)
            r_dark = world.execute_shipos(donor, principal_id=acct, session=sess, line="resupply raider_umb_hostile fuel 50")
            self.assertFalse(r_dark["ok"])
            self.assertEqual(r_dark["reason"], "target_not_visible")
            # Grant observer visibility to simulate visible hostile -> still refused as hostile_target_refused!
            world.auth.grant_ship_role("npc_director", "raider_umb_hostile", acct, "OBSERVER")
            world.scheduler.nodes["raider_umb_hostile"].position_m = add(d_node.position_m, (90.0, 0.0, 0.0))
            world.scheduler.nodes["raider_umb_hostile"].velocity_mps = d_node.velocity_mps
            r_host = world.execute_shipos(donor, principal_id=acct, session=sess, line="resupply raider_umb_hostile fuel 50")
            self.assertFalse(r_host["ok"])
            self.assertEqual(r_host["reason"], "hostile_target_refused")

            # 4. Close friendly meridian_02 inside 80 m & 0.4 m/s -> bridge_view & ShipOS `targets` show UMBILICAL READY!
            r_node.position_m = add(d_node.position_m, (80.0, 0.0, 0.0))
            r_node.velocity_mps = add(d_node.velocity_mps, (0.4, 0.0, 0.0))
            bv = build_bridge_view(
                account_id=acct, ship_id=donor, runtime=world.runtime, auth=world.auth,
                catalogue=world.catalogue, scheduler=world.scheduler, combat=world.combat, trade=world.trade,
            )
            near_m = [ns for ns in bv["nearby_ships"] if ns["ship_id"] == recv]
            self.assertEqual(len(near_m), 1)
            self.assertTrue(near_m[0].get("umbilical_ready"))
            self.assertEqual(bv["combat"]["transfer_manifold"]["connected_ship"], recv)
            r_tgts = world.execute_shipos(donor, principal_id=acct, session=sess, line="targets")
            self.assertTrue(any("[UMBILICAL READY]" in ln and recv in ln for ln in r_tgts["lines"]), r_tgts["lines"])

            # 5. Exact mass conservation (fuel, RCS, O2), thermodynamic 92% battery + heat, exact integer ammo!
            r_node.engineering.main_fuel_kg = 150.0
            r_node.engineering.rcs_fuel_kg = 15.0
            r_node.engineering.o2_kg = 20.0
            r_node.engineering.battery_j = 2_000_000.0
            d_node.engineering.battery_j = 12_000_000.0
            r_actor.systems.railgun_ammo = max(0, int(r_actor.systems.railgun_ammo_cap) - 6)
            r_actor.systems.torpedo_ammo = max(0, int(r_actor.systems.torpedo_ammo_cap) - 2)
            # Ensure donor has railgun/torp ammo (corvette_escort or courier)
            d_actor.systems.railgun_ammo_cap = max(12, int(d_actor.systems.railgun_ammo_cap))
            d_actor.systems.railgun_ammo = 10
            d_actor.systems.torpedo_ammo_cap = max(4, int(d_actor.systems.torpedo_ammo_cap))
            d_actor.systems.torpedo_ammo = 3
            r_actor.systems.railgun_ammo_cap = max(12, int(r_actor.systems.railgun_ammo_cap))
            r_actor.systems.railgun_ammo = 2
            r_actor.systems.torpedo_ammo_cap = max(4, int(r_actor.systems.torpedo_ammo_cap))
            r_actor.systems.torpedo_ammo = 1

            sum_fuel_0 = float(d_node.engineering.main_fuel_kg) + float(r_node.engineering.main_fuel_kg)
            sum_rcs_0 = float(d_node.engineering.rcs_fuel_kg) + float(r_node.engineering.rcs_fuel_kg)
            sum_o2_0 = float(d_node.engineering.o2_kg) + float(r_node.engineering.o2_kg)
            sum_rail_0 = int(d_actor.systems.railgun_ammo) + int(r_actor.systems.railgun_ammo)
            sum_torp_0 = int(d_actor.systems.torpedo_ammo) + int(r_actor.systems.torpedo_ammo)
            d_temp_0 = float(d_node.engineering.temp_k)
            r_temp_0 = float(r_node.engineering.temp_k)
            d_bat_0 = float(d_node.engineering.battery_j)
            r_bat_0 = float(r_node.engineering.battery_j)

            self.assertTrue(world.execute_shipos(donor, principal_id=acct, session=sess, line=f"resupply {recv} fuel 250")["ok"])
            self.assertTrue(world.execute_shipos(donor, principal_id=acct, session=sess, line=f"resupply {recv} rcs 30")["ok"])
            self.assertTrue(world.execute_shipos(donor, principal_id=acct, session=sess, line=f"resupply {recv} o2 12")["ok"])
            self.assertTrue(world.execute_shipos(donor, principal_id=acct, session=sess, line=f"resupply {recv} battery 4")["ok"])
            self.assertTrue(world.execute_shipos(donor, principal_id=acct, session=sess, line=f"resupply {recv} rail 4")["ok"])
            self.assertTrue(world.execute_shipos(donor, principal_id=acct, session=sess, line=f"resupply {recv} torp 1")["ok"])

            self.assertAlmostEqual(float(d_node.engineering.main_fuel_kg) + float(r_node.engineering.main_fuel_kg), sum_fuel_0, places=4)
            self.assertAlmostEqual(float(r_node.engineering.main_fuel_kg), 400.0, places=3)
            self.assertAlmostEqual(float(d_node.engineering.rcs_fuel_kg) + float(r_node.engineering.rcs_fuel_kg), sum_rcs_0, places=4)
            self.assertAlmostEqual(float(r_node.engineering.rcs_fuel_kg), 45.0, places=3)
            self.assertAlmostEqual(float(d_node.engineering.o2_kg) + float(r_node.engineering.o2_kg), sum_o2_0, places=4)
            self.assertAlmostEqual(float(r_node.engineering.o2_kg), 32.0, places=3)
            self.assertEqual(int(d_actor.systems.railgun_ammo) + int(r_actor.systems.railgun_ammo), sum_rail_0)
            self.assertEqual(int(d_actor.systems.railgun_ammo), 6)
            self.assertEqual(int(r_actor.systems.railgun_ammo), 6)
            self.assertEqual(int(d_actor.systems.torpedo_ammo) + int(r_actor.systems.torpedo_ammo), sum_torp_0)
            self.assertEqual(int(d_actor.systems.torpedo_ammo), 2)
            self.assertEqual(int(r_actor.systems.torpedo_ammo), 2)

            # Battery efficiency: donor spent 4.0 MJ, receiver gained 3.68 MJ (92%), both heatsinks warmed!
            self.assertAlmostEqual(d_bat_0 - float(d_node.engineering.battery_j), 4_000_000.0, delta=100.0)
            self.assertAlmostEqual(float(r_node.engineering.battery_j) - r_bat_0, 3_680_000.0, delta=100.0)
            self.assertGreater(float(d_node.engineering.temp_k), d_temp_0)
            self.assertGreater(float(r_node.engineering.temp_k), r_temp_0)

            # Ledger conservation + Wire v=4 frame budget!
            rec_led = world.trade.reconcile_ledger()
            self.assertTrue(rec_led["ok"], rec_led)
            self.assertEqual(rec_led["phantom_replenishments"], 0)
            snap_full = world.runtime.snapshot_for(acct, donor)
            snap_full["bridge_view"] = bv
            raw_v4 = encode_v4_frame(fit_v4_frame_budget({"v": 4, "type": "keyframe", "ship_id": donor, "state": snap_full}))
            self.assertLessEqual(len(raw_v4), MAX_WIRE_V4_FRAME_BYTES)

            # 6. SQLite close & reopen persistence of BOTH fuel AND partial weapon magazines (no free ammo on restart!)
            d_fuel_saved = float(d_node.engineering.main_fuel_kg)
            r_fuel_saved = float(r_node.engineering.main_fuel_kg)
            world.close(clean_shutdown=True)
            world2 = open_ceres_universe(db)
            try:
                self.assertAlmostEqual(float(world2.scheduler.nodes[donor].engineering.main_fuel_kg), d_fuel_saved, places=3)
                self.assertAlmostEqual(float(world2.scheduler.nodes[recv].engineering.main_fuel_kg), r_fuel_saved, places=3)
                self.assertEqual(int(world2.runtime.registry.get(donor).actor.systems.railgun_ammo), 6)
                self.assertEqual(int(world2.runtime.registry.get(recv).actor.systems.railgun_ammo), 6)
                self.assertEqual(int(world2.runtime.registry.get(donor).actor.systems.torpedo_ammo), 2)
                self.assertEqual(int(world2.runtime.registry.get(recv).actor.systems.torpedo_ammo), 2)
            finally:
                world2.close()

    def test_umbilical_http_and_shipos_rbac_and_seat_occupancy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu26_rbac.db"
            donor = "hesper_01"
            recv = "meridian_02"

            def _setup(w, _toks):
                eng_tok = w.auth.create_account("acc_eng26", "Eng 26", role="MEMBER")["token"]
                ops_tok = w.auth.create_account("acc_ops26", "Ops 26", role="MEMBER")["token"]
                obs_tok = w.auth.create_account("acc_obs26", "Obs 26", role="MEMBER")["token"]
                w.auth.grant_ship_role("acc_captain", donor, "acc_eng26", "ENGINEERING")
                w.auth.grant_ship_role("acc_captain", recv, "acc_eng26", "OBSERVER")
                w.auth.grant_ship_role("acc_captain", donor, "acc_ops26", "OPS")
                w.auth.grant_ship_role("acc_captain", recv, "acc_ops26", "OBSERVER")
                w.auth.grant_ship_role("acc_captain", donor, "acc_obs26", "OBSERVER")
                w.auth.grant_ship_role("acc_captain", recv, "acc_obs26", "OBSERVER")
                w.runtime.dispatch({"type": "undock", "ship_id": donor, "principal_id": "acc_captain", "session": "acc_captain:u"})
                w.runtime.dispatch({"type": "undock", "ship_id": recv, "principal_id": "acc_captain", "session": "acc_captain:u"})
                w.scheduler.nodes[recv].position_m = add(w.scheduler.nodes[donor].position_m, (70.0, 0.0, 0.0))
                w.scheduler.nodes[recv].velocity_mps = w.scheduler.nodes[donor].velocity_mps
                w.scheduler.nodes[recv].engineering.main_fuel_kg = 200.0
                return {"eng_tok": eng_tok, "ops_tok": ops_tok, "obs_tok": obs_tok}

            gw = _GatewayThread(db, seed=72, setup_fn=_setup)
            gw.start()
            try:
                cap_h = {"Authorization": f"Bearer {gw.creds['accounts']['captain']['token']}"}
                eng_h = {"Authorization": f"Bearer {gw.extra['eng_tok']}"}
                ops_h = {"Authorization": f"Bearer {gw.extra['ops_tok']}"}
                obs_h = {"Authorization": f"Bearer {gw.extra['obs_tok']}"}

                c_u, udoc = _http_json(f"{gw.url}/api/v2/universe", headers=cap_h)
                self.assertEqual(c_u, 200)
                self.assertTrue(str(udoc["server_capabilities"]["server_build"]).startswith("pu-"))
                self.assertTrue(udoc["server_capabilities"]["pu_umbilical_resupply"])

                # OBSERVER & OPS-only get strict 403 forbidden_role on /resupply & ShipOS resupply
                for name, hdr in [("OBSERVER", obs_h), ("OPS-only", ops_h)]:
                    c1, r1 = _http_json(
                        f"{gw.url}/api/v2/ships/{donor}/resupply",
                        method="POST",
                        body={"target_ship_id": recv, "resource": "main_fuel", "amount": 50},
                        headers=hdr,
                    )
                    self.assertEqual(c1, 403, f"{name} must get 403 on /resupply: {r1}")
                    self.assertEqual(r1.get("error"), "forbidden_role")

                    c2, r2 = _http_json(
                        f"{gw.url}/api/v2/ships/{donor}/shipos",
                        method="POST",
                        body={"line": f"resupply {recv} fuel 50"},
                        headers=hdr,
                    )
                    self.assertEqual(c2, 403, f"{name} must get 403 on ShipOS resupply: {r2}")

                # ENGINEERING claims engineering seat -> other session gets `occupied`, ENGINEERING succeeds!
                c_cl, _ = _http_json(
                    f"{gw.url}/api/v2/ships/{donor}/commands",
                    method="POST",
                    body={"type": "claim", "seat": "engineering", "session": "eng_s1"},
                    headers=eng_h,
                )
                self.assertEqual(c_cl, 200)

                c_occ, r_occ = _http_json(
                    f"{gw.url}/api/v2/ships/{donor}/resupply",
                    method="POST",
                    body={"target_ship_id": recv, "resource": "main_fuel", "amount": 50, "session": "cap_s2"},
                    headers=cap_h,
                )
                self.assertEqual(c_occ, 400, r_occ)
                self.assertEqual(r_occ.get("reason"), "occupied")

                c_ok, r_ok = _http_json(
                    f"{gw.url}/api/v2/ships/{donor}/resupply",
                    method="POST",
                    body={"target_ship_id": recv, "resource": "main_fuel", "amount": 75, "session": "eng_s1"},
                    headers=eng_h,
                )
                self.assertEqual(c_ok, 200, r_ok)
                self.assertEqual(r_ok.get("transferred"), 75.0)
                self.assertEqual(r_ok.get("receiver_now"), 275.0)
            finally:
                gw.stop()

    def test_live_chrome_cdp_universe_umbilical_resupply_e2e(self) -> None:
        chrome = _find_chrome()
        if not chrome:
            self.skipTest("Chrome/Chromium binary not installed")

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu26_cdp.db"
            donor = "hesper_01"
            recv = "meridian_02"

            def _setup(w, _toks):
                w.runtime.dispatch({"type": "undock", "ship_id": donor, "principal_id": "acc_captain", "session": "acc_captain:u"})
                w.runtime.dispatch({"type": "undock", "ship_id": recv, "principal_id": "acc_captain", "session": "acc_captain:u"})
                w.scheduler.nodes[recv].position_m = add(w.scheduler.nodes[donor].position_m, (75.0, 0.0, 0.0))
                w.scheduler.nodes[recv].velocity_mps = w.scheduler.nodes[donor].velocity_mps
                w.scheduler.nodes[recv].engineering.main_fuel_kg = 180.0
                return {"d_fuel0": float(w.scheduler.nodes[donor].engineering.main_fuel_kg)}

            gw = _GatewayThread(db, seed=73, setup_fn=_setup)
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
                pu_url = f"{gw.url}/universe?token={cap_tok}&ship={donor}"
                _cdp_set_viewport(ws_url, 1440, 960)
                _cdp_eval(ws_url, f"location.href = {json.dumps(pu_url)}; true;")
                time.sleep(1.6)

                res_ui = _cdp_eval(ws_url, """
                    (async () => {
                        window.__pu26Errs = [];
                        window.addEventListener('error', (e) => window.__pu26Errs.push(String(e.message || e)));
                        window.addEventListener('unhandledrejection', (e) => window.__pu26Errs.push(String(e.reason || e)));
                        const wait = (ms) => new Promise((r) => setTimeout(r, ms));
                        const det = document.getElementById('puResupplyDetails');
                        if (det) det.open = true;
                        await wait(250);
                        const readout = document.getElementById('puResupplyReadout')?.textContent || '';
                        const tgtSel = document.getElementById('puResupplyTargetSelect');
                        const amtInp = document.getElementById('puResupplyAmountInput');
                        amtInp.value = '150';
                        document.getElementById('puResupplySubmitBtn').click();
                        await wait(500);
                        return {
                            readout,
                            targetVal: tgtSel?.value || '',
                            overflowDesk: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                            errs: window.__pu26Errs || [],
                        };
                    })()
                """)
                self.assertEqual(res_ui["errs"], [], f"Unexpected JS errors: {res_ui['errs']}")
                self.assertIn("UMBILICAL READY", res_ui["readout"])
                self.assertEqual(res_ui["targetVal"], recv)
                self.assertLessEqual(int(res_ui["overflowDesk"]), 2, f"Desktop overflow > 2px: {res_ui['overflowDesk']}")

                # Verify exact server mass conservation after Web transfer!
                fuels = gw.run_on_loop(lambda w: {
                    "donor": float(w.scheduler.nodes[donor].engineering.main_fuel_kg),
                    "recv": float(w.scheduler.nodes[recv].engineering.main_fuel_kg),
                })
                self.assertAlmostEqual(fuels["donor"], gw.extra["d_fuel0"] - 150.0, places=2)
                self.assertAlmostEqual(fuels["recv"], 330.0, places=2)

                # Mobile 390x844 responsive overflow check!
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
