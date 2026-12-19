"""P1 Crew Acceleration Envelope, Burn Caps, Slew Gating & High-G Opt-In Regression Suite (F2.1-F2.3)."""
from __future__ import annotations

import math
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from flight_lab.motion import angle_between_vectors, norm, rotate, scale, sub
from flight_lab.universe import autonomy as autonomy_mod
from flight_lab.universe.ceres_world import (
    create_sol_universe,
    open_ceres_universe,
    starter_engineering_specs_for_drive,
)
from flight_lab.universe.crew_envelope import CREW_ENVELOPE_BANDS, G0_MPS2
from flight_lab.universe.engineering import ShipEngineeringState, advance_engineering_interval
from flight_lab.universe.local_assist import compute_pu_local_assist
from flight_lab.universe.propulsion import get_propulsion_profile


def _instrument_engineering_calls(ship_node_getter):
    """Wrap autonomy.advance_engineering_interval to record peak delivered G and burn-step nose-to-thrust slews."""
    real_fn = autonomy_mod.advance_engineering_interval
    stats = {
        "max_delivered_g": 0.0,
        "high_g_steps": 0,
        "step_count": 0,
        "peak_stress": 0.0,
        "samples": [],
    }

    def _wrapped(eng, dt_s, *args, **kwargs):
        m_before = float(eng.total_mass_kg)
        out = real_fn(eng, dt_s, *args, **kwargs)
        m_after = max(1.0, float(eng.total_mass_kg))
        if dt_s > 0.0 and out.delivered_impulse_n_s > 0.0:
            f_eff = out.delivered_impulse_n_s / dt_s
            # Use end-of-step mass (worst-case peak G over the interval)
            g_peak = f_eff / (m_after * G0_MPS2)
            stats["max_delivered_g"] = max(stats["max_delivered_g"], g_peak)
            stats["step_count"] += 1
            if g_peak > 1.005:
                stats["high_g_steps"] += 1
            stats["peak_stress"] = max(stats["peak_stress"], float(eng.crew_stress))
            stats["samples"].append((round(g_peak, 4), round(m_before, 1), round(m_after, 1), round(dt_s, 2)))
        return out

    return real_fn, _wrapped, stats


