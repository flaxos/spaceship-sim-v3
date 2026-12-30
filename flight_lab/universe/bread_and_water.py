"""Bread and Water binds the civilian journal to Saturn's public relief and refinery."""

from .clock import NS_PER_SECOND
from .trade import MINOR_PER_UNIT

ARC_ID = "saturn_bread_and_water"
SOURCE = "titan_industrial_hub"
PORT = "enceladus_plume_harvest"
COMMODITY = "filtration_spares_kg"
RECIPE = "enceladus_potable_refine"
ORDER_TITLE = "Bread and Water · Emergency Filter Shipment"
FOLLOW_UP = "Bread and Water · Potable Water Run"
GOAL_KG = 60
WINDOW_S = 14 * 86_400
START_LABEL = "Open Imani’s dispatch"


def case_for(world):
    return world.crises.active_crises.get(ARC_ID) or next(
        (case for case in world.crises.history if case.crisis_id == ARC_ID), None,
    )


def batch_count(world):
    recipe = world.logistics.recipe_states.get((PORT, RECIPE))
    return recipe.runs_completed if recipe else 0


def refinery_restarted(world, case):
    return batch_count(world) > case.metadata["refinery_batches_at_open"]


def shortage_kg(world):
    stock_kg = world.trade.available_stock_minor(PORT, COMMODITY) / MINOR_PER_UNIT
    return max(0, GOAL_KG - stock_kg)


def open_case(world, now_ns):
    case = case_for(world)
    if case is None:
        shortfall = shortage_kg(world)
        if shortfall < 1:
            return {"ok": False, "reason": "enceladus_filters_currently_in_stock", "http_status": 409}
        result = world.crises.open_authored_shortage(
            now_ns, crisis_id=ARC_ID, station_id=PORT, commodity_id=COMMODITY,
            goal_kg=shortfall, duration_s=WINDOW_S, refinery_batches=batch_count(world),
        )
        if not result["ok"]:
            return result
        case = case_for(world)
    ensure_relief_order(world, case, now_ns)
    return {"ok": True, "evidence_id": case.crisis_id}


def ensure_relief_order(world, case, now_ns):
    if case.status != "ACTIVE":
        return
    trade = world.trade
    remaining = round((case.goal_kg - case.progress_kg) * MINOR_PER_UNIT)
    order = trade.contracts.get(case.metadata.get("relief_order_id"))
    if order and order.status in ("OFFERED", "RESERVED", "ACCEPTED", "IN_PROGRESS"):
        return
    quantity = min(remaining, trade.available_stock_minor(SOURCE, COMMODITY),
                   trade.available_capacity_minor(PORT, COMMODITY))
    if quantity > 0:
        order = trade.create_dynamic_contract(
            title=ORDER_TITLE, source_station_id=SOURCE, dest_station_id=PORT,
            commodity_id=COMMODITY, quantity_minor=quantity, reward_minor=quantity * 4,
            deadline_ns=case.deadline_ns, source="RELIEF", contract_type="SHORTAGE_RUN",
            epoch_ns=now_ns, allow_partial=True,
        )

        if order:
            case.metadata["relief_order_id"] = order.contract_id


def evidence(world, kind, record, now_ns):
    case = case_for(world)
    if kind == "journey_dispatch":
        return case is not None
    if kind == "journey_refinery":
        return case is not None and (
            now_ns >= case.deadline_ns or (case.status == "RESOLVED" and refinery_restarted(world, case))
        )
    return bool(record.revisited_ns)


def on_docked(world, record, now_ns):
    if record.beat == "return" and now_ns > record.first_yard_latch_ns:
        record.revisited_ns = now_ns


def apply_action(world, record, now_ns):
    case = case_for(world)
    if refinery_restarted(world, case):
        if not case.metadata.get("water_order_id"):
            trade = world.trade
            quantity = 28 * MINOR_PER_UNIT
            if (trade.available_stock_minor(PORT, "potable_water_kg") < quantity
                    or trade.available_capacity_minor(SOURCE, "potable_water_kg") < quantity):
                return "Port Control needs 28 kg of free water stock and room at Titan. Resume after the next batch or market clearance."
            order = trade.create_dynamic_contract(
                title=FOLLOW_UP, source_station_id=PORT, dest_station_id=SOURCE,
                commodity_id="potable_water_kg", quantity_minor=quantity, reward_minor=90_000,
                deadline_ns=now_ns + WINDOW_S * NS_PER_SECOND, epoch_ns=now_ns,
            )
            if order is None:
                return "Titan cannot fund the water order yet. Resume once the station wallet can cover it."
            case.metadata["water_order_id"] = order.contract_id
    record.first_yard_latch_ns = now_ns
    return ""


def journal_task(world, record, beat):
    case = case_for(world)
    if beat.evidence != "journey_refinery":
        return beat.task, ""
    if case.status == "EXPIRED":
        return "The relief deadline passed. Read the actual refinery result in Comms at Enceladus.", ""
    if case.status == "RESOLVED":
        return "Check Production at Enceladus. Imani will call after a potable-water batch or at the deadline.", ""
    route = next((ch["choice_id"] for ch in record.history if ch.get("choice_id") in ("carry", "charter")), "")
    progress = f"Enceladus intake: {case.progress_kg:g} / {case.goal_kg:g} kg."
    if route == "charter":
        return ("Fleet Charter: assign one Spot Trade run for filtration spares from Titan Industrial Ring to "
                f"Enceladus. Set the amount to the outstanding intake and select 1 run. "
                f"Captain the crew rotation separately. {progress}", "charter")
    return f"Load the Emergency Filter Shipment at Titan and deliver to Enceladus. Other carriers can contribute. {progress}", "freight"


def dispatch_text(world):
    case = case_for(world)
    if case.status == "ACTIVE":
        return f"Port Control needs {case.goal_kg:g} kg of filter spares. The relief window is on the Sector Crises board."
    return result_text(world)


def result_text(world):
    case = case_for(world)
    outcome = (f"The relief window closed with {case.progress_kg:g} kg received."
               if case.status == "EXPIRED" else f"Port Control cleared the {case.goal_kg:g} kg intake.")
    if refinery_restarted(world, case):
        return f"{outcome} The potable line has processed new water."
    return f"{outcome} Port Control has no new potable-water batch to report."
