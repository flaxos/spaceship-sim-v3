"""Accelerated Deterministic 30-Day Sol Economy & Logistics Simulator (CS-05 · ADR-100).

Executes an in-memory, zero-disk-write Sol logistics dry-run (`30 days = 2,592,000 s` default,
completing in `< 3 s`) over the real 32-body / 35-station Sol `CelestialCatalogue`,
`HybridPropagationScheduler`, `PhysicalTradeEngine`, and `NpcLogisticsDirector`.

Returns:
- Per-region daily stock curves (`region_stock_curves`) across all 9 Sol regions
- Per-commodity daily price histories (`price_histories`) in Credits/unit
- Bottleneck warnings (`bottleneck_warnings`: stockouts, blocked recipe inputs, capacity stalls, refuel gaps)
- Strict double-entry ledger & zero-phantom conservation verdict (`conservation_verdict`)
"""
from __future__ import annotations

import time
from typing import Any

from ..universe.clock import NS_PER_SECOND
from ..universe.ephemeris import SOL_REQUIRED_REGIONS, build_sol_system_catalogue
from ..universe.npc_logistics import DEFAULT_SOL_NPC_COUNT, NpcLogisticsDirector
from ..universe.scheduler import HybridPropagationScheduler
from ..universe.supply_network import ProductionRecipe, StationSupplyProfile
from ..universe.trade import COMMODITY_SPECS, CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT, CommoditySpec, PhysicalTradeEngine
from .attributes_schema import STOCK_ATTRIBUTE_PACK_ID, evaluate_attribute_pack, stock_canonical_attributes

TRACKED_SPARKLINE_COMMODITIES: tuple[str, ...] = (
    "main_fuel_kg",
    "water_ice_kg",
    "rations_kg",
    "o2_kg",
    "machine_parts_kg",
    "repair_units",
)

REFERENCE_PRICE_STATIONS: tuple[str, ...] = (
    "ceres_low_depot",
    "earth_leo_gateway",
    "titan_industrial_hub",
)

_CACHED_SOL_CATALOGUE = None


def _get_sol_catalogue():
    global _CACHED_SOL_CATALOGUE
    if _CACHED_SOL_CATALOGUE is None:
        _CACHED_SOL_CATALOGUE = build_sol_system_catalogue()
    return _CACHED_SOL_CATALOGUE


def _build_commodity_specs_for_pack(resolved_pack: dict[str, Any]) -> dict[str, CommoditySpec]:
    comm_cfg = (resolved_pack.get("economy") or {}).get("commodities") or {}
    out: dict[str, CommoditySpec] = {}
    for cid, stock_spec in COMMODITY_SPECS.items():
        ov = comm_cfg.get(cid)
        if not isinstance(ov, dict):
            out[cid] = stock_spec
            continue
        out[cid] = CommoditySpec(
            commodity_id=cid,
            name=str(ov.get("name", stock_spec.name)),
            unit=stock_spec.unit,
            kg_per_minor_unit=float(ov.get("kg_per_minor_unit", stock_spec.kg_per_minor_unit)),
            base_price_minor=int(ov.get("base_price_minor", stock_spec.base_price_minor)),
            min_price_minor=int(ov.get("min_price_minor", stock_spec.min_price_minor)),
            max_price_minor=int(ov.get("max_price_minor", stock_spec.max_price_minor)),
            target_stock_minor=int(ov.get("target_stock_minor", stock_spec.target_stock_minor)),
            default_station_cap_minor=stock_spec.default_station_cap_minor,
            storable_in_cargo=stock_spec.storable_in_cargo,
            grade=stock_spec.grade,
            demand_tier=stock_spec.demand_tier,
            handling_profile=stock_spec.handling_profile,
            volume_m3_per_unit=stock_spec.volume_m3_per_unit,
            lot_size_units=stock_spec.lot_size_units,
            is_propellant=stock_spec.is_propellant,
            description=stock_spec.description,
        )
    return out


