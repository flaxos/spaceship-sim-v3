"""H-02 Verification: Save latency <80ms, bit-exact state_hash/checkpoint parity & cache correctness (ADR-153)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe import (  # noqa: E402
    DEFAULT_SOL_NPC_COUNT,
    create_ceres_universe,
    create_sol_universe,
    open_ceres_universe,
)


class TestH02SaveAndEconomyPerf(unittest.TestCase):
    def test_01_sol_checkpoint_save_under_80ms_and_bit_exact_hash_parity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="h02_save_") as td:
            db = Path(td) / "h02_sol.db"
            world, _ = create_sol_universe(db, npc_count=DEFAULT_SOL_NPC_COUNT, player_ships=3)
            try:
                world.runtime.start()
                world.persist(clean_shutdown=False, create_checkpoint=True)
                # Take median of 3 steady-state checkpoint saves to avoid periodic WAL truncate jitter
                samples: list[float] = []
                last_res: dict = {}
                for _ in range(3):
                    t0 = time.perf_counter()
                    last_res = world.persist(clean_shutdown=False, create_checkpoint=True)
                    samples.append((time.perf_counter() - t0) * 1000.0)
                med_ms = sorted(samples)[1]
                budget_ms = 120.0 if os.environ.get("GITHUB_ACTIONS") == "true" else 80.0
                self.assertLess(
                    med_ms, budget_ms, f"Median 105-NPC checkpoint save {med_ms:.1f} ms >= {budget_ms:.1f} ms (samples={samples})"
                )

                expected_hash = world.runtime.canonical_state_hash()
                self.assertEqual(last_res["state_hash"], expected_hash)

                row = world.store.conn.execute(
                    "SELECT payload FROM checkpoints WHERE checkpoint_id=?",
                    (last_res["checkpoint_id"],),
                ).fetchone()
                parsed = json.loads(zlib.decompress(row[0]).decode("utf-8"))
                ref_bundle = world.runtime.export_snapshot_bundle(copy_data=True)
                ref_bundle["generation"] = last_res["generation"]
                self.assertEqual(parsed, ref_bundle)

                # Verify wipe clears incremental ship_state cache cleanly
                world.store.reset_universe_data(world.runtime.universe_id, preserve_memberships=True)
                self.assertEqual(len(world.store._persisted_ship_state_cache), 0)
            finally:
                world.close(clean_shutdown=True)

    def test_02_deferred_persist_flushes_at_end_of_advance_to(self) -> None:
        with tempfile.TemporaryDirectory(prefix="h02_defer_") as td:
            db = Path(td) / "h02_defer.db"
            world, _ = create_ceres_universe(db, npc_count=2)
            try:
                world.runtime.start()
                # Trigger comms mutation inside advance_to -> must flush cleanly before returning
                orig_calls = 0
                orig_persist = world.persist

                def _counting_persist(*args, **kwargs):
                    nonlocal orig_calls
                    orig_calls += 1
                    return orig_persist(*args, **kwargs)

                world.persist = _counting_persist  # type: ignore[method-assign]
                world.advance_by_seconds(3600.0)
                self.assertEqual(world._defer_persist_depth, 0)
                self.assertFalse(world._deferred_persist_dirty)
                # At most 1 deferred flush inside advance_to
                self.assertLessEqual(orig_calls, 1, f"Expected <=1 persist inside advance_to, got {orig_calls}")
                world.persist = orig_persist  # type: ignore[method-assign]
            finally:
                world.close(clean_shutdown=True)

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.close(clean_shutdown=True)

    def test_03_ephemeris_primary_pos_cache_matches_sol_positions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="h02_eph_") as td:
            db = Path(td) / "h02_eph.db"
            world, _ = create_sol_universe(db, npc_count=2)
            try:
                cat = world.catalogue
                t_ns = int(world.runtime.clock.sim_time_ns) + 12345 * 1_000_000_000
                p1 = cat.body_positions_for_primary("ceres", t_ns)
                p2 = cat.body_positions_for_primary("ceres", t_ns)
                self.assertIs(p1, p2)
                full = cat.body_positions_sol(t_ns)
                for bid, pos in p1.items():
                    self.assertEqual(pos, full[bid])
            finally:
                world.close(clean_shutdown=True)

    def test_04_transient_weapons_hot_exits_60hz_immediately(self) -> None:
        with tempfile.TemporaryDirectory(prefix="h02_wh_") as td:
            db = Path(td) / "h02_wh.db"
            world, _ = create_ceres_universe(db, npc_count=4)
            try:
                world.runtime.start()
                now_ns = int(world.runtime.clock.sim_time_ns)
                world.combat.weapons_hot_until_ns["npc_temp_01"] = now_ns + 5 * 1_000_000_000
                t0 = time.perf_counter()
                world.advance_by_seconds(3600.0)
                el_s = time.perf_counter() - t0
                self.assertLess(el_s, 5.0, f"Transient 5s weapons_hot stalled 1h advance: {el_s:.2f} s")
                self.assertGreaterEqual(int(world.runtime.clock.sim_time_ns), now_ns + 3600 * 1_000_000_000)
            finally:
                world.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
