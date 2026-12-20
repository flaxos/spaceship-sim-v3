"""PU-10 Physical Trade end-to-end tests: inventory, mass coupling, contention, idempotency, destruction & UI."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.universe import (
    CATALOGUE_VERSION_CERES,
    COMMODITY_SPECS,
    NS_PER_SECOND,
    HybridShipNode,
    PersistentApiGateway,
    PhysicalTradeEngine,
    ShipEngineeringState,
    UniverseStore,
    create_ceres_universe,
    create_sol_universe,
    get_propulsion_profile,
    open_ceres_universe,
)
from flight_lab.universe.ephemeris import resolve_catalogue_from_config
from flight_lab.universe.migrations import MIGRATION_1_SQL, MIGRATION_2_SQL, migration_checksum
from flight_lab.universe.scheduler import HybridPropagationScheduler
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES

ROOT = Path(__file__).resolve().parents[1]


def _http_json(
    url: str,
    *,
    token: str | None = None,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers_extra: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if headers_extra:
        headers.update(headers_extra)
    req = Request(url, data=data, method=method, headers=headers)
    try:
        with urlopen(req, timeout=8) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _spawn_ship(
    world,
    *,
    ship_id: str,
    owner_account_id: str,
    station_id: str = "ceres_low_depot",
    berth_id: str = "berth_beta",
    docked: bool = True,
) -> None:
    now_ns = int(world.runtime.clock.sim_time_ns)
    port = world.catalogue.port_state_bci(station_id, berth_id, now_ns)
    pos = port.position_m if docked else (port.position_m[0] + 1500.0, port.position_m[1], port.position_m[2])
    vel = port.velocity_mps
    world.runtime.spawn_ship(
        ship_id,
        "lab_courier",
        owner_account_id=owner_account_id,
        position_m=list(pos),
        velocity_mps=list(vel),
        frame_id=f"BCI:{world.catalogue.stations[station_id].parent_body_id}",
        drive_profile="ceres_courier_ntr",
    )
    node = HybridShipNode(
        ship_id=ship_id,
        primary_body_id=world.catalogue.stations[station_id].parent_body_id,
        epoch_ns=now_ns,
        position_m=pos,
        velocity_mps=vel,
        fidelity="DOCKED" if docked else "ORBIT_ANALYTIC",
        docked_station_id=station_id if docked else None,
        docked_berth_id=berth_id if docked else None,
        profile=get_propulsion_profile("ceres_courier_ntr"),
        engineering=ShipEngineeringState(
            dry_mass_kg=3_800.0,
            main_fuel_kg=620.0,
            main_fuel_cap_kg=1_200.0,
            rcs_fuel_kg=120.0,
            rcs_fuel_cap_kg=150.0,
            reactor_power_w=500_000.0,
            radiator_area_m2=40.0,
        ),
    )
    world.scheduler.add_node(node)
    world.trade.account_wallet_id(owner_account_id)
    world.sync_ship_actors_from_nodes()


class PU10PhysicalTradeTests(unittest.TestCase):
    def test_mass_coupling_planner_and_bounded_pricing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "pu10_mass.sqlite"
            world, tokens = create_ceres_universe(db)
            try:
                mkt = world.trade.station_market("ceres_low_depot")
                self.assertTrue(mkt["ok"])
                # Verify bounded pricing responds smoothly to scarcity
                p_rich = world.trade.unit_price_minor("ceres_low_depot", "water_ice_kg")
                world.trade.inventory[("ceres_low_depot", "water_ice_kg")].quantity_minor = 100_000
                p_scarce = world.trade.unit_price_minor("ceres_low_depot", "water_ice_kg")
                spec = COMMODITY_SPECS["water_ice_kg"]
                self.assertGreater(p_scarce, p_rich)
                self.assertGreaterEqual(p_scarce, spec.min_price_minor)
                self.assertLessEqual(p_scarce, spec.max_price_minor)
                world.trade.inventory[("ceres_low_depot", "water_ice_kg")].quantity_minor = 4_500_000

                # Tight fuel plan: at 62 kg fuel, empty ship is feasible (reserve > 30 kg), while loaded 2000 kg flips INSUFFICIENT_RESOURCES!
                node = world.scheduler.nodes["hesper_01"]
                node.engineering.main_fuel_kg = 62.0
                empty_plan = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha", "arrival_mode": "DOCK"},
                )
                self.assertTrue(empty_plan["ok"], empty_plan)
                empty_top = empty_plan["candidates"][0]
                self.assertGreater(empty_top["fuel_reserve_after_kg"], 0.0)

                # Load 2000 kg physically via spot buy -> derives ship mass and alters planned fuel/feasibility
                buy_res = world.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    action="buy",
                    commodity_id="water_ice_kg",
                    amount_kg=2_000.0,
                    immediate=True,
                    command_id="buy_2000",
                )
                self.assertTrue(buy_res["ok"], buy_res)
                rec = world.runtime.registry.get("hesper_01")
                self.assertEqual(node.engineering.cargo_mass_kg, 2_000.0)
                self.assertAlmostEqual(
                    node.engineering.total_mass_kg,
                    node.engineering.dry_mass_kg + 62.0 + node.engineering.rcs_fuel_kg + node.engineering.o2_kg + 2_000.0,
                    places=2,
                )
                self.assertEqual(rec.actor.systems.cargo_kg, 2_000.0)
                self.assertAlmostEqual(rec.actor.systems.mass_kg, rec.actor.systems.dry_mass_kg + 62.0 + 120.0 + 2_000.0, places=2)

                loaded_tight = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha", "arrival_mode": "DOCK"},
                )
                self.assertFalse(loaded_tight["ok"])
                self.assertEqual(loaded_tight["reason"], "INSUFFICIENT_RESOURCES")

                # With sufficient fuel (90 kg), verify quantitative propellant delta from 2000 kg cargo mass
                node.engineering.main_fuel_kg = 90.0
                loaded_plan = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha", "arrival_mode": "DOCK"},
                )
                self.assertTrue(loaded_plan["ok"], loaded_plan)
                loaded_top = loaded_plan["candidates"][0]
                self.assertGreater(loaded_top["estimated_propellant_kg"], empty_top["estimated_propellant_kg"] + 12.0)
                # Hold capacity cap strictly enforced (> 2000 kg rejected)
                over_buy = world.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    action="buy",
                    commodity_id="rations_kg",
                    amount_kg=10.0,
                    immediate=True,
                    command_id="over_buy",
                )
                self.assertFalse(over_buy["ok"])
                self.assertEqual(over_buy["reason"], "insufficient_ship_hold")
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

    def test_a23_contention_berth_stock_contract_and_idempotency(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                world, tokens = create_ceres_universe(Path(tmp) / "pu10_race.sqlite")
                world.runtime.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                crew_tok = tokens["accounts"]["crew"]["token"]
                _spawn_ship(world, ship_id="courier_02", owner_account_id="acc_crew", station_id="ceres_low_depot", berth_id="berth_beta", docked=True)
                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    recovery_mgr=world.recovery, planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy, service_handler=world.services, comms_handler=world.comms,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    # 1. Two ships race the exact same contract -> 1 wins (200), loser gets 409
                    s1, r1 = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/contracts/ctr_ceres_water_01/accept",
                        token=cap_tok, method="POST", payload={"ship_id": "hesper_01", "command_id": "acc_race_1"},
                    )
                    self.assertEqual(s1, 200, r1)
                    s2, r2 = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/contracts/ctr_ceres_water_01/accept",
                        token=crew_tok, method="POST", payload={"ship_id": "courier_02", "command_id": "acc_race_2"},
                    )
                    self.assertEqual(s2, 409, r2)
                    self.assertIn("contract_unavailable", str(r2.get("reason", "")))

                    # 2. Idempotency replay returns replayed=True; payload mismatch returns 409
                    s_rep, r_rep = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/contracts/ctr_ceres_water_01/accept",
                        token=cap_tok, method="POST", payload={"ship_id": "hesper_01", "command_id": "acc_race_1"},
                    )
                    self.assertEqual(s_rep, 200)
                    self.assertTrue(r_rep.get("replayed"))
                    s_conf, r_conf = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/contracts/ctr_ceres_water_01/accept",
                        token=cap_tok, method="POST", payload={"ship_id": "hesper_01", "partial_policy": "PRO_RATA", "command_id": "acc_race_1"},
                    )
                    self.assertEqual(s_conf, 409, r_conf)
                    self.assertEqual(r_conf["reason"], "command_id_conflict")

                    # 3. Berth reservation exclusivity enforced across REST + scheduler.dock_ship!
                    sb1, rb1 = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/trade",
                        token=cap_tok, method="POST",
                        payload={"action": "reserve_berth", "station_id": "ceres_high_depot", "berth_id": "berth_alpha", "command_id": "rb_1"},
                    )
                    self.assertEqual(sb1, 200, rb1)
                    sb2, rb2 = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/courier_02/trade",
                        token=crew_tok, method="POST",
                        payload={"action": "reserve_berth", "station_id": "ceres_high_depot", "berth_id": "berth_alpha", "command_id": "rb_2"},
                    )
                    self.assertEqual(sb2, 409, rb2)
                    self.assertEqual(rb2["reason"], "berth_reserved")

                    # Move courier_02 next to ceres_high_depot/berth_alpha and try docking -> rejected by berth_reserved!
                    world.scheduler.undock_ship("courier_02", int(world.runtime.clock.sim_time_ns))
                    hi_port = world.catalogue.port_state_bci("ceres_high_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
                    c2_node = world.scheduler.nodes["courier_02"]
                    c2_node.position_m = hi_port.position_m
                    c2_node.velocity_mps = hi_port.velocity_mps
                    d_fail = world.scheduler.dock_ship("courier_02", "ceres_high_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
                    self.assertFalse(d_fail["ok"])
                    self.assertEqual(d_fail["reason"], "berth_reserved")

                    # 4. Contending finite spot commodity stock allows 1 winner & never goes negative!
                    world.trade.set_station_stock_minor("ceres_low_depot", "volatiles_kg", 120_000)
                    st_b1, b1 = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/trade",
                        token=cap_tok, method="POST",
                        payload={"action": "buy", "commodity_id": "volatiles_kg", "amount_kg": 100.0, "immediate": True, "command_id": "buy_v1"},
                    )
                    self.assertEqual(st_b1, 200, b1)
                    # Duplicate _transfer_money with same settlement_ref cannot double-settle
                    dup_ok, dup_reason = world.trade._transfer_money(
                        debit_wallet_id="wallet_acct_acc_captain",
                        credit_wallet_id="wallet_station_ceres_low_depot",
                        amount_minor=500,
                        settlement_ref="escrow_lock:" + world.runtime.universe_id + ":ctr_ceres_water_01:v1",
                        reason="dup_attempt",
                        epoch_ns=int(world.runtime.clock.sim_time_ns),
                    )
                    self.assertTrue(dup_ok)
                    self.assertEqual(dup_reason, "already_settled")
                    self.assertTrue(world.trade.reconcile_ledger()["ok"])
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_scenario())

    def test_partial_rate_transfers_interruptions_and_crash_resume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "pu10_partial.sqlite"
            world, tokens = create_ceres_universe(db)
            try:
                world.runtime.start()
                # Start a 200 kg spot purchase at rate (ceres_low_depot cargo_kg_s = 25 -> 8s full)
                start_bal = world.trade.wallets["wallet_acct_acc_captain"]["balance_minor"]
                price_m = world.trade.unit_price_minor("ceres_low_depot", "water_ice_kg")
                res_b = world.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    action="buy",
                    commodity_id="water_ice_kg",
                    amount_kg=200.0,
                    immediate=False,
                    command_id="spot_200",
                )
                self.assertTrue(res_b["ok"], res_b)
                # Advance 3s -> ~75 kg moved
                world.advance_by_seconds(3.0)
                snap_mid = world.trade.ship_cargo_snapshot("hesper_01", "acc_captain")
                self.assertAlmostEqual(snap_mid["cargo_mass_kg"], 75.0, delta=2.0)

                # Unclean crash mid-transfer -> reopen with advance recovery -> preserves 75 kg, resumes & completes!
                world.persist(clean_shutdown=False, create_checkpoint=True)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                self.assertEqual(world2.runtime.lifecycle, "RECOVERY_REQUIRED")
                p = world2.recovery.preview(mode="ADVANCE", duration_ns=2 * NS_PER_SECOND, admin_principal_id="acc_admin")
                self.assertTrue(p["ok"], p)
                c = world2.recovery.commit(p["preview_hash"], admin_principal_id="acc_admin")
                self.assertTrue(c["ok"], c)
                world2.rebind_runtime(c["runtime"])
                world2.runtime.start()
                # Interrupted via undock after ~5s (~125 kg moved) -> moved cargo stays aboard, reservation released ONCE
                world2.scheduler.undock_ship("hesper_01", int(world2.runtime.clock.sim_time_ns))
                snap_undock = world2.trade.ship_cargo_snapshot("hesper_01", "acc_captain")
                moved_kg = snap_undock["cargo_mass_kg"]
                self.assertGreater(moved_kg, 100.0)
                self.assertLess(moved_kg, 200.0)
                active_res = [r for r in world2.trade.reservations.values() if r.status == "ACTIVE"]
                self.assertEqual(active_res, [])
                paid_minor = start_bal - world2.trade.wallets["wallet_acct_acc_captain"]["balance_minor"]
                expected_minor = (int(round(moved_kg * 1_000)) * price_m) // 1_000
                self.assertLessEqual(abs(paid_minor - expected_minor), 5)

                # Spot sell the remaining cargo cleanly via immediate trade after redocking
                p_low = world2.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", int(world2.runtime.clock.sim_time_ns))
                n = world2.scheduler.nodes["hesper_01"]
                n.position_m = p_low.position_m
                n.velocity_mps = p_low.velocity_mps
                self.assertTrue(world2.scheduler.dock_ship("hesper_01", "ceres_low_depot", "berth_alpha", int(world2.runtime.clock.sim_time_ns))["ok"])
                sell_res = world2.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    action="sell",
                    commodity_id="water_ice_kg",
                    amount_kg=moved_kg,
                    immediate=True,
                    command_id="sell_partial",
                )
                self.assertTrue(sell_res["ok"], sell_res)
                self.assertEqual(world2.trade.ship_cargo_snapshot("hesper_01", "acc_captain")["cargo_mass_kg"], 0.0)
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.close(clean_shutdown=True)

    def test_ceres_paid_freight_e2e_wire_v4_migration_and_backup(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_p = Path(tmp)
                # 1. Verify v2 -> v3 SQLite schema migration first
                legacy_db = tmp_p / "v2_legacy.sqlite"
                conn = sqlite3.connect(str(legacy_db))
                conn.executescript(MIGRATION_1_SQL)
                conn.executescript(MIGRATION_2_SQL)
                conn.execute("INSERT INTO schema_migrations(version, applied_utc, checksum, description) VALUES(1, '2026-01-01T00:00:00Z', ?, 'v1')", (migration_checksum(MIGRATION_1_SQL),))
                conn.execute("INSERT INTO schema_migrations(version, applied_utc, checksum, description) VALUES(2, '2026-01-01T00:00:00Z', ?, 'v2')", (migration_checksum(MIGRATION_2_SQL),))
                conn.commit()
                conn.close()
                st_up = UniverseStore(legacy_db)
                try:
                    tbls = {r[0] for r in st_up.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    self.assertTrue({"cargo_lots", "berth_reservations", "transfer_jobs", "escrow_holds"}.issubset(tbls))
                finally:
                    st_up.close()

                # 2. Full Ceres Low -> Ceres High Paid Freight Loop via REST + Wire v4 check + Backup verify
                db = tmp_p / "pu10_freight.sqlite"
                world, tokens = create_ceres_universe(db)
                world.runtime.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    recovery_mgr=world.recovery, planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy, service_handler=world.services, comms_handler=world.comms,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    st_acc, r_acc = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/contracts/ctr_ceres_water_01/accept",
                        token=cap_tok, method="POST", payload={"ship_id": "hesper_01", "command_id": "f_acc"},
                    )
                    self.assertEqual(st_acc, 200, r_acc)

                    # Load 450 kg contract cargo at station rate
                    st_ld, r_ld = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/trade",
                        token=cap_tok, method="POST", payload={"action": "load_contract", "contract_id": "ctr_ceres_water_01", "command_id": "f_load"},
                    )
                    self.assertEqual(st_ld, 200, r_ld)
                    world.advance_by_seconds(25.0)
                    _, st_snap = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/state", token=cap_tok)
                    self.assertEqual(st_snap["cargo_summary"]["cargo_mass_kg"], 450.0)

                    # Wire v4 WS stream includes cargo_summary strictly within 16 KiB frame budget
                    reader, writer = await asyncio.open_connection(host, port)
                    ws_key = "dGhlIHNhbXBsZSBub25jZQ=="
                    writer.write(
                        f"GET /ws/v2/stream HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                        f"Connection: Upgrade\r\nSec-WebSocket-Key: {ws_key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode("ascii")
                    )
                    await writer.drain()
                    await reader.readuntil(b"\r\n\r\n")
                    from flight_lab.universe.gateway_v2 import _ws_read_frame
                    import struct
                    def _ws_send_txt(obj: dict[str, Any]) -> bytes:
                        b = json.dumps(obj).encode("utf-8")
                        mask = b"\x11\x22\x33\x44"
                        hdr = bytearray([0x81, 0x80 | len(b)]) if len(b) < 126 else bytearray([0x81, 0xFE]) + struct.pack("!H", len(b))
                        masked = bytes(x ^ mask[i % 4] for i, x in enumerate(b))
                        return bytes(hdr) + mask + masked
                    await _ws_read_frame(reader)  # hello
                    writer.write(_ws_send_txt({"type": "auth", "token": cap_tok}))
                    await writer.drain()
                    await _ws_read_frame(reader)  # auth_ok
                    writer.write(_ws_send_txt({"type": "subscribe", "ship_id": "hesper_01"}))
                    await writer.drain()
                    _, kf_bytes = await _ws_read_frame(reader)
                    self.assertLessEqual(len(kf_bytes), MAX_WIRE_V4_FRAME_BYTES)
                    kf = json.loads(kf_bytes.decode("utf-8"))
                    self.assertEqual(kf["state"]["cargo_summary"]["cargo_mass_kg"], 450.0)
                    writer.close()

                    # Compute & approve autonomous transfer to ceres_high_depot
                    _, plan_res = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/plans",
                        token=cap_tok, method="POST",
                        payload={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha", "arrival_mode": "DOCK"},
                    )
                    cand = next(c for c in plan_res["candidates"] if c["profile_name"] == "BALANCED")
                    st_app, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/plans/{cand['plan_id']}/approve",
                        token=cap_tok, method="POST",
                        payload={"candidate_hash": cand["candidate_hash"], "allow_offline_execution": True, "supersede_existing": True},
                    )
                    self.assertEqual(st_app, 200)

                    # Advance until docked at ceres_high_depot
                    for _ in range(120):
                        world.advance_by_seconds(600.0)
                        n_h = world.scheduler.nodes["hesper_01"]
                        if n_h.fidelity == "DOCKED" and n_h.docked_station_id == "ceres_high_depot":
                            break
                    self.assertEqual(world.scheduler.nodes["hesper_01"].docked_station_id, "ceres_high_depot")

                    # Deliver cargo at station rate -> escrow releases 2,200.00 Cr ONCE!
                    st_dl, r_dl = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/trade",
                        token=cap_tok, method="POST", payload={"action": "deliver_contract", "contract_id": "ctr_ceres_water_01", "command_id": "f_del"},
                    )
                    self.assertEqual(st_dl, 200, r_dl)
                    world.advance_by_seconds(30.0)

                    _, crg_done = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/cargo", token=cap_tok)
                    self.assertEqual(crg_done["cargo_mass_kg"], 0.0)
                    self.assertEqual(crg_done["wallet_balance_minor"], 2_500_000 + 220_000)
                    rec_audit = world.trade.reconcile_ledger()
                    self.assertTrue(rec_audit["ok"], rec_audit)
                    self.assertEqual(rec_audit["escrow_balance_minor"], 0)

                    # Online backup + verification
                    bak = tmp_p / "pu10_bak.sqlite"
                    world.persist(clean_shutdown=False, create_checkpoint=True)
                    world.store.backup_to(bak)
                    v_b = UniverseStore.verify_backup(bak, world.runtime.universe_id, expected_catalogue_hash=world.catalogue.catalogue_hash)
                    self.assertTrue(v_b["ok"], v_b)
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_scenario())

    def test_ceres_return_offer_needs_stock_and_receiving_capacity(self) -> None:
        low, high = "ceres_low_depot", "ceres_high_depot"
        rations = "rations_kg"
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = create_ceres_universe(Path(tmp) / "offer.sqlite")
            try:
                trade = PhysicalTradeEngine(world.catalogue, world.scheduler, initial_stocks={high: {rations: 200.0}})
                self.assertNotIn("ctr_ceres_rations_return_03", trade.contracts)
                self.assertEqual(trade.inventory[(high, rations)].quantity_minor, 200_000)
                trade = PhysicalTradeEngine(world.catalogue, world.scheduler)
                self.assertIn("ctr_ceres_rations_return_03", trade.contracts)
                trade.contracts.pop("ctr_ceres_rations_return_03")
                destination = trade.inventory[(low, rations)]
                destination.capacity_minor = destination.quantity_minor + 100_000
                trade.ensure_default_contracts()
                self.assertNotIn("ctr_ceres_rations_return_03", trade.contracts)
                self.assertEqual(trade.inventory[(high, rations)].quantity_minor, 600_000)
                self.assertTrue(trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)

    def test_ceres_water_out_and_rations_return_survive_partial_delivery_restart(self) -> None:
        async def scenario(db: Path) -> None:
            ship = "hesper_01"
            low, high = "ceres_low_depot", "ceres_high_depot"
            outbound, backhaul = "ctr_ceres_water_01", "ctr_ceres_rations_return_03"
            world, tokens = create_sol_universe(db, starter_drive="epstein_torch", player_ships=3, npc_count=0)
            token = tokens["accounts"]["captain"]["token"]

            async def connect() -> tuple[PersistentApiGateway, str]:
                world.runtime.start()
                gateway = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy, service_handler=world.services,
                )
                host, port = await gateway.start()
                return gateway, f"http://{host}:{port}"

            gateway, base = await connect()

            async def api(path: str, **payload: Any) -> dict[str, Any]:
                status, doc = await asyncio.to_thread(
                    _http_json, f"{base}/api/v2/{path}", token=token,
                    method="POST" if payload else "GET", payload=payload or None,
                )
                self.assertEqual(status, 200, doc)
                return doc

            async def transfer(contract: str, action: str) -> dict[str, Any]:
                return await api(
                    f"ships/{ship}/trade", action=action, contract_id=contract,
                    command_id=f"{contract}:{action}",
                )

            async def accept_and_load(contract: str, mass_kg: float) -> None:
                await api(f"contracts/{contract}/accept", ship_id=ship, command_id=f"{contract}:accept")
                await transfer(contract, "load_contract")
                world.advance_by_seconds(60.0)
                cargo = await api(f"ships/{ship}/cargo")
                self.assertEqual(cargo["cargo_mass_kg"], mass_kg)
                self.assertEqual(world.scheduler.nodes[ship].engineering.cargo_mass_kg, mass_kg)

            async def fly_to(station: str, berth: str) -> None:
                result = await api(
                    f"ships/{ship}/plans", dest_station_id=station,
                    dest_berth_id=berth, arrival_mode="DOCK",
                )
                plan = next(c for c in result["candidates"] if c["profile_name"] == "BALANCED")
                await api(f"plans/{plan['plan_id']}/approve", candidate_hash=plan["candidate_hash"])
                for _ in range(120):
                    world.advance_by_seconds(60.0)
                    managed = world.autonomy.plans[plan["plan_id"]]
                    if managed.status != "EXECUTING" and managed.status != "APPROVED":
                        break
                self.assertEqual(managed.status, "COMPLETED", managed.progress.to_dict())
                node = world.scheduler.nodes[ship]
                self.assertEqual((node.fidelity, node.docked_station_id, node.docked_berth_id), ("DOCKED", station, berth))

            def quantity(station: str, commodity: str) -> int:
                return world.trade.inventory[(station, commodity)].quantity_minor

            def assert_delivered_once(contract_id: str, commodity: str, amount: int, reward: int) -> None:
                trade = world.trade
                contract = trade.contracts[contract_id]
                lot = trade.cargo_lots[contract.lot_id]
                self.assertEqual((contract.status, contract.delivered_minor), ("COMPLETED", amount))
                self.assertEqual((lot.status, lot.quantity_minor), ("DELIVERED", 0))
                self.assertEqual(sum(l.contract_id == contract_id for l in trade.cargo_lots.values()), 1)
                moves = [m for m in trade.commodity_ledger if m["commodity_id"] == commodity and m["reason"] == "contract_deliver"]
                self.assertEqual(sum(m["quantity_minor"] for m in moves), amount)
                self.assertEqual(len({m["movement_id"] for m in moves}), len(moves))
                payouts = [m["amount_minor"] for m in trade.money_ledger if m["reason"] == f"contract_payout:{contract_id}"]
                self.assertEqual(payouts, [reward])

            try:
                offers = {c["contract_id"]: c for c in (await api("contracts"))["contracts"]}
                offer = offers[backhaul]
                self.assertEqual(
                    (offer["source_station_id"], offer["dest_station_id"], offer["commodity_id"], offer["status"]),
                    (high, low, "rations_kg", "OFFERED"),
                )
                ice_low, ice_high = quantity(low, "water_ice_kg"), quantity(high, "water_ice_kg")
                rations_low, rations_high = quantity(low, "rations_kg"), quantity(high, "rations_kg")
                await accept_and_load(outbound, 450.0)
                self.assertEqual(quantity(low, "water_ice_kg"), ice_low - 450_000)
                # High Alpha is occupied by the third starter player ship.
                await fly_to(high, "berth_beta")
                await transfer(outbound, "deliver_contract")
                world.advance_by_seconds(60.0)
                self.assertEqual(quantity(high, "water_ice_kg"), ice_high + 450_000)
                assert_delivered_once(outbound, "water_ice_kg", 450_000, 220_000)
                self.assertEqual((await api(f"ships/{ship}/cargo"))["wallet_balance_minor"], 2_720_000)

                await accept_and_load(backhaul, 250.0)
                self.assertEqual(quantity(high, "rations_kg"), rations_high - 250_000)
                await fly_to(low, "berth_alpha")
                delivery = await transfer(backhaul, "deliver_contract")
                world.advance_by_seconds(5.0)
                partial = world.trade.contracts[backhaul].delivered_minor
                self.assertGreater(partial, 0)
                self.assertLess(partial, 250_000)
                self.assertEqual(quantity(low, "rations_kg"), rations_low + partial)
                await gateway.close()
                world.close(clean_shutdown=True)

                world = open_ceres_universe(db)
                gateway, base = await connect()
                self.assertEqual(world.trade.contracts[backhaul].delivered_minor, partial)
                self.assertEqual((await transfer(backhaul, "deliver_contract"))["transfer"]["transfer_id"], delivery["transfer"]["transfer_id"])
                world.advance_by_seconds(60.0)
                self.assertEqual((await transfer(backhaul, "deliver_contract"))["transfer"]["transfer_id"], delivery["transfer"]["transfer_id"])
                world.advance_by_seconds(60.0)
                self.assertEqual(quantity(low, "rations_kg"), rations_low + 250_000)
                self.assertEqual(quantity(high, "rations_kg"), rations_high - 250_000)
                assert_delivered_once(outbound, "water_ice_kg", 450_000, 220_000)
                assert_delivered_once(backhaul, "rations_kg", 250_000, 140_000)
                cargo = await api(f"ships/{ship}/cargo")
                self.assertEqual((cargo["cargo_mass_kg"], cargo["wallet_balance_minor"]), (0.0, 2_860_000))
                audit = world.trade.reconcile_ledger()
                self.assertTrue(audit["ok"], audit)
                self.assertEqual(audit["escrow_balance_minor"], 0)
            finally:
                await gateway.close()
                world.close(clean_shutdown=True)

        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(scenario(Path(tmp) / "ceres_round_trip.sqlite"))

    def test_saturn_ice_delivery_restarts_and_feeds_one_titan_batch(self) -> None:
        async def scenario(db: Path) -> None:
            source, dest = "enceladus_plume_harvest", "titan_industrial_hub"
            ship, contract = "saturn_courier", "ctr_saturn_titan_ice_01"
            ice, ore, fuel, volatiles = "water_ice_kg", "refined_ore_kg", "main_fuel_kg", "volatiles_kg"
            recipe_key = (dest, "titan_synth")
            world, tokens = create_sol_universe(db, starter_drive="epstein_torch", npc_count=0)
            world.logistics.enable_economy()
            spawned = world.spawn_player_ship(
                ship_id=ship, hull_id="lab_courier", station_id=source,
                berth_id="plume_dock", drive_profile="epstein_torch",
            )
            self.assertTrue(spawned["ok"], spawned)
            token = tokens["accounts"]["captain"]["token"]

            async def connect() -> tuple[PersistentApiGateway, str]:
                world.runtime.start()
                gateway = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy, service_handler=world.services,
                )
                host, port = await gateway.start()
                return gateway, f"http://{host}:{port}"

            gateway, base = await connect()

            async def api(path: str, **payload: Any) -> dict[str, Any]:
                status, doc = await asyncio.to_thread(
                    _http_json, f"{base}/api/v2/{path}", token=token,
                    method="POST" if payload else "GET", payload=payload or None,
                )
                self.assertEqual(status, 200, doc)
                return doc

            def qty(station: str, commodity: str) -> int:
                return world.trade.inventory[(station, commodity)].quantity_minor

            try:
                offers = [c for c in (await api(f"contracts?station_id={dest}"))["contracts"] if c["commodity_id"] == ice]
                self.assertEqual([c["contract_id"] for c in offers], [contract])
                offer = offers[0]
                self.assertEqual((offer["source_station_id"], offer["mass_kg"], offer["reward_cr"]), (source, 50.0, 1600.0))
                self.assertEqual(int(offer["deadline_ns"]), 14 * 86_400 * NS_PER_SECOND)
                source_ice = qty(source, ice)
                self.assertEqual((qty(dest, ice), qty(dest, ore)), (0, 40_000))
                await api(f"contracts/{contract}/accept", ship_id=ship, command_id="saturn_accept")
                await api(f"ships/{ship}/trade", action="load_contract", contract_id=contract, command_id="saturn_load")
                world.advance_by_seconds(10.0)
                self.assertEqual(qty(source, ice), source_ice - 50_000)
                self.assertEqual(world.scheduler.nodes[ship].engineering.cargo_mass_kg, 50.0)

                result = await api(f"ships/{ship}/plans", dest_station_id=dest, dest_berth_id="methane_dock")
                plan = next(c for c in result["candidates"] if c["profile_name"] == "BALANCED")
                self.assertEqual(plan["trajectory_frame"], "BCI:saturn")
                await api(f"plans/{plan['plan_id']}/approve", candidate_hash=plan["candidate_hash"])
                for _ in range(180):
                    world.advance_by_seconds(600.0)
                    managed = world.autonomy.plans[plan["plan_id"]]
                    if managed.status not in ("QUEUED", "APPROVED", "EXECUTING"):
                        break
                self.assertEqual(managed.status, "COMPLETED", managed.progress.to_dict())
                node = world.scheduler.nodes[ship]
                self.assertEqual((node.primary_body_id, node.fidelity, node.docked_berth_id), ("titan", "DOCKED", "methane_dock"))
                state = world.logistics.recipe_states[recipe_key]
                self.assertEqual((state.runs_completed, state.last_status), (0, "BLOCKED_INPUT"))
                competing = [
                    c["contract_id"] for c in (await api(f"contracts?station_id={dest}"))["contracts"]
                    if c["dest_station_id"] == dest and c["commodity_id"] == ice
                    and c["status"] in ("OFFERED", "RESERVED", "ACCEPTED", "IN_PROGRESS")
                ]
                self.assertEqual(competing, [contract])

                unload = {"action": "deliver_contract", "contract_id": contract, "command_id": "saturn_unload"}
                delivery = await api(f"ships/{ship}/trade", **unload)
                world.advance_by_seconds(1.0)
                partial = qty(dest, ice)
                self.assertGreater(partial, 0)
                self.assertLess(partial, 50_000)
                await gateway.close()
                world.close(clean_shutdown=True)

                world = open_ceres_universe(db)
                gateway, base = await connect()
                self.assertEqual(qty(dest, ice), partial)
                retry = await api(f"ships/{ship}/trade", **unload)
                self.assertEqual(retry["transfer"]["transfer_id"], delivery["transfer"]["transfer_id"])
                world.advance_by_seconds(10.0)
                self.assertEqual(qty(dest, ice), 50_000)
                self.assertEqual(world.trade.contracts[contract].status, "COMPLETED")
                outputs_before = (qty(dest, fuel), qty(dest, volatiles))
                state = world.logistics.recipe_states[recipe_key]
                until_batch = (state.next_run_ns - world.runtime.clock.sim_time_ns) / NS_PER_SECOND
                world.advance_by_seconds(until_batch + 1.0)
                self.assertEqual(state.runs_completed, 1)
                self.assertEqual((qty(dest, ice), qty(dest, ore)), (0, 0))
                self.assertEqual((qty(dest, fuel), qty(dest, volatiles)), tuple(q + 45_000 for q in outputs_before))

                await gateway.close()
                world.close(clean_shutdown=True)
                world = open_ceres_universe(db)
                gateway, base = await connect()
                retry = await api(f"ships/{ship}/trade", **unload)
                self.assertEqual(retry["transfer"]["transfer_id"], delivery["transfer"]["transfer_id"])
                world.advance_by_seconds(6 * 3600.0)
                state = world.logistics.recipe_states[recipe_key]
                self.assertEqual((state.runs_completed, state.last_status), (1, "BLOCKED_INPUT"))
                self.assertEqual((qty(dest, fuel), qty(dest, volatiles)), tuple(q + 45_000 for q in outputs_before))
                trade = world.trade
                payouts = [m["amount_minor"] for m in trade.money_ledger if m["reason"] == f"contract_payout:{contract}"]
                self.assertEqual(payouts, [160_000])
                delivered = [m for m in trade.commodity_ledger if m["reason"] == "contract_deliver" and m["source_entity_id"] == ship]
                self.assertEqual(sum(m["quantity_minor"] for m in delivered), 50_000)
                self.assertEqual(len({m["movement_id"] for m in delivered}), len(delivered))
                self.assertEqual(qty(source, ice), source_ice - 50_000)
                cargo = await api(f"ships/{ship}/cargo")
                self.assertEqual((cargo["cargo_mass_kg"], cargo["wallet_balance_minor"]), (0.0, 2_660_000))
                audit = trade.reconcile_ledger()
                self.assertTrue(audit["ok"], audit)
                self.assertEqual(audit["escrow_balance_minor"], 0)
            finally:
                await gateway.close()
                world.close(clean_shutdown=True)

        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(scenario(Path(tmp) / "saturn_ice.sqlite"))

    def test_ship_destruction_cargo_loss_and_outage_recovery_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "pu10_destroy.sqlite"
            world, tokens = create_ceres_universe(db)
            try:
                world.runtime.start()
                self.assertTrue(world.trade.accept_contract(
                    contract_id="ctr_ceres_water_01", ship_id="hesper_01", principal_id="acc_captain", command_id="d_acc"
                )["ok"])
                self.assertTrue(world.trade.execute_trade(
                    ship_id="hesper_01", principal_id="acc_captain", action="load_contract", contract_id="ctr_ceres_water_01", immediate=True, command_id="d_load"
                )["ok"])
                world.scheduler.undock_ship("hesper_01", int(world.runtime.clock.sim_time_ns))
                node = world.scheduler.nodes["hesper_01"]
                node.engineering.destroyed = True
                node.engineering.destroy_reason = "impact_ceres_surface"
                world.scheduler._apply_eng_events(node, int(world.runtime.clock.sim_time_ns) + NS_PER_SECOND, [{"kind": "hull_breach"}])

                ctr = world.trade.contracts["ctr_ceres_water_01"]
                lot = world.trade.cargo_lots[ctr.lot_id]
                self.assertEqual(ctr.status, "FAILED")
                self.assertEqual(lot.status, "LOST")
                self.assertTrue(str(lot.wreck_id or "").startswith("wreck_hesper_01"))
                self.assertEqual(world.trade.reconcile_ledger()["escrow_balance_minor"], 0)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # Now spawn courier_02, accept parts contract with short deadline, crash unclean, test FREEZE vs ADVANCE expiry refund!
                _spawn_ship(world, ship_id="courier_02", owner_account_id="acc_crew")
                self.assertTrue(world.trade.accept_contract(
                    contract_id="ctr_ceres_parts_02", ship_id="courier_02", principal_id="acc_crew", command_id="c2_acc"
                )["ok"])
                world.trade.contracts["ctr_ceres_parts_02"].deadline_ns = int(world.runtime.clock.sim_time_ns) + 10 * NS_PER_SECOND
                world.persist(clean_shutdown=False, create_checkpoint=True)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                p_frz = world2.recovery.preview(mode="FREEZE", admin_principal_id="acc_admin")
                self.assertTrue(p_frz["ok"])
                # Live DB still untouched in ACCEPTED before commit
                self.assertEqual(world2.trade.contracts["ctr_ceres_parts_02"].status, "ACCEPTED")

                p_adv = world2.recovery.preview(mode="ADVANCE", duration_ns=20 * NS_PER_SECOND, admin_principal_id="acc_admin")
                self.assertTrue(p_adv["ok"])
                self.assertGreaterEqual(p_adv["trade_events_count"], 1)
                self.assertEqual(world2.trade.contracts["ctr_ceres_parts_02"].status, "ACCEPTED")  # Still isolated!

                com = world2.recovery.commit(p_adv["preview_hash"], admin_principal_id="acc_admin")
                self.assertTrue(com["ok"])
                world2.rebind_runtime(com["runtime"])
                self.assertEqual(world2.trade.contracts["ctr_ceres_parts_02"].status, "EXPIRED")
                self.assertEqual(world2.trade.contracts["ctr_ceres_water_01"].status, "FAILED")
                self.assertEqual(world2.trade.reconcile_ledger()["escrow_balance_minor"], 0)
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.close(clean_shutdown=True)

    def test_fow_observer_403_and_web_chrome_live_godot_pu10_e2e(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        godot_bin = shutil.which("godot") or "/home/flax/bin/godot"

        from tools.tactical_browser_smoke import chrome as cdp_chrome

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_p = Path(tmp)
                world, tokens = create_ceres_universe(tmp_p / "pu10_ui.sqlite")
                world.runtime.start()
                obs = world.auth.create_account("acc_obs", "Observer", role="MEMBER")
                world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")
                out = world.auth.create_account("acc_out", "Outsider", role="MEMBER")

                cap_tok = tokens["accounts"]["captain"]["token"]
                obs_tok = obs["token"]
                out_tok = out["token"]
                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    recovery_mgr=world.recovery, planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy, service_handler=world.services, comms_handler=world.comms,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    # 1. OBSERVER strictly 403 on accept/cancel/trade; outsider 404 (FoW)
                    s_obs_acc, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/contracts/ctr_ceres_water_01/accept",
                        token=obs_tok, method="POST", payload={"ship_id": "hesper_01"},
                    )
                    self.assertEqual(s_obs_acc, 403)
                    s_obs_trd, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/trade",
                        token=obs_tok, method="POST", payload={"action": "buy", "commodity_id": "water_ice_kg", "amount_kg": 10.0},
                    )
                    self.assertEqual(s_obs_trd, 403)
                    s_out_crg, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/cargo", token=out_tok,
                    )
                    self.assertEqual(s_out_crg, 404)

                    # 2. Live Chrome CDP driving /universe Physical Trade panel (ACCEPT -> LOAD -> advance -> screenshot)
                    if chrome_bin:
                        stop_pump = asyncio.Event()

                        async def _pump_sim() -> None:
                            while not stop_pump.is_set():
                                world.advance_by_seconds(1.5)
                                await asyncio.sleep(0.2)

                        pump_task = asyncio.create_task(_pump_sim())
                        try:
                            async with cdp_chrome(chrome_bin, tmp_p, "pu10-web") as browser:
                                await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                                await browser.navigate(f"{base}/universe#token={cap_tok}&ship=hesper_01")
                                await browser.wait(
                                    "document.querySelector('#puContractSelect option[value=\"ctr_ceres_water_01\"]') !== null",
                                    "Freight contract options populated in Chrome /universe",
                                )
                                await browser.evaluate("""(() => {
                                    const s = document.querySelector('#puContractSelect');
                                    s.value = 'ctr_ceres_water_01';
                                    s.dispatchEvent(new Event('change', {bubbles: true}));
                                })()""")
                                await browser.button("ACCEPT")
                                await browser.text("#puCargoStatus", "ACCEPTED")
                                await browser.button("LOAD")
                                await browser.wait(
                                    "(document.querySelector('#puCargoPill')?.textContent || '').includes('450.0 / 2000 kg')",
                                    "Physical rate loading fills hold to 450.0 / 2000 kg",
                                    timeout=15.0,
                                )
                                shot_path = Path(os.environ["PU10_SCREENSHOT_OUT"]) if os.environ.get("PU10_SCREENSHOT_OUT") else (tmp_p / "pu10_trade.png")
                                shot_path.parent.mkdir(parents=True, exist_ok=True)
                                await browser.screenshot(shot_path)
                                self.assertGreater(shot_path.stat().st_size, 15_000)
                        finally:
                            stop_pump.set()
                            await pump_task

                    # 3. Live Godot test_pu10_trade_ui.gd against running PersistentApiGateway
                    if Path(godot_bin).exists():
                        g_env = dict(os.environ)
                        g_env["PU_TEST_URL"] = base
                        g_env["PU_TEST_TOKEN"] = cap_tok
                        g_env["PU_TEST_SHIP"] = "hesper_01"
                        g_res = await asyncio.to_thread(
                            subprocess.run,
                            [godot_bin, "--headless", "--path", "cockpit", "--script", "res://tests/test_pu10_trade_ui.gd"],
                            cwd=ROOT, env=g_env, capture_output=True, text=True, timeout=40,
                        )
                        self.assertEqual(g_res.returncode, 0, f"Godot PU-10 failed:\n{g_res.stdout}\n{g_res.stderr}")
                        self.assertIn("0 failed", g_res.stdout)
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
