"""Focused regression tests for the 3-seat crew Engineering + Tactical encounter loop."""

import unittest

from flight_lab.api_gateway import TokenRegistry
from flight_lab.simulation import Simulation


class TestCrewEncounterLoop(unittest.TestCase):
    def setUp(self):
        self._seqs = {}

    def _cmd(self, sim, session, kind, **fields):
        seq = self._seqs.get(session, 0) + 1
        self._seqs[session] = seq
        msg = {
            "v": 3,
            "type": kind,
            "epoch": sim.epoch,
            "session": session,
            "seq": seq,
            "seen_tick": sim.tick,
        }
        if kind in ("input", "arm"):
            msg = {
                "throttle": 0.0,
                "translation": [0.0, 0.0, 0.0],
                "rate": [0.0, 0.0, 0.0],
                **msg,
            }
        msg.update(fields)
        return session, msg

    def _make_crew_sim(self, epoch="crew-enc", defend_pd=True):
        self._seqs = {}
        sim = Simulation("encounter_01", epoch=epoch, solo_mode=False)
        acks, _ = sim.step([
            self._cmd(sim, "s_helm", "claim", seat="helm"),
            self._cmd(sim, "s_ops", "claim", seat="ops"),
            self._cmd(sim, "s_eng", "claim", seat="engineering"),
        ])
        self.assertTrue(all(a["status"] == "accepted" for a in acks), acks)
        sim.step([self._cmd(sim, "s_helm", "input")])
        cmds = [self._cmd(sim, "s_helm", "arm")]
        if defend_pd:
            cmds.append(self._cmd(sim, "s_ops", "ops", action="set_policy", params={"policy": "DEFEND_POINT"}))
        acks, _ = sim.step(cmds)
        self.assertTrue(all(a["status"] == "accepted" for a in acks), acks)
        return sim

    def _step_seconds(self, sim, seconds, *, throttle=0.0):
        ticks = int(round(seconds * 60))
        for _ in range(ticks):
            sim.step([self._cmd(sim, "s_helm", "input", throttle=throttle)])

    def test_baseline_bank_b_overheats_and_trips_without_engineering(self):
        sim = self._make_crew_sim("base")
        snap0 = sim.snapshot()
        self.assertEqual(snap0["banks"]["b"]["status"], "DEGRADED")
        self.assertAlmostEqual(snap0["drive_temp_k"], 300.0, delta=0.5)
        self.assertGreater(snap0["available"], 0.80)

        # Full burn without Engineering intervention reaches thermal_derate and thermal_trip
        self._step_seconds(sim, 25.0, throttle=1.0)
        snap_hot = sim.snapshot()
        self.assertGreaterEqual(snap_hot["drive_temp_k"], 650.0)
        self.assertGreater(snap_hot.get("drive_temp_rate_ks", 0.0), 5.0)
        self.assertIn("thermal_derate", snap_hot["reasons"])

        self._step_seconds(sim, 18.0, throttle=1.0)
        snap_trip = sim.snapshot()
        self.assertTrue(snap_trip["thermal_trip"])
        self.assertEqual(snap_trip["available"], 0.0)
        self.assertIn("thermal_trip", snap_trip["reasons"])

    def test_two_valid_engineering_responses_trade_thrust_for_cooling_and_pd(self):
        # Response A: Push Drive (keep Bank B online + PUSH DRIVE bus + COOL_PURGE)
        sim_a = self._make_crew_sim("resp-a")
        acks, _ = sim_a.step([
            self._cmd(
                sim_a,
                "s_eng",
                "engineering",
                action="bus_split",
                params={"drive": 0.62, "rcs": 0.12, "coolant": 0.10, "sensors": 0.06, "pd": 0.10},
            ),
            self._cmd(sim_a, "s_eng", "engineering", action="radiator_mode", params={"mode": "COOL_PURGE"}),
        ])
        self.assertTrue(all(a["status"] == "accepted" for a in acks), acks)
        self._step_seconds(sim_a, 14.0, throttle=1.0)
        snap_a_helm = sim_a.snapshot()
        snap_a_ops = sim_a.snapshot()

        # Response B: Back Off & Stabilise (Isolate Bank B + COOL_PURGE + COOL + PD bus)
        sim_b = self._make_crew_sim("resp-b")
        acks, _ = sim_b.step([
            self._cmd(sim_b, "s_eng", "engineering", action="bank_state", params={"bank": "b", "state": "isolate"}),
            self._cmd(sim_b, "s_eng", "engineering", action="radiator_mode", params={"mode": "COOL_PURGE"}),
            self._cmd(
                sim_b,
                "s_eng",
                "engineering",
                action="bus_split",
                params={"drive": 0.36, "rcs": 0.12, "coolant": 0.30, "sensors": 0.08, "pd": 0.14},
            ),
        ])
        self.assertTrue(all(a["status"] == "accepted" for a in acks), acks)
        self._step_seconds(sim_b, 14.0, throttle=1.0)
        snap_b_helm = sim_b.snapshot()
        snap_b_ops = sim_b.snapshot()

        # Tradeoff 1: Response A gives Helm significantly higher thrust & speed than Response B
        self.assertGreater(snap_a_helm["available"], 0.90)
        self.assertAlmostEqual(snap_b_helm["available"], 0.50, delta=0.02)
        self.assertIn("bank_limited", snap_b_helm["reasons"])
        self.assertGreater(snap_a_helm["speed_mps"], snap_b_helm["speed_mps"] * 1.45)

        # Tradeoff 2: Response B stays much cooler & delivers stronger CIC PD recharge
        self.assertGreater(snap_a_helm["drive_temp_k"], snap_b_helm["drive_temp_k"] + 150.0)
        self.assertGreater(snap_b_ops["bus_pd_mw"], snap_a_ops["bus_pd_mw"] + 0.30)

        # Verify Response B actively cools even under continued burn from a hot 660 K state
        sim_b.systems.drive_temp_k = 660.0
        self._step_seconds(sim_b, 6.0, throttle=1.0)
        snap_b_cool = sim_b.snapshot()
        self.assertLess(snap_b_cool["drive_temp_k"], 640.0)
        self.assertLess(snap_b_cool.get("drive_temp_rate_ks", 0.0), -1.0)

    def test_thermal_trip_failure_rejection_and_recovery_across_seats(self):
        sim = self._make_crew_sim("trip-rec")
        # Drive into thermal trip
        self._step_seconds(sim, 42.0, throttle=1.0)
        snap_trip = sim.snapshot()
        self.assertTrue(snap_trip["thermal_trip"])
        self.assertEqual(snap_trip["available"], 0.0)

        # Early reset rejected while drive is still hot (>= 550 K)
        acks, _ = sim.step([
            self._cmd(sim, "s_eng", "engineering", action="breaker", params={"target": "drive", "state": "reset"})
        ])
        self.assertEqual(acks[0]["status"], "denied")
        self.assertEqual(acks[0]["reason"], "drive_too_hot")

        # Engineering cools the drive with COOL_PURGE + COOL + PD + radiators deployed
        acks, _ = sim.step([
            self._cmd(sim, "s_eng", "engineering", action="radiator_deploy", params={"deployed": True}),
            self._cmd(sim, "s_eng", "engineering", action="radiator_mode", params={"mode": "COOL_PURGE"}),
            self._cmd(
                sim,
                "s_eng",
                "engineering",
                action="bus_split",
                params={"drive": 0.36, "rcs": 0.12, "coolant": 0.30, "sensors": 0.08, "pd": 0.14},
            ),
        ])
        self.assertTrue(all(a["status"] == "accepted" for a in acks), acks)

        # Cut throttle and cool until < 550 K
        for _ in range(120):
            self._step_seconds(sim, 1.0, throttle=0.0)
            if sim.systems.drive_temp_k < 545.0:
                break
        self.assertLess(sim.systems.drive_temp_k, 550.0)

        # Reset now succeeds and restores Helm thrust across seats
        acks, _ = sim.step([
            self._cmd(sim, "s_eng", "engineering", action="breaker", params={"target": "drive", "state": "reset"})
        ])
        self.assertEqual(acks[0]["status"], "accepted", acks)
        sim.step()
        snap_ok = sim.snapshot()
        self.assertFalse(snap_ok["thermal_trip"])
        self.assertGreater(snap_ok["available"], 0.45)

    def test_cic_threat_readiness_roe_intercept_and_seat_authority(self):
        sim = self._make_crew_sim("cic-roe", defend_pd=False)

        # Seat authority: Helm cannot issue Engineering commands, and a 2nd client cannot steal held Ops
        acks, _ = sim.step([
            self._cmd(sim, "s_helm", "engineering", action="radiator_mode", params={"mode": "COOL_PURGE"}),
            self._cmd(sim, "s_intruder", "claim", seat="ops"),
        ])
        self.assertEqual(acks[0]["status"], "denied")
        self.assertEqual(acks[0]["reason"], "wrong_seat")
        self.assertEqual(acks[1]["status"], "denied")
        self.assertEqual(acks[1]["reason"], "occupied")

        # Inject an incoming off-axis torpedo threat at 1050 m closing at 90 m/s
        sim.primary_ship.salvos.append(
            {
                "id": "salvo_test_1",
                "kind": "torpedo",
                "position_m": [0.0, 1050.0, 0.0],
                "velocity_mps": [0.0, -90.0, 0.0],
                "warhead_damage": 0.45,
                "active": True,
                "owner_ship": "corsair_01",
            }
        )
        # Under default TRACK_ONLY, threats[] explicitly flags ROE_STANDBY (no silent failure)
        snap_track = sim.snapshot()
        self.assertIn("threats", snap_track)
        self.assertEqual(len(snap_track["threats"]), 1)
        self.assertEqual(snap_track["threats"][0]["pdc_state"], "ROE_STANDBY")
        self.assertGreater(snap_track["threats"][0]["tti_s"], 1.0)

        # Authorizing DEFEND_POINT tracks outside 900 m, switches to ENGAGING inside 900 m, and intercepts
        acks, _ = sim.step([
            self._cmd(sim, "s_ops", "ops", action="set_policy", params={"policy": "DEFEND_POINT"})
        ])
        self.assertEqual(acks[0]["status"], "accepted", acks)
        snap_def_far = sim.snapshot()
        self.assertEqual(snap_def_far["threats"][0]["pdc_state"], "TRACKING")

        # Advance 2.5s so salvo closes inside 900 m PDC range -> ENGAGING then intercepted
        saw_engaging = False
        for _ in range(360):
            sim.step()
            sn = sim.snapshot()
            th = sn.get("threats", [])
            if th and th[0]["pdc_state"] == "ENGAGING":
                saw_engaging = True
            if sn.get("policy_intercepts", 0) >= 1 and not th:
                break
        snap_after = sim.snapshot()
        self.assertTrue(saw_engaging)
        self.assertGreaterEqual(snap_after["policy_intercepts"], 1)
        self.assertNotIn("threats", snap_after)

    def test_encounter_commit_disengage_and_defeat_outcomes(self):
        # 1) Commit victory: neutralizing corsair_01 completes mission with VICTORY
        sim_commit = self._make_crew_sim("commit")
        corsair = next(c for c in sim_commit.contacts if c["id"] == "corsair_01")
        corsair["subsystems"].nodes["reactor"].health = 0.0
        corsair["subsystems"].nodes["reactor"].status = "DESTROYED"
        sim_commit.step()
        self.assertTrue(sim_commit.finished)
        self.assertEqual(sim_commit.outcome, "VICTORY")

        # 2) Disengage victory: holding at safe_nav completes mission with VICTORY
        sim_disengage = self._make_crew_sim("disengage")
        safe_nav = next(c for c in sim_disengage.contacts if c["id"] == "safe_nav")
        sim_disengage.primary_ship.motion.position = tuple(safe_nav["position_m"])
        sim_disengage.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
        self._step_seconds(sim_disengage, 3.2, throttle=0.0)
        self.assertTrue(sim_disengage.finished)
        self.assertEqual(sim_disengage.outcome, "VICTORY")

        # 3) Defeat: player ship mission-kill finishes encounter with DEFEAT
        sim_defeat = self._make_crew_sim("defeat")
        sim_defeat.primary_ship.subsystems.nodes["reactor"].health = 0.0
        sim_defeat.primary_ship.subsystems.nodes["reactor"].status = "DESTROYED"
        sim_defeat.step()
        self.assertTrue(sim_defeat.finished)
        self.assertEqual(sim_defeat.outcome, "DEFEAT")

    def test_gateway_crew_pin_scopes(self):
        store = TokenRegistry()
        ops_pin = store.create_pin(
            ships=("*",),
            scopes=("seat:ops", "shipos:exec"),
            label="cic-ops",
            ttl_s=1800.0,
        )
        eng_pin = store.create_pin(
            ships=("*",),
            scopes=("seat:engineering", "shipos:exec"),
            label="engineering",
            ttl_s=1800.0,
        )
        ops_rec = store.claim_pin(ops_pin.pin)
        eng_rec = store.claim_pin(eng_pin.pin)
        self.assertIsNotNone(ops_rec)
        self.assertIsNotNone(eng_rec)
        self.assertIn("seat:ops", ops_rec.scopes)
        self.assertNotIn("seat:engineering", ops_rec.scopes)
        self.assertIn("seat:engineering", eng_rec.scopes)
        self.assertNotIn("seat:ops", eng_rec.scopes)


if __name__ == "__main__":
    unittest.main()
