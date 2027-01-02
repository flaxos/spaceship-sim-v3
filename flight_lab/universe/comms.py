"""In-world light-delay communications service strictly separate from immediate crew controls (PU-09, TDD §17, A21)."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import math
from typing import Any, Callable
import uuid

from ..motion import norm, sub
from .astrodynamics import light_delay_ns, light_delay_seconds
from .clock import NS_PER_SECOND
from .ephemeris import CelestialCatalogue
from .frames import SOL_ICRF, StateVector
from .scheduler import HybridPropagationScheduler

DEFAULT_HAIL_TIMEOUT_S = 180.0
PIRATE_TOLL_MINOR = 25_000  # 250.00 Cr zero-sum transit toll
BLACK_BOX_DECODE_STANDING = 2


@dataclass
class InteractiveHail:
    """Authoritative PU interactive radio hail with optional c light-delay, timeout, and real outcomes (PU-31)."""

    hail_id: str
    ship_id: str
    sender: str
    faction_id: str
    encounter_kind: str  # PIRATE_TOLL | CUSTOMS_INSPECTION | DISTRESS_BEACON | DIRECTOR_CUSTOM
    text: str
    choices: list[dict[str, Any]]
    sent_epoch_ns: int
    deliver_epoch_ns: int
    expires_epoch_ns: int
    timeout_s: float = DEFAULT_HAIL_TIMEOUT_S
    distance_m: float = 0.0
    one_way_delay_s: float = 0.0
    status: str = "ACTIVE"  # QUEUED_IN_TRANSIT | ACTIVE | RESOLVED | EXPIRED
    resolved_choice_id: str | None = None
    resolved_choice_label: str | None = None
    outcome_note: str = ""
    resolved_ns: int | None = None
    source_entity_id: str | None = None  # Server-internal ONLY (never leaked in public API for A21 FoW!)
    principal_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "hail_id": self.hail_id,
            "ship_id": self.ship_id,
            "sender": self.sender,
            "faction_id": self.faction_id,
            "encounter_kind": self.encounter_kind,
            "text": self.text,
            "choices": deepcopy(self.choices),
            "sent_epoch_ns": str(self.sent_epoch_ns),
            "deliver_epoch_ns": str(self.deliver_epoch_ns),
            "expires_epoch_ns": str(self.expires_epoch_ns),
            "timeout_s": round(float(self.timeout_s), 2),
            "distance_m": round(float(self.distance_m), 2),
            "one_way_delay_s": round(float(self.one_way_delay_s), 6),
            "status": self.status,
            "resolved_choice_id": self.resolved_choice_id,
            "resolved_choice_label": self.resolved_choice_label,
            "outcome_note": self.outcome_note,
            "resolved_ns": str(self.resolved_ns) if self.resolved_ns is not None else None,
            "source_entity_id": self.source_entity_id,
            "principal_id": self.principal_id,
            "metadata": deepcopy(self.metadata),
        }

    def to_public_dict(self, now_ns: int) -> dict[str, Any]:
        """Fog-of-War safe public representation matching Godot CommsPanel & Web /universe schemas."""
        rem_s = max(0.0, (int(self.expires_epoch_ns) - int(now_ns)) / float(NS_PER_SECOND))
        tmax_s = max(1.0, float(self.timeout_s))
        pub_choices = [
            {
                "id": str(c.get("id", f"choice_{idx + 1}")),
                "label": str(c.get("label", c.get("id", ""))),
                **({"require_iff": str(c["require_iff"])} if c.get("require_iff") else {}),
                **({"require_cold": True} if c.get("require_cold") else {}),
                **({"toll_cr": round(int(c["toll_minor"]) / 100.0, 2)} if int(c.get("toll_minor", 0) or 0) > 0 else {}),
            }
            for idx, c in enumerate(self.choices[:4])
            if isinstance(c, dict)
        ]
        return {
            "id": self.hail_id,
            "hail_id": self.hail_id,
            "ship_id": self.ship_id,
            "sender": self.sender,
            "faction_id": self.faction_id,
            "encounter_kind": self.encounter_kind,
            "text": self.text,
            "choices": pub_choices,
            "status": self.status,
            "one_way_delay_s": round(float(self.one_way_delay_s), 4),
            "timeout_s": round(tmax_s, 1),
            "remaining_s": round(rem_s, 1),
            "timeout_ticks": int(round(tmax_s * 60.0)),
            "ticks_left": int(round(rem_s * 60.0)),
            "resolved_choice_id": self.resolved_choice_id,
            "resolved_choice_label": self.resolved_choice_label,
            "outcome_note": self.outcome_note,
            "tick": int(round(int(self.deliver_epoch_ns) / float(NS_PER_SECOND) * 60.0)),
            "choice": self.resolved_choice_label or self.resolved_choice_id,
        }

    def to_history_dict(self) -> dict[str, Any]:
        return {
            "id": self.hail_id,
            "tick": int(round(self.deliver_epoch_ns / NS_PER_SECOND * 60.0)),
            "sender": self.sender,
            "encounter_kind": self.encounter_kind,
            "text": self.text,
            "status": self.status,
            "choice": self.resolved_choice_label or self.resolved_choice_id,
            "outcome_note": self.outcome_note,
        }

    @classmethod
    def from_storage_dict(cls, raw: dict[str, Any]) -> "InteractiveHail":
        res_ns = raw.get("resolved_ns")
        return cls(
            hail_id=str(raw["hail_id"]),
            ship_id=str(raw["ship_id"]),
            sender=str(raw.get("sender", "UNKNOWN")),
            faction_id=str(raw.get("faction_id", "ceres_combine")),
            encounter_kind=str(raw.get("encounter_kind", "DIRECTOR_CUSTOM")),
            text=str(raw.get("text", "")),
            choices=[dict(c) for c in (raw.get("choices") or ()) if isinstance(c, dict)],
            sent_epoch_ns=int(raw.get("sent_epoch_ns", 0)),
            deliver_epoch_ns=int(raw.get("deliver_epoch_ns", 0)),
            expires_epoch_ns=int(raw.get("expires_epoch_ns", 0)),
            timeout_s=float(raw.get("timeout_s", DEFAULT_HAIL_TIMEOUT_S)),
            distance_m=float(raw.get("distance_m", 0.0)),
            one_way_delay_s=float(raw.get("one_way_delay_s", 0.0)),
            status=str(raw.get("status", "ACTIVE")),
            resolved_choice_id=str(raw["resolved_choice_id"]) if raw.get("resolved_choice_id") else None,
            resolved_choice_label=str(raw["resolved_choice_label"]) if raw.get("resolved_choice_label") else None,
            outcome_note=str(raw.get("outcome_note", "")),
            resolved_ns=int(res_ns) if res_ns is not None else None,
            source_entity_id=str(raw["source_entity_id"]) if raw.get("source_entity_id") else None,
            principal_id=str(raw.get("principal_id", "")),
            metadata=dict(raw.get("metadata") or {}),
        )


@dataclass
class BlackBoxRecord:
    """Recovered wreck flight-recorder black box persisted in SQLite and decodable at drydock/station (PU-31)."""

    box_id: str
    wreck_id: str
    title: str
    summary: str
    method: str  # salvage | tow_custody | comms | distress
    faction_id: str
    recovered_epoch_ns: int
    recovered_by_ship_id: str
    recovered_by_account_id: str
    decoded: bool = False
    decoded_station_id: str | None = None
    decoded_ns: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.box_id,
            "box_id": self.box_id,
            "wreck_id": self.wreck_id,
            "title": self.title,
            "summary": self.summary,
            "method": self.method,
            "faction_id": self.faction_id,
            "recovered_epoch_ns": str(self.recovered_epoch_ns),
            "recovered_by_ship_id": self.recovered_by_ship_id,
            "recovered_by_account_id": self.recovered_by_account_id,
            "decoded": bool(self.decoded),
            "decoded_station_id": self.decoded_station_id,
            "decoded_ns": str(self.decoded_ns) if self.decoded_ns is not None else None,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BlackBoxRecord":
        dec_ns = raw.get("decoded_ns")
        return cls(
            box_id=str(raw["box_id"]),
            wreck_id=str(raw.get("wreck_id", "")),
            title=str(raw.get("title", "Flight Recorder")),
            summary=str(raw.get("summary", "")),
            method=str(raw.get("method", "salvage")),
            faction_id=str(raw.get("faction_id", "ceres_combine")),
            recovered_epoch_ns=int(raw.get("recovered_epoch_ns", 0)),
            recovered_by_ship_id=str(raw.get("recovered_by_ship_id", "")),
            recovered_by_account_id=str(raw.get("recovered_by_account_id", "")),
            decoded=bool(raw.get("decoded", False)),
            decoded_station_id=str(raw["decoded_station_id"]) if raw.get("decoded_station_id") else None,
            decoded_ns=int(dec_ns) if dec_ns is not None else None,
        )


@dataclass
class CommsMessage:
    """Single in-world radio/optical dispatch subject to physical c = 299,792,458 m/s propagation delay."""

    msg_id: str
    ship_id: str
    sender_id: str
    target_id: str
    kind: str  # HAIL | DISPATCH | REPLY | TELEMETRY_PING
    body: str
    sent_epoch_ns: int
    deliver_epoch_ns: int
    distance_m: float
    one_way_delay_s: float
    status: str = "QUEUED_IN_TRANSIT"  # QUEUED_IN_TRANSIT | DELIVERED
    delivered_ns: int | None = None
    principal_id: str = ""
    auto_reply_sent: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "msg_id": self.msg_id,
            "ship_id": self.ship_id,
            "sender_id": self.sender_id,
            "target_id": self.target_id,
            "kind": self.kind,
            "body": self.body,
            "sent_epoch_ns": str(self.sent_epoch_ns),
            "deliver_epoch_ns": str(self.deliver_epoch_ns),
            "distance_m": round(float(self.distance_m), 2),
            "one_way_delay_s": round(float(self.one_way_delay_s), 6),
            "status": self.status,
            "delivered_ns": str(self.delivered_ns) if self.delivered_ns is not None else None,
            "principal_id": self.principal_id,
            "auto_reply_sent": bool(self.auto_reply_sent),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CommsMessage":
        deliv = raw.get("delivered_ns")
        return cls(
            msg_id=str(raw["msg_id"]),
            ship_id=str(raw["ship_id"]),
            sender_id=str(raw["sender_id"]),
            target_id=str(raw["target_id"]),
            kind=str(raw.get("kind", "HAIL")),
            body=str(raw.get("body", "")),
            sent_epoch_ns=int(raw["sent_epoch_ns"]),
            deliver_epoch_ns=int(raw["deliver_epoch_ns"]),
            distance_m=float(raw.get("distance_m", 0.0)),
            one_way_delay_s=float(raw.get("one_way_delay_s", 0.0)),
            status=str(raw.get("status", "QUEUED_IN_TRANSIT")),
            delivered_ns=int(deliv) if deliv is not None else None,
            principal_id=str(raw.get("principal_id", "")),
            auto_reply_sent=bool(raw.get("auto_reply_sent", False)),
        )


class CommsRelayService:
    """In-world Sol light-time dispatch ledger with strict FoW target isolation & persistent replay."""

    def __init__(
        self,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        auth: Any | None = None,
        *,
        universe_id: str = "",
        max_history: int = 512,
        on_comms_mutated: Callable[[str], None] | None = None,
    ) -> None:
        self.catalogue = catalogue
        self.scheduler = scheduler
        self.auth = auth
        self.universe_id = str(universe_id)
        self.max_history = int(max_history)
        self.on_comms_mutated = on_comms_mutated
        self.civilian_watch = None
        self.messages: list[CommsMessage] = []
        self.hails: list[InteractiveHail] = []
        self.black_boxes: dict[str, BlackBoxRecord] = {}
        self._proximity_hailed_pairs: set[tuple[str, str]] = set()
        self._reply_receipts: dict[tuple[str, str], dict[str, Any]] = {}

    def _entity_pos_sol(self, entity_id: str, epoch_ns: int) -> tuple[float, float, float] | None:
        if entity_id in self.scheduler.nodes:
            node = self.scheduler.nodes[entity_id]
            sv = StateVector(node.frame_id, int(node.epoch_ns), node.position_m, node.velocity_mps)
            return self.catalogue.frames.transform(sv, SOL_ICRF).position_m
        if entity_id in self.catalogue.stations:
            st = self.catalogue.stations[entity_id]
            if not st.public_visible:
                return None
            sv = self.catalogue.station_state_bci(entity_id, int(epoch_ns))
            return self.catalogue.frames.transform(sv, SOL_ICRF).position_m
        if entity_id in self.catalogue.bodies:
            return self.catalogue.body_state_sol(entity_id, int(epoch_ns)).position_m
        return None

    def _target_visible(self, principal_id: str | None, target_id: str) -> bool:
        if target_id in self.catalogue.stations:
            return bool(self.catalogue.stations[target_id].public_visible)
        if target_id in self.catalogue.bodies:
            return True
        if target_id in self.scheduler.nodes:
            if self.auth is None or not principal_id:
                return False
            return bool(self.auth.can_view_ship(principal_id, target_id))
        return False

    def light_delay_between(
        self,
        source_id: str,
        target_id: str,
        epoch_ns: int,
    ) -> tuple[float, float] | None:
        """Compute physical (distance_m, one_way_light_delay_s) in SOL_ICRF between two endpoints."""
        r_a = self._entity_pos_sol(str(source_id), int(epoch_ns))
        r_b = self._entity_pos_sol(str(target_id), int(epoch_ns))
        if r_a is None or r_b is None:
            return None
        dist = norm(sub(r_a, r_b))
        return dist, light_delay_seconds(dist)

    def send_message(
        self,
        *,
        ship_id: str,
        principal_id: str,
        target_id: str,
        body: str,
        kind: str = "HAIL",
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "not_visible"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed"}
        tgt = str(target_id or "").strip()
        if not tgt or not self._target_visible(principal_id, tgt):
            return {"ok": False, "reason": "target_not_visible"}
        text = str(body or "").strip()
        if not text or len(text) > 512:
            return {"ok": False, "reason": "invalid_comms_body"}
        k_up = str(kind or "HAIL").upper()
        if k_up not in ("HAIL", "DISPATCH", "TELEMETRY_PING"):
            k_up = "HAIL"

        now_ns = int(node.epoch_ns)
        ld = self.light_delay_between(str(ship_id), tgt, now_ns)
        if ld is None:
            return {"ok": False, "reason": "target_not_visible"}
        dist_m, delay_s = ld
        delay_ns = light_delay_ns(dist_m)
        deliver_ns = now_ns + delay_ns
        msg = CommsMessage(
            msg_id=f"msg_{uuid.uuid4().hex[:10]}",
            ship_id=str(ship_id),
            sender_id=str(ship_id),
            target_id=tgt,
            kind=k_up,
            body=text,
            sent_epoch_ns=now_ns,
            deliver_epoch_ns=deliver_ns,
            distance_m=dist_m,
            one_way_delay_s=delay_s,
            status="DELIVERED" if delay_ns == 0 else "QUEUED_IN_TRANSIT",
            delivered_ns=now_ns if delay_ns == 0 else None,
            principal_id=str(principal_id),
        )
        self.messages.append(msg)
        if msg.status == "DELIVERED" and tgt in self.catalogue.stations:
            self._queue_station_reply(msg, now_ns)
        self._trim()
        if self.on_comms_mutated is not None:
            self.on_comms_mutated(str(ship_id))
        return {"ok": True, "message": msg.to_dict()}

    def _queue_station_reply(self, orig: CommsMessage, epoch_ns: int) -> None:
        if orig.auto_reply_sent or orig.target_id not in self.catalogue.stations:
            return
        orig.auto_reply_sent = True
        ld = self.light_delay_between(orig.target_id, orig.ship_id, epoch_ns)
        if ld is None:
            dist_m, delay_s = orig.distance_m, orig.one_way_delay_s
        else:
            dist_m, delay_s = ld
        delay_ns = light_delay_ns(dist_m)
        reply = CommsMessage(
            msg_id=f"msg_{uuid.uuid4().hex[:10]}",
            ship_id=orig.ship_id,
            sender_id=orig.target_id,
            target_id=orig.ship_id,
            kind="REPLY",
            body=f"{self.catalogue.stations[orig.target_id].name} ACK (1-way LT {delay_s:.2f} s)",
            sent_epoch_ns=epoch_ns,
            deliver_epoch_ns=epoch_ns + delay_ns,
            distance_m=dist_m,
            one_way_delay_s=delay_s,
            status="DELIVERED" if delay_ns == 0 else "QUEUED_IN_TRANSIT",
            delivered_ns=epoch_ns if delay_ns == 0 else None,
            principal_id="station_relay",
            auto_reply_sent=True,
        )
        self.messages.append(reply)

    def queue_interactive_hail(
        self,
        *,
        ship_id: str,
        sender: str,
        text: str,
        choices: list[dict[str, Any]],
        now_ns: int,
        faction_id: str = "ceres_combine",
        encounter_kind: str = "DIRECTOR_CUSTOM",
        timeout_s: float = DEFAULT_HAIL_TIMEOUT_S,
        respect_light_delay: bool = False,
        light_source_id: str | None = None,
        source_entity_id: str | None = None,
        principal_id: str = "system",
        metadata: dict[str, Any] | None = None,
        notify: bool = True,
        hail_id: str | None = None,
    ) -> dict[str, Any]:
        """Queue or activate an authoritative PU interactive radio hail (PU-31, ADR-119)."""
        sid = str(ship_id or "").strip()
        node = self.scheduler.nodes.get(sid)
        if node is None:
            return {"ok": False, "reason": "not_visible"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed"}
        clean_text = str(text or "").strip()[:480]
        if not clean_text:
            return {"ok": False, "reason": "invalid_hail_text"}
        clean_choices: list[dict[str, Any]] = []
        for idx, ch in enumerate((choices or [])[:6]):
            if isinstance(ch, dict) and str(ch.get("label") or "").strip():
                cid = str(ch.get("id") or f"choice_{idx + 1}").strip()
                clean_choices.append({**dict(ch), "id": cid, "label": str(ch["label"]).strip()})
        if not clean_choices:
            clean_choices = [{"id": "ack", "label": "Acknowledge"}]

        t_now = int(now_ns)
        dist_m, delay_s, delay_ns = 0.0, 0.0, 0
        if respect_light_delay and light_source_id:
            ld = self.light_delay_between(str(light_source_id), sid, t_now)
            if ld is not None:
                dist_m, delay_s = ld
                delay_ns = light_delay_ns(dist_m)
        t_out = max(15.0, min(3600.0, float(timeout_s)))
        deliver_ns = t_now + delay_ns
        expires_ns = deliver_ns + int(round(t_out * NS_PER_SECOND))
        hail = InteractiveHail(
            hail_id=hail_id or f"hail_{uuid.uuid4().hex[:10]}",
            ship_id=sid,
            sender=str(sender or "SECTOR COMMS").strip()[:80],
            faction_id=str(faction_id or "ceres_combine").strip().lower(),
            encounter_kind=str(encounter_kind or "DIRECTOR_CUSTOM").strip().upper(),
            text=clean_text,
            choices=clean_choices,
            sent_epoch_ns=t_now,
            deliver_epoch_ns=deliver_ns,
            expires_epoch_ns=expires_ns,
            timeout_s=t_out,
            distance_m=dist_m,
            one_way_delay_s=delay_s,
            status="ACTIVE" if delay_ns == 0 else "QUEUED_IN_TRANSIT",
            source_entity_id=str(source_entity_id) if source_entity_id else None,
            principal_id=str(principal_id or "system"),
            metadata=dict(metadata or {}),
        )
        self.hails.append(hail)
        self._trim()
        if notify and self.on_comms_mutated is not None:
            self.on_comms_mutated(sid)
        return {"ok": True, "hail": hail.to_public_dict(t_now)}

    def trigger_pirate_toll_if_needed(self, raider_id: str, player_ship_id: str, now_ns: int) -> dict[str, Any] | None:
        """Auto-trigger one wideband Pallas Syndicate transit-toll hail when a raider closes within range (PU-31)."""
        key = (str(raider_id), str(player_ship_id))
        if key in self._proximity_hailed_pairs:
            return None
        # Do not stack over an already-active hail on the same ship
        if any(h.ship_id == str(player_ship_id) and h.status == "ACTIVE" for h in self.hails):
            return None
        self._proximity_hailed_pairs.add(key)
        return self.queue_interactive_hail(
            ship_id=str(player_ship_id),
            sender="Pallas Syndicate Raider",
            text="Cut drive and remit 250 Cr transit toll for safe passage, or prepare to take fire.",
            faction_id="pallas_syndicate",
            encounter_kind="PIRATE_TOLL",
            timeout_s=180.0,
            respect_light_delay=False,
            source_entity_id=str(raider_id),
            principal_id="syndicate_comms",
            now_ns=int(now_ns),
            choices=[
                {
                    "id": "pay_toll",
                    "label": "Pay 250 Cr Toll — Stand Down",
                    "toll_minor": PIRATE_TOLL_MINOR,
                    "stand_down_source": True,
                    "faction_id": "coalition_navy",
                    "standing_delta": -2,
                    "outcome_text": "250 Cr transit toll transferred. Raider stood down and cleared firing solution.",
                },
                {
                    "id": "bluff_coalition",
                    "label": "Broadcast Coalition Navy IFF — Stand Down",
                    "require_iff": "COALITION",
                    "stand_down_source": True,
                    "faction_id": "coalition_navy",
                    "standing_delta": 3,
                    "fail_standing_delta": 0,
                    "outcome_text": "Coalition Navy transponder authenticated — raider broke off pursuit (+3 Coalition Navy).",
                    "fail_text": "Bluff failed — ship IFF is not set to COALITION! Raider remains hostile.",
                },
                {
                    "id": "defy",
                    "label": "Refuse Demand — Weapons Free",
                    "faction_id": "ceres_combine",
                    "standing_delta": 2,
                    "outcome_text": "Demand rejected. Raider remains hostile (+2 Ceres Combine lane defense).",
                },
                {
                    "id": "run_cold_slip",
                    "label": "Cut Drive & Drift Cold Past Raider",
                    "require_cold": True,
                    "stand_down_source": True,
                    "faction_id": "ceres_combine",
                    "standing_delta": 2,
                    "outcome_text": "Running cold — raider lost your thermal signature and drifted off (+2 Ceres Combine).",
                    "fail_text": "Signature hot! Cut main drive and retract radiators before trying to slip cold. Raider remains hostile.",
                },
            ],
        )

    def trigger_encounter(
        self,
        *,
        ship_id: str,
        encounter_kind: str,
        now_ns: int,
        station_id: str | None = None,
        source_entity_id: str | None = None,
        respect_light_delay: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Spawn a structured PU orbital encounter hail (CUSTOMS_INSPECTION | DISTRESS_BEACON | PIRATE_TOLL)."""
        ek = str(encounter_kind or "").strip().upper()
        if ek == "PIRATE_TOLL":
            return self.queue_interactive_hail(
                ship_id=ship_id,
                sender="Pallas Syndicate Raider",
                text="Cut drive and remit 250 Cr transit toll for safe passage, or prepare to take fire.",
                faction_id="pallas_syndicate",
                encounter_kind="PIRATE_TOLL",
                timeout_s=180.0,
                respect_light_delay=respect_light_delay,
                light_source_id=source_entity_id,
                source_entity_id=source_entity_id,
                now_ns=now_ns,
                metadata=metadata,
                choices=[
                    {
                        "id": "pay_toll",
                        "label": "Pay 250 Cr Toll — Stand Down",
                        "toll_minor": PIRATE_TOLL_MINOR,
                        "stand_down_source": True,
                        "faction_id": "coalition_navy",
                        "standing_delta": -2,
                        "outcome_text": "250 Cr transit toll transferred. Raider stood down.",
                    },
                    {
                        "id": "bluff_coalition",
                        "label": "Broadcast Coalition Navy IFF — Stand Down",
                        "require_iff": "COALITION",
                        "stand_down_source": True,
                        "faction_id": "coalition_navy",
                        "standing_delta": 3,
                        "outcome_text": "Coalition Navy transponder authenticated — raider broke off (+3 Coalition Navy).",
                        "fail_text": "Bluff failed — ship IFF is not set to COALITION! Raider remains hostile.",
                    },
                    {
                        "id": "defy",
                        "label": "Refuse Demand — Weapons Free",
                        "faction_id": "ceres_combine",
                        "standing_delta": 2,
                        "outcome_text": "Demand rejected. Raider remains hostile (+2 Ceres Combine).",
                    },
                    {
                        "id": "run_cold_slip",
                        "label": "Cut Drive & Drift Cold Past Raider",
                        "require_cold": True,
                        "stand_down_source": True,
                        "faction_id": "ceres_combine",
                        "standing_delta": 2,
                        "outcome_text": "Running cold — raider lost your thermal signature and drifted off (+2 Ceres Combine).",
                        "fail_text": "Signature hot! Cut main drive and retract radiators before trying to slip cold. Raider remains hostile.",
                    },
                ],
            )
        if ek == "CUSTOMS_INSPECTION":
            from .trade import DRYDOCK_FACTION_NAMES, station_faction_id

            st_id = str(station_id or "ceres_low_depot")
            fid = station_faction_id(st_id, self.catalogue)
            fname = DRYDOCK_FACTION_NAMES.get(fid, "Port Control")
            return self.queue_interactive_hail(
                ship_id=ship_id,
                sender=f"{fname} Customs Patrol",
                text="Vessel running restricted transponder in station approach corridor. Transmit manifest & charter IFF.",
                faction_id=fid,
                encounter_kind="CUSTOMS_INSPECTION",
                timeout_s=180.0,
                respect_light_delay=respect_light_delay,
                light_source_id=st_id,
                source_entity_id=source_entity_id,
                now_ns=now_ns,
                metadata=metadata,
                choices=[
                    {
                        "id": "comply",
                        "label": "Transmit Cargo Manifest & Hold Course",
                        "faction_id": fid,
                        "standing_delta": 2,
                        "outcome_text": f"Manifest cleared by {fname} Customs (+2 standing).",
                    },
                    {
                        "id": "assert_charter",
                        "label": "Assert Coalition Priority Charter (COALITION IFF)",
                        "require_iff": "COALITION",
                        "faction_id": fid,
                        "standing_delta": 4,
                        "fail_standing_delta": -2,
                        "outcome_text": f"Coalition Charter verified — priority lane granted (+4 {fname}).",
                        "fail_text": f"Charter mismatch — IFF not broadcasting COALITION (-2 {fname}).",
                    },
                    {
                        "id": "evade",
                        "label": "Maintain Radio Silence",
                        "faction_id": fid,
                        "standing_delta": -3,
                        "heat_delta": 15,
                        "outcome_text": f"Customs logged transponder violation (-3 {fname}, +15 heat).",
                    },
                    {
                        "id": "evade_cold",
                        "label": "Run Cold — Slip Past Patrol (Radiators Retracted + Drive Cut)",
                        "require_cold": True,
                        "faction_id": fid,
                        "standing_delta": 0,
                        "fail_standing_delta": -2,
                        "fail_heat_delta": 25,
                        "fail_fine_minor": 15_000,
                        "outcome_text": f"Thermal signature minimal — slipped past {fname} patrol cleanly with zero heat.",
                        "fail_text": f"Drive plume detected by {fname} Customs! +25 heat, -2 standing, 150 Cr fine assessed.",
                    },
                ],
            )
        if ek == "DISTRESS_BEACON":
            return self.queue_interactive_hail(
                ship_id=ship_id,
                sender="Belt Freighter Distress Beacon",
                text="Mayday wideband — main drive thermal trip and venting reserves. Requesting tug or umbilical fuel assist.",
                faction_id="tycho_union",
                encounter_kind="DISTRESS_BEACON",
                timeout_s=240.0,
                respect_light_delay=respect_light_delay,
                light_source_id=station_id,
                source_entity_id=source_entity_id,
                now_ns=now_ns,
                metadata=metadata,
                choices=[
                    {
                        "id": "ack_rescue",
                        "label": "Acknowledge Mayday — Plot Rescue Vector",
                        "faction_id": "tycho_union",
                        "standing_delta": 3,
                        "pin_distress": True,
                        "outcome_text": "Distress acknowledged — rescue coordinates logged (+3 Belt Yard Union).",
                    },
                    {
                        "id": "relay_patrol",
                        "label": "Relay Beacon Telemetry to Station Control",
                        "faction_id": "ceres_combine",
                        "standing_delta": 1,
                        "outcome_text": "Mayday relayed to sector traffic control (+1 Ceres Combine).",
                    },
                    {
                        "id": "ignore",
                        "label": "Log Signal & Continue Transit",
                        "faction_id": "tycho_union",
                        "standing_delta": 0,
                        "outcome_text": "Distress signal logged in comms history.",
                    },
                    {
                        "id": "trap_scan",
                        "label": "Active Ladar Sweep — Check for Syndicate Bait",
                        "trap_scan": True,
                        "faction_id": "coalition_navy",
                        "outcome_text": "Active ladar sweep complete.",
                    },
                    {
                        "id": "salvage_vulture",
                        "label": "Strip Unclaimed Wreckage (+250 Cr, +25 Sector Heat)",
                        "payout_minor": 25_000,
                        "heat_delta": 25,
                        "heat_factions": ["ceres_combine", "tycho_union"],
                        "faction_id": "ceres_combine",
                        "outcome_text": "Salvage stripped (+250 Cr credited). Sector patrols logged +25 heat.",
                    },
                ],
            )
        return {"ok": False, "reason": f"unknown_encounter_kind:{ek}"}

    def cancel_hails_from_source(self, source_entity_id: str, now_ns: int, reason: str = "sender_destroyed") -> int:
        """Close any queued/active hails originating from a destroyed ship (PU-31)."""
        src = str(source_entity_id or "")
        if not src:
            return 0
        closed = 0
        for h in self.hails:
            if h.source_entity_id == src and h.status in ("QUEUED_IN_TRANSIT", "ACTIVE"):
                h.status = "EXPIRED"
                h.resolved_ns = int(now_ns)
                h.outcome_note = f"Signal lost ({reason})."
                closed += 1
        return closed

    def active_hail_for_ship(self, ship_id: str, *, account_id: str | None = None) -> InteractiveHail | None:
        sid = str(ship_id)
        active = [
            h for h in reversed(self.hails)
            if h.ship_id == sid and h.status == "ACTIVE"
            and (not h.metadata.get("private_offer") or h.principal_id == account_id)
        ]
        # Optional reports yield to the regular hails if traffic changes after the offer.
        return next((h for h in active if not h.metadata.get("private_offer")), active[0] if active else None)

    def reply_to_hail(
        self,
        *,
        ship_id: str,
        hail_id: str | None,
        choice_id: str,
        principal_id: str,
        session: str,
        now_ns: int,
        trade: Any | None = None,
        combat: Any | None = None,
        runtime: Any | None = None,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        """Resolve an active interactive hail with authoritative IFF, zero-sum toll, truce, and standing effects."""
        sid = str(ship_id or "").strip()
        node = self.scheduler.nodes.get(sid)
        if node is None:
            return {"ok": False, "reason": "not_visible", "http_status": 404}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed", "http_status": 409}

        cid_k = str(command_id or "").strip()
        if cid_k:
            cached = self._reply_receipts.get((str(principal_id), cid_k))
            if cached is not None:
                return deepcopy(cached)

        rec = runtime.registry.get(sid) if runtime is not None else None
        actor = getattr(rec, "actor", None) if rec is not None else None
        if actor is not None and hasattr(actor, "pilot"):
            cmd_owner = actor.pilot.seats.get("command")
            if cmd_owner is not None and str(cmd_owner) != str(session):
                return {"ok": False, "reason": "occupied", "seat": "command", "http_status": 409}

        target_hail: InteractiveHail | None = None
        req_hid = str(hail_id or "").strip()
        raw_ch = str(choice_id or "").strip()
        if cid_k:
            for h in self.hails:
                if h.ship_id != sid or h.principal_id != principal_id or not h.metadata.get("private_offer"):
                    continue
                receipt = h.metadata.get("reply_receipt")
                if receipt and receipt["command_id"] == cid_k:
                    if (req_hid and req_hid != h.hail_id) or raw_ch.lower() != receipt["choice"]:
                        return {"ok": False, "reason": "command_id_conflict", "http_status": 409}
                    return {**deepcopy(receipt["response"]), "replayed": True}
        if req_hid:
            for h in self.hails:
                if h.ship_id == sid and h.hail_id == req_hid:
                    target_hail = h
                    break
            if target_hail is None:
                return {"ok": False, "reason": "unknown_hail", "http_status": 404}
            if target_hail.metadata.get("private_offer") and target_hail.principal_id != principal_id:
                return {"ok": False, "reason": "unknown_hail", "http_status": 404}
            if target_hail.status != "ACTIVE":
                return {"ok": False, "reason": f"hail_not_active:{target_hail.status.lower()}", "http_status": 409}
        else:
            target_hail = self.active_hail_for_ship(sid, account_id=principal_id)
            if target_hail is None:
                return {"ok": False, "reason": "no_active_hail", "http_status": 404}
        is_private_offer = bool(target_hail.metadata.get("private_offer"))
        if is_private_offer:
            if self.civilian_watch is None or target_hail.principal_id != getattr(rec, "owner_account_id", None):
                return {"ok": False, "reason": "unknown_hail", "http_status": 404}
            reason = self.civilian_watch.guard_watch_reply(target_hail, int(now_ns))
            if reason:
                return {"ok": False, "reason": reason, "http_status": 409}

        chosen: dict[str, Any] | None = None
        if raw_ch.isdigit():
            idx = int(raw_ch) - 1
            if 0 <= idx < len(target_hail.choices):
                chosen = target_hail.choices[idx]
        if chosen is None:
            for c in target_hail.choices:
                if str(c.get("id", "")).lower() == raw_ch.lower():
                    chosen = c
                    break
        if chosen is None:
            return {"ok": False, "reason": "invalid_choice", "http_status": 400}

        # Check IFF bluff/charter gate & physics-grounded running-cold stealth gate (F-03)
        from .stealth_and_consequences import compute_ship_stealth_profile

        req_iff = str(chosen.get("require_iff") or "").strip().upper()
        actual_iff = str(getattr(actor, "iff_mode", "COALITION") if actor is not None else "COALITION").upper()
        iff_matched = (not req_iff) or (actual_iff == req_iff)
        req_cold = bool(chosen.get("require_cold", False))
        stealth_prof = compute_ship_stealth_profile(node, actor) if req_cold else None
        cold_matched = (not req_cold) or bool(stealth_prof and stealth_prof["running_cold"])
        gate_passed = iff_matched and cold_matched
        iff_matched = gate_passed

        heat_applied = 0
        s_delta = int(chosen.get("standing_delta", 0) or 0) if gate_passed else int(chosen.get("fail_standing_delta", 0) or 0)
        s_faction = str(chosen.get("faction_id") or target_hail.faction_id or "ceres_combine").strip().lower()
        trap_outcome_override = ""
        if bool(chosen.get("trap_scan", False)):
            if bool(target_hail.metadata.get("is_ambush_bait", False)):
                s_faction = "coalition_navy"
                s_delta = 3
                trap_outcome_override = "Syndicate decoy exposed! Ambush avoided (+3 Coalition Navy)."
            else:
                s_faction = "tycho_union"
                s_delta = 2
                trap_outcome_override = "Genuine distress transponder verified — survivor beacon confirmed (+2 Belt Yard Union)."

        payout_cr = 0.0
        payout_minor = int(chosen.get("payout_minor", 0) or 0) if gate_passed else 0
        if payout_minor > 0 and str(chosen.get("id", "")) == "salvage_vulture":
            # Prevent zero-travel docked salvage farming: enforce 6h per-account fence cooldown and hostile-port block (A6).
            salvage_cooldown_ns = 6 * 3600 * NS_PER_SECOND
            recent_vulture = any(
                h.status == "RESOLVED"
                and h.resolved_choice_id == "salvage_vulture"
                and h.resolved_ns is not None
                and (int(now_ns) - int(h.resolved_ns)) < salvage_cooldown_ns
                and (h.principal_id == str(principal_id) or h.ship_id == sid)
                for h in self.hails
                if h.hail_id != target_hail.hail_id
            )
            hostile_fence = (
                trade is not None
                and hasattr(trade, "get_faction_heat")
                and int(trade.get_faction_heat(str(principal_id), "ceres_combine")) >= 60
            )
            if recent_vulture or hostile_fence:
                payout_minor = 0
                trap_outcome_override = (
                    "Salvage fence denied payout — patrols are already watching your transponder after recent claims."
                )
        if payout_minor > 0 and trade is not None and hasattr(trade, "_transfer_money"):
            src_wid = "wallet_treasury_sol" if "wallet_treasury_sol" in trade.wallets else ""
            if not src_wid:
                best_bal = -1
                for wid, w in sorted(trade.wallets.items()):
                    if str(wid).startswith("wallet_station_") and int(w.get("balance_minor", 0)) > best_bal:
                        best_bal = int(w.get("balance_minor", 0))
                        src_wid = str(wid)
            if src_wid:
                avail = max(0, int(trade.wallets[src_wid].get("balance_minor", 0)) - 10_000)
                amt_p = min(payout_minor, avail)
                if amt_p > 0:
                    dst_wid = trade.account_wallet_id(str(principal_id))
                    trade.ensure_wallet(dst_wid, owner_account_id=str(principal_id))
                    ok_p, _ = trade._transfer_money(
                        debit_wallet_id=src_wid,
                        credit_wallet_id=dst_wid,
                        amount_minor=amt_p,
                        settlement_ref=f"hail_payout:{trade.universe_id}:{target_hail.hail_id}:{principal_id}",
                        reason=f"hail_salvage:{target_hail.hail_id}",
                        epoch_ns=int(now_ns),
                    )
                    if ok_p:
                        payout_cr = round(amt_p / 100.0, 2)
                        trade._dirty_sql = True

        fine_paid_cr = 0.0
        fail_fine_minor = int(chosen.get("fail_fine_minor", 0) or 0) if not gate_passed else 0
        if fail_fine_minor > 0 and trade is not None and hasattr(trade, "charge_toll_minor"):
            f_res = trade.charge_toll_minor(
                account_id=str(principal_id),
                amount_minor=fail_fine_minor,
                reason=f"customs_fine:{target_hail.hail_id}",
                epoch_ns=int(now_ns),
                ship_id=sid,
                counterparty=target_hail.sender,
            )
            if f_res.get("ok"):
                fine_paid_cr = float(f_res.get("amount_cr", 0.0))

        heat_delta = int(chosen.get("heat_delta", 0) or 0) if gate_passed else int(chosen.get("fail_heat_delta", 0) or 0)
        if heat_delta > 0 and trade is not None:
            unlocks_fn = getattr(trade, "account_unlocks_fn", None)
            if unlocks_fn is not None and "unlock_shadow_manifest" in set(unlocks_fn(str(principal_id)) or []):
                heat_delta = max(0, heat_delta - 10)
        if heat_delta != 0 and trade is not None and hasattr(trade, "adjust_faction_heat"):
            hf_list = chosen.get("heat_factions") or [s_faction]
            for hf in hf_list:
                heat_applied = trade.adjust_faction_heat(str(principal_id), str(hf), heat_delta)

        toll_minor = int(chosen.get("toll_minor", 0) or 0)
        toll_res: dict[str, Any] | None = None
        if iff_matched and toll_minor > 0:
            if trade is None or not hasattr(trade, "charge_toll_minor"):
                return {"ok": False, "reason": "trade_unavailable", "http_status": 503}
            toll_res = trade.charge_toll_minor(
                account_id=str(principal_id),
                amount_minor=toll_minor,
                reason=f"hail_toll:{target_hail.hail_id}",
                epoch_ns=int(now_ns),
                ship_id=sid,
                counterparty=target_hail.sender,
            )
            if not toll_res.get("ok"):
                return {**toll_res, "http_status": 400}

        stand_down_applied = False
        if iff_matched and bool(chosen.get("stand_down_source", False)) and target_hail.source_entity_id and combat is not None:
            if hasattr(combat, "add_truce_pair"):
                combat.add_truce_pair(target_hail.source_entity_id, sid)
                stand_down_applied = True

        # s_delta/s_faction already computed above with trap_scan/cold/IFF gates
        new_standing_pts: int | None = None
        if s_delta != 0 and trade is not None and hasattr(trade, "award_standing"):
            from .trade import DRYDOCK_FACTIONS

            if s_faction in DRYDOCK_FACTIONS:
                new_standing_pts = trade.award_standing(str(principal_id), s_faction, s_delta)

        pinned_id: str | None = None
        if iff_matched and bool(chosen.get("pin_distress", False)) and combat is not None and hasattr(combat, "handle_cic_pin"):
            bpos = target_hail.metadata.get("broadcast_rel_m")
            if isinstance(bpos, (list, tuple)) and len(bpos) == 3:
                pres = combat.handle_cic_pin(
                    sid,
                    {
                        "action": "add",
                        "kind": "RENDEZVOUS",
                        "label": f"SOS:{target_hail.sender[:12]}",
                        "position_m": list(bpos),
                    },
                    principal_id=str(principal_id),
                    session=str(session),
                    now_ns=int(now_ns),
                    auth=self.auth,
                )
                if pres.get("ok") and isinstance(pres.get("pin"), dict):
                    pinned_id = str(pres["pin"].get("id", "")) or None

        outcome = trap_outcome_override or (
            str(chosen.get("outcome_text") or f"Replied: {chosen.get('label', chosen['id'])}.")
            if iff_matched
            else str(chosen.get("fail_text") or f"IFF verification failed (required {req_iff}, ship set to {actual_iff}).")
        )
        target_hail.status = "RESOLVED"
        target_hail.resolved_choice_id = str(chosen["id"])
        target_hail.resolved_choice_label = str(chosen.get("label", chosen["id"]))
        target_hail.outcome_note = outcome
        target_hail.resolved_ns = int(now_ns)

        if is_private_offer:
            self.civilian_watch.record_watch_reply(target_hail)
            outcome = target_hail.outcome_note
        out: dict[str, Any] = {
            "ok": True,
            "reason": "hail_resolved" if iff_matched else "hail_bluff_failed",
            "hail_id": target_hail.hail_id,
            "choice_id": str(chosen["id"]),
            "iff_matched": bool(iff_matched),
            "stand_down_applied": bool(stand_down_applied),
            "standing_faction": s_faction if s_delta != 0 else None,
            "standing_delta": s_delta,
            "standing_points": new_standing_pts,
            "toll_paid_cr": toll_res["amount_cr"] if toll_res else 0.0,
            "fine_paid_cr": fine_paid_cr,
            "payout_cr": payout_cr,
            "heat_delta": heat_delta,
            "heat_level": heat_applied,
            "cold_matched": bool(cold_matched),
            "pinned_id": pinned_id,
            "outcome_note": outcome,
            "hail": target_hail.to_public_dict(int(now_ns)),
        }
        if is_private_offer:
            out["private_offer"] = True
            if cid_k:
                target_hail.metadata["reply_receipt"] = {
                    "command_id": cid_k, "choice": raw_ch.lower(), "response": deepcopy(out),
                }
        if self.on_comms_mutated is not None:
            self.on_comms_mutated(sid)
        if cid_k and not is_private_offer:
            self._reply_receipts[(str(principal_id), cid_k)] = deepcopy(out)
            if len(self._reply_receipts) > 256:
                self._reply_receipts.pop(next(iter(self._reply_receipts)))
        return out

    def has_unclaimed_rescue_recorder(self, wreck: Any) -> bool:
        return bool(wreck.manifest.get("crisis_id") and f"bbox_{wreck.entity_id}" not in self.black_boxes)

    def record_black_box(
        self,
        *,
        wreck_id: str,
        title: str,
        summary: str,
        method: str,
        faction_id: str,
        ship_id: str,
        account_id: str,
        epoch_ns: int,
    ) -> BlackBoxRecord:
        """Idempotently log a recovered wreck flight-recorder black box (PU-31)."""
        wid = str(wreck_id or "").strip()
        bid = f"bbox_{wid}"
        if bid in self.black_boxes:
            return self.black_boxes[bid]
        rec = BlackBoxRecord(
            box_id=bid,
            wreck_id=wid,
            title=str(title or f"Flight Recorder · {wid}")[:96],
            summary=str(summary or "Recovered transponder telemetry & incident log.")[:260],
            method=str(method or "salvage").lower(),
            faction_id=str(faction_id or "ceres_combine").lower(),
            recovered_epoch_ns=int(epoch_ns),
            recovered_by_ship_id=str(ship_id),
            recovered_by_account_id=str(account_id),
            decoded=False,
        )
        self.black_boxes[bid] = rec
        if self.on_comms_mutated is not None:
            self.on_comms_mutated(str(ship_id))
        return rec

    def decode_black_box(
        self,
        *,
        ship_id: str,
        box_id: str,
        principal_id: str,
        now_ns: int,
        trade: Any | None = None,
    ) -> dict[str, Any]:
        """Decode & transmit a recovered wreck black box while docked at a public station for +2 standing (PU-31)."""
        sid = str(ship_id or "").strip()
        node = self.scheduler.nodes.get(sid)
        if node is None:
            return {"ok": False, "reason": "not_visible", "http_status": 404}
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return {"ok": False, "reason": "ship_must_be_docked", "http_status": 409}
        bid = str(box_id or "").strip()
        bb = self.black_boxes.get(bid)
        if bb is None or bb.recovered_by_account_id != principal_id:
            return {"ok": False, "reason": "unknown_black_box", "http_status": 404}
        if bb.decoded:
            return {"ok": False, "reason": "already_decoded", "box_id": bid, "http_status": 409}
        if trade is None or not hasattr(trade, "award_standing"):
            return {"ok": False, "reason": "trade_unavailable", "http_status": 503}

        from .trade import DRYDOCK_FACTION_NAMES, station_faction_id

        st_id = str(node.docked_station_id)
        fid = station_faction_id(st_id, self.catalogue)
        new_pts = trade.award_standing(str(principal_id), fid, BLACK_BOX_DECODE_STANDING)
        bb.decoded = True
        bb.decoded_station_id = st_id
        bb.decoded_ns = int(now_ns)
        return {
            "ok": True,
            "reason": "black_box_decoded",
            "box_id": bid,
            "wreck_id": bb.wreck_id,
            "station_id": st_id,
            "faction_id": fid,
            "faction_name": DRYDOCK_FACTION_NAMES.get(fid, fid),
            "standing_delta": BLACK_BOX_DECODE_STANDING,
            "standing_points": int(new_pts),
            "black_box": bb.to_dict(),
        }

    def comms_deck_for_ship(
        self,
        ship_id: str,
        *,
        now_ns: int,
        account_id: str | None = None,
        trade: Any | None = None,
    ) -> dict[str, Any]:
        """Pure read-only compact Comms Deck projection for Bridge View, Godot F2, ShipOS & Web /universe."""
        sid = str(ship_id)
        node = self.scheduler.nodes.get(sid)
        is_docked = bool(node is not None and node.fidelity == "DOCKED" and node.docked_station_id)
        ah = self.active_hail_for_ship(sid, account_id=account_id)
        ship_hails = [
            h for h in self.hails if h.ship_id == sid and h.status != "QUEUED_IN_TRANSIT"
            and (not h.metadata.get("private_offer") or h.principal_id == account_id)
        ]
        hist = {h.hail_id: h.to_history_dict() for h in ship_hails}
        if self.civilian_watch and account_id:
            for row in self.civilian_watch.history_for_ship(account_id, sid):
                hist.setdefault(row["id"], row)
        recent = sorted(hist.values(), key=lambda row: row["tick"])[-8:]
        ship_boxes = [b for b in self.black_boxes.values()
                      if b.recovered_by_ship_id == sid or b.recovered_by_account_id == account_id]
        boxes = [
            {**b.to_dict(), "can_decode": is_docked and not b.decoded and b.recovered_by_account_id == account_id}
            for b in sorted(ship_boxes, key=lambda x: x.recovered_epoch_ns)[-12:]
        ]
        rep = {"tycho_union": 0, "ceres_combine": 0, "pallas_syndicate": 0, "coalition_navy": 0}
        if trade is not None and account_id and hasattr(trade, "get_account_standing"):
            st_map = trade.get_account_standing(str(account_id))
            for fk in ("tycho_union", "ceres_combine", "coalition_navy"):
                if fk in st_map:
                    rep[fk] = int(st_map[fk].get("points", 0))
        watch_note = self.civilian_watch.watch_summary(account_id, sid) if self.civilian_watch and account_id else ""
        return {
            "active_hail": ah.to_public_dict(int(now_ns)) if ah is not None else None,
            "comms_history": recent,
            "black_boxes": boxes,
            "reputation": rep,
            "can_decode_docked": any(b["can_decode"] for b in boxes),
            "narrative_briefing": (
                watch_note or (f"Persistent Sol Comms Guard · {len(boxes)} Black Box(es) recovered"
                               if boxes else "Persistent Sol Comms Guard · Monitoring Wideband & Distress Channels")
            ),
            "civilian_watch": watch_note,
        }

    def advance_to(self, target_epoch_ns: int) -> list[dict[str, Any]]:
        """Deliver queued in-world light-time messages/hails and expire timed-out hails (O(1) when quiet)."""
        t_ns = int(target_epoch_ns)
        events: list[dict[str, Any]] = []
        if not self.messages and not self.hails:
            return events

        # 1. Deliver queued light-delayed messages
        pending = sorted(
            (m for m in self.messages if m.status == "QUEUED_IN_TRANSIT" and m.deliver_epoch_ns <= t_ns),
            key=lambda m: (m.deliver_epoch_ns, m.msg_id),
        )
        for m in pending:
            m.status = "DELIVERED"
            m.delivered_ns = int(m.deliver_epoch_ns)
            events.append({
                "kind": "comms_delivered",
                "epoch_ns": m.delivered_ns,
                "ship_id": m.ship_id,
                "msg_id": m.msg_id,
                "sender_id": m.sender_id,
                "target_id": m.target_id,
                "comms_kind": m.kind,
                "one_way_delay_s": round(m.one_way_delay_s, 6),
            })
            if m.kind != "REPLY" and m.target_id in self.catalogue.stations:
                self._queue_station_reply(m, m.delivered_ns)
        pending_replies = sorted(
            (m for m in self.messages if m.status == "QUEUED_IN_TRANSIT" and m.deliver_epoch_ns <= t_ns),
            key=lambda m: (m.deliver_epoch_ns, m.msg_id),
        )
        for r in pending_replies:
            r.status = "DELIVERED"
            r.delivered_ns = int(r.deliver_epoch_ns)
            events.append({
                "kind": "comms_delivered",
                "epoch_ns": r.delivered_ns,
                "ship_id": r.ship_id,
                "msg_id": r.msg_id,
                "sender_id": r.sender_id,
                "target_id": r.target_id,
                "comms_kind": r.kind,
                "one_way_delay_s": round(r.one_way_delay_s, 6),
            })

        # Personal dispatch transitions are visible in the owner's deck, not the shared event feed.
        changed_private_ships = set()
        for h in self.hails:
            private = bool(h.metadata.get("private_offer"))
            if h.status == "QUEUED_IN_TRANSIT" and h.deliver_epoch_ns <= t_ns:
                h.status = "ACTIVE"
                if private:
                    changed_private_ships.add(h.ship_id)
                else:
                    events.append({
                        "kind": "comms_delivered",
                        "epoch_ns": int(h.deliver_epoch_ns),
                        "ship_id": h.ship_id,
                        "hail_id": h.hail_id,
                        "sender_id": h.sender,
                        "target_id": h.ship_id,
                        "comms_kind": "INTERACTIVE_HAIL",
                        "one_way_delay_s": round(h.one_way_delay_s, 6),
                    })
            if h.status == "ACTIVE" and h.expires_epoch_ns <= t_ns:
                h.status = "EXPIRED"
                h.resolved_ns = int(h.expires_epoch_ns)
                if not h.outcome_note:
                    h.outcome_note = h.metadata.get("expiry_note") or "Hail expired without bridge response."
                if private:
                    changed_private_ships.add(h.ship_id)
                    if self.civilian_watch is not None:
                        self.civilian_watch.expire_watch_hail(h)
                else:
                    events.append({
                        "kind": "hail_expired",
                        "epoch_ns": int(h.expires_epoch_ns),
                        "ship_id": h.ship_id,
                        "hail_id": h.hail_id,
                        "sender_id": h.sender,
                    })

        self._trim()
        if self.on_comms_mutated is not None:
            for ship_id in sorted(changed_private_ships):
                self.on_comms_mutated(ship_id)
        return events

    def list_ship_comms(
        self,
        ship_id: str,
        *,
        target_id: str | None = None,
        account_id: str | None = None,
        trade: Any | None = None,
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "not_visible"}
        ship_msgs = [m for m in self.messages if m.ship_id == str(ship_id)]
        tgt = str(target_id or "").strip()
        if not tgt:
            tgt = "earth_leo_gateway" if "earth_leo_gateway" in self.catalogue.stations else next(iter(sorted(self.catalogue.stations.keys())), "sol")
        ld = self.light_delay_between(str(ship_id), tgt, int(node.epoch_ns))
        delay_s = ld[1] if ld is not None else 0.0
        dist_m = ld[0] if ld is not None else 0.0
        deck = self.comms_deck_for_ship(str(ship_id), now_ns=int(node.epoch_ns), account_id=account_id, trade=trade)
        return {
            "ok": True,
            "ship_id": str(ship_id),
            "target_id": tgt,
            "distance_m": round(dist_m, 2),
            "one_way_delay_s": round(delay_s, 4),
            "round_trip_s": round(delay_s * 2.0, 4),
            "in_transit_count": sum(1 for m in ship_msgs if m.status == "QUEUED_IN_TRANSIT"),
            "delivered_count": sum(1 for m in ship_msgs if m.status == "DELIVERED"),
            "messages": [m.to_dict() for m in ship_msgs[-24:]],
            "active_hail": deck["active_hail"],
            "comms_history": deck["comms_history"],
            "black_boxes": deck["black_boxes"],
            "reputation": deck["reputation"],
            "can_decode_docked": deck["can_decode_docked"],
            "narrative_briefing": deck["narrative_briefing"],
            "civilian_watch": deck["civilian_watch"],
        }

    def summary_for_ship(self, ship_id: str, *, dest_id: str | None = None) -> dict[str, Any]:
        res = self.list_ship_comms(ship_id, target_id=dest_id)
        if not res.get("ok"):
            return {}
        return {
            "target_id": res["target_id"],
            "one_way_delay_s": res["one_way_delay_s"],
            "round_trip_s": res["round_trip_s"],
            "in_transit_count": res["in_transit_count"],
            "delivered_count": res["delivered_count"],
            "active_hail_id": res["active_hail"]["id"] if isinstance(res.get("active_hail"), dict) else None,
            "black_box_count": len(res.get("black_boxes") or ()),
            "recent_messages": res["messages"][-6:],
        }

    def _trim(self) -> None:
        if len(self.messages) > self.max_history:
            self.messages = self.messages[-self.max_history :]
        if len(self.hails) > self.max_history:
            recent_cutoff = len(self.hails) - self.max_history
            self.hails = [h for index, h in enumerate(self.hails)
                          if index >= recent_cutoff or (h.metadata.get("private_offer")
                                                       and h.status in ("ACTIVE", "QUEUED_IN_TRANSIT"))]

    def export_state(self) -> dict[str, Any]:
        return {
            "messages": [m.to_dict() for m in self.messages],
            "hails": [h.to_storage_dict() for h in self.hails],
            "black_boxes": [b.to_dict() for b in sorted(self.black_boxes.values(), key=lambda x: x.recovered_epoch_ns)],
            "proximity_hailed_pairs": [list(p) for p in sorted(self._proximity_hailed_pairs)],
        }

    def restore_state(self, saved: dict[str, Any] | None) -> None:
        if not isinstance(saved, dict):
            self.messages = []
            self.hails = []
            self.black_boxes = {}
            self._proximity_hailed_pairs = set()
            return
        self.messages = [CommsMessage.from_dict(m) for m in saved.get("messages", []) if isinstance(m, dict)]
        self.hails = [InteractiveHail.from_storage_dict(h) for h in saved.get("hails", []) if isinstance(h, dict)]
        self.black_boxes = {}
        for raw_b in saved.get("black_boxes", []) or ():
            if isinstance(raw_b, dict) and raw_b.get("box_id"):
                bb = BlackBoxRecord.from_dict(raw_b)
                self.black_boxes[bb.box_id] = bb
        self._proximity_hailed_pairs = set()
        for pair in saved.get("proximity_hailed_pairs", []) or ():
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                self._proximity_hailed_pairs.add((str(pair[0]), str(pair[1])))
