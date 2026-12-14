"""Mission 0 read-only prompts. The complete physics run lives in test_s48_shakedown."""
import copy
import unittest

from flight_lab.shakedown import SHAKEDOWN_GATES
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V2


class GuidedShakedownTests(unittest.TestCase):
    def setUp(self):
        self.sim = Simulation("shakedown_00", seed=69, epoch="guide", solo_mode=True)
        self.director = self.sim.shakedown
        self.seq = 0

    def send(self, kind, **params):
        self.seq += 1
        message = dict(v=VERSION_V2, type=kind, epoch="guide", session="cadet",
                       seq=self.seq, seen_tick=self.sim.tick, **params)
        self.sim.step((("cadet", message),))

    def controls(self, kind="input", yaw=0.0):
        self.send(kind, throttle=0.0, translation=[0.0] * 3, rate=[0.0, 0.0, yaw])

    def start(self):
        self.send("claim", seat="helm")
        self.controls()
        self.controls("arm")

    def lesson(self):
        return self.sim.snapshot()["shakedown"]

    def action(self):
        return self.lesson()["guide"]["action_kb"]

    def test_claim_neutral_arm_and_calibration_follow_real_inputs(self):
        self.assertIn("take the helm", self.action())
        self.send("claim", seat="helm")
        self.assertIn("Release", self.action())
        self.controls()
        self.assertIn("Enter again", self.action())
        self.controls("arm")
        self.assertEqual(self.lesson()["gate_id"], "M0.2")
        self.assertIn("Check display", self.action())
        self.send("shakedown", action="ack_cal")
        self.assertIn("20°", self.action())
        self.assertIn("stick", self.lesson()["guide"]["action_hotas"])

    def test_turn_then_hold_off_early_restore_and_settle(self):
        self.start()
        self.send("shakedown", action="ack_cal")
        for _ in range(150):
            self.controls(yaw=0.65)
            if self.director._pyr_rotated:
                break
        self.assertIn("Press Y", self.action())
        self.controls()
        self.send("sas", enabled=False)
        self.assertIn("Wait", self.action())
        self.send("sas", enabled=True)
        self.assertIn("hold off", self.action())
        self.send("sas", enabled=False)
        while self.director._sas_off_ticks < 89 and self.sim.tick < 300:
            self.controls()
        self.assertEqual(self.director._sas_off_ticks, 89)
        self.assertIn("1.4 / 1.5 s", self.lesson()["progress_detail"])
        self.assertNotIn("Settled", self.lesson()["progress_detail"])
        self.controls()
        self.assertIn("back on", self.action())
        self.send("sas", enabled=True)
        self.assertIn("settle", self.action())
        for _ in range(240):
            self.controls()
            if self.lesson()["gate_id"] == "M0.4":
                break
        self.assertIn("8 m", self.action())

    def test_rendering_all_lessons_is_repeatable_and_keeps_the_wire_shape(self):
        self.start()
        original = copy.deepcopy(SHAKEDOWN_GATES)
        for gate in SHAKEDOWN_GATES[1:]:
            with self.subTest(gate=gate["id"]):
                self.assertEqual(self.director.active_gate["id"], gate["id"])
                before = copy.deepcopy(self.director.export_state())
                snap = self.lesson()
                self.assertEqual(snap, self.lesson())
                self.assertEqual(self.director.export_state(), before)
                self.assertEqual(snap["guide"].keys(), {"what", "measures", "why", "action_kb",
                                                        "action_hotas", "confirm", "if_wrong"})
                self.assertTrue(all(snap["guide"].values()))
                self.assertEqual(snap["gate_short"], gate["short"])
                self.assertEqual(snap["target_id"], gate["target_id"])
                self.send("shakedown", action="skip_gate")
        self.assertEqual(original, SHAKEDOWN_GATES)
        self.assertEqual(self.lesson()["statuses"]["M0.1"], "CERTIFIED")
        self.assertEqual(list(self.lesson()["statuses"].values()).count("SKIPPED"), 11)
        self.assertEqual(self.action(), "Shakedown complete.")
        self.assertEqual(self.lesson()["guide"]["confirm"], "1 of 12 lessons passed")

    def test_projection_uses_milestones_not_rounded_text(self):
        # Reconstruct just the presentation inputs at transition boundaries.
        # Actual physical crossing and overshoot are exercised in the 12-gate run.
        readings = self.sim.snapshot()
        director = self.director

        def at(lesson, **changes):
            director.gate_index = lesson - 1
            projected = director.snapshot_dict({**readings, **changes})
            return projected["guide"]["action_kb"]

        director._rcs_shifted = True
        self.assertIn("other way", at(4))
        self.assertIn("Press 0", at(4, delivered=0.03))
        self.assertNotIn("Press 0", at(4, delivered=0.3, assist_mode="KILL_VELOCITY"))
        director._damp_ticks = 1
        self.assertIn("Release", at(4))
        self.assertIn("Watch speed rise", at(5, speed_mps=12.0, delivered=0.1))
        director._boost_reached = True
        self.assertIn("Press 0", at(5, speed_mps=28.0, delivered=0.1))
        self.assertIn("coast", at(5, speed_mps=25.0))
        self.assertIn("get back", at(5, speed_mps=24.99))
        self.assertIn("20 m/s", at(6, speed_mps=19.99))
        self.assertIn("20 m/s", at(6, speed_mps=19.99, delivered=0.1))
        self.assertIn("Press 0", at(6, speed_mps=20.0, delivered=0.1))
        director._decouple_ticks = 1
        self.assertIn("2.5 s", at(6, speed_mps=20.0))
        self.assertIn("Press B", at(7, speed_mps=24.0, nav_guidance={"retro_err_deg": 8.1}))
        self.assertIn("Let the ship turn", at(7, speed_mps=24.0, assist_mode="FLIP_RETROGRADE",
                                               assist_phase="FLIP", nav_guidance={"retro_err_deg": 4.0}))
        self.assertIn("centred", at(7, speed_mps=24.0, nav_guidance={"retro_err_deg": 8.0}))
        self.assertIn("timer", at(7, speed_mps=22.0, delivered=0.1, nav_guidance={"retro_err_deg": 2.0}))
        director._retro_burn_ticks = 90
        self.assertIn("Press 0", at(7, delivered=0.1))
        self.assertIn("Buoy Alpha", at(7))
        self.assertIn("Let the ship approach", at(7, assist_mode="GOTO_TARGET", target_id="nav_buoy_alpha"))
        self.assertIn("Press X", at(7, assist_mode="GOTO_TARGET", target_id="buoy_beta"))
        director._heat_peak_k = 365.0
        self.assertIn("Press 0", at(9, delivered=0.2))
        self.assertIn("extend", at(9, radiator_deployed=False))
        self.assertIn("Purge", at(9, radiator_deployed=True))
        director._active_sensor_used = director._drift_locked = True
        self.assertIn("Select Passive", at(10, sensor_mode="ACTIVE"))
        self.assertIn("wait", at(10, sensor_mode="PASSIVE", sensor_ping_ticks=5))
        self.assertNotIn("Press L", at(11, dock_metrics={"corridor_ok": False}))
        self.assertIn("Press L", at(11, dock_metrics={"corridor_ok": True}))
        self.assertIn("hud on", at(12))
        director._fault_restored = True
        self.assertIn("Enter", at(12, armed=False))
        self.assertIn("Press K", at(12, armed=True))
        self.assertIn("slow the drift", at(12, armed=True, assist_mode="KILL_VELOCITY"))
        self.assertNotIn("hud on", at(12))
