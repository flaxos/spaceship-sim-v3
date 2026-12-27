"""Regional Sol supply network, station stocks/recipes & feasibility graph validator (PU-08, A02, A17, A24)."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math
from typing import Any

from .engineering import ShipEngineeringState
from .ephemeris import SOL_REQUIRED_REGIONS, CelestialCatalogue, StationSpec
from .planner import plan_station_transfer
from .propulsion import get_propulsion_profile
from .scheduler import HybridShipNode


@dataclass(frozen=True)
class ProductionRecipe:
    recipe_id: str
    inputs: dict[str, float]
    outputs: dict[str, float]
    cycle_hours: float = 6.0
    power_mw: float = 8.0
    loss_kg: float = 0.0
    extraction_source: str = ""
    extraction_mass_kg: float = 0.0
    byproduct_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "recipe_id": self.recipe_id,
            "inputs": {k: float(v) for k, v in sorted(self.inputs.items())},
            "outputs": {k: float(v) for k, v in sorted(self.outputs.items())},
            "cycle_hours": float(self.cycle_hours),
            "power_mw": float(self.power_mw),
            "loss_kg": float(self.loss_kg),
            "extraction_source": str(self.extraction_source),
            "extraction_mass_kg": float(self.extraction_mass_kg),
            "byproduct_note": str(self.byproduct_note),
        }


def audit_recipe_conservation(
    recipe: ProductionRecipe,
    commodity_specs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify strict mass conservation: input_mass_kg + extraction_mass_kg == output_mass_kg + loss_kg (LS-02 · ADR-105)."""
    if commodity_specs is None:
        from .trade import COMMODITY_SPECS

        specs = COMMODITY_SPECS
    else:
        specs = commodity_specs
    errors: list[str] = []

    def _unit_kg(cid: str) -> float:
        sp = specs.get(cid)
        if sp is None:
            errors.append(f"unknown_commodity:{cid}")
            return 1.0
        return float(sp.kg_per_minor_unit) * 1_000.0

    if not math.isfinite(recipe.cycle_hours) or recipe.cycle_hours <= 0.0:
        errors.append("non_positive_cycle_hours")
    if not math.isfinite(recipe.power_mw) or recipe.power_mw <= 0.0:
        errors.append("non_positive_power_mw")
    if not math.isfinite(recipe.loss_kg) or recipe.loss_kg < 0.0:
        errors.append("negative_loss_kg")
    if not math.isfinite(recipe.extraction_mass_kg) or recipe.extraction_mass_kg < 0.0:
        errors.append("negative_extraction_mass_kg")
    if recipe.extraction_mass_kg > 0.0:
        if not str(recipe.extraction_source or "").strip():
            errors.append("undeclared_extraction_source")
        if recipe.extraction_mass_kg > 1_000.0:
            errors.append(f"unbounded_extraction_mass:{recipe.extraction_mass_kg}")
    elif str(recipe.extraction_source or "").strip():
        errors.append("extraction_source_with_zero_mass")

    if not recipe.inputs or any(v <= 0.0 or not math.isfinite(v) for v in recipe.inputs.values()):
        errors.append("invalid_recipe_inputs")
    if not recipe.outputs or any(v <= 0.0 or not math.isfinite(v) for v in recipe.outputs.values()):
        errors.append("invalid_recipe_outputs")

    input_mass_kg = sum(float(v) * _unit_kg(k) for k, v in recipe.inputs.items())
    output_mass_kg = sum(float(v) * _unit_kg(k) for k, v in recipe.outputs.items())
    total_in_kg = input_mass_kg + float(recipe.extraction_mass_kg)
    total_out_kg = output_mass_kg + float(recipe.loss_kg)
    imbalance_kg = total_in_kg - total_out_kg
    if abs(imbalance_kg) > 1e-3:
        errors.append(
            f"mass_imbalance:{recipe.recipe_id}:in({total_in_kg:.3f}kg)!=out({total_out_kg:.3f}kg)"
        )

    return {
        "ok": len(errors) == 0,
        "recipe_id": recipe.recipe_id,
        "input_mass_kg": round(input_mass_kg, 4),
        "extraction_mass_kg": round(float(recipe.extraction_mass_kg), 4),
        "extraction_source": str(recipe.extraction_source),
        "output_mass_kg": round(output_mass_kg, 4),
        "loss_kg": round(float(recipe.loss_kg), 4),
        "imbalance_kg": round(imbalance_kg, 6),
        "power_mw": float(recipe.power_mw),
        "cycle_hours": float(recipe.cycle_hours),
        "errors": errors,
    }


@dataclass(frozen=True)
class StationSupplyProfile:
    station_id: str
    region_id: str
    parent_body_id: str
    archetype: str
    faction: str
    public_visible: bool
    produces: tuple[str, ...]
    consumes: tuple[str, ...]
    recipes: tuple[ProductionRecipe, ...]
    initial_stocks: dict[str, float]
    service_rates: dict[str, float]
    region_role: str = ""
    economic_role: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "station_id": self.station_id,
            "region_id": self.region_id,
            "region_role": self.region_role or classify_region_role(self.region_id),
            "economic_role": self.economic_role,
            "parent_body_id": self.parent_body_id,
            "archetype": self.archetype,
            "faction": self.faction,
            "public_visible": bool(self.public_visible),
            "produces": list(self.produces),
            "consumes": list(self.consumes),
            "recipes": [r.to_dict() for r in self.recipes],
            "initial_stocks": {k: float(v) for k, v in sorted(self.initial_stocks.items())},
            "service_rates": {k: float(v) for k, v in sorted(self.service_rates.items())},
        }


def classify_region_role(region_id: str) -> str:
    """Classify a Sol region into Inner Core, Belt Corridor, or Outer Frontier."""
    rid = str(region_id or "").strip().lower()
    if rid in ("mercury_venus", "earth_luna", "earth_moon", "mars"):
        return "INNER_CORE"
    if rid == "belt":
        return "BELT_CORRIDOR"
    return "OUTER_FRONTIER"


@dataclass(frozen=True)
class SupplyLink:
    link_id: str
    source_station_id: str
    target_station_id: str
    commodity: str
    link_kind: str  # INTRA_SOI | INTRA_REGION | INTER_REGION
    recommended_drive: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "link_id": self.link_id,
            "source_station_id": self.source_station_id,
            "target_station_id": self.target_station_id,
            "commodity": self.commodity,
            "link_kind": self.link_kind,
            "recommended_drive": self.recommended_drive,
        }


@dataclass
class RegionalSupplyNetwork:
    catalogue_version: str
    catalogue_hash: str
    stations: dict[str, StationSupplyProfile] = field(default_factory=dict)
    links: list[SupplyLink] = field(default_factory=list)

    def public_summary(self) -> dict[str, Any]:
        by_region: dict[str, list[str]] = {}
        for sid, sp in sorted(self.stations.items()):
            if sp.public_visible:
                by_region.setdefault(sp.region_id, []).append(sid)
        return {
            "catalogue_version": self.catalogue_version,
            "catalogue_hash": self.catalogue_hash,
            "regions": {k: sorted(v) for k, v in sorted(by_region.items())},
            "stations": {sid: sp.to_dict() for sid, sp in sorted(self.stations.items()) if sp.public_visible},
            "links": [lk.to_dict() for lk in self.links],
        }