def _apply_pack_recipes_to_director(director: NpcLogisticsDirector, resolved_pack: dict[str, Any]) -> None:
    arch_recipes = (resolved_pack.get("economy") or {}).get("archetype_recipes") or {}
    if not arch_recipes:
        return
    updated_stations: dict[str, StationSupplyProfile] = {}
    for sid, prof in director.network.stations.items():
        ov = arch_recipes.get(prof.archetype)
        if not isinstance(ov, dict):
            updated_stations[sid] = prof
            continue
        rec0 = prof.recipes[0] if prof.recipes else None
        rec_obj = ProductionRecipe(
            recipe_id=str(ov["recipe_id"]),
            inputs={str(k): float(v) for k, v in ov["inputs"].items()},
            outputs={str(k): float(v) for k, v in ov["outputs"].items()},
            cycle_hours=float(ov["cycle_hours"]),
            power_mw=float(rec0.power_mw) if rec0 is not None else 8.0,
            loss_kg=float(rec0.loss_kg) if rec0 is not None else 0.0,
            extraction_source=str(rec0.extraction_source) if rec0 is not None else "",
            extraction_mass_kg=float(rec0.extraction_mass_kg) if rec0 is not None else 0.0,
            byproduct_note=str(rec0.byproduct_note) if rec0 is not None else "",
        )
        all_recs = (rec_obj,) + tuple(prof.recipes[1:])
        produces_set = tuple(dict.fromkeys(list(rec_obj.outputs.keys()) + list(prof.produces)))
        consumes_set = tuple(dict.fromkeys(list(rec_obj.inputs.keys()) + list(prof.consumes)))
        updated_stations[sid] = StationSupplyProfile(
            station_id=prof.station_id,
            region_id=prof.region_id,
            parent_body_id=prof.parent_body_id,
            archetype=prof.archetype,
            faction=prof.faction,
            public_visible=prof.public_visible,
            produces=produces_set,
            consumes=consumes_set,
            recipes=all_recs,
            initial_stocks=dict(prof.initial_stocks),
            service_rates=dict(prof.service_rates),
        )
    director.network.stations = updated_stations
    director.recipe_states.clear()
    director._init_recipes_from_network()


