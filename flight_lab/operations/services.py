"""Shared hotel-services cooling loop for Heat Debt and subsequent watch drills.

The legacy drive and sink integrate temperatures (K), not stored energy (MJ).
The auxiliary loop has its own finite storage. It competes for pump capacity and
records peripheral losses, never importing the legacy temperature as energy.
"""
from .base import Card, Operation
from ..motion import clamp

HZ = 60


class ServiceWatch(Operation):
    capacity = 32.0
    opening = 4.0

    def __init__(self, world):
        super().__init__(world)
        self.stored = self.opening
        self.coolant = 3.0
        self.rejected = 0.0
        self.sources = dict.fromkeys(("Drive", "Power", "Avionics", "Cabin", "Decks", "Watch"), 0.0)
        self.history = [[0, self.opening, 0]]
        self.markers = []
        self.trend = 0.0
        self.previous = self.opening
        self.health = "READY"
        self.last_event = 0

    def heat(self, source, energy):
        self.stored += energy
        self.sources[source] += energy

    def mark(self, tick, label):
        self.markers.append([tick, label])
        del self.markers[:-3]
        self.last_event = tick
        self.history.append([tick, round(self.stored, 2), 1])
        del self.history[:-20]

    def account(self, world, ship):
        sys = ship.systems
        decks = ship.compartments.compartments.values()
        leak = sum(deck.coolant_leak for deck in decks)
        fires = sum(deck.fire_level for deck in decks)
        self.coolant = max(0.0, self.coolant - 0.02 * leak / HZ)
        self.heat("Cabin", 0.10 / HZ)
        self.heat("Power", 0.04 * sys.reactor_cap * sys.reactor_health / HZ)
        self.heat("Drive", 0.25 * ship.delivered / HZ)
        self.heat("Avionics", (0.06 if sys.sensors_online else 0.02) / HZ)
        self.heat("Decks", (0.55 * fires + 0.35 * leak) / HZ)
        # Coolant mass, heat energy and instantaneous power have independent units.
        sink_margin = clamp((sys.heatsink_max_k - sys.heatsink_temp_k) / 60.0, 0.0, 1.0)
        pump = min(sys.bus_mw("coolant"), 1.6) * min(1.0, self.coolant)
        if not sys.radiator_deployed:
            pump = 0.0
        exported = min(self.stored, pump * sink_margin * sys.radiator_health / HZ)
        self.rejected += exported
        self.stored -= exported
        self.trend = (self.stored - self.previous) * HZ
        self.previous = self.stored
        self.health = ("UNAVAILABLE" if self.stored >= self.capacity else
                       "DEGRADED" if self.stored >= 26 else
                       "LIMITED" if self.stored >= 18 else
                       "RECOVERING" if self.stored > 8 and self.trend < 0 else "READY")
        if world.tick % HZ == 0 and self.last_event != world.tick:
            self.history.append([world.tick, round(self.stored, 2), 0])
            del self.history[:-20]

    def step(self, world, events):
        self.account(world, world.ships[self.active_ship])
        super().step(world, events)

    def snapshot(self, world, ship):
        view = super().snapshot(world, ship)
        view["thermal"] = {
            "stored_mj": round(self.stored, 2), "capacity_mj": self.capacity,
            "trend_mw": round(self.trend, 2), "coolant_kg": round(self.coolant, 3),
            "history": [row[:] for row in self.history],
            "sources": [[name, round(value, 2)] for name, value in self.sources.items()],
            "events": [row[:] for row in self.markers],
        }
        return view

    def receipt(self):
        return dict(super().receipt(), heat_mj=round(self.stored, 6),
                    exported_mj=round(self.rejected, 6), added_mj=round(sum(self.sources.values()), 6),
                    coolant_kg=round(self.coolant, 5))


