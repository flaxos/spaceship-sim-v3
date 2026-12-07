import unittest

from flight_lab.simulation import Simulation


class LastBerthTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_crew_last_berth_dock_and_abort_paths(self):
        # Path A: Crew (Helm + Engineering) coordinates coolant purge, DOCK_ALIGN, and HARD_LATCH
        sim = Simulation("last_berth_01", epoch="lb_dock", solo_mode=False)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "e", 1, "claim", seat="engineering"),
        ])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])
        sim.step([
            self._cmd(sim, "e", 2, "engineering", action="radiator_mode", params={"mode": "COOL_PURGE"}),
            self._cmd(sim, "h", 4, "assist", mode="GOTO_TARGET", target_id="berth_alpha"),
        ])
        switched_dock = False
        latched = False
        for tick in range(1, 14_000):
            sim.step()
            snap = sim.snapshot()
            if not switched_dock and snap["range_m"] < 80.0 and snap["speed_mps"] < 2.0:
                switched_dock = True
                sim.step([self._cmd(sim, "h", 5, "assist", mode="DOCK_ALIGN", target_id="berth_alpha")])
            if snap["dock_metrics"]["corridor_ok"]:
                sim.step([self._cmd(sim, "h", 6, "dock_latch")])
                latched = True
                break
        self.assertTrue(latched, f"failed to enter dock corridor: {sim.snapshot()['dock_metrics']} range={sim.snapshot()['range_m']}")
        final = sim.snapshot()
        self.assertEqual(final["outcome"], "DOCKED")
        self.assertTrue(final["finished"])
        self.assertIsNotNone(final["debrief"])
        self.assertEqual(final["debrief"]["outcome"], "DOCKED")

        # Path B: Solo player switches/aborts to safe abort_buoy
        solo = Simulation("last_berth_01", epoch="lb_abort", solo_mode=True)
        solo.step([self._cmd(solo, "p", 1, "claim", seat="helm")])
        solo.step([self._cmd(solo, "p", 2, "input")])
        solo.step([self._cmd(solo, "p", 3, "arm")])
        solo.step([self._cmd(solo, "p", 4, "assist", mode="GOTO_TARGET", target_id="abort_buoy")])
        for _ in range(14_000):
            solo.step()
            if solo.finished:
                break
        self.assertEqual(solo.snapshot()["outcome"], "ABORTED_SAFE")
