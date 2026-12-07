import json
import tempfile
from pathlib import Path
import unittest

from flight_lab.replay import replay
from flight_lab.simulation import Simulation


class PolishS4Tests(unittest.TestCase):
    def _cmd(self, sim, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": "p", "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return "p", msg

    def test_tutorial_01_completion_and_hud_blackout_shipos_recovery(self):
        sim = Simulation("tutorial_01", epoch="tut")
        sim.step([self._cmd(sim, 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, 2, "input")])
        sim.step([self._cmd(sim, 3, "arm")])
        sim.step([self._cmd(sim, 4, "assist", mode="GOTO_TARGET", target_id="nav_beacon")])

        # Claim engineering (solo multi-seat) and trip HUD bus; verify ShipOS stays usable to inspect & restore
        sim.step([self._cmd(sim, 5, "shipos", line="claim engineering")])
        acks, _ = sim.step([self._cmd(sim, 6, "shipos", line="breaker hud trip")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertFalse(sim.snapshot()["hud_bus_online"])
        _, ev = sim.step([self._cmd(sim, 7, "shipos", line="status")])
        self.assertTrue(any(e["reason"] == "shipos_reply" and "HUD False" in e["text"] for e in ev))
        sim.step([self._cmd(sim, 8, "shipos", line="breaker hud reset")])
        self.assertTrue(sim.snapshot()["hud_bus_online"])

        for _ in range(8_000):
            sim.step()
            if sim.finished:
                break
        snap = sim.snapshot()
        self.assertTrue(snap["finished"])
        self.assertEqual(snap["outcome"], "COMPLETE")
        self.assertLessEqual(snap["range_m"], 25.0)
        self.assertLess(snap["speed_mps"], 0.5)
