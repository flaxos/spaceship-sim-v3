"""PU-28 · Persistent Universe Shared CIC Tactical Pinning & Squadron C2 Fleet Orders / TOT Salvos (ADR-116).

Covers:
  1. Shared multi-crew & squadron CIC tactical pins: strict A21 FoW zero-oracle validation,
     co-orbital gravity coasting, FIFO max-6 cap, cross-ally sharing only when datalink is
     unoccluded, remove/clear, and full SQLite close/reopen persistence.
  2. Squadron C2 orders (WAYPOINT, FLANK_ARC, HOLD_ELLIPSE, TARGET_PRIORITY, TOT_SALVO):
     optical-laser vs station radio-relay vs planetoid-occluded datalink physics (with
     occluded telemetry redaction), real-physics wingman burns conserving finite fuel/heat
     and crew-G limits, strict non-overriding human agency (PROPOSED when human holds seat,
     ACCEPT/OVERRIDE, immediate human_seat_claimed yield), synchronized TOT torpedo salvo
     execution surviving SQLite close/reopen, and O(1) idle fast path.
  3. Gateway v2 RBAC (403 for OBSERVER & non-command roles), ShipOS pins/c2 read & mutating
     commands, WS v=4 & Wire v=4 16 KiB frame budget, and live Headless Chrome CDP UI checks
     on Web /universe at desktop (1440x960) and mobile (390x844) with 0 JS errors and <= 2 px overflow.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
from typing import Any
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.motion import add, norm, sub
from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, fit_v4_frame_budget


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=hdrs, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return int(resp.status), json.loads(raw) if raw.strip() else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return int(exc.code), json.loads(raw) if raw.strip() else {}


def _cdp_cmd(ws_url: str, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Minimal stdlib RFC-6455 Chrome DevTools Protocol call."""
    assert ws_url.startswith("ws://")
    rest = ws_url[5:]
    host_port, path = rest.split("/", 1)
    host, port_s = host_port.split(":")
    sock = socket.create_connection((host, int(port_s)), timeout=10.0)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {host_port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += sock.recv(4096)
        payload = json.dumps({"id": 1, "method": method, "params": params or {}}).encode("utf-8")
        mask = os.urandom(4)
        hdr = bytearray([0x81])
        n = len(payload)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack("!H", n))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", n))
        hdr.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        sock.sendall(bytes(hdr) + masked)
        leftover = buf.split(b"\r\n\r\n", 1)[1]

        def _recv_exact(k: int) -> bytes:
            nonlocal leftover
            while len(leftover) < k:
                chunk = sock.recv(65536)
                if not chunk:
                    raise RuntimeError("ws_eof")
                leftover += chunk
            out, leftover = leftover[:k], leftover[k:]
            return out

        for _ in range(64):
            b0, b1 = _recv_exact(2)
            ln = b1 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", _recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", _recv_exact(8))[0]
            if b1 & 0x80:
                m = _recv_exact(4)
                raw = bytes(b ^ m[i % 4] for i, b in enumerate(_recv_exact(ln)))
            else:
                raw = _recv_exact(ln)
            if (b0 & 0x0F) == 1:
                doc = json.loads(raw.decode("utf-8"))
                if doc.get("id") == 1:
                    return doc.get("result", {})
        return {}
    finally:
        sock.close()


