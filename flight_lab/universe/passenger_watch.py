"""Opt-in watch officer brief, destination preparation, coast updates, and return summary per ship."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from typing import Any

from .clock import NS_PER_SECOND
from .crew_ops import PROVISION_FOOD_KG_PER_DAY, PROVISION_WATER_KG_PER_DAY
from .trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT

WATCH_DELAY_NS = 30 * 60 * NS_PER_SECOND
MEAL_FATIGUE_RELIEF = 0.12
FREIGHT_PREFIX = "freight:"

WATCH_ACTIONS = frozenset({
    "watch_open",
    "watch_dismiss",
    "watch_serve_meal",
    "watch_keep_stores",
    "watch_set_quiet_mode",
    "watch_book_service",
    "watch_cancel_booking",
    "watch_fulfill_booking",
    "watch_set_practice",
    "watch_rest_crew",
})

_SERVICE_LABELS = {
    "refuel_main": "Reaction propellant top-off",
    "resupply_provisions": "Galley water, rations & medical resupply",
    "dockyard_inspection": "Berthside engineering & wear inspection",
    "repair_hull": "Dockyard hull & subsystem repair",
}

_SERVICE_SHORT_NAMES = {
    "refuel_main": "propellant fueling",
    "refuel_rcs": "RCS monopropellant fueling",
    "resupply_o2": "oxygen resupply",
    "repair_hull": "hull repair yard",
    "drydock_refit": "drydock refit bay",
}

_COMMODITY_PLAIN = {
    "main_fuel_kg": "reaction propellant",
    "rcs_fuel_kg": "RCS propellant",
    "o2_kg": "oxygen",
    "he3_kg": "He-3 fusion pellets",
    "potable_water_kg": "potable water",
    "rations_kg": "ship rations",
    "medical_kg": "medical supplies",
    "machine_parts_kg": "machine spares",
    "repair_units": "repair plates",
    "water_ice_kg": "water ice",
    "refined_metal_kg": "refined alloys",
    "raw_ore_kg": "raw ore",
}


def _plain_commodity(cid: str) -> str:
    return _COMMODITY_PLAIN.get(str(cid), str(cid).replace("_kg", "").replace("_", " "))


def _fmt_duration(seconds: float) -> str:
    sec = max(0, int(round(float(seconds))))
    if sec < 60:
        return f"{sec}s"
    mins = (sec + 30) // 60
    hours, rem_m = divmod(mins, 60)
    if hours >= 24:
        days, rem_h = divmod(hours, 24)
        return f"{days}d {rem_h}h"
    if hours > 0:
        return f"{hours}h {rem_m:02d}m"
    return f"{rem_m} min"


@dataclass
class PassengerWatch:
    manifest_id: str
    started_ns: int
    water_kg: float
    food_kg: float
    peak_fatigue: float
    underway_ns: int | None = None
    arrived_ns: int | None = None
    offered_ns: int | None = None
    closed: bool = False
    dismissed: bool = False
    decision: str = ""
    entries: list[tuple[int, str]] = field(default_factory=list)
    freight_title: str = ""
    freight_destination: str = ""
    origin_station_id: str = ""
    quiet_mode: bool = False
    booking_seq: int = 0
    bookings: list[dict[str, Any]] = field(default_factory=list)


def freight_contract(director, watch_id):
    return director.world.trade.contracts.get(watch_id.removeprefix(FREIGHT_PREFIX))


def _loaded_contract(contract, sid):
    return (contract is not None and contract.assigned_ship_id == sid
            and contract.status == "IN_PROGRESS"
            and contract.loaded_minor > contract.delivered_minor)


def _freight_eligible(contract, sid, dock_st):
    return (_loaded_contract(contract, sid) and contract.mission_kind in ("CARGO", "RESUPPLY")
            and contract.reward_minor > 0 and contract.dest_station_id != dock_st)


def freight_candidate(director, sid, dock_st):
    for contract in director.world.trade.contracts.values():
        watch_id = FREIGHT_PREFIX + contract.contract_id
        if _freight_eligible(contract, sid, dock_st) and watch_id not in director.opened_freight_watches:
            return {"manifest_id": watch_id, "title": contract.title}
    return None


def _status(watch):
    if watch.dismissed:
        return "dismissed"
    if watch.closed:
        return "closed"
    return "active"


def _meal(director, sid, pax_count):
    world = director.world
    roster = world.crew_ops.rosters.get(sid, ())
    resting = [member for member in roster if member.status == "RESTING" and member.fatigue >= 0.05]
    diners = pax_count + len(resting)
    water, food = round(0.75 * diners, 2), round(0.35 * diners, 2)
    souls = 1 + len(roster) + director.boarded_provisions_equivalent(sid)
    eng = world.scheduler.nodes[sid].engineering
    # Preserve a full day of normal shipboard consumption after the extra service.
    stocked = (diners > 0 and eng.water_kg - water >= souls * PROVISION_WATER_KG_PER_DAY
               and eng.food_kg - food >= souls * PROVISION_FOOD_KG_PER_DAY)
    return resting, water, food, stocked


def _pending(watch, node):
    return (_status(watch) == "active" and not watch.decision and watch.arrived_ns is None
            and watch.offered_ns is not None and not node.docked_station_id
            and node.fidelity != "DESTROYED")


def _elapsed_label(epoch_ns, started_ns):
    minutes = (epoch_ns - started_ns) // (60 * NS_PER_SECOND)
    hours, minutes = divmod(minutes, 60)
    return f"+{hours}h {minutes:02d}m" if hours else f"+{minutes} min"


def _station_name(world, station_id: str) -> str:
    if not station_id:
        return "Unknown port"
    st = world.catalogue.stations.get(station_id)
    return st.name if st is not None else str(station_id).replace("_", " ").title()


def _berth_label(world, station_id: str, berth_id: str) -> str:
    if not berth_id:
        return ""
    st = world.catalogue.stations.get(station_id)
    if st is not None:
        for port in st.ports:
            if port.berth_id == berth_id and getattr(port, "label", ""):
                return str(port.label)
    return str(berth_id).replace("_", " ").title()


def _resolve_dest_and_origin(director, watch: PassengerWatch) -> tuple[str, str, bool, Any, Any]:
    freight = bool(watch.freight_destination)
    manifest = None if freight else director.manifests.get(watch.manifest_id)
    contract = freight_contract(director, watch.manifest_id) if freight else None
    dest_id = watch.freight_destination if freight else (manifest.dest_station_id if manifest is not None else "")
    origin_id = watch.origin_station_id or (
        (contract.source_station_id if contract is not None else "")
        if freight else (manifest.origin_station_id if manifest is not None else "")
    )
    return dest_id, origin_id, freight, manifest, contract


def _quote_destination_services(director, sid: str, node: Any, dest_id: str, now_ns: int) -> dict[str, Any]:
    """Compute real destination port conditions and bookable services from authoritative trade/crew/phase_b state."""
    world = director.world
    trade = world.trade
    eng = node.engineering
    dest_name = _station_name(world, dest_id)
    ind = trade.station_industry_status(dest_id) if dest_id in world.catalogue.stations else {}
    svc_avail = ind.get("service_availability") or {}
    halted_svcs = list(ind.get("halted_services") or ())
    halted_recipes = list(ind.get("halted_recipes") or ())
    blocked_inputs = list(ind.get("blocked_inputs") or ())
    svc_info = trade.station_services(dest_id) if dest_id in world.catalogue.stations else {}
    svc_rates = svc_info.get("service_rates") or {}

    berth_block = (
        world.phase_b.check_ship_berth_size(sid, dest_id)
        if hasattr(world, "phase_b") and dest_id in world.catalogue.stations
        else None
    )
    berth_compatible = berth_block is None
    berth_warning = str(berth_block.get("hint", "")) if isinstance(berth_block, dict) else ""

    crew = world.crew_ops.rosters.get(sid, ())
    souls = max(1.0, 1.0 + len(crew) + director.boarded_provisions_equivalent(sid))
    water_days = float(eng.water_kg) / max(0.1, souls * PROVISION_WATER_KG_PER_DAY)
    food_days = float(eng.food_kg) / max(0.1, souls * PROVISION_FOOD_KG_PER_DAY)
    prov_days = round(min(water_days, food_days), 1)

    fuel_cap = max(1.0, float(eng.main_fuel_cap_kg))
    fuel_cur = float(eng.main_fuel_kg)
    fuel_missing = max(0.0, fuel_cap - fuel_cur)
    fuel_pct = round(100.0 * fuel_cur / fuel_cap, 1)

    wear_fields = {
        "drive": float(getattr(eng, "drive_wear", 0.0)),
        "reactor": float(getattr(eng, "reactor_wear", 0.0)),
        "rcs": float(getattr(eng, "rcs_wear", 0.0)),
        "life_support": float(getattr(eng, "life_support_wear", 0.0)),
    }
    worst_sub, worst_wear = max(wear_fields.items(), key=lambda kv: kv[1])
    hull_pct = round(100.0 * float(getattr(eng, "hull_integrity", 1.0)), 1)
    peak_fatigue = max((float(m.fatigue) for m in crew), default=0.0)

    readiness_lines: list[str] = [
        f"Propellant {fuel_cur:.0f}/{fuel_cap:.0f} kg ({fuel_pct:.0f}%), provisions endurance {prov_days:.1f} days.",
    ]
    if worst_wear >= 0.12 or hull_pct < 98.0:
        readiness_lines.append(
            f"Hull {hull_pct:.0f}%; highest wear on {worst_sub.replace('_', ' ')} ({worst_wear * 100.0:.0f}%)."
        )
    if peak_fatigue >= 0.45:
        readiness_lines.append(
            f"Peak crew fatigue at {peak_fatigue:.0%}; consider rest or conservative drive practice."
        )
    if not berth_compatible and berth_warning:
        readiness_lines.append(berth_warning)

    # Port condition summary (grounded station voice)
    if halted_svcs:
        halted_labels = ", ".join(_SERVICE_SHORT_NAMES.get(s, s.replace("_", " ")) for s in halted_svcs)
        port_summary = f"{dest_name} reports halted {halted_labels}."
        if blocked_inputs:
            short_list = ", ".join(_plain_commodity(c) for c in blocked_inputs[:3])
            port_summary += f" Shortages affecting port output: {short_list}."
    elif blocked_inputs:
        short_list = ", ".join(_plain_commodity(c) for c in blocked_inputs[:3])
        port_summary = f"{dest_name} services online; local industry is short on {short_list}."
    else:
        role_note = str(ind.get("economic_role") or "").strip()
        port_summary = (
            f"{dest_name} docks and port services are online ({role_note})."
            if role_note
            else f"{dest_name} docks and port services are online."
        )

    offers: list[dict[str, Any]] = []

    # 1. Refuel Main Propellant offer (only available if destination refuel_main is ONLINE and berth fits)
    refuel_entry = svc_avail.get("refuel_main") or {}
    refuel_online = str(refuel_entry.get("status", "")).upper() == "ONLINE"
    refuel_avail_kg = float(refuel_entry.get("available_units", 0.0))
    refuel_target_kg = round(min(max(fuel_missing, min(150.0, fuel_cap * 0.25)), fuel_cap, refuel_avail_kg), 1)
    if fuel_missing > 1.0:
        refuel_target_kg = round(min(fuel_missing, refuel_avail_kg), 1)
    refuel_price_m = trade.unit_price_minor(dest_id, "main_fuel_kg", now_ns=now_ns) if dest_id in world.catalogue.stations else 0
    refuel_qty_m = int(round(refuel_target_kg * MINOR_PER_UNIT))
    refuel_cost_m = (refuel_qty_m * refuel_price_m) // MINOR_PER_UNIT if refuel_qty_m > 0 else 0
    refuel_rate = max(1.0, float(svc_rates.get("refuel_main", 20.0)))
    refuel_dur_s = int(max(30, round(refuel_target_kg / refuel_rate)))
    refuel_reason = ""
    if not berth_compatible:
        refuel_reason = "Requires Orbital Tender standoff; hull exceeds berth collar."
    elif not refuel_online or refuel_avail_kg < 1.0:
        refuel_reason = str(refuel_entry.get("reason") or "Propellant pumps are halted at this port.")
    elif refuel_target_kg <= 0.5:
        refuel_reason = "Main propellant tanks are already full."
    offers.append({
        "service_kind": "refuel_main",
        "label": _SERVICE_LABELS["refuel_main"],
        "available": bool(berth_compatible and refuel_online and refuel_target_kg >= 1.0),
        "recommended": bool(berth_compatible and refuel_online and (fuel_pct < 75.0 or fuel_missing >= 100.0)),
        "amount_kg": refuel_target_kg,
        "station_available_kg": round(refuel_avail_kg, 1),
        "estimated_cost_minor": int(refuel_cost_m),
        "estimated_cost_cr": round(refuel_cost_m / float(CURRENCY_MINOR_PER_CR), 2),
        "estimated_duration_s": refuel_dur_s,
        "timing_label": f"~{_fmt_duration(refuel_dur_s)} on berth confirmation",
        "unavailable_reason": refuel_reason,
    })

    # 2. Provisions resupply offer (check real potable_water_kg, rations_kg, medical_kg stock at destination)
    prov_targets = (
        ("potable_water_kg", "water_kg", float(getattr(eng, "water_cap_kg", 150.0))),
        ("rations_kg", "food_kg", float(getattr(eng, "food_cap_kg", 120.0))),
        ("medical_kg", "medical_kg", float(getattr(eng, "medical_cap_kg", 30.0))),
    )
    prov_stock_kg = 0.0
    prov_need_kg = 0.0
    prov_cost_m = 0
    for comm, attr, cap_kg in prov_targets:
        avail_m = trade.available_stock_minor(dest_id, comm) if dest_id in world.catalogue.stations else 0
        prov_stock_kg += avail_m / float(MINOR_PER_UNIT)
        cur_v = float(getattr(eng, attr, 0.0))
        need_v = max(0.0, cap_kg - cur_v)
        if need_v < 0.5 or avail_m <= 0:
            continue
        take_m = min(avail_m, int(round(need_v * MINOR_PER_UNIT)))
        if take_m <= 0:
            continue
        prov_need_kg += take_m / float(MINOR_PER_UNIT)
        p_m = trade.unit_price_minor(dest_id, comm, now_ns=now_ns)
        prov_cost_m += (take_m * p_m) // MINOR_PER_UNIT
    prov_dur_s = int(max(60, round(60.0 + prov_need_kg * 2.0)))
    prov_reason = ""
    if not berth_compatible:
        prov_reason = "Requires direct berth access for galley stores transfer."
    elif prov_stock_kg < 1.0:
        prov_reason = "Destination port has no water, rations, or medical stores in stock."
    elif prov_need_kg < 0.5:
        prov_reason = "Ship provisions lockers are near capacity; top-off optional after arrival."
    offers.append({
        "service_kind": "resupply_provisions",
        "label": _SERVICE_LABELS["resupply_provisions"],
        "available": bool(berth_compatible and prov_stock_kg >= 1.0),
        "recommended": bool(berth_compatible and prov_stock_kg >= 1.0 and (prov_days < 8.0 or prov_need_kg >= 10.0)),
        "amount_kg": round(prov_need_kg, 1),
        "station_available_kg": round(prov_stock_kg, 1),
        "estimated_cost_minor": int(prov_cost_m),
        "estimated_cost_cr": round(prov_cost_m / float(CURRENCY_MINOR_PER_CR), 2),
        "estimated_duration_s": prov_dur_s,
        "timing_label": f"~{_fmt_duration(prov_dur_s)} on berth confirmation",
        "unavailable_reason": prov_reason,
    })

    # 3. Berthside Engineering & Wear Inspection (uses crew_ops inspect on berth confirmation; notes dockyard spares status)
    repair_entry = svc_avail.get("repair_hull") or {}
    drydock_entry = svc_avail.get("drydock_refit") or {}
    yard_online = (
        str(repair_entry.get("status", "")).upper() == "ONLINE"
        or str(drydock_entry.get("status", "")).upper() == "ONLINE"
    )
    insp_reason = ""
    if not berth_compatible:
        insp_reason = "Direct berth collar required for yard inspection bay."
    elif not yard_online:
        insp_reason = str(
            repair_entry.get("reason")
            or drydock_entry.get("reason")
            or "Dockyard bay lacks repair plates and spares at this port."
        )
    offers.append({
        "service_kind": "dockyard_inspection",
        "label": _SERVICE_LABELS["dockyard_inspection"],
        "available": bool(berth_compatible and yard_online),
        "recommended": bool(berth_compatible and yard_online and (worst_wear >= 0.15 or hull_pct < 98.0)),
        "amount_kg": 0.0,
        "station_available_kg": round(float(repair_entry.get("available_units", 0.0)), 1),
        "estimated_cost_minor": 0,
        "estimated_cost_cr": 0.0,
        "estimated_duration_s": 180,
        "timing_label": "~3 min berth diagnostic (0 Cr; quotes parts if overhaul needed)",
        "unavailable_reason": insp_reason,
    })

    return {
        "station_id": dest_id,
        "station_name": dest_name,
        "berth_compatible": berth_compatible,
        "berth_warning": berth_warning,
        "halted_services": halted_svcs,
        "halted_recipes": halted_recipes,
        "blocked_inputs": blocked_inputs,
        "port_condition_summary": port_summary,
        "ship_readiness_lines": readiness_lines,
        "service_offers": offers,
        "propellant_pct": fuel_pct,
        "provisions_days": prov_days,
        "worst_wear_subsystem": worst_sub,
        "worst_wear_pct": round(worst_wear * 100.0, 1),
    }


def _build_coast_updates(
    director,
    sid: str,
    node: Any,
    watch: PassengerWatch,
    dest_advice: dict[str, Any],
    *,
    freight: bool,
    manifest: Any,
    contract: Any,
    now_ns: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Assemble grounded company, crew, passenger/cargo, and port coast updates + useful optional work."""
    world = director.world
    eng = node.engineering
    crew = world.crew_ops.rosters.get(sid, ())
    on_watch_members = [m for m in crew if m.status == "ON_WATCH"]
    resting_members = [m for m in crew if m.status == "RESTING"]
    peak_member = max(crew, key=lambda m: float(m.fatigue), default=None)
    practice = str(getattr(eng, "engineering_practice", "BALANCED")).upper()

    crew_summary = (
        f"{len(on_watch_members)} on watch, {len(resting_members)} resting; "
        f"engineering practice {practice.title()}."
    )
    if peak_member is not None and float(peak_member.fatigue) >= 0.35:
        crew_summary += f" {peak_member.name} is carrying {peak_member.fatigue:.0%} fatigue."

    # Company update (only when ship belongs to a real company)
    company_update: dict[str, Any] | None = None
    if hasattr(world, "companies"):
        co = world.companies.company_for_ship(sid)
        if co is not None:
            pnl = world.companies._company_pnl_summary(co)
            active_routes = [
                r for r in world.companies.routes.values()
                if r.company_id == co.company_id and r.status == "ACTIVE"
            ]
            latest_alert = dict(co.alerts[-1]) if co.alerts else None
            summary = (
                f"{co.name}: working capital {pnl['working_capital_cr']:,.0f} Cr, "
                f"net operating {pnl['net_operating_profit_cr']:+,.0f} Cr, "
                f"{len(active_routes)} active fleet route(s)."
            )
            if latest_alert and latest_alert.get("message"):
                summary += f" Latest dispatch: {latest_alert['message']}"
            company_update = {
                "company_id": co.company_id,
                "name": co.name,
                "working_capital_cr": pnl["working_capital_cr"],
                "net_operating_profit_cr": pnl["net_operating_profit_cr"],
                "active_routes": len(active_routes),
                "fleet_size": len(co.ship_ids),
                "latest_alert": latest_alert,
                "summary": summary,
            }

    # Passenger or Freight manifest update
    if freight:
        if contract is not None:
            rem_kg = round(max(0, contract.loaded_minor - contract.delivered_minor) / float(MINOR_PER_UNIT), 1)
            manifest_summary = (
                f"Contract hold: {rem_kg:.0f} kg {_plain_commodity(contract.commodity_id)} "
                f"bound for {dest_advice['station_name']} ({contract.reward_minor / CURRENCY_MINOR_PER_CR:,.2f} Cr on delivery)."
            )
        else:
            manifest_summary = f"Freight voyage bound for {dest_advice['station_name']}."
        high_g_warning = False
    else:
        pax_n = int(manifest.pax_count) if manifest is not None else 0
        g_lim = float(manifest.to_dict(now_ns=now_ns).get("comfort_g_limit", 1.1)) if manifest is not None else 1.1
        high_g_s = float(getattr(manifest, "high_g_exposure_s", 0.0)) if manifest is not None else 0.0
        high_g_warning = high_g_s >= 15.0
        fare_cr = (int(manifest.fare_minor) / float(CURRENCY_MINOR_PER_CR)) if manifest is not None else 0.0
        manifest_summary = (
            f"{pax_n} passengers aboard ({manifest.to_dict(now_ns=now_ns).get('cabin_class_label', '2nd Class')}, "
            f"comfort cap {g_lim:.2f} G) · {fare_cr:,.2f} Cr fare in escrow."
            if manifest is not None
            else f"Passenger voyage bound for {dest_advice['station_name']}."
        )
        if high_g_warning:
            manifest_summary += f" High-G exposure recorded ({high_g_s:.0f}s); keep burns smooth to protect fare."

    # Useful optional mid-voyage work driven by real ship state (captain-only opt-in)
    optional_work: list[dict[str, Any]] = []
    if _status(watch) == "active" and node.fidelity != "DESTROYED":
        if practice != "CONSERVATIVE":
            optional_work.append({
                "action": "watch_set_practice",
                "practice": "CONSERVATIVE",
                "label": "Ease drive wear (Conservative)",
                "detail": f"Currently {practice.title()}. Switching to Conservative trims wear accumulation during long coast legs.",
            })
        else:
            optional_work.append({
                "action": "watch_set_practice",
                "practice": "BALANCED",
                "label": "Restore Balanced practice",
                "detail": "Currently Conservative. Return engineering to Balanced output when ready for heavy manoeuvres.",
            })
        tired_on_watch = [m for m in on_watch_members if float(m.fatigue) >= 0.25]
        if tired_on_watch:
            top_tired = max(tired_on_watch, key=lambda m: float(m.fatigue))
            optional_work.append({
                "action": "watch_rest_crew",
                "crew_id": top_tired.crew_id,
                "label": f"Send {top_tired.name} to rest",
                "detail": f"{top_tired.name} ({top_tired.role.title()}) is at {top_tired.fatigue:.0%} fatigue on watch.",
            })

    updates = {
        "crew": {
            "summary": crew_summary,
            "engineering_practice": practice,
            "on_watch_count": len(on_watch_members),
            "resting_count": len(resting_members),
            "peak_fatigue_pct": round(max((float(m.fatigue) for m in crew), default=0.0) * 100.0, 1),
        },
        "company": company_update,
        "manifest": {
            "summary": manifest_summary,
            "high_g_warning": high_g_warning,
        },
        "port": {
            "summary": dest_advice["port_condition_summary"],
            "halted_services": list(dest_advice["halted_services"]),
        },
    }
    return updates, optional_work


