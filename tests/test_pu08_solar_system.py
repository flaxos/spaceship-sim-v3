"""PU-08 Acceptance Suite: Full Sol Catalogue, Regional Supply Network, Pinning/Migration & Multi-Page Godot/Chrome Integration."""
from __future__ import annotations

import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.universe.ceres_world import (
    DEFAULT_UNIVERSE_ID,
    create_ceres_universe,
    create_sol_universe,
    migrate_universe_catalogue,
    open_ceres_universe,
)
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.engineering import ShipEngineeringState
from flight_lab.universe.ephemeris import (
    CATALOGUE_VERSION_CERES,
    CATALOGUE_VERSION_SOL,
    SOL_REQUIRED_REGIONS,
    BodySpec,
    CelestialCatalogue,
    OrbitalElements,
    PortSpec,
    StationSpec,
    build_sol_ceres_catalogue,
    build_sol_system_catalogue,
)
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.planner import plan_continuous_burn, plan_station_transfer
from flight_lab.universe.propulsion import get_propulsion_profile, tsiolkovsky_dv
from flight_lab.universe.scheduler import HybridShipNode
from flight_lab.universe.storage import DatabaseQuarantineError
from flight_lab.universe.supply_network import (
    build_sol_supply_network,
    validate_regional_supply_network,
)
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, encode_v4_frame, paginate_catalogue


