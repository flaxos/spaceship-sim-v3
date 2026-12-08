import unittest

from flight_lab.simulation import Simulation


class StationTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_crew_contention_cross_seat_denial_and_auth(self):
        sim = Simulation("last_berth_01", epoch="lb", solo_mode=False, join_token="sec123")
        # Auth required before claim
        acks, _ = sim.step([self._cmd(sim, "s_helm", 1, "claim", seat="helm")])
        self.assertEqual(acks[0]["reason"], "auth_required")
        acks, _ = sim.step([self._cmd(sim, "s_helm", 2, "auth", token="wrong")])
        self.assertEqual(acks[0]["reason"], "invalid_token")
        acks, _ = sim.step([
            self._cmd(sim, "s_helm", 3, "auth", token="sec123"),
            self._cmd(sim, "s_eng", 1, "auth", token="sec123"),
        ])
        self.assertEqual([a["status"] for a in acks], ["accepted", "accepted"])

        # Same-tick ordered auth + claim: auth(seq=1) authorizes claim(seq=2); claim before auth still fails
        acks, _ = sim.step([
            self._cmd(sim, "s_same_ok", 1, "auth", token="sec123"),
            self._cmd(sim, "s_same_ok", 2, "claim", seat="engineering"),
            self._cmd(sim, "s_same_bad", 1, "auth", token="wrong"),
            self._cmd(sim, "s_same_bad", 2, "claim", seat="engineering"),
        ])
        self.assertEqual([a["reason"] for a in acks], ["authenticated", "claimed", "invalid_token", "auth_required"])
        sim.step(disconnected=["s_same_ok"])

        # Exclusive claims + crew separation
        acks, _ = sim.step([
            self._cmd(sim, "s_helm", 4, "claim", seat="helm"),
            self._cmd(sim, "s_eng", 2, "claim", seat="helm"),
            self._cmd(sim, "s_helm", 5, "claim", seat="engineering"),
            self._cmd(sim, "s_eng", 3, "claim", seat="engineering"),
        ])
        self.assertEqual([a["reason"] for a in acks], ["claimed", "occupied", "already_seated", "claimed"])

        # Cross-seat commands denied
        acks, _ = sim.step([
            self._cmd(sim, "s_eng", 4, "input", throttle=1.0),
            self._cmd(sim, "s_helm", 6, "engineering", action="reactor_cap", params={"fraction": 0.5}),
        ])
        self.assertEqual([a["reason"] for a in acks], ["wrong_seat", "wrong_seat"])

        # Engineering cap directly changes Helm's available output in shared truth
        acks, ev = sim.step([self._cmd(sim, "s_eng", 5, "engineering", action="reactor_cap", params={"fraction": 0.4})])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertTrue(any(e["reason"] == "engineering_change" for e in ev))
        self.assertAlmostEqual(sim.snapshot()["reactor_cap"], 0.4)
        self.assertLess(sim.snapshot()["available"], 0.5)

        # Disconnect vacates seat; reconnect starts unassigned
        _, ev = sim.step(disconnected=["s_eng"])
        self.assertIsNone(sim.snapshot()["seat_owners"]["engineering"])
        self.assertTrue(any(e["reason"] == "disconnect" and e["seat"] == "engineering" for e in ev))

    def test_handoff_offer_accept_cuts_helm_and_solo_switch(self):
        sim = Simulation("last_berth_01", epoch="h", solo_mode=False)
        sim.step([self._cmd(sim, "p1", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "p1", 2, "input")])
        sim.step([self._cmd(sim, "p1", 3, "arm")])
        sim.step([self._cmd(sim, "p1", 4, "input", throttle=0.5)])
        self.assertTrue(sim.pilot.armed)

        acks, _ = sim.step([self._cmd(sim, "p1", 5, "handoff_offer", seat="helm", to_session="p2")])
        self.assertEqual(acks[0]["reason"], "handoff_offered")
        acks, _ = sim.step([self._cmd(sim, "p2", 1, "handoff_accept", seat="helm")])
        self.assertEqual(acks[0]["reason"], "handoff_accepted")
        self.assertEqual(sim.owner, "p2")
        self.assertFalse(sim.pilot.armed)
        self.assertEqual(sim.delivered, 0.0)
