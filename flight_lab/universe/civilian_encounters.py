"""Versioned civilian dialogue graphs and read-only evidence adapters for the ambient director."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import blake2b
import json
from pathlib import Path
import re
from typing import Any

from .clock import NS_PER_SECOND
from .ephemeris import build_sol_ceres_catalogue, build_sol_system_catalogue

CONTENT_PATH = Path(__file__).with_name("civilian_encounters.json")
RATIONS_ID = "ceres_rations_watch"
RATIONS_CONTRACT = "ctr_ceres_rations_return_03"
EVIDENCE_MODES = {
    "freight_loaded": "coast",
    "freight_delivered": "berth",
    "passengers_arrived": "berth",
    "maintenance_completed": "berth",
    "survey_completed": "berth",
    "recorder_decoded": "berth",
    "active_shortage": "berth",
    "active_rescue_case": "berth",
    "active_archive_rush": "berth",
    "journey_dispatch": "berth",
    "journey_recorder": "berth",
    "journey_commissioned": "berth",
    "journey_survey": "berth",
    "journey_parts": "berth",
    "journey_refinery": "berth",
    "journey_revisit": "berth",
}
RECENT_WORK_NS = 3600 * NS_PER_SECOND
APPROACH_BUFFER_S = 120


@dataclass(frozen=True)
class Choice:
    id: str
    label: str
    outcome: str
    terminal: str = ""
    next: str = ""
    follow_up_s: int = 0
    standing_delta: int = 0
    action: str = ""

    def hail_choice(self) -> dict:
        return {"id": self.id, "label": self.label, "outcome_text": self.outcome,
                "standing_delta": self.standing_delta}


@dataclass(frozen=True)
class Beat:
    kind: str
    mode: str
    station: str
    evidence: str
    contract_id: str
    window_s: int
    reason: str
    text: str
    expiry: str
    choices: tuple[Choice, ...]
    task: str = ""


@dataclass(frozen=True)
class Template:
    id: str
    version: int
    title: str
    senders: tuple[str, ...]
    region_weights: dict[str, int]
    cooldown_s: int
    once_per_account: bool
    entry: str
    beats: dict[str, Beat]
    manual_start: bool = False

    @property
    def key(self) -> tuple[str, int]:
        return self.id, self.version

    def weight(self, region: str) -> int:
        return self.region_weights.get(region, self.region_weights.get("default", 0))


@lru_cache(maxsize=1)
def stock_anchors() -> tuple[dict[str, set[str]], set[str]]:
    """Every supported stock region for each public anchor, including legacy Ceres."""
    anchors: dict[str, set[str]] = {}
    for catalogue in (build_sol_ceres_catalogue(), build_sol_system_catalogue()):
        for station in catalogue.stations.values():
            if station.public_visible and station.ports:
                region = station.region_id or catalogue.body_region(station.parent_body_id)
                anchors.setdefault(station.station_id, set()).add(region)
    return anchors, set().union(*anchors.values())


def _fields(row: Any, required: str, optional: str = "") -> None:
    keys = set(required.split())
    if not isinstance(row, dict) or not keys <= row.keys() <= keys | set(optional.split()):
        raise ValueError(f"Expected fields {required}. Optional fields {optional or 'none'}.")


def _text(value: Any, max_length: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(f"Expected non-empty text up to {max_length} characters.")
    return value.strip()


def _id(value: Any, *, upper: bool = False) -> str:
    pattern = r"[A-Z][A-Z0-9_]{0,63}" if upper else r"[a-z][a-z0-9_]{0,63}"
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid identifier {value!r}.")
    return value


def _int(value: Any, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"Expected an integer from {minimum} to {maximum}.")
    return value


def _parse_beat(raw: dict, anchors: dict[str, set[str]], once: bool) -> Beat:
    _fields(raw, "kind mode evidence window_s reason text expiry choices", "station contract_id task")
    evidence, mode = _id(raw["evidence"]), _id(raw["mode"])
    if EVIDENCE_MODES.get(evidence) != mode:
        raise ValueError(f"Evidence {evidence} cannot be used in {mode} mode.")
    station = _id(raw["station"]) if "station" in raw else ""
    contract_id = _id(raw["contract_id"]) if "contract_id" in raw else ""
    if station and station not in anchors:
        raise ValueError(f"Station {station} has no public berth in a stock catalogue.")
    if evidence.startswith("freight_"):
        if (contract_id, station) != (RATIONS_CONTRACT, "ceres_low_depot"):
            raise ValueError("Freight evidence requires the supported Ceres return contract and its destination.")
    elif contract_id:
        raise ValueError("Only freight evidence takes a contract ID.")
    if not isinstance(raw["choices"], list) or not 2 <= len(raw["choices"]) <= 4:
        raise ValueError("Every beat needs two to four choices.")
    choices = []
    for ch in raw["choices"]:
        _fields(ch, "id label outcome", "terminal next follow_up_s standing_delta action")
        terminal = ch.get("terminal", "")
        next_beat = _id(ch["next"]) if "next" in ch else ""
        if next_beat:
            if "terminal" in ch:
                raise ValueError("A choice cannot finish the encounter and open another beat.")
            follow_up_s = _int(ch.get("follow_up_s"), 60, 60 * 86_400)
        else:
            if terminal not in ("completed", "partial", "declined") or "follow_up_s" in ch:
                raise ValueError("A terminal choice needs a completed, partial or declined outcome.")
            follow_up_s = 0
        standing = _int(ch.get("standing_delta", 0), 0, 2)
        if standing and (not once or evidence != "freight_delivered" or terminal != "completed"):
            raise ValueError("Standing requires a one-time completed delivery outcome.")
        action = _id(ch["action"]) if "action" in ch else ""
        if action and (not next_beat or action not in JOURNEY_ACTIONS.get(evidence, ())):
            raise ValueError(f"Action {action} requires matching journey evidence and a follow-up.")
        choices.append(Choice(_id(ch["id"]), _text(ch["label"], 80), _text(ch["outcome"], 240),
                              terminal, next_beat, follow_up_s, standing, action))
    if len({ch.id for ch in choices}) != len(choices) or not any(ch.terminal == "declined" for ch in choices):
        raise ValueError("Choice IDs must be unique and every beat needs a decline choice.")
    return Beat(_id(raw["kind"], upper=True), mode, station, evidence, contract_id,
                _int(raw["window_s"], 15, 3600), _text(raw["reason"], 200), _text(raw["text"], 480),
                _text(raw["expiry"], 240), tuple(choices), _text(raw["task"], 300) if "task" in raw else "")


JOURNEY_ACTIONS = {
    "journey_dispatch": {"relay_rescue"},
    "journey_recorder": {"open_survey", "open_parts"},
    "journey_survey": {"release_survey"},
    "journey_parts": {"release_parts"},
    "journey_refinery": {"file_water_report"},
}
JOURNEY_EDGE_ACTIONS = {
    ("journey_recorder", "journey_survey"): "open_survey",
    ("journey_recorder", "journey_parts"): "open_parts",
    ("journey_survey", "journey_revisit"): "release_survey",
    ("journey_parts", "journey_revisit"): "release_parts",
    ("journey_refinery", "journey_revisit"): "file_water_report",
}
JOURNEY_TRANSITIONS = {
    *JOURNEY_EDGE_ACTIONS,
    ("journey_dispatch", "journey_recorder"),
    ("journey_dispatch", "journey_refinery"),
    ("journey_recorder", "journey_commissioned"),
    ("journey_commissioned", "journey_revisit"),
}


def _validate_graph(entry: str, beats: dict[str, Beat], manual_start: bool) -> None:
    visited: set[str] = set()

    def visit(beat_id: str, path: set[str]) -> None:
        if beat_id in path or beat_id not in beats:
            raise ValueError(f"Cycle or missing beat at {beat_id}.")
        if beat_id in visited:
            return
        beat = beats[beat_id]
        for ch in beat.choices:
            if not ch.next:
                if manual_start and ch.terminal == "completed" and beat.evidence != "journey_revisit":
                    raise ValueError("A journey can only complete after a revisit.")
                continue
            candidate = beats.get(ch.next)
            if manual_start and candidate:
                edge = (beat.evidence, candidate.evidence)
                if edge not in JOURNEY_TRANSITIONS:
                    raise ValueError(f"Follow-up {ch.next} must advance the journey evidence.")
                expected_action = JOURNEY_EDGE_ACTIONS.get(edge, "")
                if ch.action != expected_action and ch.action != "relay_rescue":
                    raise ValueError(f"Follow-up {ch.next} has an action that does not match its evidence.")
            elif candidate and (candidate.station != beat.station or candidate.contract_id != beat.contract_id
                              or (candidate.evidence != beat.evidence and
                                  (beat.evidence, candidate.evidence) != ("freight_loaded", "freight_delivered"))):
                raise ValueError(f"Follow-up {ch.next} must retain the same journey and evidence source.")
            visit(ch.next, path | {beat_id})
        visited.add(beat_id)

    visit(entry, set())
    if visited != beats.keys():
        raise ValueError("Unreachable beats: " + ", ".join(sorted(beats.keys() - visited)))
    if not any(ch.terminal in ("completed", "partial") for beat in beats.values() for ch in beat.choices):
        raise ValueError("The graph needs a completed or partial outcome.")


def validate_catalogue(document: Any) -> dict[tuple[str, int], Template]:
    _fields(document, "schema_version templates")
    _int(document["schema_version"], 1, 1)
    rows = document["templates"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
        raise ValueError("Expected one to 64 versioned templates.")
    anchors, known_regions = stock_anchors()
    result = {}
    standing_owners: dict[str, str] = {}
    for raw in rows:
        _fields(raw, "id version title senders region_weights cooldown_s entry beats", "once_per_account manual_start")
        ident = _id(raw["id"])
        try:
            once = raw.get("once_per_account", False)
            if type(once) is not bool:
                raise ValueError("once_per_account must be a boolean.")
            manual = raw.get("manual_start", False)
            if type(manual) is not bool:
                raise ValueError("manual_start must be a boolean.")
            weights = raw["region_weights"]
            if (not isinstance(weights, dict) or not weights or
                    weights.keys() - (known_regions | {"default"})):
                raise ValueError("Region weights must use existing stock region IDs or default.")
            weights = {region: _int(value, 1, 100) for region, value in weights.items()}
            senders = raw["senders"]
            if not isinstance(senders, list) or not 1 <= len(senders) <= 8:
                raise ValueError("Expected one to eight dispatch voices.")
            beats = raw["beats"]
            if not isinstance(beats, dict) or not 1 <= len(beats) <= 8:
                raise ValueError("Expected one to eight beats.")
            beats = {_id(key): _parse_beat(row, anchors, once) for key, row in beats.items()}
            template = Template(ident, _int(raw["version"], 1, 9999), _text(raw["title"], 96),
                                tuple(_text(sender, 80) for sender in senders), weights,
                                _int(raw["cooldown_s"], 3600, 604800), once, _id(raw["entry"]), beats, manual)
            if template.key in result:
                raise ValueError("Duplicate template version.")
            for beat in beats.values():
                if beat.station and not any(template.weight(region) for region in anchors[beat.station]):
                    raise ValueError(f"Station {beat.station} is excluded by the region weights.")
                if any(choice.standing_delta for choice in beat.choices):
                    owner = standing_owners.setdefault(beat.contract_id, ident)
                    if owner != ident:
                        raise ValueError(f"Contract {beat.contract_id} already backs another standing outcome.")
            if manual and (not once or template.entry not in beats
                           or beats[template.entry].evidence != "journey_dispatch"
                           or not any(choice.next for choice in beats[template.entry].choices)):
                raise ValueError("Manual journeys must start once per account with dispatch evidence.")
            for beat in beats.values():
                if manual != beat.evidence.startswith("journey_") or (manual and (not beat.station or not beat.task)):
                    raise ValueError("Journey evidence requires a manual journey, public station and task.")
            _validate_graph(template.entry, beats, manual)
            result[template.key] = template
        except ValueError as exc:
            raise ValueError(f"{ident}: {exc}") from exc
    return result


@lru_cache(maxsize=1)
def stock_catalogue() -> dict[tuple[str, int], Template]:
    return validate_catalogue(json.loads(CONTENT_PATH.read_text(encoding="utf-8")))


def current_templates(catalogue: dict[tuple[str, int], Template]) -> tuple[Template, ...]:
    current = {ident: catalogue[(ident, version)] for ident, version in sorted(catalogue)}
    return tuple(current.values())


def stable_number(*parts: Any) -> int:
    data = json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode()
    return int.from_bytes(blake2b(data, digest_size=8).digest(), "big")


def select_template(seed: int, account: str, ordinal: int, region: str, candidates: list[Template]) -> Template | None:
    weighted = [(template, template.weight(region)) for template in sorted(candidates, key=lambda t: t.key)]
    total = sum(weight for _, weight in weighted)
    if not total:
        return None
    roll = stable_number(seed, account, ordinal, region, "selection") % total
    for template, weight in weighted:
        if roll < weight:
            return template
        roll -= weight
    raise AssertionError("Weighted selection exhausted its candidates")


def dispatch_voice(template: Template, seed: int, account: str, ordinal: int) -> str:
    return template.senders[stable_number(seed, account, ordinal, template.key, "voice") % len(template.senders)]


def _finished_record(rows: Any, key: str, port_attr: str, epoch_attr: str, status: str,
                     account: str, ship: str, port: str, now_ns: int,
                     account_attr: str = "assigned_account_id", ship_attr: str = "assigned_ship_id",
                     *, source_id: str = "") -> str:
    matches = []
    for row in rows:
        if source_id and getattr(row, key) != source_id:
            continue
        stamp = getattr(row, epoch_attr)
        if (stamp is not None and 0 <= now_ns - stamp <= RECENT_WORK_NS
                and getattr(row, account_attr) == account and getattr(row, ship_attr) == ship
                and getattr(row, port_attr) == port and (not status or row.status == status)):
            matches.append((stamp, getattr(row, key)))
    return max(matches, default=(0, ""))[1]


def live_evidence(world: Any, beat: Beat, account: str, ship: str, port: str, now_ns: int, *, source_id: str = "") -> str:
    """Return the authoritative source ID, kept out of the shared Comms event feed."""
    source = beat.evidence
    if beat.contract_id:
        row = world.trade.contracts.get(beat.contract_id)
        if (source_id and source_id != beat.contract_id) or row is None or row.assigned_account_id != account or row.assigned_ship_id != ship:
            return ""
        if source == "freight_loaded" and row.status == "IN_PROGRESS" and row.loaded_minor > 0:
            return beat.contract_id
        if source == "freight_delivered" and row.status == "COMPLETED" and row.delivered_minor >= row.quantity_minor:
            return beat.contract_id
    elif source == "passengers_arrived":
        return _finished_record(world.passengers.manifests.values(), "manifest_id", "dest_station_id",
                                "completed_ns", "COMPLETED", account, ship, port, now_ns, source_id=source_id)
    elif source == "maintenance_completed":
        return _finished_record(world.crew_ops.work_orders.values(), "order_id", "station_id", "completed_ns",
                                "COMPLETED", account, ship, port, now_ns, "created_by_account_id", "ship_id",
                                source_id=source_id)
    elif source == "survey_completed":
        return _finished_record(world.phase_b.surveys.values(), "survey_id", "sponsor_station_id",
                                "completed_ns", "COMPLETED", account, ship, port, now_ns, source_id=source_id)
    elif source == "recorder_decoded":
        return _finished_record(world.comms.black_boxes.values(), "box_id", "decoded_station_id", "decoded_ns",
                                "", account, ship, port, now_ns, "recovered_by_account_id", "recovered_by_ship_id",
                                source_id=source_id)
    elif source in ("active_shortage", "active_rescue_case", "active_archive_rush"):
        kind = {"active_shortage": "STATION_SHORTAGE_CRISIS", "active_rescue_case": "SOL_RESCUE_EXPEDITION",
                "active_archive_rush": "BELT_MINERAL_RUSH"}[source]
        desk = {"active_rescue_case": "recorder", "active_archive_rush": "survey"}.get(source)
        if desk and not world.story_arcs.civilian_contact(account, desk, ship, port, now_ns, include_used=True):
            return ""
        return max(((row.started_ns, row.crisis_id) for row in world.crises.active_crises.values()
                    if (not source_id or row.crisis_id == source_id) and row.station_id == port and row.kind == kind
                    and row.status == "ACTIVE" and row.deadline_ns > now_ns), default=(0, ""))[1]
    return ""


def arrival_window(world: Any, ship: str) -> tuple[str, str, float]:
    """A completed latch or an approved coast with time before insertion."""
    node = world.scheduler.nodes.get(ship)
    if node is None or node.fidelity == "DESTROYED" or node.engineering.destroyed or node.engineering.thermal_tripped:
        return "", "", 0
    plan = world.autonomy.active_plan_for_ship(ship)
    if node.fidelity == "DOCKED" and node.docked_station_id and plan is None:
        return "berth", node.docked_station_id, 3600
    if node.fidelity != "COAST_ANALYTIC":
        return "", "", 0
    if plan is not None and plan.status == "EXECUTING" and plan.progress.sequence < len(plan.candidate.stages):
        stage = plan.candidate.stages[plan.progress.sequence]
        remaining_s = stage.duration_s - plan.progress.stage_elapsed_s - APPROACH_BUFFER_S
        if stage.kind == "COAST" and remaining_s >= 15:
            return "coast", plan.candidate.dest_station_id, remaining_s
    return "", "", 0


def rehearse(document: Any, *, seed: int, region: str, template_id: str, choices: list[str]) -> dict:
    """Walk the same parsed graph and seeded dispatch logic with declared evidence fixtures."""
    seed = _int(seed, -(2**31), 2**31 - 1)
    if not isinstance(region, str) or region not in stock_anchors()[1]:
        raise ValueError("Choose a stock region for rehearsal.")
    if not isinstance(template_id, str) or (template_id and not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", template_id)):
        raise ValueError("Invalid template ID.")
    if not isinstance(choices, list) or len(choices) > 8 or any(not isinstance(ch, str) for ch in choices):
        raise ValueError("Provide up to eight choice IDs to replay.")
    catalogue = stock_catalogue() if document is None else validate_catalogue(document)
    eligible = [row for row in current_templates(catalogue) if (not template_id or row.id == template_id)
                and (not row.beats[row.entry].station or region in stock_anchors()[0][row.beats[row.entry].station])]
    template = select_template(seed, "rehearsal", 1, region, eligible)
    if template is None:
        raise ValueError("No matching template is enabled in this region.")
    sender = dispatch_voice(template, seed, "rehearsal", 1)
    result = {"title": template.title, "template_id": template.id, "version": template.version,
              "sender": sender, "seed": seed, "region": region, "beats": []}
    next_beat = template.entry
    for index in range(len(choices) + 1):
        if not next_beat:
            if index < len(choices):
                raise ValueError("The rehearsal path already ended before the last choice.")
            break
        beat = template.beats[next_beat]
        row = {"id": next_beat, "mode": beat.mode, "evidence": beat.evidence, "station": beat.station or None,
               "reason": beat.reason, "text": beat.text, "window_s": beat.window_s, "task": beat.task,
               "choices": [{"id": ch.id, "label": ch.label} for ch in beat.choices]}
        result["beats"].append(row)
        if index == len(choices):
            break
        pick = choices[index]
        if pick == "@expire":
            row.update(state="expired", outcome=beat.expiry)
            next_beat = ""
        else:
            choice = next((ch for ch in beat.choices if ch.id == pick), None)
            if choice is None:
                raise ValueError(f"Unknown choice {pick!r} on beat {next_beat}.")
            row.update(state=choice.terminal or "awaiting_follow_up", choice_id=choice.id, outcome=choice.outcome,
                       follow_up_s=choice.follow_up_s, standing_delta=choice.standing_delta)
            next_beat = choice.next
    return result
