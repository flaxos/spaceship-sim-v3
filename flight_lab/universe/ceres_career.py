"""First-hour guidance projected from the existing Ceres work, flight and custody records."""
from __future__ import annotations

from .clock import NS_PER_SECOND
from .passengers import CABIN_CLASS_RANK
from .trade import COMMODITY_SPECS, CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT

LOW_DEPOT = "ceres_low_depot"
HIGH_DEPOT = "ceres_high_depot"
DEPOTS = {LOW_DEPOT, HIGH_DEPOT}
FREIGHT = {LOW_DEPOT: "ctr_ceres_water_01", HIGH_DEPOT: "ctr_ceres_rations_return_03"}
ROTATIONS = {LOW_DEPOT: "CERES-ROT-OUT", HIGH_DEPOT: "CERES-ROT-RET"}
ACTIVE_FREIGHT = {"RESERVED", "ACCEPTED", "IN_PROGRESS"}


def _cr(minor: int) -> float:
    return minor / CURRENCY_MINOR_PER_CR


def _replacement_quote(world, station_id: str, kg: float) -> float:
    unit_price = world.trade.unit_price_minor(station_id, "main_fuel_kg")
    return _cr(round(kg * MINOR_PER_UNIT) * unit_price // MINOR_PER_UNIT)


def _outcome(world, ship_id: str, freight: list, passengers: list) -> dict:
    freight_ids = {c.contract_id for c in freight}
    receipts = [
        (int(row["epoch_ns"]), int(row["payout_minor"]), row["dest_station_id"], "Freight landed")
        for row in world.trade.custody_receipts.values()
        if row.get("ship_id") == ship_id and row.get("contract_id") in freight_ids
    ]
    receipts.extend(
        (int(m.completed_ns), m.settled_minor, m.dest_station_id, "Passengers ashore")
        for m in passengers if m.status == "COMPLETED" and m.completed_ns is not None
    )
    if not receipts:
        return {}
    epoch, payout, dest, label = max(receipts)
    planned_legs = [
        p for p in world.autonomy.plans.values()
        if p.candidate.ship_id == ship_id and p.candidate.dest_station_id == dest
        and p.status == "COMPLETED" and p.progress.last_epoch_ns <= epoch
    ]
    leg = max(planned_legs, key=lambda p: p.progress.last_epoch_ns, default=None)
    gross = _cr(payout)
    outcome = {"paid_cr": gross, "message": f"{label} · {gross:,.2f} Cr paid."}
    if leg:
        used = leg.progress.consumed_propellant_kg
        replacement = _replacement_quote(world, dest, used)
        outcome.update(fuel_used_kg=round(used, 2), estimated_replacement_cr=replacement,
                       margin_after_fuel_cr=round(gross - replacement, 2))
        outcome["message"] += (
            f" Burned {used:.1f} kg. Replacing that fuel here is about {replacement:,.2f} Cr."
            f" Margin after fuel ≈ {gross - replacement:,.2f} Cr before crew and upkeep."
        )
    refuel_spend = _cr(sum(
        row["amount_minor"] for row in world.trade.money_ledger
        if row["reason"] == "refuel_main" and row["epoch_ns"] >= epoch
        and row["settlement_ref"].startswith(f"svc:{world.trade.universe_id}:{dest}:{ship_id}:")
    ))
    if refuel_spend:
        outcome["refuel_spend_cr"] = refuel_spend
        outcome["cash_after_refuel_cr"] = round(gross - refuel_spend, 2)
        outcome["message"] += f" Paid {refuel_spend:,.2f} Cr for fuel since settlement."
    return outcome


def build_ceres_career_guide(world, account_id: str, ship_id: str) -> dict:
    """Surface choices without reserving work or authorizing departure on read."""
    node = world.scheduler.nodes.get(ship_id)
    if (node is None or node.primary_body_id != "ceres" or node.fidelity == "DESTROYED"
            or not world.auth.can_trade_ship(account_id, ship_id)):
        return {}
    trade = world.trade
    pax = world.passengers
    dock = node.docked_station_id if node.fidelity == "DOCKED" else None
    freight = [c for c in trade.contracts.values()
               if c.assigned_ship_id == ship_id and c.contract_id in FREIGHT.values()]
    passengers = [m for m in pax.manifests.values()
                  if m.assigned_ship_id == ship_id and m.service_code in ROTATIONS.values()]
    active_freight = next((c for c in freight if c.status in ACTIVE_FREIGHT), None)
    active_pax = next((m for m in passengers if m.status in {"ACCEPTED", "BOARDED"}), None)
    active_plan = world.autonomy.active_plan_for_ship(ship_id)
    now = world.runtime.clock.sim_time_ns
    daily_wages = sum(c.daily_wage_minor for c in world.crew_ops.rosters.get(ship_id, ()))

    if active_freight or active_pax:
        if active_freight:
            job = active_freight
            dest = job.dest_station_id
            gross = _cr(job.reward_minor)
            due = job.deadline_ns
            ready = job.loaded_minor >= job.quantity_minor
            label = f"Dock at {world.catalogue.stations[dest].name} to deliver your load."
        else:
            job = active_pax
            dest = job.dest_station_id
            gross = _cr(job.fare_minor)
            due = job.scheduled_arrival_ns
            ready = job.status == "BOARDED"
            label = f"Dock at {world.catalogue.stations[dest].name} to disembark your passengers."
        matching_plan = active_plan if active_plan and active_plan.candidate.dest_station_id == dest else None
        hours_left = max(0.0, (due - now) / NS_PER_SECOND / 3600)
        timing = f"Due in {hours_left:.1f} sim h." if hours_left else "The scheduled arrival window has passed."
        if not ready:
            message = "Load or board at the pickup berth before plotting your delivery." if dock else (
                "Dock at the pickup berth to take your load aboard."
            )
        elif dock == dest:
            message = "Hard latch confirmed. Settle the job to receive payment."
        else:
            proposal = max((
                p.candidate for p in world.autonomy.plans.values()
                if p.status == "PROPOSED" and p.candidate.ship_id == ship_id
                and p.candidate.dest_station_id == dest and p.candidate.profile_name == "BALANCED"
                and p.candidate.valid_until_ns > now
            ), key=lambda c: c.valid_until_ns, default=None) if matching_plan is None and dock else None
            candidate = matching_plan.candidate if matching_plan else proposal
            message = (
                "Review the route before authorizing departure. Compare ETA and reserve fuel."
                if dock else "Continue manually, or compute a route to the delivery berth."
            )
            if candidate:
                eta = max(0, candidate.arrival_epoch_ns - now) / NS_PER_SECOND / 3600
                cost = _replacement_quote(world, dest, candidate.estimated_propellant_kg)
                wage_share = _cr(daily_wages) * (candidate.arrival_epoch_ns - candidate.depart_epoch_ns) / NS_PER_SECOND / 86400
                plan_label = "Approved plan" if matching_plan else "Balanced option"
                message = (
                    f"{label} {plan_label} window {eta:.1f} sim h. Expected margin "
                    f"≈ {gross - cost - wage_share:,.0f} Cr after fuel and time-share of wages, before upkeep."
                )
                if matching_plan and matching_plan.status == "HOLDING":
                    message = "The plan is on hold. Open Voyage to review the hold and resume when ready."
                if candidate.arrival_epoch_ns > due:
                    message += f" The {plan_label.lower()} window extends past the deadline."
        return {"message": f"{message} {timing}", "en_route": bool(matching_plan and dock != dest)}

    outcome = _outcome(world, ship_id, freight, passengers)
    closed_freight = [
        (c, trade.cargo_lots[c.lot_id]) for c in freight
        if c.status in {"CANCELLED", "EXPIRED", "FAILED"} and c.lot_id in trade.cargo_lots
        and trade.cargo_lots[c.lot_id].custodian_entity_id == ship_id
        and trade.cargo_lots[c.lot_id].quantity_minor > 0
    ]
    if closed_freight:
        contract, lot = closed_freight[0]
        source = world.catalogue.stations[contract.source_station_id].name
        message = f"The freight job closed with cargo aboard. Hand it back at {source} to clear your hold."
        offers = []
        if dock == contract.source_station_id:
            if trade.available_capacity_minor(dock, lot.commodity_id) >= lot.quantity_minor:
                offers.append({"kind": "return_freight", "id": contract.contract_id, "label": "Hand back freight"})
            else:
                message += " The depot has no storage space yet."
        return {"message": message, "offers": offers, "outcome": outcome}

    if dock not in DEPOTS:
        return {"message": outcome.get("message", ""), "outcome": outcome} if outcome else {}

    # Offered freight and seats must still be available on the existing boards.
    if any(c.assigned_ship_id == ship_id and c.status in ACTIVE_FREIGHT for c in trade.contracts.values()):
        return {}
    pax_view = pax.build_ship_view(ship_id)
    if pax_view["active_manifests"]:
        return {}
    offers = []
    counterparty = HIGH_DEPOT if dock == LOW_DEPOT else LOW_DEPOT
    contract = trade.contracts.get(FREIGHT[dock])
    if contract and contract.status == "OFFERED" and contract.deadline_ns > now:
        spec = COMMODITY_SPECS[contract.commodity_id]
        kg = contract.quantity_minor * spec.kg_per_minor_unit
        if (trade.ship_free_cargo_kg(ship_id) >= kg
                and trade.available_stock_minor(dock, contract.commodity_id) >= contract.quantity_minor):
            offers.append({"kind": "freight", "id": contract.contract_id,
                           "label": f"Accept {kg:g} kg {spec.name.lower()} · {_cr(contract.reward_minor):,.0f} Cr gross"})
    for m in pax_view["available_services"]:
        if (m["service_code"] == ROTATIONS[dock] and m["pax_count"] <= pax_view["free_berths"]
                and CABIN_CLASS_RANK[m["cabin_class"]] <= CABIN_CLASS_RANK[pax_view["cabin_class"]]):
            offers.append({"kind": "passengers", "id": m["manifest_id"], "revision": m["revision"],
                           "label": f"Accept {m['pax_count']} passengers · {m['fare_cr']:,.0f} Cr fare"})
            break
    if ship_id == "meridian_02":
        offers.reverse()
    name = world.catalogue.stations[counterparty].name
    if outcome:
        message = outcome["message"]
        if dock == HIGH_DEPOT:
            message += " Check your reserves before taking a return load or rotation."
            if outcome.get("fuel_used_kg", 0) and not outcome.get("refuel_spend_cr") and not active_plan:
                used = outcome["fuel_used_kg"]
                room = max(0.0, node.engineering.main_fuel_cap_kg - node.engineering.main_fuel_kg)
                available = trade.available_stock_minor(dock, "main_fuel_kg") / MINOR_PER_UNIT
                planned_refuel = min(used, room, available)
                if planned_refuel >= 0.1:
                    cost = _replacement_quote(world, dock, planned_refuel)
                    offers.append({"kind": "refuel", "amount_kg": round(planned_refuel, 3),
                                   "label": f"Top up {planned_refuel:.1f} kg · ≈ {cost:,.2f} Cr"})
        else:
            message += " Use your earnings for a cabin refit or relief crew, or take another local job."
            offers.append({"kind": "services", "label": "Review refits and crew"})
    elif any(c.status in {"CANCELLED", "EXPIRED", "FAILED"} for c in freight) or any(
        m.status in {"REFUNDED", "DIVERTED", "LOST"} for m in passengers
    ):
        message = "The last job closed. You can take different local work or review supplies before departing."
    elif offers:
        message = (
            f"Choose work to {name} before casting off. Freight cargo is supplied by the dock. "
            "For passengers, leave plenty of time and keep thrust within their comfort limit."
        )
    else:
        return {}
    return {"message": message, "offers": offers, "outcome": outcome}