class HeatDebt(ServiceWatch):
    steps = 5

    def __init__(self, world):
        super().__init__(world)
        self.results = {"requested": 0, "available": 0, "delivered": 0, "decision": "none",
                        "acknowledged": False, "crew": "priority"}
        self.cooldown = 0

    def describe(self, world, ship):
        if self.index == 1:
            return Card("Quiet baseline", "Compare the cooling loop with the drive temperature. Take a baseline.",
                        "Stored heat is measured in MJ. The pump exports heat in MW. Coolant is a separate mass.",
                        (("baseline", "Record baseline"),), "engineering")
        if self.index == 2:
            return Card("Cabin priority", "Cabin circulation is committed. A second service wants 20 MJ of headroom.",
                        "Request the second service to see which watch can authorise it.",
                        (("request", "Request watch service"),))
        if self.index == 3:
            return Card("Shared capacity", "A compartment load is competing for the same pump. Keep 4 MJ for habitation.",
                        "Grant up to the available margin, wait for cooling, or decline. Only delivery adds heat.",
                        (("grant", "Grant available"), ("defer", "Defer for cooling"), ("decline", "Decline")), "engineering")
        if self.index == 4:
            return Card("Read back the limit", "Compare requested and delivered work. Acknowledge the report.",
                        "Acknowledging the alarm records a reply. Cooling must still remove the heat.",
                        (("ack", "Acknowledge report"),))
        return Card("Recovery", "Confirm recovery when the service loop drops to 8 MJ.",
                    "Inspect cooling power and the radiator on Engineering if the trend stays positive.",
                    (("close", "Confirm recovery"),) if self.stored <= 8 else (), "engineering")

    def metrics(self, world, ship):
        r = self.results
        available = self.margin() if self.index == 3 else r["available"]
        return [("Loop", self.health), ("Request", f"{r['requested']} MJ"),
                ("Available", f"{available:.1f} MJ"), ("Delivered", f"{r['delivered']:.1f} MJ"),
                ("Exported", f"{self.rejected:.1f} MJ"), ("Decision", r["decision"])]

    def margin(self):
        return max(0.0, self.capacity - self.stored - 4.0)

    def choose(self, world, ship, action, events):
        r = self.results
        if action == "baseline":
            self.heat("Cabin", 14.0)
            self.advance(world, "Cabin circulation accepted · 14 MJ.")
        elif action == "request":
            self.heat("Decks", 5.0)
            self.mark(world.tick, "Deck load · 5 MJ")
            r.update(requested=20, decision="queued")
            self.advance(world, "Compartment event registered. Engineering review required.")
        elif action == "defer":
            if self.cooldown > world.tick:
                return "already_deferred"
            self.cooldown = world.tick + 120
            r["decision"] = "deferred"
            self.note(world, "Watch service deferred. No charge. Check the changing margin.")
        elif action in ("grant", "decline"):
            available = self.margin()
            delivered = min(available, r["requested"]) if action == "grant" else 0
            if action == "grant" and delivered < 0.01:
                return "capacity_reserved"
            self.heat("Watch", delivered)
            r.update(available=available, delivered=delivered, decision=(
                "declined" if not delivered else "partial" if delivered < r["requested"] else "full"))
            self.advance(world, f"Engineering · {r['decision']}. Cabin priority preserved.")
        elif action == "ack":
            r["acknowledged"] = True
            self.advance(world, "Acknowledged. Heat must still be exported.")
        elif action == "close":
            self.finish(world, "RECOVERED", f"Cooling restored. Watch service {r['decision']}. Cabin protected.")


class QuietPassage(ServiceWatch):
    steps = 4

    def __init__(self, world):
        super().__init__(world)
        self.results = {"events": 0, "filed": False, "verdict": "", "fee": 0, "source": "none"}
        self.expiry = 0

    def describe(self, world, ship):
        if self.index == 1:
            return Card("Inspection agreement", "The passenger terminal requires a signed history of declared ship events.",
                        "Review the ship’s own records. LADAR and LIDAR are two names for the same entry.",
                        (("sign", "Accept inspection"),), "command")
        if self.index == 2:
            return Card("Own-ship history", "Choose a clean inspection or review the instructor’s marked record.",
                        "The instructor record is an exercise entry. A real ship event also appears here once.",
                        (("clean", "Review current history"), ("sample", "Load instructor event")), "ops")
        if self.index == 3:
            return Card("Engineering review", "Compare the event marker with stored heat. File an exception if required.",
                        "The chart labels the event tick. A heat reading alone does not count as an event.",
                        (("file", "File exception"), ("submit", "Submit as recorded")) if self.results["events"]
                        else (("submit", "Submit clean log"),), "engineering")
        return Card("Inspection decision", "The inspector is waiting for Command’s response.",
                    "Approving a filed exception records the reason. The inspection expires if left unanswered.",
                    (("approve", "Endorse exception"), ("decline", "Decline exception")) if self.results["filed"]
                    else (("review", "Request verdict"),), "command")

    def metrics(self, world, ship):
        return [("LIDAR / LADAR", self.results["events"]), ("Record", self.results["source"]),
                ("Last event", f"T{self.last_event}" if self.last_event else "None"),
                ("Review", "Filed" if self.results["filed"] else "Ordinary"),
                ("Fee", f"{self.results['fee']} cr"),
                ("Time left", f"{max(0, self.expiry - world.tick) // HZ} s" if self.expiry else "—")]

    def record(self, tick, source):
        self.results["events"] += 1
        self.results["source"] = source
        self.mark(tick, "LIDAR · " + source)

    def choose(self, world, ship, action, events):
        if action == "sign":
            self.expiry = world.tick + 180 * HZ
            self.advance(world, "Inspection accepted. Three minutes to file.")
        elif action in ("clean", "sample"):
            if action == "sample":
                self.record(world.tick, "instructor")
            self.advance(world, f"Review ready · {self.results['events']} event(s).")
        elif action in ("file", "submit"):
            self.results["filed"] = action == "file"
            self.advance(world, "Exception filed." if action == "file" else "History submitted as recorded.")
        else:
            # This is a request against the submitted history. The simulation
            # may still accept another ship event in this same tick.
            self.results["requested_verdict"] = action

    def verdict(self, world, approved=False, expired=False):
        outcome = ("EXPIRED" if expired else "COMPLIANT" if not self.results["events"] else
                   "EXCEPTION" if approved and self.results["filed"] else "BREACH")
        fee = 25 if outcome in ("BREACH", "EXPIRED") else 0
        self.results.update(verdict=outcome, fee=fee)
        self.finish(world, outcome, f"Inspector · {outcome.lower()}. Fee {fee} credits.")

    def update(self, world, ship, events):
        decision = self.results.pop("requested_verdict", None)
        # The existing Ops service already owns any physical debit.
        if any(ev.get("reason") == "sensor_ping" and ev.get("ship_id") == ship.ship_id for ev in events):
            self.record(world.tick, "ship")
            self.note(world, "LIDAR event registered once in this inspection.")
            if self.index == 4:
                self.index = 3
                self.results["filed"] = False
                self.note(world, "History changed. Engineering must review the new record.")
            self.serial += 1
        elif decision:
            self.verdict(world, decision == "approve")

    def check_deadline(self, world, ship):
        if self.expiry and world.tick >= self.expiry:
            self.verdict(world, expired=True)


