import json
from pathlib import Path
import tempfile
import unittest

from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3


def _cmd(sim, sess, seq, kind, **fields):
    msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": sess, "seq": seq, "seen_tick": sim.tick}
    if kind in ("input", "arm"):
        msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
    msg.update(fields)
    return sess, msg


class Sprint26LobbyAndResupplyTests(unittest.TestCase):
    def test_squadron_state_lobby_ready_and_fow_doctrine_isolation(self):
        sim = Simulation("skirmish_pvp_01", epoch="sq26", solo_mode=False)
        sim.step([
            _cmd(sim, "a_cmd", 1, "select_ship", ship_id="rocinante"),
            _cmd(sim, "b_cmd", 1, "select_ship", ship_id="opfor_corvette"),
        ])
        sim.step([
            _cmd(sim, "a_cmd", 2, "claim", seat="command"),
            _cmd(sim, "a_cmd", 3, "watch_officer", seat="engineering", enabled=True, doctrine="STEALTH"),
            _cmd(sim, "a_cmd", 4, "lobby_ready", ready=True),
            _cmd(sim, "b_cmd", 2, "claim", seat="command"),
            _cmd(sim, "b_cmd", 3, "watch_officer", seat="ops", enabled=True, doctrine="AGGRESSIVE"),
        ])
        snap_alpha = sim.snapshot_for("rocinante")
        snap_beta = sim.snapshot_for("opfor_corvette")
        sq_a = snap_alpha["squadron_state"]
        sq_b = snap_beta["squadron_state"]
        self.assertEqual(sq_a["ready_count"], 1)
        by_id_a = {s["ship_id"]: s for s in sq_a["ships"]}
        by_id_b = {s["ship_id"]: s for s in sq_b["ships"]}
        # Alpha sees its own doctrines but never Beta's doctrines, and vice versa
        self.assertEqual(by_id_a["rocinante"]["doctrines"]["engineering"], "STEALTH")
        self.assertEqual(by_id_a["opfor_corvette"]["doctrines"], {})
        self.assertEqual(by_id_b["opfor_corvette"]["doctrines"]["ops"], "AGGRESSIVE")
        self.assertEqual(by_id_b["rocinante"]["doctrines"], {})

    def test_umbilical_resupply_conservation_and_tether_snap_abort(self):
        sim = Simulation("fleet_coop_01", epoch="umb26", solo_mode=False)
        van = sim.ships["vanguard"]
        tug = sim.ships["mule_tug"]
        tug.motion.position = (18.0, 0.0, 0.0)
        tug.motion.velocity = (0.0, 0.0, 0.0)
        van.motion.position = (0.0, 0.0, 0.0)
        van.motion.velocity = (0.0, 0.0, 0.0)
        van.systems.main_fuel_kg = 150.0
        van.systems.rcs_fuel_kg = 20.0
        van.systems.railgun_ammo = 10
        van.systems.torpedo_ammo = 3
        van.systems.drive_temp_k = 500.0
        van.sensors.health = 0.50
        van.subsystems.node("sensors").health = 0.50
        van.subsystems.node("sensors").status = "DEGRADED"

        sim.step([
            _cmd(sim, "t_h", 1, "select_ship", ship_id="mule_tug"),
            _cmd(sim, "t_e", 1, "select_ship", ship_id="mule_tug"),
        ])
        sim.step([
            _cmd(sim, "t_h", 2, "claim", seat="helm"),
            _cmd(sim, "t_e", 2, "claim", seat="engineering"),
        ])
        acks_t, _ = sim.step([_cmd(sim, "t_h", 3, "tether", action="attach", target_id="vanguard")])
        self.assertEqual(acks_t[0]["status"], "accepted")
        self.assertEqual(sim.snapshot_for("vanguard")["transfer_manifold"]["connected_ship"], "mule_tug")

        # 1. Main fuel transfer: exact mass conservation
        f_total_before = van.systems.main_fuel_kg + tug.systems.main_fuel_kg
        sim.step([_cmd(sim, "t_e", 3, "service", action="transfer", params={"target_ship": "vanguard", "resource": "main_fuel", "amount": 18.0})])
        for _ in range(90):
            sim.step()
        self.assertAlmostEqual(van.systems.main_fuel_kg, 168.0, places=4)
        self.assertAlmostEqual(van.systems.main_fuel_kg + tug.systems.main_fuel_kg, f_total_before, places=6)

        # 2. Coolant transfer: cools receiver while warming donor heatsink
        temp_before = van.systems.drive_temp_k
        sink_before = tug.systems.heatsink_temp_k
        sim.step([_cmd(sim, "t_e", 4, "service", action="transfer", params={"target_ship": "vanguard", "resource": "coolant", "amount": 27.0})])
        for _ in range(90):
            sim.step()
        self.assertLess(van.systems.drive_temp_k, temp_before - 20.0)
        self.assertGreater(tug.systems.heatsink_temp_k, sink_before + 10.0)

        # 3. Spare part transfer repairs degraded subsystem cleanly & decrements donor spares
        sp_before = tug.systems.spare_parts
        sim.step([_cmd(sim, "t_e", 5, "service", action="transfer", params={"target_ship": "vanguard", "resource": "spare", "amount": 1.0})])
        for _ in range(30):
            sim.step()
        self.assertEqual(tug.systems.spare_parts, sp_before - 1)
        self.assertAlmostEqual(van.subsystems.node("sensors").health, 0.70, places=6)

        # 4. High-G snap abort halts ongoing umbilical cleanly with zero further debit
        f_van_pre_snap = van.systems.main_fuel_kg
        f_tug_pre_snap = tug.systems.main_fuel_kg
        sim.step([_cmd(sim, "t_e", 6, "service", action="transfer", params={"target_ship": "vanguard", "resource": "main_fuel", "amount": 30.0})])
        for _ in range(5):
            sim.step()
        # Simulate extreme separation pull causing tether tension snap
        tug.motion.position = (65.0, 0.0, 0.0)
        tug.motion.velocity = (15.0, 0.0, 0.0)
        _, snap_evs = sim.step()
        self.assertTrue(any(e["reason"] == "tether_snapped" for e in snap_evs))
        self.assertTrue(any(e["reason"] == "transfer_aborted" for e in snap_evs))
        f_van_after_snap = van.systems.main_fuel_kg
        f_tug_after_snap = tug.systems.main_fuel_kg
        for _ in range(15):
            sim.step()
        self.assertAlmostEqual(van.systems.main_fuel_kg, f_van_after_snap, places=9)
        self.assertAlmostEqual(van.systems.main_fuel_kg + tug.systems.main_fuel_kg, f_total_before, places=6)
        self.assertGreater(van.systems.main_fuel_kg, f_van_pre_snap)
        self.assertLess(tug.systems.main_fuel_kg, f_tug_pre_snap)

    def test_live_wire_v3_lobby_ready_transfer_and_replay(self):
        sim = Simulation("fleet_coop_01", epoch="v3s26", solo_mode=False)
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "s26.jsonl"
            with open(trace, "w", encoding="utf-8") as tf, FlightServer(sim, trace=tf, wire_version=VERSION_V3) as srv:
                import socket, time
                from flight_lab.wire import LineBuffer, apply_v3_frame, send_frame

                sock = socket.create_connection(("127.0.0.1", srv.address[1]), timeout=5.0)
                sock.setblocking(False)
                buf = LineBuffer()
                try:
                    t0 = time.monotonic()
                    srv._poll(0.02)
                    frames = []
                    dl = time.monotonic() + 2.0
                    while len(frames) < 2 and time.monotonic() < dl:
                        srv._poll(0.01)
                        try:
                            d = sock.recv(16384)
                        except BlockingIOError:
                            d = b""
                        if d:
                            for r, _ in buf.feed(d):
                                frames.append(r)
                    hello, key0 = frames[0], frames[1]
                    self.assertIn("squadron_state", hello)
                    sess = hello["session"]
                    snap = apply_v3_frame(None, key0, hello["static_meta"])
                    self.assertIn("squadron_state", snap)

                    def tx(seq_i, **fields):
                        sock.sendall(send_frame({"v": VERSION_V3, "epoch": sim.epoch, "session": sess, "seq": seq_i, "seen_tick": sim.tick, **fields}))

                    tx(1, type="lobby_ready", ready=True)
                    srv._poll(0.01); srv._advance(t0, 0.0); srv._poll(0.01)
                    tx(2, type="select_ship", ship_id="mule_tug")
                    srv._poll(0.01); srv._advance(t0, 0.0); srv._poll(0.01)
                    tx(3, type="watch_officer", seat="helm", enabled=True, doctrine="CONSERVATIVE")
                    srv._poll(0.01); srv._advance(t0, 0.0); srv._poll(0.01)
                    tx(4, type="claim", seat="engineering")
                    srv._poll(0.01); srv._advance(t0, 0.0); srv._poll(0.01)
                    self.assertEqual(sim.snapshot_for("mule_tug")["squadron_state"]["ready_count"], 1)
                    self.assertTrue(sim.ships["mule_tug"].watch_officers.is_enabled("helm"))
                finally:
                    sock.close()
            self.assertGreater(replay(trace), 2)
