"""One ship-scoped decision at a time. Only the simulation advances this state."""
from copy import deepcopy
from dataclasses import dataclass


@dataclass(frozen=True)
class Card:
    stage: str
    brief: str
    hint: str
    options: tuple = ()
    role: str = "tactical"


class Operation:
    """An explicit duty, its permitted choices and a durable outcome record."""

    steps = 1
    modes = {"mode_cadet": "CADET", "mode_qualified": "QUALIFIED", "mode_veteran": "VETERAN"}

    def __init__(self, world):
        obj = world.manifest["objective"]
        self.title = world.manifest["title"]
        self.sprint = obj["sprint"]
        self.lead = "ops" if obj["watch"] == "combined" else "tactical"
        self.active_ship = world.primary_ship_id
        self.index = 1
        self.serial = 1
        self.mode = "CADET"
        self.skipped = []
        self.log = []
        self.outcome = ""
        self.pending = None
        self.results = {}
        self.last_change = 0

    def describe(self, world, ship):
        raise NotImplementedError

    def choose(self, world, ship, action, events):
        raise NotImplementedError

    def metrics(self, world, ship):
        return []

    def coach_card(self, world, ship):
        """Optional concise low-text spotlight coach metadata (sparse: omitted when None)."""
        return None

    def duty(self, ship, role, *, occupied=None):
        # The scenario assigns support decisions to the lead only on vacant
        # watches. A dedicated Tactical post never falls back to Ops or Helm.
        vacant = ship.pilot.seats.get(role) is None if occupied is None else role not in occupied
        if role == "tactical" or vacant:
            return self.lead
        return role

    def card(self, world, ship):
        if self.outcome:
            return Card(self.outcome.replace("_", " ").title(), self.log[-1][1],
                        "Review the watch log. Restart the sortie for a fresh attempt.")
        if ship.ship_id != self.active_ship:
            return Card("Relief watch", f"Work has transferred to {self.active_ship}.",
                        "Change ships and claim a fresh watch to continue.")
        return self.describe(world, ship)

    def snapshot(self, world, ship):
        card = self.card(world, ship)
        out = {
            "sprint": self.sprint, "title": self.title, "step": self.index, "total": self.steps,
            "stage": card.stage, "brief": card.brief, "hint": card.hint, "role": card.role,
            "owner": self.duty(ship, card.role), "serial": self.serial, "mode": self.mode,
            "state": self.outcome or ("WAITING" if self.pending or not card.options else "ACTIVE"),
            "skipped": len(self.skipped), "options": [] if self.pending else [list(o) for o in card.options],
            "metrics": [[label, str(value)] for label, value in self.metrics(world, ship)],
            "log": [list(item) for item in self.log[-4:]],
        }
        coach = self.coach_card(world, ship)
        if coach:
            out["coach"] = coach
        return out

    def report(self, world, ship):
        view = self.snapshot(world, ship)
        choices = " / ".join(f"{key} ({label})" for key, label in view["options"])
        metrics = " · ".join(f"{k} {v}" for k, v in view["metrics"])
        return (f"{view['stage']} · {view['owner']} · {view['brief']} | {metrics} | "
                f"tactical {self.serial} {choices or view['state']}")

    def note(self, world, text):
        self.log.append([world.tick, text])
        del self.log[:-32]

    def advance(self, world, text, *, to=None):
        self.note(world, text)
        self.index = self.index + 1 if to is None else to

    def finish(self, world, outcome, text):
        self.outcome = outcome
        self.note(world, text)

    def request(self, world, ship, act, events):
        if ship.ship_id != self.active_ship:
            return "watch_transferred"
        if self.outcome:
            return "watch_complete"
        card = self.describe(world, ship)
        seat = self.duty(ship, card.role)
        session = act["session"]
        # A later release in this batch cannot retroactively delegate a duty.
        if (seat != self.duty(ship, card.role, occupied=act["occupied"])
                or ship.pilot.seats.get(seat) != session
                or act["grants"].get(card.role) != ship.pilot.grants.get(card.role)
                or act["grants"].get(seat) != ship.pilot.grants.get(seat)):
            return "wrong_seat"
        if act["serial"] != self.serial or self.last_change == world.tick:
            return "stale_decision"
        if self.pending:
            return "request_pending"
        action = act["action"]
        if self.sprint == 52 and action in self.modes:
            self.mode = self.modes[action]
        elif action not in dict(card.options):
            return "choice_unavailable"
        else:
            error = self.choose(world, ship, action, events)
            if error:
                return error
        if self.pending:
            self.pending.update(session=session, seat=seat, grant=ship.pilot.grants[seat], seq=act["seq"],
                                role=card.role, role_grant=ship.pilot.grants.get(card.role))
        self.serial += 1
        self.last_change = world.tick
        events.append(ship.event(world.tick, "tactical_request", session, seat, {
            "seq": act["seq"], "serial": act["serial"], "action": action,
            "stage": card.stage, "pending": bool(self.pending),
        }))
        return None

    def defer(self, world, action, ticks, text):
        self.pending = {"action": action, "until": world.tick + ticks}
        self.note(world, text)

    def resolve(self, world, ship, action, events):
        raise NotImplementedError

    def check_deadline(self, world, ship):
        """Close expired duties before commands, line forces or deferred work."""

    def update(self, world, ship, events):
        """Optional autonomous world progress after the physics step."""

    def step(self, world, events):
        ship = world.ships[self.active_ship]
        pending = self.pending
        if pending:
            seat, session = pending["seat"], pending["session"]
            interrupted = (bool(self.outcome) or ship.pilot.seats.get(seat) != session
                           or ship.pilot.grants[seat] != pending["grant"]
                           or ship.pilot.grants.get(pending["role"]) != pending["role_grant"]
                           or self.duty(ship, self.describe(world, ship).role) != seat)
            if interrupted or world.tick >= pending["until"]:
                self.pending = None
                if not interrupted:
                    self.resolve(world, ship, pending["action"], events)
                elif not self.outcome:
                    self.note(world, "Watch changed. Uncommitted request cancelled. No charge.")
                self.serial += 1
                self.last_change = world.tick
                events.append(ship.event(world.tick, "tactical_result", session, seat, {
                    "seq": pending["seq"], "action": pending["action"], "text": self.log[-1][1],
                    "cancelled": interrupted,
                }))
        if not self.outcome:
            self.update(world, ship, events)

    def receipt(self):
        return {"sprint": self.sprint, "skipped": list(self.skipped), **deepcopy(self.results)}

    def export_state(self):
        # The checkpoint is JSON data only. Never reconstitute a live seat grant.
        state = deepcopy(vars(self))
        if self.pending:
            state["pending"] = {"action": self.pending["action"]}
        return state

    def restore(self, state, tick):
        if (state.get("sprint") != self.sprint or state.get("lead") != self.lead
                or state.get("title") != self.title or state.keys() != vars(self).keys()):
            raise ValueError("incompatible_operation_checkpoint")
        vars(self).update(deepcopy(state))
        if self.pending:
            self.pending = None
            self.serial += 1
            self.log.append([tick, "Restored. Reclaim the watch and repeat the pending request."])
            del self.log[:-32]
