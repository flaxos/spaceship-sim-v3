"""PU-21 · Live Persistent Universe Combat, Custom Weapons/PDCs, Subsystem Damage & Physical Wreck Salvage (ADR-109)."""
from __future__ import annotations

import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from flight_lab.creation.registry import ContentRegistry
from flight_lab.hulls.schema import load_hull
from flight_lab.motion import add, norm, scale, sub
from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.trade import MINOR_PER_UNIT
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, encode_v4_frame, fit_v4_frame_budget


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return int(exc.code), json.loads(raw)
        except Exception:
            return int(exc.code), {"raw": raw}


def _cdp_eval(ws_url: str, expr: str, *, timeout: float = 15.0):
    """Minimal zero-dependency RFC-6455 CDP Runtime.evaluate helper."""
    import base64
    import hashlib
    import struct
    from urllib.parse import urlparse

    parsed = urlparse(ws_url)
    sock = socket.create_connection((parsed.hostname or "127.0.0.1", int(parsed.port or 80)), timeout=timeout)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        hs = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(hs.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("cdp_eof")
            buf += chunk
        buf = buf.split(b"\r\n\r\n", 1)[1]

        def _send(obj: dict) -> None:
            payload = json.dumps(obj).encode("utf-8")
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
            masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            sock.sendall(bytes(hdr) + masked)

        def _recv_msg() -> dict:
            nonlocal buf
            while True:
                while len(buf) < 2:
                    buf += sock.recv(8192)
                b0, b1 = buf[0], buf[1]
                ln = b1 & 0x7F
                idx = 2
                if ln == 126:
                    while len(buf) < 4:
                        buf += sock.recv(8192)
                    ln = struct.unpack("!H", buf[2:4])[0]
                    idx = 4
                elif ln == 127:
                    while len(buf) < 10:
                        buf += sock.recv(8192)
                    ln = struct.unpack("!Q", buf[2:10])[0]
                    idx = 10
                while len(buf) < idx + ln:
                    buf += sock.recv(16384)
                payload = buf[idx : idx + ln]
                buf = buf[idx + ln :]
                if (b0 & 0x0F) == 0x8:
                    raise RuntimeError("cdp_closed")
                if (b0 & 0x0F) == 0x1:
                    return json.loads(payload.decode("utf-8"))

        _send({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {"expression": expr, "awaitPromise": True, "returnByValue": True},
        })
        while True:
            msg = _recv_msg()
            if msg.get("id") == 1:
                if "error" in msg:
                    raise RuntimeError(f"cdp_error:{msg['error']}")
                res = msg.get("result", {}).get("result", {})
                if "exceptionDetails" in msg.get("result", {}):
                    raise RuntimeError(f"cdp_js_exception:{msg['result']['exceptionDetails']}")
                return res.get("value")
    finally:
        sock.close()


class Pu21LiveCombatAndSalvageTests(unittest.TestCase):
    def test_cs01_custom_corvette_vs_cs04_dark_pirate_fow_recoil_pdc_and_wreck_kill(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu21_cbt_") as td:
            td_path = Path(td)
            cdir = td_path / "content"
            with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                # Author a CS-01 custom combat corvette with custom railgun & PDC specs
                reg_cs = ContentRegistry(cdir)
                base_hull = dict(load_hull("corvette_escort"))
                base_hull["hull_id"] = "pu21_razorback"
                base_hull["name"] = "Razorback Custom Corvette"
                base_hull["weapon_mount"] = "TRACKING_GIMBAL"
                base_hull["weapon_gimbal_deg"] = 12.0
                base_hull["railgun_muzzle_mps"] = 7500.0
                base_hull["railgun_recoil_ns"] = 15000.0
                base_hull["railgun_damage"] = 0.45
                base_hull["railgun_cap_draw_mj"] = 2.0
                base_hull["railgun_waste_heat_mj"] = 4.5
                base_hull["railgun_ammo_cap"] = 18
                base_hull["torpedo_ammo_cap"] = 4
                base_hull["cm_ammo_cap"] = 6
                base_hull["pd_ammo_cap"] = 600
                reg_cs.save_item("hull", base_hull)

                db = td_path / "ceres_pu21.db"
                world, tokens = create_ceres_universe(db, seed=21, starter_drive="epstein_torch")
                try:
                    cap_id = tokens["accounts"]["captain"]["account_id"]
                    adm_id = tokens["accounts"]["admin"]["account_id"]

                    # Spawn custom CS-01 hull into live PU & undock it cleanly
                    sp_res = world.spawn_player_ship(
                        ship_id="razor_01",
                        hull_id="pu21_razorback",
                        station_id="ceres_low_depot",
                        drive_profile="epstein_torch",
                        owner_account_id=cap_id,
                    )
                    self.assertTrue(sp_res.get("ok"), sp_res)
                    world.runtime.dispatch({
                        "ship_id": "razor_01", "type": "claim", "seat": "helm",
                        "principal_id": cap_id, "session": f"{cap_id}:s1",
                    })
                    world.runtime.dispatch({
                        "ship_id": "razor_01", "type": "undock",
                        "principal_id": cap_id, "session": f"{cap_id}:s1",
                    })

                    # Verify custom CS-01 railgun parameters loaded onto live PU ShipActor!
                    rec_rz = world.runtime.registry.get("razor_01")
                    self.assertAlmostEqual(rec_rz.actor.systems.railgun_muzzle_mps, 7500.0, places=1)
                    self.assertAlmostEqual(rec_rz.actor.systems.railgun_recoil_ns, 15000.0, places=1)
                    self.assertEqual(rec_rz.actor.systems.railgun_ammo_cap, 18)

                    # 1. Spawn CS-04 dark pirate ambush 35 km away -> strict A21 FoW hides it completely!
                    st_dir, dir_out = world.director.spawn_entity(
                        {
                            "kind": "pirate_ambush",
                            "entity_id": "fang_dark_01",
                            "hull_id": "corvette_escort",
                            "placement_mode": "relative_ship",
                            "reference_ship_id": "razor_01",
                            "distance_km": 35.0,
                            "broadcast_transponder": False,
                            "hostile": True,
                        },
                        admin_principal_id=adm_id,
                    )
                    self.assertEqual(st_dir, 200, dir_out)
                    world.advance_by_seconds(1.0)
                    bv_35 = build_bridge_view(
                        account_id=cap_id, ship_id="razor_01",
                        runtime=world.runtime, auth=world.auth,
                        catalogue=world.catalogue, scheduler=world.scheduler,
                        combat=world.combat, trade=world.trade,
                    )
                    self.assertNotIn("fang_dark_01", [s["ship_id"] for s in bv_35["nearby_ships"]])
                    tgt_35 = world.runtime.dispatch({
                        "ship_id": "razor_01", "type": "select_target", "target_id": "fang_dark_01",
                        "principal_id": cap_id, "session": f"{cap_id}:s1",
                    })
                    self.assertEqual(tgt_35["status"], "denied")
                    self.assertEqual(tgt_35["reason"], "not_visible")

                    # 2. Bring dark pirate to 3.0 km ahead on +X; still dark until active LIDAR ping!
                    n_rz = world.scheduler.nodes["razor_01"]
                    n_fg = world.scheduler.nodes["fang_dark_01"]
                    n_rz.q_wxyz = (1.0, 0.0, 0.0, 0.0)
                    rec_rz.actor.motion.q = (1.0, 0.0, 0.0, 0.0)
                    n_fg.position_m = add(n_rz.position_m, (3_000.0, 0.0, 0.0))
                    n_fg.velocity_mps = tuple(n_rz.velocity_mps)
                    world.sync_ship_actors_from_nodes()

                    bv_pre = build_bridge_view(
                        account_id=cap_id, ship_id="razor_01",
                        runtime=world.runtime, auth=world.auth,
                        catalogue=world.catalogue, scheduler=world.scheduler,
                        combat=world.combat, trade=world.trade,
                    )
                    self.assertNotIn("fang_dark_01", [s["ship_id"] for s in bv_pre["nearby_ships"]])

                    # Set shared clock to 16x before active LIDAR ping -> combat hot auto-steps down to 1x!
                    world.runtime.clock.set_rate(16, 1, reason="uat_test_warp", update_requested=True)
                    ping_res = world.runtime.dispatch({
                        "ship_id": "razor_01", "type": "sensor_ping",
                        "principal_id": cap_id, "session": f"{cap_id}:s1",
                    })
                    self.assertEqual(ping_res["status"], "accepted", ping_res)
                    self.assertGreaterEqual(int(ping_res.get("detected_count", 0)), 1)
                    self.assertEqual(world.runtime.clock.rate_num, 1, "Active combat/ping must step clock down to 1x")

                    # Now pirate is revealed via LIDAR_PING and can be targeted!
                    bv_ping = build_bridge_view(
                        account_id=cap_id, ship_id="razor_01",
                        runtime=world.runtime, auth=world.auth,
                        catalogue=world.catalogue, scheduler=world.scheduler,
                        combat=world.combat, trade=world.trade,
                    )
                    near_map = {s["ship_id"]: s for s in bv_ping["nearby_ships"]}
                    self.assertIn("fang_dark_01", near_map)
                    self.assertTrue(near_map["fang_dark_01"].get("hostile"))
                    self.assertEqual(near_map["fang_dark_01"].get("detection"), "LIDAR_PING")
                    self.assertTrue(near_map["fang_dark_01"].get("transponder_dark"))

                    tgt_ok = world.runtime.dispatch({
                        "ship_id": "razor_01", "type": "select_target", "target_id": "fang_dark_01",
                        "principal_id": cap_id, "session": f"{cap_id}:s1",
                    })
                    self.assertEqual(tgt_ok["status"], "accepted", tgt_ok)

                    # 3. Fire custom CS-01 railgun -> verify exact Newton's 3rd law recoil, ammo, cap & heat!
                    v0 = tuple(n_rz.velocity_mps)
                    t0_k = float(n_rz.engineering.temp_k)
                    ammo0 = int(rec_rz.actor.systems.railgun_ammo)
                    cap0 = float(rec_rz.actor.systems.pd_capacitor_mj)
                    mass0 = float(n_rz.engineering.total_mass_kg)
                    fire_res = world.runtime.dispatch({
                        "ship_id": "razor_01", "type": "fire", "target_id": "fang_dark_01",
                        "target_subsystem": "reactor",
                        "principal_id": cap_id, "session": f"{cap_id}:s1",
                    })
                    self.assertEqual(fire_res["status"], "accepted", fire_res)
                    dv_actual = norm(sub(n_rz.velocity_mps, v0))
                    dv_expected = 15000.0 / mass0
                    self.assertAlmostEqual(dv_actual, dv_expected, delta=1e-4)
                    self.assertEqual(int(rec_rz.actor.systems.railgun_ammo), ammo0 - 1)
                    self.assertLess(float(rec_rz.actor.systems.pd_capacitor_mj), cap0)
                    self.assertGreater(float(n_rz.engineering.temp_k), t0_k)

                    # Advance 1.2 s so the 7,500 m/s slug traverses 3,000 m (~0.40 s) and impacts fang_dark_01!
                    world.advance_by_seconds(1.2)
                    self.assertLess(float(n_fg.engineering.hull_integrity), 1.0, "Railgun slug must damage target hull")

                    # 4. Verify Guided Torpedo + Countermeasure + Rotary PDC Interception (respecting blind arcs!)
                    pdc_on = world.runtime.dispatch({
                        "ship_id": "razor_01", "type": "set_pdc_mode", "mode": "INTERCEPT",
                        "principal_id": cap_id, "session": f"{cap_id}:s1",
                    })
                    self.assertEqual(pdc_on["status"], "accepted", pdc_on)
                    # Pirate fires a guided torpedo at razor_01 from 1.2 km on +X (enters 900 m PDC envelope cleanly)
                    n_fg.position_m = add(n_rz.position_m, (1_200.0, 0.0, 0.0))
                    n_fg.velocity_mps = tuple(n_rz.velocity_mps)
                    n_fg.q_wxyz = (0.0, 0.0, 0.0, 1.0)  # facing -X toward razor_01
                    torp_in = world.combat.launch_ordnance(
                        "fang_dark_01", principal_id="npc_director", session="npc_ai",
                        target_id="razor_01", ordnance_kind="torpedo", now_ns=int(world.runtime.clock.sim_time_ns),
                    )
                    self.assertTrue(torp_in.get("ok"), torp_in)
                    # Deploy countermeasure flare on razor_01 too
                    cm_res = world.runtime.dispatch({
                        "ship_id": "razor_01", "type": "launch_countermeasure",
                        "principal_id": cap_id, "session": f"{cap_id}:s1",
                    })
                    self.assertEqual(cm_res["status"], "accepted", cm_res)
                    self.assertGreater(len(world.combat.countermeasures), 0)

                    # Verify Wire v=4 frame budget strictly <= 16,384 B during hot combat!
                    sn_hot = world.auth.scoped_snapshot(cap_id, "razor_01")
                    sn_hot["bridge_view"] = build_bridge_view(
                        account_id=cap_id, ship_id="razor_01",
                        runtime=world.runtime, auth=world.auth,
                        catalogue=world.catalogue, scheduler=world.scheduler,
                        combat=world.combat, trade=world.trade,
                    )
                    fitted = fit_v4_frame_budget({"v": 4, "type": "snapshot", "ship_id": "razor_01", "snapshot": sn_hot})
                    raw_bytes = encode_v4_frame(fitted)
                    self.assertLessEqual(len(raw_bytes), MAX_WIRE_V4_FRAME_BYTES)

                    # Advance 4.0 s -> razor_01's 40mm PDC battery intercepts the incoming torpedo!
                    pd_before = int(rec_rz.actor.systems.pd_ammo)
                    world.advance_by_seconds(4.0)
                    self.assertLess(int(rec_rz.actor.systems.pd_ammo), pd_before, "PDC must spend finite ammo intercepting torpedo")

                    # 5. Finish off fang_dark_01 with railgun salvos -> permanent DESTROYED tombstone + orbiting WRECK!
                    for _ in range(5):
                        if n_fg.fidelity == "DESTROYED":
                            break
                        rec_rz.actor.policy.engage_cooldown_ticks = 0
                        rec_rz.actor.systems.pd_capacitor_mj = rec_rz.actor.systems.pd_capacitor_max_mj
                        n_fg.position_m = add(n_rz.position_m, (1_500.0, 0.0, 0.0))
                        n_fg.velocity_mps = tuple(n_rz.velocity_mps)
                        n_rz.q_wxyz = (1.0, 0.0, 0.0, 0.0)
                        rec_rz.actor.motion.q = (1.0, 0.0, 0.0, 0.0)
                        world.runtime.dispatch({
                            "ship_id": "razor_01", "type": "fire", "target_id": "fang_dark_01",
                            "target_subsystem": "reactor",
                            "principal_id": cap_id, "session": f"{cap_id}:s1",
                        })
                        world.advance_by_seconds(0.6)

                    self.assertEqual(n_fg.fidelity, "DESTROYED", "Lethal railgun hits must destroy target ship")
                    rec_fg = world.runtime.registry.get("fang_dark_01")
                    self.assertEqual(rec_fg.lifecycle, "DESTROYED")
                    wrecks = [r for r in world.runtime.registry.all_records() if r.kind == "WRECK" and r.manifest.get("origin_entity_id") == "fang_dark_01"]
                    self.assertEqual(len(wrecks), 1, "Destroying hostile ship must spawn exactly 1 orbiting WRECK")
                    self.assertGreater(float(wrecks[0].manifest.get("salvage_alloy_kg", 0.0)), 20.0)
                finally:
                    world.close()

    def test_physical_wreck_salvage_zero_sum_ledger_assist_and_sqlite_reload(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu21_salv_") as td:
            db = Path(td) / "ceres_salvage.db"
            world, tokens = create_ceres_universe(db, seed=22, starter_drive="epstein_torch", player_ships=3)
            cap_id = tokens["accounts"]["captain"]["account_id"]
            p2_id = tokens["accounts"]["pilot2"]["account_id"]
            try:
                # 1. Buy 100 kg of water_ice_kg into meridian_02 at Ceres Low Depot so its wreck drops real physical cargo!
                buy = world.trade.execute_trade(
                    ship_id="meridian_02",
                    principal_id=cap_id,
                    action="BUY",
                    commodity_id="water_ice_kg",
                    amount_kg=100.0,
                    immediate=True,
                )
                self.assertTrue(buy.get("ok"), buy)
                self.assertGreaterEqual(world.trade.recompute_ship_cargo_mass("meridian_02"), 99.9)

                # Undock hesper_01, meridian_02 (same owner) & kestrel_03 (pilot2 owner) & place near hesper_01
                for sid, pid in (("hesper_01", cap_id), ("meridian_02", cap_id), ("kestrel_03", p2_id)):
                    world.runtime.dispatch({"ship_id": sid, "type": "claim", "seat": "helm", "principal_id": pid, "session": f"{pid}:s1"})
                    world.runtime.dispatch({"ship_id": sid, "type": "undock", "principal_id": pid, "session": f"{pid}:s1"})
                n_h = world.scheduler.nodes["hesper_01"]
                n_m = world.scheduler.nodes["meridian_02"]
                n_k = world.scheduler.nodes["kestrel_03"]
                n_m.position_m = add(n_h.position_m, (400.0, 0.0, 0.0))
                n_m.velocity_mps = tuple(n_h.velocity_mps)
                n_k.position_m = add(n_h.position_m, (0.0, 400.0, 0.0))
                n_k.velocity_mps = tuple(n_h.velocity_mps)

                # 2. Verify D04 private co-op consent blocks BOTH same-owner friendly fire AND cross-player PvP unless pvp_enabled!
                ff_blk = world.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "fire", "target_id": "meridian_02",
                    "principal_id": cap_id, "session": f"{cap_id}:s1",
                })
                self.assertEqual(ff_blk["status"], "denied", ff_blk)
                self.assertEqual(ff_blk["reason"], "friendly_fire_blocked")
                pvp_blk = world.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "fire", "target_id": "kestrel_03",
                    "principal_id": cap_id, "session": f"{cap_id}:s1",
                })
                self.assertEqual(pvp_blk["status"], "denied", pvp_blk)
                self.assertEqual(pvp_blk["reason"], "pvp_disabled_consent_required")

                # Enable PvP consent -> lethal hit destroys meridian_02 into orbiting WRECK + LOST cargo lot!
                world.runtime.config["pvp_enabled"] = True
                for _ in range(4):
                    if n_m.fidelity == "DESTROYED":
                        break
                    world.combat.apply_combat_hit(
                        "meridian_02", damage=0.95, attacker_id="hesper_01",
                        weapon_label="Railgun slug", now_ns=int(world.runtime.clock.sim_time_ns),
                        preferred_subsystem="reactor",
                    )
                self.assertEqual(n_m.fidelity, "DESTROYED")
                wrecks = [r for r in world.runtime.registry.all_records() if r.kind == "WRECK" and r.manifest.get("origin_entity_id") == "meridian_02"]
                self.assertEqual(len(wrecks), 1)
                wid = wrecks[0].entity_id
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # 3. Salvage outside 120 m fails cleanly
                far_res = world.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "salvage_wreck", "wreck_id": wid,
                    "principal_id": cap_id, "session": f"{cap_id}:s1",
                })
                self.assertEqual(far_res["status"], "denied")
                self.assertEqual(far_res["reason"], "outside_salvage_range")

                # 4. Target WRECK & verify ALIGN_TARGET / KILL_VELOCITY local assist accepts orbiting WRECK!
                sel_w = world.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "select_target", "target_id": wid,
                    "principal_id": cap_id, "session": f"{cap_id}:s1",
                })
                self.assertEqual(sel_w["status"], "accepted", sel_w)
                ast_w = world.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "assist", "mode": "ALIGN_TARGET", "target_id": wid,
                    "principal_id": cap_id, "session": f"{cap_id}:s1",
                })
                self.assertEqual(ast_w["status"], "accepted", ast_w)
                world.runtime.dispatch({"ship_id": "hesper_01", "type": "abort_assist", "principal_id": cap_id, "session": f"{cap_id}:s1"})

                # 5. Move within 60 m at 8 m/s relative speed -> fails relative_speed_too_high
                w_pos = tuple(float(c) for c in wrecks[0].manifest["position_m"])
                w_vel = tuple(float(c) for c in wrecks[0].manifest["velocity_mps"])
                n_h.position_m = add(w_pos, (60.0, 0.0, 0.0))
                n_h.velocity_mps = add(w_vel, (8.0, 0.0, 0.0))
                fast_res = world.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "salvage_wreck", "wreck_id": wid,
                    "principal_id": cap_id, "session": f"{cap_id}:s1",
                })
                self.assertEqual(fast_res["status"], "denied")
                self.assertEqual(fast_res["reason"], "relative_speed_too_high")

                # 6. Match velocity (<= 2.0 m/s) & salvage -> recovers LOST cargo + finite alloy cleanly!
                n_h.velocity_mps = add(w_vel, (0.4, 0.0, 0.0))
                bv_ready = build_bridge_view(
                    account_id=cap_id, ship_id="hesper_01",
                    runtime=world.runtime, auth=world.auth,
                    catalogue=world.catalogue, scheduler=world.scheduler,
                    combat=world.combat, trade=world.trade,
                )
                self.assertTrue(any(w["wreck_id"] == wid and w["salvage_ready"] for w in bv_ready.get("nearby_wrecks", [])))

                salv_ok = world.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "salvage_wreck", "wreck_id": wid,
                    "principal_id": cap_id, "session": f"{cap_id}:s1",
                })
                self.assertEqual(salv_ok["status"], "accepted", salv_ok)
                self.assertGreater(float(salv_ok["recovered_kg"]), 120.0)
                c_mass = world.trade.recompute_ship_cargo_mass("hesper_01")
                self.assertAlmostEqual(c_mass, float(salv_ok["cargo_mass_kg"]), places=2)
                self.assertAlmostEqual(n_h.engineering.cargo_mass_kg, c_mass, places=2)
                led = world.trade.reconcile_ledger()
                self.assertTrue(led["ok"], led)
                self.assertEqual(int(world.trade.phantom_replenishments), 0)

                # 7. Second salvage on already-stripped wreck fails cleanly (no alloy duplication!)
                dup_res = world.runtime.dispatch({
                    "ship_id": "hesper_01", "type": "salvage_wreck", "wreck_id": wid,
                    "principal_id": cap_id, "session": f"{cap_id}:s1",
                })
                self.assertEqual(dup_res["status"], "denied", dup_res)
                self.assertEqual(dup_res["reason"], "wreck_already_stripped")

                # 8. Persist & reopen SQLite DB -> tombstone, wreck, recovered hold & zero-sum ledger survive!
                world.close(clean_shutdown=True)
                world2 = open_ceres_universe(db)
                try:
                    self.assertEqual(world2.scheduler.nodes["meridian_02"].fidelity, "DESTROYED")
                    self.assertIsNotNone(world2.runtime.registry.get(wid))
                    self.assertAlmostEqual(world2.trade.recompute_ship_cargo_mass("hesper_01"), c_mass, places=2)
                    led2 = world2.trade.reconcile_ledger()
                    self.assertTrue(led2["ok"], led2)
                    self.assertEqual(int(world2.trade.phantom_replenishments), 0)
                finally:
                    world2.close()
            finally:
                try:
                    world.store.close()
                except Exception:
                    pass

    def test_observer_rbac_denial_and_chrome_cdp_universe_combat_and_salvage_e2e(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome_bin, "Chrome/Chromium binary required for PU-21 Web E2E")

        td_ctx = tempfile.TemporaryDirectory(prefix="pu21_web_")
        td = Path(td_ctx.name)
        pu_port = _free_port()
        cdp_port = _free_port()
        pu_stop = threading.Event()
        pu_ready = threading.Event()
        pu_box: dict = {}

        def _run_pu() -> None:
            pu_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(pu_loop)
            w, toks = create_ceres_universe(td / "pu21_web.db", seed=23, starter_drive="epstein_torch")
            # Create an OBSERVER account granted OBSERVER on hesper_01
            inv = w.auth.create_invitation("acc_admin", target_role="MEMBER")
            obs = w.auth.redeem_invitation(inv["invite_code"], account_id="acc_obs", display_name="Bridge Observer")
            w.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")

            # Place hesper_01 undocked in free co-orbit right next to a salvageable wreck (45 m, 0.15 m/s rel)
            w.runtime.dispatch({"ship_id": "hesper_01", "type": "claim", "seat": "helm", "principal_id": "acc_captain", "session": "acc_captain:setup"})
            w.runtime.dispatch({"ship_id": "hesper_01", "type": "undock", "principal_id": "acc_captain", "session": "acc_captain:setup"})
            w.runtime.dispatch({"ship_id": "hesper_01", "type": "release", "seat": "helm", "principal_id": "acc_captain", "session": "acc_captain:setup"})
            n_h = w.scheduler.nodes["hesper_01"]
            st_sv = w.catalogue.station_state_bci("ceres_low_depot", 0)
            n_h.position_m = add(st_sv.position_m, (1_200.0, 0.0, 0.0))
            n_h.velocity_mps = tuple(st_sv.velocity_mps)
            w.sync_ship_actors_from_nodes()
            w_rec = w.runtime.spawn_entity(
                "wreck_demo_01",
                "WRECK",
                faction="pallas_syndicate",
                frame_id="BCI:ceres",
                manifest={
                    "origin_entity_id": "raider_demo_01",
                    "hull_id": "corvette_escort",
                    "primary_body_id": "ceres",
                    "position_m": [float(c) for c in add(n_h.position_m, (45.0, 0.0, 0.0))],
                    "velocity_mps": [float(c) for c in add(n_h.velocity_mps, (0.15, 0.0, 0.0))],
                    "epoch_ns": 0,
                    "dry_mass_kg": 1800.0,
                    "salvage_alloy_kg": 180.0,
                    "salvaged_alloy_kg": 0.0,
                },
            )
            pu_box["wreck_id"] = w_rec.entity_id
            pu_box["tokens"] = toks
            pu_box["obs_token"] = obs["token"]
            gw_p = PersistentApiGateway(
                w.runtime, w.store, w.auth, w.catalogue,
                bind_host="127.0.0.1", port=pu_port,
                recovery_mgr=w.recovery,
                planner_handler=w.autonomy.request_transfer_plans,
                autonomy_handler=w.autonomy,
                service_handler=w.services,
                comms_handler=w.comms,
                logistics_handler=w.logistics,
                combat_handler=w.combat,
                metrics_handler=w.collect_operational_metrics,
                director_handler=w.director,
            )

            async def _pump() -> None:
                while not pu_stop.is_set():
                    w.advance_by_seconds(1.0 / 60.0)
                    await asyncio.sleep(0.03)

            pu_loop.run_until_complete(gw_p.start())
            pu_box["pump"] = pu_loop.create_task(_pump())
            pu_ready.set()
            pu_loop.run_forever()
            try:
                pu_box["pump"].cancel()
                pu_loop.run_until_complete(gw_p.close())
            except Exception:
                pass
            w.close()
            pu_loop.close()

        pu_thread = threading.Thread(target=_run_pu, daemon=True)
        pu_thread.start()
        self.assertTrue(pu_ready.wait(6.0))

        cap_tok = pu_box["tokens"]["accounts"]["captain"]["token"]
        obs_tok = pu_box["obs_token"]

        # 1. Verify strict OBSERVER 403 RBAC across all PU-21 combat & salvage commands over HTTP!
        for ctype in ("fire", "launch_torpedo", "launch_countermeasure", "set_pdc_mode", "sensor_ping", "salvage_wreck"):
            st_c, body_c = _http_json(
                f"http://127.0.0.1:{pu_port}/api/v2/ships/hesper_01/commands",
                method="POST",
                body={"command": {"type": ctype, "mode": "INTERCEPT"}},
                headers={"Authorization": f"Bearer {obs_tok}"},
            )
            self.assertEqual(st_c, 403, f"OBSERVER must get 403 on {ctype}, got {st_c}: {body_c}")
            self.assertEqual(body_c.get("error"), "forbidden_role")

        # 2. Verify capabilities expose combat_weapons & wreck_salvage
        st_h, hello_b = _http_json(f"http://127.0.0.1:{pu_port}/api/v2/hello")
        self.assertEqual(st_h, 200)
        self.assertTrue(hello_b.get("server_capabilities", {}).get("combat_weapons"))
        self.assertTrue(hello_b.get("server_capabilities", {}).get("wreck_salvage"))

        # 3. Chrome CDP E2E on desktop (1440x960) & mobile (390x844)
        chrome_proc = subprocess.Popen(
            [
                chrome_bin,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                f"--remote-debugging-port={cdp_port}",
                "--window-size=1440,960",
                f"--user-data-dir={td / 'chrome_prof'}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = None
            for _ in range(60):
                try:
                    code, targets = _http_json(f"http://127.0.0.1:{cdp_port}/json")
                    if code == 200 and targets:
                        ws_url = targets[0]["webSocketDebuggerUrl"]
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            self.assertIsNotNone(ws_url, "Chrome CDP failed to start")

            pu_url = f"http://127.0.0.1:{pu_port}/universe#token={cap_tok}"
            _cdp_eval(ws_url, f"location.href = {json.dumps(pu_url)}; true;")
            time.sleep(1.5)

            out_e2e = _cdp_eval(
                ws_url,
                """(async () => {
                    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
                    let errs = [];
                    window.addEventListener('error', (e) => errs.push(String(e.message || e)));
                    for (let i = 0; i < 40; i++) {
                        if (document.getElementById('puFireRailBtn') && document.getElementById('puShipSelect')?.options?.length > 0) break;
                        await sleep(100);
                    }
                    const ovDesktop = document.documentElement.scrollWidth - window.innerWidth;
                    document.getElementById('puClaimHelmBtn')?.click();
                    await sleep(300);

                    const salvageBefore = document.getElementById('puSalvageWreckBtn')?.textContent || '';
                    document.getElementById('puSalvageWreckBtn')?.click();
                    await sleep(450);

                    document.getElementById('puSensorPingBtn')?.click();
                    await sleep(350);
                    document.getElementById('puFireRailBtn')?.click();
                    await sleep(350);
                    document.getElementById('puLaunchCmBtn')?.click();
                    await sleep(350);

                    const sel = document.getElementById('puPdcModeSelect');
                    sel.value = 'INTERCEPT';
                    sel.dispatchEvent(new Event('change', { bubbles: true }));
                    await sleep(350);

                    return {
                        ok: true,
                        ovDesktop,
                        pdcPill: document.getElementById('puPdcPill')?.textContent || '',
                        combatTxt: document.getElementById('puCombatReadout')?.textContent || '',
                        salvageBefore,
                        statusTxt: document.getElementById('puAdminMsg')?.textContent || '',
                        errs,
                    };
                })()""",
            )
            self.assertTrue(out_e2e.get("ok"), out_e2e)
            self.assertLessEqual(int(out_e2e.get("ovDesktop", 99)), 2, out_e2e)
            self.assertIn("INTERCEPT", out_e2e.get("pdcPill", ""), out_e2e)
            self.assertIn("PING", out_e2e.get("combatTxt", ""), out_e2e)
            self.assertEqual(out_e2e.get("errs"), [])

            # Verify server state reflected real ammo debit, PDC mode & wreck alloy salvage!
            st_s, ship_st = _http_json(
                f"http://127.0.0.1:{pu_port}/api/v2/ships/hesper_01/state",
                headers={"Authorization": f"Bearer {cap_tok}"},
            )
            self.assertEqual(st_s, 200)
            cbt = ship_st["bridge_view"]["combat"]
            self.assertEqual(cbt["pdc_mode"], "INTERCEPT")
            self.assertTrue(cbt["ping_active"])
            self.assertLess(int(cbt["railgun_ammo"]), int(cbt["railgun_ammo_cap"]))
            self.assertGreater(float(ship_st["cargo_summary"]["cargo_mass_kg"]), 100.0)

            # Check mobile viewport (390x844) overflow <= 2 px!
            ov_mob = _cdp_eval(
                ws_url,
                """(() => {
                    document.body.style.width = '390px';
                    document.documentElement.style.width = '390px';
                    const box = document.getElementById('puCombatBox');
                    const rect = box ? box.getBoundingClientRect() : null;
                    return { boxRight: rect ? rect.right : 0 };
                })()""",
            )
            self.assertLessEqual(float(ov_mob.get("boxRight", 999)), 394.0, ov_mob)
        finally:
            chrome_proc.terminate()
            try:
                chrome_proc.wait(timeout=3.0)
            except Exception:
                chrome_proc.kill()
            pu_stop.set()
            pu_thread.join(timeout=4.0)
            td_ctx.cleanup()


if __name__ == "__main__":
    unittest.main()
