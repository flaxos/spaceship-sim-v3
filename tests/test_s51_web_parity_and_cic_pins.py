"""Sprint 51 (ADR-055) tests: Shared Multi-Crew CIC Pinning, Web Cockpit Phase 11 Parity, [?] Tooltips & Schemas."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V2, VERSION_V3, send_frame
from flight_lab.ws_client import AsyncWsClient, http_json

ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = ROOT / "web_cockpit"


def _cmd(sim, session, seq, ctype, **extra):
    msg = {"v": VERSION_V2, "type": ctype, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
    msg.update(extra)
    return session, msg


class Sprint51WebParityAndCicPinsTests(unittest.TestCase):
    def test_python_cic_pins_wire_shipos_fow_limit_and_checkpoint(self):
        sim = Simulation(scenario_id="encounter_01", seed=51, solo_mode=False)
        ship = sim.ships[sim.primary_ship_id]

        # 1. Unseated observer denied cic_pin
        acks, _ = sim.step([_cmd(sim, "obs", 1, "cic_pin", action="add", kind="WAYPOINT", position_m=[100, 0, 0])])
        self.assertEqual(acks[0]["status"], "denied")
        self.assertEqual(acks[0]["reason"], "unowned")

        # 2. Claim ops & helm seats
        sim.step([_cmd(sim, "s_ops", 1, "claim", seat="ops"), _cmd(sim, "s_helm", 1, "claim", seat="helm")])

        # 3. Direct Wire cic_pin add by Ops on coordinate + ShipOS pin by Helm
        acks, events = sim.step([
            _cmd(sim, "s_ops", 2, "cic_pin", action="add", kind="THREAT", position_m=[1200, -300, 80], label="KILLZONE"),
            _cmd(sim, "s_helm", 2, "shipos", line="pin brake 500,0,0 BRAKE_PT"),
        ])
        self.assertTrue(all(a["status"] == "accepted" for a in acks), acks)
        self.assertTrue(any(e.get("reason") == "cic_pin_changed" for e in events))
        self.assertEqual(len(ship.cic_pins), 2)
        self.assertEqual(ship.cic_pins[0]["kind"], "THREAT")
        self.assertEqual(ship.cic_pins[0]["seat"], "ops")
        self.assertEqual(ship.cic_pins[0]["label"], "KILLZONE")
        self.assertEqual(ship.cic_pins[1]["kind"], "BRAKE")
        self.assertEqual(ship.cic_pins[1]["seat"], "helm")

        # 4. FoW check: pinning an unseen / nonexistent track id is denied
        acks, _ = sim.step([_cmd(sim, "s_ops", 3, "cic_pin", action="add", kind="THREAT", target_id="ghost_unseen_ship")])
        self.assertEqual(acks[0]["status"], "denied")
        self.assertEqual(acks[0]["reason"], "target_lost")

        # 5. Enforce max 6 active pins per ship (FIFO eviction keeps urgent tactical marking unblocked)
        for i in range(4):
            acks, _ = sim.step([_cmd(sim, "s_ops", 10 + i, "cic_pin", action="add", kind="WAYPOINT", position_m=[i * 100, 0, 0], label=f"WP{i}")])
            self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(len(ship.cic_pins), 6)
        acks, _ = sim.step([_cmd(sim, "s_ops", 20, "cic_pin", action="add", kind="WAYPOINT", position_m=[999, 0, 0], label="NEWEST")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(len(ship.cic_pins), 6)
        self.assertEqual(ship.cic_pins[-1]["label"], "NEWEST")
        self.assertNotIn("KILLZONE", [p["label"] for p in ship.cic_pins])

        # 6. Checkpoint persistence: export_state -> restore_state preserves cic_pins and pin sequence
        saved = ship.export_state()
        sim2 = Simulation(scenario_id="encounter_01", seed=51, solo_mode=False)
        ship2 = sim2.ships[sim2.primary_ship_id]
        ship2.restore_state(saved, sim2.contacts)
        self.assertEqual(len(ship2.cic_pins), 6)
        self.assertEqual(ship2.cic_pins[-1]["label"], "NEWEST")

        # 7. Remove single pin + ShipOS unpin all
        pid0 = ship.cic_pins[0]["id"]
        acks, _ = sim.step([_cmd(sim, "s_ops", 21, "cic_pin", action="remove", pin_id=pid0)])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(len(ship.cic_pins), 5)
        acks, _ = sim.step([_cmd(sim, "s_helm", 22, "shipos", line="unpin all")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(len(ship.cic_pins), 0)

        # 8. Sector sandbox Wire budget stays <= 15,000 B
        sb = Simulation(scenario_id="sector_sandbox_v2", seed=7)
        for _ in range(30):
            sb.step([])
        raw = send_frame(sb.snapshot_for(sb.primary_ship_id))
        self.assertLessEqual(len(raw), 15_000, f"sector_sandbox_v2 snapshot grew to {len(raw)} B")

    def test_web_static_parity_tooltips_and_schemas(self):
        # Strict Modern Web Guidance DOM sink hygiene across all Web Cockpit JS
        js_files = sorted(WEB_ROOT.rglob("*.js"))
        self.assertGreaterEqual(len(js_files), 11)
        for jf in js_files:
            txt = jf.read_text(encoding="utf-8")
            for forbidden in (".innerHTML", ".outerHTML", "document.write(", "eval("):
                self.assertNotIn(forbidden, txt, f"unsafe sink {forbidden!r} in {jf}")

        # Verify tooltips.js Modern Web Guidance attributes & fallback
        tips_txt = (WEB_ROOT / "js" / "tooltips.js").read_text(encoding="utf-8")
        for token in ('popover: "hint"', "interestfor:", "popovertarget:", 'popovertargetaction: "show"', "aria-expanded", "beforetoggle", "TELEMETRY_TIPS"):
            self.assertIn(token, tips_txt)

        # Verify Phase 11 Web Components & Station upgrades
        comp_txt = (WEB_ROOT / "js" / "components.js").read_text(encoding="utf-8")
        for token in ("expanse-braking-bar", "TAIL-FIRST", "RETRO LOCK", "pin-drop", "SHIP-REL", "TGT-REL", "INERTIAL", "cic_pins"):
            self.assertIn(token, comp_txt)

        css_txt = (WEB_ROOT / "css" / "expanse.css").read_text(encoding="utf-8")
        self.assertIn("@supports (position-area: block-end)", css_txt)
        self.assertIn("@supports not (position-area: block-end)", css_txt)

        self.assertIn("optics_cam", (WEB_ROOT / "js" / "pages" / "ops.js").read_text(encoding="utf-8"))
        self.assertIn("OPTICS TRIP", (WEB_ROOT / "js" / "pages" / "engineering.js").read_text(encoding="utf-8"))
        self.assertIn("cic_command_wall", (WEB_ROOT / "js" / "pages" / "studio.js").read_text(encoding="utf-8"))
        term_txt = (WEB_ROOT / "js" / "pages" / "term.js").read_text(encoding="utf-8")
        for verb in ('"shakedown"', '"shutter"', '"camwall"', '"pin"', '"unpin"'):
            self.assertIn(verb, term_txt)

        # Validate OpenAPI 3.1 & AsyncAPI 3.0 JSON schemas
        openapi = json.loads((ROOT / "docs" / "openapi_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(openapi["info"]["version"], "1.1.0")
        for schema_name in ("CicPin", "CicPinAction", "NavGuidance", "BridgeArchitectureState", "ShakedownState"):
            self.assertIn(schema_name, openapi["components"]["schemas"])

        asyncapi = json.loads((ROOT / "docs" / "asyncapi_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(asyncapi["info"]["version"], "1.1.0")
        self.assertIn("cic_pin_changed", asyncapi["channels"]["stream"]["messages"]["ShipEvent"]["summary"])

    def test_mixed_godot_and_web_cic_pins_and_bridge_parity_replay(self):
        """Mixed headless Godot Helm + concurrent Web Ops/Command/Helm/Observer exchange CIC pins & bridge controls with bit-exact replay."""
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                trace_path = Path(tmp) / "mixed_s51.jsonl"
                godot_script = Path(tmp) / "godot_s51.json"
                godot_script.write_text(json.dumps([
                    {"wait": {"role": "observer"}},
                    {"key": "Enter", "down": True},
                    {"key": "Enter", "down": False, "wait": {"role": "pilot"}},
                    {"after_ms": 1500, "quit": True},
                ]), encoding="utf-8")

                sim = Simulation(scenario_id="encounter_01", seed=51, solo_mode=False)
                trace_f = open(trace_path, "w", encoding="utf-8")
                server = FlightServer(sim, 0, trace=trace_f, wire_version=VERSION_V3)
                sim_port = server.address[1]
                t = threading.Thread(target=server.run, daemon=True)
                t.start()
                gw = ShipApiGateway("127.0.0.1", sim_port, web_port=0, admin_token="s51-admin")
                godot_proc = None
                try:
                    _h, web_port = await gw.start()
                    ship_id = sorted(gw.ship_snapshots.keys())[0]

                    # Verify /js/tooltips.js served 200 OK
                    def fetch(url):
                        with urllib.request.urlopen(url, timeout=3.0) as resp:
                            return resp.status, resp.read()

                    st_code, body = await asyncio.to_thread(fetch, f"http://127.0.0.1:{web_port}/js/tooltips.js")
                    self.assertEqual(st_code, 200)
                    self.assertIn(b"createToggletip", body)

                    # Verify Gateway SECTION_KEYS include Phase 11 telemetry
                    code, _, nav_sec = await asyncio.to_thread(
                        http_json, f"http://127.0.0.1:{web_port}/api/v1/ships/{ship_id}/sections/navigation", token="s51-admin"
                    )
                    self.assertEqual(code, 200)
                    for key in ("nav_guidance", "cic_pins", "bridge_class", "bridge_shutter_closed", "cam_wall_mode", "optics_status"):
                        self.assertIn(key, nav_sec)

                    godot_proc = subprocess.Popen(
                        [
                            "godot", "--headless", "--path", str(ROOT / "cockpit"), "--",
                            "--host", "127.0.0.1", "--port", str(sim_port),
                            "--station", "helm", "--fps", "60",
                            "--key-script", str(godot_script),
                        ],
                        cwd=ROOT,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )

                    tok_ops = gw.registry.issue_token(label="web-ops", ships=[ship_id], scopes=["seat:ops", "shipos:exec"]).token
                    tok_cmd = gw.registry.issue_token(label="web-cmd", ships=[ship_id], scopes=["seat:command", "shipos:exec"]).token
                    tok_obs = gw.registry.issue_token(label="web-obs", ships=[ship_id], scopes=["observer"]).token

                    ws_ops = AsyncWsClient("127.0.0.1", web_port)
                    ws_cmd = AsyncWsClient("127.0.0.1", web_port)
                    ws_obs = AsyncWsClient("127.0.0.1", web_port)
                    origin = f"http://127.0.0.1:{web_port}"

                    for cws, tok in ((ws_ops, tok_ops), (ws_cmd, tok_cmd), (ws_obs, tok_obs)):
                        self.assertEqual(await cws.connect(origin=origin), 101)
                        await cws.send_json({"type": "auth", "token": tok})
                        self.assertEqual((await cws.recv_json())["type"], "auth_ok")

                    await asyncio.sleep(0.55)

                    async def wait_ack(cws, cid):
                        deadline = time.monotonic() + 2.5
                        while time.monotonic() < deadline:
                            m = await cws.recv_json(timeout=1.0)
                            if m and m.get("type") == "cmd_ack" and m.get("cmd_id") == cid:
                                return m
                        raise AssertionError(f"missing cmd_ack {cid}")

                    # Observer cannot drop CIC pins
                    await ws_obs.send_json({"type": "cmd", "cmd_id": "obs1", "ship_id": ship_id, "action": "cic_pin", "payload": {"action": "add", "kind": "WAYPOINT", "position_m": [1, 2, 3]}})
                    obs_ack = await wait_ack(ws_obs, "obs1")
                    self.assertFalse(obs_ack["ok"])
                    self.assertEqual(obs_ack["status_code"], 403)

                    # Claim Ops + Command, drop pins, and toggle bridge shutter & AFT_RETRO cam wall from seated Ops!
                    await ws_ops.send_json({"type": "cmd", "cmd_id": "o1", "ship_id": ship_id, "action": "claim", "payload": {"seat": "ops"}})
                    await ws_cmd.send_json({"type": "cmd", "cmd_id": "c1", "ship_id": ship_id, "action": "claim", "payload": {"seat": "command"}})
                    self.assertTrue((await wait_ack(ws_ops, "o1"))["ok"])
                    self.assertTrue((await wait_ack(ws_cmd, "c1"))["ok"])

                    await ws_ops.send_json({"type": "cmd", "cmd_id": "o2", "ship_id": ship_id, "action": "cic_pin", "payload": {"action": "add", "kind": "THREAT", "position_m": [800, 150, -40], "label": "FLANK_A"}})
                    await ws_cmd.send_json({"type": "shipos", "cmd_id": "c2", "ship_id": ship_id, "line": "pin brake 300,0,0 STOP_1"})
                    await ws_ops.send_json({"type": "cmd", "cmd_id": "o3", "ship_id": ship_id, "action": "engineering", "payload": {"action": "bridge_shutter", "params": {"closed": True}}})
                    await ws_ops.send_json({"type": "cmd", "cmd_id": "o4", "ship_id": ship_id, "action": "engineering", "payload": {"action": "cam_wall_mode", "params": {"mode": "AFT_RETRO"}}})

                    for cws, cid in ((ws_ops, "o2"), (ws_cmd, "c2"), (ws_ops, "o3"), (ws_ops, "o4")):
                        ack_m = await wait_ack(cws, cid)
                        self.assertTrue(ack_m["ok"], ack_m)

                    await asyncio.sleep(0.15)
                    code, _, snap = await asyncio.to_thread(
                        http_json, f"http://127.0.0.1:{web_port}/api/v1/ships/{ship_id}/snapshot", token="s51-admin"
                    )
                    self.assertEqual(code, 200)
                    self.assertTrue(snap["bridge_shutter_closed"])
                    self.assertEqual(snap["cam_wall_mode"], "AFT_RETRO")
                    pins = snap.get("cic_pins", [])
                    self.assertEqual(len(pins), 2)
                    self.assertEqual({p["label"] for p in pins}, {"FLANK_A", "STOP_1"})

                    # Remove first pin and confirm synced removal
                    await ws_cmd.send_json({"type": "cmd", "cmd_id": "c3", "ship_id": ship_id, "action": "cic_pin", "payload": {"action": "remove", "pin_id": pins[0]["id"]}})
                    self.assertTrue((await wait_ack(ws_cmd, "c3"))["ok"])

                    await asyncio.sleep(0.12)
                    code, _, snap2 = await asyncio.to_thread(
                        http_json, f"http://127.0.0.1:{web_port}/api/v1/ships/{ship_id}/snapshot", token="s51-admin"
                    )
                    self.assertEqual(len(snap2.get("cic_pins", [])), 1)

                    for cws in (ws_ops, ws_cmd, ws_obs):
                        await cws.close()
                    godot_proc.wait(timeout=8.0)
                finally:
                    if godot_proc is not None and godot_proc.poll() is None:
                        godot_proc.terminate()
                        godot_proc.wait(timeout=3.0)
                    await gw.close()
                    server.stop()
                    t.join(timeout=3.0)
                    server.__exit__(None, None, None)
                    trace_f.close()

                # Deterministic bit-exact flight_lab.replay verification
                self.assertGreater(replay(trace_path), 30)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
