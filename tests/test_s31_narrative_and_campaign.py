"""Sprint 31 verification: Narrative Comms Director, branching hails, black-box recovery, and CampaignLedger."""
from __future__ import annotations

import copy
from pathlib import Path
import tempfile
import unittest

from flight_lab.campaign import CampaignLedger
from flight_lab.replay import replay
from flight_lab.scenarios import load_scenario
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3


class Sprint31NarrativeAndCampaignTests(unittest.TestCase):
    def _sample_manifest(self) -> dict:
        m = copy.deepcopy(load_scenario("encounter_01"))
        m["scenario_id"] = "s31_test_mission"
        m["narrative"] = {
            "briefing": "Verify Syndicate checkpoint with bluff, ping black-box & faction reputation.",
            "hails": [
                {
                    "id": "hail_ping_inspect",
                    "sender": "PATROL_INSPECTOR",
                    "faction": "pallas_syndicate",
                    "text": "Declare cargo manifest or stand down for inspection.",
                    "timeout_ticks": 120,
                    "timeout_choice": "defy",
                    "trigger": {"tick_gte": 2, "sensor_ping": True},
                    "choices": [
                        {
                            "id": "bluff",
                            "label": "Transmit Merchant Manifest",
                            "effects": {
                                "require_iff": "MERCHANT",
                                "reputation": {"pallas_syndicate": 10, "tycho_union": 5},
                                "set_flag": {"passed_inspection": True},
                                "set_contact_hostile": {"corsair_01": False},
                                "fail_effects": {
                                    "reputation": {"pallas_syndicate": -15},
                                    "set_flag": {"bluff_caught": True},
                                    "set_contact_hostile": {"corsair_01": True},
                                },
                            },
                        },
                        {
                            "id": "defy",
                            "label": "Cut Comms & Burn",
                            "effects": {
                                "reputation": {"pallas_syndicate": -10, "tycho_union": 8},
                                "set_flag": {"defied_patrol": True},
                            },
                        },
                    ],
                }
            ],
            "black_boxes": [
                {
                    "id": "bb_derelict",
                    "title": "Freighter Recorder #44",
                    "summary": "Core manifold vented before Syndicate ambush.",
                    "source_id": "safe_nav",
                    "proximity_m": 250.0,
                }
            ],
        }
        return m

    def test_narrative_triggers_iff_bluff_timeout_and_black_box(self) -> None:
        manifest = self._sample_manifest()
        from flight_lab.narrative import NarrativeDirector

        # 1. Verify bluff fails when IFF is not MERCHANT, succeeds when IFF == MERCHANT
        sim_fail = Simulation("encounter_01", epoch="s31a")
        sim_fail.manifest = copy.deepcopy(manifest)
        sim_fail.narrative = NarrativeDirector(sim_fail.manifest)
        s = sim_fail.primary_ship
        sim_fail.step([
            ("sess", {"v": 2, "type": "claim", "epoch": sim_fail.epoch, "session": "sess", "seq": 1, "seen_tick": sim_fail.tick, "seat": "helm"}),
            ("sess", {"v": 2, "type": "claim", "epoch": sim_fail.epoch, "session": "sess", "seq": 2, "seen_tick": sim_fail.tick, "seat": "ops"}),
        ])
        ev = []
        sim_fail.narrative.note_ping()
        for _ in range(3):
            sim_fail.step()
        snap = sim_fail.snapshot()
        self.assertIsNotNone(snap["active_hail"])
        self.assertEqual(snap["active_hail"]["id"], "hail_ping_inspect")
        err = sim_fail.narrative.apply_hail_reply(sim_fail.tick, s, "sess", "ops", "ACTIVE", "bluff", sim_fail, ev)
        self.assertIsNone(err)
        self.assertTrue(sim_fail.narrative.flags.get("bluff_caught"))
        self.assertEqual(sim_fail.narrative.reputation["pallas_syndicate"], -15)

        # Success branch with MERCHANT transponder
        sim_ok = Simulation("encounter_01", epoch="s31b")
        sim_ok.manifest = copy.deepcopy(manifest)
        sim_ok.narrative = NarrativeDirector(sim_ok.manifest)
        sim_ok.primary_ship.iff_mode = "MERCHANT"
        sim_ok.narrative.note_ping()
        for _ in range(3):
            sim_ok.step()
        ev2 = []
        sim_ok.narrative.apply_hail_reply(sim_ok.tick, sim_ok.primary_ship, "sess", "ops", "hail_ping_inspect", "1", sim_ok, ev2)
        self.assertTrue(sim_ok.narrative.flags.get("passed_inspection"))
        self.assertEqual(sim_ok.narrative.reputation["pallas_syndicate"], 10)
        self.assertFalse(sim_ok._find_contact("corsair_01")["hostile"])

        # 2. Verify timed hail auto-resolves on timeout_choice and black box unlocks on proximity
        sim_to = Simulation("encounter_01", epoch="s31c")
        sim_to.manifest = copy.deepcopy(manifest)
        sim_to.narrative = NarrativeDirector(sim_to.manifest)
        sim_to.narrative.note_ping()
        for _ in range(130):
            sim_to.step()
        snap_to = sim_to.snapshot()
        self.assertIsNone(snap_to["active_hail"])
        self.assertTrue(snap_to["narrative_flags"].get("defied_patrol"))

        # Bring ship within proximity_m of safe_nav -> unlocks black box bb_derelict
        c_berth = sim_to._find_contact("safe_nav")
        c_berth["position_m"] = list(sim_to.primary_ship.motion.position)
        sim_to.step()
        snap_bb = sim_to.snapshot()
        self.assertEqual(len(snap_bb["black_boxes"]), 1)
        self.assertEqual(snap_bb["black_boxes"][0]["id"], "bb_derelict")

    def test_campaign_ledger_carryover_and_save_load(self) -> None:
        ledger = CampaignLedger()
        sim1 = Simulation("encounter_01", epoch="c1")
        sim1.narrative.reputation["tycho_union"] = 18
        sim1.narrative.reputation["ceres_combine"] = 12
        sim1.narrative.flags["pact_tycho_union"] = True
        sim1.primary_ship.systems.main_fuel_kg = 55.0
        sim1.primary_ship.systems.railgun_ammo = 9
        sim1.primary_ship.sector.credits = 1250
        sim1.primary_ship.subsystems.nodes["drive_b"].health = 0.50
        ledger.apply_simulation_result(sim1, "m01")
        self.assertEqual(ledger.determine_ending(), "FREE_BELT_ACCORD")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "campaign_save.json"
            ledger.save(p)
            reloaded = CampaignLedger.load(p)
            sim2 = Simulation("encounter_01", epoch="c2")
            reloaded.apply_to_simulation(sim2)
            self.assertEqual(sim2.narrative.reputation["tycho_union"], 18)
            self.assertEqual(sim2.primary_ship.sector.credits, 1250)
            self.assertAlmostEqual(sim2.primary_ship.systems.main_fuel_kg, 55.0, places=2)
            self.assertEqual(sim2.primary_ship.systems.railgun_ammo, 9)
            self.assertAlmostEqual(sim2.primary_ship.subsystems.nodes["drive_b"].health, 0.65, places=2)

    def test_live_wire_v3_hail_reply_and_replay_parity(self) -> None:
        import json as _json
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "s31_v3.jsonl"
            sim = Simulation("encounter_01", epoch="s31v3", solo_mode=False)
            def _cmd(seq, kind, **fields):
                msg = {"v": VERSION_V3, "type": kind, "epoch": sim.epoch, "session": "op1", "seq": seq, "seen_tick": sim.tick}
                msg.update(fields)
                return ("op1", msg)
            with open(trace, "w", encoding="utf-8") as tf, FlightServer(sim, 0, trace=tf, wire_version=VERSION_V3) as srv:
                srv._step_once(0.0, 0.0, (), [_cmd(1, "claim", seat="ops")], [], set(), False)
                srv._step_once(0.02, 0.0, (), [_cmd(2, "hail_reply", hail_id="ACTIVE", choice="1")], [], set(), False)
                srv._step_once(0.04, 0.0, (), [_cmd(3, "shipos", line="reply 1")], [], set(), False)
            rows = [_json.loads(l) for l in trace.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual(rows[0]["acks"][0]["status"], "accepted")
            self.assertEqual(rows[1]["acks"][0]["reason"], "no_active_hail")
            self.assertEqual(rows[2]["acks"][0]["reason"], "no_active_hail")
            self.assertEqual(replay(trace), sim.tick)


if __name__ == "__main__":
    unittest.main()
