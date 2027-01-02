"""Persistent NPC logistics, finite station recipes & conservation-safe Sol economy (PU-11, Gate G5, A24, A32)."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import hashlib
import json
import math
from typing import Any
import uuid

from ..motion import add, norm, scale, sub
from .astrodynamics import compute_hill_radius_m
from .clock import NS_PER_SECOND
from .engineering import ShipEngineeringState
from .ephemeris import SOL_REQUIRED_REGIONS, CelestialCatalogue
from .propulsion import PROPULSION_PROFILES, check_non_relativistic, get_propulsion_profile, propellant_required_kg
from .registry import UniverseRegistry
from .scheduler import HybridPropagationScheduler, HybridShipNode
from .supply_network import RegionalSupplyNetwork, build_sol_supply_network
from .trade import COMMODITY_SPECS, MINOR_PER_UNIT, PhysicalTradeEngine

LOGISTICS_VERSION = "pu11-npc-logistics-v1"
DEFAULT_SOL_NPC_COUNT = 105
MAX_NPC_POPULATION = 160
REFUEL_CACHE_TTL_NS = 60 * NS_PER_SECOND


def _deterministic_staging_slot(ship_id: str) -> int:
    """Return a stable deterministic orbital staging slot in [1, 1000] per ship ID."""
    digest = hashlib.sha256(str(ship_id).encode("utf-8")).digest()
    return (int.from_bytes(digest[:4], "big") % 1000) + 1


def _deterministic_staging_offset_rad(ship_id: str) -> float:
    """Return a unique deterministic orbital phase offset around a parent body (~1.2–4.3 km separation)."""
    return 0.035 + float(_deterministic_staging_slot(ship_id)) * 0.00618

UPKEEP_INTERVAL_NS = 6 * 3_600 * NS_PER_SECOND
DEMAND_SCAN_INTERVAL_NS = 2 * 3_600 * NS_PER_SECOND
DISPATCH_INTERVAL_NS = 1_800 * NS_PER_SECOND
FLEET_POLICY_INTERVAL_NS = 24 * 3_600 * NS_PER_SECOND
ROUTE_CACHE_BUCKET_NS = 6 * 3_600 * NS_PER_SECOND
ROUTE_CACHE_MAX_ENTRIES = 2_048

TREASURY_WALLET_ID = "wallet_treasury_sol"

# Per-station 6h upkeep requirements (net positive across Sol 35 stations while creating local freight demand)
STATION_UPKEEP_6H: dict[str, float] = {
    "rations_kg": 0.90,
    "o2_kg": 3.00,
    "medical_kg": 0.36,
    "repair_units": 0.15,
}

# NPC vessel classes mixing propulsion families and cargo/tank sizing
NPC_SHIP_CLASSES: dict[str, dict[str, Any]] = {
    "COURIER": {
        "role": "HAULER",
        "hull_id": "corvette_escort",
        "drive_profile": "ceres_courier_ntr",
        "dry_mass_kg": 3_600.0,
        "cargo_cap_kg": 1_800.0,
        "main_fuel_cap_kg": 1_400.0,
        "rcs_fuel_cap_kg": 160.0,
        "o2_cap_kg": 100.0,
        "reactor_power_w": 500_000.0,
        "radiator_area_m2": 40.0,
    },
    "REGIONAL_FREIGHTER": {
        "role": "REFUELLER",
        "hull_id": "corvette_escort",
        "drive_profile": "nuclear_thermal",
        "dry_mass_kg": 6_500.0,
        "cargo_cap_kg": 4_500.0,
        "main_fuel_cap_kg": 9_000.0,
        "rcs_fuel_cap_kg": 280.0,
        "o2_cap_kg": 160.0,
        "reactor_power_w": 900_000.0,
        "radiator_area_m2": 70.0,
    },
    "ION_HAULER": {
        "role": "HAULER",
        "hull_id": "corvette_escort",
        "drive_profile": "electric_ion",
        "dry_mass_kg": 5_200.0,
        "cargo_cap_kg": 5_000.0,
        "main_fuel_cap_kg": 6_000.0,
        "rcs_fuel_cap_kg": 240.0,
        "o2_cap_kg": 180.0,
        "reactor_power_w": 600_000.0,
        "radiator_area_m2": 55.0,
    },
    "TORCH_LINER": {
        "role": "HAULER",
        "hull_id": "corvette_escort",
        "drive_profile": "fusion_torch",
        "dry_mass_kg": 12_000.0,
        "cargo_cap_kg": 9_000.0,
        "main_fuel_cap_kg": 10_000.0,
        "rcs_fuel_cap_kg": 400.0,
        "o2_cap_kg": 240.0,
        "reactor_power_w": 65_000_000.0,
        "radiator_area_m2": 180.0,
    },
}

_SHIP_CLASS_ROTATION = (
    "TORCH_LINER",
    "REGIONAL_FREIGHTER",
    "ION_HAULER",
    "COURIER",
)

_PRIORITY_COMMODITIES: dict[str, int] = {
    "main_fuel_kg": 40,
    "o2_kg": 35,
    "potable_water_kg": 34,
    "rations_kg": 32,
    "medical_kg": 28,
    "repair_units": 26,
    "water_ice_kg": 22,
    "filtration_spares_kg": 22,
    "volatiles_kg": 20,
    "refined_ore_kg": 18,
    "machine_parts_kg": 16,
    "rcs_fuel_kg": 15,
    "he3_kg": 12,
    "reactor_pellets_kg": 12,
    "hab_upgrades_lot": 6,
}

_REGION_NEIGHBORS: dict[str, tuple[str, ...]] = {
    "mercury": ("venus", "earth_luna"),
    "venus": ("mercury", "earth_luna", "mars"),
    "earth_luna": ("venus", "mars", "belt"),
    "mars": ("earth_luna", "belt", "venus"),
    "belt": ("mars", "jupiter", "earth_luna"),
    "jupiter": ("belt", "saturn"),
    "saturn": ("jupiter", "uranus"),
    "uranus": ("saturn", "neptune"),
    "neptune": ("uranus", "pluto_outer"),
    "pluto_outer": ("neptune", "uranus"),
}


def _det_unit(seed_key: str) -> float:
    h = hashlib.sha256(seed_key.encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big", signed=False) / float(2**64)


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _station_root_body(cat: CelestialCatalogue, body_id: str) -> str:
    root_star = cat.root_body_id
    cur = cat.bodies.get(str(body_id))
    while cur is not None and cur.parent_id is not None and cur.parent_id != root_star:
        cur = cat.bodies.get(cur.parent_id)
    return cur.body_id if cur is not None else str(body_id)


def _common_parent_body(cat: CelestialCatalogue, b1: str, b2: str) -> str:
    chain: list[str] = []
    cur = cat.bodies.get(str(b1))
    while cur is not None:
        chain.append(cur.body_id)
        cur = cat.bodies.get(cur.parent_id) if cur.parent_id else None
    cur2 = cat.bodies.get(str(b2))
    chain_set = set(chain)
    while cur2 is not None:
        if cur2.body_id in chain_set:
            return cur2.body_id
        cur2 = cat.bodies.get(cur2.parent_id) if cur2.parent_id else None
    return cat.root_body_id


@dataclass
class CachedLeg:
    """Cached point-to-point orbital transfer leg kinematics parameterized by ship class/drive."""

    source_station_id: str
    dest_station_id: str
    drive_profile: str
    epoch_bucket_ns: int
    common_parent_id: str
    dv_mps: float
    tof_s: float
    nominal_fuel_kg: float
    same_body: bool
    same_region: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_station_id": self.source_station_id,
            "dest_station_id": self.dest_station_id,
            "drive_profile": self.drive_profile,
            "epoch_bucket_ns": int(self.epoch_bucket_ns),
            "common_parent_id": self.common_parent_id,
            "dv_mps": float(self.dv_mps),
            "tof_s": float(self.tof_s),
            "nominal_fuel_kg": float(self.nominal_fuel_kg),
            "same_body": bool(self.same_body),
            "same_region": bool(self.same_region),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> CachedLeg:
        return cls(
            source_station_id=str(d["source_station_id"]),
            dest_station_id=str(d["dest_station_id"]),
            drive_profile=str(d["drive_profile"]),
            epoch_bucket_ns=int(d.get("epoch_bucket_ns", 0)),
            common_parent_id=str(d.get("common_parent_id", "sol")),
            dv_mps=float(d["dv_mps"]),
            tof_s=float(d["tof_s"]),
            nominal_fuel_kg=float(d["nominal_fuel_kg"]),
            same_body=bool(d.get("same_body", False)),
            same_region=bool(d.get("same_region", False)),
        )


@dataclass
class StationRecipeState:
    """Authoritative execution counters for one finite station recipe."""

    station_id: str
    recipe_id: str
    cycle_ns: int
    next_run_ns: int
    runs_completed: int = 0
    runs_blocked_input: int = 0
    runs_blocked_cap: int = 0
    runs_blocked_reserve: int = 0
    last_status: str = "READY"

    def to_dict(self) -> dict[str, Any]:
        return {
            "station_id": self.station_id,
            "recipe_id": self.recipe_id,
            "cycle_ns": int(self.cycle_ns),
            "next_run_ns": int(self.next_run_ns),
            "runs_completed": int(self.runs_completed),
            "runs_blocked_input": int(self.runs_blocked_input),
            "runs_blocked_cap": int(self.runs_blocked_cap),
            "runs_blocked_reserve": int(self.runs_blocked_reserve),
            "last_status": self.last_status,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> StationRecipeState:
        return cls(
            station_id=str(d["station_id"]),
            recipe_id=str(d["recipe_id"]),
            cycle_ns=int(d["cycle_ns"]),
            next_run_ns=int(d["next_run_ns"]),
            runs_completed=int(d.get("runs_completed", 0)),
            runs_blocked_input=int(d.get("runs_blocked_input", 0)),
            runs_blocked_cap=int(d.get("runs_blocked_cap", 0)),
            runs_blocked_reserve=int(d.get("runs_blocked_reserve", 0)),
            last_status=str(d.get("last_status", "READY")),
        )


@dataclass
class NpcShipRecord:
    """Authoritative AI logistician vessel state linked 1:1 with EntityRecord + HybridShipNode."""

    ship_id: str
    home_station_id: str
    current_station_id: str
    region_id: str
    faction: str
    ship_class: str
    drive_profile: str
    role: str = "HAULER"
    status: str = "IDLE"  # IDLE | WAIT_LOAD_BERTH | LOADING | EN_ROUTE | WAIT_UNLOAD_BERTH | UNLOADING | DESTROYED | RETIRED
    assigned_contract_id: str | None = None
    origin_station_id: str | None = None
    dest_station_id: str | None = None
    target_berth_id: str | None = None
    berth_res_id: str | None = None
    cargo_commodity_id: str | None = None
    depart_ns: int = 0
    eta_ns: int = 0
    planned_dv_mps: float = 0.0
    planned_fuel_kg: float = 0.0
    arrival_burn_fuel_kg: float = 0.0
    next_action_ns: int = 0
    wait_started_ns: int = 0
    total_wait_ns: int = 0
    trips_completed: int = 0
    trips_failed: int = 0
    revenue_earned_minor: int = 0
    age_origin_ns: int = 0
    route_summary: dict[str, Any] = field(default_factory=dict)

    @property
    def principal_id(self) -> str:
        return f"npc_op_{self.ship_id}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "ship_id": self.ship_id,
            "home_station_id": self.home_station_id,
            "current_station_id": self.current_station_id,
            "region_id": self.region_id,
            "faction": self.faction,
            "ship_class": self.ship_class,
            "drive_profile": self.drive_profile,
            "role": self.role,
            "status": self.status,
            "assigned_contract_id": self.assigned_contract_id,
            "origin_station_id": self.origin_station_id,
            "dest_station_id": self.dest_station_id,
            "target_berth_id": self.target_berth_id,
            "berth_res_id": self.berth_res_id,
            "cargo_commodity_id": self.cargo_commodity_id,
            "depart_ns": int(self.depart_ns),
            "eta_ns": int(self.eta_ns),
            "planned_dv_mps": float(self.planned_dv_mps),
            "planned_fuel_kg": float(self.planned_fuel_kg),
            "arrival_burn_fuel_kg": float(self.arrival_burn_fuel_kg),
            "next_action_ns": int(self.next_action_ns),
            "wait_started_ns": int(self.wait_started_ns),
            "total_wait_ns": int(self.total_wait_ns),
            "trips_completed": int(self.trips_completed),
            "trips_failed": int(self.trips_failed),
            "revenue_earned_minor": int(self.revenue_earned_minor),
            "age_origin_ns": int(self.age_origin_ns),
            "route_summary": dict(self.route_summary),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> NpcShipRecord:
        return cls(
            ship_id=str(d["ship_id"]),
            home_station_id=str(d["home_station_id"]),
            current_station_id=str(d.get("current_station_id", d["home_station_id"])),
            region_id=str(d.get("region_id", "")),
            faction=str(d.get("faction", "neutral")),
            ship_class=str(d.get("ship_class", "REGIONAL_FREIGHTER")),
            drive_profile=str(d.get("drive_profile", "nuclear_thermal")),
            role=str(d.get("role", "HAULER")),
            status=str(d.get("status", "IDLE")),
            assigned_contract_id=d.get("assigned_contract_id"),
            origin_station_id=d.get("origin_station_id"),
            dest_station_id=d.get("dest_station_id"),
            target_berth_id=d.get("target_berth_id"),
            berth_res_id=d.get("berth_res_id"),
            cargo_commodity_id=d.get("cargo_commodity_id"),
            depart_ns=int(d.get("depart_ns", 0)),
            eta_ns=int(d.get("eta_ns", 0)),
            planned_dv_mps=float(d.get("planned_dv_mps", 0.0)),
            planned_fuel_kg=float(d.get("planned_fuel_kg", 0.0)),
            arrival_burn_fuel_kg=float(d.get("arrival_burn_fuel_kg", 0.0)),
            next_action_ns=int(d.get("next_action_ns", 0)),
            wait_started_ns=int(d.get("wait_started_ns", 0)),
            total_wait_ns=int(d.get("total_wait_ns", 0)),
            trips_completed=int(d.get("trips_completed", 0)),
            trips_failed=int(d.get("trips_failed", 0)),
            revenue_earned_minor=int(d.get("revenue_earned_minor", 0)),
            age_origin_ns=int(d.get("age_origin_ns", 0)),
            route_summary=dict(d.get("route_summary") or {}),
        )


class NpcLogisticsDirector:
    """Orchestrates finite Sol production recipes, upkeep, demand contracts & persistent NPC freighters."""

    def __init__(
        self,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        trade: PhysicalTradeEngine,
        *,
        registry: UniverseRegistry | None = None,
        universe_id: str = "ceres_persistent_01",
        seed: int = 2026,
        upkeep_6h: dict[str, float] | None = None,
    ) -> None:
        self.catalogue = catalogue
        self.scheduler = scheduler
        self.trade = trade
        self.registry = registry
        self.universe_id = str(universe_id)
        self.seed = int(seed)
        self.upkeep_6h: dict[str, float] = (
            {str(k): float(v) for k, v in upkeep_6h.items()}
            if upkeep_6h is not None
            else dict(STATION_UPKEEP_6H)
        )
        self.network: RegionalSupplyNetwork = build_sol_supply_network(catalogue)

        self.npc_ships: dict[str, NpcShipRecord] = {}
        self.recipe_states: dict[tuple[str, str], StationRecipeState] = {}
        self._leg_cache: OrderedDict[tuple[str, str, str, int], CachedLeg] = OrderedDict()
        self._missing_inputs_by_recipe: dict[tuple[str, str], set[str]] = {}
        self._missing_inputs_by_station: dict[str, set[str]] = {}
        if hasattr(self.trade, "_blocked_recipe_inputs"):
            self.trade._blocked_recipe_inputs = self._missing_inputs_by_station
        if hasattr(self.trade, "_on_arrival_unblock_cb"):
            self.trade._on_arrival_unblock_cb = self._on_commodity_arrival
        self._unmatched_ctr_until: dict[str, int] = {}
        self._busy_ports_cache: set[tuple[str, str]] = set()
        self._region_by_station: dict[str, str] = {}

        self.last_step_ns: int = 0
        self.enabled: bool = False
        self.next_upkeep_ns: int = UPKEEP_INTERVAL_NS
        self.next_demand_ns: int = 0
        self.next_dispatch_ns: int = 0
        self.next_policy_ns: int = FLEET_POLICY_INTERVAL_NS
        self._seq: int = 0

        # Economy & diagnostic telemetry (exposed in SQLite `logistics_metrics` and public summary)
        self.stockouts_count: int = 0
        self.contracts_generated: int = 0
        self.contracts_completed: int = 0
        self.contracts_failed: int = 0
        self.npc_dispatches: int = 0
        self.route_revalidations_failed: int = 0
        self.total_wait_s: float = 0.0
        self.ships_constructed: int = 0
        self.ships_retired: int = 0
        self.ships_lost: int = 0
        self.region_metrics: dict[str, dict[str, Any]] = {}
        self._refuel_cache_epoch_ns: int = -1
        self._refuel_cache_result: dict[str, Any] | None = None
        self._init_recipes_from_network()

    def enable_economy(self, enabled: bool = True) -> None:
        self.enabled = bool(enabled)

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _init_recipes_from_network(self) -> None:
        for sid, profile in sorted(self.network.stations.items()):
            for idx, r in enumerate(profile.recipes):
                key = (sid, r.recipe_id)
                if key not in self.recipe_states:
                    cyc_ns = max(3_600 * NS_PER_SECOND, int(round(float(r.cycle_hours) * 3_600.0 * NS_PER_SECOND)))
                    # Slight deterministic phase offset across stations so every recipe doesn't burst on tick 0
                    stagger_ns = ((idx + len(self.recipe_states)) % 4) * (900 * NS_PER_SECOND)
                    self.recipe_states[key] = StationRecipeState(
                        station_id=sid,
                        recipe_id=r.recipe_id,
                        cycle_ns=cyc_ns,
                        next_run_ns=cyc_ns + stagger_ns,
                    )
        for rid in sorted({p.region_id for p in self.network.stations.values()}):
            self._ensure_region_metric(rid)
        self._publish_station_industry_runtime()

    def _sync_missing_inputs_for_station(self, station_id: str) -> None:
        sid = str(station_id)
        merged: set[str] = set()
        for (r_sid, _r_id), comms in self._missing_inputs_by_recipe.items():
            if r_sid == sid and comms:
                merged.update(comms)
        if merged:
            self._missing_inputs_by_station[sid] = merged
        else:
            self._missing_inputs_by_station.pop(sid, None)

    def _on_commodity_arrival(self, station_id: str, commodity_id: str) -> None:
        sid = str(station_id)
        cid = str(commodity_id)
        for (r_sid, r_id), comms in list(self._missing_inputs_by_recipe.items()):
            if r_sid == sid and cid in comms:
                comms.discard(cid)
                if not comms:
                    self._missing_inputs_by_recipe.pop((r_sid, r_id), None)
        self._sync_missing_inputs_for_station(sid)

    def _publish_station_industry_runtime(self, station_id: str | None = None) -> None:
        if not hasattr(self.trade, "_station_recipe_runtime"):
            return
        by_st: dict[str, list[dict[str, Any]]] = {}
        for (sid, _rid), st_rec in sorted(self.recipe_states.items()):
            if station_id is not None and sid != station_id:
                continue
            by_st.setdefault(sid, []).append(st_rec.to_dict())
        if station_id is not None:
            self.trade._station_recipe_runtime[station_id] = by_st.get(station_id, [])
        else:
            self.trade._station_recipe_runtime = by_st

    def _ensure_region_metric(self, region_id: str) -> dict[str, Any]:
        rid = str(region_id or "belt")
        if rid not in self.region_metrics:
            self.region_metrics[rid] = {
                "region_id": rid,
                "stockouts_count": 0,
                "contracts_generated": 0,
                "contracts_completed": 0,
                "contracts_failed": 0,
                "npc_dispatches": 0,
                "route_revalidations_failed": 0,
                "total_wait_s": 0.0,
            }
        return self.region_metrics[rid]

    def _station_region(self, station_id: str) -> str:
        cached = self._region_by_station.get(station_id)
        if cached is not None:
            return cached
        prof = self.network.stations.get(station_id)
        if prof is not None and prof.region_id:
            res = prof.region_id
        else:
            st = self.catalogue.stations.get(station_id)
            res = (self.catalogue.body_region(st.parent_body_id) or "belt") if st is not None else "belt"
        self._region_by_station[station_id] = res
        return res

    def _preferred_npc_berth(self, station_id: str) -> str:
        st = self.catalogue.stations.get(station_id)
        if st is None or not st.ports:
            return "berth_alpha"
        return st.ports[-1].berth_id

    def _station_port_ids(self, station_id: str) -> list[str]:
        st = self.catalogue.stations.get(station_id)
        if st is None or not st.ports:
            return ["berth_alpha"]
        # Prefer secondary berth(s) first so berth_alpha stays freer for player starter operations
        ids = [p.berth_id for p in st.ports]
        if len(ids) > 1:
            return list(reversed(ids))
        return ids

    # --- Refuelling Chain Verification & Orbital Leg Solver ---
    def verify_regional_refuelling_chains(self, *, force: bool = False) -> dict[str, Any]:
        """Verify each active region has refuelling stock and valid supply linkage (cached 60 sim-s)."""
        now_ns = int(self.last_step_ns)
        if (
            not force
            and self._refuel_cache_result is not None
            and self._refuel_cache_epoch_ns >= 0
            and abs(now_ns - self._refuel_cache_epoch_ns) < REFUEL_CACHE_TTL_NS
        ):
            return self._refuel_cache_result
        present_regions = sorted({self._station_region(sid) for sid in self.catalogue.stations if self.catalogue.stations[sid].public_visible})
        expected = [r for r in SOL_REQUIRED_REGIONS if r in present_regions] if set(SOL_REQUIRED_REGIONS).issubset(present_regions) else present_regions
        regions_report: dict[str, Any] = {}
        missing_regions: list[str] = []
        fuel_producers = {
            sid for sid, prof in self.network.stations.items()
            if "main_fuel_kg" in prof.produces or "main_fuel_kg" in prof.initial_stocks
        }
        for rid in expected:
            sts = [sid for sid, st in sorted(self.catalogue.stations.items()) if st.public_visible and self._station_region(sid) == rid]
            fuel_hubs = [
                sid for sid in sts
                if self.trade.available_stock_minor(sid, "main_fuel_kg") > 0 or sid in fuel_producers
            ]
            outbound_ok = any(
                (lk.source_station_id in sts and lk.target_station_id in fuel_producers)
                or (lk.target_station_id in sts and lk.source_station_id in fuel_producers)
                for lk in self.network.links
            )
            ok_reg = bool(fuel_hubs) and (len(sts) <= 1 or outbound_ok or len(fuel_producers) >= 1)
            regions_report[rid] = {
                "station_count": len(sts),
                "fuel_hubs": fuel_hubs,
                "inbound_fuel_link": outbound_ok,
                "refuel_chain_ok": ok_reg,
            }
            if not ok_reg:
                missing_regions.append(rid)
        result = {
            "ok": len(missing_regions) == 0 and len(regions_report) == len(expected),
            "regions_verified": len(regions_report) - len(missing_regions),
            "expected_regions": list(expected),
            "missing_regions": missing_regions,
            "regions": regions_report,
        }
        self._refuel_cache_epoch_ns = now_ns
        self._refuel_cache_result = result
        return result

    def _plan_leg(
        self,
        src_station_id: str,
        dst_station_id: str,
        drive_profile: str,
        epoch_ns: int,
        *,
        total_mass_kg: float | None = None,
    ) -> CachedLeg | None:
        """Compute & bounded-cache physical orbital transfer kinematics between two Sol stations."""
        src_st = self.catalogue.stations.get(src_station_id)
        dst_st = self.catalogue.stations.get(dst_station_id)
        if src_st is None or dst_st is None:
            return None
        if src_station_id == dst_station_id:
            return CachedLeg(
                source_station_id=src_station_id,
                dest_station_id=dst_station_id,
                drive_profile=drive_profile,
                epoch_bucket_ns=0,
                common_parent_id=src_st.parent_body_id,
                dv_mps=0.0,
                tof_s=300.0,
                nominal_fuel_kg=0.0,
                same_body=True,
                same_region=True,
            )

        prof = get_propulsion_profile(drive_profile)
        bucket_ns = (int(epoch_ns) // ROUTE_CACHE_BUCKET_NS) * ROUTE_CACHE_BUCKET_NS
        cache_key = (src_station_id, dst_station_id, prof.profile_id, bucket_ns)
        cached = self._leg_cache.get(cache_key)
        if cached is None:
            same_body = (src_st.parent_body_id == dst_st.parent_body_id)
            src_reg = self._station_region(src_station_id)
            dst_reg = self._station_region(dst_station_id)
            same_reg = (src_reg == dst_reg)
            c_parent = _common_parent_body(self.catalogue, src_st.parent_body_id, dst_st.parent_body_id)

            if same_body:
                parent = self.catalogue.bodies[src_st.parent_body_id]
                mu = parent.gm_m3_s2
                r1 = src_st.elements.a_m
                r2 = dst_st.elements.a_m
                a_tr = 0.5 * (r1 + r2)
                v1 = math.sqrt(mu / max(1.0, r1))
                v2 = math.sqrt(mu / max(1.0, r2))
                vp_tr = math.sqrt(max(0.0, mu * (2.0 / max(1.0, r1) - 1.0 / max(1.0, a_tr))))
                va_tr = math.sqrt(max(0.0, mu * (2.0 / max(1.0, r2) - 1.0 / max(1.0, a_tr))))
                dv_hoh = abs(vp_tr - v1) + abs(v2 - va_tr)
                dv_mps = max(85.0, dv_hoh * 1.15)
                base_tof = math.pi * math.sqrt((a_tr ** 3) / max(1.0, mu))
                tof_s = max(1_800.0, min(18 * 3_600.0, base_tof * 1.15))
            elif same_reg:
                src_b = self.catalogue.bodies[src_st.parent_body_id]
                dst_b = self.catalogue.bodies[dst_st.parent_body_id]
                r_sv1 = self.catalogue.body_state_sol(src_b.body_id, bucket_ns)
                r_sv2 = self.catalogue.body_state_sol(dst_b.body_id, bucket_ns)
                dist_m = max(1e6, norm(sub(r_sv2.position_m, r_sv1.position_m)))
                v_esc1 = math.sqrt(2.0 * src_b.gm_m3_s2 / max(1.0, src_st.elements.a_m)) - math.sqrt(src_b.gm_m3_s2 / max(1.0, src_st.elements.a_m))
                v_esc2 = math.sqrt(2.0 * dst_b.gm_m3_s2 / max(1.0, dst_st.elements.a_m)) - math.sqrt(dst_b.gm_m3_s2 / max(1.0, dst_st.elements.a_m))
                dv_mps = max(320.0, v_esc1 + v_esc2 + 350.0)
                if prof.family == "FUSION_TORCH":
                    tof_s = max(3_600.0, min(2 * 86_400.0, dist_m / 65_000.0 + 3_600.0))
                elif prof.family == "ELECTRIC":
                    dv_mps *= 1.10
                    tof_s = max(7_200.0, min(6 * 86_400.0, dist_m / 12_000.0 + 14_400.0))
                else:
                    tof_s = max(5_400.0, min(4 * 86_400.0, dist_m / 24_000.0 + 7_200.0))
            else:
                # Interplanetary heliocentric leg bounded cleanly inside real physical limits (<= 0.01c)
                sol_b = self.catalogue.bodies[self.catalogue.root_body_id]
                root1 = _station_root_body(self.catalogue, src_st.parent_body_id)
                root2 = _station_root_body(self.catalogue, dst_st.parent_body_id)
                b1 = self.catalogue.bodies[root1]
                b2 = self.catalogue.bodies[root2]
                r1 = b1.elements.a_m if b1.elements is not None else 1.496e11
                r2 = b2.elements.a_m if b2.elements is not None else 2.279e11
                sv1 = self.catalogue.body_state_sol(src_st.parent_body_id, bucket_ns)
                sv2 = self.catalogue.body_state_sol(dst_st.parent_body_id, bucket_ns)
                chord_m = max(1e9, norm(sub(sv2.position_m, sv1.position_m)))
                a_tr = 0.5 * (r1 + r2)
                mu_s = sol_b.gm_m3_s2
                v1_h = math.sqrt(mu_s / max(1.0, r1))
                v2_h = math.sqrt(mu_s / max(1.0, r2))
                dv_helio = abs(math.sqrt(max(0.0, mu_s * (2.0 / r1 - 1.0 / a_tr))) - v1_h) + abs(v2_h - math.sqrt(max(0.0, mu_s * (2.0 / r2 - 1.0 / a_tr))))
                # High-thrust torch uses faster brachistochrone profile on outer-Sol routes within ISP budget
                if prof.family == "FUSION_TORCH":
                    dv_mps = max(3_500.0, min(140_000.0, dv_helio * 1.45 + 12_000.0))
                    tof_s = max(21_600.0, min(11.0 * 86_400.0, 2.0 * chord_m / max(12_000.0, dv_mps) * 0.18 + 21_600.0))
                elif prof.family == "ELECTRIC":
                    dv_mps = max(2_800.0, min(32_000.0, dv_helio * 1.20 + 2_200.0))
                    tof_s = max(2 * 86_400.0, min(22.0 * 86_400.0, (chord_m / 22_000.0) * 0.25 + 86_400.0))
                else:
                    dv_mps = max(2_200.0, min(18_000.0, dv_helio * 1.15 + 1_600.0))
                    tof_s = max(3 * 86_400.0, min(20.0 * 86_400.0, (chord_m / 30_000.0) * 0.35 + 86_400.0))

            spec_cls = next((v for v in NPC_SHIP_CLASSES.values() if v["drive_profile"] == prof.profile_id), NPC_SHIP_CLASSES["REGIONAL_FREIGHTER"])
            nom_mass = float(spec_cls["dry_mass_kg"]) + float(spec_cls["main_fuel_cap_kg"]) * 0.85 + 100.0
            nom_fuel = propellant_required_kg(nom_mass, dv_mps, prof.isp_s)
            cached = CachedLeg(
                source_station_id=src_station_id,
                dest_station_id=dst_station_id,
                drive_profile=prof.profile_id,
                epoch_bucket_ns=bucket_ns,
                common_parent_id=c_parent,
                dv_mps=float(dv_mps),
                tof_s=float(tof_s),
                nominal_fuel_kg=float(nom_fuel),
                same_body=same_body,
                same_region=same_reg,
            )
            self._leg_cache[cache_key] = cached
            if len(self._leg_cache) > ROUTE_CACHE_MAX_ENTRIES:
                self._leg_cache.popitem(last=False)
        else:
            self._leg_cache.move_to_end(cache_key)

        if total_mass_kg is None:
            return cached
        req_fuel = propellant_required_kg(float(total_mass_kg), cached.dv_mps, prof.isp_s)
        return CachedLeg(
            source_station_id=cached.source_station_id,
            dest_station_id=cached.dest_station_id,
            drive_profile=cached.drive_profile,
            epoch_bucket_ns=cached.epoch_bucket_ns,
            common_parent_id=cached.common_parent_id,
            dv_mps=cached.dv_mps,
            tof_s=cached.tof_s,
            nominal_fuel_kg=req_fuel,
            same_body=cached.same_body,
            same_region=cached.same_region,
        )

    # --- Fleet Seeding & Dynamic Lifecycle ---
    def _spawn_npc_vessel(
        self,
        *,
        ship_id: str,
        home_station_id: str,
        ship_class: str,
        faction: str,
        epoch_ns: int,
        from_treasury: bool = False,
    ) -> NpcShipRecord | None:
        if ship_id in self.npc_ships or ship_id in self.scheduler.nodes:
            return None
        st = self.catalogue.stations.get(home_station_id)
        if st is None:
            return None
        tpl = NPC_SHIP_CLASSES.get(ship_class, NPC_SHIP_CLASSES["REGIONAL_FREIGHTER"])
        drive_profile = str(tpl["drive_profile"])
        if drive_profile not in PROPULSION_PROFILES:
            drive_profile = "nuclear_thermal"
        region_id = self._station_region(home_station_id)

        st_sv = self.catalogue.station_state_bci(home_station_id, int(epoch_ns))
        idx_num = len(self.npc_ships) + 1
        offset_rad = _deterministic_staging_offset_rad(ship_id)
        principal_id = f"npc_op_{ship_id}"
        wid = f"wallet_acct_{principal_id}"

        # Seed closed-system operating funds cleanly before any trade occurs
        self.trade.ensure_wallet(TREASURY_WALLET_ID, owner_account_id="sol_treasury", initial_minor=200_000_000)
        if from_treasury:
            self.trade.ensure_wallet(wid, owner_account_id=principal_id, initial_minor=0)
            self.trade._transfer_money(
                debit_wallet_id=TREASURY_WALLET_ID,
                credit_wallet_id=wid,
                amount_minor=500_000,
                settlement_ref=f"npc_seed:{self.universe_id}:{ship_id}",
                reason=f"new_vessel_capital:{ship_id}",
                epoch_ns=int(epoch_ns),
            )
        else:
            self.trade.ensure_wallet(wid, owner_account_id=principal_id, initial_minor=500_000)

        eng = ShipEngineeringState(
            dry_mass_kg=float(tpl["dry_mass_kg"]),
            cargo_mass_kg=0.0,
            cargo_cap_kg=float(tpl["cargo_cap_kg"]),
            main_fuel_kg=float(tpl["main_fuel_cap_kg"]) * 0.90,
            main_fuel_cap_kg=float(tpl["main_fuel_cap_kg"]),
            rcs_fuel_kg=float(tpl["rcs_fuel_cap_kg"]) * 0.90,
            rcs_fuel_cap_kg=float(tpl["rcs_fuel_cap_kg"]),
            reactor_power_w=float(tpl["reactor_power_w"]),
            radiator_area_m2=float(tpl["radiator_area_m2"]),
            o2_kg=float(tpl["o2_cap_kg"]) * 0.90,
            o2_cap_kg=float(tpl["o2_cap_kg"]),
        )
        if self.registry is not None and ship_id not in self.registry._records:
            self.registry.spawn_ship(
                ship_id=ship_id,
                hull_id=str(tpl["hull_id"]),
                created_ns=int(epoch_ns),
                position_m=st_sv.position_m,
                velocity_mps=st_sv.velocity_mps,
                drive_profile=drive_profile,
                faction=str(faction),
                owner_account_id=principal_id,  # Enforces strict A21 Fog-of-War isolation!
                frame_id=f"BCI:{st.parent_body_id}",
                fidelity="COAST_ANALYTIC",
                extra_cfg={
                    "dry_mass_kg": eng.dry_mass_kg,
                    "cargo_cap_kg": eng.cargo_cap_kg,
                    "main_fuel_cap_kg": eng.main_fuel_cap_kg,
                    "rcs_fuel_cap_kg": eng.rcs_fuel_cap_kg,
                },
            )
        node = HybridShipNode(
            ship_id=ship_id,
            primary_body_id=st.parent_body_id,
            epoch_ns=int(epoch_ns),
            position_m=st_sv.position_m,
            velocity_mps=st_sv.velocity_mps,
            fidelity="COAST_ANALYTIC",
            station_keeping_station_id=home_station_id,
            station_keeping_offset_rad=offset_rad,
            is_background_logistics=True,
            profile=get_propulsion_profile(drive_profile),
            engineering=eng,
            external_heat_w=0.0,
        )
        self.scheduler.add_node(node)
        self._place_station_keeping_pose(node, home_station_id, int(epoch_ns))
        if self.registry is not None and ship_id in self.registry._records:
            reg_actor = self.registry._records[ship_id].actor
            if reg_actor is not None:
                reg_actor.motion.position = list(node.position_m)
                reg_actor.motion.velocity = list(node.velocity_mps)
        rec = NpcShipRecord(
            ship_id=ship_id,
            home_station_id=home_station_id,
            current_station_id=home_station_id,
            region_id=region_id,
            faction=str(faction),
            ship_class=str(ship_class),
            drive_profile=drive_profile,
            role=str(tpl["role"]),
            status="IDLE",
            next_action_ns=int(epoch_ns) + ((idx_num % 6) * 600 * NS_PER_SECOND),
            age_origin_ns=int(epoch_ns),
        )
        self.npc_ships[ship_id] = rec
        self._ensure_region_metric(region_id)
        self.enabled = True
        return rec

    def seed_fleet(self, count: int = DEFAULT_SOL_NPC_COUNT, *, epoch_ns: int = 0) -> list[str]:
        """Seed persistent NPC logisticians across every active Sol station and region."""
        self.trade.ensure_wallet(TREASURY_WALLET_ID, owner_account_id="sol_treasury", initial_minor=200_000_000)
        public_sts = [
            st for st in sorted(self.catalogue.stations.values(), key=lambda s: (self._station_region(s.station_id), s.station_id))
            if st.public_visible
        ]
        if not public_sts or count <= 0:
            return []

        created: list[str] = []
        # Guarantee every station/region gets seeded first round-robin with compatible long- & short-haul mix
        for i in range(int(count)):
            st = public_sts[i % len(public_sts)]
            prof = self.network.stations.get(st.station_id)
            faction = prof.faction if prof else "sol_freight"
            # Assign ship classes ensuring outer regions receive interplanetary torch/ion haulers too
            reg = self._station_region(st.station_id)
            if reg in ("jupiter", "saturn", "uranus", "neptune", "pluto_outer") and (i % 4 in (0, 2)):
                cls_name = "TORCH_LINER" if (i % 4 == 0) else "ION_HAULER"
            else:
                cls_name = _SHIP_CLASS_ROTATION[i % len(_SHIP_CLASS_ROTATION)]
            ship_id = f"npc_{st.station_id[:10]}_{i + 1:03d}"
            while ship_id in self.npc_ships or ship_id in self.scheduler.nodes:
                ship_id = f"npc_{st.station_id[:8]}_{self._next_seq():04d}"
            rec = self._spawn_npc_vessel(
                ship_id=ship_id,
                home_station_id=st.station_id,
                ship_class=cls_name,
                faction=faction,
                epoch_ns=epoch_ns,
                from_treasury=False,
            )
            if rec is not None:
                created.append(rec.ship_id)
        return created

    def retire_npc_ship(self, ship_id: str, *, epoch_ns: int, reason: str = "end_of_service_life") -> bool:
        rec = self.npc_ships.get(str(ship_id))
        if rec is None or rec.status in ("DESTROYED", "RETIRED"):
            return False
        if rec.assigned_contract_id:
            self._abort_active_contract(rec, epoch_ns=epoch_ns, reason=f"ship_retired:{reason}")
        if rec.berth_res_id:
            self.trade.release_berth_reservation(rec.berth_res_id, rec.ship_id)
            rec.berth_res_id = None
        node = self.scheduler.nodes.get(rec.ship_id)
        if node is not None:
            if node.fidelity == "DOCKED":
                self.scheduler.undock_ship(rec.ship_id, epoch_ns, push_off_mps=0.05)
            node.fidelity = "RETIRED"
        if self.registry is not None and rec.ship_id in self.registry._records:
            ent = self.registry.get(rec.ship_id)
            if ent is not None and ent.lifecycle == "ACTIVE":
                ent.lifecycle = "RETIRED"
                ent.fidelity = "RETIRED"
                ent.revision += 1
        rec.status = "RETIRED"
        self.ships_retired += 1
        return True

    def on_ship_destroyed(self, ship_id: str, epoch_ns: int, reason: str, *, runtime: Any = None) -> list[dict[str, Any]]:
        """Handle NPC destruction: track lost delivery, issue replacement freight demand & record event."""
        rec = self.npc_ships.get(str(ship_id))
        if rec is None:
            return []
        was_destroyed = (rec.status == "DESTROYED")
        rec.status = "DESTROYED"
        if rec.wait_started_ns > 0:
            self._flush_wait(rec, epoch_ns)
        if rec.berth_res_id:
            self.trade.release_berth_reservation(rec.berth_res_id, rec.ship_id)
            rec.berth_res_id = None
        out_events: list[dict[str, Any]] = []
        failed_cid = rec.assigned_contract_id
        if not was_destroyed:
            self.ships_lost += 1
            rec.trips_failed += 1
            self.contracts_failed += 1
            rm = self._ensure_region_metric(rec.region_id)
            rm["contracts_failed"] += 1
            out_events.append({
                "kind": "npc_ship_destroyed",
                "ship_id": rec.ship_id,
                "reason": str(reason),
                "lost_contract_id": failed_cid,
                "epoch_ns": int(epoch_ns),
            })

        # If the ship perished with an active or in-transit contract, generate urgent replacement + salvage contracts!
        old_ctr = self.trade.contracts.get(failed_cid) if failed_cid else None
        # Construction demand is recalculated from finite station stock and outstanding freight.
        if old_ctr is not None and old_ctr.source not in ("STATION_PROJECT", "YARD_DISPATCH"):
            dst = old_ctr.dest_station_id
            src = old_ctr.source_station_id
            comm = old_ctr.commodity_id
            qty_m = old_ctr.quantity_minor
            # Attempt direct replacement from another stocked supplier if original source is dry
            if self.trade.available_stock_minor(src, comm) < qty_m:
                alt_src = self._find_supplier_for(dst, comm, min_qty_minor=qty_m)
                if alt_src:
                    src = alt_src
            self._ensure_station_liquidity(dst, needed_minor=max(8_000, int(old_ctr.reward_minor * 1.35)), epoch_ns=epoch_ns)
            rep = self.trade.create_dynamic_contract(
                title=f"URGENT REPLACEMENT: {COMMODITY_SPECS[comm].name} -> {dst}",
                source_station_id=src,
                dest_station_id=dst,
                commodity_id=comm,
                quantity_minor=qty_m,
                reward_minor=min(600_000, max(3_500, int(old_ctr.reward_minor * 1.25))),
                deadline_ns=int(epoch_ns) + 21 * 86_400 * NS_PER_SECOND,
                mission_kind="RESCUE" if comm in ("medical_kg", "o2_kg", "rations_kg") else "RESUPPLY",
                source="LOSS_REPLACEMENT",
                epoch_ns=int(epoch_ns),
            )
            if rep is not None:
                self._record_generated_contract(rep, dst)
                out_events.append({"kind": "replacement_contract_created", "contract_id": rep.contract_id, "replaces": failed_cid})

            # Also post a SALVAGE / RESCUE recovery demand if ship carried hull value / wreck
            salv_src = self._find_supplier_for(dst, "repair_units", min_qty_minor=2_000) or src
            salv_qty = 2_000 if self.trade.available_stock_minor(salv_src, "repair_units") >= 2_000 else min(qty_m, 250_000)
            salv_comm = "repair_units" if self.trade.available_stock_minor(salv_src, "repair_units") >= 2_000 else comm
            if salv_src != dst and self.trade.available_stock_minor(salv_src, salv_comm) >= salv_qty and self.trade.available_capacity_minor(dst, salv_comm) >= salv_qty:
                self._ensure_station_liquidity(dst, needed_minor=8_000, epoch_ns=epoch_ns)
                salv = self.trade.create_dynamic_contract(
                    title=f"SALVAGE & RECOVERY RIGGING: {rec.ship_id} -> {dst}",
                    source_station_id=salv_src,
                    dest_station_id=dst,
                    commodity_id=salv_comm,
                    quantity_minor=salv_qty,
                    reward_minor=4_500,
                    deadline_ns=int(epoch_ns) + 21 * 86_400 * NS_PER_SECOND,
                    mission_kind="SALVAGE",
                    source="LOSS_RECOVERY",
                    epoch_ns=int(epoch_ns),
                )
                if salv is not None:
                    self._record_generated_contract(salv, dst)
                    out_events.append({"kind": "salvage_contract_created", "contract_id": salv.contract_id})

        rec.assigned_contract_id = None
        if runtime is not None and hasattr(runtime, "_record_event"):
            for ev in out_events:
                runtime._record_event(kind=str(ev["kind"]), priority=5, entity_id=rec.ship_id, payload=ev)
        return out_events

    def _record_generated_contract(self, ctr: Any, dest_station_id: str) -> None:
        self.contracts_generated += 1
        rm = self._ensure_region_metric(self._station_region(dest_station_id))
        rm["contracts_generated"] += 1

    # --- Closed-Economy Treasury Support & Demand Generation ---
    def _ensure_station_liquidity(self, station_id: str, *, needed_minor: int, epoch_ns: int) -> None:
        wid = f"wallet_station_{station_id}"
        self.trade.ensure_wallet(wid, owner_entity_id=station_id, initial_minor=50_000_000)
        bal = int(self.trade.wallets[wid]["balance_minor"])
        if bal >= needed_minor:
            return
        self.trade.ensure_wallet(TREASURY_WALLET_ID, owner_account_id="sol_treasury", initial_minor=200_000_000)
        t_bal = int(self.trade.wallets[TREASURY_WALLET_ID]["balance_minor"])
        topup = min(t_bal, max(needed_minor - bal, 50_000))
        if topup <= 0:
            # Reclaim excess surplus from richest core stations strictly via money ledger
            rich = max(
                (
                    (int(w["balance_minor"]), k)
                    for k, w in self.trade.wallets.items()
                    if k.startswith("wallet_station_") and int(w["balance_minor"]) > 10_000_000
                ),
                default=(0, ""),
            )
            if rich[1] and rich[0] > 5_000_000:
                self.trade._transfer_money(
                    debit_wallet_id=rich[1],
                    credit_wallet_id=TREASURY_WALLET_ID,
                    amount_minor=min(5_000_000, rich[0] // 4),
                    settlement_ref=f"treasury_sweep:{self.universe_id}:{self._next_seq()}",
                    reason="regional_freight_clearing_pool",
                    epoch_ns=int(epoch_ns),
                )
                t_bal = int(self.trade.wallets[TREASURY_WALLET_ID]["balance_minor"])
                topup = min(t_bal, max(needed_minor - bal, 50_000))
        if topup > 0:
            self.trade._transfer_money(
                debit_wallet_id=TREASURY_WALLET_ID,
                credit_wallet_id=wid,
                amount_minor=topup,
                settlement_ref=f"treasury_relief:{self.universe_id}:{station_id}:{self._next_seq()}",
                reason="frontier_freight_subsidy",
                epoch_ns=int(epoch_ns),
            )

    def _find_supplier_for(self, dest_station_id: str, commodity_id: str, *, min_qty_minor: int) -> str | None:
        dest_reg = self._station_region(dest_station_id)
        dst_st = self.catalogue.stations.get(dest_station_id)
        dst_body = dst_st.parent_body_id if dst_st is not None else ""
        neighbors = _REGION_NEIGHBORS.get(dest_reg, ())
        comm_specs = getattr(self.trade, "commodity_specs", COMMODITY_SPECS)
        spec = comm_specs.get(commodity_id)
        base_p = float(spec.base_price_minor) if spec is not None else 200.0
        best: tuple[float, str] | None = None
        for sid, st in self.catalogue.stations.items():
            if sid == dest_station_id or not st.public_visible:
                continue
            avail = self.trade.available_stock_minor(sid, commodity_id)
            if avail < min_qty_minor:
                continue
            # Keep minimum strategic buffer so fuel hubs don't sell down their own last emergency propellant
            reserve_floor = 600_000 if commodity_id == "main_fuel_kg" else (10_000 if commodity_id == "hab_upgrades_lot" else 60_000)
            net_avail = avail - reserve_floor
            if net_avail < min_qty_minor:
                continue
            src_reg = self._station_region(sid)
            # Comparative advantage: same body >> same region > neighboring region >> distant outer system
            if dst_body and st.parent_body_id == dst_body:
                prox_mult = 8.0
            elif src_reg == dest_reg:
                prox_mult = 4.0
            elif src_reg in neighbors:
                prox_mult = 1.6
            else:
                prox_mult = 0.55
            local_p = float(self.trade.unit_price_minor(sid, commodity_id))
            price_adv = max(0.5, min(2.0, base_p / max(10.0, local_p)))
            prof = self.network.stations.get(sid)
            prod_bonus = 1.25 if (prof is not None and commodity_id in prof.produces) else 1.0
            score = math.sqrt(float(net_avail)) * prox_mult * price_adv * prod_bonus
            if best is None or score > best[0]:
                best = (score, sid)
        return best[1] if best is not None else None

    def _step_recipes_and_upkeep(self, target_ns: int) -> None:
        # 1. Advance station recipes chronologically up to target_ns (ZERO phantom creation!)
        if self.recipe_states:
            earliest_rec_ns = min(sr.next_run_ns for sr in self.recipe_states.values())
        else:
            earliest_rec_ns = target_ns + 1
        if earliest_rec_ns <= target_ns:
            for key in sorted(self.recipe_states.keys()):
                st_rec = self.recipe_states[key]
                if st_rec.next_run_ns > target_ns:
                    continue
                prof = self.network.stations.get(st_rec.station_id)
                if prof is None:
                    continue
                recipe = next((r for r in prof.recipes if r.recipe_id == st_rec.recipe_id), None)
                if recipe is None:
                    continue
                inputs_m = {k: int(round(float(v) * MINOR_PER_UNIT)) for k, v in recipe.inputs.items()}
                outputs_m = {k: int(round(float(v) * MINOR_PER_UNIT)) for k, v in recipe.outputs.items()}
                bonuses_m = (
                    self.trade.recipe_efficiency_bonus_minor(st_rec.station_id, st_rec.recipe_id)
                    if hasattr(self.trade, "recipe_efficiency_bonus_minor")
                    else {}
                )
                for b_cid, b_add in bonuses_m.items():
                    outputs_m[b_cid] = outputs_m.get(b_cid, 0) + int(b_add)
                ext_src = str(getattr(recipe, "extraction_source", "") or "").strip()
                ext_m = int(round(float(getattr(recipe, "extraction_mass_kg", 0.0) or 0.0) * MINOR_PER_UNIT))
                while st_rec.next_run_ns <= target_ns:
                    ok, reason = self.trade.apply_recipe_exchange(
                        station_id=st_rec.station_id,
                        recipe_id=st_rec.recipe_id,
                        inputs_minor=inputs_m,
                        outputs_minor=outputs_m,
                        epoch_ns=st_rec.next_run_ns,
                        extraction_source=ext_src,
                        extraction_mass_minor=ext_m,
                    )
                    if ok:
                        st_rec.runs_completed += 1
                        st_rec.last_status = "COMPLETED"
                        self._missing_inputs_by_recipe.pop((st_rec.station_id, st_rec.recipe_id), None)
                        self._sync_missing_inputs_for_station(st_rec.station_id)
                    elif str(reason).upper() == "BLOCKED_INPUT":
                        st_rec.runs_blocked_input += 1
                        st_rec.last_status = "BLOCKED_INPUT"
                        missing = {
                            cid for cid, req_m in inputs_m.items()
                            if self.trade.available_stock_minor(st_rec.station_id, cid) < req_m
                        }
                        if missing:
                            self._missing_inputs_by_recipe[(st_rec.station_id, st_rec.recipe_id)] = missing
                        self._sync_missing_inputs_for_station(st_rec.station_id)
                    elif str(reason).upper() == "BLOCKED_RESERVE":
                        st_rec.runs_blocked_reserve += 1
                        st_rec.last_status = "BLOCKED_RESERVE"
                        self._missing_inputs_by_recipe.pop((st_rec.station_id, st_rec.recipe_id), None)
                        self._sync_missing_inputs_for_station(st_rec.station_id)
                    else:
                        st_rec.runs_blocked_cap += 1
                        st_rec.last_status = "BLOCKED_CAP"
                        self._missing_inputs_by_recipe.pop((st_rec.station_id, st_rec.recipe_id), None)
                        self._sync_missing_inputs_for_station(st_rec.station_id)
                    st_rec.next_run_ns += st_rec.cycle_ns
                self._publish_station_industry_runtime(st_rec.station_id)

        # 2. Controlled finite station upkeep (food, oxygen, medical, maintenance)
        while self.next_upkeep_ns <= target_ns:
            ep_ns = self.next_upkeep_ns
            for sid, st in sorted(self.catalogue.stations.items()):
                if not st.public_visible:
                    continue
                for cid, amt_u in self.upkeep_6h.items():
                    if amt_u <= 0.0:
                        continue
                    req_m = int(round(amt_u * MINOR_PER_UNIT))
                    taken = self.trade.consume_station_upkeep(
                        station_id=sid,
                        commodity_id=cid,
                        quantity_minor=req_m,
                        epoch_ns=ep_ns,
                    )
                    if taken < req_m:
                        self.stockouts_count += 1
                        rm = self._ensure_region_metric(self._station_region(sid))
                        rm["stockouts_count"] += 1
            self.next_upkeep_ns += UPKEEP_INTERVAL_NS

    def _scan_demand_and_generate_contracts(self, now_ns: int) -> None:
        """Scan shortages, fuel dips, blocked recipes & mission board diversity to post funded FreightContracts."""
        # Count already-open contracts by (dest_station_id, commodity_id) to avoid spamming duplicates
        open_by_dest_comm: dict[tuple[str, str], int] = {}
        active_offer_count = 0
        for ctr in self.trade.contracts.values():
            if ctr.status in ("OFFERED", "RESERVED", "ACCEPTED", "IN_PROGRESS"):
                k = (ctr.dest_station_id, ctr.commodity_id)
                open_by_dest_comm[k] = open_by_dest_comm.get(k, 0) + 1
                if ctr.status == "OFFERED":
                    active_offer_count += 1

        if active_offer_count >= 90:
            return

        candidates: list[tuple[int, str, str, str, str]] = []  # (urgency, dest_sid, comm, mission_kind, contract_type)
        comm_specs = getattr(self.trade, "commodity_specs", COMMODITY_SPECS)
        for sid, st in sorted(self.catalogue.stations.items()):
            if not st.public_visible:
                continue
            prof = self.network.stations.get(sid)
            missing_rec_inputs = self._missing_inputs_by_station.get(sid, set())
            has_surv_deficit, _ = self.trade.station_has_survival_deficit(sid, threshold_ratio=0.40) if hasattr(self.trade, "station_has_survival_deficit") else (False, [])
            watched: dict[str, int] = {
                "main_fuel_kg": 2_200_000,
                "o2_kg": 350_000,
                "potable_water_kg": 220_000,
                "rations_kg": 400_000,
                "medical_kg": 100_000,
                "repair_units": 12_000,
            }
            if prof is not None:
                for c in prof.consumes:
                    if c in comm_specs:
                        if c == "repair_units":
                            watched[c] = max(watched.get(c, 0), 15_000)
                        elif c == "hab_upgrades_lot":
                            watched[c] = max(watched.get(c, 0), 12_000)
                        else:
                            watched[c] = max(watched.get(c, 0), 350_000)
                for r in prof.recipes:
                    for c, qty_u in r.inputs.items():
                        if c in comm_specs:
                            watched[c] = max(watched.get(c, 0), int(round(qty_u * MINOR_PER_UNIT * 4)))
            for c in missing_rec_inputs:
                if c in comm_specs:
                    watched[c] = max(watched.get(c, 0), 500_000)

            for comm, target_m in watched.items():
                spec_w = comm_specs[comm]
                # Defer OPTIONAL upgrades whenever this station has an active SURVIVAL deficit (LS-02 · ADR-105)
                if spec_w.demand_tier == "OPTIONAL" and has_surv_deficit:
                    continue
                if open_by_dest_comm.get((sid, comm), 0) >= 1:
                    continue
                avail = self.trade.available_stock_minor(sid, comm)
                cap_avail = self.trade.available_capacity_minor(sid, comm)
                min_cap = 5_000 if comm in ("repair_units", "hab_upgrades_lot") else 50_000
                if avail >= target_m or cap_avail < min_cap:
                    continue
                deficit_ratio = max(1, int(round(((target_m - avail) / float(max(1, target_m))) * 100.0)))
                tier_boost = 25 if spec_w.demand_tier == "SURVIVAL" else (10 if spec_w.demand_tier == "PRODUCTIVE" else 0)
                prio = _PRIORITY_COMMODITIES.get(comm, 10) + tier_boost + deficit_ratio + (50 if comm in missing_rec_inputs else 0)
                is_shortage = (avail < (target_m // 4)) or (comm in missing_rec_inputs)
                ctype = "SHORTAGE_RUN" if is_shortage else "FREIGHT"
                if comm in ("rations_kg", "o2_kg", "potable_water_kg", "medical_kg", "main_fuel_kg"):
                    mkind = "RESUPPLY"
                elif comm in ("repair_units", "filtration_spares_kg"):
                    mkind = "MAINTENANCE"
                else:
                    mkind = "CARGO"
                candidates.append((prio, sid, comm, mkind, ctype))

        candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
        win_mult = 1.0
        if hasattr(self, "career_window_mult_fn") and callable(self.career_window_mult_fn):
            try:
                win_mult = max(0.5, float(self.career_window_mult_fn()))
            except Exception:
                win_mult = 1.0
        created_budget = max(0, 90 - active_offer_count)
        for idx_cand, (_prio, dst_sid, comm, mkind, ctype) in enumerate(candidates[: min(24, created_budget)]):
            spec = comm_specs[comm]
            if comm == "repair_units":
                qty_m = 5_000
            elif comm == "hab_upgrades_lot":
                qty_m = 4_000
            else:
                # Mix starter-sized 400 kg lots with heavy-hauler 1,600 kg bulk consignments when deficits support it (A6).
                deficit_m = max(0, int(spec.target_stock_minor) - self.trade.available_stock_minor(dst_sid, comm))
                if idx_cand % 3 == 2 and deficit_m >= 1_600_000 and comm in ("water_ice_kg", "refined_ore_kg", "raw_ore_kg", "main_fuel_kg", "volatiles_kg"):
                    qty_m = 1_600_000
                else:
                    qty_m = 400_000
            cap_m = self.trade.available_capacity_minor(dst_sid, comm)
            qty_m = min(qty_m, (cap_m // MINOR_PER_UNIT) * MINOR_PER_UNIT)
            if qty_m < 2_000:
                continue
            src_sid = self._find_supplier_for(dst_sid, comm, min_qty_minor=qty_m)
            if src_sid is None and qty_m > 400_000:
                qty_m = min(400_000, (cap_m // MINOR_PER_UNIT) * MINOR_PER_UNIT)
                src_sid = self._find_supplier_for(dst_sid, comm, min_qty_minor=qty_m)
            if src_sid is None:
                continue
            leg = self._plan_leg(src_sid, dst_sid, "fusion_torch", now_ns)
            base_days = 10 if (leg and leg.same_region) else max(28, int(math.ceil((leg.tof_s * 3.4) / 86_400.0)) if leg else 35)
            eff_days = max(3, int(round(base_days * win_mult)))
            deadline_ns = int(now_ns) + eff_days * 86_400 * NS_PER_SECOND
            dist_bonus = int(round((leg.dv_mps if leg else 2_000.0) * 0.25))
            goods_val = ((qty_m * spec.base_price_minor) // MINOR_PER_UNIT) // 5
            base_rew = max(2_500, min(1_800_000, goods_val + dist_bonus))
            if hasattr(self.trade, "compute_contract_pricing"):
                try:
                    pricing = self.trade.compute_contract_pricing(
                        src_sid,
                        dst_sid,
                        comm,
                        qty_m,
                        now_ns=now_ns,
                        deadline_ns=deadline_ns,
                        contract_type=ctype,
                    )
                    base_rew = max(base_rew, int(pricing.get("recommended_reward_minor", 0)))
                except Exception:
                    pass
            dst_p = self.trade.unit_price_minor(dst_sid, comm, now_ns=now_ns)
            scarcity_mult = max(1.0, min(1.85, float(dst_p) / float(max(1, spec.base_price_minor))))
            if ctype == "SHORTAGE_RUN":
                scarcity_mult = max(scarcity_mult, 1.25)
            reward_minor = max(2_500, min(1_800_000, int(round(base_rew * scarcity_mult))))
            self._ensure_station_liquidity(dst_sid, needed_minor=reward_minor + 10_000, epoch_ns=now_ns)
            title_prefix = "SHORTAGE RUN" if ctype == "SHORTAGE_RUN" else mkind
            ctr = self.trade.create_dynamic_contract(
                title=f"{title_prefix}: {spec.name} ({src_sid} -> {dst_sid})",
                source_station_id=src_sid,
                dest_station_id=dst_sid,
                commodity_id=comm,
                quantity_minor=qty_m,
                reward_minor=reward_minor,
                deadline_ns=deadline_ns,
                mission_kind=mkind,
                source="RELIEF" if ctype == "SHORTAGE_RUN" else "DEMAND",
                epoch_ns=int(now_ns),
                contract_type=ctype,
                demand_tier=spec.demand_tier,
                allow_partial=(ctype == "SHORTAGE_RUN"),
            )
            if ctr is not None:
                self._record_generated_contract(ctr, dst_sid)
                open_by_dest_comm[(dst_sid, comm)] = open_by_dest_comm.get((dst_sid, comm), 0) + 1

        # Also keep varied operational contracts (PATROL / SURVEY / ESCORT) offered from time to time using real consumables
        op_kinds = {ctr.mission_kind for ctr in self.trade.contracts.values() if ctr.status == "OFFERED"}
        op_specs = (
            ("PATROL", "main_fuel_kg", 250_000, "Orbital Patrol Rotation Propellant"),
            ("SURVEY", "reactor_pellets_kg", 80_000, "Deep-System Survey Probe Supply"),
            ("ESCORT", "medical_kg", 100_000, "Convoy Escort Triage Kit"),
        )
        for mkind, comm, qty_m, label in op_specs:
            if mkind in op_kinds:
                continue
            dst_list = [s.station_id for s in sorted(self.catalogue.stations.values(), key=lambda x: x.station_id) if s.public_visible]
            if len(dst_list) < 2:
                break
            dst_sid = dst_list[(now_ns // DEMAND_SCAN_INTERVAL_NS + len(op_kinds)) % len(dst_list)]
            src_sid = self._find_supplier_for(dst_sid, comm, min_qty_minor=qty_m)
            if src_sid and self.trade.available_capacity_minor(dst_sid, comm) >= qty_m:
                self._ensure_station_liquidity(dst_sid, needed_minor=25_000, epoch_ns=now_ns)
                ctr = self.trade.create_dynamic_contract(
                    title=f"{mkind}: {label} -> {dst_sid}",
                    source_station_id=src_sid,
                    dest_station_id=dst_sid,
                    commodity_id=comm,
                    quantity_minor=qty_m,
                    reward_minor=8_500,
                    deadline_ns=int(now_ns) + 21 * 86_400 * NS_PER_SECOND,
                    mission_kind=mkind,
                    source="OPERATIONS",
                    epoch_ns=int(now_ns),
                )
                if ctr is not None:
                    self._record_generated_contract(ctr, dst_sid)

    # --- NPC Ship Lifecycle & Dispatch State Machine ---
    def _flush_wait(self, rec: NpcShipRecord, now_ns: int) -> None:
        if rec.wait_started_ns > 0 and now_ns > rec.wait_started_ns:
            dt_ns = now_ns - rec.wait_started_ns
            rec.total_wait_ns += dt_ns
            dt_s = dt_ns / float(NS_PER_SECOND)
            self.total_wait_s += dt_s
            rm = self._ensure_region_metric(rec.region_id)
            rm["total_wait_s"] += dt_s
        rec.wait_started_ns = 0

    def _begin_wait(self, rec: NpcShipRecord, now_ns: int) -> None:
        if rec.wait_started_ns == 0:
            rec.wait_started_ns = int(now_ns)

    def _refresh_busy_ports(self, now_ns: int) -> None:
        busy: set[tuple[str, str]] = set()
        for n in self.scheduler.nodes.values():
            if n.fidelity == "DOCKED" and n.docked_station_id and n.docked_berth_id:
                busy.add((n.docked_station_id, n.docked_berth_id))
        if hasattr(self.trade, "_ensure_live_indexes"):
            self.trade._ensure_live_indexes()
            for br in list(self.trade._live_berths.values()):
                if br.status == "ACTIVE" and br.expires_ns > now_ns:
                    busy.add((br.station_id, br.berth_id))
        self._busy_ports_cache = busy

    def _try_dock_station_berth(self, rec: NpcShipRecord, station_id: str, now_ns: int) -> tuple[bool, str | None]:
        node = self.scheduler.nodes.get(rec.ship_id)
        if node is None:
            return False, "unknown_ship"
        if node.fidelity == "DOCKED" and node.docked_station_id == station_id:
            return True, node.docked_berth_id

        for bid in self._station_port_ids(station_id):
            if (station_id, bid) in self._busy_ports_cache:
                continue
            res_b = self.trade.reserve_berth(
                ship_id=rec.ship_id,
                station_id=station_id,
                berth_id=bid,
                principal_id=rec.principal_id,
                duration_s=3_600.0,
                purpose="NPC_FREIGHT",
            )
            if not res_b.get("ok"):
                self._busy_ports_cache.add((station_id, bid))
                continue
            br_id = str(res_b["berth_reservation"]["berth_res_id"])
            # Execute co-orbital RCS final-approach rendezvous directly to the empty reserved port collar
            port_sv = self.catalogue.port_state_bci(station_id, bid, now_ns)
            st_obj = self.catalogue.stations.get(station_id)
            if st_obj is not None:
                node.primary_body_id = st_obj.parent_body_id
            node.station_keeping_station_id = None
            node.position_m = port_sv.position_m
            node.velocity_mps = port_sv.velocity_mps
            node.q_wxyz = tuple(port_sv.q_wxyz)
            node.epoch_ns = int(now_ns)
            node.engineering.rcs_fuel_kg = max(0.0, node.engineering.rcs_fuel_kg - min(node.engineering.rcs_fuel_kg, 1.5))
            dock_r = self.scheduler.dock_ship(rec.ship_id, station_id, bid, now_ns)
            if dock_r.get("ok"):
                rec.berth_res_id = br_id
                rec.target_berth_id = bid
                self._busy_ports_cache.add((station_id, bid))
                self._flush_wait(rec, now_ns)
                return True, bid
            self.trade.release_berth_reservation(br_id, rec.ship_id)
            self._place_station_keeping_pose(node, station_id, now_ns)
        self._begin_wait(rec, now_ns)
        return False, "berth_busy"

    def _place_station_keeping_pose(self, node: HybridShipNode, station_id: str, now_ns: int) -> None:
        st = self.catalogue.stations.get(station_id)
        if st is None:
            return
        st_sv = self.catalogue.station_state_bci(station_id, int(now_ns))
        if abs(float(node.station_keeping_offset_rad)) <= 1e-9:
            node.station_keeping_offset_rad = _deterministic_staging_offset_rad(node.ship_id)
        phi = float(node.station_keeping_offset_rad)
        c, s = math.cos(phi), math.sin(phi)
        rx, ry, rz = st_sv.position_m
        vx, vy, vz = st_sv.velocity_mps
        node.primary_body_id = st.parent_body_id
        node.station_keeping_station_id = station_id
        node.position_m = (rx * c - ry * s, rx * s + ry * c, rz)
        node.velocity_mps = (vx * c - vy * s, vx * s + vy * c, vz)
        node.epoch_ns = int(now_ns)
        node.fidelity = "COAST_ANALYTIC"

    def _safe_undock_to_staging(self, rec: NpcShipRecord, station_id: str, now_ns: int) -> None:
        if rec.berth_res_id:
            self.trade.release_berth_reservation(rec.berth_res_id, rec.ship_id)
            rec.berth_res_id = None
        node = self.scheduler.nodes.get(rec.ship_id)
        if node is None or node.fidelity == "DESTROYED":
            return
        if node.fidelity == "DOCKED":
            self.scheduler.undock_ship(rec.ship_id, now_ns, push_off_mps=0.1)
        if abs(float(node.station_keeping_offset_rad)) <= 1e-9:
            node.station_keeping_offset_rad = _deterministic_staging_offset_rad(rec.ship_id)
        self._place_station_keeping_pose(node, station_id, now_ns)

    def heal_restored_staging(self, now_ns: int) -> int:
        """Heal legacy DB NPC nodes missing station-keeping offsets or overlapping on reload (PU-38)."""
        healed = 0
        for rec in sorted(self.npc_ships.values(), key=lambda x: x.ship_id):
            if rec.status not in ("IDLE", "WAIT_LOAD_BERTH", "WAIT_UNLOAD_BERTH"):
                continue
            node = self.scheduler.nodes.get(rec.ship_id)
            if node is None or node.fidelity != "COAST_ANALYTIC" or node.engineering.destroyed:
                continue
            if (
                not node.station_keeping_station_id
                or abs(float(node.station_keeping_offset_rad)) <= 1e-9
                or abs(float(node.station_keeping_offset_rad) - 0.05) < 1e-6
            ):
                node.station_keeping_offset_rad = _deterministic_staging_offset_rad(rec.ship_id)
                self._place_station_keeping_pose(node, rec.current_station_id, int(now_ns))
                healed += 1
        # De-overlap any pair of active EN_ROUTE / REPOSITIONING NPCs on the same body within < 150 m
        transit_by_body: dict[str, list[HybridShipNode]] = {}
        for rec in sorted(self.npc_ships.values(), key=lambda x: x.ship_id):
            if rec.status not in ("EN_ROUTE", "REPOSITIONING"):
                continue
            node = self.scheduler.nodes.get(rec.ship_id)
            if node is None or node.fidelity != "COAST_ANALYTIC" or node.engineering.destroyed:
                continue
            transit_by_body.setdefault(node.primary_body_id, []).append(node)
        for _bid, nodes in transit_by_body.items():
            for i in range(len(nodes)):
                a = nodes[i]
                for j in range(i + 1, len(nodes)):
                    b = nodes[j]
                    if norm(sub(a.position_m, b.position_m)) < 150.0:
                        slot = _deterministic_staging_slot(b.ship_id)
                        phi = 0.00618 * float((slot % 97) + 1)
                        c, s = math.cos(phi), math.sin(phi)
                        px, py, pz = b.position_m
                        vx, vy, vz = b.velocity_mps
                        b.position_m = (px * c - py * s, px * s + py * c, pz)
                        b.velocity_mps = (vx * c - vy * s, vx * s + vy * c, vz)
                        healed += 1
        return healed

    def _top_up_ship_services(self, rec: NpcShipRecord) -> None:
        node = self.scheduler.nodes.get(rec.ship_id)
        if node is None or node.fidelity != "DOCKED":
            return
        eng = node.engineering
        mf_need = eng.main_fuel_cap_kg * 0.90 - eng.main_fuel_kg
        if mf_need > 25.0:
            self.trade.request_service(ship_id=rec.ship_id, principal_id=rec.principal_id, request={"service": "refuel_main", "amount_kg": mf_need})
        rcs_need = eng.rcs_fuel_cap_kg * 0.90 - eng.rcs_fuel_kg
        if rcs_need > 10.0:
            self.trade.request_service(ship_id=rec.ship_id, principal_id=rec.principal_id, request={"service": "refuel_rcs", "amount_kg": rcs_need})
        o2_need = eng.o2_cap_kg * 0.90 - eng.o2_kg
        if o2_need > 5.0:
            self.trade.request_service(ship_id=rec.ship_id, principal_id=rec.principal_id, request={"service": "resupply_o2", "amount_kg": o2_need})
        if eng.hull_integrity < 0.90:
            self.trade.request_service(ship_id=rec.ship_id, principal_id=rec.principal_id, request={"service": "repair_hull"})
        if eng.thermal_tripped or eng.temp_k > 320.0:
            eng.temp_k = min(float(eng.temp_k), 320.0)
            eng.thermal_tripped = False

    def _abort_active_contract(self, rec: NpcShipRecord, *, epoch_ns: int, reason: str) -> None:
        cid = rec.assigned_contract_id
        if cid and cid in self.trade.contracts:
            ctr = self.trade.contracts[cid]
            if ctr.loaded_minor > 0:
                self.trade.return_contract_cargo_to_station(cid, rec.ship_id, station_id=ctr.source_station_id, epoch_ns=epoch_ns)
            if ctr.status in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
                self.trade.cancel_contract(contract_id=cid, ship_id=rec.ship_id, principal_id=rec.principal_id)
        rec.assigned_contract_id = None
        rec.origin_station_id = None
        rec.dest_station_id = None
        rec.cargo_commodity_id = None
        rec.route_summary["last_abort_reason"] = str(reason)

    def _revalidate_departure(
        self,
        rec: NpcShipRecord,
        src_station_id: str,
        dst_station_id: str,
        deadline_ns: int,
        now_ns: int,
    ) -> tuple[bool, CachedLeg | None, str]:
        """Re-check loaded mass, fuel reserve, station capability & contract deadline right before undocking."""
        node = self.scheduler.nodes.get(rec.ship_id)
        if node is None or node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return False, None, "ship_destroyed"
        if node.engineering.thermal_tripped or node.engineering.hull_integrity < 0.45:
            return False, None, "ship_engineering_unfit"

        leg = self._plan_leg(
            src_station_id,
            dst_station_id,
            node.profile.profile_id,
            now_ns,
            total_mass_kg=node.engineering.total_mass_kg,
        )
        if leg is None:
            return False, None, "invalid_route_stations"

        req_fuel_kg = leg.nominal_fuel_kg * 1.10  # Enforce 10% departure fuel reserve margin
        if node.fidelity == "DOCKED" and node.engineering.main_fuel_kg + 1e-6 < req_fuel_kg:
            short = min(node.engineering.main_fuel_cap_kg - node.engineering.main_fuel_kg, req_fuel_kg - node.engineering.main_fuel_kg + 20.0)
            if short > 0.0:
                self.trade.request_service(ship_id=rec.ship_id, principal_id=rec.principal_id, request={"service": "refuel_main", "amount_kg": short})

        if node.engineering.main_fuel_kg + 1e-6 < req_fuel_kg:
            return False, leg, f"insufficient_fuel_for_loaded_mass:{node.engineering.main_fuel_kg:.1f}<{req_fuel_kg:.1f}"

        eta_ns = int(now_ns) + int(round(leg.tof_s * NS_PER_SECOND))
        if eta_ns > int(deadline_ns):
            return False, leg, "route_misses_contract_deadline"

        if leg.dv_mps > 0.0 and not check_non_relativistic(leg.dv_mps):
            return False, leg, "non_relativistic_bound_exceeded"

        return True, leg, "OK"

    def _enter_transit_trajectory(self, rec: NpcShipRecord, leg: CachedLeg, now_ns: int) -> None:
        node = self.scheduler.nodes[rec.ship_id]
        src_st = self.catalogue.stations[leg.source_station_id]
        dst_st = self.catalogue.stations[leg.dest_station_id]
        self._safe_undock_to_staging(rec, leg.source_station_id, now_ns)
        node.station_keeping_station_id = None

        # Deduct physical departure burn propellant & reserve arrival braking propellant
        depart_burn = min(node.engineering.main_fuel_kg * 0.65, leg.nominal_fuel_kg * 0.55)
        node.engineering.main_fuel_kg = max(0.0, node.engineering.main_fuel_kg - depart_burn)
        node.engineering.rcs_fuel_kg = max(0.0, node.engineering.rcs_fuel_kg - min(node.engineering.rcs_fuel_kg, 4.0))
        rec.arrival_burn_fuel_kg = max(0.0, leg.nominal_fuel_kg - depart_burn)

        # Place ship on a valid physical orbital trajectory around common parent outside moon tidal wells
        if leg.same_body:
            parent_id = src_st.parent_body_id
            src_sv = self.catalogue.station_state_bci(leg.source_station_id, now_ns)
            slot = _deterministic_staging_slot(rec.ship_id)
            phi = _deterministic_staging_offset_rad(rec.ship_id)
            r_scale = 1.0 + 0.0005 * float((slot % 17) + 1)
            v_scale = 1.02 / math.sqrt(r_scale)
            c, s = math.cos(phi), math.sin(phi)
            rx, ry, rz = src_sv.position_m
            vx, vy, vz = src_sv.velocity_mps
            node.primary_body_id = parent_id
            node.position_m = ((rx * c - ry * s) * r_scale, (rx * s + ry * c) * r_scale, rz * r_scale)
            node.velocity_mps = ((vx * c - vy * s) * v_scale, (vx * s + vy * c) * v_scale, vz * v_scale)
        else:
            parent_id = self.catalogue.root_body_id
            root_id = _station_root_body(self.catalogue, src_st.parent_body_id)
            b_src = self.catalogue.body_state_sol(root_id, now_ns)
            sol_b = self.catalogue.bodies[parent_id]
            hill_r = (compute_hill_radius_m(self.catalogue, root_id) or 2.5e9) if root_id != parent_id else 2.5e9
            # Place deep-space departure cleanly outside planetary Hill sphere so helio coast avoids tidal singularity
            offset_r = max(2.5e9, hill_r * 1.45) + float((self._next_seq() % 29) + 1) * 5.0e7
            r_hat = scale(b_src.position_m, 1.0 / max(1.0, norm(b_src.position_m)))
            r_vec = add(b_src.position_m, scale(r_hat, offset_r))
            mu_sol = sol_b.gm_m3_s2
            v_circ = math.sqrt(mu_sol / max(1.0, norm(r_vec)))
            # Maintain near-circular solar velocity + tangential transit boost inside non-relativistic regime
            u_tan = (-r_vec[1], r_vec[0], 0.0)
            tan_n = max(1.0, norm(u_tan))
            v_dir = scale(u_tan, v_circ * 1.03 / tan_n)
            node.primary_body_id = parent_id
            node.position_m = r_vec
            node.velocity_mps = v_dir

        node.fidelity = "COAST_ANALYTIC"
        node.cumulative_analytic_err_m = 0.0
        rec.depart_ns = int(now_ns)
        rec.eta_ns = int(now_ns) + int(round(leg.tof_s * NS_PER_SECOND))
        rec.planned_dv_mps = float(leg.dv_mps)
        rec.planned_fuel_kg = float(leg.nominal_fuel_kg)
        rec.status = "EN_ROUTE"
        rec.route_summary = {
            "source_station_id": leg.source_station_id,
            "dest_station_id": leg.dest_station_id,
            "dv_mps": round(leg.dv_mps, 2),
            "tof_s": round(leg.tof_s, 1),
            "depart_ns": int(rec.depart_ns),
            "eta_ns": int(rec.eta_ns),
        }
        self.npc_dispatches += 1
        rm = self._ensure_region_metric(rec.region_id)
        rm["npc_dispatches"] += 1

    def _dispatch_idle_ships(self, now_ns: int) -> None:
        if len(self._unmatched_ctr_until) > 256:
            self._unmatched_ctr_until = {
                cid: until for cid, until in self._unmatched_ctr_until.items() if until > now_ns
            }
        offered = [
            c for c in self.trade.contracts.values()
            if c.status == "OFFERED"
            and c.standing_series_id is None
            and c.deadline_ns > now_ns + 7_200 * NS_PER_SECOND
            and self._unmatched_ctr_until.get(c.contract_id, 0) <= now_ns
        ]
        if not offered:
            return

        # Prioritize critical propellant/life-support/replacement/salvage contracts cleanly
        def _ctr_rank(c: Any) -> tuple[int, int, int, str]:
            mk_w = {"LOSS_REPLACEMENT": 0, "LOSS_RECOVERY": 1, "RESCUE": 2, "RELIEF": 3,
                    "RESUPPLY": 4, "MAINTENANCE": 5}.get(c.source, 6)
            fuel_p = 0 if c.commodity_id == "main_fuel_kg" else 1
            return (mk_w, fuel_p, -int(c.reward_minor), c.contract_id)

        offered.sort(key=_ctr_rank)
        idle_ships = [
            r for r in self.npc_ships.values()
            if r.status == "IDLE" and r.assigned_contract_id is None and r.next_action_ns <= now_ns
        ]
        idle_ships.sort(key=lambda r: (r.trips_completed, r.ship_id))
        if not idle_ships:
            return

        comm_specs = getattr(self.trade, "commodity_specs", COMMODITY_SPECS)
        isp_by_drive = {pid: get_propulsion_profile(pid).isp_s for pid in {r.drive_profile for r in idle_ships}}
        eligible_idle: list[tuple[NpcShipRecord, HybridShipNode, float]] = []
        for r in idle_ships:
            n = self.scheduler.nodes.get(r.ship_id)
            if (
                n is not None
                and n.fidelity != "DESTROYED"
                and not n.engineering.destroyed
                and not n.engineering.thermal_tripped
                and n.engineering.hull_integrity >= 0.45
            ):
                eligible_idle.append((r, n, float(n.engineering.total_mass_kg)))
        if not eligible_idle:
            return

        used_ships: set[str] = set()
        for ctr in offered:
            if len(used_ships) >= len(eligible_idle):
                break
            req_kg = float(ctr.quantity_minor) * comm_specs[ctr.commodity_id].kg_per_minor_unit
            src_reg = self._station_region(ctr.source_station_id)
            dst_reg = self._station_region(ctr.dest_station_id)
            same_reg_haul = (src_reg == dst_reg)
            origin_fuel_kg = self.trade.available_stock_minor(ctr.source_station_id, "main_fuel_kg") / float(MINOR_PER_UNIT)
            base_haul_by_drive: dict[str, CachedLeg | None] = {}
            base_repos_cache: dict[tuple[str, str], CachedLeg | None] = {}

            best_cand: tuple[float, NpcShipRecord, CachedLeg, CachedLeg | None] | None = None
            for rec, node, ship_mass_kg in eligible_idle:
                if rec.ship_id in used_ships:
                    continue
                if node.engineering.cargo_cap_kg + 1e-6 < req_kg:
                    continue
                # Early cheap filter before leg planner: short-range craft never cross regions empty or interplanetary
                if not same_reg_haul and rec.ship_class in ("COURIER", "REGIONAL_FREIGHTER"):
                    continue
                if rec.current_station_id != ctr.source_station_id and rec.region_id != src_reg and rec.ship_class in ("COURIER", "REGIONAL_FREIGHTER"):
                    continue

                drv = rec.drive_profile
                isp_s = isp_by_drive[drv]
                repos_base: CachedLeg | None = None
                repos_fuel_kg = 0.0
                if rec.current_station_id != ctr.source_station_id:
                    rk = (rec.current_station_id, drv)
                    if rk not in base_repos_cache:
                        base_repos_cache[rk] = self._plan_leg(
                            rec.current_station_id,
                            ctr.source_station_id,
                            drv,
                            now_ns,
                        )
                    repos_base = base_repos_cache[rk]
                    if repos_base is None:
                        continue
                    repos_fuel_kg = propellant_required_kg(ship_mass_kg, repos_base.dv_mps, isp_s)
                    if repos_fuel_kg * 1.15 > node.engineering.main_fuel_kg:
                        continue

                if drv not in base_haul_by_drive:
                    base_haul_by_drive[drv] = self._plan_leg(
                        ctr.source_station_id,
                        ctr.dest_station_id,
                        drv,
                        now_ns,
                    )
                haul_base = base_haul_by_drive[drv]
                if haul_base is None:
                    continue
                haul_fuel_kg = propellant_required_kg(ship_mass_kg + req_kg, haul_base.dv_mps, isp_s)

                # Check fuel tank physical envelope AND origin fuel stock reachability before locking contract
                max_loaded_fuel = node.engineering.main_fuel_cap_kg
                if haul_fuel_kg * 1.12 > max_loaded_fuel:
                    continue
                max_tank_after_origin_refuel = min(max_loaded_fuel, node.engineering.main_fuel_kg + origin_fuel_kg)
                if haul_fuel_kg * 1.12 > max_tank_after_origin_refuel:
                    continue
                tot_tof = haul_base.tof_s + (repos_base.tof_s if repos_base else 0.0)
                if now_ns + int(round((tot_tof + 7_200.0) * NS_PER_SECOND)) > ctr.deadline_ns:
                    continue

                loc_bonus = 0.0 if rec.current_station_id == ctr.source_station_id else (20_000.0 if rec.region_id == src_reg else 90_000.0)
                if src_reg != dst_reg and rec.ship_class == "TORCH_LINER":
                    loc_bonus -= 5_000.0
                score = loc_bonus + tot_tof + haul_base.dv_mps
                if best_cand is None or score < best_cand[0]:
                    haul_leg = CachedLeg(
                        source_station_id=haul_base.source_station_id,
                        dest_station_id=haul_base.dest_station_id,
                        drive_profile=haul_base.drive_profile,
                        epoch_bucket_ns=haul_base.epoch_bucket_ns,
                        common_parent_id=haul_base.common_parent_id,
                        dv_mps=haul_base.dv_mps,
                        tof_s=haul_base.tof_s,
                        nominal_fuel_kg=haul_fuel_kg,
                        same_body=haul_base.same_body,
                        same_region=haul_base.same_region,
                    )
                    repos_leg = (
                        CachedLeg(
                            source_station_id=repos_base.source_station_id,
                            dest_station_id=repos_base.dest_station_id,
                            drive_profile=repos_base.drive_profile,
                            epoch_bucket_ns=repos_base.epoch_bucket_ns,
                            common_parent_id=repos_base.common_parent_id,
                            dv_mps=repos_base.dv_mps,
                            tof_s=repos_base.tof_s,
                            nominal_fuel_kg=repos_fuel_kg,
                            same_body=repos_base.same_body,
                            same_region=repos_base.same_region,
                        )
                        if repos_base is not None
                        else None
                    )
                    best_cand = (score, rec, haul_leg, repos_leg)

            if best_cand is None:
                self._unmatched_ctr_until[ctr.contract_id] = int(now_ns) + 7_200 * NS_PER_SECOND
                continue
            _, rec, haul_leg, repos_leg = best_cand
            acc = self.trade.accept_contract(
                contract_id=ctr.contract_id,
                ship_id=rec.ship_id,
                principal_id=rec.principal_id,
            )
            if not acc.get("ok"):
                continue

            used_ships.add(rec.ship_id)
            rec.assigned_contract_id = ctr.contract_id
            rec.origin_station_id = ctr.source_station_id
            rec.dest_station_id = ctr.dest_station_id
            rec.cargo_commodity_id = ctr.commodity_id
            if repos_leg is not None and rec.current_station_id != ctr.source_station_id:
                rec.status = "REPOSITIONING"
                self._enter_transit_trajectory(rec, repos_leg, now_ns)
                # Note: override EN_ROUTE -> REPOSITIONING marker cleanly via status + dest
                rec.status = "REPOSITIONING"
                rec.route_summary["phase"] = "DEADHEAD_TO_SOURCE"
            else:
                rec.status = "WAIT_LOAD_BERTH"
                rec.next_action_ns = now_ns

    def _step_ships(self, now_ns: int) -> None:
        self._refresh_busy_ports(now_ns)
        for sid in sorted(self.npc_ships.keys()):
            rec = self.npc_ships[sid]
            node = self.scheduler.nodes.get(sid)
            if node is None or rec.status in ("DESTROYED", "RETIRED"):
                continue
            if node.fidelity == "DESTROYED" or node.engineering.destroyed:
                self.on_ship_destroyed(sid, now_ns, node.engineering.destroy_reason or "destroyed")
                continue

            if rec.status == "IDLE" and (node.engineering.hull_integrity < 0.45 or node.engineering.thermal_tripped):
                if rec.next_action_ns <= now_ns:
                    ok_dock, _ = self._try_dock_station_berth(rec, rec.current_station_id, now_ns)
                    if ok_dock:
                        self._top_up_ship_services(rec)
                        self._safe_undock_to_staging(rec, rec.current_station_id, now_ns)
                    rec.next_action_ns = now_ns + 900 * NS_PER_SECOND
                continue

            if rec.status == "REPOSITIONING":
                if now_ns < rec.eta_ns:
                    continue
                node.engineering.main_fuel_kg = max(0.0, node.engineering.main_fuel_kg - min(node.engineering.main_fuel_kg, rec.arrival_burn_fuel_kg))
                rec.arrival_burn_fuel_kg = 0.0
                src_sid = rec.origin_station_id or rec.current_station_id
                rec.current_station_id = src_sid
                rec.region_id = self._station_region(src_sid)
                st = self.catalogue.stations.get(src_sid)
                if st is not None:
                    self._place_station_keeping_pose(node, src_sid, now_ns)
                rec.status = "WAIT_LOAD_BERTH"
                rec.next_action_ns = now_ns

            if rec.status == "WAIT_LOAD_BERTH":
                if rec.next_action_ns > now_ns:
                    continue
                cid = rec.assigned_contract_id
                ctr = self.trade.contracts.get(cid or "")
                if ctr is None or ctr.status not in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
                    self._abort_active_contract(rec, epoch_ns=now_ns, reason="contract_no_longer_active")
                    self._flush_wait(rec, now_ns)
                    rec.status = "IDLE"
                    continue
                ok_dock, _ = self._try_dock_station_berth(rec, ctr.source_station_id, now_ns)
                if not ok_dock:
                    rec.next_action_ns = now_ns + 900 * NS_PER_SECOND
                    continue
                self._top_up_ship_services(rec)
                tr_res = self.trade.execute_trade(
                    ship_id=rec.ship_id,
                    principal_id=rec.principal_id,
                    action="load_contract",
                    contract_id=ctr.contract_id,
                    immediate=False,
                )
                if not tr_res.get("ok") and tr_res.get("reason") != "contract_already_loaded":
                    self._abort_active_contract(rec, epoch_ns=now_ns, reason=str(tr_res.get("reason", "load_failed")))
                    self._safe_undock_to_staging(rec, ctr.source_station_id, now_ns)
                    rec.status = "IDLE"
                    continue
                rec.status = "LOADING"
                rec.next_action_ns = now_ns + 120 * NS_PER_SECOND

            if rec.status == "LOADING":
                if rec.next_action_ns > now_ns:
                    continue
                cid = rec.assigned_contract_id
                ctr = self.trade.contracts.get(cid or "")
                if ctr is None or ctr.status not in ("ACCEPTED", "IN_PROGRESS"):
                    src_sid = rec.origin_station_id or rec.current_station_id
                    self._abort_active_contract(rec, epoch_ns=now_ns, reason="contract_expired_during_load")
                    self._safe_undock_to_staging(rec, src_sid, now_ns)
                    rec.status = "IDLE"
                    continue
                active_loads = [
                    j for j in self.trade.transfer_jobs.values()
                    if j.status == "ACTIVE" and j.ship_id == rec.ship_id and j.direction == "LOAD"
                ]
                if active_loads or ctr.loaded_minor < ctr.quantity_minor:
                    rec.next_action_ns = now_ns + 300 * NS_PER_SECOND
                    continue
                # Mandatory departure-time route & tank/mass revalidation BEFORE undocking!
                ok_dep, leg, dep_err = self._revalidate_departure(rec, ctr.source_station_id, ctr.dest_station_id, ctr.deadline_ns, now_ns)
                if not ok_dep or leg is None:
                    self.route_revalidations_failed += 1
                    rm = self._ensure_region_metric(rec.region_id)
                    rm["route_revalidations_failed"] += 1
                    rec.trips_failed += 1
                    self.contracts_failed += 1
                    rm["contracts_failed"] += 1
                    rec.route_summary["last_revalidation_error"] = dep_err
                    self._abort_active_contract(rec, epoch_ns=now_ns, reason=dep_err)
                    self._safe_undock_to_staging(rec, ctr.source_station_id, now_ns)
                    rec.status = "IDLE"
                    rec.next_action_ns = now_ns + 1_800 * NS_PER_SECOND
                    continue
                self._enter_transit_trajectory(rec, leg, now_ns)
                continue

            if rec.status == "EN_ROUTE":
                if now_ns < rec.eta_ns:
                    continue
                node.engineering.main_fuel_kg = max(0.0, node.engineering.main_fuel_kg - min(node.engineering.main_fuel_kg, rec.arrival_burn_fuel_kg))
                rec.arrival_burn_fuel_kg = 0.0
                dst_sid = rec.dest_station_id or rec.current_station_id
                rec.current_station_id = dst_sid
                rec.region_id = self._station_region(dst_sid)
                st = self.catalogue.stations.get(dst_sid)
                if st is not None:
                    self._place_station_keeping_pose(node, dst_sid, now_ns)
                rec.status = "WAIT_UNLOAD_BERTH"
                rec.next_action_ns = now_ns

            if rec.status == "WAIT_UNLOAD_BERTH":
                if rec.next_action_ns > now_ns:
                    continue
                cid = rec.assigned_contract_id
                ctr = self.trade.contracts.get(cid or "")
                dst_sid = ctr.dest_station_id if ctr else (rec.dest_station_id or rec.current_station_id)
                if ctr is None or ctr.status not in ("ACCEPTED", "IN_PROGRESS"):
                    self._flush_wait(rec, now_ns)
                    self._abort_active_contract(rec, epoch_ns=now_ns, reason="contract_invalid_at_arrival")
                    rec.status = "IDLE"
                    continue
                ok_dock, _ = self._try_dock_station_berth(rec, dst_sid, now_ns)
                if not ok_dock:
                    rec.next_action_ns = now_ns + 900 * NS_PER_SECOND
                    continue
                un_res = self.trade.execute_trade(
                    ship_id=rec.ship_id,
                    principal_id=rec.principal_id,
                    action="unload_contract",
                    contract_id=ctr.contract_id,
                    immediate=False,
                )
                if not un_res.get("ok"):
                    self._abort_active_contract(rec, epoch_ns=now_ns, reason=str(un_res.get("reason", "unload_failed")))
                    self._safe_undock_to_staging(rec, dst_sid, now_ns)
                    rec.status = "IDLE"
                    continue
                rec.status = "UNLOADING"
                rec.next_action_ns = now_ns + 120 * NS_PER_SECOND

            if rec.status == "UNLOADING":
                if rec.next_action_ns > now_ns:
                    continue
                cid = rec.assigned_contract_id
                ctr = self.trade.contracts.get(cid or "")
                dst_sid = ctr.dest_station_id if ctr else (rec.dest_station_id or rec.current_station_id)
                active_unloads = [
                    j for j in self.trade.transfer_jobs.values()
                    if j.status == "ACTIVE" and j.ship_id == rec.ship_id and j.direction == "UNLOAD"
                ]
                if active_unloads:
                    rec.next_action_ns = now_ns + 300 * NS_PER_SECOND
                    continue
                self._top_up_ship_services(rec)
                self._safe_undock_to_staging(rec, dst_sid, now_ns)
                if ctr is not None and ctr.status == "COMPLETED":
                    rec.trips_completed += 1
                    rec.revenue_earned_minor += int(ctr.reward_minor)
                    self.contracts_completed += 1
                    rm = self._ensure_region_metric(self._station_region(dst_sid))
                    rm["contracts_completed"] += 1
                else:
                    rec.trips_failed += 1
                    self.contracts_failed += 1
                    rm = self._ensure_region_metric(self._station_region(dst_sid))
                    rm["contracts_failed"] += 1
                rec.assigned_contract_id = None
                rec.origin_station_id = None
                rec.dest_station_id = None
                rec.cargo_commodity_id = None
                rec.status = "IDLE"
                rec.next_action_ns = now_ns + 900 * NS_PER_SECOND

    def _step_fleet_policy(self, now_ns: int) -> None:
        """Maintain bounded shipyard construction / attrition / retirement across Sol."""
        active_npcs = [r for r in self.npc_ships.values() if r.status not in ("DESTROYED", "RETIRED")]
        # Construct replacement freighters at stocked DRYDOCK_MFG / SHIPYARD stations if fleet dropped cleanly under target
        if self.ships_lost > self.ships_constructed and len(active_npcs) < MAX_NPC_POPULATION:
            shipyards = [
                sid for sid, p in sorted(self.network.stations.items())
                if p.archetype in ("DRYDOCK_MFG", "SHIPYARD")
                and self.trade.available_stock_minor(sid, "machine_parts_kg") >= 200_000
                and self.trade.available_stock_minor(sid, "repair_units") >= 2_000
            ]
            if shipyards:
                yd_sid = shipyards[(self._next_seq() + self.ships_constructed) % len(shipyards)]
                new_id = f"npc_yd_{yd_sid[:8]}_{self._next_seq():04d}"
                prof = self.network.stations[yd_sid]
                rec = self._spawn_npc_vessel(
                    ship_id=new_id,
                    home_station_id=yd_sid,
                    ship_class="REGIONAL_FREIGHTER",
                    faction=prof.faction,
                    epoch_ns=now_ns,
                    from_treasury=True,
                )
                if rec is not None:
                    self.trade.consume_station_upkeep(
                        station_id=yd_sid,
                        commodity_id="machine_parts_kg",
                        quantity_minor=200_000,
                        epoch_ns=now_ns,
                        reason=f"npc_ship_construction:{new_id}",
                    )
                    self.trade.consume_station_upkeep(
                        station_id=yd_sid,
                        commodity_id="repair_units",
                        quantity_minor=2_000,
                        epoch_ns=now_ns,
                        reason=f"npc_ship_construction:{new_id}",
                    )
                    self.ships_constructed += 1

    # --- Chronological Tick Execution ---
    def advance_to(
        self,
        target_ns: int,
        *,
        runtime: Any = None,
        drive_scheduler: bool = False,
        sync_all_nodes: bool = True,
    ) -> None:
        """Advance finite station recipes, upkeep, demand contracts & persistent NPC dispatches to `target_ns`."""
        target_ns = int(target_ns)
        if target_ns <= self.last_step_ns:
            return
        if not self.enabled and not self.npc_ships:
            self.last_step_ns = target_ns
            return
        if not self.npc_ships and not self.recipe_states:
            self.last_step_ns = target_ns
            return

        cur = max(0, self.last_step_ns)
        # Step through intermediate events cleanly even if caller advances by multi-day steps
        while cur < target_ns:
            cand = [target_ns, cur + DISPATCH_INTERVAL_NS]
            if self.next_upkeep_ns > cur:
                cand.append(self.next_upkeep_ns)
            if self.next_demand_ns > cur:
                cand.append(self.next_demand_ns)
            if self.next_policy_ns > cur:
                cand.append(self.next_policy_ns)
            for rec in self.npc_ships.values():
                if rec.status in ("DESTROYED", "RETIRED"):
                    continue
                if rec.status in ("EN_ROUTE", "REPOSITIONING") and rec.eta_ns > cur:
                    cand.append(rec.eta_ns)
                elif rec.next_action_ns > cur:
                    cand.append(rec.next_action_ns)
            nxt = min(target_ns, min(t for t in cand if t > cur))

            if drive_scheduler:
                self.scheduler.advance_all(nxt)
            self.trade.advance_to(nxt, runtime=runtime)

            # Check for any newly destroyed NPC vessels detected by scheduler/engineering
            for sid, rec in sorted(self.npc_ships.items()):
                if rec.status in ("DESTROYED", "RETIRED"):
                    continue
                node = self.scheduler.nodes.get(sid)
                if node is not None and (node.fidelity == "DESTROYED" or node.engineering.destroyed):
                    self.on_ship_destroyed(sid, nxt, node.engineering.destroy_reason or "destroyed", runtime=runtime)

            self._step_recipes_and_upkeep(nxt)
            if self.next_demand_ns <= nxt:
                self._scan_demand_and_generate_contracts(nxt)
                while self.next_demand_ns <= nxt:
                    self.next_demand_ns += DEMAND_SCAN_INTERVAL_NS
            self._step_ships(nxt)
            if self.next_dispatch_ns <= nxt:
                self._dispatch_idle_ships(nxt)
                while self.next_dispatch_ns <= nxt:
                    self.next_dispatch_ns += DISPATCH_INTERVAL_NS
            if self.next_policy_ns <= nxt:
                self._step_fleet_policy(nxt)
                while self.next_policy_ns <= nxt:
                    self.next_policy_ns += FLEET_POLICY_INTERVAL_NS
            cur = nxt
        # Keep active NPC nodes synchronized cleanly to target_ns after mid-step state transitions
        if sync_all_nodes:
            for sid in sorted(self.npc_ships.keys()):
                node = self.scheduler.nodes.get(sid)
                if node is not None and node.fidelity not in ("DESTROYED", "RETIRED") and int(node.epoch_ns) < target_ns:
                    self.scheduler._advance_single_node(node, target_ns)
        self.last_step_ns = target_ns

    # --- FoW-Safe Aggregate Telemetry & Persistence ---
    def public_summary(self) -> dict[str, Any]:
        """Return FoW-safe aggregate regional economy & logistics traffic telemetry (never leaks hidden NPC IDs)."""
        status_counts: dict[str, int] = {}
        active_by_region: dict[str, int] = {}
        en_route_by_region: dict[str, int] = {}
        drive_mix: dict[str, int] = {}
        total_trips = 0
        for rec in self.npc_ships.values():
            status_counts[rec.status] = status_counts.get(rec.status, 0) + 1
            drive_mix[rec.drive_profile] = drive_mix.get(rec.drive_profile, 0) + 1
            total_trips += int(rec.trips_completed)
            if rec.status not in ("DESTROYED", "RETIRED"):
                active_by_region[rec.region_id] = active_by_region.get(rec.region_id, 0) + 1
            if rec.status in ("EN_ROUTE", "REPOSITIONING"):
                en_route_by_region[rec.region_id] = en_route_by_region.get(rec.region_id, 0) + 1

        recipes_completed = sum(r.runs_completed for r in self.recipe_states.values())
        recipes_blocked_input = sum(r.runs_blocked_input for r in self.recipe_states.values())
        recipes_blocked_cap = sum(r.runs_blocked_cap for r in self.recipe_states.values())
        recipes_blocked_reserve = sum(r.runs_blocked_reserve for r in self.recipe_states.values())
        active_vessels = sum(1 for r in self.npc_ships.values() if r.status not in ("DESTROYED", "RETIRED"))

        regions_out: list[dict[str, Any]] = []
        refuel = self.verify_regional_refuelling_chains()
        for rid in sorted(set(self.region_metrics.keys()) | set(refuel["regions"].keys())):
            rm = self.region_metrics.get(rid, {})
            rf = refuel["regions"].get(rid, {})
            regions_out.append({
                "region_id": rid,
                "active_vessels": active_by_region.get(rid, 0),
                "en_route_vessels": en_route_by_region.get(rid, 0),
                "stockouts_count": int(rm.get("stockouts_count", 0)),
                "contracts_generated": int(rm.get("contracts_generated", 0)),
                "contracts_completed": int(rm.get("contracts_completed", 0)),
                "contracts_failed": int(rm.get("contracts_failed", 0)),
                "npc_dispatches": int(rm.get("npc_dispatches", 0)),
                "route_revalidations_failed": int(rm.get("route_revalidations_failed", 0)),
                "total_wait_s": round(float(rm.get("total_wait_s", 0.0)), 2),
                "refuel_chain_ok": bool(rf.get("refuel_chain_ok", True)),
            })

        return {
            "ok": True,
            "enabled": bool(self.enabled),
            "version": LOGISTICS_VERSION,
            "sim_time_ns": int(self.last_step_ns),
            "total_npc_vessels": len(self.npc_ships),
            "active_npc_vessels": active_vessels,
            "status_counts": status_counts,
            "drive_mix": drive_mix,
            "trips_completed": total_trips,
            "npc_dispatches": int(self.npc_dispatches),
            "stockouts_count": int(self.stockouts_count),
            "contracts_generated": int(self.contracts_generated),
            "contracts_completed": int(self.contracts_completed),
            "contracts_failed": int(self.contracts_failed),
            "route_revalidations_failed": int(self.route_revalidations_failed),
            "total_wait_s": round(float(self.total_wait_s), 2),
            "ships_constructed": int(self.ships_constructed),
            "ships_retired": int(self.ships_retired),
            "ships_lost": int(self.ships_lost),
            "recipes_completed": int(recipes_completed),
            "recipes_blocked_input": int(recipes_blocked_input),
            "recipes_blocked_cap": int(recipes_blocked_cap),
            "recipes_blocked_reserve": int(recipes_blocked_reserve),
            "station_reserves_remaining_kg": round(
                sum(int(v) for v in getattr(self.trade, "station_reserves", {}).values()) / float(MINOR_PER_UNIT), 1
            ),
            "phantom_replenishments": int(self.trade.phantom_replenishments),
            "refuelling_chains_ok": bool(refuel["ok"]),
            "missing_refuel_regions": list(refuel["missing_regions"]),
            "regions": regions_out,
        }

    def export_state(self) -> dict[str, Any]:
        return {
            "version": LOGISTICS_VERSION,
            "enabled": bool(self.enabled),
            "seed": int(self.seed),
            "last_step_ns": int(self.last_step_ns),
            "next_upkeep_ns": int(self.next_upkeep_ns),
            "next_demand_ns": int(self.next_demand_ns),
            "next_dispatch_ns": int(self.next_dispatch_ns),
            "next_policy_ns": int(self.next_policy_ns),
            "seq": int(self._seq),
            "stockouts_count": int(self.stockouts_count),
            "contracts_generated": int(self.contracts_generated),
            "contracts_completed": int(self.contracts_completed),
            "contracts_failed": int(self.contracts_failed),
            "npc_dispatches": int(self.npc_dispatches),
            "route_revalidations_failed": int(self.route_revalidations_failed),
            "total_wait_s": float(self.total_wait_s),
            "ships_constructed": int(self.ships_constructed),
            "ships_retired": int(self.ships_retired),
            "ships_lost": int(self.ships_lost),
            "region_metrics": {k: dict(v) for k, v in sorted(self.region_metrics.items())},
            "npc_ships": [self.npc_ships[k].to_dict() for k in sorted(self.npc_ships.keys())],
            "recipe_states": [self.recipe_states[k].to_dict() for k in sorted(self.recipe_states.keys())],
            "leg_cache": [v.to_dict() for v in self._leg_cache.values()],
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        if not isinstance(saved, dict):
            return
        self.seed = int(saved.get("seed", self.seed))
        self.last_step_ns = int(saved.get("last_step_ns", 0))
        self.enabled = bool(saved.get("enabled", bool(saved.get("npc_ships"))))
        self.next_upkeep_ns = int(saved.get("next_upkeep_ns", UPKEEP_INTERVAL_NS))
        self.next_demand_ns = int(saved.get("next_demand_ns", 0))
        self.next_dispatch_ns = int(saved.get("next_dispatch_ns", 0))
        self.next_policy_ns = int(saved.get("next_policy_ns", FLEET_POLICY_INTERVAL_NS))
        self._seq = int(saved.get("seq", 0))
        self.stockouts_count = int(saved.get("stockouts_count", 0))
        self.contracts_generated = int(saved.get("contracts_generated", 0))
        self.contracts_completed = int(saved.get("contracts_completed", 0))
        self.contracts_failed = int(saved.get("contracts_failed", 0))
        self.npc_dispatches = int(saved.get("npc_dispatches", 0))
        self.route_revalidations_failed = int(saved.get("route_revalidations_failed", 0))
        self.total_wait_s = float(saved.get("total_wait_s", 0.0))
        self.ships_constructed = int(saved.get("ships_constructed", 0))
        self.ships_retired = int(saved.get("ships_retired", 0))
        self.ships_lost = int(saved.get("ships_lost", 0))
        self.region_metrics = {str(k): dict(v) for k, v in (saved.get("region_metrics") or {}).items()}
        self.npc_ships = {str(s["ship_id"]): NpcShipRecord.from_dict(s) for s in saved.get("npc_ships", ())}
        for sid_bg in self.npc_ships:
            bg_node = self.scheduler.nodes.get(sid_bg)
            if bg_node is not None:
                bg_node.is_background_logistics = True
        self.recipe_states = {}
        for r in saved.get("recipe_states", ()):
            st = StationRecipeState.from_dict(r)
            self.recipe_states[(st.station_id, st.recipe_id)] = st
        self._init_recipes_from_network()
        self._missing_inputs_by_recipe = {}
        self._missing_inputs_by_station.clear()
        for (r_sid, r_id), st_rec in self.recipe_states.items():
            if st_rec.last_status == "BLOCKED_INPUT":
                prof = self.network.stations.get(r_sid)
                rec = next((x for x in prof.recipes if x.recipe_id == r_id), None) if prof is not None else None
                if rec is not None:
                    miss = {
                        cid for cid, req_u in rec.inputs.items()
                        if self.trade.available_stock_minor(r_sid, cid) < int(round(float(req_u) * MINOR_PER_UNIT))
                    }
                    if miss:
                        self._missing_inputs_by_recipe[(r_sid, r_id)] = miss
                        self._sync_missing_inputs_for_station(r_sid)
        if hasattr(self.trade, "_blocked_recipe_inputs"):
            self.trade._blocked_recipe_inputs = self._missing_inputs_by_station
        if hasattr(self.trade, "_on_arrival_unblock_cb"):
            self.trade._on_arrival_unblock_cb = self._on_commodity_arrival
        self._publish_station_industry_runtime()
        self._leg_cache = OrderedDict()
        for lc in saved.get("leg_cache", ())[:ROUTE_CACHE_MAX_ENTRIES]:
            leg = CachedLeg.from_dict(lc)
            self._leg_cache[(leg.source_station_id, leg.dest_station_id, leg.drive_profile, leg.epoch_bucket_ns)] = leg

    @classmethod
    def from_saved(
        cls,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        trade: PhysicalTradeEngine,
        *,
        registry: UniverseRegistry | None = None,
        universe_id: str = "ceres_persistent_01",
        saved: dict[str, Any] | None = None,
    ) -> NpcLogisticsDirector:
        obj = cls(catalogue, scheduler, trade, registry=registry, universe_id=universe_id)
        if isinstance(saved, dict):
            obj.restore_state(saved)
        return obj

    def sync_to_sqlite(self, conn: Any, universe_id: str) -> None:
        uid = str(universe_id)
        conn.execute("DELETE FROM npc_ships WHERE universe_id=?", (uid,))
        conn.execute("DELETE FROM station_recipes WHERE universe_id=?", (uid,))
        conn.execute("DELETE FROM logistics_metrics WHERE universe_id=?", (uid,))

        status_sql_map = {
            "WAIT_LOAD_BERTH": "WAITING_BERTH",
            "WAIT_UNLOAD_BERTH": "WAITING_BERTH",
            "REPOSITIONING": "EN_ROUTE",
        }
        role_valid = {"HAULER", "REFUELLER", "SALVAGE", "PATROL"}
        npc_rows = [
            (
                uid, r.ship_id, r.home_station_id, r.region_id, r.faction, r.drive_profile,
                r.role if r.role in role_valid else "HAULER",
                status_sql_map.get(r.status, r.status),
                r.assigned_contract_id, r.origin_station_id, r.dest_station_id, r.cargo_commodity_id,
                int(r.depart_ns), int(r.eta_ns), int(r.wait_started_ns), int(r.total_wait_ns),
                int(r.trips_completed), int(r.trips_failed), _canonical_json(r.route_summary),
            )
            for r in sorted(self.npc_ships.values(), key=lambda x: x.ship_id)
        ]
        if npc_rows:
            conn.executemany(
                """INSERT INTO npc_ships(
                    universe_id, ship_id, home_station_id, region_id, faction, drive_profile, role,
                    status, assigned_contract_id, origin_station_id, dest_station_id, cargo_commodity_id,
                    depart_ns, eta_ns, wait_started_ns, total_wait_ns, trips_completed, trips_failed, route_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                npc_rows,
            )
        recipe_rows = [
            (
                uid, rs.station_id, rs.recipe_id, int(rs.cycle_ns), int(rs.next_run_ns),
                int(rs.runs_completed), int(rs.runs_blocked_input), int(rs.runs_blocked_cap), rs.last_status,
            )
            for rs in sorted(self.recipe_states.values(), key=lambda x: (x.station_id, x.recipe_id))
        ]
        if recipe_rows:
            conn.executemany(
                """INSERT INTO station_recipes(
                    universe_id, station_id, recipe_id, cycle_ns, next_run_ns,
                    runs_completed, runs_blocked_input, runs_blocked_cap, last_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                recipe_rows,
            )
        summary = self.public_summary()
        summary_json = _canonical_json(summary)
        metric_rows = [
            (
                uid, int(self.last_step_ns), "ALL",
                int(self.stockouts_count), int(self.contracts_generated), int(self.contracts_completed),
                int(self.contracts_failed), int(self.npc_dispatches), int(self.route_revalidations_failed),
                float(self.total_wait_s), int(self.trade.phantom_replenishments), summary_json,
            )
        ]
        for reg_row in summary.get("regions", ()):
            rid = str(reg_row.get("region_id", ""))
            if not rid or rid == "ALL":
                continue
            metric_rows.append((
                uid, int(self.last_step_ns), rid,
                int(reg_row.get("stockouts_count", 0)),
                int(reg_row.get("contracts_generated", 0)),
                int(reg_row.get("contracts_completed", 0)),
                int(reg_row.get("contracts_failed", 0)),
                int(reg_row.get("npc_dispatches", 0)),
                int(reg_row.get("route_revalidations_failed", 0)),
                float(reg_row.get("total_wait_s", 0.0)),
                int(self.trade.phantom_replenishments),
                _canonical_json(reg_row),
            ))
        conn.executemany(
            """INSERT INTO logistics_metrics(
                universe_id, metric_epoch_ns, region_id, stockouts_count, contracts_generated,
                contracts_completed, contracts_failed, npc_dispatches, route_revalidations_failed,
                total_wait_s, phantom_replenishments, report_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            metric_rows,
        )
