import unittest

from flight_lab.motion import ZERO
from flight_lab.simulation import Simulation


class SimHarness:
    def __init__(self, scenario_id="flight_lab_02", ceiling=1.0, solo_mode=True):
        self.sim = Simulation(scenario_id=scenario_id, ceiling=ceiling, epoch="s2", solo_mode=solo_mode)
        self.session = "helm1"
        self.seq = 0

    def cmd(self, kind, **fields):
        self.seq += 1
        msg = {"v": 2, "type": kind, "epoch": "s2", "session": self.session, "seq": self.seq, "seen_tick": self.sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return self.session, msg

    def apply(self, kind, **fields):
        acks, events = self.sim.step([self.cmd(kind, **fields)])
        return acks[0], events

    def claim_and_arm(self):
        assert self.apply("claim", seat="helm")[0]["reason"] == "claimed"
        assert self.apply("input")[0]["reason"] == "neutral"
        assert self.apply("arm")[0]["reason"] == "armed"


class AssistTests(unittest.TestCase):
    def test_goto_beacon_completes_within_envelope(self):
        h = SimHarness("flight_lab_02")
        h.claim_and_arm()
        ack, ev = h.apply("assist", mode="GOTO_TARGET", target_id="approach_beacon")
        self.assertEqual(ack["status"], "accepted")
        self.assertEqual(ev[0]["reason"], "assist_engaged")

        for _ in range(15_000):
            h.sim.step()
            if h.sim.finished:
                break
        snap = h.sim.snapshot()
        self.assertTrue(snap["finished"])
        self.assertEqual(snap["outcome"], "COMPLETE")
        self.assertLessEqual(snap["range_m"], 25.0)
        self.assertLess(snap["speed_mps"], 0.5)
        # Dynamic mass depleted smoothly and remains strictly less than initial 1,000 kg
        self.assertLess(snap["mass_kg"], 1000.0)
        self.assertGreater(snap["main_fuel_kg"], 40.0)

    def test_kill_velocity_and_manual_takeover_and_cut_priority(self):
        h = SimHarness("flight_lab_02")
        h.claim_and_arm()
        h.sim.motion.velocity = (12.0, -3.0, 0.0)
        ack, _ = h.apply("assist", mode="KILL_VELOCITY", target_id=None)
        self.assertEqual(ack["status"], "accepted")
        for _ in range(30):
            h.sim.step()
        self.assertEqual(h.sim.assist.mode, "KILL_VELOCITY")

        # Manual axis input overrides assist cleanly within the same boundary
        ack, ev = h.apply("input", throttle=0.0, translation=[0.0, 1.0, 0.0], rate=[0.0, 0.0, 0.0])
        self.assertEqual(ack["status"], "accepted")
        self.assertEqual(h.sim.assist.mode, "MANUAL")
        self.assertTrue(any(e["reason"] == "manual_takeover" for e in ev))

        # Same-tick cut beats assist command
        acks, ev = h.sim.step([h.cmd("assist", mode="HOLD_ATTITUDE", target_id=None), h.cmd("cut")])
        self.assertEqual([a["status"] for a in acks], ["superseded", "accepted"])
        self.assertEqual(h.sim.assist.mode, "MANUAL")
        self.assertFalse(h.sim.pilot.armed)
        self.assertEqual(h.sim.delivered, 0.0)

    def test_assist_faults_on_insufficient_fuel_and_target_lost(self):
        h = SimHarness("flight_lab_02")
        h.claim_and_arm()
        h.sim.motion.velocity = (500.0, 0.0, 0.0)
        h.sim.systems.main_fuel_kg = 1.0
        _, ev = h.apply("assist", mode="KILL_VELOCITY", target_id=None)
        self.assertTrue(any(e["reason"] == "assist_fault" and e["detail"] == "insufficient_fuel" for e in ev))
        self.assertFalse(h.sim.pilot.armed)

        h2 = SimHarness("flight_lab_02")
        h2.claim_and_arm()
        ack, _ = h2.apply("assist", mode="GOTO_TARGET", target_id="missing_beacon")
        self.assertEqual(ack["status"], "denied")
        self.assertEqual(ack["reason"], "target_lost")
