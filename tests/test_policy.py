import unittest

from flight_lab.simulation import Simulation


class PolicyTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_ops_seat_scoping_defend_engage_evade_and_victory(self):
        sim = Simulation("encounter_01", epoch="enc", solo_mode=False)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "e", 1, "claim", seat="engineering"),
            self._cmd(sim, "o", 1, "claim", seat="ops"),
        ])
        # Cross-seat denial: Helm cannot set ops policy, Ops cannot fire helm drive
        acks, _ = sim.step([
            self._cmd(sim, "h", 2, "ops", action="set_policy", params={"policy": "DEFEND_POINT"}),
            self._cmd(sim, "o", 2, "arm"),
        ])
        self.assertEqual([a["reason"] for a in acks], ["wrong_seat", "wrong_seat"])

        # Arm Helm & enable ACTIVE sensors + ENGAGE_AUTHORIZED
        sim.step([self._cmd(sim, "h", 3, "input")])
        sim.step([self._cmd(sim, "h", 4, "arm")])

        # SILENT_COAST forces PASSIVE sensors
        sim.step([self._cmd(sim, "o", 3, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
        sim.step([self._cmd(sim, "o", 4, "ops", action="set_policy", params={"policy": "SILENT_COAST"})])
        self.assertEqual(sim.sensors.mode, "PASSIVE")

        # EVADE_INCOMING produces lateral RCS jink when incoming salvo is close
        sim.salvos.append({"id": "salvo_test", "position_m": [400.0, 0.0, 0.0], "velocity_mps": [-100.0, 0.0, 0.0], "active": True})
        sim.step([self._cmd(sim, "o", 5, "ops", action="set_policy", params={"policy": "EVADE_INCOMING"})])
        self.assertGreater(sum(abs(x) for x in sim.rcs_force), 0.0)

        # DEFEND_POINT intercepts incoming salvo
        sim.step([self._cmd(sim, "o", 6, "ops", action="set_policy", params={"policy": "DEFEND_POINT"})])
        self.assertEqual(sim.policy.intercepts, 1)

        # ACTIVE + ENGAGE_AUTHORIZED neutralizes corsair_01 -> VICTORY
        sim.step([self._cmd(sim, "o", 7, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
        acks, _ = sim.step([self._cmd(sim, "o", 8, "ops", action="set_policy", params={"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_01"})])
        self.assertEqual(acks[0]["status"], "accepted")
        for _ in range(200):
            sim.step()
            if sim.finished:
                break
        snap = sim.snapshot()
        self.assertTrue(snap["finished"])
        self.assertEqual(snap["outcome"], "VICTORY")
        self.assertEqual(snap["policy_authorizer"], "o")
