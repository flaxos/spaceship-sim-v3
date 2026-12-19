"""Regression tests for Flight Audit P1 Slice 3 (F4.1-F4.2):
Course Accuracy (gravity-integrated trajectory prediction), Dynamic Stage-Aware ETA
vs Conservative Window Padding, Pre-Dock Corridor Logging, and Pre-Dock Berth Occupancy.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flight_lab.motion import norm, sub
from flight_lab.universe.ceres_world import create_sol_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.frames import StateVector


def _interp_trajectory_sample(samples: list[dict], t_ns: int) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    pts = [(int(s["epoch_ns"]), tuple(float(c) for c in s["r_m"]), tuple(float(c) for c in s["v_mps"])) for s in samples]
    pts.sort(key=lambda item: item[0])
    if t_ns <= pts[0][0]:
        return pts[0][1], pts[0][2]
    if t_ns >= pts[-1][0]:
        return pts[-1][1], pts[-1][2]
    for i in range(len(pts) - 1):
        t0, r0, v0 = pts[i]
        t1, r1, v1 = pts[i + 1]
        if t0 <= t_ns <= t1:
            frac = (t_ns - t0) / max(1, t1 - t0)
            r = (
                r0[0] + (r1[0] - r0[0]) * frac,
                r0[1] + (r1[1] - r0[1]) * frac,
                r0[2] + (r1[2] - r0[2]) * frac,
            )
            v = (
                v0[0] + (v1[0] - v0[0]) * frac,
                v0[1] + (v1[1] - v0[1]) * frac,
                v0[2] + (v1[2] - v0[2]) * frac,
            )
            return r, v
    return pts[-1][1], pts[-1][2]


class PUCourseAccuracyAndBerthP1Tests(unittest.TestCase):
    def test_ceres_epstein_trajectory_accuracy_dynamic_eta_and_pre_dock_metrics(self) -> None:
        """F4.1: Ceres BALANCED matches start-of-flip, mid-turn, start-of-braking, dynamic ETA, and logs pre-dock metrics."""
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "ceres_ep.db"
            w, _ = create_sol_universe(db, npc_count=0, starter_drive="epstein_torch")
            try:
                w.runtime.start()
                res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                self.assertTrue(res["ok"], res)
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")

                # Separate nominal TOF vs conservative max-window padding explicitly
                self.assertIn("nominal_tof_s", bal)
                self.assertIn("max_window_s", bal)
                self.assertIn("eta_padding_s", bal)
                self.assertGreater(float(bal["eta_padding_s"]), 150.0)
                self.assertLess(float(bal["nominal_tof_s"]), float(bal["max_window_s"]))

                mp = w.autonomy.plans[bal["plan_id"]]
                samples = mp.candidate.trajectory_samples
                self.assertGreaterEqual(len(samples), 12)
                self.assertLessEqual(len(samples), 40)
                flip_st = next(s for s in mp.candidate.stages if s.params.get("mode") == "brachistochrone_flip")
                t_flip_start = int(flip_st.earliest_ns)
                t_flip_mid = int(mp.candidate.flip_epoch_ns)
                t_brake_start = int(flip_st.latest_ns)

                ap = w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})
                self.assertTrue(ap["ok"], ap)

                # Verify nominal_arrival_epoch_ns survives persist & reopen
                w.persist(clean_shutdown=True, create_checkpoint=True)
                w.close(clean_shutdown=True)
                w = open_ceres_universe(db)
                w.runtime.start()
                mp = w.autonomy.plans[bal["plan_id"]]
                nd = w.scheduler.nodes["hesper_01"]
                frame = mp.candidate.trajectory_frame or "BCI:ceres"

                def _err_at(t_ns: int) -> tuple[float, float, tuple[float, float, float]]:
                    w.autonomy.advance_ship_to("hesper_01", t_ns)
                    sv = w.catalogue.frames.transform(
                        StateVector(nd.frame_id, nd.epoch_ns, nd.position_m, nd.velocity_mps), frame
                    )
                    pr, pv = _interp_trajectory_sample(samples, t_ns)
                    return norm(sub(sv.position_m, pr)), norm(sub(sv.velocity_mps, pv)), sv.position_m

                err_fs, dv_fs, _ = _err_at(t_flip_start)
                err_fm, dv_fm, p_fm = _err_at(t_flip_mid)
                err_fp = norm(sub(p_fm, tuple(mp.candidate.flip_point_m)))
                err_bs, dv_bs, _ = _err_at(t_brake_start)

                # Audit baseline was 6,183 m / 6,507 m / 6,809 m; gravity rollout must stay << 250 m!
                self.assertLess(err_fs, 250.0, f"start-of-flip error too large: {err_fs:.1f} m ({dv_fs:.2f} m/s)")
                self.assertLess(err_fm, 250.0, f"mid-turn sample error too large: {err_fm:.1f} m ({dv_fm:.2f} m/s)")
                self.assertLess(err_fp, 250.0, f"flip_point_m error too large: {err_fp:.1f} m")
                self.assertLess(err_bs, 250.0, f"start-of-braking error too large: {err_bs:.1f} m ({dv_bs:.2f} m/s)")

                # Advance through terminal rendezvous and confirm live stage-aware eta_s near berth (< 5 m)
                near_dock_eta: float | None = None
                near_dock_max_win_eta: float | None = None
                limit_ns = int(mp.candidate.arrival_epoch_ns) + 120 * NS_PER_SECOND
                while mp.status == "EXECUTING" and nd.epoch_ns < limit_ns:
                    w.autonomy.advance_ship_to("hesper_01", nd.epoch_ns + 2 * NS_PER_SECOND)
                    if mp.progress.phase == "RENDEZVOUS":
                        ps = w.catalogue.port_state_bci("ceres_high_depot", str(mp.candidate.dest_berth_id), nd.epoch_ns)
                        if norm(sub(nd.position_m, ps.position_m)) < 5.0 and near_dock_eta is None:
                            summ = w.autonomy.return_after_absence_summary("hesper_01")
                            near_dock_eta = float(summ["eta_s"])
                            near_dock_max_win_eta = float(summ["max_window_eta_s"])

                self.assertEqual(mp.status, "COMPLETED")
                self.assertEqual(nd.fidelity, "DOCKED")
                actual_dock_s = nd.epoch_ns / float(NS_PER_SECOND)
                self.assertLess(
                    abs(float(bal["nominal_tof_s"]) - actual_dock_s), 25.0,
                    f"nominal_tof_s={bal['nominal_tof_s']}s vs actual={actual_dock_s:.2f}s",
                )
                self.assertIsNotNone(near_dock_eta, "Failed to sample near-dock (<5 m) ETA during RENDEZVOUS")
                assert near_dock_eta is not None and near_dock_max_win_eta is not None
                # Must never report 246 s while hovering < 5 m from berth!
                self.assertLessEqual(near_dock_eta, 15.0)
                self.assertGreater(near_dock_max_win_eta, near_dock_eta + 100.0)

                # Verify authoritative pre-dock corridor state was logged before latch snap
                dock_ev = next((e for e in reversed(w.autonomy.events) if e["kind"] == "plan_docked"), None)
                self.assertIsNotNone(dock_ev)
                pdm = dock_ev["payload"].get("pre_dock_metrics")
                self.assertIsInstance(pdm, dict)
                self.assertTrue(pdm["corridor_ok"])
                self.assertGreater(pdm["range_m"], 0.0)
                self.assertLessEqual(pdm["range_m"], 10.0)
                self.assertLessEqual(pdm["rel_speed_mps"], 1.5)
                self.assertLessEqual(pdm["angle_deg"], 12.0)
                self.assertLessEqual(pdm["roll_deg"], 18.0)
                self.assertLessEqual(pdm["lateral_m"], pdm["max_lateral_m"])
            finally:
                w.close(clean_shutdown=True)

    def test_ceres_low_g_ntr_trajectory_accuracy_and_eta_padding(self) -> None:
        """F4.1: Low-thrust NTR finite-burn differential shooting & multi-body samples eliminate the 157.4 km end error."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "ceres_ntr.db", npc_count=0, starter_drive="ceres_courier_ntr")
            try:
                w.runtime.start()
                res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                self.assertTrue(res["ok"], res)
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                self.assertGreater(float(bal["eta_padding_s"]), 500.0)
                self.assertLess(float(bal["nominal_tof_s"]), float(bal["max_window_s"]))

                mp = w.autonomy.plans[bal["plan_id"]]
                s_last = mp.candidate.trajectory_samples[-1]
                t_last = int(s_last["epoch_ns"])
                port_at_last = w.catalogue.port_state_bci("ceres_high_depot", str(mp.candidate.dest_berth_id), t_last)
                err_to_port = norm(sub(tuple(float(c) for c in s_last["r_m"]), port_at_last.position_m))
                # Audit baseline was 157,393.4 m; multi-body finite-burn rollout must stay < 5,000 m!
                self.assertLess(err_to_port, 5_000.0, f"NTR final sample error to port too large: {err_to_port:.1f} m")

                self.assertTrue(w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})["ok"])
                w.autonomy.advance_ship_to("hesper_01", t_last)
                nd = w.scheduler.nodes["hesper_01"]
                err_to_ship = norm(sub(nd.position_m, tuple(float(c) for c in s_last["r_m"])))
                self.assertLess(err_to_ship, 5_000.0, f"NTR final sample error to actual ship too large: {err_to_ship:.1f} m")

                w.autonomy.advance_ship_to("hesper_01", int(mp.candidate.arrival_epoch_ns) + 120 * NS_PER_SECOND)
                self.assertEqual(mp.status, "COMPLETED")
                self.assertEqual(nd.fidelity, "DOCKED")
                dock_ev = next((e for e in reversed(w.autonomy.events) if e["kind"] == "plan_docked"), None)
                self.assertIsNotNone(dock_ev)
                self.assertTrue(dock_ev["payload"]["pre_dock_metrics"]["corridor_ok"])
            finally:
                w.close(clean_shutdown=True)

    def test_earth_balanced_trajectory_accuracy_across_flip_and_brake(self) -> None:
        """F4.1: Ceres -> Earth BALANCED gravity-integrated rollout eliminates the 1.17M km zero-g polyline error."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "earth_ep.db", npc_count=0, starter_drive="epstein_torch")
            try:
                w.runtime.start()
                res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "earth_leo_gateway"},
                )
                self.assertTrue(res["ok"], res)
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                self.assertLessEqual(float(bal["nominal_tof_s"]), float(bal["max_window_s"]))
                self.assertGreaterEqual(float(bal["eta_padding_s"]), 0.0)

                mp = w.autonomy.plans[bal["plan_id"]]
                samples = mp.candidate.trajectory_samples
                flip_st = next(s for s in mp.candidate.stages if s.params.get("mode") == "brachistochrone_flip")
                self.assertTrue(w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})["ok"])
                nd = w.scheduler.nodes["hesper_01"]
                frame = mp.candidate.trajectory_frame or "SOL_ICRF"

                def _err_km(t_ns: int) -> tuple[float, tuple[float, float, float]]:
                    w.autonomy.advance_ship_to("hesper_01", t_ns)
                    sv = w.catalogue.frames.transform(
                        StateVector(nd.frame_id, nd.epoch_ns, nd.position_m, nd.velocity_mps), frame
                    )
                    pr, _ = _interp_trajectory_sample(samples, t_ns)
                    return norm(sub(sv.position_m, pr)) / 1_000.0, sv.position_m

                err_fs_km, _ = _err_km(int(flip_st.earliest_ns))
                err_fm_km, p_fm = _err_km(int(mp.candidate.flip_epoch_ns))
                err_fp_km = norm(sub(p_fm, tuple(mp.candidate.flip_point_m))) / 1_000.0
                err_bs_km, _ = _err_km(int(flip_st.latest_ns))
                err_end_km, _ = _err_km(int(samples[-1]["epoch_ns"]))

                # Audit baseline was 1,169,633 km / 1,169,660 km / 1,169,687 km (and 33,980 km at end)
                self.assertLess(err_fs_km, 25_000.0, f"Earth flip-start err={err_fs_km:.1f} km")
                self.assertLess(err_fm_km, 25_000.0, f"Earth flip-mid err={err_fm_km:.1f} km")
                self.assertLess(err_fp_km, 25_000.0, f"Earth flip_point_m err={err_fp_km:.1f} km")
                self.assertLess(err_bs_km, 25_000.0, f"Earth brake-start err={err_bs_km:.1f} km")
                self.assertLess(err_end_km, 30_000.0, f"Earth brake-end err={err_end_km:.1f} km")
            finally:
                w.close(clean_shutdown=True)

    def test_starter_fleet_occupied_berth_auto_select_explicit_reject_and_all_occupied(self) -> None:
        """F4.2: In 3-ship starter fleet (kestrel_03 on ceres_high_depot:berth_alpha), default picks berth_beta & explicit alpha rejects."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "fleet_berth.db", npc_count=0, starter_drive="epstein_torch", player_ships=3)
            try:
                w.runtime.start()
                k3 = w.scheduler.nodes["kestrel_03"]
                self.assertEqual(k3.fidelity, "DOCKED")
                self.assertEqual(k3.docked_station_id, "ceres_high_depot")
                self.assertEqual(k3.docked_berth_id, "berth_alpha")

                # 1a. Strict explicit request for occupied berth_alpha fails cleanly at plan time with available_berths=['berth_beta']
                rej_alpha = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha", "strict_berth": True},
                )
                self.assertFalse(rej_alpha["ok"])
                self.assertEqual(rej_alpha["reason"], "BERTH_OCCUPIED")
                self.assertEqual(rej_alpha["occupied_by"], "kestrel_03")
                self.assertEqual(rej_alpha["occupancy_kind"], "docked")
                self.assertEqual(rej_alpha["available_berths"], ["berth_beta"])

                # 1b. Non-strict request naming occupied berth_alpha (e.g. default UI dropdown) reassigns cleanly to open berth_beta
                reass = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )
                self.assertTrue(reass["ok"], reass)
                self.assertTrue(reass.get("berth_reassigned"))
                self.assertEqual(reass.get("requested_berth_id"), "berth_alpha")
                self.assertEqual(reass.get("reassigned_from_occupied_by"), "kestrel_03")
                self.assertEqual(reass.get("dest_berth_id"), "berth_beta")
                bal_r = next(c for c in reass["candidates"] if c["profile_name"] == "BALANCED")
                self.assertEqual(bal_r["dest_berth_id"], "berth_beta")
                self.assertIn("berth_reassigned_from_occupied:berth_alpha->berth_beta:kestrel_03", bal_r["warnings"])

                # 2. Explicit opt-in allow_occupied_berth=True is allowed with explicit warning
                opt_in = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha", "allow_occupied_berth": True},
                )
                self.assertTrue(opt_in["ok"], opt_in)
                bal_opt = next(c for c in opt_in["candidates"] if c["profile_name"] == "BALANCED")
                self.assertIn("berth_currently_occupied:berth_alpha:kestrel_03", bal_opt["warnings"])
                # Approving that plan without allow_occupied_berth=True is also guarded
                rej_ap = w.autonomy.approve_plan(bal_opt["plan_id"], "acc_captain", {"candidate_hash": bal_opt["candidate_hash"]})
                self.assertFalse(rej_ap["ok"])
                self.assertEqual(rej_ap["reason"], "berth_occupied")
                self.assertEqual(rej_ap["occupied_by"], "kestrel_03")

                # 3. Unspecified dest_berth_id auto-selects free berth_beta (never flies to 6.7 cm of occupied berth_alpha!)
                auto_res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                self.assertTrue(auto_res["ok"], auto_res)
                self.assertTrue(auto_res.get("berth_auto_selected"))
                self.assertEqual(auto_res.get("auto_selected_from_occupied"), "berth_alpha")
                self.assertEqual(auto_res.get("dest_berth_id"), "berth_beta")
                bal = next(c for c in auto_res["candidates"] if c["profile_name"] == "BALANCED")
                self.assertEqual(bal["dest_berth_id"], "berth_beta")
                self.assertIn("auto_selected_free_berth:berth_beta", bal["warnings"])

                ap_ok = w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})
                self.assertTrue(ap_ok["ok"], ap_ok)

                # 4. While hesper_01 holds an active inbound DOCK plan for berth_beta, all berths at ceres_high_depot are taken!
                rej_m2 = w.autonomy.request_transfer_plans(
                    ship_id="meridian_02", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                self.assertFalse(rej_m2["ok"])
                self.assertEqual(rej_m2["reason"], "BERTH_OCCUPIED")
                self.assertEqual(rej_m2["available_berths"], [])
                self.assertIn("berth_alpha", rej_m2["occupied_berths"])
                self.assertIn("berth_beta", rej_m2["occupied_berths"])
                self.assertEqual(rej_m2["occupied_berths"]["berth_beta"]["kind"], "inbound_plan")
                self.assertEqual(rej_m2["occupied_berths"]["berth_beta"]["ship_id"], "hesper_01")

                # 5. Execute hesper_01 transfer to completion -> docks cleanly at berth_beta (not HOLDING dock_rejected!)
                mp = w.autonomy.plans[bal["plan_id"]]
                w.autonomy.advance_ship_to("hesper_01", int(mp.candidate.arrival_epoch_ns) + 120 * NS_PER_SECOND)
                h1 = w.scheduler.nodes["hesper_01"]
                self.assertEqual(mp.status, "COMPLETED")
                self.assertEqual(h1.fidelity, "DOCKED")
                self.assertEqual(h1.docked_station_id, "ceres_high_depot")
                self.assertEqual(h1.docked_berth_id, "berth_beta")
                dock_ev = next((e for e in reversed(w.autonomy.events) if e["kind"] == "plan_docked"), None)
                self.assertIsNotNone(dock_ev)
                self.assertTrue(dock_ev["payload"]["pre_dock_metrics"]["corridor_ok"])
            finally:
                w.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