class PUCrewEnvelopeP1Tests(unittest.TestCase):
    def test_drive_hardware_specs_untouched(self) -> None:
        """Audit rule: crew envelope must NOT rebalance drive hardware specs in propulsion.py."""
        ep = get_propulsion_profile("epstein_torch")
        self.assertEqual(ep.max_thrust_n, 180_000.0)
        self.assertEqual(ep.isp_s, 300_000.0)
        self.assertEqual(ep.max_accel_g, 2.5)
        self.assertEqual(ep.heat_fraction, 0.00004)
        self.assertEqual(CREW_ENVELOPE_BANDS["COMFORT"]["max_g"], 1.0)
        self.assertEqual(CREW_ENVELOPE_BANDS["HARD_BURN"]["max_g"], 1.8)
        self.assertEqual(CREW_ENVELOPE_BANDS["EMERGENCY"]["max_g"], 2.5)

    def test_earth_balanced_strict_03g_envelope_and_no_uncontrolled_high_g_whip(self) -> None:
        """F2.1/F2.2: Ceres -> Earth BALANCED (0.3 G) must stay <= 0.30 G across EVERY phase including Earth LEO rendezvous."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "earth_bal.db", npc_count=0, starter_drive="epstein_torch")
            try:
                w.runtime.start()
                res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "earth_leo_gateway"},
                )
                self.assertTrue(res["ok"], res)
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                self.assertEqual(bal["transfer_kind"], "BRACHISTOCHRONE")
                self.assertEqual(bal["crew_g_band"], "COMFORT")
                self.assertAlmostEqual(bal["max_crew_g"], 0.30, places=2)
                self.assertAlmostEqual(bal["accel_g"], 0.30, places=2)

                ap = w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})
                self.assertTrue(ap["ok"], ap)
                self.assertAlmostEqual(ap["plan"]["authority_limits"]["max_crew_g"], 0.30, places=2)

                _, wrapped, stats = _instrument_engineering_calls(lambda: w.scheduler.nodes["hesper_01"])
                with mock.patch.object(autonomy_mod, "advance_engineering_interval", side_effect=wrapped):
                    mp = w.autonomy.plans[bal["plan_id"]]
                    for _ in range(400):
                        if mp.status in ("COMPLETED", "FAILED", "HOLDING"):
                            break
                        w.advance_by_seconds(3600.0)

                nd = w.scheduler.nodes["hesper_01"]
                self.assertEqual(mp.status, "COMPLETED", f"status={mp.status}, reason={mp.progress.suspended_reason}")
                self.assertEqual(nd.docked_station_id, "earth_leo_gateway")
                self.assertGreater(stats["step_count"], 10)
                self.assertLessEqual(
                    stats["max_delivered_g"],
                    0.305,
                    f"Earth BALANCED exceeded 0.30G envelope: peak={stats['max_delivered_g']:.4f}G",
                )
                self.assertEqual(stats["high_g_steps"], 0)
                self.assertAlmostEqual(nd.engineering.crew_stress, 0.0, places=4)
                self.assertFalse(nd.engineering.g_loc_active)
            finally:
                w.close(clean_shutdown=True)

    def test_ceres_low_g_fast_and_ballistic_profiles_enforce_crew_envelope(self) -> None:
        """F2.1/F2.2: Ceres LOW_G (0.1G), FAST (1.0G), and ballistic FUEL_SAVER (0.70G) / LOW_SIG (0.25G) obey their approved G caps."""
        cases = [
            ("brachistochrone", "LOW_G", 0.105),
            ("brachistochrone", "FAST", 1.005),
            ("ballistic", "LOW_SIG", 0.255),
            ("ballistic", "FUEL_SAVER", 0.705),
        ]
        for traj_mode, prof_name, cap_tol_g in cases:
            with self.subTest(traj_mode=traj_mode, profile=prof_name):
                with tempfile.TemporaryDirectory() as td:
                    w, _ = create_sol_universe(Path(td) / f"{traj_mode}_{prof_name}.db", npc_count=0, starter_drive="epstein_torch")
                    try:
                        w.runtime.start()
                        res = w.autonomy.request_transfer_plans(
                            ship_id="hesper_01",
                            principal_id="acc_captain",
                            request={"dest_station_id": "ceres_high_depot", "trajectory_mode": traj_mode},
                        )
                        self.assertTrue(res["ok"], res)
                        cand = next(c for c in res["candidates"] if c["profile_name"] == prof_name)
                        ap = w.autonomy.approve_plan(cand["plan_id"], "acc_captain", {"candidate_hash": cand["candidate_hash"]})
                        self.assertTrue(ap["ok"], ap)

                        _, wrapped, stats = _instrument_engineering_calls(lambda: w.scheduler.nodes["hesper_01"])
                        with mock.patch.object(autonomy_mod, "advance_engineering_interval", side_effect=wrapped):
                            mp = w.autonomy.plans[cand["plan_id"]]
                            for _ in range(300):
                                if mp.status in ("COMPLETED", "FAILED", "HOLDING"):
                                    break
                                w.advance_by_seconds(60.0)

                        nd = w.scheduler.nodes["hesper_01"]
                        self.assertEqual(mp.status, "COMPLETED", f"{traj_mode}/{prof_name} status={mp.status}, reason={mp.progress.suspended_reason}")
                        self.assertEqual(nd.docked_station_id, "ceres_high_depot")
                        self.assertGreater(stats["step_count"], 0)
                        self.assertLessEqual(
                            stats["max_delivered_g"],
                            cap_tol_g,
                            f"{traj_mode}/{prof_name} exceeded cap {cap_tol_g}G: peak={stats['max_delivered_g']:.4f}G",
                        )
                    finally:
                        w.close(clean_shutdown=True)

    def test_local_assist_kill_velocity_and_dock_align_respect_comfort_and_gloc(self) -> None:
        """F2.1: KILL_VELOCITY & DOCK_ALIGN on epstein_torch must cap main drive to <= 1.0 G COMFORT (never 1.9G / 1.38G)."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "assist.db", npc_count=0, starter_drive="epstein_torch")
            try:
                w.runtime.start()
                nd = w.scheduler.nodes["hesper_01"]
                w.scheduler.undock_ship("hesper_01", nd.epoch_ns, push_off_mps=0.1)
                st_sv = w.catalogue.station_state_bci("ceres_high_depot", nd.epoch_ns)
                # Place 300 m away moving at +85 m/s along +X relative to station; point nose along -X (retrograde)
                nd.position_m = (st_sv.position_m[0] + 300.0, st_sv.position_m[1], st_sv.position_m[2])
                nd.velocity_mps = (st_sv.velocity_mps[0] + 85.0, st_sv.velocity_mps[1], st_sv.velocity_mps[2])
                nd.q_wxyz = (0.0, 0.0, 0.0, 1.0)  # 180 deg yaw -> nose along -X (aligned with retrograde)

                f_max = nd.profile.max_available_thrust_n(
                    available_power_w=max(0.0, nd.engineering.reactor_power_w - nd.engineering.hotel_load_w),
                    mass_kg=nd.engineering.total_mass_kg,
                    thermal_derate=1.0,
                )
                m0 = nd.engineering.total_mass_kg

                kv_cmd = compute_pu_local_assist(
                    mode="KILL_VELOCITY",
                    node=nd,
                    catalogue=w.catalogue,
                    now_ns=nd.epoch_ns,
                    target_id="ceres_high_depot",
                    scheduler_nodes=w.scheduler.nodes,
                )
                kv_g = (kv_cmd.throttle * f_max) / (m0 * G0_MPS2)
                self.assertGreater(kv_g, 0.5)
                self.assertLessEqual(kv_g, 1.005, f"KILL_VELOCITY exceeded 1.0G COMFORT: {kv_g:.4f}G")

                da_cmd = compute_pu_local_assist(
                    mode="DOCK_ALIGN",
                    node=nd,
                    catalogue=w.catalogue,
                    now_ns=nd.epoch_ns,
                    target_id="ceres_high_depot",
                    berth_id="berth_beta",
                    scheduler_nodes=w.scheduler.nodes,
                )
                da_g = (da_cmd.throttle * f_max) / (m0 * G0_MPS2)
                self.assertLessEqual(da_g, 1.005, f"DOCK_ALIGN exceeded 1.0G COMFORT: {da_g:.4f}G")

                # Explicit 0.3 G cap
                kv_03 = compute_pu_local_assist(
                    mode="KILL_VELOCITY",
                    node=nd,
                    catalogue=w.catalogue,
                    now_ns=nd.epoch_ns,
                    target_id="ceres_high_depot",
                    scheduler_nodes=w.scheduler.nodes,
                    max_crew_g=0.3,
                )
                self.assertLessEqual((kv_03.throttle * f_max) / (m0 * G0_MPS2), 0.305)

                # G-LOC derate
                nd.engineering.g_loc_active = True
                kv_gloc = compute_pu_local_assist(
                    mode="KILL_VELOCITY",
                    node=nd,
                    catalogue=w.catalogue,
                    now_ns=nd.epoch_ns,
                    target_id="ceres_high_depot",
                    scheduler_nodes=w.scheduler.nodes,
                )
                self.assertLessEqual((kv_gloc.throttle * f_max) / (m0 * G0_MPS2), 0.255)
            finally:
                w.close(clean_shutdown=True)

    def test_high_g_opt_in_hard_burn_short_hop_and_long_hop_duration_cap(self) -> None:
        """F2.3: HARD_BURN requires opt-in, executes short Ceres hop <= 1.8 G cleanly, and caps multi-day EMERGENCY Earth hop."""
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "high_g.db"
            w, _ = create_sol_universe(db_path, npc_count=0, starter_drive="epstein_torch")
            try:
                w.runtime.start()
                # 1. Multi-day Earth hop under EMERGENCY must cap sustained burn back to comfort G (no lethal multi-day 2.5G)
                res_earth = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "earth_leo_gateway", "crew_g_band": "EMERGENCY"},
                )
                self.assertTrue(res_earth["ok"], res_earth)
                fast_earth = next(c for c in res_earth["candidates"] if c["profile_name"] == "FAST")
                self.assertLessEqual(fast_earth["accel_g"], 1.005)
                self.assertIn("high_g_duration_capped_to_comfort", fast_earth["warnings"])

                # 2. Thermal coupling at plan time with tight max_temp_k
                res_therm = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "earth_leo_gateway", "max_temp_k": 540.0},
                )
                self.assertTrue(res_therm["ok"], res_therm)
                fast_therm = next(c for c in res_therm["candidates"] if c["profile_name"] == "FAST")
                self.assertIn("thermal_envelope_capped", fast_therm["warnings"])
                self.assertLess(fast_therm["accel_g"], 0.9)

                # 3. Short Ceres hop under HARD_BURN (1.8G) requires explicit confirm_high_g opt-in
                res_hb = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "crew_g_band": "HARD_BURN"},
                )
                self.assertTrue(res_hb["ok"], res_hb)
                fast_hb = next(c for c in res_hb["candidates"] if c["profile_name"] == "FAST")
                self.assertEqual(fast_hb["crew_g_band"], "HARD_BURN")
                self.assertGreater(fast_hb["accel_g"], 1.5)
                self.assertLessEqual(fast_hb["accel_g"], 1.805)
                self.assertIn("high_g_opt_in_required:HARD_BURN", fast_hb["warnings"])

                # Approval without confirm_high_g MUST be rejected
                rej = w.autonomy.approve_plan(fast_hb["plan_id"], "acc_captain", {"candidate_hash": fast_hb["candidate_hash"]})
                self.assertFalse(rej["ok"])
                self.assertEqual(rej["reason"], "high_g_opt_in_required")

                # Approval WITH confirm_high_g succeeds and survives save/reload round-trip
                ok_ap = w.autonomy.approve_plan(
                    fast_hb["plan_id"],
                    "acc_captain",
                    {"candidate_hash": fast_hb["candidate_hash"], "confirm_high_g": True},
                )
                self.assertTrue(ok_ap["ok"], ok_ap)
                self.assertEqual(ok_ap["plan"]["authority_limits"]["crew_g_band"], "HARD_BURN")

                w.advance_by_seconds(120.0)
                w.close(clean_shutdown=True)

                w2 = open_ceres_universe(db_path, require_recovery_if_unclean=False)
                try:
                    w2.runtime.start()
                    mp2 = w2.autonomy.plans[fast_hb["plan_id"]]
                    self.assertEqual(mp2.candidate.crew_g_band, "HARD_BURN")
                    self.assertGreater(mp2.candidate.max_crew_g or 0.0, 1.5)
                    _, wrapped, stats = _instrument_engineering_calls(lambda: w2.scheduler.nodes["hesper_01"])
                    with mock.patch.object(autonomy_mod, "advance_engineering_interval", side_effect=wrapped):
                        for _ in range(60):
                            if mp2.status in ("COMPLETED", "FAILED", "HOLDING"):
                                break
                            w2.advance_by_seconds(30.0)
                    nd2 = w2.scheduler.nodes["hesper_01"]
                    self.assertEqual(mp2.status, "COMPLETED", f"HARD_BURN status={mp2.status}, reason={mp2.progress.suspended_reason}")
                    self.assertEqual(nd2.docked_station_id, "ceres_high_depot")
                    self.assertLessEqual(stats["max_delivered_g"], 1.805)
                    self.assertGreater(stats["peak_stress"], 0.0)
                    self.assertFalse(nd2.engineering.g_loc_active)
                finally:
                    w2.close(clean_shutdown=True)
            finally:
                try:
                    w.close(clean_shutdown=True)
                except Exception:
                    pass

    def test_crew_stress_gloc_derate_and_recovery_laws(self) -> None:
        """F2.3: Sustained > 1.0 G accumulates crew_stress -> triggers G-LOC & 0.25x derate -> recovers during coast."""
        ep = get_propulsion_profile("epstein_torch")
        specs = starter_engineering_specs_for_drive("epstein_torch")
        eng = ShipEngineeringState(**specs)
        m0 = eng.total_mass_kg

        # 1. Sustained <= 1.0 G comfort (tracking live mass): zero stress accumulation
        for _ in range(30):
            advance_engineering_interval(
                eng, 60.0, requested_thrust_n=eng.total_mass_kg * 0.99 * G0_MPS2, profile=ep, enforce_crew_g_limit=True
            )
        self.assertEqual(eng.crew_stress, 0.0)
        self.assertFalse(eng.g_loc_active)

        # 2. Sustained 2.5 G emergency sprint -> triggers G-LOC within ~300 s and derates delivered G
        out_hi = advance_engineering_interval(
            eng, 400.0, requested_thrust_n=eng.total_mass_kg * 2.5 * G0_MPS2, profile=ep, enforce_crew_g_limit=True
        )
        self.assertTrue(eng.g_loc_active)
        self.assertTrue(any(e["kind"] == "crew_g_loc" for e in out_hi.events))

        # 3. While G-LOC active, enforced burn is derated to <= 0.25 * max_safe_g
        out_der = advance_engineering_interval(
            eng, 10.0, requested_thrust_n=eng.total_mass_kg * 2.5 * G0_MPS2, profile=ep, enforce_crew_g_limit=True
        )
        g_der = (out_der.delivered_impulse_n_s / 10.0) / (eng.total_mass_kg * G0_MPS2)
        self.assertLessEqual(g_der, 0.255)

        # 4. Coasting recovers crew_stress and clears G-LOC
        out_rec = advance_engineering_interval(eng, 600.0, requested_thrust_n=0.0, profile=ep, enforce_crew_g_limit=True)
        self.assertFalse(eng.g_loc_active)
        self.assertEqual(eng.crew_stress, 0.0)
        self.assertTrue(any(e["kind"] == "crew_g_loc_recovered" for e in out_rec.events))

    def test_slew_before_burn_gate_and_plan_level_gloc_hold(self) -> None:
        """F2.2/F2.3: Misaligned high-G burn slews at zero thrust first; exceeding crew G-LOC holds plan cleanly."""
        from flight_lab.universe.planner import plan_continuous_burn

        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "slew_gloc.db", npc_count=0, starter_drive="epstein_torch")
            try:
                w.runtime.start()
                nd = w.scheduler.nodes["hesper_01"]
                w.scheduler.undock_ship("hesper_01", nd.epoch_ns, push_off_mps=0.1)
                # Point nose ~180 deg opposite velocity (retrograde) before a PROGRADE burn
                v_hat = scale(nd.velocity_mps, 1.0 / max(1e-9, norm(nd.velocity_mps)))
                nd.q_wxyz = autonomy_mod._direction_to_quat(scale(v_hat, -1.0))

                res_cb = plan_continuous_burn(
                    nd, duration_s=450.0, throttle=1.0, direction_mode="PROGRADE",
                    crew_g_band="EMERGENCY", max_crew_g=2.5,
                )
                self.assertTrue(res_cb["ok"], res_cb)
                cand = res_cb["candidate"]
                mp = w.autonomy.propose_candidate(cand)

                # Must reject without confirm_high_g
                rej = w.autonomy.approve_plan(cand.plan_id, "acc_captain", {"candidate_hash": cand.candidate_hash})
                self.assertFalse(rej["ok"])
                self.assertEqual(rej["reason"], "high_g_opt_in_required")

                ok_ap = w.autonomy.approve_plan(
                    cand.plan_id, "acc_captain",
                    {"candidate_hash": cand.candidate_hash, "confirm_high_g": True},
                )
                self.assertTrue(ok_ap["ok"], ok_ap)

                # First 3 seconds: ship must be slewing at zero main thrust (never firing 2.5G sideways/backwards!)
                out_3s = w.advance_by_seconds(3.0)
                self.assertEqual(mp.progress.delivered_impulse_n_s, 0.0)
                self.assertLess(
                    math.degrees(angle_between_vectors(rotate(nd.q_wxyz, (1.0, 0.0, 0.0)), v_hat)),
                    130.0,
                )

                # After 12 seconds total, ship finishes ~7s RCS slew and begins high-G burn aligned within <= 6 deg
                w.advance_by_seconds(9.0)
                self.assertGreater(mp.progress.delivered_impulse_n_s, 0.0)
                self.assertLessEqual(
                    math.degrees(angle_between_vectors(rotate(nd.q_wxyz, (1.0, 0.0, 0.0)), v_hat)),
                    6.5,
                )

                # Sustained 2.5 G burn triggers G-LOC and holds plan cleanly with crew_g_limit_reached
                held_events = []
                for _ in range(12):
                    if mp.status != "EXECUTING":
                        break
                    out = w.advance_by_seconds(45.0)
                    held_events.extend(out.get("events", []))
                self.assertEqual(mp.status, "HOLDING")
                self.assertEqual(mp.progress.suspended_reason, "crew_g_limit_reached")
                self.assertTrue(nd.engineering.g_loc_active)
                self.assertTrue(any(e.get("kind") == "plan_held_crew_g_limit" for e in w.autonomy.events))
            finally:
                w.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
