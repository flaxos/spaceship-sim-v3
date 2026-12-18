"""PU-14 Live 3D Persistent Universe Bridge, Manual 3D Helm & 3-Context Shell verification tests."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from flight_lab.motion import add, norm, scale, sub
from flight_lab.universe.ceres_world import create_ceres_universe, create_sol_universe
from flight_lab.universe.engineering import ShipEngineeringState
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.scheduler import HybridShipNode
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES
from flight_lab.ws_client import AsyncWsClient, http_json

ROOT = Path(__file__).resolve().parents[1]


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _find_godot() -> str | None:
    for cand in (
        os.environ.get("GODOT"),
        "/home/flax/bin/godot",
        "/usr/local/bin/godot",
        "/usr/bin/godot",
    ):
        if cand and Path(cand).is_file():
            return cand
    return None


class PU14Live3DBridgeTests(unittest.TestCase):
    def test_bridge_view_fow_zero_leak_and_ws_frame_budget(self) -> None:
        """Server-subtracted bridge_view shows primary body, depots & friendly wingman, NEVER unauthorized rival ships."""
        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu14_fow_") as td:
                db_path = Path(td) / "ceres.sqlite"
                world, tokens = create_ceres_universe(db_path, universe_id="pu14_fow_u1")
                try:
                    # Create unrelated outsider account + rival ship parked just 450 m away from hesper_01
                    inv = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                    rival_acc = world.auth.redeem_invitation(
                        inv["invite_code"], account_id="acc_rival", display_name="Rival Pilot"
                    )
                    h_node = world.scheduler.nodes["hesper_01"]
                    rival_pos = add(h_node.position_m, (450.0, 120.0, 0.0))
                    wing_pos = add(h_node.position_m, (0.0, 1100.0, 40.0))

                    world.runtime.spawn_ship(
                        "rival_secret_01", "kestrel_recon", owner_account_id="acc_rival",
                        position_m=list(rival_pos), velocity_mps=list(h_node.velocity_mps), frame_id="BCI:ceres",
                    )
                    world.scheduler.add_node(HybridShipNode(
                        ship_id="rival_secret_01", primary_body_id="ceres", epoch_ns=0,
                        position_m=rival_pos, velocity_mps=h_node.velocity_mps, fidelity="ACTIVE",
                        profile=get_propulsion_profile("ceres_courier_ntr"),
                        engineering=ShipEngineeringState(dry_mass_kg=3800.0, main_fuel_kg=600.0, rcs_fuel_kg=100.0),
                    ))
                    world.runtime.spawn_ship(
                        "wingman_ally_02", "kestrel_recon", owner_account_id="acc_captain",
                        position_m=list(wing_pos), velocity_mps=list(h_node.velocity_mps), frame_id="BCI:ceres",
                    )
                    world.scheduler.add_node(HybridShipNode(
                        ship_id="wingman_ally_02", primary_body_id="ceres", epoch_ns=0,
                        position_m=wing_pos, velocity_mps=h_node.velocity_mps, fidelity="ACTIVE",
                        profile=get_propulsion_profile("ceres_courier_ntr"),
                        engineering=ShipEngineeringState(dry_mass_kg=3800.0, main_fuel_kg=600.0, rcs_fuel_kg=100.0),
                    ))
                    world.runtime.start()
                    world.sync_ship_actors_from_nodes()

                    gw = PersistentApiGateway(
                        world.runtime, world.store, world.auth, world.catalogue,
                        bind_host="127.0.0.1", port=0,
                        planner_handler=world.autonomy.request_transfer_plans,
                        autonomy_handler=world.autonomy,
                        service_handler=world.services,
                        comms_handler=world.comms,
                        logistics_handler=world.logistics,
                    )
                    host, port = await gw.start()
                    try:
                        cap_tok = tokens["accounts"]["captain"]["token"]
                        st, _, body = await asyncio.to_thread(
                            http_json, f"http://{host}:{port}/api/v2/ships/hesper_01/state", token=cap_tok
                        )
                        self.assertEqual(st, 200)
                        raw_str = json.dumps(body)
                        self.assertNotIn("rival_secret_01", raw_str)
                        self.assertNotIn("acc_rival", raw_str)

                        bv = body.get("bridge_view")
                        self.assertIsInstance(bv, dict)
                        self.assertEqual(bv["origin_frame_id"], "BCI:ceres")
                        self.assertEqual(bv["primary_body"]["body_id"], "ceres")
                        self.assertAlmostEqual(norm(tuple(bv["primary_body"]["rel_position_m"])), norm(h_node.position_m), delta=2.0)
                        self.assertEqual(bv["reference_station"]["station_id"], "ceres_low_depot")
                        self.assertEqual(bv["reference_station"]["dock_state"], "HARD_LATCH")
                        near_ids = [s["ship_id"] for s in bv["nearby_ships"]]
                        self.assertIn("wingman_ally_02", near_ids)
                        self.assertNotIn("rival_secret_01", near_ids)
                        # Verify server-subtracted local distance to wingman matches exact binary64 delta
                        w_entry = next(s for s in bv["nearby_ships"] if s["ship_id"] == "wingman_ally_02")
                        self.assertAlmostEqual(w_entry["rel_position_m"][1], 1100.0, delta=0.05)

                        # Verify WS keyframe obeys 16 KiB Wire v=4 ceiling & zero FoW leak!
                        ws = AsyncWsClient(host, port, path="/ws/v2/stream")
                        await ws.connect()
                        try:
                            hello = await ws.recv_json()
                            self.assertEqual(hello["type"], "hello")
                            await ws.send_json({"type": "auth", "token": cap_tok})
                            auth_ok = await ws.recv_json()
                            self.assertEqual(auth_ok["type"], "auth_ok")
                            await ws.send_json({"type": "subscribe", "ship_id": "hesper_01"})
                            kf = await ws.recv_json()
                            self.assertEqual(kf["type"], "keyframe")
                            kf_raw = json.dumps(kf, separators=(",", ":"), sort_keys=True).encode("utf-8")
                            self.assertLessEqual(len(kf_raw), MAX_WIRE_V4_FRAME_BYTES)
                            self.assertNotIn(b"rival_secret_01", kf_raw)
                            self.assertIn("bridge_view", kf["state"])
                        finally:
                            await ws.close()

                        # Rival account sees rival_secret_01 only, NEVER hesper_01 or wingman_ally_02
                        st_r, _, body_r = await asyncio.to_thread(
                            http_json, f"http://{host}:{port}/api/v2/ships/rival_secret_01/state", token=rival_acc["token"]
                        )
                        self.assertEqual(st_r, 200)
                        raw_r = json.dumps(body_r)
                        self.assertNotIn("hesper_01", raw_r)
                        self.assertNotIn("wingman_ally_02", raw_r)
                    finally:
                        await gw.close()
                finally:
                    world.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_ws_manual_undock_fly_cut_dock_and_disconnect_safety(self) -> None:
        """Full WS manual helm loop: 4x->1x auto-downgrade, undock, 6-DOF RCS/rate flight, corridor dock & disconnect latch."""
        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu14_ws_fly_") as td:
                db_path = Path(td) / "ceres.sqlite"
                world, tokens = create_ceres_universe(db_path, universe_id="pu14_fly_u1")
                try:
                    world.runtime.start()
                    world.runtime.set_shared_rate(4, 1, principal_id="acc_admin", reason="test_4x")
                    gw = PersistentApiGateway(
                        world.runtime, world.store, world.auth, world.catalogue,
                        bind_host="127.0.0.1", port=0,
                        planner_handler=world.autonomy.request_transfer_plans,
                        autonomy_handler=world.autonomy,
                        service_handler=world.services,
                        comms_handler=world.comms,
                        logistics_handler=world.logistics,
                    )
                    host, port = await gw.start()
                    try:
                        cap_tok = tokens["accounts"]["captain"]["token"]
                        ws = AsyncWsClient(host, port, path="/ws/v2/stream")
                        await ws.connect()
                        try:
                            await ws.recv_json()  # hello
                            await ws.send_json({"type": "auth", "token": cap_tok})
                            await ws.recv_json()  # auth_ok
                            await ws.send_json({"type": "subscribe", "ship_id": "hesper_01"})
                            kf0 = await ws.recv_json()
                            self.assertEqual(kf0["state"]["clock"]["rate"]["num"], 4)

                            async def _send_cmd(payload: dict) -> dict:
                                await ws.send_json(payload)
                                while True:
                                    m = await ws.recv_json()
                                    if m.get("type") == "command_ack":
                                        return m

                            # 1. Claim helm via WS -> auto-downgrades 4x -> 1x
                            ack = await _send_cmd({
                                "type": "command", "ship_id": "hesper_01", "session": "acc_captain:godot",
                                "command_id": "cmd_claim_1", "command": {"type": "claim", "seat": "helm"},
                            })
                            self.assertEqual(ack["result"]["status"], "accepted")
                            self.assertEqual(world.runtime.clock.rate_num, 1)

                            # 2. Undock via WS
                            ack_u = await _send_cmd({
                                "type": "command", "ship_id": "hesper_01", "session": "acc_captain:godot",
                                "command_id": "cmd_undock_1", "command": {"type": "undock"},
                            })
                            self.assertEqual(ack_u["result"]["status"], "accepted")
                            self.assertEqual(world.scheduler.nodes["hesper_01"].fidelity, "ACTIVE")

                            # 3. Arm + stream ephemeral manual RCS & attitude input over WS
                            ack_a = await _send_cmd({
                                "type": "command", "ship_id": "hesper_01", "session": "acc_captain:godot",
                                "command_id": "cmd_arm_1",
                                "command": {"type": "arm", "throttle": 0.0, "translation": [0, 0, 0], "rate": [0, 0, 0]},
                            })
                            self.assertEqual(ack_a["result"]["status"], "accepted")

                            rcs0 = world.scheduler.nodes["hesper_01"].engineering.rcs_fuel_kg
                            pos0 = world.scheduler.nodes["hesper_01"].position_m
                            for _ in range(8):
                                ack_i = await _send_cmd({
                                    "type": "command", "ship_id": "hesper_01", "session": "acc_captain:godot",
                                    "command": {"type": "input", "throttle": 0.0, "translation": [1.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.6]},
                                })
                                self.assertEqual(ack_i["result"]["status"], "accepted")
                                world.advance_by_seconds(0.1)

                            node = world.scheduler.nodes["hesper_01"]
                            self.assertLess(node.engineering.rcs_fuel_kg, rcs0)
                            self.assertGreater(norm(sub(node.position_m, pos0)), 1.0)
                            rec = world.runtime.registry.get("hesper_01")
                            self.assertGreater(norm(tuple(rec.actor.rcs_force)), 10.0)

                            # 4. Move outside capture corridor and verify manual dock is authoritatively rejected
                            ps_now = world.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
                            node.position_m = add(ps_now.position_m, (120.0, 0.0, 0.0))
                            node.velocity_mps = ps_now.velocity_mps
                            world.sync_ship_actors_from_nodes()
                            ack_far = await _send_cmd({
                                "type": "command", "ship_id": "hesper_01", "session": "acc_captain:godot",
                                "command_id": "cmd_dock_far",
                                "command": {"type": "dock", "station_id": "ceres_low_depot", "berth_id": "berth_alpha"},
                            })
                            self.assertEqual(ack_far["result"]["status"], "denied")
                            self.assertEqual(ack_far["result"]["reason"], "outside_capture_radius")

                            # 5. Align inside exact docking corridor and verify manual dock latches & disarms cleanly
                            st_sv = world.catalogue.station_state_bci("ceres_low_depot", int(world.runtime.clock.sim_time_ns))
                            out_vec = sub(ps_now.position_m, st_sv.position_m)
                            out_norm = norm(out_vec)
                            out_dir = (1.0, 0.0, 0.0) if out_norm < 1e-6 else tuple(c / out_norm for c in out_vec)
                            node.position_m = add(ps_now.position_m, scale(out_dir, 2.0))
                            node.velocity_mps = ps_now.velocity_mps
                            node.q_wxyz = ps_now.q_wxyz
                            world.sync_ship_actors_from_nodes()
                            ack_ok = await _send_cmd({
                                "type": "command", "ship_id": "hesper_01", "session": "acc_captain:godot",
                                "command_id": "cmd_dock_ok",
                                "command": {"type": "dock"},
                            })
                            self.assertEqual(ack_ok["result"]["status"], "accepted")
                            self.assertEqual(ack_ok["result"]["reason"], "docked_latched")
                            self.assertEqual(world.scheduler.nodes["hesper_01"].fidelity, "DOCKED")
                            self.assertFalse(world.runtime.registry.get("hesper_01").actor.pilot.armed)

                            # 6. Undock, arm, then drop WS unexpectedly -> verify server disconnect safety latches thrust!
                            ack_u2 = await _send_cmd({
                                "type": "command", "ship_id": "hesper_01", "session": "acc_captain:godot",
                                "command_id": "cmd_undock_2", "command": {"type": "undock"},
                            })
                            self.assertEqual(ack_u2["result"]["status"], "accepted")
                            ack_a2 = await _send_cmd({
                                "type": "command", "ship_id": "hesper_01", "session": "acc_captain:godot",
                                "command_id": "cmd_arm_2",
                                "command": {"type": "arm", "throttle": 0.0, "translation": [0, 0, 0], "rate": [0, 0, 0]},
                            })
                            self.assertEqual(ack_a2["result"]["status"], "accepted")
                            self.assertTrue(world.runtime.registry.get("hesper_01").actor.pilot.armed)
                        finally:
                            await ws.close()

                        # Wait briefly for server WS finally handler to enqueue disconnect, then step 1 tick
                        await asyncio.sleep(0.05)
                        world.advance_by_seconds(0.05)
                        self.assertFalse(world.runtime.registry.get("hesper_01").actor.pilot.armed)
                        self.assertIsNone(world.runtime.registry.get("hesper_01").actor.pilot.seats.get("helm"))
                    finally:
                        await gw.close()
                finally:
                    world.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_live_godot_pu14_3d_bridge_e2e(self) -> None:
        """End-to-end live Godot headless client driving real Sol persistent server over /ws/v2/stream."""
        godot = _find_godot()
        self.assertIsNotNone(godot, "Godot binary must be available for PU-14 live 3D bridge E2E proof")
        with tempfile.TemporaryDirectory(prefix="pu14_godot_e2e_") as td:
            db_path = Path(td) / "sol.sqlite"
            world, tokens = create_sol_universe(db_path, universe_id="pu14_live_sol", npc_count=4)
            world.close(clean_shutdown=True)

            port = _pick_free_port()
            proc = subprocess.Popen(
                [
                    sys.executable, "-m", "flight_lab.universe_cli", "serve",
                    "--db", str(db_path),
                    "--universe-id", "pu14_live_sol",
                    "--bind", "127.0.0.1",
                    "--port", str(port),
                    "--rate", "4",
                ],
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                base_url = f"http://127.0.0.1:{port}"
                ready = False
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    try:
                        st, _, body = http_json(f"{base_url}/ready")
                        if st == 200 and body.get("ready"):
                            ready = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.1)
                self.assertTrue(ready, "Sol persistent server failed to become ready")

                env = os.environ.copy()
                env["PU_TEST_URL"] = base_url
                env["PU_TEST_TOKEN"] = tokens["accounts"]["captain"]["token"]
                env["PU_TEST_SHIP"] = "hesper_01"
                res = subprocess.run(
                    [godot, "--headless", "--path", str(ROOT / "cockpit"), "--script", "res://tests/test_pu14_live_3d_bridge.gd"],
                    cwd=str(ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertEqual(
                    res.returncode, 0,
                    f"Godot PU-14 live 3D bridge test failed (rc={res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}",
                )
                self.assertIn("0 failed", res.stdout)
                self.assertIn("Live WS arm_helm() armed manual flight control", res.stdout)
                self.assertIn("Live WS [Space] hard_cut() immediately disarmed manual flight", res.stdout)

                # Confirm persistent server stayed healthy after Godot client disconnected!
                st_post, _, body_post = http_json(
                    f"{base_url}/api/v2/ships/hesper_01/state",
                    token=tokens["accounts"]["captain"]["token"],
                )
                self.assertEqual(st_post, 200)
                self.assertIn(body_post["orbital_state"]["fidelity"], ("ACTIVE", "COAST_ANALYTIC", "COAST_NUMERIC"))
                self.assertFalse(body_post["armed"])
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
