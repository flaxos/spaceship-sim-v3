"""LS-03 · Full Sol Natural-Moon Catalogue & Shared-Clock Orbital Motion Verification Suite (ADR-106).

Proves all acceptance criteria in docs/persistent/LIVING_SOL_AND_CREATOR_PARITY.md §4 & ROADMAP.md:
1. Complete 8-planet natural-moon catalogue + Pluto's 5 moons (288 planetary moons + 5 Pluto = 293 moons,
   307 total bodies) with versioned astronomy provenance, honest uncertainty tags on estimated/provisional
   data, selective port authoring (35 stations, zero port sprawl), and zero gravity-perturber bloat
   (exactly 32 active perturbers, preserving pu-sol-ceres-v1 hash & established route baselines).
2. Two-epoch Keplerian ephemeris accuracy (t0=0, t1=+30d, t2=+180d): vis-viva energy, angular momentum
   magnitude & prograde/retrograde sign, hierarchical vector composition r_sol = r_parent + r_rel and
   v_sol = v_parent + v_rel, plus authoritative GET /api/v2/catalogue/ephemeris API parity.
3. Live Saturn moving-destination freight loop (Enceladus -> Titan -> Rhea): moving planets & moons on
   shared clock, live Brachistochrone intercept & hard-latch at moving destinations, cargo delivery &
   processing chain, uninterrupted vs mid-flight save/rejoin parity, zero-sum ledger reconciliation,
   and exact regression comparison against 32-body baseline on established Ceres & Earth->Mars routes.
4. Live headless Chrome CDP E2E on /universe (1440x960 desktop & 390x844 @ 145% HIGH_CONTRAST mobile):
   full multi-page catalogue load (307 bodies + 35 stations), PLANET SYSTEM view, MAJOR -> NAMED -> ALL
   moon filter, provisional moon provenance/uncertainty inspection, client-server moving moon parity
   across time acceleration and save/rejoin, <= 2 px overflow, >= 34 px touch targets, zero JS errors.
"""
from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.motion import add, cross, norm, sub
from flight_lab.universe.ceres_world import create_sol_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.engineering import ShipEngineeringState
from flight_lab.universe.ephemeris import (
    CATALOGUE_VERSION_SOL,
    build_sol_ceres_catalogue,
    build_sol_system_catalogue,
)
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.planner import plan_station_transfer
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.scheduler import HybridShipNode
from flight_lab.universe.sol_moons_data import (
    PLANET_EXPECTED_MOON_COUNTS,
    sol_moon_catalogue_summary,
)
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, encode_v4_frame, paginate_catalogue
from tools.tactical_browser_smoke import chrome as cdp_chrome


