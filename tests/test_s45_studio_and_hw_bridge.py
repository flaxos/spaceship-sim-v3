"""Sprint 45 (ADR-049) tests: Custom MFD /studio route, Hardware Panel Bridge & LED annunciators."""
from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path
import threading
import unittest
import urllib.request

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from tools.hw_panel_bridge import HardwarePanelBridge, compute_led_state, load_profile, parse_hw_line

ROOT = Path(__file__).resolve().parents[1]


class StudioAndHwBridgeTests(unittest.TestCase):
    def test_studio_static_integrity_and_hw_profile_parser(self):
        profile = load_profile()
        for key in ("BTN_CUT", "BTN_RAD_RETRACT", "BTN_PING", "BTN_JUICE", "BTN_BUS_COMBAT"):
            self.assertIn(key, profile["bindings"])

        self.assertEqual(parse_hw_line("BTN_PING=1"), ("BTN_PING", 1.0))
        self.assertEqual(parse_hw_line('{"button":"BTN_CUT","value":1}'), ("BTN_CUT", 1.0))
        self.assertIsNone(parse_hw_line("# comment"))

        leds = compute_led_state({"armed": True, "alert_condition": "RED", "drive_temp_k": 700.0, "t_warn_k": 650.0, "radiator_deployed": False, "compartments": {"breach_count": 1}})
        self.assertTrue(leds["armed"])
        self.assertTrue(leds["alert_red"])
        self.assertTrue(leds["drive_warn"])
        self.assertFalse(leds["rad_deployed"])
        self.assertTrue(leds["breach_or_fire"])

        studio_js = (ROOT / "web_cockpit" / "js" / "pages" / "studio.js").read_text(encoding="utf-8")
        self.assertIn("WIDGET_CATALOG", studio_js)
        self.assertIn("PRESETS", studio_js)
        for forbidden in (".innerHTML", ".outerHTML", "document.write(", "eval("):
            self.assertNotIn(forbidden, studio_js)

    def test_studio_route_and_live_hw_bridge_execution(self):
        async def run():
            sim = Simulation(scenario_id="encounter_01", seed=45, solo_mode=True)
            server = FlightServer(sim, 0, wire_version=VERSION_V3)
            t = threading.Thread(target=server.run, daemon=True)
            t.start()
            gw = ShipApiGateway("127.0.0.1", server.address[1], web_port=0, admin_token="s45-admin")
            bridge = None
            try:
                _h, port = await gw.start()

                def fetch(url):
                    with urllib.request.urlopen(url, timeout=3.0) as resp:
                        return resp.status, resp.read().decode("utf-8")

                st, html = await asyncio.to_thread(fetch, f"http://127.0.0.1:{port}/studio")
                self.assertEqual(st, 200)
                self.assertIn("/js/pages/studio.js", html)

                ship_id = sorted(gw.ship_snapshots.keys())[0]
                tok = gw.registry.issue_token(
                    label="esp32-panel",
                    ships=[ship_id],
                    scopes=["seat:engineering", "seat:ops", "hardware"],
                ).token
                led_buf = io.StringIO()
                bridge = HardwarePanelBridge(
                    "127.0.0.1", port, tok, ship_id,
                    profile=load_profile(),
                    claim_seats=("engineering", "ops"),
                    led_out=led_buf,
                )
                await bridge.connect()
                results = await bridge.run_simulate_script([
                    {"at_ms": 0, "button": "BTN_RAD_RETRACT", "value": 1},
                    {"at_ms": 80, "button": "BTN_PING", "value": 1},
                    {"at_ms": 140, "button": "BTN_JUICE", "value": 1},
                    {"at_ms": 200, "button": "BTN_CUT", "value": 1},  # must be denied 403 (no seat:cut!)
                ])
                self.assertTrue(results[0]["result"]["ok"])
                self.assertTrue(results[1]["result"]["ok"])
                self.assertTrue(results[2]["result"]["ok"])
                self.assertFalse(results[3]["result"]["ok"])
                self.assertEqual(results[3]["result"]["status_code"], 403)
                await asyncio.sleep(0.15)
                self.assertIsNotNone(bridge.last_leds)
                self.assertFalse(bridge.last_leds["rad_deployed"])
                self.assertGreater(len(led_buf.getvalue().splitlines()), 0)
            finally:
                if bridge is not None:
                    await bridge.close()
                await gw.close()
                server.stop()
                t.join(timeout=3.0)
                server.__exit__(None, None, None)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
