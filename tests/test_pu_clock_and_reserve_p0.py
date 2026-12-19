"""P0 Regression Suite: Burn-boundary monotonic progress & pre-spend reserve/propellant correctness (F1.1-F1.5)."""
from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from flight_lab.universe.autonomy import AutonomyController
from flight_lab.universe.ceres_world import create_sol_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.engineering import ShipEngineeringState, advance_engineering_interval
from flight_lab.universe.ephemeris import CERES_GM_M3_S2, CERES_LOW_DEPOT_RADIUS_M, build_sol_ceres_catalogue
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.planner import ManoeuvreStage, PlanCandidate, plan_continuous_burn, plan_station_transfer
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.scheduler import HybridPropagationScheduler, HybridShipNode


async def _http_post_json(
    host: str,
    port: int,
    path: str,
    token: str,
    body: dict,
) -> tuple[int, dict]:
    reader, writer = await asyncio.open_connection(host, port)
    try:
        payload = json.dumps(body).encode("utf-8")
        hdrs = [
            f"POST {path} HTTP/1.1",
            f"Host: {host}:{port}",
            f"Authorization: Bearer {token}",
            "Content-Type: application/json",
            f"Content-Length: {len(payload)}",
            "Connection: close",
        ]
        writer.write(("\r\n".join(hdrs) + "\r\n\r\n").encode("latin1") + payload)
        await writer.drain()
        resp = await asyncio.wait_for(reader.read(), timeout=10.0)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
    head, _, raw_body = resp.partition(b"\r\n\r\n")
    code = int(head.decode("latin1").split("\r\n", 1)[0].split(" ")[1])
    return code, (json.loads(raw_body.decode("utf-8")) if raw_body else {})


