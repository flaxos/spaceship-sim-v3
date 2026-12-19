"""P1 Frame & Helm Truth, Real Autopilot Telemetry & Destination-Only SOI_ENTRY Regression Suite (F3.1-F3.4)."""
from __future__ import annotations

import math
from pathlib import Path
import tempfile
import unittest

from flight_lab.motion import add, dot, norm, normalize, rotate, scale, sub
from flight_lab.universe.astrodynamics import compute_laplace_soi_m, effective_navigation_radius_m
from flight_lab.universe.bridge_view import (
    LOCAL_REF_SPEED_THRESHOLD_M,
    ROTATING_BERTH_FRAME_RANGE_M,
    build_bridge_view,
)
from flight_lab.universe.ceres_world import create_sol_universe
from flight_lab.universe.frames import SOL_ICRF, StateVector
from flight_lab.universe.local_assist import compute_pu_local_assist
from flight_lab.universe.planner import ManoeuvreStage, PlanCandidate


def _dir_to_quat(fwd: tuple[float, float, float]) -> tuple[float, float, float, float]:
    from flight_lab.universe.autonomy import _direction_to_quat
    return _direction_to_quat(fwd)


class PUFrameHelmSoiP1Tests(unittest.TestCase):
    def test_rotating_berth_frame_agreement_and_no_undock_assist_conflict(self) -> None:
        """F3.1: Undocking at 0.10 m/s from rotating berth_alpha (3.20 m/s arm) agrees across bridge_view & local_assist."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "rot.db", npc_count=0, starter_drive="epstein_torch")
            try:
                w.runtime.start()
                nd = w.scheduler.nodes["hesper_01"]
                w.scheduler.undock_ship("hesper_01", nd.epoch_ns, push_off_mps=0.10)
                w.sync_ship_actors_from_nodes()

                bv = build_bridge_view(
                    account_id="acc_captain",
                    ship_id="hesper_01",
                    runtime=w.runtime,
                    auth=w.auth,
                    catalogue=w.catalogue,
                    scheduler=w.scheduler,
                )
                self.assertIsNotNone(bv)
                tel = bv["telemetry"]
                self.assertEqual(tel["velocity_frame"], "ROTATING_BERTH")
                self.assertAlmostEqual(tel["speed_mps"], 0.10, delta=0.02)
                self.assertAlmostEqual(norm(tuple(tel["hud_rel_velocity_mps"])), tel["speed_mps"], delta=0.01)
                self.assertGreater(norm(tuple(tel["body_orbit_velocity_mps"])), 290.0)

                # Local assists must agree with ROTATING_BERTH inside collar zone (no 3.20 m/s FLIP_BRAKE!)
                fr = compute_pu_local_assist(
                    mode="FLIP_RETROGRADE", node=nd, catalogue=w.catalogue, now_ns=nd.epoch_ns,
                    target_id="ceres_low_depot", berth_id="berth_alpha", scheduler_nodes=w.scheduler.nodes,
                )
                self.assertEqual(fr.phase, "HOLD")

                kv = compute_pu_local_assist(
                    mode="KILL_VELOCITY", node=nd, catalogue=w.catalogue, now_ns=nd.epoch_ns,
                    target_id="ceres_low_depot", berth_id="berth_alpha", scheduler_nodes=w.scheduler.nodes,
                )
                self.assertEqual(kv.phase, "RCS_BRAKE")
                self.assertEqual(kv.throttle, 0.0)

                # Moving outside 40 m collar zone (180 m from station center) switches BOTH to STATION_ORBIT cleanly
                st_sv = w.catalogue.station_state_bci("ceres_low_depot", nd.epoch_ns)
                nd.position_m = add(st_sv.position_m, (180.0, 0.0, 0.0))
                nd.velocity_mps = add(st_sv.velocity_mps, (8.0, 0.0, 0.0))
                bv_st = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                    auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler,
                )
                self.assertEqual(bv_st["telemetry"]["velocity_frame"], "STATION_ORBIT")
                self.assertAlmostEqual(bv_st["telemetry"]["speed_mps"], 8.0, delta=0.05)
                kv_st = compute_pu_local_assist(
                    mode="KILL_VELOCITY", node=nd, catalogue=w.catalogue, now_ns=nd.epoch_ns,
                    target_id="ceres_low_depot", berth_id="berth_alpha", scheduler_nodes=w.scheduler.nodes,
                )
                self.assertIn(kv_st.phase, ("FLIP_BRAKE", "MAIN_BRAKE"))
            finally:
                w.close(clean_shutdown=True)

    def test_target_selection_either_side_of_50km_and_true_closing_rate(self) -> None:
        """F3.1: Zero split zone at 49,950 m, true closing rate > 50 km, and no stale-berth speed for distant selected ship."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "split50k.db", npc_count=0, starter_drive="epstein_torch", player_ships=3)
            try:
                w.runtime.start()
                nd = w.scheduler.nodes["hesper_01"]
                actor = w.runtime.registry.get("hesper_01").actor
                w.scheduler.undock_ship("hesper_01", nd.epoch_ns, push_off_mps=0.10)

                # 1. Selected ship near (meridian_02 ~160 m <= 50 km) vs distant (kestrel_03 ~633 km > 50 km)
                actor.pu_selected_target_id = "meridian_02"
                bv_m2 = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                    auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler,
                )
                self.assertEqual(bv_m2["telemetry"]["target_id"], "meridian_02")
                self.assertEqual(bv_m2["telemetry"]["velocity_frame"], "TARGET_SHIP")
                m2_node = w.scheduler.nodes["meridian_02"]
                exp_m2_spd = norm(sub(nd.velocity_mps, m2_node.velocity_mps))
                self.assertAlmostEqual(bv_m2["telemetry"]["speed_mps"], exp_m2_spd, delta=0.02)
                self.assertAlmostEqual(norm(tuple(bv_m2["telemetry"]["hud_rel_velocity_mps"])), exp_m2_spd, delta=0.02)

                actor.pu_selected_target_id = "kestrel_03"
                bv_k3 = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                    auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler,
                )
                k3_node = w.scheduler.nodes["kestrel_03"]
                exp_orb = norm(nd.velocity_mps)
                exp_k3_rel = sub(nd.velocity_mps, k3_node.velocity_mps)
                exp_k3_pos = sub(k3_node.position_m, nd.position_m)
                exp_k3_close = dot(exp_k3_pos, exp_k3_rel) / norm(exp_k3_pos)
                self.assertEqual(bv_k3["telemetry"]["target_id"], "kestrel_03")
                self.assertEqual(bv_k3["telemetry"]["velocity_frame"], "BODY_ORBIT")
                # Must NEVER show stale 0.100 m/s from unselected ceres_low_depot!
                self.assertAlmostEqual(bv_k3["telemetry"]["speed_mps"], exp_orb, delta=0.05)
                self.assertAlmostEqual(bv_k3["telemetry"]["target_rel_speed_mps"], norm(exp_k3_rel), delta=0.05)
                self.assertAlmostEqual(bv_k3["telemetry"]["closing_mps"], exp_k3_close, delta=0.05)

                # 2. Station 50 km boundary sweep (49,850 m, 49,950 m split zone, 50,050 m)
                actor.pu_selected_target_id = "ceres_low_depot"
                actor.pu_selected_berth_id = "berth_alpha"
                st_sv = w.catalogue.station_state_bci("ceres_low_depot", nd.epoch_ns)
                ps = w.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", nd.epoch_ns)
                out_dir = normalize(sub(ps.position_m, st_sv.position_m))
                for berth_dist, exp_frame in [
                    (49_850.0, "STATION_ORBIT"),  # st_dist = 49,930 <= 50,000
                    (49_950.0, "BODY_ORBIT"),     # st_dist = 50,030 > 50,000 (former 80 m split zone!)
                    (50_050.0, "BODY_ORBIT"),     # st_dist = 50,130 > 50,000
                ]:
                    nd.position_m = add(ps.position_m, scale(out_dir, berth_dist))
                    # Match station center velocity exactly -> 0 m/s in STATION_ORBIT, ~300 m/s in BODY_ORBIT
                    nd.velocity_mps = tuple(st_sv.velocity_mps)
                    bv_s = build_bridge_view(
                        account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                        auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler,
                    )
                    self.assertEqual(bv_s["telemetry"]["velocity_frame"], exp_frame, f"berth_dist={berth_dist}")
                    kv_s = compute_pu_local_assist(
                        mode="KILL_VELOCITY", node=nd, catalogue=w.catalogue, now_ns=nd.epoch_ns,
                        target_id="ceres_low_depot", berth_id="berth_alpha", scheduler_nodes=w.scheduler.nodes,
                    )
                    if exp_frame == "STATION_ORBIT":
                        self.assertEqual(kv_s.phase, "HOLD", f"local_assist disagreed at berth_dist={berth_dist}")
                    else:
                        self.assertNotEqual(kv_s.phase, "HOLD", f"local_assist stayed in station frame at berth_dist={berth_dist}")

                # 3. True closing rate beyond 50 km against moving ceres_high_depot
                actor.pu_selected_target_id = "ceres_high_depot"
                actor.pu_selected_berth_id = None
                st_hi = w.catalogue.station_state_bci("ceres_high_depot", nd.epoch_ns)
                st_lo = w.catalogue.station_state_bci("ceres_low_depot", nd.epoch_ns)
                nd.position_m = tuple(st_lo.position_m)
                rel_hi = sub(st_hi.position_m, nd.position_m)
                u_hi = normalize(rel_hi)
                # Give ship 260 m/s closing toward ceres_high_depot relative to ceres_high_depot's moving velocity
                nd.velocity_mps = add(st_hi.velocity_mps, scale(u_hi, 260.0))
                bv_hi = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                    auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler,
                )
                self.assertEqual(bv_hi["telemetry"]["velocity_frame"], "BODY_ORBIT")
                self.assertAlmostEqual(bv_hi["telemetry"]["closing_mps"], 260.0, delta=0.5)
            finally:
                w.close(clean_shutdown=True)

    def test_low_speed_thresholds_real_autopilot_thrust_and_full_nav_guidance(self) -> None:
        """F3.2: Coherent low-speed thresholds, full nav_guidance keys, and real autopilot thrust (no fake 1.875 G)."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "lowspd.db", npc_count=0, starter_drive="epstein_torch")
            try:
                w.runtime.start()
                nd = w.scheduler.nodes["hesper_01"]
                w.scheduler.undock_ship("hesper_01", nd.epoch_ns, push_off_mps=0.10)
                st_sv = w.catalogue.station_state_bci("ceres_low_depot", nd.epoch_ns)
                nd.position_m = add(st_sv.position_m, (200.0, 0.0, 0.0))

                # Sweep low speeds [0.04, 0.10, 0.20, 0.30, 0.90, 1.20] m/s aligned retrograde
                for spd in (0.04, 0.10, 0.20, 0.30, 0.90, 1.20):
                    nd.velocity_mps = add(st_sv.velocity_mps, (spd, 0.0, 0.0))
                    nd.q_wxyz = _dir_to_quat((-1.0, 0.0, 0.0))  # exact retrograde
                    bv = build_bridge_view(
                        account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                        auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler,
                    )
                    ng = bv["telemetry"]["nav_guidance"]
                    self.assertIn("d_stop_m", ng)
                    self.assertIn("stop_distance_m", ng)
                    self.assertIn("retro_err_deg", ng)
                    self.assertIn("prograde_err_deg", ng)
                    self.assertIn("brake_state", ng)
                    self.assertIn("brake_capable", ng)
                    self.assertIn("brake_margin_m", ng)
                    self.assertIn("t_flip_s", ng)
                    self.assertIn("flying_aft", ng)
                    if spd < 0.25:
                        self.assertEqual(ng["brake_state"], "STATIONARY", f"spd={spd}")
                        self.assertFalse(ng["retro_locked"], f"spd={spd}")
                    else:
                        self.assertTrue(ng["retro_locked"], f"spd={spd}")
                        self.assertLess(ng["retro_err_deg"], 1.0, f"spd={spd}")

                # Real autopilot thrust readout during 0.3 G BALANCED burn (never fake 1.875 G!)
                res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})
                w.advance_by_seconds(60.0)
                ap = w.autonomy.active_plan_for_ship("hesper_01")
                bv_burn = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                    auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler, active_plan=ap,
                )
                self.assertEqual(nd.fidelity, "POWERED")
                self.assertGreater(bv_burn["telemetry"]["accel_g"], 0.15)
                self.assertLessEqual(bv_burn["telemetry"]["accel_g"], 0.305)
                self.assertLess(bv_burn["telemetry"]["delivered_n"], 25_000.0)

                # Hard cut drops reported autopilot thrust immediately to 0.0
                w.autonomy.hard_cut("hesper_01", "acc_captain", reason="test_cut")
                bv_cut = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                    auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler, active_plan=ap,
                )
                self.assertEqual(bv_cut["telemetry"]["accel_g"], 0.0)
                self.assertEqual(bv_cut["telemetry"]["delivered_n"], 0.0)
            finally:
                w.close(clean_shutdown=True)

    def test_soi_entry_milestone_destination_only_laplace_soi_continuity_and_guarded_reparents(self) -> None:
        """F3.4: SOI_ENTRY ignores departure into sol, stops inside Earth's Laplace SOI (<= 924.65 Mm), and guards reparents."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "soi.db", npc_count=0, starter_drive="epstein_torch", player_ships=3)
            try:
                w.runtime.start()
                # 1. Intra-SOI transfer rejects SOI_ENTRY cleanly (already inside Ceres SOI)
                res_loc = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                bal_loc = next(c for c in res_loc["candidates"] if c["profile_name"] == "BALANCED")
                w.autonomy.approve_plan(bal_loc["plan_id"], "acc_captain", {"candidate_hash": bal_loc["candidate_hash"]})
                rej_soi = w.advance_to_milestone(ship_id="hesper_01", principal_id="acc_captain", milestone="SOI_ENTRY")
                self.assertFalse(rej_soi["ok"])
                self.assertEqual(rej_soi["reason"], "already_in_destination_soi")
                w.autonomy.plan_action(bal_loc["plan_id"], "acc_captain", {"action": "abort"})

                # 2. Cross-body Ceres -> Earth: single SOI_ENTRY call skips departure into sol and enters Earth's Laplace SOI
                res_e = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "earth_leo_gateway"},
                )
                bal_e = next(c for c in res_e["candidates"] if c["profile_name"] == "BALANCED")
                w.autonomy.approve_plan(bal_e["plan_id"], "acc_captain", {"candidate_hash": bal_e["candidate_hash"]})

                # Record SOL_ICRF continuity across every reparent_node call
                reparent_errors: list[tuple[str, str, float, float]] = []
                real_reparent = w.scheduler.reparent_node

                def _checked_reparent(node, new_body_id, *, reason="hill_crossing"):
                    before_sol = w.catalogue.frames.transform(
                        StateVector(node.frame_id, int(node.epoch_ns), node.position_m, node.velocity_mps), SOL_ICRF
                    )
                    old_b = node.primary_body_id
                    ev = real_reparent(node, new_body_id, reason=reason)
                    after_sol = w.catalogue.frames.transform(
                        StateVector(node.frame_id, int(node.epoch_ns), node.position_m, node.velocity_mps), SOL_ICRF
                    )
                    pos_err = norm(sub(after_sol.position_m, before_sol.position_m))
                    vel_err = norm(sub(after_sol.velocity_mps, before_sol.velocity_mps))
                    reparent_errors.append((old_b, new_body_id, pos_err, vel_err))
                    return ev

                w.scheduler.reparent_node = _checked_reparent  # type: ignore[method-assign]
                ms_res = w.advance_to_milestone(ship_id="hesper_01", principal_id="acc_captain", milestone="SOI_ENTRY", max_wall_s=25.0)
                self.assertTrue(ms_res["ok"], ms_res)
                self.assertTrue(ms_res["reached"], ms_res)
                self.assertEqual(ms_res["stop_reason"], "soi_entered:earth")
                self.assertEqual(ms_res["primary_body_id"], "earth")
                self.assertEqual(ms_res["soi_boundary_kind"], "laplace_soi")
                r_laplace_earth = compute_laplace_soi_m(w.catalogue, "earth")
                self.assertLessEqual(ms_res["dest_distance_m"], r_laplace_earth)
                self.assertGreaterEqual(len(reparent_errors), 2)
                for old_b, new_b, p_err, v_err in reparent_errors:
                    self.assertLess(p_err, 1e-5, f"Position jump on {old_b}->{new_b}: {p_err}")
                    self.assertLess(v_err, 1e-8, f"Velocity jump on {old_b}->{new_b}: {v_err}")

                # 3. Guarded reparent: rendezvous_frame_switch must NOT reparent unconditionally from far outside SOI
                nd_m = w.scheduler.nodes["meridian_02"]
                w.scheduler.undock_ship("meridian_02", nd_m.epoch_ns, push_off_mps=0.1)
                bad_stage = ManoeuvreStage(
                    sequence=0, manoeuvre_id="bad_rv", kind="RENDEZVOUS",
                    earliest_ns=nd_m.epoch_ns, latest_ns=nd_m.epoch_ns + 600_000_000_000,
                    duration_s=600.0, thrust_n=10_000.0,
                    target_station_id="earth_leo_gateway", target_berth_id="passenger_ring_a",
                    params={"mode": "interplanetary_rendezvous", "target_body_id": "earth"},
                )
                bad_cand = PlanCandidate(
                    plan_id="bad_soi_plan", profile_name="BALANCED", ship_id="meridian_02",
                    primary_body_id="ceres", dest_station_id="earth_leo_gateway", dest_berth_id="passenger_ring_a",
                    dest_body_id="earth", transfer_kind="INTERPLANETARY",
                    depart_epoch_ns=nd_m.epoch_ns, arrival_epoch_ns=nd_m.epoch_ns + 600_000_000_000,
                    valid_until_ns=nd_m.epoch_ns + 3600_000_000_000,
                    total_dv_mps=10.0, estimated_propellant_kg=1.0, fuel_reserve_after_kg=100.0, peak_temp_k=400.0,
                    stages=[bad_stage], trajectory_samples=[],
                )
                mp_bad = w.autonomy.propose_candidate(bad_cand)
                mp_bad.status = "EXECUTING"
                arrived, _evs = w.autonomy._execute_interplanetary_rendezvous_chunk(
                    nd_m, mp_bad, bad_stage, nd_m.epoch_ns + 60_000_000_000
                )
                self.assertFalse(arrived)
                self.assertEqual(nd_m.primary_body_id, "ceres")
                self.assertEqual(mp_bad.status, "HOLDING")
                self.assertEqual(mp_bad.progress.suspended_reason, "outside_destination_soi")
            finally:
                w.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
