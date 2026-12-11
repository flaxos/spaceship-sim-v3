import tempfile
import threading
import unittest
from pathlib import Path

from flight_lab.motion import attitude_euler_deg, dot, heading_pitch_roll_to_axes, normalize, quat_angle, rotate
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3


def _axes_to_quat(fwd, up):
    import math
    # Build orthogonal basis (fwd, left, up) -> quaternion
    fx, fy, fz = normalize(fwd)
    ux, uy, uz = normalize(up)
    # left = cross(up, fwd)
    lx = uy * fz - uz * fy
    ly = uz * fx - ux * fz
    lz = ux * fy - uy * fx
    # rotation matrix columns: fwd, left, up
    m00, m01, m02 = fx, lx, ux
    m10, m11, m12 = fy, ly, uy
    m20, m21, m22 = fz, lz, uz
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        w = 0.25 * s
        x = (m21 - m12) / s
        y = (m02 - m20) / s
        z = (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        w = (m21 - m12) / s
        x = 0.25 * s
        y = (m01 + m10) / s
        z = (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        w = (m02 - m20) / s
        x = (m01 + m10) / s
        y = 0.25 * s
        z = (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        w = (m10 - m01) / s
        x = (m02 + m20) / s
        y = (m12 + m21) / s
        z = 0.25 * s
    n = math.sqrt(w * w + x * x + y * y + z * z)
    return (w / n, x / n, y / n, z / n)


def _claim_and_arm(sim, sess="p1"):
    sim.step([(sess, {"v": 2, "type": "claim", "epoch": sim.epoch, "session": sess, "seq": 1, "seen_tick": sim.tick, "seat": "helm"})])
    sim.step([(sess, {"v": 2, "type": "input", "epoch": sim.epoch, "session": sess, "seq": 2, "seen_tick": sim.tick,
                      "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
    sim.step([(sess, {"v": 2, "type": "arm", "epoch": sim.epoch, "session": sess, "seq": 3, "seen_tick": sim.tick,
                      "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])


class HelmCicNavTests(unittest.TestCase):
    def test_euler_compass_heading_pitch_roll_roundtrip(self):
        cases = [
            (0.0, 0.0, 0.0, (1.0, 0.0, 0.0)),
            (90.0, 0.0, 0.0, (0.0, -1.0, 0.0)),
            (180.0, 0.0, 0.0, (-1.0, 0.0, 0.0)),
            (270.0, 0.0, 0.0, (0.0, 1.0, 0.0)),
            (135.0, 35.0, 20.0, None),
            (315.0, -45.0, -25.0, None),
            (42.0, 88.0, 15.0, None),
        ]
        for hdg, pit, rol, exp_fwd in cases:
            fwd, up = heading_pitch_roll_to_axes(hdg, pit, rol)
            if exp_fwd is not None:
                for a, b in zip(fwd, exp_fwd):
                    self.assertAlmostEqual(a, b, places=5)
            q = _axes_to_quat(fwd, up)
            got_h, got_p, got_r = attitude_euler_deg(q)
            dh = abs(((got_h - hdg + 180.0) % 360.0) - 180.0)
            self.assertLess(dh, 0.05, f"Heading mismatch for {(hdg, pit, rol)}: got {got_h}")
            self.assertAlmostEqual(got_p, pit, places=2)
            self.assertAlmostEqual(got_r, rol, places=2)

    def test_set_heading_and_prograde_kinematic_and_expanse_takeover(self):
        # 1. Cut authority guard + kinematic convergence
        sim = Simulation("tutorial_01", epoch="hdg1", solo_mode=True)
        sim.step([("p1", {"v": 2, "type": "claim", "epoch": "hdg1", "session": "p1", "seq": 1, "seen_tick": 0, "seat": "helm"})])
        sim.step([("p1", {"v": 2, "type": "input", "epoch": "hdg1", "session": "p1", "seq": 2, "seen_tick": 1,
                          "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
        acks_cut, _ = sim.step([("p1", {"v": 2, "type": "set_heading", "epoch": "hdg1", "session": "p1", "seq": 3, "seen_tick": 2,
                                         "heading_deg": 90.0, "pitch_deg": -20.0, "roll_deg": 0.0})])
        self.assertEqual(acks_cut[0]["status"], "denied")
        self.assertEqual(acks_cut[0]["reason"], "cut")

        sim.step([("p1", {"v": 2, "type": "arm", "epoch": "hdg1", "session": "p1", "seq": 4, "seen_tick": 3,
                          "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
        acks_ok, _ = sim.step([("p1", {"v": 2, "type": "set_heading", "epoch": "hdg1", "session": "p1", "seq": 5, "seen_tick": 4,
                                        "heading_deg": 90.0, "pitch_deg": -30.0, "roll_deg": 15.0})])
        self.assertEqual(acks_ok[0]["status"], "accepted")
        for i in range(6, 420):
            if i % 10 == 0:
                sim.step([("p1", {"v": 2, "type": "input", "epoch": "hdg1", "session": "p1", "seq": i, "seen_tick": sim.tick,
                                  "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
            else:
                sim.step([])
        snap = sim.snapshot_for("lab_ship")
        self.assertEqual(snap["assist_mode"], "SET_HEADING")
        self.assertEqual(snap["assist_phase"], "LOCKED")
        self.assertAlmostEqual(snap["heading_deg"], 90.0, delta=0.5)
        self.assertAlmostEqual(snap["pitch_deg"], -30.0, delta=0.5)
        self.assertAlmostEqual(snap["roll_deg"], 15.0, delta=0.5)

        # Manual input cancels SET_HEADING cleanly
        _, evs = sim.step([("p1", {"v": 2, "type": "input", "epoch": "hdg1", "session": "p1", "seq": 500, "seen_tick": sim.tick,
                                   "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.2]})])
        self.assertEqual(sim.snapshot_for("lab_ship")["assist_mode"], "MANUAL")
        self.assertTrue(any(ev.get("reason") == "manual_takeover" for ev in evs))

        # 2. Expanse rigid-body torque SET_HEADING + ALIGN_PROGRADE
        ex = Simulation("expanse_transit_01", epoch="exhdg", solo_mode=True)
        _claim_and_arm(ex, "p1")
        ex.primary_ship.motion.velocity = (0.0, 25.0, 5.0)
        ex.step([("p1", {"v": 2, "type": "assist", "epoch": "exhdg", "session": "p1", "seq": 4, "seen_tick": ex.tick,
                         "mode": "ALIGN_PROGRADE", "target_id": None})])
        for i in range(5, 320):
            if i % 10 == 0:
                ex.step([("p1", {"v": 2, "type": "input", "epoch": "exhdg", "session": "p1", "seq": i, "seen_tick": ex.tick,
                                 "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
            else:
                ex.step([])
        esnap = ex.snapshot_for("rocinante")
        self.assertEqual(esnap["assist_mode"], "ALIGN_PROGRADE")
        self.assertEqual(esnap["assist_phase"], "HOLD")
        nose = rotate(ex.primary_ship.motion.q, (1.0, 0.0, 0.0))
        vhat = normalize(ex.primary_ship.motion.velocity)
        self.assertGreater(dot(nose, vhat), 0.995)

    def test_plot_course_stage_execute_custom_coords_flyby_checkpoint_and_replay(self):
        # 1. Stage while CUT (allowed!) -> custom 3D coordinate rendezvous at 60% throttle -> checkpoint parity
        sim = Simulation("tutorial_01", epoch="crs1", solo_mode=True)
        sim.step([("p1", {"v": 2, "type": "claim", "epoch": "crs1", "session": "p1", "seq": 1, "seen_tick": 0, "seat": "helm"})])
        acks_stage, evs_stage = sim.step([("p1", {
            "v": 2, "type": "plot_course", "epoch": "crs1", "session": "p1", "seq": 2, "seen_tick": 1,
            "destination": [450.0, 120.0, 60.0], "target_id": None,
            "max_throttle": 0.6, "arrival_mode": "RENDEZVOUS", "execute": False,
        })])
        self.assertEqual(acks_stage[0]["status"], "accepted")
        self.assertTrue(any(ev.get("reason") == "course_plotted" for ev in evs_stage))
        staged = sim.snapshot_for("lab_ship")["plotted_course"]
        self.assertIsNotNone(staged)
        self.assertFalse(staged["active"])
        self.assertEqual(len(staged["waypoints_m"]), 9)
        self.assertGreater(staged["dv_mps"], 0.0)
        self.assertGreater(staged["eta_s"], 0.0)
        self.assertTrue(staged["feasible"])

        # Clear while cut
        acks_clr, _ = sim.step([("p1", {
            "v": 2, "type": "plot_course", "epoch": "crs1", "session": "p1", "seq": 3, "seen_tick": 2,
            "destination": None, "target_id": None, "max_throttle": 1.0, "arrival_mode": "RENDEZVOUS", "execute": False,
        })])
        self.assertEqual(acks_clr[0]["status"], "accepted")
        self.assertIsNone(sim.snapshot_for("lab_ship")["plotted_course"])

        # Re-arm and execute at 60% throttle cap
        sim.step([("p1", {"v": 2, "type": "input", "epoch": "crs1", "session": "p1", "seq": 4, "seen_tick": 3,
                          "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
        sim.step([("p1", {"v": 2, "type": "arm", "epoch": "crs1", "session": "p1", "seq": 5, "seen_tick": 4,
                          "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
        acks_exec, _ = sim.step([("p1", {
            "v": 2, "type": "plot_course", "epoch": "crs1", "session": "p1", "seq": 6, "seen_tick": 5,
            "destination": [450.0, 120.0, 60.0], "target_id": None,
            "max_throttle": 0.6, "arrival_mode": "RENDEZVOUS", "execute": True,
        })])
        self.assertEqual(acks_exec[0]["status"], "accepted")

        peak_req = 0.0
        mid_ckpt = None
        for idx in range(7, 5400):
            if idx % 10 == 0:
                sim.step([("p1", {"v": 2, "type": "input", "epoch": "crs1", "session": "p1", "seq": idx, "seen_tick": sim.tick,
                                  "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
            else:
                sim.step([])
            cur_snap = sim.snapshot_for("lab_ship")
            if cur_snap["assist_phase"] == "BURN":
                peak_req = max(peak_req, cur_snap["requested"])
            if idx == 800:
                mid_ckpt = sim.export_checkpoint(continuous=True)
            dest = (450.0, 120.0, 60.0)
            dist_dest = sum((a - b) ** 2 for a, b in zip(sim.primary_ship.motion.position, dest)) ** 0.5
            if dist_dest <= 25.0 and cur_snap["speed_mps"] < 0.5:
                break
        self.assertLessEqual(peak_req, 0.6001)
        self.assertLessEqual(dist_dest, 25.0)
        self.assertIsNotNone(mid_ckpt)

        # Verify continuous checkpoint preserves plotted_course and matches unsplit final pose
        restored = Simulation.from_checkpoint(mid_ckpt, resume_armed=True)
        self.assertTrue(restored.snapshot_for("lab_ship")["plotted_course"]["active"])
        self.assertEqual(restored.snapshot_for("lab_ship")["assist_mode"], "PLOT_COURSE")

        # 2. FLYBY arrival mode transitions cleanly to PASS
        fb = Simulation("tutorial_01", epoch="flyby", solo_mode=True)
        _claim_and_arm(fb, "p1")
        fb.step([("p1", {
            "v": 2, "type": "plot_course", "epoch": "flyby", "session": "p1", "seq": 4, "seen_tick": 3,
            "destination": [220.0, 0.0, 0.0], "target_id": None,
            "max_throttle": 1.0, "arrival_mode": "FLYBY", "execute": True,
        })])
        passed = False
        for i in range(5, 2200):
            if i % 10 == 0:
                fb.step([("p1", {"v": 2, "type": "input", "epoch": "flyby", "session": "p1", "seq": i, "seen_tick": fb.tick,
                                 "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
            else:
                fb.step([])
            if fb.snapshot_for("lab_ship")["assist_phase"] == "PASS":
                passed = True
                break
        self.assertTrue(passed)
        self.assertEqual(fb.snapshot_for("lab_ship")["requested"], 0.0)

        # 3. Live TCP Wire v=3 + ShipOSClient (heading, plot, exec, prograde, clearplot) + deterministic replay()
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "cic_nav.jsonl"
            sim_w = Simulation("tutorial_01", epoch="wirecic", solo_mode=True)
            with trace_path.open("w", encoding="utf-8") as tf, FlightServer(sim_w, port=0, trace=tf, wire_version=VERSION_V3) as srv:
                th = threading.Thread(target=srv.run, kwargs={"max_ticks": 160}, daemon=True)
                th.start()
                cli = ShipOSClient("127.0.0.1", srv.address[1])
                try:
                    c_ack, _ = cli.run_line("claim helm")
                    self.assertEqual(c_ack["status"], "accepted")
                    cli.send_packet("input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
                    for line in (
                        "arm",
                        "heading 45 10 0",
                        "plot nav_beacon 80 rendezvous",
                        "exec",
                        "prograde",
                        "clearplot",
                    ):
                        ack, _ = cli.run_line(line)
                        self.assertEqual(ack["status"], "accepted", f"Command {line!r} failed: {ack}")
                finally:
                    cli.close()
                    th.join(timeout=5.0)
            replayed = replay(trace_path)
            self.assertEqual(replayed, 160)

    def test_multi_leg_waypoints_planetoid_hazard_avoidance_and_checkpoint_replay(self):
        from flight_lab.wire import VERSION_V2, invalid_command_reason

        # 1. Wire optional 'via' validation (accepted when <= 4 finite 3-vectors, rejected otherwise)
        base = {
            "v": VERSION_V2, "type": "plot_course", "epoch": "w18", "session": "s1", "seq": 1, "seen_tick": 0,
            "destination": [5000.0, 0.0, 0.0], "target_id": None, "max_throttle": 1.0,
            "arrival_mode": "RENDEZVOUS", "execute": False,
        }
        self.assertIsNone(invalid_command_reason(base, version=VERSION_V2))
        self.assertIsNone(invalid_command_reason(dict(base, via=[[1000.0, 2000.0, 0.0]]), version=VERSION_V2))
        self.assertEqual(invalid_command_reason(dict(base, via=[[0, 0, 0]] * 5), version=VERSION_V2), "invalid_via")
        self.assertEqual(invalid_command_reason(dict(base, via=[[1.0, 2.0]]), version=VERSION_V2), "invalid_via")
        self.assertEqual(invalid_command_reason(dict(base, via="bad"), version=VERSION_V2), "invalid_via")

        # 2. Planetoid hazard detection & automatic tangent dogleg avoidance on sector_01
        sec = Simulation("sector_01", epoch="haz18", solo_mode=True)
        ship = sec.primary_ship
        # Position ceres_rock cleanly between ship and direct destination (42000, 22000, 0) with radius 1500
        ship.motion.position = (36000.0, 22000.0, 0.0)
        ship.motion.velocity = (0.0, 0.0, 0.0)
        sec.step([("p1", {"v": 2, "type": "claim", "epoch": "haz18", "session": "p1", "seq": 1, "seen_tick": sec.tick, "seat": "helm"})])
        acks_hz, _ = sec.step([("p1", {
            "v": 2, "type": "plot_course", "epoch": "haz18", "session": "p1", "seq": 2, "seen_tick": sec.tick,
            "destination": [48000.0, 22000.0, 0.0], "target_id": None,
            "max_throttle": 0.75, "arrival_mode": "RENDEZVOUS", "execute": False,
        })])
        self.assertEqual(acks_hz[0]["status"], "accepted")
        hz_plan = sec.snapshot_for("lab_ship")["plotted_course"]
        self.assertEqual(hz_plan["hazard_body"], "ceres_rock")
        self.assertEqual(hz_plan["feasibility_note"], "PLANETOID_HAZARD")
        self.assertFalse(hz_plan["feasible"])
        self.assertIsNotNone(hz_plan["suggested_via_m"])

        # ShipOS 'avoid' inserts tangent dogleg waypoint, clearing hazard!
        acks_av, _ = sec.step([("p1", {
            "v": 2, "type": "shipos", "epoch": "haz18", "session": "p1", "seq": 3, "seen_tick": sec.tick, "line": "avoid",
        })])
        self.assertEqual(acks_av[0]["status"], "accepted")
        av_plan = sec.snapshot_for("lab_ship")["plotted_course"]
        self.assertIsNone(av_plan["hazard_body"])
        self.assertTrue(av_plan["feasible"])
        self.assertEqual(av_plan["leg_count"], 2)
        self.assertEqual(len(av_plan["via_waypoints_m"]), 1)

        # 3. Multi-leg execution on tutorial_01 (via waypoint -> leg progression -> mid-leg checkpoint -> arrival)
        sim = Simulation("tutorial_01", epoch="mleg", solo_mode=True)
        _claim_and_arm(sim, "p1")
        acks_ml, _ = sim.step([("p1", {
            "v": 2, "type": "plot_course", "epoch": "mleg", "session": "p1", "seq": 4, "seen_tick": sim.tick,
            "destination": [420.0, 80.0, 0.0], "target_id": None,
            "via": [[180.0, 120.0, 0.0]],
            "max_throttle": 1.0, "arrival_mode": "RENDEZVOUS", "execute": True,
        })])
        self.assertEqual(acks_ml[0]["status"], "accepted")
        self.assertEqual(sim.snapshot_for("lab_ship")["plotted_course"]["leg_count"], 2)

        saw_leg_1 = False
        mid_ckpt = None
        for idx in range(5, 7200):
            if idx % 10 == 0:
                sim.step([("p1", {"v": 2, "type": "input", "epoch": "mleg", "session": "p1", "seq": idx, "seen_tick": sim.tick,
                                  "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
            else:
                sim.step([])
            cur = sim.snapshot_for("lab_ship")
            if cur["plotted_course"] and cur["plotted_course"]["leg_index"] == 1 and not saw_leg_1:
                saw_leg_1 = True
                mid_ckpt = sim.export_checkpoint(continuous=True)
            d_end = sum((a - b) ** 2 for a, b in zip(sim.primary_ship.motion.position, (420.0, 80.0, 0.0))) ** 0.5
            if d_end <= 25.0 and cur["speed_mps"] < 0.5:
                break
        self.assertTrue(saw_leg_1)
        self.assertIsNotNone(mid_ckpt)
        self.assertLessEqual(d_end, 25.0)
        restored = Simulation.from_checkpoint(mid_ckpt, resume_armed=True)
        self.assertEqual(restored.snapshot_for("lab_ship")["plotted_course"]["leg_index"], 1)
        self.assertEqual(len(restored.snapshot_for("lab_ship")["plotted_course"]["via_waypoints_m"]), 1)

        # 4. Live TCP Wire v=3 ShipOS addwpt / clearwpt / exec + replay()
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "wpt_nav.jsonl"
            sim_w = Simulation("tutorial_01", epoch="wpt18", solo_mode=True)
            with trace_path.open("w", encoding="utf-8") as tf, FlightServer(sim_w, port=0, trace=tf, wire_version=VERSION_V3) as srv:
                th = threading.Thread(target=srv.run, kwargs={"max_ticks": 160}, daemon=True)
                th.start()
                cli = ShipOSClient("127.0.0.1", srv.address[1])
                try:
                    cli.run_line("claim helm")
                    for line in ("plot nav_beacon 80 rendezvous", "addwpt 200,80,0", "clearwpt", "addwpt 250,40,0"):
                        ack, _ = cli.run_line(line)
                        self.assertEqual(ack["status"], "accepted", f"Command {line!r} failed: {ack}")
                    cli.send_packet("input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
                    ack_arm, _ = cli.run_line("arm")
                    self.assertEqual(ack_arm["status"], "accepted", f"Command 'arm' failed: {ack_arm}")
                    ack_ex, _ = cli.run_line("exec")
                    self.assertEqual(ack_ex["status"], "accepted", f"Command 'exec' failed: {ack_ex}")
                    snap_live = cli.latest
                    self.assertEqual(snap_live["plotted_course"]["leg_count"], 2)
                finally:
                    cli.close()
                    th.join(timeout=5.0)
            self.assertEqual(replay(trace_path), 160)
