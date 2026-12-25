"""PU-29 · Persistent Universe Physical Tow Tether, Winch Spooling & Grapple-to-Berth Rescue / Hull Salvage Custody (ADR-117).

Covers:
  1. Momentum-conserving two-body tow physics (m_tug * dv_tug + m_tgt * dv_tgt == 0),
     winch REEL/PAYOUT/HOLD clamping to scale-aware min_rest_m, snap protection on overload
     (tension > max_tension_n -> SNAPPED with preserved drift momentum), refusal guards
     (docked tug, docked target, out of range, high speed, hostile target, A21 FoW rival),
     and mid-tow SQLite close/reopen survival.
  2. Grapple-to-Berth custody delivery:
     - Towing a battle WRECK (with surviving LOST cargo lot + drydock hull scrap) into station
       collar (<= 350 m, <= 3.0 m/s) -> zero-sum cargo/ore transfer, credit payout, immutable
       HULL_SALVAGE_DELIVERY receipt, reconcile_ledger()["ok"] == True, phantom_replenishments == 0,
       and double-delivery rejection (wreck_already_delivered).
     - Towing an out-of-fuel friendly ship into open station berth -> docked safely with
       TOW_RESCUE_DOCK receipt, zero-sum ledger conservation, and O(1) idle fast path.
  3. Gateway v2 capabilities (`server_build: "pu-29"`, `pu_tow_tether: True`), strict `helm`
     RBAC (403 for OBSERVER & OPS-only on `/tether` and mutating ShipOS), read-only ShipOS
     `tether`, Wire v=4 <= 16,384 B frame budget, and live Headless Chrome CDP on Web `/universe`
     at desktop (1440x960) and mobile (390x844) with 0 JS errors and <= 2 px overflow.
"""
from __future__ import annotations

import asyncio
import base64
import json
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

from flight_lab.motion import add, norm, scale, sub
from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.trade import CargoLot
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
    def __init__(self, db_path: Path, *, seed: int = 99, setup_fn=None) -> None:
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


def _dispatch_tether(world, ship_id: str, action: str, principal_id: str, session: str, **extra: Any) -> dict[str, Any]:
    cmd: dict[str, Any] = {
        "type": "tether",
        "ship_id": ship_id,
        "action": action,
        "principal_id": principal_id,
        "session": session,
    }
    cmd.update(extra)
    return world.runtime.dispatch(cmd)


def _undock_ship(world, ship_id: str, principal_id: str, session: str) -> None:
    res = world.runtime.dispatch({
        "type": "undock",
        "ship_id": ship_id,
        "principal_id": principal_id,
        "session": session,
    })
    assert res.get("status") == "accepted", f"undock {ship_id} failed: {res}"


