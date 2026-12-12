"""Sprint 46 (ADR-050): Python authoritative nav_guidance, braking kinematics, CPA & unified symbol grammar tests."""
from __future__ import annotations

import json
import math
from pathlib import Path
import unittest

from flight_lab.nav_guidance import compute_cpa_threats, compute_nav_guidance
from flight_lab.simulation import DT, Simulation
from flight_lab.wire import (
    apply_v3_frame,
    make_v3_delta,
    make_v3_keyframe,
    strip_static_snapshot,
)

ROOT = Path(__file__).resolve().parents[1]
ALL_SIX_HULLS = (
    "kestrel_recon",
    "lab_courier",
    "heavy_tug",
    "corvette_escort",
    "morrigan_patrol",
    "bastion_gunship",
)


class Sprint46NavGuidanceTests(unittest.TestCase):
    def test_braking_distance_and_flip_lead_across_all_6_hulls(self) -> None:
        v_close = 60.0
        for hull_id in ALL_SIX_HULLS:
            sim = Simulation("sector_01", epoch=f"s46_{hull_id}", hull_id=hull_id)
            ship = sim.primary_ship
            # Point directly toward primary target (along +X) at 4000 m closing at 60 m/s
            tgt_id = sim.primary_target_id(ship)
            tgt = sim.find_entity(tgt_id, exclude_ship=ship.ship_id)
            tx, ty, tz = float(tgt["position_m"][0]), float(tgt["position_m"][1]), float(tgt["position_m"][2])
            tvx, tvy, tvz = (float(x) for x in tgt.get("velocity_mps", (0.0, 0.0, 0.0)))
            ship.motion.position = (tx - 4000.0, ty, tz)
            ship.motion.velocity = (tvx + v_close, tvy, tvz)
            ship.motion.q = (1.0, 0.0, 0.0, 0.0)  # Nose along +X (prograde)
            ship.motion.omega_body = (0.0, 0.0, 0.0)
            sim._refresh_all_tracks()

            snap = sim.snapshot_for(ship.ship_id)
            ng = snap["nav_guidance"]
            a_expected = ship.systems.max_acceleration(DT)
            self.assertTrue(ng["brake_capable"], hull_id)
            self.assertAlmostEqual(ng["a_max_mps2"], a_expected, delta=max(0.01, a_expected * 0.01), msg=hull_id)

            d_burn_analytic = (v_close * v_close) / (2.0 * a_expected)
            rel_err = abs(ng["d_brake_burn_m"] - d_burn_analytic) / max(1.0, d_burn_analytic)
            self.assertLess(rel_err, 0.02, f"{hull_id}: braking distance error {rel_err:.4f} >= 2%")
            self.assertGreater(ng["t_flip_s"], 1.0, f"{hull_id}: prograde flip time must be positive")
            self.assertAlmostEqual(ng["d_stop_m"], ng["d_brake_burn_m"] + ng["d_flip_lead_m"], delta=0.3, msg=hull_id)
            self.assertFalse(ng["flying_aft"], hull_id)
            self.assertFalse(ng["retro_locked"], hull_id)
            self.assertLess(ng["prograde_err_deg"], 1.0, hull_id)
            self.assertGreater(ng["retro_err_deg"], 179.0, hull_id)

    def test_180_degree_flip_retrograde_lock_and_braking_states(self) -> None:
        sim = Simulation("tutorial_01", epoch="s46_flip", hull_id="corvette_escort")
        ship = sim.primary_ship
        # nav_beacon is at (600, 4, 0); place ship at (-600, 4, 0) closing along +X at 60 m/s
        ship.motion.position = (-600.0, 4.0, 0.0)
        ship.motion.velocity = (60.0, 0.0, 0.0)
        # Rotate 180 deg around Z so nose faces -X (exact retrograde)
        ship.motion.q = (0.0, 0.0, 0.0, 1.0)
        ship.delivered = 0.75
        sim._refresh_all_tracks()

        snap = sim.snapshot_for(ship.ship_id)
        ng = snap["nav_guidance"]
        self.assertTrue(ng["flying_aft"])
        self.assertTrue(ng["retro_locked"])
        self.assertLessEqual(ng["retro_err_deg"], 0.2)
        self.assertGreaterEqual(ng["prograde_err_deg"], 179.8)
        self.assertEqual(ng["t_flip_s"], 0.0)
        self.assertEqual(ng["d_flip_lead_m"], 0.0)
        self.assertEqual(ng["brake_state"], "BRAKING")
        self.assertGreater(ng["decel_live_mps2"], 0.1)
        expected_live_t = 60.0 / (ship.systems.max_acceleration(DT) * 0.75)
        self.assertAlmostEqual(ng["t_stop_live_s"], expected_live_t, delta=0.25)

        # Near-zero speed while still braking tail-first -> CUT_READY
        ship.motion.velocity = (1.6, 0.0, 0.0)
        ng_cut = sim.snapshot_for(ship.ship_id)["nav_guidance"]
        self.assertEqual(ng_cut["brake_state"], "CUT_READY")

        # Facing forward with way too much speed inside stopping distance -> OVERSHOOT
        ship.motion.position = (520.0, 4.0, 0.0)
        ship.motion.velocity = (95.0, 0.0, 0.0)
        ship.motion.q = (1.0, 0.0, 0.0, 0.0)
        ship.delivered = 0.0
        ng_over = sim.snapshot_for(ship.ship_id)["nav_guidance"]
        self.assertEqual(ng_over["brake_state"], "OVERSHOOT")
        self.assertLess(ng_over["brake_margin_m"], 0.0)

    def test_thermal_derate_and_fuel_exhaustion_update_braking_authority(self) -> None:
        sim = Simulation("tutorial_01", epoch="s46_therm", hull_id="corvette_escort")
        ship = sim.primary_ship
        ship.motion.position = (-1400.0, 4.0, 0.0)
        ship.motion.velocity = (50.0, 0.0, 0.0)
        ship.motion.q = (0.0, 0.0, 0.0, 1.0)
        sim._refresh_all_tracks()

        cool_ng = sim.snapshot_for(ship.ship_id)["nav_guidance"]
        # Heat drive above warning threshold to induce genuine thermal derating
        ship.systems.drive_temp_k = ship.systems.t_warn_k + 0.75 * (ship.systems.t_trip_k - ship.systems.t_warn_k)
        hot_ng = sim.snapshot_for(ship.ship_id)["nav_guidance"]
        self.assertLess(hot_ng["a_max_mps2"], cool_ng["a_max_mps2"])
        self.assertGreater(hot_ng["d_stop_m"], cool_ng["d_stop_m"])

        # Exhaust main fuel -> NO_BRAKE
        ship.systems.main_fuel_kg = 0.0
        dry_ng = sim.snapshot_for(ship.ship_id)["nav_guidance"]
        self.assertFalse(dry_ng["brake_capable"])
        self.assertEqual(dry_ng["brake_state"], "NO_BRAKE")
        self.assertIsNone(dry_ng["d_stop_m"])

    def test_cpa_threats_strict_fow_and_risk_classification(self) -> None:
        ship_pos = (0.0, 0.0, 0.0)
        ship_vel = (50.0, 0.0, 0.0)
        tracks = {
            "hostile_intercept": {
                "kind": "hostile",
                "hostile": True,
                "lost": False,
                "bearing_only": False,
                "position_m": [1500.0, 60.0, -240.0],
                "velocity_mps": [-10.0, 0.0, 9.6],  # Converges to ~60m CPA in 25s
            },
            "lost_bandit": {
                "kind": "hostile",
                "hostile": True,
                "lost": True,
                "bearing_only": False,
                "position_m": [400.0, 0.0, 0.0],
                "velocity_mps": [-40.0, 0.0, 0.0],
            },
            "passive_ir_only": {
                "kind": "hostile",
                "hostile": True,
                "lost": False,
                "bearing_only": True,
                "bearing_unit": [1.0, 0.0, 0.0],
            },
            "distant_freighter": {
                "kind": "ship",
                "hostile": False,
                "lost": False,
                "bearing_only": False,
                "position_m": [2000.0, 320.0, 120.0],
                "velocity_mps": [0.0, 0.0, 0.0],  # Passes at ~341m in 40s -> CAUTION
            },
        }
        threats = compute_cpa_threats(ship_pos, ship_vel, tracks)
        ids = [t["id"] for t in threats]
        self.assertIn("hostile_intercept", ids)
        self.assertIn("distant_freighter", ids)
        self.assertNotIn("lost_bandit", ids, "Lost tracks must never leak into CPA threats")
        self.assertNotIn("passive_ir_only", ids, "Bearing-only tracks must never leak into CPA threats")
        self.assertEqual(threats[0]["id"], "hostile_intercept")
        self.assertEqual(threats[0]["risk"], "CRITICAL")
        self.assertAlmostEqual(threats[0]["cpa_m"], 60.0, delta=5.0)
        self.assertAlmostEqual(threats[0]["t_cpa_s"], 25.0, delta=1.0)
        self.assertAlmostEqual(threats[0]["rel_alt_m"], -240.0, delta=0.1)
        self.assertEqual(threats[1]["risk"], "CAUTION")

    def test_snapshot_purity_wire_v3_roundtrip_and_tokens_v2_1(self) -> None:
        sim = Simulation("encounter_01", epoch="s46_v3", solo_mode=True)
        s1 = sim.snapshot_for(sim.primary_ship_id)
        s2 = sim.snapshot_for(sim.primary_ship_id)
        self.assertEqual(s1, s2, "Snapshot double-read must remain strictly pure")
        self.assertIn("nav_guidance", s1)

        # Wire v=3 lossless roundtrip and compact payload budget
        static_meta = {"scenario": {}, "ships": {sim.primary_ship_id: {}}}
        w0 = strip_static_snapshot(s1, static_meta)
        w0["session"] = "s46"
        k0 = make_v3_keyframe(w0)
        rec0 = apply_v3_frame(None, k0, static_meta)
        self.assertEqual(rec0["nav_guidance"], s1["nav_guidance"])

        sim.step()
        s_next = sim.snapshot_for(sim.primary_ship_id)
        w1 = strip_static_snapshot(s_next, static_meta)
        w1["session"] = "s46"
        delta = make_v3_delta(w0, w1)
        rec1 = apply_v3_frame(rec0, delta, static_meta)
        self.assertEqual(rec1["nav_guidance"], s_next["nav_guidance"])
        ng_bytes = len(json.dumps(s1["nav_guidance"], separators=(",", ":")).encode("utf-8"))
        self.assertLess(ng_bytes, 650, f"nav_guidance JSON too large: {ng_bytes} bytes")

        # Verify tokens.json v2.1 ADR-050 symbol grammar matches ExpanseTokens & palettes
        tokens = json.loads((ROOT / "cockpit" / "theme" / "tokens.json").read_text(encoding="utf-8"))
        self.assertEqual(tokens.get("version"), "2.1.0")
        self.assertEqual(tokens.get("adr"), "ADR-050")
        symbols = tokens.get("symbols", {})
        self.assertEqual(symbols.get("prograde"), {"shape": "circle_fins", "token": "accent_teal"})
        self.assertEqual(symbols.get("retrograde"), {"shape": "circle_cross_fins", "token": "danger"})
        self.assertEqual(symbols.get("retro_lock"), {"shape": "lock_ring", "token": "accent_green"})
        self.assertEqual(symbols.get("cpa_risk"), {"shape": "double_diamond", "token": "alert_red"})
        for mode, pal in tokens["palettes"].items():
            for sym_name, spec in symbols.items():
                self.assertIn(spec["token"], pal, f"{sym_name} token missing from {mode}")
        # Verify HUD & Navball share identical Coral Red retrograde token in DEFAULT
        self.assertEqual(tokens["palettes"]["DEFAULT"]["danger"], "#fd826b")


if __name__ == "__main__":
    unittest.main()
