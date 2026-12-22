"""FB-01 · Expanse Hard Flip & Burn ("On My Mark") authoritative unit, PU & Chrome E2E tests (ADR-108)."""
from __future__ import annotations

import asyncio
import json
import math
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.assist import MAX_HARD_FLIP_RATE_RAD_S, MAX_RATE_RAD_S
from flight_lab.motion import dot, norm, rotate, sub
from flight_lab.server import FlightServer
from flight_lab.shipos import parse_line, parse_phrase
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.wire import VERSION_V2, VERSION_V3, invalid_command_reason


def _cmd(sim: Simulation, seq: int, kind: str, **fields):
    msg = {"v": VERSION_V2, "type": kind, "epoch": sim.epoch, "session": "p1", "seq": seq, "seen_tick": sim.tick}
    if kind in ("input", "arm"):
        msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
    msg.update(fields)
    return ("p1", msg)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        return err.code, json.loads(raw) if raw else {}


def _cdp_eval(ws_url: str, expr: str, *, await_promise: bool = True, timeout: float = 10.0):
    """Minimal zero-dep RFC-6455 CDP Runtime.evaluate client."""
    import base64
    import hashlib
    import os
    import struct
    from urllib.parse import urlparse

    u = urlparse(ws_url)
    host = u.hostname or "127.0.0.1"
    port = u.port or 80
    path = u.path + (f"?{u.query}" if u.query else "")
    sock = socket.create_connection((host, port), timeout=timeout)
    sock.settimeout(timeout)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("cdp_handshake_closed")
            buf += chunk
        buf = buf.split(b"\r\n\r\n", 1)[1]

        def send_text(obj: dict) -> None:
            raw = json.dumps(obj).encode("utf-8")
            mask = os.urandom(4)
            hdr = bytearray([0x81])
            n = len(raw)
            if n < 126:
                hdr.append(0x80 | n)
            elif n < 65536:
                hdr.append(0x80 | 126)
                hdr.extend(struct.pack("!H", n))
            else:
                hdr.append(0x80 | 127)
                hdr.extend(struct.pack("!Q", n))
            hdr.extend(mask)
            masked = bytes(b ^ mask[i % 4] for i, b in enumerate(raw))
            sock.sendall(bytes(hdr) + masked)

        def recv_exact(n: int) -> bytes:
            nonlocal buf
            while len(buf) < n:
                chunk = sock.recv(65536)
                if not chunk:
                    raise RuntimeError("cdp_socket_closed")
                buf += chunk
            out, buf = buf[:n], buf[n:]
            return out

        def recv_json() -> dict:
            while True:
                h = recv_exact(2)
                op = h[0] & 0x0F
                ln = h[1] & 0x7F
                if ln == 126:
                    ln = struct.unpack("!H", recv_exact(2))[0]
                elif ln == 127:
                    ln = struct.unpack("!Q", recv_exact(8))[0]
                if h[1] & 0x80:
                    mask = recv_exact(4)
                    payload = bytes(b ^ mask[i % 4] for i, b in enumerate(recv_exact(ln)))
                else:
                    payload = recv_exact(ln)
                if op == 1:
                    return json.loads(payload.decode("utf-8"))
                if op == 8:
                    raise RuntimeError("cdp_closed")

        send_text({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {"expression": expr, "awaitPromise": await_promise, "returnByValue": True},
        })
        while True:
            msg = recv_json()
            if msg.get("id") == 1:
                if "exceptionDetails" in msg.get("result", {}):
                    raise AssertionError(f"JS exception: {msg['result']['exceptionDetails']}")
                return msg.get("result", {}).get("result", {}).get("value")
    finally:
        sock.close()


