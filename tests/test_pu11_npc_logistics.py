"""PU-11 End-to-End Verification: NPC Logistics, Sol 30/90-day Economies, Refuelling Chains, Revalidation & FoW."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe import (  # noqa: E402
    DEFAULT_SOL_NPC_COUNT,
    MAX_WIRE_V4_FRAME_BYTES,
    NS_PER_SECOND,
    PhysicalTradeEngine,
    PersistentApiGateway,
    SOL_REQUIRED_REGIONS,
    UniverseStore,
    create_ceres_universe,
    create_sol_universe,
    open_ceres_universe,
)
from flight_lab.universe.clock import default_utc_iso  # noqa: E402
from flight_lab.universe.migrations import (  # noqa: E402
    MIGRATION_1_SQL,
    MIGRATION_2_SQL,
    MIGRATION_3_SQL,
    SCHEMA_VERSION_LATEST,
    apply_migrations,
    configure_connection,
    migration_checksum,
)
from flight_lab.universe.npc_logistics import MAX_NPC_POPULATION  # noqa: E402


def _http_json(url: str, *, token: str | None = None, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=8.0) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except HTTPError as err:
        raw = err.read().decode("utf-8")
        return err.code, json.loads(raw) if raw else {}


class PU11NpcLogisticsTests(unittest.TestCase):
    def test_g5_a24_30_day_and_90_day_sol_economy_reconciliation_and_refuel_chains(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "pu11_sol_90d.sqlite"
            world, tokens = create_sol_universe(db, npc_count=DEFAULT_SOL_NPC_COUNT)
            try:
                world.runtime.start()
                self.assertEqual(len(world.logistics.npc_ships), DEFAULT_SOL_NPC_COUNT)
                self.assertGreaterEqual(len(world.catalogue.stations), 30)
                self.assertFalse(world.runtime.registry.get("hesper_01").actor.systems.unlimited_rcs)
                for sid in list(world.logistics.npc_ships.keys())[:10]:
                    ent = world.runtime.registry.get(sid)
                    self.assertIsNotNone(ent)
                    self.assertFalse(ent.actor.systems.unlimited_rcs)

                summary0 = world.logistics.public_summary()
                self.assertEqual(len(summary0["drive_mix"]), 4)
                self.assertEqual({r["region_id"] for r in summary0["regions"]}, set(SOL_REQUIRED_REGIONS))
                self.assertTrue(summary0["refuelling_chains_ok"], summary0)

                # Advance 30 days in 24h logical steps
                for _ in range(30):
                    world.advance_by_seconds(86_400.0)
                s30 = world.logistics.public_summary()
                rec30 = world.trade.reconcile_ledger()
                self.assertTrue(rec30["ok"], rec30)
                self.assertEqual(s30["phantom_replenishments"], 0)
                self.assertGreaterEqual(s30["contracts_completed"], 25)
                self.assertGreaterEqual(s30["recipes_completed"], 500)
                self.assertGreater(s30["total_wait_s"], 0.0)
                # Ensure all 9 regions stayed active with refuel chain intact and non-zero region vessels
                for reg_row in s30["regions"]:
                    self.assertTrue(reg_row["refuel_chain_ok"], reg_row)
                    self.assertGreaterEqual(reg_row["active_vessels"], 1, reg_row)
                    self.assertGreaterEqual(reg_row["npc_dispatches"], 1, reg_row)
                # Verify player's starter berth_alpha at ceres_low_depot isn't hogged by idle NPC staging
                n_hesper = world.scheduler.nodes["hesper_01"]
                self.assertEqual(n_hesper.docked_station_id, "ceres_low_depot")
                self.assertEqual(n_hesper.docked_berth_id, "berth_alpha")

                # Advance through 90 days total (+60 days)
                for _ in range(60):
                    world.advance_by_seconds(86_400.0)
                s90 = world.logistics.public_summary()
                rec90 = world.trade.reconcile_ledger()
                self.assertTrue(rec90["ok"], rec90)
                self.assertEqual(rec90["phantom_replenishments"], 0)
                self.assertGreater(s90["contracts_completed"], s30["contracts_completed"])
                self.assertGreater(s90["recipes_completed"], s30["recipes_completed"])
            finally:
                world.close(clean_shutdown=True)

            # Reopen cleanly and verify SQLite v4 persistence + conservation parity
            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                rec_re = world2.trade.reconcile_ledger()
                self.assertTrue(rec_re["ok"], rec_re)
                s_re = world2.logistics.public_summary()
                self.assertEqual(s_re["contracts_completed"], s90["contracts_completed"])
                self.assertEqual(s_re["recipes_completed"], s90["recipes_completed"])
                with sqlite3.connect(str(db)) as conn:
                    n_npc = conn.execute("SELECT COUNT(*) FROM npc_ships").fetchone()[0]
                    n_rec = conn.execute("SELECT COUNT(*) FROM station_recipes").fetchone()[0]
                    n_met = conn.execute("SELECT COUNT(*) FROM logistics_metrics").fetchone()[0]
                self.assertGreaterEqual(n_npc, DEFAULT_SOL_NPC_COUNT)
                self.assertGreaterEqual(n_rec, 25)
                self.assertEqual(n_met, len(SOL_REQUIRED_REGIONS) + 1)
            finally:
                world2.close(clean_shutdown=True)

    def test_finite_recipes_blocked_input_resumption_berth_queue_and_departure_revalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "pu11_mech.sqlite"
            world, _ = create_ceres_universe(db, npc_count=4)
            try:
                world.runtime.start()
                world.logistics.enable_economy(True)

                # 1. Drain refined_ore_kg at ceres_low_depot (if recipe requires an input) or test ceres_high_depot recipe
                # Explicitly test zero-input blocking & resumption on Ceres High Depot's recipe!
                prof_hi = world.logistics.network.stations.get("ceres_high_depot")
                self.assertIsNotNone(prof_hi)
                self.assertTrue(prof_hi.recipes)
                rec_spec = prof_hi.recipes[0]
                req_in = next(iter(rec_spec.inputs.keys()))
                out_comm = next(iter(rec_spec.outputs.keys()))
                rs_key = ("ceres_high_depot", rec_spec.recipe_id)
                produced_before = world.trade.recipe_produced_minor.get(out_comm, 0)

                # Drain recipe input on both Ceres depots first so no NPC can stealthily deliver it during isolated block test
                world.trade.set_station_stock_minor("ceres_high_depot", req_in, 0)
                world.trade.set_station_stock_minor("ceres_low_depot", req_in, 0)
                due_ns = world.logistics.recipe_states[rs_key].next_run_ns
                world.advance_to(due_ns + 60 * NS_PER_SECOND)
                rs_after = world.logistics.recipe_states[rs_key]
                self.assertEqual(rs_after.last_status, "BLOCKED_INPUT")
                self.assertGreaterEqual(rs_after.runs_blocked_input, 1)
                # Zero phantom output produced while blocked!
                self.assertEqual(world.trade.recipe_produced_minor.get(out_comm, 0), produced_before)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # Supply ceres_low_depot cleanly and let NPC freighter haul input -> ceres_high_depot -> recipe resumes!
                world.trade.set_station_stock_minor("ceres_low_depot", req_in, 1_200_000)
                for _ in range(36):
                    world.advance_by_seconds(1_800.0)
                    if world.logistics.recipe_states[rs_key].runs_completed >= 1:
                        break
                self.assertGreaterEqual(world.logistics.recipe_states[rs_key].runs_completed, 1)
                self.assertEqual(world.logistics.recipe_states[rs_key].last_status, "COMPLETED")
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # 2. Departure revalidation failure against stale cached route / insufficient loaded fuel / tight deadline
                npc_ids = sorted(world.logistics.npc_ships.keys())
                s0 = world.logistics.npc_ships[npc_ids[0]]
                # Prime route cache between ceres_low_depot and ceres_high_depot
                cached = world.logistics._plan_leg("ceres_low_depot", "ceres_high_depot", s0.drive_profile, int(world.runtime.clock.sim_time_ns))
                self.assertIsNotNone(cached)

                # Dock NPC at ceres_low_depot, accept a loaded contract, then drain tank & station fuel right before undock
                now_ns = int(world.runtime.clock.sim_time_ns)
                ctr = world.trade.create_dynamic_contract(
                    title="Reval Fail Freight",
                    source_station_id="ceres_low_depot",
                    dest_station_id="ceres_high_depot",
                    commodity_id="water_ice_kg",
                    quantity_minor=500_000,
                    reward_minor=15_000,
                    deadline_ns=now_ns + 50_000 * NS_PER_SECOND,
                    mission_kind="CARGO",
                    source="TEST",
                    epoch_ns=now_ns,
                )
                self.assertIsNotNone(ctr)
                acc = world.trade.accept_contract(contract_id=ctr.contract_id, ship_id=s0.ship_id, principal_id=s0.principal_id)
                self.assertTrue(acc["ok"], acc)
                s0.assigned_contract_id = ctr.contract_id
                s0.origin_station_id = ctr.source_station_id
                s0.dest_station_id = ctr.dest_station_id
                s0.current_station_id = ctr.source_station_id

                # Force docked state + load cargo + starve ship & station fuel so revalidation MUST reject departure!
                port_b = world.catalogue.port_state_bci("ceres_low_depot", "berth_beta", now_ns)
                n0 = world.scheduler.nodes[s0.ship_id]
                n0.station_keeping_station_id = None
                n0.position_m = port_b.position_m
                n0.velocity_mps = port_b.velocity_mps
                n0.q_wxyz = tuple(port_b.q_wxyz)
                self.assertTrue(world.scheduler.dock_ship(s0.ship_id, "ceres_low_depot", "berth_beta", now_ns)["ok"])
                ld = world.trade.execute_trade(
                    ship_id=s0.ship_id, principal_id=s0.principal_id,
                    action="load_contract", contract_id=ctr.contract_id, immediate=True,
                )
                self.assertTrue(ld["ok"], ld)
                n0.engineering.main_fuel_kg = 2.0
                saved_station_fuel = world.trade.inventory[("ceres_low_depot", "main_fuel_kg")].quantity_minor
                world.trade.set_station_stock_minor("ceres_low_depot", "main_fuel_kg", 0)
                s0.status = "LOADING"
                s0.next_action_ns = now_ns

                reval_before = world.logistics.route_revalidations_failed
                world.advance_by_seconds(120.0)
                self.assertGreaterEqual(world.logistics.route_revalidations_failed, reval_before + 1)
                self.assertEqual(s0.status, "IDLE")
                self.assertEqual(ctr.status, "CANCELLED")
                # Loaded cargo must be safely returned to ceres_low_depot with exact conservation!
                self.assertEqual(n0.engineering.cargo_mass_kg, 0.0)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
                world.trade.set_station_stock_minor("ceres_low_depot", "main_fuel_kg", saved_station_fuel)

                # 3. Physical berth contention: hesper_01 occupies berth_alpha & another ship occupies berth_beta -> 3rd queues
                s1 = world.logistics.npc_ships[npc_ids[1]]
                s2 = world.logistics.npc_ships[npc_ids[2]]
                now_ns = int(world.runtime.clock.sim_time_ns)
                p_b = world.catalogue.port_state_bci("ceres_low_depot", "berth_beta", now_ns)
                n1 = world.scheduler.nodes[s1.ship_id]
                n1.station_keeping_station_id = None
                n1.position_m = p_b.position_m
                n1.velocity_mps = p_b.velocity_mps
                n1.q_wxyz = tuple(p_b.q_wxyz)
                self.assertTrue(world.scheduler.dock_ship(s1.ship_id, "ceres_low_depot", "berth_beta", now_ns)["ok"])

                world.logistics._refresh_busy_ports(now_ns)
                ok_d, reason_d = world.logistics._try_dock_station_berth(s2, "ceres_low_depot", now_ns)
                self.assertFalse(ok_d)
                self.assertEqual(reason_d, "berth_busy")
                self.assertGreater(s2.wait_started_ns, 0)
                wait_before = s2.total_wait_ns
                world.logistics._flush_wait(s2, now_ns + 600 * NS_PER_SECOND)
                self.assertGreater(s2.total_wait_ns, wait_before)
            finally:
                world.close(clean_shutdown=True)

    def test_ship_destruction_replacement_demand_and_recovery_advance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "pu11_loss.sqlite"
            world, _ = create_ceres_universe(db, npc_count=6)
            try:
                world.runtime.start()
                now_ns = int(world.runtime.clock.sim_time_ns)
                npc_id = sorted(world.logistics.npc_ships.keys())[0]
                rec = world.logistics.npc_ships[npc_id]
                ctr = world.trade.create_dynamic_contract(
                    title="Vital Medical Freight",
                    source_station_id="ceres_low_depot",
                    dest_station_id="ceres_high_depot",
                    commodity_id="o2_kg",
                    quantity_minor=200_000,
                    reward_minor=12_000,
                    deadline_ns=now_ns + 20 * 86_400 * NS_PER_SECOND,
                    mission_kind="RESUPPLY",
                    source="TEST",
                    epoch_ns=now_ns,
                )
                self.assertIsNotNone(ctr)
                self.assertTrue(world.trade.accept_contract(contract_id=ctr.contract_id, ship_id=npc_id, principal_id=rec.principal_id)["ok"])
                rec.assigned_contract_id = ctr.contract_id
                rec.origin_station_id = ctr.source_station_id
                rec.dest_station_id = ctr.dest_station_id

                p_b = world.catalogue.port_state_bci("ceres_low_depot", "berth_beta", now_ns)
                node = world.scheduler.nodes[npc_id]
                node.station_keeping_station_id = None
                node.position_m = p_b.position_m
                node.velocity_mps = p_b.velocity_mps
                node.q_wxyz = tuple(p_b.q_wxyz)
                self.assertTrue(world.scheduler.dock_ship(npc_id, "ceres_low_depot", "berth_beta", now_ns)["ok"])
                self.assertTrue(world.trade.execute_trade(
                    ship_id=npc_id, principal_id=rec.principal_id, action="load_contract", contract_id=ctr.contract_id, immediate=True
                )["ok"])
                self.assertTrue(world.scheduler.undock_ship(npc_id, now_ns + NS_PER_SECOND)["ok"])

                # Destroy NPC vessel mid-flight
                ctr_before = len(world.trade.contracts)
                node.engineering.destroyed = True
                node.engineering.destroy_reason = "micrometeoroid_breach"
                world.scheduler._apply_eng_events(node, now_ns + 5 * NS_PER_SECOND, [{"kind": "hull_breach"}])

                self.assertEqual(rec.status, "DESTROYED")
                self.assertEqual(ctr.status, "FAILED")
                self.assertEqual(world.trade.cargo_lots[ctr.lot_id].status, "LOST")
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
                self.assertEqual(world.trade.reconcile_ledger()["escrow_balance_minor"], 0)
                # Loss generated replacement & salvage demand
                self.assertGreater(len(world.trade.contracts), ctr_before)
                self.assertTrue(any(c.source == "LOSS_REPLACEMENT" for c in world.trade.contracts.values()))

                # Advance uncaught outage -> simulate crash & ADVANCE recovery parity
                world.advance_by_seconds(120.0)
                world.persist(clean_shutdown=False, create_checkpoint=True)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                prev = world2.recovery.preview(mode="ADVANCE", duration_ns=7_200 * NS_PER_SECOND, admin_principal_id="acc_admin")
                self.assertTrue(prev["ok"], prev)
                com = world2.recovery.commit(prev["preview_hash"], admin_principal_id="acc_admin")
                self.assertTrue(com["ok"], com)
                world2.rebind_runtime(com["runtime"])
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
                self.assertLessEqual(len(world2.logistics.npc_ships), MAX_NPC_POPULATION)

                bak = Path(tmp) / "pu11_bak.sqlite"
                world2.persist(clean_shutdown=False, create_checkpoint=True)
                world2.store.backup_to(bak)
                v_bak = UniverseStore.verify_backup(bak, world2.runtime.universe_id, expected_catalogue_hash=world2.catalogue.catalogue_hash)
                self.assertTrue(v_bak["ok"], v_bak)
            finally:
                world2.close(clean_shutdown=True)

    def test_v3_to_v4_migration_fow_privacy_and_live_chrome_godot_pu11_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            # 1. Verify genuine schema v3 -> v4 migration without disturbing Migrations 1-3
            v3_db = tmp_p / "schema_v3_upgrade.sqlite"
            conn = sqlite3.connect(str(v3_db), isolation_level=None)
            configure_connection(conn)
            for ver, sql in ((1, MIGRATION_1_SQL), (2, MIGRATION_2_SQL), (3, MIGRATION_3_SQL)):
                conn.executescript(sql)
                conn.execute(
                    "INSERT INTO schema_migrations(version, applied_utc, checksum, description) VALUES (?, ?, ?, ?)",
                    (ver, default_utc_iso(), migration_checksum(sql), f"v{ver}_fixture"),
                )
            conn.execute(f"PRAGMA user_version = 3")
            conn.close()

            with sqlite3.connect(str(v3_db), isolation_level=None) as up_conn:
                configure_connection(up_conn)
                res_mig = apply_migrations(up_conn)
                self.assertEqual(res_mig["schema_version"], SCHEMA_VERSION_LATEST)
                self.assertEqual(res_mig["applied_now"], [4])
                tbls = {r[0] for r in up_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                self.assertTrue({"npc_ships", "station_recipes", "logistics_metrics"}.issubset(tbls))

            # 2. Boot 105-NPC Sol world + Gateway REST v2 & check strict A21 Fog-of-War isolation
            chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
            godot_bin = shutil.which("godot") or "/home/flax/bin/godot"

            async def _e2e() -> None:
                world, tokens = create_sol_universe(tmp_p / "pu11_e2e.sqlite", npc_count=DEFAULT_SOL_NPC_COUNT)
                world.runtime.start()
                world.advance_by_seconds(86_400.0)
                cap_tok = tokens["accounts"]["captain"]["token"]
                crew_tok = tokens["accounts"]["crew"]["token"]
                adm_tok = tokens["accounts"]["admin"]["token"]

                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    recovery_mgr=world.recovery, planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy, service_handler=world.services,
                    comms_handler=world.comms, logistics_handler=world.logistics,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    sample_npc = sorted(world.logistics.npc_ships.keys())[0]
                    for role_tok in (cap_tok, crew_tok, adm_tok):
                        st_ls, d_ls = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships", token=role_tok)
                        self.assertEqual(st_ls, 200)
                        ship_ids = [s["ship_id"] for s in d_ls["ships"]]
                        self.assertNotIn(sample_npc, ship_ids)
                        self.assertFalse(any(sid.startswith("npc_") for sid in ship_ids))

                        st_st, d_st = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/{sample_npc}/state", token=role_tok)
                        self.assertEqual(st_st, 404)
                        self.assertEqual(d_st.get("error"), "not_visible")

                        st_cg, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/{sample_npc}/cargo", token=role_tok)
                        self.assertEqual(st_cg, 404)

                    # Contracts API hides NPC-assigned contracts and exposes only public OFFERED ones
                    st_c, d_c = await asyncio.to_thread(_http_json, f"{base}/api/v2/contracts", token=cap_tok)
                    self.assertEqual(st_c, 200)
                    for ctr_d in d_c["contracts"]:
                        self.assertFalse(str(ctr_d.get("assigned_ship_id") or "").startswith("npc_"))

                    # /api/v2/logistics/summary exposes FoW-safe aggregate across all 9 regions without private NPC IDs
                    st_lg, d_lg = await asyncio.to_thread(_http_json, f"{base}/api/v2/logistics/summary", token=cap_tok)
                    self.assertEqual(st_lg, 200, d_lg)
                    self.assertEqual(d_lg["total_npc_vessels"], DEFAULT_SOL_NPC_COUNT)
                    self.assertEqual(len(d_lg["regions"]), 9)
                    self.assertTrue(d_lg["refuelling_chains_ok"])
                    self.assertEqual(d_lg["phantom_replenishments"], 0)
                    d_lg_blob = json.dumps(d_lg)
                    for real_npc_sid in world.logistics.npc_ships:
                        self.assertNotIn(real_npc_sid, d_lg_blob)
                    st_cg_h, d_cg_h = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/cargo", token=cap_tok)
                    self.assertEqual(st_cg_h, 200)
                    cg_blob = json.dumps(d_cg_h)
                    for real_npc_sid in world.logistics.npc_ships:
                        self.assertNotIn(real_npc_sid, cg_blob)

                    # 3. Live Google Chrome CDP check on /universe
                    if chrome_bin:
                        from tools.tactical_browser_smoke import chrome as cdp_chrome
                        async with cdp_chrome(chrome_bin, tmp_p, "pu11-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{base}/universe#token={cap_tok}&ship=hesper_01")
                            await browser.wait(
                                "(document.querySelector('#puLogisticsReadout')?.textContent || '').includes('SOL LOGISTICS (9 regions') "
                                "&& (document.querySelector('#puLogisticsReadout')?.textContent || '').includes('Phantom 0')",
                                "Chrome /universe renders live 9-region Sol NPC logistics readout",
                                timeout=15.0,
                            )
                            shot_path = Path(os.environ["PU11_SCREENSHOT_OUT"]) if os.environ.get("PU11_SCREENSHOT_OUT") else (tmp_p / "pu11_sol.png")
                            shot_path.parent.mkdir(parents=True, exist_ok=True)
                            await browser.screenshot(shot_path)
                            self.assertGreater(shot_path.stat().st_size, 15_000)

                    # 4. Live Godot UI check (test_pu11_logistics_ui.gd)
                    if Path(godot_bin).exists():
                        g_env = dict(os.environ)
                        g_env["PU_TEST_URL"] = base
                        g_env["PU_TEST_TOKEN"] = cap_tok
                        g_env["PU_TEST_SHIP"] = "hesper_01"
                        g_res = await asyncio.to_thread(
                            subprocess.run,
                            [godot_bin, "--headless", "--path", "cockpit", "--script", "res://tests/test_pu11_logistics_ui.gd"],
                            cwd=ROOT, env=g_env, capture_output=True, text=True, timeout=45,
                        )
                        self.assertEqual(g_res.returncode, 0, f"Godot PU-11 failed:\n{g_res.stdout}\n{g_res.stderr}")
                        self.assertIn("0 failed", g_res.stdout)
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

            asyncio.run(_e2e())


if __name__ == "__main__":
    unittest.main()
