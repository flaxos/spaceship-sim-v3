"""The Long Way Home and Taking the Watch. The ferry is a moving world contact."""
from math import sqrt

from .base import Card, Operation
from ..motion import add, norm, scale, sub


class Escort(Operation):
    steps = 5

    def __init__(self, world):
        super().__init__(world)
        self.results = {"civilian": "lark_17", "people": 18, "destination": "", "reserve": 3,
                        "arrived": False, "disembarked": 0, "arrival_tick": None,
                        "crew": "fit", "duty": "unassigned", "service": "ready"}
        self.deadline = 0
        self.incident_deadline = 0
        self.pin = None
        self.note(world, "Lark 17 · eighteen people awaiting passage.")

    def _distance(self, world):
        dest = world._find_contact(self.results["destination"])
        if not dest:
            return 0
        ferry = world._find_contact("lark_17")
        return norm(sub(dest["position_m"], ferry["position_m"]))

    def metrics(self, world, ship):
        r = self.results
        if r["arrived"] and r["arrival_tick"] is None:
            status, passage = f"{r['people']} on record", "Marker crossed · transfer unverified"
        elif r["arrived"]:
            status, passage = f"{r['disembarked']} ashore", "Berthed"
        else:
            status = f"{r['people']} aboard"
            passage = f"{self._distance(world):.0f} m" if self.deadline else "At pier"
        return [("Civilian", f"Lark 17 · {status}"), ("Passage", passage),
                ("Crew", r["crew"]), ("Reserve", f"{r['reserve']} / 3"), ("Service", r["service"]),
                ("Time left", f"{max(0, self.deadline - world.tick) // 60} s" if self.deadline else "—")]

    def describe(self, world, ship):
        r = self.results
        if self.index == 1:
            return Card("Departure", "Lark 17 needs an escort. Choose the Haven passage or a short local run.",
                        "Fly with the ferry to the receiving beacon. The near pier is reachable while coasting.",
                        (("haven", "Haven · 2.4 km"), ("pier", "Near pier · 32 m")), "helm")
        if self.index == 2:
            return Card("Uncertainty", "A second call mentions Lark 71. Match the ship with the signed passenger list.",
                        "The contract covers Lark 17 and eighteen passengers. Confirming shares a rendezvous pin.",
                        (("lark_71", "Lark 71"), ("lark_17", "Lark 17")), "ops")
        if self.index == 3:
            return Card("Encounter", "The ferry reports a cabin blackout. A relief launch can take the contract.",
                        "An escort response costs two service units. Relief preserves people but changes the contract.",
                        (("support", "Keep escort · 2 units"), ("relief", "Call relief"), ("withdraw", "Request withdrawal")))
        if self.index == 4:
            if r["duty"] == "withdraw":
                return Card("Consequences", "The ferry is waiting for a formal decision.",
                            "Command can authorise withdrawal or send relief instead.",
                            (("authorise", "Declare withdrawal"), ("relief", "Send relief")), "command")
            return Card("Consequences", "A crew member needs rest after the interruption.",
                        "Rotate the watch using the remaining service allowance or accept a restricted return.",
                        (("rotate", "Rotate crew · 1 unit"), ("limited", "Accept reduced duty")), "engineering")
        if r["duty"] == "relief":
            return Card("Recovery", "Relief reports all eighteen people accounted for.",
                        "The receiving launch assumes the unfinished passage. Confirm the partial settlement.",
                        (("handover", "Confirm relief"),), "command")
        if not r["arrived"]:
            return Card("Recovery", "Stay with Lark 17 to the receiving beacon. The distance is live.",
                        "Helm should arrive within 180 m of the beacon. If separated, arrange relief.",
                        (("relief", "Request relief"),), "helm")
        return Card("Recovery", "Lark 17 is berthed. All eighteen passengers are ashore. Confirm your own arrival.",
                    "Close the contract within 180 m of the destination or take a partial relief settlement.",
                    (("deliver", "Report arrival"), ("relief", "Accept relief")), "helm")

    def choose(self, world, ship, action, events):
        r = self.results
        if action in ("haven", "pier"):
            r["destination"] = action
            self.deadline = world.tick + 60 * (900 if action == "haven" else 300)
            self.advance(world, f"Lark 17 departing for {action}. Eighteen aboard.")
        elif action == "lark_71":
            return "manifest_mismatch"
        elif action == "lark_17":
            error, pin = ship.apply_cic_pin(world.tick, "ops", dict(action="add", kind="RENDEZVOUS",
                                                                    target_id=action, label="LARK 17"))
            if error:
                return error
            self.pin = pin["id"]
            events.append(ship.event(world.tick, "cic_pin_changed", extra={"pin": pin}))
            self.incident_deadline = world.tick + 180 * 60
            r["service"] = "blackout"
            self.advance(world, "Lark 17 confirmed. Three minutes to acknowledge the blackout.")
        elif action == "support":
            self.defer(world, action, 90, "Incident accepted. Waiting for the ferry’s welfare report.")
        elif action == "withdraw":
            r["duty"] = action
            self.advance(world, "Withdrawal requested. Awaiting Command.")
        elif action == "authorise":
            r["duty"] = "withdrawn"
            self.finish(world, "WITHDRAWN", "Withdrawal authorised. Passage remains open with the harbour office.")
        elif action == "relief":
            r.update(duty="relief", service="transferred")
            self.incident_deadline = 0
            self.advance(world, "Relief launch accepted the passenger list.", to=5)
        elif action == "handover":
            self.finish(world, "PARTIAL", "Eighteen safe with relief. Delivery obligation transferred.")
        elif action in ("rotate", "limited"):
            if action == "rotate":
                r["reserve"] -= 1
                r["crew"] = "relieved"
            self.advance(world, f"Crew {r['crew']}. Return to the receiving marker.")
        elif action == "deliver":
            if self._distance(world) > 1.0 or r["disembarked"] != r["people"]:
                return "passengers_not_received"
            if norm(sub(ship.motion.position, world._find_contact(r["destination"])["position_m"])) > 180:
                return "escort_outside_berth"
            r["duty"] = "delivered"
            if r["crew"] == "relieved" and not ship.systems.g_loc_active:
                self.finish(world, "SUCCESS", "All eighteen delivered. Crew relieved. Contract fulfilled.")
            else:
                self.finish(world, "PARTIAL", "All eighteen delivered. A crew welfare obligation remains.")

    def resolve(self, world, ship, action, events):
        self.results.update(duty="escort", service="restored", crew="fatigued", reserve=1)
        self.incident_deadline = 0
        self.advance(world, "Ferry lighting restored. Eighteen accounted for. Crew rotation requested.")

    def check_deadline(self, world, ship):
        if self.incident_deadline and world.tick >= self.incident_deadline:
            self.results.update(service="contact lost", people=0)
            self.finish(world, "FAILED", "Civilian contact lost before the incident was resolved.")
        elif self.deadline and (world.tick >= self.deadline or ship.subsystems.mission_kill()):
            self.finish(world, "FAILED", "Passage ended without a confirmed arrival or transfer.")

    def update(self, world, ship, events):
        r = self.results
        if not self.deadline or r["arrived"]:
            return
        ferry = world._find_contact("lark_17")
        dest = world._find_contact(r["destination"])
        delta = sub(dest["position_m"], ferry["position_m"])
        distance = norm(delta)
        if distance > 0.01:
            # The environment integrates position. Slow the scheduled ferry
            # on the last four metres so a late report cannot see it fly by.
            speed = min(4.0, sqrt(4.0 * distance))
            ferry["velocity_mps"] = list(add(dest["velocity_mps"], scale(delta, speed / distance)))
            return
        ferry["position_m"] = list(dest["position_m"])
        ferry["velocity_mps"] = list(dest["velocity_mps"])
        if r["service"] != "restored":
            return
        r.update(arrived=True, arrival_tick=world.tick, disembarked=r["people"])
        self.note(world, "Lark 17 berthed. Eighteen passengers received.")
        events.append(ship.event(world.tick, "civilian_berthed", extra={
            "civilian": r["civilian"], "destination": r["destination"], "disembarked": r["disembarked"],
        }))
        if self.index == 5 and r["duty"] == "escort":
            self.serial += 1

    def restore_world(self, world):
        # Older saves recorded a marker crossing without a passenger receipt.
        # Complete the actual approach before accepting an arrival report.
        if "disembarked" not in self.results:
            self.results.update(arrival_tick=None, disembarked=None if self.outcome else 0)
            if not self.outcome:
                self.results["arrived"] = False