def _http_json(url: str, *, method: str = "GET", token: str | None = None, body: dict | None = None) -> tuple[int, dict]:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    raw = None
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=raw, headers=headers, method=method)
    try:
        with urlopen(req, timeout=5.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class PU08SolarSystemTests(unittest.TestCase):
    def test_a02_a05_sol_system_catalogue_completeness_and_validation_guards(self) -> None:
        cat = build_sol_system_catalogue()
        cat2 = build_sol_system_catalogue()
        self.assertEqual(cat.version, CATALOGUE_VERSION_SOL)
        self.assertEqual(cat.catalogue_hash, cat2.catalogue_hash)
        self.assertEqual(len(cat.catalogue_hash), 64)

        required_bodies = {
            "sol", "mercury", "venus", "earth", "luna", "mars", "phobos", "deimos",
            "ceres", "pallas", "vesta", "hygiea",
            "jupiter", "io", "europa", "ganymede", "callisto",
            "saturn", "enceladus", "rhea", "titan", "iapetus",
            "uranus", "miranda", "ariel", "umbriel", "titania", "oberon",
            "neptune", "triton", "pluto", "charon",
        }
        self.assertTrue(required_bodies.issubset(set(cat.bodies.keys())))
        for bid, b in cat.bodies.items():
            self.assertTrue(bool(b.citation.strip()), msg=f"Missing source citation on {bid}")
            self.assertGreater(b.gm_m3_s2, 0.0)
            self.assertGreater(b.radius_m, 0.0)

        # 100-year validity span check (negative and positive bounds valid; outside rejected)
        cat.body_state_sol("pluto", 0)
        cat.body_state_sol("triton", cat.validity_end_ns)
        with self.assertRaises(ValueError):
            cat.body_state_sol("pluto", cat.validity_end_ns + 1)

        # Content-data extensibility without custom Python code
        cat_ext = build_sol_system_catalogue(
            extra_bodies=[{
                "body_id": "eris", "name": "136199 Eris", "kind": "DWARF_PLANET", "parent_id": "sol",
                "gm_m3_s2": 1.108e12, "radius_m": 1_163_000.0,
                "elements": {"a_m": 67.864 * 149_597_870_700.0, "e": 0.436, "i_rad": 0.768},
                "citation": "Brown & Schaller 2007", "region_id": "pluto_outer", "reference_frame": "BCI:sol",
            }],
            extra_stations=[{
                "station_id": "eris_kuiper_outpost", "name": "Eris Deep Outpost", "parent_body_id": "eris",
                "elements": {"a_m": 2_200_000.0, "m0_rad": 0.4},
                "ports": [{"berth_id": "eris_slip_01", "offset_m": [80.0, 0.0, 0.0]}],
                "region_id": "pluto_outer", "archetype": "FRONTIER_DEPOT",
            }],
        )
        self.assertIn("eris", cat_ext.bodies)
        self.assertIn("eris_kuiper_outpost", cat_ext.stations)

        # Duplicate berth ID, unknown reference frame & body periapsis inside parent rejected
        with self.assertRaises(ValueError):
            CelestialCatalogue(
                version="bad-berth", epoch_utc="2026-01-01T00:00:00Z", validity_start_ns=0, validity_end_ns=100,
                bodies=[BodySpec("sol", "Sol", "STAR", None, 1e20, 7e8)],
                stations=[StationSpec(
                    "s1", "S1", "sol", OrbitalElements(a_m=2e9),
                    ports=(PortSpec("dup", (10, 0, 0)), PortSpec("dup", (-10, 0, 0))),
                )],
            )
        with self.assertRaises(ValueError):
            CelestialCatalogue(
                version="bad-frame", epoch_utc="2026-01-01T00:00:00Z", validity_start_ns=0, validity_end_ns=100,
                bodies=[
                    BodySpec("sol", "Sol", "STAR", None, 1e20, 7e8),
                    BodySpec("x", "X", "PLANET", "sol", 1e14, 5e6, elements=OrbitalElements(a_m=1e11), reference_frame="BCI:jupiter"),
                ],
            )
        with self.assertRaises(ValueError):
            CelestialCatalogue(
                version="bad-peri", epoch_utc="2026-01-01T00:00:00Z", validity_start_ns=0, validity_end_ns=100,
                bodies=[
                    BodySpec("sol", "Sol", "STAR", None, 1e20, 7e8),
                    BodySpec("crash_planet", "Crash", "PLANET", "sol", 1e14, 5e6, elements=OrbitalElements(a_m=5e8)),
                ],
            )

    def test_a17_a24_regional_supply_network_routes_drives_and_cross_body_gate(self) -> None:
        cat = build_sol_system_catalogue()
        net = build_sol_supply_network(cat)
        report = validate_regional_supply_network(cat, net, check_intra_soi_routes=True)
        self.assertTrue(report["ok"], msg=f"Regional supply validation failed: {report['errors']}")
        self.assertEqual(report["region_count"], len(SOL_REQUIRED_REGIONS))
        self.assertGreaterEqual(report["station_count"], 30)
        self.assertGreaterEqual(report["link_count"], 40)

        # Multi-drive feasibility check across Inner (Earth), Belt (Ceres), and Outer (Titan) hubs (A17)
        scenarios = [
            ("earth", "earth_leo_gateway", "passenger_ring_a", "earth_meo_drydock", "gantry_north", "fusion_torch", 3_000.0),
            ("ceres", "ceres_low_depot", "berth_alpha", "ceres_high_depot", "berth_beta", "ceres_courier_ntr", 800.0),
            ("ceres", "ceres_low_depot", "berth_alpha", "ceres_high_depot", "berth_beta", "chemical_high_thrust", 1_600.0),
            ("titan", "titan_industrial_hub", "methane_dock", "titan_high_refinery", "polymer_collar", "nuclear_thermal", 1_400.0),
        ]
        for body_id, src_st, src_b, dst_st, dst_b, drv, fuel_kg in scenarios:
            p0 = cat.port_state_bci(src_st, src_b, 0)
            node = HybridShipNode(
                ship_id=f"drv_{drv}_{body_id}", primary_body_id=body_id, epoch_ns=0,
                position_m=p0.position_m, velocity_mps=p0.velocity_mps,
                fidelity="DOCKED", docked_station_id=src_st, docked_berth_id=src_b,
                profile=get_propulsion_profile(drv),
                engineering=ShipEngineeringState(
                    dry_mass_kg=3_800.0, main_fuel_kg=fuel_kg, main_fuel_cap_kg=fuel_kg + 400.0,
                    rcs_fuel_kg=120.0, rcs_fuel_cap_kg=150.0, reactor_power_w=1_200_000.0, radiator_area_m2=60.0,
                ),
            )
            res = plan_station_transfer(cat, node, dst_st, dst_b, profiles=("BALANCED",))
            self.assertTrue(res["ok"], msg=f"Failed {drv} {src_st}->{dst_st}: {res}")
            self.assertEqual(res["dest_berth_id"], dst_b)

        # Low-thrust electric_ion propulsion envelope verified cleanly via continuous burn + rocket equation
        ion_node = HybridShipNode(
            ship_id="ion_probe", primary_body_id="ceres", epoch_ns=0,
            position_m=(700_000.0, 0.0, 0.0), velocity_mps=(0.0, 299.1, 0.0),
            profile=get_propulsion_profile("electric_ion"),
            engineering=ShipEngineeringState(
                dry_mass_kg=2_200.0, main_fuel_kg=400.0, main_fuel_cap_kg=500.0,
                rcs_fuel_kg=80.0, rcs_fuel_cap_kg=100.0, reactor_power_w=450_000.0, radiator_area_m2=45.0,
            ),
        )
        cb = plan_continuous_burn(ion_node, duration_s=86_400.0, throttle=0.8)
        self.assertTrue(cb["ok"])
        self.assertGreater(tsiolkovsky_dv(2_600.0, 2_200.0, ion_node.profile.isp_s), 5_000.0)

        # Cross-body transit is unlocked in PU-09: low-delta-v courier fails INSUFFICIENT_RESOURCES; high-dv torch returns 5 candidates
        ceres_node = HybridShipNode(
            ship_id="ceres_cross", primary_body_id="ceres", epoch_ns=0,
            position_m=cat.port_state_bci("ceres_low_depot", "berth_alpha", 0).position_m,
            velocity_mps=cat.port_state_bci("ceres_low_depot", "berth_alpha", 0).velocity_mps,
            fidelity="DOCKED", docked_station_id="ceres_low_depot", docked_berth_id="berth_alpha",
            profile=get_propulsion_profile("ceres_courier_ntr"),
        )
        cross = plan_station_transfer(cat, ceres_node, "mars_ares_hub", "ares_prime")
        self.assertFalse(cross["ok"])
        self.assertEqual(cross["reason"], "INSUFFICIENT_RESOURCES")
        torch_node = HybridShipNode(
            ship_id="ceres_cross_torch", primary_body_id="ceres", epoch_ns=0,
            position_m=ceres_node.position_m,
            velocity_mps=ceres_node.velocity_mps,
            fidelity="DOCKED", docked_station_id="ceres_low_depot", docked_berth_id="berth_alpha",
            profile=get_propulsion_profile("fusion_torch"),
            engineering=ShipEngineeringState(
                main_fuel_kg=15_000.0, main_fuel_cap_kg=15_000.0,
                radiator_area_m2=2500.0, reactor_power_w=60_000_000.0,
            ),
        )
        cross_ok = plan_station_transfer(cat, torch_node, "mars_ares_hub", "ares_prime")
        self.assertTrue(cross_ok["ok"])
        self.assertEqual(cross_ok["transfer_kind"], "INTERPLANETARY")
        bad_berth = plan_station_transfer(cat, ceres_node, "ceres_high_depot", "nonexistent_berth")
        self.assertFalse(bad_berth["ok"])
        self.assertEqual(bad_berth["reason"], "TARGET_UNCERTAIN")

        # Broken consumer demand or missing region fails validation cleanly
        net_broken = build_sol_supply_network(cat)
        net_broken.stations = {
            k: v for k, v in net_broken.stations.items() if v.region_id != "neptune"
        }
        bad_rep = validate_regional_supply_network(cat, net_broken, check_intra_soi_routes=False)
        self.assertFalse(bad_rep["ok"])
        self.assertTrue(any("missing_region_stations:neptune" in e for e in bad_rep["errors"]))

    def test_pinning_unknown_hash_quarantine_midflight_parity_and_ceres_to_sol_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_base = Path(tmp) / "midflight_base.db"
            p_copy = Path(tmp) / "midflight_reopen.db"
            p_mig = Path(tmp) / "midflight_migrate.db"
            p_bak = Path(tmp) / "pre_mig_backup.db"

            # 1. Start a Ceres career, take partial depot fuel, approve plan & fly mid-flight
            w0, _ = create_ceres_universe(p_base)
            p_res = w0.autonomy.request_transfer_plans(
                ship_id="hesper_01", principal_id="acc_captain",
                request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_beta"},
            )
            self.assertTrue(p_res["ok"])
            bal = next(c for c in p_res["candidates"] if c["profile_name"] == "BALANCED")
            ap = w0.autonomy.approve_plan(
                bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True}
            )
            self.assertTrue(ap["ok"])
            # Withdraw 250 kg RCS from low depot before departure to verify finite stock persistence
            w0.services.request_service(ship_id="hesper_01", principal_id="acc_captain", request={"service": "refuel_rcs", "amount_kg": 20.0})
            w0.runtime.start()
            w0.advance_by_seconds(900.0)  # mid-flight coast before arrival burn!
            w0.persist(clean_shutdown=True, create_checkpoint=True)
            w0.store.backup_to(p_copy)
            w0.store.backup_to(p_mig)

            ap_mid_unint = w0.autonomy.plans[bal["plan_id"]]
            mid_seq_unint = ap_mid_unint.progress.sequence
            next_stage_unint = ap_mid_unint.candidate.stages[mid_seq_unint].to_dict() if mid_seq_unint < len(ap_mid_unint.candidate.stages) else {}

            # Uninterrupted baseline to arrival + refuel
            rem_s = max(120.0, (int(bal["arrival_epoch_ns"]) - w0.runtime.clock.sim_time_ns) / float(NS_PER_SECOND) + 120.0)
            w0.advance_by_seconds(rem_s)
            n_unint = w0.scheduler.nodes["hesper_01"]
            ap_unint = w0.autonomy.plans[bal["plan_id"]]
            unint_pos = tuple(n_unint.position_m)
            unint_fuel = n_unint.engineering.main_fuel_kg
            unint_imp = ap_unint.progress.delivered_impulse_n_s
            unint_low_stock = dict(w0.services.stocks["ceres_low_depot"])
            unint_high_stock = dict(w0.services.stocks["ceres_high_depot"])
            w0.close(clean_shutdown=True)

            # 2. Reopen pinned mid-flight save & verify IDENTICAL next burn, arrival & depot stocks
            w_re = open_ceres_universe(p_copy, require_recovery_if_unclean=True)
            ap_mid_re = w_re.autonomy.plans[bal["plan_id"]]
            self.assertEqual(ap_mid_re.progress.sequence, mid_seq_unint)
            next_stage_re = ap_mid_re.candidate.stages[ap_mid_re.progress.sequence].to_dict()
            self.assertEqual(next_stage_re, next_stage_unint)
            self.assertEqual(unint_low_stock, w_re.services.stocks["ceres_low_depot"])

            w_re.runtime.start()
            w_re.advance_by_seconds(rem_s)
            n_re = w_re.scheduler.nodes["hesper_01"]
            ap_re = w_re.autonomy.plans[bal["plan_id"]]
            self.assertEqual(n_re.fidelity, "DOCKED")
            self.assertEqual(n_re.docked_station_id, "ceres_high_depot")
            self.assertEqual(n_re.docked_berth_id, "berth_beta")
            for a, b in zip(unint_pos, n_re.position_m):
                self.assertAlmostEqual(a, b, places=5)
            self.assertAlmostEqual(unint_fuel, n_re.engineering.main_fuel_kg, places=5)
            self.assertAlmostEqual(unint_imp, ap_re.progress.delivered_impulse_n_s, delta=1e-2)
            self.assertEqual(unint_low_stock, w_re.services.stocks["ceres_low_depot"])
            self.assertEqual(unint_high_stock, w_re.services.stocks["ceres_high_depot"])
            w_re.close(clean_shutdown=True)

            # 3. Unknown / tampered catalogue hashes MUST fail closed with DatabaseQuarantineError
            with self.assertRaises(DatabaseQuarantineError):
                open_ceres_universe(p_copy, expected_catalogue_hash="0" * 64)

            p_tamper = Path(tmp) / "tamper_hash.db"
            shutil.copy2(p_copy, p_tamper)
            with sqlite3.connect(str(p_tamper)) as conn:
                conn.execute("UPDATE universes SET catalogue_hash = ?", ("deadbeef" * 8,))
                conn.commit()
            with self.assertRaises(DatabaseQuarantineError):
                open_ceres_universe(p_tamper, require_recovery_if_unclean=True)

            p_badver = Path(tmp) / "tamper_ver.db"
            shutil.copy2(p_copy, p_badver)
            with sqlite3.connect(str(p_badver)) as conn:
                conn.execute("UPDATE universes SET config_json = ?", (json.dumps({"_pu_catalogue_params": {"version": "pu-unknown-v99"}}),))
                conn.commit()
            with self.assertRaises(DatabaseQuarantineError):
                open_ceres_universe(p_badver, require_recovery_if_unclean=True)

            # 4. Verified career migration: pu-sol-ceres-v1 (mid-flight) -> pu-sol-system-v1
            mig_res = migrate_universe_catalogue(p_mig, target_version=CATALOGUE_VERSION_SOL, backup_path=p_bak)
            self.assertTrue(mig_res["ok"])
            self.assertEqual(mig_res["from_version"], CATALOGUE_VERSION_CERES)
            self.assertEqual(mig_res["to_version"], CATALOGUE_VERSION_SOL)
            self.assertGreaterEqual(mig_res["body_count"], 32)
            self.assertGreaterEqual(mig_res["station_count"], 35)
            self.assertTrue(p_bak.exists())

            w_sol = open_ceres_universe(p_mig, require_recovery_if_unclean=True)
            self.assertEqual(w_sol.catalogue.version, CATALOGUE_VERSION_SOL)
            self.assertEqual(unint_low_stock, w_sol.services.stocks["ceres_low_depot"])
            self.assertIn("mars_ares_hub", w_sol.services.stocks)
            w_sol.runtime.start()
            w_sol.advance_by_seconds(rem_s)
            self.assertEqual(w_sol.scheduler.nodes["hesper_01"].fidelity, "DOCKED")
            self.assertEqual(w_sol.scheduler.nodes["hesper_01"].docked_berth_id, "berth_beta")
            # Outage recovery ADVANCE on pu-sol-system-v1 crash also rebuilds full Sol catalogue cleanly
            w_sol.persist(clean_shutdown=False, create_checkpoint=True)
            w_sol.close(clean_shutdown=False)

            w_rec = open_ceres_universe(p_mig, require_recovery_if_unclean=True)
            self.assertEqual(w_rec.runtime.lifecycle, "RECOVERY_REQUIRED")
            prev = w_rec.recovery.preview(mode="ADVANCE", duration_ns=5 * NS_PER_SECOND, admin_principal_id="acc_admin")
            self.assertTrue(prev["ok"], msg=prev)
            cm = w_rec.recovery.commit(prev["preview_hash"], admin_principal_id="acc_admin")
            self.assertTrue(cm["ok"], msg=cm)
            w_rec.close(clean_shutdown=True)

    def test_multi_page_custom_berth_shifted_phase_web_and_godot_reconnect_e2e(self) -> None:
        """Integration check (ROADMAP PU-08): shifted phase + later-page station + non-alpha berth across Chrome & Godot reconnect."""
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        godot_bin = shutil.which("godot")
        if not godot_bin:
            self.skipTest("godot binary not available")

        from tools.tactical_browser_smoke import chrome as cdp_chrome

        custom_station_id = "zarya_ceres_relay"
        custom_berth_id = "relay_slip_east"
        shifted_phase_deg = 112.5
        custom_station = {
            "station_id": custom_station_id,
            "name": "Zarya Ceres Relay",
            "parent_body_id": "ceres",
            "elements": {"a_m": 1_280_000.0, "e": 0.0, "m0_rad": math.radians(215.0)},
            "spin_rate_rad_s": 0.02,
            "ports": [
                {"berth_id": "relay_collar_west", "offset_m": [95.0, 0.0, 0.0]},
                {"berth_id": custom_berth_id, "offset_m": [-95.0, 0.0, 0.0], "approach_axis_local": [-1.0, 0.0, 0.0]},
            ],
            "region_id": "belt",
            "archetype": "LOGISTICS_RELAY",
            "faction": "ZARYA_COOP",
            "public_visible": True,
            "initial_stocks": {"main_fuel_kg": 5_432.0, "rcs_fuel_kg": 777.0, "repair_units": 33.0, "o2_kg": 444.0},
        }

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_p = Path(tmp)
                db = tmp_p / "pu08_integration.db"
                world, tokens = create_sol_universe(
                    db,
                    high_depot_phase_deg=shifted_phase_deg,
                    extra_stations=[custom_station],
                )
                # Verify zarya_ceres_relay naturally sits on page >= 1 under 4 KiB budget AND < 16 KiB frame ceiling
                p0 = paginate_catalogue(world.catalogue, page=0, max_frame_bytes=4096)
                self.assertTrue(p0["has_more"])
                self.assertGreaterEqual(p0["total_pages"], 2)
                self.assertFalse(any(it.get("station_id") == custom_station_id for it in p0["items"]))
                found_page = None
                for pg in range(1, p0["total_pages"]):
                    px = paginate_catalogue(world.catalogue, page=pg, max_frame_bytes=4096)
                    self.assertLessEqual(len(encode_v4_frame(px)), MAX_WIRE_V4_FRAME_BYTES)
                    if any(it.get("station_id") == custom_station_id for it in px["items"]):
                        found_page = pg
                self.assertIsNotNone(found_page)
                self.assertGreaterEqual(found_page, 1)

                # Advance 60s so orbital stations move away from epoch=0
                world.runtime.start()
                world.advance_by_seconds(60.0)
                world.runtime.pause(reason="pu08_check_freeze")
                cap_tok = tokens["accounts"]["captain"]["token"]

                # Compute exact authoritative server pose for custom station & high depot
                srv_custom = world.catalogue.station_state_bci(custom_station_id, world.runtime.clock.sim_time_ns)
                srv_high = world.catalogue.station_state_bci("ceres_high_depot", world.runtime.clock.sim_time_ns)
                high_ang_deg = math.degrees(math.atan2(srv_high.position_m[1], srv_high.position_m[0])) % 360.0
                self.assertGreater(abs(high_ang_deg - 38.9426), 50.0)

                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    recovery_mgr=world.recovery,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy,
                    service_handler=world.services,
                    catalogue_page_bytes=4096,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    # Verify ?cursor= alias returns identical page to ?page=
                    st_c, pg_cur = await asyncio.to_thread(_http_json, f"{base}/api/v2/catalogue/bodies?cursor={found_page}", token=cap_tok)
                    self.assertEqual(st_c, 200)
                    self.assertTrue(any(it.get("station_id") == custom_station_id for it in pg_cur["items"]))

                    # Verify /api/v2/catalogue/network returns all Sol regions
                    st_n, net_res = await asyncio.to_thread(_http_json, f"{base}/api/v2/catalogue/network", token=cap_tok)
                    self.assertEqual(st_n, 200)
                    self.assertEqual(set(net_res["regions"].keys()), set(SOL_REQUIRED_REGIONS))

                    # Resume running briefly or keep PAUSED? Keep RUNNING for Web/Godot interactive poll
                    world.runtime.resume(rate_num=1, rate_den=1, reason="pu08_live_clients")

                    # 1. Chrome Web UI verification (later page, custom berth, cross-body block, reconnect parity)
                    if chrome_bin:
                        async with cdp_chrome(chrome_bin, tmp_p, "pu08-web") as browser:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )
                            await browser.navigate(f"{base}/universe#token={cap_tok}&ship=hesper_01")
                            await browser.wait(
                                "document.querySelector('#puDestSelect option[value=\"zarya_ceres_relay\"]') !== null && document.querySelector('#puDestSelect option[value=\"mars_ares_hub\"]') !== null",
                                "later-page zarya_ceres_relay and mars_ares_hub options",
                            )
                            # Cross-body check on Mars Ares Hub (unlocked in PU-09)
                            await browser.evaluate(
                                """(() => {
                                    const s = document.querySelector('#puDestSelect');
                                    s.value = 'mars_ares_hub';
                                    s.dispatchEvent(new Event('change', {bubbles: true}));
                                })()"""
                            )
                            await browser.text("#puCrossBodyNotice", "INTERPLANETARY")
                            plan_disabled = await browser.evaluate("Boolean(document.querySelector('#puPlanBtn').disabled)")
                            self.assertFalse(plan_disabled)

                            # Select custom later-page station & non-alpha custom berth!
                            await browser.evaluate(
                                """(async () => {
                                    const s = document.querySelector('#puDestSelect');
                                    s.value = 'zarya_ceres_relay';
                                    s.dispatchEvent(new Event('change', {bubbles: true}));
                                })()"""
                            )
                            await browser.wait(
                                "document.querySelector('#puBerthSelect option[value=\"relay_slip_east\"]') !== null",
                                "custom berth relay_slip_east",
                            )
                            await browser.evaluate(
                                """(() => {
                                    const b = document.querySelector('#puBerthSelect');
                                    b.value = 'relay_slip_east';
                                    b.dispatchEvent(new Event('change', {bubbles: true}));
                                })()"""
                            )
                            await browser.text("#puStationStock", "5432.0")
                            readout1 = await browser.evaluate("document.querySelector('#puDestPoseReadout').textContent")
                            self.assertIn("Zarya Ceres Relay (Relay Slip East)", readout1)

                            # Reconnect fresh Web navigation & select same port -> must report same pose & finite stock
                            await browser.navigate(f"{base}/universe#token={cap_tok}&ship=hesper_01")
                            await browser.wait(
                                "document.querySelector('#puDestSelect option[value=\"zarya_ceres_relay\"]') !== null",
                                "reconnected zarya_ceres_relay option",
                            )
                            await browser.evaluate(
                                """(() => {
                                    const s = document.querySelector('#puDestSelect');
                                    s.value = 'zarya_ceres_relay';
                                    s.dispatchEvent(new Event('change', {bubbles: true}));
                                })()"""
                            )
                            await browser.wait(
                                "document.querySelector('#puBerthSelect option[value=\"relay_slip_east\"]') !== null",
                                "reconnected berth relay_slip_east",
                            )
                            await browser.evaluate(
                                """(() => {
                                    const b = document.querySelector('#puBerthSelect');
                                    b.value = 'relay_slip_east';
                                    b.dispatchEvent(new Event('change', {bubbles: true}));
                                })()"""
                            )
                            await browser.text("#puStationStock", "5432.0")
                            readout2 = await browser.evaluate("document.querySelector('#puDestPoseReadout').textContent")
                            self.assertIn("Zarya Ceres Relay (Relay Slip East)", readout2)
                            self.assertIn("[SERVER POSE]", readout2)
                            self.assertIn("777.0", await browser.evaluate("document.querySelector('#puStationStock').textContent"))
                            # Extract Web reported (x_km, y_km) to compare directly with Godot reconnect pose!
                            xy_part = readout2.split(" km (")[1].split(" km [SERVER POSE]")[0]
                            web_x_km, web_y_km = [float(v.strip()) for v in xy_part.split(",")]
                            self.assertIn("1280.00 km", readout2)

                            await browser.button("COMPUTE TRANSFER PLANS")
                            await browser.text("#puCandList", "BALANCED")
                            unexpected = [e for e in browser.errors if "/ready" not in e or "503" not in e]
                            self.assertEqual(unexpected, [], msg=f"Unexpected Web UI errors: {unexpected}")
                    else:
                        web_x_km = srv_custom.position_m[0] / 1000.0
                        web_y_km = srv_custom.position_m[1] / 1000.0

                    # 2. Live Godot Helm -> PuClient -> Gateway verification (paging + custom berth + reconnect!)
                    g_env = dict(os.environ)
                    g_env["PU_TEST_URL"] = base
                    g_env["PU_TEST_TOKEN"] = cap_tok
                    g_env["PU_TEST_SHIP"] = "hesper_01"
                    g_env["PU_CUSTOM_STATION"] = custom_station_id
                    g_env["PU_CUSTOM_BERTH"] = custom_berth_id
                    g_env["PU_CROSS_BODY_STATION"] = "mars_ares_hub"
                    g_res = await asyncio.to_thread(
                        subprocess.run,
                        [godot_bin, "--headless", "--path", "cockpit", "--script", "res://tests/test_pu08_catalogue_ui.gd"],
                        env=g_env, capture_output=True, text=True, timeout=30,
                    )
                    self.assertEqual(g_res.returncode, 0, msg=f"Godot PU-08 test failed:\n{g_res.stdout}\n{g_res.stderr}")
                    self.assertIn("[POSE_AFTER_RECONNECT]", g_res.stdout)
                    self.assertIn("fuel=5432.00 rcs=777.00", g_res.stdout)
                    # Confirm Godot & Web both report matching ~1,280 km position on shifted moving station!
                    for ln in g_res.stdout.splitlines():
                        if ln.startswith("[POSE_AFTER_RECONNECT]"):
                            coords = ln.split("pos_m=(")[1].split(")")[0]
                            gx_km, gy_km = [float(v.strip()) / 1000.0 for v in coords.split(",")]
                            self.assertAlmostEqual(math.hypot(gx_km, gy_km), 1280.0, delta=0.5)
                            self.assertAlmostEqual(gx_km, web_x_km, delta=2.5)
                            self.assertAlmostEqual(gy_km, web_y_km, delta=2.5)
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_scenario())

    def test_universe_cli_create_sol_and_migrate_from_ceres(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_sol = Path(tmp) / "cli_sol.db"
            db_ceres = Path(tmp) / "cli_ceres.db"
            bak = Path(tmp) / "cli_pre_mig.db"

            r_sol = subprocess.run(
                [sys.executable, "-m", "flight_lab.universe_cli", "create", "--db", str(db_sol), "--catalogue", "sol"],
                capture_output=True, text=True, check=True,
            )
            created_sol = json.loads(r_sol.stdout)
            self.assertEqual(created_sol["catalogue_version"], CATALOGUE_VERSION_SOL)

            r_st1 = subprocess.run(
                [sys.executable, "-m", "flight_lab.universe_cli", "status", "--db", str(db_sol)],
                capture_output=True, text=True, check=True,
            )
            st1 = json.loads(r_st1.stdout)
            self.assertEqual(st1["catalogue_version"], CATALOGUE_VERSION_SOL)
            self.assertIn("pluto_styx_relay", st1["services"])

            subprocess.run(
                [sys.executable, "-m", "flight_lab.universe_cli", "create", "--db", str(db_ceres)],
                capture_output=True, text=True, check=True,
            )
            r_mig = subprocess.run(
                [sys.executable, "-m", "flight_lab.universe_cli", "migrate", "--db", str(db_ceres), "--to", "sol", "--backup", str(bak)],
                capture_output=True, text=True, check=True,
            )
            mig = json.loads(r_mig.stdout)
            self.assertTrue(mig["ok"])
            self.assertEqual(mig["from_version"], CATALOGUE_VERSION_CERES)
            self.assertEqual(mig["to_version"], CATALOGUE_VERSION_SOL)
            self.assertTrue(bak.exists())


if __name__ == "__main__":
    unittest.main()
