"""Playable Persistent Ceres World: Dawn Ceres, two moving orbital depots, finite services & persistence (PU-07)."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Callable

from ..fleet import DT, ShipActor
from ..motion import add, norm, scale
from .auth import AuthService
from .autonomy import AutonomyController
from .clock import NS_PER_SECOND, default_utc_iso
from .engineering import ShipEngineeringState
from .ephemeris import (
    CERES_GM_M3_S2,
    CERES_HIGH_DEPOT_RADIUS_M,
    CERES_LOW_DEPOT_RADIUS_M,
    CelestialCatalogue,
    build_sol_ceres_catalogue,
)
from .propulsion import get_propulsion_profile
from .recovery import OutageRecoveryManager
from .runtime import UniverseRuntime
from .scheduler import HybridPropagationScheduler, HybridShipNode
from .storage import UniverseStore

DEFAULT_UNIVERSE_ID = "ceres_persistent_01"
AUTONOMY_CONFIG_KEY = "_pu_autonomy_state"
SERVICES_CONFIG_KEY = "_pu_station_services"
CATALOGUE_PARAMS_KEY = "_pu_catalogue_params"


class StationServiceLedger:
    """Finite station fuel & repair service inventory obeying mass conservation (A19, A27)."""

    def __init__(
        self,
        scheduler: HybridPropagationScheduler,
        initial_stocks: dict[str, dict[str, float]] | None = None,
        on_service_applied: Callable[[str], None] | None = None,
    ) -> None:
        self.scheduler = scheduler
        self.on_service_applied = on_service_applied
        self.stocks: dict[str, dict[str, float]] = {
            "ceres_low_depot": {"main_fuel_kg": 12_000.0, "rcs_fuel_kg": 2_500.0, "repair_units": 50.0, "o2_kg": 1_000.0},
            "ceres_high_depot": {"main_fuel_kg": 8_000.0, "rcs_fuel_kg": 1_800.0, "repair_units": 40.0, "o2_kg": 800.0},
        }
        if initial_stocks:
            for sid, vals in initial_stocks.items():
                self.stocks[str(sid)] = {k: float(v) for k, v in vals.items()}

    def _finish_service(self, ship_id: str, res: dict[str, Any]) -> dict[str, Any]:
        if res.get("ok") and self.on_service_applied is not None:
            self.on_service_applied(str(ship_id))
        return res

    @staticmethod
    def _parse_positive_amount(raw: Any, default_val: float) -> float | None:
        val = default_val if raw is None else raw
        if isinstance(val, bool):
            return None
        try:
            f = float(val)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(f) or f <= 0.0:
            return None
        return f

    def export_state(self) -> dict[str, dict[str, float]]:
        return {sid: dict(vals) for sid, vals in sorted(self.stocks.items())}

    def station_services(self, station_id: str) -> dict[str, Any]:
        sid = str(station_id)
        if sid not in self.stocks:
            return {"ok": False, "reason": "unknown_station"}
        return {"ok": True, "station_id": sid, "stock": dict(self.stocks[sid])}

    def request_service(
        self,
        *,
        ship_id: str,
        principal_id: str,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return {"ok": False, "reason": "must_be_docked"}
        sid = node.docked_station_id
        stock = self.stocks.get(sid)
        if stock is None:
            return {"ok": False, "reason": "station_services_unavailable"}

        service = str(request.get("service", "refuel_main")).lower()
        if service == "refuel_main":
            req_kg = self._parse_positive_amount(request.get("amount_kg"), 150.0)
            if req_kg is None:
                return {"ok": False, "reason": "invalid_amount"}
            room_kg = max(0.0, node.engineering.main_fuel_cap_kg - node.engineering.main_fuel_kg)
            avail_kg = max(0.0, stock.get("main_fuel_kg", 0.0))
            if avail_kg <= 1e-6:
                return {"ok": False, "reason": "station_out_of_fuel", "station_id": sid}
            transfer = min(req_kg, room_kg, avail_kg)
            stock["main_fuel_kg"] = round(avail_kg - transfer, 6)
            node.engineering.main_fuel_kg = round(node.engineering.main_fuel_kg + transfer, 6)
            return self._finish_service(ship_id, {
                "ok": True,
                "service": "refuel_main",
                "station_id": sid,
                "ship_id": ship_id,
                "principal_id": principal_id,
                "transferred_kg": round(transfer, 4),
                "ship_main_fuel_kg": round(node.engineering.main_fuel_kg, 4),
                "station_main_fuel_kg": round(stock["main_fuel_kg"], 4),
            })
        if service == "refuel_rcs":
            req_kg = self._parse_positive_amount(request.get("amount_kg"), 40.0)
            if req_kg is None:
                return {"ok": False, "reason": "invalid_amount"}
            room_kg = max(0.0, node.engineering.rcs_fuel_cap_kg - node.engineering.rcs_fuel_kg)
            avail_kg = max(0.0, stock.get("rcs_fuel_kg", 0.0))
            if avail_kg <= 1e-6:
                return {"ok": False, "reason": "station_out_of_rcs", "station_id": sid}
            transfer = min(req_kg, room_kg, avail_kg)
            stock["rcs_fuel_kg"] = round(avail_kg - transfer, 6)
            node.engineering.rcs_fuel_kg = round(node.engineering.rcs_fuel_kg + transfer, 6)
            return self._finish_service(ship_id, {
                "ok": True,
                "service": "refuel_rcs",
                "station_id": sid,
                "ship_id": ship_id,
                "transferred_kg": round(transfer, 4),
                "ship_rcs_fuel_kg": round(node.engineering.rcs_fuel_kg, 4),
                "station_rcs_fuel_kg": round(stock["rcs_fuel_kg"], 4),
            })
        if service == "resupply_o2":
            req_kg = self._parse_positive_amount(request.get("amount_kg"), 20.0)
            if req_kg is None:
                return {"ok": False, "reason": "invalid_amount"}
            room_kg = max(0.0, node.engineering.o2_cap_kg - node.engineering.o2_kg)
            avail_kg = max(0.0, stock.get("o2_kg", 0.0))
            if avail_kg <= 1e-6:
                return {"ok": False, "reason": "station_out_of_o2", "station_id": sid}
            transfer = min(req_kg, room_kg, avail_kg)
            stock["o2_kg"] = round(avail_kg - transfer, 6)
            node.engineering.o2_kg = round(node.engineering.o2_kg + transfer, 6)
            return self._finish_service(ship_id, {
                "ok": True,
                "service": "resupply_o2",
                "station_id": sid,
                "ship_id": ship_id,
                "transferred_kg": round(transfer, 4),
                "ship_o2_kg": round(node.engineering.o2_kg, 4),
                "station_o2_kg": round(stock["o2_kg"], 4),
            })
        if service == "repair_hull":
            missing = max(0.0, 1.0 - node.engineering.hull_integrity)
            avail = max(0.0, stock.get("repair_units", 0.0))
            needed_units = missing * 20.0
            used = min(avail, needed_units)
            if used <= 0.0 and missing > 0.0:
                return {"ok": False, "reason": "station_out_of_repair_parts", "station_id": sid}
            stock["repair_units"] = round(avail - used, 4)
            node.engineering.hull_integrity = min(1.0, node.engineering.hull_integrity + used / 20.0)
            if used > 0.0:
                node.engineering.wear = max(0.0, node.engineering.wear - 0.1)
            return self._finish_service(ship_id, {
                "ok": True,
                "service": "repair_hull",
                "station_id": sid,
                "ship_id": ship_id,
                "repair_units_used": round(used, 4),
                "hull_integrity": round(node.engineering.hull_integrity, 4),
                "station_repair_units": round(stock["repair_units"], 4),
            })
        return {"ok": False, "reason": f"unsupported_service:{service}"}


class CeresPersistentWorld:
    """Integrated playable Persistent Ceres world binding store, runtime, auth, hybrid sim, autonomy & services."""

    def __init__(
        self,
        store: UniverseStore,
        runtime: UniverseRuntime,
        catalogue: CelestialCatalogue,
        auth: AuthService,
        scheduler: HybridPropagationScheduler,
        autonomy: AutonomyController,
        services: StationServiceLedger,
    ) -> None:
        self.store = store
        self.runtime = runtime
        self.catalogue = catalogue
        self.auth = auth
        self.scheduler = scheduler
        self.autonomy = autonomy
        self.services = services
        self.recovery = OutageRecoveryManager(
            store, runtime.universe_id, expected_catalogue_hash=catalogue.catalogue_hash
        )
        self._bind_callbacks()

    def _bind_callbacks(self) -> None:
        if not self.store.read_only:
            self.store._before_save_hook = self._sync_config_into
        self.auth.runtime = self.runtime
        self.auth.on_plan_revoke = self._on_plan_revoke
        self.runtime.on_urgent_cut = self._on_urgent_cut
        self.autonomy.on_state_mutated = self._on_autonomy_mutated
        self.services.on_service_applied = self._on_service_applied

    def _sync_config_into(self, rt: UniverseRuntime) -> None:
        self.sync_ship_actors_from_nodes()
        rt.config[AUTONOMY_CONFIG_KEY] = self.autonomy.export_state()
        rt.config[SERVICES_CONFIG_KEY] = self.services.export_state()

    def _on_plan_revoke(self, ship_id: str, account_id: str) -> None:
        self.autonomy.hold_plans_for_principal(ship_id, account_id, reason="grant_revoked")

    def _on_urgent_cut(self, ship_id: str, principal_id: str, reason: str) -> None:
        self.autonomy.hard_cut(ship_id, principal_id, reason=reason)

    def _on_autonomy_mutated(self, ship_id: str | None = None, *, persist: bool = True) -> None:
        if ship_id:
            rec = self.runtime.registry.get(ship_id)
            if rec is not None:
                rec.revision += 1
        self.runtime.revision += 1
        if persist and not self.store.read_only:
            self.persist(clean_shutdown=False, create_checkpoint=False)

    def _on_service_applied(self, ship_id: str) -> None:
        self.sync_ship_actors_from_nodes()
        rec = self.runtime.registry.get(ship_id)
        if rec is not None:
            rec.revision += 1
        self.runtime.revision += 1
        if not self.store.read_only:
            self.persist(clean_shutdown=False, create_checkpoint=False)

    def rebind_runtime(self, new_rt: UniverseRuntime) -> None:
        """Atomically rebind world subsystems after admin outage recovery commit."""
        self.runtime = new_rt
        saved_auto = new_rt.config.get(AUTONOMY_CONFIG_KEY)
        if isinstance(saved_auto, dict):
            self.autonomy.restore_state(saved_auto)
        saved_srv = new_rt.config.get(SERVICES_CONFIG_KEY)
        if isinstance(saved_srv, dict):
            for sid, vals in saved_srv.items():
                self.services.stocks[str(sid)] = {k: float(v) for k, v in vals.items()}
        self._bind_callbacks()
        self.sync_ship_actors_from_nodes()

    def sync_ship_actors_from_nodes(self) -> None:
        """Mirror hybrid orbital state into UniverseRuntime ShipActors so snapshots stay authoritative."""
        for sid, node in self.scheduler.nodes.items():
            rec = self.runtime.registry.get(sid)
            if rec is None:
                continue
            rec.frame_id = node.frame_id
            rec.epoch_ns = int(node.epoch_ns)
            rec.fidelity = node.fidelity
            if node.fidelity == "DESTROYED" or node.engineering.destroyed:
                rec.lifecycle = "DESTROYED"
                rec.destroyed_ns = int(node.epoch_ns)
                rec.destroy_reason = node.engineering.destroy_reason or rec.destroy_reason
            if rec.actor is not None:
                rec.actor.motion.position = tuple(node.position_m)
                rec.actor.motion.velocity = tuple(node.velocity_mps)
                rec.actor.motion.q = tuple(node.q_wxyz)
                rec.actor.systems.main_fuel_cap_kg = max(
                    float(rec.actor.systems.main_fuel_cap_kg),
                    float(node.engineering.main_fuel_cap_kg),
                )
                rec.actor.systems.rcs_fuel_cap_kg = max(
                    float(rec.actor.systems.rcs_fuel_cap_kg),
                    float(node.engineering.rcs_fuel_cap_kg),
                )
                rec.actor.systems.main_fuel_kg = float(node.engineering.main_fuel_kg)
                rec.actor.systems.rcs_fuel_kg = float(node.engineering.rcs_fuel_kg)
                rec.actor.systems.drive_temp_k = float(node.engineering.temp_k)
                rec.actor.systems.unlimited_rcs = False
                if hasattr(rec.actor, "docking"):
                    rec.actor.docking.state = "HARD_LATCH" if node.fidelity == "DOCKED" else "FREE"

    def persist(self, *, clean_shutdown: bool = False, create_checkpoint: bool = True) -> dict[str, Any]:
        self._sync_config_into(self.runtime)
        return self.store.save_runtime(
            self.runtime,
            create_checkpoint=create_checkpoint,
            clean_shutdown=clean_shutdown,
        )

    def _has_live_60hz_work(self, target_ns: int) -> bool:
        if self.runtime._disconnected_sessions or self.runtime._manual_watchdogs:
            return True
        for rec in self.runtime.registry.active_ships():
            if isinstance(rec.actor, ShipActor) and rec.actor.pilot.armed:
                return True
        for sev in self.runtime.scheduled_events:
            if sev.get("status") == "PENDING" and int(sev.get("due_ns", 0)) <= target_ns:
                return True
        return False

    def _step_60hz_boundary_overlay(self) -> list[dict[str, Any]]:
        """Step UniverseRuntime watchdogs, disconnects, scheduled events & manual thrusters for one 60 Hz boundary."""
        from ..motion import product, rotate, ZERO
        from .runtime import MANUAL_WATCHDOG_ACTIVE_TICKS, MANUAL_WATCHDOG_WALL_NS

        next_tick = self.runtime.clock.tick_index + 1
        self.runtime.clock.advance_to_tick(next_tick)
        now_ns = int(self.runtime.clock.sim_time_ns)
        now_m = int(self.runtime.monotonic_ns_fn())
        emitted: list[dict[str, Any]] = []

        if self.runtime._disconnected_sessions:
            disc = set(self.runtime._disconnected_sessions)
            self.runtime._disconnected_sessions.clear()
            for rec in self.runtime.registry.active_ships():
                actor: ShipActor = rec.actor
                changed = False
                for sname, owner in list(actor.pilot.seats.items()):
                    if owner in disc:
                        actor.pilot.seats[sname] = None
                        changed = True
                        if sname == "helm":
                            actor.pilot.latch(next_tick, "disconnected")
                            actor.assist.abort("disconnected")
                            self.runtime._manual_watchdogs.pop(rec.entity_id, None)
                            self.autonomy.hard_cut(rec.entity_id, str(owner), reason="disconnected")
                if changed:
                    rec.revision += 1
                    self.runtime.revision += 1
                    emitted.append(self.runtime._record_event(
                        kind="session_disconnected", priority=0, entity_id=rec.entity_id, payload={"sessions": sorted(disc)}
                    ))

        for rec in self.runtime.registry.active_ships():
            wd = self.runtime._manual_watchdogs.get(rec.entity_id)
            actor = rec.actor
            if wd is not None and isinstance(actor, ShipActor) and actor.pilot.armed:
                wall_elapsed = now_m - int(wd["last_mono_ns"])
                tick_elapsed = next_tick - int(wd["last_tick"])
                if wall_elapsed >= MANUAL_WATCHDOG_WALL_NS or tick_elapsed >= MANUAL_WATCHDOG_ACTIVE_TICKS:
                    why = "manual_wall_timeout" if wall_elapsed >= MANUAL_WATCHDOG_WALL_NS else "manual_tick_timeout"
                    actor.pilot.latch(next_tick, why)
                    self.runtime._manual_watchdogs.pop(rec.entity_id, None)
                    rec.revision += 1
                    self.runtime.revision += 1
                    emitted.append(self.runtime._record_event(
                        kind="manual_watchdog_expired",
                        priority=0,
                        entity_id=rec.entity_id,
                        payload={"reason": why, "wall_elapsed_ns": wall_elapsed, "tick_elapsed": tick_elapsed},
                    ))

        due = [
            ev for ev in self.runtime.scheduled_events
            if ev["status"] == "PENDING" and int(ev["due_ns"]) <= now_ns
        ]
        due.sort(key=lambda e: (int(e["due_ns"]), int(e["priority"]), str(e["entity_id"] or ""), str(e["event_id"])))
        for sev in due:
            if sev["event_id"] in self.runtime.consumed_event_ids:
                sev["status"] = "APPLIED"
                continue
            sev["status"] = "APPLIED"
            emitted.append(self.runtime._apply_scheduled_event(sev))
            if sev.get("kind") == "thermal_spike" and sev.get("entity_id"):
                node = self.scheduler.nodes.get(str(sev["entity_id"]))
                if node is not None:
                    node.engineering.temp_k += float((sev.get("payload") or {}).get("delta_k", 120.0))

        # Apply active manual pilot thrust/RCS or advance autonomy for each ship across this 1/60s boundary
        for sid in sorted(self.scheduler.nodes.keys()):
            node = self.scheduler.nodes[sid]
            rec = self.runtime.registry.get(sid)
            actor = rec.actor if (rec is not None and isinstance(rec.actor, ShipActor)) else None
            if actor is not None and actor.pilot.armed:
                # Integrate body angular rates onto attitude quaternion cleanly over DT
                wx, wy, wz = actor.pilot.rate
                if abs(actor.pilot.throttle) > 1e-6 or any(abs(c) > 1e-6 for c in actor.pilot.translation) or any(abs(c) > 1e-6 for c in actor.pilot.rate):
                    self.autonomy.hard_cut(sid, actor.pilot.owner or "helm", reason="manual_control")
                body_rate = (wx * 0.5, wy * 0.5, wz * 0.5)
                actor.motion.omega_body = body_rate
                rot_speed = math.hypot(*body_rate)
                if rot_speed > 0.0:
                    half_angle = rot_speed * DT * 0.5
                    dq = (math.cos(half_angle), *scale(body_rate, math.sin(half_angle) / rot_speed))
                    q_next = product(actor.motion.q, dq)
                    actor.motion.q = scale(q_next, 1.0 / max(1e-12, math.hypot(*q_next)))
                node.q_wxyz = tuple(actor.motion.q)
                if actor.pilot.throttle > 1e-6 and node.fidelity != "DESTROYED":
                    if node.fidelity == "DOCKED":
                        self.scheduler.undock_ship(sid, node.epoch_ns, push_off_mps=0.1)
                    f_max = node.profile.max_available_thrust_n(
                        available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
                        mass_kg=node.engineering.total_mass_kg,
                        thermal_derate=node.engineering.thermal_derate(),
                    )
                    req_f = max(0.0, min(1.0, float(actor.pilot.throttle))) * f_max
                    thrust_dir = rotate(actor.motion.q, (1.0, 0.0, 0.0))
                    node.thrust_controller = lambda _t, _r, _v, _eng, _f=req_f, _d=thrust_dir: (_f, _d)
                    res_s = self.scheduler._advance_single_node(node, now_ns)
                    node.thrust_controller = None
                    node.fidelity = "ACTIVE" if res_s.get("mode") != "DESTROYED" else "DESTROYED"
                    emitted.extend(res_s.get("events", []))
                else:
                    res_a = self.autonomy.advance_ship_to(sid, now_ns)
                    emitted.extend(res_a.get("events", []))
                actor.delivered = float(actor.pilot.throttle if actor.pilot.armed and not node.engineering.thermal_tripped else 0.0)
            else:
                res_a = self.autonomy.advance_ship_to(sid, now_ns)
                emitted.extend(res_a.get("events", []))
            if rec is not None:
                rec.revision += 1

        self.sync_ship_actors_from_nodes()
        self.runtime.revision += 1
        return emitted

    def advance_to(self, target_ns: int, *, max_60hz_steps: int = 30) -> dict[str, Any]:
        """Advance shared logical universe clock & all ships to `target_ns` (unifying 60 Hz manual + hybrid sim)."""
        if self.runtime.lifecycle not in ("READY", "RUNNING"):
            return {"ok": False, "reason": f"universe_not_running:{self.runtime.lifecycle}"}
        if self.runtime.lifecycle == "READY":
            self.runtime.lifecycle = "RUNNING"
        target_ns = int(target_ns)
        if target_ns <= int(self.runtime.clock.sim_time_ns):
            return {"ok": True, "sim_time_ns": int(self.runtime.clock.sim_time_ns), "events": []}

        all_events: list[dict[str, Any]] = []
        if self._has_live_60hz_work(target_ns):
            steps = 0
            while self.runtime.clock.next_tick_boundary_ns() <= target_ns and steps < max_60hz_steps:
                all_events.extend(self._step_60hz_boundary_overlay())
                steps += 1
            now_ns = int(self.runtime.clock.sim_time_ns)
            return {"ok": True, "sim_time_ns": now_ns, "steps": steps, "events": all_events}

        target_tick = (target_ns * 60) // NS_PER_SECOND
        self.runtime.clock.advance_to_tick(max(self.runtime.clock.tick_index, target_tick))
        now_ns = int(self.runtime.clock.sim_time_ns)

        # Check multi-ship swept encounters if multiple un-docked active ships exist
        free_ships = [n for n in self.scheduler.nodes.values() if n.fidelity not in ("DESTROYED", "DOCKED")]
        has_active_plan = any(self.autonomy.active_plan_for_ship(sid) is not None for sid in self.scheduler.nodes)
        if len(free_ships) >= 2 and not has_active_plan:
            res_all = self.scheduler.advance_all(now_ns)
            all_events.extend(res_all.get("events", []))
        else:
            for sid in sorted(self.scheduler.nodes.keys()):
                res = self.autonomy.advance_ship_to(sid, now_ns)
                all_events.extend(res.get("events", []))

        self.sync_ship_actors_from_nodes()
        for sid in self.scheduler.nodes:
            rec = self.runtime.registry.get(sid)
            if rec is not None:
                rec.revision += 1
        self.runtime.revision += 1
        return {"ok": True, "sim_time_ns": now_ns, "events": all_events}

    def advance_by_seconds(self, dt_s: float) -> dict[str, Any]:
        """Advance shared logical universe clock & all orbital/autonomous ships in lockstep."""
        target_ns = int(self.runtime.clock.sim_time_ns) + int(round(float(dt_s) * NS_PER_SECOND))
        return self.advance_to(target_ns, max_60hz_steps=max(60, int(round(float(dt_s) * 60.0)) + 2))

    def close(self, *, clean_shutdown: bool = True) -> None:
        try:
            self.persist(clean_shutdown=clean_shutdown, create_checkpoint=True)
        finally:
            self.store.close()


def create_ceres_universe(
    db_path: str | Path,
    *,
    universe_id: str = DEFAULT_UNIVERSE_ID,
    seed: int = 2026,
    high_depot_phase_deg: float = 38.9426,
) -> tuple[CeresPersistentWorld, dict[str, Any]]:
    """Bootstrap a persisted Dawn Ceres universe with two moving depots, starter ship & crew tokens."""
    cat = build_sol_ceres_catalogue(high_depot_phase_deg=high_depot_phase_deg)
    rt = UniverseRuntime.create(
        universe_id,
        name="Ceres Orbital Persistent Sector",
        seed=seed,
        catalogue_hash=cat.catalogue_hash,
        config={CATALOGUE_PARAMS_KEY: {"high_depot_phase_deg": float(high_depot_phase_deg)}},
    )
    store = UniverseStore(db_path)
    store.save_runtime(rt, create_checkpoint=True, clean_shutdown=True)

    auth = AuthService(store, rt)
    admin = auth.create_account("acc_admin", "Sector Host Admin", role="ADMIN")
    inv_cap = auth.create_invitation("acc_admin", target_role="MEMBER")
    cap = auth.redeem_invitation(inv_cap["invite_code"], account_id="acc_captain", display_name="Captain (Helm/Nav)")
    inv_crew = auth.create_invitation("acc_admin", target_role="MEMBER")
    crew = auth.redeem_invitation(inv_crew["invite_code"], account_id="acc_crew", display_name="Flight Engineer / Crew")

    # Spawn starter courier hesper_01 docked at moving Ceres Low Depot (700 km)
    port0 = cat.port_state_bci("ceres_low_depot", "berth_alpha", 0)
    rt.spawn_ship(
        "hesper_01",
        "lab_courier",
        owner_account_id="acc_captain",
        position_m=list(port0.position_m),
        velocity_mps=list(port0.velocity_mps),
        frame_id="PORT:ceres_low_depot:berth_alpha",
        drive_profile="ceres_courier_ntr",
    )
    auth.grant_ship_role("acc_captain", "hesper_01", "acc_crew", "HELM")
    auth.grant_ship_role("acc_captain", "hesper_01", "acc_crew", "ENGINEERING")

    sched = HybridPropagationScheduler(cat)
    node = HybridShipNode(
        ship_id="hesper_01",
        primary_body_id="ceres",
        epoch_ns=0,
        position_m=port0.position_m,
        velocity_mps=port0.velocity_mps,
        fidelity="DOCKED",
        docked_station_id="ceres_low_depot",
        docked_berth_id="berth_alpha",
        profile=get_propulsion_profile("ceres_courier_ntr"),
        engineering=ShipEngineeringState(
            dry_mass_kg=3_800.0,
            main_fuel_kg=620.0,
            main_fuel_cap_kg=1_200.0,
            rcs_fuel_kg=120.0,
            rcs_fuel_cap_kg=150.0,
            reactor_power_w=500_000.0,
            radiator_area_m2=40.0,
        ),
    )
    sched.add_node(node)
    autonomy = AutonomyController(cat, sched, store=store, universe_id=universe_id)
    services = StationServiceLedger(sched)

    world = CeresPersistentWorld(store, rt, cat, auth, sched, autonomy, services)
    world.persist(clean_shutdown=True, create_checkpoint=True)
    tokens = {
        "universe_id": universe_id,
        "db_path": str(db_path),
        "catalogue_hash": cat.catalogue_hash,
        "ship_id": "hesper_01",
        "accounts": {
            "admin": {"account_id": admin["account_id"], "token": admin["token"]},
            "captain": {"account_id": cap["account_id"], "token": cap["token"]},
            "crew": {"account_id": crew["account_id"], "token": crew["token"]},
        },
    }
    return world, tokens


def open_ceres_universe(
    db_path: str | Path,
    *,
    universe_id: str = DEFAULT_UNIVERSE_ID,
    require_recovery_if_unclean: bool = True,
    read_only: bool = False,
) -> CeresPersistentWorld:
    """Reopen an existing persisted Dawn Ceres universe DB cleanly."""
    store = UniverseStore(db_path, read_only=read_only)
    try:
        meta = store.get_universe_metadata(universe_id)
        cfg = json.loads(str(meta.get("config_json") or "{}"))
        cat_params = cfg.get(CATALOGUE_PARAMS_KEY) or {}
        cat = build_sol_ceres_catalogue(
            high_depot_phase_deg=float(cat_params.get("high_depot_phase_deg", 38.9426))
        )
        rt = store.load_runtime(
            universe_id,
            expected_catalogue_hash=cat.catalogue_hash,
            require_recovery_if_unclean=require_recovery_if_unclean,
        )
        auth = AuthService(store, rt)
        sched = HybridPropagationScheduler(cat)
        autonomy = AutonomyController(cat, sched, store=store, universe_id=universe_id)
        saved_auto = rt.config.get(AUTONOMY_CONFIG_KEY)
        if isinstance(saved_auto, dict):
            autonomy.restore_state(saved_auto)
        services = StationServiceLedger(sched, initial_stocks=rt.config.get(SERVICES_CONFIG_KEY))
        return CeresPersistentWorld(store, rt, cat, auth, sched, autonomy, services)
    except Exception:
        store.close()
        raise
