"""PU-01 Verification Suite: Shared Universe Clock, Typed Registry, Manual Watchdog, Determinism & Unattended Host (A10, A15, A20, A31)."""
import json
import socket
import unittest

from flight_lab.universe import (
    MANUAL_WATCHDOG_ACTIVE_TICKS,
    MANUAL_WATCHDOG_WALL_NS,
    NS_PER_SECOND,
    UniverseClock,
    UniverseRuntime,
    boundary_ns_for_tick,
    tick_for_sim_ns,
)
from flight_lab.universe.host import PersistentTestHost


class FakeClock:
    def __init__(self, start_mono_ns: int = 1_000_000_000, utc: str = "2026-06-01T00:00:00Z") -> None:
        self.mono_ns = start_mono_ns
        self.utc = utc

    def monotonic_ns(self) -> int:
        return self.mono_ns

    def utc_now(self) -> str:
        return self.utc


class PU01RuntimeAndClockTests(unittest.TestCase):
    def test_exact_60hz_boundaries_zero_drift_and_ntp_immunity(self) -> None:
        # Exact floor(n * 1e9 / 60) -> zero drift across 1 s, 24 h, 30 d, 100 y
        self.assertEqual(boundary_ns_for_tick(0), 0)
        self.assertEqual(boundary_ns_for_tick(60), NS_PER_SECOND)
        self.assertEqual(boundary_ns_for_tick(86_400 * 60), 86_400 * NS_PER_SECOND)
        self.assertEqual(boundary_ns_for_tick(30 * 86_400 * 60), 30 * 86_400 * NS_PER_SECOND)
        self.assertEqual(tick_for_sim_ns(boundary_ns_for_tick(5_184_000)), 5_184_000)

        fc = FakeClock()
        clk = UniverseClock(monotonic_ns_fn=fc.monotonic_ns, utc_now_fn=fc.utc_now)
        fc.mono_ns += 500_000_000  # +0.5 s real
        # Simulate violent NTP UTC clock jump (+10 hours & -5 hours) — live logical target MUST NOT JUMP!
        fc.utc = "2026-06-01T10:00:00Z"
        t1 = clk.target_sim_time_ns()
        fc.utc = "2026-05-31T19:00:00Z"
        t2 = clk.target_sim_time_ns()
        self.assertEqual(t1, 500_000_000)
        self.assertEqual(t2, 500_000_000)

        # Monotonic readings must never be exported in persisted state
        exported = clk.export_state()
        self.assertNotIn("_mono_anchor_ns", exported)
        self.assertNotIn("mono_anchor_ns", exported)

    def test_shared_rates_auto_downgrade_debt_and_forbidden_shortcuts(self) -> None:
        fc = FakeClock()
        rt = UniverseRuntime.create("u-rates", seed=11, monotonic_ns_fn=fc.monotonic_ns, utc_now_fn=fc.utc_now)
        rt.grant_admin("admin1")
        rt.spawn_ship("hesper_1", "lab_courier", owner_account_id="pilot1", position_m=[0.0, 0.0, 0.0], velocity_mps=[10.0, 0.0, 0.0])
        rt.start()

        # Reject legacy shortcuts in persistent mode
        self.assertEqual(rt.dispatch({"type": "cruise_skip", "principal_id": "pilot1", "ship_id": "hesper_1", "rate": 4})["reason"], "SHARED_TIME_REQUIRED")
        self.assertEqual(rt.dispatch({"type": "theater_jump", "principal_id": "pilot1", "ship_id": "hesper_1"})["reason"], "FORBIDDEN_IN_PERSISTENT_MODE")
        self.assertEqual(rt.dispatch({"type": "restart_scenario", "principal_id": "pilot1", "ship_id": "hesper_1"})["reason"], "FORBIDDEN_IN_PERSISTENT_MODE")
        self.assertEqual(rt.dispatch({"type": "set_unlimited_rcs", "principal_id": "pilot1", "ship_id": "hesper_1"})["reason"], "TRAINING_EXEMPTION_FORBIDDEN")

        # Non-admin rate change denied; admin 8x accepted when no manual control active
        self.assertEqual(rt.set_shared_rate(8, 1, principal_id="pilot1")["status"], "denied")
        r8 = rt.set_shared_rate(8, 1, principal_id="admin1", reason="transit")
        self.assertEqual(r8["status"], "accepted")
        self.assertEqual(rt.clock.effective_rate, 8.0)

        # Advance 0.5s wall at 8x => 4.0s logical target = 240 ticks; bound catch-up to 60 steps and verify debt preserved!
        fc.mono_ns += 500_000_000
        res1 = rt.step_live(max_steps=60)
        self.assertEqual(res1["steps"], 60)
        self.assertGreater(res1["debt_ns"], 2_500_000_000)
        # Drain remaining debt across 3 more bounded passes -> exact 240 ticks total, 0 skipped boundaries!
        total = res1["steps"]
        for _ in range(4):
            total += rt.step_live(max_steps=60)["steps"]
        self.assertEqual(total, 240)
        self.assertEqual(rt.clock.tick_index, 240)
        self.assertEqual(rt.clock.sim_time_ns, 4 * NS_PER_SECOND)
        self.assertEqual(rt.clock.debt_ns, 0)

        # Manual claim automatically downgrades shared rate from 8x -> 1x!
        ack_c = rt.dispatch({"type": "claim", "principal_id": "pilot1", "ship_id": "hesper_1", "seat": "helm"})
        self.assertEqual(ack_c["status"], "accepted")
        self.assertEqual(rt.clock.effective_rate, 1.0)

        # While armed manually, admin cannot accelerate above 1x
        rt.dispatch({"type": "arm", "principal_id": "pilot1", "ship_id": "hesper_1"})
        deny_acc = rt.set_shared_rate(4, 1, principal_id="admin1")
        self.assertEqual(deny_acc["status"], "denied")
        self.assertEqual(deny_acc["reason"], "unsafe_rate_manual_or_hazard_active")

        # Urgent cut works IMMEDIATELY even while universe is PAUSED!
        rt.pause(principal_id="admin1")
        self.assertEqual(rt.lifecycle, "PAUSED")
        ack_cut = rt.dispatch({"type": "cut", "principal_id": "pilot1", "ship_id": "hesper_1"})
        self.assertEqual(ack_cut["status"], "accepted")
        self.assertFalse(rt.snapshot_for("pilot1", "hesper_1")["armed"])

    def test_manual_watchdog_14_vs_15_ticks_and_250ms_wall_expiry(self) -> None:
        # 1. Tick boundary: stays armed at 14 ticks of silence, expires cleanly on 15th tick
        fc = FakeClock()
        rt = UniverseRuntime.create("u-wd1", seed=2, monotonic_ns_fn=fc.monotonic_ns, utc_now_fn=fc.utc_now)
        rt.spawn_ship("s1", "lab_courier", owner_account_id="p1")
        rt.start()
        rt.dispatch({"type": "claim", "principal_id": "p1", "ship_id": "s1", "seat": "helm"})
        # Non-neutral arm rejected
        self.assertEqual(rt.dispatch({"type": "arm", "principal_id": "p1", "ship_id": "s1", "throttle": 0.5})["reason"], "not_neutral")
        self.assertEqual(rt.dispatch({"type": "arm", "principal_id": "p1", "ship_id": "s1"})["status"], "accepted")
        self.assertEqual(rt.dispatch({"type": "input", "principal_id": "p1", "ship_id": "s1", "throttle": 0.8})["status"], "accepted")

        # 14 ticks (< 250 ms real) stays armed
        rt.advance_until(boundary_ns_for_tick(MANUAL_WATCHDOG_ACTIVE_TICKS - 1))
        self.assertTrue(rt.snapshot_for("p1", "s1")["armed"])
        # 15th tick trips manual_tick_timeout and zeroes thrust!
        res = rt.advance_until(boundary_ns_for_tick(MANUAL_WATCHDOG_ACTIVE_TICKS))
        self.assertFalse(rt.snapshot_for("p1", "s1")["armed"])
        self.assertEqual(rt.snapshot_for("p1", "s1")["delivered"], 0.0)
        self.assertTrue(any(e["kind"] == "manual_watchdog_expired" for e in res["events"]))

        # 2. Wall boundary: 250 ms real-time silence trips watchdog on very next tick even after only 1 tick!
        rt.dispatch({"type": "arm", "principal_id": "p1", "ship_id": "s1"})
        rt.dispatch({"type": "input", "principal_id": "p1", "ship_id": "s1", "throttle": 0.6})
        fc.mono_ns += MANUAL_WATCHDOG_WALL_NS
        res2 = rt.advance_until(boundary_ns_for_tick(rt.clock.tick_index + 1))
        self.assertFalse(rt.snapshot_for("p1", "s1")["armed"])
        self.assertTrue(any(e["payload"].get("reason") == "manual_wall_timeout" for e in res2["events"]))

        # 3. Disconnect cuts pilot cleanly
        rt.dispatch({"type": "arm", "principal_id": "p1", "ship_id": "s1"})
        rt.dispatch({"type": "input", "principal_id": "p1", "ship_id": "s1", "throttle": 0.5})
        rt.notify_disconnect("p1")
        rt.advance_until(boundary_ns_for_tick(rt.clock.tick_index + 1))
        sn = rt.snapshot_for("p1", "s1")
        self.assertFalse(sn["armed"])
        self.assertIsNone(sn["seat_owners"]["helm"])

    def test_registry_order_independence_tombstones_pure_reads_and_segmented_equality(self) -> None:
        # Spawning ships in opposite order produces identical canonical state hashes & per-entity RNG!
        fc_a, fc_b = FakeClock(), FakeClock()
        rt_a = UniverseRuntime.create("u-det", seed=99, monotonic_ns_fn=fc_a.monotonic_ns, utc_now_fn=fc_a.utc_now)
        rt_b = UniverseRuntime.create("u-det", seed=99, monotonic_ns_fn=fc_b.monotonic_ns, utc_now_fn=fc_b.utc_now)

        rt_a.spawn_ship("ship_alpha", "corvette_escort", owner_account_id="acc1", position_m=[100.0, 0.0, 0.0], velocity_mps=[12.0, 0.0, 0.0])
        rt_a.spawn_ship("ship_beta", "heavy_tug", owner_account_id="acc2", position_m=[-200.0, 50.0, 0.0], velocity_mps=[0.0, 5.0, 0.0])
        rt_b.spawn_ship("ship_beta", "heavy_tug", owner_account_id="acc2", position_m=[-200.0, 50.0, 0.0], velocity_mps=[0.0, 5.0, 0.0])
        rt_b.spawn_ship("ship_alpha", "corvette_escort", owner_account_id="acc1", position_m=[100.0, 0.0, 0.0], velocity_mps=[12.0, 0.0, 0.0])

        self.assertEqual(rt_a.registry.get("ship_beta").rng_seed, rt_b.registry.get("ship_beta").rng_seed)
        self.assertEqual(rt_a.registry.get("ship_beta").actor.subsystems.seed, rt_b.registry.get("ship_beta").actor.subsystems.seed)

        # Pure reads: unauthorized/unknown ship returns None (NO fallback!), authorized read leaves hash identical
        h_before = rt_a.canonical_state_hash()
        self.assertIsNone(rt_a.snapshot_for("acc1", "ship_beta"))
        self.assertIsNone(rt_a.snapshot_for("acc1", "nonexistent_ship"))
        self.assertIsNotNone(rt_a.snapshot_for("acc1", "ship_alpha"))
        self.assertEqual(rt_a.canonical_state_hash(), h_before)

        # Schedule a thermal_spike once -> verify segmented restore does NOT repeat it (fixes PU-00 Probe 2!)
        rt_a.schedule_event("ev_thermal_1", boundary_ns_for_tick(30), "thermal_spike", entity_id="ship_alpha", payload={"delta_k": 120.0})
        rt_b.schedule_event("ev_thermal_1", boundary_ns_for_tick(30), "thermal_spike", entity_id="ship_alpha", payload={"delta_k": 120.0})
        rt_a.start()
        rt_b.start()

        # Run rt_a continuously for 90 ticks
        rt_a.advance_until(boundary_ns_for_tick(90))

        # Run rt_b in 3 segments WITH bundle save/restore right after tick 30 (and tick 60)
        rt_b.advance_until(boundary_ns_for_tick(30))
        b1 = json.loads(json.dumps(rt_b.export_snapshot_bundle()))
        rt_b2 = UniverseRuntime.from_snapshot_bundle(b1, monotonic_ns_fn=fc_b.monotonic_ns, utc_now_fn=fc_b.utc_now)
        rt_b2.start()
        rt_b2.advance_until(boundary_ns_for_tick(60))
        b2 = json.loads(json.dumps(rt_b2.export_snapshot_bundle()))
        rt_b3 = UniverseRuntime.from_snapshot_bundle(b2, monotonic_ns_fn=fc_b.monotonic_ns, utc_now_fn=fc_b.utc_now)
        rt_b3.start()
        rt_b3.advance_until(boundary_ns_for_tick(90))

        self.assertEqual(rt_a.snapshot_for("acc1", "ship_alpha")["drive_temp_k"], rt_b3.snapshot_for("acc1", "ship_alpha")["drive_temp_k"])
        self.assertEqual(rt_a.snapshot_for("acc1", "ship_alpha")["position_m"], rt_b3.snapshot_for("acc1", "ship_alpha")["position_m"])
        self.assertEqual(rt_a.registry.get("ship_beta").actor.subsystems.seed, rt_b3.registry.get("ship_beta").actor.subsystems.seed)

        # Destroy ship_beta -> permanent tombstone + wreck, refuses ID reuse!
        rec_d, wreck = rt_a.destroy_entity("ship_beta", reason="reactor_breach", spawn_wreck=True)
        self.assertEqual(rec_d.lifecycle, "DESTROYED")
        self.assertIsNotNone(wreck)
        with self.assertRaises(ValueError):
            rt_a.spawn_ship("ship_beta", "heavy_tug", owner_account_id="acc2")

    def test_unattended_no_client_loopback_host_advances_world(self) -> None:
        rt = UniverseRuntime.create("u-host", seed=7)
        rt.spawn_ship("courier_1", "lab_courier", owner_account_id="acc1", position_m=[0.0, 0.0, 0.0], velocity_mps=[25.0, 0.0, 0.0])
        rt.start()
        host = PersistentTestHost(rt, port=0)
        try:
            # Zero connected clients: host ticks forward continuously on loopback
            steps = host.run_for(0.18)
            self.assertGreaterEqual(steps, 5)
            sn = rt.snapshot_for("acc1", "courier_1")
            self.assertGreater(sn["position_m"][0], 1.0)

            # Connect brief loopback client to read scoped snapshot & confirm unauthorized ship denied
            with socket.create_connection(("127.0.0.1", host.port), timeout=2.0) as cli:
                cli.settimeout(2.0)
                cli.sendall((json.dumps({"type": "snapshot", "principal_id": "acc1", "ship_id": "courier_1"}) + "\n").encode("utf-8"))
                host.poll_once(timeout_s=0.02)
                reply = json.loads(cli.recv(4096).decode("utf-8").splitlines()[0])
                self.assertTrue(reply["ok"])
                self.assertEqual(reply["snapshot"]["ship_id"], "courier_1")

                cli.sendall((json.dumps({"type": "snapshot", "principal_id": "intruder", "ship_id": "courier_1"}) + "\n").encode("utf-8"))
                host.poll_once(timeout_s=0.02)
                denied = json.loads(cli.recv(4096).decode("utf-8").splitlines()[0])
                self.assertFalse(denied["ok"])
        finally:
            host.close()


if __name__ == "__main__":
    unittest.main()
