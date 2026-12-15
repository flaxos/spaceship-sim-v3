"""PU-06 Gates G2 & G3 tests: Lambert/finite-burn planner, 45-min disconnected burn, crash injection & Ceres 700->1000 km latch (A09-A14, A17-A20, A31)."""
from __future__ import annotations

import math
from pathlib import Path
import tempfile
import unittest

from flight_lab.motion import norm, sub
from flight_lab.universe.autonomy import AutonomyController
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.engineering import ShipEngineeringState
from flight_lab.universe.ephemeris import (
    CERES_GM_M3_S2,
    CERES_HIGH_DEPOT_RADIUS_M,
    CERES_LOW_DEPOT_RADIUS_M,
    build_sol_ceres_catalogue,
)
from flight_lab.universe.planner import plan_continuous_burn, plan_station_transfer, solve_lambert_universal
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.scheduler import HybridPropagationScheduler, HybridShipNode
from flight_lab.universe.storage import UniverseStore


class PU06NavigationAndAutonomyTests(unittest.TestCase):
    def _make_ceres_orbit_node(self, ship_id: str = "hesper_01") -> HybridShipNode:
        v_circ = math.sqrt(CERES_GM_M3_S2 / CERES_LOW_DEPOT_RADIUS_M)
        return HybridShipNode(
            ship_id=ship_id,
            primary_body_id="ceres",
            epoch_ns=0,
            position_m=(CERES_LOW_DEPOT_RADIUS_M, 0.0, 0.0),
            velocity_mps=(0.0, v_circ, 0.0),
            fidelity="ACTIVE",
            profile=get_propulsion_profile("ceres_courier_ntr"),
            engineering=ShipEngineeringState(
                dry_mass_kg=3_800.0, main_fuel_kg=900.0, main_fuel_cap_kg=1_200.0,
                rcs_fuel_kg=120.0, reactor_power_w=500_000.0, radiator_area_m2=40.0,
            ),
        )

    def test_a09_a11_a12_45min_disconnected_burn_and_multi_point_crash_injection(self) -> None:
        cat = build_sol_ceres_catalogue()
        t_45m_ns = 2700 * NS_PER_SECOND

        # Run 1: Continuously connected control stepped in 60s ticks
        s_conn = HybridPropagationScheduler(cat)
        n_conn = self._make_ceres_orbit_node("hesper_01")
        s_conn.add_node(n_conn)
        a_conn = AutonomyController(cat, s_conn, universe_id="u-g2")
        c1 = plan_continuous_burn(n_conn, duration_s=2700.0, throttle=0.65)["candidate"]
        mp_conn = a_conn.propose_candidate(c1)
        self.assertTrue(a_conn.approve_plan(mp_conn.candidate.plan_id, "acc_cap", {"candidate_hash": c1.candidate_hash})["ok"])
        for step_min in range(1, 46):
            a_conn.advance_ship_to("hesper_01", step_min * 60 * NS_PER_SECOND)
        self.assertEqual(mp_conn.status, "COMPLETED")

        # Run 2: Completely disconnected single-jump 45-min run -> EXACT parity!
        s_disc = HybridPropagationScheduler(cat)
        n_disc = self._make_ceres_orbit_node("hesper_01")
        s_disc.add_node(n_disc)
        a_disc = AutonomyController(cat, s_disc, universe_id="u-g2")
        c2 = plan_continuous_burn(n_disc, duration_s=2700.0, throttle=0.65)["candidate"]
        mp_disc = a_disc.propose_candidate(c2)
        self.assertTrue(a_disc.approve_plan(mp_disc.candidate.plan_id, "acc_cap", {"candidate_hash": c2.candidate_hash})["ok"])
        a_disc.advance_ship_to("hesper_01", t_45m_ns)
        self.assertEqual(mp_disc.status, "COMPLETED")

        self.assertLessEqual(norm(sub(n_conn.position_m, n_disc.position_m)), 1e-3)
        self.assertLessEqual(norm(sub(n_conn.velocity_mps, n_disc.velocity_mps)), 1e-6)
        self.assertAlmostEqual(n_conn.engineering.main_fuel_kg, n_disc.engineering.main_fuel_kg, places=6)
        self.assertAlmostEqual(mp_conn.progress.delivered_impulse_n_s, mp_disc.progress.delivered_impulse_n_s, places=4)

        # Run 3: Crash injection across 5 points (pre-approval, post-approval, 15m, 30m, 45m) -> ZERO duplicate impulse/fuel!
        s_cr = HybridPropagationScheduler(cat)
        n_cr = self._make_ceres_orbit_node("hesper_01")
        s_cr.add_node(n_cr)
        a_cr = AutonomyController(cat, s_cr, universe_id="u-g2")
        c3 = plan_continuous_burn(n_cr, duration_s=2700.0, throttle=0.65)["candidate"]
        a_cr.propose_candidate(c3)

        def _simulate_crash_and_restart(ctrl: AutonomyController) -> AutonomyController:
            snap = ctrl.export_state()
            fresh_sched = HybridPropagationScheduler(cat)
            fresh_ctrl = AutonomyController(cat, fresh_sched, universe_id="u-g2")
            fresh_ctrl.restore_state(snap)
            return fresh_ctrl

        # Crash #1: before approval
        a_cr = _simulate_crash_and_restart(a_cr)
        self.assertTrue(a_cr.approve_plan(c3.plan_id, "acc_cap", {"candidate_hash": c3.candidate_hash})["ok"])
        # Crash #2: after approval, before ignition
        a_cr = _simulate_crash_and_restart(a_cr)
        a_cr.advance_ship_to("hesper_01", 900 * NS_PER_SECOND)  # 15 min mid-burn
        # Crash #3: mid-burn at 15 min
        a_cr = _simulate_crash_and_restart(a_cr)
        a_cr.advance_ship_to("hesper_01", 1800 * NS_PER_SECOND)  # 30 min mid-burn
        # Crash #4: mid-burn at 30 min
        a_cr = _simulate_crash_and_restart(a_cr)
        a_cr.advance_ship_to("hesper_01", t_45m_ns)  # 45 min completion
        # Crash #5: at completion boundary + redundant advance call (must not re-fire!)
        a_cr = _simulate_crash_and_restart(a_cr)
        a_cr.advance_ship_to("hesper_01", t_45m_ns)

        n_cr_end = a_cr.scheduler.nodes["hesper_01"]
        mp_cr_end = a_cr.plans[c3.plan_id]
        self.assertEqual(mp_cr_end.status, "COMPLETED")
        self.assertLessEqual(norm(sub(n_conn.position_m, n_cr_end.position_m)), 1e-3)
        self.assertLessEqual(norm(sub(n_conn.velocity_mps, n_cr_end.velocity_mps)), 1e-6)
        self.assertAlmostEqual(n_conn.engineering.main_fuel_kg, n_cr_end.engineering.main_fuel_kg, places=6)
        self.assertAlmostEqual(mp_conn.progress.delivered_impulse_n_s, mp_cr_end.progress.delivered_impulse_n_s, places=4)
        self.assertAlmostEqual(mp_conn.progress.consumed_propellant_kg, mp_cr_end.progress.consumed_propellant_kg, places=6)

    def test_a10_hard_cut_no_auto_resume_approval_guards_and_reserve_hold(self) -> None:
        cat = build_sol_ceres_catalogue()
        sched = HybridPropagationScheduler(cat)
        node = self._make_ceres_orbit_node("hesper_01")
        sched.add_node(node)
        ctrl = AutonomyController(cat, sched, universe_id="u-cut")

        cand = plan_continuous_burn(node, duration_s=600.0, throttle=0.8)["candidate"]
        mp = ctrl.propose_candidate(cand)

        # Mismatched candidate_hash MUST be rejected!
        bad_h = ctrl.approve_plan(cand.plan_id, "acc_cap", {"candidate_hash": "wrong_hash"})
        self.assertFalse(bad_h["ok"])
        self.assertEqual(bad_h["reason"], "candidate_hash_mismatch")

        # Valid approval succeeds; second active plan conflict rejected!
        self.assertTrue(ctrl.approve_plan(cand.plan_id, "acc_cap", {"candidate_hash": cand.candidate_hash, "min_fuel_reserve_kg": 865.0})["ok"])
        cand2 = plan_continuous_burn(node, duration_s=120.0, throttle=0.5)["candidate"]
        ctrl.propose_candidate(cand2)
        conflict = ctrl.approve_plan(cand2.plan_id, "acc_cap", {"candidate_hash": cand2.candidate_hash})
        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["reason"], "one_active_plan_conflict")

        # Run 60s -> hard_cut -> advance 300s: plan MUST remain HOLDING with zero fuel burned!
        ctrl.advance_ship_to("hesper_01", 60 * NS_PER_SECOND)
        cut = ctrl.hard_cut("hesper_01", "acc_cap", reason="manual_takeover")
        self.assertEqual(cut["status"], "HOLDING")
        fuel_at_cut = node.engineering.main_fuel_kg
        ctrl.advance_ship_to("hesper_01", 360 * NS_PER_SECOND)
        self.assertEqual(mp.status, "HOLDING")
        self.assertAlmostEqual(node.engineering.main_fuel_kg, fuel_at_cut, places=9)

        # Explicit resume runs until min_fuel_reserve_kg=865.0 trips automatic reserve hold!
        res = ctrl.plan_action(cand.plan_id, "acc_cap", {"action": "resume"})
        self.assertTrue(res["ok"])
        ctrl.advance_ship_to("hesper_01", 1200 * NS_PER_SECOND)
        self.assertEqual(mp.status, "HOLDING")
        self.assertEqual(mp.progress.suspended_reason, "reserve_limit_reached")
        self.assertGreaterEqual(node.engineering.main_fuel_kg, 860.0)

    def test_a17_a18_a19_ceres_700km_to_1000km_planned_transfer_rendezvous_and_latch(self) -> None:
        cat = build_sol_ceres_catalogue()
        sched = HybridPropagationScheduler(cat)
        node = HybridShipNode(
            ship_id="hesper_01",
            primary_body_id="ceres",
            epoch_ns=0,
            position_m=(0.0, 0.0, 0.0),
            velocity_mps=(0.0, 0.0, 0.0),
            fidelity="DOCKED",
            docked_station_id="ceres_low_depot",
            docked_berth_id="berth_alpha",
            profile=get_propulsion_profile("ceres_courier_ntr"),
            engineering=ShipEngineeringState(
                dry_mass_kg=3_800.0, main_fuel_kg=600.0, main_fuel_cap_kg=1_200.0,
                rcs_fuel_kg=120.0, reactor_power_w=500_000.0, radiator_area_m2=40.0,
            ),
        )
        sched.add_node(node)
        ctrl = AutonomyController(cat, sched, universe_id="u-ceres")

        # Verify explicit failure reasons on bad target or insufficient fuel
        bad_tgt = plan_station_transfer(cat, node, "unknown_depot")
        self.assertFalse(bad_tgt["ok"])
        self.assertEqual(bad_tgt["reason"], "TARGET_UNCERTAIN")

        dry_node = self._make_ceres_orbit_node("dry_ship")
        dry_node.engineering.main_fuel_kg = 5.0
        bad_fuel = plan_station_transfer(cat, dry_node, "ceres_high_depot")
        self.assertFalse(bad_fuel["ok"])
        self.assertEqual(bad_fuel["reason"], "INSUFFICIENT_RESOURCES")

        # Plan real moving-station transfer from Ceres Low Depot (700 km) -> Ceres High Depot (1,000 km)
        res = ctrl.request_transfer_plans(
            ship_id="hesper_01",
            principal_id="acc_cap",
            request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
        )
        self.assertTrue(res["ok"])
        cands = res["candidates"]
        self.assertGreaterEqual(len(cands), 4)
        # Pick BALANCED candidate and explicitly approve!
        bal = next(c for c in cands if c["profile_name"] == "BALANCED")
        app = ctrl.approve_plan(bal["plan_id"], "acc_cap", {"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True})
        self.assertTrue(app["ok"])

        # Execute the entire ~2.8-hour transfer unattended in 3 disconnected stretches (depart, mid-coast, arrival)!
        t_arr = int(bal["arrival_epoch_ns"]) + 120 * NS_PER_SECOND
        ctrl.advance_ship_to("hesper_01", 600 * NS_PER_SECOND)  # Undocked & departure burn finished!
        self.assertNotEqual(node.fidelity, "DOCKED")
        ctrl.advance_ship_to("hesper_01", t_arr // 2)          # Mid-transfer coast!
        ctrl.advance_ship_to("hesper_01", t_arr)               # Arrival burn + moving-port rendezvous + hard latch!

        mp = ctrl.plans[bal["plan_id"]]
        self.assertEqual(mp.status, "COMPLETED")
        self.assertEqual(node.fidelity, "DOCKED")
        self.assertEqual(node.docked_station_id, "ceres_high_depot")
        self.assertEqual(node.docked_berth_id, "berth_alpha")
        self.assertAlmostEqual(norm(node.position_m), CERES_HIGH_DEPOT_RADIUS_M, delta=250.0)
        self.assertGreater(mp.progress.consumed_propellant_kg, 20.0)
        self.assertLess(node.engineering.main_fuel_kg, 600.0)

        # Verify Return-After-Absence Bridge Summary reports full voyage outcome!
        summary = ctrl.return_after_absence_summary("hesper_01", since_epoch_ns=0)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["plan_status"], "COMPLETED")
        self.assertEqual(summary["docked_station_id"], "ceres_high_depot")
        self.assertGreater(summary["delivered_impulse_n_s"], 100_000.0)
        self.assertGreater(len(summary["events_since"]), 3)


if __name__ == "__main__":
    unittest.main()
