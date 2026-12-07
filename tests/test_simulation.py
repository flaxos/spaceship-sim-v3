import unittest

from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V2, invalid_command_reason


class SimulationTests(unittest.TestCase):
    def test_v2_wire_validation_and_pure_snapshot(self):
        msg = {
            "v": VERSION_V2, "type": "assist", "epoch": "e", "session": "s",
            "seq": 1, "seen_tick": 0, "mode": "GOTO_TARGET", "target_id": "approach_beacon",
        }
        self.assertIsNone(invalid_command_reason(msg, version=VERSION_V2))
        self.assertEqual(invalid_command_reason({**msg, "v": 1}, version=VERSION_V2), "unsupported_version")
        self.assertEqual(invalid_command_reason({**msg, "extra": 1}, version=VERSION_V2), "unknown_fields")
        self.assertEqual(invalid_command_reason({
            "v": VERSION_V2, "type": "shipos", "epoch": "e", "session": "s",
            "seq": 2, "seen_tick": 0, "line": "   ",
        }, version=VERSION_V2), "invalid_shipos")

        sim = Simulation("flight_lab_02")
        snap1 = sim.snapshot()
        snap2 = sim.snapshot()
        self.assertEqual(snap1, snap2)
        self.assertEqual(snap1["v"], VERSION_V2)
        self.assertEqual(snap1["mass_kg"], 1000.0)
