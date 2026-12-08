import math
import unittest

from flight_lab.motion import rotate
from flight_lab.simulation import Simulation


class ExpanseCombatTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_main_drive_forward_only_and_rcs_flip_burn_positioning(self):
        sim = Simulation("expanse_transit_01", epoch="exp_fb")
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])

        # Main drive builds strictly +X forward velocity
        for seq in range(4, 94):
            sim.step([self._cmd(sim, "h", seq, "input", throttle=1.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        snap_burn = sim.snapshot()
        self.assertGreater(snap_burn["velocity_mps"][0], 15.0)
        self.assertAlmostEqual(snap_burn["velocity_mps"][1], 0.0, places=5)
        self.assertAlmostEqual(snap_burn["velocity_mps"][2], 0.0, places=5)

        # RCS positions ship laterally (translation) without main engine vectoring
        for seq in range(94, 154):
            sim.step([self._cmd(sim, "h", seq, "input", throttle=0.0, translation=[0.0, 1.0, 0.0], rate=[0.0, 0.0, 0.0])])
        snap_rcs = sim.snapshot()
        self.assertGreater(snap_rcs["velocity_mps"][1], 0.2)

        # FLIP_RETROGRADE uses RCS torque ONLY (0 main drive) to rotate 180 deg retrograde
        sim.step([self._cmd(sim, "h", 154, "input")])
        rcs_before_flip = sim.snapshot()["rcs_fuel_kg"]
        acks, _ = sim.step([self._cmd(sim, "h", 155, "assist", mode="FLIP_RETROGRADE", target_id=None)])
        self.assertEqual(acks[0]["status"], "accepted")
        aligned = False
        for _ in range(900):
            sim.step()
            s = sim.snapshot()
            self.assertEqual(s["delivered"], 0.0)
            if s["assist_phase"] == "HOLD":
                aligned = True
                break
        self.assertTrue(aligned, "RCS FLIP_RETROGRADE failed to align retrograde")
        fwd = rotate(sim.motion.q, (1.0, 0.0, 0.0))
        self.assertLess(fwd[0], -0.95)
        self.assertLess(sim.snapshot()["rcs_fuel_kg"], rcs_before_flip)

        # Manual main-drive burn cleanly interrupts FLIP_RETROGRADE and kills forward momentum
        speed_before_brake = sim.motion.velocity[0]
        acks_m, ev_m = sim.step([self._cmd(sim, "h", 156, "input", throttle=1.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        self.assertTrue(any(e["reason"] == "manual_takeover" for e in ev_m))
        for seq in range(157, 217):
            sim.step([self._cmd(sim, "h", seq, "input", throttle=1.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        self.assertLess(sim.motion.velocity[0], speed_before_brake - 5.0)

    def test_fixed_forward_railgun_zero_gimbal_requires_rcs_nose_alignment(self):
        sim = Simulation("encounter_01", epoch="rail1", solo_mode=False)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "e", 1, "claim", seat="engineering"),
            self._cmd(sim, "o", 1, "claim", seat="ops"),
        ])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])
        sim.step([self._cmd(sim, "o", 2, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])

        snap0 = sim.snapshot()
        self.assertEqual(snap0["weapon_mount"], "FIXED_FORWARD")
        self.assertEqual(snap0["weapon_gimbal_deg"], 0.0)

        # Yaw ~25 deg off-boresight using real rigid RCS torque
        seq = 4
        for _ in range(90):
            sim.step([self._cmd(sim, "h", seq, "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.6])])
            seq += 1
        for _ in range(90):
            sim.step([self._cmd(sim, "h", seq, "input")])
            seq += 1

        off_snap = sim.snapshot()
        self.assertFalse(off_snap["boresight_aligned"])
        self.assertGreater(off_snap["boresight_err_deg"], 8.0)

        # ENGAGE_AUTHORIZED does NOT gimbal/shoot off-axis!
        sim.step([self._cmd(sim, "o", 3, "ops", action="set_policy", params={"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_01"})])
        ammo_before = sim.snapshot()["railgun_ammo"]
        for _ in range(30):
            sim.step([self._cmd(sim, "h", seq, "input")])
            seq += 1
        self.assertEqual(sim.snapshot()["policy_status"], "off_boresight_align_nose")
        self.assertEqual(sim.snapshot()["railgun_ammo"], ammo_before)

        # Manual fixed fire off-axis shoots straight along nose vector + Newtonian recoil & misses corsair
        vx_before = sim.motion.velocity[0]
        vy_before = sim.motion.velocity[1]
        acks_f, ev_f = sim.step([self._cmd(sim, "h", seq, "fire"), self._cmd(sim, "h", seq + 1, "input")])
        seq += 2
        self.assertEqual(acks_f[0]["status"], "accepted")
        self.assertTrue(any(e["reason"] == "railgun_fired" for e in ev_f))
        self.assertNotAlmostEqual(math.hypot(sim.motion.velocity[0] - vx_before, sim.motion.velocity[1] - vy_before), 0.0, places=4)
        for _ in range(45):
            sim.step([self._cmd(sim, "h", seq, "input")])
            seq += 1
        corsair = [c for c in sim.contacts if c["id"] == "corsair_01"][0]
        self.assertFalse(corsair["subsystems"].mission_kill())
        self.assertEqual(sim.npc_hit_seq, 0)

        # Helm engages ALIGN_TARGET via RCS -> nose rotates into fixed forward bore lock -> VICTORY
        acks_al, _ = sim.step([self._cmd(sim, "h", seq, "assist", mode="ALIGN_TARGET", target_id="corsair_01")])
        self.assertEqual(acks_al[0]["status"], "accepted")
        for _ in range(600):
            sim.step()
            if sim.finished:
                break
        final = sim.snapshot()
        self.assertTrue(final["finished"])
        self.assertEqual(final["outcome"], "VICTORY")
        self.assertTrue(corsair["subsystems"].mission_kill())
