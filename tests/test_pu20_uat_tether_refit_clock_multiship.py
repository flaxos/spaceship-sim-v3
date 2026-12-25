"""PU-20 UAT Fixes Verification Suite (ADR-094):
1. Realistic 1:1 scale-aware magnetic tether envelope (Mission 1 prospect_barge_01, salvage_job_01, heavy tug).
2. Ceres High Depot drive refit + 1-click FILL TANK (FULL) + Earth LEO Brachistochrone route.
3. Server capability advertisement (/hello & /universe) + 16x/64x/256x clock & armed-helm safety checks.
4. Multi-ship starter fleet (3 ships + pilot2), simultaneous multi-client WS sessions, live Admin
   POST /api/v2/admin/ships, CLI spawn-ship --ensure-starter-fleet, and live Chrome /universe E2E.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from flight_lab.scale_registry import resolve_contact_model_key, tether_attach_range_m
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_sol_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway, WS_MAGIC_GUID
from flight_lab.universe_cli import main as universe_cli_main
from tools.tactical_browser_smoke import chrome as cdp_chrome


def _find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


async def _http_req(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    token: str | None = None,
    body: dict | None = None,
) -> tuple[int, dict]:
    reader, writer = await asyncio.open_connection(host, port)
    try:
        payload = json.dumps(body).encode("utf-8") if body is not None else b""
        hdrs = [
            f"{method} {path} HTTP/1.1",
            f"Host: {host}:{port}",
            "Connection: close",
        ]
        if token:
            hdrs.append(f"Authorization: Bearer {token}")
        if body is not None:
            hdrs.append("Content-Type: application/json")
            hdrs.append(f"Content-Length: {len(payload)}")
        raw = ("\r\n".join(hdrs) + "\r\n\r\n").encode("latin1") + payload
        writer.write(raw)
        await writer.drain()
        resp = await asyncio.wait_for(reader.read(), timeout=15.0)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
    head, _, raw_body = resp.partition(b"\r\n\r\n")
    status_line = head.decode("latin1").split("\r\n", 1)[0]
    code = int(status_line.split(" ")[1])
    data = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    return code, data


def _ws_encode_client_text(text: str) -> bytes:
    payload = text.encode("utf-8")
    mask = os.urandom(4)
    n = len(payload)
    if n < 126:
        header = bytes([0x81, 0x80 | n])
    elif n < 65536:
        header = bytes([0x81, 0x80 | 126]) + n.to_bytes(2, "big")
    else:
        header = bytes([0x81, 0x80 | 127]) + n.to_bytes(8, "big")
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return header + mask + masked


async def _ws_read_server_text(reader: asyncio.StreamReader, timeout: float = 5.0) -> dict:
    hdr = await asyncio.wait_for(reader.readexactly(2), timeout=timeout)
    ln = hdr[1] & 0x7F
    if ln == 126:
        ln = int.from_bytes(await asyncio.wait_for(reader.readexactly(2), timeout=timeout), "big")
    elif ln == 127:
        ln = int.from_bytes(await asyncio.wait_for(reader.readexactly(8), timeout=timeout), "big")
    body = await asyncio.wait_for(reader.readexactly(ln), timeout=timeout)
    return json.loads(body.decode("utf-8"))


async def _ws_connect_and_subscribe(host: str, port: int, token: str, ship_id: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, dict]:
    reader, writer = await asyncio.open_connection(host, port)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    req = (
        f"GET /ws/v2/stream HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("latin1")
    writer.write(req)
    await writer.drain()
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
    expected_accept = base64.b64encode(hashlib.sha1((key + WS_MAGIC_GUID).encode("ascii")).digest()).decode("ascii")
    if expected_accept.encode("ascii") not in head:
        raise AssertionError(f"Bad WS upgrade header: {head!r}")

    hello = await _ws_read_server_text(reader)
    if hello.get("type") != "hello":
        raise AssertionError(f"Expected hello, got {hello}")
    writer.write(_ws_encode_client_text(json.dumps({"type": "auth", "token": token})))
    await writer.drain()
    auth_ok = await _ws_read_server_text(reader)
    if auth_ok.get("type") != "auth_ok":
        raise AssertionError(f"Expected auth_ok, got {auth_ok}")

    writer.write(_ws_encode_client_text(json.dumps({"type": "subscribe", "ship_id": ship_id})))
    await writer.drain()
    keyframe = await _ws_read_server_text(reader)
    return reader, writer, keyframe


class PU20UatFixesTests(unittest.TestCase):
    def test_tether_scale_aware_ranges_mission1_and_salvage(self) -> None:
        # 1. prospect_barge_01 resolves to compact 42m wreck_hulk (not 185m freighter_hull)
        self.assertEqual(resolve_contact_model_key("prospect_barge_01", {"kind": "salvage"}), "wreck_hulk")
        r_m1 = tether_attach_range_m("lab_courier", "prospect_barge_01", {"kind": "salvage"})
        self.assertGreaterEqual(r_m1, 85.0)
        self.assertLessEqual(r_m1, 95.0)

        # Heavy tug grappling a 185m cryo hauler (kind=ship in campaign_m03) gets exterior clearance (> 160 m)
        r_hauler = tether_attach_range_m("heavy_tug", "cryo_hauler_09", {"kind": "ship"})
        self.assertGreaterEqual(r_hauler, 160.0)

        def _cmd(sim: Simulation, seq: int, **fields) -> dict:
            msg = {"v": 2, "epoch": sim.epoch, "session": "p1", "seq": seq, "seen_tick": sim.tick}
            msg.update(fields)
            acks, _ = sim.step(commands=[("p1", msg)])
            return acks[0] if acks else {}

        # 2. Live Mission 1 simulation: grapple at 75m succeeds; 120m fails with scale-aware max_range_m
        sim = Simulation("campaign_m01", seed=42)
        _cmd(sim, 1, type="claim", seat="helm")
        barge = next(c for c in sim.contacts if c["id"] == "prospect_barge_01")
        bp = tuple(barge["position_m"])
        bv = tuple(barge["velocity_mps"])

        # Too far (120 m) -> denied with scale-aware max_range_m reported
        sim.primary_ship.motion.position = (bp[0] - 120.0, bp[1], bp[2])
        sim.primary_ship.motion.velocity = bv
        ack_far = _cmd(sim, 2, type="tether", action="attach", target_id="prospect_barge_01")
        self.assertEqual(ack_far.get("status"), "denied", ack_far)
        self.assertEqual(ack_far.get("reason"), "out_of_tether_range", ack_far)
        self.assertGreaterEqual(float(ack_far.get("max_range_m", 0.0)), 85.0)

        # Realistic 1:1 exterior standoff (75 m, 0.40 m/s relative) -> accepted!
        bp = tuple(barge["position_m"])
        bv = tuple(barge["velocity_mps"])
        sim.primary_ship.motion.position = (bp[0] - 75.0, bp[1], bp[2])
        sim.primary_ship.motion.velocity = (bv[0] + 0.40, bv[1], bv[2])
        ack_ok = _cmd(sim, 3, type="tether", action="attach", target_id="prospect_barge_01")
        self.assertEqual(ack_ok.get("status"), "accepted", ack_ok)
        self.assertEqual(sim.tether.state, "ATTACHED")
        self.assertEqual(sim.tether.target_id, "prospect_barge_01")
        self.assertGreater(sim.tether.max_rest_m, 100.0)

        # 3. Salvage Job 01: attach to freight_pod_08 at 75m succeeds cleanly
        sim_s = Simulation("salvage_job_01", seed=42)
        _cmd(sim_s, 1, type="claim", seat="helm")
        pod = next(c for c in sim_s.contacts if c["id"] == "freight_pod_08")
        pp = tuple(pod["position_m"])
        pv = tuple(pod["velocity_mps"])
        sim_s.primary_ship.motion.position = (pp[0] - 75.0, pp[1], pp[2])
        sim_s.primary_ship.motion.velocity = pv
        ack_s = _cmd(sim_s, 2, type="tether", action="attach", target_id="freight_pod_08")
        self.assertEqual(ack_s.get("status"), "accepted", ack_s)
        self.assertEqual(sim_s.tether.state, "ATTACHED")

        # 4. Ship-to-ship friendly tow (fleet_coop_01: mule_tug towing vanguard): attach at 95m succeeds
        sim_r = Simulation("fleet_coop_01", seed=42)
        _cmd(sim_r, 1, type="select_ship", ship_id="mule_tug")
        _cmd(sim_r, 2, type="claim", seat="helm")
        tug = sim_r.ships["mule_tug"]
        vanguard = sim_r.ships["vanguard"]
        tp = tuple(vanguard.motion.position)
        tv = tuple(vanguard.motion.velocity)
        tug.motion.position = (tp[0] - 95.0, tp[1], tp[2])
        tug.motion.velocity = tv
        ack_r = _cmd(sim_r, 3, type="tether", action="attach", target_id="vanguard")
        self.assertEqual(ack_r.get("status"), "accepted", ack_r)
        self.assertEqual(tug.tether.state, "ATTACHED")

    def test_ceres_high_depot_refit_full_tank_and_earth_leo_transfer(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                db_path = Path(td) / "ceres_high_refit.db"
                w, tokens = create_sol_universe(db_path, npc_count=0, starter_drive="ceres_courier_ntr")
                w.runtime.start()
                # Place hesper_01 docked at ceres_high_depot with 565 kg fuel (exact UAT scenario)
                node = w.scheduler.nodes["hesper_01"]
                st_hi = w.catalogue.stations["ceres_high_depot"]
                st_pose = w.catalogue.port_state_bci("ceres_high_depot", st_hi.ports[0].berth_id, w.runtime.clock.sim_time_ns)
                node.docked_station_id = "ceres_high_depot"
                node.docked_berth_id = st_hi.ports[0].berth_id
                node.position_m = st_pose.position_m
                node.velocity_mps = st_pose.velocity_mps
                node.engineering.main_fuel_kg = 565.0
                w.sync_ship_actors_from_nodes(ship_ids={"hesper_01"})
                w.persist(clean_shutdown=False, create_checkpoint=False)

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
                    service_handler=w.services,
                    comms_handler=w.comms,
                    logistics_handler=w.logistics,
                    metrics_handler=w.collect_operational_metrics,
                    advance_milestone_handler=w.advance_to_milestone,
                    on_admin_wipe=w.wipe_and_reinitialize,
                    on_admin_spawn_ship=w.spawn_player_ship,
                )
                host, port = await gw.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                try:
                    # 1. Refit NTR -> Epstein Torch at ceres_high_depot
                    rc_refit, d_refit = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/services",
                        token=cap_tok,
                        body={"service": "refit_drive", "drive_profile": "epstein_torch", "command_id": "pu20-refit-hi"},
                    )
                    self.assertEqual(rc_refit, 200, d_refit)
                    self.assertTrue(d_refit["ok"])
                    self.assertAlmostEqual(float(d_refit["ship_main_fuel_cap_kg"]), 2800.0, places=1)
                    self.assertAlmostEqual(float(d_refit["ship_main_fuel_kg"]), 565.0, places=1)

                    # 2. 1-click FILL TANK (FULL) -> tops up 565 -> 2800 kg using finite ceres_high_depot stock
                    stk_before = float(w.services.station_services("ceres_high_depot")["stock"]["main_fuel_kg"])
                    rc_fill, d_fill = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/services",
                        token=cap_tok,
                        body={"service": "refuel_main", "amount_kg": 10000.0},
                    )
                    self.assertEqual(rc_fill, 200, d_fill)
                    self.assertAlmostEqual(float(d_fill["transferred_kg"]), 2235.0, places=1)
                    self.assertAlmostEqual(float(d_fill["ship_main_fuel_kg"]), 2800.0, places=1)
                    self.assertAlmostEqual(
                        float(w.services.station_services("ceres_high_depot")["stock"]["main_fuel_kg"]),
                        stk_before - 2235.0,
                        places=1,
                    )

                    # 3. Plot Ceres High Depot -> Earth LEO Gateway Brachistochrone route
                    rc_plan, d_plan = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/plans",
                        token=cap_tok,
                        body={"dest_station_id": "earth_leo_gateway", "arrival_mode": "DOCK"},
                    )
                    self.assertEqual(rc_plan, 200, d_plan)
                    cands = d_plan.get("candidates", [])
                    self.assertGreaterEqual(len(cands), 4)
                    bal = next(c for c in cands if c["profile_name"] == "BALANCED")
                    self.assertEqual(bal["transfer_kind"], "BRACHISTOCHRONE")
                    self.assertLess(float(bal["tof_s"]) / 86400.0, 15.0)
                    self.assertLess(float(bal["estimated_propellant_kg"]), 2800.0)
                finally:
                    await gw.close()
                    w.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_server_capabilities_and_16x_64x_256x_clock_gating(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                db_path = Path(td) / "caps_clock.db"
                w, tokens = create_sol_universe(db_path, npc_count=0, starter_drive="epstein_torch")
                w.runtime.start()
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
                    service_handler=w.services,
                    comms_handler=w.comms,
                    logistics_handler=w.logistics,
                    metrics_handler=w.collect_operational_metrics,
                    advance_milestone_handler=w.advance_to_milestone,
                    on_admin_wipe=w.wipe_and_reinitialize,
                    on_admin_spawn_ship=w.spawn_player_ship,
                )
                host, port = await gw.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                adm_tok = tokens["accounts"]["admin"]["token"]
                try:
                    # Unauthenticated /hello & authenticated /universe advertise PU-20 capabilities
                    rc_h, d_h = await _http_req(host, port, "GET", "/api/v2/hello")
                    self.assertEqual(rc_h, 200)
                    caps_h = d_h.get("server_capabilities", {})
                    b_str = str(caps_h.get("server_build", ""))
                    self.assertRegex(b_str, r"^pu-\d+$")
                    self.assertGreaterEqual(int(b_str.split("-", 1)[1]), 20)
                    self.assertTrue(caps_h.get("epstein_torch"))
                    self.assertTrue(caps_h.get("refit_drive"))
                    self.assertTrue(caps_h.get("admin_spawn_ship"))
                    for r in (16, 64, 256):
                        self.assertIn(r, caps_h.get("allowed_rates", []))

                    rc_u, d_u = await _http_req(host, port, "GET", "/api/v2/universe", token=cap_tok)
                    self.assertEqual(rc_u, 200)
                    self.assertEqual(d_u.get("server_capabilities"), caps_h)

                    # Admin can switch to 16x, 64x, 256x cleanly when no ship has armed manual helm
                    for rate in (16, 64, 256, 1):
                        rc_c, d_c = await _http_req(
                            host, port, "POST", "/api/v2/admin/clock",
                            token=adm_tok,
                            body={"action": "resume", "rate_num": rate, "rate_den": 1},
                        )
                        self.assertEqual(rc_c, 200, d_c)
                        self.assertEqual(int(d_c["clock"]["rate"]["num"]), rate)

                    # Non-admin denied with 403 admin_required
                    rc_nc, d_nc = await _http_req(
                        host, port, "POST", "/api/v2/admin/clock",
                        token=cap_tok,
                        body={"action": "resume", "rate_num": 16, "rate_den": 1},
                    )
                    self.assertEqual(rc_nc, 403)
                    self.assertEqual(d_nc.get("error"), "admin_required")

                    # Armed manual helm (via real claim + arm commands) blocks >4x with 409 unsafe_rate_manual_or_hazard_active
                    rc_cl, d_cl = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/commands",
                        token=cap_tok,
                        body={"command_id": "pu20-claim", "session": "acc_captain:test", "command": {"type": "claim", "seat": "helm"}},
                    )
                    self.assertEqual(rc_cl, 200, d_cl)
                    rc_ar, d_ar = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/commands",
                        token=cap_tok,
                        body={"command_id": "pu20-arm", "session": "acc_captain:test", "command": {"type": "arm", "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}},
                    )
                    self.assertEqual(rc_ar, 200, d_ar)
                    rc_arm, d_arm = await _http_req(
                        host, port, "POST", "/api/v2/admin/clock",
                        token=adm_tok,
                        body={"action": "resume", "rate_num": 16, "rate_den": 1},
                    )
                    self.assertEqual(rc_arm, 400, d_arm)
                    self.assertEqual(d_arm.get("reason"), "unsafe_rate_manual_or_hazard_active")
                finally:
                    await gw.close()
                    w.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_multi_ship_starter_fleet_live_admin_spawn_cli_upgrade_and_multi_ws(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                # A. Fresh 3-ship Sol universe + simultaneous 3-client WS sessions + live Admin spawn
                db3 = Path(td) / "sol_3ship.db"
                w, tokens = create_sol_universe(db3, npc_count=0, starter_drive="epstein_torch", player_ships=3)
                w.runtime.start()
                self.assertEqual(set(tokens["player_ships"]), {"hesper_01", "meridian_02", "kestrel_03"})
                self.assertIn("pilot2", tokens["accounts"])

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
                    service_handler=w.services,
                    comms_handler=w.comms,
                    logistics_handler=w.logistics,
                    metrics_handler=w.collect_operational_metrics,
                    advance_milestone_handler=w.advance_to_milestone,
                    on_admin_wipe=w.wipe_and_reinitialize,
                    on_admin_spawn_ship=w.spawn_player_ship,
                )
                host, port = await gw.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                crew_tok = tokens["accounts"]["crew"]["token"]
                p2_tok = tokens["accounts"]["pilot2"]["token"]
                adm_tok = tokens["accounts"]["admin"]["token"]
                ws_writers: list[asyncio.StreamWriter] = []
                try:
                    # 1. Each player role sees all 3 controllable starter ships
                    for tok in (cap_tok, crew_tok, p2_tok):
                        rc_s, d_s = await _http_req(host, port, "GET", "/api/v2/ships", token=tok)
                        self.assertEqual(rc_s, 200)
                        sids = [s["ship_id"] for s in d_s["ships"] if s.get("controllable")]
                        self.assertEqual(set(sids), {"hesper_01", "meridian_02", "kestrel_03"})

                    # 2. Three simultaneous WebSocket clients on 3 distinct ships!
                    _, w1, kf1 = await _ws_connect_and_subscribe(host, port, cap_tok, "hesper_01")
                    ws_writers.append(w1)
                    _, w2, kf2 = await _ws_connect_and_subscribe(host, port, crew_tok, "meridian_02")
                    ws_writers.append(w2)
                    _, w3, kf3 = await _ws_connect_and_subscribe(host, port, p2_tok, "kestrel_03")
                    ws_writers.append(w3)
                    self.assertEqual(kf1["type"], "keyframe")
                    self.assertEqual(kf1["state"]["ship_id"], "hesper_01")
                    self.assertEqual(kf2["type"], "keyframe")
                    self.assertEqual(kf2["state"]["ship_id"], "meridian_02")
                    self.assertEqual(kf3["type"], "keyframe")
                    self.assertEqual(kf3["state"]["ship_id"], "kestrel_03")

                    # 3. Non-admin cannot spawn ships (403)
                    rc_forb, d_forb = await _http_req(
                        host, port, "POST", "/api/v2/admin/ships",
                        token=cap_tok,
                        body={"hull_id": "heavy_tug", "station_id": "ceres_high_depot"},
                    )
                    self.assertEqual(rc_forb, 403, d_forb)

                    # 4. Admin live-spawns a 4th ship without wiping
                    rc_sp, d_sp = await _http_req(
                        host, port, "POST", "/api/v2/admin/ships",
                        token=adm_tok,
                        body={"hull_id": "heavy_tug", "station_id": "ceres_high_depot", "drive_profile": "epstein_torch"},
                    )
                    self.assertEqual(rc_sp, 200, d_sp)
                    self.assertTrue(d_sp["ok"])
                    new_sid = d_sp["ship_id"]
                    self.assertEqual(d_sp["hull_id"], "heavy_tug")
                    self.assertEqual(d_sp["station_id"], "ceres_high_depot")
                    self.assertAlmostEqual(float(d_sp["main_fuel_kg"]), 2800.0, places=1)

                    rc_s4, d_s4 = await _http_req(host, port, "GET", "/api/v2/ships", token=p2_tok)
                    self.assertEqual(rc_s4, 200)
                    self.assertIn(new_sid, [s["ship_id"] for s in d_s4["ships"] if s.get("controllable")])
                finally:
                    for wr in ws_writers:
                        wr.close()
                        try:
                            await wr.wait_closed()
                        except Exception:
                            pass
                    await gw.close()
                    w.close(clean_shutdown=True)

                # Verify 4th ship survived clean persistence reopen
                w_re = open_ceres_universe(db3)
                try:
                    self.assertIsNotNone(w_re.runtime.registry.get(new_sid))
                    self.assertIn(new_sid, w_re.scheduler.nodes)
                    self.assertEqual(w_re.scheduler.nodes[new_sid].profile.profile_id, "epstein_torch")
                finally:
                    w_re.close(clean_shutdown=True)

                # B. Existing 1-ship legacy DB upgraded in-place via CLI spawn-ship --ensure-starter-fleet (no wipe!)
                db1 = Path(td) / "legacy_1ship.db"
                tok1 = Path(td) / "legacy_tokens.json"
                w1_old, t1_old = create_sol_universe(db1, npc_count=0, starter_drive="epstein_torch", player_ships=1)
                w1_old.close(clean_shutdown=True)
                tok1.write_text(json.dumps(t1_old, indent=2), encoding="utf-8")
                self.assertNotIn("pilot2", t1_old["accounts"])

                rc_cli = universe_cli_main([
                    "spawn-ship",
                    "--db", str(db1),
                    "--tokens", str(tok1),
                    "--ensure-starter-fleet",
                    "--drive", "epstein_torch",
                ])
                self.assertEqual(rc_cli, 0)
                t1_updated = json.loads(tok1.read_text(encoding="utf-8"))
                self.assertIn("pilot2", t1_updated["accounts"])
                self.assertEqual(set(t1_updated["player_ships"]), {"hesper_01", "meridian_02", "kestrel_03"})

                w1_check = open_ceres_universe(db1)
                try:
                    self.assertIn("meridian_02", w1_check.scheduler.nodes)
                    self.assertIn("kestrel_03", w1_check.scheduler.nodes)
                finally:
                    w1_check.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_live_web_universe_fill_tank_and_boss_mode_spawn(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not available")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                db_path = Path(td) / "pu20_web.db"
                w, tokens = create_sol_universe(db_path, npc_count=0, starter_drive="epstein_torch", player_ships=2)
                w.runtime.start()
                # Dock hesper_01 at ceres_high_depot with 565 kg fuel to verify 1-click FILL TANK (FULL)
                node = w.scheduler.nodes["hesper_01"]
                st_hi = w.catalogue.stations["ceres_high_depot"]
                st_pose = w.catalogue.port_state_bci("ceres_high_depot", st_hi.ports[0].berth_id, w.runtime.clock.sim_time_ns)
                node.docked_station_id = "ceres_high_depot"
                node.docked_berth_id = st_hi.ports[0].berth_id
                node.position_m = st_pose.position_m
                node.velocity_mps = st_pose.velocity_mps
                node.engineering.main_fuel_kg = 565.0
                w.sync_ship_actors_from_nodes(ship_ids={"hesper_01"})
                w.persist(clean_shutdown=False, create_checkpoint=False)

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
                    service_handler=w.services,
                    comms_handler=w.comms,
                    logistics_handler=w.logistics,
                    metrics_handler=w.collect_operational_metrics,
                    advance_milestone_handler=w.advance_to_milestone,
                    on_admin_wipe=w.wipe_and_reinitialize,
                    on_admin_spawn_ship=w.spawn_player_ship,
                )
                host, port = await gw.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                adm_tok = tokens["accounts"]["admin"]["token"]
                url_cap = f"http://{host}:{port}/universe#token={cap_tok}&admin_token={adm_tok}&ship=hesper_01"
                url_adm = f"http://{host}:{port}/universe#token={adm_tok}&admin_token={adm_tok}"
                try:
                    async with cdp_chrome(chrome_bin, Path(td), "pu20-web") as browser:
                        await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                        await browser.navigate(url_cap)
                        await browser.wait(
                            "document.getElementById('puRefuelFullBtn') && !document.getElementById('puRefuelFullBtn').disabled",
                            "FILL TANK (FULL) ready",
                            timeout=12.0,
                        )
                        # Verify no false stale-server warning on PU-20 server
                        stale_hidden = await browser.evaluate("Boolean(document.getElementById('puAuthAlert').hidden)")
                        self.assertTrue(stale_hidden)

                        # 1. Click FILL TANK (FULL) -> tops up 565 -> 2800 kg in 1 click!
                        await browser.evaluate("document.getElementById('puRefuelFullBtn').click()")
                        await browser.wait(
                            "document.getElementById('puAdminMsg') && document.getElementById('puAdminMsg').textContent.includes('2800')",
                            "full tank toast",
                            timeout=8.0,
                        )
                        self.assertAlmostEqual(float(w.scheduler.nodes["hesper_01"].engineering.main_fuel_kg), 2800.0, places=1)

                        # 2. Switch to ADMIN Boss Mode and spawn an extra ship live without wiping
                        await browser.navigate(url_adm)
                        await browser.wait(
                            "document.getElementById('puAdminWipeBox') && !document.getElementById('puAdminWipeBox').hidden && Boolean(document.getElementById('puSpawnShipBtn'))",
                            "Boss Mode spawn box visible",
                            timeout=12.0,
                        )
                        await browser.evaluate("""(() => {
                            document.getElementById('puSpawnHullSelect').value = 'kestrel_recon';
                            document.getElementById('puSpawnStationSelect').value = 'ceres_high_depot';
                            document.getElementById('puSpawnDriveSelect').value = 'epstein_torch';
                            document.getElementById('puSpawnShipBtn').click();
                        })()""")
                        await browser.wait(
                            "document.getElementById('puAdminMsg') && document.getElementById('puAdminMsg').textContent.includes('SPAWNED')",
                            "spawn toast",
                            timeout=8.0,
                        )

                        # 3. Return to Captain -> #puShipSelect lists >= 3 controllable ships + 0 overlaps @ 1440 & 390
                        await browser.navigate(url_cap)
                        await browser.wait(
                            "document.getElementById('puShipSelect') && document.getElementById('puShipSelect').options.length >= 3",
                            "ship dropdown updated to 3+ ships",
                            timeout=12.0,
                        )
                        for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                            await browser.call("Emulation.setDeviceMetricsOverride", width=vw, height=vh, deviceScaleFactor=1, mobile=mob)
                            await browser.evaluate("window.dispatchEvent(new Event('resize'))")
                            await asyncio.sleep(0.25)
                            chk = await browser.evaluate("""(() => {
                                const boxes = window.__puCanvasLabelBoxes || [];
                                let overlaps = 0;
                                for (let i = 0; i < boxes.length; i++) {
                                    for (let j = i + 1; j < boxes.length; j++) {
                                        const a = boxes[i], b = boxes[j];
                                        if (a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y) overlaps++;
                                    }
                                }
                                return {
                                    overlaps,
                                    overflowX: document.documentElement.scrollWidth - window.innerWidth,
                                    shipCount: document.getElementById('puShipSelect').options.length,
                                };
                            })()""")
                            self.assertEqual(chk["overlaps"], 0, (vw, chk))
                            self.assertLessEqual(chk["overflowX"], 2, (vw, chk))
                            self.assertGreaterEqual(chk["shipCount"], 3, chk)
                finally:
                    await gw.close()
                    w.close(clean_shutdown=True)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
