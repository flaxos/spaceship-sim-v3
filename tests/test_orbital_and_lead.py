import unittest

from flight_lab.gravity import orbital_summary
from flight_lab.nl_bridge import translate_intent
from flight_lab.policy import RAILGUN_SLUG_SPEED_MPS, ballistic_lead_position, forward_boresight
from flight_lab.shipos import parse_line, parse_phrase
from flight_lab.simulation import Simulation


class OrbitalAndLeadTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_orbit_hold_enters_and_sustains_circular_orbit_and_faults_flat(self):
        # Flat patch cleanly faults ORBIT_HOLD -> no_gravity_source
        flat = Simulation("flight_lab_02", epoch="flat11", solo_mode=True)
        flat.step([self._cmd(flat, "h", 1, "claim", seat="helm")])
        flat.step([self._cmd(flat, "h", 2, "input")])
        flat.step([self._cmd(flat, "h", 3, "arm")])
        flat.step([self._cmd(flat, "h", 4, "assist", mode="ORBIT_HOLD", target_id=None)])
        self.assertEqual(flat.snapshot()["assist_fault"], "no_gravity_source")
        self.assertFalse(flat.snapshot()["armed"])

        # Belt sector: enter bound circular orbit around ceres_rock from sub-orbital tangential speed
        orb = Simulation("sector_01", epoch="orb11", solo_mode=True)
        src = orb.gravity_sources[0]
        # ceres_rock at (42000, 22000, 0); place ship 14 km away along -Y with off-circular tangent speed
        orb.ships["lab_ship"].motion.position = (src.position_m[0], src.position_m[1] - 14_000.0, 0.0)
        orb.ships["lab_ship"].motion.velocity = (180.0, 0.0, 0.0)
        orb.step([self._cmd(orb, "h", 1, "claim", seat="helm")])
        orb.step([self._cmd(orb, "h", 2, "input")])
        orb.step([self._cmd(orb, "h", 3, "arm")])
        acks, _ = orb.step([self._cmd(orb, "h", 4, "shipos", line="orbit ceres_rock")])
        self.assertEqual(acks[0]["status"], "accepted")

        for _ in range(2800):
            orb.step()
            if orb.primary_ship.assist.phase == "HOLD":
                break
        snap = orb.snapshot()
        summary = orbital_summary(orb.motion.position, orb.motion.velocity, src)
        self.assertIn(snap["assist_phase"], ("HOLD", "TRIM"))
        self.assertLess(summary["eccentricity"], 0.05)
        self.assertLess(summary["energy_j_kg"], 0.0)
        self.assertGreater(summary["periapsis_m"], src.radius_m * 1.35)

    def test_gravity_surface_collision_and_proximity_warning(self):
        sim = Simulation("sector_01", epoch="imp11", solo_mode=True)
        src = sim.gravity_sources[0]
        sim.ships["lab_ship"].motion.position = (src.position_m[0] + src.radius_m - 10.0, src.position_m[1], 0.0)
        sim.ships["lab_ship"].motion.velocity = (-60.0, 0.0, 0.0)
        _, events = sim.step()
        self.assertTrue(any(ev.get("reason") == "gravity_impact" for ev in events))
        self.assertGreater(sim.motion.position[0], src.position_m[0] + src.radius_m)
        self.assertGreater(sim.motion.velocity[0], 0.0)
        self.assertFalse(sim.primary_ship.pilot.armed)

    def test_ballistic_lead_hits_fast_transverse_target_via_align_target(self):
        sim = Simulation("encounter_01", epoch="lead11", solo_mode=True)
        c = sim.contacts[0]
        c["position_m"] = [2900.0, -300.0, 0.0]
        c["velocity_mps"] = [0.0, 220.0, 0.0]  # Fast transverse target (~0.49s slug flight -> ~107m > 55m hit radius!)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "h", 2, "claim", seat="ops"),
            self._cmd(sim, "h", 3, "ops", action="sensor_mode", params={"mode": "ACTIVE"}),
        ])
        sim.step([self._cmd(sim, "h", 4, "input")])
        sim.step([self._cmd(sim, "h", 5, "arm")])

        # Verify pure geometric vector differs materially (> 55m hit radius) from ballistic_lead_position
        lead_pos = ballistic_lead_position(sim.motion.position, sim.motion.velocity, tuple(c["position_m"]), tuple(c["velocity_mps"]), RAILGUN_SLUG_SPEED_MPS)
        self.assertGreater(lead_pos[1] - c["position_m"][1], 95.0)

        sim.step([
            self._cmd(sim, "h", 6, "assist", mode="ALIGN_TARGET", target_id="corsair_01"),
            self._cmd(sim, "h", 7, "ops", action="set_policy", params={"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_01"}),
        ])
        hit_events = []
        for _ in range(320):
            _, evs = sim.step()
            hit_events.extend(e for e in evs if e.get("reason") == "target_subsystem_hit")
            if hit_events:
                break
        self.assertTrue(hit_events, "Expected ballistic lead ALIGN_TARGET railgun burst to strike fast moving target")

    def test_shipos_orbit_command_and_phrase_compiler(self):
        kind, params, seat = parse_line("orbit ceres_rock")
        self.assertEqual((kind, params, seat), ("assist", {"mode": "ORBIT_HOLD", "target_id": "ceres_rock"}, "helm"))
        actions = parse_phrase("circularize around ceres_rock")
        self.assertEqual(actions[0]["params"], {"mode": "ORBIT_HOLD", "target_id": "ceres_rock"})
        sim = Simulation("sector_01", epoch="phr11", solo_mode=True)
        draft = translate_intent(1, "hold orbit", ["helm"], sim.systems)
        self.assertEqual(draft["actions"][0]["params"]["mode"], "ORBIT_HOLD")
