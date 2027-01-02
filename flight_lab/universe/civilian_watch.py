"""Personal opportunity lifecycle, driven by the existing AmbientEventDirector."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
import heapq
from time import monotonic
from typing import Any

from .civilian_encounters import (
    RATIONS_CONTRACT, RATIONS_ID, Template, arrival_window, current_templates, dispatch_voice,
    live_evidence, select_template, stable_number, stock_catalogue,
)
from .clock import NS_PER_SECOND
from . import bread_and_water, last_shift, quiet_lantern

CHECK_NS = 60 * NS_PER_SECOND
PRESENCE_NS = 600 * NS_PER_SECOND
PRESENCE_WALL_S = 30
QUIET_NS = 1800 * NS_PER_SECOND
CONTACT_NS = 48 * 3600 * NS_PER_SECOND
DESK_REPLIES = {
    ("rotation_roll_call", 2, "keep"): "passengers",
    ("yard_release_note", 2, "readback"): "yard",
    ("survey_archive_copy", 2, "archive"): "survey",
    ("recorder_case_note", 2, "note"): "recorder",
    ("relief_board_readback", 2, "read"): "relief",
}
CRISIS_DISPATCHES = {"rescue_desk_dispatch", "archive_rush_dispatch"}
PLAYABLE_JOURNEYS = (last_shift.ARC_ID, quiet_lantern.ARC_ID, bread_and_water.ARC_ID)


@dataclass
class Opportunity:
    instance_id: str
    ordinal: int
    template_id: str
    version: int
    ship_id: str
    station_id: str
    evidence_id: str
    sender: str
    beat: str
    created_ns: int
    phase: str = "offered"
    hail_id: str = ""
    deadline_ns: int = 0
    closed_ns: int = 0
    note: str = ""
    history: list[dict] = field(default_factory=list)
    first_yard_latch_ns: int = 0
    revisited_ns: int = 0

    @property
    def key(self) -> tuple[str, int]:
        return self.template_id, self.version



class CivilianWatch:
    def __init__(self, director: Any) -> None:
        self.director = director
        self.catalogue = stock_catalogue()
        self.templates = current_templates(self.catalogue)
        self.journal: dict[str, dict[str, Opportunity]] = defaultdict(dict)
        self.active: dict[str, Opportunity] = {}
        self.presence: dict[str, tuple[str, int, float]] = {}
        self.reasons: dict[str, tuple[str, str]] = {}
        self.deadlines: list[tuple[int, str, str]] = []
        self.next_check_ns = 0

    @property
    def world(self) -> Any:
        return self.director.world

    def _owns(self, account: str, ship: str) -> bool:
        rec = self.world.runtime.registry.get(ship)
        return rec is not None and rec.owner_account_id == account

    def start_journey(self, template_id: str, account: str, ship: str, now_ns: int) -> dict:
        template = next((row for row in self.templates if row.id == template_id and row.manual_start), None)
        if template is None or template.id not in PLAYABLE_JOURNEYS:
            return {"ok": False, "reason": "unknown_arc", "http_status": 404}
        if not self._owns(account, ship):
            return {"ok": False, "reason": "journey_requires_ship_owner", "http_status": 403}
        if not self.director.enabled:
            return {"ok": False, "reason": "civilian_dispatches_paused", "http_status": 409}
        lantern = template.id == quiet_lantern.ARC_ID
        bread_journey = template.id == bread_and_water.ARC_ID
        if bread_journey and bread_and_water.PORT not in self.world.catalogue.stations:
            return {"ok": False, "reason": "requires_full_sol", "http_status": 409}
        if lantern and quiet_lantern.TYCHO not in self.world.catalogue.stations:
            return {"ok": False, "reason": "requires_full_sol", "http_status": 409}
        existing = self.journal.get(account, {}).get(template_id)
        if existing:
            if existing.ship_id != ship:
                return {"ok": False, "reason": "journey_is_logged_on_another_ship", "http_status": 409}
            if existing.phase in ("declined", "expired", "partial"):
                saved_template = self.catalogue[existing.key]
                if existing.beat == saved_template.entry and not bread_journey:
                    existing.beat = next(ch.next for ch in saved_template.beats[existing.beat].choices if ch.next)
                beat = saved_template.beats[existing.beat]
                existing.station_id = beat.station
                existing.phase = "awaiting_follow_up"
                existing.hail_id = ""
                existing.closed_ns = 0
                resume_s = 60 * 86_400 if bread_journey else quiet_lantern.RESUME_S if lantern else 604800
                existing.deadline_ns = now_ns + resume_s * NS_PER_SECOND
                existing.note = beat.reason
                heapq.heappush(self.deadlines, (existing.deadline_ns, account, existing.instance_id))
                self.note_presence(account, ship)
                self.world._on_comms_mutated(ship)
                return {"ok": True, "resumed_arc_id": template_id}
            return {"ok": True, "already_started": True}
        beat = template.beats[template.entry]
        mode, port, seconds = arrival_window(self.world, ship)
        if mode != beat.mode or port != beat.station:
            reason = "dock_at_titan_industrial_ring_first" if bread_journey else "dock_at_ceres_low_depot_first"
            return {"ok": False, "reason": reason, "http_status": 409}
        if self.active.get(account) or any(h.ship_id == ship and h.status in ("ACTIVE", "QUEUED_IN_TRANSIT")
                                           for h in self.world.comms.hails):
            return {"ok": False, "reason": "civilian_radio_busy", "http_status": 409}
        if bread_journey:
            case = bread_and_water.open_case(self.world, now_ns)
        elif lantern:
            case = self.world.crises.open_authored_recovery(now_ns, quiet_lantern.RECOVERY)
        else:
            case = self.world.crises.open_ceres_tender_call(now_ns)
        if not case["ok"]:
            return case
        seed = self.world.runtime.seed
        ordinal = max((row.ordinal for row in self.journal[account].values()), default=0) + 1
        instance = f"civ_{stable_number(seed, account, ordinal, template.key, 'instance'):016x}"
        record = Opportunity(instance, ordinal, template.id, template.version, ship, port,
                             case.get("evidence_id") or case["wreck_id"], dispatch_voice(template, seed, account, ordinal),
                             template.entry, now_ns)
        if not self._queue(account, record, seconds, now_ns):
            return {"ok": False, "reason": "civilian_radio_busy", "http_status": 409}
        self.world._on_comms_mutated(ship)
        return {"ok": True, "started_arc_id": template_id}

    def journey_cards(self, account: str, ship: str, now_ns: int) -> list[dict]:
        return [card for template_id in PLAYABLE_JOURNEYS
                if (card := self.journey_card(account, ship, now_ns, template_id)) is not None]

    def journey_card(self, account: str, ship: str, now_ns: int, template_id: str) -> dict | None:
        if not self._owns(account, ship):
            return None
        lantern = template_id == quiet_lantern.ARC_ID
        bread_journey = template_id == bread_and_water.ARC_ID
        if bread_journey and bread_and_water.PORT not in self.world.catalogue.stations:
            return None
        if lantern and quiet_lantern.TYCHO not in self.world.catalogue.stations:
            return None
        node = self.world.scheduler.nodes.get(ship)
        record = self.journal.get(account, {}).get(template_id)
        start_label = (bread_and_water.START_LABEL if bread_journey else
                       "Open Sera’s dispatch" if lantern else "Open Mara’s dispatch")
        if record is None and bread_journey:
            if node is None or node.primary_body_id != "titan":
                return None
            case = bread_and_water.case_for(self.world)
            if case is None and bread_and_water.shortage_kg(self.world) < 1:
                return None
            return {"arc_id": template_id, "title": "Bread and Water", "status": "available",
                    "task": "Meet Imani at Titan Industrial Ring. Enceladus needs filter spares for its potable-water line."
                            if case is None or case.status == "ACTIVE" else
                            "Meet Imani at Titan Industrial Ring for the Enceladus relief readback.",
                    "start_label": start_label,
                    "can_start": node.fidelity == "DOCKED" and node.docked_station_id == bread_and_water.SOURCE}
        if record is None:
            if node is None or node.primary_body_id != "ceres":
                return None
            template = next(row for row in self.templates if row.id == template_id)
            task = ("Sera Nwosu has a recorder recovery at Low Depot. Bring a long-haul ship for the Wick Yard leg, with a tier-1 lab for the survey or 180 kg of cargo space for freight."
                    if lantern else "At Low Depot, book the High Depot ice run in Freight or stand by as a rescue operator. Open Mara Dain's dispatch before casting off.")
            return {"arc_id": template_id, "title": template.title, "status": "available", "task": task,
                    "start_label": start_label, "can_start": node.fidelity == "DOCKED" and node.docked_station_id == last_shift.LOW}
        if record.ship_id != ship:
            return None
        template = self.catalogue[record.key]
        beat = template.beats[record.beat]
        hail = next((h for h in reversed(self.world.comms.hails) if h.hail_id == record.hail_id), None) if record.hail_id else None
        deadline = hail.expires_epoch_ns if hail else record.deadline_ns
        case = None if lantern or bread_journey else last_shift.case_for(self.world)
        project = (quiet_lantern.parts_state(self.world) if lantern else
                   self.world.trade.station_project_states.get(last_shift.PROJECT_ID, {}))
        contract = self.world.trade.contracts.get(project.get("contract_id"))
        task, action = "", ""
        if record.phase == "offered":
            task, action = "Answer in Comms.", "comms"
        elif record.phase == "awaiting_follow_up" and bread_journey:
            task, action = bread_and_water.journal_task(self.world, record, beat)
        elif record.phase == "awaiting_follow_up" and lantern:
            task, action = quiet_lantern.journal_task(self.world, record, beat, account)
        elif record.phase == "awaiting_follow_up":
            task = beat.task
            if beat.evidence == "journey_recorder":
                box = self.world.comms.black_boxes.get(f"bbox_{record.evidence_id}")
                if box and box.decoded:
                    task = "Meet Mara on the radio at Low Depot. The decoded recorder has released public yard work."
                elif box and box.recovered_by_account_id == account and box.recovered_by_ship_id == ship:
                    task = "Finch’s recorder is aboard. Hard latch at Low Depot and decode it in Comms."
                    action = "comms"
                elif case:
                    action = "rescue"
                else:
                    task = "The grant window closed. Check Finch in the salvage display, recover its recorder and decode it at Low Depot."
                    action = "salvage"
            elif beat.evidence == "journey_commissioned":
                if project.get("status") in ("COMMISSIONING", "DEFERRED_COMMISSIONING"):
                    task = "The yard has the kit. Check the High Depot station project for the load test and service release."
                elif project.get("status") == "COMMISSIONED":
                    task = "The handling line is online. At High Depot, wait for Mara’s release call."
                else:
                    action = "freight"
                    task = ("Accept and load the drive-bank kit at Low Depot, then deliver it at High."
                            if contract and contract.status == "OFFERED"
                            else "Check Freight for the drive-bank order. Load it at Low Depot and settle it at High.")
        return {"arc_id": template.id, "title": template.title, "status": record.phase, "beat": record.beat,
                "task": task, "action": action, "note": record.note, "start_label": start_label, "can_start": False,
                "can_resume": record.phase in ("declined", "expired", "partial"),
                "remaining_s": max(0, (deadline - now_ns) // NS_PER_SECOND) if deadline else None,
                "rescue_remaining_s": max(0, (case.deadline_ns - now_ns) // NS_PER_SECOND) if case and record.phase in (
                    "offered", "awaiting_follow_up") and beat.evidence in ("journey_dispatch", "journey_recorder") else None,
                "freight_status": contract.status if contract and beat.evidence in ("journey_commissioned", "journey_parts") else None,
                "choices": [{"id": entry.get("choice_id"), "label": entry["choice"]}
                            for entry in record.history if entry.get("choice")],
                "yard_status": project.get("status"),
                "revisit_recognized": bool(record.revisited_ns),
                }

    def on_ship_docked(self, ship: str, port: str, now_ns: int) -> None:
        entity = self.world.runtime.registry.get(ship)
        account = entity.owner_account_id if entity else None
        rows = self.journal.get(account, {})
        if port == bread_and_water.PORT:
            record = rows.get(bread_and_water.ARC_ID)
            if record and record.ship_id == ship:
                bread_and_water.on_docked(self.world, record, now_ns)
            return
        if port == quiet_lantern.TYCHO:
            record = rows.get(quiet_lantern.ARC_ID)
            if record and record.ship_id == ship:
                quiet_lantern.on_docked(self.world, record, now_ns)
            return
        if port != last_shift.HIGH:
            return
        commissioned = self.world.trade.commissioned_station_projects.get(last_shift.PROJECT_ID)
        record = rows.get(last_shift.ARC_ID)
        if not record or record.ship_id != ship:
            return
        if not record.first_yard_latch_ns:
            record.first_yard_latch_ns = now_ns
        elif not record.revisited_ns and commissioned is not None and now_ns > commissioned:
            record.revisited_ns = now_ns

    def _has_evidence(self, beat, record: Opportunity, account: str, port: str, now_ns: int) -> bool:
        if record.template_id == bread_and_water.ARC_ID:
            return bread_and_water.evidence(self.world, beat.evidence, record, now_ns)
        if record.template_id == quiet_lantern.ARC_ID:
            return quiet_lantern.evidence(self.world, beat.evidence, record, account)
        if record.template_id == last_shift.ARC_ID:
            return last_shift.evidence(self.world, beat.evidence, record, account)
        return live_evidence(self.world, beat, account, record.ship_id, port, now_ns,
                             source_id=record.evidence_id) == record.evidence_id

    def note_presence(self, account: str, ship: str) -> None:
        if self._owns(account, ship):
            now_ns = self.world.runtime.clock.sim_time_ns
            self.presence[account] = (ship, now_ns + PRESENCE_NS, monotonic() + PRESENCE_WALL_S)

    def watch_summary(self, account: str, ship: str) -> str:
        if not self._owns(account, ship):
            return ""
        record = self.active.get(account)
        if record is not None and record.ship_id == ship:
            return record.note
        if not self.director.enabled:
            return "Civilian watch opportunities are paused."
        if record is not None:
            return "An opportunity is already open for another ship in your fleet."
        records = [row for row in self.journal.get(account, {}).values() if row.ship_id == ship]
        if records:
            newest = max(records, key=lambda row: row.ordinal)
            if self.world.runtime.clock.sim_time_ns - newest.closed_ns < QUIET_NS:
                return newest.note
        reason_ship, reason = self.reasons.get(account, ("", ""))
        if reason_ship == ship:
            return reason
        return "Civilian watch scans for optional hails during a quiet coast or at berth."

    def history_for_ship(self, account: str, ship: str) -> list[dict]:
        if not self._owns(account, ship):
            return []
        return [dict(entry) for record in self.journal.get(account, {}).values()
                if record.ship_id == ship for entry in record.history]

    def _active_hail(self, hail: Any) -> Opportunity | None:
        record = self.active.get(hail.principal_id)
        if record and record.hail_id == hail.hail_id and record.ship_id == hail.ship_id:
            return record
        return None

    def guard_watch_reply(self, hail: Any, now_ns: int) -> str | None:
        if now_ns >= hail.expires_epoch_ns:
            return "hail_not_active:expired"
        record = self._active_hail(hail)
        if record is None:
            return "receiving_watch_window_closed"
        if any(h.ship_id == hail.ship_id and h.status == "ACTIVE" and not h.metadata.get("private_offer")
               for h in self.world.comms.hails):
            return "other_radio_traffic_takes_priority"
        beat = self.catalogue[record.key].beats[record.beat]
        mode, port, _ = arrival_window(self.world, hail.ship_id)
        if (mode != beat.mode or port != record.station_id or
                not self._has_evidence(beat, record, hail.principal_id, port, now_ns)):
            if record.template_id == RATIONS_ID:
                return ("receiving_watch_window_closed" if record.beat == "report"
                        else "receiving_log_requires_completed_delivery_at_berth")
            return "civilian_opportunity_context_changed"
        return None

    def _finish(self, account: str, record: Opportunity, phase: str, now_ns: int, note: str) -> None:
        record.phase = phase
        record.closed_ns = now_ns
        record.note = note
        record.deadline_ns = 0
        if self.active.get(account) is record:
            self.active.pop(account, None)

    def _apply_desk_reply(self, account: str, record: Opportunity, desk: str,
                         now_ns: int, note: str) -> tuple[str, str]:
        world = self.world
        source = record.evidence_id
        target = source
        until = now_ns + CONTACT_NS
        if desk == "passengers":
            world.passengers.ensure_scheduled_services(now_ns)
            hold = world.passengers.hold_paired_service(world.passengers.manifests[source], account,
                                                        record.ship_id, now_ns)
            if hold is None:
                return "partial", "Passenger Desk has no unclaimed paired rotation that fits this ship. Check Passenger Services for open work."
            service, until = hold
            target = service.manifest_id
            note = f"Passenger Desk held {service.title} for this ship for fifteen minutes. Book it in Passenger Services."
        elif desk == "survey":
            target = world.phase_b.surveys[source].code
        elif desk == "recorder":
            target = world.comms.black_boxes[source].wreck_id
        elif desk == "relief":
            until = world.crises.extend_shortage_window(source, now_ns, record.instance_id)
            if until is None:
                return "partial", "Relief Desk already extended this request. Check Sector Crises for its deadline."
            title = world.crises.active_crises[source].title
            note = f"Relief lead logged. Port Control extended {title} by thirty minutes. Check Sector Crises before loading."
        world.story_arcs.file_civilian_contact(account, desk, source_id=source, ship=record.ship_id,
                                               station=record.station_id, target_id=target,
                                               until_ns=until, note=note)
        return "completed", note

    def record_watch_reply(self, hail: Any) -> None:
        record = self._active_hail(hail)
        if record is None:
            return
        beat = self.catalogue[record.key].beats[record.beat]
        choice = next(ch for ch in beat.choices if ch.id == hail.resolved_choice_id)
        phase, note = choice.terminal, choice.outcome
        desk = DESK_REPLIES.get((*record.key, choice.id))
        if desk:
            phase, note = self._apply_desk_reply(hail.principal_id, record, desk, hail.resolved_ns, note)
        if record.template_id in CRISIS_DISPATCHES and phase == "completed":
            crisis = self.world.crises.active_crises[record.evidence_id]
            note = f"{crisis.title}. {crisis.summary}"
        manual = self.catalogue[record.key].manual_start
        next_beat = choice.next
        if choice.action == "relay_rescue":
            note = last_shift.relay(self.world, hail.resolved_ns)
        elif record.template_id == bread_and_water.ARC_ID:
            if choice.action == "file_water_report":
                blocked = bread_and_water.apply_action(self.world, record, hail.resolved_ns)
                if blocked:
                    phase, note, next_beat = "partial", blocked, ""
                else:
                    note = bread_and_water.result_text(self.world)
            elif choice.id == "log":
                note = bread_and_water.result_text(self.world)
        elif choice.action and record.template_id == quiet_lantern.ARC_ID:
            blocked = quiet_lantern.apply_action(self.world, record, hail.principal_id, choice.action, hail.resolved_ns)
            if blocked:
                phase, note, next_beat = "partial", blocked, ""
        hail.outcome_note = note
        entry = hail.to_history_dict()
        if manual:
            entry["choice_id"] = choice.id
        record.history.append(entry)
        if next_beat:
            record.beat = next_beat
            record.station_id = self.catalogue[record.key].beats[next_beat].station or record.station_id
            if manual:
                self.active.pop(hail.principal_id, None)
            record.phase = "awaiting_follow_up"
            record.hail_id = ""
            record.deadline_ns = hail.resolved_ns + choice.follow_up_s * NS_PER_SECOND
            record.note = note
            heapq.heappush(self.deadlines, (record.deadline_ns, hail.principal_id, record.instance_id))
        else:
            self._finish(hail.principal_id, record, phase, hail.resolved_ns, note)

    def expire_watch_hail(self, hail: Any) -> None:
        record = self._active_hail(hail)
        if record is not None:
            record.history.append(hail.to_history_dict())
            self._finish(hail.principal_id, record, "expired", hail.resolved_ns, hail.outcome_note)

    def _expire_follow_ups(self, now_ns: int) -> set[str]:
        changed: set[str] = set()
        while self.deadlines and self.deadlines[0][0] <= now_ns:
            deadline, account, instance_id = heapq.heappop(self.deadlines)
            record = next((row for row in self.journal.get(account, {}).values()
                           if row.instance_id == instance_id), None)
            if record and record.deadline_ns == deadline and record.phase == "awaiting_follow_up":
                beat = self.catalogue[record.key].beats[record.beat]
                note = "The follow-up window closed. " + beat.expiry
                self._finish(account, record, "expired", deadline, note)
                record.history.append({
                    "id": f"{instance_id}_{record.beat}_closed", "tick": deadline * 60 // NS_PER_SECOND,
                    "sender": record.sender, "encounter_kind": beat.kind, "text": beat.reason,
                    "status": "EXPIRED", "choice": None, "outcome_note": note,
                })
                changed.add(record.ship_id)
        return changed

    def _queue(self, account: str, record: Opportunity, seconds: float, now_ns: int) -> bool:
        beat = self.catalogue[record.key].beats[record.beat]
        text = beat.text
        if record.template_id == quiet_lantern.ARC_ID and beat.evidence == "journey_survey":
            survey = quiet_lantern.survey_for(self.world, record)
            if survey.status == "TRANSMITTED":
                text = "Wick Yard logged your telemetry at 65% of the bounty. " + text
            else:
                text = "Wick Yard accepted your physical sample and paid the full bounty. " + text
        if record.template_id == bread_and_water.ARC_ID:
            report = (bread_and_water.dispatch_text(self.world) if beat.evidence == "journey_dispatch"
                      else bread_and_water.result_text(self.world))
            text = f"{report} {text}"
        if record.template_id in CRISIS_DISPATCHES:
            crisis = self.world.crises.active_crises[record.evidence_id]
            text = f"{crisis.title}. {text}"
        hail_id = f"hail_{record.instance_id}_{record.beat}"
        if self.catalogue[record.key].manual_start:
            hail_id += f"_{len(record.history)}"
        res = self.world.comms.queue_interactive_hail(
            ship_id=record.ship_id, sender=record.sender, text=text,
            choices=[ch.hail_choice() for ch in beat.choices], now_ns=now_ns,
            encounter_kind=beat.kind, timeout_s=min(beat.window_s, seconds), principal_id=account,
            respect_light_delay=not self.catalogue[record.key].manual_start,
            light_source_id=record.station_id, notify=False,
            hail_id=hail_id,
            metadata={"opportunity_template": record.template_id, "opportunity_version": record.version,
                      "opportunity_instance": record.instance_id, "private_offer": True, "expiry_note": beat.expiry},
        )
        if not res.get("ok"):
            return False
        record.hail_id = res["hail"]["id"]
        record.phase = "offered"
        record.deadline_ns = 0
        record.note = beat.reason
        self.active[account] = record
        self.journal[account][record.template_id] = record
        return True

    def _evaluate(self, account: str, ship: str, now_ns: int) -> tuple[bool, str]:
        record = self.active.get(account)
        if record and (record.phase == "offered" or record.ship_id != ship):
            return False, "A civilian opportunity is already open."
        if any(h.ship_id == ship and h.status in ("ACTIVE", "QUEUED_IN_TRANSIT") for h in self.world.comms.hails):
            return False, "Current radio traffic takes priority over optional hails."
        mode, port, seconds = arrival_window(self.world, ship)
        station = self.world.catalogue.stations.get(port)
        node = self.world.scheduler.nodes.get(ship)
        if not station or not station.public_visible or node.primary_body_id != station.parent_body_id:
            return False, "Optional hails wait for a quiet coast or a completed latch at a public berth."
        if record:
            beat = self.catalogue[record.key].beats[record.beat]
            if (mode == beat.mode and port == record.station_id
                    and self._has_evidence(beat, record, account, port, now_ns)):
                return self._queue(account, record, seconds, now_ns), record.note
            return False, record.note
        previous = self.journal.get(account, {})
        for template_id in PLAYABLE_JOURNEYS:
            journey = previous.get(template_id)
            if journey and journey.phase == "awaiting_follow_up" and journey.ship_id == ship:
                beat = self.catalogue[journey.key].beats[journey.beat]
                if (mode == beat.mode and port == journey.station_id
                        and self._has_evidence(beat, journey, account, port, now_ns)):
                    return self._queue(account, journey, seconds, now_ns), journey.note
        closed = [row.closed_ns for row in previous.values() if row.phase not in ("offered", "awaiting_follow_up")]
        if closed and now_ns < max(closed) + QUIET_NS:
            return False, "Civilian channels are quiet following your last opportunity."
        region = station.region_id or self.world.catalogue.body_region(station.parent_body_id)
        sources = {}
        cooling_down = False
        for template in self.templates:
            beat = template.beats[template.entry]
            if template.manual_start or not template.weight(region) or beat.mode != mode or (beat.station and beat.station != port):
                continue
            evidence = live_evidence(self.world, beat, account, ship, port, now_ns)
            if not evidence:
                continue
            last = previous.get(template.id)
            if last and (template.once_per_account or last.evidence_id == evidence
                         or now_ns < last.closed_ns + template.cooldown_s * NS_PER_SECOND):
                cooling_down = True
                continue
            sources[template.key] = evidence
        seed = self.world.runtime.seed
        ordinal = max((row.ordinal for row in previous.values()), default=0) + 1
        candidate = select_template(seed, account, ordinal, region, [self.catalogue[key] for key in sources])
        if candidate is None:
            if cooling_down:
                return False, "The eligible civilian desks have already called or are between watches."
            return False, "No local civilian desk has a dispatch tied to your current voyage or recent work."
        instance_id = f"civ_{stable_number(seed, account, ordinal, candidate.key, 'instance'):016x}"
        record = Opportunity(instance_id, ordinal, candidate.id, candidate.version, ship, port,
                             sources[candidate.key], dispatch_voice(candidate, seed, account, ordinal),
                             candidate.entry, now_ns)
        return self._queue(account, record, seconds, now_ns), record.note

    def advance_to(self, now_ns: int) -> None:
        changed = self._expire_follow_ups(now_ns)
        if self.presence and now_ns >= self.next_check_ns:
            self.next_check_ns = now_ns + CHECK_NS
            case = bread_and_water.case_for(self.world)
            if self.director.enabled and case and now_ns < case.deadline_ns:
                bread_and_water.ensure_relief_order(self.world, case, now_ns)
            wall_now = monotonic()
            for account, (ship, until_ns, until_wall) in sorted(self.presence.items()):
                if now_ns >= until_ns or wall_now >= until_wall or not self._owns(account, ship):
                    del self.presence[account]
                    self.reasons.pop(account, None)
                elif self.director.enabled:
                    queued, reason = self._evaluate(account, ship, now_ns)
                    self.reasons[account] = (ship, reason)
                    if queued:
                        self.presence.pop(account, None)
                        changed.add(ship)
        for ship in sorted(changed):
            self.world._on_comms_mutated(ship)

    def export_state(self) -> dict:
        return {"version": 1, "accounts": {
            account: {key: asdict(row) for key, row in records.items()} for account, records in self.journal.items()
        }}

    def _migrate_rations_watch(self, legacy: dict) -> None:
        hails = {hail.hail_id: hail for hail in self.world.comms.hails}
        template = self.catalogue[(RATIONS_ID, 1)]
        for account, saved in legacy.items():
            report = hails.get(saved.get("report_id"))
            receipt = hails.get(saved.get("receipt_id"))
            phase = saved["phase"]
            offered = {"offered": report, "receipt_offered": receipt}.get(phase)
            latest = receipt or report
            beat = "receipt" if phase in ("awaiting_delivery", "receipt_offered") or receipt else "report"
            instance_id = f"civ_{stable_number(self.world.runtime.seed, account, 1, template.key, 'instance'):016x}"
            record = Opportunity(instance_id, 1, RATIONS_ID, 1, saved["ship_id"], "ceres_low_depot",
                                 RATIONS_CONTRACT, saved["sender"], beat,
                                 report.sent_epoch_ns if report else 0)
            record.history = [hail.to_history_dict() for hail in (report, receipt)
                              if hail and hail.status in ("RESOLVED", "EXPIRED")]
            if offered and offered.status in ("QUEUED_IN_TRANSIT", "ACTIVE"):
                record.hail_id = offered.hail_id
                record.note = template.beats[beat].reason
            elif phase == "awaiting_delivery":
                record.phase = "awaiting_follow_up"
                record.deadline_ns = saved["follow_up_until_ns"]
                record.note = template.beats["report"].choices[0].outcome
            else:
                record.phase = phase if phase in ("completed", "declined", "expired") else "expired"
                record.closed_ns = (latest.resolved_ns or 0) if latest else 0
                fallback = {"completed": template.beats["receipt"].choices[0].outcome,
                            "declined": template.beats[beat].choices[-1].outcome,
                            "expired": template.beats[beat].expiry}
                record.note = (latest.outcome_note if latest else "") or fallback[record.phase]
            self.journal[account][RATIONS_ID] = record

    def restore_state(self, saved: dict | None, legacy: dict) -> None:
        self.journal.clear()
        self.active.clear()
        self.presence.clear()
        self.reasons.clear()
        self.deadlines.clear()
        self.next_check_ns = 0
        if saved is None:
            self._migrate_rations_watch(legacy)
        elif saved.get("version") == 1:
            for account, records in saved["accounts"].items():
                self.journal[account] = {key: Opportunity(**row) for key, row in records.items()}
        else:
            raise ValueError("Unsupported civilian opportunity journal version")
        for account, rows in self.journal.items():
            for row in rows.values():
                if row.phase not in ("offered", "awaiting_follow_up"):
                    continue
                if row.key not in self.catalogue or row.beat not in self.catalogue[row.key].beats:
                    raise ValueError(f"Missing civilian encounter revision {row.key} beat {row.beat}")
                if row.phase == "offered" or not self.catalogue[row.key].manual_start:
                    self.active[account] = row
                if row.phase == "awaiting_follow_up":
                    heapq.heappush(self.deadlines, (row.deadline_ns, account, row.instance_id))
