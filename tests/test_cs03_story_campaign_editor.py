"""CS-03 Creation Suite · Story, Radio Hail & Campaign Graph Editor Verification (ADR-098):
1. Narrative hail DAG linter: dangling after_hail hail/choice refs, 2/3-node cycles, unreachable
   flag-gated hails, <1800-tick rushed timers, invalid timeout_choice, scenario contact/berth/objective
   cross-checks, and pure-Python Dialogue Walkthrough Simulator (MERCHANT IFF bluff pass vs fail).
2. Branching multi-mission Campaign DAG linter (cycles, orphan nodes, cross-mission dead-end flags,
   stock 'iron_in_the_dust' immutability), end-to-end CS-01 + CS-02 + CS-03 two-branch playthrough in
   authoritative Simulation + CampaignLedger, and Persistent Universe ADMIN RBAC on story/campaign writes.
3. Live headless Chrome CDP E2E on /creator#suite=cs03 at 1440x960 desktop & 390x844 mobile
   (<= 2 px horizontal overflow, pure-SVG Hail & Campaign DAG rendering, live IFF bluff simulator,
   1-click Story-to-Mission 10-tick save, and custom CS-01+CS-02+CS-03 campaign save).
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from flight_lab.campaign import CampaignLedger
from flight_lab.campaigns import is_valid_campaign, list_all_campaigns, load_campaign
from flight_lab.creation import (
    ContentRegistry,
    build_preset_campaign,
    build_preset_mission,
    build_preset_story,
    dispatch_creator_api,
    evaluate_campaign_design,
    evaluate_mission_design,
    evaluate_narrative_design,
    simulate_narrative_walkthrough,
)
from flight_lab.creation.studio_server import CreatorStudioServer as StudioServer
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_sol_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from tools.tactical_browser_smoke import chrome as cdp_chrome


def _find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


async def _http_req(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    token: str | None = None,
    body: dict | None = None,
) -> tuple[int, dict]:
    reader, writer = await asyncio.open_connection(host, port)
    try:
        payload = json.dumps(body).encode("utf-8") if body is not None else b""
        hdrs = [
            f"{method} {path} HTTP/1.1",
            f"Host: {host}:{port}",
            "Connection: close",
        ]
        if token:
            hdrs.append(f"Authorization: Bearer {token}")
        if body is not None:
            hdrs.append("Content-Type: application/json")
            hdrs.append(f"Content-Length: {len(payload)}")
        raw = ("\r\n".join(hdrs) + "\r\n\r\n").encode("latin1") + payload
        writer.write(raw)
        await writer.drain()
        resp = await asyncio.wait_for(reader.read(), timeout=15.0)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
    head, _, raw_body = resp.partition(b"\r\n\r\n")
    status_line = head.decode("latin1").split("\r\n", 1)[0]
    code = int(status_line.split(" ")[1])
    data = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    return code, data


class TestCs03StoryCampaignEditor(unittest.TestCase):
    def test_hail_dag_linter_cycles_unreachable_timers_bluffs_and_walkthrough_sim(self) -> None:
        base_story = build_preset_story("smuggler_inspection", "custom_lint_check")
        ev_ok = evaluate_narrative_design(base_story)
        self.assertTrue(ev_ok["valid"])
        self.assertEqual(ev_ok["metrics"]["hail_count"], 2)
        self.assertEqual(ev_ok["metrics"]["iff_bluff_count"], 1)

        # 1. Dangling after_hail hail_id & choice_id rejected
        bad_ref = copy.deepcopy(base_story)
        bad_ref["hails"][1]["trigger"] = {"after_hail": "nonexistent_hail"}
        with self.assertRaisesRegex(ValueError, "dangling_after_hail_ref"):
            evaluate_narrative_design(bad_ref)

        bad_choice_ref = copy.deepcopy(base_story)
        bad_choice_ref["hails"][1]["trigger"] = {
            "after_hail": {"hail_id": "picket_iff_challenge", "choice_id": "nonexistent_choice"}
        }
        with self.assertRaisesRegex(ValueError, "dangling_after_hail_choice_ref"):
            evaluate_narrative_design(bad_choice_ref)

        # 2. Directed after_hail cycle (h1 -> h2 -> h1) rejected
        cyc_story = copy.deepcopy(base_story)
        cyc_story["hails"][0]["trigger"] = {"after_hail": "berth_clearance_confirm"}
        cyc_story["hails"][1]["trigger"] = {"after_hail": "picket_iff_challenge"}
        with self.assertRaisesRegex(ValueError, "narrative_hail_cycle_detected"):
            evaluate_narrative_design(cyc_story)

        # 3. Unreachable flag-gated hail rejected
        unreach = copy.deepcopy(base_story)
        unreach["hails"][1]["trigger"] = {"flag_set": {"impossible_flag": True}}
        with self.assertRaisesRegex(ValueError, "unreachable_hail_flag"):
            evaluate_narrative_design(unreach)

        # 4. Rushed <1800-tick interactive timer & invalid timeout_choice rejected
        short_timer = copy.deepcopy(base_story)
        short_timer["hails"][0]["timeout_ticks"] = 900
        with self.assertRaisesRegex(ValueError, "hail_timeout_too_short"):
            evaluate_narrative_design(short_timer)

        bad_tchoice = copy.deepcopy(base_story)
        bad_tchoice["hails"][0]["timeout_choice"] = "not_a_choice"
        with self.assertRaisesRegex(ValueError, "invalid_timeout_choice"):
            evaluate_narrative_design(bad_tchoice)

        # 5. Scenario context cross-checks: unknown contact in range_lte & unsatisfiable objective flag
        scen_ctx = build_preset_mission("orbital_dock", "custom_ctx_check")
        bad_ctx_story = copy.deepcopy(base_story)
        bad_ctx_story["hails"][0]["trigger"] = {"range_lte": {"target_id": "phantom_contact", "m": 800}}
        with self.assertRaisesRegex(ValueError, "unknown_contact_in_range_lte"):
            evaluate_narrative_design(bad_ctx_story, scenario_context=scen_ctx)

        scen_unsat = copy.deepcopy(scen_ctx)
        scen_unsat["objective"] = {
            "type": "campaign_mission",
            "victory_mode": "any",
            "victory_conditions": [{"kind": "flag_set", "flag": "never_set_flag"}],
        }
        scen_unsat["narrative"] = copy.deepcopy(base_story)
        with self.assertRaisesRegex(ValueError, "unsatisfiable_objective_flag"):
            evaluate_mission_design(scen_unsat, run_10_tick_sim=False)

        # 6. Interactive Dialogue Walkthrough Simulator: bluff FAIL (COALITION) vs bluff PASS (MERCHANT)
        sim_fail = simulate_narrative_walkthrough(
            base_story,
            initial_iff="COALITION",
            steps=[{"action": "choose", "hail_id": "picket_iff_challenge", "choice_id": "transmit_merchant_iff"}],
        )
        self.assertTrue(sim_fail["flags"].get("bluff_exposed"))
        self.assertNotIn("inspection_cleared", sim_fail["flags"])
        self.assertLess(sim_fail["reputation"]["coalition_navy"], 0)
        self.assertEqual(len(sim_fail["eligible_hails"]), 0)
        self.assertEqual(sim_fail["blocked_hails"][0]["hail_id"], "berth_clearance_confirm")

        sim_pass = simulate_narrative_walkthrough(
            base_story,
            initial_iff="MERCHANT",
            steps=[{"action": "choose", "hail_id": "picket_iff_challenge", "choice_id": "transmit_merchant_iff"}],
        )
        self.assertTrue(sim_pass["flags"].get("inspection_cleared"))
        self.assertGreater(sim_pass["reputation"]["coalition_navy"], 0)
        self.assertEqual([b["id"] for b in sim_pass["recovered_black_boxes"]], ["bb_lane_cipher"])
        self.assertEqual([h["id"] for h in sim_pass["eligible_hails"]], ["berth_clearance_confirm"])

    def test_campaign_dag_linter_branching_campaign_ledger_execution_and_pu_rbac(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td) / "overlay"
            with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                reg = ContentRegistry(cdir)

                # 1. Campaign DAG cycle, orphan node, dead-end flag & stock immutability checks
                base_camp = build_preset_campaign("three_act_branching", "custom_dag_test")
                self.assertTrue(evaluate_campaign_design(base_camp, registry=reg)["valid"])

                cyc_camp = copy.deepcopy(base_camp)
                cyc_camp["missions"][3]["default_next_node_id"] = "act1_silent_lane"
                with self.assertRaisesRegex(ValueError, "campaign_cycle_detected"):
                    evaluate_campaign_design(cyc_camp, registry=reg)

                orphan_camp = copy.deepcopy(base_camp)
                orphan_camp["missions"].append({
                    "node_id": "orphan_mission_99",
                    "act": 4,
                    "act_title": "Lost Act",
                    "scenario_id": "encounter_01",
                    "title": "Unreachable Sortie",
                    "default_hull": "corvette_escort",
                    "default_next_node_id": None,
                })
                with self.assertRaisesRegex(ValueError, "unreachable_campaign_mission"):
                    evaluate_campaign_design(orphan_camp, registry=reg)

                dead_flag_camp = copy.deepcopy(base_camp)
                dead_flag_camp["missions"][0]["next_mission_rules"][0]["when"] = {
                    "flag_set": {"flag_no_scenario_sets": True}
                }
                with self.assertRaisesRegex(ValueError, "dead_end_campaign_flag"):
                    evaluate_campaign_design(dead_flag_camp, registry=reg)

                with self.assertRaisesRegex(ValueError, "cannot_overwrite_stock_campaign"):
                    reg.save_item("campaigns", build_preset_campaign("three_act_branching", "iron_in_the_dust"))
                with self.assertRaisesRegex(ValueError, "cannot_delete_stock_item"):
                    reg.delete_item("campaigns", "iron_in_the_dust")

                # 2. Full CS-01 + CS-02 + CS-03 custom branching campaign execution in Simulation + CampaignLedger
                reg.save_item("hull", {
                    "hull_id": "custom_shadow_cutter",
                    "title": "Shadow Cutter 38m",
                    "role_class": "recon",
                    "visual_model": "kestrel_recon",
                    "dry_mass_kg": 1150.0,
                    "main_fuel_cap_kg": 420.0,
                    "rcs_fuel_cap_kg": 75.0,
                    "geometry": {"dimensions_m": [38.0, 10.0, 8.0], "bridge_class": "SMALL_CANOPY"},
                    "enabled_seats": ["helm", "engineering", "ops", "command"],
                })

                def _make_branch_scenario(sid: str, title: str, narr: dict) -> dict:
                    m = build_preset_mission("combat_duel", sid)
                    m["title"] = title
                    m["ship"]["hull_id"] = "custom_shadow_cutter"
                    m["narrative"] = narr
                    return m

                act1_narr = {
                    "mission_id": "custom_coup_act1",
                    "briefing": "Pass MERCHANT IFF check at Ceres picket or burn dark.",
                    "black_boxes": [{"id": "bb_coup_key", "title": "Coup Key", "summary": "Docking cipher."}],
                    "hails": [
                        {
                            "id": "act1_picket",
                            "sender": "CERES PICKET",
                            "faction": "ceres_combine",
                            "text": "Transmit MERCHANT manifest now.",
                            "trigger": {"tick_gte": 1},
                            "timeout_ticks": 2400,
                            "timeout_choice": "bluff_iff",
                            "choices": [
                                {
                                    "id": "bluff_iff",
                                    "label": "Send MERCHANT manifest",
                                    "effects": {
                                        "require_iff": "MERCHANT",
                                        "set_flag": {"cover_intact": True},
                                        "reputation": {"ceres_combine": 12},
                                        "unlock_black_box": ["bb_coup_key"],
                                        "end_outcome": "SUCCESS",
                                        "fail_effects": {
                                            "set_flag": {"cover_blown": True},
                                            "reputation": {"ceres_combine": -12},
                                            "end_outcome": "SURVIVED",
                                        },
                                    },
                                }
                            ],
                        }
                    ],
                }
                act2a_narr = {
                    "mission_id": "custom_coup_act2a",
                    "briefing": "Covert dock rendezvous.",
                    "hails": [
                        {
                            "id": "act2a_contact",
                            "sender": "UNION MOLE",
                            "faction": "tycho_union",
                            "text": "Welcome aboard the shadow lane.",
                            "trigger": {"tick_gte": 1},
                            "timeout_ticks": 2400,
                            "timeout_choice": "seal_accord",
                            "choices": [
                                {
                                    "id": "seal_accord",
                                    "label": "Seal Ghost Accord",
                                    "effects": {"set_flag": {"ghost_sealed": True}, "end_outcome": "SUCCESS"},
                                }
                            ],
                        }
                    ],
                }
                act2b_narr = {
                    "mission_id": "custom_coup_act2b",
                    "briefing": "Loud breakout under fire.",
                    "hails": [
                        {
                            "id": "act2b_alarm",
                            "sender": "PATROL COMMAND",
                            "faction": "coalition_navy",
                            "text": "Stand down immediately!",
                            "trigger": {"tick_gte": 1},
                            "timeout_ticks": 2400,
                            "timeout_choice": "punch_through",
                            "choices": [
                                {
                                    "id": "punch_through",
                                    "label": "Full torch breakout",
                                    "effects": {"set_flag": {"broke_line": True}, "end_outcome": "SUCCESS"},
                                }
                            ],
                        }
                    ],
                }

                reg.save_item("scenarios", _make_branch_scenario("custom_coup_act1", "Act 1 · Picket Line", act1_narr))
                reg.save_item("scenarios", _make_branch_scenario("custom_coup_act2a", "Act 2A · Shadow Lane", act2a_narr))
                reg.save_item("scenarios", _make_branch_scenario("custom_coup_act2b", "Act 2B · Iron Breakout", act2b_narr))

                coup_campaign = {
                    "campaign_id": "custom_pallas_coup",
                    "title": "The Ceres Cipher",
                    "subtitle": "2-Act Branching Test Campaign",
                    "starting_credits": 900,
                    "entry_node_id": "node_act1",
                    "missions": [
                        {
                            "node_id": "node_act1",
                            "mission_num": 1,
                            "act": 1,
                            "act_title": "Deception",
                            "scenario_id": "custom_coup_act1",
                            "title": "Picket Line",
                            "default_hull": "custom_shadow_cutter",
                            "next_mission_rules": [
                                {
                                    "label": "Cover Intact -> Shadow Lane",
                                    "when": {"flag_set": {"cover_intact": True}},
                                    "next_node_id": "node_act2a",
                                }
                            ],
                            "default_next_node_id": "node_act2b",
                        },
                        {
                            "node_id": "node_act2a",
                            "mission_num": 2,
                            "act": 2,
                            "act_title": "Whisper",
                            "scenario_id": "custom_coup_act2a",
                            "title": "Shadow Lane",
                            "default_hull": "custom_shadow_cutter",
                            "next_mission_rules": [],
                            "default_next_node_id": None,
                        },
                        {
                            "node_id": "node_act2b",
                            "mission_num": 2,
                            "act": 2,
                            "act_title": "Thunder",
                            "scenario_id": "custom_coup_act2b",
                            "title": "Iron Breakout",
                            "default_hull": "custom_shadow_cutter",
                            "next_mission_rules": [],
                            "default_next_node_id": None,
                        },
                    ],
                    "endings": [
                        {
                            "ending_id": "GHOST_ACCORD",
                            "title": "Ghost Accord",
                            "summary": "Unseen victory.",
                            "when": {"flag_set": {"cover_intact": True, "ghost_sealed": True}},
                        },
                        {
                            "ending_id": "IRON_BREAKOUT",
                            "title": "Iron Breakout",
                            "summary": "Fought clear.",
                            "when": {"flag_set": {"cover_blown": True, "broke_line": True}},
                        },
                    ],
                }
                saved_c = reg.save_item("campaigns", coup_campaign)
                self.assertTrue(saved_c["ok"], saved_c)
                self.assertTrue(is_valid_campaign("custom_pallas_coup"))
                self.assertIn("custom_pallas_coup", list_all_campaigns())
                self.assertEqual(load_campaign("custom_pallas_coup")["starting_credits"], 900)

                # Playthrough A: set MERCHANT IFF -> bluff succeeds -> branches to custom_coup_act2a -> GHOST_ACCORD!
                ledger_a = CampaignLedger("custom_pallas_coup")
                self.assertEqual(ledger_a.credits, 900)
                self.assertEqual(ledger_a.next_mission_scenario_id(), "custom_coup_act1")

                sim1_a = Simulation("custom_coup_act1", seed=10)
                ledger_a.apply_to_simulation(sim1_a)
                sim1_a.primary_ship.iff_mode = "MERCHANT"
                sim1_a.step()  # triggers act1_picket hail
                self.assertIsNotNone(sim1_a.narrative.active_hail)
                err = sim1_a.narrative.apply_hail_reply(
                    sim1_a.tick, sim1_a.primary_ship, None, "command", "act1_picket", "bluff_iff", sim1_a, []
                )
                self.assertIsNone(err)
                sim1_a.step()  # applies end_outcome="SUCCESS"
                ledger_a.apply_simulation_result(sim1_a, "custom_coup_act1")
                self.assertEqual(ledger_a.next_mission_scenario_id(), "custom_coup_act2a")
                self.assertIn("bb_coup_key", ledger_a.black_boxes)

                sim2_a = Simulation(ledger_a.next_mission_scenario_id(), seed=11)
                ledger_a.apply_to_simulation(sim2_a)
                self.assertTrue(sim2_a.narrative.flags.get("cover_intact"))
                sim2_a.step()
                sim2_a.narrative.apply_hail_reply(
                    sim2_a.tick, sim2_a.primary_ship, None, "command", "act2a_contact", "seal_accord", sim2_a, []
                )
                sim2_a.step()
                ledger_a.apply_simulation_result(sim2_a, "custom_coup_act2a")
                self.assertIsNone(ledger_a.next_mission_scenario_id())
                self.assertEqual(ledger_a.determine_ending(), "GHOST_ACCORD")

                # Playthrough B: keep default COALITION IFF -> bluff fails -> branches to custom_coup_act2b -> IRON_BREAKOUT!
                ledger_b = CampaignLedger("custom_pallas_coup")
                sim1_b = Simulation("custom_coup_act1", seed=12)
                ledger_b.apply_to_simulation(sim1_b)
                sim1_b.step()
                sim1_b.narrative.apply_hail_reply(
                    sim1_b.tick, sim1_b.primary_ship, None, "command", "act1_picket", "bluff_iff", sim1_b, []
                )
                sim1_b.step()
                ledger_b.apply_simulation_result(sim1_b, "custom_coup_act1")
                self.assertEqual(ledger_b.next_mission_scenario_id(), "custom_coup_act2b")

                sim2_b = Simulation(ledger_b.next_mission_scenario_id(), seed=13)
                ledger_b.apply_to_simulation(sim2_b)
                sim2_b.step()
                sim2_b.narrative.apply_hail_reply(
                    sim2_b.tick, sim2_b.primary_ship, None, "command", "act2b_alarm", "punch_through", sim2_b, []
                )
                sim2_b.step()
                ledger_b.apply_simulation_result(sim2_b, "custom_coup_act2b")
                self.assertEqual(ledger_b.determine_ending(), "IRON_BREAKOUT")

            # 3. Persistent Universe ADMIN RBAC check on /api/v2/creator/{story,campaigns}/* writes
            async def _check_pu_rbac() -> None:
                db_path = Path(td) / "pu_cs03.db"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    w, tokens = create_sol_universe(db_path, npc_count=0, starter_drive="epstein_torch", player_ships=1)
                    w.runtime.start()
                    gw = PersistentApiGateway(
                        w.runtime,
                        w.store,
                        w.auth,
                        w.catalogue,
                        bind_host="127.0.0.1",
                        port=0,
                        recovery_mgr=w.recovery,
                        planner_handler=w.autonomy.request_transfer_plans,
                        autonomy_handler=w.autonomy,
                        service_handler=w.services,
                        comms_handler=w.comms,
                        logistics_handler=w.logistics,
                        metrics_handler=w.collect_operational_metrics,
                    )
                    host, port = await gw.start()
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    try:
                        # Member can simulate dialogue walkthrough, but gets 403 on attach-scenario & campaign save/delete
                        rc_sim, d_sim = await _http_req(
                            host, port, "POST", "/api/v2/creator/story/simulate",
                            token=cap_tok,
                            body={"narrative": build_preset_story("smuggler_inspection", "custom_sim")},
                        )
                        self.assertEqual(rc_sim, 200, d_sim)

                        rc_att_deny, _ = await _http_req(
                            host, port, "POST", "/api/v2/creator/story/attach-scenario",
                            token=cap_tok,
                            body={
                                "target_scenario_id": "custom_pu_story_01",
                                "narrative": build_preset_story("smuggler_inspection", "custom_pu_story_01"),
                            },
                        )
                        self.assertEqual(rc_att_deny, 403)

                        camp_preset = build_preset_campaign("three_act_branching", "custom_pu_camp_01")
                        rc_cs_deny, _ = await _http_req(
                            host, port, "POST", "/api/v2/creator/campaigns/save",
                            token=cap_tok,
                            body={"campaign": camp_preset},
                        )
                        self.assertEqual(rc_cs_deny, 403)

                        rc_cs_adm, d_cs = await _http_req(
                            host, port, "POST", "/api/v2/creator/campaigns/save",
                            token=adm_tok,
                            body={"campaign": camp_preset},
                        )
                        self.assertEqual(rc_cs_adm, 200, d_cs)

                        rc_cd_deny, _ = await _http_req(
                            host, port, "DELETE", "/api/v2/creator/campaigns/custom_pu_camp_01",
                            token=cap_tok,
                        )
                        self.assertEqual(rc_cd_deny, 403)

                        rc_cd_adm, d_cd = await _http_req(
                            host, port, "DELETE", "/api/v2/creator/campaigns/custom_pu_camp_01",
                            token=adm_tok,
                        )
                        self.assertEqual(rc_cd_adm, 200, d_cd)
                    finally:
                        await gw.close()
                        w.close(clean_shutdown=True)

            asyncio.run(_check_pu_rbac())

    def test_live_chrome_creator_story_and_campaign_editor_e2e(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                cdir = Path(td) / "web_cs03_overlay"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    reg = ContentRegistry(cdir)
                    reg.save_item("hull", {
                        "hull_id": "custom_corsair_sloop",
                        "title": "Corsair Sloop 40m",
                        "role_class": "recon",
                        "visual_model": "kestrel_recon",
                        "dry_mass_kg": 1200.0,
                        "main_fuel_cap_kg": 440.0,
                        "rcs_fuel_cap_kg": 70.0,
                        "geometry": {"dimensions_m": [40.0, 11.0, 9.0], "bridge_class": "SMALL_CANOPY"},
                        "enabled_seats": ["helm", "engineering", "ops", "command"],
                    })

                    srv = StudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir)
                    host, port = await srv.start()
                    url = f"http://{host}:{port}/creator#suite=cs03"
                    try:
                        async with cdp_chrome(chrome_bin, Path(td), "cs03-story-editor") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(url)
                            await browser.wait(
                                "Boolean(document.getElementById('storyMain')) && "
                                "!document.getElementById('storyMain').classList.contains('hidden') && "
                                "(document.getElementById('storyMetricDag')?.textContent || '').includes('OK') && "
                                "document.querySelectorAll('#storyGraphSvg rect').length >= 3",
                                "CS-03 Story & Campaign Editor opened via #suite=cs03 with SVG Hail DAG rendered",
                                timeout=14.0,
                            )

                            await browser.button("CIVILIAN ENCOUNTERS", "#storySubBtnEncounters")
                            await browser.wait("document.getElementById('encounterTemplate').options.length === 13",
                                               "twelve stock templates and seeded selection")
                            await browser.evaluate("document.getElementById('encounterTemplate').value = 'ceres_rations_watch'")
                            await browser.button("START REHEARSAL", "#encounterRun")
                            await browser.button("Confirm rations inbound", "#encounterChoices button")
                            await browser.button("Sign the receiving log", "#encounterChoices button")
                            await browser.text("#encounterResult", "receiving log signed")
                            await browser.button("START REHEARSAL", "#encounterRun")
                            await browser.button("Let the offer expire", "#encounterChoices button")
                            await browser.text("#encounterResult", "returned to the regular manifest")
                            await browser.evaluate("document.getElementById('encounterTemplate').value = 'ceres_last_shift'")
                            await browser.button("START REHEARSAL", "#encounterRun")
                            await browser.button("Take the Finch call", "#encounterChoices button")
                            await browser.button("Check the replacement order in Freight", "#encounterChoices button")
                            await browser.button("Log the yard release", "#encounterChoices button")
                            await browser.button("Close The Last Shift", "#encounterChoices button")
                            await browser.text("#encounterResult", "Return logged")

                            await browser.evaluate("document.getElementById('encounterTemplate').value = 'belt_quiet_lantern'")
                            await browser.button("START REHEARSAL", "#encounterRun")
                            await browser.button("Take the recorder call", "#encounterChoices button")
                            await browser.button("Open the survey docket (tier-1 lab)", "#encounterChoices button")
                            await browser.button("Share the calibration table with the berths", "#encounterChoices button")
                            await browser.button("Log the new pump rate", "#encounterChoices button")
                            await browser.text("#encounterResult", "15% higher")

                            # Author a Saturn draft using the same JSON field available to players.
                            await browser.evaluate("document.getElementById('encounterLoadStock').closest('details').open = true")
                            await browser.button("COPY STOCK JSON", "#encounterLoadStock")
                            draft = json.loads(await browser.evaluate("document.getElementById('encounterDraft').value"))
                            template = next(row for row in draft["templates"] if row["id"] == "saturn_bread_and_water")
                            template.update(id="test_moon_works_relief", title="Moon Works Relief")
                            template["senders"] = ["Sana · Moon Works Desk"]
                            template["beats"]["dispatch"]["text"] = (
                                "The next filter shipment will cover a refinery restart. The rotation crew still need berths."
                            )
                            draft["templates"] = [template]
                            await browser.evaluate(f"""(() => {{
                                document.getElementById('encounterTemplate').value = '';
                                document.getElementById('encounterRegion').value = 'saturn';
                                document.getElementById('encounterDraft').value = {json.dumps(json.dumps(draft))};
                            }})()""")
                            await browser.button("START REHEARSAL", "#encounterRun")
                            await browser.text("#encounterResult", "Sana · Moon Works Desk")
                            await browser.button("Assign a fleet charter", "#encounterChoices button")
                            await browser.button("File the refinery report", "#encounterChoices button")
                            await browser.button("Close the relief journal", "#encounterChoices button")
                            await browser.text("#encounterResult", "The port filed the return log.")

                            template["beats"]["dispatch"]["choices"][0]["next"] = "return"
                            await browser.evaluate(
                                f"document.getElementById('encounterDraft').value = {json.dumps(json.dumps(draft))}"
                            )
                            await browser.button("START REHEARSAL", "#encounterRun")
                            await browser.text("#encounterResult", "advance the journey evidence")

                            # 1. Interactive Dialogue Walkthrough Simulator: switch IFF to MERCHANT & pass bluff
                            await browser.evaluate("""(() => {
                                document.getElementById('storySubBtnSim').click();
                                const iffSel = document.getElementById('storySimIffMode');
                                iffSel.value = 'MERCHANT';
                                iffSel.dispatchEvent(new Event('change'));
                            })()""")
                            await browser.wait(
                                "document.querySelector('[data-sim-choice=\"transmit_merchant_iff\"]') !== null",
                                "Dialogue Simulator rendered active picket challenge choice button",
                                timeout=10.0,
                            )
                            await browser.evaluate("document.querySelector('[data-sim-choice=\"transmit_merchant_iff\"]').click()")
                            await browser.wait(
                                "document.getElementById('storySimTranscript').textContent.includes('BLUFF_PASSED') && "
                                "document.getElementById('storySimActiveBox').textContent.includes('TYCHO TRAFFIC CONTROL')",
                                "MERCHANT IFF bluff passed and unlocked follow-up Traffic Control hail",
                                timeout=10.0,
                            )

                            # 2. Save authored story onto custom overlay scenario (10-tick certified!)
                            await browser.evaluate("""(() => {
                                document.getElementById('storyTargetScenarioId').value = 'custom_smuggler_story_01';
                                document.getElementById('saveStoryMissionBtn').click();
                            })()""")
                            await browser.wait(
                                "document.getElementById('storyStatusToast').textContent.includes('custom_smuggler_story_01')",
                                "Story graph attached & saved onto custom_smuggler_story_01",
                                timeout=10.0,
                            )

                            # 3. Switch to Campaign Arc Graph tab, assign CS-02 custom_smuggler_story_01 & CS-01 custom_corsair_sloop, save campaign!
                            await browser.evaluate("""(() => {
                                document.getElementById('storySubBtnCampaign').click();
                                document.getElementById('campId').value = 'custom_browser_campaign_01';
                                document.getElementById('campId').dispatchEvent(new Event('input'));
                                document.getElementById('campTitle').value = 'Corsair Shadow Arc';
                                document.getElementById('campTitle').dispatchEvent(new Event('input'));
                                const hSel = document.getElementById('campNodeHull');
                                hSel.value = 'custom_corsair_sloop';
                                hSel.dispatchEvent(new Event('change'));
                            })()""")
                            await browser.wait(
                                "!document.getElementById('storyCertBanner').classList.contains('invalid')",
                                "Campaign DAG certified with custom CS-01 hull",
                                timeout=10.0,
                            )
                            await browser.evaluate("document.getElementById('saveCampaignBtn').click()")
                            await browser.wait(
                                "document.getElementById('storyStatusToast').textContent.includes('custom_browser_campaign_01')",
                                "Custom branching campaign saved to overlay",
                                timeout=10.0,
                            )

                            # 4. Responsive overflow <= 2px check at 1440x960 desktop & 390x844 mobile
                            for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                                await browser.call("Emulation.setDeviceMetricsOverride", width=vw, height=vh, deviceScaleFactor=1, mobile=mob)
                                await browser.evaluate("window.dispatchEvent(new Event('resize'))")
                                await asyncio.sleep(0.2)
                                layout = await browser.evaluate("""(() => ({
                                    overflowX: document.documentElement.scrollWidth - window.innerWidth,
                                    campInvCount: document.querySelectorAll('#customCampaignInventoryList .inv-item').length,
                                    svgPaths: document.querySelectorAll('#storyGraphSvg path').length,
                                    certified: !document.getElementById('storyCertBanner').classList.contains('invalid'),
                                }))()""")
                                self.assertLessEqual(layout["overflowX"], 2, (vw, layout))
                                self.assertEqual(layout["campInvCount"], 1, layout)
                                self.assertGreaterEqual(layout["svgPaths"], 2, layout)
                                self.assertTrue(layout["certified"], layout)

                            self.assertTrue((cdir / "scenarios" / "custom_smuggler_story_01.json").is_file())
                            camp_file = cdir / "campaigns" / "custom_browser_campaign_01.json"
                            self.assertTrue(camp_file.is_file())
                            saved_camp = json.loads(camp_file.read_text(encoding="utf-8"))
                            self.assertEqual(saved_camp["missions"][0]["default_hull"], "custom_corsair_sloop")
                    finally:
                        await srv.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
