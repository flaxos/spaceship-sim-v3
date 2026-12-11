"""Sprint 32 tests: 'Iron in the Dust' campaign Acts I–III (Missions 1–8) & campaign_mission evaluator."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from flight_lab.campaign import CampaignLedger
from flight_lab.campaigns import CAMPAIGN_ID, CAMPAIGN_MISSIONS, get_mission, next_mission_id
from flight_lab.replay import replay
from flight_lab.scenarios import VALID_SCENARIOS, load_scenario
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **fields):
    msg = {
        "v": 2,
        "type": kind,
        "epoch": sim.epoch,
        "session": session,
        "seq": seq,
        "seen_tick": sim.tick,
    }
    msg.update(fields)
    return session, msg


class Sprint32CampaignActs1To3Tests(unittest.TestCase):
    def test_m1_through_m8_manifests_validate_and_step_cleanly(self) -> None:
        self.assertEqual(CAMPAIGN_ID, "iron_in_the_dust")
        self.assertEqual(len(CAMPAIGN_MISSIONS), 14)
        self.assertEqual(get_mission("campaign_m01")["mission_num"], 1)
        self.assertEqual(next_mission_id("campaign_m08"), "campaign_m09")

        for idx in range(1, 9):
            sid = f"campaign_m{idx:02d}"
            self.assertIn(sid, VALID_SCENARIOS)
            m = load_scenario(sid)
            self.assertEqual(m["objective"]["type"], "campaign_mission")
            sim = Simulation(sid, epoch=f"s32_{idx}")
            for _ in range(30):
                sim.step()
            snap = sim.snapshot()
            self.assertEqual(snap["narrative_mission_id"], sid)
            self.assertGreater(len(snap["narrative_briefing"]), 10)
            self.assertGreater(len(snap["comms_history"]), 0)

    def test_m2_emp_blackout_and_degraded_bank_b_at_boot(self) -> None:
        sim = Simulation("campaign_m02", epoch="m2")
        snap = sim.snapshot()
        self.assertFalse(snap["hud_bus_online"])
        self.assertEqual(snap["banks"]["b"]["status"], "DEGRADED")

        # Engineering ShipOS breaker reset restores HUD bus cleanly
        sim.step([_cmd(sim, "eng1", 1, "claim", seat="engineering")])
        sim.step([_cmd(sim, "eng1", 2, "shipos", line="breaker hud reset")])
        self.assertTrue(sim.snapshot()["hud_bus_online"])

    def test_m4_iff_merchant_bluff_pass_vs_hostile_fail(self) -> None:
        # Pass branch: set MERCHANT IFF before answering m04_picket_challenge
        sim_ok = Simulation("campaign_m04", epoch="m4_ok")
        sim_ok.step([_cmd(sim_ok, "ops", 1, "claim", seat="ops"), _cmd(sim_ok, "cmd", 1, "claim", seat="command")])
        for _ in range(22):
            sim_ok.step()
        self.assertEqual(sim_ok.snapshot()["active_hail"]["id"], "m04_picket_challenge")
        sim_ok.step([_cmd(sim_ok, "ops", 2, "shipos", line="iff merchant")])
        sim_ok.step([_cmd(sim_ok, "cmd", 2, "hail_reply", hail_id="m04_picket_challenge", choice="bluff_merchant")])
        snap_ok = sim_ok.snapshot()
        self.assertTrue(snap_ok["finished"])
        self.assertEqual(snap_ok["outcome"], "VICTORY")
        self.assertTrue(snap_ok["narrative_flags"].get("passed_inspection"))
        self.assertFalse(sim_ok._find_contact("syndicate_picket_01")["hostile"])

        # Fail branch: leave default IFF and attempt bluff -> caught & picket turns hostile
        sim_bad = Simulation("campaign_m04", epoch="m4_bad")
        sim_bad.step([_cmd(sim_bad, "cmd", 1, "claim", seat="command")])
        for _ in range(22):
            sim_bad.step()
        sim_bad.step([_cmd(sim_bad, "cmd", 2, "hail_reply", hail_id="m04_picket_challenge", choice="bluff_merchant")])
        self.assertFalse(sim_bad.finished)
        self.assertTrue(sim_bad.narrative.flags.get("bluff_caught"))
        self.assertTrue(sim_bad._find_contact("syndicate_picket_01")["hostile"])

    def test_m5_branching_defy_vs_comply_and_replay_parity(self) -> None:
        # Comply ends mission immediately with COMPLIED_TOLL and shifts syndicate/tycho rep
        sim_comp = Simulation("campaign_m05", epoch="m5_comply")
        sim_comp.step([_cmd(sim_comp, "ops", 1, "claim", seat="ops")])
        for _ in range(18):
            sim_comp.step()
        sim_comp.step([_cmd(sim_comp, "ops", 2, "hail_reply", hail_id="m05_inspection_trap", choice="comply")])
        self.assertTrue(sim_comp.finished)
        self.assertEqual(sim_comp.outcome, "COMPLIED_TOLL")
        self.assertEqual(sim_comp.narrative.reputation["pallas_syndicate"], 12)
        self.assertEqual(sim_comp.narrative.reputation["tycho_union"], -10)

        # Defy via live Wire v=3 FlightServer trace + deterministic replay() parity
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "m05_defy.jsonl"
            sim_srv = Simulation("campaign_m05", epoch="m5_srv", solo_mode=False)
            with open(trace, "w", encoding="utf-8") as tf, FlightServer(sim_srv, 0, trace=tf, wire_version=VERSION_V3) as srv:
                t = 0.0
                srv._step_once(t, 0.0, (), [_cmd(sim_srv, "o1", 1, "claim", seat="ops")], [], set(), False)
                for step_i in range(18):
                    t += 1.0 / 60.0
                    srv._step_once(t, 0.0, (), [], [], set(), False)
                t += 1.0 / 60.0
                srv._step_once(t, 0.0, (), [_cmd(sim_srv, "o1", 2, "hail_reply", hail_id="m05_inspection_trap", choice="defy")], [], set(), False)
                t += 1.0 / 60.0
                srv._step_once(t, 0.0, (), [], [], set(), False)

            live_snap = sim_srv.snapshot()
            self.assertFalse(live_snap["finished"])
            self.assertTrue(live_snap["narrative_flags"].get("m05_defied"))
            self.assertEqual(live_snap["reputation"]["tycho_union"], 10)
            self.assertEqual(replay(trace), sim_srv.tick)

    def test_m7_coop_umbilical_transfer_victory_and_ledger_carryover(self) -> None:
        sim = Simulation("campaign_m07", epoch="m7")
        self.assertEqual(set(sim.ships.keys()), {"rocinante", "mule_tug"})
        sim.step([
            _cmd(sim, "h_tug", 1, "select_ship", ship_id="mule_tug"),
            _cmd(sim, "e_tug", 1, "select_ship", ship_id="mule_tug"),
        ])
        sim.step([
            _cmd(sim, "h_tug", 2, "claim", seat="helm"),
            _cmd(sim, "e_tug", 2, "claim", seat="engineering"),
        ])
        acks_t, _ = sim.step([_cmd(sim, "h_tug", 3, "tether", action="attach", target_id="rocinante")])
        self.assertEqual(acks_t[0]["status"], "accepted")
        sim.step([_cmd(sim, "e_tug", 3, "service", action="transfer", params={"target_ship": "rocinante", "resource": "main_fuel", "amount": 12.0})])
        for _ in range(120):
            sim.step()
            if sim.finished:
                break
        self.assertTrue(sim.finished)
        self.assertEqual(sim.outcome, "VICTORY")

        # Carryover ledger across M1 -> M8 checkpoint & Mission 8 startup
        ledger = CampaignLedger()
        sim1 = Simulation("campaign_m01", epoch="c_m1")
        sim1.step([_cmd(sim1, "h1", 1, "claim", seat="helm")])
        for _ in range(25):
            sim1.step()
        sim1.step([_cmd(sim1, "h1", 2, "hail_reply", hail_id="m01_tycho_dispatch", choice="ack_salvage")])
        sim1.finished = True
        sim1.outcome = "VICTORY"
        ledger.apply_simulation_result(sim1, "campaign_m01")

        sim8 = Simulation("campaign_m08", epoch="c_m8")
        ledger.apply_to_simulation(sim8)
        self.assertEqual(sim8.narrative.reputation["tycho_union"], 8)
        self.assertTrue(sim8.narrative.flags.get("m01_priority_salvage"))
        ckpt = sim8.export_checkpoint(continuous=True)
        restored = Simulation.from_checkpoint(ckpt, epoch="c_m8_r")
        self.assertEqual(restored.narrative.reputation["tycho_union"], 8)
