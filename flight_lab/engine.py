"""One authoritative ship, one static beacon and a deterministic 60 Hz boundary."""
import math
import uuid

from .motion import Motion, ZERO, scale
from .pilot import Pilot

HZ = 60
DT = 1 / HZ
BEACON = (3600.0, 5.0, 0.0)


class Flight:
    fixture = "flight_lab_01"
    seed = 0

    def __init__(self, ceiling=1.0, epoch=None):
        if not math.isfinite(ceiling) or not 0 <= ceiling <= 1:
            raise ValueError("drive ceiling must be between 0 and 1")
        self.ceiling = ceiling
        self.epoch = uuid.uuid4().hex if epoch is None else epoch
        self.tick = 0
        self.motion = Motion()
        self.pilot = Pilot(self.epoch)
        self.drive_s, self.rcs_s = 120.0, 60.0
        self.available, self.delivered = ceiling, 0.0
        self.rcs_force = self.angular_rate = ZERO
        self.dwell_ticks = 0
        self.finished = False
        self.reasons = ["unowned"]

    @property
    def owner(self):
        return self.pilot.owner

    @property
    def last_refresh_tick(self):
        return self.pilot.last_refresh_tick

    def step(self, commands=(), disconnected=(), *, wall_expired=False, backlog=False):
        self.tick += 1
        pilot = self.pilot
        acks, events = pilot.resolve(self.tick, commands, disconnected,
                                     wall_expired=wall_expired, backlog=backlog)
        self.available = min(self.ceiling, self.drive_s / DT)
        self.delivered = min(pilot.throttle, self.available)
        rcs_demand = math.hypot(*pilot.translation)
        rcs_actual = min(rcs_demand, self.rcs_s / DT)
        self.rcs_force = scale(pilot.translation, 100 * rcs_actual / rcs_demand) if rcs_demand else ZERO
        self.angular_rate = scale(pilot.rate, math.pi / 6)
        fx, fy, fz = self.rcs_force
        self.motion.advance(DT, (1000 * self.delivered + fx, fy, fz), 1000.0, self.angular_rate)
        self.drive_s = max(0.0, self.drive_s - self.delivered * DT)
        self.rcs_s = max(0.0, self.rcs_s - rcs_actual * DT)

        reasons = [pilot.reason] if pilot.reason else []
        if self.delivered < pilot.throttle:
            reasons.append("drive_exhausted" if self.available < self.ceiling else "cap")
        if rcs_actual < rcs_demand:
            reasons.append("rcs_exhausted")
        for ack in acks:
            if ack["status"] == "accepted" and ack["reason"] == "input" and reasons:
                ack.update(status="limited", reason=reasons[0])
        for reason in reasons:
            if reason not in self.reasons and reason in ("drive_exhausted", "cap", "rcs_exhausted"):
                events.append(dict(v=1, type="event", epoch=self.epoch, tick=self.tick,
                                   revision=self.tick, session=self.owner, seq=pilot.last_applied_seq,
                                   reason=reason))
        self.reasons = reasons
        distance, speed, _ = self.motion.relative(BEACON)
        if not self.finished:
            self.dwell_ticks = self.dwell_ticks + 1 if distance <= 25 and speed < 0.5 else 0
            self.finished = self.dwell_ticks >= 180
            if self.finished:
                events.append(dict(v=1, type="event", epoch=self.epoch, tick=self.tick,
                                   revision=self.tick, session=self.owner, seq=pilot.last_applied_seq,
                                   reason="finished"))
        return acks, events

    def snapshot(self):
        p = self.pilot
        distance, speed, closing = self.motion.relative(BEACON)
        return dict(v=1, type="snapshot", epoch=self.epoch, tick=self.tick,
                    revision=self.tick, sim_time_s=self.tick * DT, fixture=self.fixture, seed=self.seed,
                    ship_id="lab_ship", position_m=list(self.motion.position),
                    velocity_mps=list(self.motion.velocity), q=list(self.motion.q),
                    rate_rad_s=list(self.angular_rate), beacon_id="approach_beacon",
                    beacon_position_m=list(BEACON), beacon_velocity_mps=list(ZERO),
                    mode="manual", owner=p.owner, armed=p.armed, neutral_ready=p.neutral_tick is not None,
                    last_applied_seq=p.last_applied_seq, requested=p.throttle, available=self.available,
                    delivered=self.delivered, delivered_n=self.delivered * 1000,
                    rcs_requested=list(p.translation), rcs_delivered_n=list(self.rcs_force),
                    drive_s=self.drive_s, rcs_s=self.rcs_s, reasons=list(self.reasons),
                    range_m=distance, closing_mps=closing, speed_mps=speed,
                    dwell_ticks=self.dwell_ticks, finished=self.finished)
