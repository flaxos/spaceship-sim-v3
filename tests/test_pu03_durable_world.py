"""PU-03 tests: SQLite WAL store, migrations, 100 dynamic ships, backups, legacy import & staged recovery (A11-A15, A25-A26, A31)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.importer import import_legacy_checkpoint
from flight_lab.universe.recovery import OutageRecoveryManager
from flight_lab.universe.runtime import UniverseRuntime
from flight_lab.universe.storage import (
    DatabaseQuarantineError,
    SingleWriterLockError,
    StorageBudgetError,
    UniverseStore,
)


class PU03DurableWorldTests(unittest.TestCase):
    def test_100_dynamic_ships_25_destroyed_consumed_events_and_idempotent_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "universe.db"
            rt = UniverseRuntime.create("u-100", seed=77, catalogue_hash="cat-v1")
            rt.admins.add("admin")
            for i in range(100):
                rt.spawn_ship(
                    f"dyn_ship_{i:03d}",
                    "lab_courier" if i % 2 == 0 else "heavy_tug",
                    owner_account_id=f"acc_{i % 5}",
                    position_m=[float(i * 150.0), float((i % 7) * 50.0), 0.0],
                    velocity_mps=[5.0 + (i % 10), -2.0, 0.0],
                )
            # Schedule a one-shot thermal spike at t = 0.5 s on dyn_ship_000 (Probe 2 closure!)
            rt.schedule_event("ev_once_spike", due_ns=500_000_000, priority=10, entity_id="dyn_ship_000", kind="thermal_spike", payload={"delta_k": 150.0})
            rt.start()
            rt.advance_until(NS_PER_SECOND)  # 60 ticks: spike applied once!
            temp_after_spike = rt.snapshot_for("acc_0", "dyn_ship_000")["drive_temp_k"]
            self.assertGreater(temp_after_spike, 420.0)

            # Permanently destroy 25 ships with wrecks
            for i in range(75, 100):
                rt.destroy_entity(f"dyn_ship_{i:03d}", reason="hull_loss", spawn_wreck=(i % 2 == 0))

            orig_hash = rt.canonical_state_hash()
            orig_seeds = {r.entity_id: r.rng_seed for r in rt.registry.all_records()}

            with UniverseStore(db) as store:
                save_info = store.save_runtime(rt, create_checkpoint=True, clean_shutdown=True)
                self.assertEqual(save_info["state_hash"], orig_hash)

                # Idempotent durable command ledger: same command_id replays outcome, changed payload -> 409!
                cmd1 = {"type": "claim", "ship_id": "dyn_ship_000", "seat": "helm"}
                out1 = store.execute_durable_command(rt, principal_id="acc_0", command_id="cmd-a1", command=cmd1, session="s1")
                self.assertEqual(out1["status"], "accepted")
                self.assertFalse(out1["replayed"])

                out1_retry = store.execute_durable_command(rt, principal_id="acc_0", command_id="cmd-a1", command=cmd1, session="s1")
                self.assertTrue(out1_retry["replayed"])
                self.assertEqual(out1_retry["event_seq"], out1["event_seq"])

                out1_conflict = store.execute_durable_command(
                    rt, principal_id="acc_0", command_id="cmd-a1",
                    command={"type": "claim", "ship_id": "dyn_ship_000", "seat": "engineering"},
                    session="s1",
                )
                self.assertEqual(out1_conflict["status"], "conflict")
                self.assertEqual(out1_conflict["http_status"], 409)

                # Persist final clean state
                store.save_runtime(rt, create_checkpoint=True, clean_shutdown=True)

            # Reopen fresh store & verify exact reconstruction + no duplicate scheduled event + fresh epoch
            with UniverseStore(db) as store2:
                rt2 = store2.load_runtime("u-100", expected_catalogue_hash="cat-v1")
                self.assertNotEqual(rt2.epoch, rt.epoch)
                self.assertEqual(len(rt2.registry.active_ships()), 75)
                restored_seeds = {r.entity_id: r.rng_seed for r in rt2.registry.all_records()}
                self.assertEqual(restored_seeds, orig_seeds)
                # Tombstone still forbids ID reuse
                with self.assertRaises(ValueError):
                    rt2.spawn_ship("dyn_ship_075", "lab_courier", owner_account_id="acc_0")
                # Ephemeral seats were cleared across restart
                self.assertIsNone(rt2.snapshot_for("acc_0", "dyn_ship_000")["seat_owners"]["helm"])
                # Advancing further MUST NOT re-apply ev_once_spike!
                rt2.start()
                temp_pre = rt2.snapshot_for("acc_0", "dyn_ship_000")["drive_temp_k"]
                rt2.advance_until(2 * NS_PER_SECOND)
                temp_post = rt2.snapshot_for("acc_0", "dyn_ship_000")["drive_temp_k"]
                self.assertLessEqual(temp_post, temp_pre + 1.0)

    def test_single_writer_lock_disk_budget_quarantine_and_online_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "locked.db"
            bak = Path(tmp) / "backup" / "locked_bak.db"
            rt = UniverseRuntime.create("u-lock", seed=11, catalogue_hash="cat-hash-ok")
            rt.spawn_ship("alpha", "lab_courier", owner_account_id="acc1")

            # Disk headroom fail-closed check (ask for 10 PiB free -> guaranteed StorageBudgetError)
            with self.assertRaises(StorageBudgetError):
                UniverseStore(db, min_free_bytes=10 * 1024 ** 5)

            with UniverseStore(db) as s1:
                s1.save_runtime(rt, create_checkpoint=True, clean_shutdown=True)
                # Second writer MUST fail immediately with SingleWriterLockError!
                with self.assertRaises(SingleWriterLockError):
                    UniverseStore(db)

                # Online backup & isolated read-only verification
                binfo = s1.backup_to(bak)
                self.assertGreater(binfo["size_bytes"], 0)
                vinfo = UniverseStore.verify_backup(bak, "u-lock", expected_catalogue_hash="cat-hash-ok")
                self.assertTrue(vinfo["ok"])
                self.assertEqual(vinfo["state_hash"], rt.canonical_state_hash())

                # Mismatched catalogue hash triggers DatabaseQuarantineError
                with self.assertRaises(DatabaseQuarantineError):
                    UniverseStore.verify_backup(bak, "u-lock", expected_catalogue_hash="wrong-cat")

            # Tamper with ship_state payload in backup copy -> fails SHA-256 quarantine!
            conn = sqlite3.connect(str(bak))
            conn.execute("UPDATE ship_state SET payload_json = '{\"tampered\":true}' WHERE ship_id = 'alpha'")
            conn.commit()
            conn.close()
            with self.assertRaises(DatabaseQuarantineError):
                UniverseStore.verify_backup(bak, "u-lock", expected_catalogue_hash="cat-hash-ok")

            # Tamper with schema_migrations checksum -> fails open quarantine!
            bak2 = Path(tmp) / "tampered_mig.db"
            bak2.write_bytes(db.read_bytes())
            conn2 = sqlite3.connect(str(bak2))
            conn2.execute("UPDATE schema_migrations SET checksum = 'deadbeef' WHERE version = 1")
            conn2.commit()
            conn2.close()
            with self.assertRaises(DatabaseQuarantineError):
                UniverseStore(bak2)

            # Raw corrupted bytes -> fails integrity quarantine!
            corrupt = Path(tmp) / "corrupt.db"
            corrupt.write_bytes(b"NOT A VALID SQLITE DATABASE AT ALL" * 128)
            with self.assertRaises(DatabaseQuarantineError):
                UniverseStore(corrupt)

    def test_a25_legacy_checkpoint_readonly_import_dryrun_idempotence_and_combat_reject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "imp.db"
            rt = UniverseRuntime.create("u-imp", seed=9, catalogue_hash="cat-ceres")

            # Clean legacy v2 checkpoint
            clean_file = Path(tmp) / "legacy_clean.json"
            clean_payload = {
                "ships": {
                    "vanguard": {
                        "systems": {"hull_id": "lab_courier", "loadout_id": "standard", "main_fuel_kg": 180.0, "rcs_fuel_kg": 42.0},
                        "pilot": {"seats": {"helm": "old_sess_1"}, "armed": True},
                        "assist": {"mode": "GOTO_TARGET"},
                        "salvos": [],
                    }
                },
                "outbound_salvos": [],
            }
            clean_file.write_text(json.dumps(clean_payload, indent=2), encoding="utf-8")
            sha_before = hashlib.sha256(clean_file.read_bytes()).hexdigest()

            # Combat checkpoint with live salvos -> must be rejected!
            combat_file = Path(tmp) / "legacy_combat.json"
            combat_file.write_text(json.dumps({
                "ships": {"vanguard": {"systems": {"hull_id": "corvette_escort"}, "salvos": [{"id": "m1"}]}},
                "outbound_salvos": [],
            }), encoding="utf-8")

            with UniverseStore(db) as store:
                store.save_runtime(rt, create_checkpoint=True, clean_shutdown=True)

                rej = import_legacy_checkpoint(store, rt, combat_file, owner_account_id="acc1")
                self.assertFalse(rej["ok"])
                self.assertEqual(rej["reason"], "ambiguous_active_combat")

                # Dry-run produces plan with zero world mutations
                dry = import_legacy_checkpoint(store, rt, clean_file, owner_account_id="acc1", dry_run=True)
                self.assertTrue(dry["ok"])
                self.assertTrue(dry["dry_run"])
                self.assertEqual(len(rt.registry.active_ships()), 0)

                # Real import spawns ship in BCI:ceres, discards old session authority, holds assist
                imp = import_legacy_checkpoint(store, rt, clean_file, owner_account_id="acc1", dry_run=False)
                self.assertTrue(imp["ok"])
                self.assertFalse(imp["already_imported"])
                new_sid = imp["imported_ships"][0]["imported_ship_id"]
                sn = rt.snapshot_for("acc1", new_sid)
                self.assertIsNotNone(sn)
                self.assertEqual(sn["frame"]["id"], "BCI:ceres")
                self.assertFalse(sn["armed"])
                self.assertEqual(sn["assist_mode"], "MANUAL")
                self.assertFalse(sn["unlimited_rcs"])
                self.assertAlmostEqual(sn["main_fuel_kg"], 180.0, places=3)

                # Repeat import is idempotent via source SHA-256!
                imp2 = import_legacy_checkpoint(store, rt, clean_file, owner_account_id="acc1")
                self.assertTrue(imp2["ok"])
                self.assertTrue(imp2["already_imported"])
                self.assertEqual(len(rt.registry.active_ships()), 1)

            # Original file untouched byte-for-byte
            self.assertEqual(hashlib.sha256(clean_file.read_bytes()).hexdigest(), sha_before)

    def test_a13_a15_staged_admin_outage_recovery_freeze_advance_cancel_and_backward_clock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "outage.db"
            now_utc = ["2026-12-16T01:00:00Z"]
            rt = UniverseRuntime.create("u-out", seed=42, catalogue_hash="cat-ceres", utc_now_fn=lambda: now_utc[0])
            rt.spawn_ship("courier_1", "lab_courier", owner_account_id="acc1", position_m=[0.0, 0.0, 0.0], velocity_mps=[40.0, 0.0, 0.0])
            rt.start()
            rt.advance_until(NS_PER_SECOND)  # 1s simulated -> x = 40 m
            # Simulate abrupt unclean crash (clean_shutdown=False)
            with UniverseStore(db) as store:
                store.save_runtime(rt, create_checkpoint=True, clean_shutdown=False)

            # Server restarts 10s later -> MUST be RECOVERY_REQUIRED, NOT ready!
            now_utc[0] = "2026-12-16T01:00:10Z"
            with UniverseStore(db) as store:
                loaded = store.load_runtime("u-out", expected_catalogue_hash="cat-ceres")
                self.assertEqual(loaded.lifecycle, "RECOVERY_REQUIRED")

                # Backward clock test: UTC moved backwards -> ADVANCE without explicit duration MUST be rejected!
                mgr_back = OutageRecoveryManager(store, "u-out", expected_catalogue_hash="cat-ceres", utc_now_fn=lambda: "2026-12-16T00:55:00Z")
                bad_prev = mgr_back.preview(mode="ADVANCE", admin_principal_id="admin")
                self.assertFalse(bad_prev["ok"])
                self.assertEqual(bad_prev["reason"], "backward_clock_requires_explicit_duration")

                # Normal outage recovery manager (10s elapsed)
                mgr = OutageRecoveryManager(store, "u-out", expected_catalogue_hash="cat-ceres", utc_now_fn=lambda: now_utc[0])
                p_adv = mgr.preview(mode="ADVANCE", duration_ns=5 * NS_PER_SECOND, admin_principal_id="admin")
                self.assertTrue(p_adv["ok"])
                self.assertEqual(p_adv["steps_executed"], 300)
                self.assertEqual(p_adv["end_sim_time_ns"], 6 * NS_PER_SECOND)

                # Live DB MUST STILL be untouched at 1s after preview!
                self.assertEqual(store.get_universe_metadata("u-out")["sim_time_ns"], NS_PER_SECOND)

                # Cancel keeps server in RECOVERY_REQUIRED
                c_res = mgr.cancel(p_adv["preview_hash"])
                self.assertEqual(c_res["lifecycle"], "RECOVERY_REQUIRED")
                # Committing cancelled preview fails
                self.assertFalse(mgr.commit(p_adv["preview_hash"])["ok"])

                # Preview FREEZE -> verify 0 steps, then preview ADVANCE 5s & commit!
                p_frz = mgr.preview(mode="FREEZE", admin_principal_id="admin")
                self.assertTrue(p_frz["ok"])
                self.assertEqual(p_frz["steps_executed"], 0)
                self.assertEqual(p_frz["end_sim_time_ns"], NS_PER_SECOND)

                p_adv2 = mgr.preview(mode="ADVANCE", duration_ns=5 * NS_PER_SECOND, admin_principal_id="admin")
                self.assertEqual(p_adv2["preview_hash"], p_adv["preview_hash"])  # Deterministic identical preview!

                # Mismatched preview hash rejected
                self.assertFalse(mgr.commit("bad-hash")["ok"])

                # Commit publishes new generation atomically with fresh epoch & READY!
                com = mgr.commit(p_adv2["preview_hash"], admin_principal_id="admin")
                self.assertTrue(com["ok"])
                self.assertEqual(com["generation"], 2)
                self.assertEqual(com["lifecycle"], "READY")
                rec_rt = com["runtime"]
                self.assertEqual(rec_rt.clock.sim_time_ns, 6 * NS_PER_SECOND)
                self.assertAlmostEqual(rec_rt.snapshot_for("acc1", "courier_1")["position_m"][0], 240.0, places=2)
                self.assertEqual(store.get_universe_metadata("u-out")["generation"], 2)


if __name__ == "__main__":
    unittest.main()
