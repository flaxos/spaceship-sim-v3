import unittest

from flight_lab.sensors import SensorSuite
from flight_lab.simulation import Simulation
from flight_lab.systems import ShipSystems


class RendezvousAndDecoysTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_hill_orbital_dock_align_reaches_orbiting_berth_corridor_and_soft_capture(self):
        sim = Simulation("orbital_skirmish_01", epoch="dock13", solo_mode=True)
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])
        sim.step([self._cmd(sim, "h", 4, "assist", mode="DOCK_ALIGN", target_id="ceres_orbit_hub")])
        for _ in range(9000):
            sim.step()
            if sim.snapshot()["dock_state"] == "SOFT_CAPTURE":
                break
        snap = sim.snapshot()
        self.assertEqual(snap["dock_state"], "SOFT_CAPTURE")
        self.assertTrue(snap["dock_metrics"]["corridor_ok"])
        self.assertLessEqual(snap["range_m"], 5.0)
        self.assertLess(snap["speed_mps"], 0.35)

        acks, _ = sim.step([self._cmd(sim, "h", 5, "dock_latch")])
        self.assertEqual((acks[0]["status"], acks[0]["reason"]), ("accepted", "dock_latch"))
        latched = sim.snapshot()
        self.assertEqual(latched["dock_state"], "HARD_LATCH")
        m_fuel, r_fuel = latched["main_fuel_kg"], latched["rcs_fuel_kg"]
        for _ in range(60):
            sim.step()
        after = sim.snapshot()
        self.assertEqual((after["main_fuel_kg"], after["rcs_fuel_kg"]), (m_fuel, r_fuel))

    def test_goto_target_static_beacon_in_soi_compensates_gravity(self):
        sim = Simulation("sector_01", epoch="goto13", hull_id="corvette_escort", solo_mode=True)
        # Position inside ceres_rock SOI (24 km, g ~ 2.78 m/s^2 < 10 m/s^2 corvette drive) where static ceres_relay has zero velocity
        src = sim.gravity_sources[0]
        sim.ships["lab_ship"].motion.position = (src.position_m[0] + 24_000.0, src.position_m[1] - 450.0, 0.0)
        sim.ships["lab_ship"].motion.velocity = (0.0, 0.0, 0.0)
        relay = sim._find_contact("ceres_relay")
        relay["position_m"] = [src.position_m[0] + 24_000.0, src.position_m[1], 0.0]
        relay["velocity_mps"] = [0.0, 0.0, 0.0]
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "h", 2, "select_berth", berth_id="ceres_relay")])
        sim.step([self._cmd(sim, "h", 3, "input")])
        sim.step([self._cmd(sim, "h", 4, "arm")])
        sim.step([self._cmd(sim, "h", 5, "assist", mode="GOTO_TARGET", target_id="ceres_relay")])
        for _ in range(5400):
            sim.step()
            if sim.snapshot()["assist_phase"] == "HOLD":
                break
        snap = sim.snapshot()
        self.assertEqual(snap["assist_phase"], "HOLD")
        self.assertLess(snap["range_m"], 25.0)
        self.assertLess(snap["speed_mps"], 0.5)

    def test_decoy_cm_degrades_track_to_coarse_pauses_engage_and_recovers(self):
        sensors = SensorSuite()
        sensors.set_mode("ACTIVE")
        sys_ok = ShipSystems()
        contacts = [{"id": "raider", "kind": "hostile", "hostile": True, "position_m": [2000.0, 0.0, 0.0], "velocity_mps": [0.0, 20.0, 0.0], "emission": 1.4}]
        tr_clean = sensors.update(1, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), sys_ok, contacts, countermeasures=())
        self.assertEqual(tr_clean["raider"]["lock_quality"], "LOCKED")
        self.assertEqual(tr_clean["raider"]["uncertainty_m"], 0.0)

        cms = [{"id": "cm_1", "owner_ship": "raider", "hostile": True, "position_m": [2040.0, 0.0, 0.0], "active": True}]
        tr_spoof = sensors.update(2, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), sys_ok, contacts, countermeasures=cms)
        self.assertEqual(tr_spoof["raider"]["lock_quality"], "COARSE")
        self.assertGreaterEqual(tr_spoof["raider"]["uncertainty_m"], 75.0)

        # End-to-end orbital skirmish sees coarse_lock_hold during flare window then recovers for VICTORY
        sim = Simulation("orbital_skirmish_01", epoch="spoof13", solo_mode=True)
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm"), self._cmd(sim, "h", 2, "claim", seat="ops"), self._cmd(sim, "h", 3, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
        sim.step([self._cmd(sim, "h", 4, "input")])
        sim.step([self._cmd(sim, "h", 5, "arm")])
        sim.step([self._cmd(sim, "h", 6, "assist", mode="ALIGN_TARGET", target_id="raider_corsair"), self._cmd(sim, "h", 7, "ops", action="set_policy", params={"policy": "ENGAGE_AUTHORIZED", "target_id": "raider_corsair"})])
        saw_hold = False
        for _ in range(900):
            sim.step()
            if sim.snapshot().get("policy_status") == "coarse_lock_hold":
                saw_hold = True
            if sim.finished:
                break
        self.assertTrue(saw_hold)
        self.assertEqual(sim.outcome, "VICTORY")
