import unittest

from flight_lab.gravity import GravitySource, gravity_accel, segment_occluded_by_gravity
from flight_lab.motion import norm, sub
from flight_lab.policy import ballistic_lead_position
from flight_lab.shipos import parse_phrase
from flight_lab.simulation import Simulation


class OcclusionAndTorpedoesTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_planetoid_los_occlusion_hides_tracks_and_blocks_hostile_salvos(self):
        sim = Simulation("orbital_skirmish_01", epoch="occ14", solo_mode=True)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "h", 2, "claim", seat="ops"),
            self._cmd(sim, "h", 3, "ops", action="sensor_mode", params={"mode": "ACTIVE"}),
        ])
        self.assertIsNone(segment_occluded_by_gravity((18000.0, 0.0, 0.0), (18000.0, 1400.0, 0.0), sim.gravity_sources))
        self.assertIsNotNone(segment_occluded_by_gravity((18000.0, 0.0, 0.0), (-4000.0, 0.0, 0.0), sim.gravity_sources))

        # Place raider opposite Ceres rock (radius 1500m at origin) within ACTIVE sensor range,
        # forcing direct ray through Ceres rock and confirming both sensor lock and AI salvos halt.
        raider = sim._find_contact("raider_corsair")
        sim.primary_ship.motion.position = (3200.0, 0.0, 0.0)
        sim.primary_ship.motion.velocity = (0.0, 707.1, 0.0)
        raider["position_m"] = [-3200.0, 0.0, 0.0]
        raider["velocity_mps"] = [0.0, -707.1, 0.0]
        sim.hostile_cooldown = 0
        sim.step()
        tr_occ = sim.snapshot()["tracks"]["raider_corsair"]
        self.assertTrue(tr_occ["lost"])
        self.assertTrue(tr_occ["occluded"])
        self.assertEqual(tr_occ["lock_quality"], "LOST")
        self.assertIsNone(tr_occ["subsystems"])
        self.assertEqual(sim.primary_ship.salvos, [])

        # Stepping around clear of planetoid shadow restores track lock
        raider["position_m"] = [0.0, 3200.0, 0.0]
        sim.step()
        tr_clr = sim.snapshot()["tracks"]["raider_corsair"]
        self.assertFalse(tr_clr["lost"])
        self.assertFalse(tr_clr["occluded"])
        self.assertEqual(tr_clr["lock_quality"], "LOCKED")

    def test_gravity_curved_railgun_slug_asteroid_impact_and_lead(self):
        # Verify solid asteroid terminates impacting railgun slugs
        sim = Simulation("orbital_skirmish_01", epoch="gravslug14", solo_mode=True)
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])
        # Aim dead-on -X toward Ceres at [0,0,0] from [3200, 0, 0]
        sim.primary_ship.motion.position = (3200.0, 0.0, 0.0)
        sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
        sim.primary_ship.motion.q = (0.0, 0.0, 0.0, 1.0)
        _, ev_fire = sim.step([self._cmd(sim, "h", 4, "fire")])
        self.assertTrue(any(e["reason"] == "railgun_fired" for e in ev_fire))
        impacted = False
        for _ in range(90):
            _, evs = sim.step()
            if any(e["reason"] == "projectile_surface_impact" and e.get("body_id") == "ceres_rock" for e in evs):
                impacted = True
                break
        self.assertTrue(impacted)
        self.assertEqual(sim.projectiles, [])

        # Verify tangential slug deflects inward via gravity Verlet integration vs straight inertial
        sim.projectiles.append({
            "id": "orb_slug",
            "owner_ship": "lab_ship",
            "faction": "alpha",
            "position_m": [2000.0, 0.0, 0.0],
            "velocity_mps": [0.0, 6000.0, 0.0],
            "ttl": 90,
            "damage": 0.65,
            "active": True,
        })
        for _ in range(45):
            sim.step()
        self.assertEqual(len(sim.projectiles), 1)
        self.assertLess(sim.projectiles[0]["position_m"][0], 2000.0 - 50.0)

        # Verify differential gravity drop shifts ballistic_lead_position inside steep well
        src = GravitySource(id="rock", position_m=(0.0, 0.0, 0.0), mu=1.6e9, radius_m=1500.0, soi_radius_m=32000.0)
        flat = ballistic_lead_position((18000.0, 0.0, 0.0), (0.0, 0.0, 0.0), (2200.0, 6000.0, 0.0), (0.0, 0.0, 0.0))
        curved = ballistic_lead_position((18000.0, 0.0, 0.0), (0.0, 0.0, 0.0), (2200.0, 6000.0, 0.0), (0.0, 0.0, 0.0), gravity_sources=[src])
        self.assertNotEqual(flat, curved)
        self.assertGreater(norm(sub(curved, flat)), 5.0)
        self.assertLess(norm(curved), norm(flat))

    def test_guided_torpedo_seat_scoping_cm_spoof_pd_intercept_and_rearm(self):
        # Heavy tug has 0 torpedo tubes -> denied cleanly
        tug = Simulation("sector_01", hull_id="heavy_tug", epoch="tugtrp")
        tug.step([self._cmd(tug, "h", 1, "claim", seat="helm"), self._cmd(tug, "h", 2, "claim", seat="ops")])
        acks_tug, _ = tug.step([self._cmd(tug, "h", 3, "ops", action="launch_torpedo", params={"target_id": "raider_patrol"})])
        self.assertEqual(acks_tug[0]["reason"], "no_torpedo_tubes")

        # Multi-crew seat scoping: helm-only cannot issue launch_torpedo
        sim = Simulation("orbital_skirmish_01", epoch="trp14", solo_mode=False)
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm"), self._cmd(sim, "o", 1, "claim", seat="ops")])
        acks_ws, _ = sim.step([self._cmd(sim, "h", 2, "ops", action="launch_torpedo", params={"target_id": "raider_corsair"})])
        self.assertEqual(acks_ws[0]["reason"], "wrong_seat")

        # NPC raider PD turret intercepts closing outbound torpedo when pd_ammo > 0
        raider = sim._find_contact("raider_corsair")
        raider["pd_ammo"] = 1
        raider["cm_ammo"] = 0
        raider["position_m"] = [18000.0, -250.0, 0.0]
        raider["velocity_mps"] = list(sim.motion.velocity)
        sim.step([self._cmd(sim, "o", 2, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
        sim.step([self._cmd(sim, "h", 3, "input")])
        sim.step([self._cmd(sim, "h", 4, "arm")])
        self.assertEqual(sim.snapshot()["torpedo_ammo"], 8)
        _, ev_pd0 = sim.step([self._cmd(sim, "o", 3, "ops", action="launch_torpedo", params={"target_id": "raider_corsair"})])
        pd_done = any(e["reason"] == "npc_pd_intercept" for e in ev_pd0)
        for _ in range(90):
            if pd_done:
                break
            _, evs_pd = sim.step()
            if any(e["reason"] == "npc_pd_intercept" for e in evs_pd):
                pd_done = True
                break
        self.assertTrue(pd_done)
        self.assertEqual(raider["pd_ammo"], 0)
        self.assertEqual(sim.outbound_salvos, [])

        # Disable AI evasion & CM temporarily for controlled direct-fire + CM spoof + checkpoint check
        raider["ai_profile"] = None
        for _ in range(45):
            sim.step()
        acks_fire, ev_fire = sim.step([self._cmd(sim, "o", 4, "ops", action="launch_torpedo", params={"target_id": "raider_corsair"})])
        self.assertEqual(acks_fire[0]["status"], "accepted")
        self.assertTrue(any(e["reason"] == "torpedo_launched" for e in ev_fire))
        self.assertEqual(sim.snapshot()["torpedo_ammo"], 6)
        # Snapshot salvos exposes launched outbound torpedo while ship.salvos (incoming) stays empty
        self.assertEqual(len(sim.snapshot()["salvos"]), 1)
        self.assertEqual(sim.primary_ship.salvos, [])

        # Verify CM decoy spoofs active guided outbound torpedo
        sim.countermeasures.append({
            "id": "raider_flare",
            "owner_ship": "raider_corsair",
            "hostile": True,
            "position_m": list(sim.outbound_salvos[0]["position_m"]),
            "velocity_mps": list(raider["velocity_mps"]),
            "ttl": 60,
            "active": True,
        })
        spoofed = False
        for _ in range(30):
            _, evs = sim.step()
            if any(e["reason"] == "cm_spoof" for e in evs):
                spoofed = True
                break
        self.assertTrue(spoofed)
        self.assertEqual(sim.outbound_salvos, [])

        # Launch third torpedo without flare/PD obstacles + verify continuous checkpoint + impact hit!
        sim.countermeasures.clear()
        for _ in range(45):
            sim.step()
        acks_fire2, _ = sim.step([self._cmd(sim, "o", 5, "ops", action="launch_torpedo", params={"target_id": "raider_corsair"})])
        self.assertEqual(acks_fire2[0]["status"], "accepted")
        ckpt = sim.export_checkpoint(continuous=True)
        resumed = Simulation.from_checkpoint(ckpt, solo_mode=False, epoch=sim.epoch, resume_armed=True)
        hit_target = False
        for _ in range(360):
            _, evs_a = sim.step()
            _, evs_r = resumed.step()
            self.assertEqual(sim.outbound_salvos, resumed.outbound_salvos)
            if any(e["reason"] == "target_subsystem_hit" for e in evs_a):
                hit_target = True
                break
        self.assertTrue(hit_target)
        self.assertGreater(resumed.npc_hit_seq, 0)

    def test_pvp_ship_to_ship_torpedo_pd_defense_and_shipos_rearm(self):
        # In skirmish_pvp_01: rocinante shoots torpedo from 1400 m -> opfor DEFEND_POINT intercepts once inside 900 m!
        sim = Simulation("skirmish_pvp_01", epoch="pvptrp14", solo_mode=False)
        sim.step([
            self._cmd(sim, "a_h", 1, "claim", seat="helm"),
            self._cmd(sim, "a_o", 1, "claim", seat="ops"),
            self._cmd(sim, "b_o", 1, "select_ship", ship_id="opfor_corvette"),
        ])
        sim.step([
            self._cmd(sim, "b_o", 2, "claim", seat="ops"),
            self._cmd(sim, "b_o", 3, "ops", action="set_policy", params={"policy": "DEFEND_POINT"}),
        ])
        sim.ships["rocinante"].motion.position = (3500.0, 120.0, 0.0)
        sim.step([self._cmd(sim, "a_o", 2, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
        acks_s, _ = sim.step([self._cmd(sim, "a_o", 3, "shipos", line="torpedo opfor_corvette")])
        self.assertEqual(acks_s[0]["status"], "accepted")
        self.assertEqual(len(sim.ships["opfor_corvette"].salvos), 1)
        intercepted = False
        for _ in range(240):
            _, evs = sim.step()
            if any(e["reason"] == "pd_intercept" and e.get("ship_id") == "opfor_corvette" for e in evs):
                intercepted = True
                break
        self.assertTrue(intercepted)
        self.assertEqual(sim.ships["opfor_corvette"].policy.intercepts, 1)

        # Phrase parser covers torpedo, dock align, and ack alerts
        p_acts = parse_phrase("fire torpedo at corsair_01 then dock align tycho_depot")
        self.assertEqual([a["kind"] for a in p_acts], ["ops", "assist"])
        self.assertEqual(p_acts[0]["action"], "launch_torpedo")
        self.assertEqual(p_acts[1]["params"]["mode"], "DOCK_ALIGN")
        self.assertEqual(p_acts[1]["params"]["target_id"], "tycho_depot")

        # Rearm service refills torpedo_ammo cleanly
        sec = Simulation("sector_01", hull_id="corvette_escort", epoch="rearm14", solo_mode=True)
        sec.step([self._cmd(sec, "h", 1, "claim", seat="helm"), self._cmd(sec, "h", 2, "claim", seat="engineering")])
        sec.systems.torpedo_ammo = 1
        sec.motion.position = (1802.5, 5.0, 0.0)
        sec.motion.velocity = (0.0, 0.0, 0.0)
        sec.motion.q = (1.0, 0.0, 0.0, 0.0)
        sec.step([self._cmd(sec, "h", 3, "input")])
        sec.step([self._cmd(sec, "h", 4, "dock_latch")])
        sec.step([self._cmd(sec, "h", 5, "service", action="rearm", params={})])
        for _ in range(100):
            sec.step()
        self.assertEqual(sec.snapshot()["torpedo_ammo"], 8)
