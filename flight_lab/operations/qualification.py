"""Ceres training annex. Authored exercise receipts, isolated from live equipment."""
from .base import Card, Operation


class Qualification(Operation):
    steps = 8
    credits = 12

    def __init__(self, world):
        super().__init__(world)
        self.results = {"spent": 0, "protection": 0, "dummy": 0, "replays": 0,
                        "interruptions": 0, "stood_down": False}
        self.mixed = []
        self.limit_seen = False
        self.paused = False
        self.drill = "IDLE"
        self.note(world, "Ceres Drydock Training Annex · Mission 0B")

    def _mark(self, world, ship, events):
        error, pin = ship.apply_cic_pin(world.tick, "instructor", {
            "action": "add", "kind": "RENDEZVOUS", "target_id": "kite_07", "label": "RANGE A",
        })
        if not error:
            events.append(ship.event(world.tick, "cic_pin_changed", seat="instructor", extra={"pin": pin}))
        return error

    def metrics(self, world, ship):
        r = self.results
        return [("PDC drill", self.drill), ("Credits", f"{self.credits - r['spent']} / {self.credits}"),
                ("Protected", r["protection"]), ("Dummy", r["dummy"]),
                ("Engineering", "HOLD" if self.index == 6 and not self.outcome else "READY"),
                ("Practice replays", r["replays"])]

    def describe(self, world, ship):
        i = self.index
        if i == 1:
            return Card("T0.1 · Take the watch", "Check the ship and watch. We entered the range tail-first. Compare heading with travel.",
                        "Heading is where the nose points. Travel is where inertia carries you. With the drive idle they can point opposite ways.",
                        (("check_in", "Report ready"),))
        if i == 2:
            title = "Read the shared pin"
            brief = "Which object carries the instructor’s RANGE A pin?"
            hint = "Match the pin to its contact ID. A pin shares a place with the crew and never steers the ship."
            options = (("read_mica", "MICA 12"), ("read_kite", "KITE 07"))
            if not any(p["seat"] == "instructor" and p["target_id"] == "kite_07" for p in ship.cic_pins):
                options = (("remark", "Request a new pin"),)
        elif i == 3:
            title = "Readiness"
            brief = "Read back the exercise credits available on the display."
            hint = "Credits are the instructor’s allowance. Compare remaining with capacity before committing a drill."
            options = (("report_12", "12 available"), ("report_6", "6 available"))
        elif i == 4:
            title = "Defensive exercise"
            brief = "The simulator has assigned a protection event. Review the result for the practice ferry."
            hint = "An accepted request is pending. Wait for the ferry result and compare the credit balance."
            options = (("protect", "Authorise exercise · 2 credits"),)
        elif i == 5:
            title = "Offensive exercise"
            brief = "A range dummy will report a separate training result. Check its receipt against the ferry’s."
            hint = "The two PDC roles have different exercise records. Only a completed drill consumes credits."
            options = (("dummy", "Authorise exercise · 3 credits"),)
        elif i == 6:
            title = "Resource hold"
            brief = "An instructor limit is active. Request a service check." if not self.limit_seen else "Which watch reported the hold?"
            hint = "Look for HOLD in the service strip. A refusal must leave the balance unchanged."
            options = (("read_ops", "Ops"), ("read_eng", "Engineering")) if self.limit_seen else (("service_check", "Review service request"),)
        elif i == 7:
            title = "Interrupted watch"
            brief = "The training link was paused. Restore the watch and confirm the current exercise." if self.paused else "Let the instructor interrupt the exercise."
            hint = "Work already delivered stays on the record. Unfinished requests require a fresh owner check."
            options = (("resume", "Resume current attempt"),) if self.paused else (("pause", "Begin interruption"),)
        else:
            title = "Mixed exercise"
            brief = "Complete both instructor events and stand down. Confirm both receipts before leaving."
            hint = "The order is yours. Each receipt can be issued once. Skipped gates remain practice."
            options = tuple((a, text) for a, text in (("protect", "Ferry · 2 credits"), ("dummy", "Dummy · 3 credits"))
                            if a not in self.mixed) or (("stand_down", "Stand down and debrief"),)
        if self.pending:
            brief = "Accepted · waiting for the training annex to report the outcome."
        if i != 8:
            options += (("repeat", "Replay gate"), ("skip", "Skip · practice only"))
        return Card(f"T0.{i} · {title}", brief, hint, options)

    def choose(self, world, ship, action, events):
        r = self.results
        if action in ("check_in", "remark") or (action == "repeat" and self.index == 2):
            if error := self._mark(world, ship, events):
                return error
        if action == "check_in":
            self.advance(world, "Diagnostics complete. Instructor pin shared with the crew.")
        elif action == "remark":
            self.note(world, "RANGE A pin restored.")
        elif action == "skip":
            self.skipped.append(self.index)
            self.drill = "IDLE"
            self.advance(world, f"T0.{self.index} skipped. Practice record only.")
        elif action == "repeat":
            r["replays"] += 1
            self.limit_seen = self.paused = False
            self.drill = "IDLE"
            self.note(world, f"T0.{self.index} restarted. Prior receipts preserved.")
        elif action in ("read_mica", "report_6", "read_ops"):
            return "check_pin" if action == "read_mica" else "check_instruments"
        elif action == "read_kite":
            self.advance(world, "KITE 07 confirmed. The ship’s course is unchanged.")
        elif action == "report_12":
            self.advance(world, "Allowance confirmed. Range simulator ready.")
        elif action in ("protect", "dummy"):
            if self.credits - r["spent"] < (2 if action == "protect" else 3):
                return "allowance_exhausted"
            self.defer(world, action, 120, "Exercise requested. Awaiting result.")
        elif action == "service_check":
            self.limit_seen = True
            self.note(world, "Service refused · Engineering hold. No charge.")
        elif action == "read_eng":
            self.advance(world, "Engineering released the hold.")
        elif action == "pause":
            self.paused = True
            self.drill = "PAUSED"
            r["interruptions"] += 1
            self.note(world, "Instructor paused the link. Receipts preserved.")
        elif action == "resume":
            self.defer(world, action, 60, "Rechecking watch ownership.")
        elif action == "stand_down":
            r["stood_down"] = True
            self.drill = "IDLE"
            result = "PRACTICE" if self.skipped else "QUALIFIED"
            self.finish(world, result, f"Stood down · {r['protection']} protected, {r['dummy']} dummy, "
                        f"{r['spent']} credits spent, {len(self.skipped)} skipped.")

    def resolve(self, world, ship, action, events):
        if action == "resume":
            self.drill = "IDLE"
            self.advance(world, "Watch restored. No duplicate charges.")
            return
        ferry = action == "protect"
        cost = 2 if ferry else 3
        self.results["protection" if ferry else "dummy"] += 1
        self.results["spent"] += cost
        self.drill = "DEFENSIVE" if ferry else "OFFENSIVE"
        text = "Practice ferry protected" if ferry else "Range dummy receipt confirmed"
        receipt = f"{text} · {cost} credits spent."
        if self.index == 8:
            self.mixed.append(action)
            self.note(world, receipt)
        else:
            self.advance(world, receipt)
