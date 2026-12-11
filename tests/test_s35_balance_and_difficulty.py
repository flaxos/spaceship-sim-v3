"""Sprint 35 tests: combat/stealth/economy balance presets, 6-hull IR profiles & difficulty replay parity."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from flight_lab.balance import VALID_DIFFICULTIES, get_difficulty
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from tools.balance_benchmark import run_benchmark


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


class Sprint35BalanceAndDifficultyTests(unittest.TestCase):
    def test_difficulty_presets_and_spacer_canonical_unity(self) -> None:
        self.assertEqual(VALID_DIFFICULTIES, ("rookie", "spacer", "belter_hardcore"))
        for d in VALID_DIFFICULTIES:
            k, cfg = get_difficulty(d)
            self.assertEqual(k, d)
            if d == "spacer":
                for mkey in (
                    "incoming_damage_scale",
                    "outgoing_damage_scale",
                    "hostile_cooldown_scale",
                    "sensor_range_scale",
                    "payout_scale",
                    "g_stress_scale",
                ):
                    self.assertEqual(cfg[mkey], 1.0)
        with self.assertRaises(ValueError):
            get_difficulty("impossible_tier")

    def test_incoming_damage_g_stress_and_payout_scale_monotonically(self) -> None:
        # 1. Incoming salvo lethality: rookie < spacer < belter_hardcore
        sim_r = Simulation("encounter_01", difficulty="rookie", epoch="dr")
        sim_s = Simulation("encounter_01", difficulty="spacer", epoch="ds")
        sim_h = Simulation("encounter_01", difficulty="belter_hardcore", epoch="dh")

        for sim in (sim_r, sim_s, sim_h):
            sim.primary_ship.salvos.append({
                "id": "salvo_test",
                "position_m": list(sim.primary_ship.motion.position),
                "velocity_mps": [0.0, 0.0, 0.0],
                "damage": 0.45,
                "target_subsystem": "reactor",
                "active": True,
            })
            sim.step()
        h_r = sim_r.primary_ship.subsystems.node("reactor").health
        h_s = sim_s.primary_ship.subsystems.node("reactor").health
        h_h = sim_h.primary_ship.subsystems.node("reactor").health
        self.assertGreater(h_r, h_s)
        self.assertGreater(h_s, h_h)

        # 2. High-G crew stress scales with g_stress_scale
        sim_r.primary_ship.systems.step_after_forces(1.0, 1.0, 0.0, accel_g=6.0, g_stress_scale=sim_r.balance["g_stress_scale"])
        sim_h.primary_ship.systems.step_after_forces(1.0, 1.0, 0.0, accel_g=6.0, g_stress_scale=sim_h.balance["g_stress_scale"])
        self.assertGreater(sim_h.primary_ship.systems.crew_stress, sim_r.primary_ship.systems.crew_stress)

        # 3. Living Belt Sandbox contract payouts scale by payout_scale
        sb_r = Simulation("sector_sandbox_v2", seed=330, difficulty="rookie", epoch="sbr")
        sb_s = Simulation("sector_sandbox_v2", seed=330, difficulty="spacer", epoch="sbs")
        sb_h = Simulation("sector_sandbox_v2", seed=330, difficulty="belter_hardcore", epoch="sbh")
        sum_r = sum(c["reward_credits"] for c in sb_r.snapshot()["contracts"].values())
        sum_s = sum(c["reward_credits"] for c in sb_s.snapshot()["contracts"].values())
        sum_h = sum(c["reward_credits"] for c in sb_h.snapshot()["contracts"].values())
        self.assertGreater(sum_h, sum_r)
        self.assertGreater(sum_r, sum_s)

    def test_balance_benchmark_kestrel_stealth_and_replay_parity(self) -> None:
        report = run_benchmark()
        hulls = report["hulls"]
        self.assertEqual(set(hulls.keys()), {
            "kestrel_recon", "lab_courier", "heavy_tug",
            "corvette_escort", "morrigan_patrol", "bastion_gunship",
        })
        # Kestrel dark passive IR footprint stays tighter than heavy Bastion open radiators; ping spikes both
        self.assertLess(hulls["kestrel_recon"]["dark_detect_m"], hulls["bastion_gunship"]["open_detect_m"])
        self.assertGreater(hulls["kestrel_recon"]["ping_detect_m"], 9000.0)

        # Checkpoint + Wire v=3 FlightServer -> replay() preserves difficulty identically
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "diff_v3.jsonl"
            sim = Simulation("encounter_01", difficulty="belter_hardcore", epoch="dv3", solo_mode=False)
            self.assertEqual(sim.snapshot()["difficulty"], "belter_hardcore")
            ckpt = sim.export_checkpoint(continuous=True)
            restored = Simulation.from_checkpoint(ckpt, epoch="dv3_r")
            self.assertEqual(restored.difficulty, "belter_hardcore")
            with open(trace, "w", encoding="utf-8") as tf, FlightServer(sim, 0, trace=tf, wire_version=VERSION_V3) as srv:
                srv._step_once(0.0, 0.0, (), [_cmd(sim, "h", 1, "claim", seat="helm")], [], set(), False)
                srv._step_once(1.0 / 60.0, 0.0, (), [], [], set(), False)
            self.assertEqual(replay(trace), sim.tick)