class BadReception(ServiceWatch):
    steps = 5

    def __init__(self, world):
        super().__init__(world)
        self.expiry = 0
        self.results = {"incident": "DL-37", "channel": "open", "stores": 2, "support": "ready",
                        "decision": "none", "cost": 0, "reliable_tick": 0}

    def describe(self, world, ship):
        if self.index == 1:
            return Card("Dispatch DL-37", "Two civilian dispatches disagree on the transfer time.",
                        "Ops owns the EW report. Its age is measured from the last reliable message.",
                        (("compare", "Flag inconsistent reports"),), "ops")
        if self.index == 2:
            return Card("Defensive services", "Tactical needs an ECW service review. The first request is on hold.",
                        "The asset card distinguishes a finite countermeasure credit from a reusable service.",
                        (("review", "Request shared service"),))
        if self.index == 3:
            return Card("Engineering response", "Reserve a service slot for the communications desk.",
                        "A refusal preserves both stores and cooling margin. Return the report to Command if necessary.",
                        (("reserve", "Reserve 4 MJ"), ("return_report", "Return unresolved")), "engineering")
        if self.index == 4:
            return Card("Service choice", "Choose how to account for the interrupted duty.",
                        "An emergency voucher is consumed once. A reusable slot stays unavailable during review.",
                        (("voucher", "Use a voucher"), ("suite", "Assign reusable service")))
        return Card("Handover", "Command owns the decision to continue or leave the report unresolved.",
                    "The case record keeps its original incident number and expenditure after handover.",
                    (("continue", "Continue handover"), ("transfer", "Transfer the duty"))
                    if self.results["channel"] == "confirmed" else (("transfer", "Transfer unresolved duty"),),
                    "command")

    def metrics(self, world, ship):
        r = self.results
        return [("EW · DL-37", r["channel"]), ("ECW", r["support"]), ("Vouchers", r["stores"]),
                ("Last reliable", f"T{r['reliable_tick']}"), ("Cost", f"{r['cost']} MJ"),
                ("Review", f"{max(0, self.expiry - world.tick) // HZ} s" if self.expiry else "—")]

    def choose(self, world, ship, action, events):
        r = self.results
        if action == "compare":
            self.expiry = world.tick + 120 * HZ
            r.update(channel="contested", reliable_tick=world.tick - 1)
            self.mark(world.tick, "DL-37 · reports differ")
            self.advance(world, "Ops flagged a contested dispatch. Two minutes to resolve.")
        elif action == "review":
            r["support"] = "held"
            self.advance(world, "Engineering hold · no service slot. Nothing charged.")
        elif action == "return_report":
            r["support"] = "ready"
            self.advance(world, "No capacity committed. Unresolved duty returned.", to=5)
        elif action == "reserve":
            if self.stored + 4 > self.capacity:
                return "insufficient_margin"
            r["support"] = "reserved"
            self.advance(world, "Slot reserved. Only delivered service is charged.")
        elif action in ("voucher", "suite"):
            self.defer(world, action, 90, "Dispatch review in progress. The service slot is busy.")
        elif action in ("transfer", "continue"):
            r["decision"] = action
            self.finish(world, "TRANSFERRED" if action == "transfer" else "CONFIRMED",
                        f"DL-37 · {r['channel']}. Command recorded {action}.")

    def resolve(self, world, ship, action, events):
        if self.stored + 4 > self.capacity:
            self.note(world, "Slot expired. Engineering must recheck the margin.")
            self.index = 3
            self.results["support"] = "held"
            return
        self.heat("Watch", 4.0)
        self.results.update(cost=4, support="ready", channel="confirmed", reliable_tick=world.tick)
        if action == "voucher":
            self.results["stores"] -= 1
        self.advance(world, f"DL-37 confirmed via {action}. Service returned.")

    def check_deadline(self, world, ship):
        if self.expiry and world.tick >= self.expiry:
            self.results.update(support="ready", decision="expired")
            self.finish(world, "EXPIRED", "Review window closed. Return the outstanding duty to port.")


