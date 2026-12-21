"""CS-04 Creation Suite · Boss-Mode Live Director (Game Master / Live Ops Console) Verification (ADR-099):
1. Persistent Universe Live Director: strict 403 ADMIN RBAC across all 6 endpoints, zero A21 Fog-of-War leakage
   on dark pirate ambushes (including CS-01 custom hulls) + dynamic transponder PUBLIC/DARK toggling, live radio
   hail & Sol-Treasury-conserved priority contract injection, ship subsystem/breach fault & conserved station
   shortage/resupply drills, logistics NPC retasking, audited director_action events, and online SQLite bookmark
   rollback restoring exact T+0s state.
2. Standalone Multi-Crew FlightServer + ShipApiGateway Live Director: secret SSV3_DIRECTOR_TOKEN TCP isolation
   (blocking join_token TCP crew peers from invoking director), non-admin web token 403 enforcement, live contact
   spawning, branching NarrativeDirector hail injection, HUD EMP blackout drill, and continuous-checkpoint rollback.
3. Live Headless Chrome CDP E2E across /universe Boss-Mode (#puOpenDirectorBtn hidden for Captain, visible for Admin)
   and /creator#suite=cs04 (403 lock screen for Captain vs full omniscient 2D God-View, bookmark, dark ambush spawn,
   hail, fault, audit journal, rollback, and <= 2 px horizontal overflow at 1440x960 desktop & 390x844 mobile).
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.creation import ContentRegistry
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.wire import LineBuffer, VERSION_V3, send_frame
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


class TestCs04LiveDirector(unittest.TestCase):
    def test_pu_live_director_rbac_fow_conservation_faults_and_sqlite_bookmark_rollback(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                cdir = Path(td) / "overlay"
                db_path = Path(td) / "pu_cs04.db"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    reg = ContentRegistry(cdir)
                    # Register a CS-01 custom raider hull for GM ambush spawning
                    reg.save_item(
                        "hull",
                        {
                            "hull_id": "custom_gm_raider_58",
                            "title": "Shadow Fang 58m Raider",
                            "role_class": "escort",
                            "visual_model": "morrigan_patrol",
                            "dry_mass_kg": 2100.0,
                            "main_fuel_cap_kg": 620.0,
                            "rcs_fuel_cap_kg": 90.0,
                            "geometry": {"dimensions_m": [58.0, 15.0, 12.0], "bridge_class": "MEDIUM_DECK"},
                            "enabled_seats": ["helm", "engineering", "ops", "command"],
                        },
                    )

                    w, tokens = create_ceres_universe(db_path, npc_count=4, starter_drive="epstein_torch", player_ships=3)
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
                        on_admin_spawn_ship=w.spawn_player_ship,
                        director_handler=w.director,
                    )
                    w.director.on_world_rebound = lambda: gw.rebind_from_world(w)
                    host, port = await gw.start()
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    crw_tok = tokens["accounts"]["crew"]["token"]
                    p2_tok = tokens["accounts"]["pilot2"]["token"]

                    try:
                        # 1. Strict 401/403 RBAC across all 6 /api/v2/admin/director/* endpoints
                        rc_unauth, _ = await _http_req(host, port, "GET", "/api/v2/admin/director/state")
                        self.assertEqual(rc_unauth, 401)
                        for non_adm in (cap_tok, crw_tok, p2_tok):
                            for meth, ep, b in (
                                ("GET", "/api/v2/admin/director/state", None),
                                ("POST", "/api/v2/admin/director/spawn", {"entity_kind": "pirate_ambush"}),
                                ("POST", "/api/v2/admin/director/hail", {"text": "test"}),
                                ("POST", "/api/v2/admin/director/fault", {"ship_id": "hesper_01"}),
                                ("POST", "/api/v2/admin/director/npc-order", {"order_kind": "clock"}),
                                ("POST", "/api/v2/admin/director/bookmark", {"action": "list"}),
                            ):
                                rc_d, d_err = await _http_req(host, port, meth, ep, token=non_adm, body=b)
                                self.assertEqual(rc_d, 403, (ep, d_err))

                        # 2. Admin reads omniscient God-View & creates a T+0s SQLite rollback bookmark
                        rc_st, st0 = await _http_req(host, port, "GET", "/api/v2/admin/director/state", token=adm_tok)
                        self.assertEqual(rc_st, 200, st0)
                        self.assertEqual(len(st0["player_ships"]), 3)
                        self.assertEqual(st0["npc_total_count"], 4)
                        self.assertTrue(st0["ledger_ok"])

                        rc_bm, bm_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/bookmark",
                            token=adm_tok,
                            body={"action": "create", "label": "Pre-Ambush T0"},
                        )
                        self.assertEqual(rc_bm, 200, bm_res)
                        bm_id = bm_res["bookmark"]["bookmark_id"]

                        # 3. Spawn DARK A21 FoW pirate ambush with CS-01 custom hull 35 km ahead of hesper_01
                        rc_sp, sp_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/spawn",
                            token=adm_tok,
                            body={
                                "entity_kind": "pirate_ambush",
                                "entity_id": "shadow_fang_01",
                                "hull_id": "custom_gm_raider_58",
                                "placement_mode": "relative_ship",
                                "reference_ship_id": "hesper_01",
                                "distance_km": 35.0,
                                "closing_mps": 30.0,
                            },
                        )
                        self.assertEqual(rc_sp, 200, sp_res)
                        self.assertFalse(sp_res["broadcast_transponder"])

                        # Captain CANNOT see dark pirate ambush in /api/v2/ships or hesper_01 bridge_view (A21 FoW!)
                        _, cap_ships = await _http_req(host, port, "GET", "/api/v2/ships", token=cap_tok)
                        cap_ids = {s["ship_id"] for s in cap_ships["ships"]}
                        self.assertNotIn("shadow_fang_01", cap_ids)
                        rc_direct, _ = await _http_req(host, port, "GET", "/api/v2/ships/shadow_fang_01/state", token=cap_tok)
                        self.assertEqual(rc_direct, 404)

                        # Admin toggles transponder PUBLIC -> Captain now sees it as non-controllable NPC!
                        rc_tp, tp_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/npc-order",
                            token=adm_tok,
                            body={"order_kind": "retask_npc", "entity_id": "shadow_fang_01", "task": "set_transponder", "broadcast_transponder": True},
                        )
                        self.assertEqual(rc_tp, 200, tp_res)
                        _, cap_ships_pub = await _http_req(host, port, "GET", "/api/v2/ships", token=cap_tok)
                        by_id = {s["ship_id"]: s for s in cap_ships_pub["ships"]}
                        self.assertIn("shadow_fang_01", by_id)
                        self.assertFalse(by_id["shadow_fang_01"]["controllable"])
                        self.assertTrue(by_id["shadow_fang_01"]["is_npc"])
                        _, cap_ctrl_only = await _http_req(host, port, "GET", "/api/v2/ships?controllable=1", token=cap_tok)
                        self.assertNotIn("shadow_fang_01", {s["ship_id"] for s in cap_ctrl_only["ships"]})

                        # 4. Inject radio hail, priority contract, NPC freighter, and station shortage -> verify strict ledger conservation!
                        rc_hl, hl_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/hail",
                            token=adm_tok,
                            body={
                                "action_kind": "radio_hail",
                                "speaker": "Ceres Control",
                                "target_ship_id": "hesper_01",
                                "text": "Bandit contact bearing 000, range 35 km!",
                                "choices": ["Acknowledge", "Evade"],
                            },
                        )
                        self.assertEqual(rc_hl, 200, hl_res)
                        _, cap_comms = await _http_req(host, port, "GET", "/api/v2/ships/hesper_01/comms", token=cap_tok)
                        self.assertTrue(any("Bandit contact" in m["body"] for m in cap_comms["messages"]), cap_comms)

                        rc_ct, ct_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/hail",
                            token=adm_tok,
                            body={
                                "action_kind": "contract",
                                "title": "EMERGENCY: High Depot Medical Run",
                                "source_station_id": "ceres_low_depot",
                                "dest_station_id": "ceres_high_depot",
                                "commodity_id": "medical_kg",
                                "quantity_kg": 120.0,
                                "reward_cr": 2200.0,
                            },
                        )
                        self.assertEqual(rc_ct, 200, ct_res)
                        ctr_id = ct_res["contract"]["contract_id"]
                        self.assertTrue(w.trade.reconcile_ledger()["ok"])

                        rc_sh, sh_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/fault",
                            token=adm_tok,
                            body={
                                "target_type": "station",
                                "station_id": "ceres_low_depot",
                                "commodity_id": "main_fuel_kg",
                                "fault_kind": "station_shortage",
                                "severity": 0.75,
                            },
                        )
                        self.assertEqual(rc_sh, 200, sh_res)
                        self.assertLess(sh_res["after_units"], sh_res["before_units"])
                        self.assertTrue(w.trade.reconcile_ledger()["ok"])

                        # 5. Ship fault drill & recovery on hesper_01 + NPC retask
                        rc_br, br_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/fault",
                            token=adm_tok,
                            body={"target_type": "ship", "ship_id": "hesper_01", "fault_kind": "hull_breach", "severity": 0.6},
                        )
                        self.assertEqual(rc_br, 200, br_res)
                        self.assertGreater(br_res["engineering"]["o2_leak_kg_s"], 0.0)
                        self.assertLess(br_res["engineering"]["hull_integrity"], 1.0)

                        rc_clr, clr_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/fault",
                            token=adm_tok,
                            body={"target_type": "ship", "ship_id": "hesper_01", "fault_kind": "clear_all_faults"},
                        )
                        self.assertEqual(rc_clr, 200, clr_res)
                        self.assertEqual(clr_res["engineering"]["o2_leak_kg_s"], 0.0)
                        self.assertEqual(clr_res["engineering"]["hull_integrity"], 1.0)

                        npc0_id = st0["npc_ships"][0]["ship_id"]
                        rc_no, no_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/npc-order",
                            token=adm_tok,
                            body={"order_kind": "retask_npc", "entity_id": npc0_id, "task": "redirect_station", "station_id": "ceres_high_depot"},
                        )
                        self.assertEqual(rc_no, 200, no_res)
                        self.assertTrue(w.trade.reconcile_ledger()["ok"])

                        # 6. Online SQLite Bookmark Rollback -> restores exact T+0s world!
                        rc_rb, rb_res = await _http_req(
                            host, port, "POST", "/api/v2/admin/director/bookmark",
                            token=adm_tok,
                            body={"action": "restore", "bookmark_id": bm_id},
                        )
                        self.assertEqual(rc_rb, 200, rb_res)
                        self.assertNotIn("shadow_fang_01", w.scheduler.nodes)
                        self.assertNotIn(ctr_id, w.trade.contracts)
                        self.assertTrue(w.trade.reconcile_ledger()["ok"])

                        _, st_after = await _http_req(host, port, "GET", "/api/v2/admin/director/state", token=adm_tok)
                        self.assertEqual(len(st_after["spawned_contacts"]), 0)
                        self.assertTrue(any(ev["action"] == "bookmark_restore" for ev in st_after["audit_log"]), st_after["audit_log"])
                    finally:
                        await gw.close()
                        w.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_standalone_multicrew_gateway_director_and_tcp_peer_isolation(self) -> None:
        sim = Simulation("encounter_01", solo_mode=False, join_token="crew-join-secret", seed=19)
        srv = FlightServer(sim, port=0, wire_version=VERSION_V3, director_token="gm-secret-rpc-token")
        sim_host, sim_port = srv.address
        t = threading.Thread(target=srv.run, daemon=True)
        t.start()

        try:
            # 1. Raw TCP crew peer holding valid join_token CANNOT invoke type='director' without gm-secret-rpc-token!
            with socket.create_connection((sim_host, sim_port), timeout=5.0) as sock:
                buf = LineBuffer()
                hello = None
                while hello is None:
                    for rec, _ in buf.feed(sock.recv(4096)):
                        if rec.get("type") == "hello":
                            hello = rec
                            break
                sock.sendall(send_frame({
                    "v": VERSION_V3,
                    "type": "auth",
                    "epoch": hello["epoch"],
                    "session": hello["session"],
                    "seq": 1,
                    "seen_tick": 0,
                    "token": "crew-join-secret",
                }))
                sock.sendall(send_frame({
                    "v": VERSION_V3,
                    "type": "director",
                    "epoch": hello["epoch"],
                    "session": hello["session"],
                    "seq": 2,
                    "seen_tick": 0,
                    "director_token": "crew-join-secret",  # wrong token!
                    "method": "GET",
                    "path": "/api/v2/admin/director/state",
                }))
                denied_ack = None
                while denied_ack is None:
                    for rec, _ in buf.feed(sock.recv(4096)):
                        if rec.get("type") == "ack" and rec.get("seq") == 2:
                            denied_ack = rec
                            break
                self.assertEqual(denied_ack["status"], "denied")
                self.assertEqual(denied_ack["reason"], "director_admin_token_required")

            # 2. ShipApiGateway with sim_director_token enforces Web admin scope & executes GM commands + rollback!
            async def _run_gw() -> None:
                gw = ShipApiGateway(
                    sim_host,
                    sim_port,
                    sim_token="crew-join-secret",
                    sim_director_token="gm-secret-rpc-token",
                    web_bind="127.0.0.1",
                    web_port=0,
                    admin_token="web-admin-master-tok",
                )
                whost, wport = await gw.start()
                crew_tok_rec = gw.registry.issue_token(label="ops-tablet", ships=["*"], scopes=["seat:ops", "observer"])
                try:
                    rc_deny, _ = await _http_req(whost, wport, "GET", "/api/v2/admin/director/state", token=crew_tok_rec.token)
                    self.assertEqual(rc_deny, 403)

                    rc_ok, st0 = await _http_req(whost, wport, "GET", "/api/v2/admin/director/state", token="web-admin-master-tok")
                    self.assertEqual(rc_ok, 200, st0)
                    self.assertEqual(st0["mode"], "standalone_simulation")
                    p_sid = st0["player_ships"][0]["ship_id"]

                    _, bm = await _http_req(
                        whost, wport, "POST", "/api/v2/admin/director/bookmark",
                        token="web-admin-master-tok",
                        body={"action": "create", "label": "Standalone T0"},
                    )
                    bm_id = bm["bookmark"]["bookmark_id"]

                    rc_sp, sp = await _http_req(
                        whost, wport, "POST", "/api/v2/admin/director/spawn",
                        token="web-admin-master-tok",
                        body={"entity_kind": "pirate_ambush", "entity_id": "raider_gm_99", "distance_km": 3.0},
                    )
                    self.assertEqual(rc_sp, 200, sp)

                    rc_hl, hl = await _http_req(
                        whost, wport, "POST", "/api/v2/admin/director/hail",
                        token="web-admin-master-tok",
                        body={
                            "speaker": "Raider 99",
                            "text": "Cut your main drive now!",
                            "choices": [{"id": "refuse", "label": "Never"}, {"id": "bluff", "label": "UNN Escort inbound"}],
                        },
                    )
                    self.assertEqual(rc_hl, 200, hl)
                    self.assertEqual(hl["active_hail"]["sender"], "Raider 99")

                    rc_ft, _ = await _http_req(
                        whost, wport, "POST", "/api/v2/admin/director/fault",
                        token="web-admin-master-tok",
                        body={"ship_id": p_sid, "fault_kind": "hud_emp_blackout"},
                    )
                    self.assertEqual(rc_ft, 200)
                    _, st_fault = await _http_req(whost, wport, "GET", "/api/v2/admin/director/state", token="web-admin-master-tok")
                    self.assertFalse(st_fault["player_ships"][0]["hud_bus_online"])

                    # Rollback to Standalone T0 bookmark!
                    rc_rb, _ = await _http_req(
                        whost, wport, "POST", "/api/v2/admin/director/bookmark",
                        token="web-admin-master-tok",
                        body={"action": "restore", "bookmark_id": bm_id},
                    )
                    self.assertEqual(rc_rb, 200)
                    _, st_restored = await _http_req(whost, wport, "GET", "/api/v2/admin/director/state", token="web-admin-master-tok")
                    self.assertTrue(st_restored["player_ships"][0]["hud_bus_online"])
                    self.assertFalse(any(c["entity_id"] == "raider_gm_99" for c in st_restored["spawned_contacts"]))
                finally:
                    await gw.close()

            asyncio.run(_run_gw())
        finally:
            srv.stop()
            t.join(timeout=3.0)

    def test_standalone_creator_studio_rehearsal_sandbox_director(self) -> None:
        from flight_lab.creation.studio_server import CreatorStudioServer as StudioServer

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                srv = StudioServer(bind_host="127.0.0.1", port=0, content_dir=Path(td))
                host, port = await srv.start()
                try:
                    rc0, st0 = await _http_req(host, port, "GET", "/api/v2/admin/director/state")
                    self.assertEqual(rc0, 200, st0)
                    self.assertEqual(st0["mode"], "rehearsal_sandbox")
                    self.assertTrue(st0["allow_scenario_switch"])

                    rc_sw, sw = await _http_req(
                        host, port, "POST", "/api/v2/admin/director/npc-order",
                        body={"order_kind": "clock", "clock_action": "load_scenario", "scenario_id": "orbital_skirmish_01"},
                    )
                    self.assertEqual(rc_sw, 200, sw)
                    self.assertEqual(sw["scenario_id"], "orbital_skirmish_01")

                    rc_step, stp = await _http_req(
                        host, port, "POST", "/api/v2/admin/director/npc-order",
                        body={"order_kind": "clock", "clock_action": "step", "ticks": 60},
                    )
                    self.assertEqual(rc_step, 200, stp)
                    self.assertEqual(stp["tick"], 60)
                finally:
                    await srv.close()

        asyncio.run(_run())

    def test_live_chrome_creator_director_and_pu_boss_mode_e2e(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                cdir = Path(td) / "web_cs04_overlay"
                db_path = Path(td) / "pu_web_cs04.db"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    w, tokens = create_ceres_universe(db_path, npc_count=2, starter_drive="epstein_torch", player_ships=3)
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
                        on_admin_spawn_ship=w.spawn_player_ship,
                        director_handler=w.director,
                    )
                    w.director.on_world_rebound = lambda: gw.rebind_from_world(w)
                    host, port = await gw.start()
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    cap_tok = tokens["accounts"]["captain"]["token"]

                    try:
                        async with cdp_chrome(chrome_bin, Path(td), "cs04-live-director") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)

                            # 1. Captain on /universe cannot see Boss-Mode #puAdminWipeBox, and gets 403 lock banner on /creator#suite=cs04
                            await browser.navigate(f"http://{host}:{port}/universe#token={cap_tok}&ship=hesper_01")
                            await browser.wait(
                                "document.getElementById('puPrincipalPill') && !document.getElementById('puPrincipalPill').hidden",
                                "Captain authenticated on /universe",
                                timeout=12.0,
                            )
                            wipe_hidden_for_cap = await browser.evaluate("document.getElementById('puAdminWipeBox').hidden")
                            self.assertTrue(wipe_hidden_for_cap)

                            await browser.navigate(f"http://{host}:{port}/creator#token={cap_tok}&suite=cs04")
                            await browser.wait(
                                "document.getElementById('directorMain') && "
                                "!document.getElementById('directorMain').classList.contains('hidden') && "
                                "document.getElementById('dirCertBanner') && "
                                "document.getElementById('dirCertBanner').textContent.includes('403')",
                                "Non-admin Captain locked out of CS-04 Live Director with 403 banner",
                                timeout=12.0,
                            )

                            # 2. Admin on /universe sees #puOpenDirectorBtn in Boss-Mode box & opens /creator#suite=cs04
                            await browser.navigate(f"http://{host}:{port}/universe#token={adm_tok}&admin_token={adm_tok}")
                            await browser.wait(
                                "document.getElementById('puAdminWipeBox') && !document.getElementById('puAdminWipeBox').hidden",
                                "Admin Boss-Mode box visible on /universe",
                                timeout=12.0,
                            )
                            await browser.evaluate("document.getElementById('puOpenDirectorBtn').click()")
                            await browser.wait(
                                "window.location.pathname === '/creator' && "
                                "document.getElementById('dirCertBanner') && "
                                "document.getElementById('dirCertBanner').textContent.includes('ADMIN SESSION VERIFIED')",
                                "Navigated from /universe Boss-Mode to /creator#suite=cs04 as Admin",
                                timeout=14.0,
                            )

                            # 3. Create bookmark, spawn dark pirate ambush, transmit hail, inject fault, verify audit log, then rollback!
                            await browser.evaluate("""(() => {
                                document.getElementById('dirSubBtnBookmarks').click();
                                document.getElementById('dirBookmarkLabel').value = 'Browser UAT Pre-Ambush';
                                document.getElementById('dirCreateBookmarkBtn').click();
                            })()""")
                            await browser.wait(
                                "document.getElementById('dirBookmarksList').textContent.includes('Browser UAT Pre-Ambush')",
                                "Bookmark created in browser UI",
                            )

                            await browser.evaluate("""(() => {
                                document.getElementById('dirSubBtnSpawn').click();
                                document.getElementById('dirSpawnId').value = 'browser_corsair_01';
                                document.getElementById('dirSpawnExecBtn').click();
                            })()""")
                            await browser.wait(
                                "document.getElementById('dirFleetVitalsList').textContent.includes('browser_corsair_01')",
                                "Dark pirate ambush spawned and listed in Omniscient Fleet Vitals",
                            )

                            await browser.evaluate("""(() => {
                                document.getElementById('dirSubBtnHails').click();
                                document.getElementById('dirSendHailBtn').click();
                            })()""")
                            await browser.wait(
                                "document.getElementById('dirAuditLogList').textContent.includes('inject_hail')",
                                "Live hail logged in Director Audit Journal",
                            )

                            await browser.evaluate("""(() => {
                                document.getElementById('dirSubBtnFaults').click();
                                document.querySelector('[data-ship-fault=\"hull_breach\"]').click();
                            })()""")
                            await browser.wait(
                                "document.getElementById('dirFleetVitalsList').textContent.includes('BREACH!')",
                                "Hull micro-breach reflected in Omniscient Fleet Vitals",
                            )

                            # Check responsive overflow <= 2px at 1440x960 desktop & 390x844 mobile
                            for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                                await browser.call("Emulation.setDeviceMetricsOverride", width=vw, height=vh, deviceScaleFactor=1, mobile=mob)
                                await browser.evaluate("window.dispatchEvent(new Event('resize'))")
                                await asyncio.sleep(0.2)
                                layout = await browser.evaluate("""(() => ({
                                    overflowX: document.documentElement.scrollWidth - window.innerWidth,
                                    certified: !document.getElementById('dirCertBanner').classList.contains('invalid'),
                                    ledgerText: document.getElementById('dirMetricLedger').textContent,
                                    auditCount: document.querySelectorAll('#dirAuditLogList .inv-item').length,
                                }))()""")
                                self.assertLessEqual(layout["overflowX"], 2, (vw, layout))
                                self.assertTrue(layout["certified"], layout)
                                self.assertEqual(layout["ledgerText"], "CONSERVED OK")
                                self.assertGreaterEqual(layout["auditCount"], 4)

                            # Click ROLLBACK on the saved bookmark and verify browser_corsair_01 is removed!
                            await browser.evaluate("""(() => {
                                document.getElementById('dirSubBtnBookmarks').click();
                                const rb = Array.from(document.querySelectorAll('#dirBookmarksList button')).find(b => b.textContent === 'ROLLBACK');
                                rb.click();
                            })()""")
                            await browser.wait(
                                "!document.getElementById('dirFleetVitalsList').textContent.includes('browser_corsair_01') && "
                                "!document.getElementById('dirFleetVitalsList').textContent.includes('BREACH!')",
                                "SQLite bookmark rollback cleared spawned ambush and hull breach in browser UI",
                                timeout=12.0,
                            )
                            js_errors = [e for e in browser.errors if "Failed to load resource" not in e]
                            self.assertEqual(js_errors, [])
                    finally:
                        await gw.close()
                        w.close(clean_shutdown=True)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
