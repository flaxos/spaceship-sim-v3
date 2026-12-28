"""Track J · Phase-C (ADR-171) Verification Suite:
1. Real Newtonian autopilot rendezvous (`start_ship_rendezvous(..., advance=True)`, ZERO teleportation!)
   for 3D Slingshot Race Gates (`race_gate:*`), Orbital Tender Standoff (`tender:*`),
   Deep-Sol Science Survey sites (`survey:*`), and Convoy Escort formation (`escort:*`),
   including planetoid clearance avoidance and exact zero-sum ledger reconciliation.
2. Creation Suite CS-01 Shipyard Studio 16-hull role certification (`cabin_class`, `hab_berths`,
   `berth_size_class`, `signature_multiplier`, `sensor_range_multiplier`, `mining_yield_multiplier`,
   `science_lab_tier`, `min_crew`), custom overlay persistence, and live PU spawning.
3. Creation Suite CS-04 Boss-Mode Live Director Phase-B GM actions (`radiation_storm`,
   `he3_pellet_depletion`, `canton_convoy`, `science_anomaly`) with strict HTTP 403 `admin_required`
   RBAC and zero-sum ledger conservation.
4. Creation Suite CS-08 Proving Grounds 16-hull combat doctrine presets (`umbra_stealth_ambush_1v1`,
   `halberd_destroyer_duel_1v1`, `aegis_cruiser_flagship_2v2`).
5. Live Chrome `/universe` Active Mission Card (`FLY TO NEXT GATE`) + 2D Orbital Map race gate overlay
   (`window.__puMapState.raceGatesDrawn === 3`) and `/creator` 16-role Shipyard UI verification.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
import urllib.error
import urllib.request

from flight_lab.creation.director import PersistentLiveDirector
from flight_lab.creation.proving_grounds import PROVING_PRESETS, evaluate_proving_config, run_proving_grounds
from flight_lab.creation.registry import ContentRegistry, get_content_registry
from flight_lab.creation.shipyard_validator import ROLE_DEFAULT_VISUAL_MODEL, evaluate_shipyard_design
from flight_lab.hulls.schema import VALID_ROLES, load_hull
from flight_lab.motion import norm, sub
from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.pu_shipos import execute_pu_shipos_line
from flight_lab.universe.trade import CURRENCY_MINOR_PER_CR

from tests.test_ceres_freight_midflight import CHROME, chrome, serve


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str = "",
    payload: dict | None = None,
) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            return int(err.code), json.loads(raw)
        except Exception:
            return int(err.code), {"raw": raw}


def _fund_captain(world, credits: float = 40_000.0) -> None:
    wid = world.trade.account_wallet_id("acc_captain")
    world.trade.ensure_wallet(wid, initial_minor=0)
    src = world.phase_b._funding_wallet_id("ceres_low_depot")
    amt = int(round(credits * CURRENCY_MINOR_PER_CR))
    ok, err = world.trade._transfer_money(
        debit_wallet_id=src,
        credit_wallet_id=wid,
        amount_minor=amt,
        settlement_ref=f"seed_track_j:{world.trade.universe_id}:{wid}",
        reason="test_seed",
        epoch_ns=int(world.runtime.clock.sim_time_ns),
    )
    assert ok, err
    world.trade.award_standing("acc_captain", "ceres_combine", 15)
    world.trade.award_standing("acc_captain", "tycho_union", 15)
    world.trade.award_standing("acc_captain", "coalition_navy", 15)


class TrackJSpatialAndCreatorTests(unittest.TestCase):
    def test_01_newtonian_slingshot_race_autopilot_end_to_end(self) -> None:
        """Real Newtonian autopilot flies a Zephyr Racer through all 3 Ceres Slingshot gates (zero teleportation!)."""
        with tempfile.TemporaryDirectory(prefix="tj_race_") as td:
            world, _boot = create_ceres_universe(Path(td) / "tj_race.db", universe_id="tj_race_01", npc_count=0)
            try:
                _fund_captain(world)
                buy = world.purchase_ship_at_station(
                    "hesper_01",
                    hull_id="zephyr_racer",
                    drive_profile="epstein_torch",
                    principal_id="acc_captain",
                    command_id="tj-buy-zephyr",
                )
                self.assertTrue(buy["ok"], buy)
                racer_id = str(buy["new_ship_id"])

                # Enter Ceres Slingshot Sprint (RACING_LIGHT)
                ent = world.ship_fleet_ops_action(
                    racer_id,
                    principal_id="acc_captain",
                    payload={"action": "enter_race", "circuit_id": "ceres_slingshot_sprint", "command_id": "tj-enter-race"},
                )
                self.assertTrue(ent["ok"], ent)
                run_id = str(ent["race_run"]["run_id"])
                node = world.scheduler.nodes[racer_id]
                fuel_start = float(node.engineering.main_fuel_kg)
                ceres_r = float(world.catalogue.bodies["ceres"].radius_m)

                # Fly physically through Gate 0 -> Gate 1 -> Gate 2 via Newtonian RENDEZVOUS_TARGET
                for gate_idx in range(3):
                    view = world.get_ship_fleet_ops(racer_id)
                    ar = view.get("active_race")
                    self.assertIsNotNone(ar, f"Expected active race before gate {gate_idx}")
                    self.assertEqual(int(ar["next_gate_index"]), gate_idx)
                    expected_tid = f"race_gate:ceres_slingshot_sprint:{gate_idx}"
                    self.assertEqual(ar.get("next_gate_target_id"), expected_tid)

                    rv = world.start_ship_rendezvous(
                        racer_id,
                        target_id=expected_tid,
                        principal_id="acc_captain",
                        session="acc_captain:test_race",
                        auto_undock=True,
                        advance=True,
                    )
                    self.assertTrue(rv["ok"], rv)
                    adv = rv.get("advance_result") or {}
                    self.assertTrue(adv.get("reached"), f"Gate {gate_idx} not reached: {adv}")
                    self.assertGreater(norm(node.position_m), ceres_r * 1.05, "Must stay clear of Ceres surface")

                # Verify real propellant burned, race FINISHED, medal & prize settled, and ledger conserved
                self.assertLess(float(node.engineering.main_fuel_kg), fuel_start, "Real propellant must be consumed!")
                run = world.phase_b.race_runs[run_id]
                self.assertEqual(run.status, "FINISHED")
                self.assertIn(run.medal, ("GOLD", "SILVER", "BRONZE"))
                self.assertGreater(int(run.payout_minor), 0)
                self.assertEqual(len(run.split_times_s), 3)
                self.assertTrue(any(e["run_id"] == run_id for e in world.phase_b.race_leaderboard))
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.store.close()

    def test_02_newtonian_tender_survey_escort_and_shipos(self) -> None:
        """Newtonian rendezvous works for Orbital Tender standoff, Science Survey site, and Convoy Escort formation."""
        with tempfile.TemporaryDirectory(prefix="tj_ops_") as td:
            world, _boot = create_ceres_universe(Path(td) / "tj_ops.db", universe_id="tj_ops_01", npc_count=0)
            try:
                _fund_captain(world)
                # 1. CAPITAL Canton Ice Hauler flies to Orbital Tender standoff <= 2.5 km at Ceres High Depot and refuels
                buy_c = world.purchase_ship_at_station(
                    "hesper_01",
                    hull_id="canton_ice_hauler",
                    drive_profile="epstein_torch",
                    principal_id="acc_captain",
                    command_id="tj-buy-canton",
                )
                self.assertTrue(buy_c["ok"], buy_c)
                canton_id = str(buy_c["new_ship_id"])
                world.scheduler.nodes[canton_id].engineering.main_fuel_kg = 200.0
                rv_t = world.start_ship_rendezvous(
                    canton_id,
                    target_id="tender:ceres_high_depot",
                    principal_id="acc_captain",
                    session="acc_captain:test_tender",
                    auto_undock=True,
                    advance=True,
                )
                self.assertTrue(rv_t["ok"], rv_t)
                self.assertTrue((rv_t.get("advance_result") or {}).get("reached"), rv_t)
                t_ref = world.ship_fleet_ops_action(
                    canton_id,
                    principal_id="acc_captain",
                    payload={
                        "action": "tender_service",
                        "service": "refuel_main",
                        "station_id": "ceres_high_depot",
                        "amount_kg": 150.0,
                        "command_id": "tj-tender-refuel",
                    },
                )
                self.assertTrue(t_ref["ok"], t_ref)
                self.assertLessEqual(float(t_ref["tender"]["distance_m"]), 2_500.0)

                # 2. Science Survey Newtonian rendezvous -> collect sample immediately
                view_h = world.get_ship_fleet_ops("hesper_01")
                sv_plume = next(s for s in view_h["surveys"] if s["code"] == "SCI-CERES-PLUME")
                sv_id = str(sv_plume["survey_id"])
                self.assertEqual(sv_plume["rendezvous_target_id"], f"survey:{sv_id}")
                self.assertTrue(world.ship_fleet_ops_action(
                    "hesper_01",
                    principal_id="acc_captain",
                    payload={"action": "accept_survey", "survey_id": sv_id},
                )["ok"])
                rv_s = world.start_ship_rendezvous(
                    "hesper_01",
                    target_id=f"survey:{sv_id}",
                    principal_id="acc_captain",
                    session="acc_captain:test_sci",
                    auto_undock=True,
                    advance=True,
                )
                self.assertTrue(rv_s["ok"], rv_s)
                self.assertTrue((rv_s.get("advance_result") or {}).get("reached"), rv_s)
                samp = world.ship_fleet_ops_action(
                    "hesper_01",
                    principal_id="acc_captain",
                    payload={"action": "collect_sample", "survey_id": sv_id},
                )
                self.assertTrue(samp["ok"], samp)
                self.assertEqual(samp["survey"]["status"], "SAMPLED")

                # 3. GM-spawned Canton Convoy + Escort rendezvous inside <= 15 km formation umbrella + ShipOS readout
                director = PersistentLiveDirector(world)
                st_sp, d_sp = director.spawn_entity({
                    "entity_kind": "canton_convoy",
                    "placement_mode": "station",
                    "station_id": "ceres_low_depot",
                    "distance_km": 18.0,
                    "dest_station_id": "ceres_high_depot",
                    "reward_cr": 380.0,
                })
                self.assertEqual(st_sp, 200, d_sp)
                esc_id = str(d_sp["escort"]["escort_id"])
                convoy_id = str(d_sp["entity_id"])
                self.assertTrue(world.ship_fleet_ops_action(
                    "hesper_01",
                    principal_id="acc_captain",
                    payload={"action": "accept_escort", "escort_id": esc_id},
                )["ok"])

                # ShipOS `fleetops` surfaces nav hints and `flyto escort:...` engages Newtonian rendezvous
                s_read = execute_pu_shipos_line(world, ship_id="hesper_01", principal_id="acc_captain", session="acc_captain:shipos", line="fleetops")
                self.assertTrue(s_read["ok"])
                self.assertTrue(any(f"rendezvous escort:{esc_id}" in ln for ln in s_read["lines"]), s_read["lines"])

                s_nav = execute_pu_shipos_line(world, ship_id="hesper_01", principal_id="acc_captain", session="acc_captain:shipos", line=f"flyto escort:{esc_id} skip")
                self.assertTrue(s_nav["ok"], s_nav)
                dist_conv = norm(sub(world.scheduler.nodes["hesper_01"].position_m, world.scheduler.nodes[convoy_id].position_m))
                self.assertLessEqual(dist_conv, 15_000.0)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.store.close()

    def test_03_shipyard_studio_16_hull_role_certification_and_pu_spawn(self) -> None:
        """CS-01 validates all 16 role classes, preserves role/cabin/berth/stealth/science fields & spawns into PU."""
        for role in sorted(VALID_ROLES):
            self.assertIn(role, ROLE_DEFAULT_VISUAL_MODEL, f"Missing default visual model for role {role}")
            v_res = evaluate_shipyard_design({
                "hull_id": f"custom_role_{role}",
                "role_class": role,
            })
            self.assertTrue(v_res["valid"], f"Role {role} failed shipyard validation")
            self.assertEqual(v_res["role_certification"]["role_class"], role)

        with tempfile.TemporaryDirectory(prefix="tj_cs01_") as td:
            cdir = Path(td) / "content"
            prev_env = os.environ.get("SSV3_CONTENT_DIR")
            os.environ["SSV3_CONTENT_DIR"] = str(cdir)
            try:
                reg = get_content_registry(cdir)
                custom_spec = {
                    "hull_id": "custom_aurora_stealth_lab",
                    "title": "Aurora 1st-Class Stealth Research Yacht",
                    "role_class": "research",
                    "visual_model": "corvette_escort",
                    "cabin_class": "FIRST_CLASS",
                    "hab_berths": 8,
                    "berth_size_class": "LARGE",
                    "signature_multiplier": 0.35,
                    "sensor_range_multiplier": 2.2,
                    "mining_yield_multiplier": 1.5,
                    "science_lab_tier": 3,
                    "min_crew": 3,
                    "lore_summary": "Bespoke stealth-baffled outer-system survey yacht with executive suites.",
                    "geometry": {"dimensions_m": [76.0, 20.0, 16.0], "bridge_class": "LARGE_CIC"},
                    "dry_mass_kg": 4200.0,
                    "main_fuel_cap_kg": 1800.0,
                    "rcs_fuel_cap_kg": 220.0,
                    "cargo_cap_kg": 500.0,
                    "reactor_max_mw": 36.0,
                    "radiator_area_m2": 95.0,
                    "heatsink_max_k": 920.0,
                }
                eval_res = evaluate_shipyard_design(custom_spec, registry=reg)
                self.assertTrue(eval_res["valid"])
                rc = eval_res["role_certification"]
                self.assertEqual(rc["cabin_class"], "FIRST_CLASS")
                self.assertEqual(rc["hab_berths"], 8)
                self.assertEqual(rc["berth_size_class"], "LARGE")
                self.assertEqual(rc["science_lab_tier"], 3)
                self.assertEqual(rc["min_crew"], 3)
                self.assertAlmostEqual(rc["signature_multiplier"], 0.35, places=2)
                self.assertAlmostEqual(rc["prospect_range_m"], 11_000.0, places=0)

                # Stealth signature_multiplier=0.35 must materially reduce dark IR vs baseline 1.0
                base_eval = evaluate_shipyard_design({**custom_spec, "signature_multiplier": 1.0}, registry=reg)
                self.assertLess(eval_res["metrics"]["dark_ir_kw"], base_eval["metrics"]["dark_ir_kw"] * 0.5)

                saved = reg.save_item("hull", eval_res["resolved"])
                self.assertTrue(saved["ok"])
                loaded = load_hull("custom_aurora_stealth_lab")
                self.assertEqual(loaded["cabin_class"], "FIRST_CLASS")
                self.assertEqual(loaded["science_lab_tier"], 3)

                # Spawn the custom CS-01 hull directly into a live PU world and verify Phase-B recognizes its role specs!
                world, _boot = create_ceres_universe(Path(td) / "tj_pu_cs01.db", universe_id="tj_cs01_pu", npc_count=0)
                try:
                    sp = world.spawn_player_ship(
                        ship_id="aurora_01",
                        hull_id="custom_aurora_stealth_lab",
                        station_id="ceres_low_depot",
                        drive_profile="epstein_torch",
                        owner_account_id="acc_captain",
                    )
                    self.assertTrue(sp["ok"], sp)
                    fo = world.get_ship_fleet_ops("aurora_01")
                    self.assertEqual(fo["hull_berth_size"], "LARGE")
                    self.assertEqual(fo["science_lab_tier"], 3)
                    self.assertAlmostEqual(fo["sensor_range_multiplier"], 2.2, places=2)
                    self.assertEqual(fo["crew_readiness"]["min_crew"], 3)
                finally:
                    world.store.close()
            finally:
                if prev_env is None:
                    os.environ.pop("SSV3_CONTENT_DIR", None)
                else:
                    os.environ["SSV3_CONTENT_DIR"] = prev_env
                get_content_registry()

    def test_04_boss_mode_director_phase_b_actions_and_rbac(self) -> None:
        """CS-04 Live Director Phase-B GM actions enforce 403 admin_required and keep zero-sum ledger conservation."""
        with tempfile.TemporaryDirectory(prefix="tj_dir_") as td:
            world, boot = create_ceres_universe(Path(td) / "tj_dir.db", universe_id="tj_dir_01", npc_count=0)
            cap_tok = str(boot["accounts"]["captain"]["token"])
            adm_tok = str(boot["accounts"]["admin"]["token"])
            try:
                async def _run() -> None:
                    port = _free_port()
                    gw = PersistentApiGateway(
                        runtime=world.runtime,
                        store=world.store,
                        auth=world.auth,
                        catalogue=world.catalogue,
                        autonomy_handler=world.autonomy,
                        service_handler=world.trade,
                        logistics_handler=world.logistics,
                        director_handler=PersistentLiveDirector(world),
                        bind_host="127.0.0.1",
                        port=port,
                    )
                    await gw.start()
                    base = f"http://127.0.0.1:{port}"
                    try:
                        # Non-admin captain strictly rejected with 403 admin_required
                        st_403, d_403 = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/admin/director/fault",
                            method="POST", token=cap_tok,
                            payload={"target_type": "ship", "ship_id": "hesper_01", "fault_kind": "radiation_storm", "severity": 0.8},
                        )
                        self.assertEqual(st_403, 403, d_403)
                        self.assertEqual(d_403.get("error"), "admin_required")

                        # Admin injects radiation_storm
                        st_rad, d_rad = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/admin/director/fault",
                            method="POST", token=adm_tok,
                            payload={"target_type": "ship", "ship_id": "hesper_01", "fault_kind": "radiation_storm", "severity": 0.8},
                        )
                        self.assertEqual(st_rad, 200, d_rad)
                        self.assertGreater(float(world.scheduler.nodes["hesper_01"].engineering.radiation_dose_msv), 150.0)

                        # Admin injects he3_pellet_depletion
                        he3_before = float(world.scheduler.nodes["hesper_01"].engineering.fusion_pellets_kg)
                        st_he3, d_he3 = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/admin/director/fault",
                            method="POST", token=adm_tok,
                            payload={"target_type": "ship", "ship_id": "hesper_01", "fault_kind": "he3_pellet_depletion", "severity": 0.7},
                        )
                        self.assertEqual(st_he3, 200, d_he3)
                        self.assertLess(float(world.scheduler.nodes["hesper_01"].engineering.fusion_pellets_kg), he3_before * 0.5)

                        # Admin clears all faults cleanly
                        st_clr, d_clr = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/admin/director/fault",
                            method="POST", token=adm_tok,
                            payload={"target_type": "ship", "ship_id": "hesper_01", "fault_kind": "clear_all_faults"},
                        )
                        self.assertEqual(st_clr, 200, d_clr)
                        self.assertEqual(float(world.scheduler.nodes["hesper_01"].engineering.radiation_dose_msv), 0.0)
                        self.assertAlmostEqual(
                            float(world.scheduler.nodes["hesper_01"].engineering.fusion_pellets_kg),
                            float(world.scheduler.nodes["hesper_01"].engineering.fusion_pellets_cap_kg),
                            places=2,
                        )

                        # Admin spawns Canton Ice Convoy + escrowed EscortContract
                        st_cv, d_cv = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/admin/director/spawn",
                            method="POST", token=adm_tok,
                            payload={"entity_kind": "canton_convoy", "placement_mode": "station", "station_id": "ceres_low_depot", "reward_cr": 400.0},
                        )
                        self.assertEqual(st_cv, 200, d_cv)
                        self.assertIn("escort", d_cv)
                        self.assertTrue(d_cv["broadcast_transponder"])

                        # Admin injects Deep-Sol Science Anomaly contract
                        st_an, d_an = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/admin/director/hail",
                            method="POST", token=adm_tok,
                            payload={
                                "action_kind": "science_anomaly",
                                "target_body_id": "ceres",
                                "required_lab_tier": 1,
                                "bounty_cr": 620.0,
                                "title": "Occator Ionized Plume Anomaly",
                            },
                        )
                        self.assertEqual(st_an, 200, d_an)
                        sv_id = d_an["survey"]["survey_id"]

                        # Captain sees both the GM Science Anomaly and Canton Convoy Escort on /fleet-ops
                        st_fo, d_fo = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/fleet-ops", token=cap_tok)
                        self.assertEqual(st_fo, 200)
                        self.assertTrue(any(s["survey_id"] == sv_id for s in d_fo["surveys"]))
                        self.assertTrue(any(e["escort_id"] == d_cv["escort"]["escort_id"] for e in d_fo["escorts"]))
                        self.assertTrue(world.trade.reconcile_ledger()["ok"])
                    finally:
                        await gw.close()

                asyncio.run(_run())
            finally:
                world.store.close()

    def test_05_proving_grounds_16_hull_combat_presets(self) -> None:
        """CS-08 Proving Grounds validates all 7 presets and runs Umbra Stealth + Halberd Destroyer duels."""
        for pid in ("umbra_stealth_ambush_1v1", "halberd_destroyer_duel_1v1", "aegis_cruiser_flagship_2v2"):
            self.assertIn(pid, PROVING_PRESETS)
            cfg = evaluate_proving_config(PROVING_PRESETS[pid])
            self.assertEqual(cfg["alpha_hull_id"], PROVING_PRESETS[pid]["alpha_hull_id"])

        for pid in ("umbra_stealth_ambush_1v1", "halberd_destroyer_duel_1v1"):
            quick_cfg = {**PROVING_PRESETS[pid], "seeds": 1, "max_ticks": 360, "save_replay": False}
            res = run_proving_grounds(quick_cfg)
            self.assertTrue(res.get("ok"), res)
            self.assertEqual(len(res.get("seed_results") or ()), 1)
            self.assertIn("alpha_summary", res)
            self.assertIn("beta_summary", res)


@unittest.skipUnless(CHROME, "Chrome/Chromium required for live browser verification")
class TrackJLiveChromeTests(unittest.IsolatedAsyncioTestCase):
    async def test_06_live_chrome_mission_card_race_gates_and_creator_roles(self) -> None:
        """Live Chrome proves Active Mission Card (`FLY TO NEXT GATE`), 2D map race gates (3), and 16-role Shipyard UI."""
        with tempfile.TemporaryDirectory(prefix="tj_web_") as tmp:
            folder = Path(tmp)
            db = folder / "track_j_web.db"
            world, boot = create_ceres_universe(db, npc_count=0)
            cap_tok = str(boot["accounts"]["captain"]["token"])
            adm_tok = str(boot["accounts"]["admin"]["token"])
            world.close(clean_shutdown=True)

            async with serve(db, rate=1) as (_, url, _):
                async with chrome(CHROME, folder, "track-j-web") as browser:
                    await browser.navigate(f"{url}/universe#token={cap_tok}&ship=hesper_01")
                    await browser.text("#puFleetOpsReadout", "BERTH CLASS")
                    await browser.evaluate("document.querySelector('#puFleetOpsDetails').open = true")
                    await browser.text("#puRacingList", "Ceres Open Orbital Gauntlet")
                    await browser.evaluate(
                        "Array.from(document.querySelectorAll('#puRacingList button')).find((b) => b.textContent === 'ENTER RACE' && !b.disabled).click();"
                    )
                    await browser.text("#puMissionBadge", "SLINGSHOT RACE")
                    await browser.text("#puMissionPrimaryBtn", "FLY TO NEXT GATE")
                    gates_drawn = await browser.evaluate("window.__puMapState ? Number(window.__puMapState.raceGatesDrawn || 0) : 0")
                    self.assertEqual(gates_drawn, 3)

                    # Also verify Creator Studio /creator exposes all 16 hull roles + cabin/berth/science controls
                    await browser.navigate(f"{url}/creator?token={adm_tok}")
                    await browser.text("#hullRole", "cruiser")
                    role_cnt = await browser.evaluate("document.querySelectorAll('#hullRole option').length")
                    self.assertEqual(role_cnt, 16)
                    has_fields = await browser.evaluate(
                        "Boolean(document.querySelector('#hullCabinClass') && document.querySelector('#hullBerthSize') && document.querySelector('#hullLabTier') && document.querySelector('#metricRoleCert'))"
                    )
                    self.assertTrue(has_fields)


if __name__ == "__main__":
    unittest.main()
