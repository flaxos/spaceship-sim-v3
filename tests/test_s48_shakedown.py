"""Sprint 48 (ADR-052): Mission 0 — Ship Shakedown (shakedown_00) & Progressive HUD Tests."""

import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

from flight_lab.motion import norm, sub
from flight_lab.replay import replay as replay_trace
from flight_lab.scenarios import load_scenario
from flight_lab.scenarios.schema import validate_manifest
from flight_lab.server import FlightServer
from flight_lab.shakedown import SHAKEDOWN_GATES
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V2, VERSION_V3, apply_v3_frame, send_frame


def _msg(sim: Simulation, session: str, seq: int, kind: str, **extra) -> tuple[str, dict]:
    body = {
        "v": VERSION_V2,
        "type": kind,
        "epoch": sim.epoch,
        "session": session,
        "seq": seq,
        "seen_tick": sim.tick,
    }
    body.update(extra)
    return (session, body)


class ShakedownMission0Tests(unittest.TestCase):
    def test_manifest_loads_and_schema_rejects_broken_shakedown(self) -> None:
        m = load_scenario("shakedown_00")
        self.assertEqual(m["scenario_id"], "shakedown_00")
        self.assertEqual(m["objective"]["type"], "ship_shakedown")
        self.assertEqual(len(SHAKEDOWN_GATES), 12)

        bad = json.loads(json.dumps(m))
        bad["objective"]["berth_id"] = "missing_collar"
        with self.assertRaises(ValueError):
            validate_manifest(bad)

        bad2 = json.loads(json.dumps(m))
        del bad2["berth"]
        with self.assertRaises(ValueError):
            validate_manifest(bad2)

    def test_zero_overhead_on_non_shakedown_scenarios(self) -> None:
        for sid in ("tutorial_01", "sector_sandbox_v2"):
            sim = Simulation(sid, seed=330, solo_mode=True)
            sim.step(())
            snap = sim.snapshot()
            self.assertNotIn("shakedown", snap)
            self.assertLessEqual(len(send_frame(snap)), 15000)

    def test_full_12_gate_deterministic_playthrough_with_overshoot_and_fault_recovery(self) -> None:
        sim = Simulation("shakedown_00", seed=48, epoch="shk48", solo_mode=True)
        sess = "cadet1"
        seq = 0

        def send(kind: str, **extra):
            nonlocal seq
            seq += 1
            return sim.step((_msg(sim, sess, seq, kind, **extra),))

        def hold(ticks: int, *, throttle=0.0, translation=None, rate=None, stop_if=None) -> None:
            tr = list(translation) if translation is not None else [0.0, 0.0, 0.0]
            rt = list(rate) if rate is not None else [0.0, 0.0, 0.0]
            for i in range(ticks):
                if i % 8 == 0:
                    send("input", throttle=float(throttle), translation=tr, rate=rt)
                else:
                    sim.step(())
                if stop_if is not None and stop_if():
                    break

        def rearm_if_needed() -> None:
            if not sim.primary_ship.pilot.armed:
                send("input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
                send("arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])

        def gate_id() -> str:
            return sim.shakedown.active_gate["id"]

        # Start at M0.1, HUD Tier 0
        self.assertEqual(gate_id(), "M0.1")
        self.assertEqual(sim.shakedown.hud_tier(), 0)
        self.assertLessEqual(len(send_frame(sim.snapshot())), 15000)

        # M0.1 — Startup & Readiness (claim -> neutral -> arm)
        send("claim", seat="helm")
        send("input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
        send("arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
        self.assertEqual(sim.shakedown.statuses["M0.1"], "CERTIFIED")
        self.assertEqual(gate_id(), "M0.2")
        self.assertEqual(sim.shakedown.hud_tier(), 1)

        # M0.2 — Instrumentation & Optics Calibration (explicit ack_cal)
        send("shakedown", action="ack_cal")
        self.assertEqual(sim.shakedown.statuses["M0.2"], "CERTIFIED")
        self.assertEqual(gate_id(), "M0.3")
        self.assertEqual(sim.shakedown.hud_tier(), 1)

        # M0.3 — Orientation (rotate >= 20 deg, SAS OFF >= 1.5s, SAS ON damp >= 1.0s)
        send("sas", enabled=False)
        hold(110, rate=[0.0, 0.0, 0.55])
        send("sas", enabled=True)
        hold(360, rate=[0.0, 0.0, 0.0], stop_if=lambda: gate_id() != "M0.3")
        self.assertEqual(sim.shakedown.statuses["M0.3"], "CERTIFIED")
        self.assertEqual(gate_id(), "M0.4")
        self.assertEqual(sim.shakedown.hud_tier(), 2)

        # M0.4 — RCS Translation & Station-Keeping (shift >= 8m with zero main drive, damp <= 0.35 m/s)
        hold(900, translation=[0.0, 1.0, 0.0], stop_if=lambda: sim.shakedown._rcs_shifted)
        self.assertTrue(sim.shakedown._rcs_shifted, f"Expected pure RCS displacement >= 8m; detail={sim.shakedown.progress_detail}")
        send("assist", mode="KILL_VELOCITY", target_id=None)
        for _ in range(900):
            sim.step(())
            if gate_id() != "M0.4":
                break
        self.assertEqual(sim.shakedown.statuses["M0.4"], "CERTIFIED", msg=f"M0.4 detail={sim.shakedown.progress_detail}")
        self.assertEqual(gate_id(), "M0.5")
        self.assertEqual(sim.shakedown.hud_tier(), 3)

        # M0.5 — Main Drive, Acceleration & Coast (accelerate >= 28 m/s toward nav_buoy_alpha, cut & coast >= 4s)
        send("assist", mode="ALIGN_TARGET", target_id="nav_buoy_alpha")
        for _ in range(160):
            sim.step(())
        rearm_if_needed()
        hold(600, throttle=1.0, stop_if=lambda: norm(sim.primary_ship.motion.velocity) >= 34.0)
        hold(320, throttle=0.0, stop_if=lambda: gate_id() != "M0.5")
        self.assertEqual(sim.shakedown.statuses["M0.5"], "CERTIFIED")
        self.assertEqual(gate_id(), "M0.6")

        # M0.6 — Heading vs Velocity Decoupling (yaw >= 35 deg off prograde while coasting >= 2.5s)
        # First verify reactive OFF_AXIS_BURN coaching if player burns sideways
        hold(110, rate=[0.0, 0.0, 0.8])
        hold(16, throttle=0.35)
        self.assertIsNotNone(sim.shakedown.coaching)
        self.assertEqual(sim.shakedown.coaching["code"], "OFF_AXIS_BURN")
        hold(260, throttle=0.0, stop_if=lambda: gate_id() != "M0.6")
        self.assertEqual(sim.shakedown.statuses["M0.6"], "CERTIFIED")
        self.assertEqual(gate_id(), "M0.7")

        # M0.7 — Flip-and-Burn Braking + Deliberate Overshoot Recovery verification
        buoy = sim._find_contact("nav_buoy_alpha")
        send("assist", mode="ALIGN_TARGET", target_id="nav_buoy_alpha")
        for _ in range(140):
            sim.step(())
        rearm_if_needed()
        saw_overshoot = False
        for i in range(4200):
            dist_b = norm(sub(sim.primary_ship.motion.position, tuple(buoy["position_m"])))
            thr = 1.0 if dist_b > 550.0 and norm(sim.primary_ship.motion.velocity) < 50.0 else 0.0
            if i % 8 == 0:
                send("input", throttle=thr, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
            else:
                sim.step(())
            if sim.shakedown.sub_state == "OVERSHOOT_RECOVERY":
                saw_overshoot = True
                break
        self.assertTrue(saw_overshoot, f"Expected deliberate overshoot past nav_buoy_alpha; detail={sim.shakedown.progress_detail}")

        # Flip retrograde, sustain retro burn >= 1.5s, and stop within 150m of nav_buoy_alpha
        send("assist", mode="FLIP_RETROGRADE", target_id=None)
        for _ in range(600):
            sim.step(())
            if sim.primary_ship.assist.phase == "LOCKED":
                break
        rearm_if_needed()
        hold(360, throttle=1.0, stop_if=lambda: sim.shakedown._retro_burn_ticks >= 100 or norm(sim.primary_ship.motion.velocity) < 5.0)
        send("assist", mode="GOTO_TARGET", target_id="nav_buoy_alpha")
        for _ in range(6000):
            sim.step(())
            if gate_id() != "M0.7":
                break
        self.assertEqual(sim.shakedown.statuses["M0.7"], "CERTIFIED", msg=f"M0.7 detail={sim.shakedown.progress_detail}")
        self.assertEqual(gate_id(), "M0.8")
        self.assertEqual(sim.shakedown.hud_tier(), 4)

        # M0.8 — Navigation, Target Lock & Moving Intercept (buoy_beta)
        send("assist", mode="GOTO_TARGET", target_id="buoy_beta")
        for _ in range(9000):
            sim.step(())
            if gate_id() != "M0.8":
                break
        self.assertEqual(sim.shakedown.statuses["M0.8"], "CERTIFIED", msg=f"M0.8 detail={sim.shakedown.progress_detail}")
        self.assertEqual(gate_id(), "M0.9")

        # M0.9 — Power Distribution & Thermal Management (heat >= 365 K, cool <= 345 K w/ radiators)
        send("claim", seat="engineering")
        rearm_if_needed()
        send("assist", mode="ALIGN_TARGET", target_id="drydock_collar_02")
        for _ in range(180):
            sim.step(())
        rearm_if_needed()
        hold(900, throttle=1.0, stop_if=lambda: sim.primary_ship.systems.drive_temp_k >= 375.0)
        self.assertGreaterEqual(sim.primary_ship.systems.drive_temp_k, 365.0)
        send("engineering", action="radiator", params={"deployed": True})
        send("engineering", action="coolant", params={"mode": "COOL_PURGE"})
        hold(1800, throttle=0.0, stop_if=lambda: gate_id() != "M0.9")
        self.assertEqual(sim.shakedown.statuses["M0.9"], "CERTIFIED", msg=f"M0.9 detail={sim.shakedown.progress_detail}")
        self.assertEqual(gate_id(), "M0.10")

        # M0.10 — Sensors, LIDAR Ping & EMCON Discipline (lock cold drift_03, restore PASSIVE)
        send("claim", seat="ops")
        send("ops", action="sensor_ping", params={})
        for _ in range(20):
            sim.step(())
        self.assertTrue(sim.shakedown._active_sensor_used)
        self.assertTrue(sim.shakedown._drift_locked, f"Expected LIDAR ping to lock drift_03; track={sim.primary_ship.tracks.get('drift_03')}")
        send("ops", action="sensor_mode", params={"mode": "PASSIVE"})
        for _ in range(240):
            sim.step(())
            if gate_id() != "M0.10":
                break
        self.assertEqual(sim.shakedown.statuses["M0.10"], "CERTIFIED", msg=f"M0.10 detail={sim.shakedown.progress_detail}")
        self.assertEqual(gate_id(), "M0.11")

        # M0.11 — Rendezvous, Approach & Real HARD_LATCH Docking at drydock_collar_02
        rearm_if_needed()
        send("assist", mode="GOTO_TARGET", target_id="drydock_collar_02")
        collar_pos = tuple(sim._find_contact("drydock_collar_02")["position_m"])
        for _ in range(12000):
            sim.step(())
            if norm(sub(sim.primary_ship.motion.position, collar_pos)) <= 120.0 and norm(sim.primary_ship.motion.velocity) <= 2.5:
                break
        rearm_if_needed()
        send("assist", mode="DOCK_ALIGN", target_id="drydock_collar_02")
        for _ in range(9000):
            sim.step(())
            if sim.primary_ship.docking.last_metrics.get("corridor_ok"):
                send("dock_latch")
            if gate_id() != "M0.11":
                break
        self.assertEqual(sim.shakedown.statuses["M0.11"], "CERTIFIED", msg=f"M0.11 detail={sim.shakedown.progress_detail}")
        self.assertEqual(gate_id(), "M0.12")
        self.assertEqual(sim.shakedown.hud_tier(), 5)

        # M0.12 — System Fault & ShipOS Recovery (HUD blackout injected -> ShipOS 'hud on' -> re-arm -> zero drift)
        sim.step(())
        self.assertFalse(sim.primary_ship.systems.hud_bus_online, "Expected M0.12 commissioning fault to trip HUD bus")
        self.assertFalse(sim.primary_ship.docking.latched)
        self.assertLessEqual(len(send_frame(sim.snapshot())), 15800)

        send("shipos", line="hud on")
        self.assertTrue(sim.primary_ship.systems.hud_bus_online)
        rearm_if_needed()
        send("assist", mode="KILL_VELOCITY", target_id=None)
        for _ in range(600):
            sim.step(())
            if sim.finished:
                break

        self.assertTrue(sim.finished, f"Expected Mission 0 CERTIFIED finish; detail={sim.shakedown.progress_detail}")
        self.assertEqual(sim.outcome, "CERTIFIED")
        self.assertEqual(sum(1 for v in sim.shakedown.statuses.values() if v == "CERTIFIED"), 12)

    def test_skip_replay_mode_hud_tiers_checkpoint_and_replay_parity(self) -> None:
        sim = Simulation("shakedown_00", seed=7, epoch="shk_ctrl", solo_mode=True)
        sess = "vet"
        seq = 0

        def send(kind: str, **extra):
            nonlocal seq
            seq += 1
            return sim.step((_msg(sim, sess, seq, kind, **extra),))

        # Default CADET starts at TIER 0
        self.assertEqual(sim.shakedown.hud_tier(), 0)
        self.assertEqual(sim.shakedown.hud_unlock_mask(), 0b1)

        # Switching to QUALIFIED unlocks full TIER 5 immediately without skipping gates
        send("shakedown", action="set_mode", mode="QUALIFIED")
        self.assertEqual(sim.shakedown.experience_mode, "QUALIFIED")
        self.assertEqual(sim.shakedown.hud_tier(), 5)
        self.assertEqual(sim.shakedown.hud_unlock_mask(), 0b111111)
        self.assertEqual(sim.shakedown.active_gate["id"], "M0.1")

        # Switching back to CADET restores tier gating cleanly
        send("shipos", line="shakedown mode cadet")
        self.assertEqual(sim.shakedown.hud_tier(), 0)

        # Skip M0.1 -> M0.2 (TIER 1), then replay M0.2 cleanly
        send("shakedown", action="skip_gate")
        self.assertEqual(sim.shakedown.statuses["M0.1"], "SKIPPED")
        self.assertEqual(sim.shakedown.active_gate["id"], "M0.2")
        self.assertEqual(sim.shakedown.hud_tier(), 1)
        send("shipos", line="shakedown replay")
        self.assertEqual(sim.shakedown.active_gate["id"], "M0.2")
        self.assertEqual(sim.shakedown.statuses["M0.2"], "ACTIVE")

        # Mid-shakedown checkpoint export/restore roundtrip
        ckpt = sim.export_checkpoint(continuous=True)
        restored = Simulation.from_checkpoint(ckpt, solo_mode=True, epoch=sim.epoch)
        self.assertEqual(restored.shakedown.active_gate["id"], "M0.2")
        self.assertEqual(restored.shakedown.statuses["M0.1"], "SKIPPED")
        self.assertEqual(restored.shakedown.hud_tier(), 1)

        # Live FlightServer Wire v=3 roundtrip + deterministic replay_trace verification
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "shk_trace.jsonl"
            srv_sim = Simulation("shakedown_00", seed=7, solo_mode=True)
            with trace_path.open("w", encoding="utf-8") as tf:
                srv = FlightServer(
                    srv_sim, port=0, bind_host="127.0.0.1",
                    trace=tf, wire_version=VERSION_V3,
                )
                port = srv.listener.getsockname()[1]
                srv_thread = threading.Thread(target=srv.run, daemon=True)
                srv_thread.start()
                sock = None
                try:
                    sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
                    sock.settimeout(5.0)
                    buf = b""

                    def recv_msg():
                        nonlocal buf
                        while b"\n" not in buf:
                            chunk = sock.recv(65536)
                            if not chunk:
                                raise RuntimeError("socket closed")
                            buf += chunk
                        line, buf = buf.split(b"\n", 1)
                        return json.loads(line.decode("utf-8"))

                    hello = recv_msg()
                    self.assertEqual(hello["type"], "hello")
                    self.assertEqual(hello["v"], VERSION_V3)
                    static_meta = hello["static_meta"]
                    epoch = hello["epoch"]
                    sid = hello["session"]

                    # Wait for initial keyframe snapshot with shakedown block
                    cur_snap = None
                    for _ in range(30):
                        m = recv_msg()
                        if m.get("type") in ("snapshot", "snapshot_delta"):
                            cur_snap = apply_v3_frame(cur_snap, m, static_meta)
                            if "shakedown" in cur_snap:
                                break
                    self.assertIsNotNone(cur_snap)
                    self.assertEqual(cur_snap["shakedown"]["gate_id"], "M0.1")
                    self.assertEqual(cur_snap["shakedown"]["hud_tier"], 0)

                    # Send Wire v=3 shakedown skip_gate -> verify ack & reconstructed v=3 delta transitions to M0.2
                    sock.sendall(send_frame({
                        "v": VERSION_V3, "type": "shakedown", "epoch": epoch,
                        "session": sid, "seq": 1, "seen_tick": cur_snap["tick"],
                        "action": "skip_gate",
                    }))
                    saw_m02 = False
                    for _ in range(90):
                        m = recv_msg()
                        if m.get("type") in ("snapshot", "snapshot_delta"):
                            cur_snap = apply_v3_frame(cur_snap, m, static_meta)
                            if cur_snap.get("shakedown", {}).get("gate_id") == "M0.2":
                                saw_m02 = True
                                break
                    self.assertTrue(saw_m02, "Expected Wire v=3 delta/keyframe to reflect M0.2 after shakedown skip_gate")
                    time.sleep(0.05)
                finally:
                    if sock is not None:
                        sock.close()
                    srv.stop()
                    srv_thread.join(timeout=3.0)

            ticks_replayed = replay_trace(str(trace_path))
            self.assertGreater(ticks_replayed, 0)


if __name__ == "__main__":
    unittest.main()
