"""Sprint 78 automated tests: OpenAPI/AsyncAPI v1.2 sync, gateway summary debrief projection,
shared Web debrief banner wiring, topbar ship display labels, and Wire v=3 budget guard."""

import asyncio
import json
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from flight_lab.api_gateway import SECTION_KEYS, ShipApiGateway
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation

ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = ROOT / "web_cockpit"


class TestSprint78DebriefOpenApiLobbyBriefings(unittest.TestCase):
    def test_openapi_and_asyncapi_v1_2_schemas(self):
        openapi = json.loads((ROOT / "docs" / "openapi_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(openapi["openapi"], "3.1.0")
        self.assertEqual(openapi["info"]["version"], "1.2.0")
        schemas = openapi["components"]["schemas"]
        for name in (
            "FireControlLock",
            "IncomingThreat",
            "PdcTurretStatus",
            "SalvageJob",
            "SalvageReceipt",
            "MissionDebrief",
            "CicPin",
            "NavGuidance",
            "BridgeArchitectureState",
            "ShakedownState",
        ):
            self.assertIn(name, schemas, f"Missing OpenAPI schema {name}")
        debrief_props = schemas["MissionDebrief"]["properties"]
        for field in ("outcome", "finish_tick", "sim_time_s", "main_fuel_remaining_kg", "drive_temp_k"):
            self.assertIn(field, debrief_props)

        actions_desc = json.dumps(openapi["paths"]["/api/v1/ships/{ship_id}/actions"])
        for action_name in ("designate", "launch_salvo", "pdc_burst", "pdc_priority", "grapple", "winch_mode", "release_tether"):
            self.assertIn(action_name, actions_desc)

        asyncapi = json.loads((ROOT / "docs" / "asyncapi_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(asyncapi["asyncapi"], "3.0.0")
        self.assertEqual(asyncapi["info"]["version"], "1.2.0")
        async_text = json.dumps(asyncapi)
        for token in ("lock_acquired", "salvo_ripple_queued", "cargo_received", "designate", "launch_salvo", "debrief"):
            self.assertIn(token, async_text)

    def test_summary_section_keys_include_debrief_and_salvage(self):
        summary_keys = set(SECTION_KEYS["summary"])
        for key in (
            "finished",
            "outcome",
            "debrief",
            "main_fuel_kg",
            "drive_temp_k",
            "policy_shots",
            "policy_intercepts",
            "salvage_job",
            "salvage_receipt",
            "credits",
        ):
            self.assertIn(key, summary_keys)

    def test_live_gateway_summary_projects_finished_debrief_and_specs_v1_2(self):
        async def run():
            sim = Simulation("campaign_m05", seed=105, solo_mode=True)
            srv = FlightServer(sim, 0, wire_version=3)
            sim_port = srv.address[1]
            t = threading.Thread(target=srv.run, daemon=True)
            t.start()
            gw = ShipApiGateway("127.0.0.1", sim_port, web_port=0, admin_token="s78-admin")
            try:
                _h, web_port = await gw.start()

                def req_json(path, *, method="GET", body=None, token="s78-admin"):
                    headers = {"Authorization": f"Bearer {token}"}
                    data = None
                    if body is not None:
                        data = json.dumps(body).encode("utf-8")
                        headers["Content-Type"] = "application/json"
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{web_port}{path}",
                        data=data,
                        headers=headers,
                        method=method,
                    )
                    with urllib.request.urlopen(req, timeout=4.0) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))

                # Specs served live from gateway report v1.2.0
                st, spec = await asyncio.to_thread(req_json, "/api/v1/openapi.json")
                self.assertEqual(st, 200)
                self.assertEqual(spec["info"]["version"], "1.2.0")
                self.assertIn("MissionDebrief", spec["components"]["schemas"])

                st, aspec = await asyncio.to_thread(req_json, "/api/v1/asyncapi.json")
                self.assertEqual(st, 200)
                self.assertEqual(aspec["info"]["version"], "1.2.0")

                # Wait for campaign_m05 inspection hail (tick >= 15) and resolve via Command hail_reply -> COMPLIED_TOLL
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    snap = gw.ship_snapshots.get("rocinante", {})
                    if snap.get("active_hail"):
                        break
                    await asyncio.sleep(0.05)
                self.assertIsNotNone(gw.ship_snapshots.get("rocinante", {}).get("active_hail"))

                st, ack = await asyncio.to_thread(
                    req_json, "/api/v1/ships/rocinante/seats/command/claim", method="POST", body={}
                )
                self.assertEqual(st, 200)
                self.assertTrue(ack.get("ok"))

                st, reply_ack = await asyncio.to_thread(
                    req_json,
                    "/api/v1/ships/rocinante/actions",
                    method="POST",
                    body={"type": "hail_reply", "hail_id": "m05_inspection_trap", "choice": "comply"},
                )
                self.assertEqual(st, 200)
                self.assertTrue(reply_ack.get("ok"))

                deadline = time.monotonic() + 5.0
                summary = {}
                while time.monotonic() < deadline:
                    st, summary = await asyncio.to_thread(req_json, "/api/v1/ships/rocinante/sections/summary")
                    self.assertEqual(st, 200)
                    if summary.get("finished") and isinstance(summary.get("debrief"), dict):
                        break
                    await asyncio.sleep(0.05)

                self.assertTrue(summary.get("finished"), f"Expected finished=True in summary: {summary}")
                self.assertEqual(summary.get("outcome"), "COMPLIED_TOLL")
                debrief = summary.get("debrief")
                self.assertIsInstance(debrief, dict)
                self.assertEqual(debrief.get("outcome"), "COMPLIED_TOLL")
                self.assertIn("main_fuel_remaining_kg", debrief)
                self.assertIn("drive_temp_k", debrief)
                self.assertIn("sim_time_s", debrief)
                self.assertIsNotNone(summary.get("main_fuel_kg"))
                self.assertIsNotNone(summary.get("drive_temp_k"))
            finally:
                await gw.close()
                srv.stop()
                t.join(timeout=3.0)
                srv.__exit__(None, None, None)

        asyncio.run(run())

    def test_web_shell_debrief_banner_and_safe_dom(self):
        shell_js = (WEB_ROOT / "js" / "shell.js").read_text(encoding="utf-8")
        for token in (
            "mission-debrief-banner",
            "debrief-dismiss-btn",
            "outcomeLabel",
            "contactLabel",
            "topbar-debrief",
            'role: "status"',
            "dismissedDebriefKey",
        ):
            self.assertIn(token, shell_js)
        self.assertNotIn(".innerHTML", shell_js)
        self.assertNotIn("insertAdjacentHTML", shell_js)

        css = (WEB_ROOT / "css" / "expanse.css").read_text(encoding="utf-8")
        for token in (".topbar-debrief", ".topbar-debrief.warn", ".topbar-debrief.danger", ".debrief-summary"):
            self.assertIn(token, css)

    def test_all_14_campaign_manifests_have_narrative_briefings(self):
        for i in range(1, 15):
            sid = f"campaign_m{i:02d}"
            path = ROOT / "flight_lab" / "scenarios" / "manifests" / f"{sid}.json"
            self.assertTrue(path.exists(), f"Missing manifest {path}")
            data = json.loads(path.read_text(encoding="utf-8"))
            brief = (data.get("narrative") or {}).get("briefing", "").strip()
            self.assertGreater(len(brief), 40, f"Empty/short briefing in {sid}")

    def test_sector_sandbox_v2_wire_snapshot_budget(self):
        sim = Simulation("sector_sandbox_v2")
        payload = json.dumps(sim.snapshot(), separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(payload), 15000, f"Wire snapshot exceeded 15,000 B: {len(payload)} B")


if __name__ == "__main__":
    unittest.main()
