"""Regression tests closing all 4 P0 and 2 P1 Pre-PU-08 Ceres review failures."""
from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlparse

from flight_lab.motion import add, dot, norm, rotate, scale, sub
from flight_lab.universe import (
    MANUAL_WATCHDOG_ACTIVE_TICKS,
    MANUAL_WATCHDOG_WALL_NS,
    NS_PER_SECOND,
    UniverseClock,
    boundary_ns_for_tick,
)
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.ephemeris import CERES_GM_M3_S2, build_sol_ceres_catalogue
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.propulsion import PROPULSION_PROFILES
from flight_lab.universe.scheduler import HybridPropagationScheduler, HybridShipNode
from flight_lab.universe_cli import step_serve_world_once


class _FakeMonoClock:
    def __init__(self, start_ns: int = 10_000_000_000, utc: str = "2026-12-17T00:00:00Z") -> None:
        self.mono_ns = int(start_ns)
        self.utc = str(utc)

    def monotonic_ns(self) -> int:
        return self.mono_ns

    def utc_now(self) -> str:
        return self.utc


def _install_fake_clock(world, fc: _FakeMonoClock) -> None:
    world.runtime.monotonic_ns_fn = fc.monotonic_ns
    world.runtime.utc_now_fn = fc.utc_now
    world.runtime.clock.monotonic_ns_fn = fc.monotonic_ns
    world.runtime.clock.utc_now_fn = fc.utc_now
    world.runtime.clock.reanchor_now()


def _add_crossing_pair(world, *, r_m: float = 800_000.0, sep_y_m: float = 20_000.0, radius_m: float = 30.0) -> None:
    v_circ = math.sqrt(CERES_GM_M3_S2 / r_m)
    world.runtime.spawn_ship(
        "ship_a", "lab_courier", owner_account_id="acc_captain",
        position_m=[r_m, 0.0, 0.0], velocity_mps=[0.0, v_circ, 0.0], frame_id="BCI:ceres",
    )
    world.runtime.spawn_ship(
        "ship_b", "lab_courier", owner_account_id="acc_captain",
        position_m=[r_m, sep_y_m, 0.0], velocity_mps=[0.0, -v_circ, 0.0], frame_id="BCI:ceres",
    )
    world.scheduler.add_node(HybridShipNode(
        "ship_a", "ceres", world.scheduler.nodes["hesper_01"].epoch_ns,
        (r_m, 0.0, 0.0), (0.0, v_circ, 0.0), collision_radius_m=radius_m,
    ))
    world.scheduler.add_node(HybridShipNode(
        "ship_b", "ceres", world.scheduler.nodes["hesper_01"].epoch_ns,
        (r_m, sep_y_m, 0.0), (0.0, -v_circ, 0.0), collision_radius_m=radius_m,
    ))


