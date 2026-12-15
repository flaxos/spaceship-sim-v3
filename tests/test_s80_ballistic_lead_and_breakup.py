"""Sprint 80 (ADR-074) tests: Ballistic lead telemetry, precision subsystem aiming, kill breakup events & wire budget."""
from __future__ import annotations

import json
import math
import unittest

from flight_lab.api_gateway import SECTION_KEYS
from flight_lab.balance import DIFFICULTY_PRESETS
from flight_lab.motion import Motion


def _yaw_q(angle_rad: float) -> tuple[float, float, float, float]:
    half = angle_rad * 0.5
    return (math.cos(half), 0.0, 0.0, math.sin(half))
from flight_lab.policy import (
    FIXED_BORE_CONE_RAD,
    PRECISION_BORE_CONE_RAD,
    PRECISION_DAMAGE_MULT,
    RAILGUN_SLUG_SPEED_MPS,
    forward_boresight,
    forward_boresight_solution,
)
from flight_lab.simulation import Simulation


class Sprint80BallisticLeadAndBreakupTests(unittest.TestCase):
    def _cmd(self, sim: Simulation, seq: int, kind: str, **extra):
        msg = {
            "v": 2,
            "type": kind,
            "session": "s80_pilot",
            "epoch": sim.epoch,
            "seq": seq,
            "seen_tick": sim.tick,
        }
        if kind in ("input", "arm"):
            msg.setdefault("throttle", 0.0)
            msg.setdefault("translation", [0.0, 0.0, 0.0])
            msg.setdefault("rate", [0.0, 0.0, 0.0])
        msg.update(extra)
        return ("s80_pilot", msg)

    def test_forward_boresight_solution_precision_cone_and_lead_vector(self):
        motion = Motion(position=(0.0, 0.0, 0.0), velocity=(0.0, 0.0, 0.0), q=(1.0, 0.0, 0.0, 0.0))
        tracks = {
            "corsair_raider": {
                "id": "corsair_raider",
                "kind": "ship",
                "hostile": True,
                "lost": False,
                "bearing_only": False,
                "position_m": [2400.0, 0.0, 0.0],
                "velocity_mps": [0.0, 300.0, 0.0],
            }
        }
        sol = forward_boresight_solution(motion, tracks, "corsair_raider")
        self.assertIsNotNone(sol)
        self.assertEqual(sol["target_id"], "corsair_raider")
        # Target moves +300 m/s in Y over ~0.4s TOF -> lead_pos_m[1] ~ +120 m
        self.assertGreater(sol["lead_pos_m"][1], 100.0)
        self.assertAlmostEqual(sol["tof_s"], 2400.0 / RAILGUN_SLUG_SPEED_MPS, delta=0.05)

        # Aim directly at the computed lead point -> both aligned and precision True
        lx, ly, lz = sol["lead_pos_m"]
        yaw_lead = math.atan2(ly, lx)
        motion.q = _yaw_q(yaw_lead)
        sol_exact = forward_boresight_solution(motion, tracks, "corsair_raider")
        self.assertTrue(sol_exact["aligned"])
        self.assertTrue(sol_exact["precision"])
        self.assertLessEqual(sol_exact["err_rad"], PRECISION_BORE_CONE_RAD)

        # Preserve exact 4-tuple contract of forward_boresight()
        tid, err_rad, err_deg, aligned = forward_boresight(motion, tracks, "corsair_raider")
        self.assertEqual(tid, "corsair_raider")
        self.assertTrue(aligned)
        self.assertLess(err_deg, 0.1)

        # Yaw 2.2 deg off lead: inside fixed 2.58 deg cone, OUTSIDE 1.80 deg precision cone
        motion.q = _yaw_q(yaw_lead + math.radians(2.2))
        sol_mid = forward_boresight_solution(motion, tracks, "corsair_raider")
        self.assertTrue(sol_mid["aligned"])
        self.assertFalse(sol_mid["precision"])
        self.assertGreater(sol_mid["err_rad"], PRECISION_BORE_CONE_RAD)
        self.assertLessEqual(sol_mid["err_rad"], FIXED_BORE_CONE_RAD)

        # Yaw 4.0 deg off lead: outside both cones
        motion.q = _yaw_q(yaw_lead + math.radians(4.0))
        sol_out = forward_boresight_solution(motion, tracks, "corsair_raider")
        self.assertFalse(sol_out["aligned"])
        self.assertFalse(sol_out["precision"])

    def test_railgun_precision_cone_inside_vs_glancing_fallback(self):
        sim = Simulation("knife_fight_01", epoch="s80_rg", solo_mode=True)
        sim.step([
            self._cmd(sim, 1, "claim", seat="helm"),
            self._cmd(sim, 2, "claim", seat="ops"),
        ])
        sim.step([
            self._cmd(sim, 3, "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0]),
            self._cmd(sim, 4, "arm"),
        ])
        vanguard = sim.ships["vanguard"]
        raider = sim.ships["corsair_raider"]
        vanguard.motion.position = (0.0, 0.0, 0.0)
        vanguard.motion.velocity = (0.0, 0.0, 0.0)
        vanguard.motion.q = (1.0, 0.0, 0.0, 0.0)
        raider.motion.position = (600.0, 0.0, 0.0)
        raider.motion.velocity = (0.0, 0.0, 0.0)
        raider.policy.set_policy("TRACK_ONLY", "ai", "ops", tracks={})

        # Select drive_a as target subsystem and fire dead-on (0.0 deg <= 1.80 deg -> precision!)
        sim.step([self._cmd(sim, 5, "ops", action="target_subsystem", params={"subsystem": "drive_a"})])
        base_dmg = float(vanguard.systems.railgun_damage)
        ack, evs = sim.step([self._cmd(sim, 6, "fire")])
        self.assertEqual(ack[0]["status"], "accepted")
        rg_ev = next(e for e in evs if e.get("reason") == "railgun_fired")
        self.assertTrue(rg_ev.get("precision"), f"Expected precision flag on railgun_fired: {rg_ev}")
        self.assertEqual(rg_ev.get("target_subsystem"), "drive_a")
        self.assertAlmostEqual(sim.projectiles[-1]["damage"], round(base_dmg * PRECISION_DAMAGE_MULT, 4), places=4)

        hit_evs = []
        for _ in range(15):
            _, step_evs = sim.step([])
            hit_evs.extend(e for e in step_evs if e.get("reason") == "target_subsystem_hit")
        self.assertTrue(hit_evs, "Expected precision railgun impact event on corsair_raider")
        self.assertEqual(hit_evs[0]["subsystem"], "drive_a")
        self.assertTrue(hit_evs[0]["precision"])
        self.assertLess(hit_evs[0]["health_after"], 1.0)
        self.assertAlmostEqual(hit_evs[0]["damage"], round(base_dmg * PRECISION_DAMAGE_MULT, 3), places=2)

        # Now yaw 2.2 deg off boresight (aligned <= 2.58 deg, NOT precision > 1.80 deg) -> glancing standard hit
        vanguard.policy.engage_cooldown_ticks = 0
        vanguard.motion.q = _yaw_q(math.radians(2.2))
        ack2, evs2 = sim.step([self._cmd(sim, 7, "fire")])
        self.assertEqual(ack2[0]["status"], "accepted")
        rg_ev2 = next(e for e in evs2 if e.get("reason") == "railgun_fired")
        self.assertFalse(rg_ev2.get("precision", False))
        self.assertIsNone(sim.projectiles[-1]["target_subsystem"])
        self.assertAlmostEqual(sim.projectiles[-1]["damage"], round(base_dmg, 4), places=4)

    def test_guided_missile_precision_bonus_with_solid_lock(self):
        sim = Simulation("knife_fight_01", epoch="s80_msl", solo_mode=True)
        sim.step([
            self._cmd(sim, 1, "claim", seat="helm"),
            self._cmd(sim, 2, "claim", seat="ops"),
        ])
        sim.step([
            self._cmd(sim, 3, "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0]),
            self._cmd(sim, 4, "arm"),
        ])
        vanguard = sim.ships["vanguard"]
        raider = sim.ships["corsair_raider"]
        vanguard.motion.position = (0.0, 0.0, 0.0)
        vanguard.motion.velocity = (0.0, 0.0, 0.0)
        vanguard.motion.q = (1.0, 0.0, 0.0, 0.0)
        raider.motion.position = (1500.0, 0.0, 0.0)
        raider.motion.velocity = (0.0, 0.0, 0.0)
        raider.systems.pd_ammo = 0
        raider.systems.cm_ammo = 0
        vanguard.systems.pd_ammo = 0
        raider.ai_profile = None
        raider.policy.set_policy("TRACK_ONLY", "ai", "ops", tracks={})
        vanguard.policy.set_policy("TRACK_ONLY", "s80_pilot", "ops", tracks={})

        sim.step([
            self._cmd(sim, 5, "ops", action="designate", params={"target_id": "corsair_raider"}),
            self._cmd(sim, 6, "ops", action="target_subsystem", params={"subsystem": "reactor"}),
        ])
        # Hold until fire-control achieves SOLID lock
        for _ in range(180):
            sim.step([])
            if vanguard.fc_state == "LOCKED":
                break
        self.assertEqual(vanguard.fc_state, "LOCKED")
        raider.motion.position = (1500.0, 0.0, 0.0)
        raider.motion.velocity = (0.0, 0.0, 0.0)
        sim.projectiles.clear()

        ack, _ = sim.step([self._cmd(sim, 7, "ops", action="launch_ordnance", params={"target_id": "corsair_raider"})])
        self.assertEqual(ack[0]["status"], "accepted")
        salvo = raider.salvos[-1]
        self.assertTrue(salvo["precision"])
        self.assertEqual(salvo["target_subsystem"], "reactor")
        self.assertAlmostEqual(salvo["damage"], round(0.42 * PRECISION_DAMAGE_MULT, 4), places=4)

        hit_evs = []
        for _ in range(360):
            _, evs = sim.step([])
            hit_evs.extend(e for e in evs if e.get("reason") == "target_subsystem_hit" and e.get("target_id") == "corsair_raider")
            if hit_evs:
                break
        self.assertTrue(hit_evs, "Expected guided missile target_subsystem_hit on corsair_raider")
        self.assertEqual(hit_evs[0]["subsystem"], "reactor")
        self.assertTrue(hit_evs[0]["precision"])

    def test_kill_breakup_events_on_contact_and_ship_actor(self):
        # 1. ShipActor kill via reactor -> reactor_breach + pre-kill position/velocity
        sim = Simulation("knife_fight_01", epoch="s80_kill_ship", solo_mode=True)
        sim.step([
            self._cmd(sim, 1, "claim", seat="helm"),
            self._cmd(sim, 2, "claim", seat="ops"),
        ])
        sim.step([
            self._cmd(sim, 3, "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0]),
            self._cmd(sim, 4, "arm"),
        ])
        vanguard = sim.ships["vanguard"]
        raider = sim.ships["corsair_raider"]
        vanguard.motion.position = (0.0, 0.0, 0.0)
        vanguard.motion.velocity = (0.0, 0.0, 0.0)
        vanguard.motion.q = (1.0, 0.0, 0.0, 0.0)
        raider.motion.position = (480.0, 0.0, 0.0)
        raider.motion.velocity = (15.0, 0.0, 0.0)
        raider.policy.set_policy("TRACK_ONLY", "ai", "ops", tracks={})
        raider.subsystems.node("reactor").health = 0.25

        sim.step([self._cmd(sim, 5, "ops", action="target_subsystem", params={"subsystem": "reactor"})])
        sim.step([self._cmd(sim, 6, "fire")])
        kill_evs = []
        for _ in range(20):
            _, evs = sim.step([])
            kill_evs.extend(e for e in evs if e.get("reason") == "target_neutralized")
        self.assertTrue(kill_evs, "Expected target_neutralized on ShipActor kill")
        self.assertEqual(kill_evs[0]["target_id"], "corsair_raider")
        self.assertEqual(kill_evs[0]["kill_kind"], "reactor_breach")
        self.assertEqual(len(kill_evs[0]["position_m"]), 3)
        self.assertEqual(len(kill_evs[0]["velocity_mps"]), 3)
        self.assertGreater(kill_evs[0]["velocity_mps"][0], 10.0)

        # 2. Contact kill via drive_a + pd_turret already offline and finishing drive_b -> mobility_kill
        enc = Simulation("encounter_01", epoch="s80_kill_contact", solo_mode=True)
        enc.step([
            self._cmd(enc, 1, "claim", seat="helm"),
            self._cmd(enc, 2, "claim", seat="ops"),
        ])
        enc.step([
            self._cmd(enc, 3, "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0]),
            self._cmd(enc, 4, "arm"),
        ])
        ship = enc.primary_ship
        ship.motion.position = (0.0, 0.0, 0.0)
        ship.motion.velocity = (0.0, 0.0, 0.0)
        ship.motion.q = (1.0, 0.0, 0.0, 0.0)
        hostile = next(c for c in enc.contacts if c.get("hostile"))
        hostile["position_m"] = [450.0, 0.0, 0.0]
        hostile["velocity_mps"] = [25.0, 0.0, 0.0]
        hostile["subsystems"].node("drive_a").health = 0.0
        hostile["subsystems"].node("drive_a").status = "DESTROYED"
        hostile["subsystems"].node("pd_turret").health = 0.0
        hostile["subsystems"].node("pd_turret").status = "DESTROYED"
        hostile["subsystems"].node("drive_b").health = 0.25

        enc.step([self._cmd(enc, 5, "ops", action="target_subsystem", params={"subsystem": "drive_b"})])
        enc.step([self._cmd(enc, 6, "fire")])
        ckill_evs = []
        for _ in range(20):
            _, evs = enc.step([])
            ckill_evs.extend(e for e in evs if e.get("reason") == "target_neutralized")
        self.assertTrue(ckill_evs, "Expected target_neutralized on contact mobility kill")
        self.assertEqual(ckill_evs[0]["kill_kind"], "mobility_kill")
        self.assertEqual(len(ckill_evs[0]["position_m"]), 3)
        self.assertAlmostEqual(ckill_evs[0]["velocity_mps"][0], 25.0, delta=2.0)

    def test_wire_budget_idle_snapshot_and_gateway_sections(self):
        sandbox = Simulation("sector_sandbox_v2", epoch="s80_idle")
        sandbox.step([])
        snap_idle = sandbox.snapshot_for(sandbox.primary_ship_id)
        encoded = json.dumps(snap_idle, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(encoded), 15_000, f"Idle sector_sandbox_v2 snapshot exceeded 15 KB: {len(encoded)} B")
        self.assertNotIn("boresight_lead_pos_m", snap_idle)

        kf = Simulation("knife_fight_01", epoch="s80_lead")
        kf.step([])
        snap_kf = kf.snapshot_for("vanguard")
        self.assertIn("boresight_precision", snap_kf)
        self.assertIn("boresight_lead_pos_m", snap_kf)
        self.assertEqual(len(snap_kf["boresight_lead_pos_m"]), 3)
        self.assertIn("boresight_tof_s", snap_kf)
        self.assertGreater(snap_kf["boresight_tof_s"], 0.0)

        for key in ("boresight_precision", "boresight_lead_pos_m", "boresight_tof_s"):
            self.assertIn(key, SECTION_KEYS["tracks"])
            self.assertIn(key, SECTION_KEYS["weapons"])

    def test_balance_preset_lore_copy_cleaned(self):
        self.assertIn("belter_hardcore", DIFFICULTY_PRESETS)
        self.assertEqual(DIFFICULTY_PRESETS["belter_hardcore"]["title"], "Hardcore Belt Spacer")


if __name__ == "__main__":
    unittest.main()
