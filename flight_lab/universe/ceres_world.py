"""Playable Persistent Ceres World: Dawn Ceres, two moving orbital depots, finite services & persistence (PU-07)."""
from __future__ import annotations

import json
import math
from pathlib import Path
import time
from typing import Any, Callable

from ..fleet import DT, ShipActor
from ..hulls.schema import VALID_HULLS, is_valid_hull, list_all_hulls, load_hull
from ..motion import ZERO, add, clamp, norm, normalize, product, rotate, scale, sub
from .astrodynamics import (
    compute_hill_radius_m,
    compute_laplace_soi_m,
    multi_body_accel_bci,
    propagate_numeric_adaptive,
)
from .frames import StateVector
from .auth import AuthService
from .autonomy import (
    AutonomyController,
    advance_autonomy_with_scheduled_events,
    apply_due_scheduled_events,
    record_scheduler_events_on_runtime,
)
from .clock import NS_PER_SECOND, boundary_ns_for_tick, default_utc_iso
from .combat import PersistentCombatEngine, SALVAGE_MAX_RANGE_M, SALVAGE_MAX_SPEED_MPS
from .comms import CommsRelayService
from .engineering import ShipEngineeringState, advance_engineering_interval
from .ephemeris import (
    CATALOGUE_VERSION_CERES,
    CATALOGUE_VERSION_SOL,
    CERES_GM_M3_S2,
    CERES_HIGH_DEPOT_RADIUS_M,
    CERES_LOW_DEPOT_RADIUS_M,
    CelestialCatalogue,
    build_catalogue_params,
    build_sol_ceres_catalogue,
    resolve_catalogue_from_config,
)
from .local_assist import MAX_DOCK_ALIGN_RANGE_M, MAX_RENDEZVOUS_RANGE_M, PU_ASSIST_MODES, compute_pu_local_assist
from .charter import FleetCharterDirector, build_career_logbook
from .crises import CRISES_CONFIG_KEY, SectorCrisisDirector
from .events_director import EVENTS_CONFIG_KEY, AmbientEventDirector
from .mining import BeltMiningEngine
from .atmosphere import CockpitAtmosphereFeed
from .career_opener import CAREER_OPENER_CONFIG_KEY, CareerOpenerTracker
from .ceres_career import build_ceres_career_guide
from .company import COMPANY_CONFIG_KEY, CompanyLogisticsDirector
from .passengers import PASSENGER_CONFIG_KEY, PassengerServiceDirector
from .passenger_watch import note_freight_paid, note_port, offer_meals
from .fleet_ops_phase_b import PHASE_B_CONFIG_KEY, PhaseBFleetOpsDirector
from .crew_ops import CREW_OPS_CONFIG_KEY, CrewAndMaintenanceDirector
from .stealth_and_consequences import compute_ship_stealth_profile
from . import last_shift
from .civilian_watch import PLAYABLE_JOURNEYS
from .story_arcs import STORY_ARCS_CONFIG_KEY, StoryArcDirector
from .propulsion import (
    PROPULSION_PROFILES,
    REFITTABLE_DRIVE_PROFILES,
    check_non_relativistic,
    get_propulsion_profile,
    is_refittable_drive_profile,
    is_valid_propulsion_profile,
    list_refittable_drive_profiles,
    starter_engineering_specs_for_drive,
)
from .npc_logistics import DEFAULT_SOL_NPC_COUNT, NpcLogisticsDirector
from .recovery import OutageRecoveryManager
from .runtime import UniverseRuntime, clear_pu_assist_meta
from .scheduler import HybridPropagationScheduler, HybridShipNode
from .storage import DatabaseQuarantineError, UniverseStore
from .supply_network import default_station_stocks_for_catalogue
from .trade import COMMODITY_SPECS, FreightContract, PhysicalTradeEngine

DEFAULT_UNIVERSE_ID = "ceres_persistent_01"
AUTONOMY_CONFIG_KEY = "_pu_autonomy_state"
SERVICES_CONFIG_KEY = "_pu_station_services"
COMMS_CONFIG_KEY = "_pu_comms_state"
LOGISTICS_CONFIG_KEY = "_pu_npc_logistics"
COMBAT_CONFIG_KEY = "_pu_combat_state"
MINING_CONFIG_KEY = "_pu_mining_state"
CHARTER_CONFIG_KEY = "_pu_fleet_charters"
CATALOGUE_PARAMS_KEY = "_pu_catalogue_params"
CAREER_PROFILE_CONFIG_KEY = "_pu_career_profile"

CAREER_PROFILES: dict[str, dict[str, Any]] = {
    "RELAXED": {
        "profile_id": "RELAXED",
        "label": "Relaxed",
        "window_mult": 1.40,
        "cooldown_mult": 0.65,
        "default_coaching": "conservative",
        "summary": "Generous contract & passenger windows (+40%) and faster survey/race board refresh; identical Newtonian physics and economy conservation.",
    },
    "STANDARD": {
        "profile_id": "STANDARD",
        "label": "Standard",
        "window_mult": 1.00,
        "cooldown_mult": 1.00,
        "default_coaching": "conservative",
        "summary": "Baseline Living Sol contract windows, cooldowns, and conservative arrival-reserve coaching.",
    },
    "DEMANDING": {
        "profile_id": "DEMANDING",
        "label": "Demanding",
        "window_mult": 0.78,
        "cooldown_mult": 1.25,
        "default_coaching": "demanding",
        "summary": "Tighter commercial deadlines (-22%), longer purse cooldowns, and tight-margin planning guidance.",
    },
}

def _resolve_starter_station_and_berth(
    cat: CelestialCatalogue,
    preferred_station_id: str | None = None,
) -> tuple[str, str, str]:
    """Return `(station_id, berth_id, parent_body_id)` for spawning the starter player ship in any catalogue."""
    if preferred_station_id and preferred_station_id in cat.stations and cat.stations[preferred_station_id].ports:
        st = cat.stations[preferred_station_id]
        return st.station_id, st.ports[0].berth_id, st.parent_body_id
    if "ceres_low_depot" in cat.stations and cat.stations["ceres_low_depot"].ports:
        st = cat.stations["ceres_low_depot"]
        bid = "berth_alpha" if any(p.berth_id == "berth_alpha" for p in st.ports) else st.ports[0].berth_id
        return "ceres_low_depot", bid, st.parent_body_id
    pubs = [st for _, st in sorted(cat.stations.items()) if st.public_visible and st.ports]
    if not pubs:
        pubs = [st for _, st in sorted(cat.stations.items()) if st.ports]
    if not pubs:
        raise ValueError("catalogue_has_no_dockable_stations")
    st0 = pubs[0]
    return st0.station_id, st0.ports[0].berth_id, st0.parent_body_id


def _fallback_extra_ship_slot(cat: CelestialCatalogue, idx: int) -> tuple[str, str | None]:
    pubs = [st for _, st in sorted(cat.stations.items()) if st.public_visible and st.ports]
    if not pubs:
        pubs = [st for _, st in sorted(cat.stations.items()) if st.ports]
    if idx == 0 and pubs:
        st0 = pubs[0]
        b_alt = st0.ports[1].berth_id if len(st0.ports) > 1 else None
        if b_alt:
            return st0.station_id, b_alt
        if len(pubs) > 1:
            return pubs[1].station_id, pubs[1].ports[0].berth_id
        return st0.station_id, None
    st_pick = pubs[min(idx, len(pubs) - 1)]
    return st_pick.station_id, None


# Starter multi-ship cooperative player fleet (PU-20)
STARTER_EXTRA_PLAYER_SHIPS: tuple[tuple[str, str, str, str, str], ...] = (
    # (ship_id, hull_id, station_id, berth_id, owner_account_id)
    ("meridian_02", "corvette_escort", "ceres_low_depot", "berth_beta", "acc_captain"),
    ("kestrel_03", "kestrel_recon", "ceres_high_depot", "berth_alpha", "acc_pilot2"),
)


