"""PU-33 End-to-End Automated Verification: Belt Asteroid & Orbital Ice Prospecting,
Thermal Laser Extraction, Exact Conservation, Strict RBAC, ShipOS & Live Web CDP (ADR-121).
"""
from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from flight_lab.motion import add, norm, scale, sub
from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, create_sol_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.local_assist import compute_pu_local_assist
from flight_lab.universe.mining import (
    EXTRACT_CAP_MJ_PER_KG,
    EXTRACT_HEAT_K_PER_KG,
    PROSPECT_CAP_COST_MJ,
)
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, encode_v4_frame, fit_v4_frame_budget


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    payload: dict | None = None,
) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw}
        return int(e.code), body


def _find_chrome() -> str | None:
    for cand in ("google-chrome", "chromium", "chromium-browser", "google-chrome-stable"):
        p = shutil.which(cand)
        if p:
            return p
    return None


def _place_ship_near_deposit(
    world,
    ship_id: str,
    deposit_id: str,
    *,
    offset_m: tuple[float, float, float],
    vel_offset_mps: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> None:
    now_ns = int(world.runtime.clock.sim_time_ns)
    dep_st = world.mining.get_deposit_state_bci(deposit_id, now_ns)
    assert dep_st is not None, f"missing deposit {deposit_id}"
    _dep, d_pos, d_vel = dep_st
    node = world.scheduler.nodes[ship_id]
    node.fidelity = "COAST_NUMERIC"
    node.docked_station_id = None
    node.docked_berth_id = None
    node.position_m = add(d_pos, offset_m)
    node.velocity_mps = add(d_vel, vel_offset_mps)
    node.epoch_ns = now_ns
    world.sync_ship_actors_from_nodes([ship_id])


class TestPu33BeltMiningAndProspecting(unittest.TestCase):
    def test_01_keplerian_prospecting_extraction_conservation_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu33_core_") as td:
            db = Path(td) / "ceres_pu33.db"
            world, _tokens = create_ceres_universe(db, player_ships=2)
            try:
                # 1. Deterministic Keplerian orbit propagation (O(1) on-demand, no per-tick drift)
                st0 = world.mining.get_deposit_state_bci("belt_ceres_ice_01", 0)
                st1 = world.mining.get_deposit_state_bci("belt_ceres_ice_01", 600 * NS_PER_SECOND)
                self.assertIsNotNone(st0)
                self.assertIsNotNone(st1)
                self.assertGreater(norm(sub(st1[1], st0[1])), 10_000.0)
                self.assertAlmostEqual(norm(st0[1]), 700_000.0, delta=5.0)
                self.assertAlmostEqual(norm(st1[1]), 700_000.0, delta=5.0)

                # Sol catalogue seeds extended outer-belt deposits too
                db_sol = Path(td) / "sol_pu33.db"
                w_sol, _ = create_sol_universe(db_sol)
                try:
                    self.assertIn("belt_ceres_ice_01", w_sol.mining.deposits)
                    self.assertIn("belt_vesta_ore_01", w_sol.mining.deposits)
                    self.assertIn("belt_saturn_he3_01", w_sol.mining.deposits)
                finally:
                    w_sol.store.close()

                # 2. Docked prospecting & extraction are rejected
                r_dock = world.prospect_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", principal_id="acc_captain")
                self.assertFalse(r_dock["ok"])
                self.assertEqual(r_dock["reason"], "ship_is_docked")

                # 3. Survey Fog-of-War: unsurveyed rock hides commodity & remaining mass
                _place_ship_near_deposit(world, "hesper_01", "belt_ceres_ice_01", offset_m=(8_000.0, 0.0, 0.0))
                scan_before = world.get_ship_mining("hesper_01", account_id="acc_captain")
                self.assertTrue(scan_before["ok"])
                ice_entry = next(d for d in scan_before["deposits"] if d["deposit_id"] == "belt_ceres_ice_01")
                self.assertFalse(ice_entry["surveyed"])
                self.assertEqual(ice_entry["commodity_id"], "UNKNOWN")
                self.assertIsNone(ice_entry["remaining_kg"])

                # Out-of-range prospect denied (>5 km)
                r_far = world.prospect_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", principal_id="acc_captain")
                self.assertFalse(r_far["ok"])
                self.assertEqual(r_far["reason"], "outside_prospect_range")

                # Solid-body planetoid occlusion denied (opposite side of Ceres)
                dep_obj, d_pos, _d_vel = world.mining.get_deposit_state_bci("belt_ceres_ice_01", int(world.runtime.clock.sim_time_ns))
                node = world.scheduler.nodes["hesper_01"]
                node.position_m = (-d_pos[0], -d_pos[1], -d_pos[2])
                world.sync_ship_actors_from_nodes(["hesper_01"])
                r_occ = world.prospect_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", principal_id="acc_captain")
                self.assertFalse(r_occ["ok"])
                self.assertEqual(r_occ["reason"], "deposit_occluded")

                # Extract before prospecting denied
                _place_ship_near_deposit(world, "hesper_01", "belt_ceres_ice_01", offset_m=(120.0, 0.0, 0.0))
                r_unsurv = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=40.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertFalse(r_unsurv["ok"])
                self.assertEqual(r_unsurv["reason"], "deposit_not_surveyed")

                # 4. Active LIDAR Prospect Scan: spends 0.6 MJ cap, reveals commodity, one-time +1 standing
                rec = world.runtime.registry.get("hesper_01")
                cap0 = float(rec.actor.systems.pd_capacitor_mj)
                stand0 = int(world.trade.get_account_standing("acc_captain")["ceres_combine"]["points"])
                r_prosp = world.prospect_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", principal_id="acc_captain")
                self.assertTrue(r_prosp["ok"], r_prosp)
                self.assertEqual(r_prosp["commodity_id"], "water_ice_kg")
                self.assertAlmostEqual(r_prosp["remaining_kg"], 600.0, delta=0.1)
                self.assertTrue(r_prosp["first_discovery"])
                self.assertEqual(r_prosp["standing_awarded"], 1)
                self.assertAlmostEqual(float(rec.actor.systems.pd_capacitor_mj), cap0 - PROSPECT_CAP_COST_MJ, delta=0.02)
                self.assertEqual(int(world.trade.get_account_standing("acc_captain")["ceres_combine"]["points"]), stand0 + 1)

                # Re-prospecting never farms standing!
                r_prosp2 = world.prospect_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", principal_id="acc_captain")
                self.assertTrue(r_prosp2["ok"])
                self.assertFalse(r_prosp2["first_discovery"])
                self.assertEqual(r_prosp2["standing_awarded"], 0)
                self.assertEqual(int(world.trade.get_account_standing("acc_captain")["ceres_combine"]["points"]), stand0 + 1)

                # Independent ship/account STILL sees deposit as unsurveyed (per-ship/account FoW!)
                other_sids = [s for s in world.scheduler.nodes if s != "hesper_01"]
                self.assertTrue(other_sids)
                other_sid = other_sids[0]
                other_acct = str(world.runtime.registry.get(other_sid).owner_account_id)
                if other_acct == "acc_captain":
                    # Grant acc_crew visibility to test a distinct account on another ship
                    other_acct = "acc_crew"
                scan_other = world.get_ship_mining(other_sid, account_id=other_acct)
                other_ice = next(d for d in scan_other["deposits"] if d["deposit_id"] == "belt_ceres_ice_01")
                self.assertFalse(other_ice["surveyed"])
                self.assertEqual(other_ice["commodity_id"], "UNKNOWN")

                # 5. Targeting & Local Assist orbital velocity match against Belt Deposit
                sel_r = world._on_select_target("hesper_01", "belt_ceres_ice_01", None, "acc_captain")
                self.assertTrue(sel_r["ok"])
                _place_ship_near_deposit(world, "hesper_01", "belt_ceres_ice_01", offset_m=(120.0, 0.0, 0.0), vel_offset_mps=(6.0, 0.0, 0.0))
                ast_cmd = compute_pu_local_assist(
                    mode="KILL_VELOCITY",
                    node=world.scheduler.nodes["hesper_01"],
                    catalogue=world.catalogue,
                    now_ns=int(world.runtime.clock.sim_time_ns),
                    target_id="belt_ceres_ice_01",
                    scheduler_nodes=world.scheduler.nodes,
                    registry_records=world.runtime.registry._records,
                    mining=world.mining,
                )
                self.assertIsNone(ast_cmd.abort_reason)
                self.assertIn(ast_cmd.phase, ("RCS_TRIM", "BRAKE_BURN", "FLIP_BRAKE", "SLEW", "HOLD"))

                # 6. Extraction physics guards: speed > 3 m/s, range > 250 m, cap low, thermal trip
                r_fast = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=60.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertFalse(r_fast["ok"])
                self.assertEqual(r_fast["reason"], "relative_speed_too_high")

                _place_ship_near_deposit(world, "hesper_01", "belt_ceres_ice_01", offset_m=(400.0, 0.0, 0.0), vel_offset_mps=(0.2, 0.0, 0.0))
                r_rng = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=60.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertFalse(r_rng["ok"])
                self.assertEqual(r_rng["reason"], "outside_extract_range")

                # Capacitor guard
                _place_ship_near_deposit(world, "hesper_01", "belt_ceres_ice_01", offset_m=(120.0, 0.0, 0.0), vel_offset_mps=(0.4, 0.0, 0.0))
                saved_cap = float(rec.actor.systems.pd_capacitor_mj)
                rec.actor.systems.pd_capacitor_mj = 0.2
                r_cap = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=60.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertFalse(r_cap["ok"])
                self.assertEqual(r_cap["reason"], "capacitor_low")
                rec.actor.systems.pd_capacitor_mj = saved_cap

                # Thermal trip guard
                saved_trip = bool(node.engineering.thermal_tripped)
                node.engineering.thermal_tripped = True
                r_therm = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=60.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertFalse(r_therm["ok"])
                self.assertEqual(r_therm["reason"], "thermal_tripped")
                node.engineering.thermal_tripped = saved_trip

                # 7. Valid Thermal Laser Extraction: finite cap, real heat, wet hold mass, exact ledger conservation
                cap_pre = float(rec.actor.systems.pd_capacitor_mj)
                temp_pre = float(node.engineering.temp_k)
                mass_pre = float(node.engineering.cargo_mass_kg)
                r_ext = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=60.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertTrue(r_ext["ok"], r_ext)
                self.assertAlmostEqual(r_ext["extracted_kg"], 60.0, delta=0.05)
                self.assertAlmostEqual(r_ext["remaining_kg"], 540.0, delta=0.05)
                self.assertAlmostEqual(float(rec.actor.systems.pd_capacitor_mj), cap_pre - 60.0 * EXTRACT_CAP_MJ_PER_KG, delta=0.05)
                self.assertAlmostEqual(float(node.engineering.temp_k), temp_pre + 60.0 * EXTRACT_HEAT_K_PER_KG, delta=0.2)
                self.assertAlmostEqual(float(node.engineering.cargo_mass_kg), mass_pre + 60.0, delta=0.1)
                self.assertIn(r_ext["receipt_id"], world.trade.custody_receipts)
                self.assertEqual(world.trade.custody_receipts[r_ext["receipt_id"]]["kind"], "ASTEROID_EXTRACTION")

                reconcile1 = world.trade.reconcile_ledger()
                self.assertTrue(reconcile1["ok"], reconcile1)
                self.assertEqual(reconcile1["phantom_replenishments"], 0)
                self.assertTrue(world.mining.conservation_summary(trade=world.trade)["ok"])

                # 8. Industrial heavy_tug / cargo_pod bonus (+50% max_pulse_kg = 180 kg) & finite hold clamping
                orig_hull = rec.manifest.get("hull_id")
                rec.manifest["hull_id"] = "heavy_tug"
                node.engineering.cargo_cap_kg = 240.0
                rec.actor.systems.pd_capacitor_mj = 12.0
                node.engineering.temp_k = 320.0
                node.engineering.thermal_tripped = False
                r_ind = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=180.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertTrue(r_ind["ok"], r_ind)
                self.assertTrue(r_ind["industrial_bonus"])
                self.assertAlmostEqual(r_ind["max_pulse_kg"], 180.0, delta=0.1)
                self.assertAlmostEqual(r_ind["extracted_kg"], 180.0, delta=0.1)  # 60 + 180 = 240 kg full!
                self.assertAlmostEqual(float(node.engineering.cargo_mass_kg), 240.0, delta=0.1)
                # Hold full blocks next pulse
                r_full = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=20.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertFalse(r_full["ok"])
                self.assertEqual(r_full["reason"], "cargo_hold_full")
                rec.manifest["hull_id"] = orig_hull

                # 9. Circular Economy: dock at Ceres Low Depot & sell mined water_ice_kg on spot market
                port_s = world.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
                node.fidelity = "DOCKED"
                node.docked_station_id = "ceres_low_depot"
                node.docked_berth_id = "berth_alpha"
                node.position_m = port_s.position_m
                node.velocity_mps = port_s.velocity_mps
                world.sync_ship_actors_from_nodes(["hesper_01"])

                wal_before = int(world.trade.wallets["wallet_acct_acc_captain"]["balance_minor"])
                st_ice_before = int(world.trade.inventory[("ceres_low_depot", "water_ice_kg")].quantity_minor)
                sell_r = world.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    action="sell",
                    commodity_id="water_ice_kg",
                    amount_kg=240.0,
                    immediate=True,
                    command_id="pu33-sell-mined-ice",
                )
                self.assertTrue(sell_r.get("ok"), sell_r)
                wal_after = int(world.trade.wallets["wallet_acct_acc_captain"]["balance_minor"])
                st_ice_after = int(world.trade.inventory[("ceres_low_depot", "water_ice_kg")].quantity_minor)
                self.assertGreater(wal_after, wal_before)
                self.assertEqual(st_ice_after - st_ice_before, 240_000)

                reconcile2 = world.trade.reconcile_ledger()
                self.assertTrue(reconcile2["ok"], reconcile2)
                self.assertEqual(reconcile2["phantom_replenishments"], 0)
                self.assertTrue(world.mining.conservation_summary(trade=world.trade)["ok"])

                # 10. Finite depletion guard (zero phantom regen)
                dep_obj.remaining_minor = 10_000  # 10 kg left
                dep_obj.extracted_total_minor = dep_obj.initial_minor - 10_000
                # Keep trade.mined_extracted_minor synced for this depletion edge test
                world.trade.mined_extracted_minor["water_ice_kg"] += (dep_obj.initial_minor - 10_000 - 240_000)
                _place_ship_near_deposit(world, "hesper_01", "belt_ceres_ice_01", offset_m=(100.0, 0.0, 0.0))
                rec.actor.systems.pd_capacitor_mj = 12.0
                node.engineering.temp_k = 320.0
                node.engineering.thermal_tripped = False
                r_last = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=50.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertTrue(r_last["ok"], r_last)
                self.assertAlmostEqual(r_last["extracted_kg"], 10.0, delta=0.05)
                self.assertTrue(r_last["depleted"])
                self.assertEqual(dep_obj.remaining_minor, 0)
                r_empty = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=10.0, principal_id="acc_captain", session="acc_captain:s1")
                self.assertFalse(r_empty["ok"])
                self.assertEqual(r_empty["reason"], "deposit_depleted")

                # 11. SQLite close/reopen survival
                world.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                dep2 = world2.mining.get_deposit("belt_ceres_ice_01")
                self.assertIsNotNone(dep2)
                self.assertEqual(dep2.remaining_minor, 0)
                self.assertEqual(dep2.extracted_total_minor, dep2.initial_minor)
                self.assertIn("acc_captain", dep2.surveyed_by_accounts)
                self.assertEqual(dep2.first_surveyed_by, "acc_captain")
                self.assertTrue(world2.mining.conservation_summary(trade=world2.trade)["ok"])
            finally:
                world2.store.close()

    def test_02_gateway_v2_mining_endpoints_strict_rbac_shipos_and_wire_v4_budget(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu33_gw_") as td:
                db = Path(td) / "ceres_pu33_gw.db"
                world, tokens = create_ceres_universe(db)
                inv_obs = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs = world.auth.redeem_invitation(inv_obs["invite_code"], account_id="acc_obs", display_name="Observer")
                world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")

                inv_ops = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                ops_acct = world.auth.redeem_invitation(inv_ops["invite_code"], account_id="acc_ops", display_name="Ops Officer")
                world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_ops", "OPS")

                _place_ship_near_deposit(world, "hesper_01", "belt_ceres_ice_01", offset_m=(120.0, 0.0, 0.0))
                world.runtime.start()
                world.persist(clean_shutdown=False, create_checkpoint=False)

                port = _free_port()
                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    bind_host="127.0.0.1",
                    port=port,
                    autonomy_handler=world.autonomy,
                    service_handler=world.trade,
                    comms_handler=world.comms,
                    combat_handler=world.combat,
                )
                await gw.start()
                base = f"http://127.0.0.1:{port}"
                cap_tok = tokens["accounts"]["captain"]["token"]
                obs_tok = obs["token"]
                ops_tok = ops_acct["token"]
                try:
                    # 1. Capabilities check
                    code, udoc = await asyncio.to_thread(_http_json, f"{base}/api/v2/universe", token=cap_tok)
                    self.assertEqual(code, 200)
                    caps = udoc.get("server_capabilities") or {}
                    self.assertTrue(str(caps.get("server_build", "")).startswith("pu-"))
                    self.assertTrue(caps.get("pu_belt_mining"))

                    # 2. GET /mining read-only allowed for OBSERVER, OPS, CAPTAIN
                    c_obs, m_obs = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/mining", token=obs_tok)
                    self.assertEqual(c_obs, 200, m_obs)
                    self.assertTrue(m_obs["ok"])
                    self.assertGreaterEqual(len(m_obs["deposits"]), 3)

                    # 3. POST /mining/prospect -> 403 for OBSERVER, 200 for CAPTAIN
                    c_p_obs, r_p_obs = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/mining/prospect",
                        method="POST", token=obs_tok, payload={"deposit_id": "belt_ceres_ice_01"},
                    )
                    self.assertEqual(c_p_obs, 403, r_p_obs)

                    c_p_cap, r_p_cap = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/mining/prospect",
                        method="POST", token=cap_tok, payload={"deposit_id": "belt_ceres_ice_01"},
                    )
                    self.assertEqual(c_p_cap, 200, r_p_cap)
                    self.assertEqual(r_p_cap["commodity_id"], "water_ice_kg")

                    # 4. POST /mining/extract -> 403 for OBSERVER AND 403 for OPS-only!
                    c_e_obs, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/mining/extract",
                        method="POST", token=obs_tok, payload={"deposit_id": "belt_ceres_ice_01", "amount_kg": 40.0},
                    )
                    self.assertEqual(c_e_obs, 403)

                    c_e_ops, r_e_ops = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/mining/extract",
                        method="POST", token=ops_tok, payload={"deposit_id": "belt_ceres_ice_01", "amount_kg": 40.0},
                    )
                    self.assertEqual(c_e_ops, 403, r_e_ops)
                    self.assertEqual(r_e_ops.get("seat"), "engineering")

                    # 5. Seat contention: if acc_crew claims engineering, captain's other session gets 409!
                    crew_tok = tokens["accounts"]["crew"]["token"]
                    c_clm, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/commands",
                        method="POST", token=crew_tok,
                        payload={"command_id": "clm-eng", "session": "crew_s1", "command": {"type": "claim", "seat": "engineering"}},
                    )
                    self.assertEqual(c_clm, 200)
                    c_conf, r_conf = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/mining/extract",
                        method="POST", token=cap_tok,
                        payload={"deposit_id": "belt_ceres_ice_01", "amount_kg": 40.0, "session": "cap_s1"},
                    )
                    self.assertEqual(c_conf, 409, r_conf)
                    self.assertEqual(r_conf.get("reason"), "seat_occupied_by_other")

                    # Crew owning engineering succeeds!
                    c_e_crew, r_e_crew = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/mining/extract",
                        method="POST", token=crew_tok,
                        payload={"deposit_id": "belt_ceres_ice_01", "amount_kg": 40.0, "session": "crew_s1"},
                    )
                    self.assertEqual(c_e_crew, 200, r_e_crew)
                    self.assertAlmostEqual(r_e_crew["extracted_kg"], 40.0, delta=0.1)

                    # 6. PU ShipOS parity: read-only `belt` allowed for OBSERVER, mutating `prospect`/`mine` RBAC-checked
                    c_sb, r_sb = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                        method="POST", token=obs_tok, payload={"line": "belt"},
                    )
                    self.assertEqual(c_sb, 200, r_sb)
                    self.assertTrue(any("belt_ceres_ice_01" in ln for ln in r_sb.get("lines", [])))

                    c_sp_obs, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                        method="POST", token=obs_tok, payload={"line": "prospect belt_ceres_ice_01"},
                    )
                    self.assertEqual(c_sp_obs, 403)

                    c_sm_ops, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                        method="POST", token=ops_tok, payload={"line": "mine belt_ceres_ice_01 25"},
                    )
                    self.assertEqual(c_sm_ops, 403)

                    c_sm_crew, r_sm_crew = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                        method="POST", token=crew_tok, payload={"line": "mine belt_ceres_ice_01 25", "session": "crew_s1"},
                    )
                    self.assertEqual(c_sm_crew, 200, r_sm_crew)
                    self.assertTrue(r_sm_crew["ok"])

                    # 7. Wire v=4 <= 16,384 B frame budget with nearby_deposits attached
                    bv = build_bridge_view(
                        account_id="acc_captain",
                        ship_id="hesper_01",
                        runtime=world.runtime,
                        auth=world.auth,
                        catalogue=world.catalogue,
                        scheduler=world.scheduler,
                        combat=world.combat,
                        trade=world.trade,
                        comms=world.comms,
                        mining=world.mining,
                    )
                    self.assertIsNotNone(bv)
                    self.assertIn("nearby_deposits", bv)
                    frame = fit_v4_frame_budget({"v": 4, "type": "snapshot", "ship_id": "hesper_01", "state": {"bridge_view": bv}})
                    raw_bytes = encode_v4_frame(frame)
                    self.assertLessEqual(len(raw_bytes), MAX_WIRE_V4_FRAME_BYTES)
                    self.assertTrue(world.trade.reconcile_ledger()["ok"])
                finally:
                    await gw.close()
                    world.store.close()

        asyncio.run(_run())

    def test_03_live_web_universe_cdp_mining_desktop_and_mobile(self) -> None:
        chrome = _find_chrome()
        if not chrome:
            self.skipTest("Headless Chrome/Chromium binary not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu33_cdp_") as td:
                db = Path(td) / "ceres_pu33_cdp.db"
                world, tokens = create_ceres_universe(db)
                _place_ship_near_deposit(world, "hesper_01", "belt_ceres_ice_01", offset_m=(120.0, 0.0, 0.0))
                world.runtime.start()
                world.persist(clean_shutdown=False, create_checkpoint=False)

                port = _free_port()
                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    bind_host="127.0.0.1",
                    port=port,
                    autonomy_handler=world.autonomy,
                    service_handler=world.trade,
                    comms_handler=world.comms,
                    combat_handler=world.combat,
                )
                await gw.start()
                cdp_port = _free_port()
                user_dir = Path(td) / "chrome_profile"
                proc = subprocess.Popen(
                    [
                        chrome,
                        "--headless=new",
                        "--disable-gpu",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        f"--remote-debugging-port={cdp_port}",
                        f"--user-data-dir={user_dir}",
                        "about:blank",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                try:
                    ws_url = ""
                    for _ in range(40):
                        try:
                            with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/list", timeout=1.0) as r:
                                tabs = json.loads(r.read().decode("utf-8"))
                            for t in tabs:
                                if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                                    ws_url = str(t["webSocketDebuggerUrl"])
                                    break
                            if ws_url:
                                break
                        except Exception:
                            pass
                        await asyncio.sleep(0.15)
                    self.assertTrue(ws_url, "Chrome CDP tab did not open")

                    import websockets

                    cap_tok = tokens["accounts"]["captain"]["token"]
                    url = f"http://127.0.0.1:{port}/universe?token={cap_tok}"
                    errors: list[str] = []
                    msg_id = 0

                    async with websockets.connect(ws_url, max_size=8_000_000) as ws:
                        async def cdp(method: str, params: dict | None = None) -> dict:
                            nonlocal msg_id
                            msg_id += 1
                            cid = msg_id
                            await ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
                            while True:
                                raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
                                msg = json.loads(raw)
                                if msg.get("method") == "Runtime.exceptionThrown":
                                    errors.append(f"exception:{msg.get('params')}")
                                elif msg.get("method") == "Log.entryAdded":
                                    ent = (msg.get("params") or {}).get("entry") or {}
                                    if ent.get("level") == "error":
                                        errors.append(f"console_error:{ent.get('text')}")
                                if msg.get("id") == cid:
                                    return msg.get("result") or {}

                        await cdp("Page.enable")
                        await cdp("Runtime.enable")
                        await cdp("Log.enable")
                        await cdp("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 960, "deviceScaleFactor": 1, "mobile": False})
                        await cdp("Page.navigate", {"url": url})

                        # Wait for mining details to populate
                        for _ in range(50):
                            res = await cdp("Runtime.evaluate", {
                                "expression": "document.getElementById('puMiningDepositsList')?.textContent || ''",
                                "returnByValue": True,
                            })
                            txt = str((res.get("result") or {}).get("value") or "")
                            if "belt_ceres_ice_01" in txt:
                                break
                            await asyncio.sleep(0.15)

                        # Open #puMiningDetails, prospect, then extract 60 kg via semantic form submit
                        await cdp("Runtime.evaluate", {
                            "expression": """
                            (() => {
                              const d = document.getElementById('puMiningDetails');
                              if (d) d.open = true;
                              const sel = document.getElementById('puMiningTargetSelect');
                              if (sel) sel.value = 'belt_ceres_ice_01';
                              document.getElementById('puProspectBtn')?.click();
                            })()
                            """,
                            "returnByValue": True,
                        })
                        for _ in range(30):
                            res = await cdp("Runtime.evaluate", {
                                "expression": "document.getElementById('puMiningDepositsList')?.textContent || ''",
                                "returnByValue": True,
                            })
                            if "water_ice_kg" in str((res.get("result") or {}).get("value") or ""):
                                break
                            await asyncio.sleep(0.15)

                        dep = world.mining.get_deposit("belt_ceres_ice_01")
                        self.assertTrue(dep.is_surveyed("acc_captain", "hesper_01"))

                        await cdp("Runtime.evaluate", {
                            "expression": """
                            (() => {
                              const inp = document.getElementById('puMiningAmountInput');
                              if (inp) inp.value = '60';
                              document.getElementById('puExtractBtn')?.click();
                            })()
                            """,
                            "returnByValue": True,
                        })
                        for _ in range(30):
                            if dep.extracted_total_minor >= 60_000:
                                break
                            await asyncio.sleep(0.15)

                        self.assertEqual(dep.extracted_total_minor, 60_000)
                        self.assertTrue(world.trade.reconcile_ledger()["ok"])

                        # Desktop overflow check (<= 2 px)
                        ov_desk = await cdp("Runtime.evaluate", {
                            "expression": "({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})",
                            "returnByValue": True,
                        })
                        dv = (ov_desk.get("result") or {}).get("value") or {}
                        self.assertLessEqual(int(dv.get("sw", 0)), int(dv.get("cw", 0)) + 2, dv)

                        # Mobile 390x844 overflow check (<= 2 px) with #puMiningDetails open
                        await cdp("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})
                        await asyncio.sleep(0.2)
                        ov_mob = await cdp("Runtime.evaluate", {
                            "expression": "({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})",
                            "returnByValue": True,
                        })
                        mv = (ov_mob.get("result") or {}).get("value") or {}
                        self.assertLessEqual(int(mv.get("sw", 0)), int(mv.get("cw", 0)) + 2, mv)
                        self.assertEqual(errors, [], f"Browser errors: {errors}")
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except Exception:
                        proc.kill()
                    await gw.close()
                    world.store.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