class HardFlipAndBurnStandaloneTests(unittest.TestCase):
    def _boot_expanse_ship(self, *, vx: float = 120.0, main_fuel: float | None = None) -> Simulation:
        sim = Simulation("expanse_transit_01", solo_mode=True, seed=0)
        sh = sim.primary_ship
        sh.motion.velocity = (vx, 0.0, 0.0)
        sh.motion.q = (1.0, 0.0, 0.0, 0.0)
        sh.motion.omega_body = (0.0, 0.0, 0.0)
        if main_fuel is not None:
            sh.systems.main_fuel_kg = main_fuel
        sim.step([_cmd(sim, 1, "claim", seat="helm")])
        sim.step([_cmd(sim, 2, "input")])
        sim.step([_cmd(sim, 3, "arm")])
        return sim

    def test_hard_flip_burn_faster_than_kill_velocity_with_zero_off_axis_thrust_and_auto_juice(self) -> None:
        # Compare HARD_FLIP_BURN against KILL_VELOCITY from identical 120 m/s nose-forward state.
        sim_hard = self._boot_expanse_ship(vx=120.0)
        sim_kill = self._boot_expanse_ship(vx=120.0)
        sh_h = sim_hard.primary_ship
        sh_k = sim_kill.primary_ship
        # Ensure high-G trigger (> 0.85 * max_safe_g) so auto-juice fires cleanly with finite dose debit.
        sh_h.systems.max_safe_g = 1.2
        sh_k.systems.max_safe_g = 1.2
        doses_before = sh_h.systems.juice_doses
        f0_h, r0_h = sh_h.systems.main_fuel_kg, sh_h.systems.rcs_fuel_kg

        sim_hard.step([_cmd(sim_hard, 4, "assist", mode="HARD_FLIP_BURN", target_id=None)])
        sim_kill.step([_cmd(sim_kill, 4, "assist", mode="KILL_VELOCITY", target_id=None)])

        hard_phases: list[str] = []
        peak_omega_h = 0.0
        peak_omega_k = 0.0
        off_axis_thrust_seen = False
        hard_hold_tick = None
        kill_hold_tick = None
        first_burn_h = None
        first_burn_k = None

        for _ in range(3600):
            if hard_hold_tick is None:
                sim_hard.step()
                ph = sh_h.assist.phase
                if not hard_phases or hard_phases[-1] != ph:
                    hard_phases.append(ph)
                peak_omega_h = max(peak_omega_h, norm(sh_h.motion.omega_body))
                if ph == "HARD_FLIP" and sh_h.delivered > 1e-6:
                    off_axis_thrust_seen = True
                if ph == "HARD_BURN" and first_burn_h is None:
                    first_burn_h = sim_hard.tick
                if ph == "HOLD":
                    hard_hold_tick = sim_hard.tick
            if kill_hold_tick is None:
                sim_kill.step()
                peak_omega_k = max(peak_omega_k, norm(sh_k.motion.omega_body))
                if sh_k.assist.phase == "BRAKE" and sh_k.delivered > 0.05 and first_burn_k is None:
                    first_burn_k = sim_kill.tick
                if sh_k.assist.phase == "HOLD":
                    kill_hold_tick = sim_kill.tick
            if hard_hold_tick is not None and kill_hold_tick is not None:
                break

        self.assertFalse(off_axis_thrust_seen, "Main drive must stay at 0% while slewing off-axis in HARD_FLIP")
        self.assertIsNotNone(hard_hold_tick, f"HARD_FLIP_BURN failed to reach HOLD (phases={hard_phases})")
        self.assertIsNotNone(kill_hold_tick, "KILL_VELOCITY failed to reach HOLD")
        self.assertIn("HARD_FLIP", hard_phases)
        self.assertIn("HARD_BURN", hard_phases)
        self.assertIn("HOLD", hard_phases)
        self.assertGreater(peak_omega_h, MAX_RATE_RAD_S * 1.4, f"Expected higher combat flip omega, got {peak_omega_h:.3f}")
        self.assertLessEqual(peak_omega_h, MAX_HARD_FLIP_RATE_RAD_S + 0.05)
        self.assertGreater(peak_omega_h, peak_omega_k * 1.4)
        self.assertLess(first_burn_h, first_burn_k, f"HARD_FLIP_BURN should ignite sooner ({first_burn_h} vs {first_burn_k})")
        self.assertLess(hard_hold_tick, kill_hold_tick, f"HARD_FLIP_BURN should stop sooner ({hard_hold_tick} vs {kill_hold_tick})")
        self.assertLessEqual(norm(sh_h.motion.velocity), 0.10)
        # Real propellant debit and real finite G-Juice debit (no cheats).
        self.assertGreater(f0_h - sh_h.systems.main_fuel_kg, 0.1)
        self.assertGreater(r0_h - sh_h.systems.rcs_fuel_kg, 0.01)
        self.assertEqual(sh_h.systems.juice_doses, doses_before - 1)
        # Zero countdown overhead in stock/non-countdown snapshots.
        self.assertNotIn("hard_flip_countdown_s", sim_hard.snapshot())

    def test_auto_juice_respects_stim_load_guard_no_overdose(self) -> None:
        sim = self._boot_expanse_ship(vx=-80.0)  # already nose-retrograde so HARD_BURN begins on tick 1
        sh = sim.primary_ship
        sh.systems.max_safe_g = 1.0
        sh.systems.stim_load = 0.85  # near overdose -> must NOT auto-inject
        doses0 = sh.systems.juice_doses
        sim.step([_cmd(sim, 4, "assist", mode="HARD_FLIP_BURN", target_id=None)])
        for _ in range(30):
            sim.step()
            if sh.assist.phase == "HARD_BURN":
                break
        self.assertEqual(sh.assist.phase, "HARD_BURN")
        self.assertEqual(sh.systems.juice_doses, doses0, "Auto-juice must not overdose crew when stim_load >= 0.72")

    def test_brace_countdown_early_mark_checkpoint_and_takeover(self) -> None:
        sim = self._boot_expanse_ship(vx=90.0)
        sh = sim.primary_ship
        sim.step([_cmd(sim, 4, "assist", mode="HARD_FLIP_BURN", target_id=None, countdown_s=3.0)])
        self.assertEqual(sh.assist.mode, "HARD_FLIP_BURN")
        self.assertEqual(sh.assist.phase, "BRACE")
        snap0 = sim.snapshot()
        self.assertIn("hard_flip_countdown_s", snap0)
        self.assertGreater(snap0["hard_flip_countdown_s"], 2.5)
        # Step 60 ticks (1s): stays in BRACE with 0% main throttle.
        for _ in range(60):
            sim.step()
            self.assertEqual(sh.assist.phase, "BRACE")
            self.assertEqual(sh.delivered, 0.0)
        snap1 = sim.snapshot()
        self.assertAlmostEqual(snap1["hard_flip_countdown_s"], 2.0, delta=0.1)

        # Continuous checkpoint round-trip preserves BRACE countdown.
        cp = sim.export_checkpoint(continuous=True)
        sim2 = Simulation.from_checkpoint(cp, solo_mode=True, resume_armed=True)
        self.assertEqual(sim2.primary_ship.assist.mode, "HARD_FLIP_BURN")
        self.assertEqual(sim2.primary_ship.assist.phase, "BRACE")
        self.assertEqual(sim2.primary_ship.assist.countdown_ticks, sh.assist.countdown_ticks)

        # Re-engaging HARD_FLIP_BURN with countdown_s=0 during BRACE snaps immediately ("On My Mark!").
        sim.step([_cmd(sim, 5, "assist", mode="HARD_FLIP_BURN", target_id=None)])
        self.assertEqual(sh.assist.phase, "HARD_FLIP")
        self.assertEqual(sh.assist.countdown_ticks, 0)
        self.assertNotIn("hard_flip_countdown_s", sim.snapshot())
        for _ in range(15):
            sim.step()
        self.assertGreater(norm(sh.motion.omega_body), 0.1)

        # Non-zero manual stick/RCS input immediately aborts HARD_FLIP_BURN.
        sim.step([_cmd(sim, 6, "input", throttle=0.0, translation=[0.5, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        self.assertEqual(sh.assist.mode, "MANUAL")
        self.assertEqual(sh.assist.fault_reason, "manual_takeover")

        # Hard cut (Space) also aborts cleanly.
        sim.step([_cmd(sim, 7, "assist", mode="HARD_FLIP_BURN", target_id=None, countdown_s=2.0)])
        self.assertEqual(sh.assist.phase, "BRACE")
        sim.step([_cmd(sim, 8, "cut")])
        self.assertEqual(sh.assist.mode, "MANUAL")
        self.assertFalse(sh.pilot.armed)

    def test_standstill_180_flip_without_double_flip_and_fault_reasons(self) -> None:
        sim = self._boot_expanse_ship(vx=0.0)
        sh = sim.primary_ship
        fwd0 = rotate(sh.motion.q, (1.0, 0.0, 0.0))
        f0 = sh.systems.main_fuel_kg
        sim.step([_cmd(sim, 4, "assist", mode="HARD_FLIP_BURN", target_id=None)])
        for _ in range(900):
            sim.step()
            if sh.assist.phase == "HOLD":
                break
        self.assertEqual(sh.assist.phase, "HOLD")
        fwd1 = rotate(sh.motion.q, (1.0, 0.0, 0.0))
        self.assertLess(dot(fwd0, fwd1), -0.95, f"Expected 180-deg turnaround, dot={dot(fwd0, fwd1):.3f}")
        self.assertAlmostEqual(sh.systems.main_fuel_kg, f0, places=6, msg="Standstill flip must use 0 main fuel")

        # Out-of-fuel ship at speed faults explicitly with insufficient_fuel.
        sim_dry = self._boot_expanse_ship(vx=60.0, main_fuel=0.0)
        sim_dry.step([_cmd(sim_dry, 4, "assist", mode="HARD_FLIP_BURN", target_id=None)])
        sim_dry.step()
        self.assertEqual(sim_dry.primary_ship.assist.phase, "FAULTED")
        self.assertEqual(sim_dry.primary_ship.assist.fault_reason, "insufficient_fuel")

    def test_wire_validation_and_shipos_cli_nl_parsing(self) -> None:
        base = {"v": VERSION_V3, "type": "assist", "epoch": "e1", "session": "s1", "seq": 1, "seen_tick": 0, "mode": "HARD_FLIP_BURN", "target_id": None}
        self.assertIsNone(invalid_command_reason(base, version=VERSION_V3))
        self.assertIsNone(invalid_command_reason({**base, "countdown_s": 3.0}, version=VERSION_V3))
        self.assertEqual(invalid_command_reason({**base, "countdown_s": -1.0}, version=VERSION_V3), "invalid_countdown")
        self.assertEqual(invalid_command_reason({**base, "countdown_s": 35.0}, version=VERSION_V3), "invalid_countdown")
        self.assertEqual(invalid_command_reason({**base, "countdown_s": True}, version=VERSION_V3), "invalid_countdown")

        self.assertEqual(parse_line("flipburn"), ("assist", {"mode": "HARD_FLIP_BURN", "target_id": None}, "helm"))
        self.assertEqual(parse_line("hardflip mark"), ("assist", {"mode": "HARD_FLIP_BURN", "target_id": None}, "helm"))
        self.assertEqual(parse_line("flipburn 3"), ("assist", {"mode": "HARD_FLIP_BURN", "target_id": None, "countdown_s": 3.0}, "helm"))
        with self.assertRaises(ValueError):
            parse_line("flipburn 99")

        acts_now = parse_phrase("hard flip and burn")
        self.assertEqual(acts_now[0]["params"]["mode"], "HARD_FLIP_BURN")
        self.assertNotIn("countdown_s", acts_now[0]["params"])
        acts_cd = parse_phrase("brace for flip in 4 seconds")
        self.assertEqual(acts_cd[0]["params"]["mode"], "HARD_FLIP_BURN")
        self.assertEqual(acts_cd[0]["params"]["countdown_s"], 4.0)

        # End-to-end ShipOS command inside Simulation.
        sim = self._boot_expanse_ship(vx=45.0)
        sim.step([_cmd(sim, 4, "shipos", line="flipburn 2")])
        self.assertEqual(sim.primary_ship.assist.mode, "HARD_FLIP_BURN")
        self.assertEqual(sim.primary_ship.assist.phase, "BRACE")
        sim.step([_cmd(sim, 5, "shipos", line="flipburn mark")])
        self.assertEqual(sim.primary_ship.assist.phase, "HARD_FLIP")


class HardFlipAndBurnPersistentUniverseTests(unittest.TestCase):
    def test_pu_hard_flip_burn_countdown_mark_crew_cap_and_faster_than_kill_vel(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fb01_pu_") as td:
            db1 = Path(td) / "pu_hard.db"
            db2 = Path(td) / "pu_kill.db"
            w_h, tok_h = create_ceres_universe(db1, seed=7, starter_drive="epstein_torch")
            w_k, tok_k = create_ceres_universe(db2, seed=7, starter_drive="epstein_torch")
            cap_id = tok_h["accounts"]["captain"]["account_id"]
            sess_id = f"{cap_id}:s1"
            try:
                for w in (w_h, w_k):
                    w.runtime.dispatch({"ship_id": "hesper_01", "type": "claim", "seat": "helm", "principal_id": cap_id, "session": sess_id})
                    w.runtime.dispatch({"ship_id": "hesper_01", "type": "undock", "principal_id": cap_id, "session": sess_id})
                    # Put ship nose-prograde at +40 m/s relative to Ceres Low Depot so both must execute a 180° flip + brake.
                    node = w.scheduler.nodes["hesper_01"]
                    st_sv = w.catalogue.station_state_bci("ceres_low_depot", int(node.epoch_ns))
                    node.position_m = (st_sv.position_m[0] + 600.0, st_sv.position_m[1], st_sv.position_m[2])
                    node.velocity_mps = (st_sv.velocity_mps[0] + 40.0, st_sv.velocity_mps[1], st_sv.velocity_mps[2])
                    node.q_wxyz = (1.0, 0.0, 0.0, 0.0)
                    rec = w.runtime.registry.get("hesper_01")
                    rec.actor.motion.q = (1.0, 0.0, 0.0, 0.0)
                    rec.actor.motion.position = node.position_m
                    rec.actor.motion.velocity = node.velocity_mps

                # Validate invalid countdown rejected cleanly
                bad = w_h.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "assist", "mode": "HARD_FLIP_BURN",
                    "countdown_s": 45.0, "principal_id": cap_id, "session": sess_id,
                })
                self.assertEqual(bad["status"], "denied")
                self.assertEqual(bad["reason"], "invalid_countdown")

                # Engage 2s BRACE countdown first, verify bridge_view exposes countdown_s and throttle stays 0.
                ok_cd = w_h.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "assist", "mode": "HARD_FLIP_BURN",
                    "countdown_s": 2.0, "principal_id": cap_id, "session": sess_id,
                })
                self.assertEqual(ok_cd["status"], "accepted")
                for _ in range(30):
                    w_h.advance_by_seconds(1.0 / 60.0)
                rec_h = w_h.runtime.registry.get("hesper_01")
                self.assertEqual(rec_h.actor.assist.phase, "BRACE")
                self.assertEqual(rec_h.actor.delivered, 0.0)
                ser_cd = w_h.runtime.snapshot_for(cap_id, "hesper_01")
                self.assertIn("hard_flip_countdown_s", ser_cd)
                self.assertGreater(ser_cd["hard_flip_countdown_s"], 1.0)

                # Trigger early "MARK!" snap.
                ok_mk = w_h.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "assist", "mode": "HARD_FLIP_BURN",
                    "principal_id": cap_id, "session": sess_id,
                })
                self.assertEqual(ok_mk["status"], "accepted")
                ser_mk = w_h.runtime.snapshot_for(cap_id, "hesper_01")
                self.assertNotIn("hard_flip_countdown_s", ser_mk)

                ok_k = w_k.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "assist", "mode": "KILL_VELOCITY",
                    "principal_id": cap_id, "session": sess_id,
                })
                self.assertEqual(ok_k["status"], "accepted")

                t_h = t_k = None
                burn_h = burn_k = None
                max_g_h = 0.0
                off_axis_h = False
                for step in range(1, 3000):
                    if t_h is None:
                        w_h.advance_by_seconds(1.0 / 60.0)
                        a_h = w_h.runtime.registry.get("hesper_01").actor
                        n_h = w_h.scheduler.nodes["hesper_01"]
                        if a_h.assist.phase == "HARD_FLIP" and a_h.delivered > 1e-6:
                            off_axis_h = True
                        if a_h.assist.phase == "HARD_BURN":
                            if burn_h is None:
                                burn_h = step
                            cur_g = n_h.last_delivered_thrust_n / (max(1.0, n_h.engineering.total_mass_kg) * 9.80665)
                            max_g_h = max(max_g_h, cur_g)
                        if a_h.assist.phase == "HOLD":
                            t_h = step
                    if t_k is None:
                        w_k.advance_by_seconds(1.0 / 60.0)
                        a_k = w_k.runtime.registry.get("hesper_01").actor
                        if a_k.assist.phase == "MAIN_BRAKE" and burn_k is None:
                            burn_k = step
                        if a_k.assist.phase == "HOLD":
                            t_k = step
                    if t_h is not None and t_k is not None:
                        break

                self.assertFalse(off_axis_h, "PU HARD_FLIP must hold 0% main throttle while off-axis")
                self.assertIsNotNone(t_h, "PU HARD_FLIP_BURN failed to reach HOLD")
                self.assertIsNotNone(t_k, "PU KILL_VELOCITY failed to reach HOLD")
                self.assertLess(burn_h, burn_k, f"PU HARD_FLIP_BURN should ignite sooner ({burn_h} vs {burn_k})")
                self.assertLess(t_h, t_k, f"PU HARD_FLIP_BURN should stop sooner ({t_h} vs {t_k})")
                # Strict ADR-097 COMFORT crew-G envelope cap (<= 1.0 G + tiny numerical margin).
                self.assertLessEqual(max_g_h, 1.05, f"PU COMFORT crew-G cap exceeded: {max_g_h:.3f} G")
            finally:
                w_h.close()
                w_k.close()


