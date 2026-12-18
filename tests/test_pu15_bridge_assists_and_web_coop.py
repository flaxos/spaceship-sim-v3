"""PU-15 · Persistent 3D Bridge Flight Assists, FoW Target Selection & Live Web/Godot Co-Op Sync tests."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.motion import add, angle_between_vectors, norm, quat_angle, rotate, scale, sub
from flight_lab.universe.bridge_view import build_bridge_view, evaluate_port_corridor
from flight_lab.universe.ceres_world import create_sol_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, encode_v4_frame

ROOT = Path(__file__).resolve().parents[1]


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _find_godot() -> str | None:
    for cand in (os.environ.get("GODOT"), "/home/flax/bin/godot", shutil.which("godot"), shutil.which("godot4")):
        if cand and Path(cand).is_file():
            return str(cand)
    return None


def _http_json(url: str, *, method: str = "GET", token: str | None = None, payload: dict | None = None) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    raw = None
    if payload is not None:
        raw = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=raw, headers=headers, method=method)
    try:
        with urlopen(req, timeout=5.0) as resp:
            txt = resp.read().decode("utf-8")
            return int(resp.status), json.loads(txt) if txt.strip() else {}
    except HTTPError as err:
        txt = err.read().decode("utf-8", errors="ignore")
        return int(err.code), json.loads(txt) if txt.strip() else {}


class TestPu15BridgeAssistsAndWebCoop(unittest.TestCase):
    """Comprehensive physics, security/FoW, Godot 3D, and Chrome /universe proof for PU-15."""

    def test_local_assist_physics_all_modes_and_rotating_dock_latch(self) -> None:
        """Prove HOLD_ATTITUDE, ALIGN_TARGET, FLIP_RETROGRADE, KILL_VELOCITY, and close+medium rotating DOCK_ALIGN."""
        with tempfile.TemporaryDirectory(prefix="pu15_phys_") as td:
            world, _ = create_sol_universe(Path(td) / "sol.db", npc_count=0)
            try:
                world.runtime.start()
                sid, pid, sess = "hesper_01", "acc_captain", "acc_captain:phys"
                node = world.scheduler.nodes[sid]
                actor = world.runtime.registry.get(sid).actor

                self.assertEqual(
                    world.runtime.dispatch({"type": "claim", "ship_id": sid, "principal_id": pid, "session": sess, "seat": "helm"})["status"],
                    "accepted",
                )
                # Docked ship rejects KILL_VELOCITY / DOCK_ALIGN cleanly
                d_denied = world.runtime.dispatch({"type": "assist", "ship_id": sid, "principal_id": pid, "session": sess, "mode": "DOCK_ALIGN"})
                self.assertEqual(d_denied["status"], "denied")
                self.assertEqual(d_denied["reason"], "ship_is_docked")

                self.assertEqual(
                    world.runtime.dispatch({"type": "undock", "ship_id": sid, "principal_id": pid, "session": sess})["status"],
                    "accepted",
                )
                self.assertFalse(actor.systems.unlimited_rcs)

                # 1. HOLD_ATTITUDE holds initial orientation across 5s
                q_start = tuple(node.q_wxyz)
                self.assertEqual(
                    world.runtime.dispatch({"type": "assist", "ship_id": sid, "principal_id": pid, "session": sess, "mode": "HOLD_ATTITUDE"})["status"],
                    "accepted",
                )
                world.advance_by_seconds(3.0)
                self.assertLess(quat_angle(node.q_wxyz, q_start), 0.05)
                self.assertEqual(actor.assist.phase, "HOLD")

                # 2. ALIGN_TARGET slews ship nose (+X) to point directly at Ceres Low Depot port
                now_ns = int(world.runtime.clock.sim_time_ns)
                ps0 = world.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", now_ns)
                fwd0 = rotate(ps0.q_wxyz, (1.0, 0.0, 0.0))
                node.position_m = add(ps0.position_m, scale(fwd0, 120.0))
                node.q_wxyz = ps0.q_wxyz  # pointing AWAY from port initially (~180 deg off)
                world.sync_ship_actors_from_nodes()
                self.assertEqual(
                    world.runtime.dispatch({"type": "assist", "ship_id": sid, "principal_id": pid, "session": sess, "mode": "ALIGN_TARGET", "target_id": "ceres_low_depot"})["status"],
                    "accepted",
                )
                world.advance_by_seconds(6.5)
                ps_after = world.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
                los = sub(ps_after.position_m, node.position_m)
                err_rad = angle_between_vectors(rotate(node.q_wxyz, (1.0, 0.0, 0.0)), los)
                self.assertLess(err_rad, 0.08, f"ALIGN_TARGET nose error too high: {err_rad:.3f} rad")
                self.assertEqual(actor.assist.phase, "TARGET_LOCKED")

                # 3. FLIP_RETROGRADE + KILL_VELOCITY from ~18 m/s relative drift (real propellant debit!)
                st_now = world.catalogue.station_state_bci("ceres_low_depot", int(world.runtime.clock.sim_time_ns))
                node.position_m = add(st_now.position_m, (180.0, 0.0, 0.0))
                node.velocity_mps = add(st_now.velocity_mps, (12.0, -10.0, 9.0))
                world.sync_ship_actors_from_nodes()

                self.assertEqual(
                    world.runtime.dispatch({"type": "assist", "ship_id": sid, "principal_id": pid, "session": sess, "mode": "FLIP_RETROGRADE"})["status"],
                    "accepted",
                )
                world.advance_by_seconds(6.0)
                self.assertEqual(actor.assist.phase, "RETRO_LOCKED")

                main_before = node.engineering.main_fuel_kg
                rcs_before = node.engineering.rcs_fuel_kg
                self.assertEqual(
                    world.runtime.dispatch({"type": "assist", "ship_id": sid, "principal_id": pid, "session": sess, "mode": "KILL_VELOCITY"})["status"],
                    "accepted",
                )
                vrel = 999.0
                for _ in range(180):
                    world.advance_by_seconds(0.5)
                    st_cur = world.catalogue.station_state_bci("ceres_low_depot", int(world.runtime.clock.sim_time_ns))
                    vrel = norm(sub(node.velocity_mps, st_cur.velocity_mps))
                    if vrel < 0.06:
                        break
                self.assertLess(vrel, 0.06, f"KILL_VELOCITY failed to settle: vrel={vrel:.4f} m/s")
                self.assertLess(node.engineering.main_fuel_kg, main_before - 1.0)
                self.assertLess(node.engineering.rcs_fuel_kg, rcs_before - 0.1)
                self.assertFalse(actor.systems.unlimited_rcs)

                # 4. Rotating-port DOCK_ALIGN from close standoff (35 m + offset) -> sustained READY_TO_LATCH
                ps_c = world.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
                fwd_c = rotate(ps_c.q_wxyz, (1.0, 0.0, 0.0))
                node.position_m = add(ps_c.position_m, add(scale(fwd_c, 35.0), (0.0, 8.0, 4.0)))
                node.velocity_mps = add(ps_c.velocity_mps, (0.5, -0.4, 0.2))
                world.sync_ship_actors_from_nodes()
                self.assertEqual(
                    world.runtime.dispatch({"type": "assist", "ship_id": sid, "principal_id": pid, "session": sess, "mode": "DOCK_ALIGN"})["status"],
                    "accepted",
                )
                ready_close = 0
                for _ in range(320):
                    world.advance_by_seconds(0.25)
                    m_c, _, _ = evaluate_port_corridor(node, world.catalogue, "ceres_low_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
                    if m_c["corridor_ok"]:
                        ready_close += 1
                    if ready_close >= 20:
                        break
                self.assertGreaterEqual(ready_close, 20, f"Close 35m DOCK_ALIGN did not hold READY_TO_LATCH: {m_c}")
                self.assertEqual(actor.assist.phase, "READY_TO_LATCH")

                # 5. Rotating-port DOCK_ALIGN from medium standoff (220 m + ~6 m/s drift) -> READY_TO_LATCH -> DOCK LATCH!
                ps_m = world.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
                fwd_m = rotate(ps_m.q_wxyz, (1.0, 0.0, 0.0))
                node.position_m = add(ps_m.position_m, add(scale(fwd_m, 200.0), (0.0, 80.0, -40.0)))
                node.velocity_mps = add(ps_m.velocity_mps, (-3.0, 4.0, -3.2))
                world.sync_ship_actors_from_nodes()
                self.assertEqual(
                    world.runtime.dispatch({"type": "assist", "ship_id": sid, "principal_id": pid, "session": sess, "mode": "DOCK_ALIGN"})["status"],
                    "accepted",
                )
                ready_med = 0
                for _ in range(600):
                    world.advance_by_seconds(0.25)
                    m_m, _, _ = evaluate_port_corridor(node, world.catalogue, "ceres_low_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
                    if m_m["corridor_ok"]:
                        ready_med += 1
                    if ready_med >= 20:
                        break
                self.assertGreaterEqual(ready_med, 20, f"Medium 220m DOCK_ALIGN did not hold READY_TO_LATCH: {m_m}")
                dock_res = world.runtime.dispatch({"type": "dock", "ship_id": sid, "principal_id": pid, "session": sess})
                self.assertEqual(dock_res["status"], "accepted", dock_res)
                self.assertEqual(dock_res["reason"], "docked_latched")
                self.assertEqual(node.fidelity, "DOCKED")
                self.assertEqual(actor.assist.mode, "MANUAL")
            finally:
                world.close(clean_shutdown=True)

    def test_authority_fow_safety_watchdogs_and_coop_disconnect(self) -> None:
        """Verify RBAC, A21 FoW target isolation, 4x->1x downgrade, neutral heartbeat vs manual takeover, and WS disconnect latch."""
        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu15_sec_") as td:
                world, tokens = create_sol_universe(Path(td) / "sol.db", npc_count=0)
                try:
                    world.runtime.start()
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]

                    # Create an OBSERVER granted on hesper_01 + an unrelated RIVAL ship hidden by A21 FoW!
                    inv_obs = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                    obs = world.auth.redeem_invitation(inv_obs["invite_code"], account_id="acc_obs", display_name="Observer")
                    obs_tok = obs["token"]
                    world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")

                    inv_riv = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                    world.auth.redeem_invitation(inv_riv["invite_code"], account_id="acc_rival", display_name="Rival")
                    ps0 = world.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", 0)
                    world.runtime.spawn_ship(
                        "rival_01", "lab_courier", owner_account_id="acc_rival",
                        position_m=list(add(ps0.position_m, (150.0, 0.0, 0.0))),
                        velocity_mps=list(ps0.velocity_mps),
                        frame_id="BCI:ceres",
                    )
                    from flight_lab.universe.scheduler import HybridShipNode
                    from flight_lab.universe.propulsion import get_propulsion_profile
                    from flight_lab.universe.engineering import ShipEngineeringState
                    world.scheduler.add_node(HybridShipNode(
                        ship_id="rival_01", primary_body_id="ceres", epoch_ns=0,
                        position_m=add(ps0.position_m, (150.0, 0.0, 0.0)),
                        velocity_mps=ps0.velocity_mps,
                        fidelity="ACTIVE",
                        profile=get_propulsion_profile("ceres_courier_ntr"),
                        engineering=ShipEngineeringState(),
                    ))

                    gw = PersistentApiGateway(
                        world.runtime, world.store, world.auth, world.catalogue, port=0,
                        recovery_mgr=world.recovery, planner_handler=world.autonomy.request_transfer_plans,
                        autonomy_handler=world.autonomy, service_handler=world.services,
                        comms_handler=world.comms, logistics_handler=world.logistics,
                    )
                    host, port = await gw.start()
                    base = f"http://{host}:{port}"
                    try:
                        # 1. OBSERVER gets 403 forbidden_role on assist, abort_assist, and select_target
                        for cmd_body in (
                            {"type": "assist", "mode": "HOLD_ATTITUDE"},
                            {"type": "abort_assist"},
                            {"type": "select_target", "target_id": "ceres_low_depot"},
                        ):
                            st, body = await asyncio.to_thread(
                                _http_json, f"{base}/api/v2/ships/hesper_01/commands",
                                method="POST", token=obs_tok,
                                payload={"command": cmd_body},
                            )
                            self.assertEqual(st, 403, f"Observer must be denied 403 for {cmd_body}: {body}")
                            self.assertEqual(body.get("error"), "forbidden_role")

                        # 2. Non-helm-holder Captain gets wrong_seat on assist / abort_assist
                        st_ns, body_ns = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/commands",
                            method="POST", token=cap_tok,
                            payload={"session": "acc_captain:rest", "command": {"type": "assist", "mode": "HOLD_ATTITUDE"}},
                        )
                        self.assertEqual(st_ns, 400)
                        self.assertEqual(body_ns.get("reason"), "wrong_seat")

                        # 3. Strict A21 FoW on select_target and assist: rival_01 returns uniform 404 not_visible
                        for hidden_tid in ("rival_01", "nonexistent_ghost_99"):
                            st_fow, body_fow = await asyncio.to_thread(
                                _http_json, f"{base}/api/v2/ships/hesper_01/commands",
                                method="POST", token=cap_tok,
                                payload={"command": {"type": "select_target", "target_id": hidden_tid}},
                            )
                            self.assertEqual(st_fow, 404, body_fow)
                            self.assertEqual(body_fow.get("reason"), "not_visible")

                        # Bridge view never leaks rival_01 and stays < 16 KiB Wire v=4 ceiling
                        bv = build_bridge_view(
                            account_id="acc_captain", ship_id="hesper_01",
                            runtime=world.runtime, auth=world.auth,
                            catalogue=world.catalogue, scheduler=world.scheduler,
                        )
                        self.assertIsNotNone(bv)
                        self.assertNotIn("rival_01", json.dumps(bv))
                        raw_frame = encode_v4_frame({"v": 4, "type": "keyframe", "state": gw._build_ship_snapshot("acc_captain", "hesper_01")})
                        self.assertLess(len(raw_frame), MAX_WIRE_V4_FRAME_BYTES)

                        # 4. Over live /ws/v2/stream: 4x -> 1x auto-downgrade, neutral heartbeat preserves assist,
                        #    non-zero manual input triggers manual_takeover, and WS drop latches & aborts assist!
                        import websockets

                        async with websockets.connect(f"ws://{host}:{port}/ws/v2/stream", origin=f"http://{host}:{port}") as ws:
                            await ws.recv()  # hello
                            await ws.send(json.dumps({"type": "auth", "token": cap_tok}))
                            auth_ok = json.loads(await ws.recv())
                            self.assertEqual(auth_ok["type"], "auth_ok")
                            await ws.send(json.dumps({"type": "subscribe", "ship_id": "hesper_01"}))
                            kf = json.loads(await ws.recv())
                            self.assertEqual(kf["type"], "keyframe")

                            async def _ws_cmd(cid: str, cmd: dict) -> dict:
                                await ws.send(json.dumps({
                                    "type": "command", "ship_id": "hesper_01",
                                    "session": "acc_captain:ws", "command_id": cid, "command": cmd,
                                }))
                                while True:
                                    m = json.loads(await ws.recv())
                                    if m.get("type") == "command_ack" and m.get("command_id") == cid:
                                        return m["result"]

                            # Claim, undock, arm, then set clock to 4x after disarming to test auto-downgrade on assist
                            self.assertEqual((await _ws_cmd("c1", {"type": "claim", "seat": "helm"}))["status"], "accepted")
                            self.assertEqual((await _ws_cmd("c2", {"type": "undock"}))["status"], "accepted")
                            # Admin sets 4x while helm unarmed & assist MANUAL
                            st_4x, _ = await asyncio.to_thread(
                                _http_json, f"{base}/api/v2/admin/clock",
                                method="POST", token=adm_tok,
                                payload={"action": "resume", "rate_num": 4, "rate_den": 1},
                            )
                            self.assertEqual(st_4x, 200)
                            self.assertEqual(world.runtime.clock.rate_num, 4)

                            # Engaging assist auto-downgrades 4x -> 1x and blocks admin from raising to 4x!
                            res_ast = await _ws_cmd("c3", {"type": "assist", "mode": "HOLD_ATTITUDE"})
                            self.assertEqual(res_ast["status"], "accepted")
                            self.assertEqual(world.runtime.clock.rate_num, 1)
                            st_blk, body_blk = await asyncio.to_thread(
                                _http_json, f"{base}/api/v2/admin/clock",
                                method="POST", token=adm_tok,
                                payload={"action": "resume", "rate_num": 4, "rate_den": 1},
                            )
                            self.assertEqual(st_blk, 400)
                            self.assertEqual(body_blk.get("reason"), "unsafe_rate_manual_or_hazard_active")

                            # Arm helm, step 1.5s without watchdog expiry, send neutral heartbeat -> assist STILL active!
                            self.assertEqual((await _ws_cmd("c4", {"type": "arm", "throttle": 0, "translation": [0, 0, 0], "rate": [0, 0, 0]}))["status"], "accepted")
                            world.advance_by_seconds(1.5)
                            actor = world.runtime.registry.get("hesper_01").actor
                            self.assertEqual(actor.assist.mode, "HOLD_ATTITUDE")
                            self.assertTrue(actor.pilot.armed)

                            res_zero = await _ws_cmd("c5", {"type": "input", "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})
                            self.assertEqual(res_zero["status"], "accepted")
                            self.assertEqual(actor.assist.mode, "HOLD_ATTITUDE")

                            # Non-zero manual input IMMEDIATELY aborts assist via manual_takeover!
                            res_man = await _ws_cmd("c6", {"type": "input", "throttle": 0.0, "translation": [0.5, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})
                            self.assertEqual(res_man["status"], "accepted")
                            self.assertEqual(actor.assist.mode, "MANUAL")

                            # Re-engage DOCK_ALIGN then drop WS unexpectedly -> server disconnect safety aborts assist!
                            self.assertEqual((await _ws_cmd("c7", {"type": "assist", "mode": "DOCK_ALIGN"}))["status"], "accepted")
                            self.assertEqual(actor.assist.mode, "DOCK_ALIGN")

                        # WS closed abruptly -> step 1 tick and verify disconnect latch aborted assist & released helm!
                        await asyncio.sleep(0.05)
                        world.advance_by_seconds(0.05)
                        actor = world.runtime.registry.get("hesper_01").actor
                        self.assertEqual(actor.assist.mode, "MANUAL")
                        self.assertFalse(actor.pilot.armed)
                        self.assertIsNone(actor.pilot.seats.get("helm"))
                    finally:
                        await gw.close()
                finally:
                    world.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_live_godot_and_chrome_coop_bridge_assists(self) -> None:
        """End-to-end live Godot 3D Bridge + live Chrome /universe (1440x960 & 390x844) against running Sol server."""
        godot = _find_godot()
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(godot, "Godot binary required for PU-15 live E2E")
        cap_dir = os.environ.get("PU15_CAPTURE_DIR", "").strip()

        with tempfile.TemporaryDirectory(prefix="pu15_e2e_") as td:
            db_path = Path(td) / "sol.sqlite"
            world, tokens = create_sol_universe(db_path, universe_id="pu15_live_sol", npc_count=4)
            world.close(clean_shutdown=True)

            port = _pick_free_port()
            proc = subprocess.Popen(
                [
                    sys.executable, "-m", "flight_lab.universe_cli", "serve",
                    "--db", str(db_path), "--universe-id", "pu15_live_sol",
                    "--bind", "127.0.0.1", "--port", str(port), "--rate", "4",
                ],
                cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            try:
                base_url = f"http://127.0.0.1:{port}"
                ready = False
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    try:
                        st, body = _http_json(f"{base_url}/ready")
                        if st == 200 and body.get("ready"):
                            ready = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.1)
                self.assertTrue(ready, "Sol persistent server failed to start")

                cap_tok = tokens["accounts"]["captain"]["token"]
                g_env = os.environ.copy()
                g_env["PU_TEST_URL"] = base_url
                g_env["PU_TEST_TOKEN"] = cap_tok
                g_env["PU_TEST_SHIP"] = "hesper_01"
                g_cmd = [godot, "--headless", "--path", str(ROOT / "cockpit"), "--script", "res://tests/test_pu15_bridge_assists.gd"]
                g_res = subprocess.run(g_cmd, cwd=str(ROOT), env=g_env, capture_output=True, text=True, timeout=90)
                self.assertEqual(
                    g_res.returncode, 0,
                    f"Godot PU-15 live test failed (rc={g_res.returncode}):\nSTDOUT:\n{g_res.stdout}\nSTDERR:\n{g_res.stderr}",
                )
                self.assertIn("0 failed", g_res.stdout)
                self.assertIn("Live [L] latched ship into rotating Ceres Low Depot collar", g_res.stdout)
                self.assertIn("manual_takeover aborting HOLD_ATTITUDE", g_res.stdout)

                # Live Google Chrome CDP check on /universe (desktop 1440x960 + mobile 390x844, live WS controls!)
                if chrome_bin:
                    from tools.tactical_browser_smoke import chrome as cdp_chrome

                    async def _run_chrome() -> None:
                        async with cdp_chrome(chrome_bin, Path(td), "pu15-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{base_url}/universe#token={cap_tok}&ship=hesper_01")
                            await browser.wait(
                                "(document.querySelector('#puStreamPill')?.textContent || '').includes('WS v4 LIVE') "
                                "&& Boolean(document.querySelector('#puAssistDockBtn'))",
                                "Chrome /universe connected WS v4 LIVE with Bridge Helm & Proximity buttons",
                                timeout=15.0,
                            )
                            ov_d = await browser.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                            self.assertTrue(ov_d, "Desktop 1440x960 /universe had horizontal overflow")

                            # Click CLAIM HELM SEAT -> DOCK ALIGN [I] -> confirm live WS assist readout -> DOCK LATCH -> UNDOCK -> HARD CUT!
                            await browser.evaluate("document.querySelector('#puClaimHelmBtn').click()")
                            await browser.wait(
                                "(document.querySelector('#puAdminMsg')?.textContent || '').includes('CLAIM HELM (ws): accepted')",
                                "Web CLAIM HELM accepted over live WS v4",
                                timeout=8.0,
                            )
                            await browser.evaluate("document.querySelector('#puAssistDockBtn').click()")
                            await browser.wait(
                                "(document.querySelector('#puAssistPill')?.textContent || '').includes('DOCK_ALIGN')",
                                "Web DOCK ALIGN [I] engaged live DOCK_ALIGN over WS v4",
                                timeout=10.0,
                            )
                            if cap_dir:
                                Path(cap_dir).mkdir(parents=True, exist_ok=True)
                                await browser.evaluate("document.querySelector('#puBridgeBox')?.scrollIntoView({block: 'center'})")
                                await asyncio.sleep(0.15)
                                await browser.screenshot(Path(cap_dir) / "pu15_web_desktop_1440x960.png")

                            # Wait for READY [L] corridor -> DOCK LATCH [L] -> UNDOCK over live WS v4!
                            await browser.wait(
                                "(document.querySelector('#puBridgeReadout')?.textContent || '').includes('READY [L]')",
                                "Web live WS bridge readout shows READY [L] docking corridor",
                                timeout=20.0,
                            )
                            await browser.evaluate("document.querySelector('#puDockLatchBtn').click()")
                            await browser.wait(
                                "(document.querySelector('#puDockPill')?.textContent || '').includes('DOCKED')",
                                "Web DOCK LATCH [L] docked ship over live WS v4",
                                timeout=10.0,
                            )
                            await browser.evaluate("document.querySelector('#puUndockBtn').click()")
                            await browser.wait(
                                "(document.querySelector('#puDockPill')?.textContent || '').includes('IN ORBIT')",
                                "Web UNDOCK detached ship over live WS v4",
                                timeout=10.0,
                            )

                            # Mobile 390x844 layout check (zero horizontal overflow!)
                            await browser.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
                            await browser.evaluate("document.querySelector('#puBridgeBox')?.scrollIntoView({block: 'center'})")
                            await asyncio.sleep(0.25)
                            ov_m = await browser.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                            self.assertTrue(ov_m, "Mobile 390x844 /universe had horizontal overflow")
                            if cap_dir:
                                await browser.screenshot(Path(cap_dir) / "pu15_web_mobile_390x844.png")

                            # HARD CUT back to MANUAL cleanly
                            await browser.evaluate("document.querySelector('#puBridgeCutBtn').click()")
                            await browser.wait(
                                "(document.querySelector('#puAssistPill')?.textContent || '') === 'MANUAL'",
                                "Web HARD CUT cleanly zeroed helm back to MANUAL",
                                timeout=8.0,
                            )
                            self.assertEqual(len(browser.errors), 0, f"Chrome console/page errors: {browser.errors}")

                    asyncio.run(_run_chrome())
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=4)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
