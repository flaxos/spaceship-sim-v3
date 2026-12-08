import copy
import unittest

from flight_lab.scenarios import VALID_SCENARIOS, load_scenario, validate_manifest
from flight_lab.simulation import Simulation


class ScenarioTests(unittest.TestCase):
    def _cmd(self, sim, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": "h", "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return "h", msg

    def test_all_seven_scenarios_validate_and_invalid_rejected(self):
        self.assertGreaterEqual(len(VALID_SCENARIOS), 7)
        for sid in ("flight_lab_01", "flight_lab_02", "last_berth_01", "tutorial_01", "rescue_01", "encounter_01", "expanse_transit_01"):
            self.assertIn(sid, VALID_SCENARIOS)
            m = load_scenario(sid)
            self.assertEqual(m["scenario_id"], sid)

        bad_enc = copy.deepcopy(load_scenario("encounter_01"))
        bad_enc["enabled_seats"] = ["helm", "engineering"]
        with self.assertRaisesRegex(ValueError, "requires ops seat"):
            validate_manifest(bad_enc)

        bad_berth = copy.deepcopy(load_scenario("last_berth_01"))
        bad_berth["contacts"] = [c for c in bad_berth["contacts"] if c["id"] != "berth_alpha"]
        with self.assertRaisesRegex(ValueError, "missing from contacts"):
            validate_manifest(bad_berth)

    def test_rescue_01_moving_target_intercept_and_deadline_fail(self):
        sim = Simulation("rescue_01", epoch="r1")
        sim.step([self._cmd(sim, 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, 2, "input")])
        sim.step([self._cmd(sim, 3, "arm")])
        sim.step([self._cmd(sim, 4, "assist", mode="GOTO_TARGET", target_id="strander_01")])
        for _ in range(15_000):
            sim.step()
            if sim.finished:
                break
        snap = sim.snapshot()
        self.assertTrue(snap["finished"])
        self.assertEqual(snap["outcome"], "RESCUED")
        self.assertLessEqual(snap["range_m"], 30.0)
        self.assertLess(snap["speed_mps"], 0.5)

        # Deadline expiration without burn yields FAILED_DEADLINE
        late = Simulation("rescue_01", epoch="r2")
        late.tick = int(360.0 * 60)
        late.step()
        self.assertEqual(late.snapshot()["outcome"], "FAILED_DEADLINE")
