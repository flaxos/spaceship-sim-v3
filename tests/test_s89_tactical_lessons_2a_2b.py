"""Sprint 89 tests: Spotlight-guided low-text Tactical Lesson 2A & Live-Fire Weapons Range Lesson 2B."""
import json
import unittest

from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V2


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **params):
    return session, dict(
        v=VERSION_V2, type=kind, epoch=sim.epoch, session=session, seq=seq, seen_tick=sim.tick, **params
    )


class S89TacticalLessons2A2BTests(unittest.TestCase):
    def test_lesson_2a_coach_payload_and_real_cic_button_progression(self) -> None:
        sim = Simulation("tactical_lesson_01", seed=84, epoch="s89_2a", solo_mode=True)
        sn0 = sim.snapshot()
        coach0 = sn0["tactical"]["coach"]
        self.assertEqual(coach0["lesson_id"], "tactical_lesson_01")
        self.assertEqual(coach0["spotlight"], "btn:claim")
        self.assertLessEqual(len(coach0["body"]), 180)
        self.assertTrue(coach0["why"])

        # Claim tactical watch -> spotlight moves to 3D own ship
        seq = 1
        ack, _ = sim.step([_cmd(sim, "cadet", seq, "claim", seat="tactical")])
        self.assertEqual(ack[0]["status"], "accepted")
        coach1 = sim.snapshot()["tactical"]["coach"]
        self.assertEqual(coach1["spotlight"], "3d:own")

        # Advance step 1 -> 2, wait for thermal flare, verify probe spotlight & real probe launch
        seq += 1
        sim.step([_cmd(sim, "cadet", seq, "tactical", action="check_in", serial=sim.snapshot()["tactical"]["serial"])])
        for _ in range(20):
            sim.step()
        sn2 = sim.snapshot()
        self.assertTrue(sn2.get("thermal_flares"))
        self.assertEqual(sn2["tactical"]["coach"]["spotlight"], "btn:probe")

        # Launch a real Recon Probe toward the flare directly from tactical seat!
        fl_id = sn2["thermal_flares"][0]["id"]
        seq += 1
        ack_p, _ = sim.step([_cmd(sim, "cadet", seq, "ops", action="launch_probe", params={"flare_id": fl_id})])
        self.assertEqual(ack_p[0]["status"], "accepted")
        self.assertTrue(sim.operation.results["probed_flare"])
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "3d:vesper_freighter")

        # Identify Freighter Vesper -> Step 3
        seq += 1
        sim.step([_cmd(sim, "cadet", seq, "tactical", action="pick_vesper", serial=sim.snapshot()["tactical"]["serial"])])
        self.assertEqual(sim.snapshot()["tactical"]["step"], 3)
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "btn:ping")

        # Use real LIDAR Ping + Designate Lock buttons directly -> advances Step 3 -> Step 4 automatically!
        seq += 1
        ack_ping, _ = sim.step([_cmd(sim, "cadet", seq, "ops", action="sensor_ping", params={})])
        self.assertEqual(ack_ping[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "btn:lock")
        seq += 1
        ack_lock, _ = sim.step([_cmd(sim, "cadet", seq, "ops", action="designate", params={"target_id": "drone_target_alpha"})])
        self.assertEqual(ack_lock[0]["status"], "accepted")
        for _ in range(180):
            sim.step()
            if sim.snapshot()["tactical"]["step"] == 4:
                break
        self.assertEqual(sim.snapshot()["tactical"]["step"], 4)
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "btn:pdc_mode")

        # Click real PDC: Intercept button directly -> automatically advances Step 4 -> Step 5!
        seq += 1
        ack_pdc, _ = sim.step([_cmd(sim, "cadet", seq, "ops", action="set_pdc_mode", params={"mode": "INTERCEPT"})])
        self.assertEqual(ack_pdc[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["tactical"]["step"], 5)
        self.assertTrue(sim.operation.results["armed_defence"])

        # Start threat pass & let real Countermeasure Decoy or PDC resolve -> QUALIFIED
        seq += 1
        sim.step([_cmd(sim, "cadet", seq, "tactical", action="start_threat_pass", serial=sim.snapshot()["tactical"]["serial"])])
        self.assertEqual(sim.snapshot()["tactical"]["step"], 6)
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "btn:decoy")
        for _ in range(900):
            sim.step()
            if sim.finished:
                break
        self.assertTrue(sim.finished)
        self.assertEqual(sim.outcome, "QUALIFIED")
        self.assertIn("COMPLETE", sim.snapshot()["tactical"]["coach"]["headline"])

    def test_lesson_2b_live_fire_weapons_range_zero_helm_and_save_reload(self) -> None:
        sim = Simulation("tactical_weapons_01", seed=89, epoch="s89_2b", solo_mode=True)
        sn0 = sim.snapshot()
        self.assertEqual(sn0["enabled_seats"], ["tactical"])
        self.assertTrue(sn0.get("unlimited_rcs", False))
        self.assertEqual(sn0["tactical"]["coach"]["lesson_id"], "tactical_weapons_01")
        self.assertEqual(sn0["tactical"]["coach"]["spotlight"], "btn:claim")
        start_x = sim.primary_ship.motion.position[0]

        # Helm claim denied; Tactical claim accepted
        seq = 1
        ack_h, _ = sim.step([_cmd(sim, "gunner", seq, "claim", seat="helm")])
        self.assertEqual(ack_h[0]["status"], "denied")
        seq += 1
        ack_t, _ = sim.step([_cmd(sim, "gunner", seq, "claim", seat="tactical")])
        self.assertEqual(ack_t[0]["status"], "accepted")
        for _ in range(90):
            sim.step()
        self.assertGreater(sim.primary_ship.motion.position[0], start_x + 10.0)
        self.assertIsNone(sim.snapshot()["seat_owners"].get("helm"))

        # Beat 1: Real Designate Lock on drone_bravo + DRV subsystem aim -> advances to Beat 2
        self.assertEqual(sim.snapshot()["tactical"]["step"], 1)
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "btn:lock")
        seq += 1
        ack_l, _ = sim.step([_cmd(sim, "gunner", seq, "ops", action="designate", params={"target_id": "drone_bravo"})])
        self.assertEqual(ack_l[0]["status"], "accepted")
        for _ in range(180):
            sim.step()
            if sim.primary_ship.fc_state == "LOCKED":
                break
        self.assertEqual(sim.primary_ship.fc_state, "LOCKED")
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "btn:sub_drive_a")
        seq += 1
        ack_sub, _ = sim.step([_cmd(sim, "gunner", seq, "ops", action="target_subsystem", params={"subsystem": "drive_a"})])
        self.assertEqual(ack_sub[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["tactical"]["step"], 2)
        self.assertTrue(sim.operation.results["locked_drive_aim"])

        # Beat 2: Fire real 2x Missile Ripple -> hits drone_bravo -> advances to Beat 3
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "btn:salvo")
        seq += 1
        ack_salvo, _ = sim.step([_cmd(sim, "gunner", seq, "ops", action="launch_salvo", params={"target_id": "drone_bravo", "count": 2})])
        self.assertEqual(ack_salvo[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "3d:drone_bravo")
        for _ in range(900):
            sim.step()
            if sim.snapshot()["tactical"]["step"] == 3:
                break
        self.assertEqual(sim.snapshot()["tactical"]["step"], 3)
        self.assertTrue(sim.operation.results["missile_ripple_hit"])

        # Beat 3: Launch real Heavy Torpedo at hulk_charlie -> hits -> advances to Beat 4
        self.assertEqual(sim.snapshot()["tactical"]["coach"]["spotlight"], "btn:torp")
        seq += 1
        ack_torp, _ = sim.step([_cmd(sim, "gunner", seq, "ops", action="launch_torpedo", params={"target_id": "hulk_charlie"})])
        self.assertEqual(ack_torp[0]["status"], "accepted")
        for _ in range(1200):
            sim.step()
            if sim.snapshot()["tactical"]["step"] == 4:
                break
        self.assertEqual(sim.snapshot()["tactical"]["step"], 4)
        self.assertTrue(sim.operation.results["torpedo_hit"])

        # Save / reload round-trip cleanly mid-lesson (Beat 4)!
        ckpt = json.loads(json.dumps(sim.export_checkpoint(continuous=True)))
        sim2 = Simulation.from_checkpoint(ckpt, solo_mode=True, epoch="s89_2b_reload")
        self.assertEqual(sim2.snapshot()["tactical"]["step"], 4)
        self.assertTrue(sim2.operation.results["torpedo_hit"])

        # Reclaim tactical watch on restored sim, aim Reactor, click Align & Fire Rail!
        seq2 = 1
        ack_c2, _ = sim2.step([_cmd(sim2, "gunner", seq2, "claim", seat="tactical")])
        self.assertEqual(ack_c2[0]["status"], "accepted")
        self.assertEqual(sim2.snapshot()["tactical"]["coach"]["spotlight"], "btn:sub_reactor")
        seq2 += 1
        sim2.step([_cmd(sim2, "gunner", seq2, "ops", action="target_subsystem", params={"subsystem": "reactor"})])
        self.assertEqual(sim2.snapshot()["tactical"]["coach"]["spotlight"], "btn:rail_align")

        rail_tgt = sim2.operation._active_rail_target(sim2)
        seq2 += 1
        ack_ra, _ = sim2.step([_cmd(sim2, "gunner", seq2, "ops", action="request_rail_align", params={"target_id": rail_tgt, "auto_fire": True})])
        self.assertEqual(ack_ra[0]["status"], "accepted")
        self.assertEqual(sim2.primary_ship.rail_align_request["mode"], "AUTO_SLEW")
        for _ in range(900):
            sim2.step()
            if sim2.snapshot()["tactical"]["step"] == 5:
                break
        self.assertEqual(sim2.snapshot()["tactical"]["step"], 5)
        self.assertTrue(sim2.operation.results["railgun_fired"])
        # After railgun fires, Auto-Helm cleanly resumes range transit!
        for _ in range(30):
            sim2.step()
        self.assertIsNone(sim2.primary_ship.rail_align_request)
        self.assertEqual(sim2.primary_ship.assist.mode, "PLOT_COURSE")

        # Beat 5: Neutralize raider_delta with missiles/torpedoes/rail -> QUALIFIED!
        seq2 += 1
        sim2.step([_cmd(sim2, "gunner", seq2, "ops", action="designate", params={"target_id": "raider_delta"})])
        for _ in range(200):
            sim2.step()
            if sim2.primary_ship.fc_state == "LOCKED":
                break
        for burst in range(3):
            if sim2.finished:
                break
            if sim2.primary_ship.systems.ordnance_ammo >= 2 and sim2.primary_ship.fc_state == "LOCKED":
                seq2 += 1
                sim2.step([_cmd(sim2, "gunner", seq2, "ops", action="launch_salvo", params={"target_id": "raider_delta", "count": 2})])
            elif sim2.primary_ship.systems.torpedo_ammo > 0:
                seq2 += 1
                sim2.step([_cmd(sim2, "gunner", seq2, "ops", action="launch_torpedo", params={"target_id": "raider_delta"})])
            for _ in range(700):
                sim2.step()
                if sim2.finished:
                    break
        self.assertTrue(sim2.finished)
        self.assertEqual(sim2.outcome, "QUALIFIED")
        self.assertTrue(sim2.operation.results["raider_neutralized"])
        # Meridian took zero hull/subsystem damage throughout the safe weapons range
        self.assertFalse(sim2.primary_ship.subsystems.mission_kill())
        self.assertEqual(sim2.primary_ship.subsystems.node("drive_a").health, 1.0)
        self.assertEqual(sim2.primary_ship.subsystems.node("reactor").health, 1.0)

    def test_non_lesson_operations_omit_coach_key(self) -> None:
        sim = Simulation("tactical_qualification_01", seed=52, epoch="s89_sparse", solo_mode=True)
        self.assertNotIn("coach", sim.snapshot()["tactical"])


if __name__ == "__main__":
    unittest.main()