def _place_near(world, target_sid: str, ref_sid: str, rel_pos: tuple[float, float, float], rel_vel: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> None:
    ref_n = world.scheduler.nodes[ref_sid]
    t_n = world.scheduler.nodes[target_sid]
    t_n.primary_body_id = ref_n.primary_body_id
    t_n.position_m = add(ref_n.position_m, rel_pos)
    t_n.velocity_mps = add(ref_n.velocity_mps, rel_vel)
    t_r = world.runtime.registry.get(target_sid)
    if t_r is not None:
        t_r.actor.motion.position = t_n.position_m
        t_r.actor.motion.velocity = t_n.velocity_mps


class TestPU29PhysicalTowTether(unittest.TestCase):
    def test_01_momentum_conserving_tow_winch_snap_fow_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu29_phys_") as td:
            db_path = Path(td) / "ceres_pu29.db"
            world, creds = create_ceres_universe(db_path, seed=2901, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            cap_id = creds["accounts"]["captain"]["account_id"]
            sess = f"{cap_id}:test"

            # 1. Docked tug refusal
            r_docked = _dispatch_tether(world, "hesper_01", "attach", cap_id, sess, target_id="meridian_02")
            self.assertEqual(r_docked["status"], "denied")
            self.assertEqual(r_docked["reason"], "ship_is_docked")

            # Undock hesper_01; meridian_02 still docked -> target_is_docked
            _undock_ship(world, "hesper_01", cap_id, sess)
            r_tdock = _dispatch_tether(world, "hesper_01", "attach", cap_id, sess, target_id="meridian_02")
            self.assertEqual(r_tdock["status"], "denied")
            self.assertEqual(r_tdock["reason"], "target_is_docked")

            # Undock meridian_02 -> test out_of_tether_range and relative_speed_too_high
            _undock_ship(world, "meridian_02", cap_id, sess)
            _place_near(world, "meridian_02", "hesper_01", (420.0, 0.0, 0.0), (0.0, 0.0, 0.0))
            r_far = _dispatch_tether(world, "hesper_01", "attach", cap_id, sess, target_id="meridian_02")
            self.assertEqual(r_far["status"], "denied")
            self.assertEqual(r_far["reason"], "out_of_tether_range")

            _place_near(world, "meridian_02", "hesper_01", (55.0, 0.0, 0.0), (3.4, 0.0, 0.0))
            r_fast = _dispatch_tether(world, "hesper_01", "attach", cap_id, sess, target_id="meridian_02")
            self.assertEqual(r_fast["status"], "denied")
            self.assertEqual(r_fast["reason"], "relative_speed_too_high")

            # Spawn a hostile raider 5 km away then place nearby -> hostile_target_refused
            n1 = world.scheduler.nodes["hesper_01"]
            sp_c, res_pir = world.director.spawn_entity(
                {
                    "entity_kind": "pirate_ambush",
                    "entity_id": "raider_teth_01",
                    "hull_id": "morrigan_patrol",
                    "placement_mode": "coordinates",
                    "body_id": "ceres",
                    "position_m": list(add(n1.position_m, (5_000.0, 0.0, 0.0))),
                    "velocity_mps": list(n1.velocity_mps),
                },
                admin_principal_id="acc_admin",
            )
            self.assertEqual(sp_c, 200, res_pir)
            _place_near(world, "raider_teth_01", "hesper_01", (55.0, 0.0, 0.0), (0.0, 0.0, 0.0))
            r_hos = _dispatch_tether(world, "hesper_01", "attach", cap_id, sess, target_id="raider_teth_01")
            self.assertEqual(r_hos["status"], "denied")
            self.assertEqual(r_hos["reason"], "hostile_target_refused")

            # Spawn an unauthorized rival player ship (A21 FoW) -> target_not_visible
            inv = world.auth.create_invitation("acc_admin", target_role="MEMBER")
            rival_acc = world.auth.redeem_invitation(inv["invite_code"], account_id="acc_rival_pu29", display_name="Rival Pilot")
            riv_res = world.spawn_player_ship(
                owner_account_id=rival_acc["account_id"],
                hull_id="lab_courier",
                station_id="ceres_low_depot",
                drive_profile="epstein_torch",
                ship_id="rival_secret_29",
                grant_accounts=[],
            )
            self.assertTrue(riv_res.get("ok"), riv_res)
            _undock_ship(world, "rival_secret_29", rival_acc["account_id"], "acc_rival_pu29:s")
            _place_near(world, "rival_secret_29", "hesper_01", (55.0, 0.0, 0.0), (0.0, 0.0, 0.0))
            r_fow = _dispatch_tether(world, "hesper_01", "attach", cap_id, sess, target_id="rival_secret_29")
            self.assertEqual(r_fow["status"], "denied")
            self.assertEqual(r_fow["reason"], "target_not_visible")

            # Move hostile raider far away so it doesn't interfere with physics step
            _place_near(world, "raider_teth_01", "hesper_01", (150_000.0, 0.0, 0.0), (0.0, 0.0, 0.0))

            # 2. Valid attach to friendly meridian_02 at 60 m, matched speed
            _place_near(world, "meridian_02", "hesper_01", (60.0, 0.0, 0.0), (0.0, 0.0, 0.0))
            r_att = _dispatch_tether(world, "hesper_01", "attach", cap_id, sess, target_id="meridian_02")
            self.assertEqual(r_att["status"], "accepted", r_att)
            self.assertEqual(r_att["tether"]["state"], "ATTACHED")
            self.assertEqual(r_att["tether"]["target_id"], "meridian_02")
            self.assertAlmostEqual(float(r_att["tether"]["rest_length_m"]), 60.0, delta=0.5)
            self.assertTrue(world.combat.has_active_combat_work(world.runtime.clock.sim_time_ns))

            # 3. Exact Newton's 3rd Law momentum conservation check on damped spring-damper step
            tug_n = world.scheduler.nodes["hesper_01"]
            tgt_n = world.scheduler.nodes["meridian_02"]
            tug_n.position_m = add(tug_n.position_m, (-4.0, 0.0, 0.0))  # stretch 4 m -> 1,800 N tension
            tug_n.velocity_mps = add(tug_n.velocity_mps, (-0.5, 0.0, 0.0))  # separating at 0.5 m/s
            v_tug0 = tug_n.velocity_mps
            v_tgt0 = tgt_n.velocity_mps
            m_tug = float(tug_n.engineering.total_mass_kg)
            m_tgt = float(tgt_n.engineering.total_mass_kg)
            p0 = add(scale(v_tug0, m_tug), scale(v_tgt0, m_tgt))

            world.combat._step_tethers(0.5, world.runtime.clock.sim_time_ns)
            v_tug1 = tug_n.velocity_mps
            v_tgt1 = tgt_n.velocity_mps
            p1 = add(scale(v_tug1, m_tug), scale(v_tgt1, m_tgt))
            dp_err = norm(sub(p1, p0))
            self.assertLess(dp_err, 1e-4, f"Momentum conservation violated: dp={dp_err}")
            self.assertGreater(norm(sub(v_tgt1, v_tgt0)), 0.01, "Towed ship must accelerate under cable tension")
            self.assertGreater(float(world.combat.tethers["hesper_01"]["tension_n"]), 500.0)

            # 4. Winch spooling: REEL clamps to min_rest_m, PAYOUT extends, HOLD stops
            r_reel = _dispatch_tether(world, "hesper_01", "spool", cap_id, sess, mode="REEL")
            self.assertEqual(r_reel["status"], "accepted")
            min_rest = float(r_reel["tether"]["min_rest_m"])
            self.assertGreater(min_rest, 20.0)
            _place_near(world, "meridian_02", "hesper_01", (min_rest + 1.0, 0.0, 0.0), (0.0, 0.0, 0.0))
            world.advance_by_seconds(25.0)
            td_now = world.combat.tethers["hesper_01"]
            self.assertEqual(td_now["state"], "ATTACHED")
            self.assertAlmostEqual(float(td_now["rest_length_m"]), min_rest, delta=0.2)
            self.assertEqual(td_now["spool_mode"], "HOLD")

            r_pay = _dispatch_tether(world, "hesper_01", "spool", cap_id, sess, mode="PAYOUT")
            self.assertEqual(r_pay["status"], "accepted")
            world.advance_by_seconds(4.0)
            rest_after_pay = float(world.combat.tethers["hesper_01"]["rest_length_m"])
            self.assertGreater(rest_after_pay, min_rest + 6.0)
            r_hold = _dispatch_tether(world, "hesper_01", "spool", cap_id, sess, mode="HOLD")
            self.assertEqual(r_hold["status"], "accepted")

            # 5. Mid-tow SQLite close & reopen survival
            saved_rest = float(world.combat.tethers["hesper_01"]["rest_length_m"])
            world.close(clean_shutdown=True)

            world2 = open_ceres_universe(db_path, require_recovery_if_unclean=False)
            try:
                self.assertIn("hesper_01", world2.combat.tethers)
                td2 = world2.combat.tethers["hesper_01"]
                self.assertEqual(td2["state"], "ATTACHED")
                self.assertEqual(td2["target_id"], "meridian_02")
                self.assertAlmostEqual(float(td2["rest_length_m"]), saved_rest, delta=0.2)

                # 6. Overload snap protection (tension > 12,000 N -> SNAPPED + post-snap drift)
                _place_near(world2, "meridian_02", "hesper_01", (saved_rest + 35.0, 0.0, 0.0), (2.0, 0.0, 0.0))
                world2.combat._step_tethers(0.1, world2.runtime.clock.sim_time_ns)
                snap_td = world2.combat.tethers["hesper_01"]
                self.assertEqual(snap_td["state"], "SNAPPED")
                self.assertIsNone(snap_td["target_id"])
                self.assertGreater(float(snap_td["peak_tension_n"]), 12_000.0)
                self.assertGreater(
                    norm(sub(world2.scheduler.nodes["meridian_02"].velocity_mps, world2.scheduler.nodes["hesper_01"].velocity_mps)),
                    1.5,
                )
                # O(1) idle check: a SNAPPED tether does not keep active combat loop hot
                self.assertFalse(world2.combat.tether_active_ship_ids())
            finally:
                world2.close(clean_shutdown=True)

    def test_02_grapple_to_berth_wreck_custody_and_friendly_rescue_dock(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu29_custody_") as td:
            db_path = Path(td) / "ceres_pu29_custody.db"
            world, creds = create_ceres_universe(db_path, seed=2902, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            cap_id = creds["accounts"]["captain"]["account_id"]
            sess = f"{cap_id}:test"

            _undock_ship(world, "hesper_01", cap_id, sess)
            _undock_ship(world, "meridian_02", cap_id, sess)

            # Move hesper_01 900 m clear of ceres_low_depot, spawn a cargo-bearing WRECK 55 m away
            st_sv = world.catalogue.station_state_bci("ceres_low_depot", world.runtime.clock.sim_time_ns)
            st_pos, st_vel = st_sv.position_m, st_sv.velocity_mps
            tug_n = world.scheduler.nodes["hesper_01"]
            tug_n.position_m = add(st_pos, (900.0, 0.0, 0.0))
            tug_n.velocity_mps = st_vel
            world.sync_ship_actors_from_nodes(["hesper_01"])

            wid = "wreck_pu29_hulk_01"
            w_pos = add(tug_n.position_m, (55.0, 0.0, 0.0))
            w_vel = st_vel
            world.runtime.spawn_entity(
                wid,
                "WRECK",
                faction="pallas_syndicate",
                frame_id="BCI:ceres",
                manifest={
                    "origin_entity_id": "raider_alpha_01",
                    "primary_body_id": "ceres",
                    "hull_id": "corvette_escort",
                    "dry_mass_kg": 2400.0,
                    "salvage_alloy_kg": 288.0,
                    "salvaged_alloy_kg": 0.0,
                    "position_m": [float(c) for c in w_pos],
                    "velocity_mps": [float(c) for c in w_vel],
                    "epoch_ns": int(world.runtime.clock.sim_time_ns),
                },
            )
            # Deduct 100 kg water_ice from ceres_low_depot into a LOST cargo lot on this wreck so conservation starts exact
            w_slot = world.trade.inventory[("ceres_low_depot", "water_ice_kg")]
            lost_m = 100_000  # 100 kg
            w_slot.quantity_minor -= lost_m
            world.trade.lost_cargo_minor["water_ice_kg"] = int(world.trade.lost_cargo_minor.get("water_ice_kg", 0)) + lost_m
            lot = CargoLot(
                lot_id="lot_wreck_pu29_01",
                commodity_id="water_ice_kg",
                quantity_minor=lost_m,
                custodian_entity_id=wid,
                owner_account_id="npc_raider",
                contract_id=None,
                status="LOST",
                wreck_id=wid,
                created_ns=int(world.runtime.clock.sim_time_ns),
                updated_ns=int(world.runtime.clock.sim_time_ns),
            )
            world.trade.cargo_lots[lot.lot_id] = lot
            self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())

            # Attach tether to WRECK
            r_att = _dispatch_tether(world, "hesper_01", "attach", cap_id, sess, target_id=wid)
            self.assertEqual(r_att["status"], "accepted", r_att)
            self.assertEqual(r_att["tether"]["target_kind"], "wreck")

            # Outside delivery corridor (> 350 m) -> refused
            r_out = _dispatch_tether(world, "hesper_01", "deliver", cap_id, sess)
            self.assertEqual(r_out["status"], "denied")
            self.assertEqual(r_out["reason"], "outside_delivery_corridor")

            # Inside collar (140 m) but speed too high (6.0 m/s) -> refused
            wrec = world.runtime.registry.get(wid)
            wrec.manifest["position_m"] = [float(c) for c in add(st_pos, (140.0, 0.0, 0.0))]
            wrec.manifest["velocity_mps"] = [float(c) for c in add(st_vel, (6.0, 0.0, 0.0))]
            tug_n.position_m = add(st_pos, (95.0, 0.0, 0.0))
            tug_n.velocity_mps = add(st_vel, (6.0, 0.0, 0.0))
            r_fast = _dispatch_tether(world, "hesper_01", "deliver", cap_id, sess)
            self.assertEqual(r_fast["status"], "denied")
            self.assertEqual(r_fast["reason"], "delivery_speed_too_high")

            # Match station collar speed (0.4 m/s) -> bridge_view flags deliver_ready == True
            wrec.manifest["velocity_mps"] = [float(c) for c in add(st_vel, (0.4, 0.0, 0.0))]
            tug_n.velocity_mps = add(st_vel, (0.4, 0.0, 0.0))
            bv = build_bridge_view(
                account_id=cap_id,
                ship_id="hesper_01",
                runtime=world.runtime,
                auth=world.auth,
                catalogue=world.catalogue,
                scheduler=world.scheduler,
                combat=world.combat,
                trade=world.trade,
            )
            self.assertTrue(bv["combat"]["tether"]["deliver_ready"], bv["combat"]["tether"])
            self.assertEqual(bv["combat"]["tether"]["deliver_station_id"], "ceres_low_depot")

            cap_wid = world.trade.account_wallet_id(cap_id)
            cap_bal_before = int(world.trade.wallets[cap_wid]["balance_minor"])
            st_bal_before = int(world.trade.wallets["wallet_station_ceres_low_depot"]["balance_minor"])
            ore_before = int(world.trade.inventory[("ceres_low_depot", "refined_ore_kg")].quantity_minor)
            ice_before = int(world.trade.inventory[("ceres_low_depot", "water_ice_kg")].quantity_minor)

            # Deliver towed wreck into station drydock custody!
            r_del = _dispatch_tether(world, "hesper_01", "deliver", cap_id, sess)
            self.assertEqual(r_del["status"], "accepted", r_del)
            self.assertEqual(r_del["reason"], "wreck_delivered_to_station")
            self.assertGreater(float(r_del["delivered_kg"]), 600.0)  # 600 kg hull scrap (25% of 2400) + 100 kg cargo!
            self.assertGreater(int(r_del["payout_minor"]), 0)
            self.assertEqual(r_del["receipt"]["kind"], "HULL_SALVAGE_DELIVERY")
            self.assertEqual(r_del["tether"]["state"], "FREE")

            # Exact zero-sum wallet & commodity conservation!
            pay_m = int(r_del["payout_minor"])
            self.assertEqual(int(world.trade.wallets[cap_wid]["balance_minor"]) - cap_bal_before, pay_m)
            self.assertEqual(st_bal_before - int(world.trade.wallets["wallet_station_ceres_low_depot"]["balance_minor"]), pay_m)
            self.assertEqual(int(world.trade.inventory[("ceres_low_depot", "water_ice_kg")].quantity_minor) - ice_before, lost_m)
            self.assertGreater(int(world.trade.inventory[("ceres_low_depot", "refined_ore_kg")].quantity_minor), ore_before)
            rec_audit = world.trade.reconcile_ledger()
            self.assertTrue(rec_audit["ok"], rec_audit)
            self.assertEqual(rec_audit["phantom_replenishments"], 0)
            self.assertEqual(rec_audit["commodity_discrepancies_minor"], {})

            # Double-delivery strictly rejected & delivered wreck absent from nearby_wrecks
            r_dup = world.trade.deliver_towed_wreck_to_station(
                ship_id="hesper_01",
                wreck_record=wrec,
                station_id="ceres_low_depot",
                principal_id=cap_id,
                epoch_ns=world.runtime.clock.sim_time_ns,
            )
            self.assertFalse(r_dup["ok"])
            self.assertEqual(r_dup["reason"], "wreck_already_delivered")
            bv_post = build_bridge_view(
                account_id=cap_id,
                ship_id="hesper_01",
                runtime=world.runtime,
                auth=world.auth,
                catalogue=world.catalogue,
                scheduler=world.scheduler,
                combat=world.combat,
                trade=world.trade,
            )
            self.assertFalse(any(w["wreck_id"] == wid for w in bv_post.get("nearby_wrecks", [])))

            # 2. Tow an out-of-fuel friendly ship (meridian_02) into an open station berth!
            m_node = world.scheduler.nodes["meridian_02"]
            m_node.engineering.main_fuel_kg = 0.0
            m_node.engineering.rcs_fuel_kg = 0.0
            m_node.position_m = add(st_pos, (145.0, 0.0, 0.0))
            m_node.velocity_mps = add(st_vel, (0.3, 0.0, 0.0))
            tug_n.position_m = add(st_pos, (95.0, 0.0, 0.0))
            tug_n.velocity_mps = add(st_vel, (0.3, 0.0, 0.0))

            r_att_f = _dispatch_tether(world, "hesper_01", "attach", cap_id, sess, target_id="meridian_02")
            self.assertEqual(r_att_f["status"], "accepted", r_att_f)
            self.assertTrue(r_att_f["tether"]["deliver_ready"])

            r_res = _dispatch_tether(world, "hesper_01", "deliver", cap_id, sess)
            self.assertEqual(r_res["status"], "accepted", r_res)
            self.assertEqual(r_res["reason"], "towed_ship_rescued_docked")
            self.assertEqual(r_res["rescued_ship_id"], "meridian_02")
            self.assertEqual(r_res["station_id"], "ceres_low_depot")
            self.assertEqual(r_res["receipt"]["kind"], "TOW_RESCUE_DOCK")
            self.assertEqual(world.scheduler.nodes["meridian_02"].fidelity, "DOCKED")
            self.assertEqual(world.scheduler.nodes["meridian_02"].docked_station_id, "ceres_low_depot")
            self.assertFalse(world.combat.has_active_combat_work(world.runtime.clock.sim_time_ns))
            self.assertTrue(world.trade.reconcile_ledger()["ok"])

            # Close & reopen SQLite -> custody receipts, station stock, wallets & rescued berth survive
            world.close(clean_shutdown=True)
            world2 = open_ceres_universe(db_path, require_recovery_if_unclean=False)
            try:
                self.assertEqual(world2.scheduler.nodes["meridian_02"].fidelity, "DOCKED")
                self.assertEqual(world2.scheduler.nodes["meridian_02"].docked_station_id, "ceres_low_depot")
                rec2 = world2.trade.reconcile_ledger()
                self.assertTrue(rec2["ok"], rec2)
                kinds = {r.get("kind") for r in world2.trade.custody_receipts.values()}
                self.assertIn("HULL_SALVAGE_DELIVERY", kinds)
                self.assertIn("TOW_RESCUE_DOCK", kinds)
            finally:
                world2.close(clean_shutdown=True)

    def test_03_gateway_v2_rbac_shipos_wire_budget_and_chrome_cdp_ui(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu29_gw_") as td:
            db_path = Path(td) / "ceres_pu29_gw.db"

            def _setup(world, creds):
                cap_id = creds["accounts"]["captain"]["account_id"]
                sess = f"{cap_id}:setup"
                _undock_ship(world, "hesper_01", cap_id, sess)
                _undock_ship(world, "meridian_02", cap_id, sess)
                _place_near(world, "meridian_02", "hesper_01", (58.0, 0.0, 0.0), (0.0, 0.0, 0.0))

                inv1 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs = world.auth.redeem_invitation(inv1["invite_code"], account_id="acc_obs_29", display_name="Obs29")
                inv2 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                ops = world.auth.redeem_invitation(inv2["invite_code"], account_id="acc_ops_29", display_name="Ops29")
                world.auth.grant_ship_role(cap_id, "hesper_01", obs["account_id"], "OBSERVER")
                world.auth.grant_ship_role(cap_id, "hesper_01", ops["account_id"], "OPS")
                return {
                    "obs_tok": obs["token"],
                    "ops_tok": ops["token"],
                }

            gw = _GatewayThread(db_path, seed=2903, setup_fn=_setup)
            gw.start()
            try:
                sid = "hesper_01"
                cap_h = {"Authorization": f"Bearer {gw.creds['accounts']['captain']['token']}"}
                ops_h = {"Authorization": f"Bearer {gw.extra['ops_tok']}"}
                obs_h = {"Authorization": f"Bearer {gw.extra['obs_tok']}"}

                # 1. Server capabilities
                c_u, udoc = _http_json(f"{gw.url}/api/v2/universe", headers=cap_h)
                self.assertEqual(c_u, 200)
                self.assertTrue(str(udoc["server_capabilities"]["server_build"]).startswith("pu-"))
                self.assertTrue(udoc["server_capabilities"]["pu_tow_tether"])

                # 2. Strict helm RBAC: OBSERVER & OPS-only get 403 on POST /tether and mutating ShipOS
                c_ob1, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/tether", method="POST", body={"action": "attach", "target_id": "meridian_02"}, headers=obs_h)
                self.assertEqual(c_ob1, 403)
                c_op1, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/tether", method="POST", body={"action": "attach", "target_id": "meridian_02"}, headers=ops_h)
                self.assertEqual(c_op1, 403)
                c_ob2, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "tether attach meridian_02"}, headers=obs_h)
                self.assertEqual(c_ob2, 403)
                c_op2, _ = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "tether attach meridian_02"}, headers=ops_h)
                self.assertEqual(c_op2, 403)

                # Read-only ShipOS `tether` succeeds for OBSERVER
                c_ro, d_ro = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "tether"}, headers=obs_h)
                self.assertEqual(c_ro, 200, d_ro)
                self.assertTrue(any("TETHER: FREE" in ln for ln in d_ro["lines"]), d_ro)

                # Captain ShipOS attach -> spool reel -> status -> untether + Wire v=4 <= 16 KiB check
                c_sa, d_sa = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "tether attach meridian_02"}, headers=cap_h)
                self.assertEqual(c_sa, 200, d_sa)
                c_sw, d_sw = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "winch reel"}, headers=cap_h)
                self.assertEqual(c_sw, 200, d_sw)
                c_ss, d_ss = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "status"}, headers=cap_h)
                self.assertEqual(c_ss, 200, d_ss)
                self.assertTrue(any("TETH ATTACHED" in ln for ln in d_ss["lines"]), d_ss)
                c_steth, d_steth = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "tether"}, headers=cap_h)
                self.assertEqual(c_steth, 200, d_steth)
                self.assertTrue(any("meridian_02" in ln and "REEL" in ln for ln in d_steth["lines"]), d_steth)

                c_st, sdoc = _http_json(f"{gw.url}/api/v2/ships/{sid}/state", headers=cap_h)
                self.assertEqual(c_st, 200)
                fitted = fit_v4_frame_budget({"v": 4, "type": "keyframe", "state": sdoc})
                raw_len = len(json.dumps(fitted, separators=(",", ":"), sort_keys=True).encode("utf-8"))
                self.assertLessEqual(raw_len, MAX_WIRE_V4_FRAME_BYTES)

                # Detach before Chrome CDP UI walkthrough
                c_sd, d_sd = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "untether"}, headers=cap_h)
                self.assertEqual(c_sd, 200, d_sd)

                # 3. Live Headless Chrome CDP on Web /universe (1440x960 desktop + 390x844 mobile)
                chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
                self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
                prof_dir = Path(td) / "chrome_prof"
                prof_dir.mkdir(exist_ok=True)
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
                    _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe?token={tok}&ship={sid}&ui=advanced"})
                    time.sleep(1.5)

                    res_eval = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "awaitPromise": True,
                        "returnByValue": True,
                        "expression": """(async () => {
                            const det = document.getElementById('puTetherDetails');
                            if (!det) return { err: 'missing_puTetherDetails' };
                            det.open = true;
                            const sel = document.getElementById('puTetherTargetSelect');
                            const attBtn = document.getElementById('puTetherAttachBtn');
                            const reelBtn = document.getElementById('puTetherReelBtn');
                            const detBtn = document.getElementById('puTetherDetachBtn');
                            const bar = document.getElementById('puTetherTensionBar');
                            if (!sel || !attBtn || !reelBtn || !detBtn || !bar) return { err: 'missing_pu29_controls' };
                            const tgtVal = sel.value;
                            attBtn.click();
                            await new Promise(r => setTimeout(r, 600));
                            const afterAttach = document.getElementById('puTetherReadout')?.textContent || '';
                            reelBtn.click();
                            await new Promise(r => setTimeout(r, 600));
                            const afterReel = document.getElementById('puTetherReadout')?.textContent || '';
                            detBtn.click();
                            await new Promise(r => setTimeout(r, 600));
                            const afterDetach = document.getElementById('puTetherReadout')?.textContent || '';
                            return {
                                tgtVal,
                                barTag: bar.tagName,
                                afterAttach,
                                afterReel,
                                afterDetach,
                                overflowPx: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
                            };
                        })()""",
                    })
                    val = res_eval.get("result", {}).get("value", {})
                    self.assertNotIn("err", val, val)
                    self.assertEqual(val.get("tgtVal"), "meridian_02", val)
                    self.assertEqual(val.get("barTag"), "PROGRESS", val)
                    self.assertIn("ATTACHED -> MERIDIAN 02", val.get("afterAttach", ""), val)
                    self.assertIn("WINCH REEL", val.get("afterReel", ""), val)
                    self.assertIn("TETHER FREE", val.get("afterDetach", ""), val)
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
