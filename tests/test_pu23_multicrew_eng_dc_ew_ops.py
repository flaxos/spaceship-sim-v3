"""PU-23 · Live Multi-Crew PU Engineering (F6), 6-Deck Damage Control, Stealth/EW Ops (F7) & RBAC Parity (ADR-111)."""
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

from flight_lab.motion import add, norm, sub
from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.engineering import advance_engineering_interval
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
    def __init__(self, db_path: Path, *, seed: int = 42, setup_fn=None) -> None:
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


class Pu23MultiCrewEngDcEwOpsTests(unittest.TestCase):
    def test_pu_engineering_field_patch_6deck_dc_stealth_juice_and_sqlite_reload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu23_eng.db"
            world, creds = create_ceres_universe(db, seed=41, starter_drive="epstein_torch")
            sid = "hesper_01"
            acct = "acc_captain"
            sess = f"{acct}:eng_s1"

            # Undock so we can exercise underway combat damage, DC, stealth cooling & G-Juice
            r_und = world.runtime.dispatch({"type": "undock", "ship_id": sid, "principal_id": acct, "session": sess})
            self.assertEqual(r_und["status"], "accepted")

            node = world.scheduler.nodes[sid]
            actor = world.runtime.registry.get(sid).actor
            now_ns = int(world.runtime.clock.sim_time_ns)

            # 1. Inflict real combat damage on drive_a -> pressurized drive_bay fire + hull breach + O2 leak
            hit = world.combat.apply_combat_hit(
                sid, damage=0.58, attacker_id="raider_x", weapon_label="Railgun slug",
                now_ns=now_ns, preferred_subsystem="drive_a",
            )
            self.assertTrue(hit["hit"])
            self.assertFalse(hit["destroyed"])
            self.assertLess(actor.subsystems.node("drive_a").health, 0.50)
            self.assertGreater(actor.compartments.get("drive_bay").fire_level, 0.35)
            self.assertGreater(actor.compartments.get("drive_bay").breach_rate, 0.30)
            self.assertGreater(node.engineering.o2_leak_kg_s, 0.0)

            # 2. Underway field_patch debits finite 1.5 MJ battery and respects 0.75 cap (destroyed nodes refused)
            bat_before = float(node.engineering.battery_j)
            r_p1 = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "field_patch", "params": {"target": "drive_a"},
            })
            self.assertEqual(r_p1["status"], "accepted")
            self.assertLess(float(node.engineering.battery_j), bat_before - 1_400_000.0)
            self.assertGreater(float(actor.subsystems.node("drive_a").health), 0.60)
            # Second patch reaches exact 0.75 underway cap
            r_p1b = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "field_patch", "params": {"target": "drive_a"},
            })
            self.assertEqual(r_p1b["status"], "accepted")
            self.assertAlmostEqual(float(actor.subsystems.node("drive_a").health), 0.75, places=3)
            # Third patch above 0.75 cap must refuse cleanly
            r_p2 = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "field_patch", "params": {"target": "drive_a"},
            })
            self.assertEqual(r_p2["status"], "denied")
            self.assertEqual(r_p2["reason"], "already_at_field_cap")
            # Destroyed node (health == 0.0) cannot be field-patched underway
            actor.subsystems.node("optics_cam").apply_damage(1.5)
            r_p_dst = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "field_patch", "params": {"target": "optics_cam"},
            })
            self.assertEqual(r_p_dst["status"], "denied")
            self.assertEqual(r_p_dst["reason"], "subsystem_destroyed")

            # 3. 6-Deck Damage Control: seal drive_bay hatch, vent to vacuum (extinguishes fire!), send DC team (seals breach -> o2_leak_kg_s == 0!)
            r_seal = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "hatch_seal", "params": {"target": "drive_bay", "sealed": True},
            })
            self.assertEqual(r_seal["status"], "accepted")
            r_vent = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "vent_comp", "params": {"target": "drive_bay", "vent": True},
            })
            self.assertEqual(r_vent["status"], "accepted")
            r_dc = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "dc_send", "params": {"target": "drive_bay"},
            })
            self.assertEqual(r_dc["status"], "accepted")

            # Advance 15 seconds of live 60 Hz DC physics
            for _ in range(90):
                world.combat.advance_step(0.15, int(world.runtime.clock.sim_time_ns))
            db_comp = actor.compartments.get("drive_bay")
            self.assertEqual(db_comp.fire_level, 0.0, "Vacuum + DC must extinguish deck fire")
            self.assertEqual(db_comp.breach_rate, 0.0, "DC team must seal hull breach")
            self.assertEqual(node.engineering.o2_leak_kg_s, 0.0, "Sealing breach must stop live O2 leak")

            # Re-pressurizing vented deck consumes real finite O2!
            o2_before = float(node.engineering.o2_kg)
            r_press = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "vent_comp", "params": {"target": "drive_bay", "vent": False},
            })
            self.assertEqual(r_press["status"], "accepted")
            self.assertLess(float(node.engineering.o2_kg), o2_before - 0.15)

            # 4. Stealth radiator retraction drops IR signature sharply while causing real heat soak
            node.engineering.temp_k = 540.0
            bv_ext = build_bridge_view(
                account_id=acct, ship_id=sid, runtime=world.runtime, auth=world.auth,
                catalogue=world.catalogue, scheduler=world.scheduler, combat=world.combat, trade=world.trade,
            )
            ir_ext = float(bv_ext["combat"]["ir_signature_kw"])
            r_rad = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "radiator_deploy", "params": {"deployed": False},
            })
            self.assertEqual(r_rad["status"], "accepted")
            bv_ret = build_bridge_view(
                account_id=acct, ship_id=sid, runtime=world.runtime, auth=world.auth,
                catalogue=world.catalogue, scheduler=world.scheduler, combat=world.combat, trade=world.trade,
            )
            ir_ret = float(bv_ret["combat"]["ir_signature_kw"])
            self.assertFalse(bv_ret["combat"]["radiator_deployed"])
            self.assertLess(ir_ret, ir_ext * 0.15, f"Retracting radiators must slash IR ({ir_ret} vs {ir_ext})")

            # 5. G-Juice multiplies effective max_safe_g by 1.75x & guards against stim overdose
            r_j1 = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "inject_juice", "params": {},
            })
            self.assertEqual(r_j1["status"], "accepted")
            self.assertEqual(r_j1["juice_doses"], 2)
            self.assertGreater(node.engineering.juice_timer_s, 55.0)
            # Sustaining 1.5 G with max_safe_g=1.0 under G-Juice (eff 1.75 G) must accrue 0 stress!
            node.engineering.crew_stress = 0.0
            thrust_15g = node.engineering.total_mass_kg * 1.5 * 9.80665
            advance_engineering_interval(node.engineering, 10.0, requested_thrust_n=thrust_15g, profile=node.profile)
            self.assertEqual(node.engineering.crew_stress, 0.0, "G-Juice 1.75x must protect crew at 1.5 G")
            # Injecting 2 more times pushes stim_load to 0.90; 4th/overdose is blocked
            node.engineering.stim_load = 0.88
            r_j_ov = world.runtime.dispatch({
                "type": "engineering", "ship_id": sid, "principal_id": acct, "session": sess,
                "action": "inject_juice", "params": {},
            })
            self.assertEqual(r_j_ov["status"], "denied")
            self.assertEqual(r_j_ov["reason"], "stim_overdose_risk")

            # Verify Wire v=4 frame stays strictly under 16 KiB with full compartments + subsystems telemetry
            snap_full = world.runtime.snapshot_for(acct, sid)
            snap_full["bridge_view"] = bv_ret
            v4_bytes = encode_v4_frame(fit_v4_frame_budget({"v": 4, "type": "keyframe", "ship_id": sid, "state": snap_full}))
            self.assertLessEqual(len(v4_bytes), MAX_WIRE_V4_FRAME_BYTES)

            # 6. Persist via SQLite checkpoint, close & reopen -> verify DC, subsystems, stealth & juice survive bit-for-bit!
            drive_a_before_close = float(actor.subsystems.node("drive_a").health)
            self.assertGreater(drive_a_before_close, 0.70)
            self.assertLessEqual(drive_a_before_close, 0.75)
            world.close(clean_shutdown=True)

            world2 = open_ceres_universe(db)
            try:
                n2 = world2.scheduler.nodes[sid]
                a2 = world2.runtime.registry.get(sid).actor
                self.assertFalse(n2.engineering.radiator_deployed)
                self.assertEqual(a2.systems.juice_doses, 2)
                self.assertTrue(a2.compartments.get("drive_bay").hatch_sealed)
                self.assertAlmostEqual(float(a2.subsystems.node("drive_a").health), drive_a_before_close, places=4)
                self.assertEqual(a2.subsystems.node("optics_cam").status, "DESTROYED")

                # Re-dock & run conserved dock repair_hull -> restores optics_cam to 1.0, refills juice 3/3, clears stim!
                st_id = "ceres_low_depot"
                p_st = world2.catalogue.port_state_bci(st_id, "berth_alpha", int(world2.runtime.clock.sim_time_ns))
                n2.position_m = p_st.position_m
                n2.velocity_mps = p_st.velocity_mps
                n2.q_wxyz = p_st.q_wxyz
                n2.fidelity = "DOCKED"
                n2.docked_station_id = st_id
                n2.docked_berth_id = "berth_alpha"
                rep = world2.trade.request_service(ship_id=sid, principal_id=acct, request={"service": "repair_hull"})
                self.assertTrue(rep["ok"], rep)
                self.assertEqual(a2.subsystems.node("optics_cam").status, "NOMINAL")
                self.assertEqual(a2.systems.juice_doses, 3)
                self.assertEqual(n2.engineering.stim_load, 0.0)
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.close()

    def test_multicrew_seat_ownership_rbac_ew_jammer_and_called_shots(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu23_rbac.db"
            sid = "hesper_01"
            eng_acct = "acc_chief_eng"
            ops_acct = "acc_tact_ops"
            obs_acct = "acc_guest_obs"

            def _setup(w, _toks):
                eng_tok = w.auth.create_account(eng_acct, "Chief Eng", role="MEMBER")["token"]
                ops_tok = w.auth.create_account(ops_acct, "Tactical Ops", role="MEMBER")["token"]
                obs_tok = w.auth.create_account(obs_acct, "Guest Obs", role="MEMBER")["token"]
                assert w.auth.grant_ship_role("acc_captain", sid, eng_acct, "ENGINEERING")["ok"]
                assert w.auth.grant_ship_role("acc_captain", sid, ops_acct, "OPS")["ok"]
                assert w.auth.grant_ship_role("acc_captain", sid, obs_acct, "OBSERVER")["ok"]
                w.runtime.dispatch({"type": "undock", "ship_id": sid, "principal_id": "acc_captain", "session": "acc_captain:helm"})
                return {"eng_tok": eng_tok, "ops_tok": ops_tok, "obs_tok": obs_tok}

            gw = _GatewayThread(db, seed=42, setup_fn=_setup)
            gw.start()
            try:
                cap_h = {"Authorization": f"Bearer {gw.creds['accounts']['captain']['token']}"}
                eng_h = {"Authorization": f"Bearer {gw.extra['eng_tok']}"}
                ops_h = {"Authorization": f"Bearer {gw.extra['ops_tok']}"}
                obs_h = {"Authorization": f"Bearer {gw.extra['obs_tok']}"}

                # Check server capabilities reflect PU-23+ multi-crew capabilities
                st_u, udoc = _http_json(f"{gw.url}/api/v2/universe", headers=cap_h)
                self.assertEqual(st_u, 200)
                self.assertTrue(str(udoc["server_capabilities"]["server_build"]).startswith("pu-"))
                self.assertTrue(udoc["server_capabilities"]["pu_engineering_dc"])
                self.assertTrue(udoc["server_capabilities"]["pu_ops_ew"])

                # 1. OBSERVER gets strict 403 on engineering, ops & seat claims
                for path, body in [
                    (f"/api/v2/ships/{sid}/engineering", {"action": "radiator_deploy", "params": {"deployed": False}}),
                    (f"/api/v2/ships/{sid}/ops", {"action": "set_jammer", "params": {"enabled": True}}),
                    (f"/api/v2/ships/{sid}/commands", {"type": "claim", "seat": "engineering"}),
                ]:
                    code, resp = _http_json(f"{gw.url}{path}", method="POST", body=body, headers=obs_h)
                    self.assertEqual(code, 403, f"OBSERVER must get 403 on {path}: {resp}")
                    self.assertEqual(resp.get("error"), "forbidden_role")

                # 2. ENGINEERING-only mate cannot touch ops or helm, CAN claim engineering & toggle radiators!
                c_bad_ops, _ = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/ops", method="POST",
                    body={"action": "set_jammer", "params": {"enabled": True}}, headers=eng_h,
                )
                self.assertEqual(c_bad_ops, 403)
                c_claim_e, r_claim_e = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/commands", method="POST",
                    body={"type": "claim", "seat": "engineering", "session": "eng_pad"}, headers=eng_h,
                )
                self.assertEqual(c_claim_e, 200, r_claim_e)
                # While ENG mate holds engineering seat, Captain's different session gets denied "occupied"!
                c_occ, r_occ = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/engineering", method="POST",
                    body={"action": "radiator_deploy", "params": {"deployed": False}, "session": "cap_bridge"}, headers=cap_h,
                )
                self.assertEqual(c_occ, 400)
                self.assertEqual(r_occ.get("reason"), "occupied")
                # ENG mate's owning session succeeds cleanly
                c_rad, r_rad = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/engineering", method="POST",
                    body={"action": "radiator_deploy", "params": {"deployed": False}, "session": "eng_pad"}, headers=eng_h,
                )
                self.assertEqual(c_rad, 200, r_rad)
                self.assertFalse(r_rad["radiator_deployed"])

                # 3. OPS-only mate cannot touch engineering, CAN claim ops, set called shot & engage 1.2 MW EW Jammer!
                c_bad_eng, _ = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/engineering", method="POST",
                    body={"action": "inject_juice", "params": {}}, headers=ops_h,
                )
                self.assertEqual(c_bad_eng, 403)
                c_sub, r_sub = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/ops", method="POST",
                    body={"action": "target_subsystem", "params": {"subsystem": "reactor"}, "session": "ops_pad"}, headers=ops_h,
                )
                self.assertEqual(c_sub, 200, r_sub)
                self.assertEqual(r_sub["target_subsystem"], "reactor")

                bat_0, temp_0 = gw.run_on_loop(lambda w: (float(w.scheduler.nodes[sid].engineering.battery_j), float(w.scheduler.nodes[sid].engineering.temp_k)))
                c_jam, r_jam = _http_json(
                    f"{gw.url}/api/v2/ships/{sid}/ops", method="POST",
                    body={"action": "set_jammer", "params": {"enabled": True}, "session": "ops_pad"}, headers=ops_h,
                )
                self.assertEqual(c_jam, 200, r_jam)
                self.assertTrue(r_jam["jammer_active"])

                # Step 3 seconds on gateway thread -> jammer drains real 1.2 MW battery & heats ship, broadcasts EM_JAMMER, and called-shot hits reactor!
                def _verify_jammer_and_called_shot(w):
                    for _ in range(30):
                        w.combat.advance_step(0.1, int(w.runtime.clock.sim_time_ns))
                    bat_1 = float(w.scheduler.nodes[sid].engineering.battery_j)
                    temp_1 = float(w.scheduler.nodes[sid].engineering.temp_k)
                    bty = w.trade.list_bounties(ship_id=sid)[0]
                    acc_b = w.trade.accept_bounty(bounty_id=bty["bounty_id"], ship_id=sid, principal_id="acc_captain")
                    assert acc_b["ok"], acc_b
                    raider_id = acc_b["bounty"]["target_ship_id"]
                    n_h = w.scheduler.nodes[sid]
                    n_r = w.scheduler.nodes[raider_id]
                    n_r.position_m = add(n_h.position_m, (1500.0, 0.0, 0.0))
                    n_r.velocity_mps = n_h.velocity_mps
                    det, why = w.combat.is_sensor_detected_by(raider_id, sid, int(w.runtime.clock.sim_time_ns))
                    w.combat.trigger_sensor_ping(sid, principal_id=ops_acct, session=f"{ops_acct}:ops_pad", now_ns=int(w.runtime.clock.sim_time_ns))
                    n_h.q_wxyz = (1.0, 0.0, 0.0, 0.0)
                    w.runtime.registry.get(sid).actor.motion.q = (1.0, 0.0, 0.0, 0.0)
                    r_fire = w.combat.fire_railgun(
                        sid, principal_id=ops_acct, session=f"{ops_acct}:ops_pad",
                        target_id=raider_id, now_ns=int(w.runtime.clock.sim_time_ns), auth=w.auth,
                    )
                    assert r_fire["ok"], r_fire
                    proj_sub = w.combat.projectiles[-1]["target_subsystem"]
                    for _ in range(25):
                        w.advance_by_seconds(0.05)
                    raider_reactor_h = float(w.runtime.registry.get(raider_id).actor.subsystems.node("reactor").health)
                    return bat_1, temp_1, det, why, proj_sub, raider_reactor_h

                bat_1, temp_1, det, why, proj_sub, raider_reactor_h = gw.run_on_loop(_verify_jammer_and_called_shot)
                self.assertLess(bat_1, bat_0 - 3_000_000.0)
                self.assertGreater(temp_1, temp_0 + 1.0)
                self.assertTrue(det)
                self.assertEqual(why, "EM_JAMMER")
                self.assertEqual(proj_sub, "reactor")
                self.assertLess(raider_reactor_h, 0.95)
            finally:
                gw.stop()

    def test_live_chrome_cdp_universe_eng_dc_ew_and_responsive_layout(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not chrome:
            self.skipTest("headless chromium not installed")

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu23_cdp.db"
            sid = "hesper_01"

            def _setup_cdp(w, _toks):
                w.runtime.dispatch({"type": "undock", "ship_id": sid, "principal_id": "acc_captain", "session": "acc_captain:init"})

            gw = _GatewayThread(db, seed=43, setup_fn=_setup_cdp)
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
                    f"{gw.url}/universe#token={cap_tok}&ship_id={sid}",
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
                    time.sleep(0.2)
                self.assertTrue(ws_url, "Chrome CDP failed to open")
                pu_url = f"{gw.url}/universe#token={cap_tok}&ship_id={sid}"
                _cdp_eval(ws_url, f"location.href = {json.dumps(pu_url)}; true;")
                time.sleep(1.5)

                # Wait for /universe to finish hydrating ship state & open Engineering/DC/EW disclosure
                res_desktop = _cdp_eval(
                    ws_url,
                    """(async () => {
                        const wait = (ms) => new Promise(r => setTimeout(r, ms));
                        for (let i = 0; i < 40; i++) {
                            if (document.getElementById('puDeckDcGrid') && document.getElementById('puDeckDcGrid').children.length >= 6) break;
                            await wait(150);
                        }
                        const det = document.getElementById('puEngDcDetails');
                        if (det) det.open = true;
                        await wait(120);
                        const overflowDesktop = document.documentElement.scrollWidth - document.documentElement.clientWidth;
                        document.getElementById('puClaimEngBtn').click();
                        await wait(250);
                        document.getElementById('puRadiatorToggleBtn').click();
                        await wait(250);
                        document.getElementById('puJuiceBtn').click();
                        await wait(250);
                        document.getElementById('puJammerToggleBtn').click();
                        await wait(250);
                        const sel = document.getElementById('puTargetSubsysSelect');
                        sel.value = 'reactor';
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                        await wait(250);
                        const sealBtn = document.querySelector('#puDeckDcGrid button[data-deck-action="hatch_seal"][data-deck-id="bridge"]');
                        if (sealBtn) sealBtn.click();
                        await wait(250);
                        return {
                            decks: document.getElementById('puDeckDcGrid').children.length,
                            overflowDesktop,
                            engPressed: document.getElementById('puClaimEngBtn').getAttribute('aria-pressed'),
                            radPressed: document.getElementById('puRadiatorToggleBtn').getAttribute('aria-pressed'),
                            jamPressed: document.getElementById('puJammerToggleBtn').getAttribute('aria-pressed'),
                            readout: document.getElementById('puEngDcReadout').textContent,
                        };
                    })()""",
                )
                self.assertEqual(res_desktop["decks"], 6)
                self.assertLessEqual(res_desktop["overflowDesktop"], 2)
                self.assertEqual(res_desktop["engPressed"], "true")
                self.assertEqual(res_desktop["radPressed"], "false")
                self.assertEqual(res_desktop["jamPressed"], "true")
                self.assertIn("RETRACTED", res_desktop["readout"])
                self.assertIn("JAM ON", res_desktop["readout"])
                self.assertIn("SUB REACTOR", res_desktop["readout"])

                # Verify authoritative Python state mutated end-to-end!
                def _read_srv(w):
                    node = w.scheduler.nodes[sid]
                    actor = w.runtime.registry.get(sid).actor
                    return (
                        bool(node.engineering.radiator_deployed),
                        int(actor.systems.juice_doses),
                        sid in w.combat.jammer_ships,
                        actor.target_subsystem,
                        bool(actor.compartments.get("bridge").hatch_sealed),
                    )

                rad_d, j_d, jam_in, tgt_s, br_seal = gw.run_on_loop(_read_srv)
                self.assertFalse(rad_d)
                self.assertEqual(j_d, 2)
                self.assertTrue(jam_in)
                self.assertEqual(tgt_s, "reactor")
                self.assertTrue(br_seal)

                # Mobile viewport (390x844) overflow check with Engineering/DC open
                res_mob = _cdp_eval(
                    ws_url,
                    """(async () => {
                        window.resizeTo(390, 844);
                        document.documentElement.style.width = '390px';
                        await new Promise(r => setTimeout(r, 150));
                        return document.documentElement.scrollWidth - document.documentElement.clientWidth;
                    })()""",
                )
                self.assertLessEqual(int(res_mob), 2)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=4.0)
                except Exception:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
