import tempfile
import threading
import unittest
from pathlib import Path

from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3


class Sprint19SensorsPingAndTargetingTests(unittest.TestCase):
    def _cmd(self, sim, seq, kind, sess="s", **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": sess, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return sess, msg

    def test_passive_bearing_only_occlusion_stealth_and_lidar_ping_sweep(self):
        sim = Simulation("sector_01", epoch="s19p", solo_mode=True)
        sim.step([self._cmd(sim, 1, "claim", seat="helm"), self._cmd(sim, 2, "claim", seat="ops")])
        snap0 = sim.snapshot_for("lab_ship")

        # Distant freighter_01 (14 km) & raider_patrol (27 km) start BEARING_ONLY with honest FoW (no range/velocity)
        fr_tr = snap0["tracks"]["freighter_01"]
        rp_tr = snap0["tracks"]["raider_patrol"]
        self.assertEqual(fr_tr["lock_quality"], "BEARING_ONLY")
        self.assertTrue(fr_tr["lost"])
        self.assertTrue(fr_tr["bearing_only"])
        self.assertIsNone(fr_tr["range_m"])
        self.assertIsNone(fr_tr["subsystems"])
        self.assertEqual(len(fr_tr["bearing_unit"]), 3)
        self.assertGreater(fr_tr["bearing_unit"][0], 0.85)
        self.assertEqual(rp_tr["lock_quality"], "BEARING_ONLY")

        # Cold-running stealth suppression of remote contact lowers bearing range (no omni radar)
        sim.contacts[-1]["emission"] = 0.25  # raider_patrol dropped cold, 27 km > 4500*7.5*0.35 (11.8 km)
        sim.step()
        rp_cold = sim.snapshot_for("lab_ship")["tracks"]["raider_patrol"]
        self.assertEqual(rp_cold["lock_quality"], "LOST")
        self.assertFalse(rp_cold["bearing_only"])

        # Planetoid occlusion masks line-of-sight cleanly even inside bearing range
        sim.contacts[-1]["emission"] = 1.5
        sim.primary_ship.motion.position = (36000.0, 22000.0, 0.0)
        sim.contacts[-1]["position_m"] = [48000.0, 22000.0, 0.0]  # ceres_rock at (42000, 22000, 0) blocks LOS
        sim.step()
        rp_occ = sim.snapshot_for("lab_ship")["tracks"]["raider_patrol"]
        self.assertEqual(rp_occ["lock_quality"], "LOST")
        self.assertTrue(rp_occ["occluded"])
        self.assertFalse(rp_occ["bearing_only"])

        # Restore clear LOS on sector_01 and trigger active LIDAR PING sweep
        sim.primary_ship.motion.position = (0.0, 0.0, 0.0)
        sim.contacts[-1]["position_m"] = [26000.0, 8500.0, 0.0]
        base_cap = sim.primary_ship.systems.pd_capacitor_mj
        base_ir = sim.snapshot_for("lab_ship")["ir_signature_kw"]

        acks_p, evs_p = sim.step([self._cmd(sim, 3, "ops", action="sensor_ping", params={})])
        self.assertEqual(acks_p[0]["status"], "accepted")
        self.assertTrue(any(e.get("reason") == "sensor_ping" for e in evs_p))

        snap_ping = sim.snapshot_for("lab_ship")
        self.assertAlmostEqual(sim.primary_ship.systems.pd_capacitor_mj, base_cap - 1.0, places=3)
        self.assertEqual(snap_ping["sensor_ping_ticks"], 179)
        self.assertEqual(snap_ping["sensor_ping_cooldown_ticks"], 299)
        self.assertGreater(snap_ping["ir_signature_kw"], base_ir + 15.0)
        self.assertEqual(snap_ping["tracks"]["freighter_01"]["lock_quality"], "LOCKED")
        self.assertEqual(snap_ping["tracks"]["raider_patrol"]["lock_quality"], "LOCKED")
        self.assertFalse(snap_ping["tracks"]["raider_patrol"]["lost"])

        # Second ping during cooldown denied explicitly
        acks_cd, _ = sim.step([self._cmd(sim, 4, "ops", action="sensor_ping", params={})])
        self.assertEqual(acks_cd[0]["status"], "denied")
        self.assertEqual(acks_cd[0]["reason"], "ping_cooling")

        # Wait past 180 ticks -> sweep expires and distant contacts return to BEARING_ONLY
        for _ in range(185):
            sim.step([])
        snap_post = sim.snapshot_for("lab_ship")
        self.assertEqual(snap_post["sensor_ping_ticks"], 0)
        self.assertEqual(snap_post["tracks"]["freighter_01"]["lock_quality"], "BEARING_ONLY")
        self.assertTrue(snap_post["tracks"]["freighter_01"]["lost"])

    def test_called_shot_subsystem_targeting_checkpoint_and_replay(self):
        # 1. Called-shot railgun targeting against NPC contact pd_turret
        sim = Simulation("encounter_01", epoch="sub19", solo_mode=True)
        sim.step([
            self._cmd(sim, 1, "claim", seat="helm"),
            self._cmd(sim, 2, "claim", seat="ops"),
            self._cmd(sim, 3, "input"),
            self._cmd(sim, 4, "arm"),
        ])
        acks_bad, _ = sim.step([self._cmd(sim, 5, "ops", action="target_subsystem", params={"subsystem": "warp_core"})])
        self.assertEqual(acks_bad[0]["status"], "denied")
        self.assertIn("unknown_subsystem", acks_bad[0]["reason"])

        acks_set, _ = sim.step([self._cmd(sim, 6, "ops", action="target_subsystem", params={"subsystem": "pd_turret"})])
        self.assertEqual(acks_set[0]["status"], "accepted")
        self.assertEqual(sim.snapshot_for("lab_ship")["target_subsystem"], "pd_turret")

        # Place corsair_01 directly ahead down +X boresight and fire fixed forward railgun
        sim.contacts[0]["position_m"] = [450.0, 0.0, 0.0]
        sim.contacts[0]["velocity_mps"] = [0.0, 0.0, 0.0]
        sim.step([self._cmd(sim, 7, "ops", action="fire_forward", params={})])
        hits = []
        for _ in range(15):
            _, evs = sim.step([])
            hits.extend(e for e in evs if e.get("reason") == "target_subsystem_hit")
        self.assertTrue(any(h.get("subsystem") == "pd_turret" for h in hits), f"Expected pd_turret hit, got {hits}")

        # 2. Called-shot torpedo targeting against PvP ship 'opfor_corvette' drive_a + continuous checkpoint
        pvp = Simulation("skirmish_pvp_01", epoch="pvp19", solo_mode=True)
        pvp.step([
            self._cmd(pvp, 1, "claim", seat="helm"),
            self._cmd(pvp, 2, "claim", seat="ops"),
            self._cmd(pvp, 3, "input"),
            self._cmd(pvp, 4, "arm"),
        ])
        pvp.step([self._cmd(pvp, 5, "ops", action="target_subsystem", params={"subsystem": "drive_a"})])
        ckpt = pvp.export_checkpoint(continuous=True)
        restored = Simulation.from_checkpoint(ckpt, resume_armed=True)
        self.assertEqual(restored.snapshot_for("rocinante")["target_subsystem"], "drive_a")

        # Line up opfor_corvette closely downrange for clean torpedo intercept on drive_a
        roci = restored.ships["rocinante"]
        opfor = restored.ships["opfor_corvette"]
        roci.motion.position = (0.0, 0.0, 0.0)
        roci.motion.velocity = (0.0, 0.0, 0.0)
        roci.motion.q = (1.0, 0.0, 0.0, 0.0)
        opfor.motion.position = (500.0, 0.0, 0.0)
        opfor.motion.velocity = (0.0, 0.0, 0.0)
        opfor.policy.set_policy("TRACK_ONLY", "pvp_obs", "ops", tracks={})
        restored.step([self._cmd(restored, 1, "claim", seat="ops")])
        ack_torp, _ = restored.step([self._cmd(restored, 2, "ops", action="launch_torpedo", params={"target_id": "opfor_corvette"})])
        self.assertEqual(ack_torp[0]["status"], "accepted")

        for _ in range(300):
            restored.step([])
            if opfor.subsystems.node("drive_a").health < 1.0:
                break
        self.assertLess(opfor.subsystems.node("drive_a").health, 1.0)

        # 3. Live TCP Wire v=3 ShipOSClient ('ping', 'targetsub ...', 'targetsub auto') + replay()
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "s19_ops.jsonl"
            srv_sim = Simulation("sector_01", epoch="wire19", solo_mode=True)
            with trace_path.open("w", encoding="utf-8") as tf, FlightServer(srv_sim, port=0, trace=tf, wire_version=VERSION_V3) as srv:
                th = threading.Thread(target=srv.run, kwargs={"max_ticks": 120}, daemon=True)
                th.start()
                cli = ShipOSClient("127.0.0.1", srv.address[1])
                try:
                    c_ack, _ = cli.run_line("claim ops")
                    self.assertEqual(c_ack["status"], "accepted")
                    for line in ("targetsub pd_turret", "ping", "targetsub auto"):
                        ack, _ = cli.run_line(line)
                        self.assertEqual(ack["status"], "accepted", f"Command {line!r} failed: {ack}")
                    self.assertGreater(cli.latest["sensor_ping_ticks"], 0)
                    self.assertIsNone(cli.latest["target_subsystem"])
                finally:
                    cli.close()
                    th.join(timeout=5.0)
            self.assertEqual(replay(trace_path), 120)