LEGACY_CERES_STATION_STOCKS: dict[str, dict[str, float]] = {
    "ceres_low_depot": {"main_fuel_kg": 12_000.0, "rcs_fuel_kg": 2_500.0, "repair_units": 50.0, "o2_kg": 1_000.0},
    "ceres_high_depot": {"main_fuel_kg": 8_000.0, "rcs_fuel_kg": 1_800.0, "repair_units": 40.0, "o2_kg": 800.0},
}

_ARCHETYPE_ECONOMY: dict[str, dict[str, Any]] = {
    "SOLAR_INDUSTRIAL": {
        "economic_role": "Inner Solar Heavy Foundry & Precision Spares",
        "produces": ("he3_kg", "machine_parts_kg", "reactor_pellets_kg"),
        "consumes": ("water_ice_kg", "rations_kg", "volatiles_kg"),
        "recipes": (
            ProductionRecipe(
                "solar_forge",
                {"water_ice_kg": 20.0, "volatiles_kg": 15.0},
                {"machine_parts_kg": 25.0, "repair_units": 2.0},
                8.0,
                power_mw=24.0,
                loss_kg=8.0,
                extraction_source="mercury_regolith_slurry",
                extraction_mass_kg=18.0,
                byproduct_note="slag & radiative cooling reject",
            ),
        ),
        "stock": {"main_fuel_kg": 9_000.0, "rcs_fuel_kg": 1_600.0, "repair_units": 45.0, "o2_kg": 750.0, "machine_parts_kg": 800.0, "potable_water_kg": 600.0},
    },
    "LOGISTICS_RELAY": {
        "economic_role": "Inner Transit Relay & Attitude Propellant Blender",
        "produces": ("rcs_fuel_kg",),
        "consumes": ("main_fuel_kg", "rations_kg", "repair_units"),
        "recipes": (
            ProductionRecipe(
                "relay_blending",
                {"main_fuel_kg": 40.0},
                {"rcs_fuel_kg": 25.0},
                6.0,
                power_mw=4.5,
                loss_kg=15.0,
                byproduct_note="boil-off & distillation tails",
            ),
        ),
        "stock": {"main_fuel_kg": 7_500.0, "rcs_fuel_kg": 2_000.0, "repair_units": 30.0, "o2_kg": 650.0, "potable_water_kg": 550.0},
    },
    "ORBITAL_LOGISTICS": {
        "economic_role": "Inner Cloud-Skimming Volatiles & Propellant Depot",
        "produces": ("volatiles_kg", "rcs_fuel_kg"),
        "consumes": ("machine_parts_kg", "rations_kg"),
        "recipes": (
            ProductionRecipe(
                "atmos_cracking",
                {"machine_parts_kg": 5.0},
                {"volatiles_kg": 60.0, "rcs_fuel_kg": 30.0},
                6.0,
                power_mw=14.0,
                loss_kg=10.0,
                extraction_source="venus_upper_cloud_skimmer",
                extraction_mass_kg=95.0,
                byproduct_note="sulfuric condensate & worn skimmer seals",
            ),
        ),
        "stock": {"main_fuel_kg": 10_000.0, "rcs_fuel_kg": 2_400.0, "repair_units": 40.0, "o2_kg": 900.0, "volatiles_kg": 1_200.0, "potable_water_kg": 700.0},
    },
    "PASSENGER_HUB": {
        "economic_role": "Inner Habitation Core, Provisions & Crew Hub",
        "produces": ("rations_kg", "medical_kg", "o2_kg", "potable_water_kg", "hab_upgrades_lot"),
        "consumes": ("refined_ore_kg", "volatiles_kg", "water_ice_kg"),
        "recipes": (
            ProductionRecipe(
                "bio_life_support",
                {"volatiles_kg": 20.0, "water_ice_kg": 40.0},
                {"rations_kg": 50.0, "o2_kg": 45.0, "potable_water_kg": 25.0},
                6.0,
                power_mw=18.0,
                loss_kg=10.0,
                extraction_source="earth_leo_surface_shuttle_feed",
                extraction_mass_kg=70.0,
                byproduct_note="greywater brine & CO2 scrub tailings",
            ),
            ProductionRecipe(
                "terra_hab_outfitting",
                {"machine_parts_kg": 35.0, "refined_ore_kg": 45.0},
                {"hab_upgrades_lot": 3.0},
                12.0,
                power_mw=10.0,
                loss_kg=5.0,
                byproduct_note="bulkhead trim scrap",
            ),
        ),
        "stock": {"main_fuel_kg": 14_000.0, "rcs_fuel_kg": 3_200.0, "repair_units": 65.0, "o2_kg": 2_000.0, "rations_kg": 2_500.0, "medical_kg": 900.0, "potable_water_kg": 2_000.0, "hab_upgrades_lot": 40.0, "machine_parts_kg": 500.0, "refined_ore_kg": 600.0},
    },
    "DRYDOCK_MFG": {
        "economic_role": "Inner Orbital Drydock & Hull Manufacturing Yard",
        "produces": ("repair_units", "machine_parts_kg", "reactor_pellets_kg", "filtration_spares_kg"),
        "consumes": ("refined_ore_kg", "he3_kg"),
        "recipes": (
            ProductionRecipe(
                "hull_fabricator",
                {"refined_ore_kg": 140.0},
                {"repair_units": 8.0, "machine_parts_kg": 50.0},
                8.0,
                power_mw=26.0,
                loss_kg=10.0,
                byproduct_note="machining swarf & weld slag",
            ),
            ProductionRecipe(
                "drydock_filter_assembly",
                {"refined_ore_kg": 30.0, "machine_parts_kg": 20.0},
                {"filtration_spares_kg": 44.0},
                8.0,
                power_mw=12.0,
                loss_kg=6.0,
                byproduct_note="seal test rejects",
            ),
        ),
        "stock": {"main_fuel_kg": 11_000.0, "rcs_fuel_kg": 2_600.0, "repair_units": 120.0, "o2_kg": 1_400.0, "machine_parts_kg": 2_000.0, "refined_ore_kg": 1_800.0, "filtration_spares_kg": 600.0, "potable_water_kg": 900.0},
    },
    "MEDICAL_EXPORT_HUB": {
        "economic_role": "Inner Lunar Biolab & Medical Supply Exporter",
        "produces": ("medical_kg", "rations_kg", "potable_water_kg"),
        "consumes": ("water_ice_kg", "machine_parts_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "luna_biolab",
                {"water_ice_kg": 30.0, "machine_parts_kg": 4.0},
                {"medical_kg": 40.0, "rations_kg": 25.0, "potable_water_kg": 18.0},
                6.0,
                power_mw=14.0,
                loss_kg=7.0,
                extraction_source="luna_hydroponic_regolith_media",
                extraction_mass_kg=56.0,
                byproduct_note="sterile culture residue",
            ),
        ),
        "stock": {"main_fuel_kg": 9_500.0, "rcs_fuel_kg": 2_200.0, "repair_units": 55.0, "o2_kg": 1_600.0, "medical_kg": 1_500.0, "potable_water_kg": 1_400.0, "filtration_spares_kg": 220.0},
    },
    "CIVIL_MILITARY_HUB": {
        "economic_role": "Inner Mars Fleet Quarters & Heavy Repair Hub",
        "produces": ("repair_units", "rations_kg"),
        "consumes": ("refined_ore_kg", "main_fuel_kg", "medical_kg", "hab_upgrades_lot"),
        "recipes": (
            ProductionRecipe(
                "ares_quarters",
                {"refined_ore_kg": 30.0, "main_fuel_kg": 15.0},
                {"repair_units": 3.0},
                6.0,
                power_mw=11.0,
                loss_kg=15.0,
                byproduct_note="torch exhaust & cutting scrap",
            ),
        ),
        "stock": {"main_fuel_kg": 13_000.0, "rcs_fuel_kg": 3_000.0, "repair_units": 85.0, "o2_kg": 1_500.0, "refined_ore_kg": 1_000.0, "potable_water_kg": 1_100.0, "hab_upgrades_lot": 15.0},
    },
    "COMMERCIAL_HUB": {
        "economic_role": "Belt Ice-Electrolysis & Commercial Freight Hub",
        "produces": ("main_fuel_kg", "o2_kg", "potable_water_kg"),
        "consumes": ("refined_ore_kg", "machine_parts_kg", "rations_kg", "filtration_spares_kg", "hab_upgrades_lot"),
        "recipes": (
            ProductionRecipe(
                "ceres_electrolysis",
                {"water_ice_kg": 100.0},
                {"main_fuel_kg": 75.0, "o2_kg": 25.0},
                4.0,
                power_mw=16.0,
                loss_kg=0.0,
                byproduct_note="stoichiometric H2O electrolysis (100 kg -> 75 kg propellant + 25 kg O2)",
            ),
            ProductionRecipe(
                "ceres_potable_plant",
                {"water_ice_kg": 40.0, "filtration_spares_kg": 2.0},
                {"potable_water_kg": 36.0},
                6.0,
                power_mw=5.0,
                loss_kg=6.0,
                byproduct_note="mineral brine & spent filter cartridges",
            ),
        ),
        "stock": dict(LEGACY_CERES_STATION_STOCKS["ceres_low_depot"]),
    },
    "LOGISTICS_DEPOT": {
        "economic_role": "Belt High-Orbit Propellant & Staging Depot",
        "produces": ("main_fuel_kg", "rcs_fuel_kg"),
        "consumes": ("volatiles_kg", "repair_units", "potable_water_kg", "hab_upgrades_lot"),
        "recipes": (
            ProductionRecipe(
                "propellant_reprocess",
                {"volatiles_kg": 80.0},
                {"main_fuel_kg": 60.0, "rcs_fuel_kg": 20.0},
                4.0,
                power_mw=12.0,
                loss_kg=0.0,
                byproduct_note="cryogenic fractionation (80 kg -> 60 kg main + 20 kg RCS)",
            ),
        ),
        "stock": dict(LEGACY_CERES_STATION_STOCKS["ceres_high_depot"]),
    },
    "REFINERY": {
        "economic_role": "Belt Metallic Asteroid Smelter & Alloy Exporter",
        "produces": ("refined_ore_kg", "machine_parts_kg"),
        "consumes": ("water_ice_kg", "rations_kg", "volatiles_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "pallas_smelter",
                {"volatiles_kg": 25.0},
                {"refined_ore_kg": 90.0},
                6.0,
                power_mw=22.0,
                loss_kg=15.0,
                extraction_source="pallas_metallic_asteroid_ore",
                extraction_mass_kg=80.0,
                byproduct_note="silicate slag & smelter vent gas",
            ),
        ),
        "stock": {"main_fuel_kg": 10_000.0, "rcs_fuel_kg": 2_000.0, "repair_units": 45.0, "o2_kg": 950.0, "refined_ore_kg": 3_000.0, "potable_water_kg": 800.0},
    },
    "SALVAGE_YARD": {
        "economic_role": "Belt Hulk-Stripping & Structural Salvage Yard",
        "produces": ("repair_units", "refined_ore_kg"),
        "consumes": ("main_fuel_kg", "rations_kg"),
        "recipes": (
            ProductionRecipe(
                "vesta_strip",
                {"main_fuel_kg": 20.0},
                {"repair_units": 12.0, "refined_ore_kg": 60.0},
                8.0,
                power_mw=14.0,
                loss_kg=20.0,
                extraction_source="vesta_derelict_hulls_and_ore",
                extraction_mass_kg=180.0,
                byproduct_note="cutter propellant exhaust & non-recoverable composite",
            ),
        ),
        "stock": {"main_fuel_kg": 8_500.0, "rcs_fuel_kg": 2_100.0, "repair_units": 140.0, "o2_kg": 850.0, "potable_water_kg": 750.0},
    },
    "SHIPYARD": {
        "economic_role": "Belt Heavy Shipyard & Precision Spares Line",
        "produces": ("machine_parts_kg", "repair_units", "reactor_pellets_kg", "filtration_spares_kg"),
        "consumes": ("refined_ore_kg", "he3_kg", "main_fuel_kg"),
        "recipes": (
            ProductionRecipe(
                "tycho_assembly",
                {"refined_ore_kg": 180.0, "he3_kg": 10.0},
                {"machine_parts_kg": 75.0, "repair_units": 10.0},
                10.0,
                power_mw=35.0,
                loss_kg=15.0,
                byproduct_note="mill tailings & fusion torch test exhaust",
            ),
            ProductionRecipe(
                "tycho_filter_spares",
                {"refined_ore_kg": 25.0, "machine_parts_kg": 15.0},
                {"filtration_spares_kg": 36.0},
                8.0,
                power_mw=11.0,
                loss_kg=4.0,
                byproduct_note="precision seal trim",
            ),
        ),
        "stock": {"main_fuel_kg": 12_500.0, "rcs_fuel_kg": 2_800.0, "repair_units": 160.0, "o2_kg": 1_300.0, "refined_ore_kg": 2_200.0, "he3_kg": 320.0, "machine_parts_kg": 1_400.0, "filtration_spares_kg": 550.0, "potable_water_kg": 1_200.0},
    },
    "FUEL_HARVESTER": {
        "economic_role": "Outer Gas-Giant Helium-3 & Reaction Mass Skimmer",
        "produces": ("he3_kg", "main_fuel_kg"),
        "consumes": ("machine_parts_kg", "repair_units", "rations_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "jovian_skimming",
                {"machine_parts_kg": 10.0},
                {"he3_kg": 55.0, "main_fuel_kg": 120.0},
                6.0,
                power_mw=28.0,
                loss_kg=20.0,
                extraction_source="gas_giant_upper_atmosphere",
                extraction_mass_kg=185.0,
                byproduct_note="unrefined H2 vent & eroded scoop blades",
            ),
        ),
        "stock": {"main_fuel_kg": 18_000.0, "rcs_fuel_kg": 3_400.0, "repair_units": 45.0, "o2_kg": 1_100.0, "he3_kg": 1_500.0, "potable_water_kg": 900.0},
    },
    "VOLATILE_PRODUCER": {
        "economic_role": "Outer Ice-Crust Harvester & Cryo-Feedstock Rig",
        "produces": ("water_ice_kg", "o2_kg", "main_fuel_kg"),
        "consumes": ("machine_parts_kg", "medical_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "cryo_crack",
                {"machine_parts_kg": 6.0},
                {"water_ice_kg": 140.0, "o2_kg": 40.0, "main_fuel_kg": 80.0},
                6.0,
                power_mw=19.0,
                loss_kg=20.0,
                extraction_source="icy_moon_subsurface_crust",
                extraction_mass_kg=274.0,
                byproduct_note="silicate ice dust & seal wear",
            ),
        ),
        "stock": {"main_fuel_kg": 14_000.0, "rcs_fuel_kg": 2_800.0, "repair_units": 40.0, "o2_kg": 1_800.0, "water_ice_kg": 4_000.0, "potable_water_kg": 1_100.0},
    },
    "WATER_HARVESTER": {
        "economic_role": "Outer Plume Ice Harvester & Water Refinery",
        "produces": ("water_ice_kg", "o2_kg", "main_fuel_kg", "potable_water_kg"),
        "consumes": ("machine_parts_kg", "medical_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "enceladus_plume",
                {"machine_parts_kg": 5.0},
                {"water_ice_kg": 160.0, "o2_kg": 50.0, "main_fuel_kg": 90.0},
                5.0,
                power_mw=18.0,
                loss_kg=20.0,
                extraction_source="enceladus_south_polar_plume",
                extraction_mass_kg=315.0,
                byproduct_note="plume salt/silica condensate & worn collector vanes",
            ),
            # Starts blocked on filtration_spares_kg until a return load arrives from Titan Industrial Ring!
            ProductionRecipe(
                "enceladus_potable_refine",
                {"water_ice_kg": 30.0, "filtration_spares_kg": 2.0},
                {"potable_water_kg": 28.0},
                8.0,
                power_mw=6.0,
                loss_kg=4.0,
                byproduct_note="plume brine rejection & spent filter cartridges",
            ),
        ),
        "stock": {"main_fuel_kg": 15_000.0, "rcs_fuel_kg": 3_000.0, "repair_units": 35.0, "o2_kg": 2_200.0, "water_ice_kg": 4_500.0, "potable_water_kg": 420.0, "filtration_spares_kg": 0.0},
    },
    "INDUSTRIAL_HUB": {
        "economic_role": "Outer Saturn Petrochemical & Filtration Ring",
        "produces": ("volatiles_kg", "main_fuel_kg", "filtration_spares_kg"),
        "consumes": ("refined_ore_kg", "water_ice_kg", "rations_kg", "machine_parts_kg"),
        "recipes": (
            ProductionRecipe(
                "titan_synth",
                {"water_ice_kg": 50.0, "refined_ore_kg": 40.0},
                {"volatiles_kg": 45.0, "main_fuel_kg": 45.0},
                6.0,
                power_mw=24.0,
                loss_kg=0.0,
                byproduct_note="mass-balanced Titan synthesis (90 kg -> 45 kg volatiles + 45 kg main propellant)",
            ),
            # Isolated from titan_synth bins so PU-10 Titan ice->volatiles/fuel batch outputs remain exact!
            ProductionRecipe(
                "titan_spares_mill",
                {"machine_parts_kg": 25.0},
                {"filtration_spares_kg": 22.0},
                8.0,
                power_mw=9.0,
                loss_kg=3.0,
                byproduct_note="cryo-seal & pump rotor machining trim",
            ),
        ),
        # One batch of ore is on hand. Ice arrives as a finite shipment; finite filter/pump spares support return loads.
        "stock": {
            "main_fuel_kg": 16_000.0, "rcs_fuel_kg": 3_200.0, "repair_units": 90.0,
            "o2_kg": 1_400.0, "volatiles_kg": 3_200.0, "refined_ore_kg": 40.0, "water_ice_kg": 0.0,
            "filtration_spares_kg": 360.0, "machine_parts_kg": 200.0, "potable_water_kg": 900.0,
        },
    },
    "PETROCHEM_REFINERY": {
        "economic_role": "Outer Hydrocarbon Cracking & Monopropellant Refinery",
        "produces": ("rcs_fuel_kg", "volatiles_kg"),
        "consumes": ("machine_parts_kg", "water_ice_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "hydrocarbon_crack",
                {"water_ice_kg": 30.0},
                {"volatiles_kg": 90.0, "rcs_fuel_kg": 45.0},
                6.0,
                power_mw=20.0,
                loss_kg=15.0,
                extraction_source="titan_methane_lakes_feed",
                extraction_mass_kg=120.0,
                byproduct_note="heavy tholin tar residue",
            ),
        ),
        "stock": {"main_fuel_kg": 12_000.0, "rcs_fuel_kg": 3_500.0, "repair_units": 55.0, "o2_kg": 1_000.0, "potable_water_kg": 800.0},
    },
    "RESEARCH_TRADE": {
        "economic_role": "Outer Research Ring & Life-Support Synthesis Outpost",
        "produces": ("potable_water_kg", "o2_kg", "main_fuel_kg"),
        "consumes": ("volatiles_kg", "main_fuel_kg", "filtration_spares_kg", "rations_kg", "hab_upgrades_lot"),
        "recipes": (
            ProductionRecipe(
                "rhea_life_support_synth",
                {"volatiles_kg": 40.0, "filtration_spares_kg": 2.0},
                {"potable_water_kg": 34.0, "o2_kg": 20.0},
                6.0,
                power_mw=11.0,
                loss_kg=6.0,
                extraction_source="rhea_orbital_ice_capture",
                extraction_mass_kg=18.0,
                byproduct_note="spent filter media & trace silicate",
            ),
        ),
        # Low initial volatiles bin so Rhea depot visibly relies on Titan Industrial Ring output.
        "stock": {
            "main_fuel_kg": 9_000.0, "rcs_fuel_kg": 2_000.0, "repair_units": 45.0, "o2_kg": 900.0,
            "potable_water_kg": 450.0, "volatiles_kg": 60.0, "filtration_spares_kg": 60.0, "rations_kg": 750.0,
        },
    },
    # --- Inner Mars Support Stations (Phase 1 Living Sol) ---
    "ORBITAL_DEPOT": {
        "economic_role": "Inner Mars Orbital Refit & Propellant Yard",
        "produces": ("machine_parts_kg", "rcs_fuel_kg"),
        "consumes": ("refined_ore_kg", "volatiles_kg", "water_ice_kg", "rations_kg"),
        "recipes": (
            ProductionRecipe(
                "mars_sync_refit_mill",
                {"refined_ore_kg": 50.0, "volatiles_kg": 20.0},
                {"machine_parts_kg": 35.0, "rcs_fuel_kg": 25.0},
                8.0,
                power_mw=15.0,
                loss_kg=10.0,
                byproduct_note="machining chips & thruster purge gas",
            ),
        ),
        "stock": {
            "main_fuel_kg": 11_000.0, "rcs_fuel_kg": 2_400.0, "repair_units": 60.0, "o2_kg": 1_100.0,
            "refined_ore_kg": 900.0, "volatiles_kg": 500.0, "machine_parts_kg": 700.0, "potable_water_kg": 800.0,
        },
    },
    "VOLATILE_DEPOT": {
        "economic_role": "Inner Martian Moon Ore & Volatiles Quarry",
        "produces": ("refined_ore_kg", "volatiles_kg"),
        "consumes": ("machine_parts_kg", "rations_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "phobos_stickney_quarry",
                {"machine_parts_kg": 5.0},
                {"refined_ore_kg": 65.0, "volatiles_kg": 40.0},
                6.0,
                power_mw=16.0,
                loss_kg=15.0,
                extraction_source="phobos_carbonaceous_regolith",
                extraction_mass_kg=115.0,
                byproduct_note="regolith fines & worn auger teeth",
            ),
        ),
        "stock": {
            "main_fuel_kg": 9_500.0, "rcs_fuel_kg": 2_000.0, "repair_units": 45.0, "o2_kg": 900.0,
            "refined_ore_kg": 1_600.0, "volatiles_kg": 1_100.0, "machine_parts_kg": 240.0, "potable_water_kg": 700.0,
        },
    },
    "RELAY_DEPOT": {
        "economic_role": "Inner Martian Sensor Relay & Cryo Outpost",
        "produces": ("o2_kg", "rcs_fuel_kg"),
        "consumes": ("water_ice_kg", "machine_parts_kg", "rations_kg"),
        "recipes": (
            ProductionRecipe(
                "deimos_relay_crack",
                {"water_ice_kg": 40.0, "machine_parts_kg": 2.0},
                {"o2_kg": 22.0, "rcs_fuel_kg": 16.0},
                6.0,
                power_mw=8.0,
                loss_kg=4.0,
                byproduct_note="electrolysis blowdown & valve seals",
            ),
        ),
        "stock": {
            "main_fuel_kg": 8_000.0, "rcs_fuel_kg": 1_900.0, "repair_units": 35.0, "o2_kg": 950.0,
            "water_ice_kg": 900.0, "machine_parts_kg": 180.0, "potable_water_kg": 600.0,
        },
    },
    # --- Outer Jovian & Saturnian Stations (Phase 1 Living Sol) ---
    "REGIONAL_HUB": {
        "economic_role": "Outer Jovian Agricultural Breadbasket & Bio-Domes",
        "produces": ("rations_kg", "potable_water_kg", "medical_kg", "o2_kg"),
        "consumes": ("water_ice_kg", "volatiles_kg", "filtration_spares_kg", "machine_parts_kg", "hab_upgrades_lot"),
        "recipes": (
            ProductionRecipe(
                "ganymede_agri_domes",
                {"water_ice_kg": 60.0, "volatiles_kg": 25.0, "filtration_spares_kg": 2.0},
                {"rations_kg": 55.0, "potable_water_kg": 18.0, "o2_kg": 10.0},
                6.0,
                power_mw=20.0,
                loss_kg=4.0,
                byproduct_note="composted crop stalks & irrigation brine",
            ),
            ProductionRecipe(
                "ganymede_med_lab",
                {"potable_water_kg": 20.0, "volatiles_kg": 15.0},
                {"medical_kg": 30.0},
                8.0,
                power_mw=9.0,
                loss_kg=5.0,
                byproduct_note="sterile culture wash",
            ),
        ),
        "stock": {
            "main_fuel_kg": 13_000.0, "rcs_fuel_kg": 2_800.0, "repair_units": 65.0, "o2_kg": 1_800.0,
            "rations_kg": 2_600.0, "potable_water_kg": 1_700.0, "medical_kg": 850.0, "water_ice_kg": 1_800.0,
            "volatiles_kg": 900.0, "filtration_spares_kg": 260.0,
        },
    },
    "FREIGHT_DEPOT": {
        "economic_role": "Outer Jovian Slipway & Spares Fabricator",
        "produces": ("machine_parts_kg", "repair_units"),
        "consumes": ("refined_ore_kg", "he3_kg", "rations_kg", "main_fuel_kg"),
        "recipes": (
            ProductionRecipe(
                "ganymede_slipway_press",
                {"refined_ore_kg": 90.0, "he3_kg": 5.0},
                {"machine_parts_kg": 40.0, "repair_units": 5.0},
                8.0,
                power_mw=24.0,
                loss_kg=5.0,
                byproduct_note="hull-plate trimmings & furnace slag",
            ),
        ),
        "stock": {
            "main_fuel_kg": 11_500.0, "rcs_fuel_kg": 2_400.0, "repair_units": 110.0, "o2_kg": 1_200.0,
            "refined_ore_kg": 1_600.0, "he3_kg": 220.0, "machine_parts_kg": 1_100.0, "potable_water_kg": 900.0,
        },
    },
    "EXPLORATION_BASE": {
        "economic_role": "Outer Jovian Reactor Pellet & Expedition Port",
        "produces": ("reactor_pellets_kg", "main_fuel_kg"),
        "consumes": ("he3_kg", "refined_ore_kg", "rations_kg", "machine_parts_kg"),
        "recipes": (
            ProductionRecipe(
                "callisto_pellet_press",
                {"he3_kg": 20.0, "refined_ore_kg": 30.0},
                {"reactor_pellets_kg": 45.0},
                8.0,
                power_mw=18.0,
                loss_kg=5.0,
                byproduct_note="pellet casing rejects",
            ),
        ),
        "stock": {
            "main_fuel_kg": 12_500.0, "rcs_fuel_kg": 2_400.0, "repair_units": 55.0, "o2_kg": 1_100.0,
            "he3_kg": 420.0, "refined_ore_kg": 900.0, "reactor_pellets_kg": 750.0, "potable_water_kg": 800.0,
        },
    },
    "RESEARCH_OUTPOST": {
        "economic_role": "Outer Research Observatory & Volatiles Capture Post",
        "produces": ("volatiles_kg", "o2_kg"),
        "consumes": ("machine_parts_kg", "rations_kg", "medical_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "flux_plasma_capture",
                {"machine_parts_kg": 4.0},
                {"volatiles_kg": 45.0, "o2_kg": 15.0},
                8.0,
                power_mw=12.0,
                loss_kg=10.0,
                extraction_source="outer_moon_volatiles_vent",
                extraction_mass_kg=66.0,
                byproduct_note="condenser frost & collector vane wear",
            ),
        ),
        "stock": {
            "main_fuel_kg": 9_000.0, "rcs_fuel_kg": 1_900.0, "repair_units": 40.0, "o2_kg": 1_000.0,
            "volatiles_kg": 950.0, "machine_parts_kg": 220.0, "potable_water_kg": 700.0,
        },
    },
    "DEEP_TRADE_RELAY": {
        "economic_role": "Outer Saturn Long-Haul Cryo Relay Gate",
        "produces": ("main_fuel_kg", "rcs_fuel_kg"),
        "consumes": ("water_ice_kg", "volatiles_kg", "rations_kg", "repair_units"),
        "recipes": (
            ProductionRecipe(
                "iapetus_cryo_blending",
                {"water_ice_kg": 50.0, "volatiles_kg": 30.0},
                {"main_fuel_kg": 55.0, "rcs_fuel_kg": 20.0},
                6.0,
                power_mw=14.0,
                loss_kg=5.0,
                byproduct_note="cryo boil-off & distillation bottoms",
            ),
        ),
        "stock": {
            "main_fuel_kg": 14_000.0, "rcs_fuel_kg": 2_800.0, "repair_units": 50.0, "o2_kg": 1_100.0,
            "water_ice_kg": 1_400.0, "volatiles_kg": 900.0, "potable_water_kg": 750.0,
        },
    },
    # --- Outer Ice-Giant & Kuiper Frontier Stations (Phase 1 Living Sol) ---
    "RESUPPLY_DEPOT": {
        "economic_role": "Outer Uranian Propellant & Fleet Resupply Depot",
        "produces": ("main_fuel_kg", "rcs_fuel_kg", "o2_kg"),
        "consumes": ("water_ice_kg", "machine_parts_kg", "rations_kg"),
        "recipes": (
            ProductionRecipe(
                "uranian_propellant_crack",
                {"water_ice_kg": 80.0},
                {"main_fuel_kg": 52.0, "rcs_fuel_kg": 14.0, "o2_kg": 14.0},
                6.0,
                power_mw=15.0,
                loss_kg=0.0,
                byproduct_note="cryo electrolysis split (80 kg ice -> 52 kg main + 14 kg RCS + 14 kg O2)",
            ),
        ),
        "stock": {
            "main_fuel_kg": 12_500.0, "rcs_fuel_kg": 2_400.0, "repair_units": 45.0, "o2_kg": 1_050.0,
            "water_ice_kg": 1_900.0, "machine_parts_kg": 260.0, "potable_water_kg": 750.0,
        },
    },
    "ICE_OUTPOST": {
        "economic_role": "Outer Uranian Cryo-Crust Harvester",
        "produces": ("water_ice_kg", "volatiles_kg", "main_fuel_kg"),
        "consumes": ("machine_parts_kg", "rations_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "titania_crust_drill",
                {"machine_parts_kg": 5.0},
                {"water_ice_kg": 75.0, "volatiles_kg": 35.0, "main_fuel_kg": 30.0},
                6.0,
                power_mw=17.0,
                loss_kg=10.0,
                extraction_source="titania_cryo_crust",
                extraction_mass_kg=145.0,
                byproduct_note="silicate frost cuttings & drill seal wear",
            ),
        ),
        "stock": {
            "main_fuel_kg": 11_000.0, "rcs_fuel_kg": 2_100.0, "repair_units": 40.0, "o2_kg": 1_000.0,
            "water_ice_kg": 2_800.0, "volatiles_kg": 1_100.0, "machine_parts_kg": 280.0, "potable_water_kg": 700.0,
        },
    },
    "FRONTIER_STATION": {
        "economic_role": "Outer Neptunian Nitrogen-Plume & Cryo Base",
        "produces": ("volatiles_kg", "water_ice_kg", "main_fuel_kg"),
        "consumes": ("machine_parts_kg", "medical_kg", "rations_kg"),
        "recipes": (
            ProductionRecipe(
                "triton_nitrogen_geyser",
                {"machine_parts_kg": 6.0},
                {"volatiles_kg": 75.0, "water_ice_kg": 55.0, "main_fuel_kg": 25.0},
                6.0,
                power_mw=18.0,
                loss_kg=15.0,
                extraction_source="triton_nitrogen_plume",
                extraction_mass_kg=164.0,
                byproduct_note="cryo-dust filtration reject & plume condensate",
            ),
        ),
        "stock": {
            "main_fuel_kg": 12_000.0, "rcs_fuel_kg": 2_200.0, "repair_units": 45.0, "o2_kg": 1_000.0,
            "water_ice_kg": 2_400.0, "volatiles_kg": 1_900.0, "machine_parts_kg": 300.0, "potable_water_kg": 750.0,
        },
    },
    "RESCUE_DEPOT": {
        "economic_role": "Outer Neptunian Deep-Space Rescue & Life-Support Post",
        "produces": ("potable_water_kg", "o2_kg", "rcs_fuel_kg"),
        "consumes": ("water_ice_kg", "filtration_spares_kg", "medical_kg", "rations_kg"),
        "recipes": (
            ProductionRecipe(
                "triton_rescue_cryo",
                {"water_ice_kg": 60.0, "filtration_spares_kg": 2.0},
                {"potable_water_kg": 26.0, "o2_kg": 16.0, "rcs_fuel_kg": 16.0},
                6.0,
                power_mw=11.0,
                loss_kg=4.0,
                byproduct_note="spent filter cartridges & purge brine",
            ),
        ),
        "stock": {
            "main_fuel_kg": 11_000.0, "rcs_fuel_kg": 2_500.0, "repair_units": 55.0, "o2_kg": 1_500.0,
            "potable_water_kg": 1_100.0, "medical_kg": 500.0, "water_ice_kg": 1_600.0, "filtration_spares_kg": 200.0,
        },
    },
    "FRONTIER_DEPOT": {
        "economic_role": "Outer Kuiper Archive & Tholin Volatiles Harvester",
        "produces": ("water_ice_kg", "volatiles_kg", "main_fuel_kg"),
        "consumes": ("machine_parts_kg", "rations_kg", "medical_kg"),
        "recipes": (
            ProductionRecipe(
                "kuiper_tholin_harvester",
                {"machine_parts_kg": 4.0},
                {"water_ice_kg": 50.0, "volatiles_kg": 35.0, "main_fuel_kg": 25.0},
                8.0,
                power_mw=13.0,
                loss_kg=10.0,
                extraction_source="kuiper_surface_volatiles",
                extraction_mass_kg=116.0,
                byproduct_note="organic tholin crust & scoop wear",
            ),
        ),
        "stock": {
            "main_fuel_kg": 10_500.0, "rcs_fuel_kg": 2_000.0, "repair_units": 40.0, "o2_kg": 950.0,
            "water_ice_kg": 2_000.0, "volatiles_kg": 1_200.0, "machine_parts_kg": 260.0, "potable_water_kg": 700.0,
        },
    },
    "RELAY_RESEARCH": {
        "economic_role": "Outer Kuiper Telemetry Relay & Electrolysis Post",
        "produces": ("main_fuel_kg", "o2_kg", "rcs_fuel_kg"),
        "consumes": ("water_ice_kg", "rations_kg", "machine_parts_kg"),
        "recipes": (
            ProductionRecipe(
                "styx_relay_electrolysis",
                {"water_ice_kg": 50.0},
                {"main_fuel_kg": 30.0, "o2_kg": 12.0, "rcs_fuel_kg": 8.0},
                8.0,
                power_mw=10.0,
                loss_kg=0.0,
                byproduct_note="stoichiometric cryo-relay split",
            ),
        ),
        "stock": {
            "main_fuel_kg": 10_000.0, "rcs_fuel_kg": 2_100.0, "repair_units": 40.0, "o2_kg": 1_000.0,
            "water_ice_kg": 1_700.0, "machine_parts_kg": 220.0, "potable_water_kg": 680.0,
        },
    },
    "DEEP_FRONTIER_DEPOT": {
        "economic_role": "Outer Kuiper Charon Ice & Reaction-Mass Base",
        "produces": ("main_fuel_kg", "water_ice_kg", "o2_kg"),
        "consumes": ("machine_parts_kg", "rations_kg", "filtration_spares_kg"),
        "recipes": (
            ProductionRecipe(
                "charon_ice_cracker",
                {"machine_parts_kg": 4.0},
                {"main_fuel_kg": 55.0, "water_ice_kg": 30.0, "o2_kg": 15.0},
                8.0,
                power_mw=14.0,
                loss_kg=10.0,
                extraction_source="charon_cryo_regolith",
                extraction_mass_kg=106.0,
                byproduct_note="ammonia-hydrate tailings & drill wear",
            ),
        ),
        "stock": {
            "main_fuel_kg": 11_000.0, "rcs_fuel_kg": 2_000.0, "repair_units": 45.0, "o2_kg": 1_050.0,
            "water_ice_kg": 2_100.0, "machine_parts_kg": 260.0, "potable_water_kg": 720.0,
        },
    },
}

