"""Playable Persistent Ceres World: Dawn Ceres, two moving orbital depots, finite services & persistence (PU-07)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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


class StationServiceLedger:
    """Finite station fuel & repair service inventory obeying mass conservation (A19, A27)."""

    def __init__(self, scheduler: HybridPropagationScheduler, initial_stocks: dict[str, dict[str, float]] | None = None) -> None:
        self.scheduler = scheduler
        self.stocks: dict[str, dict[str, float]] = {
            "ceres_low_depot": {"main_fuel_kg": 12_000.0, "rcs_fuel_kg": 2_500.0, "repair_units": 50.0, "o2_kg": 1_000.0},
            "ceres_high_depot": {"main_fuel_kg": 8_000.0, "rcs_fuel_kg": 1_800.0, "repair_units": 40.0, "o2_kg": 800.0},
        }
        if initial_stocks:
            for sid, vals in initial_stocks.items():
                self.stocks[str(sid)] = {k: float(v) for k, v in vals.items()}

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
            req_kg = max(0.0, float(request.get("amount_kg", 150.0)))
            room_kg = max(0.0, node.engineering.main_fuel_cap_kg - node.engineering.main_fuel_kg)
            avail_kg = max(0.0, stock.get("main_fuel_kg", 0.0))
            if avail_kg <= 1e-6:
                return {"ok": False, "reason": "station_out_of_fuel", "station_id": sid}
            transfer = min(req_kg, room_kg, avail_kg)
            stock["main_fuel_kg"] = round(avail_kg - transfer, 6)
            node.engineering.main_fuel_kg = round(node.engineering.main_fuel_kg + transfer, 6)
            return {
                "ok": True,
                "service": "refuel_main",
                "station_id": sid,
                "ship_id": ship_id,
                "principal_id": principal_id,
                "transferred_kg": round(transfer, 4),
                "ship_main_fuel_kg": round(node.engineering.main_fuel_kg, 4),
                "station_main_fuel_kg": round(stock["main_fuel_kg"], 4),
            }
        if service == "refuel_rcs":
            req_kg = max(0.0, float(request.get("amount_kg", 40.0)))
            room_kg = max(0.0, node.engineering.rcs_fuel_cap_kg - node.engineering.rcs_fuel_kg)
            avail_kg = max(0.0, stock.get("rcs_fuel_kg", 0.0))
            if avail_kg <= 1e-6:
                return {"ok": False, "reason": "station_out_of_rcs", "station_id": sid}
            transfer = min(req_kg, room_kg, avail_kg)
            stock["rcs_fuel_kg"] = round(avail_kg - transfer, 6)
            node.engineering.rcs_fuel_kg = round(node.engineering.rcs_fuel_kg + transfer, 6)
            return {
                "ok": True,
                "service": "refuel_rcs",
                "station_id": sid,
                "ship_id": ship_id,
                "transferred_kg": round(transfer, 4),
                "ship_rcs_fuel_kg": round(node.engineering.rcs_fuel_kg, 4),
                "station_rcs_fuel_kg": round(stock["rcs_fuel_kg"], 4),
            }
        if service == "repair_hull":
            missing = max(0.0, 1.0 - node.engineering.hull_integrity)
            avail = max(0.0, stock.get("repair_units", 0.0))
            needed_units = missing * 20.0
            used = min(avail, needed_units)
            if used <= 0.0 and missing > 0.0:
                return {"ok": False, "reason": "station_out_of_repair_parts", "station_id": sid}
            stock["repair_units"] = round(avail - used, 4)
            node.engineering.hull_integrity = min(1.0, node.engineering.hull_integrity + used / 20.0)
            node.engineering.wear = max(0.0, node.engineering.wear - 0.1)
            return {
                "ok": True,
                "service": "repair_hull",
                "station_id": sid,
                "ship_id": ship_id,
                "repair_units_used": round(used, 4),
                "hull_integrity": round(node.engineering.hull_integrity, 4),
                "station_repair_units": round(stock["repair_units"], 4),
            }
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

    def sync_ship_actors_from_nodes(self) -> None:
        """Mirror hybrid orbital state into UniverseRuntime ShipActors so snapshots stay authoritative."""
        for sid, node in self.scheduler.nodes.items():
            rec = self.runtime.registry.get(sid)
            if rec is None:
                continue
            rec.frame_id = node.frame_id
            rec.epoch_ns = int(node.epoch_ns)
            rec.fidelity = node.fidelity
            if rec.actor is not None:
                rec.actor.motion.position = tuple(node.position_m)
                rec.actor.motion.velocity = tuple(node.velocity_mps)
                rec.actor.motion.q = tuple(node.q_wxyz)
                rec.actor.systems.main_fuel_kg = float(node.engineering.main_fuel_kg)
                rec.actor.systems.rcs_fuel_kg = float(node.engineering.rcs_fuel_kg)
                rec.actor.systems.drive_temp_k = float(node.engineering.temp_k)
                rec.actor.systems.unlimited_rcs = False

    def persist(self, *, clean_shutdown: bool = False, create_checkpoint: bool = True) -> dict[str, Any]:
        self.sync_ship_actors_from_nodes()
        self.runtime.config[AUTONOMY_CONFIG_KEY] = self.autonomy.export_state()
        self.runtime.config[SERVICES_CONFIG_KEY] = self.services.export_state()
        return self.store.save_runtime(
            self.runtime,
            create_checkpoint=create_checkpoint,
            clean_shutdown=clean_shutdown,
        )

    def advance_by_seconds(self, dt_s: float) -> dict[str, Any]:
        """Advance shared logical universe clock & all orbital/autonomous ships in lockstep."""
        if self.runtime.lifecycle not in ("READY", "RUNNING"):
            return {"ok": False, "reason": f"universe_not_running:{self.runtime.lifecycle}"}
        if self.runtime.lifecycle == "READY":
            self.runtime.lifecycle = "RUNNING"
        target_ns = int(self.runtime.clock.sim_time_ns) + int(round(float(dt_s) * NS_PER_SECOND))
        # Advance clock cleanly without breaking exact integer tick index
        target_tick = (target_ns * 60) // NS_PER_SECOND
        self.runtime.clock.advance_to_tick(max(self.runtime.clock.tick_index, target_tick))
        now_ns = int(self.runtime.clock.sim_time_ns)

        all_events: list[dict[str, Any]] = []
        for sid in sorted(self.scheduler.nodes.keys()):
            res = self.autonomy.advance_ship_to(sid, now_ns)
            all_events.extend(res.get("events", []))
        self.sync_ship_actors_from_nodes()
        self.runtime.revision += 1
        return {"ok": True, "sim_time_ns": now_ns, "events": all_events}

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
) -> CeresPersistentWorld:
    """Reopen an existing persisted Dawn Ceres universe DB cleanly."""
    cat = build_sol_ceres_catalogue()
    store = UniverseStore(db_path)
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