class PUClockAndReserveP0Tests(unittest.TestCase):
    def _make_ceres_epstein_world(self, db_path: Path):
        w, tokens = create_sol_universe(db_path, npc_count=0, starter_drive="epstein_torch")
        w.runtime.start()
        return w, tokens

    def test_f1_1_brachistochrone_submillisecond_boundary_sweep_no_stall(self) -> None:
        """F1.1: Sweep sub-millisecond offsets across the brachistochrone accel boundary without hanging."""
        offsets_ns = (2_000_000, 1_000_000, 999_000, 500_000, 10_000, 1_000, 500, 1, 0)
        # 1. Bounded subprocess verification on the exact 0.5 ms and 0.01 ms dead-zone triggers (never hangs harness)
        sub_code = (
            "import tempfile; from pathlib import Path; "
            "from flight_lab.universe.ceres_world import create_sol_universe; "
            "from flight_lab.universe.clock import NS_PER_SECOND; "
            "td = tempfile.mkdtemp(); "
            "w, _ = create_sol_universe(Path(td)/'s.db', npc_count=0, starter_drive='epstein_torch'); "
            "w.runtime.start(); "
            "res = w.autonomy.request_transfer_plans(ship_id='hesper_01', principal_id='acc_captain', "
            "request={'dest_station_id': 'ceres_high_depot'}); "
            "c = next(x for x in res['candidates'] if x['profile_name']=='BALANCED'); "
            "w.autonomy.approve_plan(c['plan_id'], 'acc_captain', {'candidate_hash': c['candidate_hash']}); "
            "mp = w.autonomy.plans[c['plan_id']]; "
            "end_ns = mp.candidate.stages[1].latest_ns; "
            "off = int(__import__('sys').argv[1]); "
            "w.autonomy.advance_ship_to('hesper_01', end_ns - off); "
            "w.autonomy.advance_ship_to('hesper_01', end_ns + NS_PER_SECOND); "
            "assert w.scheduler.nodes['hesper_01'].epoch_ns == end_ns + NS_PER_SECOND; "
            "assert mp.progress.sequence >= 2; "
            "w.close(clean_shutdown=True)"
        )
        for off in (500_000, 10_000):
            proc = subprocess.run(
                [sys.executable, "-c", sub_code, str(off)],
                timeout=8.0,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, f"offset={off}ns failed: {proc.stderr}")

        # 2. Full in-process sweep across all 9 offsets including exact 0 ns and 1 ns
        with tempfile.TemporaryDirectory() as td:
            for idx, off_ns in enumerate(offsets_ns):
                w, _ = self._make_ceres_epstein_world(Path(td) / f"off_{idx}.db")
                try:
                    res = w.autonomy.request_transfer_plans(
                        ship_id="hesper_01",
                        principal_id="acc_captain",
                        request={"dest_station_id": "ceres_high_depot"},
                    )
                    self.assertTrue(res["ok"])
                    bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                    self.assertTrue(w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})["ok"])
                    mp = w.autonomy.plans[bal["plan_id"]]
                    end_ns = mp.candidate.stages[1].latest_ns
                    t0_wall = time.perf_counter()
                    w.autonomy.advance_ship_to("hesper_01", end_ns - off_ns)
                    w.autonomy.advance_ship_to("hesper_01", end_ns + NS_PER_SECOND)
                    elapsed_wall = time.perf_counter() - t0_wall
                    self.assertLess(elapsed_wall, 3.0, f"offset={off_ns}ns took too long ({elapsed_wall:.2f}s)")
                    node = w.scheduler.nodes["hesper_01"]
                    self.assertEqual(node.epoch_ns, end_ns + NS_PER_SECOND)
                    self.assertGreaterEqual(mp.progress.sequence, 2, f"offset={off_ns}ns failed to cross burn boundary")
                    self.assertEqual(mp.status, "EXECUTING")
                finally:
                    w.close(clean_shutdown=True)

            # 3. 60 Hz cadence across the exact flip boundary completes flight cleanly
            w60, _ = self._make_ceres_epstein_world(Path(td) / "cadence60.db")
            try:
                res60 = w60.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                bal60 = next(c for c in res60["candidates"] if c["profile_name"] == "BALANCED")
                w60.autonomy.approve_plan(bal60["plan_id"], "acc_captain", {"candidate_hash": bal60["candidate_hash"]})
                mp60 = w60.autonomy.plans[bal60["plan_id"]]
                end_ns = mp60.candidate.stages[1].latest_ns
                # Fast-forward to 0.5 s before flip, then step at 60 Hz (16.666667 ms) for 1.5 s across boundary
                w60.autonomy.advance_ship_to("hesper_01", end_ns - 500_000_000)
                t_cur = w60.scheduler.nodes["hesper_01"].epoch_ns
                tick_ns = NS_PER_SECOND // 60
                for _ in range(95):
                    t_cur += tick_ns
                    w60.autonomy.advance_ship_to("hesper_01", t_cur)
                self.assertGreaterEqual(mp60.progress.sequence, 2)
                self.assertEqual(mp60.status, "EXECUTING")
                # Finish transfer
                for _ in range(30):
                    if mp60.status in ("COMPLETED", "FAILED", "HOLDING"):
                        break
                    w60.advance_by_seconds(60.0)
                self.assertEqual(mp60.status, "COMPLETED")
            finally:
                w60.close(clean_shutdown=True)

    def test_f1_2_all_burn_boundaries_reload_precision_and_fail_closed_progress_guard(self) -> None:
        """F1.2: Sub-ms boundaries + export/restore exact precision across burn executors & fail-closed stall guard."""
        with tempfile.TemporaryDirectory() as td:
            # 1. Brachistochrone accel + brake sub-ms boundary with exact checkpoint/restore right at 0.5 ms before end
            w, _ = self._make_ceres_epstein_world(Path(td) / "reload_b.db")
            try:
                res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})
                mp = w.autonomy.plans[bal["plan_id"]]
                end_s1 = mp.candidate.stages[1].latest_ns
                # Advance to 0.5 ms before stage 1 completion, export & restore into fresh controller
                w.autonomy.advance_ship_to("hesper_01", end_s1 - 500_000)
                exact_elapsed_before = mp.progress.stage_elapsed_s
                exact_dur_before = mp.candidate.stages[1].duration_s
                snap = w.autonomy.export_state()
                fresh_sched = HybridPropagationScheduler(w.catalogue)
                fresh_ctrl = AutonomyController(w.catalogue, fresh_sched, universe_id=w.autonomy.universe_id)
                fresh_ctrl.restore_state(snap)
                mp_r = fresh_ctrl.plans[bal["plan_id"]]
                self.assertEqual(mp_r.progress.stage_elapsed_s, exact_elapsed_before)
                self.assertEqual(mp_r.candidate.stages[1].duration_s, exact_dur_before)
                # Cross stage 1 boundary after reload
                fresh_ctrl.advance_ship_to("hesper_01", end_s1 + NS_PER_SECOND)
                self.assertGreaterEqual(mp_r.progress.sequence, 2)
                # Cross stage 3 (brachistochrone_brake) sub-ms boundary
                end_s3 = mp_r.candidate.stages[3].latest_ns
                fresh_ctrl.advance_ship_to("hesper_01", end_s3 - 500_000)
                fresh_ctrl.advance_ship_to("hesper_01", end_s3 + NS_PER_SECOND)
                self.assertEqual(fresh_sched.nodes["hesper_01"].epoch_ns, end_s3 + NS_PER_SECOND)
                # Finish full flight cleanly
                t_fin = end_s3 + 300 * NS_PER_SECOND
                fresh_ctrl.advance_ship_to("hesper_01", t_fin)
                self.assertEqual(mp_r.status, "COMPLETED")
            finally:
                w.close(clean_shutdown=True)

            # 2. Finite burn (INTRA_SOI ballistic BURN + INSERT) sub-ms boundary sweep
            wb, _ = self._make_ceres_epstein_world(Path(td) / "ballistic_b.db")
            try:
                res_b = wb.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "trajectory_mode": "ballistic"},
                )
                self.assertTrue(res_b["ok"])
                c_b = next(c for c in res_b["candidates"] if c["profile_name"] == "BALANCED")
                self.assertTrue(wb.autonomy.approve_plan(c_b["plan_id"], "acc_captain", {"candidate_hash": c_b["candidate_hash"]})["ok"])
                mp_b = wb.autonomy.plans[c_b["plan_id"]]
                for st_idx in (1, 3):  # BURN and INSERT
                    st_end = mp_b.candidate.stages[st_idx].latest_ns
                    wb.autonomy.advance_ship_to("hesper_01", st_end - 500_000)
                    wb.autonomy.advance_ship_to("hesper_01", st_end + NS_PER_SECOND)
                    self.assertGreater(mp_b.progress.sequence, st_idx)
                    self.assertEqual(wb.scheduler.nodes["hesper_01"].epoch_ns, st_end + NS_PER_SECOND)
            finally:
                wb.close(clean_shutdown=True)

            # 3. Fail-closed monotonic-progress guard catches a broken zero-progress executor in 1 iteration
            cat = build_sol_ceres_catalogue()
            sched = HybridPropagationScheduler(cat)
            v_circ = math.sqrt(CERES_GM_M3_S2 / CERES_LOW_DEPOT_RADIUS_M)
            node = HybridShipNode(
                ship_id="guard_01",
                primary_body_id="ceres",
                epoch_ns=0,
                position_m=(CERES_LOW_DEPOT_RADIUS_M, 0.0, 0.0),
                velocity_mps=(0.0, v_circ, 0.0),
                fidelity="ACTIVE",
                profile=get_propulsion_profile("epstein_torch"),
                engineering=ShipEngineeringState(dry_mass_kg=3_800.0, main_fuel_kg=500.0, main_fuel_cap_kg=1_000.0),
            )
            sched.add_node(node)
            ctrl = AutonomyController(cat, sched, universe_id="u-guard")
            cand = plan_continuous_burn(node, duration_s=100.0, throttle=0.5)["candidate"]
            mp_g = ctrl.propose_candidate(cand)
            self.assertTrue(ctrl.approve_plan(cand.plan_id, "acc_cap", {"candidate_hash": cand.candidate_hash})["ok"])
            # Monkeypatch finite burn executor to simulate a no-op stall bug
            ctrl._execute_finite_burn_chunk = lambda *args, **kwargs: {"events": []}  # type: ignore[method-assign]
            t0_w = time.perf_counter()
            out = ctrl.advance_ship_to("guard_01", 10 * NS_PER_SECOND)
            self.assertLess(time.perf_counter() - t0_w, 1.0)
            self.assertTrue(out["ok"])
            self.assertEqual(node.epoch_ns, 10 * NS_PER_SECOND)
            self.assertEqual(mp_g.status, "HOLDING")
            self.assertEqual(mp_g.progress.suspended_reason, "executor_stalled_no_progress")
            self.assertTrue(any(e["kind"] == "plan_held_executor_stall" for e in out["events"]))

    def test_f1_3_37kg_35kg_reserve_approval_rejection_and_exact_floor_enforcement(self) -> None:
        """F1.3: Reuse the exact 37 kg / 35 kg case; reject infeasible transfer approval & never cross 35.0 kg floor."""
        with tempfile.TemporaryDirectory() as td:
            # Part A: Exact 37 kg / 35 kg transfer approval MUST be rejected without stranding or superseding active plan
            w, _ = self._make_ceres_epstein_world(Path(td) / "r37_35.db")
            try:
                node = w.scheduler.nodes["hesper_01"]
                node.engineering.cargo_mass_kg = 2_000.0
                node.engineering.main_fuel_kg = 37.0
                res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "trajectory_mode": "brachistochrone"},
                )
                self.assertTrue(res["ok"])
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                low_g = next(c for c in res["candidates"] if c["profile_name"] == "LOW_G")
                self.assertGreater(bal["estimated_propellant_kg"], 4.0)

                # Approve infeasible 35 kg reserve on 37 kg tank -> rejected!
                rej = w.autonomy.approve_plan(
                    bal["plan_id"],
                    "acc_captain",
                    {"candidate_hash": bal["candidate_hash"], "min_fuel_reserve_kg": 35.0},
                )
                self.assertFalse(rej["ok"])
                self.assertEqual(rej["reason"], "insufficient_fuel_for_reserve")
                self.assertEqual(node.fidelity, "DOCKED")
                self.assertEqual(node.engineering.main_fuel_kg, 37.0)

                # Approve feasible LOW_G plan first, then verify infeasible replacement with supersede_existing leaves it untouched
                self.assertTrue(
                    w.autonomy.approve_plan(low_g["plan_id"], "acc_captain", {"candidate_hash": low_g["candidate_hash"]})["ok"]
                )
                rej_sup = w.autonomy.approve_plan(
                    bal["plan_id"],
                    "acc_captain",
                    {"candidate_hash": bal["candidate_hash"], "min_fuel_reserve_kg": 35.0, "supersede_existing": True},
                )
                self.assertFalse(rej_sup["ok"])
                self.assertEqual(rej_sup["reason"], "insufficient_fuel_for_reserve")
                self.assertEqual(w.autonomy.active_plan_for_ship("hesper_01").candidate.plan_id, low_g["plan_id"])

                # Also reject infeasible max_propellant_kg on transfer without allow_partial_burn
                rej_prop = w.autonomy.approve_plan(
                    bal["plan_id"],
                    "acc_captain",
                    {"candidate_hash": bal["candidate_hash"], "max_propellant_kg": 0.1, "supersede_existing": True},
                )
                self.assertFalse(rej_prop["ok"])
                self.assertEqual(rej_prop["reason"], "insufficient_propellant_budget")
                self.assertEqual(w.autonomy.active_plan_for_ship("hesper_01").candidate.plan_id, low_g["plan_id"])
            finally:
                w.close(clean_shutdown=True)

            # Part B: Exact 37 kg / 35 kg executed with explicit allow_partial_burn=True MUST hold at >= 35.0 kg (never 34.995786)
            w2, _ = self._make_ceres_epstein_world(Path(td) / "r37_35_exec.db")
            try:
                node2 = w2.scheduler.nodes["hesper_01"]
                node2.engineering.cargo_mass_kg = 2_000.0
                node2.engineering.main_fuel_kg = 37.0
                res2 = w2.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "trajectory_mode": "brachistochrone"},
                )
                bal2 = next(c for c in res2["candidates"] if c["profile_name"] == "BALANCED")
                app2 = w2.autonomy.approve_plan(
                    bal2["plan_id"],
                    "acc_captain",
                    {"candidate_hash": bal2["candidate_hash"], "min_fuel_reserve_kg": 35.0, "allow_partial_burn": True},
                )
                self.assertTrue(app2["ok"], app2)
                mp2 = w2.autonomy.plans[bal2["plan_id"]]
                for _ in range(12):
                    if mp2.status == "HOLDING":
                        break
                    w2.advance_by_seconds(60.0)
                self.assertEqual(mp2.status, "HOLDING")
                self.assertEqual(mp2.progress.suspended_reason, "reserve_limit_reached")
                self.assertGreaterEqual(node2.engineering.main_fuel_kg, 35.0 - 1e-9)
                self.assertLessEqual(mp2.progress.consumed_propellant_kg, 2.0 + 1e-9)
            finally:
                w2.close(clean_shutdown=True)

            # Part C: Feasible approval then fuel drained below reserve BEFORE departure holds WITHOUT auto-undocking
            # Test in multi-ship world (player_ships=3) so advance_universe_step multi-ship departure path is exercised!
            w3, _ = create_sol_universe(Path(td) / "r_pre_dep_drain.db", npc_count=0, starter_drive="epstein_torch", player_ships=3)
            w3.runtime.start()
            try:
                node3 = w3.scheduler.nodes["hesper_01"]
                res3 = w3.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_beta", "depart_epoch_ns": 60 * NS_PER_SECOND},
                )
                bal3 = next(c for c in res3["candidates"] if c["profile_name"] == "BALANCED")
                self.assertTrue(w3.autonomy.approve_plan(bal3["plan_id"], "acc_captain", {"candidate_hash": bal3["candidate_hash"]})["ok"])
                node3.engineering.main_fuel_kg = 29.0  # drained below 30.0 reserve before departure
                w3.advance_by_seconds(120.0)
                mp3 = w3.autonomy.plans[bal3["plan_id"]]
                self.assertEqual(mp3.status, "HOLDING")
                self.assertEqual(mp3.progress.suspended_reason, "reserve_limit_reached")
                self.assertEqual(node3.fidelity, "DOCKED")
                self.assertEqual(node3.engineering.main_fuel_kg, 29.0)
            finally:
                w3.close(clean_shutdown=True)

    def test_f1_4_hash_only_approval_preserves_plot_specific_reserve(self) -> None:
        """F1.4: Plot-specific min_fuel_reserve_kg is bound to PlanCandidate & candidate_hash and preserved on hash-only approval."""
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                db = Path(td) / "hash_res.db"
                w, tokens = self._make_ceres_epstein_world(db)
                gw = PersistentApiGateway(
                    w.runtime,
                    w.store,
                    w.auth,
                    w.catalogue,
                    bind_host="127.0.0.1",
                    port=0,
                    recovery_mgr=w.recovery,
                    planner_handler=w.autonomy.request_transfer_plans,
                    autonomy_handler=w.autonomy,
                )
                host, port = await gw.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                try:
                    # Standing orders stay at default 30.0 kg
                    self.assertEqual(w.autonomy.get_standing_orders("hesper_01")["min_fuel_reserve_kg"], 30.0)

                    # Plot with four distinct plot-specific reserves (15.0, 30.0, 31.5, 2796.0)
                    r15 = w.autonomy.request_transfer_plans(
                        ship_id="hesper_01", principal_id="acc_captain",
                        request={"dest_station_id": "ceres_high_depot", "min_fuel_reserve_kg": 15.0},
                    )
                    r30 = w.autonomy.request_transfer_plans(
                        ship_id="hesper_01", principal_id="acc_captain",
                        request={"dest_station_id": "ceres_high_depot", "min_fuel_reserve_kg": 30.0},
                    )
                    r315 = w.autonomy.request_transfer_plans(
                        ship_id="hesper_01", principal_id="acc_captain",
                        request={"dest_station_id": "ceres_high_depot", "min_fuel_reserve_kg": 31.5},
                    )
                    r2796 = w.autonomy.request_transfer_plans(
                        ship_id="hesper_01", principal_id="acc_captain",
                        request={"dest_station_id": "ceres_high_depot", "min_fuel_reserve_kg": 2796.0, "trajectory_mode": "brachistochrone"},
                    )
                    c15 = next(c for c in r15["candidates"] if c["profile_name"] == "BALANCED")
                    c30 = next(c for c in r30["candidates"] if c["profile_name"] == "BALANCED")
                    c315 = next(c for c in r315["candidates"] if c["profile_name"] == "BALANCED")
                    c2796 = next(c for c in r2796["candidates"] if c["profile_name"] == "BALANCED")

                    # Distinct candidate_hash per plot-specific reserve & exposed in summary_dict
                    self.assertEqual(c15["min_fuel_reserve_kg"], 15.0)
                    self.assertEqual(c315["min_fuel_reserve_kg"], 31.5)
                    self.assertEqual(c2796["min_fuel_reserve_kg"], 2796.0)
                    self.assertNotEqual(c15["candidate_hash"], c30["candidate_hash"])
                    self.assertNotEqual(c30["candidate_hash"], c315["candidate_hash"])
                    self.assertNotEqual(c315["candidate_hash"], c2796["candidate_hash"])

                    # Hash-only REST approval preserves explicitly lower 15.0 plot reserve too!
                    code15, resp15 = await _http_post_json(
                        host,
                        port,
                        f"/api/v2/plans/{c15['plan_id']}/approve",
                        cap_tok,
                        {"candidate_hash": c15["candidate_hash"], "allow_offline_execution": True, "supersede_existing": True},
                    )
                    self.assertEqual(code15, 200, resp15)
                    self.assertEqual(w.autonomy.plans[c15["plan_id"]].authority_limits["min_fuel_reserve_kg"], 15.0)

                    # Hash-only REST approval (exact Godot/Web client payload) preserves 2796.0 reserve!
                    code, resp = await _http_post_json(
                        host,
                        port,
                        f"/api/v2/plans/{c2796['plan_id']}/approve",
                        cap_tok,
                        {"candidate_hash": c2796["candidate_hash"], "allow_offline_execution": True, "supersede_existing": True},
                    )
                    self.assertEqual(code, 200, resp)
                    self.assertTrue(resp["ok"])
                    mp = w.autonomy.plans[c2796["plan_id"]]
                    self.assertEqual(mp.authority_limits["min_fuel_reserve_kg"], 2796.0)

                    # Verify export/restore & SQLite reopen preserve candidate.min_fuel_reserve_kg and authority_limits
                    w.close(clean_shutdown=True)
                    await gw.close()
                    gw = None

                    w_re = open_ceres_universe(db, require_recovery_if_unclean=False)
                    try:
                        w_re.runtime.start()
                        mp_re = w_re.autonomy.plans[c2796["plan_id"]]
                        self.assertEqual(mp_re.candidate.min_fuel_reserve_kg, 2796.0)
                        self.assertEqual(mp_re.authority_limits["min_fuel_reserve_kg"], 2796.0)

                        # Simulate unexpected fuel loss mid-flight -> preserved 2796.0 floor MUST hold without violation!
                        w_re.advance_by_seconds(60.0)
                        n_re = w_re.scheduler.nodes["hesper_01"]
                        n_re.engineering.main_fuel_kg = 2796.3
                        for _ in range(10):
                            if mp_re.status == "HOLDING":
                                break
                            w_re.advance_by_seconds(60.0)
                        self.assertEqual(mp_re.status, "HOLDING")
                        self.assertEqual(mp_re.progress.suspended_reason, "reserve_limit_reached")
                        self.assertGreaterEqual(n_re.engineering.main_fuel_kg, 2796.0 - 1e-9)

                        # Also verify legacy export dict without min_fuel_reserve_kg restores cleanly
                        snap_legacy = w_re.autonomy.export_state()
                        for pd in snap_legacy["plans"].values():
                            pd.pop("min_fuel_reserve_kg", None)
                        sched_leg = HybridPropagationScheduler(w_re.catalogue)
                        ctrl_leg = AutonomyController(w_re.catalogue, sched_leg, universe_id=w_re.autonomy.universe_id)
                        ctrl_leg.restore_state(snap_legacy)
                        self.assertIsNone(ctrl_leg.plans[c2796["plan_id"]].candidate.min_fuel_reserve_kg)
                    finally:
                        w_re.close(clean_shutdown=True)
                finally:
                    if gw is not None:
                        await gw.close()
                        w.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_f1_5_pre_spend_propellant_and_reserve_clamping_fine_and_coarse_steps(self) -> None:
        """F1.5: Pre-spend clamping enforces both min_fuel_reserve_kg and max_propellant_kg across fine & 1800s coarse steps."""
        # 1. Direct unit test of advance_engineering_interval(max_main_fuel_spend_kg=...) including thermal-derate recovery
        ep = get_propulsion_profile("epstein_torch")
        eng = ShipEngineeringState(
            dry_mass_kg=4_200.0, main_fuel_kg=100.0, main_fuel_cap_kg=2_800.0,
            temp_k=890.0, t_warn_k=780.0, t_trip_k=950.0, radiator_area_m2=80.0,
        )
        out = advance_engineering_interval(
            eng, 1_800.0, requested_thrust_n=120_000.0, profile=ep, max_main_fuel_spend_kg=1.5,
        )
        self.assertLessEqual(out.consumed_main_fuel_kg, 1.5 + 1e-12)
        self.assertGreaterEqual(eng.main_fuel_kg, 98.5 - 1e-12)
        self.assertAlmostEqual(out.delivered_impulse_n_s, out.consumed_main_fuel_kg * ep.exhaust_velocity_mps, places=3)
        self.assertFalse(any(ev.get("kind") == "main_fuel_exhausted" for ev in out.events))

        with tempfile.TemporaryDirectory() as td:
            # 2. Local Ceres budget case: max_propellant_kg = 0.1 (previously overshot to 0.330511 kg = 3.3x!)
            w_loc, _ = self._make_ceres_epstein_world(Path(td) / "loc_budget.db")
            try:
                res = w_loc.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                app = w_loc.autonomy.approve_plan(
                    bal["plan_id"],
                    "acc_captain",
                    {"candidate_hash": bal["candidate_hash"], "max_propellant_kg": 0.1, "allow_partial_burn": True},
                )
                self.assertTrue(app["ok"], app)
                mp = w_loc.autonomy.plans[bal["plan_id"]]
                w_loc.advance_by_seconds(120.0)
                node = w_loc.scheduler.nodes["hesper_01"]
                self.assertEqual(mp.status, "HOLDING")
                self.assertEqual(mp.progress.suspended_reason, "reserve_limit_reached")
                self.assertLessEqual(mp.progress.consumed_propellant_kg, 0.1 + 1e-9)
                self.assertGreaterEqual(node.engineering.main_fuel_kg, 2800.0 - 0.1 - 1e-9)
                # Resume must be denied once propellant budget is exhausted
                res_resume = w_loc.autonomy.plan_action(bal["plan_id"], "acc_captain", {"action": "resume"})
                self.assertFalse(res_resume["ok"])
                self.assertEqual(res_resume["reason"], "propellant_budget_exhausted_to_resume")
            finally:
                w_loc.close(clean_shutdown=True)

            # 3. Interplanetary Earth 1800s Sol coarse chunk crossing min_fuel_reserve_kg = 2705.0 (previously 2699.328 kg!)
            w_sr, _ = self._make_ceres_epstein_world(Path(td) / "sol_res.db")
            try:
                res_e = w_sr.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "earth_leo_gateway"},
                )
                bal_e = next(c for c in res_e["candidates"] if c["profile_name"] == "BALANCED")
                self.assertTrue(
                    w_sr.autonomy.approve_plan(
                        bal_e["plan_id"],
                        "acc_captain",
                        {"candidate_hash": bal_e["candidate_hash"], "min_fuel_reserve_kg": 2705.0, "allow_partial_burn": True},
                    )["ok"]
                )
                mp_e = w_sr.autonomy.plans[bal_e["plan_id"]]
                n_e = w_sr.scheduler.nodes["hesper_01"]
                for _ in range(12):
                    if mp_e.status == "HOLDING":
                        break
                    w_sr.advance_by_seconds(3_600.0)
                self.assertEqual(n_e.primary_body_id, "sol")
                self.assertEqual(mp_e.status, "HOLDING")
                self.assertEqual(mp_e.progress.suspended_reason, "reserve_limit_reached")
                self.assertGreaterEqual(n_e.engineering.main_fuel_kg, 2705.0 - 1e-9)
                self.assertLessEqual(2800.0 - n_e.engineering.main_fuel_kg, 95.0 + 1e-9)
            finally:
                w_sr.close(clean_shutdown=True)

            # 4. Interplanetary Earth 1800s Sol coarse chunk crossing max_propellant_kg = 110.0 (previously 115.570 kg!)
            w_sp, _ = self._make_ceres_epstein_world(Path(td) / "sol_prop.db")
            try:
                res_p = w_sp.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "earth_leo_gateway"},
                )
                bal_p = next(c for c in res_p["candidates"] if c["profile_name"] == "BALANCED")
                self.assertTrue(
                    w_sp.autonomy.approve_plan(
                        bal_p["plan_id"],
                        "acc_captain",
                        {"candidate_hash": bal_p["candidate_hash"], "max_propellant_kg": 110.0, "allow_partial_burn": True},
                    )["ok"]
                )
                mp_p = w_sp.autonomy.plans[bal_p["plan_id"]]
                n_p = w_sp.scheduler.nodes["hesper_01"]
                for _ in range(12):
                    if mp_p.status == "HOLDING":
                        break
                    w_sp.advance_by_seconds(3_600.0)
                self.assertEqual(n_p.primary_body_id, "sol")
                self.assertEqual(mp_p.status, "HOLDING")
                self.assertEqual(mp_p.progress.suspended_reason, "reserve_limit_reached")
                self.assertLessEqual(mp_p.progress.consumed_propellant_kg, 110.0 + 1e-9)
                self.assertGreaterEqual(n_p.engineering.main_fuel_kg, 2690.0 - 1e-9)
            finally:
                w_sp.close(clean_shutdown=True)

            # 5. Brachistochrone BRAKE & RENDEZVOUS & finite CONTINUOUS_BURN pre-spend clamping
            w_brk, _ = self._make_ceres_epstein_world(Path(td) / "brake_res.db")
            try:
                res_k = w_brk.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                bal_k = next(c for c in res_k["candidates"] if c["profile_name"] == "BALANCED")
                self.assertTrue(
                    w_brk.autonomy.approve_plan(bal_k["plan_id"], "acc_captain", {"candidate_hash": bal_k["candidate_hash"]})["ok"]
                )
                mp_k = w_brk.autonomy.plans[bal_k["plan_id"]]
                n_k = w_brk.scheduler.nodes["hesper_01"]
                # Advance into BRAKE stage (sequence 3), then tighten reserve just 0.25 kg below current fuel
                w_brk.advance_by_seconds(480.0)
                self.assertEqual(mp_k.progress.sequence, 3)
                tight_res = round(n_k.engineering.main_fuel_kg - 0.25, 4)
                mp_k.authority_limits["min_fuel_reserve_kg"] = tight_res
                w_brk.advance_by_seconds(120.0)
                self.assertEqual(mp_k.status, "HOLDING")
                self.assertEqual(mp_k.progress.suspended_reason, "reserve_limit_reached")
                self.assertGreaterEqual(n_k.engineering.main_fuel_kg, tight_res - 1e-9)
            finally:
                w_brk.close(clean_shutdown=True)

            # 6. Finite CONTINUOUS_BURN stops cleanly at exact min_fuel_reserve_kg AND exact max_propellant_kg
            cat = build_sol_ceres_catalogue()
            sched = HybridPropagationScheduler(cat)
            v_circ = math.sqrt(CERES_GM_M3_S2 / CERES_LOW_DEPOT_RADIUS_M)
            n_cb = HybridShipNode(
                ship_id="cb_01",
                primary_body_id="ceres",
                epoch_ns=0,
                position_m=(CERES_LOW_DEPOT_RADIUS_M, 0.0, 0.0),
                velocity_mps=(0.0, v_circ, 0.0),
                fidelity="ACTIVE",
                profile=get_propulsion_profile("ceres_courier_ntr"),
                engineering=ShipEngineeringState(dry_mass_kg=3_800.0, main_fuel_kg=900.0, main_fuel_cap_kg=1_200.0),
            )
            sched.add_node(n_cb)
            ctrl_cb = AutonomyController(cat, sched, universe_id="u-cb")
            c_cb = plan_continuous_burn(n_cb, duration_s=600.0, throttle=0.8)["candidate"]
            mp_cb = ctrl_cb.propose_candidate(c_cb)
            self.assertTrue(
                ctrl_cb.approve_plan(
                    c_cb.plan_id, "acc_cap",
                    {"candidate_hash": c_cb.candidate_hash, "min_fuel_reserve_kg": 865.0, "max_propellant_kg": 12.5},
                )["ok"]
            )
            ctrl_cb.advance_ship_to("cb_01", 600 * NS_PER_SECOND)
            self.assertEqual(mp_cb.status, "HOLDING")
            self.assertEqual(mp_cb.progress.suspended_reason, "reserve_limit_reached")
            self.assertLessEqual(mp_cb.progress.consumed_propellant_kg, 12.5 + 1e-9)
            self.assertGreaterEqual(n_cb.engineering.main_fuel_kg, 887.5 - 1e-9)

            # 7. Terminal RENDEZVOUS executor (_execute_rendezvous_chunk) pre-spend clamping (reserve & max_propellant)
            w_rv, _ = self._make_ceres_epstein_world(Path(td) / "rv_res.db")
            try:
                res_rv = w_rv.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                bal_rv = next(c for c in res_rv["candidates"] if c["profile_name"] == "BALANCED")
                self.assertTrue(
                    w_rv.autonomy.approve_plan(bal_rv["plan_id"], "acc_captain", {"candidate_hash": bal_rv["candidate_hash"]})["ok"]
                )
                mp_rv = w_rv.autonomy.plans[bal_rv["plan_id"]]
                n_rv = w_rv.scheduler.nodes["hesper_01"]
                # Advance precisely to start of RENDEZVOUS (just past brake end)
                w_rv.autonomy.advance_ship_to("hesper_01", mp_rv.candidate.stages[3].latest_ns + 10 * NS_PER_SECOND)
                self.assertEqual(mp_rv.progress.sequence, 4)
                rv_cap = mp_rv.progress.consumed_propellant_kg + 0.005
                mp_rv.authority_limits["max_propellant_kg"] = rv_cap
                w_rv.autonomy.advance_ship_to("hesper_01", n_rv.epoch_ns + 60 * NS_PER_SECOND)
                self.assertEqual(mp_rv.status, "HOLDING")
                self.assertEqual(mp_rv.progress.suspended_reason, "reserve_limit_reached")
                self.assertLessEqual(mp_rv.progress.consumed_propellant_kg, rv_cap + 1e-9)
            finally:
                w_rv.close(clean_shutdown=True)

            # 8. Dynamic capture executor (_execute_dynamic_capture_chunk) pre-spend clamping (coarse sub_s step)
            cat_dc = build_sol_ceres_catalogue()
            sched_dc = HybridPropagationScheduler(cat_dc)
            v_hyp = math.sqrt(2.0 * CERES_GM_M3_S2 / 1_200_000.0) * 1.35
            n_dc = HybridShipNode(
                ship_id="dc_01",
                primary_body_id="ceres",
                epoch_ns=0,
                position_m=(1_200_000.0, 0.0, 0.0),
                velocity_mps=(0.0, v_hyp, 0.0),
                fidelity="ACTIVE",
                profile=get_propulsion_profile("ceres_courier_ntr"),
                engineering=ShipEngineeringState(dry_mass_kg=3_800.0, main_fuel_kg=100.0, main_fuel_cap_kg=1_200.0),
            )
            sched_dc.add_node(n_dc)
            ctrl_dc = AutonomyController(cat_dc, sched_dc, universe_id="u-dc")
            dc_stage = ManoeuvreStage(
                sequence=0, manoeuvre_id="dc_s0", kind="INSERT",
                earliest_ns=0, latest_ns=3_600 * NS_PER_SECOND, duration_s=3_600.0,
                thrust_n=1_800.0,
                params={"mode": "dynamic_capture", "target_body_id": "ceres", "target_orbit_radius_m": 1_000_000.0, "arrival_mode": "ORBIT"},
            )
            dc_cand = PlanCandidate(
                plan_id="plan_dc_01", profile_name="CONTINUOUS_BURN", ship_id="dc_01",
                primary_body_id="ceres", dest_station_id=None, dest_berth_id=None,
                depart_epoch_ns=0, arrival_epoch_ns=3_600 * NS_PER_SECOND, valid_until_ns=3_600 * NS_PER_SECOND,
                total_dv_mps=200.0, estimated_propellant_kg=50.0, fuel_reserve_after_kg=50.0,
                peak_temp_k=500.0, stages=[dc_stage], trajectory_samples=[], min_fuel_reserve_kg=95.0,
            )
            mp_dc = ctrl_dc.propose_candidate(dc_cand)
            self.assertTrue(ctrl_dc.approve_plan("plan_dc_01", "acc_cap", {"candidate_hash": dc_cand.candidate_hash})["ok"])
            ctrl_dc.advance_ship_to("dc_01", 600 * NS_PER_SECOND)
            self.assertEqual(mp_dc.status, "HOLDING")
            self.assertEqual(mp_dc.progress.suspended_reason, "reserve_limit_reached")
            self.assertGreaterEqual(n_dc.engineering.main_fuel_kg, 95.0 - 1e-9)
            self.assertLessEqual(mp_dc.progress.consumed_propellant_kg, 5.0 + 1e-9)


if __name__ == "__main__":
    unittest.main()
