"""Bridge The Last Shift's dialogue evidence to the public crisis and yard ledgers."""
from __future__ import annotations

from .clock import NS_PER_SECOND

ARC_ID = "ceres_last_shift"
PROJECT_ID = "ceres_high_drive_bank"
WRECK_ID = "wreck_ceres_finch"
LOW = "ceres_low_depot"
HIGH = "ceres_high_depot"


def case_for(world):
    wreck = world.runtime.registry.get(WRECK_ID)
    return world.crises.active_crises.get(wreck.manifest.get("crisis_id")) if wreck else None


def recorder_decoded(world, box_id: str, now_ns: int) -> None:
    if box_id == f"bbox_{WRECK_ID}":
        world.trade.request_station_project(PROJECT_ID, box_id, now_ns)


def relay(world, now_ns: int) -> str:
    case = case_for(world)
    if not case or now_ns >= case.deadline_ns:
        return "The grant window has closed. Use the salvage display to check the Finch site."
    if case.metadata.get("relay_ship_id"):
        return "Finch is already on a civilian watch. Follow the public distress board or stand by to assist."
    available = sorted(
        ship.ship_id for ship in world.logistics.npc_ships.values()
        if ship.current_station_id == LOW and ship.status == "IDLE" and not ship.assigned_contract_id
        and ship.ship_id in world.scheduler.nodes
        and not world.scheduler.nodes[ship.ship_id].engineering.destroyed
    )
    if not available:
        return "No civilian watch is free. Rescue Dispatch still has the call. Fly to the site if you can, or keep your freight booking."
    ship_id = available[0]
    case.metadata["relay_ship_id"] = ship_id
    case.deadline_ns += 4 * 3600 * NS_PER_SECOND
    case.summary += f" Civilian watch {ship_id} is repeating the call. Dispatch extended the grant window by four hours."
    world.crises.revision += 1
    return f"Civilian watch {ship_id} took the relay. The public grant has four more hours. You can keep your freight booking."


def evidence(world, kind: str, record, account: str) -> bool:
    if kind == "journey_dispatch":
        return world.runtime.registry.get(record.evidence_id) is not None
    if kind == "journey_recorder":
        box = world.comms.black_boxes.get(f"bbox_{record.evidence_id}")
        return bool(box and box.decoded)
    if kind == "journey_commissioned":
        return PROJECT_ID in world.trade.commissioned_station_projects
    if kind == "journey_revisit":
        return bool(record.revisited_ns)
    return False
