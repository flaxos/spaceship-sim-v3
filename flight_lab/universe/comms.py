"""In-world light-delay communications service strictly separate from immediate crew controls (PU-09, TDD §17, A21)."""
from __future__ import annotations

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
        self.messages: list[CommsMessage] = []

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

    def advance_to(self, target_epoch_ns: int) -> list[dict[str, Any]]:
        """Deliver queued in-world light-time messages whose `deliver_epoch_ns <= target_epoch_ns`."""
        t_ns = int(target_epoch_ns)
        events: list[dict[str, Any]] = []
        # Two-pass sorted loop allows zero-delay station ACKs if delay_ns == 0 without infinite recursion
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
        # Deliver any station replies whose delivery boundary also fell inside target_epoch_ns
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
        self._trim()
        return events

    def list_ship_comms(self, ship_id: str, *, target_id: str | None = None) -> dict[str, Any]:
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
            "recent_messages": res["messages"][-6:],
        }

    def _trim(self) -> None:
        if len(self.messages) > self.max_history:
            self.messages = self.messages[-self.max_history :]

    def export_state(self) -> dict[str, Any]:
        return {"messages": [m.to_dict() for m in self.messages]}

    def restore_state(self, saved: dict[str, Any] | None) -> None:
        if not isinstance(saved, dict):
            self.messages = []
            return
        self.messages = [CommsMessage.from_dict(m) for m in saved.get("messages", []) if isinstance(m, dict)]
