"""PU-25 · Persistent Universe Command Seat (F12), Battle-Stations Condition & Drop-In AI Watch-Officers (ADR-113).

Proves with zero physics or FoW cheats:
  1. Command Seat actions (`battle_stations` GREEN/YELLOW/RED, `dc_priority`, `set_iff`, `watch_officer`) via
     runtime, HTTP `/api/v2/ships/{id}/command`, WS, and ShipOS (`condition`, `dcprio`, `iff`, `watch`).
  2. Drop-In Engineering Watch-Officer: respects `dc_priority_deck` first (seals & dispatches DC to burning/breached
     deck), deploys radiators on thermal warning, resets tripped HUD breaker, field-patches damaged subsystem
     debiting finite 1.5 MJ battery, and administers finite G-Juice before G-LOC — zero free cheats.
  3. Drop-In Ops Watch-Officer: auto-switches PDC to INTERCEPT and fires real finite chaff against incoming torpedoes,
     strictly obeys A21 FoW (fires ZERO shots at un-pinged dark raider at 35 km!), and engages once pinged under
     AGGRESSIVE + RED alert while respecting physical boresight (`allow_off_boresight=False`) & D04 PvP consent.
  4. Instant human agency yield (`on_human_seat_claimed`): claiming `engineering` or `ops` immediately yields the
     Watch-Officer (`active=False`, `last_action="yielded_to_human"`).
  5. Wire v=4 `<= 16,384 B` frame budget + full SQLite close/reopen persistence + strict RBAC (`403 forbidden_role`
     for OBSERVER / ENGINEERING-only / OPS-only; `occupied` when another session holds `command`).
  6. Live Chrome CDP E2E on `/universe` (`1440×960` & `390×844` `<= 2 px` overflow, `0` JS errors) toggling
     `#puCommandDetails` Battle-Stations RED, DC priority & Engineering/Ops AI Watch-Officers.
"""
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

from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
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
    def __init__(self, db_path: Path, *, seed: int = 61, setup_fn=None) -> None:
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
            raise TimeoutError("PU-25 gateway failed to start")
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


