import copy
import unittest

from flight_lab.ai import step_npc_contact
from flight_lab.motion import ZERO, norm, sub
from flight_lab.policy import CommandPolicy
from flight_lab.scenarios import load_scenario, validate_manifest
from flight_lab.sensors import SensorSuite
from flight_lab.simulation import Simulation
from flight_lab.systems import ShipSystems


class AIAndOrbitalSkirmishTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_orbital_skirmish_manifest_and_schema_validation(self):
        m = load_scenario("orbital_skirmish_01")
        self.assertEqual(m["scenario_id"], "orbital_skirmish_01")
        by_id = {c["id"]: c for c in m["contacts"]}
        self.assertTrue(by_id["ceres_orbit_hub"]["gravity_bound"])
        self.assertEqual(by_id["escort_wingman"]["ai_profile"], "escort_friendly")
        self.assertEqual(by_id["raider_corsair"]["ai_profile"], "raider_expanse")

        bad_ai = copy.deepcopy(m)
        bad_ai["contacts"][1]["ai_profile"] = "magic_turret"
        with self.assertRaisesRegex(ValueError, "ai_profile"):
            validate_manifest(bad_ai)

        bad_gb = copy.deepcopy(m)
        bad_gb["contacts"][0]["gravity_bound"] = "yes"
        with self.assertRaisesRegex(ValueError, "gravity_bound"):
            validate_manifest(bad_gb)

    def test_gravity_bound_station_orbits_and_berth_velocity_sync(self):
        sim = Simulation("orbital_skirmish_01", epoch="orb12", solo_mode=True)
        hub = sim._find_contact("ceres_orbit_hub")
        v0 = list(hub["velocity_mps"])
        for _ in range(600):  # 10 s along circular Ceres orbit
            sim.step()
        r = norm(tuple(hub["position_m"]))
        self.assertAlmostEqual(r, 18_000.0, delta=35.0)
        self.assertNotAlmostEqual(hub["velocity_mps"][0], v0[0], delta=5.0)
        self.assertEqual(sim.primary_ship.docking.berth.position_m, tuple(hub["position_m"]))
        self.assertEqual(sim.primary_ship.docking.berth.velocity_mps, tuple(hub["velocity_mps"]))
        # Escort wingman maintains orbital formation near primary ship
        escort = sim._find_contact("escort_wingman")
        self.assertLess(norm(sub(tuple(escort["position_m"]), sim.motion.position)), 750.0)

    def test_raider_expanse_evades_closing_slug_deploys_cm_and_degrades_on_hit(self):
        sim = Simulation("orbital_skirmish_01", epoch="ev12", solo_mode=True)
        raider = sim._find_contact("raider_corsair")
        # Inject an active player railgun slug on intercept course (within 0.45s, ~15m miss)
        r_pos = tuple(raider["position_m"])
        r_vel = tuple(raider["velocity_mps"])
        sim.projectiles.append({
            "id": "slug_probe",
            "owner_ship": "lab_ship",
            "faction": "alpha",
            "position_m": [r_pos[0] - 2400.0, r_pos[1], r_pos[2]],
            "velocity_mps": [6000.0 + r_vel[0], r_vel[1], r_vel[2]],
            "ttl": 90,
            "damage": 0.65,
            "active": True,
        })
        acc_ev, fwd, deploy_cm, _ = step_npc_contact(
            raider, tuple(sim.ships.values()), sim.contacts, sim.projectiles, sim.gravity_sources, 1.0 / 60.0, 1,
        )
        self.assertGreater(norm(acc_ev), 1.5)
        self.assertTrue(deploy_cm)
        self.assertIsNotNone(fwd)

        _, events = sim.step()
        self.assertTrue(any(ev.get("reason") == "cm_deployed" for ev in events))
        self.assertEqual(raider["cm_ammo"], 3)
        self.assertTrue(any(cm.get("hostile") is True for cm in sim.countermeasures))

        # Verify hostile NPC decoy flares never spoof enemy salvos on behalf of player PD
        pol = CommandPolicy()
        salvos = [{"id": "s_hostile", "position_m": list(sim.motion.position), "active": True}]
        _, p_evs, _ = pol.step(1.0 / 60.0, sim.motion, ShipSystems(), SensorSuite(), {}, salvos, sim.countermeasures)
        self.assertFalse(any(e.get("reason") == "cm_spoof" for e in p_evs))
        self.assertTrue(salvos[0]["active"])

        # Destroying both drives on raider leaves AI drive acceleration zeroed cleanly
        raider["subsystems"].node("drive_a").status = "DESTROYED"
        raider["subsystems"].node("drive_b").status = "DESTROYED"
        sim.projectiles.clear()
        acc_dead, _, _, _ = step_npc_contact(
            raider, tuple(sim.ships.values()), sim.contacts, sim.projectiles, sim.gravity_sources, 1.0 / 60.0, 2,
        )
        self.assertEqual(acc_dead, ZERO)

    def test_escort_friendly_intercepts_salvo_and_degrades_when_pd_destroyed(self):
        sim = Simulation("orbital_skirmish_01", epoch="esc12", solo_mode=True)
        escort = sim._find_contact("escort_wingman")
        ep = escort["position_m"]
        sim.primary_ship.salvos.append({
            "id": "salvo_in_1",
            "position_m": [ep[0] + 550.0, ep[1], ep[2]],
            "velocity_mps": [0.0, 0.0, 0.0],
            "gravity_bound": True,
            "active": True,
        })
        _, evs = sim.step()
        self.assertTrue(any(ev.get("reason") == "escort_pd_intercept" for ev in evs))
        self.assertEqual(escort["pd_ammo"], 15)
        self.assertEqual(sim.primary_ship.salvos, [])

        # Knock out escort PD turret -> next close salvo is no longer intercepted
        escort["subsystems"].node("pd_turret").status = "DESTROYED"
        escort["ai_pd_cooldown"] = 0
        sim.primary_ship.salvos.append({
            "id": "salvo_in_2",
            "position_m": [escort["position_m"][0] + 550.0, escort["position_m"][1], escort["position_m"][2]],
            "velocity_mps": list(escort["velocity_mps"]),
            "gravity_bound": True,
            "active": True,
        })
        _, evs2 = sim.step()
        self.assertFalse(any(ev.get("reason") == "escort_pd_intercept" for ev in evs2))
        self.assertEqual(len(sim.primary_ship.salvos), 1)

    def test_orbital_skirmish_continuous_checkpoint_parity(self):
        sim = Simulation("orbital_skirmish_01", epoch="ckpt12", solo_mode=True)
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])
        sim.step([self._cmd(sim, "h", 4, "assist", mode="ORBIT_HOLD", target_id="ceres_rock")])
        for _ in range(120):
            sim.step()
        ckpt = sim.export_checkpoint(continuous=True)
        resumed = Simulation.from_checkpoint(ckpt, epoch="ckpt12", resume_armed=True)
        for _ in range(60):
            sim.step()
            resumed.step()
        self.assertEqual(sim.motion.position, resumed.motion.position)
        self.assertEqual(sim.motion.velocity, resumed.motion.velocity)
        for cid in ("ceres_orbit_hub", "escort_wingman", "raider_corsair"):
            self.assertEqual(sim._find_contact(cid)["position_m"], resumed._find_contact(cid)["position_m"])
            self.assertEqual(sim._find_contact(cid)["velocity_mps"], resumed._find_contact(cid)["velocity_mps"])
            self.assertEqual(sim._find_contact(cid)["forward_world"], resumed._find_contact(cid)["forward_world"])