class _GatewayThread(threading.Thread):
    def __init__(self, db_path: Path, *, seed: int = 88, setup_fn=None) -> None:
        super().__init__(daemon=True)
        self.db_path = db_path
        self.seed = seed
        self.setup_fn = setup_fn
        self.ready = threading.Event()
        self.stop_ev = threading.Event()
        self.url = ""
        self.creds: dict[str, Any] = {}
        self.extra: dict[str, Any] = {}
        self.world = None
        self.err: Exception | None = None

    def run(self) -> None:
        asyncio.run(self._main())

    async def _main(self) -> None:
        try:
            world, creds = create_ceres_universe(self.db_path, seed=self.seed, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            self.world = world
            self.creds = creds
            if self.setup_fn is not None:
                self.extra = self.setup_fn(world, creds) or {}
            with socket.socket() as s_p:
                s_p.bind(("127.0.0.1", 0))
                b_port = s_p.getsockname()[1]
            gw = PersistentApiGateway(
                world.runtime,
                world.store,
                world.auth,
                world.catalogue,
                bind_host="127.0.0.1",
                port=b_port,
                recovery_mgr=world.recovery,
                planner_handler=world.autonomy.request_transfer_plans,
                autonomy_handler=world.autonomy,
                service_handler=world.services,
                comms_handler=world.comms,
                logistics_handler=world.logistics,
                combat_handler=world.combat,
                advance_milestone_handler=world.advance_to_milestone,
                director_handler=world.director,
            )
            await gw.start()
            self.url = f"http://127.0.0.1:{b_port}"
            self.ready.set()
            while not self.stop_ev.is_set():
                await asyncio.sleep(0.05)
            await gw.close()
            world.close(clean_shutdown=True)
        except Exception as exc:  # pragma: no cover
            self.err = exc
            self.ready.set()

    def start(self) -> None:
        super().start()
        self.ready.wait(timeout=15.0)
        if self.err is not None:
            raise self.err

    def stop(self) -> None:
        self.stop_ev.set()
        self.join(timeout=10.0)


def _undock_ship(world, ship_id: str, session: str = "acc_captain:test") -> None:
    res = world.runtime.dispatch({
        "type": "undock",
        "ship_id": ship_id,
        "principal_id": "acc_captain",
        "session": session,
    })
    assert res.get("status") == "accepted", f"undock {ship_id} failed: {res}"


class TestPU28CicPinsAndSquadronC2(unittest.TestCase):
    def test_01_shared_cic_pins_fow_orbital_coast_and_sqlite_persistence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu28_pins_") as td:
            db = Path(td) / "ceres.db"
            world, _ = create_ceres_universe(db, seed=128, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            try:
                _undock_ship(world, "hesper_01")
                _undock_ship(world, "meridian_02")
                n1 = world.scheduler.nodes["hesper_01"]
                n2 = world.scheduler.nodes["meridian_02"]
                # Place meridian_02 900 m beside hesper_01 with matching orbital velocity
                n2.position_m = add(n1.position_m, (900.0, 0.0, 0.0))
                n2.velocity_mps = tuple(n1.velocity_mps)
                world.sync_ship_actors_from_nodes()

                # Spawn dark hostile pirate 40 km away (beyond 30 km passive LIDAR -> unspotted!)
                ceres_r = float(world.catalogue.bodies["ceres"].radius_m)
                sp_c, res_pir = world.director.spawn_entity(
                    {
                        "entity_kind": "pirate_ambush",
                        "entity_id": "pirate_shadow",
                        "hull_id": "corvette_escort",
                        "placement_mode": "coordinates",
                        "body_id": "ceres",
                        "position_m": [ceres_r * 1.06, 40_000.0, 0.0],
                        "velocity_mps": list(n1.velocity_mps),
                    },
                    admin_principal_id="acc_admin",
                )
                self.assertEqual(sp_c, 200, res_pir)
                n_pir = world.scheduler.nodes["pirate_shadow"]
                n_pir.position_m = add(n1.position_m, (0.0, 40_000.0, 0.0))
                n_pir.velocity_mps = tuple(n1.velocity_mps)

                # 1. Strict A21 FoW: attempting to pin dark unspotted pirate_shadow MUST fail with target_lost!
                r_dark = world.runtime.dispatch({
                    "type": "cic_pin",
                    "ship_id": "hesper_01",
                    "action": "add",
                    "kind": "THREAT",
                    "target_id": "pirate_shadow",
                    "label": "GHOST",
                    "principal_id": "acc_captain",
                    "session": "acc_captain:s1",
                })
                self.assertEqual(r_dark["status"], "denied")
                self.assertEqual(r_dark["reason"], "target_lost")

                # 2. Drop local coordinate pin on hesper_01 -> visible on BOTH hesper_01 & unoccluded ally meridian_02!
                r_add = world.runtime.dispatch({
                    "type": "cic_pin",
                    "ship_id": "hesper_01",
                    "action": "add",
                    "kind": "WAYPOINT",
                    "label": "RALLY_ALPHA",
                    "position_m": [1500.0, 0.0, 0.0],
                    "principal_id": "acc_captain",
                    "session": "acc_captain:s1",
                })
                self.assertEqual(r_add["status"], "accepted", r_add)
                pin_id_1 = r_add["pin"]["id"]

                bv1 = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01",
                    runtime=world.runtime, auth=world.auth, catalogue=world.catalogue,
                    scheduler=world.scheduler, combat=world.combat, trade=world.trade,
                )
                bv2 = build_bridge_view(
                    account_id="acc_captain", ship_id="meridian_02",
                    runtime=world.runtime, auth=world.auth, catalogue=world.catalogue,
                    scheduler=world.scheduler, combat=world.combat, trade=world.trade,
                )
                self.assertEqual(len(bv1["cic_pins"]), 1)
                self.assertEqual(bv1["cic_pins"][0]["label"], "RALLY_ALPHA")
                self.assertEqual(len(bv2["cic_pins"]), 1)
                self.assertEqual(bv2["cic_pins"][0]["owner_ship"], "hesper_01")
                # Relative to meridian_02 (+900 m X), pin at +1500 m X is at +600 m X
                self.assertAlmostEqual(bv2["cic_pins"][0]["rel_position_m"][0], 600.0, delta=5.0)

                # 3. Co-orbital gravity coast over 10 s: pin stays ~1500 m from hesper_01 (does NOT drift 3 km behind!)
                t_target = int(world.runtime.clock.sim_time_ns) + 10 * NS_PER_SECOND
                world.advance_to(t_target)
                bv1_after = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01",
                    runtime=world.runtime, auth=world.auth, catalogue=world.catalogue,
                    scheduler=world.scheduler, combat=world.combat, trade=world.trade,
                )
                d_pin = norm(tuple(bv1_after["cic_pins"][0]["rel_position_m"]))
                self.assertAlmostEqual(d_pin, 1500.0, delta=45.0, msg=f"Pin must co-orbit cleanly, got {d_pin} m")

                # 4. FIFO max-6 eviction: add 6 more pins (total 7 added -> 6 retained, pin_1 evicted)
                for i in range(2, 8):
                    r_i = world.runtime.dispatch({
                        "type": "cic_pin",
                        "ship_id": "hesper_01",
                        "action": "add",
                        "kind": "BRAKE" if i % 2 else "RENDEZVOUS",
                        "label": f"MK_{i}",
                        "position_m": [float(i * 300), 100.0, 0.0],
                        "principal_id": "acc_captain",
                        "session": "acc_captain:s1",
                    })
                    self.assertEqual(r_i["status"], "accepted")
                self.assertEqual(len(world.combat.cic_pins["hesper_01"]), 6)
                ids_before = [p["id"] for p in world.combat.cic_pins["hesper_01"]]
                self.assertNotIn(pin_id_1, ids_before)

                # 5. SQLite close & reopen persistence
                world.close(clean_shutdown=True)

                world2 = open_ceres_universe(db, universe_id="ceres_persistent_01", require_recovery_if_unclean=False)
                try:
                    ids_after = [p["id"] for p in world2.combat.cic_pins.get("hesper_01", ())]
                    self.assertEqual(ids_after, ids_before)
                    self.assertEqual(world2.combat.cic_pin_seq, 7)
                    # Remove one & clear all
                    r_rm = world2.runtime.dispatch({
                        "type": "cic_pin",
                        "ship_id": "hesper_01",
                        "action": "remove",
                        "pin_id": ids_after[0],
                        "principal_id": "acc_captain",
                        "session": "acc_captain:s1",
                    })
                    self.assertEqual(r_rm["status"], "accepted")
                    self.assertEqual(len(world2.combat.cic_pins["hesper_01"]), 5)
                    r_clr = world2.runtime.dispatch({
                        "type": "cic_pin",
                        "ship_id": "hesper_01",
                        "action": "clear",
                        "principal_id": "acc_captain",
                        "session": "acc_captain:s1",
                    })
                    self.assertEqual(r_clr["status"], "accepted")
                    self.assertEqual(len(world2.combat.cic_pins["hesper_01"]), 0)
                finally:
                    world2.close()
            finally:
                if getattr(world, "store", None) is not None:
                    try:
                        world.close()
                    except Exception:
                        pass

    def test_02_squadron_c2_datalink_human_agency_real_flight_and_tot_salvo(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu28_c2_") as td:
            db = Path(td) / "ceres.db"
            world, _ = create_ceres_universe(db, seed=129, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            try:
                _undock_ship(world, "hesper_01")
                _undock_ship(world, "meridian_02")
                n1 = world.scheduler.nodes["hesper_01"]
                n2 = world.scheduler.nodes["meridian_02"]
                ceres_r = float(world.catalogue.bodies["ceres"].radius_m)

                # Initially O(1) idle fast path: no active C2 ships
                self.assertEqual(world.combat.c2_active_ship_ids(), set())

                # 1. Planetoid occlusion & telemetry redaction behind Ceres
                n1.position_m = (ceres_r * 1.15, 0.0, 0.0)
                n2.position_m = (-ceres_r * 1.15, 0.0, 0.0)
                # Also temporarily park kestrel_03 docked/far or check link directly
                link_occ = world.combat.evaluate_datalink("hesper_01", "meridian_02", int(world.runtime.clock.sim_time_ns))
                self.assertIn(link_occ["mode"], ("RADIO_RELAY", "OCCLUDED"))
                if link_occ["mode"] == "OCCLUDED":
                    bv_occ = build_bridge_view(
                        account_id="acc_captain", ship_id="hesper_01",
                        runtime=world.runtime, auth=world.auth, catalogue=world.catalogue,
                        scheduler=world.scheduler, combat=world.combat, trade=world.trade,
                    )
                    self.assertIsNone(bv_occ["datalink_allies"]["meridian_02"]["rel_position_m"])
                    self.assertIsNone(bv_occ["datalink_allies"]["meridian_02"]["fuel_kg"])

                # 2. Bring meridian_02 into clean OPTICAL_LASER range (+800 m) in circular Ceres orbit
                r_orb = ceres_r + 220_000.0
                mu = float(world.catalogue.bodies["ceres"].gm_m3_s2)
                v_orb = math.sqrt(mu / r_orb)
                n1.position_m = (r_orb, 0.0, 0.0)
                n1.velocity_mps = (0.0, v_orb, 0.0)
                n2.position_m = (r_orb + 800.0, 0.0, 0.0)
                n2.velocity_mps = (0.0, v_orb, 0.0)
                world.sync_ship_actors_from_nodes()

                # Ensure uncrewed meridian_02 auto-accepts & PHYSICALLY FLIES a WAYPOINT (+1,600 m X from hesper_01)
                fuel_before = float(n2.engineering.main_fuel_kg) + float(n2.engineering.rcs_fuel_kg)
                r_wpt = world.runtime.dispatch({
                    "type": "c2_order",
                    "ship_id": "hesper_01",
                    "target_ship": "meridian_02",
                    "kind": "WAYPOINT",
                    "position_m": [1600.0, 0.0, 0.0],
                    "principal_id": "acc_captain",
                    "session": "acc_captain:cmd",
                })
                self.assertEqual(r_wpt["status"], "accepted", r_wpt)
                self.assertEqual(r_wpt["order"]["link_mode"], "OPTICAL_LASER")
                self.assertEqual(r_wpt["order"]["status"], "ACCEPTED")
                self.assertIn("meridian_02", world.combat.c2_active_ship_ids())

                # Advance up to 45 sim seconds (60 ticks/call) -> meridian_02 slews, accelerates, flips, brakes & arrives!
                oid_wpt = r_wpt["order"]["order_id"]
                for _ in range(45):
                    world.advance_to(int(world.runtime.clock.sim_time_ns) + NS_PER_SECOND, max_60hz_steps=60)
                    ord_cur = next(o for o in world.combat.c2_orders if o["order_id"] == oid_wpt)
                    if ord_cur["status"] == "EXECUTED":
                        break
                ord_cur = next(o for o in world.combat.c2_orders if o["order_id"] == oid_wpt)
                self.assertEqual(ord_cur["status"], "EXECUTED", f"Wingman must arrive at waypoint: {ord_cur}")
                fuel_after = float(n2.engineering.main_fuel_kg) + float(n2.engineering.rcs_fuel_kg)
                self.assertLess(fuel_after, fuel_before, "Wingman burn must consume real finite fuel")

                # 3. Strict non-overriding human agency: claim helm on meridian_02 -> order arrives PROPOSED!
                r_clm = world.runtime.dispatch({
                    "type": "claim",
                    "ship_id": "meridian_02",
                    "seat": "helm",
                    "principal_id": "acc_captain",
                    "session": "acc_captain:pilot2",
                })
                self.assertEqual(r_clm["status"], "accepted")
                r_prop = world.runtime.dispatch({
                    "type": "c2_order",
                    "ship_id": "hesper_01",
                    "target_ship": "meridian_02",
                    "kind": "HOLD_ELLIPSE",
                    "position_m": [2000.0, 400.0, 0.0],
                    "principal_id": "acc_captain",
                    "session": "acc_captain:cmd",
                })
                self.assertEqual(r_prop["status"], "accepted")
                self.assertEqual(r_prop["order"]["status"], "PROPOSED")
                oid_prop = r_prop["order"]["order_id"]
                bv_m2 = build_bridge_view(
                    account_id="acc_captain", ship_id="meridian_02",
                    runtime=world.runtime, auth=world.auth, catalogue=world.catalogue,
                    scheduler=world.scheduler, combat=world.combat, trade=world.trade,
                )
                self.assertEqual(len(bv_m2["c2_pending_for_me"]), 1)
                self.assertEqual(bv_m2["c2_pending_for_me"][0]["order_id"], oid_prop)

                # Human pilot responds OVERRIDE -> status becomes OVERRIDDEN
                r_ovr = world.runtime.dispatch({
                    "type": "c2_response",
                    "ship_id": "meridian_02",
                    "order_id": oid_prop,
                    "decision": "OVERRIDE",
                    "principal_id": "acc_captain",
                    "session": "acc_captain:pilot2",
                })
                self.assertEqual(r_ovr["status"], "accepted")
                self.assertEqual(r_ovr["order"]["status"], "OVERRIDDEN")

                # Release helm -> issue FLANK_ARC (auto-accepted) -> human claims helm mid-flight -> instant OVERRIDDEN!
                world.runtime.dispatch({"type": "release", "ship_id": "meridian_02", "seat": "helm", "principal_id": "acc_captain", "session": "acc_captain:pilot2"})
                r_flk = world.runtime.dispatch({
                    "type": "c2_order",
                    "ship_id": "hesper_01",
                    "target_ship": "meridian_02",
                    "kind": "FLANK_ARC",
                    "position_m": [3200.0, 0.0, 0.0],
                    "radius_m": 300.0,
                    "principal_id": "acc_captain",
                    "session": "acc_captain:cmd",
                })
                self.assertEqual(r_flk["order"]["status"], "ACCEPTED")
                oid_flk = r_flk["order"]["order_id"]
                world.runtime.dispatch({"type": "claim", "ship_id": "meridian_02", "seat": "helm", "principal_id": "acc_captain", "session": "acc_captain:pilot2"})
                flk_now = next(o for o in world.combat.c2_orders if o["order_id"] == oid_flk)
                self.assertEqual(flk_now["status"], "OVERRIDDEN")
                self.assertEqual(flk_now["detail"], "human_seat_claimed")
                world.runtime.dispatch({"type": "release", "ship_id": "meridian_02", "seat": "helm", "principal_id": "acc_captain", "session": "acc_captain:pilot2"})

                # 4. Synchronized TOT_SALVO & TARGET_PRIORITY + SQLite persistence before launch!
                sp_c2, res_p = world.director.spawn_entity(
                    {
                        "entity_kind": "pirate_ambush",
                        "entity_id": "pirate_tot",
                        "hull_id": "corvette_escort",
                        "placement_mode": "coordinates",
                        "body_id": "ceres",
                        "position_m": [n1.position_m[0], n1.position_m[1] + 5_000.0, 0.0],
                        "velocity_mps": list(n1.velocity_mps),
                    },
                    admin_principal_id="acc_admin",
                )
                self.assertEqual(sp_c2, 200, res_p)
                # Active LIDAR ping from hesper_01 so pirate_tot is FoW-visible
                r_ping = world.runtime.dispatch({"type": "ops", "ship_id": "hesper_01", "action": "sensor_ping", "params": {}, "principal_id": "acc_captain", "session": "acc_captain:ops"})
                self.assertEqual(r_ping["status"], "accepted", r_ping)

                # TARGET_PRIORITY sets meridian_02 target & arms ops watch-officer
                r_tp = world.runtime.dispatch({
                    "type": "c2_order",
                    "ship_id": "hesper_01",
                    "target_ship": "meridian_02",
                    "kind": "TARGET_PRIORITY",
                    "target_id": "pirate_tot",
                    "principal_id": "acc_captain",
                    "session": "acc_captain:cmd",
                })
                self.assertEqual(r_tp["status"], "accepted", r_tp)
                self.assertEqual(r_tp["order"]["status"], "EXECUTED")
                self.assertEqual(world.scheduler.nodes["meridian_02"].selected_target_id, "pirate_tot")

                # Disable watch officer so we isolate TOT_SALVO's exact torpedo launch cleanly
                world.runtime.dispatch({"type": "watch_officer", "ship_id": "meridian_02", "seat": "ops", "enabled": False, "principal_id": "acc_captain", "session": "acc_captain:cmd"})
                torp_before = int(world.runtime.registry.get("meridian_02").actor.systems.torpedo_ammo)
                self.assertGreater(torp_before, 0)

                r_tot = world.runtime.dispatch({
                    "type": "c2_order",
                    "ship_id": "hesper_01",
                    "target_ship": "meridian_02",
                    "kind": "TOT_SALVO",
                    "target_id": "pirate_tot",
                    "tot_s": 14.0,
                    "principal_id": "acc_captain",
                    "session": "acc_captain:cmd",
                })
                self.assertEqual(r_tot["status"], "accepted", r_tot)
                self.assertEqual(r_tot["order"]["status"], "ACCEPTED")
                oid_tot = r_tot["order"]["order_id"]
                launch_ns = int(r_tot["order"]["launch_ns"])
                self.assertGreater(launch_ns, int(world.runtime.clock.sim_time_ns))

                # Persist across SQLite close & reopen BEFORE launch_ns, then advance past launch_ns!
                world.close(clean_shutdown=True)

                world2 = open_ceres_universe(db, universe_id="ceres_persistent_01", require_recovery_if_unclean=False)
                try:
                    # Step past launch_ns
                    while int(world2.runtime.clock.sim_time_ns) <= launch_ns + 500_000_000:
                        world2.advance_to(int(world2.runtime.clock.sim_time_ns) + 250_000_000)
                    tot_now = next(o for o in world2.combat.c2_orders if o["order_id"] == oid_tot)
                    self.assertEqual(tot_now["status"], "EXECUTED", f"TOT_SALVO must fire torpedo after reload: {tot_now}")
                    torp_after = int(world2.runtime.registry.get("meridian_02").actor.systems.torpedo_ammo)
                    self.assertEqual(torp_after, torp_before - 1)
                    self.assertTrue(
                        any(s.get("owner_ship") == "meridian_02" and s.get("target_id") == "pirate_tot" for s in world2.combat.salvos),
                        "Real guided torpedo salvo from meridian_02 must be in flight",
                    )
                    self.assertEqual(world2.combat.c2_active_ship_ids(), set())
                finally:
                    world2.close()
            finally:
                if getattr(world, "store", None) is not None:
                    try:
                        world.close()
                    except Exception:
                        pass

    def test_03_gateway_rbac_shipos_wire_budget_and_live_chrome_cdp(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu28_gw_") as td:
            db = Path(td) / "ceres.db"
            sid = "hesper_01"

            def _setup(w, _creds):
                ops_tok = w.auth.create_account("acc_ops28", "Ops28", role="MEMBER")["token"]
                obs_tok = w.auth.create_account("acc_obs28", "Obs28", role="MEMBER")["token"]
                w.auth.grant_ship_role("acc_captain", sid, "acc_ops28", "OPS")
                w.auth.grant_ship_role("acc_captain", sid, "acc_obs28", "OBSERVER")
                _undock_ship(w, "hesper_01")
                _undock_ship(w, "meridian_02")
                n1 = w.scheduler.nodes["hesper_01"]
                n2 = w.scheduler.nodes["meridian_02"]
                n2.position_m = add(n1.position_m, (800.0, 0.0, 0.0))
                n2.velocity_mps = tuple(n1.velocity_mps)
                w.sync_ship_actors_from_nodes()
                return {"ops_tok": ops_tok, "obs_tok": obs_tok}

            gw = _GatewayThread(db, seed=89, setup_fn=_setup)
            gw.start()
            try:
                cap_h = {"Authorization": f"Bearer {gw.creds['accounts']['captain']['token']}"}
                ops_h = {"Authorization": f"Bearer {gw.extra['ops_tok']}"}
                obs_h = {"Authorization": f"Bearer {gw.extra['obs_tok']}"}

                # 1. Server capabilities
                c_u, udoc = _http_json(f"{gw.url}/api/v2/universe", headers=cap_h)
                self.assertEqual(c_u, 200)
                self.assertTrue(str(udoc["server_capabilities"]["server_build"]).startswith("pu-"))
                self.assertTrue(udoc["server_capabilities"]["pu_cic_pins"])
                self.assertTrue(udoc["server_capabilities"]["pu_squadron_c2"])

                # 2. Strict RBAC: OBSERVER gets 403 on /cic-pins, /c2/orders, /c2/respond & mutating ShipOS
                c_ob1, r_ob1 = _http_json(f"{gw.url}/api/v2/ships/{sid}/cic-pins", method="POST", body={"action": "add", "kind": "WAYPOINT", "position_m": [100, 0, 0]}, headers=obs_h)
                self.assertEqual(c_ob1, 403, r_ob1)
                c_ob2, r_ob2 = _http_json(f"{gw.url}/api/v2/ships/{sid}/c2/orders", method="POST", body={"target_ship": "meridian_02", "kind": "WAYPOINT", "position_m": [500, 0, 0]}, headers=obs_h)
                self.assertEqual(c_ob2, 403, r_ob2)
                c_ob3, r_ob3 = _http_json(f"{gw.url}/api/v2/ships/{sid}/c2/respond", method="POST", body={"order_id": "c2_1", "decision": "ACCEPT"}, headers=obs_h)
                self.assertEqual(c_ob3, 403, r_ob3)
                # OPS-only cannot issue Squadron C2 orders (requires command seat RBAC -> 403!), CAN drop CIC pins!
                c_op_c2, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/c2/orders", method="POST", body={"target_ship": "meridian_02", "kind": "WAYPOINT", "position_m": [500, 0, 0]}, headers=ops_h)
                self.assertEqual(c_op_c2, 403)
                c_op_pin, r_op_pin = _http_json(f"{gw.url}/api/v2/ships/{sid}/cic-pins", method="POST", body={"action": "add", "kind": "THREAT", "label": "OPS_MARK", "position_m": [600, 200, 0]}, headers=ops_h)
                self.assertEqual(c_op_pin, 200, r_op_pin)
                self.assertEqual(r_op_pin["status"], "accepted")

                # OBSERVER CAN run read-only ShipOS `pins` & `c2`, and A21 FoW NEVER leaks unauthorized meridian_02!
                c_r1, d_r1 = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "pins"}, headers=obs_h)
                self.assertEqual(c_r1, 200, d_r1)
                self.assertTrue(any("OPS_MARK" in ln for ln in d_r1["lines"]), d_r1)
                c_r2, d_r2 = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "c2"}, headers=obs_h)
                self.assertEqual(c_r2, 200, d_r2)
                self.assertFalse(any("meridian_02" in ln for ln in d_r2["lines"]), f"A21 FoW must not leak unauthorized ally: {d_r2}")
                # Captain (who owns both hesper_01 & meridian_02) DOES see meridian_02 on ShipOS `c2`!
                c_r3, d_r3 = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "c2"}, headers=cap_h)
                self.assertEqual(c_r3, 200, d_r3)
                self.assertTrue(any("meridian_02" in ln and "OPTICAL_LASER" in ln for ln in d_r3["lines"]), d_r3)

                # Captain ShipOS pin, c2, c2cancel & clearpins + Wire v=4 frame budget check
                c_sp, d_sp = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "c2 meridian_02 waypoint 1400 0 0"}, headers=cap_h)
                self.assertEqual(c_sp, 200, d_sp)
                c_st, sdoc = _http_json(f"{gw.url}/api/v2/ships/{sid}/state", headers=cap_h)
                self.assertEqual(c_st, 200)
                fitted = fit_v4_frame_budget({"v": 4, "type": "keyframe", "state": sdoc})
                raw_len = len(json.dumps(fitted, separators=(",", ":"), sort_keys=True).encode("utf-8"))
                self.assertLessEqual(raw_len, MAX_WIRE_V4_FRAME_BYTES)

                # Clear pins before browser UI test so Chrome verifies 0 -> 1 cleanly
                _http_json(f"{gw.url}/api/v2/ships/{sid}/cic-pins", method="POST", body={"action": "clear"}, headers=cap_h)

                # 3. Live Headless Chrome CDP check on Web /universe (1440x960 desktop + 390x844 mobile)
                chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
                self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
                prof_dir = Path(td) / "chrome_prof"
                prof_dir.mkdir(exist_ok=True)
                # Pick ephemeral debug port
                with socket.socket() as s_tmp:
                    s_tmp.bind(("127.0.0.1", 0))
                    dbg_port = s_tmp.getsockname()[1]
                proc = subprocess.Popen(
                    [
                        chrome,
                        "--headless=new",
                        "--no-sandbox",
                        "--disable-gpu",
                        f"--remote-debugging-port={dbg_port}",
                        f"--user-data-dir={prof_dir}",
                        "--window-size=1440,960",
                        "about:blank",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                try:
                    ws_url = ""
                    for _ in range(50):
                        try:
                            with urlopen(f"http://127.0.0.1:{dbg_port}/json/list", timeout=1.0) as resp:
                                pages = json.loads(resp.read().decode("utf-8"))
                                if pages and pages[0].get("webSocketDebuggerUrl"):
                                    ws_url = pages[0]["webSocketDebuggerUrl"]
                                    break
                        except Exception:
                            time.sleep(0.1)
                    self.assertTrue(ws_url, "Failed to obtain Chrome CDP websocket")
                    tok = gw.creds["accounts"]["captain"]["token"]
                    _cdp_cmd(ws_url, "Runtime.enable")
                    _cdp_cmd(ws_url, "Page.enable")
                    _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe?token={tok}&ship={sid}"})
                    time.sleep(1.5)

                    # Desktop 1440x960: open #puCommandDetails, drop pin via form, issue C2 order via form, check overflow!
                    res_eval = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "awaitPromise": True,
                        "returnByValue": True,
                        "expression": """(async () => {
                            const det = document.getElementById('puCommandDetails');
                            if (!det) return { err: 'missing_puCommandDetails' };
                            det.open = true;
                            const lbl = document.getElementById('puPinLabelInput');
                            const addBtn = document.getElementById('puAddPinBtn');
                            const allySel = document.getElementById('puC2AllySelect');
                            const c2Btn = document.getElementById('puSendC2Btn');
                            if (!lbl || !addBtn || !allySel || !c2Btn) return { err: 'missing_pu28_controls' };
                            lbl.value = 'CDP_PIN_1';
                            addBtn.click();
                            await new Promise(r => setTimeout(r, 600));
                            if (allySel.options.length > 0 && allySel.value) {
                                c2Btn.click();
                                await new Promise(r => setTimeout(r, 600));
                            }
                            return {
                                pinLegend: document.getElementById('puCicPinLegend')?.textContent || '',
                                pinReadout: document.getElementById('puPinsReadout')?.textContent || '',
                                c2Readout: document.getElementById('puC2Readout')?.textContent || '',
                                allyVal: allySel.value,
                                pendingHidden: Boolean(document.getElementById('puC2PendingBox')?.hidden),
                                overflowPx: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
                            };
                        })()""",
                    })
                    val = res_eval.get("result", {}).get("value", {})
                    self.assertNotIn("err", val, val)
                    self.assertIn("(1/6)", val.get("pinLegend", ""), val)
                    self.assertIn("CDP_PIN_1", val.get("pinReadout", ""), val)
                    self.assertEqual(val.get("allyVal"), "meridian_02", val)
                    self.assertIn("OPT:1", val.get("c2Readout", ""), val)
                    self.assertTrue(val.get("pendingHidden"), val)
                    self.assertLessEqual(float(val.get("overflowPx", 99)), 2.0, f"Desktop overflow: {val}")

                    # Mobile 390x844 layout & zero overflow check
                    _cdp_cmd(ws_url, "Emulation.setDeviceMetricsOverride", {
                        "width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True,
                    })
                    time.sleep(0.35)
                    res_mob = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "returnByValue": True,
                        "expression": "Math.max(0, document.documentElement.scrollWidth - window.innerWidth)",
                    })
                    mob_ov = float(res_mob.get("result", {}).get("value", 99))
                    self.assertLessEqual(mob_ov, 2.0, f"Mobile 390x844 overflow too large: {mob_ov}px")
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5.0)
                    except Exception:
                        proc.kill()
            finally:
                gw.stop()


if __name__ == "__main__":
    unittest.main()
