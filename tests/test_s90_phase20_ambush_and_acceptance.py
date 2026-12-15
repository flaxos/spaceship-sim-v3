"""Sprint 90 tests: Ceres Shadow Ambush (probe_ambush_01), Knife Fight probe loadout & Phase 20 acceptance gates."""
import json
import unittest

from flight_lab.hulls.schema import load_hull
from flight_lab.motion import norm, sub
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V2, invalid_command_reason


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **params):
    return session, dict(
        v=VERSION_V2, type=kind, epoch=sim.epoch, session=session, seq=seq, seen_tick=sim.tick, **params
    )


class S90Phase20AmbushAndAcceptanceTests(unittest.TestCase):
    def test_probe_ambush_01_asteroid_occlusion_cleared_by_flanking_probe_and_wire_budget(self) -> None:
        sim = Simulation("probe_ambush_01", seed=90, epoch="s90_amb", solo_mode=True)
        sn0 = sim.snapshot()
        self.assertEqual(sn0["probe_ammo"], 4)
        self.assertEqual(sn0["ordnance_ammo"], 10)
        self.assertEqual(sn0["torpedo_ammo"], 8)
        self.assertEqual(sn0["railgun_ammo"], 24)

        # Verify zero 1:1 ship/asteroid overlap at spawn
        rock = sim.gravity_sources[0]
        for sh in sim.ships.values():
            r_hull = float(load_hull(sh.systems.hull_id)["geometry"]["bounding_radius_m"])
            dist = norm(sub(sh.motion.position, rock.position_m))
            self.assertGreater(dist, rock.radius_m + r_hull + 500.0)

        # Tick 1: ambush_raider_01 sits strictly inside ceres_ridge_rock blind shadow -> ZERO position leak!
        sim.step()
        tr_hidden = sim.snapshot()["tracks"].get("ambush_raider_01", {})
        self.assertTrue(tr_hidden.get("lost") or tr_hidden.get("occluded") or not tr_hidden)
        self.assertIsNone(tr_hidden.get("position_m"))

        # Claim ops, launch a flanking Recon Probe past asteroid's shoulder (+X/+Y)
        seq = 1
        sim.step([_cmd(sim, "tact", seq, "claim", seat="ops")])
        seq += 1
        ack, _ = sim.step([_cmd(sim, "tact", seq, "ops", action="launch_probe", params={"dir_world": [0.74, 0.67, 0.0]})])
        self.assertEqual(ack[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["probe_ammo"], 3)

        # Advance until flanking probe clears the asteroid shadow and uncovers ambush_raider_01!
        uncovered = False
        pulsed = False
        for tick_i in range(1500):
            sim.step()
            sn = sim.snapshot()
            if tick_i == 600 and not pulsed and sn.get("probes"):
                pulsed = True
                seq += 1
                sim.step([_cmd(sim, "tact", seq, "ops", action="pulse_probe", params={"probe_id": sn["probes"][0]["id"]})])
            tr = sn["tracks"].get("ambush_raider_01") or {}
            if tr and not tr.get("lost") and not tr.get("occluded") and tr.get("position_m") is not None:
                uncovered = True
                # Verify actual client wire snapshot (snapshot_for) with probes + tracks + gravity body <= 15,000 B!
                wire_sn = sim.snapshot_for("vanguard")
                raw_bytes = len(json.dumps(wire_sn, separators=(",", ":")).encode("utf-8"))
                self.assertLessEqual(raw_bytes, 15000)
                break
        self.assertTrue(uncovered, "Flanking Recon Probe must clear Ceres Ridge Asteroid shadow to expose ambush_raider_01")

        # Engage the uncovered raider with fire-control lock + 2x missile ripple + solo Align & Fire Rail!
        seq += 1
        sim.step([_cmd(sim, "tact", seq, "ops", action="designate", params={"target_id": "ambush_raider_01"})])
        for _ in range(240):
            sim.step()
            if sim.primary_ship.fc_state == "LOCKED":
                break
        self.assertEqual(sim.primary_ship.fc_state, "LOCKED")
        seq += 1
        ack_s, _ = sim.step([_cmd(sim, "tact", seq, "ops", action="launch_salvo", params={"target_id": "ambush_raider_01", "count": 2})])
        self.assertEqual(ack_s[0]["status"], "accepted")

    def test_knife_fight_01_equips_probes_and_full_weapons_preserving_opening_holds(self) -> None:
        sim = Simulation("knife_fight_01", seed=75, epoch="s90_kf", solo_mode=True)
        sn = sim.snapshot()
        self.assertEqual(sn["probe_ammo"], 4)
        self.assertEqual(sn["probe_ammo_cap"], 4)
        self.assertEqual(sn["ordnance_ammo"], 10)
        self.assertEqual(sn["torpedo_ammo"], 8)
        self.assertEqual(sn["railgun_ammo"], 24)
        raider = sim.ships["corsair_raider"]
        self.assertEqual(raider.watch_officers.designate_hold_until_tick, 180)
        self.assertEqual(raider.watch_officers.salvo_hold_until_tick, 720)

    def test_wire_params_accepts_probe_vec3_and_rejects_invalid_lists(self) -> None:
        base = {"v": VERSION_V2, "type": "ops", "epoch": "e1", "session": "s1", "seq": 1, "seen_tick": 0, "action": "launch_probe"}
        self.assertIsNone(invalid_command_reason({**base, "params": {"dir_world": [0.74, 0.67, 0.0]}}, VERSION_V2))
        self.assertIsNone(invalid_command_reason({**base, "params": {"point_m": [2400.0, 1200.0, 50.0]}}, VERSION_V2))
        self.assertIsNotNone(invalid_command_reason({**base, "params": {"dir_world": [float("nan"), 0.0, 0.0]}}, VERSION_V2))
        self.assertIsNotNone(invalid_command_reason({**base, "params": {"dir_world": [1.0, 2.0, 3.0, 4.0, 5.0]}}, VERSION_V2))


if __name__ == "__main__":
    unittest.main()
