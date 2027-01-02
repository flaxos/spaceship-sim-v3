"""Bind The Quiet Lantern's journal to public salvage, science and Tycho yard work."""
from __future__ import annotations

from .crises import AuthoredRecovery
from .fleet_ops_phase_b import ScienceSurveyContract

ARC_ID = "belt_quiet_lantern"
LOW = "ceres_low_depot"
TYCHO = "hygiea_shipyard"
PARTS_PROJECT = "tycho_lantern_cradle"
SURVEY_PROJECT = "tycho_lantern_calibration"
RECOVERY = AuthoredRecovery(
    "wreck_quiet_lantern", "Quiet Lantern", "Quiet Lantern · Abandoned Beacon Tender",
    "Abandoned beacon tender",
    "Low Depot has a fix on an evacuated tender with a recorder still aboard.",
)
BOX_ID = f"bbox_{RECOVERY.wreck_id}"
RESUME_S = 60 * 86_400


def survey_for(world, record):
    return world.phase_b.surveys.get(f"sv_{record.instance_id}_lantern")


def parts_state(world):
    return world.trade.station_project_states.get(PARTS_PROJECT, {})


def evidence(world, kind, record, account):
    if kind == "journey_dispatch":
        return world.runtime.registry.get(record.evidence_id) is not None
    if kind == "journey_recorder":
        box = world.comms.black_boxes.get(BOX_ID)
        return bool(box and box.decoded)
    if kind == "journey_survey":
        survey = survey_for(world, record)
        return bool(survey and survey.is_visible_to(record.ship_id, account)
                    and survey.status in ("COMPLETED", "TRANSMITTED"))
    if kind == "journey_parts":
        return parts_state(world).get("status") in (
            "AWAITING_RELEASE", "COMMISSIONING", "DEFERRED_COMMISSIONING", "COMMISSIONED",
        )
    return kind == "journey_revisit" and bool(record.revisited_ns)


def project_for(beat_id):
    return SURVEY_PROJECT if beat_id == "survey_return" else PARTS_PROJECT


def on_docked(world, record, now_ns):
    if record.beat in ("survey_return", "parts_return") and not record.revisited_ns:
        commissioned = world.trade.commissioned_station_projects.get(project_for(record.beat))
        if commissioned is not None and now_ns > max(commissioned, record.first_yard_latch_ns):
            record.revisited_ns = now_ns


def apply_action(world, record, account, action, now_ns):
    """Return a partial outcome when the agreed work cannot be released."""
    if action == "open_survey":
        fitted = world.phase_b._ship_fitted_hull(record.ship_id)
        if int(fitted.get("science_lab_tier", 0)) < 1:
            return "This hull needs a tier-1 lab. Resume at Low Depot to choose freight or fit a science hull before taking the survey."
        survey_id = f"sv_{record.instance_id}_lantern"
        if survey_id not in world.phase_b.surveys:
            world.phase_b.surveys[survey_id] = ScienceSurveyContract(
                survey_id=survey_id, code="lantern_beacon_echo", title="Lantern Beacon Echo",
                target_body_id="hygiea", target_deposit_id=None, sponsor_station_id=TYCHO,
                required_lab_tier=1, survey_range_m=4_000, bounty_minor=285_000,
                private_offer=True, assigned_ship_id=record.ship_id, assigned_account_id=account,
                created_ns=now_ns, updated_ns=now_ns,
            )
    elif action == "open_parts":
        world.trade.request_station_project(PARTS_PROJECT, BOX_ID, now_ns)
    elif action in ("release_survey", "release_parts"):
        survey_branch = action == "release_survey"
        project = SURVEY_PROJECT if survey_branch else PARTS_PROJECT
        source_ref = survey_for(world, record).survey_id if survey_branch else parts_state(world)["delivery_receipt_id"]
        if not world.trade.release_dispatch_project(project, source_ref, now_ns):
            return "Wick Yard is short of unreserved machine parts. The survey settlement stands. Resume the negotiation when the yard has 60 kg available."
        record.first_yard_latch_ns = now_ns
    return ""


def journal_task(world, record, beat, account):
    if beat.evidence == "journey_recorder":
        box = world.comms.black_boxes.get(BOX_ID)
        if box and box.decoded:
            return "Hard latch at Low Depot for Sera’s offer. Choose science work or replacement-parts freight.", "comms"
        if box and box.recovered_by_account_id == account:
            return "The recorder is aboard. Dock and decode it in Comms, then meet Sera at Low Depot.", "comms"
        case = next((case for case in world.crises.active_crises.values()
                     if case.target_entity_id == record.evidence_id and case.status == "ACTIVE"), None)
        if case:
            return beat.task, "rescue"
        return "The grant window closed. Use Salvage to fly to the Quiet Lantern wreck and recover its recorder.", "salvage"
    if beat.evidence == "journey_survey":
        survey = survey_for(world, record)
        if survey.status == "OFFERED":
            return "Accept Lantern Beacon Echo in Science. Calculate a long-haul flight plan to Wick-Hygiea.", "science"
        if survey.status == "ACTIVE":
            return "At Hygiea, use Fly to Site and Collect Sample in Science.", "science"
        if survey.status == "SAMPLED":
            return "Dock at Wick-Hygiea for full sample delivery, or transmit telemetry for 65% of the bounty. Then answer at the berth.", "science"
        return "The survey receipt is on file. Hard latch at Wick-Hygiea for the Union’s terms.", ""
    if beat.evidence == "journey_parts":
        if evidence(world, beat.evidence, record, account):
            return "Wick Yard has taken the cradle into custody. Hard latch at the shipyard for the Union’s terms.", ""
        contract = world.trade.contracts.get(parts_state(world).get("contract_id"))
        if contract and contract.status in ("ACCEPTED", "IN_PROGRESS") and contract.assigned_ship_id == record.ship_id:
            return "Finish loading the cradle at Low Depot, then deliver the full kit at Wick-Hygiea.", "freight"
        return beat.task, "freight"
    if beat.evidence == "journey_revisit":
        project = project_for(record.beat)
        if project not in world.trade.commissioned_station_projects:
            return "Let the shipyard finish its 30-minute service test. Check Station Services before casting off.", ""
        return "The service is online. Cast off and hard latch again at Wick-Hygiea for the final readback.", ""
    return beat.task, ""