class WatchTransfer(Operation):
    steps = 4

    def __init__(self, world):
        super().__init__(world)
        self.results = {"bookmark": 0, "cost": 0, "reply": "", "returned": False}
        world.primary_ship.watch_officers.configure("tactical", True)
        self.note(world, "Mooring watch assigned. Claim Tactical to relieve the watch officer.")

    def describe(self, world, ship):
        if self.index == 1:
            return Card("Take the watch", "Read the handover. Ops needs a second pair of eyes on the mooring report.",
                        "Claiming the seat pauses the watch officer. Mark the report to share it.",
                        (("annotate", "Share mooring report"),))
        if self.index == 2:
            return Card("Crew reply", "Ops has received the shared report. Choose how to review it.",
                        "Both review paths use the same inspection allowance. Focus is a local display preference.",
                        (("inspect", "Review on console"), ("delegate", "Ask the watch officer")), "ops")
        if self.index == 3:
            return Card("Bookmark", "Mooring clearance confirmed. Mark this result for Replay Studio.",
                        "The bookmark records the confirmed result and its original simulation tick.",
                        (("bookmark", "Save replay bookmark"),))
        return Card("Return control", "Release Tactical to return the desk to the watch officer.",
                    "Use the station release control. A fresh human claim takes priority over automation.")

    def choose(self, world, ship, action, events):
        if action == "annotate":
            err, pin = ship.apply_cic_pin(world.tick, self.lead, {
                "action": "add", "kind": "WAYPOINT", "target_id": "kite_07", "label": "MOORING CHECK",
            })
            if err:
                return err
            events.append(ship.event(world.tick, "cic_pin_changed", extra={"pin": pin}))
            self.advance(world, "Shared request · Ops to acknowledge mooring check.")
        elif action in ("inspect", "delegate"):
            self.defer(world, action, 60, "Review pending. A watch transfer cancels uncommitted work.")
        elif action == "bookmark":
            self.results["bookmark"] = world.tick
            events.append(ship.event(world.tick, "tactical_bookmark", seat=self.lead,
                                     extra={"text": "Mooring clearance confirmed"}))
            self.advance(world, f"Bookmark at tick {world.tick}. Release the Tactical seat.")

    def resolve(self, world, ship, action, events):
        self.results.update(cost=1, reply=action)
        self.advance(world, "Inspection clear · 1 service unit accounted for.")

    def metrics(self, world, ship):
        return [("Officer", "On duty" if ship.watch_officers.is_active(self.lead) else "Standing by"),
                ("Cost", self.results["cost"]), ("Bookmark", self.results["bookmark"] or "—")]

    def update(self, world, ship, events):
        if self.index == 4 and ship.watch_officers.is_active(self.lead):
            self.results["returned"] = True
            self.finish(world, "WATCH_RETURNED", "Watch officer resumed duty. Handoff complete.")