def _find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _http_json(url: str, *, method: str = "GET", token: str | None = None, body: dict | None = None) -> tuple[int, dict]:
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    raw = None
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=raw, headers=headers, method=method)
    try:
        with urlopen(req, timeout=10.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class TestLs03SolMoonsAndOrbitalMotion(unittest.TestCase):
    def test_1_full_eight_planet_moon_catalogue_provenance_and_zero_perturber_bloat(self) -> None:
        cat_full = build_sol_system_catalogue()
        cat_core = build_sol_system_catalogue(include_minor_moons=False)
        summ = sol_moon_catalogue_summary(cat_full)

        # Complete natural-moon census across all 8 planets + Pluto (288 planetary + 5 Pluto = 293 moons)
        self.assertEqual(summ["moons_by_parent"], PLANET_EXPECTED_MOON_COUNTS)
        self.assertEqual(summ["total_moons"], 293)
        self.assertEqual(summ["total_bodies"], 307)
        # Selective port authoring preserved — zero unsolicited station sprawl
        self.assertEqual(summ["total_stations"], 35)
        self.assertEqual(len(cat_full.stations), len(cat_core.stations))

        # Zero N-body perturber bloat: active perturber count & per-primary perturber sets match 32-body core
        self.assertEqual(summ["gravity_perturber_count"], 32)
        for core_bid in cat_core.bodies.keys():
            self.assertEqual(
                cat_full._perturbers_by_primary[core_bid],
                cat_core._perturbers_by_primary[core_bid],
                msg=f"Perturber map drifted on {core_bid}",
            )

        # Verify named + provisional moons & honest uncertainty / provenance metadata on every moon
        for req_bid in (
            "luna", "phobos", "deimos", "io", "europa", "ganymede", "callisto", "metis", "himalia", "carpo", "s_2021_j_1",
            "mimas", "enceladus", "tethys", "dione", "rhea", "titan", "hyperion", "iapetus", "phoebe", "pan",
            "s_2004_s_24", "s_2019_s_1", "s_2020_s_10",
            "miranda", "ariel", "umbriel", "titania", "oberon", "puck", "sycorax", "s_2023_u_1",
            "triton", "proteus", "nereid", "neso", "s_2002_n_5", "s_2021_n_1",
            "charon", "styx", "nix", "kerberos", "hydra",
        ):
            self.assertIn(req_bid, cat_full.bodies, msg=f"Missing natural moon {req_bid}")

        valid_unc = {"WELL_DETERMINED", "GM_DENSITY_EST", "RADIUS_ALBEDO_EST", "PROVISIONAL_ORBIT_EST"}
        for bid, b in cat_full.bodies.items():
            self.assertTrue(bool(b.citation.strip()), msg=f"Missing citation on {bid}")
            self.assertGreater(b.gm_m3_s2, 0.0)
            self.assertGreater(b.radius_m, 0.0)
            if b.kind == "MOON":
                parent = cat_full.bodies[b.parent_id]
                self.assertIsNotNone(b.elements)
                rp = b.elements.a_m * (1.0 - b.elements.e)
                self.assertGreater(rp, 1.05 * parent.radius_m, msg=f"Periapsis clearance violated on {bid}")
                self.assertTrue(bool(b.designation.strip()), msg=f"Missing designation on {bid}")
                self.assertTrue(bool(b.moon_class.strip()), msg=f"Missing moon_class on {bid}")
                self.assertTrue(bool(b.provenance.strip()), msg=f"Missing provenance on {bid}")
                self.assertIn(b.uncertainty, valid_unc, msg=f"Invalid uncertainty on {bid}: {b.uncertainty}")
                if b.moon_class == "PROVISIONAL":
                    self.assertEqual(b.uncertainty, "PROVISIONAL_ORBIT_EST")
                    self.assertFalse(b.is_gravity_perturber)
                    self.assertTrue(b.designation.startswith("S/"))

        # Ceres standalone catalogue must omit optional default fields cleanly
        cat_ceres = build_sol_ceres_catalogue()
        for b in cat_ceres.bodies.values():
            bd = b.to_dict()
            self.assertNotIn("designation", bd)
            self.assertNotIn("is_gravity_perturber", bd)

        # Cached multi-page catalogue & filtered paging strictly obey <= 16 KiB Wire v=4 ceiling
        p0 = paginate_catalogue(cat_full, page=0, max_frame_bytes=14_000)
        self.assertGreaterEqual(p0["total_pages"], 10)
        seen_bodies = set()
        seen_stations = set()
        for pg in range(p0["total_pages"]):
            px = paginate_catalogue(cat_full, page=pg, max_frame_bytes=14_000)
            self.assertLessEqual(len(encode_v4_frame(px)), MAX_WIRE_V4_FRAME_BYTES)
            for it in px["items"]:
                if it["item_kind"] == "BODY":
                    seen_bodies.add(it["body_id"])
                elif it["item_kind"] == "STATION":
                    seen_stations.add(it["station_id"])
        self.assertEqual(seen_bodies, set(cat_full.bodies.keys()))
        self.assertEqual(seen_stations, set(cat_full.stations.keys()))

        # Filtered Saturn MAJOR vs NAMED vs ALL paging
        sat_maj = paginate_catalogue(cat_full, page=0, parent_id="saturn", moon_filter="MAJOR")
        sat_maj_moons = [it for it in sat_maj["items"] if it["item_kind"] == "BODY" and it["kind"] == "MOON"]
        self.assertEqual(len(sat_maj_moons), 8)  # Mimas, Enceladus, Tethys, Dione, Rhea, Titan, Hyperion, Iapetus

    def test_2_two_epoch_keplerian_ephemeris_accuracy_and_api_truth(self) -> None:
        cat = build_sol_system_catalogue()
        epochs = (0, 30 * 86_400 * NS_PER_SECOND, 180 * 86_400 * NS_PER_SECOND)
        check_bodies = (
            "earth", "mars", "jupiter", "saturn", "uranus", "neptune", "pluto",
            "luna", "phobos", "io", "europa", "himalia", "s_2021_j_1",
            "mimas", "enceladus", "rhea", "titan", "iapetus", "phoebe", "s_2004_s_24", "s_2019_s_2",
            "titania", "sycorax", "s_2023_u_1",
            "triton", "neso", "s_2021_n_1",
            "charon", "hydra",
        )
        for bid in check_bodies:
            b = cat.bodies[bid]
            assert b.parent_id is not None and b.elements is not None
            mu_p = cat.bodies[b.parent_id].gm_m3_s2
            a_m = b.elements.a_m
            ecc = b.elements.e
            expected_energy = -mu_p / (2.0 * a_m)
            expected_h = math.sqrt(mu_p * a_m * (1.0 - ecc * ecc))
            r_prev = None
            for ep in epochs:
                r_rel, v_rel = cat.body_state_parent_bci(bid, ep)
                r_mag = norm(r_rel)
                v_mag = norm(v_rel)
                # Vis-viva specific orbital energy invariant
                energy = 0.5 * v_mag * v_mag - mu_p / r_mag
                self.assertAlmostEqual(
                    energy / abs(expected_energy),
                    expected_energy / abs(expected_energy),
                    places=8,
                    msg=f"Vis-viva energy mismatch for {bid} at epoch {ep}",
                )
                # Specific angular momentum magnitude & prograde/retrograde sign invariant
                h_vec = cross(r_rel, v_rel)
                h_mag = norm(h_vec)
                self.assertAlmostEqual(
                    h_mag / expected_h, 1.0, places=8,
                    msg=f"Angular momentum mismatch for {bid} at epoch {ep}",
                )
                if b.elements.i_rad > 0.5 * math.pi:
                    self.assertLess(h_vec[2], 0.0, msg=f"Retrograde moon {bid} must have h_z < 0")
                elif b.elements.i_rad < 0.45 * math.pi:
                    self.assertGreater(h_vec[2], 0.0, msg=f"Prograde body {bid} must have h_z > 0")

                # Hierarchical vector sum: r_sol(moon) == r_sol(parent) + r_rel, v_sol == v_parent + v_rel
                sv_b = cat.body_state_sol(bid, ep)
                sv_p = cat.body_state_sol(b.parent_id, ep)
                r_sum = add(sv_p.position_m, r_rel)
                v_sum = add(sv_p.velocity_mps, v_rel)
                self.assertLess(norm(sub(sv_b.position_m, r_sum)), 1e-4)
                self.assertLess(norm(sub(sv_b.velocity_mps, v_sum)), 1e-6)

                # Confirm body actually orbits and moves between epochs (not frozen!)
                if r_prev is not None:
                    self.assertGreater(norm(sub(r_rel, r_prev)), 1_000.0, msg=f"{bid} did not move across 30d+")
                r_prev = r_rel

        # Verify authoritative GET /api/v2/catalogue/ephemeris endpoint across two epochs
        async def _check_api() -> None:
            with tempfile.TemporaryDirectory() as td:
                world, tokens = create_sol_universe(Path(td) / "eph.db", npc_count=0)
                world.runtime.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    autonomy_handler=world.autonomy, service_handler=world.services,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    t1_ns = 30 * 86_400 * NS_PER_SECOND
                    st0, d0 = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/catalogue/ephemeris?epoch_ns=0&parent_id=saturn&moon_filter=ALL", token=cap_tok
                    )
                    st1, d1 = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/catalogue/ephemeris?epoch_ns={t1_ns}&parent_id=saturn&moon_filter=ALL", token=cap_tok
                    )
                    self.assertEqual(st0, 200, d0)
                    self.assertEqual(st1, 200, d1)
                    # Saturn itself + all 146 Saturn moons = 147 entries
                    self.assertEqual(d0["count"], 147)
                    self.assertEqual(d1["count"], 147)
                    by_id_0 = {row["body_id"]: row for row in d0["bodies"]}
                    by_id_1 = {row["body_id"]: row for row in d1["bodies"]}
                    for test_id in ("saturn", "enceladus", "titan", "rhea", "phoebe", "s_2004_s_24"):
                        r0_srv = tuple(by_id_0[test_id]["position_sol_m"])
                        r1_srv = tuple(by_id_1[test_id]["position_sol_m"])
                        r1_cat = world.catalogue.body_state_sol(test_id, t1_ns).position_m
                        self.assertLess(norm(sub(r1_srv, r1_cat)), 1.0)
                        self.assertGreater(norm(sub(r1_srv, r0_srv)), 10_000_000.0)
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_check_api())

    def test_3_saturn_moving_destination_freight_loop_and_save_rejoin_parity(self) -> None:
        # 1. Established route baseline comparison: full 307-body Sol vs 32-body core MUST match identically!
        cat_full = build_sol_system_catalogue()
        cat_core = build_sol_system_catalogue(include_minor_moons=False)
        for src_b, src_st, src_berth, dst_st, dst_berth, drv, fuel_kg in (
            ("ceres", "ceres_low_depot", "berth_alpha", "ceres_high_depot", "berth_beta", "ceres_courier_ntr", 800.0),
            ("earth", "earth_leo_gateway", "passenger_ring_a", "mars_ares_hub", "ares_prime", "epstein_torch", 3_200.0),
        ):
            p_f = cat_full.port_state_bci(src_st, src_berth, 0)
            p_c = cat_core.port_state_bci(src_st, src_berth, 0)
            n_f = HybridShipNode(
                ship_id="cmp_f", primary_body_id=src_b, epoch_ns=0,
                position_m=p_f.position_m, velocity_mps=p_f.velocity_mps,
                fidelity="DOCKED", docked_station_id=src_st, docked_berth_id=src_berth,
                profile=get_propulsion_profile(drv),
                engineering=ShipEngineeringState(
                    dry_mass_kg=4_200.0, main_fuel_kg=fuel_kg, main_fuel_cap_kg=fuel_kg,
                    reactor_power_w=85_000_000.0 if drv == "epstein_torch" else 1_200_000.0,
                    radiator_area_m2=180.0 if drv == "epstein_torch" else 60.0,
                ),
            )
            n_c = HybridShipNode(
                ship_id="cmp_c", primary_body_id=src_b, epoch_ns=0,
                position_m=p_c.position_m, velocity_mps=p_c.velocity_mps,
                fidelity="DOCKED", docked_station_id=src_st, docked_berth_id=src_berth,
                profile=get_propulsion_profile(drv),
                engineering=ShipEngineeringState(
                    dry_mass_kg=4_200.0, main_fuel_kg=fuel_kg, main_fuel_cap_kg=fuel_kg,
                    reactor_power_w=85_000_000.0 if drv == "epstein_torch" else 1_200_000.0,
                    radiator_area_m2=180.0 if drv == "epstein_torch" else 60.0,
                ),
            )
            r_f = plan_station_transfer(cat_full, n_f, dst_st, dst_berth, profiles=("BALANCED",))
            r_c = plan_station_transfer(cat_core, n_c, dst_st, dst_berth, profiles=("BALANCED",))
            self.assertTrue(r_f["ok"], r_f)
            self.assertTrue(r_c["ok"], r_c)
            cf, cc = r_f["candidates"][0], r_c["candidates"][0]
            self.assertAlmostEqual(cf.total_dv_mps, cc.total_dv_mps, places=5)
            self.assertAlmostEqual(cf.estimated_propellant_kg, cc.estimated_propellant_kg, places=5)
            self.assertEqual(cf.arrival_epoch_ns, cc.arrival_epoch_ns)

        # 2. Live Saturn moving-destination freight loop: Enceladus -> Titan -> Rhea + mid-flight save/rejoin parity!
        with tempfile.TemporaryDirectory() as td:
            db_main = Path(td) / "saturn_loop.db"
            db_rejoin = Path(td) / "saturn_loop_rejoin.db"
            w, _ = create_sol_universe(db_main, starter_drive="epstein_torch", npc_count=0)
            node = w.scheduler.nodes["hesper_01"]
            if node.fidelity == "DOCKED" and node.docked_station_id:
                prev_st, prev_b = str(node.docked_station_id), str(node.docked_berth_id or "berth_alpha")
                w.scheduler.undock_ship("hesper_01", 0, push_off_mps=0.05)
                w.trade.on_undocked("hesper_01", prev_st, prev_b, 0)
            p0 = w.catalogue.port_state_bci("enceladus_plume_harvest", "plume_dock", 0)
            node.primary_body_id = "enceladus"
            node.position_m = p0.position_m
            node.velocity_mps = p0.velocity_mps
            node.fidelity = "DOCKED"
            node.docked_station_id = "enceladus_plume_harvest"
            node.docked_berth_id = "plume_dock"
            node.station_keeping_station_id = "enceladus_plume_harvest"
            node.engineering.main_fuel_kg = node.engineering.main_fuel_cap_kg
            w.trade.on_docked("hesper_01", "enceladus_plume_harvest", "plume_dock", 0)
            w.runtime.start()

            # Buy 150 kg Enceladus water ice for Saturn freight loop
            buy_ice = w.trade.execute_trade(
                ship_id="hesper_01", principal_id="acc_captain",
                action="buy", commodity_id="water_ice_kg", amount_kg=150.0, command_id="ls03-buy-ice",
            )
            self.assertTrue(buy_ice["ok"], buy_ice)
            w.advance_by_seconds(120.0)
            self.assertGreaterEqual(w.trade.ship_cargo_snapshot("hesper_01")["cargo_mass_kg"], 149.0)

            # Leg 1: Enceladus -> moving Titan (with mid-flight save/rejoin parity!)
            t_dep1 = w.runtime.clock.sim_time_ns
            r_titan_sat_0 = w.catalogue.body_state_parent_bci("titan", t_dep1)[0]
            r_titan_sol_0 = w.catalogue.body_state_sol("titan", t_dep1).position_m
            r_sat_sol_0 = w.catalogue.body_state_sol("saturn", t_dep1).position_m
            pl1 = w.autonomy.request_transfer_plans(
                ship_id="hesper_01", principal_id="acc_captain",
                request={"dest_station_id": "titan_industrial_hub", "dest_berth_id": "methane_dock"},
            )
            self.assertTrue(pl1["ok"], pl1)
            c1 = next((c for c in pl1["candidates"] if c["profile_name"] == "BALANCED"), pl1["candidates"][0])
            self.assertEqual(c1["trajectory_frame"], "BCI:saturn")
            ap1 = w.autonomy.approve_plan(
                c1["plan_id"], "acc_captain",
                {"candidate_hash": c1["candidate_hash"], "allow_offline_execution": True},
            )
            self.assertTrue(ap1["ok"], ap1)

            # Fly mid-way through Leg 1, persist & fork a save/rejoin copy
            mid_s = min(14_400.0, c1["tof_s"] * 0.40)
            w.advance_by_seconds(mid_s)
            self.assertNotEqual(node.fidelity, "DOCKED")
            w.persist(clean_shutdown=True, create_checkpoint=True)
            w.store.backup_to(db_rejoin)

            # Finish Leg 1 uninterrupted on `w`
            el1 = 0.0
            max_leg1 = c1["tof_s"] + 21_600.0
            while el1 < max_leg1 and node.docked_station_id != "titan_industrial_hub":
                w.advance_by_seconds(1800.0)
                el1 += 1800.0
            self.assertEqual(node.fidelity, "DOCKED")
            self.assertEqual(node.docked_station_id, "titan_industrial_hub")
            self.assertEqual(node.docked_berth_id, "methane_dock")
            t_arr1 = w.runtime.clock.sim_time_ns
            unint_fuel_1 = node.engineering.main_fuel_kg
            unint_pos_1 = tuple(node.position_m)

            # Confirm Titan & Saturn moved substantially during transit!
            titan_moved_sat_km = norm(sub(w.catalogue.body_state_parent_bci("titan", t_arr1)[0], r_titan_sat_0)) / 1000.0
            titan_moved_sol_km = norm(sub(w.catalogue.body_state_sol("titan", t_arr1).position_m, r_titan_sol_0)) / 1000.0
            sat_moved_sol_km = norm(sub(w.catalogue.body_state_sol("saturn", t_arr1).position_m, r_sat_sol_0)) / 1000.0
            self.assertGreater(titan_moved_sat_km, 150_000.0)
            self.assertGreater(titan_moved_sol_km, 400_000.0)
            self.assertGreater(sat_moved_sol_km, 400_000.0)

            # Reopen forked mid-flight save & verify identical moving-destination arrival at Titan!
            w_re = open_ceres_universe(db_rejoin, require_recovery_if_unclean=True)
            w_re.runtime.start()
            node_re = w_re.scheduler.nodes["hesper_01"]
            rem_re = el1
            while rem_re > 0.0:
                step = min(1800.0, rem_re)
                w_re.advance_by_seconds(step)
                rem_re -= step
            self.assertEqual(node_re.fidelity, "DOCKED")
            self.assertEqual(node_re.docked_station_id, "titan_industrial_hub")
            self.assertEqual(node_re.docked_berth_id, "methane_dock")
            self.assertEqual(w_re.runtime.clock.sim_time_ns, t_arr1)
            self.assertLess(norm(sub(node_re.position_m, unint_pos_1)), 5.0)
            self.assertAlmostEqual(node_re.engineering.main_fuel_kg, unint_fuel_1, delta=0.25)
            w_re.close(clean_shutdown=True)

            # Sell Enceladus ice at Titan processing hub, buy Titan refined/processed output for Rhea depot
            sell_ice = w.trade.execute_trade(
                ship_id="hesper_01", principal_id="acc_captain",
                action="sell", commodity_id="water_ice_kg", amount_kg=150.0, command_id="ls03-sell-ice",
            )
            self.assertTrue(sell_ice["ok"], sell_ice)
            w.advance_by_seconds(120.0)
            buy_out = w.trade.execute_trade(
                ship_id="hesper_01", principal_id="acc_captain",
                action="buy", commodity_id="machine_parts_kg", amount_kg=100.0, command_id="ls03-buy-parts",
            )
            self.assertTrue(buy_out["ok"], buy_out)
            w.advance_by_seconds(120.0)

            # Leg 2: moving Titan -> moving Rhea depot consuming Titan processed output
            t_dep2 = w.runtime.clock.sim_time_ns
            r_rhea_sat_0 = w.catalogue.body_state_parent_bci("rhea", t_dep2)[0]
            pl2 = w.autonomy.request_transfer_plans(
                ship_id="hesper_01", principal_id="acc_captain",
                request={"dest_station_id": "rhea_research_ring", "dest_berth_id": "ring_alpha"},
            )
            self.assertTrue(pl2["ok"], pl2)
            c2 = next((c for c in pl2["candidates"] if c["profile_name"] == "BALANCED"), pl2["candidates"][0])
            self.assertEqual(c2["trajectory_frame"], "BCI:saturn")
            ap2 = w.autonomy.approve_plan(
                c2["plan_id"], "acc_captain",
                {"candidate_hash": c2["candidate_hash"], "allow_offline_execution": True},
            )
            self.assertTrue(ap2["ok"], ap2)
            el2 = 0.0
            max_leg2 = c2["tof_s"] + 21_600.0
            while el2 < max_leg2 and node.docked_station_id != "rhea_research_ring":
                w.advance_by_seconds(1800.0)
                el2 += 1800.0
            self.assertEqual(node.fidelity, "DOCKED")
            self.assertEqual(node.docked_station_id, "rhea_research_ring")
            self.assertEqual(node.docked_berth_id, "ring_alpha")
            t_arr2 = w.runtime.clock.sim_time_ns
            rhea_moved_sat_km = norm(sub(w.catalogue.body_state_parent_bci("rhea", t_arr2)[0], r_rhea_sat_0)) / 1000.0
            self.assertGreater(rhea_moved_sat_km, 200_000.0)

            sell_parts = w.trade.execute_trade(
                ship_id="hesper_01", principal_id="acc_captain",
                action="sell", commodity_id="machine_parts_kg", amount_kg=100.0, command_id="ls03-sell-parts",
            )
            self.assertTrue(sell_parts["ok"], sell_parts)
            w.advance_by_seconds(120.0)
            self.assertTrue(w.trade.reconcile_ledger()["ok"])
            w.close(clean_shutdown=True)

    def test_4_live_chrome_moving_system_map_filter_time_accel_and_rejoin_e2e(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not installed")

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as td:
                td_p = Path(td)
                db_path = td_p / "ls03_web.db"
                w, tokens = create_sol_universe(db_path, starter_drive="epstein_torch", npc_count=0)
                # Place hesper_01 at Enceladus so SYSTEM view opens directly onto Saturn's 146-moon system!
                node = w.scheduler.nodes["hesper_01"]
                p0 = w.catalogue.port_state_bci("enceladus_plume_harvest", "plume_dock", 0)
                node.primary_body_id = "enceladus"
                node.position_m = p0.position_m
                node.velocity_mps = p0.velocity_mps
                node.fidelity = "DOCKED"
                node.docked_station_id = "enceladus_plume_harvest"
                node.docked_berth_id = "plume_dock"
                w.runtime.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                adm_tok = tokens["accounts"]["admin"]["token"]

                gw = PersistentApiGateway(
                    w.runtime, w.store, w.auth, w.catalogue, port=0,
                    recovery_mgr=w.recovery,
                    planner_handler=w.autonomy.request_transfer_plans,
                    autonomy_handler=w.autonomy,
                    service_handler=w.services,
                    comms_handler=w.comms,
                    logistics_handler=w.logistics,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    async with cdp_chrome(chrome_bin, td_p, "ls03-web") as browser:
                        await browser.call(
                            "Emulation.setDeviceMetricsOverride",
                            width=1440, height=960, deviceScaleFactor=1, mobile=False,
                        )
                        await browser.navigate(f"{base}/universe#token={cap_tok}&admin_token={adm_tok}&ship=hesper_01")
                        await browser.wait(
                            "window.__puMapState && document.querySelector('#puDestSelect option[value=\"titan_industrial_hub\"]') !== null && document.getElementById('puMoonFilterSelect') !== null",
                            "Full Sol 307-body catalogue loaded and Saturn stations populated",
                            timeout=18.0,
                        )

                        # Switch to VIEW: PLANET SYSTEM -> verify MAJOR filter shows 8 Saturn major moons
                        await browser.evaluate("""(() => {
                            const s = document.getElementById('puMapScaleSelect');
                            s.value = 'SYSTEM';
                            s.dispatchEvent(new Event('change', {bubbles: true}));
                        })()""")
                        await browser.wait(
                            "window.__puMapState?.viewMode === 'SYSTEM' && window.__puMapState?.systemPlanetId === 'saturn' && (window.__puMapState?.moonsDrawn || []).length === 8",
                            "Saturn SYSTEM view rendered with 8 MAJOR moons",
                        )

                        # Filter NAMED -> 63 named Saturn moons; ALL -> 146 Saturn moons including provisional!
                        await browser.evaluate("""(() => {
                            const f = document.getElementById('puMoonFilterSelect');
                            f.value = 'NAMED';
                            f.dispatchEvent(new Event('change', {bubbles: true}));
                        })()""")
                        await browser.wait("(window.__puMapState?.moonsDrawn || []).length === 63", "NAMED filter shows 63 Saturn moons")

                        await browser.evaluate("""(() => {
                            const f = document.getElementById('puMoonFilterSelect');
                            f.value = 'ALL';
                            f.dispatchEvent(new Event('change', {bubbles: true}));
                        })()""")
                        await browser.wait("(window.__puMapState?.moonsDrawn || []).length === 146", "ALL filter shows 146 Saturn moons")

                        # Click provisional moon S/2004 S 24 via hit target & verify honest provenance/uncertainty disclosure!
                        await browser.evaluate("""(() => {
                            const hit = (window.__puMapState?.hitTargets || []).find((h) => h.bodyId === 's_2004_s_24');
                            if (!hit) throw new Error('s_2004_s_24 hit missing');
                            const cv = document.getElementById('ceresCanvas');
                            const r = cv.getBoundingClientRect();
                            cv.dispatchEvent(new PointerEvent('pointerdown', {pointerId: 1, clientX: r.left + hit.x, clientY: r.top + hit.y, button: 0, bubbles: true}));
                            cv.dispatchEvent(new PointerEvent('pointerup', {pointerId: 1, clientX: r.left + hit.x, clientY: r.top + hit.y, button: 0, bubbles: true}));
                        })()""")
                        await browser.text("#puMoonInspectReadout", "S/2004 S 24")
                        insp_txt = await browser.evaluate("document.getElementById('puMoonInspectReadout').textContent")
                        self.assertIn("PROVISIONAL", insp_txt)
                        self.assertIn("JPL SAT441", insp_txt)

                        # Compare Web Keplerian moon positions at t0 vs server /api/v2/catalogue/ephemeris!
                        pos_t0 = await browser.evaluate("window.__puMapState.moonPositions")
                        ep0_ns = w.runtime.clock.sim_time_ns
                        for mid in ("enceladus", "titan", "rhea", "s_2004_s_24"):
                            wx, wy = pos_t0[mid]
                            sx, sy, _ = w.catalogue.body_state_parent_bci(mid, ep0_ns)[0]
                            self.assertLess(math.hypot(wx - sx, wy - sy), 1000.0, msg=f"t0 mismatch for {mid}")

                        # Advance shared universe clock by 24 hours (86,400 s) under 64x accelerated clock via Admin API & refresh UI!
                        st_clk, d_clk = await asyncio.to_thread(
                            _http_json,
                            f"{base}/api/v2/admin/clock",
                            method="POST",
                            token=adm_tok,
                            body={"action": "resume", "rate_num": 64, "rate_den": 1},
                        )
                        self.assertEqual(st_clk, 200, d_clk)
                        w.advance_by_seconds(86_400.0)
                        ep1_ns = w.runtime.clock.sim_time_ns
                        await browser.wait(
                            f"Number(window.__puMapState?.moonPositions?.enceladus?.[0] || 0) !== {pos_t0['enceladus'][0]}",
                            "Web map updated moving moon coordinates after 24h time acceleration",
                            timeout=10.0,
                        )
                        pos_t1 = await browser.evaluate("window.__puMapState.moonPositions")
                        for mid in ("enceladus", "titan", "rhea", "s_2004_s_24"):
                            wx, wy = pos_t1[mid]
                            sx, sy, _ = w.catalogue.body_state_parent_bci(mid, ep1_ns)[0]
                            self.assertLess(math.hypot(wx - sx, wy - sy), 1000.0, msg=f"t1 mismatch for {mid}")
                            self.assertGreater(math.hypot(wx - pos_t0[mid][0], wy - pos_t0[mid][1]), 50_000_000.0)

                        # Check desktop 1440x960 overflow & button target height >= 34 px
                        ov_desk = await browser.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                        self.assertLessEqual(ov_desk, 2)
                        min_btn_h = await browser.evaluate("""(() => {
                            const els = Array.from(document.querySelectorAll('#puMapScaleSelect, #puMoonFilterSelect, #puMapZoomOutBtn, #puMapZoomInBtn, #puMapRecenterBtn'));
                            return Math.min(...els.map((e) => e.getBoundingClientRect().height));
                        })()""")
                        self.assertGreaterEqual(min_btn_h, 34.0)

                        # Check mobile 390x844 @ 145% HIGH_CONTRAST overflow <= 2 px
                        await browser.call(
                            "Emulation.setDeviceMetricsOverride",
                            width=390, height=844, deviceScaleFactor=2, mobile=True,
                        )
                        await browser.evaluate("""(() => {
                            const p = document.getElementById('puPaletteSelect');
                            p.value = 'HIGH_CONTRAST';
                            p.dispatchEvent(new Event('change', {bubbles: true}));
                            const sc = document.getElementById('puTextScaleSelect');
                            sc.value = '1.45';
                            sc.dispatchEvent(new Event('change', {bubbles: true}));
                        })()""")
                        await asyncio.sleep(0.2)
                        ov_mob = await browser.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                        self.assertLessEqual(ov_mob, 2)

                        unexpected = [e for e in browser.errors if "/ready" not in e or "503" not in e]
                        self.assertEqual(unexpected, [], msg=f"Unexpected Web JS errors: {unexpected}")

                        # Save, close & reopen universe on a new gateway -> verify post-rejoin parity!
                        w.persist(clean_shutdown=True, create_checkpoint=True)
                        await gw.close()
                        w.close(clean_shutdown=True)

                        w2 = open_ceres_universe(db_path, require_recovery_if_unclean=True)
                        w2.runtime.start()
                        gw2 = PersistentApiGateway(
                            w2.runtime, w2.store, w2.auth, w2.catalogue, port=0,
                            recovery_mgr=w2.recovery,
                            planner_handler=w2.autonomy.request_transfer_plans,
                            autonomy_handler=w2.autonomy,
                            service_handler=w2.services,
                            comms_handler=w2.comms,
                            logistics_handler=w2.logistics,
                        )
                        host2, port2 = await gw2.start()
                        try:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )
                            await browser.navigate(f"http://{host2}:{port2}/universe#token={cap_tok}&ship=hesper_01")
                            await browser.wait(
                                "document.querySelector('#puDestSelect option[value=\"titan_industrial_hub\"]') !== null",
                                "Rejoined universe loaded full catalogue",
                                timeout=15.0,
                            )
                            await browser.evaluate("""(() => {
                                const s = document.getElementById('puMapScaleSelect');
                                s.value = 'SYSTEM';
                                s.dispatchEvent(new Event('change', {bubbles: true}));
                            })()""")
                            await browser.wait("window.__puMapState?.viewMode === 'SYSTEM' && Boolean(window.__puMapState?.moonPositions?.titan)", "SYSTEM view restored after rejoin")
                            pos_re = await browser.evaluate("window.__puMapState.moonPositions")
                            for mid in ("enceladus", "titan", "rhea"):
                                rx, ry = pos_re[mid]
                                sx, sy, _ = w2.catalogue.body_state_parent_bci(mid, w2.runtime.clock.sim_time_ns)[0]
                                self.assertLess(math.hypot(rx - sx, ry - sy), 1000.0)
                        finally:
                            await gw2.close()
                            w2.close(clean_shutdown=True)
                finally:
                    try:
                        await gw.close()
                    except Exception:
                        pass
                    try:
                        w.close(clean_shutdown=True)
                    except Exception:
                        pass

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
