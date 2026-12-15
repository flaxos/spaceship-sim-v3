"""Sprint 85: Authoritative FoW sensing, frozen last-known fixes, anonymous thermal flares,
checkpoint round-trip, multi-ship isolation, and upgraded Tactical Lesson CIC verification.
"""
import json
import unittest

from flight_lab.motion import norm, sub
from flight_lab.sensors import SensorSuite
from flight_lab.simulation import Simulation
from flight_lab.systems import ShipSystems


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **extra):
    payload = {
        "v": 2,
        "type": kind,
        "session": session,
        "seq": seq,
        "epoch": sim.epoch,
        "seen_tick": sim.tick,
    }
    payload.update(extra)
    return (session, payload)


class TestSprint85FullscreenCicAndSensing(unittest.TestCase):
    def test_frozen_last_known_never_follows_hidden_target_and_expires(self) -> None:
        systems = ShipSystems()
        suite = SensorSuite(
            seed=85,
            config={
                "passive_range_m": 2000.0,
                "bearing_range_mult": 1.6,
                "last_known_ttl_ticks": 120,
            },
        )
        ship_pos = (0.0, 0.0, 0.0)
        ship_vel = (0.0, 0.0, 0.0)

        # 1. Target observed cleanly at t=10 at (1200, 300, -150)
        target = {
            "id": "phantom_1",
            "kind": "ship",
            "hostile": True,
            "hull_id": "kestrel_recon",
            "iff_mode": "HOSTILE",
            "iff_code": "PHM-01",
            "position_m": [1200.0, 300.0, -150.0],
            "velocity_mps": [0.0, 40.0, 0.0],
            "emission": 1.8,
        }
        tracks = suite.update(10, ship_pos, ship_vel, systems, [target])
        tr = tracks["phantom_1"]
        self.assertFalse(tr["lost"])
        self.assertEqual(tr["lock_quality"], "LOCKED")
        self.assertEqual(tr["hull_id"], "kestrel_recon")
        frozen_pos = list(tr["position_m"])

        # 2. Target goes cold & moves 900 m away — frozen last-known MUST stay at (1200, 300, -150)
        target["emission"] = 0.02
        target["position_m"] = [1200.0, 1200.0, 250.0]
        tracks2 = suite.update(40, ship_pos, ship_vel, systems, [target])
        ev_lost = suite.drain_events()
        self.assertTrue(any(e.get("kind") == "track_lost" and e.get("target_id") == "phantom_1" for e in ev_lost))
        tr2 = tracks2["phantom_1"]
        self.assertTrue(tr2["lost"])
        self.assertTrue(tr2["has_last_known"])
        self.assertEqual(tr2["last_known_pos_m"], frozen_pos)
        self.assertEqual(tr2["position_m"], frozen_pos)
        self.assertEqual(tr2["last_seen_tick"], 10)
        self.assertNotIn("hull_id", tr2)
        self.assertIsNone(tr2.get("subsystems"))

        # 3. Target flies even further away at t=90 — last_known STILL frozen at t=10!
        target["position_m"] = [2500.0, 4200.0, 900.0]
        tracks3 = suite.update(90, ship_pos, ship_vel, systems, [target])
        tr3 = tracks3["phantom_1"]
        self.assertTrue(tr3["lost"])
        self.assertEqual(tr3["last_known_pos_m"], frozen_pos)
        self.assertEqual(tr3["position_m"], frozen_pos)
        self.assertGreater(norm(sub(tuple(target["position_m"]), tuple(tr3["position_m"]))), 3500.0)

        # 4. Past last_known_ttl_ticks (10 + 120 = 130) -> fix expires completely, position_m becomes None
        tracks4 = suite.update(140, ship_pos, ship_vel, systems, [target])
        tr4 = tracks4["phantom_1"]
        self.assertTrue(tr4["lost"])
        self.assertFalse(tr4.get("has_last_known", False))
        self.assertIsNone(tr4["position_m"])
        self.assertNotIn("last_known_pos_m", tr4)

    def test_never_observed_and_anonymous_contacts_zero_data_leak(self) -> None:
        systems = ShipSystems()
        suite = SensorSuite(
            seed=85,
            config={
                "passive_range_m": 2000.0,
                "bearing_range_mult": 2.0,
                "flare_detect_range_m": 30000.0,
                "flare_emission_threshold": 1.85,
            },
        )
        bearing_contact = {
            "id": "skiff_far",
            "kind": "ship",
            "hostile": True,
            "hull_id": "morrigan_patrol",
            "iff_mode": "HOSTILE",
            "iff_code": "SECRET-1",
            "position_m": [3200.0, 200.0, 0.0],
            "velocity_mps": [-80.0, 15.0, 0.0],
            "emission": 1.0,
            "subsystems": {"drive_a": {"health": 1.0, "status": "NOMINAL"}},
        }
        lost_contact = {
            "id": "lurker_cold",
            "kind": "ship",
            "hostile": True,
            "hull_id": "bastion_gunship",
            "iff_mode": "HOSTILE",
            "iff_code": "SECRET-2",
            "position_m": [9000.0, -500.0, 100.0],
            "velocity_mps": [-120.0, 0.0, 0.0],
            "emission": 0.4,
        }
        anon_torch = {
            "id": "deep_torch",
            "kind": "ship",
            "hostile": True,
            "hull_id": "corvette_escort",
            "iff_mode": "HOSTILE",
            "iff_code": "SECRET-3",
            "position_m": [14000.0, 7500.0, 400.0],
            "velocity_mps": [-200.0, -50.0, 0.0],
            "emission": 2.4,
            "anonymous_until_tracked": True,
        }

        tracks = suite.update(20, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), systems, [bearing_contact, lost_contact, anon_torch])

        # Bearing-only entry must leak ZERO position/velocity/iff/hull/hostility/subsystems
        btr = tracks["skiff_far"]
        self.assertTrue(btr["bearing_only"])
        self.assertIsNone(btr["position_m"])
        self.assertIn(btr["velocity_mps"], (None, [0.0, 0.0, 0.0]))
        self.assertFalse(btr["hostile"])
        self.assertEqual(btr["iff_mode"], "UNKNOWN")
        self.assertEqual(btr["iff_code"], "")
        self.assertNotIn("hull_id", btr)
        self.assertIsNone(btr.get("subsystems"))
        self.assertEqual(len(btr["bearing_unit"]), 3)

        # Never-observed LOST contact leaks ZERO position/velocity/iff/hull/hostility
        ltr = tracks["lurker_cold"]
        self.assertTrue(ltr["lost"])
        self.assertFalse(ltr.get("has_last_known", False))
        self.assertIsNone(ltr["position_m"])
        self.assertIn(ltr["velocity_mps"], (None, [0.0, 0.0, 0.0]))
        self.assertFalse(ltr["hostile"])
        self.assertEqual(ltr["iff_code"], "")
        self.assertNotIn("hull_id", ltr)

        # Anonymous distant contact is COMPLETELY OMITTED from tracks, appearing only as an anonymous flare
        self.assertNotIn("deep_torch", tracks)
        flares = suite.public_flares(20)
        self.assertEqual(len(flares), 1)
        fl = flares[0]
        self.assertTrue(fl["id"].startswith("flare_"))
        self.assertTrue(fl["active_burn"])
        self.assertEqual(fl["band"], "TORCH")
        for forbidden in ("source_id", "cid", "position_m", "velocity_mps", "range_m", "iff_code", "hull_id", "hostile"):
            self.assertNotIn(forbidden, fl)

    def test_distant_thermal_flare_freeze_promotion_and_checkpoint_roundtrip(self) -> None:
        sim = Simulation("tactical_lesson_01", seed=84, epoch="s85_flare_ckpt", solo_mode=True)
        for _ in range(25):
            sim.step()
        snap = sim.snapshot()
        flares = snap.get("thermal_flares", [])
        self.assertEqual(len(flares), 1, "belt_torch_01 burn should emit one anonymous distant flare")
        self.assertNotIn("belt_torch_01", snap["tracks"], "anonymous_until_tracked contact must not leak into tracks")
        fl0 = flares[0]
        self.assertTrue(fl0["active_burn"])
        self.assertGreater(fl0["cone_deg"], 5.0)
        self.assertNotIn("position_m", fl0)
        self.assertNotIn("range_m", fl0)

        # Advance past burn cutoff (tick 900) -> flare freezes active_burn=False and bearing_unit stops moving
        for _ in range(905):
            sim.step()
        snap_post = sim.snapshot()
        fl_post = snap_post.get("thermal_flares", [])
        self.assertEqual(len(fl_post), 1)
        self.assertFalse(fl_post[0]["active_burn"])
        frozen_bearing = list(fl_post[0]["bearing_unit"])
        frozen_last_tick = int(fl_post[0]["last_tick"])

        # Step another 60 ticks while belt_torch_01 keeps moving: flare bearing stays frozen!
        for _ in range(60):
            sim.step()
        fl_later = sim.snapshot().get("thermal_flares", [])[0]
        self.assertEqual(fl_later["bearing_unit"], frozen_bearing)
        self.assertEqual(fl_later["last_tick"], frozen_last_tick)

        # Cold-soak shadow_probe_01 into a frozen last-known fix, then checkpoint save & reload
        probe = sim._find_contact("shadow_probe_01")
        self.assertIsNotNone(probe)
        probe["emission"] = 0.04
        probe["base_emission"] = 0.04
        sim.step()
        lk_before = sim.snapshot()["tracks"]["shadow_probe_01"]
        self.assertTrue(lk_before["lost"])
        self.assertTrue(lk_before["has_last_known"])
        lk_pos_before = list(lk_before["last_known_pos_m"])

        ckpt = json.loads(json.dumps(sim.export_checkpoint(continuous=True)))
        restored = Simulation.from_checkpoint(ckpt, solo_mode=True, epoch="s85_restored")
        rsnap = restored.snapshot()
        self.assertEqual(len(rsnap.get("thermal_flares", [])), 1)
        self.assertEqual(rsnap["thermal_flares"][0]["bearing_unit"], frozen_bearing)
        self.assertTrue(rsnap["tracks"]["shadow_probe_01"]["lost"])
        self.assertTrue(rsnap["tracks"]["shadow_probe_01"]["has_last_known"])
        self.assertEqual(rsnap["tracks"]["shadow_probe_01"]["last_known_pos_m"], lk_pos_before)

        # Now verify active LIDAR promotion of a burning flare into a real track with track_promoted event
        sim2 = Simulation("tactical_lesson_01", seed=84, epoch="s85_promote", solo_mode=True)
        for _ in range(30):
            sim2.step()
        self.assertEqual(len(sim2.snapshot().get("thermal_flares", [])), 1)
        self.assertNotIn("belt_torch_01", sim2.snapshot()["tracks"])
        sim2.primary_ship.sensors.start_ping(180, 300)
        _, evs = sim2.step()
        snap_p = sim2.snapshot()
        self.assertIn("belt_torch_01", snap_p["tracks"])
        btr = snap_p["tracks"]["belt_torch_01"]
        self.assertFalse(btr["lost"])
        self.assertIn("flare", str(btr.get("track_change", "")).lower())
        self.assertTrue(any(e.get("reason") == "track_promoted" and e.get("target_id") == "belt_torch_01" for e in evs))
        self.assertEqual(snap_p.get("thermal_flares", []), [], "Resolved flare is consumed cleanly on promotion")

    def test_multi_ship_fow_isolation_and_role_permissions(self) -> None:
        sim = Simulation("knife_fight_01", seed=75, epoch="s85_crew", solo_mode=False)
        sim.step([
            _cmd(sim, "helm_p", 1, "claim", seat="helm"),
            _cmd(sim, "ops_p", 1, "claim", seat="ops"),
            _cmd(sim, "eng_p", 1, "claim", seat="engineering"),
        ])
        for _ in range(30):
            sim.step()

        # Observer and Engineering sessions cannot execute ops/tactical actions
        obs_ack, _ = sim.step([_cmd(sim, "obs_p", 1, "ops", action="sensor_ping", params={})])
        self.assertEqual(obs_ack[0]["status"], "denied")
        eng_ops_ack, _ = sim.step([_cmd(sim, "eng_p", 2, "ops", action="set_pdc_mode", params={"mode": "HOLD"})])
        self.assertEqual(eng_ops_ack[0]["status"], "denied")

        # Ship-scoped snapshots never cross-leak tracks between alpha (vanguard) and beta (corsair_raider)
        snap_alpha = sim.snapshot_for("vanguard")
        snap_beta = sim.snapshot_for("corsair_raider")
        self.assertIn("corsair_raider", snap_alpha["tracks"])
        self.assertNotIn("vanguard", snap_alpha["tracks"])
        self.assertIn("vanguard", snap_beta["tracks"])
        self.assertNotIn("corsair_raider", snap_beta["tracks"])

    def test_tactical_lesson_01_cic_flare_lost_track_and_qualification(self) -> None:
        sim = Simulation("tactical_lesson_01", seed=84, epoch="s85_tac_full", solo_mode=True)
        sim.step([_cmd(sim, "tac", 1, "claim", seat="tactical")])
        for _ in range(25):
            sim.step()
        s0 = sim.snapshot()
        self.assertEqual(len(s0.get("thermal_flares", [])), 1)
        self.assertIn("shadow_probe_01", s0["tracks"])
        self.assertFalse(s0["tracks"]["shadow_probe_01"]["lost"])

        seq = 1

        def tac(act: str):
            nonlocal seq
            seq += 1
            serial = sim.snapshot()["tactical"]["serial"]
            ack, _ = sim.step([_cmd(sim, "tac", seq, "tactical", action=act, serial=serial)])
            self.assertEqual(ack[0]["status"], "accepted", act)

        tac("check_in")
        tac("pick_vesper")
        tac("scan_and_lock")
        for _ in range(120):
            sim.step()
            if not sim.operation.pending:
                break

        # At Step 4, shadow_probe_01 has gone cold and holds a genuine frozen LAST KNOWN fix
        s4 = sim.snapshot()
        self.assertEqual(s4["tactical"]["step"], 4)
        ptr = s4["tracks"]["shadow_probe_01"]
        self.assertTrue(ptr["lost"])
        self.assertTrue(ptr["has_last_known"])
        frozen_probe_pos = list(ptr["last_known_pos_m"])

        # Step 120 ticks while probe keeps drifting: frozen last-known does NOT drift!
        for _ in range(120):
            sim.step()
        ptr_later = sim.snapshot()["tracks"]["shadow_probe_01"]
        self.assertEqual(ptr_later["last_known_pos_m"], frozen_probe_pos)
        real_probe = sim._find_contact("shadow_probe_01")
        self.assertGreater(norm(sub(tuple(real_probe["position_m"]), tuple(frozen_probe_pos))), 5.0)

        # Finish lesson with zero Helm input
        tac("arm_pdc_intercept")
        tac("start_threat_pass")
        for _ in range(900):
            sim.step()
            if sim.finished:
                break
        self.assertTrue(sim.finished)
        self.assertEqual(sim.outcome, "QUALIFIED")
        self.assertIsNone(sim.snapshot()["seat_owners"].get("helm"))


if __name__ == "__main__":
    unittest.main()