def simulate_sol_economy(
    attribute_pack: dict[str, Any] | None = None,
    *,
    days: int = 30,
    npc_count: int = 72,
    seed: int = 2026,
) -> dict[str, Any]:
    """Run an accelerated deterministic Sol logistics dry-run (default 30 days = 2,592,000 s)."""
    t0 = time.perf_counter()
    sim_days = max(1, min(90, int(days)))
    fleet_count = max(12, min(140, int(npc_count)))
    sim_seed = int(seed)

    if attribute_pack is None:
        resolved = stock_canonical_attributes()
    else:
        pid = str(attribute_pack.get("pack_id") or "sim_preview_pack")
        doc_in = dict(attribute_pack)
        doc_in["pack_id"] = pid
        resolved = evaluate_attribute_pack(doc_in, allow_stock_id=True)["resolved"]

    catalogue = _get_sol_catalogue()
    custom_comm_specs = _build_commodity_specs_for_pack(resolved)
    upkeep_6h = dict((resolved.get("economy") or {}).get("station_upkeep_6h") or {})

    scheduler = HybridPropagationScheduler(catalogue)
    trade = PhysicalTradeEngine(
        catalogue,
        scheduler,
        universe_id="cs05_economy_dry_run",
        commodity_specs=custom_comm_specs,
    )
    logistics = NpcLogisticsDirector(
        catalogue,
        scheduler,
        trade,
        registry=None,
        universe_id="cs05_economy_dry_run",
        seed=sim_seed,
        upkeep_6h=upkeep_6h,
    )
    _apply_pack_recipes_to_director(logistics, resolved)
    logistics.seed_fleet(count=fleet_count, epoch_ns=0)
    logistics.enable_economy(True)

    public_stations = [
        sid for sid, st in sorted(catalogue.stations.items()) if st.public_visible
    ]
    stations_by_region: dict[str, list[str]] = {rid: [] for rid in SOL_REQUIRED_REGIONS}
    for sid in public_stations:
        rid = logistics._station_region(sid)
        stations_by_region.setdefault(rid, []).append(sid)

    days_axis: list[int] = list(range(0, sim_days + 1))
    region_curves: dict[str, dict[str, list[float]]] = {
        rid: {cid: [] for cid in (*TRACKED_SPARKLINE_COMMODITIES, "total_tracked_units")}
        for rid in sorted(stations_by_region.keys())
    }
    price_curves: dict[str, dict[str, list[float]]] = {
        cid: {
            "sol_mean_cr": [],
            **{f"{ref_sid}_cr": [] for ref_sid in REFERENCE_PRICE_STATIONS if ref_sid in catalogue.stations},
        }
        for cid in sorted(custom_comm_specs.keys())
    }

    def _sample_day() -> None:
        for rid, sids in stations_by_region.items():
            tot_u = 0.0
            for cid in TRACKED_SPARKLINE_COMMODITIES:
                qty_m = sum(trade.inventory[(sid, cid)].quantity_minor for sid in sids if (sid, cid) in trade.inventory)
                qty_u = round(qty_m / float(MINOR_PER_UNIT), 2)
                region_curves[rid][cid].append(qty_u)
                tot_u += qty_u
            region_curves[rid]["total_tracked_units"].append(round(tot_u, 2))

        for cid in sorted(custom_comm_specs.keys()):
            prices_m = [trade.unit_price_minor(sid, cid) for sid in public_stations]
            mean_cr = round((sum(prices_m) / max(1, len(prices_m))) / float(CURRENCY_MINOR_PER_CR), 2)
            price_curves[cid]["sol_mean_cr"].append(mean_cr)
            for ref_sid in REFERENCE_PRICE_STATIONS:
                if ref_sid in catalogue.stations:
                    p_cr = round(trade.unit_price_minor(ref_sid, cid) / float(CURRENCY_MINOR_PER_CR), 2)
                    price_curves[cid][f"{ref_sid}_cr"].append(p_cr)

    _sample_day()
    day_ns_step = 86_400 * NS_PER_SECOND
    for day_idx in range(1, sim_days + 1):
        target_ns = day_idx * day_ns_step
        # Run intermediate logistics/recipe/trade events at full precision and sync nodes at end of each simulated day
        logistics.advance_to(
            target_ns,
            runtime=None,
            drive_scheduler=False,
            sync_all_nodes=(day_idx == sim_days),
        )
        _sample_day()

    pub = logistics.public_summary()
    ledger = trade.reconcile_ledger()

    # Build rich price summaries + bottleneck diagnostics
    price_histories: dict[str, dict[str, Any]] = {}
    for cid, series_map in price_curves.items():
        mean_arr = series_map["sol_mean_cr"]
        p0 = mean_arr[0] if mean_arr else 0.0
        p_end = mean_arr[-1] if mean_arr else 0.0
        pct = round(((p_end - p0) / p0) * 100.0, 2) if p0 > 1e-6 else 0.0
        price_histories[cid] = {
            "commodity_id": cid,
            "name": custom_comm_specs[cid].name,
            "unit": custom_comm_specs[cid].unit,
            "start_cr": p0,
            "end_cr": p_end,
            "min_cr": min(mean_arr) if mean_arr else 0.0,
            "max_cr": max(mean_arr) if mean_arr else 0.0,
            "delta_pct": pct,
            "series": series_map,
        }

    bottleneck_warnings: list[dict[str, Any]] = []
    for reg_row in pub.get("regions", ()):
        rid = str(reg_row["region_id"])
        if not reg_row.get("refuel_chain_ok", True):
            bottleneck_warnings.append({
                "severity": "CRITICAL",
                "kind": "refuel_chain_broken",
                "region_id": rid,
                "message": f"Region '{rid}' lost refuelling chain coverage during {sim_days}-day simulation.",
            })
        st_outs = int(reg_row.get("stockouts_count", 0))
        if st_outs > 0:
            bottleneck_warnings.append({
                "severity": "WARN" if st_outs < 12 else "HIGH",
                "kind": "regional_upkeep_stockout",
                "region_id": rid,
                "count": st_outs,
                "message": f"Region '{rid}' experienced {st_outs} station 6h-upkeep stockout(s) over {sim_days} days.",
            })

    for (sid, rec_id), rs in sorted(logistics.recipe_states.items()):
        if rs.runs_blocked_input > max(2, rs.runs_completed):
            prof = logistics.network.stations.get(sid)
            rec_obj = next((r for r in (prof.recipes if prof else ()) if r.recipe_id == rec_id), None)
            in_names = ", ".join(sorted(rec_obj.inputs.keys())) if rec_obj else "inputs"
            bottleneck_warnings.append({
                "severity": "WARN",
                "kind": "recipe_input_starvation",
                "station_id": sid,
                "region_id": logistics._station_region(sid),
                "recipe_id": rec_id,
                "runs_completed": int(rs.runs_completed),
                "runs_blocked_input": int(rs.runs_blocked_input),
                "message": f"{sid} ({rec_id}) blocked on [{in_names}] {rs.runs_blocked_input} times vs {rs.runs_completed} completed cycles.",
            })
        if rs.runs_blocked_cap > max(4, rs.runs_completed):
            bottleneck_warnings.append({
                "severity": "INFO",
                "kind": "recipe_output_saturated",
                "station_id": sid,
                "region_id": logistics._station_region(sid),
                "recipe_id": rec_id,
                "runs_blocked_cap": int(rs.runs_blocked_cap),
                "message": f"{sid} ({rec_id}) reached station storage capacity {rs.runs_blocked_cap} times.",
            })

    zero_sum_money_ok = int(ledger["total_wallet_minor"]) == int(ledger["seed_capital_minor"])
    escrow_match_ok = int(ledger["escrow_balance_minor"]) == int(ledger["locked_escrow_minor"])
    conservation_ok = bool(
        ledger["ok"]
        and int(ledger["phantom_replenishments"]) == 0
        and zero_sum_money_ok
        and escrow_match_ok
        and bool(ledger["commodity_conservation_ok"])
    )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ok": True,
        "pack_id": str(resolved.get("pack_id") or STOCK_ATTRIBUTE_PACK_ID),
        "days": sim_days,
        "sim_duration_s": sim_days * 86_400,
        "wall_elapsed_ms": elapsed_ms,
        "days_axis": days_axis,
        "tracked_commodities": list(TRACKED_SPARKLINE_COMMODITIES),
        "region_stock_curves": region_curves,
        "price_histories": price_histories,
        "bottleneck_warnings": bottleneck_warnings,
        "conservation_verdict": {
            "ok": conservation_ok,
            "phantom_replenishments": int(ledger["phantom_replenishments"]),
            "zero_sum_money_ok": zero_sum_money_ok,
            "escrow_balance_ok": escrow_match_ok,
            "commodity_conservation_ok": bool(ledger["commodity_conservation_ok"]),
            "commodity_discrepancies_minor": dict(ledger["commodity_discrepancies_minor"]),
            "total_wallet_minor": int(ledger["total_wallet_minor"]),
            "seed_capital_minor": int(ledger["seed_capital_minor"]),
            "escrow_balance_minor": int(ledger["escrow_balance_minor"]),
            "locked_escrow_minor": int(ledger["locked_escrow_minor"]),
            "settlement_count": int(ledger["settlement_count"]),
            "movement_count": int(ledger["movement_count"]),
        },
        "summary": {
            "npc_count": len(logistics.npc_ships),
            "active_npc_vessels": int(pub["active_npc_vessels"]),
            "trips_completed": int(pub["trips_completed"]),
            "npc_dispatches": int(pub["npc_dispatches"]),
            "contracts_generated": int(pub["contracts_generated"]),
            "contracts_completed": int(pub["contracts_completed"]),
            "contracts_failed": int(pub["contracts_failed"]),
            "recipes_completed": int(pub["recipes_completed"]),
            "recipes_blocked_input": int(pub["recipes_blocked_input"]),
            "recipes_blocked_cap": int(pub["recipes_blocked_cap"]),
            "stockouts_count": int(pub["stockouts_count"]),
            "refuelling_chains_ok": bool(pub["refuelling_chains_ok"]),
            "missing_refuel_regions": list(pub["missing_refuel_regions"]),
            "regions": list(pub["regions"]),
        },
    }
