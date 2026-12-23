"""Conserved Persistent Universe Station Hangar Warehouses & Player Refinery Recipes (PU-34, ADR-122).

Every recipe obeys strict mass conservation (`input_mass_kg == output_mass_kg + loss_kg`)
verified by `audit_recipe_conservation`, charges zero-sum credits to the station wallet,
and tracks finite commodity minor units cleanly inside `PhysicalTradeEngine.reconcile_ledger()`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .supply_network import ProductionRecipe, audit_recipe_conservation

HANGAR_CAPACITY_KG = 5_000.0
MAX_REFINERY_BATCHES = 10
REFINERY_STANDING_PER_BATCH = 1
REFINERY_MAX_STANDING_PER_JOB = 3
PUMPABLE_TANK_COMMODITIES = frozenset({"main_fuel_kg", "rcs_fuel_kg", "o2_kg"})


@dataclass(frozen=True)
class PlayerRefineryRecipeSpec:
    """Declarative industrial refinery recipe available to docked players at public stations."""

    recipe_id: str
    title: str
    category: str  # PROPELLANT | LIFE_SUPPORT | FABRICATION
    inputs: dict[str, float]
    outputs: dict[str, float]
    loss_kg: float
    duration_s: float
    base_fee_minor: int
    power_mw: float = 6.0
    description: str = ""

    def as_production_recipe(self) -> ProductionRecipe:
        return ProductionRecipe(
            recipe_id=self.recipe_id,
            inputs=dict(self.inputs),
            outputs=dict(self.outputs),
            cycle_hours=max(1e-4, float(self.duration_s) / 3600.0),
            power_mw=float(self.power_mw),
            loss_kg=float(self.loss_kg),
            extraction_source="",
            extraction_mass_kg=0.0,
            byproduct_note=self.description,
        )

    def to_dict(self, *, discount_pct: int = 0) -> dict[str, Any]:
        disc = max(0, min(50, int(discount_pct)))
        eff_fee = int(round(self.base_fee_minor * (100 - disc) / 100.0))
        return {
            "recipe_id": self.recipe_id,
            "title": self.title,
            "category": self.category,
            "inputs": {k: float(v) for k, v in sorted(self.inputs.items())},
            "outputs": {k: float(v) for k, v in sorted(self.outputs.items())},
            "loss_kg": float(self.loss_kg),
            "duration_s": float(self.duration_s),
            "base_fee_minor": int(self.base_fee_minor),
            "fee_minor": eff_fee,
            "fee_cr": round(eff_fee / 100.0, 2),
            "discount_pct": disc,
            "description": self.description,
        }


PLAYER_REFINERY_RECIPES: dict[str, PlayerRefineryRecipeSpec] = {
    "ice_electrolysis": PlayerRefineryRecipeSpec(
        recipe_id="ice_electrolysis",
        title="Cryo-Ice Electrolysis",
        category="PROPELLANT",
        inputs={"water_ice_kg": 100.0},
        outputs={"main_fuel_kg": 60.0, "o2_kg": 35.0},
        loss_kg=5.0,
        duration_s=120.0,
        base_fee_minor=35_000,
        power_mw=8.0,
        description="Splits harvested raw water ice into reaction propellant and breathable oxygen (5 kg mineral slag loss).",
    ),
    "ice_purification": PlayerRefineryRecipeSpec(
        recipe_id="ice_purification",
        title="Potable Water Purification",
        category="LIFE_SUPPORT",
        inputs={"water_ice_kg": 100.0},
        outputs={"potable_water_kg": 92.0},
        loss_kg=8.0,
        duration_s=90.0,
        base_fee_minor=22_000,
        power_mw=4.0,
        description="Distills and remineralizes raw ice into potable habitat drinking water (8 kg brine loss).",
    ),
    "rcs_synthesis": PlayerRefineryRecipeSpec(
        recipe_id="rcs_synthesis",
        title="RCS Monopropellant Synthesis",
        category="PROPELLANT",
        inputs={"water_ice_kg": 60.0, "volatiles_kg": 40.0},
        outputs={"rcs_fuel_kg": 92.0},
        loss_kg=8.0,
        duration_s=150.0,
        base_fee_minor=42_000,
        power_mw=6.5,
        description="Catalyzes cryo-ice and industrial volatiles into pressurized RCS monopropellant (8 kg vent loss).",
    ),
    "hull_fabrication": PlayerRefineryRecipeSpec(
        recipe_id="hull_fabrication",
        title="Repair Module Fabrication",
        category="FABRICATION",
        inputs={"refined_ore_kg": 80.0, "volatiles_kg": 20.0},
        outputs={"repair_units": 9.0},
        loss_kg=10.0,
        duration_s=180.0,
        base_fee_minor=55_000,
        power_mw=9.0,
        description="Fabricates 9 structural hull-patch repair modules (90 kg) from smelted alloy and volatiles (10 kg swarf loss).",
    ),
    "spares_machining": PlayerRefineryRecipeSpec(
        recipe_id="spares_machining",
        title="Precision Spares CNC Machining",
        category="FABRICATION",
        inputs={"refined_ore_kg": 75.0, "volatiles_kg": 25.0},
        outputs={"machine_parts_kg": 90.0},
        loss_kg=10.0,
        duration_s=210.0,
        base_fee_minor=68_000,
        power_mw=10.0,
        description="Machines turbine bearings, drive spares, and ordnance assemblies from smelted alloy (10 kg scrap loss).",
    ),
    "filtration_assembly": PlayerRefineryRecipeSpec(
        recipe_id="filtration_assembly",
        title="Filtration & Pump Assembly",
        category="FABRICATION",
        inputs={"refined_ore_kg": 60.0, "volatiles_kg": 40.0},
        outputs={"filtration_spares_kg": 90.0},
        loss_kg=10.0,
        duration_s=180.0,
        base_fee_minor=60_000,
        power_mw=7.5,
        description="Builds high-pressure cryogenic seals and pump rotors for outer-system depots (10 kg slag loss).",
    ),
}


def audit_player_refinery_recipes(commodity_specs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Audit all player refinery recipes for exact physical mass conservation."""
    results: dict[str, Any] = {}
    all_ok = True
    for rid, spec in sorted(PLAYER_REFINERY_RECIPES.items()):
        chk = audit_recipe_conservation(spec.as_production_recipe(), commodity_specs=commodity_specs)
        results[rid] = chk
        if not chk["ok"]:
            all_ok = False
    return {"ok": all_ok, "recipes": results}


