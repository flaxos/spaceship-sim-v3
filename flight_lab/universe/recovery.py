"""Staged Administrative Outage Recovery (RECOVERY_REQUIRED -> PREVIEW -> RECOVERING -> READY) (PU-03)."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import uuid
from typing import Any, Callable

from ..fleet import ShipActor
from .clock import NS_PER_SECOND, boundary_ns_for_tick, default_utc_iso
from .runtime import UniverseRuntime
from .storage import UniverseStore


def _parse_utc(iso: str) -> datetime:
    s = str(iso)
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s).astimezone(timezone.utc)


class OutageRecoveryManager:
    """Isolated preview & atomic commit manager for post-outage world recovery (D02, A13, A15)."""

    def __init__(
        self,
        store: UniverseStore,
        universe_id: str,
        *,
        expected_catalogue_hash: str | None = None,
        utc_now_fn: Callable[[], str] = default_utc_iso,
        monotonic_ns_fn: Callable[[], int] | None = None,
    ) -> None:
        self.store = store
        self.universe_id = str(universe_id)
        self.expected_catalogue_hash = expected_catalogue_hash
        self.utc_now_fn = utc_now_fn
        self.monotonic_ns_fn = monotonic_ns_fn
        self._staged: dict[str, tuple[UniverseRuntime, dict[str, Any]]] = {}

    def inspect_outage(self) -> dict[str, Any]:
        """Inspect committed state after process downtime without mutating live world."""
        meta = self.store.get_universe_metadata(self.universe_id)
        last_utc = meta.get("last_wall_utc")
        now_utc = self.utc_now_fn()
        wall_elapsed_s: float | None = None
        backward_clock = False
        if last_utc:
            dt = (_parse_utc(now_utc) - _parse_utc(last_utc)).total_seconds()
            wall_elapsed_s = dt
            if dt < 0.0:
                backward_clock = True
        return {
            "universe_id": self.universe_id,
            "generation": int(meta["generation"]),
            "committed_sim_time_ns": int(meta["sim_time_ns"]),
            "committed_tick_index": int(meta["tick_index"]),
            "last_wall_utc": last_utc,
            "current_wall_utc": now_utc,
            "wall_elapsed_s": wall_elapsed_s,
            "backward_clock_detected": backward_clock,
            "clean_shutdown": bool(meta["clean_shutdown"]),
            "lifecycle": "RECOVERY_REQUIRED" if not meta["clean_shutdown"] else str(meta["lifecycle"]),
            "requires_explicit_duration": backward_clock or wall_elapsed_s is None,
        }

    def preview(
        self,
        *,
        mode: str,
        admin_principal_id: str = "admin",
        duration_ns: int | None = None,
        rate_num: int = 1,
        rate_den: int = 1,
        max_steps: int = 100_000,
    ) -> dict[str, Any]:
        """Stage FREEZE or ADVANCE on an isolated clone; live DB stays untouched until commit(preview_hash)."""
        mode_u = str(mode).upper()
        if mode_u not in ("FREEZE", "ADVANCE"):
            return {"ok": False, "reason": f"invalid_recovery_mode:{mode}"}
        try:
            r_num = int(rate_num)
            r_den = int(rate_den)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "invalid_rate"}
        if r_num <= 0 or r_den <= 0:
            return {"ok": False, "reason": "invalid_rate"}

        info = self.inspect_outage()
        if str(info["lifecycle"]) not in ("RECOVERY_REQUIRED", "PREVIEW", "RECOVERING"):
            return {"ok": False, "reason": "recovery_not_required", "lifecycle": info["lifecycle"]}
        if mode_u == "FREEZE":
            adv_ns = 0
        else:
            if duration_ns is not None:
                if int(duration_ns) < 0:
                    return {"ok": False, "reason": "negative_duration_forbidden"}
                adv_ns = int(duration_ns)
            else:
                if info["backward_clock_detected"]:
                    return {
                        "ok": False,
                        "reason": "backward_clock_requires_explicit_duration",
                        "wall_elapsed_s": info["wall_elapsed_s"],
                    }
                if info["wall_elapsed_s"] is None:
                    return {"ok": False, "reason": "missing_wall_anchor_requires_explicit_duration"}
                adv_ns = int(max(0.0, info["wall_elapsed_s"]) * (r_num / r_den) * NS_PER_SECOND)

        # Load an isolated in-memory clone from the verified DB checkpoint
        clone = self.store.load_runtime(
            self.universe_id,
            expected_catalogue_hash=self.expected_catalogue_hash,
            require_recovery_if_unclean=False,
            monotonic_ns_fn=self.monotonic_ns_fn,
            utc_now_fn=self.utc_now_fn,
        )
        initial_hash = clone.canonical_state_hash()
        start_sim_ns = clone.clock.sim_time_ns
        fuel_before = {
            r.entity_id: (r.actor.systems.main_fuel_kg + r.actor.systems.rcs_fuel_kg)
            for r in clone.registry.active_ships()
            if isinstance(r.actor, ShipActor)
        }
        active_before = {r.entity_id for r in clone.registry.active_ships()}

        steps = 0
        capacity_reached = False
        events: list[dict[str, Any]] = []
        if mode_u == "ADVANCE" and adv_ns > 0:
            clone.lifecycle = "RUNNING"
            target_ns = start_sim_ns + int(clone.clock.subtick_rem_ns) + adv_ns
            trade_events: list[dict[str, Any]] = []
            saved_srv = clone.config.get("_pu_station_services")
            saved_auto = clone.config.get("_pu_autonomy_state")
            saved_log = clone.config.get("_pu_npc_logistics")
            if isinstance(saved_auto, dict) or isinstance(saved_srv, dict) or isinstance(saved_log, dict):
                from .autonomy import AutonomyController, advance_autonomy_with_scheduled_events
                from .ephemeris import resolve_catalogue_from_config
                from .npc_logistics import NpcLogisticsDirector
                from .scheduler import HybridPropagationScheduler
                from .trade import PhysicalTradeEngine

                cat = resolve_catalogue_from_config(clone.config)
                if self.expected_catalogue_hash is not None and cat.catalogue_hash != self.expected_catalogue_hash:
                    raise ValueError(
                        f"recovery_catalogue_hash_mismatch:{cat.catalogue_hash}!={self.expected_catalogue_hash}"
                    )
                sched = HybridPropagationScheduler(cat)
                auto = AutonomyController(
                    cat,
                    sched,
                    universe_id=self.universe_id,
                    is_ship_online_fn=clone.is_ship_online,
                )
                if isinstance(saved_auto, dict):
                    auto.restore_state(saved_auto)
                trade = PhysicalTradeEngine.from_saved(cat, sched, universe_id=self.universe_id, saved=saved_srv)
                logistics = NpcLogisticsDirector.from_saved(
                    cat, sched, trade, registry=clone.registry, universe_id=self.universe_id, saved=saved_log
                )
                sched.berth_reserved_by_fn = trade.berth_blocker_for_dock
                sched.on_ship_docked = trade.on_docked
                sched.on_ship_undocked = trade.on_undocked

                def _rec_destroyed(sid: str, ep_ns: int, rsn: str) -> None:
                    trade_events.extend(trade.on_ship_destroyed(sid, ep_ns, rsn))
                    trade_events.extend(logistics.on_ship_destroyed(sid, ep_ns, rsn, runtime=clone))

                sched.on_ship_destroyed = _rec_destroyed

                start_tick = clone.clock.tick_index
                target_tick = (target_ns * 60) // NS_PER_SECOND
                if max_steps is not None and (target_tick - start_tick) > int(max_steps):
                    target_tick = start_tick + int(max_steps)
                    capacity_reached = True
                commit_tick = max(start_tick, target_tick)
                commit_ns = boundary_ns_for_tick(commit_tick)
                if commit_ns > start_sim_ns or any(
                    ev.get("status") == "PENDING" and int(ev.get("due_ns", 0)) <= target_ns
                    for ev in clone.scheduled_events
                ):
                    events = advance_autonomy_with_scheduled_events(clone, auto, commit_ns)
                clone.clock.advance_to_tick(commit_tick)
                trade_events.extend(trade.advance_to(int(clone.clock.sim_time_ns), runtime=clone))
                logistics.advance_to(int(clone.clock.sim_time_ns), runtime=clone)
                steps = clone.clock.tick_index - start_tick
                clone.clock.subtick_rem_ns = (
                    (target_ns - commit_ns)
                    if (not capacity_reached and target_ns > commit_ns and target_ns < clone.clock.next_tick_boundary_ns())
                    else 0
                )
                for sid, node in sched.nodes.items():
                    rec = clone.registry.get(sid)
                    if rec is not None:
                        rec.frame_id = node.frame_id
                        rec.epoch_ns = int(node.epoch_ns)
                        rec.fidelity = node.fidelity
                        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
                            rec.lifecycle = "DESTROYED"
                            rec.destroyed_ns = int(node.epoch_ns)
                            rec.destroy_reason = node.engineering.destroy_reason or "outage_destruction"
                        if rec.actor is not None:
                            rec.actor.motion.position = tuple(node.position_m)
                            rec.actor.motion.velocity = tuple(node.velocity_mps)
                            rec.actor.motion.q = tuple(node.q_wxyz)
                            rec.actor.systems.main_fuel_kg = float(node.engineering.main_fuel_kg)
                            rec.actor.systems.rcs_fuel_kg = float(node.engineering.rcs_fuel_kg)
                            rec.actor.systems.drive_temp_k = float(node.engineering.temp_k)
                            rec.actor.systems.unlimited_rcs = False
                            if hasattr(rec.actor, "docking"):
                                rec.actor.docking.state = "HARD_LATCH" if node.fidelity == "DOCKED" else "FREE"
                clone.config["_pu_autonomy_state"] = auto.export_state()
                clone.config["_pu_station_services"] = trade.export_state()
                clone.config["_pu_npc_logistics"] = logistics.export_state()
                events.extend(trade_events)
                for sid, node in sched.nodes.items():
                    rec = clone.registry.get(sid)
                    if rec is not None and rec.actor is not None:
                        rec.actor.systems.cargo_kg = float(node.engineering.cargo_mass_kg)
                        rec.actor.systems.cargo_cap_kg = float(node.engineering.cargo_cap_kg)
            else:
                res = clone.advance_until(target_ns, max_steps=max_steps)
                steps = int(res["steps"])
                events = list(res["events"])
                if clone.clock.next_tick_boundary_ns() <= target_ns:
                    capacity_reached = True
        clone.lifecycle = "PREVIEW"

        fuel_after = {
            r.entity_id: (r.actor.systems.main_fuel_kg + r.actor.systems.rcs_fuel_kg)
            for r in clone.registry.all_records()
            if r.kind == "SHIP" and isinstance(r.actor, ShipActor)
        }
        fuel_deltas = {
            sid: round(fuel_after.get(sid, 0.0) - f0, 6)
            for sid, f0 in sorted(fuel_before.items())
        }
        destroyed_now = sorted(
            r.entity_id
            for r in clone.registry.all_records()
            if r.entity_id in active_before and r.lifecycle == "DESTROYED"
        )
        damage_events = [
            e for e in events
            if e.get("kind") in (
                "thermal_spike",
                "collision",
                "swept_collision",
                "gravity_impact",
                "surface_impact",
                "hostile_encounter_engaged",
                "entity_destroyed",
                "offline_thermal_meltdown",
                "life_support_o2_depleted",
            )
        ]
        final_hash = clone.canonical_state_hash()
        src_gen = int(info["generation"])
        tgt_gen = src_gen + 1

        report = {
            "universe_id": self.universe_id,
            "mode": mode_u,
            "admin_principal_id": str(admin_principal_id),
            "source_generation": src_gen,
            "target_generation": tgt_gen,
            "start_sim_time_ns": int(start_sim_ns),
            "end_sim_time_ns": int(clone.clock.sim_time_ns),
            "requested_duration_ns": int(adv_ns),
            "steps_executed": steps,
            "capacity_reached": capacity_reached,
            "initial_hash": initial_hash,
            "final_hash": final_hash,
            "fuel_delta_kg": fuel_deltas,
            "destroyed_entities": destroyed_now,
            "damage_event_count": len(damage_events),
            "event_count": len(events),
        }
        report["trade_events_count"] = sum(
            1 for e in events if str(e.get("kind", "")).startswith(("cargo_", "contract_", "berth_", "escrow_"))
        )
        preview_hash = hashlib.sha256(
            json.dumps(report, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        report["preview_hash"] = preview_hash

        # Record staged preview audit row (does NOT modify live universe state!)
        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            self.store.conn.execute(
                """
                INSERT OR REPLACE INTO recovery_runs(
                  universe_id, preview_hash, mode, status, admin_principal_id,
                  source_generation, target_generation, duration_ns, report_json, created_utc
                ) VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    self.universe_id, preview_hash, mode_u, "PREVIEWED", str(admin_principal_id),
                    src_gen, tgt_gen, int(adv_ns), json.dumps(report, sort_keys=True), self.utc_now_fn(),
                ),
            )
            self.store.conn.execute("COMMIT")
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise

        self._staged[preview_hash] = (clone, report)
        return {"ok": True, **report}

    def commit(self, preview_hash: str, *, admin_principal_id: str = "admin") -> dict[str, Any]:
        """Atomically publish the verified staged generation with a fresh session epoch and READY status."""
        staged = self._staged.get(str(preview_hash))
        if staged is None:
            return {"ok": False, "reason": "unknown_or_stale_preview_hash"}
        clone, report = staged
        # Verify universe generation has not shifted beneath our preview
        meta = self.store.get_universe_metadata(self.universe_id)
        if int(meta["generation"]) != int(report["source_generation"]):
            return {"ok": False, "reason": "generation_conflict"}

        clone.lifecycle = "READY"
        clone.clean_shutdown = False
        clone.epoch = uuid.uuid4().hex
        clone.registry.epoch = clone.epoch
        clone.clock.reanchor_now()
        clone._record_event(
            kind="outage_recovery_committed",
            priority=0,
            entity_id=None,
            principal_id=str(admin_principal_id),
            payload={
                "mode": report["mode"],
                "preview_hash": preview_hash,
                "target_generation": report["target_generation"],
                "steps_executed": report["steps_executed"],
            },
        )

        save_res = self.store.save_runtime(
            clone,
            create_checkpoint=True,
            generation=int(report["target_generation"]),
            clean_shutdown=False,
            recovery_choice=report,
        )
        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            self.store.conn.execute(
                "UPDATE recovery_runs SET status='COMMITTED', committed_utc=? WHERE universe_id=? AND preview_hash=?",
                (self.utc_now_fn(), self.universe_id, str(preview_hash)),
            )
            self.store.conn.execute("COMMIT")
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise

        self._staged.clear()
        return {
            "ok": True,
            "runtime": clone,
            "epoch": clone.epoch,
            "generation": int(report["target_generation"]),
            "lifecycle": clone.lifecycle,
            "preview_hash": preview_hash,
            "save": save_res,
        }

    def cancel(self, preview_hash: str | None = None) -> dict[str, Any]:
        """Cancel staged preview(s); universe remains in RECOVERY_REQUIRED (non-ready for players)."""
        targets = [str(preview_hash)] if preview_hash else list(self._staged.keys())
        for ph in targets:
            self._staged.pop(ph, None)
            self.store.conn.execute("BEGIN IMMEDIATE")
            try:
                self.store.conn.execute(
                    "UPDATE recovery_runs SET status='CANCELLED' WHERE universe_id=? AND preview_hash=? AND status='PREVIEWED'",
                    (self.universe_id, ph),
                )
                self.store.conn.execute("COMMIT")
            except Exception:
                self.store.conn.execute("ROLLBACK")
                raise
        return {"ok": True, "lifecycle": "RECOVERY_REQUIRED", "cancelled": targets}
