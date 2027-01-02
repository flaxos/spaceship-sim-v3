"""Physical trade, finite station/ship inventories, berth/stock reservations, escrow & ledger settlement (PU-10, A16, A23, A25, A31)."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
import sqlite3
from typing import Any, Callable
import uuid

from ..hulls import (
    LOADOUT_PRESETS,
    apply_loadout_to_hull,
    get_loadout_preset,
    is_valid_hull,
    is_valid_loadout,
    list_all_hulls,
    list_all_loadouts,
    load_hull,
)
from ..motion import norm, sub
from .clock import NS_PER_SECOND
from .ephemeris import CelestialCatalogue
from .propulsion import (
    DRIVE_REFIT_COST_MINOR,
    G0_MPS2,
    REFITTABLE_DRIVE_PROFILES,
    get_propulsion_profile,
    is_refittable_drive_profile,
    list_refittable_drive_profiles,
    starter_engineering_specs_for_drive,
)
from .scheduler import HybridPropagationScheduler
from .refinery import (
    HANGAR_CAPACITY_KG,
    MAX_REFINERY_BATCHES,
    PLAYER_REFINERY_RECIPES,
    PUMPABLE_TANK_COMMODITIES,
    REFINERY_MAX_STANDING_PER_JOB,
    REFINERY_STANDING_PER_BATCH,
    RefineryJob,
)


MINOR_PER_UNIT = 1_000       # 1 unit = 1,000 minor units (gram resolution for kg commodities)
CURRENCY_MINOR_PER_CR = 100  # 1.00 Cr = 100 minor credits

VALID_COMMODITY_GRADES = ("BULK", "REFINED", "PRECISION")
VALID_DEMAND_TIERS = ("SURVIVAL", "PRODUCTIVE", "OPTIONAL")
VALID_HANDLING_PROFILES = (
    "BULK_HOLD",
    "CRYO_TANK",
    "SEALED_PALLET",
    "TEMP_CONTROLLED",
    "PRESSURIZED_CYLINDER",
    "SHIELDED_CASING",
)
VALID_CONTRACT_TYPES = ("FREIGHT", "SHORTAGE_RUN", "RETURN_LOAD", "STANDING")

HANDLING_FEE_MINOR_PER_100KG: dict[str, int] = {
    "BULK_HOLD": 1_200,
    "SEALED_PALLET": 2_200,
    "PRESSURIZED_CYLINDER": 3_000,
    "CRYO_TANK": 3_200,
    "TEMP_CONTROLLED": 4_500,
    "SHIELDED_CASING": 5_500,
}

ARRIVAL_COOLING_WINDOW_NS = 48 * 3_600 * NS_PER_SECOND
MERCHANT_SPECULATION_NOTE = (
    "MERCHANT SPECULATION (YOUR CAPITAL): Spot buying commits your own credits to price-spread "
    "and propellant risk; Freight Contracts haul station-owned cargo with zero capital outlay."
)

# --- PU-30 Drydock 3.0, Shipyard Hull Purchasing & Career Faction Standing (ADR-118) ---
DRYDOCK_FACTIONS: tuple[str, ...] = ("ceres_combine", "coalition_navy", "tycho_union")
DRYDOCK_FACTION_NAMES: dict[str, str] = {
    "ceres_combine": "Ceres Combine",
    "coalition_navy": "Coalition Navy",
    "tycho_union": "Belt Yard Union",
}
# (base_cost_minor, parts_kg, repair_units, min_standing)
DRYDOCK_LOADOUT_PRICING: dict[str, tuple[int, float, float, int]] = {
    "standard": (5_000, 0.0, 0.0, 0),
    "aux_fuel_tank": (32_000, 18.0, 1.0, 0),
    "cargo_pod": (36_000, 22.0, 1.0, 0),
    "steerage_bunks": (24_000, 16.0, 1.0, 0),
    "passenger_cabins": (42_000, 20.0, 1.0, 0),
    "luxury_staterooms": (78_000, 26.0, 2.0, 10),
    "mining_laser_rig": (46_000, 28.0, 2.0, 0),
    "cryo_stealth_baffles": (68_000, 30.0, 2.0, 15),
    "survey_sensor_pod": (52_000, 24.0, 2.0, 5),
    "jammer_pod": (48_000, 24.0, 2.0, 0),
    "rocket_pod": (42_000, 20.0, 2.0, 0),
    "guided_missile_rack": (58_000, 28.0, 2.0, 0),
    "heavy_rail": (64_000, 32.0, 3.0, 0),
    "torp_salvo_rack": (62_000, 30.0, 3.0, 0),
    "smart_torp_bay": (85_000, 36.0, 3.0, 5),
    "gimbal_rail": (96_000, 40.0, 4.0, 10),
}
SHIPYARD_HULL_PRICING: dict[str, tuple[int, float, float, int]] = {
    "kestrel_recon": (120_000, 30.0, 4.0, 0),
    "zephyr_racer": (135_000, 25.0, 4.0, 0),
    "lab_courier": (150_000, 40.0, 5.0, 0),
    "horizon_scout": (185_000, 45.0, 6.0, 0),
    "morrigan_patrol": (210_000, 55.0, 6.0, 0),
    "heavy_tug": (240_000, 75.0, 8.0, 0),
    "kepler_research": (275_000, 70.0, 8.0, 5),
    "corvette_escort": (280_000, 75.0, 8.0, 5),
    "belter_ferry": (290_000, 80.0, 9.0, 0),
    "sol_clipper": (340_000, 85.0, 10.0, 5),
    "helios_yacht": (460_000, 90.0, 10.0, 15),
    "umbra_stealth": (480_000, 95.0, 12.0, 25),
    "canton_ice_hauler": (520_000, 140.0, 14.0, 5),
    "bastion_gunship": (420_000, 110.0, 12.0, 15),
    "halberd_destroyer": (680_000, 180.0, 18.0, 35),
    "aegis_cruiser": (1_450_000, 260.0, 26.0, 50),
}


def standing_tier_and_discount(points: int) -> tuple[str, int]:
    """Map numeric faction standing points to (tier_name, discount_pct)."""
    pts = max(0, int(points))
    if pts >= 50:
        return "COMMISSIONED", 15
    if pts >= 25:
        return "ALLY", 10
    if pts >= 10:
        return "TRUSTED", 5
    return "NEUTRAL", 0


def station_faction_id(station_id: str, catalogue: CelestialCatalogue | None = None) -> str:
    """Deterministically map any public station in Ceres, Sol, or CS-06 custom systems to a shipyard faction."""
    sid = str(station_id or "").lower()
    st = catalogue.stations.get(station_id) if (catalogue is not None and station_id) else None
    body = str(getattr(st, "parent_body_id", "") or "").lower()
    region = str(getattr(st, "region_id", "") or "").lower()
    blob = f"{sid} {body} {region}"
    if any(k in blob for k in ("earth", "luna", "mars", "phobos", "deimos", "venus", "mercury", "inner")):
        return "coalition_navy"
    if any(k in blob for k in ("titan", "enceladus", "rhea", "saturn", "jupiter", "ganymede", "europa", "callisto", "io", "uranus", "neptune", "outer", "tycho")):
        return "tycho_union"
    return "ceres_combine"


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CommoditySpec:
    commodity_id: str
    name: str
    unit: str
    kg_per_minor_unit: float
    base_price_minor: int        # minor credits per whole unit (1,000 minor_units)
    min_price_minor: int
    max_price_minor: int
    target_stock_minor: int
    default_station_cap_minor: int = 50_000_000
    storable_in_cargo: bool = True
    grade: str = "BULK"                    # BULK | REFINED | PRECISION
    demand_tier: str = "PRODUCTIVE"        # SURVIVAL | PRODUCTIVE | OPTIONAL
    handling_profile: str = "BULK_HOLD"    # BULK_HOLD | CRYO_TANK | SEALED_PALLET | TEMP_CONTROLLED | PRESSURIZED_CYLINDER | SHIELDED_CASING
    volume_m3_per_unit: float = 0.0012
    lot_size_units: float = 1.0
    is_propellant: bool = False
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "commodity_id": self.commodity_id,
            "name": self.name,
            "unit": self.unit,
            "kg_per_minor_unit": float(self.kg_per_minor_unit),
            "base_price_minor": int(self.base_price_minor),
            "min_price_minor": int(self.min_price_minor),
            "max_price_minor": int(self.max_price_minor),
            "target_stock_minor": int(self.target_stock_minor),
            "grade": str(self.grade),
            "demand_tier": str(self.demand_tier),
            "handling_profile": str(self.handling_profile),
            "volume_m3_per_unit": float(self.volume_m3_per_unit),
            "lot_size_units": float(self.lot_size_units),
            "is_propellant": bool(self.is_propellant),
            "description": str(self.description),
        }


COMMODITY_SPECS: dict[str, CommoditySpec] = {
    "main_fuel_kg": CommoditySpec(
        "main_fuel_kg", "Main Reaction Propellant", "kg", 0.001, 200, 80, 700, 10_000_000,
        grade="REFINED", demand_tier="PRODUCTIVE", handling_profile="CRYO_TANK",
        volume_m3_per_unit=0.0014, lot_size_units=1.0, is_propellant=True,
        description="Drive-grade reaction mass and refined propellant — distinct from raw ice and drinking water.",
    ),
    "rcs_fuel_kg": CommoditySpec(
        "rcs_fuel_kg", "RCS Monopropellant", "kg", 0.001, 300, 120, 900, 2_400_000,
        grade="REFINED", demand_tier="PRODUCTIVE", handling_profile="PRESSURIZED_CYLINDER",
        volume_m3_per_unit=0.0011, lot_size_units=1.0, is_propellant=True,
        description="High-pressure attitude-thruster monopropellant — not interchangeable with raw ice.",
    ),
    "o2_kg": CommoditySpec(
        "o2_kg", "Breathable Oxygen", "kg", 0.001, 160, 60, 500, 1_500_000,
        grade="REFINED", demand_tier="SURVIVAL", handling_profile="PRESSURIZED_CYLINDER",
        volume_m3_per_unit=0.0009, lot_size_units=1.0, is_propellant=False,
        description="Life-support breathable oxygen for station atmospheres and ship reserves.",
    ),
    "repair_units": CommoditySpec(
        "repair_units", "Structural Repair Modules", "unit", 0.010, 4_000, 1_500, 12_000, 60_000,
        grade="PRECISION", demand_tier="PRODUCTIVE", handling_profile="SEALED_PALLET",
        volume_m3_per_unit=0.0150, lot_size_units=1.0, is_propellant=False,
        description="Fabricated hull-patch plates, pressure seals, and structural repair modules (10 kg/unit).",
    ),
    "water_ice_kg": CommoditySpec(
        "water_ice_kg", "Raw Water Ice", "kg", 0.001, 140, 50, 480, 5_000_000,
        grade="BULK", demand_tier="PRODUCTIVE", handling_profile="BULK_HOLD",
        volume_m3_per_unit=0.0011, lot_size_units=1.0, is_propellant=False,
        description="Raw harvested water ice feedstock for electrolysis, synthesis, and purification — not direct drive propellant or drinking water.",
    ),
    "potable_water_kg": CommoditySpec(
        "potable_water_kg", "Potable Life-Support Water", "kg", 0.001, 210, 80, 680, 2_200_000,
        grade="REFINED", demand_tier="SURVIVAL", handling_profile="SEALED_PALLET",
        volume_m3_per_unit=0.0010, lot_size_units=1.0, is_propellant=False,
        description="Purified, remineralized drinking and hydroponics water for station crews — distinct from raw ice and drive propellant.",
    ),
    "volatiles_kg": CommoditySpec(
        "volatiles_kg", "Industrial Volatiles", "kg", 0.001, 240, 90, 780, 3_000_000,
        grade="BULK", demand_tier="PRODUCTIVE", handling_profile="CRYO_TANK",
        volume_m3_per_unit=0.0015, lot_size_units=1.0, is_propellant=False,
        description="Cryogenic nitrogen, methane, and carbon feedstock for chemical synthesis and life support.",
    ),
    "refined_ore_kg": CommoditySpec(
        "refined_ore_kg", "Refined Structural Alloy", "kg", 0.001, 360, 140, 1_100, 3_000_000,
        grade="BULK", demand_tier="PRODUCTIVE", handling_profile="BULK_HOLD",
        volume_m3_per_unit=0.00035, lot_size_units=1.0, is_propellant=False,
        description="Smelted structural metal ingots and industrial alloy feedstock for shipyards and fabricators.",
    ),
    "rations_kg": CommoditySpec(
        "rations_kg", "Crew Rations", "kg", 0.001, 280, 100, 850, 2_500_000,
        grade="REFINED", demand_tier="SURVIVAL", handling_profile="SEALED_PALLET",
        volume_m3_per_unit=0.0018, lot_size_units=1.0, is_propellant=False,
        description="Vacuum-sealed crew rations and caloric life-support pallets.",
    ),
    "medical_kg": CommoditySpec(
        "medical_kg", "Medical & Rad-Chelation Packs", "kg", 0.001, 650, 250, 1_900, 1_200_000,
        grade="PRECISION", demand_tier="SURVIVAL", handling_profile="TEMP_CONTROLLED",
        volume_m3_per_unit=0.0022, lot_size_units=1.0, is_propellant=False,
        description="Temperature-controlled trauma pharmaceuticals and radiation-chelation kits.",
    ),
    "machine_parts_kg": CommoditySpec(
        "machine_parts_kg", "Precision Drive & Reactor Spares", "kg", 0.001, 820, 320, 2_400, 1_500_000,
        grade="PRECISION", demand_tier="PRODUCTIVE", handling_profile="SEALED_PALLET",
        volume_m3_per_unit=0.0009, lot_size_units=1.0, is_propellant=False,
        description="Machined turbine bearings, actuator assemblies, and drive-bay replacement spares.",
    ),
    "filtration_spares_kg": CommoditySpec(
        "filtration_spares_kg", "Filtration & Pump Spares", "kg", 0.001, 760, 300, 2_200, 1_100_000,
        grade="PRECISION", demand_tier="PRODUCTIVE", handling_profile="SEALED_PALLET",
        volume_m3_per_unit=0.0013, lot_size_units=1.0, is_propellant=False,
        description="High-pressure cryogenic seals, plume filtration cartridges, and industrial pump rotors.",
    ),
    "he3_kg": CommoditySpec(
        "he3_kg", "D-He3 Fusion Feedstock", "kg", 0.001, 2_200, 900, 6_500, 900_000,
        grade="PRECISION", demand_tier="PRODUCTIVE", handling_profile="SHIELDED_CASING",
        volume_m3_per_unit=0.0060, lot_size_units=1.0, is_propellant=True,
        description="Cryogenic Helium-3 isotope feedstock for high-specific-impulse fusion reactors.",
    ),
    "reactor_pellets_kg": CommoditySpec(
        "reactor_pellets_kg", "Inertial Confinement Pellets", "kg", 0.001, 1_500, 600, 4_500, 1_000_000,
        grade="PRECISION", demand_tier="PRODUCTIVE", handling_profile="SHIELDED_CASING",
        volume_m3_per_unit=0.0006, lot_size_units=1.0, is_propellant=True,
        description="Precision deuterium-tritium inertial-confinement reactor fuel pellets.",
    ),
    "hab_upgrades_lot": CommoditySpec(
        "hab_upgrades_lot", "Habitat & Yard Upgrade Kits", "lot", 0.025, 3_600, 1_400, 10_500, 80_000,
        grade="PRECISION", demand_tier="OPTIONAL", handling_profile="SEALED_PALLET",
        volume_m3_per_unit=0.0450, lot_size_units=1.0, is_propellant=False,
        description="Optional habitat expansion modules and yard comfort fittings (25 kg/lot); deferred whenever a station faces a survival deficit.",
    ),
}

SERVICE_PRICES_MINOR: dict[str, tuple[str, int]] = {
    "refuel_main": ("main_fuel_kg", 200),
    "refuel_rcs": ("rcs_fuel_kg", 300),
    "resupply_o2": ("o2_kg", 160),
    "refuel_fusion_pellets": ("he3_kg", 2_200),
    "repair_hull": ("repair_units", 4_000),
}


@dataclass
class InventorySlot:
    entity_id: str
    commodity_id: str
    quantity_minor: int
    capacity_minor: int


@dataclass
class ReservationRecord:
    reservation_id: str
    entity_id: str
    commodity_id: str
    direction: str          # OUT | IN
    quantity_minor: int
    expires_ns: int
    status: str = "ACTIVE"  # ACTIVE | CONSUMED | RELEASED | EXPIRED
    contract_id: str | None = None


@dataclass
class CargoLot:
    lot_id: str
    commodity_id: str
    quantity_minor: int
    custodian_entity_id: str
    owner_account_id: str
    contract_id: str | None = None
    status: str = "HOLD"    # HOLD | RESERVED | TRANSIT | DELIVERED | LOST | SALVAGED | RELEASED
    wreck_id: str | None = None
    created_ns: int = 0
    updated_ns: int = 0

    def to_dict(self) -> dict[str, Any]:
        spec = COMMODITY_SPECS[self.commodity_id]
        return {
            "lot_id": self.lot_id,
            "commodity_id": self.commodity_id,
            "quantity_minor": int(self.quantity_minor),
            "mass_kg": round(self.quantity_minor * spec.kg_per_minor_unit, 6),
            "custodian_entity_id": self.custodian_entity_id,
            "owner_account_id": self.owner_account_id,
            "contract_id": self.contract_id,
            "status": self.status,
            "wreck_id": self.wreck_id,
            "created_ns": str(self.created_ns),
            "updated_ns": str(self.updated_ns),
        }


@dataclass
class BerthReservation:
    berth_res_id: str
    station_id: str
    berth_id: str
    ship_id: str
    account_id: str
    purpose: str
    expires_ns: int
    status: str = "ACTIVE"  # ACTIVE | DOCKED | RELEASED | EXPIRED
    created_ns: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "berth_res_id": self.berth_res_id,
            "station_id": self.station_id,
            "berth_id": self.berth_id,
            "ship_id": self.ship_id,
            "account_id": self.account_id,
            "purpose": self.purpose,
            "expires_ns": str(self.expires_ns),
            "status": self.status,
            "created_ns": str(self.created_ns),
        }


@dataclass
class TransferJob:
    transfer_id: str
    ship_id: str
    station_id: str
    berth_id: str
    direction: str                  # LOAD | UNLOAD | SERVICE
    commodity_id: str | None
    service_kind: str | None
    target_minor: int
    moved_minor: int = 0
    unit_price_minor: int = 0
    rate_minor_s: float = 25_000.0  # 25.0 kg/s default
    contract_id: str | None = None
    lot_id: str | None = None
    reservation_id: str | None = None
    command_id: str | None = None
    principal_id: str = ""
    status: str = "ACTIVE"          # ACTIVE | COMPLETED | PAUSED | CANCELLED | FAILED
    remainder_minor: float = 0.0
    last_epoch_ns: int = 0
    movement_seq: int = 0
    paid_minor: int = 0
    settlement_ref: str | None = None
    settle_partial: bool = False
    wallet_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "transfer_id": self.transfer_id,
            "ship_id": self.ship_id,
            "station_id": self.station_id,
            "berth_id": self.berth_id,
            "direction": self.direction,
            "commodity_id": self.commodity_id,
            "service_kind": self.service_kind,
            "target_minor": int(self.target_minor),
            "moved_minor": int(self.moved_minor),
            "pct": round(100.0 * self.moved_minor / max(1, self.target_minor), 2),
            "unit_price_minor": int(self.unit_price_minor),
            "rate_minor_s": float(self.rate_minor_s),
            "contract_id": self.contract_id,
            "lot_id": self.lot_id,
            "status": self.status,
            "last_epoch_ns": str(self.last_epoch_ns),
            "settle_partial": bool(self.settle_partial),
        }


@dataclass
class EscrowHold:
    contract_id: str
    holder_wallet_id: str
    issuer_wallet_id: str
    amount_minor: int
    released_minor: int = 0
    refunded_minor: int = 0
    status: str = "LOCKED"  # LOCKED | SETTLED | REFUNDED


@dataclass(frozen=True)
class StationProject:
    project_id: str
    title: str
    source_station_id: str
    source_body_id: str
    station_id: str
    station_body_id: str
    commodity_id: str
    quantity_minor: int
    full_reward_minor: int
    cargo_rate_multiplier: float = 1.0
    extra_materials_minor: tuple[tuple[str, int], ...] = ()
    commissioning_duration_ns: int = 0
    prerequisite_project_id: str | None = None
    refuel_rate_multiplier: float = 1.0
    propellant_price_discount_pct: float = 0.0
    market_discount_commodity_id: str = ""
    market_discount_pct: float = 0.0
    storage_cap_bonus_minor: tuple[tuple[str, int], ...] = ()
    recipe_efficiency_bonus: tuple[str, str, int] | None = None
    unlock_standing_series: tuple[tuple[str, str, str, str, str, float, int, float, int, str], ...] = ()
    supply_note: str = ""
    commissioning_note: str = ""
    outcome_note: str = ""
    dispatch_only: bool = False
    freight_term_days: int = 14
    requires_release: bool = False

    def all_materials_minor(self) -> tuple[tuple[str, int], ...]:
        items: list[tuple[str, int]] = [(self.commodity_id, int(self.quantity_minor))]
        for cid, qty_m in self.extra_materials_minor:
            if cid != self.commodity_id and int(qty_m) > 0:
                items.append((str(cid), int(qty_m)))
        return tuple(items)


STATION_PROJECTS = (
    StationProject(
        project_id="ceres_high_drive_bank",
        title="High Depot Cargo Drive Bank",
        source_station_id="ceres_low_depot",
        source_body_id="ceres",
        station_id="ceres_high_depot",
        station_body_id="ceres",
        commodity_id="machine_parts_kg",
        quantity_minor=120 * MINOR_PER_UNIT,
        full_reward_minor=145_000,
        cargo_rate_multiplier=1.25,
        commissioning_duration_ns=900 * NS_PER_SECOND,
        supply_note="Collect the replacement drive kit at Low Depot and deliver it under the yard freight order.",
        commissioning_note="The yard is load-testing the replacement drive bank (15 minutes).",
        outcome_note="Second handling line online. Cargo transfer rates are 25% higher.",
        dispatch_only=True,
    ),
    StationProject(
        project_id="ceres_high_cargo_gantry",
        title="Ceres High Cargo Gantry",
        source_station_id="ceres_low_depot",
        source_body_id="ceres",
        station_id="ceres_high_depot",
        station_body_id="ceres",
        commodity_id="machine_parts_kg",
        quantity_minor=300 * MINOR_PER_UNIT,
        full_reward_minor=310_000,
        cargo_rate_multiplier=2.0,
    ),
    StationProject(
        project_id="ceres_low_cryo_pump",
        title="Ceres Low Cryo-Pump Upgrade",
        source_station_id="ceres_high_depot",
        source_body_id="ceres",
        station_id="ceres_low_depot",
        station_body_id="ceres",
        commodity_id="volatiles_kg",
        quantity_minor=240 * MINOR_PER_UNIT,
        full_reward_minor=260_000,
        extra_materials_minor=(("filtration_spares_kg", 80 * MINOR_PER_UNIT),),
        commissioning_duration_ns=6 * 3_600 * NS_PER_SECOND,
        prerequisite_project_id="ceres_high_cargo_gantry",
        refuel_rate_multiplier=2.0,
        propellant_price_discount_pct=10.0,
        storage_cap_bonus_minor=(("main_fuel_kg", 4_000 * MINOR_PER_UNIT),),
        unlock_standing_series=(
            (
                "std_ceres_cryo_shuttle",
                "Ceres Cryo-Pump Propellant Shuttle (3 Runs)",
                "ceres_low_depot",
                "ceres_high_depot",
                "main_fuel_kg",
                350.0,
                175_000,
                10.0,
                3,
                "PRO_RATA",
            ),
        ),
        supply_note="The cryo yard needs volatiles and pump spares to install high-flow manifolds.",
        commissioning_note="Yard crews are pressure-testing the high-flow cryo manifolds (6 h commissioning).",
        outcome_note="Online. Propellant pumping doubled, local propellant quotes cut 10%, and a Ceres Cryo-Pump shuttle contract is open.",
    ),
    StationProject(
        project_id="tycho_lantern_cradle",
        title="Wick Yard Lantern Handling Cradle",
        source_station_id="ceres_low_depot",
        source_body_id="ceres",
        station_id="hygiea_shipyard",
        station_body_id="hygiea",
        commodity_id="machine_parts_kg",
        quantity_minor=180 * MINOR_PER_UNIT,
        full_reward_minor=325_000,
        cargo_rate_multiplier=1.20,
        commissioning_duration_ns=1_800 * NS_PER_SECOND,
        supply_note="Bring the replacement handling cradle from Ceres Low Depot.",
        commissioning_note="The yard is testing the restored handling cradle.",
        outcome_note="Lantern handling cradle released. Cargo transfers run 20% faster.",
        dispatch_only=True,
        freight_term_days=60,
        requires_release=True,
    ),
    StationProject(
        project_id="tycho_lantern_calibration",
        title="Wick Yard Lantern Pump Calibration",
        source_station_id="hygiea_shipyard",
        source_body_id="hygiea",
        station_id="hygiea_shipyard",
        station_body_id="hygiea",
        commodity_id="machine_parts_kg",
        quantity_minor=60 * MINOR_PER_UNIT,
        full_reward_minor=0,
        refuel_rate_multiplier=1.15,
        commissioning_duration_ns=1_800 * NS_PER_SECOND,
        commissioning_note="The yard is testing the new pump governors against the Lantern survey.",
        outcome_note="Lantern calibration released. Propellant transfer rates are 15% higher.",
        dispatch_only=True,
    ),
    StationProject(
        project_id="hygiea_spares_foundry",
        title="Hygiea Precision Spares Foundry",
        source_station_id="ceres_high_depot",
        source_body_id="ceres",
        station_id="hygiea_shipyard",
        station_body_id="hygiea",
        commodity_id="volatiles_kg",
        quantity_minor=360 * MINOR_PER_UNIT,
        full_reward_minor=580_000,
        extra_materials_minor=(("refined_ore_kg", 360 * MINOR_PER_UNIT),),
        commissioning_duration_ns=12 * 3_600 * NS_PER_SECOND,
        market_discount_commodity_id="machine_parts_kg",
        market_discount_pct=8.0,
        storage_cap_bonus_minor=(("machine_parts_kg", 2_000 * MINOR_PER_UNIT),),
        recipe_efficiency_bonus=("tycho_assembly", "machine_parts_kg", 15 * MINOR_PER_UNIT),
        unlock_standing_series=(
            (
                "std_hygiea_ceres_spares",
                "Hygiea Foundry → Ceres Spares Express (3 Runs)",
                "hygiea_shipyard",
                "ceres_low_depot",
                "machine_parts_kg",
                220.0,
                680_000,
                45.0,
                3,
                "PRO_RATA",
            ),
        ),
        supply_note="Hygiea Shipyard needs quench volatiles and refined alloy to expand its precision spares foundry.",
        commissioning_note="Foundry crews are calibrating zero-tailings precision mills (12 h commissioning).",
        outcome_note="Online. Precision spares yield rose +20%, local spares quotes fell 8%, and a Hygiea → Ceres spares route opened.",
    ),
    StationProject(
        project_id="ganymede_cryo_manifold",
        title="Ganymede Agricultural Cryo-Manifold",
        source_station_id="europa_volatiles_rig",
        source_body_id="europa",
        station_id="ganymede_central_station",
        station_body_id="ganymede",
        commodity_id="water_ice_kg",
        quantity_minor=240 * MINOR_PER_UNIT,
        full_reward_minor=340_000,
        refuel_rate_multiplier=1.6,
        propellant_price_discount_pct=8.0,
        storage_cap_bonus_minor=(("water_ice_kg", 2_500 * MINOR_PER_UNIT),),
        unlock_standing_series=(
            (
                "std_jovian_cryo_shuttle",
                "Europa → Ganymede Cryo Feed Shuttle (3 Runs)",
                "europa_volatiles_rig",
                "ganymede_central_station",
                "water_ice_kg",
                260.0,
                290_000,
                24.0,
                3,
                "PRO_RATA",
            ),
        ),
        supply_note="Ganymede Gate needs fresh Europa cryo ice to commission its expanded propellant manifold.",
        commissioning_note="Jovian pier crews are chilling down the new cryo manifold (2 h commissioning).",
        outcome_note="Online. Ganymede fueling runs 60% faster, propellant quotes dropped 8%, and a Jovian cryo shuttle opened.",
    ),
    StationProject(
        project_id="saturn_plume_collector",
        title="Enceladus Plume Intake Collector",
        source_station_id="titan_industrial_hub",
        source_body_id="titan",
        station_id="enceladus_plume_harvest",
        station_body_id="enceladus",
        commodity_id="filtration_spares_kg",
        quantity_minor=180 * MINOR_PER_UNIT,
        full_reward_minor=310_000,
        cargo_rate_multiplier=1.5,
        recipe_efficiency_bonus=("enceladus_plume", "water_ice_kg", 25 * MINOR_PER_UNIT),
        supply_note="Plume Dock needs Titan filtration assemblies to bring the secondary ice collector arm online.",
        commissioning_note="Waterworks technicians are aligning the secondary plume intake louvers (2 h commissioning).",
        outcome_note="Online. Enceladus cargo loading runs 50% faster and plume water-ice output rose by 25 kg per cycle.",
    ),
)
PROJECT_REVIEW_NS = 2 * 3_600 * NS_PER_SECOND
PROJECT_FREIGHT_TERM_NS = 14 * 86_400 * NS_PER_SECOND


@dataclass
class FreightContract:
    contract_id: str
    title: str
    source_station_id: str
    dest_station_id: str
    commodity_id: str
    quantity_minor: int
    reward_minor: int
    deadline_ns: int
    partial_policy: str = "ALL_OR_NOTHING"  # ALL_OR_NOTHING | PRO_RATA
    issuer_wallet_id: str = ""
    assigned_ship_id: str | None = None
    assigned_account_id: str | None = None
    source_res_id: str | None = None
    dest_res_id: str | None = None
    lot_id: str | None = None
    loaded_minor: int = 0
    delivered_minor: int = 0
    status: str = "OFFERED"  # OFFERED | RESERVED | ACCEPTED | IN_PROGRESS | COMPLETED | FAILED | EXPIRED | CANCELLED
    revision: int = 1
    mission_kind: str = "CARGO"  # CARGO | RESUPPLY | SALVAGE | RESCUE | ESCORT | PATROL | SURVEY | MAINTENANCE
    source: str = "SEED"  # SEED | DEMAND | FAILURE | RELIEF | STANDING
    contract_type: str = "FREIGHT"  # FREIGHT | SHORTAGE_RUN | RETURN_LOAD | STANDING
    demand_tier: str = ""  # SURVIVAL | PRODUCTIVE | OPTIONAL (auto-derived from CommoditySpec if empty)
    standing_series_id: str | None = None
    standing_run_index: int = 0
    standing_total_runs: int = 0
    allow_partial: bool = False
    pricing_breakdown: dict[str, Any] = field(default_factory=dict)
    price_drivers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        spec = COMMODITY_SPECS[self.commodity_id]
        tier = str(self.demand_tier or spec.demand_tier)
        allow_p = bool(self.allow_partial or self.partial_policy == "PRO_RATA")
        return {
            "contract_id": self.contract_id,
            "title": self.title,
            "source_station_id": self.source_station_id,
            "dest_station_id": self.dest_station_id,
            "commodity_id": self.commodity_id,
            "quantity_minor": int(self.quantity_minor),
            "quantity_kg": round(self.quantity_minor * spec.kg_per_minor_unit, 3),
            "mass_kg": round(self.quantity_minor * spec.kg_per_minor_unit, 3),
            "loaded_minor": int(self.loaded_minor),
            "loaded_kg": round(self.loaded_minor * spec.kg_per_minor_unit, 3),
            "delivered_minor": int(self.delivered_minor),
            "delivered_kg": round(self.delivered_minor * spec.kg_per_minor_unit, 3),
            "reward_minor": int(self.reward_minor),
            "reward_cr": round(self.reward_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "deadline_ns": str(self.deadline_ns),
            "partial_policy": self.partial_policy,
            "allow_partial": allow_p,
            "assigned_ship_id": self.assigned_ship_id,
            "assigned_account_id": self.assigned_account_id,
            "lot_id": self.lot_id,
            "status": self.status,
            "revision": int(self.revision),
            "mission_kind": self.mission_kind,
            "source": self.source,
            "contract_type": str(self.contract_type or "FREIGHT"),
            "demand_tier": tier,
            "grade": str(spec.grade),
            "handling_profile": str(spec.handling_profile),
            "standing_series_id": self.standing_series_id,
            "standing_run_index": int(self.standing_run_index),
            "standing_total_runs": int(self.standing_total_runs),
            "pricing_breakdown": dict(self.pricing_breakdown),
            "price_drivers": list(self.price_drivers),
        }


@dataclass
class StandingContractSeries:
    """Recurring multi-run freight commitment backed strictly by live station stock and capacity (LS-02 · ADR-105)."""

    series_id: str
    title: str
    source_station_id: str
    dest_station_id: str
    commodity_id: str
    quantity_minor: int
    base_reward_minor: int
    run_deadline_days: float = 14.0
    total_runs: int = 3
    completed_runs: int = 0
    streak_bonus_bps: int = 500  # +5% reliability bonus per consecutive completed run
    enrolled_ship_id: str | None = None
    enrolled_account_id: str | None = None
    active_contract_id: str | None = None
    status: str = "AVAILABLE"  # AVAILABLE | ENROLLED | COMPLETED | CANCELLED
    partial_policy: str = "PRO_RATA"

    def next_run_reward_minor(self) -> int:
        mult_bps = 10_000 + max(0, int(self.completed_runs)) * max(0, int(self.streak_bonus_bps))
        return max(1_000, (int(self.base_reward_minor) * mult_bps) // 10_000)

    def to_dict(self) -> dict[str, Any]:
        spec = COMMODITY_SPECS[self.commodity_id]
        next_rew = self.next_run_reward_minor()
        return {
            "series_id": self.series_id,
            "title": self.title,
            "source_station_id": self.source_station_id,
            "dest_station_id": self.dest_station_id,
            "commodity_id": self.commodity_id,
            "commodity_name": spec.name,
            "grade": spec.grade,
            "demand_tier": spec.demand_tier,
            "handling_profile": spec.handling_profile,
            "quantity_minor": int(self.quantity_minor),
            "mass_kg": round(self.quantity_minor * spec.kg_per_minor_unit, 3),
            "base_reward_minor": int(self.base_reward_minor),
            "base_reward_cr": round(self.base_reward_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "next_run_reward_minor": int(next_rew),
            "next_run_reward_cr": round(next_rew / float(CURRENCY_MINOR_PER_CR), 2),
            "run_deadline_days": float(self.run_deadline_days),
            "total_runs": int(self.total_runs),
            "completed_runs": int(self.completed_runs),
            "streak_bonus_bps": int(self.streak_bonus_bps),
            "enrolled_ship_id": self.enrolled_ship_id,
            "enrolled_account_id": self.enrolled_account_id,
            "active_contract_id": self.active_contract_id,
            "status": self.status,
            "partial_policy": self.partial_policy,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "StandingContractSeries":
        return cls(
            series_id=str(d["series_id"]),
            title=str(d["title"]),
            source_station_id=str(d["source_station_id"]),
            dest_station_id=str(d["dest_station_id"]),
            commodity_id=str(d["commodity_id"]),
            quantity_minor=int(d["quantity_minor"]),
            base_reward_minor=int(d["base_reward_minor"]),
            run_deadline_days=float(d.get("run_deadline_days", 14.0)),
            total_runs=int(d.get("total_runs", 3)),
            completed_runs=int(d.get("completed_runs", 0)),
            streak_bonus_bps=int(d.get("streak_bonus_bps", 500)),
            enrolled_ship_id=d.get("enrolled_ship_id"),
            enrolled_account_id=d.get("enrolled_account_id"),
            active_contract_id=d.get("active_contract_id"),
            status=str(d.get("status", "AVAILABLE")),
            partial_policy=str(d.get("partial_policy", "PRO_RATA")),
        )


class PhysicalTradeEngine:
    """Authoritative persistent physical commerce, cargo custody, escrow, reservations & double-entry ledger."""

    def __init__(
        self,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        *,
        universe_id: str = "ceres",
        initial_stocks: dict[str, dict[str, float]] | None = None,
        on_trade_mutated: Callable[[str | None, bool], None] | None = None,
        commodity_specs: dict[str, CommoditySpec] | None = None,
    ) -> None:
        self.catalogue = catalogue
        self.scheduler = scheduler
        self.universe_id = str(universe_id)
        self.on_trade_mutated = on_trade_mutated
        self.on_service_applied: Callable[[str], None] | None = None
        self.commodity_specs: dict[str, CommoditySpec] = (
            dict(commodity_specs) if commodity_specs is not None else dict(COMMODITY_SPECS)
        )

        self.inventory: dict[tuple[str, str], InventorySlot] = {}
        self.reservations: dict[str, ReservationRecord] = {}
        self.cargo_lots: dict[str, CargoLot] = {}
        self.berth_reservations: dict[str, BerthReservation] = {}
        self.transfer_jobs: dict[str, TransferJob] = {}
        self.contracts: dict[str, FreightContract] = {}
        self.commissioned_station_projects: dict[str, int] = {}
        self.station_project_states: dict[str, dict[str, Any]] = {}
        self._next_project_review_ns = 0
        self._configure_station_projects()
        self.escrows: dict[str, EscrowHold] = {}
        self.standing_series: dict[str, StandingContractSeries] = {}
        self.recent_arrivals: dict[tuple[str, str], list[tuple[int, int]]] = {}
        self.custody_receipts: dict[str, dict[str, Any]] = {}
        self._blocked_recipe_inputs: dict[str, set[str]] = {}
        self._station_recipe_runtime: dict[str, list[dict[str, Any]]] = {}
        self._on_arrival_unblock_cb: Callable[[str, str], None] | None = None
        self._station_profile_cache_hash: str = ""
        self._station_profile_cache: dict[str, Any] = {}
        self._last_clock_ns: int = 0

        # Finite station extraction reserves (strictly depleted, audited in reconcile_ledger)
        self.station_reserves: dict[tuple[str, str], int] = {}
        self.baseline_station_reserves_minor: dict[tuple[str, str], int] = {}
        self.reserve_extracted_minor: dict[tuple[str, str], int] = {}

        # Double-entry financial ledger & wallets
        self.wallets: dict[str, dict[str, Any]] = {}
        self.seed_capital_minor: int = 0
        self.money_ledger: list[dict[str, Any]] = []
        self.settled_refs: set[str] = set()
        self.commodity_ledger: list[dict[str, Any]] = []
        self.baseline_inventory_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.recipe_produced_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.recipe_consumed_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.upkeep_consumed_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.service_consumed_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.lost_cargo_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.salvage_recovered_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.mined_extracted_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.phantom_replenishments: int = 0
        self.command_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        self.registry: Any | None = None
        self.bounties: dict[str, dict[str, Any]] = {}
        self.on_bounty_accepted: Callable[[dict[str, Any]], dict[str, Any]] | None = None
        self.on_contract_paid: Callable[[FreightContract, int, int], None] | None = None
        self.on_station_delivery: Callable[[str, str, float, str, int], None] | None = None
        self.faction_standing: dict[str, dict[str, int]] = {}
        self.faction_heat: dict[str, dict[str, int]] = {}
        self.account_unlocks_fn: Callable[[str], list[str]] | None = None
        self.boarded_passengers_fn: Callable[[str], int] | None = None
        self.required_cabin_class_fn: Callable[[str], str | None] | None = None
        self.drydock_revision: int = 1
        self.hangar_storage: dict[tuple[str, str, str], int] = {}
        self.company_storage: dict[tuple[str, str, str], int] = {}
        self.company_reservations: dict[str, dict[str, Any]] = {}
        self.maintenance_reserved_minor: dict[tuple[str, str, str], int] = {}
        self.refinery_jobs: dict[str, RefineryJob] = {}
        self.hangar_revision: int = 1
        self._event_seq: int = 0
        self._dirty_sql: bool = True

        self._bootstrap_defaults(initial_stocks=initial_stocks)

    @classmethod
    def from_saved(
        cls,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        *,
        universe_id: str = "ceres",
        saved: Any = None,
        on_trade_mutated: Callable[[str | None, bool], None] | None = None,
    ) -> "PhysicalTradeEngine":
        if isinstance(saved, dict) and "inventory" in saved:
            eng = cls(catalogue, scheduler, universe_id=universe_id, on_trade_mutated=on_trade_mutated)
            eng.restore_state(saved)
            return eng
        legacy = saved if isinstance(saved, dict) else None
        return cls(catalogue, scheduler, universe_id=universe_id, initial_stocks=legacy, on_trade_mutated=on_trade_mutated)

    def _next_seq(self) -> int:
        self._event_seq += 1
        return self._event_seq

    def _bootstrap_defaults(self, *, initial_stocks: dict[str, dict[str, float]] | None = None) -> None:
        from .supply_network import default_station_reserves_for_catalogue, default_station_stocks_for_catalogue

        self.ensure_wallet("wallet_escrow", owner_account_id=None, owner_entity_id=None, initial_minor=0)
        self.ensure_wallet("wallet_mint_sink", owner_account_id=None, owner_entity_id=None, initial_minor=10_000_000_000)

        seeded_reserves = default_station_reserves_for_catalogue(self.catalogue, minor_per_unit=MINOR_PER_UNIT)
        for rkey, rqty in seeded_reserves.items():
            self.station_reserves[rkey] = int(rqty)
            self.baseline_station_reserves_minor[rkey] = int(rqty)
            self.reserve_extracted_minor[rkey] = 0

        seeded = default_station_stocks_for_catalogue(self.catalogue)
        if initial_stocks:
            for sid, vals in initial_stocks.items():
                seeded[str(sid)] = {k: float(v) for k, v in vals.items()}

        # Ensure every catalogue station has wallet + service & freight cargo inventory
        extra_freight_defaults: dict[str, dict[str, float]] = {
            "ceres_low_depot": {
                "water_ice_kg": 4_500.0, "machine_parts_kg": 1_200.0, "rations_kg": 1_800.0,
                "potable_water_kg": 900.0, "medical_kg": 220.0, "filtration_spares_kg": 240.0, "hab_upgrades_lot": 12.0,
            },
            "ceres_high_depot": {
                "volatiles_kg": 2_200.0, "water_ice_kg": 800.0, "rations_kg": 600.0,
                "potable_water_kg": 450.0, "medical_kg": 180.0, "filtration_spares_kg": 80.0,
            },
        }
        for sid, st in sorted(self.catalogue.stations.items()):
            self.ensure_wallet(f"wallet_station_{sid}", owner_account_id=None, owner_entity_id=sid, initial_minor=50_000_000)
            st_stock = dict(seeded.get(sid, {}))
            for k, v in extra_freight_defaults.get(sid, {}).items():
                st_stock.setdefault(k, v)
            # Also seed any station archetype stock entries not yet present
            if st.initial_stocks:
                for k, v in st.initial_stocks.items():
                    st_stock.setdefault(k, float(v))
            for cid, spec in self.commodity_specs.items():
                qty_units = float(st_stock.get(cid, 0.0))
                if cid not in st_stock and st.public_visible:
                    if cid in ("water_ice_kg", "rations_kg"):
                        qty_units = 600.0
                    elif cid == "potable_water_kg":
                        qty_units = 400.0
                    elif cid == "medical_kg":
                        qty_units = 180.0
                qty_minor = max(0, int(round(qty_units * MINOR_PER_UNIT)))
                cap_minor = max(spec.default_station_cap_minor, qty_minor * 2)
                self.inventory[(sid, cid)] = InventorySlot(sid, cid, qty_minor, cap_minor)
                self.baseline_inventory_minor[cid] = self.baseline_inventory_minor.get(cid, 0) + qty_minor

        self.ensure_default_contracts(epoch_ns=0)
        self.ensure_default_bounties(epoch_ns=0)

    def ensure_wallet(
        self,
        wallet_id: str,
        *,
        owner_account_id: str | None = None,
        owner_entity_id: str | None = None,
        initial_minor: int = 1_000_000,
    ) -> dict[str, Any]:
        wid = str(wallet_id)
        if wid not in self.wallets:
            amt = max(0, int(initial_minor))
            self.wallets[wid] = {
                "wallet_id": wid,
                "owner_account_id": owner_account_id,
                "owner_entity_id": owner_entity_id,
                "balance_minor": amt,
            }
            self.seed_capital_minor += amt
            self._dirty_sql = True
        return self.wallets[wid]

    def account_wallet_id(self, account_id: str) -> str:
        wid = f"wallet_acct_{account_id}"
        self.ensure_wallet(wid, owner_account_id=str(account_id), initial_minor=2_500_000)  # 25,000.00 Cr starter fund
        return wid

    def wallet_for_ship_owner(self, ship_id: str, fallback_account_id: str = "acc_captain") -> str:
        owner = str(fallback_account_id or "acc_captain")
        # Resolve ship owner from runtime if available via scheduler callbacks / auth
        return self.account_wallet_id(owner)

    def ensure_default_contracts(self, *, epoch_ns: int = 0) -> None:
        """Seed deterministic physical freight contracts anchored to real catalogue stations."""
        specs: list[tuple[str, str, str, str, str, float, int, float]] = [
            (
                "ctr_ceres_water_01",
                "Ceres Low → Ceres High Water-Ice Resupply",
                "ceres_low_depot", "ceres_high_depot", "water_ice_kg", 450.0, 220_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_ceres_parts_02",
                "Ceres Low → Ceres High Drive Spares",
                "ceres_low_depot", "ceres_high_depot", "machine_parts_kg", 300.0, 310_000, 14.0 * 86_400.0,
            ),
        ]
        # Authored jobs draw on finite stock and skip the legacy starter-stock top-up.
        stock_backed_specs = (
            (
                "ctr_ceres_rations_return_03",
                "Ceres High → Ceres Low Crew Rations Return Load",
                "ceres_high_depot", "ceres_low_depot", "rations_kg", 250.0, 140_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_saturn_titan_ice_01",
                "Enceladus → Titan Ice for the Industrial Ring",
                "enceladus_plume_harvest", "titan_industrial_hub", "water_ice_kg", 50.0, 160_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_saturn_enceladus_filters_return_02",
                "Titan → Enceladus Filtration & Pump Spares Return Load",
                "titan_industrial_hub", "enceladus_plume_harvest", "filtration_spares_kg", 60.0, 240_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_saturn_titan_rhea_supply_03",
                "Titan → Rhea Depot Synthesis Volatiles Resupply",
                "titan_industrial_hub", "rhea_research_ring", "volatiles_kg", 45.0, 195_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_jovian_europa_volatiles_01",
                "Europa → Ganymede Cryo Ice Spine Run",
                "europa_volatiles_rig", "ganymede_central_station", "water_ice_kg", 240.0, 290_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_jovian_ganymede_rations_02",
                "Ganymede → Europa Hydro-Dome Rations Supply",
                "ganymede_central_station", "europa_volatiles_rig", "rations_kg", 160.0, 235_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_tycho_ceres_spares_01",
                "Wick-Hygiea → Ceres Precision Spares Express",
                "hygiea_shipyard", "ceres_low_depot", "machine_parts_kg", 180.0, 880_000, 30.0 * 86_400.0,
            ),
            (
                "ctr_ceres_bulk_ice_01",
                "Ceres Low → Ceres High Bulk Water-Ice Consignment (Heavy Hold)",
                "ceres_low_depot", "ceres_high_depot", "water_ice_kg", 2_400.0, 720_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_ceres_canton_ice_01",
                "Ceres Low → Ceres High Capital Ice-Hauler Bulk Delivery",
                "ceres_low_depot", "ceres_high_depot", "water_ice_kg", 4_000.0, 1_250_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_belt_hygiea_bulk_ore_01",
                "Wick-Hygiea → Ceres Heavy Refined Ore Bulk Haul",
                "hygiea_shipyard", "ceres_low_depot", "refined_ore_kg", 2_200.0, 1_450_000, 35.0 * 86_400.0,
            ),
        )
        stock_backed_ids = {offer[0] for offer in stock_backed_specs}
        for offer in stock_backed_specs:
            _, _, src, dst, commodity, quantity, _, _ = offer
            required = int(round(quantity * MINOR_PER_UNIT))
            if (
                self.available_stock_minor(src, commodity) >= required
                and self.available_capacity_minor(dst, commodity) >= required
            ):
                specs.append(offer)
        if "earth_leo_gateway" in self.catalogue.stations and "luna_shackleton_orbital" in self.catalogue.stations:
            specs.append((
                "ctr_earth_luna_med_01",
                "Earth LEO → Shackleton Medical Priority",
                "earth_leo_gateway", "luna_shackleton_orbital", "rations_kg", 350.0, 480_000, 30.0 * 86_400.0,
            ))
        if "earth_leo_gateway" in self.catalogue.stations and "mars_ares_hub" in self.catalogue.stations:
            specs.append((
                "ctr_earth_mars_parts_01",
                "Earth LEO → Ares Hub Reactor Spares",
                "earth_leo_gateway", "mars_ares_hub", "rations_kg", 400.0, 1_850_000, 360.0 * 86_400.0,
            ))
        if "ceres_low_depot" in self.catalogue.stations and "pallas_refinery" in self.catalogue.stations:
            specs.append((
                "ctr_ceres_pallas_ice_01",
                "Ceres → Pallas Refinery Coolant Ice",
                "ceres_low_depot", "pallas_refinery", "water_ice_kg", 600.0, 1_200_000, 360.0 * 86_400.0,
            ))

        # For CS-06 custom star systems without ceres_low_depot, seed conserved stock-backed starter contracts
        if "ceres_low_depot" not in self.catalogue.stations:
            pub_sids = [sid for sid, st in sorted(self.catalogue.stations.items()) if st.public_visible]
            if len(pub_sids) >= 2:
                s_a, s_b = pub_sids[0], pub_sids[1]
                for idx_c, (comm_c, qty_c, rew_c) in enumerate((("water_ice_kg", 200.0, 180_000), ("rations_kg", 150.0, 160_000))):
                    req_m = int(round(qty_c * MINOR_PER_UNIT))
                    if self.available_stock_minor(s_a, comm_c) >= req_m and self.available_capacity_minor(s_b, comm_c) >= req_m:
                        specs.append((
                            f"ctr_custom_seed_{idx_c + 1:02d}",
                            f"{self.catalogue.stations[s_a].name} → {self.catalogue.stations[s_b].name} ({COMMODITY_SPECS[comm_c].name})",
                            s_a, s_b, comm_c, qty_c, rew_c, 21.0 * 86_400.0,
                        ))
                    elif self.available_stock_minor(s_b, comm_c) >= req_m and self.available_capacity_minor(s_a, comm_c) >= req_m:
                        specs.append((
                            f"ctr_custom_seed_{idx_c + 1:02d}",
                            f"{self.catalogue.stations[s_b].name} → {self.catalogue.stations[s_a].name} ({COMMODITY_SPECS[comm_c].name})",
                            s_b, s_a, comm_c, qty_c, rew_c, 21.0 * 86_400.0,
                        ))

        for cid, title, src, dst, comm, qty_u, reward_minor, dur_s in specs:
            if cid in self.contracts:
                continue
            if src not in self.catalogue.stations or dst not in self.catalogue.stations:
                continue
            qty_m = int(round(qty_u * MINOR_PER_UNIT))
            slot = self.inventory.get((src, comm))
            if cid not in stock_backed_ids and (slot is None or slot.quantity_minor < qty_m):
                # Seed sufficient initial supply if station exists
                if slot is not None:
                    slot.quantity_minor = max(slot.quantity_minor, qty_m * 3)
            spec_c = self.commodity_specs.get(comm) or COMMODITY_SPECS[comm]
            ctype = "RETURN_LOAD" if "return" in cid else ("SHORTAGE_RUN" if ("med" in cid or self.available_stock_minor(dst, comm) == 0) else "FREIGHT")
            pricing = self.compute_contract_pricing(
                src, dst, comm, qty_m, now_ns=epoch_ns,
                deadline_ns=int(epoch_ns + round(dur_s * NS_PER_SECOND)),
                contract_type=ctype,
            )
            self.contracts[cid] = FreightContract(
                contract_id=cid,
                title=title,
                source_station_id=src,
                dest_station_id=dst,
                commodity_id=comm,
                quantity_minor=qty_m,
                reward_minor=int(reward_minor),
                deadline_ns=int(epoch_ns + round(dur_s * NS_PER_SECOND)),
                issuer_wallet_id=f"wallet_station_{dst}",
                contract_type=ctype,
                demand_tier=spec_c.demand_tier,
                allow_partial=False,
                pricing_breakdown=pricing,
                price_drivers=list(pricing.get("price_drivers", [])),
            )
        self.ensure_default_standing_contracts()
        self._dirty_sql = True

    def ensure_default_standing_contracts(self) -> None:
        """Seed recurring Standing Contract Series anchored to existing Sol/Ceres stations (stock-checked at enroll)."""
        candidates = (
            (
                "std_ceres_ice_shuttle",
                "Ceres Orbital Ice Shuttle (3 Runs)",
                "ceres_low_depot", "ceres_high_depot", "water_ice_kg", 300.0, 155_000, 10.0, 3, "PRO_RATA",
            ),
            (
                "std_saturn_titan_ice",
                "Enceladus → Titan Regular Ice Feedstock (3 Runs)",
                "enceladus_plume_harvest", "titan_industrial_hub", "water_ice_kg", 50.0, 160_000, 14.0, 3, "PRO_RATA",
            ),
            (
                "std_saturn_enceladus_filters",
                "Titan → Enceladus Filtration & Pump Spares Loop (3 Runs)",
                "titan_industrial_hub", "enceladus_plume_harvest", "filtration_spares_kg", 45.0, 190_000, 14.0, 3, "PRO_RATA",
            ),
            (
                "std_belt_pallas_ice",
                "Ceres → Pallas Smelter Coolant Ice Standing Run (3 Runs)",
                "ceres_low_depot", "pallas_refinery", "water_ice_kg", 350.0, 620_000, 45.0, 3, "PRO_RATA",
            ),
        )
        for sid_s, title, src, dst, comm, qty_u, base_rew, days, runs, ppol in candidates:
            if sid_s in self.standing_series:
                continue
            if src not in self.catalogue.stations or dst not in self.catalogue.stations:
                continue
            self.standing_series[sid_s] = StandingContractSeries(
                series_id=sid_s,
                title=title,
                source_station_id=src,
                dest_station_id=dst,
                commodity_id=comm,
                quantity_minor=int(round(qty_u * MINOR_PER_UNIT)),
                base_reward_minor=int(base_rew),
                run_deadline_days=float(days),
                total_runs=int(runs),
                partial_policy=ppol,
            )

    def _station_rate_minor_s(self, station_id: str, key: str, default_units_s: float) -> float:
        st = self.catalogue.stations.get(station_id)
        units_s = float(default_units_s)
        if st and st.service_rates and key in st.service_rates:
            val = float(st.service_rates[key])
            if math.isfinite(val) and val > 0.0:
                units_s = val
        for project in self._station_projects.values():
            if project.station_id != station_id or project.project_id not in self.commissioned_station_projects:
                continue
            if key == "cargo_kg_s" and project.cargo_rate_multiplier > 1.0:
                units_s *= project.cargo_rate_multiplier
            elif key in ("refuel_main", "refuel_rcs") and project.refuel_rate_multiplier > 1.0:
                units_s *= project.refuel_rate_multiplier
        return units_s * MINOR_PER_UNIT

    def _station_propellant_discount_pct(self, station_id: str) -> float:
        pct = 0.0
        for project in self._station_projects.values():
            if project.station_id == station_id and project.project_id in self.commissioned_station_projects:
                pct = max(pct, float(project.propellant_price_discount_pct or 0.0))
        return min(30.0, max(0.0, pct))

    def _station_project_market_discount(self, station_id: str, commodity_id: str) -> tuple[float, str | None]:
        sid = str(station_id)
        cid = str(commodity_id)
        for project in self._station_projects.values():
            if project.station_id != sid or project.project_id not in self.commissioned_station_projects:
                continue
            if project.propellant_price_discount_pct > 0.0 and cid in ("main_fuel_kg", "rcs_fuel_kg"):
                return float(project.propellant_price_discount_pct), project.title
            if project.market_discount_pct > 0.0 and project.market_discount_commodity_id == cid:
                return float(project.market_discount_pct), project.title
        return 0.0, None

    def recipe_efficiency_bonus_minor(self, station_id: str, recipe_id: str) -> dict[str, int]:
        """Return commissioned zero-tailings output bonuses (minor units) for `(station_id, recipe_id)`."""
        bonuses: dict[str, int] = {}
        sid = str(station_id)
        rid = str(recipe_id)
        for project in self._station_projects.values():
            if project.station_id != sid or project.project_id not in self.commissioned_station_projects:
                continue
            if project.recipe_efficiency_bonus is not None:
                b_rid, b_cid, b_minor = project.recipe_efficiency_bonus
                if b_rid == rid and int(b_minor) > 0:
                    bonuses[str(b_cid)] = bonuses.get(str(b_cid), 0) + int(b_minor)
        return bonuses

    def _configure_station_projects(self) -> None:
        stations = self.catalogue.stations
        self._station_projects = {
            project.project_id: project for project in STATION_PROJECTS
            if all(
                sid in stations and stations[sid].public_visible and stations[sid].parent_body_id == body_id
                for sid, body_id in (
                    (project.source_station_id, project.source_body_id),
                    (project.station_id, project.station_body_id),
                )
            )
        }

    def _project_is_unlocked(self, project: StationProject) -> bool:
        if project.dispatch_only and project.project_id not in self.station_project_states:
            return False
        prereq = project.prerequisite_project_id
        if not prereq:
            return True
        return prereq in self.commissioned_station_projects

    def _project_for_freight(self, ctr: FreightContract) -> StationProject | None:
        project_id = ctr.pricing_breakdown.get("station_project_id")
        tagged = self._station_projects.get(project_id)
        if tagged and tagged.dispatch_only:
            return tagged
        for project in self._station_projects.values():
            if project.dispatch_only or not self._project_is_unlocked(project):
                continue
            if project.station_id != ctr.dest_station_id:
                continue
            if project.project_id in self.commissioned_station_projects:
                continue
            if any(cid == ctr.commodity_id for cid, _ in project.all_materials_minor()):
                return project
        return None

    def _apply_project_commissioned_outcomes(self, project: StationProject, *, apply_storage_bonus: bool = True) -> None:
        sid = project.station_id
        if apply_storage_bonus:
            for cid, bonus_m in project.storage_cap_bonus_minor:
                slot = self.inventory.get((sid, cid))
                if slot is not None and int(bonus_m) > 0:
                    slot.capacity_minor = int(slot.capacity_minor) + int(bonus_m)
        for s_spec in project.unlock_standing_series:
            sid_s, title, src, dst, comm, qty_u, base_rew, days, runs, ppol = s_spec
            if sid_s in self.standing_series:
                continue
            if src not in self.catalogue.stations or dst not in self.catalogue.stations:
                continue
            self.standing_series[sid_s] = StandingContractSeries(
                series_id=sid_s,
                title=title,
                source_station_id=src,
                dest_station_id=dst,
                commodity_id=comm,
                quantity_minor=int(round(qty_u * MINOR_PER_UNIT)),
                base_reward_minor=int(base_rew),
                run_deadline_days=float(days),
                total_runs=int(runs),
                partial_policy=ppol,
            )

    def credit_station_project_labour(self, station_id: str, bonus_work_ns: int, *, epoch_ns: int = 0) -> list[dict[str, Any]]:
        """Accelerate active commissioning work at `station_id` (e.g., from arriving crew rotations)."""
        add_ns = max(0, int(bonus_work_ns))
        if add_ns <= 0:
            return []
        sid = str(station_id)
        events: list[dict[str, Any]] = []
        for project in self._station_projects.values():
            if project.station_id != sid or project.project_id in self.commissioned_station_projects:
                continue
            pstate = self.station_project_states.get(project.project_id)
            if not isinstance(pstate, dict) or pstate.get("status") != "COMMISSIONING":
                continue
            pstate["commissioning_work_ns"] = int(pstate.get("commissioning_work_ns", 0)) + add_ns
            self._dirty_sql = True
            events.append({
                "kind": "station_project_labour_credited",
                "project_id": project.project_id,
                "station_id": sid,
                "added_ns": add_ns,
                "commissioning_work_ns": int(pstate["commissioning_work_ns"]),
                "required_ns": int(project.commissioning_duration_ns),
            })
            if pstate["commissioning_work_ns"] >= int(project.commissioning_duration_ns):
                events.extend(self._advance_station_projects(int(epoch_ns or self._current_epoch_ns())))
        return events

    def request_station_project(self, project_id: str, source_ref: str, epoch_ns: int) -> None:
        project = self._station_projects.get(project_id)
        if project is None or not project.dispatch_only or project_id in self.station_project_states:
            return
        state = {"status": "SUPPLYING", "source_ref": source_ref}
        self.station_project_states[project_id] = state
        self._offer_dispatch_project(project, state, epoch_ns)
        self._dirty_sql = True

    def _offer_dispatch_project(self, project: StationProject, state: dict, epoch_ns: int) -> None:
        current = self.contracts.get(state.get("contract_id"))
        if current and current.deadline_ns > epoch_ns and current.status in (
            "OFFERED", "RESERVED", "ACCEPTED", "IN_PROGRESS",
        ):
            return
        quantity = project.quantity_minor
        if (self.available_stock_minor(project.source_station_id, project.commodity_id) < quantity
                or self.available_capacity_minor(project.station_id, project.commodity_id) < quantity):
            return
        offer = self.create_dynamic_contract(
            title=f"{project.title} · Replacement Kit",
            source_station_id=project.source_station_id, dest_station_id=project.station_id,
            commodity_id=project.commodity_id, quantity_minor=quantity, reward_minor=project.full_reward_minor,
            deadline_ns=epoch_ns + project.freight_term_days * 86_400 * NS_PER_SECOND, epoch_ns=epoch_ns,
            source="YARD_DISPATCH", mission_kind="MAINTENANCE",
            pricing_breakdown={"station_project_id": project.project_id},
        )
        if offer:
            state["contract_id"] = offer.contract_id

    def _receive_dispatch_project(self, ctr: FreightContract, receipt_id: str, epoch_ns: int) -> None:
        project_id = ctr.pricing_breakdown.get("station_project_id")
        project = self._station_projects.get(project_id)
        state = self.station_project_states.get(project_id)
        if (not project or not project.dispatch_only or not state or state["status"] != "SUPPLYING"
                or state.get("contract_id") != ctr.contract_id):
            return
        taken = self.consume_station_upkeep(
            station_id=ctr.dest_station_id, commodity_id=ctr.commodity_id, quantity_minor=ctr.delivered_minor,
            epoch_ns=epoch_ns, reason=f"station_construction:{project_id}",
        )
        state.update(status="AWAITING_RELEASE" if project.requires_release else "COMMISSIONING",
                     commissioning_work_ns=0, last_commissioning_ns=epoch_ns,
                     materials_consumed_minor={ctr.commodity_id: taken}, delivery_receipt_id=receipt_id)

    def release_dispatch_project(self, project_id: str, source_ref: str, epoch_ns: int) -> bool:
        """Release staged freight or commission a stock-funded local dispatch."""
        project = self._station_projects.get(project_id)
        if not project or not project.dispatch_only:
            return False
        state = self.station_project_states.get(project_id)
        if state is None:
            if project.source_station_id != project.station_id:
                return False
            materials = project.all_materials_minor()
            if any(self.available_stock_minor(project.station_id, cid) < qty for cid, qty in materials):
                return False
            consumed = {
                cid: self.consume_station_upkeep(
                    station_id=project.station_id, commodity_id=cid, quantity_minor=qty,
                    epoch_ns=epoch_ns, reason=f"station_construction:{project_id}",
                )
                for cid, qty in materials
            }
            state = {"materials_consumed_minor": consumed}
            self.station_project_states[project_id] = state
        elif state["status"] != "AWAITING_RELEASE":
            return state["status"] in ("COMMISSIONING", "DEFERRED_COMMISSIONING", "COMMISSIONED")
        state.update(status="COMMISSIONING", release_ref=source_ref,
                     commissioning_work_ns=0, last_commissioning_ns=epoch_ns)
        self._dirty_sql = True
        return True

    def _advance_station_projects(self, epoch_ns: int) -> list[dict[str, Any]]:
        review_due = epoch_ns >= self._next_project_review_ns
        if review_due:
            self._next_project_review_ns = (epoch_ns // PROJECT_REVIEW_NS + 1) * PROJECT_REVIEW_NS
        events: list[dict[str, Any]] = []
        for project in self._station_projects.values():
            sid = project.station_id
            pid = project.project_id
            if pid in self.commissioned_station_projects:
                continue
            if not self._project_is_unlocked(project):
                continue

            pstate = self.station_project_states.get(pid)
            if isinstance(pstate, dict) and pstate.get("status") in ("COMMISSIONING", "DEFERRED_COMMISSIONING"):
                last_ns = int(pstate.get("last_commissioning_ns", epoch_ns))
                dt_ns = max(0, int(epoch_ns) - last_ns)
                pstate["last_commissioning_ns"] = int(epoch_ns)
                stalled, _ = self.station_has_survival_deficit(sid)
                if stalled:
                    pstate["status"] = "DEFERRED_COMMISSIONING"
                    self._dirty_sql = True
                    continue
                pstate["status"] = "COMMISSIONING"
                work_ns = int(pstate.get("commissioning_work_ns", 0)) + dt_ns
                pstate["commissioning_work_ns"] = work_ns
                self._dirty_sql = True
                if work_ns >= int(project.commissioning_duration_ns):
                    self.commissioned_station_projects[pid] = int(epoch_ns)
                    pstate["status"] = "COMMISSIONED"
                    pstate["commissioning_work_ns"] = int(project.commissioning_duration_ns)
                    self._apply_project_commissioned_outcomes(project, apply_storage_bonus=True)
                    events.append({
                        "kind": "station_project_commissioned",
                        "station_id": sid,
                        "project_id": pid,
                        "epoch_ns": int(epoch_ns),
                    })
                continue

            if project.dispatch_only:
                if review_due and pstate["status"] == "SUPPLYING":
                    self._offer_dispatch_project(project, pstate, epoch_ns)
                continue

            mats = project.all_materials_minor()
            all_on_hand = all(self.available_stock_minor(sid, cid) >= req_m for cid, req_m in mats)
            if not review_due and not all_on_hand:
                continue
            stalled, _ = self.station_has_survival_deficit(sid)
            if stalled and not review_due:
                continue

            offers_by_comm: dict[str, list[FreightContract]] = {cid: [] for cid, _ in mats}
            incoming_by_comm: dict[str, int] = {cid: 0 for cid, _ in mats}
            all_offers: list[FreightContract] = []
            for ctr in self.contracts.values():
                if ctr.dest_station_id != sid or ctr.commodity_id not in offers_by_comm:
                    continue
                cid_c = ctr.commodity_id
                if ctr.status == "OFFERED" and ctr.source == "STATION_PROJECT":
                    if epoch_ns >= ctr.deadline_ns:
                        ctr.status = "EXPIRED"
                        ctr.revision += 1
                        self._dirty_sql = True
                    else:
                        offers_by_comm[cid_c].append(ctr)
                        all_offers.append(ctr)
                if ctr.deadline_ns <= epoch_ns:
                    continue
                if ctr.status in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
                    incoming_by_comm[cid_c] += max(0, ctr.quantity_minor - ctr.delivered_minor)
                elif (
                    ctr.status == "OFFERED"
                    and self.available_stock_minor(ctr.source_station_id, cid_c) >= ctr.quantity_minor
                    and self.available_capacity_minor(sid, cid_c) >= ctr.quantity_minor
                    and self.wallets.get(ctr.issuer_wallet_id, {}).get("balance_minor", 0) >= ctr.reward_minor
                ):
                    incoming_by_comm[cid_c] += ctr.quantity_minor

            if stalled:
                for offer in all_offers:
                    offer.status = "CANCELLED"
                    offer.revision += 1
                    self._dirty_sql = True
                continue

            if all_on_hand:
                consumed: dict[str, int] = {}
                for cid_m, req_m in mats:
                    taken = self.consume_station_upkeep(
                        station_id=sid,
                        commodity_id=cid_m,
                        quantity_minor=req_m,
                        epoch_ns=epoch_ns,
                        reason=f"station_construction:{pid}",
                    )
                    consumed[cid_m] = int(taken)
                for offer in all_offers:
                    offer.status = "CANCELLED"
                    offer.revision += 1
                if int(project.commissioning_duration_ns) <= 0:
                    self.commissioned_station_projects[pid] = int(epoch_ns)
                    self.station_project_states[pid] = {
                        "status": "COMMISSIONED",
                        "commissioning_work_ns": 0,
                        "last_commissioning_ns": int(epoch_ns),
                        "materials_consumed_minor": consumed,
                    }
                    self._apply_project_commissioned_outcomes(project, apply_storage_bonus=True)
                    events.append({
                        "kind": "station_project_commissioned",
                        "station_id": sid,
                        "project_id": pid,
                        "epoch_ns": int(epoch_ns),
                    })
                else:
                    self.station_project_states[pid] = {
                        "status": "COMMISSIONING",
                        "commissioning_work_ns": 0,
                        "last_commissioning_ns": int(epoch_ns),
                        "materials_consumed_minor": consumed,
                    }
                    events.append({
                        "kind": "station_project_commissioning_started",
                        "station_id": sid,
                        "project_id": pid,
                        "commissioning_duration_s": round(project.commissioning_duration_ns / float(NS_PER_SECOND), 1),
                        "epoch_ns": int(epoch_ns),
                    })
                self._dirty_sql = True
                continue

            if not review_due:
                continue
            for cid_m, req_m in mats:
                stock_m = self.available_stock_minor(sid, cid_m)
                missing = req_m - stock_m - incoming_by_comm.get(cid_m, 0)
                if missing <= 0 or offers_by_comm.get(cid_m):
                    continue
                src = project.source_station_id
                if self.available_stock_minor(src, cid_m) <= 0:
                    # Fallback to any stocked public station on same body/region for extra materials
                    src_cands = [
                        cand_sid for cand_sid, st_obj in sorted(self.catalogue.stations.items())
                        if cand_sid != sid and st_obj.public_visible and self.available_stock_minor(cand_sid, cid_m) > 0
                    ]
                    if src_cands:
                        src_cands.sort(key=lambda s: (0 if self.catalogue.stations[s].parent_body_id == project.station_body_id else 1, -self.available_stock_minor(s, cid_m), s))
                        src = src_cands[0]
                quantity = min(missing, self.available_stock_minor(src, cid_m), self.available_capacity_minor(sid, cid_m))
                total_req_all = max(1, sum(q for _, q in mats))
                reward = max(1, (project.full_reward_minor * quantity) // (req_m if len(mats) == 1 else total_req_all))
                budget = self.wallets.get(f"wallet_station_{sid}", {}).get("balance_minor", 0)
                if quantity > 0 and budget >= reward:
                    spec_m = self.commodity_specs.get(cid_m)
                    suffix = "Construction Spares" if cid_m == "machine_parts_kg" else f"{spec_m.name if spec_m else cid_m}"
                    self.create_dynamic_contract(
                        title=f"{project.title} · {suffix}",
                        source_station_id=src,
                        dest_station_id=sid,
                        commodity_id=cid_m,
                        quantity_minor=quantity,
                        reward_minor=reward,
                        deadline_ns=epoch_ns + PROJECT_FREIGHT_TERM_NS,
                        epoch_ns=epoch_ns,
                        source="STATION_PROJECT",
                        mission_kind="MAINTENANCE",
                    )
        return events

    def _station_project_notice(self, station_id: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for project in self._station_projects.values():
            if station_id not in (project.source_station_id, project.station_id):
                continue
            if not self._project_is_unlocked(project):
                continue
            sid = project.station_id
            pid = project.project_id
            mats = project.all_materials_minor()
            stock = min(project.quantity_minor, self.available_stock_minor(sid, project.commodity_id))
            done_ns = self.commissioned_station_projects.get(pid)
            pstate = self.station_project_states.get(pid) if isinstance(self.station_project_states.get(pid), dict) else {}
            if project.dispatch_only and pstate.get("status") == "SUPPLYING":
                stock = 0
            rate = self._station_rate_minor_s(sid, "cargo_kg_s", 25.0) / MINOR_PER_UNIT
            refuel_rate = self._station_rate_minor_s(sid, "refuel_main", 20.0) / MINOR_PER_UNIT
            station_name = self.catalogue.stations[sid].name
            commodity = self.commodity_specs[project.commodity_id].name.lower()
            materials_rows = []
            for cid_m, req_m in mats:
                spec_m = self.commodity_specs[cid_m]
                avail_m = min(req_m, self.available_stock_minor(sid, cid_m)) if done_ns is None and pstate.get("status") not in ("COMMISSIONING", "DEFERRED_COMMISSIONING", "AWAITING_RELEASE") else req_m
                if project.dispatch_only and pstate.get("status") == "SUPPLYING":
                    avail_m = 0
                materials_rows.append({
                    "commodity_id": cid_m,
                    "name": spec_m.name,
                    "available_minor": int(avail_m) if done_ns is None else int(req_m),
                    "required_minor": int(req_m),
                    "available_kg": round((avail_m if done_ns is None else req_m) * spec_m.kg_per_minor_unit, 1),
                    "required_kg": round(req_m * spec_m.kg_per_minor_unit, 1),
                })

            comm_dur_ns = int(project.commissioning_duration_ns)
            comm_work_ns = int(pstate.get("commissioning_work_ns", 0))
            comm_pct = 100.0 if done_ns is not None else (
                round(min(100.0, 100.0 * comm_work_ns / float(max(1, comm_dur_ns))), 1)
                if comm_dur_ns > 0 and pstate.get("status") in ("COMMISSIONING", "DEFERRED_COMMISSIONING")
                else 0.0
            )
            comm_rem_s = 0.0 if done_ns is not None else (
                max(0.0, (comm_dur_ns - comm_work_ns) / float(NS_PER_SECOND))
                if comm_dur_ns > 0 and pstate.get("status") in ("COMMISSIONING", "DEFERRED_COMMISSIONING")
                else round(comm_dur_ns / float(NS_PER_SECOND), 1)
            )

            if done_ns is not None:
                status = "COMMISSIONED"
                if project.outcome_note:
                    summary = project.outcome_note
                else:
                    summary = f"Online. New cargo transfers at {station_name} run at {rate:g} kg/s (was {rate / project.cargo_rate_multiplier:g} kg/s)."
            elif pstate.get("status") in ("COMMISSIONING", "DEFERRED_COMMISSIONING"):
                stalled = pstate.get("status") == "DEFERRED_COMMISSIONING"
                status = "DEFERRED" if stalled else "COMMISSIONING"
                rem_h = comm_rem_s / 3_600.0
                if stalled:
                    summary = f"Commissioning paused at {comm_pct:.0f}% ({rem_h:.1f} h remaining) — {station_name} needs life-support reserves before crews can resume installation."
                else:
                    note = project.commissioning_note or f"Yard crews are installing {project.title}."
                    summary = f"Commissioning {comm_pct:.0f}% ({rem_h:.1f} h remaining). {note}"
            elif pstate.get("status") == "AWAITING_RELEASE":
                status = "AWAITING_RELEASE"
                summary = "Replacement kit installed. The Belt Yard Union is waiting for the release agreement."
            else:
                stalled, _ = self.station_has_survival_deficit(sid)
                status = "DEFERRED" if stalled else "SUPPLYING"
                if len(mats) == 1:
                    progress = f"{stock / MINOR_PER_UNIT:g} of {project.quantity_minor / MINOR_PER_UNIT:g} kg of {commodity} on hand."
                else:
                    prog_parts = [f"{m['available_kg']:g}/{m['required_kg']:g} kg {m['name'].lower()}" for m in materials_rows]
                    progress = f"Materials on hand: {', '.join(prog_parts)}."
                if stalled:
                    summary = (
                        f"{progress} The yard is waiting for life-support reserves before it can install "
                        f"{'the gantry' if pid == 'ceres_high_cargo_gantry' else project.title.lower()}."
                    )
                elif project.supply_note:
                    summary = f"{progress} {project.supply_note}"
                else:
                    summary = (f"{progress} The yard needs spares for a second cargo drive bank. "
                               f"Take spares freight or sell parts at {station_name}.")
            out.append({
                "project_id": pid,
                "title": project.title,
                "status": status,
                "summary": summary,
                "station_id": sid,
                "commodity_id": project.commodity_id,
                "available_minor": stock if done_ns is None else 0,
                "required_minor": project.quantity_minor,
                "materials": materials_rows,
                "cargo_kg_s": rate,
                "refuel_kg_s": refuel_rate,
                "commissioning_pct": comm_pct,
                "commissioning_remaining_s": round(comm_rem_s, 1),
                "commissioned_ns": str(done_ns) if done_ns is not None else None,
            })
        return out

    def _ensure_live_indexes(self) -> None:
        if getattr(self, "_live_ready", False):
            return
        self._live_berths = {k: v for k, v in self.berth_reservations.items() if v.status == "ACTIVE"}
        self._live_reservations = {k: v for k, v in self.reservations.items() if v.status == "ACTIVE"}
        self._live_res_by_slot: dict[tuple[str, str], dict[str, ReservationRecord]] = {}
        for rid, r in self._live_reservations.items():
            self._live_res_by_slot.setdefault((r.entity_id, r.commodity_id), {})[rid] = r
        self._live_contracts = {
            k: v for k, v in self.contracts.items() if v.status in ("RESERVED", "ACCEPTED", "IN_PROGRESS")
        }
        self._live_jobs = {k: v for k, v in self.transfer_jobs.items() if v.status == "ACTIVE"}
        self._live_lots = {k: v for k, v in self.cargo_lots.items() if v.status in ("HOLD", "RESERVED", "TRANSIT")}
        self._live_refinery_jobs: dict[str, RefineryJob] = {
            k: v for k, v in self.refinery_jobs.items() if v.status == "IN_PROGRESS"
        }
        self._next_expire_due_ns = 0
        self._live_ready = True

    def _track_berth(self, br: BerthReservation) -> None:
        self._ensure_live_indexes()
        self._live_berths[br.berth_res_id] = br
        if self._next_expire_due_ns == 0 or br.expires_ns < self._next_expire_due_ns:
            self._next_expire_due_ns = int(br.expires_ns)

    def _track_reservation(self, res: ReservationRecord) -> None:
        self._ensure_live_indexes()
        self._live_reservations[res.reservation_id] = res
        self._live_res_by_slot.setdefault((res.entity_id, res.commodity_id), {})[res.reservation_id] = res
        if self._next_expire_due_ns == 0 or res.expires_ns < self._next_expire_due_ns:
            self._next_expire_due_ns = int(res.expires_ns)

    def _track_contract(self, ctr: FreightContract) -> None:
        self._ensure_live_indexes()
        self._live_contracts[ctr.contract_id] = ctr
        if self._next_expire_due_ns == 0 or ctr.deadline_ns < self._next_expire_due_ns:
            self._next_expire_due_ns = int(ctr.deadline_ns)

    def _track_job(self, job: TransferJob) -> None:
        self._ensure_live_indexes()
        self._live_jobs[job.transfer_id] = job

    def _track_lot(self, lot: CargoLot) -> None:
        self._ensure_live_indexes()
        self._live_lots[lot.lot_id] = lot

    def available_stock_minor(self, station_id: str, commodity_id: str) -> int:
        slot = self.inventory.get((station_id, commodity_id))
        if slot is None:
            return 0
        self._ensure_live_indexes()
        slot_res = self._live_res_by_slot.get((station_id, commodity_id))
        if not slot_res:
            return max(0, slot.quantity_minor)
        res_out = 0
        for rid, r in list(slot_res.items()):
            if r.status != "ACTIVE":
                slot_res.pop(rid, None)
                self._live_reservations.pop(rid, None)
                continue
            if r.direction == "OUT":
                res_out += r.quantity_minor
        return max(0, slot.quantity_minor - res_out)

    def available_capacity_minor(self, station_id: str, commodity_id: str) -> int:
        slot = self.inventory.get((station_id, commodity_id))
        if slot is None:
            return 0
        self._ensure_live_indexes()
        slot_res = self._live_res_by_slot.get((station_id, commodity_id))
        if not slot_res:
            return max(0, slot.capacity_minor - slot.quantity_minor)
        res_in = 0
        for rid, r in list(slot_res.items()):
            if r.status != "ACTIVE":
                slot_res.pop(rid, None)
                self._live_reservations.pop(rid, None)
                continue
            if r.direction == "IN":
                res_in += r.quantity_minor
        return max(0, slot.capacity_minor - slot.quantity_minor - res_in)

    def _ensure_station_profile_cache(self) -> None:
        chash = str(getattr(self.catalogue, "catalogue_hash", ""))
        if not self._station_profile_cache or self._station_profile_cache_hash != chash:
            from .supply_network import build_sol_supply_network

            net = build_sol_supply_network(self.catalogue)
            self._station_profile_cache = dict(net.stations)
            self._station_profile_cache_hash = chash
            self._station_producer_comms: dict[str, frozenset[str]] = {}
            self._station_recipe_inputs: dict[str, frozenset[str]] = {}
            self._station_consumer_comms: dict[str, frozenset[str]] = {}
            for psid, prof in net.stations.items():
                self._station_producer_comms[psid] = frozenset(prof.produces)
                r_ins = frozenset(c for r in prof.recipes for c in r.inputs)
                self._station_recipe_inputs[psid] = r_ins
                self._station_consumer_comms[psid] = frozenset(prof.consumes) | r_ins

    def _station_supply_profile(self, station_id: str) -> Any | None:
        self._ensure_station_profile_cache()
        return self._station_profile_cache.get(str(station_id))

    def _current_epoch_ns(self, now_ns: int | None = None) -> int:
        if now_ns is not None:
            return int(now_ns)
        if self._last_clock_ns > 0:
            return int(self._last_clock_ns)
        if self.scheduler.nodes:
            return max(int(n.epoch_ns) for n in self.scheduler.nodes.values())
        return 0

    def record_arrival(self, station_id: str, commodity_id: str, quantity_minor: int, epoch_ns: int) -> None:
        """Record a physical commodity delivery into station stock so scarcity premiums cool over 48h (LS-02)."""
        qty_m = int(quantity_minor)
        if qty_m <= 0:
            return
        ep = int(epoch_ns)
        if ep > self._last_clock_ns:
            self._last_clock_ns = ep
        key = (str(station_id), str(commodity_id))
        hist = self.recent_arrivals.setdefault(key, [])
        hist.append((ep, qty_m))
        cutoff = ep - ARRIVAL_COOLING_WINDOW_NS
        if len(hist) > 32 or (hist and hist[0][0] < cutoff):
            self.recent_arrivals[key] = [(t, q) for t, q in hist if t >= cutoff][-32:]
        blocked_set = self._blocked_recipe_inputs.get(str(station_id))
        if blocked_set is not None and str(commodity_id) in blocked_set:
            blocked_set.discard(str(commodity_id))
        if self._on_arrival_unblock_cb is not None:
            self._on_arrival_unblock_cb(str(station_id), str(commodity_id))
        self._dirty_sql = True

    def station_has_survival_deficit(self, station_id: str, *, threshold_ratio: float = 0.40) -> tuple[bool, list[str]]:
        """Return whether a station has any active SURVIVAL commodity reserve deficit below its safety floor."""
        sid = str(station_id)
        low_comms: list[str] = []
        for cid, cap_floor in (
            ("o2_kg", 200_000),
            ("potable_water_kg", 200_000),
            ("rations_kg", 200_000),
            ("medical_kg", 80_000),
        ):
            spec = self.commodity_specs.get(cid)
            if spec is None or spec.demand_tier != "SURVIVAL":
                continue
            if (sid, cid) not in self.inventory:
                continue
            avail = self.available_stock_minor(sid, cid)
            tgt = max(1, int(spec.target_stock_minor))
            floor_m = min(int(round(tgt * float(threshold_ratio))), cap_floor)
            if avail < floor_m:
                low_comms.append(cid)
        return (len(low_comms) > 0), low_comms

    def _price_pair_minor_fast(
        self,
        station_id: str,
        commodity_id: str,
        *,
        now_ns: int | None = None,
    ) -> tuple[int, int]:
        """Zero-allocation integer pricing path identical to `explain_station_price`."""
        sid = str(station_id)
        cid = str(commodity_id)
        spec = self.commodity_specs[cid]
        avail = self.available_stock_minor(sid, cid)
        tgt = max(1, int(spec.target_stock_minor))
        floor_m = max(1, tgt >> 3)
        ratio = float(tgt) / float(avail if avail > floor_m else floor_m)
        tier = spec.demand_tier
        if tier == "SURVIVAL":
            exp = 0.52 if avail < tgt else 0.38
        elif tier == "OPTIONAL":
            exp = 0.28 if avail < tgt else 0.24
        else:
            exp = 0.45 if avail < tgt else 0.36
        mult = ratio ** exp

        self._ensure_station_profile_cache()
        is_blocked_in = cid in self._blocked_recipe_inputs.get(sid, ())
        if cid in self._station_producer_comms.get(sid, ()) and not is_blocked_in:
            mult *= 0.90
        elif is_blocked_in:
            mult *= 1.22
        elif cid in self._station_recipe_inputs.get(sid, ()) and (100.0 * avail) < (40.0 * tgt):
            mult *= 1.14
        elif cid in self._station_consumer_comms.get(sid, ()):
            mult *= 1.06

        if tier == "OPTIONAL":
            has_def, _ = self.station_has_survival_deficit(sid, threshold_ratio=0.40)
            if has_def:
                mult *= 0.85

        hist = self.recent_arrivals.get((sid, cid))
        if hist:
            t_ns = self._current_epoch_ns(now_ns)
            eff_arr = 0.0
            win_f = float(ARRIVAL_COOLING_WINDOW_NS)
            for arr_ns, qty_m in hist:
                age_ns = t_ns - int(arr_ns)
                if age_ns < 0:
                    age_ns = 0
                if age_ns <= ARRIVAL_COOLING_WINDOW_NS:
                    eff_arr += float(qty_m) * (1.0 - (age_ns / win_f))
            if eff_arr > 0.0:
                denom = float(tgt >> 2) if (tgt >> 2) > 100_000 else 100_000.0
                cool_frac = min(0.18, (eff_arr / denom) * 0.14)
                if cool_frac >= 0.01:
                    mult *= (1.0 - cool_frac)

        proj_disc_pct, _ = self._station_project_market_discount(sid, cid)
        if proj_disc_pct > 0.0:
            mult *= max(0.70, 1.0 - (proj_disc_pct / 100.0))

        raw = int(round(spec.base_price_minor * mult))
        snapped = (raw // 10) * 10
        if snapped < spec.min_price_minor:
            snapped = spec.min_price_minor
        elif snapped > spec.max_price_minor:
            snapped = spec.max_price_minor
        buy_p = 20 if snapped < 20 else snapped
        sell_p = (int(round(buy_p * 0.88)) // 10) * 10
        if sell_p > buy_p - 10:
            sell_p = buy_p - 10
        if sell_p < 10:
            sell_p = 10
        return buy_p, sell_p

    def explain_station_price(
        self,
        station_id: str,
        commodity_id: str,
        *,
        now_ns: int | None = None,
    ) -> dict[str, Any]:
        """Compute bounded local buy/sell prices with plain-English drivers (LS-02 · ADR-105)."""
        sid = str(station_id)
        cid = str(commodity_id)
        spec = self.commodity_specs[cid]
        t_ns = self._current_epoch_ns(now_ns)
        avail = self.available_stock_minor(sid, cid)
        tgt = max(1, int(spec.target_stock_minor))
        stock_pct = (100.0 * avail) / float(tgt)
        floor_m = max(1, tgt // 8)
        ratio = float(tgt) / float(max(avail, floor_m))

        # Demand-tier elasticity: survival goods swing faster on scarcity than optional upgrades
        if spec.demand_tier == "SURVIVAL":
            exp = 0.52 if avail < tgt else 0.38
        elif spec.demand_tier == "OPTIONAL":
            exp = 0.28 if avail < tgt else 0.24
        else:
            exp = 0.45 if avail < tgt else 0.36
        mult = ratio ** exp

        drivers: list[str] = []
        if avail <= 0:
            drivers.append(f"{spec.name} bin empty (0% of target reserve)")
        elif stock_pct < 35.0:
            drivers.append(f"{spec.demand_tier.title()} reserve low ({stock_pct:.0f}% of target)")
        elif stock_pct > 150.0:
            drivers.append(f"Local stock surplus ({stock_pct:.0f}% of target)")
        else:
            drivers.append(f"Local reserve steady ({stock_pct:.0f}% of target)")

        # Local production / refinery input cost factors
        prof = self._station_supply_profile(sid)
        is_producer = bool(prof is not None and cid in prof.produces)
        is_recipe_in = bool(
            prof is not None and any(cid in r.inputs for r in prof.recipes)
        )
        is_consumer = bool(prof is not None and (cid in prof.consumes or is_recipe_in))
        is_blocked_in = cid in self._blocked_recipe_inputs.get(sid, set())

        if is_producer and not is_blocked_in:
            mult *= 0.90
            drivers.append("Local producer: lower extraction/fabrication cost (-10%)")
        elif is_blocked_in:
            mult *= 1.22
            drivers.append("Refinery/processor input late — local recipe blocked (+22%)")
        elif is_recipe_in and stock_pct < 40.0:
            mult *= 1.14
            drivers.append("Local refinery feedstock running low (+14%)")
        elif is_consumer:
            mult *= 1.06
            drivers.append("Local station consumption demand (+6%)")

        # Optional demand deferral when station faces an active survival shortage
        optional_deferred = False
        if spec.demand_tier == "OPTIONAL":
            has_def, def_list = self.station_has_survival_deficit(sid, threshold_ratio=0.40)
            if has_def:
                optional_deferred = True
                mult *= 0.85
                drivers.append(
                    f"Optional upgrade demand deferred during survival deficit ({', '.join(def_list[:2])})"
                )

        # Recent arrivals cooling (48h decaying window) so deliveries cool scarcity premiums
        cool_pct = 0.0
        hist = self.recent_arrivals.get((sid, cid))
        if hist:
            eff_arr = 0.0
            for arr_ns, qty_m in hist:
                age_ns = max(0, t_ns - int(arr_ns))
                if age_ns <= ARRIVAL_COOLING_WINDOW_NS:
                    weight = 1.0 - (age_ns / float(ARRIVAL_COOLING_WINDOW_NS))
                    eff_arr += float(qty_m) * weight
            if eff_arr > 0.0:
                cool_frac = min(0.18, (eff_arr / float(max(100_000, tgt // 4))) * 0.14)
                if cool_frac >= 0.01:
                    mult *= (1.0 - cool_frac)
                    cool_pct = cool_frac * 100.0
                    drivers.append(f"Recent deliveries cooling scarcity premium (-{cool_pct:.0f}%)")

        proj_disc_pct, proj_title = self._station_project_market_discount(sid, cid)
        if proj_disc_pct > 0.0 and proj_title:
            mult *= max(0.70, 1.0 - (proj_disc_pct / 100.0))
            drivers.append(f"{proj_title} commissioned efficiency (-{proj_disc_pct:.0f}%)")

        raw = int(round(spec.base_price_minor * mult))
        snapped = max(spec.min_price_minor, min(spec.max_price_minor, (raw // 10) * 10))
        buy_p = max(20, snapped)
        # Strict anti-arbitrage spread: sell price is ALWAYS strictly below buy price
        sell_p = max(10, min(buy_p - 10, (int(round(buy_p * 0.88)) // 10) * 10))
        if sell_p >= buy_p:
            sell_p = max(10, buy_p - 10)
        return {
            "commodity_id": cid,
            "buy_price_minor": int(buy_p),
            "sell_price_minor": int(sell_p),
            "spread_minor": int(buy_p - sell_p),
            "base_price_minor": int(spec.base_price_minor),
            "stock_pct_of_target": round(stock_pct, 1),
            "demand_tier": str(spec.demand_tier),
            "grade": str(spec.grade),
            "handling_profile": str(spec.handling_profile),
            "optional_deferred": bool(optional_deferred),
            "arrival_cooling_pct": round(cool_pct, 1),
            "price_drivers": drivers,
        }

    def unit_price_minor(self, station_id: str, commodity_id: str, *, now_ns: int | None = None) -> int:
        return self._price_pair_minor_fast(station_id, commodity_id, now_ns=now_ns)[0]

    def sell_price_minor(self, station_id: str, commodity_id: str, *, now_ns: int | None = None) -> int:
        return self._price_pair_minor_fast(station_id, commodity_id, now_ns=now_ns)[1]

    def station_berth_queue(self, station_id: str, *, epoch_ns: int | None = None) -> dict[str, Any]:
        """Compute live berth occupancy, active reservations, and estimated queue delay at `station_id`."""
        sid = str(station_id)
        st = self.catalogue.stations.get(sid)
        total_b = len(st.ports) if (st is not None and st.ports) else 1
        t_ns = self._current_epoch_ns(epoch_ns)
        occ_berths: set[str] = set()
        for nd in self.scheduler.nodes.values():
            if nd.fidelity == "DOCKED" and nd.docked_station_id == sid and nd.docked_berth_id:
                occ_berths.add(str(nd.docked_berth_id))
        res_berths: set[str] = set()
        self._ensure_live_indexes()
        for br in self._live_berths.values():
            if br.status == "ACTIVE" and br.station_id == sid and br.expires_ns > t_ns:
                res_berths.add(str(br.berth_id))
        busy = occ_berths | res_berths
        free_b = max(0, total_b - len(busy))
        queued = max(0, (len(occ_berths) + len(res_berths)) - total_b)
        est_wait_s = 0.0 if free_b > 0 else float(900 * (queued + 1))
        return {
            "station_id": sid,
            "total_berths": int(total_b),
            "occupied_berths": len(occ_berths),
            "reserved_berths": len(res_berths),
            "free_berths": int(free_b),
            "queued_ships": int(queued),
            "est_wait_s": round(est_wait_s, 1),
            "congested": free_b == 0,
        }

    def find_return_loads_for(
        self,
        dest_station_id: str,
        return_target_station_id: str | None = None,
        *,
        ship_id: str | None = None,
        exclude_contract_id: str | None = None,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        """Surface matching stock-backed return-load offers departing from `dest_station_id` (LS-02)."""
        dst = str(dest_station_id)
        ret_tgt = str(return_target_station_id or "")
        dst_st = self.catalogue.stations.get(dst)
        dst_reg = (dst_st.region_id if dst_st and dst_st.region_id else "")
        node = self.scheduler.nodes.get(str(ship_id)) if ship_id else None
        cap_kg = float(node.engineering.cargo_cap_kg) if node is not None else 2_000.0

        matches: list[tuple[int, int, str, dict[str, Any]]] = []
        for c in self.contracts.values():
            if c.status != "OFFERED" or c.contract_id == exclude_contract_id:
                continue
            if c.source_station_id != dst:
                continue
            spec = self.commodity_specs.get(c.commodity_id) or COMMODITY_SPECS[c.commodity_id]
            mass_kg = round(c.quantity_minor * spec.kg_per_minor_unit, 3)
            if mass_kg > cap_kg + 1e-6:
                continue
            if self.available_stock_minor(c.source_station_id, c.commodity_id) < c.quantity_minor:
                continue
            c_dst = self.catalogue.stations.get(c.dest_station_id)
            if c_dst is not None and not c_dst.public_visible:
                continue
            direct = bool(ret_tgt and c.dest_station_id == ret_tgt)
            same_reg = bool(c_dst and dst_reg and c_dst.region_id == dst_reg)
            rank = 0 if direct else (1 if same_reg else 2)
            matches.append((
                rank,
                -int(c.reward_minor),
                c.contract_id,
                {
                    "contract_id": c.contract_id,
                    "title": c.title,
                    "contract_type": c.contract_type,
                    "commodity_id": c.commodity_id,
                    "commodity_name": spec.name,
                    "grade": spec.grade,
                    "demand_tier": spec.demand_tier,
                    "mass_kg": mass_kg,
                    "source_station_id": c.source_station_id,
                    "dest_station_id": c.dest_station_id,
                    "dest_station_name": c_dst.name if c_dst else self._humanize_berth_label(c.dest_station_id),
                    "reward_minor": int(c.reward_minor),
                    "reward_cr": round(c.reward_minor / float(CURRENCY_MINOR_PER_CR), 2),
                    "direct_backhaul": direct,
                },
            ))
        matches.sort(key=lambda item: (item[0], item[1], item[2]))
        return [m[3] for m in matches[: max(1, int(limit))]]

    def compute_contract_pricing(
        self,
        source_station_id: str,
        dest_station_id: str,
        commodity_id: str,
        quantity_minor: int,
        *,
        ship_id: str | None = None,
        now_ns: int | None = None,
        deadline_ns: int | None = None,
        contract_type: str = "FREIGHT",
    ) -> dict[str, Any]:
        """Itemize contract pay & cost drivers: handling, loaded-vs-empty fuel, berth queue, deadhead & urgency (LS-02)."""
        spec = self.commodity_specs.get(commodity_id) or COMMODITY_SPECS[commodity_id]
        t_ns = self._current_epoch_ns(now_ns)
        src_st = self.catalogue.stations.get(source_station_id)
        dst_st = self.catalogue.stations.get(dest_station_id)
        node = self.scheduler.nodes.get(str(ship_id)) if ship_id else None

        mass_kg = round(int(quantity_minor) * spec.kg_per_minor_unit, 3)
        prof_id = str(
            getattr(getattr(node, "profile", None), "profile_id", None)
            or getattr(node, "profile_id", None)
            or "epstein_torch"
        )
        try:
            prof = get_propulsion_profile(prof_id)
            isp_s = float(prof.isp_s)
        except Exception:
            isp_s = 300_000.0
        ve_mps = max(1_200.0, isp_s * G0_MPS2)

        dist_m = 2_400_000.0
        same_body = bool(src_st and dst_st and src_st.parent_body_id == dst_st.parent_body_id)
        try:
            if src_st and dst_st:
                if same_body:
                    p1 = self.catalogue.station_state_bci(src_st.station_id, t_ns).position_m
                    p2 = self.catalogue.station_state_bci(dst_st.station_id, t_ns).position_m
                else:
                    p1 = self.catalogue.body_state_sol(src_st.parent_body_id, t_ns).position_m
                    p2 = self.catalogue.body_state_sol(dst_st.parent_body_id, t_ns).position_m
                dist_m = max(1_000.0, math.hypot(p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]))
        except Exception:
            dist_m = 2_400_000.0

        if isp_s >= 15_000.0:
            eff_d = min(dist_m, 9.0e11)
            dv_est_mps = min(140_000.0, max(220.0, 2.0 * math.sqrt(0.30 * G0_MPS2 * eff_d)))
            tof_est_s = max(1_800.0, 2.0 * math.sqrt(eff_d / (0.30 * G0_MPS2)))
        else:
            dv_est_mps = 680.0 if same_body else 8_400.0
            tof_est_s = 7_200.0 if same_body else 4.0 * 86_400.0

        dry_kg = float(node.engineering.dry_mass_kg) if node is not None else 1_800.0
        cur_fuel_kg = float(node.engineering.main_fuel_kg) if node is not None else 600.0
        fuel_cap_kg = float(node.engineering.main_fuel_cap_kg) if node is not None else 1_200.0
        base_m0 = dry_kg + max(cur_fuel_kg, min(fuel_cap_kg, 200.0))
        burn_frac = 1.0 - math.exp(-dv_est_mps / ve_mps)
        empty_fuel_kg = round(min(fuel_cap_kg * 2.0, base_m0 * burn_frac), 3)
        loaded_fuel_kg = round(min(fuel_cap_kg * 2.0, (base_m0 + mass_kg) * burn_frac), 3)
        cargo_fuel_delta_kg = round(max(0.0, loaded_fuel_kg - empty_fuel_kg), 3)

        fuel_unit_minor = self.unit_price_minor(source_station_id, "main_fuel_kg", now_ns=t_ns) if source_station_id in self.catalogue.stations else SERVICE_PRICES_MINOR["refuel_main"][1]
        est_fuel_cost_minor = int(round(loaded_fuel_kg * fuel_unit_minor))
        cargo_fuel_delta_minor = int(round(cargo_fuel_delta_kg * fuel_unit_minor))

        # 1. Handling & cargo profile fee (bulk vs cryo vs sealed vs shielded)
        rate_100kg = HANDLING_FEE_MINOR_PER_100KG.get(spec.handling_profile, 1_500)
        base_handling_minor = max(2_000, int(round((mass_kg / 100.0) * rate_100kg)))
        # Value-tier custody insurance allowance (precision/medical goods require tighter handling)
        goods_val_minor = (int(quantity_minor) * spec.base_price_minor) // MINOR_PER_UNIT
        if spec.grade == "PRECISION":
            base_handling_minor += max(1_000, goods_val_minor // 12)
        elif spec.grade == "REFINED":
            base_handling_minor += max(400, goods_val_minor // 25)

        # 2. Fuel under load allowance (covers loaded burn + explicit mass penalty)
        fuel_under_load_minor = max(1_200, int(round(est_fuel_cost_minor * 1.25 + cargo_fuel_delta_minor * 0.75)))

        # 3. Transit time & live berth queue delay compensation (including multi-day wages/provisions for deep-Sol)
        src_q = self.station_berth_queue(source_station_id, epoch_ns=t_ns)
        dst_q = self.station_berth_queue(dest_station_id, epoch_ns=t_ns)
        total_wait_s = float(src_q["est_wait_s"]) + float(dst_q["est_wait_s"])
        transit_cap_minor = 85_000 if same_body else 450_000
        transit_time_minor = max(800, min(transit_cap_minor, int(round((tof_est_s / 3_600.0) * 650.0))))
        berth_delay_minor = int(round((total_wait_s / 900.0) * 1_800.0))
        time_and_berth_delay_minor = transit_time_minor + berth_delay_minor

        # 4. Deadhead vs return-load availability
        ret_loads = self.find_return_loads_for(dest_station_id, source_station_id, ship_id=ship_id)
        has_return = len(ret_loads) > 0
        subtotal_ops = base_handling_minor + fuel_under_load_minor + time_and_berth_delay_minor
        deadhead_or_return_minor = 0 if has_return else int(round(subtotal_ops * 0.15))

        # 5. Scarcity, demand-tier & deadline risk urgency premium
        dst_price = self.explain_station_price(dest_station_id, commodity_id, now_ns=t_ns) if dest_station_id in self.catalogue.stations else {
            "buy_price_minor": spec.base_price_minor,
            "stock_pct_of_target": 50.0,
            "price_drivers": [],
        }
        scarcity_ratio = max(0.0, (float(dst_price["buy_price_minor"]) / float(max(1, spec.base_price_minor))) - 1.0)
        tier_mult = 1.45 if spec.demand_tier == "SURVIVAL" else (1.0 if spec.demand_tier == "PRODUCTIVE" else 0.65)
        urgency_and_risk_minor = int(round(subtotal_ops * min(0.85, scarcity_ratio * 0.75 * tier_mult)))
        if str(contract_type).upper() == "SHORTAGE_RUN":
            urgency_and_risk_minor = max(urgency_and_risk_minor, int(round(subtotal_ops * 0.25)))
        if deadline_ns is not None and (int(deadline_ns) - t_ns) < int(3 * 86_400 * NS_PER_SECOND):
            urgency_and_risk_minor += int(round(subtotal_ops * 0.15))

        recommended_minor = max(
            2_500,
            min(
                2_500_000,
                ((base_handling_minor + fuel_under_load_minor + time_and_berth_delay_minor + deadhead_or_return_minor + urgency_and_risk_minor) // 100) * 100,
            ),
        )

        p_drivers: list[str] = list(dst_price.get("price_drivers", []))
        if cargo_fuel_delta_kg > 0.01:
            p_drivers.append(f"Loaded hold adds +{cargo_fuel_delta_kg:.2f} kg burn ({loaded_fuel_kg:.2f} vs {empty_fuel_kg:.2f} kg empty)")
        if total_wait_s > 0.0:
            p_drivers.append(f"Berth congestion delay (+{int(round(total_wait_s / 60.0))}m est. queue)")
        if has_return:
            p_drivers.append(f"{len(ret_loads)} return load(s) available at destination")
        else:
            p_drivers.append("Deadhead allowance (+15%, no return load posted at destination)")

        parts_txt = [
            f"Handling {base_handling_minor / 100.0:.0f} Cr ({spec.grade}/{spec.handling_profile.replace('_', ' ')})",
            f"Loaded burn {fuel_under_load_minor / 100.0:.0f} Cr (+{cargo_fuel_delta_kg:.2f} kg load delta)",
            f"Time/berth {time_and_berth_delay_minor / 100.0:.0f} Cr" + (f" (queue {int(round(total_wait_s / 60.0))}m)" if total_wait_s > 0 else ""),
        ]
        if deadhead_or_return_minor > 0:
            parts_txt.append(f"Deadhead +{deadhead_or_return_minor / 100.0:.0f} Cr")
        else:
            parts_txt.append("Return load available")
        if urgency_and_risk_minor > 0:
            parts_txt.append(f"Urgency/risk +{urgency_and_risk_minor / 100.0:.0f} Cr ({spec.demand_tier})")

        return {
            "base_handling_minor": int(base_handling_minor),
            "fuel_under_load_minor": int(fuel_under_load_minor),
            "time_and_berth_delay_minor": int(time_and_berth_delay_minor),
            "berth_delay_minor": int(berth_delay_minor),
            "deadhead_or_return_minor": int(deadhead_or_return_minor),
            "urgency_and_risk_minor": int(urgency_and_risk_minor),
            "recommended_reward_minor": int(recommended_minor),
            "empty_fuel_kg": float(empty_fuel_kg),
            "loaded_fuel_kg": float(loaded_fuel_kg),
            "cargo_mass_fuel_delta_kg": float(cargo_fuel_delta_kg),
            "est_fuel_cost_minor": int(est_fuel_cost_minor),
            "dv_est_mps": round(dv_est_mps, 1),
            "tof_est_s": round(tof_est_s, 1),
            "distance_km": round(dist_m / 1000.0, 1),
            "source_wait_s": float(src_q["est_wait_s"]),
            "dest_wait_s": float(dst_q["est_wait_s"]),
            "has_return_load": bool(has_return),
            "pay_explanation": " · ".join(parts_txt),
            "price_drivers": p_drivers,
        }

    def recompute_ship_cargo_mass(self, ship_id: str, runtime: Any | None = None) -> float:
        node = self.scheduler.nodes.get(ship_id)
        if node is None:
            return 0.0
        self._ensure_live_indexes()
        total_kg = 0.0
        for lid, lot in list(self._live_lots.items()):
            if lot.status not in ("HOLD", "RESERVED", "TRANSIT"):
                self._live_lots.pop(lid, None)
                continue
            if lot.custodian_entity_id == ship_id:
                spec = COMMODITY_SPECS.get(lot.commodity_id)
                if spec is not None:
                    total_kg += float(lot.quantity_minor) * spec.kg_per_minor_unit
        node.engineering.cargo_mass_kg = round(total_kg, 6)
        if runtime is not None:
            rec = runtime.registry.get(ship_id)
            if rec is not None and rec.actor is not None:
                rec.actor.systems.cargo_kg = node.engineering.cargo_mass_kg
                rec.actor.systems.cargo_cap_kg = node.engineering.cargo_cap_kg
        return node.engineering.cargo_mass_kg

    def ship_reserved_inbound_kg(self, ship_id: str) -> float:
        self._ensure_live_indexes()
        in_kg = 0.0
        for jid, job in list(self._live_jobs.items()):
            if job.status != "ACTIVE":
                self._live_jobs.pop(jid, None)
                continue
            if job.ship_id == ship_id and job.direction == "LOAD" and job.commodity_id:
                rem = max(0, job.target_minor - job.moved_minor)
                in_kg += rem * COMMODITY_SPECS[job.commodity_id].kg_per_minor_unit
        return in_kg

    def ship_free_cargo_kg(self, ship_id: str) -> float:
        node = self.scheduler.nodes.get(ship_id)
        if node is None:
            return 0.0
        used = self.recompute_ship_cargo_mass(ship_id) + self.ship_reserved_inbound_kg(ship_id)
        return max(0.0, float(node.engineering.cargo_cap_kg) - used)

    # --- Berth Reservations ---
    def berth_reserved_by(self, station_id: str, berth_id: str, epoch_ns: int) -> str | None:
        self._expire_records(epoch_ns)
        self._ensure_live_indexes()
        for bid_k, br in list(self._live_berths.items()):
            if br.status != "ACTIVE":
                self._live_berths.pop(bid_k, None)
                continue
            if br.station_id == station_id and br.berth_id == berth_id and br.expires_ns > epoch_ns:
                return br.ship_id
        return None

    def berth_blocker_for_dock(self, station_id: str, berth_id: str, ship_id: str, epoch_ns: int) -> str | None:
        holder = self.berth_reserved_by(station_id, berth_id, epoch_ns)
        if holder is not None and holder != ship_id:
            return holder
        return None

    def _check_idempotent_command(
        self,
        principal_id: str,
        command_id: str | None,
        action_payload: dict[str, Any],
    ) -> tuple[str | None, str | None, dict[str, Any] | None]:
        if not command_id:
            return None, None, None
        key = (str(principal_id), str(command_id))
        digest = _sha256_text(_canonical_json(action_payload))
        prev = self.command_cache.get(key)
        if prev is not None:
            prev_hash, prev_out = prev
            if prev_hash != digest:
                return key[1], digest, {
                    "ok": False,
                    "reason": "command_id_conflict",
                    "http_status": 409,
                }
            return key[1], digest, {**prev_out, "replayed": True}
        return key[1], digest, None

    def _store_command_result(
        self,
        principal_id: str,
        command_id: str | None,
        digest: str | None,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        if command_id and digest and not result.get("replayed") and result.get("reason") != "command_id_conflict":
            self.command_cache[(str(principal_id), str(command_id))] = (digest, dict(result))
            self._dirty_sql = True
        return result

    def _transfer_money(
        self,
        *,
        debit_wallet_id: str,
        credit_wallet_id: str,
        amount_minor: int,
        settlement_ref: str,
        reason: str,
        epoch_ns: int,
    ) -> tuple[bool, str | None]:
        amt = int(amount_minor)
        if amt <= 0:
            return True, None
        sref = str(settlement_ref)
        if sref in self.settled_refs:
            return True, "already_settled"
        if debit_wallet_id == credit_wallet_id:
            return False, "identical_wallets"
        dw = self.wallets.get(debit_wallet_id)
        cw = self.wallets.get(credit_wallet_id)
        if dw is None or cw is None:
            return False, "unknown_wallet"
        if int(dw["balance_minor"]) < amt:
            return False, "insufficient_funds"
        dw["balance_minor"] = int(dw["balance_minor"]) - amt
        cw["balance_minor"] = int(cw["balance_minor"]) + amt
        seq = self._next_seq()
        sid = f"stl_{uuid.uuid4().hex[:12]}"
        self.settled_refs.add(sref)
        self.money_ledger.append({
            "settlement_id": sid,
            "settlement_ref": sref,
            "event_seq": seq,
            "epoch_ns": int(epoch_ns),
            "debit_wallet": debit_wallet_id,
            "credit_wallet": credit_wallet_id,
            "amount_minor": amt,
            "reason": reason,
        })
        self._dirty_sql = True
        return True, None

    def _record_commodity_move(
        self,
        *,
        movement_id: str,
        commodity_id: str,
        source_entity_id: str | None,
        dest_entity_id: str | None,
        quantity_minor: int,
        reason: str,
        epoch_ns: int,
    ) -> None:
        if quantity_minor <= 0:
            return
        self.commodity_ledger.append({
            "movement_id": movement_id,
            "event_seq": self._next_seq(),
            "epoch_ns": int(epoch_ns),
            "commodity_id": commodity_id,
            "source_entity_id": source_entity_id,
            "dest_entity_id": dest_entity_id,
            "quantity_minor": int(quantity_minor),
            "reason": reason,
        })
        self._dirty_sql = True

    def reserve_berth(
        self,
        *,
        ship_id: str,
        station_id: str,
        berth_id: str | None,
        principal_id: str,
        duration_s: float = 3_600.0,
        purpose: str = "FREIGHT",
        command_id: str | None = None,
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        st = self.catalogue.stations.get(str(station_id))
        if st is None or not st.ports:
            return {"ok": False, "reason": "unknown_station"}
        bid = str(berth_id or st.ports[0].berth_id)
        if bid not in {p.berth_id for p in st.ports}:
            return {"ok": False, "reason": "unknown_berth"}

        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id, {"op": "reserve_berth", "ship_id": ship_id, "station_id": station_id, "berth_id": bid, "purpose": purpose},
        )
        if replay is not None:
            return replay

        now_ns = int(node.epoch_ns)
        self._expire_records(now_ns)

        # Check current physical occupant OR competing active berth reservation
        occ = next(
            (n.ship_id for n in self.scheduler.nodes.values() if n.ship_id != ship_id and n.fidelity == "DOCKED" and n.docked_station_id == station_id and n.docked_berth_id == bid),
            None,
        )
        if occ is not None:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "berth_occupied", "occupant_ship_id": occ})

        self._ensure_live_indexes()
        for bid_k, br in list(self._live_berths.items()):
            if br.status != "ACTIVE":
                self._live_berths.pop(bid_k, None)
                continue
            if br.station_id == station_id and br.berth_id == bid:
                if br.ship_id != ship_id:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "berth_reserved", "reserved_ship_id": br.ship_id})
                # Extend own active reservation
                br.expires_ns = max(br.expires_ns, now_ns + int(round(max(60.0, float(duration_s)) * NS_PER_SECOND)))
                self._dirty_sql = True
                return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "berth_reservation": br.to_dict()})

        br = BerthReservation(
            berth_res_id=f"bres_{uuid.uuid4().hex[:10]}",
            station_id=str(station_id),
            berth_id=bid,
            ship_id=str(ship_id),
            account_id=str(principal_id),
            purpose=str(purpose or "FREIGHT"),
            expires_ns=now_ns + int(round(max(60.0, float(duration_s)) * NS_PER_SECOND)),
            status="ACTIVE",
            created_ns=now_ns,
        )
        self.berth_reservations[br.berth_res_id] = br
        self._track_berth(br)
        self._dirty_sql = True
        if self.on_trade_mutated:
            self.on_trade_mutated(ship_id, True)
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "berth_reservation": br.to_dict()})

    def release_berth_reservation(self, berth_res_id: str, ship_id: str) -> dict[str, Any]:
        br = self.berth_reservations.get(str(berth_res_id))
        if br is None or br.ship_id != str(ship_id):
            return {"ok": False, "reason": "unknown_berth_reservation"}
        if br.status == "ACTIVE":
            br.status = "RELEASED"
            self._dirty_sql = True
        return {"ok": True, "berth_reservation": br.to_dict()}

    # --- Contract Lifecycle & Unified LS-01 Contract Cards ---
    @staticmethod
    def _humanize_berth_label(raw: str) -> str:
        s = str(raw or "").strip()
        if not s:
            return "Berth Alpha"
        parts = [p for p in s.replace("-", "_").split("_") if p]
        out: list[str] = []
        for p in parts:
            pl = p.lower()
            if pl in ("l1", "l2", "l4", "l5", "hq", "leo", "geo"):
                out.append(p.upper())
            elif p.isdigit():
                out.append(p)
            else:
                out.append(p[:1].upper() + p[1:].lower())
        return " ".join(out) if out else s

    def _recommend_station_berth(self, station_id: str, *, for_ship_id: str | None = None) -> tuple[str, str, bool]:
        st = self.catalogue.stations.get(station_id)
        if st is None or not st.ports:
            return "berth_alpha", "Berth Alpha", True
        busy_berths: set[str] = set()
        for sid_n, nd in self.scheduler.nodes.items():
            if for_ship_id and sid_n == for_ship_id:
                continue
            if nd.fidelity == "DOCKED" and nd.docked_station_id == station_id and nd.docked_berth_id:
                busy_berths.add(str(nd.docked_berth_id))
        for br in self.berth_reservations.values():
            if br.status == "ACTIVE" and br.station_id == station_id:
                if not (for_ship_id and br.ship_id == for_ship_id):
                    busy_berths.add(str(br.berth_id))
        for port in st.ports:
            if port.berth_id not in busy_berths:
                return port.berth_id, self._humanize_berth_label(port.berth_id), True
        first_b = st.ports[0].berth_id
        return first_b, self._humanize_berth_label(first_b), False

    def build_contract_card(
        self,
        ctr: FreightContract,
        *,
        ship_id: str | None = None,
        now_ns: int | None = None,
    ) -> dict[str, Any]:
        """Authoritative 6-part Order & Contract Card shared identically across Godot and Web (LS-01 · ADR-104)."""
        spec = self.commodity_specs.get(ctr.commodity_id) or COMMODITY_SPECS[ctr.commodity_id]
        node = self.scheduler.nodes.get(str(ship_id)) if ship_id else None
        if now_ns is not None:
            t_ns = int(now_ns)
        elif node is not None:
            t_ns = int(node.epoch_ns)
        elif self.scheduler.nodes:
            t_ns = max(int(n.epoch_ns) for n in self.scheduler.nodes.values())
        else:
            t_ns = 0

        src_st = self.catalogue.stations.get(ctr.source_station_id)
        dst_st = self.catalogue.stations.get(ctr.dest_station_id)
        src_name = src_st.name if src_st else self._humanize_berth_label(ctr.source_station_id)
        dst_name = dst_st.name if dst_st else self._humanize_berth_label(ctr.dest_station_id)
        src_bid, src_bname, src_open = self._recommend_station_berth(ctr.source_station_id, for_ship_id=ship_id)
        dst_bid, dst_bname, dst_open = self._recommend_station_berth(ctr.dest_station_id, for_ship_id=ship_id)

        req_kg = round(ctr.quantity_minor * spec.kg_per_minor_unit, 3)
        loaded_kg = round(ctr.loaded_minor * spec.kg_per_minor_unit, 3)
        delivered_kg = round(ctr.delivered_minor * spec.kg_per_minor_unit, 3)
        gross_cr = round(ctr.reward_minor / float(CURRENCY_MINOR_PER_CR), 2)

        # 2. Plain in-universe reason for the job derived from live station stock / production state
        dst_slot = self.inventory.get((ctr.dest_station_id, ctr.commodity_id))
        dst_pct = round(100.0 * (dst_slot.quantity_minor / max(1, spec.target_stock_minor))) if dst_slot is not None else 50
        project = self._project_for_freight(ctr)
        if project and project.project_id not in self.commissioned_station_projects:
            if project.project_id == "ceres_high_cargo_gantry":
                rate = self._station_rate_minor_s(project.station_id, "cargo_kg_s", 25.0) / MINOR_PER_UNIT
                upgraded_rate = rate * project.cargo_rate_multiplier
                job_reason = f"{project.title} needs these materials. Its second drive bank raises cargo transfer speed to {upgraded_rate:g} kg/s at {dst_name}."
            else:
                job_reason = f"{project.title} needs these materials at {dst_name}. {project.supply_note or project.outcome_note}"
        elif "titan" in ctr.dest_station_id and ctr.commodity_id == "water_ice_kg":
            job_reason = f"Feedstock for 6h Titan Synth processing cycle ({dst_name} ice bin low)"
        elif "return" in ctr.contract_id or (ctr.commodity_id == "rations_kg" and "ceres_low" in ctr.dest_station_id):
            job_reason = f"Return-load crew rations for {dst_name} local life-support demand"
        elif ctr.source == "RELIEF" or dst_pct < 30:
            job_reason = f"Urgent shortage relief — {dst_name} {spec.name.lower()} reserve at {dst_pct}% of target"
        elif ctr.source == "FAILURE":
            job_reason = f"Replacement shipment after lost freight run toward {dst_name}"
        elif ctr.source == "DEMAND":
            job_reason = f"Regional supply replenishment — {dst_name} stock at {dst_pct}% of target"
        else:
            job_reason = f"Scheduled station resupply — {dst_name} {spec.name.lower()} reserve at {dst_pct}% of target"
        custom_title = str(getattr(ctr, "title", "") or "").strip()
        if custom_title and custom_title != ctr.contract_id:
            job_reason = f"{custom_title} — {job_reason}"

        # 4. Delivery window against authoritative simulation clock
        rem_s = max(0.0, (int(ctr.deadline_ns) - t_ns) / float(NS_PER_SECOND))
        if t_ns >= int(ctr.deadline_ns) or ctr.status == "EXPIRED":
            win_status = "EXPIRED"
        elif rem_s < 86_400.0:
            win_status = "URGENT"
        else:
            win_status = "ON_TIME"

        src_q = self.station_berth_queue(ctr.source_station_id, epoch_ns=t_ns)
        dst_q = self.station_berth_queue(ctr.dest_station_id, epoch_ns=t_ns)
        live_pricing = self.compute_contract_pricing(
            ctr.source_station_id,
            ctr.dest_station_id,
            ctr.commodity_id,
            ctr.quantity_minor,
            ship_id=ship_id,
            now_ns=t_ns,
            deadline_ns=ctr.deadline_ns,
            contract_type=ctr.contract_type,
        )
        return_loads = self.find_return_loads_for(
            ctr.dest_station_id,
            ctr.source_station_id,
            ship_id=ship_id,
            exclude_contract_id=ctr.contract_id,
        )

        # 5. Expected costs & estimated net pay (explicitly distinguished from Actual gross payout)
        prof_id = str(
            getattr(getattr(node, "profile", None), "profile_id", None)
            or getattr(node, "profile_id", None)
            or "epstein_torch"
        )
        same_body = bool(src_st and dst_st and src_st.parent_body_id == dst_st.parent_body_id)
        cur_fuel_kg = float(node.engineering.main_fuel_kg) if node is not None else 600.0
        est_fuel_kg = round(float(live_pricing["loaded_fuel_kg"]), 2)
        empty_fuel_kg = round(float(live_pricing["empty_fuel_kg"]), 2)
        cargo_fuel_delta_kg = round(float(live_pricing["cargo_mass_fuel_delta_kg"]), 2)
        est_fuel_cost_cr = round(float(live_pricing["est_fuel_cost_minor"]) / float(CURRENCY_MINOR_PER_CR), 2)
        est_handling_cr = 0.0
        est_total_cost_cr = round(est_fuel_cost_cr + est_handling_cr, 2)
        est_net_cr = round(gross_cr - est_total_cost_cr, 2)
        best_ret_cr = float(return_loads[0]["reward_cr"]) if return_loads else 0.0
        round_trip_est_net_cr = round(est_net_cr + max(0.0, best_ret_cr - est_fuel_cost_cr), 2) if return_loads else est_net_cr

        # Planning estimates cover the loaded leg and current queues, excluding repositioning.
        transit_s = float(live_pricing["tof_est_s"])
        berth_wait_s = float(live_pricing["source_wait_s"]) + float(live_pricing["dest_wait_s"])
        estimated_job_s = transit_s + berth_wait_s
        conservative_buffer_s = max(1800.0, 0.25 * estimated_job_s)
        window_reason = (
            "The issuer needs the cargo landed at the destination berth by this time. "
            "The window includes loading, transfer and docking."
        )
        if str(ctr.contract_type).upper() == "SHORTAGE_RUN":
            window_reason = (
                "The destination posted an urgent replenishment window. "
                "Land the shipment by the deadline to earn the contract pay."
            )

        # 6. Ship & cargo limits
        if node is not None:
            hold_cap_kg = round(float(node.engineering.cargo_cap_kg), 1)
            free_hold_kg = round(float(self.ship_free_cargo_kg(str(ship_id))), 1)
            already_aboard_for_this = loaded_kg if (ctr.assigned_ship_id == str(ship_id)) else 0.0
            needed_additional_kg = max(0.0, req_kg - already_aboard_for_this)
            fits_hold = free_hold_kg + 1e-6 >= needed_additional_kg
        else:
            hold_cap_kg = 2_000.0
            free_hold_kg = 2_000.0
            needed_additional_kg = req_kg
            fits_hold = free_hold_kg + 1e-6 >= req_kg

        limit_warnings: list[str] = []
        if not fits_hold:
            short_kg = round(max(0.0, needed_additional_kg - free_hold_kg), 1)
            limit_warnings.append(f"Hold short by {short_kg} kg (need {needed_additional_kg:.0f} kg free, {free_hold_kg:.0f} kg available)")
        if node is not None and cur_fuel_kg + 1e-6 < est_fuel_kg:
            limit_warnings.append(f"Est. burn uses ~{est_fuel_kg:.1f} kg propellant ({cur_fuel_kg:.1f} kg aboard — refuel before departure)")
        if not src_open:
            limit_warnings.append(f"Pickup berths at {src_name} occupied (~{int(round(src_q['est_wait_s'] / 60.0))}m est. queue)")
        if not dst_open:
            limit_warnings.append(f"Delivery berths at {dst_name} occupied (~{int(round(dst_q['est_wait_s'] / 60.0))}m est. queue)")

        partial_lbl = (
            "Full lot required (all-or-nothing)"
            if ctr.partial_policy == "ALL_OR_NOTHING"
            else "Partial delivery allowed (paid pro-rata)"
        )
        qty_units = ctr.quantity_minor / float(MINOR_PER_UNIT)
        vol_m3 = round(qty_units * float(spec.volume_m3_per_unit), 3)

        return {
            "contract_type": str(ctr.contract_type or "FREIGHT"),
            "demand_tier": str(ctr.demand_tier or spec.demand_tier),
            "standing_series_id": ctr.standing_series_id,
            "standing_run_index": int(ctr.standing_run_index),
            "standing_total_runs": int(ctr.standing_total_runs),
            "cargo": {
                "commodity_id": ctr.commodity_id,
                "commodity_name": spec.name,
                "grade": str(spec.grade),
                "demand_tier": str(spec.demand_tier),
                "handling_profile": str(spec.handling_profile),
                "is_propellant": bool(spec.is_propellant),
                "description": str(spec.description),
                "quantity_kg": req_kg,
                "volume_m3": vol_m3,
                "unit": spec.unit,
                "loaded_kg": loaded_kg,
                "delivered_kg": delivered_kg,
                "progress_pct": round(100.0 * ctr.delivered_minor / max(1, ctr.quantity_minor), 1),
            },
            "job_reason": job_reason,
            "route": {
                "source_station_id": ctr.source_station_id,
                "source_station_name": src_name,
                "source_berth_id": src_bid,
                "source_berth_name": src_bname,
                "source_berth_queue": src_q,
                "dest_station_id": ctr.dest_station_id,
                "dest_station_name": dst_name,
                "dest_berth_id": dst_bid,
                "dest_berth_name": dst_bname,
                "dest_berth_queue": dst_q,
                "same_parent_body": same_body,
            },
            "delivery_window": {
                "deadline_ns": str(ctr.deadline_ns),
                "remaining_s": round(rem_s, 1),
                "deadline_sim_days": round(int(ctr.deadline_ns) / (86_400.0 * float(NS_PER_SECOND)), 2),
                "window_status": win_status,
                "route_pace": "Local job" if same_body else "Async voyage",
                "reason": window_reason,
                "estimated_job_s": round(estimated_job_s, 1),
                "conservative_buffer_s": round(conservative_buffer_s, 1),
            },
            "financials": {
                "gross_reward_cr": gross_cr,
                "gross_is_actual": True,
                "estimated_fuel_kg": est_fuel_kg,
                "empty_fuel_kg": empty_fuel_kg,
                "cargo_mass_fuel_delta_kg": cargo_fuel_delta_kg,
                "estimated_fuel_cost_cr": est_fuel_cost_cr,
                "estimated_handling_fee_cr": est_handling_cr,
                "estimated_total_cost_cr": est_total_cost_cr,
                "estimated_net_pay_cr": est_net_cr,
                "round_trip_est_net_cr": round_trip_est_net_cr,
                "costs_are_estimates": True,
                "drive_profile_used": prof_id,
                "trade_mode": "FREIGHT_CONTRACT",
                "capital_at_risk_cr": 0.0,
                "pricing_breakdown": live_pricing,
                "pay_explanation": str(live_pricing.get("pay_explanation", "")),
                "price_drivers": list(live_pricing.get("price_drivers", [])),
            },
            "return_loads": return_loads,
            "limits": {
                "required_hold_kg": req_kg,
                "ship_id": str(ship_id or ""),
                "ship_hold_cap_kg": hold_cap_kg,
                "ship_free_hold_kg": free_hold_kg,
                "fits_ship_hold": bool(fits_hold),
                "partial_policy": ctr.partial_policy,
                "allow_partial": bool(ctr.allow_partial or ctr.partial_policy == "PRO_RATA"),
                "partial_policy_label": partial_lbl,
                "handling_profile": str(spec.handling_profile),
                "berth_requirement": "Hard collar latch required at pickup & delivery berths",
                "limit_warnings": limit_warnings,
            },
        }

    # --- Standing Contract Series (LS-02 · ADR-105) ---
    def list_standing_contracts(
        self,
        *,
        visible_ship_ids: set[str] | None = None,
        station_id: str | None = None,
        ship_id: str | None = None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for s in sorted(self.standing_series.values(), key=lambda x: x.series_id):
            src_st = self.catalogue.stations.get(s.source_station_id)
            dst_st = self.catalogue.stations.get(s.dest_station_id)
            if (src_st and not src_st.public_visible) or (dst_st and not dst_st.public_visible):
                continue
            if station_id and s.source_station_id != station_id and s.dest_station_id != station_id:
                continue
            if s.enrolled_ship_id and visible_ship_ids is not None and s.enrolled_ship_id not in visible_ship_ids:
                continue
            d = s.to_dict()
            d["source_station_name"] = src_st.name if src_st else self._humanize_berth_label(s.source_station_id)
            d["dest_station_name"] = dst_st.name if dst_st else self._humanize_berth_label(s.dest_station_id)
            d["source_stock_ready"] = self.available_stock_minor(s.source_station_id, s.commodity_id) >= s.quantity_minor
            d["dest_capacity_ready"] = self.available_capacity_minor(s.dest_station_id, s.commodity_id) >= s.quantity_minor
            d["ship_enrolled"] = bool(ship_id and s.enrolled_ship_id == str(ship_id))
            out.append(d)
        return out

    def _issue_standing_run(
        self,
        series: StandingContractSeries,
        *,
        run_index: int,
        epoch_ns: int,
    ) -> tuple[FreightContract | None, str | None]:
        """Issue run `run_index`/`total_runs` strictly backed by live station stock and receiving capacity."""
        if self.available_stock_minor(series.source_station_id, series.commodity_id) < series.quantity_minor:
            return None, "insufficient_station_stock"
        if self.available_capacity_minor(series.dest_station_id, series.commodity_id) < series.quantity_minor:
            return None, "insufficient_dest_capacity"
        reward_m = series.next_run_reward_minor()
        issuer_wid = f"wallet_station_{series.dest_station_id}"
        self.ensure_wallet(issuer_wid)
        if int(self.wallets[issuer_wid]["balance_minor"]) < reward_m:
            return None, "station_insufficient_funds"

        spec = self.commodity_specs.get(series.commodity_id) or COMMODITY_SPECS[series.commodity_id]
        deadline_ns = int(epoch_ns + round(series.run_deadline_days * 86_400.0 * NS_PER_SECOND))
        cid = f"ctr_std_{series.series_id}_r{int(run_index)}"
        if cid in self.contracts:
            cid = f"{cid}_{self._next_seq()}"
        pricing = self.compute_contract_pricing(
            series.source_station_id,
            series.dest_station_id,
            series.commodity_id,
            series.quantity_minor,
            ship_id=series.enrolled_ship_id,
            now_ns=epoch_ns,
            deadline_ns=deadline_ns,
            contract_type="STANDING",
        )
        ctr = FreightContract(
            contract_id=cid,
            title=f"{series.title} — Run {int(run_index)}/{int(series.total_runs)}",
            source_station_id=series.source_station_id,
            dest_station_id=series.dest_station_id,
            commodity_id=series.commodity_id,
            quantity_minor=int(series.quantity_minor),
            reward_minor=int(reward_m),
            deadline_ns=deadline_ns,
            partial_policy=series.partial_policy,
            issuer_wallet_id=issuer_wid,
            mission_kind="CARGO",
            source="STANDING",
            contract_type="STANDING",
            demand_tier=spec.demand_tier,
            standing_series_id=series.series_id,
            standing_run_index=int(run_index),
            standing_total_runs=int(series.total_runs),
            allow_partial=(series.partial_policy == "PRO_RATA"),
            pricing_breakdown=pricing,
            price_drivers=list(pricing.get("price_drivers", [])),
        )
        self.contracts[cid] = ctr
        series.active_contract_id = cid
        self._dirty_sql = True
        return ctr, None

    def enroll_standing_contract(
        self,
        *,
        series_id: str,
        ship_id: str,
        principal_id: str,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        """Enroll `ship_id` into a Standing Contract Series and accept its current stock-backed run (LS-02)."""
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed"}
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id, {"op": "enroll_standing", "series_id": series_id, "ship_id": ship_id},
        )
        if replay is not None:
            return replay

        series = self.standing_series.get(str(series_id))
        if series is None:
            return {"ok": False, "reason": "unknown_standing_series"}
        if series.status == "COMPLETED":
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "standing_series_completed"})
        if series.enrolled_ship_id and series.enrolled_ship_id != str(ship_id):
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "standing_series_already_enrolled"})

        now_ns = int(node.epoch_ns)
        # If the next run was already issued as OFFERED for this ship, accept it; otherwise issue run k+1
        target_ctr = self.contracts.get(series.active_contract_id or "")
        if target_ctr is not None and target_ctr.status in ("ACCEPTED", "IN_PROGRESS") and target_ctr.assigned_ship_id == str(ship_id):
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": True,
                "series": series.to_dict(),
                "contract": target_ctr.to_dict(),
                "already_active": True,
            })

        if target_ctr is None or target_ctr.status != "OFFERED":
            next_idx = series.completed_runs + 1
            if next_idx > series.total_runs:
                series.status = "COMPLETED"
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "standing_series_completed"})
            series.enrolled_ship_id = str(ship_id)
            series.enrolled_account_id = str(principal_id)
            target_ctr, err_i = self._issue_standing_run(series, run_index=next_idx, epoch_ns=now_ns)
            if target_ctr is None:
                if series.completed_runs == 0:
                    series.enrolled_ship_id = None
                    series.enrolled_account_id = None
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": err_i or "standing_run_unavailable"})

        acc = self.accept_contract(
            contract_id=target_ctr.contract_id,
            ship_id=str(ship_id),
            principal_id=str(principal_id),
            partial_policy=series.partial_policy,
        )
        if not acc.get("ok"):
            if series.completed_runs == 0 and series.status == "AVAILABLE":
                series.enrolled_ship_id = None
                series.enrolled_account_id = None
                self.contracts.pop(target_ctr.contract_id, None)
                series.active_contract_id = None
            return self._store_command_result(principal_id, cid_k, dig, acc)

        series.enrolled_ship_id = str(ship_id)
        series.enrolled_account_id = str(principal_id)
        series.status = "ENROLLED"
        series.active_contract_id = target_ctr.contract_id
        self._dirty_sql = True
        if self.on_trade_mutated:
            self.on_trade_mutated(ship_id, True)
        return self._store_command_result(principal_id, cid_k, dig, {
            "ok": True,
            "series": series.to_dict(),
            "contract": target_ctr.to_dict(),
        })

    def _advance_standing_series(self, ctr: FreightContract, epoch_ns: int) -> None:
        if not ctr.standing_series_id:
            return
        series = self.standing_series.get(ctr.standing_series_id)
        if series is None or series.status != "ENROLLED":
            return
        series.completed_runs = max(series.completed_runs, int(ctr.standing_run_index))
        if series.completed_runs >= series.total_runs:
            series.status = "COMPLETED"
            series.active_contract_id = None
        else:
            # Offer next stock-backed run k+1/N cleanly without forcing hold lock (player may haul a return load first)
            nxt_ctr, _ = self._issue_standing_run(series, run_index=series.completed_runs + 1, epoch_ns=epoch_ns)
            if nxt_ctr is None:
                series.active_contract_id = None
        self._dirty_sql = True

    def list_contracts(
        self,
        *,
        visible_ship_ids: set[str] | None = None,
        station_id: str | None = None,
        ship_id: str | None = None,
    ) -> list[dict[str, Any]]:
        ref_ship = str(ship_id).strip() if ship_id else ""
        if not ref_ship and visible_ship_ids:
            ref_ship = sorted(visible_ship_ids)[0]
        out: list[dict[str, Any]] = []
        for ctr in sorted(self.contracts.values(), key=lambda c: c.contract_id):
            src_st = self.catalogue.stations.get(ctr.source_station_id)
            dst_st = self.catalogue.stations.get(ctr.dest_station_id)
            if src_st and not src_st.public_visible:
                continue
            if dst_st and not dst_st.public_visible:
                continue
            if station_id and ctr.source_station_id != station_id and ctr.dest_station_id != station_id:
                continue
            if ctr.assigned_ship_id and visible_ship_ids is not None and ctr.assigned_ship_id not in visible_ship_ids:
                continue
            d = ctr.to_dict()
            d["card"] = self.build_contract_card(ctr, ship_id=(ctr.assigned_ship_id or ref_ship or None))
            out.append(d)
        return out

    def accept_contract(
        self,
        *,
        contract_id: str,
        ship_id: str,
        principal_id: str,
        partial_policy: str = "ALL_OR_NOTHING",
        command_id: str | None = None,
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed"}

        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id, {"op": "accept_contract", "contract_id": contract_id, "ship_id": ship_id, "partial_policy": partial_policy},
        )
        if replay is not None:
            return replay

        ctr = self.contracts.get(str(contract_id))
        if ctr is None:
            return {"ok": False, "reason": "unknown_contract"}
        src_st = self.catalogue.stations.get(ctr.source_station_id)
        dst_st = self.catalogue.stations.get(ctr.dest_station_id)
        if (src_st is not None and not src_st.public_visible) or (dst_st is not None and not dst_st.public_visible):
            return {"ok": False, "reason": "unknown_contract"}
        now_ns = int(node.epoch_ns)
        self._expire_records(now_ns)

        if ctr.standing_series_id:
            s_obj = self.standing_series.get(ctr.standing_series_id)
            if s_obj is not None and s_obj.enrolled_ship_id and s_obj.enrolled_ship_id != str(ship_id):
                return self._store_command_result(principal_id, cid_k, dig, {
                    "ok": False, "reason": "standing_series_owned_by_other_ship",
                })
        if ctr.status != "OFFERED":
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": f"contract_unavailable:{ctr.status}", "assigned_ship_id": ctr.assigned_ship_id,
            })
        if ctr.deadline_ns <= now_ns:
            ctr.status = "EXPIRED"
            self._dirty_sql = True
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "contract_expired"})

        spec = COMMODITY_SPECS[ctr.commodity_id]
        req_kg = float(ctr.quantity_minor) * spec.kg_per_minor_unit
        if self.ship_free_cargo_kg(ship_id) + 1e-6 < req_kg:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": "insufficient_ship_hold", "required_kg": req_kg, "free_kg": self.ship_free_cargo_kg(ship_id),
            })

        avail_src = self.available_stock_minor(ctr.source_station_id, ctr.commodity_id)
        if avail_src < ctr.quantity_minor:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": "insufficient_station_stock", "available_minor": avail_src, "required_minor": ctr.quantity_minor,
            })
        avail_cap_dst = self.available_capacity_minor(ctr.dest_station_id, ctr.commodity_id)
        if avail_cap_dst < ctr.quantity_minor:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": "insufficient_dest_capacity", "available_cap_minor": avail_cap_dst,
            })

        issuer_wid = ctr.issuer_wallet_id or f"wallet_station_{ctr.dest_station_id}"
        self.ensure_wallet(issuer_wid)
        escrow_ref = f"escrow_lock:{self.universe_id}:{ctr.contract_id}:v{ctr.revision}"
        ok_esc, esc_err = self._transfer_money(
            debit_wallet_id=issuer_wid,
            credit_wallet_id="wallet_escrow",
            amount_minor=ctr.reward_minor,
            settlement_ref=escrow_ref,
            reason=f"escrow_lock:{ctr.contract_id}",
            epoch_ns=now_ns,
        )
        if not ok_esc:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": esc_err or "escrow_failed"})

        src_res = ReservationRecord(
            reservation_id=f"res_out_{uuid.uuid4().hex[:10]}",
            entity_id=ctr.source_station_id,
            commodity_id=ctr.commodity_id,
            direction="OUT",
            quantity_minor=ctr.quantity_minor,
            expires_ns=ctr.deadline_ns,
            status="ACTIVE",
            contract_id=ctr.contract_id,
        )
        dst_res = ReservationRecord(
            reservation_id=f"res_in_{uuid.uuid4().hex[:10]}",
            entity_id=ctr.dest_station_id,
            commodity_id=ctr.commodity_id,
            direction="IN",
            quantity_minor=ctr.quantity_minor,
            expires_ns=ctr.deadline_ns,
            status="ACTIVE",
            contract_id=ctr.contract_id,
        )
        lot = CargoLot(
            lot_id=f"lot_{ctr.contract_id}_{uuid.uuid4().hex[:6]}",
            commodity_id=ctr.commodity_id,
            quantity_minor=0,
            custodian_entity_id=ship_id,
            owner_account_id=str(principal_id),
            contract_id=ctr.contract_id,
            status="HOLD",
            created_ns=now_ns,
            updated_ns=now_ns,
        )
        self.reservations[src_res.reservation_id] = src_res
        self.reservations[dst_res.reservation_id] = dst_res
        self.cargo_lots[lot.lot_id] = lot
        self._track_reservation(src_res)
        self._track_reservation(dst_res)
        self._track_lot(lot)
        self.escrows[ctr.contract_id] = EscrowHold(
            contract_id=ctr.contract_id,
            holder_wallet_id="wallet_escrow",
            issuer_wallet_id=issuer_wid,
            amount_minor=ctr.reward_minor,
        )
        ctr.status = "ACCEPTED"
        self._track_contract(ctr)
        ctr.assigned_ship_id = str(ship_id)
        ctr.assigned_account_id = str(principal_id)
        ctr.source_res_id = src_res.reservation_id
        ctr.dest_res_id = dst_res.reservation_id
        ctr.lot_id = lot.lot_id
        eff_policy = str(partial_policy).upper() if str(partial_policy).upper() in ("ALL_OR_NOTHING", "PRO_RATA") else "ALL_OR_NOTHING"
        if ctr.allow_partial and eff_policy == "ALL_OR_NOTHING":
            eff_policy = ctr.partial_policy
        ctr.partial_policy = eff_policy
        if eff_policy == "PRO_RATA":
            ctr.allow_partial = True
        ctr.revision += 1
        self._dirty_sql = True
        if self.on_trade_mutated:
            self.on_trade_mutated(ship_id, True)
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "contract": ctr.to_dict()})

    def cancel_contract(self, *, contract_id: str, ship_id: str | None, principal_id: str, command_id: str | None = None) -> dict[str, Any]:
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id, {"op": "cancel_contract", "contract_id": contract_id, "ship_id": ship_id},
        )
        if replay is not None:
            return replay
        ctr = self.contracts.get(str(contract_id))
        if ctr is None:
            return {"ok": False, "reason": "unknown_contract"}
        src_st = self.catalogue.stations.get(ctr.source_station_id)
        dst_st = self.catalogue.stations.get(ctr.dest_station_id)
        if (src_st is not None and not src_st.public_visible) or (dst_st is not None and not dst_st.public_visible):
            return {"ok": False, "reason": "unknown_contract"}
        if ship_id is not None and ctr.assigned_ship_id and ctr.assigned_ship_id != str(ship_id):
            return {"ok": False, "reason": "contract_owned_by_other_ship"}
        if ctr.status not in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"cannot_cancel:{ctr.status}"})

        now_ns = int(self.scheduler.nodes[ctr.assigned_ship_id].epoch_ns) if ctr.assigned_ship_id in self.scheduler.nodes else 0
        # Cancel active transfer jobs on this contract & release unused reservations/escrow ONCE
        for job in self.transfer_jobs.values():
            if job.contract_id == ctr.contract_id and job.status == "ACTIVE":
                job.status = "CANCELLED"
        self._release_contract_resources(ctr, new_status="CANCELLED", epoch_ns=now_ns)
        if self.on_trade_mutated:
            self.on_trade_mutated(ctr.assigned_ship_id, True)
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "contract": ctr.to_dict()})

    def _release_contract_resources(self, ctr: FreightContract, *, new_status: str, epoch_ns: int) -> None:
        for rid in (ctr.source_res_id, ctr.dest_res_id):
            if rid and rid in self.reservations and self.reservations[rid].status == "ACTIVE":
                self.reservations[rid].status = "EXPIRED" if new_status == "EXPIRED" else "RELEASED"
        esc = self.escrows.get(ctr.contract_id)
        if esc is not None and esc.status == "LOCKED":
            rem_esc = max(0, esc.amount_minor - esc.released_minor - esc.refunded_minor)
            if rem_esc > 0:
                ref = f"escrow_refund:{self.universe_id}:{ctr.contract_id}:{new_status}"
                ok, _ = self._transfer_money(
                    debit_wallet_id=esc.holder_wallet_id,
                    credit_wallet_id=esc.issuer_wallet_id,
                    amount_minor=rem_esc,
                    settlement_ref=ref,
                    reason=f"escrow_refund:{ctr.contract_id}:{new_status}",
                    epoch_ns=epoch_ns,
                )
                if ok:
                    esc.refunded_minor += rem_esc
            esc.status = "REFUNDED"
        ctr.status = new_status
        ctr.revision += 1
        self._dirty_sql = True

    def return_contract_cargo_to_station(
        self,
        contract_id: str,
        ship_id: str,
        *,
        station_id: str,
        epoch_ns: int = 0,
    ) -> dict[str, Any]:
        """Safely offload loaded contract cargo back into station storage on departure abort (exact conservation)."""
        ctr = self.contracts.get(str(contract_id))
        if ctr is None or ctr.lot_id is None or ctr.lot_id not in self.cargo_lots:
            return {"ok": False, "reason": "unknown_contract_lot"}
        lot = self.cargo_lots[ctr.lot_id]
        qty_m = int(lot.quantity_minor)
        if qty_m <= 0:
            return {"ok": True, "returned_minor": 0}
        slot = self.inventory.get((str(station_id), lot.commodity_id))
        if slot is None:
            return {"ok": False, "reason": "unknown_station_inventory"}
        slot.quantity_minor += qty_m
        slot.capacity_minor = max(slot.capacity_minor, slot.quantity_minor)
        lot.quantity_minor = 0
        lot.status = "RELEASED"
        lot.updated_ns = int(epoch_ns)
        ctr.loaded_minor = 0
        ctr.revision += 1
        self.recompute_ship_cargo_mass(str(ship_id))
        self._record_commodity_move(
            movement_id=f"ret_{ctr.contract_id}_{self._next_seq()}",
            commodity_id=lot.commodity_id,
            source_entity_id=str(ship_id),
            dest_entity_id=str(station_id),
            quantity_minor=qty_m,
            reason=f"abort_return:{ctr.contract_id}",
            epoch_ns=int(epoch_ns),
        )
        self._dirty_sql = True
        return {"ok": True, "returned_minor": qty_m}

    def set_station_stock_minor(self, station_id: str, commodity_id: str, quantity_minor: int) -> None:
        """Adjust baseline fixture inventory cleanly during test/scenario setup while keeping conservation intact."""
        if commodity_id not in COMMODITY_SPECS:
            return
        spec = COMMODITY_SPECS[commodity_id]
        qty_m = max(0, int(quantity_minor))
        slot = self.inventory.get((str(station_id), str(commodity_id)))
        if slot is None:
            self.inventory[(str(station_id), str(commodity_id))] = InventorySlot(
                str(station_id), str(commodity_id), qty_m, max(spec.default_station_cap_minor, qty_m * 2)
            )
            self.baseline_inventory_minor[commodity_id] = self.baseline_inventory_minor.get(commodity_id, 0) + qty_m
        else:
            delta = qty_m - slot.quantity_minor
            slot.quantity_minor = qty_m
            slot.capacity_minor = max(slot.capacity_minor, qty_m)
            self.baseline_inventory_minor[commodity_id] = self.baseline_inventory_minor.get(commodity_id, 0) + delta
        self._dirty_sql = True

    def _settle_contract_payout(self, ctr: FreightContract, *, payout_minor: int, settlement_kind: str, epoch_ns: int) -> None:
        esc = self.escrows.get(ctr.contract_id)
        if esc is None or esc.status != "LOCKED":
            return
        recipient_wid = self.account_wallet_id(ctr.assigned_account_id or "acc_captain")
        amt = min(max(0, int(payout_minor)), max(0, esc.amount_minor - esc.released_minor - esc.refunded_minor))
        sref = f"contract_payout:{self.universe_id}:{ctr.contract_id}:{settlement_kind}"
        paid_now = 0
        if amt > 0:
            ok, err = self._transfer_money(
                debit_wallet_id=esc.holder_wallet_id,
                credit_wallet_id=recipient_wid,
                amount_minor=amt,
                settlement_ref=sref,
                reason=f"contract_payout:{ctr.contract_id}",
                epoch_ns=epoch_ns,
            )
            if ok and err is None:
                esc.released_minor += amt
                paid_now = amt
        # Record immutable custody receipt ONCE per contract settlement ref (LS-02 · ADR-105)
        custody_ref = f"custody:{self.universe_id}:{ctr.contract_id}:{settlement_kind}"
        if custody_ref not in self.custody_receipts:
            self.custody_receipts[custody_ref] = {
                "receipt_id": f"rcpt_{ctr.contract_id}_{settlement_kind.lower()}",
                "settlement_ref": custody_ref,
                "payout_ref": sref,
                "contract_id": ctr.contract_id,
                "contract_type": str(ctr.contract_type or "FREIGHT"),
                "standing_series_id": ctr.standing_series_id,
                "standing_run_index": int(ctr.standing_run_index),
                "ship_id": ctr.assigned_ship_id,
                "account_id": ctr.assigned_account_id,
                "lot_id": ctr.lot_id,
                "commodity_id": ctr.commodity_id,
                "source_station_id": ctr.source_station_id,
                "dest_station_id": ctr.dest_station_id,
                "ordered_minor": int(ctr.quantity_minor),
                "delivered_minor": int(ctr.delivered_minor),
                "payout_minor": int(amt),
                "settlement_kind": str(settlement_kind),
                "epoch_ns": int(epoch_ns),
            }
        if settlement_kind == "COMPLETED":
            self._receive_dispatch_project(ctr, self.custody_receipts[custody_ref]["receipt_id"], epoch_ns)
        # Refund any remainder on PRO_RATA short delivery
        leftover = max(0, esc.amount_minor - esc.released_minor - esc.refunded_minor)
        if leftover > 0:
            rref = f"escrow_refund:{self.universe_id}:{ctr.contract_id}:REM"
            ok_r, err_r = self._transfer_money(
                debit_wallet_id=esc.holder_wallet_id,
                credit_wallet_id=esc.issuer_wallet_id,
                amount_minor=leftover,
                settlement_ref=rref,
                reason=f"escrow_leftover_refund:{ctr.contract_id}",
                epoch_ns=epoch_ns,
            )
            if ok_r and err_r is None:
                esc.refunded_minor += leftover
        esc.status = "SETTLED"
        if ctr.assigned_account_id and amt > 0:
            fac_c = station_faction_id(ctr.dest_station_id, self.catalogue)
            pts_c = 5 if str(ctr.contract_type or "").upper() in ("SHORTAGE_RUN", "STANDING") else 3
            self.award_standing(ctr.assigned_account_id, fac_c, pts_c)
        self._dirty_sql = True
        if paid_now and self.on_contract_paid is not None:
            self.on_contract_paid(ctr, paid_now, epoch_ns)

    # --- Market & Contract Physical Loading / Unloading ---
    def execute_trade(
        self,
        *,
        ship_id: str,
        principal_id: str,
        action: str,
        commodity_id: str | None = None,
        amount_kg: float | None = None,
        amount_units: float | None = None,
        contract_id: str | None = None,
        station_id: str | None = None,
        berth_id: str | None = None,
        immediate: bool = False,
        settle_partial: bool = False,
        command_id: str | None = None,
        payer_wallet_id: str | None = None,
    ) -> dict[str, Any]:
        act = str(action or "").lower()
        if act == "reserve_berth":
            return self.reserve_berth(
                ship_id=ship_id,
                station_id=str(station_id or ""),
                berth_id=berth_id,
                principal_id=principal_id,
                command_id=command_id,
            )
        if act == "cancel_transfer":
            return self.cancel_active_transfers(ship_id=ship_id, principal_id=principal_id, command_id=command_id)

        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed"}
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return {"ok": False, "reason": "must_be_docked"}

        st_id = node.docked_station_id
        b_id = node.docked_berth_id or "berth_alpha"
        now_ns = int(node.epoch_ns)
        self._expire_records(now_ns)

        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id,
            {
                "op": f"trade_{act}", "ship_id": ship_id, "station_id": st_id,
                "commodity_id": commodity_id, "contract_id": contract_id,
                "amount_kg": amount_kg, "amount_units": amount_units, "immediate": bool(immediate),
            },
        )
        if replay is not None:
            return replay

        if act == "return_closed_freight":
            ctr = self.contracts.get(str(contract_id or ""))
            if ctr is None or ctr.assigned_ship_id != ship_id:
                return {"ok": False, "reason": "contract_not_assigned_to_ship"}
            if ctr.status not in {"CANCELLED", "EXPIRED", "FAILED"} or st_id != ctr.source_station_id:
                return {"ok": False, "reason": "closed_freight_requires_pickup_berth"}
            lot = self.cargo_lots.get(ctr.lot_id or "")
            if lot is None or lot.custodian_entity_id != ship_id or lot.quantity_minor <= 0:
                return {"ok": False, "reason": "no_closed_freight_aboard"}
            if self.available_capacity_minor(st_id, lot.commodity_id) < lot.quantity_minor:
                return {"ok": False, "reason": "station_storage_full"}
            result = self.return_contract_cargo_to_station(ctr.contract_id, ship_id, station_id=st_id, epoch_ns=now_ns)
            result = self._store_command_result(principal_id, cid_k, dig, result)
            if result.get("ok") and self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return result

        raw_amt = amount_units if amount_units is not None else amount_kg
        if act in ("load_contract", "unload_contract", "deliver_contract"):
            ctr = self.contracts.get(str(contract_id or ""))
            if ctr is None:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "unknown_contract"})
            if ctr.assigned_ship_id != str(ship_id):
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "contract_not_assigned_to_ship"})
            if ctr.status not in ("ACCEPTED", "IN_PROGRESS"):
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"contract_status_blocks_trade:{ctr.status}"})
            if now_ns > ctr.deadline_ns:
                self._release_contract_resources(ctr, new_status="EXPIRED", epoch_ns=now_ns)
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "contract_expired"})

            comm = ctr.commodity_id
            if act == "load_contract":
                if st_id != ctr.source_station_id:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"must_dock_at_source:{ctr.source_station_id}"})
                queued_load = sum(
                    max(0, j.target_minor - j.moved_minor)
                    for j in self.transfer_jobs.values()
                    if j.status == "ACTIVE" and j.direction == "LOAD" and j.contract_id == ctr.contract_id
                )
                rem_load = max(0, ctr.quantity_minor - ctr.loaded_minor - queued_load)
                if raw_amt is not None:
                    req_m = int(round(float(raw_amt) * MINOR_PER_UNIT))
                    if req_m <= 0:
                        return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
                    rem_load = min(rem_load, req_m)
                if rem_load <= 0:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "contract_already_loaded"})
                spec = COMMODITY_SPECS[comm]
                if self.ship_free_cargo_kg(ship_id) + 1e-6 < rem_load * spec.kg_per_minor_unit:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_ship_hold"})
                slot = self.inventory.get((st_id, comm))
                if slot is None or slot.quantity_minor < rem_load:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_station_stock"})
                job = TransferJob(
                    transfer_id=f"xfer_{uuid.uuid4().hex[:10]}",
                    ship_id=str(ship_id),
                    station_id=st_id,
                    berth_id=b_id,
                    direction="LOAD",
                    commodity_id=comm,
                    service_kind=None,
                    target_minor=rem_load,
                    unit_price_minor=0,
                    rate_minor_s=self._station_rate_minor_s(st_id, "cargo_kg_s", 25.0),
                    contract_id=ctr.contract_id,
                    lot_id=ctr.lot_id,
                    reservation_id=ctr.source_res_id,
                    command_id=command_id,
                    principal_id=str(principal_id),
                    last_epoch_ns=now_ns,
                )
                self.transfer_jobs[job.transfer_id] = job
                self._track_job(job)
                ctr.status = "IN_PROGRESS"
                if immediate:
                    self._apply_job_delta(job, job.target_minor, now_ns)
                    self._complete_job(job, now_ns)
                self._dirty_sql = True
                if self.on_trade_mutated:
                    self.on_trade_mutated(ship_id, True)
                return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "transfer": job.to_dict(), "contract": ctr.to_dict()})

            else:  # unload_contract / deliver_contract
                if st_id != ctr.dest_station_id:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"must_dock_at_dest:{ctr.dest_station_id}"})
                lot = self.cargo_lots.get(ctr.lot_id or "")
                if lot is None or lot.custodian_entity_id != str(ship_id) or lot.quantity_minor <= 0:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "no_contract_cargo_aboard"})
                queued_del = sum(
                    max(0, j.target_minor - j.moved_minor)
                    for j in self.transfer_jobs.values()
                    if j.status == "ACTIVE" and j.direction == "UNLOAD" and j.contract_id == ctr.contract_id
                )
                rem_del = min(max(0, lot.quantity_minor - queued_del), max(0, ctr.quantity_minor - ctr.delivered_minor - queued_del))
                if raw_amt is not None:
                    req_m = int(round(float(raw_amt) * MINOR_PER_UNIT))
                    if req_m <= 0:
                        return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
                    rem_del = min(rem_del, req_m)
                if rem_del <= 0:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "nothing_to_deliver"})
                if settle_partial and ctr.partial_policy != "PRO_RATA" and not ctr.allow_partial:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "partial_settlement_not_allowed"})
                job = TransferJob(
                    transfer_id=f"xfer_{uuid.uuid4().hex[:10]}",
                    ship_id=str(ship_id),
                    station_id=st_id,
                    berth_id=b_id,
                    direction="UNLOAD",
                    commodity_id=comm,
                    service_kind=None,
                    target_minor=rem_del,
                    unit_price_minor=0,
                    rate_minor_s=self._station_rate_minor_s(st_id, "cargo_kg_s", 25.0),
                    contract_id=ctr.contract_id,
                    lot_id=lot.lot_id,
                    reservation_id=ctr.dest_res_id,
                    command_id=command_id,
                    principal_id=str(principal_id),
                    last_epoch_ns=now_ns,
                    settle_partial=bool(settle_partial),
                )
                self.transfer_jobs[job.transfer_id] = job
                self._track_job(job)
                if immediate:
                    self._apply_job_delta(job, job.target_minor, now_ns)
                    self._complete_job(job, now_ns)
                self._dirty_sql = True
                if self.on_trade_mutated:
                    self.on_trade_mutated(ship_id, True)
                return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "transfer": job.to_dict(), "contract": ctr.to_dict()})

        # Spot Market Buy / Sell
        comm = str(commodity_id or "")
        if comm not in COMMODITY_SPECS:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"unknown_commodity:{comm}"})
        if isinstance(raw_amt, bool) or raw_amt is None:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
        try:
            amt_f = float(raw_amt)
        except (TypeError, ValueError):
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
        if not math.isfinite(amt_f) or amt_f <= 0.0:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
        qty_m = int(round(amt_f * MINOR_PER_UNIT))
        if qty_m <= 0:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
        spec = COMMODITY_SPECS[comm]

        if act == "buy":
            avail = self.available_stock_minor(st_id, comm)
            if avail < qty_m:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_station_stock", "available_minor": avail})
            req_kg = qty_m * spec.kg_per_minor_unit
            if self.ship_free_cargo_kg(ship_id) + 1e-6 < req_kg:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_ship_hold", "free_kg": self.ship_free_cargo_kg(ship_id)})
            price = self.unit_price_minor(st_id, comm)
            total_cost = (qty_m * price) // MINOR_PER_UNIT
            buyer_wid = str(payer_wallet_id) if payer_wallet_id else self.account_wallet_id(principal_id)
            self.ensure_wallet(buyer_wid, initial_minor=0)
            if int(self.wallets[buyer_wid]["balance_minor"]) < total_cost:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_funds", "required_minor": total_cost})

            res = ReservationRecord(
                reservation_id=f"res_buy_{uuid.uuid4().hex[:10]}",
                entity_id=st_id,
                commodity_id=comm,
                direction="OUT",
                quantity_minor=qty_m,
                expires_ns=now_ns + 7_200 * NS_PER_SECOND,
                status="ACTIVE",
            )
            lot = CargoLot(
                lot_id=f"lot_spot_{uuid.uuid4().hex[:8]}",
                commodity_id=comm,
                quantity_minor=0,
                custodian_entity_id=str(ship_id),
                owner_account_id=str(principal_id),
                status="HOLD",
                created_ns=now_ns,
                updated_ns=now_ns,
            )
            self.reservations[res.reservation_id] = res
            self.cargo_lots[lot.lot_id] = lot
            self._track_reservation(res)
            self._track_lot(lot)
            job = TransferJob(
                transfer_id=f"xfer_{uuid.uuid4().hex[:10]}",
                ship_id=str(ship_id),
                station_id=st_id,
                berth_id=b_id,
                direction="LOAD",
                commodity_id=comm,
                service_kind=None,
                target_minor=qty_m,
                unit_price_minor=price,
                rate_minor_s=self._station_rate_minor_s(st_id, "cargo_kg_s", 25.0),
                lot_id=lot.lot_id,
                reservation_id=res.reservation_id,
                command_id=command_id,
                principal_id=str(principal_id),
                last_epoch_ns=now_ns,
                wallet_id=buyer_wid if payer_wallet_id else None,
            )
            self.transfer_jobs[job.transfer_id] = job
            self._track_job(job)
            if immediate:
                self._apply_job_delta(job, job.target_minor, now_ns)
                self._complete_job(job, now_ns)
            self._dirty_sql = True
            if self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "transfer": job.to_dict(), "lot": lot.to_dict(), "total_minor": int(job.paid_minor)})

        if act == "sell":
            # Find spot-owned lot(s) aboard ship (contract_id is None), excluding quantities already queued
            queued_by_lot: dict[str, int] = {}
            for j in self.transfer_jobs.values():
                if j.status == "ACTIVE" and j.direction == "UNLOAD" and j.lot_id:
                    queued_by_lot[j.lot_id] = queued_by_lot.get(j.lot_id, 0) + max(0, j.target_minor - j.moved_minor)
            owned_lots = [
                l for l in sorted(self.cargo_lots.values(), key=lambda x: x.lot_id)
                if l.custodian_entity_id == str(ship_id) and l.commodity_id == comm and l.contract_id is None and l.status == "HOLD" and (l.quantity_minor - queued_by_lot.get(l.lot_id, 0)) > 0
            ]
            total_aboard = sum(max(0, l.quantity_minor - queued_by_lot.get(l.lot_id, 0)) for l in owned_lots)
            if total_aboard < qty_m:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_ship_cargo", "aboard_minor": total_aboard})
            avail_cap = self.available_capacity_minor(st_id, comm)
            if avail_cap < qty_m:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_station_capacity", "available_cap_minor": avail_cap})
            price = self.sell_price_minor(st_id, comm, now_ns=now_ns)
            st_wid = f"wallet_station_{st_id}"
            self.ensure_wallet(st_wid)
            total_pay = (qty_m * price) // MINOR_PER_UNIT
            if int(self.wallets[st_wid]["balance_minor"]) < total_pay:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "station_insufficient_funds"})

            # Consolidate into a single target sell lot if fragmented across multiple spot buys
            primary_lot = owned_lots[0]
            if primary_lot.quantity_minor < qty_m and len(owned_lots) > 1:
                needed = qty_m - primary_lot.quantity_minor
                for extra in owned_lots[1:]:
                    free_ex = max(0, extra.quantity_minor - queued_by_lot.get(extra.lot_id, 0))
                    take = min(needed, free_ex)
                    if take > 0:
                        extra.quantity_minor -= take
                        primary_lot.quantity_minor += take
                        needed -= take
                        if extra.quantity_minor <= 0:
                            extra.status = "DELIVERED"
                    if needed <= 0:
                        break
            use_qty = min(qty_m, max(0, primary_lot.quantity_minor - queued_by_lot.get(primary_lot.lot_id, 0)))
            res_in = ReservationRecord(
                reservation_id=f"res_sell_{uuid.uuid4().hex[:10]}",
                entity_id=st_id,
                commodity_id=comm,
                direction="IN",
                quantity_minor=use_qty,
                expires_ns=now_ns + 7_200 * NS_PER_SECOND,
                status="ACTIVE",
            )
            self.reservations[res_in.reservation_id] = res_in
            job = TransferJob(
                transfer_id=f"xfer_{uuid.uuid4().hex[:10]}",
                ship_id=str(ship_id),
                station_id=st_id,
                berth_id=b_id,
                direction="UNLOAD",
                commodity_id=comm,
                service_kind=None,
                target_minor=use_qty,
                unit_price_minor=price,
                rate_minor_s=self._station_rate_minor_s(st_id, "cargo_kg_s", 25.0),
                lot_id=primary_lot.lot_id,
                reservation_id=res_in.reservation_id,
                command_id=command_id,
                principal_id=str(principal_id),
                last_epoch_ns=now_ns,
                wallet_id=str(payer_wallet_id) if payer_wallet_id else None,
            )
            self.transfer_jobs[job.transfer_id] = job
            self._track_job(job)
            if immediate:
                self._apply_job_delta(job, job.target_minor, now_ns)
                self._complete_job(job, now_ns)
            self._dirty_sql = True
            if self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "transfer": job.to_dict(), "total_minor": int(job.paid_minor)})

        return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"unsupported_trade_action:{act}"})

    # --- Transfer Job Stepping & Interruptions ---
    def _apply_job_delta(self, job: TransferJob, delta_minor: int, epoch_ns: int) -> int:
        delta = min(max(0, int(delta_minor)), max(0, job.target_minor - job.moved_minor))
        if delta <= 0 or not job.commodity_id:
            return 0
        comm = job.commodity_id
        slot = self.inventory.get((job.station_id, comm))
        lot = self.cargo_lots.get(job.lot_id or "") if job.lot_id else None
        if slot is None or lot is None:
            return 0

        if job.direction == "LOAD":
            delta = min(delta, slot.quantity_minor)
            if delta <= 0:
                return 0
            # Settle money incrementally if spot purchase
            if job.unit_price_minor > 0:
                new_cum_pay = ((job.moved_minor + delta) * job.unit_price_minor) // MINOR_PER_UNIT
                inc_pay = max(0, new_cum_pay - job.paid_minor)
                if inc_pay > 0:
                    buyer_wid = str(job.wallet_id) if job.wallet_id else self.account_wallet_id(job.principal_id or "acc_captain")
                    self.ensure_wallet(buyer_wid, initial_minor=0)
                    st_wid = f"wallet_station_{job.station_id}"
                    self.ensure_wallet(st_wid)
                    sref = f"spot_buy:{self.universe_id}:{job.transfer_id}:m{job.movement_seq}"
                    ok, _ = self._transfer_money(
                        debit_wallet_id=buyer_wid,
                        credit_wallet_id=st_wid,
                        amount_minor=inc_pay,
                        settlement_ref=sref,
                        reason=f"spot_buy:{comm}",
                        epoch_ns=epoch_ns,
                    )
                    if not ok:
                        job.status = "CANCELLED"
                        return 0
                    job.paid_minor += inc_pay
            slot.quantity_minor -= delta
            lot.quantity_minor += delta
            lot.updated_ns = int(epoch_ns)
            if job.contract_id and job.contract_id in self.contracts:
                self.contracts[job.contract_id].loaded_minor += delta
            if job.reservation_id and job.reservation_id in self.reservations:
                r = self.reservations[job.reservation_id]
                r.quantity_minor = max(0, r.quantity_minor - delta)
                if r.quantity_minor == 0 and r.status == "ACTIVE":
                    r.status = "CONSUMED"
            job.movement_seq += 1
            job.moved_minor += delta
            job.last_epoch_ns = int(epoch_ns)
            self._record_commodity_move(
                movement_id=f"{job.transfer_id}:m{job.movement_seq}",
                commodity_id=comm,
                source_entity_id=job.station_id,
                dest_entity_id=job.ship_id,
                quantity_minor=delta,
                reason="contract_load" if job.contract_id else "spot_buy",
                epoch_ns=epoch_ns,
            )
            self.recompute_ship_cargo_mass(job.ship_id)
            return delta

        else:  # UNLOAD (delivery or spot sell)
            delta = min(delta, lot.quantity_minor, max(0, slot.capacity_minor - slot.quantity_minor))
            if delta <= 0:
                return 0
            if job.unit_price_minor > 0:
                new_cum_pay = ((job.moved_minor + delta) * job.unit_price_minor) // MINOR_PER_UNIT
                inc_pay = max(0, new_cum_pay - job.paid_minor)
                if inc_pay > 0:
                    seller_wid = str(job.wallet_id) if job.wallet_id else self.account_wallet_id(job.principal_id or "acc_captain")
                    self.ensure_wallet(seller_wid, initial_minor=0)
                    st_wid = f"wallet_station_{job.station_id}"
                    self.ensure_wallet(st_wid)
                    sref = f"spot_sell:{self.universe_id}:{job.transfer_id}:m{job.movement_seq}"
                    ok, _ = self._transfer_money(
                        debit_wallet_id=st_wid,
                        credit_wallet_id=seller_wid,
                        amount_minor=inc_pay,
                        settlement_ref=sref,
                        reason=f"spot_sell:{comm}",
                        epoch_ns=epoch_ns,
                    )
                    if ok:
                        job.paid_minor += inc_pay
            lot.quantity_minor -= delta
            lot.updated_ns = int(epoch_ns)
            slot.quantity_minor += delta
            if job.contract_id and job.contract_id in self.contracts:
                self.contracts[job.contract_id].delivered_minor += delta
            if job.reservation_id and job.reservation_id in self.reservations:
                r = self.reservations[job.reservation_id]
                r.quantity_minor = max(0, r.quantity_minor - delta)
                if r.quantity_minor == 0 and r.status == "ACTIVE":
                    r.status = "CONSUMED"
            if lot.quantity_minor == 0 and lot.contract_id is None:
                lot.status = "DELIVERED"
            job.movement_seq += 1
            job.moved_minor += delta
            job.last_epoch_ns = int(epoch_ns)
            self._record_commodity_move(
                movement_id=f"{job.transfer_id}:m{job.movement_seq}",
                commodity_id=comm,
                source_entity_id=job.ship_id,
                dest_entity_id=job.station_id,
                quantity_minor=delta,
                reason="contract_deliver" if job.contract_id else "spot_sell",
                epoch_ns=epoch_ns,
            )
            self.record_arrival(job.station_id, comm, delta, epoch_ns)
            self.recompute_ship_cargo_mass(job.ship_id)
            return delta

    def _complete_job(self, job: TransferJob, epoch_ns: int) -> None:
        if job.status != "ACTIVE":
            return
        job.status = "COMPLETED"
        if job.reservation_id and job.reservation_id in self.reservations:
            r = self.reservations[job.reservation_id]
            if r.status == "ACTIVE" and r.contract_id is None:
                r.status = "CONSUMED" if job.moved_minor >= job.target_minor else "RELEASED"
        if job.direction == "UNLOAD" and job.contract_id and job.contract_id in self.contracts:
            ctr = self.contracts[job.contract_id]
            if ctr.delivered_minor >= ctr.quantity_minor:
                lot = self.cargo_lots.get(ctr.lot_id or "")
                if lot is not None and lot.quantity_minor == 0:
                    lot.status = "DELIVERED"
                self._settle_contract_payout(ctr, payout_minor=ctr.reward_minor, settlement_kind="COMPLETED", epoch_ns=epoch_ns)
                ctr.status = "COMPLETED"
                ctr.revision += 1
                for rid in (ctr.source_res_id, ctr.dest_res_id):
                    if rid and rid in self.reservations and self.reservations[rid].status == "ACTIVE":
                        self.reservations[rid].status = "CONSUMED"
                self._advance_standing_series(ctr, epoch_ns)
            elif job.settle_partial and ctr.delivered_minor > 0 and (ctr.partial_policy == "PRO_RATA" or ctr.allow_partial):
                payout = (ctr.reward_minor * ctr.delivered_minor) // max(1, ctr.quantity_minor)
                self._settle_contract_payout(ctr, payout_minor=payout, settlement_kind="PRO_RATA", epoch_ns=epoch_ns)
                ctr.status = "COMPLETED"
                ctr.revision += 1
                for rid in (ctr.source_res_id, ctr.dest_res_id):
                    if rid and rid in self.reservations and self.reservations[rid].status == "ACTIVE":
                        self.reservations[rid].status = "RELEASED"
                self._advance_standing_series(ctr, epoch_ns)
        if (
            self.on_station_delivery is not None
            and job.direction == "UNLOAD"
            and job.commodity_id
            and int(job.moved_minor) > 0
        ):
            spec_d = COMMODITY_SPECS.get(str(job.commodity_id))
            if spec_d is not None:
                deliv_kg = float(job.moved_minor) * float(spec_d.kg_per_minor_unit)
                acct_d = str(job.principal_id or "acc_captain")
                self.on_station_delivery(str(job.station_id), str(job.commodity_id), deliv_kg, acct_d, int(epoch_ns))
        self._dirty_sql = True

    def cancel_active_transfers(self, *, ship_id: str, principal_id: str = "", reason: str = "cancelled", command_id: str | None = None) -> dict[str, Any]:
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id or "system", command_id, {"op": "cancel_transfer", "ship_id": ship_id},
        )
        if replay is not None:
            return replay
        now_ns = int(self.scheduler.nodes[ship_id].epoch_ns) if ship_id in self.scheduler.nodes else 0
        cancelled: list[str] = []
        for job in self.transfer_jobs.values():
            if job.ship_id == str(ship_id) and job.status == "ACTIVE":
                job.status = "CANCELLED"
                job.last_epoch_ns = now_ns
                # Release non-contract spot reservation remaining amount ONCE
                if job.reservation_id and job.reservation_id in self.reservations and job.contract_id is None:
                    r = self.reservations[job.reservation_id]
                    if r.status == "ACTIVE":
                        r.status = "RELEASED"
                cancelled.append(job.transfer_id)
        if cancelled:
            self._dirty_sql = True
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "cancelled_transfers": cancelled})

    def _expire_records(self, epoch_ns: int) -> list[dict[str, Any]]:
        self._ensure_live_indexes()
        ep = int(epoch_ns)
        if self._next_expire_due_ns > 0 and ep < self._next_expire_due_ns:
            return []
        evs: list[dict[str, Any]] = []
        next_due: int | None = None
        for bid_k, br in list(self._live_berths.items()):
            if br.status != "ACTIVE":
                self._live_berths.pop(bid_k, None)
                continue
            if ep >= br.expires_ns:
                br.status = "EXPIRED"
                self._live_berths.pop(bid_k, None)
                self._dirty_sql = True
                evs.append({"kind": "berth_reservation_expired", "berth_res_id": br.berth_res_id, "ship_id": br.ship_id, "epoch_ns": ep})
            else:
                next_due = br.expires_ns if next_due is None else min(next_due, br.expires_ns)
        for cid_k, ctr in list(self._live_contracts.items()):
            if ctr.status not in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
                self._live_contracts.pop(cid_k, None)
                continue
            if ep > ctr.deadline_ns:
                for jid, job in list(self._live_jobs.items()):
                    if job.contract_id == ctr.contract_id and job.status == "ACTIVE":
                        job.status = "FAILED"
                        self._live_jobs.pop(jid, None)
                if ctr.partial_policy == "PRO_RATA" and ctr.delivered_minor > 0:
                    payout = (ctr.reward_minor * ctr.delivered_minor) // max(1, ctr.quantity_minor)
                    self._settle_contract_payout(ctr, payout_minor=payout, settlement_kind="PRO_RATA", epoch_ns=ep)
                    self._release_contract_resources(ctr, new_status="EXPIRED", epoch_ns=ep)
                else:
                    self._release_contract_resources(ctr, new_status="EXPIRED", epoch_ns=ep)
                self._live_contracts.pop(cid_k, None)
                evs.append({"kind": "contract_expired", "contract_id": ctr.contract_id, "ship_id": ctr.assigned_ship_id, "epoch_ns": ep})
            else:
                d_due = ctr.deadline_ns + 1
                next_due = d_due if next_due is None else min(next_due, d_due)
        for rid_k, r in list(self._live_reservations.items()):
            if r.status != "ACTIVE":
                self._live_reservations.pop(rid_k, None)
                continue
            if ep >= r.expires_ns:
                r.status = "EXPIRED"
                self._live_reservations.pop(rid_k, None)
                self._dirty_sql = True
            else:
                next_due = r.expires_ns if next_due is None else min(next_due, r.expires_ns)
        self._next_expire_due_ns = next_due if next_due is not None else (ep + 3_600 * NS_PER_SECOND)
        return evs

    def on_docked(self, ship_id: str, station_id: str, berth_id: str, epoch_ns: int) -> None:
        self._ensure_live_indexes()
        for bid_k, br in list(self._live_berths.items()):
            if br.status != "ACTIVE":
                self._live_berths.pop(bid_k, None)
                continue
            if br.ship_id == ship_id and br.station_id == station_id and br.berth_id == berth_id:
                br.status = "DOCKED"
                self._live_berths.pop(bid_k, None)
                self._dirty_sql = True

    def on_undocked(self, ship_id: str, station_id: str, berth_id: str, epoch_ns: int) -> None:
        self._ensure_live_indexes()
        for jid, job in list(self._live_jobs.items()):
            if job.status != "ACTIVE":
                self._live_jobs.pop(jid, None)
                continue
            if job.ship_id == ship_id:
                job.status = "CANCELLED"
                self._live_jobs.pop(jid, None)
                job.last_epoch_ns = int(epoch_ns)
                if job.reservation_id and job.reservation_id in self.reservations and job.contract_id is None:
                    r = self.reservations[job.reservation_id]
                    if r.status == "ACTIVE":
                        r.status = "RELEASED"
                self._dirty_sql = True

    def on_ship_destroyed(self, ship_id: str, epoch_ns: int, reason: str = "destroyed", wreck_id: str | None = None) -> list[dict[str, Any]]:
        self._ensure_live_indexes()
        evs: list[dict[str, Any]] = []
        w_id = wreck_id or f"wreck_{ship_id}_{int(epoch_ns)}"
        for jid, job in list(self._live_jobs.items()):
            if job.ship_id == ship_id and job.status == "ACTIVE":
                job.status = "FAILED"
                job.last_epoch_ns = int(epoch_ns)
                self._live_jobs.pop(jid, None)
        for lid, lot in list(self._live_lots.items()):
            if lot.status not in ("HOLD", "RESERVED", "TRANSIT"):
                self._live_lots.pop(lid, None)
                continue
            if lot.custodian_entity_id == ship_id and lot.quantity_minor > 0:
                lot.status = "LOST"
                lot.wreck_id = w_id
                lot.updated_ns = int(epoch_ns)
                self.lost_cargo_minor[lot.commodity_id] = self.lost_cargo_minor.get(lot.commodity_id, 0) + int(lot.quantity_minor)
                self._live_lots.pop(lid, None)
                evs.append({"kind": "cargo_lot_lost", "ship_id": ship_id, "lot_id": lot.lot_id, "wreck_id": w_id, "quantity_minor": lot.quantity_minor, "epoch_ns": int(epoch_ns)})
        for cid_k, ctr in list(self._live_contracts.items()):
            if ctr.assigned_ship_id == ship_id and ctr.status in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
                self._release_contract_resources(ctr, new_status="FAILED", epoch_ns=int(epoch_ns))
                self._live_contracts.pop(cid_k, None)
                evs.append({"kind": "contract_failed_ship_destroyed", "contract_id": ctr.contract_id, "ship_id": ship_id, "reason": reason, "epoch_ns": int(epoch_ns)})
        for bid_k, br in list(self._live_berths.items()):
            if br.ship_id == ship_id and br.status == "ACTIVE":
                br.status = "RELEASED"
                self._live_berths.pop(bid_k, None)
        self.recompute_ship_cargo_mass(ship_id)
        self._dirty_sql = True
        return evs

    def recover_wreck_cargo(
        self,
        *,
        ship_id: str,
        wreck_record: Any,
        principal_id: str,
        epoch_ns: int,
        max_range_m: float = 120.0,
        max_rel_speed_mps: float = 2.0,
        allow_recorder_only: bool = False,
    ) -> dict[str, Any]:
        """Physically recover surviving cargo lots & bounded hull alloy from an orbiting WRECK (PU-21)."""
        self._ensure_live_indexes()
        node = self.scheduler.nodes.get(ship_id)
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        if node.fidelity == "DOCKED":
            return {"ok": False, "reason": "ship_is_docked"}
        if wreck_record is None or getattr(wreck_record, "kind", "") != "WRECK":
            return {"ok": False, "reason": "unknown_wreck"}

        if wreck_record.lifecycle == "RETIRED" or wreck_record.manifest.get("delivered"):
            return {"ok": False, "reason": "wreck_unavailable"}

        wid = str(wreck_record.entity_id)
        w_body = str(wreck_record.manifest.get("primary_body_id") or wreck_record.frame_id.replace("BCI:", ""))
        if w_body != node.primary_body_id:
            return {"ok": False, "reason": "wreck_different_body"}
        w_pos = tuple(float(c) for c in wreck_record.manifest.get("position_m", [0.0, 0.0, 0.0]))
        w_vel = tuple(float(c) for c in wreck_record.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))
        dist_m = norm(sub(w_pos, node.position_m))
        rel_v = norm(sub(w_vel, node.velocity_mps))
        if dist_m > float(max_range_m):
            return {"ok": False, "reason": "outside_salvage_range", "distance_m": round(dist_m, 2), "max_range_m": float(max_range_m)}
        if rel_v > float(max_rel_speed_mps):
            return {"ok": False, "reason": "relative_speed_too_high", "rel_speed_mps": round(rel_v, 3), "max_rel_speed_mps": float(max_rel_speed_mps)}

        cur_mass = self.recompute_ship_cargo_mass(ship_id)
        cap_kg = float(node.engineering.cargo_cap_kg)
        free_kg = max(0.0, cap_kg - cur_mass)
        if free_kg <= 1e-3 and not allow_recorder_only:
            return {"ok": False, "reason": "cargo_hold_full", "free_kg": 0.0}

        recovered_items: list[dict[str, Any]] = []
        total_recovered_kg = 0.0

        # 1. Exact zero-sum recovery of surviving LOST cargo lots tagged with this wreck_id
        matching_lots = [
            lot for lot in self.cargo_lots.values()
            if lot.status == "LOST" and lot.wreck_id == wid and int(lot.quantity_minor) > 0
        ]
        matching_lots.sort(key=lambda l: l.lot_id)
        for lot in matching_lots:
            if free_kg <= 1e-3:
                break
            spec = self.commodity_specs.get(lot.commodity_id)
            if spec is None or float(spec.kg_per_minor_unit) <= 0.0:
                continue
            kg_per = float(spec.kg_per_minor_unit)
            max_minor_fit = int(math.floor((free_kg + 1e-9) / kg_per))
            take_minor = min(int(lot.quantity_minor), max_minor_fit)
            if take_minor <= 0:
                continue
            lot.quantity_minor -= take_minor
            lot.updated_ns = int(epoch_ns)
            if lot.quantity_minor <= 0:
                lot.status = "SALVAGED"
            # Move exact quantity from lost_cargo_minor back into live HOLD custody (zero discrepancy!)
            self.lost_cargo_minor[lot.commodity_id] = max(0, int(self.lost_cargo_minor.get(lot.commodity_id, 0)) - take_minor)
            new_lid = f"lot_salv_{self._next_seq()}_{uuid.uuid4().hex[:6]}"
            new_lot = CargoLot(
                lot_id=new_lid,
                commodity_id=lot.commodity_id,
                quantity_minor=take_minor,
                custodian_entity_id=ship_id,
                owner_account_id=str(principal_id),
                contract_id=None,
                status="HOLD",
                wreck_id=wid,
                created_ns=int(epoch_ns),
                updated_ns=int(epoch_ns),
            )
            self.cargo_lots[new_lid] = new_lot
            self._live_lots[new_lid] = new_lot
            taken_kg = take_minor * kg_per
            free_kg = max(0.0, free_kg - taken_kg)
            total_recovered_kg += taken_kg
            recovered_items.append({"source": "wreck_cargo", "commodity_id": lot.commodity_id, "quantity_minor": take_minor, "mass_kg": round(taken_kg, 2), "lot_id": new_lid})
            self._record_commodity_move(
                movement_id=f"mv_salv_{new_lid}",
                commodity_id=lot.commodity_id,
                source_entity_id=wid,
                dest_entity_id=ship_id,
                quantity_minor=take_minor,
                reason="SALVAGE_CARGO_RECOVERY",
                epoch_ns=int(epoch_ns),
            )

        # 2. Finite hull alloy reclamation (bounded strictly by wreck dry_mass_kg * 0.12, never duplicable)
        alloy_cap = float(wreck_record.manifest.get("salvage_alloy_kg", 0.0))
        alloy_done = float(wreck_record.manifest.get("salvaged_alloy_kg", 0.0))
        alloy_rem = max(0.0, alloy_cap - alloy_done)
        if alloy_rem > 1e-3 and free_kg > 1e-3 and "refined_ore_kg" in self.commodity_specs:
            spec_ore = self.commodity_specs["refined_ore_kg"]
            kg_per = float(spec_ore.kg_per_minor_unit)
            take_kg = min(alloy_rem, free_kg)
            take_minor = int(math.floor((take_kg + 1e-9) / kg_per))
            if take_minor > 0:
                actual_kg = take_minor * kg_per
                wreck_record.manifest["salvaged_alloy_kg"] = round(alloy_done + actual_kg, 2)
                wreck_record.revision += 1
                self.salvage_recovered_minor["refined_ore_kg"] = int(self.salvage_recovered_minor.get("refined_ore_kg", 0)) + take_minor
                new_lid = f"lot_hull_{self._next_seq()}_{uuid.uuid4().hex[:6]}"
                new_lot = CargoLot(
                    lot_id=new_lid,
                    commodity_id="refined_ore_kg",
                    quantity_minor=take_minor,
                    custodian_entity_id=ship_id,
                    owner_account_id=str(principal_id),
                    contract_id=None,
                    status="HOLD",
                    wreck_id=wid,
                    created_ns=int(epoch_ns),
                    updated_ns=int(epoch_ns),
                )
                self.cargo_lots[new_lid] = new_lot
                self._live_lots[new_lid] = new_lot
                free_kg = max(0.0, free_kg - actual_kg)
                total_recovered_kg += actual_kg
                recovered_items.append({"source": "hull_alloy", "commodity_id": "refined_ore_kg", "quantity_minor": take_minor, "mass_kg": round(actual_kg, 2), "lot_id": new_lid})
                self._record_commodity_move(
                    movement_id=f"mv_hull_{new_lid}",
                    commodity_id="refined_ore_kg",
                    source_entity_id=wid,
                    dest_entity_id=ship_id,
                    quantity_minor=take_minor,
                    reason="SALVAGE_HULL_RECLAIM",
                    epoch_ns=int(epoch_ns),
                )

        if not recovered_items and not allow_recorder_only:
            if not matching_lots and alloy_rem <= 1e-3:
                return {"ok": False, "reason": "wreck_already_stripped", "wreck_id": wid}
            return {"ok": False, "reason": "cargo_hold_full", "wreck_id": wid}

        new_mass = self.recompute_ship_cargo_mass(ship_id)
        if recovered_items:
            self._dirty_sql = True
            if self.on_trade_mutated is not None:
                self.on_trade_mutated(ship_id, True)
        return {
            "ok": True,
            "wreck_id": wid,
            "recovered_items": recovered_items,
            "recovered_kg": round(total_recovered_kg, 2),
            "cargo_mass_kg": round(new_mass, 2),
            "ship_cargo_mass_kg": round(new_mass, 2),
            "remaining_alloy_kg": round(max(0.0, float(wreck_record.manifest.get("salvage_alloy_kg", 0.0)) - float(wreck_record.manifest.get("salvaged_alloy_kg", 0.0))), 2),
        }

    def deposit_mined_cargo(
        self,
        *,
        ship_id: str,
        commodity_id: str,
        amount_minor: int,
        deposit_id: str,
        principal_id: str,
        epoch_ns: int,
    ) -> dict[str, Any]:
        """Deposit finite mined asteroid mass into ship hold with exact ledger & receipt conservation (PU-33, ADR-121)."""
        self._ensure_live_indexes()
        cid = str(commodity_id or "").strip()
        if cid not in self.commodity_specs:
            return {"ok": False, "reason": f"unknown_commodity:{cid}"}
        qty_m = int(amount_minor)
        if qty_m <= 0:
            return {"ok": False, "reason": "non_positive_amount"}
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None or node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "unknown_or_destroyed_ship"}
        spec = self.commodity_specs[cid]
        kg_per = float(spec.kg_per_minor_unit)
        cur_mass = self.recompute_ship_cargo_mass(ship_id)
        free_kg = max(0.0, float(node.engineering.cargo_cap_kg) - cur_mass)
        max_fit_minor = int(math.floor((free_kg + 1e-9) / kg_per))
        take_minor = min(qty_m, max_fit_minor)
        if take_minor <= 0:
            return {"ok": False, "reason": "cargo_hold_full"}

        self.mined_extracted_minor[cid] = int(self.mined_extracted_minor.get(cid, 0)) + take_minor
        # Merge into an existing free HOLD lot for same ship/commodity/owner when present
        target_lot: CargoLot | None = None
        for lot in self._live_lots.values():
            if (
                lot.status == "HOLD"
                and lot.custodian_entity_id == str(ship_id)
                and lot.commodity_id == cid
                and lot.owner_account_id == str(principal_id)
                and lot.contract_id is None
            ):
                target_lot = lot
                break
        if target_lot is not None:
            target_lot.quantity_minor += take_minor
            target_lot.updated_ns = int(epoch_ns)
            lot_id = target_lot.lot_id
        else:
            lot_id = f"lot_mine_{self._next_seq()}_{uuid.uuid4().hex[:6]}"
            new_lot = CargoLot(
                lot_id=lot_id,
                commodity_id=cid,
                quantity_minor=take_minor,
                custodian_entity_id=str(ship_id),
                owner_account_id=str(principal_id),
                contract_id=None,
                status="HOLD",
                wreck_id=None,
                created_ns=int(epoch_ns),
                updated_ns=int(epoch_ns),
            )
            self.cargo_lots[lot_id] = new_lot
            self._live_lots[lot_id] = new_lot

        mass_kg = float(take_minor) * kg_per
        mv_seq = self._next_seq()
        self._record_commodity_move(
            movement_id=f"mv_mine_{mv_seq}_{uuid.uuid4().hex[:6]}",
            commodity_id=cid,
            source_entity_id=str(deposit_id),
            dest_entity_id=str(ship_id),
            quantity_minor=take_minor,
            reason="ASTEROID_EXTRACTION",
            epoch_ns=int(epoch_ns),
        )
        rcpt_id = f"rcpt_mine_{mv_seq}_{uuid.uuid4().hex[:6]}"
        self.custody_receipts[rcpt_id] = {
            "receipt_id": rcpt_id,
            "kind": "ASTEROID_EXTRACTION",
            "deposit_id": str(deposit_id),
            "ship_id": str(ship_id),
            "owner_account_id": str(principal_id),
            "commodity_id": cid,
            "quantity_minor": int(take_minor),
            "mass_kg": round(mass_kg, 2),
            "lot_id": lot_id,
            "epoch_ns": int(epoch_ns),
        }
        new_mass = self.recompute_ship_cargo_mass(ship_id)
        self._dirty_sql = True
        if self.on_trade_mutated is not None:
            self.on_trade_mutated(ship_id, True)
        return {
            "ok": True,
            "lot_id": lot_id,
            "receipt_id": rcpt_id,
            "commodity_id": cid,
            "quantity_minor": int(take_minor),
            "mass_kg": round(mass_kg, 3),
            "cargo_mass_kg": round(new_mass, 2),
        }

    def deliver_towed_wreck_to_station(
        self,
        *,
        ship_id: str,
        wreck_record: Any,
        station_id: str,
        principal_id: str,
        epoch_ns: int,
    ) -> dict[str, Any]:
        """Deliver a physically towed WRECK hull into station drydock custody (PU-29, ADR-117).

        Enforces strict zero-sum commodity & wallet conservation:
          - Surviving `LOST` wreck cargo lots move out of `lost_cargo_minor` into station stock (capped by capacity).
          - Remaining drydock hull alloy (`25%` of `dry_mass_kg` minus prior field-cut alloy) enters station
            `refined_ore_kg` stock with matching `salvage_recovered_minor` debit so `reconcile_ledger()` stays exact.
          - Payout transfers from `wallet_station_<station_id>` to the captain's wallet (zero-sum) and emits an
            immutable `HULL_SALVAGE_DELIVERY` custody receipt.
          - Marks the wreck `DELIVERED` so double-delivery is impossible.
        """
        self._ensure_live_indexes()
        if wreck_record is None or getattr(wreck_record, "kind", "") != "WRECK":
            return {"ok": False, "reason": "unknown_wreck"}
        if wreck_record.manifest.get("delivered") or getattr(wreck_record, "lifecycle", "") == "RETIRED":
            return {"ok": False, "reason": "wreck_already_delivered", "wreck_id": str(wreck_record.entity_id)}
        sid = str(station_id or "").strip()
        if sid not in self.catalogue.stations:
            return {"ok": False, "reason": "unknown_station"}

        wid = str(wreck_record.entity_id)
        delivered_items: list[dict[str, Any]] = []
        total_kg = 0.0
        est_value_minor = 0

        # 1. Exact zero-sum transfer of surviving LOST cargo lots directly into station bays
        matching_lots = [
            lot for lot in self.cargo_lots.values()
            if lot.status == "LOST" and lot.wreck_id == wid and int(lot.quantity_minor) > 0
        ]
        matching_lots.sort(key=lambda l: l.lot_id)
        for lot in matching_lots:
            slot = self.inventory.get((sid, lot.commodity_id))
            spec = self.commodity_specs.get(lot.commodity_id)
            if slot is None or spec is None or float(spec.kg_per_minor_unit) <= 0.0:
                continue
            cap_room = max(0, int(slot.capacity_minor) - int(slot.quantity_minor))
            take_minor = min(int(lot.quantity_minor), cap_room)
            if take_minor <= 0:
                continue
            lot.quantity_minor -= take_minor
            lot.updated_ns = int(epoch_ns)
            if lot.quantity_minor <= 0:
                lot.status = "SALVAGED"
            self.lost_cargo_minor[lot.commodity_id] = max(0, int(self.lost_cargo_minor.get(lot.commodity_id, 0)) - take_minor)
            slot.quantity_minor += take_minor
            self._record_commodity_move(
                movement_id=f"mv_tow_cargo_{self._next_seq()}_{lot.lot_id}",
                commodity_id=lot.commodity_id,
                source_entity_id=wid,
                dest_entity_id=sid,
                quantity_minor=take_minor,
                reason="TOW_WRECK_CARGO_DELIVERY",
                epoch_ns=int(epoch_ns),
            )
            self.record_arrival(sid, lot.commodity_id, take_minor, int(epoch_ns))
            taken_kg = take_minor * float(spec.kg_per_minor_unit)
            total_kg += taken_kg
            buy_p, _ = self._price_pair_minor_fast(sid, lot.commodity_id, now_ns=int(epoch_ns))
            lot_val = int(round(((take_minor * int(buy_p)) // MINOR_PER_UNIT) * 0.85))
            est_value_minor += max(0, lot_val)
            delivered_items.append({
                "source": "wreck_cargo",
                "commodity_id": lot.commodity_id,
                "quantity_minor": int(take_minor),
                "mass_kg": round(taken_kg, 2),
                "value_minor": int(max(0, lot_val)),
            })

        # 2. Drydock hull scrapping yield (25% of dry_mass_kg minus prior field-cut alloy)
        dry_mass = float(wreck_record.manifest.get("dry_mass_kg", 0.0))
        if dry_mass <= 0.0:
            dry_mass = max(900.0, float(wreck_record.manifest.get("salvage_alloy_kg", 0.0)) * 8.0)
        alloy_done = float(wreck_record.manifest.get("salvaged_alloy_kg", 0.0))
        hull_yield_cap_kg = max(float(wreck_record.manifest.get("salvage_alloy_kg", 0.0)), round(dry_mass * 0.25, 2))
        rem_hull_kg = max(0.0, hull_yield_cap_kg - alloy_done)
        ore_slot = self.inventory.get((sid, "refined_ore_kg"))
        ore_spec = self.commodity_specs.get("refined_ore_kg")
        if rem_hull_kg > 1e-3 and ore_slot is not None and ore_spec is not None and float(ore_spec.kg_per_minor_unit) > 0.0:
            kg_per = float(ore_spec.kg_per_minor_unit)
            want_minor = int(math.floor((rem_hull_kg + 1e-9) / kg_per))
            cap_room = max(0, int(ore_slot.capacity_minor) - int(ore_slot.quantity_minor))
            take_minor = min(want_minor, cap_room)
            if take_minor > 0:
                actual_kg = take_minor * kg_per
                ore_slot.quantity_minor += take_minor
                self.salvage_recovered_minor["refined_ore_kg"] = int(self.salvage_recovered_minor.get("refined_ore_kg", 0)) + take_minor
                wreck_record.manifest["salvaged_alloy_kg"] = round(alloy_done + actual_kg, 2)
                self._record_commodity_move(
                    movement_id=f"mv_tow_hull_{self._next_seq()}_{wid}",
                    commodity_id="refined_ore_kg",
                    source_entity_id=wid,
                    dest_entity_id=sid,
                    quantity_minor=take_minor,
                    reason="TOW_HULL_SCRAP_DELIVERY",
                    epoch_ns=int(epoch_ns),
                )
                self.record_arrival(sid, "refined_ore_kg", take_minor, int(epoch_ns))
                total_kg += actual_kg
                buy_ore, _ = self._price_pair_minor_fast(sid, "refined_ore_kg", now_ns=int(epoch_ns))
                hull_val = max(
                    int(round(actual_kg * 0.045 * CURRENCY_MINOR_PER_CR)),
                    int(round(((take_minor * int(buy_ore)) // MINOR_PER_UNIT) * 0.90)),
                )
                est_value_minor += max(0, hull_val)
                delivered_items.append({
                    "source": "hull_scrap",
                    "commodity_id": "refined_ore_kg",
                    "quantity_minor": int(take_minor),
                    "mass_kg": round(actual_kg, 2),
                    "value_minor": int(max(0, hull_val)),
                })

        # Add base harbor tow-clearance stipend (250 cr), strictly capped by station wallet balance (zero-sum)
        tow_fee_minor = 250 * CURRENCY_MINOR_PER_CR
        want_payout_minor = est_value_minor + tow_fee_minor
        st_wid = f"wallet_station_{sid}"
        self.ensure_wallet(st_wid)
        acct_id = str(principal_id or "acc_captain")
        payee_wid = self.account_wallet_id(acct_id)
        self.ensure_wallet(payee_wid, owner_account_id=acct_id)
        avail_bal = max(0, int(self.wallets[st_wid]["balance_minor"]))
        pay_minor = min(want_payout_minor, avail_bal)
        sref = f"tow_wreck_delivery:{self.universe_id}:{wid}:{sid}"
        paid_minor = 0
        if pay_minor > 0:
            ok_p, _ = self._transfer_money(
                debit_wallet_id=st_wid,
                credit_wallet_id=payee_wid,
                amount_minor=pay_minor,
                settlement_ref=sref,
                reason=f"tow_wreck_delivery:{wid}",
                epoch_ns=int(epoch_ns),
            )
            if ok_p:
                paid_minor = pay_minor

        wreck_record.manifest["delivered"] = True
        wreck_record.manifest["delivered_station_id"] = sid
        wreck_record.manifest["delivered_ship_id"] = str(ship_id)
        wreck_record.manifest["delivered_ns"] = int(epoch_ns)
        wreck_record.lifecycle = "RETIRED"
        wreck_record.revision += 1

        rcpt_id = f"trcpt_{wid}_{self._next_seq()}"
        receipt = {
            "receipt_id": rcpt_id,
            "settlement_ref": sref,
            "kind": "HULL_SALVAGE_DELIVERY",
            "wreck_id": wid,
            "origin_entity_id": str(wreck_record.manifest.get("origin_entity_id", wid)),
            "ship_id": str(ship_id),
            "station_id": sid,
            "account_id": acct_id,
            "delivered_kg": round(total_kg, 2),
            "delivered_items": delivered_items,
            "payout_minor": int(paid_minor),
            "payout_cr": round(paid_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "epoch_ns": int(epoch_ns),
        }
        self.custody_receipts[sref] = receipt
        self.award_standing(acct_id, station_faction_id(sid, self.catalogue), 5)
        self._dirty_sql = True
        if self.on_trade_mutated is not None:
            self.on_trade_mutated(ship_id, True)
        return {
            "ok": True,
            "reason": "wreck_delivered_to_station",
            "wreck_id": wid,
            "station_id": sid,
            "delivered_items": delivered_items,
            "delivered_kg": round(total_kg, 2),
            "payout_minor": int(paid_minor),
            "payout_cr": round(paid_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "receipt": receipt,
        }

    def record_tow_rescue_receipt(
        self,
        *,
        tug_ship_id: str,
        rescued_ship_id: str,
        station_id: str,
        berth_id: str,
        principal_id: str,
        epoch_ns: int,
        eligible_for_stipend: bool = True,
    ) -> dict[str, Any]:
        """Record an immutable zero-sum port-authority receipt for towing a disabled friendly ship into berth (PU-29)."""
        sid = str(station_id or "").strip()
        acct_id = str(principal_id or "acc_captain")
        st_wid = f"wallet_station_{sid}"
        self.ensure_wallet(st_wid)
        payee_wid = self.account_wallet_id(acct_id)
        self.ensure_wallet(payee_wid, owner_account_id=acct_id)
        cooldown_ns = 6 * 3600 * NS_PER_SECOND
        recent_same_ship = any(
            r.get("kind") == "TOW_RESCUE_DOCK"
            and str(r.get("rescued_ship_id", "")) == str(rescued_ship_id)
            and int(r.get("payout_minor", 0)) > 0
            and abs(int(epoch_ns) - int(r.get("epoch_ns", 0))) < cooldown_ns
            for r in self.custody_receipts.values()
        )
        pay_allowed = bool(eligible_for_stipend) and not recent_same_ship
        stipend_reason = (
            "distressed_ship_rescue"
            if pay_allowed
            else ("rescue_stipend_cooldown" if recent_same_ship else "healthy_ship_harbor_assist")
        )
        stipend_minor = (
            min(150 * CURRENCY_MINOR_PER_CR, max(0, int(self.wallets[st_wid]["balance_minor"])))
            if pay_allowed
            else 0
        )
        seq = self._next_seq()
        sref = f"tow_rescue_dock:{self.universe_id}:{rescued_ship_id}:{sid}:{seq}"
        paid_minor = 0
        if stipend_minor > 0:
            ok_p, _ = self._transfer_money(
                debit_wallet_id=st_wid,
                credit_wallet_id=payee_wid,
                amount_minor=stipend_minor,
                settlement_ref=sref,
                reason=f"tow_rescue_dock:{rescued_ship_id}",
                epoch_ns=int(epoch_ns),
            )
            if ok_p:
                paid_minor = stipend_minor
        rcpt_id = f"rrcpt_{rescued_ship_id}_{seq}"
        standing_awarded = 6 if pay_allowed else 0
        receipt = {
            "receipt_id": rcpt_id,
            "settlement_ref": sref,
            "kind": "TOW_RESCUE_DOCK",
            "ship_id": str(tug_ship_id),
            "rescued_ship_id": str(rescued_ship_id),
            "station_id": sid,
            "berth_id": str(berth_id),
            "account_id": acct_id,
            "payout_minor": int(paid_minor),
            "payout_cr": round(paid_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "standing_delta": standing_awarded,
            "stipend_reason": stipend_reason,
            "epoch_ns": int(epoch_ns),
        }
        self.custody_receipts[sref] = receipt
        if standing_awarded > 0:
            self.award_standing(acct_id, station_faction_id(sid, self.catalogue), standing_awarded)
        self._dirty_sql = True
        if self.on_trade_mutated is not None:
            self.on_trade_mutated(tug_ship_id, True)
        return receipt

    def advance_to(self, target_epoch_ns: int, runtime: Any | None = None) -> list[dict[str, Any]]:
        """Advance all active docked physical transfers & expirations cleanly to `target_epoch_ns`."""
        self._ensure_live_indexes()
        t_ns = int(target_epoch_ns)
        if t_ns > self._last_clock_ns:
            self._last_clock_ns = t_ns
        evs: list[dict[str, Any]] = []
        # Detect any ships that became DESTROYED on runtime/scheduler
        if self._live_lots or self._live_contracts:
            for sid, node in self.scheduler.nodes.items():
                if node.fidelity == "DESTROYED" or node.engineering.destroyed:
                    has_unsettled = any(
                        l.custodian_entity_id == sid and l.status in ("HOLD", "RESERVED", "TRANSIT") and l.quantity_minor > 0
                        for l in self._live_lots.values()
                    ) or any(
                        c.assigned_ship_id == sid and c.status in ("RESERVED", "ACCEPTED", "IN_PROGRESS")
                        for c in self._live_contracts.values()
                    )
                    if has_unsettled:
                        evs.extend(self.on_ship_destroyed(sid, t_ns, str(node.engineering.destroy_reason or "destroyed")))

        # Advance ONLY active transfer jobs while ships remain docked
        for job in sorted(list(self._live_jobs.values()), key=lambda j: j.transfer_id):
            if job.status != "ACTIVE":
                self._live_jobs.pop(job.transfer_id, None)
                continue
            node = self.scheduler.nodes.get(job.ship_id)
            if node is None or node.fidelity != "DOCKED" or node.docked_station_id != job.station_id:
                job.status = "CANCELLED"
                job.last_epoch_ns = t_ns
                if job.reservation_id and job.reservation_id in self.reservations and job.contract_id is None:
                    r = self.reservations[job.reservation_id]
                    if r.status == "ACTIVE":
                        r.status = "RELEASED"
                self._dirty_sql = True
                continue
            # Also check deadline before finishing contract transfer
            if job.contract_id and job.contract_id in self.contracts and t_ns > self.contracts[job.contract_id].deadline_ns:
                continue
            dt_s = max(0.0, (t_ns - job.last_epoch_ns) / float(NS_PER_SECOND))
            if dt_s <= 0.0:
                continue
            raw_m = job.remainder_minor + dt_s * job.rate_minor_s
            delta = int(math.floor(raw_m + 1e-9))
            job.remainder_minor = raw_m - float(delta)
            if delta > 0:
                moved = self._apply_job_delta(job, delta, t_ns)
                if runtime is not None:
                    self.recompute_ship_cargo_mass(job.ship_id, runtime=runtime)
                if job.moved_minor >= job.target_minor:
                    self._complete_job(job, t_ns)
                    evs.append({
                        "kind": "cargo_transfer_completed",
                        "ship_id": job.ship_id,
                        "transfer_id": job.transfer_id,
                        "commodity_id": job.commodity_id,
                        "moved_minor": job.moved_minor,
                        "contract_id": job.contract_id,
                        "epoch_ns": t_ns,
                    })
                elif moved > 0:
                    job.last_epoch_ns = t_ns
            else:
                job.last_epoch_ns = t_ns

        evs.extend(self.advance_refinery_jobs(t_ns))
        evs.extend(self._expire_records(t_ns))
        evs.extend(self._advance_station_projects(t_ns))
        return evs

    # --- PU-34 Station Hangar Warehouses & Conserved Player Refinery Work Orders (ADR-122) ---
    def _ship_owner_account(self, ship_id: str, fallback: str = "acc_captain") -> str:
        if self.registry is not None:
            rec = self.registry.get(str(ship_id))
            if rec is not None and getattr(rec, "owner_account_id", None):
                return str(rec.owner_account_id)
        return str(fallback or "acc_captain")

    def _hangar_used_kg(self, station_id: str, owner_account_id: str) -> float:
        sid = str(station_id)
        own = str(owner_account_id)
        total = 0.0
        for (s_id, o_id, cid), qty in self.hangar_storage.items():
            if s_id == sid and o_id == own and int(qty) > 0:
                sp = self.commodity_specs.get(cid)
                if sp is not None:
                    total += float(qty) * float(sp.kg_per_minor_unit)
        return total

    def _ship_free_hold_minor_by_cid(self, ship_id: str) -> dict[str, int]:
        self._ensure_live_indexes()
        out: dict[str, int] = {}
        sid = str(ship_id)
        for lot in self._live_lots.values():
            if lot.custodian_entity_id == sid and lot.status == "HOLD" and lot.contract_id is None and int(lot.quantity_minor) > 0:
                out[lot.commodity_id] = out.get(lot.commodity_id, 0) + int(lot.quantity_minor)
        return out

    def _consume_ship_free_hold_minor(self, ship_id: str, commodity_id: str, needed_minor: int, epoch_ns: int) -> int:
        self._ensure_live_indexes()
        rem = max(0, int(needed_minor))
        taken_total = 0
        sid = str(ship_id)
        cid = str(commodity_id)
        matching = sorted(
            [
                lot for lot in self._live_lots.values()
                if lot.custodian_entity_id == sid and lot.status == "HOLD" and lot.contract_id is None
                and lot.commodity_id == cid and int(lot.quantity_minor) > 0
            ],
            key=lambda l: (int(l.created_ns), l.lot_id),
        )
        for lot in matching:
            if rem <= 0:
                break
            take = min(rem, int(lot.quantity_minor))
            lot.quantity_minor -= take
            lot.updated_ns = int(epoch_ns)
            if lot.quantity_minor <= 0:
                lot.status = "RELEASED"
                self._live_lots.pop(lot.lot_id, None)
            rem -= take
            taken_total += take
        if taken_total > 0:
            self.recompute_ship_cargo_mass(sid)
        return taken_total

    def advance_refinery_jobs(self, target_epoch_ns: int) -> list[dict[str, Any]]:
        """Complete due player refinery work orders in O(1) idle time with exact mass conservation."""
        self._ensure_live_indexes()
        if not self._live_refinery_jobs:
            return []
        t_ns = int(target_epoch_ns)
        evs: list[dict[str, Any]] = []
        for job in sorted(list(self._live_refinery_jobs.values()), key=lambda j: j.job_id):
            if job.status != "IN_PROGRESS":
                self._live_refinery_jobs.pop(job.job_id, None)
                continue
            if t_ns < int(job.complete_ns):
                continue
            for cid, qty in sorted(job.inputs_minor.items()):
                self.recipe_consumed_minor[cid] = int(self.recipe_consumed_minor.get(cid, 0)) + int(qty)
                self._record_commodity_move(
                    movement_id=f"mv_refin_{job.job_id}_{cid}_{self._next_seq()}",
                    commodity_id=cid,
                    source_entity_id=job.station_id,
                    dest_entity_id=None,
                    quantity_minor=int(qty),
                    reason=f"REFINERY_INPUT:{job.recipe_id}",
                    epoch_ns=t_ns,
                )
            for cid, qty in sorted(job.outputs_minor.items()):
                self.recipe_produced_minor[cid] = int(self.recipe_produced_minor.get(cid, 0)) + int(qty)
                hkey = (job.station_id, job.owner_account_id, cid)
                self.hangar_storage[hkey] = int(self.hangar_storage.get(hkey, 0)) + int(qty)
                self._record_commodity_move(
                    movement_id=f"mv_refout_{job.job_id}_{cid}_{self._next_seq()}",
                    commodity_id=cid,
                    source_entity_id=None,
                    dest_entity_id=job.station_id,
                    quantity_minor=int(qty),
                    reason=f"REFINERY_OUTPUT:{job.recipe_id}",
                    epoch_ns=t_ns,
                )
            rcpt_id = f"rcpt_ref_{self._next_seq()}_{uuid.uuid4().hex[:6]}"
            self.custody_receipts[rcpt_id] = {
                "receipt_id": rcpt_id,
                "kind": "REFINERY_OUTPUT",
                "job_id": job.job_id,
                "station_id": job.station_id,
                "owner_account_id": job.owner_account_id,
                "recipe_id": job.recipe_id,
                "batches": int(job.batches),
                "inputs_minor": dict(job.inputs_minor),
                "outputs_minor": dict(job.outputs_minor),
                "fee_minor": int(job.fee_minor),
                "epoch_ns": t_ns,
            }
            st_fac = station_faction_id(job.station_id, self.catalogue)
            stand_pts = min(REFINERY_MAX_STANDING_PER_JOB, int(job.batches) * REFINERY_STANDING_PER_BATCH)
            self.award_standing(job.owner_account_id, st_fac, stand_pts)
            job.status = "COMPLETED"
            job.completed_ns = t_ns
            job.receipt_id = rcpt_id
            self._live_refinery_jobs.pop(job.job_id, None)
            self.hangar_revision += 1
            self._dirty_sql = True
            evs.append({
                "kind": "pu_refinery_completed",
                "ship_id": job.ship_id,
                "station_id": job.station_id,
                "owner_account_id": job.owner_account_id,
                "job_id": job.job_id,
                "recipe_id": job.recipe_id,
                "batches": int(job.batches),
                "outputs_minor": dict(job.outputs_minor),
                "receipt_id": rcpt_id,
                "standing_faction": st_fac,
                "standing_awarded": stand_pts,
                "epoch_ns": t_ns,
            })
        if evs and self.on_trade_mutated is not None:
            for e in evs:
                if e.get("ship_id"):
                    self.on_trade_mutated(str(e["ship_id"]), True)
        return evs

    def hangar_state_for_ship(
        self,
        ship_id: str,
        *,
        account_id: str,
        station_id: str | None = None,
        now_ns: int | None = None,
    ) -> dict[str, Any]:
        """Read-only Station Hangar Locker & Player Refinery status for `ship_id` (PU-34)."""
        self._ensure_live_indexes()
        sid = str(ship_id)
        node = self.scheduler.nodes.get(sid)
        if node is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        t_ns = self._current_epoch_ns(now_ns)
        self.advance_refinery_jobs(t_ns)

        docked = bool(node.fidelity == "DOCKED" and node.docked_station_id)
        req_st = str(station_id or "").strip()
        if req_st:
            if req_st not in self.catalogue.stations or not self.catalogue.stations[req_st].public_visible:
                return {"ok": False, "reason": "unknown_station", "http_status": 404}
            st_id = req_st
        elif docked and node.docked_station_id:
            st_id = str(node.docked_station_id)
        else:
            # Default to nearest public station on primary_body_id (or first public station)
            st_id = ""
            best_d = math.inf
            for cand_sid in sorted(self.catalogue.stations.keys()):
                st_obj = self.catalogue.stations[cand_sid]
                if not st_obj.public_visible or st_obj.parent_body_id != node.primary_body_id:
                    continue
                sv = self.catalogue.station_state_bci(cand_sid, t_ns)
                d_m = norm(sub(sv.position_m, node.position_m))
                if d_m < best_d:
                    best_d = d_m
                    st_id = cand_sid
            if not st_id and self.catalogue.stations:
                st_id = sorted(self.catalogue.stations.keys())[0]

        owner_id = self._ship_owner_account(sid, fallback=str(account_id))
        caller_id = str(account_id)
        is_owner_caller = caller_id == owner_id
        # Strict privacy isolation (Phase 3 · ADR-165): never leak ship owner's private wallet or personal hangar to non-owner crew/observers!
        scope_acct = owner_id if is_owner_caller else caller_id
        st_spec = self.catalogue.stations.get(st_id)
        st_fac = station_faction_id(st_id, self.catalogue)
        stand_info = self.get_account_standing(scope_acct).get(st_fac, {"points": 0, "tier": "NEUTRAL", "discount_pct": 0})
        disc_pct = int(stand_info.get("discount_pct", 0))

        hangar_by_cid: dict[str, int] = {}
        items: list[dict[str, Any]] = []
        for (s_k, o_k, cid), qty in sorted(self.hangar_storage.items()):
            if s_k == st_id and o_k == scope_acct and int(qty) > 0:
                sp = self.commodity_specs.get(cid)
                if sp is None:
                    continue
                hangar_by_cid[cid] = int(qty)
                items.append({
                    "commodity_id": cid,
                    "name": sp.name,
                    "unit": sp.unit,
                    "quantity_minor": int(qty),
                    "units": round(int(qty) / float(MINOR_PER_UNIT), 3),
                    "mass_kg": round(int(qty) * float(sp.kg_per_minor_unit), 2),
                    "pumpable": cid in PUMPABLE_TANK_COMMODITIES,
                })

        hold_by_cid = self._ship_free_hold_minor_by_cid(sid)
        ship_hold_items: list[dict[str, Any]] = []
        for cid, qty in sorted(hold_by_cid.items()):
            sp = self.commodity_specs.get(cid)
            if sp is not None and qty > 0:
                ship_hold_items.append({
                    "commodity_id": cid,
                    "name": sp.name,
                    "unit": sp.unit,
                    "quantity_minor": int(qty),
                    "units": round(int(qty) / float(MINOR_PER_UNIT), 3),
                    "mass_kg": round(int(qty) * float(sp.kg_per_minor_unit), 2),
                })

        used_kg = self._hangar_used_kg(st_id, scope_acct)
        wal_id = self.account_wallet_id(scope_acct)
        wal_minor = int(self.wallets[wal_id]["balance_minor"])

        recipes_out: list[dict[str, Any]] = []
        for rid, rspec in sorted(PLAYER_REFINERY_RECIPES.items()):
            rd = rspec.to_dict(discount_pct=disc_pct)
            has_inputs = True
            missing: dict[str, float] = {}
            for in_cid, in_u in rspec.inputs.items():
                req_m = int(round(float(in_u) * MINOR_PER_UNIT))
                avail_m = hangar_by_cid.get(in_cid, 0) + (hold_by_cid.get(in_cid, 0) if (docked and node.docked_station_id == st_id) else 0)
                if avail_m < req_m:
                    has_inputs = False
                    missing[in_cid] = round((req_m - avail_m) / float(MINOR_PER_UNIT), 2)
            rd["can_start"] = bool(docked and node.docked_station_id == st_id and has_inputs and wal_minor >= int(rd["fee_minor"]))
            rd["missing_inputs"] = missing
            recipes_out.append(rd)

        jobs_matching = [
            j for j in self.refinery_jobs.values()
            if j.station_id == st_id and j.owner_account_id == scope_acct
        ]
        jobs_matching.sort(key=lambda j: (0 if j.status == "IN_PROGRESS" else 1, -int(j.started_ns), j.job_id))
        jobs_out = [j.to_dict(now_ns=t_ns) for j in jobs_matching[:10]]
        active_job_count = sum(1 for j in jobs_matching if j.status == "IN_PROGRESS")

        return {
            "ok": True,
            "ship_id": sid,
            "owner_account_id": owner_id,
            "wallet_account_id": scope_acct,
            "personal_scope": "owner" if is_owner_caller else "caller",
            "owner_private_redacted": not is_owner_caller,
            "station_id": st_id,
            "station_name": st_spec.name if st_spec is not None else st_id,
            "docked": docked and (node.docked_station_id == st_id),
            "station_faction_id": st_fac,
            "station_faction_name": DRYDOCK_FACTION_NAMES.get(st_fac, st_fac),
            "discount_pct": disc_pct,
            "wallet_cr": round(wal_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "used_kg": round(used_kg, 2),
            "capacity_kg": round(HANGAR_CAPACITY_KG, 2),
            "free_kg": round(max(0.0, HANGAR_CAPACITY_KG - used_kg), 2),
            "ship_cargo_mass_kg": round(float(node.engineering.cargo_mass_kg), 2),
            "ship_cargo_cap_kg": round(float(node.engineering.cargo_cap_kg), 2),
            "items": items,
            "ship_hold_items": ship_hold_items,
            "recipes": recipes_out,
            "jobs": jobs_out,
            "active_job_count": active_job_count,
            "revision": int(self.hangar_revision),
        }

    def hangar_transfer(
        self,
        *,
        ship_id: str,
        action: str,
        commodity_id: str,
        amount_kg: float | None = None,
        principal_id: str,
        epoch_ns: int,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        """Transfer cargo between docked ship hold/tanks and Personal Station Hangar with exact conservation (PU-34)."""
        self._ensure_live_indexes()
        sid = str(ship_id)
        act = str(action or "").strip().lower()
        cid = str(commodity_id or "").strip()
        if act not in ("deposit", "withdraw", "pump"):
            return {"ok": False, "reason": f"invalid_hangar_action:{act}", "http_status": 400}
        if cid not in self.commodity_specs:
            return {"ok": False, "reason": f"unknown_commodity:{cid}", "http_status": 400}

        cid_k, dig, replay = self._check_idempotent_command(
            str(principal_id),
            command_id,
            {"op": "hangar_transfer", "ship_id": sid, "action": act, "commodity_id": cid, "amount_kg": amount_kg},
        )
        if replay is not None:
            return replay

        node = self.scheduler.nodes.get(sid)
        if node is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed", "http_status": 400}
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return {"ok": False, "reason": "must_be_docked", "http_status": 400}

        st_id = str(node.docked_station_id)
        owner_id = self._ship_owner_account(sid, fallback=str(principal_id))
        spec = self.commodity_specs[cid]
        kg_per = float(spec.kg_per_minor_unit)
        hkey = (st_id, owner_id, cid)

        if act == "deposit":
            avail_m = self._ship_free_hold_minor_by_cid(sid).get(cid, 0)
            if avail_m <= 0:
                return {"ok": False, "reason": "no_free_hold_cargo", "commodity_id": cid, "http_status": 400}
            free_locker_kg = max(0.0, HANGAR_CAPACITY_KG - self._hangar_used_kg(st_id, owner_id))
            max_fit_m = int(math.floor((free_locker_kg + 1e-9) / kg_per))
            if max_fit_m <= 0:
                return {"ok": False, "reason": "hangar_full", "http_status": 400}
            req_m = avail_m if amount_kg is None else max(0, int(math.floor((float(amount_kg) + 1e-9) / kg_per)))
            take_m = min(avail_m, max_fit_m, req_m)
            if take_m <= 0:
                return {"ok": False, "reason": "non_positive_amount", "http_status": 400}
            taken = self._consume_ship_free_hold_minor(sid, cid, take_m, int(epoch_ns))
            self.hangar_storage[hkey] = int(self.hangar_storage.get(hkey, 0)) + taken
            moved_kg = float(taken) * kg_per
            mv_seq = self._next_seq()
            self._record_commodity_move(
                movement_id=f"mv_hdep_{mv_seq}_{uuid.uuid4().hex[:6]}",
                commodity_id=cid,
                source_entity_id=sid,
                dest_entity_id=st_id,
                quantity_minor=taken,
                reason="HANGAR_DEPOSIT",
                epoch_ns=int(epoch_ns),
            )
            rcpt_id = f"rcpt_hdep_{mv_seq}_{uuid.uuid4().hex[:6]}"
            self.custody_receipts[rcpt_id] = {
                "receipt_id": rcpt_id,
                "kind": "HANGAR_DEPOSIT",
                "ship_id": sid,
                "station_id": st_id,
                "owner_account_id": owner_id,
                "commodity_id": cid,
                "quantity_minor": taken,
                "mass_kg": round(moved_kg, 2),
                "epoch_ns": int(epoch_ns),
            }
            self.hangar_revision += 1
            self._dirty_sql = True
            if self.on_trade_mutated is not None:
                self.on_trade_mutated(sid, True)
            out = {
                "ok": True,
                "action": "deposit",
                "ship_id": sid,
                "station_id": st_id,
                "commodity_id": cid,
                "quantity_minor": taken,
                "moved_kg": round(moved_kg, 2),
                "hangar_used_kg": round(self._hangar_used_kg(st_id, owner_id), 2),
                "ship_cargo_mass_kg": round(float(node.engineering.cargo_mass_kg), 2),
                "receipt_id": rcpt_id,
            }
            self._store_command_result(str(principal_id), cid_k, dig, out)
            return out

        if act == "withdraw":
            stored_m = int(self.hangar_storage.get(hkey, 0))
            if stored_m <= 0:
                return {"ok": False, "reason": "not_in_hangar", "commodity_id": cid, "http_status": 400}
            cur_mass = self.recompute_ship_cargo_mass(sid)
            free_hold_kg = max(0.0, float(node.engineering.cargo_cap_kg) - cur_mass)
            max_fit_m = int(math.floor((free_hold_kg + 1e-9) / kg_per))
            if max_fit_m <= 0:
                return {"ok": False, "reason": "cargo_hold_full", "http_status": 400}
            req_m = stored_m if amount_kg is None else max(0, int(math.floor((float(amount_kg) + 1e-9) / kg_per)))
            take_m = min(stored_m, max_fit_m, req_m)
            if take_m <= 0:
                return {"ok": False, "reason": "non_positive_amount", "http_status": 400}
            new_stored = stored_m - take_m
            if new_stored > 0:
                self.hangar_storage[hkey] = new_stored
            else:
                self.hangar_storage.pop(hkey, None)
            target_lot: CargoLot | None = None
            for lot in self._live_lots.values():
                if (
                    lot.status == "HOLD"
                    and lot.custodian_entity_id == sid
                    and lot.commodity_id == cid
                    and lot.owner_account_id == owner_id
                    and lot.contract_id is None
                ):
                    target_lot = lot
                    break
            if target_lot is not None:
                target_lot.quantity_minor += take_m
                target_lot.updated_ns = int(epoch_ns)
                lot_id = target_lot.lot_id
            else:
                lot_id = f"lot_hwd_{self._next_seq()}_{uuid.uuid4().hex[:6]}"
                new_lot = CargoLot(
                    lot_id=lot_id,
                    commodity_id=cid,
                    quantity_minor=take_m,
                    custodian_entity_id=sid,
                    owner_account_id=owner_id,
                    contract_id=None,
                    status="HOLD",
                    wreck_id=None,
                    created_ns=int(epoch_ns),
                    updated_ns=int(epoch_ns),
                )
                self.cargo_lots[lot_id] = new_lot
                self._live_lots[lot_id] = new_lot
            moved_kg = float(take_m) * kg_per
            new_mass = self.recompute_ship_cargo_mass(sid)
            mv_seq = self._next_seq()
            self._record_commodity_move(
                movement_id=f"mv_hwd_{mv_seq}_{uuid.uuid4().hex[:6]}",
                commodity_id=cid,
                source_entity_id=st_id,
                dest_entity_id=sid,
                quantity_minor=take_m,
                reason="HANGAR_WITHDRAW",
                epoch_ns=int(epoch_ns),
            )
            rcpt_id = f"rcpt_hwd_{mv_seq}_{uuid.uuid4().hex[:6]}"
            self.custody_receipts[rcpt_id] = {
                "receipt_id": rcpt_id,
                "kind": "HANGAR_WITHDRAW",
                "ship_id": sid,
                "station_id": st_id,
                "owner_account_id": owner_id,
                "commodity_id": cid,
                "quantity_minor": take_m,
                "mass_kg": round(moved_kg, 2),
                "lot_id": lot_id,
                "epoch_ns": int(epoch_ns),
            }
            self.hangar_revision += 1
            self._dirty_sql = True
            if self.on_trade_mutated is not None:
                self.on_trade_mutated(sid, True)
            out = {
                "ok": True,
                "action": "withdraw",
                "ship_id": sid,
                "station_id": st_id,
                "commodity_id": cid,
                "quantity_minor": take_m,
                "moved_kg": round(moved_kg, 2),
                "lot_id": lot_id,
                "hangar_used_kg": round(self._hangar_used_kg(st_id, owner_id), 2),
                "ship_cargo_mass_kg": round(new_mass, 2),
                "receipt_id": rcpt_id,
            }
            self._store_command_result(str(principal_id), cid_k, dig, out)
            return out

        # act == "pump": pump self-refined propellant/O2 from personal hangar directly into docked ship tanks (0 Cr!)
        if cid not in PUMPABLE_TANK_COMMODITIES:
            return {"ok": False, "reason": "commodity_not_pumpable", "commodity_id": cid, "http_status": 400}
        stored_m = int(self.hangar_storage.get(hkey, 0))
        if stored_m <= 0:
            return {"ok": False, "reason": "not_in_hangar", "commodity_id": cid, "http_status": 400}
        if cid == "main_fuel_kg":
            cur_val, cap_val = float(node.engineering.main_fuel_kg), float(node.engineering.main_fuel_cap_kg)
        elif cid == "rcs_fuel_kg":
            cur_val, cap_val = float(node.engineering.rcs_fuel_kg), float(node.engineering.rcs_fuel_cap_kg)
        else:
            cur_val, cap_val = float(node.engineering.o2_kg), float(node.engineering.o2_cap_kg)
        headroom_kg = max(0.0, cap_val - cur_val)
        if headroom_kg <= 1e-3:
            return {"ok": False, "reason": "tank_full", "commodity_id": cid, "http_status": 400}
        max_tank_m = int(math.floor((headroom_kg + 1e-9) / kg_per))
        req_m = stored_m if amount_kg is None else max(0, int(math.floor((float(amount_kg) + 1e-9) / kg_per)))
        take_m = min(stored_m, max_tank_m, req_m)
        if take_m <= 0:
            return {"ok": False, "reason": "non_positive_amount", "http_status": 400}
        new_stored = stored_m - take_m
        if new_stored > 0:
            self.hangar_storage[hkey] = new_stored
        else:
            self.hangar_storage.pop(hkey, None)
        moved_kg = float(take_m) * kg_per
        if cid == "main_fuel_kg":
            node.engineering.main_fuel_kg = min(cap_val, cur_val + moved_kg)
        elif cid == "rcs_fuel_kg":
            node.engineering.rcs_fuel_kg = min(cap_val, cur_val + moved_kg)
        else:
            node.engineering.o2_kg = min(cap_val, cur_val + moved_kg)
            node.engineering.life_support_depleted = False
        self.service_consumed_minor[cid] = int(self.service_consumed_minor.get(cid, 0)) + take_m
        mv_seq = self._next_seq()
        self._record_commodity_move(
            movement_id=f"mv_hpump_{mv_seq}_{uuid.uuid4().hex[:6]}",
            commodity_id=cid,
            source_entity_id=st_id,
            dest_entity_id=sid,
            quantity_minor=take_m,
            reason="HANGAR_TANK_PUMP",
            epoch_ns=int(epoch_ns),
        )
        rcpt_id = f"rcpt_hpump_{mv_seq}_{uuid.uuid4().hex[:6]}"
        self.custody_receipts[rcpt_id] = {
            "receipt_id": rcpt_id,
            "kind": "HANGAR_TANK_PUMP",
            "ship_id": sid,
            "station_id": st_id,
            "owner_account_id": owner_id,
            "commodity_id": cid,
            "quantity_minor": take_m,
            "mass_kg": round(moved_kg, 2),
            "epoch_ns": int(epoch_ns),
        }
        self.hangar_revision += 1
        self._dirty_sql = True
        if self.on_trade_mutated is not None:
            self.on_trade_mutated(sid, True)
        out = {
            "ok": True,
            "action": "pump",
            "ship_id": sid,
            "station_id": st_id,
            "commodity_id": cid,
            "quantity_minor": take_m,
            "moved_kg": round(moved_kg, 2),
            "hangar_used_kg": round(self._hangar_used_kg(st_id, owner_id), 2),
            "main_fuel_kg": round(float(node.engineering.main_fuel_kg), 2),
            "rcs_fuel_kg": round(float(node.engineering.rcs_fuel_kg), 2),
            "o2_kg": round(float(node.engineering.o2_kg), 2),
            "receipt_id": rcpt_id,
        }
        self._store_command_result(str(principal_id), cid_k, dig, out)
        return out

    def start_refinery_job(
        self,
        *,
        ship_id: str,
        recipe_id: str,
        batches: int = 1,
        principal_id: str,
        epoch_ns: int,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        """Submit a conserved player refinery work order at a docked station (PU-34, ADR-122)."""
        self._ensure_live_indexes()
        sid = str(ship_id)
        rid = str(recipe_id or "").strip().lower()
        if rid not in PLAYER_REFINERY_RECIPES:
            return {"ok": False, "reason": f"unknown_recipe:{rid}", "http_status": 400}
        try:
            n_batches = int(batches)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "invalid_batches", "http_status": 400}
        if n_batches < 1 or n_batches > MAX_REFINERY_BATCHES:
            return {"ok": False, "reason": "invalid_batches", "max_batches": MAX_REFINERY_BATCHES, "http_status": 400}

        cid_k, dig, replay = self._check_idempotent_command(
            str(principal_id),
            command_id,
            {"op": "refinery_start", "ship_id": sid, "recipe_id": rid, "batches": n_batches},
        )
        if replay is not None:
            return replay

        node = self.scheduler.nodes.get(sid)
        if node is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed", "http_status": 400}
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return {"ok": False, "reason": "must_be_docked", "http_status": 400}

        st_id = str(node.docked_station_id)
        owner_id = self._ship_owner_account(sid, fallback=str(principal_id))
        rspec = PLAYER_REFINERY_RECIPES[rid]
        st_fac = station_faction_id(st_id, self.catalogue)
        stand_info = self.get_account_standing(owner_id).get(st_fac, {"discount_pct": 0})
        disc_pct = int(stand_info.get("discount_pct", 0))
        fee_minor = int(round(rspec.base_fee_minor * n_batches * (100 - disc_pct) / 100.0))

        # Verify feedstocks across Personal Hangar + free docked ship HOLD
        hold_by_cid = self._ship_free_hold_minor_by_cid(sid)
        inputs_minor: dict[str, int] = {}
        from_hangar_plan: dict[str, int] = {}
        from_ship_plan: dict[str, int] = {}
        missing: dict[str, float] = {}
        for in_cid, in_u in sorted(rspec.inputs.items()):
            req_m = int(round(float(in_u) * n_batches * MINOR_PER_UNIT))
            inputs_minor[in_cid] = req_m
            h_avail = int(self.hangar_storage.get((st_id, owner_id, in_cid), 0))
            s_avail = int(hold_by_cid.get(in_cid, 0))
            if h_avail + s_avail < req_m:
                missing[in_cid] = round((req_m - (h_avail + s_avail)) / float(MINOR_PER_UNIT), 2)
            else:
                take_h = min(h_avail, req_m)
                from_hangar_plan[in_cid] = take_h
                from_ship_plan[in_cid] = req_m - take_h
        if missing:
            return {"ok": False, "reason": "insufficient_feedstock", "missing": missing, "http_status": 400}

        outputs_minor: dict[str, int] = {
            out_cid: int(round(float(out_u) * n_batches * MINOR_PER_UNIT))
            for out_cid, out_u in sorted(rspec.outputs.items())
        }
        out_mass_kg = sum(
            float(qty) * float(self.commodity_specs[c].kg_per_minor_unit)
            for c, qty in outputs_minor.items()
        )
        hangar_in_mass_kg = sum(
            float(qty) * float(self.commodity_specs[c].kg_per_minor_unit)
            for c, qty in from_hangar_plan.items()
        )
        projected_hangar_kg = self._hangar_used_kg(st_id, owner_id) - hangar_in_mass_kg + out_mass_kg
        if projected_hangar_kg > HANGAR_CAPACITY_KG + 1e-6:
            return {
                "ok": False,
                "reason": "hangar_full",
                "projected_kg": round(projected_hangar_kg, 2),
                "capacity_kg": HANGAR_CAPACITY_KG,
                "http_status": 400,
            }

        buyer_wid = self.account_wallet_id(owner_id)
        st_wid = f"wallet_station_{st_id}"
        self.ensure_wallet(st_wid, owner_entity_id=st_id, initial_minor=50_000_000)
        if int(self.wallets[buyer_wid]["balance_minor"]) < fee_minor:
            return {
                "ok": False,
                "reason": "insufficient_funds",
                "required_cr": round(fee_minor / 100.0, 2),
                "available_cr": round(int(self.wallets[buyer_wid]["balance_minor"]) / 100.0, 2),
                "http_status": 400,
            }

        # Atomically settle zero-sum fee and lock feedstocks into IN_PROGRESS RefineryJob
        job_id = f"ref_{self._next_seq()}_{uuid.uuid4().hex[:6]}"
        if fee_minor > 0:
            self._transfer_money(
                settlement_ref=f"ref_fee_{job_id}",
                debit_wallet_id=buyer_wid,
                credit_wallet_id=st_wid,
                amount_minor=fee_minor,
                reason=f"REFINERY_PROCESSING_FEE:{rid}",
                epoch_ns=int(epoch_ns),
            )
        for in_cid, take_h in from_hangar_plan.items():
            if take_h > 0:
                hkey = (st_id, owner_id, in_cid)
                rem_h = int(self.hangar_storage.get(hkey, 0)) - take_h
                if rem_h > 0:
                    self.hangar_storage[hkey] = rem_h
                else:
                    self.hangar_storage.pop(hkey, None)
        for in_cid, take_s in from_ship_plan.items():
            if take_s > 0:
                self._consume_ship_free_hold_minor(sid, in_cid, take_s, int(epoch_ns))

        dur_ns = int(round(float(rspec.duration_s) * n_batches * NS_PER_SECOND))
        job = RefineryJob(
            job_id=job_id,
            station_id=st_id,
            owner_account_id=owner_id,
            submitted_by=str(principal_id),
            ship_id=sid,
            recipe_id=rid,
            batches=n_batches,
            inputs_minor=inputs_minor,
            outputs_minor=outputs_minor,
            fee_minor=fee_minor,
            started_ns=int(epoch_ns),
            complete_ns=int(epoch_ns) + dur_ns,
            status="IN_PROGRESS",
            command_id=command_id,
        )
        self.refinery_jobs[job_id] = job
        self._live_refinery_jobs[job_id] = job
        self.hangar_revision += 1
        self._dirty_sql = True
        if self.on_trade_mutated is not None:
            self.on_trade_mutated(sid, True)
        out = {
            "ok": True,
            "job": job.to_dict(now_ns=int(epoch_ns)),
            "fee_cr": round(fee_minor / 100.0, 2),
            "discount_pct": disc_pct,
            "wallet_cr": round(int(self.wallets[buyer_wid]["balance_minor"]) / 100.0, 2),
            "ship_cargo_mass_kg": round(float(node.engineering.cargo_mass_kg), 2),
        }
        self._store_command_result(str(principal_id), cid_k, dig, out)
        return out

    def cancel_refinery_job(
        self,
        *,
        ship_id: str,
        job_id: str,
        principal_id: str,
        epoch_ns: int,
    ) -> dict[str, Any]:
        """Cancel an IN_PROGRESS refinery work order and return 100% of inputs to the station hangar (PU-34)."""
        self._ensure_live_indexes()
        jid = str(job_id or "").strip()
        job = self.refinery_jobs.get(jid)
        if job is None:
            return {"ok": False, "reason": "unknown_refinery_job", "http_status": 404}
        owner_id = self._ship_owner_account(str(ship_id), fallback=str(principal_id))
        if job.owner_account_id != owner_id:
            return {"ok": False, "reason": "forbidden_job_owner", "http_status": 403}
        if job.status != "IN_PROGRESS":
            return {"ok": False, "reason": "job_not_in_progress", "status": job.status, "http_status": 409}
        for cid, qty in sorted(job.inputs_minor.items()):
            hkey = (job.station_id, job.owner_account_id, cid)
            self.hangar_storage[hkey] = int(self.hangar_storage.get(hkey, 0)) + int(qty)
        job.status = "CANCELLED"
        self._live_refinery_jobs.pop(jid, None)
        self.hangar_revision += 1
        self._dirty_sql = True
        if self.on_trade_mutated is not None:
            self.on_trade_mutated(str(ship_id), True)
        return {
            "ok": True,
            "job_id": jid,
            "status": "CANCELLED",
            "returned_inputs_minor": dict(job.inputs_minor),
            "hangar_used_kg": round(self._hangar_used_kg(job.station_id, job.owner_account_id), 2),
        }

    def transfer_account_credits(
        self,
        *,
        from_account_id: str,
        to_account_id: str,
        amount_cr: float,
        memo: str = "",
        epoch_ns: int,
        command_id: str | None = None,
        auth: Any | None = None,
    ) -> dict[str, Any]:
        """Zero-sum idempotent player-to-player / crew credit transfer with immutable CREW_PAYMENT receipt (PU-35)."""
        src = str(from_account_id or "").strip()
        dst = str(to_account_id or "").strip()
        if not src or not dst:
            return {"ok": False, "reason": "missing_account_id", "http_status": 400}
        if src == dst:
            return {"ok": False, "reason": "cannot_pay_self", "http_status": 400}
        if auth is not None and auth.get_account(dst) is None:
            return {"ok": False, "reason": "unknown_recipient", "http_status": 404}
        try:
            amt_f = float(amount_cr)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "invalid_amount", "http_status": 400}
        if not math.isfinite(amt_f) or amt_f < 1.0:
            return {"ok": False, "reason": "non_positive_amount", "http_status": 400}
        amt_minor = int(round(amt_f * float(CURRENCY_MINOR_PER_CR)))
        clean_memo = str(memo or "").strip()[:120]

        cid_k, dig, replay = self._check_idempotent_command(
            src,
            command_id,
            {"op": "crew_payment", "from": src, "to": dst, "amount_minor": amt_minor, "memo": clean_memo},
        )
        if replay is not None:
            return replay

        src_wid = self.account_wallet_id(src)
        dst_wid = self.account_wallet_id(dst)
        avail_minor = int(self.wallets[src_wid]["balance_minor"])
        if avail_minor < amt_minor:
            return {
                "ok": False,
                "reason": "insufficient_funds",
                "required_cr": round(amt_minor / float(CURRENCY_MINOR_PER_CR), 2),
                "available_cr": round(avail_minor / float(CURRENCY_MINOR_PER_CR), 2),
                "http_status": 400,
            }

        seq = self._next_seq()
        sref = f"pay_{seq}_{uuid.uuid4().hex[:6]}"
        ok_m, err_m = self._transfer_money(
            debit_wallet_id=src_wid,
            credit_wallet_id=dst_wid,
            amount_minor=amt_minor,
            settlement_ref=sref,
            reason="CREW_PAYMENT",
            epoch_ns=int(epoch_ns),
        )
        if not ok_m:
            return {"ok": False, "reason": str(err_m or "transfer_failed"), "http_status": 400}

        rcpt_id = f"rcpt_pay_{seq}_{uuid.uuid4().hex[:6]}"
        self.custody_receipts[rcpt_id] = {
            "receipt_id": rcpt_id,
            "kind": "CREW_PAYMENT",
            "from_account_id": src,
            "to_account_id": dst,
            "owner_account_id": src,
            "amount_minor": amt_minor,
            "amount_cr": round(amt_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "memo": clean_memo,
            "settlement_ref": sref,
            "epoch_ns": int(epoch_ns),
        }
        self._dirty_sql = True
        out = {
            "ok": True,
            "receipt_id": rcpt_id,
            "settlement_ref": sref,
            "from_account_id": src,
            "to_account_id": dst,
            "amount_minor": amt_minor,
            "amount_cr": round(amt_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "memo": clean_memo,
            "sender_wallet_cr": round(int(self.wallets[src_wid]["balance_minor"]) / float(CURRENCY_MINOR_PER_CR), 2),
            "recipient_wallet_cr": round(int(self.wallets[dst_wid]["balance_minor"]) / float(CURRENCY_MINOR_PER_CR), 2),
        }
        self._store_command_result(src, cid_k, dig, out)
        return out

    def set_station_reserve_minor(self, station_id: str, extraction_source: str, quantity_minor: int) -> None:
        """Adjust finite local extraction reserve cleanly while keeping baseline reserve conservation exact."""
        key = (str(station_id), str(extraction_source))
        new_q = max(0, int(quantity_minor))
        old_q = int(self.station_reserves.get(key, 0))
        self.station_reserves[key] = new_q
        self.baseline_station_reserves_minor[key] = max(
            0, int(self.baseline_station_reserves_minor.get(key, old_q)) + (new_q - old_q)
        )
        self.reserve_extracted_minor.setdefault(key, 0)
        self._dirty_sql = True

    def station_industry_status(self, station_id: str) -> dict[str, Any]:
        """Return authoritative living-industry status, service availability, and finite reserves for `station_id`."""
        sid = str(station_id)
        prof = self._station_supply_profile(sid)
        blocked_inputs = sorted(self._blocked_recipe_inputs.get(sid, set()))
        runtime_by_rid = {
            str(r.get("recipe_id", "")): r
            for r in self._station_recipe_runtime.get(sid, ())
            if isinstance(r, dict)
        }
        recipes_out: list[dict[str, Any]] = []
        reserves_out: list[dict[str, Any]] = []
        seen_res: set[str] = set()
        if prof is not None:
            for r in prof.recipes:
                rt = runtime_by_rid.get(r.recipe_id, {})
                missing_now = [
                    cid for cid, req_u in sorted(r.inputs.items())
                    if self.available_stock_minor(sid, cid) < int(round(float(req_u) * MINOR_PER_UNIT))
                ]
                ext_src = str(r.extraction_source or "").strip()
                res_rem_m = int(self.station_reserves.get((sid, ext_src), 0)) if ext_src else 0
                res_base_m = int(self.baseline_station_reserves_minor.get((sid, ext_src), res_rem_m)) if ext_src else 0
                ext_req_m = int(round(float(r.extraction_mass_kg or 0.0) * MINOR_PER_UNIT))
                status = str(rt.get("last_status", "")).upper()
                if ext_src and ext_req_m > 0 and res_rem_m < ext_req_m:
                    status = "BLOCKED_RESERVE"
                elif missing_now:
                    status = "BLOCKED_INPUT"
                elif not status or status == "READY":
                    status = "RUNNING" if int(rt.get("runs_completed", 0)) > 0 else "READY"
                bonuses = self.recipe_efficiency_bonus_minor(sid, r.recipe_id)
                eff_outputs = {
                    cid: round(float(val) + bonuses.get(cid, 0) / float(MINOR_PER_UNIT), 3)
                    for cid, val in sorted(r.outputs.items())
                }
                recipes_out.append({
                    "recipe_id": r.recipe_id,
                    "status": status,
                    "cycle_hours": float(r.cycle_hours),
                    "inputs": {k: float(v) for k, v in sorted(r.inputs.items())},
                    "outputs": eff_outputs,
                    "missing_inputs": missing_now,
                    "runs_completed": int(rt.get("runs_completed", 0)),
                    "runs_blocked_input": int(rt.get("runs_blocked_input", 0)),
                    "runs_blocked_cap": int(rt.get("runs_blocked_cap", 0)),
                    "runs_blocked_reserve": int(rt.get("runs_blocked_reserve", 0)),
                    "extraction_source": ext_src,
                    "reserve_remaining_kg": round(res_rem_m / float(MINOR_PER_UNIT), 1) if ext_src else None,
                })
                if ext_src and ext_src not in seen_res:
                    seen_res.add(ext_src)
                    reserves_out.append({
                        "source": ext_src,
                        "remaining_kg": round(res_rem_m / float(MINOR_PER_UNIT), 1),
                        "baseline_kg": round(res_base_m / float(MINOR_PER_UNIT), 1),
                        "pct_remaining": round(100.0 * res_rem_m / float(max(1, res_base_m)), 1),
                    })
        # Also report any manually added/depleted reserve keys at this station
        for (r_sid, r_src), r_rem_m in sorted(self.station_reserves.items()):
            if r_sid == sid and r_src not in seen_res:
                seen_res.add(r_src)
                r_base_m = int(self.baseline_station_reserves_minor.get((r_sid, r_src), r_rem_m))
                reserves_out.append({
                    "source": r_src,
                    "remaining_kg": round(r_rem_m / float(MINOR_PER_UNIT), 1),
                    "baseline_kg": round(r_base_m / float(MINOR_PER_UNIT), 1),
                    "pct_remaining": round(100.0 * r_rem_m / float(max(1, r_base_m)), 1),
                })

        def _svc_entry(comm: str, min_m: int, halted_reason: str) -> dict[str, Any]:
            avail_m = self.available_stock_minor(sid, comm)
            ok_s = avail_m >= min_m
            return {
                "status": "ONLINE" if ok_s else "HALTED",
                "available_units": round(avail_m / float(MINOR_PER_UNIT), 2),
                "reason": "" if ok_s else halted_reason,
            }

        service_availability = {
            "refuel_main": _svc_entry("main_fuel_kg", 1_000, "No reaction propellant in depot tanks"),
            "refuel_rcs": _svc_entry("rcs_fuel_kg", 1_000, "No RCS monopropellant in depot tanks"),
            "resupply_o2": _svc_entry("o2_kg", 1_000, "No breathable oxygen reserve available"),
            "repair_hull": _svc_entry("repair_units", 500, "No structural repair modules in stock"),
            "drydock_refit": _svc_entry("machine_parts_kg", 10_000, "Insufficient drive & reactor spares for drydock work"),
        }
        halted_services = [k for k, v in service_availability.items() if v["status"] != "ONLINE"]
        halted_recipes = [r["recipe_id"] for r in recipes_out if r["status"].startswith("BLOCKED")]
        upcoming = [
            {
                "project_id": p.project_id,
                "title": p.title,
                "status": "PLANNED",
                "prerequisite_project_id": p.prerequisite_project_id,
            }
            for p in self._station_projects.values()
            if p.station_id == sid and not self._project_is_unlocked(p)
        ]
        return {
            "station_id": sid,
            "region_id": str(prof.region_id) if prof is not None else "",
            "region_role": str(prof.region_role) if prof is not None else "",
            "economic_role": str(prof.economic_role) if prof is not None else "",
            "produces": list(prof.produces) if prof is not None else [],
            "consumes": list(prof.consumes) if prof is not None else [],
            "blocked_inputs": blocked_inputs,
            "halted_recipes": halted_recipes,
            "halted_services": halted_services,
            "service_availability": service_availability,
            "fusion_pellets_availability": _svc_entry("he3_kg", 100, "No D-He3 fusion pellets stocked at this depot"),
            "recipes": recipes_out,
            "reserves": reserves_out,
            "upcoming_projects": upcoming,
        }

    # --- Backward-Compatible StationServiceLedger API (PU-07/PU-08) ---
    def station_services(self, station_id: str) -> dict[str, Any]:
        sid = str(station_id)
        if sid not in self.catalogue.stations and (sid, "main_fuel_kg") not in self.inventory:
            return {"ok": False, "reason": "unknown_station"}
        stock: dict[str, float] = {}
        for (eid, cid), slot in sorted(self.inventory.items()):
            if eid == sid:
                stock[cid] = round(slot.quantity_minor / float(MINOR_PER_UNIT), 6)
        out: dict[str, Any] = {"ok": True, "station_id": sid, "stock": stock}
        if sid in self.catalogue.stations:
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
            ind = self.station_industry_status(sid)
            out["region_role"] = ind["region_role"]
            out["economic_role"] = ind["economic_role"]
            out["service_availability"] = ind["service_availability"]
            out["industry_status"] = ind
            projects = self._station_project_notice(sid)
            if projects:
                out["station_projects"] = projects
            out.setdefault("service_rates", {})["cargo_kg_s"] = (
                self._station_rate_minor_s(sid, "cargo_kg_s", 25.0) / MINOR_PER_UNIT
            )
            out["service_rates"]["refuel_main"] = (
                self._station_rate_minor_s(sid, "refuel_main", 20.0) / MINOR_PER_UNIT
            )
            disc_pct = self._station_propellant_discount_pct(sid)
            if disc_pct > 0.0:
                out["propellant_service_discount_pct"] = disc_pct
            from .sol_hubs import build_hub_bulletin
            bulletin = build_hub_bulletin(self, sid, world=getattr(self, "_world_ref", None))
            if bulletin.get("ok"):
                out["hub_bulletin"] = bulletin
                out["hub_visual"] = bulletin["visual_profile"]
        return out

    def station_market(self, station_id: str, *, now_ns: int | None = None) -> dict[str, Any]:
        sid = str(station_id)
        st = self.catalogue.stations.get(sid)
        if st is None or not st.public_visible:
            return {"ok": False, "reason": "unknown_station"}
        t_ns = self._current_epoch_ns(now_ns)
        has_surv_def, surv_def_comms = self.station_has_survival_deficit(sid)
        berth_q = self.station_berth_queue(sid, epoch_ns=t_ns)
        rows: list[dict[str, Any]] = []
        for cid, spec in sorted(self.commodity_specs.items()):
            slot = self.inventory.get((sid, cid))
            qty = slot.quantity_minor if slot else 0
            cap = slot.capacity_minor if slot else spec.default_station_cap_minor
            avail = self.available_stock_minor(sid, cid)
            free_cap = self.available_capacity_minor(sid, cid)
            p_info = self.explain_station_price(sid, cid, now_ns=t_ns)
            rows.append({
                "commodity_id": cid,
                "name": spec.name,
                "unit": spec.unit,
                "grade": str(spec.grade),
                "demand_tier": str(spec.demand_tier),
                "handling_profile": str(spec.handling_profile),
                "volume_m3_per_unit": float(spec.volume_m3_per_unit),
                "lot_size_units": float(spec.lot_size_units),
                "is_propellant": bool(spec.is_propellant),
                "description": str(spec.description),
                "stock_minor": qty,
                "available_minor": avail,
                "available_units": round(avail / float(MINOR_PER_UNIT), 3),
                "stock_pct_of_target": p_info["stock_pct_of_target"],
                "capacity_minor": cap,
                "free_capacity_minor": free_cap,
                "buy_price_minor": int(p_info["buy_price_minor"]),
                "sell_price_minor": int(p_info["sell_price_minor"]),
                "spread_minor": int(p_info["spread_minor"]),
                "optional_deferred": bool(p_info["optional_deferred"]),
                "arrival_cooling_pct": float(p_info["arrival_cooling_pct"]),
                "price_drivers": list(p_info["price_drivers"]),
                "trade_mode": "MERCHANT_SPECULATION",
            })
        ind = self.station_industry_status(sid)
        return {
            "ok": True,
            "station_id": sid,
            "name": st.name,
            "parent_body_id": st.parent_body_id,
            "region_role": ind["region_role"],
            "economic_role": ind["economic_role"],
            "station_wallet_minor": int(self.wallets.get(f"wallet_station_{sid}", {}).get("balance_minor", 0)),
            "survival_deficit_active": bool(has_surv_def),
            "survival_deficit_commodities": surv_def_comms,
            "deferred_optional_demand": bool(has_surv_def),
            "berth_queue": berth_q,
            "station_projects": self._station_project_notice(sid),
            "industry_status": ind,
            "trade_mode_note": MERCHANT_SPECULATION_NOTE,
            "commodities": rows,
        }

    def build_sol_market_intelligence(
        self,
        *,
        body_id: str | None = None,
        commodity_id: str | None = None,
        max_routes: int = 16,
        active_crises: list[dict[str, Any]] | None = None,
        now_ns: int | None = None,
    ) -> dict[str, Any]:
        """Authoritative read-only Sol Market Ticker & Conserved Arbitrage Board (PU-37, A21 public-station safe)."""
        t_ns = self._current_epoch_ns(now_ns)
        filt_body = str(body_id or "").strip().lower()
        filt_comm = str(commodity_id or "").strip()
        lim = max(1, min(40, int(max_routes)))

        crisis_targets: set[tuple[str, str]] = set()
        for cr in (active_crises or ()):
            if isinstance(cr, dict) and str(cr.get("status", "")).upper() == "ACTIVE":
                st_c = str(cr.get("station_id") or "")
                cm_c = str(cr.get("commodity_id") or "")
                if st_c and cm_c:
                    crisis_targets.add((st_c, cm_c))

        pub_stations = sorted(
            (st for st in self.catalogue.stations.values() if st.public_visible),
            key=lambda s: str(s.station_id),
        )
        comm_keys = [filt_comm] if (filt_comm and filt_comm in self.commodity_specs) else sorted(self.commodity_specs.keys())

        # Collect live prices, stocks & shortages across public stations
        quotes_by_comm: dict[str, list[dict[str, Any]]] = {cid: [] for cid in comm_keys}
        shortages: list[dict[str, Any]] = []
        for st in pub_stations:
            sid = str(st.station_id)
            p_body = str(st.parent_body_id)
            has_def, def_comms = self.station_has_survival_deficit(sid)
            st_wal_m = int(self.wallets.get(f"wallet_station_{sid}", {}).get("balance_minor", 0))
            for cid in comm_keys:
                spec = self.commodity_specs[cid]
                slot = self.inventory.get((sid, cid))
                qty_m = int(slot.quantity_minor) if slot is not None else 0
                cap_m = int(slot.capacity_minor) if slot is not None else int(spec.default_station_cap_minor)
                avail_m = int(self.available_stock_minor(sid, cid))
                free_cap_m = int(self.available_capacity_minor(sid, cid))
                buy_m, sell_m = self._price_pair_minor_fast(sid, cid, now_ns=t_ns)
                is_crisis = (sid, cid) in crisis_targets
                ratio = float(qty_m) / float(max(1, cap_m))
                entry = {
                    "station_id": sid,
                    "station_name": str(st.name),
                    "body_id": p_body,
                    "commodity_id": cid,
                    "commodity_name": str(spec.name),
                    "available_kg": round(avail_m * float(spec.kg_per_minor_unit), 1),
                    "free_cap_kg": round(free_cap_m * float(spec.kg_per_minor_unit), 1),
                    "stock_pct": round(ratio * 100.0, 1),
                    "buy_price_minor": int(buy_m),
                    "sell_price_minor": int(sell_m),
                    "station_wallet_minor": st_wal_m,
                    "crisis_demand": is_crisis,
                }
                quotes_by_comm[cid].append(entry)
                if (is_crisis or (has_def and cid in def_comms) or ratio < 0.18) and free_cap_m >= 10 * MINOR_PER_UNIT:
                    if not filt_body or p_body.lower() == filt_body:
                        shortages.append({
                            "station_id": sid,
                            "station_name": str(st.name),
                            "body_id": p_body,
                            "commodity_id": cid,
                            "commodity_name": str(spec.name),
                            "stock_pct": round(ratio * 100.0, 1),
                            "sell_cr_per_unit": round(sell_m / float(CURRENCY_MINOR_PER_CR), 2),
                            "free_cap_kg": round(free_cap_m * float(spec.kg_per_minor_unit), 1),
                            "crisis_active": is_crisis,
                            "survival_deficit": bool(has_def and cid in def_comms),
                        })

        routes: list[dict[str, Any]] = []
        for cid, qlist in quotes_by_comm.items():
            # Pick top cheapest sellers & top highest buyers per commodity to keep scan O(S log S)
            sellers = [q for q in qlist if q["available_kg"] >= 10.0 and q["buy_price_minor"] > 0]
            buyers = [q for q in qlist if q["free_cap_kg"] >= 10.0 and q["station_wallet_minor"] >= 10_000]
            if not sellers or not buyers:
                continue
            sellers.sort(key=lambda x: (x["buy_price_minor"], x["station_id"]))
            buyers.sort(key=lambda x: (-1 if x["crisis_demand"] else 0, -x["sell_price_minor"], x["station_id"]))
            for src in sellers[:10]:
                for dst in buyers[:10]:
                    if src["station_id"] == dst["station_id"]:
                        continue
                    if filt_body and src["body_id"].lower() != filt_body and dst["body_id"].lower() != filt_body:
                        continue
                    margin_m = int(dst["sell_price_minor"]) - int(src["buy_price_minor"])
                    if margin_m <= 0 and not dst["crisis_demand"]:
                        continue
                    lot_kg = min(100.0, float(src["available_kg"]), float(dst["free_cap_kg"]))
                    est_profit_cr = round((margin_m * (lot_kg / max(1e-6, float(self.commodity_specs[cid].kg_per_minor_unit) * MINOR_PER_UNIT))) / float(CURRENCY_MINOR_PER_CR), 2)
                    routes.append({
                        "source_station_id": src["station_id"],
                        "source_name": src["station_name"],
                        "source_body_id": src["body_id"],
                        "dest_station_id": dst["station_id"],
                        "dest_name": dst["station_name"],
                        "dest_body_id": dst["body_id"],
                        "same_body": bool(src["body_id"] == dst["body_id"]),
                        "commodity_id": cid,
                        "commodity_name": src["commodity_name"],
                        "available_kg": src["available_kg"],
                        "dest_free_cap_kg": dst["free_cap_kg"],
                        "buy_cr_per_unit": round(src["buy_price_minor"] / float(CURRENCY_MINOR_PER_CR), 2),
                        "sell_cr_per_unit": round(dst["sell_price_minor"] / float(CURRENCY_MINOR_PER_CR), 2),
                        "margin_cr_per_unit": round(margin_m / float(CURRENCY_MINOR_PER_CR), 2),
                        "est_100kg_profit_cr": est_profit_cr,
                        "crisis_boost": bool(dst["crisis_demand"]),
                    })

        routes.sort(
            key=lambda r: (
                -1 if r["crisis_boost"] else 0,
                -float(r["est_100kg_profit_cr"]),
                -1 if r["same_body"] else 0,
                r["source_station_id"],
                r["dest_station_id"],
            )
        )
        shortages.sort(key=lambda s: (-1 if s["crisis_active"] else 0, -1 if s["survival_deficit"] else 0, s["stock_pct"], s["station_id"]))
        return {
            "ok": True,
            "stations_scanned": len(pub_stations),
            "body_filter": filt_body or None,
            "commodity_filter": filt_comm or None,
            "shortages": shortages[:12],
            "arbitrage_routes": routes[:lim],
        }

    def ship_cargo_snapshot(self, ship_id: str, account_id: str | None = None) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        self.recompute_ship_cargo_mass(str(ship_id))
        lots = [
            l.to_dict() for l in sorted(self.cargo_lots.values(), key=lambda x: x.lot_id)
            if l.custodian_entity_id == str(ship_id) and (l.quantity_minor > 0 or l.status in ("HOLD", "LOST"))
        ]
        jobs = [j.to_dict() for j in sorted(self.transfer_jobs.values(), key=lambda x: x.transfer_id) if j.ship_id == str(ship_id)]
        ctrs = []
        for c in sorted(self.contracts.values(), key=lambda x: x.contract_id):
            if c.assigned_ship_id == str(ship_id):
                cd = c.to_dict()
                cd["card"] = self.build_contract_card(c, ship_id=str(ship_id), now_ns=int(node.epoch_ns))
                ctrs.append(cd)
        acct = account_id or "acc_captain"
        wid = self.account_wallet_id(acct)
        berth_res = [
            br.to_dict() for br in self.berth_reservations.values()
            if br.ship_id == str(ship_id) and br.status == "ACTIVE"
        ]
        ship_s = str(ship_id)
        money_tail = [
            m for m in self.money_ledger
            if m.get("debit_wallet") == wid
            or m.get("credit_wallet") == wid
            or f":{ship_s}:" in str(m.get("settlement_ref", ""))
        ][-12:]
        comm_tail = [
            cm for cm in self.commodity_ledger
            if cm.get("source_entity_id") == ship_s or cm.get("dest_entity_id") == ship_s
        ][-12:]
        receipts = [
            dict(r) for _, r in sorted(self.custody_receipts.items())
            if r.get("ship_id") == ship_s or r.get("account_id") == acct
        ][-24:]
        return {
            "ok": True,
            "ship_id": ship_s,
            "cargo_mass_kg": round(node.engineering.cargo_mass_kg, 4),
            "cargo_cap_kg": round(node.engineering.cargo_cap_kg, 4),
            "free_hold_kg": round(self.ship_free_cargo_kg(ship_s), 4),
            "wallet_id": wid,
            "wallet_balance_minor": int(self.wallets[wid]["balance_minor"]),
            "wallet_cr": round(self.wallets[wid]["balance_minor"] / float(CURRENCY_MINOR_PER_CR), 2),
            "lots": lots,
            "transfers": jobs,
            "contracts": ctrs,
            "berth_reservations": berth_res,
            "custody_receipts": receipts,
            "faction_standing": self.get_account_standing(acct),
            "money_ledger_tail": money_tail,
            "commodity_ledger_tail": comm_tail,
        }

    def request_service(
        self,
        *,
        ship_id: str,
        principal_id: str,
        request: dict[str, Any],
        payer_wallet_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute docked finite fuel/O2/repair service backed by unified inventory, payment & idempotency."""
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return {"ok": False, "reason": "must_be_docked"}
        sid = node.docked_station_id
        service = str(request.get("service", "refuel_main")).lower()
        cmd_id = request.get("command_id")
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id,
            cmd_id,
            {
                "op": f"svc_{service}",
                "ship_id": ship_id,
                "station_id": sid,
                "amount_kg": request.get("amount_kg"),
                "drive_profile": request.get("drive_profile") or request.get("profile_id"),
            },
        )
        if replay is not None:
            return replay

        def _parse_pos(raw: Any, default_val: float) -> float | None:
            val = default_val if raw is None else raw
            if isinstance(val, bool):
                return None
            try:
                f = float(val)
            except (TypeError, ValueError):
                return None
            return f if (math.isfinite(f) and f > 0.0) else None

        now_ns = int(node.epoch_ns)
        payer_wid = str(payer_wallet_id) if payer_wallet_id else self.account_wallet_id(principal_id or "acc_captain")
        self.ensure_wallet(payer_wid, initial_minor=0)
        st_wid = f"wallet_station_{sid}"
        self.ensure_wallet(st_wid)

        if service in ("refuel_main", "refuel_rcs", "resupply_o2", "refuel_fusion_pellets"):
            defaults = {
                "refuel_main": (150.0, "main_fuel_kg"),
                "refuel_rcs": (40.0, "rcs_fuel_kg"),
                "resupply_o2": (20.0, "o2_kg"),
                "refuel_fusion_pellets": (4.0, "he3_kg"),
            }
            def_amt, comm = defaults[service]
            req_kg = _parse_pos(request.get("amount_kg"), def_amt)
            if req_kg is None:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
            if service == "refuel_main":
                cur_kg, cap_kg, oos_err = node.engineering.main_fuel_kg, node.engineering.main_fuel_cap_kg, "station_out_of_fuel"
            elif service == "refuel_rcs":
                cur_kg, cap_kg, oos_err = node.engineering.rcs_fuel_kg, node.engineering.rcs_fuel_cap_kg, "station_out_of_rcs"
            elif service == "refuel_fusion_pellets":
                cur_kg = float(getattr(node.engineering, "fusion_pellets_kg", 12.0))
                cap_kg = float(getattr(node.engineering, "fusion_pellets_cap_kg", 12.0))
                oos_err = "station_out_of_he3"
            else:
                cur_kg, cap_kg, oos_err = node.engineering.o2_kg, node.engineering.o2_cap_kg, "station_out_of_o2"

            room_kg = max(0.0, cap_kg - cur_kg)
            avail_m = self.available_stock_minor(sid, comm)
            if avail_m <= 0:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": oos_err, "station_id": sid})
            avail_kg = avail_m / float(MINOR_PER_UNIT)
            transfer_kg = min(req_kg, room_kg, avail_kg)
            qty_m = min(avail_m, max(0, int(round(transfer_kg * MINOR_PER_UNIT))))
            transfer_kg = qty_m / float(MINOR_PER_UNIT)

            price = self.unit_price_minor(sid, comm)
            cost_minor = (qty_m * price) // MINOR_PER_UNIT if qty_m > 0 else 0
            if cost_minor > 0 and int(self.wallets[payer_wid]["balance_minor"]) < cost_minor:
                return self._store_command_result(principal_id, cid_k, dig, {
                    "ok": False, "reason": "insufficient_funds", "required_minor": cost_minor, "balance_minor": self.wallets[payer_wid]["balance_minor"],
                })
            if cost_minor > 0:
                sref = f"svc:{self.universe_id}:{sid}:{ship_id}:{self._next_seq()}:{uuid.uuid4().hex[:6]}"
                self._transfer_money(debit_wallet_id=payer_wid, credit_wallet_id=st_wid, amount_minor=cost_minor, settlement_ref=sref, reason=service, epoch_ns=now_ns)

            slot = self.inventory[(sid, comm)]
            slot.quantity_minor = max(0, slot.quantity_minor - qty_m)
            if qty_m > 0:
                self.service_consumed_minor[comm] = self.service_consumed_minor.get(comm, 0) + qty_m
            new_st_kg = round(slot.quantity_minor / float(MINOR_PER_UNIT), 6)
            if service == "refuel_main":
                node.engineering.main_fuel_kg = round(cur_kg + transfer_kg, 6)
                ship_val = round(node.engineering.main_fuel_kg, 4)
                ship_key, st_key = "ship_main_fuel_kg", "station_main_fuel_kg"
            elif service == "refuel_rcs":
                node.engineering.rcs_fuel_kg = round(cur_kg + transfer_kg, 6)
                ship_val = round(node.engineering.rcs_fuel_kg, 4)
                ship_key, st_key = "ship_rcs_fuel_kg", "station_rcs_fuel_kg"
            elif service == "refuel_fusion_pellets":
                node.engineering.fusion_pellets_kg = round(cur_kg + transfer_kg, 6)
                ship_val = round(node.engineering.fusion_pellets_kg, 4)
                ship_key, st_key = "ship_fusion_pellets_kg", "station_he3_kg"
            else:
                node.engineering.o2_kg = round(cur_kg + transfer_kg, 6)
                ship_val = round(node.engineering.o2_kg, 4)
                ship_key, st_key = "ship_o2_kg", "station_o2_kg"

            self._record_commodity_move(
                movement_id=f"svc_{uuid.uuid4().hex[:10]}",
                commodity_id=comm,
                source_entity_id=sid,
                dest_entity_id=str(ship_id),
                quantity_minor=qty_m,
                reason=service,
                epoch_ns=now_ns,
            )
            res = {
                "ok": True,
                "service": service,
                "station_id": sid,
                "ship_id": ship_id,
                "principal_id": principal_id,
                "transferred_kg": round(transfer_kg, 4),
                "cost_minor": cost_minor,
                "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                ship_key: ship_val,
                st_key: round(new_st_kg, 4),
            }
            self._dirty_sql = True
            if self.on_service_applied:
                self.on_service_applied(ship_id)
            elif self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, res)

        if service == "repair_hull":
            missing = max(0.0, 1.0 - node.engineering.hull_integrity)
            rec_ship = self.registry.get(str(ship_id)) if self.registry is not None else None
            actor_ship = getattr(rec_ship, "actor", None) if rec_ship is not None else None
            sub_dmg_units = 0.0
            damaged_subs: list[str] = []
            if actor_ship is not None and hasattr(actor_ship, "subsystems") and hasattr(actor_ship.subsystems, "nodes"):
                for sk, sn in actor_ship.subsystems.nodes.items():
                    if float(getattr(sn, "health", 1.0)) < 0.999 or str(getattr(sn, "status", "NOMINAL")) != "NOMINAL":
                        damaged_subs.append(str(sk))
                        sub_dmg_units += max(0.5, (1.0 - float(getattr(sn, "health", 1.0))) * 3.0)
            breach_units = 0.0
            has_o2_leak = float(getattr(node.engineering, "o2_leak_kg_s", 0.0)) > 1e-9
            if has_o2_leak:
                breach_units += 1.5
            if actor_ship is not None and hasattr(actor_ship, "compartments") and hasattr(actor_ship.compartments, "compartments"):
                for comp in actor_ship.compartments.compartments.values():
                    if float(getattr(comp, "breach_rate", 0.0)) > 1e-4 or float(getattr(comp, "fire_level", 0.0)) > 1e-4 or float(getattr(comp, "coolant_leak", 0.0)) > 1e-4:
                        breach_units += 1.0
            base_specs = starter_engineering_specs_for_drive(node.profile.profile_id)
            pwr_degraded = float(node.engineering.reactor_power_w) < float(base_specs["reactor_power_w"]) * 0.98
            rad_degraded = float(node.engineering.radiator_area_m2) < float(base_specs["radiator_area_m2"]) * 0.98
            if pwr_degraded or rad_degraded:
                sub_dmg_units = max(sub_dmg_units, 1.5)
            avail_m = self.available_stock_minor(sid, "repair_units")
            needed_u = missing * 20.0 + sub_dmg_units + breach_units
            used_u = min(avail_m / float(MINOR_PER_UNIT), needed_u)
            if used_u <= 0.0 and needed_u > 0.0:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "station_out_of_repair_parts", "station_id": sid})
            qty_m = min(avail_m, max(0, int(math.ceil(used_u * MINOR_PER_UNIT - 1e-9))))
            used_u = qty_m / float(MINOR_PER_UNIT)
            price = self.unit_price_minor(sid, "repair_units")
            cost_minor = (qty_m * price) // MINOR_PER_UNIT if qty_m > 0 else 0
            if cost_minor > 0 and int(self.wallets[payer_wid]["balance_minor"]) < cost_minor:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_funds", "required_minor": cost_minor})
            if cost_minor > 0:
                sref = f"svc:{self.universe_id}:{sid}:{ship_id}:{self._next_seq()}:{uuid.uuid4().hex[:6]}"
                self._transfer_money(debit_wallet_id=payer_wid, credit_wallet_id=st_wid, amount_minor=cost_minor, settlement_ref=sref, reason=service, epoch_ns=now_ns)

            slot = self.inventory[(sid, "repair_units")]
            slot.quantity_minor = max(0, slot.quantity_minor - qty_m)
            if qty_m > 0:
                self.service_consumed_minor["repair_units"] = self.service_consumed_minor.get("repair_units", 0) + qty_m
            full_rep = needed_u <= 1e-6 or (used_u >= needed_u - 1e-3)
            node.engineering.hull_integrity = 1.0 if full_rep else min(1.0, node.engineering.hull_integrity + used_u / 20.0)
            o2_sealed = False
            subs_repaired: list[str] = []
            if used_u > 0.0:
                node.engineering.wear = 0.0 if full_rep else max(0.0, node.engineering.wear - 0.1)
                if full_rep or has_o2_leak:
                    node.engineering.o2_leak_kg_s = 0.0
                    o2_sealed = has_o2_leak
                if full_rep:
                    node.engineering.reactor_power_w = max(float(node.engineering.reactor_power_w), float(base_specs["reactor_power_w"]))
                    node.engineering.radiator_area_m2 = max(float(node.engineering.radiator_area_m2), float(base_specs["radiator_area_m2"]))
                    if actor_ship is not None and hasattr(actor_ship, "subsystems") and hasattr(actor_ship.subsystems, "nodes"):
                        for sk, sn in actor_ship.subsystems.nodes.items():
                            if float(getattr(sn, "health", 1.0)) < 0.999 or str(getattr(sn, "status", "NOMINAL")) != "NOMINAL":
                                sn.health = 1.0
                                sn.status = "NOMINAL"
                                subs_repaired.append(str(sk))
                    if actor_ship is not None and hasattr(actor_ship, "compartments"):
                        if hasattr(actor_ship.compartments, "repair_all"):
                            actor_ship.compartments.repair_all()
                        elif hasattr(actor_ship.compartments, "compartments"):
                            for comp in actor_ship.compartments.compartments.values():
                                comp.breach_rate = 0.0
                                comp.fire_level = 0.0
                                comp.coolant_leak = 0.0
                                comp.pressure_kpa = max(float(comp.pressure_kpa), 101.3)
                    if actor_ship is not None and hasattr(actor_ship, "systems"):
                        actor_ship.systems.juice_doses = int(getattr(actor_ship.systems, "juice_doses_cap", 3))
                        actor_ship.systems.juice_active_ticks = 0
                    node.engineering.juice_timer_s = 0.0
                    node.engineering.stim_load = 0.0
                    node.engineering.structural_fatigue = 0.0
            self._record_commodity_move(
                movement_id=f"svc_{uuid.uuid4().hex[:10]}",
                commodity_id="repair_units",
                source_entity_id=sid,
                dest_entity_id=str(ship_id),
                quantity_minor=qty_m,
                reason="repair_hull",
                epoch_ns=now_ns,
            )
            res = {
                "ok": True,
                "service": "repair_hull",
                "station_id": sid,
                "ship_id": ship_id,
                "repair_units_used": round(used_u, 4),
                "cost_minor": cost_minor,
                "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                "hull_integrity": round(node.engineering.hull_integrity, 4),
                "o2_leak_sealed": bool(o2_sealed),
                "subsystems_repaired": subs_repaired,
                "station_repair_units": round(slot.quantity_minor / float(MINOR_PER_UNIT), 4),
            }
            self._dirty_sql = True
            if self.on_service_applied:
                self.on_service_applied(ship_id)
            elif self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, res)

        if service == "rearm_weapons":
            rec_ship = self.registry.get(str(ship_id)) if self.registry is not None else None
            actor_ship = getattr(rec_ship, "actor", None) if rec_ship is not None else None
            if actor_ship is None or not hasattr(actor_ship, "systems"):
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "ship_systems_unavailable"})
            sys_o = actor_ship.systems
            miss_rail = max(0, int(sys_o.railgun_ammo_cap) - int(sys_o.railgun_ammo))
            miss_torp = max(0, int(sys_o.torpedo_ammo_cap) - int(sys_o.torpedo_ammo))
            miss_ord = max(0, int(sys_o.ordnance_ammo_cap) - int(sys_o.ordnance_ammo))
            miss_cm = max(0, int(sys_o.cm_ammo_cap) - int(sys_o.cm_ammo))
            miss_pd = max(0, int(sys_o.pd_ammo_cap) - int(sys_o.pd_ammo))
            miss_probes = max(0, int(getattr(sys_o, "probe_ammo_cap", 0)) - int(getattr(sys_o, "probe_ammo", 0)))
            total_miss = miss_rail + miss_torp + miss_ord + miss_cm + miss_pd + miss_probes
            if total_miss <= 0:
                sys_o.pd_capacitor_mj = float(sys_o.pd_capacitor_max_mj)
                res = {
                    "ok": True,
                    "service": "rearm_weapons",
                    "station_id": sid,
                    "ship_id": ship_id,
                    "already_armed": True,
                    "cost_minor": 0,
                    "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                    "railgun_ammo": int(sys_o.railgun_ammo),
                    "torpedo_ammo": int(sys_o.torpedo_ammo),
                    "cm_ammo": int(sys_o.cm_ammo),
                    "pd_ammo": int(sys_o.pd_ammo),
                    "probe_ammo": int(getattr(sys_o, "probe_ammo", 0)),
                }
                return self._store_command_result(principal_id, cid_k, dig, res)
            req_kg = max(0.5, miss_rail * 2.5 + miss_torp * 18.0 + miss_ord * 8.0 + miss_cm * 1.0 + miss_pd * 0.4 + miss_probes * 4.0)
            comm_used = "machine_parts_kg"
            avail_m = self.available_stock_minor(sid, "machine_parts_kg")
            req_m = int(round(req_kg * MINOR_PER_UNIT))
            if avail_m < req_m:
                # Outposts without machine_parts_kg fall back to finite repair_units (2 kg eq per unit)
                avail_ru = self.available_stock_minor(sid, "repair_units")
                ru_req_m = max(500, int(round((req_kg * 0.15) * MINOR_PER_UNIT)))
                if avail_ru >= ru_req_m:
                    comm_used = "repair_units"
                    avail_m = avail_ru
                    req_m = ru_req_m
                else:
                    return self._store_command_result(principal_id, cid_k, dig, {
                        "ok": False,
                        "reason": "station_out_of_ordnance_parts",
                        "station_id": sid,
                        "required_kg": round(req_kg, 2),
                    })
            price = self.unit_price_minor(sid, comm_used)
            cost_minor = max(500, (req_m * price) // MINOR_PER_UNIT)
            if int(self.wallets[payer_wid]["balance_minor"]) < cost_minor:
                return self._store_command_result(principal_id, cid_k, dig, {
                    "ok": False,
                    "reason": "insufficient_funds",
                    "required_minor": cost_minor,
                    "balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                })
            sref = f"svc:{self.universe_id}:{sid}:{ship_id}:{self._next_seq()}:{uuid.uuid4().hex[:6]}"
            self._transfer_money(debit_wallet_id=payer_wid, credit_wallet_id=st_wid, amount_minor=cost_minor, settlement_ref=sref, reason="rearm_weapons", epoch_ns=now_ns)
            slot = self.inventory[(sid, comm_used)]
            slot.quantity_minor = max(0, slot.quantity_minor - req_m)
            self.service_consumed_minor[comm_used] = self.service_consumed_minor.get(comm_used, 0) + req_m
            self._record_commodity_move(
                movement_id=f"svc_{uuid.uuid4().hex[:10]}",
                commodity_id=comm_used,
                source_entity_id=sid,
                dest_entity_id=str(ship_id),
                quantity_minor=req_m,
                reason="rearm_weapons",
                epoch_ns=now_ns,
            )
            sys_o.railgun_ammo = int(sys_o.railgun_ammo_cap)
            sys_o.torpedo_ammo = int(sys_o.torpedo_ammo_cap)
            sys_o.ordnance_ammo = int(sys_o.ordnance_ammo_cap)
            sys_o.cm_ammo = int(sys_o.cm_ammo_cap)
            sys_o.pd_ammo = int(sys_o.pd_ammo_cap)
            if hasattr(sys_o, "probe_ammo_cap"):
                sys_o.probe_ammo = int(sys_o.probe_ammo_cap)
            sys_o.pd_capacitor_mj = float(sys_o.pd_capacitor_max_mj)
            res = {
                "ok": True,
                "service": "rearm_weapons",
                "station_id": sid,
                "ship_id": ship_id,
                "already_armed": False,
                "commodity_consumed": comm_used,
                "consumed_units": round(req_m / float(MINOR_PER_UNIT), 3),
                "rearmed": {
                    "railgun": miss_rail, "torpedo": miss_torp, "ordnance": miss_ord,
                    "countermeasure": miss_cm, "pdc": miss_pd, "probes": miss_probes,
                },
                "railgun_ammo": int(sys_o.railgun_ammo),
                "torpedo_ammo": int(sys_o.torpedo_ammo),
                "cm_ammo": int(sys_o.cm_ammo),
                "pd_ammo": int(sys_o.pd_ammo),
                "probe_ammo": int(getattr(sys_o, "probe_ammo", 0)),
                "cost_minor": cost_minor,
                "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
            }
            self._dirty_sql = True
            if self.on_service_applied:
                self.on_service_applied(ship_id)
            elif self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, res)

        if service == "refit_drive":
            target_drive = str(request.get("drive_profile") or request.get("profile_id") or "").strip()
            if not is_refittable_drive_profile(target_drive):
                return self._store_command_result(principal_id, cid_k, dig, {
                    "ok": False,
                    "reason": "unsupported_drive_profile",
                    "allowed_drives": list(list_refittable_drive_profiles()),
                })
            prev_drive = str(node.profile.profile_id)
            if prev_drive == target_drive:
                res = {
                    "ok": True,
                    "service": "refit_drive",
                    "station_id": sid,
                    "ship_id": ship_id,
                    "principal_id": principal_id,
                    "previous_drive_profile": prev_drive,
                    "drive_profile": target_drive,
                    "already_equipped": True,
                    "cost_minor": 0,
                    "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                    "ship_main_fuel_kg": round(node.engineering.main_fuel_kg, 4),
                    "ship_main_fuel_cap_kg": round(node.engineering.main_fuel_cap_kg, 4),
                }
                return self._store_command_result(principal_id, cid_k, dig, res)
            cost_minor = int(DRIVE_REFIT_COST_MINOR)
            if cost_minor > 0 and int(self.wallets[payer_wid]["balance_minor"]) < cost_minor:
                return self._store_command_result(principal_id, cid_k, dig, {
                    "ok": False,
                    "reason": "insufficient_funds",
                    "required_minor": cost_minor,
                    "balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                })
            if cost_minor > 0:
                sref = f"svc:{self.universe_id}:{sid}:{ship_id}:{self._next_seq()}:{uuid.uuid4().hex[:6]}"
                self._transfer_money(
                    debit_wallet_id=payer_wid,
                    credit_wallet_id=st_wid,
                    amount_minor=cost_minor,
                    settlement_ref=sref,
                    reason="refit_drive",
                    epoch_ns=now_ns,
                )
            refit_hull_doc = None
            refit_rec = self.registry.get(ship_id) if self.registry is not None else None
            if refit_rec is not None and getattr(refit_rec, "actor", None) is not None:
                refit_hid = str(getattr(refit_rec.actor.systems, "hull_id", "") or "").strip()
                if refit_hid:
                    try:
                        refit_hull_doc = load_hull(refit_hid)
                    except Exception:
                        refit_hull_doc = None
            specs = starter_engineering_specs_for_drive(target_drive, hull_spec=refit_hull_doc)
            node.profile = get_propulsion_profile(target_drive)
            node.engineering.dry_mass_kg = float(specs["dry_mass_kg"])
            node.engineering.main_fuel_cap_kg = float(specs["main_fuel_cap_kg"])
            node.engineering.rcs_fuel_cap_kg = float(specs["rcs_fuel_cap_kg"])
            node.engineering.reactor_power_w = float(specs["reactor_power_w"])
            node.engineering.radiator_area_m2 = float(specs["radiator_area_m2"])
            if "max_safe_g" in specs:
                node.engineering.max_safe_g = float(specs["max_safe_g"])
            # Conservation: never mint phantom reaction mass on refit; clamp to new cap only if downsizing
            node.engineering.main_fuel_kg = round(min(node.engineering.main_fuel_kg, node.engineering.main_fuel_cap_kg), 6)
            node.engineering.rcs_fuel_kg = round(min(node.engineering.rcs_fuel_kg, node.engineering.rcs_fuel_cap_kg), 6)
            node.engineering.thermal_tripped = False
            node.engineering.temp_k = min(node.engineering.temp_k, node.engineering.t_ambient_k + 40.0)
            res = {
                "ok": True,
                "service": "refit_drive",
                "station_id": sid,
                "ship_id": ship_id,
                "principal_id": principal_id,
                "previous_drive_profile": prev_drive,
                "drive_profile": target_drive,
                "drive_name": node.profile.name,
                "already_equipped": False,
                "cost_minor": cost_minor,
                "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                "ship_main_fuel_kg": round(node.engineering.main_fuel_kg, 4),
                "ship_main_fuel_cap_kg": round(node.engineering.main_fuel_cap_kg, 4),
                "radiator_area_m2": round(node.engineering.radiator_area_m2, 2),
                "reactor_power_w": round(node.engineering.reactor_power_w, 1),
            }
            self._dirty_sql = True
            if self.on_service_applied:
                self.on_service_applied(ship_id)
            elif self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, res)

        return {"ok": False, "reason": f"unsupported_service:{service}"}

    # ── PU-22 Conserved Pirate Bounty Contracts & Replacement Hull Commissioning ──

    def ensure_default_bounties(self, *, epoch_ns: int = 0) -> None:
        """Seed station-escrowed Syndicate pirate intercept bounties on key public hubs (PU-22)."""
        seeds = [
            ("bty_ceres_syndicate_01", "ceres_low_depot", "Syndicate Raider Intercept · Ceres Patrol", "corvette_escort", 320_000, 18.0),
            ("bty_earth_corsair_01", "earth_leo_gateway", "Belt Corsair Patrol Sweep · Earth-Luna Lane", "corvette_escort", 450_000, 22.0),
            ("bty_mars_ambush_01", "mars_ares_hub", "Unidentified Gunship · Mars High Approach", "morrigan_patrol", 420_000, 20.0),
            ("bty_saturn_raider_01", "titan_industrial_hub", "Outer Rim Ice Raider · Titan Ring", "corvette_escort", 520_000, 22.0),
        ]
        for bid, st_id, title, hull_id, reward_m, dist_km in seeds:
            if bid in self.bounties or st_id not in self.catalogue.stations:
                continue
            st = self.catalogue.stations[st_id]
            if not st.public_visible:
                continue
            self.bounties[bid] = {
                "bounty_id": bid,
                "title": title,
                "station_id": st_id,
                "station_name": st.name,
                "primary_body_id": st.parent_body_id,
                "target_hull_id": hull_id,
                "target_faction": "pallas_syndicate",
                "patrol_radius_km": float(dist_km),
                "reward_minor": int(reward_m),
                "reward_cr": round(reward_m / float(CURRENCY_MINOR_PER_CR), 2),
                "issuer_wallet_id": f"wallet_station_{st_id}",
                "status": "OFFERED",
                "assigned_ship_id": None,
                "assigned_account_id": None,
                "target_ship_id": None,
                "receipt_id": None,
                "created_ns": int(epoch_ns),
                "settled_ns": None,
            }

    def list_bounties(self, *, ship_id: str | None = None, account_id: str | None = None) -> list[dict[str, Any]]:
        """Return FoW-safe bounty listings (never leaking dark target coordinates)."""
        out: list[dict[str, Any]] = []
        for _, b in sorted(self.bounties.items()):
            st = self.catalogue.stations.get(str(b.get("station_id", "")))
            if st is not None and not st.public_visible:
                continue
            item = {
                "bounty_id": b["bounty_id"],
                "title": b["title"],
                "station_id": b["station_id"],
                "station_name": b.get("station_name") or (st.name if st else b["station_id"]),
                "primary_body_id": b["primary_body_id"],
                "target_hull_id": b["target_hull_id"],
                "target_faction": b["target_faction"],
                "patrol_radius_km": b["patrol_radius_km"],
                "reward_minor": int(b["reward_minor"]),
                "reward_cr": round(int(b["reward_minor"]) / float(CURRENCY_MINOR_PER_CR), 2),
                "status": b["status"],
                "assigned_ship_id": b.get("assigned_ship_id"),
                "assigned_account_id": b.get("assigned_account_id"),
                "target_ship_id": b.get("target_ship_id") if b["status"] in ("ACTIVE", "SETTLED") else None,
                "receipt_id": b.get("receipt_id"),
                "owned_by_ship": bool(ship_id and b.get("assigned_ship_id") == ship_id),
                "owned_by_account": bool(account_id and b.get("assigned_account_id") == account_id),
            }
            out.append(item)
        return out

    def accept_bounty(
        self,
        *,
        bounty_id: str,
        ship_id: str,
        principal_id: str,
        epoch_ns: int = 0,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id, {"op": "accept_bounty", "bounty_id": bounty_id, "ship_id": ship_id},
        )
        if replay is not None:
            return replay
        b = self.bounties.get(str(bounty_id))
        if b is None:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "unknown_bounty"})
        if b["status"] != "OFFERED":
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"bounty_not_offered:{b['status']}"})
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None or node.fidelity == "DESTROYED":
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_ship"})
        issuer_wid = str(b["issuer_wallet_id"])
        self.ensure_wallet(issuer_wid)
        reward_m = int(b["reward_minor"])
        if int(self.wallets[issuer_wid]["balance_minor"]) < reward_m:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "issuer_insufficient_funds"})
        esc_ref = f"bounty_escrow:{self.universe_id}:{bounty_id}:{self._next_seq()}"
        ok_t, err_t = self._transfer_money(
            debit_wallet_id=issuer_wid,
            credit_wallet_id="wallet_escrow",
            amount_minor=reward_m,
            settlement_ref=esc_ref,
            reason=f"bounty_escrow_lock:{bounty_id}",
            epoch_ns=int(epoch_ns),
        )
        if not ok_t:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": err_t or "escrow_failed"})
        self.escrows[str(bounty_id)] = EscrowHold(
            contract_id=str(bounty_id),
            holder_wallet_id="wallet_escrow",
            issuer_wallet_id=issuer_wid,
            amount_minor=reward_m,
        )
        b["status"] = "ACTIVE"
        b["assigned_ship_id"] = str(ship_id)
        b["assigned_account_id"] = str(principal_id)
        if self.on_bounty_accepted is not None:
            sp = self.on_bounty_accepted(b)
            if sp and sp.get("target_ship_id"):
                b["target_ship_id"] = str(sp["target_ship_id"])
        self._dirty_sql = True
        if self.on_trade_mutated:
            self.on_trade_mutated(ship_id, True)
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "bounty": dict(b)})

    def cancel_bounty(
        self,
        *,
        bounty_id: str,
        principal_id: str,
        epoch_ns: int = 0,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id, {"op": "cancel_bounty", "bounty_id": bounty_id},
        )
        if replay is not None:
            return replay
        b = self.bounties.get(str(bounty_id))
        if b is None:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "unknown_bounty"})
        if b["status"] != "ACTIVE":
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"cannot_cancel:{b['status']}"})
        if b.get("assigned_account_id") and b["assigned_account_id"] != str(principal_id):
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "bounty_owned_by_other_account"})
        esc = self.escrows.get(str(bounty_id))
        if esc is not None and esc.status == "LOCKED":
            rem = max(0, esc.amount_minor - esc.released_minor - esc.refunded_minor)
            if rem > 0:
                ref = f"bounty_refund:{self.universe_id}:{bounty_id}"
                ok_r, _ = self._transfer_money(
                    debit_wallet_id=esc.holder_wallet_id,
                    credit_wallet_id=esc.issuer_wallet_id,
                    amount_minor=rem,
                    settlement_ref=ref,
                    reason=f"bounty_escrow_refund:{bounty_id}",
                    epoch_ns=int(epoch_ns),
                )
                if ok_r:
                    esc.refunded_minor += rem
            esc.status = "REFUNDED"
        b["status"] = "CANCELLED"
        self._dirty_sql = True
        if self.on_trade_mutated:
            self.on_trade_mutated(b.get("assigned_ship_id"), True)
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "bounty": dict(b)})

    def settle_bounty_on_kill(self, target_ship_id: str, epoch_ns: int) -> list[dict[str, Any]]:
        """Release escrowed bounty reward exactly once when the target pirate ship is verified DESTROYED."""
        settled_events: list[dict[str, Any]] = []
        for bid, b in self.bounties.items():
            if b.get("status") != "ACTIVE" or b.get("target_ship_id") != str(target_ship_id):
                continue
            esc = self.escrows.get(bid)
            acct_id = str(b.get("assigned_account_id") or "acc_captain")
            payee_wid = self.account_wallet_id(acct_id)
            self.ensure_wallet(payee_wid, owner_account_id=acct_id)
            reward_m = int(b["reward_minor"])
            sref = f"bounty_payout:{self.universe_id}:{bid}:{target_ship_id}"
            paid_m = 0
            if esc is not None and esc.status == "LOCKED":
                rem = max(0, esc.amount_minor - esc.released_minor - esc.refunded_minor)
                pay_amt = min(rem, reward_m)
                if pay_amt > 0:
                    ok_p, _ = self._transfer_money(
                        debit_wallet_id=esc.holder_wallet_id,
                        credit_wallet_id=payee_wid,
                        amount_minor=pay_amt,
                        settlement_ref=sref,
                        reason=f"bounty_settled:{bid}",
                        epoch_ns=int(epoch_ns),
                    )
                    if ok_p:
                        esc.released_minor += pay_amt
                        paid_m = pay_amt
                esc.status = "SETTLED"
            rcpt_id = f"brcpt_{bid}_{self._next_seq()}"
            receipt = {
                "receipt_id": rcpt_id,
                "settlement_ref": sref,
                "kind": "BOUNTY_KILL",
                "bounty_id": bid,
                "target_ship_id": str(target_ship_id),
                "ship_id": b.get("assigned_ship_id"),
                "account_id": acct_id,
                "payout_minor": int(paid_m),
                "payout_cr": round(paid_m / float(CURRENCY_MINOR_PER_CR), 2),
                "epoch_ns": int(epoch_ns),
            }
            self.custody_receipts[sref] = receipt
            b["status"] = "SETTLED"
            b["receipt_id"] = rcpt_id
            b["settled_ns"] = int(epoch_ns)
            b_fac = station_faction_id(str(b.get("station_id", "")), self.catalogue)
            self.award_standing(acct_id, b_fac, 8)
            if b_fac != "coalition_navy":
                self.award_standing(acct_id, "coalition_navy", 3)
            self._dirty_sql = True
            settled_events.append({
                "kind": "pu_bounty_settled",
                "bounty_id": bid,
                "target_ship_id": str(target_ship_id),
                "ship_id": b.get("assigned_ship_id"),
                "account_id": acct_id,
                "payout_minor": int(paid_m),
                "receipt_id": rcpt_id,
            })
        return settled_events

    def charge_replacement_commission(
        self,
        *,
        destroyed_ship_id: str,
        station_id: str,
        principal_id: str,
        epoch_ns: int,
        cost_minor: int = 150_000,
        parts_kg: float = 40.0,
        repair_units: float = 10.0,
    ) -> dict[str, Any]:
        """Atomically charge conserved credits & finite station build materials to commission a new hull (PU-22)."""
        sid = str(station_id)
        if sid not in self.catalogue.stations:
            return {"ok": False, "reason": "unknown_station"}
        payer_wid = self.account_wallet_id(principal_id)
        self.ensure_wallet(payer_wid, owner_account_id=principal_id)
        st_wid = f"wallet_station_{sid}"
        self.ensure_wallet(st_wid, owner_entity_id=sid)
        if int(self.wallets[payer_wid]["balance_minor"]) < int(cost_minor):
            return {
                "ok": False,
                "reason": "insufficient_funds",
                "required_minor": int(cost_minor),
                "balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
            }
        parts_m = int(round(float(parts_kg) * MINOR_PER_UNIT))
        ru_m = int(round(float(repair_units) * MINOR_PER_UNIT))
        avail_parts = self.available_stock_minor(sid, "machine_parts_kg")
        avail_ru = self.available_stock_minor(sid, "repair_units")
        if avail_parts < parts_m or avail_ru < ru_m:
            return {
                "ok": False,
                "reason": "station_insufficient_build_materials",
                "station_id": sid,
                "required_machine_parts_kg": float(parts_kg),
                "available_machine_parts_kg": round(avail_parts / float(MINOR_PER_UNIT), 2),
                "required_repair_units": float(repair_units),
                "available_repair_units": round(avail_ru / float(MINOR_PER_UNIT), 2),
            }
        sref = f"commission:{self.universe_id}:{sid}:{destroyed_ship_id}:{self._next_seq()}:{uuid.uuid4().hex[:6]}"
        ok_m, err_m = self._transfer_money(
            debit_wallet_id=payer_wid,
            credit_wallet_id=st_wid,
            amount_minor=int(cost_minor),
            settlement_ref=sref,
            reason=f"commission_replacement:{destroyed_ship_id}",
            epoch_ns=int(epoch_ns),
        )
        if not ok_m:
            return {"ok": False, "reason": err_m or "payment_failed"}
        for cid, qm in (("machine_parts_kg", parts_m), ("repair_units", ru_m)):
            slot = self.inventory[(sid, cid)]
            slot.quantity_minor = max(0, slot.quantity_minor - qm)
            self.service_consumed_minor[cid] = self.service_consumed_minor.get(cid, 0) + qm
            self._record_commodity_move(
                movement_id=f"comm_{uuid.uuid4().hex[:10]}",
                commodity_id=cid,
                source_entity_id=sid,
                dest_entity_id=str(destroyed_ship_id),
                quantity_minor=qm,
                reason="commission_replacement",
                epoch_ns=int(epoch_ns),
            )
        self._dirty_sql = True
        return {
            "ok": True,
            "cost_minor": int(cost_minor),
            "machine_parts_consumed_kg": float(parts_kg),
            "repair_units_consumed": float(repair_units),
            "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
        }

    # --- PU-30 Career Faction Standing, Drydock 3.0 Refit & Shipyard Hull Purchase (ADR-118) ---

    def _ensure_standing_bucket(self, account_id: str) -> dict[str, int]:
        aid = str(account_id or "acc_captain").strip() or "acc_captain"
        bucket = self.faction_standing.get(aid)
        if bucket is None:
            bucket = {fid: 0 for fid in DRYDOCK_FACTIONS}
            self.faction_standing[aid] = bucket
        else:
            for fid in DRYDOCK_FACTIONS:
                bucket.setdefault(fid, 0)
        return bucket

    def award_standing(self, account_id: str, faction_id: str, delta: int) -> int:
        """Increase/adjust an account's persistent standing with a shipyard faction."""
        fid = str(faction_id or "ceres_combine").strip().lower()
        if fid not in DRYDOCK_FACTIONS:
            fid = "ceres_combine"
        bucket = self._ensure_standing_bucket(account_id)
        bucket[fid] = max(0, int(bucket.get(fid, 0)) + int(delta))
        self.drydock_revision += 1
        self._dirty_sql = True
        return bucket[fid]

    def charge_toll_minor(
        self,
        *,
        account_id: str,
        amount_minor: int,
        reason: str,
        epoch_ns: int,
        ship_id: str = "",
        counterparty: str = "syndicate_toll",
    ) -> dict[str, Any]:
        """Execute an exact zero-sum credit payment (e.g., pirate transit toll) to wallet_mint_sink (PU-31)."""
        amt = int(amount_minor)
        if amt <= 0:
            return {"ok": True, "amount_minor": 0, "amount_cr": 0.0}
        wid = self.account_wallet_id(account_id)
        if wid not in self.wallets:
            return {"ok": False, "reason": "wallet_not_found"}
        bal = int(self.wallets[wid]["balance_minor"])
        if bal < amt:
            return {
                "ok": False,
                "reason": "insufficient_credits",
                "required_minor": amt,
                "required_cr": round(amt / float(CURRENCY_MINOR_PER_CR), 2),
                "balance_minor": bal,
            }
        sref = f"comms_toll:{uuid.uuid4().hex[:8]}"
        self._transfer_money(
            debit_wallet_id=wid,
            credit_wallet_id="wallet_mint_sink",
            amount_minor=amt,
            settlement_ref=sref,
            reason=str(reason or "comms_toll"),
            epoch_ns=int(epoch_ns),
        )
        rcpt = {
            "receipt_id": f"rcpt_{sref.replace(':', '_')}",
            "settlement_ref": sref,
            "kind": "COMMS_TOLL_PAID",
            "ship_id": str(ship_id),
            "station_id": str(counterparty),
            "account_id": str(account_id),
            "payout_minor": -amt,
            "payout_cr": round(-amt / float(CURRENCY_MINOR_PER_CR), 2),
            "summary": f"Paid {amt / float(CURRENCY_MINOR_PER_CR):.2f} Cr transit toll ({counterparty}).",
            "epoch_ns": int(epoch_ns),
        }
        self.custody_receipts[sref] = rcpt
        self._dirty_sql = True
        if self.on_trade_mutated is not None:
            self.on_trade_mutated(str(ship_id) or None, True)
        return {
            "ok": True,
            "amount_minor": amt,
            "amount_cr": round(amt / float(CURRENCY_MINOR_PER_CR), 2),
            "wallet_balance_minor": int(self.wallets[wid]["balance_minor"]),
            "receipt": rcpt,
        }

    def adjust_faction_heat(self, account_id: str, faction_id: str, delta: int) -> int:
        """Adjust persistent `(account_id, faction_id)` heat (`0..100`) driving tariffs & port denials (F-03)."""
        aid = str(account_id or "acc_captain").strip() or "acc_captain"
        fid = str(faction_id or "ceres_combine").strip().lower()
        if fid not in DRYDOCK_FACTIONS:
            fid = "ceres_combine"
        bucket = self.faction_heat.setdefault(aid, {f: 0 for f in DRYDOCK_FACTIONS})
        bucket[fid] = max(0, min(100, int(bucket.get(fid, 0)) + int(delta)))
        self.drydock_revision += 1
        self._dirty_sql = True
        return int(bucket[fid])

    def get_faction_heat(self, account_id: str, faction_id: str) -> int:
        aid = str(account_id or "acc_captain").strip() or "acc_captain"
        fid = str(faction_id or "ceres_combine").strip().lower()
        if fid not in DRYDOCK_FACTIONS:
            fid = "ceres_combine"
        return max(0, min(100, int((self.faction_heat.get(aid) or {}).get(fid, 0))))

    def get_port_consequence(self, account_id: str, station_id: str) -> dict[str, Any]:
        from .stealth_and_consequences import port_consequence_for_heat

        fid = station_faction_id(station_id, self.catalogue)
        heat = self.get_faction_heat(account_id, fid)
        info = port_consequence_for_heat(heat)
        unlocks = set(self.account_unlocks_fn(account_id) or []) if self.account_unlocks_fn is not None else set()
        if "unlock_jovian_priority_berth" in unlocks and info["port_status"] == "WATCHLIST":
            info["tariff_surcharge_pct"] = 0
            info["priority_berth_waiver"] = True
        else:
            info["priority_berth_waiver"] = False
        info["faction_id"] = fid
        info["faction_name"] = DRYDOCK_FACTION_NAMES.get(fid, fid)
        return info

    def pay_amnesty_fine(self, account_id: str, faction_id: str, *, now_ns: int = 0) -> dict[str, Any]:
        """Zero-sum amnesty fine clearing faction heat to 0 and restoring port access (F-03)."""
        from .stealth_and_consequences import port_consequence_for_heat

        aid = str(account_id or "").strip()
        fid = str(faction_id or "ceres_combine").strip().lower()
        if fid not in DRYDOCK_FACTIONS:
            return {"ok": False, "reason": "unknown_faction", "http_status": 400}
        heat = self.get_faction_heat(aid, fid)
        if heat <= 0:
            return {"ok": True, "already_clear": True, "faction_id": fid, "heat": 0, "paid_cr": 0.0, "port_status": "CLEAR"}
        info = port_consequence_for_heat(heat)
        fine_cr = max(100.0, float(info["amnesty_cr"] or heat * 10.0))
        fine_minor = int(round(fine_cr * CURRENCY_MINOR_PER_CR))
        acct_wid = self.account_wallet_id(aid)
        self.ensure_wallet(acct_wid, owner_account_id=aid)
        dst_wid = "wallet_treasury_sol" if "wallet_treasury_sol" in self.wallets else ""
        if not dst_wid:
            for wid in sorted(self.wallets.keys()):
                if str(wid).startswith("wallet_station_"):
                    dst_wid = str(wid)
                    break
        if not dst_wid:
            return {"ok": False, "reason": "treasury_unavailable", "http_status": 503}
        sref = f"amnesty:{self.universe_id}:{aid}:{fid}:{int(now_ns)}:{heat}"
        ok_t, err = self._transfer_money(
            debit_wallet_id=acct_wid,
            credit_wallet_id=dst_wid,
            amount_minor=fine_minor,
            settlement_ref=sref,
            reason=f"faction_amnesty_fine:{fid}",
            epoch_ns=int(now_ns),
        )
        if not ok_t:
            return {"ok": False, "reason": err or "insufficient_credits", "required_cr": fine_cr, "http_status": 400}
        bucket = self.faction_heat.setdefault(aid, {f: 0 for f in DRYDOCK_FACTIONS})
        bucket[fid] = 0
        self.drydock_revision += 1
        self._dirty_sql = True
        if self.on_trade_mutated is not None:
            self.on_trade_mutated(None, True)
        return {
            "ok": True,
            "faction_id": fid,
            "faction_name": DRYDOCK_FACTION_NAMES.get(fid, fid),
            "paid_cr": round(fine_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "heat": 0,
            "port_status": "CLEAR",
        }

    def pay_blockade_hazard_bonus(
        self,
        *,
        account_id: str,
        station_id: str,
        base_reward_minor: int,
        running_cold: bool,
        now_ns: int,
        ref_tag: str = "",
    ) -> float:
        """Pay conserved +15% blockade-runner bonus (capped at 400 Cr) from treasury (F-03)."""
        pct = 15 if running_cold else 5
        bonus_minor = min(40_000, int(round(max(0, int(base_reward_minor)) * pct / 100.0)))
        if bonus_minor <= 0:
            return 0.0
        src_wid = "wallet_treasury_sol" if "wallet_treasury_sol" in self.wallets else ""
        if not src_wid:
            best_bal = -1
            for wid, w in sorted(self.wallets.items()):
                if str(wid).startswith("wallet_station_") and int(w.get("balance_minor", 0)) > best_bal:
                    best_bal = int(w.get("balance_minor", 0))
                    src_wid = str(wid)
        if not src_wid:
            return 0.0
        avail = max(0, int(self.wallets[src_wid].get("balance_minor", 0)) - 10_000)
        amt = min(bonus_minor, avail)
        if amt <= 0:
            return 0.0
        dst_wid = self.account_wallet_id(account_id)
        self.ensure_wallet(dst_wid, owner_account_id=account_id)
        sref = f"blockade_bonus:{self.universe_id}:{station_id}:{account_id}:{ref_tag or int(now_ns)}"
        ok_t, _ = self._transfer_money(
            debit_wallet_id=src_wid,
            credit_wallet_id=dst_wid,
            amount_minor=amt,
            settlement_ref=sref,
            reason=f"blockade_runner_bonus:{station_id}",
            epoch_ns=int(now_ns),
        )
        if ok_t:
            self._dirty_sql = True
            return round(amt / float(CURRENCY_MINOR_PER_CR), 2)
        return 0.0

    def get_account_standing(self, account_id: str) -> dict[str, dict[str, Any]]:
        """Return pure read-only faction standing, heat, port status & drydock discount map for `account_id`."""
        from .stealth_and_consequences import port_consequence_for_heat

        bucket = self._ensure_standing_bucket(account_id)
        unlocks = set(self.account_unlocks_fn(account_id) or []) if self.account_unlocks_fn is not None else set()
        refit_bonus_pct = 10 if "unlock_tycho_refit_discount" in unlocks else 0
        has_priority_berth = "unlock_jovian_priority_berth" in unlocks
        out: dict[str, dict[str, Any]] = {}
        for fid in DRYDOCK_FACTIONS:
            pts = int(bucket.get(fid, 0))
            tier, disc = standing_tier_and_discount(pts)
            pc = port_consequence_for_heat(self.get_faction_heat(account_id, fid))
            surcharge = int(pc["tariff_surcharge_pct"])
            waiver = False
            if has_priority_berth and pc["port_status"] == "WATCHLIST":
                surcharge = 0
                waiver = True
            eff_disc = disc + refit_bonus_pct - surcharge
            out[fid] = {
                "faction_id": fid,
                "name": DRYDOCK_FACTION_NAMES.get(fid, fid),
                "points": pts,
                "tier": tier,
                "discount_pct": disc,
                "refit_bonus_pct": refit_bonus_pct,
                "effective_discount_pct": eff_disc,
                "heat": int(pc["heat"]),
                "port_status": str(pc["port_status"]),
                "tariff_surcharge_pct": surcharge,
                "priority_berth_waiver": waiver,
                "amnesty_cr": float(pc["amnesty_cr"]),
            }
        return out

    def _loadout_pricing(self, loadout_id: str, discount_pct: int = 0) -> tuple[int, float, float, int]:
        base_m, parts_kg, ru, min_st = DRYDOCK_LOADOUT_PRICING.get(str(loadout_id).lower(), (50_000, 25.0, 6.0, 0))
        eff_m = int(round(base_m * (100 - max(-50, min(50, int(discount_pct)))) / 100.0))
        return eff_m, float(parts_kg), float(ru), int(min_st)

    def _hull_pricing(self, hull_id: str, hull_doc: dict[str, Any], discount_pct: int = 0) -> tuple[int, float, float, int]:
        hid = str(hull_id).lower()
        if hid in SHIPYARD_HULL_PRICING:
            base_m, parts_kg, ru, min_st = SHIPYARD_HULL_PRICING[hid]
        else:
            dm = max(600.0, float(hull_doc.get("dry_mass_kg", 1800.0)))
            base_cr = max(1500, int(round(dm * 1.1)))
            base_m = base_cr * CURRENCY_MINOR_PER_CR
            parts_kg = round(min(120.0, max(30.0, dm * 0.025)), 1)
            ru = round(min(28.0, max(8.0, dm * 0.006)), 1)
            min_st = 0
        eff_m = int(round(base_m * (100 - max(-50, min(50, int(discount_pct)))) / 100.0))
        return eff_m, float(parts_kg), float(ru), int(min_st)

    def drydock_catalog_for_ship(self, ship_id: str, *, account_id: str) -> dict[str, Any]:
        """Pure read-only Drydock 3.0 loadout & shipyard purchase catalog for `ship_id` (PU-30)."""
        sid_ship = str(ship_id)
        node = self.scheduler.nodes.get(sid_ship)
        rec = self.registry.get(sid_ship) if self.registry is not None else None
        if node is None or rec is None or getattr(rec, "actor", None) is None:
            return {"ok": False, "reason": "unknown_ship"}
        sys_o = rec.actor.systems
        hull_id = str(getattr(sys_o, "hull_id", "lab_courier"))
        cur_loadout = str(getattr(sys_o, "loadout_id", "standard")).lower()
        hull_doc = load_hull(hull_id)
        dock_st = str(node.docked_station_id) if (node.fidelity == "DOCKED" and node.docked_station_id) else ""
        st_fac = station_faction_id(dock_st, self.catalogue) if dock_st else "ceres_combine"
        standing_map = self.get_account_standing(account_id)
        cur_fac_info = standing_map[st_fac]
        cur_pts = int(cur_fac_info["points"])
        disc_pct = int(cur_fac_info["effective_discount_pct"])

        acct_wid = self.account_wallet_id(account_id)
        self.ensure_wallet(acct_wid, owner_account_id=account_id)
        bal_m = int(self.wallets[acct_wid]["balance_minor"])
        avail_parts_kg = round(self.available_stock_minor(dock_st, "machine_parts_kg") / float(MINOR_PER_UNIT), 2) if dock_st else 0.0
        avail_ru = round(self.available_stock_minor(dock_st, "repair_units") / float(MINOR_PER_UNIT), 2) if dock_st else 0.0
        cur_cargo_kg = self.recompute_ship_cargo_mass(sid_ship)
        old_preset = get_loadout_preset(cur_loadout) or LOADOUT_PRESETS["standard"]

        loadout_rows: list[dict[str, Any]] = []
        for lid in list_all_loadouts():
            preset = get_loadout_preset(lid)
            if preset is None:
                continue
            cost_m, parts_kg, ru, min_st = self._loadout_pricing(lid, disc_pct)
            hp = dict(hull_doc.get("hardpoints") or {})
            req_hp = preset.get("requires_hardpoint")
            req_min = int(preset.get("requires_min_count", 1))
            refusal: str | None = None
            new_cargo_cap = round(max(50.0, float(node.engineering.cargo_cap_kg) - float(old_preset["cargo_cap_delta_kg"]) + float(preset["cargo_cap_delta_kg"])), 2)
            if lid == cur_loadout:
                refusal = "already_equipped"
            elif req_hp and int(hp.get(req_hp, 0)) < req_min:
                refusal = "incompatible_hull"
            elif not dock_st:
                refusal = "must_be_docked"
            elif cur_pts < min_st:
                refusal = "reputation_required"
            elif cur_cargo_kg > new_cargo_cap + 1e-3:
                refusal = "cargo_exceeds_new_hold_cap"
            elif bal_m < cost_m:
                refusal = "insufficient_funds"
            elif parts_kg > avail_parts_kg + 1e-6 or ru > avail_ru + 1e-6:
                refusal = "station_insufficient_build_materials"
            loadout_rows.append({
                "loadout_id": lid,
                "title": str(preset.get("title", lid)),
                "equipped": lid == cur_loadout,
                "eligible": refusal is None,
                "refusal_reason": refusal,
                "cost_minor": cost_m,
                "cost_cr": round(cost_m / float(CURRENCY_MINOR_PER_CR), 2),
                "parts_kg": parts_kg,
                "repair_units": ru,
                "min_standing": min_st,
                "dry_mass_delta_kg": float(preset.get("dry_mass_delta_kg", 0.0)),
                "cargo_cap_delta_kg": float(preset.get("cargo_cap_delta_kg", 0.0)),
                "main_fuel_cap_delta_kg": float(preset.get("main_fuel_cap_delta_kg", 0.0)),
                "weapon_mount": str(preset.get("weapon_mount", hull_doc.get("weapon_mount", "FIXED_FORWARD"))),
                "weapon_gimbal_deg": float(preset.get("weapon_gimbal_deg", hull_doc.get("weapon_gimbal_deg", 0.0))),
                "ordnance_family": str(preset.get("ordnance_family", hull_doc.get("ordnance_family", ""))),
            })

        open_berths = 0
        if dock_st and dock_st in self.catalogue.stations:
            st_spec = self.catalogue.stations[dock_st]
            occ = {
                str(n.docked_berth_id)
                for n in self.scheduler.nodes.values()
                if n.fidelity == "DOCKED" and n.docked_station_id == dock_st and n.docked_berth_id
            }
            for p in st_spec.ports:
                if p.berth_id in occ:
                    continue
                if self.scheduler.berth_reserved_by_fn is not None:
                    res_h = self.scheduler.berth_reserved_by_fn(dock_st, p.berth_id, "__shipyard__", int(node.epoch_ns))
                    if res_h is not None:
                        continue
                open_berths += 1

        hull_rows: list[dict[str, Any]] = []
        for hid in list_all_hulls():
            try:
                hd = load_hull(hid)
            except Exception:
                continue
            cost_m, parts_kg, ru, min_st = self._hull_pricing(hid, hd, disc_pct)
            refusal_h: str | None = None
            if not dock_st:
                refusal_h = "must_be_docked"
            elif open_berths <= 0:
                refusal_h = "no_open_berth"
            elif cur_pts < min_st:
                refusal_h = "reputation_required"
            elif bal_m < cost_m:
                refusal_h = "insufficient_funds"
            elif parts_kg > avail_parts_kg + 1e-6 or ru > avail_ru + 1e-6:
                refusal_h = "station_insufficient_build_materials"
            hp_h = dict(hd.get("hardpoints") or {})
            geom_h = dict(hd.get("geometry") or {})
            role_raw = str(hd.get("role_class", "courier"))
            wep_parts: list[str] = []
            if int(hp_h.get("railguns", 0)) > 0:
                wep_parts.append(f"{int(hp_h['railguns'])}x Railgun")
            if int(hp_h.get("torpedo_tubes", 0)) > 0:
                wep_parts.append(f"{int(hp_h['torpedo_tubes'])}x Torp")
            if int(hp_h.get("pd_turrets", 0)) > 0:
                wep_parts.append(f"{int(hp_h['pd_turrets'])}x PDC")
            if int(hp_h.get("tether_winch", 0)) > 0:
                wep_parts.append("Tow Winch")
            wep_sum = ", ".join(wep_parts) if wep_parts else "Utility / Unarmed"
            role_hints = {
                "courier": "Fast light courier & urgent freight",
                "recon": "Fast picket & short-range sensor scout",
                "scout": "Long-legs outer-Sol scout & probe courier",
                "patrol": "System patrol cutter & torpedo boat",
                "escort": "Armed convoy escort & piracy patrol",
                "tug": "Heavy salvage towing & bulk freight",
                "mining": "Colossal bulk water-ice & ore hauler (3x mining yield)",
                "stealth": "Faceted black-ops stealth frigate (0.28x IR signature)",
                "research": "Deep-Sol survey & science lab (1.85x prospecting, 12 probes)",
                "racing": "High-G 4.5G slingshot racing pinnace",
                "transport_third": "Third-class bulk worker & colony shift liner (24 berths)",
                "transport_second": "Second-class scheduled interplanetary liner (16 berths)",
                "transport_first": "First-class executive VIP yacht (8 suites, 0.65G limit)",
                "gunship": "Heavy twin-rail assault frigate",
                "destroyer": "Fleet destroyer & heavy railgun hunter",
                "cruiser": "Capital fleet cruiser & squadron C2 flagship",
            }
            from ..hulls.schema import (
                hull_cabin_class,
                hull_hab_berths,
                hull_min_crew,
                hull_mining_yield_multiplier,
                hull_sensor_range_multiplier,
                hull_signature_multiplier,
            )
            hull_rows.append({
                "hull_id": hid,
                "name": str(hd.get("title") or hd.get("name") or hid),
                "role_class": role_raw,
                "recommended_role": role_hints.get(role_raw.lower(), role_raw.replace("_", " ").title()),
                "bridge_class": str(geom_h.get("bridge_class") or hd.get("bridge_class", "MEDIUM_DECK")),
                "berth_size_class": str(hd.get("berth_size_class", "MEDIUM")),
                "is_custom": not bool(hd.get("is_stock", True)),
                "dry_mass_kg": float(hd.get("dry_mass_kg", 1500.0)),
                "fuel_cap_kg": float(hd.get("main_fuel_cap_kg", 450.0)),
                "cargo_cap_kg": float(hd.get("cargo_cap_kg", 500.0)),
                "hab_berths": hull_hab_berths(hd),
                "cabin_class": hull_cabin_class(hd),
                "min_crew": hull_min_crew(hd),
                "signature_multiplier": hull_signature_multiplier(hd),
                "sensor_range_multiplier": hull_sensor_range_multiplier(hd),
                "mining_yield_multiplier": hull_mining_yield_multiplier(hd),
                "science_lab_tier": int(hd.get("science_lab_tier", 0)),
                "lore_summary": str(hd.get("lore_summary", "")),
                "weapons_summary": wep_sum,
                "cost_minor": cost_m,
                "cost_cr": round(cost_m / float(CURRENCY_MINOR_PER_CR), 2),
                "parts_kg": parts_kg,
                "repair_units": ru,
                "min_standing": min_st,
                "eligible": refusal_h is None,
                "refusal_reason": refusal_h,
            })

        dry_mass_now = max(100.0, float(hull_doc.get("dry_mass_kg", 1200.0)) + float(cur_cargo_kg))
        fuel_now = max(0.0, float(node.engineering.main_fuel_kg))
        fuel_cap_now = max(1.0, float(node.engineering.main_fuel_cap_kg))

        def _dv_km_s(isp_s: float, m_fuel: float) -> float:
            if isp_s <= 0.0 or m_fuel <= 0.0:
                return 0.0
            return round((float(isp_s) * G0_MPS2 * math.log((dry_mass_now + m_fuel) / dry_mass_now)) / 1000.0, 2)

        _RANGE_GATES: tuple[tuple[str, str, float], ...] = (
            ("local_orbit", "Local Orbit", 2.0),
            ("mars", "Mars", 16.0),
            ("earth", "Earth / Luna", 24.0),
            ("jupiter", "Jupiter Belt", 42.0),
            ("saturn", "Saturn Rings", 60.0),
        )

        def _reach_map(dv_km_s: float) -> dict[str, dict[str, Any]]:
            out_r: dict[str, dict[str, Any]] = {}
            for rk, rlabel, req_dv in _RANGE_GATES:
                ok_r = dv_km_s >= req_dv
                est_pct = round(min(100.0, (req_dv / max(0.1, dv_km_s)) * 100.0), 1) if dv_km_s > 0.0 else 100.0
                out_r[rk] = {
                    "label": rlabel,
                    "required_dv_km_s": req_dv,
                    "reachable": ok_r,
                    "est_fuel_pct": est_pct if ok_r else 100.0,
                    "note": f"~{est_pct:.0f}% tank needed" if ok_r else f"Need {req_dv:.0f} km/s dv",
                }
            return out_r

        cur_isp = float(getattr(node.profile, "isp_s", 900.0) or 900.0)
        refit_cost_cr = round(DRIVE_REFIT_COST_MINOR / float(CURRENCY_MINOR_PER_CR), 2)
        drive_profiles_out: list[dict[str, Any]] = []
        for dp_id in list_refittable_drive_profiles():
            dp = get_propulsion_profile(dp_id)
            if dp is None:
                continue
            full_dv = _dv_km_s(float(dp.isp_s), fuel_cap_now)
            cur_fuel_dv = _dv_km_s(float(dp.isp_s), fuel_now)
            drive_profiles_out.append({
                "profile_id": str(dp.profile_id),
                "name": str(dp.name),
                "isp_s": float(dp.isp_s),
                "max_accel_g": float(dp.max_accel_g),
                "cost_cr": 0.0 if dp.profile_id == str(node.profile.profile_id) else refit_cost_cr,
                "equipped": dp.profile_id == str(node.profile.profile_id),
                "current_dv_km_s": cur_fuel_dv,
                "full_tank_dv_km_s": full_dv,
                "reachability": _reach_map(cur_fuel_dv),
                "full_tank_reachability": _reach_map(full_dv),
            })

        range_calc = {
            "current_drive_profile": str(node.profile.profile_id),
            "current_drive_name": str(node.profile.name),
            "main_fuel_kg": round(fuel_now, 1),
            "main_fuel_cap_kg": round(fuel_cap_now, 1),
            "dry_mass_with_cargo_kg": round(dry_mass_now, 1),
            "current_dv_km_s": _dv_km_s(cur_isp, fuel_now),
            "full_tank_dv_km_s": _dv_km_s(cur_isp, fuel_cap_now),
            "reachability": _reach_map(_dv_km_s(cur_isp, fuel_now)),
            "drive_profiles": drive_profiles_out,
        }

        return {
            "ok": True,
            "ship_id": sid_ship,
            "hull_id": hull_id,
            "loadout_id": cur_loadout,
            "drive_profile": str(node.profile.profile_id),
            "weapon_mount": str(getattr(sys_o, "weapon_mount", "FIXED_FORWARD")),
            "weapon_gimbal_deg": float(getattr(sys_o, "weapon_gimbal_deg", 0.0)),
            "ordnance_family": str(getattr(sys_o, "ordnance_family", "")),
            "docked_station_id": dock_st or None,
            "station_faction_id": st_fac,
            "station_faction_name": DRYDOCK_FACTION_NAMES.get(st_fac, st_fac),
            "station_standing": cur_fac_info,
            "account_standing": standing_map,
            "wallet_balance_minor": bal_m,
            "wallet_cr": round(bal_m / float(CURRENCY_MINOR_PER_CR), 2),
            "station_parts_kg": avail_parts_kg,
            "station_repair_units": avail_ru,
            "open_berths": open_berths,
            "quote_revision": int(self.drydock_revision),
            "loadouts": loadout_rows,
            "shipyard_hulls": hull_rows,
            "range_calculator": range_calc,
        }

    def refit_ship_loadout(
        self,
        *,
        ship_id: str,
        loadout_id: str,
        principal_id: str,
        epoch_ns: int,
        command_id: str | None = None,
        quote_revision: int | None = None,
    ) -> dict[str, Any]:
        """Atomically refit a docked ship's Drydock 3.0 loadout preset (zero-sum credits & parts, PU-30)."""
        lid = str(loadout_id or "").strip().lower()
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id,
            command_id,
            {"op": "drydock_refit", "ship_id": str(ship_id), "loadout_id": lid},
        )
        if replay is not None:
            return replay
        sid_ship = str(ship_id)
        node = self.scheduler.nodes.get(sid_ship)
        rec = self.registry.get(sid_ship) if self.registry is not None else None
        if node is None or rec is None or getattr(rec, "actor", None) is None:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "unknown_ship"})
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "ship_destroyed"})
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "must_be_docked"})
        if quote_revision is not None and int(quote_revision) != int(self.drydock_revision):
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": "stale_quote", "current_quote_revision": int(self.drydock_revision),
            })
        if not is_valid_loadout(lid):
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"unknown_loadout:{lid}"})

        sys_o = rec.actor.systems
        hull_id = str(getattr(sys_o, "hull_id", "lab_courier"))
        prev_lid = str(getattr(sys_o, "loadout_id", "standard")).lower()
        if prev_lid == lid:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": True,
                "reason": "already_equipped",
                "ship_id": sid_ship,
                "loadout_id": lid,
                "previous_loadout_id": prev_lid,
                "already_equipped": True,
                "cost_minor": 0,
            })

        base_hull = load_hull(hull_id)
        try:
            fitted = apply_loadout_to_hull(base_hull, lid)
        except ValueError as exc:
            rsn = str(exc)
            if rsn.startswith("loadout_incompatible_hull"):
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "incompatible_hull", "loadout_id": lid, "hull_id": hull_id})
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": rsn})

        st_id = str(node.docked_station_id)
        st_fac = station_faction_id(st_id, self.catalogue)
        st_info = self.get_account_standing(principal_id)[st_fac]
        cost_m, parts_kg, ru, min_st = self._loadout_pricing(lid, int(st_info.get("effective_discount_pct", st_info["discount_pct"])))
        if int(st_info["points"]) < min_st:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False,
                "reason": "reputation_required",
                "faction_id": st_fac,
                "required_standing": min_st,
                "current_standing": int(st_info["points"]),
            })

        old_preset = get_loadout_preset(prev_lid) or LOADOUT_PRESETS["standard"]
        new_preset = get_loadout_preset(lid) or LOADOUT_PRESETS["standard"]
        new_cargo_cap = round(max(50.0, float(node.engineering.cargo_cap_kg) - float(old_preset["cargo_cap_delta_kg"]) + float(new_preset["cargo_cap_delta_kg"])), 2)
        cur_cargo_kg = self.recompute_ship_cargo_mass(sid_ship)
        if cur_cargo_kg > new_cargo_cap + 1e-3:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False,
                "reason": "cargo_exceeds_new_hold_cap",
                "cargo_mass_kg": round(cur_cargo_kg, 2),
                "new_cargo_cap_kg": new_cargo_cap,
            })
        if self.boarded_passengers_fn is not None:
            from ..hulls.schema import CABIN_CLASS_RANK, hull_cabin_class, hull_hab_berths
            new_hab = int(fitted.get("hab_berths", hull_hab_berths(fitted)))
            cur_pax = int(self.boarded_passengers_fn(sid_ship))
            if cur_pax > new_hab:
                return self._store_command_result(principal_id, cid_k, dig, {
                    "ok": False,
                    "reason": "passengers_exceed_new_hab_berths",
                    "boarded_pax": cur_pax,
                    "new_hab_berths": new_hab,
                })
            req_fn = getattr(self, "required_cabin_class_fn", None)
            if req_fn is not None:
                req_cls = req_fn(sid_ship)
                new_cls = hull_cabin_class(fitted)
                if req_cls and int(CABIN_CLASS_RANK.get(new_cls, 2)) < int(CABIN_CLASS_RANK.get(str(req_cls), 2)):
                    return self._store_command_result(principal_id, cid_k, dig, {
                        "ok": False,
                        "reason": "passengers_require_higher_cabin_class",
                        "required_cabin_class": str(req_cls),
                        "new_cabin_class": new_cls,
                    })

        payer_wid = self.account_wallet_id(principal_id)
        self.ensure_wallet(payer_wid, owner_account_id=principal_id)
        st_wid = f"wallet_station_{st_id}"
        self.ensure_wallet(st_wid, owner_entity_id=st_id)
        if cost_m > 0 and int(self.wallets[payer_wid]["balance_minor"]) < cost_m:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False,
                "reason": "insufficient_funds",
                "required_minor": cost_m,
                "balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
            })
        parts_m = int(round(parts_kg * MINOR_PER_UNIT))
        ru_m = int(round(ru * MINOR_PER_UNIT))
        if parts_m > 0 and self.available_stock_minor(st_id, "machine_parts_kg") < parts_m:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": "station_insufficient_build_materials", "station_id": st_id, "commodity_id": "machine_parts_kg",
            })
        if ru_m > 0 and self.available_stock_minor(st_id, "repair_units") < ru_m:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": "station_insufficient_build_materials", "station_id": st_id, "commodity_id": "repair_units",
            })

        seq = self._next_seq()
        sref = f"drydock_refit:{self.universe_id}:{st_id}:{sid_ship}:{lid}:{seq}"
        if cost_m > 0:
            ok_m, err_m = self._transfer_money(
                debit_wallet_id=payer_wid,
                credit_wallet_id=st_wid,
                amount_minor=cost_m,
                settlement_ref=sref,
                reason=f"drydock_refit:{lid}",
                epoch_ns=int(epoch_ns),
            )
            if not ok_m:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": err_m or "payment_failed"})
        for cid, qm in (("machine_parts_kg", parts_m), ("repair_units", ru_m)):
            if qm <= 0:
                continue
            slot = self.inventory[(st_id, cid)]
            slot.quantity_minor = max(0, slot.quantity_minor - qm)
            self.service_consumed_minor[cid] = self.service_consumed_minor.get(cid, 0) + qm
            self._record_commodity_move(
                movement_id=f"ddrefit_{seq}_{cid}",
                commodity_id=cid,
                source_entity_id=st_id,
                dest_entity_id=sid_ship,
                quantity_minor=qm,
                reason=f"drydock_refit:{lid}",
                epoch_ns=int(epoch_ns),
            )

        node.engineering.dry_mass_kg = round(max(400.0, float(node.engineering.dry_mass_kg) - float(old_preset["dry_mass_delta_kg"]) + float(new_preset["dry_mass_delta_kg"])), 2)
        node.engineering.main_fuel_cap_kg = round(max(100.0, float(node.engineering.main_fuel_cap_kg) - float(old_preset["main_fuel_cap_delta_kg"]) + float(new_preset["main_fuel_cap_delta_kg"])), 2)
        node.engineering.rcs_fuel_cap_kg = round(max(20.0, float(node.engineering.rcs_fuel_cap_kg) - float(old_preset["rcs_fuel_cap_delta_kg"]) + float(new_preset["rcs_fuel_cap_delta_kg"])), 2)
        node.engineering.cargo_cap_kg = new_cargo_cap
        node.engineering.main_fuel_kg = round(min(node.engineering.main_fuel_kg, node.engineering.main_fuel_cap_kg), 6)
        node.engineering.rcs_fuel_kg = round(min(node.engineering.rcs_fuel_kg, node.engineering.rcs_fuel_cap_kg), 6)

        old_ord_fam = str(getattr(sys_o, "ordnance_family", "")).lower()
        new_ord_fam = str(fitted.get("ordnance_family", "")).lower()
        sys_o.loadout_id = lid
        sys_o.dry_mass_kg = node.engineering.dry_mass_kg
        sys_o.cargo_cap_kg = node.engineering.cargo_cap_kg
        sys_o.weapon_mount = str(fitted.get("weapon_mount", "FIXED_FORWARD"))
        sys_o.weapon_gimbal_deg = float(fitted.get("weapon_gimbal_deg", 0.0))
        sys_o.railgun_ammo_cap = int(fitted.get("railgun_ammo_cap", 0))
        sys_o.torpedo_ammo_cap = int(fitted.get("torpedo_ammo_cap", 0))
        cm_cap = max(0, int((fitted.get("hardpoints") or {}).get("cm_racks", 0)))
        if cm_cap > 0:
            sys_o.cm_ammo_cap = cm_cap
        sys_o.railgun_damage = float(fitted.get("railgun_damage", getattr(sys_o, "railgun_damage", 0.65)))
        sys_o.railgun_recoil_ns = float(fitted.get("railgun_recoil_ns", getattr(sys_o, "railgun_recoil_ns", 180.0)))
        sys_o.ordnance_family = new_ord_fam
        sys_o.ordnance_variant = str(fitted.get("ordnance_variant", ""))
        sys_o.ordnance_ammo_cap = int(fitted.get("ordnance_ammo_cap", 0))
        sys_o.railgun_ammo = min(int(sys_o.railgun_ammo), int(sys_o.railgun_ammo_cap))
        sys_o.torpedo_ammo = min(int(sys_o.torpedo_ammo), int(sys_o.torpedo_ammo_cap))
        sys_o.cm_ammo = min(int(sys_o.cm_ammo), int(sys_o.cm_ammo_cap))
        if new_ord_fam != old_ord_fam:
            sys_o.ordnance_ammo = 0
        else:
            sys_o.ordnance_ammo = min(int(getattr(sys_o, "ordnance_ammo", 0)), int(sys_o.ordnance_ammo_cap))

        ship_cfg = rec.manifest.setdefault("ship_cfg", {})
        if isinstance(ship_cfg, dict):
            ship_cfg["loadout"] = lid
        rec.revision += 1
        self.drydock_revision += 1

        rcpt_id = f"ddrcpt_{sid_ship}_{seq}"
        receipt = {
            "receipt_id": rcpt_id,
            "settlement_ref": sref,
            "kind": "DRYDOCK_REFIT",
            "ship_id": sid_ship,
            "station_id": st_id,
            "account_id": str(principal_id),
            "previous_loadout_id": prev_lid,
            "loadout_id": lid,
            "cost_minor": cost_m,
            "cost_cr": round(cost_m / float(CURRENCY_MINOR_PER_CR), 2),
            "parts_kg": parts_kg,
            "repair_units": ru,
            "epoch_ns": int(epoch_ns),
        }
        self.custody_receipts[sref] = receipt
        self._dirty_sql = True
        if self.on_service_applied:
            self.on_service_applied(sid_ship)
        elif self.on_trade_mutated:
            self.on_trade_mutated(sid_ship, True)
        return self._store_command_result(principal_id, cid_k, dig, {
            "ok": True,
            "reason": "drydock_refit_complete",
            "ship_id": sid_ship,
            "station_id": st_id,
            "previous_loadout_id": prev_lid,
            "loadout_id": lid,
            "weapon_mount": sys_o.weapon_mount,
            "weapon_gimbal_deg": sys_o.weapon_gimbal_deg,
            "ordnance_family": sys_o.ordnance_family,
            "cargo_cap_kg": node.engineering.cargo_cap_kg,
            "dry_mass_kg": node.engineering.dry_mass_kg,
            "cost_minor": cost_m,
            "cost_cr": round(cost_m / float(CURRENCY_MINOR_PER_CR), 2),
            "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
            "receipt": receipt,
        })

    def charge_shipyard_purchase(
        self,
        *,
        buyer_ship_id: str,
        hull_id: str,
        station_id: str,
        principal_id: str,
        epoch_ns: int,
        new_ship_id: str,
    ) -> dict[str, Any]:
        """Atomically charge discounted zero-sum credits & finite station materials for a new shipyard hull (PU-30)."""
        sid = str(station_id)
        if sid not in self.catalogue.stations:
            return {"ok": False, "reason": "unknown_station"}
        if not is_valid_hull(hull_id):
            return {"ok": False, "reason": f"unknown_hull:{hull_id}"}
        hd = load_hull(hull_id)
        st_fac = station_faction_id(sid, self.catalogue)
        st_info = self.get_account_standing(principal_id)[st_fac]
        cost_m, parts_kg, ru, min_st = self._hull_pricing(hull_id, hd, int(st_info.get("effective_discount_pct", st_info["discount_pct"])))
        if int(st_info["points"]) < min_st:
            return {
                "ok": False,
                "reason": "reputation_required",
                "faction_id": st_fac,
                "required_standing": min_st,
                "current_standing": int(st_info["points"]),
            }
        payer_wid = self.account_wallet_id(principal_id)
        self.ensure_wallet(payer_wid, owner_account_id=principal_id)
        st_wid = f"wallet_station_{sid}"
        self.ensure_wallet(st_wid, owner_entity_id=sid)
        if int(self.wallets[payer_wid]["balance_minor"]) < cost_m:
            return {
                "ok": False,
                "reason": "insufficient_funds",
                "required_minor": cost_m,
                "balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
            }
        parts_m = int(round(parts_kg * MINOR_PER_UNIT))
        ru_m = int(round(ru * MINOR_PER_UNIT))
        if self.available_stock_minor(sid, "machine_parts_kg") < parts_m or self.available_stock_minor(sid, "repair_units") < ru_m:
            return {
                "ok": False,
                "reason": "station_insufficient_build_materials",
                "station_id": sid,
                "required_machine_parts_kg": parts_kg,
                "required_repair_units": ru,
            }
        seq = self._next_seq()
        sref = f"shipyard_purchase:{self.universe_id}:{sid}:{new_ship_id}:{seq}"
        ok_m, err_m = self._transfer_money(
            debit_wallet_id=payer_wid,
            credit_wallet_id=st_wid,
            amount_minor=cost_m,
            settlement_ref=sref,
            reason=f"shipyard_purchase:{hull_id}",
            epoch_ns=int(epoch_ns),
        )
        if not ok_m:
            return {"ok": False, "reason": err_m or "payment_failed"}
        for cid, qm in (("machine_parts_kg", parts_m), ("repair_units", ru_m)):
            slot = self.inventory[(sid, cid)]
            slot.quantity_minor = max(0, slot.quantity_minor - qm)
            self.service_consumed_minor[cid] = self.service_consumed_minor.get(cid, 0) + qm
            self._record_commodity_move(
                movement_id=f"sybuy_{seq}_{cid}",
                commodity_id=cid,
                source_entity_id=sid,
                dest_entity_id=str(new_ship_id),
                quantity_minor=qm,
                reason=f"shipyard_purchase:{hull_id}",
                epoch_ns=int(epoch_ns),
            )
        rcpt_id = f"syrcpt_{new_ship_id}_{seq}"
        receipt = {
            "receipt_id": rcpt_id,
            "settlement_ref": sref,
            "kind": "SHIPYARD_PURCHASE",
            "ship_id": str(new_ship_id),
            "buyer_ship_id": str(buyer_ship_id),
            "hull_id": str(hull_id),
            "station_id": sid,
            "account_id": str(principal_id),
            "cost_minor": cost_m,
            "cost_cr": round(cost_m / float(CURRENCY_MINOR_PER_CR), 2),
            "discount_pct": int(st_info["discount_pct"]),
            "parts_kg": parts_kg,
            "repair_units": ru,
            "epoch_ns": int(epoch_ns),
        }
        self.custody_receipts[sref] = receipt
        self.drydock_revision += 1
        self._dirty_sql = True
        return {
            "ok": True,
            "cost_minor": cost_m,
            "cost_cr": round(cost_m / float(CURRENCY_MINOR_PER_CR), 2),
            "discount_pct": int(st_info["discount_pct"]),
            "machine_parts_consumed_kg": parts_kg,
            "repair_units_consumed": ru,
            "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
            "receipt": receipt,
        }

    @property
    def stocks(self) -> dict[str, dict[str, float]]:
        """Compatibility view mapping station_id -> {commodity_id: float_units}."""
        out: dict[str, dict[str, float]] = {}
        for (eid, cid), slot in self.inventory.items():
            out.setdefault(eid, {})[cid] = round(slot.quantity_minor / float(MINOR_PER_UNIT), 6)
        return out

    def company_available_stock_minor(self, station_id: str, company_id: str, commodity_id: str) -> int:
        sid = str(station_id)
        cid_co = str(company_id)
        comm = str(commodity_id)
        total = int(self.company_storage.get((sid, cid_co, comm), 0))
        res_out = sum(
            int(r.get("quantity_minor", 0))
            for r in self.company_reservations.values()
            if r.get("status") == "ACTIVE"
            and r.get("direction") == "OUT"
            and r.get("station_id") == sid
            and r.get("company_id") == cid_co
            and r.get("commodity_id") == comm
        )
        return max(0, total - res_out)

    def reserve_company_stock(
        self,
        *,
        res_id: str,
        station_id: str,
        company_id: str,
        commodity_id: str,
        quantity_minor: int,
        ship_id: str,
        route_id: str,
        direction: str = "OUT",
    ) -> tuple[bool, str | None]:
        q = int(quantity_minor)
        if q <= 0 or commodity_id not in self.commodity_specs:
            return False, "invalid_reservation"
        if direction == "OUT" and self.company_available_stock_minor(station_id, company_id, commodity_id) < q:
            return False, "insufficient_company_stock"
        self.company_reservations[str(res_id)] = {
            "res_id": str(res_id),
            "station_id": str(station_id),
            "company_id": str(company_id),
            "commodity_id": str(commodity_id),
            "ship_id": str(ship_id),
            "route_id": str(route_id),
            "direction": str(direction).upper(),
            "quantity_minor": q,
            "status": "ACTIVE",
        }
        self._dirty_sql = True
        return True, None

    def consume_company_reservation(
        self,
        *,
        res_id: str,
        ship_id: str,
        owner_account_id: str,
        epoch_ns: int,
    ) -> dict[str, Any]:
        rec = self.company_reservations.get(str(res_id))
        if rec is None or rec.get("status") != "ACTIVE":
            return {"ok": False, "reason": "reservation_not_active"}
        st_id = str(rec["station_id"])
        co_id = str(rec["company_id"])
        comm = str(rec["commodity_id"])
        q = int(rec["quantity_minor"])
        key = (st_id, co_id, comm)
        cur = int(self.company_storage.get(key, 0))
        if cur < q:
            return {"ok": False, "reason": "insufficient_company_stock"}
        spec = self.commodity_specs[comm]
        if self.ship_free_cargo_kg(ship_id) + 1e-6 < q * spec.kg_per_minor_unit:
            return {"ok": False, "reason": "insufficient_ship_hold"}
        self.company_storage[key] = cur - q
        if self.company_storage[key] <= 0:
            self.company_storage.pop(key, None)
        rec["status"] = "CONSUMED"
        lot = CargoLot(
            lot_id=f"lot_co_{uuid.uuid4().hex[:8]}",
            commodity_id=comm,
            quantity_minor=q,
            custodian_entity_id=str(ship_id),
            owner_account_id=str(owner_account_id),
            status="HOLD",
            created_ns=int(epoch_ns),
            updated_ns=int(epoch_ns),
        )
        self.cargo_lots[lot.lot_id] = lot
        self._track_lot(lot)
        self.recompute_ship_cargo_mass(ship_id)
        self._record_commodity_move(
            movement_id=f"costk_out_{uuid.uuid4().hex[:10]}",
            commodity_id=comm,
            source_entity_id=f"company:{co_id}@{st_id}",
            dest_entity_id=str(ship_id),
            quantity_minor=q,
            reason="company_stock_load",
            epoch_ns=int(epoch_ns),
        )
        self._dirty_sql = True
        return {"ok": True, "lot_id": lot.lot_id, "moved_kg": round(q * spec.kg_per_minor_unit, 2)}

    def release_company_reservations_for_ship(self, ship_id: str, *, route_id: str | None = None) -> int:
        sid = str(ship_id)
        released = 0
        for rec in self.company_reservations.values():
            if rec.get("status") != "ACTIVE" or rec.get("ship_id") != sid:
                continue
            if route_id is not None and rec.get("route_id") != str(route_id):
                continue
            rec["status"] = "RELEASED"
            released += 1
        if released:
            self._dirty_sql = True
        return released

    def transfer_ship_company_stock(
        self,
        *,
        ship_id: str,
        company_id: str,
        commodity_id: str,
        quantity_minor: int,
        direction: str,
        principal_id: str,
        epoch_ns: int,
    ) -> dict[str, Any]:
        """Physically move conserved cargo between docked ship hold and shared company station stock."""
        sid = str(ship_id)
        node = self.scheduler.nodes.get(sid)
        if node is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return {"ok": False, "reason": "must_be_docked", "http_status": 400}
        st_id = str(node.docked_station_id)
        co_id = str(company_id)
        comm = str(commodity_id)
        q = int(quantity_minor)
        if comm not in self.commodity_specs or q <= 0:
            return {"ok": False, "reason": "invalid_transfer", "http_status": 400}
        spec = self.commodity_specs[comm]
        key = (st_id, co_id, comm)

        if direction.upper() == "DEPOSIT":
            owned_lots = [
                l for l in sorted(self.cargo_lots.values(), key=lambda x: x.lot_id)
                if l.custodian_entity_id == sid and l.commodity_id == comm and l.contract_id is None and l.status == "HOLD" and l.quantity_minor > 0
            ]
            total_avail = sum(l.quantity_minor for l in owned_lots)
            if total_avail < q:
                return {"ok": False, "reason": "insufficient_ship_cargo", "aboard_minor": total_avail, "http_status": 400}
            rem = q
            for l in owned_lots:
                take = min(rem, l.quantity_minor)
                l.quantity_minor -= take
                l.updated_ns = int(epoch_ns)
                if l.quantity_minor <= 0:
                    l.status = "DELIVERED"
                rem -= take
                if rem <= 0:
                    break
            self.company_storage[key] = int(self.company_storage.get(key, 0)) + q
            self.recompute_ship_cargo_mass(sid)
            self._record_commodity_move(
                movement_id=f"costk_in_{uuid.uuid4().hex[:10]}",
                commodity_id=comm,
                source_entity_id=sid,
                dest_entity_id=f"company:{co_id}@{st_id}",
                quantity_minor=q,
                reason="company_stock_deposit",
                epoch_ns=int(epoch_ns),
            )
            self._dirty_sql = True
            return {"ok": True, "direction": "DEPOSIT", "station_id": st_id, "commodity_id": comm, "moved_kg": round(q * spec.kg_per_minor_unit, 2)}

        if direction.upper() == "WITHDRAW":
            avail_m = self.company_available_stock_minor(st_id, co_id, comm)
            if avail_m < q:
                return {"ok": False, "reason": "insufficient_company_stock", "available_minor": avail_m, "http_status": 400}
            if self.ship_free_cargo_kg(sid) + 1e-6 < q * spec.kg_per_minor_unit:
                return {"ok": False, "reason": "insufficient_ship_hold", "http_status": 400}
            self.company_storage[key] = int(self.company_storage.get(key, 0)) - q
            if self.company_storage[key] <= 0:
                self.company_storage.pop(key, None)
            lot = CargoLot(
                lot_id=f"lot_co_{uuid.uuid4().hex[:8]}",
                commodity_id=comm,
                quantity_minor=q,
                custodian_entity_id=sid,
                owner_account_id=str(principal_id),
                status="HOLD",
                created_ns=int(epoch_ns),
                updated_ns=int(epoch_ns),
            )
            self.cargo_lots[lot.lot_id] = lot
            self._track_lot(lot)
            self.recompute_ship_cargo_mass(sid)
            self._record_commodity_move(
                movement_id=f"costk_wd_{uuid.uuid4().hex[:10]}",
                commodity_id=comm,
                source_entity_id=f"company:{co_id}@{st_id}",
                dest_entity_id=sid,
                quantity_minor=q,
                reason="company_stock_withdraw",
                epoch_ns=int(epoch_ns),
            )
            self._dirty_sql = True
            return {"ok": True, "direction": "WITHDRAW", "station_id": st_id, "commodity_id": comm, "moved_kg": round(q * spec.kg_per_minor_unit, 2)}

        return {"ok": False, "reason": f"invalid_direction:{direction}", "http_status": 400}

    def reserve_maintenance_parts(
        self,
        *,
        order_id: str,
        station_id: str,
        parts_minor: dict[str, int],
    ) -> tuple[bool, str | None]:
        """Atomically hold finite station spares for a maintenance work order (zero double-allocation)."""
        oid = str(order_id)
        sid = str(station_id)
        for cid, qty_m in parts_minor.items():
            q = int(qty_m)
            if q <= 0:
                continue
            if cid not in self.commodity_specs:
                return False, f"unknown_commodity:{cid}"
            if self.available_stock_minor(sid, cid) < q:
                return False, f"station_insufficient_spares:{cid}"
        for cid, qty_m in parts_minor.items():
            q = int(qty_m)
            if q <= 0:
                continue
            slot = self.inventory[(sid, cid)]
            slot.quantity_minor -= q
            self.maintenance_reserved_minor[(oid, sid, cid)] = self.maintenance_reserved_minor.get((oid, sid, cid), 0) + q
        self._dirty_sql = True
        return True, None

    def consume_maintenance_parts(
        self,
        *,
        order_id: str,
        ship_id: str,
        epoch_ns: int,
        reason: str = "maintenance_overhaul",
    ) -> dict[str, int]:
        """Consume previously reserved maintenance spares into the ship overhaul conservation ledger."""
        oid = str(order_id)
        consumed: dict[str, int] = {}
        for key in [k for k in self.maintenance_reserved_minor if k[0] == oid]:
            qty_m = int(self.maintenance_reserved_minor.pop(key, 0))
            if qty_m <= 0:
                continue
            _, sid, cid = key
            self.service_consumed_minor[cid] = self.service_consumed_minor.get(cid, 0) + qty_m
            consumed[cid] = consumed.get(cid, 0) + qty_m
            self._record_commodity_move(
                movement_id=f"maint_{uuid.uuid4().hex[:10]}",
                commodity_id=cid,
                source_entity_id=sid,
                dest_entity_id=str(ship_id),
                quantity_minor=qty_m,
                reason=reason,
                epoch_ns=int(epoch_ns),
            )
        if consumed:
            self._dirty_sql = True
        return consumed

    def release_maintenance_parts(self, *, order_id: str) -> dict[str, int]:
        """Return unused reserved maintenance spares back into public station stock."""
        oid = str(order_id)
        released: dict[str, int] = {}
        for key in [k for k in self.maintenance_reserved_minor if k[0] == oid]:
            qty_m = int(self.maintenance_reserved_minor.pop(key, 0))
            if qty_m <= 0:
                continue
            _, sid, cid = key
            slot = self.inventory.get((sid, cid))
            if slot is not None:
                slot.quantity_minor += qty_m
                slot.capacity_minor = max(slot.capacity_minor, slot.quantity_minor)
            released[cid] = released.get(cid, 0) + qty_m
        if released:
            self._dirty_sql = True
        return released

    def apply_recipe_exchange(
        self,
        *,
        station_id: str,
        recipe_id: str,
        inputs_minor: dict[str, int],
        outputs_minor: dict[str, int],
        epoch_ns: int,
        extraction_source: str = "",
        extraction_mass_minor: int = 0,
    ) -> tuple[bool, str]:
        """Atomically execute a station production recipe using finite unreserved stock, finite reserves & bounded storage."""
        sid = str(station_id)
        ext_src = str(extraction_source or "").strip()
        ext_m = max(0, int(extraction_mass_minor or 0))
        if ext_src and ext_m > 0:
            rkey = (sid, ext_src)
            if rkey in self.station_reserves and self.station_reserves[rkey] < ext_m:
                return False, "BLOCKED_RESERVE"
        for cid, req in inputs_minor.items():
            if cid not in COMMODITY_SPECS or req <= 0:
                continue
            if self.available_stock_minor(sid, cid) < req:
                return False, "BLOCKED_INPUT"
        for cid, out_m in outputs_minor.items():
            if cid not in COMMODITY_SPECS or out_m <= 0:
                continue
            if self.available_capacity_minor(sid, cid) < out_m:
                return False, "BLOCKED_CAP"
        if ext_src and ext_m > 0:
            rkey = (sid, ext_src)
            if rkey not in self.station_reserves:
                # Lazy finite reserve initialization for custom/dynamic recipes
                init_r = max(ext_m * 1_000, 40_000 * MINOR_PER_UNIT)
                self.station_reserves[rkey] = init_r
                self.baseline_station_reserves_minor[rkey] = init_r
                self.reserve_extracted_minor[rkey] = 0
            self.station_reserves[rkey] -= ext_m
            self.reserve_extracted_minor[rkey] = self.reserve_extracted_minor.get(rkey, 0) + ext_m
        for cid, req in inputs_minor.items():
            if cid not in COMMODITY_SPECS or req <= 0:
                continue
            self.inventory[(sid, cid)].quantity_minor -= req
            self.recipe_consumed_minor[cid] = self.recipe_consumed_minor.get(cid, 0) + req
            self._record_commodity_move(
                movement_id=f"rcp_in_{sid}_{recipe_id}_{self._next_seq()}_{uuid.uuid4().hex[:6]}",
                commodity_id=cid,
                source_entity_id=sid,
                dest_entity_id=None,
                quantity_minor=req,
                reason=f"recipe_consume:{recipe_id}",
                epoch_ns=epoch_ns,
            )
        for cid, out_m in outputs_minor.items():
            if cid not in COMMODITY_SPECS or out_m <= 0:
                continue
            slot = self.inventory[(sid, cid)]
            slot.quantity_minor += out_m
            self.recipe_produced_minor[cid] = self.recipe_produced_minor.get(cid, 0) + out_m
            self._record_commodity_move(
                movement_id=f"rcp_out_{sid}_{recipe_id}_{self._next_seq()}_{uuid.uuid4().hex[:6]}",
                commodity_id=cid,
                source_entity_id=None,
                dest_entity_id=sid,
                quantity_minor=out_m,
                reason=f"recipe_produce:{recipe_id}",
                epoch_ns=epoch_ns,
            )
        self._dirty_sql = True
        return True, "COMPLETED"

    def consume_station_upkeep(
        self,
        *,
        station_id: str,
        commodity_id: str,
        quantity_minor: int,
        epoch_ns: int,
        reason: str = "station_upkeep",
    ) -> int:
        """Consume finite unreserved station upkeep inventory strictly capped by availability (never < 0)."""
        avail = self.available_stock_minor(str(station_id), str(commodity_id))
        taken = min(max(0, int(quantity_minor)), avail)
        if taken <= 0:
            return 0
        self.inventory[(str(station_id), str(commodity_id))].quantity_minor -= taken
        self.upkeep_consumed_minor[str(commodity_id)] = self.upkeep_consumed_minor.get(str(commodity_id), 0) + taken
        self._record_commodity_move(
            movement_id=f"upk_{station_id}_{commodity_id}_{self._next_seq()}_{uuid.uuid4().hex[:6]}",
            commodity_id=str(commodity_id),
            source_entity_id=str(station_id),
            dest_entity_id=None,
            quantity_minor=taken,
            reason=reason,
            epoch_ns=epoch_ns,
        )
        self._dirty_sql = True
        return taken

    def create_dynamic_contract(
        self,
        *,
        title: str,
        source_station_id: str,
        dest_station_id: str,
        commodity_id: str,
        quantity_minor: int,
        reward_minor: int,
        deadline_ns: int,
        mission_kind: str = "CARGO",
        source: str = "DEMAND",
        epoch_ns: int = 0,
        contract_type: str = "FREIGHT",
        demand_tier: str = "",
        partial_policy: str | None = None,
        allow_partial: bool = False,
        pricing_breakdown: dict[str, Any] | None = None,
        price_drivers: list[str] | None = None,
    ) -> FreightContract | None:
        if commodity_id not in self.commodity_specs or quantity_minor <= 0 or reward_minor <= 0:
            return None
        if source_station_id not in self.catalogue.stations or dest_station_id not in self.catalogue.stations:
            return None
        issuer_wid = f"wallet_station_{dest_station_id}"
        self.ensure_wallet(issuer_wid)
        if int(self.wallets[issuer_wid]["balance_minor"]) < int(reward_minor):
            return None
        spec = self.commodity_specs[commodity_id]
        cid = f"ctr_{source.lower()}_{source_station_id[:6]}_{dest_station_id[:6]}_{self._next_seq()}_{uuid.uuid4().hex[:4]}"
        ctype = str(contract_type or "FREIGHT").upper()
        if ctype not in VALID_CONTRACT_TYPES:
            ctype = "FREIGHT"
        eff_policy = str(partial_policy).upper() if partial_policy else ("PRO_RATA" if allow_partial else "ALL_OR_NOTHING")
        if eff_policy not in ("ALL_OR_NOTHING", "PRO_RATA"):
            eff_policy = "ALL_OR_NOTHING"
        pb = dict(pricing_breakdown) if isinstance(pricing_breakdown, dict) else {}
        pd = list(price_drivers) if isinstance(price_drivers, list) else list(pb.get("price_drivers", []))
        ctr = FreightContract(
            contract_id=cid,
            title=str(title),
            source_station_id=str(source_station_id),
            dest_station_id=str(dest_station_id),
            commodity_id=str(commodity_id),
            quantity_minor=int(quantity_minor),
            reward_minor=int(reward_minor),
            deadline_ns=int(deadline_ns),
            partial_policy=eff_policy,
            issuer_wallet_id=issuer_wid,
            mission_kind=str(mission_kind).upper(),
            source=str(source).upper(),
            contract_type=ctype,
            demand_tier=str(demand_tier or spec.demand_tier),
            allow_partial=(eff_policy == "PRO_RATA"),
            pricing_breakdown=pb,
            price_drivers=pd,
        )
        self.contracts[cid] = ctr
        self._dirty_sql = True
        return ctr

    # --- Conservation & Reconciliation Audit ---
    def reconcile_ledger(self) -> dict[str, Any]:
        """Verify strict wallet / escrow / commodity ledger conservation invariants."""
        total_wallet_minor = sum(int(w["balance_minor"]) for w in self.wallets.values())
        neg_inv = [k for k, v in self.inventory.items() if v.quantity_minor < 0 or v.quantity_minor > v.capacity_minor]
        neg_wallets = [wid for wid, w in self.wallets.items() if int(w["balance_minor"]) < 0]
        locked_escrow = sum(max(0, e.amount_minor - e.released_minor - e.refunded_minor) for e in self.escrows.values() if e.status == "LOCKED")
        escrow_bal = int(self.wallets.get("wallet_escrow", {}).get("balance_minor", 0))
        seed_bal_ok = (self.seed_capital_minor <= 0) or (total_wallet_minor == int(self.seed_capital_minor))
        comm_deltas: dict[str, int] = {}
        for cid in self.commodity_specs:
            expected_m = (
                self.baseline_inventory_minor.get(cid, 0)
                + self.recipe_produced_minor.get(cid, 0)
                + self.salvage_recovered_minor.get(cid, 0)
                + self.mined_extracted_minor.get(cid, 0)
                - self.recipe_consumed_minor.get(cid, 0)
                - self.upkeep_consumed_minor.get(cid, 0)
                - self.service_consumed_minor.get(cid, 0)
                - self.lost_cargo_minor.get(cid, 0)
            )
            inv_now = sum(s.quantity_minor for (_, c), s in self.inventory.items() if c == cid)
            ship_now = sum(
                l.quantity_minor for l in self.cargo_lots.values()
                if l.commodity_id == cid and l.status in ("HOLD", "RESERVED", "TRANSIT")
            )
            hangar_now = sum(
                int(qty) for (_sid, _aid, c), qty in self.hangar_storage.items() if c == cid
            )
            refining_now = sum(
                int(qty)
                for job in self.refinery_jobs.values()
                if job.status == "IN_PROGRESS"
                for c, qty in job.inputs_minor.items()
                if c == cid
            )
            maint_res_now = sum(
                int(qty) for (_oid, _sid, c), qty in self.maintenance_reserved_minor.items() if c == cid
            )
            company_now = sum(
                int(qty) for (_sid, _co, c), qty in self.company_storage.items() if c == cid
            )
            diff = (inv_now + ship_now + hangar_now + refining_now + maint_res_now + company_now) - expected_m
            if diff != 0:
                comm_deltas[cid] = diff
        neg_hangar = [k for k, v in self.hangar_storage.items() if int(v) < 0]
        neg_company = [k for k, v in self.company_storage.items() if int(v) < 0]
        neg_maint_res = [k for k, v in self.maintenance_reserved_minor.items() if int(v) < 0]
        comm_ok = (len(comm_deltas) == 0) and (len(neg_hangar) == 0) and (len(neg_company) == 0) and (len(neg_maint_res) == 0) and (self.phantom_replenishments == 0)
        reserve_deltas: dict[str, int] = {}
        neg_reserves: list[str] = []
        for rkey, base_m in self.baseline_station_reserves_minor.items():
            rem_m = int(self.station_reserves.get(rkey, 0))
            ext_m = int(self.reserve_extracted_minor.get(rkey, 0))
            label = f"{rkey[0]}::{rkey[1]}"
            if rem_m < 0 or ext_m < 0:
                neg_reserves.append(label)
            if (rem_m + ext_m) != int(base_m):
                reserve_deltas[label] = (rem_m + ext_m) - int(base_m)
        reserve_ok = (len(reserve_deltas) == 0) and (len(neg_reserves) == 0)
        return {
            "ok": (not neg_inv and not neg_wallets and locked_escrow == escrow_bal and seed_bal_ok and comm_ok and reserve_ok),
            "total_wallet_minor": total_wallet_minor,
            "seed_capital_minor": int(self.seed_capital_minor),
            "escrow_balance_minor": escrow_bal,
            "locked_escrow_minor": locked_escrow,
            "settlement_count": len(self.money_ledger),
            "movement_count": len(self.commodity_ledger),
            "negative_inventory": neg_inv,
            "negative_wallets": neg_wallets,
            "commodity_conservation_ok": comm_ok,
            "commodity_discrepancies_minor": comm_deltas,
            "reserve_conservation_ok": reserve_ok,
            "reserve_discrepancies_minor": reserve_deltas,
            "phantom_replenishments": int(self.phantom_replenishments),
        }

    # --- Serialization & SQLite Table Synchronization ---
    def finalize_sqlite_commit(self) -> None:
        """Apply staged SQLite row/ledger caches only AFTER outer transaction COMMIT succeeds."""
        pending = getattr(self, "_pending_sql_commit", None)
        if not pending:
            return
        self._pending_sql_commit = None
        hwm_key, new_m_hwm, new_c_hwm, ctr_updates, lot_updates, job_updates, esc_updates = pending
        hwm_map = getattr(self, "_sql_ledger_hwm", None)
        if hwm_map is None:
            hwm_map = {}
            self._sql_ledger_hwm = hwm_map
        hwm_map[hwm_key] = (new_m_hwm, new_c_hwm)
        row_cache_all = getattr(self, "_sql_row_cache", None)
        if row_cache_all is not None and hwm_key in row_cache_all:
            rc = row_cache_all[hwm_key]
            for cid_u, sig_u in ctr_updates:
                rc["contracts"][cid_u] = sig_u
            for lid_u, sig_u in lot_updates:
                rc["cargo_lots"][lid_u] = sig_u
            for jid_u, sig_u in job_updates:
                rc["transfer_jobs"][jid_u] = sig_u
            for ecid_u, sig_u in esc_updates:
                rc["escrows"][ecid_u] = sig_u
        self._dirty_sql = False
        self._pruned_contract_ids = []
        self._pruned_job_ids = []
        self._pruned_reservation_ids = []
        self._pruned_lot_ids = []

    def discard_sqlite_commit(self) -> None:
        """Discard staged SQLite caches on transaction ROLLBACK so next save retries cleanly."""
        self._pending_sql_commit = None
        self._dirty_sql = True

    def sync_to_sqlite(self, conn: sqlite3.Connection, universe_id: str, *, defer_cache_commit: bool = False) -> None:
        """Persist authoritative commerce tables into SQLite STRICT tables inside active transaction (batched)."""
        uid = str(universe_id)
        conn.executemany(
            """
            INSERT INTO commodities(universe_id, commodity_id, name, unit, kg_per_minor_unit)
            VALUES(?,?,?,?,?)
            ON CONFLICT(universe_id, commodity_id) DO UPDATE SET name=excluded.name, unit=excluded.unit, kg_per_minor_unit=excluded.kg_per_minor_unit
            """,
            [(uid, cid, spec.name, spec.unit, spec.kg_per_minor_unit) for cid, spec in COMMODITY_SPECS.items()],
        )
        # Ensure station entities exist in `entities` so inventory FK holds cleanly
        conn.executemany(
            """
            INSERT INTO entities(universe_id, entity_id, kind, lifecycle, faction, created_ns, manifest_json)
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(universe_id, entity_id) DO NOTHING
            """,
            [
                (uid, sid, "STATION", "ACTIVE", st.faction or None, 0, json.dumps({"station_id": sid}))
                for sid, st in self.catalogue.stations.items()
            ],
        )
        # Single lookup of known entities replaces 500+ per-row SELECT 1 queries
        known_entities = {
            str(row[0]) for row in conn.execute("SELECT entity_id FROM entities WHERE universe_id=?", (uid,)).fetchall()
        }
        inv_rows: list[tuple[Any, ...]] = []
        synced_inv: set[tuple[str, str]] = set()
        for (eid, cid), slot in self.inventory.items():
            if eid not in known_entities:
                continue
            inv_rows.append((uid, eid, cid, int(slot.quantity_minor), int(slot.capacity_minor)))
            synced_inv.add((eid, cid))
        if inv_rows:
            conn.executemany(
                """
                INSERT INTO inventory(universe_id, entity_id, commodity_id, quantity_minor, capacity_minor)
                VALUES(?,?,?,?,?)
                ON CONFLICT(universe_id, entity_id, commodity_id) DO UPDATE SET
                  quantity_minor=excluded.quantity_minor, capacity_minor=excluded.capacity_minor
                """,
                inv_rows,
            )
        res_rows: list[tuple[Any, ...]] = []
        for res in self.reservations.values():
            if (res.entity_id, res.commodity_id) not in synced_inv:
                continue
            q_sql = int(res.quantity_minor) if int(res.quantity_minor) > 0 else 1
            res_rows.append((uid, res.reservation_id, res.entity_id, res.commodity_id, res.direction, q_sql, int(res.expires_ns), res.status))
        if res_rows:
            conn.executemany(
                """
                INSERT INTO reservations(universe_id, reservation_id, entity_id, commodity_id, direction, quantity_minor, expires_ns, status)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(universe_id, reservation_id) DO UPDATE SET quantity_minor=excluded.quantity_minor, status=excluded.status
                """,
                res_rows,
            )
        if self.wallets:
            conn.executemany(
                """
                INSERT INTO wallets(universe_id, wallet_id, owner_account_id, owner_entity_id, balance_minor)
                VALUES(?,?,?,?,?)
                ON CONFLICT(universe_id, wallet_id) DO UPDATE SET balance_minor=excluded.balance_minor
                """,
                [
                    (uid, wid, w.get("owner_account_id"), w.get("owner_entity_id"), int(w["balance_minor"]))
                    for wid, w in self.wallets.items()
                ],
            )
        hwm_map: dict[tuple[int, str], tuple[int, int]] = getattr(self, "_sql_ledger_hwm", None)
        if hwm_map is None:
            hwm_map = {}
            self._sql_ledger_hwm = hwm_map
        hwm_key = (id(conn), uid)
        m_hwm, c_hwm = hwm_map.get(hwm_key, (-1, -1))
        if m_hwm >= 0 and conn.execute("SELECT 1 FROM money_ledger WHERE universe_id=? LIMIT 1", (uid,)).fetchone() is None:
            m_hwm = -1
        if c_hwm >= 0 and conn.execute("SELECT 1 FROM commodity_ledger WHERE universe_id=? LIMIT 1", (uid,)).fetchone() is None:
            c_hwm = -1
        new_m_hwm = m_hwm
        m_rows: list[tuple[Any, ...]] = []
        for m in self.money_ledger[-1024:]:
            seq_i = int(m["event_seq"])
            if seq_i <= m_hwm:
                continue
            if seq_i > new_m_hwm:
                new_m_hwm = seq_i
            m_rows.append((uid, m["settlement_id"], m["settlement_ref"], seq_i, m["debit_wallet"], m["credit_wallet"], int(m["amount_minor"]), m["reason"]))
        if m_rows:
            conn.executemany(
                """
                INSERT INTO money_ledger(universe_id, settlement_id, settlement_ref, event_seq, debit_wallet, credit_wallet, amount_minor, reason)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT DO NOTHING
                """,
                m_rows,
            )
        new_c_hwm = c_hwm
        c_rows: list[tuple[Any, ...]] = []
        for cm in self.commodity_ledger[-2048:]:
            seq_i = int(cm["event_seq"])
            if seq_i <= c_hwm:
                continue
            if seq_i > new_c_hwm:
                new_c_hwm = seq_i
            c_rows.append((uid, cm["movement_id"], seq_i, cm["commodity_id"], cm["source_entity_id"], cm["dest_entity_id"], int(cm["quantity_minor"]), cm["reason"]))
        if c_rows:
            conn.executemany(
                """
                INSERT INTO commodity_ledger(universe_id, movement_id, event_seq, commodity_id, source_entity_id, dest_entity_id, quantity_minor, reason)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT DO NOTHING
                """,
                c_rows,
            )
        row_cache_all: dict[tuple[int, str], dict[str, dict[str, tuple[Any, ...]]]] = getattr(self, "_sql_row_cache", None)
        if row_cache_all is None:
            row_cache_all = {}
            self._sql_row_cache = row_cache_all
        row_cache = row_cache_all.get(hwm_key)
        if row_cache is None or (
            row_cache.get("contracts")
            and conn.execute("SELECT 1 FROM contracts WHERE universe_id=? LIMIT 1", (uid,)).fetchone() is None
        ):
            row_cache = {"contracts": {}, "cargo_lots": {}, "transfer_jobs": {}, "escrows": {}}
            row_cache_all[hwm_key] = row_cache
        ctr_cache = row_cache["contracts"]
        lot_cache = row_cache["cargo_lots"]
        job_cache = row_cache["transfer_jobs"]
        esc_cache = row_cache["escrows"]

        ctr_updates: list[tuple[str, tuple[Any, ...]]] = []
        if self.contracts:
            ctr_rows: list[tuple[Any, ...]] = []
            for ctr in self.contracts.values():
                sig = (int(ctr.revision), ctr.status, ctr.assigned_ship_id, int(ctr.loaded_minor), int(ctr.delivered_minor))
                if ctr_cache.get(ctr.contract_id) == sig:
                    continue
                ctr_rows.append((uid, ctr.contract_id, ctr.source_station_id, ctr.dest_station_id, ctr.assigned_ship_id, ctr.status, int(ctr.deadline_ns), int(ctr.reward_minor), int(ctr.revision), _canonical_json(ctr.to_dict())))
                ctr_updates.append((ctr.contract_id, sig))
            if ctr_rows:
                conn.executemany(
                    """
                    INSERT INTO contracts(universe_id, contract_id, source_station_id, dest_station_id, assigned_ship_id, status, deadline_ns, reward_minor, revision, objective_json)
                    VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(universe_id, contract_id) DO UPDATE SET
                      assigned_ship_id=excluded.assigned_ship_id, status=excluded.status, revision=excluded.revision, objective_json=excluded.objective_json
                    """,
                    ctr_rows,
                )
        lot_updates: list[tuple[str, tuple[Any, ...]]] = []
        if self.cargo_lots:
            lot_rows: list[tuple[Any, ...]] = []
            for lot in self.cargo_lots.values():
                sig = (int(lot.updated_ns), lot.status, int(lot.quantity_minor), lot.custodian_entity_id, lot.wreck_id)
                if lot_cache.get(lot.lot_id) == sig:
                    continue
                lot_rows.append((uid, lot.lot_id, lot.commodity_id, lot.contract_id, lot.owner_account_id, lot.custodian_entity_id, int(lot.quantity_minor), lot.status, lot.wreck_id, int(lot.created_ns), int(lot.updated_ns)))
                lot_updates.append((lot.lot_id, sig))
            if lot_rows:
                conn.executemany(
                    """
                    INSERT INTO cargo_lots(universe_id, lot_id, commodity_id, contract_id, owner_account_id, custodian_entity_id, quantity_minor, status, wreck_id, created_ns, updated_ns)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(universe_id, lot_id) DO UPDATE SET
                      custodian_entity_id=excluded.custodian_entity_id, quantity_minor=excluded.quantity_minor, status=excluded.status, wreck_id=excluded.wreck_id, updated_ns=excluded.updated_ns
                    """,
                    lot_rows,
                )
        # Clear inactive/expired rows before updating berth reservations so partial unique index updates cleanly
        conn.execute("DELETE FROM berth_reservations WHERE universe_id=?", (uid,))
        if self.berth_reservations:
            conn.executemany(
                """
                INSERT INTO berth_reservations(universe_id, berth_res_id, station_id, berth_id, ship_id, account_id, purpose, expires_ns, status, created_ns)
                VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                [
                    (uid, br.berth_res_id, br.station_id, br.berth_id, br.ship_id, br.account_id, br.purpose, int(br.expires_ns), br.status, int(br.created_ns))
                    for br in self.berth_reservations.values()
                ],
            )
        job_updates: list[tuple[str, tuple[Any, ...]]] = []
        if self.transfer_jobs:
            job_rows: list[tuple[Any, ...]] = []
            for job in self.transfer_jobs.values():
                sig = (int(job.last_epoch_ns), int(job.moved_minor), job.status, int(job.movement_seq), round(float(job.remainder_minor), 9))
                if job_cache.get(job.transfer_id) == sig:
                    continue
                job_rows.append((
                    uid, job.transfer_id, job.ship_id, job.station_id, job.berth_id, job.direction,
                    job.commodity_id, job.service_kind, int(job.target_minor), int(job.moved_minor),
                    int(job.unit_price_minor), float(job.rate_minor_s), job.contract_id, job.lot_id,
                    job.reservation_id, job.command_id, job.status, float(job.remainder_minor),
                    int(job.last_epoch_ns), int(job.movement_seq), job.settlement_ref,
                ))
                job_updates.append((job.transfer_id, sig))
            if job_rows:
                conn.executemany(
                    """
                    INSERT INTO transfer_jobs(
                      universe_id, transfer_id, ship_id, station_id, berth_id, direction, commodity_id,
                      service_kind, target_minor, moved_minor, unit_price_minor, rate_minor_s,
                      contract_id, lot_id, reservation_id, command_id, status, remainder_minor,
                      last_epoch_ns, movement_seq, settlement_ref
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(universe_id, transfer_id) DO UPDATE SET
                      moved_minor=excluded.moved_minor, status=excluded.status, remainder_minor=excluded.remainder_minor,
                      last_epoch_ns=excluded.last_epoch_ns, movement_seq=excluded.movement_seq
                    """,
                    job_rows,
                )
        esc_updates: list[tuple[str, tuple[Any, ...]]] = []
        if self.escrows:
            esc_rows: list[tuple[Any, ...]] = []
            for esc in self.escrows.values():
                sig = (int(esc.released_minor), int(esc.refunded_minor), esc.status)
                if esc_cache.get(esc.contract_id) == sig:
                    continue
                esc_rows.append((uid, esc.contract_id, esc.holder_wallet_id, esc.issuer_wallet_id, int(esc.amount_minor), int(esc.released_minor), int(esc.refunded_minor), esc.status))
                esc_updates.append((esc.contract_id, sig))
            if esc_rows:
                conn.executemany(
                    """
                    INSERT INTO escrow_holds(universe_id, contract_id, holder_wallet_id, issuer_wallet_id, amount_minor, released_minor, refunded_minor, status)
                    VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(universe_id, contract_id) DO UPDATE SET
                      released_minor=excluded.released_minor, refunded_minor=excluded.refunded_minor, status=excluded.status
                    """,
                    esc_rows,
                )
        self._prune_terminal_sql(conn, uid, clear_lists=(not defer_cache_commit))
        self._pending_sql_commit = (hwm_key, new_m_hwm, new_c_hwm, ctr_updates, lot_updates, job_updates, esc_updates)
        if not defer_cache_commit:
            self.finalize_sqlite_commit()

    def _prune_terminal_sql(self, conn: sqlite3.Connection, uid: str, *, clear_lists: bool = True) -> None:
        """Delete compacted terminal NPC commerce rows from SQLite so long-running DBs stay O(1) bounded (PU-36)."""
        pr_cids = getattr(self, "_pruned_contract_ids", None)
        pr_jids = getattr(self, "_pruned_job_ids", None)
        pr_rids = getattr(self, "_pruned_reservation_ids", None)
        pr_lids = getattr(self, "_pruned_lot_ids", None)
        if not pr_cids and not pr_jids and not pr_rids and not pr_lids:
            return
        if pr_cids:
            c_params = [(uid, cid) for cid in pr_cids]
            conn.executemany("DELETE FROM escrow_holds WHERE universe_id=? AND contract_id=? AND status!='LOCKED'", c_params)
            conn.executemany("DELETE FROM contracts WHERE universe_id=? AND contract_id=? AND status IN ('COMPLETED','EXPIRED','CANCELLED','FAILED','DEFAULTED')", c_params)
        if pr_jids:
            conn.executemany("DELETE FROM transfer_jobs WHERE universe_id=? AND transfer_id=? AND status IN ('COMPLETED','CANCELLED','FAILED','EXPIRED')", [(uid, jid) for jid in pr_jids])
        if pr_rids:
            conn.executemany("DELETE FROM reservations WHERE universe_id=? AND reservation_id=? AND status NOT IN ('ACTIVE','OPEN','LOCKED')", [(uid, rid) for rid in pr_rids])
        if pr_lids:
            conn.executemany("DELETE FROM cargo_lots WHERE universe_id=? AND lot_id=? AND status NOT IN ('HOLD','RESERVED','TRANSIT')", [(uid, lid) for lid in pr_lids])
        if clear_lists:
            self._pruned_contract_ids = []
            self._pruned_job_ids = []
            self._pruned_reservation_ids = []
            self._pruned_lot_ids = []
        self._sql_row_cache = {}

    def compact_terminal_history(self, *, max_keep_terminal_npc: int = 32) -> dict[str, int]:
        """Prune closed historical NPC commerce records while preserving 100% of active, player & conservation invariants (PU-36)."""
        def _is_player_acct(acct: str | None) -> bool:
            return bool(acct) and not str(acct).startswith("npc_")

        def _is_player_ship(sid: str | None) -> bool:
            return bool(sid) and not str(sid).startswith("npc_")

        keep_n = max(8, int(max_keep_terminal_npc))
        pruned = {"contracts": 0, "transfer_jobs": 0, "reservations": 0, "berth_reservations": 0, "cargo_lots": 0, "escrows": 0}

        # 1. Contracts: keep all active/offered, all player contracts, and newest `keep_n` terminal NPC contracts
        term_ctr_status = {"COMPLETED", "EXPIRED", "CANCELLED", "FAILED", "DEFAULTED"}
        npc_term_ctrs: list[tuple[int, str]] = []
        for cid, c in self.contracts.items():
            if c.status in term_ctr_status and not _is_player_acct(c.assigned_account_id) and not _is_player_ship(c.assigned_ship_id):
                npc_term_ctrs.append((int(c.deadline_ns), cid))
        if len(npc_term_ctrs) > keep_n:
            npc_term_ctrs.sort()
            drop_cids = [cid for _, cid in npc_term_ctrs[:-keep_n]]
            for cid in drop_cids:
                self.contracts.pop(cid, None)
            self._pruned_contract_ids = list(getattr(self, "_pruned_contract_ids", ())) + drop_cids
            pruned["contracts"] = len(drop_cids)
        kept_cids = set(self.contracts.keys())

        # 2. Transfer jobs: keep all active, newest 64 player terminal, newest `keep_n` NPC terminal
        term_job_status = {"COMPLETED", "CANCELLED", "FAILED", "EXPIRED"}
        npc_term_jobs: list[tuple[int, str]] = []
        pl_term_jobs: list[tuple[int, str]] = []
        for jid, j in self.transfer_jobs.items():
            if j.status in term_job_status:
                if _is_player_ship(j.ship_id):
                    pl_term_jobs.append((int(j.last_epoch_ns), jid))
                else:
                    npc_term_jobs.append((int(j.last_epoch_ns), jid))
        drop_jids: list[str] = []
        if len(npc_term_jobs) > keep_n:
            npc_term_jobs.sort()
            drop_jids.extend(jid for _, jid in npc_term_jobs[:-keep_n])
        if len(pl_term_jobs) > 64:
            pl_term_jobs.sort()
            drop_jids.extend(jid for _, jid in pl_term_jobs[:-64])
        if drop_jids:
            for jid in drop_jids:
                self.transfer_jobs.pop(jid, None)
            self._pruned_job_ids = list(getattr(self, "_pruned_job_ids", ())) + drop_jids
            pruned["transfer_jobs"] = len(drop_jids)

        # 3. Inventory reservations: keep active + those linked to kept contracts + newest `keep_n` terminal
        term_res: list[tuple[int, str]] = []
        for rid, r in self.reservations.items():
            if r.status not in ("ACTIVE", "OPEN", "LOCKED") and (not r.contract_id or r.contract_id not in kept_cids):
                term_res.append((int(r.expires_ns), rid))
        if len(term_res) > keep_n:
            term_res.sort()
            drop_rids = [rid for _, rid in term_res[:-keep_n]]
            for rid in drop_rids:
                self.reservations.pop(rid, None)
            self._pruned_reservation_ids = list(getattr(self, "_pruned_reservation_ids", ())) + drop_rids
            pruned["reservations"] = len(drop_rids)

        # 4. Berth reservations: keep active + newest `keep_n` terminal
        term_brs: list[tuple[int, str]] = []
        for bid, b in self.berth_reservations.items():
            if b.status != "ACTIVE":
                term_brs.append((int(b.expires_ns), bid))
        if len(term_brs) > keep_n:
            term_brs.sort()
            for _, bid in term_brs[:-keep_n]:
                self.berth_reservations.pop(bid, None)
            pruned["berth_reservations"] = len(term_brs) - keep_n

        # 5. Cargo lots: ALWAYS keep HOLD/RESERVED/TRANSIT (conservation!), kept contracts, newest 128 player terminal, newest `keep_n` NPC terminal
        npc_term_lots: list[tuple[int, str]] = []
        pl_term_lots: list[tuple[int, str]] = []
        for lid, l in self.cargo_lots.items():
            if l.status in ("HOLD", "RESERVED", "TRANSIT"):
                continue
            if l.contract_id and l.contract_id in kept_cids:
                continue
            if _is_player_acct(l.owner_account_id):
                pl_term_lots.append((int(l.updated_ns), lid))
            else:
                npc_term_lots.append((int(l.updated_ns), lid))
        drop_lids: list[str] = []
        if len(npc_term_lots) > keep_n:
            npc_term_lots.sort()
            drop_lids.extend(lid for _, lid in npc_term_lots[:-keep_n])
        if len(pl_term_lots) > 128:
            pl_term_lots.sort()
            drop_lids.extend(lid for _, lid in pl_term_lots[:-128])
        if drop_lids:
            for lid in drop_lids:
                self.cargo_lots.pop(lid, None)
            self._pruned_lot_ids = list(getattr(self, "_pruned_lot_ids", ())) + drop_lids
            pruned["cargo_lots"] = len(drop_lids)

        # 6. Escrows: ALWAYS keep LOCKED (conservation!) + kept contracts + newest `keep_n` settled/refunded
        term_escs = [
            cid for cid, e in self.escrows.items()
            if e.status != "LOCKED" and cid not in kept_cids
        ]
        if len(term_escs) > keep_n:
            term_escs.sort()
            for cid in term_escs[:-keep_n]:
                self.escrows.pop(cid, None)
            pruned["escrows"] = len(term_escs) - keep_n

        # 7. Bound in-memory ledgers & refs while preserving ALL player account wallet transactions (up to 512)
        if len(self.money_ledger) > 1024:
            pl_tx = [
                m for m in self.money_ledger
                if (str(m.get("debit_wallet", "")).startswith("wallet_acct_") and not str(m.get("debit_wallet", "")).startswith("wallet_acct_npc_"))
                or (str(m.get("credit_wallet", "")).startswith("wallet_acct_") and not str(m.get("credit_wallet", "")).startswith("wallet_acct_npc_"))
            ][-512:]
            recent_tx = self.money_ledger[-256:]
            seen_sids: set[str] = set()
            merged_tx: list[dict[str, Any]] = []
            for row in sorted(pl_tx + recent_tx, key=lambda r: int(r.get("event_seq", 0))):
                sid_k = str(row.get("settlement_id", ""))
                if sid_k not in seen_sids:
                    seen_sids.add(sid_k)
                    merged_tx.append(row)
            self.money_ledger = merged_tx
        if len(self.commodity_ledger) > 2048:
            self.commodity_ledger = self.commodity_ledger[-1024:]
        if len(self.settled_refs) > 2048:
            non_npc = [r for r in self.settled_refs if "npc_" not in str(r)]
            npc_only = sorted(r for r in self.settled_refs if "npc_" in str(r))[-512:]
            self.settled_refs = set(non_npc[-1536:]) | set(npc_only)
        if len(self.command_cache) > 640:
            pl_cmds = [(k, v) for k, v in self.command_cache.items() if not str(k[0]).startswith("npc_")]
            npc_cmds = [(k, v) for k, v in self.command_cache.items() if str(k[0]).startswith("npc_")]
            self.command_cache = dict(pl_cmds[-512:] + npc_cmds[-128:])

        return pruned

    def export_state(self) -> dict[str, Any]:
        if (
            len(self.contracts) > 128
            or len(self.transfer_jobs) > 128
            or len(self.reservations) > 128
            or len(self.cargo_lots) > 192
            or len(self.berth_reservations) > 128
            or len(self.escrows) > 128
        ):
            self.compact_terminal_history(max_keep_terminal_npc=32)
        return {
            "universe_id": self.universe_id,
            "event_seq": int(self._event_seq),
            "inventory": [
                {"entity_id": s.entity_id, "commodity_id": s.commodity_id, "quantity_minor": int(s.quantity_minor), "capacity_minor": int(s.capacity_minor)}
                for _, s in sorted(self.inventory.items())
            ],
            "reservations": [
                {
                    "reservation_id": r.reservation_id, "entity_id": r.entity_id, "commodity_id": r.commodity_id,
                    "direction": r.direction, "quantity_minor": int(r.quantity_minor), "expires_ns": int(r.expires_ns),
                    "status": r.status, "contract_id": r.contract_id,
                }
                for _, r in sorted(self.reservations.items())
            ],
            "cargo_lots": [
                {
                    "lot_id": l.lot_id, "commodity_id": l.commodity_id, "quantity_minor": int(l.quantity_minor),
                    "custodian_entity_id": l.custodian_entity_id, "owner_account_id": l.owner_account_id,
                    "contract_id": l.contract_id, "status": l.status, "wreck_id": l.wreck_id,
                    "created_ns": int(l.created_ns), "updated_ns": int(l.updated_ns),
                }
                for _, l in sorted(self.cargo_lots.items())
            ],
            "berth_reservations": [
                {
                    "berth_res_id": b.berth_res_id, "station_id": b.station_id, "berth_id": b.berth_id,
                    "ship_id": b.ship_id, "account_id": b.account_id, "purpose": b.purpose,
                    "expires_ns": int(b.expires_ns), "status": b.status, "created_ns": int(b.created_ns),
                }
                for _, b in sorted(self.berth_reservations.items())
            ],
            "transfer_jobs": [
                {
                    "transfer_id": j.transfer_id, "ship_id": j.ship_id, "station_id": j.station_id,
                    "berth_id": j.berth_id, "direction": j.direction, "commodity_id": j.commodity_id,
                    "service_kind": j.service_kind, "target_minor": int(j.target_minor), "moved_minor": int(j.moved_minor),
                    "unit_price_minor": int(j.unit_price_minor), "rate_minor_s": float(j.rate_minor_s),
                    "contract_id": j.contract_id, "lot_id": j.lot_id, "reservation_id": j.reservation_id,
                    "command_id": j.command_id, "principal_id": j.principal_id, "status": j.status,
                    "remainder_minor": float(j.remainder_minor), "last_epoch_ns": int(j.last_epoch_ns),
                    "movement_seq": int(j.movement_seq), "paid_minor": int(j.paid_minor), "settlement_ref": j.settlement_ref,
                    "settle_partial": bool(j.settle_partial),
                    "wallet_id": j.wallet_id,
                }
                for _, j in sorted(self.transfer_jobs.items())
            ],
            "contracts": [
                {
                    "contract_id": c.contract_id, "title": c.title, "source_station_id": c.source_station_id,
                    "dest_station_id": c.dest_station_id, "commodity_id": c.commodity_id,
                    "quantity_minor": int(c.quantity_minor), "reward_minor": int(c.reward_minor),
                    "deadline_ns": int(c.deadline_ns), "partial_policy": c.partial_policy,
                    "issuer_wallet_id": c.issuer_wallet_id, "assigned_ship_id": c.assigned_ship_id,
                    "assigned_account_id": c.assigned_account_id, "source_res_id": c.source_res_id,
                    "dest_res_id": c.dest_res_id, "lot_id": c.lot_id,
                    "loaded_minor": int(c.loaded_minor), "delivered_minor": int(c.delivered_minor),
                    "status": c.status, "revision": int(c.revision),
                    "mission_kind": c.mission_kind, "source": c.source,
                    "contract_type": c.contract_type, "demand_tier": c.demand_tier,
                    "standing_series_id": c.standing_series_id,
                    "standing_run_index": int(c.standing_run_index),
                    "standing_total_runs": int(c.standing_total_runs),
                    "allow_partial": bool(c.allow_partial),
                    "pricing_breakdown": dict(c.pricing_breakdown),
                    "price_drivers": list(c.price_drivers),
                }
                for _, c in sorted(self.contracts.items())
            ],
            "standing_series": [
                s.to_dict() for _, s in sorted(self.standing_series.items())
            ],
            "bounties": [
                dict(b) for _, b in sorted(self.bounties.items())
            ],
            "custody_receipts": {
                k: dict(v) for k, v in sorted(self.custody_receipts.items())
            },
            "faction_standing": {
                str(aid): {str(fid): int(pts) for fid, pts in sorted(fmap.items())}
                for aid, fmap in sorted(self.faction_standing.items())
            },
            "faction_heat": {
                str(aid): {str(fid): int(h) for fid, h in sorted(fmap.items())}
                for aid, fmap in sorted(self.faction_heat.items())
            },
            "commissioned_station_projects": dict(self.commissioned_station_projects),
            "station_project_states": {
                str(k): dict(v) for k, v in sorted(self.station_project_states.items())
            },
            "next_station_project_review_ns": str(self._next_project_review_ns),
            "station_reserves": {
                f"{sid}::{src}": int(qty) for (sid, src), qty in sorted(self.station_reserves.items())
            },
            "baseline_station_reserves_minor": {
                f"{sid}::{src}": int(qty) for (sid, src), qty in sorted(self.baseline_station_reserves_minor.items())
            },
            "reserve_extracted_minor": {
                f"{sid}::{src}": int(qty) for (sid, src), qty in sorted(self.reserve_extracted_minor.items())
            },
            "drydock_revision": int(self.drydock_revision),
            "hangar_revision": int(self.hangar_revision),
            "hangar_storage": [
                {"station_id": s_id, "owner_account_id": o_id, "commodity_id": cid, "quantity_minor": int(qty)}
                for (s_id, o_id, cid), qty in sorted(self.hangar_storage.items())
                if int(qty) > 0
            ],
            "company_storage": [
                {"station_id": s_id, "company_id": co_id, "commodity_id": cid, "quantity_minor": int(qty)}
                for (s_id, co_id, cid), qty in sorted(self.company_storage.items())
                if int(qty) > 0
            ],
            "company_reservations": [
                dict(r) for _, r in sorted(self.company_reservations.items())
                if r.get("status") == "ACTIVE"
            ],
            "maintenance_reserved_minor": [
                {"order_id": oid, "station_id": s_id, "commodity_id": cid, "quantity_minor": int(qty)}
                for (oid, s_id, cid), qty in sorted(self.maintenance_reserved_minor.items())
                if int(qty) > 0
            ],
            "refinery_jobs": [
                j.to_dict() for _, j in sorted(self.refinery_jobs.items())
            ],
            "recent_arrivals": {
                f"{sid}::{cid}": [[int(ep), int(q)] for ep, q in hist[-16:]]
                for (sid, cid), hist in sorted(self.recent_arrivals.items())
                if hist
            },
            "escrows": [
                {
                    "contract_id": e.contract_id, "holder_wallet_id": e.holder_wallet_id,
                    "issuer_wallet_id": e.issuer_wallet_id, "amount_minor": int(e.amount_minor),
                    "released_minor": int(e.released_minor), "refunded_minor": int(e.refunded_minor), "status": e.status,
                }
                for _, e in sorted(self.escrows.items())
            ],
            "wallets": {k: dict(v) for k, v in sorted(self.wallets.items())},
            "seed_capital_minor": int(self.seed_capital_minor),
            "baseline_inventory_minor": dict(self.baseline_inventory_minor),
            "recipe_produced_minor": dict(self.recipe_produced_minor),
            "recipe_consumed_minor": dict(self.recipe_consumed_minor),
            "upkeep_consumed_minor": dict(self.upkeep_consumed_minor),
            "service_consumed_minor": dict(self.service_consumed_minor),
            "lost_cargo_minor": dict(self.lost_cargo_minor),
            "salvage_recovered_minor": dict(self.salvage_recovered_minor),
            "mined_extracted_minor": dict(self.mined_extracted_minor),
            "phantom_replenishments": int(self.phantom_replenishments),
            "money_ledger": list(self.money_ledger[-256:]),
            "settled_refs": sorted(self.settled_refs),
            "commodity_ledger": list(self.commodity_ledger[-256:]),
            "commands": {f"{k[0]}::{k[1]}": [v[0], v[1]] for k, v in sorted(self.command_cache.items())},
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        self._event_seq = int(saved.get("event_seq", 0))
        self.commissioned_station_projects = {
            str(key): int(value) for key, value in saved.get("commissioned_station_projects", {}).items()
        }
        raw_pstates = saved.get("station_project_states") or {}
        self.station_project_states = {
            str(k): dict(v) for k, v in raw_pstates.items() if isinstance(v, dict)
        }
        self._next_project_review_ns = int(saved.get("next_station_project_review_ns", 0))
        if isinstance(saved.get("station_reserves"), dict):
            self.station_reserves = {}
            self.baseline_station_reserves_minor = {}
            self.reserve_extracted_minor = {}
            for raw_k, val in saved["station_reserves"].items():
                if "::" in str(raw_k):
                    rsid, rsrc = str(raw_k).split("::", 1)
                    self.station_reserves[(rsid, rsrc)] = int(val)
            for raw_k, val in (saved.get("baseline_station_reserves_minor") or {}).items():
                if "::" in str(raw_k):
                    rsid, rsrc = str(raw_k).split("::", 1)
                    self.baseline_station_reserves_minor[(rsid, rsrc)] = int(val)
            for raw_k, val in (saved.get("reserve_extracted_minor") or {}).items():
                if "::" in str(raw_k):
                    rsid, rsrc = str(raw_k).split("::", 1)
                    self.reserve_extracted_minor[(rsid, rsrc)] = int(val)
            for rkey, rem_m in self.station_reserves.items():
                self.reserve_extracted_minor.setdefault(rkey, 0)
                self.baseline_station_reserves_minor.setdefault(rkey, rem_m + self.reserve_extracted_minor[rkey])
        else:
            from .supply_network import default_station_reserves_for_catalogue
            seeded_res = default_station_reserves_for_catalogue(self.catalogue, minor_per_unit=MINOR_PER_UNIT)
            self.station_reserves = dict(seeded_res)
            self.baseline_station_reserves_minor = dict(seeded_res)
            self.reserve_extracted_minor = {k: 0 for k in seeded_res}
        self.inventory = {
            (str(s["entity_id"]), str(s["commodity_id"])): InventorySlot(
                str(s["entity_id"]), str(s["commodity_id"]), int(s["quantity_minor"]), int(s["capacity_minor"])
            )
            for s in saved.get("inventory", ())
        }
        self.reservations = {
            str(r["reservation_id"]): ReservationRecord(
                reservation_id=str(r["reservation_id"]), entity_id=str(r["entity_id"]),
                commodity_id=str(r["commodity_id"]), direction=str(r["direction"]),
                quantity_minor=int(r["quantity_minor"]), expires_ns=int(r["expires_ns"]),
                status=str(r["status"]), contract_id=r.get("contract_id"),
            )
            for r in saved.get("reservations", ())
        }
        self.cargo_lots = {
            str(l["lot_id"]): CargoLot(
                lot_id=str(l["lot_id"]), commodity_id=str(l["commodity_id"]),
                quantity_minor=int(l["quantity_minor"]), custodian_entity_id=str(l["custodian_entity_id"]),
                owner_account_id=str(l["owner_account_id"]), contract_id=l.get("contract_id"),
                status=str(l["status"]), wreck_id=l.get("wreck_id"),
                created_ns=int(l.get("created_ns", 0)), updated_ns=int(l.get("updated_ns", 0)),
            )
            for l in saved.get("cargo_lots", ())
        }
        self.berth_reservations = {
            str(b["berth_res_id"]): BerthReservation(
                berth_res_id=str(b["berth_res_id"]), station_id=str(b["station_id"]),
                berth_id=str(b["berth_id"]), ship_id=str(b["ship_id"]),
                account_id=str(b["account_id"]), purpose=str(b.get("purpose", "FREIGHT")),
                expires_ns=int(b["expires_ns"]), status=str(b["status"]),
                created_ns=int(b.get("created_ns", 0)),
            )
            for b in saved.get("berth_reservations", ())
        }
        self.transfer_jobs = {
            str(j["transfer_id"]): TransferJob(
                transfer_id=str(j["transfer_id"]), ship_id=str(j["ship_id"]),
                station_id=str(j["station_id"]), berth_id=str(j["berth_id"]),
                direction=str(j["direction"]), commodity_id=j.get("commodity_id"),
                service_kind=j.get("service_kind"), target_minor=int(j["target_minor"]),
                moved_minor=int(j.get("moved_minor", 0)), unit_price_minor=int(j.get("unit_price_minor", 0)),
                rate_minor_s=float(j.get("rate_minor_s", 25_000.0)), contract_id=j.get("contract_id"),
                lot_id=j.get("lot_id"), reservation_id=j.get("reservation_id"),
                command_id=j.get("command_id"), principal_id=str(j.get("principal_id", "")),
                status=str(j.get("status", "ACTIVE")), remainder_minor=float(j.get("remainder_minor", 0.0)),
                last_epoch_ns=int(j.get("last_epoch_ns", 0)), movement_seq=int(j.get("movement_seq", 0)),
                paid_minor=int(j.get("paid_minor", 0)), settlement_ref=j.get("settlement_ref"),
                settle_partial=bool(j.get("settle_partial", False)),
                wallet_id=j.get("wallet_id"),
            )
            for j in saved.get("transfer_jobs", ())
        }
        self.contracts = {
            str(c["contract_id"]): FreightContract(
                contract_id=str(c["contract_id"]), title=str(c["title"]),
                source_station_id=str(c["source_station_id"]), dest_station_id=str(c["dest_station_id"]),
                commodity_id=str(c["commodity_id"]), quantity_minor=int(c["quantity_minor"]),
                reward_minor=int(c["reward_minor"]), deadline_ns=int(c["deadline_ns"]),
                partial_policy=str(c.get("partial_policy", "ALL_OR_NOTHING")),
                issuer_wallet_id=str(c.get("issuer_wallet_id", "")),
                assigned_ship_id=c.get("assigned_ship_id"), assigned_account_id=c.get("assigned_account_id"),
                source_res_id=c.get("source_res_id"), dest_res_id=c.get("dest_res_id"),
                lot_id=c.get("lot_id"), loaded_minor=int(c.get("loaded_minor", 0)),
                delivered_minor=int(c.get("delivered_minor", 0)), status=str(c.get("status", "OFFERED")),
                revision=int(c.get("revision", 1)),
                mission_kind=str(c.get("mission_kind", "CARGO")),
                source=str(c.get("source", "SEED")),
                contract_type=str(c.get("contract_type", "FREIGHT")),
                demand_tier=str(c.get("demand_tier", "")),
                standing_series_id=c.get("standing_series_id"),
                standing_run_index=int(c.get("standing_run_index", 0)),
                standing_total_runs=int(c.get("standing_total_runs", 0)),
                allow_partial=bool(c.get("allow_partial", c.get("partial_policy") == "PRO_RATA")),
                pricing_breakdown=dict(c.get("pricing_breakdown") or {}),
                price_drivers=list(c.get("price_drivers") or []),
            )
            for c in saved.get("contracts", ())
        }
        self.standing_series = {
            str(s["series_id"]): StandingContractSeries.from_dict(s)
            for s in saved.get("standing_series", ())
            if isinstance(s, dict) and s.get("series_id")
        }
        if not self.standing_series:
            self.ensure_default_standing_contracts()
        for pid_c in self.commissioned_station_projects:
            proj_c = self._station_projects.get(pid_c)
            if proj_c is not None:
                self._apply_project_commissioned_outcomes(proj_c, apply_storage_bonus=False)
        self.bounties = {
            str(b["bounty_id"]): dict(b)
            for b in saved.get("bounties", ())
            if isinstance(b, dict) and b.get("bounty_id")
        }
        if not self.bounties:
            self.ensure_default_bounties()
        self.custody_receipts = {
            str(k): dict(v) for k, v in (saved.get("custody_receipts") or {}).items()
            if isinstance(v, dict)
        }
        raw_fs = saved.get("faction_standing") or {}
        self.faction_standing = {}
        if isinstance(raw_fs, dict):
            for aid, fmap in raw_fs.items():
                if isinstance(fmap, dict):
                    self.faction_standing[str(aid)] = {fid: max(0, int(fmap.get(fid, 0))) for fid in DRYDOCK_FACTIONS}
        raw_fh = saved.get("faction_heat") or {}
        self.faction_heat = {}
        if isinstance(raw_fh, dict):
            for aid, fmap in raw_fh.items():
                if isinstance(fmap, dict):
                    self.faction_heat[str(aid)] = {fid: max(0, min(100, int(fmap.get(fid, 0)))) for fid in DRYDOCK_FACTIONS}
        self.drydock_revision = max(1, int(saved.get("drydock_revision", 1)))
        self.hangar_revision = max(1, int(saved.get("hangar_revision", 1)))
        self.hangar_storage = {}
        for hitem in saved.get("hangar_storage", ()):
            if isinstance(hitem, dict) and int(hitem.get("quantity_minor", 0)) > 0:
                self.hangar_storage[(str(hitem["station_id"]), str(hitem["owner_account_id"]), str(hitem["commodity_id"]))] = int(hitem["quantity_minor"])
        self.company_storage = {}
        for citem in saved.get("company_storage", ()):
            if isinstance(citem, dict) and int(citem.get("quantity_minor", 0)) > 0:
                self.company_storage[(str(citem["station_id"]), str(citem["company_id"]), str(citem["commodity_id"]))] = int(citem["quantity_minor"])
        self.company_reservations = {
            str(r["res_id"]): dict(r)
            for r in saved.get("company_reservations", ())
            if isinstance(r, dict) and r.get("res_id")
        }
        self.maintenance_reserved_minor = {}
        for mitem in saved.get("maintenance_reserved_minor", ()):
            if isinstance(mitem, dict) and int(mitem.get("quantity_minor", 0)) > 0:
                self.maintenance_reserved_minor[(str(mitem["order_id"]), str(mitem["station_id"]), str(mitem["commodity_id"]))] = int(mitem["quantity_minor"])
        self.refinery_jobs = {
            str(rj["job_id"]): RefineryJob.from_dict(rj)
            for rj in saved.get("refinery_jobs", ())
            if isinstance(rj, dict) and rj.get("job_id")
        }
        self.recent_arrivals = {}
        for k, arr_list in (saved.get("recent_arrivals") or {}).items():
            if "::" in str(k) and isinstance(arr_list, list):
                sid_a, cid_a = str(k).split("::", 1)
                self.recent_arrivals[(sid_a, cid_a)] = [
                    (int(pair[0]), int(pair[1])) for pair in arr_list
                    if isinstance(pair, (list, tuple)) and len(pair) == 2
                ]
        self.escrows = {
            str(e["contract_id"]): EscrowHold(
                contract_id=str(e["contract_id"]), holder_wallet_id=str(e["holder_wallet_id"]),
                issuer_wallet_id=str(e["issuer_wallet_id"]), amount_minor=int(e["amount_minor"]),
                released_minor=int(e.get("released_minor", 0)), refunded_minor=int(e.get("refunded_minor", 0)),
                status=str(e.get("status", "LOCKED")),
            )
            for e in saved.get("escrows", ())
        }
        self.wallets = {str(k): dict(v) for k, v in (saved.get("wallets") or {}).items()}
        self.seed_capital_minor = int(saved.get("seed_capital_minor", sum(int(w["balance_minor"]) for w in self.wallets.values())))
        if isinstance(saved.get("baseline_inventory_minor"), dict):
            self.baseline_inventory_minor = {k: int(v) for k, v in saved["baseline_inventory_minor"].items()}
            self.recipe_produced_minor = {k: int(v) for k, v in (saved.get("recipe_produced_minor") or {}).items()}
            self.recipe_consumed_minor = {k: int(v) for k, v in (saved.get("recipe_consumed_minor") or {}).items()}
            self.upkeep_consumed_minor = {k: int(v) for k, v in (saved.get("upkeep_consumed_minor") or {}).items()}
            self.service_consumed_minor = {k: int(v) for k, v in (saved.get("service_consumed_minor") or {}).items()}
            self.lost_cargo_minor = {k: int(v) for k, v in (saved.get("lost_cargo_minor") or {}).items()}
            self.salvage_recovered_minor = {k: int(v) for k, v in (saved.get("salvage_recovered_minor") or {}).items()}
            raw_mined = saved.get("mined_extracted_minor") or {}
            self.mined_extracted_minor = {cid: int(raw_mined.get(cid, 0)) for cid in COMMODITY_SPECS}
            self.phantom_replenishments = int(saved.get("phantom_replenishments", 0))
        else:
            self.baseline_inventory_minor = {
                cid: sum(s.quantity_minor for (_, c), s in self.inventory.items() if c == cid)
                for cid in COMMODITY_SPECS
            }
            self.recipe_produced_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.recipe_consumed_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.upkeep_consumed_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.service_consumed_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.lost_cargo_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.salvage_recovered_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.mined_extracted_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.phantom_replenishments = 0
        self.money_ledger = [dict(m) for m in saved.get("money_ledger", ())]
        self.settled_refs = {str(x) for x in saved.get("settled_refs", ())}
        self.commodity_ledger = [dict(cm) for cm in saved.get("commodity_ledger", ())]
        self.command_cache = {}
        for k, pair in (saved.get("commands") or {}).items():
            if "::" in k and isinstance(pair, list) and len(pair) == 2:
                pid, cid = k.split("::", 1)
                self.command_cache[(pid, cid)] = (str(pair[0]), dict(pair[1]))
        self._live_ready = False
        self._next_expire_due_ns = 0
        self._ensure_live_indexes()
        self._dirty_sql = True
        for sid in list(self.scheduler.nodes.keys()):
            self.recompute_ship_cargo_mass(sid)

    def restore_legacy_stocks(self, legacy: dict[str, dict[str, float]]) -> None:
        """Overlay legacy float station stocks onto inventory integer minor units."""
        self.commissioned_station_projects.clear()
        self.station_project_states.clear()
        self._next_project_review_ns = 0
        for sid, vals in legacy.items():
            if not isinstance(vals, dict):
                continue
            for cid, qty in vals.items():
                if cid not in COMMODITY_SPECS:
                    continue
                spec = COMMODITY_SPECS[cid]
                qty_m = max(0, int(round(float(qty) * MINOR_PER_UNIT)))
                cap_m = max(spec.default_station_cap_minor, qty_m * 2)
                slot = self.inventory.get((str(sid), cid))
                if slot is None:
                    self.inventory[(str(sid), cid)] = InventorySlot(str(sid), cid, qty_m, cap_m)
                    self.baseline_inventory_minor[cid] = self.baseline_inventory_minor.get(cid, 0) + qty_m
                else:
                    self.baseline_inventory_minor[cid] = self.baseline_inventory_minor.get(cid, 0) + (qty_m - slot.quantity_minor)
                    slot.quantity_minor = qty_m
                    slot.capacity_minor = max(slot.capacity_minor, qty_m)
        self._dirty_sql = True

    def merge_catalogue_stations(self, target_cat: CelestialCatalogue, *, epoch_ns: int = 0) -> None:
        """Seed inventory, wallets & contracts for newly added stations during catalogue migration."""
        from .supply_network import default_station_reserves_for_catalogue, default_station_stocks_for_catalogue

        self.catalogue = target_cat
        self._configure_station_projects()
        merged_reserves = default_station_reserves_for_catalogue(target_cat, minor_per_unit=MINOR_PER_UNIT)
        for rkey, rqty in merged_reserves.items():
            if rkey not in self.station_reserves:
                self.station_reserves[rkey] = int(rqty)
                self.baseline_station_reserves_minor[rkey] = int(rqty)
                self.reserve_extracted_minor[rkey] = 0
        merged_defaults = default_station_stocks_for_catalogue(target_cat)
        for sid, st in sorted(target_cat.stations.items()):
            self.ensure_wallet(f"wallet_station_{sid}", owner_entity_id=sid, initial_minor=50_000_000)
            st_stock = dict(merged_defaults.get(sid, {}))
            if st.initial_stocks:
                for k, v in st.initial_stocks.items():
                    st_stock.setdefault(k, float(v))
            for cid, spec in self.commodity_specs.items():
                if (sid, cid) not in self.inventory:
                    qty_u = float(st_stock.get(cid, 0.0))
                    if qty_u <= 0.0 and cid in ("water_ice_kg", "rations_kg") and st.public_visible:
                        qty_u = 600.0
                    qty_m = max(0, int(round(qty_u * MINOR_PER_UNIT)))
                    self.inventory[(sid, cid)] = InventorySlot(sid, cid, qty_m, max(spec.default_station_cap_minor, qty_m * 2))
                    self.baseline_inventory_minor[cid] = self.baseline_inventory_minor.get(cid, 0) + qty_m
        self.ensure_default_contracts(epoch_ns=epoch_ns)
        self._dirty_sql = True