class CeresP0P1FixesTests(unittest.TestCase):
    def test_p0_autonomy_permissions_matrix_invalid_supersede_disconnect_and_restart(self) -> None:
        # 1. Full 2x2 permission matrix with zero clients connected
        results: dict[tuple[bool, bool], tuple[str, str | None, float, str | None]] = {}
        for allow_offline in (True, False):
            for auto_dock in (True, False):
                with tempfile.TemporaryDirectory() as tmp:
                    world, _ = create_ceres_universe(Path(tmp) / f"perm_{allow_offline}_{auto_dock}.db")
                    try:
                        world.runtime.start()
                        so_res = world.autonomy.set_standing_orders(
                            "hesper_01", "acc_captain", {"auto_dock_authorized": auto_dock},
                        )
                        self.assertTrue(so_res["ok"])
                        plans = world.autonomy.request_transfer_plans(
                            ship_id="hesper_01", principal_id="acc_captain",
                            request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                        )
                        bal = next(c for c in plans["candidates"] if c["profile_name"] == "BALANCED")
                        app = world.autonomy.approve_plan(
                            bal["plan_id"], "acc_captain",
                            {"candidate_hash": bal["candidate_hash"], "allow_offline_execution": allow_offline},
                        )
                        self.assertTrue(app["ok"])
                        world.advance_by_seconds(20_000.0)
                        mp = world.autonomy.plans[bal["plan_id"]]
                        node = world.scheduler.nodes["hesper_01"]
                        summary = world.autonomy.return_after_absence_summary("hesper_01", 0)
                        results[(allow_offline, auto_dock)] = (
                            mp.status, node.docked_station_id, float(node.engineering.main_fuel_kg), mp.progress.suspended_reason,
                        )
                        self.assertEqual(summary["suspended_reason"], mp.progress.suspended_reason)
                    finally:
                        world.store.close()

        self.assertEqual(results[(True, True)][0], "COMPLETED")
        self.assertEqual(results[(True, True)][1], "ceres_high_depot")
        self.assertLess(results[(True, True)][2], 620.0)

        self.assertEqual(results[(False, True)][0], "HOLDING")
        self.assertEqual(results[(False, True)][1], "ceres_low_depot")  # blocked before undock!
        self.assertEqual(results[(False, True)][2], 620.0)               # zero fuel spent!
        self.assertEqual(results[(False, True)][3], "offline_execution_not_allowed")

        self.assertEqual(results[(False, False)][0], "HOLDING")
        self.assertEqual(results[(False, False)][1], "ceres_low_depot")
        self.assertEqual(results[(False, False)][2], 620.0)
        self.assertEqual(results[(False, False)][3], "offline_execution_not_allowed")

        self.assertEqual(results[(True, False)][0], "HOLDING")
        self.assertIsNone(results[(True, False)][1])                     # reached depot, refused latch!
        self.assertLess(results[(True, False)][2], 620.0)
        self.assertEqual(results[(True, False)][3], "auto_dock_not_authorized")

        # 2. Invalid replacement must NOT supersede existing active plan!
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = create_ceres_universe(Path(tmp) / "supersede.db")
            try:
                world.runtime.start()
                req1 = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )
                c1 = next(c for c in req1["candidates"] if c["profile_name"] == "BALANCED")
                self.assertTrue(world.autonomy.approve_plan(
                    c1["plan_id"], "acc_captain", {"candidate_hash": c1["candidate_hash"], "allow_offline_execution": True},
                )["ok"])
                c2 = next(c for c in req1["candidates"] if c["profile_name"] == "FUEL_SAVER")
                for bad_limits in (
                    {"max_propellant_kg": -1.0},
                    {"max_propellant_kg": float("nan")},
                    {"max_propellant_kg": True},
                    {"max_temp_k": 5000.0},
                    {"min_fuel_reserve_kg": -5.0},
                    {"allow_offline_execution": "yes"},
                ):
                    r_bad = world.autonomy.approve_plan(
                        c2["plan_id"], "acc_captain",
                        {"candidate_hash": c2["candidate_hash"], "supersede_existing": True, **bad_limits},
                    )
                    self.assertFalse(r_bad["ok"], msg=repr(bad_limits))
                    self.assertEqual(r_bad["reason"], "invalid_authority_limits", msg=repr(bad_limits))
                    self.assertEqual(world.autonomy.plans[c1["plan_id"]].status, "QUEUED")
                    self.assertEqual(world.autonomy.active_plan_for_ship("hesper_01").candidate.plan_id, c1["plan_id"])
            finally:
                world.store.close()

        # 3. Helm release, Helm disconnect (armed vs unarmed), and server restart isolation
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "offline_edges.db"
            world, _ = create_ceres_universe(db)
            try:
                world.runtime.start()
                self.assertEqual(
                    world.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "s_cap"})["status"],
                    "accepted",
                )
                req = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )
                bal = next(c for c in req["candidates"] if c["profile_name"] == "BALANCED")
                self.assertTrue(world.autonomy.approve_plan(
                    bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"], "allow_offline_execution": False},
                )["ok"])
                # While Helm is claimed (online), plan advances cleanly past depart and executes BURN
                world.advance_by_seconds(120.0)
                mp = world.autonomy.plans[bal["plan_id"]]
                self.assertEqual(mp.status, "EXECUTING")
                fuel_at_120 = world.scheduler.nodes["hesper_01"].engineering.main_fuel_kg
                self.assertLess(fuel_at_120, 620.0)

                # Release Helm seat -> offline execution blocked immediately!
                self.assertEqual(
                    world.runtime.dispatch({"type": "release", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "s_cap"})["status"],
                    "accepted",
                )
                self.assertEqual(mp.status, "HOLDING")
                self.assertEqual(mp.progress.suspended_reason, "offline_execution_not_allowed")
                world.advance_by_seconds(30.0)
                self.assertAlmostEqual(world.scheduler.nodes["hesper_01"].engineering.main_fuel_kg, fuel_at_120, places=9)

                # Reclaim Helm, resume while online -> executes again; then unarmed disconnect with allow_offline=False holds
                self.assertEqual(
                    world.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "s_cap"})["status"],
                    "accepted",
                )
                self.assertTrue(world.autonomy.plan_action(bal["plan_id"], "acc_captain", {"action": "resume"})["ok"])
                self.assertEqual(mp.status, "EXECUTING")
                world.runtime.notify_disconnect("s_cap")
                world.advance_by_seconds(10.0)
                self.assertEqual(mp.status, "HOLDING")
                self.assertEqual(mp.progress.suspended_reason, "offline_execution_not_allowed")

                # Switch to allow_offline_execution=True via replacement plan, claim Helm (unarmed), then disconnect -> must KEEP executing!
                bal2 = next(c for c in world.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )["candidates"] if c["profile_name"] == "BALANCED")
                self.assertEqual(
                    world.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "s_cap2"})["status"],
                    "accepted",
                )
                self.assertTrue(world.autonomy.approve_plan(
                    bal2["plan_id"], "acc_captain",
                    {"candidate_hash": bal2["candidate_hash"], "allow_offline_execution": True, "supersede_existing": True},
                )["ok"])
                world.runtime.notify_disconnect("s_cap2")
                world.advance_by_seconds(15.0)
                self.assertEqual(world.autonomy.plans[bal2["plan_id"]].status, "EXECUTING")

                # Server restart with allow_offline_execution=False plan: restart invalidates seats/sessions & holds cleanly
                bal3 = next(c for c in world.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )["candidates"] if c["profile_name"] == "BALANCED")
                self.assertEqual(
                    world.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "s_cap3"})["status"],
                    "accepted",
                )
                self.assertTrue(world.autonomy.approve_plan(
                    bal3["plan_id"], "acc_captain",
                    {"candidate_hash": bal3["candidate_hash"], "allow_offline_execution": False, "supersede_existing": True},
                )["ok"])
                world.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                world2.runtime.start()
                world2.advance_by_seconds(60.0)
                mp3 = world2.autonomy.plans[bal3["plan_id"]]
                self.assertEqual(mp3.status, "HOLDING")
                self.assertEqual(mp3.progress.suspended_reason, "offline_execution_not_allowed")
            finally:
                world2.store.close()

    def test_p0_autonomy_ws_online_client_lifecycle(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                world, tokens = create_ceres_universe(Path(tmp) / "ws_online.db")
                world.runtime.start()
                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue,
                    autonomy_handler=world.autonomy,
                )
                host, port = await gw.start()
                try:
                    plans = world.autonomy.request_transfer_plans(
                        ship_id="hesper_01", principal_id="acc_captain",
                        request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                    )
                    bal = next(c for c in plans["candidates"] if c["profile_name"] == "BALANCED")
                    self.assertTrue(world.autonomy.approve_plan(
                        bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"], "allow_offline_execution": False},
                    )["ok"])

                    import base64, hashlib, os, struct

                    def _client_frame(text: str) -> bytes:
                        raw = text.encode("utf-8")
                        mask = os.urandom(4)
                        n = len(raw)
                        hdr = bytearray([0x81])
                        if n < 126:
                            hdr.append(0x80 | n)
                        else:
                            hdr.append(0x80 | 126)
                            hdr.extend(struct.pack("!H", n))
                        hdr.extend(mask)
                        hdr.extend(bytes(b ^ mask[i % 4] for i, b in enumerate(raw)))
                        return bytes(hdr)

                    async def _read_srv(r: asyncio.StreamReader) -> dict:
                        h = await r.readexactly(2)
                        ln = h[1] & 0x7F
                        if ln == 126:
                            ln = struct.unpack("!H", await r.readexactly(2))[0]
                        elif ln == 127:
                            ln = struct.unpack("!Q", await r.readexactly(8))[0]
                        return json.loads((await r.readexactly(ln)).decode("utf-8"))

                    reader, writer = await asyncio.open_connection(host, port)
                    key = base64.b64encode(os.urandom(16)).decode("ascii")
                    writer.write(
                        f"GET /ws/v2/stream HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
                    )
                    await writer.drain()
                    await reader.readuntil(b"\r\n\r\n")
                    _hello = await _read_srv(reader)
                    writer.write(_client_frame(json.dumps({"type": "auth", "token": tokens["accounts"]["captain"]["token"]})))
                    await writer.drain()
                    _auth_ok = await _read_srv(reader)
                    writer.write(_client_frame(json.dumps({"type": "subscribe", "ship_id": "hesper_01"})))
                    await writer.drain()
                    _kf = await _read_srv(reader)

                    self.assertTrue(world.runtime.is_ship_online("hesper_01"))
                    world.advance_by_seconds(60.0)
                    self.assertEqual(world.autonomy.plans[bal["plan_id"]].status, "EXECUTING")

                    writer.close()
                    await writer.wait_closed()
                    await asyncio.sleep(0.05)
                    self.assertFalse(world.runtime.is_ship_online("hesper_01"))
                    world.advance_by_seconds(5.0)
                    mp = world.autonomy.plans[bal["plan_id"]]
                    self.assertEqual(mp.status, "HOLDING")
                    self.assertEqual(mp.progress.suspended_reason, "offline_execution_not_allowed")
                finally:
                    await gw.close()
                    world.store.close()

        asyncio.run(_run())

    def test_p0_encounters_identical_across_idle_planned_manual_and_outage(self) -> None:
        observed: dict[str, tuple[int, float]] = {}

        # Mode A: idle courier; Mode B: active BALANCED plan on courier
        for mode in ("idle", "planned"):
            with tempfile.TemporaryDirectory() as tmp:
                world, _ = create_ceres_universe(Path(tmp) / f"{mode}.db")
                try:
                    world.runtime.start()
                    _add_crossing_pair(world)
                    if mode == "planned":
                        req = world.autonomy.request_transfer_plans(
                            ship_id="hesper_01", principal_id="acc_captain",
                            request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                        )
                        bal = next(c for c in req["candidates"] if c["profile_name"] == "BALANCED")
                        world.autonomy.approve_plan(
                            bal["plan_id"], "acc_captain",
                            {"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True},
                        )
                    res = world.advance_by_seconds(600.0)
                    cols = [e for e in res["events"] if e.get("kind") == "swept_collision"]
                    self.assertEqual(len(cols), 1, msg=mode)
                    self.assertEqual(world.scheduler.nodes["ship_a"].fidelity, "DESTROYED")
                    self.assertEqual(world.scheduler.nodes["ship_b"].fidelity, "DESTROYED")
                    self.assertEqual(world.runtime.registry.get("ship_a").lifecycle, "DESTROYED")
                    self.assertEqual(world.runtime.registry.get("ship_b").lifecycle, "DESTROYED")
                    observed[mode] = (int(cols[0]["epoch_ns"]), float(cols[0]["impact_speed_mps"]))
                finally:
                    world.store.close()

        # Mode C: manual 60 Hz active flying on hesper_01 across the full collision window
        with tempfile.TemporaryDirectory() as tmp:
            fc = _FakeMonoClock()
            world, _ = create_ceres_universe(Path(tmp) / "manual.db")
            try:
                _install_fake_clock(world, fc)
                world.runtime.start()
                _add_crossing_pair(world)
                self.assertEqual(world.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "s_m"})["status"], "accepted")
                self.assertEqual(world.runtime.dispatch({"type": "arm", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_m"})["status"], "accepted")
                cols_m = []
                # Step 45 seconds (2,700 ticks) refreshing input well within watchdog window
                for k in range(270):
                    world.runtime.dispatch({"type": "input", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_m", "translation": [0.0, 0.25, 0.0]})
                    r_step = world.advance_to(boundary_ns_for_tick((k + 1) * 10), max_60hz_steps=10)
                    cols_m.extend(e for e in r_step["events"] if e.get("kind") == "swept_collision")
                    fc.mono_ns += 50_000_000
                self.assertEqual(len(cols_m), 1)
                self.assertEqual(world.scheduler.nodes["ship_a"].fidelity, "DESTROYED")
                self.assertEqual(world.scheduler.nodes["ship_b"].fidelity, "DESTROYED")
                observed["manual_60hz"] = (int(cols_m[0]["epoch_ns"]), float(cols_m[0]["impact_speed_mps"]))
            finally:
                world.store.close()

        # Mode D: outage RECOVERY_REQUIRED ADVANCE across the collision window
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "outage_col.db"
            world, _ = create_ceres_universe(db)
            try:
                world.runtime.start()
                _add_crossing_pair(world)
                req = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )
                bal = next(c for c in req["candidates"] if c["profile_name"] == "BALANCED")
                world.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True})
                world.persist(clean_shutdown=False, create_checkpoint=True)
            finally:
                world.store.close()

            w2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                pv = w2.recovery.preview(mode="ADVANCE", duration_ns=600 * NS_PER_SECOND, admin_principal_id="acc_admin")
                self.assertTrue(pv["ok"])
                self.assertEqual(pv["damage_event_count"], 1)
                self.assertEqual(pv["destroyed_entities"], ["ship_a", "ship_b"])
                cm = w2.recovery.commit(pv["preview_hash"], admin_principal_id="acc_admin")
                self.assertTrue(cm["ok"])
                w2.rebind_runtime(cm["runtime"])
                cols_o = [e for e in w2.runtime.events_log if e.get("kind") == "swept_collision"]
                self.assertEqual(len(cols_o), 1)
                pl = cols_o[0]["payload"]
                observed["outage_advance"] = (int(pl["epoch_ns"]), float(pl["impact_speed_mps"]))
            finally:
                w2.store.close()

        ref_t, ref_v = observed["idle"]
        for mode_name, (t_ns, v_mps) in observed.items():
            self.assertLessEqual(abs(t_ns - ref_t), 1_000_000, msg=f"{mode_name}: {t_ns} vs {ref_t}")
            self.assertAlmostEqual(v_mps, ref_v, places=3, msg=mode_name)

    def test_p0_recovery_checkpoint_tiebreak_freeze_vs_advance_and_single_apply(self) -> None:
        # 1. Measure live 1.0 s thermal spike baseline
        with tempfile.TemporaryDirectory() as tmp:
            world_live, _ = create_ceres_universe(Path(tmp) / "live.db")
            try:
                world_live.runtime.start()
                world_live.runtime.schedule_event(
                    "ev_spike_1", 500_000_000, "thermal_spike",
                    entity_id="hesper_01", payload={"delta_k": 150.0},
                )
                world_live.advance_by_seconds(1.0)
                live_temp = float(world_live.scheduler.nodes["hesper_01"].engineering.temp_k)
                self.assertAlmostEqual(live_temp, 459.81, places=1)
            finally:
                world_live.store.close()

        # 2. Same-tick checkpoint tie (generation=1, sim_time_ns=0, event_highwater=0) -> reload -> FREEZE vs ADVANCE
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "tie_rec.db"
            world, _ = create_ceres_universe(db)
            try:
                world.runtime.start()
                world.runtime.schedule_event(
                    "ev_spike_1", 500_000_000, "thermal_spike",
                    entity_id="hesper_01", payload={"delta_k": 150.0},
                )
                # Checkpoint at exact same (generation=1, sim_time_ns=0, event_highwater=0) as create_ceres_universe!
                world.persist(clean_shutdown=False, create_checkpoint=True)
            finally:
                world.store.close()

            w_rec = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                self.assertEqual(w_rec.runtime.lifecycle, "RECOVERY_REQUIRED")
                self.assertEqual(len(w_rec.runtime.scheduled_events), 1)
                self.assertEqual(w_rec.runtime.scheduled_events[0]["status"], "PENDING")

                # FREEZE preview must keep scheduled event PENDING and unchanged temp
                pv_frz = w_rec.recovery.preview(mode="FREEZE", admin_principal_id="acc_admin")
                self.assertTrue(pv_frz["ok"])
                self.assertEqual(pv_frz["damage_event_count"], 0)
                clone_frz = w_rec.recovery._staged[pv_frz["preview_hash"]][0]
                self.assertEqual(clone_frz.scheduled_events[0]["status"], "PENDING")

                # ADVANCE preview must apply scheduled event once at due time (0.5 s) matching live temperature!
                pv_adv = w_rec.recovery.preview(mode="ADVANCE", duration_ns=NS_PER_SECOND, admin_principal_id="acc_admin")
                self.assertTrue(pv_adv["ok"])
                self.assertEqual(pv_adv["damage_event_count"], 1)
                cm = w_rec.recovery.commit(pv_adv["preview_hash"], admin_principal_id="acc_admin")
                self.assertTrue(cm["ok"])
                w_rec.rebind_runtime(cm["runtime"])
                w_rec.runtime.start()
                self.assertAlmostEqual(float(w_rec.scheduler.nodes["hesper_01"].engineering.temp_k), live_temp, places=6)
                self.assertEqual(w_rec.runtime.scheduled_events[0]["status"], "APPLIED")

                # Advancing another second MUST NOT re-apply ev_spike_1!
                w_rec.advance_by_seconds(1.0)
                self.assertLess(float(w_rec.scheduler.nodes["hesper_01"].engineering.temp_k), live_temp)
            finally:
                w_rec.store.close()

        # 3. Also verify uncheckpointed save (create_checkpoint=False) with same-tick scheduled_event reloads cleanly
        with tempfile.TemporaryDirectory() as tmp:
            db_u = Path(tmp) / "unckpt_rec.db"
            world_u, _ = create_ceres_universe(db_u)
            try:
                world_u.runtime.start()
                world_u.runtime.schedule_event("ev_u_1", 500_000_000, "thermal_spike", entity_id="hesper_01", payload={"delta_k": 150.0})
                world_u.persist(clean_shutdown=False, create_checkpoint=False)
            finally:
                world_u.store.close()

            w_u2 = open_ceres_universe(db_u, require_recovery_if_unclean=True)
            try:
                self.assertEqual(len(w_u2.runtime.scheduled_events), 1)
                self.assertEqual(w_u2.runtime.scheduled_events[0]["status"], "PENDING")
                pv_u = w_u2.recovery.preview(mode="ADVANCE", duration_ns=NS_PER_SECOND, admin_principal_id="acc_admin")
                self.assertTrue(pv_u["ok"])
                self.assertEqual(pv_u["damage_event_count"], 1)
                cm_u = w_u2.recovery.commit(pv_u["preview_hash"], admin_principal_id="acc_admin")
                self.assertTrue(cm_u["ok"])
                w_u2.rebind_runtime(cm_u["runtime"])
                self.assertAlmostEqual(float(w_u2.scheduler.nodes["hesper_01"].engineering.temp_k), live_temp, places=6)
            finally:
                w_u2.store.close()

    def test_p0_clock_subtick_remainder_and_serving_loop_stalls_pause_rates(self) -> None:
        # 1. 100 x 0.251 s == 1 x 25.1 s == 1506 ticks (even across restart!)
        with tempfile.TemporaryDirectory() as tmp:
            db_a = Path(tmp) / "sub_100.db"
            db_b = Path(tmp) / "sub_one.db"
            wa, _ = create_ceres_universe(db_a)
            wb, _ = create_ceres_universe(db_b)
            try:
                wa.runtime.start()
                wb.runtime.start()
                for _ in range(40):
                    wa.advance_by_seconds(0.251)
                wa.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                wa.store.close()

            wa2 = open_ceres_universe(db_a, require_recovery_if_unclean=True)
            try:
                wa2.runtime.start()
                for _ in range(60):
                    wa2.advance_by_seconds(0.251)
                wb.advance_by_seconds(25.1)
                self.assertEqual(wa2.runtime.clock.tick_index, 1506)
                self.assertEqual(wa2.runtime.clock.sim_time_ns, 25_100_000_000)
                self.assertEqual(wa2.runtime.clock.subtick_rem_ns, 0)
                self.assertEqual(wa2.runtime.clock.tick_index, wb.runtime.clock.tick_index)
                self.assertEqual(wa2.runtime.clock.sim_time_ns, wb.runtime.clock.sim_time_ns)
            finally:
                wa2.store.close()
                wb.store.close()

        # 2. Serving loop wall stalls (> 0.5 s), pause, and 1x -> 4x -> 8x -> 1x transitions vs exact reference
        # Wall timeline: 1.0s @1x + 2.5s stall @1x + [pause 4.0s] + 1.5s @4x + 1.0s @8x + 0.5s @1x
        # Expected logical time = 1.0 + 2.5 + 0 + 6.0 + 8.0 + 0.5 = 18.0 s exactly (1080 ticks)!
        with tempfile.TemporaryDirectory() as tmp:
            fc = _FakeMonoClock()
            w_srv, _ = create_ceres_universe(Path(tmp) / "srv.db")
            w_ref, _ = create_ceres_universe(Path(tmp) / "ref.db")
            try:
                _install_fake_clock(w_srv, fc)
                w_srv.runtime.start()
                w_ref.runtime.start()

                w_srv.runtime.schedule_event("ev_mid", 9 * NS_PER_SECOND, "thermal_spike", entity_id="hesper_01", payload={"delta_k": 80.0})
                w_ref.runtime.schedule_event("ev_mid", 9 * NS_PER_SECOND, "thermal_spike", entity_id="hesper_01", payload={"delta_k": 80.0})

                fc.mono_ns += 1_000_000_000
                step_serve_world_once(w_srv)
                # 2.5s wall stall (> 0.5s old cap!)
                fc.mono_ns += 2_500_000_000
                step_serve_world_once(w_srv)
                # Pause for 4.0s real wall
                w_srv.runtime.pause(principal_id="acc_admin")
                fc.mono_ns += 4_000_000_000
                step_serve_world_once(w_srv)
                # Resume at 4x for 1.5s -> +6.0s sim
                w_srv.runtime.resume(rate_num=4, rate_den=1, principal_id="acc_admin")
                fc.mono_ns += 1_500_000_000
                step_serve_world_once(w_srv)
                # Switch directly to 8x for 1.0s -> +8.0s sim
                w_srv.runtime.set_shared_rate(8, 1, principal_id="acc_admin")
                fc.mono_ns += 1_000_000_000
                step_serve_world_once(w_srv)
                # Switch to 1x mid-gap: accumulate 0.3s at 8x first? No, 0.5s at 1x -> +0.5s sim
                w_srv.runtime.set_shared_rate(1, 1, principal_id="acc_admin")
                fc.mono_ns += 500_000_000
                step_serve_world_once(w_srv)

                w_ref.advance_by_seconds(18.0)
                self.assertEqual(w_srv.runtime.clock.sim_time_ns, 18 * NS_PER_SECOND)
                self.assertEqual(w_srv.runtime.clock.tick_index, 1080)
                self.assertEqual(w_srv.runtime.clock.sim_time_ns, w_ref.runtime.clock.sim_time_ns)
                self.assertEqual(w_srv.runtime.scheduled_events[0]["status"], "APPLIED")
                self.assertAlmostEqual(
                    float(w_srv.scheduler.nodes["hesper_01"].engineering.main_fuel_kg),
                    float(w_ref.scheduler.nodes["hesper_01"].engineering.main_fuel_kg),
                    places=6,
                )
                self.assertAlmostEqual(
                    float(w_srv.scheduler.nodes["hesper_01"].engineering.temp_k),
                    float(w_ref.scheduler.nodes["hesper_01"].engineering.temp_k),
                    delta=0.01,
                )
            finally:
                w_srv.store.close()
                w_ref.store.close()

    def test_p1_helm_translation_rcs_debit_cut_watchdog_and_unavailable_controls(self) -> None:
        # 1. Signed lateral velocity delta & finite RCS debit across +Y, -Y vs neutral after undock
        outcomes: dict[str, tuple[tuple[float, float, float], float]] = {}
        for label, tr in (("neutral", [0.0, 0.0, 0.0]), ("pos_y", [0.0, 1.0, 0.0]), ("neg_y", [0.0, -1.0, 0.0])):
            with tempfile.TemporaryDirectory() as tmp:
                fc = _FakeMonoClock()
                world, _ = create_ceres_universe(Path(tmp) / f"helm_{label}.db")
                try:
                    _install_fake_clock(world, fc)
                    world.runtime.start()
                    self.assertTrue(world.scheduler.undock_ship("hesper_01", 0, push_off_mps=0.1)["ok"])
                    world.sync_ship_actors_from_nodes()
                    self.assertEqual(world.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "s_h"})["status"], "accepted")
                    self.assertEqual(world.runtime.dispatch({"type": "arm", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_h"})["status"], "accepted")
                    self.assertEqual(world.runtime.dispatch({"type": "input", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_h", "translation": tr})["status"], "accepted")
                    world.advance_by_seconds(0.2)
                    n = world.scheduler.nodes["hesper_01"]
                    outcomes[label] = (tuple(n.velocity_mps), float(n.engineering.rcs_fuel_kg))
                finally:
                    world.store.close()

        v_neu, rcs_neu = outcomes["neutral"]
        v_pos, rcs_pos = outcomes["pos_y"]
        v_neg, rcs_neg = outcomes["neg_y"]
        self.assertAlmostEqual(rcs_neu, 120.0, places=9)
        self.assertLess(rcs_pos, 120.0)
        self.assertGreater(rcs_pos, 119.9)
        self.assertAlmostEqual(rcs_pos, rcs_neg, places=6)
        self.assertGreater(v_pos[1] - v_neu[1], 0.01)
        self.assertLess(v_neg[1] - v_neu[1], -0.01)

        # 2. Cut, manual watchdog expiry & visible rejection of unavailable controls
        with tempfile.TemporaryDirectory() as tmp:
            fc = _FakeMonoClock()
            world, _ = create_ceres_universe(Path(tmp) / "helm_guards.db")
            try:
                _install_fake_clock(world, fc)
                world.runtime.start()
                world.scheduler.undock_ship("hesper_01", 0, push_off_mps=0.1)
                world.sync_ship_actors_from_nodes()
                self.assertEqual(world.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "s_h"})["status"], "accepted")
                # Reject unavailable / forbidden commands visibly
                for cmd, expected_rsn in (
                    ({"type": "input", "translation": [0, 1, 0]}, "not_armed"),
                    ({"type": "arm", "translation": [0, 0.5, 0]}, "not_neutral"),
                    ({"type": "cruise_skip"}, "SHARED_TIME_REQUIRED"),
                    ({"type": "theater_jump"}, "FORBIDDEN_IN_PERSISTENT_MODE"),
                    ({"type": "set_unlimited_rcs"}, "TRAINING_EXEMPTION_FORBIDDEN"),
                    ({"type": "assist"}, "AUTONOMOUS_PLAN_OR_MANUAL_REQUIRED"),
                    ({"type": "arm", "unlimited_rcs": True}, "TRAINING_EXEMPTION_FORBIDDEN"),
                ):
                    out = world.runtime.dispatch({"principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_h", **cmd})
                    self.assertEqual(out["status"], "denied", msg=repr(cmd))
                    self.assertEqual(out["reason"], expected_rsn, msg=repr(cmd))

                # Arm & thrust RCS -> cut stops RCS expenditure immediately
                self.assertEqual(world.runtime.dispatch({"type": "arm", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_h"})["status"], "accepted")
                self.assertEqual(world.runtime.dispatch({"type": "input", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_h", "translation": [0.0, 1.0, 0.0]})["status"], "accepted")
                world.advance_by_seconds(0.1)
                self.assertEqual(world.runtime.dispatch({"type": "cut", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_h"})["status"], "accepted")
                rcs_at_cut = float(world.scheduler.nodes["hesper_01"].engineering.rcs_fuel_kg)
                world.advance_by_seconds(0.5)
                self.assertAlmostEqual(float(world.scheduler.nodes["hesper_01"].engineering.rcs_fuel_kg), rcs_at_cut, places=9)
                self.assertEqual(world.runtime.snapshot_for("acc_captain", "hesper_01")["delivered"], 0.0)

                # Re-arm -> trigger 250 ms wall watchdog -> stops RCS expenditure automatically
                self.assertEqual(world.runtime.dispatch({"type": "arm", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_h"})["status"], "accepted")
                self.assertEqual(world.runtime.dispatch({"type": "input", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_h", "translation": [0.0, 1.0, 0.0]})["status"], "accepted")
                fc.mono_ns += MANUAL_WATCHDOG_WALL_NS
                res_wd = world.advance_to(boundary_ns_for_tick(world.runtime.clock.tick_index + 1))
                self.assertTrue(any(e["kind"] == "manual_watchdog_expired" for e in res_wd["events"]))
                self.assertFalse(world.runtime.snapshot_for("acc_captain", "hesper_01")["armed"])
                rcs_at_wd = float(world.scheduler.nodes["hesper_01"].engineering.rcs_fuel_kg)
                world.advance_by_seconds(0.5)
                self.assertAlmostEqual(float(world.scheduler.nodes["hesper_01"].engineering.rcs_fuel_kg), rcs_at_wd, places=9)
            finally:
                world.store.close()

    def test_p1_docking_gates_frame_labels_and_moving_port_roundtrip(self) -> None:
        # 1. Scheduler docking gates: attitude, approach corridor, exclusive berth occupancy without moving rejected ship
        cat = build_sol_ceres_catalogue()
        sched = HybridPropagationScheduler(cat)
        t_ep = 120 * NS_PER_SECOND
        ps = cat.port_state_bci("ceres_low_depot", "berth_alpha", t_ep)
        pfwd = rotate(ps.q_wxyz, (1.0, 0.0, 0.0))
        pup = rotate(ps.q_wxyz, (0.0, 0.0, 1.0))
        pside = (-pfwd[1], pfwd[0], pfwd[2])  # orthogonal lateral unit vector

        # Bad roll/attitude: q_rolled rotated 180 deg around pfwd vs ps.q_wxyz
        q_rolled = (0.0, pfwd[0], pfwd[1], pfwd[2])
        s1 = HybridShipNode("s1", "ceres", t_ep, ps.position_m, ps.velocity_mps, q_wxyz=q_rolled, fidelity="ACTIVE")
        sched.add_node(s1)
        pos_s1_before = tuple(s1.position_m)
        r_att = sched.dock_ship("s1", "ceres_low_depot", "berth_alpha", t_ep)
        self.assertFalse(r_att["ok"])
        self.assertEqual(r_att["reason"], "attitude_misaligned")
        self.assertNotEqual(s1.fidelity, "DOCKED")
        self.assertEqual(s1.position_m, pos_s1_before)

        # Outside corridor: abeam sideways inside 25 m capture sphere & behind collar
        s_lat = HybridShipNode("s_lat", "ceres", t_ep, add(ps.position_m, scale(pside, 15.0)), ps.velocity_mps, q_wxyz=ps.q_wxyz, fidelity="ACTIVE")
        sched.add_node(s_lat)
        pos_lat_before = tuple(s_lat.position_m)
        r_lat = sched.dock_ship("s_lat", "ceres_low_depot", "berth_alpha", t_ep)
        self.assertFalse(r_lat["ok"])
        self.assertEqual(r_lat["reason"], "outside_dock_corridor")
        self.assertEqual(s_lat.position_m, pos_lat_before)

        s_back = HybridShipNode("s_back", "ceres", t_ep, add(ps.position_m, scale(pfwd, -8.0)), ps.velocity_mps, q_wxyz=ps.q_wxyz, fidelity="ACTIVE")
        sched.add_node(s_back)
        r_back = sched.dock_ship("s_back", "ceres_low_depot", "berth_alpha", t_ep)
        self.assertFalse(r_back["ok"])
        self.assertEqual(r_back["reason"], "outside_dock_corridor")

        # Valid align & corridor -> s1 latches cleanly; second ship s2 rejected as berth_occupied without moving!
        s1.position_m = add(ps.position_m, scale(pfwd, 2.0))
        s1.q_wxyz = ps.q_wxyz
        r_ok = sched.dock_ship("s1", "ceres_low_depot", "berth_alpha", t_ep)
        self.assertTrue(r_ok["ok"])
        s2 = HybridShipNode("s2", "ceres", t_ep, add(ps.position_m, scale(pfwd, 4.0)), ps.velocity_mps, q_wxyz=ps.q_wxyz, fidelity="ACTIVE")
        sched.add_node(s2)
        pos_s2_before = tuple(s2.position_m)
        r_occ = sched.dock_ship("s2", "ceres_low_depot", "berth_alpha", t_ep)
        self.assertFalse(r_occ["ok"])
        self.assertEqual(r_occ["reason"], "berth_occupied")
        self.assertEqual(s2.position_m, pos_s2_before)
        self.assertNotEqual(s2.fidelity, "DOCKED")

        # 2. Honest BCI frame labels & moving-port latch -> reload -> release round-trip in CeresPersistentWorld
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "dock_roundtrip.db"
            world, _ = create_ceres_universe(db)
            try:
                world.runtime.start()
                world.advance_by_seconds(180.0)
                snap = world.runtime.snapshot_for("acc_captain", "hesper_01")
                world.autonomy.enrich_snapshot("hesper_01", snap)
                self.assertEqual(snap["frame"]["id"], "BCI:ceres")
                self.assertEqual(snap["orbital_state"]["frame_id"], "BCI:ceres")
                self.assertEqual(snap["orbital_state"]["docked_frame_id"], "PORT:ceres_low_depot:berth_alpha")
                self.assertEqual(snap["orbital_state"]["port_relative"]["frame_id"], "PORT:ceres_low_depot:berth_alpha")
                self.assertEqual(snap["orbital_state"]["port_relative"]["position_m"], [0.0, 0.0, 0.0])
                world.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                world2.runtime.start()
                world2.advance_by_seconds(120.0)
                node2 = world2.scheduler.nodes["hesper_01"]
                ps300 = world2.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", 300 * NS_PER_SECOND)
                self.assertLessEqual(norm(sub(node2.position_m, ps300.position_m)), 1e-6)
                self.assertLessEqual(norm(sub(node2.velocity_mps, ps300.velocity_mps)), 1e-6)
                # Explicit release via runtime command -> inherits moving port velocity & clears docked frame
                u_cmd = world2.runtime.dispatch({
                    "type": "undock", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "acc_captain:dock",
                })
                self.assertEqual(u_cmd["status"], "accepted")
                snap2 = world2.runtime.snapshot_for("acc_captain", "hesper_01")
                world2.autonomy.enrich_snapshot("hesper_01", snap2)
                self.assertEqual(snap2["frame"]["id"], "BCI:ceres")
                self.assertIsNone(snap2["orbital_state"]["docked_frame_id"])
                self.assertEqual(node2.fidelity, "ACTIVE")
                self.assertGreater(norm(sub(node2.velocity_mps, ps300.velocity_mps)), 0.05)
            finally:
                world2.store.close()


if __name__ == "__main__":
    unittest.main()