_DEFAULT_ECONOMY: dict[str, Any] = {
    "economic_role": "Frontier ISRU Resupply Post",
    "produces": ("main_fuel_kg", "water_ice_kg"),
    "consumes": ("rations_kg", "machine_parts_kg"),
    "recipes": (
        ProductionRecipe(
            "frontier_isru",
            {"machine_parts_kg": 4.0},
            {"main_fuel_kg": 55.0, "o2_kg": 15.0},
            8.0,
            power_mw=9.0,
            loss_kg=10.0,
            extraction_source="local_regolith_ice_mining",
            extraction_mass_kg=76.0,
            byproduct_note="tailings dust & drill bit wear",
        ),
    ),
    "stock": {"main_fuel_kg": 8_000.0, "rcs_fuel_kg": 1_800.0, "repair_units": 40.0, "o2_kg": 900.0, "water_ice_kg": 1_200.0, "potable_water_kg": 650.0},
}


def audit_all_archetype_recipes(commodity_specs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Audit mass conservation across every station archetype recipe in Sol (LS-02 · ADR-105)."""
    results: list[dict[str, Any]] = []
    violations: list[str] = []
    for arch, econ in sorted(_ARCHETYPE_ECONOMY.items()):
        for rec in econ.get("recipes", ()):
            rep = audit_recipe_conservation(rec, commodity_specs=commodity_specs)
            rep["archetype"] = arch
            results.append(rep)
            if not rep["ok"]:
                violations.extend(f"{arch}:{e}" for e in rep["errors"])
    for rec in _DEFAULT_ECONOMY.get("recipes", ()):
        rep = audit_recipe_conservation(rec, commodity_specs=commodity_specs)
        rep["archetype"] = "_DEFAULT"
        results.append(rep)
        if not rep["ok"]:
            violations.extend(f"_DEFAULT:{e}" for e in rep["errors"])
    return {
        "ok": len(violations) == 0,
        "recipe_count": len(results),
        "violations": violations,
        "recipes": results,
    }


def default_station_reserves_for_catalogue(
    catalogue: CelestialCatalogue,
    *,
    minor_per_unit: int = 1_000,
    horizon_days: float = 180.0,
) -> dict[tuple[str, str], int]:
    """Build deterministic finite local extraction reserves (in minor kg) for every extracting station recipe."""
    reserves: dict[tuple[str, str], int] = {}
    for sid, st in sorted(catalogue.stations.items()):
        econ = _ARCHETYPE_ECONOMY.get(st.archetype, _DEFAULT_ECONOMY)
        for rec in econ.get("recipes", ()):
            src = str(rec.extraction_source or "").strip()
            ext_kg = float(rec.extraction_mass_kg or 0.0)
            if not src or ext_kg <= 0.0:
                continue
            cycles_per_day = 24.0 / max(1.0, float(rec.cycle_hours))
            # Finite accessible field reserve (~180 days continuous extraction, rounded to whole tonnes, min 40 t).
            raw_kg = max(40_000.0, round(ext_kg * cycles_per_day * float(horizon_days) / 1_000.0) * 1_000.0)
            key = (str(sid), src)
            reserves[key] = max(reserves.get(key, 0), int(round(raw_kg * minor_per_unit)))
    return reserves


def default_station_stocks_for_catalogue(catalogue: CelestialCatalogue) -> dict[str, dict[str, float]]:
    """Build deterministic initial finite stocks for every station in a CelestialCatalogue."""
    out: dict[str, dict[str, float]] = {}
    for sid, st in sorted(catalogue.stations.items()):
        if st.initial_stocks is not None:
            out[sid] = {str(k): float(v) for k, v in st.initial_stocks.items()}
        elif sid in LEGACY_CERES_STATION_STOCKS:
            out[sid] = dict(LEGACY_CERES_STATION_STOCKS[sid])
        else:
            econ = _ARCHETYPE_ECONOMY.get(st.archetype, _DEFAULT_ECONOMY)
            out[sid] = dict(econ["stock"])
    return out


def _link_kind_and_drive(cat: CelestialCatalogue, src: StationSpec, dst: StationSpec) -> tuple[str, str]:
    if src.parent_body_id == dst.parent_body_id:
        return "INTRA_SOI", "NUCLEAR_THERMAL"
    if cat.body_region(src.parent_body_id) == cat.body_region(dst.parent_body_id):
        return "INTRA_REGION", "NUCLEAR_THERMAL"
    return "INTER_REGION", "FUSION_TORCH"


def build_sol_supply_network(catalogue: CelestialCatalogue) -> RegionalSupplyNetwork:
    """Derive regional producer/consumer profiles and directed supply links from catalogue stations."""
    profiles: dict[str, StationSupplyProfile] = {}
    for sid, st in sorted(catalogue.stations.items()):
        econ = _ARCHETYPE_ECONOMY.get(st.archetype, _DEFAULT_ECONOMY)
        reg = st.region_id or catalogue.body_region(st.parent_body_id)
        arch = st.archetype or ("COMMERCIAL_HUB" if sid == "ceres_low_depot" else "LOGISTICS_DEPOT")
        rates = dict(st.service_rates or {"refuel_main": 20.0, "refuel_rcs": 7.0, "repair_hull": 0.5})
        stocks = dict(st.initial_stocks) if st.initial_stocks is not None else default_station_stocks_for_catalogue(catalogue)[sid]
        profiles[sid] = StationSupplyProfile(
            station_id=sid,
            region_id=reg,
            region_role=classify_region_role(reg),
            economic_role=str(econ.get("economic_role") or "Regional Logistics Station"),
            parent_body_id=st.parent_body_id,
            archetype=arch,
            faction=st.faction or "INDEPENDENT",
            public_visible=bool(st.public_visible),
            produces=tuple(econ["produces"]),
            consumes=tuple(econ["consumes"]),
            recipes=tuple(econ["recipes"]),
            initial_stocks=stocks,
            service_rates=rates,
        )

    # Index producers by commodity
    producers_by_comm: dict[str, list[StationSupplyProfile]] = {}
    for prof in profiles.values():
        for comm in prof.produces:
            producers_by_comm.setdefault(comm, []).append(prof)

    links: list[SupplyLink] = []
    seen_edges: set[tuple[str, str, str]] = set()

    def _add_link(src_id: str, dst_id: str, comm: str) -> None:
        if src_id == dst_id or (src_id, dst_id, comm) in seen_edges:
            return
        seen_edges.add((src_id, dst_id, comm))
        src_st = catalogue.stations[src_id]
        dst_st = catalogue.stations[dst_id]
        kind, drive = _link_kind_and_drive(catalogue, src_st, dst_st)
        links.append(SupplyLink(
            link_id=f"lk_{src_id}_to_{dst_id}_{comm}",
            source_station_id=src_id,
            target_station_id=dst_id,
            commodity=comm,
            link_kind=kind,
            recommended_drive=drive,
        ))

    # 1. Connect every consumer to nearest matching producer (prefer same body -> same region -> nearest neighbor)
    for dst_id, dst_prof in sorted(profiles.items()):
        for comm in dst_prof.consumes:
            cands = producers_by_comm.get(comm, [])
            if not cands:
                continue
            cands_sorted = sorted(
                cands,
                key=lambda s: (
                    0 if s.parent_body_id == dst_prof.parent_body_id else (1 if s.region_id == dst_prof.region_id else 2),
                    s.station_id,
                ),
            )
            chosen = cands_sorted[0]
            if chosen.station_id == dst_id and len(cands_sorted) > 1:
                chosen = cands_sorted[1]
            _add_link(chosen.station_id, dst_id, comm)

    # 2. Ensure every intra-SOI station pair in each region also has a bidirectional logistics link
    by_body: dict[str, list[StationSupplyProfile]] = {}
    for prof in profiles.values():
        by_body.setdefault(prof.parent_body_id, []).append(prof)
    for body_id, group in sorted(by_body.items()):
        if len(group) >= 2:
            a_st, b_st = group[0], group[1]
            _add_link(a_st.station_id, b_st.station_id, a_st.produces[0] if a_st.produces else "main_fuel_kg")
            _add_link(b_st.station_id, a_st.station_id, b_st.produces[0] if b_st.produces else "main_fuel_kg")

    return RegionalSupplyNetwork(
        catalogue_version=catalogue.version,
        catalogue_hash=catalogue.catalogue_hash,
        stations=profiles,
        links=links,
    )


def validate_regional_supply_network(
    catalogue: CelestialCatalogue,
    network: RegionalSupplyNetwork,
    *,
    required_regions: tuple[str, ...] = SOL_REQUIRED_REGIONS,
    check_intra_soi_routes: bool = True,
) -> dict[str, Any]:
    """Validate Sol regional station coverage, producer-consumer recipes, graph reachability & orbital routes (A02/A17/A24)."""
    errors: list[str] = []

    if network.catalogue_hash != catalogue.catalogue_hash:
        errors.append(f"network_hash_mismatch:{network.catalogue_hash}!={catalogue.catalogue_hash}")

    # 1. Verify stations align with catalogue, have non-empty ports and finite non-negative stock
    region_stations: dict[str, list[StationSpec]] = {}
    for sid, prof in network.stations.items():
        if sid not in catalogue.stations:
            errors.append(f"network_unknown_station:{sid}")
            continue
        st = catalogue.stations[sid]
        if st.parent_body_id != prof.parent_body_id:
            errors.append(f"network_parent_mismatch:{sid}")
        if not st.ports:
            errors.append(f"station_missing_ports:{sid}")
        for k, v in prof.initial_stocks.items():
            if not math.isfinite(v) or v < 0.0:
                errors.append(f"negative_or_nonfinite_stock:{sid}:{k}")
        if prof.initial_stocks.get("main_fuel_kg", 0.0) <= 0.0:
            errors.append(f"station_lacks_refuel_stock:{sid}")
        for rec in prof.recipes:
            if rec.cycle_hours <= 0.0 or not math.isfinite(rec.cycle_hours):
                errors.append(f"invalid_recipe_cycle:{sid}:{rec.recipe_id}")
            if not rec.outputs or any(v <= 0.0 for v in rec.outputs.values()):
                errors.append(f"empty_recipe_outputs:{sid}:{rec.recipe_id}")
            if any(v <= 0.0 for v in rec.inputs.values()):
                errors.append(f"non_positive_recipe_inputs:{sid}:{rec.recipe_id}")
            c_rep = audit_recipe_conservation(rec)
            if not c_rep["ok"]:
                errors.extend(f"recipe_conservation:{sid}:{e}" for e in c_rep["errors"])
        region_stations.setdefault(prof.region_id, []).append(st)

    # 2. Check all required Sol regions exist in bodies & stations
    body_regions = {catalogue.body_region(bid) for bid in catalogue.bodies}
    for reg in required_regions:
        if reg not in body_regions:
            errors.append(f"missing_region_bodies:{reg}")
        if not region_stations.get(reg):
            errors.append(f"missing_region_stations:{reg}")

    # 3. Validate all supply links & check every consumed commodity has a producer
    adj: dict[str, set[str]] = {sid: set() for sid in network.stations}
    for lk in network.links:
        if lk.source_station_id not in network.stations:
            errors.append(f"link_unknown_source:{lk.link_id}:{lk.source_station_id}")
            continue
        if lk.target_station_id not in network.stations:
            errors.append(f"link_unknown_target:{lk.link_id}:{lk.target_station_id}")
            continue
        src_p = network.stations[lk.source_station_id]
        if lk.commodity not in src_p.produces and lk.commodity not in src_p.initial_stocks:
            errors.append(f"link_unbacked_commodity:{lk.link_id}:{lk.commodity}")
        adj[lk.source_station_id].add(lk.target_station_id)
        adj[lk.target_station_id].add(lk.source_station_id)

    all_produced: set[str] = set()
    for prof in network.stations.values():
        all_produced.update(prof.produces)
    for sid, prof in network.stations.items():
        for comm in prof.consumes:
            if comm not in all_produced:
                errors.append(f"unproduced_consumer_demand:{sid}:{comm}")

    # Graph connectivity from Asteroid Belt Ceres hub across all stations
    if network.stations:
        start_id = "ceres_low_depot" if "ceres_low_depot" in network.stations else sorted(network.stations.keys())[0]
        visited = {start_id}
        q: deque[str] = deque([start_id])
        while q:
            cur = q.popleft()
            for nxt in sorted(adj.get(cur, ())):
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
        unreachable = sorted(set(network.stations.keys()) - visited)
        if unreachable:
            errors.append(f"disconnected_supply_stations:{unreachable}")

    # 4. Verify live intra-SOI transfer feasibility per region (multi-drive readiness)
    verified_routes: dict[str, dict[str, Any]] = {}
    if check_intra_soi_routes:
        for reg in required_regions:
            sts = region_stations.get(reg, [])
            by_b: dict[str, list[StationSpec]] = {}
            for s in sts:
                by_b.setdefault(s.parent_body_id, []).append(s)
            pair: tuple[StationSpec, StationSpec] | None = None
            for bsts in by_b.values():
                if len(bsts) >= 2:
                    pair = (bsts[0], bsts[1])
                    break
            if pair is None:
                errors.append(f"region_missing_intra_soi_pair:{reg}")
                continue
            src_st, dst_st = pair
            src_berth = src_st.ports[0].berth_id
            dst_berth = dst_st.ports[0].berth_id
            p0 = catalogue.port_state_bci(src_st.station_id, src_berth, 0)
            node = HybridShipNode(
                ship_id=f"probe_{reg}",
                primary_body_id=src_st.parent_body_id,
                epoch_ns=0,
                position_m=p0.position_m,
                velocity_mps=p0.velocity_mps,
                fidelity="DOCKED",
                docked_station_id=src_st.station_id,
                docked_berth_id=src_berth,
                profile=get_propulsion_profile("nuclear_thermal"),
                engineering=ShipEngineeringState(
                    dry_mass_kg=3_800.0,
                    main_fuel_kg=1_800.0,
                    main_fuel_cap_kg=2_400.0,
                    rcs_fuel_kg=150.0,
                    rcs_fuel_cap_kg=150.0,
                    reactor_power_w=1_200_000.0,
                    radiator_area_m2=60.0,
                ),
            )
            plan = plan_station_transfer(
                catalogue,
                node,
                dst_st.station_id,
                dst_berth,
                profiles=("BALANCED",),
                max_wall_s=3.0,
            )
            if not plan.get("ok") or not plan.get("candidates"):
                errors.append(f"region_intra_soi_route_failed:{reg}:{src_st.station_id}->{dst_st.station_id}:{plan.get('reason')}")
            else:
                c0 = plan["candidates"][0]
                verified_routes[reg] = {
                    "src_station_id": src_st.station_id,
                    "dst_station_id": dst_st.station_id,
                    "dst_berth_id": dst_berth,
                    "dv_mps": c0.total_dv_mps,
                    "tof_s": c0.arrival_epoch_ns / 1e9 - c0.depart_epoch_ns / 1e9,
                }

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "body_count": len(catalogue.bodies),
        "station_count": len(catalogue.stations),
        "region_count": len(region_stations),
        "link_count": len(network.links),
        "verified_routes": verified_routes,
    }