class ReserveWatch(ServiceWatch):
    steps = 5

    def __init__(self, world):
        super().__init__(world)
        self.results = {"feed": "live", "service": "ready", "crew": "on watch",
                        "verified_tick": 0, "relief": False, "acknowledged": False}
        self.recovery_at = 0

    def describe(self, world, ship):
        r = self.results
        if self.index == 1:
            return Card("Reserve watch", "Choose a fault exercise on the windowless bridge.",
                        "The wall and the independent service strip can disagree. Check the age of each report.",
                        (("feed", "Delayed display"), ("service", "Restricted service"), ("both", "Combined incident")))
        if self.index == 2:
            return Card("Independent check", "Acknowledge the alarm and compare service state with report freshness.",
                        "A stale feed is a previous reading. Alarm acknowledgement changes neither condition.",
                        (("ack", "Acknowledge alarm"),), "engineering")
        if self.index == 3:
            if r["feed"] == "stale":
                return Card("Restore the report", "The prior report is historical. A fresh one is required.",
                            "A fresh view may still show a restricted service.",
                            (("refresh", "Refresh independent view"),), "ops")
            return Card("Crew relief", "Protect essential services and request watch relief.",
                        "A vacant Engineering desk can be covered by its configured officer. Human claims take priority.",
                        (("relieve", "Arrange relief"), ("abort", "Declare abandonment")), "command")
        if self.index == 4:
            return Card("Restricted return", "The crew is resting while the service loop recovers.",
                        "Wait for recovery or accept a partial return with unfinished duties.",
                        (("partial", "Return with restrictions"),), "engineering")
        return Card("Crew check", "Service available. Confirm that the next watch has the report.",
                    "The crew assessment follows the service check and remains separate from display recovery.",
                    (("return", "Confirm crew ready"),), "command")

    def metrics(self, world, ship):
        r = self.results
        desk = "human" if ship.pilot.seats.get("engineering") else (
            "officer" if ship.watch_officers.is_active("engineering") else "unfilled")
        return [("Feed", r["feed"]), ("Age", f"{(world.tick - r['verified_tick']) / HZ:.1f} s"),
                ("Service", r["service"]), ("Crew", r["crew"]), ("Engineering", desk),
                ("Recovery", f"{max(0, self.recovery_at - world.tick) / HZ:.1f} s")]

    def choose(self, world, ship, action, events):
        r = self.results
        if action in ("feed", "service", "both"):
            r.update(verified_tick=world.tick, feed="stale" if action != "service" else "live",
                     service="limited" if action != "feed" else "ready")
            if r["service"] == "limited":
                self.heat("Decks", 13.0)
            self.mark(world.tick, "Reserve watch")
            self.advance(world, "Fault reported. Crew summary remains available.")
        elif action == "ack":
            r["acknowledged"] = True
            self.advance(world, "Alarm acknowledged. Check service and feed separately.")
        elif action == "refresh":
            r.update(feed="live", verified_tick=world.tick)
            self.note(world, f"Report refreshed. Service is {r['service']}.")
        elif action == "abort":
            self.finish(world, "ABANDONED", "Command ended the sortie. Crew assistance requested.")
        elif action == "relieve":
            ship.watch_officers.configure("engineering", True)
            r.update(crew="resting", relief=True)
            self.recovery_at = world.tick + 180
            self.advance(world, "Relief arranged. Engineering reserve active.")
        elif action == "partial":
            self.finish(world, "PARTIAL", "Return authorised with a crew check outstanding.")
        elif action == "return":
            r["crew"] = "ready"
            self.finish(world, "RETURNED", "Service and crew readiness confirmed independently.")

    def update(self, world, ship, events):
        if self.results["feed"] == "live":
            self.results["verified_tick"] = world.tick
        if self.index == 4 and world.tick >= self.recovery_at and self.stored <= 12.0:
            self.results["service"] = "ready"
            self.advance(world, "Service available. Confirm crew readiness.")
            self.serial += 1