class HardFlipAndBurnChromeE2ETests(unittest.TestCase):
    def test_web_helm_and_universe_hard_flip_buttons_in_chrome_cdp(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not installed")

        sim_port = _find_free_port()
        web_port = _find_free_port()
        pu_port = _find_free_port()
        cdp_port = _find_free_port()

        # 1) Standalone FlightServer + ShipApiGateway
        sim = Simulation("expanse_transit_01", solo_mode=True, seed=0)
        sim.primary_ship.motion.velocity = (80.0, 0.0, 0.0)
        srv = FlightServer(sim, port=sim_port, bind_host="127.0.0.1", wire_version=VERSION_V3)
        srv_thread = threading.Thread(target=srv.run, daemon=True)
        srv_thread.start()

        gw = ShipApiGateway("127.0.0.1", sim_port, web_bind="127.0.0.1", web_port=web_port)
        gw_loop = asyncio.new_event_loop()
        gw_ready = threading.Event()

        def _run_gw():
            asyncio.set_event_loop(gw_loop)
            gw_loop.run_until_complete(gw.start())
            gw_ready.set()
            gw_loop.run_forever()

        gw_thread = threading.Thread(target=_run_gw, daemon=True)
        gw_thread.start()
        self.assertTrue(gw_ready.wait(5.0))

        # 2) Persistent Universe PersistentApiGateway (create SQLite world on pu_loop thread!)
        td_ctx = tempfile.TemporaryDirectory(prefix="fb01_chrome_")
        td = Path(td_ctx.name)
        pu_loop = asyncio.new_event_loop()
        pu_ready = threading.Event()
        pu_box: dict[str, object] = {}
        pu_stop = threading.Event()

        def _run_pu():
            asyncio.set_event_loop(pu_loop)
            w, toks = create_ceres_universe(td / "pu.db", seed=11)
            gw_p = PersistentApiGateway(
                w.runtime, w.store, w.auth, w.catalogue,
                bind_host="127.0.0.1", port=pu_port,
                service_handler=w, autonomy_handler=w.autonomy,
            )
            pu_box["world"] = w
            pu_box["tokens"] = toks
            pu_box["gw"] = gw_p

            async def _pump_pu():
                while not pu_stop.is_set():
                    w.advance_by_seconds(1.0 / 60.0)
                    await asyncio.sleep(0.03)

            pu_loop.run_until_complete(gw_p.start())
            pu_box["pump_task"] = pu_loop.create_task(_pump_pu())
            pu_ready.set()
            pu_loop.run_forever()
            try:
                pt = pu_box.get("pump_task")
                if pt is not None:
                    pt.cancel()
                pu_loop.run_until_complete(gw_p.close())
            except Exception:
                pass
            w.close()
            pu_loop.close()

        pu_thread = threading.Thread(target=_run_pu, daemon=True)
        pu_thread.start()
        self.assertTrue(pu_ready.wait(5.0))
        pu_tokens = pu_box["tokens"]

        chrome_proc = subprocess.Popen(
            [
                chrome_bin,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                f"--remote-debugging-port={cdp_port}",
                "--window-size=1440,960",
                f"--user-data-dir={td / 'chrome_prof'}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            # Wait for CDP target
            ws_url = None
            for _ in range(60):
                try:
                    code, targets = _http_json(f"http://127.0.0.1:{cdp_port}/json")
                    if code == 200 and targets:
                        ws_url = targets[0]["webSocketDebuggerUrl"]
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            self.assertIsNotNone(ws_url, "Chrome CDP failed to start")

            # Obtain valid Helm capability token for Standalone /helm
            tok = gw.registry.admin_token
            st_c, pair = _http_json(
                f"http://127.0.0.1:{web_port}/api/v1/pair/create",
                method="POST",
                body={"ships": ["*"], "scopes": ["observer", "seat:helm", "seat:cut"], "label": "fb01_test"},
                headers={"Authorization": f"Bearer {tok}"},
            )
            self.assertEqual(st_c, 200, pair)
            st_c2, exch = _http_json(
                f"http://127.0.0.1:{web_port}/api/v1/pair/claim",
                method="POST",
                body={"pin": pair["pin"]},
            )
            self.assertEqual(st_c2, 200, exch)
            helm_tok = exch["token"]

            # Navigate Chrome to /helm and test Arm flip (3s) -> Execute Mark!
            helm_url = f"http://127.0.0.1:{web_port}/helm?token={helm_tok}"
            res_helm = _cdp_eval(
                ws_url,
                f"""(async () => {{
                    window.__fbErrors = [];
                    window.addEventListener('error', (e) => window.__fbErrors.push(String(e.message || e)));
                    window.addEventListener('unhandledrejection', (e) => window.__fbErrors.push(String(e.reason || e)));
                    location.href = {json.dumps(helm_url)};
                    return true;
                }})()""",
            )
            self.assertTrue(res_helm)
            time.sleep(1.2)
            # Re-fetch WS URL after navigation (same target)
            out_helm = _cdp_eval(
                ws_url,
                f"""(async () => {{
                    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
                    let errs = [];
                    window.addEventListener('error', (e) => errs.push(String(e.message || e)));
                    for (let i = 0; i < 40; i++) {{
                        if (document.getElementById('helmHardFlipBtn') && document.body.innerText.includes('HELM:')) break;
                        await sleep(100);
                    }}
                    const hardBtn = document.getElementById('helmHardFlipBtn');
                    const armBtn = document.getElementById('helmArmFlipBtn');
                    if (!hardBtn || !armBtn) return {{ ok: false, reason: 'missing_buttons' }};
                    const claimBtn = [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === 'CLAIM HELM');
                    const armNeutralBtn = [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === 'ARM NEUTRAL');
                    claimBtn?.click();
                    await sleep(250);
                    // Send neutral input packet to satisfy Sprint 1 neutral-before-arm invariant on same capability token
                    await fetch('/api/v1/ships/lab_ship/actions', {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + {json.dumps(helm_tok)} }},
                        body: JSON.stringify({{ type: 'input', throttle: 0.0, translation: [0, 0, 0], rate: [0, 0, 0] }}),
                    }});
                    await sleep(150);
                    armNeutralBtn?.click();
                    for (let i = 0; i < 20; i++) {{
                        await sleep(100);
                        if (document.body.innerText.includes('ARMED')) break;
                    }}
                    // Click Arm flip (3s) -> should enter BRACE and flip button text to Execute Mark!
                    armBtn.click();
                    let sawBraceBtn = false;
                    let sawBraceKpi = false;
                    for (let i = 0; i < 25; i++) {{
                        await sleep(100);
                        if (hardBtn.textContent.includes('Execute Mark')) sawBraceBtn = true;
                        if (document.body.innerText.includes('Hard flip · Brace')) sawBraceKpi = true;
                        if (sawBraceBtn && sawBraceKpi) break;
                    }}
                    // Click Execute Mark! -> should immediately exit BRACE
                    hardBtn.click();
                    let exitedBrace = false;
                    for (let i = 0; i < 25; i++) {{
                        await sleep(100);
                        if (!hardBtn.textContent.includes('Execute Mark')) {{
                            exitedBrace = true;
                            break;
                        }}
                    }}
                    return {{ ok: true, sawBraceBtn, sawBraceKpi, exitedBrace, armedTxt: document.body.innerText.includes('ARMED'), errs }};
                }})()""",
            )
            self.assertTrue(out_helm.get("ok"), out_helm)
            self.assertTrue(out_helm.get("sawBraceBtn"), out_helm)
            self.assertTrue(out_helm.get("sawBraceKpi"), out_helm)
            self.assertTrue(out_helm.get("exitedBrace"), out_helm)
            self.assertEqual(out_helm.get("errs"), [])

            # Navigate Chrome to PU /universe and verify #puAssistHardFlipBtn & #puAssistHardFlipArmBtn
            pu_tok = pu_tokens["accounts"]["captain"]["token"]
            pu_url = f"http://127.0.0.1:{pu_port}/universe#token={pu_tok}"
            _cdp_eval(ws_url, f"location.href = {json.dumps(pu_url)}; true;")
            time.sleep(1.5)
            out_pu = _cdp_eval(
                ws_url,
                """(async () => {
                    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
                    let errs = [];
                    window.addEventListener('error', (e) => errs.push(String(e.message || e)));
                    for (let i = 0; i < 40; i++) {
                        const sel = document.getElementById('puShipSelect');
                        if (document.getElementById('puAssistHardFlipBtn') && sel && sel.options && sel.options.length > 0) break;
                        await sleep(100);
                    }
                    const hardBtn = document.getElementById('puAssistHardFlipBtn');
                    const armBtn = document.getElementById('puAssistHardFlipArmBtn');
                    if (!hardBtn || !armBtn) return { ok: false, reason: 'missing_pu_buttons' };
                    document.getElementById('puClaimHelmBtn')?.click();
                    await sleep(350);
                    document.getElementById('puUndockBtn')?.click();
                    await sleep(450);
                    armBtn.click();
                    let sawPuBrace = false;
                    let sawMarkBtn = false;
                    for (let i = 0; i < 30; i++) {
                        await sleep(120);
                        const pillTxt = document.getElementById('puAssistPill')?.textContent || '';
                        if (pillTxt.includes('BRACE')) sawPuBrace = true;
                        if (hardBtn.textContent.includes('MARK NOW')) sawMarkBtn = true;
                        if (sawPuBrace && sawMarkBtn) break;
                    }
                    hardBtn.click();
                    let markExitedBrace = false;
                    for (let i = 0; i < 25; i++) {
                        await sleep(120);
                        const pillTxt = document.getElementById('puAssistPill')?.textContent || '';
                        if (!pillTxt.includes('BRACE')) {
                            markExitedBrace = true;
                            break;
                        }
                    }
                    return { ok: true, sawPuBrace, sawMarkBtn, markExitedBrace, pill: document.getElementById('puAssistPill')?.textContent, errs };
                })()""",
            )
            self.assertTrue(out_pu.get("ok"), out_pu)
            self.assertTrue(out_pu.get("sawPuBrace"), out_pu)
            self.assertTrue(out_pu.get("sawMarkBtn"), out_pu)
            self.assertTrue(out_pu.get("markExitedBrace"), out_pu)
            self.assertEqual(out_pu.get("errs"), [])
        finally:
            chrome_proc.terminate()
            try:
                chrome_proc.wait(timeout=3.0)
            except Exception:
                chrome_proc.kill()
            pu_stop.set()
            srv.stop()
            try:
                asyncio.run_coroutine_threadsafe(gw.close(), gw_loop).result(timeout=3.0)
            except Exception:
                pass
            try:
                gw_loop.call_soon_threadsafe(gw_loop.stop)
                gw_thread.join(timeout=2.0)
                gw_loop.close()
            except Exception:
                pass
            try:
                pu_loop.call_soon_threadsafe(pu_loop.stop)
                pu_thread.join(timeout=3.0)
            except Exception:
                pass
            td_ctx.cleanup()


if __name__ == "__main__":
    unittest.main()
