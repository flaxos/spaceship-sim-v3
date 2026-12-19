"""PU-18 (ADR-092) verification: 50-scenario audit, mission_brief/status, stranded loss, Wire v3 static zero-delta, and PU controllable ship dropdown API."""

from __future__ import annotations

import asyncio
import json
import socket
import tempfile
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

from flight_lab.mission_brief import build_mission_brief
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.scheduler import HybridShipNode
from flight_lab.wire import VERSION_V3, LineBuffer, apply_v3_frame, send_frame
from tools.audit_scenarios import audit_all


def _http_json(url: str, *, token: str = "") -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, headers=headers, method="GET")
    with urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class TestPU18MissionAuditAndBrief(unittest.TestCase):
    def test_01_all_50_scenarios_pass_strict_audit(self) -> None:
        reports, errors = audit_all(strict=True)
        self.assertGreaterEqual(len(reports), 50)
        self.assertEqual(errors, [], f"Strict scenario audit failures: {errors}")

    def test_02_campaign_m01_requires_towing_barge_and_m04_has_45s_hail_window(self) -> None:
        # campaign_m01: empty dock at ceres_berth must NOT win
        sim1 = Simulation("campaign_m01", seed=0)
        berth = sim1.primary_ship.docking.berth
        self.assertIsNotNone(berth)
        sim1.primary_ship.docking.state = "HARD_LATCH"
        sim1.primary_ship.tether.state = "FREE"
        sim1.primary_ship.tether.target_id = None
        sim1.step()
        self.assertFalse(sim1.finished, "Empty-hull dock at ceres_berth must not win campaign_m01")

        # Attaching prospect_barge_01 towed to ceres_berth while docked MUST win
        b_pos = list(sim1._find_contact("ceres_berth")["position_m"])
        sim1.primary_ship.motion.position = tuple(b_pos)
        sim1._find_contact("prospect_barge_01")["position_m"] = [b_pos[0] + 15.0, b_pos[1], b_pos[2]]
        sim1.primary_ship.tether.state = "ATTACHED"
        sim1.primary_ship.tether.target_id = "prospect_barge_01"
        sim1.primary_ship.tether.rest_length_m = 20.0
        sim1.step()
        self.assertTrue(sim1.finished)
        self.assertEqual(sim1.outcome, "VICTORY")

        # campaign_m04: picket hail gives >= 45 s (2700 ticks)
        sim4 = Simulation("campaign_m04", seed=0)
        hails = sim4.manifest["narrative"]["hails"]
        picket = next(h for h in hails if h["id"] == "m04_picket_challenge")
        self.assertGreaterEqual(int(picket["timeout_ticks"]), 2700)

        # campaign_m12: mission_status surfaces low fuel, refuel cache landmark & 5400 s deadline
        sim12 = Simulation("campaign_m12", seed=0)
        sn12 = sim12.snapshot_for(sim12.primary_ship_id)
        ms12 = sn12["mission_status"]
        self.assertIn("LOW_FUEL", ms12.get("warn", []))
        self.assertEqual(ms12.get("dl_s"), 5400)
        self.assertIn("Refuel Cache Alpha", ms12.get("step", ""))

    def test_03_stranded_out_of_fuel_triggers_only_when_empty_and_not_coasting_in(self) -> None:
        # Case A: empty tanks & stationary outside beacon -> STRANDED_OUT_OF_FUEL after 600 ticks
        sim = Simulation("flight_lab_01", seed=0)
        sim.primary_ship.systems.main_fuel_kg = 0.0
        sim.primary_ship.systems.rcs_fuel_kg = 0.0
        sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
        for _ in range(599):
            sim.step()
        self.assertFalse(sim.finished)
        sim.step()
        self.assertTrue(sim.finished)
        self.assertEqual(sim.outcome, "STRANDED_OUT_OF_FUEL")

        # Case B: empty tanks but coasting cleanly toward beacon -> must NOT falsely strand
        sim_coast = Simulation("flight_lab_01", seed=0)
        sim_coast.primary_ship.systems.main_fuel_kg = 0.0
        sim_coast.primary_ship.systems.rcs_fuel_kg = 0.0
        b_pos = tuple(sim_coast._find_contact("approach_beacon")["position_m"])
        mag = (b_pos[0] ** 2 + b_pos[1] ** 2 + b_pos[2] ** 2) ** 0.5
        sim_coast.primary_ship.motion.velocity = (b_pos[0] / mag * 4.0, b_pos[1] / mag * 4.0, b_pos[2] / mag * 4.0)
        for _ in range(620):
            sim_coast.step()
            if sim_coast.finished:
                break
        self.assertNotEqual(sim_coast.outcome, "STRANDED_OUT_OF_FUEL")

        # Case C: shakedown_00 (unlimited_rcs) never fails as stranded
        sim_shk = Simulation("shakedown_00", seed=0)
        sim_shk.primary_ship.systems.main_fuel_kg = 0.0
        for _ in range(650):
            sim_shk.step()
        self.assertFalse(sim_shk.finished)

    def test_04_wire_v3_delivers_static_mission_brief_with_zero_delta_overhead(self) -> None:
        sim = Simulation("sector_sandbox_v2", seed=0)
        raw_sb = send_frame(sim.snapshot())
        self.assertLessEqual(len(raw_sb), 15_000, f"sector_sandbox_v2 raw snapshot grew to {len(raw_sb)} B")

        with FlightServer(sim, 0, wire_version=VERSION_V3) as srv:
            port = srv.address[1]
            with socket.create_connection(("127.0.0.1", port), timeout=3.0) as sock:
                sock.settimeout(0.5)
                buf = LineBuffer()
                hello = None
                snap = None
                for _ in range(15):
                    srv._poll(0.03)
                    try:
                        chunk = sock.recv(16384)
                    except (socket.timeout, TimeoutError):
                        chunk = b""
                    if chunk:
                        for rec, _raw in buf.feed(chunk):
                            if rec.get("type") == "hello":
                                hello = rec
                            elif rec.get("type") in ("snapshot", "delta"):
                                snap = apply_v3_frame(snap or {}, rec, (hello or {}).get("static_meta", {}))
                    if hello and snap:
                        break
                self.assertIsNotNone(hello)
                self.assertIsNotNone(snap)
                mb = hello["static_meta"]["scenario"].get("mission_brief")
                self.assertIsInstance(mb, dict)
                self.assertEqual(mb["mission_id"], "sector_sandbox_v2")
                self.assertTrue(mb["win_conditions"])
                self.assertTrue(mb["loss_conditions"])
                self.assertEqual(snap["mission_brief"]["mission_id"], "sector_sandbox_v2")
                self.assertIn("step", snap["mission_status"])
                self.assertIn("sit", snap["mission_status"])

    def test_05_pu_ships_endpoint_lists_controllable_player_ships_and_filters_observers(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                db = Path(td) / "pu18_ships.db"
                world, tokens = create_ceres_universe(db, seed=1818)
                cap_tok = tokens["accounts"]["captain"]["token"]

                # Spawn a second controllable player ship owned by acc_captain + an observer-only ship
                world.runtime.spawn_ship("kestrel_02", "kestrel_recon", owner_account_id="acc_captain")
                world.scheduler.add_node(HybridShipNode(
                    ship_id="kestrel_02",
                    primary_body_id="ceres",
                    epoch_ns=world.runtime.clock.sim_time_ns,
                    position_m=(700_000.0, 4_000.0, 0.0),
                    velocity_mps=(0.0, 299.1, 0.0),
                    profile=get_propulsion_profile("ceres_courier_ntr"),
                    fidelity="ACTIVE",
                ))
                world.runtime.spawn_ship("observer_vessel_03", "heavy_tug", owner_account_id="acc_admin")
                world.auth.grant_ship_role("acc_admin", "observer_vessel_03", "acc_captain", "OBSERVER")

                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    bind_host="127.0.0.1",
                    port=0,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy,
                    service_handler=world.services,
                    comms_handler=world.comms,
                    logistics_handler=world.logistics,
                )
                _, port = await gw.start()
                try:
                    st_all, body_all = await asyncio.to_thread(
                        _http_json, f"http://127.0.0.1:{port}/api/v2/ships", token=cap_tok
                    )
                    self.assertEqual(st_all, 200)
                    by_id = {r["ship_id"]: r for r in body_all["ships"]}
                    self.assertIn("hesper_01", by_id)
                    self.assertIn("kestrel_02", by_id)
                    self.assertIn("observer_vessel_03", by_id)
                    self.assertTrue(by_id["hesper_01"]["controllable"])
                    self.assertTrue(by_id["kestrel_02"]["controllable"])
                    self.assertFalse(by_id["observer_vessel_03"]["controllable"])
                    self.assertEqual(by_id["kestrel_02"]["display_name"], "Kestrel 02")
                    self.assertEqual(body_all["ships"][-1]["ship_id"], "observer_vessel_03")

                    st_ctrl, body_ctrl = await asyncio.to_thread(
                        _http_json, f"http://127.0.0.1:{port}/api/v2/ships?controllable=true", token=cap_tok
                    )
                    self.assertEqual(st_ctrl, 200)
                    ctrl_ids = [r["ship_id"] for r in body_ctrl["ships"]]
                    self.assertEqual(ctrl_ids, ["hesper_01", "kestrel_02"])

                    # Live Chrome headless verification of #puShipSelect dropdown switching between controllable ships
                    import shutil
                    chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser") or ""
                    if chrome_bin:
                        from tools.tactical_browser_smoke import chrome as cdp_chrome
                        async with cdp_chrome(chrome_bin, Path(td), "pu18-ships") as browser:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440,
                                height=960,
                                deviceScaleFactor=1,
                                mobile=False,
                            )
                            await browser.navigate(f"http://127.0.0.1:{port}/universe#token={cap_tok}&ship=hesper_01")
                            await browser.wait(
                                "(() => { const s = document.getElementById('puShipSelect'); return Boolean(s && !s.hidden && s.options.length >= 2); })()",
                                "puShipSelect populated",
                                timeout=10.0,
                            )
                            opts = await browser.evaluate(
                                "(() => [...document.getElementById('puShipSelect').options].map(o => o.value))()"
                            )
                            self.assertEqual(opts, ["hesper_01", "kestrel_02"])
                            await browser.evaluate(
                                "(() => { const s = document.getElementById('puShipSelect'); s.value = 'kestrel_02'; s.dispatchEvent(new Event('change', {bubbles:true})); })()"
                            )
                            await browser.wait(
                                "(document.getElementById('puShipPill')?.textContent || '').toUpperCase().includes('KESTREL 02')",
                                "puShipPill updated to KESTREL 02",
                                timeout=10.0,
                            )
                finally:
                    await gw.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
