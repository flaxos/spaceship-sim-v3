"""Sprint 87: Authoritative launchable ballistic Recon / Sensor Probes tests."""
import json
import unittest

from flight_lab.gravity import GravitySource
from flight_lab.hulls import load_hull
from flight_lab.motion import norm, sub
from flight_lab.probes import PROBE_PASSIVE_RANGE_M, PROBE_PULSE_RANGE_M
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


class TestSprint87ReconProbes(unittest.TestCase):
    def test_hull_probe_caps_and_ballistic_launch_exhaustion(self) -> None:
        expected = {
            "kestrel_recon": 6,
            "corvette_escort": 4,
            "morrigan_patrol": 4,
            "bastion_gunship": 4,
            "heavy_tug": 2,
            "lab_courier": 2,
        }
        for hid, cap in expected.items():
            h = load_hull(hid)
            self.assertEqual(h["probe_ammo_cap"], cap, f"{hid} probe_ammo_cap mismatch")

        sim = Simulation("knife_fight_01")
        sess = "s87_ops"
        sim.step([
            _cmd(sim, sess, 1, "claim", seat="ops"),
            _cmd(sim, sess, 2, "ops", action="launch_probe", params={"dir_world": [0.0, 1.0, 0.0]}),
        ])
        snap = sim.snapshot_for("vanguard")
        self.assertEqual(snap["probe_ammo_cap"], 4)
        self.assertEqual(snap["probe_ammo"], 3)
        self.assertEqual(len(snap.get("probes", [])), 1)
        p0 = snap["probes"][0]
        self.assertEqual(p0["range_m"], PROBE_PASSIVE_RANGE_M)
        start_pos = tuple(p0["position_m"])

        # Coast through 1.5s boost + 1.5s ballistic glide -> clear forward velocity & displacement
        for _ in range(180):
            sim.step([])
        snap2 = sim.snapshot_for("vanguard")
        p1 = snap2["probes"][0]
        moved = norm(sub(tuple(p1["position_m"]), start_pos))
        spd = norm(tuple(p1["velocity_mps"]))
        self.assertGreater(moved, 300.0)
        self.assertGreater(spd, 180.0)

        # Exhaust remaining 3 probes, then verify 5th launch is denied with out_of_probes
        seq = 3
        for _ in range(3):
            acks, _ev = sim.step([_cmd(sim, sess, seq, "ops", action="launch_probe", params={"dir_world": [0.0, 1.0, 0.0]})])
            self.assertEqual(acks[0]["status"], "accepted")
            seq += 1
        self.assertEqual(sim.snapshot_for("vanguard")["probe_ammo"], 0)
        acks, _ev = sim.step([_cmd(sim, sess, seq, "ops", action="launch_probe", params={"dir_world": [0.0, 1.0, 0.0]})])
        self.assertEqual(acks[0]["status"], "denied")
        self.assertEqual(acks[0]["reason"], "out_of_probes")

    def test_probe_clears_asteroid_occlusion_without_leaking_doubly_occluded_targets(self) -> None:
        systems = ShipSystems()
        suite = SensorSuite(seed=87, config={"passive_range_m": 6000.0})
        rock = GravitySource(id="ceres_rock", position_m=(2000.0, 0.0, 0.0), mu=1e6, radius_m=500.0, soi_radius_m=8000.0)
        ship_pos = (0.0, 0.0, 0.0)
        ship_vel = (0.0, 0.0, 0.0)

        # Contact directly behind rock (occluded from ship)
        ambusher = {
            "id": "shadow_raider",
            "kind": "ship",
            "hostile": True,
            "hull_id": "morrigan_patrol",
            "position_m": [4200.0, 0.0, 0.0],
            "velocity_mps": [0.0, 0.0, 0.0],
            "emission": 1.1,
        }
        # Contact behind a second rock that blocks BOTH ship and flanking probe
        rock2 = GravitySource(id="far_rock", position_m=(2000.0, 3200.0, 0.0), mu=1e6, radius_m=600.0, soi_radius_m=8000.0)
        deep_hidden = {
            "id": "deep_lurker",
            "kind": "ship",
            "hostile": True,
            "hull_id": "bastion_gunship",
            "position_m": [2000.0, 4600.0, 0.0],
            "velocity_mps": [0.0, 0.0, 0.0],
            "emission": 1.0,
        }

        # 1. Without probe -> ambusher strictly occluded & scrubbed
        t0 = suite.update(10, ship_pos, ship_vel, systems, [ambusher, deep_hidden], gravity_sources=[rock, rock2])
        self.assertTrue(t0["shadow_raider"]["lost"])
        self.assertTrue(t0["shadow_raider"]["occluded"])
        self.assertIsNone(t0["shadow_raider"]["position_m"])
        self.assertNotIn("hull_id", t0["shadow_raider"])

        # 2. Flanking probe at (2400, 1500, 0) sees around ceres_rock to shadow_raider, but rock2 still blocks deep_lurker!
        probe_obs = [{"id": "prb_1", "position_m": (2400.0, 1500.0, 0.0), "range_m": PROBE_PASSIVE_RANGE_M, "pulsing": False}]
        t1 = suite.update(20, ship_pos, ship_vel, systems, [ambusher, deep_hidden], gravity_sources=[rock, rock2], remote_observers=probe_obs)
        tr = t1["shadow_raider"]
        self.assertFalse(tr["lost"])
        self.assertFalse(tr["occluded"])
        self.assertEqual(tr["lock_quality"], "LOCKED")
        self.assertEqual(tr["track_source"], "RECON_PROBE")
        self.assertEqual(tr["probe_id"], "prb_1")
        self.assertEqual(tr["hull_id"], "morrigan_patrol")
        self.assertIn("Recon Probe", tr.get("track_change", ""))
        self.assertIn("cleared occlusion", tr.get("track_change", ""))

        # Doubly occluded deep_lurker MUST stay scrubbed!
        self.assertTrue(t1["deep_lurker"]["lost"])
        self.assertIsNone(t1["deep_lurker"]["position_m"])

    def test_probe_launches_at_distant_flare_and_pulse_promotes_track(self) -> None:
        sim = Simulation("tactical_lesson_01")
        sess = "s87_tac"
        # Step enough ticks for belt_torch_01 distant thermal flare to appear
        sim.step([_cmd(sim, sess, 1, "claim", seat="tactical")])
        for _ in range(30):
            sim.step([])
        snap = sim.snapshot_for("vanguard")
        flares = snap.get("thermal_flares", [])
        self.assertTrue(flares, "Expected distant thermal flare in tactical_lesson_01")
        fid = flares[0]["id"]

        # Launch probe directly at flare_id from tactical seat (zero Helm input!)
        acks, evs = sim.step([_cmd(sim, sess, 2, "ops", action="launch_probe", params={"flare_id": fid})])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertTrue(any(e.get("reason") == "probe_launched" for e in evs))

        # Place probe near belt_torch_01 distance band & fire one-shot pulse (5.5 km) to verify promotion
        torch_c = next(c for c in sim.contacts if c["id"] == "belt_torch_01")
        sim.probes[0]["position_m"] = [
            torch_c["position_m"][0] - 4200.0,
            torch_c["position_m"][1],
            torch_c["position_m"][2],
        ]
        acks2, evs2 = sim.step([_cmd(sim, sess, 3, "ops", action="pulse_probe", params={})])
        self.assertEqual(acks2[0]["status"], "accepted")
        self.assertTrue(any(e.get("reason") == "probe_pulsed" for e in evs2))
        snap_after = sim.snapshot_for("vanguard")
        self.assertEqual(snap_after["probes"][0]["range_m"], PROBE_PULSE_RANGE_M)
        self.assertTrue(snap_after["probes"][0]["pulsing"])

        # Trigger track refresh & verify belt_torch_01 promoted via RECON_PROBE
        _acks3, evs3 = sim.step([])
        snap_res = sim.snapshot_for("vanguard")
        tr = snap_res["tracks"].get("belt_torch_01")
        self.assertIsNotNone(tr)
        self.assertFalse(tr["lost"])
        self.assertEqual(tr["track_source"], "RECON_PROBE")
        self.assertIn("Recon Probe", tr.get("track_change", ""))

        # Second pulse on same probe must be denied
        acks4, _ = sim.step([_cmd(sim, sess, 4, "ops", action="pulse_probe", params={})])
        self.assertEqual(acks4[0]["status"], "denied")
        self.assertEqual(acks4[0]["reason"], "no_pulse_ready_probe")

    def test_hostile_pdc_intercepts_probe_inside_900m(self) -> None:
        sim = Simulation("knife_fight_01")
        sess = "s87_pdc"
        sim.step([
            _cmd(sim, sess, 1, "claim", seat="ops"),
            _cmd(sim, sess, 2, "ops", action="launch_probe", params={"target_id": "corsair_raider"}),
        ])
        self.assertEqual(len(sim.probes), 1)
        raider = sim.ships["corsair_raider"]
        raider.pdc.set_mode("INTERCEPT")
        raider.systems.pd_ammo = 6
        raider.systems.pd_capacitor_mj = 5.0
        # Move probe inside 500 m of raider -> opposing ship PDC intercepts it on next tick!
        sim.probes[0]["position_m"] = [raider.motion.position[0] - 500.0, raider.motion.position[1], raider.motion.position[2]]
        _acks, evs = sim.step([])
        self.assertTrue(any(e.get("reason") == "probe_destroyed" for e in evs), f"Expected probe_destroyed in {evs}")
        self.assertEqual(len(sim.probes), 0)
        self.assertNotIn("probes", sim.snapshot_for("vanguard"))

        # Also verify hostile NPC contact PDC counterplay inside 900 m (encounter_01)
        enc = Simulation("encounter_01")
        enc.step([
            _cmd(enc, "e1", 1, "claim", seat="ops"),
            _cmd(enc, "e1", 2, "ops", action="launch_probe", params={"dir_world": [1.0, 0.0, 0.0]}),
        ])
        hostile_npc = next(c for c in enc.contacts if c.get("hostile"))
        hostile_npc["pd_ammo"] = 6
        hostile_npc["ai_pd_cooldown"] = 0
        enc.probes[0]["position_m"] = [hostile_npc["position_m"][0] - 450.0, hostile_npc["position_m"][1], hostile_npc["position_m"][2]]
        _a2, evs2 = enc.step([])
        self.assertTrue(any(e.get("reason") == "probe_destroyed" for e in evs2))
        self.assertEqual(len(enc.probes), 0)

    def test_multiship_fow_isolation_wire_budget_and_checkpoint_roundtrip(self) -> None:
        # 1. Idle sector_sandbox_v2 has zero probes key bloat & <= 15,000 B compact wire payload
        sb = Simulation("sector_sandbox_v2")
        sb_snap = sb.snapshot_for(sb.primary_ship.ship_id)
        self.assertNotIn("probes", sb_snap)
        self.assertLessEqual(len(json.dumps(sb_snap, separators=(",", ":")).encode("utf-8")), 15000)

        # 2. Multi-ship FoW isolation in knife_fight_01 (opposing factions)
        fl = Simulation("knife_fight_01")
        alpha_id = "vanguard"
        bravo_id = "corsair_raider"
        self.assertNotEqual(fl.ships[alpha_id].faction, fl.ships[bravo_id].faction)
        fl.step([
            _cmd(fl, "a1", 1, "select_ship", ship_id=alpha_id),
            _cmd(fl, "a1", 2, "claim", seat="ops"),
            _cmd(fl, "a1", 3, "ops", action="launch_probe", params={"dir_world": [1.0, 0.0, 0.0]}),
        ])
        snap_a = fl.snapshot_for(alpha_id)
        snap_b = fl.snapshot_for(bravo_id)
        self.assertEqual(len(snap_a.get("probes", [])), 1)
        self.assertNotIn("probes", snap_b, "Hostile faction must NEVER see opposing ship's probes in snapshot!")

        # 3. Checkpoint save/reload round-trip preserves mid-flight probe & ammo
        for _ in range(30):
            fl.step([])
        ckpt = fl.export_checkpoint()
        restored = Simulation.from_checkpoint(ckpt)
        self.assertEqual(len(restored.probes), 1)
        self.assertEqual(restored.probes[0]["position_m"], fl.probes[0]["position_m"])
        self.assertEqual(restored.ships[alpha_id].systems.probe_ammo, fl.ships[alpha_id].systems.probe_ammo)


if __name__ == "__main__":
    unittest.main()
