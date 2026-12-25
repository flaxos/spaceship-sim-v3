"""PU-38 Verification: Live-Soak Hardening (NPC Staging/Repair, Clock Auto-Restore, Save Perf) & Remote ZeroTier Web-UI UX."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe import (  # noqa: E402
    DEFAULT_SOL_NPC_COUNT,
    NS_PER_SECOND,
    create_sol_universe,
    open_ceres_universe,
)
from flight_lab.universe.npc_logistics import _deterministic_staging_offset_rad  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import (  # noqa: E402
    _LiveGwThread,
    _cdp_cmd,
    _http_json,
)


class TestPu38SoakHardeningAndRemoteUx(unittest.TestCase):
    def test_01_npc_staging_persistence_zero_collision_restart_and_repair(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu38_npc_") as td:
            db = Path(td) / "pu38_sol.db"
            world, _tokens = create_sol_universe(db, npc_count=DEFAULT_SOL_NPC_COUNT, starter_drive="epstein_torch", player_ships=3)
            try:
                world.runtime.start()
                # Verify all seeded NPCs have unique staging offsets & non-zero station separation
                offsets: set[float] = set()
                for sid, rec in world.logistics.npc_ships.items():
                    n = world.scheduler.nodes[sid]
                    self.assertEqual(n.station_keeping_station_id, rec.home_station_id)
                    self.assertGreater(abs(n.station_keeping_offset_rad), 0.0)
                    offsets.add(round(n.station_keeping_offset_rad, 6))
                self.assertGreater(len(offsets), 80, "NPC staging offsets should be widely distributed")

                # Simulate legacy hull damage + thermal trip on one NPC to verify auto-repair loop elimination
                damaged_sid = sorted(world.logistics.npc_ships.keys())[0]
                dmg_node = world.scheduler.nodes[damaged_sid]
                dmg_node.engineering.hull_integrity = 0.30
                dmg_node.engineering.thermal_tripped = True
                dmg_node.engineering.temp_k = 980.0
                world.persist(clean_shutdown=False, create_checkpoint=True)
            finally:
                world.close(clean_shutdown=True)

            # Reopen cleanly and verify station_keeping fields persisted + zero restart collisions
            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                world2.runtime.start()
                n_check = world2.scheduler.nodes[damaged_sid]
                self.assertIsNotNone(n_check.station_keeping_station_id)
                self.assertAlmostEqual(
                    n_check.station_keeping_offset_rad,
                    _deterministic_staging_offset_rad(damaged_sid),
                    places=6,
                )
                # Strip station_keeping metadata in-memory on a legacy simulation check to prove heal_restored_staging works
                other_sid = sorted(world2.logistics.npc_ships.keys())[1]
                other_node = world2.scheduler.nodes[other_sid]
                other_node.station_keeping_station_id = None
                other_node.station_keeping_offset_rad = 0.0
                healed = world2.logistics.heal_restored_staging(int(world2.runtime.clock.sim_time_ns))
                self.assertGreaterEqual(healed, 1)
                self.assertEqual(other_node.station_keeping_station_id, world2.logistics.npc_ships[other_sid].current_station_id)
                self.assertGreater(abs(other_node.station_keeping_offset_rad), 0.0)

                # Step 72 sim-hours in 6h chunks: verify damaged NPC repairs, 0 collisions, 0 ships lost, >=1 completed trip
                for _ in range(12):
                    world2.advance_by_seconds(21_600.0)

                dmg_after = world2.scheduler.nodes[damaged_sid]
                self.assertGreaterEqual(dmg_after.engineering.hull_integrity, 0.85, "Damaged NPC must repair while docked")
                self.assertFalse(dmg_after.engineering.thermal_tripped)

                swept = [e for e in world2.runtime.events_log if e.get("kind") == "swept_collision"]
                self.assertEqual(len(swept), 0, f"Unexpected swept collisions: {swept[:5]}")
                summary = world2.logistics.public_summary()
                self.assertEqual(summary["ships_lost"], 0, summary)
                self.assertEqual(summary["route_revalidations_failed"], 0, summary)
                self.assertGreaterEqual(summary["contracts_completed"], 1, summary)
                rec = world2.trade.reconcile_ledger()
                self.assertTrue(rec["ok"], rec)
                self.assertEqual(rec["phantom_replenishments"], 0)
            finally:
                world2.close(clean_shutdown=True)

    def test_02_clock_docked_combat_isolation_and_safe_auto_restore(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu38_clk_") as td:
            db = Path(td) / "pu38_clk.db"
            world, _tokens = create_sol_universe(db, npc_count=4, starter_drive="epstein_torch", player_ships=1)
            try:
                world.runtime.start()
                world.runtime.set_shared_rate(4, 1, principal_id="acc_admin", reason="cli_startup_rate")
                self.assertEqual(world.runtime.clock.effective_rate, 4.0)

                # 1. NPC combat hot near a DOCKED player ship must NOT downgrade the shared clock!
                hesper = world.scheduler.nodes["hesper_01"]
                self.assertEqual(hesper.fidelity, "DOCKED")
                npc_sid = sorted(world.logistics.npc_ships.keys())[0]
                npc_node = world.scheduler.nodes[npc_sid]
                npc_node.primary_body_id = hesper.primary_body_id
                npc_node.position_m = (hesper.position_m[0] + 5_000.0, hesper.position_m[1], hesper.position_m[2])
                world._on_combat_hot(npc_sid, "railgun_fired", int(world.runtime.clock.sim_time_ns))
                self.assertEqual(world.runtime.clock.effective_rate, 4.0, "Docked player must not trigger NPC combat stepdown")

                # 2. Undock player ship (without claiming manual helm) & trigger combat within 35 km -> steps down to 1x
                und = world.scheduler.undock_ship("hesper_01", int(world.runtime.clock.sim_time_ns), push_off_mps=0.0)
                self.assertTrue(und["ok"], und)
                world.sync_ship_actors_from_nodes()
                world._on_combat_hot(npc_sid, "railgun_fired", int(world.runtime.clock.sim_time_ns))
                self.assertEqual(world.runtime.clock.effective_rate, 1.0, "Undocked player near combat must step down to 1x")
                self.assertEqual(world.runtime.clock.requested_rate, 4.0)

                # 3. Once combat is clear for 30 sim-seconds, clock auto-restores cleanly back to 4x!
                world.advance_by_seconds(10.0)
                self.assertEqual(world.runtime.clock.effective_rate, 1.0, "Must hold 1x during 30s hysteresis")
                world.advance_by_seconds(20.0)
                self.assertEqual(world.runtime.clock.effective_rate, 1.0, "Must still hold 1x at 20s elapsed since clear")
                world.advance_by_seconds(15.0)
                self.assertEqual(world.runtime.clock.effective_rate, 4.0, "Must auto-restore to requested 4x after 30s clear window")
                restored_evs = [e for e in world.runtime.events_log if e.get("kind") == "clock_auto_restored"]
                self.assertGreaterEqual(len(restored_evs), 1)

                # 4. Explicit admin 1x must NOT auto-restore to 4x
                world.runtime.set_shared_rate(1, 1, principal_id="acc_admin", reason="admin_rate")
                world.advance_by_seconds(45.0)
                self.assertEqual(world.runtime.clock.effective_rate, 1.0)
            finally:
                world.close(clean_shutdown=True)

    def test_03_optimized_save_latency_and_sqlite_parity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu38_perf_") as td:
            db = Path(td) / "pu38_perf.db"
            world, _tokens = create_sol_universe(db, npc_count=DEFAULT_SOL_NPC_COUNT, starter_drive="epstein_torch", player_ships=3)
            try:
                world.runtime.start()
                world.persist(clean_shutdown=False, create_checkpoint=True)
                # Incremental steady-state save latency (median of 3 warm saves, avoiding periodic GC/WAL jitter)
                samples_ms = []
                for _ in range(3):
                    t0 = time.perf_counter()
                    world.persist(clean_shutdown=False, create_checkpoint=True)
                    samples_ms.append((time.perf_counter() - t0) * 1000.0)
                elapsed_ms = sorted(samples_ms)[1]
                print(f"\n[PU-38] steady-state 105-NPC persist(create_checkpoint=True) median = {elapsed_ms:.1f} ms (samples={[round(x, 1) for x in samples_ms]})")
                self.assertLess(elapsed_ms, 80.0, f"save latency too slow: {elapsed_ms:.1f} ms")
                cnt_npc = world.store.conn.execute("SELECT COUNT(*) FROM npc_ships").fetchone()[0]
                self.assertEqual(cnt_npc, DEFAULT_SOL_NPC_COUNT)
                cnt_recipes = world.store.conn.execute("SELECT COUNT(*) FROM station_recipes").fetchone()[0]
                self.assertGreater(cnt_recipes, 0)
                cnt_metrics = world.store.conn.execute("SELECT COUNT(*) FROM logistics_metrics").fetchone()[0]
                self.assertGreaterEqual(cnt_metrics, 1)
                rec = world.trade.reconcile_ledger()
                self.assertTrue(rec["ok"], rec)
            finally:
                world.close(clean_shutdown=True)

    def test_04_align_target_and_web_universe_remote_ux_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu38_cdp_") as td:
            gw = _LiveGwThread(Path(td) / "pu38_cdp.db", seed=3804)
            gw.start()
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                cap_h = {"Authorization": f"Bearer {tok}"}

                # Verify smart ALIGN_TARGET server-side fallback resolves an active target (station or hostile)
                gw.world.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "s_pu38"})
                gw.world.runtime.dispatch({"type": "undock", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_pu38"})
                ack_align = gw.world.runtime.dispatch({"type": "assist", "mode": "ALIGN_TARGET", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_pu38"})
                self.assertEqual(ack_align.get("status"), "accepted", ack_align)
                gw.world.runtime.dispatch({"type": "abort_assist", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_pu38"})
                gw.world.runtime.dispatch({"type": "release", "seat": "helm", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "s_pu38"})

                # Launch crisis so fleet deck badge shows (1)
                c_cr, _ = _http_json(f"{gw.url}/api/v2/crises/trigger", method="POST", body={"kind": "SOL_RESCUE_EXPEDITION"}, headers=cap_h)
                self.assertEqual(c_cr, 200)

                prof_dir = Path(td) / "chrome_prof"
                prof_dir.mkdir(exist_ok=True)
                with socket.socket() as s_tmp:
                    s_tmp.bind(("127.0.0.1", 0))
                    dbg_port = s_tmp.getsockname()[1]
                proc = subprocess.Popen(
                    [
                        chrome,
                        "--headless=new",
                        "--no-sandbox",
                        "--disable-gpu",
                        f"--remote-debugging-port={dbg_port}",
                        f"--user-data-dir={prof_dir}",
                        "--window-size=1280,800",
                        "about:blank",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                try:
                    ws_url = ""
                    for _ in range(50):
                        try:
                            with urlopen(f"http://127.0.0.1:{dbg_port}/json/list", timeout=1.0) as resp:
                                pages = json.loads(resp.read().decode("utf-8"))
                                if pages and pages[0].get("webSocketDebuggerUrl"):
                                    ws_url = pages[0]["webSocketDebuggerUrl"]
                                    break
                        except Exception:
                            time.sleep(0.1)
                    self.assertTrue(ws_url, "Failed to obtain Chrome CDP websocket")
                    _cdp_cmd(ws_url, "Runtime.enable")
                    _cdp_cmd(ws_url, "Page.enable")
                    _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe#token={tok}&ship=hesper_01"})
                    time.sleep(1.8)

                    # Desktop checks: new controls exist, deck filter toggles cleanly, zero JS errors
                    res_desk = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "awaitPromise": True,
                        "returnByValue": True,
                        "expression": """(async () => {
                            const errs = [];
                            window.addEventListener('error', (e) => errs.push(String(e.message || e)));
                            window.addEventListener('unhandledrejection', (e) => errs.push(String(e.reason || e)));
                            const alignBtn = document.getElementById('puAssistAlignBtn');
                            const cbtSel = document.getElementById('puCombatTargetSelect');
                            const lockBtn = document.getElementById('puCombatLockBtn');
                            const deckBar = document.getElementById('puDeckFilterBar');
                            const grid = document.getElementById('puWorkspaceGrid');
                            if (!alignBtn || !cbtSel || !lockBtn || !deckBar || !grid) {
                                return { err: 'missing_pu38_controls' };
                            }
                            for (let i = 0; i < 20; i++) {
                                if ((document.getElementById('puDeckFleetBtn')?.textContent || '').includes('(1)')) break;
                                await new Promise(r => setTimeout(r, 150));
                            }
                            document.getElementById('puDeckFleetBtn').click();
                            const fleetMode = grid.dataset.puDeckFilter;
                            const crisesOpen = Boolean(document.getElementById('puCrisesDetails')?.open);
                            document.getElementById('puDeckIndustryBtn').click();
                            const indMode = grid.dataset.puDeckFilter;
                            const miningOpen = Boolean(document.getElementById('puMiningDetails')?.open);
                            document.getElementById('puDeckCombatBtn').click();
                            const cbtMode = grid.dataset.puDeckFilter;
                            const cbtVisible = window.getComputedStyle(document.getElementById('puCombatBox')).display !== 'none';
                            document.getElementById('puDeckAllBtn').click();
                            const allMode = grid.dataset.puDeckFilter;
                            return {
                                fleetBadge: document.getElementById('puDeckFleetBtn')?.textContent || '',
                                fleetMode,
                                crisesOpen,
                                indMode,
                                miningOpen,
                                cbtMode,
                                cbtVisible,
                                allMode,
                                cbtOptCount: cbtSel.options.length,
                                errs,
                            };
                        })()""",
                    })
                    val_d = res_desk.get("result", {}).get("value") or {}
                    self.assertNotIn("err", val_d, val_d)
                    self.assertEqual(val_d["errs"], [], val_d)
                    self.assertEqual(val_d["fleetMode"], "fleet")
                    self.assertTrue(val_d["crisesOpen"])
                    self.assertEqual(val_d["indMode"], "industry")
                    self.assertTrue(val_d["miningOpen"])
                    self.assertEqual(val_d["cbtMode"], "combat")
                    self.assertTrue(val_d["cbtVisible"])
                    self.assertEqual(val_d["allMode"], "all")
                    self.assertGreaterEqual(val_d["cbtOptCount"], 1)

                    # Mobile 390x844 overflow check with deck filter active
                    _cdp_cmd(ws_url, "Emulation.setDeviceMetricsOverride", {
                        "width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True,
                    })
                    time.sleep(0.3)
                    res_mob = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "returnByValue": True,
                        "expression": """(() => {
                            document.getElementById('puDeckCombatBtn').click();
                            const sw = document.documentElement.scrollWidth;
                            const cw = document.documentElement.clientWidth;
                            document.getElementById('puDeckFleetBtn').click();
                            const sw2 = document.documentElement.scrollWidth;
                            const cw2 = document.documentElement.clientWidth;
                            document.getElementById('puDeckAllBtn').click();
                            return { sw, cw, sw2, cw2 };
                        })()""",
                    })
                    val_m = res_mob.get("result", {}).get("value") or {}
                    self.assertLessEqual(val_m["sw"], val_m["cw"] + 2, f"Combat deck mobile overflow: {val_m}")
                    self.assertLessEqual(val_m["sw2"], val_m["cw2"] + 2, f"Fleet deck mobile overflow: {val_m}")
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            finally:
                gw.stop()


if __name__ == "__main__":
    unittest.main()
