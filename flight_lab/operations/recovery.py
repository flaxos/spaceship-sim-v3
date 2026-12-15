"""Industrial jobs. Only a moving module, valid title and a berth can yield a receipt."""
from .base import Card, Operation
from ..motion import add, norm, scale, sub

MODULE = "freight_08"
BERTH = "south_berth"
TUG = "resolute"
POD_KG = 80.0
# During take-up a spring can close at twice the drum speed. Keep even that
# undamped relative speed under the 0.55 m/s reattachment limit.
SPOOL_MPS = 0.25
HZ = 60


class Recovery(Operation):
    def __init__(self, world):
        super().__init__(world)
        self.path = []
        if self.sprint == 66:
            self.path += ["dispatch", "report", "relief"]
        if self.sprint != 64:
            self.path += ["survey", "rescue", "claim"]
        if self.sprint == 66:
            self.path += ["transfer"]
        self.path += ["approach", "method", "rig", "haul", "delivery"]
        if self.sprint != 64:
            self.path.append("settle")
        self.steps = len(self.path)
        self.results = {
            "job": f"CR-{self.sprint}-{world.seed}", "world": "yard" if self.sprint == 64 else "sandbox",
            "rescued": 0, "claim": "yard" if self.sprint == 64 else "unknown",
            "custody": "adrift", "method": "", "net": 0, "follow_up": "Survey pending",
        }
        self.expiry = 0
        self.condition = 90
        self.handling_fee = 0
        self.reeling = False
        self.captured = False
        self.berthing = False
        self.peak_load = 0.0
        self.initial_mass = world._find_contact(MODULE)["mass_kg"]
        self.initial_position = world._find_contact(MODULE)["position_m"][:]
        self.last_receipt = None
        self.item = None
        self.note(world, "Ceres south basin · freight 08. Confirm the receiving berth.")

    @property
    def stage(self):
        return self.path[self.index - 1]

    def move(self, world, stage, text):
        self.advance(world, text, to=self.path.index(stage) + 1)

    def authorised(self):
        return self.results["claim"] in ("yard", "permitted")

    def line_error(self, ship, target):
        if target != MODULE:
            return "industrial_job_only"
        if self.outcome or not self.authorised() or ship.ship_id != self.active_ship:
            return "recovery_not_permitted"
        if self.stage != "rig":
            return "await_engineering"
        if not ship.systems.hardpoints.get("tether_winch"):
            return "no_tether_winch"

    def _range(self, world, ship):
        module = world._find_contact(MODULE)
        receiver = world._find_contact(BERTH)
        if module is None:
            return 0.0
        cargo_pos = ship.motion.position if self.item and self.item["location"] == "hold" else module["position_m"]
        return norm(sub(cargo_pos, receiver["position_m"]))

    def _estimate(self):
        gross = 120 if self.results["method"] == "pod" else 400
        adjusted = gross * self.condition // 100
        share = adjusted * 3 // 4
        fee = 15 + self.handling_fee
        return {"gross": gross, "adjusted": adjusted, "share": share, "fees": fee, "net": share - fee}

    def metrics(self, world, ship):
        r = self.results
        if self.sprint == 64 and self.outcome and self.last_receipt:
            return [("Item", self.item["id"]), ("Berth", self.last_receipt["berth"]),
                    ("Peak load", f"{self.peak_load:.0f} N"), ("Custody", r["custody"]),
                    ("Permit", r["claim"]), ("Receipt", "issued once")]
        if self.stage == "settle" or self.outcome and self.last_receipt:
            quote = self._estimate()
            return [("Gross", quote["gross"]), ("Condition", f"{self.condition}%"),
                    ("Share", quote["share"]), ("Fees", quote["fees"]),
                    ("Net", f"{quote['net']} cr"), ("Custody", r["custody"])]
        if self.stage in ("dispatch", "report", "relief", "survey", "rescue", "claim", "transfer"):
            return [("Incident", r["job"]), ("Record", r["world"]), ("Rescued", r["rescued"]),
                    ("Claim", r["claim"]), ("Custody", r["custody"]), ("Next", r["follow_up"])]
        line = ship.tether
        item = world._find_contact(MODULE)
        distance = norm(sub(item["position_m"], ship.motion.position)) if item else 0
        return [("Cargo range", f"{distance:.1f} m"), ("South berth", f"{self._range(world, ship):.1f} m"),
                ("Line", f"{line.rest_length_m:.1f} m" if line.target_id else line.state),
                ("Load", f"{line.last_tension_n:.0f} / {line.max_tension_n:.0f} N"),
                ("Custody", r["custody"]), ("Permit", f"{max(0, self.expiry - world.tick) // HZ} s" if self.expiry else r["claim"])]

    def describe(self, world, ship):
        stage = self.stage
        r = self.results
        if stage == "dispatch":
            return Card("After the silence", "A civilian convoy has stopped reporting. Choose the record for this incident.",
                        "The campaign and sandbox keep separate property, reputation and follow-up jobs.",
                        (("campaign", "Campaign incident"), ("sandbox", "Sandbox dispatch")), "command")
        if stage == "report":
            return Card("Escort relief", "A late dispatch reports three survivors aboard freight 08.",
                        "Reconcile the civilian report before committing scarce service time.",
                        (("confirm", "Confirm three survivors"), ("query", "Ask for a fresh count")), "ops")
        if stage == "relief":
            return Card("Interrupted duty", "The escort’s auxiliary desk is unavailable. Select a relief crew.",
                        "In-house relief costs crew time. Port support adds a fee if cargo is recovered.",
                        (("rotate", "Rotate the watch"), ("contract", "Request port team · 12 cr")), "engineering")
        if stage == "survey":
            return Card("Wreck survey", "Three people await rescue. Ceres Combine and a yard operator both claim the module.",
                        "Rescue is unconditional. Recovering property requires separate permission.",
                        (("survey", "Log condition and identities"),), "ops")
        if stage == "rescue":
            return Card("People first", "Confirm the rescue launch has three people aboard.",
                        "The transfer has a live receipt. Leaving the watch before it arrives cancels the request.",
                        (("rescue", "Arrange evacuation"),))
        if stage == "claim":
            if r["claim"] == "disputed":
                return Card("Adjudication", "The yard challenges the customer’s claim. Await a ruling or leave custody unresolved.",
                            "A ruling costs 20 credits at settlement. A rescue record survives either choice.",
                            (("adjudicate", "Seek adjudication"), ("defer", "Defer the claim")), "command")
            return Card("Recovery rights", "The customer offers 75% of adjusted value, less fees. The yard requests a review.",
                        "A joint work order settles both claims. A permit lasts 15 minutes.",
                        (("permit", "Accept joint work order"), ("contest", "Review competing claim"),
                         ("decline", "Rescue only")), "command")
        if stage == "transfer":
            return Card("Call the tug", "The escort has no industrial winch. Hand the permitted job to Resolute.",
                        "Release the escort watch, change to Resolute and claim a fresh seat. Crew grants stay on their original ship.",
                        (("transfer", "Dispatch Resolute"),), "command")
        if stage == "approach":
            return Card("Berth survey", "Confirm freight 08 and the South receiving collar.",
                        "Helm owns approach. Keep within 22 m of the load with less than 0.55 m/s relative motion.",
                        (("approach", "Confirm approach"),), "helm")
        if stage == "method":
            options = (("tow", "Tow whole module"),)
            if self.sprint != 64:
                options += (("pod", "Extract 80 kg pod"),)
            return Card("Recovery method", "Choose a whole-module tow or inspect available hold space.",
                        f"Free hold {ship.systems.cargo_cap_kg - ship.systems.cargo_kg:.0f} kg. A pod leaves the parent wreck in place.",
                        options, "engineering")
        if stage == "rig":
            return Card("Grapple", "Secure the module using the industrial winch.",
                        "The winch can only accept one load. A released load continues to drift.",
                        (("grapple", "Attach line"),), "engineering")
        if stage == "haul":
            if self.berthing:
                return Card("Receiving collar", "The collar is absorbing the module’s remaining motion.",
                            "The module remains in the basin until it settles in the receiver.", (), "engineering")
            options = [("pause_reel", "Pause reel")] if self.reeling else [("reel", "Reel toward berth")]
            options.append(("release", "Release cargo"))
            if self.sprint == 64:
                options.append(("separate", "Instructor line break"))
            return Card("Winch control", "Watch line load and distance to South berth. Capture begins inside the marked volume.",
                        "The drum shortens the resting line. The tug and cargo move together under tension.",
                        tuple(options), "engineering")
        if stage == "delivery":
            return Card("Receiving collar", "Match the customer and destination before releasing custody.",
                        "A refused destination leaves the module accounted for. The berth must receive the named item.",
                        (("south", "South berth"), ("north", "North berth")), "helm")
        return Card("Job settlement", "Check the condition adjustment, customer share and fees before settlement.",
                    "The receiver keeps the delivered item. A restricted recovery record confers no fitting licence.",
                    (("settle", f"Accept {self._estimate()['net']} cr"),), "command")

    def _reject_transfer(self, world, reason, detail):
        label = reason.replace("_", " ")
        self.note(world, f"Transfer rejected ({label}) · {detail} Custody: {self.results['custody']}.")
        return reason

    def choose(self, world, ship, action, events):
        r = self.results
        module = world._find_contact(MODULE)
        if action in ("campaign", "sandbox"):
            r.update(world=action, follow_up="Civilian report")
            self.advance(world, f"{action.title()} record opened.")
        elif action == "query":
            self.note(world, "Harbour office confirms three survivors. No property ruling yet.")
        elif action == "confirm":
            r["follow_up"] = "Crew relief"
            self.advance(world, "Three people confirmed. Auxiliary desk restricted.")
        elif action in ("rotate", "contract"):
            self.defer(world, action, 90, "Awaiting relief on the escort.")
        elif action == "survey":
            r.update(claim="unresolved", follow_up="Rescue")
            self.advance(world, f"Condition {self.condition}%. Three survivors. Property remains aboard.")
        elif action == "rescue":
            self.defer(world, action, 90, "Passenger transfer requested.")
        elif action == "contest":
            r["claim"] = "disputed"
            self.note(world, "Both claimants notified. Payment suspended.")
        elif action in ("decline", "defer"):
            r["follow_up"] = "Property adjudication" if action == "defer" else "Passenger welfare"
            self.finish(world, "DISPUTED" if action == "defer" else "RESCUE_ONLY",
                        f"Three people rescued. {r['follow_up']} remains open.")
        elif action in ("permit", "adjudicate"):
            if action == "adjudicate":
                self.handling_fee += 20
            r.update(claim="permitted", follow_up="Recovery")
            self.expiry = world.tick + 900 * HZ
            self.advance(world, "Joint permit issued for freight 08 and South berth.")
        elif action == "transfer":
            if not world.ships[TUG].systems.hardpoints.get("tether_winch"):
                return self._reject_transfer(world, "no_tether_winch", "Resolute has no industrial winch.")
            self.active_ship = TUG
            r["follow_up"] = "Resolute recovery"
            self.advance(world, "Job handed to Resolute. Release seats and change ship.")
        elif action == "approach":
            distance, speed, _ = ship.motion.relative(tuple(module["position_m"]), tuple(module["velocity_mps"]))
            if distance > 22 or speed > 0.55:
                return "approach_outside_limits"
            self.advance(world, "Module and South berth confirmed.")
        elif action == "tow":
            if not ship.systems.hardpoints.get("tether_winch"):
                return "no_tether_winch"
            r["method"] = action
            self.advance(world, "Whole module booked. Engineering owns the industrial line.")
        elif action == "pod":
            if ship.systems.cargo_kg + POD_KG > ship.systems.cargo_cap_kg:
                return self._reject_transfer(world, "insufficient_hold_space", "Free hold space is below 80 kg.")
            distance, speed, _ = ship.motion.relative(tuple(module["position_m"]), tuple(module["velocity_mps"]))
            if distance > 22 or speed > 0.55 or module["mass_kg"] < POD_KG:
                return self._reject_transfer(world, "transfer_outside_limits",
                                             "Match range <= 22 m and relative speed <= 0.55 m/s.")
            # The detached pod enters the hold with its original linear momentum.
            momentum = add(scale(ship.motion.velocity, ship.systems.mass_kg),
                           scale(module["velocity_mps"], POD_KG))
            ship.systems.cargo_kg += POD_KG
            ship.motion.velocity = scale(momentum, 1.0 / ship.systems.mass_kg)
            module["mass_kg"] -= POD_KG
            self.item = {"id": r["job"] + "-P", "location": "hold", "origin": MODULE,
                         "mass_kg": POD_KG, "licence": "review required"}
            r.update(method="pod", custody=f"{ship.ship_id} hold")
            self.move(world, "delivery", "Pod secured in hold. Parent wreck remains in the basin.")
        elif action == "grapple":
            error = self.line_error(ship, MODULE)
            if error:
                return error
            attached, reason = ship.tether.try_attach(ship.motion, module)
            if not attached:
                return reason
            self._attached(world, ship, events)
        elif action in ("reel", "pause_reel"):
            if ship.tether.target_id != MODULE:
                return "line_separated"
            self.reeling = action == "reel"
            self.note(world, "Drum engaged." if self.reeling else "Drum stopped. Inertial motion continues.")
        elif action in ("release", "separate"):
            if not ship.tether.detach()[0]:
                return "no_line"
            if action == "separate":
                ship.tether.state = "SNAPPED"
            self._separated(world, ship, events)
        elif action == "north":
            return self._reject_transfer(world, "wrong_receiving_berth", "Freight 08 is booked for South berth.")
        elif action == "south":
            if not self.authorised() or self.last_receipt:
                return self._reject_transfer(world, "invalid_job", "Permit missing or receipt already issued.")
            if r["method"] == "pod":
                if self._range(world, ship) > 15.0 or norm(ship.motion.velocity) > 0.55:
                    return self._reject_transfer(world, "outside_transfer_zone",
                                                 "Hold within 15 m and 0.55 m/s of South berth.")
                ship.systems.cargo_kg -= POD_KG
            elif not self.captured:
                return self._reject_transfer(world, "module_not_received",
                                             "Module has not settled in South collar.")
            self.item["location"] = BERTH
            r.update(custody=BERTH, follow_up="Receipt ready")
            self.expiry = 0
            self.last_receipt = {"id": self.item["id"], "berth": BERTH, "tick": world.tick}
            events.append(ship.event(world.tick, "cargo_received", extra=self.last_receipt))
            if self.sprint == 64:
                self.finish(world, "DELIVERED",
                            f"Freight 08 received once at South berth. Custody transferred to {BERTH}.")
            else:
                self.advance(world, f"Receipt issued. Custody transferred to {BERTH}. Verify settlement.")
        elif action == "settle":
            if not self.last_receipt or "paid" in self.last_receipt:
                return "receipt_not_payable"
            quote = self._estimate()
            ship.sector.credits += quote["net"]
            faction = "ceres_combine"
            world.narrative.reputation[faction] += 1
            r.update(net=quote["net"], reputation=1, follow_up=(
                "Parent wreck remains" if r["method"] == "pod" else "Yard inspection"))
            self.last_receipt.update(paid=world.tick, **quote)
            events.append(ship.event(world.tick, "recovery_paid", extra=dict(self.last_receipt)))
            self.finish(world, "PARTIAL" if r["method"] == "pod" else "RECOVERED",
                        f"Paid {r['net']} credits. Ceres +1. {r['follow_up']}.")

    def resolve(self, world, ship, action, events):
        if action == "rescue":
            self.results.update(rescued=3, follow_up="Ownership review")
            self.advance(world, "All three survivors transferred to the rescue launch.")
        else:
            if action == "contract":
                self.handling_fee += 12
            self.results.update(relief=action, follow_up="Wreck survey")
            self.advance(world, "Relief confirmed. Auxiliary service restored.")

    def _attached(self, world, ship, events):
        self.results["custody"] = ship.ship_id
        self.move(world, "haul", "Attached. Watch the load indicator as the winch reels in.")
        events.append(ship.event(world.tick, "recovery_attached", extra={"target_id": MODULE}))

    def _separated(self, world, ship, events):
        self.reeling = False
        self.results["custody"] = "adrift"
        self.move(world, "rig", "Line separated. Both bodies are drifting. Recheck range and speed.")
        events.append(ship.event(world.tick, "recovery_separated", extra={"state": ship.tether.state}))

    def check_deadline(self, world, ship):
        if self.expiry and world.tick >= self.expiry:
            self.results.update(claim="expired", follow_up="Renew claim")
            if ship.tether.target_id == MODULE:
                ship.tether.detach()
                self.results["custody"] = "adrift"
            if self.berthing:
                # A collar in the process of receiving the module has not
                # latched yet. Release its damping force with the permit.
                self.berthing = False
                self.results["custody"] = "adrift"
            self.reeling = False
            self.finish(world, "EXPIRED", "Recovery rights expired. No settlement made.")

    def update(self, world, ship, events):
        module = world._find_contact(MODULE)
        line = ship.tether
        if self.stage == "rig" and line.target_id == MODULE:
            self._attached(world, ship, events)
            self.serial += 1
        if self.stage != "haul":
            return
        if self.berthing:
            # Berth reaction, with a 0.5 s decay time. The module continues to
            # move under the ordinary environment integrator until latched.
            module["velocity_mps"] = list(scale(module["velocity_mps"], 1 - 2 / HZ))
            if norm(module["velocity_mps"]) < 0.01:
                self.berthing = False
                self.captured = True
                self.item = {"id": self.results["job"] + "-M", "location": "collar", "origin": MODULE,
                             "mass_kg": module["mass_kg"], "licence": "review required"}
                self.results["custody"] = f"{ship.ship_id} ({BERTH} collar)"
                self._remove_received_module(world)
                self.move(world, "delivery", "Module captured at South. Confirm the receiving receipt.")
                self.serial += 1
            return
        if line.target_id != MODULE:
            self._separated(world, ship, events)
            self.serial += 1
            return
        self.peak_load = max(self.peak_load, line.last_tension_n)
        if self.reeling:
            line.rest_length_m = max(6.0, line.rest_length_m - SPOOL_MPS / HZ)
        if self._range(world, ship) <= 1.0 and norm(module["velocity_mps"]) <= 0.6:
            # Compliant receiving collar takes the module's remaining momentum.
            self.reeling = False
            line.detach()
            self.berthing = True
            self.results["custody"] = f"{BERTH} collar (receiving)"
            self.note(world, "Line released to the receiving collar.")
            self.serial += 1

    def _remove_received_module(self, world):
        world.contacts[:] = [c for c in world.contacts if c["id"] != MODULE]
        for actor in world.ships.values():
            actor.tracks.pop(MODULE, None)

    def restore_world(self, world):
        if self.captured:
            self._remove_received_module(world)
        elif self.results["method"] == "pod":
            world._find_contact(MODULE)["mass_kg"] = self.initial_mass - POD_KG

    def receipt(self):
        return dict(super().receipt(), item=self.item, settlement=self.last_receipt,
                    peak_load_n=round(self.peak_load, 2))
