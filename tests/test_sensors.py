import unittest

from flight_lab.simulation import Simulation


class SensorTests(unittest.TestCase):
    def _cmd(self, sim, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": "s", "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return "s", msg

    def test_sensor_degradation_and_blackout_obscure_truth(self):
        sim = Simulation("encounter_01", epoch="sen", solo_mode=True)
        sim.step([self._cmd(sim, 1, "claim", seat="helm"), self._cmd(sim, 2, "claim", seat="ops"), self._cmd(sim, 3, "claim", seat="engineering")])
        # Passive vs Active on distant corsair_01
        sim.contacts[0]["position_m"] = [4500.0, 35.0, 0.0]
        sim.step()
        tr_passive = sim.snapshot()["tracks"]["corsair_01"]
        self.assertIn(tr_passive["lock_quality"], ("COARSE", "LOST"))

        sim.step([self._cmd(sim, 4, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
        tr_active = sim.snapshot()["tracks"]["corsair_01"]
        self.assertEqual(tr_active["lock_quality"], "LOCKED")
        self.assertEqual(tr_active["uncertainty_m"], 0.0)

        # Degraded sensor health injects deterministic uncertainty (non-omniscient)
        sim.sensors.health = 0.5
        sim.step()
        tr_deg = sim.snapshot()["tracks"]["corsair_01"]
        self.assertEqual(tr_deg["lock_quality"], "COARSE")
        self.assertGreater(tr_deg["uncertainty_m"], 0.0)
        self.assertNotEqual(tr_deg["position_m"], sim.contacts[0]["position_m"])

        # Tripping sensor breaker causes LOST track and aborts assist targeting it
        sim.step([self._cmd(sim, 5, "input")])
        sim.step([self._cmd(sim, 6, "arm")])
        sim.step([self._cmd(sim, 7, "assist", mode="GOTO_TARGET", target_id="corsair_01")])
        self.assertEqual(sim.assist.mode, "GOTO_TARGET")
        sim.step([self._cmd(sim, 8, "engineering", action="breaker", params={"target": "sensors", "state": "trip"})])
        snap = sim.snapshot()
        self.assertTrue(snap["tracks"]["corsair_01"]["lost"])
        self.assertEqual(snap["assist_mode"], "MANUAL")
        self.assertEqual(snap["assist_fault"], "target_lost")
