import unittest

from flight_lab.simulation import Simulation


class SubsystemTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_radiator_retraction_stealth_vs_heatsink_trip(self):
        sim = Simulation("expanse_transit_01", epoch="rad1")
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm"), self._cmd(sim, "e", 1, "claim", seat="engineering")])
        ir_deployed = sim.snapshot()["ir_signature_kw"]
        detect_deployed = sim.sensors.own_ir_detect_range_m(sim.systems, 0.0)

        sim.step([self._cmd(sim, "e", 2, "engineering", action="radiator_deploy", params={"deployed": False})])
        snap_ret = sim.snapshot()
        self.assertFalse(snap_ret["radiator_deployed"])
        self.assertLess(snap_ret["ir_signature_kw"], ir_deployed)
        self.assertLess(sim.sensors.own_ir_detect_range_m(sim.systems, 0.0), detect_deployed)

        # High burn while retracted fills internal heatsink until heat_soak_trip latches
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])
        saw_trip = False
        for idx in range(4, 3000):
            sim.step([self._cmd(sim, "h", idx, "input", throttle=1.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
            if "heat_soak_trip" in sim.snapshot()["reasons"]:
                saw_trip = True
                break
        self.assertTrue(saw_trip)
        # Cannot reset while heatsink exceeds reset threshold
        acks, _ = sim.step([self._cmd(sim, "e", 3, "engineering", action="breaker", params={"target": "drive", "state": "reset"})])
        self.assertEqual(acks[0]["reason"], "drive_too_hot")

        # Deploy radiators to vent & recover
        sim.step([self._cmd(sim, "e", 4, "engineering", action="radiator_deploy", params={"deployed": True})])
        for _ in range(3600):
            sim.step()
            if sim.systems.heatsink_temp_k <= sim.systems.heatsink_reset_k and sim.systems.drive_temp_k <= sim.systems.t_reset_k:
                break
        acks, _ = sim.step([self._cmd(sim, "e", 5, "engineering", action="breaker", params={"target": "drive", "state": "reset"})])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertFalse(sim.snapshot()["thermal_trip"])

    def test_symmetric_subsystem_mission_kill_cm_and_no_hp(self):
        sim = Simulation("encounter_01", epoch="sub1", solo_mode=False)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "e", 1, "claim", seat="engineering"),
            self._cmd(sim, "o", 1, "claim", seat="ops"),
        ])
        snap = sim.snapshot()
        self.assertIn("subsystems", snap)
        self.assertNotIn("hp", snap)
        corsair = [c for c in sim.contacts if c["id"] == "corsair_01"][0]
        self.assertNotIn("hp", corsair)

        # Countermeasure launch spoofs an incoming salvo cleanly
        sim.salvos.append({"id": "s_cm", "position_m": [200.0, 0.0, 0.0], "velocity_mps": [-100.0, 0.0, 0.0], "active": True})
        acks, _ = sim.step([self._cmd(sim, "o", 2, "ops", action="launch_countermeasure", params={})])
        self.assertEqual(acks[0]["status"], "accepted")
        for _ in range(5):
            sim.step()
        self.assertEqual(sim.policy.intercepts, 1)
        self.assertEqual(sim.snapshot()["cm_ammo"], 7)

        # Salvo hitting player ship degrades deterministic subsystem rather than hardcoded fixed -0.30
        sim.salvos.append({"id": "s_hit", "position_m": [20.0, 0.0, 0.0], "velocity_mps": [-50.0, 0.0, 0.0], "active": True})
        sim.step()
        events = []
        sim._step_environment(events)
        # Re-check damage state updated cleanly
        sub_statuses = {k: v["status"] for k, v in sim.snapshot()["subsystems"].items()}
        self.assertTrue(any(st != "NOMINAL" for st in sub_statuses.values()))

        # ENGAGE_AUTHORIZED destroys enemy subsystems -> mission_kill -> VICTORY
        sim.step([self._cmd(sim, "o", 3, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
        sim.step([self._cmd(sim, "o", 4, "ops", action="set_policy", params={"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_01"})])
        for _ in range(240):
            sim.step()
            if sim.finished:
                break
        final = sim.snapshot()
        self.assertTrue(final["finished"])
        self.assertEqual(final["outcome"], "VICTORY")
        self.assertTrue(corsair["subsystems"].mission_kill())
