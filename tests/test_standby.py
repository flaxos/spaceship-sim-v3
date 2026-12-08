import unittest

from flight_lab.simulation import Simulation


class StandbyTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_thermal_safe_standby_cools_auto_resets_and_yields_to_human(self):
        sim = Simulation("last_berth_01", epoch="sby1", solo_mode=False)
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])

        # Helm sets THERMAL_SAFE while Engineering seat is open
        acks, ev = sim.step([self._cmd(sim, "h", 4, "eng_policy", policy="THERMAL_SAFE")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["eng_policy"], "THERMAL_SAFE")

        # Retract radiators and inject a hot thermal trip spike
        sim.systems.set_radiator_deploy(False)
        sim.systems.drive_temp_k = 860.0
        sim.systems.thermal_trip = True
        saw_auto_reset = False
        for _ in range(3600):
            _, sev = sim.step()
            s = sim.snapshot()
            self.assertTrue(s["radiator_deployed"])
            if s["radiator_mode"] == "COOL_PURGE" and s["drive_temp_k"] >= s["t_warn_k"] + 50.0:
                self.assertLess(s["reactor_cap"], 0.80)
            if not s["thermal_trip"]:
                saw_auto_reset = True
                break
        self.assertTrue(saw_auto_reset, f"THERMAL_SAFE did not cool & reset drive: temp={sim.systems.drive_temp_k}")

        # Human Engineering claim yields standby to MANUAL with alert + event
        _, ev = sim.step([self._cmd(sim, "e", 1, "claim", seat="engineering")])
        snap = sim.snapshot()
        self.assertEqual(snap["eng_policy"], "MANUAL")
        self.assertTrue(any(e["reason"] == "eng_standby_yielded" for e in ev))

        # Now Helm cannot overwrite Engineering standby while human owns Engineering
        acks, _ = sim.step([self._cmd(sim, "h", 5, "eng_policy", policy="COMBAT_POWER")])
        self.assertEqual(acks[0]["reason"], "wrong_seat")

    def test_combat_power_silent_soak_vent_and_safe_limp(self):
        sim = Simulation("encounter_01", epoch="sby2", solo_mode=False)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "o", 1, "claim", seat="ops"),
        ])
        sim.step([self._cmd(sim, "h", 2, "eng_policy", policy="COMBAT_POWER")])
        sim.step([self._cmd(sim, "o", 2, "ops", action="set_policy", params={"policy": "DEFEND_POINT"})])
        sim.step()
        snap = sim.snapshot()
        self.assertGreaterEqual(snap["bus_split"]["pd"], 0.22 - 1e-6)
        self.assertGreaterEqual(snap["bus_split"]["sensors"], 0.12 - 1e-6)

        # SILENT_SOAK retracts radiators, warns at 85%, and emergency vents at 97%
        sim.step([self._cmd(sim, "h", 3, "eng_policy", policy="SILENT_SOAK")])
        sim.step()
        self.assertFalse(sim.snapshot()["radiator_deployed"])
        sim.systems.heatsink_temp_k = 0.86 * sim.systems.heatsink_max_k
        _, ev_warn = sim.step()
        self.assertTrue(any(e["reason"] == "heat_soak_warning" for e in ev_warn))

        sim.systems.heatsink_temp_k = 0.98 * sim.systems.heatsink_max_k
        _, ev_vent = sim.step()
        self.assertTrue(any(e["reason"] == "standby_emergency_vent" for e in ev_vent))
        self.assertTrue(sim.snapshot()["radiator_deployed"])

        # SAFE_LIMP isolates hot/degraded drive bank while keeping DRIVE_PRIORITY cooling
        sim.systems.banks["b"].status = "DEGRADED"
        sim.systems.banks["b"].heat_multiplier = 1.75
        sim.systems.drive_temp_k = sim.systems.t_warn_k - 30.0
        sim.step([self._cmd(sim, "h", 4, "eng_policy", policy="SAFE_LIMP")])
        sim.step()
        limp = sim.snapshot()
        self.assertEqual(limp["banks"]["b"]["status"], "ISOLATED")
        self.assertEqual(limp["radiator_mode"], "DRIVE_PRIORITY")