class StationServiceLedger:
    """Finite station fuel & repair service inventory obeying mass conservation (A19, A27)."""

    def __init__(
        self,
        scheduler: HybridPropagationScheduler,
        initial_stocks: dict[str, dict[str, float]] | None = None,
        on_service_applied: Callable[[str], None] | None = None,
        catalogue: CelestialCatalogue | None = None,
    ) -> None:
        self.scheduler = scheduler
        self.on_service_applied = on_service_applied
        self.catalogue = catalogue
        self.stocks: dict[str, dict[str, float]] = (
            default_station_stocks_for_catalogue(catalogue)
            if catalogue is not None
            else {
                "ceres_low_depot": {"main_fuel_kg": 12_000.0, "rcs_fuel_kg": 2_500.0, "repair_units": 50.0, "o2_kg": 1_000.0},
                "ceres_high_depot": {"main_fuel_kg": 8_000.0, "rcs_fuel_kg": 1_800.0, "repair_units": 40.0, "o2_kg": 800.0},
            }
        )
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
        out: dict[str, Any] = {"ok": True, "station_id": sid, "stock": dict(self.stocks[sid])}
        if self.catalogue is not None and sid in self.catalogue.stations:
            st = self.catalogue.stations[sid]
            out["parent_body_id"] = st.parent_body_id
            out["name"] = st.name
            out["berth_ids"] = [p.berth_id for p in st.ports]
            if st.region_id:
                out["region_id"] = st.region_id
            if st.archetype:
                out["archetype"] = st.archetype
            if st.service_rates is not None:
                out["service_rates"] = dict(st.service_rates)
        return out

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
        if service == "refit_drive":
            target_drive = str(request.get("drive_profile") or request.get("profile_id") or "").strip()
            if not is_refittable_drive_profile(target_drive):
                return {"ok": False, "reason": "unsupported_drive_profile", "allowed_drives": list(list_refittable_drive_profiles())}
            prev_drive = str(node.profile.profile_id)
            specs = starter_engineering_specs_for_drive(target_drive)
            node.profile = get_propulsion_profile(target_drive)
            node.engineering.dry_mass_kg = float(specs["dry_mass_kg"])
            node.engineering.main_fuel_cap_kg = float(specs["main_fuel_cap_kg"])
            node.engineering.rcs_fuel_cap_kg = float(specs["rcs_fuel_cap_kg"])
            node.engineering.reactor_power_w = float(specs["reactor_power_w"])
            node.engineering.radiator_area_m2 = float(specs["radiator_area_m2"])
            node.engineering.main_fuel_kg = round(min(node.engineering.main_fuel_kg, node.engineering.main_fuel_cap_kg), 6)
            node.engineering.rcs_fuel_kg = round(min(node.engineering.rcs_fuel_kg, node.engineering.rcs_fuel_cap_kg), 6)
            return self._finish_service(ship_id, {
                "ok": True,
                "service": "refit_drive",
                "station_id": sid,
                "ship_id": ship_id,
                "previous_drive_profile": prev_drive,
                "drive_profile": target_drive,
                "ship_main_fuel_kg": round(node.engineering.main_fuel_kg, 4),
                "ship_main_fuel_cap_kg": round(node.engineering.main_fuel_cap_kg, 4),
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
        services: PhysicalTradeEngine | StationServiceLedger,
        comms: CommsRelayService | None = None,
        logistics: NpcLogisticsDirector | None = None,
        combat: PersistentCombatEngine | None = None,
        mining: BeltMiningEngine | None = None,
        charters: FleetCharterDirector | None = None,
        ambient_events: AmbientEventDirector | None = None,
        crises: SectorCrisisDirector | None = None,
        story_arcs: StoryArcDirector | None = None,
    ) -> None:
        self.store = store
        self.runtime = runtime
        self.catalogue = catalogue
        self.auth = auth
        self.scheduler = scheduler
        self.autonomy = autonomy
        self.services = services
        self.trade: PhysicalTradeEngine = services  # type: ignore[assignment]
        if hasattr(self.trade, "__dict__"):
            self.trade._world_ref = self
        self._batch_logistics_step: bool = False
        self.comms = comms or CommsRelayService(
            catalogue, scheduler, auth=auth, universe_id=runtime.universe_id
        )
        self.logistics = logistics or NpcLogisticsDirector(
            catalogue, scheduler, self.trade, registry=runtime.registry, universe_id=runtime.universe_id, seed=runtime.seed
        )
        self.combat = combat or PersistentCombatEngine(
            catalogue,
            scheduler,
            runtime,
            on_ship_destroyed=self._on_ship_destroyed,
            on_combat_hot=self._on_combat_hot,
        )
        self.mining = mining or BeltMiningEngine(
            catalogue,
            scheduler,
            universe_id=runtime.universe_id,
            on_mining_mutated=self._on_mining_mutated,
        )
        self.charters = charters or FleetCharterDirector(
            catalogue,
            scheduler,
            autonomy,
            self.trade,
            runtime,
            mining=self.mining,
            world=self,
            on_charter_mutated=self._on_charter_mutated,
        )
        self.charters.mining = self.mining
        self.charters.world = self
        self.ambient_events = ambient_events or AmbientEventDirector(
            self,
            on_mutated=self._on_ambient_events_mutated,
        )
        self.ambient_events.world = self
        self.ambient_events.on_mutated = self._on_ambient_events_mutated
        self.crises = crises or SectorCrisisDirector(
            self,
            on_mutated=self._on_crises_mutated,
        )
        self.crises.world = self
        self.crises.on_mutated = self._on_crises_mutated
        self.story_arcs = story_arcs or StoryArcDirector(
            self,
            on_mutated=self._on_story_arcs_mutated,
        )
        self.story_arcs.world = self
        self.story_arcs.on_mutated = self._on_story_arcs_mutated
        self.career_opener = CareerOpenerTracker(
            self,
            on_mutated=self._on_career_opener_mutated,
        )
        self.crew_ops = CrewAndMaintenanceDirector(
            world=self,
            on_mutated=self._on_crew_ops_mutated,
        )
        self.companies = CompanyLogisticsDirector(
            world=self,
            on_mutated=self._on_companies_mutated,
        )
        self.passengers = PassengerServiceDirector(
            world=self,
            on_mutated=self._on_passengers_mutated,
        )
        self.phase_b = PhaseBFleetOpsDirector(
            world=self,
            on_mutated=self._on_phase_b_mutated,
        )
        self.atmosphere = CockpitAtmosphereFeed(self)
        self.recovery = OutageRecoveryManager(
            store, runtime.universe_id, expected_catalogue_hash=catalogue.catalogue_hash
        )
        self._clock_clear_since_ns: int | None = None
        self._defer_persist_depth: int = 0
        self._deferred_persist_dirty: bool = False
        self._bind_callbacks()
        self.logistics.heal_restored_staging(int(self.runtime.clock.sim_time_ns))
        from ..creation.director import PersistentLiveDirector

        self.director = PersistentLiveDirector(self)

    def _bind_callbacks(self) -> None:
        if not self.store.read_only:
            self.store._before_save_hook = self._sync_config_into
            self.store._in_tx_save_hook = self._in_tx_save_trade
            self.store._post_commit_save_hook = self._post_commit_save_trade
            self.store._rollback_save_hook = self._rollback_save_trade
        self.auth.runtime = self.runtime
        self.auth.on_plan_revoke = self._on_plan_revoke
        self.runtime.on_urgent_cut = self._on_urgent_cut
        self.runtime.on_seat_claimed = self._on_seat_claimed
        self.runtime.on_seat_released = self._on_seat_released
        self.runtime.on_undock = self._on_manual_undock
        self.runtime.on_dock = self._on_manual_dock
        self.runtime.on_assist_engaged = self._on_assist_engaged
        self.runtime.on_select_target = self._on_select_target
        self.runtime.on_combat_action = self._on_combat_action
        self.runtime.on_salvage_wreck = self._on_salvage_wreck
        self.runtime.on_engineering_action = self._on_engineering_action
        self.runtime.on_ops_action = self._on_ops_action
        self.runtime.on_command_action = self._on_command_action
        self.runtime.on_watch_officer = self._on_watch_officer
        self.runtime.on_resupply_ship = self._on_resupply_ship
        self.runtime.on_cic_pin = self._on_cic_pin
        self.runtime.on_c2_order = self._on_c2_order
        self.runtime.on_c2_response = self._on_c2_response
        self.runtime.on_c2_cancel = self._on_c2_cancel
        self.runtime.on_tether_action = self._on_tether_action
        self.runtime.on_hail_reply = self._on_hail_reply
        self.runtime.on_black_box_decode = self._on_black_box_decode
        self.runtime.on_prospect_deposit = self._on_prospect_deposit
        self.runtime.on_extract_deposit = self._on_extract_deposit
        self.runtime._combat_engine = self.combat
        self.runtime._mining_engine = self.mining
        self.runtime._mining_list_fn = self.get_ship_mining
        self.runtime._mining_prospect_fn = self.prospect_ship_deposit
        self.runtime._mining_extract_fn = self.extract_ship_deposit
        self.runtime._comms_service = self.comms
        self.runtime._comms_reply_fn = self.reply_ship_hail
        self.runtime._comms_blackbox_decode_fn = self.decode_ship_black_box
        self.runtime._commission_replacement_fn = self.commission_replacement_ship
        self.runtime._drydock_get_fn = self.get_ship_drydock
        self.runtime._drydock_refit_fn = self.refit_ship_loadout
        self.runtime._drydock_purchase_fn = self.purchase_ship_at_station
        self.runtime._hangar_get_fn = self.get_ship_hangar
        self.runtime._hangar_transfer_fn = self.transfer_ship_hangar
        self.runtime._refinery_start_fn = self.start_ship_refinery
        self.runtime._refinery_cancel_fn = self.cancel_ship_refinery
        self.runtime._career_get_fn = self.get_account_career
        self.runtime._wallet_transfer_fn = self.transfer_credits
        self.runtime._charter_get_fn = self.get_ship_charter
        self.runtime._charter_action_fn = self.manage_ship_charter
        self.runtime._rendezvous_fn = self.start_ship_rendezvous
        self.runtime._events_get_fn = self.get_ambient_events
        self.runtime._note_captain_watch_fn = self.ambient_events.civilian_watch.note_presence
        self.runtime._events_config_fn = self.configure_ambient_events
        self.runtime._crises_get_fn = self.get_sector_crises
        self.runtime._crises_trigger_fn = self.trigger_sector_crisis
        self.runtime._story_arcs_get_fn = self.get_story_arcs
        self.runtime._story_arcs_start_fn = self.start_story_arc
        self.runtime._story_arcs_choose_fn = self.choose_story_arc_option
        self.runtime._story_arcs_claim_fn = self.claim_story_arc_chapter
        self.runtime._career_opener_get_fn = self.get_career_opener
        self.runtime._career_opener_action_fn = self.career_opener_action
        self.runtime._crew_ops_get_fn = self.get_ship_crew_ops
        self.runtime._crew_ops_action_fn = self.ship_crew_ops_action
        self.runtime._crew_ops_summary_fn = self.crew_ops.ship_summary_compact
        self.runtime._station_crew_pool_fn = self.get_station_crew_pool
        self.runtime._companies_list_fn = self.list_companies
        self.runtime._companies_create_fn = self.create_company
        self.runtime._companies_get_fn = self.get_company
        self.runtime._companies_action_fn = self.company_action
        self.runtime._company_ship_summary_fn = self.companies.ship_company_summary_compact
        self.runtime._passengers_services_fn = self.get_passenger_services
        self.runtime._passengers_ship_get_fn = self.get_ship_passengers
        self.runtime._passengers_ship_action_fn = self.ship_passenger_action
        self.runtime._passenger_ship_summary_fn = self.passengers.ship_passenger_summary_compact
        self.runtime._phase_b_ship_get_fn = self.get_ship_fleet_ops
        self.runtime._phase_b_ship_action_fn = self.ship_fleet_ops_action
        self.runtime._phase_b_ship_summary_fn = self.phase_b.ship_summary_compact
        self.scheduler.berth_size_check_fn = self.phase_b.check_ship_berth_size
        self.crew_ops.payer_wallet_fn = self.companies.ship_payer_wallet_id
        self.crew_ops.expense_hook_fn = self.companies.record_ship_expense
        self.crew_ops.passenger_count_fn = self.passengers.boarded_passenger_count
        self.crew_ops.passenger_provisions_equiv_fn = self.passengers.boarded_provisions_equivalent
        self.trade.boarded_passengers_fn = self.passengers.boarded_passenger_count
        self.trade.required_cabin_class_fn = self.passengers.highest_active_cabin_class
        self.runtime._atmosphere_get_fn = self.get_ship_atmosphere
        self.runtime._atmosphere_ack_fn = self.ack_ship_payoff
        self.runtime._stealth_get_fn = self.get_ship_stealth
        self.runtime._amnesty_pay_fn = self.pay_faction_amnesty
        self.runtime._sol_markets_fn = self.get_sol_market_intelligence
        self.runtime._career_profile_get_fn = self.get_career_profile
        self.runtime._career_profile_set_fn = self.set_career_profile
        self.logistics.career_window_mult_fn = lambda: float(self.career_profile_multipliers()["window_mult"])
        self.runtime._shipos_handler = self.execute_shipos
        self.runtime._chat_handler = self.post_crew_chat
        self.combat.catalogue = self.catalogue
        self.combat.scheduler = self.scheduler
        self.combat.runtime = self.runtime
        self.combat.on_ship_destroyed = self._on_ship_destroyed
        self.combat.on_combat_hot = self._on_combat_hot
        self.combat.on_hostile_proximity = self._on_hostile_proximity
        self.combat.on_wreck_delivered = self._on_wreck_delivered_blackbox
        self.trade.registry = self.runtime.registry
        self.trade.account_unlocks_fn = self.story_arcs.account_unlocks
        self.trade.on_bounty_accepted = self._on_bounty_accepted
        self.trade.on_station_delivery = self._on_station_delivery_crisis
        self.trade.on_contract_paid = self._on_freight_paid
        self.autonomy.is_ship_online_fn = self.runtime.is_ship_online
        self.autonomy.on_state_mutated = self._on_autonomy_mutated
        self.autonomy.comms_handler = self.comms
        self.services.on_service_applied = self._on_service_applied
        if hasattr(self.trade, "on_trade_mutated"):
            self.trade.on_trade_mutated = self._on_trade_mutated
            self.trade.catalogue = self.catalogue
            self.trade.scheduler = self.scheduler
            self.scheduler.berth_reserved_by_fn = self.trade.berth_blocker_for_dock
            self.scheduler.on_ship_docked = self._on_ship_docked
            self.scheduler.on_ship_undocked = self._on_ship_undocked
            self.scheduler.on_ship_destroyed = self._on_ship_destroyed
        self.comms.catalogue = self.catalogue
        self.comms.scheduler = self.scheduler
        self.comms.auth = self.auth
        self.comms.on_comms_mutated = self._on_comms_mutated
        self.comms.civilian_watch = self.ambient_events.civilian_watch
        self.mining.catalogue = self.catalogue
        self.mining.scheduler = self.scheduler
        self.mining.on_mining_mutated = self._on_mining_mutated
        self.charters.catalogue = self.catalogue
        self.charters.scheduler = self.scheduler
        self.charters.autonomy = self.autonomy
        self.charters.trade = self.trade
        self.charters.runtime = self.runtime
        self.charters.on_charter_mutated = self._on_charter_mutated

    def _in_tx_save_trade(self, conn: Any, uid: str, rt: UniverseRuntime) -> None:
        if rt is self.runtime:
            if hasattr(self.trade, "sync_to_sqlite"):
                self.trade.sync_to_sqlite(conn, uid, defer_cache_commit=True)
            if hasattr(self, "logistics") and hasattr(self.logistics, "sync_to_sqlite"):
                self.logistics.sync_to_sqlite(conn, uid)
            return
        saved = rt.config.get(SERVICES_CONFIG_KEY)
        if isinstance(saved, dict):
            eng = PhysicalTradeEngine.from_saved(self.catalogue, self.scheduler, universe_id=uid, saved=saved)
            eng.sync_to_sqlite(conn, uid)
            saved_log = rt.config.get(LOGISTICS_CONFIG_KEY)
            if isinstance(saved_log, dict):
                log_dir = NpcLogisticsDirector.from_saved(
                    self.catalogue, self.scheduler, eng, registry=rt.registry, universe_id=uid, saved=saved_log
                )
                log_dir.sync_to_sqlite(conn, uid)

    def _post_commit_save_trade(self, rt: UniverseRuntime) -> None:
        if rt is self.runtime and hasattr(self.trade, "finalize_sqlite_commit"):
            self.trade.finalize_sqlite_commit()

    def _rollback_save_trade(self, rt: UniverseRuntime) -> None:
        if rt is self.runtime and hasattr(self.trade, "discard_sqlite_commit"):
            self.trade.discard_sqlite_commit()

    def _sync_config_into(self, rt: UniverseRuntime) -> None:
        # Never overwrite an isolated recovery clone's state with the stale live runtime!
        if rt is not self.runtime:
            return
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        self.sync_ship_actors_from_nodes()
        rt.config[AUTONOMY_CONFIG_KEY] = self.autonomy.export_state()
        rt.config[SERVICES_CONFIG_KEY] = self.services.export_state()
        rt.config[COMMS_CONFIG_KEY] = self.comms.export_state()
        rt.config[LOGISTICS_CONFIG_KEY] = self.logistics.export_state()
        rt.config[COMBAT_CONFIG_KEY] = self.combat.export_state()
        rt.config[MINING_CONFIG_KEY] = self.mining.export_state()
        rt.config[CHARTER_CONFIG_KEY] = self.charters.export_state()
        if hasattr(self, "ambient_events"):
            rt.config[EVENTS_CONFIG_KEY] = self.ambient_events.export_state()
        if hasattr(self, "crises"):
            rt.config[CRISES_CONFIG_KEY] = self.crises.export_state()
        if hasattr(self, "story_arcs"):
            rt.config[STORY_ARCS_CONFIG_KEY] = self.story_arcs.export_state()
        if hasattr(self, "career_opener"):
            rt.config[CAREER_OPENER_CONFIG_KEY] = self.career_opener.export_state()
        if hasattr(self, "crew_ops"):
            rt.config[CREW_OPS_CONFIG_KEY] = self.crew_ops.export_state()
        if hasattr(self, "companies"):
            rt.config[COMPANY_CONFIG_KEY] = self.companies.export_state()
        if hasattr(self, "passengers"):
            rt.config[PASSENGER_CONFIG_KEY] = self.passengers.export_state()
        if hasattr(self, "phase_b"):
            rt.config[PHASE_B_CONFIG_KEY] = self.phase_b.export_state()

    def _on_plan_revoke(self, ship_id: str, account_id: str) -> None:
        self.autonomy.hold_plans_for_principal(ship_id, account_id, reason="grant_revoked")
        now_ns = int(self.runtime.clock.sim_time_ns)
        if hasattr(self, "charters"):
            self.charters.pause_ship_charter(ship_id, reason="grant_revoked", now_ns=now_ns)
        if hasattr(self, "companies"):
            self.companies.on_grant_revoked(ship_id, account_id, now_ns)

    def _on_urgent_cut(self, ship_id: str, principal_id: str, reason: str) -> None:
        self.autonomy.hard_cut(ship_id, principal_id, reason=reason)
        now_ns = int(self.runtime.clock.sim_time_ns)
        if hasattr(self, "charters"):
            self.charters.pause_ship_charter(ship_id, reason=f"hard_cut:{reason}", now_ns=now_ns)
        if hasattr(self, "companies"):
            self.companies.on_human_takeover(ship_id, principal_id, now_ns)

    def _on_seat_released(self, ship_id: str, _seat: str, _principal_id: str) -> None:
        self.autonomy.enforce_offline_permissions(ship_id)

    def _on_manual_undock(self, ship_id: str, _principal_id: str, _session: str) -> dict[str, Any]:
        res = self.scheduler.undock_ship(ship_id, int(self.runtime.clock.sim_time_ns), push_off_mps=0.1)
        if res.get("ok"):
            self.sync_ship_actors_from_nodes()
        return res

    def _on_manual_dock(
        self,
        ship_id: str,
        station_id: str | None,
        berth_id: str | None,
        principal_id: str,
        _session: str,
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(ship_id)
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        now_ns = int(self.runtime.clock.sim_time_ns)
        st_id = station_id
        b_id = berth_id
        if not st_id:
            best_d = math.inf
            for cand_sid in sorted(self.catalogue.stations.keys()):
                st = self.catalogue.stations[cand_sid]
                if not st.public_visible or st.parent_body_id != node.primary_body_id:
                    continue
                sv = self.catalogue.station_state_bci(cand_sid, now_ns)
                d = norm(sub(sv.position_m, node.position_m))
                if d < best_d:
                    best_d = d
                    st_id = cand_sid
        if not st_id or st_id not in self.catalogue.stations:
            return {"ok": False, "reason": "no_nearby_station"}
        st = self.catalogue.stations[st_id]
        if not b_id:
            best_bd = math.inf
            for p in st.ports:
                ps = self.catalogue.port_state_bci(st_id, p.berth_id, now_ns)
                d = norm(sub(ps.position_m, node.position_m))
                if d < best_bd:
                    best_bd = d
                    b_id = p.berth_id
        if hasattr(self, "trade") and hasattr(self.trade, "get_port_consequence"):
            pc = self.trade.get_port_consequence(principal_id, st_id)
            if pc.get("port_status") == "DENIED":
                return {
                    "ok": False,
                    "reason": "port_access_denied_hostile_heat",
                    "faction_id": pc.get("faction_id"),
                    "heat": pc.get("heat"),
                    "amnesty_cr": pc.get("amnesty_cr"),
                    "detail": pc.get("note"),
                    "http_status": 403,
                }
        if not b_id:
            return {"ok": False, "reason": "unknown_berth"}
        res = self.scheduler.dock_ship(ship_id, st_id, b_id, now_ns)
        if res.get("ok"):
            self.autonomy.hard_cut(ship_id, principal_id, reason="manual_dock")
            self.sync_ship_actors_from_nodes()
        return res

    def _nearest_public_station_berth(
        self,
        node: HybridShipNode,
        now_ns: int,
        station_id: str | None = None,
        berth_id: str | None = None,
    ) -> tuple[str | None, str | None]:
        st_id = station_id
        if not st_id:
            best_d = math.inf
            for cand_sid in sorted(self.catalogue.stations.keys()):
                st = self.catalogue.stations[cand_sid]
                if not st.public_visible or st.parent_body_id != node.primary_body_id:
                    continue
                sv = self.catalogue.station_state_bci(cand_sid, now_ns)
                d = norm(sub(sv.position_m, node.position_m))
                if d < best_d:
                    best_d = d
                    st_id = cand_sid
        if not st_id or st_id not in self.catalogue.stations:
            return None, None
        st = self.catalogue.stations[st_id]
        if not st.public_visible or st.parent_body_id != node.primary_body_id:
            return None, None
        if berth_id and any(p.berth_id == berth_id for p in st.ports):
            return st_id, berth_id
        best_bid = st.ports[0].berth_id if st.ports else None
        best_bd = math.inf
        for p in st.ports:
            ps = self.catalogue.port_state_bci(st_id, p.berth_id, now_ns)
            d = norm(sub(ps.position_m, node.position_m))
            if d < best_bd:
                best_bd = d
                best_bid = p.berth_id
        return st_id, best_bid

    def _on_select_target(
        self,
        ship_id: str,
        target_id: str | None,
        berth_id: str | None,
        principal_id: str,
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(ship_id)
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if not target_id:
            return {"ok": True, "target_id": None, "berth_id": None}
        now_ns = int(self.runtime.clock.sim_time_ns)
        if target_id in self.catalogue.stations:
            st_id, b_id = self._nearest_public_station_berth(node, now_ns, station_id=target_id, berth_id=berth_id)
            if not st_id:
                return {"ok": False, "reason": "not_visible"}
            return {"ok": True, "target_id": st_id, "berth_id": b_id}
        if target_id in self.scheduler.nodes:
            if target_id == ship_id:
                return {"ok": False, "reason": "not_visible"}
            other = self.scheduler.nodes[target_id]
            if other.fidelity == "DESTROYED" or other.primary_body_id != node.primary_body_id:
                return {"ok": False, "reason": "not_visible"}
            is_my_bounty = any(
                str(b.get("status", "")) == "ACTIVE"
                and str(b.get("assigned_ship_id", "")) == ship_id
                and str(b.get("target_ship_id", "")) == target_id
                for b in self.trade.bounties.values()
            )
            if not is_my_bounty and not self.combat.is_visible_for_targeting(ship_id, principal_id, target_id, now_ns, self.auth):
                return {"ok": False, "reason": "not_visible"}
            return {"ok": True, "target_id": target_id, "berth_id": None}
        if self.combat.is_visible_for_targeting(ship_id, principal_id, target_id, now_ns, self.auth):
            return {"ok": True, "target_id": target_id, "berth_id": None}
        dep_st = self.mining.get_deposit_state_bci(target_id, now_ns)
        if dep_st is not None:
            dep_obj, d_pos, _d_vel = dep_st
            if dep_obj.parent_body_id == node.primary_body_id and norm(sub(d_pos, node.position_m)) <= MAX_RENDEZVOUS_RANGE_M:
                return {"ok": True, "target_id": dep_obj.deposit_id, "berth_id": None}
        return {"ok": False, "reason": "not_visible"}

    def _on_assist_engaged(
        self,
        ship_id: str,
        mode: str,
        target_id: str | None,
        berth_id: str | None,
        principal_id: str,
        _session: str,
    ) -> dict[str, Any]:
        mode_u = str(mode).upper()
        if mode_u not in PU_ASSIST_MODES:
            return {"ok": False, "reason": f"unsupported_assist_mode:{mode_u}"}
        node = self.scheduler.nodes.get(ship_id)
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        if node.fidelity == "DOCKED" and mode_u != "HOLD_ATTITUDE":
            return {"ok": False, "reason": "ship_is_docked"}

        now_ns = int(self.runtime.clock.sim_time_ns)
        resolved_tid: str | None = None
        resolved_bid: str | None = None

        if target_id:
            if self._private_survey_target_denied(target_id, ship_id, principal_id):
                return {"ok": False, "reason": "not_visible"}
            if target_id in self.catalogue.stations:
                st_id, b_id = self._nearest_public_station_berth(node, now_ns, station_id=target_id, berth_id=berth_id)
                if not st_id:
                    return {"ok": False, "reason": "not_visible"}
                resolved_tid, resolved_bid = st_id, b_id
            elif target_id in self.scheduler.nodes:
                is_my_bounty = any(
                    str(b.get("status", "")) == "ACTIVE"
                    and str(b.get("assigned_ship_id", "")) == ship_id
                    and str(b.get("target_ship_id", "")) == target_id
                    for b in self.trade.bounties.values()
                )
                if target_id == ship_id or (not is_my_bounty and not self.combat.is_visible_for_targeting(ship_id, principal_id, target_id, now_ns, self.auth)):
                    return {"ok": False, "reason": "not_visible"}
                other = self.scheduler.nodes[target_id]
                if other.fidelity == "DESTROYED" or other.primary_body_id != node.primary_body_id:
                    return {"ok": False, "reason": "not_visible"}
                if mode_u == "DOCK_ALIGN":
                    return {"ok": False, "reason": "dock_align_requires_station"}
                resolved_tid, resolved_bid = target_id, None
            elif self.combat.is_visible_for_targeting(ship_id, principal_id, target_id, now_ns, self.auth):
                if mode_u == "DOCK_ALIGN":
                    return {"ok": False, "reason": "dock_align_requires_station"}
                resolved_tid, resolved_bid = target_id, None
            elif self.mining.get_deposit_state_bci(target_id, now_ns) is not None:
                dep_obj, d_pos, _d_vel = self.mining.get_deposit_state_bci(target_id, now_ns)  # type: ignore[misc]
                max_dep_rng = MAX_RENDEZVOUS_RANGE_M if mode_u == "RENDEZVOUS_TARGET" else 100_000.0
                if dep_obj.parent_body_id != node.primary_body_id or norm(sub(d_pos, node.position_m)) > max_dep_rng:
                    return {"ok": False, "reason": "not_visible"}
                if mode_u == "DOCK_ALIGN":
                    return {"ok": False, "reason": "dock_align_requires_station"}
                resolved_tid, resolved_bid = dep_obj.deposit_id, None
            elif target_id.startswith(("race_gate:", "tender:", "escort:", "survey:")):
                from .local_assist import _resolve_reference_target

                pb_ref = _resolve_reference_target(
                    node,
                    self.catalogue,
                    now_ns,
                    target_id=target_id,
                    scheduler_nodes=self.scheduler.nodes,
                    registry_records=self.runtime.registry._records,
                    mining=self.mining,
                    phase_b=getattr(self, "phase_b", None),
                )
                if pb_ref is None or str(pb_ref.get("target_id", "")) != target_id:
                    return {"ok": False, "reason": "not_visible"}
                if norm(sub(pb_ref["position_m"], node.position_m)) > MAX_RENDEZVOUS_RANGE_M:
                    return {"ok": False, "reason": "target_too_far_for_rendezvous"}
                if mode_u == "DOCK_ALIGN":
                    return {"ok": False, "reason": "dock_align_requires_station"}
                resolved_tid, resolved_bid = target_id, None
            else:
                return {"ok": False, "reason": "not_visible"}
        elif mode_u == "ALIGN_TARGET":
            # Smart ALIGN_TARGET fallback: active bounty target -> nearest visible hostile within 100 km -> nearest station
            chosen_tid: str | None = None
            for b in self.trade.bounties.values():
                if (
                    str(b.get("status", "")) == "ACTIVE"
                    and str(b.get("assigned_ship_id", "")) == ship_id
                    and b.get("target_ship_id")
                ):
                    bt = str(b["target_ship_id"])
                    bn = self.scheduler.nodes.get(bt)
                    if bn is not None and bn.fidelity != "DESTROYED" and bn.primary_body_id == node.primary_body_id:
                        chosen_tid = bt
                        break
            if chosen_tid is None:
                best_d = 100_000.0 + 1e-6
                for other_id, other in sorted(self.scheduler.nodes.items()):
                    if other_id == ship_id or other.fidelity in ("DESTROYED", "DOCKED") or other.primary_body_id != node.primary_body_id:
                        continue
                    is_hostile = (
                        other.faction == "pallas_syndicate"
                        or other.faction in node.hostile_to
                        or node.faction in other.hostile_to
                        or ship_id in other.hostile_to
                    )
                    if not is_hostile:
                        continue
                    if not self.combat.is_visible_for_targeting(ship_id, principal_id, other_id, now_ns, self.auth):
                        continue
                    d_o = norm(sub(other.position_m, node.position_m))
                    if d_o < best_d:
                        best_d = d_o
                        chosen_tid = other_id
            if chosen_tid is not None:
                resolved_tid, resolved_bid = chosen_tid, None
            else:
                st_id, b_id = self._nearest_public_station_berth(node, now_ns, station_id=None, berth_id=berth_id)
                if not st_id:
                    return {"ok": False, "reason": "no_target"}
                resolved_tid, resolved_bid = st_id, b_id
        elif mode_u == "DOCK_ALIGN":
            st_id, b_id = self._nearest_public_station_berth(node, now_ns, station_id=None, berth_id=berth_id)
            if not st_id:
                return {"ok": False, "reason": "no_nearby_station"}
            resolved_tid, resolved_bid = st_id, b_id

        if mode_u == "DOCK_ALIGN":
            if not resolved_tid or not resolved_bid:
                return {"ok": False, "reason": "no_dock_station"}
            ps = self.catalogue.port_state_bci(resolved_tid, resolved_bid, now_ns)
            if norm(sub(node.position_m, ps.position_m)) > MAX_DOCK_ALIGN_RANGE_M:
                return {"ok": False, "reason": "target_too_far_for_dock_align"}

        self.autonomy.hard_cut(ship_id, principal_id, reason=f"local_assist:{mode_u.lower()}")
        return {"ok": True, "target_id": resolved_tid, "berth_id": resolved_bid}

    def _on_autonomy_mutated(self, ship_id: str | None = None, *, persist: bool = True) -> None:
        if ship_id:
            rec = self.runtime.registry.get(ship_id)
            if rec is not None:
                rec.revision += 1
        self.runtime.revision += 1
        if persist:
            self._persist_or_defer()

    def _on_service_applied(self, ship_id: str) -> None:
        self._on_trade_mutated(ship_id, persist=True)

    def _on_trade_mutated(self, ship_id: str | None = None, persist: bool = True) -> None:
        if self._batch_logistics_step:
            return
        self.sync_ship_actors_from_nodes()
        if ship_id:
            rec = self.runtime.registry.get(ship_id)
            if rec is not None:
                rec.revision += 1
        self.runtime.revision += 1
        if persist:
            self._persist_or_defer()

    def _on_combat_hot(self, ship_id: str, reason: str, _now_ns: int) -> None:
        """Auto-step shared clock back to 1x when live combat or active LIDAR sweeps engage near a player ship."""
        clk = self.runtime.clock
        if clk.rate_num <= clk.rate_den:
            return
        src = self.scheduler.nodes.get(ship_id)
        near_player = bool(ship_id and not ship_id.startswith("npc_"))
        if not near_player and src is not None:
            for sid, n in self.scheduler.nodes.items():
                if sid.startswith("npc_") or n.fidelity in ("DESTROYED", "DOCKED") or n.primary_body_id != src.primary_body_id:
                    continue
                if norm(sub(n.position_m, src.position_m)) <= 35_000.0:
                    near_player = True
                    break
        if near_player:
            clk.set_rate(1, 1, reason=f"auto_stepdown_combat:{reason}", update_requested=False)
            self.runtime._record_event(
                kind="clock_auto_downgraded",
                priority=10,
                entity_id=ship_id,
                payload={"to_rate": "1/1", "reason": f"combat:{reason}"},
            )

    def _on_combat_action(
        self,
        ship_id: str,
        kind: str,
        command: dict[str, Any],
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        now_ns = int(self.runtime.clock.sim_time_ns)
        tid = str(command["target_id"]).strip() if command.get("target_id") else None
        sub_tgt = str(command["target_subsystem"]).strip().lower() if command.get("target_subsystem") else None
        if kind == "fire":
            return self.combat.fire_railgun(
                ship_id,
                principal_id=principal_id,
                session=session,
                target_id=tid,
                target_subsystem=sub_tgt,
                now_ns=now_ns,
                auth=self.auth,
            )
        if kind in ("launch_torpedo", "launch_ordnance"):
            ord_kind = "torpedo" if kind == "launch_torpedo" else str(command.get("ordnance_kind") or "auto")
            return self.combat.launch_ordnance(
                ship_id,
                principal_id=principal_id,
                session=session,
                target_id=tid,
                ordnance_kind=ord_kind,
                target_subsystem=sub_tgt,
                now_ns=now_ns,
                auth=self.auth,
            )
        if kind == "launch_countermeasure":
            return self.combat.launch_countermeasure(
                ship_id,
                principal_id=principal_id,
                session=session,
                now_ns=now_ns,
            )
        if kind == "set_pdc_mode":
            return self.combat.set_pdc_mode(
                ship_id,
                mode=str(command.get("mode", "")),
                principal_id=principal_id,
                session=session,
            )
        if kind == "sensor_ping":
            return self.combat.trigger_sensor_ping(
                ship_id,
                principal_id=principal_id,
                session=session,
                now_ns=now_ns,
            )
        return {"ok": False, "reason": f"unsupported_combat_action:{kind}"}

    def _on_engineering_action(
        self,
        ship_id: str,
        action: str,
        params: dict[str, Any],
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.combat.handle_engineering_action(
            ship_id,
            action,
            params,
            principal_id=principal_id,
            session=session,
            now_ns=int(self.runtime.clock.sim_time_ns),
        )

    def _on_ops_action(
        self,
        ship_id: str,
        action: str,
        params: dict[str, Any],
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.combat.handle_ops_action(
            ship_id,
            action,
            params,
            principal_id=principal_id,
            session=session,
            now_ns=int(self.runtime.clock.sim_time_ns),
            auth=self.auth,
        )

    def _on_seat_claimed(self, ship_id: str, seat: str, principal_id: str) -> None:
        self.combat.on_human_seat_claimed(ship_id, seat)
        if str(seat).lower() == "helm":
            now_ns = int(self.runtime.clock.sim_time_ns)
            if hasattr(self, "charters"):
                self.charters.pause_ship_charter(ship_id, reason="human_helm_control", now_ns=now_ns)
            if hasattr(self, "companies"):
                self.companies.on_human_takeover(ship_id, principal_id, now_ns)

    def _on_command_action(
        self,
        ship_id: str,
        action: str,
        params: dict[str, Any],
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.combat.handle_command_action(
            ship_id,
            action,
            params,
            principal_id=principal_id,
            session=session,
            now_ns=int(self.runtime.clock.sim_time_ns),
        )

    def _on_watch_officer(
        self,
        ship_id: str,
        seat: str,
        enabled: bool,
        doctrine: str | None,
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.combat.configure_watch_officer(
            ship_id,
            seat=seat,
            enabled=enabled,
            doctrine=doctrine,
            principal_id=principal_id,
            session=session,
            now_ns=int(self.runtime.clock.sim_time_ns),
        )

    def _on_resupply_ship(
        self,
        donor_ship_id: str,
        target_ship_id: str,
        resource: str,
        amount: float | None,
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        res = self.combat.transfer_ship_supply(
            donor_ship_id,
            target_ship_id=target_ship_id,
            resource=resource,
            amount=amount,
            principal_id=principal_id,
            session=session,
            now_ns=int(self.runtime.clock.sim_time_ns),
            auth=self.auth,
        )
        if res.get("ok"):
            self.sync_ship_actors_from_nodes(ship_ids={donor_ship_id, target_ship_id})
        return res

    def _on_cic_pin(
        self,
        ship_id: str,
        payload: dict[str, Any],
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.combat.handle_cic_pin(
            ship_id,
            payload,
            principal_id=principal_id,
            session=session,
            now_ns=int(self.runtime.clock.sim_time_ns),
            auth=self.auth,
        )

    def _on_c2_order(
        self,
        ship_id: str,
        payload: dict[str, Any],
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.combat.issue_c2_order(
            ship_id,
            payload,
            principal_id=principal_id,
            session=session,
            now_ns=int(self.runtime.clock.sim_time_ns),
            auth=self.auth,
        )

    def _on_c2_response(
        self,
        ship_id: str,
        order_id: str,
        decision: str,
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.combat.respond_c2_order(
            ship_id,
            order_id=order_id,
            decision=decision,
            principal_id=principal_id,
            session=session,
            now_ns=int(self.runtime.clock.sim_time_ns),
        )

    def _on_c2_cancel(
        self,
        ship_id: str,
        order_id: str,
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.combat.cancel_c2_order(
            ship_id,
            order_id=order_id,
            principal_id=principal_id,
            session=session,
            now_ns=int(self.runtime.clock.sim_time_ns),
        )

    def _on_tether_action(
        self,
        ship_id: str,
        action: str,
        params: dict[str, Any],
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        # A collar delivery releases the tether and settles custody, the recorder
        # and any rescue grant together. Don't checkpoint a partial delivery.
        delivering = action == "deliver"
        self._defer_persist_depth += int(delivering)
        succeeded = False
        try:
            res = self.combat.handle_tether_action(
                ship_id,
                action,
                params,
                principal_id=principal_id,
                session=session,
                now_ns=int(self.runtime.clock.sim_time_ns),
                auth=self.auth,
                trade=self.trade,
            )
            if res.get("ok"):
                sync_ids = {ship_id}
                if res.get("wreck_id"):
                    actor = self.runtime.registry.get(ship_id).actor
                    if getattr(actor, "pu_selected_target_id", None) == res["wreck_id"]:
                        actor.pu_selected_target_id = res["station_id"]
                        actor.pu_selected_berth_id = None
                if res.get("rescued_ship_id"):
                    rid = str(res["rescued_ship_id"])
                    sync_ids.add(rid)
                    self.autonomy.hard_cut(rid, principal_id, reason="tow_rescue_docked")
                self.sync_ship_actors_from_nodes(ship_ids=sync_ids)
            succeeded = res.get("ok", False)
        finally:
            self._defer_persist_depth -= int(delivering)
            if delivering and succeeded and self._defer_persist_depth == 0 and self._deferred_persist_dirty:
                self._persist_or_defer()
                self._deferred_persist_dirty = False
        return res

    def execute_shipos(
        self,
        ship_id: str,
        *,
        principal_id: str,
        session: str,
        line: str,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        from .pu_shipos import execute_pu_shipos_line

        return execute_pu_shipos_line(
            self,
            ship_id=ship_id,
            principal_id=principal_id,
            session=session,
            line=line,
            command_id=command_id,
        )

    def post_crew_chat(
        self,
        ship_id: str,
        *,
        principal_id: str,
        session: str,
        text: str,
    ) -> dict[str, Any]:
        return self.combat.post_crew_chat(
            ship_id,
            principal_id=principal_id,
            session=session,
            text=text,
            now_ns=int(self.runtime.clock.sim_time_ns),
        )

    def _on_salvage_wreck(
        self,
        ship_id: str,
        wreck_id: str | None,
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(ship_id)
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        now_ns = int(self.runtime.clock.sim_time_ns)
        rec_ship = self.runtime.registry.get(ship_id)
        sel_wid = wreck_id
        if not sel_wid and rec_ship is not None and isinstance(rec_ship.actor, ShipActor):
            cand_sel = getattr(rec_ship.actor, "pu_selected_target_id", None)
            if cand_sel:
                cand_rec = self.runtime.registry.get(str(cand_sel))
                if cand_rec is not None and cand_rec.kind == "WRECK":
                    sel_wid = str(cand_sel)
        w_rec = self.runtime.registry.get(sel_wid) if sel_wid else None
        if w_rec is None or w_rec.kind != "WRECK":
            best_d = math.inf
            for r in self.runtime.registry._records.values():
                if r.kind != "WRECK":
                    continue
                w_body = str(r.manifest.get("primary_body_id") or r.frame_id.replace("BCI:", ""))
                if w_body != node.primary_body_id:
                    continue
                w_pos = tuple(float(c) for c in r.manifest.get("position_m", [0.0, 0.0, 0.0]))
                d = norm(sub(w_pos, node.position_m))
                if d < best_d:
                    best_d = d
                    w_rec = r
        if w_rec is None or w_rec.kind != "WRECK":
            return {"ok": False, "reason": "no_nearby_wreck"}
        recorder_only = self.comms.has_unclaimed_rescue_recorder(w_rec)
        res = self.trade.recover_wreck_cargo(
            ship_id=ship_id,
            wreck_record=w_rec,
            principal_id=principal_id,
            epoch_ns=now_ns,
            max_range_m=SALVAGE_MAX_RANGE_M,
            max_rel_speed_mps=SALVAGE_MAX_SPEED_MPS,
            allow_recorder_only=recorder_only,
        )
        if not res.get("ok"):
            return res
        w_rec.revision += 1
        # PU-31: Idempotently recover the wreck's flight-recorder black box on salvage!
        src_sid = str(w_rec.manifest.get("source_ship_id") or w_rec.entity_id)
        src_hull = str(w_rec.manifest.get("hull_id") or "vessel")
        loss_rsn = str(w_rec.manifest.get("loss_reason") or "hull_loss")
        bb = self.comms.record_black_box(
            wreck_id=w_rec.entity_id,
            title=f"Flight Recorder · {src_sid}",
            summary=f"Recovered via field salvage ({src_hull}; cause: {loss_rsn}; {float(res.get('recovered_kg', 0.0)):.0f} kg recovered).",
            method="salvage",
            faction_id=str(w_rec.faction or "ceres_combine"),
            ship_id=ship_id,
            account_id=principal_id,
            epoch_ns=now_ns,
        )
        res["black_box"] = bb.to_dict()
        self.sync_ship_actors_from_nodes(ship_ids={ship_id})
        ev = self.runtime._record_event(
            kind="pu_wreck_salvaged",
            priority=10,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={
                "wreck_id": w_rec.entity_id,
                "recovered_kg": res.get("recovered_kg", 0.0),
                "items": res.get("recovered_items", []),
                "session": session,
            },
        )
        res["event_seq"] = ev["event_seq"]
        return res

    def _on_bounty_accepted(self, bounty: dict[str, Any]) -> dict[str, Any]:
        """Spawn the dark A21-FoW Syndicate hostile raider for an accepted station bounty (PU-22)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        st_id = str(bounty.get("station_id", "ceres_low_depot"))
        st = self.catalogue.stations.get(st_id)
        if st is None:
            return {"ok": False, "reason": "unknown_station"}
        body_id = str(st.parent_body_id)
        st_sv = self.catalogue.station_state_bci(st_id, now_ns)
        dist_m = max(8_000.0, float(bounty.get("patrol_radius_km", 18.0)) * 1_000.0)
        # Spawn dark raider ahead along orbital tangent (safe clearance from planetoid & station)
        v_hat = normalize(st_sv.velocity_mps, fallback=(0.0, 1.0, 0.0))
        pos_m = add(st_sv.position_m, scale(v_hat, dist_m))
        vel_m = tuple(st_sv.velocity_mps)
        hull_id = str(bounty.get("target_hull_id") or "corvette_escort")
        if not is_valid_hull(hull_id):
            hull_id = "corvette_escort"
        base_tid = f"raider_{bounty['bounty_id']}"
        tid = base_tid
        idx = 1
        while tid in self.scheduler.nodes or self.runtime.registry.get(tid) is not None:
            idx += 1
            tid = f"{base_tid}_{idx}"
        if self.auth.get_account("npc_director") is None:
            self.auth.create_account("npc_director", "Live Director OPFOR/Contacts", role="MEMBER")
        drive_id = "epstein_torch" if is_valid_propulsion_profile("epstein_torch") else "ceres_courier_ntr"
        self.runtime.spawn_ship(
            tid,
            hull_id,
            owner_account_id="npc_director",
            position_m=list(pos_m),
            velocity_mps=list(vel_m),
            frame_id=f"BCI:{body_id}",
            drive_profile=drive_id,
            faction="pallas_syndicate",
        )
        rec = self.runtime.registry.get(tid)
        if rec is not None:
            rec.is_npc = True
        eng = ShipEngineeringState(**starter_engineering_specs_for_drive(drive_id))
        node = HybridShipNode(
            ship_id=tid,
            primary_body_id=body_id,
            epoch_ns=now_ns,
            position_m=pos_m,
            velocity_mps=vel_m,
            fidelity="COAST_ANALYTIC",
            profile=get_propulsion_profile(drive_id),
            engineering=eng,
            faction="pallas_syndicate",
            hostile_to={str(bounty.get("assigned_ship_id"))} if bounty.get("assigned_ship_id") else set(),
        )
        self.scheduler.add_node(node)
        self.sync_ship_actors_from_nodes(ship_ids={tid})
        self.runtime._record_event(
            kind="pu_bounty_target_spawned",
            priority=15,
            entity_id=bounty.get("assigned_ship_id"),
            payload={"bounty_id": bounty["bounty_id"], "station_id": st_id, "patrol_radius_km": bounty.get("patrol_radius_km")},
        )
        return {"ok": True, "target_ship_id": tid}

    def commission_replacement_ship(
        self,
        destroyed_ship_id: str,
        *,
        station_id: str | None = None,
        principal_id: str,
        hull_id: str | None = None,
        drive_profile: str | None = None,
    ) -> dict[str, Any]:
        """Commission a new replacement ship after permanent loss while preserving original tombstone & WRECK (PU-22)."""
        old_sid = str(destroyed_ship_id)
        old_node = self.scheduler.nodes.get(old_sid)
        old_rec = self.runtime.registry.get(old_sid)
        if old_node is None or old_rec is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        if old_node.fidelity != "DESTROYED" and old_rec.lifecycle != "DESTROYED":
            return {"ok": False, "reason": "ship_not_destroyed", "http_status": 409}
        prev_rep = str(old_rec.manifest.get("replaced_by_ship_id", "") or "").strip()
        if prev_rep:
            return {
                "ok": False,
                "reason": "ship_already_replaced",
                "replaced_by_ship_id": prev_rep,
                "http_status": 409,
            }
        old_hull = str(old_rec.actor.systems.hull_id) if isinstance(old_rec.actor, ShipActor) else "lab_courier"
        if not is_valid_hull(old_hull):
            old_hull = "lab_courier"
        use_hull = str(hull_id or "").strip().lower() or old_hull
        if not is_valid_hull(use_hull):
            return {"ok": False, "reason": f"unknown_hull:{use_hull}", "http_status": 400}
        if use_hull != old_hull:
            return {
                "ok": False,
                "reason": "replacement_must_match_lost_hull",
                "lost_hull_id": old_hull,
                "requested_hull_id": use_hull,
                "http_status": 400,
            }
        # Pick public station (default to starter depot or first public station on same body)
        st_id = str(station_id or "").strip()
        if not st_id or st_id not in self.catalogue.stations:
            st_id, _, _ = _resolve_starter_station_and_berth(self.catalogue)
        now_ns = int(self.runtime.clock.sim_time_ns)
        from .trade import SHIPYARD_HULL_PRICING
        hull_price_m, hull_parts_kg, hull_ru, _min_st = SHIPYARD_HULL_PRICING.get(old_hull, (150_000, 40.0, 10.0, 0))
        # Starter lab_courier stays exact 1,500 Cr / 40 kg parts / 10 RU; pricier hulls pay a 50% insurance deductible.
        rep_cost_minor = 150_000 if old_hull == "lab_courier" else max(150_000, int(round(hull_price_m * 0.50)))
        rep_parts_kg = 40.0 if old_hull == "lab_courier" else max(40.0, round(hull_parts_kg * 0.50, 1))
        rep_ru = 10.0 if old_hull == "lab_courier" else max(10.0, round(hull_ru * 0.60, 1))
        charge = self.trade.charge_replacement_commission(
            destroyed_ship_id=old_sid,
            station_id=st_id,
            principal_id=str(principal_id),
            epoch_ns=now_ns,
            cost_minor=rep_cost_minor,
            parts_kg=rep_parts_kg,
            repair_units=rep_ru,
        )
        if not charge.get("ok"):
            charge.setdefault("http_status", 400)
            return charge
        use_drive = str(drive_profile or old_node.profile.profile_id or "epstein_torch").strip()
        if not is_valid_propulsion_profile(use_drive):
            use_drive = "epstein_torch"
        mk = 2
        new_sid = f"{old_sid}_mk{mk}"
        while new_sid in self.scheduler.nodes or self.runtime.registry.get(new_sid) is not None:
            mk += 1
            new_sid = f"{old_sid}_mk{mk}"
        owner_aid = str(old_rec.owner_account_id or principal_id)
        sp = self.spawn_player_ship(
            ship_id=new_sid,
            hull_id=use_hull,
            station_id=st_id,
            drive_profile=use_drive,
            owner_account_id=owner_aid,
            admin_principal_id=str(principal_id),
            persist_now=False,
        )
        if not sp.get("ok"):
            return {"ok": False, "reason": str(sp.get("reason", "spawn_failed")), "http_status": 400}
        old_rec.manifest["replaced_by_ship_id"] = new_sid
        old_rec.revision += 1
        self.persist(clean_shutdown=False, create_checkpoint=False)
        return {
            "ok": True,
            "replaced_ship_id": old_sid,
            "new_ship_id": new_sid,
            "hull_id": use_hull,
            "station_id": st_id,
            "berth_id": sp.get("berth_id"),
            "drive_profile": use_drive,
            "cost_minor": charge["cost_minor"],
            "machine_parts_consumed_kg": charge["machine_parts_consumed_kg"],
            "repair_units_consumed": charge["repair_units_consumed"],
            "wallet_balance_minor": charge["wallet_balance_minor"],
        }

    def career_profile_multipliers(self) -> dict[str, Any]:
        raw = str(self.runtime.config.get(CAREER_PROFILE_CONFIG_KEY, "STANDARD") or "STANDARD").strip().upper()
        return dict(CAREER_PROFILES.get(raw, CAREER_PROFILES["STANDARD"]))

    def get_career_profile(self) -> dict[str, Any]:
        cur = self.career_profile_multipliers()
        return {
            **cur,
            "available_profiles": [
                {
                    "profile_id": k,
                    "label": v["label"],
                    "window_mult": v["window_mult"],
                    "cooldown_mult": v["cooldown_mult"],
                    "default_coaching": v["default_coaching"],
                    "summary": v["summary"],
                }
                for k, v in CAREER_PROFILES.items()
            ],
        }

    def set_career_profile(self, profile_id: str, *, principal_id: str) -> dict[str, Any]:
        if not self.auth.is_admin(str(principal_id)):
            return {"ok": False, "http_status": 403, "reason": "admin_required"}
        pid = str(profile_id or "").strip().upper()
        if pid not in CAREER_PROFILES:
            return {
                "ok": False,
                "http_status": 400,
                "reason": f"invalid_career_profile:{pid}",
                "valid_profiles": sorted(CAREER_PROFILES.keys()),
            }
        prev = str(self.runtime.config.get(CAREER_PROFILE_CONFIG_KEY, "STANDARD") or "STANDARD").strip().upper()
        self.runtime.config[CAREER_PROFILE_CONFIG_KEY] = pid
        self.runtime.revision += 1
        ev = self.runtime._record_event(
            kind="pu_career_profile_updated",
            priority=15,
            entity_id=None,
            principal_id=str(principal_id),
            payload={"previous_profile": prev, "profile": pid},
        )
        self._persist_or_defer()
        return {
            "ok": True,
            "http_status": 200,
            "previous_profile": prev,
            "career_profile": self.get_career_profile(),
            "event_seq": ev["event_seq"],
        }

    def get_ship_drydock(self, ship_id: str, *, account_id: str) -> dict[str, Any]:
        """Pure read-only Drydock 3.0 loadout & shipyard purchase catalog for `ship_id` (PU-30)."""
        if not hasattr(self.trade, "drydock_catalog_for_ship"):
            return {"ok": False, "reason": "drydock_unavailable", "http_status": 501}
        res = self.trade.drydock_catalog_for_ship(str(ship_id), account_id=str(account_id))
        if not res.get("ok"):
            res.setdefault("http_status", 404 if res.get("reason") == "unknown_ship" else 400)
        return res

    def get_ship_hangar(
        self,
        ship_id: str,
        *,
        account_id: str,
        station_id: str | None = None,
    ) -> dict[str, Any]:
        """Read-only Station Hangar Locker & Conserved Player Refinery status for `ship_id` (PU-34)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        return self.trade.hangar_state_for_ship(
            str(ship_id),
            account_id=str(account_id),
            station_id=station_id,
            now_ns=now_ns,
        )

    def transfer_ship_hangar(
        self,
        ship_id: str,
        *,
        action: str,
        commodity_id: str,
        amount_kg: float | None = None,
        principal_id: str,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute docked ship <-> station hangar cargo/tank transfer & persist (PU-34, ADR-122)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        res = self.trade.hangar_transfer(
            ship_id=str(ship_id),
            action=str(action),
            commodity_id=str(commodity_id),
            amount_kg=amount_kg,
            principal_id=str(principal_id),
            epoch_ns=now_ns,
            command_id=command_id,
        )
        if res.get("ok"):
            ev = self.runtime._record_event(
                kind="pu_hangar_transfer",
                priority=20,
                entity_id=str(ship_id),
                principal_id=str(principal_id),
                payload={
                    "action": res.get("action"),
                    "station_id": res.get("station_id"),
                    "commodity_id": res.get("commodity_id"),
                    "moved_kg": res.get("moved_kg"),
                    "receipt_id": res.get("receipt_id"),
                },
            )
            res["event_seq"] = ev["event_seq"]
            self.sync_ship_actors_from_nodes(ship_ids={str(ship_id)})
            if not self.store.read_only:
                self.persist(clean_shutdown=False, create_checkpoint=False)
        return res

    def start_ship_refinery(
        self,
        ship_id: str,
        *,
        recipe_id: str,
        batches: int = 1,
        principal_id: str,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        """Start a conserved player refinery work order at the docked station & persist (PU-34, ADR-122)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        res = self.trade.start_refinery_job(
            ship_id=str(ship_id),
            recipe_id=str(recipe_id),
            batches=int(batches),
            principal_id=str(principal_id),
            epoch_ns=now_ns,
            command_id=command_id,
        )
        if res.get("ok"):
            job = res.get("job") or {}
            ev = self.runtime._record_event(
                kind="pu_refinery_started",
                priority=20,
                entity_id=str(ship_id),
                principal_id=str(principal_id),
                payload={
                    "job_id": job.get("job_id"),
                    "station_id": job.get("station_id"),
                    "recipe_id": job.get("recipe_id"),
                    "batches": job.get("batches"),
                    "fee_cr": res.get("fee_cr"),
                },
            )
            res["event_seq"] = ev["event_seq"]
            self.sync_ship_actors_from_nodes(ship_ids={str(ship_id)})
            if not self.store.read_only:
                self.persist(clean_shutdown=False, create_checkpoint=False)
        return res

    def cancel_ship_refinery(
        self,
        ship_id: str,
        *,
        job_id: str,
        principal_id: str,
    ) -> dict[str, Any]:
        """Cancel an IN_PROGRESS refinery work order & return 100% of inputs to station hangar (PU-34)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        res = self.trade.cancel_refinery_job(
            ship_id=str(ship_id),
            job_id=str(job_id),
            principal_id=str(principal_id),
            epoch_ns=now_ns,
        )
        if res.get("ok"):
            ev = self.runtime._record_event(
                kind="pu_refinery_cancelled",
                priority=20,
                entity_id=str(ship_id),
                principal_id=str(principal_id),
                payload={"job_id": res.get("job_id")},
            )
            res["event_seq"] = ev["event_seq"]
            if not self.store.read_only:
                self.persist(clean_shutdown=False, create_checkpoint=False)
        return res

    def _persist_or_defer(self) -> None:
        if self.store.read_only:
            return
        if self._defer_persist_depth > 0:
            self._deferred_persist_dirty = True
        else:
            self.persist(clean_shutdown=False, create_checkpoint=False)

    def _on_ambient_events_mutated(self) -> None:
        self.runtime.revision += 1
        self._persist_or_defer()

    def _on_crises_mutated(self) -> None:
        self.runtime.revision += 1
        self._persist_or_defer()

    def _on_story_arcs_mutated(self) -> None:
        self.runtime.revision += 1
        self._persist_or_defer()

    def _on_career_opener_mutated(self) -> None:
        self.runtime.revision += 1
        self._persist_or_defer()

    def _on_crew_ops_mutated(self, ship_id: str | None = None) -> None:
        if ship_id:
            rec = self.runtime.registry.get(ship_id)
            if rec is not None:
                rec.revision += 1
            self.sync_ship_actors_from_nodes([ship_id])
        self.runtime.revision += 1
        self._persist_or_defer()

    def _on_companies_mutated(self, ship_id: str | None = None) -> None:
        if ship_id:
            rec = self.runtime.registry.get(ship_id)
            if rec is not None:
                rec.revision += 1
            self.sync_ship_actors_from_nodes([ship_id])
        self.runtime.revision += 1
        self._persist_or_defer()

    def list_companies(self, *, account_id: str) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        return self.companies.list_companies_for_account(str(account_id))

    def create_company(self, *, principal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        return self.companies.create_company(
            principal_id=str(principal_id),
            name=str(payload.get("name", "")),
            initial_capital_cr=float(payload.get("initial_capital_cr", 0.0) or 0.0),
            ship_ids=list(payload.get("ship_ids") or ()),
            command_id=str(payload.get("command_id")) if payload.get("command_id") else None,
        )

    def get_company(self, company_id: str, *, account_id: str) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        return self.companies.build_company_view(str(company_id), account_id=str(account_id))

    def company_action(self, company_id: str, *, principal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        return self.companies.handle_company_action(
            company_id=str(company_id), principal_id=str(principal_id), payload=dict(payload or {})
        )

    def _on_passengers_mutated(self, ship_id: str | None = None) -> None:
        if ship_id:
            rec = self.runtime.registry.get(ship_id)
            if rec is not None:
                rec.revision += 1
            self.sync_ship_actors_from_nodes([ship_id])
        self.runtime.revision += 1
        self._persist_or_defer()

    def get_passenger_services(self, *, station_id: str | None = None) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        return self.passengers.build_services_board(station_id=station_id)

    def get_ship_passengers(self, ship_id: str) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        return self.passengers.build_ship_view(str(ship_id))

    def ship_passenger_action(self, ship_id: str, *, principal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        res = self.passengers.handle_ship_action(
            ship_id=str(ship_id), principal_id=str(principal_id), payload=dict(payload or {})
        )
        if res.get("ok") and str(res.get("action", "")).lower() == "disembark" and hasattr(self, "atmosphere"):
            m = res.get("manifest") or {}
            metrics = [
                {"label": "FARE", "value": f"+{float(res.get('settled_cr', 0.0)):.0f} Cr"},
                {"label": "PAX", "value": f"{int(m.get('pax_count', 0))} delivered"},
            ]
            if res.get("labour_credited"):
                metrics.append({"label": "LABOUR", "value": f"+{float(m.get('labour_bonus_hours', 0.0)):.1f} h"})
            self.atmosphere.emit_payoff(
                str(ship_id),
                kind="PAYDAY",
                title="Passenger Service Completed",
                subtitle=f"{m.get('title', 'Crew rotation')} disembarked at {str(m.get('dest_station_id', '')).replace('_', ' ').title()}.",
                metrics=metrics,
                epoch_ns=int(self.runtime.clock.sim_time_ns),
            )
        return res

    def _on_phase_b_mutated(self, ship_id: str | None = None) -> None:
        if ship_id:
            rec = self.runtime.registry.get(ship_id)
            if rec is not None:
                rec.revision += 1
            self.sync_ship_actors_from_nodes([ship_id])
        self.runtime.revision += 1
        self._persist_or_defer()

    def get_ship_fleet_ops(self, ship_id: str, *, account_id: str | None = None) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        return self.phase_b.build_ship_view(str(ship_id), account_id=account_id)

    def ship_fleet_ops_action(self, ship_id: str, *, principal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        return self.phase_b.handle_ship_action(
            ship_id=str(ship_id), principal_id=str(principal_id), payload=dict(payload or {})
        )

    def _on_ship_undocked(self, ship_id: str, station_id: str, berth_id: str, epoch_ns: int) -> None:
        self.trade.on_undocked(ship_id, station_id, berth_id, epoch_ns)
        if hasattr(self, "crew_ops"):
            self.crew_ops.on_ship_undocked(ship_id, epoch_ns)
        if note_port(self.passengers, ship_id, station_id, epoch_ns, departed=True):
            self._persist_or_defer()

    def get_ship_crew_ops(self, ship_id: str) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        return self.crew_ops.get_ship_state(str(ship_id))

    def get_station_crew_pool(self, station_id: str) -> dict[str, Any]:
        return self.crew_ops.station_crew_pool(str(station_id))

    def ship_crew_ops_action(self, ship_id: str, *, principal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        res = self.crew_ops.handle_action(ship_id=str(ship_id), principal_id=str(principal_id), payload=dict(payload or {}))
        if res.get("ok"):
            self.sync_ship_actors_from_nodes([str(ship_id)])
        return res

    def get_career_opener(self, ship_id: str, *, account_id: str) -> dict[str, Any]:
        """Read-only First-15-Minutes Career Opener state (Track G · F-01)."""
        state = self.career_opener.get_state(account_id=str(account_id), ship_id=str(ship_id))
        state["career_guide"] = build_ceres_career_guide(self, str(account_id), str(ship_id))
        return state

    def get_ship_atmosphere(self, ship_id: str) -> dict[str, Any]:
        """Read-only bridge radio chatter, Watch-Officer callouts & payoff cards (Track G · F-02)."""
        return self.atmosphere.snapshot_for_ship(str(ship_id), int(self.runtime.clock.sim_time_ns))

    def _on_ship_docked(self, ship_id: str, station_id: str, berth_id: str, epoch_ns: int) -> None:
        self.trade.on_docked(ship_id, station_id, berth_id, epoch_ns)
        if ship_id.startswith("npc_"):
            return
        self.ambient_events.civilian_watch.on_ship_docked(ship_id, station_id, epoch_ns)
        if note_port(self.passengers, ship_id, station_id, epoch_ns, departed=False):
            self._persist_or_defer()
        station = self.catalogue.stations[station_id]
        berth_label = berth_id.replace("_", " ").title()
        fuel_kg = self.scheduler.nodes[ship_id].engineering.main_fuel_kg
        self.atmosphere.emit_payoff(
            ship_id,
            kind="ARRIVAL",
            title=f"Docked · {station.name}",
            subtitle=f"Hard latch confirmed on {berth_label}. Umbilicals standing by.",
            metrics=[{"label": "BERTH", "value": berth_label}, {"label": "FUEL", "value": f"{fuel_kg:.0f} kg"}],
            accent="teal",
            epoch_ns=epoch_ns,
        )

    def _on_freight_paid(self, contract: FreightContract, paid_minor: int, epoch_ns: int) -> None:
        ship_id = contract.assigned_ship_id
        if not ship_id or ship_id.startswith("npc_"):
            return
        note_freight_paid(self.passengers, ship_id, contract.contract_id, paid_minor, epoch_ns)
        self.atmosphere.emit_payoff(
            ship_id,
            kind="PAYDAY",
            title="Freight Delivery Settled",
            subtitle=f"Contract {contract.contract_id} cleared by port control.",
            metrics=[{"label": "PAYOUT", "value": f"+{paid_minor / 100:.2f} Cr"}],
            epoch_ns=epoch_ns,
        )

    def ack_ship_payoff(self, ship_id: str, card_id: str) -> dict[str, Any]:
        return self.atmosphere.ack_payoff(str(ship_id), str(card_id))

    def get_ship_stealth(self, ship_id: str, *, account_id: str) -> dict[str, Any]:
        """Read-only stealth signature & faction port-access consequence summary (Track G · F-03)."""
        node = self.scheduler.nodes.get(str(ship_id))
        rec = self.runtime.registry.get(str(ship_id))
        actor = getattr(rec, "actor", None) if rec is not None else None
        prof = compute_ship_stealth_profile(node, actor)
        st_id = (str(node.docked_station_id) if (node is not None and node.docked_station_id) else "ceres_low_depot")
        port_info = self.trade.get_port_consequence(account_id, st_id) if hasattr(self.trade, "get_port_consequence") else {}
        return {
            "ok": True,
            "ship_id": str(ship_id),
            "station_id": st_id,
            **prof,
            "port": port_info,
            "standing": self.trade.get_account_standing(account_id) if hasattr(self.trade, "get_account_standing") else {},
        }

    def pay_faction_amnesty(self, faction_id: str, *, account_id: str) -> dict[str, Any]:
        res = self.trade.pay_amnesty_fine(str(account_id), str(faction_id), now_ns=int(self.runtime.clock.sim_time_ns))
        if res.get("ok"):
            self.runtime.revision += 1
            self._persist_or_defer()
        return res

    def career_opener_action(self, action: str, *, account_id: str, ship_id: str) -> dict[str, Any]:
        """Handle First-15-Minutes Career Opener dismiss/resume/claim_bonus (Track G · F-01)."""
        res = self.career_opener.handle_action(str(action), account_id=str(account_id), ship_id=str(ship_id))
        if res.get("ok") and str(action).strip().lower() == "claim_bonus" and hasattr(self, "atmosphere"):
            self.atmosphere.emit_payoff(
                ship_id,
                kind="PAYDAY",
                title="Career Opener Complete",
                subtitle="Ceres Combine released your starter graduation bonus.",
                metrics=[
                    {"label": "PAYOUT", "value": f"+{float(res.get('paid_cr', 0.0)):.0f} Cr"},
                    {"label": "STANDING", "value": f"+{int(res.get('standing_pts', 0))}"},
                ],
                accent="green",
            )
        return res

    def get_story_arcs(self, ship_id: str, *, account_id: str) -> dict[str, Any]:
        """Read-only PU Faction Story Arcs & Chapter Objectives state (PU-45)."""
        return self.story_arcs.get_state(account_id=str(account_id), ship_id=str(ship_id))

    def start_story_arc(self, arc_id: str, *, account_id: str, ship_id: str) -> dict[str, Any]:
        if arc_id in PLAYABLE_JOURNEYS:
            result = self.ambient_events.civilian_watch.start_journey(
                arc_id, account_id, ship_id, self.runtime.clock.sim_time_ns)
            return {**result, **self.get_story_arcs(ship_id, account_id=account_id)} if result["ok"] else result
        return self.story_arcs.start_arc(str(arc_id), account_id=str(account_id), ship_id=str(ship_id))

    def choose_story_arc_option(self, arc_id: str, choice_id: str, *, account_id: str, ship_id: str) -> dict[str, Any]:
        return self.story_arcs.choose_option(str(arc_id), str(choice_id), account_id=str(account_id), ship_id=str(ship_id))

    def claim_story_arc_chapter(
        self,
        arc_id: str,
        *,
        account_id: str,
        ship_id: str,
        choice_id: str | None = None,
    ) -> dict[str, Any]:
        res = self.story_arcs.claim_chapter(str(arc_id), account_id=str(account_id), ship_id=str(ship_id), choice_id=choice_id)
        if res.get("ok") and hasattr(self, "atmosphere"):
            done_arc = bool(res.get("arc_completed", False))
            metrics = [
                {"label": "PAYOUT", "value": f"+{float(res.get('paid_cr', 0.0)):.0f} Cr"},
                {"label": "STANDING", "value": f"+{int(res.get('standing_pts', 0))}"},
            ]
            granted_u = res.get("granted_unlock")
            if granted_u:
                metrics.append({"label": "UNLOCK", "value": str(granted_u).replace("unlock_", "").replace("_", " ").upper()})
            self.atmosphere.emit_payoff(
                ship_id,
                kind="PAYDAY",
                title="Story Arc Complete" if done_arc else "Chapter Settled",
                subtitle=f"Faction chapter payout credited ({arc_id.replace('_', ' ').title()}).",
                metrics=metrics,
                accent="green",
            )
        return res

    def _on_station_delivery_crisis(
        self,
        station_id: str,
        commodity_id: str,
        delivered_kg: float,
        account_id: str,
        now_ns: int,
    ) -> None:
        if hasattr(self, "crises"):
            has_blockade = any(
                c.status == "ACTIVE" and c.kind == "PIRATE_BLOCKADE" and str(c.station_id or "") == str(station_id)
                for c in self.crises.active_crises.values()
            )
            if has_blockade and not account_id.startswith("npc_") and hasattr(self.trade, "pay_blockade_hazard_bonus"):
                running_cold = False
                for sid_c, nd_c in self.scheduler.nodes.items():
                    if nd_c.docked_station_id == station_id and not sid_c.startswith("npc_"):
                        rec_c = self.runtime.registry.get(sid_c)
                        if compute_ship_stealth_profile(nd_c, getattr(rec_c, "actor", None))["running_cold"]:
                            running_cold = True
                            break
                b_cr = self.trade.pay_blockade_hazard_bonus(
                    account_id=str(account_id),
                    station_id=str(station_id),
                    base_reward_minor=int(round(max(1.0, float(delivered_kg)) * 100.0)),
                    running_cold=running_cold,
                    now_ns=int(now_ns),
                )
                if b_cr > 0.0 and hasattr(self, "atmosphere"):
                    for sid_c, nd_c in self.scheduler.nodes.items():
                        if nd_c.docked_station_id == station_id and not sid_c.startswith("npc_"):
                            self.atmosphere.emit_payoff(
                                sid_c,
                                kind="PAYDAY",
                                title="Blockade Runner Bonus",
                                subtitle="Delivered cargo into an active blockade zone.",
                                metrics=[
                                    {"label": "BONUS", "value": f"+{b_cr:.0f} Cr"},
                                    {"label": "MODE", "value": "COLD RUN" if running_cold else "HOT RUN"},
                                ],
                                accent="amber",
                            )
                            break
            for cev in self.crises.on_station_delivery(station_id, commodity_id, delivered_kg, account_id, int(now_ns)):
                if isinstance(cev, dict) and cev.get("ok"):
                    self.runtime._record_event(
                        kind=str(cev.get("kind", "pu_sector_crisis_resolved")),
                        priority=8,
                        entity_id=station_id,
                        principal_id=str(account_id),
                        payload=cev,
                    )

    def get_sector_crises(self) -> dict[str, Any]:
        """Pure read-only Living Sol Sector Crises & Regional Goals state (PU-37)."""
        return self.crises.get_state(int(self.runtime.clock.sim_time_ns))

    def trigger_sector_crisis(
        self,
        *,
        kind: str | None = None,
        body_id: str | None = None,
        station_id: str | None = None,
        commodity_id: str | None = None,
        principal_id: str = "system",
    ) -> dict[str, Any]:
        """Launch a conserved Sol sector crisis on demand (CAPTAIN/ADMIN RBAC, PU-37)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        res = self.crises.trigger_crisis(
            now_ns,
            kind=kind,
            body_id=body_id,
            station_id=station_id,
            commodity_id=commodity_id,
            manual=True,
        )
        if res.get("ok"):
            cr = res.get("crisis") or {}
            ev = self.runtime._record_event(
                kind="pu_sector_crisis_started",
                priority=10,
                entity_id=cr.get("station_id") or cr.get("body_id"),
                principal_id=str(principal_id),
                payload=cr,
            )
            res["event_seq"] = ev["event_seq"]
            if not self.store.read_only:
                self.persist(clean_shutdown=False, create_checkpoint=False)
        return res

    def get_sol_market_intelligence(
        self,
        *,
        body_id: str | None = None,
        commodity_id: str | None = None,
        max_routes: int = 16,
    ) -> dict[str, Any]:
        """Read-only public-station Sol Market Ticker & Conserved Arbitrage Board (PU-37)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        act_cr = self.crises.get_state(now_ns).get("active_crises", []) if hasattr(self, "crises") else []
        return self.trade.build_sol_market_intelligence(
            body_id=body_id,
            commodity_id=commodity_id,
            max_routes=max_routes,
            active_crises=act_cr,
            now_ns=now_ns,
        )

    def _step_charter_rendezvous_to_deposit(
        self,
        ship_id: str,
        deposit_id: str,
        *,
        max_sim_s: float = 600.0,
        target_epoch_ns: int | None = None,
    ) -> dict[str, Any]:
        """Advance an autonomous BELT_MINING charter ship physically toward a BeltDeposit via RK4 (PU-37, zero teleport!)."""
        node = self.scheduler.nodes.get(str(ship_id))
        rec = self.runtime.registry.get(str(ship_id))
        dep = self.mining.deposits.get(str(deposit_id))
        if node is None or rec is None or rec.actor is None or dep is None:
            return {"ok": False, "reason": "unknown_ship_or_deposit"}
        if node.primary_body_id != dep.parent_body_id:
            return {"ok": False, "reason": "deposit_different_body"}
        actor = rec.actor
        actor.selected_target_id = str(deposit_id)
        if actor.assist.mode != "RENDEZVOUS_TARGET" or actor.assist.target_id != str(deposit_id):
            actor.assist.engage("RENDEZVOUS_TARGET", target_id=str(deposit_id))
        rcs_prof = PROPULSION_PROFILES["rcs_hydrazine"]
        end_ns = int(target_epoch_ns if target_epoch_ns is not None else self.runtime.clock.sim_time_ns)
        cur_ns = max(0, end_ns - int(round(max_sim_s * NS_PER_SECOND)))
        sim_elapsed = 0.0
        reached = False
        last_dist = float("inf")
        max_steps = 220
        for _ in range(max_steps):
            if sim_elapsed + 1e-6 >= max_sim_s:
                break
            d_pos, d_vel = dep.position_and_velocity(cur_ns, self.catalogue)
            last_dist = norm(sub(d_pos, node.position_m))
            vrel = norm(sub(d_vel, node.velocity_mps))
            if last_dist <= 220.0 and vrel <= 2.4:
                reached = True
                actor.assist.phase = "ON_STATION"
                break
            ast_cmd = compute_pu_local_assist(
                mode="RENDEZVOUS_TARGET",
                node=node,
                catalogue=self.catalogue,
                now_ns=cur_ns,
                target_id=str(deposit_id),
                scheduler_nodes=self.scheduler.nodes,
                registry_records=self.runtime.registry._records,
                mining=self.mining,
                crew_g_band="COMFORT",
            )
            if ast_cmd.abort_reason:
                actor.assist.abort(ast_cmd.abort_reason)
                return {"ok": False, "reason": str(ast_cmd.abort_reason)}
            actor.assist.phase = ast_cmd.phase
            if ast_cmd.phase == "ON_STATION":
                reached = True
                break
            if last_dist > 15_000.0:
                dt_s = min(4.0, max_sim_s - sim_elapsed)
            elif last_dist > 1_500.0:
                dt_s = min(1.5, max_sim_s - sim_elapsed)
            elif last_dist > 350.0:
                dt_s = min(0.5, max_sim_s - sim_elapsed)
            else:
                dt_s = min(0.2, max_sim_s - sim_elapsed)
            dt_s = max(DT, min(dt_s, max(DT, (end_ns - cur_ns) / float(NS_PER_SECOND))))

            wx, wy, wz = ast_cmd.omega_body
            rot_speed = math.hypot(wx, wy, wz)
            if rot_speed > 0.0:
                ang_step = min(rot_speed * dt_s, 0.35)
                half_a = ang_step * 0.5
                dq = (math.cos(half_a), *scale((wx, wy, wz), math.sin(half_a) / rot_speed))
                qn = product(actor.motion.q, dq)
                actor.motion.q = scale(qn, 1.0 / max(1e-12, math.hypot(*qn)))
                node.q_wxyz = tuple(actor.motion.q)

            thr_in = clamp(float(ast_cmd.throttle), 0.0, 1.0)
            tr_vec = (float(ast_cmd.rcs_body[0]), float(ast_cmd.rcs_body[1]), float(ast_cmd.rcs_body[2]))
            f_max = node.profile.max_available_thrust_n(
                available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
                mass_kg=node.engineering.total_mass_kg,
                thermal_derate=node.engineering.thermal_derate(),
            )
            req_main_f = (thr_in * f_max) if thr_in > 1e-6 else 0.0
            rcs_mag = clamp(math.hypot(*tr_vec), 0.0, 1.0)
            req_rcs_f = rcs_mag * rcs_prof.max_thrust_n if rcs_mag > 1e-6 else 0.0
            main_dir = rotate(actor.motion.q, (1.0, 0.0, 0.0))
            rcs_dir = rotate(actor.motion.q, normalize(tr_vec, fallback=(1.0, 0.0, 0.0)))
            m0 = node.engineering.total_mass_kg
            eng_out = advance_engineering_interval(
                node.engineering,
                dt_s,
                requested_thrust_n=req_main_f,
                profile=node.profile,
                rcs_thrust_n=req_rcs_f,
                external_heat_w=node.external_heat_w,
                enforce_crew_g_limit=True,
            )
            f_main_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
            f_rcs_eff = (eng_out.consumed_rcs_fuel_kg * rcs_prof.exhaust_velocity_mps) / max(1e-12, dt_s)
            f_vec = add(scale(main_dir, f_main_eff), scale(rcs_dir, f_rcs_eff))
            f_tot = norm(f_vec)
            u_dir = normalize(f_vec, fallback=main_dir)
            mdot = (eng_out.consumed_main_fuel_kg + eng_out.consumed_rcs_fuel_kg) / max(1e-12, dt_s)

            def _ch_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, cur_ns + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_tot <= 0.0:
                    return ag
                mt = max(node.engineering.dry_mass_kg, m0 - mdot * t)
                return add(ag, scale(u_dir, f_tot / max(1.0, mt)))

            rk = propagate_numeric_adaptive(
                node.position_m, node.velocity_mps, 0.0, dt_s, _ch_acc,
                rtol=1e-9, atol_pos=1e-4, atol_vel=1e-7,
            )
            if not rk.ok or not check_non_relativistic(norm(rk.v)):
                return {"ok": False, "reason": "integrator_guard"}
            node.position_m = rk.r
            node.velocity_mps = rk.v
            cur_ns = min(end_ns, cur_ns + int(round(dt_s * NS_PER_SECOND)))
            node.epoch_ns = cur_ns
            node.fidelity = "COAST_NUMERIC"
            node.last_delivered_thrust_n = f_main_eff
            sys_o = actor.systems
            cap_max = float(getattr(sys_o, "pd_capacitor_max_mj", 8.0))
            cap_now = float(getattr(sys_o, "pd_capacitor_mj", 0.0))
            if cap_now < cap_max:
                sys_o.pd_capacitor_mj = min(cap_max, cap_now + 0.15 * dt_s)
            sim_elapsed += dt_s
            if node.engineering.thermal_tripped:
                return {"ok": False, "reason": "thermal_tripped"}

        if reached and cur_ns < end_ns:
            d_pos_e, d_vel_e = dep.position_and_velocity(end_ns, self.catalogue)
            d_pos_c, _ = dep.position_and_velocity(cur_ns, self.catalogue)
            off = sub(node.position_m, d_pos_c)
            if norm(off) > 200.0:
                off = scale(normalize(off, fallback=(1.0, 0.0, 0.0)), 120.0)
            node.position_m = add(d_pos_e, off)
            node.velocity_mps = d_vel_e
            node.epoch_ns = end_ns
        self.sync_ship_actors_from_nodes(ship_ids={str(ship_id)})
        return {"ok": True, "reached": reached, "range_m": round(last_dist, 1)}

    def get_ambient_events(self) -> dict[str, Any]:
        """Read-only PU Ambient Event Director state & recent organic events (PU-36)."""
        return self.ambient_events.get_state(int(self.runtime.clock.sim_time_ns))

    def configure_ambient_events(
        self,
        *,
        enabled: bool | None = None,
        cadence_s: float | None = None,
        trigger_now: bool = False,
        kind: str | None = None,
        ship_id: str | None = None,
        principal_id: str = "system",
    ) -> dict[str, Any]:
        """Configure or trigger the PU Ambient Event Director (PU-36, ADR-124)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        res = self.ambient_events.configure(
            enabled=enabled,
            cadence_s=cadence_s,
            trigger_now=trigger_now,
            kind=kind,
            ship_id=ship_id,
            now_ns=now_ns,
        )
        if res.get("ok"):
            self.runtime._record_event(
                kind="pu_ambient_events_updated",
                priority=20,
                entity_id=ship_id,
                principal_id=str(principal_id),
                payload={
                    "enabled": res.get("enabled"),
                    "cadence_s": res.get("cadence_s"),
                    "triggered": bool(res.get("triggered_event")),
                },
            )
            if not self.store.read_only:
                self.persist(clean_shutdown=False, create_checkpoint=False)
        return res

    def _private_survey_target_denied(self, target_id: str, ship_id: str, account_id: str) -> bool:
        if not target_id.startswith("survey:"):
            return False
        survey = self.phase_b.surveys.get(target_id.removeprefix("survey:"))
        return bool(survey and survey.private_offer and (
            not survey.is_visible_to(ship_id, account_id) or survey.status != "ACTIVE"
        ))

    def start_ship_rendezvous(
        self,
        ship_id: str,
        *,
        target_id: str,
        principal_id: str,
        session: str,
        auto_undock: bool = True,
        advance: bool = False,
    ) -> dict[str, Any]:
        """Engage Newtonian RENDEZVOUS_TARGET autopilot to an asteroid, bounty, wreck, ship, or station (PU-36)."""
        sid = str(ship_id)
        tid = str(target_id or "").strip()
        if not tid:
            return {"ok": False, "http_status": 400, "reason": "target_id_required"}
        node = self.scheduler.nodes.get(sid)
        rec = self.runtime.registry.get(sid)
        if node is None or rec is None or rec.actor is None:
            return {"ok": False, "http_status": 404, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "http_status": 400, "reason": "ship_destroyed"}

        if self._private_survey_target_denied(tid, sid, principal_id):
            return {"ok": False, "http_status": 404, "reason": "not_visible"}

        actor = rec.actor
        helm_owner = actor.pilot.owner
        if helm_owner is not None and helm_owner != str(session) and not str(helm_owner).startswith(f"{principal_id}:"):
            return {"ok": False, "http_status": 409, "reason": "seat_occupied_by_other", "owner": helm_owner}
        if helm_owner is None:
            cl = self.runtime.dispatch({
                "type": "claim",
                "seat": "helm",
                "ship_id": sid,
                "principal_id": str(principal_id),
                "session": str(session),
            })
            if cl.get("status") != "accepted":
                return {"ok": False, "http_status": 403, "reason": str(cl.get("reason", "helm_claim_denied"))}

        if node.fidelity == "DOCKED":
            if not auto_undock:
                return {"ok": False, "http_status": 400, "reason": "ship_is_docked"}
            ud = self.scheduler.undock_ship(sid, int(self.runtime.clock.sim_time_ns), push_off_mps=0.2)
            if not ud.get("ok"):
                return {"ok": False, "http_status": 400, "reason": str(ud.get("reason", "undock_failed"))}
            self.sync_ship_actors_from_nodes()

        eng = self._on_assist_engaged(sid, "RENDEZVOUS_TARGET", tid, None, str(principal_id), str(session))
        if not eng.get("ok"):
            rsn = str(eng.get("reason", "rendezvous_denied"))
            return {"ok": False, "http_status": 404 if rsn == "not_visible" else 400, "reason": rsn}

        resolved_tid = str(eng["target_id"])
        actor.selected_target_id = resolved_tid
        target_record = self.runtime.registry.get(resolved_tid)
        if target_record is not None and target_record.kind == "WRECK":
            actor.pu_selected_target_id = resolved_tid
            actor.pu_selected_berth_id = None
        actor.pilot.armed = False
        actor.pilot.throttle = 0.0
        actor.pilot.translation = (0.0, 0.0, 0.0)
        actor.pilot.rate = (0.0, 0.0, 0.0)
        actor.assist.engage("RENDEZVOUS_TARGET", target_id=resolved_tid)
        actor.assist.phase = "RENDEZVOUS_SLEW"
        if hasattr(self, "charters"):
            self.charters.pause_ship_charter(sid, reason="human_helm_control", now_ns=int(self.runtime.clock.sim_time_ns))
        if hasattr(self, "companies"):
            self.companies.on_human_takeover(sid, str(principal_id), int(self.runtime.clock.sim_time_ns))

        ev = self.runtime._record_event(
            kind="pu_rendezvous_engaged",
            priority=15,
            entity_id=sid,
            principal_id=str(principal_id),
            payload={"target_id": resolved_tid, "auto_undock": bool(auto_undock)},
        )
        out: dict[str, Any] = {
            "ok": True,
            "ship_id": sid,
            "target_id": resolved_tid,
            "assist_mode": "RENDEZVOUS_TARGET",
            "assist_phase": actor.assist.phase,
            "event_seq": ev["event_seq"],
        }
        if advance:
            ms_res = self.advance_to_milestone(
                ship_id=sid,
                principal_id=str(principal_id),
                milestone="RENDEZVOUS",
            )
            out["advance_result"] = ms_res
            out["assist_phase"] = actor.assist.phase
            out["reached"] = bool(ms_res.get("reached"))
        elif not self.store.read_only:
            self.persist(clean_shutdown=False, create_checkpoint=False)
        return out

    def get_account_career(self, account_id: str) -> dict[str, Any]:
        """Strictly owner-scoped Career Logbook, net worth & receipt audit (PU-35, ADR-123)."""
        return build_career_logbook(
            account_id=str(account_id),
            trade=self.trade,
            runtime=self.runtime,
            scheduler=self.scheduler,
            auth=self.auth,
            charters=self.charters,
        )

    def transfer_credits(
        self,
        *,
        from_account_id: str,
        to_account_id: str,
        amount_cr: float,
        memo: str = "",
        command_id: str | None = None,
    ) -> dict[str, Any]:
        """Zero-sum player-to-player / crew credit transfer persisted to SQLite (PU-35)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        res = self.trade.transfer_account_credits(
            from_account_id=str(from_account_id),
            to_account_id=str(to_account_id),
            amount_cr=amount_cr,
            memo=memo,
            epoch_ns=now_ns,
            command_id=command_id,
            auth=self.auth,
        )
        if res.get("ok"):
            ev = self.runtime._record_event(
                kind="pu_crew_payment",
                priority=22,
                entity_id=None,
                principal_id=str(from_account_id),
                payload={
                    "to_account_id": res.get("to_account_id"),
                    "amount_cr": res.get("amount_cr"),
                    "receipt_id": res.get("receipt_id"),
                },
            )
            res["event_seq"] = ev["event_seq"]
            if not self.store.read_only:
                self.persist(clean_shutdown=False, create_checkpoint=False)
        return res

    def get_ship_charter(self, ship_id: str) -> dict[str, Any]:
        """Pure read-only Fleet Charter status for `ship_id` (PU-35)."""
        return self.charters.get_charter_for_ship(str(ship_id))

    def manage_ship_charter(
        self,
        ship_id: str,
        *,
        payload: dict[str, Any],
        principal_id: str,
    ) -> dict[str, Any]:
        """Start, pause, resume, or cancel an autonomous Fleet Charter (PU-35, ADR-123)."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        act = str(payload.get("action") or "start").strip().lower()
        if act == "start":
            raw_amt = payload.get("amount_kg")
            amt_kg = float(raw_amt) if raw_amt is not None else None
            res = self.charters.start_charter(
                str(ship_id),
                mode=str(payload.get("mode") or "HANGAR_SHUTTLE"),
                source_station_id=str(payload.get("source_station_id") or "").strip() or None,
                dest_station_id=str(payload.get("dest_station_id") or "").strip(),
                commodity_id=str(payload.get("commodity_id") or "").strip(),
                deposit_id=str(payload.get("deposit_id") or "").strip() or None,
                amount_kg=amt_kg,
                max_runs=int(payload.get("max_runs", 5)),
                principal_id=str(principal_id),
                now_ns=now_ns,
            )
        else:
            res = self.charters.control_charter(str(ship_id), action=act, now_ns=now_ns)
        if res.get("ok"):
            ev = self.runtime._record_event(
                kind=f"pu_charter_{act}",
                priority=20,
                entity_id=str(ship_id),
                principal_id=str(principal_id),
                payload={"charter": res.get("charter")},
            )
            res["event_seq"] = ev["event_seq"]
            self.sync_ship_actors_from_nodes(ship_ids={str(ship_id)})
            if not self.store.read_only:
                self.persist(clean_shutdown=False, create_checkpoint=False)
        return res

    def refit_ship_loadout(
        self,
        ship_id: str,
        *,
        loadout_id: str,
        principal_id: str,
        command_id: str | None = None,
        quote_revision: int | None = None,
    ) -> dict[str, Any]:
        """Execute docked Drydock 3.0 loadout refit & persist to SQLite (PU-30, ADR-118)."""
        if not hasattr(self.trade, "refit_ship_loadout"):
            return {"ok": False, "reason": "drydock_unavailable", "http_status": 501}
        now_ns = int(self.runtime.clock.sim_time_ns)
        res = self.trade.refit_ship_loadout(
            ship_id=str(ship_id),
            loadout_id=str(loadout_id),
            principal_id=str(principal_id),
            epoch_ns=now_ns,
            command_id=command_id,
            quote_revision=quote_revision,
        )
        if not res.get("ok"):
            rsn = str(res.get("reason", "refit_denied"))
            res.setdefault("http_status", 409 if rsn in ("stale_quote", "cargo_exceeds_new_hold_cap") else (404 if rsn == "unknown_ship" else 400))
            return res
        self.sync_ship_actors_from_nodes(ship_ids={str(ship_id)})
        self.persist(clean_shutdown=False, create_checkpoint=False)
        return res

    def purchase_ship_at_station(
        self,
        buyer_ship_id: str,
        *,
        hull_id: str,
        drive_profile: str | None = None,
        loadout_id: str = "standard",
        ship_id: str | None = None,
        principal_id: str,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        """Purchase a brand-new player ship hull at a docked station shipyard with zero-sum conservation (PU-30)."""
        if self.store.read_only:
            return {"ok": False, "http_status": 403, "reason": "store_is_read_only"}
        cid_k, dig, replay = self.trade._check_idempotent_command(
            str(principal_id),
            command_id,
            {
                "op": "shipyard_purchase",
                "buyer_ship_id": str(buyer_ship_id),
                "hull_id": str(hull_id).strip().lower(),
                "drive_profile": str(drive_profile or "").strip(),
                "loadout_id": str(loadout_id or "standard").strip().lower(),
                "ship_id": str(ship_id or "").strip(),
            },
        )
        if replay is not None:
            return replay

        b_sid = str(buyer_ship_id)
        b_node = self.scheduler.nodes.get(b_sid)
        b_rec = self.runtime.registry.get(b_sid)
        if b_node is None or b_rec is None:
            return self.trade._store_command_result(str(principal_id), cid_k, dig, {"ok": False, "http_status": 404, "reason": "unknown_ship"})
        if b_node.fidelity != "DOCKED" or not b_node.docked_station_id:
            return self.trade._store_command_result(str(principal_id), cid_k, dig, {"ok": False, "http_status": 400, "reason": "must_be_docked"})
        st_id = str(b_node.docked_station_id)
        st_spec = self.catalogue.stations.get(st_id)
        if st_spec is None or not st_spec.public_visible:
            return self.trade._store_command_result(str(principal_id), cid_k, dig, {"ok": False, "http_status": 400, "reason": "unknown_station"})

        use_hull = str(hull_id or "").strip().lower()
        if not is_valid_hull(use_hull):
            return self.trade._store_command_result(str(principal_id), cid_k, dig, {"ok": False, "http_status": 400, "reason": f"unknown_hull:{use_hull}"})
        hull_doc = load_hull(use_hull)
        use_drive = str(drive_profile or hull_doc.get("engine_profile_id") or "epstein_torch").strip()
        if not is_valid_propulsion_profile(use_drive):
            return self.trade._store_command_result(str(principal_id), cid_k, dig, {"ok": False, "http_status": 400, "reason": f"unknown_propulsion_profile:{use_drive}"})
        use_loadout = str(loadout_id or "standard").strip().lower()
        if use_loadout != "standard":
            from ..hulls import apply_loadout_to_hull
            try:
                apply_loadout_to_hull(hull_doc, use_loadout)
            except ValueError as exc:
                rsn = "incompatible_hull" if str(exc).startswith("loadout_incompatible_hull") else str(exc)
                return self.trade._store_command_result(str(principal_id), cid_k, dig, {"ok": False, "http_status": 400, "reason": rsn})

        # Verify open, unreserved berth BEFORE debiting any credits or materials!
        now_ns = int(self.runtime.clock.sim_time_ns)
        occupied = {
            str(n.docked_berth_id)
            for n in self.scheduler.nodes.values()
            if n.fidelity == "DOCKED" and n.docked_station_id == st_id and n.docked_berth_id
        }
        open_berth: str | None = None
        for p in st_spec.ports:
            if p.berth_id in occupied:
                continue
            if self.scheduler.berth_reserved_by_fn is not None:
                res_h = self.scheduler.berth_reserved_by_fn(st_id, p.berth_id, "__shipyard__", now_ns)
                if res_h is not None:
                    continue
            open_berth = p.berth_id
            break
        if open_berth is None:
            return self.trade._store_command_result(str(principal_id), cid_k, dig, {
                "ok": False, "http_status": 409, "reason": "no_open_berth", "station_id": st_id,
            })

        # Pre-generate deterministic unique ship_id
        raw_sid = str(ship_id or "").strip()
        if not raw_sid:
            prefix = {
                "lab_courier": "hesper",
                "corvette_escort": "meridian",
                "kestrel_recon": "kestrel",
                "morrigan_patrol": "morrigan",
                "heavy_tug": "tug",
                "bastion_gunship": "bastion",
            }.get(use_hull, use_hull[:18])
            idx = 2
            while f"{prefix}_{idx:02d}" in self.scheduler.nodes or self.runtime.registry.get(f"{prefix}_{idx:02d}") is not None:
                idx += 1
            raw_sid = f"{prefix}_{idx:02d}"
        if raw_sid in self.scheduler.nodes or self.runtime.registry.get(raw_sid) is not None:
            return self.trade._store_command_result(str(principal_id), cid_k, dig, {"ok": False, "http_status": 409, "reason": f"ship_already_exists:{raw_sid}"})
        if raw_sid.startswith("npc_"):
            return self.trade._store_command_result(str(principal_id), cid_k, dig, {"ok": False, "http_status": 400, "reason": "player_ship_id_cannot_start_with_npc"})

        charge = self.trade.charge_shipyard_purchase(
            buyer_ship_id=b_sid,
            hull_id=use_hull,
            station_id=st_id,
            principal_id=str(principal_id),
            epoch_ns=now_ns,
            new_ship_id=raw_sid,
        )
        if not charge.get("ok"):
            charge.setdefault("http_status", 400)
            return self.trade._store_command_result(str(principal_id), cid_k, dig, charge)

        sp = self.spawn_player_ship(
            ship_id=raw_sid,
            hull_id=use_hull,
            station_id=st_id,
            berth_id=open_berth,
            drive_profile=use_drive,
            loadout_id=use_loadout,
            owner_account_id=str(principal_id),
            admin_principal_id=str(principal_id),
            persist_now=True,
        )
        if not sp.get("ok"):
            return self.trade._store_command_result(str(principal_id), cid_k, dig, {
                "ok": False, "http_status": 400, "reason": str(sp.get("reason", "spawn_failed")),
            })
        out = {
            "ok": True,
            "reason": "ship_purchased",
            "buyer_ship_id": b_sid,
            "new_ship_id": raw_sid,
            "hull_id": use_hull,
            "drive_profile": use_drive,
            "loadout_id": use_loadout,
            "station_id": st_id,
            "berth_id": open_berth,
            "cost_minor": charge["cost_minor"],
            "cost_cr": charge["cost_cr"],
            "discount_pct": charge["discount_pct"],
            "machine_parts_consumed_kg": charge["machine_parts_consumed_kg"],
            "repair_units_consumed": charge["repair_units_consumed"],
            "wallet_balance_minor": charge["wallet_balance_minor"],
            "receipt": charge["receipt"],
        }
        return self.trade._store_command_result(str(principal_id), cid_k, dig, out)

    def _on_hostile_proximity(self, raider_id: str, player_ship_id: str, now_ns: int) -> None:
        """Trigger one wideband pirate toll hail when a hostile raider closes within engagement range (PU-31)."""
        if hasattr(self.comms, "trigger_pirate_toll_if_needed"):
            self.comms.trigger_pirate_toll_if_needed(raider_id, player_ship_id, int(now_ns))

    def _on_wreck_delivered_blackbox(
        self,
        ship_id: str,
        wreck_id: str,
        principal_id: str,
        dres: dict[str, Any],
        now_ns: int,
    ) -> None:
        """Record a wreck's flight-recorder black box upon Grapple-to-Berth custody delivery (PU-31)."""
        w_rec = self.runtime.registry.get(wreck_id)
        src_sid = str(w_rec.manifest.get("source_ship_id") if w_rec is not None else wreck_id)
        src_hull = str(w_rec.manifest.get("hull_id") if w_rec is not None else "vessel")
        st_id = str(dres.get("station_id") or "station")
        self.comms.record_black_box(
            wreck_id=wreck_id,
            title=f"Flight Recorder · {src_sid}",
            summary=f"Recovered via grapple-to-berth custody at {st_id} ({src_hull}; {float(dres.get('delivered_kg', 0.0)):.0f} kg reclaimed).",
            method="tow_custody",
            faction_id=str(w_rec.faction if w_rec is not None else "ceres_combine"),
            ship_id=ship_id,
            account_id=principal_id,
            epoch_ns=int(now_ns),
        )
        if hasattr(self, "crises"):
            for cev in self.crises.on_wreck_recovered(wreck_id, str(principal_id), int(now_ns)):
                if isinstance(cev, dict) and cev.get("ok"):
                    self.runtime._record_event(
                        kind="pu_sector_crisis_resolved",
                        priority=8,
                        entity_id=ship_id,
                        principal_id=str(principal_id),
                        payload=cev,
                    )

    def reply_ship_hail(
        self,
        ship_id: str,
        *,
        hail_id: str | None = None,
        choice_id: str,
        principal_id: str,
        session: str = "http",
        command_id: str | None = None,
    ) -> dict[str, Any]:
        """Authoritative PU-31 interactive hail reply entry point."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        res = self.comms.reply_to_hail(
            ship_id=str(ship_id),
            hail_id=hail_id,
            choice_id=str(choice_id),
            principal_id=str(principal_id),
            session=str(session),
            now_ns=now_ns,
            trade=self.trade,
            combat=self.combat,
            runtime=self.runtime,
            command_id=command_id,
        )
        if res.get("ok") and not res.get("private_offer"):
            ev = self.runtime._record_event(
                kind="pu_hail_replied",
                priority=15,
                entity_id=str(ship_id),
                principal_id=str(principal_id),
                payload={
                    "hail_id": res.get("hail_id"),
                    "choice_id": res.get("choice_id"),
                    "iff_matched": res.get("iff_matched"),
                    "stand_down_applied": res.get("stand_down_applied"),
                    "toll_paid_cr": res.get("toll_paid_cr", 0.0),
                    "standing_faction": res.get("standing_faction"),
                    "standing_delta": res.get("standing_delta", 0),
                },
            )
            res["event_seq"] = ev["event_seq"]
            wid_dec = str(res.get("wreck_id") or "")
            if wid_dec and hasattr(self, "crises"):
                for cev in self.crises.on_wreck_recovered(wid_dec, str(principal_id), now_ns):
                    if isinstance(cev, dict) and cev.get("ok"):
                        self.runtime._record_event(
                            kind="pu_sector_crisis_resolved",
                            priority=8,
                            entity_id=str(ship_id),
                            principal_id=str(principal_id),
                            payload=cev,
                        )
        return res

    def decode_ship_black_box(
        self,
        ship_id: str,
        *,
        box_id: str,
        principal_id: str,
    ) -> dict[str, Any]:
        """Authoritative PU-31 docked black-box flight-recorder decoding for faction standing."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        res = self.comms.decode_black_box(
            ship_id=str(ship_id),
            box_id=str(box_id),
            principal_id=str(principal_id),
            now_ns=now_ns,
            trade=self.trade,
        )
        if res.get("ok"):
            ev = self.runtime._record_event(
                kind="pu_black_box_decoded",
                priority=20,
                entity_id=str(ship_id),
                principal_id=str(principal_id),
                payload={
                    "box_id": res.get("box_id"),
                    "station_id": res.get("station_id"),
                    "faction_id": res.get("faction_id"),
                    "standing_delta": res.get("standing_delta", 0),
                },
            )
            res["event_seq"] = ev["event_seq"]
            wid_dec = str(res.get("wreck_id") or "")
            if wid_dec and hasattr(self, "crises"):
                for cev in self.crises.on_wreck_recovered(wid_dec, str(principal_id), now_ns, persist=False):
                    if isinstance(cev, dict) and cev.get("ok"):
                        self.runtime._record_event(
                            kind="pu_sector_crisis_resolved",
                            priority=8,
                            entity_id=str(ship_id),
                            principal_id=str(principal_id),
                            payload=cev,
                        )
            last_shift.recorder_decoded(self, box_id, now_ns)
            self._on_comms_mutated(str(ship_id))
        return res

    def get_ship_mining(self, ship_id: str, *, account_id: str) -> dict[str, Any]:
        """Pure read-only PU-33 asteroid belt scanner & ship mining telemetry."""
        now_ns = int(self.runtime.clock.sim_time_ns)
        return self.mining.list_deposits_for_ship(
            ship_id,
            account_id=str(account_id),
            now_ns=now_ns,
            runtime=self.runtime,
            trade=self.trade,
        )

    def prospect_ship_deposit(
        self,
        ship_id: str,
        *,
        deposit_id: str | None = None,
        principal_id: str,
        session: str = "http",
        epoch_ns: int | None = None,
    ) -> dict[str, Any]:
        """Authoritative PU-33 active LIDAR/spectrometer prospecting scan."""
        now_ns = int(self.runtime.clock.sim_time_ns if epoch_ns is None else epoch_ns)
        res = self.mining.prospect_deposit(
            ship_id,
            deposit_id,
            principal_id=str(principal_id),
            now_ns=now_ns,
            runtime=self.runtime,
            trade=self.trade,
            combat=self.combat,
        )
        if res.get("ok"):
            ev = self.runtime._record_event(
                kind="pu_deposit_prospected",
                priority=22,
                entity_id=str(ship_id),
                principal_id=str(principal_id),
                payload={
                    "deposit_id": res.get("deposit_id"),
                    "commodity_id": res.get("commodity_id"),
                    "remaining_kg": res.get("remaining_kg"),
                    "first_discovery": res.get("first_discovery", False),
                    "standing_awarded": res.get("standing_awarded", 0),
                },
            )
            res["event_seq"] = ev["event_seq"]
        return res

    def extract_ship_deposit(
        self,
        ship_id: str,
        *,
        deposit_id: str | None = None,
        amount_kg: float | None = None,
        principal_id: str,
        session: str = "http",
        epoch_ns: int | None = None,
    ) -> dict[str, Any]:
        """Authoritative PU-33 thermal mining laser extraction into finite ship hold."""
        now_ns = int(self.runtime.clock.sim_time_ns if epoch_ns is None else epoch_ns)
        res = self.mining.extract_deposit(
            ship_id,
            deposit_id,
            amount_kg=amount_kg,
            principal_id=str(principal_id),
            session=str(session),
            now_ns=now_ns,
            runtime=self.runtime,
            trade=self.trade,
            combat=self.combat,
        )
        if res.get("ok"):
            ev = self.runtime._record_event(
                kind="pu_deposit_extracted",
                priority=20,
                entity_id=str(ship_id),
                principal_id=str(principal_id),
                payload={
                    "deposit_id": res.get("deposit_id"),
                    "commodity_id": res.get("commodity_id"),
                    "extracted_kg": res.get("extracted_kg"),
                    "remaining_kg": res.get("remaining_kg"),
                    "lot_id": res.get("lot_id"),
                    "receipt_id": res.get("receipt_id"),
                    "temp_k": res.get("temp_k"),
                },
            )
            res["event_seq"] = ev["event_seq"]
            if hasattr(self, "crises"):
                for cev in self.crises.on_deposit_extracted(
                    str(res.get("deposit_id") or ""),
                    float(res.get("extracted_kg", 0.0)),
                    str(principal_id),
                    now_ns,
                ):
                    if isinstance(cev, dict) and cev.get("ok"):
                        self.runtime._record_event(
                            kind="pu_sector_crisis_resolved",
                            priority=8,
                            entity_id=str(ship_id),
                            principal_id=str(principal_id),
                            payload=cev,
                        )
        return res

    def _on_prospect_deposit(
        self,
        ship_id: str,
        deposit_id: str | None,
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.prospect_ship_deposit(
            ship_id,
            deposit_id=deposit_id,
            principal_id=principal_id,
            session=session,
        )

    def _on_extract_deposit(
        self,
        ship_id: str,
        deposit_id: str | None,
        amount_kg: float | None,
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.extract_ship_deposit(
            ship_id,
            deposit_id=deposit_id,
            amount_kg=amount_kg,
            principal_id=principal_id,
            session=session,
        )

    def _on_hail_reply(
        self,
        ship_id: str,
        hail_id: str | None,
        choice_id: str,
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        return self.reply_ship_hail(
            ship_id,
            hail_id=hail_id,
            choice_id=choice_id,
            principal_id=principal_id,
            session=session,
        )

    def _on_black_box_decode(
        self,
        ship_id: str,
        box_id: str,
        principal_id: str,
        _session: str,
    ) -> dict[str, Any]:
        return self.decode_ship_black_box(
            ship_id,
            box_id=box_id,
            principal_id=principal_id,
        )

    def _on_ship_destroyed(
        self,
        ship_id: str,
        epoch_ns: int,
        reason: str,
        wreck_id: str | None = None,
    ) -> None:
        if hasattr(self.autonomy, "hard_cut"):
            self.autonomy.hard_cut(ship_id, "system", reason=f"destroyed:{reason}")
        if hasattr(self.trade, "on_ship_destroyed"):
            wid = str(wreck_id) if wreck_id else f"wreck_{ship_id}_{int(epoch_ns)}"
            evs = self.trade.on_ship_destroyed(ship_id, epoch_ns, reason, wreck_id=wid)
            for te in evs:
                self.runtime._record_event(
                    kind=str(te.get("kind", "cargo_lot_lost")),
                    priority=0,
                    entity_id=ship_id,
                    payload=te,
                )
        if hasattr(self.trade, "settle_bounty_on_kill"):
            b_evs = self.trade.settle_bounty_on_kill(ship_id, epoch_ns)
            for be in b_evs:
                self.runtime._record_event(
                    kind="pu_bounty_settled",
                    priority=5,
                    entity_id=be.get("ship_id") or ship_id,
                    payload=be,
                )
        if hasattr(self, "comms") and hasattr(self.comms, "cancel_hails_from_source"):
            self.comms.cancel_hails_from_source(ship_id, epoch_ns, reason=reason)
        if hasattr(self, "logistics") and hasattr(self.logistics, "on_ship_destroyed"):
            self.logistics.on_ship_destroyed(ship_id, epoch_ns, reason, runtime=self.runtime)
        if hasattr(self, "companies"):
            self.companies.on_ship_destroyed(ship_id, epoch_ns, reason)
        if hasattr(self, "passengers"):
            self.passengers.on_ship_destroyed(ship_id, epoch_ns, reason)
        if hasattr(self, "phase_b") and hasattr(self.phase_b, "on_ship_destroyed"):
            for pbev in self.phase_b.on_ship_destroyed(ship_id, epoch_ns, reason):
                self.runtime._record_event(
                    kind=str(pbev.get("kind", "phase_b_ship_lost")),
                    priority=10,
                    entity_id=ship_id,
                    payload=pbev,
                )
        if hasattr(self, "crises"):
            killer_aid = None
            att_sid = None
            if hasattr(self.combat, "last_attacker_by_ship"):
                att_sid = getattr(self.combat, "last_attacker_by_ship", {}).get(ship_id)
                att_rec = self.runtime.registry.get(str(att_sid)) if att_sid else None
                if att_rec is not None and att_rec.owner_account_id:
                    killer_aid = str(att_rec.owner_account_id)
            if att_sid and hasattr(self, "atmosphere"):
                self.atmosphere.emit_payoff(
                    str(att_sid),
                    kind="COMBAT_DEBRIEF",
                    title=f"Target Destroyed · {str(ship_id).replace('_', '-').title()}",
                    subtitle=f"Kill confirmed ({reason}). Wreckage & salvage window open.",
                    metrics=[
                        {"label": "TARGET", "value": str(ship_id).replace("_", "-")},
                        {"label": "CAUSE", "value": str(reason).replace("_", " ").upper()},
                    ],
                    accent="amber",
                )
            for cev in self.crises.on_ship_destroyed(ship_id, killer_aid, int(epoch_ns)):
                if isinstance(cev, dict) and cev.get("ok"):
                    self.runtime._record_event(
                        kind="pu_sector_crisis_resolved",
                        priority=8,
                        entity_id=ship_id,
                        principal_id=killer_aid,
                        payload=cev,
                    )
        self.sync_ship_actors_from_nodes()

    def _on_comms_mutated(self, ship_id: str) -> None:
        rec = self.runtime.registry.get(ship_id)
        if rec is not None:
            rec.revision += 1
        self.runtime.revision += 1
        self._persist_or_defer()

    def _on_mining_mutated(self, ship_id: str) -> None:
        rec = self.runtime.registry.get(ship_id)
        if rec is not None:
            rec.revision += 1
        self.runtime.revision += 1
        self.sync_ship_actors_from_nodes([ship_id])
        self._persist_or_defer()

    def _on_charter_mutated(self, ship_id: str) -> None:
        rec = self.runtime.registry.get(ship_id)
        if rec is not None:
            rec.revision += 1
        self.runtime.revision += 1

    def rebind_runtime(self, new_rt: UniverseRuntime) -> None:
        """Atomically rebind world subsystems after admin outage recovery commit."""
        self.runtime = new_rt
        saved_auto = new_rt.config.get(AUTONOMY_CONFIG_KEY)
        if isinstance(saved_auto, dict):
            self.autonomy.restore_state(saved_auto)
        saved_srv = new_rt.config.get(SERVICES_CONFIG_KEY)
        if isinstance(saved_srv, dict):
            if "inventory" in saved_srv and hasattr(self.trade, "restore_state"):
                self.trade.restore_state(saved_srv)
            elif hasattr(self.trade, "restore_legacy_stocks"):
                self.trade.restore_legacy_stocks(saved_srv)
        saved_comms = new_rt.config.get(COMMS_CONFIG_KEY)
        if isinstance(saved_comms, dict):
            self.comms.restore_state(saved_comms)
        if hasattr(self, "logistics"):
            self.logistics.registry = new_rt.registry
            saved_log = new_rt.config.get(LOGISTICS_CONFIG_KEY)
            if isinstance(saved_log, dict):
                self.logistics.restore_state(saved_log)
        if hasattr(self, "combat"):
            self.combat.runtime = new_rt
            saved_cbt = new_rt.config.get(COMBAT_CONFIG_KEY)
            if isinstance(saved_cbt, dict):
                self.combat.restore_state(saved_cbt)
        if hasattr(self, "mining"):
            saved_min = new_rt.config.get(MINING_CONFIG_KEY)
            if isinstance(saved_min, dict):
                self.mining.restore_state(saved_min)
        if hasattr(self, "charters"):
            self.charters.runtime = new_rt
            saved_ch = new_rt.config.get(CHARTER_CONFIG_KEY)
            if isinstance(saved_ch, dict):
                self.charters.restore_state(saved_ch)
        if hasattr(self, "ambient_events"):
            self.ambient_events.world = self
            saved_ev = new_rt.config.get(EVENTS_CONFIG_KEY)
            if isinstance(saved_ev, dict):
                self.ambient_events.restore_state(saved_ev)
        if hasattr(self, "crises"):
            self.crises.world = self
            saved_cr = new_rt.config.get(CRISES_CONFIG_KEY)
            if isinstance(saved_cr, dict):
                self.crises.restore_state(saved_cr)
        if hasattr(self, "story_arcs"):
            self.story_arcs.world = self
            saved_sa = new_rt.config.get(STORY_ARCS_CONFIG_KEY)
            if isinstance(saved_sa, dict):
                self.story_arcs.restore_state(saved_sa)
        if hasattr(self, "career_opener"):
            self.career_opener.world = self
            saved_co = new_rt.config.get(CAREER_OPENER_CONFIG_KEY)
            if isinstance(saved_co, dict):
                self.career_opener.restore_state(saved_co)
        if hasattr(self, "crew_ops"):
            self.crew_ops.world = self
            saved_crew = new_rt.config.get(CREW_OPS_CONFIG_KEY)
            if isinstance(saved_crew, dict):
                self.crew_ops.restore_state(saved_crew)
        if hasattr(self, "companies"):
            self.companies.world = self
            saved_co = new_rt.config.get(COMPANY_CONFIG_KEY)
            if isinstance(saved_co, dict):
                self.companies.restore_state(saved_co)
        if hasattr(self, "passengers"):
            self.passengers.world = self
            saved_px = new_rt.config.get(PASSENGER_CONFIG_KEY)
            if isinstance(saved_px, dict):
                self.passengers.restore_state(saved_px)
        if hasattr(self, "phase_b"):
            self.phase_b.world = self
            saved_pb = new_rt.config.get(PHASE_B_CONFIG_KEY)
            if isinstance(saved_pb, dict):
                self.phase_b.restore_state(saved_pb)
        self._bind_callbacks()
        self.sync_ship_actors_from_nodes()

    def materialize_all_nodes(self, target_ns: int | None = None) -> list[dict[str, Any]]:
        """Ensure every non-destroyed hybrid ship node is caught up cleanly to `target_ns`."""
        t_ns = int(self.runtime.clock.sim_time_ns if target_ns is None else target_ns)
        behind = any(
            n.fidelity != "DESTROYED" and int(n.epoch_ns) < t_ns
            for n in self.scheduler.nodes.values()
        )
        if not behind:
            return []
        evs = advance_autonomy_with_scheduled_events(self.runtime, self.autonomy, t_ns, lazy_live_step=False)
        self.sync_ship_actors_from_nodes()
        return evs

    def sync_ship_actors_from_nodes(self, ship_ids: Any | None = None) -> None:
        """Mirror hybrid orbital state into UniverseRuntime ShipActors so snapshots stay authoritative."""
        items = (
            ((sid, self.scheduler.nodes[sid]) for sid in ship_ids if sid in self.scheduler.nodes)
            if ship_ids is not None
            else self.scheduler.nodes.items()
        )
        for sid, node in items:
            rec = self.runtime.registry.get(sid)
            if rec is None:
                continue
            rec.frame_id = node.frame_id
            rec.epoch_ns = int(node.epoch_ns)
            rec.fidelity = node.fidelity
            rec.drive_profile = str(node.profile.profile_id)
            if node.fidelity == "DESTROYED" or node.engineering.destroyed:
                rec.lifecycle = "DESTROYED"
                rec.destroyed_ns = int(node.epoch_ns)
                rec.destroy_reason = node.engineering.destroy_reason or rec.destroy_reason
            if rec.actor is not None:
                rec.actor.motion.position = tuple(node.position_m)
                rec.actor.motion.velocity = tuple(node.velocity_mps)
                rec.actor.motion.q = tuple(node.q_wxyz)
                rec.actor.systems.main_fuel_cap_kg = float(node.engineering.main_fuel_cap_kg)
                rec.actor.systems.rcs_fuel_cap_kg = float(node.engineering.rcs_fuel_cap_kg)
                rec.actor.systems.main_fuel_kg = float(node.engineering.main_fuel_kg)
                rec.actor.systems.rcs_fuel_kg = float(node.engineering.rcs_fuel_kg)
                rec.actor.systems.cargo_cap_kg = max(
                    float(getattr(rec.actor.systems, "cargo_cap_kg", 200.0)),
                    float(node.engineering.cargo_cap_kg),
                )
                rec.actor.systems.cargo_kg = float(node.engineering.cargo_mass_kg)
                rec.actor.systems.drive_temp_k = float(node.engineering.temp_k)
                rec.actor.systems.unlimited_rcs = False
                if not rec.actor.pilot.armed and rec.actor.assist.mode == "MANUAL" and node.fidelity != "POWERED":
                    rec.actor.delivered = 0.0
                if hasattr(rec.actor, "docking"):
                    rec.actor.docking.state = "HARD_LATCH" if node.fidelity == "DOCKED" else "FREE"

    def persist(self, *, clean_shutdown: bool = False, create_checkpoint: bool = True) -> dict[str, Any]:
        if self.store._before_save_hook is None:
            self._sync_config_into(self.runtime)
        return self.store.save_runtime(
            self.runtime,
            create_checkpoint=create_checkpoint,
            clean_shutdown=clean_shutdown,
        )

    def _has_live_60hz_work(self, _target_ns: int) -> bool:
        if self.runtime._disconnected_sessions:
            return True
        if self.combat.has_active_combat_work(int(self.runtime.clock.sim_time_ns)):
            return True
        for rec in self.runtime.registry._records.values():
            if rec.kind == "SHIP" and rec.lifecycle == "ACTIVE":
                a = rec.actor
                if isinstance(a, ShipActor) and (a.pilot.armed or a.assist.mode != "MANUAL" or a.salvos):
                    return True
        return False

    def _step_60hz_boundary_overlay(
        self,
        *,
        sync_actors: bool = True,
        step_logistics: bool = True,
    ) -> list[dict[str, Any]]:
        """Step UniverseRuntime watchdogs, disconnects, scheduled events, manual controls & encounters across 1/60s."""
        from .runtime import MANUAL_WATCHDOG_ACTIVE_TICKS, MANUAL_WATCHDOG_WALL_NS

        prev_ns = int(self.runtime.clock.sim_time_ns)
        next_tick = self.runtime.clock.tick_index + 1
        self.runtime.clock.advance_to_tick(next_tick)
        now_ns = int(self.runtime.clock.sim_time_ns)
        now_m = int(self.runtime.monotonic_ns_fn())
        emitted: list[dict[str, Any]] = []

        if self.runtime._disconnected_sessions:
            disc = set(self.runtime._disconnected_sessions)
            self.runtime._disconnected_sessions.clear()
            for s_id in list(self.runtime._online_ship_sessions.keys()):
                for ds in disc:
                    self.runtime.set_ship_session_online(s_id, ds, False)
            for rec in self.runtime.registry.active_ships():
                actor: ShipActor = rec.actor
                changed = False
                was_armed = bool(actor.pilot.armed)
                for sname, owner in list(actor.pilot.seats.items()):
                    if owner in disc:
                        actor.pilot.seats[sname] = None
                        offers_d = self.runtime.handoff_offers.get(rec.entity_id)
                        if isinstance(offers_d, dict) and sname in offers_d:
                            offers_d.pop(sname, None)
                            if not offers_d:
                                self.runtime.handoff_offers.pop(rec.entity_id, None)
                        changed = True
                        if sname == "helm":
                            actor.pilot.latch(next_tick, "disconnected")
                            actor.delivered = 0.0
                            actor.rcs_force = (0.0, 0.0, 0.0)
                            actor.assist.abort("disconnected")
                            clear_pu_assist_meta(actor)
                            self.runtime._manual_watchdogs.pop(rec.entity_id, None)
                            if was_armed:
                                self.autonomy.hard_cut(rec.entity_id, str(owner), reason="disconnected")
                if changed:
                    self.autonomy.enforce_offline_permissions(rec.entity_id)
                    rec.revision += 1
                    self.runtime.revision += 1
                    emitted.append(self.runtime._record_event(
                        kind="session_disconnected", priority=0, entity_id=rec.entity_id, payload={"sessions": sorted(disc)}
                    ))

        entities_map = self.runtime.registry._records
        for wd_sid, wd in list(self.runtime._manual_watchdogs.items()):
            rec = entities_map.get(wd_sid)
            if rec is None or rec.lifecycle != "ACTIVE":
                self.runtime._manual_watchdogs.pop(wd_sid, None)
                continue
            actor = rec.actor
            if isinstance(actor, ShipActor) and actor.pilot.armed and actor.assist.mode == "MANUAL":
                wall_elapsed = now_m - int(wd["last_mono_ns"])
                tick_elapsed = next_tick - int(wd["last_tick"])
                if wall_elapsed >= MANUAL_WATCHDOG_WALL_NS or tick_elapsed >= MANUAL_WATCHDOG_ACTIVE_TICKS:
                    why = "manual_wall_timeout" if wall_elapsed >= MANUAL_WATCHDOG_WALL_NS else "manual_tick_timeout"
                    actor.pilot.latch(next_tick, why)
                    actor.delivered = 0.0
                    self.runtime._manual_watchdogs.pop(rec.entity_id, None)
                    rec.revision += 1
                    self.runtime.revision += 1
                    emitted.append(self.runtime._record_event(
                        kind="manual_watchdog_expired",
                        priority=0,
                        entity_id=rec.entity_id,
                        payload={"reason": why, "wall_elapsed_ns": wall_elapsed, "tick_elapsed": tick_elapsed},
                    ))

        emitted.extend(apply_due_scheduled_events(self.runtime, self.scheduler, now_ns))

        # Collect only ships with active manual/assist control or residual telemetry in deterministic ID order
        ctrl_sids: list[str] = []
        for sid, node in self.scheduler.nodes.items():
            rec = entities_map.get(sid)
            actor = rec.actor if (rec is not None and isinstance(rec.actor, ShipActor)) else None
            if actor is None:
                continue
            if actor.pilot.owner is None and actor.assist.mode != "MANUAL":
                actor.assist.abort("ownerless_unapproved")
                clear_pu_assist_meta(actor)
            if node.fidelity == "DESTROYED":
                if actor.delivered != 0.0 or actor.requested != 0.0:
                    actor.requested = 0.0
                    actor.delivered = 0.0
                    actor.rcs_force = (0.0, 0.0, 0.0)
                continue
            if (actor.pilot.owner is not None and actor.assist.mode != "MANUAL") or (actor.pilot.armed and actor.assist.mode == "MANUAL"):
                ctrl_sids.append(sid)
            elif actor.delivered != 0.0 or actor.requested != 0.0 or actor.rcs_force != (0.0, 0.0, 0.0):
                actor.requested = 0.0
                actor.delivered = 0.0
                actor.rcs_force = (0.0, 0.0, 0.0)
        ctrl_sids.sort()

        # Capture pre-step states for manual/assist powered swept collision checking ONLY when controlled ships exist
        start_pos: dict[str, tuple[float, float, float]] = {}
        start_vel: dict[str, tuple[float, float, float]] = {}
        start_bodies: dict[str, str] = {}
        if ctrl_sids:
            for sid, node in self.scheduler.nodes.items():
                if node.fidelity not in ("DESTROYED", "DOCKED"):
                    start_pos[sid] = tuple(node.position_m)
                    start_vel[sid] = tuple(node.velocity_mps)
                    start_bodies[sid] = str(node.primary_body_id)

        # Apply manual pilot or local bridge assist main + RCS controls across [prev_ns, now_ns]
        manual_powered_ids: set[str] = set()
        rcs_prof = PROPULSION_PROFILES["rcs_hydrazine"]
        for sid in ctrl_sids:
            node = self.scheduler.nodes[sid]
            rec = entities_map.get(sid)
            actor = rec.actor  # guaranteed ShipActor from ctrl_sids filter above
            is_assist = actor.pilot.owner is not None and actor.assist.mode != "MANUAL"

            if is_assist:
                ast_orders = self.autonomy.get_standing_orders(sid)
                cd_until_ns = getattr(actor, "pu_assist_countdown_until_ns", None)
                cd_rem_s = max(0.0, (int(cd_until_ns) - int(node.epoch_ns)) / float(NS_PER_SECOND)) if cd_until_ns is not None else 0.0
                if cd_until_ns is not None and cd_rem_s <= 1e-3:
                    actor.pu_assist_countdown_until_ns = None
                    cd_rem_s = 0.0
                ast_cmd = compute_pu_local_assist(
                    mode=actor.assist.mode,
                    node=node,
                    catalogue=self.catalogue,
                    now_ns=int(node.epoch_ns),
                    target_id=actor.assist.target_id,
                    berth_id=getattr(actor, "pu_assist_berth_id", None),
                    hold_q_wxyz=getattr(actor, "pu_assist_hold_q", None),
                    scheduler_nodes=self.scheduler.nodes,
                    registry_records=self.runtime.registry._records,
                    mining=self.mining,
                    phase_b=getattr(self, "phase_b", None),
                    crew_g_band=str(ast_orders.get("crew_g_band", "COMFORT")),
                    max_crew_g=ast_orders.get("max_crew_g"),
                    countdown_remaining_s=cd_rem_s,
                    fallback_dir_bci=getattr(actor, "pu_assist_fallback_dir", None),
                    burned_once=bool(getattr(actor, "pu_assist_burned_once", False)),
                )
                if ast_cmd.abort_reason:
                    prev_m = actor.assist.mode
                    actor.assist.abort(ast_cmd.abort_reason)
                    clear_pu_assist_meta(actor)
                    actor.requested = 0.0
                    actor.delivered = 0.0
                    actor.rcs_force = (0.0, 0.0, 0.0)
                    emitted.append(self.runtime._record_event(
                        kind="assist_fault",
                        priority=10,
                        entity_id=sid,
                        payload={"mode": prev_m, "reason": ast_cmd.abort_reason},
                    ))
                    continue
                if actor.assist.mode == "HARD_FLIP_BURN" and ast_cmd.phase in ("HARD_BURN", "RCS_TRIM", "HOLD"):
                    actor.pu_assist_burned_once = True
                actor.assist.phase = ast_cmd.phase
                actor.assist.active_ticks += 1
                thr_in = clamp(float(ast_cmd.throttle), 0.0, 1.0)
                tr_vec = (float(ast_cmd.rcs_body[0]), float(ast_cmd.rcs_body[1]), float(ast_cmd.rcs_body[2]))
                body_rate = (float(ast_cmd.omega_body[0]), float(ast_cmd.omega_body[1]), float(ast_cmd.omega_body[2]))
                has_main = thr_in > 1e-6
                has_rcs = any(abs(c) > 1e-6 for c in tr_vec)
            else:
                wx, wy, wz = actor.pilot.rate
                tr_vec = (float(actor.pilot.translation[0]), float(actor.pilot.translation[1]), float(actor.pilot.translation[2]))
                thr_in = clamp(float(actor.pilot.throttle), 0.0, 1.0)
                has_main = thr_in > 1e-6
                has_rcs = any(abs(c) > 1e-6 for c in tr_vec)
                has_rate = any(abs(c) > 1e-6 for c in (wx, wy, wz))
                if has_main or has_rcs or has_rate:
                    ap_cur = self.autonomy.active_plan_for_ship(sid)
                    if ap_cur is not None and ap_cur.status in ("APPROVED", "QUEUED", "EXECUTING"):
                        self.autonomy.hard_cut(sid, actor.pilot.owner or "helm", reason="manual_control")
                    elif node.thrust_controller is not None:
                        node.thrust_controller = None
                body_rate = (wx * 0.5, wy * 0.5, wz * 0.5)

            actor.motion.omega_body = body_rate
            rot_speed = math.hypot(*body_rate)
            if rot_speed > 0.0:
                half_angle = rot_speed * DT * 0.5
                dq = (math.cos(half_angle), *scale(body_rate, math.sin(half_angle) / rot_speed))
                q_next = product(actor.motion.q, dq)
                actor.motion.q = scale(q_next, 1.0 / max(1e-12, math.hypot(*q_next)))
            node.q_wxyz = tuple(actor.motion.q)
            if has_main or has_rcs:
                if node.fidelity == "DOCKED":
                    self.scheduler.undock_ship(sid, node.epoch_ns, push_off_mps=0.1)
                    start_pos[sid] = tuple(node.position_m)
                    start_vel[sid] = tuple(node.velocity_mps)
                    start_bodies[sid] = str(node.primary_body_id)
                dt_s = (now_ns - int(node.epoch_ns)) / float(NS_PER_SECOND)
                if dt_s > 0.0:
                    f_max = node.profile.max_available_thrust_n(
                        available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
                        mass_kg=node.engineering.total_mass_kg,
                        thermal_derate=node.engineering.thermal_derate(),
                    )
                    thr_frac = thr_in if has_main else 0.0
                    req_main_f = thr_frac * f_max
                    main_dir_bci = rotate(actor.motion.q, (1.0, 0.0, 0.0))

                    rcs_mag = clamp(math.hypot(*tr_vec), 0.0, 1.0) if has_rcs else 0.0
                    req_rcs_f = rcs_mag * rcs_prof.max_thrust_n
                    rcs_dir_bci = rotate(actor.motion.q, normalize(tr_vec, fallback=(1.0, 0.0, 0.0)))

                    m0 = node.engineering.total_mass_kg
                    eng_out = advance_engineering_interval(
                        node.engineering,
                        dt_s,
                        requested_thrust_n=req_main_f,
                        profile=node.profile,
                        rcs_thrust_n=req_rcs_f,
                        external_heat_w=node.external_heat_w,
                        enforce_crew_g_limit=is_assist,
                    )
                    f_main_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
                    f_rcs_eff = (eng_out.consumed_rcs_fuel_kg * rcs_prof.exhaust_velocity_mps) / max(1e-12, dt_s)
                    f_vec_bci = add(scale(main_dir_bci, f_main_eff), scale(rcs_dir_bci, f_rcs_eff))
                    f_tot_eff = norm(f_vec_bci)
                    u_tot_dir = normalize(f_vec_bci, fallback=main_dir_bci)
                    mdot_tot = (eng_out.consumed_main_fuel_kg + eng_out.consumed_rcs_fuel_kg) / max(1e-12, dt_s)

                    def _man_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                        ag = multi_body_accel_bci(r, node.primary_body_id, int(node.epoch_ns) + int(round(t * NS_PER_SECOND)), self.catalogue)
                        if f_tot_eff <= 0.0:
                            return ag
                        return add(ag, scale(u_tot_dir, f_tot_eff / max(1.0, m0 - mdot_tot * t)))

                    rk = propagate_numeric_adaptive(
                        node.position_m, node.velocity_mps, 0.0, dt_s, _man_acc,
                        rtol=1e-10, atol_pos=1e-5, atol_vel=1e-8,
                    )
                    if not rk.ok or not check_non_relativistic(norm(rk.v)):
                        raise RuntimeError(f"manual_prop_failed:{sid}:{rk.reason}")
                    node.position_m = rk.r
                    node.velocity_mps = rk.v
                    node.epoch_ns = now_ns
                    node.fidelity = "POWERED" if f_tot_eff > 0.0 else "ACTIVE"
                    node.last_delivered_thrust_n = float(f_main_eff) if f_main_eff > 0.0 else 0.0
                    node.cumulative_analytic_err_m = 0.0
                    self.scheduler._apply_eng_events(node, now_ns, eng_out.events)
                    emitted.extend(eng_out.events)
                    actor.requested = float(thr_frac)
                    actor.available = 1.0 if (not node.engineering.thermal_tripped and node.engineering.main_fuel_kg > 1e-6) else 0.0
                    actor.delivered = float(
                        thr_frac
                        if (has_main and not node.engineering.thermal_tripped and f_main_eff > 0.0)
                        else 0.0
                    )
                    if has_rcs and f_rcs_eff > 0.0:
                        u_body = normalize(tr_vec, fallback=(1.0, 0.0, 0.0))
                        actor.rcs_force = scale(u_body, f_rcs_eff)
                    else:
                        actor.rcs_force = (0.0, 0.0, 0.0)
                manual_powered_ids.add(sid)
            else:
                node.last_delivered_thrust_n = 0.0
                actor.requested = 0.0
                actor.delivered = 0.0
                actor.rcs_force = (0.0, 0.0, 0.0)

        # Advance all remaining ships & plans in lockstep with full swept collision/encounter bracketing.
        # Use lazy_live_step when fleet > 16 so distant Sol NPCs do not starve the 60 Hz manual bridge loop (ADR-091).
        use_lazy_60hz = len(self.scheduler.nodes) > 16
        live_sids: set[str] | None = None
        if use_lazy_60hz:
            live_sids = set(manual_powered_ids)
            live_sids.update(self.runtime._manual_watchdogs.keys())
            live_sids.update(self.combat.c2_active_ship_ids())
            live_sids.update(self.combat.tether_active_ship_ids())
            for o_sid, sess_set in self.runtime._online_ship_sessions.items():
                if sess_set:
                    live_sids.add(o_sid)
        step_evs = self.autonomy.advance_universe_step(
            now_ns,
            ignore_ship_plans=manual_powered_ids,
            lazy_live_step=use_lazy_60hz,
            always_active_sids=live_sids,
        )
        if manual_powered_ids:
            p_hits = self.scheduler.sweep_powered_pairs(
                start_pos, start_vel, prev_ns, now_ns, manual_powered_ids, start_bodies=start_bodies
            )
            for h_ns, h_kind, ha, hb in p_hits:
                na = self.scheduler.nodes.get(ha)
                nb = self.scheduler.nodes.get(hb)
                if na and nb and na.fidelity != "DESTROYED" and nb.fidelity != "DESTROYED":
                    evs = self.scheduler.apply_pair_event(ha, hb, h_kind, h_ns)
                    step_evs.extend(evs)
                    for e in evs:
                        step_evs.extend(self.autonomy._post_pair_event_cleanup(e))
        record_scheduler_events_on_runtime(self.runtime, self.scheduler, step_evs)
        emitted.extend(step_evs)
        self.combat.advance_step(DT, now_ns)
        trade_evs = self.trade.advance_to(now_ns, runtime=self.runtime)
        for te in trade_evs:
            emitted.append(self.runtime._record_event(
                kind=str(te.get("kind", "trade_event")),
                priority=15,
                entity_id=te.get("ship_id") or te.get("contract_id"),
                payload=te,
            ))
        if step_logistics:
            self._batch_logistics_step = True
            try:
                self.logistics.advance_to(now_ns, runtime=self.runtime)
            finally:
                self._batch_logistics_step = False
        comms_evs = self.comms.advance_to(now_ns)
        for ce in comms_evs:
            emitted.append(self.runtime._record_event(
                kind="comms_delivered", priority=20, entity_id=ce.get("ship_id"), payload=ce
            ))
        if hasattr(self, "charters"):
            for che in self.charters.advance_to(now_ns):
                emitted.append(self.runtime._record_event(
                    kind=str(che.get("kind", "pu_charter_event")),
                    priority=20,
                    entity_id=che.get("ship_id"),
                    payload=che,
                ))
        if hasattr(self, "ambient_events"):
            for aev in self.ambient_events.advance_to(now_ns):
                emitted.append(self.runtime._record_event(
                    kind=str(aev.get("kind", "pu_ambient_event")),
                    priority=22,
                    entity_id=aev.get("ship_id"),
                    payload=aev,
                ))
        if hasattr(self, "crises"):
            for cev in self.crises.advance_to(now_ns):
                emitted.append(self.runtime._record_event(
                    kind=str(cev.get("kind", "pu_sector_crisis")),
                    priority=12,
                    entity_id=cev.get("station_id") or cev.get("body_id"),
                    payload=cev,
                ))

        if sync_actors:
            for sid in self.scheduler.nodes:
                rec = self.runtime.registry.get(sid)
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
        clk = self.runtime.clock
        if target_ns <= int(clk.sim_time_ns):
            return {"ok": True, "sim_time_ns": int(clk.sim_time_ns), "events": []}

        all_events: list[dict[str, Any]] = []
        if self._has_live_60hz_work(target_ns):
            steps = 0
            while (
                clk.next_tick_boundary_ns() <= target_ns
                and steps < max_60hz_steps
                and self._has_live_60hz_work(target_ns)
            ):
                all_events.extend(self._step_60hz_boundary_overlay(sync_actors=False, step_logistics=False))
                steps += 1
            now_ns = int(clk.sim_time_ns)
            if steps > 0:
                # Avoid running O(N_npc) logistics sweeps on every 8–16 ms live manual 60 Hz frame;
                # run staggered at >= 5 s while a human helm is actively armed (or 1 s otherwise).
                log_min_gap_ns = (5 * NS_PER_SECOND) if self.runtime._manual_watchdogs else NS_PER_SECOND
                if (now_ns - int(self.logistics.last_step_ns)) >= log_min_gap_ns or len(self.scheduler.nodes) <= 16:
                    self._batch_logistics_step = True
                    try:
                        self.logistics.advance_to(
                            now_ns,
                            runtime=self.runtime,
                            sync_all_nodes=(len(self.scheduler.nodes) <= 16),
                        )
                    finally:
                        self._batch_logistics_step = False
                for sid in self.scheduler.nodes:
                    rec = self.runtime.registry.get(sid)
                    if rec is not None:
                        rec.revision += 1
                self.sync_ship_actors_from_nodes()
                if offer_meals(self.passengers, now_ns):
                    self._on_passengers_mutated()
            if self._has_live_60hz_work(target_ns) or clk.next_tick_boundary_ns() > target_ns or steps >= max_60hz_steps:
                clk.subtick_rem_ns = (target_ns - now_ns) if (target_ns > now_ns and target_ns < clk.next_tick_boundary_ns()) else 0
                self._clock_clear_since_ns = None
                return {"ok": True, "sim_time_ns": now_ns, "steps": steps, "events": all_events}
            # Transient 60 Hz work (e.g. weapons_hot window) ended cleanly mid-interval; resume hybrid conic for the remainder.

        target_tick = (target_ns * 60) // NS_PER_SECOND
        commit_tick = max(clk.tick_index, target_tick)
        commit_ns = boundary_ns_for_tick(commit_tick)
        if commit_ns <= int(clk.sim_time_ns):
            clk.subtick_rem_ns = max(0, target_ns - int(clk.sim_time_ns))
            return {"ok": True, "sim_time_ns": int(clk.sim_time_ns), "events": []}

        prev_ns = int(clk.sim_time_ns)
        use_lazy = (commit_ns - prev_ns) <= 100_000_000 and len(self.scheduler.nodes) > 16
        always_active: set[str] | None = None
        touched: set[str] | None = None
        self._defer_persist_depth += 1
        step_succeeded = False
        try:
            if use_lazy:
                always_active = {
                    sid for sid, sess_set in self.runtime._online_ship_sessions.items() if sess_set
                }
                c2_sids = self.combat.c2_active_ship_ids()
                teth_sids = self.combat.tether_active_ship_ids()
                always_active.update(c2_sids)
                always_active.update(teth_sids)
                touched = set(c2_sids) | set(teth_sids)
            all_events.extend(
                advance_autonomy_with_scheduled_events(
                    self.runtime,
                    self.autonomy,
                    commit_ns,
                    lazy_live_step=use_lazy,
                    always_active_sids=always_active,
                    touched_out=touched,
                )
            )
            trade_evs = self.trade.advance_to(commit_ns, runtime=self.runtime)
            for te in trade_evs:
                all_events.append(self.runtime._record_event(
                    kind=str(te.get("kind", "trade_event")),
                    priority=15,
                    entity_id=te.get("ship_id") or te.get("contract_id"),
                    payload=te,
                ))
            if not use_lazy or ((commit_tick % 60) == 0):
                self._batch_logistics_step = True
                try:
                    self.logistics.advance_to(commit_ns, runtime=self.runtime, sync_all_nodes=(not use_lazy))
                finally:
                    self._batch_logistics_step = False
            comms_evs = self.comms.advance_to(commit_ns)
            for ce in comms_evs:
                all_events.append(self.runtime._record_event(
                    kind="comms_delivered", priority=20, entity_id=ce.get("ship_id"), payload=ce
                ))
            if hasattr(self, "charters"):
                for che in self.charters.advance_to(commit_ns):
                    all_events.append(self.runtime._record_event(
                        kind=str(che.get("kind", "pu_charter_event")),
                        priority=20,
                        entity_id=che.get("ship_id"),
                        payload=che,
                    ))
            if hasattr(self, "ambient_events"):
                for aev in self.ambient_events.advance_to(commit_ns):
                    all_events.append(self.runtime._record_event(
                        kind=str(aev.get("kind", "pu_ambient_event")),
                        priority=22,
                        entity_id=aev.get("ship_id"),
                        payload=aev,
                    ))
            if hasattr(self, "crises"):
                for cev in self.crises.advance_to(commit_ns):
                    all_events.append(self.runtime._record_event(
                        kind=str(cev.get("kind", "pu_sector_crisis")),
                        priority=12,
                        entity_id=cev.get("station_id") or cev.get("body_id"),
                        payload=cev,
                    ))
            if hasattr(self, "crew_ops") and (not use_lazy or ((commit_tick % 60) == 0)):
                for cro_ev in self.crew_ops.advance_to(commit_ns):
                    all_events.append(self.runtime._record_event(
                        kind=str(cro_ev.get("kind", "pu_crew_ops_event")),
                        priority=18,
                        entity_id=cro_ev.get("ship_id"),
                        payload=cro_ev,
                    ))
                    if cro_ev.get("kind") == "maintenance_order_completed":
                        self._persist_or_defer()
            if hasattr(self, "companies") and (not use_lazy or ((commit_tick % 60) == 0)):
                for co_ev in self.companies.advance_to(commit_ns):
                    all_events.append(self.runtime._record_event(
                        kind=str(co_ev.get("kind", "pu_company_event")),
                        priority=19,
                        entity_id=co_ev.get("ship_id") or co_ev.get("company_id"),
                        payload=co_ev,
                    ))
                    if co_ev.get("kind") == "company_route_leg_completed" and co_ev.get("ship_id") and hasattr(self, "atmosphere"):
                        self.atmosphere.emit_payoff(
                            str(co_ev["ship_id"]),
                            kind="ARRIVAL",
                            title="Company Route Leg Delivered",
                            subtitle=f"Delivered {float(co_ev.get('moved_kg', 0.0)):.0f} kg at {str(co_ev.get('dest_station_id', '')).replace('_', ' ').title()}.",
                            metrics=[
                                {"label": "CARGO", "value": f"{float(co_ev.get('moved_kg', 0.0)):.0f} kg"},
                                {"label": "RUNS", "value": str(int(co_ev.get("runs_completed", 1)))},
                            ],
                            accent="teal",
                            epoch_ns=commit_ns,
                        )
            if hasattr(self, "passengers") and (not use_lazy or ((commit_tick % 60) == 0)):
                for px_ev in self.passengers.advance_to(commit_ns):
                    all_events.append(self.runtime._record_event(
                        kind=str(px_ev.get("kind", "pu_passenger_event")),
                        priority=19,
                        entity_id=px_ev.get("ship_id") or px_ev.get("manifest_id"),
                        payload=px_ev,
                    ))
            if hasattr(self, "phase_b") and (not use_lazy or ((commit_tick % 10) == 0)):
                for pb_ev in self.phase_b.advance_to(commit_ns):
                    all_events.append(self.runtime._record_event(
                        kind=str(pb_ev.get("kind", "pu_phase_b_event")),
                        priority=19,
                        entity_id=pb_ev.get("ship_id") or pb_ev.get("run_id") or pb_ev.get("escort_id"),
                        payload=pb_ev,
                    ))
                    if hasattr(self, "atmosphere"):
                        if pb_ev.get("kind") == "race_finished" and pb_ev.get("ship_id"):
                            self.atmosphere.emit_payoff(
                                str(pb_ev["ship_id"]),
                                kind="PAYDAY",
                                title=f"Slingshot Race · {pb_ev.get('medal', 'FINISH')}",
                                subtitle=str(pb_ev.get("title", "Orbital Time Trial")),
                                metrics=[
                                    {"label": "TIME", "value": f"{float(pb_ev.get('elapsed_s', 0.0)):.1f} s"},
                                    {"label": "PRIZE", "value": f"+{float(pb_ev.get('payout_minor', 0)) / 100.0:.0f} Cr"},
                                ],
                                epoch_ns=commit_ns,
                            )
                        elif pb_ev.get("kind") == "escort_completed" and pb_ev.get("ship_id"):
                            self.atmosphere.emit_payoff(
                                str(pb_ev["ship_id"]),
                                kind="PAYDAY",
                                title="Convoy Escort Completed",
                                subtitle=str(pb_ev.get("title", "Convoy arrived safely")),
                                metrics=[
                                    {"label": "PAYOUT", "value": f"+{float(pb_ev.get('settled_minor', 0)) / 100.0:.0f} Cr"},
                                    {"label": "STANDING", "value": "+5"},
                                ],
                                epoch_ns=commit_ns,
                            )
            clk.advance_to_tick(commit_tick)
            now_ns = int(clk.sim_time_ns)
            if commit_ns > prev_ns:
                self.combat.advance_step((commit_ns - prev_ns) / float(NS_PER_SECOND), commit_ns)
            clk.subtick_rem_ns = (target_ns - now_ns) if (target_ns > now_ns and target_ns < clk.next_tick_boundary_ns()) else 0

            if touched is not None:
                self.sync_ship_actors_from_nodes(ship_ids=touched)
                for sid in touched:
                    rec = self.runtime.registry.get(sid)
                    if rec is not None:
                        rec.revision += 1
            else:
                self.sync_ship_actors_from_nodes()
                for sid in self.scheduler.nodes:
                    rec = self.runtime.registry.get(sid)
                    if rec is not None:
                        rec.revision += 1
            self._maybe_auto_stepdown_clock(all_events)
            self._check_clock_auto_restore(now_ns)
            self.runtime.revision += 1
            step_succeeded = True
        finally:
            self._defer_persist_depth -= 1
            if step_succeeded and self._defer_persist_depth == 0 and self._deferred_persist_dirty:
                if not self.store.read_only:
                    self.persist(clean_shutdown=False, create_checkpoint=False)
                self._deferred_persist_dirty = False
        return {"ok": True, "sim_time_ns": now_ns, "events": all_events}

    def _maybe_auto_stepdown_clock(self, step_events: list[dict[str, Any]]) -> None:
        """Auto-step shared clock back to 1x when high-speed time warp hits a player flip or < 25 km approach (ADR-093)."""
        clk = self.runtime.clock
        if clk.rate_num <= clk.rate_den:
            return
        cur_rate = float(clk.rate_num) / max(1.0, float(clk.rate_den))
        for ev in step_events:
            kind = str(ev.get("kind", ""))
            sid = str(ev.get("ship_id", ""))
            if not sid or sid.startswith("npc_"):
                continue
            if kind == "flip_burn_started" and cur_rate >= 64.0:
                clk.set_rate(1, 1, reason="auto_stepdown_flip_burn", update_requested=False)
                self.runtime._record_event(
                    kind="clock_auto_downgraded", priority=10, entity_id=sid,
                    payload={"to_rate": "1/1", "reason": "flip_burn_started"},
                )
                return
            if kind in ("hostile_encounter_engaged", "plan_held_thermal_limit", "plan_held_reserve_limit"):
                clk.set_rate(1, 1, reason=f"auto_stepdown_{kind}", update_requested=False)
                self.runtime._record_event(
                    kind="clock_auto_downgraded", priority=10, entity_id=sid,
                    payload={"to_rate": "1/1", "reason": kind},
                )
                return
        # Check close destination approach (< 25 km) during active Brachistochrone brake/rendezvous
        for sid, node in self.scheduler.nodes.items():
            if sid.startswith("npc_") or node.fidelity in ("DOCKED", "DESTROYED"):
                continue
            mp = self.autonomy.active_plan_for_ship(sid)
            if mp is None or mp.status != "EXECUTING":
                continue
            seq = int(mp.progress.sequence)
            if seq >= len(mp.candidate.stages):
                continue
            st = mp.candidate.stages[seq]
            st_mode = str(st.params.get("mode", "")) if st.params else ""
            if st_mode in ("brachistochrone_brake", "brachistochrone_rendezvous") and st.target_station_id in self.catalogue.stations:
                st_spec = self.catalogue.stations[str(st.target_station_id)]
                if st_spec.parent_body_id == node.primary_body_id:
                    sv_t = self.catalogue.station_state_bci(str(st.target_station_id), int(node.epoch_ns))
                    if norm(sub(node.position_m, sv_t.position_m)) <= 25_000.0:
                        clk.set_rate(1, 1, reason="auto_stepdown_approach_25km", update_requested=False)
                        self.runtime._record_event(
                            kind="clock_auto_downgraded", priority=10, entity_id=sid,
                            payload={"to_rate": "1/1", "reason": "approach_25km"},
                        )
                        return

    def _check_clock_auto_restore(self, now_ns: int) -> None:
        """Auto-restore shared clock to requested_rate after 30 sim-s clear of auto-stepdown hazards (PU-38)."""
        clk = self.runtime.clock
        if (
            clk.rate_num <= 0
            or clk.requested_rate_num <= clk.requested_rate_den
            or clk.effective_rate >= clk.requested_rate
        ):
            self._clock_clear_since_ns = None
            return
        last_reason = str(clk.rate_history[-1].get("reason", "")) if clk.rate_history else ""
        if not (last_reason.startswith("auto_stepdown") or last_reason.startswith("auto_downgrade")):
            self._clock_clear_since_ns = None
            return
        if self.runtime._manual_watchdogs:
            self._clock_clear_since_ns = None
            return
        undocked_players: list[HybridShipNode] = []
        for sid, node in self.scheduler.nodes.items():
            if sid.startswith("npc_") or node.fidelity == "DESTROYED":
                continue
            rec = self.runtime.registry.get(sid)
            actor = rec.actor if rec is not None else None
            if actor is not None:
                if actor.pilot.armed or actor.assist.mode != "MANUAL":
                    self._clock_clear_since_ns = None
                    return
                if actor.pilot.seats.get("helm") is not None and node.fidelity != "DOCKED":
                    self._clock_clear_since_ns = None
                    return
            if node.fidelity != "DOCKED":
                undocked_players.append(node)
                mp = self.autonomy.active_plan_for_ship(sid)
                if mp is not None and mp.status == "EXECUTING":
                    seq = int(mp.progress.sequence)
                    if seq < len(mp.candidate.stages):
                        st = mp.candidate.stages[seq]
                        st_mode = str(st.params.get("mode", "")) if st.params else ""
                        if "flip" in st_mode.lower() and clk.requested_rate >= 64.0:
                            self._clock_clear_since_ns = None
                            return
                        if st_mode in ("brachistochrone_brake", "brachistochrone_rendezvous") and st.target_station_id in self.catalogue.stations:
                            st_spec = self.catalogue.stations[str(st.target_station_id)]
                            if st_spec.parent_body_id == node.primary_body_id:
                                sv_t = self.catalogue.station_state_bci(str(st.target_station_id), int(node.epoch_ns))
                                if norm(sub(node.position_m, sv_t.position_m)) <= 25_000.0:
                                    self._clock_clear_since_ns = None
                                    return
        if undocked_players and self.combat.has_active_combat_work(now_ns):
            self._clock_clear_since_ns = None
            return
        if undocked_players:
            for pnode in undocked_players:
                for oid, other in self.scheduler.nodes.items():
                    if oid == pnode.ship_id or other.fidelity in ("DESTROYED", "DOCKED") or other.primary_body_id != pnode.primary_body_id:
                        continue
                    is_hostile = (
                        other.faction == "pallas_syndicate"
                        or other.faction in pnode.hostile_to
                        or pnode.faction in other.hostile_to
                        or pnode.ship_id in other.hostile_to
                    )
                    if is_hostile and norm(sub(other.position_m, pnode.position_m)) <= 35_000.0:
                        self._clock_clear_since_ns = None
                        return
        if self._clock_clear_since_ns is None:
            self._clock_clear_since_ns = int(now_ns)
            return
        if int(now_ns) - self._clock_clear_since_ns >= 30 * NS_PER_SECOND:
            clk.set_rate(clk.requested_rate_num, clk.requested_rate_den, reason="auto_restore_clear", update_requested=False)
            self.runtime._record_event(
                kind="clock_auto_restored",
                priority=10,
                entity_id=None,
                payload={"to_rate": f"{clk.rate_num}/{clk.rate_den}", "from_reason": last_reason},
            )
            self._clock_clear_since_ns = None

    def _advance_rendezvous_milestone(
        self,
        *,
        ship_id: str,
        principal_id: str,
        max_wall_s: float = 12.0,
    ) -> dict[str, Any]:
        """Deterministically advance real Newtonian RENDEZVOUS_TARGET flight to ON_STATION (PU-36, ZERO teleportation!)."""
        node = self.scheduler.nodes.get(str(ship_id))
        rec = self.runtime.registry.get(str(ship_id))
        if node is None or rec is None or rec.actor is None:
            return {"ok": False, "http_status": 404, "reason": "unknown_ship"}
        actor = rec.actor
        if actor.assist.mode != "RENDEZVOUS_TARGET" or not actor.assist.target_id:
            return {"ok": False, "http_status": 400, "reason": "no_active_rendezvous"}
        target_id = str(actor.assist.target_id)
        if self.runtime.lifecycle in ("READY", "PAUSED"):
            self.runtime.lifecycle = "RUNNING"

        t_wall0 = time.perf_counter()
        t_sim_start_ns = int(self.runtime.clock.sim_time_ns)
        max_sim_s = 7_200.0
        sim_cap_ns = t_sim_start_ns + int(round(max_sim_s * NS_PER_SECOND))
        rcs_prof = PROPULSION_PROFILES["rcs_hydrazine"]
        target_record = self.runtime.registry.get(target_id)
        ast_orders = self.autonomy.get_standing_orders(ship_id)

        reached = False
        stopped_early = False
        stop_reason = "completed"
        last_dist_m = math.inf
        last_vrel = 0.0
        step_counter = 0

        from .local_assist import _resolve_reference_target

        while int(self.runtime.clock.sim_time_ns) < sim_cap_ns:
            if (time.perf_counter() - t_wall0) >= float(max_wall_s):
                stopped_early = True
                stop_reason = "wall_budget_reached"
                break
            now_ns = int(self.runtime.clock.sim_time_ns)
            node.epoch_ns = now_ns
            # Keep moving target ships (bounties, allies, escort convoys) synchronized along their real orbits
            tracked_ship_id: str | None = None
            if target_id in self.scheduler.nodes:
                tracked_ship_id = target_id
            elif target_id.startswith("escort:") and hasattr(self, "phase_b"):
                esc_t = self.phase_b.escorts.get(target_id.split(":", 1)[1].strip())
                if esc_t is not None and esc_t.convoy_ship_id in self.scheduler.nodes:
                    tracked_ship_id = str(esc_t.convoy_ship_id)
            if tracked_ship_id and tracked_ship_id != ship_id:
                t_node = self.scheduler.nodes[tracked_ship_id]
                if int(t_node.epoch_ns) < now_ns and t_node.fidelity != "DESTROYED":
                    self.scheduler._advance_single_node(t_node, now_ns)
            if target_record is not None and target_record.kind == "WRECK":
                self.combat.advance_wreck_to(target_record, now_ns)
            ref = _resolve_reference_target(
                node,
                self.catalogue,
                now_ns,
                target_id=target_id,
                scheduler_nodes=self.scheduler.nodes,
                registry_records=self.runtime.registry._records,
                mining=self.mining,
                phase_b=getattr(self, "phase_b", None),
            )
            if ref is None or str(ref.get("target_id", "")) != target_id:
                actor.assist.abort("no_rendezvous_target")
                stopped_early = True
                stop_reason = "no_rendezvous_target"
                break
            last_dist_m = norm(sub(ref["position_m"], node.position_m))
            last_vrel = norm(sub(node.velocity_mps, ref["velocity_mps"]))

            ast_cmd = compute_pu_local_assist(
                mode="RENDEZVOUS_TARGET",
                node=node,
                catalogue=self.catalogue,
                now_ns=now_ns,
                target_id=target_id,
                scheduler_nodes=self.scheduler.nodes,
                registry_records=self.runtime.registry._records,
                mining=self.mining,
                phase_b=getattr(self, "phase_b", None),
                crew_g_band=str(ast_orders.get("crew_g_band", "COMFORT")),
                max_crew_g=ast_orders.get("max_crew_g"),
            )
            if ast_cmd.abort_reason:
                actor.assist.abort(ast_cmd.abort_reason)
                stopped_early = True
                stop_reason = str(ast_cmd.abort_reason)
                break
            actor.assist.phase = ast_cmd.phase
            if ast_cmd.phase == "ON_STATION":
                reached = True
                stop_reason = "rendezvous_on_station"
                break

            # Adaptive physical step size: 1.0 s far out, 0.25 s mid-range, exact 1/60 s close-in
            if last_dist_m > 12_000.0 and ast_cmd.phase in ("RENDEZVOUS_BURN", "RENDEZVOUS_BRAKE", "RENDEZVOUS_SLEW", "RENDEZVOUS_COAST"):
                dt_ticks = 60 if last_dist_m > 25_000.0 else 30
            elif last_dist_m > 1_500.0:
                dt_ticks = 15
            else:
                dt_ticks = 2
            dt_s = dt_ticks * DT

            # Apply physical attitude slew across dt_s
            wx, wy, wz = ast_cmd.omega_body
            rot_speed = math.hypot(wx, wy, wz)
            if rot_speed > 0.0:
                # Clamp single-step rotation angle to avoid overshoot during coarse steps
                ang_step = min(rot_speed * dt_s, 0.35)
                half_angle = ang_step * 0.5
                dq = (math.cos(half_angle), *scale((wx, wy, wz), math.sin(half_angle) / rot_speed))
                q_next = product(actor.motion.q, dq)
                actor.motion.q = scale(q_next, 1.0 / max(1e-12, math.hypot(*q_next)))
                node.q_wxyz = tuple(actor.motion.q)

            thr_in = clamp(float(ast_cmd.throttle), 0.0, 1.0)
            tr_vec = (float(ast_cmd.rcs_body[0]), float(ast_cmd.rcs_body[1]), float(ast_cmd.rcs_body[2]))
            has_main = thr_in > 1e-6
            has_rcs = any(abs(c) > 1e-6 for c in tr_vec)

            f_max = node.profile.max_available_thrust_n(
                available_power_w=max(0.0, node.engineering.reactor_power_w - node.engineering.hotel_load_w),
                mass_kg=node.engineering.total_mass_kg,
                thermal_derate=node.engineering.thermal_derate(),
            )
            req_main_f = (thr_in * f_max) if has_main else 0.0
            rcs_mag = clamp(math.hypot(*tr_vec), 0.0, 1.0) if has_rcs else 0.0
            req_rcs_f = rcs_mag * rcs_prof.max_thrust_n
            main_dir_bci = rotate(actor.motion.q, (1.0, 0.0, 0.0))
            rcs_dir_bci = rotate(actor.motion.q, normalize(tr_vec, fallback=(1.0, 0.0, 0.0)))

            m0 = node.engineering.total_mass_kg
            eng_out = advance_engineering_interval(
                node.engineering,
                dt_s,
                requested_thrust_n=req_main_f,
                profile=node.profile,
                rcs_thrust_n=req_rcs_f,
                external_heat_w=node.external_heat_w,
                enforce_crew_g_limit=True,
            )
            f_main_eff = eng_out.delivered_impulse_n_s / max(1e-12, dt_s)
            f_rcs_eff = (eng_out.consumed_rcs_fuel_kg * rcs_prof.exhaust_velocity_mps) / max(1e-12, dt_s)
            f_vec_bci = add(scale(main_dir_bci, f_main_eff), scale(rcs_dir_bci, f_rcs_eff))
            f_tot_eff = norm(f_vec_bci)
            u_tot_dir = normalize(f_vec_bci, fallback=main_dir_bci)
            mdot_tot = (eng_out.consumed_main_fuel_kg + eng_out.consumed_rcs_fuel_kg) / max(1e-12, dt_s)

            def _rv_acc(t: float, r: tuple[float, float, float], _v: tuple[float, float, float]) -> tuple[float, float, float]:
                ag = multi_body_accel_bci(r, node.primary_body_id, now_ns + int(round(t * NS_PER_SECOND)), self.catalogue)
                if f_tot_eff <= 0.0:
                    return ag
                m_t = max(node.engineering.dry_mass_kg, m0 - mdot_tot * t)
                return add(ag, scale(u_tot_dir, f_tot_eff / max(1.0, m_t)))

            rk = propagate_numeric_adaptive(
                node.position_m, node.velocity_mps, 0.0, dt_s, _rv_acc,
                rtol=1e-9, atol_pos=1e-4, atol_vel=1e-7,
            )
            if not rk.ok or not check_non_relativistic(norm(rk.v)):
                stopped_early = True
                stop_reason = "integrator_guard"
                break
            node.position_m = rk.r
            node.velocity_mps = rk.v
            next_tick = int(self.runtime.clock.tick_index) + dt_ticks
            self.runtime.clock.advance_to_tick(next_tick)
            next_ns = int(self.runtime.clock.sim_time_ns)
            node.epoch_ns = next_ns
            node.fidelity = "COAST_NUMERIC"
            node.last_delivered_thrust_n = f_main_eff
            step_counter += 1

            # Keep combat, comms, Phase-B race/escort & ambient events synchronized periodically during transit
            if (step_counter % 15) == 0:
                self.combat.advance_step(dt_s, next_ns)
                self.comms.advance_to(next_ns)
                if hasattr(self, "phase_b"):
                    for pb_ev in self.phase_b.advance_to(next_ns):
                        self.runtime._record_event(
                            kind=str(pb_ev.get("kind", "phase_b_event")),
                            priority=10,
                            entity_id=str(pb_ev.get("ship_id") or ship_id),
                            payload=pb_ev,
                        )
                if hasattr(self, "ambient_events"):
                    self.ambient_events.advance_to(next_ns)
                if node.engineering.thermal_tripped:
                    stopped_early = True
                    stop_reason = "thermal_tripped"
                    break

        # Re-anchor clock cleanly to 1x and materialize all remaining world entities to final epoch
        if self.runtime.clock.rate_num > self.runtime.clock.rate_den:
            self.runtime.clock.set_rate(1, 1, reason="advance_milestone:rendezvous", update_requested=False)
        self.runtime.clock.reanchor_now()
        final_ns = int(self.runtime.clock.sim_time_ns)
        if hasattr(self, "phase_b"):
            if final_ns <= int(self.phase_b.last_step_ns):
                self.runtime.clock.advance_to_tick(int(self.runtime.clock.tick_index) + 1)
                final_ns = int(self.runtime.clock.sim_time_ns)
                node.epoch_ns = final_ns
            for pb_ev in self.phase_b.advance_to(final_ns):
                self.runtime._record_event(
                    kind=str(pb_ev.get("kind", "phase_b_event")),
                    priority=10,
                    entity_id=str(pb_ev.get("ship_id") or ship_id),
                    payload=pb_ev,
                )
        if target_record is not None and target_record.kind == "WRECK":
            self.combat.advance_wreck_to(target_record, final_ns)
        self.materialize_all_nodes(final_ns)
        self.sync_ship_actors_from_nodes()
        if not self.store.read_only:
            self.persist(clean_shutdown=False, create_checkpoint=False)

        sim_adv_s = (final_ns - t_sim_start_ns) / float(NS_PER_SECOND)
        self.runtime._record_event(
            kind="milestone_advance_completed",
            priority=10,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={
                "milestone": "RENDEZVOUS",
                "target_id": target_id,
                "reached": reached,
                "stopped_early": stopped_early,
                "stop_reason": stop_reason,
                "sim_advanced_s": round(sim_adv_s, 2),
                "range_m": round(last_dist_m, 2) if math.isfinite(last_dist_m) else None,
            },
        )
        return {
            "ok": True,
            "milestone": "RENDEZVOUS",
            "ship_id": ship_id,
            "target_id": target_id,
            "reached": reached,
            "stopped_early": stopped_early,
            "stop_reason": stop_reason,
            "sim_advanced_s": round(sim_adv_s, 2),
            "range_m": round(last_dist_m, 2) if math.isfinite(last_dist_m) else None,
            "rel_speed_mps": round(last_vrel, 2),
            "assist_phase": actor.assist.phase,
            "clock": self.runtime.clock.snapshot_dict(),
        }

    def advance_to_milestone(
        self,
        *,
        ship_id: str,
        principal_id: str,
        milestone: str = "NEXT_FLIP",
        max_wall_s: float = 12.0,
    ) -> dict[str, Any]:
        """Event-bounded deterministic shared-clock advance to NEXT_FLIP | SOI_ENTRY | APPROACH_25KM (ADR-093).

        Strictly advances ALL ships, NPCs, economy & encounters through `advance_to()` (ZERO teleportation!),
        rejects with HTTP 409 if any manual helm is armed, and halts early on any encounter, hold, hail, or fault.
        """
        ms = str(milestone or "NEXT_FLIP").strip().upper()
        if ms not in ("NEXT_FLIP", "SOI_ENTRY", "APPROACH_25KM", "RENDEZVOUS"):
            return {"ok": False, "http_status": 400, "reason": f"invalid_milestone:{ms}"}
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "http_status": 404, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "http_status": 400, "reason": "ship_destroyed"}

        # Reject 409 if ANY player currently holds an armed manual helm watchdog
        for w_sid, wd in list(self.runtime._manual_watchdogs.items()):
            rec_w = self.runtime.registry.get(w_sid)
            if rec_w is not None and rec_w.actor is not None and rec_w.actor.pilot.armed:
                return {
                    "ok": False,
                    "http_status": 409,
                    "reason": "other_player_active",
                    "active_ship_id": w_sid,
                    "active_session": wd.get("session"),
                }

        if ms == "RENDEZVOUS":
            return self._advance_rendezvous_milestone(
                ship_id=str(ship_id),
                principal_id=str(principal_id),
                max_wall_s=float(max_wall_s),
            )

        mp = self.autonomy.active_plan_for_ship(ship_id)
        if mp is None or mp.status not in ("APPROVED", "QUEUED", "EXECUTING"):
            return {"ok": False, "http_status": 400, "reason": "no_active_plan"}

        # Pre-check whether NEXT_FLIP is even ahead in this plan
        if ms == "NEXT_FLIP":
            has_future_flip = any(
                int(s.sequence) >= int(mp.progress.sequence)
                and str((s.params or {}).get("mode", "")) == "brachistochrone_flip"
                for s in mp.candidate.stages
            )
            if not has_future_flip:
                return {"ok": False, "http_status": 400, "reason": "no_upcoming_flip_stage"}

        start_body = str(node.primary_body_id)
        dest_station_id = mp.candidate.dest_station_id
        dest_body_id = str(mp.candidate.dest_body_id or node.primary_body_id)
        if dest_station_id and dest_station_id in self.catalogue.stations:
            dest_body_id = str(self.catalogue.stations[dest_station_id].parent_body_id)
        r_soi_dest = compute_laplace_soi_m(self.catalogue, dest_body_id)
        r_hill_dest = compute_hill_radius_m(self.catalogue, dest_body_id)

        def _dist_to_dest_body_m() -> float:
            if dest_body_id not in self.catalogue.bodies:
                return math.inf
            if node.primary_body_id == dest_body_id:
                return norm(node.position_m)
            sv_db = self.catalogue.frames.transform(
                StateVector(node.frame_id, int(node.epoch_ns), node.position_m, node.velocity_mps),
                f"BCI:{dest_body_id}",
            )
            return norm(sv_db.position_m)

        if ms == "SOI_ENTRY":
            if dest_body_id == self.catalogue.root_body_id or (start_body == dest_body_id and _dist_to_dest_body_m() <= r_soi_dest):
                return {
                    "ok": False,
                    "http_status": 400,
                    "reason": "already_in_destination_soi",
                    "dest_body_id": dest_body_id,
                    "laplace_soi_m": round(r_soi_dest, 2) if math.isfinite(r_soi_dest) else None,
                }

        if self.runtime.lifecycle in ("READY", "PAUSED"):
            self.runtime.lifecycle = "RUNNING"

        t_wall0 = time.perf_counter()
        t_sim_start_ns = int(self.runtime.clock.sim_time_ns)
        max_sim_advance_s = min(60.0 * 86_400.0, max(7_200.0, (mp.candidate.arrival_epoch_ns - t_sim_start_ns) / float(NS_PER_SECOND) * 1.5 + 3_600.0))
        sim_cap_ns = t_sim_start_ns + int(round(max_sim_advance_s * NS_PER_SECOND))

        reached = False
        stopped_early = False
        stop_reason = "completed"
        collected_events: list[dict[str, Any]] = []
        interrupt_kinds = frozenset({
            "hostile_encounter_engaged",
            "swept_collision",
            "surface_impact",
            "entity_destroyed",
            "plan_held_thermal_limit",
            "plan_held_reserve_limit",
            "plan_held_hostile_encounter",
            "plan_held_offline_not_allowed",
            "plan_dock_rejected",
        })

        def _dist_to_dest_m() -> float:
            if dest_station_id and dest_station_id in self.catalogue.stations:
                st_spec = self.catalogue.stations[dest_station_id]
                if st_spec.parent_body_id == node.primary_body_id:
                    sv_t = self.catalogue.station_state_bci(dest_station_id, int(node.epoch_ns))
                    return norm(sub(node.position_m, sv_t.position_m))
            if node.primary_body_id == dest_body_id and dest_body_id in self.catalogue.bodies:
                b_spec = self.catalogue.bodies[dest_body_id]
                return max(0.0, norm(node.position_m) - b_spec.radius_m * 1.5)
            return math.inf

        while int(self.runtime.clock.sim_time_ns) < sim_cap_ns:
            if (time.perf_counter() - t_wall0) >= float(max_wall_s):
                stopped_early = True
                stop_reason = "wall_budget_reached"
                break

            now_ns = int(self.runtime.clock.sim_time_ns)
            # Determine adaptive slice size without overshooting flip or approach
            slice_s = 300.0
            if ms == "NEXT_FLIP":
                flip_ns = mp.candidate.flip_epoch_ns
                if flip_ns is not None and flip_ns > now_ns:
                    rem_flip_s = (flip_ns - now_ns) / float(NS_PER_SECOND)
                    if rem_flip_s > 7_200.0:
                        slice_s = 1_800.0
                    elif rem_flip_s > 600.0:
                        slice_s = 300.0
                    elif rem_flip_s > 60.0:
                        slice_s = 30.0
                    else:
                        slice_s = max(5.0, rem_flip_s + 5.0)
                else:
                    slice_s = 15.0
            elif ms == "SOI_ENTRY":
                d_body_now = _dist_to_dest_body_m()
                if math.isfinite(r_soi_dest) and d_body_now <= r_soi_dest * 1.6:
                    slice_s = 60.0
                elif math.isfinite(r_soi_dest) and d_body_now <= r_soi_dest * 4.0:
                    slice_s = 300.0
                else:
                    slice_s = 1_800.0 if node.primary_body_id == self.catalogue.root_body_id else 300.0
            else:  # APPROACH_25KM
                d_now = _dist_to_dest_m()
                if node.primary_body_id == self.catalogue.root_body_id:
                    slice_s = 1_800.0
                elif d_now > 500_000.0:
                    slice_s = 180.0
                elif d_now > 80_000.0:
                    slice_s = 30.0
                else:
                    slice_s = 10.0

            next_ns = min(sim_cap_ns, now_ns + max(NS_PER_SECOND, int(round(slice_s * NS_PER_SECOND))))
            step_res = self.advance_to(next_ns)
            evs = list(step_res.get("events") or ())
            collected_events.extend(evs)

            # 1. Check immediate safety / encounter / comms interrupts
            interrupted = False
            for ev in evs:
                ek = str(ev.get("kind", ""))
                esid = str(ev.get("ship_id") or ev.get("entity_id") or "")
                eships = ev.get("ships") or ()
                involves_me = (esid == ship_id) or (ship_id in eships)
                if ek in interrupt_kinds and (involves_me or not esid):
                    stopped_early = True
                    stop_reason = ek
                    interrupted = True
                    break
                if ek == "comms_delivered" and esid == ship_id:
                    stopped_early = True
                    stop_reason = "comms_hail_received"
                    interrupted = True
                    break
            if interrupted:
                break

            # 2. Check plan status terminal / hold transitions
            if mp.status == "HOLDING":
                stopped_early = True
                stop_reason = str(mp.progress.suspended_reason or "plan_holding")
                break
            if mp.status == "FAILED":
                stopped_early = True
                stop_reason = str(mp.progress.suspended_reason or "plan_failed")
                break
            if mp.status == "COMPLETED":
                reached = (ms == "APPROACH_25KM")
                stopped_early = not reached
                stop_reason = "plan_completed"
                break

            # 3. Check target milestone reached!
            if ms == "NEXT_FLIP":
                cur_seq = int(mp.progress.sequence)
                cur_mode = (
                    str((mp.candidate.stages[cur_seq].params or {}).get("mode", ""))
                    if cur_seq < len(mp.candidate.stages)
                    else ""
                )
                if any(str(e.get("kind")) == "flip_burn_started" and str(e.get("ship_id", "")) == ship_id for e in evs) or cur_mode in ("brachistochrone_flip", "brachistochrone_brake"):
                    reached = True
                    stop_reason = "flip_reached"
                    break
            elif ms == "SOI_ENTRY":
                # Trigger ONLY upon actually entering the destination body's Laplace SOI (never on departure into sol!)
                d_dest_body = _dist_to_dest_body_m()
                if math.isfinite(r_soi_dest) and d_dest_body <= r_soi_dest:
                    if str(node.primary_body_id) != dest_body_id:
                        rep_soi = self.scheduler.reparent_node(node, dest_body_id, reason="laplace_soi_entry")
                        if rep_soi is not None:
                            collected_events.append(rep_soi)
                    reached = True
                    stop_reason = f"soi_entered:{dest_body_id}"
                    break
            elif ms == "APPROACH_25KM":
                if _dist_to_dest_m() <= 25_000.0:
                    reached = True
                    stop_reason = "approach_25km_reached"
                    break

        # Return shared clock cleanly to 1x so player takes over smoothly without time-warp overshoot
        if self.runtime.clock.rate_num > self.runtime.clock.rate_den:
            self.runtime.clock.set_rate(1, 1, reason=f"advance_milestone:{ms.lower()}", update_requested=False)
        self.runtime.clock.reanchor_now()
        self.materialize_all_nodes(int(self.runtime.clock.sim_time_ns))
        if not self.store.read_only:
            self.persist(clean_shutdown=False, create_checkpoint=False)

        sim_adv_s = (int(self.runtime.clock.sim_time_ns) - t_sim_start_ns) / float(NS_PER_SECOND)
        self.runtime._record_event(
            kind="milestone_advance_completed",
            priority=10,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={
                "milestone": ms,
                "reached": reached,
                "stopped_early": stopped_early,
                "stop_reason": stop_reason,
                "sim_advanced_s": round(sim_adv_s, 2),
            },
        )
        dist_dest_final = _dist_to_dest_body_m()
        out_ms: dict[str, Any] = {
            "ok": True,
            "ship_id": ship_id,
            "milestone": ms,
            "reached": bool(reached),
            "stopped_early": bool(stopped_early),
            "stop_reason": stop_reason,
            "sim_advanced_s": round(sim_adv_s, 2),
            "sim_time_ns": str(self.runtime.clock.sim_time_ns),
            "primary_body_id": node.primary_body_id,
            "dest_body_id": dest_body_id,
            "fidelity": node.fidelity,
            "plan_status": mp.status,
            "clock": self.runtime.clock.snapshot_dict(),
            "event_count": len(collected_events),
        }
        if ms == "SOI_ENTRY":
            out_ms["soi_boundary_kind"] = "laplace_soi"
            out_ms["dest_distance_m"] = round(dist_dest_final, 2) if math.isfinite(dist_dest_final) else None
            out_ms["laplace_soi_m"] = round(r_soi_dest, 2) if math.isfinite(r_soi_dest) else None
            out_ms["hill_radius_m"] = round(r_hill_dest, 2) if math.isfinite(r_hill_dest) else None
        return out_ms

    def advance_by_seconds(self, dt_s: float) -> dict[str, Any]:
        """Advance shared logical universe clock & all orbital/autonomous ships retaining sub-tick remainder."""
        dt_ns = int(round(float(dt_s) * NS_PER_SECOND))
        if dt_ns <= 0:
            return {"ok": True, "sim_time_ns": int(self.runtime.clock.sim_time_ns), "events": []}
        clk = self.runtime.clock
        total_ns = dt_ns + int(clk.subtick_rem_ns)
        target_ns = int(clk.sim_time_ns) + total_ns
        steps_budget = max(60, (total_ns * 60) // NS_PER_SECOND + 4)
        return self.advance_to(target_ns, max_60hz_steps=steps_budget)

    def close(self, *, clean_shutdown: bool = True) -> None:
        try:
            self.persist(clean_shutdown=clean_shutdown, create_checkpoint=True)
        finally:
            self.store.close()

    def spawn_player_ship(
        self,
        *,
        ship_id: str | None = None,
        hull_id: str = "corvette_escort",
        station_id: str = "ceres_low_depot",
        berth_id: str | None = None,
        drive_profile: str | None = None,
        loadout_id: str = "standard",
        owner_account_id: str = "acc_captain",
        grant_accounts: list[str] | None = None,
        admin_principal_id: str = "acc_admin",
        persist_now: bool = True,
    ) -> dict[str, Any]:
        """Admin-only live spawn of a new player-controllable ship docked at any public station (PU-20)."""
        if self.store.read_only:
            return {"ok": False, "http_status": 403, "reason": "store_is_read_only"}
        use_hull = str(hull_id or "corvette_escort").strip().lower()
        if not is_valid_hull(use_hull):
            return {"ok": False, "http_status": 400, "reason": f"unknown_hull:{use_hull}", "allowed_hulls": list(list_all_hulls())}
        hull_doc = load_hull(use_hull)
        use_st_default, _, _ = _resolve_starter_station_and_berth(self.catalogue)
        sid_st = str(station_id or use_st_default).strip()
        if sid_st not in self.catalogue.stations and not station_id:
            sid_st = use_st_default
        if sid_st not in self.catalogue.stations:
            return {"ok": False, "http_status": 400, "reason": f"unknown_station:{sid_st}"}
        st_spec = self.catalogue.stations[sid_st]
        if not st_spec.ports:
            return {"ok": False, "http_status": 400, "reason": f"station_has_no_berths:{sid_st}"}

        # Choose requested berth or first unoccupied berth at station
        bid_use = str(berth_id or "").strip()
        valid_berths = [p.berth_id for p in st_spec.ports]
        if bid_use:
            if bid_use not in valid_berths:
                return {"ok": False, "http_status": 400, "reason": f"unknown_berth:{bid_use}", "berths": valid_berths}
        else:
            occupied = {
                str(n.docked_berth_id)
                for n in self.scheduler.nodes.values()
                if n.fidelity == "DOCKED" and n.docked_station_id == sid_st and n.docked_berth_id
            }
            bid_use = next((b for b in valid_berths if b not in occupied), valid_berths[0])

        default_drv = str(hull_doc.get("engine_profile_id") or "epstein_torch").strip()
        use_drive = str(drive_profile or default_drv or "epstein_torch").strip()
        if not is_valid_propulsion_profile(use_drive):
            return {"ok": False, "http_status": 400, "reason": f"unknown_propulsion_profile:{use_drive}"}

        # Generate clean ship_id if omitted
        raw_sid = str(ship_id or "").strip()
        if not raw_sid:
            prefix = {
                "lab_courier": "hesper",
                "corvette_escort": "meridian",
                "kestrel_recon": "kestrel",
                "morrigan_patrol": "morrigan",
                "heavy_tug": "tug",
                "bastion_gunship": "bastion",
            }.get(use_hull, use_hull[:18])
            idx = 2
            while f"{prefix}_{idx:02d}" in self.scheduler.nodes or self.runtime.registry.get(f"{prefix}_{idx:02d}") is not None:
                idx += 1
            raw_sid = f"{prefix}_{idx:02d}"
        if raw_sid in self.scheduler.nodes or self.runtime.registry.get(raw_sid) is not None:
            return {"ok": False, "http_status": 409, "reason": f"ship_already_exists:{raw_sid}"}
        if raw_sid.startswith("npc_"):
            return {"ok": False, "http_status": 400, "reason": "player_ship_id_cannot_start_with_npc"}

        # Ensure owner account is active; fallback to acc_captain
        owner_aid = str(owner_account_id or "acc_captain").strip()
        if self.auth.get_account(owner_aid) is None:
            owner_aid = "acc_captain"

        now_ns = int(self.runtime.clock.sim_time_ns)
        port_st = self.catalogue.port_state_bci(sid_st, bid_use, now_ns)
        frame_id = f"BCI:{st_spec.parent_body_id}"
        drive_specs = starter_engineering_specs_for_drive(use_drive, hull_spec=hull_doc)
        self.runtime.spawn_ship(
            raw_sid,
            use_hull,
            owner_account_id=owner_aid,
            position_m=list(port_st.position_m),
            velocity_mps=list(port_st.velocity_mps),
            frame_id=frame_id,
            loadout_id=str(loadout_id or "standard").strip().lower(),
            drive_profile=use_drive,
        )
        # Ensure ship row exists in SQLite BEFORE creating crew grants (FK safety)
        self.store.save_runtime(self.runtime, create_checkpoint=False, clean_shutdown=False)

        node = HybridShipNode(
            ship_id=raw_sid,
            primary_body_id=st_spec.parent_body_id,
            epoch_ns=now_ns,
            position_m=port_st.position_m,
            velocity_mps=port_st.velocity_mps,
            fidelity="DOCKED",
            docked_station_id=sid_st,
            docked_berth_id=bid_use,
            profile=get_propulsion_profile(use_drive),
            engineering=ShipEngineeringState(**drive_specs),
        )
        self.scheduler.add_node(node)
        self.trade.ensure_wallet(self.trade.account_wallet_id(owner_aid), owner_account_id=owner_aid, initial_minor=2_500_000)

        # Grant controllable roles to standard crew/co-op accounts so every player sees it in their dropdown!
        target_grants = list(grant_accounts) if grant_accounts is not None else ["acc_captain", "acc_crew", "acc_pilot2"]
        granted_list: list[str] = []
        for g_aid in target_grants:
            aid_s = str(g_aid or "").strip()
            if not aid_s or aid_s == owner_aid:
                continue
            if self.auth.get_account(aid_s) is None:
                continue
            if aid_s == "acc_captain":
                self.auth.grant_ship_role(owner_aid, raw_sid, aid_s, "CAPTAIN")
                granted_list.append(f"{aid_s}:CAPTAIN")
            else:
                self.auth.grant_ship_role(owner_aid, raw_sid, aid_s, "HELM")
                self.auth.grant_ship_role(owner_aid, raw_sid, aid_s, "ENGINEERING")
                granted_list.append(f"{aid_s}:HELM+ENG")

        self.sync_ship_actors_from_nodes(ship_ids={raw_sid})
        self.runtime._record_event(
            kind="player_ship_spawned",
            priority=10,
            entity_id=raw_sid,
            principal_id=admin_principal_id,
            payload={
                "ship_id": raw_sid,
                "hull_id": use_hull,
                "station_id": sid_st,
                "berth_id": bid_use,
                "drive_profile": use_drive,
                "owner_account_id": owner_aid,
            },
        )
        if persist_now:
            self.persist(clean_shutdown=False, create_checkpoint=False)
        return {
            "ok": True,
            "ship_id": raw_sid,
            "hull_id": use_hull,
            "station_id": sid_st,
            "berth_id": bid_use,
            "drive_profile": use_drive,
            "owner_account_id": owner_aid,
            "main_fuel_kg": round(node.engineering.main_fuel_kg, 2),
            "main_fuel_cap_kg": round(node.engineering.main_fuel_cap_kg, 2),
            "granted": granted_list,
        }

    def ensure_starter_fleet(
        self,
        *,
        player_ships: int = 3,
        drive_profile: str | None = None,
        admin_principal_id: str = "acc_admin",
    ) -> dict[str, Any]:
        """Ensure multi-ship starter fleet (meridian_02, kestrel_03) & acc_pilot2 exist on an existing DB without wiping."""
        want_n = max(1, min(6, int(player_ships)))
        use_drv = str(drive_profile or "epstein_torch").strip()
        if not is_valid_propulsion_profile(use_drv):
            use_drv = "epstein_torch"
        issued_accounts: dict[str, Any] = {}
        if want_n >= 2 and self.auth.get_account("acc_pilot2") is None:
            inv = self.auth.create_invitation(
                admin_principal_id if admin_principal_id in self.runtime.admins else "acc_admin",
                target_role="MEMBER",
            )
            p2 = self.auth.redeem_invitation(inv["invite_code"], account_id="acc_pilot2", display_name="Wing Pilot 2")
            issued_accounts["pilot2"] = {"account_id": p2["account_id"], "token": p2["token"]}
            self.trade.ensure_wallet("wallet_acct_acc_pilot2", owner_account_id="acc_pilot2", initial_minor=2_500_000)
            if "hesper_01" in self.scheduler.nodes:
                self.auth.grant_ship_role("acc_captain", "hesper_01", "acc_pilot2", "HELM")
                self.auth.grant_ship_role("acc_captain", "hesper_01", "acc_pilot2", "ENGINEERING")
        spawned: list[dict[str, Any]] = []
        extra_needed = max(0, want_n - 1)
        for idx_ex, (sid, hull, st_id, b_id, owner_id) in enumerate(STARTER_EXTRA_PLAYER_SHIPS[:extra_needed]):
            if sid in self.scheduler.nodes:
                continue
            if st_id not in self.catalogue.stations:
                st_id, b_id = _fallback_extra_ship_slot(self.catalogue, idx_ex)
            res = self.spawn_player_ship(
                ship_id=sid,
                hull_id=hull,
                station_id=st_id,
                berth_id=b_id,
                drive_profile=use_drv,
                owner_account_id=owner_id,
                admin_principal_id=admin_principal_id,
                persist_now=False,
            )
            if res.get("ok"):
                spawned.append(res)
        if spawned or issued_accounts:
            self.persist(clean_shutdown=False, create_checkpoint=False)
        player_ids = [
            s for s in sorted(self.scheduler.nodes.keys())
            if not s.startswith("npc_") and self.scheduler.nodes[s].fidelity != "DESTROYED"
        ]
        return {
            "ok": True,
            "spawned": spawned,
            "issued_accounts": issued_accounts,
            "player_ships": player_ids,
        }

    def wipe_and_reinitialize(
        self,
        *,
        catalogue_version: str | None = None,
        npc_count: int | None = None,
        seed: int | None = None,
        starter_drive: str | None = None,
        player_ships: int = 1,
        preserve_credentials: bool = True,
        create_backup: bool = True,
        admin_principal_id: str = "acc_admin",
        content_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        """Admin-only UAT server wipe: online backup, wipe persisted tables, respawn fresh docked universe (ADR-091)."""
        if self.store.read_only:
            raise PermissionError("store_is_read_only")
        uid = self.runtime.universe_id
        target_seed = int(self.runtime.seed if seed is None else seed)
        cur_hesper = self.scheduler.nodes.get("hesper_01")
        if starter_drive is not None and str(starter_drive).strip():
            use_drive = str(starter_drive).strip()
            if not is_valid_propulsion_profile(use_drive):
                return {"ok": False, "reason": f"unknown_propulsion_profile:{use_drive}"}
        elif cur_hesper is not None and is_valid_propulsion_profile(cur_hesper.profile.profile_id):
            use_drive = str(cur_hesper.profile.profile_id)
        else:
            use_drive = "ceres_courier_ntr"
        if catalogue_version is None or not str(catalogue_version).strip():
            cat_ver = self.catalogue.version
        else:
            raw_cat = str(catalogue_version).strip().lower()
            if raw_cat == "sol":
                cat_ver = CATALOGUE_VERSION_SOL
            elif raw_cat == "ceres":
                cat_ver = CATALOGUE_VERSION_CERES
            else:
                cat_ver = str(catalogue_version).strip()
        if npc_count is None or int(npc_count) < 0:
            if cat_ver == CATALOGUE_VERSION_SOL:
                target_npcs = 105
            elif cat_ver == CATALOGUE_VERSION_CERES:
                target_npcs = 0
            else:
                target_npcs = 16
        else:
            target_npcs = max(0, int(npc_count))

        backup_path_str: str | None = None
        if create_backup:
            ts_tag = default_utc_iso().replace(":", "").replace("-", "").replace("Z", "Z")
            bak_path = self.store.db_path.parent / f"{self.store.db_path.stem}.pre_wipe_{ts_tag}.db"
            self.persist(clean_shutdown=False, create_checkpoint=False)
            self.store.backup_to(bak_path)
            backup_path_str = str(bak_path)

        # Wipe persisted rows atomically while keeping existing account tokens when preserve_credentials=True
        preserved_memberships = self.store.reset_universe_data(uid, preserve_memberships=preserve_credentials)

        use_cdir = content_dir if content_dir is not None else getattr(self, "content_dir", None)
        cat_params = build_catalogue_params(version=cat_ver, content_dir=use_cdir)
        cfg = {CATALOGUE_PARAMS_KEY: cat_params}
        cat = resolve_catalogue_from_config(cfg)
        cat_params["pinned_hash"] = cat.catalogue_hash

        custom_title = (cat_params.get("custom_manifest") or {}).get("title") if isinstance(cat_params.get("custom_manifest"), dict) else None
        rt_name = (
            str(custom_title)
            if custom_title
            else ("Sol Persistent Universe" if cat.version == CATALOGUE_VERSION_SOL else "Ceres Orbital Persistent Sector")
        )
        rt = UniverseRuntime.create(
            uid,
            name=rt_name,
            seed=target_seed,
            catalogue_hash=cat.catalogue_hash,
            config={CATALOGUE_PARAMS_KEY: cat_params},
        )
        # Clear hooks briefly while saving clean skeleton runtime before restoring memberships/grants
        self.store._before_save_hook = None
        self.store._in_tx_save_hook = None
        self.store._post_commit_save_hook = None
        self.store._rollback_save_hook = None
        self.store.save_runtime(rt, create_checkpoint=False, generation=1, clean_shutdown=False)

        auth = AuthService(self.store, rt)
        issued_tokens: dict[str, Any] = {}
        if preserve_credentials and preserved_memberships:
            self.store.conn.execute("BEGIN IMMEDIATE")
            try:
                for m in preserved_memberships:
                    self.store.conn.execute(
                        "INSERT INTO membership(universe_id, account_id, role, revoked_utc) VALUES(?,?,?,?)",
                        (uid, str(m["account_id"]), str(m["role"]), m.get("revoked_utc")),
                    )
                    if str(m["role"]).upper() == "ADMIN" and m.get("revoked_utc") is None:
                        rt.grant_admin(str(m["account_id"]))
                self.store.conn.execute("COMMIT")
            except Exception:
                self.store.conn.execute("ROLLBACK")
                raise
            # Ensure standard accounts exist even if DB had custom memberships
            active_ids = {str(m["account_id"]) for m in preserved_memberships if m.get("revoked_utc") is None}
            if "acc_admin" not in active_ids:
                adm = auth.create_account("acc_admin", "Sector Host Admin", role="ADMIN")
                issued_tokens["admin"] = {"account_id": adm["account_id"], "token": adm["token"]}
            if "acc_captain" not in active_ids:
                inv = auth.create_invitation(admin_principal_id if admin_principal_id in rt.admins else "acc_admin", target_role="MEMBER")
                cap = auth.redeem_invitation(inv["invite_code"], account_id="acc_captain", display_name="Captain (Helm/Nav)")
                issued_tokens["captain"] = {"account_id": cap["account_id"], "token": cap["token"]}
            if "acc_crew" not in active_ids:
                inv = auth.create_invitation(admin_principal_id if admin_principal_id in rt.admins else "acc_admin", target_role="MEMBER")
                crw = auth.redeem_invitation(inv["invite_code"], account_id="acc_crew", display_name="Flight Engineer / Crew")
                issued_tokens["crew"] = {"account_id": crw["account_id"], "token": crw["token"]}
            if int(player_ships) >= 2 and "acc_pilot2" not in active_ids:
                inv = auth.create_invitation(admin_principal_id if admin_principal_id in rt.admins else "acc_admin", target_role="MEMBER")
                p2 = auth.redeem_invitation(inv["invite_code"], account_id="acc_pilot2", display_name="Wing Pilot 2")
                issued_tokens["pilot2"] = {"account_id": p2["account_id"], "token": p2["token"]}
        else:
            adm = auth.create_account("acc_admin", "Sector Host Admin", role="ADMIN")
            inv_cap = auth.create_invitation("acc_admin", target_role="MEMBER")
            cap = auth.redeem_invitation(inv_cap["invite_code"], account_id="acc_captain", display_name="Captain (Helm/Nav)")
            inv_crew = auth.create_invitation("acc_admin", target_role="MEMBER")
            crew = auth.redeem_invitation(inv_crew["invite_code"], account_id="acc_crew", display_name="Flight Engineer / Crew")
            issued_tokens = {
                "admin": {"account_id": adm["account_id"], "token": adm["token"]},
                "captain": {"account_id": cap["account_id"], "token": cap["token"]},
                "crew": {"account_id": crew["account_id"], "token": crew["token"]},
            }
            if int(player_ships) >= 2:
                inv_p2 = auth.create_invitation("acc_admin", target_role="MEMBER")
                p2 = auth.redeem_invitation(inv_p2["invite_code"], account_id="acc_pilot2", display_name="Wing Pilot 2")
                issued_tokens["pilot2"] = {"account_id": p2["account_id"], "token": p2["token"]}

        # Spawn fresh starter courier hesper_01 docked cleanly at catalogue starter station
        pref_st = (cat_params.get("custom_manifest") or {}).get("starter_station_id") if isinstance(cat_params.get("custom_manifest"), dict) else None
        start_st_id, start_berth_id, start_body_id = _resolve_starter_station_and_berth(cat, preferred_station_id=pref_st)
        port0 = cat.port_state_bci(start_st_id, start_berth_id, 0)
        drive_specs = starter_engineering_specs_for_drive(use_drive)
        rt.spawn_ship(
            "hesper_01",
            "lab_courier",
            owner_account_id="acc_captain",
            position_m=list(port0.position_m),
            velocity_mps=list(port0.velocity_mps),
            frame_id=f"BCI:{start_body_id}",
            drive_profile=use_drive,
        )
        # Ensure ship row exists in SQLite before creating crew grants
        self.store.save_runtime(rt, create_checkpoint=False, generation=1, clean_shutdown=False)
        auth.grant_ship_role("acc_captain", "hesper_01", "acc_crew", "HELM")
        auth.grant_ship_role("acc_captain", "hesper_01", "acc_crew", "ENGINEERING")

        sched = HybridPropagationScheduler(cat)
        node = HybridShipNode(
            ship_id="hesper_01",
            primary_body_id=start_body_id,
            epoch_ns=0,
            position_m=port0.position_m,
            velocity_mps=port0.velocity_mps,
            fidelity="DOCKED",
            docked_station_id=start_st_id,
            docked_berth_id=start_berth_id,
            profile=get_propulsion_profile(use_drive),
            engineering=ShipEngineeringState(**drive_specs),
        )
        sched.add_node(node)
        autonomy = AutonomyController(cat, sched, store=self.store, universe_id=uid)
        services = PhysicalTradeEngine(cat, sched, universe_id=uid)
        services.ensure_wallet("wallet_acct_acc_admin", owner_account_id="acc_admin", initial_minor=2_500_000)
        services.ensure_wallet("wallet_acct_acc_captain", owner_account_id="acc_captain", initial_minor=2_500_000)
        services.ensure_wallet("wallet_acct_acc_crew", owner_account_id="acc_crew", initial_minor=2_500_000)
        comms = CommsRelayService(cat, sched, auth=auth, universe_id=uid)
        logistics = NpcLogisticsDirector(cat, sched, services, registry=rt.registry, universe_id=uid, seed=target_seed)
        if target_npcs > 0:
            logistics.seed_fleet(target_npcs, epoch_ns=0)

        rt._record_event(
            kind="universe_wiped",
            priority=0,
            entity_id=None,
            principal_id=admin_principal_id,
            payload={
                "catalogue_version": cat.version,
                "npc_count": len(logistics.npc_ships),
                "preserve_credentials": bool(preserve_credentials),
                "backup_path": backup_path_str,
            },
        )
        rt.start()

        # Atomically rebind this CeresPersistentWorld instance
        self.runtime = rt
        self.catalogue = cat
        self.auth = auth
        self.scheduler = sched
        self.autonomy = autonomy
        self.services = services
        self.trade = services
        if hasattr(self.trade, "__dict__"):
            self.trade._world_ref = self
        self.comms = comms
        self.logistics = logistics
        self.combat = PersistentCombatEngine(
            cat,
            sched,
            rt,
            on_ship_destroyed=self._on_ship_destroyed,
            on_combat_hot=self._on_combat_hot,
        )
        self.mining = BeltMiningEngine(
            cat,
            sched,
            universe_id=uid,
            on_mining_mutated=self._on_mining_mutated,
        )
        self.charters = FleetCharterDirector(
            cat,
            sched,
            autonomy,
            services,
            rt,
            mining=self.mining,
            world=self,
            on_charter_mutated=self._on_charter_mutated,
        )
        self.ambient_events = AmbientEventDirector(
            self,
            on_mutated=self._on_ambient_events_mutated,
        )
        self.crises = SectorCrisisDirector(
            self,
            on_mutated=self._on_crises_mutated,
        )
        self.story_arcs = StoryArcDirector(
            self,
            on_mutated=self._on_story_arcs_mutated,
        )
        self.career_opener = CareerOpenerTracker(
            self,
            on_mutated=self._on_career_opener_mutated,
        )
        self.crew_ops = CrewAndMaintenanceDirector(
            world=self,
            on_mutated=self._on_crew_ops_mutated,
        )
        self.companies = CompanyLogisticsDirector(
            world=self,
            on_mutated=self._on_companies_mutated,
        )
        self.passengers = PassengerServiceDirector(
            world=self,
            on_mutated=self._on_passengers_mutated,
        )
        if hasattr(self, "atmosphere"):
            self.atmosphere.reset()
        else:
            self.atmosphere = CockpitAtmosphereFeed(self)
        self.recovery = OutageRecoveryManager(
            self.store, uid, expected_catalogue_hash=cat.catalogue_hash
        )
        self._bind_callbacks()
        if hasattr(self, "director") and self.director is not None:
            self.director.spawned_entities.clear()
            self.director.bind_world(self)
        spawned_player_ids = ["hesper_01"]
        if int(player_ships) >= 2:
            if self.auth.get_account("acc_pilot2") is not None:
                self.trade.ensure_wallet("wallet_acct_acc_pilot2", owner_account_id="acc_pilot2", initial_minor=2_500_000)
                self.auth.grant_ship_role("acc_captain", "hesper_01", "acc_pilot2", "HELM")
                self.auth.grant_ship_role("acc_captain", "hesper_01", "acc_pilot2", "ENGINEERING")
            extra_n = max(0, min(len(STARTER_EXTRA_PLAYER_SHIPS), int(player_ships) - 1))
            for idx_ex, (ex_sid, ex_hull, ex_st, ex_b, ex_own) in enumerate(STARTER_EXTRA_PLAYER_SHIPS[:extra_n]):
                if ex_st not in self.catalogue.stations:
                    ex_st, ex_b = _fallback_extra_ship_slot(self.catalogue, idx_ex)
                sp_r = self.spawn_player_ship(
                    ship_id=ex_sid,
                    hull_id=ex_hull,
                    station_id=ex_st,
                    berth_id=ex_b,
                    drive_profile=use_drive,
                    owner_account_id=ex_own,
                    admin_principal_id=admin_principal_id,
                    persist_now=False,
                )
                if sp_r.get("ok"):
                    spawned_player_ids.append(ex_sid)
        self.persist(clean_shutdown=False, create_checkpoint=True)
        out: dict[str, Any] = {
            "ok": True,
            "wiped": True,
            "universe_id": uid,
            "epoch": rt.epoch,
            "lifecycle": rt.lifecycle,
            "sim_time_ns": str(rt.clock.sim_time_ns),
            "catalogue_version": cat.version,
            "catalogue_hash": cat.catalogue_hash,
            "npc_count": len(logistics.npc_ships),
            "ship_id": "hesper_01",
            "player_ships": spawned_player_ids,
            "drive_profile": use_drive,
            "docked_station_id": start_st_id,
            "docked_berth_id": start_berth_id,
            "preserve_credentials": bool(preserve_credentials),
            "backup_path": backup_path_str,
        }
        if issued_tokens:
            out["issued_tokens"] = issued_tokens
        return out

    def collect_operational_metrics(self) -> dict[str, Any]:
        """Collect structured operational health, latency, ledger, storage & alert telemetry (PU-12/W11)."""
        by_fid: dict[str, int] = {}
        active_powered = 0
        for node in self.scheduler.nodes.values():
            by_fid[node.fidelity] = by_fid.get(node.fidelity, 0) + 1
            if node.fidelity == "POWERED":
                active_powered += 1
        clk = self.runtime.clock
        stor = self.store.storage_telemetry()
        ledger = self.trade.reconcile_ledger()
        logistics = self.logistics.public_summary() if hasattr(self, "logistics") else {"ok": True, "enabled": False}
        alerts: list[str] = []
        if self.runtime.lifecycle in ("RECOVERY_REQUIRED", "QUARANTINED", "PREVIEW", "RECOVERING"):
            alerts.append(f"LIFECYCLE_{self.runtime.lifecycle}")
        if stor.get("low_headroom"):
            alerts.append("STORAGE_HEADROOM_LOW")
        if int(clk.debt_ns) > 5 * NS_PER_SECOND:
            alerts.append("CLOCK_DEBT_HIGH")
        if not ledger.get("ok"):
            alerts.append("LEDGER_MISMATCH")
        if logistics.get("enabled") and not logistics.get("refuelling_chains_ok", True):
            alerts.append("REFUEL_CHAIN_BROKEN")
        return {
            "universe_id": self.runtime.universe_id,
            "generation": int(self.store.generation),
            "epoch": self.runtime.epoch,
            "lifecycle": self.runtime.lifecycle,
            "ready": self.runtime.lifecycle in ("READY", "RUNNING"),
            "catalogue_version": self.catalogue.version,
            "catalogue_hash": self.catalogue.catalogue_hash,
            "clock": {
                "sim_time_ns": str(clk.sim_time_ns),
                "rate_num": int(clk.rate_num),
                "rate_den": int(clk.rate_den),
                "paused": bool(clk.paused),
                "debt_ns": int(clk.debt_ns),
                "debt_s": round(int(clk.debt_ns) / float(NS_PER_SECOND), 3),
            },
            "storage": stor,
            "ships": {
                "total": len(self.scheduler.nodes),
                "by_fidelity": by_fid,
                "active_powered": active_powered,
                "manual_watchdogs": len(self.runtime._manual_watchdogs),
            },
            "promotions": {"reasons": dict(self.scheduler.promotion_reasons)},
            "planner_latency_ms": self.autonomy.planner_latency_stats(),
            "ledger": ledger,
            "logistics": logistics,
            "alerts": alerts,
        }


def create_ceres_universe(
    db_path: str | Path,
    *,
    universe_id: str = DEFAULT_UNIVERSE_ID,
    seed: int = 2026,
    high_depot_phase_deg: float = 38.9426,
    catalogue_version: str = CATALOGUE_VERSION_CERES,
    extra_bodies: list[Any] | None = None,
    extra_stations: list[Any] | None = None,
    npc_count: int = 0,
    starter_drive: str = "ceres_courier_ntr",
    player_ships: int = 1,
    content_dir: str | Path | None = None,
) -> tuple[CeresPersistentWorld, dict[str, Any]]:
    """Bootstrap a persisted Dawn Ceres, full Sol, or CS-06 custom universe with pinned catalogue, starter ship & crew tokens."""
    use_drive = str(starter_drive or "ceres_courier_ntr").strip()
    if not is_valid_propulsion_profile(use_drive):
        raise KeyError(f"unknown_propulsion_profile:{use_drive}")
    cat_params = build_catalogue_params(
        version=catalogue_version,
        high_depot_phase_deg=high_depot_phase_deg,
        extra_bodies=extra_bodies,
        extra_stations=extra_stations,
        content_dir=content_dir,
    )
    cfg = {CATALOGUE_PARAMS_KEY: cat_params}
    cat = resolve_catalogue_from_config(cfg)
    cat_params["pinned_hash"] = cat.catalogue_hash
    custom_title = (cat_params.get("custom_manifest") or {}).get("title") if isinstance(cat_params.get("custom_manifest"), dict) else None
    rt_name = (
        str(custom_title)
        if custom_title
        else ("Sol Persistent Universe" if cat.version == CATALOGUE_VERSION_SOL else "Ceres Orbital Persistent Sector")
    )
    rt = UniverseRuntime.create(
        universe_id,
        name=rt_name,
        seed=seed,
        catalogue_hash=cat.catalogue_hash,
        config={CATALOGUE_PARAMS_KEY: cat_params},
    )
    store = UniverseStore(db_path)
    store.save_runtime(rt, create_checkpoint=True, clean_shutdown=True)

    auth = AuthService(store, rt)
    admin = auth.create_account("acc_admin", "Sector Host Admin", role="ADMIN")
    inv_cap = auth.create_invitation("acc_admin", target_role="MEMBER")
    cap = auth.redeem_invitation(inv_cap["invite_code"], account_id="acc_captain", display_name="Captain (Helm/Nav)")
    inv_crew = auth.create_invitation("acc_admin", target_role="MEMBER")
    crew = auth.redeem_invitation(inv_crew["invite_code"], account_id="acc_crew", display_name="Flight Engineer / Crew")

    # Spawn starter courier hesper_01 docked at starter station (Ceres Low Depot on stock catalogues)
    pref_st = (cat_params.get("custom_manifest") or {}).get("starter_station_id") if isinstance(cat_params.get("custom_manifest"), dict) else None
    start_st_id, start_berth_id, start_body_id = _resolve_starter_station_and_berth(cat, preferred_station_id=pref_st)
    port0 = cat.port_state_bci(start_st_id, start_berth_id, 0)
    drive_specs = starter_engineering_specs_for_drive(use_drive)
    rt.spawn_ship(
        "hesper_01",
        "lab_courier",
        owner_account_id="acc_captain",
        position_m=list(port0.position_m),
        velocity_mps=list(port0.velocity_mps),
        frame_id=f"BCI:{start_body_id}",
        drive_profile=use_drive,
    )
    auth.grant_ship_role("acc_captain", "hesper_01", "acc_crew", "HELM")
    auth.grant_ship_role("acc_captain", "hesper_01", "acc_crew", "ENGINEERING")

    sched = HybridPropagationScheduler(cat)
    node = HybridShipNode(
        ship_id="hesper_01",
        primary_body_id=start_body_id,
        epoch_ns=0,
        position_m=port0.position_m,
        velocity_mps=port0.velocity_mps,
        fidelity="DOCKED",
        docked_station_id=start_st_id,
        docked_berth_id=start_berth_id,
        profile=get_propulsion_profile(use_drive),
        engineering=ShipEngineeringState(**drive_specs),
    )
    sched.add_node(node)
    autonomy = AutonomyController(cat, sched, store=store, universe_id=universe_id)
    services = PhysicalTradeEngine(cat, sched, universe_id=universe_id)
    services.ensure_wallet("wallet_acct_acc_admin", owner_account_id="acc_admin", initial_minor=2_500_000)
    services.ensure_wallet("wallet_acct_acc_captain", owner_account_id="acc_captain", initial_minor=2_500_000)
    services.ensure_wallet("wallet_acct_acc_crew", owner_account_id="acc_crew", initial_minor=2_500_000)
    comms = CommsRelayService(cat, sched, auth=auth, universe_id=universe_id)
    logistics = NpcLogisticsDirector(cat, sched, services, registry=rt.registry, universe_id=universe_id, seed=seed)
    if int(npc_count) > 0:
        logistics.seed_fleet(int(npc_count), epoch_ns=0)

    world = CeresPersistentWorld(store, rt, cat, auth, sched, autonomy, services, comms=comms, logistics=logistics)
    accounts_out: dict[str, Any] = {
        "admin": {"account_id": admin["account_id"], "token": admin["token"]},
        "captain": {"account_id": cap["account_id"], "token": cap["token"]},
        "crew": {"account_id": crew["account_id"], "token": crew["token"]},
    }
    player_ship_ids = ["hesper_01"]
    if int(player_ships) >= 2:
        ef = world.ensure_starter_fleet(player_ships=int(player_ships), drive_profile=use_drive)
        accounts_out.update(ef.get("issued_accounts", {}))
        player_ship_ids = list(ef.get("player_ships", player_ship_ids))
    world.persist(clean_shutdown=True, create_checkpoint=True)
    tokens = {
        "universe_id": universe_id,
        "db_path": str(db_path),
        "catalogue_version": cat.version,
        "catalogue_hash": cat.catalogue_hash,
        "ship_id": "hesper_01",
        "player_ships": player_ship_ids,
        "drive_profile": use_drive,
        "npc_count": len(logistics.npc_ships),
        "accounts": accounts_out,
    }
    return world, tokens


def create_sol_universe(
    db_path: str | Path,
    *,
    universe_id: str = DEFAULT_UNIVERSE_ID,
    seed: int = 2026,
    high_depot_phase_deg: float = 38.9426,
    extra_bodies: list[Any] | None = None,
    extra_stations: list[Any] | None = None,
    npc_count: int = 0,
    starter_drive: str = "ceres_courier_ntr",
    player_ships: int = 1,
) -> tuple[CeresPersistentWorld, dict[str, Any]]:
    """Bootstrap a persisted full Solar System universe (pu-sol-system-v1) cleanly."""
    return create_ceres_universe(
        db_path,
        universe_id=universe_id,
        seed=seed,
        high_depot_phase_deg=high_depot_phase_deg,
        catalogue_version=CATALOGUE_VERSION_SOL,
        extra_bodies=extra_bodies,
        extra_stations=extra_stations,
        npc_count=npc_count,
        starter_drive=starter_drive,
        player_ships=player_ships,
    )


def open_ceres_universe(
    db_path: str | Path,
    *,
    universe_id: str = DEFAULT_UNIVERSE_ID,
    require_recovery_if_unclean: bool = True,
    read_only: bool = False,
    expected_catalogue_hash: str | None = None,
) -> CeresPersistentWorld:
    """Reopen an existing persisted Persistent Universe DB cleanly with pinned catalogue hash checks."""
    p = Path(db_path)
    if not p.exists():
        raise FileNotFoundError(f"universe_db_not_found:{p}")
    store = UniverseStore(p, read_only=read_only)
    try:
        meta = store.get_universe_metadata(universe_id)
        cfg = json.loads(str(meta.get("config_json") or "{}"))
        if not isinstance(cfg, dict):
            raise DatabaseQuarantineError("invalid_universe_config_json")
        try:
            cat = resolve_catalogue_from_config(cfg)
        except Exception as exc:
            raise DatabaseQuarantineError(f"invalid_or_unknown_catalogue:{exc}") from exc

        cat_params = cfg.get(CATALOGUE_PARAMS_KEY) or {}
        if isinstance(cat_params, dict) and cat_params.get("pinned_hash"):
            if str(cat_params["pinned_hash"]) != str(cat.catalogue_hash):
                raise DatabaseQuarantineError(
                    f"pinned_catalogue_hash_mismatch:config={cat_params['pinned_hash']}!=rebuilt={cat.catalogue_hash}"
                )
        if expected_catalogue_hash is not None and str(expected_catalogue_hash) != str(cat.catalogue_hash):
            raise DatabaseQuarantineError(
                f"expected_catalogue_hash_mismatch:expected={expected_catalogue_hash}!=rebuilt={cat.catalogue_hash}"
            )
        if str(meta.get("catalogue_hash", "")) != str(cat.catalogue_hash):
            raise DatabaseQuarantineError(
                f"catalogue_hash_mismatch:db={meta.get('catalogue_hash')}!=rebuilt={cat.catalogue_hash}"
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
        services = PhysicalTradeEngine.from_saved(
            cat,
            sched,
            universe_id=universe_id,
            saved=rt.config.get(SERVICES_CONFIG_KEY),
        )
        comms = CommsRelayService(cat, sched, auth=auth, universe_id=universe_id)
        saved_comms = rt.config.get(COMMS_CONFIG_KEY)
        if isinstance(saved_comms, dict):
            comms.restore_state(saved_comms)
        logistics = NpcLogisticsDirector.from_saved(
            cat, sched, services, registry=rt.registry, universe_id=universe_id, saved=rt.config.get(LOGISTICS_CONFIG_KEY)
        )
        combat = PersistentCombatEngine(cat, sched, rt)
        saved_cbt = rt.config.get(COMBAT_CONFIG_KEY)
        if isinstance(saved_cbt, dict):
            combat.restore_state(saved_cbt)
        mining = BeltMiningEngine(cat, sched, universe_id=universe_id)
        saved_min = rt.config.get(MINING_CONFIG_KEY)
        if isinstance(saved_min, dict):
            mining.restore_state(saved_min)
        charters = FleetCharterDirector(cat, sched, autonomy, services, rt)
        saved_ch = rt.config.get(CHARTER_CONFIG_KEY)
        if isinstance(saved_ch, dict):
            charters.restore_state(saved_ch)
        world = CeresPersistentWorld(store, rt, cat, auth, sched, autonomy, services, comms=comms, logistics=logistics, combat=combat, mining=mining, charters=charters)
        saved_ev = rt.config.get(EVENTS_CONFIG_KEY)
        if isinstance(saved_ev, dict):
            world.ambient_events.restore_state(saved_ev)
        saved_cr = rt.config.get(CRISES_CONFIG_KEY)
        if isinstance(saved_cr, dict):
            world.crises.restore_state(saved_cr)
        saved_sa = rt.config.get(STORY_ARCS_CONFIG_KEY)
        if isinstance(saved_sa, dict):
            world.story_arcs.restore_state(saved_sa)
        saved_co = rt.config.get(CAREER_OPENER_CONFIG_KEY)
        if isinstance(saved_co, dict):
            world.career_opener.restore_state(saved_co)
        saved_crew = rt.config.get(CREW_OPS_CONFIG_KEY)
        if isinstance(saved_crew, dict):
            world.crew_ops.restore_state(saved_crew)
        saved_comp = rt.config.get(COMPANY_CONFIG_KEY)
        if isinstance(saved_comp, dict):
            world.companies.restore_state(saved_comp)
        saved_pax = rt.config.get(PASSENGER_CONFIG_KEY)
        if isinstance(saved_pax, dict):
            world.passengers.restore_state(saved_pax)
        saved_pb = rt.config.get(PHASE_B_CONFIG_KEY)
        if isinstance(saved_pb, dict):
            world.phase_b.restore_state(saved_pb)
        return world
    except Exception:
        store.close()
        raise


def migrate_universe_catalogue(
    db_path: str | Path,
    *,
    universe_id: str = DEFAULT_UNIVERSE_ID,
    target_version: str = CATALOGUE_VERSION_SOL,
    extra_bodies: list[Any] | None = None,
    extra_stations: list[Any] | None = None,
    backup_path: str | Path | None = None,
) -> dict[str, Any]:
    """Safely migrate a verified persisted universe (e.g. pu-sol-ceres-v1 -> pu-sol-system-v1) preserving ships, plans & stocks."""
    world = open_ceres_universe(db_path, universe_id=universe_id, require_recovery_if_unclean=True)
    try:
        if world.runtime.lifecycle == "QUARANTINED":
            raise DatabaseQuarantineError("cannot_migrate_quarantined_universe")
        if world.runtime.lifecycle == "RECOVERY_REQUIRED":
            raise RuntimeError("recover_unclean_universe_before_migration")

        if backup_path is not None:
            world.store.backup_to(backup_path)
            v_bak = UniverseStore.verify_backup(
                backup_path, universe_id, expected_catalogue_hash=world.catalogue.catalogue_hash
            )
            if not v_bak.get("ok"):
                raise RuntimeError("pre_migration_backup_verification_failed")

        old_version = world.catalogue.version
        old_hash = world.catalogue.catalogue_hash
        old_params = dict(world.runtime.config.get(CATALOGUE_PARAMS_KEY) or {})
        phase_deg = float(old_params.get("high_depot_phase_deg", 38.9426))
        years = int(old_params.get("validity_years", 100))

        new_params = build_catalogue_params(
            version=target_version,
            high_depot_phase_deg=phase_deg,
            validity_years=years,
            extra_bodies=extra_bodies if extra_bodies is not None else old_params.get("extra_bodies"),
            extra_stations=extra_stations if extra_stations is not None else old_params.get("extra_stations"),
        )
        target_cat = resolve_catalogue_from_config({CATALOGUE_PARAMS_KEY: new_params})
        new_params["pinned_hash"] = target_cat.catalogue_hash

        # Fail closed before mutating anything if any active ship or non-terminal flight plan references missing entities
        for sid, node in world.scheduler.nodes.items():
            if node.primary_body_id not in target_cat.bodies:
                raise ValueError(f"migration_missing_body_for_ship:{sid}:{node.primary_body_id}")
            if node.docked_station_id:
                st = target_cat.stations.get(node.docked_station_id)
                if st is None:
                    raise ValueError(f"migration_missing_docked_station:{sid}:{node.docked_station_id}")
                if node.docked_berth_id and node.docked_berth_id not in {p.berth_id for p in st.ports}:
                    raise ValueError(
                        f"migration_missing_docked_berth:{sid}:{node.docked_station_id}:{node.docked_berth_id}"
                    )
        for pid, mp in world.autonomy.plans.items():
            if mp.status in ("COMPLETED", "ABORTED"):
                continue
            dst_sid = mp.candidate.dest_station_id
            if dst_sid:
                st = target_cat.stations.get(dst_sid)
                if st is None:
                    raise ValueError(f"migration_missing_plan_dest_station:{pid}:{dst_sid}")
                dst_bid = mp.candidate.dest_berth_id
                if dst_bid and dst_bid not in {p.berth_id for p in st.ports}:
                    raise ValueError(f"migration_missing_plan_dest_berth:{pid}:{dst_sid}:{dst_bid}")

        # Seed any newly introduced stations & trade commodities while preserving all existing depot stocks verbatim!
        world.trade.merge_catalogue_stations(target_cat, epoch_ns=int(world.runtime.clock.sim_time_ns))

        world.catalogue = target_cat
        world.scheduler.catalogue = target_cat
        world.autonomy.catalogue = target_cat
        world.services.catalogue = target_cat
        world.comms.catalogue = target_cat
        if hasattr(world, "mining"):
            world.mining.merge_catalogue_deposits(target_cat)
        if hasattr(world, "charters"):
            world.charters.catalogue = target_cat
        if hasattr(world, "logistics"):
            from .supply_network import build_sol_supply_network
            world.logistics.catalogue = target_cat
            world.logistics.network = build_sol_supply_network(target_cat)
            world.logistics._init_recipes_from_network()
            world.logistics._init_recipes_from_network()
        world.recovery.expected_catalogue_hash = target_cat.catalogue_hash
        world.runtime.catalogue_hash = target_cat.catalogue_hash
        world.runtime.config[CATALOGUE_PARAMS_KEY] = new_params
        world.runtime.revision += 1
        world.runtime._record_event(
            kind="catalogue_migrated",
            priority=0,
            entity_id=None,
            principal_id="system",
            payload={
                "from_version": old_version,
                "from_hash": old_hash,
                "to_version": target_cat.version,
                "to_hash": target_cat.catalogue_hash,
            },
        )
        world.persist(clean_shutdown=True, create_checkpoint=True)
        return {
            "ok": True,
            "universe_id": universe_id,
            "from_version": old_version,
            "from_hash": old_hash,
            "to_version": target_cat.version,
            "to_hash": target_cat.catalogue_hash,
            "preserved_ships": len(world.scheduler.nodes),
            "preserved_plans": len(world.autonomy.plans),
            "station_count": len(target_cat.stations),
            "body_count": len(target_cat.bodies),
        }
    finally:
        world.store.close()
