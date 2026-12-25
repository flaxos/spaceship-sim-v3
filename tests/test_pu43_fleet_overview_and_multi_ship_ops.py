"""PU-43 Verification: Fleet Overview REST Enrichment, FoW Isolation & 1-Click Bridge Switch CDP (ADR-131)."""
from __future__ import annotations

from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import (  # noqa: E402
    _LiveGwThread,
    _cdp_cmd,
    _http_json,
)
from tests.test_pu39_simple_vs_advanced_ui import _open_chrome  # noqa: E402


class TestPu43FleetOverviewAndMultiShipOps(unittest.TestCase):
    def test_01_gateway_ships_fleet_fields_and_fow_isolation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu43_api_") as td:
            gw = _LiveGwThread(Path(td) / "pu43.db", seed=4301)
            gw.start()
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                obs_tok = gw.extra.get("obs_token", "")
                st, doc = _http_json(
                    f"{gw.url}/api/v2/ships?controllable=true",
                    headers={"Authorization": f"Bearer {tok}"},
                )
                self.assertEqual(st, 200, doc)
                ships = doc.get("ships") or []
                self.assertGreaterEqual(len(ships), 1)
                h0 = next(s for s in ships if s["ship_id"] == "hesper_01")
                for key in (
                    "main_fuel_kg",
                    "main_fuel_cap_kg",
                    "cargo_mass_kg",
                    "cargo_cap_kg",
                    "hull_integrity",
                    "primary_body_id",
                    "docked_station_name",
                    "active_plan_status",
                    "active_charter_status",
                    "attention_level",
                ):
                    self.assertIn(key, h0, f"Missing PU-43 fleet field {key}")
                self.assertEqual(h0["attention_level"], "OK")
                self.assertGreater(h0["main_fuel_kg"], 0.0)

                if obs_tok:
                    st_o, doc_o = _http_json(
                        f"{gw.url}/api/v2/ships?controllable=true",
                        headers={"Authorization": f"Bearer {obs_tok}"},
                    )
                    self.assertEqual(st_o, 200)
                    self.assertEqual(doc_o.get("ships"), [], "Observer must see zero controllable ships")
            finally:
                gw.stop()

    def test_02_fleet_overview_cards_and_take_bridge_switch_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu43_cdp_") as td:
            gw = _LiveGwThread(Path(td) / "pu43_cdp.db", seed=4302)
            gw.start()
            prof_dir = Path(td) / "chrome_prof"
            prof_dir.mkdir(exist_ok=True)
            with socket.socket() as s_tmp:
                s_tmp.bind(("127.0.0.1", 0))
                dbg_port = s_tmp.getsockname()[1]
            proc, ws_url = _open_chrome(chrome, prof_dir, dbg_port, 1440, 960)
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                adm_tok = gw.creds["accounts"]["admin"]["token"]
                # Spawn a second controllable ship so multi-ship Fleet Overview has >=2 ships
                st_sp, sp_doc = _http_json(
                    f"{gw.url}/api/v2/admin/ships",
                    method="POST",
                    headers={"Authorization": f"Bearer {adm_tok}"},
                    body={"hull_id": "kestrel_recon", "station_id": "ceres_high_depot", "drive_profile": "epstein_torch"},
                )
                self.assertEqual(st_sp, 200, sp_doc)
                new_sid = sp_doc["ship_id"]

                _cdp_cmd(ws_url, "Runtime.enable")
                _cdp_cmd(ws_url, "Page.enable")
                _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe#token={tok}&admin_token={adm_tok}&ship=hesper_01"})
                time.sleep(1.8)

                res = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": f"""(async () => {{
                        const det = document.getElementById('puFleetOverviewDetails');
                        det.open = true;
                        document.getElementById('puFleetRefreshBtn').click();
                        await new Promise(r => setTimeout(r, 350));
                        const cards = [...document.querySelectorAll('#puFleetCardsGrid .pu-fleet-card')];
                        const takeBtn = cards.map(c => c.querySelector('button.green')).find(b => b && b.textContent === 'TAKE BRIDGE');
                        const initialShip = document.getElementById('puShipSelect')?.value || '';
                        let switchedShip = initialShip;
                        if (takeBtn) {{
                            takeBtn.click();
                            await new Promise(r => setTimeout(r, 600));
                            switchedShip = document.getElementById('puShipSelect')?.value || '';
                        }}
                        return {{ cardCount: cards.length, initialShip, switchedShip, newSid: {new_sid!r} }};
                    }})()""",
                }).get("result", {}).get("value") or {}
                self.assertGreaterEqual(res.get("cardCount", 0), 2, res)
                self.assertEqual(res.get("initialShip"), "hesper_01", res)
                self.assertNotEqual(res.get("switchedShip"), "hesper_01", res)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
