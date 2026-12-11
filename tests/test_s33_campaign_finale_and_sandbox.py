"""Sprint 33 tests: 'Iron in the Dust' finale (M9–M14) & Living Belt Sandbox v2."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from flight_lab.campaign import CampaignLedger
from flight_lab.campaigns import CAMPAIGN_MISSIONS, get_mission, next_mission_id
from flight_lab.replay import replay
from flight_lab.sandbox import CONTRACT_ARCHETYPES
from flight_lab.scenarios import VALID_SCENARIOS, load_scenario
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3, send_frame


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


class Sprint33CampaignFinaleAndSandboxTests(unittest.TestCase):
    def test_m9_through_m14_and_sandbox_v2_validate_and_step(self) -> None:
        self.assertIsNone(next_mission_id("campaign_m14"))
        self.assertEqual(get_mission("campaign_m14")["act"], 5)
        self.assertEqual(len(CAMPAIGN_MISSIONS), 14)

        for sid in [f"campaign_m{i:02d}" for i in range(9, 15)] + ["sector_sandbox_v2"]:
            self.assertIn(sid, VALID_SCENARIOS)
            load_scenario(sid)
            sim = Simulation(sid, epoch=f"s33_{sid}")
            for _ in range(30):
                sim.step()
            snap = sim.snapshot()
            self.assertEqual(snap["narrative_mission_id"], sid)
            self.assertGreater(len(snap["comms_history"]), 0)

    def test_m9_comms_delay_and_replay_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "m09.jsonl"
            sim = Simulation("campaign_m09", epoch="m09_srv", solo_mode=False)
            self.assertTrue(sim.comms_delay)
            self.assertAlmostEqual(sim.comms_scale_mps, 12000.0, places=2)
            with open(trace, "w", encoding="utf-8") as tf, FlightServer(sim, 0, trace=tf, wire_version=VERSION_V3) as srv:
                t = 0.0
                srv._step_once(t, 0.0, (), [_cmd(sim, "cmd1", 1, "claim", seat="command")], [], set(), False)
                for _ in range(22):
                    t += 1.0 / 60.0
                    srv._step_once(t, 0.0, (), [], [], set(), False)
                t += 1.0 / 60.0
                srv._step_once(t, 0.0, (), [_cmd(sim, "cmd1", 2, "hail_reply", hail_id="m09_coalition_intercept", choice="belter_channel")], [], set(), False)
                t += 1.0 / 60.0
                srv._step_once(t, 0.0, (), [], [], set(), False)

            self.assertTrue(sim.narrative.flags.get("m09_tycho_cipher"))
            self.assertEqual(sim.narrative.reputation["tycho_union"], 12)
            self.assertEqual(replay(trace), sim.tick)

    def test_m12_reserve_fuel_and_m13_three_ship_squadron(self) -> None:
        sim12 = Simulation("campaign_m12", epoch="m12")
        s12 = sim12.snapshot()
        self.assertAlmostEqual(s12["main_fuel_kg"], 48.4, places=2)
        self.assertEqual(s12["banks"]["b"]["status"], "DEGRADED")

        sim13 = Simulation("campaign_m13", epoch="m13")
        self.assertEqual(set(sim13.ships.keys()), {"rocinante", "mule_tug", "morrigan_a"})
        sim13.step([
            _cmd(sim13, "h_tug", 1, "select_ship", ship_id="mule_tug"),
            _cmd(sim13, "e_tug", 1, "select_ship", ship_id="mule_tug"),
        ])
        sim13.step([
            _cmd(sim13, "h_tug", 2, "claim", seat="helm"),
            _cmd(sim13, "e_tug", 2, "claim", seat="engineering"),
        ])
        # Reduce rocinante fuel slightly so tender pump transfers cleanly to complete M13
        sim13.ships["rocinante"].systems.main_fuel_kg = 140.0
        acks_t, _ = sim13.step([_cmd(sim13, "h_tug", 3, "tether", action="attach", target_id="rocinante")])
        self.assertEqual(acks_t[0]["status"], "accepted")
        sim13.step([_cmd(sim13, "e_tug", 3, "service", action="transfer", params={"target_ship": "rocinante", "resource": "main_fuel", "amount": 10.0})])
        for _ in range(120):
            sim13.step()
            if sim13.finished:
                break
        self.assertTrue(sim13.finished)
        self.assertEqual(sim13.outcome, "VICTORY")

    def test_m14_all_four_campaign_endings(self) -> None:
        cases = (
            ("free_belt", "FREE_BELT_ACCORD"),
            ("coalition_mandate", "COALITION_ENFORCEMENT"),
            ("syndicate_truce", "SYNDICATE_SHADOW"),
        )
        for choice_id, expected_ending in cases:
            sim = Simulation("campaign_m14", epoch=f"m14_{choice_id}")
            self.assertEqual(set(sim.ships.keys()), {"rocinante", "morrigan_a", "bastion_ally"})
            sim.step([_cmd(sim, "cmd", 1, "claim", seat="command")])
            for _ in range(25):
                sim.step()
            sim.step([_cmd(sim, "cmd", 2, "hail_reply", hail_id="m14_perihelion_charter", choice=choice_id)])
            # Neutralize Iron Crown & escort -> victory -> apply to fresh CampaignLedger
            for hid in ("iron_crown", "iron_wing_01"):
                c = sim._find_contact(hid)
                for n in c["subsystems"].nodes.values():
                    n.health = 0.0
                    n.status = "DESTROYED"
            sim.step()
            self.assertTrue(sim.finished)
            self.assertEqual(sim.outcome, "VICTORY")

            ledger = CampaignLedger()
            ledger.apply_simulation_result(sim, "campaign_m14")
            self.assertEqual(ledger.determine_ending(), expected_ending)

        # Fourth ending: Pyrrhic Survival when all ships survived with no dominant pact/faction standing
        sim_p = Simulation("campaign_m14", epoch="m14_pyrrhic")
        sim_p.finished = True
        sim_p.outcome = "VICTORY"
        ledger_p = CampaignLedger()
        ledger_p.apply_simulation_result(sim_p, "campaign_m14")
        self.assertEqual(ledger_p.determine_ending(), "PYRRHIC_SURVIVAL")

    def test_living_belt_sandbox_v2_seed_determinism_replenish_and_checkpoint(self) -> None:
        sim_a = Simulation("sector_sandbox_v2", seed=330, epoch="sb_a")
        sim_b = Simulation("sector_sandbox_v2", seed=330, epoch="sb_b")
        sim_diff = Simulation("sector_sandbox_v2", seed=999, epoch="sb_c")

        ca = sim_a.snapshot()["contracts"]
        cb = sim_b.snapshot()["contracts"]
        cc = sim_diff.snapshot()["contracts"]
        self.assertEqual(ca, cb)
        self.assertNotEqual(ca, cc)
        self.assertEqual(set(c["kind"] for c in ca.values()), set(CONTRACT_ARCHETYPES))
        self.assertLessEqual(len(send_frame(sim_a.snapshot())), 15000)
        for _ in range(30):
            sim_b.step()
        self.assertLessEqual(len(send_frame(sim_b.snapshot())), 15000)

        # Accept and complete a bounty_duel contract -> awards scaled credits, increments escalation & replenishes board
        bounty = next(c for c in ca.values() if c["kind"] == "bounty_duel")
        expected_pay = int(bounty["reward_credits"])
        sim_a.step([_cmd(sim_a, "h1", 1, "claim", seat="helm")])
        acks, _ = sim_a.step([_cmd(sim_a, "h1", 2, "contract", contract_id=bounty["id"])])
        self.assertEqual(acks[0]["status"], "accepted")

        hc = sim_a._find_contact(bounty["hostile_id"])
        for n in hc["subsystems"].nodes.values():
            n.health = 0.0
            n.status = "DESTROYED"
        sim_a.step()

        snap_after = sim_a.snapshot()
        self.assertEqual(snap_after["credits"], expected_pay)
        self.assertEqual(snap_after["sandbox_escalation"], 1)
        self.assertEqual(snap_after["sandbox_completed"], 1)
        self.assertGreaterEqual(len(snap_after["contracts"]), 6)
        avail_after = [c for c in snap_after["contracts"].values() if c["status"] == "AVAILABLE"]
        self.assertGreaterEqual(len(avail_after), 5)

        # Continuous checkpoint save & restore preserves sandbox progression cleanly
        ckpt = sim_a.export_checkpoint(continuous=True)
        restored = Simulation.from_checkpoint(ckpt, epoch="sb_r")
        r_snap = restored.snapshot()
        self.assertEqual(r_snap["credits"], expected_pay)
        self.assertEqual(r_snap["sandbox_escalation"], 1)
        self.assertEqual(r_snap["sandbox_completed"], 1)
        self.assertEqual(set(r_snap["contracts"].keys()), set(snap_after["contracts"].keys()))
