"""Resolve validated, connection-bound records before applying force at a boundary."""
from .motion import ZERO, bounded


class Pilot:
    def __init__(self, epoch):
        self.epoch = epoch
        self.owner = None
        self.sequences = {}
        self.last_applied_seq = None
        self.latch(0, "unowned")

    def latch(self, tick, reason):
        self.armed = False
        self.neutral_tick = None
        self.barrier_tick = tick
        self.last_refresh_tick = None
        self.throttle, self.translation, self.rate = 0.0, ZERO, ZERO
        self.reason = reason

    def resolve(self, tick, commands, disconnected=(), *, wall_expired=False, backlog=False):
        acks, events = [], []

        def event(reason):
            events.append(dict(v=1, type="event", epoch=self.epoch, session=self.owner,
                               tick=tick, revision=tick, seq=self.last_applied_seq, reason=reason))

        def vacate(reason):
            event(reason)
            self.owner = None
            self.last_applied_seq = None
            self.latch(tick, "unowned")

        for session in disconnected:
            self.sequences.pop(session, None)
            if session == self.owner:
                vacate("disconnect")
        if backlog and self.owner is not None:
            vacate("backlog")
        expired = self.armed and (wall_expired or tick - self.last_refresh_tick >= 15)
        if expired:
            self.latch(tick, "expired")
            event("expired")

        # Make one reply per record, in receive order. Authenticate and consume
        # sequence numbers before considering batch priority.
        records = []
        for session, msg in commands:
            ack = dict(v=1, type="ack", epoch=self.epoch, session=session,
                       request_type=msg.get("request_type", msg["type"]), seq=msg["seq"], tick=tick,
                       revision=tick, status="denied", reason="")
            acks.append(ack)
            if session in disconnected or msg["session"] != session:
                ack["reason"] = "wrong_session"
            elif msg["epoch"] != self.epoch:
                ack["reason"] = "wrong_epoch"
            elif msg["seq"] <= self.sequences.get(session, 0):
                ack["reason"] = "replayed"
            else:
                self.sequences[session] = msg["seq"]
                if msg["type"] == "invalid":
                    ack["reason"] = msg["reason"]
                elif msg["seen_tick"] >= tick:
                    ack["reason"] = "future_tick"
                elif msg["type"] != "cut" and tick - 1 - msg["seen_tick"] > 15:
                    ack["reason"] = "stale_tick"
                elif backlog:
                    ack["reason"] = "backlog"
                else:
                    records.append((session, msg, ack))

        # Resolve inputs between seat changes as a batch so a cut always wins.
        batch = []
        for session, msg, ack in records:
            kind = msg["type"]
            if kind == "claim":
                if self.owner is not None:
                    ack["reason"] = "occupied"
                else:
                    self.owner = session
                    self.latch(tick, "cut")
                    self.last_applied_seq = msg["seq"]
                    ack.update(status="accepted", reason="claimed")
                    event("claimed")
            elif self.owner != session:
                ack["reason"] = "unowned"
            elif kind == "release":
                self._controls(tick, batch, expired, event)
                for previous, reply in batch:
                    if previous["type"] == "input" and reply["status"] == "accepted":
                        reply.update(status="superseded", reason="released")
                batch.clear()
                self.last_applied_seq = msg["seq"]
                vacate("released")
                ack.update(status="accepted", reason="released")
            else:
                batch.append((msg, ack))
        self._controls(tick, batch, expired, event)
        return acks, events

    def _controls(self, tick, batch, expired, event):
        cuts = [msg for msg, _ in batch if msg["type"] == "cut"]
        if cuts:
            for msg, ack in batch:
                if msg["type"] == "cut":
                    ack.update(status="accepted", reason="cut")
                    self.last_applied_seq = msg["seq"]
                else:
                    ack.update(status="superseded", reason="cut")
            self.latch(tick, "cut")
            event("cut")
            return

        candidate = None
        arm_conflict = any(msg["type"] == "input" and not neutral(msg) for msg, _ in batch)
        for msg, ack in batch:
            if expired:
                ack["reason"] = "expired"
            elif msg["seen_tick"] < self.barrier_tick or self.barrier_tick == tick:
                ack["reason"] = "before_barrier"
            elif msg["type"] == "arm":
                if self.armed:
                    ack["reason"] = "already_armed"
                elif arm_conflict or not neutral(msg):
                    ack["reason"] = "nonneutral"
                elif self.neutral_tick is None or self.neutral_tick >= tick:
                    ack["reason"] = "neutral_required"
                else:
                    self.armed = True
                    self.barrier_tick = self.last_refresh_tick = tick
                    self.neutral_tick = None
                    self.last_applied_seq = msg["seq"]
                    self.reason = ""
                    ack.update(status="accepted", reason="armed")
                    event("armed")
            elif not self.armed and not neutral(msg):
                if candidate:
                    candidate[1].update(status="superseded", reason="newer_input")
                    candidate = None
                self.neutral_tick = None
                ack["reason"] = "cut"
            else:
                if candidate:
                    candidate[1].update(status="superseded", reason="newer_input")
                candidate = (msg, ack)
        if candidate:
            msg, ack = candidate
            if self.barrier_tick == tick:
                ack["reason"] = "before_barrier"
                return
            self.last_applied_seq = msg["seq"]
            ack.update(status="accepted", reason="input" if self.armed else "neutral")
            if self.armed:
                self.throttle = msg["throttle"]
                self.translation = bounded(msg["translation"])
                self.rate = bounded(msg["rate"])
                self.last_refresh_tick = tick
            else:
                self.neutral_tick = tick


def neutral(message):
    return message["throttle"] == 0 and not any(message["translation"]) and not any(message["rate"])