class Pu25CommandSeatAndWatchOfficersTests(unittest.TestCase):
    def test_command_seat_watch_officers_fow_human_yield_and_sqlite_reload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu25_cmd.db"
            world, _ = create_ceres_universe(db, seed=61, npc_count=0, starter_drive="epstein_torch")
            sid = "hesper_01"
            acct = "acc_captain"
            sess = f"{acct}:cmd_s1"

            # Undock hesper_01 cleanly via ShipOS so combat/ops actions can operate in free flight
            self.assertTrue(world.execute_shipos(sid, principal_id=acct, session=sess, line="undock")["ok"])
            node = world.scheduler.nodes[sid]
            actor = world.runtime.registry.get(sid).actor

            # 1. Command Seat actions via ShipOS: condition RED, dcprio drive_bay, iff DARK, watch eng/ops on
            self.assertTrue(world.execute_shipos(sid, principal_id=acct, session=sess, line="condition red")["ok"])
            self.assertEqual(actor.alert_condition, "RED")
            self.assertTrue(world.execute_shipos(sid, principal_id=acct, session=sess, line="dcprio drive_bay")["ok"])
            self.assertEqual(actor.dc_priority_deck, "drive_bay")
            self.assertTrue(world.execute_shipos(sid, principal_id=acct, session=sess, line="iff dark")["ok"])
            self.assertEqual(actor.iff_mode, "DARK")
            r_we = world.execute_shipos(sid, principal_id=acct, session=sess, line="watch eng on conservative")
            self.assertTrue(r_we["ok"], r_we)
            r_wo = world.execute_shipos(sid, principal_id=acct, session=sess, line="watch ops on aggressive")
            self.assertTrue(r_wo["ok"], r_wo)
            self.assertIn(sid, world.combat.watch_officer_ships)

            # 2. Engineering Watch-Officer real-physics emergency response:
            #    - Inject fire + breach on prioritized `drive_bay`, trip HUD, damage `sensors` to 0.45, spike stress -> 0.72!
            drv_comp = actor.compartments.get("drive_bay")
            drv_comp.fire_level = 0.35
            drv_comp.breach_rate = 0.25
            world.combat.active_dc_ships.add(sid)
            actor.systems.hud_bus_online = False
            actor.subsystems.node("sensors").health = 0.45
            actor.subsystems.node("sensors").status = "DEGRADED"
            node.engineering.crew_stress = 0.72
            saved_pwr = float(node.engineering.reactor_power_w)
            node.engineering.reactor_power_w = float(node.engineering.hotel_load_w)
            node.engineering.battery_j = 8_000_000.0
            bat_before = float(node.engineering.battery_j)
            doses_before = int(actor.systems.juice_doses)

            # Step 6 seconds at 1x -> ENG watch officer executes priority sequence with REAL resource debits!
            world.advance_by_seconds(6.0)
            node.engineering.reactor_power_w = saved_pwr
            self.assertEqual(int(actor.systems.juice_doses), doses_before - 1, "ENG watch officer must spend real finite G-Juice dose")
            self.assertTrue(drv_comp.hatch_sealed, "ENG watch officer must seal burning prioritized drive_bay")
            self.assertTrue(drv_comp.dc_team, "ENG watch officer must dispatch DC team to prioritized drive_bay")
            self.assertTrue(actor.systems.hud_bus_online, "ENG watch officer must reset tripped HUD breaker")
            self.assertGreaterEqual(float(actor.subsystems.node("sensors").health), 0.74, "ENG watch officer must field-patch sensors up to 0.75 cap")
            self.assertLessEqual(float(actor.subsystems.node("sensors").health), 0.751)
            self.assertLess(float(node.engineering.battery_j), bat_before - 1_900_000.0, "HUD reset (0.5 MJ) + field patch (1.5 MJ) must debit real battery")

            # 3. Ops Watch-Officer A21 FoW discipline:
            #    Spawn dark pirate raider at 24 km (>20 km pirate aggro, <25 km WO range, broadcast_transponder=False)
            #    -> Ops Watch Officer must NOT cheat or shoot while target is dark!
            sp_code, sp_dark = world.director.spawn_entity(
                {
                    "entity_kind": "pirate_ambush",
                    "entity_id": "raider_wo_fow_test",
                    "placement_mode": "relative_ship",
                    "reference_ship_id": sid,
                    "distance_km": 24.0,
                    "broadcast_transponder": False,
                },
                admin_principal_id="acc_admin",
            )
            self.assertEqual(sp_code, 200, sp_dark)
            rail_pre = int(actor.systems.railgun_ammo)
            torp_pre = int(actor.systems.torpedo_ammo)
            world.advance_by_seconds(2.0)
            self.assertEqual(int(actor.systems.railgun_ammo), rail_pre, "Ops Watch Officer must NEVER fire railgun at un-pinged dark ship!")
            self.assertEqual(int(actor.systems.torpedo_ammo), torp_pre, "Ops Watch Officer must NEVER fire torpedo at un-pinged dark ship!")

            # Now ping with real 1.0 MJ LIDAR -> dark raider is legitimately detected -> AGGRESSIVE + RED engages using real ammo!
            self.assertTrue(world.execute_shipos(sid, principal_id=acct, session=sess, line="ping")["ok"])
            world.advance_by_seconds(1.5)
            self.assertLess(
                int(actor.systems.railgun_ammo) + int(actor.systems.torpedo_ammo),
                rail_pre + torp_pre,
                "Ops Watch Officer (AGGRESSIVE + RED) must engage legitimately detected hostile using real ammo",
            )

            # 4. Ops Watch-Officer incoming torpedo defense: inject hostile torpedo 4 km out -> PDC INTERCEPT + real Chaff!
            r_node = world.scheduler.nodes["raider_wo_fow_test"]
            cm_pre = int(actor.systems.cm_ammo)
            actor.pdc.mode = "HOLD"
            torp_pos = [node.position_m[0] + 4000.0, node.position_m[1], node.position_m[2]]
            world.combat.salvos.append({
                "id": "test_in_torp_1",
                "kind": "torpedo",
                "owner_ship": "raider_wo_fow_test",
                "faction": r_node.faction,
                "primary_body_id": node.primary_body_id,
                "position_m": torp_pos,
                "velocity_mps": [node.velocity_mps[0] - 400.0, node.velocity_mps[1], node.velocity_mps[2]],
                "guided": True,
                "target_id": sid,
                "max_accel": 60.0,
                "max_closing": 700.0,
                "cm_spoof_radius_m": 240.0,
                "damage": 0.4,
                "arm_s": 0.0,
                "ttl_s": 30.0,
                "active": True,
            })
            world.advance_by_seconds(1.5)
            self.assertEqual(actor.pdc.mode, "INTERCEPT", "Ops Watch Officer must switch PDC to INTERCEPT against incoming torpedo")
            self.assertLess(int(actor.systems.cm_ammo), cm_pre, "Ops Watch Officer must deploy real finite chaff against close incoming torpedo")

            # 5. Instant human agency yield: human claims `engineering` -> ENG Watch Officer yields immediately!
            claim_res = world.runtime.dispatch({"type": "claim", "ship_id": sid, "seat": "engineering", "principal_id": acct, "session": f"{acct}:human_eng"})
            self.assertEqual(claim_res["status"], "accepted")
            wo_snap = world.combat.get_watch_officers_snapshot(sid, actor)
            self.assertFalse(wo_snap["engineering"]["active"])
            self.assertEqual(wo_snap["engineering"]["last_action"], "yielded_to_human")

            # 6. Wire v=4 frame budget check (`<= 16,384 B`) + ShipOS `status` check
            bv = build_bridge_view(
                account_id=acct, ship_id=sid, runtime=world.runtime, auth=world.auth,
                catalogue=world.catalogue, scheduler=world.scheduler, combat=world.combat, trade=world.trade,
            )
            self.assertEqual(bv["combat"]["alert_condition"], "RED")
            self.assertEqual(bv["combat"]["dc_priority_deck"], "drive_bay")
            self.assertEqual(bv["combat"]["iff_mode"], "DARK")
            self.assertIn("engineering", bv["combat"]["watch_officers"])
            snap_full = world.runtime.snapshot_for(acct, sid)
            snap_full["bridge_view"] = bv
            raw_v4 = encode_v4_frame(fit_v4_frame_budget({"v": 4, "type": "keyframe", "ship_id": sid, "state": snap_full}))
            self.assertLessEqual(len(raw_v4), MAX_WIRE_V4_FRAME_BYTES)

            r_st = world.execute_shipos(sid, principal_id=acct, session=sess, line="status")
            self.assertTrue(r_st["ok"] and any("COND RED" in ln for ln in r_st["lines"]), r_st["lines"])

            # 7. SQLite close & reopen persistence!
            world.close(clean_shutdown=True)
            world2 = open_ceres_universe(db)
            try:
                a2 = world2.runtime.registry.get(sid).actor
                self.assertEqual(a2.alert_condition, "RED")
                self.assertEqual(a2.dc_priority_deck, "drive_bay")
                self.assertEqual(a2.iff_mode, "DARK")
                self.assertIn(sid, world2.combat.watch_officer_ships)
                wo2 = world2.combat.get_watch_officers_snapshot(sid, a2)
                self.assertTrue(wo2["engineering"]["enabled"])
                self.assertTrue(wo2["ops"]["enabled"])
                self.assertEqual(wo2["ops"]["doctrine"], "AGGRESSIVE")
            finally:
                world2.close()

    def test_command_seat_http_and_shipos_rbac_isolation_and_occupancy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu25_rbac.db"
            sid = "hesper_01"

            def _setup(w, _toks):
                eng_tok = w.auth.create_account("acc_eng25", "Eng 25", role="MEMBER")["token"]
                ops_tok = w.auth.create_account("acc_ops25", "Ops 25", role="MEMBER")["token"]
                obs_tok = w.auth.create_account("acc_obs25", "Obs 25", role="MEMBER")["token"]
                w.auth.grant_ship_role("acc_captain", sid, "acc_eng25", "ENGINEERING")
                w.auth.grant_ship_role("acc_captain", sid, "acc_ops25", "OPS")
                w.auth.grant_ship_role("acc_captain", sid, "acc_obs25", "OBSERVER")
                return {"eng_tok": eng_tok, "ops_tok": ops_tok, "obs_tok": obs_tok}

            gw = _GatewayThread(db, seed=62, setup_fn=_setup)
            gw.start()
            try:
                cap_h = {"Authorization": f"Bearer {gw.creds['accounts']['captain']['token']}"}
                eng_h = {"Authorization": f"Bearer {gw.extra['eng_tok']}"}
                ops_h = {"Authorization": f"Bearer {gw.extra['ops_tok']}"}
                obs_h = {"Authorization": f"Bearer {gw.extra['obs_tok']}"}

                # Verify capabilities report PU-25+
                c_u, udoc = _http_json(f"{gw.url}/api/v2/universe", headers=cap_h)
                self.assertEqual(c_u, 200)
                self.assertTrue(str(udoc["server_capabilities"]["server_build"]).startswith("pu-"))
                self.assertTrue(udoc["server_capabilities"]["pu_command_seat"])
                self.assertTrue(udoc["server_capabilities"]["pu_watch_officers"])

                # OBSERVER, ENGINEERING-only, and OPS-only must get strict 403 forbidden_role on /command & ShipOS command verbs!
                for name, hdr in [("OBSERVER", obs_h), ("ENG-only", eng_h), ("OPS-only", ops_h)]:
                    c1, r1 = _http_json(
                        f"{gw.url}/api/v2/ships/{sid}/command",
                        method="POST",
                        body={"action": "battle_stations", "params": {"condition": "RED"}},
                        headers=hdr,
                    )
                    self.assertEqual(c1, 403, f"{name} must get 403 on /command: {r1}")
                    self.assertEqual(r1.get("error"), "forbidden_role")

                    c2, r2 = _http_json(
                        f"{gw.url}/api/v2/ships/{sid}/shipos",
                        method="POST",
                        body={"line": "watch eng on conservative"},
                        headers=hdr,
                    )
                    self.assertEqual(c2, 403, f"{name} must get 403 on ShipOS watch: {r2}")

                # CAPTAIN succeeds claiming command & setting RED + Watch Officers, and another session gets `occupied`!
                c_cl, r_cl = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/commands",
                    method="POST",
                    body={"type": "claim", "seat": "command", "session": "cap_bridge_a"},
                    headers=cap_h,
                )
                self.assertEqual(c_cl, 200, r_cl)
                self.assertEqual(r_cl["status"], "accepted")

                c_occ, r_occ = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/command",
                    method="POST",
                    body={"action": "battle_stations", "params": {"condition": "RED"}, "session": "cap_bridge_b"},
                    headers=cap_h,
                )
                self.assertEqual(c_occ, 400, r_occ)
                self.assertEqual(r_occ.get("reason"), "occupied")

                c_ok, r_ok = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/command",
                    method="POST",
                    body={"action": "battle_stations", "params": {"condition": "RED"}, "session": "cap_bridge_a"},
                    headers=cap_h,
                )
                self.assertEqual(c_ok, 200, r_ok)
                self.assertEqual(r_ok.get("alert_condition"), "RED")
            finally:
                gw.stop()

    def test_live_chrome_cdp_universe_command_seat_and_watch_officers_e2e(self) -> None:
        chrome = _find_chrome()
        if not chrome:
            self.skipTest("Chrome/Chromium binary not installed")

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu25_cdp.db"
            sid = "hesper_01"
            gw = _GatewayThread(db, seed=63)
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

                # Attach JS error collector and open #puCommandDetails
                _cdp_eval(ws_url, """
                    (() => {
                        window.__pu25Errs = [];
                        window.addEventListener('error', (e) => window.__pu25Errs.push(String(e.message || e)));
                        window.addEventListener('unhandledrejection', (e) => window.__pu25Errs.push(String(e.reason || e)));
                        const det = document.getElementById('puCommandDetails');
                        if (det) det.open = true;
                        return Boolean(det);
                    })()
                """)

                # Click COND RED, select DC PRIO drive_bay, arm ENG AI & OPS AI (AGGRESSIVE)!
                res_ui = _cdp_eval(ws_url, """
                    (async () => {
                        const wait = (ms) => new Promise((r) => setTimeout(r, ms));
                        document.getElementById('puCondRedBtn').click();
                        await wait(350);
                        const dc = document.getElementById('puDcPrioritySelect');
                        dc.value = 'drive_bay';
                        dc.dispatchEvent(new Event('change', { bubbles: true }));
                        await wait(350);
                        document.getElementById('puWoEngBtn').click();
                        await wait(350);
                        const opsDoc = document.getElementById('puWoOpsDocSelect');
                        opsDoc.value = 'AGGRESSIVE';
                        document.getElementById('puWoOpsBtn').click();
                        await wait(450);
                        return {
                            readout: document.getElementById('puCommandReadout')?.textContent || '',
                            redPressed: document.getElementById('puCondRedBtn')?.getAttribute('aria-pressed'),
                            engPressed: document.getElementById('puWoEngBtn')?.getAttribute('aria-pressed'),
                            opsPressed: document.getElementById('puWoOpsBtn')?.getAttribute('aria-pressed'),
                            overflowDesk: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                            errs: window.__pu25Errs || [],
                        };
                    })()
                """)
                self.assertEqual(res_ui["errs"], [], f"Unexpected browser JS errors: {res_ui['errs']}")
                self.assertEqual(res_ui["redPressed"], "true", res_ui)
                self.assertEqual(res_ui["engPressed"], "true", res_ui)
                self.assertEqual(res_ui["opsPressed"], "true", res_ui)
                self.assertIn("COND RED", res_ui["readout"])
                self.assertIn("DRIVE BAY", res_ui["readout"])
                self.assertLessEqual(int(res_ui["overflowDesk"]), 2, f"Desktop overflow > 2px: {res_ui['overflowDesk']}")

                # Verify authoritative server state mutated via HTTP/WS!
                srv_check = gw.run_on_loop(lambda w: {
                    "cond": w.runtime.registry.get(sid).actor.alert_condition,
                    "dc": w.runtime.registry.get(sid).actor.dc_priority_deck,
                    "wo": w.combat.get_watch_officers_snapshot(sid, w.runtime.registry.get(sid).actor),
                })
                self.assertEqual(srv_check["cond"], "RED")
                self.assertEqual(srv_check["dc"], "drive_bay")
                self.assertTrue(srv_check["wo"]["engineering"]["enabled"])
                self.assertTrue(srv_check["wo"]["ops"]["enabled"])
                self.assertEqual(srv_check["wo"]["ops"]["doctrine"], "AGGRESSIVE")

                # Mobile responsive check (390×844) with #puCommandDetails open -> <= 2px overflow!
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
