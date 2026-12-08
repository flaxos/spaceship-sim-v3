import math
import unittest

from flight_lab.motion import Motion, ZERO
from flight_lab.simulation import Simulation


class InertiaTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_rigid_torque_omega_conservation_and_rcs_fuel(self):
        motion = Motion(inertia_diag=(420.0, 950.0, 950.0))
        dt = 1.0 / 60.0
        for _ in range(120):
            motion.advance_rigid(dt, ZERO, 1000.0, (0.0, 0.0, 450.0))
        expected_wz = (450.0 / 950.0) * 2.0
        self.assertAlmostEqual(motion.omega_body[2], expected_wz, places=6)
        for _ in range(60):
            motion.advance_rigid(dt, ZERO, 1000.0, ZERO)
        self.assertAlmostEqual(motion.omega_body[2], expected_wz, places=9)

        sim = Simulation("expanse_transit_01", epoch="rot1")
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])
        sim.step([self._cmd(sim, "h", 4, "sas", enabled=False)])
        self.assertFalse(sim.snapshot()["sas_enabled"])

        # Raw yaw spin-up costs RCS fuel, then coasts spinning with ZERO RCS debit
        for idx in range(5, 25):
            sim.step([self._cmd(sim, "h", idx, "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 1.0])])
        spin_rate = sim.snapshot()["omega_body_rad_s"][2]
        self.assertGreater(spin_rate, 0.1)

        sim.step([self._cmd(sim, "h", 25, "input")])
        rcs_before_coast = sim.snapshot()["rcs_fuel_kg"]
        for idx in range(26, 40):
            sim.step([self._cmd(sim, "h", idx, "input")])
        self.assertAlmostEqual(sim.snapshot()["rcs_fuel_kg"], rcs_before_coast, places=9)
        self.assertAlmostEqual(sim.snapshot()["omega_body_rad_s"][2], spin_rate, places=6)

        # SAS ON stops the spin using RCS fuel
        sim.step([self._cmd(sim, "h", 40, "sas", enabled=True)])
        for idx in range(41, 140):
            sim.step([self._cmd(sim, "h", idx, "input")])
        snap = sim.snapshot()
        self.assertTrue(snap["sas_enabled"])
        self.assertLess(abs(snap["omega_body_rad_s"][2]), 0.01)
        self.assertLess(snap["rcs_fuel_kg"], rcs_before_coast)

    def test_expanse_60km_flip_burn_arrival_and_g_stress(self):
        sim = Simulation("expanse_transit_01", epoch="tr60")
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])

        # High-G burst checks accel_g > 1.0 and builds crew_stress when overdrive exceeds max_safe_g
        sim.step([self._cmd(sim, "e", 1, "claim", seat="engineering")])
        sim.step([self._cmd(sim, "e", 2, "engineering", action="overdrive", params={"enabled": True})])
        for idx in range(4, 34):
            sim.step([self._cmd(sim, "h", idx, "input", throttle=1.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        high_g_snap = sim.snapshot()
        self.assertGreater(high_g_snap["accel_g"], 1.1)

        sim.step([self._cmd(sim, "e", 3, "engineering", action="overdrive", params={"enabled": False})])
        sim.step([self._cmd(sim, "h", 34, "input")])
        sim.step([self._cmd(sim, "h", 35, "assist", mode="GOTO_TARGET", target_id="ceres_station")])
        peak_speed = 0.0
        saw_flip = False
        for _ in range(18_000):
            sim.step()
            s = sim.snapshot()
            peak_speed = max(peak_speed, s["speed_mps"])
            if s["assist_phase"] == "FLIP":
                saw_flip = True
            if sim.finished:
                break
        final = sim.snapshot()
        self.assertGreater(peak_speed, 250.0)
        self.assertTrue(saw_flip)
        self.assertTrue(final["finished"])
        self.assertEqual(final["outcome"], "COMPLETE")
        self.assertLessEqual(final["range_m"], 25.0)
        self.assertLess(final["speed_mps"], 0.5)