def _build_grouped_notices_and_return_brief(
    director,
    sid: str,
    node: Any,
    watch: PassengerWatch,
    *,
    dest_id: str,
    origin_id: str,
    freight: bool,
    manifest: Any,
    contract: Any,
    pending_meal: bool,
    dest_advice: dict[str, Any],
    coast_updates: dict[str, Any],
    next_step: str,
    now_ns: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    world = director.world
    dest_name = _station_name(world, dest_id)
    origin_name = _station_name(world, origin_id) if origin_id else ""
    actionable: list[dict[str, Any]] = []
    advisory: list[dict[str, Any]] = []
    chatter: list[dict[str, Any]] = []

    pending_choices: list[str] = []
    expired_choices: list[str] = []

    if pending_meal:
        meal_title = "Crew meal break proposed" if freight else "Passengers asked to share a meal"
        meal_detail = (
            "Approve extra galley service for resting crew or keep water and rations in reserve."
            if freight
            else "Approve a shared galley meal using ship provisions or keep stores in reserve."
        )
        actionable.append({
            "id": "meal_decision",
            "severity": "ACTION_REQUIRED",
            "title": meal_title,
            "detail": meal_detail,
            "action_hint": "watch_serve_meal",
        })
        pending_choices.append(meal_title)
    elif watch.offered_ns is not None and not watch.decision and watch.arrived_ns is not None:
        expired_choices.append("Mid-voyage meal request expired at hard latch.")

    # Ready-at-berth bookings awaiting explicit captain confirmation (never auto-spent offline!)
    for bk in watch.bookings:
        st_b = str(bk.get("status", ""))
        lbl = str(bk.get("label", bk.get("service_kind", "Service")))
        if st_b == "READY_AT_BERTH":
            est_cr = float(bk.get("estimated_cost_cr", 0.0))
            actionable.append({
                "id": f"booking:{bk['booking_id']}",
                "severity": "ACTION_REQUIRED",
                "title": f"Booked service ready at berth: {lbl}",
                "detail": f"Confirm at {bk.get('station_name', dest_name)} (~{est_cr:,.2f} Cr). Nothing is charged until you authorize.",
                "action_hint": "watch_fulfill_booking",
                "booking_id": bk["booking_id"],
            })
            pending_choices.append(f"Confirm booked {lbl.lower()} at {bk.get('station_name', dest_name)}")
        elif st_b == "BOOKED":
            est_cr = float(bk.get("estimated_cost_cr", 0.0))
            advisory.append({
                "id": f"booking:{bk['booking_id']}",
                "severity": "ADVISORY",
                "title": f"Prepared for arrival: {lbl}",
                "detail": f"Queued for captain confirmation on docking at {bk.get('station_name', dest_name)} (~{est_cr:,.2f} Cr).",
            })
        elif st_b == "EXPIRED":
            expired_choices.append(f"Prepared booking expired unused: {lbl}.")

    # Arrival settlement action
    dock_st = str(node.docked_station_id or "") if node.fidelity == "DOCKED" else ""
    if not watch.closed and dock_st == dest_id:
        if freight:
            actionable.append({
                "id": "deliver_freight",
                "severity": "ACTION_REQUIRED",
                "title": f"Arrived at {dest_name} — unload contract freight",
                "detail": "Deliver the loaded cargo from the Trade desk to settle your contract payout.",
                "action_hint": "deliver_contract",
            })
            pending_choices.append(f"Deliver contract cargo at {dest_name}")
        else:
            actionable.append({
                "id": "disembark_pax",
                "severity": "ACTION_REQUIRED",
                "title": f"Arrived at {dest_name} — disembark rotation",
                "detail": "Clear passengers through the airlock to settle the escrowed fare.",
                "action_hint": "disembark",
            })
            pending_choices.append(f"Disembark passengers at {dest_name}")

    # Advisories from real port conditions, berth fit, reserves, wear, company alerts
    if not dest_advice["berth_compatible"] and dest_advice["berth_warning"]:
        advisory.append({
            "id": "berth_size_warning",
            "severity": "ADVISORY",
            "title": f"Berth collar advisory at {dest_name}",
            "detail": dest_advice["berth_warning"],
        })
    if dest_advice["halted_services"]:
        advisory.append({
            "id": "dest_port_shortage",
            "severity": "ADVISORY",
            "title": f"Service shortage at {dest_name}",
            "detail": dest_advice["port_condition_summary"],
        })
    if dest_advice["propellant_pct"] < 55.0:
        advisory.append({
            "id": "low_propellant_reserve",
            "severity": "ADVISORY",
            "title": f"Propellant at {dest_advice['propellant_pct']:.0f}%",
            "detail": (
                f"{dest_name} fueling is halted; plan an alternate fuel stop."
                if "refuel_main" in dest_advice["halted_services"]
                else f"You can book a berthside top-off at {dest_name} ahead of arrival."
            ),
        })
    if dest_advice["worst_wear_pct"] >= 20.0:
        advisory.append({
            "id": "subsystem_wear",
            "severity": "ADVISORY",
            "title": f"{dest_advice['worst_wear_subsystem'].replace('_', ' ').title()} wear at {dest_advice['worst_wear_pct']:.0f}%",
            "detail": "Ease engineering practice to Conservative during coast or book a berthside inspection.",
        })
    co_u = coast_updates.get("company")
    if isinstance(co_u, dict) and co_u.get("latest_alert"):
        al = co_u["latest_alert"]
        advisory.append({
            "id": "company_alert",
            "severity": "ADVISORY",
            "title": f"{co_u['name']} dispatch alert",
            "detail": str(al.get("message", "")),
        })

    # Routine chatter (collapsed/muted when quiet_mode is enabled)
    chatter.append({
        "id": "crew_watch_status",
        "severity": "LOG_CHATTER",
        "title": "Crew watch & engineering",
        "detail": coast_updates["crew"]["summary"],
    })
    chatter.append({
        "id": "manifest_status",
        "severity": "LOG_CHATTER",
        "title": "Voyage manifest",
        "detail": coast_updates["manifest"]["summary"],
    })
    if isinstance(co_u, dict):
        chatter.append({
            "id": "company_status",
            "severity": "LOG_CHATTER",
            "title": "Company operations",
            "detail": co_u["summary"],
        })
    if not dest_advice["halted_services"]:
        chatter.append({
            "id": "port_condition_nominal",
            "severity": "LOG_CHATTER",
            "title": f"{dest_name} port traffic & docks",
            "detail": dest_advice["port_condition_summary"],
        })

    counts = {
        "actionable": len(actionable),
        "advisory": len(advisory),
        "chatter": len(chatter),
    }
    visible_badge = counts["actionable"] if watch.quiet_mode else (counts["actionable"] + counts["advisory"])
    grouped = {
        "actionable": actionable,
        "advisory": advisory,
        "chatter": chatter,
        "counts": counts,
        "visible_badge_count": visible_badge,
    }

    # Structured Return Brief (readable on reconnect/return from offline voyage)
    ap = world.autonomy.active_plan_for_ship(sid) if hasattr(world, "autonomy") else None
    if dock_st:
        berth_lbl = _berth_label(world, dock_st, str(node.docked_berth_id or ""))
        cur_pos = (
            f"Docked at {_station_name(world, dock_st)} ({berth_lbl})"
            if berth_lbl
            else f"Docked at {_station_name(world, dock_st)}"
        )
    elif ap is not None:
        phase = str(ap.progress.phase or "TRANSIT").replace("_", " ").title()
        cur_pos = f"Underway to {dest_name} · {phase}"
    else:
        body_id = str(getattr(node, "primary_body_id", "") or "").replace("_", " ").title()
        cur_pos = f"In free flight near {body_id}" if body_id else "Underway in space"

    if watch.closed:
        completed_leg = (
            f"Completed voyage {origin_name} -> {dest_name}"
            if origin_name
            else f"Completed voyage to {dest_name}"
        )
    elif watch.arrived_ns is not None or dock_st == dest_id:
        completed_leg = (
            f"Arrived at {dest_name} from {origin_name}"
            if origin_name
            else f"Hard latch completed at {dest_name}"
        )
    elif watch.underway_ns is not None:
        completed_leg = (
            f"Departed {origin_name}; en route to {dest_name}"
            if origin_name
            else f"Underway toward {dest_name}"
        )
    else:
        completed_leg = (
            f"Preparing departure from {origin_name} to {dest_name}"
            if origin_name
            else f"Standing by for leg to {dest_name}"
        )

    if watch.closed:
        next_reason = "Voyage settlement is complete; dismiss this brief when finished reviewing the log."
    elif dock_st == dest_id:
        if freight and contract is not None:
            next_reason = (
                f"Hard latch confirmed at {dest_name}; unloading completes the contract "
                f"for {contract.reward_minor / CURRENCY_MINOR_PER_CR:,.2f} Cr."
            )
        elif manifest is not None:
            next_reason = (
                f"Hard latch confirmed at {dest_name}; disembarking completes the rotation "
                f"and settles {manifest.fare_minor / CURRENCY_MINOR_PER_CR:,.2f} Cr."
            )
        else:
            next_reason = f"Hard latch confirmed at {dest_name}."
    elif pending_meal:
        next_reason = (
            "The watch officer has an open galley request while you coast; "
            "it closes automatically on arrival if left unanswered."
        )
    elif dest_advice["halted_services"]:
        next_reason = dest_advice["port_condition_summary"]
    else:
        next_reason = (
            f"Course set for {dest_name}; routine watch continues while you are away with no offline auto-spending."
        )

    return_brief = {
        "current_position": cur_pos,
        "completed_leg": completed_leg,
        "pending_choices": pending_choices,
        "expired_choices": expired_choices,
        "next_action": next_step,
        "next_action_reason": next_reason,
        "quiet_mode": bool(watch.quiet_mode),
        "badge_count": visible_badge,
    }
    return grouped, return_brief


def watch_brief(director, sid):
    watch = director.watch_briefs.get(sid)
    node = director.world.scheduler.nodes.get(sid)
    if watch is None or node is None or watch.dismissed:
        return None
    now_ns = int(director.world.runtime.clock.sim_time_ns)
    dest_id, origin_id, freight, manifest, contract = _resolve_dest_and_origin(director, watch)
    destination = _station_name(director.world, dest_id)
    eng = node.engineering
    dock_instruction = ("Deliver the contract cargo to settle the freight payment." if freight
                        else "Disembark the rotation to settle the fare.")
    if watch.closed:
        next_step = "Watch closed."
    elif node.docked_station_id == dest_id:
        next_step = dock_instruction
    else:
        next_step = f"Hard latch at {destination}. {dock_instruction}"

    pending = _pending(watch, node)
    if freight:
        pending = pending and _loaded_contract(contract, sid)
    crew = director.world.crew_ops.rosters.get(sid, ())
    on_watch = ", ".join(member.name for member in crew if member.status == "ON_WATCH") or "Captain"
    fatigue = max((member.fatigue for member in crew), default=0.0)
    fatigue_change = (fatigue - watch.peak_fatigue) * 100
    lines = [f"On watch: {on_watch}. Peak crew fatigue {fatigue:.0%} ({fatigue_change:+.0f} points since opening).",
             f"Stores: {eng.water_kg:.1f} kg water ({eng.water_kg - watch.water_kg:+.1f}), "
             f"{eng.food_kg:.1f} kg rations ({eng.food_kg - watch.food_kg:+.1f}) since opening this brief."]
    if pending:
        resting, water, food, stocked = _meal(director, sid, 0 if freight else manifest.pax_count)
        crew_effect = (f"{', '.join(member.name for member in resting)} can recover up to 12 fatigue points each."
                       if resting else "No fatigued crew are off watch.")
        if not freight and not resting:
            crew_effect = "The meal is available to the passengers. " + crew_effect
        if freight and not resting:
            lines.append("Meal unavailable. " + crew_effect)
        else:
            lines.append(f"Optional meal: {water:g} kg water and {food:g} kg rations. {crew_effect}")
        if not stocked and (resting or not freight):
            lines.append("Meal unavailable until stores can cover it and leave a full day of provisions.")
    else:
        stocked = False

    dest_advice = _quote_destination_services(director, sid, node, dest_id, now_ns)
    coast_updates, optional_work = _build_coast_updates(
        director,
        sid,
        node,
        watch,
        dest_advice,
        freight=freight,
        manifest=manifest,
        contract=contract,
        now_ns=now_ns,
    )
    grouped_notices, return_brief = _build_grouped_notices_and_return_brief(
        director,
        sid,
        node,
        watch,
        dest_id=dest_id,
        origin_id=origin_id,
        freight=freight,
        manifest=manifest,
        contract=contract,
        pending_meal=pending,
        dest_advice=dest_advice,
        coast_updates=coast_updates,
        next_step=next_step,
        now_ns=now_ns,
    )

    return {
        "manifest_id": watch.manifest_id,
        "title": watch.freight_title if freight else manifest.title,
        "status": _status(watch),
        "quiet_mode": bool(watch.quiet_mode),
        "destination_id": dest_id,
        "destination_name": destination,
        "entries": [{"epoch_ns": str(epoch), "text": f"{_elapsed_label(epoch, watch.started_ns)} · {note}"}
                    for epoch, note in watch.entries],
        "lines": lines,
        "next_step": next_step,
        "meal_pending": pending,
        "can_serve_meal": pending and stocked,
        "decision": watch.decision,
        "destination_advice": dest_advice,
        "bookings": [dict(b) for b in watch.bookings],
        "coast_updates": coast_updates,
        "optional_work": optional_work,
        "grouped_notices": grouped_notices,
        "return_brief": return_brief,
    }


def _fulfill_booked_service(director, sid: str, node: Any, watch: PassengerWatch, booking: dict[str, Any], principal_id: str, now_ns: int) -> tuple[str | None, dict[str, Any]]:
    """Execute a captain-confirmed booking through the exact authoritative trade/crew_ops handlers."""
    world = director.world
    dest_id = str(booking.get("station_id", ""))
    if node.fidelity != "DOCKED" or str(node.docked_station_id or "") != dest_id:
        return "must_be_docked_at_booking_station", {}
    svc = str(booking.get("service_kind", ""))
    cmd_id = f"watch_bk:{watch.manifest_id}:{booking['booking_id']}"
    dest_name = str(booking.get("station_name") or _station_name(world, dest_id))

    if svc == "refuel_main":
        ind = world.trade.station_industry_status(dest_id)
        if str((ind.get("service_availability") or {}).get("refuel_main", {}).get("status", "")).upper() != "ONLINE":
            return "destination_service_unavailable", {}
        amt = float(booking.get("amount_kg", 150.0))
        room = max(0.0, float(node.engineering.main_fuel_cap_kg) - float(node.engineering.main_fuel_kg))
        if room < 0.5:
            return "fuel_tanks_already_full", {}
        req_amt = min(amt, room) if amt > 0 else room
        payer_wid = None
        if hasattr(world, "companies"):
            co = world.companies.company_for_ship(sid)
            if co is not None:
                payer_wid = co.wallet_id
        res = world.trade.request_service(
            ship_id=sid,
            principal_id=principal_id,
            request={"service": "refuel_main", "amount_kg": req_amt, "command_id": cmd_id},
            payer_wallet_id=payer_wid,
        )
        if not res.get("ok"):
            return str(res.get("reason", "refuel_service_failed")), {}
        settled_m = int(res.get("cost_minor", 0))
        transferred = float(res.get("transferred_kg", 0.0))
        if settled_m > 0 and payer_wid and hasattr(world, "companies"):
            world.companies.record_ship_expense(sid, "FUEL", settled_m, f"Booked refuel at {dest_id}", now_ns)
        booking["status"] = "FULFILLED"
        booking["fulfilled_ns"] = now_ns
        booking["settled_minor"] = settled_m
        booking["settled_cr"] = round(settled_m / float(CURRENCY_MINOR_PER_CR), 2)
        booking["note"] = f"Loaded {transferred:.1f} kg propellant for {settled_m / CURRENCY_MINOR_PER_CR:,.2f} Cr."
        watch.entries.append((now_ns, f"Confirmed booked refuel at {dest_name}: +{transferred:.1f} kg ({settled_m / CURRENCY_MINOR_PER_CR:,.2f} Cr)."))
        return None, res

    if svc == "resupply_provisions":
        res = world.crew_ops.handle_action(
            ship_id=sid,
            principal_id=principal_id,
            payload={"action": "resupply_provisions", "command_id": cmd_id},
        )
        if not res.get("ok"):
            return str(res.get("reason", "provisions_service_failed")), {}
        settled_m = int(res.get("cost_minor", 0))
        bought = res.get("resupplied_kg") or {}
        total_kg = sum(float(v) for v in bought.values())
        if total_kg <= 0.0:
            return "no_provisions_loaded_or_out_of_stock", {}
        booking["status"] = "FULFILLED"
        booking["fulfilled_ns"] = now_ns
        booking["settled_minor"] = settled_m
        booking["settled_cr"] = round(settled_m / float(CURRENCY_MINOR_PER_CR), 2)
        booking["note"] = f"Loaded {total_kg:.1f} kg galley provisions for {settled_m / CURRENCY_MINOR_PER_CR:,.2f} Cr."
        watch.entries.append((now_ns, f"Confirmed booked galley resupply at {dest_name}: +{total_kg:.1f} kg ({settled_m / CURRENCY_MINOR_PER_CR:,.2f} Cr)."))
        return None, res

    if svc == "dockyard_inspection":
        ind = world.trade.station_industry_status(dest_id)
        svcs = ind.get("service_availability") or {}
        yard_ok = (
            str(svcs.get("repair_hull", {}).get("status", "")).upper() == "ONLINE"
            or str(svcs.get("drydock_refit", {}).get("status", "")).upper() == "ONLINE"
        )
        if not yard_ok:
            return "destination_service_unavailable", {}
        res = world.crew_ops.handle_action(
            ship_id=sid,
            principal_id=principal_id,
            payload={"action": "inspect", "command_id": cmd_id},
        )
        if not res.get("ok"):
            return str(res.get("reason", "inspection_failed")), {}
        findings = list(res.get("findings") or ())
        summary = findings[0] if findings else "All major subsystems checked nominal."
        booking["status"] = "FULFILLED"
        booking["fulfilled_ns"] = now_ns
        booking["settled_minor"] = 0
        booking["settled_cr"] = 0.0
        booking["note"] = summary
        watch.entries.append((now_ns, f"Completed berthside engineering inspection at {dest_name}: {summary}"))
        return None, res

    return "unsupported_service_booking", {}


def watch_action(director, sid, node, watch_id, action, now_ns, *, principal_id: str = "", payload: dict[str, Any] | None = None):
    payload = payload or {}
    watch = director.watch_briefs.get(sid)
    freight = watch_id.startswith(FREIGHT_PREFIX)
    manifest = None if (freight or not watch_id) else director.manifests.get(watch_id)
    contract = freight_contract(director, watch_id) if freight else None

    if action == "watch_set_quiet_mode":
        q_val = payload.get("quiet_mode")
        if q_val is None:
            current = bool(watch.quiet_mode) if watch is not None else bool(director.ship_watch_quiet_mode.get(sid, False))
            q_bool = not current
        else:
            q_bool = bool(q_val)
        director.ship_watch_quiet_mode[sid] = q_bool
        if watch is not None and not watch.dismissed:
            if watch_id and watch.manifest_id != watch_id:
                return "watch_not_open"
            watch.quiet_mode = q_bool
        return None

    if action == "watch_open":
        if freight:
            if not _freight_eligible(contract, sid, node.docked_station_id):
                return "watch_requires_loaded_freight"
            opened = watch_id in director.opened_freight_watches
        else:
            if (manifest is None or manifest.kind != "WORKER_ROTATION" or manifest.status != "BOARDED"
                    or manifest.assigned_ship_id != sid or node.docked_station_id == manifest.dest_station_id):
                return "watch_requires_boarded_rotation"
            opened = manifest.watch_opened
        if opened or (watch and _status(watch) == "active"):
            return "watch_already_open"
        roster = director.world.crew_ops.ensure_ship_roster(sid, now_ns=now_ns)
        watch = PassengerWatch(
            manifest_id=watch_id,
            started_ns=now_ns,
            water_kg=node.engineering.water_kg,
            food_kg=node.engineering.food_kg,
            peak_fatigue=max((member.fatigue for member in roster), default=0.0),
            underway_ns=None if node.docked_station_id else now_ns,
            origin_station_id=str(node.docked_station_id or (contract.source_station_id if freight and contract else (manifest.origin_station_id if manifest else ""))),
            quiet_mode=bool(director.ship_watch_quiet_mode.get(sid, False)),
        )
        if freight:
            watch.freight_title = contract.title
            watch.freight_destination = contract.dest_station_id
            watch.entries.append((now_ns, "Brief opened with contract cargo aboard."))
            director.opened_freight_watches.add(watch_id)
        else:
            watch.entries.append((now_ns, f"Brief opened with {manifest.pax_count} passengers aboard."))
            manifest.watch_opened = True
        director.watch_briefs[sid] = watch
        return None

    if watch is None or watch.dismissed or watch.manifest_id != watch_id:
        return "watch_not_open"

    if action == "watch_dismiss":
        watch.dismissed = True
        if not watch.decision:
            watch.decision = "dismissed"
        return None

    if action == "watch_book_service":
        if _status(watch) != "active":
            return "watch_closed"
        svc_kind = str(payload.get("service_kind") or payload.get("service") or "").strip().lower()
        if svc_kind not in ("refuel_main", "resupply_provisions", "dockyard_inspection"):
            return "unsupported_service_booking"
        dest_id, _, _, _, _ = _resolve_dest_and_origin(director, watch)
        advice = _quote_destination_services(director, sid, node, dest_id, now_ns)
        offer = next((o for o in advice["service_offers"] if o["service_kind"] == svc_kind), None)
        if offer is None or not offer["available"]:
            return "destination_service_unavailable"
        if any(b.get("service_kind") == svc_kind and b.get("status") in ("BOOKED", "READY_AT_BERTH") for b in watch.bookings):
            return "service_already_booked"
        req_amount = offer["amount_kg"]
        if payload.get("amount_kg") is not None and svc_kind == "refuel_main":
            try:
                cand_amt = float(payload["amount_kg"])
            except (TypeError, ValueError):
                return "invalid_booking_amount"
            if not math.isfinite(cand_amt) or cand_amt < 1.0:
                return "invalid_booking_amount"
            req_amount = round(min(cand_amt, float(node.engineering.main_fuel_cap_kg), float(offer["station_available_kg"])), 1)
        watch.booking_seq += 1
        bk_id = f"bk_{watch.booking_seq:03d}_{svc_kind}"
        dock_here = node.fidelity == "DOCKED" and str(node.docked_station_id or "") == dest_id
        est_cost_m = int(offer["estimated_cost_minor"])
        if svc_kind == "refuel_main" and req_amount != offer["amount_kg"]:
            p_m = director.world.trade.unit_price_minor(dest_id, "main_fuel_kg", now_ns=now_ns)
            est_cost_m = (int(round(req_amount * MINOR_PER_UNIT)) * p_m) // MINOR_PER_UNIT
        dest_name = advice["station_name"]
        booking = {
            "booking_id": bk_id,
            "service_kind": svc_kind,
            "label": offer["label"],
            "station_id": dest_id,
            "station_name": dest_name,
            "status": "READY_AT_BERTH" if dock_here else "BOOKED",
            "amount_kg": req_amount,
            "estimated_cost_minor": est_cost_m,
            "estimated_cost_cr": round(est_cost_m / float(CURRENCY_MINOR_PER_CR), 2),
            "estimated_duration_s": int(offer["estimated_duration_s"]),
            "timing_label": offer["timing_label"],
            "booked_ns": now_ns,
            "fulfilled_ns": None,
            "settled_minor": 0,
            "settled_cr": 0.0,
            "note": "Queued for captain confirmation at berth; no offline charge.",
        }
        watch.bookings.append(booking)
        watch.entries.append((
            now_ns,
            f"Booked {offer['label'].lower()} at {dest_name} (~{booking['estimated_cost_cr']:,.2f} Cr; billed only on captain confirmation at berth).",
        ))
        return None

    if action == "watch_cancel_booking":
        bk_id = str(payload.get("booking_id", "")).strip()
        bk = next((b for b in watch.bookings if b.get("booking_id") == bk_id), None)
        if bk is None:
            return "unknown_service_booking"
        if bk.get("status") not in ("BOOKED", "READY_AT_BERTH"):
            return "booking_not_cancellable"
        bk["status"] = "CANCELLED"
        bk["note"] = "Cancelled by captain before berth authorization."
        watch.entries.append((now_ns, f"Cancelled prepared {bk['label'].lower()} at {bk['station_name']}."))
        return None

    if action == "watch_fulfill_booking":
        bk_id = str(payload.get("booking_id", "")).strip()
        bk = next((b for b in watch.bookings if b.get("booking_id") == bk_id), None)
        if bk is None:
            return "unknown_service_booking"
        if bk.get("status") not in ("BOOKED", "READY_AT_BERTH"):
            return "booking_already_closed"
        err, _ = _fulfill_booked_service(director, sid, node, watch, bk, principal_id or "acc_captain", now_ns)
        return err

    if action == "watch_set_practice":
        if _status(watch) != "active":
            return "watch_closed"
        practice = str(payload.get("practice", "CONSERVATIVE")).strip().upper()
        res = director.world.crew_ops.handle_action(
            ship_id=sid,
            principal_id=principal_id or "acc_captain",
            payload={"action": "set_practice", "practice": practice},
        )
        if not res.get("ok"):
            return str(res.get("reason", "practice_update_failed"))
        watch.entries.append((now_ns, f"Captain set engineering practice to {practice.title()} for this leg."))
        return None

    if action == "watch_rest_crew":
        if _status(watch) != "active":
            return "watch_closed"
        crew_id = str(payload.get("crew_id", "")).strip()
        roster = director.world.crew_ops.rosters.get(sid, ())
        if not crew_id:
            candidates = [m for m in roster if m.status == "ON_WATCH" and float(m.fatigue) >= 0.25]
            if not candidates:
                return "no_fatigued_on_watch_crew"
            crew_id = max(candidates, key=lambda m: float(m.fatigue)).crew_id
        res = director.world.crew_ops.handle_action(
            ship_id=sid,
            principal_id=principal_id or "acc_captain",
            payload={"action": "set_watch", "crew_id": crew_id, "watch_slot": "REST"},
        )
        if not res.get("ok"):
            return str(res.get("reason", "crew_rest_failed"))
        cm = res.get("crew_member") or {}
        watch.entries.append((now_ns, f"Rotated {cm.get('name', crew_id)} onto off-watch rest."))
        return None

    if not _pending(watch, node) or (freight and not _loaded_contract(contract, sid)):
        return "meal_request_closed"
    if action == "watch_keep_stores":
        watch.decision = "kept_stores"
        watch.entries.append((now_ns, "Captain kept the water and rations in reserve."))
        return None
    crew, water, food, stocked = _meal(director, sid, 0 if freight else manifest.pax_count)
    if freight and not crew:
        return "no_fatigued_off_watch_crew"
    if not stocked:
        return "provisions_reserve_required"
    eng = node.engineering
    eng.water_kg = round(eng.water_kg - water, 4)
    eng.food_kg = round(eng.food_kg - food, 4)
    for member in crew:
        member.fatigue = max(0.0, member.fatigue - MEAL_FATIGUE_RELIEF)
    watch.decision = "served"
    crew_note = f" Off-watch crew who took a break: {', '.join(member.name for member in crew)}." if crew else ""
    diners = "the off-watch crew" if freight else "the rotation"
    watch.entries.append((now_ns, f"Served {diners} a meal ({water:g} kg water and {food:g} kg rations)."
                          + crew_note))
    return None


def note_port(director, sid, station_id, epoch_ns, *, departed):
    watch = director.watch_briefs.get(sid)
    if not watch or _status(watch) != "active":
        return False
    if watch.freight_destination:
        if not _loaded_contract(freight_contract(director, watch.manifest_id), sid):
            return False
        dest_id = watch.freight_destination
    else:
        manifest = director.manifests[watch.manifest_id]
        if manifest.status != "BOARDED" or manifest.assigned_ship_id != sid:
            return False
        dest_id = manifest.dest_station_id
    station = director.world.catalogue.stations[station_id].name
    if watch.arrived_ns is not None:
        return False
    if departed:
        if not watch.origin_station_id:
            watch.origin_station_id = str(station_id)
        watch.underway_ns = epoch_ns
        watch.entries.append((epoch_ns, f"Cast off from {station}."))
        return True
    _offer_meal(watch, epoch_ns)
    watch.underway_ns = None
    if station_id == dest_id:
        watch.arrived_ns = epoch_ns
        # Mark destination bookings ready for explicit captain confirmation (ZERO offline auto-spending).
        for bk in watch.bookings:
            if bk.get("station_id") == dest_id and bk.get("status") == "BOOKED":
                bk["status"] = "READY_AT_BERTH"
                bk["note"] = f"Ready at {station} berth for captain confirmation."
        note = " The meal request is closed." if watch.offered_ns is not None and not watch.decision else ""
        watch.entries.append((epoch_ns, f"Hard latch at {station}." + note))
    else:
        watch.entries.append((epoch_ns, f"Stopped at {station}."))
    return True


def _offer_meal(watch, epoch_ns):
    if (watch.dismissed or watch.closed or watch.arrived_ns is not None
            or watch.offered_ns is not None or watch.underway_ns is None
            or epoch_ns < watch.underway_ns + WATCH_DELAY_NS):
        return False
    watch.offered_ns = watch.underway_ns + WATCH_DELAY_NS
    note = ("The watch officer proposed a meal break for fatigued off-watch crew."
            if watch.freight_destination else "The rotation asked to share a meal with the crew.")
    watch.entries.append((watch.offered_ns, note))
    return True


def _expire_open_bookings(watch: PassengerWatch) -> None:
    for bk in watch.bookings:
        if bk.get("status") in ("BOOKED", "READY_AT_BERTH"):
            bk["status"] = "EXPIRED"
            bk["note"] = "Closed unused when voyage settled."


def offer_meals(director, epoch_ns):
    changed = False
    for sid, watch in director.watch_briefs.items():
        if watch.freight_destination and _status(watch) == "active":
            contract = freight_contract(director, watch.manifest_id)
            if not _loaded_contract(contract, sid):
                status = contract.status.lower() if contract else "unavailable"
                watch.closed = True
                _expire_open_bookings(watch)
                watch.entries.append((epoch_ns, f"Freight service ended ({status})."))
                changed = True
                continue
        node = director.world.scheduler.nodes.get(sid)
        if node is not None and not node.docked_station_id and node.fidelity != "DESTROYED":
            changed = _offer_meal(watch, epoch_ns) or changed
    return changed


def close_watch(director, sid, manifest, epoch_ns):
    watch = director.watch_briefs.get(sid)
    if watch is None or watch.manifest_id != manifest.manifest_id or watch.closed:
        return
    watch.closed = True
    _expire_open_bookings(watch)
    if manifest.status == "COMPLETED":
        note = f"{manifest.pax_count} passengers disembarked. Settled {manifest.settled_minor / 100:,.2f} Cr."
    else:
        note = f"Passenger service ended on this ship ({manifest.status.lower()})."
    watch.entries.append((epoch_ns, note))


def note_freight_paid(director, sid, contract_id, paid_minor, epoch_ns):
    watch = director.watch_briefs.get(sid)
    if watch and watch.manifest_id == FREIGHT_PREFIX + contract_id and not watch.closed:
        watch.closed = True
        _expire_open_bookings(watch)
        watch.entries.append((epoch_ns, f"Freight delivery settled {paid_minor / 100:,.2f} Cr."))


def restore_briefs(saved, manifests):
    out: dict[str, PassengerWatch] = {}
    for sid, row in (saved or {}).items():
        if not isinstance(row, dict):
            continue
        if row.get("manifest_id") in manifests or row.get("freight_destination"):
            clean = dict(row)
            clean["entries"] = [(int(ep), str(txt)) for ep, txt in clean.get("entries", ())]
            clean.setdefault("origin_station_id", "")
            clean.setdefault("quiet_mode", False)
            clean.setdefault("booking_seq", 0)
            clean["bookings"] = [dict(b) for b in clean.get("bookings", ()) if isinstance(b, dict)]
            out[str(sid)] = PassengerWatch(**clean)
    return out


def export_briefs(briefs):
    return {sid: asdict(brief) for sid, brief in briefs.items()}
