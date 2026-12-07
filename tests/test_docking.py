import unittest

from flight_lab.simulation import Simulation


class DockingTests(unittest.TestCase):
    def _cmd(self, sim, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": "h", "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return "h", msg

    def test_corridor_hard_latch_zero_burn_and_undock(self):
        sim = Simulation("last_berth_01", epoch="dock")
        sim.step([self._cmd(sim, 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, 2, "input")])
        sim.step([self._cmd(sim, 3, "arm")])
        # Outside corridor fails dock_latch
        acks, _ = sim.step([self._cmd(sim, 4, "dock_latch")])
        self.assertEqual((acks[0]["status"], acks[0]["reason"]), ("denied", "outside_dock_corridor"))

        # Place inside berth corridor aligned (+X nose facing (-1,0,0) berth collar)
        sim.motion.position = (1797.5, 5.0, 0.0)
        sim.motion.velocity = (0.1, 0.0, 0.0)
        sim.step([self._cmd(sim, 5, "input", throttle=0.5)])
        self.assertGreater(sim.delivered, 0.0)
        self.assertTrue(sim.docking.last_metrics["corridor_ok"])

        # Latch: zeros thrust immediately and freezes propellant
        acks, ev = sim.step([self._cmd(sim, 6, "dock_latch")])
        self.assertEqual((acks[0]["status"], acks[0]["reason"]), ("accepted", "dock_latch"))
        self.assertTrue(any(e["reason"] == "docked_latched" for e in ev))
        snap = sim.snapshot()
        self.assertEqual(snap["dock_state"], "HARD_LATCH")
        self.assertEqual(snap["outcome"], "DOCKED")
        self.assertTrue(snap["finished"])
        self.assertFalse(snap["armed"])
        self.assertEqual(snap["delivered"], 0.0)
        self.assertEqual(snap["rcs_delivered_n"], [0.0, 0.0, 0.0])

        fuel_m, fuel_r = snap["main_fuel_kg"], snap["rcs_fuel_kg"]
        # Subsequent thrust / arm denied and zero fuel debit across 60 ticks
        acks, _ = sim.step([self._cmd(sim, 7, "arm")])
        self.assertEqual(acks[0]["reason"], "docked_latched")
        for _ in range(60):
            sim.step()
        snap2 = sim.snapshot()
        self.assertEqual((snap2["main_fuel_kg"], snap2["rcs_fuel_kg"]), (fuel_m, fuel_r))
        self.assertEqual(snap2["delivered"], 0.0)

        # Undock returns to FREE cut state
        acks, _ = sim.step([self._cmd(sim, 8, "undock")])
        self.assertEqual((acks[0]["status"], acks[0]["reason"]), ("accepted", "undock"))
        self.assertEqual(sim.docking.state, "CORRIDOR")
        self.assertFalse(sim.docking.latched)
        self.assertFalse(sim.pilot.armed)

    def test_fast_approach_triggers_collar_impact(self):
        sim = Simulation("last_berth_01", epoch="imp")
        sim.motion.position = (1798.5, 5.0, 0.0)
        sim.motion.velocity = (1.5, 0.0, 0.0)
        _, ev = sim.step()
        self.assertTrue(any(e["reason"] == "collar_impact" for e in ev))
        self.assertEqual(sim.docking.state, "FREE")
        self.assertFalse(sim.docking.latched)
