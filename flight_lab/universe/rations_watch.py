"""The first civilian encounter on the Ceres freight circuit."""

from __future__ import annotations

from dataclasses import dataclass
from random import Random
from typing import Any

from .clock import NS_PER_SECOND

TEMPLATE_ID = "ceres_rations_watch_v1"
CONTRACT_ID = "ctr_ceres_rations_return_03"
DEPOT_ID = "ceres_low_depot"
REPORT = "RATIONS_WATCH_REPORT"
RECEIPT = "RATIONS_WATCH_RECEIPT"
SENDERS = ("Mara Venn · Low Depot Receiving", "Ivo Marek · Low Depot Receiving")
OFFER_WINDOW_S = 300
APPROACH_BUFFER_S = 120
RECEIPT_WINDOW_S = 900
REPORT_REASON = "Low Depot Receiving saw your loaded rations consignment on the approved coast."


@dataclass
class RationsWatch:
    ship_id: str
    sender: str
    reason: str = REPORT_REASON
    phase: str = "offered"
    report_id: str = ""
    receipt_id: str = ""
    follow_up_until_ns: int = 0


def report_context(world: Any, account_id: str, ship_id: str) -> tuple[str, float]:
    contract = world.trade.contracts.get(CONTRACT_ID)
    if (
        contract is None or contract.assigned_account_id != account_id
        or contract.assigned_ship_id != ship_id or contract.status != "IN_PROGRESS"
        or contract.loaded_minor <= 0
    ):
        return "Low Depot Receiving calls during the coast with a loaded Ceres rations return job.", 0
    node = world.scheduler.nodes.get(ship_id)
    plan = world.autonomy.active_plan_for_ship(ship_id)
    if (node is None or node.primary_body_id != "ceres" or node.fidelity != "COAST_ANALYTIC"
            or node.engineering.thermal_tripped or plan is None or plan.status != "EXECUTING"
            or plan.candidate.dest_station_id != DEPOT_ID):
        return "Low Depot Receiving is waiting for a quiet coast on the approved return route.", 0
    sequence = plan.progress.sequence
    if sequence >= len(plan.candidate.stages):
        return "The return flight has reached its arrival phase.", 0
    stage = plan.candidate.stages[sequence]
    seconds = stage.duration_s - plan.progress.stage_elapsed_s - APPROACH_BUFFER_S
    if stage.kind != "COAST" or seconds < 15:
        return "The approach takes priority over optional radio traffic.", 0
    return "", min(OFFER_WINDOW_S, seconds)


def receipt_context(world: Any, account_id: str, ship_id: str) -> bool:
    contract = world.trade.contracts.get(CONTRACT_ID)
    node = world.scheduler.nodes.get(ship_id)
    return bool(
        node is not None and node.fidelity == "DOCKED" and node.docked_station_id == DEPOT_ID
        and contract is not None and contract.status == "COMPLETED"
        and contract.assigned_account_id == account_id and contract.assigned_ship_id == ship_id
        and contract.delivered_minor >= contract.quantity_minor
    )


def queue_beat(
    world: Any, account_id: str, watch: RationsWatch, kind: str, now_ns: int, timeout_s: float,
) -> str:
    if kind == REPORT:
        text = ("Receiving here. Your rations consignment is on our board and you're on a steady coast. "
                "Can you confirm it is on its way? Keep your current course and unload as usual.")
        choices = [
            {"id": "confirm", "label": "Confirm rations inbound",
             "outcome_text": "Low Depot logged your report. Unload the rations to hear back from Receiving."},
            {"id": "decline", "label": "Leave it to the regular manifest",
             "outcome_text": "Receiving will use the regular manifest. Your freight job continues as booked."},
        ]
    else:
        text = ("The full consignment is checked into Low Depot. Thanks for the heads-up. "
                "Sign our receiving log and I'll record your help with the Combine.")
        choices = [
            {"id": "sign", "label": "Sign the receiving log", "standing_delta": 2,
             "outcome_text": "Receiving log signed. Low Depot recorded your help (+2 Ceres Combine standing)."},
            {"id": "decline", "label": "Close the channel",
             "outcome_text": "Receiving closed the channel. The depot has the rations and your freight is settled."},
        ]
    result = world.comms.queue_interactive_hail(
        ship_id=watch.ship_id, sender=watch.sender, text=text, choices=choices, now_ns=now_ns,
        encounter_kind=kind, timeout_s=timeout_s, principal_id=account_id,
        respect_light_delay=True, light_source_id=DEPOT_ID,
        metadata={"opportunity_template": TEMPLATE_ID, "private_offer": True,
                  "expiry_note": "Receiving returned to the regular manifest. No additional action was taken."},
        notify=False,
    )
    return (result.get("hail") or {}).get("id", "")


def new_watch(seed: int, account_id: str, ship_id: str) -> RationsWatch:
    rng = Random(f"{seed}:{TEMPLATE_ID}:{account_id}")
    return RationsWatch(ship_id=ship_id, sender=rng.choice(SENDERS))


def follow_up_deadline(resolved_ns: int) -> int:
    return resolved_ns + 86_400 * NS_PER_SECOND
