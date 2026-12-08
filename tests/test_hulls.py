import unittest

from flight_lab.hulls import VALID_HULLS, load_hull
from flight_lab.simulation import Simulation


class HullTests(unittest.TestCase):
    def _cmd(self, sim, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": "h", "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return "h", msg

    def test_all_three_hulls_validate_and_enforce_capabilities(self):
        self.assertGreaterEqual(len(VALID_HULLS), 3)
        for hid in ("lab_courier", "heavy_tug", "corvette_escort"):
            h = load_hull(hid)
            self.assertEqual(h["hull_id"], hid)

        # Heavy tug lacks PD/railguns -> encounter_01 capability gate fails at tick 0
        with self.assertRaisesRegex(ValueError, "hardpoints"):
            Simulation("encounter_01", hull_id="heavy_tug")

        # Corvette escort lacks tether_winch -> rescue_01 capability gate fails at tick 0
        with self.assertRaisesRegex(ValueError, "tether_winch"):
            Simulation("rescue_01", hull_id="corvette_escort")

        # Valid pairings construct cleanly with distinct mass, G-limit & hardpoints
        tug = Simulation("sector_01", hull_id="heavy_tug", epoch="tug1")
        escort = Simulation("sector_01", hull_id="corvette_escort", epoch="esc1")
        self.assertEqual(tug.snapshot()["role_class"], "tug")
        self.assertEqual(escort.snapshot()["role_class"], "escort")
        self.assertGreater(tug.systems.mass_kg, escort.systems.mass_kg)
        self.assertGreater(escort.systems.max_acceleration(1 / 60), tug.systems.max_acceleration(1 / 60))

        # Corvette in sector_01 cannot attach tether (no winch)
        escort.step([self._cmd(escort, 1, "claim", seat="helm")])
        acks, _ = escort.step([self._cmd(escort, 2, "tether", action="attach", target_id="dead_rock_salvage")])
        self.assertEqual(acks[0]["reason"], "no_tether_winch")

        # Heavy tug in sector_01 cannot fire railgun (no railguns)
        tug.step([self._cmd(tug, 1, "claim", seat="helm")])
        acks_f, _ = tug.step([self._cmd(tug, 2, "fire")])
        self.assertEqual(acks_f[0]["reason"], "no_railgun")