@dataclass
class RefineryJob:
    """Persisted physical player refinery work order running on the shared universe clock."""

    job_id: str
    station_id: str
    owner_account_id: str
    submitted_by: str
    ship_id: str
    recipe_id: str
    batches: int
    inputs_minor: dict[str, int]
    outputs_minor: dict[str, int]
    fee_minor: int
    started_ns: int
    complete_ns: int
    status: str = "IN_PROGRESS"  # IN_PROGRESS | COMPLETED | CANCELLED
    receipt_id: str | None = None
    completed_ns: int | None = None
    command_id: str | None = None

    def to_dict(self, *, now_ns: int | None = None) -> dict[str, Any]:
        dur_ns = max(1, int(self.complete_ns) - int(self.started_ns))
        if self.status == "COMPLETED":
            prog = 1.0
            rem_s = 0.0
        elif self.status == "CANCELLED":
            prog = 0.0
            rem_s = 0.0
        elif now_ns is not None:
            elapsed = max(0, int(now_ns) - int(self.started_ns))
            prog = min(1.0, elapsed / float(dur_ns))
            rem_s = max(0.0, (int(self.complete_ns) - int(now_ns)) / 1_000_000_000.0)
        else:
            prog = 0.0
            rem_s = dur_ns / 1_000_000_000.0
        spec = PLAYER_REFINERY_RECIPES.get(self.recipe_id)
        return {
            "job_id": self.job_id,
            "station_id": self.station_id,
            "owner_account_id": self.owner_account_id,
            "submitted_by": self.submitted_by,
            "ship_id": self.ship_id,
            "recipe_id": self.recipe_id,
            "title": spec.title if spec is not None else self.recipe_id,
            "batches": int(self.batches),
            "inputs_minor": {k: int(v) for k, v in sorted(self.inputs_minor.items())},
            "outputs_minor": {k: int(v) for k, v in sorted(self.outputs_minor.items())},
            "fee_minor": int(self.fee_minor),
            "fee_cr": round(int(self.fee_minor) / 100.0, 2),
            "started_ns": int(self.started_ns),
            "complete_ns": int(self.complete_ns),
            "status": self.status,
            "progress": round(prog, 4),
            "remaining_s": round(rem_s, 1),
            "receipt_id": self.receipt_id,
            "completed_ns": int(self.completed_ns) if self.completed_ns is not None else None,
            "command_id": self.command_id,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "RefineryJob":
        return cls(
            job_id=str(raw["job_id"]),
            station_id=str(raw["station_id"]),
            owner_account_id=str(raw["owner_account_id"]),
            submitted_by=str(raw.get("submitted_by", raw["owner_account_id"])),
            ship_id=str(raw.get("ship_id", "")),
            recipe_id=str(raw["recipe_id"]),
            batches=max(1, int(raw.get("batches", 1))),
            inputs_minor={str(k): int(v) for k, v in (raw.get("inputs_minor") or {}).items() if int(v) > 0},
            outputs_minor={str(k): int(v) for k, v in (raw.get("outputs_minor") or {}).items() if int(v) > 0},
            fee_minor=max(0, int(raw.get("fee_minor", 0))),
            started_ns=int(raw.get("started_ns", 0)),
            complete_ns=int(raw.get("complete_ns", 0)),
            status=str(raw.get("status", "IN_PROGRESS")),
            receipt_id=str(raw["receipt_id"]) if raw.get("receipt_id") else None,
            completed_ns=int(raw["completed_ns"]) if raw.get("completed_ns") is not None else None,
            command_id=str(raw["command_id"]) if raw.get("command_id") else None,
        )
