"""Sprint 77 automated tests: Captain's Pad, Custom MFD Studio, ShipOS Terminal, Launcher & Replay parity."""

from __future__ import annotations

import asyncio
import json
import pathlib
import subprocess
import sys
import threading
import unittest

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.ws_client import http_json

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB_ROOT = ROOT / "web_cockpit"


class TestSprint77CommandStudioReplayParity(unittest.TestCase):
    def test_web_command_pad_combat_strip_labels_and_seat_ownership(self) -> None:
        src = (WEB_ROOT / "js" / "pages" / "command.js").read_text(encoding="utf-8")
        for topic in ('"weapons"', '"thermal"', '"compartments"'):
            self.assertIn(topic, src)
        for token in (
            "CMD: YOUR STATION",
            "CMD: HELD BY OTHER",
            "CMD: OPEN",
            "FIRE-CONTROL LOCK",
            "INCOMING THREATS",
            "PDC BATTERY",
            "DRIVE / HULL ATMO",
            "contactLabel",
            "deckLabel",
            "factionLabel",
            "visually-hidden",
            'role: "status"',
        ):
            self.assertIn(token, src)
        self.assertNotIn("innerHTML", src)
        self.assertNotIn("insertAdjacentHTML", src)

    def test_web_studio_fire_control_widget_preset_and_clock(self) -> None:
        src = (WEB_ROOT / "js" / "pages" / "studio.js").read_text(encoding="utf-8")
        for token in (
            "fire_control:",
            "FIRE CONTROL & INCOMING THREATS",
            "valkyrie_combat_wall:",
            "Valkyrie Knife-Fight Wall",
            "designate:",
            "salvo_2:",
            "pdc_burst:",
            "pdc_both:",
            "fc-progress",
            "aria-labelledby",
            "data-threat-priority",
            "formatMissionClock",
        ):
            self.assertIn(token, src)
        self.assertNotIn("T${a.tick", src)
        self.assertNotIn("innerHTML", src)

    def test_web_hub_and_term_combat_parity(self) -> None:
        hub_src = (WEB_ROOT / "js" / "pages" / "hub.js").read_text(encoding="utf-8")
        self.assertIn("contactLabel", hub_src)
        self.assertIn("COMBAT / LOCK", hub_src)
        self.assertIn("12 widgets", hub_src)
        self.assertNotIn("innerHTML", hub_src)

        term_src = (WEB_ROOT / "js" / "pages" / "term.js").read_text(encoding="utf-8")
        for verb in ("lock", "designate", "unlock", "salvo", "pdcburst", "flak", "pdcprio", "rocket", "missile", "ordnance", "handoff"):
            self.assertIn(f'"{verb}"', term_src)
        self.assertIn('"salvo 2"', term_src)
        self.assertNotIn("innerHTML", term_src)

        css_src = (WEB_ROOT / "css" / "expanse.css").read_text(encoding="utf-8")
        self.assertIn(".visually-hidden", css_src)

    def test_launcher_exposes_campaign_and_sandbox_one_command_modes(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "flight_lab.launch", "--help"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        for flag in ("--campaign", "--campaign-mission", "--sandbox", "--knife-fight", "--salvage-job", "--crew-shakedown"):
            self.assertIn(flag, proc.stdout)

    def test_gateway_serves_upgraded_pages_and_combat_sections_live(self) -> None:
        async def _run() -> None:
            sim = Simulation("knife_fight_01", seed=77)
            srv = FlightServer(sim, 0, wire_version=3)
            sim_port = srv.address[1]
            t = threading.Thread(target=srv.run, daemon=True)
            t.start()
            gw = ShipApiGateway(
                "127.0.0.1",
                sim_port,
                web_bind="127.0.0.1",
                web_port=0,
                admin_token="s77-test-admin",
            )
            _host, web_port = await gw.start()
            try:
                base = f"http://127.0.0.1:{web_port}"
                await asyncio.sleep(0.2)
                code, _hdrs, ships_body = await asyncio.to_thread(http_json, f"{base}/api/v1/ships", token="s77-test-admin")
                self.assertEqual(code, 200)
                ship_id = ships_body["ships"][0]["ship_id"]
                for sec in ("weapons", "command", "thermal", "compartments"):
                    sc, _, body = await asyncio.to_thread(http_json, f"{base}/api/v1/ships/{ship_id}/sections/{sec}", token="s77-test-admin")
                    self.assertEqual(sc, 200, f"section {sec} failed")
                    self.assertEqual(body.get("ship_id"), ship_id)
            finally:
                await gw.close()
                srv.stop()
                t.join(timeout=2.0)
                srv.__exit__(None, None, None)

        asyncio.run(_run())

    def test_sector_sandbox_v2_wire_snapshot_within_15kb_budget(self) -> None:
        sim = Simulation("sector_sandbox_v2")
        raw = json.dumps(sim.snapshot(), separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(raw), 15_000, f"sector_sandbox_v2 snapshot grew to {len(raw)} B")


if __name__ == "__main__":
    unittest.main()
