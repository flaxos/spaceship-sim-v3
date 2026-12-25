"""PU-09 Interplanetary Careers End-to-End Verification Suite.

Proves Gate G4 cross-body/interplanetary transfers across propulsion families,
Hill-sphere [0.92, 1.08] hysteresis reparenting, multi-rev Izzo Lambert & synodic
window scans, arrival modes (DOCK / RENDEZVOUS / ORBIT / FLYBY), electric_ion spiral
escape/steer/capture, infeasible refusals (A17-A19, A27, A32), P05 solver budget,
mid-flight reparent crash recovery parity, in-world physical-c comms relay,
Chromium Web UI Sol map + comms E2E, and live Godot UI integration.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.motion import add, norm, scale, sub
from flight_lab.universe import (
    NS_PER_SECOND,
    SOL_ICRF,
    BodySpec,
    HybridShipNode,
    OrbitalElements,
    PersistentApiGateway,
    PortSpec,
    ShipEngineeringState,
    StationSpec,
    AU_M,
    build_sol_system_catalogue,
    compute_hill_radius_m,
    create_sol_universe,
    effective_navigation_radius_m,
    get_propulsion_profile,
    light_delay_seconds,
    navigation_primary_body,
    open_ceres_universe,
    plan_station_transfer,
    solve_lambert_multi_rev,
)
from flight_lab.universe.astrodynamics import orbital_elements
from flight_lab.universe.ephemeris import StateVector
from flight_lab.universe.propulsion import C_MPS, NON_RELATIVISTIC_SPEED_LIMIT_MPS


ROOT = Path(__file__).resolve().parents[1]


def _http_json(url: str, *, method: str = "GET", token: str | None = None, body: dict | None = None) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=5.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        raw = err.read().decode("utf-8") if err.fp else "{}"
        return int(err.code), json.loads(raw or "{}")


def _spawn_test_ship(
    world,
    *,
    ship_id: str,
    origin_station_id: str,
    origin_berth_id: str,
    profile_id: str,
    fuel_kg: float,
    owner_account_id: str = "acc_captain",
    reactor_power_w: float = 500_000.0,
    radiator_area_m2: float = 40.0,
    o2_consumption_kg_s: float = 3e-5,
) -> HybridShipNode:
    cat = world.catalogue
    st = cat.stations[origin_station_id]
    ps = cat.port_state_bci(origin_station_id, origin_berth_id, world.runtime.clock.sim_time_ns)
    world.runtime.spawn_ship(
        ship_id,
        "lab_courier",
        owner_account_id=owner_account_id,
        position_m=list(ps.position_m),
        velocity_mps=list(ps.velocity_mps),
        frame_id=f"BCI:{st.parent_body_id}",
        drive_profile=profile_id,
    )
    node = HybridShipNode(
        ship_id=ship_id,
        primary_body_id=st.parent_body_id,
        epoch_ns=int(world.runtime.clock.sim_time_ns),
        position_m=ps.position_m,
        velocity_mps=ps.velocity_mps,
        fidelity="DOCKED",
        docked_station_id=origin_station_id,
        docked_berth_id=origin_berth_id,
        profile=get_propulsion_profile(profile_id),
        engineering=ShipEngineeringState(
            dry_mass_kg=3_800.0,
            main_fuel_kg=fuel_kg,
            main_fuel_cap_kg=max(fuel_kg, 1_200.0),
            rcs_fuel_kg=250.0,
            rcs_fuel_cap_kg=300.0,
            reactor_power_w=reactor_power_w,
            radiator_area_m2=radiator_area_m2,
            o2_consumption_kg_s=o2_consumption_kg_s,
        ),
    )
    world.scheduler.add_node(node)
    return node


class PU09InterplanetaryCareersTests(unittest.TestCase):
    def test_hill_hysteresis_lambert_windows_modes_refusals_and_solver_budget(self) -> None:
        cat = build_sol_system_catalogue()

        # 1. Hill-sphere hysteresis [0.92, 1.08] around Mars <-> Sol
        mars_r_eff = effective_navigation_radius_m(cat, "mars")
        mars_sol = cat.body_state_sol("mars", 0).position_m
        self.assertGreater(mars_r_eff, compute_hill_radius_m(cat, "mars") * 0.5)
        r_090 = add(mars_sol, (0.90 * mars_r_eff, 0.0, 0.0))
        r_100 = add(mars_sol, (1.00 * mars_r_eff, 0.0, 0.0))
        r_110 = add(mars_sol, (1.10 * mars_r_eff, 0.0, 0.0))
        self.assertEqual(navigation_primary_body(cat, r_090, 0, current_body_id="sol"), "mars")
        self.assertEqual(navigation_primary_body(cat, r_100, 0, current_body_id="sol"), "sol")
        self.assertEqual(navigation_primary_body(cat, r_100, 0, current_body_id="mars"), "mars")
        self.assertEqual(navigation_primary_body(cat, r_110, 0, current_body_id="mars"), "sol")

        # 2. Multi-rev Izzo Lambert returns both SHORT & LONG branches for N>=1
        mu_sol = cat.bodies["sol"].gm_m3_s2
        r1 = (1.0 * AU_M, 0.0, 0.0)
        r2 = (-1.1 * AU_M, 1.05 * AU_M, 0.03 * AU_M)
        branches = solve_lambert_multi_rev(r1, r2, 1100.0 * 86_400.0, mu_sol, prograde=True, max_revs=2)
        n_revs_found = {b.n_rev for b in branches if b.ok}
        branch_kinds = {b.branch for b in branches if b.ok and b.n_rev >= 1}
        self.assertIn(0, n_revs_found)
        self.assertTrue(any(r >= 1 for r in n_revs_found))
        self.assertEqual(branch_kinds, {"SHORT", "LONG"})

        # 3. Planner arrival modes, alternate stops, window scan & P05 < 5s budget across Gate G4 legs
        ps_e = cat.port_state_bci("earth_leo_gateway", "passenger_ring_a", 0)
        torch_e = HybridShipNode(
            ship_id="torch_probe",
            primary_body_id="earth",
            epoch_ns=0,
            position_m=ps_e.position_m,
            velocity_mps=ps_e.velocity_mps,
            fidelity="DOCKED",
            docked_station_id="earth_leo_gateway",
            docked_berth_id="passenger_ring_a",
            profile=get_propulsion_profile("fusion_torch"),
            engineering=ShipEngineeringState(
                main_fuel_kg=22_000.0,
                main_fuel_cap_kg=22_000.0,
                radiator_area_m2=2_500.0,
                reactor_power_w=60_000_000.0,
            ),
        )
        for arr_mode in ("DOCK", "RENDEZVOUS", "ORBIT", "FLYBY"):
            t0 = time.perf_counter()
            plan = plan_station_transfer(
                cat, torch_e, "mars_ares_hub", "ares_prime",
                arrival_mode=arr_mode, depart_window_s=60.0 * 86_400.0, max_revs=1,
            )
            dt = time.perf_counter() - t0
            self.assertTrue(plan["ok"], f"{arr_mode} failed: {plan}")
            self.assertLess(dt, 5.0, f"P05 violated for {arr_mode}: {dt:.3f}s")
            self.assertEqual(plan["transfer_kind"], "INTERPLANETARY")
            self.assertEqual(plan["trajectory_frame"], SOL_ICRF)
            self.assertEqual(plan["arrival_mode"], arr_mode)
            self.assertGreater(plan["light_delay_s"], 60.0)
            alt_ids = {a["station_id"] for a in plan.get("alternate_stations", [])}
            self.assertIn("mars_sync_yard", alt_ids)
            kinds = [st.kind for st in plan["candidates"][0].stages]
            if arr_mode == "DOCK":
                self.assertEqual(kinds[-1], "DOCK")
            elif arr_mode == "RENDEZVOUS":
                self.assertEqual(kinds[-1], "RENDEZVOUS")
            elif arr_mode == "ORBIT":
                self.assertIn("INSERT", kinds)
                self.assertNotIn("DOCK", kinds)
            elif arr_mode == "FLYBY":
                self.assertNotIn("DOCK", kinds)
                self.assertNotIn("INSERT", kinds)

        # 4. Infeasible & out-of-model refusals (A17-A19, A27, A32)
        bad_mode = plan_station_transfer(cat, torch_e, "mars_ares_hub", "ares_prime", arrival_mode="CRASH")
        self.assertEqual(bad_mode["reason"], "INVALID_ARRIVAL_MODE")

        bad_target = plan_station_transfer(cat, torch_e, "nonexistent_outpost_xyz", "berth_1")
        self.assertEqual(bad_target["reason"], "TARGET_UNCERTAIN")

        dock_body = plan_station_transfer(cat, torch_e, None, None, dest_body_id="mars", arrival_mode="DOCK")
        self.assertEqual(dock_body["reason"], "NO_FEASIBLE_ROUTE")

        no_route = plan_station_transfer(
            cat, torch_e, "mars_ares_hub", "ares_prime", max_tof_s=100.0,
        )
        self.assertEqual(no_route["reason"], "NO_FEASIBLE_ROUTE")

        rel_speed = plan_station_transfer(
            cat, torch_e, "pluto_outer_archive", "archive_quay", max_tof_s=13.0 * 86_400.0,
        )
        self.assertEqual(rel_speed["reason"], "OUTSIDE_MODEL")

        low_dv = HybridShipNode(
            ship_id="low_dv",
            primary_body_id="ceres",
            epoch_ns=0,
            position_m=cat.port_state_bci("ceres_low_depot", "berth_alpha", 0).position_m,
            velocity_mps=cat.port_state_bci("ceres_low_depot", "berth_alpha", 0).velocity_mps,
            fidelity="DOCKED",
            docked_station_id="ceres_low_depot",
            docked_berth_id="berth_alpha",
            profile=get_propulsion_profile("ceres_courier_ntr"),
        )
        no_fuel = plan_station_transfer(cat, low_dv, "mars_ares_hub", "ares_prime")
        self.assertEqual(no_fuel["reason"], "INSUFFICIENT_RESOURCES")

    def test_gate_g4_cross_body_and_interplanetary_missions_and_electric_ion(self) -> None:
        missions = [
            ("m1_earth_luna_ntr", "earth_leo_gateway", "passenger_ring_a", "luna_shackleton_orbital", "lunex_berth_1", "nuclear_thermal", "DOCK", "BALANCED", 12_000.0, 800_000.0, 120.0, 3e-5, 21_600.0),
            ("m2_eur_gan_chem", "europa_volatiles_rig", "cryo_berth_1", "ganymede_central_station", "ganymede_gate", "chemical_high_thrust", "RENDEZVOUS", "BALANCED", 48_000.0, 500_000.0, 60.0, 3e-5, 21_600.0),
            ("m3_earth_mars_torch", "earth_leo_gateway", "passenger_ring_a", "mars_ares_hub", "ares_prime", "fusion_torch", "DOCK", "BALANCED", 20_000.0, 60_000_000.0, 2_500.0, 3e-5, 43_200.0),
            ("m4_ceres_pallas_torch", "ceres_low_depot", "berth_alpha", "pallas_refinery", "ore_slip_01", "fusion_torch", "DOCK", "BALANCED", 15_000.0, 60_000_000.0, 2_500.0, 3e-5, 43_200.0),
            ("m5_titan_triton_torch", "titan_high_refinery", "polymer_collar", "triton_frontier_base", "nitrogen_wharf", "fusion_torch", "ORBIT", "FAST", 18_000.0, 60_000_000.0, 2_500.0, 0.0, 43_200.0),
            ("m6_triton_pluto_torch", "triton_frontier_base", "nitrogen_wharf", "pluto_outer_archive", "archive_quay", "fusion_torch", "FLYBY", "BALANCED", 15_000.0, 60_000_000.0, 2_500.0, 0.0, 43_200.0),
            ("m7_earth_mars_ion", "earth_leo_gateway", "passenger_ring_a", "mars_ares_hub", "ares_prime", "electric_ion", "ORBIT", "BALANCED", 9_000.0, 500_000.0, 40.0, 0.0, 43_200.0),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (name, o_st, o_berth, d_st, d_berth, prof_id, arr_mode, cand_prof, fuel_kg, p_w, rad_m2, o2_r, step_s) in enumerate(missions):
                db_path = Path(tmp) / f"{idx}_{name}.sqlite"
                world, _ = create_sol_universe(db_path, universe_id=f"g4_{idx}")
                try:
                    sid = f"ship_{name}"
                    node = _spawn_test_ship(
                        world, ship_id=sid, origin_station_id=o_st, origin_berth_id=o_berth,
                        profile_id=prof_id, fuel_kg=fuel_kg, reactor_power_w=p_w,
                        radiator_area_m2=rad_m2, o2_consumption_kg_s=o2_r,
                    )
                    t_plan0 = time.perf_counter()
                    res = world.autonomy.request_transfer_plans(
                        ship_id=sid, principal_id="acc_captain",
                        request={"dest_station_id": d_st, "dest_berth_id": d_berth, "arrival_mode": arr_mode},
                    )
                    self.assertLess(time.perf_counter() - t_plan0, 5.0, f"{name} exceeded P05 5s solve budget")
                    self.assertTrue(res.get("ok"), f"{name} planning failed: {res}")
                    cand = next((c for c in res["candidates"] if c.get("profile_name") == cand_prof), res["candidates"][0])
                    app = world.autonomy.approve_plan(cand["plan_id"], "acc_captain", {
                        "candidate_hash": cand["candidate_hash"],
                        "max_propellant_kg": fuel_kg,
                        "min_fuel_reserve_kg": 25.0,
                    })
                    self.assertTrue(app.get("ok"), f"{name} approve failed: {app}")
                    mp = world.autonomy.plans[cand["plan_id"]]
                    tof_est = sum(float(getattr(sg, "duration_s", 0.0) or 0.0) for sg in mp.candidate.stages)
                    tof_budget_s = max(tof_est * 3.0 + 30.0 * 86_400.0, 60.0 * 86_400.0)
                    sim_elapsed = 0.0
                    reparents: list[str] = []
                    prev_body = node.primary_body_id
                    while mp.status not in ("COMPLETED", "ABORTED", "HOLDING") and sim_elapsed < tof_budget_s:
                        world.advance_by_seconds(step_s)
                        sim_elapsed += step_s
                        mp = world.autonomy.plans[cand["plan_id"]]
                        if node.primary_body_id != prev_body:
                            reparents.append(f"{prev_body}->{node.primary_body_id}")
                            prev_body = node.primary_body_id

                    dst_body = world.catalogue.stations[d_st].parent_body_id
                    self.assertEqual(mp.status, "COMPLETED", f"{name} finished {mp.status} ({mp.progress.suspended_reason})")
                    self.assertEqual(node.primary_body_id, dst_body, f"{name} wrong final body: {node.primary_body_id}")
                    self.assertTrue(reparents, f"{name} recorded no Hill-sphere reparenting")
                    self.assertGreater(node.engineering.main_fuel_kg, 25.0)
                    self.assertLess(node.engineering.temp_k, node.engineering.t_trip_k)

                    if arr_mode == "DOCK":
                        self.assertEqual(node.fidelity, "DOCKED")
                        self.assertEqual(node.docked_station_id, d_st)
                        self.assertEqual(node.docked_berth_id, d_berth)
                    elif arr_mode == "RENDEZVOUS":
                        dp = world.catalogue.port_state_bci(d_st, d_berth, node.epoch_ns)
                        self.assertLess(norm(sub(node.position_m, dp.position_m)), 150_000.0)
                        self.assertLess(norm(sub(node.velocity_mps, dp.velocity_mps)), 60.0)
                    elif arr_mode == "ORBIT":
                        oe = orbital_elements(node.position_m, node.velocity_mps, world.catalogue.bodies[dst_body].gm_m3_s2)
                        self.assertIn(oe.regime, ("CIRCULAR", "ELLIPTIC"))
                        self.assertLess(oe.specific_energy_j_kg, 0.0)
                        self.assertGreater(oe.periapsis_m, world.catalogue.bodies[dst_body].radius_m * 1.05)
                    elif arr_mode == "FLYBY":
                        evs = [e for e in world.autonomy.events if e.get("ship_id") == sid and e.get("kind") == "flyby_verified"]
                        self.assertTrue(evs, f"{name} missing flyby_verified event in autonomy.events")
                        self.assertEqual(evs[-1]["payload"]["body_id"], dst_body)
                finally:
                    world.close(clean_shutdown=True)

    def test_midflight_reparent_crash_recovery_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_base = Path(tmp) / "base.sqlite"
            db_crash = Path(tmp) / "crash.sqlite"

            def _setup(path: Path, uid: str):
                w, _ = create_sol_universe(path, universe_id=uid)
                _spawn_test_ship(
                    w, ship_id="torch_rec", origin_station_id="earth_leo_gateway", origin_berth_id="passenger_ring_a",
                    profile_id="fusion_torch", fuel_kg=20_000.0, reactor_power_w=60_000_000.0, radiator_area_m2=2_500.0,
                )
                res = w.autonomy.request_transfer_plans(
                    ship_id="torch_rec", principal_id="acc_captain",
                    request={"dest_station_id": "mars_ares_hub", "dest_berth_id": "ares_prime", "arrival_mode": "DOCK"},
                )
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {
                    "candidate_hash": bal["candidate_hash"],
                    "max_propellant_kg": 20_000.0,
                    "min_fuel_reserve_kg": 25.0,
                })
                return w, bal["plan_id"]

            w_base, pid_base = _setup(db_base, "u_rec")
            w_crash, pid_crash = _setup(db_crash, "u_rec")
            try:
                # Advance both into SOL_ICRF mid-flight cruise (past Earth Hill sphere reparenting!)
                while w_base.scheduler.nodes["torch_rec"].primary_body_id != "sol":
                    w_base.advance_by_seconds(21_600.0)
                    w_crash.advance_by_seconds(21_600.0)
                w_base.advance_by_seconds(43_200.0)
                w_crash.advance_by_seconds(43_200.0)

                # Crash w_crash without clean_shutdown, reopen with recovery check, and commit FREEZE recovery
                w_crash.persist(clean_shutdown=False, create_checkpoint=False)
                w_crash.store.close()
                w_reopen = open_ceres_universe(db_crash, universe_id="u_rec", require_recovery_if_unclean=True)
                self.assertEqual(w_reopen.runtime.lifecycle, "RECOVERY_REQUIRED")
                prev = w_reopen.recovery.preview(mode="FREEZE", admin_principal_id="acc_admin")
                self.assertTrue(prev["ok"], prev)
                comm = w_reopen.recovery.commit(prev["preview_hash"], admin_principal_id="acc_admin")
                self.assertTrue(comm["ok"], comm)
                w_reopen.runtime = comm["runtime"]
                w_reopen.auth.runtime = comm["runtime"]

                # Continue both to DOCKED @ Mars Ares Hub and check close orbital/fuel parity
                for _ in range(500):
                    mb = w_base.autonomy.plans[pid_base]
                    mr = w_reopen.autonomy.plans[pid_crash]
                    if mb.status == "COMPLETED" and mr.status == "COMPLETED":
                        break
                    if mb.status != "COMPLETED":
                        w_base.advance_by_seconds(43_200.0)
                    if mr.status != "COMPLETED":
                        w_reopen.advance_by_seconds(43_200.0)

                nb = w_base.scheduler.nodes["torch_rec"]
                nr = w_reopen.scheduler.nodes["torch_rec"]
                self.assertEqual(w_base.autonomy.plans[pid_base].status, "COMPLETED")
                self.assertEqual(w_reopen.autonomy.plans[pid_crash].status, "COMPLETED")
                self.assertEqual(nr.docked_station_id, "mars_ares_hub")
                self.assertAlmostEqual(nb.engineering.main_fuel_kg, nr.engineering.main_fuel_kg, delta=25.0)
                w_reopen.close(clean_shutdown=True)
            finally:
                w_base.close(clean_shutdown=True)

    def test_comms_light_delay_fow_isolation_persistence_and_immediate_crew_helm(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / "comms.sqlite"
                hidden_st = StationSpec(
                    station_id="hidden_relay",
                    name="Black Site",
                    parent_body_id="mars",
                    elements=OrbitalElements(a_m=10_000_000.0, e=0.0, i_rad=0.0, raan_rad=0.0, argp_rad=0.0, m0_rad=0.0, epoch_ns=0),
                    ports=(PortSpec(berth_id="pad_1", offset_m=(20.0, 0.0, 0.0)),),
                    public_visible=False,
                )
                world, tokens = create_sol_universe(db, extra_stations=[hidden_st])
                # Invite an observer account (no command/comms POST right) and spawn an unrelated second ship for FoW test
                inv_obs = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs = world.auth.redeem_invitation(inv_obs["invite_code"], account_id="acc_obs", display_name="Observer")
                world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")
                _spawn_test_ship(
                    world, ship_id="secret_ship", origin_station_id="mars_ares_hub", origin_berth_id="ares_prime",
                    profile_id="fusion_torch", fuel_kg=10_000.0, owner_account_id="acc_admin",
                )
                world.runtime.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                crew_tok = tokens["accounts"]["crew"]["token"]
                obs_tok = obs["token"]

                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    recovery_mgr=world.recovery, planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy, service_handler=world.services, comms_handler=world.comms,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    # Exact physical light-time Ceres -> Mars at t=0
                    expected_d, expected_lt = world.comms.light_delay_between("hesper_01", "mars_ares_hub", 0)
                    self.assertAlmostEqual(expected_lt, expected_d / C_MPS, places=6)
                    self.assertGreater(expected_lt, 100.0)

                    # Observer read-only -> 200 GET, 403 POST
                    st_og, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/comms?target_id=mars_ares_hub", token=obs_tok)
                    self.assertEqual(st_og, 200)
                    st_op, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/comms",
                        method="POST", token=obs_tok, body={"target_id": "mars_ares_hub", "body": "NOPE"},
                    )
                    self.assertEqual(st_op, 403)

                    # Strict FoW: hidden station & non-granted ship both return 404 on GET and POST
                    for hidden_tgt in ("hidden_relay", "secret_ship"):
                        sg, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/comms?target_id={hidden_tgt}", token=cap_tok)
                        self.assertEqual(sg, 404)
                        sp, _ = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/comms",
                            method="POST", token=cap_tok, body={"target_id": hidden_tgt, "body": "PING"},
                        )
                        self.assertEqual(sp, 404)

                    # Captain dispatches hail -> QUEUED_IN_TRANSIT strictly for 1-way light delay; crew standing order stays immediate!
                    st_send, send_res = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/comms",
                        method="POST", token=cap_tok, body={"target_id": "mars_ares_hub", "body": "CERES REQUESTING LANE"},
                    )
                    self.assertEqual(st_send, 200)
                    msg = send_res["message"]
                    self.assertEqual(msg["status"], "QUEUED_IN_TRANSIT")
                    self.assertAlmostEqual(msg["one_way_delay_s"], expected_lt, places=3)

                    # Crew immediate local command (standing orders) takes effect at dt=0 (NOT light-delayed!)
                    st_so, so_res = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/standing-orders",
                        method="PUT", token=crew_tok, body={"min_fuel_reserve_kg": 45.0},
                    )
                    self.assertEqual(st_so, 200)
                    self.assertEqual(so_res["standing_orders"]["min_fuel_reserve_kg"], 45.0)

                    # Advance halfway through light delay -> still QUEUED_IN_TRANSIT across close + reopen persistence!
                    world.advance_by_seconds(expected_lt * 0.5)
                    world.persist(clean_shutdown=True, create_checkpoint=True)
                finally:
                    await gw.close()
                    world.store.close()

                world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
                try:
                    mid_list = world2.comms.list_ship_comms("hesper_01", target_id="mars_ares_hub")
                    self.assertEqual(mid_list["in_transit_count"], 1)
                    self.assertEqual(mid_list["delivered_count"], 0)

                    # Advance past 1-way + return light delay -> hail delivered & station auto-reply delivered!
                    world2.runtime.start()
                    world2.advance_by_seconds(expected_lt * 1.65 + 5.0)
                    done_list = world2.comms.list_ship_comms("hesper_01", target_id="mars_ares_hub")
                    self.assertGreaterEqual(done_list["delivered_count"], 2)
                    self.assertTrue(any(m["kind"] == "REPLY" and m["status"] == "DELIVERED" for m in done_list["messages"]))
                finally:
                    world2.close(clean_shutdown=True)

        asyncio.run(_scenario())

    def test_web_sol_ui_and_live_godot_pu09_e2e(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        godot_bin = shutil.which("godot") or "/home/flax/bin/godot"
        if not chrome_bin and not Path(godot_bin).exists():
            self.skipTest("Neither chrome nor godot binary available")

        from tools.tactical_browser_smoke import chrome as cdp_chrome

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_p = Path(tmp)
                world, tokens = create_sol_universe(tmp_p / "pu09_ui.sqlite")
                _spawn_test_ship(
                    world, ship_id="torch_01", origin_station_id="earth_leo_gateway", origin_berth_id="passenger_ring_a",
                    profile_id="fusion_torch", fuel_kg=20_000.0, reactor_power_w=60_000_000.0, radiator_area_m2=2_500.0,
                )
                world.runtime.start()
                world.advance_by_seconds(60.0)
                cap_tok = tokens["accounts"]["captain"]["token"]
                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    recovery_mgr=world.recovery, planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy, service_handler=world.services, comms_handler=world.comms,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    if chrome_bin:
                        async with cdp_chrome(chrome_bin, tmp_p, "pu09-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{base}/universe#token={cap_tok}&ship=torch_01&ui=advanced")
                            await browser.wait(
                                "document.querySelector('#puDestSelect option[value=\"mars_ares_hub\"]') !== null",
                                "Sol mars_ares_hub option loaded",
                            )
                            await browser.evaluate("""(() => {
                                const d = document.querySelector('#puDestSelect');
                                d.value = 'mars_ares_hub';
                                d.dispatchEvent(new Event('change', {bubbles: true}));
                                const m = document.querySelector('#puArrivalModeSelect');
                                m.value = 'ORBIT';
                                m.dispatchEvent(new Event('change', {bubbles: true}));
                                const s = document.querySelector('#puMapScaleSelect');
                                s.value = 'SOL';
                                s.dispatchEvent(new Event('change', {bubbles: true}));
                            })()""")
                            await browser.text("#puCrossBodyNotice", "INTERPLANETARY")
                            await browser.button("COMPUTE TRANSFER PLANS")
                            await browser.text("#puCandMeta", "Sol Inertial")
                            await browser.text("#puCandMeta", "Syrtis Orbit Yard")
                            await browser.evaluate("""(() => {
                                document.querySelector('#puCommsInput').value = 'CHROMIUM SOL HAIL';
                            })()""")
                            await browser.button("HAIL TARGET")
                            await browser.text("#puCommsReadout", "Transit")

                            shot_path = Path(os.environ["PU09_SCREENSHOT_OUT"]) if os.environ.get("PU09_SCREENSHOT_OUT") else (tmp_p / "pu09_sol_route.png")
                            shot_path.parent.mkdir(parents=True, exist_ok=True)
                            await browser.screenshot(shot_path)
                            self.assertGreater(shot_path.stat().st_size, 15_000)

                    if Path(godot_bin).exists():
                        g_env = dict(os.environ)
                        g_env["PU_TEST_URL"] = base
                        g_env["PU_TEST_TOKEN"] = cap_tok
                        g_env["PU_TEST_SHIP"] = "torch_01"
                        g_env["PU_TEST_DEST"] = "mars_ares_hub"
                        g_res = await asyncio.to_thread(
                            subprocess.run,
                            [godot_bin, "--headless", "--path", "cockpit", "--script", "res://tests/test_pu09_interplanetary_ui.gd"],
                            cwd=ROOT, env=g_env, capture_output=True, text=True, timeout=40,
                        )
                        self.assertEqual(g_res.returncode, 0, f"Godot PU-09 failed:\n{g_res.stdout}\n{g_res.stderr}")
                        self.assertIn("0 failed", g_res.stdout)
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
