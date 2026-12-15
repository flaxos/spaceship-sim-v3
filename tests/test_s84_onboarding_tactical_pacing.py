"""Acceptance & regression tests for Shakedown unlimited RCS, Tactical Lesson, copy clarity, and Knife Fight pacing."""
import json
import unittest

from flight_lab.motion import norm, sub
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V2


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **params):
    return session, dict(
        v=VERSION_V2, type=kind, epoch=sim.epoch, session=session, seq=seq, seen_tick=sim.tick, **params
    )


class S84OnboardingAndTacticalTests(unittest.TestCase):
    def test_shakedown_00_unlimited_rcs_survives_second_beacon_overshoots_and_save_reload(self) -> None:
        sim = Simulation("shakedown_00", seed=69, epoch="shk_unlim", solo_mode=True)
        self.assertTrue(sim.primary_ship.systems.unlimited_rcs)
        self.assertTrue(sim.snapshot()["unlimited_rcs"])

        seq = 0

        def send(kind: str, **kw):
            nonlocal seq
            seq += 1
            return sim.step([_cmd(sim, "cadet", seq, kind, **kw)])

        def hold(ticks: int, *, throttle=0.0, translation=None, rate=None, stop_if=None):
            tr = list(translation or [0.0, 0.0, 0.0])
            rt = list(rate or [0.0, 0.0, 0.0])
            for i in range(ticks):
                if i % 8 == 0:
                    send("input", throttle=float(throttle), translation=tr, rate=rt)
                else:
                    sim.step()
                if stop_if and stop_if():
                    break

        send("claim", seat="helm")
        send("input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
        send("arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
        send("shakedown", action="ack_cal")
        send("sas", enabled=False)
        hold(110, rate=[0.0, 0.0, 0.55])
        send("sas", enabled=True)
        hold(360, stop_if=lambda: sim.shakedown.active_gate["id"] != "M0.3")
        hold(900, translation=[0.0, 1.0, 0.0], stop_if=lambda: sim.shakedown._rcs_shifted)
        send("assist", mode="KILL_VELOCITY", target_id=None)
        hold(900, stop_if=lambda: sim.shakedown.active_gate["id"] != "M0.4")

        # Complete M0.5 -> M0.6 -> M0.7 cleanly
        send("assist", mode="ALIGN_TARGET", target_id="nav_buoy_alpha")
        hold(160)
        if not sim.primary_ship.pilot.armed:
            send("input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
            send("arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
        hold(600, throttle=1.0, stop_if=lambda: norm(sim.primary_ship.motion.velocity) >= 34.0)
        hold(320, stop_if=lambda: sim.shakedown.active_gate["id"] != "M0.5")
        hold(110, rate=[0.0, 0.0, 0.8])
        hold(16, throttle=0.35)
        hold(260, stop_if=lambda: sim.shakedown.active_gate["id"] != "M0.6")
        send("assist", mode="ALIGN_TARGET", target_id="nav_buoy_alpha")
        hold(140)
        buoy_alpha = sim._find_contact("nav_buoy_alpha")
        for i in range(4200):
            d_a = norm(sub(sim.primary_ship.motion.position, tuple(buoy_alpha["position_m"])))
            thr = 1.0 if d_a > 550.0 and norm(sim.primary_ship.motion.velocity) < 50.0 else 0.0
            if i % 8 == 0:
                send("input", throttle=thr, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
            else:
                sim.step()
            if sim.shakedown.sub_state == "OVERSHOOT_RECOVERY":
                break
        send("assist", mode="FLIP_RETROGRADE", target_id=None)
        for _ in range(600):
            sim.step()
            if sim.primary_ship.assist.phase == "LOCKED":
                break
        if not sim.primary_ship.pilot.armed:
            send("input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
            send("arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
        hold(360, throttle=1.0, stop_if=lambda: sim.shakedown._retro_burn_ticks >= 100 or norm(sim.primary_ship.motion.velocity) < 5.0)
        send("assist", mode="GOTO_TARGET", target_id="nav_buoy_alpha")
        for _ in range(6000):
            sim.step()
            if sim.shakedown.active_gate["id"] != "M0.7":
                break
        self.assertEqual(sim.shakedown.active_gate["id"], "M0.8")
        self.assertEqual(sim.snapshot()["beacon_id"], "buoy_beta")

        # Simulate extra practice + intentional overshoot maneuvers far past 74.6s capacity
        if not sim.primary_ship.pilot.armed:
            send("input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
            send("arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
        hold(7200, translation=[1.0, 0.0, 0.0], rate=[0.0, 0.0, 1.0])
        self.assertEqual(sim.primary_ship.systems.rcs_fuel_kg, 60.0)
        self.assertNotIn("rcs_exhausted", sim.primary_ship.reasons)
        self.assertEqual(sim.primary_ship.systems.available_limits(1.0 / 60.0)[1], 1.0)

        # Save / reload round-trip preserves unlimited_rcs=True
        ckpt = json.loads(json.dumps(sim.export_checkpoint(continuous=True)))
        restored = Simulation.from_checkpoint(ckpt, solo_mode=True, epoch="shk_unlim2")
        self.assertTrue(restored.primary_ship.systems.unlimited_rcs)
        self.assertTrue(restored.snapshot().get("unlimited_rcs", False))

        # Re-claim helm, clear neutral interlock, arm, and finish M0.8 via G -> buoy_beta
        restored.step([_cmd(restored, "cadet", 1, "claim", seat="helm")])
        restored.step([_cmd(restored, "cadet", 2, "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        restored.step([_cmd(restored, "cadet", 3, "arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        restored.step([_cmd(restored, "cadet", 4, "assist", mode="GOTO_TARGET", target_id="buoy_beta")])
        for _ in range(9000):
            restored.step()
            if restored.shakedown.active_gate["id"] != "M0.8":
                break
        self.assertEqual(restored.shakedown.statuses["M0.8"], "CERTIFIED")
        self.assertEqual(restored.shakedown.active_gate["id"], "M0.9")

    def test_normal_mission_still_consumes_and_exhausts_rcs(self) -> None:
        for sid in ("tutorial_01", "encounter_01"):
            with self.subTest(scenario=sid):
                sim = Simulation(sid, seed=11, epoch=f"fin_{sid}", solo_mode=True)
                self.assertFalse(sim.primary_ship.systems.unlimited_rcs)
                self.assertFalse(sim.snapshot().get("unlimited_rcs", False))
                start_rcs = sim.primary_ship.systems.rcs_fuel_kg
                seq = 0

                def send(kind: str, **kw):
                    nonlocal seq
                    seq += 1
                    return sim.step([_cmd(sim, "p1", seq, kind, **kw)])

                send("claim", seat="helm")
                send("input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
                send("arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
                saw_exhausted_ev = False
                for i in range(9000):
                    if i % 8 == 0:
                        _, evs = send("input", throttle=0.0, translation=[1.0, 0.0, 0.0], rate=[0.0, 0.0, 1.0])
                    else:
                        _, evs = sim.step()
                    if any(e.get("reason") == "rcs_exhausted" for e in evs):
                        saw_exhausted_ev = True
                    if sim.primary_ship.systems.rcs_fuel_kg <= 0.0 and "rcs_exhausted" in sim.primary_ship.reasons:
                        break
                self.assertLess(sim.primary_ship.systems.rcs_fuel_kg, start_rcs)
                self.assertEqual(sim.primary_ship.systems.rcs_fuel_kg, 0.0)
                self.assertTrue(saw_exhausted_ev)
                self.assertIn("rcs_exhausted", sim.primary_ship.reasons)
                self.assertEqual(sim.primary_ship.systems.available_limits(1.0 / 60.0)[1], 0.0)

    def test_tactical_lesson_single_seat_scripted_course_retries_and_grounded_copy(self) -> None:
        sim = Simulation("tactical_lesson_01", seed=84, epoch="tac84", solo_mode=True)
        self.assertEqual(sim.snapshot()["enabled_seats"], ["tactical"])
        start_x = sim.primary_ship.motion.position[0]

        # Helm claim denied; ship flies its slow scripted course without Helm input
        ack_h, _ = sim.step([_cmd(sim, "student", 1, "claim", seat="helm")])
        self.assertEqual(ack_h[0]["status"], "denied")

        ack_t, _ = sim.step([_cmd(sim, "student", 2, "claim", seat="tactical")])
        self.assertEqual(ack_t[0]["status"], "accepted")

        for _ in range(120):
            sim.step()
        self.assertGreater(sim.primary_ship.motion.position[0], start_x + 12.0)
        self.assertIsNone(sim.snapshot()["seat_owners"].get("helm"))

        seq = 2

        def tac(action: str):
            nonlocal seq
            seq += 1
            serial = sim.snapshot()["tactical"]["serial"]
            ack, _ = sim.step([_cmd(sim, "student", seq, "tactical", action=action, serial=serial)])
            self.assertEqual(ack[0]["status"], "accepted", action)

        def assert_grounded_copy():
            t = sim.snapshot()["tactical"]
            blob = " ".join([t["stage"], t["brief"], t["hint"], *(x[1] for x in t["metrics"])]).lower()
            self.assertNotIn("credit", blob)
            self.assertNotIn("tick", blob)

        assert_grounded_copy()
        tac("check_in")

        # Beat 2 wrong answer stays on Beat 2 with helpful guidance
        assert_grounded_copy()
        tac("pick_relay")
        self.assertEqual(sim.snapshot()["tactical"]["step"], 2)
        self.assertEqual(sim.operation.results["retries"], 1)
        tac("pick_vesper")

        # Beat 3 passive wrong answer -> pulse LIDAR -> deferred solid lock -> Beat 4
        self.assertEqual(sim.snapshot()["tactical"]["step"], 3)
        assert_grounded_copy()
        tac("report_unverified")
        self.assertEqual(sim.snapshot()["tactical"]["step"], 3)
        tac("scan_and_lock")
        for _ in range(120):
            sim.step()
            if not sim.operation.pending:
                break
        self.assertEqual(sim.snapshot()["tactical"]["step"], 4)

        # Beat 4 wrong policy choices retry in place -> arm PDC Intercept
        assert_grounded_copy()
        tac("stay_pdc_hold")
        self.assertEqual(sim.snapshot()["tactical"]["step"], 4)
        tac("weapons_free_now")
        self.assertEqual(sim.snapshot()["tactical"]["step"], 4)
        tac("arm_pdc_intercept")
        self.assertEqual(sim.snapshot()["tactical"]["step"], 5)

        # Beat 5 telegraphed threat warning -> launch forgiving threat -> test retry & intercept
        assert_grounded_copy()
        tac("start_threat_pass")
        self.assertEqual(sim.snapshot()["tactical"]["step"], 6)
        self.assertTrue(sim.snapshot()["threats"])

        # Force PDC back to HOLD once to verify forgiving harmless retry on missed pass
        sim.primary_ship.pdc.set_mode("HOLD")
        for _ in range(900):
            sim.step()
            if sim.operation.threat_state == "MISSED":
                break
        self.assertEqual(sim.operation.threat_state, "MISSED")
        self.assertFalse(sim.primary_ship.subsystems.mission_kill())
        self.assertEqual(sim.primary_ship.subsystems.node("drive_a").health, 1.0)
        tac("retry_threat_pass")
        self.assertEqual(sim.operation.threat_state, "INBOUND")

        # Now let armed 40mm PDC intercept naturally
        for _ in range(900):
            sim.step()
            if sim.finished:
                break
        self.assertTrue(sim.finished)
        self.assertEqual(sim.outcome, "QUALIFIED")
        self.assertEqual(sim.operation.results["resolution_method"], "pdc_intercept")
        assert_grounded_copy()

    def test_knife_fight_01_repaced_opening_novice_vs_informed_outcomes(self) -> None:
        # 1. Hesitant novice: waits passively until incoming salvo at 12.0s, then reacts late at 13.5s
        novice = Simulation("knife_fight_01", seed=75, epoch="kf_nov", solo_mode=True)
        cue_tick = launch_tick = hit_tick = None
        acted_late = False
        for _ in range(1800):
            _, evs = novice.step()
            for e in evs:
                if cue_tick is None and e.get("reason") == "threat_lock_acquired":
                    cue_tick = novice.tick
                if launch_tick is None and e.get("reason") == "incoming_salvo":
                    launch_tick = novice.tick
                if hit_tick is None and e.get("reason") == "target_subsystem_hit" and e.get("target_id") == "vanguard":
                    hit_tick = novice.tick
            if not acted_late and launch_tick is not None and novice.tick >= launch_tick + 90:
                acted_late = True
                novice.step([
                    _cmd(novice, "p1", 1, "claim", seat="ops"),
                    _cmd(novice, "p1", 2, "ops", action="launch_countermeasure", params={}),
                ])

        self.assertIsNotNone(cue_tick)
        self.assertGreaterEqual(cue_tick, 180)
        self.assertIsNotNone(launch_tick)
        self.assertGreaterEqual(launch_tick, 720)
        self.assertGreater(launch_tick - cue_tick, 300)

        # 2. Informed player: reads ~4.3s lock warning, allocates PD bus, locks, fires ripples, and times CMs
        pro = Simulation("knife_fight_01", seed=75, epoch="kf_pro", solo_mode=True)
        pro.step([
            _cmd(pro, "p1", 1, "claim", seat="helm"),
            _cmd(pro, "p1", 2, "claim", seat="ops"),
            _cmd(pro, "p1", 3, "claim", seat="engineering"),
            _cmd(pro, "p1", 4, "engineering", action="bus_split", params={"drive": 0.44, "rcs": 0.14, "coolant": 0.16, "sensors": 0.06, "pd": 0.20}),
            _cmd(pro, "p1", 5, "ops", action="set_policy", params={"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_raider"}),
            _cmd(pro, "p1", 6, "ops", action="designate", params={"target_id": "corsair_raider"}),
            _cmd(pro, "p1", 7, "ops", action="target_subsystem", params={"subsystem": "reactor"}),
            _cmd(pro, "p1", 8, "assist", mode="ALIGN_TARGET", target_id="corsair_raider"),
        ])
        cm_cd = 0
        seq = 8
        fired = False
        for _ in range(1800):
            pro.step()
            sn = pro.snapshot()
            fc = sn.get("fire_control") or {}
            if fc.get("state") in ("IDLE", "BROKEN") and sn.get("ordnance_ammo", 0) > 0:
                seq += 1
                pro.step([_cmd(pro, "p1", seq, "ops", action="designate", params={"target_id": "corsair_raider"})])
            if fc.get("state") == "LOCKED" and fc.get("queued_count", 0) == 0 and pro.primary_ship.policy.ordnance_cooldown_ticks == 0 and sn.get("ordnance_ammo", 0) > 0:
                fired = True
                seq += 1
                pro.step([_cmd(pro, "p1", seq, "ops", action="launch_salvo", params={"target_id": "corsair_raider", "count": min(3, sn["ordnance_ammo"])})])
            if cm_cd > 0:
                cm_cd -= 1
            if any(t.get("range_m", 9999) <= 1300.0 for t in sn.get("threats", [])) and cm_cd == 0 and sn.get("cm_ammo", 0) > 0:
                cm_cd = 90
                seq += 1
                pro.step([_cmd(pro, "p1", seq, "ops", action="launch_countermeasure", params={})])
        pro_health = sum(v["health"] for v in pro.snapshot()["subsystems"].values() if isinstance(v, dict))
        novice_health = sum(v["health"] for v in novice.snapshot()["subsystems"].values() if isinstance(v, dict))
        raider_dmg = sum(1.0 - n.health for n in pro.ships["corsair_raider"].subsystems.nodes.values())
        self.assertTrue(fired)
        self.assertGreater(raider_dmg, 0.25)
        self.assertGreater(pro_health, novice_health)
        self.assertGreaterEqual(pro_health, 7.5)


if __name__ == "__main__":
    unittest.main()
